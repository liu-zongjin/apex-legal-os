import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main


class DomainTaxonomyTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.original_path = main.DB_PATH
        main.DB_PATH = Path(self.tempdir.name) / "taxonomy.db"
        main.init_db()
        main._SOURCE_MONITOR.refresh()
        self.client = TestClient(main.app)

    def tearDown(self):
        main.DB_PATH = self.original_path
        self.tempdir.cleanup()

    def _article(self, title="建设工程价款优先受偿权", content="建设工程施工合同的工程款与竣工结算争议。"):
        return main.save_article(title, content, "", main.classify_domains(title + content), "url",
                                 source_url="https://example.org/article", tags=["作者:测试"])

    def test_article_labels_include_children_and_follow_rename_exclusion_and_delete(self):
        root = next(x for x in self.client.get('/api/domains').json() if x['domain'] == '建设工程')
        child = self.client.post('/api/domains/categories', json={'name': '工程价款', 'parent_id': root['id']}).json()
        excluded = self.client.post('/api/domains/categories', json={'name': '工程工期', 'parent_id': root['id']}).json()
        article_id = self._article()
        self.client.put(f'/api/articles/{article_id}/subcategories', json={'ids': [child['id'], excluded['id']]})
        self.client.put(f'/api/articles/{article_id}/subcategories', json={'ids': [child['id']]})
        def labels():
            detail = self.client.get(f'/api/articles/{article_id}').json()
            listed = next(x for x in self.client.get('/api/articles').json()['articles'] if x['id'] == article_id)
            self.assertEqual(detail['subcategories'], listed['subcategories'])
            self.assertEqual(detail['subcategory_ids'], listed['subcategory_ids'])
            return detail['subcategories']
        self.assertEqual(labels(), [{'id': child['id'], 'name': '工程价款', 'parent_id': root['id'], 'domain': '建设工程'}])
        self.client.put(f"/api/domains/categories/{child['id']}/rename", json={'name': '价款请求'})
        self.assertEqual(labels()[0]['name'], '价款请求')
        self.client.delete(f"/api/domains/categories/{child['id']}")
        self.assertEqual(labels(), [])

    def test_root_rename_and_delete_normalize_imported_arrays(self):
        aid = self._article()
        bad = self._article("其他记录", "无关内容")
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains=?, manual_domains=?, excluded_auto_domains='not-json' WHERE id=?",
                         (json.dumps(["　建设工程 ", "合同法"]), json.dumps(["建设工程 "]), aid))
            conn.execute("UPDATE articles SET domains='not-json', manual_domains='[  ]', excluded_auto_domains=? WHERE id=?",
                         (json.dumps(["建设工程", "婚姻家事"]), bad))
        url = "/api/domains/rename"
        self.assertEqual(self.client.put(url, json={"old":"建设工程", "new":"example.org"}).status_code, 400)
        self.assertEqual(self.client.put(url, json={"old":"建设工程", "new":"工程专题"}).json()["updated"], 1)
        self.assertEqual(self.client.get(f"/api/articles/{aid}").json()["domains"], ["工程专题", "合同法"])
        with main.get_db() as conn:
            excluded = conn.execute("SELECT excluded_auto_domains FROM articles WHERE id=?", (bad,)).fetchone()[0]
            self.assertEqual(json.loads(excluded), ["工程专题", "婚姻家事"])
        self.assertEqual(self.client.delete("/api/domains/工程专题").json()["updated"], 1)
        self.assertEqual(self.client.get(f"/api/articles/{aid}").json()["domains"], ["合同法"])
        with main.get_db() as conn:
            row = conn.execute("SELECT domains,manual_domains,excluded_auto_domains FROM articles WHERE id=?", (bad,)).fetchone()
            self.assertEqual(row["domains"], "not-json")
            self.assertEqual(row["manual_domains"], "[  ]")
            self.assertEqual(json.loads(row["excluded_auto_domains"]), ["婚姻家事"])
            row = conn.execute("SELECT manual_domains,excluded_auto_domains FROM articles WHERE id=?", (aid,)).fetchone()
            self.assertEqual(tuple(row), ("[]", "not-json"))

    def test_rename_preserves_identity_keywords_choices_and_suppresses_old_name(self):
        root = next(x for x in self.client.get("/api/domains").json() if x["domain"] == "建设工程")
        child = self.client.post("/api/domains/categories", json={"name": "工程价款", "parent_id": root["id"], "keywords": ["工程款"]}).json()
        other = self.client.post("/api/domains/categories", json={"name": "工程工期", "parent_id": root["id"]}).json()
        article_id = self._article()
        self.client.put(f"/api/articles/{article_id}/subcategories", json={"ids": [child["id"]]})
        response = self.client.put(f"/api/domains/categories/{child['id']}/rename", json={"name": "价款请求"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["id"], child["id"])
        detail = self.client.get(f"/api/articles/{article_id}").json()
        self.assertIn(child["id"], detail["subcategory_ids"])
        with main.get_db() as conn:
            self.assertIn("工程款", json.loads(conn.execute("SELECT keywords_json FROM domain_taxonomy WHERE id=?", (child["id"],)).fetchone()[0]))
            self.assertIsNotNone(conn.execute("SELECT 1 FROM domain_taxonomy_suppressed_children WHERE parent_id=? AND name='工程价款'", (root["id"],)).fetchone())
        with main.get_db() as conn:
            self.assertIsNone(main.domain_taxonomy_module.suggest(conn, "工程价款", root["id"], article_id, ["工程款"]))
        self.assertEqual(self.client.put(f"/api/domains/categories/{child['id']}/rename", json={"name": "工程工期"}).status_code, 409)
        self.assertEqual(self.client.put(f"/api/domains/categories/{root['id']}/rename", json={"name": "一级改名"}).status_code, 400)
        self.assertEqual(self.client.post("/api/domains/categories/reorder", json={"parent_id": root["id"], "ids": [child["id"], child["id"]]}).status_code, 409)
        children = next(x for x in self.client.get("/api/domains").json() if x["id"] == root["id"])["children"]
        self.assertEqual([x["id"] for x in children], [child["id"], other["id"]])

    def test_offline_snapshot_contains_classification_and_excludes_manual_exclusions(self):
        root = next(x for x in self.client.get("/api/domains").json() if x["domain"] == "建设工程")
        child = self.client.post("/api/domains/categories", json={"name": "工程价款", "parent_id": root["id"], "keywords": ["工程款"]}).json()
        article_id = self._article()
        asyncio.run(main._classify_queued_article(article_id))
        snapshot = self.client.get("/api/articles/offline-snapshot").json()
        self.assertEqual(snapshot["version"], 3)
        article = next(x for x in snapshot["articles"] if x["id"] == article_id)
        self.assertIn(child["id"], article["subcategory_ids"])
        self.assertEqual(article["classification_status"], self.client.get(f"/api/articles/{article_id}").json()["classification_status"])
        self.client.put(f"/api/articles/{article_id}/subcategories", json={"ids": []})
        article = next(x for x in self.client.get("/api/articles/offline-snapshot").json()["articles"] if x["id"] == article_id)
        self.assertEqual(article["subcategory_ids"], [])

    def test_import_and_child_filter_preserve_manual_exclusion(self):
        root = next(item for item in self.client.get("/api/domains").json() if item["domain"] == "建设工程")
        child = self.client.post("/api/domains/categories", json={"name": "工程价款", "parent_id": root["id"],
                                                                   "keywords": ["工程款", "竣工结算"]}).json()
        article_id = self._article()
        asyncio.run(main._classify_queued_article(article_id))
        detail = self.client.get(f"/api/articles/{article_id}").json()
        self.assertIn("建设工程", detail["domains"])
        self.assertIn(child["id"], detail["subcategory_ids"])
        filtered = self.client.get("/api/articles", params={"domain": "建设工程", "subcategory_id": child["id"]}).json()
        self.assertEqual(filtered["total"], 1)

        self.assertEqual(self.client.put(f"/api/articles/{article_id}/subcategories", json={"ids": []}).status_code, 200)
        asyncio.run(main._classify_queued_article(article_id))
        self.assertNotIn(child["id"], self.client.get(f"/api/articles/{article_id}").json()["subcategory_ids"])
        main.init_db()
        self.assertNotIn(child["id"], self.client.get(f"/api/articles/{article_id}").json()["subcategory_ids"])

        self.assertEqual(self.client.put(f"/api/articles/{article_id}/tags",
                                         data={"tags": '["作者:测试"]', "domains": "[]"}).status_code, 200)
        asyncio.run(main._classify_queued_article(article_id))
        self.assertNotIn("建设工程", self.client.get(f"/api/articles/{article_id}").json()["domains"])

    def test_ai_suggestion_requires_approval_and_uses_accepted_child(self):
        root = next(item for item in self.client.get("/api/domains").json() if item["domain"] == "建设工程")
        article_id = self._article(title="建设工程合同价款请求", content="本文分析建设工程合同中的价款请求。")

        async def fake_ai(*_args, **_kwargs):
            answer = {"domains": ["建设工程"], "subcategories": [],
                      "suggestion": {"name": "价款请求权", "parent_id": root["id"], "keywords": ["价款请求"]}}
            return {"choices": [{"message": {"content": json.dumps(answer, ensure_ascii=False)}, "finish_reason": "stop"}]}, "test"

        with patch.object(main, "_call_ai_with_fallback", fake_ai):
            # A child under the root makes the rule pass uncertain, so AI is consulted.
            self.client.post("/api/domains/categories", json={"name": "工程工期", "parent_id": root["id"],
                                                             "keywords": ["工期延误"]})
            asyncio.run(main._classify_queued_article(article_id))
        self.assertEqual(self.client.get("/api/domains/suggestions").json(), [])
        second_id = self._article(title="建设工程合同价款请求续", content="另一个建设工程合同价款请求案例。")
        with patch.object(main, "_call_ai_with_fallback", fake_ai):
            asyncio.run(main._classify_queued_article(second_id))
        suggestions = self.client.get("/api/domains/suggestions").json()
        self.assertEqual(len(suggestions), 1)
        self.assertFalse(any(child["name"] == "价款请求权" for child in
                             next(item for item in self.client.get("/api/domains").json() if item["id"] == root["id"])["children"]))
        approved = self.client.post(f"/api/domains/suggestions/{suggestions[0]['id']}/approve").json()
        self.assertEqual(approved["parent_id"], root["id"])
        asyncio.run(main._classify_queued_article(article_id))
        self.assertIn(approved["id"], self.client.get(f"/api/articles/{article_id}").json()["subcategory_ids"])

    def test_history_preview_and_source_url_not_a_topic(self):
        article_id = self._article(title="https://example.org/path", content="建设工程施工合同的工程款与竣工结算争议。")
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains=? WHERE id=?", (json.dumps(["https://example.org", "建设工程"]), article_id))
            conn.commit()
        preview = self.client.get("/api/domains/reclassify/preview").json()["items"]
        item = next(row for row in preview if row["id"] == article_id)
        self.assertIn("https://example.org", item["remove"])
        self.client.post("/api/domains/reclassify/apply", json={"after_id": 0, "limit": 50})
        detail = self.client.get(f"/api/articles/{article_id}").json()
        self.assertNotIn("https://example.org", detail["domains"])
        self.assertEqual(detail["source_url"], "https://example.org/article")

    def test_reclassification_reports_only_effective_changes_and_skips_unchanged(self):
        article_id = self._article()
        with main.get_db() as conn:
            article = conn.execute("SELECT * FROM articles WHERE id=?", (article_id,)).fetchone()
            proposal = main._rule_domain_proposal(conn, article)
            main.domain_taxonomy_module.apply_classification(
                conn, article_id, proposal["domains"], proposal["subcategories"], status="done")
            conn.commit()
        first = self.client.get("/api/domains/reclassify/preview").json()["items"][0]
        self.assertFalse(first["has_changes"])
        self.assertEqual(first["subcategory_add"], [])
        self.assertEqual(first["subcategory_remove"], [])
        applied = self.client.post("/api/domains/reclassify/apply", json={"limit": 50}).json()
        self.assertEqual(applied["processed"], 0)
        self.assertEqual(applied["scanned"], 1)
        self.assertEqual(applied["next_after_id"], article_id)
        with main.get_db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM domain_classification_jobs WHERE article_id=?", (article_id,)).fetchone()[0], "done")
            root = conn.execute("SELECT id FROM domain_taxonomy WHERE name='建设工程' AND parent_id IS NULL").fetchone()[0]
        child = self.client.post("/api/domains/categories", json={
            "name": "测试价款主题", "parent_id": root, "keywords": ["工程价款"]}).json()
        changed = self.client.get("/api/domains/reclassify/preview").json()["items"][0]
        self.assertTrue(changed["has_changes"])
        self.assertIn("测试价款主题", changed["subcategory_add"])
        self.client.post("/api/domains/reclassify/apply", json={"limit": 50})
        self.assertFalse(self.client.get("/api/domains/reclassify/preview").json()["items"][0]["has_changes"])
        self.client.put(f"/api/articles/{article_id}/subcategories", json={"ids": []})
        excluded = self.client.get("/api/domains/reclassify/preview").json()["items"][0]
        self.assertNotIn("测试价款主题", excluded["subcategory_add"])

    def test_reclassification_applies_only_reviewed_selection_and_rejects_stale_batch(self):
        ids = [self._article("建设工程付款" + suffix, "建设工程施工合同的工程款" + suffix) for suffix in "甲乙丙"]
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains='[]'")
        preview_url = "/api/domains/reclassify/preview"
        apply_url = "/api/domains/reclassify/apply"
        preview = self.client.get(preview_url, params={"limit": 2}).json()
        self.assertTrue(preview["has_more"])
        self.assertEqual(preview["next_after_id"], ids[1])
        last = self.client.get(preview_url, params={"after_id": ids[1], "limit": 1}).json()
        self.assertFalse(last["has_more"])
        selected = [{"id": item["id"], "review_key": item["review_key"]} for item in preview["items"]]
        for invalid in (None, [], [{"id": ids[0]}], [selected[0], selected[0]]):
            self.assertEqual(self.client.post(apply_url, json={"selected": invalid}).status_code, 400)
        self.assertEqual(self.client.post(apply_url, json={"after_id": ids[1], "selected": selected}).status_code, 409)

        # An edit that leaves the proposed labels unchanged still invalidates that article's preview.
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET content=content||'补充' WHERE id=?", (ids[1],))
        response = self.client.post(apply_url, json={"selected": selected, "limit": 2})
        self.assertEqual(response.status_code, 409)
        with main.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles WHERE domains='[]'").fetchone()[0], 3)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM domain_suggestions").fetchone()[0], 0)

        one = {"selected": selected[:1], "limit": 2}
        result = self.client.post(apply_url, json=one).json()
        self.assertEqual(result, {"processed": 1, "scanned": 2, "next_after_id": ids[1]})
        self.assertEqual(self.client.post(apply_url, json=one).status_code, 409)
        with main.get_db() as conn:
            domains = [json.loads(row[0]) for row in conn.execute("SELECT domains FROM articles ORDER BY id")]
            self.assertIn("建设工程", domains[0])
            self.assertEqual(domains[1:], [[], []])
            self.assertEqual({row[0] for row in conn.execute("SELECT article_id FROM domain_suggestion_articles")}, {ids[0]})

    def test_reclassification_supplement_keeps_old_labels_and_does_not_requeue(self):
        roots = {row["domain"]: row["id"] for row in self.client.get("/api/domains").json()}
        old, new, excluded = [self.client.post("/api/domains/categories", json={
            "parent_id": roots[parent], "name": name}).json()["id"]
            for parent, name in [("劳动法", "原自动主题"), ("建设工程", "工程价款"), ("建设工程", "竣工结算")]]
        # This additional root has no matching child, so a normal classification pass would request AI.
        self.client.post("/api/domains/categories", json={"name": "项目专题", "keywords": ["建设工程"]})
        aid = self._article()
        with main.get_db() as conn:
            main.domain_taxonomy_module.apply_classification(conn, aid, ["劳动法"], [old], status="done")
            conn.execute("INSERT INTO article_subcategory_choices VALUES (?,?,'excluded')", (aid, excluded))

        url = "/api/domains/reclassify/preview?mode=supplement"
        preview = self.client.get(url).json()
        self.assertEqual(preview["mode"], "supplement")
        item, = preview["items"]
        self.assertEqual((item["remove"], item["subcategory_remove"]), ([], []))
        self.assertCountEqual(item["add"], ["建设工程", "项目专题"])
        self.assertEqual(item["added_paths"], ["建设工程 › 工程价款"])
        self.assertTrue(any("标题" in reason and "工程价款" in reason for reason in item["evidence"]))
        result = self.client.post("/api/domains/reclassify/apply", json={
            "mode": "supplement", "selected": [{"id": aid, "review_key": item["review_key"]}]})
        self.assertEqual(result.json()["processed"], 1)
        article = self.client.get(f"/api/articles/{aid}").json()
        self.assertCountEqual(article["domains"], ["劳动法", "建设工程", "项目专题"])
        self.assertCountEqual(article["subcategory_ids"], [old, new])
        self.assertEqual(article["classification_status"], "done")
        self.assertFalse(self.client.get(url).json()["items"][0]["has_changes"])

    def test_reclassification_review_explains_body_match_and_removes_only_selected_child(self):
        roots = {row["domain"]: row["id"] for row in self.client.get("/api/domains").json()}
        # Duplicate paths can exist in old libraries, but creation now rejects them.
        with main.get_db() as conn:
            first, other, manual = [conn.execute(
                "INSERT INTO domain_taxonomy(name,parent_id,created_at) VALUES (?,?,'2026-01-01')",
                (name, roots[parent])).lastrowid for parent, name in
                [("行政法", "行政处罚"), ("合同法", "行政处罚"), ("合同法", "手动保留")]]
        ids = [self._article("行政复议申请" + suffix, "<p>行政处罚决定" + suffix + "</p>") for suffix in "甲乙"]
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET summary='申请期限',manual_domains=?", (json.dumps(["公司法"]),))
            for aid in ids:
                conn.execute("INSERT INTO article_subcategory_choices VALUES (?,?,'manual')", (aid, manual))
                main.domain_taxonomy_module.apply_classification(conn, aid, ["行政法", "合同法"], [first, other])

        preview = self.client.get("/api/domains/reclassify/preview?mode=review").json()
        self.assertEqual(preview["mode"], "review")
        item = preview["items"][0]
        labels = {row["key"]: row for row in item["unmatched"]}
        self.assertEqual(set(labels), {f"c:{first}", f"c:{other}"})
        target = labels[f"c:{first}"]
        self.assertEqual(target["label"], "行政法 › 行政处罚")
        self.assertEqual(labels[f"c:{other}"]["label"], "合同法 › 行政处罚")
        self.assertIn("正文有「行政处罚」", target["reason"])
        self.assertIn("标题和摘要", target["reason"])
        selected = {"id": ids[0], "review_key": item["review_key"], "remove_keys": [target["key"]]}
        for protected in (f"c:{manual}", "r:公司法"):
            forged = dict(selected, remove_keys=[target["key"], protected])
            response = self.client.post("/api/domains/reclassify/apply", json={"mode": "review", "selected": [forged]})
            self.assertEqual(response.status_code, 400)
        result = self.client.post("/api/domains/reclassify/apply", json={"mode": "review", "selected": [selected]})
        self.assertEqual(result.json()["processed"], 1)
        with main.get_db() as conn:
            for aid in ids:
                modes = dict(conn.execute("SELECT subcategory_id,mode FROM article_subcategory_choices WHERE article_id=?", (aid,)))
                self.assertEqual(modes, {first: "excluded" if aid == ids[0] else "auto", other: "auto", manual: "manual"})
                domains = conn.execute("SELECT domains FROM articles WHERE id=?", (aid,)).fetchone()[0]
                self.assertCountEqual(json.loads(domains), ["行政法", "合同法", "公司法"])

    def test_reclassification_review_requires_all_children_before_removing_parent(self):
        root = next(row["id"] for row in self.client.get("/api/domains").json() if row["domain"] == "公司法")
        children = [self.client.post("/api/domains/categories", json={"parent_id": root, "name": name}).json()["id"]
                    for name in ("公司决议", "股权转让")]
        aid = self._article()
        with main.get_db() as conn:
            main.domain_taxonomy_module.apply_classification(conn, aid, ["公司法"], children)
            conn.execute("UPDATE articles SET excluded_auto_domains=?", (json.dumps(["劳动法"]),))
        item, = self.client.get("/api/domains/reclassify/preview?mode=review").json()["items"]
        parent = next(row for row in item["unmatched"] if row["key"] == "r:公司法")
        self.assertCountEqual(parent["requires"], [f"c:{cid}" for cid in children])
        self.assertEqual(item["add"], [])
        selected = {"id": aid, "review_key": item["review_key"], "remove_keys": [parent["key"]]}
        payload = {"mode": "review", "selected": [selected]}
        for key in parent["requires"]:
            response = self.client.post("/api/domains/reclassify/apply", json=payload)
            self.assertEqual(response.status_code, 400)
            unchanged = self.client.get(f"/api/articles/{aid}").json()
            self.assertEqual(unchanged["domains"], ["公司法"])
            self.assertCountEqual(unchanged["subcategory_ids"], children)
            selected["remove_keys"].append(key)
        self.assertEqual(self.client.post("/api/domains/reclassify/apply", json=payload).json()["processed"], 1)
        article = self.client.get(f"/api/articles/{aid}").json()
        self.assertEqual((article["domains"], article["subcategory_ids"]), ([], []))
        self.assertCountEqual(json.loads(article["excluded_auto_domains"]), ["劳动法", "公司法"])

    def test_reclassification_review_rejects_invalid_selections_cross_mode_and_stale_batch(self):
        ids = [self._article("建设工程" + suffix, "建设工程施工合同" + suffix) for suffix in "甲乙"]
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains=?", (json.dumps(["公司法"]),))
        preview = "/api/domains/reclassify/preview"
        apply = "/api/domains/reclassify/apply"
        rows = self.client.get(preview, params={"mode": "review"}).json()["items"]
        selections = [{"id": row["id"], "review_key": row["review_key"], "remove_keys": ["r:公司法"]} for row in rows]
        supplement = self.client.get(preview, params={"mode": "supplement"}).json()["items"][0]
        for mode in ("supplement", "review"):
            for payload in ({"mode": mode}, {"mode": mode, "selected": []}):
                self.assertEqual(self.client.post(apply, json=payload).status_code, 400)
        for keys in ([], ["c:999999"], ["r:公司法", "r:公司法"]):
            invalid = dict(selections[0], remove_keys=keys)
            self.assertEqual(self.client.post(apply, json={"mode": "review", "selected": [invalid]}).status_code, 400)
        wrong_mode = dict(selections[0], review_key=supplement["review_key"])
        self.assertEqual(self.client.post(apply, json={"mode": "review", "selected": [wrong_mode]}).status_code, 409)
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET summary='已修订' WHERE id=?", (ids[1],))
        self.assertEqual(self.client.post(apply, json={"mode": "review", "selected": selections}).status_code, 409)
        for aid in ids:
            self.assertEqual(self.client.get(f"/api/articles/{aid}").json()["domains"], ["公司法"])

    def test_reclassification_preserves_manual_children_and_reports_auto_removal(self):
        article_id = self._article()
        with main.get_db() as conn:
            root = conn.execute("SELECT id FROM domain_taxonomy WHERE name='合同法' AND parent_id IS NULL").fetchone()[0]
        manual = self.client.post("/api/domains/categories", json={"name": "人工保留", "parent_id": root}).json()
        old = self.client.post("/api/domains/categories", json={"name": "旧自动主题", "parent_id": root}).json()
        self.client.put(f"/api/articles/{article_id}/subcategories", json={"ids": [manual["id"]]})
        with main.get_db() as conn:
            conn.execute("INSERT INTO article_subcategory_choices VALUES (?,?,'auto')", (article_id, old["id"]))
            conn.commit()
        item = self.client.get("/api/domains/reclassify/preview").json()["items"][0]
        self.assertIn("旧自动主题", item["subcategory_remove"])
        self.assertNotIn("人工保留", item["subcategory_remove"])
        self.assertNotIn("合同法", item["remove"])
        self.client.post("/api/domains/reclassify/apply", json={"limit": 50})
        detail = self.client.get(f"/api/articles/{article_id}").json()
        self.assertIn(manual["id"], detail["subcategory_ids"])
        self.assertNotIn(old["id"], detail["subcategory_ids"])

    def test_failed_model_only_supplements_existing_assignments(self):
        aid = self._article("公司法研究", "专题讨论")
        with main.get_db() as conn:
            child = conn.execute("""INSERT INTO domain_taxonomy(name,parent_id,created_at)
                SELECT '旧专题',id,'2026-01-01' FROM domain_taxonomy WHERE name='建设工程'""").lastrowid
            conn.execute("UPDATE articles SET domains=? WHERE id=?", (json.dumps(["建设工程"]), aid))
            conn.execute("INSERT INTO article_subcategory_choices VALUES (?,?,'auto')", (aid, child))
        with patch.object(main, "_call_ai_with_fallback", side_effect=RuntimeError("offline")) as ai:
            asyncio.run(main._classify_queued_article(aid))
        ai.assert_called_once()
        detail = self.client.get(f"/api/articles/{aid}").json()
        self.assertCountEqual(detail["domains"], ["建设工程", "公司法"])
        self.assertEqual(detail["subcategory_ids"], [child])
        self.assertEqual(self.client.get("/api/domains/pending-count").json()["count"], 1)

    def test_worker_does_not_remove_a_new_child_while_waiting_for_model(self):
        aid = self._article("公司法研究", "专题讨论")
        with main.get_db() as conn:
            child = conn.execute("""INSERT INTO domain_taxonomy(name,parent_id,created_at)
                SELECT '现有专题',id,'2026-01-01' FROM domain_taxonomy WHERE name='公司法'""").lastrowid
            conn.execute("UPDATE articles SET domains=? WHERE id=?", (json.dumps(["公司法"]), aid))

        async def ai(*args, **kwargs):
            with main.get_db() as conn:
                conn.execute("INSERT INTO article_subcategory_choices VALUES (?,?,'auto')", (aid, child))
            return {"choices":[{"message":{"content":'{"domains":["公司法"]}'},"finish_reason":"stop"}]}, "test"

        with patch.object(main, "_call_ai_with_fallback", side_effect=ai) as called:
            asyncio.run(main._classify_queued_article(aid))
        called.assert_called_once()
        self.assertEqual(self.client.get(f"/api/articles/{aid}").json()["subcategory_ids"], [child])

    def test_ai_failure_keeps_article_and_rule_domain(self):
        article_id = self._article(title="建设工程合同价款请求", content="本文分析建设工程合同中的价款请求。")

        async def unavailable(*_args, **_kwargs):
            raise RuntimeError("offline")

        with patch.object(main, "_call_ai_with_fallback", unavailable):
            asyncio.run(main._classify_queued_article(article_id))
        self.assertIn("建设工程", self.client.get(f"/api/articles/{article_id}").json()["domains"])
        with main.get_db() as conn:
            status = conn.execute("SELECT status FROM domain_classification_jobs WHERE article_id=?", (article_id,)).fetchone()[0]
        self.assertEqual(status, "needs_review")
        self.assertEqual(self.client.get("/api/domains/pending-count").json()["count"], 1)
        self.assertEqual(self.client.get("/api/articles", params={"classification_status": "needs_review"}).json()["total"], 1)

    def test_rule_discovers_child_suggestions_and_accepted_child_matches_history(self):
        first_id = self._article()
        second_id = self._article(title="工程款支付实务", content="建设工程工程款如何结算支付。")
        asyncio.run(main._classify_queued_article(first_id))
        asyncio.run(main._classify_queued_article(second_id))
        suggestions = self.client.get("/api/domains/suggestions").json()
        match = next(item for item in suggestions if item["name"] == "工程价款与优先受偿")
        self.assertEqual(match["support_count"], 2)
        root = next(item for item in self.client.get("/api/domains").json() if item["domain"] == "建设工程")
        self.assertFalse(root["children"])
        accepted = self.client.post(f"/api/domains/suggestions/{match['id']}/approve").json()
        asyncio.run(main._classify_queued_article(first_id))
        asyncio.run(main._classify_queued_article(second_id))
        for article_id in (first_id, second_id):
            self.assertIn(accepted["id"], self.client.get(f"/api/articles/{article_id}").json()["subcategory_ids"])

    def test_approved_child_order_can_be_changed_without_reclassifying_articles(self):
        root = next(item for item in self.client.get("/api/domains").json() if item["domain"] == "建设工程")
        first = self.client.post("/api/domains/categories", json={"name": "工期与索赔", "parent_id": root["id"], "keywords": ["工期"]}).json()
        second = self.client.post("/api/domains/categories", json={"name": "工程质量", "parent_id": root["id"], "keywords": ["验收"]}).json()
        response = self.client.post("/api/domains/categories/reorder", json={"parent_id": root["id"], "ids": [second["id"], first["id"]]})
        self.assertEqual(response.status_code, 200)
        children = next(item for item in self.client.get("/api/domains").json() if item["id"] == root["id"])["children"]
        self.assertEqual([child["id"] for child in children], [second["id"], first["id"]])
        main.init_db()
        children = next(item for item in self.client.get("/api/domains").json() if item["id"] == root["id"])["children"]
        self.assertEqual([child["id"] for child in children], [second["id"], first["id"]])

    def test_delete_child_preserves_articles_and_prevents_automatic_recreation(self):
        root = next(item for item in self.client.get("/api/domains").json() if item["domain"] == "建设工程")
        empty = self.client.post("/api/domains/categories", json={
            "name": "过细争点", "parent_id": root["id"], "keywords": ["过细争点"]
        }).json()
        self.assertEqual(self.client.delete(f"/api/domains/categories/{empty['id']}").json()["affected_articles"], 0)

        child = self.client.post("/api/domains/categories", json={
            "name": "工程价款与优先受偿", "parent_id": root["id"], "keywords": ["工程款", "优先受偿"]
        }).json()
        article_id = self._article()
        asyncio.run(main._classify_queued_article(article_id))
        self.assertIn(child["id"], self.client.get(f"/api/articles/{article_id}").json()["subcategory_ids"])
        response = self.client.delete(f"/api/domains/categories/{child['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["affected_articles"], 1)
        self.assertEqual(self.client.delete(f"/api/domains/categories/{root['id']}").status_code, 400)
        self.assertEqual(self.client.delete(f"/api/domains/categories/{child['id']}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/articles/{article_id}").status_code, 200)
        asyncio.run(main._classify_queued_article(article_id))
        self.assertNotIn(child["id"], self.client.get(f"/api/articles/{article_id}").json()["subcategory_ids"])
        self.assertFalse(any(item["name"] == child["name"] for item in self.client.get("/api/domains/suggestions").json()))
        main.init_db()
        self.assertFalse(any(item["name"] == child["name"] for item in
                             next(item for item in self.client.get("/api/domains").json() if item["id"] == root["id"])["children"]))

        recreated = self.client.post("/api/domains/categories", json={
            "name": child["name"], "parent_id": root["id"], "keywords": ["工程款"]
        }).json()
        asyncio.run(main._classify_queued_article(article_id))
        self.assertIn(recreated["id"], self.client.get(f"/api/articles/{article_id}").json()["subcategory_ids"])

    def test_incidental_late_summary_mention_does_not_create_child(self):
        article_id = self._article(title="执行程序规定", content="执行程序和财产查控。")
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET summary=? WHERE id=?", ("执行程序的一般规则。" + "程序说明。" * 40 + "专利权也可能是执行财产。", article_id))
            conn.commit()
            article = conn.execute("SELECT id,title,summary,content FROM articles WHERE id=?", (article_id,)).fetchone()
            candidates = main.domain_taxonomy_module.rule_child_candidates(conn, article["title"], article["summary"], ["知识产权"])
        self.assertFalse(any(item["name"] == "专利" for item in candidates))

    def test_local_suggestion_scan_collects_evidence_only_and_respects_dismissals(self):
        first = self._article("项目笔记甲", "笔记甲")
        second = self._article("项目笔记乙", "<p>中标通知书与招标流程</p>")
        self._article("建设工程招标丙", "笔记丙")
        excluded = self._article("建设工程招标丁", "笔记丁")
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains='[]'")
            conn.execute("UPDATE articles SET domains=? WHERE id IN (?,?)", (json.dumps(["建设工程"]), first, second))
            conn.execute("UPDATE articles SET summary='招标程序' WHERE id=?", (first,))
            conn.execute("UPDATE articles SET excluded_auto_domains=? WHERE id=?", (json.dumps(["建设工程"]), excluded))
            conn.execute("UPDATE domain_classification_jobs SET status='done' WHERE article_id=?", (first,))

        def classifications():
            with main.get_db() as conn:
                return {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY 1")]
                        for table in ("articles", "domain_classification_jobs", "domain_taxonomy", "article_subcategory_choices")}

        before = classifications()
        scan = "/api/domains/suggestions/scan"
        status = "/api/domains/discovery-status"
        page = "/api/domains/suggestions/page"
        with patch.object(main, "_call_ai_with_fallback") as ai:
            batch = self.client.post(scan, params={"limit": 1}).json()
            self.assertEqual(batch, {"scanned": 1, "next_after_id": first, "has_more": True})
            self.assertEqual(self.client.get(status).json()["single_suggestions"], 1)
            self.assertEqual(self.client.get(page).json()["total"], 0)
            batch = self.client.post(scan, params={"after_id": first, "limit": 3}).json()
            self.assertEqual(batch, {"scanned": 3, "next_after_id": excluded, "has_more": False})
            self.assertEqual(self.client.post(scan).json()["scanned"], 4)
            ai.assert_not_called()
        progress = self.client.get(status).json()
        self.assertEqual((progress["single_suggestions"], progress["pending_suggestions"]), (0, 1))
        self.assertEqual(self.client.get(page, params={"filter": "roots"}).json()["total"], 0)
        suggestion, = self.client.get(page, params={"filter": "children"}).json()["items"]
        self.assertEqual(suggestion["name"], "招标投标")
        self.assertEqual(suggestion["support_count"], 3)
        self.assertEqual(suggestion["example_titles"], ["项目笔记甲", "项目笔记乙"])
        self.client.post(f"/api/domains/suggestions/{suggestion['id']}/dismiss")
        self.client.post(scan)
        self.assertEqual(self.client.get(page).json()["total"], 0)
        self.assertEqual(classifications(), before)

    def test_single_suggestion_needs_another_title_in_the_same_domain(self):
        first = self._article("工程保险责任笔记", "笔记甲")
        other = self._article("工程保险责任的范围", "笔记乙")
        excluded = self._article("工程保险责任争议", "笔记丙")
        self._article("工程保险问题", "仅在正文提及工程保险责任")
        matched = self._article("工程保险责任与电子签章争议", "笔记丁")
        with main.get_db() as conn:
            parent = conn.execute("SELECT id FROM domain_taxonomy WHERE name='建设工程'").fetchone()[0]
            conn.execute("UPDATE articles SET domains=?", (json.dumps(["建设工程"]),))
            conn.execute("UPDATE articles SET domains=? WHERE id=?", (json.dumps(["合同法"]), other))
            conn.execute("UPDATE articles SET excluded_auto_domains=domains WHERE id=?", (excluded,))
            suggest = main.domain_taxonomy_module.suggest
            topic = suggest(conn, "工程保险责任", parent, first, ["保险"])
            suggest(conn, "电子签章", None, first, ["签章"])
            suggest(conn, "争议", parent, first, [])
        page = "/api/domains/suggestions/page"
        scan = "/api/domains/suggestions/scan"
        batch = self.client.post(scan, params={"limit": 4}).json()
        self.assertEqual(self.client.get(page).json()["total"], 0)
        item, = self.client.get(page, params={"filter": "single", "q": "工程保险"}).json()["items"]
        self.assertEqual((item["id"], item["support_count"], item["example_titles"]), (topic, 1, ["工程保险责任笔记"]))
        self.assertEqual(self.client.post(f"/api/domains/suggestions/{topic}/approve").status_code, 409)
        self.client.post(scan, params={"after_id": batch["next_after_id"]})
        self.client.post(scan)
        items = self.client.get(page).json()["items"]
        self.assertEqual({item["name"]: item["support_count"] for item in items}, {"工程保险责任": 2, "电子签章": 2})
        remaining, = self.client.get(page, params={"filter": "single"}).json()["items"]
        self.assertEqual(remaining["name"], "争议")
        with main.get_db() as conn:
            self.assertEqual([row[0] for row in conn.execute(
                "SELECT article_id FROM domain_suggestion_articles WHERE suggestion_id=? ORDER BY article_id", (topic,)
            )], [first, matched])

    def test_single_list_and_scan_skip_historical_existing_or_suppressed_topics(self):
        first = self._article("专题笔记", "笔记甲")
        self._article("工程保险责任、工程保险鉴定、电子签章与工程保险赔付", "笔记乙")
        with main.get_db() as conn:
            parent = conn.execute("SELECT id FROM domain_taxonomy WHERE name='建设工程'").fetchone()[0]
            conn.execute("UPDATE articles SET domains=?", (json.dumps(["建设工程"]),))
            suggest = main.domain_taxonomy_module.suggest
            suggest(conn, "工程保险责任", parent, first, [])
            suggest(conn, "工程保险鉴定", parent, first, [])
            suggest(conn, "电子签章", None, first, [])
            ignored = suggest(conn, "工程保险赔付", parent, first, [])
            conn.execute("INSERT INTO domain_taxonomy(name,parent_id,created_at) VALUES ('工程保险责任',?,'2026-01-01')", (parent,))
            conn.execute("INSERT INTO domain_taxonomy_suppressed_children VALUES (?,'工程保险鉴定')", (parent,))
            conn.execute("INSERT INTO domain_taxonomy_suppressed_roots VALUES ('电子签章')")
        self.client.post(f"/api/domains/suggestions/{ignored}/dismiss")
        self.client.post("/api/domains/suggestions/scan")
        self.assertEqual(self.client.get("/api/domains/suggestions/page?filter=single").json()["total"], 0)
        self.assertEqual(self.client.get("/api/domains/discovery-status").json()["single_suggestions"], 0)
        self.assertEqual(self.client.get("/api/domains/suggestions/page").json()["total"], 0)

    def test_suggestion_articles_report_only_visible_matches_and_effective_same_named_labels(self):
        name = "工程保险责任"
        first = self._article("工程保险责任专题", "正文提到工程保险责任")
        second = self._article("相关笔记乙", "工程保险责任讨论")
        third = self._article("相关笔记丙", "<p>工程保险责任的范围。</p>")
        fourth = self._article("相关笔记丁", '<p title="工程保险责任">过往笔记</p>')
        with main.get_db() as conn:
            roots = dict(conn.execute("SELECT name,id FROM domain_taxonomy WHERE parent_id IS NULL"))
            conn.execute("UPDATE articles SET domains=?", (json.dumps(["建设工程", "合同法"]),))
            conn.execute("UPDATE articles SET summary=? WHERE id IN (?,?)", (name, first, second))
            conn.execute("UPDATE articles SET excluded_auto_domains=? WHERE id=?", (json.dumps(["合同法"]), fourth))
            for article in (first, second, third, fourth):
                topic = main.domain_taxonomy_module.suggest(conn, name, roots["建设工程"], article, [])
        row, = self.client.get("/api/domains/suggestions/page").json()["items"]
        self.assertEqual(row["other_parents"], [])
        self.assertEqual(row["example_articles"], [{"id": first, "title": "工程保险责任专题"},
                                                   {"id": second, "title": "相关笔记乙"}])
        self.assertEqual(row["example_titles"], ["工程保险责任专题", "相关笔记乙"])
        with main.get_db() as conn:
            children = [conn.execute(
                "INSERT INTO domain_taxonomy(name,parent_id,created_at) VALUES (?,?,'2026-01-01')",
                (name, roots[domain])).lastrowid for domain in ("合同法", "公司法")]
            conn.executemany("INSERT INTO article_subcategory_choices VALUES (?,?,?)", [
                (first, children[0], "manual"), (first, children[1], "auto"),
                (second, children[0], "excluded"), (third, children[0], "auto"), (fourth, children[0], "auto")
            ])
        self.assertEqual(self.client.get("/api/domains/suggestions/page").json()["items"], [])
        self.assertEqual(self.client.get("/api/domains/discovery-status").json()["pending_suggestions"], 0)
        self.assertEqual(self.client.post(f"/api/domains/suggestions/{topic}/approve").status_code, 409)
        url = f"/api/domains/suggestions/{topic}/articles"
        start = self.client.get(url, params={"limit": 2}).json()
        end = self.client.get(url, params={"offset": 2, "limit": 2}).json()
        self.assertEqual(start["total"], 4)
        self.assertTrue(start["has_more"])
        self.assertFalse(end["has_more"])
        evidence = start["items"] + end["items"]
        self.assertEqual([item["id"] for item in evidence], [first, second, third, fourth])
        self.assertEqual([item["match_source"] for item in evidence], ["标题含主题名", "摘要含主题名", "正文含主题名", "历史推荐记录"])
        self.assertEqual([item["existing_paths"] for item in evidence], [["合同法 › 工程保险责任"], [], ["合同法 › 工程保险责任"], []])
        self.assertTrue(all(set(item) == {"id", "title", "match_source", "existing_paths"} for item in evidence))
        self.assertEqual(self.client.get(url, params={"limit": 51}).status_code, 422)
        self.client.post(f"/api/domains/suggestions/{topic}/dismiss")
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_suggestion_review_page_filters_and_paginates(self):
        root = next(item for item in self.client.get("/api/domains").json() if item["domain"] == "建设工程")
        first_id = self._article(title="工程款争议甲")
        second_id = self._article(title="工程款争议乙", content="建设工程施工合同的另一项工程款付款争议。")
        with main.get_db() as conn:
            main.domain_taxonomy_module.suggest(conn, "工程价款结算", root["id"], first_id, ["工程价款"])
            main.domain_taxonomy_module.suggest(conn, "工程价款结算", root["id"], second_id, ["工程价款"])
            main.domain_taxonomy_module.suggest(conn, "工期索赔", root["id"], second_id, ["工期"])
            self.assertIsNone(main.domain_taxonomy_module.suggest(
                conn, "民事诉讼举证责任分配与高度盖然性证明标准", root["id"], first_id, ["举证责任"]))
            # Historical proposals created before the stricter rule remain in
            # storage, but cannot be shown or approved as taxonomy nodes.
            legacy = conn.execute(
                "INSERT INTO domain_suggestions(name,parent_id,article_id,created_at) VALUES (?,?,?,?)",
                ("民事诉讼举证责任分配与高度盖然性证明标准", root["id"], first_id, "2026-01-01"),
            ).lastrowid
            for article_id in (first_id, second_id):
                conn.execute("INSERT INTO domain_suggestion_articles(suggestion_id,article_id) VALUES (?,?)",
                             (legacy, article_id))
            conn.commit()
        page = self.client.get("/api/domains/suggestions/page", params={"filter": "supported", "limit": 1}).json()
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["items"][0]["support_count"], 2)
        self.assertFalse(page["has_more"])
        page = self.client.get("/api/domains/suggestions/page", params={"q": "建设工程", "limit": 1}).json()
        self.assertEqual(page["total"], 1)
        self.assertFalse(page["has_more"])
        self.assertEqual(len(self.client.get("/api/domains/suggestions/page", params={"q": "建设工程", "offset": 1}).json()["items"]), 0)
        self.assertEqual(self.client.get("/api/domains/suggestions/page", params={"q": "工程 价款"}).json()["total"], 1)
        self.assertEqual(len(self.client.get("/api/domains/suggestions").json()), 1)
        with main.get_db() as conn:
            single = conn.execute("SELECT id FROM domain_suggestions WHERE name='工期索赔'").fetchone()[0]
        self.assertEqual(self.client.post(f"/api/domains/suggestions/{single}/approve").status_code, 409)
        self.assertEqual(self.client.post(f"/api/domains/suggestions/{legacy}/approve").status_code, 409)
        self.client.post("/api/domains/categories", json={"name": "工期索赔", "parent_id": root["id"]})
        self.assertEqual(self.client.get("/api/domains/discovery-status").json()["single_suggestions"], 0)

    def test_approval_includes_evidence_found_in_unclassified_articles(self):
        first = self._article("建设工程招标甲", "建设工程招标公告")
        self._article("建设工程招标乙", "建设工程招标程序")
        other = self._article("其他笔记", "无关主题")
        blocked = self._article("建设工程招标丙", "排除的文章")
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains='[]'")
            conn.execute("UPDATE domain_classification_jobs SET status='done'")
        self.client.post("/api/domains/suggestions/scan")
        rows = self.client.get("/api/domains/suggestions/page").json()["items"]
        suggestion = next(row for row in rows if row["name"] == "招标投标")
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET excluded_auto_domains=? WHERE id=?", (json.dumps(["建设工程"]), blocked))
            conn.execute("UPDATE articles SET domains=? WHERE id=?", (json.dumps(["建设工程"]), other))
        result = self.client.post(f"/api/domains/suggestions/{suggestion['id']}/approve").json()
        self.assertEqual(result["linked"], 2)
        self.assertIn(result["id"], self.client.get(f"/api/articles/{first}").json()["subcategory_ids"])
        for aid in [other, blocked]:
            self.assertNotIn(result["id"], self.client.get(f"/api/articles/{aid}").json()["subcategory_ids"])
        with main.get_db() as conn:
            self.assertEqual({row[0] for row in conn.execute("SELECT status FROM domain_classification_jobs")}, {"done"})

    def test_suggestion_approval_rejects_changed_support_even_at_same_count(self):
        ids = [self._article("匿名主题" + suffix, "讨论" + suffix) for suffix in "甲乙丙"]
        with main.get_db() as conn:
            parent = conn.execute("SELECT id FROM domain_taxonomy WHERE name='建设工程'").fetchone()[0]
            for aid in ids[:2]:
                sid = main.domain_taxonomy_module.suggest(conn, "合同备案", parent, aid, [])
        url = f"/api/domains/suggestions/{sid}"
        def current():
            return self.client.get("/api/domains/suggestions/page").json()["items"][0]
        first = current()
        with main.get_db() as conn:
            main.domain_taxonomy_module.suggest(conn, "合同备案", parent, ids[2], [])
            conn.execute("DELETE FROM domain_suggestion_articles WHERE suggestion_id=? AND article_id=?", (sid, ids[1]))
        stale = self.client.post(url + "/approve", json={"review_key": first.get("review_key")})
        self.assertEqual(stale.status_code, 409, stale.text)
        second = current()
        self.assertEqual(second["support_count"], 2)
        self.assertNotEqual(second["review_key"], first["review_key"])
        self.assertEqual(self.client.get(url + "/articles?limit=1").json()["review_key"], second["review_key"])
        with main.get_db() as conn:
            self.assertIsNone(conn.execute("SELECT id FROM domain_taxonomy WHERE name='合同备案'").fetchone())
            conn.execute("UPDATE domain_taxonomy SET name='新领域名' WHERE id=?", (parent,))
        self.assertEqual(self.client.post(url + "/approve", json={"review_key": second["review_key"]}).status_code, 409)
        result = self.client.post(url + "/approve", json={"review_key": current()["review_key"]}).json()
        self.assertEqual(result["linked"], 2)
        for aid in ids:
            self.assertEqual(result["id"] in self.client.get(f"/api/articles/{aid}").json()["subcategory_ids"], aid != ids[1])

    def test_bad_apply_payload_cannot_start_an_implicit_full_batch(self):
        self._article()
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains='[]'")
        for payload in ({}, {"seleted": []}, {"limit": False}, {"limit": -1}, {"after_id":"invalid"}, {"after_id": -1}):
            self.assertEqual(self.client.post("/api/domains/reclassify/apply", json=payload).status_code, 400, payload)
        with main.get_db() as conn:
            self.assertEqual(conn.execute("SELECT domains FROM articles").fetchone()[0], "[]")

    def test_historical_single_article_phrases_form_one_reusable_topic(self):
        first_id = self._article(title="民事举证案例甲", content="关于举证责任分配的讨论。")
        second_id = self._article(title="民事举证案例乙", content="关于高度盖然性的讨论。")
        with main.get_db() as conn:
            for article_id, name in ((first_id, "举证责任分配"),
                                     (second_id, "民事诉讼举证责任分配与高度盖然性证明标准")):
                row_id = conn.execute(
                    "INSERT INTO domain_suggestions(name,parent_id,article_id,created_at) VALUES (?,NULL,?,?)",
                    (name, article_id, "2026-01-01"),
                ).lastrowid
                conn.execute("INSERT INTO domain_suggestion_articles(suggestion_id,article_id) VALUES (?,?)",
                             (row_id, article_id))
            main.domain_taxonomy_module.backfill_reusable_suggestions(conn)
            main.domain_taxonomy_module.backfill_reusable_suggestions(conn)
            conn.commit()
        page = self.client.get("/api/domains/suggestions/page").json()
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["items"][0]["name"], "民事诉讼")
        self.assertEqual(page["items"][0]["support_count"], 2)
        self.assertEqual(self.client.get("/api/domains/suggestions/page", params={"filter": "children"}).json()["total"], 0)
        self.assertEqual(self.client.post(
            f"/api/domains/suggestions/{page['items'][0]['id']}/approve").status_code, 200)

    def test_all_predefined_domains_have_child_discovery_rules(self):
        self.assertFalse(set(main.LEGAL_DOMAINS_V2) - set(main.domain_taxonomy_module.CHILD_TOPIC_RULES))

    def test_missing_domains_discover_history_and_keep_manual_choices(self):
        topics = [("民事诉讼法", "举证责任分配", "证据与证明"),
                  ("民商事审判", "裁判说理方法", "裁判文书与说理"),
                  ("物权", "善意取得认定", "善意取得"),
                  ("刑事法律", "认罪认罚实务", "定罪与量刑"),
                  ("侵权责任", "医疗损害责任", "医疗损害责任"),
                  ("婚姻家事", "子女抚养权", "子女抚养"),
                  ("执行异议与复议", "执行异议之诉", "执行异议之诉"),
                  ("审判监督程序（再审程序）", "再审申请审查", "再审申请与审查")]
        articles = [(root_name, title, self._article(title=title + suffix, content=title + suffix + "专题讨论"))
                    for root_name, title, topic in topics for suffix in ("甲", "乙")]
        with main.get_db() as conn:
            for root_name, title, article_id in articles:
                main.domain_taxonomy_module.ensure_roots(conn, [root_name])
                conn.execute("UPDATE articles SET domains=?,summary=? WHERE id=?",
                             (json.dumps([root_name]), title, article_id))
            conn.commit()
            before = list(conn.execute("SELECT domains,manual_domains,excluded_auto_domains FROM articles"))
            main.domain_taxonomy_module.backfill_child_topic_coverage(conn)
            main.domain_taxonomy_module.backfill_child_topic_coverage(conn)
            after = list(conn.execute("SELECT domains,manual_domains,excluded_auto_domains FROM articles"))
            self.assertEqual([tuple(row) for row in before], [tuple(row) for row in after])
            conn.commit()
        suggestions = self.client.get("/api/domains/suggestions").json()
        for root_name, title, topic in topics:
            with self.subTest(root=root_name):
                item = next(row for row in suggestions if row["parent_name"] == root_name and row["name"] == topic)
                self.assertEqual(item["support_count"], 2)
                root = next(row for row in self.client.get("/api/domains").json() if row["domain"] == root_name)
                self.assertEqual(root["children"], [])

    def test_one_matching_domain_does_not_skip_another_domain_ai(self):
        article_id = self._article(title="工程款与特殊刑事程序", content="建设工程工程款与刑事法律程序的交叉分析。")
        roots = self.client.get("/api/domains").json()
        criminal = next(row for row in roots if row["domain"] == "刑事法律")
        construction = next(row for row in roots if row["domain"] == "建设工程")
        child = self.client.post("/api/domains/categories", json={"name": "工程价款", "parent_id": construction["id"],
                                                                  "keywords": ["工程款"]}).json()
        criminal_child = self.client.post("/api/domains/categories", json={"name": "刑事程序专题", "parent_id": criminal["id"],
                                                                           "keywords": ["刑事程序专题"]}).json()
        async def ai(*args, **kwargs):
            return {"choices": [{"message": {"content": json.dumps({"domains": ["刑事法律"],
                         "subcategories": [criminal_child["id"]]})}, "finish_reason": "stop"}]}, "test"
        with patch.object(main, "classify_domains", return_value=["建设工程", "刑事法律"]), \
             patch.object(main, "_call_ai_with_fallback", side_effect=ai) as called:
            asyncio.run(main._classify_queued_article(article_id))
        self.assertEqual(called.call_count, 1)
        detail = self.client.get(f"/api/articles/{article_id}").json()
        self.assertEqual(set(detail["domains"]), {"建设工程", "刑事法律"})
        self.assertEqual(set(detail["subcategory_ids"]), {child["id"], criminal_child["id"]})

    def test_accepted_historical_root_child_matches_automatically(self):
        with main.get_db() as conn:
            main.domain_taxonomy_module.ensure_roots(conn, ["民事诉讼法"])
            conn.commit()
        root = next(row for row in self.client.get("/api/domains").json() if row["domain"] == "民事诉讼法")
        child = self.client.post("/api/domains/categories", json={"name": "证据与证明", "parent_id": root["id"],
                                                                  "keywords": ["举证责任"]}).json()
        article_id = self._article(title="民事案件举证责任分配", content="举证责任分配的证据规则。")
        asyncio.run(main._classify_queued_article(article_id))
        detail = self.client.get(f"/api/articles/{article_id}").json()
        self.assertIn("民事诉讼法", detail["domains"])
        self.assertIn(child["id"], detail["subcategory_ids"])

    def _legacy_duplicate(self):
        roots = {row["domain"]: row["id"] for row in self.client.get("/api/domains").json()}
        with main.get_db() as conn:
            return [conn.execute("""INSERT INTO domain_taxonomy(name,parent_id,created_at)
                                    VALUES ('执行异议之诉',?,'2026-01-01')""", (roots[name],)).lastrowid
                    for name in ("强制执行", "执行异议与复议")]

    def test_duplicate_review_merges_only_confirmed_links_and_preserves_modes(self):
        source, target = self._legacy_duplicate()
        a, b, c, d = [self._article("执行异议之诉" + suffix, "正文" + suffix) for suffix in "甲乙丙丁"]
        with main.get_db() as conn:
            prior = conn.execute("""INSERT INTO domain_suggestions(name,parent_id,status,created_at)
                                    SELECT name,parent_id,'approved','2026-01-01' FROM domain_taxonomy WHERE id=?""", (source,)).lastrowid
            conn.execute("INSERT INTO domain_suggestion_articles VALUES (?,?)", (prior, b))
            for aid, roots in [(a, ["强制执行"]), (b, ["强制执行", "执行异议与复议"]),
                               (c, ["执行异议与复议"]), (d, [])]:
                conn.execute("UPDATE articles SET domains=? WHERE id=?", (json.dumps(roots), aid))
            conn.executemany("INSERT INTO article_subcategory_choices VALUES (?,?,?)", [
                (a, source, "auto"), (b, source, "manual"), (b, target, "auto"),
                (c, target, "manual"), (d, source, "excluded")])
            conn.execute("UPDATE domain_classification_jobs SET status='done'")
            for aid in (b, d):
                row = conn.execute("SELECT * FROM articles WHERE id=?", (aid,)).fetchone()
                choice = main.domain_taxonomy_module.classification_target(conn, row, ["执行异议与复议"], [target])
                self.assertNotIn(target, choice["children"])
        def children():
            return {child["id"]: child for root in self.client.get("/api/domains").json() for child in root["children"]}
        self.assertEqual(children()[source]["merge_target"]["id"], target)
        url = "/api/domains/categories/merge-preview"
        plan = self.client.get(url, params={"source_id":source, "limit":2}).json()
        self.assertEqual([plan[key] for key in ["incoming", "overlap", "total", "conflicts"]], [1, 1, 3, 0])
        self.assertTrue(plan["has_more"])
        self.assertEqual([row["id"] for row in plan["items"]], [b, a])
        self.assertEqual(plan["original_count"], 1)
        self.assertTrue(plan["items"][0]["original"])
        self.assertEqual(self.client.get(url, params={"source_id":source, "offset":2}).json()["items"][0]["id"], c)
        self.assertEqual(self.client.get(url, params={"source_id":target}).status_code, 409)
        merge = "/api/domains/categories/merge"
        self.assertEqual(self.client.post(merge, json=dict(plan, target_id=source)).status_code, 409)
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET title='核对后标题变化' WHERE id=?", (a,))
            conn.execute("UPDATE domain_classification_jobs SET status='done'")
        self.assertEqual(self.client.post(merge, json=plan).status_code, 409)
        self.assertIn(source, children())
        plan = self.client.get(url, params={"source_id":source}).json()
        result = self.client.post(merge, json=plan)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["count"], 3)
        self.assertEqual(result.json()["domain_count"], 3)
        self.assertNotIn(source, children())
        self.assertEqual(children()[target]["merged_ids"], [source])
        self.assertEqual(children()[target]["count"], 3)
        with main.get_db() as conn:
            self.assertEqual(dict(conn.execute("SELECT article_id,mode FROM article_subcategory_choices WHERE subcategory_id=?", (target,))),
                             {a:"auto", b:"manual", c:"manual", d:"excluded"})
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 4)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM domain_classification_jobs WHERE status='queued'").fetchone()[0], 0)
        self.assertCountEqual(self.client.get(f"/api/articles/{a}").json()["domains"], ["强制执行", "执行异议与复议"])
        self.assertEqual(self.client.get("/api/articles", params={"subcategory_id":target}).json()["total"], 3)

    def test_exclusion_blocks_merge_and_same_topic_cannot_return(self):
        source, target = self._legacy_duplicate()
        aid = self._article("执行异议之诉", "案例")
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains=?", (json.dumps(["强制执行"]),))
            conn.executemany("INSERT INTO article_subcategory_choices VALUES (?,?,?)", [
                (aid, source, "auto"), (aid, target, "excluded")])
            roots = dict(conn.execute("SELECT name,id FROM domain_taxonomy WHERE parent_id IS NULL"))
            self.assertIsNone(main.domain_taxonomy_module.suggest(conn,"执行异议之诉",roots["强制执行"],aid,[]))
        url = "/api/domains/categories"
        plan = self.client.get(url + "/merge-preview", params={"source_id":source}).json()
        self.assertEqual(plan["conflicts"], 1)
        self.assertEqual(self.client.post(url + "/merge", json=plan).status_code, 409)
        self.assertIn(source, self.client.get(f"/api/articles/{aid}").json()["subcategory_ids"])
        for name in ["执行异议 之诉", "许可执行之诉", "案外人执行异议之诉"]:
            self.assertEqual(self.client.post(url, json={"name":name, "parent_id":roots["合同法"]}).status_code, 409)
        other = self.client.post(url, json={"name":"其他主题", "parent_id":roots["合同法"]}).json()["id"]
        self.assertEqual(self.client.put(f"{url}/{other}/rename", json={"name":"执行异议之诉"}).status_code, 409)
        self.assertEqual(self.client.post(url, json={"name":"待分类"}).status_code, 400)

    def test_historical_terms_and_model_output_cannot_expand_incidental_topics(self):
        with main.get_db() as conn:
            main.domain_taxonomy_module.ensure_roots(conn, ["民事诉讼法", "民商事审判", "物权"])
            roots = dict(conn.execute("SELECT name,id FROM domain_taxonomy WHERE parent_id IS NULL"))
            cid = conn.execute("""INSERT INTO domain_taxonomy(name,parent_id,keywords_json,created_at)
                                  VALUES ('股权让与担保',?,?,'2026-01-01')""", (roots["公司法"],json.dumps(["股权"]))).lastrowid
        primary = self._article("公司法中的股权代持", "司法解释相关讨论。")
        aid = self._article("公司法中的股权问题", "司法解释的解读。")
        async def ai(*args, **kwargs):
            payload = {"domains":["公司法","物权","民事诉讼法","民商事审判"],"subcategories":[cid]}
            return {"choices":[{"message":{"content":json.dumps(payload)},"finish_reason":"stop"}]}, "test"
        with patch.object(main, "_call_ai_with_fallback", side_effect=ai) as called:
            asyncio.run(main._classify_queued_article(primary))
            self.assertEqual(called.call_count, 0)
            asyncio.run(main._classify_queued_article(aid))
        self.assertEqual(called.call_count, 1)
        for article_id in (primary, aid):
            result = self.client.get(f"/api/articles/{article_id}").json()
            self.assertEqual(result["domains"], ["公司法"])
            self.assertEqual(result["subcategory_ids"], [])
        with main.get_db() as conn:
            row = dict(conn.execute("SELECT * FROM articles WHERE id=?", (aid,)).fetchone())
            for title in ["行政诉讼中的举证责任","仲裁协议管辖权异议","刑事案件的证明标准"]:
                self.assertNotIn("民事诉讼法", main._rule_domain_proposal(conn, dict(row,title=title))["domains"])
            for title, name in [("第三人撤销之诉","民事诉讼法"), ("土地承包经营权","物权")]:
                self.assertIn(name, main._rule_domain_proposal(conn, dict(row,title=title))["domains"])
            self.assertEqual(main._rule_domain_proposal(conn, dict(row,title="案外人执行异议申请"))["domains"], ["执行异议与复议"])

    def test_model_response_does_not_overwrite_concurrent_edit(self):
        aid = self._article("公司法研究", "专题讨论")
        async def ai(*args, **kwargs):
            with main.get_db() as conn:
                conn.execute("UPDATE articles SET title='新文章标题',domains='[]' WHERE id=?", (aid,))
            return {"choices":[{"message":{"content":'{"domains":["公司法"]}'},"finish_reason":"stop"}]}, "test"
        with patch.object(main, "_call_ai_with_fallback", side_effect=ai) as called:
            asyncio.run(main._classify_queued_article(aid))
        self.assertEqual(called.call_count,1)
        with main.get_db() as conn:
            self.assertEqual(conn.execute("SELECT domains FROM articles WHERE id=?", (aid,)).fetchone()[0], "[]")
            self.assertEqual(conn.execute("SELECT status FROM domain_classification_jobs WHERE article_id=?", (aid,)).fetchone()[0], "queued")

    def test_home_catalog_reads_during_an_unrelated_write(self):
        aid = self._article()
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains=? WHERE id=?", (json.dumps(["示例新领域"]), aid))
        catalog = self.client.get("/api/domains").json()
        self.assertEqual(next(row["count"] for row in catalog if row["domain"] == "示例新领域"), 1)
        with main.get_db() as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE articles SET domains='[]' WHERE id=?", (aid,))
            self.assertEqual(self.client.get("/api/domains").json(), catalog)
            writer.rollback()

    def test_home_article_list_only_includes_snippets_for_body_search(self):
        self._article(content="<p>验收记录已归档。</p>")
        for params, expected in [({}, []), ({"q": "价款", "search_scope": "title"}, []),
                                 ({"q": "记录", "search_scope": "content"}, ["验收记录已归档。"])]:
            with self.subTest(params=params):
                article = self.client.get("/api/articles", params=params).json()["articles"][0]
                self.assertNotIn("content", article)
                self.assertEqual([s["text"] for s in article["content_snippets"]], expected)

    def test_sidebar_count_matches_exact_parent_and_child_filter(self):
        root = self.client.post("/api/domains/categories", json={"name": "专题_%", "keywords": []}).json()
        child = self.client.post("/api/domains/categories", json={"name": "专题主题", "parent_id": root["id"]}).json()
        ids = [self._article(title="匿名计数案例" + str(i), content="独立样本内容" + str(i)) for i in range(4)]
        with main.get_db() as conn:
            # Escaped Unicode JSON and SQL wildcard characters are legitimate domain names.
            for i, domains in enumerate(([root["name"], root["name"]], ["专题_甲"], [], [root["name"]])):
                conn.execute("UPDATE articles SET domains=? WHERE id=?", (json.dumps(domains), ids[i]))
                conn.execute("INSERT INTO article_subcategory_choices VALUES (?,?,?)",
                             (ids[i], child["id"], "excluded" if i == 3 else "manual"))
            conn.commit()
        domain = next(row for row in self.client.get("/api/domains").json() if row["id"] == root["id"])
        self.assertEqual(domain["count"], 2)
        self.assertEqual(domain["children"][0]["count"], 1)
        parent_list = self.client.get("/api/articles", params={"domain": root["name"]}).json()
        child_list = self.client.get("/api/articles", params={"domain": root["name"], "subcategory_id": child["id"]}).json()
        self.assertEqual(parent_list["total"], domain["count"])
        self.assertEqual(child_list["total"], domain["children"][0]["count"])
        self.assertEqual([article["id"] for article in child_list["articles"]], [ids[0]])


class DomainRuleReasonTests(unittest.TestCase):
    def _explain(self, text):
        expected = main.classify_domains(text)
        reasons = {}
        self.assertEqual(main.classify_domains(text, reasons=reasons), expected)
        self.assertEqual(set(reasons), set(main.LEGAL_DOMAINS_V2) - set(expected))
        return reasons

    def test_reasons_follow_the_first_unmet_rule_without_changing_labels(self):
        cases = [
            ("债权申报", "破产法", ("债权申报", "破产清算")),
            ("保证人保证人", "担保合同", ("1 种", "2 种")),
            ("甲" * 50 + "破产和解", "破产法", ("破产和解", "1 次", "40 字")),
            ("甲" * 9000 + "建设工程建设工程", "建设工程", ("每千字", "1.5 分")),
            ("甲" * 150 + "合同解除合同解除", "合同法", ("10 分", "12 分")),
            ("刑民交叉刑民交叉", "刑民交叉", ("民商事关键词", "8 次", "6 种")),
            ("合同" * 8, "刑民交叉", ("刑事", "次数不足")),
            ("普通笔记", "刑民交叉", ("两方面",)),
        ]
        for text, domain, details in cases:
            with self.subTest(domain=domain, details=details):
                reason = self._explain(text)[domain]
                for detail in details:
                    self.assertIn(detail, reason)
        with patch.dict(main.LEGAL_DOMAINS_V2["担保合同"], {"min_category_hits": 2}):
            self.assertIn("2 类", self._explain("保证合同与保证责任")["担保合同"])
        self.assertNotIn("刑民交叉", self._explain("刑民交叉刑民交叉" + "合同" * 8))

    def test_ranked_out_domain_and_existing_reasons(self):
        text = "建设工程，强制执行，公司法，仲裁庭，合同效力，著作权"
        reasons = self._explain(text)
        self.assertTrue(any("第 6" in reason and "前 5" in reason for reason in reasons.values()))
        existing = {"原有说明": "保留"}
        main.classify_domains(text, reasons=existing)
        self.assertEqual(existing, {"原有说明": "保留"})


if __name__ == "__main__":
    unittest.main()

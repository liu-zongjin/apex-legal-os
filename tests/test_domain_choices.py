"""Article metadata changes preserve the origin of untouched classifications."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import article_catalog, main
from backend.domain_taxonomy import apply_classification


class ArticleDomainChoiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        database = patch.object(main, "DB_PATH", Path(tmp.name) / "choices.db")
        database.start()
        self.addCleanup(database.stop)
        main.init_db()
        main._SOURCE_MONITOR.refresh()
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        with main.get_db() as conn:
            roots = dict(conn.execute("SELECT name,id FROM domain_taxonomy WHERE parent_id IS NULL"))
            self.first, self.second, self.other = [
                conn.execute("INSERT INTO domain_taxonomy(name,parent_id,created_at) VALUES (?,?,'2026-01-01')",
                             (name, roots[root])).lastrowid
                for name, root in (("甲主题", "公司法"), ("乙主题", "公司法"), ("丙主题", "建设工程"))
            ]
            self.aid = conn.execute("""INSERT INTO articles
                (title,content,domains,manual_domains,excluded_auto_domains,tags,source_type,created_at)
                VALUES ('匿名笔记','正文','["公司法","合同法"]','["合同法"]','["建设工程"]',
                        '["作者:示例"]','file','2026-01-01')""").lastrowid
            conn.execute("""UPDATE domain_classification_jobs SET content_hash='processed',
                            auto_domains_json='["公司法","合同法"]' WHERE article_id=?""", (self.aid,))
            conn.executemany("INSERT INTO article_subcategory_choices VALUES (?,?,?)", [
                (self.aid, self.first, "auto"), (self.aid, self.second, "excluded")
            ])
        self.path = f"/api/articles/{self.aid}"

    def tags(self, **changes):
        return self.client.put(self.path + "/tags",
                               data={"tags": '["重点"]', **{k: json.dumps(v) for k, v in changes.items()}})

    def choices(self):
        with main.get_db() as conn:
            return dict(conn.execute(
                "SELECT subcategory_id,mode FROM article_subcategory_choices WHERE article_id=?", (self.aid,)))

    def test_tag_only_and_legacy_full_save_preserve_manual_and_excluded_roots(self):
        for payload in ({}, {"domains": ["公司法", "合同法"]}, {"domains": ["合同法", "公司法"]}):
            response = self.tags(**payload)
            self.assertEqual(response.status_code, 200, response.text)
            detail = self.client.get(self.path).json()
            self.assertEqual(detail["tags"], ["作者:示例", "重点"])
            self.assertEqual(detail["domains"], ["公司法", "合同法"])
            self.assertEqual(response.json()["domains"], detail["domains"])
            self.assertEqual(json.loads(detail["manual_domains"]), ["合同法"])
            self.assertEqual(json.loads(detail["excluded_auto_domains"]), ["建设工程"])
            self.assertEqual(self.choices(), {self.first: "auto", self.second: "excluded"})
        with main.get_db() as conn:
            apply_classification(conn, self.aid, ["建设工程"], [])
        self.assertEqual(self.client.get(self.path).json()["domains"], ["合同法"])

    def test_explicit_child_selection_unblocks_parent_without_promoting_retained_choices(self):
        result = self.client.put(self.path + "/subcategories", json={"ids": [self.first, self.other]})
        self.assertEqual(result.status_code, 200, result.text)
        detail = self.client.get(self.path).json()
        self.assertEqual(json.loads(detail["excluded_auto_domains"]), [])
        self.assertEqual(json.loads(detail["manual_domains"]), ["合同法", "建设工程"])
        self.assertEqual(self.choices(), {self.first: "auto", self.second: "excluded", self.other: "manual"})
        with main.get_db() as conn:
            apply_classification(conn, self.aid, [], [])
        self.assertEqual(self.client.get(self.path).json()["subcategory_ids"], [self.other])

    def test_concurrent_tag_change_survives_classification_save_and_blocks_stale_tag_edits(self):
        snapshot = {"original_tags": ["作者:示例"], "original_domains": ["公司法", "合同法"],
                    "original_subcategory_ids": [self.first]}
        self.assertEqual(self.tags(tags=["已更新"]).status_code, 200)
        stale = self.tags(**snapshot, tags=["旧窗口"], domains=["新专题"], subcategory_ids=[])
        self.assertEqual(stale.status_code, 409, stale.text)
        with main.get_db() as conn:
            self.assertIsNone(conn.execute("SELECT id FROM domain_taxonomy WHERE name='新专题'").fetchone())
        self.assertEqual(self.choices(), {self.first: "auto", self.second: "excluded"})
        saved = self.tags(**snapshot, tags=["作者:示例"], domains=["合同法"], subcategory_ids=[])
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["domains"], ["合同法"])
        self.assertEqual(saved.json()["tags"], ["作者:示例", "已更新"])
        self.assertEqual(self.client.get(self.path).json()["tags"], ["作者:示例", "已更新"])

    def test_new_root_checks_all_paths_and_registers_only_on_success(self):
        for reserved in ["综合法律", "待分类", "待 分类", "www.example.org"]:
            self.assertEqual(self.tags(domains=["公司法", "合同法", reserved]).status_code, 400)
        for addition in ["甲主题", "公司 法", "申请执行人执行异议之诉", "新专题法"]:
            failed = self.tags(domains=["公司法", "合同法", "新专题", addition])
            self.assertEqual(failed.status_code, 409, failed.text)
        with main.get_db() as conn:
            self.assertIsNone(conn.execute("SELECT id FROM domain_taxonomy WHERE name='新专题'").fetchone())
        saved = self.tags(domains=["公司法", "合同法", "新专题"])
        self.assertEqual(saved.status_code, 200, saved.text)
        with main.get_db() as conn:
            self.assertIsNotNone(conn.execute("SELECT id FROM domain_taxonomy WHERE name='新专题' AND parent_id IS NULL").fetchone())
        self.assertEqual(json.loads(self.client.get(self.path).json()["manual_domains"]), ["合同法", "新专题"])

    def test_restoring_parent_returns_the_same_visible_children_as_the_article(self):
        with main.get_db() as conn:
            conn.execute("INSERT INTO article_subcategory_choices VALUES (?,?,'manual')", (self.aid, self.other))
        self.assertEqual(self.client.get(self.path).json()["subcategory_ids"], [self.first])
        saved = self.tags(domains=["公司法", "合同法", "建设工程"])
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertCountEqual(saved.json()["subcategory_ids"], [self.first, self.other])
        self.assertEqual(saved.json()["subcategory_ids"], self.client.get(self.path).json()["subcategory_ids"])

    def test_classification_commit_between_queries_cannot_mix_parents_and_children(self):
        labels = article_catalog.article_subcategory_labels

        def reclassify_then_read(conn, article_ids):
            with main.get_db() as writer:
                apply_classification(writer, self.aid, ["建设工程"], [self.other])
            return labels(conn, article_ids)

        with main.get_db() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("UPDATE articles SET excluded_auto_domains='[]' WHERE id=?", (self.aid,))
        for url in (self.path, "/api/articles?domain=公司法", "/api/articles/offline-snapshot"):
            with main.get_db() as conn:
                apply_classification(conn, self.aid, ["公司法"], [self.first])
            with patch.object(article_catalog, "article_subcategory_labels", reclassify_then_read):
                result = self.client.get(url).json()
            article = result if url == self.path else result["articles"][0]
            self.assertEqual(article["domains"], ["公司法", "合同法"])
            self.assertEqual(article["subcategory_ids"], [self.first])
            self.assertEqual(self.client.get(self.path).json()["subcategory_ids"], [self.other])

    def test_atomic_edit_rejects_stale_or_inconsistent_children_before_changing_tags(self):
        original = {"original_domains": ["公司法", "合同法"], "original_subcategory_ids": [self.first]}
        for bad, status in [({"original_domains": []}, 409), ({"original_subcategory_ids": []}, 409),
                            ({"subcategory_ids": [True]}, 400), ({"subcategory_ids": [self.other]}, 400),
                            ({"subcategory_ids": [999]}, 400), ({"domains": "误填"}, 400)]:
            fields = {**original, "domains": ["公司法"], "subcategory_ids": [self.first], **bad}
            self.assertEqual(self.tags(**fields).status_code, status, bad)
            detail = self.client.get(self.path).json()
            self.assertEqual(detail["tags"], ["作者:示例"])
            self.assertEqual(detail["domains"], ["公司法", "合同法"])
            self.assertEqual(self.choices(), {self.first: "auto", self.second: "excluded"})
        saved = self.tags(**original, domains=["公司法", "建设工程"],
                          subcategory_ids=[self.first, self.second, self.other])
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertCountEqual(saved.json()["subcategory_ids"], [self.first, self.second, self.other])
        self.assertEqual(self.choices(), {self.first: "auto", self.second: "manual", self.other: "manual"})
        detail = self.client.get(self.path).json()
        self.assertEqual(json.loads(detail["manual_domains"]), ["建设工程"])
        self.assertEqual(json.loads(detail["excluded_auto_domains"]), ["合同法"])
        self.assertEqual(self.tags(domains=["建设工程"]).status_code, 200)
        self.assertEqual(self.choices(), {self.first: "excluded", self.second: "excluded", self.other: "manual"})

    def test_hidden_or_excluded_parent_never_leaks_child_to_search_offline_or_counts(self):
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET domains='[\"建设工程\",\"合同法\",\"合同法\"]' WHERE id=?", (self.aid,))
            conn.execute("INSERT INTO article_subcategory_choices VALUES (?,?,'auto')", (self.aid, self.other))
        for fields in ({"domain": "建设工程"}, {"subcategory_id": self.first}, {"subcategory_id": self.other},
                       {"domain": "合同法", "subcategory_id": self.first, "q": "匿名"}):
            self.assertEqual(self.client.get("/api/articles", params=fields).json()["total"], 0, fields)
        roots = self.client.get("/api/domains").json()
        self.assertEqual(next(root["count"] for root in roots if root["domain"] == "建设工程"), 0)
        self.assertEqual(sum(child["count"] for root in roots for child in root["children"]), 0)
        for article in (self.client.get(self.path).json(), self.client.get("/api/articles").json()["articles"][0],
                        self.client.get("/api/articles/offline-snapshot").json()["articles"][0]):
            self.assertEqual(article["domains"], ["合同法"])
            self.assertEqual(article["subcategory_ids"], [])
        self.assertEqual(self.client.get("/api/kb-stats").json()["domain_distribution"],
                         [{"domain": "合同法", "count": 1}])

    def test_legacy_domain_arrays_match_counts_filters_and_metadata(self):
        for names, excluded, visible in [
            (json.dumps(["　公司法 ", "公司法", "待 分类", None, True]), "", True),
            ('["公司法"]', json.dumps(["\t公司法\u2002"]), False),
            ('{"name":"公司法"}', "[]", False),
            ('"公司法"', "[]", False),
            ("bad-json", "[]", False),
        ]:
            with self.subTest(names=names, excluded=excluded):
                with main.get_db() as conn:
                    conn.execute("UPDATE articles SET domains=?,excluded_auto_domains=? WHERE id=?",
                                 (names, excluded, self.aid))
                detail = self.client.get(self.path).json()
                self.assertEqual(detail["domains"], ["公司法"] if visible else [])
                self.assertEqual(detail["subcategory_ids"], [self.first] if visible else [])
                self.assertEqual(self.tags().json()["subcategory_ids"], detail["subcategory_ids"])
                for fields in ({"domain": "公司法"}, {"subcategory_id": self.first}):
                    self.assertEqual(self.client.get("/api/articles", params=fields).json()["total"], int(visible))
                roots = self.client.get("/api/domains").json()
                root = next(root for root in roots if root["name"] == "公司法")
                self.assertEqual(root["count"], int(visible))
                self.assertEqual(sum(child["count"] for child in root["children"]), int(visible))

    def test_legacy_web_address_parent_does_not_expose_child_labels(self):
        with main.get_db() as conn:
            conn.execute("UPDATE domain_taxonomy SET name='https://example.org' WHERE name='公司法'")
            conn.execute("""UPDATE articles SET domains='["https://example.org"]' WHERE id=?""", (self.aid,))
        self.assertEqual(self.client.get(self.path).json()["subcategory_ids"], [])
        self.assertEqual(self.client.get("/api/articles", params={"subcategory_id": self.first}).json()["total"], 0)
        self.assertNotIn("https://example.org", [r["domain"] for r in self.client.get("/api/domains").json()])
        self.assertEqual(self.tags().json()["subcategory_ids"], [])

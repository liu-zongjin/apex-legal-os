"""Exercise the registered research and authority APIs against a disposable database."""

from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient

from backend import article_trash, case_automation, judicial_messages, knowledge_search, main, series_manager
from backend.research_routes import case_linked_article_ids


class ResearchRouteTests(unittest.TestCase):
    def setUp(self):
        fixtures = ExitStack()
        self.addCleanup(fixtures.close)
        directory = fixtures.enter_context(TemporaryDirectory())
        fixtures.enter_context(patch.object(main, "DB_PATH", Path(directory) / "research.db"))
        main.init_db()
        series_manager.ensure_series_schema(main.get_db)
        main._SOURCE_MONITOR.refresh()
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        with main.get_db() as conn:
            self.case_id = conn.execute(
                "INSERT INTO case_manager_cases (title, created_at, updated_at) VALUES (?, ?, ?)",
                ("匿名案件", "2026-01-01", "2026-01-01"),
            ).lastrowid

    def request(self, method, path, **kwargs):
        response = self.client.request(method, path, **kwargs)
        self.assertEqual(response.status_code, 200, response.text[:300])
        return response

    def test_case_library_reads_saved_source_unless_explicitly_overridden(self):
        self.request("PUT", "/api/preferences/case-search-source", json={"value": "public_web"})
        result = {
            "query_plan": {"core_issue": "匿名争点"}, "cases": [], "result": "匿名结果",
            "coverage": {}, "metrics": {}, "retrieval_runs": [], "errors": [],
        }
        with patch("backend.case_library_routes.search_cases_structured", new=AsyncMock(return_value=result)) as search:
            path = "/api/case-library/search"
            run = self.request("POST", path, json={"query": "匿名争点"}).json()
            self.assertEqual(search.await_args.kwargs["sources"], ["wikisource"])
            self.request("POST", path, json={"query": "匿名争点", "sources": ["aluris"]})
            self.assertEqual(search.await_args.kwargs["sources"], ["aluris"])
        record = self.request("GET", f"/api/case-library/search-runs/{run['run_id']}").json()
        self.assertEqual(record["query_plan"], result["query_plan"])

    def test_ai_strategy_debug_uses_the_question_handler(self):
        ask = AsyncMock(return_value={"answer": "模拟调试答复"})
        with patch.object(main, "ask_question", ask):
            response = self.request("POST", "/api/ai-strategies/debug-run", json={
                "question": "匿名提问", "source_mode": "local", "model": "fixture",
            }).json()
        self.assertTrue(response["debug_run"])
        self.assertEqual(response["answer"], "模拟调试答复")
        self.assertEqual(ask.await_args.kwargs["source_mode"], "local")
        self.assertTrue(ask.await_args.kwargs["request_id"].startswith("debug_"))

    def test_case_snapshot_and_exports_share_project_data(self):
        project = self.request("POST", "/api/research-projects", json={
            "case_id": self.case_id, "name": "匿名研究项目",
        }).json()["project"]
        project_id = project["id"]
        case = f"/api/case-research/cases/{self.case_id}"
        for index in range(3):
            article_id = main.save_article(
                f"匿名文章{index}", f"正文测试{index}", "测试摘要", [], "url",
                source_url=f"https://example.org/article/{index}",
            )
            linked = self.request("POST", f"{case}/articles/{article_id}").json()
            self.assertEqual(linked["project_id"], project_id)
        body = {"question": "匿名问题", "answer": "匿名答案", "source_ref": "fixture:one"}
        first = self.request("POST", f"{case}/questions/import", json=body).json()
        repeated = self.request("POST", f"{case}/questions/import", json=body).json()
        self.assertEqual(first["question_id"], repeated["question_id"])
        self.assertTrue(repeated["already_linked"])
        ledgers = f"/api/case-research/projects/{project_id}/ledgers"
        self.request("POST", ledgers, json={"title": "匿名台账", "content": "<p>台账正文</p>"})
        detail = self.request("GET", case).json()
        self.assertEqual(len(detail["articles"]), 3)
        self.assertNotIn("resources_json", detail["ledgers"][0])
        snapshot = self.request("GET", "/api/case-research/offline-snapshot").json()
        self.assertIn(str(self.case_id), snapshot["details"])

        package = self.request("GET", f"{case}/articles/export")
        with ZipFile(BytesIO(package.content)) as archive:
            self.assertEqual(sum(name.endswith(".docx") for name in archive.namelist()), 3)
        workbook = self.request("GET", f"{case}/ledgers/export")
        with ZipFile(BytesIO(workbook.content)) as archive:
            self.assertIn("xl/worksheets/sheet1.xml", archive.namelist())
        for path in (
            f"/api/research-projects/{project_id}/questions/export",
            f"/api/research-project-questions/{first['question_id']}/export",
        ):
            self.assertIn("匿名答案", self.request("GET", path).content.decode("utf-8-sig"))
        document = self.request("GET", path + "?format=docx")
        with ZipFile(BytesIO(document.content)) as archive:
            self.assertIn("匿名答案", archive.read("word/document.xml").decode())

    def test_ledger_sources_resolve_direct_sms_and_hearing_only_while_sms_exists(self):
        judicial_messages._ensure_schema(main.get_db)
        path = f"/api/case-research/cases/{self.case_id}"
        project = self.request("GET", path).json()["project"]["id"]
        stamp = "2026-01-01"
        with main.get_db() as db:
            message_id = db.execute(
                """INSERT INTO case_manager_judicial_messages(fingerprint,received_at,created_at,updated_at)
                   VALUES ('anonymous-sms',?,?,?)""", (stamp, stamp, stamp),
            ).lastrowid
            db.execute(
                """INSERT INTO case_manager_message_links
                   (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                   VALUES (?,?,'hearing',12,'manual',?,?)""", (message_id, self.case_id, stamp, stamp),
            )
            db.executemany(
                """INSERT INTO research_case_ledgers(project_id,title,content,source_type,source_id,created_at,updated_at)
                   VALUES (?,?,'事由',?,?,?,?)""", [
                    (project, "短信台账", "case_manager_sms", message_id, stamp, stamp),
                    (project, "短信开庭台账", "case_manager_hearing", 12, stamp, stamp),
                    (project, "手工开庭台账", "case_manager_hearing", 13, stamp, stamp),
                ],
            )
        sources = {row["title"]: row["source_message_id"] for row in self.request("GET", path).json()["ledgers"]}
        self.assertEqual(sources, {"短信台账": message_id, "短信开庭台账": message_id, "手工开庭台账": None})
        with main.get_db() as db:
            db.execute("UPDATE case_manager_judicial_messages SET is_deleted=1 WHERE id=?", (message_id,))
        self.assertTrue(all(row["source_message_id"] is None for row in self.request("GET", path).json()["ledgers"]))

    def test_case_article_recommendations_reuse_live_exact_case_links(self):
        case = f"/api/case-research/cases/{self.case_id}"
        endpoint = f"{case}/articles"
        old_project = self.request("POST", "/api/research-projects", json={
            "case_id": self.case_id, "name": "早期项目",
        }).json()["project"]["id"]
        linked = main.save_article("已关联资料", "匿名真实正文甲", "摘要甲", [], "url")
        candidate = main.save_article("合同期限参考", "匿名真实正文乙", "摘要乙", [], "url")
        unrelated = main.save_article("其他资料", "匿名真实正文丙", "摘要丙", [], "url")
        trashed = main.save_article("已移除资料", "匿名真实正文丁", "摘要丁", [], "url")
        self.request("POST", f"{endpoint}/{linked}")
        current_project = self.request("POST", "/api/research-projects", json={
            "case_id": self.case_id, "name": "当前项目", "notes": "已有项目笔记",
        }).json()["project"]["id"]
        with main.get_db() as conn:
            other_case = conn.execute(
                "INSERT INTO case_manager_cases (title,created_at,updated_at) VALUES ('其他案件','2026-01-01','2026-01-01')"
            ).lastrowid
            article_trash.move_articles(conn, [trashed])
            self.assertEqual(case_linked_article_ids(conn, self.case_id), [linked])
            self.assertNotEqual(old_project, current_project)
        self.request("POST", f"/api/case-research/cases/{other_case}/articles/{candidate}")
        brief = self.request("PUT", f"{case}/brief", json={"issues": "  合同履行期限争议  "}).json()["project"]
        self.assertEqual((brief["id"], brief["issues"], brief["notes"]),
                         (current_project, "合同履行期限争议", "已有项目笔记"))
        semantic_hit = {"id": candidate, "text": "匿名真实正文乙", "label": "正文", "channels": ["semantic"]}
        weak_hit = {"id": unrelated, "text": "其他争议", "label": "正文", "channels": ["keyword"]}
        with patch.object(knowledge_search, "retrieve", return_value=([semantic_hit, weak_hit], {
            "method": "bm25+dense_rrf", "indexed_documents": 2, "building": False,
        })) as retrieve:
            listing = self.request("GET", endpoint, params={"recommend": "false"}).json()
            self.assertEqual(listing["recommendations"], [])
            retrieve.assert_not_called()
            suggestions = self.request("GET", endpoint).json()
            _, query, kind, eligible = retrieve.call_args.args
        self.assertIn("合同履行期限争议", query)
        self.assertEqual((kind, eligible), ("article", {candidate, unrelated}))
        self.assertEqual([item["id"] for item in suggestions["articles"]], [linked])
        self.assertEqual([(item["id"], item["excerpt"]) for item in suggestions["recommendations"]],
                         [(candidate, "匿名真实正文乙")])
        self.assertEqual(self.client.post(f"{endpoint}/batch", json={
            "article_ids": [candidate, trashed],
        }).status_code, 404)
        self.assertEqual([item["id"] for item in self.request("GET", endpoint, params={
            "recommend": "false",
        }).json()["articles"]], [linked])
        batch = {"article_ids": [candidate, linked, candidate]}
        for expected in ([candidate], []):
            result = self.request("POST", f"{endpoint}/batch", json=batch).json()
            self.assertEqual(result["linked_article_ids"], expected)
            self.assertEqual({item["id"] for item in result["articles"]}, {candidate, linked})
        document = self.request("GET", f"{endpoint}/export", params={"case_scope": "true"})
        with ZipFile(BytesIO(document.content)) as archive:
            xml = archive.read("word/document.xml").decode()
            self.assertIn("合同期限参考", xml)
            self.assertIn("已关联资料", xml)
        self.assertEqual([item["id"] for item in self.request("DELETE", f"{endpoint}/{candidate}").json()["articles"]], [linked])
        with main.get_db() as conn:
            self.assertEqual(case_linked_article_ids(conn, other_case), [candidate])
            conn.execute("UPDATE case_manager_cases SET source_status='deleted' WHERE id=?", (self.case_id,))
            self.assertEqual(case_linked_article_ids(conn, self.case_id), [])
        self.assertEqual(self.client.get(endpoint).status_code, 404)

    def test_case_recommendations_find_matching_article_during_initial_index(self):
        endpoint = f"/api/case-research/cases/{self.case_id}/articles"
        with main.get_db() as conn:
            conn.execute("UPDATE case_manager_cases SET case_type='工程结算纠纷' WHERE id=?", (self.case_id,))
        article = main.save_article("工程结算纠纷要点", "新导入的建设工程资料", "", [], "url")
        main.save_article("租赁参考", "不同案由的匿名资料", "", [], "url")
        with patch.object(knowledge_search, "retrieve", return_value=([], {
            "method": "keywords", "notice": "本地索引正在准备", "building": True,
        })):
            payload = self.request("GET", endpoint).json()
        self.assertIsNone(payload["project"])
        self.assertTrue(payload["search_info"]["building"])
        self.assertEqual([(item["id"], item["channels"]) for item in payload["recommendations"]],
                         [(article, ["keyword"])])

    def test_case_brief_save_rejects_a_stale_edit_and_allows_an_idempotent_retry(self):
        case = f"/api/case-research/cases/{self.case_id}"
        endpoint = case + "/brief"
        initial = {"project_id": None, "issues": ""}
        first_request = {"issues": "窗口甲保存的要点", "baseline": initial}
        first = self.request("PUT", endpoint, json=first_request).json()["project"]

        stale = self.client.put(endpoint, json={"issues": "窗口乙较早打开的草稿", "baseline": initial})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.request("PUT", endpoint, json=first_request).json()["project"], first)
        project = self.request("GET", case + "/articles", params={"recommend": "false"}).json()["project"]
        self.assertEqual(project["issues"], first["issues"])

        newer = {"project_id": project["id"], "issues": project["issues"]}
        second = self.request("PUT", endpoint, json={"issues": "保留甲的要点并补充乙的内容", "baseline": newer})
        self.assertEqual(second.json()["project"]["issues"], "保留甲的要点并补充乙的内容")

    def test_case_brief_ai_uses_current_case_and_does_not_save(self):
        case = f"/api/case-research/cases/{self.case_id}"
        case_automation.ensure_case_automation_schema(main.get_db)
        with main.get_db() as conn:
            conn.execute("UPDATE case_manager_cases SET memo='本案合同按月验收' WHERE id=?", (self.case_id,))
            other_case = conn.execute(
                "INSERT INTO case_manager_cases(title,memo,source_status,created_at,updated_at) "
                "VALUES ('匿名另案','无关卷宗内容','deleted','2026-01-01','2026-01-01')"
            ).lastrowid
        model = AsyncMock(return_value=("## 待查证事项\n- **验收记录**待复核。", "", "fixture-ai"))
        with patch.object(main, "require_remote_management_enabled"), \
             patch.object(main, "_call_ai_answer_with_continuation", model):
            proposed = self.request("POST", case + "/brief/ai", json={}).json()
            self.assertEqual(proposed, {"draft": "## 待查证事项\n- **验收记录**待复核。", "model": "fixture-ai", "sources": ["本案记录"]})
            system_prompt = model.await_args.args[1][0]["content"]
            self.assertIn("Markdown", system_prompt)
            self.assertIn("多级标题", system_prompt)
            self.assertIn("严禁补写未提供的事实", system_prompt)
            self.assertIn("图片或外链", system_prompt)
            self.assertIsNone(self.request("GET", case + "/articles", params={"recommend": "false"}).json()["project"])
            self.request("PUT", case + "/brief", json={"issues": "已保存的案件要点"})
            self.request("POST", case + "/brief/ai", json={"draft": "尚未保存的手工文字", "instruction": "补充验收节点"})
            messages = model.await_args.args[1]
            prompt = json.loads(messages[-1]["content"])
            self.assertEqual(prompt["现有草稿"], "尚未保存的手工文字")
            self.assertEqual(prompt["修改要求"], "补充验收节点")
            self.assertEqual(prompt["本案记录"]["案件备注"], "本案合同按月验收")
            self.assertNotIn("无关卷宗内容", messages[-1]["content"])
            self.assertEqual(self.client.post(f"/api/case-research/cases/{other_case}/brief/ai", json={}).status_code, 404)
            self.assertEqual(self.client.post(case + "/brief/ai", json={"instruction": "字" * 2001}).status_code, 422)
            self.assertEqual(model.await_count, 2)
        persisted = self.request("GET", case + "/articles", params={"recommend": "false"}).json()["project"]
        self.assertEqual(persisted["issues"], "已保存的案件要点")

    def test_case_brief_ai_uses_only_completed_case_snapshots(self):
        case = f"/api/case-research/cases/{self.case_id}"
        workflow = main.case_workflow_service
        case_automation.ensure_case_automation_schema(main.get_db)
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            case_automation.bind_case_folder(main.get_db, self.case_id, str(root), root, root.stat())
            owner, material = uuid4().hex, uuid4().hex
            with main.get_db() as conn:
                conn.execute(
                    """INSERT INTO agent_tasks (id,case_id,request_key,request_json,request_hash,input_json,child_id,
                    status,message,created_at,updated_at) VALUES (?,?,'test','{}','','[]',?,'succeeded','','2026-02-01','2026-02-01')""",
                    (owner, self.case_id, material),
                )
            def record(kind, status, job_id=None, **fields):
                job_id = job_id or uuid4().hex
                workflow.directory(root, job_id, create=True)
                workflow.save(root, {"id": job_id, "case_id": self.case_id, "kind": kind, "status": status,
                                      "created_at": "2026-02-01", **fields})
                return job_id
            evidence = [{"quote": "匿名原件写明已签订合同"}]
            record("timeline", "completed", timeline_events=[
                {"description": "合同签订", "review_status": "confirmed", "evidence": evidence},
                {"description": "勿读已删除事件", "review_status": "excluded", "evidence": evidence},
                {"description": "勿读外部事件", "evidence": [{"quote": "未授权外部资料", "source_kind": "external_file"}]},
            ])
            unfinished = record("timeline", "running", timeline_created_at="2026-03-01", timeline_events=[
                {"description": "勿读未完成事件", "evidence": evidence},
            ])
            record("material_analysis", "completed", material, owner_task=owner,
                   analysis_items=[{"title": "工程款支付", "analysis": "付款凭证需核验"}])
            model = AsyncMock(return_value=("付款依据待核。", "", "fixture-ai"))
            with patch.object(main, "require_remote_management_enabled"), \
                 patch.object(main, "_call_ai_answer_with_continuation", model):
                proposed = self.request("POST", case + "/brief/ai", json={}).json()
            self.assertEqual(proposed["sources"], ["本案记录", "案件时间轴摘录", "材料分析摘要"])
            raw_prompt = model.await_args.args[1][-1]["content"]
            self.assertIn("合同签订", raw_prompt)
            self.assertIn("付款凭证需核验", raw_prompt)
            self.assertNotIn("勿读", raw_prompt)
            self.assertNotIn("未授权外部资料", raw_prompt)
            self.assertEqual(json.loads((workflow.directory(root, unfinished) / "task.json").read_text())["status"], "running")

    def test_watch_import_can_attach_to_project_and_schedule_summary(self):
        project = self.request("POST", "/api/research-projects", json={"name": "匿名订阅研究"}).json()["project"]
        prefix = "/api/authority-watch"
        task = self.request("POST", f"{prefix}/tasks", json={"name": "匿名订阅", "enabled": 0}).json()
        updated = self.request("PUT", f"{prefix}/tasks/{task['id']}", json={
            "name": "修改后的订阅", "enabled": 0,
        }).json()
        self.assertEqual(updated["name"], "修改后的订阅")
        runner = AsyncMock(return_value={"success": True})
        with patch.object(main, "_run_radar_task", runner):
            self.assertTrue(self.request("POST", f"{prefix}/tasks/{task['id']}/run").json()["success"])
        runner.assert_awaited_once_with(task["id"])
        with main.get_db() as conn:
            result = conn.execute(
                "INSERT INTO authority_watch_results (task_id, title, url, content_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (task["id"], "匿名权威动态", "https://example.org/watch", "fixture-hash", "2026-01-01"),
            ).lastrowid
        content = "这是一段用于验证摘要调度的匿名测试正文，包含合同履行、争议焦点和证据说明。" * 6
        summary = AsyncMock()
        with patch.object(main, "fetch_webpage", return_value={"content": content}), \
             patch.object(main, "_generate_and_store_ai_summary", summary):
            self.request("POST", f"{prefix}/results/{result}/add-to-project", data={"project_id": project["id"]})
            imported = self.request("POST", f"{prefix}/results/{result}/import").json()
        self.assertTrue(imported["already_imported"])
        summary.assert_awaited_once()
        linked = self.request("GET", f"/api/research-projects/{project['id']}").json()["articles"]
        self.assertEqual([(row["id"], row["added_from"]) for row in linked],
                         [(imported["article_id"], "authority_watch")])

import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.database import connect_database
from backend.workbuddy_connector import SCOPES, create_router
from backend.workbuddy_stdio import WRITE_SCOPES, respond


def legacy_case_history(db):
    # Untagged shortcut launches and a handoff use the same label on older installations.
    db.executemany("""INSERT INTO activity(created_at,source,kind,label,status,summary)
        VALUES (?,'Stella','connection','预填 · 从材料建案','success','已请求打开新任务，未自动发送')""",
        [("2099-01-01T" + stamp,) for stamp in ("03:02:55", "10:48:25", "10:48:30", "11:21:09")])
    db.execute("""INSERT INTO activity(created_at,source,kind,label,status,summary) VALUES
        ('2099-01-01T11:48:30','Stella','connection','预填 · 自定义任务','success','请在 WorkBuddy 点击发送'),
        ('2099-01-01T11:48:56','Stella','connection','预填 · 从材料建案','success','请在 WorkBuddy 点击发送'),
        ('2099-01-01T11:49:08','WorkBuddy · MCP','read','领取 · 从材料建案','success','已读取本次任务')""")
    db.execute("""INSERT INTO activity(created_at,source,kind,label,status,summary,open_in_stella,receipt)
        VALUES ('2099-01-01T11:49:54','WorkBuddy · MCP','write','新建案件','success',
                '示例合同争议 · #1 · 委托人','/case-manager?case_id=1','{"id":1}')""")


class WorkBuddyConnectorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.runtime = Path(temporary.name)
        self.config = self.runtime / "mcp.json"
        self.original = {"mcpServers": {"other": {"type": "stdio", "command": "fixture"}}, "settings": {"check": True}}
        self.config.write_text(json.dumps(self.original), encoding="utf-8")
        self.pairing = self.runtime / "data" / "workbuddy-connector" / "connection.json"
        self.database = self.runtime / "fictional.db"
        with sqlite3.connect(self.database) as conn:
            conn.executescript("""
                CREATE TABLE case_manager_cases (
                    id INTEGER PRIMARY KEY, title TEXT, series_display_name TEXT, series_code TEXT, case_type TEXT,
                    current_stage TEXT, source_status TEXT, case_kind TEXT, parent_series_id INTEGER, memo TEXT
                );
                CREATE TABLE case_manager_case_numbers (id INTEGER, case_id INTEGER, case_no TEXT, court TEXT, sort_order INTEGER);
                CREATE TABLE case_manager_hearings (id INTEGER, case_id INTEGER, reminder_type TEXT, hearing_at TEXT, notes TEXT);
                CREATE TABLE case_manager_todos (
                    id INTEGER, case_id INTEGER, title TEXT, todo_title TEXT, remind_at TEXT, status TEXT, notes TEXT
                );
                CREATE TABLE articles (
                    id INTEGER, title TEXT, content TEXT, created_at TEXT, source_type TEXT, pinned INTEGER,
                    source_localpath TEXT
                );
                CREATE TABLE notes (id INTEGER, article_id INTEGER, content TEXT, selected_text TEXT, created_at TEXT);
                CREATE TABLE case_manager_local_file_index (
                    id INTEGER, case_id INTEGER, display_name TEXT, extracted_text TEXT, absolute_path TEXT
                );
                INSERT INTO articles VALUES (8,'测试文章','这是全文。','2099-01-01','file',1,'/private/old.txt');
                INSERT INTO notes VALUES (1,8,'测试笔记','原文','2099-12-01');
                INSERT INTO notes VALUES (2,88,'孤立笔记','原文','2099-12-01');
                INSERT INTO case_manager_local_file_index VALUES
                    (1,1,'测试文档','可供读取的索引正文','/fictional-only/private.pdf'),
                    (2,2,'已删除案件文档','不应看到的正文','/fictional-only/deleted.pdf');
                INSERT INTO case_manager_cases VALUES
                    (1,'示例合同争议','',NULL,'合同','一审','active','ordinary',NULL,'敏感备注'),
                    (2,'示例删除事项','','DEL','合同','二审','deleted','ordinary',NULL,'敏感备注'),
                    (3,'示例子案','样例简称','A017','合同','一审','active','series_child',4,'敏感备注'),
                    (4,'示例系列','','','合同','一审','active','series',NULL,''),
                    (5,'示例归档','','ARC','合同','一审','archived','ordinary',NULL,'');
                INSERT INTO case_manager_case_numbers VALUES (1,1,'（2099）示例01号','示例法院',0);
                INSERT INTO case_manager_hearings VALUES
                    (1,1,'开庭','2099-12-09 09:00','敏感备注'),
                    (2,3,'开庭','2099-12-02 09:00','敏感备注'),
                    (3,2,'开庭','2099-12-03 09:00','敏感备注');
                INSERT INTO case_manager_todos VALUES
                    (1,1,'已办待办','已完成事项','2099-12-10','completed','敏感备注'),
                    (2,1,'示例待办','准备目录','2099-12-12','pending','敏感备注'),
                    (3,NULL,'独立待办','分类测试样稿',NULL,'pending','敏感备注');
            """)
        app = FastAPI()
        self.action = Mock(return_value={"id": 9, "title": "测试文章", "open_in_stella": "/?open_article=9"})
        app.include_router(create_router(
            self.runtime, self.get_db, self.list_articles, lambda value: value, workbuddy_config=self.config, action=self.action,
            fada_items=lambda: [dict(id="sample", question="示例问题", answer="示例答复", batch="样例", url="", note="私人注记")],
            render_study=self.render_study, parse_file=self.parse_file,
            search_cards=lambda q,offset: dict(total=11, results=[dict(id=i,statement="匿名卡"+str(i))
                for i in range(offset,min(11,offset+5))]) if q=="卡片" else dict(total=0, results=[]),
        ))
        self.origin = "http://127.0.0.1:17650"
        self.client = TestClient(app, base_url=self.origin, client=("127.0.0.1", 49200))
        self.addCleanup(self.client.close)

    @staticmethod
    def parse_file(path, allow):
        from backend.main import _parse_case_local_file
        assert not allow
        return _parse_case_local_file(path, False)

    @staticmethod
    def render_study(data, layout="legal_standard"):
        from backend.main import _generate_ai_ask_export_docx
        return _generate_ai_ask_export_docx(data, layout=layout)

    def get_db(self):
        return connect_database(self.database)

    def list_articles(self, **params):
        if params["q"] == "卡片":
            return {"total":0,"articles":[]}
        if params["q"] == "翻页":
            self.assertEqual(params["page_size"], 5)
            start = (params["page"] - 1) * 5
            return {"total": 6, "articles": [{"id":i+1, "title":f"匿名文章{i+1}"} for i in range(start,min(start+5,6))]}
        self.assertEqual(params, {"q": "示例检索", "page": 1, "page_size": 5})
        with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
            self.get_db().execute("DELETE FROM case_manager_cases")
        return {"articles": [{"id": 8, "title": "测试文章", "summary": "备用摘要",
                              "source_localpath": "/fictional-only/secret", "content_snippets": [{"text": "实际命中"}]}]}

    def enable(self, **permissions):
        response = self.client.put("/api/workbuddy/settings", headers={"Origin": self.origin}, json=permissions)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def call(self, tool, arguments, token=None, **extra_headers):
        token = json.loads(self.pairing.read_bytes())["token"] if token is None else token
        return self.client.post("/api/workbuddy/call", headers={"Authorization": f"Bearer {token}", **extra_headers},
                                json={"name": tool, "arguments": arguments})

    def test_setup_permissions_and_revoke(self):
        self.assertFalse(self.pairing.exists())
        self.assertEqual(self.client.put("/api/workbuddy/settings", json={}).status_code, 403)
        self.assertEqual(self.client.put("/api/workbuddy/settings", headers={"Origin": "http://outside.invalid"}, json={}).status_code, 403)
        self.assertTrue(self.enable()["registered"])
        configured = json.loads(self.config.read_bytes())
        self.assertEqual(configured["settings"], self.original["settings"])
        self.assertEqual(configured["mcpServers"]["other"], self.original["mcpServers"]["other"])
        old_token = json.loads(self.pairing.read_bytes())["token"]
        self.assertNotIn(old_token, self.config.read_text())
        self.assertEqual(self.call("stella_get_case", {"case_id": 1}).status_code, 403)
        self.assertEqual(self.call("stella_search_knowledge", {"query": "示例检索"}, token="wrong").status_code, 401)
        self.assertEqual(self.call("stella_search_knowledge", {"query": "示例检索"}, Origin=self.origin).status_code, 403)
        self.assertEqual(self.call("stella_search_knowledge", {"query": "示例检索"},
                                   **{"X-Forwarded-For": "127.0.0.1"}).status_code, 403)
        result = self.call("stella_search_knowledge", {"query": "示例检索"}).json()
        self.assertEqual(result["items"][0], {"type": "article", "article_id": 8, "title": "测试文章", "excerpt": "实际命中",
                                               "open_in_stella": f"{self.origin}/?open_article=8"})
        self.assertEqual(self.client.delete("/api/workbuddy/settings", headers={"Origin": self.origin}).status_code, 200)
        self.assertEqual(self.call("stella_get_case", {"case_id": 1}, token=old_token).status_code, 401)
        self.enable(cases=True)
        self.assertNotEqual(json.loads(self.pairing.read_bytes())["token"], old_token)

    def test_page_beyond_previews_and_resume_long_fields(self):
        self.enable(knowledge=True, cases=True, article_details=True)
        with self.get_db() as conn:
            for i in range(10,20):
                conn.execute("INSERT INTO case_manager_cases VALUES (?, '匿名翻页', '', NULL, '', '', 'active', 'ordinary', NULL, '')", (i,))
            conn.execute("UPDATE notes SET content=?", ("甲"*14000+"末段",))
        for name, query in [("stella_search_knowledge","翻页"), ("stella_find_cases","匿名翻页")]:
            first = self.call(name,dict(query=query)).json()
            self.assertEqual(first["next_page"], 2)
            last = self.call(name,dict(query=query, page=2)).json()
            self.assertTrue(last["items"])
            self.assertIsNone(last["next_page"])
            self.assertNotIn(last["items"][0], first["items"])
            self.assertEqual(self.call(name, dict(query=query, page=0)).status_code,422)
        cards = self.call("stella_search_knowledge", dict(query="卡片",page=3)).json()
        self.assertEqual(cards["items"][0]["title"], "匿名卡10")
        self.assertIsNone(cards["next_page"])
        card = self.client.get("/api/workbuddy/activity").json()["items"][0]
        self.assertEqual(card["line_links"], ["/legal-knowledge?claim_id=10"])
        args = dict(type="article_notes")
        row = self.call("stella_read_records", args).json()["items"][0]
        tail = self.call("stella_read_records",dict(args,offset=row["row_offset"],limit=1,
                         char_offset=row["next_char_offset"])).json()["items"][0]
        self.assertEqual(row["content"]+tail["content"],"甲"*14000+"末段")
        note = self.client.get("/api/workbuddy/activity").json()["items"][0]
        self.assertEqual(note["line_links"], ["/?open_article=8"])

    def test_case_and_schedule_only_project_allowed_fields(self):
        self.enable(knowledge=False, cases=True, schedule=True)
        self.assertEqual(self.call("stella_find_cases", {"query": "A017"}).json()["items"][0]["case_id"], 3)
        self.assertEqual(self.call("stella_find_cases", {"query": "(2099)示例01号"}).json()["items"][0]["case_id"], 1)
        self.assertEqual(self.call("stella_find_cases", {"query": "%"}).json()["items"], [])
        self.assertEqual(self.call("stella_find_cases", {"query": "DEL"}).json()["items"], [])
        lookup, = self.client.post("/api/workbuddy/activity/search", headers={"Origin":self.origin},
                                   json={"case_id":3}).json()["items"]
        self.assertEqual(lookup["lines"], ["样例简称"])
        self.assertEqual(lookup["line_links"], ["/case-manager?case_id=3"])
        self.assertEqual(lookup["open_in_stella"], "/case-manager?case_id=3")
        case = self.call("stella_get_case", {"case_id": 1}).json()
        self.assertEqual(case["case_numbers"], [{"number": "（2099）示例01号", "court": "示例法院"}])
        self.assertNotIn("memo", case)
        self.assertEqual(self.call("stella_get_case", {"case_id": 2}).status_code, 404)
        schedule = self.call("stella_list_schedule", {"case_id": 1}).json()["items"]
        self.assertEqual([item["title"] for item in schedule], ["开庭", "准备目录"])
        self.assertNotIn("notes", schedule[0])
        self.assertEqual(self.call("stella_list_schedule", {"case_id": 4}).json()["items"][0]["case_id"], 3)
        self.assertEqual(len(self.call("stella_list_schedule", {"start_date": "2099-12-09",
                                                               "end_date": "2099-12-09"}).json()["items"]), 1)
        self.assertEqual(self.call("stella_list_schedule", {"start_date": "2099-12-30",
                                                           "end_date": "2099-12-09"}).status_code, 422)

    def test_extended_grants_preserve_legacy_defaults_and_block_ungranted_types(self):
        self.enable()
        state = json.loads(self.pairing.read_text())
        state["permissions"] = {"knowledge": True, "cases": True, "schedule": True}
        self.pairing.write_text(json.dumps(state))
        permissions = self.client.get("/api/workbuddy/settings").json()["permissions"]
        self.assertEqual(set(permissions), set(SCOPES))
        self.assertFalse(permissions["article_details"])
        self.assertEqual(self.call("stella_list_readable_data", {}).json()["data_types"], [])
        self.assertEqual(self.call("stella_read_records", {"type": "article_notes"}).status_code, 403)
        authorized = self.enable(**{scope: True for scope in SCOPES})
        self.assertTrue(all(authorized["permissions"].values()))
        self.assertIn("article_notes", [r["type"] for r in self.call("stella_list_readable_data", {}).json()["data_types"]])
        notes = self.call("stella_read_records", {"type": "article_notes", "article_id": 8}).json()["items"]
        self.assertEqual([item["content"] for item in notes], ["测试笔记"])
        text = self.call("stella_read_records", {"type": "article_text", "record_id": 8}).json()
        self.assertEqual(text["text"], "这是全文。")
        file_text = self.call("stella_read_records", {"type": "indexed_file_text", "record_id": 1}).json()
        self.assertNotIn("/fictional-only/", json.dumps(file_text))
        self.assertEqual(self.call("stella_read_records", {"type": "indexed_file_text", "record_id": 2}).status_code, 404)
        self.assertEqual(self.call("stella_read_records", {"type": "auth"}).status_code, 422)
        self.enable(article_details=True)
        self.assertEqual(self.call("stella_read_records", {"type": "indexed_file_text", "record_id": 1}).status_code, 403)

    def test_schedule_count_includes_all_active_rows_by_month(self):
        self.enable(schedule=True)
        with self.get_db() as conn:
            conn.executemany("INSERT INTO case_manager_hearings VALUES (?,1,'开庭','2099-11-23','')",
                             [(index,) for index in range(10, 35)])
        counts = self.call("stella_list_schedule", {"kind": "hearing", "count_only": True, "group_by": "month"}).json()
        self.assertEqual(counts["total"], 27)
        self.assertEqual([(group["month"], group["count"]) for group in counts["by_type"]],
                         [("2099-11", 25), ("2099-12", 2)])

    def test_daily_brief_can_continue_past_twelve_same_time_events(self):
        self.enable(knowledge=False, schedule=True)
        with self.get_db() as conn:
            conn.executemany("INSERT INTO case_manager_todos VALUES (?,1,'',?,'2099-11-23 09:30','pending','')",
                             [(i, f"清单项 {i}") for i in range(10, 35)])
        args = {"start_date": "2099-11-23", "end_date": "2099-11-23"}
        rows = []
        for expected_offset in (12, 24, None):
            result = self.call("stella_list_schedule", {**args, "offset": len(rows)}).json()
            self.assertEqual(result["next_offset"], expected_offset)
            self.assertEqual(result["more_results"], expected_offset is not None)
            rows.extend(item["title"] for item in result["items"])
        self.assertEqual(rows, [f"清单项 {i}" for i in range(10, 35)])
        self.assertEqual(self.call("stella_list_schedule", {**args, "count_only": True}).json()["total"], len(rows))
        self.assertEqual(self.call("stella_list_schedule", {"offset": -1}).status_code, 422)

    def test_recent_articles_follow_collection_time_and_respect_article_permissions(self):
        self.enable()
        args = {"type": "recent_articles", "limit": 3}
        self.assertEqual(self.call("stella_read_records", args).status_code, 403)
        self.enable(article_details=True)
        tools = respond({"id": 1, "jsonrpc": "2.0", "method": "tools/list"}, self.pairing)["result"]["tools"]
        records = next(t for t in tools if t["name"] == "stella_read_records")
        self.assertIn("recent_articles", records["inputSchema"]["properties"]["type"]["enum"])
        with self.get_db() as conn:
            conn.executemany("INSERT INTO articles VALUES (?,?,'隐藏正文',?,'manual',0,'/private/new.txt')", [
                (2, "最新", "2099-03-02T08:01:01"), (3, "同一时间甲", "2099-03-01T08:01:01"),
                (4, "同一时间乙", "2099-03-01T08:01:01"),
            ])
        recent = self.call("stella_read_records", args).json()
        self.assertEqual([item["article_id"] for item in recent["items"]], [2, 4, 3])
        self.assertEqual(recent["items"][0]["open_in_stella"], self.origin + "/?open_article=2")
        self.assertNotIn("/private/", str(recent))
        self.assertNotIn("隐藏正文", str(recent))
        older = self.call("stella_read_records", {**args, "offset": recent["next_offset"]}).json()
        self.assertEqual([item["article_id"] for item in older["items"]], [8])
        dated = self.call("stella_read_records", {**args, "start_date": "2099-03-02"}).json()
        self.assertEqual([item["article_id"] for item in dated["items"]], [2])
        text = {"type": "article_text", "article_id": 8}
        self.assertEqual(self.call("stella_read_records", text).json()["text"], "这是全文。")
        self.assertEqual(self.call("stella_read_records", {**text, "record_id": 2}).status_code, 422)

    def test_settings_distinguish_authorization_from_registration_without_writing(self):
        path = "/api/workbuddy/settings"
        initial = self.client.get(path).json()
        self.assertEqual(initial["connection_state"], "missing")
        self.assertFalse(initial["enabled"])
        self.assertFalse(initial["registered"])
        self.assertIsNone(initial["configuration"])
        self.assertFalse(self.pairing.exists())
        self.assertEqual(json.loads(self.config.read_bytes()), self.original)

        self.assertEqual(self.enable(schedule=True)["connection_state"], "registered")
        installed = self.config.read_bytes()
        authorization = self.pairing.read_bytes()
        self.config.unlink()
        missing = self.client.get(path).json()
        self.assertEqual(missing["connection_state"], "missing")
        self.assertTrue(missing["enabled"])
        self.assertFalse(missing["registered"])
        self.assertTrue(missing["message"])
        self.assertTrue(missing["permissions"]["schedule"])
        self.assertEqual(missing["configuration"], {
            "mcpServers": {"stella-local": json.loads(installed)["mcpServers"]["stella-local"]},
        })
        self.assertNotIn(json.loads(authorization)["token"], str(missing))
        self.assertFalse(self.config.exists())
        self.assertEqual(self.pairing.read_bytes(), authorization)

        self.config.write_bytes(installed)
        self.client.delete(path, headers={"Origin": self.origin})
        revoked = self.client.get(path).json()
        self.assertFalse(revoked["enabled"])
        self.assertTrue(revoked["registered"])
        self.assertEqual(revoked["connection_state"], "registered")
        self.assertIsNone(revoked["configuration"])
        self.assertFalse(self.pairing.exists())
        self.assertEqual(self.config.read_bytes(), installed)

    def test_registration_unavailable_until_workbuddy_has_started(self):
        config = self.runtime / "not-started" / "mcp.json"
        app = FastAPI()
        app.include_router(create_router(
            self.runtime, self.get_db, self.list_articles, str, workbuddy_config=config
        ))
        with TestClient(app, base_url=self.origin, client=("127.0.0.1", 49200)) as client:
            path = "/api/workbuddy/settings"
            initial = client.get(path).json()
            self.assertEqual(initial["connection_state"], "unavailable")
            self.assertIsNone(initial["configuration"])
            saved = client.put(path, headers={"Origin": self.origin}, json={}).json()
            self.assertTrue(saved["enabled"])
            self.assertFalse(saved["registered"])
            self.assertEqual(saved["connection_state"], "unavailable")
            self.assertTrue(saved["configuration"])
            after_reload = client.get(path).json()
            for key in ("message", "configuration", "connection_state"):
                self.assertEqual(after_reload[key], saved[key])
            self.assertFalse(config.parent.exists())

    def test_registration_recognizes_alias_of_current_runtime_only(self):
        self.enable()
        launcher = self.pairing.with_name("stdio.py")
        alias = self.runtime / "legacy-data"
        try:
            alias.symlink_to(self.runtime / "data", target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        config = json.loads(self.config.read_bytes())
        entry = config["mcpServers"]["stella-local"]
        entry["args"][-1] = str(alias / launcher.parent.name / launcher.name)
        self.config.write_text(json.dumps(config))
        self.assertTrue(self.client.get("/api/workbuddy/settings").json()["registered"])
        self.assertEqual(json.loads(self.config.read_bytes()), config)
        self.assertTrue(self.enable()["registered"])
        self.assertEqual(json.loads(self.config.read_bytes())["mcpServers"]["stella-local"]["args"][-1], str(launcher))
        other = self.runtime / "other"
        other.mkdir()
        (other / "stdio.py").write_bytes(launcher.read_bytes())
        entry["args"][-1] = str(other / "stdio.py")
        self.config.write_text(json.dumps(config))
        self.assertFalse(self.enable()["registered"])
        self.assertEqual(json.loads(self.config.read_bytes()), config)

    def test_open_desktop_app_requires_same_origin_and_returns_launch_errors(self):
        path = "/api/workbuddy/open"
        with patch("backend.workbuddy_connector._open_workbuddy") as launch:
            self.assertEqual(self.client.post(path).status_code, 403)
            self.assertEqual(self.client.post(path, headers={"Origin": "http://outside.invalid"}).status_code, 403)
            launch.assert_not_called()
            self.assertEqual(self.client.post(path, headers={"Origin": self.origin}).json(), {"opened": True})
            launch.assert_called_once_with()
            launch.side_effect = OSError
            self.assertEqual(self.client.post(path, headers={"Origin": self.origin}).status_code, 409)
        self.assertFalse(self.pairing.exists())

    def test_quick_draft_is_fixed_local_and_never_submits_user_data(self):
        from urllib.parse import parse_qs, urlsplit
        from backend.workbuddy_quick import SHORTCUTS, task_url
        path = "/api/workbuddy/open"
        headers = {"Origin": self.origin}
        with patch("backend.workbuddy_connector._open_workbuddy") as launch:
            for suffix in ("?prompt=custom", "?shortcut=unknown", "?shortcut=phone&url=file",
                           "?shortcut=phone&shortcut=archive"):
                self.assertEqual(self.client.post(path + suffix, headers=headers).status_code, 422)
            self.assertEqual(self.client.post(path + "?shortcut=phone", headers=headers).status_code, 403)
            self.enable(create_case=True)
            self.assertEqual(self.client.post(path + "?shortcut=save_article", headers=headers).status_code, 403)
            self.assertEqual(self.client.post(path + "?shortcut=create_case").status_code, 403)
            self.assertEqual(self.client.post(path + "?shortcut=create_case",
                             headers={**headers, "X-Forwarded-For": "127.0.0.1"}).status_code, 403)
            launch.assert_not_called()
            self.assertEqual(self.client.post(path + "?shortcut=create_case", headers=headers).json(), {"opened": True})
            launch.assert_called_once_with("create_case")
            self.action.assert_not_called()
            history = self.client.get("/api/workbuddy/activity").json()["items"]
            self.assertEqual(history[0]["kind"], "connection")
            self.assertNotIn("parties", str(history))
            self.client.delete("/api/workbuddy/settings", headers=headers)
            self.assertEqual(self.client.post(path + "?shortcut=create_case", headers=headers).status_code, 403)
            launch.assert_called_once()
        for key, draft in SHORTCUTS.items():
            parts = urlsplit(task_url(key))
            self.assertLess(len(task_url(key)), 6000)
            self.assertEqual((parts.scheme, parts.netloc, parts.path), ("workbuddy", "task", ""))
            self.assertEqual(parse_qs(parts.query), {"action": ["start"], "prompt": [draft["prompt"]]})
            self.assertTrue(set(draft["scopes"]).issubset(SCOPES))
            self.assertNotIn(str(self.runtime), draft["prompt"])

    def test_case_drafts_and_standalone_tool_request_in_task_choice_cards(self):
        from urllib.parse import parse_qs, urlsplit
        from backend.workbuddy_quick import task_url

        catalog = self.client.get("/api/workbuddy/settings").json()["shortcuts"]
        prompts = {item["id"]: item["prompt"] for item in catalog}
        tools = respond({"id": 1, "jsonrpc": "2.0", "method": "tools/list"}, self.pairing)["result"]["tools"]
        prompts["mcp"] = next(t["description"] for t in tools if t["name"] == "stella_create_case")
        for entry in ("create_case", "phone", "mcp"):
            with self.subTest(entry=entry):
                prompt = prompts[entry]
                if entry != "mcp":
                    self.assertEqual(parse_qs(urlsplit(task_url(entry)).query)["prompt"], [prompt])
                    self.assertLess(len(prompt), 80)
                    self.assertNotIn("AskUserQuestion", prompt)
                    self.assertIn("委托人" if entry == "create_case" else "随手记", prompt)
                    continue
                self.assertIn("AskUserQuestion", prompt)
                self.assertIn("被告（4名", prompt)
                self.assertIn("另填委托人", prompt)
                self.assertIn("暂不指定", prompt)
                self.assertIn("多选", prompt)
                self.assertNotIn("回复编号", prompt)

    def test_direct_share_respects_grant_and_allows_choice_before_first_save(self):
        draft = next(item["prompt"] for item in self.client.get("/api/workbuddy/settings").json()["shortcuts"]
                     if item["id"] == "phone")
        info = respond({"id": 1, "jsonrpc": "2.0", "method": "initialize", "params": {}}, self.pairing)["result"]
        self.assertIn("不读案情、不新增", draft)
        for key in ("公开判决不建案", "非公开起诉状", "AskUserQuestion", "intent=auto", "禁止保存"):
            self.assertIn(key, info["instructions"])
        args = {"url": "https://example.org/legal", "request_id": "share-1", "intent": "auto"}
        self.enable(create_article=False, knowledge=True)
        self.assertEqual(self.call("stella_create_article", args).status_code, 403)
        self.action.assert_not_called()
        self.enable(create_article=True)
        self.action.side_effect = [HTTPException(422, "请选择用途"),
                                   {"id": 9, "title": "示例文章", "open_in_stella": "/?open_article=9"}]
        self.assertEqual(self.call("stella_create_article", args).status_code, 422)
        args["intent"] = "explicit"
        result = self.call("stella_create_article", args).json()
        self.assertEqual(result["id"], 9)
        self.assertEqual(self.call("stella_create_article", args).json(), {**result, "replayed": True})
        self.assertEqual(self.action.call_count, 2)
        self.assertNotIn(args["url"], self.client.get("/api/workbuddy/activity").text)

    def test_corrected_party_selection_can_finish_once_after_input_validation(self):
        self.enable(create_case=True)
        args = {"title": "示例争议", "request_id": "case-17",
                "parties": [{"party_group": "other", "name": "匿名主体"}]}
        fields = {"案件名称": 1, "委托人": 1, "诉讼请求": 2}
        self.action.side_effect = [HTTPException(422, "请指定委托人"),
                                   {"id": 9, "title": args["title"], "open_in_stella": "/case-manager?case_id=9",
                                    "saved_fields": fields}]
        self.assertEqual(self.call("stella_create_case", args).status_code, 422)
        args["parties"][0]["party_group"] = "client"
        result = self.call("stella_create_case", args).json()
        self.assertEqual(result["saved_fields"], fields)
        self.assertEqual(self.call("stella_create_case", args).json(), {**result, "replayed": True})
        self.assertEqual(self.action.call_count, 2)
        rows = self.client.get("/api/workbuddy/activity?kind=write").json()["items"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "success")
        self.assertEqual([r["status"] for r in rows[0]["steps"]], ["failed", "success"])
        self.assertIn("诉讼请求 2", rows[0]["summary"])
        self.assertNotIn("匿名主体", str(rows))

    def test_registration_leaves_unrecognized_and_other_installation_config_intact(self):
        unrecognized = b'// Preserve existing settings format\n{}'
        foreign = {"mcpServers": {"stella-local": {"type": "stdio", "command": "fixture", "args": ["other"]}}}
        for original, state in [(unrecognized, "invalid"), (b'{"mcpServers":[]}', "invalid"),
                                (json.dumps(foreign).encode(), "conflict")]:
            with self.subTest(state=state):
                self.config.write_bytes(original)
                saved = self.enable()
                self.assertFalse(saved["registered"])
                self.assertEqual(saved["connection_state"], state)
                self.assertTrue(saved["message"])
                self.assertTrue(saved["configuration"])
                reloaded = self.client.get("/api/workbuddy/settings").json()
                for key in ("message", "configuration", "connection_state", "registered"):
                    self.assertEqual(reloaded[key], saved[key])
                self.assertNotIn("fixture", str(reloaded))
                self.assertEqual(self.config.read_bytes(), original)

    def test_write_needs_separate_grant_and_retry_is_idempotent(self):
        args = {"title": "测试文章", "content": "不要记录的正文" * 3500, "request_id": "job-17"}
        self.enable(**{scope: True for scope in SCOPES if scope not in WRITE_SCOPES.values()})
        self.assertEqual(self.call("stella_create_article", args).status_code, 403)
        self.action.assert_not_called()
        self.enable(knowledge=False, create_article=True)
        self.assertEqual(self.call("stella_list_readable_data", {}).json()["write_tools"], ["stella_create_article"])
        self.assertEqual(self.call("stella_create_case", {"title": "示例", "request_id": "a"}).status_code, 403)
        self.assertEqual(self.call("stella_create_article", {**args, "request_id": ""}).status_code, 422)
        self.assertEqual(self.call("stella_create_article", {**args, "override": True}).status_code, 422)
        result = self.call("stella_create_article", args).json()
        self.assertEqual(result["open_in_stella"], self.origin + "/?open_article=9")
        replay = self.call("stella_create_article", args).json()
        self.assertEqual(replay, {**result, "replayed": True})
        self.assertEqual(self.call("stella_create_article", {**args, "content": "变更"}).status_code, 409)
        self.action.assert_called_once_with("stella_create_article", {"title": args["title"], "content": args["content"]})
        page = self.client.get("/api/workbuddy/activity?kind=write&status=success").json()
        self.assertEqual([item["id"] for item in page["items"]], [result["activity_id"]])
        item = page["items"][0]
        self.assertEqual(item["open_in_stella"], "/?open_article=9")
        self.assertIn("测试文章", item["summary"])
        self.assertNotIn("不要记录的正文", str(page))
        self.assertNotIn("job-17", str(page))
        self.enable()
        self.assertEqual(self.call("stella_create_article", args).status_code, 403)

    def test_receipts_exclude_private_data_and_remain_after_revoke(self):
        path = "/api/workbuddy/activity"
        self.assertEqual(self.client.get(path).json()["items"], [])
        self.enable(article_details=True)
        self.call("stella_read_records", {"type": "article_text", "record_id": 8})
        self.call("stella_search_knowledge", {"query": "示例检索"})
        self.call("stella_get_case", {"case_id": 1})
        token = json.loads(self.pairing.read_bytes())["token"]
        self.client.delete("/api/workbuddy/settings", headers={"Origin": self.origin})
        self.assertEqual(self.call("stella_create_case", {}, token=token).status_code, 401)
        activity = self.client.get(path)
        self.assertEqual(activity.headers["cache-control"], "no-store")
        rows = activity.json()["items"]
        self.assertEqual(rows[0]["label"], "撤销连接授权")
        self.assertEqual(self.client.get(path + "?kind=read&status=failed").json()["items"], [rows[1]])
        self.assertEqual(self.client.get(path + "?limit=2").json()["next_offset"], 2)
        self.assertEqual(self.client.get(path + "?limit=2&offset=2").json()["items"], rows[2:4])
        for private in ("示例检索", token, "这是全文", "payload_digest", "request_key", "receipt"):
            self.assertNotIn(private, str(rows))
        for headers in ({"Origin": "https://third-party.invalid"}, {"X-Forwarded-For": "127.0.0.1"},
                        {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.client.get(path, headers=headers).status_code, 403)
        self.assertEqual(self.client.get(path + "?limit=500").status_code, 422)
        self.assertEqual(self.client.get(path + "?status=unknown").status_code, 422)

    def test_activity_categories_filter_before_paging_and_resolve_only_linked_titles(self):
        path = "/api/workbuddy/activity"
        self.enable(article_details=True, case_materials=True, cases=True)
        self.call("stella_read_records", {"type": "article_text", "record_id": 8})
        self.call("stella_read_records", {"type": "indexed_file_text", "record_id": 1})
        self.call("stella_get_case", {"case_id": 1})
        self.call("stella_read_records", {"type": "indexed_file_text", "record_id": 2})
        self.assertEqual(self.client.get(path + "?category=unknown").status_code, 422)
        first = self.client.get(path + "?category=materials&limit=1").json()
        self.assertEqual(first["items"][0]["status"], "failed")
        self.assertNotIn("subject", first["items"][0])
        self.assertEqual(first["next_offset"], 1)
        second = self.client.get(path + "?category=materials&offset=1&limit=1").json()
        self.assertIsNone(second["next_offset"])
        self.assertEqual(second["items"][0]["subject"], "测试文档")
        self.assertEqual(second["items"][0]["details"]["关联案件"], "示例合同争议")
        rows = self.client.get(path + "?category=research&kind=read&status=success").json()["items"]
        self.assertEqual([row["subject"] for row in rows], ["测试文章"])
        case = self.client.get(path + "?category=cases").json()["items"][0]
        self.assertEqual(case["subject"], "示例合同争议")
        self.assertIn("示例01号", case["details"]["当前案号与法院"])
        for private in ("这是全文", "敏感备注", "已删除案件文档", "可供读取的索引正文", "/fictional-only/"):
            self.assertNotIn(private, self.client.get(path).text)

    def test_case_activity_matches_exact_links_and_whole_groups_before_pagination(self):
        from backend.workbuddy_activity import Activity
        activity = Activity(self.runtime)
        path = "/api/workbuddy/activity/search"
        headers = {"Origin": self.origin}
        def search(**filters):
            response = self.client.post(path, headers=headers, json={"case_id": 1, **filters})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        with self.get_db() as db:
            db.execute("UPDATE case_manager_cases SET title='示例合同争议' WHERE id=3")
        activity.log("Stella", "read", "查看案件", "案件 #1", link="/case-manager?case_id=1")
        activity.write("test", "stella_create_todo", {"request_id":"todo"}, lambda *_: dict(
            id=3, title="复核清单", case_id=1, open_in_stella="/case-manager?tab=todos"))
        task = {"id":"example", "case":{"case_id":1}}
        activity.log("Stella", "connection", "预填 · 案件时间轴", "已预填", task=task)
        activity.log("Stella", "read", "交回 · 案件时间轴", "已交回", task={"id":"example"})
        activity.log("Stella", "read", "交回 · 起草文书", "已交回", task={"id":"other", "case":{"case_id":3}})
        activity.log("Stella", "read", "查看案件", "示例合同争议", link="/case-manager?case_id=10")
        with activity.db() as db:
            db.executemany("""INSERT INTO activity(created_at,source,kind,label,status,summary)
                VALUES ('2099-12-30','Stella','read','查找案件','success',?)""", [("示例合同争议",)] * 130)
        first = search(limit=1)
        self.assertEqual(first["next_offset"], 1)
        trace, = first["items"]
        self.assertEqual(len(trace["steps"]), 2)
        self.assertEqual(trace["task_event"], trace["id"])
        self.assertEqual(trace["open_in_stella"], "/case-manager?case_id=1")
        self.assertEqual(trace["steps"][0]["open_in_stella"], "/case-manager?case_id=1")
        self.assertEqual(search(query="已交回", category="analysis", kind="read")["items"], [trace])
        self.assertEqual(search(category="drafting")["items"], [])
        self.assertEqual(search(case_id=3, category="drafting")["items"][0]["label"], "交回 · 起草文书")
        second = search(offset=1, limit=2)
        self.assertIsNone(second["next_offset"])
        self.assertEqual([r["label"] for r in second["items"]], ["新增待办", "查看案件"])
        self.assertTrue(all("task_event" not in row for row in second["items"]))
        for invalid in (True, 0, -1, "1", 2**63, None):
            self.assertEqual(self.client.post(path, headers=headers, json={"case_id":invalid}).status_code, 422)

    def test_activity_file_targets_follow_stored_ids_and_grants_not_names_or_paths(self):
        import hashlib
        from backend.workbuddy_activity import Activity

        self.enable(case_materials=True, add_material=True)
        folder = self.runtime / "bound"
        payload = b"test material"
        digest = hashlib.sha256(payload).hexdigest()
        with self.get_db() as db:
            db.executescript("""
                CREATE TABLE case_manager_folder_bindings(case_id, real_path, device_id, inode, native_locator);
                CREATE TABLE case_manager_files(id, case_id, relative_path, sha256, created_at);
                ALTER TABLE case_manager_local_file_index ADD COLUMN relative_path;
                ALTER TABLE case_manager_local_file_index ADD COLUMN sha256;
                ALTER TABLE case_manager_local_file_index ADD COLUMN updated_at;
                ALTER TABLE case_manager_local_file_index ADD COLUMN size_bytes;
                ALTER TABLE case_manager_local_file_index ADD COLUMN extraction_status;
                DELETE FROM case_manager_local_file_index;
            """)
            db.execute("INSERT INTO case_manager_folder_bindings(case_id,real_path) VALUES (1,?)", (str(folder),))
            for number in (1, 2):
                relative = f"目录{number}/同名.txt"
                (folder / relative).parent.mkdir(parents=True)
                (folder / relative).write_bytes(payload)
                db.execute("""INSERT INTO case_manager_local_file_index
                           (id,case_id,display_name,relative_path,sha256,updated_at)
                           VALUES (?,1,'同名.txt',?,?,'2020-01-01')""", (number, relative, digest))
            db.execute("INSERT INTO case_manager_files VALUES (1,1,'目录2/同名.txt',?,'2020-01-01')", (digest,))
        self.call("stella_read_records", {"type":"indexed_file_text", "record_id":1})
        self.call("stella_read_records", {"type":"indexed_case_files"})
        Activity(self.runtime).write("test", "stella_add_material", {"request_id":"save"}, lambda *_: dict(
            id=1, title="同名.txt", case_id=1, open_in_stella="/case-files?case_id=1"))
        records = self.client.get("/api/workbuddy/activity?category=materials").json()["items"]
        saved, listing, indexed = records
        self.assertEqual(listing["line_links"], ["/case-files?case_id=1"] * 2)
        self.assertEqual(listing["line_file_events"], [listing["id"]] * 2)
        self.assertNotIn("目录2/", str(records))
        self.assertNotIn(digest, str(records))
        self.assertNotIn("_file_id", str(records))

        def target(event, status=200, **fields):
            response = self.client.post("/api/workbuddy/tasks/activity-file",
                headers={"Origin":self.origin, "X-Stella-Tasks":"1"}, json={"event":event, **fields})
            self.assertEqual(response.status_code, status, response.text)
            self.assertNotIn(str(folder), response.text)
            return response.json()

        first = {"case_id":1, "path":"目录1/同名.txt"}
        second = {"case_id":1, "path":"目录2/同名.txt"}
        self.assertEqual(target(indexed["file_event"]), first)
        self.assertEqual(target(saved["file_event"], path="../override"), second)
        self.assertEqual(target(listing["id"], line=0), second)
        self.assertEqual(target(listing["id"], line=1), first)
        # An identical copy cannot stand in for the original directory or a redirected file.
        with self.get_db() as db:
            db.execute("UPDATE case_manager_folder_bindings SET inode=?", (str(folder.stat().st_ino + 1),))
        target(indexed["id"], 404)
        with self.get_db() as db:
            db.execute("UPDATE case_manager_folder_bindings SET inode=?", (str(folder.stat().st_ino),))
        if os.name != "nt":
            original = folder / first["path"]
            original.unlink()
            original.symlink_to(folder / second["path"])
            target(indexed["id"], 404)
            original.unlink()
            original.write_bytes(payload)
        self.assertEqual(target(indexed["id"]), first)
        target(listing["id"], 404)
        target(saved["id"], 404, line=0)
        target(listing["id"], 422, line=False)
        self.enable(case_materials=False, add_material=True)
        target(indexed["id"], 403)
        target(listing["id"], 403, line=0)
        self.assertEqual(target(saved["id"]), second)
        (folder / second["path"]).write_bytes(b"replacement")
        target(saved["id"], 404)
        (self.runtime / "external.txt").write_bytes(payload)
        with self.get_db() as db:
            db.execute("UPDATE case_manager_files SET relative_path='../external.txt'")
        target(saved["id"], 404)
        self.enable(case_materials=True, add_material=False)
        target(saved["id"], 403)
        with self.get_db() as db:
            db.execute("UPDATE case_manager_local_file_index SET updated_at='2099-01-01' WHERE id=1")
        target(indexed["id"], 404)
        target(listing["id"], 404, line=1)

    def test_legacy_handoff_and_separate_shortcut_count_before_pagination(self):
        from backend.workbuddy_activity import Activity
        activity = Activity(self.runtime)
        with activity.db() as db:
            db.execute("DROP TABLE activity_task")
            legacy_case_history(db)
        path = "/api/workbuddy/activity"
        result = self.client.get(path + "?category=create_case&limit=1").json()
        case, = result["items"]
        self.assertEqual(result["next_offset"], 1)
        self.assertEqual(case["subject"], "示例合同争议")
        self.assertEqual(case["grouping"], "legacy")
        self.assertNotIn("task_event", case)
        self.assertEqual([step["label"] for step in case["steps"]], ["预填 · 从材料建案", "领取 · 从材料建案", "新建案件"])
        self.assertEqual(case["open_in_stella"], "/case-manager?case_id=1")
        second = self.client.get(path + "?category=create_case&limit=1&offset=1").json()
        launches, = second["items"]
        self.assertIsNone(second["next_offset"])
        self.assertEqual(launches["grouping"], "prefills")
        self.assertEqual(len(launches["steps"]), 4)
        result = self.client.post(path + "/search", headers={"Origin":self.origin},
                                  json=dict(query="领取 (2099)示例01号", kind="write"))
        self.assertEqual(result.json()["items"], [case])
        self.assertEqual(self.client.post(path + "/search", headers={"Origin":self.origin},
                         json={"case_id":1}).json()["items"], [case])
        with sqlite3.connect(activity.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM activity").fetchone()[0], 8)
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='activity_task'").fetchone())
        activity.log("Stella", "connection", "预填 · 从材料建案", "已请求打开新任务，等待发送", task={"id":"new"})
        self.assertEqual(self.client.get(path + "?category=create_case&kind=read").json()["items"], [case])

    def test_legacy_overlap_expiry_and_exact_task_boundaries(self):
        from backend.workbuddy_activity import Activity
        activity = Activity(self.runtime)
        with activity.db() as db:
            def add(stamp, phase):
                source, kind, label, summary = {
                    "start": ("Stella","connection","预填 · 收录文章","请在 WorkBuddy 点击发送"),
                    "claim": ("WorkBuddy · MCP","read","领取 · 收录文章","已读取本次任务"),
                    "write": ("WorkBuddy · MCP","write","新增知识库文章","已保存"),
                }[phase]
                return db.execute("""INSERT INTO activity(created_at,source,kind,label,status,summary)
                   VALUES (?,?,?,?,'success',?)""", ("2099-01-01T" + stamp,source,kind,label,summary)).lastrowid
            add("09:00:00","start")
            add("09:01:00","start")
            add("09:02:00","claim")
            add("09:03:00","write")
            add("10:00:00","start")
            add("10:30:01","claim")
            add("11:00:00","start")
            add("11:00:01","claim")
            exact = add("11:00:02","write")
            db.execute("INSERT INTO activity_task(activity_id,task_key) VALUES (?,'exact')", (exact,))
            add("11:00:03","write")
        rows = self.client.get("/api/workbuddy/activity?category=article").json()["items"]
        self.assertEqual(len(rows), 8)
        self.assertEqual([i["created_at"][-2:] for i in rows[0]["steps"]], ["00","01","03"])
        self.assertTrue(all("steps" not in row for row in rows[1:]))

    def test_legacy_article_retry_and_filing_do_not_mix(self):
        from backend.workbuddy_activity import Activity, _digest
        activity = Activity(self.runtime)
        with activity.db() as db:
            db.execute("""INSERT INTO activity(created_at,source,kind,label,status,summary) VALUES
                ('2099-01-01T23:56:00','Stella','connection','预填 · 一张网自动化立案','success','请在 WorkBuddy 点击发送'),
                ('2099-01-01T23:57:00','WorkBuddy · MCP','read','领取 · 一张网自动化立案','success','已读取本次任务'),
                ('2099-01-01T23:58:00','Stella','connection','预填 · 收录文章','success','请在 WorkBuddy 点击发送'),
                ('2099-01-01T23:58:01','WorkBuddy · MCP','read','领取 · 收录文章','success','已读取本次任务'),
                ('2099-01-01T23:58:05','WorkBuddy · MCP','write','新增知识库文章','failed','参数不符合要求（422）'),
                ('2099-01-01T23:59:01','WorkBuddy · MCP','write','新增知识库文章','success','示例文章')""")
        with sqlite3.connect(self.database) as db:
            db.execute("CREATE TABLE automated_filing_jobs(id INTEGER PRIMARY KEY,created_at TEXT,real_path TEXT,facts_json TEXT)")
            db.execute("""INSERT INTO automated_filing_jobs VALUES
                (1,'2099-01-02T00:01:00','execution:workbuddy:private-id','{"case_name":"示例执行"}')""")
        path = "/api/workbuddy/activity"
        filing, article = self.client.get(path).json()["items"]
        self.assertEqual(filing["subject"], "示例执行")
        self.assertEqual(len(filing["steps"]), 3)
        self.assertNotIn("private-id", str(filing))
        self.assertEqual([s["status"] for s in article["steps"]], ["success","success","failed","success"])
        self.assertEqual(self.client.get(path + "?status=failed").json()["items"], [])
        for query in ("2099-01-01 23:57", "2099-01-02", "23:56:00 示例执行"):
            response = self.client.post(path + "/search", headers={"Origin": self.origin}, json={"query": query})
            self.assertEqual(response.json()["items"], [filing])
        self.assertNotIn("task_event", filing)
        for key in ("private-id", "unrelated"):
            activity.log("WorkBuddy · MCP", "read", "领取 · 一张网自动化立案", "已读取本次任务", task={"id":key})
        with self.get_db() as db:
            trace, = activity.page(db, 0, 1, "all", "all", "filing", task_key=_digest("private-id"))["items"]
        self.assertEqual(trace["id"], filing["id"])
        self.assertEqual([step["kind"] for step in trace["steps"]], ["read", "write"])
        self.assertEqual(activity.task_key(trace["task_event"]), _digest("private-id"))
        self.assertNotIn(_digest("private-id"), str(trace))

    def test_unlinked_history_stays_distinct_and_search_goes_beyond_first_batch(self):
        from backend.workbuddy_activity import Activity
        activity = Activity(self.runtime)
        with activity.db() as db:
            db.execute("DROP TABLE activity_task")  # earlier installation
            db.executemany("""INSERT INTO activity(created_at,source,kind,label,status,summary)
                              VALUES ('2026-01-01T12:00:00','Stella','connection','预填 · 收录文章','success',?)""",
                           [("旧标题",), ("旧标题",)] + [("同秒记录",)] * 140)
        headers = {"Origin": self.origin}
        path = "/api/workbuddy/activity/search"
        def page(offset):
            return self.client.post(path, headers=headers, json=dict(query="旧标题", limit=1, offset=offset)).json()
        first = page(0)
        self.assertEqual(first["next_offset"], 1)
        self.assertEqual(first["items"][0]["id"], 2)
        activity.log("Stella", "connection", "预填 · 收录文章", "同秒记录")
        second = page(1)
        self.assertEqual(second["items"][0]["id"], 1)
        self.assertIsNone(second["next_offset"])
        self.assertNotIn("steps", second["items"][0])
        for _ in range(2):
            activity.log("Stella", "read", "案管识别", "WorkBuddy 已返回识别结果")
        rows = self.client.get("/api/workbuddy/activity?category=recognition").json()["items"]
        self.assertEqual([row["label"] for row in rows], ["案管识别", "案管识别"])
        self.assertNotEqual(rows[0]["id"], rows[1]["id"])

    def test_interrupted_or_concurrent_submission_never_replays_a_business_write(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        self.enable(add_material=True)
        entered, release = Event(), Event()
        def fail(*_):
            entered.set()
            release.wait(5)
            raise HTTPException(409, "文件无法保存")
        self.action.side_effect = fail
        args = {"request_id": "fixture-1", "case_id": 1, "filename": "sample.txt", "content": "正文"}
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(self.call, "stella_add_material", args)
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(self.call("stella_add_material", args).status_code, 409)
                pending = self.client.get("/api/workbuddy/activity?status=running").json()["items"]
                self.assertEqual(len(pending), 1)
            finally:
                release.set()
            self.assertEqual(request.result().status_code, 409)
        self.assertEqual(self.call("stella_add_material", args).status_code, 409)
        failures = self.client.get("/api/workbuddy/activity?status=failed").json()["items"]
        self.assertEqual(failures[0]["id"], pending[0]["id"])
        self.action.assert_called_once()

    def test_stdio_optional_task_reference_is_limited_to_workbuddy_queries(self):
        from backend.codex_tasks import tools_for
        query_tools = {"stella_search_knowledge", "stella_read_records", "stella_find_cases",
                       "stella_get_case", "stella_list_schedule"}
        rpc = {"id": 1, "jsonrpc": "2.0"}
        tools = respond(dict(rpc, method="tools/list"), self.pairing)["result"]["tools"]
        schemas = {t["name"]: t["inputSchema"] for t in tools}
        self.assertEqual({name for name, s in schemas.items() if "task_id" in s["properties"]
                          and "task_id" not in s["required"]}, query_tools)
        key = "WB0123456789abcdef"
        codex = tools_for({"kind":"custom"}, dict(knowledge=True, article_details=True, cases=True, schedule=True))
        for name in query_tools:
            self.assertRegex(key, schemas[name]["properties"]["task_id"]["pattern"])
            self.assertNotIn("task_id", codex[name]["inputSchema"]["properties"])
        for args in ({"query": "示例", "task_id": key}, {"query": "独立检索"}):
            params = {"name": "stella_search_knowledge", "arguments": args}
            with patch("backend.workbuddy_stdio.call_stella", return_value={"items": []}) as send:
                respond(dict(rpc, method="tools/call", params=params), self.pairing)
                send.assert_called_once_with(self.pairing, params["name"], args)

    def test_stdio_waits_for_source_switch_and_preserves_task_submission(self):
        from backend import main, workbuddy_stdio
        self.enable()
        gate = FastAPI()
        gate.middleware("http")(main.prevent_stale_runtime)
        with TestClient(gate) as client, patch.object(main, "runtime_source_status", return_value={
                "restart_required": True, "source_status": "stale"}):
            blocked = client.post("/api/workbuddy/call")
        self.assertEqual(blocked.status_code, 503)
        stale = Mock(status=blocked.status_code)
        stale.read.return_value = blocked.content
        done = Mock(status=200)
        done.read.return_value = b'{"state":"done"}'
        args = {"task_id": "WB0123456789abcdef", "result": "匿名成果"}
        with patch("http.client.HTTPConnection") as http, patch("backend.workbuddy_stdio.time.sleep") as sleep:
            conn = http.return_value
            conn.connect.side_effect = [None, ConnectionRefusedError(), None]
            conn.getresponse.side_effect = [stale, done]
            self.assertEqual(workbuddy_stdio.call_stella(self.pairing, "stella_submit_task", args), {"state":"done"})
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [int(blocked.headers["Retry-After"]), 0.5])
            first, second = conn.request.call_args_list
            self.assertEqual(first, second)
            self.assertEqual(json.loads(second.args[2])["arguments"], args)

    def test_stdio_never_replays_uncertain_writes_or_ordinary_503(self):
        from backend.workbuddy_stdio import call_stella
        self.enable()
        for data in (b'{"detail":"service busy"}', b'{"restart_required":1,"source_status":"stale"}',
                     b'{"restart_required":true}', b'{"restart_required":true,', ConnectionResetError()):
            with self.subTest(data=data), patch("http.client.HTTPConnection") as http, \
                    patch("backend.workbuddy_stdio.time.sleep") as sleep:
                conn = http.return_value
                conn.getresponse.return_value.status = 503
                conn.getresponse.return_value.read.side_effect = [data]
                with self.assertRaises(ValueError):
                    call_stella(self.pairing, "stella_create_todo", {"request_id":"test", "title":"匿名事项"})
                conn.request.assert_called_once()
                sleep.assert_not_called()

    def test_discovery_marks_only_add_operations_as_writes(self):
        tools = respond({"id": 7, "jsonrpc": "2.0", "method": "tools/list"}, self.pairing)["result"]["tools"]
        writes = [t for t in tools if not t["annotations"]["readOnlyHint"]]
        self.assertEqual({tool["name"] for tool in writes}, set(WRITE_SCOPES) | {"stella_submit_task"})
        fields = next(t for t in writes if t["name"] == "stella_create_case")["inputSchema"]["properties"]
        self.assertNotIn("party_contact", fields)
        self.assertNotIn("court_contact", fields)
        self.assertEqual(set(fields["contacts"]["items"]["properties"]),
                         {"category", "role_type", "name", "phone", "department", "organization", "email", "notes"})
        for tool in writes:
            identifier = "task_id" if tool["name"] == "stella_submit_task" else "request_id"
            self.assertIn(identifier, tool["inputSchema"]["required"])
            self.assertNotIn("path", tool["inputSchema"]["properties"])
            self.assertFalse(tool["inputSchema"]["additionalProperties"])

    def test_bridge_traffic_is_attributed_only_for_direct_skill_and_never_grants_access(self):
        from backend import main
        from backend.workbuddy_activity import Activity
        # This client skips application startup. Refresh its sample as startup would.
        main._SOURCE_MONITOR.refresh()
        client = TestClient(main.app, base_url=self.origin, client=("127.0.0.1", 49200))
        self.addCleanup(client.close)
        headers = {"User-Agent": "WorkBuddy-StellaBridge/1.0", "Authorization": "Basic fixture"}
        with patch.object(main, "RUNTIME_DIR", self.runtime), \
                patch.object(main, "is_local_access_trusted", return_value=False), \
                patch.object(main, "check_basic_auth_header", return_value=False), \
                patch.object(main, "check_session_cookie", return_value=False):
            self.assertEqual(client.get("/api/stats", headers=headers).status_code, 401)
            self.assertEqual(client.get("/api/workbuddy/activity", headers=headers).status_code, 401)
        with patch.object(main, "RUNTIME_DIR", self.runtime), \
                patch.object(main, "is_local_access_trusted", return_value=True):
            for extras in ({"User-Agent": "ordinary"}, {"Origin": self.origin},
                           {"X-Forwarded-For": "127.0.0.1"}, {"Authorization": "Bearer fixture"}):
                client.get("/api/nonexistent", headers={**headers, **extras})
            self.assertFalse(Activity(self.runtime).path.exists())
            self.assertEqual(client.get("/api/nonexistent?private=query-xyz", headers=headers).status_code, 404)
            response = self.client.get("/api/workbuddy/activity")
            self.assertEqual(response.status_code, 200)
            rows = response.json()["items"]
            self.assertEqual(len(rows), 1)
            self.assertIn("技能", rows[0]["source"])
            self.assertEqual(rows[0]["status"], "failed")
            for value in ("query-xyz", "fixture", "nonexistent"):
                self.assertNotIn(value, response.text)

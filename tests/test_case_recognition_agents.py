"""Case drawer requests against the real routes, temporary grants and anonymous database."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.case_recognition_agents import workbuddy_recognize
from backend.codex_client import CodexError
from backend.workbuddy_connector import create_router
from tests.case_manager_fixture import case_manager_client
from tests.test_codex_tasks import Server


class RecognitionTests(unittest.TestCase):
    origin = "http://127.0.0.1:17650"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Path(temp.name)
        self.config = self.runtime / "mcp.json"
        self.default = AsyncMock(side_effect=AssertionError("unexpected API call"))
        fixture, self.db = case_manager_client(self.runtime / "fixture.db", ai_call=self.default)
        self.addCleanup(fixture.close)
        app = fixture.app
        app.include_router(create_router(self.runtime, self.db, None, None,
                                         workbuddy_config=self.config, app_state=app.state))
        self.client = self.enterContext(TestClient(app, base_url=self.origin, client=("127.0.0.1", 49200)))
        self.enterContext(patch("backend.codex_tasks.executable", return_value="fixture"))
        self.enterContext(patch("backend.codex_tasks.AppServer", return_value=Server()))
        self.wb = self.enterContext(patch("backend.case_recognition_agents.workbuddy_recognize"))
        self.cx = self.enterContext(patch("backend.codex_tasks.CodexTasks.recognize"))
        self.km = self.enterContext(patch("backend.kimi_tasks.KimiTasks.recognize"))
        self.kimi_account = self.enterContext(patch("backend.kimi_profile.account_id", return_value="fixture-kimi"))
        self.enterContext(patch("backend.kimi_profile.command", return_value=["fixture"]))
        self.enterContext(patch("backend.kimi_tasks.KimiServer", return_value=Server()))
        self.enterContext(patch("backend.case_notice_recognition.call_ai_with_fallback", self.default))
        self.enterContext(patch("backend.judicial_messages.call_ai_with_fallback", self.default))
        self.addCleanup(self.default.assert_not_awaited)

    def enable(self, name):
        response = self.client.put("/api/" + name + "/settings", headers={"origin": self.origin},
                                   json={"knowledge": True} if name == "workbuddy" else {})
        self.assertEqual(response.status_code, 200, response.text)

    def recognize(self, kind, agent, text="测试", extra=None, **options):
        headers = {"origin": self.origin, "X-Stella-Recognition-Agent": agent, **(extra or {})}
        if kind == "contacts":
            return self.client.post("/api/case-manager/contacts/ai-split", headers=headers, json={"text": text})
        if kind == "sms":
            return self.client.post("/api/case-manager/judicial-messages/import", headers=headers,
                                    json={"text": text, "confirmed": True, **options})
        return self.client.post(f"/api/case-manager/{kind}/recognize", headers=headers, data={"text": text}, **options)

    def test_configuration_and_three_agents_all_six_forms(self):
        def flags():
            return self.client.get("/api/ai-task-center/recognition").json()
        self.assertEqual(flags(), {"workbuddy": False, "codex": False, "kimi": False, "harness": False})
        self.enable("codex")
        self.assertEqual(flags(), {"workbuddy": False, "codex": True, "kimi": False, "harness": False})
        self.enable("workbuddy")
        self.assertEqual(flags(), {"workbuddy": True, "codex": True, "kimi": False, "harness": False})
        self.assertEqual(self.recognize("todos", "kimi").status_code, 403)
        self.km.assert_not_called()
        self.enable("kimi")
        self.assertEqual(flags(), {"workbuddy": True, "codex": True, "kimi": True, "harness": False})
        self.enterContext(patch("backend.harness_tasks.HarnessTasks.installed", return_value=True))
        self.enterContext(patch("backend.harness_profile.stella_key", return_value="anonymous"))
        self.enterContext(patch("backend.harness_client.HarnessServer", return_value=Server()))
        harness = self.enterContext(patch("backend.harness_tasks.HarnessTasks.recognize"))
        self.enable("harness")
        self.assertTrue(flags()["harness"])
        contact = "示例法官 020-12345678"
        sms = "【测试法院】请于2099年2月2日9时开庭。"
        models = {"workbuddy": self.wb, "codex": self.cx, "kimi": self.km, "harness": harness}
        for agent, model in models.items():
            model_name = "deepseek harness" if agent == "harness" else agent
            for provider in models.values():
                provider.reset_mock()
            for kind, fields in (
                ("todos", {"todo_title": "整理资料", "remind_at": "2099-01-11 09:00"}),
                ("appeals", {"appeal_type": "管辖权异议", "period_days": 10}),
                ("hearings", {"location": "演示楼第三庭", "hearing_at": "2099-02-01 10:00"}),
                ("preservations", {"items": [{"asset_content": "测试房屋"}, {"asset_content": "测试车辆"}]}),
            ):
                model.return_value = json.dumps({**fields, "case_id": 888}, ensure_ascii=False)
                response = self.recognize(kind, agent, "", files={"files": ("通知.txt", "匿名通知".encode())})
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertIn("匿名通知", model.call_args.args[-1])
                self.assertNotIn("匿名通知", model.call_args.args[-2])
                self.assertTrue(data["ai"]["used"])
                self.assertEqual(data["ai"]["model"].lower(), model_name)
                self.assertFalse(data["item"].get("case_id"))
                if kind == "preservations":
                    self.assertEqual([row["asset_content"] for row in data["items"]], ["测试房屋", "测试车辆"])
                else:
                    for key, expected in fields.items():
                        self.assertEqual(data["item"][key], expected)
            model.return_value = '{"contacts":[{"name":"示例法官","phone":"020-99999999"}]}'
            self.assertEqual(self.recognize("contacts", agent, contact).json()["contacts"][0]["phone"], "020-12345678")
            model.return_value = json.dumps({"category": "开庭/庭询/听证", "summary": "出席庭审", "case_id": 999})
            saved = self.recognize("sms", agent, sms, sender=agent, received_at="2099-01-01T08:05")
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertIn(sms, model.call_args.args[-1])
            with self.db() as db:
                row = db.execute("SELECT * FROM case_manager_judicial_messages WHERE id=?", (saved.json()["id"],)).fetchone()
                self.assertEqual(row["ai_model"].lower(), model_name)
                self.assertEqual(json.loads(row["extracted_json"])["summary"], "出席庭审")
                self.assertEqual(row["raw_body"], sms)
                self.assertIsNone(row["matched_case_id"])
                self.assertIsNone(row["suggested_case_id"])
                self.assertEqual(row["received_at"], "2099-01-01T08:05:00")
            self.assertTrue(self.recognize("sms", agent, sms, sender=agent, received_at="2099-01-01T08:05").json()["duplicate"])
            self.assertEqual(model.call_count, 6)
            for name, other in models.items():
                if name != agent:
                    other.assert_not_called()
            path = f"/api/{agent}/activity"
            records = self.client.get(path + "?kind=read").json()["items"]
            self.assertCountEqual([row["label"] for row in records], [
                "案管识别 · 待办事项", "案管识别 · 上诉/异议期", "案管识别 · 开庭提醒",
                "案管识别 · 财产保全", "案管识别 · 联系人", "案管识别 · 司法短信",
            ])
            self.assertEqual(self.client.get(path + "?category=recognition").json()["items"], records)
            destinations = {row["label"].split(" · ")[1]: row["open_in_stella"] for row in records}
            self.assertEqual(destinations, {
                "待办事项": "/case-manager?tab=todos", "上诉/异议期": "/case-manager?tab=appeals",
                "财产保全": "/case-manager?tab=preservations", "开庭提醒": "/case-manager?tab=hearings",
                "司法短信": "/case-manager?tab=judicialMessages", "联系人": "",
            })
            for private in ("通知.txt", "匿名通知", "示例法官", "020-12345678", "测试房屋", "出席庭审", sms):
                self.assertNotIn(private, str(records))
        with self.db() as db:
            for table in ("todos", "appeals", "hearings", "preservations", "message_links"):
                self.assertEqual(db.execute("SELECT count(*) FROM case_manager_" + table).fetchone()[0], 0)
        self.client.delete("/api/harness/settings", headers={"origin": self.origin})
        self.client.delete("/api/codex/settings", headers={"origin": self.origin})
        self.assertEqual(flags(), {"workbuddy": True, "codex": False, "kimi": True, "harness": False})
        self.client.delete("/api/kimi/settings", headers={"origin": self.origin})
        self.assertEqual(flags(), {"workbuddy": True, "codex": False, "kimi": False, "harness": False})

    def test_kimi_account_change_during_recognition_discards_result_without_fallback(self):
        self.enable("workbuddy")
        self.enable("codex")
        self.enable("kimi")
        def switch_account(*args):
            self.kimi_account.return_value = "different-kimi"
            return '{"todo_title":"不能使用的结果"}'
        self.km.side_effect = switch_account
        self.assertEqual(self.recognize("todos", "kimi").status_code, 409)
        self.assertEqual(self.recognize("todos", "kimi").status_code, 403)
        self.assertEqual(self.client.get("/api/ai-task-center/recognition").json(),
                         {"workbuddy": True, "codex": True, "kimi": False, "harness": False})
        self.km.assert_called_once()
        self.cx.assert_not_called()
        self.wb.assert_not_called()

    def test_preservation_matching_requires_source_evidence_and_a_unique_case(self):
        self.enable("codex")
        number = "（2026）粤0101民初123号"
        other = "（2026）粤0101民初456号"
        party = "匿名测试甲公司"
        with self.db() as db:
            for key, docket in enumerate((number, other), 1):
                db.execute("""INSERT INTO case_manager_cases(id,title,created_at,updated_at)
                              VALUES (?,?,'old','old')""", (key, party + str(key)))
                db.execute("""INSERT INTO case_manager_case_numbers(case_id,case_no,court,created_at,updated_at)
                              VALUES (?,?,'测试法院','old','old')""", (key, docket))
        self.cx.return_value = json.dumps({"case_no": number, "case_numbers": [number],
                                           "respondent": party, "items": [{"asset_content": "测试房屋"}]})
        for text in ("查封测试房屋", party + " 查封测试房屋", number + "、" + other,
                     "（2026）粤0101民初999号 查封测试房屋"):
            with self.subTest(text=text):
                draft = self.recognize("preservations", "codex", text).json()
                self.assertIsNone(draft["matched_case"])
                self.assertFalse(draft["item"]["case_id"])
                if number not in text:
                    self.assertNotIn(number, draft["case_numbers"])
                    self.assertNotEqual(draft["item"]["case_no"], number)
        draft = self.recognize("preservations", "codex", other + " 查封测试房屋").json()
        self.assertEqual((draft["item"]["case_no"], draft["item"]["case_id"]), (other, 2))
        self.assertEqual(draft["items"][0]["case_id"], 2)

    def test_sms_preview_local_confirm_current_text_and_retry_without_sending_case_candidates(self):
        self.enable("codex")
        with self.db() as db:
            db.execute("UPDATE case_manager_message_settings SET ai_enabled=0")
            db.execute("""INSERT INTO case_manager_cases(id,title,created_at,updated_at)
                          VALUES (1,'不应发给智能体的案名','old','old')""")
            db.execute("""INSERT INTO case_manager_case_numbers(case_id,case_no,court,created_at,updated_at)
                          VALUES (1,'（2026）粤0101民初123号','不应外发的法院','old','old')""")
        preview = self.client.post("/api/case-manager/judicial-messages/import-preview",
                                   files={"file": ("通知.txt", "待修改原文".encode())})
        self.assertEqual(preview.json()["text"], "待修改原文")
        self.assertEqual(self.recognize("sms", "codex", "待修改原文", confirmed=False).status_code, 400)
        self.cx.assert_not_called()
        sms = "（2026）粤0101民初123号 11月2日9时开庭。\n编号 4321 1234"
        self.cx.return_value = '{"category":"其他重要通知","summary":"异常结果","category_confidence":"invalid"}'
        self.assertEqual(self.recognize("sms", "codex", sms).status_code, 502)
        activity = self.client.post("/api/codex/activity/search", headers={"origin": self.origin},
                                    json={"query": "司法短信", "category": "recognition"}).json()
        self.assertEqual([row["status"] for row in activity["items"]], ["failed"])
        with self.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM case_manager_judicial_messages").fetchone()[0], 0)
        self.cx.return_value = json.dumps({"category":"开庭/庭询/听证", "summary":"请参加庭审", "case_id":123,
                                           "event_at":"2099-11-02 09:00", "location":"原文未载地点"})
        saved = self.recognize("sms", "codex", sms)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertFalse(saved.json()["duplicate"])
        prompt = self.cx.call_args.args[-1]
        self.assertEqual(json.loads(prompt)["sms"], sms)
        for value in ("待修改原文", "不应发给智能体的案名", "不应外发的法院"):
            self.assertNotIn(value, prompt)
        with self.db() as db:
            row = db.execute("SELECT * FROM case_manager_judicial_messages").fetchone()
            fields = json.loads(row["extracted_json"])
            self.assertEqual((row["ai_model"],row["suggested_case_id"],row["matched_case_id"]), ("Codex",1,None))
            self.assertEqual(row["raw_body"], sms)
            self.assertEqual((fields["event_at"],fields["location"],fields["summary"]), ("","","请参加庭审"))
            self.assertEqual(db.execute("SELECT count(*) FROM case_manager_hearings").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT ai_enabled FROM case_manager_message_settings").fetchone()[0], 0)

    def test_sms_busy_or_revoked_does_not_save_or_retry_with_another_model(self):
        self.enable("workbuddy")
        self.enable("codex")
        sms = "示例法院通知，请核对文书。"
        pending = []

        def while_analyzing(*args):
            pending.append(self.recognize("sms", "codex", sms).status_code)
            self.config.write_text("{}")
            return '{"category":"其他重要通知","summary":"请核对文书"}'

        self.wb.side_effect = while_analyzing
        self.assertEqual(self.recognize("sms", "workbuddy", sms).status_code, 409)
        self.assertEqual(pending, [409])
        self.cx.assert_not_called()
        with self.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM case_manager_judicial_messages").fetchone()[0], 0)

    def test_same_machine_grants_errors_and_no_silent_fallback(self):
        self.assertEqual(self.recognize("todos", "other").status_code, 400)
        self.assertEqual(self.recognize("todos", "workbuddy").status_code, 403)
        self.enable("workbuddy")
        self.assertEqual(self.recognize("todos", "codex").status_code, 403)
        for extra in ({"origin": "https://other.invalid"}, {"x-forwarded-for": "127.0.0.1"}):
            self.assertEqual(self.recognize("contacts", "workbuddy", extra=extra).status_code, 403)
        self.wb.assert_not_called()
        self.enable("codex")
        self.enable("kimi")
        self.cx.side_effect = CodexError("Codex 连接已中断")
        self.km.side_effect = CodexError("Kimi 连接已中断")
        self.wb.return_value = "invalid"
        for kind in ("todos", "appeals", "preservations", "hearings", "sms", "contacts"):
            for agent in ("codex", "workbuddy", "kimi"):
                response = self.recognize(kind, agent)
                self.assertEqual(response.status_code, 502, response.text)
                self.assertIn(agent, response.json()["detail"].lower())
        for agent in ("codex", "workbuddy", "kimi"):
            response = self.client.post(f"/api/{agent}/activity/search", headers={"origin": self.origin},
                                        json={"query": "联系人", "status": "failed", "category": "recognition"})
            self.assertEqual([row["label"] for row in response.json()["items"]], ["案管识别 · 联系人"])
        self.wb.return_value = '{"text":"伪造的短信"}'
        self.assertEqual(self.recognize("sms", "workbuddy").status_code, 502)
        def revoke(*args):
            self.config.write_text("{}")
            return '{"todo_title":"不应回填"}'
        self.wb.side_effect = revoke
        self.assertEqual(self.recognize("todos", "workbuddy").status_code, 409)
        self.assertEqual(self.recognize("todos", "workbuddy").status_code, 403)


class WorkBuddyTransportTests(unittest.TestCase):
    def test_empty_success_with_sign_in_prompt_without_exposing_diagnostics(self):
        result = subprocess.CompletedProcess([], 0, b"", b"Authentication required. Please use /login. private-info")
        with tempfile.TemporaryDirectory() as home, patch(
                "backend.case_recognition_agents._workbuddy_command", return_value=["node", "fixture"]), patch(
                "subprocess.run", return_value=result) as run:
            with self.assertRaises(HTTPException) as caught:
                workbuddy_recognize(Path(home), "只返回 JSON", "本次材料")
            self.assertEqual(caught.exception.status_code, 403)
            self.assertIn("登录", caught.exception.detail)
            self.assertNotIn("private-info", caught.exception.detail)
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs["stderr"], subprocess.PIPE)

    def test_only_bundled_cli_with_stdin_and_no_tools_or_stella_keys(self):
        with tempfile.TemporaryDirectory() as home, \
                patch("backend.case_recognition_agents._workbuddy_command", side_effect=lambda _: ["node", "fixture"]), \
                patch.dict("os.environ", OPENAI_API_KEY="private", CODEBUDDY_API_KEY="private"), \
                patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, b'{"result":"{}"}')) as run:
            self.assertEqual(workbuddy_recognize(Path(home), "只返回 JSON", "本次材料"), "{}")
            run.return_value.stdout = b'[{"type":"user"},{"type":"result","subtype":"success","result":"{}"}]'
            self.assertEqual(workbuddy_recognize(Path(home), "只返回 JSON", "本次材料"), "{}")
            args, options = run.call_args
            command = args[0]
            self.assertEqual(command[command.index("--tools") + 1], "")
            self.assertIn("--strict-mcp-config", command)
            self.assertIn("--no-session-persistence", command)
            self.assertIn("--print", command)
            self.assertNotIn("本次材料", str(command))
            self.assertEqual(options["input"], "本次材料".encode())
            self.assertNotIn("private", options["env"].values())
            self.assertEqual(options["env"]["WORKBUDDY_CONFIG_DIR"], home)
            self.assertEqual(options["env"]["CODEBUDDY_DISABLE_TRACE_COLLECTOR"], "1")
            self.assertEqual(options["env"]["CODEBUDDY_DISABLE_FILE_LOGS"], "1")
            self.assertFalse(Path(options["cwd"]).exists())
            for value in (b'[{"type":"assistant","result":"{}"}]', b'{"is_error":true,"result":"{}"}'):
                run.return_value.stdout = value
                with self.assertRaises(HTTPException) as error:
                    workbuddy_recognize(Path(home), "只返回 JSON", "本次材料")
                self.assertEqual(error.exception.status_code, 502)

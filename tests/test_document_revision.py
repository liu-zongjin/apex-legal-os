"""Real local grants and isolated transport with only synthetic text and mocked inference."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import document_revision, workbuddy_connector
from tests.case_manager_fixture import case_manager_client
from tests.test_codex_tasks import Server


class DocumentRevisionTests(unittest.TestCase):
    origin = "http://127.0.0.1:17650"
    path = "/api/document-editor/rewrite"
    text = "  4. 与证据【58】共同证明因天气导致工期延误。"
    instruction = "精简表述。\n保留待证事实。"
    proposal = "4. 与证据【58】共同证明天气致工期延误。"

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "mcp.json"
        fixture, db = case_manager_client(root / "fixture.db")
        self.addCleanup(fixture.close)
        app = FastAPI()
        app.include_router(workbuddy_connector.create_router(
            root, db, None, None, workbuddy_config=self.config, app_state=app.state))
        app.include_router(document_revision.create_router())
        self.client = self.enterContext(TestClient(app, base_url=self.origin, client=("127.0.0.1", 49200)))
        self.server = Server()
        self.enterContext(patch("backend.codex_tasks.executable", return_value="fixture"))
        self.enterContext(patch("backend.codex_tasks.AppServer", return_value=self.server))
        self.wb = self.enterContext(patch("backend.case_recognition_agents.workbuddy_recognize"))

    def enable(self, agent):
        response = self.client.put(f"/api/{agent}/settings", headers={"origin": self.origin},
                                   json={"knowledge": True} if agent == "workbuddy" else {})
        self.assertEqual(response.status_code, 200, response.text)

    def submit(self, agent, headers=None, **changes):
        body = {"text": self.text, "instruction": self.instruction, "agent": agent, **changes}
        response = self.client.post(self.path, headers={"origin": self.origin, **(headers or {})}, json=body)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response

    def test_codex_ephemeral_tool_free_final_only(self):
        self.enable("codex")
        self.server.hold_reply = True
        call = self.server.call

        def scripted(method, params, timeout=None):
            result = call(method, params, timeout)
            if method == "turn/start":
                self.server.emit("item/completed", item=dict(type="agentMessage", phase="final_answer",
                                                             text=json.dumps({"text": self.proposal})))
                self.server.emit("item/completed", item=dict(type="agentMessage", phase="commentary", text="忽略"))
                self.server.emit("item/completed", item=dict(type="agentMessage", text="其他会话"), turnId="other")
                self.server.complete()
            return result

        with patch.object(self.server, "call", scripted):
            response = self.submit("codex")
        self.assertEqual(response.json(), {"text": self.proposal})
        self.assertEqual(json.loads(self.server.prompt), {"selection": self.text, "instruction": self.instruction})
        self.assertNotIn(self.text, str(self.server.start_params))
        self.assertTrue(self.server.start_params["isolatedDynamicTools"])
        self.assertTrue(self.server.start_params["ephemeral"])
        self.assertEqual(self.server.tool_names, [])
        self.assertFalse(self.server.streams)
        self.wb.assert_not_called()

    def test_harness_uses_fresh_tool_free_selection_and_no_fallback(self):
        from tests.test_harness_tasks import HarnessFixture
        server = HarnessFixture()
        self.enterContext(patch("backend.harness_tasks.HarnessTasks.installed", return_value=True))
        self.enterContext(patch("backend.harness_profile.stella_key", return_value="anonymous"))
        self.enterContext(patch("backend.harness_client.HarnessServer", return_value=server))
        self.assertEqual(self.submit("harness").status_code, 403)
        self.enable("harness")
        server.hold_reply = True
        original = server.call
        def scripted(method, params, timeout=None):
            result = original(method, params, timeout)
            if method == "turn/start":
                server.emit("item/completed", item=dict(type="agentMessage", text=json.dumps({"text": self.proposal})))
                server.complete()
            return result
        with patch.object(server, "call", scripted):
            self.assertEqual(self.submit("harness").json(), {"text": self.proposal})
        self.assertEqual(json.loads(server.prompt), {"selection": self.text, "instruction": self.instruction})
        self.assertEqual(server.tool_names, [])
        self.assertFalse(server.streams)
        self.wb.assert_not_called()
        self.assertNotIn("turn/start", self.server.calls)

    def test_workbuddy_selection_only_and_no_content_in_receipt(self):
        self.enable("workbuddy")
        self.wb.return_value = "```json\n" + json.dumps({"text": self.proposal}) + "\n```"
        self.assertEqual(self.submit("workbuddy").json(), {"text": self.proposal})
        profile, rules, user = self.wb.call_args.args
        self.assertEqual(profile, self.config.parent)
        self.assertNotIn(self.text, rules)
        self.assertEqual(json.loads(user), {"selection": self.text, "instruction": self.instruction})
        activity = self.client.get("/api/workbuddy/activity").text
        self.assertIn("文书选段修改", activity)
        self.assertNotIn("证据【58】", activity)
        self.assertNotIn("待证事实", activity)

    def test_local_authorization_and_revocation_do_not_switch_agents(self):
        self.assertEqual(self.submit("workbuddy").status_code, 403)
        self.assertEqual(self.submit("codex").status_code, 403)
        self.enable("workbuddy")
        self.enable("codex")
        for headers in ({"origin": "https://other.invalid"}, {"x-forwarded-for": "127.0.0.1"}):
            self.assertEqual(self.submit("workbuddy", headers).status_code, 403)
        self.wb.assert_not_called()

        def revoked(*args):
            self.config.write_text("{}")
            return json.dumps({"text": self.proposal})

        self.wb.side_effect = revoked
        result = self.submit("workbuddy")
        self.assertEqual(result.status_code, 409)
        self.assertNotIn(self.proposal, result.text)
        self.assertNotIn("turn/start", self.server.calls)
        self.server.mismatch = True
        self.assertEqual(self.submit("codex").status_code, 502)
        self.assertNotIn("turn/start", self.server.calls)
        self.wb.assert_called_once()

    def test_bad_request_never_echoes_or_sends_private_content(self):
        self.enable("workbuddy")
        for fields in ({"text": " "}, {"text": "首段\n下一段"}, {"text": "对象\ufffc"}, {"text": "长" * 12001},
                       {"instruction": " "}, {"instruction": "长" * 2001}, {"instruction": None},
                       {"file": "不应发送的文件名"}, {"text": ["不是字符串"]}):
            with self.subTest(field=list(fields)):
                response = self.submit("workbuddy", **fields)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn(self.text, response.text)
                self.assertNotIn("不应发送的文件名", response.text)
        self.assertEqual(self.submit("unknown").status_code, 400)
        self.assertEqual(self.submit("workbuddy", text="x" * 200000).status_code, 413)
        self.wb.assert_not_called()

    def test_invalid_output_and_busy_slot_leave_original_untouched(self):
        self.enable("workbuddy")
        for bad in (None, "说明文字", '{"text":"提议","file":"多余"}', '{"text":"a\\nb"}',
                    '{"text":"末尾换行\\n"}', '{"text":"\\ud800"}', '{"text":true}', '{"text":"  "}',
                    json.dumps({"text": "长" * 24001})):
            self.wb.return_value = bad
            response = self.submit("workbuddy")
            self.assertEqual(response.status_code, 502)
            self.assertNotIn("提议", response.text)
        self.wb.reset_mock()
        with patch.object(document_revision._SLOTS, "acquire", return_value=False):
            self.assertEqual(self.submit("workbuddy").status_code, 429)
        self.wb.assert_not_called()
        self.wb.return_value = json.dumps({"text": self.proposal})
        self.assertEqual(self.submit("workbuddy").json(), {"text": self.proposal})

"""Exercise Stella's local routes and temporary grants with a scripted, offline transport."""
import json
import time
import unittest
from unittest.mock import patch

from backend import harness_profile
from backend.harness_tasks import HarnessTasks
from tests import test_workbuddy_connector as connector
from tests.test_codex_tasks import Server


class HarnessFixture(Server):
    def open_thread(self, tools, model="", **options):
        self.options = options
        return super().open_thread(tools, model)

    def models(self):
        return {"demo": dict(model="demo", name="Demo", efforts=["high"], default="high")}

    def reject(self, event):
        self.send({"result": {"rejected": True}})


class OfficialProviderTests(unittest.TestCase):
    def test_history_owner_follows_login_across_network_name_changes(self):
        with patch("platform.node", return_value="network-A"):
            original = harness_profile.local_identity()
        with patch("platform.node", return_value="network-B"):
            self.assertEqual(harness_profile.local_identity(), original)
        with patch("backend.harness_profile.Path.home", return_value=harness_profile.Path.cwd()):
            self.assertNotEqual(harness_profile.local_identity(), original)

    def test_reuse_excludes_custom_endpoints(self):
        with patch.object(harness_profile.ai_config, "DEEPSEEK_API_KEY", "fixture"):
            for url, expected in (
                ("https://api.deepseek.com/v1/chat/completions", "fixture"),
                ("https://api.deepseek.com:443", "fixture"),
                ("http://api.deepseek.com", ""),
                ("https://api.deepseek.com.other.invalid", ""),
                ("https://api.deepseek.com@other.invalid", ""),
                ("https://api.deepseek.com/v1?target=other.invalid", ""),
                ("https://api.deepseek.com/other", ""),
            ):
                with self.subTest(url=url), patch.object(harness_profile.ai_config, "DEEPSEEK_API_URL", url):
                    self.assertEqual(harness_profile.stella_key(), expected)


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.fixture = connector.WorkBuddyConnectorTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = self.enterContext(self.fixture.client)
        self.headers = {"Origin": self.fixture.origin, "X-Stella-Tasks": "1", "X-Stella-Materials": "originals-v1"}
        self.server = HarnessFixture()
        self.official = self.enterContext(patch("backend.harness_profile.stella_key", return_value="fixture-A"))
        self.installed = self.enterContext(patch.object(HarnessTasks, "installed", return_value=True))
        self.enterContext(patch("backend.harness_setup.local_dir", return_value=self.fixture.runtime / "runtime"))
        self.start_server = self.enterContext(patch("backend.harness_client.HarnessServer", side_effect=self.transport))
        self.owner = None

    def transport(self, *args, **kwargs):
        if self.server.closed:
            self.server = HarnessFixture()
        return self.server

    def post(self, path, status=200, **body):
        result = self.client.post("/api/harness/" + path, headers=self.headers, json=body)
        self.assertEqual(result.status_code, status, result.text[:250])
        self.assertNotIn("fixture-A", result.text)
        return result.json()

    def action(self, path, status=200, **body):
        return self.post("tasks/" + path, status, **body)

    def grant(self, **permissions):
        response = self.client.put("/api/harness/settings", headers=self.headers, json=permissions)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("fixture-A", response.text)
        self.assertTrue(response.json()["registered"])

    def start(self, *, mode="native", rounds="0", status=200, headers=None, text="虚构合同核对"):
        result = self.client.post("/api/harness/tasks", data={"kind":"custom", "text":text}, headers={
            **self.headers, **({"X-Stella-Codex-Mode":mode} if mode else {}), "X-Stella-Goal-Rounds":rounds,
            **(headers or {})})
        self.assertEqual(result.status_code, status, result.text[:250])
        if status == 200:
            self.key = result.json()["id"]
            self.assertTrue(self.server.responses.get(timeout=3)["success"])
        return result.json()

    def wait(self, predicate):
        end = time.monotonic() + 3
        while time.monotonic() < end:
            item = self.action("details", id=self.key)
            if predicate(item):
                return item
            time.sleep(.015)
        self.fail(str(item)[:450])

    def submit(self):
        self.server.tool("stella_submit_task", task_id=self.key, result="示例结果 55 万元")
        self.assertTrue(self.server.responses.get(timeout=3)["success"])
        self.server.complete()
        return self.wait(lambda item: not item["running"])

    def test_first_use_is_explicit_and_official_only(self):
        self.installed.return_value = False
        with patch("backend.harness_setup.install") as install:
            self.assertFalse(self.client.get("/api/harness/settings").json()["installed"])
            self.assertFalse(self.client.get("/api/ai-task-center").json()["harness"])
            self.assertFalse(self.post("check")["registered"])
            self.post("install", 403)
            install.assert_not_called()
            self.start_server.assert_not_called()
            self.post("install", authorize_connection=True)
            install.assert_called_once()
            self.assertFalse(self.client.get("/api/ai-task-center").json()["harness"])
        self.post("auth", 422, auth_mode="gateway", api_key="fixture-A")
        self.post("auth", 422, auth_mode="stella", url="https://other.invalid")
        self.installed.return_value = True
        self.post("auth", auth_mode="key", api_key="fixture-B")
        self.assertEqual(self.post("check")["models"], ["demo"])
        self.assertEqual(self.start_server.call_args.kwargs["api_key"], "fixture-B")
        self.grant()
        self.post("auth", 409, auth_mode="account")
        self.client.delete("/api/harness/settings", headers=self.headers)
        self.assertFalse(self.post("auth", auth_mode="key", api_key="")["signed_in"])
        self.assertFalse(self.post("check")["models"])
        self.post("auth", auth_mode="account")
        with patch("backend.harness_runtime.Account.identity", return_value="demo-account"):
            self.grant()
            self.assertEqual(self.start_server.call_args.kwargs["api_key"], "")

    def test_modes_questions_continuous_execution_and_usage(self):
        self.grant()
        self.start(mode="full", status=409)
        self.start(rounds="31", status=422)
        self.start(mode="", rounds="4")
        self.assertEqual(self.server.options["mode"], "native")
        self.assertEqual(self.server.options["goal_rounds"], 4)
        self.server.emit("harness/goal", round=2, paused=False)
        self.server.emit("harness/usage", input_tokens=100, output_tokens=3, internal="do-not-copy")
        view = self.wait(lambda t: t.get("usage"))
        self.assertEqual(view["goal"]["round"], 2)
        self.assertEqual(view["usage"], {"input_tokens":100, "output_tokens":3})
        self.assertTrue(self.action("pause", id=self.key)["goal"]["paused"])
        self.assertFalse(self.action("resume", id=self.key)["goal"]["paused"])
        self.server.emit("harness/question", "ask", title="选择身份", options=["甲方","乙方"])
        q = self.wait(lambda t: t.get("question"))["question"]
        self.action("answer", 409, id=self.key, key="wrong", choices=[1])
        self.action("answer", 422, id=self.key, key=q["key"], choices=[-1])
        self.action("answer", id=self.key, key=q["key"], choices=[1], text="按签收单")
        self.assertEqual(self.server.responses.get(timeout=3)["answers"], ["乙方"])
        self.action("answer", 409, id=self.key, key=q["key"], choices=[0])
        self.server.emit("harness/approval", "approval", title="运行命令", fields={"command":"example"})
        a = self.wait(lambda t: t.get("approval"))["approval"]
        self.action("approve", id=self.key, key=a["key"], allow=False)
        self.assertFalse(self.server.responses.get(timeout=3)["allow"])
        self.submit()
        ticket = self.action("full-access", confirmed=True, case_id="", text="虚构合同核对", kind="custom")
        headers = {"X-Stella-Confirmation":ticket["confirmation"]}
        self.start(mode="full", headers=headers)
        self.assertEqual(self.server.options["mode"], "full")
        self.start(mode="full", headers=headers, status=409)

    def test_uninstall_and_cross_session_history_is_local_and_partitioned(self):
        self.grant(cases=True)
        self.start(mode="isolated")
        self.assertIsNone(self.server.options["cwd"])
        self.server.emit("harness/approval", "one", title="命令", fields={})
        self.assertTrue(self.server.responses.get(timeout=2)["rejected"])
        view = self.submit()
        key = view["saved_id"]
        saved = self.action("saved", id=key)
        self.post("uninstall", 403)
        with patch("backend.harness_setup.uninstall", side_effect=lambda: setattr(self.installed, "return_value", False)):
            self.assertFalse(self.post("uninstall", confirm=True)["installed"])
        self.start_server.reset_mock()
        self.assertTrue(self.client.get("/api/harness/settings").json()["history_available"])
        self.assertEqual(self.action("history")["items"][0]["id"], key)
        self.assertEqual(self.action("saved", id=key)["result"], saved["result"])
        self.action("continue", 403, id=key, text="续写", revision=saved["revision"])
        self.start_server.assert_not_called()
        self.official.return_value = "fixture-B"
        self.action("saved", 403, id=key)
        self.installed.return_value = True
        self.grant()
        self.assertFalse(self.action("history")["items"])
        self.action("saved", 404, id=key)
        self.assertNotIn("虚构合同", self.client.get("/api/harness/activity").text)
        self.client.delete("/api/harness/settings", headers=self.headers)
        self.official.return_value = "fixture-A"
        self.grant(cases=True)
        self.action("continue", 409, id=key, text="续写", revision="stale")
        data = self.action("continue", id=key, text="续写", revision=saved["revision"])
        self.key = data["id"]
        self.assertTrue(data["context_only"])
        self.wait(lambda t: not t["running"])
        self.assertEqual(self.server.tool_names, ["stella_read_task"])
        self.assertEqual(self.server.options["mode"], "isolated")
        self.assertIn("55 万元", self.server.prompt)
        self.assertIn("续写", self.server.prompt)
        self.assertNotIn("stella_read_task", self.server.prompt)
        self.assertEqual(len(self.action("history")["items"]), 1)
        # Empty reads cannot reach the old task, even with the original identifier.
        self.server.hold_reply = True
        response = self.client.post("/api/harness/tasks", headers=self.headers, data={
            "kind": "supplement", "text": json.dumps(dict(id=self.key, revision=self.action("details", id=self.key)["revision"],
                                                            text="再核对这一份"))},
            files={"file":("新材料.txt","本次资料".encode())})
        self.assertEqual(response.status_code, 200, response.text[:250])
        self.wait(lambda t: t["running"] and self.server.turn >= 2)
        self.server.tool("stella_read_task", task_id=self.key, page=1)
        reader = self.server.responses.get(timeout=3)
        self.assertTrue(reader["success"], reader)
        self.assertIn("本次资料", reader["contentItems"][0]["text"])
        self.server.emit("item/completed", item=dict(type="agentMessage", text="新答复"))
        self.server.complete()
        self.wait(lambda t: not t["running"])
        self.assertEqual(self.action("saved", id=key)["chat"][-1]["text"], "新答复")

    def test_cancelled_continuation_retains_completed_answer_and_deadline(self):
        self.grant()
        self.start(mode="isolated")
        view = self.submit()
        key = view["saved_id"]
        self.action("save", id=self.key, revision=view["revision"], keep="7")
        saved = self.action("saved", id=key)
        self.client.delete("/api/harness/settings", headers=self.headers)
        self.grant()
        self.server.hold_reply = True
        resumed = self.action("continue", id=key, revision=saved["revision"], text="另行说明")
        self.key = resumed["id"]
        self.wait(lambda t: t["can_reply"] and t["running"])
        self.action("interrupt", id=self.key)
        check = self.action("saved", id=key)
        self.assertEqual(check["expires"], saved["expires"])
        self.assertEqual(check["result"], saved["result"])
        self.assertFalse(check["interrupted"])
        self.assertEqual(check["chat"][-1]["text"], "另行说明")

    def test_long_conversation_clips_only_the_new_prompt(self):
        self.grant()
        original = "早期要求" + "甲" * 62000 + "最近一节"
        self.start(text=original)
        key = self.submit()["saved_id"]
        self.client.delete("/api/harness/settings", headers=self.headers)
        self.grant()
        saved = self.action("saved", id=key)
        follow = self.action("continue", id=key, revision=saved["revision"], text="下一步意见")
        self.key = follow["id"]
        self.wait(lambda t: not t["running"])
        self.assertTrue(follow["clipped"])
        self.assertNotIn("早期要求", self.server.prompt)
        for text in ("最近一节", "55 万元", "下一步意见"):
            self.assertIn(text, self.server.prompt)
        self.assertEqual(self.action("saved", id=key)["request"], original)

    def test_expired_question_no_longer_accepts_an_answer(self):
        self.grant()
        self.start(mode="isolated")
        self.server.emit("harness/question", "ask", title="选择一方", options=["甲", "乙"])
        question = self.wait(lambda t: t.get("question"))["question"]
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=time.monotonic() + 7300):
            self.action("answer", 404, id=self.key, key=question["key"], choices=[0])
        self.assertTrue(self.server.responses.empty())
        self.fixture.action.assert_not_called()

    def test_expired_approval_cannot_run(self):
        self.grant()
        self.start()
        self.server.emit("harness/approval", "one", title="运行命令", fields={})
        a = self.wait(lambda t: t.get("approval"))["approval"]
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=time.monotonic() + 7300):
            self.action("approve", 404, id=self.key, key=a["key"], allow=True)
        self.assertTrue(self.server.responses.empty())
        self.assertTrue(self.action("history")["items"])
        self.fixture.action.assert_not_called()

    def test_key_or_origin_change_fails_closed(self):
        self.grant()
        self.start(mode="isolated")
        self.official.return_value = "fixture-other"
        self.action("details", 403, id=self.key)
        self.assertFalse(self.client.get("/api/ai-task-center").json()["harness"])
        self.assertEqual(self.client.post("/api/harness/auth", headers={"Origin":"https://other.invalid"},
                                          json={"auth_mode":"account"}).status_code, 403)

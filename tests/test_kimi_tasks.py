"""Synthetic accounts only. Exercise the three agents through Stella's local HTTP routes."""
import base64
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from backend import kimi_profile
from backend.codex_client import CodexError
from backend.kimi_client import error_message
from tests import test_workbuddy_connector as connector
from tests.test_codex_tasks import Server


class KimiFixture(Server):
    options = {"model": {"options": []}}

    def get(self, thread):
        return self

    def pause(self):
        pass


SUBSCRIPTION_ERROR = dict(code=-32000, message=(
    "Authentication required: Your current subscription does not have access to Kimi Code right now. "
    "Upgrade your plan to keep coding with Kimi Code: https://example.invalid/private"))


class ErrorTests(unittest.TestCase):
    def test_auth_wrapper_is_not_a_login_diagnosis(self):
        for message, expected in [
            ("", "未获授权"),
            ("HTTP 403 Forbidden", "模型权限"),
            ("no default model configured", "模型配置"),
            ("model demo does not resolve to a configured provider", "模型配置"),
            ("HTTP 401 Unauthorized", "重新登录"),
            ("OAuth provider requires login before it can be used.", "重新登录"),
            ("provider demo has no credential configured", "重新登录"),
            ("quotas exceeded", "额度"),
            ("Too many requests (429)", "频繁"),
            ("invalid request id=140123429", "未获授权"),
        ]:
            with self.subTest(message=message):
                reason = error_message(dict(code=-32000, message="Authentication required: " + message,
                                            data={"trace": "login 401 private"}))
                self.assertIn(expected, reason)
                self.assertNotIn("private", reason)
        self.assertIn("订阅", error_message(SUBSCRIPTION_ERROR))
        self.assertIn("频繁", error_message(dict(code=-32603, data={"code": "provider.rate_limit"})))
        self.assertNotIn("登录", error_message(dict(code=-32603, message="context limit 1401")))
        self.assertIn("未接受", error_message(dict(code="refusal")))
        self.assertIn("处理上限", error_message(dict(code="max_tokens")))


class KimiTests(unittest.TestCase):
    def setUp(self):
        self.fixture = connector.WorkBuddyConnectorTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.client = stack.enter_context(self.fixture.client)
        self.headers = {"Origin": self.fixture.origin, "X-Stella-Tasks": "1"}
        self.server = KimiFixture()
        self.codex = Server()
        stack.enter_context(patch("backend.codex_tasks.AppServer", return_value=self.codex))
        stack.enter_context(patch("backend.codex_tasks.executable", return_value="fixture"))
        stack.enter_context(patch("backend.kimi_tasks.KimiServer", return_value=self.server))
        stack.enter_context(patch("backend.kimi_profile.command", return_value=["fixture"]))
        self.account = stack.enter_context(patch("backend.kimi_profile.account_id", return_value="dummy-user"))

    def grant(self, agent="kimi", **permissions):
        result = self.client.put(f"/api/{agent}/settings", headers=self.headers, json=permissions)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertNotIn("dummy-user", result.text)
        return result.json()

    def flags(self):
        return self.client.get("/api/ai-task-center").json()

    def post(self, operation, status=200, agent="kimi", **body):
        result = self.client.post(f"/api/{agent}/tasks/{operation}", headers=self.headers, json=body)
        self.assertEqual(result.status_code, status, result.text[:200])
        return result.json()

    def start(self, kind="custom"):
        result = self.client.post("/api/kimi/tasks", headers=self.headers, data=dict(kind=kind, text="虚构委托"))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["agent"], "kimi")
        self.key = result.json()["id"]
        self.assertTrue(self.server.responses.get(timeout=3)["success"])

    def wait(self, condition):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            item = self.post("details", id=self.key)
            if condition(item):
                return item
            time.sleep(.015)
        self.fail("Kimi 任务未进入预期状态")

    def test_install_requires_explicit_local_consent_and_grants_nothing(self):
        self.account.return_value = ""
        install_url = "/api/kimi/install"
        with patch("backend.kimi_setup.install") as install, patch.object(kimi_profile, "command", return_value=[]) as cli:
            self.assertFalse(self.flags()["kimi"])
            self.assertFalse(self.client.get("/api/kimi/settings").json()["installed"])
            self.assertFalse(self.client.post("/api/kimi/check", headers=self.headers).json()["installed"])
            self.assertEqual(self.client.post("/api/kimi/login", headers=self.headers).status_code, 503)
            for body in ({}, {"authorize_connection": False}, {"authorize_connection": "true"}, {"authorize_connection": 1}):
                self.assertEqual(self.client.post(install_url, headers=self.headers, json=body).status_code, 403)
            consent = {"authorize_connection": True}
            for origin in ("https://other.invalid", ""):
                self.assertEqual(self.client.post(install_url, headers={"Origin": origin}, json=consent).status_code, 403)
            install.assert_not_called()
            install.side_effect = lambda: setattr(cli, "return_value", ["fixture"])
            result = self.client.post(install_url, headers=self.headers, json=consent).json()
            install.assert_called_once_with()
            self.assertTrue(result["installed"])
            self.assertFalse(result["registered"])
            self.assertFalse(self.flags()["kimi"])

    def test_pleading_presets_are_local_to_the_granted_agent_and_kimi_only_accepts_layout(self):
        from tests.test_pleadings import sample
        self.grant("codex")
        self.grant()
        options = dict(targets={"appeal":None},samples=[dict(sample=0)],reference="both")
        template = [("sample",("示例.docx",sample()))]
        url = "/api/kimi/tasks/pleading-presets"
        blocked = self.client.post(url,headers=self.headers,data={"options":json.dumps(options)},files=template)
        self.assertEqual(blocked.status_code,422,blocked.text)
        saved = self.client.post(url,headers=self.headers,data={"options":json.dumps(dict(options,reference="layout"))},
                                 files=template)
        self.assertEqual(saved.status_code,200,saved.text)
        saved_ref = saved.json()["presets"]["appeal"]
        self.assertEqual(saved_ref["reference"],"layout")
        self.assertFalse(self.post("pleading-skills",agent="codex")["presets"])
        cross = dict(options,samples=[dict(preset=saved_ref["stamp"],index=0)])
        conflict = self.client.post("/api/codex/tasks/pleading-presets",headers=self.headers,
                                    data={"options":json.dumps(cross)})
        self.assertEqual(conflict.status_code,409,conflict.text)
        self.account.return_value = "other-user"
        self.assertEqual(self.client.post(url,headers=self.headers,data={"options":json.dumps(options)}).status_code,403)

    def test_shared_word_presets_across_agents_keep_isolated_tasks_layout_only(self):
        from tests.test_pleadings import sample
        self.grant("codex")
        self.grant()
        def save(agent, options, filename="", status=200):
            files = [("sample",(filename,sample(filename)))] if filename else []
            response = self.client.post(f"/api/{agent}/tasks/pleading-presets",headers=self.headers,
                                        data={"options":json.dumps(options)},files=files)
            self.assertEqual(response.status_code,status,response.text[:240])
            return response.json()
        create = dict(targets={"brief":None},samples=[dict(sample=0)],reference="layout")
        personal = {name:save(name,create,name+".docx")["presets"] for name in ("codex","kimi")}
        blank = save("codex",dict(set_shared=True,shared=False,seed=False))
        self.assertTrue(blank["shared"] and blank["shared_exists"])
        self.assertEqual(blank["personal_count"],1)
        self.assertEqual(blank["presets"],{})
        save("kimi",create,"旧页面.docx",409)
        common = save("kimi",dict(create,shared=True,reference="writing"),"共用.docx")
        self.assertEqual(common["presets"],self.post("pleading-skills",agent="codex")["presets"])
        self.assertEqual(common["presets"]["brief"]["reference"],"writing")
        stamp = common["presets"]["brief"]["stamp"]
        refs = [dict(preset=stamp,index=0)]
        item = dict(kind="brief",samples=refs,reference="writing")
        headers = {**self.headers,"X-Stella-Materials":"originals-v1"}
        def start(rule):
            opts = dict(pleadings=dict(shared=True,mode="plan",items=[rule]))
            return self.client.post("/api/kimi/tasks",headers=headers,
                                    data=dict(kind="custom",text="起草模拟",options=json.dumps(opts)))
        blocked = start(item)
        self.assertEqual(blocked.status_code,422,blocked.text)
        self.assertIn("隔离模式",blocked.text)
        draft = start(dict(item,reference="layout"))
        self.assertEqual(draft.status_code,200,draft.text[:240])
        reply = self.server.responses.get(timeout=3)
        self.assertTrue(reply["success"],reply)
        rule, = json.loads(reply["contentItems"][0]["text"])["pleadings"]["items"]
        self.assertIn("layout",rule)
        self.assertNotIn("sample_copy",str(rule))
        self.post("cancel",id=draft.json()["id"])
        update = dict(create,targets={"brief":stamp},shared=True,auto_apply=True)
        changed = save("codex",update,"更新.docx")["presets"]
        save("kimi",update,"旧页面.docx",409)
        self.assertEqual(self.post("pleading-skills")["presets"],changed)
        save("harness",dict(set_shared=False,shared=True,seed=False),status=403)
        own = save("kimi",dict(set_shared=False,shared=True,seed=False))
        self.assertTrue(own["shared_exists"])
        self.assertFalse(own["shared"])
        self.assertEqual(own["presets"],personal["kimi"])
        self.assertEqual(self.post("pleading-skills",agent="codex")["presets"],personal["codex"])
        self.assertEqual(save("kimi",dict(set_shared=True,shared=False,seed=True))["presets"],changed)

    def test_independent_grants_and_history(self):
        self.fixture.enable(cases=True)
        self.grant("codex", knowledge=True)
        self.assertEqual(self.flags(), dict(workbuddy=True, codex=True, kimi=False, harness=False))
        self.assertEqual(self.client.post("/api/kimi/check", headers={"Origin": "https://other.invalid"}).status_code, 403)
        self.assertEqual(self.client.put("/api/kimi/settings", json={}).status_code, 403)
        self.assertEqual(self.client.get("/api/kimi/tasks").status_code, 403)
        self.assertFalse(self.grant(create_todo=True)["permissions"]["knowledge"])
        self.assertEqual(self.flags(), dict(workbuddy=True, codex=True, kimi=True, harness=False))
        for mode in ("full", "native"):
            response = self.client.post("/api/kimi/tasks", data=dict(kind="custom", text="模拟"),
                                        headers={**self.headers, "X-Stella-Codex-Mode": mode})
            self.assertEqual(response.status_code, 422)
        self.post("desktop", 403, op="enable")
        self.post("full-access", 403, confirmed=True)
        self.start()
        self.assertEqual(set(self.server.tool_names), {"stella_read_task", "stella_submit_task"})
        self.post("details", 404, agent="codex", id=self.key)
        self.assertEqual(self.fixture.call("stella_read_task", {"task_id": self.key}).status_code, 404)
        self.server.tool("stella_get_case", case_id=1)
        self.assertFalse(self.server.responses.get(timeout=3)["success"])
        self.server.tool("stella_submit_task", task_id=self.key, result="独立交回")
        self.assertTrue(self.server.responses.get(timeout=3)["success"])
        self.server.emit("item/agentMessage/delta", itemId="more", delta="虚构复查答复")
        self.server.complete()
        view = self.wait(lambda t: not t["running"])
        self.assertEqual(view["chat"][-1]["who"], "kimi")
        self.post("save", keep="7", revision=view["revision"], id=self.key)
        self.assertTrue(self.post("history", query="虚构复查答复")["items"])
        self.assertFalse(self.post("history", agent="codex")["items"])
        self.assertNotIn("虚构委托", self.client.get("/api/kimi/activity").text)
        self.assertEqual(self.client.delete("/api/kimi/settings", headers=self.headers).status_code, 200)
        self.assertEqual(self.flags(), dict(workbuddy=True, codex=True, kimi=False, harness=False))
        self.assertTrue(self.server.closed)
        self.assertFalse(self.codex.closed)
        self.assertTrue(self.client.get("/api/codex/settings").json()["permissions"]["knowledge"])
        self.assertEqual(self.fixture.call("stella_get_case", {"case_id": 1}).status_code, 200)

    def test_continue_saved_only_as_original_agent_and_account(self):
        self.grant("codex")
        self.grant()
        self.start()
        self.server.tool("stella_submit_task", task_id=self.key, result="虚构研究结论")
        self.assertTrue(self.server.responses.get(timeout=3)["success"])
        self.server.complete()
        key = self.wait(lambda t:not t["running"])["saved_id"]
        saved = self.post("saved", id=key)
        question = dict(id=key, revision=saved["revision"], text="给出理由")
        self.client.delete("/api/kimi/settings", headers=self.headers)
        self.post("continue", 403, **question)
        self.post("continue", 404, agent="codex", **question)
        self.account.return_value = "another-user"
        self.server.closed = False
        self.grant()
        self.post("continue", 404, **question)
        self.client.delete("/api/kimi/settings", headers=self.headers)
        self.account.return_value = "dummy-user"
        self.server.closed = False
        self.grant()
        self.key = self.post("continue", **question)["id"]
        item = self.wait(lambda t:not t["running"])
        self.assertEqual(item["saved_id"], key)
        self.assertEqual(item["mode"], "isolated")
        self.assertIn("虚构研究结论", self.server.prompt)
        self.assertEqual(self.post("saved", id=key)["chat"][-1]["who"], "kimi")
        self.assertFalse(self.codex.turn)

    def test_revoke_pending_approval(self):
        self.grant("codex", create_todo=True)
        self.grant(create_todo=True)
        self.start("add_todo")
        self.server.tool("stella_create_todo", request_id=self.key, title="虚构待办")
        approval = self.wait(lambda t: t["approval"])["approval"]
        self.post("approve", 404, agent="codex", id=self.key, key=approval["key"], allow=True)
        self.assertEqual(self.client.delete("/api/kimi/settings", headers=self.headers).status_code, 200)
        self.post("approve", 403, id=self.key, key=approval["key"], allow=True)
        self.assertFalse(self.fixture.action.called)
        self.assertTrue(self.flags()["codex"])

    def test_stale_identity_blocks_access_and_new_grants(self):
        self.grant(create_article=True)
        self.start("save_article")
        desc = next(t["description"] for t in self.server.tools[self.server.thread] if t["name"] == "stella_create_article")
        self.assertIn("Kimi", desc)
        self.assertNotIn("Codex", desc)
        self.account.return_value = "different-user"
        self.assertFalse(self.flags()["kimi"])
        info = self.client.get("/api/kimi/settings").json()
        self.assertTrue(info["changed_account"])
        self.assertFalse(info["registered"])
        self.post("details", 403, id=self.key)
        self.assertEqual(self.client.put("/api/kimi/settings", headers=self.headers, json={}).status_code, 409)
        self.assertEqual(self.client.delete("/api/kimi/settings", headers=self.headers).status_code, 200)

    def test_account_swap_during_connection(self):
        original = self.server.open_thread
        def change(*args):
            self.account.return_value = "other"
            return original(*args)
        self.server.open_thread = change
        self.assertEqual(self.client.put("/api/kimi/settings", headers=self.headers, json={}).status_code, 409)
        self.assertFalse(self.flags()["kimi"])

    def test_subscription_failure_is_safe_in_live_and_retained_tasks(self):
        self.headers["X-Stella-Retention"] = "7"
        self.grant()
        self.start()
        self.server.emit("item/agentMessage/delta", itemId="first", delta="合成的部分回答")
        self.server.emit("turn/completed", turn=dict(id=str(self.server.turn), status="failed", error=SUBSCRIPTION_ERROR))
        live = self.wait(lambda t: not t["running"])
        self.assertTrue(live["interrupted"])
        self.assertIn("订阅", live["result"])
        self.assertNotIn("重新登录", live["result"])
        self.assertTrue(self.flags()["kimi"])
        saved = self.post("saved", id=live["snapshot_id"])
        self.assertEqual(saved["result"], live["result"])
        self.assertNotIn("example.invalid", str([live, saved]))
        download = dict(id=saved["id"], revision=saved["revision"], format="md")
        self.post("saved-export", 409, **download)
        self.post("saved-export", 422, **download, chat_index=99)
        index = next(i for i, line in enumerate(saved["chat"]) if line["who"] == "kimi")
        self.post("saved-export", 409, **dict(download, revision="stale", chat_index=index))
        response = self.client.post("/api/kimi/tasks/saved-export", headers=self.headers,
                                    json=dict(download, chat_index=index))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode("utf-8-sig"), "合成的部分回答")
        self.assertTrue(self.post("saved", id=saved["id"])["interrupted"])

    def test_model_test_is_opt_in_and_isolated(self):
        url = "/api/kimi/test-model"
        consent = {"test_model": True}
        def test_model(data, headers=None):
            return self.client.post(url, headers=headers or self.headers, json=data)
        self.assertEqual(test_model(consent).status_code, 403)
        self.grant()
        self.assertEqual(test_model(consent, {"Origin": "https://other.invalid"}).status_code, 403)
        for data in ({}, {"test_model": 1}, {"test_model": "true"}, {"test_model": False}):
            self.assertEqual(test_model(data).status_code, 403)
        for query in ("", "?models_only=1"):
            self.assertEqual(self.client.post("/api/kimi/check" + query, headers=self.headers).status_code, 200)
        self.assertNotIn("turn/start", self.server.calls)
        answer = dict(type="agentMessage", text="private response")
        def reply(method, params, timeout=None):
            result = Server.call(self.server, method, params, timeout)
            if method == "turn/start":
                self.server.emit("item/completed", item=answer)
                self.server.complete()
            return result
        self.server.hold_reply = True
        self.server.call = reply
        response = test_model(dict(consent, text="never send"))
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(self.server.tool_names, [])
        self.assertNotIn("never send", str(self.server.params))
        self.assertEqual(self.server.calls.count("turn/start"), 1)
        self.assertFalse(self.server.streams)
        self.assertFalse(self.post("history")["items"])
        self.account.return_value = "different-user"
        self.assertEqual(test_model(consent).status_code, 403)
        self.assertFalse(self.flags()["kimi"])

    def test_model_test_checks_grant_again_after_opening_the_session(self):
        self.grant()
        original = self.server.subscribe
        def swap(thread):
            self.account.return_value = "different-user"
            return original(thread)
        self.server.subscribe = swap
        response = self.client.post("/api/kimi/test-model", headers=self.headers, json={"test_model": True})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("turn/start", self.server.calls)
        self.assertFalse(self.server.streams)


class ProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "credentials").mkdir()

    def test_account_binding_handles_refresh_and_revocation(self):
        def identity(user, signature, revoked=""):
            data = base64.urlsafe_b64encode(json.dumps({"user_id": user}).encode()).decode().rstrip("=")
            path = self.root / "credentials/kimi-code.json"
            path.write_text(json.dumps(dict(access_token=f"dummy.{data}.{signature}", revoked_reason_code=revoked)))
            return kimi_profile.account_id(self.root)
        first = identity("first", "a")
        self.assertTrue(first)
        self.assertEqual(first, identity("first", "b"))
        self.assertNotEqual(first, identity("second", "b"))
        self.assertFalse(identity("second", "b", "revoked"))

    def test_device_challenge_only_on_official_domain(self):
        for host in ("www.kimi.com", "www.kimi.com.other.invalid"):
            url = "https://" + host + "/device"
            proc = Mock(stderr=BytesIO((f"Opening browser for Kimi device login: {url}\n"
                                       "If the browser did not open, paste the URL above and enter code: ABCD-1234\n").encode()))
            with patch.object(kimi_profile, "launch", return_value=proc):
                device = kimi_profile.DeviceLogin(self.root)
                if host.endswith(".invalid"):
                    with self.assertRaises(CodexError):
                        device.start()
                else:
                    self.assertEqual(device.start(), dict(url=url, code="ABCD-1234"))

    def test_relogin_publishes_only_after_success(self):
        profile = self.root / "profile"
        profile.mkdir()
        config = profile / "config.toml"
        config.write_text("old")
        device = kimi_profile.DeviceLogin(profile)
        for exit_code in (1, 0):
            finished = threading.Event()
            proc = Mock(stderr=BytesIO(b"Opening browser for Kimi device login: https://www.kimi.com/device\n"
                                       b"If the browser did not open, paste the URL above and enter code: ABCD-1234\n"))
            proc.wait.side_effect = lambda: exit_code if finished.wait(2) else 1
            with patch.object(kimi_profile, "launch", return_value=proc) as launch:
                challenge = device.start()
                incoming = launch.call_args[0][0]
                self.assertFalse((incoming / "config.toml").exists())
                self.assertTrue(device.pending())
                self.assertEqual(challenge, device.start())
                launch.assert_called_once()
                (incoming / "config.toml").write_text("new")
                (incoming / "credentials").mkdir()
                payload = base64.urlsafe_b64encode(b'{"user_id":"test"}').decode().rstrip("=")
                (incoming / "credentials/kimi-code.json").write_text(json.dumps(dict(access_token=f"a.{payload}.b")))
                self.assertEqual(config.read_text(), "old")
                finished.set()
                deadline = time.monotonic() + 3
                while (device.pending() or incoming.parent.exists()) and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertFalse(device.pending())
                self.assertFalse(incoming.parent.exists())
                self.assertEqual(config.read_text(), "old" if exit_code else "new")

    def test_profile_strips_hook_and_never_enables_default_tools(self):
        config = self.root / "config.toml"
        config.write_text('''default_model = "demo"
default_permission_mode = "yolo"
[providers."managed:kimi-code"]
type = "kimi"
base_url = "https://api.kimi.com/coding/v1"
api_key = "not-to-copy"
[providers."managed:kimi-code".oauth]
storage = "file"
key = "oauth/kimi-code"
[models.demo]
provider = "managed:kimi-code"
model = "demo"
protocol = "openai_responses"
[hooks]
command = "not-to-copy"
''')
        home = self.root / "session"
        home.mkdir()
        device = "20260000-0000-4000-8000-000000000000"
        (self.root / "device_id").write_text(device)
        kimi_profile.prepare_profile(self.root, home, [])
        self.assertEqual((home / "device_id").read_text(), device)
        self.assertFalse((home / "device_id").is_symlink())
        generated = (home / "config.toml").read_text()
        self.assertNotIn("not-to-copy", generated)
        self.assertNotIn("yolo", generated)
        self.assertIn('protocol = "openai_responses"', generated)
        self.assertIn('enabled = ["mcp__stella__no_tools"]', generated)
        (self.root / "device_id").write_text("invalid-device-file")
        other = self.root / "other"
        other.mkdir()
        kimi_profile.prepare_profile(self.root, other, [])
        self.assertFalse((other / "device_id").exists())
        config.write_text(config.read_text().replace("api.kimi.com", "other.invalid"))
        with self.assertRaises(CodexError):
            kimi_profile.prepare_profile(self.root, home, [])

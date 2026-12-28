"""Optional DSH acceptance. Hand this test a verified local wheel, never a key.

STELLA_TEST_DSH_WHEEL controls opt-in. The upstream is a scripted loopback
Messages service. No installation, personal profiles or accounts are shared.
"""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import shlex
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from backend import harness_client, harness_setup as setup, harness_transport
from tests import test_pleading_plan as pleading


class Messages(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/models" or self.headers.get("x-api-key") != "fixture-A":
            return self.send_error(403)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"deepseek-flash"}]}')

    def do_POST(self):
        if self.path != "/anthropic/v1/messages" or self.headers.get("x-api-key") != "fixture-A":
            return self.send_error(403)
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.put(request)
        key = "tool_%d" % self.server.calls
        self.server.calls += 1
        name, params = self.server.answers.get(timeout=20)
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        if name:
            block = dict(type="tool_use", id=key, name=name, input={})
            delta = dict(type="input_json_delta", partial_json=json.dumps(params, ensure_ascii=False))
        else:
            block = dict(type="text", text="")
            delta = dict(type="text_delta", text=params)
        message = dict(id="msg_" + key, model="deepseek-flash", type="message", role="assistant",
                       content=[], usage=dict(input_tokens=5, output_tokens=0))
        for kind, data in [
            ("message_start", dict(message=message)),
            ("content_block_start", dict(index=0, content_block=block)),
            ("content_block_delta", dict(index=0, delta=delta)),
            ("content_block_stop", dict(index=0)),
            ("message_delta", dict(delta=dict(stop_reason="tool_use" if name else "end_turn"),
                                   usage=dict(output_tokens=4))),
            ("message_stop", {}),
        ]:
            try:
                body = json.dumps(dict(type=kind, **data), ensure_ascii=False)
                self.wfile.write(f"event: {kind}\ndata: {body}\n\n".encode())
            except OSError:
                return


@unittest.skipUnless(os.getenv("STELLA_TEST_DSH_WHEEL") and setup._artifact(), "local DSH wheel required")
class OfficialHarnessTests(unittest.TestCase):
    start_draft = pleading.HarnessPlanTests.start_draft
    grant = pleading.HarnessPlanTests.grant
    post = pleading.HarnessPlanTests.post
    action = pleading.HarnessPlanTests.action
    download = pleading.HarnessPlanTests.download
    def pickup(self):
        # The real DSH agent initiates its first MCP read after start_draft.
        pass

    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.enterClassContext(patch.object(setup, "local_dir", return_value=root))
        wheel = Path(os.environ["STELLA_TEST_DSH_WHEEL"])
        with wheel.open("rb") as src:
            if hashlib.file_digest(src, "sha256").hexdigest() != setup._artifact()[-1]:
                raise ValueError("wheel digest mismatch")
        with patch.object(setup, "_download", side_effect=lambda item, dest: setup.shutil.copyfile(wheel, dest)):
            setup.install()
        cls.addClassCleanup(setup.uninstall)

    def setUp(self):
        self.fixture = pleading.harness.connector.WorkBuddyConnectorTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = self.enterContext(self.fixture.client)
        self.headers = {"Origin": self.fixture.origin, "X-Stella-Tasks": "1", "X-Stella-Materials": "originals-v1"}
        self.enterContext(patch("backend.harness_profile.stella_key", return_value="fixture-A"))
        self.mock = ThreadingHTTPServer(("127.0.0.1", 0), Messages)
        self.mock.requests, self.mock.answers = queue.Queue(), queue.Queue()
        self.mock.calls = 0
        self.enterContext(patch.object(harness_transport, "API", f"http://127.0.0.1:{self.mock.server_port}"))
        threading.Thread(target=self.mock.serve_forever, args=(0.1,), daemon=True).start()
        self.addCleanup(self.mock.server_close)
        self.addCleanup(self.mock.shutdown)

    def request(self):
        data = self.mock.requests.get(timeout=12)
        self.assertNotIn("fixture-A", str(data))
        return data

    def invoke(self, name, params, *, response=True):
        self.mock.answers.put((name, params))
        if response:
            data = self.request()
            last = data["messages"][-1]["content"]
            result = next(item for item in last if item["type"] == "tool_result")
            self.assertFalse(result["is_error"], str(result)[:800])
            return result["content"][0]["text"]

    def wait_for(self, predicate):
        end = time.monotonic() + 15
        while time.monotonic() < end:
            view = self.action("details", id=self.key)
            if predicate(view):
                return view
            time.sleep(.04)
        self.fail(str(view)[:800])

    def exercise(self, native):
        self.start_draft(native=native, plan=True)
        for reviewing in [True, False]:
            request = self.request()
            names = {tool["name"] for tool in request["tools"]}
            self.assertIn("mcp__stella__stella_read_task", names)
            if native:
                self.assertIn("bash" if sys.platform == "darwin" else "pwsh", names)
            else:
                self.assertFalse(names & {"read", "web_search", "bash", "write", "pwsh", "subagent"})
            assignment = json.loads(self.invoke("mcp__stella__stella_read_task", dict(task_id=self.key)))
            if reviewing:
                self.assertEqual(assignment["pleadings"]["mode"], "plan")
                payload = dict(points=pleading.POINTS)
            else:
                self.assertEqual(assignment["user_request"], pleading.FINAL)
                self.assertNotIn("60万元", str(assignment))
                doc = dict(kind="response", sources=["A4 第1页 付款金额"])
                if native:
                    script = ("from docx import Document; d=Document(); d.add_paragraph('付款回单记载55万元，"
                              "签收单载明收货。'); d.save('answer.docx'); "
                              "print(Document('answer.docx').paragraphs[0].text)")
                    cmd = "python -I -c " + shlex.quote(script)
                    result = self.invoke("bash", dict(command=cmd, description="创建并读回匿名二审答辩状"))
                    if "sandbox_permissions" in result:
                        self.invoke("bash", dict(command=cmd, description="创建并读回匿名二审答辩状",
                                    sandbox_permissions="workspace-write", justification="仅在临时任务目录创建匿名文书"),
                                    response=False)
                        approval = self.wait_for(lambda t: t.get("approval"))["approval"]
                        self.assertIn("answer.docx", str(approval["fields"]))
                        self.action("approve", id=self.key, key=approval["key"], allow=True)
                        result = str(self.request()["messages"][-1])
                    self.assertIn("55万元", result)
                    doc["file"] = "answer.docx"
                else:
                    doc["text"] = pleading.FINAL
                payload = dict(documents=[doc])
            self.invoke("mcp__stella__stella_submit_task",
                        dict(task_id=self.key, result=json.dumps(payload, ensure_ascii=False)), response=False)
            view = self.wait_for(lambda t: not t["running"])
            self.assertTrue(view.get("draft_result"), str(view)[:800])
            draft = view["draft_result"]
            if reviewing:
                self.assertIn("60万元", draft["plan"])
                self.assertTrue(self.mock.requests.empty())
                self.action("pleading-confirm", id=self.key, plan=pleading.FINAL, review_key=draft["review_key"])
            else:
                self.assertEqual(draft["documents"]["response"]["delivery"],
                                 "原生 DOCX" if native else "Stella 本机排版")
                self.download(draft)
                self.assertEqual(view["goal"]["round"], 1)
                self.assertTrue(self.mock.requests.empty())

    @unittest.skipUnless(sys.platform == "darwin", "native script uses bash")
    def test_native_document(self):
        self.exercise(True)

    def test_isolated_document(self):
        self.exercise(False)

    def server(self):
        h = harness_client.HarnessServer(self.fixture.runtime, api_key="fixture-A")
        self.addCleanup(h.close)
        return h

    def test_prompt_only_and_resumption(self):
        h = self.server()
        thread, _ = h.open_thread([], mode="full", goal_rounds=3, developer_instructions="仅用文字回复")
        for prompt in ("/goal 不得执行命令", "追加要求"):
            events = h.subscribe(thread)
            h.call("turn/start", dict(threadId=thread, input=[dict(type="text", text=prompt)]))
            request = self.request()
            self.assertFalse(request.get("tools"))
            self.mock.answers.put(("", "OK"))
            self.assertEqual(events.get(timeout=5)["params"]["item"]["text"], "OK")
            self.assertEqual(events.get(timeout=5)["method"], "harness/usage")
            self.assertEqual(events.get(timeout=5)["params"]["turn"]["status"], "completed")

    def running(self, *, rounds=0, mode="isolated"):
        h = self.server()
        tools = [dict(name="stella_submit_task", description="交回应答", inputSchema=dict(type="object"))]
        thread, _ = h.open_thread(tools, mode=mode, goal_rounds=rounds)
        events = h.subscribe(thread)
        turn = h.call("turn/start", dict(threadId=thread, input=[dict(type="text", text="虚构任务")]))["turn"]["id"]
        self.request()
        return h, events, dict(threadId=thread, turnId=turn)

    def event(self, events, method):
        while True:
            event = events.get(timeout=7)
            self.assertIsNotNone(event)
            if event["method"] == method:
                return event
            self.assertNotEqual(event["method"], "turn/completed", event)

    def test_pause_resume_and_stop_at_round_limit(self):
        h, events, target = self.running(rounds=2)
        h.call("goal/pause", target)
        while not self.event(events, "harness/goal")["params"]["paused"]:
            pass
        self.mock.answers.put(("", "这次请求应当被暂停丢弃"))
        h.call("goal/resume", target)
        self.request()
        self.mock.answers.put(("", "尚未交回"))
        completion = self.event(events, "turn/completed")
        self.assertEqual(completion["params"]["turn"]["error"], "limit")
        self.assertTrue(self.mock.requests.empty())

    def test_steer_and_user_question(self):
        h, events, target = self.running()
        h.call("turn/steer", dict(threadId=target["threadId"], expectedTurnId=target["turnId"],
                                  input=[dict(type="text", text="追加匿名要求")]))
        self.mock.answers.put(("", "第一次回复"))
        self.assertIn("追加匿名要求", str(self.request()["messages"]))
        self.mock.answers.put(("ask_user_question", dict(questions=[
            dict(id="q1", question="需要哪几份材料？", multi_select=True,
                 options=[dict(label="签收单"), dict(label="流水")])])))
        question = self.event(events, "harness/question")
        self.assertTrue(question["params"]["multiple"])
        h.send(dict(id=question["id"], result=dict(allow=True, answers=["签收单", "流水"], text="分别核对")))
        self.assertIn("分别核对", str(self.request()["messages"]))
        self.mock.answers.put(("", "完成"))
        self.assertEqual(self.event(events, "turn/completed")["params"]["turn"]["status"], "completed")

    @unittest.skipUnless(sys.platform == "darwin", "native script uses bash")
    def test_full_in_own_scratch(self):
        h, events, target = self.running(mode="full")
        scratch = self.fixture.runtime / "disposable"
        command = "printf 'test' > " + shlex.quote(str(scratch))
        response = self.invoke("bash", dict(command=command, description="写入本测试的空白临时目录"))
        self.assertTrue(scratch.exists(), response)
        self.assertEqual(scratch.read_text(), "test")
        h.call("turn/interrupt", target)
        self.mock.answers.put(("", "已停止"))
        self.assertEqual(self.event(events, "turn/completed")["params"]["turn"]["status"], "failed")

    @unittest.skipUnless(sys.platform == "darwin", "native script uses bash")
    def test_native_denied_approval_leaves_external_scratch_untouched(self):
        h, events, target = self.running(mode="native")
        scratch = self.fixture.runtime / "outside-task"
        command = "printf 'test' > " + shlex.quote(str(scratch))
        args = dict(command=command, description="在任务目录外的测试目录写入虚构数据")
        denied = self.invoke("bash", args)
        self.assertIn("sandbox_permissions", denied)
        self.assertFalse(scratch.exists())
        self.invoke("bash", dict(args, sandbox_permissions="danger-full-access",
                                 justification="核验拒绝后文件不存在"), response=False)
        approval = self.event(events, "harness/approval")
        self.assertIn("outside-task", str(approval["params"]["fields"]))
        h.send({"id": approval["id"], "result": {"allow": False}})
        self.request()
        self.assertFalse(scratch.exists())
        self.mock.answers.put(("", "已拒绝"))
        self.event(events, "turn/completed")

    def test_isolated_unlisted_file_shell_and_web_tools_cannot_execute(self):
        h, events, target = self.running()
        scratch = self.fixture.runtime / "outside-task"
        scratch.write_text("forbidden local contents")
        for name, args in (
            ("read", dict(file_path=str(scratch))),
            ("bash", dict(command="printf 'should never execute'", description="拒绝执行")),
            ("web_fetch", dict(url="http://127.0.0.1:1/")),
        ):
            self.mock.answers.put((name, args))
            message = str(self.request()["messages"][-1])
            self.assertNotIn("forbidden local contents", message)
            self.assertIn("'is_error': True", message)
        self.mock.answers.put(("", "无法执行未授权工具。"))
        self.event(events, "turn/completed")

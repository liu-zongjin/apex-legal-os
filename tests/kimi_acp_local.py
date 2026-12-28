"""Real installed Kimi ACP + Stella routes, only a synthetic model on IPv4 loopback."""
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from backend import kimi_profile
from backend.kimi_tasks import KimiTasks
from backend.workbuddy_connector import _atomic_write
from tests.test_workbuddy_connector import WorkBuddyConnectorTests


class Model(BaseHTTPRequestHandler):
    calls = []
    scenario = ""

    def log_message(self, *args):
        pass

    def anthropic_reply(self):
        # Some official Kimi models select this wire format on the same provider.
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.calls.append(req)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def send(kind, **fields):
            data = json.dumps(dict(type=kind, **fields))
            self.wfile.write(f"event: {kind}\ndata: {data}\n\n".encode())

        send("message_start", message=dict(id="msg_01", type="message", role="assistant", content=[],
                                           model="demo", stop_reason=None, usage=dict(input_tokens=10, output_tokens=0)))
        send("content_block_start", index=0, content_block=dict(type="text", text=""))
        send("content_block_delta", index=0, delta=dict(type="text_delta", text="协议测试"))
        send("content_block_stop", index=0)
        send("message_delta", delta=dict(stop_reason="end_turn", stop_sequence=None), usage=dict(output_tokens=4))
        send("message_stop")

    def do_POST(self):
        if self.path.split("?")[0] == "/v1/messages":
            return self.anthropic_reply()
        if self.path != "/v1/chat/completions":
            return self.send_error(404)
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seq = len(self.calls)
        self.calls.append(req)
        if self.scenario == "subscription":
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": {
                "type": "permission_error", "message": "Your current subscription does not have access to Kimi Code right now. "
                                                       "https://example.invalid/private"
            }}).encode())
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def chunk(delta, finish=None):
            data = dict(id=f"sample-{seq}", object="chat.completion.chunk", created=int(time.time()), model="demo",
                        choices=[dict(index=0, delta=delta, finish_reason=finish)])
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
            self.wfile.flush()

        chunk({"role": "assistant"})
        if self.scenario in ("custom", "add_todo") and seq < 2:
            key = re.search(r"WB[0-9a-f]{16}", json.dumps(self.calls[0]["messages"])).group()
            if seq == 0:
                name, args = "stella_read_task", dict(task_id=key)
            elif self.scenario == "add_todo":
                name, args = "stella_create_todo", dict(request_id=key, title="模拟待办")
            else:
                name, args = "stella_submit_task", dict(task_id=key, result="虚构交回正文")
            chunk(dict(tool_calls=[dict(index=0, id=f"sample_call_{seq}", type="function",
                  function=dict(name="mcp__stella__"+name, arguments=json.dumps(args,ensure_ascii=False)))]))
            chunk({}, "tool_calls")
        else:
            chunk({"content": "测试"})
            if self.scenario == "cancel":
                time.sleep(3)
                return
            chunk({"content": "答复"})
            chunk({}, "stop")
        self.wfile.write(b"data: [DONE]\n\n")


def run():
    fixture = WorkBuddyConnectorTests()
    fixture.setUp()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    headers = {"Origin": fixture.origin, "X-Stella-Tasks": "1", "X-Stella-Materials": "originals-v1"}
    homes = []
    profile = fixture.runtime / "data/kimi-connector/profile"
    profile.mkdir(parents=True)
    (profile / "config.toml").write_text('''default_model = "kimi-code/demo"
[providers."managed:kimi-code"]
type = "kimi"
base_url = "https://api.kimi.com/coding/v1"
[providers."managed:kimi-code".oauth]
storage = "file"
key = "oauth/kimi-code"
[models."kimi-code/demo"]
provider = "managed:kimi-code"
model = "demo"
max_context_size = 65536
capabilities = ["tool_use", "thinking"]
support_efforts = ["low", "high"]
''')
    original = kimi_profile.prepare_profile
    def configure(profile, home, specs):
        original(profile, home, specs)
        path = home / "config.toml"
        data = path.read_text()
        # Keep the actual permission policy. Only swap the provider in a temporary CLI home.
        provider = "kimi" if Model.scenario == "protocol" else "openai"
        data = data[:data.index("[providers.")] + f'''[providers.fixture]
type = "{provider}"
base_url = "http://127.0.0.1:{server.server_port}/v1"
api_key = "fictional-only"
''' + data[data.index("[models."):].replace("managed:kimi-code", "fixture")
        path.write_text(data)
        homes.append(home)

    def check(response):
        assert response.status_code == 200, response.text[:250]
        return response.json()

    try:
        with patch.object(kimi_profile,"prepare_profile",configure), \
                patch.object(kimi_profile,"account_id",return_value="dummy-user"), fixture.client as client:
            catalog = check(client.post("/api/kimi/check", headers=headers))
            print("Model",catalog["model_options"],flush=True)
            assert catalog["models"] == ["kimi-code/demo"]
            grant = check(client.put("/api/kimi/settings", headers=headers, json={"create_todo":True}))
            assert grant["registered"] and not grant["permissions"]["knowledge"]
            assert not Model.calls
            Model.scenario = "subscription"
            blocked = check(client.post("/api/kimi/tasks", headers={**headers, "X-Stella-Retention": "7"},
                                        data={"kind": "custom", "text": "你好？"}))
            deadline = time.monotonic() + 25
            while True:
                failed = check(client.post("/api/kimi/tasks/details", headers=headers, json={"id":blocked["id"]}))
                if not failed["running"]:
                    break
                assert time.monotonic() < deadline
                time.sleep(.05)
            assert failed["interrupted"] and failed["state"] == "failed" and "订阅" in failed["result"]
            assert len(Model.calls) == 1 and "example.invalid" not in str(failed)
            assert not any(line["who"] == "kimi" for line in failed["chat"])
            assert client.get("/api/ai-task-center").json()["kimi"]
            check(client.post("/api/kimi/check", headers=headers))
            assert len(Model.calls) == 1, "Checking the connection must not resend a failed task"
            Model.calls.clear()
            print("Subscription denial on the first task turn, grant and history OK", flush=True)
            for scenario in ("subscription", "probe"):
                Model.scenario = scenario
                response = client.post("/api/kimi/test-model", headers=headers, json={"test_model": True})
                if scenario == "subscription":
                    assert response.status_code == 503 and "订阅" in response.text, response.text
                    assert "重新登录" not in response.text and "example.invalid" not in response.text
                else:
                    assert check(response) == {"ok": True}
                assert len(Model.calls) == 1 and not Model.calls[0].get("tools")
                assert "你好？" in str(Model.calls[0]["messages"])
                assert not any(h.exists() for h in homes)
                Model.calls.clear()
            print("Explicit tool-free test, subscription failure and retry OK", flush=True)
            for scenario in ("custom", "add_todo", "cancel"):
                Model.calls.clear()
                Model.scenario = scenario
                files = {"file": ("fiction.txt", "模拟附件正文".encode())} if scenario == "custom" else None
                result = check(client.post("/api/kimi/tasks", headers={**headers, "X-Stella-Model": "kimi-code/demo"},
                            files=files, data=dict(kind="add_todo" if scenario=="add_todo" else "custom", text="虚构测试资料")))
                assert result["agent"]=="kimi" and result["mode"]=="isolated"

                def action(op, **fields):
                    return check(client.post("/api/kimi/tasks/"+op, json={"id":result["id"], **fields}, headers=headers))

                def wait(until):
                    deadline = time.monotonic()+25
                    while time.monotonic() < deadline:
                        view = action("details")
                        assert view["state"]!="failed", (view["result"], view["chat"], len(Model.calls))
                        if until(view):
                            return view
                        time.sleep(.05)
                    raise AssertionError((view["phase"],view["state"],view["chat"],len(Model.calls)))

                if scenario == "add_todo":
                    approval = wait(lambda t:t["approval"])["approval"]
                    assert approval["fields"]["title"]=="模拟待办" and not fixture.action.called
                    action("approve", key=approval["key"], allow=True)
                if scenario == "cancel":
                    wait(lambda t:any(line["text"]=="测试" for line in t["chat"]))
                    steered = action("reply", text="虚构运行中补充")
                    assert any(line["text"] == "虚构运行中补充" for line in steered["chat"])
                    assert not action("interrupt")["running"]
                    print("Steering and interrupt OK",flush=True)
                    continue
                final = wait(lambda t:not t["running"])
                assert len(Model.calls)==3 and "虚构测试资料" in str(Model.calls[1]["messages"]), final
                assert all(set(t["function"]["name"] for t in v.get("tools",[])) ==
                           {"mcp__stella__stella_read_task","mcp__stella__stella_submit_task"} |
                           ({"mcp__stella__stella_create_todo"} if scenario=="add_todo" else set()) for v in Model.calls)
                if scenario == "custom":
                    assert final["result"]=="虚构交回正文"
                    assert "模拟附件正文" in str(Model.calls[1]["messages"])
                    assert "模拟附件正文" not in str(Model.calls[0]["messages"])
                    action("reply",text="同一会话的追问")
                    again = wait(lambda t:not t["running"])
                    assert "同一会话的追问" in str(Model.calls[-1]) and "虚构测试资料" in str(Model.calls[-1]), again
                    assert again["chat"][-1]["text"]=="测试答复" and again["chat"][-1]["who"]=="kimi"
                else:
                    assert fixture.action.call_count == 1
                print(scenario,"MCP, results and scope OK", flush=True)
            Model.calls.clear()
            Model.scenario="recognize"
            connector = KimiTasks(fixture.runtime, _atomic_write)
            try:
                assert connector.recognize(connector.current(), "根据测试输入回答", "虚构表单") == "测试答复"
                assert not Model.calls[-1].get("tools"), Model.calls[-1].get("tools")
                Model.scenario = "protocol"
                with (profile / "config.toml").open("a") as config:
                    config.write('protocol = "anthropic"\nbeta_api = true\n')
                assert connector.recognize(connector.current(), "测试协议", "虚构记录") == "协议测试"
                assert not Model.calls[-1].get("tools")
                print("Provider protocol selection OK", flush=True)
            finally:
                connector.close()
            check(client.delete("/api/kimi/settings", headers=headers))
            assert not client.get("/api/ai-task-center").json()["kimi"]
            assert not any(h.exists() for h in homes)
            print("Tool-free recognition, revoke and cleanup OK",flush=True)
    finally:
        server.shutdown()
        server.server_close()
        fixture.doCleanups()


if __name__ == "__main__":
    run()

"""Opt-in real CLI integration. The temporary Responses provider listens only on loopback."""
import json
import os
import sys
import re
import threading
import time
import tempfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from tests.test_workbuddy_connector import WorkBuddyConnectorTests


class Responses(BaseHTTPRequestHandler):
    calls = []
    scoped = False
    native = False
    drafting = False
    supplement = None
    split = False

    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.calls.append(data)
        index = len(self.calls)
        key = re.search(r"WB[0-9a-f]{16}", json.dumps(self.calls[0]["input"])).group()
        sequence = [("stella_read_task", {})]
        if self.scoped:
            sequence.extend([("stella_read_case_material", {"action":"list", "offset":80}),
                             ("stella_read_case_material", {"action":"read", "file_id":145})])
        if self.native:
            sequence.extend([("stella_read_case_material", {"action":"workspace","file_id":145}),
                             ("exec_command", {"cmd":"cat input-*.txt > output.txt", "login":False}),
                             ("stella_return_files", {"files":["output.txt"]})])
        sequence.append(("stella_submit_task", {"result":"模拟完成"}))
        if self.drafting:
            # Exercise the real app-server tool transport and workspace. Only the model responses are scripted.
            sequence = [
                ("stella_read_task", {}),
                ("stella_read_case_material", {"action":"workspace","file_id":145}),
                ("exec_command", {"cmd":"""python3 -c '
from pathlib import Path
from zipfile import ZipFile
refs=sorted(Path.cwd().glob("style-only-*/S*.docx"))
assert [p.stem for p in refs]==["S1","S2"]
with ZipFile(refs[0]) as first:
    assert first.read("word/document.xml")
with ZipFile(refs[1]) as old, ZipFile("答辩稿.docx","w") as new:
    for name in old.namelist():
        content=old.read(name)
        if name=="word/document.xml":
            content=content.replace("范本测试正文".encode(),"匿名技能标题，参见[[E1]]。".encode())
        new.writestr(name,content)
'""","login":False}),
                ("stella_preview_document", {"filename":"答辩稿.docx","page":1}),
                ("stella_submit_task", {"result":json.dumps({
                    "documents":[dict(kind="response",file="答辩稿.docx",skill_used="demo-pleading",
                                      sources=["C145"],style_samples=["S1","S2"])],
                    "evidence":[dict(name="交付记录",source="C145",purpose="证明已交付")],
                },ensure_ascii=False)})
            ]
        if self.split:
            parts = []
            for n in range(1,121,3):
                parts.extend([dict(start=n,end=n+1,title="买卖合同"),dict(start=n+2,end=n+2,title="收款凭证")])
            sequence = [("stella_submit_task", {"result":json.dumps(parts)})]
        if index == self.supplement:
            assert "仅本轮追加材料正文" not in json.dumps(data, ensure_ascii=False)
            assert "虚构.txt" in json.dumps(data, ensure_ascii=False)
            item = dict(type="function_call", id=f"fc_{index}", call_id=f"call_{index}",
                        name="stella_read_task", arguments=json.dumps(dict(task_id=key, page=2)))
        elif index <= len(sequence):
            name, args = sequence[index-1]
            item = dict(type="function_call", id=f"fc_{index}", call_id=f"call_{index}",
                        name=name, arguments=json.dumps(args if name=="exec_command" else dict(task_id=key, **args)))
        else:
            item = dict(type="message", id=f"msg_{index}", role="assistant", status="completed",
                        content=[dict(type="output_text", text="模拟答复", annotations=[])])
        response = dict(id=f"resp_{index}", object="response", status="completed", output=[item])
        events = [
            {"type": "response.created", "response": {"id": response["id"]}},
            {"type": "response.output_item.added", "output_index": 0, "item": item},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": response},
        ]
        body = "".join("data: " + json.dumps(event) + "\n\n" for event in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run():
    test = WorkBuddyConnectorTests()
    test.setUp()
    with tempfile.TemporaryDirectory() as d, ThreadingHTTPServer(("127.0.0.1", 0), Responses) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # Independent local MCP, without credentials, third-party servers or user config.
        fixture = Path(d)/"local_fixture.py"
        fixture.write_text("""import json,sys
for line in sys.stdin:
    m=json.loads(line)
    if "id" not in m: continue
    result={}
    if m["method"]=="initialize":
        result=dict(protocolVersion=m["params"]["protocolVersion"],capabilities={"tools":{}},serverInfo={"name":"anon","version":"1"})
    elif m["method"]=="tools/list":
        result={"tools":[{"name":"fixture_ping","description":"anonymous","inputSchema":{"type":"object","properties":{}}}]}
    print(json.dumps(dict(jsonrpc="2.0",id=m["id"],result=result)),flush=True)
""")
        (Path(d) / "config.toml").write_text(f'''model_provider="fixture"
model="gpt-5.4"
cli_auth_credentials_store="file"
check_for_update_on_startup=false
[analytics]
enabled=false
[model_providers.fixture]
name="Fixture"
base_url="http://127.0.0.1:{server.server_port}/v1"
wire_api="responses"
request_max_retries=0
stream_max_retries=0
[mcp_servers.anon]
command={json.dumps(sys.executable)}
args=[{json.dumps(str(fixture))}]
''')
        writing = Path(d)/"skills"/"demo-pleading"/"SKILL.md"
        writing.parent.mkdir(parents=True)
        writing.write_text("---\nname: demo-pleading\ndescription: anonymous fixture only\n---\n匿名技能特征词。\n")
        with patch.dict(os.environ, CODEX_HOME=d, HOME=d, HTTP_PROXY="http://127.0.0.1:1",
                        HTTPS_PROXY="http://127.0.0.1:1", NO_PROXY="127.0.0.1,localhost"), \
                patch("backend.codex_tasks.account", return_value=("fixture","ChatGPT")), test.client as client:
            # Use a disposable CLI configuration. The desktop tools must stay out of isolated task threads.
            from backend.codex_history import register
            path = test.runtime / "data" / "codex-connector" / "desktop.json"
            register(path)
            register(path)
            assert "stella-history" in (Path(d) / "config.toml").read_text()
            headers = {"Origin": test.origin, "X-Stella-Tasks": "1", "X-Stella-Retention":"7"}
            response = client.put("/api/codex/settings", headers=headers, json={"knowledge": False})
            assert response.status_code == 200, response.text
            options = client.post("/api/codex/check?models_only=1", headers=headers).json()["model_options"]
            first, second = [m["model"] for m in options if {"low","high"} <= set(m["efforts"])][-2:]
            headers["X-Stella-Model"] = "gpt-5.4"
            task = client.post("/api/codex/tasks", headers=headers, data={"text":"匿名材料测试","kind":"custom"}).json()
            assert "id" in task, task
            key = task["id"]

            def wait():
                for _ in range(150):
                    view = client.post("/api/codex/tasks/details", headers=headers, json={"id":key}).json()
                    if not view["running"]:
                        return view
                    time.sleep(.1)
                raise AssertionError(view)

            view = wait()
            print("Local Responses requests", len(Responses.calls), "state", view["state"], "phase", view["phase"])
            if Responses.calls:
                print("Advertised tools", [(i["type"], i.get("name")) for i in Responses.calls[0]["tools"]])
            assert view["state"] == "done" and view["result"] == "模拟完成", view
            assert "匿名材料测试" in json.dumps(Responses.calls[1], ensure_ascii=False)
            assert "模拟答复" in str(view["chat"])
            saved = client.post("/api/codex/tasks/saved", headers=headers, json={"id":view["saved_id"]}).json()
            assert "模拟答复" in str(saved["chat"]) and not saved["shared"]
            assert {i.get("name") for i in Responses.calls[0]["tools"]} == {"stella_read_task","stella_submit_task"}
            for model, effort in ((first, "high"), (second, "low")):
                count = len(Responses.calls)
                follow = client.post("/api/codex/tasks/reply", headers=headers,
                                     json={"id":key,"text":"测试追问","model":model,"effort":effort})
                assert follow.status_code == 200 and "测试追问" in str(wait()["chat"])
                assert len(Responses.calls) > count
                # Switching models can trigger a separate context compaction call.
                assert Responses.calls[-1]["model"] == model
                assert Responses.calls[-1]["reasoning"]["effort"] == effort
            Responses.supplement = len(Responses.calls) + 1
            added = client.post("/api/codex/tasks", headers=headers, data={"kind":"supplement",
                "text":json.dumps({"id":key,"text":"核对新增","revision":wait()["revision"]})},
                files={"file":("虚构.txt","仅本轮追加材料正文".encode())})
            assert added.status_code == 200, added.text
            assert "虚构.txt" in str(wait()["chat"])
            assert "仅本轮追加材料正文" in json.dumps(Responses.calls[-1],ensure_ascii=False)
            print("Codex CLI, desktop registration, isolated tools, local retention, reasoning + supplement OK")

            from tests.test_workbuddy_tasks import scanned_bundle
            Responses.supplement = None
            Responses.calls.clear()
            Responses.split = True
            pdf = test.runtime / "模拟合集.pdf"
            scanned_bundle(pdf, repeats=40)
            with patch("backend.task_pdf_split.platform_files.run") as picker:
                picker.return_value.returncode = 0
                picker.return_value.stdout = str(pdf)
                selection = client.post("/api/codex/tasks/pdf-select",headers=headers,json={}).json()
            headers["X-Stella-Materials"] = "originals-v1"
            task = client.post("/api/codex/tasks",headers=headers,
                               data={"kind":"pdf_split","options":json.dumps(selection)}).json()
            key = task["id"]
            view = wait()
            assert view["state"] == "done" and "80 份 PDF" in view["result"], view
            initial = json.dumps(Responses.calls[0]["input"],ensure_ascii=False)
            assert initial.count("data:image/jpeg;base64,")==30 and str(pdf.parent) not in initial
            assert len(list((pdf.parent/"模拟合集（拆分）").glob("*.pdf")))==80
            Responses.split = False
            print("Codex CLI isolated split: 120 physical pages in one turn, 80 PDFs on disk")
            from backend import case_automation
            with test.get_db() as conn:
                conn.execute("CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT)")
            case_automation.ensure_case_automation_schema(test.get_db)
            root = test.runtime.resolve() / "模拟目录"
            root.mkdir()
            for i in range(1,146):
                (root/f"{i:03}.txt").write_text("匿名验证目标" if i==145 else "未请求文件内容")
            case_automation.bind_case_folder(test.get_db,1,str(root),root,root.stat())
            grant = client.put("/api/codex/settings",headers=headers,json={"knowledge":False,"case_materials":True})
            assert grant.status_code == 200
            def local(action, **args):
                r = client.post("/api/codex/tasks/"+action,headers=headers,json=dict(case_id=1,**args))
                assert r.status_code == 200, r.text
                return r.json()
            scope = local("case-scope")
            scope["paths"] = ["__CASE_ROOT__"]
            ticket = local("case-review",scope=scope)
            assert ticket["recipient"] == "Codex" and len(ticket["names"]) == 145
            scope.update(review_id=ticket["review_id"], approved_for="Codex")
            Responses.supplement = None
            Responses.calls.clear()
            Responses.scoped = True
            task = client.post("/api/codex/tasks",headers=headers,data=dict(case_id="1",kind="custom",
                               text="测试查阅原件",case_scope=json.dumps(scope))).json()
            key = task["id"]
            view = wait()
            payloads = [json.dumps(c,ensure_ascii=False) for c in Responses.calls]
            assert view["state"] == "done" and view["case_opened"] == 1, view
            assert "stella_read_case_material" in payloads[0]
            assert "145.txt" in payloads[2]
            assert "匿名验证目标" in payloads[3] and not any("匿名验证目标" in c for c in payloads[:3])
            assert not any("未请求文件内容" in c or str(root) in c for c in payloads)
            Responses.scoped = False
            print("Codex CLI isolated task: paged directory of 145, opened only #145, no neighbour content")
            Responses.calls.clear()
            Responses.native = True
            scope = local("case-scope")
            scope["paths"] = ["__CASE_ROOT__"]
            ticket = local("case-review",scope=scope)
            scope.update(review_id=ticket["review_id"], approved_for="Codex")
            task = client.post("/api/codex/tasks", headers={**headers, "X-Stella-Codex-Mode":"native"},
                               data={"kind":"custom","case_id":"1","case_scope":json.dumps(scope),
                                     "text":"匿名原生模式测试"}).json()
            key = task["id"]
            view = wait()
            assert view["state"] == "done" and view["mode"] == "native", view
            tools = Responses.calls[0]["tools"]
            names = {t.get("name") or t["type"] for t in tools}
            print("Codex CLI native tools", sorted(names))
            assert {"stella_read_task", "stella_return_files", "exec_command", "web_search"} <= names
            assert "stella-history" not in str(tools)
            assert "fixture_ping" in str(tools)
            assert view["case_opened"] == 1 and view["files_ready"] == ["output.txt"], view
            out = client.post("/api/codex/tasks/download", headers=headers, json={"id":key,"filename":"output.txt"})
            assert out.content == "匿名验证目标".encode()
            print("Anonymous MCP, native terminal, selected file copy and output download OK")
            from docx import Document
            from io import BytesIO
            ctx=local("pleading-context")
            skills=local("pleading-skills")["skills"]
            choice=next(item for item in skills if item["name"]=="demo-pleading" and item["source"]=="Codex")
            opts=dict(items=[dict(kind="response",samples=[dict(sample=0),dict(sample=1)],
                                  layout_index=1,skill=choice["id"]),dict(kind="list"),dict(kind="folder")],
                      stage="二审",identity="甲公司 · 被上诉人",priority=["145.txt"],autosave=True,
                      binding=ctx["binding"],output=ctx["output"])
            sample=Document()
            sample.sections[0].header.paragraphs[0].text="匿名律所页眉"
            sample.add_paragraph("范本测试正文")
            blob=BytesIO()
            sample.save(blob)
            first=Document()
            first.add_paragraph("其他旧案的租赁合同仲裁申请书")
            previous=BytesIO()
            first.save(previous)
            scope["review_id"]=local("case-review",scope=scope)["review_id"]
            Responses.calls.clear()
            Responses.drafting=True
            task=client.post("/api/codex/tasks",headers={**headers,"X-Stella-Codex-Mode":"native"},
                data=dict(kind="custom",case_id=1,text="起草二审答辩状",case_scope=json.dumps(scope),
                          options=json.dumps(dict(pleadings=opts))),
                files=[("sample",("虚构甲稿.docx",previous.getvalue())),("sample",("虚构乙稿.docx",blob.getvalue()))]).json()
            assert "id" in task,task
            key=task["id"]
            view=wait()
            if view["state"]!="done":
                for message in Responses.calls[-1]["input"]:
                    if message.get("type")=="function_call_output":
                        print(message["call_id"],str(message["output"])[:380])
            assert view["state"]=="done" and view["draft_result"]["saved"],view
            dest=root/view["draft_result"]["destination"]
            final=Document(dest/"二审答辩状.docx")
            assert final.sections[0].header.paragraphs[0].text=="匿名律所页眉"
            assert "匿名技能标题，参见我方证据1。" in final.paragraphs[0].text
            transmitted=json.dumps(Responses.calls,ensure_ascii=False)
            assert "docx_sha256" in transmitted and "section_twips" in transmitted
            assert any(row.get("outcome")=="completed" and "检查文书排版" in row["text"] for row in view["chat"])
            assert not view.get("approval")
            print("Task-bound Word preview with real CLI transport passed")
            if "匿名技能特征词" not in transmitted:
                print("Skill references",re.findall(".{0,50}demo-pleading.{0,65}",json.dumps(Responses.calls[0]["input"],ensure_ascii=False))[:3])
            assert "匿名技能特征词" in transmitted
            assert all(s in transmitted for s in ["style-only-","S1.docx","S2.docx","共同特征","法律关系"])
            assert not any(s in transmitted for s in ["虚构甲稿","虚构乙稿","其他旧案的租赁合同"])
            assert not any("未确认读过" in note for note in view["draft_result"]["review"])
            assert (dest/"我方二审证据清单.docx").is_file()
            assert (dest/"证据合集"/"01 交付记录.txt").read_bytes()==(root/"145.txt").read_bytes()
            print("Local Codex CLI with fixture provider: skill, DOCX sample, header, citation, list and evidence passed")
        server.shutdown()
    test.doCleanups()


if __name__ == "__main__":
    run()

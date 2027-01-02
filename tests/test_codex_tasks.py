"""Anonymous App Server exchanges over the real task/permissions routes."""
from contextlib import ExitStack
import ctypes
import json
import os
from pathlib import Path
import queue
import re
import time
import unittest
from unittest.mock import Mock, patch

from backend import codex_client, codex_windows
from backend.codex_client import AppServer, CodexError
from tests import test_workbuddy_connector as connector
from tests.test_workbuddy_tasks import DRAFT, connector_judgment


class Server:
    def __init__(self):
        self.streams = {}
        self.calls = []
        self.responses = queue.Queue()
        self.tools = {}
        self.closed = False
        self.email = "example@example.invalid"
        self.turn = 0

    def open_thread(self, tools, model="", *, developer_instructions=""):
        if developer_instructions:
            return AppServer.open_thread(self, tools, model, developer_instructions=developer_instructions)
        self.model = model
        self.tool_names = [tool["name"] for tool in tools]
        thread = "t" + str(len(self.tools))
        self.tools[thread] = tools
        return thread, model or "test-model"

    def subscribe(self, thread):
        self.streams[thread] = queue.Queue()
        return self.streams[thread]

    def drop(self, thread):
        if thread in self.streams:
            self.streams.pop(thread).put(None)

    def close(self):
        self.closed = True

    def emit(self, method, request_id=None, **params):
        event = {"method":method, "params":{"threadId":self.thread, "turnId":str(self.turn), **params}}
        if request_id:
            event["id"] = request_id
        self.streams[self.thread].put(event)

    def tool(self, name, **kwargs):
        self.emit("item/tool/call", name, tool=name, arguments=kwargs)

    def send(self, message):
        self.responses.put(message["result"])

    def complete(self):
        self.emit("turn/completed", turn={"id":str(self.turn),"status":"completed"})

    def call(self, method, params, timeout=None):
        self.calls.append(method)
        if method == "thread/start":
            self.start_params = params
            thread, model = self.open_thread(params["dynamicTools"], params.get("model", ""))
            if params.get("isolatedDynamicTools"):
                return dict(thread={"id":thread, "ephemeral":True}, model=model,
                            isolatedDynamicTools=not getattr(self, "mismatch", False))
            sandbox = {"type": "dangerFullAccess"} if params["sandbox"] == "danger-full-access" else {
                "type": "workspaceWrite", "networkAccess": False, "writableRoots": [],
                "excludeTmpdirEnvVar": True, "excludeSlashTmp": True}
            return dict(thread={"id":thread, "ephemeral":True}, model=model, cwd=params["cwd"],
                        sandbox=sandbox, runtimeWorkspaceRoots=[params["cwd"]], approvalsReviewer="user",
                        approvalPolicy="never" if getattr(self, "mismatch", False) else "on-request")
        if method == "account/read":
            return {"account":{"type":"chatgpt", "email":self.email}} if self.email else {"account":None}
        if method == "model/list":
            if params.get("cursor"):
                return {"data":[{"model":"small","displayName":"Small","defaultReasoningEffort":"low",
                                 "supportedReasoningEfforts":[{"reasoningEffort":"low"}]}]}
            return {"data":[{"model":"hidden-model","hidden":True},
                            {"model":"test-model","defaultReasoningEffort":"medium",
                             "supportedReasoningEfforts":[{"reasoningEffort":"medium"},{"reasoningEffort":"high"}]}],
                    "nextCursor":"more"}
        if method == "turn/start":
            self.params = params
            self.turn += 1
            self.thread = params["threadId"]
            self.prompt = params["input"][0]["text"]
            if "WB" in self.prompt:
                self.key = re.search(r"WB[0-9a-f]{16}", self.prompt).group()
                if not getattr(self,"skip_read",False):
                    self.tool("stella_read_task", task_id=self.key, page=1)
            elif not getattr(self, "hold_reply", False):
                self.emit("item/agentMessage/delta", itemId="more", delta="收到补充问题")
                self.complete()
            return {"turn":{"id":str(self.turn)}}
        return {}


class WindowsCodexTests(unittest.TestCase):
    def setUp(self):
        fixture = connector.WorkBuddyConnectorTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.client = self.enterContext(fixture.client)
        self.headers = {"Origin": fixture.origin}
        self.root = fixture.runtime / "本机 用户"
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.root / "Local"), ProgramFiles=str(self.root / "Programs"),
                                     APPDATA=str(self.root / "Roaming"), CODEX_HOME=str(self.root / ".codex")))
        self.enterContext(patch.object(codex_client, "sys", platform="win32"))
        self.enterContext(patch("backend.workbuddy_connector.sys", platform="win32"))
        self.enterContext(patch("psutil.Process")).return_value.username.return_value = "local-user"
        self.processes = self.enterContext(patch("psutil.process_iter", return_value=[]))
        self.registry = self.enterContext(patch.object(codex_windows, "registry_folders", return_value=[]))
        self.shortcuts = self.enterContext(patch.object(codex_windows, "shortcut_folders", return_value=[]))
        self.which = self.enterContext(patch.object(codex_client.shutil, "which", return_value=None))
        self.kernel = self.enterContext(patch("ctypes.WinDLL", create=True)).return_value
        self.kernel.GetPackagesByPackageFamily.return_value = 0

    def binary(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
        path.chmod(0o700)
        return str(path)

    def test_store_app_check_uses_bundled_cli_and_keeps_login_separate_from_grant(self):
        package = "OpenAI.Codex_26.1.0.0_x64__2p2nqsd0c76g0"
        root = self.root / "Other Drive/WindowsApps" / package

        def packages(family, count, names, length, buffer):
            if family != "OpenAI.Codex_2p2nqsd0c76g0":
                return 0
            if names is None:
                count._obj.value, length._obj.value = 1, len(package) + 1
                return 122
            names[0] = package
            return 0

        def location(name, length, path):
            self.assertEqual(name, package)
            if path is None:
                length._obj.value = len(str(root)) + 1
                return 122
            path.value = str(root)
            return 0

        self.kernel.GetPackagesByPackageFamily.side_effect = packages
        self.kernel.GetPackagePathByFullName.side_effect = location
        self.which.return_value = self.binary("Local/Microsoft/WindowsApps/codex.exe")
        self.binary(root / "app/Codex.exe")
        with patch.object(codex_client.subprocess, "Popen") as start:
            def check():
                return self.client.post("/api/codex/check", headers=self.headers)

            self.assertFalse(self.client.get("/api/codex/settings").json()["installed"])
            missing = check()
            self.assertEqual(missing.status_code, 503)
            self.assertIn("已检测到桌面应用", missing.json()["detail"])
            self.assertIn("连接组件", missing.json()["detail"])
            start.assert_not_called()
            cli = self.binary(root / "app/resources/codex.exe")
            self.assertTrue(self.client.get("/api/codex/settings").json()["installed"])
            start.side_effect = PermissionError(cli)
            denied = check()
            self.assertEqual(denied.status_code, 503)
            self.assertIn("无法启动", denied.json()["detail"])
            self.assertNotIn(str(self.root), denied.text)
            start.side_effect = None
            server = Server()
            with patch.object(AppServer, "_read"), patch.object(AppServer, "call", side_effect=server.call):
                server.email = ""
                self.assertFalse(check().json()["signed_in"])
                self.assertEqual(start.call_args.args[0], [cli, "app-server", "--stdio"])
                server.email = "user@example.invalid"
                result = check().json()
                self.assertTrue(result["installed"] and result["signed_in"])
                self.assertFalse(result["enabled"] or result["registered"])
                self.assertIn("test-model", result["models"])

    def test_relocated_desktop_cli_requires_a_running_copy_in_its_own_folder(self):
        folder = "Local/OpenAI/Codex/bin"
        self.binary(folder + "/1111111111111111/codex.exe")
        other = self.binary("Downloads/2222222222222222/codex.exe")
        live = self.binary(folder + "/3333333333333333/codex.exe")
        denied = Mock(info={"name": "codex.exe"})
        denied.username.return_value = "local-user"
        denied.exe.side_effect = PermissionError()
        namesake = Mock(info={"name": "Codex.exe"})
        namesake.username.return_value = "local-user"
        namesake.exe.return_value = other
        with patch("psutil.process_iter", return_value=[denied, namesake]), \
                patch.object(codex_windows, "_signed_cli", side_effect=lambda p, _: str(p) == live):
            self.assertIsNone(codex_client.executable())
            namesake.exe.return_value = live
            packaged = self.binary("Store/app/resources/codex.exe")
            with patch.object(codex_client, "_windows_packages", return_value=[self.root / "Store"]):
                self.assertEqual(codex_client.executable(), live)
                namesake.exe.return_value = other
                self.assertEqual(codex_client.executable(), packaged)

    def running(self, path, user="local-user"):
        process = Mock(info={"name": Path(path).name})
        process.username.return_value = user
        process.exe.return_value = path
        self.processes.return_value.append(process)
        return process

    def connect(self, **values):
        return self.client.put("/api/codex/settings?connect=1", headers=self.headers, json=values)

    def test_running_portable_desktop_no_path_one_click_and_remember_verified_component(self):
        app = self.running(self.binary("非默认盘/我的工具/ChatGPT.exe"))
        cli = self.binary("非默认盘/我的工具/resources/codex-cli/bin/codex.exe")
        self.which.return_value = self.binary("Other CLI/codex.exe")
        server = Server()
        with patch.object(codex_windows, "_signed_cli", side_effect=lambda p, _: str(p) == cli), \
                patch.object(codex_client.subprocess, "Popen") as start, \
                patch.object(AppServer, "_read"), patch.object(AppServer, "call", side_effect=server.call):
            settings = self.client.get("/api/codex/settings").json()
            self.assertTrue(settings["installed"])
            self.assertEqual(self.client.get("/api/ai-task-center").headers["X-Stella-Codex-Quick-Connect"], "1")
            start.assert_not_called()
            response = self.connect()
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(start.call_args.args[0], [cli, "app-server", "--stdio"])
            self.assertFalse(start.call_args.kwargs.get("shell"))
            self.assertNotIn("windows_cli", response.json())
            self.assertTrue(response.json()["registered"])
            self.assertFalse(any(response.json()["permissions"].values()))
            self.assertTrue(server.start_params["isolatedDynamicTools"])
            self.assertNotIn("turn/start", server.calls)
            self.assertTrue(self.client.get("/api/ai-task-center").json()["codex"])
            app.cmdline.assert_not_called()
            app.environ.assert_not_called()
            self.processes.return_value.clear()
            path = self.root.parent / "data/codex-connector/connection.json"
            hint = json.loads(path.read_text())["windows_cli"]
            self.assertEqual(codex_client.executable(hint), cli)
        self.assertNotEqual(codex_client.executable(hint), cli)

    def test_unrelated_processes_and_unsupported_binaries_are_not_launched(self):
        other = self.running(self.binary("Other user/Codex.exe"), user="someone-else")
        self.running(self.binary("User Folder/codex.exe"))
        self.running(self.binary("Fake/Codex.exe"))
        self.binary("Fake/resources/codex.exe")
        with patch.object(codex_client.subprocess, "Popen") as start:
            response = self.connect()
            self.assertEqual(response.status_code, 503, response.text)
            self.assertIn("连接组件不可用", response.json()["detail"])
            self.assertNotIn("打开并登录", response.text)
            self.assertNotIn("Fake", response.text)
            other.exe.assert_not_called()
            start.assert_not_called()

    def test_discovery_checks_console_binary_trust_and_leaf_publisher(self):
        path = Path(self.binary("安装路径/resources/codex.exe"))
        image = bytearray(256)
        image[:2] = b"MZ"
        image[60] = 128
        image[128:132] = b"PE\0\0"
        image[128 + 92] = 2  # GUI
        path.write_bytes(image)
        self.assertFalse(codex_windows.verified(path))
        self.kernel.WinVerifyTrust.assert_not_called()

        actions = []
        def verify(hwnd, policy, ref):
            data = ref._obj
            actions.append(data.action)
            self.assertEqual(data.file.contents.path, str(path))
            if data.action == 1:
                data.state = 1
                return status
            return 0

        def read_name(cert, kind, flags, oid, output, capacity):
            self.assertEqual((cert, kind, oid), (42, 3, b"2.5.4.10"))
            output.value = publisher
            return len(publisher) + 1

        self.kernel.WinVerifyTrust.side_effect = verify
        self.kernel.WTHelperGetProvCertFromChain.return_value = ctypes.pointer(codex_windows._ProviderCert(cert=42))
        self.kernel.CertGetNameStringW.side_effect = read_name
        image[128 + 92] = 3  # Console
        for status, publisher, expected in ((0, "OpenAI OpCo, LLC", True), (0, "Another Publisher", False),
                                            (1, "OpenAI OpCo, LLC", False)):
            image.append(0)  # A replacement must be verified again.
            path.write_bytes(image)
            self.assertIs(codex_windows.verified(path), expected)
            self.assertIs(codex_windows.verified(path), expected)
        self.assertEqual(actions, [1, 2] * 3)
        self.assertEqual(self.kernel.CertGetNameStringW.call_count, 2)

    def test_closed_desktop_installed_in_other_drive_and_retry_denied_launch(self):
        active = self.running(self.binary("Private portable/codex.exe"))
        installed = self.binary("应用软件/桌面版/app/resources/codex.exe")
        self.registry.return_value = [self.root / "应用软件/桌面版"]
        linked = self.binary("Shortcut Target/resources/codex.exe")
        self.shortcuts.return_value = [self.root / "Shortcut Target"]
        with patch.object(codex_windows, "_signed_cli", return_value=True), \
                patch.object(codex_client.subprocess, "Popen", side_effect=[PermissionError(), Mock()]) as start, \
                patch.object(AppServer, "_read"), patch.object(AppServer, "call", side_effect=Server().call):
            self.assertEqual(self.connect().status_code, 200)
            self.assertEqual([item.args[0][0] for item in start.call_args_list], [active.exe.return_value, installed])
            self.processes.return_value.clear()
            self.assertEqual(codex_client.executable(), installed)
            self.registry.return_value.clear()
            self.assertEqual(codex_client.executable(), linked)
            self.shortcuts.return_value.clear()
            standalone = self.binary("自定义工具/自带组件/codex.exe")
            self.registry.return_value.append(Path(standalone).parent)
            self.assertEqual(codex_client.executable(), standalone)
            self.assertEqual(codex_windows._executable_dir(f'"{self.root / "桌面版/Codex.exe"}" "%1"'), self.root / "桌面版")
            self.assertIsNone(codex_windows._executable_dir('cmd.exe /c "Codex.exe"'))

    def test_connect_never_widens_or_replaces_a_grant_or_uses_a_different_login(self):
        path = self.root.parent / "data/codex-connector/connection.json"
        server = Server()
        with patch("backend.codex_tasks.AppServer", return_value=server), patch("backend.codex_tasks.executable", return_value="fixture"):
            self.assertEqual(self.client.put("/api/codex/settings?connect=1", json={}).status_code, 403)
            self.assertEqual(self.client.put("/api/kimi/settings?connect=1", headers=self.headers, json={}).status_code, 400)
            with patch("backend.workbuddy_connector.sys", platform="darwin"):
                self.assertNotIn("X-Stella-Codex-Quick-Connect", self.client.get("/api/ai-task-center").headers)
                self.assertEqual(self.connect().status_code, 400)
            self.assertEqual(self.connect(knowledge=True).status_code, 422)
            self.assertFalse(path.exists())
            with patch.object(server, "open_thread", side_effect=CodexError("此版本未确认隔离会话")):
                self.assertEqual(self.connect().status_code, 503)
            self.assertFalse(path.exists())
            response = self.client.put("/api/codex/settings", headers=self.headers, json={"cases": True})
            self.assertEqual(response.status_code, 200)
            saved = path.read_bytes()
            self.assertTrue(self.connect().json()["permissions"]["cases"])
            server.email = "different@example.invalid"
            self.assertEqual(self.connect().status_code, 409)
            self.assertEqual(path.read_bytes(), saved)

    def test_sign_in_after_first_click_uses_new_desktop_login_and_rechecks_it(self):
        logged_out, changed, ready = Server(), Server(), Server()
        logged_out.email = ""
        original = changed.open_thread

        def switch(*args, **kwargs):
            changed.email = "changed@example.invalid"
            return original(*args, **kwargs)

        changed.open_thread = switch
        with patch("backend.codex_tasks.AppServer", side_effect=[logged_out, changed, ready]), \
                patch("backend.codex_tasks.executable", return_value="fixture"):
            response = self.connect().json()
            self.assertFalse(response["signed_in"] or response["enabled"])
            self.assertTrue(logged_out.closed)
            self.assertEqual(self.connect().status_code, 409)
            self.assertFalse(self.client.get("/api/ai-task-center").json()["codex"])
            changed.closed = True
            self.assertTrue(self.connect().json()["registered"])

    def test_windows_cli_without_refreshed_path_and_native_path_priority(self):
        cli = self.binary("Local/Programs/OpenAI/Codex/bin/codex.exe")
        self.assertEqual(codex_client.executable(), cli)
        self.which.return_value = self.binary("Tools/codex.exe")
        self.assertEqual(codex_client.executable(), self.which.return_value)
        self.kernel.GetPackagesByPackageFamily.assert_not_called()

    def test_npm_resolves_native_components_only(self):
        self.which.return_value = self.binary("My Tools/codex.cmd")
        self.assertIsNone(codex_client.executable())
        for machine, prefix, target in (
            ("AMD64", "My Tools/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64", "x86_64-pc-windows-msvc/bin"),
            ("ARM64", "Roaming/npm/node_modules/@openai/codex", "aarch64-pc-windows-msvc/codex"),
        ):
            with self.subTest(machine=machine), patch.object(codex_client.platform, "machine", return_value=machine):
                cli = self.binary(f"{prefix}/vendor/{target}/codex.exe")
                self.assertEqual(codex_client.executable(), cli)


class CodexTests(unittest.TestCase):
    def setUp(self):
        self.fixture = connector.WorkBuddyConnectorTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        # The Python 3.8 autosave regression also runs on the desktop interpreter.
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.client = stack.enter_context(self.fixture.client)
        self.headers = {"Origin": self.fixture.origin, "X-Stella-Tasks": "1"}
        self.server = Server()
        stack.enter_context(patch("backend.codex_tasks.AppServer", return_value=self.server))
        stack.enter_context(patch("backend.codex_tasks.executable", return_value="fixture"))

    def grant(self, **permissions):
        r = self.client.put("/api/codex/settings", json={"knowledge":False,**permissions}, headers=self.headers)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn(self.server.email, r.text)

    def post(self, operation, status=200, **kwargs):
        r = self.client.post("/api/codex/tasks/"+operation,headers=self.headers,json={"id":self.key,**kwargs})
        self.assertEqual(r.status_code,status,r.text)
        return r.json()

    def start(self, kind="custom", **fields):
        response = self.client.post("/api/codex/tasks", headers=self.headers,
                                    data={"kind":kind,"text":"虚构任务内容",**fields})
        self.assertEqual(response.status_code, 200, response.text)
        self.key = response.json()["id"]
        result = self.tool_result()
        self.assertNotIn("虚构任务内容", self.server.prompt)
        self.assertIn("虚构任务内容",result["user_request"])
        return result

    def tool_result(self, ok=True):
        data = self.server.responses.get(timeout=3)
        self.assertEqual(data["success"],ok,data)
        text = data["contentItems"][0]["text"]
        return json.loads(text) if ok else text

    def wait(self, check, timeout=3):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            item = self.post("details")
            if check(item):
                return item
            time.sleep(.015)
        self.fail(str(item)[:400])

    def test_native_pleadings_deliver_original_and_keep_header(self):
        from tests.test_pleadings import sample
        from docx import Document
        from io import BytesIO
        self.grant()
        self.headers.update({"X-Stella-Codex-Mode":"native","X-Stella-Materials":"originals-v1"})
        opts = dict(items=[dict(kind="response",sample=0,skill="mock"),dict(kind="list"),dict(kind="folder")],
                    identity="虚构被上诉人",stage="二审")
        old=sample()
        skill_path=self.fixture.runtime/"SKILL.md"
        skill_path.write_text("使用特定标题")
        entry=dict(id="mock",name="匿名写作",source="Codex",path=str(skill_path))
        with patch("backend.pleading_tasks.catalog",return_value={"mock":entry}):
            response=self.client.post("/api/codex/tasks",headers=self.headers,
                data={"kind":"custom","text":"答辩","options":json.dumps(dict(pleadings=opts))},
                files=[("sample",("旧案.docx",old)),("file",("凭证.txt",b"receipt"))])
        self.assertEqual(response.status_code,200,response.text[:120])
        self.key=response.json()["id"]
        data=self.tool_result()
        work=Path(self.server.start_params["cwd"])
        self.assertIn(dict(type="skill",name="匿名写作",path=str(skill_path)),self.server.params["input"])
        self.assertEqual((work/data["pleadings"]["items"][0]["sample_copy"]).read_bytes(),old)
        doc=Document()
        doc.sections[0].header.paragraphs[0].text="示例律所"
        doc.add_paragraph("已支付，见[[E1]]。")
        doc.save(work/"答辩.docx")
        self.assertIn("stella_preview_document", self.server.tool_names)
        with patch("backend.task_document_preview._render", return_value={}):
            self.server.tool("stella_preview_document",task_id=self.key,filename="答辩.docx")
            self.assertEqual(self.tool_result()["preview"], "structure")
        result=dict(documents=[dict(kind="response",file="答辩.docx",skill_used="匿名写作")],
            evidence=[dict(id="E1",name="付款回单",source="A1",purpose="已付款")])
        self.server.tool("stella_submit_task",task_id=self.key,result=json.dumps(result))
        self.assertEqual(self.tool_result()["state"],"done")
        self.server.complete()
        info=self.wait(lambda t:not t["running"])["draft_result"]
        args=dict(id=self.key,case_id=0,version_id=info["id"],file="二审答辩状.docx")
        r=self.client.post("/api/codex/tasks/pleading-download",headers=self.headers,json=args)
        self.assertEqual(r.status_code,200)
        final=Document(BytesIO(r.content))
        self.assertEqual(final.sections[0].header.paragraphs[0].text,"示例律所")
        self.assertIn("我方证据1",final.paragraphs[0].text)
        cross=self.client.post("/api/workbuddy/tasks/pleading-download",headers=self.headers,json=args)
        self.assertNotEqual(cross.status_code,200)

    def test_native_pleading_case_autosave_python38(self):
        from pathlib import PurePath
        from backend import case_automation
        from tests.test_pleadings import sample
        self.grant(cases=True)
        self.headers.update({"X-Stella-Codex-Mode":"native", "X-Stella-Materials":"originals-v1",
                             "X-Stella-Retention":"always"})
        db, root = self.fixture.get_db, self.fixture.runtime.resolve()
        with db() as conn:
            conn.execute("CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT)")
        case_automation.ensure_case_automation_schema(db)
        case_automation.bind_case_folder(db, 1, str(root), root, root.stat())
        self.key = ""
        ctx = self.post("pleading-context", case_id=1)
        opts = dict(items=[dict(kind="defence")], identity="示例被告", stage="一审",
                    binding=ctx["binding"], output=ctx["output"], autosave=True)
        self.start(case_id=1, options=json.dumps(dict(pleadings=opts)))
        work = Path(self.server.start_params["cwd"])
        (work / "答辩.docx").write_bytes(sample("示例答辩意见。"))
        result = dict(documents=[dict(kind="defence", file="答辩.docx")])
        # Python 3.8 has relative_to only. On 3.12 its implementation calls is_relative_to
        # internally, so delegate to an unpatched PurePath for that operation.
        def relative_to(path, *args, **kwargs):
            return Path(PurePath(path).relative_to(*args, **kwargs))

        with patch.object(Path, "relative_to", relative_to), \
                patch.object(Path, "is_relative_to", create=True, side_effect=AttributeError):
            self.server.tool("stella_submit_task", task_id=self.key, result=json.dumps(result))
            task = self.wait(lambda t: t["state"] in ("failed", "done"))
            self.assertEqual(task["state"], "done", task.get("result"))
            self.assertEqual(self.tool_result()["state"], "done")
            self.server.complete()
            info = self.wait(lambda t: not t["running"])["draft_result"]
            self.assertTrue(info["saved"], info.get("save_error"))
            name = info["documents"]["defence"]["file"]
            args = dict(case_id=1, version_id=info["id"])
            self.assertEqual(self.post("pleading-load", **args)["destination"], info["destination"])
            download = self.client.post("/api/codex/tasks/pleading-download", headers=self.headers,
                                        json=dict(args, file=name))
            self.assertEqual(download.status_code, 200)
            self.assertEqual(download.content, (root / info["destination"] / name).read_bytes())
        self.grant(cases=True, knowledge=True)
        row, = self.post("history", case_id=1, omit_active=True)["items"]
        self.key = row["id"]
        copy = self.post("saved")
        self.assertEqual(copy["draft_version"], args)
        self.assertNotIn(str(work), str(copy))
        self.assertIsNone(copy["expires"])
        self.key = ""
        self.assertEqual(self.post("pleading-load", **copy["draft_version"])["id"], info["id"])

    def test_native_pdf_split_whole_bundle(self):
        from tests.test_workbuddy_tasks import scanned_bundle
        self.grant()
        self.headers["X-Stella-Codex-Mode"] = "native"
        path = self.fixture.runtime / "整卷.pdf"
        scanned_bundle(path, repeats=40)
        self.key = ""
        with patch("backend.task_pdf_split.platform_files.run") as picker:
            picker.return_value.returncode = 0
            picker.return_value.stdout = str(path)
            choice = self.post("pdf-select")
        first = self.start("pdf_split",options=json.dumps(choice))
        self.assertNotIn(str(path.parent.resolve()),str(first))
        self.assertIsNone(first["next_page"])
        self.assertEqual(first["pdf_pages"],120)
        copy = Path(self.server.start_params["cwd"]) / first["workspace_file"]
        self.assertEqual(copy.read_bytes(),path.read_bytes())
        self.server.tool("stella_submit_task",task_id=self.key,result=json.dumps([
            dict(start=1,end=30,title="合同"),dict(start=31,end=120,title="凭证")]))
        self.assertEqual(self.tool_result()["state"],"done")
        self.server.complete()
        self.assertIn("120 页",self.wait(lambda t:not t["running"])["result"])

    def test_isolated_pdf_split(self):
        from tests.test_workbuddy_tasks import scanned_bundle
        self.grant()
        path = self.fixture.runtime / "合集.pdf"
        scanned_bundle(path, repeats=40)
        self.key = ""
        with patch("backend.task_pdf_split.platform_files.run") as picker:
            picker.return_value.returncode = 0
            picker.return_value.stdout = str(path)
            choice = self.post("pdf-select")
        self.server.skip_read = True
        response = self.client.post("/api/codex/tasks", headers=self.headers,
                                    data={"kind":"pdf_split","options":json.dumps(choice)})
        self.assertEqual(response.status_code, 200, response.text)
        self.key = response.json()["id"]
        self.wait(lambda t: self.server.turn == 1 and "正在核对扫描合集" in t["phase"], timeout=20)
        batch = self.server.params["input"]
        self.assertEqual(sum(part["type"]=="image" for part in batch), 30)
        self.assertNotIn(str(path.parent),str(batch))
        self.assertNotIn("workspace_file",str(batch))
        labels = [json.loads(part["text"]) for part in batch[2:] if part["type"]=="text"]
        self.assertEqual([(l["source_page"],l["sheet_end"]) for l in labels],[(i,i+3) for i in range(1,121,4)])
        self.assertIn("物理页号", self.server.prompt)
        self.server.tool("stella_read_task",task_id=self.key,page=119,view="image")
        reply = self.server.responses.get(timeout=3)["contentItems"]
        self.assertEqual(json.loads(reply[0]["text"])["source_page"],119)
        self.assertEqual(reply[1]["type"],"inputImage")
        self.server.tool("stella_submit_task",task_id=self.key,result=json.dumps([
            dict(start=1,end=2,title="合同"),dict(start=3,end=120,title="凭证")]))
        self.assertEqual(self.tool_result()["state"],"done")
        self.server.complete()
        self.assertIn("01 合同",self.wait(lambda t:not t["running"])["result"])
        self.assertTrue((path.parent/"合集（拆分）"/"02 凭证.pdf").is_file())

    def test_isolated_pdf_split_automatic_continuation(self):
        from tests.test_workbuddy_tasks import scanned_bundle
        self.grant()
        path = self.fixture.runtime / "自动续传.pdf"
        scanned_bundle(path, repeats=3)
        self.key = ""
        with patch("backend.task_pdf_split.platform_files.run") as picker:
            picker.return_value.returncode = 0
            picker.return_value.stdout = str(path)
            choice = self.post("pdf-select")
        self.server.skip_read = True
        with patch("backend.codex_tasks._FILING_IMAGE_LIMIT",1):
            response = self.client.post("/api/codex/tasks", headers=self.headers,
                                        data={"kind":"pdf_split","options":json.dumps(choice)})
            self.assertEqual(response.status_code,200,response.text)
            self.key = response.json()["id"]
            for turn,end in enumerate((4,8,9),1):
                self.wait(lambda t: self.server.turn==turn and t["pdf_read"]==end)
                if turn==1:
                    self.server.tool("stella_submit_task",task_id=self.key,result="[]")
                    self.assertIn("后续",self.tool_result(False))
                if turn<3:
                    self.server.complete()
            self.server.tool("stella_submit_task",task_id=self.key,result=json.dumps([
                dict(start=1,end=8,title="合同"),dict(start=9,end=9,title="凭证")]))
            self.assertEqual(self.tool_result()["state"],"done")
            self.server.complete()
            self.wait(lambda t:not t["running"])
            self.assertTrue((path.parent/"自动续传（拆分）"/"02 凭证.pdf").is_file())

    def test_public_tool_activity_and_message_phases(self):
        self.grant()
        self.headers["X-Stella-Codex-Mode"] = "native"
        self.headers["X-Stella-Retention"] = "always"
        self.start()
        first = self.post("details")
        read = first["chat"][-1]
        self.assertEqual((read["kind"], read["outcome"]), ("stella", "completed"))
        self.assertGreaterEqual(read["duration_ms"], 0)
        self.assertNotEqual(first["phase"], read["text"])
        self.server.emit("item/started", item=dict(type="agentMessage", id="a", phase="commentary"))
        self.server.emit("item/agentMessage/delta", itemId="a", delta="正在核对")
        command = dict(type="commandExecution", id="private-id", command="private-command")
        search = dict(type="webSearch", id="b", query="private-query")
        self.server.emit("item/started", item=command)
        self.server.emit("item/started", item=search, startedAtMs=1000)
        running = self.wait(lambda t:t["phase"]=="检索网页")
        self.assertEqual(running["chat"][-3], dict(who="codex", text="正在核对", phase="commentary"))
        self.assertEqual([row["outcome"] for row in running["chat"][-2:]], ["running", "running"])
        self.server.emit("item/completed", item=search, completedAtMs=1200)
        active = self.wait(lambda t:t["phase"]=="执行终端命令")
        self.assertGreater(active["revision"], running["revision"])
        self.assertEqual(active["chat"][-1], dict(who="status", text="检索网页", kind="webSearch",
                                                  outcome="completed", duration_ms=200))
        self.server.emit("item/completed", item=dict(command, status="failed", durationMs=75,
                                                     aggregatedOutput="private-output"))
        self.server.emit("item/started", item=dict(type="mcpToolCall", id="c", arguments="private-arguments"))
        self.server.emit("item/completed", item=dict(type="reasoning", id="d", text="private-reasoning"))
        self.server.emit("item/completed", item=dict(type="agentMessage", id="e", phase="final_answer", text="核对完成"))
        self.server.complete()
        chat = self.wait(lambda t:not t["running"])["chat"]
        self.assertNotIn("private-", str(chat))
        self.assertEqual(chat[-4], dict(who="status", text="执行终端命令", kind="commandExecution",
                                        outcome="failed", duration_ms=75))
        self.assertNotIn("outcome", chat[-2])  # No matching MCP completion.
        self.assertEqual(chat[-1], dict(who="codex", text="核对完成", phase="final_answer"))
        self.key = first["snapshot_id"]
        self.assertNotIn("process", self.post("saved"))
        saved = self.post("saved", process=True)
        self.assertEqual(saved["chat"], [chat[-5], chat[-1]])
        self.assertEqual(saved["process"], [
            dict(position=1, kind="commandExecution", text="执行终端命令", outcome="failed", duration_ms=75),
            dict(position=1, kind="webSearch", text="检索网页", outcome="completed", duration_ms=200),
            dict(position=1, kind="mcpToolCall", text="调用插件或 MCP"),
        ])
        self.assertNotIn("private-", str(saved))
        self.assertFalse(self.post("history", query="commandExecution")["items"])

    def test_local_process_snapshot_has_only_bounded_native_metadata(self):
        from backend.task_results import snapshot

        task = dict(kind="custom", title="", created_at="", request="", names=[], result="", case=None, agent="codex")
        step = dict(who="status", text="private-command", kind="fileChange", arguments="private-arguments")
        task["chat"] = [dict(step, outcome="completed", duration_ms=i) for i in range(64)] + [
            dict(who="user", text="再查一次"), dict(step, outcome="running", duration_ms=True),
            dict(step, outcome="interrupted", duration_ms=-1), dict(step, kind="stella", result_ready=True),
            dict(step, outcome="declined", duration_ms=10**15), dict(step, kind="private-tool")]
        saved = snapshot(task)
        self.assertEqual(saved["result_position"], 1)
        self.assertEqual(saved["chat"], [dict(who="user", text="再查一次")])
        self.assertNotIn("private-", str(saved))
        self.assertEqual(len(saved["process"]), 64)
        self.assertEqual(saved["process"][0], dict(position=0, kind="fileChange", outcome="completed", duration_ms=3))
        self.assertEqual(saved["process"][-3:], [
            dict(position=1, kind="fileChange"), dict(position=1, kind="fileChange", outcome="interrupted"),
            dict(position=1, kind="fileChange", outcome="declined", after_result=True)])
        self.assertNotIn("process", snapshot(dict(task, agent="kimi")))

    def test_command_summaries_use_action_types_without_paths_or_arguments(self):
        self.grant()
        self.headers.update({"X-Stella-Codex-Mode":"native","X-Stella-Retention":"always"})
        self.start()
        for i, types in enumerate([["read"], ["listFiles"], ["search", "search"], ["read", "unknown"]]):
            actions = [dict(type=t, command="private-command", query="private-query", path="private-path") for t in types]
            cmd = dict(type="commandExecution", id=str(i), commandActions=actions)
            self.server.emit("item/started", item=cmd)
            self.server.emit("item/completed", item=dict(cmd,status="completed"))
        self.server.emit("item/completed", item=dict(type="agentMessage", id="answer", text="已核对"))
        self.server.complete()
        live = self.wait(lambda t:not t["running"])
        self.key = live["snapshot_id"]
        saved = self.post("saved", process=True)
        for steps in (live["chat"][1:-1], saved["process"]):
            self.assertEqual([s["text"] for s in steps], ["读取文件","列出目录","搜索文件","执行终端命令"])
            self.assertNotIn("private-", str(steps))
        for headers in ({"Origin":self.fixture.origin}, {**self.headers, "Sec-Fetch-Site":"cross-site"}):
            response = self.client.post("/api/codex/tasks/saved",headers=headers,json={"id":self.key,"process":True})
            self.assertEqual(response.status_code, 403)

    def test_result_position_survives_followups_and_progress_eviction(self):
        self.grant()
        self.headers["X-Stella-Codex-Mode"] = "native"
        self.start()
        self.server.tool("stella_submit_task", task_id=self.key, result="已交付正文")
        self.tool_result()
        self.server.complete()
        initial = self.wait(lambda t:not t["running"])["chat"][-1]
        self.assertTrue(initial["result_ready"])
        self.server.hold_reply = True
        self.post("reply", text="请核对")
        self.wait(lambda t:self.server.turn == 2)
        self.server.emit("item/started", item=dict(type="webSearch", id="old"))
        for i in range(72):
            self.server.emit("turn/plan/updated", plan=[dict(step=str(i), status="inProgress")])
        self.server.emit("item/completed", item=dict(type="webSearch", id="old"))
        self.server.emit("item/completed", item=dict(type="agentMessage", id="checking",
                                                     phase="commentary", text="正在复核"))
        self.server.tool("stella_submit_task", task_id=self.key, result="重复提交")
        self.tool_result()
        self.server.complete()
        task = self.wait(lambda t:not t["running"])
        self.assertEqual(task["result"], "已交付正文")
        self.assertEqual(sum(m["who"] == "status" for m in task["chat"]), 64)
        self.assertNotIn("webSearch", str(task["chat"]))
        self.assertEqual([m for m in task["chat"] if m.get("result_ready")], [initial])
        self.assertEqual(task["chat"][:2], [initial, dict(who="user", text="请核对")])
        key = self.post("save", revision=task["revision"], keep="7")["id"]
        saved = self.client.post("/api/codex/tasks/saved", headers=self.headers, json={"id":key}).json()
        self.assertEqual(saved["result_position"], 0)
        self.assertEqual(saved["chat"], [dict(who="user", text="请核对"),
                                         dict(who="codex", text="正在复核", phase="commentary")])

    def test_preview_substitutes_for_local_command_without_shell_grant(self):
        from docx import Document
        self.grant()
        self.headers["X-Stella-Codex-Mode"] = "native"
        self.start()
        work = Path(self.server.start_params["cwd"])
        self.assertIn("stella_preview_document", self.server.start_params["developerInstructions"])
        doc = Document()
        doc.add_paragraph("匿名文书")
        doc.save(work/"二审答辩状.docx")
        raw = 'qlmanage -p -o "$PWD" 二审答辩状.docx'
        request = dict(command=f"/bin/zsh -lc '{raw}'", cwd=str(work), itemId="local",
                       environmentId="local", reason="生成本地预览，核对分页",
                       commandActions=[dict(type="unknown",command=raw)],
                       proposedExecpolicyAmendment=["/bin/zsh", "-lc", raw], availableDecisions=["accept","decline"])
        self.server.emit("item/started", item=dict(id="local", type="commandExecution"))
        with patch("backend.task_document_preview._render", return_value=dict(
                preview="thumbnail", note="仅首页", image_jpeg="YWJj")) as render:
            self.server.emit("item/commandExecution/requestApproval","local-check",**request)
            self.assertEqual(self.server.responses.get(timeout=3), {"decision":"decline"})
            self.server.emit("item/completed", item=dict(id="local", type="commandExecution", status="declined"))
            self.assertEqual(render.call_count, 1)
            self.server.tool("stella_preview_document", task_id=self.key, filename="二审答辩状.docx")
            result = self.server.responses.get(timeout=3)
            self.assertTrue(result["success"])
            self.assertEqual(result["contentItems"][1]["imageUrl"], "data:image/jpeg;base64,YWJj")
            self.assertEqual(render.call_count, 1)
        task = self.post("details")
        self.assertFalse(task.get("approval") or task.get("files_ready"))
        self.assertTrue(any("仅首页" in line["text"] for line in task["chat"]))
        self.assertNotIn("declined", str(task["chat"]))
        self.assertEqual([p.name for p in work.iterdir()], ["二审答辩状.docx"])
        self.server.tool("stella_preview_document", task_id="other", filename="二审答辩状.docx")
        self.tool_result(False)
        for change in [dict(cwd=str(work.parent)),dict(command=raw+" && echo extra"),
                       dict(kind="humanCommand"),dict(kind="writeStdin"),
                       dict(command=raw.replace("二审", "../二审")), dict(environmentId="remote"),
                       dict(command=raw.replace("二审", "$(echo extra)")),
                       dict(additionalPermissions={"fileSystem":{"write":["/other"]}}),
                       dict(networkApprovalContext={"host":"example.invalid","protocol":"https"})]:
            with self.subTest(change=change):
                self.server.emit("item/commandExecution/requestApproval","check", **{**request,**change})
                approval = self.wait(lambda t:t.get("approval"))["approval"]
                info = approval["fields"]["说明"]
                self.assertTrue(info["action"] and info["risk"] and info["refusal"])
                if "networkApprovalContext" in change:
                    self.assertIn("example.invalid",info["action"])
                if change.get("kind") == "humanCommand":
                    self.assertIn("本人",info["title"])
                if change.get("kind") == "writeStdin":
                    self.assertIn("输入",info["title"])
                if "additionalPermissions" in change:
                    self.assertIn("读写 /other",info["targets"])
                self.post("approve", key=approval["key"], allow=False)
                self.assertEqual(self.server.responses.get(timeout=2), {"decision":"decline"})

    def test_only_explained_permission_scopes_can_be_granted(self):
        from backend import codex_modes as modes
        from unittest.mock import Mock
        confirm, unsupported = Mock(), Mock()
        root = dict(access="write",path=dict(type="special",value=dict(kind="root")))
        method = "item/permissions/requestApproval"
        for permissions in [dict(network={"enabled":False}),dict(fileSystem={"entries":[dict(root,access=["read"])]}),
                            dict(fileSystem={"entries":[dict(root,path={"type":"unknown"})]}),
                            dict(fileSystem={"read":["/work"],"newAccess":["/other"]})]:
            result = modes.approval(method,dict(permissions=permissions),{},confirm,unsupported)
            self.assertEqual(result,dict(permissions={},scope="turn"))
        self.assertFalse(confirm.called)
        self.assertEqual(unsupported.call_count,4)
        perms = dict(fileSystem=dict(entries=[root],read=["/work"]),network={"enabled":False})
        self.assertEqual(modes.approval(method,dict(permissions=perms),{},confirm,unsupported),
                         dict(permissions=perms,scope="turn"))
        info = confirm.call_args.args[1]["说明"]
        self.assertEqual(info["targets"],["读取 /work","读写 整个文件系统"])
        self.assertIn("删除",info["risk"])
        self.assertNotIn("联网",info["title"])
        modes.approval("item/commandExecution/requestApproval",dict(command="python\n-V"),{},confirm,unsupported)
        info = confirm.call_args.args[1]["说明"]
        self.assertNotIn("版本",info["action"])
        self.assertEqual(info["command"],"python\n-V")
        changes = [{"path":"旧稿.docx","kind":{"type":"delete"}},
                   {"path":"初稿.docx","kind":{"type":"update","movePath":"修订稿.docx"}}]
        modes.approval("item/fileChange/requestApproval",dict(itemId="files"),{"files":changes},confirm,unsupported)
        self.assertEqual(confirm.call_args.args[1]["说明"]["targets"], ["删除 旧稿.docx","移动 初稿.docx 到 修订稿.docx"])

    def test_native_tools_approvals_and_files(self):
        self.grant()
        self.headers["X-Stella-Codex-Mode"] = "native"
        response = self.client.post("/api/codex/tasks", headers=self.headers, data={"kind":"custom","text":"WorkBuddy"},
                                    files={"file":("虚构.txt",b"demo")})
        self.key = response.json()["id"]
        result = self.tool_result()
        self.assertEqual(result["user_request"], "WorkBuddy")
        self.assertNotIn("不进行外部检索", result["instruction"])
        params = self.server.start_params
        self.assertFalse({"environments","selectedCapabilityRoots","isolatedDynamicTools","baseInstructions"} & params.keys())
        self.assertEqual(params["config"]["web_search"], "live")
        self.assertEqual(params["sandbox"], "workspace-write")
        work = Path(params["cwd"])
        self.assertEqual((work/result["workspace_files"][0]["workspace_file"]).read_bytes(), b"demo")
        self.assertEqual(self.post("details")["mode"], "native")
        for allow in (False, True):
            self.server.emit("item/commandExecution/requestApproval", "rc", command="python -V", cwd=str(work))
            approval = self.wait(lambda t:t.get("approval"))["approval"]
            self.assertIn("python -V", str(approval["fields"]))
            self.assertTrue(approval["native"])
            self.post("approve", key=approval["key"], allow=allow)
            self.assertEqual(self.server.responses.get(timeout=2), {"decision":"accept" if allow else "decline"})
            self.post("approve", 409, key=approval["key"], allow=True)
        self.server.emit("item/permissions/requestApproval","rp", permissions={"network":{"enabled":True}})
        approval = self.wait(lambda t:t.get("approval"))["approval"]
        self.assertIn("本轮", approval["fields"]["说明"]["scope"])
        self.assertIn("联网", approval["fields"]["说明"]["risk"])
        self.post("approve", key=approval["key"], allow=False)
        self.assertEqual(self.server.responses.get(timeout=2), {"permissions":{}, "scope":"turn"})
        self.server.emit("mcpServer/elicitation/request","rm", mode="form",serverName="test",message="继续？",
                         requestedSchema={"type":"object","properties":{}})
        approval = self.wait(lambda t:t.get("approval"))["approval"]
        self.assertIn("test", approval["fields"]["说明"]["action"])
        self.assertEqual("继续？", approval["fields"]["说明"]["plugin"])
        self.post("approve", key=approval["key"], allow=True)
        self.assertEqual(self.server.responses.get(timeout=2), {"action":"accept","content":{}})
        self.server.emit("mcpServer/elicitation/request","reject", mode="url", serverName="test", url="https://example.invalid")
        self.assertEqual(self.server.responses.get(timeout=2), {"action":"decline","content":None})
        self.assertIn("未自动授权", str(self.post("details")["chat"]))
        self.server.emit("item/started",item={"type":"fileChange","id":"change","changes":[{"path":"draft","diff":"test"}]})
        self.server.emit("item/fileChange/requestApproval","file",itemId="change")
        approval = self.wait(lambda t:t.get("approval"))["approval"]
        self.assertEqual(["更改 draft"], approval["fields"]["说明"]["targets"])
        self.assertIn("draft", str(approval))
        self.assertNotIn("draft", str(self.post("details")["chat"]))
        self.post("approve",key=approval["key"],allow=False)
        self.assertEqual(self.server.responses.get(timeout=2), {"decision":"decline"})
        self.server.emit("item/completed", item=dict(type="fileChange", id="change", status="declined"))
        self.wait(lambda t:t["chat"][-1].get("outcome")=="declined")
        (work/"结果.xlsx").write_bytes(b"fixture")
        import os
        if os.name != "nt":
            (work/"alias.xlsx").symlink_to(work/"结果.xlsx")
            self.server.tool("stella_return_files",task_id=self.key,files=["alias.xlsx"])
            self.tool_result(False)
            os.link(work/"结果.xlsx",work/"linked.xlsx")
            self.server.tool("stella_return_files",task_id=self.key,files=["linked.xlsx"])
            self.tool_result(False)
            (work/"linked.xlsx").unlink()
        for name in ("../结果.xlsx", "missing.pdf", "test.exe", result["workspace_files"][0]["workspace_file"]):
            self.server.tool("stella_return_files",task_id=self.key,files=[name])
            self.tool_result(False)
        self.server.tool("stella_return_files", task_id=self.key, files=["结果.xlsx"])
        self.assertEqual(self.tool_result()["files_ready"], ["结果.xlsx"])
        (work/"结果.xlsx").write_bytes(b"changed")
        download = self.client.post("/api/codex/tasks/download", headers=self.headers, json={"id":self.key,"filename":"结果.xlsx"})
        self.assertEqual(download.content, b"fixture")
        self.assertEqual(download.headers["cache-control"], "no-store")
        self.post("reply", text="请更新表格")
        self.server.tool("stella_return_files", task_id=self.key, files=["结果.xlsx"])
        self.assertEqual(self.tool_result()["files_ready"], ["结果.xlsx"])
        # Returning different bytes under the same name in a single answer
        # must not silently replace the download. A retry is not a new version.
        for content in (b"verified", b"verified"):
            (work/"结果.xlsx").write_bytes(content)
            self.server.tool("stella_return_files", task_id=self.key, files=["结果.xlsx"])
            self.assertEqual(self.tool_result()["files_ready"], ["结果.xlsx"])
        versions = self.post("details")["file_versions"]
        self.assertEqual(len(versions), 3)
        self.assertEqual(versions, [dict(turn=i,filename="结果.xlsx",file_version=v) for i,v in ((0,1),(1,1),(1,2))])
        with patch("backend.workbuddy_connector.MAX_UPLOAD", 24):
            (work/"结果.xlsx").write_bytes(b"over limit")
            self.server.tool("stella_return_files", task_id=self.key, files=["结果.xlsx"])
            self.tool_result(False)
        self.assertEqual(self.post("details")["file_versions"], versions)
        for entry, expected in zip(versions, (b"fixture", b"changed", b"verified")):
            download = self.client.post("/api/codex/tasks/download", headers=self.headers, json={"id":self.key, **entry})
            self.assertEqual(download.content, expected)
        for extra in ({}, {"turn":1}):
            download = self.client.post("/api/codex/tasks/download", headers=self.headers,
                                        json={"id":self.key,"filename":"结果.xlsx",**extra})
            self.assertEqual(download.content,b"verified")
        for invalid in (0, 2, True, "1", None):
            self.post("download", 404, filename="结果.xlsx", turn=0, file_version=invalid)
        self.post("download", 404, filename="结果.xlsx", file_version=1)
        self.post("download", 404, filename="结果.xlsx", turn=2)
        self.server.emit("item/started", item=dict(type="webSearch", id="cancel"))
        self.wait(lambda t:t["phase"]=="检索网页")
        self.assertEqual(self.post("interrupt")["chat"][-2]["outcome"], "interrupted")
        self.assertFalse(work.exists())
        self.post("download", 404, filename="结果.xlsx")

    @unittest.skipUnless(Path("/usr/bin/textutil").is_file(), "macOS Word fixture")
    def test_full_drafting_with_legacy_word_sample_and_local_project(self):
        import subprocess
        from docx import Document
        from backend.task_local_folders import scan
        self.grant()
        self.key = ""
        self.headers.update({"X-Stella-Codex-Mode":"full", "X-Stella-Materials":"originals-v1"})
        root = self.fixture.runtime / "本次材料"
        (root / "凭证").mkdir(parents=True)
        (root / "凭证/收据.txt").write_text("已收款。",encoding="utf8")
        with patch("backend.task_local_folders.choose",return_value=scan(root)):
            chosen = self.post("folder-select")
        old = subprocess.check_output(["/usr/bin/textutil","-format","txt","-convert","doc","-stdin","-stdout"],
                                      input="民事起诉状\n原告：示例旧案公司\n请求支付款项。\n事实与理由\n已于当日签订合同。".encode())
        options = dict(local_folders=[dict(selection=chosen["selection"])],
                       pleadings=dict(items=[dict(kind="complaint",sample=0)]))
        data = dict(kind="custom",text="起草本案诉状",options=json.dumps(options))
        files = [("sample",("民事起诉状（匿名定稿）.doc",old))]
        url = "/api/codex/tasks"
        self.assertEqual(self.client.post(url,headers=self.headers,data=data,files=files).status_code,409)
        ticket = self.post("full-access",**data,confirmed=True,names=[files[0][1][0]])
        headers = {**self.headers, "X-Stella-Confirmation":ticket["confirmation"]}
        started = self.client.post(url,headers=headers,data=data,files=files)
        self.assertEqual(started.status_code,200,started.text[:150])
        self.key = started.json()["id"]
        job = self.tool_result()
        self.assertEqual(job["case_materials"]["items"][0]["filename"],"本次材料/凭证/收据.txt")
        work=Path(self.server.start_params["cwd"])
        copy=work / job["pleadings"]["items"][0]["sample_copy"]
        self.assertEqual(copy.suffix,".docx")
        self.assertIn("示例旧案公司","".join(p.text for p in Document(copy).paragraphs))
        self.server.tool("stella_read_case_material",task_id=self.key,action="workspace",file_id=1)
        self.assertEqual((work/self.tool_result()["workspace_file"]).read_text(encoding="utf8"),"已收款。")
        self.post("interrupt")
        self.assertFalse(copy.exists())

    def test_full_requires_fresh_confirmation_and_checks_server(self):
        self.grant()
        self.key = ""
        data = {"kind":"custom", "text":"虚构任务内容"}
        def submit(mode, confirmation=""):
            return self.client.post("/api/codex/tasks", data=data, headers={**self.headers,
                "X-Stella-Codex-Mode":mode,"X-Stella-Confirmation":confirmation})
        self.assertEqual(submit("other").status_code, 422)
        self.assertEqual(submit("full").status_code, 409)
        self.post("full-access", 422, **data)
        wrong = self.post("full-access",kind="custom",text="其他任务",confirmed=True)
        self.assertEqual(submit("full", wrong["confirmation"]).status_code, 409)
        ticket = self.post("full-access",**data,confirmed=True)["confirmation"]
        self.key = submit("full",ticket).json()["id"]
        self.tool_result()
        self.assertEqual(self.server.start_params["sandbox"],"danger-full-access")
        self.assertEqual(self.post("details")["mode"], "full")
        self.assertEqual(submit("full",ticket).status_code, 409)
        self.post("interrupt")
        self.server.mismatch = True
        self.key = submit("native").json()["id"]
        self.assertIn("未确认", self.wait(lambda t:t["state"]=="failed")["result"])
        self.assertEqual(self.server.turn, 1)

    def test_native_cancel_during_turn_start(self):
        import threading
        self.grant()
        entered, resume, interrupted = threading.Event(), threading.Event(), threading.Event()
        original = self.server.call
        def blocking(method, params, timeout=None):
            if method == "turn/start":
                entered.set()
                resume.wait(4)
                return {"turn":{"id":"delayed"}}
            if method == "turn/interrupt" and params.get("turnId") == "delayed":
                interrupted.set()
                return {}
            return original(method,params,timeout)
        self.server.call = blocking
        self.addCleanup(resume.set)
        response = self.client.post("/api/codex/tasks", headers={**self.headers,"X-Stella-Codex-Mode":"native"},
                                    data={"kind":"custom","text":"匿名任务"})
        self.key = response.json()["id"]
        self.assertTrue(entered.wait(2))
        self.post("interrupt")
        resume.set()
        self.assertTrue(interrupted.wait(2))
        self.assertEqual(self.post("details")["state"],"cancelled")

    def test_native_study_and_isolated_default(self):
        self.grant()
        options = json.dumps(dict(sources=["publicweb","database"], format="标准版"))
        data = dict(kind="study",options=options,text="虚构任务内容")
        self.assertEqual(self.client.post("/api/codex/tasks", data=data, headers=self.headers).status_code,422)
        self.start()
        self.assertEqual(self.post("details")["mode"],"isolated")
        self.assertNotIn("stella_return_files", self.server.tool_names)
        self.assertNotIn("stella_preview_document", self.server.tool_names)
        self.post("interrupt")
        self.headers["X-Stella-Codex-Mode"]="native"
        response=self.start(**data)
        self.assertNotIn("WorkBuddy",str(response["study"]))
        self.assertIn("Codex",response["study"]["rules"])
        self.post("interrupt")

    def test_local_preview_does_not_start_a_turn_or_return_article_bodies(self):
        self.grant(schedule=True, cases=True, article_details=True)
        self.key = None
        with self.fixture.get_db() as db:
            db.execute("UPDATE case_manager_hearings SET hearing_at=date('now','localtime')")
            db.execute("UPDATE case_manager_todos SET remind_at=date('now','localtime')")
            db.executemany("INSERT INTO articles(id,title,created_at) VALUES(?,?,?)",
                           [(i, "第%d篇" % i, "2100-01-0%d" % i) for i in range(1,5)])
        calls = list(self.server.calls)
        today = self.post("preview",kind="today")
        self.assertEqual(len(today["items"]), 4)
        self.assertIn("示例合同争议",str(today))
        self.assertNotIn("已完成事项",str(today))
        self.assertNotIn("敏感备注",str(today))
        first = self.post("preview",kind="recent")
        self.assertEqual([x["title"] for x in first["items"]], ["第4篇","第3篇","第2篇"])
        more = self.post("preview",kind="recent",offset=first["next_offset"])
        self.assertIn("测试文章", str(more))
        self.assertNotIn("全文", str(more))
        self.assertEqual(self.server.calls,calls)
        self.assertEqual(self.client.get("/api/codex/tasks", headers=self.headers).json()["items"], [])
        self.post("preview",422,kind="archive")
        self.grant()
        self.post("preview",403,kind="today")

    def test_summary_uses_only_explicitly_selected_article_text(self):
        self.grant(article_details=True)
        with self.fixture.get_db() as db:
            db.execute("INSERT INTO articles(id,title,content,created_at) VALUES(9,'新入库','不在选择范围','2100-01-01')")
        result = self.start("recent",options=json.dumps({"article_ids":[8]}))
        self.assertIn("这是全文",result["text"])
        self.assertIn("/?open_article=8",result["text"])
        self.assertNotIn("不在选择范围",str(result))
        self.assertNotIn("stella_read_records",self.server.tool_names)
        self.server.tool("stella_submit_task",task_id=self.key,result="文章摘要")
        self.tool_result()
        self.server.complete()
        self.assertEqual(self.wait(lambda t:not t["running"])["names"],["《测试文章》"])

    def test_desktop_only_explicit_grants_one_time_handoff_and_no_write(self):
        register = self.enterContext(patch("backend.codex_history.register"))
        opened = self.enterContext(patch("backend.codex_history.launch"))
        self.grant()
        self.headers["X-Stella-Retention"] = "7"
        self.headers["X-Stella-Codex-Mode"] = "native"
        self.start(case_id="1")
        self.server.emit("item/started", item=dict(type="webSearch", id="query"))
        self.server.emit("item/completed", item=dict(type="webSearch", id="query"))
        self.server.tool("stella_submit_task", task_id=self.key, result="匿名结论")
        self.tool_result()
        self.server.complete()
        task = self.wait(lambda t:not t["running"])
        saved = task["saved_id"]
        def service(operation, **kwargs):
            response = self.client.post("/api/codex/tasks/"+operation, headers=self.headers, json={"id":saved,**kwargs})
            self.assertEqual(response.status_code,200,response.text)
            return response.json()
        self.assertFalse(service("desktop",op="status")["enabled"])
        register.assert_not_called()
        self.assertTrue(self.post("desktop",op="enable")["enabled"])
        path = register.call_args.args[0]
        token = json.loads(path.read_bytes())["token"]
        def read(name, status=200, **kwargs):
            response = self.client.post("/api/codex/history-call", headers={"Authorization":"Bearer "+token},
                                        json={"name":name,"arguments":kwargs})
            self.assertEqual(response.status_code,status,response.text)
            return response.json()
        self.assertFalse(read("stella_search_results")["items"])
        read("stella_read_result",404,id=saved)
        read("stella_submit_task",422,id=saved)
        revision = service("saved")["revision"]
        self.assertEqual(service("saved", process=True)["process"][0]["kind"], "webSearch")
        service("modify",op="share",value=True,revision=revision)
        self.assertEqual(read("stella_search_results",query="示例合同")["items"][0]["id"],saved)
        self.assertFalse(read("stella_search_results",query="webSearch")["items"])
        self.assertNotIn("webSearch", str(read("stella_read_result",id=saved)))
        self.assertIn("匿名结论",read("stella_read_result",id=saved)["text"])
        self.server.email="someone_else@example.invalid"
        read("stella_read_result",403,id=saved)
        self.server.email="example@example.invalid"
        service("modify",op="share",value=False)
        read("stella_read_result",404,id=saved)
        body = {"id":saved,"archived":True,"revision":revision,"parts":["result"]}
        response = self.client.post("/api/codex/tasks",headers=self.headers,
                                    data={"kind":"handoff","text":json.dumps(body)},
                                    files={"file":("新材料.txt","指定补充正文".encode())})
        self.assertEqual(response.status_code,200,response.text)
        key, = opened.call_args.args
        self.assertRegex(key,r"^[a-f0-9]{32}$")
        first = read("stella_take_handoff",key=key)
        self.assertIn("匿名结论", first["text"])
        self.assertNotIn("虚构任务内容", first["text"])
        self.assertIn("指定补充正文",read("stella_take_handoff",key=key,page=first["next_page"])["text"])
        read("stella_take_handoff",404,key=key)
        response = self.client.post("/api/codex/tasks", headers={**self.headers,"X-Stella-Materials":"originals-v1"},
                                    data={"kind":"handoff","text":json.dumps(dict(body,parts=[]))},
                                    files={"file":("新材料.txt","完整附件".encode())})
        self.assertEqual(response.status_code,200,response.text)
        key, = opened.call_args.args
        file = Path(read("stella_take_handoff",key=key)["workspace_files"][0]["workspace_file"])
        self.assertEqual(file.read_text(),"完整附件")
        read("stella_take_handoff",404,key=key)
        service("modify",op="share",value=True,revision=revision)
        self.post("reply",text="这段补充未经授权")
        self.wait(lambda t:not t["running"])
        read("stella_read_result",404,id=saved)
        stale = self.client.post("/api/codex/tasks/modify",headers=self.headers,
            json=dict(id=saved, op="share", value=True, revision=revision))
        self.assertEqual(stale.status_code,409)
        stale = self.client.post("/api/codex/tasks",headers=self.headers,data={"kind":"handoff","text":json.dumps(body)})
        self.assertEqual(stale.status_code,409)
        self.assertFalse(self.post("desktop",op="disable")["enabled"])
        read("stella_search_results",403)
        self.assertFalse(path.exists())
        self.assertFalse(file.exists())
        self.assertIn("这段补充未经授权", str(service("saved")["chat"]))

    def test_supplement_material_during_and_after_turn(self):
        self.grant()
        self.start()
        def upload(task, title):
            response = self.client.post("/api/codex/tasks",headers=self.headers,
                data={"kind":"supplement","text":json.dumps(dict(id=self.key,text="核对补充材料",revision=task["revision"]))},
                files={"file":(title,"补交凭证内容".encode())})
            self.assertEqual(response.status_code,200,response.text)
        upload(self.wait(lambda t:t["state"]=="reading"),"补充一.txt")
        self.server.tool("stella_read_task", task_id=self.key, page=2)
        self.assertEqual(self.tool_result()["text"], "补交凭证内容")
        self.assertIn("turn/steer",self.server.calls)
        self.server.tool("stella_submit_task",task_id=self.key,result="完成任务")
        self.tool_result()
        self.server.complete()
        upload(self.wait(lambda t:not t["running"]),"补充二.txt")
        task = self.wait(lambda t:not t["running"])
        self.assertEqual(task["names"],["补充一.txt","补充二.txt"])
        self.assertNotIn("补交凭证内容", str(self.server.params["input"]))
        self.assertIn("stella_read_task", str(self.server.params["input"]))
        self.assertNotIn("补交凭证内容",str(task["chat"]))

    def test_deadline_activity_lists_exact_matches_and_only_live_task_returns_text(self):
        with self.fixture.get_db() as db:
            db.executescript("""
                ALTER TABLE case_manager_todos ADD COLUMN completed_at TEXT;
                UPDATE case_manager_todos SET completed_at='2099-12-11' WHERE status='completed';
                CREATE TABLE case_manager_preservations(id,case_id,title,preservation_type,asset_content,
                    start_at,period_years,notes,deadline_at);
                INSERT INTO case_manager_preservations VALUES(1,1,'核对续保','查封','私密财产',NULL,3,'备注','2099-12-20');
                CREATE TABLE case_manager_appeals(id,case_id,title,appeal_type,case_no,court,start_at,
                    period_days,notes,deadline_at);
                INSERT INTO case_manager_appeals VALUES(1,1,'上诉事项','上诉','示例02号','样例法院',NULL,15,'备注','2099-12-21');
            """)
        self.grant(deadlines=True)
        self.start("deadlines")
        for kind in ("preservation_deadlines", "appeal_deadlines", "completed_todos"):
            self.server.tool("stella_read_records", type=kind)
            self.assertEqual(len(self.tool_result()["items"]), 1)
        self.server.tool("stella_submit_task", task_id=self.key, result="核对结论")
        self.assertEqual(self.tool_result()["state"], "done")
        path = "/api/codex/activity"
        match, = self.post("search", query="虚构任务 核对结论")["items"]
        self.assertEqual(match["id"], self.key)
        self.assertNotIn("request", match)
        self.assertNotIn("result", match)
        self.assertFalse(self.client.post("/api/workbuddy/tasks/search", headers=self.headers,
                                         json={"query": "核对结论"}).json()["items"])
        row, = self.client.get(path + "?category=schedule").json()["items"]
        self.assertEqual(len(row["steps"]), 5)
        for step, match in zip(row["steps"][1:4], ["核对续保", "示例02号", "已完成事项"]):
            line, = step["lines"]
            self.assertIn(match, line)
            self.assertIn("示例合同争议", line)
            self.assertIn("2099-12-", line)
        for private in ("私密财产", "备注", "虚构任务内容", "核对结论", self.key):
            self.assertNotIn(private, str(row))
        self.assertEqual(self.client.post(path + "/search", headers=self.headers,
                         json={"query":"示例02号 续保"}).json()["items"], [row])
        self.assertEqual(self.client.post(path + "/search", headers=self.headers,
                         json={"case_id":1, "category":"schedule"}).json()["items"], [row])
        self.assertEqual(self.client.post(path + "/search", headers=self.headers,
                         json={"case_id":3, "query":"续保"}).json()["items"], [])
        event = row["id"]
        self.assertEqual(self.post("activity", activity_id=event)["result"], "核对结论")
        self.post("activity", status=404, activity_id=9999)
        self.client.delete("/api/codex/settings", headers=self.headers)
        self.post("activity", status=403, activity_id=event)
        self.assertFalse(self.post("search", query="核对结论")["items"])
        self.assertIn("核对续保", self.client.get(path).text)

    def test_history_binds_only_resumable_tasks_and_searches_followups_without_tool_status(self):
        self.grant()
        self.start()
        self.server.tool("stella_submit_task", task_id=self.key, result="已核实付款")
        self.tool_result()
        self.server.complete()
        task = self.wait(lambda t: not t["running"])
        saved_id = self.post("save", keep="7", revision=task["revision"])["id"]
        self.server.hold_reply = True
        self.post("reply", text="再看（2099）示例A号")
        self.wait(lambda t: self.server.turn == 2)
        self.server.emit("turn/plan/updated", plan=[dict(step="仅供进度展示", status="inProgress")])
        self.server.emit("item/completed", item=dict(type="agentMessage", id="answer",
                                                     phase="final_answer", text="复核无误B"))
        self.wait(lambda t: "复核无误B" in str(t["chat"]))
        query = "虚构任务 已核实 (2099)示例a号 复核无误b"
        live, = self.post("search", query=query)["items"]
        self.assertIs(live["can_continue"], False)
        self.assertNotIn("live_id", self.post("history")["items"][0])
        self.assertFalse(self.post("search", query="仅供进度展示")["items"])
        self.assertFalse(self.post("history", omit_active=True)["items"])
        self.server.complete()
        self.wait(lambda t: not t["running"])
        live, = self.post("search", query=query)["items"]
        self.assertIs(live["can_continue"], True)
        for private in ("brief", "chat", "result", "thread", "approval"):
            self.assertNotIn(private, live)
        item, = self.post("history", query=query)["items"]
        self.assertEqual(item["id"], saved_id)
        self.assertEqual(item["live_id"], self.key)
        self.assertIs(item["has_chat"], True)
        self.assertNotIn("chat", item)
        self.assertFalse(self.post("history", query="仅供进度展示")["items"])
        long_query = "虚构 任务 已 核 实 付款 再 看 (2099) 示例a 号 复核 "
        for operation in ("search", "history"):
            self.assertTrue(self.post(operation, query=long_query + "无误B")["items"])
            self.assertFalse(self.post(operation, query=long_query + "未出现")["items"])
        self.assertFalse(self.post("history", query=query, omit_active=True)["items"])
        self.key = saved_id
        saved = self.post("saved")
        self.assertEqual(saved["live_id"], live["id"])
        self.assertIs(saved["has_chat"], True)
        self.grant(knowledge=True)
        restored, = self.post("history", query=query, omit_active=True)["items"]
        self.assertEqual(restored["id"], saved_id)
        self.assertNotIn("live_id", restored)
        self.assertNotIn("live_id", self.post("saved"))
        self.assertFalse(self.post("search", query=query)["items"])

    def test_continue_saved_in_live_and_expired_threads(self):
        self.grant(knowledge=True, create_case=True)
        self.headers["X-Stella-Codex-Mode"] = "native"
        self.start()
        original, thread = self.key, self.server.thread
        self.server.emit("item/completed", item=dict(type="agentMessage", id="step",
                         phase="commentary", text="仅供本机查看的进度"))
        self.server.tool("stella_submit_task", task_id=original, result="原始结论")
        self.tool_result()
        self.server.complete()
        done = self.wait(lambda t: not t["running"])
        key = self.post("save", keep="7", star=True, revision=done["revision"])["id"]
        saved = self.post("saved", id=key)
        self.assertEqual(saved["live_mode"], "native")
        request = dict(id=key, revision=saved["revision"], text="请解释结论")
        self.post("continue", 409, **request)
        self.post("continue", 409, live_id="other", **request)
        same = self.post("continue", live_id=original, **request)
        self.assertEqual(same["id"], original)
        self.wait(lambda t: not t["running"])
        self.assertEqual(self.server.thread, thread)
        saved = self.post("saved", id=key)
        self.assertEqual(saved["chat"][-1]["text"], "收到补充问题")
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=time.monotonic()+7201):
            self.post("details", 404)
        self.post("continue", 409, **request)
        resume = dict(id=key, revision=saved["revision"], text="结合上次解释归纳")
        self.post("continue", 409, live_id=original, **resume)
        self.server.hold_reply = True
        self.key = self.post("continue", **resume)["id"]
        self.assertNotEqual(original, self.key)
        self.wait(lambda t: t["can_reply"] and self.server.turn == 3)
        self.assertEqual(self.server.tool_names, ["stella_read_task"])
        for text in ("原始结论", "请解释结论", "收到补充问题", "结合上次解释归纳"):
            self.assertEqual(self.server.prompt.count(text), 1)
        self.assertNotIn("仅供本机查看的进度", self.server.prompt)
        self.assertNotIn(original, self.server.prompt)
        self.assertNotIn("stella_submit_task", self.server.prompt)
        self.post("continue", 409, **resume)
        self.server.tool("stella_read_task", task_id=original)
        self.tool_result(False)
        self.server.tool("stella_create_todo", request_id=self.key, title="不得写入")
        self.tool_result(False)
        self.server.emit("item/completed", item=dict(type="agentMessage", text="续聊结论"))
        self.server.complete()
        done = self.wait(lambda t: not t["running"])
        self.assertEqual((done["state"], done["mode"], done["saved_id"]), ("done", "isolated", key))
        latest = self.post("saved", id=key)
        self.assertTrue(latest["star"])
        self.assertEqual((latest["expires"], latest["result"]), (saved["expires"], "原始结论"))
        self.assertEqual(latest["chat"][-1], dict(who="codex", text="续聊结论"))
        self.assertEqual(latest["chat"][:-2], saved["chat"])
        self.assertEqual(len(self.post("history", query="续聊结论")["items"]), 1)
        self.assertFalse(self.post("history", omit_active=True)["items"])
        self.assertFalse(self.fixture.action.called)

    def test_retained_progress_survives_session_loss_without_replaying_approval(self):
        self.grant()
        self.headers.update({"X-Stella-Retention": "always", "X-Stella-Codex-Mode": "native"})
        self.start()
        self.server.emit("item/completed", item=dict(type="agentMessage", id="progress",
                                                       phase="commentary", text="已完成初步核对"))
        work = self.server.start_params["cwd"]
        self.server.emit("item/commandExecution/requestApproval", "req", command="python -V", cwd=work)
        task = self.wait(lambda t: t.get("approval"))
        key = task["snapshot_id"]
        self.assertNotIn("saved_id", task)
        self.assertFalse(self.post("history")["items"])
        headers = dict(self.headers, **{"X-Stella-Recent": "1"})
        for _ in range(2):
            recent = self.client.get("/api/codex/tasks", headers=headers).json()
            self.assertFalse(recent["past"])
            self.assertEqual(recent["items"][0]["record_id"], key[:32])
        self.grant(knowledge=True)
        recent = self.client.get("/api/codex/tasks", headers=headers).json()
        self.assertFalse(recent["items"])
        row, = recent["past"]
        self.assertEqual((row["record_id"], row["state"]), (task["record_id"], "failed"))
        self.assertFalse(self.post("history", state="done")["items"])
        found, = self.post("history", state="failed", query="初步核对")["items"]
        self.assertTrue(found["interrupted"])
        self.assertEqual(found["id"], key)
        old_id, self.key = self.key, key
        saved = self.post("saved")
        self.assertTrue(saved["interrupted"])
        self.assertEqual(saved["request"], "虚构任务内容")
        self.assertEqual(saved["chat"], [{"who":"codex","phase":"commentary","text":"已完成初步核对"}])
        for private in (old_id, task["approval"]["key"], "python -V", work, "live_id", "thread", "approval"):
            self.assertNotIn(private, str(saved))
        self.post("modify", status=409, op="share", value=True, revision=saved["revision"])
        self.post("modify", op="delete")
        self.assertFalse(self.post("history")["items"])
        self.assertEqual(self.server.turn, 1)

    def _organizer_first_batch(self):
        from tests.test_task_organizer import scenario
        self.grant(case_materials=True)
        self.organizer = scenario(self, "codex", mode="smart")
        body = self.organizer.body
        with patch("backend.task_organizer.PAGE_SIZE", 1):
            review = self.client.post("/api/codex/tasks/organizer-review", headers=self.headers, json=body)
            self.assertEqual(review.status_code, 200, review.text)
            start = self.client.post("/api/codex/tasks/organizer-start", headers=self.headers,
                                     json=dict(body, approved_for="Codex", review_id=review.json()["review_id"]))
            self.assertEqual(start.status_code, 200, start.text)
        self.key = start.json()["id"]
        page = self.tool_result()["organizer"]
        self.assertEqual(page["batches"], 3)
        # Subsequent turns receive the next authorized page directly.
        self.server.skip_read = True
        return page

    def _organizer_submit(self, page):
        from tests.test_task_organizer import proposal
        payload = dict(proposal(page["files"]), batch=page["batch"])
        self.server.tool("stella_submit_task", task_id=self.key, result=json.dumps(payload))
        return self.tool_result()

    def test_organizer_continues_on_same_thread_only_after_new_batches(self):
        page = self._organizer_first_batch()
        thread = self.server.thread
        threads = set(self.server.tools)
        for target in (2, 3):
            self.assertEqual(self._organizer_submit(page)["next_page"], target)
            self.server.complete()
            self.wait(lambda t: self.server.turn == target and t["running"])
            self.assertEqual(self.server.thread, thread)
            page = json.loads(self.server.params["input"][1]["text"])["organizer"]
            self.assertEqual(page["batch"], target)
            self.assertEqual(page["received"], list(range(1, target)))
        self.assertEqual(self._organizer_submit(page)["state"], "done")
        self.server.complete()
        self.assertEqual(self.wait(lambda t: not t["running"])["state"], "done")
        self.assertEqual(self.server.turn, 3)
        self.assertEqual(set(self.server.tools), threads)
        self.fixture.action.assert_not_called()

    def test_organizer_duplicate_batch_cannot_keep_restarting_turns(self):
        first = self._organizer_first_batch()
        for turn in (1, 2):
            self.wait(lambda t: self.server.turn == turn and t["running"])
            self.assertEqual(self._organizer_submit(first)["state"], "reading")
            self.server.complete()
        self.assertEqual(self.wait(lambda t: not t["running"])["state"], "failed")
        self.assertEqual(self.server.turn, 2)

    def test_organizer_continuation_rechecks_preview_before_sending(self):
        from backend import folder_organizer_store as store
        self.assertEqual(self._organizer_submit(self._organizer_first_batch())["state"], "reading")
        with self.organizer.db() as db:
            draft = store.load(db, 1, self.organizer.body["draft_id"])
        store.update(self.organizer.db, draft)
        self.server.complete()
        self.assertEqual(self.wait(lambda t: not t["running"])["state"], "failed")
        self.assertEqual(self.server.turn, 1)

    def test_delivery_saved_before_turn_end_and_no_duplicates_after_final_text(self):
        self.grant()
        self.headers["X-Stella-Retention"] = "7"
        self.start()
        key = self.post("details")["snapshot_id"]
        self.server.tool("stella_submit_task", task_id=self.key, result="刚刚交回的正文")
        self.tool_result()
        active = self.post("details")
        self.assertTrue(active["running"])
        self.assertEqual(active["saved_id"], key)
        self.key = key
        copy = self.post("saved")
        self.key = active["id"]
        self.assertEqual(copy["result"], "刚刚交回的正文")
        self.assertFalse(copy["interrupted"])
        self.assertIsNotNone(copy["expires"])
        self.server.emit("item/completed", item=dict(type="agentMessage", id="end",
                                                     phase="final_answer", text="已交回"))
        self.server.complete()
        self.wait(lambda t: not t["running"])
        self.assertFalse(self.post("history", omit_active=True)["items"])
        self.grant(knowledge=True)
        item, = self.post("history", state="done")["items"]
        self.assertEqual(item["id"], key)
        self.key = key
        self.assertEqual(self.post("saved")["chat"][-1]["text"], "已交回")

    def test_unretained_progress_stays_temporary_even_after_waiting_for_user(self):
        self.headers["X-Stella-Retention"] = "temporary"
        self.grant()
        self.start()
        self.server.emit("item/agentMessage/delta", itemId="q", delta="临时澄清问题")
        self.server.complete()
        self.assertNotIn("snapshot_id", self.wait(lambda t: not t["running"]))
        self.grant(knowledge=True)
        self.assertFalse(self.post("history")["items"])

    def test_previous_result_schema_keeps_history_and_supports_new_progress(self):
        import sqlite3
        from backend.task_results import Results
        from backend.workbuddy_activity import Activity
        store = Results(Activity(self.fixture.runtime, "Codex"))
        self.addCleanup(store.close)
        store.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(store.path))
        self.addCleanup(db.close)
        old = dict(created_at="2026-01-01", kind="custom", title="旧任务", request="要求", names=[],
                   result="原有成果", case={"case_id": 5, "title": "示例合同（２０２６）"},
                   subject="履行清单.pdf", chat=[])
        key = "a" * 64
        with db:
            db.execute("""CREATE TABLE results (id TEXT PRIMARY KEY, owner TEXT, created TEXT, kind TEXT,
                       title TEXT, subject TEXT, document TEXT, expires INTEGER, star INTEGER DEFAULT 0,
                       shared TEXT DEFAULT '')""")
            db.execute("INSERT INTO results VALUES (?,?,?,?,?,?,?,NULL,1,'')",
                       (key, "owner", old["created_at"], "custom", old["title"], old["subject"], json.dumps(old)))
        params = dict(query="旧任务 示例合同(2026) 清单.PDF 原有", case_id=5, star=True)
        with patch.object(store, "indexed", False):
            existing, = store.search("owner", params, history=True)["items"]
        self.assertEqual(store.search("owner", {"state":"done"}, history=True)["items"], [existing])
        self.assertEqual(store.search("owner", {"query":"原有 成果"}, history=True)["items"], [existing])
        self.assertEqual(store.search("owner", params, history=True)["items"], [existing])
        self.assertFalse(store.search("another", params, history=True)["items"])
        self.assertTrue(existing["star"])
        self.assertEqual(store.get("owner", key)["result"], old["result"])
        fresh = dict(old, account="owner", id="test", state="reading", keep="30", result="")
        store.checkpoint(fresh)
        self.assertEqual(len(store.search("owner", {}, history=True)["items"]), 2)
        self.assertEqual(len(store.search("owner", {})["items"]), 1)
        self.assertFalse(store.search("another", {}, history=True)["items"])
        self.assertTrue(store.get("owner", fresh["snapshot_id"])["interrupted"])
        with db:
            db.execute("UPDATE results SET expires=1 WHERE id=?", (fresh["snapshot_id"],))
        self.assertEqual([i["id"] for i in store.recent("owner", 9)], [key])

    def test_recent_tasks_survive_session_and_follow_account(self):
        headers = {**self.headers, "X-Stella-Recent":"1"}
        def recent():
            return self.client.get("/api/codex/tasks",headers=headers).json()
        self.grant()
        self.start()
        self.server.tool("stella_submit_task",task_id=self.key,result="匿名正文")
        self.tool_result()
        self.server.complete()
        info = self.wait(lambda t:not t["running"])
        saved = self.post("save", keep="7", revision=info["revision"])
        self.assertFalse(recent()["past"])
        self.assertNotIn("past",self.client.get("/api/codex/tasks",headers=self.headers).json())
        self.grant(knowledge=True)
        history = recent()
        self.assertFalse(history["items"])
        row, = history["past"]
        self.assertTrue(row["archived"])
        self.assertEqual(row["id"],saved["id"])
        for text in [self.key,self.server.email,"虚构任务内容","匿名正文"]:
            self.assertNotIn(text,str(history))
        self.key = row["id"]
        self.assertEqual(self.post("saved")["result"],"匿名正文")
        self.post("modify",op="delete")
        self.assertEqual(recent()["past"][0]["state"],"expired")
        self.assertTrue(self.post("details",past=True)["steps"])
        self.fixture.enable(cases=True)
        self.assertFalse(self.client.get("/api/workbuddy/tasks",headers=headers).json()["past"])
        self.client.delete("/api/codex/settings",headers=self.headers)
        self.server.email = "other@example.invalid"
        self.grant()
        self.assertFalse(recent()["past"])
        self.post("details",status=404,past=True)

    def test_independent_grants_task_scope_and_revocation(self):
        flags = lambda: self.client.get("/api/ai-task-center").json()
        self.assertEqual(flags(), {"workbuddy":False,"codex":False,"kimi":False,"harness":False})
        self.assertEqual(self.client.put("/api/codex/settings",json={}).status_code,403)
        self.assertEqual(self.client.post("/api/codex/check",headers={"Origin":"https://other.invalid"}).status_code,403)
        self.assertEqual(self.client.get("/api/codex/tasks").status_code,403)
        self.grant(knowledge=True)
        self.assertEqual(flags(), {"workbuddy":False,"codex":True,"kimi":False,"harness":False})
        self.assertFalse(self.fixture.pairing.exists())
        self.fixture.enable(cases=True)
        self.assertEqual(flags(), {"workbuddy":True,"codex":True,"kimi":False,"harness":False})
        self.start()
        self.assertNotIn("stella_get_case",self.server.tool_names)
        self.assertEqual(self.fixture.call("stella_read_task",{"task_id":self.key}).status_code,404)
        self.server.tool("stella_read_task",task_id="WB0000000000000000")
        self.tool_result(False)
        self.server.tool("stella_get_case",case_id=1)
        self.tool_result(False)
        self.server.tool("stella_search_knowledge", query="示例检索")
        self.assertIn("实际命中",str(self.tool_result()))
        self.assertNotIn("虚构任务内容",self.client.get("/api/codex/activity").text)
        self.client.delete("/api/codex/settings",headers=self.headers)
        self.assertEqual(flags(), {"workbuddy":True,"codex":False,"kimi":False,"harness":False})
        self.assertTrue(self.server.closed)
        self.post("details",403)
        self.assertEqual(self.fixture.call("stella_get_case",{"case_id":1}).status_code,200)

    def test_isolated_attachment_batch(self):
        from tests.test_workbuddy_tasks import scanned_bundle
        self.grant()
        path = self.fixture.runtime / "合集.pdf"
        scanned_bundle(path)
        self.headers["X-Stella-Materials"] = "originals-v1"
        response = self.client.post("/api/codex/tasks", headers=self.headers, data={"kind":"custom","text":"核对"},
                                    files=[("file",(path.name,path.read_bytes()))])
        self.assertEqual(response.status_code, 200, response.text)
        self.key = response.json()["id"]
        items = self.server.responses.get(timeout=3)["contentItems"]
        self.assertEqual(sum(i["type"]=="inputImage" for i in items),3)
        self.assertEqual(json.loads(items[0]["text"])["batch_end"],3)
        self.assertNotIn("workspace_file",str(items))
        self.post("cancel")

    def test_local_folder_preserves_shortcut_tools_and_permissions(self):
        from backend.codex_tasks import tools_for
        from backend.task_local_folders import combine, scan
        from backend.workbuddy_quick import CENTER_TASKS, SHORTCUTS
        from backend.workbuddy_tasks import Tasks

        root = self.fixture.runtime / "参考目录"
        root.mkdir()
        (root / "材料.txt").write_text("示例", encoding="utf-8")
        materials = combine(None, [scan(root)])
        # Grant unrelated capabilities too. A folder must not expose those to a shortcut.
        permissions = dict.fromkeys(connector.SCOPES, True)
        for kind, config in {**SHORTCUTS, **CENTER_TASKS}.items():
            if kind in ("phone", "brief", "digest"):  # WorkBuddy only
                continue
            scopes = ["knowledge"] if kind == "study" else config["scopes"]
            for mode in ("isolated", "native", "full"):
                with self.subTest(kind=kind, mode=mode):
                    task = dict(kind=kind, mode=mode, documents=True, whole=mode != "isolated",
                                scopes=list(scopes), study={"sources":["knowledge"]} if kind == "study" else None)
                    before = tools_for(task, permissions)
                    Tasks.attach_materials(task, materials, 0)
                    after = tools_for(task, permissions)
                    self.assertEqual(task["scopes"], scopes)
                    self.assertEqual(after.keys() - before.keys(), {"stella_read_case_material"})
                    after.pop("stella_read_case_material")
                    # Compare schemas as well as names, including the record type allowlist.
                    self.assertEqual(after, before)

    def test_today_reads_selected_folder_and_keeps_schedule_tool(self):
        from backend.task_local_folders import scan
        self.grant(schedule=True, knowledge=True, cases=True)
        self.headers.update({"X-Stella-Materials":"originals-v1", "X-Stella-Codex-Mode":"native"})
        self.key = ""
        root = self.fixture.runtime / "日程参考"
        (root / "开庭").mkdir(parents=True)
        (root / "开庭" / "通知.txt").write_text("示例开庭通知", encoding="utf-8")
        with patch("backend.task_local_folders.choose", return_value=scan(root)):
            selected = self.post("folder-select")
        result = self.start("today", options=json.dumps({"local_folders":[{"selection":selected["selection"]}]}))
        item, = result["case_materials"]["items"]
        self.assertEqual(item["filename"], "日程参考/开庭/通知.txt")
        self.assertNotIn("示例开庭通知", str(result))
        self.assertNotIn(str(root), str(result))
        self.assertNotIn("stella_search_knowledge", self.server.tool_names)
        self.assertNotIn("stella_find_cases", self.server.tool_names)
        self.server.tool("stella_list_schedule", start_date="2099-12-09", end_date="2099-12-09")
        hearing, = self.tool_result()["items"]
        self.assertEqual(hearing["title"], "开庭")
        self.server.tool("stella_read_case_material", task_id=self.key, action="workspace", file_id=item["file_id"])
        copy = Path(self.server.start_params["cwd"]) / self.tool_result()["workspace_file"]
        self.assertEqual(copy.read_text(encoding="utf-8"), "示例开庭通知")
        self.server.tool("stella_submit_task", task_id=self.key, result="已核对日程")
        self.assertEqual(self.tool_result()["state"], "done")
        self.server.complete()
        self.assertEqual(self.wait(lambda t:not t["running"])["case_opened"], 1)
        self.grant(knowledge=True, cases=True)
        self.post("details", 404)

    def test_default_history_outlasts_material_access_and_excludes_files(self):
        from backend.task_local_folders import scan
        self.grant()
        self.key = ""
        self.headers["X-Stella-Materials"] = "originals-v1"
        root = self.fixture.runtime / "示例目录"
        root.mkdir()
        (root / "原件.txt").write_text("原件专有内容", encoding="utf-8")
        with patch("backend.task_local_folders.choose", return_value=scan(root)):
            selected = self.post("folder-select")
        self.start(options=json.dumps(dict(local_folders=[dict(selection=selected["selection"])])))
        details = self.post("details")
        self.assertTrue(7100 < details["remaining"] <= 7200)
        self.assertEqual(details["keep"], "always")
        preview = self.post("storage", op="preview", filters={})
        self.assertEqual((preview["count"], preview["busy"]), (0, 1))
        self.server.tool("stella_read_case_material", task_id=self.key, action="document", file_id=1)
        self.assertEqual(self.tool_result()["text"], "原件专有内容")
        self.server.tool("stella_submit_task", task_id=self.key, result="核验完成")
        self.tool_result()
        self.server.complete()
        self.wait(lambda t: not t["running"])
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=time.monotonic() + 7201):
            self.post("details", 404)
            self.post("reply", 404, text="再次调用原件")
            row, = self.post("history", query="核验")["items"]
            self.assertIsNone(row["expires"])
            self.assertNotIn("live_id", row)
            self.key = row["id"]
            saved = self.post("saved")
        self.assertEqual(saved["result"], "核验完成")
        for value in ("原件专有内容", selected["selection"], str(root)):
            self.assertNotIn(value, str(saved))

    def test_isolated_local_folder_only_and_separate_agent_tickets(self):
        from backend.task_local_folders import scan
        self.grant()
        self.fixture.enable()
        self.key = ""
        self.headers["X-Stella-Materials"] = "originals-v1"
        root = self.fixture.runtime / "本机目录"
        root.mkdir()
        (root / "原件.txt").write_text("示例资料", encoding="utf-8")
        with patch("backend.task_local_folders.choose", return_value=scan(root)):
            selected = self.post("folder-select")
        options = json.dumps(dict(local_folders=[dict(selection=selected["selection"])],
                                  sources=[], format="标准版"))
        wrong = self.client.post("/api/workbuddy/tasks", headers=self.headers, data=dict(kind="custom",options=options))
        self.assertEqual(wrong.status_code,409)
        result = self.start("study", options=options)
        self.assertEqual(result["case_materials"]["total"],1)
        self.assertNotIn("示例资料",str(result))
        self.assertNotIn(str(root),str(result))
        self.assertNotIn("stella_read_records",self.server.tool_names)
        self.assertIn("stella_read_case_material",self.server.tool_names)
        self.server.tool("stella_read_case_material",task_id=self.key,action="workspace",file_id=1)
        self.tool_result(False)
        self.server.tool("stella_read_case_material",task_id=self.key,action="document",file_id=1)
        self.assertEqual(self.tool_result()["text"],"示例资料")
        self.post("cancel")

    def test_bound_case_agent_reads_pages_and_followup(self):
        self.headers["X-Stella-Materials"] = "originals-v1"
        from backend import case_files, case_automation
        import fitz
        db = self.fixture.get_db
        self.grant(cases=True, knowledge=True, case_materials=True)
        with db() as conn:
            conn.execute("DROP TABLE case_manager_local_file_index")
            conn.execute("CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT)")
        case_automation.ensure_case_automation_schema(db)
        case_files._ensure_schema(db)
        root = self.fixture.runtime.resolve()/"案卷"
        root.mkdir()
        case_automation.bind_case_folder(db,1,str(root),root,root.stat())
        with fitz.open() as doc:
            image = fitz.Pixmap(fitz.csGRAY,fitz.IRect(0,0,30,30),False)
            image.clear_with(225)
            for _ in range(3):
                p=doc.new_page()
                p.insert_image(p.rect,pixmap=image)
            doc.save(root/"扫描.pdf")
        from docx import Document
        from io import BytesIO
        from PIL import Image
        doc = Document()
        doc.add_paragraph("附件图文")
        for color in ("red","green"):
            picture = BytesIO()
            Image.new("RGB",(40,40),color).save(picture,"PNG")
            doc.add_picture(picture)
        doc.save(root/"插图.docx")
        self.key = ""
        scope = self.post("case-scope", case_id=1)
        scope["paths"] = ["__CASE_ROOT__"]
        ticket = self.post("case-review",case_id=1,scope=scope)
        self.assertEqual(ticket["recipient"], "Codex")
        scope.update(review_id=ticket["review_id"], approved_for="Codex")
        r = self.start(case_id=1, case_scope=json.dumps(scope),
                       text="虚构任务内容，仅看《扫描.pdf》第2页")
        self.assertNotIn("source_page",r)
        self.assertIsNone(r["next_page"])
        self.assertEqual(set(self.server.tool_names),{"stella_read_task","stella_submit_task","stella_read_case_material","stella_search_knowledge"})
        files = {f["filename"]:f["file_id"] for f in r["case_materials"]["items"]}
        file_id = files["扫描.pdf"]
        self.server.tool("stella_read_case_material",task_id="WB0000000000000000",action="read",file_id=file_id)
        self.tool_result(False)
        self.server.tool("stella_read_case_material",task_id=self.key,action="read",file_id=file_id,page=2)
        scan = self.server.responses.get(timeout=3)["contentItems"]
        self.server.tool("stella_read_case_material",task_id=self.key,action="document",file_id=file_id)
        items = self.server.responses.get(timeout=3)["contentItems"]
        self.assertEqual(sum(i["type"]=="inputImage" for i in items),3)
        self.assertIsNone(json.loads(items[0]["text"])["next"])
        self.assertEqual(json.loads(scan[0]["text"])["source_page"], 2)
        self.assertEqual(scan[1]["type"], "inputImage")
        self.server.tool("stella_submit_task",task_id=self.key,result="已核对")
        self.tool_result()
        self.server.complete()
        task=self.wait(lambda t:not t["running"])
        self.assertNotIn("selection",task)
        self.assertNotIn(str(root),json.dumps(task,ensure_ascii=False))
        self.assertEqual(task["case_opened"],1)
        original = self.server.call
        def follow(method, params, timeout=None):
            if method == "turn/start":
                self.server.turn += 1
                self.assertIn("stella_read_case_material", str(params["input"]))
                self.assertNotIn("image", str(params["input"]))
                self.server.tool("stella_read_case_material", task_id=self.key, action="image", file_id=file_id, page=3)
                return {"turn":{"id":str(self.server.turn)}}
            return original(method, params, timeout)
        with patch.object(self.server, "call", follow):
            self.post("reply", text="仅看第3页")
            scan = self.server.responses.get(timeout=3)["contentItems"]
            self.assertEqual(json.loads(scan[0]["text"])["source_page"],3)
            self.assertEqual(scan[1]["type"], "inputImage")
            self.server.tool("stella_read_case_material", task_id=self.key, action="document", file_id=files["插图.docx"])
            batch = self.server.responses.get(timeout=3)["contentItems"]
            self.assertEqual(sum(i["type"]=="inputImage" for i in batch),2)
            self.assertIn("附件图文",batch[0]["text"])
            self.server.complete()
            self.wait(lambda t:not t["running"])

    def test_study_article_text_is_scoped_to_hits(self):
        self.grant(knowledge=True, article_details=True)
        self.start("study", options=json.dumps(dict(sources=["knowledge"], format="标准版")))
        self.server.tool("stella_read_records", type="article_text", record_id=8)
        self.tool_result(False)
        self.server.tool("stella_read_task", task_id=self.key, source="knowledge", query="示例检索")
        self.assertIn("实际命中", str(self.tool_result()))
        self.server.tool("stella_read_records", type="article_text", record_id=8)
        self.assertEqual(self.tool_result()["text"], "这是全文。")
        self.assertEqual(self.post("details")["chat"][-1]["text"], "读取知识库文章全文")
        self.server.tool("stella_read_records", type="article_text", record_id=9)
        self.tool_result(False)
        self.server.tool("stella_submit_task", task_id=self.key, result="完成")
        self.tool_result()
        self.server.complete()
        self.wait(lambda t:not t["running"])

    def test_codex_native_visualization(self):
        self.grant()
        goal = self.start(case_id=1, options=json.dumps(dict(workflow="case_visualization",diagram_templates=[])))
        self.assertIn("关键事实时间轴 | timeline", goal["instruction"])
        self.server.tool("stella_submit_task", task_id=self.key, result="只有文字")
        self.assertIn("diagrams",self.tool_result(False))
        diagram = dict(template_id="fact-chronology", document=dict(title="签约",layout="timeline",
                       nodes=[dict(id="a",label="签约",date="2025")]))
        self.server.tool("stella_submit_task", task_id=self.key,result=json.dumps(dict(diagrams=[diagram])))
        self.tool_result()
        self.server.complete()
        finished = self.wait(lambda t:not t["running"])
        self.assertEqual(json.loads(finished["result"])["diagrams"][0]["name"],"关键事实时间轴")

    def test_case_workflow_saved_with_codex_owner_and_free_form_goal(self):
        self.grant()
        self.headers["X-Stella-Retention"] = "7"
        search = dict(case_id=1,workflow="fact_check")
        goal = self.start(case_id=1, options=json.dumps({"workflow":"fact_check"}))
        self.assertNotIn("study",goal)
        self.assertEqual(self.post("case-results",**search)["items"][0]["id"],self.key)
        self.assertIn("document_locator", goal["instruction"])
        self.server.tool("stella_submit_task", task_id=self.key, result="模拟核对结果")
        self.assertIn("JSON",self.tool_result(False))
        self.server.tool("stella_submit_task", task_id=self.key, result=json.dumps(dict(results=[
            dict(claim="履行情况", reason="模拟核对结果", status="not_found")])))
        self.tool_result()
        self.server.complete()
        task = self.wait(lambda t:not t["running"])
        row, = self.post("case-results",**search)["items"]
        self.assertEqual(row["saved_id"], task["saved_id"])
        self.assertEqual(row["title"], "核对文书事实")
        self.assertFalse(self.post("case-results",case_id=3,workflow="fact_check")["items"])
        saved = self.client.post("/api/codex/tasks/saved",headers=self.headers,json={"id":row["saved_id"]}).json()
        self.assertEqual(saved["workflow"],"fact_check")
        self.assertIn("模拟核对结果",saved["result"])
        self.assertEqual(saved["case_output"],task["case_output"])
        record=self.post("case-record",**search)
        self.assertEqual(record["record"]["generated_by"],"Codex")
        self.assertEqual(record["record"]["id"],row["record_id"])
        self.assertEqual(saved["case_output"]["results"][0]["review_status"],"pending")
        response = self.client.post("/api/codex/tasks/saved-export",headers=self.headers,
            json=dict(id=saved["id"],revision=saved["revision"],format="md"))
        self.assertTrue(response.text.startswith("# 事实核对报告"))

    def test_long_answers_survive_progress_and_history(self):
        self.grant()
        self.start(text="虚构任务内容"*1000)
        answer = "长文" * 30000 + "末段标记"
        self.server.emit("item/agentMessage/delta", itemId="a", delta=answer[:-4])
        for i in range(72):
            self.server.emit("turn/plan/updated", plan=[dict(step=str(i), status="inProgress")])
        self.server.emit("item/completed", item=dict(id="a",type="agentMessage",text=answer))
        self.server.tool("stella_submit_task", task_id=self.key, result=answer)
        self.tool_result()
        self.server.complete()
        task = self.wait(lambda t:not t["running"])
        self.assertEqual(task["result"], answer)
        self.assertEqual([m["text"] for m in task["chat"] if m["who"]=="codex"], [answer])
        self.post("reply", text="长追问" * 2000)
        task = self.wait(lambda t:not t["running"])
        self.assertTrue(any(m["text"] == answer for m in task["chat"]))

    def test_article_study_uses_task_pages_without_general_search(self):
        self.grant(article_details=True, knowledge=True)
        result = self.start("study", options=json.dumps(dict(sources=["article"], article_id=8, format="标准版")))
        self.assertEqual(result["study"]["article"], {"id":8,"title":"测试文章"})
        self.assertEqual(result["text"], "这是全文。")
        self.assertEqual(set(self.server.tool_names), {"stella_read_task", "stella_submit_task"})
        self.assertNotIn("这是全文", self.server.prompt)
        self.server.tool("stella_submit_task",task_id=self.key,result="完成")
        self.tool_result()
        self.server.complete()
        self.wait(lambda t:not t["running"])

    def test_empty_grant_is_attachment_only(self):
        grant = self.client.put("/api/codex/settings",headers=self.headers,json={})
        self.assertEqual(grant.status_code,200)
        self.assertFalse(any(grant.json()["permissions"].values()))
        self.start()
        self.assertEqual(set(self.server.tool_names), {"stella_read_task", "stella_submit_task"})
        self.server.email = "changed@example.invalid"
        self.post("reply",409,text="不应转发")
        self.assertNotIn("turn/steer",self.server.calls)

    def test_model_preview_never_grants_an_unverified_effort(self):
        self.grant()
        root = self.fixture.runtime
        preview = dict(slug="preview", display_name="Preview", visibility="list",
                       supported_reasoning_levels=[dict(effort="low")], default_reasoning_level="low")
        (root / "models_cache.json").write_text(json.dumps(dict(models=[preview, dict(preview, visibility="hide")])))
        with patch.dict("os.environ", CODEX_HOME=str(root)):
            data = self.client.get("/api/codex/settings").json()
            self.assertEqual([x["model"] for x in data["model_preview"]], ["preview"])
            self.assertNotIn("model/list", self.server.calls)
            self.headers.update({"X-Stella-Model":"preview", "X-Stella-Effort":"low"})
            response = self.client.post("/api/codex/tasks", headers=self.headers, data={"kind":"custom","text":"测试"})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("turn/start", self.server.calls)
            self.assertEqual(self.client.get("/api/codex/settings").json()["model_preview"][0]["model"], "test-model")

    def test_native_filing_originals(self):
        from tests.test_workbuddy_tasks import scanned_bundle
        self.grant(case_materials=True)
        self.headers.update({"X-Stella-Codex-Mode":"native", "X-Stella-Materials":"originals-v1"})
        folder = self.fixture.runtime.resolve() / "模拟立案"
        folder.mkdir()
        scanned_bundle(folder/"民事起诉状.pdf")
        scanned_bundle(folder/"证据.pdf")
        self.key = ""
        source = dict(folder=str(folder), type="civil")
        source["keys"] = [f["key"] for f in self.post("filing-files", **source)["items"]]
        first = self.start("filing", options=json.dumps(source))
        work = Path(self.server.start_params["cwd"])
        self.assertEqual(len(first["workspace_files"]),2)
        self.assertIn("阅读范围由填报需要决定", first["instruction"])
        self.assertIn("完整副本", first["rule"])
        self.assertNotRegex(first["instruction"] + first["rule"], "完整核对|核对整份|逐页|next_page")
        descriptions = {tool["name"]: tool["description"] for tool in self.server.start_params["dynamicTools"]}
        self.assertIn("filing_draft", descriptions["stella_submit_task"])
        self.assertNotIn("最后一批", descriptions["stella_submit_task"])
        self.assertIsNone(first["next_page"])
        self.assertNotIn(str(folder),str(first))
        for item in first["workspace_files"]:
            self.assertEqual((work/item["workspace_file"]).read_bytes(),(folder/item["name"]).read_bytes())
        self.post("cancel")

    def test_native_filing_uses_small_reusable_page_references(self):
        import fitz
        self.enterContext(patch("backend.codex_tasks._FILING_IMAGE_LIMIT", 10))
        from PIL import Image
        self.grant(case_materials=True)
        self.headers["X-Stella-Codex-Mode"] = "native"
        folder = self.fixture.runtime.resolve() / "模拟立案"
        folder.mkdir()
        with fitz.open() as pdf:
            for i in range(2):
                pdf.new_page(width=128, height=180).insert_text((20,30), str(i))
            pdf.save(folder / "强制执行申请书.pdf")
        for i in range(15):
            Image.new("RGB", (250, 350), "white").save(folder / f"材料{i}.jpg")
        self.key = ""
        source = dict(folder=str(folder), type="auto")
        source["keys"] = [f["key"] for f in self.post("filing-files", **source)["items"]]
        first = self.start("filing", options=json.dumps(source))
        work = Path(self.server.start_params["cwd"])
        self.assertEqual(len(first["filing"]["files"]), 16)
        self.assertNotIn(str(folder), json.dumps(first, ensure_ascii=False))
        self.assertNotIn("image_jpeg", first)
        self.assertEqual(len(list(work.glob("*.jpg"))), 1)
        def read_page(number):
            self.server.tool("stella_read_task", task_id=self.key, page=number)
            reply = self.server.responses.get(timeout=4)
            self.assertTrue(reply["success"], reply)
            self.assertEqual(len(reply["contentItems"]), 1)
            body = reply["contentItems"][0]["text"]
            self.assertNotIn("base64", body)
            self.assertLess(len(body), 10000)
            return json.loads(body)
        self.assertEqual(first["workspace_image"], read_page(1)["workspace_image"])
        before = self.post("details", progress=True)
        self.assertEqual(sum(f["read"] for f in before["files"]), 10)
        self.assertEqual(sum(item["type"] == "image" for item in self.server.params["input"]), 10)
        self.server.emit("item/agentMessage/delta",itemId="note",delta="已核对第一批")
        self.server.complete()
        self.tool_result()  # The mock requests page one again on every turn.
        self.assertEqual(sum(item["type"] == "image" for item in self.server.params["input"]), 7)
        received = [first]
        for number in range(2, 18):
            received.append(read_page(number))
        self.assertEqual(len(received), 17)
        for part in received:
            with Image.open(work / part["workspace_image"]) as page:
                self.assertEqual(page.format, "JPEG")
                page.verify()
        self.assertEqual(sum(f["read"] for f in self.post("details", progress=True)["files"]), 17)
        self.post("interrupt")
        self.assertFalse(work.exists())

    def test_execution_judgments_attachment_only(self):
        import fitz
        from unittest.mock import AsyncMock
        from backend.automated_filing import register_automated_filing_routes
        register_automated_filing_routes(self.client.app, self.fixture.get_db, call_ai=AsyncMock())
        self.grant(case_materials=True)
        folder = self.fixture.runtime.resolve() / "模拟执行材料"
        folder.mkdir()
        for i, count in enumerate([6,72,1,1,2,1,1,1,1,1,1,1,1,1,6,1]):
            with fitz.open() as pdf:
                for n in range(count):
                    pdf.new_page(width=120,height=120).insert_text((10,40), str(n))
                filename = {0:"00一审民事判决书.pdf",1:"01二审判决书.pdf",4:"强制执行申请书.pdf",
                            14:"续封裁定及清单.pdf"}.get(i, f"{i:02}附件.pdf")
                pdf.save(folder / filename)
        self.key = ""
        source = dict(folder=str(folder), type="auto")
        names = self.post("filing-files", **source)["items"]
        source["keys"] = [m["key"] for m in names]
        self.server.skip_read = True
        response = self.client.post("/api/codex/tasks", headers=self.headers,
                                    data={"kind":"filing","options":json.dumps(source)})
        self.key = response.json()["id"]
        self.wait(lambda t: "至 20 段" in t["phase"])
        files = self.post("details", progress=True)["files"]
        self.assertEqual(sum(f["read"] for f in files), 20)
        self.assertEqual([f["name"] for f in files if f.get("attachment_only")],
                         ["00一审民事判决书.pdf","01二审判决书.pdf"])
        self.assertEqual(next(f["read"] for f in files if "续封" in f["name"]), 6)
        self.assertEqual(self.server.turn, 1)
        inputs = self.server.params["input"]
        self.assertNotIn("01二审判决书.pdf", str(inputs))
        filing = json.loads(inputs[1]["text"].split("\n",1)[1])["filing"]
        manifest = filing["files"]
        self.assertIn("property_clues", filing["filing_draft"]["materials"][0])
        self.assertIn("已冻结金额", filing["rules"])
        self.assertIn("阅读范围由填报需要决定", inputs[0]["text"])
        self.assertNotRegex(inputs[0]["text"] + filing["rules"], "全部原文|逐页|逐份核查|完整核对")
        self.assertEqual([f["file_id"] for f in manifest],list(range(3,17)))
        rows = [dict(file_id=m["file_id"], category="execution_application" if "执行申请书" in m["name"]
                     else "other", selected=True) for m in manifest]
        facts = dict(court_name="示例法院", basis_number="（2025）粤0101民初1号",
                     basis_document_number="（2026）粤01民终2号", basis_issuer="示例法院")
        facts["respondents"] = [{"name":"示例乙","document_number":"TEST2"},{"name":"示例丙","document_number":"TEST3"}]
        clues = [dict(document_number="TEST3",content="示例银行甲支行，账号000003，已冻结30元。",pages="2、4"),
                 dict(document_number="TEST2",content="示例银行乙支行，账号000002，已冻结20元。",pages="2、5")]
        clue_id = next(m["file_id"] for m in manifest if "续封" in m["name"])
        next(m for m in rows if m["file_id"] == clue_id).update(category="property_clues",
             property_respondents=["TEST2","TEST3"], property_clues=clues)
        self.server.tool("stella_submit_task",task_id=self.key,filing_draft=dict(facts=facts,materials=rows))
        # The agent must be free to end the turn before the user opens the preview.
        self.assertEqual(self.tool_result()["state"], "review")
        approval = self.wait(lambda t: t.get("approval"))["approval"]
        self.assertEqual(len(approval["fields"]["filing_draft"]["materials"]),16)
        self.server.emit("item/agentMessage/delta", itemId="end", delta="暂未收到交回回执。")
        self.server.complete()
        pending = self.wait(lambda t:not t["running"])
        self.assertEqual(pending["phase"], "待核对草稿")
        self.assertEqual(pending["approval"], approval)
        self.assertNotIn("receipt", pending)
        self.post("reply",409,text="重复交回")
        self.post("approve",409,key="stale",allow=True)
        self.server.email = "other@example.invalid"
        self.post("approve",409,key=approval["key"],allow=True)
        self.server.email = "example@example.invalid"
        with self.fixture.get_db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM automated_filing_jobs").fetchone()[0],0)
        saved = self.post("approve",key=approval["key"],allow=True)
        self.post("approve",409,key=approval["key"],allow=True)
        job_id = saved["receipt"]["filing_id"]
        job = self.client.get(f"/api/automated-filing/jobs/{job_id}").json()
        self.assertEqual(len(job["materials"]),16)
        self.assertEqual(job["materials"][clue_id-1]["property_clues"], clues)
        for item in job["materials"][:2]:
            self.assertTrue(item["selected"] and item["readable"])
            self.assertEqual(item["category"],"enforcement_basis")

    def test_filing_retry_without_new_materials_and_recheck_before_save(self):
        from docx import Document
        self.grant(case_materials=True)
        folder = self.fixture.runtime.resolve() / "待核对"
        folder.mkdir()
        path = folder / "民事起诉状.docx"
        doc = Document()
        doc.add_paragraph("民事起诉状")
        doc.save(path)
        self.key = ""
        source = dict(folder=str(folder), type="civil")
        source["keys"] = [m["key"] for m in self.post("filing-files", **source)["items"]]
        self.server.skip_read = True
        response = self.client.post("/api/codex/tasks", headers=self.headers,
                                    data={"kind":"filing","options":json.dumps(source)})
        self.key = response.json()["id"]
        self.wait(lambda t: "至 1 段" in t["phase"])
        thread = self.server.thread
        self.server.emit("error",willRetry=True)
        self.wait(lambda t:t["phase"]=="正在重连")
        self.server.tool("stella_submit_task",task_id=self.key,filing_draft={"facts": {"court_name":"示例法院"}, "materials":[]})
        reason = self.tool_result(False)
        self.server.emit("item/agentMessage/delta",itemId="last",delta="暂未收到交回回执。")
        self.server.complete()
        pending = self.wait(lambda t:not t["running"])
        self.assertEqual(pending["phase"],"未收到草稿")
        self.assertIn(reason,str(self.post("details",progress=True)["updates"]))
        self.server.hold_reply = True
        self.post("reply",text="重新交回草稿",retry_filing=pending["revision"])
        self.post("reply",409,text="重复",retry_filing=pending["revision"])
        self.wait(lambda t:self.server.turn==2)
        self.assertEqual(thread,self.server.thread)
        self.assertTrue(all(p["type"]=="text" for p in self.server.params["input"]))
        draft = dict(facts={"court_name":"示例法院"},materials=[dict(file_id=1,category="complaint",selected=True)])
        self.server.tool("stella_submit_task",task_id=self.key,filing_draft=draft)
        self.assertEqual(self.tool_result()["state"],"review")
        self.server.streams[thread].put(None)
        approval = self.wait(lambda t:not t["running"])["approval"]
        path.rename(folder / "已更换.docx")
        self.assertIn("移动", self.post("approve",409,key=approval["key"],allow=True)["detail"])
        refused = self.post("approve",key=approval["key"],allow=False)
        self.assertNotIn("receipt",refused)
        self.assertFalse(refused["approval"])
        self.post("approve",409,key=approval["key"],allow=True)

    def test_filing_searchable_judgment_single_turn(self):
        import fitz
        self.grant(case_materials=True)
        folder = self.fixture.runtime.resolve() / "立案材料"
        folder.mkdir()
        for i, pages in enumerate([6,72,1,1,2,1,1,1,1,1,1,1,1,1,6,1]):
            if i == 1:
                connector_judgment(folder / "01判决书.pdf", pages)
                continue
            with fitz.open() as pdf:
                for n in range(pages):
                    if i == 0:
                        pdf.new_page().insert_textbox(fitz.Rect(20,20,580,800), "示例的一审案情以及当事人。"*155,
                                                      fontname="china-s", fontsize=10)
                    else:
                        pdf.new_page(width=120, height=120).insert_text((10,40), str(n))
                pdf.save(folder / ("民事起诉状.pdf" if i == 4 else f"{i:02}附件.pdf"))
        source = dict(folder=str(folder), type="auto")
        self.key = ""
        source["keys"] = [f["key"] for f in self.post("filing-files", **source)["items"]]
        self.server.skip_read = True
        response = self.client.post("/api/codex/tasks", headers=self.headers,
                                    data={"kind":"filing", "options":json.dumps(source)})
        self.key = response.json()["id"]
        self.wait(lambda t: "至 98 段" in t["phase"])
        self.assertEqual(self.server.turn, 1)
        inputs = self.server.params["input"]
        self.assertIn("最后一批", inputs[0]["text"])
        self.assertLess(len(json.dumps(self.server.params, ensure_ascii=False).encode()), 7 * 1024 * 1024)
        parts, images = [], set()
        for entry in inputs[2:]:
            if entry["type"] == "text":
                parts.append(json.loads(entry["text"]))
            else:
                images.add(parts[-1]["page"])
        self.assertEqual([p["page"] for p in parts], list(range(1,99)))
        self.assertIn("当事人的意见", parts[9]["text"])
        self.assertNotIn(10, images)
        self.assertTrue({7,8,9,11,76,77,78}.issubset(images))
        self.assertTrue(set(range(79,99)).issubset(images))
        self.assertNotIn("_scan", str(parts))
        self.assertEqual(sum(f["read"] for f in self.post("details", progress=True)["files"]), 98)
        self.server.tool("stella_read_task", task_id=self.key, page=10)
        reread = self.server.responses.get(timeout=3)
        self.assertTrue(reread["success"])
        self.assertEqual(reread["contentItems"][-1]["type"], "inputImage")
        self.post("interrupt")

    def test_filing_wire_limit_counts_escaped_text_and_images(self):
        from PIL import Image
        from backend import workbuddy_connector
        self.grant(case_materials=True)
        folder = self.fixture.runtime.resolve() / "示例材料"
        folder.mkdir()
        for index in range(6):
            Image.new("RGB", (10,10), "white").save(folder / f"模拟{index}.png")
        source = dict(folder=str(folder), type="execution")
        self.key = ""
        source["keys"] = [f["key"] for f in self.post("filing-files", **source)["items"]]
        self.server.skip_read = True
        view = workbuddy_connector.attachment_view
        def heavy(*args, **kwargs):
            item = view(*args, **kwargs)
            item.update(image_jpeg="a"*1750000, text='"'*2500)
            return item
        with patch.object(workbuddy_connector, "attachment_view", side_effect=heavy):
            response = self.client.post("/api/codex/tasks",headers=self.headers,
                                        data={"kind":"filing","options":json.dumps(source)})
            self.key = response.json()["id"]
            self.wait(lambda t: "至 4 段" in t["phase"])
            self.assertLess(len(json.dumps(self.server.params, ensure_ascii=False).encode()), 7 * 1024 * 1024)
            self.assertEqual(sum(f["read"] for f in self.post("details",progress=True)["files"]),4)
            self.server.complete()
            self.wait(lambda t: "第 5 至 6 段" in t["phase"])
            self.assertEqual(sum(f["read"] for f in self.post("details",progress=True)["files"]),6)
            self.post("interrupt")

    def test_filing_98_parts_automatic_delivery(self):
        import fitz
        from unittest.mock import AsyncMock
        from backend.automated_filing import register_automated_filing_routes
        register_automated_filing_routes(self.client.app, self.fixture.get_db, call_ai=AsyncMock())
        self.grant(case_materials=True)
        folder = self.fixture.runtime.resolve() / "材料"
        folder.mkdir()
        for i, count in enumerate([6,72,1,1,2,1,1,1,1,1,1,1,1,1,6,1]):
            with fitz.open() as pdf:
                for n in range(count):
                    pdf.new_page(width=120,height=120).insert_text((10,40), str(n))
                pdf.save(folder / ("强制执行申请书.pdf" if i==4 else f"{i:02}普通扫描件.pdf"))
        self.key = ""
        source = dict(folder=str(folder), type="auto")
        files = self.post("filing-files", **source)["items"]
        source["keys"] = [f["key"] for f in files]
        self.server.skip_read = True
        response = self.client.post("/api/codex/tasks", headers=self.headers,
                                    data={"kind":"filing","options":json.dumps(source)})
        self.key = response.json()["id"]
        received = []
        for i, count in enumerate((32,64,96,98), 1):
            self.wait(lambda t: self.server.turn == i and f"至 {count} 段" in t["phase"])
            inputs = self.server.params["input"]
            batch = inputs[-2 * (count - len(received)):]
            for entry, image in zip(batch[::2], batch[1::2]):
                received.append(json.loads(entry["text"])["page"])
                self.assertTrue(image["url"].startswith("data:image/jpeg;base64,"))
            self.assertEqual(sum(f["read"] for f in self.post("details",progress=True)["files"]),count)
            if i == 1:
                self.server.tool("stella_submit_task",task_id=self.key,error="仅收到部分材料")
                self.assertIn("自动继续", self.tool_result(False))
                self.assertIn("只回复", self.server.prompt)
                self.server.tool("stella_read_task",task_id=self.key,page=33)
                self.tool_result(False)
            if count < 98:
                self.server.emit("item/agentMessage/delta", itemId="note", delta="本批要点")
                self.server.complete()
        self.assertEqual(received, list(range(1,99)))
        self.assertIn("最后一批", self.server.prompt)
        app = next(i for i,f in enumerate(files,1) if f["name"]=="强制执行申请书.pdf")
        draft = dict(facts={"court_name":"模拟法院","request":"示例请求"},
                     materials=[dict(file_id=i,category="execution_application" if i==app else "enforcement_basis",
                                     selected=True) for i in range(1,17)],
                     application_texts=[dict(file_id=app,text="强制执行申请书\n事实与理由\n模拟转录。\n此致")])
        self.server.tool("stella_submit_task",task_id=self.key,
                         filing_draft=dict(draft, materials=draft["materials"][:-1]))
        self.assertIn("逐份", self.tool_result(False))
        self.assertFalse(self.post("details").get("approval"))
        self.server.tool("stella_submit_task",task_id=self.key,filing_draft=draft)
        approval = self.wait(lambda t:t.get("approval"))["approval"]
        self.post("approve",key=approval["key"],allow=True)
        self.tool_result()
        self.server.complete()
        self.assertTrue(self.wait(lambda t:not t["running"])["receipt"]["filing_id"])

    def test_filing_rejected_batch_not_counted(self):
        import fitz
        self.enterContext(patch("backend.codex_tasks._FILING_IMAGE_LIMIT", 10))
        self.grant(case_materials=True)
        folder = self.fixture.runtime.resolve() / "模拟申请"
        folder.mkdir()
        with fitz.open() as pdf:
            for n in range(11):
                pdf.new_page(width=120, height=120).insert_text((10,40), str(n))
            pdf.save(folder / "强制执行申请书.pdf")
        self.key = ""
        source = dict(folder=str(folder), type="auto")
        source["keys"] = [f["key"] for f in self.post("filing-files", **source)["items"]]
        original = self.server.call
        def reject_next(method, params, timeout=None):
            if method == "turn/start":
                raise CodexError("模拟第二批未送达")
            return original(method, params, timeout)
        self.start("filing", options=json.dumps(source))
        self.server.call = reject_next
        self.server.complete()
        self.wait(lambda t: t["state"] == "failed")
        state = self.post("details", progress=True)
        self.assertEqual(state["files"][0]["read"], 10)
        self.assertEqual(state["result"], "模拟第二批未送达")
        self.assertNotIn("receipt", state)

    def test_quick_model_defaults_survive_restart_by_agent_and_shortcut(self):
        self.grant()
        self.fixture.enable()
        cache = self.fixture.config.parent / "cache"
        cache.mkdir(exist_ok=True)
        (cache / "acc-product-config-test.json").write_text(json.dumps({
            "productName":"WorkBuddy", "agents":[{"name":"cli","models":["fast-model"]}],
            "models":[{"id":"fast-model","name":"快速"}]}))

        def save(agent, key, model, status=200):
            response = self.client.post(f"/api/{agent}/tasks/model-default", headers=self.headers,
                                        json={"shortcut":key, "model":model})
            self.assertEqual(response.status_code, status, response.text)

        save("codex", "timeline", "small")
        save("codex", "fact_check", "test-model")
        save("workbuddy", "timeline", "fast-model")
        save("workbuddy", "brief", "fast-model")
        save("codex", "brief", "small", 422)
        save("codex", "custom", "small", 422)
        save("codex", "timeline", "missing", 422)
        save("workbuddy", "timeline", "small", 422)
        self.assertEqual(self.client.post("/api/codex/check",headers=self.headers).json()["model_defaults"]["timeline"], "small")
        self.grant(knowledge=True)
        self.assertFalse(self.server.turn)
        # A new router has neither the previous task pool nor any client storage.
        app = connector.FastAPI()
        app.include_router(connector.create_router(self.fixture.runtime, self.fixture.get_db,
                           self.fixture.list_articles, str, workbuddy_config=self.fixture.config))
        with connector.TestClient(app, base_url=self.fixture.origin, client=("127.0.0.1",49200)) as restarted:
            self.assertEqual(restarted.get("/api/codex/settings").json()["model_defaults"],
                             {"timeline":"small", "fact_check":"test-model"})
            self.assertEqual(restarted.get("/api/workbuddy/settings").json()["model_defaults"],
                             {"timeline":"fast-model", "brief":"fast-model"})
        save("codex", "timeline", "")
        self.assertEqual(self.client.get("/api/codex/settings").json()["model_defaults"], {"fact_check":"test-model"})

    def test_model_selection_and_effort(self):
        self.grant()
        data = self.client.post("/api/codex/check?models_only=1",headers=self.headers).json()
        self.assertEqual(data["models"], ["test-model","small"])
        self.assertEqual(data["model_options"][0]["efforts"], ["medium","high"])
        self.assertNotIn("account/rateLimits/read",self.server.calls)
        self.headers.update({"X-Stella-Model":"small","X-Stella-Effort":"high"})
        bad = self.client.post("/api/codex/tasks",headers=self.headers,data={"kind":"custom","text":"无效"})
        self.assertEqual(bad.status_code,422)
        self.assertNotIn("turn/start",self.server.calls)
        self.headers["X-Stella-Model"] = "test-model"
        self.start()
        self.assertEqual(self.server.model, "test-model")
        self.assertEqual(self.server.calls.count("model/list"), 2)  # one two-page refresh, no re-fetch on send
        self.assertEqual(self.server.params["effort"], "high")
        self.post("reply",409,text="执行中",model="small",effort="low")
        self.server.tool("stella_submit_task",task_id=self.key,result="完成")
        self.tool_result()
        self.server.complete()
        self.wait(lambda t:not t["running"])
        self.post("reply",422,text="无效",model="small",effort="high")
        self.post("reply",text="继续",model="small",effort="low")
        final = self.wait(lambda t:not t["running"])
        self.assertEqual((final["model"], final["effort"]), ("small","low"))
        self.assertEqual(self.server.params["model"],"small")
        self.assertEqual(self.server.params["effort"],"low")

    def test_live_output_steer_continue_and_interrupt(self):
        self.grant()
        self.start()
        self.server.emit("item/agentMessage/delta", itemId="a", delta="模拟进度")
        self.wait(lambda t:"模拟进度" in str(t["chat"]))
        self.post("reply",text="注意期限")
        self.assertIn("turn/steer",self.server.calls)
        self.server.tool("stella_submit_task",task_id=self.key,result="结果")
        self.assertEqual(self.tool_result()["state"],"done")
        self.server.complete()
        self.wait(lambda t:not t["running"])
        self.post("reply",text="请继续")
        final = self.wait(lambda t:not t["running"])
        self.assertIn("收到补充问题",str(final["chat"]))
        index = next(i for i, line in enumerate(final["chat"]) if "收到补充问题" in line["text"])
        params = dict(id=self.key, format="md", revision=final["revision"], chat_index=index)
        response = self.client.post("/api/codex/tasks/export", headers=self.headers, json=params)
        self.assertEqual(response.content.decode("utf-8-sig"), final["chat"][index]["text"])
        self.post("export", 409, chat_index=index, revision=final["revision"] - 1)
        user = next(i for i, line in enumerate(final["chat"]) if line["who"] == "user")
        self.post("export", 409, chat_index=user, revision=final["revision"])
        self.assertEqual(len(self.server.tools),2)
        self.headers.update({"X-Stella-Codex-Mode":"native","X-Stella-Retention":"always"})
        self.start()
        self.server.emit("item/started", item=dict(type="webSearch",id="search"))
        saved = self.wait(lambda t:t["phase"]=="检索网页")["snapshot_id"]
        self.post("interrupt")
        self.assertIn("turn/interrupt",self.server.calls)
        self.assertEqual(self.post("details")["state"],"cancelled")
        self.post("reply",409,text="不能继续")
        self.key = saved
        self.assertEqual(self.post("saved", process=True)["process"][-1]["outcome"], "interrupted")

    def test_archive_approves_only_new_valid_writes(self):
        self.grant(add_material=True, cases=True)
        reply = self.client.post("/api/codex/tasks",headers=self.headers,
            data=dict(kind="archive",text="归档",case_id="1"),
            files=[("file",("一.txt",b"one")),("file",("二.txt",b"two"))])
        self.assertEqual(reply.status_code,200,reply.text)
        self.key = reply.json()["id"]
        first, second = self.tool_result()["files"]
        def send(item, case_id=1):
            self.server.tool("stella_add_material", case_id=case_id, **item)
        send(first,2)
        self.tool_result(False)
        send(first)
        approval = self.wait(lambda t:t["approval"])["approval"]
        self.assertEqual(approval["fields"],dict(case_id=1,filename="一.txt"))
        self.post("approve",key=approval["key"],allow=True)
        self.tool_result()
        send(first)
        self.assertTrue(self.tool_result()["replayed"])
        send(dict(first,filename=second["filename"]))
        self.tool_result(False)
        send(second)
        next_approval = self.wait(lambda t:t["approval"])["approval"]
        self.assertNotEqual(approval["key"], next_approval["key"])
        self.post("approve",key=next_approval["key"],allow=False)
        self.tool_result(False)
        self.assertEqual(self.fixture.action.call_count,1)

    def test_approval_is_bound_to_one_operation(self):
        self.grant(create_todo=True)
        self.start("add_todo")
        self.server.tool("stella_create_todo",request_id=self.key,title="匿名待办")
        approval = self.wait(lambda t:t["approval"])["approval"]
        self.post("approve",409,key="other",allow=True)
        self.assertFalse(self.fixture.action.called)
        self.post("approve",key=approval["key"],allow=False)
        self.tool_result(False)
        self.assertEqual(self.post("details")["chat"][-1]["outcome"], "declined")
        self.assertFalse(self.fixture.action.called)
        self.post("approve",409,key=approval["key"],allow=True)
        self.server.tool("stella_create_todo",request_id=self.key,title="核对待办")
        approval = self.wait(lambda t:t["approval"])["approval"]
        self.assertEqual(approval["fields"],{"title":"核对待办"})
        self.post("approve",key=approval["key"],allow=True)
        self.tool_result()
        self.assertEqual(self.fixture.action.call_count,1)
        self.server.tool("stella_create_todo",request_id=self.key,title="核对待办")
        self.tool_result(False)
        self.assertEqual(self.fixture.action.call_count,1)

    def test_article_uses_codex_attribution_and_requires_approval(self):
        from backend.workbuddy_actions import perform_action
        from tests.test_workbuddy_actions import WorkBuddyActionsTests
        from tests.test_workbuddy_articles import ARTICLE
        store = WorkBuddyActionsTests()
        store.setUp()
        self.addCleanup(store.doCleanups)
        self.fixture.action.side_effect = lambda name, args, **kw: perform_action(
            name, args, get_db=store.get_db, case_services=store.services, save_article=store.save_article, **kw)
        self.grant(create_article=True)
        self.start("save_article")
        self.server.tool("stella_create_article", request_id=self.key, **ARTICLE)
        approval = self.wait(lambda t:t["approval"])["approval"]
        self.assertFalse(self.fixture.action.called)
        self.post("approve",key=approval["key"],allow=True)
        receipt = self.tool_result()
        with store.get_db() as conn:
            job = conn.execute("SELECT trigger_type,model,status FROM knowledge_extraction_jobs WHERE article_id=?",
                               (receipt["id"],)).fetchone()
            self.assertEqual(tuple(job), ("codex","Codex","completed"))
            claim = conn.execute("SELECT model,review_status FROM knowledge_claims").fetchone()
            self.assertEqual(tuple(claim), ("Codex","pending"))
        self.assertNotIn(ARTICLE["content"], self.client.get("/api/codex/activity").text)
        self.assertNotIn(ARTICLE["title"], self.client.get("/api/workbuddy/activity").text)

    def test_intake_mixed_delivery_requires_review(self):
        self.grant(create_case=True)
        self.server.skip_read = True
        pdf = self.fixture.runtime / "判决书.pdf"
        connector_judgment(pdf, 20)
        files = [("file", ("a.txt", b"a"*21000)), ("file", (pdf.name, pdf.read_bytes()))]
        response = self.client.post("/api/codex/tasks", headers=self.headers,
                                    data={"kind":"create_case","text":"匿名建案"}, files=files)
        self.key = response.json()["id"]
        self.wait(lambda t: "正在核对建案材料" in t["phase"])
        inputs = self.server.params["input"]
        self.assertIn("case_draft", inputs[0]["text"])
        self.assertNotIn("filing_draft", inputs[0]["text"])
        self.assertIn("匿名建案", inputs[1]["text"])
        self.assertEqual(self.server.turn, 1)
        self.assertEqual(sum(v["type"] == "image" for v in inputs), 7)
        self.assertEqual(sum(f["read"] for f in self.post("details", progress=True)["files"]), 24)
        self.server.tool("stella_submit_task", task_id=self.key, case_draft=DRAFT)
        self.assertEqual(self.tool_result()["state"], "review")
        self.fixture.action.assert_not_called()

    def test_intake_first_turn_includes_selected_text_and_needs_no_read_call(self):
        self.grant(create_case=True)
        self.server.skip_read=True
        response=self.client.post("/api/codex/tasks",headers=self.headers,data={"kind":"create_case","text":"整理匿名材料"},
                                  files=[("file",("a.txt",b"a"*7100)),("file",("b.txt",b"other-file"))])
        self.key=response.json()["id"]
        self.wait(lambda t:len(t["chat"])>0 and self.server.turn>0)
        data=json.loads(self.server.params["input"][1]["text"])
        self.assertEqual(data["user_request"],"整理匿名材料")
        self.assertIsNone(data["next_page"])
        self.assertEqual([x["text"] for x in data["additional_parts"]],["a"*1100,"other-file"])
        self.assertNotIn("other-file",str(self.post("details",progress=True)))
        self.assertNotIn("other-file",self.client.get("/api/codex/activity").text)
        self.server.tool("stella_submit_task",task_id=self.key,case_draft=DRAFT)
        self.assertEqual(self.tool_result()["state"],"review")
        self.fixture.action.assert_not_called()

    def test_case_draft_and_scope_change(self):
        self.grant(create_case=True)
        self.start("create_case")
        self.server.tool("stella_submit_task",task_id=self.key,case_draft=DRAFT)
        self.assertEqual(self.tool_result()["state"],"review")
        self.assertFalse(self.fixture.action.called)
        self.assertEqual(self.post("details")["draft"],DRAFT)
        self.post("confirm",422,clients=[],unassigned=False)
        self.post("confirm",clients=[0],unassigned=False)
        self.assertEqual(self.fixture.action.call_count,1)
        self.grant()
        self.post("details",404)

    def recognition_service(self):
        from backend.codex_tasks import CodexTasks
        self.grant(knowledge=True, create_case=True)
        service = CodexTasks(self.fixture.runtime, None)
        self.addCleanup(service.close)
        return service

    def test_direct_recognition_is_tool_free_and_uses_only_final_reply(self):
        service = self.recognition_service()
        self.server.hold_reply = True
        call = self.server.call

        def scripted(method, params, timeout=None):
            result = call(method, params, timeout)
            if method == "turn/start":
                self.server.tool("stella_find_cases")
                self.server.emit("item/completed", item=dict(type="agentMessage", phase="final_answer", text='{"n":1}'))
                self.server.emit("item/completed", item=dict(type="agentMessage", phase="commentary", text="忽略"))
                self.server.emit("item/completed", item=dict(type="agentMessage", text="忽略"), turnId="other")
                self.server.complete()
            return result

        with patch.object(self.server, "call", scripted), patch.object(self.server, "reject", create=True) as reject:
            self.assertEqual(service.recognize(service.current(), "提取数量", "匿名记录"), '{"n":1}')
        reject.assert_called_once()
        self.assertEqual(self.server.tool_names, [])
        self.assertTrue(self.server.start_params["ephemeral"])
        self.assertIn("提取数量", self.server.start_params["developerInstructions"])
        self.assertNotIn("匿名记录", str(self.server.start_params))
        self.assertEqual(self.server.prompt, "匿名记录")
        self.assertFalse(service.tasks.items)
        self.assertFalse(self.server.streams)

    def test_direct_recognition_checks_grant_isolation_and_cleans_up_timeout(self):
        service = self.recognition_service()
        grant = service.current()
        self.server.mismatch = True
        with self.assertRaisesRegex(CodexError, "隔离"):
            service.recognize(grant, "提取数量", "匿名记录")
        self.server.mismatch = False
        with patch.object(service, "current", side_effect=[grant, {}]), self.assertRaisesRegex(CodexError, "连接已变更"):
            service.recognize(grant, "提取数量", "匿名记录")
        with patch.object(self.server, "email", "changed@example.invalid"), self.assertRaisesRegex(CodexError, "登录已变化"):
            service.recognize(grant, "提取数量", "匿名记录")
        self.assertNotIn("turn/start", self.server.calls)
        self.assertFalse(self.server.streams)
        with patch.object(queue.Queue, "get", side_effect=queue.Empty), self.assertRaisesRegex(CodexError, "超时"):
            service.recognize(grant, "提取数量", "匿名记录")
        self.assertIn("turn/interrupt", self.server.calls)
        self.assertFalse(self.server.streams)

    def test_account_change_and_no_isolation_fail_closed(self):
        self.server.email = None
        self.assertEqual(self.client.put("/api/codex/settings",headers=self.headers,json={}).status_code,409)
        self.server.email = "a@example.invalid"
        self.grant()
        self.server.email = "b@example.invalid"
        r = self.client.post("/api/codex/tasks",headers=self.headers,data={"kind":"custom","text":"匿名"})
        self.key = r.json()["id"]
        self.wait(lambda t:t["state"]=="failed")
        self.assertNotIn("turn/start",self.server.calls)
        with patch.object(self.server, "call", return_value={"thread":{"id":"old","ephemeral":True}}):
            with self.assertRaises(CodexError):
                AppServer.open_thread(self.server,[])

    def test_research_is_scoped_to_selected_sources(self):
        self.grant(knowledge=True,cases=True,case_materials=True)
        options = {"sources":["files"],"format":"标准版"}
        self.start("study",case_id="1",options=json.dumps(options))
        self.assertEqual(set(self.server.tool_names), {"stella_read_task","stella_submit_task","stella_read_records"})
        self.server.tool("stella_read_records",type="indexed_file_text",record_id=1)
        self.tool_result(False)
        self.server.tool("stella_read_task",task_id=self.key,source="knowledge",query="示例检索")
        self.tool_result(False)
        self.server.tool("stella_read_task",task_id=self.key,source="files")
        self.assertIn("可供读取",str(self.tool_result()))
        self.server.tool("stella_read_records",type="indexed_file_text",record_id=1)
        self.assertEqual(self.tool_result()["text"], "可供读取的索引正文")
        self.server.tool("stella_read_records",type="indexed_file_text",record_id=2)
        self.tool_result(False)
        with self.fixture.get_db() as conn:
            conn.execute("UPDATE case_manager_local_file_index SET case_id=3 WHERE id=1")
        self.server.tool("stella_read_records",type="indexed_file_text",record_id=1)
        self.tool_result(False)
        self.server.tool("stella_submit_task",task_id=self.key,result="模拟报告")
        self.assertEqual(self.tool_result()["state"],"done")

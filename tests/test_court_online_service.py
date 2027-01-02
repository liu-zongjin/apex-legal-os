import asyncio
import builtins
import datetime as dt
import httpx
import json
import os
import sqlite3
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from backend import court_online_service as court
from backend.case_automation import COURT_DOCUMENT_SUBDIR, bind_case_folder, ensure_case_automation_schema
from backend.judicial_automation import add_schema as add_judicial_automation_schema
from backend.judicial_automation import register_routes as register_judicial_automation_routes


class InstallationIsolationTests(unittest.TestCase):
    def test_trial_never_accesses_live_credentials(self):
        with patch.dict(os.environ, {'STELLA_SOURCE_ISOLATED_VERIFY': '1'}), patch.object(court, 'run_desktop') as run:
            self.assertEqual(court._read_secret_store()['accounts'], {})
            with self.assertRaises(court.CourtOnlineError):
                court._write_secret_store({})
            with self.assertRaises(court.CourtOnlineError):
                court._delete_secret()
            run.assert_not_called()


class LifecycleAppStub:
    def add_event_handler(self, event, callback):
        self.on_event(event)(callback)


class CourtAppStub(LifecycleAppStub):
    def __init__(self):
        self.routes, self.events = {}, {}
        self.state = types.SimpleNamespace()

    def post(self, path):
        return self._register(self.routes, path)

    get = delete = post

    def put(self, path):
        return self._register(self.routes, ("PUT", path))

    def on_event(self, event):
        return self._register(self.events, event)

    @property
    def scheduler(self):
        startup = self.events["startup"]
        return dict(zip(startup.__code__.co_freevars, startup.__closure__))["scheduler"].cell_contents

    @staticmethod
    def _register(handlers, key):
        def register(fn):
            handlers[key] = fn
            return fn
        return register


class CourtOnlineServiceTests(unittest.TestCase):
    def test_agent_patch_timeout_is_returned_to_the_readback_workflow(self):
        requests = []

        def respond(request):
            requests.append(request.method)
            raise httpx.ReadTimeout("fixture", request=request)

        async_client = httpx.AsyncClient
        with patch.object(court, "_read_secret", return_value={"session_token": "fixture-token"}), \
                patch.object(court.httpx, "AsyncClient", side_effect=lambda **kwargs: async_client(
                    transport=httpx.MockTransport(respond), **kwargs)), \
                patch.object(court.asyncio, "sleep", return_value=None):
            with self.assertRaises(court.CourtOnlineError) as caught:
                asyncio.run(court.automated_filing_api_call("PATCH", "/yzw-zxfw-lafw/api/v3/layy/dlr", {"id": "row"}))
        self.assertEqual(caught.exception.status_code, 504)
        self.assertEqual(requests, ["PATCH"])

    def test_execution_manual_entry_metadata_is_read_only(self):
        paths = [
            "/yzw-zxfw-lafw/api/v3/pz/fy/fixture-court",
            "/yzw-zxfw-ajfw/api/v1/ajxx/%EF%BC%882026%EF%BC%89%E7%B2%A401%E6%B0%91%E7%BB%882%E5%8F%B7",
            "/yzw-zxfw-lafw/api/v3/layy/code",
        ]
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json={"code": 200, "data": None})

        async_client = httpx.AsyncClient

        async def run():
            for path in paths:
                self.assertIsNone(await court.automated_filing_api_call("GET", path))
                with self.assertRaisesRegex(court.CourtOnlineError, "仅支持读取"):
                    await court.automated_filing_api_call("PATCH", path)
            with self.assertRaisesRegex(court.CourtOnlineError, "不允许调用"):
                await court.automated_filing_api_call("GET", paths[1] + "%2Fother")

        with patch.object(court, "_read_secret", return_value={"session_token": "fixture-token"}), \
                patch.object(court.httpx, "AsyncClient", side_effect=lambda **kwargs: async_client(
                    transport=httpx.MockTransport(respond), **kwargs)):
            asyncio.run(run())
        self.assertEqual([request.method for request in requests], ["GET"] * len(paths))
        self.assertEqual([request.url.raw_path.decode() for request in requests], ["/yzw" + path for path in paths])

    def test_execution_payment_profile_rejects_other_writes_and_redacts_official_error(self):
        base = "/yzw-zxfw-yhfw/api/v1/grxx/skzh"
        requests = []
        response_text = "被拒绝的示例账号 000100020003"

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json={"success": False, "message": response_text})

        async_client = httpx.AsyncClient

        async def run():
            with self.assertRaisesRegex(court.CourtOnlineError, "不允许调用"):
                await court.automated_filing_api_call("POST", base + "/del")
            with self.assertRaisesRegex(court.CourtOnlineError, "请求方法不受支持"):
                await court.automated_filing_api_call("PATCH", base + "/add")
            with self.assertRaises(court.CourtOnlineError) as rejected:
                await court.automated_filing_api_call("POST", base + "/add", {"skrzh": "000100020003"})
            self.assertNotIn("000100020003", rejected.exception.detail)

        with patch.object(court, "_read_secret", return_value={"session_token": "fixture-token"}), \
                patch.object(court.httpx, "AsyncClient", side_effect=lambda **kwargs: async_client(
                    transport=httpx.MockTransport(respond), **kwargs)):
            asyncio.run(run())
        self.assertEqual([(request.method, request.url.path) for request in requests], [("POST", "/yzw" + base + "/add")])

    def test_background_authentication_failure_waits_for_explicit_login(self):
        class FakePage:
            url = court.COURT_ORIGIN + "/zxfw/#/pages/pc/home/index"

            def is_closed(self):
                return False

            async def evaluate(self, script):
                return 401 if "fetch(" in script else secret.get("session_token", "")

        def closure(fn):
            return dict(zip(fn.__code__.co_freevars, fn.__closure__))

        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        startup = closure(app.events["startup"])
        scheduler = startup["scheduler"].cell_contents
        keepalive = closure(startup["keepalive_loop"].cell_contents)["keepalive_once"].cell_contents
        api = "/api/case-manager/court-online"
        settings = app.routes[api + "/settings"]
        sync = closure(app.routes[api + "/sync"])["sync_once"].cell_contents
        sync_impl = closure(sync)["_sync_once"].cell_contents
        login = app.routes[api + "/login"]
        launch = closure(login)["launch_requested_login"].cell_contents
        secret = {"account": "fixture-lawyer", "password": "fixture-password", "session_token": "fixture-token"}
        auth_actions = []

        async def expired(*_args, **_kwargs):
            raise court.HTTPException(status_code=401, detail="expired")

        async def expired_probe(*_args):
            return 401

        async def show_requested_browser():
            auth_actions.append("show")

        async def start_login():
            auth_actions.append("login")

        def clear_error():
            with self.get_db() as conn:
                conn.execute("UPDATE case_manager_court_online_settings SET last_error='' WHERE id=1")
                conn.commit()

        closure(sync_impl)["paged_rows"].cell_contents = expired
        closure(sync_impl)["backend_session_probe"].cell_contents = expired_probe
        closure(login)["show_requested_browser"].cell_contents = show_requested_browser
        closure(launch)["start_login"].cell_contents = start_login
        scheduler.update(browser_context=object(), browser_page=FakePage(), browser_visibility_requested=True)
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_court_online_settings SET enabled=1,auto_login_enabled=1 WHERE id=1")
            conn.commit()

        async def exercise():
            # Saved credentials and the obsolete setting still exist. A user's
            # previously revealed window must not be brought forward on expiry.
            self.assertTrue(settings()["session_active"])
            with self.assertRaises(court.HTTPException) as failure:
                await sync(False)
            self.assertEqual(failure.exception.status_code, 401)
            self.assertFalse(settings()["session_active"])
            self.assertIsNone(scheduler["login_task"])

            clear_error()
            await keepalive()
            self.assertFalse(settings()["session_active"])
            self.assertIn("登录官网", settings()["last_error"])
            self.assertIsNone(scheduler["login_task"])

            clear_error()
            scheduler.update(browser_context=None, browser_page=None)
            self.assertTrue((await sync(False))["needs_login"])
            self.assertIn("登录官网", settings()["last_error"])
            self.assertIsNone(scheduler["login_task"])

            clear_error()
            await keepalive()
            self.assertIn("登录官网", settings()["last_error"])
            self.assertIsNone(scheduler["login_task"])

            clear_error()
            secret.pop("session_token")
            scheduler.update(browser_context=object(), browser_page=FakePage())
            self.assertTrue((await sync(True))["needs_login"])
            await keepalive()
            self.assertIsNone(scheduler["login_task"])
            self.assertEqual(auth_actions, [])

            self.assertTrue((await login())["ok"])
            await scheduler["login_task"]
            self.assertEqual(auth_actions, ["show", "login"])

        with patch.object(court, "_read_secret", return_value=secret), \
             patch.object(court, "_read_secret_store", return_value={}):
            asyncio.run(exercise())


    def setUp(self):
        # Python 3.8 下 IsolatedAsyncioTestCase 结束时会 set_event_loop(None)，
        # 而 register_court_online_service_routes 构造 asyncio.Lock() 需要当前循环；
        # 每个用例前恢复主线程事件循环，保证全量测试顺序无关。
        asyncio.set_event_loop(asyncio.new_event_loop())
        # Tests must not inherit the developer's real active court account from
        # the macOS Keychain. Keep all fixture rows inside the anonymous legacy scope.
        self.active_account_patch = patch.object(court, "_active_account_id", return_value="legacy")
        self.active_account_patch.start()
        # Status reads the account list separately, including when _read_secret is mocked.
        account_store = patch.object(court, "_read_secret_store", return_value={})
        account_store.start()
        self.addCleanup(account_store.stop)
        self.directory = tempfile.TemporaryDirectory()
        # Fallbacks must stay inside the same anonymous test profile too.
        temporary_root = Path(self.directory.name)
        self.storage_patch = patch.multiple(court, DATA_DIR=temporary_root / "court-service",
            DOWNLOAD_DIR=temporary_root / "downloads", PROFILE_DIR=temporary_root / "browser-profile",
            PROFILE_ACCOUNTS_DIR=temporary_root / "browser-profiles")
        self.storage_patch.start()
        self.db_path = Path(self.directory.name) / "apex.sqlite"
        self.connections = []

        def get_db():
            conn = sqlite3.connect(str(self.db_path))
            conn.row_factory = sqlite3.Row
            self.connections.append(conn)
            return conn
        self.get_db = get_db
        court._ensure_schema(self.get_db)

    def tearDown(self):
        self.storage_patch.stop()
        self.active_account_patch.stop()
        for conn in self.connections:
            conn.close()
        self.directory.cleanup()

    def test_home_record_summaries_are_account_scoped_and_read_only(self):
        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        with self.get_db() as conn:
            conn.executescript("""
                CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY, title TEXT);
                INSERT INTO case_manager_cases VALUES (3, '示例案件');
                CREATE TABLE case_manager_files(source_type TEXT, source_id INTEGER, case_id INTEGER);
                INSERT INTO case_manager_files VALUES ('court_online_attachment', 7, 3);
                INSERT INTO case_manager_court_online_records
                    (id,remote_id,account_id,kind,linked_case_id,stored_at,updated_at) VALUES
                    (1,'a','legacy','todo',3,'2026-12-10','2026-12-10'),
                    (2,'b','legacy','message',3,'2026-12-11','2026-12-11'),
                    (3,'c','legacy','delivery',3,'2026-12-12','2026-12-15'),
                    (4,'d','other','delivery',3,'2026-12-13','2026-12-13');
                INSERT INTO case_manager_court_online_attachments
                    (id,record_id,remote_id,filename,source_url,staging_path) VALUES
                    (7,3,'7','示例.pdf','private-url','private-path');
            """)
        listing = app.routes["/api/case-manager/court-online/records"]
        items = listing(home=True, page_size=1)["items"]
        self.assertEqual([r["id"] for r in items], [3, 1])
        self.assertEqual(items[0]["attachments"], [{"filename": "示例.pdf"}])
        self.assertEqual(items[0]["stored_at"], "2026-12-12")
        self.assertEqual(items[0]["case_archive_count"], 1)
        self.assertNotIn("raw_json", items[0])
        self.assertNotIn("chat_context_json", items[0])
        with self.get_db() as conn:
            self.assertEqual(conn.execute("SELECT SUM(unread) FROM case_manager_court_online_records").fetchone()[0], 4)

    def test_sync_job_reuses_running_task_and_reports_completion(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn): self.routes[path] = fn; return fn
                return deco
            get = put = post = delete = _register
            def on_event(self, _event): return lambda fn: fn

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        start = app.routes["/api/case-manager/court-online/sync/start"]
        status = app.routes["/api/case-manager/court-online/sync/status"]
        cells = dict(zip(start.__code__.co_freevars, start.__closure__))
        job_starter = cells["start_sync_job"].cell_contents
        job_cells = dict(zip(job_starter.__code__.co_freevars, job_starter.__closure__))
        calls = []

        async def exercise():
            entered = asyncio.Event()
            release = asyncio.Event()
            async def fake_sync(manual):
                calls.append(manual)
                entered.set()
                await release.wait()
                return {"ok": True, "added": 2}
            job_cells["sync_once"].cell_contents = fake_sync
            first = await start()
            await entered.wait()
            second = await start()
            self.assertTrue(first["running"] and second["running"])
            self.assertEqual(calls, [True])
            release.set()
            await job_cells["scheduler"].cell_contents["sync_job"]
            finished = await status()
            self.assertFalse(finished["running"])
            self.assertEqual(finished["result"]["added"], 2)

        asyncio.run(exercise())

    def test_paged_rows_stops_on_repeated_page_without_complete_snapshot(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn): self.routes[path] = fn; return fn
                return deco
            get = post = put = delete = _register
            def on_event(self, _event): return lambda fn: fn

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        sync = app.routes["/api/case-manager/court-online/sync"]
        sync_cells = dict(zip(sync.__code__.co_freevars, sync.__closure__))
        sync_once = sync_cells["sync_once"].cell_contents
        sync_once = dict(zip(sync_once.__code__.co_freevars, sync_once.__closure__))["_sync_once"].cell_contents
        sync_once_cells = dict(zip(sync_once.__code__.co_freevars, sync_once.__closure__))
        paged = sync_once_cells["paged_rows"].cell_contents
        paged_cells = dict(zip(paged.__code__.co_freevars, paged.__closure__))
        seen_pages = []

        async def fake_court_json(_client, _path, payload, method="POST"):
            seen_pages.append(payload["pageNo"])
            return [{"id": "same"}, {"id": "other"}]

        paged_cells["court_json"].cell_contents = fake_court_json

        async def exercise():
            rows, complete = await paged(None, "/example", {"pageSize": 2}, page_key="pageNo", size_key="pageSize")
            self.assertFalse(complete)
            self.assertEqual(len(rows), 2)
            self.assertEqual(seen_pages, [1, 2])

        asyncio.run(exercise())

    def test_sync_preserves_downloaded_attachment_when_official_detail_fails(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn): self.routes[path] = fn; return fn
                return deco
            get = post = put = delete = _register
            def on_event(self, _event): return lambda fn: fn

        class FakeClient:
            def __init__(self, **kwargs): self.headers = kwargs.get("headers", {})
            async def __aenter__(self): return self
            async def __aexit__(self, *_args): pass

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        sync_route = app.routes["/api/case-manager/court-online/sync"]
        sync_once = dict(zip(sync_route.__code__.co_freevars, sync_route.__closure__))["sync_once"].cell_contents
        sync_once = dict(zip(sync_once.__code__.co_freevars, sync_once.__closure__))["_sync_once"].cell_contents
        cells = dict(zip(sync_once.__code__.co_freevars, sync_once.__closure__))
        docs_mode = ["present"]

        async def fake_court_json(_client, path, payload=None, method="POST"):
            if "getSdList" in path:
                return [{"id": "delivery-1", "sdbh": "delivery-1", "title": "文书"}] if payload["sdzt"] == "1" else []
            if "getWsList" in path:
                if docs_mode[0] == "failure": raise RuntimeError("temporary failure")
                if docs_mode[0] == "empty": return []
                return [{"id": "document-1", "name": "通知书.pdf"}]
            return []

        async def token(): return "fixture-token"
        async def probe(_secret): return 200
        async def cookie(): return ""
        cells["settings"].cell_contents = lambda: {"enabled": True, "active_account_id": "legacy", "auto_login_enabled": False, "credentials_configured": False}
        cells["persist_browser_token"].cell_contents = token
        cells["backend_session_probe"].cell_contents = probe
        cells["browser_cookie_header"].cell_contents = cookie
        cells["court_json"].cell_contents = fake_court_json
        # paged_rows closes over the same request helper.
        paged = cells["paged_rows"].cell_contents
        dict(zip(paged.__code__.co_freevars, paged.__closure__))["court_json"].cell_contents = fake_court_json
        with patch.object(court, "_read_secret", return_value={"session_token": "fixture-token"}), \
             patch.object(court.httpx, "AsyncClient", FakeClient):
            asyncio.run(sync_once(True))
            with self.get_db() as conn:
                row = conn.execute("SELECT id FROM case_manager_court_online_attachments WHERE remote_id='document-1'").fetchone()
                self.assertIsNotNone(row)
                attachment_id = row[0]
                conn.execute("UPDATE case_manager_court_online_attachments SET staging_path='fixture.pdf',status='downloaded' WHERE id=?", (attachment_id,))
                conn.commit()
            docs_mode[0] = "failure"
            asyncio.run(sync_once(True))
            docs_mode[0] = "empty"
            asyncio.run(sync_once(True))
            with self.get_db() as conn:
                row = conn.execute("SELECT id,staging_path,status FROM case_manager_court_online_attachments WHERE remote_id='document-1'").fetchone()
            self.assertEqual(tuple(row), (attachment_id, "fixture.pdf", "downloaded"))

    def test_sync_refreshes_appointment_detail_when_official_update_time_changes(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn): self.routes[path] = fn; return fn
                return deco
            get = post = put = delete = _register
            def on_event(self, _event): return lambda fn: fn

        class FakeClient:
            def __init__(self, **kwargs): self.headers = kwargs.get("headers", {})
            async def __aenter__(self): return self
            async def __aexit__(self, *_args): pass

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        sync_route = app.routes["/api/case-manager/court-online/sync"]
        sync_once = dict(zip(sync_route.__code__.co_freevars, sync_route.__closure__))["sync_once"].cell_contents
        sync_once = dict(zip(sync_once.__code__.co_freevars, sync_once.__closure__))["_sync_once"].cell_contents
        cells = dict(zip(sync_once.__code__.co_freevars, sync_once.__closure__))
        revision = [1]
        detail_calls = []

        async def fake_court_json(_client, path, payload=None, method="POST"):
            if path.endswith("/api/v3/layy"):
                return [{"id": "appointment-1", "ajlb": "sp", "updateTime": str(revision[0]), "ajmc": "匿名案件"}] if payload.get("ajlb") == "sp" else []
            if "/layyxq/" in path:
                detail_calls.append(revision[0])
                return {"layy": {"ajmc": "匿名案件", "shyj": f"审核版本{revision[0]}"}}
            return []

        async def token(): return "fixture-token"
        async def probe(_secret): return 200
        async def cookie(): return ""
        cells["settings"].cell_contents = lambda: {"enabled": True, "active_account_id": "legacy", "auto_login_enabled": False, "credentials_configured": False}
        cells["persist_browser_token"].cell_contents = token
        cells["backend_session_probe"].cell_contents = probe
        cells["browser_cookie_header"].cell_contents = cookie
        cells["court_json"].cell_contents = fake_court_json
        paged = cells["paged_rows"].cell_contents
        dict(zip(paged.__code__.co_freevars, paged.__closure__))["court_json"].cell_contents = fake_court_json
        with patch.object(court, "_read_secret", return_value={"session_token": "fixture-token"}), \
             patch.object(court.httpx, "AsyncClient", FakeClient):
            asyncio.run(sync_once(True))
            asyncio.run(sync_once(True))
            revision[0] = 2
            asyncio.run(sync_once(True))
        self.assertEqual(detail_calls, [1, 2])
        with self.get_db() as conn:
            row = conn.execute("SELECT review_comment FROM case_manager_court_online_layy WHERE remote_id=?", (court._scoped_remote_id("legacy", "appointment-1"),)).fetchone()
        self.assertEqual(row[0], "审核版本2")

    def test_court_url_is_strictly_scoped(self):
        self.assertEqual(court._validate_court_url("https://zxfw.court.gov.cn/zxfw/"), "https://zxfw.court.gov.cn/zxfw/")
        for value in ("http://zxfw.court.gov.cn/", "https://example.com/", "file:///tmp/a"):
            with self.assertRaises(Exception):
                court._validate_court_url(value)

    def test_repeated_login_does_not_force_apex_front_or_hide_manual_chrome(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn):
                    self.routes[path] = fn
                    return fn
                return deco
            get = put = post = delete = _register
            def on_event(self, _event): return lambda fn: fn

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        commands = []
        created = []

        def skip_browser_login(coroutine):
            coroutine.close()
            created.append(True)
            return type("FakeTask", (), {"done": lambda self: False})()

        def record_activation(command, **_kwargs):
            commands.append(command)
            return type("Result", (), {"returncode": 0})()

        # A second click during manual CAPTCHA entry must leave both app
        # windows under the user's control.
        with patch.object(court.asyncio, "create_task", side_effect=skip_browser_login), \
             patch.object(court.shutil, "which", return_value="/usr/bin/osascript"), \
             patch.object(court.subprocess, "run", side_effect=record_activation):
            result = asyncio.run(app.routes["/api/case-manager/court-online/login"]())
            repeated = asyncio.run(app.routes["/api/case-manager/court-online/login"]())
        self.assertTrue(result["ok"])
        self.assertTrue(repeated["ok"])
        login = app.routes["/api/case-manager/court-online/login"]
        scheduler = dict(zip(login.__code__.co_freevars, login.__closure__))["scheduler"].cell_contents
        self.assertTrue(scheduler["browser_visibility_requested"])
        self.assertEqual(created, [True])
        self.assertEqual(commands, [])

    def test_add_court_accounts_preserves_existing_logins_and_rejects_overwrites(self):
        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        api = "/api/case-manager/court-online"
        save = app.routes["PUT", api + "/settings"]
        switch = app.routes[api + "/accounts/switch"]
        clear = app.routes[api + "/credentials"]
        app.state.pause_court_dossier_jobs = AsyncMock()
        store = {}
        def read():
            return json.loads(json.dumps(store))

        async def exercise():
            first = await save({"account": "first", "password": "original", "baidu_api_key": "shared"})
            original = first["active_account_id"]
            court._write_secret({**court._read_secret(), "session_token": "session"})
            first_profile = court._profile_dir_for_active_account()
            first_profile.mkdir()
            for index in range(12):
                result = await save({"account": f"extra-{index}", "password": "new-password", "add_account": True})
                self.assertEqual(len(result["accounts"]), index + 2)
                self.assertEqual(result["account"], f"extra-{index}")
                self.assertEqual(sum(a["active"] for a in result["accounts"]), 1)
                self.assertNotIn("new-password", json.dumps(result))
                self.assertNotIn("session_token", result)
                self.assertNotIn("session_token", court._read_secret())
            current = result["active_account_id"]
            before = read()
            for body, code in [
                ({"add_account": True, "account": " first ", "password": "changed"}, 409),
                ({"add_account": True, "account": "extra-11", "password": "changed"}, 409),
                ({"add_account": True, "account": "missing-password"}, 422),
                ({"expected_account_id": original, "password": "changed"}, 409),
            ]:
                with self.assertRaises(court.HTTPException) as error:
                    await save(body)
                self.assertEqual(error.exception.status_code, code)
                self.assertEqual(store, before)
            self.assertEqual(app.state.pause_court_dossier_jobs.await_count, 13)
            await switch({"account_id": original})
            await save({"expected_account_id": original, "password": ""})
            self.assertEqual(court._read_secret()["password"], "original")
            self.assertEqual(court._read_secret()["session_token"], "session")
            self.assertEqual(court._read_secret()["baidu_api_key"], "shared")
            await switch({"account_id": current})
            last_profile = court._profile_dir_for_active_account()
            last_profile.mkdir()
            with self.assertRaises(court.HTTPException):
                await clear(original)
            await clear(current)
            self.assertNotIn(current, store["accounts"])
            self.assertEqual(len(store["accounts"]), 12)
            self.assertFalse(last_profile.exists())
            self.assertTrue(first_profile.exists())
            self.assertEqual(store["accounts"][original]["password"], "original")

        with patch.object(court, "_read_secret_store", side_effect=read), \
             patch.object(court, "_write_secret_store", side_effect=store.update), \
             patch.object(court, "_active_account_id", side_effect=lambda: store.get("active_account_id", "legacy")):
            asyncio.run(exercise())

    def test_switch_account_preempts_login_and_sync_before_changing_credentials(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn): self.routes[path] = fn; return fn
                return deco
            get = put = post = delete = _register
            def on_event(self, _event): return lambda fn: fn

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        switch = app.routes["/api/case-manager/court-online/accounts/switch"]
        cells = dict(zip(switch.__code__.co_freevars, switch.__closure__))
        scheduler = cells["scheduler"].cell_contents
        transition = cells["changing_account"].cell_contents.__wrapped__
        transition_cells = dict(zip(transition.__code__.co_freevars, transition.__closure__))
        store = {"active_account_id": "legacy", "accounts": {"legacy": {}, "other": {"account": "anonymous"}}}
        events = []

        async def exercise():
            async def syncing():
                async with scheduler["sync_lock"]:
                    scheduler["sync_tasks"].add(asyncio.current_task())
                    try: await asyncio.sleep(100)
                    finally: events.append("sync-stopped")
            async def logging_in():
                try: await asyncio.sleep(100)
                finally: events.append("login-stopped")
            scheduler["sync_job"] = asyncio.create_task(syncing())
            scheduler["login_task"] = asyncio.create_task(logging_in())
            await asyncio.sleep(0)
            async def close():
                self.assertFalse(scheduler["sync_lock"].locked() and not scheduler["account_switching"])
                self.assertEqual(store["active_account_id"], "legacy")
                self.assertTrue(scheduler["sync_job"] is None)
                events.append("closed")
            transition_cells["close_active_browser_session"].cell_contents = close
            cells["settings"].cell_contents = lambda: {"active_account_id": store["active_account_id"]}
            def write(updated):
                self.assertEqual(set(events), {"sync-stopped", "login-stopped", "closed"})
                store.update(updated)
            with patch.object(court, "_read_secret_store", side_effect=lambda: dict(store)), patch.object(court, "_write_secret_store", side_effect=write):
                result = await asyncio.wait_for(switch({"account_id": "other"}), 1)
            self.assertEqual(result["active_account_id"], "other")
            self.assertFalse(scheduler["account_switching"])
            self.assertIsNone(scheduler["sync_result"])
        asyncio.run(exercise())

    def test_manual_browser_launch_flags_keep_window_visible(self):
        for background in (True, False):
            args = court._court_browser_launch_args(background=background, visible=True)
            self.assertNotIn("--start-minimized", args)
            self.assertFalse(any(arg.startswith("--window-position=-") for arg in args))
            self.assertIn("--start-minimized", court._court_browser_launch_args(background=background))

    def test_restore_ignores_partial_or_untrusted_browser_endpoint(self):
        court.PROFILE_DIR.mkdir()
        port_file = court.PROFILE_DIR / "DevToolsActivePort"
        path = "/devtools/browser/00000000-0000-0000-0000-000000000001"
        for contents in ("9222", "0\n" + path, "65536\n" + path,
                         "9222\n/devtools/page/test", "9222\n" + path + "?other"):
            port_file.write_text(contents, encoding="ascii")
            self.assertEqual(court._court_browser_endpoint(court.PROFILE_DIR), "")
        port_file.write_text("9222\n" + path, encoding="ascii")
        self.assertEqual(court._court_browser_endpoint(court.PROFILE_DIR), "ws://127.0.0.1:9222" + path)

    def test_shutdown_disconnects_from_user_window_without_closing_any_tabs(self):
        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        scheduler = app.scheduler
        browser = types.SimpleNamespace(is_connected=lambda: True, new_browser_cdp_session=AsyncMock())
        context = types.SimpleNamespace(browser=browser, close=AsyncMock(), pages=[object(), object()])
        driver = types.SimpleNamespace(stop=AsyncMock())
        scheduler.update(browser_context=context, browser_page=context.pages[0], playwright=driver,
                         browser_visibility_requested=True)
        with patch.object(court, "_profile_dir_for_active_account", return_value=court.PROFILE_DIR), \
                patch.object(court, "run_desktop") as run:
            asyncio.run(app.events["shutdown"]())
        context.close.assert_not_awaited()
        browser.new_browser_cdp_session.assert_not_awaited()
        run.assert_not_called()
        driver.stop.assert_awaited_once()
        self.assertIsNone(scheduler["browser_context"])

    def test_cache_cleanup_leaves_user_window_and_pending_login_alone(self):
        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        scheduler = app.scheduler
        context = types.SimpleNamespace(close=AsyncMock(), pages=[object()])

        async def exercise():
            login = asyncio.create_task(asyncio.sleep(60))
            scheduler.update(browser_context=context, browser_page=context.pages[0],
                             browser_on_screen=True, login_task=login)
            with self.assertRaisesRegex(RuntimeError, "手动关闭"):
                await app.state.prepare_court_browser_runtime_cache_cleanup()
            self.assertFalse(login.done())
            login.cancel()
            await asyncio.gather(login, return_exceptions=True)
            with self.assertRaisesRegex(RuntimeError, "手动关闭"):
                await app.state.prepare_court_browser_runtime_cache_cleanup()
            self.assertIs(scheduler["browser_context"], context)
            context.close.assert_not_awaited()

        asyncio.run(exercise())

    def test_cache_cleanup_aborts_on_close_error_and_preserves_browser_for_retry(self):
        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        scheduler = app.scheduler
        session = types.SimpleNamespace(send=AsyncMock(side_effect=OSError("fixture")))
        browser = types.SimpleNamespace(is_connected=lambda: True,
                                        new_browser_cdp_session=AsyncMock(return_value=session))
        context = types.SimpleNamespace(browser=browser, pages=[object()])
        driver = types.SimpleNamespace(stop=AsyncMock())
        scheduler.update(browser_context=context, browser_page=context.pages[0], playwright=driver)

        async def exercise():
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, "手动关闭"):
                    async with app.state.court_browser_cache_cleanup_context():
                        self.fail("must not touch caches after a failed close")
                self.assertIs(scheduler["browser_context"], context)
                self.assertIs(scheduler["browser_page"], context.pages[0])
                self.assertIs(scheduler["playwright"], driver)
                self.assertFalse(scheduler["sync_lock"].locked())
                self.assertFalse(scheduler["browser_lock"].locked())
            self.assertEqual(session.send.await_count, 2)
            session.send.assert_awaited_with("Browser.close")
            # Acknowledging the command without disconnecting is not enough.
            session.send.side_effect = None
            with patch.object(court.asyncio, "timeout", return_value=asyncio.timeout(0.01)):
                with self.assertRaisesRegex(RuntimeError, "退出超时"):
                    async with app.state.court_browser_cache_cleanup_context():
                        self.fail("must wait for the browser to exit")
            self.assertIs(scheduler["browser_context"], context)
            driver.stop.assert_not_awaited()

        asyncio.run(exercise())

    def test_cache_cleanup_checks_unattached_and_other_account_browsers(self):
        import psutil

        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        other = court.PROFILE_ACCOUNTS_DIR / "acct_0123456789abcdef"
        other.mkdir()
        # A normal exit can leave the endpoint file behind.
        (other / "DevToolsActivePort").write_text(
            "9222\n/devtools/browser/00000000-0000-0000-0000-000000000001", encoding="ascii")
        browser = Mock(info={})

        async def exercise():
            guard = app.state.court_browser_cache_cleanup_context
            self.assertIsNone(app.scheduler["browser_context"])
            for name, flags in (
                    ("Google Chrome", [f"--user-data-dir={court.PROFILE_DIR}"]),
                    ("Chromium", ["--user-data-dir", str(other)]),
                    ("chrome.exe", [f'--user-data-dir="{other}"']),
                    ("msedge.exe", ["--user-data-dir", str(court.PROFILE_ACCOUNTS_DIR / "legacy")])):
                browser.info["name"] = name
                browser.cmdline.return_value = [name, *flags]
                with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, "手动关闭"):
                    async with guard():
                        self.fail("must not touch the cache of an unattached court browser")
            for unrelated in (str(court.PROFILE_DIR) + "-other", other / "Default", other.parent / "invalid"):
                browser.cmdline.return_value = ["msedge.exe", f"--user-data-dir={unrelated}"]
                async with guard():
                    pass
            browser.cmdline.side_effect = psutil.AccessDenied(42)
            with self.assertRaisesRegex(RuntimeError, "无法确认"):
                async with guard():
                    self.fail("must not assume an unreadable process is stopped")

        with patch.object(psutil, "process_iter", return_value=[browser]):
            asyncio.run(exercise())

    def test_cache_cleanup_holds_browser_until_files_are_removed(self):
        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        scheduler = app.scheduler
        driver = types.SimpleNamespace(stop=AsyncMock())
        session = types.SimpleNamespace(send=AsyncMock())
        browser = types.SimpleNamespace(is_connected=lambda: not session.send.await_count,
                                        new_browser_cdp_session=AsyncMock(return_value=session))
        context = types.SimpleNamespace(browser=browser, pages=[object()])
        scheduler.update(browser_context=context, browser_page=context.pages[0], playwright=driver)

        async def exercise():
            guard = app.state.court_browser_cache_cleanup_context
            for lock in ("sync_lock", "browser_lock"):
                async with scheduler[lock]:
                    with self.assertRaisesRegex(RuntimeError, "使用中"):
                        async with guard():
                            self.fail("a busy browser must be skipped")
            session.send.assert_not_awaited()
            async with guard():
                session.send.assert_awaited_once_with("Browser.close")
                driver.stop.assert_awaited_once()
                self.assertIsNone(scheduler["browser_context"])
                self.assertTrue(scheduler["browser_lock"].locked())
                for route in ("login", "browser/reveal"):
                    with self.assertRaises(court.HTTPException) as error:
                        await app.routes["/api/case-manager/court-online/" + route]()
                    self.assertEqual(error.exception.status_code, 409)
                self.assertIsNone(scheduler["login_task"])
                self.assertFalse(scheduler["browser_visibility_requested"])
            self.assertFalse(scheduler["sync_lock"].locked())
            self.assertFalse(scheduler["browser_lock"].locked())

        # The browser may still be flushing its files after CDP disconnects.
        exiting = Mock(info={"name": "Google Chrome"})
        exiting.cmdline.return_value = ["chrome", f"--user-data-dir={court.PROFILE_DIR}"]
        with patch("psutil.process_iter", side_effect=([exiting], [])) as processes:
            asyncio.run(asyncio.wait_for(exercise(), 1))
            self.assertEqual(processes.call_count, 2)

    @unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated Chromium opt-in")
    def test_browser_tabs_and_unsaved_content_survive_service_restart(self):
        from playwright.async_api import async_playwright

        async def exercise():
            # Only the bundled test binary and a disposable profile, never system Chrome.
            profile = court.PROFILE_DIR
            profile.mkdir()
            async with async_playwright() as playwright:
                # Direct CDP startup bypasses Playwright's normal test keychain
                # flags. Keep this disposable profile off the macOS login keychain.
                process = await asyncio.create_subprocess_exec(
                    playwright.chromium.executable_path, "--headless=new", "--disable-background-networking",
                    "--use-mock-keychain", "--password-store=basic",
                    "--no-first-run", "--no-default-browser-check", "--remote-debugging-port=0",
                    "--user-data-dir=" + str(profile), "about:blank",
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                try:
                    for _ in range(100):
                        if court._court_browser_endpoint(profile):
                            break
                        await asyncio.sleep(0.1)
                    endpoint = court._court_browser_endpoint(profile)
                    self.assertTrue(endpoint)
                    browser = await playwright.chromium.connect_over_cdp(endpoint)
                    context = browser.contexts[0]
                    await context.route("http://court.test/**", lambda route: route.fulfill(
                        content_type="text/html", body="<textarea></textarea>"))
                    main = context.pages[0]
                    await main.goto("http://court.test/cases")
                    material = await context.new_page()
                    await material.goto("http://court.test/reading#page=17")
                    await material.fill("textarea", "尚未保存的笔记")
                    for restart in range(2):
                        app = CourtAppStub()
                        court.register_court_online_service_routes(app, self.get_db)
                        await app.events["startup"]()
                        try:
                            self.assertIsNotNone(app.scheduler["browser_context"])
                            if restart == 0:
                                await main.close()
                                await app.routes["/api/case-manager/court-online/browser/reveal"]()
                            else:
                                self.assertEqual(app.scheduler["browser_page"].url, material.url)
                            self.assertIsNone(app.scheduler["login_task"])
                        finally:
                            await app.events["shutdown"]()
                        self.assertTrue(browser.is_connected())
                        self.assertEqual(context.pages, [material])
                        self.assertEqual(material.url, "http://court.test/reading#page=17")
                        self.assertEqual(await material.input_value("textarea"), "尚未保存的笔记")
                    # Only a deliberate logout should end this dedicated browser.
                    app = CourtAppStub()
                    court.register_court_online_service_routes(app, self.get_db)
                    await app.events["startup"]()
                    try:
                        disconnected = asyncio.Event()
                        browser.once("disconnected", lambda _: disconnected.set())
                        with patch.object(court, "_write_secret"):
                            await app.routes["/api/case-manager/court-online/logout"]()
                        await asyncio.wait_for(asyncio.gather(process.wait(), disconnected.wait()), 10)
                    finally:
                        await app.events["shutdown"]()
                finally:
                    if process.returncode is None:
                        process.terminate()
                    await process.wait()

        with patch.dict(os.environ, {"COURT_ONLINE_SCHEDULER_DISABLED": "0"}), \
                patch.object(court, "COURT_ORIGIN", "http://court.test"), \
                patch.object(court, "_read_secret", return_value={}), \
                patch.object(court, "_read_secret_store", return_value={}), \
                patch.object(court, "_profile_dir_for_active_account", return_value=court.PROFILE_DIR), \
                patch.object(court, "_browser_executable", return_value=""), \
                patch.object(court, "_browser_profile_is_frontmost", return_value=True), \
                patch.object(court, "run_desktop", side_effect=AssertionError("unexpected desktop command")):
            asyncio.run(exercise())

    def test_logout_cancels_in_progress_login_before_closing_browser(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn): self.routes[path] = fn; return fn
                return deco
            get = put = post = delete = _register
            def on_event(self, _event): return lambda fn: fn

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        logout = app.routes["/api/case-manager/court-online/logout"]
        cells = dict(zip(logout.__code__.co_freevars, logout.__closure__))
        scheduler = cells["scheduler"].cell_contents
        observed = []

        async def close_browser(): observed.append("closed")
        cells["close_active_browser_session"].cell_contents = close_browser

        async def exercise():
            task = asyncio.create_task(asyncio.sleep(100))
            scheduler["login_task"] = task
            with patch.object(court, "_read_secret", return_value={"session_token": "fixture-token"}), \
                 patch.object(court, "_write_secret"):
                result = await logout()
            self.assertTrue(task.cancelled())
            self.assertIsNone(scheduler["login_task"])
            self.assertEqual(observed, ["closed"])
            self.assertTrue(result["ok"])

        asyncio.run(exercise())

    def test_reveal_logged_in_browser_preserves_current_material_without_refocusing_apex(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn):
                    self.routes[path] = fn
                    return fn
                return deco
            get = put = post = delete = _register
            def on_event(self, _event): return lambda fn: fn

        class FakeSession:
            def __init__(self): self.bounds = []
            async def send(self, method, params=None):
                if method == "Browser.getWindowForTarget": return {"windowId": 1}
                if method == "Browser.setWindowBounds": self.bounds.append(params["bounds"])
                return {}
            async def detach(self): pass

        class FakeContext:
            def __init__(self): self.session = FakeSession()
            async def new_cdp_session(self, _page): return self.session

        class FakePage:
            url = court.COURT_ORIGIN + "/zxfw/#/pages/pc/case-list/index"
            def __init__(self): self.visited = []; self.front_count = 0
            def is_closed(self): return False
            async def bring_to_front(self): self.front_count += 1
            async def goto(self, url, **_kwargs): self.visited.append(url)

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        reveal = app.routes["/api/case-manager/court-online/browser/reveal"]
        closure = dict(zip(reveal.__code__.co_freevars, (cell.cell_contents for cell in reveal.__closure__)))
        reveal.__closure__[reveal.__code__.co_freevars.index("settings")].cell_contents = lambda: {"session_active": True}
        context, page = FakeContext(), FakePage()
        closure["scheduler"].update(browser_context=context, browser_page=page)
        profile = Path(self.directory.name) / "court-profile"
        with patch.object(court, "_profile_dir_for_active_account", return_value=profile), \
             patch.object(court, "_browser_executable", return_value="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"), \
             patch.object(court, "_browser_profile_is_frontmost", return_value=True) as frontmost, \
             patch.object(court.subprocess, "run") as run:
            result = asyncio.run(reveal())
            stale_hide = asyncio.run(app.routes["/api/case-manager/court-online/browser/hide"]())
        self.assertTrue(result["ok"])
        self.assertTrue(stale_hide["deprecated"])
        self.assertEqual(context.session.bounds[0]["windowState"], "normal")
        self.assertEqual(len(context.session.bounds), 1)
        self.assertGreaterEqual(page.front_count, 1)
        self.assertEqual(page.visited, [])
        frontmost.assert_called_once_with(profile, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        run.assert_not_called()

    def test_browser_profile_frontmost_check_ignores_normal_chrome(self):
        profile = Path(self.directory.name) / "court-profile"
        executable = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        front_pid = [200]
        def process_result(command, **_kwargs):
            if command[0] == "pgrep":
                return types.SimpleNamespace(returncode=0, stdout="100\n200\n")
            if command[0] == "lsappinfo":
                return types.SimpleNamespace(returncode=0, stdout="ASN:0x0-0x200:" if command[1] == "front" else f"pid = {front_pid[0]}")
            pid = command[2]
            if command[-1] == "comm=":
                return types.SimpleNamespace(returncode=0, stdout=executable + "\n")
            args = executable + (f" --user-data-dir={profile}" if pid == "200" else " --profile-directory=Default")
            return types.SimpleNamespace(returncode=0, stdout=args + "\n")

        with patch.object(court.subprocess, "run", side_effect=process_result) as run:
            self.assertTrue(court._browser_profile_is_frontmost(profile, executable))
            front_pid[0] = 100
            self.assertFalse(court._browser_profile_is_frontmost(profile, executable))
        self.assertFalse(any(call.args[0][0] == "open" for call in run.call_args_list))

    def test_reveal_restores_saved_session_when_browser_was_closed(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn): self.routes[path] = fn; return fn
                return deco
            get = put = post = delete = _register
            def on_event(self, _event): return lambda fn: fn

        class FakePage:
            url = court.COURT_ORIGIN + "/zxfw/#/pagesGrxx"
            def is_closed(self): return False
            async def bring_to_front(self): pass
            async def goto(self, *_args, **_kwargs): pass

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        reveal = app.routes["/api/case-manager/court-online/browser/reveal"]
        cells = dict(zip(reveal.__code__.co_freevars, reveal.__closure__))
        scheduler = cells["scheduler"].cell_contents
        restored = []

        async def restore(existing_session_only=False):
            restored.append(existing_session_only)
            scheduler["browser_page"] = FakePage()

        cells["settings"].cell_contents = lambda: {"session_active": True}
        cells["start_login"].cell_contents = restore
        with patch.object(court, "_browser_profile_is_frontmost", return_value=True), \
             patch.object(court, "_profile_dir_for_active_account", return_value=Path(self.directory.name)), \
             patch.object(court, "_browser_executable", return_value="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
            # The restored page is enough for this branch; visibility is covered
            # by the separate logged-in-browser test above.
            cells["_set_browser_window_visibility"].cell_contents = lambda *_args, **_kwargs: asyncio.sleep(0, result=True)
            result = asyncio.run(reveal())
        self.assertTrue(result["ok"])
        self.assertEqual(restored, [True])

    def test_login_reaches_lawyer_role_after_loading_page(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn):
                    self.routes[path] = fn
                    return fn
                return deco
            get = put = post = delete = _register
            def on_event(self, _event): return lambda fn: fn

        class FakePage:
            url = "about:blank"
            lawyer_clicked = False
            @property
            def main_frame(self): return self
            def on(self, *_args): return None
            def is_closed(self): return False
            async def goto(self, url, **_kwargs): self.url = url
            async def wait_for_function(self, *_args, **_kwargs): return True
            async def evaluate(self, script):
                return "" if "localStorage" in script else True
            async def wait_for_timeout(self, _milliseconds):
                raise RuntimeError("stop after login form setup")
            def locator(self, selector): return FakeLocator(self, selector)
            def get_by_text(self, text, **_kwargs): return FakeLocator(self, text)

        class FakeLocator:
            def __init__(self, page, selector): self.page, self.selector = page, selector
            @property
            def first(self): return self
            def filter(self, **_kwargs): return self
            async def click(self, **_kwargs):
                if self.selector == "律师用户": self.page.lawyer_clicked = True
            async def fill(self, _value, **_kwargs): return None

        class FakeCDP:
            bounds = []
            async def send(self, method, *_args):
                if method == "Browser.setWindowBounds": self.bounds.append(_args[0]["bounds"])
                return {"windowId": 1} if method == "Browser.getWindowForTarget" else {}
            async def detach(self): return None

        class FakeContext:
            def __init__(self, page): self.pages = [page]
            async def new_page(self):
                self.pages.append(FakePage())
                return self.pages[-1]
            async def new_cdp_session(self, _page): return FakeCDP()
            async def route(self, *_args): return None
            def on(self, *_args): return None

        page = FakePage()
        page.url = court.COURT_ORIGIN + "/zxfw/#/pages/pc/case-list/index"
        context = FakeContext(page)
        class FakeManager:
            async def start(self): return type("Playwright", (), {"chromium": type("Chromium", (), {
                "launch_persistent_context": lambda self, *_args, **_kwargs: asyncio.sleep(0, result=context)
            })()})()

        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_court_online_settings SET ocr_enabled=0 WHERE id=1")
            conn.commit()
        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        login_route = app.routes["/api/case-manager/court-online/login"]
        launch_login = dict(zip(login_route.__code__.co_freevars, login_route.__closure__))["launch_requested_login"].cell_contents
        scheduler = dict(zip(launch_login.__code__.co_freevars, launch_login.__closure__))["scheduler"].cell_contents
        scheduler.update(browser_context=context, browser_page=page, browser_on_screen=True)

        async def exercise():
            await app.routes["/api/case-manager/court-online/login"]()
            pending = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
            await asyncio.gather(*pending, return_exceptions=True)

        with patch.object(court, "_read_secret", return_value={"account": "test-lawyer", "password": "test-password"}), \
             patch.object(court, "_profile_dir_for_active_account", return_value=Path(self.directory.name) / "profile"), \
             patch.object(court, "_browser_executable", return_value=""), \
             patch("playwright.async_api.async_playwright", return_value=FakeManager()), \
             patch.object(court.shutil, "which", return_value="/usr/bin/osascript"), \
             patch.object(court.subprocess, "run", return_value=type("Result", (), {"returncode": 0, "stdout": ""})()):
            asyncio.run(exercise())
        self.assertEqual(len(context.pages), 2)
        self.assertEqual(page.url, court.COURT_ORIGIN + "/zxfw/#/pages/pc/case-list/index")
        self.assertTrue(context.pages[1].lawyer_clicked)
        self.assertTrue(FakeCDP.bounds)
        self.assertTrue(all(bounds["windowState"] == "normal" for bounds in FakeCDP.bounds))

    def test_login_page_and_unbound_session_never_authorize_a_new_account(self):
        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        api = "/api/case-manager/court-online"
        status = app.routes[api + "/status"]
        sync = app.routes[api + "/sync"]
        original, current = court._account_id("first"), court._account_id("second")
        store = {"active_account_id": current, "accounts": {
            original: {"account": "first", "session_token": "old", "session_account_id": original},
            current: {"account": "second", "password": "fixture", "session_token": "old"},
        }}
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_court_online_settings SET session_logged_in_at=?, last_sync_at=?",
                         (court._now(), court._now()))
        page = types.SimpleNamespace(url=court.COURT_ORIGIN + "/zxfw/#/pagesGrxx/pc/login/index",
                                     is_closed=lambda: False, evaluate=AsyncMock(return_value="old"))
        async def exercise():
            self.assertFalse(status()["session_active"])
            self.assertFalse(status()["last_sync_at"])
            self.assertTrue((await sync())["needs_login"])
            app.scheduler.update(browser_page=page, browser_context=object())
            self.assertFalse(status()["session_active"])
            self.assertTrue((await sync())["needs_login"])
            page.evaluate.assert_not_awaited()
            with self.assertRaises(court.HTTPException) as error:
                await app.routes[api + "/browser/reveal"]()
            self.assertEqual(error.exception.status_code, 409)
            with self.assertRaises(court.CourtOnlineError):
                court._write_secret({"_account_id": original, "session_token": "stale"})
            store["accounts"][current].update(session_token="second-token", session_account_id=current)
            self.assertFalse(status()["session_active"])
            self.assertTrue((await sync())["needs_login"])
            page.url = court.COURT_ORIGIN + "/zxfw/#/pagesGrxx"
            self.assertTrue(status()["session_active"])
            # The page is on a valid portal URL, but its session belongs to the first login.
            with self.assertRaises(court.CourtOnlineError) as conflict:
                await sync()
            self.assertEqual(conflict.exception.status_code, 409)
            self.assertFalse(status()["session_active"])
            self.assertEqual(court._read_secret()["session_token"], "second-token")
        with patch.object(court, "_read_secret_store", return_value=store), \
             patch.object(court, "_write_secret_store") as write, patch.object(court.httpx, "AsyncClient") as client:
            asyncio.run(exercise())
            write.assert_not_called()
            client.assert_not_called()

    def test_duplicate_court_session_preserves_verified_owner_and_allows_fresh_login(self):
        store = {"active_account_id": "first", "accounts": {
            "first": {"account": "first", "session_token": "shared", "session_account_id": "first"},
            "second": {"account": "second", "session_token": "shared"},
        }}
        with patch.object(court, "_read_secret_store", side_effect=lambda: json.loads(json.dumps(store))), \
             patch.object(court, "_write_secret_store", side_effect=store.update):
            # A stale, unbound copy on a different profile cannot block the original login.
            self.assertEqual(court._read_secret()["session_token"], "shared")
            court._write_secret(court._read_secret())
            store["accounts"]["second"]["session_account_id"] = "second"
            self.assertNotIn("session_token", court._read_secret())
            store["active_account_id"] = "second"
            self.assertNotIn("session_token", court._read_secret())
            with self.assertRaises(court.CourtOnlineError):
                court._write_secret({"_account_id": "second", "session_token": "shared"})
            court._write_secret({"_account_id": "second", "session_token": "renewed"})
            self.assertEqual(court._read_secret()["session_token"], "renewed")
            store["active_account_id"] = "first"
            self.assertEqual(court._read_secret()["session_token"], "shared")

    def test_failed_login_does_not_report_old_token_as_active(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self): self.routes = {}
            def _register(self, path):
                def deco(fn):
                    self.routes[path] = fn
                    return fn
                return deco
            get = put = post = delete = _register
            def on_event(self, _event): return lambda fn: fn

        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_court_online_settings SET last_sync_at=?,last_error=? WHERE id=1",
                         (court._now(), "登录页加载失败"))
            conn.commit()
        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        with patch.object(court, "_read_secret", return_value={"session_token": "old-test-token"}):
            status = app.routes["/api/case-manager/court-online/status"]()
        self.assertFalse(status["session_active"])

        # A later network failure during synchronization must not turn a
        # recently verified login into a login failure in the floating panel.
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_court_online_settings SET last_error=? WHERE id=1",
                         ("同步失败：暂时无法解析法院域名",))
            conn.commit()
        with patch.object(court, "_read_secret", return_value={"session_token": "old-test-token"}):
            status = app.routes["/api/case-manager/court-online/status"]()
        self.assertTrue(status["session_active"])
        self.assertIn("同步失败", status["last_error"])

    def test_schema_deduplicates_records_and_keeps_attachments_separate(self):
        with self.get_db() as conn:
            conn.execute("""INSERT INTO case_manager_court_online_records
                (remote_id,kind,title,stored_at,updated_at) VALUES(?,?,?,?,?)""",
                ("notice-1", "message", "法院消息", court._now(), court._now()))
            record_id = conn.execute("SELECT id FROM case_manager_court_online_records").fetchone()[0]
            conn.execute("""INSERT INTO case_manager_court_online_attachments
                (record_id,remote_id,filename) VALUES(?,?,?)""", (record_id, "file-1", "裁定书.pdf"))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("""INSERT INTO case_manager_court_online_records
                    (remote_id,kind,title,stored_at,updated_at) VALUES(?,?,?,?,?)""",
                    ("notice-1", "message", "重复消息", court._now(), court._now()))

    def test_schema_extends_layy_with_detail_columns_and_audits_table(self):
        with self.get_db() as conn:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_court_online_layy)").fetchall()}
            for name in ("applicant", "apply_time", "submit_time", "judge", "filing_method",
                         "claim_amount", "lawsuit_request", "case_number", "cause_code",
                         "material_count", "material_time", "withdraw_time", "detail_json"):
                self.assertIn(name, columns, f"layy 缺少详情列 {name}")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("case_manager_court_online_layy_audits", tables)
            conn.execute("""INSERT INTO case_manager_court_online_layy(remote_id,case_name,status,category,first_seen,updated_at)
                VALUES('ly-d-1','测试预约','11800007-3','zx','2026-01-01','2026-01-01')""")
            layy_id = conn.execute("SELECT id FROM case_manager_court_online_layy").fetchone()[0]
            conn.execute("""INSERT INTO case_manager_court_online_layy_audits(layy_id,remote_id,shjg,shjg_text,review_comment,review_time,reviewer,created_at)
                VALUES(?,?,?,?,?,?,?,?)""", (layy_id, "a-1", "11800007-3", "审查不通过", "缺材料", "2026-01-02", "王丽娟", "2026-01-02"))
            conn.commit()
            row = conn.execute("SELECT * FROM case_manager_court_online_layy_audits WHERE layy_id=?", (layy_id,)).fetchone()
            self.assertEqual(row["shjg_text"], "审查不通过")
            self.assertEqual(row["reviewer"], "王丽娟")
            self.assertEqual(row["review_time"], "2026-01-02")

    def test_layy_snapshot_reconciliation_only_removes_successfully_refreshed_categories(self):
        """官网遗漏旧预约时，已成功刷新的分类要与官网列表一致。"""
        account_id = "legacy"
        with self.get_db() as conn:
            for remote_id, category in (("sp-current", "sp"), ("sp-stale", "sp"), ("zx-stale", "zx"), ("pc-unknown", "pc")):
                conn.execute(
                    """INSERT INTO case_manager_court_online_layy
                       (remote_id, account_id, category, case_name, first_seen, updated_at)
                       VALUES(?,?,?,?,?,?)""",
                    (f"{account_id}:{remote_id}", account_id, category, remote_id, "2026-09-09", "2026-09-09"),
                )
            stale_id = conn.execute(
                "SELECT id FROM case_manager_court_online_layy WHERE remote_id=?",
                (f"{account_id}:sp-stale",),
            ).fetchone()[0]
            conn.execute(
                """INSERT INTO case_manager_court_online_layy_audits
                   (layy_id, remote_id, created_at) VALUES(?,?,?)""",
                (stale_id, "audit-stale", "2026-09-09"),
            )
            removed = court._reconcile_layy_snapshot(
                conn,
                account_id,
                {
                    "sp": {f"{account_id}:sp-current"},
                    "zx": set(),
                    # The bankruptcy request failed, so it deliberately does
                    # not appear in the snapshot and must be preserved.
                },
            )
            self.assertEqual(removed, 2)
            remaining = {
                row[0] for row in conn.execute(
                    "SELECT remote_id FROM case_manager_court_online_layy ORDER BY remote_id"
                ).fetchall()
            }
            self.assertEqual(remaining, {f"{account_id}:pc-unknown", f"{account_id}:sp-current"})
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM case_manager_court_online_layy_audits").fetchone()[0],
                0,
            )

    def test_sensitive_values_are_not_rendered_in_status_text(self):
        self.assertEqual(court._redact_account("123"), "***")
        self.assertNotIn("12345678", court._redact_account("12345678"))
        self.assertEqual(court._safe_filename('../../坏:名.pdf'), "_.._坏_名.pdf")

    def test_document_filename_keeps_or_recovers_extension(self):
        self.assertEqual(court._document_filename("中山盈昌达", "pdf"), "中山盈昌达.pdf")
        self.assertEqual(court._document_filename("通知书.pdf", "pdf"), "通知书.pdf")
        self.assertEqual(court._document_filename("裁定书", "", "application/pdf"), "裁定书.pdf")

    def test_hearing_duplicates_from_legacy_and_account_scoped_ids_are_merged(self):
        """切换账号升级前后的三种内部 ID 只能保留一个开庭记录。"""
        account_id = "acct-test"
        with self.get_db() as conn:
            conn.executescript("""
                CREATE TABLE case_manager_hearings (id INTEGER PRIMARY KEY, source_key TEXT);
            """)
            for remote_id, linked_case_id in [
                ("case:court-1", None),
                ("case:sp:sp:court-1", 7),
                ("acct-test:case:sp:acct-test:sp:court-1", None),
            ]:
                conn.execute("""INSERT INTO case_manager_court_online_hearings
                    (remote_id,source,case_number,case_name,court_name,hearing_at,raw_json,linked_case_id,first_seen,updated_at,account_id)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (remote_id, "case_sp", "（2026）粤01民初1号", "测试案件", "测试法院", "2026-08-01 09:30",
                     '{"cbh":"court-1"}', linked_case_id, "2026-08-01", "2026-08-01", account_id))
            duplicate_id = conn.execute("SELECT MAX(id) FROM case_manager_court_online_hearings").fetchone()[0]
            conn.execute("INSERT INTO case_manager_hearings(source_key) VALUES(?)", (f"court-hearing:{duplicate_id}",))
            self.assertEqual(court._merge_duplicate_court_hearings(conn), 2)
            row = conn.execute("SELECT * FROM case_manager_court_online_hearings").fetchone()
            self.assertEqual(row["remote_id"], "acct-test:case:sp:court-1")
            self.assertEqual(row["linked_case_id"], 7)
            self.assertEqual(conn.execute("SELECT source_key FROM case_manager_hearings").fetchone()[0], f"court-hearing:{row['id']}")

    def delivery_preview_route(self):
        app = CourtAppStub()
        court.register_court_online_service_routes(app, self.get_db)
        with self.get_db() as conn:
            conn.execute("""INSERT INTO case_manager_court_online_records
                (id,remote_id,kind,delivery_status,linked_case_id,account_id,stored_at,updated_at)
                VALUES(1,'delivery-1','delivery','1',7,'legacy',?,?)""", (court._now(), court._now()))
            conn.execute("""INSERT INTO case_manager_court_online_attachments
                (id,record_id,remote_id,filename,extension,source_url)
                VALUES(1,1,'file-1','示例文书','pdf','https://fixture.aliyuncs.com/file.pdf')""")
        return app, app.routes["/api/case-manager/court-online/attachments/{attachment_id}/preview"]

    def test_delivery_preview_pages_do_not_download_archive_or_mark_read(self):
        import fitz

        app, preview = self.delivery_preview_route()
        app.scheduler["browser_context"] = types.SimpleNamespace(
            cookies=AsyncMock(return_value=[{"name": "fixture", "value": "cookie"}]))
        with fitz.open() as doc:
            doc.new_page(width=100, height=100)
            doc.new_page(width=100, height=200)
            pdf = doc.tobytes()
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(200, content=pdf, headers={"content-type": "application/pdf"})

        client = httpx.AsyncClient
        with patch.object(court, "_read_secret", return_value={"session_token": "fixture-token"}), \
                patch.object(court.httpx, "AsyncClient", side_effect=lambda **kwargs: client(
                    transport=httpx.MockTransport(respond), **kwargs)), patch.object(court, "store_case_file") as save:
            first = asyncio.run(preview(1))
            self.assertEqual(first.headers["x-preview-pages"], "2")
            token = first.headers["x-preview-id"]
            second = asyncio.run(preview(1, page=2, preview_id=token))
            self.assertEqual(second.media_type, "image/png")
            self.assertNotEqual(first.body, second.body)
            with patch.object(court, "_active_account_id", return_value="other"):
                with self.assertRaises(court.HTTPException) as missing:
                    asyncio.run(preview(1, page=2, preview_id=token))
                self.assertEqual(missing.exception.status_code, 404)
            save.assert_not_called()
        self.assertEqual([req.method for req in requests], ["GET"])
        self.assertNotIn("authorization", requests[0].headers)
        self.assertNotIn("cookie", requests[0].headers)
        self.assertEqual(list(court.DOWNLOAD_DIR.iterdir()), [])
        with self.get_db() as conn:
            attachment = conn.execute("SELECT status,staging_path,downloaded_at FROM case_manager_court_online_attachments").fetchone()
            record = conn.execute("SELECT unread,delivery_status FROM case_manager_court_online_records").fetchone()
        self.assertEqual(tuple(attachment), ("available", "", ""))
        self.assertEqual(tuple(record), (1, "1"))

    def test_delivery_preview_uses_local_copy_without_network(self):
        import fitz

        _, preview = self.delivery_preview_route()
        cached = Path(self.directory.name) / "saved.png"
        with fitz.open() as doc:
            cached.write_bytes(doc.new_page(width=50, height=50).get_pixmap().tobytes("png"))
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_court_online_attachments SET extension='png',staging_path=?", (str(cached),))
        with patch.object(court.httpx, "AsyncClient") as network, patch.object(court, "_read_secret") as secret:
            response = asyncio.run(preview(1))
            with patch.object(court, "_active_account_id", side_effect=["legacy", "other"]):
                with self.assertRaises(court.HTTPException) as switched:
                    asyncio.run(preview(1))
                self.assertEqual(switched.exception.status_code, 409)
            network.assert_not_called()
            secret.assert_not_called()
        self.assertEqual(response.body, cached.read_bytes())
        self.assertIn("no-store", response.headers["cache-control"])

    def test_delivery_preview_rejects_login_page_and_large_remote_files(self):
        from backend.attachment_preview import MAX_PREVIEW_BYTES

        app, preview = self.delivery_preview_route()
        app.scheduler["browser_context"] = types.SimpleNamespace(
            cookies=AsyncMock(return_value=[{"name": "fixture", "value": "cookie"}]))
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_court_online_attachments SET source_url='https://zxfw.court.gov.cn/file.pdf'")

        def respond(request):
            self.assertEqual(request.headers["authorization"], "fixture-token")
            self.assertEqual(request.headers["cookie"], "fixture=cookie")
            return httpx.Response(200, content=b"<html>login</html>", headers=headers)

        client = httpx.AsyncClient
        for headers, status in (({"content-type": "application/pdf"}, 502),
                                ({"content-length": str(MAX_PREVIEW_BYTES + 1)}, 413)):
            with patch.object(court, "_read_secret", return_value={"session_token": "fixture-token"}), \
                    patch.object(court.httpx, "AsyncClient", side_effect=lambda **kwargs: client(
                        transport=httpx.MockTransport(respond), **kwargs)), self.assertRaises(court.HTTPException) as error:
                asyncio.run(preview(1))
            self.assertEqual(error.exception.status_code, status)

    def test_download_uses_bound_case_folder_for_one_and_all_attachments(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self):
                self.routes = {}

            def _register(self, path):
                def deco(fn):
                    self.routes[path] = fn
                    return fn
                return deco

            def get(self, path): return self._register(path)
            def put(self, path): return self._register(path)
            def post(self, path): return self._register(path)
            def delete(self, path): return self._register(path)

            def on_event(self, _event):
                def deco(fn): return fn
                return deco

        class FakeResponse:
            content = b"%PDF-1.7\nexample"
            status_code = 200
            request = httpx.Request("GET", "https://zxfw.court.gov.cn/file.pdf")
            async def __aenter__(self): return self
            async def __aexit__(self, *_args): return None
            async def aiter_bytes(self): yield self.content
            headers = {"content-type": "application/pdf"}

            def raise_for_status(self):
                return None

        class FakeClient:
            async def __aenter__(self): return self
            async def __aexit__(self, *_args): return None
            def stream(self, _method, _url): return FakeResponse()

        ensure_case_automation_schema(self.get_db)
        case_root = Path(self.directory.name) / "bound-case"
        case_root.mkdir()
        stat = case_root.stat()
        with self.get_db() as conn:
            conn.execute("CREATE TABLE case_manager_cases (id INTEGER PRIMARY KEY, title TEXT)")
            conn.execute("INSERT INTO case_manager_cases(id,title) VALUES(7,'已关联案件')")
            conn.commit()
        bind_case_folder(self.get_db, 7, str(case_root), case_root, stat)
        with self.get_db() as conn:
            conn.execute("""INSERT INTO case_manager_court_online_records
                (remote_id,kind,title,linked_case_id,account_id,stored_at,updated_at)
                VALUES('delivery-1','delivery','电子送达',7,'legacy',?,?)""", (court._now(), court._now()))
            record_id = conn.execute("SELECT id FROM case_manager_court_online_records").fetchone()[0]
            for remote_id, filename in (("file-1", "送达文书一"), ("file-2", "送达文书二")):
                conn.execute("""INSERT INTO case_manager_court_online_attachments
                    (record_id,remote_id,filename,extension,source_url)
                    VALUES(?,?,?,?,?)""", (record_id, remote_id, filename, "pdf", "https://zxfw.court.gov.cn/file.pdf"))
            conn.commit()

        app = FakeApp()
        with patch.object(court, "_read_secret", return_value={"_account_id": "legacy"}), \
             patch.object(court.httpx, "AsyncClient", return_value=FakeClient()):
            court.register_court_online_service_routes(app, self.get_db)
            first_id = 1
            one = asyncio.run(app.routes["/api/case-manager/court-online/attachments/{attachment_id}/download"](first_id))
            all_result = asyncio.run(app.routes["/api/case-manager/court-online/records/{record_id}/download-all"](record_id))

        expected_dir = case_root / COURT_DOCUMENT_SUBDIR
        self.assertTrue(one["saved_to_case"])
        self.assertEqual(Path(one["path"]).parent, expected_dir)
        self.assertTrue(all(item["saved_to_case"] for item in all_result["results"]))
        self.assertEqual(len(list(expected_dir.iterdir())), 3)

    def test_automation_switches_leave_suggestions_and_confirm_actions_are_idempotent(self):
        from fastapi import FastAPI

        def closure(fn):
            return dict(zip(fn.__code__.co_freevars, fn.__closure__))

        root = Path(self.directory.name) / "case"
        root.mkdir()
        cached = Path(self.directory.name) / "cached.pdf"
        cached.write_bytes(b"%PDF-1.7\nfixture")
        hearing_at = (dt.datetime.now() + dt.timedelta(days=7)).strftime("%Y-%m-%d 09:30")
        with self.get_db() as conn:
            conn.executescript("""
                CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT,source_status TEXT);
                INSERT INTO case_manager_cases VALUES (7,'甲方公司与乙方公司合同争议','active');
                CREATE TABLE case_manager_case_numbers(case_id INTEGER,case_no TEXT,court TEXT);
                INSERT INTO case_manager_case_numbers VALUES (7,'（2026）粤01民初1号','示例法院');
                CREATE TABLE case_manager_parties(case_id INTEGER,name TEXT);
                INSERT INTO case_manager_parties VALUES (7,'甲方公司'),(7,'乙方公司');
                CREATE TABLE case_manager_hearings(id INTEGER PRIMARY KEY,case_id INTEGER,case_no TEXT,hearing_at TEXT,source_key TEXT);
                INSERT INTO case_manager_court_online_records
                    (id,remote_id,kind,case_number,account_id,stored_at,updated_at)
                    VALUES(1,'legacy:doc-1','delivery','（2026）粤01民初1号','legacy','2026-06-01','2026-06-01'),
                          (2,'legacy:doc-2','delivery','（2026）粤01民初1号','legacy','2026-06-01','2026-06-01');
            """)
            add_judicial_automation_schema(conn)
            conn.executemany("INSERT INTO case_manager_judicial_automation_settings VALUES(?,0)", [("court_hearings",), ("court_deliveries",)])
            conn.executemany("""INSERT INTO case_manager_court_online_attachments
                (record_id,remote_id,filename,staging_path) VALUES(?,?,'文书.pdf',?)""",
                [(1, "1", str(cached)), (2, "2", str(cached))])
            conn.execute("""INSERT INTO case_manager_court_online_attachments
                (record_id,remote_id,filename,source_url) VALUES(2,'3','补充文书.pdf','https://zxfw.court.gov.cn/third.pdf')""")
            conn.executemany("""INSERT INTO case_manager_court_online_hearings
                (id,remote_id,case_name,hearing_at,account_id,first_seen,updated_at) VALUES(?,?,?,?, 'legacy',?,?)""",
                [(1, "legacy:hearing-1", "甲方公司诉乙方公司合同纠纷", hearing_at, court._now(), court._now()),
                 (2, "legacy:hearing-2", "甲方公司诉乙方公司合同纠纷", hearing_at.replace("09:30", "10:30"), court._now(), court._now())])
            conn.commit()
        ensure_case_automation_schema(self.get_db)
        bind_case_folder(self.get_db, 7, str(root), root, root.stat())
        calendar = []

        def save_hearing(conn, item):
            return conn.execute("INSERT INTO case_manager_hearings(case_id,case_no,hearing_at,source_key) VALUES(?,?,?,?)",
                                (item["case_id"], item["case_no"], item["hearing_at"], item["source_key"])).lastrowid

        app = FastAPI()
        register_judicial_automation_routes(app, self.get_db)
        court.register_court_online_service_routes(app, self.get_db,
                                                  case_services={"save_hearing": save_hearing, "sync_hearing_calendar": calendar.append})
        endpoints = {route.endpoint.__name__: route.endpoint for route in app.routes}
        since = dt.datetime.fromisoformat(endpoints["read_delivery_archive_scope"]()["since"])
        with self.get_db() as conn:
            # All rows appear freshly synced, while only doc-2 was actually served after the cutoff.
            old = (since - dt.timedelta(days=90)).isoformat()
            conn.execute("UPDATE case_manager_court_online_records SET published_at=?,stored_at=? WHERE id=1",
                         (old, court._now()))
            conn.execute("UPDATE case_manager_court_online_records SET published_at=?,stored_at=? WHERE id=2",
                         ((since + dt.timedelta(seconds=1)).isoformat(), court._now()))
            conn.executemany("""INSERT INTO case_manager_court_online_records
                (id,remote_id,kind,case_number,published_at,account_id,stored_at,updated_at)
                VALUES(?,?,'delivery','（2026）粤01民初1号',?,'legacy',?,?)""",
                [(record_id, f"legacy:doc-{record_id}", stamp, court._now(), court._now())
                 for record_id, stamp in ((3, (since - dt.timedelta(days=7)).isoformat()), (4, old), (5, ""))])
            conn.executemany("""INSERT INTO case_manager_court_online_attachments
                (record_id,remote_id,filename,staging_path) VALUES(?,'1','文书.pdf',?)""",
                [(record_id, str(cached)) for record_id in (3, 4, 5)])
        sync = closure(closure(endpoints["sync"])["sync_once"].cell_contents)["_sync_once"].cell_contents
        process = closure(sync)
        auto_add = process["auto_add_hearings"].cell_contents
        auto_archive = process["auto_archive_deliveries"].cell_contents
        auto_link = process["auto_link_pending_records"].cell_contents
        archive_cells = closure(auto_archive)
        download_cells = closure(archive_cells["download_attachment"].cell_contents)
        reads = []

        async def fetch(item, _account_id):
            reads.append(item["id"])
            if len(reads) == 1:
                raise court.CourtOnlineError("暂时无法下载")
            return b"%PDF-1.7\nadditional fixture", "application/pdf"

        download_cells["fetch_attachment"].cell_contents = fetch
        with self.get_db() as conn:
            self.assertEqual(auto_link(conn, "legacy", automation_only=True), 0)
        self.assertEqual(auto_add("legacy"), 0)
        asyncio.run(auto_archive("legacy"))
        self.assertFalse((root / COURT_DOCUMENT_SUBDIR).exists())
        self.assertEqual(endpoints["list_court_hearings"]()["items"][0]["suggested_case_id"], 7)
        self.assertEqual(endpoints["list_records"](kind="delivery")["items"][0]["suggested_case_id"], 7)

        self.assertTrue(endpoints["confirm_hearing_reminder"](1, {"case_id": 7})["created"])
        self.assertFalse(endpoints["confirm_hearing_reminder"](1, {"case_id": 7})["created"])
        for _ in range(2):
            self.assertEqual(asyncio.run(endpoints["confirm_delivery_archive"](1, {"case_id": 7}))["saved"], 1)
        self.assertEqual(len(list((root / COURT_DOCUMENT_SUBDIR).iterdir())), 1)
        with self.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_judicial_automation_notices").fetchone()[0], 0)
            conn.execute("UPDATE case_manager_judicial_automation_settings SET enabled=1")
            self.assertEqual(auto_link(conn, "legacy", automation_only=True), 2)
            conn.commit()

        self.assertEqual(auto_add("legacy"), 1)
        self.assertEqual(auto_add("legacy"), 0)
        asyncio.run(auto_archive("legacy"))
        asyncio.run(auto_archive("legacy"))
        self.assertEqual(len(calendar), 2)
        self.assertEqual(reads, [3])
        self.assertEqual(len(list((root / COURT_DOCUMENT_SUBDIR).iterdir())), 2)
        with self.get_db() as conn:
            notices = conn.execute("SELECT kind,source,case_id,file_count FROM case_manager_judicial_automation_notices ORDER BY kind").fetchall()
            self.assertEqual([tuple(row) for row in notices], [("delivery", "court_online", 7, 1), ("hearing", "court_online", 7, 0)])
            conn.execute("UPDATE case_manager_files SET metadata_json='invalid historical metadata' WHERE source_id=1")
            conn.commit()
        archive_cells["archive_retry_after"].cell_contents[3] = 0
        asyncio.run(auto_archive("legacy"))
        self.assertEqual(reads, [3, 3])
        self.assertEqual(len(list((root / COURT_DOCUMENT_SUBDIR).iterdir())), 3)
        with self.get_db() as conn:
            self.assertEqual(conn.execute("SELECT file_count FROM case_manager_judicial_automation_notices WHERE kind='delivery'").fetchone()[0], 2)

        def archived_records():
            with self.get_db() as conn:
                return [row[0] for row in conn.execute(
                    "SELECT source_id FROM case_manager_judicial_automation_notices WHERE kind='delivery' ORDER BY source_id"
                )]

        self.assertEqual(archived_records(), [2])
        for scope, expected in (("recent", [2, 3]), ("all", [2, 3, 4, 5])):
            endpoints["save_delivery_archive_scope"]({"scope": scope})
            with self.get_db() as conn:
                auto_link(conn, "legacy", automation_only=True)
            asyncio.run(auto_archive("legacy"))
            asyncio.run(auto_archive("legacy"))
            self.assertEqual(archived_records(), expected)
        self.assertEqual(len(list((root / COURT_DOCUMENT_SUBDIR).iterdir())), 6)

    def test_missing_optional_finder_dependency_keeps_one_and_all_downloads_in_case(self):
        original_import = builtins.__import__
        attempts = []
        def unavailable(name, globals=None, locals=None, fromlist=(), level=0):
            if name == 'case_files' and level == 1:
                attempts.append(name)
                raise ModuleNotFoundError('anonymous missing optional search dependency', name='jieba')
            return original_import(name, globals, locals, fromlist, level)
        with patch('backend.case_automation.sys.platform', 'darwin'), patch('builtins.__import__', side_effect=unavailable):
            self.test_download_uses_bound_case_folder_for_one_and_all_attachments()
        self.assertTrue(attempts)
        self.assertEqual(list(court.DOWNLOAD_DIR.iterdir()), [])
        with self.get_db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM case_manager_files').fetchone()[0], 3)

    def test_probe_route_target_keeps_whitelist_and_drops_sensitive_query(self):
        target = court._probe_route_target(
            "https://zxfw.court.gov.cn/yzw-zxfw-xxfw/api/v1/znxx/list?pageNo=1&xxlb=1&zjhm=990000199001010070&sjh=13800000500")
        self.assertEqual(target, "https://zxfw.court.gov.cn/yzw-zxfw-xxfw/api/v1/znxx/list?xxlb=1")
        self.assertNotIn("110101", target)
        self.assertNotIn("13800000500", target)

    def test_probe_route_target_filters_non_gateway_and_static(self):
        self.assertEqual(court._probe_route_target("https://zxfw.court.gov.cn/zxfw/static/js/app.js"), "")
        self.assertEqual(court._probe_route_target("https://example.com/yzw-zxfw-xxfw/api/v1/znxx/list"), "")
        self.assertEqual(court._probe_route_target("https://zxfw.court.gov.cn/portal-chat/api/v1/chat/msgs?limit=100"),
                         "https://zxfw.court.gov.cn/portal-chat/api/v1/chat/msgs")

    def test_probe_route_record_aggregates_by_method_and_url(self):
        with self.get_db() as conn:
            court._record_probe_route(conn, "POST", "https://zxfw.court.gov.cn/yzw-zxfw-sdfw/api/v1/sdfw/getSdListByZjhmAndAhdmNew?pageNum=1&sdzt=1&ajbh=xxx", 200)
            court._record_probe_route(conn, "POST", "https://zxfw.court.gov.cn/yzw-zxfw-sdfw/api/v1/sdfw/getSdListByZjhmAndAhdmNew?pageNum=2&sdzt=1&ajbh=yyy", 200)
            conn.commit()
            rows = conn.execute("SELECT * FROM case_manager_court_online_probe_routes").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["hit_count"], 2)
        self.assertNotIn("ajbh", rows[0]["url"])

    def test_probe_route_body_keys_keeps_only_key_names(self):
        with self.get_db() as conn:
            court._record_probe_route(conn, "POST", "https://zxfw.court.gov.cn/yzw-zxfw-ajfw/api/v1/ajlist", 200,
                                      '{"pageNum":1,"pageSize":10,"zjhm":"990000199001010070","x":"abc"}')
            conn.commit()
            row = conn.execute("SELECT body_keys FROM case_manager_court_online_probe_routes").fetchone()
        self.assertEqual(row[0], "pageNum,pageSize,zjhm,x")
        self.assertNotIn("110101", row[0])

    def test_request_body_keys_handles_invalid_payloads(self):
        for raw in ("not-json", "", '{"ok":1}'):
            with self.get_db() as conn:
                keys = court._request_body_keys(type("R", (), {"post_data": raw})())
            if raw == '{"ok":1}':
                self.assertEqual(keys, "ok")
            else:
                self.assertEqual(keys, "")

    def test_case_and_layy_tables_upsert_idempotently(self):
        with self.get_db() as conn:
            for stage in ("正在审理", "已经结案"):
                conn.execute("""INSERT INTO case_manager_court_online_cases(remote_id,case_number,case_name,cause,business_type,court_name,judge,department,stage,adjudication,status,parties,filing_date,judgment_date,update_date,raw_json,first_seen,updated_at)
                    VALUES('c-1','（2026）粤01民初1号','测试案','合同纠纷','民事一审案件','广州市中级人民法院','示七某','民一庭',?, '',1,'甲,乙','2026-01-01','','2026-01-02','{}','2026-01-01','2026-01-02')
                    ON CONFLICT(remote_id) DO UPDATE SET stage=excluded.stage,updated_at=excluded.updated_at""", (stage,))
            conn.execute("""INSERT INTO case_manager_court_online_layy(remote_id,court_name,case_type,parties,case_name,status,cause,category,review_comment,filed_date,update_date,raw_json,first_seen,updated_at)
                VALUES('l-1','广州市白云区人民法院','首次执行案件','甲','执行案','11800007-100','','zx','','2026-08-01','2026-08-01','{}','2026-08-01','2026-08-01')""")
            conn.commit()
            cases = conn.execute("SELECT COUNT(*) FROM case_manager_court_online_cases").fetchone()[0]
            layy = conn.execute("SELECT COUNT(*) FROM case_manager_court_online_layy").fetchone()[0]
            stage = conn.execute("SELECT stage FROM case_manager_court_online_cases WHERE remote_id='c-1'").fetchone()[0]
        self.assertEqual(cases, 1)
        self.assertEqual(layy, 1)
        self.assertEqual(stage, "已经结案")

    def test_judgment_sync_uses_signed_delivery_time_and_updates_appeal(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend.case_manager import register_case_manager_routes
        from backend.database import connect_database
        from backend.database_bootstrap import init_db
        from backend.series_manager import register_series_manager_routes

        fixture_path = self.db_path.with_name('judgment.sqlite')

        def get_db():
            return connect_database(fixture_path, close_on_exit=True)

        init_db(fixture_path, get_db)
        app = FastAPI()
        services = register_case_manager_routes(app, get_db, Path(__file__).resolve().parents[1] / 'frontend')
        register_series_manager_routes(app, get_db, calendar_hooks=services)
        court.register_court_online_service_routes(app, get_db, case_services=services)
        client = TestClient(app)
        self.addCleanup(client.close)
        number = '（2026）粤01民初101号'
        created = client.post('/api/case-manager/cases', json={'title': '匿名案件', 'case_numbers': [{
            'case_no': number, 'first_filing_at': '2026-01-12', 'second_filing_at': '2026-06-01',
        }]})
        self.assertEqual(created.status_code, 200, created.text)
        case_id = created.json()['id']
        with get_db() as conn:
            row_id = conn.execute(
                """INSERT INTO case_manager_court_online_cases(remote_id,case_number,filing_date,judgment_date,raw_json,
                   first_seen,updated_at,account_id)
                   VALUES('anonymous-court-case',?,'2026-01-15','2026-01-31',?,'old','old','legacy')""",
                (number, json.dumps({'cah': number, 'dsxrq': '2026-02-10'})),
            ).lastrowid
            for remote, status, raw, account in (
                ('unsigned', '1', {'sdsj': '2026-02-01'}, 'legacy'),
                ('generic-date', '2', {'createTime': '2026-02-01'}, 'legacy'),
                ('other-account', '2', {'sdsj': '2026-02-03'}, 'another-account'),
            ):
                conn.execute(
                    """INSERT INTO case_manager_court_online_records(remote_id,kind,title,published_at,delivery_status,
                       case_number,raw_json,stored_at,updated_at,account_id)
                       VALUES (?,'delivery','民事判决书','2026-01-31',?,?,?,'old','old',?)""",
                    (remote, status, number, json.dumps(raw), account),
                )
            conn.commit()
        path = f'/api/case-manager/court-online/cases/{row_id}'
        detail = client.get(f'{path}/detail')
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()['filing_date'], '2026-01-15')
        with get_db() as conn:
            conn.execute('UPDATE case_manager_court_online_cases SET raw_json=? WHERE id=?', ('[]', row_id))
            conn.execute("UPDATE case_manager_court_online_records SET raw_json='malformed' WHERE remote_id='generic-date'")
            conn.commit()
        detail = client.get(f'{path}/detail')
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()['case_number'], number)
        self.assertEqual(detail.json()['filing_date'], '2026-01-15')
        self.assertEqual(detail.json()['served_date'], '')
        with patch.object(court, '_active_account_id', return_value='another-account'):
            unavailable = (
                client.get(f'{path}/detail'),
                client.get(f'{path}/sync-plan', params={'case_id': case_id}),
                client.post(f'{path}/sync', json={'case_id': case_id, 'fields': ['filing_at']}),
            )
        for result in unavailable:
            self.assertEqual(result.status_code, 404, result.text)
            self.assertEqual(result.json()['detail'], '官网案件记录不存在')
        with get_db() as conn:
            saved_filing_date = conn.execute(
                'SELECT first_filing_at FROM case_manager_case_numbers WHERE case_id=?', (case_id,),
            ).fetchone()[0]
            self.assertEqual(saved_filing_date, '2026-01-12')
            self.assertIsNone(conn.execute(
                "SELECT 1 FROM case_manager_audit_logs WHERE case_id=? AND action='synced'", (case_id,),
            ).fetchone())
        plan = client.get(f'{path}/sync-plan', params={'case_id': case_id})
        self.assertEqual(plan.status_code, 200, plan.text)
        self.assertFalse(any(field['key'] == 'judgment_at' for field in plan.json()['fields']))
        with get_db() as conn:
            conn.execute("UPDATE case_manager_court_online_records SET raw_json=? WHERE remote_id='generic-date'",
                         (json.dumps({'sdsj': '2026-02-01T16:05:00Z'}),))
            conn.commit()
        synced = client.post(f'{path}/sync', json={'case_id': case_id, 'fields': ['judgment_at']})
        self.assertEqual(synced.status_code, 200, synced.text)
        self.assertEqual(synced.json()['synced'], ['judgment_at'])
        detail = client.get('/api/case-manager/cases', params={'case_id': case_id})
        self.assertEqual(detail.status_code, 200, detail.text)
        case = detail.json()
        case_number, = case['case_numbers']
        self.assertEqual((case_number['first_filing_at'], case_number['first_judgment_served_at'], case_number['second_filing_at']),
                         ('2026-01-12', '2026-02-02', '2026-06-01'))
        appeal, = case['appeals']
        self.assertEqual(appeal['deadline_at'], '2026-02-24')

    def test_court_online_links_matches_by_link_and_normalized_case_number(self):
        from backend.case_manager import court_online_links
        with self.get_db() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS case_manager_cases (id INTEGER PRIMARY KEY, title TEXT);
                CREATE TABLE IF NOT EXISTS case_manager_case_numbers (id INTEGER PRIMARY KEY, case_id INTEGER, case_no TEXT);
                INSERT INTO case_manager_cases(id,title) VALUES(7,'广州某公司与某公司租赁合同纠纷一案');
                INSERT INTO case_manager_case_numbers(case_id,case_no) VALUES(7,'（2026）粤01民初1234号'),(7,'(2026)粤01民初1234号');
                INSERT INTO case_manager_court_online_cases(remote_id,case_number,case_name,linked_case_id,first_seen,updated_at)
                    VALUES('co-1','（2026）粤01民初1234号','官网案件一',7,'2026-01-01','2026-01-02');
                INSERT INTO case_manager_court_online_cases(remote_id,case_number,case_name,linked_case_id,first_seen,updated_at)
                    VALUES('co-2','（2025）粤01民初99号','官网案件二',NULL,'2026-01-01','2026-01-02');
                INSERT INTO case_manager_court_online_layy(remote_id,court_name,parties,case_name,status,first_seen,updated_at)
                    VALUES('ly-1','广州市中级人民法院','甲,乙','广州某公司与某公司租赁合同纠纷一案','11800007-100','2026-08-01','2026-08-01');
                INSERT INTO case_manager_court_online_layy(remote_id,court_name,parties,case_name,status,first_seen,updated_at)
                    VALUES('ly-2','白云区人民法院','丙','无关预约','11800007-100','2026-08-01','2026-08-01');
            """)
            conn.commit()
            case = {"id": 7, "title": "广州某公司与某公司租赁合同纠纷一案",
                    "case_numbers": [{"case_no": "（2026）粤01民初1234号"}, {"case_no": "(2026)粤01民初1234号"}]}
            result = court_online_links(conn, case)
        self.assertEqual(len(result["cases"]), 1)
        self.assertEqual(result["cases"][0]["case_number"], "（2026）粤01民初1234号")
        self.assertEqual(len(result["layy"]), 1)
        self.assertEqual(result["layy"][0]["case_name"], "广州某公司与某公司租赁合同纠纷一案")

    def test_my_cases_list_orders_linked_first_filing_date_then_closed_last(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self):
                self.routes = {}
            def _register(self, path):
                def deco(fn):
                    self.routes[path] = fn
                    return fn
                return deco
            def get(self, path):
                return self._register(path)
            def put(self, path):
                return self._register(path)
            def post(self, path):
                return self._register(path)
            def delete(self, path):
                return self._register(path)
            def on_event(self, _event):
                def deco(fn):
                    return fn
                return deco

        with self.get_db() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS case_manager_cases (id INTEGER PRIMARY KEY, title TEXT)")
            for i, (remote, linked, stage, filing, update) in enumerate([
                ("co-1", 1, "正在审理", "2026-01-01", "2026-01-02"),
                ("co-2", 2, "已经结案", "2026-02-01", "2026-02-02"),
                ("co-3", None, "正在审理", "2026-05-01", "2026-05-02"),
                ("co-4", None, "等待分派", "2026-03-01", "2026-03-02"),
                ("co-5", None, "已经归档", "2026-06-01", "2026-06-02"),
            ], start=1):
                conn.execute("INSERT INTO case_manager_cases(id,title) VALUES(?,?)", (i, f"本地案件{i}"))
                conn.execute("""INSERT INTO case_manager_court_online_cases
                    (remote_id,case_number,case_name,stage,linked_case_id,filing_date,update_date,first_seen,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (remote, f"（2026）粤01民初{i}号", f"官网案件{i}", stage, linked, filing, update, "2026-01-01", "2026-01-01"))
            conn.commit()

        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        handler = app.routes["/api/case-manager/court-online/cases"]
        result = handler()
        names = [item["case_name"] for item in result["items"]]
        self.assertEqual(names, ["官网案件1", "官网案件2", "官网案件3", "官网案件4", "官网案件5"])

    def test_legacy_case_rows_get_sp_prefix_on_schema_setup(self):
        with self.get_db() as conn:
            conn.execute("""INSERT INTO case_manager_court_online_cases
                (remote_id,case_number,case_name,first_seen,updated_at)
                VALUES('legacy-1','（2026）粤01民初1号','旧案件','2026-01-01','2026-01-01')""")
            conn.commit()
        court._ensure_schema(self.get_db)
        with self.get_db() as conn:
            row = conn.execute("SELECT remote_id,ajlb FROM case_manager_court_online_cases WHERE case_number='（2026）粤01民初1号'").fetchone()
        self.assertEqual(row[0], "legacy:sp:legacy-1")
        self.assertEqual(row[1], "sp")

    def test_cases_list_filters_by_ajlb(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self):
                self.routes = {}
            def _register(self, path):
                def deco(fn):
                    self.routes[path] = fn
                    return fn
                return deco
            def get(self, path):
                return self._register(path)
            def put(self, path):
                return self._register(path)
            def post(self, path):
                return self._register(path)
            def delete(self, path):
                return self._register(path)
            def on_event(self, _event):
                def deco(fn):
                    return fn
                return deco

        with self.get_db() as conn:
            for i, (remote, ajlb) in enumerate([("sp:c-1", "sp"), ("zx:c-2", "zx"), ("pc:c-3", "pc")], start=1):
                conn.execute("""INSERT INTO case_manager_court_online_cases
                    (remote_id,ajlb,case_number,case_name,first_seen,updated_at)
                    VALUES(?,?,?,?,?,?)""",
                    (remote, ajlb, f"（2026）粤01民初{i}号", f"官网案件{i}", "2026-01-01", "2026-01-01"))
            conn.commit()
        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        handler = app.routes["/api/case-manager/court-online/cases"]
        self.assertEqual([item["case_name"] for item in handler(ajlb="sp")["items"]], ["官网案件1"])
        self.assertEqual([item["case_name"] for item in handler(ajlb="zx")["items"]], ["官网案件2"])
        self.assertEqual([item["case_name"] for item in handler(ajlb="pc")["items"]], ["官网案件3"])
        self.assertEqual(len(handler()["items"]), 3)
        with self.assertRaises(Exception):
            handler(ajlb="bad")

    def test_status_reports_case_category_counts(self):
        class FakeApp(LifecycleAppStub):
            def __init__(self):
                self.routes = {}
            def _register(self, path):
                def deco(fn):
                    self.routes[path] = fn
                    return fn
                return deco
            def get(self, path):
                return self._register(path)
            def put(self, path):
                return self._register(path)
            def post(self, path):
                return self._register(path)
            def delete(self, path):
                return self._register(path)
            def on_event(self, _event):
                def deco(fn):
                    return fn
                return deco

        with self.get_db() as conn:
            for remote, kind in [("todo-1", "todo"), ("message-1", "message"), ("message-2", "message"), ("delivery-1", "delivery")]:
                conn.execute("""INSERT INTO case_manager_court_online_records
                    (remote_id,kind,title,stored_at,updated_at)
                    VALUES(?,?,?,?,?)""",
                    (remote, kind, "法院记录", "2026-01-01", "2026-01-01"))
            for remote, ajlb in [("sp:c-1", "sp"), ("sp:c-2", "sp"), ("zx:c-3", "zx"), ("pc:c-4", "pc")]:
                conn.execute("""INSERT INTO case_manager_court_online_cases
                    (remote_id,ajlb,case_number,case_name,first_seen,updated_at)
                    VALUES(?,?,?,?,?,?)""",
                    (remote, ajlb, f"（2026）粤01民初{remote}号", "案件", "2026-01-01", "2026-01-01"))
            for remote, category in [("layy-1", "sp"), ("layy-2", "sp"), ("layy-3", "zx"), ("layy-4", "pc")]:
                conn.execute("""INSERT INTO case_manager_court_online_layy
                    (remote_id,category,case_name,status,first_seen,updated_at)
                    VALUES(?,?,?,?,?,?)""",
                    (remote, category, "立案预约", "审核中", "2026-01-01", "2026-01-01"))
            conn.commit()
        app = FakeApp()
        court.register_court_online_service_routes(app, self.get_db)
        status = app.routes["/api/case-manager/court-online/status"]()
        self.assertEqual(status["record_count"], 4)
        self.assertEqual(status["todo_count"], 1)
        self.assertEqual(status["message_count"], 2)
        self.assertEqual(status["delivery_count"], 1)
        self.assertEqual(status["case_count"], 4)
        self.assertEqual(status["case_trial_count"], 2)
        self.assertEqual(status["execute_case_count"], 1)
        self.assertEqual(status["bankruptcy_case_count"], 1)
        # Schema setup merges business-identical appointments even when the
        # court returns different remote ids, so the duplicate trial row is one card.
        self.assertEqual(status["layy_count"], 3)
        self.assertEqual(status["layy_trial_count"], 1)
        self.assertEqual(status["layy_execute_count"], 1)
        self.assertEqual(status["layy_bankruptcy_count"], 1)

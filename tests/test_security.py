import asyncio
import base64
import hmac
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from backend import biometric_bridge, main
from backend.personal_center import register_personal_center_routes
from backend.pwa import PWA_SHELL_VERSION
from backend.security import (
    authenticate_access_credentials,
    check_basic_auth_header,
    check_session_cookie,
    create_session_token,
    complete_biometric_login_challenge,
    consume_biometric_login_ticket,
    create_biometric_login_challenge,
    is_biometric_login_enabled,
    is_local_access_trusted,
    is_loopback_client,
)


def _biometric_fixture_proof(runtime: Path, purpose: str, challenge: str) -> str:
    key = (runtime / "data" / ".native-biometric-key").read_bytes()
    return hmac.new(key, f"stella-biometric-v1:{purpose}:{challenge}".encode(), "sha256").hexdigest()


class LocalAccessSecurityTests(unittest.TestCase):
    def test_loopback_addresses_bypass_remote_authentication(self):
        self.assertTrue(is_loopback_client("127.0.0.1"))
        self.assertTrue(is_loopback_client("::1"))
        self.assertTrue(is_loopback_client("localhost"))

    def test_network_and_spoofed_values_are_not_loopback(self):
        self.assertFalse(is_loopback_client("192.0.2.1"))
        self.assertFalse(is_loopback_client("192.168.1.8"))
        self.assertFalse(is_loopback_client("127.0.0.1, 100.64.0.2"))
        self.assertFalse(is_loopback_client(None))

    def test_private_mode_keeps_loopback_connections_behind_login(self):
        with patch.dict("os.environ", {"LEGAL_KB_PRIVATE_MODE": "1"}):
            self.assertFalse(is_local_access_trusted("127.0.0.1"))
        with patch.dict("os.environ", {"LEGAL_KB_PRIVATE_MODE": "0"}):
            self.assertTrue(is_local_access_trusted("127.0.0.1"))

    @unittest.skipUnless(os.name == "posix", "native bridge requires POSIX key permissions")
    def test_biometric_login_proof_is_single_use(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"LEGAL_KB_RUNTIME_DIR": folder}):
            self.assertTrue(biometric_bridge.is_available())
            runtime = Path(folder)
            key_file = runtime / "data" / ".native-biometric-key"
            self.assertEqual(key_file.stat().st_mode & 0o777, 0o600)
            challenge = create_biometric_login_challenge()
            wrong_scope = _biometric_fixture_proof(runtime, "personal-center:verify", challenge)
            self.assertIsNone(complete_biometric_login_challenge(challenge, wrong_scope))
            proof = _biometric_fixture_proof(runtime, "login", challenge)
            ticket = complete_biometric_login_challenge(challenge, proof)
            self.assertTrue(ticket)
            self.assertIsNone(complete_biometric_login_challenge(challenge, proof))
            self.assertTrue(consume_biometric_login_ticket(ticket))
            self.assertFalse(consume_biometric_login_ticket(ticket))

    def test_biometric_login_rejects_an_invalid_bridge_secret(self):
        challenge = create_biometric_login_challenge()
        self.assertIsNone(complete_biometric_login_challenge(challenge, "not-the-native-shell"))

    @unittest.skipUnless(os.name == "posix", "native bridge requires POSIX key permissions")
    def test_biometric_key_publication_can_retry_after_interruption(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"LEGAL_KB_RUNTIME_DIR": folder}):
            path = Path(folder) / "data" / ".native-biometric-key"

            def interrupt(source, destination, **_options):
                self.assertEqual(destination, path)
                self.assertFalse(path.exists())
                self.assertEqual(Path(source).stat().st_size, 32)
                raise OSError("synthetic interruption before publication")

            with patch.object(biometric_bridge.os, "link", side_effect=interrupt):
                self.assertFalse(biometric_bridge.is_available())
            self.assertEqual(list(path.parent.iterdir()), [])
            self.assertTrue(biometric_bridge.is_available())
            self.assertEqual(list(path.parent.iterdir()), [path])

    @unittest.skipUnless(os.name == "posix", "native bridge requires POSIX key permissions")
    def test_biometric_key_rejects_shared_permissions_and_symlinks(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"LEGAL_KB_RUNTIME_DIR": folder}):
            path = Path(folder) / "data" / ".native-biometric-key"
            path.parent.mkdir()
            path.write_bytes(b"x" * 32)
            path.chmod(0o644)
            self.assertFalse(biometric_bridge.is_available())
            target = Path(folder) / "fixture-key"
            path.rename(target)
            target.chmod(0o600)
            path.symlink_to(target)
            self.assertFalse(biometric_bridge.is_available())

    def test_biometric_login_can_be_disabled_by_local_setting(self):
        with patch.dict("os.environ", {"LEGAL_KB_BIOMETRIC_LOGIN_ENABLED": "0"}):
            self.assertFalse(is_biometric_login_enabled())
        with patch.dict("os.environ", {"LEGAL_KB_BIOMETRIC_LOGIN_ENABLED": "yes"}):
            self.assertTrue(is_biometric_login_enabled())

    def test_access_password_accepts_unicode_after_persisting_the_private_setting(self):
        with tempfile.TemporaryDirectory() as directory:
            environment = Path(directory) / ".env.private"
            environment.write_text("KEEP=unchanged\nLEGAL_KB_ACCESS_PASSWORD=fixture-old\n", encoding="utf-8")
            with patch.dict("os.environ", {"LEGAL_KB_PRIVATE_ENV_PATH": str(environment),
                                          "LEGAL_KB_ACCESS_USER": "测试用户", "LEGAL_KB_ACCESS_PASSWORD": "fixture-old"}):
                self.assertTrue(main.access_user_settings()["login_settings_available"])
                password = "本地测试密码一二三"
                main._persist_private_environment({"LEGAL_KB_ACCESS_PASSWORD": password})
                self.assertIn(password, environment.read_text(encoding="utf-8"))
                self.assertIn("KEEP=unchanged", environment.read_text(encoding="utf-8"))
                self.assertEqual(list(Path(directory).iterdir()), [environment])
                with patch.dict("os.environ", {"LEGAL_KB_ACCESS_PASSWORD": password}):
                    self.assertTrue(authenticate_access_credentials("测试用户", password))
                    self.assertFalse(authenticate_access_credentials("测试用户", "另一个密码"))
                    basic = base64.b64encode(f"测试用户:{password}".encode()).decode()
                    self.assertTrue(check_basic_auth_header("Basic " + basic))
                    self.assertTrue(check_session_cookie(create_session_token("测试用户")))

    def test_loopback_management_requests_remain_available_in_private_mode(self):
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        with patch.object(main, "allow_remote_management", return_value=False):
            main.require_remote_management_enabled(request)


class PrivateAccessWhitelistTests(unittest.TestCase):
    def _client(self):
        from fastapi.testclient import TestClient

        return TestClient(main.app)

    def test_native_bridge_rejects_network_and_forwarded_requests(self):
        with patch.dict(
            "os.environ",
            {"LEGAL_KB_PRIVATE_MODE": "1", "LEGAL_KB_ACCESS_PASSWORD": "test-password"},
        ):
            async def exercise():
                cases = [
                    ("192.0.2.2", {}),
                    ("127.0.0.1", {"x-forwarded-for": "192.0.2.2"}),
                    ("127.0.0.1", {"host": "example.test"}),
                    ("127.0.0.1", {"origin": "http://127.0.0.1:9876"}),
                    ("127.0.0.1", {"sec-fetch-site": "cross-site"}),
                ]
                for address, headers in cases:
                    transport = httpx.ASGITransport(app=main.app, client=(address, 40001))
                    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
                        status = await client.get("/api/login/biometric/status", headers=headers)
                        self.assertEqual(status.json(), {"enabled": False})
                        for path in ("/api/login/biometric/challenge", "/api/personal-center/biometric/challenge"):
                            response = await client.get(path, headers=headers)
                            self.assertEqual(response.status_code, 403)
                        for path in ("/api/login/biometric/verify", "/login/biometric", "/api/personal-center/verify/biometric"):
                            response = await client.post(path, headers=headers, json={})
                            self.assertEqual(response.status_code, 403)

            asyncio.run(exercise())

    @unittest.skipUnless(os.name == "posix", "native bridge requires POSIX key permissions")
    def test_local_biometric_login_uses_proof_and_issues_session_once(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {
                "LEGAL_KB_RUNTIME_DIR": folder, "LEGAL_KB_PRIVATE_MODE": "1",
                "LEGAL_KB_ACCESS_PASSWORD": "test-password", "LEGAL_KB_BIOMETRIC_LOGIN_ENABLED": "1"}):
            async def exercise():
                transport = httpx.ASGITransport(app=main.app, client=("127.0.0.1", 40001))
                async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
                    request = await client.get("/api/login/biometric/challenge")
                    self.assertEqual(request.status_code, 200)
                    challenge = request.json()["challenge"]
                    proof = _biometric_fixture_proof(Path(folder), "login", challenge)
                    verified = await client.post("/api/login/biometric/verify", json={"challenge": challenge, "proof": proof})
                    self.assertEqual(verified.status_code, 200)
                    ticket = {"ticket": verified.json()["ticket"], "next": "/case-manager"}
                    forwarded = await client.post("/login/biometric", headers={"forwarded": "for=192.0.2.2"}, json=ticket)
                    self.assertEqual(forwarded.status_code, 403)
                    login = await client.post("/login/biometric", headers={"origin": "http://127.0.0.1:8000"}, json=ticket)
                    self.assertEqual(login.json(), {"ok": True, "next": "/case-manager"})
                    self.assertTrue(check_session_cookie(login.cookies.get("legal_kb_session")))
                    replay = await client.post("/login/biometric", json=ticket)
                    self.assertEqual(replay.status_code, 401)

            asyncio.run(exercise())

    @unittest.skipUnless(os.name == "posix", "native bridge requires POSIX key permissions")
    def test_personal_center_requires_native_enrollment_and_respects_disabled_state(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"LEGAL_KB_RUNTIME_DIR": folder}):
            runtime = Path(folder)

            @contextmanager
            def get_db():
                with closing(sqlite3.connect(runtime / "fixture.db")) as conn:
                    conn.row_factory = sqlite3.Row
                    yield conn

            app = FastAPI()
            register_personal_center_routes(app, get_db, runtime)

            async def exercise():
                transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 40001))
                async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client:
                    prefix = "/api/personal-center"

                    async def native(action):
                        request = await client.get(f"{prefix}/biometric/challenge")
                        challenge = request.json()["challenge"]
                        proof = _biometric_fixture_proof(runtime, f"personal-center:{action}", challenge)
                        return await client.post(f"{prefix}/verify/biometric",
                                                 json={"action": action, "challenge": challenge, "proof": proof})

                    self.assertEqual((await native("verify")).status_code, 403)
                    enrollment = await native("enroll")
                    enable = f"{prefix}/security/biometric/enable"
                    self.assertEqual((await client.post(enable, json={})).status_code, 401)
                    data = {"ticket": enrollment.json()["ticket"]}
                    enabled = await client.post(enable, json=data)
                    self.assertTrue(enabled.json()["biometric_enabled"])
                    self.assertEqual((await client.post(enable, json=data)).status_code, 401)
                    self.assertEqual((await native("verify")).status_code, 200)
                    disable = f"{prefix}/security/biometric/disable"
                    self.assertEqual((await client.post(disable, json={})).status_code, 401)
                    token = enabled.json()["token"]
                    self.assertEqual((await client.post(disable, headers={"x-pc-token": token}, json={})).status_code, 200)
                    self.assertEqual((await native("verify")).status_code, 403)

            asyncio.run(exercise())

    def test_personal_center_api_still_requires_access_login(self):
        with patch.dict(
            "os.environ",
            {"LEGAL_KB_PRIVATE_MODE": "1", "LEGAL_KB_ACCESS_PASSWORD": "test-password"},
        ):
            client = self._client()
            self.assertEqual(
                client.get("/api/personal-center/security/status").status_code, 401
            )

    def test_mobile_shell_and_status_are_public_but_case_data_remains_private(self):
        with patch.dict(
            "os.environ",
            {"LEGAL_KB_PRIVATE_MODE": "1", "LEGAL_KB_ACCESS_PASSWORD": "test-password"},
        ):
            client = self._client()
            home_shell = client.get("/app-shell", headers={"Accept": "text/html"})
            self.assertEqual(home_shell.status_code, 200)
            self.assertEqual(home_shell.headers.get("x-apex-shell-version"), PWA_SHELL_VERSION)
            self.assertIn('id="tab-bar"', home_shell.text)
            login = client.get("/", headers={"Accept": "text/html"})
            self.assertNotIn("x-apex-shell-version", login.headers)
            self.assertIn("/login", login.text)
            self.assertEqual(client.get("/static/app.js").status_code, 200)
            for asset in ("mobile-layout.js", "mobile-layout.css", "mobile-workspace.css", "mobile-cases.css"):
                self.assertEqual(client.get(f"/static/{asset}").status_code, 200, asset)
            for asset in ("mobile-tools.css", "mobile-centers.css"):
                self.assertEqual(client.get(f"/static/{asset}").status_code, 401, asset)
            self.assertEqual(client.get("/static/mail-cache.js?v=1").status_code, 200)
            self.assertEqual(client.get("/api/qq-mail/mails").status_code, 401)
            shell = client.get("/case-manager", headers={"Accept": "text/html"})
            self.assertEqual(shell.status_code, 200)
            self.assertEqual(shell.headers.get("x-apex-shell-version"), PWA_SHELL_VERSION)
            self.assertIn("caseManagerBoot", shell.text)

            script = client.get(f"/static/case-manager.js?v={PWA_SHELL_VERSION}")
            self.assertEqual(script.status_code, 200)
            self.assertIn("javascript", script.headers.get("content-type", ""))

            for asset in ("series-table-advanced.js", "apex-reorder.js", "apex-reorder.css",
                          "apex-case-record-editor.js", "apex-case-record-editor.css", "apex-record-typography.css"):
                self.assertEqual(client.get(f"/static/{asset}?v=2026102104").status_code, 200, asset)

            status = client.get("/api/pwa/session-status")
            self.assertEqual(status.status_code, 200)
            self.assertEqual(status.headers.get("cache-control"), "no-store, max-age=0")
            self.assertEqual(status.json(), {
                "server_reachable": True,
                "authenticated": False,
                "shell_version": PWA_SHELL_VERSION,
            })
            self.assertEqual(client.get("/api/case-manager/dashboard").status_code, 401)


if __name__ == "__main__":
    unittest.main()

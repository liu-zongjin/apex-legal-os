"""Exercise the real access middleware with anonymous requests and no live DB."""
from http.cookies import SimpleCookie
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import Response

from backend import access_routes, main, security

ROOT = Path(__file__).resolve().parents[1]
AUTH_FIXTURE = {
    'LEGAL_KB_PRIVATE_MODE': '1',
    'LEGAL_KB_ACCESS_USER': 'anonymous-user',
    'LEGAL_KB_ACCESS_PASSWORD': 'anonymous-password',
    'LEGAL_KB_SESSION_SECRET': 'anonymous-session-secret',
}
AUTH = ('anonymous-user', 'anonymous-password')
PROTECTED_PATH = '/api/case-manager/dashboard'
ALLOWED_ORIGIN = 'http://localhost:8000'
UNTRUSTED_ORIGIN = 'https://outside.invalid'


class AuthenticationBoundaryTests(unittest.TestCase):
    def test_only_access_gate_marks_local_authentication_failure(self):
        app = FastAPI()
        app.middleware('http')(main.private_basic_auth)

        @app.get(PROTECTED_PATH)
        async def downstream():
            return Response('court session expired', status_code=401)

        with patch.dict(os.environ, AUTH_FIXTURE):
            client = TestClient(app)
            rejected = client.get(PROTECTED_PATH)
            self.assertEqual(rejected.status_code, 401)
            self.assertEqual(rejected.headers['x-apex-auth-required'], 'local')
            cookie = security.create_session_token(AUTH[0])
            client.cookies.set(security.get_session_cookie_name(), cookie)
            signed_in = client.get(PROTECTED_PATH)
            self.assertEqual(signed_in.status_code, 401)
            self.assertNotIn('x-apex-auth-required', signed_in.headers)
            self.assertEqual(signed_in.content, b'court session expired')
            client.cookies.clear()
            with patch.object(main, 'is_local_access_trusted', return_value=True):
                local = client.get(PROTECTED_PATH)
            self.assertEqual(local.status_code, 401)
            self.assertNotIn('x-apex-auth-required', local.headers)

    def test_browser_error_and_navigation_paths(self):
        result = subprocess.run(['node','tests/case_manager_api_errors_ui.js'], cwd=ROOT,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class AccessHttpTests(unittest.TestCase):
    def setUp(self):
        for fixture in (
            patch.dict(os.environ, AUTH_FIXTURE),
            patch.object(main, 'runtime_source_status', return_value={'restart_required': False}),
        ):
            fixture.start()
            self.addCleanup(fixture.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def test_desktop_history_requires_a_loopback_bearer_even_in_private_mode(self):
        path = "/api/codex/history-call"
        self.assertEqual(self.client.post(path,json={}).status_code,403)
        local = TestClient(main.app, base_url="http://127.0.0.1:17650", client=("127.0.0.1",1234))
        self.addCleanup(local.close)
        for extra in ({},{"Origin":"http://127.0.0.1:17650"},{"X-Forwarded-For":"10.1.2.3"}):
            response = local.post(path,headers={"Authorization":"Bearer invalid",**extra},json={})
            self.assertEqual(response.status_code,403)
        self.assertEqual(local.post("/api/codex/tasks/history",json={}).status_code,401)

    def test_access_bookmark_uses_relative_login_without_credentials(self):
        response = self.client.get('/access-link', auth=AUTH)
        self.assertEqual(response.status_code, 200)
        self.assertIn('href="/login"', response.text)
        self.assertNotIn('access_token', response.text)
        self.assertNotIn('testserver', response.text)
        self.assertNotIn('set-cookie', response.headers)

        legacy = {'access_token': 'retired-bookmark'}
        blocked = self.client.get(PROTECTED_PATH, params=legacy)
        self.assertEqual(blocked.status_code, 401)
        self.assertNotIn('set-cookie', blocked.headers)
        status = self.client.get('/api/pwa/session-status', params=legacy)
        self.assertFalse(status.json()['authenticated'])

    def test_preview_shell_assets_are_public_but_attachment_bytes_require_access(self):
        for ext in ("js", "css"):
            self.assertEqual(self.client.get("/static/apex-attachment-preview." + ext).status_code, 200)
        for route in ("/api/qq-mail/mails/1/attachments/2/preview",
                      "/api/case-manager/court-online/attachments/1/preview"):
            response = self.client.get(route)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["x-apex-auth-required"], "local")

    def test_password_cookie_uses_server_session_lifetime(self):
        issued = 1780000000
        with patch.object(security.time, 'time', return_value=issued):
            response = self.client.post('/login', data={'username': AUTH[0], 'password': AUTH[1]},
                                        follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        cookie = SimpleCookie(response.headers['set-cookie'])[security.get_session_cookie_name()]
        ttl = security.SESSION_MAX_AGE_SECONDS
        self.assertEqual(int(cookie['max-age']), ttl)
        self.assertTrue(cookie['httponly'])
        for age, valid in ((ttl - 1, True), (ttl + 1, False)):
            with self.subTest(age=age), patch.object(security.time, 'time', return_value=issued + age):
                self.assertEqual(security.check_session_cookie(cookie.value), valid)

    def test_password_change_uses_same_session_lifetime(self):
        with patch.object(access_routes, '_persist_private_environment') as save:
            response = self.client.post('/api/access-user/password', auth=AUTH, json={
                'current_password': AUTH[1], 'new_password': 'another-anonymous-password',
            })
        self.assertEqual(response.status_code, 200)
        save.assert_called_once()
        cookie = SimpleCookie(response.headers['set-cookie'])[security.get_session_cookie_name()]
        self.assertEqual(int(cookie['max-age']), security.SESSION_MAX_AGE_SECONDS)
        self.assertTrue(security.check_session_cookie(cookie.value))

    def test_allowed_origin_can_read_gate_errors(self):
        headers = {'Origin': ALLOWED_ORIGIN}
        unauthenticated = self.client.get(PROTECTED_PATH, headers=headers)
        self.assertEqual(unauthenticated.status_code, 401)
        self.assertEqual(unauthenticated.headers['access-control-allow-origin'], ALLOWED_ORIGIN)
        self.assertIn('X-Apex-Auth-Required', unauthenticated.headers['access-control-expose-headers'])
        self.assertNotIn('access-control-allow-credentials', unauthenticated.headers)

        with patch.object(main, 'runtime_source_status', return_value={'restart_required': True}):
            stale = self.client.get(PROTECTED_PATH, headers=headers, auth=AUTH)
        self.assertEqual(stale.status_code, 503)
        self.assertEqual(stale.headers['access-control-allow-origin'], ALLOWED_ORIGIN)
        self.assertIn('Retry-After', stale.headers['access-control-expose-headers'])

    def test_only_cors_preflight_is_handled_before_authentication(self):
        self.assertEqual(self.client.options(PROTECTED_PATH).status_code, 401)
        cors = {'Origin': ALLOWED_ORIGIN, 'Access-Control-Request-Method': 'GET'}
        with patch.object(main, 'runtime_source_status', return_value={'restart_required': True}):
            allowed = self.client.options(PROTECTED_PATH, headers=cors)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.headers['access-control-allow-origin'], ALLOWED_ORIGIN)

        refused = self.client.options(PROTECTED_PATH, headers={**cors, 'Origin': UNTRUSTED_ORIGIN})
        self.assertEqual(refused.status_code, 400)
        self.assertNotIn('access-control-allow-origin', refused.headers)
        blocked = self.client.get(PROTECTED_PATH, headers={'Origin': UNTRUSTED_ORIGIN})
        self.assertEqual(blocked.status_code, 401)
        self.assertNotIn('access-control-allow-origin', blocked.headers)

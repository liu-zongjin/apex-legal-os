"""Launcher environment and the DeepSeek platform's browser authorization flow.

The SDK process has a fresh home for every Stella task. Neither the user's
personal DSH profile nor the real inference credential is passed to it.
"""
from __future__ import annotations

from base64 import urlsafe_b64encode
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import re
import secrets
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit
import uuid

import httpx

from .codex_client import CodexError
from .harness_setup import CLI_VERSION, command

PLATFORM = "https://platform.deepseek.com"
API = "https://api.deepseek.com"
HEADERS = {"x-client-platform": "web", "x-client-version": CLI_VERSION,
           "user-agent": "DeepSeek-Harness/" + CLI_VERSION}
MODES = {"native": "workspace-write", "isolated": "read-only", "full": "danger-full-access"}


def environment(home, mode="isolated"):
    home = Path(home).resolve()
    tmp = home / "tmp"
    tmp.mkdir(mode=0o700, exist_ok=True)
    env = {name: os.environ[name] for name in (
        "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "SystemDrive", "LANG", "LC_CTYPE", "TZ"
    ) if name in os.environ}
    path = [str(Path(sys.executable).parent)]
    if os.name == "nt":
        windows = Path(env.get("SystemRoot", r"C:\Windows"))
        path.extend(map(str, (windows / "System32", windows, windows / "System32/WindowsPowerShell/v1.0")))
    else:
        path.extend(("/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin", "/opt/homebrew/bin"))
    env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home), LOCALAPPDATA=str(home),
               PATH=os.pathsep.join(path), DSH_HOME=str(home / "dsh"),
               TMPDIR=str(tmp), TMP=str(tmp), TEMP=str(tmp), DSH_TELEMETRY_DISABLED="1",
               DSH_TELEMETRY_MODE="DISABLED", DSH_MAX_TOKENS_AS_SUCCESS="false",
               DSH_PRIMARY_RUNTIME="", DSH_PERMISSION_MODE=MODES[mode])
    return env


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _browser_url(value, path):
    target = urlsplit(value)
    if (target.scheme != "https" or target.netloc != "platform.deepseek.com" or target.path != path
            or target.fragment or not re.fullmatch(r"[!-~]+", value)):
        raise ValueError
    return value


def _request(path, payload=None, token=""):
    headers = dict(HEADERS, **{"x-client-locale": "zh_CN"})
    if token:
        headers["x-dsh-auth-token"] = token
    response = httpx.request("GET" if path == "users/current" else "POST",
                             PLATFORM + "/auth-api/v0/" + path, headers=headers, json=payload,
                             timeout=12, follow_redirects=False)
    response.raise_for_status()
    envelope = response.json()
    if envelope["code"] != 0 or envelope["data"]["biz_code"] != 0:
        raise ValueError
    return envelope["data"]["biz_data"]


class Account:
    """A single cancellable login. Read-only identity checks never use the network."""
    def __init__(self, profile):
        self.profile = Path(profile)
        self.path = self.profile / "account.json"
        self.lock = threading.RLock()
        self.attempt = None

    def read(self):
        try:
            if self.path.is_symlink() or self.profile.is_symlink():
                return {}
            grant = json.loads(self.path.read_bytes())
            if (grant["issuer"] == PLATFORM and re.fullmatch(r"[!-~]{1,8192}", grant["token"])
                    and re.fullmatch(r"[0-9a-f]{64}", grant["identity"])):
                return grant
        except (OSError, ValueError, TypeError, KeyError):
            pass
        return {}

    def identity(self):
        return self.read().get("identity", "")

    def pending(self):
        with self.lock:
            return self.attempt is not None

    def stop(self):
        with self.lock:
            attempt, self.attempt = self.attempt, None
        if attempt:
            attempt.stop()

    def logout(self):
        self.stop()
        with self.lock:
            token = self.read().get("token")
            if token:
                self.path.unlink()
        if token:
            try:
                _request("users/logout", token=token)
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                raise CodexError("本机登录已清除，未能确认 DeepSeek 平台退出。") from None

    def start(self):
        self.stop()
        with self.lock:
            if self.identity():
                raise CodexError("请先退出原账号。")
            if self.profile.is_symlink():
                raise CodexError("登录目录不受支持。")
            self.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
            attempt = self.attempt = _Login(self)
        try:
            return attempt.start()
        except (OSError, ValueError, OverflowError, TypeError, KeyError, httpx.HTTPError):
            self.stop()
            raise CodexError("无法开启 DeepSeek 官方授权。") from None

    def save(self, token, user):
        identity = _digest("uid:" + user if user else "grant:" + token)
        grant = dict(issuer=PLATFORM, identity=identity, token=token)
        with tempfile.NamedTemporaryFile(dir=self.profile, delete=False) as dest:
            temp = Path(dest.name)
            dest.write(json.dumps(grant).encode())
        try:
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)


class _Callback(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # The URL contains a single-use authorization code.

    def do_GET(self):
        login = self.server.login
        target = urlsplit(self.path)
        params = parse_qs(target.query, keep_blank_values=True)
        code, state = params.get("code", []), params.get("state", [])
        if (self.headers.get("Host") != login.host or target.netloc or target.scheme
                or target.path != "/oauth/callback" or len(code) != 1 or not code[0]
                or len(state) != 1 or not hmac.compare_digest(state[0].encode(), login.state.encode())):
            self.send_error(400)
            return
        try:
            location = login.exchange(code[0])
        except (OSError, ValueError, TypeError, KeyError, httpx.HTTPError):
            location = ""
        self.send_response(303 if location else 410)
        if location:
            self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()


class _Login:
    """Match dsh-deepseek-account auth_init/auth_exchange and one-use S256 semantics."""
    def __init__(self, account):
        self.account = account
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), _Callback)
        self.http.login = self
        self.host = "127.0.0.1:%d" % self.http.server_port
        self.uri = "http://" + self.host + "/oauth/callback"
        self.state = secrets.token_urlsafe(32)
        self.verifier = secrets.token_urlsafe(32)
        self.timer = None
        self.deadline = time.monotonic() + 600
        self.claimed = False

    def start(self):
        challenge = urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip("=")
        result = _request("dsh/auth_init", dict(code_challenge=challenge, code_challenge_method="S256",
                                                state=self.state, redirect_uri=self.uri,
                                                locale="zh_CN", login_source="web"))
        url = _browser_url(result["authorize_url"], "/dsh/authorize")
        timeout = min(float(result["expires_in"]), self.deadline - time.monotonic())
        with self.account.lock:
            if self.account.attempt is not self or not 0 < timeout <= 600:
                raise ValueError
            self.deadline = time.monotonic() + timeout
            threading.Thread(target=self.http.serve_forever, args=(0.1,), daemon=True).start()
            self.timer = threading.Timer(timeout, self.finish)
            self.timer.daemon = True
            self.timer.start()
        return {"url": url}

    def stop(self):
        if self.timer:
            self.timer.cancel()
            self.http.shutdown()
        self.http.server_close()

    def finish(self):
        with self.account.lock:
            if self.account.attempt is not self:
                return
            self.account.attempt = None
        self.stop()

    def exchange(self, code):
        with self.account.lock:
            if self.claimed or self.account.attempt is not self or time.monotonic() >= self.deadline:
                raise ValueError
            self.claimed = True
        try:
            device = self.account.profile / "device"
            if not device.exists():
                with device.open("x", encoding="ascii") as dest:
                    dest.write(str(uuid.uuid4()))
            arch = "arm64" if platform.machine().lower() == "arm64" else "x64"
            data = _request("dsh/auth_exchange", dict(
                code=code, code_verifier=self.verifier, redirect_uri=self.uri, device_model=sys.platform + "-" + arch,
                device_id=str(uuid.UUID(device.read_text(encoding="ascii"))), os_version=platform.release()))
            url = _browser_url(data["authorized_url"], "/dsh/authorized")
            token = data["token"]
            if not re.fullmatch(r"[!-~]{1,8192}", token):
                raise ValueError
            user = data.get("user") or {}
            if not isinstance(user, dict) or not user.get("id"):
                user = _request("users/current", token=token)
            uid = user["id"] if isinstance(user, dict) and isinstance(user.get("id"), str) else ""
            with self.account.lock:
                if self.account.attempt is not self or time.monotonic() >= self.deadline:
                    raise ValueError
                self.account.save(token, uid)
            return url
        finally:
            self.finish()

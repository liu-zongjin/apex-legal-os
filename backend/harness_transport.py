"""Task-scoped DSH profile and loopback-only credential boundary.

No credentials go in argv, stdin transcripts, model prompts, the task directory
or the child environment. Each live child receives an opaque capability. The
relay can access only named DeepSeek API paths, never user-supplied URLs.
"""
from __future__ import annotations

import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import secrets
import threading

import httpx
from packaging.version import InvalidVersion, Version

from .codex_client import CodexError
from .harness_runtime import Account, API, HEADERS, CLI_VERSION, MODES

_EFFORTS = ["off", "low", "high", "max"]
_NAMES = {"deepseek-flash": "DeepSeek V4.1 Flash", "deepseek-v4-pro": "DeepSeek V4 Pro"}
_ERRORS = {
    "401": "DeepSeek 官方凭据已失效，请重新登录或核对密钥。",
    "403": "DeepSeek 未授权此连接或模型，请检查账号权限。",
    "402": "DeepSeek 开放平台余额不足，请检查账号余额。",
    "429": "DeepSeek 访问频繁，请稍后重试。",
    "413": "材料超过本次请求大小限制，请分批提交。",
    "limit": "本次响应达到长度或执行上限，请核对结果后再继续。",
    "profile": "当前工具范围与授权不符，已停止本轮。",
    "denied": "本次连接或授权已变化，请重新连接。",
    "goal": "连续执行未能完成，已保留本轮内容。",
    "timeout": "DeepSeek Harness 响应超时，请检查网络后重试。",
    "cancelled": "本轮已停止。",
}


def error_message(error):
    return _ERRORS.get(str(error), "DeepSeek Harness 未能完成本轮，请检查网络、模型和连接状态。")


class Credential:
    def __init__(self, profile, key, verify):
        self.check = verify or (lambda: True)
        self.account = None if key else Account(profile)
        self.key = key or self.account.read().get("token", "")

    def headers(self):
        if not self.key or not self.check():
            raise CodexError(error_message("denied"))
        if self.account:
            if self.account.read().get("token") != self.key:
                raise CodexError(error_message("denied"))
            return {**HEADERS, "x-dsh-auth-token": self.key}
        return {"user-agent": HEADERS["user-agent"], "x-api-key": self.key}

    def models(self):
        try:
            # DSH's Messages adapter uses x-api-key for /models as well. Keep
            # that contract while also supplying the public catalog's Bearer.
            headers = self.headers()
            if not self.account:
                headers["authorization"] = "Bearer " + self.key
            response = httpx.get(API + "/models", headers=headers, follow_redirects=False, timeout=12)
            if not response.is_success:
                raise CodexError(error_message(response.status_code))
            result = {}
            for row in response.json()["data"]:
                key = row.get("id")
                if not isinstance(key, str) or not re.fullmatch(r"deepseek-[a-zA-Z0-9_.-]{1,100}", key):
                    continue
                req = (row.get("client_requirements") or {}).get("deepseek-harness") or {}
                minimum = req.get("min_version")
                if minimum is None and key not in _NAMES:
                    continue
                try:
                    if minimum and Version(str(minimum)) > Version(CLI_VERSION):
                        continue
                except InvalidVersion:
                    continue
                effort = row.get("effort") or {}
                supported = effort.get("supported_levels", _EFFORTS)
                efforts = [level for level in _EFFORTS if level == "off" or level in supported]
                default = effort.get("default_level", "high")
                name = str(row.get("name") or _NAMES.get(key, key))[:100]
                result[key] = dict(model=key, name=name, efforts=efforts,
                                   default=default if default in efforts else efforts[-1])
            if not result:
                raise CodexError("DeepSeek 未返回可用模型，请检查密钥或账号权限。")
            return result
        except (httpx.HTTPError, TypeError, KeyError, ValueError, AttributeError):
            raise CodexError("读取 DeepSeek 模型失败，请检查网络和连接。") from None


def overlay(session):
    # Pinned dsh-v0.3.0-rc.2 base + sdk-app. Explicit disabled rows are also
    # checked at the API boundary so a changed tool registration fails closed.
    disabled = set("""
        session-log-deepseek session-telemetry-otel command-feedback
        plugin-package-inventory-deepseek tool-plugin-manager
        tool-schedule schedule agent-instructions skill-filesystem upstream-skills
        tool-skill skill-office tool-document office-kit tool-cordis present tool-workflow
        mcp-resources plan-mode file-reference-local deliverable-file-references
        session-title-llm llm-retry web-search-deepseek
    """.split())
    if session.mode == "isolated":
        disabled.update("""
            tool-bash tool-pwsh tool-jobs tool-fs tool-fs-search tool-web
            tool-subagent tool-subagent-fork tool-subagent-control tool-agent-team tool-todo
        """.split())
    if not session.specs:
        disabled.update(("tool-ask-user", "mcp-manager"))
    if not session.rounds:
        disabled.update(("tool-goal", "goal-round-driver"))
    entries = [dict(id=name, disabled=True) for name in sorted(disabled)]
    entries.extend([
        dict(id="action-cards", config={"enabled": False}),
        dict(id="system-prompt", config={"personaPrefix": session.instructions}),
        dict(id="sandbox-policy", config={"mode": MODES[session.mode], "workspaceRoot": str(session.cwd)}),
        dict(id="approval", config={"policy": "never" if session.mode == "full" else "ask"}),
        dict(id="web", config={"searchProvider": "deepseek-search-api", "fetchProvider": "http"}),
        dict(id="web-deepseek-api", config={"sendOriginalQuestion": False}),
    ])
    if session.rounds:
        entries.append(dict(id="goal", config={"defaultMaxGoalRounds": session.rounds}))
    if session.specs:
        target = dict(transport="streamable-http", url="http://127.0.0.1:%d/mcp" % session.http.server_port,
                      headers={"Authorization": session.secret}, toolCallTimeoutMs=7200000)
        entries.append(dict(id="mcp-manager", config={"servers": {"stella": target}}))
    return entries


class _Relay(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        session = self.server.session
        search = self.path == "/v1/tools/search" and session.mode != "isolated"
        token = self.headers.get("Authorization", "") if search else self.headers.get("x-api-key", "")
        expected = ("Bearer " if search else "") + self.server.secret
        if (not search and self.path not in ("/anthropic/v1/messages", "/anthropic/v1/files")
                or self.headers.get("Host") != "127.0.0.1:%d" % self.server.server_port
                or "Origin" in self.headers or "Sec-Fetch-Site" in self.headers
                or not hmac.compare_digest(token.encode(), expected.encode())):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 100 * 1024**2:
                return self.send_error(413)
            body = self.rfile.read(size)
            if len(body) != size:
                return self.send_error(400)
            if session.rounds and session.round > session.rounds:
                session.error = "limit"
                return self.send_error(403)
            if self.path.endswith("messages") and not self.validate(session, json.loads(body)):
                session.error = "profile"
                return self.send_error(403)
            session.verify()
            if not session.turn:
                return self.send_error(403)
            headers = session.credential.headers()
            if search and "x-api-key" in headers:
                headers["authorization"] = "Bearer " + headers.pop("x-api-key")
            for key in ("anthropic-version", "anthropic-beta", "content-type", "accept"):
                if key in self.headers:
                    headers[key] = self.headers[key]
            with httpx.stream("POST", API + self.path, headers=headers, content=body,
                              timeout=httpx.Timeout(180, connect=15), follow_redirects=False) as response:
                if not response.is_success:
                    if self.path.endswith("messages"):
                        session.error = str(response.status_code)
                    return self.send_error(response.status_code if response.is_error else 502)
                self.send_response(200)
                self.send_header("Content-Type", response.headers.get("content-type", "application/json"))
                self.end_headers()
                for chunk in response.iter_bytes():
                    if session.closed.is_set():
                        break
                    self.wfile.write(chunk)
        except (CodexError, TypeError, KeyError, ValueError, OSError, httpx.HTTPError, AttributeError):
            self.close_connection = True

    @staticmethod
    def validate(session, payload):
        if payload.get("model") != session.model:
            return False
        tools = {item["name"] for item in payload.get("tools") or []}
        if not session.specs:
            return not tools
        if session.mode != "isolated":
            return True
        allowed = {"mcp__stella__" + name for name in session.specs} | {"ask_user_question"}
        if session.rounds:
            allowed.update(("create_goal", "get_goal", "update_goal"))
        return tools <= allowed


class Relay(ThreadingHTTPServer):
    def __init__(self, session):
        super().__init__(("127.0.0.1", 0), _Relay)
        self.session = session
        self.secret = secrets.token_urlsafe(32)
        threading.Thread(target=self.serve_forever, args=(0.1,), daemon=True).start()

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(10)
        return sock, address

    def handle_error(self, request, client_address):
        # Avoid logging request headers or any untrusted payload.
        pass

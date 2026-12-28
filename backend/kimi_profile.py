"""Official Kimi Code CLI, with a Stella-only OAuth profile and disposable session homes."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import tempfile
import threading
from urllib.parse import urlsplit

from .codex_client import CodexError
from .kimi_runtime import command

MODEL = r"[A-Za-z0-9._:/-]{1,160}"
PROVIDER = "managed:kimi-code"


def launch(home, cwd, action):
    args = command()
    if not args:
        raise CodexError("请先安装 Kimi Code CLI，再检查连接。")
    allowed = {"PATH", "LANG", "LC_ALL", "SYSTEMROOT", "HOMEDRIVE", "PATHEXT", "COMSPEC",
               "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(HOME=str(home), USERPROFILE=str(home), KIMI_CODE_HOME=str(home),
               TMPDIR=str(cwd), TEMP=str(cwd), TMP=str(cwd),
               NO_PROXY="localhost,127.0.0.1,::1", KIMI_DISABLE_TELEMETRY="1",
               KIMI_DISABLE_CRON="1", KIMI_CODE_NO_AUTO_UPDATE="1")
    if os.name == "nt":
        env.update(APPDATA=str(home), LOCALAPPDATA=str(home))
    try:
        return subprocess.Popen([*args, action], cwd=cwd, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE if action == "login" else subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        raise CodexError("无法启动 Kimi Code CLI，请检查安装和 Node.js 版本。") from None


def account_id(profile):
    """Bind to the CLI's user_id, not the rotating access token. Only used for local account-change checks."""
    try:
        creds = list((profile / "credentials").glob("kimi-code*.json"))
        if len(creds) != 1:
            return ""
        data = json.loads(creds[0].read_bytes())
        if data.get("revoked_reason_code"):
            return ""
        payload = data["access_token"].split(".")[1]
        user = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["user_id"]
        if isinstance(user, str) and user:
            return hashlib.sha256((creds[0].stem + ":" + user).encode()).hexdigest()
    except (OSError, ValueError, IndexError, KeyError, TypeError, AttributeError):
        pass
    return ""


def prepare_profile(profile, home, specs):
    """Never load a personal config, plugins or workspace. Only the CLI manages its OAuth files."""
    try:
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib
        source = tomllib.loads((profile / "config.toml").read_text(encoding="utf-8"))
        provider = source["providers"][PROVIDER]
        oauth = provider["oauth"]
        if (provider["base_url"].rstrip("/") not in ("https://api.kimi.com/coding/v1", "https://api.kimi.ai/coding/v1")
                or provider["type"] != "kimi" or oauth.get("storage", "file") != "file"
                or oauth.get("oauth_host") not in (None, "https://auth.kimi.com", "https://auth.kimi.ai")
                or not re.fullmatch(r"oauth/kimi-code(?:-env-[a-zA-Z0-9_-]+)?", oauth["key"])):
            raise ValueError
        models = {k: v for k, v in source["models"].items() if re.fullmatch(MODEL, k) and v["provider"] == PROVIDER}
        if source["default_model"] not in models:
            raise ValueError
        # Serialize just the scalar and array fields emitted by 'kimi login'.
        lines = ["telemetry = false", "cloud_instructions = false", 'default_permission_mode = "manual"',
                 "default_model = " + json.dumps(source["default_model"])]
        def table(name, data, keys):
            lines.append("[" + name + "]")
            for key in keys:
                if key in data:
                    lines.append(key + " = " + json.dumps(data[key], ensure_ascii=False))
        table('providers."managed:kimi-code"', provider, ("type", "base_url"))
        table('providers."managed:kimi-code".oauth', oauth, ("storage", "key", "oauth_host"))
        for key, model in models.items():
            table("models." + json.dumps(key), model, ("provider", "model", "display_name", "max_context_size",
                  "max_input_size", "max_output_size", "capabilities", "support_efforts", "default_effort",
                  "off_effort", "adaptive_thinking", "protocol", "beta_api"))
        table("thinking", source.get("thinking", {}), ("enabled", "effort"))
        # An empty enabled list would enable ALL tools. The sentinel matches no registered tool.
        names = ["mcp__stella__" + spec["name"] for spec in specs]
        table("tools", {"enabled": names or ["mcp__stella__no_tools"]}, ("enabled",))
        for name in names:
            lines.extend(("[[permission.rules]]", 'decision = "allow"', "pattern = " + json.dumps(name)))
        (home / "config.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
        # The official CLI generates a new identity in an empty home. Keep the
        # Stella device used for OAuth refresh, never a personal CLI profile.
        device = profile / "device_id"
        if not device.is_symlink() and device.is_file() and device.stat().st_size <= 64:
            value = device.read_bytes().strip()
            if re.fullmatch(rb"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", value):
                (home / "device_id").write_bytes(value)
        for folder in ("credentials", "oauth"):
            shared = profile / folder
            shared.mkdir(mode=0o700, exist_ok=True)
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(shared), str(home / folder))
            else:
                (home / folder).symlink_to(shared, target_is_directory=True)
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError):
        raise CodexError("无法准备独立的 Kimi 会话，请使用新版 Kimi Code CLI 重新登录。") from None


class DeviceLogin:
    def __init__(self, profile):
        self.profile = profile
        self.lock = threading.Lock()
        self.process = None
        self.challenge = None

    def pending(self):
        with self.lock:
            return self.process is not None

    def stop(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                self.process.terminate()
            self.process = self.challenge = None

    def start(self):
        with self.lock:
            if self.process is not None:
                if self.challenge:
                    return self.challenge
                raise CodexError("Kimi 正在准备登录，请稍后重试。")
            # The CLI silently reuses a valid token when login is run in an existing
            # home. Stage every device login separately, retaining the previous user
            # until the official flow has completed and produced a usable profile.
            self.profile.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            stage = tempfile.TemporaryDirectory(prefix=".login-", dir=self.profile.parent)
            incoming = Path(stage.name) / "profile"
            try:
                work = incoming / "login"
                work.mkdir(mode=0o700, parents=True)
                proc = self.process = launch(incoming, work, "login")
            except Exception:
                stage.cleanup()
                raise
            self.challenge = None
        ready = queue.Queue()

        def read():
            url = ""
            try:
                for raw in proc.stderr:
                    line = raw.decode("utf-8", "replace").strip()
                    if line.startswith("Opening browser for Kimi device login: "):
                        url = line.split(": ", 1)[1]
                    elif "enter code: " in line and url:
                        code = line.rsplit(": ", 1)[-1]
                        parsed = urlsplit(url)
                        if (parsed.scheme == "https" and parsed.netloc in
                                ("www.kimi.com", "kimi.com", "auth.kimi.com", "www.kimi.ai", "kimi.ai", "auth.kimi.ai")
                                and re.fullmatch(r"[a-zA-Z0-9-]{4,32}", code)):
                            ready.put(dict(url=url, code=code))
                if proc.wait() == 0 and account_id(incoming) and (incoming / "config.toml").is_file():
                    with self.lock:
                        if self.process is proc:
                            previous = Path(stage.name) / "previous"
                            if self.profile.exists():
                                self.profile.rename(previous)
                            try:
                                incoming.rename(self.profile)
                            except OSError:
                                if previous.exists():
                                    previous.rename(self.profile)
                                raise
            except (OSError, ValueError):
                if proc.poll() is None:
                    proc.terminate()
            finally:
                ready.put(None)
                proc.wait()
                proc.stderr.close()
                proc.stdin.close()
                proc.stdout.close()
                with self.lock:
                    if self.process is proc:
                        self.process = self.challenge = None
                stage.cleanup()

        threading.Thread(target=read, daemon=True).start()
        try:
            challenge = ready.get(timeout=20)
        except queue.Empty:
            challenge = None
        with self.lock:
            if not challenge or (self.process is not None and self.process is not proc):
                if proc.poll() is None:
                    proc.terminate()
                raise CodexError("未取得 Kimi 官方登录地址，请检查网络和客户端版本后重试。")
            self.challenge = challenge
            return challenge

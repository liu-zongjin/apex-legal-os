"""Stella-local identity for the three official DeepSeek Harness connections."""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException

from . import ai_config

MODES = {"stella": "Stella 官方密钥", "key": "专用密钥", "account": "DeepSeek 账号"}


def stella_key():
    # The only eligible provider is Stella's built-in official DeepSeek slot.
    try:
        url = urlsplit(ai_config.DEEPSEEK_API_URL)
    except ValueError:
        return ""
    if (url.scheme != "https" or url.netloc.lower() not in ("api.deepseek.com", "api.deepseek.com:443")
            or url.path.rstrip("/") not in ("", "/v1", "/chat/completions", "/v1/chat/completions")
            or url.query or url.fragment):
        return ""
    return ai_config.DEEPSEEK_API_KEY.strip()


def local_identity():
    # macOS can change its hostname when the network changes. Bind to the
    # local login and its home directory instead, independently of the runtime.
    user = str(os.getuid()) if hasattr(os, "getuid") else os.getenv("USERDOMAIN", "") + "/" + getpass.getuser()
    home = Path.home()
    try:
        directory = str(home.stat().st_ino)
    except OSError:
        directory = ""
    return hashlib.sha256(f"{user}\0{os.path.normcase(home)}\0{directory}".encode()).hexdigest()


class Profile:
    def __init__(self, directory, device, write):
        self.path = directory / "auth.json"
        self.device = device
        self.write = write
        self.local = local_identity()

    def read(self):
        try:
            value = json.loads(self.path.read_bytes())
        except FileNotFoundError:
            return {"auth_mode": "stella", "key": ""}
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) and value.get("local") == self.local else {}

    def resolve(self):
        config = self.read()
        mode = config.get("auth_mode")
        key = stella_key() if mode == "stella" else config.get("key", "") if mode == "key" else ""
        identity = self.device.identity() if mode == "account" else key
        if not identity or mode not in MODES:
            return "", "", ""
        digest = hashlib.sha256(f"{self.local}\0{mode}\0{identity}".encode()).hexdigest()
        return digest, MODES[mode], key

    def configure(self, body):
        mode = body.get("auth_mode")
        if not isinstance(mode, str) or mode not in MODES or set(body) - {"auth_mode", "api_key"}:
            raise HTTPException(422, "请选择 DeepSeek 官方连接方式。")
        config = self.read()
        key = config.get("key", "")
        if "api_key" in body:
            value = body["api_key"]
            if mode != "key" or not isinstance(value, str) or not re.fullmatch(r"[!-~]{0,512}", value.strip()):
                raise HTTPException(422, "请核对 DeepSeek 官方专用密钥。")
            key = value.strip()
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.write(self.path, json.dumps(dict(local=self.local, auth_mode=mode, key=key)).encode())

    def remember(self, owner, port):
        config = self.read()
        config.update(local=self.local, owner=owner, port=port)
        self.write(self.path, json.dumps(config).encode())

    def history_owner(self, port):
        config = self.read()
        owner = config.get("owner")
        if owner and config.get("port") == port and self.resolve()[0] == owner:
            return owner
        return ""

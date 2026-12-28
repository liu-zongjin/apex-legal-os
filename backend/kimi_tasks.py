"""Independent Kimi permissions, login, models and lifecycle for the shared task runner."""
from __future__ import annotations

import re
import time

from fastapi import HTTPException

from . import kimi_profile
from .codex_client import CodexError
from .codex_tasks import CodexTasks
from .kimi_client import KimiServer, error_message


class KimiTasks(CodexTasks):
    agent = "Kimi"
    model_pattern = kimi_profile.MODEL
    turn_error = staticmethod(error_message)

    def __init__(self, runtime, write):
        super().__init__(runtime, write)
        self.profile = self.path.parent / "profile"
        self.device = kimi_profile.DeviceLogin(self.profile)

    @staticmethod
    def installed():
        return bool(kimi_profile.command())

    def new_server(self):
        if not self.installed():
            raise CodexError("请先安装 Kimi Code CLI 2.11.0 或更高版本。")
        return KimiServer(self.profile)

    def identity(self, server):
        owner = kimi_profile.account_id(self.profile)
        return owner, "Kimi Code" if owner else ""

    def current(self):
        record = super().current()
        if record and record.get("account") and record["account"] == kimi_profile.account_id(self.profile):
            return record
        return {}

    def settings(self, port, *, preview=False):
        info = super().settings(port, preview=preview)
        if not info["enabled"] and super().current().get("port") == port:
            # Keep disconnect available for a stale grant, but never use it for a different user.
            info.update(enabled=True, registered=False, changed_account=True, connection_state="missing")
        return info

    def _catalog_preview(self, record):
        with self.catalog_lock:
            if self.catalog and self.catalog[0] == record["account"] and time.monotonic() - self.catalog[1] < 300:
                return list(self.catalog[2].values())
        return []

    @staticmethod
    def model_options(server):
        thread, _ = server.open_thread([])
        try:
            session = server.get(thread)
            catalog = {}
            for model in session.options.get("model", {}).get("options", []):
                key = model.get("value")
                if not isinstance(key, str) or not re.fullmatch(kimi_profile.MODEL, key):
                    continue
                session.select("model", key)
                thinking = session.options.get("thinking", {})
                efforts = [item["value"] for item in thinking.get("options", [])
                           if re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", item.get("value", ""))]
                default = thinking.get("currentValue")
                catalog[key] = dict(model=key, name=str(model.get("name") or key)[:120],
                                    efforts=efforts, default=default if default in efforts else "")
            return catalog
        finally:
            server.drop(thread)

    def login(self):
        with self.lock:
            if super().current():
                raise HTTPException(409, "Kimi 已连接，如需更换账号请先撤销授权。")
            try:
                return self.device.start()
            except (OSError, CodexError) as exc:
                raise HTTPException(503, str(exc) if isinstance(exc, CodexError) else "未能启动 Kimi 登录。") from None

    def check(self, port, models_only=False):
        if self.device.pending():
            raise HTTPException(409, "请先完成 Kimi 官网授权，稍后再检查连接。")
        if not self.installed():
            return dict(self.settings(port), signed_in=False, models=[], model_options=[])
        return super().check(port, models_only)

    def test_model(self, port):
        # Catalog discovery is local. Only this explicit check may spend model quota.
        grant = self.current()
        if grant.get("port") != port or self.device.pending():
            raise HTTPException(403, "请先在本机完成 Kimi 登录和连接授权。")
        try:
            self._tool_free_turn(grant, "仅回复 OK。", "你好？", purpose="测试", timeout=30)
        except CodexError as exc:
            raise HTTPException(503, str(exc)) from None
        return {"ok": True}

    def save(self, port, permissions):
        with self.lock:
            if self.device.pending():
                raise HTTPException(409, "请先完成 Kimi 官网授权，再选择权限。")
            if super().current() and not self.current():
                raise HTTPException(409, "Kimi 登录已变化，请先撤销原连接，再重新授权。")
            return super().save(port, permissions)

    def close(self):
        self.device.stop()
        super().close()

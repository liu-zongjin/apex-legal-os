"""本机夸克网盘首次使用引导。授权状态仅通过官方 CLI 结果判断。"""
from __future__ import annotations

import asyncio
import io
import re
import stat
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Optional
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import HTTPException, Request, Response

from . import quark_drive_mcp as drive
from .platform_capabilities import enabled as platform_enabled
from .security import is_loopback_client

# The same metadata endpoint and qkPan field used by the official install.sh.
_CONFIG_URL = "https://open-api-drive.quark.cn/agent/v1/skill_config"
_PACKAGE_HOST = re.compile(r"pdds(?:-c[0-9]+-cdn)?\.quark\.cn")
_MAX_PACKAGE_SIZE = 32 * 1024 * 1024
_ERROR = drive.QuarkDriveMCPError


async def _download_package() -> bytes:
    async with httpx.AsyncClient(timeout=45.0, follow_redirects=False) as client:
        response = await client.get(_CONFIG_URL, params={"req_id": str(time.time_ns())})
        response.raise_for_status()
        body = response.json()
        data = body.get("data") or body
        config = data.get("config") or body.get("config") or data
        url = str(config.get("qkPan") or "").strip()
        for _ in range(4):
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not _PACKAGE_HOST.fullmatch(parsed.netloc) or "\\" in url:
                raise _ERROR("夸克官方组件下载地址未通过校验，请稍后重试")
            async with client.stream("GET", url) as stream:
                if stream.has_redirect_location:
                    url = urljoin(url, stream.headers["location"])
                    continue
                stream.raise_for_status()
                payload = bytearray()
                async for chunk in stream.aiter_bytes():
                    if len(payload) + len(chunk) > _MAX_PACKAGE_SIZE:
                        raise _ERROR("夸克组件包过大，请稍后重试")
                    payload.extend(chunk)
                return bytes(payload)
        raise _ERROR("夸克组件下载重定向次数过多，请稍后重试")


def _unpack_package(package: bytes, target: Path) -> None:
    """Copy only official scripts and docs, never account files or arbitrary archive paths."""
    invalid = "夸克组件包结构无效，请稍后重试"
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        entries = archive.infolist()
        if len(entries) > 512 or sum(entry.file_size for entry in entries) > _MAX_PACKAGE_SIZE:
            raise _ERROR(invalid)
        scripts = [PurePosixPath(entry.filename) for entry in entries
                   if entry.filename.endswith("scripts/quark-drive.cjs")]
        if len(scripts) != 1 or scripts[0].parent.name != "scripts":
            raise _ERROR(invalid)
        root = scripts[0].parent.parent
        for entry in entries:
            path = PurePosixPath(entry.filename)
            if (path.is_absolute() or ".." in path.parts or "\\" in entry.filename
                    or stat.S_ISLNK(entry.external_attr >> 16)):
                raise _ERROR(invalid)
            if entry.is_dir():
                continue
            try:
                relative = path.relative_to(root)
            except ValueError:
                continue
            if not (relative == PurePosixPath("SKILL.md") or
                    (len(relative.parts) == 2 and
                     ((relative.parts[0] == "scripts" and relative.suffix in {".cjs", ".sh"}) or
                      (relative.parts[0] == "references" and relative.suffix == ".md")))):
                continue
            output = target / relative
            output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with output.open("xb") as file:
                file.write(archive.read(entry))
        if not drive.installed(target):
            raise _ERROR(invalid)


async def _install() -> None:
    # Never overwrite a user's existing Codex setup, deployed location or account.
    target = drive.PRIVATE_SKILL_DIR
    if drive.skill_dir() != target or target.exists() or target.is_symlink():
        raise _ERROR("检测到已有或托管的夸克组件目录，请先核对原有安装")
    try:
        package = await _download_package()
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".quark-", dir=target.parent) as folder:
            stage = Path(folder) / target.name
            await asyncio.get_running_loop().run_in_executor(None, _unpack_package, package, stage)
            code, version, _ = await drive._run_process(
                drive._node_binary(), str(stage / "scripts" / "quark-drive.cjs"), "--version",
                timeout=15.0, cwd=stage,
            )
            if code != 0 or not version.strip():
                raise _ERROR("夸克组件自检未通过，请稍后重试")
            stage.rename(target)
    except (httpx.HTTPError, OSError, ValueError, AttributeError, zipfile.BadZipFile) as exc:
        raise _ERROR("未能安装夸克官方组件，请检查网络和本机目录权限后重试") from exc


class QuarkSetup:
    """One local desktop account. Never retain token, account data or CLI stdout."""

    def __init__(self):
        self.login_task: Optional[asyncio.Task] = None
        self.installing = False
        self.checked = 0.0
        self.checked_path = ""
        self.authenticated: Optional[bool] = None
        self.detail = ""

    async def status(self) -> Dict[str, Any]:
        version = await drive.node_version()
        node = drive.node_ready(version)
        root = drive.skill_dir()
        installed = drive.installed(root)
        cli = str(root / "scripts" / "quark-drive.cjs")
        pending = self.login_task is not None and not self.login_task.done()
        auth = None
        if not node:
            detail = "请先安装 Node.js 16 或更高版本，安装后返回检测"
        elif self.installing:
            detail = "正在准备夸克网盘官方组件"
        elif not installed:
            detail = "请先安装夸克网盘官方组件"
        elif pending:
            detail = "请在系统浏览器中完成夸克授权，然后返回此处"
        elif self.checked_path == cli and time.monotonic() - self.checked < 600:
            auth, detail = self.authenticated, self.detail
        else:
            detail = "夸克网盘组件已安装，请检测授权状态"
        return {
            "node_ready": node, "node_version": version, "installed": installed,
            "authenticated": auth, "ready": auth is True, "login_pending": pending,
            "cli_path": cli, "detail": detail,
        }

    async def _authenticate(self, cli: str, login: bool) -> None:
        command = "login" if login else "get-user-info"
        auth = None
        detail = ("浏览器授权未完成，请返回检测或重新发起授权" if login else
                  "暂时无法核验授权，请检查网络后重新检测")
        try:
            async with drive.cli_lock():
                exit_code, stdout, _ = await drive._run_process(
                    drive._node_binary(), cli, command,
                    "--session-input", "授权夸克网盘" if login else "检测夸克网盘授权",
                    "--session-id", drive._session_id(), timeout=330.0 if login else 35.0,
                    cwd=Path(cli).parent.parent,
                )
            rows = drive._parse_ndjson(stdout)
            row = next((row for row in reversed(rows) if row.get("type") == "result"), {})
            code = int(str(row.get("code")))
            message = str(row.get("msg") or "").lower()
            if (exit_code == 0 and code == 0) or (login and code == -118):
                auth, detail = True, "夸克网盘已授权，可以在 AI 增强中使用"
            elif (row.get("action") == "not_authenticated" or code == -1408 or
                  (code < 0 and any(marker in message for marker in ("未授权", "授权过期", "未登录", "认证", "token")))):
                auth, detail = False, "夸克网盘未授权或授权已过期，请在浏览器中授权"
        except (OSError, _ERROR, TypeError, ValueError):
            # Do not expose private command output, URLs or login credentials.
            pass
        self.checked = time.monotonic()
        self.checked_path = cli
        self.authenticated, self.detail = auth, detail

    async def run(self, action: str) -> Dict[str, Any]:
        state = await self.status()
        if not state["node_ready"]:
            raise _ERROR(state["detail"])
        if state["login_pending"]:
            return state
        if self.installing:
            raise _ERROR("正在准备夸克网盘组件，请稍候")
        if action == "install":
            if not state["installed"]:
                self.installing = True
                try:
                    await _install()
                    self.checked_path = ""
                finally:
                    self.installing = False
        elif not state["installed"]:
            raise _ERROR(state["detail"])
        elif action == "login":
            self.login_task = asyncio.create_task(self._authenticate(state["cli_path"], True))
            return dict(state, authenticated=None, ready=False, login_pending=True,
                        detail="请在系统浏览器中完成夸克授权，然后返回此处")
        elif action == "check":
            await self._authenticate(state["cli_path"], False)
        else:
            raise _ERROR("不支持的夸克设置操作")
        return await self.status()


setup = QuarkSetup()


def register_routes(router, require_management):
    def require_local(request: Request):
        require_management(request)
        if not platform_enabled("quark"):
            raise HTTPException(404, "当前平台不支持夸克网盘")
        if not (request.client and is_loopback_client(request.client.host)
                and is_loopback_client(request.url.hostname)):
            raise HTTPException(403, "请在本机打开夸克网盘设置")
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "请在本机 Stella 页面中操作")

    @router.get("/api/quark-drive/setup/status")
    async def quark_setup_status(request: Request, response: Response):
        require_local(request)
        response.headers["Cache-Control"] = "no-store"
        return await setup.status()

    @router.post("/api/quark-drive/setup/{action}")
    async def quark_setup_action(action: str, request: Request, payload: Dict[str, Any]):
        require_local(request)
        if action not in {"install", "login", "check"}:
            raise HTTPException(404, "不支持的夸克设置操作")
        if payload or request.query_params or request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(400, "夸克网盘设置不接受其他参数")
        try:
            return await setup.run(action)
        except _ERROR as exc:
            raise HTTPException(400, str(exc)) from exc

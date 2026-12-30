"""Same-origin bridge for the Windows source browser's update button."""
import hmac
import ipaddress
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import uuid

from fastapi import HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from scripts.windows import source_recovery
from scripts.windows.source_worker import check_source_update


class UpdateRequest(BaseModel):
    expectedRevision: str


def verify_shortcut(root):
    import ctypes
    desktop = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, desktop) != 0:
        raise RuntimeError('无法定位桌面快捷方式。')
    shortcut = Path(desktop.value) / 'Stella Source (Browser).lnk'
    script = root / 'scripts/windows/source_browser_shortcut.py'
    result = subprocess.run([sys.executable, str(script), 'verify', str(shortcut), '--root', str(root)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=20,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('无法确认当前桌面快捷方式，请先检查已有安装。')


def launch_helper(root, revision, nonce):
    script = root / 'scripts/windows/source-update-browser.ps1'
    if not script.is_file():
        raise RuntimeError('找不到更新窗口程序。')
    return subprocess.Popen(['powershell.exe', '-NoExit', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                             '-File', str(script), '-CurrentRoot', str(root), '-ExpectedRevision', revision,
                             '-AuthorizationNonce', nonce],
                            cwd=str(root.parent), creationflags=subprocess.CREATE_NEW_CONSOLE)


def install_routes(app, root, runtime, port=18865, *, checker=check_source_update,
                   verifier=verify_shortcut, launcher=launch_helper):
    token = secrets.token_urlsafe(32)
    guard = threading.Lock()
    state = {'started': False, 'offered': None}
    allowed_hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}

    def authorize(request, *, require_token=False, require_origin=False):
        try:
            peer = ipaddress.ip_address(request.client.host if request.client else '')
        except ValueError:
            raise HTTPException(403, 'invalid_peer')
        host = request.headers.get('host', '').lower()
        fetch_site = request.headers.get('sec-fetch-site', '')
        if (not peer.is_loopback or host not in allowed_hosts
                or request.headers.get('x-stella-source-update') != 'browser-v1'
                or (fetch_site and fetch_site != 'same-origin')):
            raise HTTPException(403, 'invalid_source_update_request')
        if require_origin and request.headers.get('origin') != 'http://' + host:
            raise HTTPException(403, 'invalid_origin')
        if require_token and not hmac.compare_digest(request.headers.get('x-stella-source-token', ''), token):
            raise HTTPException(403, 'invalid_source_update_token')

    @app.get('/api/source-update/session')
    async def session(request: Request):
        authorize(request)
        return JSONResponse({'enabled': True, 'token': token}, headers={'Cache-Control': 'no-store'})

    @app.get('/api/source-update/status')
    async def status(request: Request):
        authorize(request, require_token=True)
        result = await run_in_threadpool(checker, root)
        if result.get('event') == 'error':
            revision = await run_in_threadpool(source_recovery.offer, root) if result.get('missing') else None
            if revision:
                state['offered'] = revision
                return JSONResponse({'event': 'repair', 'source': True, 'repairRevision': revision},
                                    headers={'Cache-Control': 'no-store'})
            raise HTTPException(503, result.get('message', '暂时无法检查更新。'))
        return JSONResponse(result, headers={'Cache-Control': 'no-store'})

    @app.post('/api/source-update/repair')
    async def repair(body: UpdateRequest, request: Request):
        authorize(request, require_token=True, require_origin=True)
        if not guard.acquire(blocking=False):
            raise HTTPException(409, '正在准备更新或修复，请稍后重试。')
        try:
            if state['started'] or state['offered'] != body.expectedRevision:
                raise HTTPException(409, '当前安装状态已变化，请重新检查。')
            try:
                revision = await run_in_threadpool(source_recovery.restore, root, body.expectedRevision, verifier)
            except source_recovery.RepairError as exc:
                raise HTTPException(409, str(exc)) from exc
            except source_recovery.FAILURES + (RuntimeError,) as exc:
                raise HTTPException(409, '无法核对快捷方式、源码或版本清单，请保留原安装。') from exc
            state['offered'] = None
            return JSONResponse({'restored': revision}, headers={'Cache-Control': 'no-store'})
        finally:
            guard.release()

    @app.post('/api/source-update/install')
    async def start(body: UpdateRequest, request: Request):
        authorize(request, require_token=True, require_origin=True)
        if not re.fullmatch(r'[0-9a-f]{40}', body.expectedRevision):
            raise HTTPException(400, 'invalid_revision')
        if not guard.acquire(blocking=False):
            raise HTTPException(409, '更新已在准备。')
        try:
            if state['started']:
                raise HTTPException(409, '更新已在准备。')
            result = await run_in_threadpool(checker, root)
            if result.get('event') == 'error':
                raise HTTPException(503, result.get('message', '暂时无法检查更新。'))
            if not result.get('available') or result.get('build') != body.expectedRevision:
                raise HTTPException(409, '稳定版本已变化，请重新检查更新。')
            try:
                await run_in_threadpool(verifier, root)
                nonce = uuid.uuid4().hex
                await run_in_threadpool(launcher, root, body.expectedRevision, nonce)
                # The server consumes this only after the helper has started.
                descriptor = os.open(runtime / 'stop-request',
                                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
                os.close(descriptor)
                authorization = runtime / ('update-authorization-' + nonce)
                descriptor = os.open(authorization,
                                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
                with os.fdopen(descriptor, 'w', encoding='ascii') as stream:
                    stream.write(body.expectedRevision)
                    stream.flush()
                    os.fsync(stream.fileno())
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                raise HTTPException(503, '无法安全启动更新，请保留当前安装并检查。') from exc
            state['started'] = True
            return JSONResponse({'started': True}, headers={'Cache-Control': 'no-store'})
        finally:
            guard.release()

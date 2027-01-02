#!/usr/bin/env python3
"""Verify an app with a disposable profile; never inspect or change live data."""
import json
import os
from pathlib import Path
import plistlib
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

from source_check import checkout, CheckoutProblem, components_match


def request(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=3) as response:
        return response.status, response.read()


def confirm_background_webview(runtime, token, child, started_ns, *, timeout=21):
    """Acknowledge only this launch's native document, then verify a clean exit."""
    ready = runtime / ('webview-ready-' + token)
    done = runtime / ('verify-complete-' + token)
    expected = token.encode('ascii')
    deadline = time.monotonic() + timeout
    while True:
        if child.poll() is not None:
            raise RuntimeError('测试客户端在工作台确认前提前退出')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('等待后台工作台载入超时')
        # The native writer creates a new file before filling it. A partial
        # prefix can be retried, but never follow a link or block on a FIFO.
        try:
            fd = os.open(ready, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            data = b''
        except OSError as exc:
            raise RuntimeError('无法核验工作台就绪标记') from exc
        else:
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_mtime_ns < started_ns:
                    raise RuntimeError('工作台就绪标记无效或已过期')
                data = os.read(fd, len(expected) + 1)
            finally:
                os.close(fd)
        if data == expected:
            if child.poll() is not None:
                raise RuntimeError('测试客户端在工作台确认前提前退出')
            try:
                done.touch(exist_ok=False)
            except FileExistsError as exc:
                raise RuntimeError('工作台确认标记已存在') from exc
            break
        if not expected.startswith(data):
            raise RuntimeError('工作台就绪标记与本次验证不一致')
        time.sleep(min(.1, remaining))
    if child.wait(timeout=150) != 0:
        raise RuntimeError('测试客户端未正常退出')


def verify(app, root):
    checks = {}
    with (app / 'Contents/Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    if info.get('CFBundleIdentifier') != 'com.stella.source.native' or Path(info.get('StellaSourceRoot', '')).resolve() != root.resolve():
        raise RuntimeError('应用与指定源码目录不一致')
    checks['app_identity'] = True
    try:
        _, revision, _ = checkout(root, recover=False)
    except CheckoutProblem as exc:
        raise RuntimeError(str(exc)) from exc
    if not components_match(app, root, info, revision):
        raise RuntimeError('更新组件或应用编译版本与源码不一致，请重建实际应用入口')
    checks['source_update_components'] = True
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix='stella-source-verify-') as folder:
        runtime = Path(folder)
        token = str(uuid.uuid4())
        env = dict(os.environ, STELLA_SOURCE_RUNTIME=folder, STELLA_SOURCE_TEST_PORT=str(port),
                   STELLA_SOURCE_TEST_AUTO_QUIT='20', STELLA_SOURCE_TEST_UPDATE_QUIT='1',
                   STELLA_SOURCE_TEST_WEBVIEW_TOKEN=token,
                   STELLA_SOURCE_TEST_DISABLE_STATISTICS='1')
        for name in ('PYTHONHOME', 'PYTHONPATH', '__PYVENV_LAUNCHER__', 'VIRTUAL_ENV', 'STELLA_SOURCE_UPDATE_CHECK_TOKEN'):
            env.pop(name, None)
        with (runtime / 'verify.log').open('w') as log:
            started_ns = time.time_ns()
            child = subprocess.Popen([str(app / 'Contents/MacOS/Stella')], env=env,
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline and child.poll() is None:
                    try:
                        status, body = request(f'http://127.0.0.1:{port}/')
                        if status == 200 and b'<html' in body.lower():
                            break
                    except (OSError, urllib.error.URLError):
                        pass
                    time.sleep(.5)
                else:
                    raise RuntimeError('测试客户端未能启动或首页未就绪')
                checks['home'] = True
                status, body = request(f'http://127.0.0.1:{port}/api/case-manager/cases')
                if status != 200 or not isinstance(json.loads(body).get('items'), list):
                    raise RuntimeError('案件接口未通过检查')
                checks['case_api'] = True
                marker = (runtime / 'source-ready-revision').read_text(encoding='ascii').strip()
                if marker != revision:
                    raise RuntimeError('就绪版本标记与源码不一致')
                checks['ready_revision'] = marker
                db = runtime / 'legal_kb.db'
                with sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True) as connection:
                    result = connection.execute('PRAGMA quick_check').fetchall()
                if result != [('ok',)]:
                    raise RuntimeError('空白资料数据库完整性检查失败')
                checks['database_quick_check'] = 'ok'
                # Exit promptly after both the native document and server checks
                # pass. The native auto-quit timer is still the fallback.
                confirm_background_webview(runtime, token, child, started_ns)
                checks['background_webview'] = True
                checks['normal_exit'] = True
                with socket.socket() as sock:
                    # HTTP connections may leave TIME_WAIT after a clean exit.
                    # Match the server's reusable bind while still rejecting a listener.
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(('127.0.0.1', port))
                checks['port_released'] = True
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
    return checks


def main():
    try:
        checks = verify(Path(sys.argv[1]).expanduser(), Path(sys.argv[2]).expanduser())
        print(json.dumps({'ok': True, 'scope': 'disposable_profile', 'checks': checks}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, IndexError, RuntimeError, subprocess.SubprocessError, sqlite3.Error) as exc:
        print(json.dumps({'ok': False, 'scope': 'disposable_profile', 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())

#!/usr/bin/env python3
"""Update a managed macOS source installation without touching its live profile.

This process is started by the installed source client, after the user confirms.
It runs from the old checkout, waits for the old app to quit, holds the runtime
lock, tests a separate candidate, backs up the profile, and atomically swaps the
two app bundles. Failures before the swap leave the original entry untouched.
"""
import argparse
import ctypes
import fcntl
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
import uuid
import importlib.util

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts import source_checkout, source_constraints
from scripts.macos import source_check
from scripts.court_browser_profiles import (
    CHROMIUM_ACCOUNT_PROFILES, CHROMIUM_PROFILE, COURT_SERVICE,
    is_chromium_bookkeeping_link, is_court_browser_profile,
)

OFFICIAL = 'https://github.com/liu-zongjin/apex-legal-os.git'
STABLE_REF = 'refs/heads/stella-stable'
REVISION = re.compile(r'^[0-9a-f]{40}$')


class UpdateError(Exception):
    pass


class ErrorLog:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, kind, value, trace):
        if kind is not None:
            traceback.print_exception(kind, value, trace, file=self.log)
        return False


def status(message, *, step=None, log=None):
    message = message.replace('\n', ' ')
    # STATUS remains for previously installed helpers. STAGE is a step count,
    # not a prediction of bytes downloaded or remaining time.
    print('STATUS ' + message, flush=True)
    if step is not None:
        print(f'STAGE {step} 8 {message}', flush=True)
    if log is not None:
        print(time.strftime('%Y-%m-%d %H:%M:%S') + ' ' + message, file=log, flush=True)


def checked_checkout(root, *, recover=True):
    try:
        return source_check.checkout(root, recover=recover)
    except source_check.CheckoutProblem as exc:
        raise UpdateError(str(exc)) from exc


def identify(root, app, runtime):
    """Reject developer, modified, ambiguous or overlapping installations."""
    for path in (root, app, runtime):
        if not path.is_absolute() or path.is_symlink() or not path.is_dir():
            raise UpdateError('安装路径或资料目录无效，请保留现状并检查。')
    root, app, runtime = (path.resolve(strict=True) for path in (root, app, runtime))
    if root == runtime or root in runtime.parents or runtime in root.parents or runtime in app.parents:
        raise UpdateError('源码、应用和资料目录存在重叠，已停止更新。')
    try:
        with (app / 'Contents/Info.plist').open('rb') as stream:
            info = plistlib.load(stream)
        if (info.get('CFBundleIdentifier') != 'com.stella.source.native'
                or info.get('StellaManagedSourceUpdate') is not True
                or Path(info.get('StellaSourceRoot', '')).resolve(strict=True) != root):
            raise UpdateError('当前应用不是可自动更新的受管源码安装。')
    except (OSError, ValueError, TypeError, plistlib.InvalidFileException) as exc:
        raise UpdateError('无法确认当前应用与源码的对应关系。') from exc
    _, revision, _ = checked_checkout(root)
    if 'StellaSourceRevision' in info and info['StellaSourceRevision'] != revision:
        raise UpdateError('应用构建版本与本地源码不一致，请核对当前入口并保留原安装。')
    return root, app, runtime, revision


def managed_directory(runtime):
    base = runtime.parent / 'StellaSourceUpdates'
    if base.exists() or base.is_symlink():
        marker = base / '.stella-managed'
        if base.is_symlink() or not base.is_dir() or marker.is_symlink() or not marker.is_file():
            raise UpdateError('更新工作目录已存在但无法确认来源，已保留。')
        details = base.stat()
        if details.st_uid != os.getuid() or details.st_mode & 0o022:
            raise UpdateError('更新工作目录的所有者或权限不安全。')
    else:
        base.mkdir(mode=0o700)
        (base / '.stella-managed').write_text('Stella source updates v1\n', encoding='utf-8')
        os.chmod(base / '.stella-managed', 0o600)
    for name in ('versions', 'backups', 'logs', 'pip-cache', 'pip-locks'):
        path = base / name
        if path.is_symlink():
            raise UpdateError('更新工作目录包含链接，已停止更新。')
        path.mkdir(mode=0o700, exist_ok=True)
        if not path.is_dir() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
            raise UpdateError('更新工作目录的所有者或权限不安全。')
    return base


def wait_for_exit(pid, timeout=45):
    if pid <= 1 or pid == os.getpid():
        raise UpdateError('无法确认原应用进程。')
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        except PermissionError as exc:
            raise UpdateError('无法确认原应用是否退出。') from exc
        time.sleep(.25)
    raise UpdateError('Stella 尚未正常退出；未进行更新。')


class SourceFileLock:
    def __init__(self, path, busy_message, timeout=0):
        self.path = path
        self.busy_message = busy_message
        self.timeout = timeout
        self.file = None

    def __enter__(self):
        flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
        descriptor = os.open(self.path, flags, 0o600)
        self.file = os.fdopen(descriptor, 'r+b')
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            self.file.close()
            raise UpdateError('资料锁文件无效。')
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    self.file.close()
                    raise UpdateError(self.busy_message)
                time.sleep(.25)

    def __exit__(self, *_):
        fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
        self.file.close()


class RuntimeLock(SourceFileLock):
    def __init__(self, runtime):
        super().__init__(runtime / 'source.lock',
                         '后台仍在使用资料，未进行更新。请退出 Stella 后重试。', timeout=30)


class UpdateLock(SourceFileLock):
    def __init__(self, base):
        super().__init__(base / 'update.lock', '已有更新正在运行，请查看原更新窗口或日志。')


def prepare_checkout(base, root, current, expected, log=None):
    # A known ancestor of the current source cannot be a newer stable update.
    # This is safe even in shallow repositories; missing history falls through
    # to the complete checkout verification.
    executable, revision, metadata = checked_checkout(root)
    if revision != current:
        raise UpdateError('原源码版本已改变，请重新检查。')
    options = ['--git-dir', str(metadata)] if metadata else ['-C', str(root)]
    older = subprocess.run([executable, *options, 'merge-base', '--is-ancestor', expected, current],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=60, check=False)
    if current != expected and older.returncode == 0:
        raise UpdateError('当前稳定版本早于本机源码，已停止更新以避免降级并保留本机修改。')
    try:
        candidate = source_checkout.prepare(base / 'versions', root, current, expected, independent=True,
                                            official=OFFICIAL, executable=executable,
                                            progress=lambda message: status(message, log=log))
        # A detached, self-contained candidate must remain usable without the cache.
        with (candidate / '.git/stella-source-candidate').open('x', encoding='ascii') as marker:
            marker.write(expected + '\n')
        return candidate
    except source_checkout.CheckoutError as exc:
        raise UpdateError(str(exc)) from exc


def run_step(command, env, log, timeout):
    try:
        with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=log,
                              stderr=subprocess.STDOUT, start_new_session=True) as child:
            try:
                exit_code = child.wait(timeout=timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                # The shell may have spawned pip or its build tools. This group
                # belongs to the isolated candidate, separate from the live app.
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                    child.wait(timeout=5)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    pass
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UpdateError('准备新版本超时或无法启动，请查看本地日志。') from exc
    if exit_code:
        raise UpdateError('准备新版本失败，请查看本地日志。')


def build_candidate(candidate, candidate_app, base, log, current_root):
    env = dict(os.environ, STELLA_SOURCE_APP_DIR=str(candidate_app),
               STELLA_SOURCE_PIP_CACHE=str(base / 'pip-cache'))
    for key in ('PYTHONHOME', 'PYTHONPATH', '__PYVENV_LAUNCHER__', 'VIRTUAL_ENV'):
        env.pop(key, None)
    # This updater already runs in the existing installation's venv. Pass its
    # base interpreter to the candidate, including older install scripts that
    # only search PATH. Do not point the new venv at the old venv, which may
    # be removed after the update.
    base_python = getattr(sys, '_base_executable', None)
    if not env.get('STELLA_PYTHON') and base_python:
        env['STELLA_PYTHON'] = base_python
    if (candidate / 'scripts/source-browser-files.json').is_file():
        env['STELLA_DOWNLOAD_REGION'] = 'cn'
    env.pop('STELLA_SOURCE_PIP_LOCK', None)
    lock = base / 'pip-locks' / (uuid.uuid4().hex + '.txt')
    try:
        if source_constraints.create(current_root, candidate, current_root / '.venv/bin/python', 'macos', lock):
            env['STELLA_SOURCE_PIP_LOCK'] = str(lock)
    except source_constraints.ConstraintError as exc:
        raise UpdateError(str(exc)) from exc
    script = candidate / 'scripts/macos/source-install.sh'
    if not script.is_file():
        raise UpdateError('候选源码缺少安装脚本。')
    for action, timeout in (('check', 120), ('install', 3600), ('diagnose', 120), ('client', 1800)):
        try:
            run_step(['/bin/bash', str(script), action], env, log, timeout)
        except UpdateError as exc:
            if action == 'install':
                raise UpdateError('依赖准备未完成，请检查本地日志中的网络连接或依赖冲突。旧版本未更改。') from exc
            raise
    if not (candidate_app / 'Contents/MacOS/Stella').is_file():
        raise UpdateError('候选客户端未生成。')


def verify_candidate(candidate, candidate_app, expected):
    if checked_checkout(candidate, recover=False)[1] != expected:
        raise UpdateError('候选源码在准备期间发生变化，未切换应用。')
    try:
        with (candidate_app / 'Contents/Info.plist').open('rb') as stream:
            info = plistlib.load(stream)
        if (info.get('CFBundleIdentifier') != 'com.stella.source.native'
                or info.get('StellaManagedSourceUpdate') is not True
                or Path(info.get('StellaSourceRoot', '')).resolve(strict=True) != candidate):
            raise UpdateError('候选应用与源码目录不一致。')
        if not source_check.components_match(candidate_app, candidate, info, expected):
            raise UpdateError('候选应用的更新组件或编译版本与源码不一致，未切换应用。')
        executable = candidate_app / 'Contents/MacOS/Stella'
        if executable.is_symlink() or not executable.is_file() or not os.access(executable, os.X_OK):
            raise UpdateError('候选应用缺少必要的执行文件。')
        subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(candidate_app)],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=120, check=True)
    except (OSError, ValueError, TypeError, plistlib.InvalidFileException, subprocess.SubprocessError) as exc:
        raise UpdateError('候选应用校验失败，未切换。') from exc


def local_request(url, timeout):
    # Health checks must never send the recipient's loopback traffic to a proxy.
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=timeout)


def free_port():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        return listener.getsockname()[1]


def log_smoke_failure(runtime, exit_code, log):
    # The disposable backend writes to its own log, which is removed on exit.
    # Keep just the exception class and code location, never the raw traceback.
    reason = '等待首页超时' if exit_code is None else f'客户端提前退出，退出码 {exit_code}'
    print(f'空白资料验证失败：{reason}', file=log, flush=True)
    path = runtime / 'server.log'
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                return
            stream.seek(max(0, info.st_size - 16384))
            tail = stream.read(16384).decode('utf-8', errors='replace')
    except OSError:
        return  # The client can exit before opening the backend log.
    frames = re.findall(r'^  File "[^"\n]*/([\w.-]+\.py)", line (\d+)', tail, re.MULTILINE)
    errors = re.findall(r'^(?:\w+\.)*(\w+(?:Error|Exception))(?::|$)', tail, re.MULTILINE)
    if frames and errors:
        name, line = frames[-1]
        print(f'后台启动异常：{errors[-1]} ({name}:{line})', file=log, flush=True)


def smoke_test(candidate_app, base, log):
    port = free_port()
    with tempfile.TemporaryDirectory(prefix='smoke-', dir=base) as folder:
        env = dict(os.environ, STELLA_SOURCE_RUNTIME=folder,
                   STELLA_SOURCE_TEST_AUTO_QUIT='12', STELLA_SOURCE_TEST_PORT=str(port),
                   STELLA_SOURCE_TEST_DISABLE_STATISTICS='1')
        child = subprocess.Popen([str(candidate_app / 'Contents/MacOS/Stella')],
                                 env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        ready = False
        try:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline and child.poll() is None:
                try:
                    with local_request(f'http://127.0.0.1:{port}/', timeout=2) as response:
                        ready = response.status == 200 and b'<html' in response.read(8192).lower()
                    if ready:
                        break
                except (OSError, urllib.error.URLError):
                    time.sleep(.5)
            if not ready:
                log_smoke_failure(Path(folder), child.poll(), log)
                raise UpdateError('候选客户端未能在空白资料中正常启动。旧版本未更改，请查看更新日志。')
            if child.wait(timeout=150) != 0:
                raise UpdateError('候选客户端未能正常退出。')
        except subprocess.TimeoutExpired as exc:
            raise UpdateError('候选客户端退出超时。') from exc
        finally:
            # This is only the child launched above with a newly created empty
            # profile. Never terminate the user's existing application/server.
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def _profile_directory_present(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(mode):
        raise UpdateError('法院服务浏览器资料目录不是普通目录，无法自动备份。')
    return True


def _chromium_profile_directories(runtime):
    for parent in (runtime / 'data', runtime / COURT_SERVICE):
        if not _profile_directory_present(parent):
            return
    legacy = runtime / CHROMIUM_PROFILE
    if _profile_directory_present(legacy):
        yield legacy
    accounts = runtime / CHROMIUM_ACCOUNT_PROFILES
    if _profile_directory_present(accounts):
        for profile in accounts.iterdir():
            if is_court_browser_profile(profile.relative_to(runtime)) and _profile_directory_present(profile):
                yield profile


def ensure_browser_stopped(runtime):
    host = socket.gethostname()
    unknown = '法院服务浏览器的状态无法确认，请关闭浏览器后重试。'
    for profile in _chromium_profile_directories(runtime):
        lock = profile / 'SingletonLock'
        try:
            mode = lock.lstat().st_mode
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise UpdateError(unknown) from exc
        if not stat.S_ISLNK(mode):
            raise UpdateError(unknown)
        try:
            hostname, separator, pid = os.readlink(lock).rpartition('-')
        except OSError as exc:
            raise UpdateError(unknown) from exc
        if (not separator or hostname not in (host, host.split('.')[0])
                or re.fullmatch(r'[0-9]{1,10}', pid) is None or not 0 < int(pid) <= 2**31 - 1):
            raise UpdateError(unknown)
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            continue
        except OSError as exc:
            raise UpdateError(unknown) from exc
        raise UpdateError('法院服务浏览器仍在使用资料，请关闭后重试。')


def profile_snapshot(runtime, include_inode=True):
    total = 0
    entries = {}
    for parent, dirs, files in os.walk(runtime, followlinks=False):
        for name in dirs + files:
            path = Path(parent) / name
            relative = path.relative_to(runtime)
            entry = path.lstat()
            if stat.S_ISLNK(entry.st_mode):
                if not is_chromium_bookkeeping_link(relative):
                    raise UpdateError('资料目录包含无法自动备份的链接，请让 AI 协助检查。')
                entries[str(relative)] = ('link', os.readlink(path))
            elif stat.S_ISREG(entry.st_mode):
                total += entry.st_size
                entries[str(relative)] = ('file', entry.st_size, entry.st_mtime_ns,
                                          entry.st_ino if include_inode else None)
            elif stat.S_ISDIR(entry.st_mode):
                entries[str(relative)] = ('dir',)
            else:
                raise UpdateError('资料目录包含链接或特殊文件，无法自动完整备份，请让 AI 协助检查。')
    return total, entries


def backup_profile(runtime, base):
    ensure_browser_stopped(runtime)
    size, before = profile_snapshot(runtime)
    if shutil.disk_usage(base).free < size + 256 * 1024 * 1024:
        raise UpdateError('磁盘空间不足，无法完整备份资料。')
    container = base / 'backups' / (time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex)
    container.mkdir(mode=0o700)
    # A partial copy is retained for diagnosis and is never labelled complete.
    target = container / 'profile'
    shutil.copytree(runtime, target, symlinks=True, copy_function=shutil.copy2)
    ensure_browser_stopped(runtime)
    after_size, after = profile_snapshot(runtime)
    copied_size, copied = profile_snapshot(target, include_inode=False)
    comparable = {key: (value[:3] + (None,) if value[0] == 'file' else value)
                  for key, value in before.items()}
    if after_size != size or after != before or copied_size != size or copied != comparable:
        raise UpdateError('资料备份期间文件发生变化；未切换应用。')
    (container / 'backup-complete').write_text('complete\n', encoding='ascii')
    return target


def atomic_swap(first, second):
    """Use macOS rename swap so interruption cannot leave the entry missing."""
    if first.is_symlink() or second.is_symlink() or not first.is_dir() or not second.is_dir():
        raise UpdateError('应用入口或候选应用不是普通目录。')
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        rename = libc.renamex_np
    except AttributeError as exc:
        raise UpdateError('此系统不支持安全切换应用。') from exc
    rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(os.fsencode(first), os.fsencode(second), 0x00000002) != 0:  # RENAME_SWAP
        error = ctypes.get_errno()
        raise UpdateError('无法安全切换应用：' + os.strerror(error))


def launch_updated(app, runtime, expected):
    token = str(uuid.uuid4())
    marker = runtime / ('update-client-ready-' + token)
    env = dict(os.environ, STELLA_SOURCE_RUNTIME=str(runtime), STELLA_SOURCE_UPDATE_CHECK_TOKEN=token)
    for key in ('STELLA_SOURCE_TEST_PORT', 'STELLA_SOURCE_TEST_AUTO_QUIT', 'STELLA_SOURCE_TEST_UPDATE_QUIT',
                'STELLA_SOURCE_TEST_DISABLE_STATISTICS', 'PYTHONHOME', 'PYTHONPATH',
                '__PYVENV_LAUNCHER__', 'VIRTUAL_ENV'):
        env.pop(key, None)
    child = subprocess.Popen([str(app / 'Contents/MacOS/Stella')], env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and child.poll() is None:
            try:
                revision = (runtime / 'source-ready-revision').read_text(encoding='ascii').strip()
                if revision == expected and marker.is_file() and not marker.is_symlink():
                    with local_request('http://127.0.0.1:18866/', timeout=2) as response:
                        if response.status == 200:
                            return True
            except (OSError, UnicodeError, urllib.error.URLError):
                pass
            time.sleep(.5)
        return False
    finally:
        marker.unlink(missing_ok=True)


def main():
    # The helper and all Git subprocesses must target this installation even
    # when the app was started by a tool inside an unrelated repository.
    for key in source_check.LOCAL_GIT_ENV:
        os.environ.pop(key, None)
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--parent-pid', type=int, required=True)
    args = parser.parse_args()
    if not REVISION.fullmatch(args.revision):
        raise UpdateError('目标版本无效。')
    root, app, runtime, current = identify(args.root, args.app, args.runtime)
    if current == args.revision:
        raise UpdateError('当前源码已经是所选版本。')
    base = managed_directory(runtime)
    log_path = base / 'logs' / ('update-' + uuid.uuid4().hex + '.log')
    print('LOG ' + str(log_path), flush=True)
    descriptor = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8', buffering=1) as log, ErrorLog(log), UpdateLock(base):
        status('正在等待 Stella 保存并退出…', step=1, log=log)
        wait_for_exit(args.parent_pid)
        status('正在获取稳定源码并核对版本…', step=2, log=log)
        candidate = prepare_checkout(base, root, current, args.revision, log=log)
        candidate_app = app.parent / ('.Stella-update-' + uuid.uuid4().hex + '.app')
        status('正在准备依赖并编译新版本…', step=3, log=log)
        build_candidate(candidate, candidate_app, base, log, root)
        status('正在使用空白资料验证新版本…', step=4, log=log)
        smoke_test(candidate_app, base, log)
        verify_candidate(candidate, candidate_app, args.revision)
        # Candidate preparation can take a long time on a slow network. Only
        # the operations on the real profile and application need its lock.
        status('正在等待取得资料锁，以便备份和切换…', step=5, log=log)
        with RuntimeLock(runtime):
            # The app may have reopened or changed while we prepared its replacement.
            _, _, _, checked = identify(root, app, runtime)
            if checked != current:
                raise UpdateError('原源码版本已改变，未继续更新。')
            status('正在备份现有案件、附件和设置…', step=5, log=log)
            backup = backup_profile(runtime, base)
            print('BACKUP ' + str(backup), flush=True)
            _, _, _, checked = identify(root, app, runtime)
            if checked != current:
                raise UpdateError('原源码版本已改变，未切换应用。')
            verify_candidate(candidate, candidate_app, args.revision)
            ensure_browser_stopped(runtime)
            status('正在切换到新版本…', step=6, log=log)
            atomic_swap(app, candidate_app)
            # After the swap candidate_app is the complete previous bundle.
            print('PREVIOUS ' + str(candidate_app), flush=True)
        status('正在打开新版 Stella…', step=7, log=log)
        if not launch_updated(app, runtime, args.revision):
            raise UpdateError('新版启动尚未确认。旧应用和完整资料备份均已保留；请查看日志并让 AI 协助检查，勿直接覆盖数据库。')
        status('正在核对迁移资料并清理旧版本…', step=8, log=log)
        try:
            # The updater runs from the old checkout: cleanup is loaded before
            # old source removal and never relies on the new checkout's code.
            spec = importlib.util.spec_from_file_location('stella_source_cleanup', root / 'scripts/macos/source_cleanup.py')
            cleanup = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cleanup)
            report = cleanup.clean_after_confirmation(runtime, base, backup, root, candidate, app, candidate_app, args.revision)
            print('CLEANUP ' + ('已清理旧版本和备份' if report['confirmed'] and not report['retained'] else '部分项目保留，请查看更新日志'), flush=True)
            print('CLEANUP_REPORT ' + str(report), file=log, flush=True)
        except Exception as exc:
            print('CLEANUP 验收或清理未完成，请查看日志和清理记录', flush=True)
            traceback.print_exception(type(exc), exc, exc.__traceback__, file=log)
        status('更新完成。请检查原有案件与设置。', log=log)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        message = str(exc) if isinstance(exc, UpdateError) else '更新未完成；旧版本和现有资料已保留。'
        print('ERROR ' + message.replace('\n', ' '), flush=True)
        sys.exit(1)

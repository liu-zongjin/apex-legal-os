"""Source-mode adapter for the existing Windows Tauri host's worker protocol."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.python_dependency_locks import check_python
from scripts.windows.source_storage import CheckoutError, MissingMetadata, checked_revision, run_git


def check_source_update(root):
    def error(message):
        return {'event': 'error', 'message': message}

    try:
        executable, current = checked_revision(root)
    except MissingMetadata as exc:
        return dict(error(str(exc)), missing=True)
    except CheckoutError as exc:
        return error(str(exc))

    try:
        output = run_git(executable, 'ls-remote', '--refs', 'https://github.com/liu-zongjin/apex-legal-os.git',
                         'refs/heads/stella-stable', 'refs/heads/main', timeout=30)
        refs = {}
        for line in (output or '').splitlines():
            revision, separator, name = line.partition('\t')
            if separator:
                refs[name] = revision
        remote = refs.get('refs/heads/stella-stable', '')
    except (OSError, subprocess.SubprocessError):
        remote = ''
    if not re.fullmatch(r'[0-9a-f]{40}', remote):
        return error('无法从 GitHub 读取稳定版本。请检查 GitHub 网络连接或代理设置。')
    if current != remote:
        if current == refs.get('refs/heads/main'):
            return error('当前源码已是 main 的最新提交，稳定通道与其不同。请继续使用 main 更新，或等待稳定通道追上。')
        try:
            # This only asserts ancestry when the stable commit is already in
            # the local object database; an unavailable object is inconclusive.
            if run_git(executable, '-C', str(root), 'merge-base', '--is-ancestor', remote, current) is not None:
                return error('当前源码领先于稳定通道，不能回退。请继续使用 main 通道，或等待稳定通道追上。')
        except (OSError, subprocess.SubprocessError):
            pass
    return {'event': 'check', 'source': True, 'available': current != remote,
            'version': '源码 ' + remote[:8], 'build': remote}


def main():
    action = sys.argv[1] if len(sys.argv) == 2 else ''
    emit = lambda **data: print(json.dumps(data, ensure_ascii=True), flush=True)
    if action == 'probe':
        emit(event='probe', supported=True, installed=True, source=True)
        return
    if action == 'check':
        emit(**check_source_update(ROOT))
        return
    if action != 'launch':
        emit(event='error', message='源码模式请通过部署说明维护，暂不支持此操作。')
        return
    try:
        check_python(venv=True)
    except ValueError as exc:
        emit(event='error', message=str(exc))
        return
    import ctypes
    import msvcrt
    desktop = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, desktop) == 0:
        shortcut = Path(desktop.value) / "Stella Source.lnk"
        if shortcut.is_file():
            os.environ["STELLA_WORKBUDDY_LAUNCHER"] = str(shortcut)
    from scripts.windows.proactor_shutdown import install as install_shutdown_recovery
    from scripts.windows.source_server import prepare_runtime, source_revision, mark_source_ready
    install_shutdown_recovery()
    runtime = Path(os.environ['LOCALAPPDATA']) / 'StellaSource'
    runtime.mkdir(parents=True, exist_ok=True)
    with (runtime / 'source.lock').open('a+b') as lock:
        try:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            emit(event='error', message='源码工作空间已在运行，请先关闭它。')
            return
        try:
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 18865))
        except OSError:
            emit(event='error', message='端口 18865 已被占用，请先关闭占用它的应用。')
            return
        pipe = sys.stdout
        with (runtime / 'source-client.log').open('a', encoding='utf-8') as log:
            sys.stdout = sys.stderr = log
            def event(**data):
                pipe.write(json.dumps(data, ensure_ascii=True) + '\n')
                pipe.flush()
            try:
                print('Preparing source profile', file=log, flush=True)
                revision = source_revision()
                prepare_runtime(runtime, 18865, revision)
                print('Source profile ready', file=log, flush=True)
                os.chdir(ROOT)
                import uvicorn
                from backend.main import app
                class Server(uvicorn.Server):
                    async def startup(self, sockets=None):
                        await super().startup(sockets=sockets)
                        if self.started:
                            mark_source_ready(runtime, revision)
                            event(event='ready', url='http://127.0.0.1:18865/')
                server = Server(uvicorn.Config(app, host='127.0.0.1', port=18865, workers=1, log_level='warning'))
                def monitor():
                    for line in sys.stdin:
                        if line.strip() == 'stop':
                            break
                    print('Source shutdown requested', file=log, flush=True)
                    if os.environ.get('STELLA_SOURCE_TEST_DIAGNOSTICS') == '1':
                        import faulthandler
                        faulthandler.dump_traceback_later(40, file=log)
                    server.should_exit = True
                threading.Thread(target=monitor, daemon=True).start()
                print('Starting source server', file=log, flush=True)
                server.run()
                if os.environ.get('STELLA_SOURCE_TEST_DIAGNOSTICS') == '1':
                    import faulthandler
                    faulthandler.cancel_dump_traceback_later()
                print('Source server stopped', file=log, flush=True)
            except Exception:
                import traceback
                traceback.print_exc(file=log)
                event(event='error', message='源码工作空间启动失败，请查看本机 source-client.log。')


if __name__ == '__main__':
    main()

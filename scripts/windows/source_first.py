"""Windows click install. Run with the verified CPython, -I -B -S, from the small source ZIP."""
from contextlib import ExitStack
import ctypes
import http.client
import os
from pathlib import Path
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid

SCRIPTS = Path(__file__).resolve().parents[1]
PORT = 18865
LINK = 'Stella.lnk'
HELP = '我从 Stella 官网完整解压后未能安装，请协助检查网络、文件来源和电脑权限。请保留安全设置、原程序和资料。'


def is_link(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def desktop_path():
    # Use the shell folder even when the user's desktop has moved to OneDrive.
    path = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 16, None, 0, path) or not path.value:
        raise OSError('desktop')
    return Path(path.value)


def channel_ready(progress=None):
    for delay in (2, 5, 10, 0):
        try:
            return _channel_ready()
        except ssl.SSLCertVerificationError:
            raise
        except (OSError, http.client.HTTPException):
            if not delay:
                raise
            if progress:
                progress(1, f'连接中断，{delay} 秒后自动重试，请保留安装窗口。')
            time.sleep(delay)


def _channel_ready():
    # A negative preflight only. No executable or authorization comes from this reply.
    connection = http.client.HTTPSConnection('gitee.com', timeout=8)
    try:
        connection.request('GET', '/liuzongjin/stella-releases.git/info/refs?service=git-upload-pack',
                           headers={'Cache-Control': 'no-cache'})
        reply = connection.getresponse()
        if reply.status != 200:
            raise OSError('channel unavailable')
        deadline = time.monotonic() + 8
        data = bytearray()
        while len(data) < 65536:
            if time.monotonic() >= deadline:
                raise TimeoutError('channel timeout')
            block = reply.read1(65536 - len(data))
            if not block:
                break
            data.extend(block)
        return bool(re.search(rb' refs/heads/stella-releases(?:\x00|\s|$)|version 2', data))
    finally:
        connection.close()


def cache_size(folder):
    try:
        if is_link(folder):
            return 0
        return sum(p.stat().st_size for p in folder.iterdir()
                   if re.fullmatch(r'[0-9a-f]{64}(?:\.exe)?(?:\.part)?', p.name) and not is_link(p))
    except OSError:
        return 0


def free_port():
    with socket.socket() as sock:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(('127.0.0.1', PORT))


def existing_profile(base, desktop):
    runtime = base / 'StellaSource'
    return any(os.path.lexists(item) for item in (
        base/'StellaSource-Restore', runtime/'legal_kb.db', runtime/'source-ready-revision',
        runtime/'uploads', desktop/LINK, desktop/'Stella Source (Browser).lnk', desktop/'退出 Stella.lnk')) or is_link(runtime)


def upgrade_profile(base):
    """Recover the narrow gap between the two directory renames on rollback."""
    runtime = base/'StellaSource'
    pending = base/'StellaSource-Restore'
    if os.path.lexists(pending):
        if os.path.lexists(runtime) or is_link(pending) or not pending.is_dir():
            raise RuntimeError('上次恢复尚未完成。请保留本机资料和备份，联系支持人员。')
        runtime_source = pending
    else:
        runtime_source = runtime
    db = runtime_source/'legal_kb.db'
    if is_link(runtime_source) or is_link(db) or not db.is_file():
        return False
    with db.open('rb') as stream:
        if stream.read(16) != b'SQLite format 3\0':
            return False
    if runtime_source == pending:
        pending.rename(runtime)
    return True


def quick(root, revision, progress, mode='fresh'):
    """Bound the total installation time. Only show the installer's known progress lines."""
    program = root / 'scripts/windows/source_quick.py'
    if not program.is_file() or is_link(program):
        raise RuntimeError('当前版本还未提供点击安装，请等待官网更新。')
    env = dict(os.environ, STELLA_QUICK_REVISION=revision, STELLA_QUICK_DEFER_COMPONENTS='1' if mode == 'fresh' else '0',
               PYTHONUTF8='1', PYTHONUNBUFFERED='1')
    python, arguments = sys.executable, [str(program)]
    if mode in ('prepare', 'switch'):
        worker = SCRIPTS/'windows/source_upgrade.py'
        if is_link(worker) or not worker.is_file():
            raise RuntimeError('安装程序不完整。请重新复制后重试。')
        arguments = [str(worker), '--'+mode]
        if mode == 'switch':
            python = root/'.venv/Scripts/python.exe'
            if any(is_link(p) for p in (root, root/'.venv', python.parent, python)):
                raise RuntimeError('无法确认新版本的位置，已保留原资料。')
    prefixes = ('升级进度 ', '正在检查一张网', '阶段 1/3', '阶段 2/3', '阶段 3/3', '下载未完成', '依赖取件和校验完成',
                '正在创建桌面图标', '已准备好', '安装未完成。')
    child = subprocess.Popen([python, '-I', '-B', '-u', '-X', 'utf8', *arguments],
                             env=env, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                             encoding='utf8', errors='replace')
    failure = []

    def read_progress():
        with child.stdout as stream:
            for line in stream:
                if line.startswith(prefixes):
                    text = line.strip()[:120]
                    if line.startswith('安装未完成。'):
                        failure.append(text)
                    else:
                        if mode != 'prepare' or not text.startswith(('正在创建桌面图标', '已准备好')):
                            progress(text.removeprefix('升级进度 '))

    pump = threading.Thread(target=read_progress, daemon=True)
    pump.start()
    try:
        result = child.wait(timeout=None if mode == 'switch' else 45 * 60)
    except subprocess.TimeoutExpired:
        child.terminate()
        child.wait(timeout=10)
        raise RuntimeError('安装等待超时。已保留下载缓存，稍后可以重试。') from None
    finally:
        pump.join(timeout=2)
    if result:
        raise RuntimeError(failure[-1] if failure else '安装未完成。请检查网络和可用空间后重试。')


def open_installed(root, runtime, revision, stop):
    """Launch the already verified candidate, never execute an arbitrary desktop link."""
    python = root / '.venv/Scripts/pythonw.exe'
    server = root / 'scripts/windows/source_server.py'
    if any(is_link(p) for p in (root, root/'.venv', python.parent, python, server.parent, server)):
        raise OSError('unexpected link')
    # Installer-only Git settings must not change the subsequent desktop session.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
    # The welcome process uses -X utf8, which is not inherited by pythonw.
    env['PYTHONUTF8'] = '1'
    env['STELLA_FIRST_INSTALL_REVISION'] = revision
    child = subprocess.Popen([str(python), str(server), '--runtime', str(runtime), '--open-browser'],
                             cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True)
    marker = runtime / 'source-ready-revision'
    until = time.monotonic() + 90
    while not stop.wait(.4) and time.monotonic() < until and child.poll() is None:
        try:
            if marker.read_text(encoding='ascii').strip() != revision:
                continue
            client = http.client.HTTPConnection('127.0.0.1', PORT, timeout=2)
            try:
                client.request('GET', '/')
                if client.getresponse().status == 200 and child.poll() is None:
                    return True
            finally:
                client.close()
        except (OSError, http.client.HTTPException):
            continue
    return False


class Installation:
    def __init__(self, base):
        self.base = base
        self.versions = base / 'StellaSourceVersions'
        self.runtime = base / 'StellaSource'
        self.stop = threading.Event()
        self.resume = None
        self.space_confirmed = False
        self.upgrading = False

    def run(self, progress):
        message = '无法访问桌面。请确认桌面文件夹可以打开，再点「重试」。'
        try:
            self.desktop = desktop_path()
            if not self.desktop.is_dir():
                raise OSError('desktop')
            existing = existing_profile(self.base, self.desktop)
            if self.upgrading and not existing:
                return 'stop', '原资料位置发生变化，请保留文件并联系支持人员。'
            self.upgrading = existing
            if existing and not upgrade_profile(self.base):
                return 'stop', '未找到可核实的原资料库。已保留文件，请联系支持人员检查。'
            if is_link(self.versions):
                return 'stop', '安装位置需要检查。请联系支持人员。已保留原有文件。'
            message = '本机连接暂时不可用。请保存工作，重启电脑后再试。'
            if not existing:
                free_port()
            if not self.space_confirmed and shutil.disk_usage(self.base).free < 2 * 1024**3:
                if existing:
                    return 'retry', '可用空间不足，无法安全升级。请先腾出空间，原资料已保留。'
                return 'space', '可用空间不足 2 GB，解压时可能不够用。可点「查看存储」先整理，或继续安装。'
            message = '连不上下载服务，请确认电脑联网后重试。'
            progress(1, '正在确认国内下载服务是否就绪。')
            if not channel_ready(progress):
                return 'stop', '下载服务还未提供可安装的版本，请等待官网更新。已有资料和程序不受影响。'
            from source_first_tools import ensure_git
            import source_routes
            message = '工具尚未准备好，请查看任务栏中的安装窗口，完成后点「重试」。'
            progress(2, '正在准备电脑所需工具。已有的工具会直接使用。')
            with ExitStack() as preparation:
                git = ensure_git(lambda text: progress(2, text), preparation=preparation)
                message = '无法核实版本或下载来源。请检查网络和电脑日期，再点「重试」。'
                progress(3, '正在核对发布签名并下载 Stella。')
                self.versions.mkdir(exist_ok=True)
                root, previous = self.resume or (self.versions / ('candidate-' + uuid.uuid4().hex), None)
                if previous and not (root/'.venv/.stella-source-managed').is_file():
                    root, previous = self.versions / ('candidate-' + uuid.uuid4().hex), None
                self.resume = None
                try:
                    revision = source_routes.bootstrap(root, git, resume_revision=previous,
                                                       progress=lambda text: progress(3, text))
                except source_routes.Unavailable:
                    return 'retry', message
            self.resume = (root, revision)
            message = '安装未完成。请先检查网络和磁盘空间，再点「重试」。'
            progress(4, '正在下载和安装工作台。网速较慢时会自动换线路。')
            if existing:
                quick(root, revision, lambda text: progress(4, text), 'prepare')
                message = '暂时无法安全升级，已保留原资料。请稍后重试。'
                progress(5, '正在备份和核对原资料。请保持电脑开机。')
                quick(root, revision, lambda text: progress(5, text), 'switch')
                return 'ready', '升级完成，原资料已备份并接入新版。以后双击桌面的 Stella 图标即可打开。'
            quick(root, revision, lambda text: progress(4, text))
            if not (self.desktop / LINK).is_file():
                return 'retry', '未能创建桌面图标。请确认桌面允许保存文件后重试。'
            progress(5, '正在打开工作台。结束等待不会关闭 Stella。')
            message = '已经安装。若工作台没有打开，请双击桌面上的「Stella」。'
            try:
                ready = open_installed(root, self.runtime, revision, self.stop)
            except (OSError, subprocess.SubprocessError):
                ready = False
            if ready:
                return 'ready', '工作台已打开。以后双击桌面的「Stella」即可。'
            return 'desktop', message
        except RuntimeError as exc:
            return 'retry', str(exc)
        except PermissionError:
            return 'retry', 'Windows 未允许这一步。请保留安全设置，请管理员核对权限。'
        except (ValueError, OSError, http.client.HTTPException, subprocess.SubprocessError):
            return 'retry', message


def prepare_environment():
    # Do not search the download folder for programs or inherit a Git checkout.
    for name in list(os.environ):
        if name.upper().startswith(('STELLA_', 'GIT_')):
            os.environ.pop(name)
    os.environ.update(STELLA_DOWNLOAD_REGION='cn', GIT_TERMINAL_PROMPT='0',
                      GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='https')
    sys.path[:0] = [str(SCRIPTS / 'windows'), str(SCRIPTS)]
    from python_dependency_locks import check_python
    check_python()


def graphical_worker():
    """Keep the same installation across retries. Only send user-facing progress."""
    prepare_environment()
    task = Installation(Path(os.environ['LOCALAPPDATA']))
    previous = 'start'
    running = None
    waiting = threading.Event()

    def send(kind, text):
        if kind == 5 and not task.upgrading:
            waiting.set()
        print('STELLA|' + str(kind) + '|' + ' '.join(str(text).splitlines())[:300], flush=True)

    def run():
        nonlocal previous
        try:
            previous, message = task.run(send)
        except Exception:
            previous, message = 'retry', '安装没有完成。请检查是否已全部解压，再点「重试」。'
        waiting.clear()
        send(previous, message)

    # Only the final wait for a new workspace can be interrupted. In particular,
    # do not interrupt an upgrade transaction when the window is closed.
    for line in sys.stdin:
        command = line.strip()
        if command == 'stop-wait':
            if waiting.is_set():
                task.stop.set()
            continue
        if running:
            running.join()
        if (command, previous) not in {('start', 'start'), ('retry', 'retry'), ('continue', 'space')}:
            return
        task.space_confirmed = previous == 'space'
        running = threading.Thread(target=run)
        running.start()
    if running:
        running.join()


def main():
    import tkinter as tk
    from tkinter import ttk
    from ctypes import wintypes
    prepare_environment()
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateEventW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.SetEvent.argtypes = (wintypes.HANDLE,)
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    wake = kernel.CreateEventW(None, False, False, r'Local\StellaSourceWelcomeActivate')
    lock = kernel.CreateMutexW(None, False, r'Local\StellaSourceWelcome')
    if not lock or not wake:
        raise OSError('single instance')
    if kernel.WaitForSingleObject(lock, 0) not in (0, 128):
        kernel.SetEvent(wake)
        return
    app = tk.Tk()
    app.title('安装 Stella')
    app.option_add('*Font', '{Microsoft YaHei UI} 10')
    pane = ttk.Frame(app, padding=24)
    pane.grid(sticky='nsew')
    title = ttk.Label(pane, text='安装 Stella', font=('Microsoft YaHei UI', 16, 'bold'))
    title.grid(row=0, columnspan=3, sticky='w')
    label = tk.Message(pane, text='保持联网。点击「开始安装」后会自动准备所需工具、创建桌面图标并打开工作台。已有资料和入口会保留。',
                       width=485, justify='left', anchor='w')
    label.grid(row=1, columnspan=3, sticky='ew', pady=16)
    bar = ttk.Progressbar(pane, maximum=5, length=500)
    bar.grid(row=2, columnspan=3, sticky='ew')
    status = ttk.Label(pane, text='无需输入命令。安装期间请保留进度窗口。')
    status.grid(row=3, columnspan=3, sticky='w', pady=12)
    task = Installation(Path(os.environ['LOCALAPPDATA']))
    events = queue.Queue()
    state = 'start'
    step = 0
    started = 0
    baseline = 0
    cache = task.base / 'StellaSourceDownloads'

    def copy():
        try:
            app.clipboard_clear()
            app.clipboard_append(HELP)
            status.configure(text='说明已复制，可粘贴给管理员或支持人员。')
        except tk.TclError:
            from tkinter import messagebox
            messagebox.showinfo('求助说明', HELP, parent=app)

    def worker():
        try:
            result = task.run(lambda n, msg: events.put((n, msg)))
        except Exception:
            result = ('retry', '安装未完成。请确认已完整解压后重试。原有资料会保留。')
        events.put(result)

    def start():
        nonlocal state, started, baseline, step
        if state == 'busy':
            return
        if state == 'desktop':
            try:
                os.startfile(str(task.desktop))
                app.destroy()
            except OSError:
                status.configure(text='请返回桌面，双击原图标打开。')
            return
        if state in ('stop', 'ready'):
            app.destroy()
            return
        task.space_confirmed = state == 'space'
        step, state, started, baseline = 1, 'busy', time.monotonic(), cache_size(cache)
        title.configure(text='正在检查电脑')
        label.configure(text='请稍候，转到后台后会继续安装。')
        help_button.grid_remove()
        primary.configure(text='安装中', state='disabled')
        secondary.configure(text='转到后台')
        threading.Thread(target=worker, daemon=True).start()

    def close():
        if state == 'busy':
            if step == 5 and not task.upgrading:
                task.stop.set()
            else:
                app.iconify()
        else:
            app.destroy()

    def secondary_action():
        if state == 'space':
            try:
                os.startfile('ms-settings:storagesense')
            except OSError:
                status.configure(text='请点「设置」→「系统」→「存储」。')
        else:
            close()

    def tick():
        nonlocal state, step
        if kernel.WaitForSingleObject(wake, 0) == 0:
            app.deiconify()
            app.lift()
        while not events.empty():
            kind, message = events.get_nowait()
            label.configure(text=message)
            if isinstance(kind, int):
                step = kind
                title.configure(text=f'第 {step} / 5 步    ' + ('检查电脑', '准备工具', '确认版本', '安装工作台', '打开 Stella')[step-1])
                if task.upgrading:
                    title.configure(text='正在升级 Stella' if step < 5 else '正在迁移资料')
                bar.configure(value=step-1)
                secondary.configure(text='结束等待' if step == 5 and not task.upgrading else '转到后台')
                continue
            state = kind
            app.deiconify()
            title.configure(text={'ready':'安装完成', 'desktop':'已有 Stella', 'space':'请留意磁盘空间'}.get(state, '安装未完成'))
            if state == 'ready' and task.upgrading:
                title.configure(text='升级完成')
                app.after(3000, app.destroy)
            bar.configure(value=5 if state in ('ready', 'desktop') else 0)
            status.configure(text='')
            primary.configure(text={'ready':'完成', 'stop':'关闭', 'desktop':'查看桌面', 'space':'继续安装'}.get(state, '重试'), state='normal')
            secondary.configure(text='查看存储' if state == 'space' else '关闭')
            if state in ('stop', 'ready'):
                secondary.grid_remove()
            if state != 'ready':
                help_button.grid()
        if state == 'busy':
            elapsed = int(time.monotonic() - started)
            mb = max(0, cache_size(cache) - baseline) / 1000000
            status.configure(text=f'已用 {elapsed // 60} 分 {elapsed % 60} 秒    已缓存约 {mb:.1f} MB')
        app.after(500, tick)

    secondary = ttk.Button(pane, text='关闭', command=secondary_action, width=14)
    secondary.grid(row=4, column=0, sticky='w')
    help_button = ttk.Button(pane, text='复制求助说明', command=copy, width=14)
    help_button.grid(row=4, column=1)
    help_button.grid_remove()
    primary = ttk.Button(pane, text='开始安装', command=start, width=16, default='active')
    primary.grid(row=4, column=2, sticky='e')
    app.protocol('WM_DELETE_WINDOW', close)
    app.update_idletasks()
    app.geometry(f'+{max(0,(app.winfo_screenwidth()-app.winfo_width())//2)}+{max(0,(app.winfo_screenheight()-app.winfo_height())//2)}')
    app.minsize(app.winfo_width(), app.winfo_height())
    try:
        if existing_profile(task.base, desktop_path()):
            app.after(50, start)
    except OSError:
        pass
    app.after(500, tick)
    app.mainloop()


if __name__ == '__main__':
    if sys.argv[1:] == ['--graphical-worker']:
        graphical_worker()
    else:
        main()

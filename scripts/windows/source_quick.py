"""Install a previously authenticated Windows checkout. The welcome window owns launch."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from scripts import python_dependency_locks as locks
from scripts.windows.source_storage import CheckoutError, checked_revision, ordinary

HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LINKS = ('Stella.lnk',)
MARKER = '.stella-source-managed'
# The browser server disables bytecode writes to keep its checkout clean.
# Prepare its common third-party imports once, without loading user data.
STARTUP_IMPORTS = 'import uvicorn, fastapi, pydantic, docx, bs4, httpx, openpyxl, lxml, PIL, requests'


class InstallError(Exception):
    pass


def notify(message):
    print(message, flush=True)


def desktop_directory():
    desktop = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, desktop) or not desktop.value:
        raise InstallError('无法找到桌面。请确认桌面文件夹可以打开，再点「重试」。')
    return Path(desktop.value)


def own_install_processes():
    """Contain only this short-lived worker and the processes it creates."""
    class ExtendedLimits(ctypes.Structure):
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION (Windows x64). Only LimitFlags
        # is nonzero. The remaining fields keep the documented native layout.
        _fields_ = [('cpu', ctypes.c_int64 * 2), ('flags', ctypes.c_uint32),
                    ('working_set', ctypes.c_size_t * 2), ('active', ctypes.c_uint32),
                    ('affinity', ctypes.c_size_t), ('priority', ctypes.c_uint32 * 2),
                    ('io', ctypes.c_uint64 * 6), ('memory', ctypes.c_size_t * 4)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    handle = ctypes.c_void_p
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = handle
    kernel.CreateJobObjectW.argtypes = (handle, ctypes.c_wchar_p)
    kernel.SetInformationJobObject.argtypes = (handle, ctypes.c_int, handle, ctypes.c_uint32)
    kernel.AssignProcessToJobObject.argtypes = (handle, handle)
    kernel.CloseHandle.argtypes = (handle,)
    limits = ExtendedLimits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job = kernel.CreateJobObjectW(None, None)
    if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) \
            or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        if job:
            kernel.CloseHandle(job)
        raise InstallError('Windows 无法管理本次安装任务。请联系管理员检查运行权限。')
    # Keep the non-inheritable handle alive until process exit. Windows closes
    # it even when the parent times out and terminates this worker externally.


def run(python, *args, error, timeout=120, downloads=False, cache_imports=False):
    # Keep local pip configuration, unrelated environments and personal paths out
    # of both the locked install and the lines shown in the welcome window.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('PIP_', 'PYTHON'))}
    env.update(STELLA_DOWNLOAD_REGION='cn', PYTHONUTF8='1', PYTHONSAFEPATH='1',
               PYTHONNOUSERSITE='1', PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK='1')
    flags = ['-I'] if cache_imports else ['-I', '-B']
    command = [python, *flags, '-X', 'utf8', *args]
    options = dict(cwd=ROOT, env=env, stdin=subprocess.DEVNULL, creationflags=HIDDEN)
    try:
        if downloads:
            # source_wheels gives each batch a shared network deadline, including
            # retries. Drain pip continuously, forwarding only known progress events.
            with subprocess.Popen(command, **options, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  encoding='utf-8', errors='replace') as process:
                for line in process.stdout:
                    if line.startswith('下载未完成'):
                        notify('下载未完成，正在检查其他线路和已保存的进度。')
                    elif line.startswith('依赖取件和校验完成'):
                        notify('依赖取件和校验完成，正在安装这批文件。')
                status = process.wait()
        else:
            status = subprocess.run(command, **options, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=timeout).returncode
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallError(error) from exc
    if status:
        raise InstallError(error)


def environment(root):
    folder = root / '.venv'
    marker = folder / MARKER
    scripts = folder / 'Scripts'
    python = scripts / 'python.exe'
    protect = '现有工作环境无法核实，已保留。请从新的安装目录重试。'
    fresh = not os.path.lexists(folder)
    if fresh:
        folder.mkdir()
        # NTFS compression is optional and only applies to our new environment.
        compact = Path(os.environ['SystemRoot']) / 'System32' / 'compact.exe'
        try:
            subprocess.run([compact, '/C', '/Q', folder], timeout=10, creationflags=HIDDEN,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass
        run(sys.executable, '-m', 'venv', folder, timeout=240,
            error='无法准备工作环境。请检查可用空间和安装权限，再点「重试」。')
    elif (not ordinary(folder) or not folder.is_dir() or not marker.is_file()
          or not ordinary(marker) or marker.stat().st_size > 32
          or marker.read_bytes().strip() != b'fresh-lock-v1'):
        raise InstallError(protect)
    if (not scripts.is_dir() or not ordinary(scripts)
            or any(not p.is_file() or not ordinary(p)
                   for p in (folder / 'pyvenv.cfg', python, scripts / 'pythonw.exe'))):
        raise InstallError(protect)
    run(python, root / 'scripts/python_dependency_locks.py', '--check-venv', error=protect)
    if fresh:
        with marker.open('xb') as stream:
            stream.write(b'fresh-lock-v1\r\n')
    return python


def create_links(root, python, desktop):
    helper = root / 'scripts/windows/source_browser_shortcut.py'
    protect = '桌面上已有其他入口，已保留原图标。请从原图标打开 Stella。'
    failed = '无法创建桌面图标。请确认桌面文件夹可以写入，再点「重试」。'
    desktop.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=desktop, prefix='.stella-') as temp:
        pending = []
        for name in LINKS:
            target = desktop / name
            opts = ['--root', root]
            if os.path.lexists(target):
                if not ordinary(target) or not target.is_file():
                    raise InstallError(protect)
                run(python, helper, 'verify', target, *opts, error=protect)
            else:
                staged = Path(temp) / name
                run(python, helper, 'create', staged, *opts, error=failed)
                run(python, helper, 'verify', staged, *opts, error=failed)
                pending.append((staged, target))
        # Windows rename never replaces a competing file.
        created = []
        try:
            for staged, target in reversed(pending):
                if os.path.lexists(target):
                    raise FileExistsError
                content = staged.read_bytes()
                staged.rename(target)
                created.append((target, content))
        except OSError as exc:
            for target, content in created:
                if ordinary(target) and target.read_bytes() == content:
                    target.unlink()
            raise InstallError(failed) from exc


def install(root, desktop, runtime):
    notify('阶段 1/3　正在核对安装文件并准备工作环境。')
    revision = checked_revision(root)[1]
    expected = os.environ.get('STELLA_QUICK_REVISION')
    if revision != expected or not ordinary(root):
        raise InstallError('下载的版本已变化，请重新核对下载。')
    lock = locks.verify_lock('windows-x64')
    python = environment(root)
    windows = root / 'scripts/windows'
    notify('阶段 2/3　正在下载和安装工作台，已核实的文件会直接复用。')
    run(python, root / 'scripts/source_pip_install.py', '--prepare-resume', '--',
        '--require-hashes', '--only-binary=:all:', '--no-binary=jieba', '--no-compile', '-r', lock,
        downloads=True, error='工作台还没有装好。已保留下载缓存，请检查网络和可用空间，再点「重试」。')
    notify('阶段 3/3　正在检查工作台并保存修复信息。')
    run(python, '-m', 'pip', 'check', error='工作台文件校验失败。请点「重试」。')
    run(python, '-c', STARTUP_IMPORTS, cache_imports=True,
        error='工作台启动文件未能加载。请点「重试」。')
    run(python, windows / 'source_recovery.py', root, revision, timeout=300,
        error='未能保存修复信息。请检查安装位置的可用空间，再点「重试」。')
    components = windows / 'court_components.py'
    defer = (os.environ.get('STELLA_QUICK_DEFER_COMPONENTS') == '1'
             and not os.path.lexists(runtime / 'legal_kb.db')
             and not any(os.path.lexists(desktop / name) for name in LINKS)
             and not os.environ.get('STELLA_PREVIOUS_COMPONENTS'))
    if defer:
        run(python, components, '--queue', error='无法记录首次安装进度。请点「重试」。')
    else:
        notify('正在检查一张网和扫描件识别，可能短暂打开空白测试窗口。')
        run(python, components, '--repair', timeout=1200,
            error='一张网或扫描件识别尚未准备好。请检查网络后点「重试」。')
    if checked_revision(root)[1] != revision:
        raise InstallError('安装期间文件已变化，已保留原入口。请重新核对下载。')
    notify('正在创建桌面图标。')
    create_links(root, python, desktop)
    notify('已准备好。工作台打开后会继续准备一张网和扫描件识别。' if defer else '已准备好。')


def main():
    try:
        if sys.platform != 'win32' or sys.getwindowsversion().build < 18363:
            raise InstallError('需要支持 x64 软件的 Windows 10 1909 或更新版本。')
        try:
            target = locks.current_target()
        except ValueError as exc:
            raise InstallError(str(exc)) from exc
        if target != 'windows-x64':
            raise InstallError('运行工具版本不兼容，请使用支持 Windows x64 的安装程序。')
        if (Path.cwd() != ROOT or not os.environ.get('LOCALAPPDATA') or not os.environ.get('SystemRoot')
                or os.environ.get('STELLA_SOURCE_PIP_LOCK')):
            raise InstallError('无法确认安装位置或版本，请从官方下载的入口重新安装。')
        own_install_processes()
        install(ROOT, desktop_directory(), Path(os.environ['LOCALAPPDATA']) / 'StellaSource')
    except InstallError as exc:
        notify('安装未完成。' + str(exc))
        return 1
    except (CheckoutError, ValueError):
        notify('安装未完成。无法确认安装文件的版本和完整性，请重新复制安装程序。')
        return 1
    except (OSError, subprocess.SubprocessError):
        notify('安装未完成。无法准备工作环境或保存图标，请检查可用空间和文件夹权限后重试。')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

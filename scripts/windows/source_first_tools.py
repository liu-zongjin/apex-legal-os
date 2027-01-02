"""Git bootstrap for the verified Windows source entry. Standard library only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import ctypes as c
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import uuid

if __package__ and '.' in __package__:
    from .. import source_download
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import source_download
    sys.path.pop(0)


# Keep the pin and mirrors in sync with the separately distributed source-tools.ps1.
GIT_SIZE = 75244576
GIT_SHA256 = '4666c08263a3d9e2b2631cc27a4b4b4fac67ce9815470b8fe10219dc09bd8b1f'
GIT_URLS = (
    'https://cdn.npmmirror.com/binaries/git-for-windows/v2.56.1.windows.2/Git-2.56.1.2-64-bit.exe',
    'https://mirrors.tuna.tsinghua.edu.cn/github-release/git-for-windows/git/LatestRelease/Git-2.56.1.2-64-bit.exe',
)
GIT_ARGS = ('/CURRENTUSER', '/VERYSILENT', '/NORESTART', '/NOCANCEL', '/SP-')
PUBLISHER = 'Johannes Schindelin'
PENDING = '安装程序仍在运行。请在任务栏查看系统提示，等安装完成再点“重试”。'
SIGNATURE = '无法核实 Git 安装文件或厂商签名，已停止安装。请检查网络和系统时间后重试。'
HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
PACKAGES = Path(__file__).resolve().parents[1] / 'source-python-files.json'
MIRRORS = ('https://pypi.tuna.tsinghua.edu.cn/packages/',
           'https://mirrors.aliyun.com/pypi/packages/',
           'https://repo.huaweicloud.com/repository/pypi/packages/')


def _large_wheels():
    # Only cache inert bytes. The signed checkout may be newer than the
    # entry and always selects and verifies its own locked dependencies.
    try:
        if PACKAGES.is_symlink() or PACKAGES.stat().st_size > 256 * 1024:
            return []
        records = json.loads(PACKAGES.read_bytes())
        files = []
        for group in ('windows-x64', 'ocr'):
            group_files = []
            for pin, (name, size, digest) in records[group].items():
                if pin.startswith(('ddddocr==', 'jieba==')) or size < 2 * 1024**2:
                    continue  # keep the range-based download for compact models
                if (type(size) is not int or size > 48 * 1024**2
                        or not re.fullmatch(r'[a-f0-9]{64}', digest)
                        or not re.fullmatch(r'[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{60}/[a-zA-Z0-9_.+-]+\.whl', name)):
                    return []
                group_files.append((name, size, digest))
            # Start with the workspace. OCR can also be prepared after launch.
            files.extend(sorted(group_files, key=lambda item: -item[1]))
        if len(files) > 20 or sum(entry[1] for entry in files) > 180 * 1024**2:
            return []
        return files
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return []


@contextmanager
def _warm_cache():
    """Use Git setup and checkout time. Always release files before pip or launch."""
    batch = source_download.MirrorBatch()
    deadline = time.monotonic() + 50

    def fetch(entry):
        name, size, digest = entry
        try:
            source_download.download([base + name for base in MIRRORS], size, digest,
                                     deadline=deadline, batch=batch)
        except source_download.NETWORK:
            pass  # the regular verified transfer resumes any partial file

    pool = ThreadPoolExecutor(max_workers=4)
    try:
        for entry in _large_wheels():
            try:
                pool.submit(fetch, entry)
            except RuntimeError:
                break  # thread resources are optional here
        yield
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def _registered():
    import winreg
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r'SOFTWARE\GitForWindows') as key:
                path, kind = winreg.QueryValueEx(key, 'InstallPath')
                if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and path:
                    yield Path(os.path.expandvars(path))
        except OSError:
            continue


def _local(path):
    return (path.is_absolute() and not str(path).startswith(('\\\\', '//'))
            and '..' not in path.parts and ';' not in str(path))


def _redirected(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _installed(local):
    # Never execute a git.exe obtained from the working directory or a PATH
    # search. A registered custom installation must have Git's OpenSSL too.
    roots = [Path(os.environ[k]) / 'Git' for k in ('ProgramW6432', 'ProgramFiles') if os.environ.get(k)]
    roots.extend((local / 'Programs/Git', *_registered()))
    blocked = [Path(os.environ[k]) for k in ('TEMP', 'TMP') if os.environ.get(k)]
    blocked.extend((Path(__file__).resolve().parents[2], local / 'StellaSourceDownloads'))
    for root in dict.fromkeys(roots):
        if (not _local(root) or any(part.casefold() == 'downloads' for part in root.parts)
                or any(folder.parent != folder and root.is_relative_to(folder) for folder in blocked)):
            continue
        git = root / 'cmd/git.exe'
        try:
            if (not git.is_file() or git.resolve(strict=True) != git or
                    not any(p.is_file() and p.resolve(strict=True) == p for p in
                            (root / 'mingw64/bin/openssl.exe', root / 'usr/bin/openssl.exe', root / 'bin/openssl.exe'))):
                continue
            output = subprocess.check_output([str(git), '--version'], cwd=root, stdin=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, timeout=8, creationflags=HIDDEN)
            if re.fullmatch(rb'git version [0-9.]+\.windows\.[0-9]+', output.strip()):
                return git
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def _trusted_publisher(path, publisher=PUBLISHER):
    """Verify the Authenticode policy, then inspect the verified signer's leaf."""
    ptr, dword = c.c_void_p, c.c_uint32

    class File(c.Structure):
        _fields_ = [('size', dword), ('path', c.c_wchar_p), ('handle', ptr), ('subject', ptr)]

    class Trust(c.Structure):
        _fields_ = [('size', dword), ('policy', ptr), ('sip', ptr), ('ui', dword), ('revocation', dword),
                    ('choice', dword), ('file', c.POINTER(File)), ('action', dword), ('state', ptr),
                    ('url', ptr), ('flags', dword), ('context', dword), ('signature', ptr)]

    class Certificate(c.Structure):
        _fields_ = [('size', dword), ('cert', ptr)]

    dll = c.WinDLL('wintrust.dll', winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    verify = dll.WinVerifyTrust
    verify.argtypes, verify.restype = [ptr, ptr, c.POINTER(Trust)], c.c_int32
    policy = c.create_string_buffer(uuid.UUID('00aac56b-cd44-11d0-8cc2-00c04fc295ee').bytes_le)
    file = File(c.sizeof(File), str(path))
    # GENERIC_VERIFY_V2 with no UI and chain revocation checking excluding the root.
    data = Trust(size=c.sizeof(Trust), ui=2, choice=1, file=c.pointer(file), action=1, flags=0x80)
    try:
        if verify(-1, policy, c.byref(data)) != 0 or not data.state:
            return False
        provider = dll.WTHelperProvDataFromStateData
        provider.argtypes, provider.restype = [ptr], ptr
        signer = dll.WTHelperGetProvSignerFromChain
        signer.argtypes, signer.restype = [ptr, dword, c.c_int, dword], ptr
        leaf = dll.WTHelperGetProvCertFromChain
        leaf.argtypes, leaf.restype = [ptr, dword], c.POINTER(Certificate)
        state = provider(data.state)
        primary = state and signer(state, 0, 0, 0)
        certificate = primary and leaf(primary, 0)
        if not certificate or not certificate.contents.cert:
            return False
        get_name = c.WinDLL('crypt32.dll', winmode=0x800).CertGetNameStringW
        get_name.argtypes, get_name.restype = [ptr, dword, dword, c.c_char_p, c.c_wchar_p, dword], dword
        name = c.create_unicode_buffer(256)
        count = get_name(certificate.contents.cert, 3, 0, b'2.5.4.3', name, len(name))
        return count == len(name.value) + 1 and name.value == publisher
    finally:
        data.action = 2  # WTD_STATEACTION_CLOSE
        verify(-1, policy, c.byref(data))


def _check_signature(package):
    # A stalled certificate service must not hang the UI. Only this private
    # verifier subprocess may be stopped on timeout, never the system setup.
    try:
        subprocess.run([sys.executable, '-I', '-B', '-S', str(Path(__file__).resolve()),
                        '--verify', str(package)], check=True, timeout=60, creationflags=HIDDEN,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(SIGNATURE) from exc


@contextmanager
def _hold_package(package):
    # Deny writes and replacement between the digest, WinVerifyTrust and setup.
    # Keep read sharing so the verifier and installer can open the same file.
    kernel = c.WinDLL('kernel32.dll', winmode=0x800, use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [c.c_wchar_p, c.c_uint32, c.c_uint32, c.c_void_p, c.c_uint32, c.c_uint32, c.c_void_p]
    create.restype = c.c_void_p
    close = kernel.CloseHandle
    close.argtypes, close.restype = [c.c_void_p], c.c_int
    handle = create(str(package), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        if _redirected(package):
            raise RuntimeError(SIGNATURE)
        yield
    finally:
        close(handle)


def _run_setup(package, destination):
    # An earlier setup may outlive the window that started it.
    system = Path(os.environ['SystemRoot']) / 'System32'
    result = subprocess.check_output([str(system / 'tasklist.exe'), '/FI', 'IMAGENAME eq ' + package.name,
                                      '/NH', '/FO', 'CSV'], cwd=system, stdin=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, creationflags=HIDDEN, timeout=10)
    if package.name.encode('ascii') in result.lower():
        raise RuntimeError(PENDING)
    child = subprocess.Popen([str(package), *GIT_ARGS, '/NOCLOSEAPPLICATIONS', '/DIR=' + str(destination)],
                            cwd=system, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        status = child.wait(timeout=600)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(PENDING) from exc
    if status:
        raise RuntimeError('Git 未能安装。请查看系统提示，确认允许安装后重试。')


def _install(local, progress, preparation):
    folder = source_download.cache_dir()
    package = folder / (GIT_SHA256 + '.exe')
    destination = local / 'Programs/Git'
    with source_download.exclusive(folder / (GIT_SHA256 + '.setup.lock')):
        if (_redirected(folder) or _redirected(package) or _redirected(destination.parent)
                or _redirected(destination)):
            raise RuntimeError('安装目录异常，已停止。请联系管理员检查安装位置。')
        if not source_download.verified(package, GIT_SIZE, GIT_SHA256):
            progress('正在选择国内下载线路并下载 Git，约 75 MB。中断后可以继续。')
            source = source_download.download(GIT_URLS, GIT_SIZE, GIT_SHA256, folder,
                                              deadline=time.monotonic() + 900)
            source.replace(package)
        progress('正在核对 Git 安装文件和厂商签名。')
        with _hold_package(package):
            if not source_download.verified(package, GIT_SIZE, GIT_SHA256):
                raise RuntimeError(SIGNATURE)
            _check_signature(package)
            progress('正在为当前用户安装 Git。若系统弹出确认窗口，请查看提示。')
            preparation.enter_context(_warm_cache())
            _run_setup(package, destination)


def ensure_git(progress, *, preparation=None):
    """Return an absolute git.exe and let child processes use the same installation."""
    local = Path(os.environ.get('LOCALAPPDATA', ''))
    if not _local(local) or not _local(Path(os.environ.get('SystemRoot', ''))):
        raise RuntimeError('没有找到 Windows 安装位置。请使用本机普通账户重试。')
    progress('正在检查电脑是否已有 Git。')
    try:
        git = _installed(local)
        if git is None:
            with ExitStack() as local_scope:
                _install(local, progress, preparation if preparation is not None else local_scope)
            git = _installed(local)
    except (TimeoutError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError('准备 Git 超时。请检查网络和任务栏里的安装窗口后重试。') from exc
    except ValueError as exc:
        raise RuntimeError('Git 下载或校验未完成。请检查网络后重试，已保存的进度可以继续使用。') from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError('无法准备 Git。请检查磁盘空间和安装权限，或联系管理员。') from exc
    if git is None:
        raise RuntimeError('Git 尚未准备好。请检查系统提示，安装完成后点“重试”。')
    parts = [p for p in os.environ.get('PATH', '').split(os.pathsep) if p and Path(p).is_absolute()]
    os.environ['PATH'] = os.pathsep.join(dict.fromkeys([str(git.parent), *parts]))
    os.environ['NoDefaultCurrentDirectoryInExePath'] = '1'
    return str(git)


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--verify-msvc':
        sys.exit(0 if all(_trusted_publisher(path, 'Microsoft Windows Software Compatibility Publisher')
                          for path in sys.argv[2:]) else 1)
    sys.exit(0 if len(sys.argv) == 3 and sys.argv[1] == '--verify' and _trusted_publisher(sys.argv[2]) else 1)

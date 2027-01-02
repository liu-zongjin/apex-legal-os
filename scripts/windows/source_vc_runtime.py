"""App-local dependencies for the pinned Windows x64 ONNX extension."""
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import zipfile

from scripts import source_download, source_wheels
from scripts.windows import source_first_tools
from scripts.windows.source_storage import ordinary

WHEEL = ('98/33/be9ef68901200813fc174a06758b4ae48ca4eb58fa783280dd879d5fd048/'
         'msvc_runtime-14.51.36231-cp312-cp312-win_amd64.whl')
SIZE = 2052033
DIGEST = '89f70d1a37bb64164cdb09d02dd82d6b1400e1310be2995b4ed5a9f23efe2222'
MEMBERS = {
    'msvcp140.dll': (643512, '7c26614e1d733892c2deac7e245ce115504b1d80592dd0a01b08e3e5a55f89ca'),
    'msvcp140_1.dll': (35768, '206c931bf90fdad8816de3b5e2ef80b2bcaa9406c89ecc05fe6fddffe251e982'),
}
HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


class RepairError(RuntimeError):
    """Only fixed, user-facing messages may be surfaced by the component report."""


def _directory():
    path = Path(sys.prefix)
    for part in ('.', 'Lib', 'site-packages', 'onnxruntime', 'capi'):
        path /= part
        if not ordinary(path) or not path.is_dir():
            raise ValueError('unexpected runtime directory')
    return path


def _missing(folder):
    missing = []
    for name, (size, digest) in MEMBERS.items():
        file = folder / name
        if os.path.lexists(file) and (not ordinary(file) or not file.is_file()):
            raise ValueError('unexpected runtime file')
        if not source_download.verified(file, size, digest):
            missing.append(name)
    return missing


def _install(folder):
    # Treat the wheel purely as an archive. Never install its Python extension,
    # scripts, or alternate DLL copies, or modify the Windows search path.
    package = source_download.download([base + WHEEL for base in source_wheels.MIRRORS],
                                       SIZE, DIGEST, deadline=time.monotonic() + 120)
    with package.open('rb') as stream:
        raw = stream.read(SIZE + 1)
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError('runtime archive changed')
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        staged = Path(temp)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for name, (size, digest) in MEMBERS.items():
                info = archive.getinfo('msvc_runtime-14.51.36231.data/data/' + name)
                if info.file_size != size:
                    raise ValueError('unexpected runtime file size')
                data = archive.read(info)
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError('unexpected runtime file')
                (staged / name).write_bytes(data)
        subprocess.run([sys.executable, '-I', '-B', '-S', str(source_first_tools.__file__),
                        '--verify-msvc', *(str(staged / name) for name in MEMBERS)],
                       check=True, timeout=60, creationflags=HIDDEN, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if _missing(staged) or folder != _directory():
            raise ValueError('runtime staging changed')
        for name in _missing(folder):
            (staged / name).replace(folder / name)
    if _missing(folder):
        raise ValueError('incomplete runtime')


# Each attempt gets a fresh loader. A failed native import can leave Python
# modules and DLLs cached, and a native crash must not interrupt OCR checks.
PROBE = """
import ctypes
import sys
try:
    import onnxruntime
except ModuleNotFoundError:
    raise
except (ImportError, OSError):
    for name in sys.argv[1:]:
        try:
            ctypes.WinDLL(name, winmode=0x800)
        except OSError:
            sys.exit(42)
    raise
import ddddocr
ddddocr.DdddOcr(show_ad=False)
print(onnxruntime.__version__)
"""


def _probe():
    result = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', '-c', PROBE, *MEMBERS],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=60, creationflags=HIDDEN)
    if result.returncode == 42:
        return None
    if result.returncode or not result.stdout.strip():
        raise RuntimeError('local recognition failed')
    return result.stdout.decode('utf-8').strip().splitlines()[-1]


def ensure(repair, progress):
    folder = _directory()
    missing = _missing(folder)
    # Never load an unverified app-local library, including a partial repair.
    clean = not any((folder / name).exists() for name in MEMBERS)
    version = _probe() if clean or not missing else None
    if version:
        return '本地运行库 ' + version
    if not repair:
        raise RepairError('一张网还不能自动识别。请点「检查并修复」。')
    if not missing:
        raise RepairError('一张网识别文件已补齐，仍无法使用。请联系支持人员。')
    progress('正在为一张网补齐识别文件，约 2 MB。工作台可以继续使用。')
    try:
        _install(folder)
    except PermissionError as exc:
        raise RepairError('识别文件暂时无法替换。请退出 Stella，重新打开后点「检查并修复」。') from exc
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        raise RepairError('一张网识别文件未能下载或验证。请确认网络和电脑时间，再点「检查并修复」。') from exc
    version = _probe()
    if not version:
        raise RepairError('一张网识别文件已补齐，仍无法使用。请联系支持人员。')
    return '本地运行库 ' + version

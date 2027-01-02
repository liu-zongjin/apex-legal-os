"""Fixed private Android test build. No app configuration or grants in this file."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import zipfile

from starlette.responses import Response

PREFIX = '/phone-sms/android/'
ROOT = Path(__file__).resolve().parents[1]
NAME = 'Stella-0.4-internal.apk'
RELATIVE = Path('artifacts') / 'android' / NAME
LENGTH = 311789
SHA256 = '51a5ef27bc9d3de2ce274cc63a916176ce2ae65c0f92e78f4301108e05c3f7eb'
MIME = 'application/vnd.android.package-archive'


def inspect_package(root: Path) -> os.stat_result:
    """Check the fixed path without following linked directories or opening the file."""
    path = root / RELATIVE
    try:
        for part in (path.parent.parent, path.parent, path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise RuntimeError('安装包位置异常，已停止下载。')
        if not stat.S_ISREG(info.st_mode) or info.st_size != LENGTH:
            raise RuntimeError('安装包不完整，已停止下载。')
        return info
    except OSError as exc:
        raise RuntimeError('这台电脑缺少短信助手安装包。已安装的手机可以直接连接。') from exc


def package(root: Path) -> bytes:
    """Pin all bytes, including the APK signature. Recheck on every download."""
    path = root / RELATIVE
    inspect_package(root)
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)), 'rb') as stream:
            data = stream.read(LENGTH + 1)
    except OSError as exc:
        raise RuntimeError('这台电脑缺少短信助手安装包。已安装的手机可以直接连接。') from exc
    if len(data) != LENGTH or hashlib.sha256(data).hexdigest() != SHA256:
        raise RuntimeError('安装包校验失败，已停止下载。')
    return data


def attachment(head=False):
    data = package(ROOT)
    return Response(b'' if head else data, media_type=MIME, headers={
        'Content-Disposition': f'attachment; filename="{NAME}"',
        'Content-Length': str(len(data)),
        'Cache-Control': 'private, no-store, no-transform',
        'X-Content-Type-Options': 'nosniff',
        'Referrer-Policy': 'no-referrer',
        'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'",
    })


ARCHIVE = 'Stella-Android.zip'
MAC_EXCHANGE = '/System/Applications/Utilities/Bluetooth File Exchange.app'


def _picker(path: Path):
    """Only the operating system may display, choose and contact a recipient."""
    if sys.platform == 'darwin':
        subprocess.run(['/usr/bin/open', '-a', MAC_EXCHANGE, str(path)], check=True,
                       capture_output=True, timeout=5)
        return None
    if sys.platform == 'win32':
        import ctypes
        folder = ctypes.create_unicode_buffer(32768)
        count = ctypes.windll.kernel32.GetSystemDirectoryW(folder, len(folder))
        if not 0 < count < len(folder):
            raise OSError('System directory unavailable')
        return subprocess.Popen([str(Path(folder.value) / 'fsquirt.exe'), str(path)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    raise OSError('No Bluetooth file chooser')


class BluetoothInstaller:
    """One local, temporary archive containing only the approved Android package."""
    def __init__(self):
        self.folder = None
        self.picker = None

    def offer(self):
        if self.picker is not None and self.picker.poll() is None:
            raise RuntimeError('请先在任务栏打开蓝牙传送窗口，选择自己的手机。')
        data = package(ROOT)
        try:
            if self.folder is None:
                self.folder = tempfile.TemporaryDirectory(prefix='Stella-Android-')
            folder = Path(self.folder.name)
            # Android file managers can open a standard ZIP. Keep the actual APK name
            # visible and leave extraction, installation and all approvals to the user.
            path = folder / ARCHIVE
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as output:
                with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED) as archive:
                    archive.writestr(NAME, data)
            os.replace(output.name, path)
            self.picker = _picker(path)
        except (OSError, subprocess.SubprocessError) as exc:
            self.close()
            raise RuntimeError('打不开蓝牙传送窗口。请点「保存到电脑」，用数据线传给手机。') from exc

    def close(self):
        if self.folder is not None:
            try:
                self.folder.cleanup()
            except OSError:
                return  # The system chooser may still have the archive open.
            self.folder = None

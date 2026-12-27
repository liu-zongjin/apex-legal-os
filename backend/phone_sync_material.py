"""Local-only TLS identity and pairing QR for the phone listener."""

import base64
from collections.abc import Iterable
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock

_TLS_LOCK = Lock()
_RENEW_BEFORE = 24 * 3600
_CERT = 'phone-cert.pem'
_KEY = 'phone-key.pem'


def _openssl() -> Path:
    if os.name != 'nt':
        return Path('/usr/bin/openssl')
    # Git for Windows is a source installation prerequisite. Its cmd directory
    # is normally on PATH, while its private OpenSSL tools are not.
    git = shutil.which('git.exe')
    if git:
        root = Path(git).resolve().parent.parent
        for folder in ('mingw64/bin', 'usr/bin', 'bin'):
            executable = root / folder / 'openssl.exe'
            if executable.is_file():
                return executable
    raise RuntimeError('没有找到 Git for Windows 随附的 HTTPS 工具。请检查 Stella 源码版安装环境。')


def _run(*command: str | Path, cwd: Path) -> bytes:
    return subprocess.run(command, cwd=cwd, capture_output=True, check=True,
                          stdin=subprocess.DEVNULL, timeout=20,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout


def _private_directory(directory: Path) -> None:
    if directory.is_symlink() or directory.is_junction():
        raise RuntimeError('手机连接凭据需要保存在本机独立目录中。')
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != 'nt':
        directory.chmod(0o700)
        return
    # chmod on Windows only toggles the read-only bit. Use an inheritable
    # grant for the current account by SID, independent of OS language.
    system = Path(os.environ['SystemRoot']) / 'System32'
    identity = _run(system / 'whoami.exe', '/user', '/fo', 'csv', '/nh', cwd=directory)
    sid = re.search(rb'"(S-1-[\d-]+)"', identity)
    if not sid:
        raise RuntimeError('无法确认当前 Windows 账户，手机连接未开启。')
    _run(system / 'icacls.exe', str(directory.resolve()), '/inheritance:r',
         '/grant:r', '*' + sid[1].decode('ascii') + ':(OI)(CI)F', cwd=directory.parent)


def _valid(directory: Path, san: str, executable: Path) -> bool:
    cert, key = directory / _CERT, directory / _KEY
    if not all(p.is_file() and not p.is_symlink() for p in (cert, key)):
        return False
    if os.name != 'nt' and key.stat().st_mode & 0o077:
        return False
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password='')
        # -checkend works in both macOS LibreSSL and Git's OpenSSL. Compare
        # complete lines so e.g. an old .123 cannot be reused for .12.
        output = _run(executable, 'x509', '-in', _CERT, '-text', '-noout',
                      '-checkend', str(_RENEW_BEFORE), cwd=directory)
    except (ssl.SSLError, subprocess.CalledProcessError):
        return False
    lines = {line.strip() for line in output.splitlines()}
    expected = san.replace('IP:', 'IP Address:').encode()
    return {b'CA:FALSE', b'TLS Web Server Authentication', expected} <= lines


def _issue(directory: Path, san: str, executable: Path) -> None:
    # Relative file arguments work even if the Windows profile contains
    # characters outside the code page supported by the Git tools.
    with TemporaryDirectory(dir=directory) as work:
        stage = Path(work)
        (stage / 'request.cnf').write_text(f'''[req]
prompt=no
distinguished_name=dn
x509_extensions=leaf
[dn]
CN=Stella
[leaf]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName={san}
''', encoding='ascii')
        _run(executable, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256',
             '-days', '180', '-batch', '-config', 'request.cnf', '-out', _CERT,
             '-keyout', _KEY, cwd=stage)
        if os.name != 'nt':
            (stage / _KEY).chmod(0o600)
            (stage / _CERT).chmod(0o600)
        if not _valid(stage, san, executable):
            raise RuntimeError('本机 HTTPS 证书未通过校验，手机连接未开启。')
        for name in (_KEY, _CERT):
            (stage / name).replace(directory / name)


def ensure_tls(directory: Path, ip: str, extra_ips: Iterable[str] = ()) -> tuple[Path, Path, str]:
    """Reuse one leaf for exactly the listening IPv4 addresses, in any order."""
    addresses = sorted({ipaddress.IPv4Address(address) for address in (ip, *extra_ips)})
    return _ensure_tls(directory, ', '.join(f'IP:{address}' for address in addresses))


def is_local_hostname(hostname: str) -> bool:
    return bool(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.local', hostname, re.ASCII | re.I))


def ensure_named_tls(directory: Path, hostname: str) -> tuple[Path, Path, str]:
    """Keep the .local leaf and key independent of address changes."""
    if not is_local_hostname(hostname):
        raise ValueError('手机同步只支持本机的 .local 名称。')
    return _ensure_tls(directory, 'DNS:' + hostname.lower())


def _ensure_tls(directory: Path, san: str) -> tuple[Path, Path, str]:
    with _TLS_LOCK:
        try:
            _private_directory(directory)
            if san.startswith('DNS:'):
                directory = directory / 'local'
                _private_directory(directory)
            executable = _openssl()
            if not _valid(directory, san, executable):
                _issue(directory, san, executable)
            cert = directory / _CERT
            der = ssl.PEM_cert_to_DER_cert(cert.read_text(encoding='ascii'))
            return cert, directory / _KEY, hashlib.sha256(der).digest().hex(':').upper()
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise RuntimeError('无法准备本机 HTTPS 证书。请检查手机连接目录权限与源码版安装环境。') from exc


def qr_data_uri(value: str) -> str:
    """Encode the pairing URL on-device with the existing OCR dependency."""
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError('无法载入本机二维码组件，请检查 Stella 源码版安装环境。') from exc
    options = cv2.QRCodeEncoder_Params()
    options.correction_level = cv2.QRCodeEncoder_CORRECT_LEVEL_M
    try:
        code = cv2.QRCodeEncoder_create(options).encode(value)
        # OpenCV 4.x supplies two modules of white space. Add two more for
        # the four-module quiet zone and render at an integral scale.
        code = cv2.copyMakeBorder(code, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=255)
        code = cv2.resize(code, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
        ok, png = cv2.imencode('.png', code)
    except cv2.error as exc:
        raise RuntimeError('本机生成配对二维码失败。') from exc
    if not ok:
        raise RuntimeError('本机生成配对二维码失败。')
    return 'data:image/png;base64,' + base64.b64encode(png).decode('ascii')

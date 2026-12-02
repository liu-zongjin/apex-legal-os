"""Local, per-runtime proof shared by the native shell and backend."""

import hmac
import os
import secrets
import stat
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, Request


def _key_file() -> Path:
    runtime = Path(os.environ.get("LEGAL_KB_RUNTIME_DIR") or Path(__file__).resolve().parent.parent)
    return runtime.expanduser() / "data" / ".native-biometric-key"


def _read_key(path: Path) -> Optional[bytes]:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as key_file:
        metadata = os.fstat(key_file.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_size != 32):
            return None
        key = key_file.read(33)
        return key if len(key) == 32 else None


def _key(*, create: bool = False) -> Optional[bytes]:
    if os.name != "posix":
        return None
    path = _key_file()
    try:
        try:
            return _read_key(path)
        except FileNotFoundError:
            if not create:
                return None
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + "-") as pending_key:
            pending_key.write(secrets.token_bytes(32))
            pending_key.flush()
            # Publish complete content without replacing a key created by another process.
            try:
                os.link(pending_key.name, path, follow_symlinks=False)
            except FileExistsError:
                pass
        return _read_key(path)
    except OSError:
        return None


def is_available() -> bool:
    return _key(create=True) is not None


def accepts_proof(purpose: str, challenge: str, proof: str) -> bool:
    if (not challenge or len(challenge) > 128 or not challenge.isascii()
            or len(proof) != 64 or not proof.isascii()):
        return False
    key = _key()
    if key is None:
        return False
    expected = hmac.new(key, f"stella-biometric-v1:{purpose}:{challenge}".encode(), "sha256")
    return hmac.compare_digest(proof.encode(), expected.hexdigest().encode())


def is_direct_local_request(request: Request) -> bool:
    from .security import is_loopback_client

    peer = request.client.host if request.client else None
    if not is_loopback_client(peer) or request.url.scheme != "http":
        return False
    authority = request.headers.get("host")
    if not authority or "@" in authority:
        return False
    try:
        server = request.scope.get("server")
        if not (server and is_loopback_client(request.url.hostname)
                and (request.url.port or 80) == server[1]):
            return False
    except ValueError:
        return False
    if any(name in {"forwarded", "x-real-ip"} or name.startswith("x-forwarded-") for name in request.headers):
        return False
    origin = request.headers.get("origin")
    return ((origin is None or origin == f"http://{authority}")
            and request.headers.get("sec-fetch-site", "same-origin") in {"same-origin", "none"})


def require_direct_local_request(request: Request) -> None:
    if not is_direct_local_request(request):
        raise HTTPException(status_code=403, detail="请在本机 Stella 中使用 Touch ID")

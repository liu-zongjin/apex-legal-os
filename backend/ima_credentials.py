"""One per-installation ima choice. External credentials are only ever read."""
from __future__ import annotations

from contextlib import ExitStack
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from .runtime_paths import resolve_runtime_directories


def _mode_path() -> Path:
    return resolve_runtime_directories()[2] / "data" / "ima-openapi.json"


def _mode() -> str:
    try:
        value = json.loads(_mode_path().read_bytes())
    except FileNotFoundError:
        return "auto"
    except (ValueError, RecursionError):
        return "incomplete"
    if isinstance(value, dict) and value.get("mode") in ("auto", "stella", "disabled"):
        return value["mode"]
    return "incomplete"


def _mac_secret(service, account, action, value):
    """Use Security.framework directly. No secret in process arguments or files."""
    cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    sec = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
    ptr = ct.c_void_p
    cf.CFRelease.argtypes, cf.CFRelease.restype = [ptr], None
    cf.CFStringCreateWithCString.argtypes, cf.CFStringCreateWithCString.restype = [ptr, ct.c_char_p, ct.c_uint32], ptr
    cf.CFDictionaryCreateMutable.argtypes, cf.CFDictionaryCreateMutable.restype = [ptr, ct.c_long, ptr, ptr], ptr
    cf.CFDictionarySetValue.argtypes, cf.CFDictionarySetValue.restype = [ptr, ptr, ptr], None
    cf.CFDataCreate.argtypes, cf.CFDataCreate.restype = [ptr, ct.c_char_p, ct.c_long], ptr
    cf.CFDataGetLength.argtypes, cf.CFDataGetLength.restype = [ptr], ct.c_long
    cf.CFDataGetBytePtr.argtypes, cf.CFDataGetBytePtr.restype = [ptr], ptr
    sec.SecItemCopyMatching.argtypes = [ptr, ct.POINTER(ptr)]
    sec.SecItemUpdate.argtypes = [ptr, ptr]
    sec.SecItemAdd.argtypes = [ptr, ct.POINTER(ptr)]
    sec.SecItemDelete.argtypes = [ptr]
    not_found = -25300  # errSecItemNotFound

    with ExitStack() as pool:
        def own(obj):
            if not obj:
                raise OSError("Keychain")
            pool.callback(cf.CFRelease, obj)
            return obj

        def mapping():
            keys = ct.byref(ct.c_byte.in_dll(cf, "kCFTypeDictionaryKeyCallBacks"))
            values = ct.byref(ct.c_byte.in_dll(cf, "kCFTypeDictionaryValueCallBacks"))
            return own(cf.CFDictionaryCreateMutable(None, 0, keys, values))

        def put(target, field, obj):
            cf.CFDictionarySetValue(target, ptr.in_dll(sec, field), obj)

        query = mapping()
        put(query, "kSecClass", ptr.in_dll(sec, "kSecClassGenericPassword"))
        for field, text in (("kSecAttrService", service), ("kSecAttrAccount", account)):
            put(query, field, own(cf.CFStringCreateWithCString(None, text.encode(), 0x08000100)))
        if action == "read":
            put(query, "kSecReturnData", ptr.in_dll(cf, "kCFBooleanTrue"))
            # Passive connection checks must not present an authentication prompt.
            put(query, "kSecUseAuthenticationUI", ptr.in_dll(sec, "kSecUseAuthenticationUIFail"))
            result = ptr()
            status = sec.SecItemCopyMatching(query, ct.byref(result))
            if status == not_found:
                return {}
            if not status:
                data = own(result)
                return json.loads(ct.string_at(cf.CFDataGetBytePtr(data), cf.CFDataGetLength(data)))
        elif action == "write":
            raw = json.dumps(value).encode()
            data = own(cf.CFDataCreate(None, raw, len(raw)))
            update = mapping()
            put(update, "kSecValueData", data)
            status = sec.SecItemUpdate(query, update)
            if status == not_found:
                put(query, "kSecValueData", data)
                status = sec.SecItemAdd(query, None)
        else:
            status = sec.SecItemDelete(query)
            if status == not_found:
                return
        if status:
            raise OSError("Keychain")


def _secret(action, value=None):
    if action not in ("read", "write", "delete"):
        raise ValueError("无效的凭证操作")
    service = "com.stella.ima.openapi"
    account = hashlib.sha256(os.fsencode(_mode_path().resolve())).hexdigest()
    if sys.platform == "win32":
        from . import windows_secrets
        if action == "write":
            return windows_secrets.write(service, account, value)
        if action == "read":
            return windows_secrets.read(service, account)
        return windows_secrets.delete(service, account)
    if sys.platform == "darwin":
        return _mac_secret(service, account, action, value)
    raise OSError("当前系统不支持保存专用凭证")


def pair(client, key) -> tuple[str, str]:
    if isinstance(client, str) and isinstance(key, str):
        values = client.strip(), key.strip()
        if all(re.fullmatch(r"[!-~]{1,4096}", part) for part in values):
            return values
    return "", ""


def _automatic():
    for names in (("IMA_OPENAPI_CLIENTID", "IMA_OPENAPI_APIKEY"), ("IMA_CLIENT_ID", "IMA_API_KEY")):
        if any(name in os.environ for name in names):
            return "environment", pair(*(os.environ.get(name) for name in names))
    folder = Path.home() / ".config" / "ima"
    paths = folder / "client_id", folder / "api_key"
    if not any(path.exists() for path in paths):
        return "missing", ("", "")
    return "local", pair(*(path.read_text(encoding="utf-8-sig") for path in paths))


def resolve(*, automatic=False):
    """Never combine credential halves or fall through a broken override."""
    try:
        mode = "auto" if automatic else _mode()
        if mode in ("disabled", "incomplete"):
            return mode, ("", "")
        if mode == "stella":
            saved = _secret("read")
            source = mode
            values = pair(saved.get("client_id"), saved.get("api_key")) if isinstance(saved, dict) else ("", "")
        else:
            source, values = _automatic()
        if not values[0] and source != "missing":
            source = "incomplete"
        return source, values
    except (OSError, ValueError, RuntimeError, AttributeError):
        return "incomplete", ("", "")


def store(mode, values):
    from .workbuddy_connector import _atomic_write
    previous = _mode()
    if mode == previous and mode != "stella":
        return
    path = _mode_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    marker = json.dumps({"mode": mode}).encode()
    if mode == "stella":
        _secret("write", {"client_id": values[0], "api_key": values[1]})
        if previous != mode:
            try:
                _atomic_write(path, marker)
            except OSError:
                _secret("delete")
                raise
        return
    # A failed settings write must not erase the previous verified credential.
    _atomic_write(path, marker)
    if previous in ("stella", "incomplete"):
        try:
            _secret("delete")
        except (OSError, ValueError, RuntimeError, AttributeError):
            _atomic_write(path, json.dumps({"mode": previous}).encode())
            raise

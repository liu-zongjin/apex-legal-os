"""Locate a Windows desktop's native Codex component without running its GUI or installer."""
from __future__ import annotations

import ctypes as c
from functools import lru_cache
from itertools import chain
import os
from pathlib import Path
import re
from uuid import UUID


# A process name, protocol registration or shortcut can come from any local program.
# Validate the actual CLI with Windows Authenticode before using such a location.
_DWORD, _PTR = c.c_uint32, c.c_void_p


class _FileInfo(c.Structure):
    _fields_ = [("size", _DWORD), ("path", c.c_wchar_p), ("file", _PTR), ("subject", _PTR)]


class _TrustData(c.Structure):
    _fields_ = [("size", _DWORD), ("policy", _PTR), ("sip", _PTR), ("ui", _DWORD),
                ("revocation", _DWORD), ("choice", _DWORD), ("file", c.POINTER(_FileInfo)),
                ("action", _DWORD), ("state", _PTR), ("url", _PTR), ("flags", _DWORD),
                ("context", _DWORD), ("signature", _PTR)]


class _ProviderCert(c.Structure):
    # The first two fields of CRYPT_PROVIDER_CERT. Windows owns the structure.
    _fields_ = [("size", _DWORD), ("cert", _PTR)]


@lru_cache(maxsize=16)
def _signed_cli(path, identity):
    """Cache by file identity, not just filename. No prompts or certificate downloads."""
    # Never use a signed graphical launcher as an app-server.
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            return False
        stream.seek(60)
        stream.seek(int.from_bytes(stream.read(4), "little"))
        if stream.read(4) != b"PE\0\0":
            return False
        stream.seek(20 + 68, 1)  # COFF header, then OptionalHeader.Subsystem
        if stream.read(2) != b"\x03\x00":  # IMAGE_SUBSYSTEM_WINDOWS_CUI
            return False

    trust = c.WinDLL("wintrust")
    verify = trust.WinVerifyTrust
    verify.argtypes = [_PTR, _PTR, c.POINTER(_TrustData)]
    verify.restype = c.c_int32
    # WINTRUST_ACTION_GENERIC_VERIFY_V2, WTD_UI_NONE, WTD_CHOICE_FILE,
    # WTD_STATEACTION_VERIFY, WTD_CACHE_ONLY_URL_RETRIEVAL.
    policy = c.create_string_buffer(UUID("00aac56b-cd44-11d0-8cc2-00c04fc295ee").bytes_le)
    info = _FileInfo(c.sizeof(_FileInfo), str(path))
    data = _TrustData(size=c.sizeof(_TrustData), ui=2, choice=1, file=c.pointer(info), action=1, flags=0x1000)
    try:
        if verify(-1, policy, c.byref(data)) or not data.state:
            return False
        provider = trust.WTHelperProvDataFromStateData
        provider.argtypes, provider.restype = [_PTR], _PTR
        signer = trust.WTHelperGetProvSignerFromChain
        signer.argtypes, signer.restype = [_PTR, _DWORD, c.c_int, _DWORD], _PTR
        leaf = trust.WTHelperGetProvCertFromChain
        leaf.argtypes, leaf.restype = [_PTR, _DWORD], c.POINTER(_ProviderCert)
        state = provider(data.state)
        primary = state and signer(state, 0, 0, 0)
        cert = primary and leaf(primary, 0)
        if not cert or not cert.contents.cert:
            return False
        get_name = c.WinDLL("crypt32").CertGetNameStringW
        get_name.argtypes = [_PTR, _DWORD, _DWORD, c.c_char_p, c.c_wchar_p, _DWORD]
        get_name.restype = _DWORD
        name = c.create_unicode_buffer(256)
        # CERT_NAME_ATTR_TYPE, organization of the verified leaf, not the timestamp authority.
        n = get_name(cert.contents.cert, 3, 0, b"2.5.4.10", name, len(name))
        return n == len(name.value) + 1 and name.value.casefold() in {
            "openai opco, llc", "openai, l.l.c.", "openai, llc"}
    finally:
        data.action = 2  # WTD_STATEACTION_CLOSE also applies to failed verifications.
        verify(-1, policy, c.byref(data))


def verified(path):
    try:
        if not _local(path) or path.name.lower() != "codex.exe":
            return False
        stat = path.stat()
        return path.is_file() and _signed_cli(path, (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    except (OSError, AttributeError):
        return False  # A locked file or unavailable trust provider isn't a usable discovery result.


def bundled(folder):
    yield folder / "resources/codex.exe"
    yield folder / "resources/codex-cli/bin/codex.exe"


def running():
    """Inspect only matching binaries owned by the current user. Never read arguments or environment."""
    import psutil

    try:
        user = psutil.Process().username()
        for process in psutil.process_iter(["name"]):
            if (process.info["name"] or "").lower() not in ("codex.exe", "chatgpt.exe", "codex beta.exe", "chatgpt beta.exe"):
                continue
            try:
                if process.username() != user:
                    continue
                path = Path(process.exe())
            except (psutil.Error, OSError):
                continue
            yield from bundled(path.parent)
            if path.name.lower() == "codex.exe":
                yield path
    except (psutil.Error, OSError):
        return  # Packages and installation records still work without process access.


def _local(value):
    return bool(value and value.is_absolute() and not str(value).startswith("\\\\"))


def _executable_dir(value):
    # Use only the executable location. Never evaluate registry arguments or icon suffixes.
    match = re.match(r'^\s*"?([^"]+?\.exe)(?:"|,|\s|$)', os.path.expandvars(value), re.I)
    if match:
        path = Path(match[1])
        if _local(path) and path.name.lower() in ("codex.exe", "chatgpt.exe"):
            return path.parent


def registry_folders():
    import winreg

    def read(key, field=""):
        try:
            value, kind = winreg.QueryValueEx(key, field)
            return value if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else ""
        except OSError:
            return ""

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for sub in (r"Software\Classes\codex\shell\open\command",
                    r"Software\Microsoft\Windows\CurrentVersion\App Paths\Codex.exe",
                    r"Software\Microsoft\Windows\CurrentVersion\App Paths\ChatGPT.exe"):
            try:
                with winreg.OpenKey(hive, sub) as key:
                    folder = _executable_dir(read(key))
                    if folder:
                        yield folder
            except OSError:
                continue
        for branch in ("Software", r"Software\WOW6432Node"):
            try:
                with winreg.OpenKey(hive, branch + r"\Microsoft\Windows\CurrentVersion\Uninstall") as apps:
                    for i in range(winreg.QueryInfoKey(apps)[0]):
                        try:
                            with winreg.OpenKey(apps, winreg.EnumKey(apps, i)) as key:
                                if not re.fullmatch(r"(?:OpenAI )?(Codex|ChatGPT)(?: Beta)?(?: [\d.]+)?", read(key, "DisplayName"), re.I):
                                    continue
                                folder = Path(os.path.expandvars(read(key, "InstallLocation").strip('"')))
                                if _local(folder):
                                    yield folder
                                icon = _executable_dir(read(key, "DisplayIcon"))
                                if icon:
                                    yield icon
                        except OSError:
                            continue
            except OSError:
                continue


def shortcut_folders():
    """Read shell links in standard, possibly redirected user and shared folders without opening them."""
    try:
        import pythoncom
        import pywintypes
        from win32com.shell import shell, shellcon
    except ImportError:
        return  # A minimal Python installation may not include shell bindings.

    try:
        pythoncom.CoInitialize()
    except pythoncom.com_error:
        return
    try:
        for key in (shellcon.CSIDL_PROGRAMS, shellcon.CSIDL_COMMON_PROGRAMS,
                    shellcon.CSIDL_DESKTOPDIRECTORY, shellcon.CSIDL_COMMON_DESKTOPDIRECTORY):
            try:
                root = Path(shell.SHGetFolderPath(0, key, None, 0))
                if not _local(root):
                    continue
                for sub in ("", "OpenAI", "Codex", "ChatGPT"):
                    for name in ("Codex.lnk", "ChatGPT.lnk"):
                        path = root / sub / name
                        if not os.path.isfile(path):
                            continue
                        try:
                            link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                                              shell.IID_IShellLink)
                            link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
                            folder = _executable_dir(link.GetPath(4)[0])  # SLGP_RAWPATH, no Resolve
                            if folder:
                                yield folder
                        except (OSError, pythoncom.com_error, pywintypes.error):
                            continue
            except (OSError, pythoncom.com_error, pywintypes.error):
                continue
    finally:
        pythoncom.CoUninitialize()


def installed():
    seen = set()
    for folder in chain(registry_folders(), shortcut_folders()):
        if folder in seen:
            continue
        seen.add(folder)
        yield from bundled(folder)
        yield from bundled(folder / "app")
        yield folder / "bin/codex.exe"
        yield folder / "codex.exe"  # App Paths may point directly at the signed console component.

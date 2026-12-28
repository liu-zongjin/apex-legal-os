"""Explicit, cancellable installation of the signed-off DeepSeek Harness SDK runtime.

Use the published dsh binary's stdio protocol. There is no need for pip, a second
Python, npm or Office. Hashes and lengths are from the PyPI 0.3.0rc2 release.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from zipfile import ZipFile, BadZipFile

import httpx
from fastapi import HTTPException

VERSION = "0.3.0rc2"
CLI_VERSION = "0.3.0-rc.2"
_FILES = {
    ("darwin", "arm64"): (
        "macos-arm64", "macosx_14_0_arm64", 95847530,
        "1d/6e/e0d1f82df04b39c37602639ce1bac535ac50af85ad170ebc958a3a99aaeb",
        "cbfe724a8e6a7a1e8b414cd9e92581e6b0810669642677f08cfaf698b8708bbd"),
    ("darwin", "x86_64"): (
        "macos-x64", "macosx_14_0_x86_64", 99242924,
        "9d/cb/d216240164ebf6cdfd89f8439c10f8e2520eadd86f947e30baaba08cc347",
        "2f37eb8bbefbf6a79a3ddbe40eb0304b800b4490125d149f96c8952a8d50bd78"),
    ("win32", "amd64"): (
        "win-x64", "win_amd64", 91234085,
        "08/8b/14c50463b89eb3da57555e471ed0a1051a85d4bb48da967fe6538f5c1082",
        "869fa6783aaf9034771276c6550729380be4cb2414c80a53f5443f076ee1884c"),
}
_LOCK = threading.Lock()
_CANCEL = threading.Event()
_STATE = dict(installing=False, progress=0, stage="")
_MARKER = ".stella-runtime"
_OWNER = "stella-deepseek-harness"
_STAGING = ".install-"


def local_dir():
    return Path.home() / ".local/share/stella/deepseek-harness"


def _artifact():
    machine = platform.machine().lower()
    if sys.platform == "darwin" and int(platform.mac_ver()[0].split(".")[0] or 0) < 14:
        return None
    return _FILES.get((sys.platform, machine))


def _members(tag):
    exe = ".exe" if tag.startswith("win") else ""
    name = "deepseek-harness-sdk-runtime-" + tag
    yield name + exe
    yield name + "-rg" + exe
    if not exe:
        yield name + "-spawn-helper"
    yield tag + "/downloads.json"


def _owned(root):
    try:
        marker = root / _MARKER
        if root.is_symlink() or marker.is_symlink() or marker.stat().st_size > 1024:
            return {}
        data = json.loads(marker.read_bytes())
        return data if isinstance(data, dict) and data.get("owner") == _OWNER else {}
    except (OSError, ValueError):
        return {}


def command():
    item = _artifact()
    local = local_dir()
    root = local / "runtime"
    if not item or local.is_symlink() or _owned(root).get("digest") != item[-1]:
        return []
    entries = [root / filename for filename in _members(item[0])]
    if any(path.is_symlink() or not path.is_file() for path in entries):
        return []
    return [str(entries[0])] if os.access(entries[0], os.X_OK) else []


def _prune(local):
    if not local.is_dir() or local.is_symlink():
        return
    for stage in local.glob(_STAGING + "*"):
        if not re.fullmatch(r"\.install-[\w-]{6,20}", stage.name):
            continue
        pid = _owned(stage).get("pid")
        if type(pid) is not int or pid <= 0:
            continue
        # Never call os.kill(pid, 0) on Windows: non-console signals terminate processes.
        if pid != os.getpid():
            if os.name == "nt":
                import ctypes
                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.restype = ctypes.c_void_p
                handle = kernel.OpenProcess(0x1000, False, pid)
                if handle:
                    kernel.CloseHandle(ctypes.c_void_p(handle))
                    continue
                if ctypes.get_last_error() != 87:
                    continue
            else:
                try:
                    os.kill(pid, 0)
                    continue
                except ProcessLookupError:
                    pass
                except OSError:
                    continue
        shutil.rmtree(stage)


def status():
    item = _artifact()
    root = local_dir() / "runtime"
    with _LOCK:
        if not _STATE["installing"]:
            try:
                _prune(local_dir())
            except OSError:
                _STATE.update(stage="临时安装目录仍在使用，稍后重试。")
        state = dict(_STATE)
        installed = bool(command())
        owned = {} if local_dir().is_symlink() else _owned(root)
        size = owned.get("size", 0)
        if owned and isinstance(size, int):
            try:
                size += (root / _MARKER).stat().st_size
            except OSError:
                pass
    return dict(installed=installed, managed=bool(owned), supported=bool(item), version=VERSION, size_bytes=size,
                download_bytes=item[2] if item else 0, **state)


def _progress(stage, percent):
    with _LOCK:
        if _CANCEL.is_set():
            raise HTTPException(409, "已取消安装 DeepSeek Harness。")
        _STATE.update(progress=percent, stage=stage)


def cancel():
    with _LOCK:
        if _STATE["installing"] and _STATE["progress"] < 100:
            _CANCEL.set()
    return status()


def _download(item, target):
    _, platform_tag, size, folder, digest = item
    url = (f"https://files.pythonhosted.org/packages/{folder}/"
           f"deepseek_harness_runtime_bin-{VERSION}-py3-none-{platform_tag}.whl")
    sha = hashlib.sha256()
    deadline = time.monotonic() + 600
    with httpx.stream("GET", url, follow_redirects=False, timeout=25) as response:
        response.raise_for_status()
        with target.open("xb") as stream:
            for chunk in response.iter_bytes(256 * 1024):
                if stream.tell() + len(chunk) > size or time.monotonic() > deadline:
                    raise HTTPException(503, "下载超时或文件过大，请重试。")
                stream.write(chunk)
                sha.update(chunk)
                _progress("正在下载官方运行组件", int(stream.tell() * 83 / size))
    _progress("正在校验官方安装包", 84)
    if target.stat().st_size != size or sha.hexdigest() != digest:
        raise HTTPException(503, "DeepSeek Harness 安装包完整性校验失败，已取消安装。")


def _prepare(item, stage):
    from .harness_runtime import environment
    package = stage / "runtime.whl"
    _download(item, package)
    root = stage / "runtime"
    root.mkdir(mode=0o700)
    tag = item[0]
    names = list(_members(tag))
    prefix = f"deepseek_harness_runtime_bin-{VERSION}.dist-info/licenses/"
    files = {name: "deepseek_harness_runtime/runtime/" + name for name in names}
    files.update({name: prefix + name for name in ("LICENSE", "THIRD_PARTY_NOTICES.md")})
    with ZipFile(package) as archive:
        size = sum(archive.getinfo(name).file_size for name in files.values())
        if shutil.disk_usage(stage).free < size + 16 * 1024**2:
            raise HTTPException(507, "磁盘空间不足，无法解压 DeepSeek Harness。")
        for filename, entry in files.items():
            path = root / filename
            path.parent.mkdir(mode=0o700, exist_ok=True)
            with archive.open(entry) as src, path.open("xb") as dest:
                while chunk := src.read(1024 * 1024):
                    _progress("正在解压运行组件", 88)
                    dest.write(chunk)
            if filename in names and not filename.endswith(".json"):
                path.chmod(0o700)
    package.unlink()
    _progress("正在检查本机兼容性", 96)
    probe = stage / "probe"
    probe.mkdir(mode=0o700)
    result = subprocess.run([str(root / names[0]), "--version"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=probe,
                            env=environment(probe), timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode or result.stdout.strip() != CLI_VERSION.encode():
        raise HTTPException(503, "官方组件无法在本机启动，请检查系统版本和运行权限。")
    (root / _MARKER).write_text(json.dumps(dict(owner=_OWNER, digest=item[-1], size=size)), encoding="utf8")
    return root


def install():
    item = _artifact()
    if not item:
        raise HTTPException(409, "官方组件支持 macOS 14 以上的 Apple 芯片和 Intel Mac，以及 Windows x64。")
    local = local_dir()
    with _LOCK:
        if _STATE["installing"]:
            raise HTTPException(409, "DeepSeek Harness 正在安装，请稍候。")
        if command():
            return dict(_STATE, installed=True)
        if local.is_symlink() or (local / "runtime").is_symlink() or (local / "runtime").exists():
            raise HTTPException(409, "组件目录已有文件，已保留。请先在设置中卸载原组件。")
        _STATE.update(installing=True, progress=0, stage="准备下载")
        _CANCEL.clear()
    try:
        local.mkdir(mode=0o700, parents=True, exist_ok=True)
        _prune(local)
        if shutil.disk_usage(local).free < item[2] + 200 * 1024**2:
            raise HTTPException(507, "请先为 DeepSeek Harness 安装留出至少 310 MB 空间。")
        with tempfile.TemporaryDirectory(dir=local, prefix=_STAGING) as folder:
            stage = Path(folder)
            (stage / _MARKER).write_text(json.dumps(dict(owner=_OWNER, pid=os.getpid())), encoding="utf8")
            root = _prepare(item, stage)
            _progress("正在完成安装", 99)
            with _LOCK:
                if _CANCEL.is_set():
                    raise HTTPException(409, "已取消安装 DeepSeek Harness。")
                root.rename(local / "runtime")
                _STATE.update(stage="已安装", progress=100)
    except HTTPException as exc:
        _STATE.update(stage=exc.detail, progress=0)
        raise
    except (OSError, httpx.HTTPError, BadZipFile, ValueError, KeyError, EOFError, subprocess.TimeoutExpired):
        _STATE.update(stage="安装未完成，请检查网络、磁盘空间和系统权限后重试。", progress=0)
        raise HTTPException(503, _STATE["stage"]) from None
    finally:
        with _LOCK:
            _STATE["installing"] = False
    return status()


def uninstall():
    with _LOCK:
        if _STATE["installing"]:
            raise HTTPException(409, "请先取消安装，待临时文件清理后重试。")
        local = local_dir()
        root = local / "runtime"
        if local.is_symlink() or root.is_symlink() or (root.exists() and not _owned(root)):
            raise HTTPException(409, "未能确认组件目录归属，已保留原文件。")
        try:
            _prune(local)
            if root.exists():
                shutil.rmtree(root)
        except OSError:
            raise HTTPException(409, "组件仍被占用，请在任务结束后重试。") from None
        _STATE.update(stage="", progress=0)
    return status()

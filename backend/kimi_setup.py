"""Opt-in local installation for the Kimi connector. Never invoked by discovery or login."""
from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath
import platform
import shutil
import sys
import tarfile
import tempfile
import threading
import time

import httpx
from fastapi import HTTPException

from . import kimi_runtime as runtime

_LOCK = threading.Lock()
_CLI_URL = "https://registry.npmjs.org/@moonshot-ai/kimi-code/-/kimi-code-2.11.0.tgz"
_CLI_SHA256 = "df597cbeddaea3a1b4ee370ddb2f5ac0b903d5ec419e93cc8259a7910a27437d"
# https://nodejs.org/dist/v24.24.0/SHASUMS256.txt
_NODE_FILES = {
    ("darwin", "arm64"): ("node-v24.24.0-darwin-arm64.tar.gz", "a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14"),
    ("darwin", "x86_64"): ("node-v24.24.0-darwin-x64.tar.gz", "584e8ea7a28ae61bd74d550c23883026b6febf7c0def35588a0ff62128875272"),
    ("win32", "amd64"): ("win-x64/node.exe", "48d1892809ac34d21aed7b21b3fbf6d6a4273b34a6637215e02f2d8fcefcb38e"),
    ("win32", "arm64"): ("win-arm64/node.exe", "d195496fd982b3eb399836039a4e94a110c887aa500d33ac3e4c0a4f347de096"),
}


def _download(url, digest, target, limit_mb):
    sha = hashlib.sha256()
    deadline = time.monotonic() + 90
    with httpx.stream("GET", url, follow_redirects=False, timeout=20) as response:
        response.raise_for_status()
        with target.open("xb") as output:
            for chunk in response.iter_bytes(128 * 1024):
                if output.tell() + len(chunk) > limit_mb * 1024 * 1024 or time.monotonic() > deadline:
                    raise HTTPException(503, "Kimi 组件下载超时或超出大小限制，请重试。")
                sha.update(chunk)
                output.write(chunk)
    if sha.hexdigest() != digest:
        raise HTTPException(503, "Kimi 组件校验失败，已取消安装。")


def _install_cli(stage):
    package = stage.parent / "kimi.tgz"
    _download(_CLI_URL, _CLI_SHA256, package, 32)
    root = (stage / runtime.ENTRY).parents[1]
    # The published bundle is self-contained. Do not run npm, postinstall scripts or optional packages.
    with tarfile.open(package, "r:gz") as archive:
        for member in archive:
            parts = PurePosixPath(member.name).parts
            if (not member.isfile() or len(parts) < 2 or parts[0] != "package"
                    or ".." in parts or "\\" in member.name or ":" in member.name):
                raise ValueError("invalid Kimi package")
            path = root.joinpath(*parts[1:])
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, path.open("xb") as output:
                shutil.copyfileobj(source, output)
    if not (stage / runtime.ENTRY).is_file() or runtime.entry_requirement(stage / runtime.ENTRY) != runtime.MIN_NODE:
        raise ValueError("unexpected Kimi CLI")


def _install_node(stage):
    artifact = _NODE_FILES.get((sys.platform, platform.machine().lower()))
    if not artifact:
        raise HTTPException(409, "请先在本机安装兼容的 Node.js，再授权连接 Kimi。")
    name, digest = artifact
    executable = stage / runtime.NODE
    target = executable if name.endswith(".exe") else stage.parent / "node.tgz"
    _download("https://nodejs.org/dist/v24.24.0/" + name, digest, target, 160)
    if target != executable:
        directory = name[:-len(".tar.gz")]
        with tarfile.open(target, "r:gz") as archive:
            for filename, destination in (("bin/node", executable), ("LICENSE", stage / "LICENSE")):
                with archive.extractfile(directory + "/" + filename) as source, destination.open("xb") as output:
                    shutil.copyfileobj(source, output)
    executable.chmod(0o700)


def install():
    with _LOCK:
        if runtime.command():
            return
        local = runtime.local_dir()
        minimum = next((required for _, required in runtime.candidates() if required), None)
        need_cli = minimum is None
        need_node = not runtime.compatible_node(minimum or runtime.MIN_NODE)
        if minimum and minimum > (24, 24, 0):
            raise HTTPException(409, "本机 Kimi 需要更新的 Node.js，请先按官方指南更新。")
        targets = (["node_modules"] if need_cli else []) + ([runtime.NODE] if need_node else [])
        if local.is_symlink() or any((local / name).exists() or (local / name).is_symlink() for name in targets):
            raise HTTPException(409, "已有 Kimi 组件无法使用，请按官方指南检查或更新。原文件已保留。")
        try:
            local.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.TemporaryDirectory(dir=local.parent, prefix=".kimi-") as folder:
                stage = Path(folder) / "runtime"
                stage.mkdir(mode=0o700)
                if need_cli:
                    _install_cli(stage)
                if need_node:
                    _install_node(stage)
                if not local.exists():
                    stage.rename(local)
                else:
                    for name in targets:
                        (stage / name).rename(local / name)
                    if (stage / "LICENSE").exists() and not (local / "LICENSE").exists():
                        (stage / "LICENSE").rename(local / "LICENSE")
        except (OSError, httpx.HTTPError, tarfile.TarError, ValueError, KeyError, EOFError):
            raise HTTPException(503, "Kimi 组件安装失败，请检查网络和磁盘空间，或按官方指南手动安装。") from None
        if not runtime.command():
            raise HTTPException(503, "Kimi 组件暂时无法运行，请检查本机 Node.js 版本。")

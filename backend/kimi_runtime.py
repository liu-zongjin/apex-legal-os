"""Local-only discovery. Installing Kimi is a separate, explicitly authorized operation."""
from __future__ import annotations

from functools import lru_cache
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

NODE = "node.exe" if os.name == "nt" else "node"
ENTRY = Path("node_modules/@moonshot-ai/kimi-code/dist/main.mjs")
MIN_NODE = (24, 15, 0)  # engines.node of @moonshot-ai/kimi-code 2.11.0


def local_dir():
    return Path.home() / ".local/share/stella/kimi-code"


def _roots():
    paths = [Path(p) for p in os.get_exec_path() if p and Path(p).is_absolute()]
    paths.append(Path.home() / ".local/bin")
    if os.name == "nt":
        for key, sub in (("APPDATA", "npm"), ("ProgramFiles", "nodejs"), ("LOCALAPPDATA", "Programs/nodejs")):
            if os.environ.get(key):
                paths.append(Path(os.environ[key]) / sub)
    else:
        paths.extend([Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
    return dict.fromkeys(paths)


def _nodes():
    # Prefer the normal system installation. A Finder launch often has a minimal PATH.
    for root in _roots():
        if not any(part.endswith(".app") for part in root.parts):
            yield root / NODE
    spec = importlib.util.find_spec("playwright")
    if spec and spec.origin:
        driver = Path(spec.origin).parent / "driver" / NODE
        if Path(sys.prefix).resolve() in driver.resolve().parents:
            yield driver
    yield local_dir() / NODE


@lru_cache(maxsize=24)
def _version(path, inode, modified_ns, size):
    # Invalidate after a local upgrade and never inherit NODE_OPTIONS or user preload scripts.
    env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR"}}
    result = subprocess.run([str(path), "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, env=env, cwd=path.parent, timeout=2,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    match = re.fullmatch(rb"v(\d{1,4})\.(\d{1,4})\.(\d{1,4})", result.stdout.strip())
    return tuple(map(int, match.groups())) if match and not result.returncode else ()


def compatible_node(minimum=MIN_NODE):
    for path in _nodes():
        if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
            continue
        try:
            stat = path.stat()
            if _version(path, stat.st_ino, stat.st_mtime_ns, stat.st_size) >= minimum:
                return path
        except (OSError, subprocess.TimeoutExpired):
            continue
    return None


def entry_requirement(entry):
    try:
        package = json.loads((entry.parent.parent / "package.json").read_bytes())
        if package["name"] != "@moonshot-ai/kimi-code":
            return None
        version = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", package["version"])
        minimum = re.fullmatch(r">=\s*(\d+)\.(\d+)\.(\d+)", package["engines"]["node"])
        if version and tuple(map(int, version.groups())) >= (2, 11, 0) and minimum:
            return tuple(map(int, minimum.groups()))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _launchers():
    yield local_dir() / ENTRY
    for root in _roots():
        path = root / ("kimi.exe" if os.name == "nt" else "kimi")
        if path.is_file() and os.access(path, os.X_OK):
            yield path.resolve()
        if os.name == "nt":
            yield root / ENTRY


def candidates():
    for entry in _launchers():
        if not entry.is_file():
            continue
        if entry.suffix != ".mjs":
            yield entry, None
            continue
        minimum = entry_requirement(entry)
        if minimum:
            yield entry, minimum


def command():
    """Neither status checks nor execution may invoke npm or install missing files."""
    for entry, minimum in candidates():
        if not minimum:
            return [str(entry)]
        node = compatible_node(minimum)
        if node:
            return [str(node), str(entry)]
    return []

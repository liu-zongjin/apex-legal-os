"""Inventory of user-selected local directories for one agent task."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import stat
import subprocess
import tempfile

from fastapi import HTTPException

from . import platform_files
from .case_folder_materials import SUPPORTED, _copy, _key, _manifest
from .case_visualization import _stat_version
from .task_case_scope import Scope
from .workbuddy_tasks import MAX_FILE_BYTES, MAX_FILES, MAX_UPLOAD, _check

LOCAL_SUPPORTED = SUPPORTED | {".md", ".eml", ".msg"}


def choose():
    try:
        result = platform_files.run(
            ["osascript", "-e", 'POSIX path of (choose folder with prompt "选择本次任务的材料文件夹")'],
            capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "选择超时，请重新选择文件夹。") from None
    except OSError:
        raise HTTPException(500, "无法打开本机文件夹选择器。") from None
    if result.returncode and "-128" in result.stderr:
        return None
    _check(not result.returncode, "无法选择本机文件夹，请重试。", 500)
    return scan(Path(result.stdout.rstrip("\r\n")))


def scan(root: Path):
    """Only a native picker result or a server-owned drop directory. No document reads."""
    try:
        info = root.lstat()
        _check(root.is_absolute() and root.name and stat.S_ISDIR(info.st_mode)
               and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
               "请选择普通文件夹，不支持链接或磁盘根目录。")
        root = root.resolve(strict=True)
        entries, unreadable, unsupported = _manifest(root, None, supported=LOCAL_SUPPORTED)
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(409, "文件夹不可用，请检查本机访问权限后重新选择。") from None
    _check(entries, f"文件夹内没有可用材料（{unsupported} 项格式不支持、{unreadable} 项无法访问）。")
    result = Scope(0, root, _stat_version(info)[:2], "", entries, unreadable, unsupported)
    result.verify(None)
    return result


def archive_uploads(files, folders):
    """Only an explicit archive selection can turn references into write candidates."""
    items = [(scope, item) for scope in folders for item in scope.entries.values()]
    _check(len(files) + len(items) <= MAX_FILES and
           sum(len(data) for _, data in files) + sum(item.version[3] for _, item in items) <= MAX_UPLOAD,
           "归档原件合计最多 1000 份、64 MiB，请分批归档。", 413)
    names = [_key(name) for name, _ in files] + [_key(item.name) for _, item in items]
    _check(len(names) == len(set(names)), "归档目录中有同名原件，请分次归档。")
    result = list(files)
    try:
        with tempfile.TemporaryDirectory(prefix="stella-archive-") as tmp:
            for index, (scope, item) in enumerate(items):
                _check(item.version[3] <= MAX_FILE_BYTES, "归档原件每份最多 4 MiB，请分开选择。", 413)
                scope.verify(None, item)
                dest = Path(tmp) / str(index)
                _copy(scope.root, item, dest)
                result.append((item.name, dest.read_bytes()))
    except (OSError, RuntimeError):
        raise HTTPException(409, "归档原件已变化或无法读取，请重新选择文件夹。") from None
    return result


def combine(case_scope, folders):
    """Append local entries without changing any case ID or exposing parent paths."""
    if not folders:
        return case_scope
    base = case_scope or folders[0]
    entries = dict(case_scope.entries) if case_scope else {}
    used = {_key(item.relative.partition("/")[0]) for item in entries.values()}
    roots = {}
    unreadable = case_scope.unreadable if case_scope else 0
    unsupported = case_scope.unsupported if case_scope else 0
    for folder in folders:
        folder.verify(None)
        prefix = folder.root.name
        n = 1
        while _key(prefix) in used:
            n += 1
            prefix = f"{folder.root.name} ({n})"
        used.add(_key(prefix))
        roots[prefix] = (folder.root, folder.identity, len(entries), len(folder.entries))
        for item in folder.entries.values():
            number = len(entries) + 1
            entries[number] = replace(item, number=number, relative=prefix + "/" + item.relative)
        unreadable += folder.unreadable
        unsupported += folder.unsupported
    return replace(base, entries=entries, unreadable=unreadable, unsupported=unsupported, folders=roots)

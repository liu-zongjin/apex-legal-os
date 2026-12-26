"""Temporary, task-owned trees for browser drops. The browser supplies no local root path."""
from contextlib import ExitStack
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat

from fastapi import HTTPException
from starlette.datastructures import UploadFile

from . import codex_modes
from .case_folder_materials import _key
from .task_local_folders import LOCAL_SUPPORTED
from .workbuddy_tasks import _check

_INVALID = "文件夹清单与材料不符，请重新拖入文件夹。"
_CONFLICT = "文件夹中有重名或路径冲突的材料，请核对后重新拖入。"


def _valid_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 255 and name == name.strip()
            and not name.startswith((".", "~$")) and not name.endswith(".")
            and not re.search(r'[/\\:*?"<>|\x00-\x1f\x7f-\x9f\ud800-\udfff]', name)
            and not PureWindowsPath(name).is_reserved())


def _directory(path, *, create=True):
    if create:
        path.mkdir()
    info = path.lstat()
    _check(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
           and path.resolve(strict=True) == path, "临时目录已改变，请重新拖入文件夹。", 409)
    return path


def _populate(root, paths, files):
    # Distinguish duplicate basenames in separate folders but reject ambiguous aliases
    # and collisions between a directory and a file on case-insensitive volumes.
    created = {}
    for relative in paths:
        upload = next(files)
        _check(isinstance(relative, str) and isinstance(upload, UploadFile), _INVALID)
        parts = relative.split("/")
        _check(len(parts) <= 256 and all(map(_valid_name, parts)), "文件夹内有无效路径或隐藏、临时文件。")
        _check(upload.filename == parts[-1], _INVALID)
        _check(Path(parts[-1]).suffix.lower() in LOCAL_SUPPORTED, "文件夹中含有不支持的材料格式。")
        parent = root
        for part in parts[:-1]:
            parent /= part
            key = _key(str(parent))
            _check(key not in created or created[key] == str(parent), _CONFLICT)
            _directory(parent, create=key not in created)
            created[key] = str(parent)
        target = parent / parts[-1]
        key = _key(str(target))
        _check(key not in created, _CONFLICT)
        created[key] = None
        with target.open("xb") as output:
            shutil.copyfileobj(upload.file, output)
            length = output.tell()
            _check(length and (upload.size is None or length == upload.size), "材料为空或内容不完整，请重新拖入。")


def stage(groups, uploads):
    """Consume form streams in manifest order. The caller owns cleanup after success."""
    _check(isinstance(groups, list) and groups and isinstance(uploads, list), _INVALID)
    for group in groups:
        _check(isinstance(group, dict) and set(group) == {"name", "paths"}
               and _valid_name(group["name"]) and isinstance(group["paths"], list), _INVALID)
        _check(group["paths"], "文件夹中没有可用材料，请重新选择。")
    _check(sum(len(g["paths"]) for g in groups) == len(uploads), _INVALID)
    files, roots = iter(uploads), []
    try:
        with ExitStack() as stack:
            work = codex_modes.workspace("stella-workbuddy-folders-")
            stack.callback(work.cleanup)
            codex_modes.verify_workspace(work)
            for number, group in enumerate(groups, 1):
                slot = _directory(Path(work.name) / str(number))
                root = _directory(slot / group["name"])
                _populate(root, group["paths"], files)
                roots.append(root)
            codex_modes.verify_workspace(work)
            stack.pop_all()
            return work, roots
    except FileExistsError:
        raise HTTPException(422, _CONFLICT) from None
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(409, "无法准备文件夹副本，请检查材料、路径长度和本机存储空间。") from None

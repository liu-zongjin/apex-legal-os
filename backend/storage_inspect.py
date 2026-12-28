"""Opaque, category-scoped references for existing storage detail lists."""
from __future__ import annotations

import hashlib
import os
import stat

from fastapi import HTTPException

from .backup_management import backup_revision


_CATEGORIES = {"uploads", "outputs", "runtime_logs", "history_backups", "review_artifacts", "temp_files"}


def _file_id(category, path):
    return hashlib.sha256(category.encode() + os.fsencode(path)).hexdigest()


def listed_fields(category, path, info, *, revision=None, allowed=True):
    """Keep existing cleanup revisions. Position-only log actions tolerate appends."""
    from .storage_manual import file_actions

    if revision is None:
        revision = (f"{info.st_dev}:{info.st_ino}" if category == "runtime_logs" else backup_revision(info))
    flags = {"previewable": False, "revealable": False}
    if allowed and ((stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
                    or (category == "temp_files" and stat.S_ISDIR(info.st_mode))):
        flags = file_actions(path, info)
        if category in {"runtime_logs", "history_backups"} or stat.S_ISDIR(info.st_mode):
            flags["previewable"] = False
    return {"id": _file_id(category, path), "revision": revision, **flags}


def _listed_candidates(source, category, file_id):
    from .storage_exports import export_path, file_revision
    from .storage_inventory import _storage_is_upload_file, _storage_runtime_log_candidates
    from .storage_temporary import inventory

    root = source.base_dir.resolve()
    current = ((path, size) for path, size, key in source.iter_classified_files() if key == category)
    if category == "temp_files":
        # Temporary rows represent one top-level artifact, sometimes an entire
        # directory. Never allow a client to address an unlisted child.
        counted = [{"name": p.relative_to(root).as_posix(), "size": size} for p, size in current]
        for row in inventory(root, counted):
            if row["id"] == file_id and row["cleanable"]:
                path = root / row["name"]
                yield row, path, path.lstat()
        return

    for path, _ in current:
        if _file_id(category, path) != file_id:
            continue
        info = path.lstat()
        if category == "uploads" and (not path.is_relative_to(source.upload_dir) or not _storage_is_upload_file(path)):
            continue
        if category == "history_backups" and path not in source.history_backup_candidates(root):
            continue
        if category == "runtime_logs" and (path not in _storage_runtime_log_candidates(root)
                                           or path.suffix == ".pid" or not info.st_size):
            continue
        revision = None
        if category == "outputs":
            folder = root / "outputs"
            if export_path(folder, path.relative_to(folder).as_posix()) != path:
                continue
            revision = file_revision(path)
        row = listed_fields(category, path, info, revision=revision)
        yield {"name": path.name, **row}, path, info


def resolve_listed_file(source, category, file_id, revision):
    """Re-run inventory and match the displayed version; never consume a user path."""
    if not isinstance(category, str) or category not in _CATEGORIES:
        raise HTTPException(400, "该分类不支持查看文件。")
    try:
        for row, path, info in _listed_candidates(source, category, file_id):
            if (row["revision"] == revision and (row["revealable"] or row["previewable"])
                    and path.resolve(strict=True) == path and path != source.db_path.resolve()
                    and path not in source._sidecars):
                return row, [(path, info)]
    except (OSError, RuntimeError, ValueError):
        pass
    raise HTTPException(409, "文件已变化或受保护，请刷新明细后重试。")

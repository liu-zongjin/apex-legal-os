"""Explicit selection of archived backups and business files, never cache cleanup."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
from io import BytesIO

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from .attachment_preview import MAX_PREVIEW_BYTES, preview_page, preview_response
from .backup_management import backup_revision, backup_timestamp
from .platform_files import run as run_desktop
from .storage_inventory import (
    MANUAL_CATEGORIES,
    _STORAGE_DATA_GROUPS,
    _storage_describe_history_backup,
    _storage_format_size,
    _storage_source_label,
)


_BACKUPS = {"private_backups", "maintenance_backups"}
_DOCUMENTS = {
    ".pdf", ".ofd", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".zip", ".7z", ".rar",
    ".txt", ".csv", ".html", ".md", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp",
}
_REVIEW = {
    "invoice_collections": ("发票归集压缩包", "请确认已保存所需发票原件。", {".zip"}),
    "download_records": ("下载中心文书", "删除本地文件后，下载记录仍会保留。", _DOCUMENTS),
    "judicial_downloads": ("司法短信下载文书", "请确认已另行保存或归档送达文书。", _DOCUMENTS),
    "contract_previews": ("委托合同预览", "未定稿的合同可能仍需此文件。", {".pdf", ".docx", ".html"}),
    "maintenance_records": ("维护与验收留档", "资料核对或功能验收时留存，可能包含业务材料。",
                            _DOCUMENTS | {".log", ".json", ".patch"}),
}
_DATABASES = {".db", ".db3", ".sqlite", ".sqlite3", ".bak"}
_SIDECARS = ("-wal", "-shm", "-journal")
_IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff"}
_TEXT = {".txt", ".csv", ".md"}


def file_actions(path, info):
    """Capabilities for an already authorized inventory entry."""
    regular = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    suffix = path.suffix.casefold()
    limit = MAX_PREVIEW_BYTES
    if suffix in {".xls", ".xlsx"}:
        from .article_spreadsheets import MAX_BYTES
        limit = MAX_BYTES
    supported = (suffix in _IMAGES or suffix in _TEXT or suffix in {".pdf", ".docx", ".xls", ".xlsx"}
                 or (suffix == ".doc" and sys.platform == "darwin"))
    local = not path.drive.startswith("\\\\")
    return {
        "previewable": local and regular and supported and 0 < info.st_size <= limit,
        "revealable": local and sys.platform in {"darwin", "win32"} and (regular or stat.S_ISDIR(info.st_mode)),
    }


def _reserved_roots(source, category):
    """A configured live directory may itself be nested in an archive."""
    yield source.backup_dir
    roots = (source.data_dir, source.config_dir, source.db_path.parent,
             source.upload_dir, source.article_image_dir, *source.court_roots,
             *source._model_folders.values())
    for folder in roots:
        folder = folder.resolve()
        if category == "private_backups" or _allowed_location(source, category, folder / "file"):
            yield folder


def _allowed_location(source, category, path):
    if category == "private_backups":
        # iter_classified_files only includes this sibling for the personal runtime.
        return (source.base_dir.parent / "private-backups") in path.parents
    if category == "maintenance_records":
        return (source.base_dir / "maintenance" in path.parents
                or path == source.data_dir / "court-dossier-live-test.json")
    for root in (source.data_dir, source.base_dir / "data", source.base_dir / "backend"):
        if path.is_relative_to(root):
            parts = path.relative_to(root).parts
            if len(parts) >= 2 and _STORAGE_DATA_GROUPS.get(parts[0]) == category:
                return category != "judicial_downloads" or len(parts) == 2
    return False


def _describe(category, path):
    if category == "maintenance_backups":
        return _storage_describe_history_backup(path)
    if category == "private_backups":
        label = _storage_source_label(path, category)
        if label == "工作区迁移":
            step = ("第一次尝试" if "first-attempt" in path.parts else
                    "第二次尝试" if "second-attempt" in path.parts else
                    "切换前快照" if "pre-cutover" in path.parts else "迁移留档")
            label += " · " + step
        return label, _storage_source_label(path, "")
    return _REVIEW[category][:2]


def _checked_stat(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.resolve(strict=True) != path:
        raise ValueError("文件路径已变化")
    return info


def _manual_entries(source, category):
    # The client only receives opaque IDs. Derive every path from the current
    # inventory, including on POST, so a prior preview cannot expand its scope.
    reserved = tuple(_reserved_roots(source, category))
    paths = {path for path, _, key in source.iter_classified_files() if key == category
             and _allowed_location(source, category, path)
             and not any(root in path.parents for root in reserved)}
    for path in paths:
        blocked = ""
        members = [path]
        suffix = path.suffix.casefold()
        if category in _BACKUPS:
            if path.name.endswith(_SIDECARS):
                main = path.with_name(path.name.rsplit("-", 1)[0])
                if main in paths and main.suffix.casefold() in _DATABASES:
                    continue
                blocked = "未找到对应的备份库，无法单独清理事务文件。"
            elif suffix in _DATABASES:
                # WAL may contain data missing from the snapshot. A selectable
                # database and its archived sidecars always form a single item.
                for ending in _SIDECARS:
                    sibling = path.with_name(path.name + ending)
                    if sibling in paths:
                        members.append(sibling)
                    elif os.path.lexists(sibling):
                        blocked = "备份附属文件无法核对，请刷新后重试。"
            elif any(os.path.lexists(str(path) + ending) for ending in _SIDECARS):
                blocked = "无法核实备份与事务文件的对应关系，已保留。"
            elif category == "maintenance_backups" and suffix not in {".zip", ".gz"}:
                blocked = "仅支持清理数据库快照和备份压缩包。"
        elif suffix not in _REVIEW[category][2] or path.name.startswith("."):
            blocked = "保留索引、配置及其他非文书文件。"

        try:
            entries = [(member, _checked_stat(member)) for member in members]
        except (OSError, RuntimeError, ValueError):
            continue
        if any(info.st_nlink != 1 for _, info in entries):
            blocked = "文件存在硬链接，已保留。"

        group, reason = _describe(category, path)
        if len(entries) > 1:
            reason += f"（含 {len(entries) - 1} 个配套事务文件）"
        name = (path.relative_to(source.base_dir.parent / "private-backups").as_posix()
                if category == "private_backups" else source.display_path(path))
        created = None
        if category in _BACKUPS:
            stamp_source = name.split("/", 1)[0] if category == "private_backups" else path.name
            created = backup_timestamp(stamp_source, entries[0][1])["created_at"]
        actions = file_actions(path, entries[0][1])
        if blocked:
            actions = {"previewable": False, "revealable": False}
        elif category in _BACKUPS and suffix in _TEXT:
            actions["previewable"] = False
        version = "|".join(f"{p.name}:{backup_revision(s)}:{s.st_ctime_ns}" for p, s in entries)
        yield {
            "id": hashlib.sha256(category.encode() + os.fsencode(path)).hexdigest(),
            "revision": hashlib.sha256(os.fsencode(version)).hexdigest(),
            "name": name, "group": group, "reason": reason, "mtime": entries[0][1].st_mtime,
            "backup_time": created,
            "size": sum(s.st_size for _, s in entries), "file_count": len(entries),
            "cleanable": not blocked, "blocked_reason": blocked,
            **actions,
        }, entries


def manual_preview(source, category):
    files = sorted((row for row, _ in _manual_entries(source, category)),
                   key=lambda row: (-row["size"], row["name"]))
    return {"files": files, "count": len(files), "size": sum(row["size"] for row in files)}


def _verify_entry(path, before):
    current = _checked_stat(path)
    if (current.st_nlink != 1 or current.st_ctime_ns != before.st_ctime_ns
            or backup_revision(current) != backup_revision(before)):
        raise ValueError("文件已变化")


def _verify_group(entries):
    main = entries[0][0]
    actual = [main.with_name(main.name + suffix) for suffix in _SIDECARS]
    if [path for path in actual if os.path.lexists(path)] != [path for path, _ in entries[1:]]:
        raise ValueError("备份附属文件已变化")
    for path, before in entries:
        _verify_entry(path, before)


def _resolve_item(source, category, file_id, revision):
    if category not in MANUAL_CATEGORIES:
        from .storage_inspect import resolve_listed_file
        return resolve_listed_file(source, category, file_id, revision)
    for row, entries in _manual_entries(source, category):
        if row["id"] == file_id and row["revision"] == revision and row["cleanable"]:
            return row, entries
    raise HTTPException(409, "文件已变化或不可操作，请刷新后重试")


def _inspect(source, category, file_id, revision, action):
    try:
        row, entries = _resolve_item(source, category, file_id, revision)
        path, info = entries[0]
        if action == "previewable" and info.st_size > MAX_PREVIEW_BYTES:
            raise HTTPException(413, "文件超过 50 MB，无法快速预览")
        if not row.get(action) or not file_actions(path, info)[action]:
            raise HTTPException(415, "不支持对该项目执行此操作")
        if stat.S_ISDIR(info.st_mode):
            current = path.lstat()
            if (not stat.S_ISDIR(current.st_mode) or path.resolve(strict=True) != path
                    or backup_revision(current) != backup_revision(info)):
                raise ValueError
        elif category in _BACKUPS:
            _verify_group(entries)
        else:
            _verify_entry(path, info)
        return path, info
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(409, "文件已变化，请刷新后重试") from exc


def _image_preview(data):
    """Strip embedded metadata and never return full-resolution source bytes."""
    from PIL import Image, ImageOps

    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG", "GIF", "TIFF", "WEBP"]) as image:
            if image.width * image.height > 40_000_000:
                raise HTTPException(413, "图片尺寸过大，无法快速预览")
            image.thumbnail((1800, 1800))
            image = ImageOps.exif_transpose(image).convert("RGBA")
            image.info.clear()
            output = BytesIO()
            image.save(output, "PNG")
            return output.getvalue()
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise HTTPException(422, "图片无法预览") from exc


def _read_preview(path, before):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as handle:
            current = os.fstat(handle.fileno())
            if (not stat.S_ISREG(current.st_mode) or current.st_nlink != 1
                    or backup_revision(current) != backup_revision(before)):
                raise ValueError
            data = handle.read(MAX_PREVIEW_BYTES + 1)
        _verify_entry(path, before)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(409, "文件已变化或无法读取，请刷新后重试") from exc
    if len(data) > MAX_PREVIEW_BYTES:
        raise HTTPException(413, "文件超过 50 MB，无法快速预览")
    return _image_preview(data) if path.suffix.casefold() in _IMAGES else data


async def preview_storage_file(source, category, file_id, revision, preview_id, page):
    path, info = await run_in_threadpool(_inspect, source, category, file_id, revision, "previewable")
    scope = ("storage", category, file_id, revision)
    if preview_id:
        return await preview_page(scope, preview_id, page)
    data = await run_in_threadpool(_read_preview, path, info)
    response = await preview_response(scope, path.name, data, page)
    if (response.media_type.startswith("image/") and "X-Preview-Pages" not in response.headers
            and path.suffix.casefold() not in _IMAGES):
        raise HTTPException(415, "文件内容与扩展名不符")
    return response


def reveal_storage_file(source, category, file_id, revision):
    path, _ = _inspect(source, category, file_id, revision, "revealable")
    try:
        completed = run_desktop(["open", "-R", str(path)], capture_output=True, timeout=15)
        # Explorer may return 1 after handing /select to an existing window.
        if not (sys.platform == "win32" and completed.returncode == 1):
            completed.check_returncode()
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(500, "无法在系统文件管理器中定位该项目") from exc
    return {"ok": True}


def delete_manual_files(source, body):
    category, files = body.get("category"), body.get("files")
    invalid = {"ok": False, "message": "请选择同一分类中的文件，不可重复选择或指定路径。"}
    if (set(body) != {"type", "category", "files"} or not isinstance(category, str)
            or category not in MANUAL_CATEGORIES or not isinstance(files, list) or not files):
        return invalid
    requested = {}
    for file in files:
        if (not isinstance(file, dict) or set(file) != {"id", "revision"}
                or not isinstance(file["id"], str) or not isinstance(file["revision"], str)
                or file["id"] in requested):
            return invalid
        requested[file["id"]] = file["revision"]

    selected = {row["id"]: entries for row, entries in _manual_entries(source, category)
                if row["cleanable"] and requested.get(row["id"]) == row["revision"]}
    try:
        if len(selected) != len(requested):
            raise ValueError("所选文件已变化")
        for entries in selected.values():
            _verify_group(entries)
    except (OSError, RuntimeError, ValueError):
        return {"ok": False, "message": "所选文件已变化或受保护，本次未删除任何文件，请刷新后重新选择。"}

    errors = []
    count = freed = 0
    for identity in requested:
        entries = selected[identity]
        try:
            _verify_group(entries)
            for path, before in entries:
                _verify_entry(path, before)
                path.unlink()
                count += 1
                freed += before.st_size
        except (OSError, RuntimeError, ValueError):
            errors.append(entries[0][0].name)
    message = f"已删除 {count} 个文件，约释放 {_storage_format_size(freed)}。"
    if errors:
        message += f"{len(errors)} 项未能完整清理，请刷新后核对。"
    return {"ok": not errors, "count": count, "bytes": freed, "message": message, "errors": errors}

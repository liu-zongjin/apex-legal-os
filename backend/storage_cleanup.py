"""Operations dispatched by the storage management endpoint."""

import asyncio
import os
import re
import shutil
import stat
import threading
from contextlib import AsyncExitStack, suppress
from pathlib import Path

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from .backup_management import backup_revision, backup_root
from .storage_bridge_logs import _bridge_log_category_meta, _iter_bridge_log_blocks
from .storage_inventory import (
    StorageInventory,
    _storage_browser_runtime_cache_root,
    _storage_format_size,
    _storage_is_review_artifact,
    _storage_is_upload_file,
    _storage_is_within,
    _storage_runtime_log_candidates,
    _storage_upload_associations,
)


_CACHE_TYPES = {"browser_runtime_cache", "safe_cache", "swift_cache"}
_CACHE_LOCK = threading.Lock()


async def execute_storage_cleanup(body, storage_inventory: StorageInventory, *, get_db, runtime_state):
    if not isinstance(body, dict):
        return {"ok": False, "message": "清理请求格式不正确"}
    cleanup_type = body.get("type")
    if not isinstance(cleanup_type, str):
        return {"ok": False, "message": "清理类型格式不正确"}
    if cleanup_type == "manual_files":
        from .storage_manual import delete_manual_files
        return await run_in_threadpool(delete_manual_files, storage_inventory, body)
    if cleanup_type == "rebuildable":
        from .storage_rebuild import clean_rebuildable
        return await run_in_threadpool(clean_rebuildable, storage_inventory, body)
    if cleanup_type == "cache_batch":
        selected = body.get("categories")
        if (set(body) != {"type", "categories"} or not isinstance(selected, list)
                or not 1 <= len(selected) <= len(_CACHE_TYPES)
                or any(not isinstance(key, str) or key not in _CACHE_TYPES for key in selected)
                or len(set(selected)) != len(selected)):
            return _cache_rejected("请选择可清理的缓存，不可重复选择或指定文件路径。")
        return await _clean_caches(storage_inventory, runtime_state, selected)
    file_paths = body.get("paths", [])
    categories = body.get("categories", [])
    if not isinstance(file_paths, list) or not isinstance(categories, list):
        return {"ok": False, "message": "清理请求中的文件或日志类别格式不正确"}
    kb_dir = storage_inventory.base_dir.resolve()

    if cleanup_type == "export_files":
        return _delete_selected_exports(storage_inventory, body)

    if cleanup_type == "review_artifact_files":
        return _delete_review_artifacts(kb_dir, file_paths)

    if cleanup_type == "dist":
        return _clean_dist(kb_dir)

    if cleanup_type in _CACHE_TYPES:
        batch = await _clean_caches(storage_inventory, runtime_state, [cleanup_type])
        return batch["results"][0] if batch["results"] else batch

    if cleanup_type == "temp_files":
        return _delete_selected_temporary_files(kb_dir, storage_inventory, body)

    if cleanup_type == "node_aux":
        return _clean_node_auxiliary_dirs(kb_dir)

    if cleanup_type == "legacy_databases":
        return {"ok": False, "message": "旧数据库可能包含历史资料，储存管理不提供批量删除。"}

    if cleanup_type == "project_archives":
        return _clean_project_archives(kb_dir)

    if cleanup_type == "pending_tasks.db":
        return {"ok": False, "message": "任务队列可能含有未处理记录，请在飞书集成中查看。"}

    if cleanup_type == "runtime_logs":
        return _truncate_runtime_logs(kb_dir)

    if cleanup_type == "log_files":
        return _truncate_selected_logs(kb_dir, file_paths)

    if cleanup_type in {"history_backup_files", "db_backup_files"}:
        return _delete_history_backups(kb_dir, storage_inventory, body, file_paths)

    if cleanup_type == "bridge_log_sections":
        return _delete_bridge_log_sections(kb_dir, body, categories)

    if cleanup_type in {"uploads", "files"}:
        return _delete_article_uploads(storage_inventory, get_db, body)

    raise HTTPException(status_code=400, detail="无效的清理类型")


def _delete_selected_exports(source, body):
    from backend.storage_exports import delete_exports
    try:
        freed, errors = delete_exports(source.base_dir / "outputs", body.get("files"), source=source)
    except (ValueError, OSError) as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": not errors, "bytes": freed, "bytes_fmt": _storage_format_size(freed),
            "message": f"已清理所选导出文件，释放 {_storage_format_size(freed)}" +
                       ("；部分文件未删除，请刷新后核对" if errors else "")}


def _delete_review_artifacts(kb_dir, file_paths):
    if not file_paths or len(file_paths) > 200 or any(not isinstance(value, str) for value in file_paths):
        return {"ok": False, "message": "请选择要清理的验收截图"}
    selected = []
    for value in set(file_paths):
        path = kb_dir / value
        if (not _storage_is_review_artifact(path, kb_dir) or not path.is_file()
                or path.resolve() != path.absolute()):
            return {"ok": False, "message": "包含不可清理的文件，请刷新明细后重试"}
        selected.append(path)
    freed = 0
    errors = []
    for path in selected:
        try:
            size = path.stat().st_size
            path.unlink()
            freed += size
        except OSError:
            errors.append(path.name)
    return {"ok": not errors, "bytes": freed, "bytes_fmt": _storage_format_size(freed),
            "message": f"已清理验收截图，释放 {_storage_format_size(freed)}" +
                       ("；部分文件失败，请刷新后重试" if errors else "")}


def _clean_dist(kb_dir):
    # 清理打包文件（dist 目录）
    dist_dir = kb_dir / 'dist'
    if dist_dir.exists():
        try:
            size = sum(f.stat().st_size for f in dist_dir.rglob("*") if f.is_file() and not f.is_symlink())
            shutil.rmtree(dist_dir)
            return {"ok": True, "message": f"打包文件已清理，释放 {_storage_format_size(size)}", "freed": "dist", "bytes": size, "bytes_fmt": _storage_format_size(size)}
        except Exception as exc:
            return {"ok": False, "message": f"打包文件清理失败：{exc}"}
    return {"ok": False, "message": "打包文件目录不存在"}


def _cache_rejected(message):
    return {"ok": False, "message": message, "count": 0, "bytes": 0,
            "bytes_fmt": _storage_format_size(0), "results": []}


def _cache_candidates(inventory, selected):
    """Take one server-owned snapshot before stopping the court browser."""
    backups = backup_root()
    files = {key: [] for key in selected}
    for path, _size, key in inventory.iter_classified_files():
        if key not in files or backups in path.parents:
            continue
        try:
            files[key].append((path, backup_revision(path.lstat())))
        except FileNotFoundError:
            continue
    return files


def _remove_cache_files(inventory, files, browser_error):
    root = inventory.base_dir.resolve()
    results = []
    empty_dirs = set()
    for key, candidates in files.items():
        count = freed = skipped = 0
        error = browser_error if key == "browser_runtime_cache" else ""
        if error:
            candidates = []
        for path, revision in candidates:
            try:
                info = path.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or backup_revision(info) != revision or path.resolve(strict=True) != path
                        or inventory.category_for_path(path, root) != key):
                    skipped += 1
                    continue
                path.unlink()
            except FileNotFoundError:
                continue
            except (OSError, RuntimeError):
                skipped += 1
                continue
            freed += info.st_size
            count += 1
            if key == "browser_runtime_cache":
                cache_root = _storage_browser_runtime_cache_root(path, root)
            elif key == "swift_cache":
                cache_root = root / ".swift-module-cache"
            else:
                continue
            if cache_root in path.parents:
                for parent in path.parents:
                    empty_dirs.add(parent)
                    if parent == cache_root:
                        break
        size = _storage_format_size(freed)
        message = error or f"已清理 {count} 个缓存文件，共 {size}"
        if skipped:
            message += f"，另有 {skipped} 个文件已变化或无法删除，请刷新后核对"
        results.append({"type": key, "freed": key, "ok": not error and not skipped,
                        "count": count, "bytes": freed, "bytes_fmt": size, "message": message,
                        "errors": [message] if error or skipped else []})

    # Only prune empty, canonical cache directories. New files, links and
    # unrecognized occupants must survive even in a recognized cache tree.
    for directory in sorted(empty_dirs, key=lambda entry: len(entry.parts), reverse=True):
        with suppress(OSError, RuntimeError):
            if directory.resolve(strict=True) == directory:
                directory.rmdir()
    return results


async def _clean_caches(inventory, runtime_state, selected):
    if not _CACHE_LOCK.acquire(blocking=False):
        return _cache_rejected("缓存正在清理，请稍后刷新。")
    async with AsyncExitStack() as stack:
        stack.callback(_CACHE_LOCK.release)
        try:
            files = await run_in_threadpool(_cache_candidates, inventory, selected)
        except (OSError, RuntimeError):
            return _cache_rejected("无法核对缓存文件，本次未清理，请刷新后重试。")
        browser_error = ""
        if files.get("browser_runtime_cache"):
            context = getattr(runtime_state, "court_browser_cache_cleanup_context", None)
            prepare = getattr(runtime_state, "prepare_court_browser_runtime_cache_cleanup", None)
            try:
                if context:
                    await stack.enter_async_context(context())
                elif prepare:
                    await prepare()
                else:
                    browser_error = "无法确认法院浏览器状态，已跳过浏览器缓存。"
            except Exception as exc:
                # This hook owns CDP and refuses to close a browser in use.
                browser_error = f"已跳过浏览器缓存，无法关闭法院浏览器（{exc}）"
        # A request may be cancelled again while waiting for the thread. Keep
        # every wait shielded so both locks outlive the filesystem operations.
        worker = asyncio.create_task(run_in_threadpool(_remove_cache_files, inventory, files, browser_error))
        cancellation = None
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError as exc:
                cancellation = exc
        results = worker.result()
        if cancellation is not None:
            raise cancellation

    count = sum(row["count"] for row in results)
    total = sum(row["bytes"] for row in results)
    size = _storage_format_size(total)
    failed = sum(not row["ok"] for row in results)
    message = f"已清理 {count} 个缓存文件，共 {size}"
    if failed:
        message += f"，{failed} 项未完全清理"
    return {"ok": not failed, "message": message, "count": count, "bytes": total,
            "bytes_fmt": size, "results": results}


def _delete_selected_temporary_files(kb_dir, storage_inventory, body):
    from backend.storage_temporary import inventory, delete_selected
    # Legacy requests without an explicit selection must never empty .tmp.
    counted_files = []
    tmp_dir = kb_dir / ".tmp"
    if tmp_dir.is_dir() and not tmp_dir.is_symlink():
        for path, size in storage_inventory.inventory_files(kb_dir):
            if _storage_is_within(path, tmp_dir) and storage_inventory.category_for_path(path, kb_dir) == "temp_files":
                counted_files.append({"name": path.relative_to(kb_dir).as_posix(), "size": size})
    try:
        freed, errors = delete_selected(kb_dir, body.get("items"), inventory(kb_dir, counted_files))
    except (ValueError, OSError) as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": not errors, "bytes": freed, "bytes_fmt": _storage_format_size(freed),
            "message": f"已清理所选临时产物，约释放 {_storage_format_size(freed)}" +
                       ("；部分文件失败，请刷新核对" if errors else ""), "errors": errors}


def _clean_node_auxiliary_dirs(kb_dir):
    node_root = kb_dir / "node_modules"
    if not node_root.exists():
        return {"ok": False, "message": "Node 依赖目录不存在"}
    if node_root.is_symlink() or not _storage_is_within(node_root, kb_dir):
        return {"ok": False, "message": "Node 依赖目录不在应用目录内，已停止清理以保护其它文件"}
    node_root = node_root.resolve()
    aux_names = {"test", "tests", "__tests__", "example", "examples", "doc", "docs"}
    deleted_dirs = 0
    freed_bytes = 0
    errors = []
    candidates = []
    for root, dirs, _files in os.walk(node_root):
        root_path = Path(root)
        for dirname in list(dirs):
            if dirname in aux_names:
                candidates.append(root_path / dirname)
        dirs[:] = [d for d in dirs if d not in aux_names]
    candidates.sort(key=lambda p: len(p.parts), reverse=True)
    for directory in candidates:
        try:
            resolved = directory.resolve()
            resolved.relative_to(node_root)
            size = sum(f.stat().st_size for f in resolved.rglob("*") if f.is_file() and not f.is_symlink())
            shutil.rmtree(resolved)
            deleted_dirs += 1
            freed_bytes += size
        except Exception as exc:
            errors.append(f"{directory}: {exc}")
    return {
        "ok": not errors,
        "message": (
            f"已清理 {deleted_dirs} 个 Node 测试/示例/文档目录，约释放 {_storage_format_size(freed_bytes)}"
            if not errors else
            f"已清理 {deleted_dirs} 个目录，约释放 {_storage_format_size(freed_bytes)}；{len(errors)} 个失败：{'；'.join(errors)}"
        ),
        "freed": "node_aux",
        "count": deleted_dirs,
        "bytes": freed_bytes,
        "bytes_fmt": _storage_format_size(freed_bytes),
        "errors": errors,
    }


def _clean_project_archives(kb_dir):
    archive = kb_dir / "scripts.zip"
    if archive.exists() and archive.is_file():
        try:
            size = archive.stat().st_size
            archive.unlink()
            return {
                "ok": True,
                "message": f"部署压缩包已清理，约释放 {_storage_format_size(size)}",
                "freed": "project_archives",
                "count": 1,
                "bytes": size,
                "bytes_fmt": _storage_format_size(size),
            }
        except Exception as exc:
            return {"ok": False, "message": f"部署压缩包清理失败：{exc}"}
    return {"ok": False, "message": "部署压缩包不存在"}


def _truncate_runtime_logs(kb_dir):
    cleared = 0
    freed_bytes = 0
    errors = []
    for log_file in _storage_runtime_log_candidates(kb_dir):
        if not re.fullmatch(r".+\.log(?:\.\d+)?", log_file.name):
            continue
        try:
            freed_bytes += log_file.stat().st_size
            with log_file.open("wb"):
                pass
            cleared += 1
        except Exception as exc:
            errors.append(f"{log_file.name}: {exc}")
    return {
        "ok": cleared > 0 and not errors,
        "message": (
            f"已清空 {cleared} 个日志文件，约释放 {_storage_format_size(freed_bytes)}"
            if not errors else
            f"已清空 {cleared} 个日志文件；{len(errors)} 个失败：{'；'.join(errors)}"
        ),
        "freed": "runtime_logs",
        "count": cleared,
        "bytes": freed_bytes,
        "bytes_fmt": _storage_format_size(freed_bytes),
    }


def _truncate_selected_logs(kb_dir, file_paths):
    if not file_paths:
        return {"ok": False, "message": "未指定要清空的日志"}
    cleared = 0
    freed_bytes = 0
    errors = []
    kb_root = kb_dir.resolve()
    for path in file_paths:
        p = Path(path).resolve()
        try:
            rel = p.relative_to(kb_root)
        except ValueError:
            continue
        if not (
            len(rel.parts) in {1, 2}
            and (len(rel.parts) == 1 or rel.parts[0] == "logs")
            and re.fullmatch(r".+\.log(?:\.\d+)?", p.name)
        ):
            continue
        if p.exists() and p.is_file():
            try:
                freed_bytes += p.stat().st_size
                # 原地截断以保留 inode。launchd 可能仍持有 bridge.log 的
                # 文件描述符；替换文件会让后续日志继续写进不可见的旧 inode。
                with p.open("wb"):
                    pass
                cleared += 1
            except Exception as exc:
                errors.append(f"{p.name}: {exc}")
    return {
        "ok": cleared > 0 and not errors,
        "message": (
            f"已清空 {cleared} 个日志文件，约释放 {_storage_format_size(freed_bytes)}"
            if not errors else
            f"已清空 {cleared} 个日志文件；{len(errors)} 个失败：{'；'.join(errors)}"
        ),
        "freed": "log_files",
        "count": cleared,
        "bytes": freed_bytes,
        "bytes_fmt": _storage_format_size(freed_bytes),
    }


def _delete_history_backups(kb_dir, storage_inventory, body, file_paths):
    if not file_paths or len(file_paths) > 200 or any(not isinstance(value, str) for value in file_paths):
        return {"ok": False, "message": "请选择 1–200 个历史备份"}
    revisions = body.get("revisions")
    if revisions is not None and not isinstance(revisions, dict):
        return {"ok": False, "message": "备份版本格式无效"}
    selected = []
    for value in dict.fromkeys(file_paths):
        path = Path(value)
        try:
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or not path.is_absolute() or path.resolve() != path
                    or not storage_inventory.is_history_backup(path, kb_dir)
                    or (revisions is not None and revisions.get(value) != backup_revision(info))):
                raise ValueError
        except (OSError, ValueError):
            return {"ok": False, "message": "包含已变化或不可删除的备份，请刷新后核对"}
        selected.append((path, backup_revision(info)))
    deleted = 0
    freed_bytes = 0
    errors = []
    for path, revision in selected:
        try:
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or path.resolve(strict=True) != path
                    or backup_revision(info) != revision):
                errors.append(f"{path.name}: 备份已变化，已跳过")
                continue
            path.unlink()
            deleted += 1
            freed_bytes += info.st_size
        except (OSError, RuntimeError) as exc:
            errors.append(f"{path.name}: {exc}")
    if deleted == 0:
        return {"ok": False, "message": f"没有成功删除历史备份；请刷新页面后重试{('；' + '；'.join(errors)) if errors else ''}", "errors": errors}
    return {
        "ok": not errors,
        "message": (
            f"已删除 {deleted} 个历史备份文件，约释放 {_storage_format_size(freed_bytes)}"
            if not errors else
            f"已删除 {deleted} 个历史备份文件，约释放 {_storage_format_size(freed_bytes)}；{len(errors)} 个失败：{'；'.join(errors)}"
        ),
        "freed": "history_backup_files",
        "count": deleted,
        "bytes": freed_bytes,
        "bytes_fmt": _storage_format_size(freed_bytes),
        "errors": errors,
    }


def _delete_bridge_log_sections(kb_dir, body, categories):
    allowed = set(_bridge_log_category_meta().keys())
    selected = {c for c in categories if c in allowed}
    if not selected:
        return {"ok": False, "message": "未指定要清理的桥接日志类别"}

    bridge_log = kb_dir / "bridge.log"
    requested_bridge_path = body.get("path")
    if requested_bridge_path:
        requested = Path(str(requested_bridge_path)).resolve()
        try:
            requested.relative_to(kb_dir.resolve())
            if requested.name == "bridge.log":
                bridge_log = requested
        except ValueError:
            return {"ok": False, "message": "桥接日志路径不在应用目录内"}
    if not bridge_log.exists():
        return {"ok": False, "message": "bridge.log 不存在"}

    tmp_path = bridge_log.with_name(f".{bridge_log.name}.storage.tmp")
    removed_blocks = 0
    removed_bytes = 0
    try:
        with tmp_path.open("wb") as out:
            for category, raw_lines, _block_text in _iter_bridge_log_blocks(bridge_log):
                block_size = sum(len(line) for line in raw_lines)
                if category in selected:
                    removed_blocks += 1
                    removed_bytes += block_size
                    continue
                out.writelines(raw_lines)
        # 保留 bridge.log 的 inode：launchd 会长期持有该日志的文件描述符。
        # 复制失败时不报告成功，并在 finally 中移除临时文件，避免留下脏文件。
        with tmp_path.open("rb") as source, bridge_log.open("wb") as target:
            shutil.copyfileobj(source, target, length=1024 * 1024)
    except Exception as exc:
        return {"ok": False, "message": f"桥接日志清理失败：{exc}"}
    finally:
        tmp_path.unlink(missing_ok=True)
    return {
        "ok": True,
        "message": f"已清理 {removed_blocks} 段桥接日志，约释放 {_storage_format_size(removed_bytes)}",
        "freed": "bridge_log_sections",
        "count": removed_blocks,
        "bytes": removed_bytes,
        "bytes_fmt": _storage_format_size(removed_bytes),
    }


def _delete_article_uploads(storage_inventory, get_db, body):
    """Always review the entire selection before deleting any article originals."""
    all_uploads = body["type"] == "uploads"
    uploads_root = storage_inventory.upload_dir.resolve()
    if all_uploads:
        if not uploads_root.is_dir():
            return {"ok": False, "message": "上传文件目录不存在"}
        requested_files = list(storage_inventory.article_uploads())
    else:
        file_paths = body.get("paths", [])
        if not 1 <= len(file_paths) <= 200 or any(not isinstance(value, str) for value in file_paths):
            return {"ok": False, "message": "请选择 1–200 个上传文件"}
        requested_files = [Path(value) for value in dict.fromkeys(file_paths)]

    def original_info(path):
        if (not path.is_absolute() or not _storage_is_within(path, uploads_root) or path == uploads_root
                or path.resolve(strict=True) != path or not _storage_is_upload_file(path)
                or storage_inventory.category_for_path(path, storage_inventory.base_dir) != "uploads"):
            raise ValueError("包含不可清理的文件")
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("文件类型已变化")
        return info

    try:
        versions = {str(p): backup_revision(original_info(p)) for p in requested_files}
    except (ValueError, OSError, RuntimeError):
        return {"ok": False, "message": "包含不可清理的文件，请刷新后核对"}
    # Older clients omit revisions. New clients must match the exact preview,
    # including the file set for the separate 'all article originals' action.
    if "revisions" in body and body["revisions"] != versions:
        return {"ok": False, "message": "预览后文件已变动，本次未删除，请刷新后核对"}

    originals = {}
    conn = get_db()
    try:
        associations = _storage_upload_associations(
            requested_files, storage_inventory.upload_dir, storage_inventory.base_dir, conn, originals=originals)
    finally:
        conn.close()

    errors = []
    deleted_files = []
    for p in requested_files:
        try:
            info = original_info(p)
            if backup_revision(info) != versions[str(p)]:
                raise ValueError("预览后文件已变动")
            size = info.st_size
            p.unlink()
            deleted_files.append((p, size))
        except Exception as exc:
            errors.append(f"{p.name}: {exc}")

    deleted_paths = {path for path, _size in deleted_files}
    deleted_article_ids = set()
    for path in deleted_paths:
        deleted_article_ids.update(associations.get(path, {}).get("ids", set()))
    db_error = None
    article_count = 0
    if deleted_article_ids:
        try:
            conn = get_db()
            try:
                # Another operation may have attached a replacement while the
                # originals were being removed. Compare both nullable fields.
                updated = conn.executemany(
                    "UPDATE articles SET source_localpath = NULL, source_filename = NULL "
                    "WHERE id = ? AND source_localpath IS ? AND source_filename IS ?",
                    [(article_id, *originals[article_id]) for article_id in sorted(deleted_article_ids)],
                )
                conn.commit()
                article_count = updated.rowcount
            finally:
                conn.close()
        except Exception as exc:
            db_error = str(exc)
            errors.append(f"数据库关联更新失败：{exc}")

    freed_bytes = sum(size for _path, size in deleted_files)
    return {
        "ok": (all_uploads or bool(deleted_files)) and not errors,
        "message": (
            f"已删除 {len(deleted_files)} 个文件，释放 {_storage_format_size(freed_bytes)}"
            if not errors else
            f"已删除 {len(deleted_files)} 个文件，释放 {_storage_format_size(freed_bytes)}；{len(errors)} 个失败：{'；'.join(errors)}"
        ),
        "freed": body["type"],
        "database_error": db_error,
        "count": len(deleted_files),
        "bytes": freed_bytes,
        "bytes_fmt": _storage_format_size(freed_bytes),
        "article_count": article_count,
        "errors": errors,
    }

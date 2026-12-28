"""Storage inventory, authorized downloads and cleanup."""

from __future__ import annotations

from typing import Callable, NamedTuple, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from . import storage_bridge_logs
from .biometric_bridge import is_direct_local_request
from .storage_cleanup import execute_storage_cleanup
from .storage_inventory import MANUAL_CATEGORIES, _storage_format_size
from .storage_manual import manual_preview, preview_storage_file, reveal_storage_file


# Only expose file names for reviewable categories. Profiles, credentials,
# account-specific task stores and private archives stay out of ordinary pages.
_FILE_CATEGORIES = frozenset({
    "article_images", "app_runtime_data", "database_sidecars", "download_records",
    "invoice_collections", "mail_invoice_data", "project_files", "deployment_files",
    "mail_attachments", "recording_files", "article_workbooks", "case_entry_resources",
    "judicial_downloads", "contract_previews", "document_templates", "search_models",
    "search_index", "public_case_cache", "legacy_databases", "maintenance_backups",
    "fada-wang", "swift_bin", "backend", "frontend", "project_docs", "project_scripts",
    "test_code", "native_shell", "node_modules", "logos", "package_files", "mcp-server",
})
_PAGE_SIZE = 50


class StorageRoutes(NamedTuple):
    router: APIRouter
    get_storage_info: Callable
    get_history_backup_files: Callable
    cleanup_storage: Callable


def create_router(get_db, *, inventory, require_remote_management_enabled, runtime_state) -> StorageRoutes:
    router = APIRouter()

    @router.get("/api/storage-info")
    def get_storage_info(compact: bool = False):
        """返回项目各类文件的存储占用情况。

    统计口径：每个文件只归入一个分类，列表项之和应等于总占用。
    """
        report = inventory().get_storage_info(compact=compact)
        for item in report["items"]:
            if item["raw"] in _FILE_CATEGORIES:
                item["file_pages"] = True
        return report

    @router.get("/api/storage/files")
    def get_storage_files(request: Request, category: str, q: str = Query("", max_length=256),
                          page: int = Query(1, ge=1), manage: bool = False):
        """Read-only, largest first. Never interpret caller input as a path."""
        require_remote_management_enabled(request)
        if manage:
            if category in MANUAL_CATEGORIES:
                return manual_preview(inventory(), category)
            if category in {"search_index", "search_models"}:
                from .storage_rebuild import rebuild_preview
                return rebuild_preview(inventory(), category)
            raise HTTPException(400, "该分类不支持手动清理")
        if category not in _FILE_CATEGORIES:
            raise HTTPException(400, "该分类不提供文件列表")
        source = inventory()
        term = q.strip().casefold()
        matches = []
        for path, size, key in source.iter_classified_files():
            if key != category:
                continue
            name = source.display_path(path)
            if not term or term in name.casefold():
                matches.append((size, name))
        matches.sort(key=lambda row: (-row[0], row[1]))
        pages = max(1, (len(matches) + _PAGE_SIZE - 1) // _PAGE_SIZE)
        page = min(page, pages)
        return {
            "files": [{"name": name, "size": size, "size_fmt": _storage_format_size(size)}
                      for size, name in matches[(page - 1) * _PAGE_SIZE:page * _PAGE_SIZE]],
            "page": page, "pages": pages, "count": len(matches),
            "size": sum(size for size, _ in matches),
        }


    def require_local_inspection(request):
        require_remote_management_enabled(request)
        if not is_direct_local_request(request):
            raise HTTPException(403, "请在本机 Stella 中预览或定位文件")

    @router.get("/api/storage/preview")
    async def storage_file_preview(request: Request, category: str = Query(min_length=1, max_length=64),
                                   id: str = Query(pattern="^[a-f0-9]{64}$"),
                                   revision: str = Query(min_length=1, max_length=256),
                                   preview_id: str = Query("", max_length=128), page: int = Query(1, ge=1)):
        require_local_inspection(request)
        if set(request.query_params) - {"category", "id", "revision", "preview_id", "page"}:
            raise HTTPException(400, "仅可预览储存列表中的项目")
        return await preview_storage_file(inventory(), category, id, revision, preview_id, page)

    @router.post("/api/storage/reveal")
    async def storage_file_reveal(request: Request):
        require_local_inspection(request)
        try:
            body = await request.json()
        except ValueError as exc:
            raise HTTPException(400, "定位请求格式不正确") from exc
        if (request.query_params or not isinstance(body, dict) or set(body) != {"category", "id", "revision"}
                or any(not isinstance(value, str) or not 1 <= len(value) <= 256 for value in body.values())):
            raise HTTPException(400, "仅可定位储存列表中的项目")
        return await run_in_threadpool(reveal_storage_file, inventory(), body["category"], body["id"], body["revision"])

    @router.get("/api/storage/uploads")
    def get_upload_files():
        """返回上传目录中的所有文件列表"""
        return inventory().get_upload_files(get_db)


    @router.get("/api/storage/logs")
    def get_runtime_log_files():
        """返回可说明、可选择清空的运行日志明细。"""
        return inventory().get_runtime_log_files()


    @router.get("/api/storage/history-backups")
    @router.get("/api/storage/db-backups", include_in_schema=False)
    def get_history_backup_files(check_integrity: bool = True):
        """Return selectable historical rollback files, excluding the live DB.

    这些文件不是当前运行库；当前运行库固定为 BASE_DIR/legal_kb.db。
    """
        return inventory().get_history_backup_files(check_integrity)


    @router.get("/api/storage/db-main")
    def get_main_database_details():
        """返回主数据库内部表和索引占用明细。只读分析，不执行清理。"""
        return inventory().get_main_database_details()


    @router.get("/api/storage/logs/bridge")
    def get_bridge_log_sections(path: Optional[str] = None):
        """按用途统计 bridge.log，可用于选择性清理其中某几类记录。"""
        return storage_bridge_logs.get_bridge_log_sections(inventory().base_dir, path)


    @router.get("/api/storage/exports")
    def storage_export_files(request: Request):
        require_remote_management_enabled(request)
        from backend.storage_exports import export_inventory
        storage_inventory = inventory()
        files = export_inventory(storage_inventory.base_dir / "outputs", source=storage_inventory)
        for item in files:
            item["size_fmt"] = _storage_format_size(item["size"])
        return {"files": files, "count": len(files), "size": sum(f["size"] for f in files)}


    @router.get("/api/storage/exports/download")
    def storage_export_download(request: Request, name: str):
        require_remote_management_enabled(request)
        from backend.storage_exports import export_path
        try:
            source = inventory()
            path = export_path(source.base_dir / "outputs", name, source=source)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        return FileResponse(path, filename=path.name, media_type="application/octet-stream",
                            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


    @router.post("/api/storage/cleanup")
    async def cleanup_storage(request: Request):
        """
    清理存储空间
    - type: "dist" | "uploads" | "files" | "safe_cache" | "swift_cache" | "browser_runtime_cache" | "node_aux" | "project_archives" | "legacy_databases" | "pending_tasks.db" | "runtime_logs" | "log_files" | "history_backup_files" | "bridge_log_sections" | "temp_files"
    - paths: ["path1", "path2", ...]  # 当 type="files" 或 "log_files" 时使用
    - type="cache_batch" 仅接受 categories 中的 browser_runtime_cache、safe_cache、swift_cache
    - categories: ["node_missing", ...]  # 当 type="bridge_log_sections" 时使用
    """
        require_remote_management_enabled(request)
        body = await request.json()
        return await execute_storage_cleanup(body, inventory(), get_db=get_db, runtime_state=runtime_state)

    return StorageRoutes(router, get_storage_info, get_history_backup_files, cleanup_storage)

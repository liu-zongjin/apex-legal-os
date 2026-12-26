"""Storage inventory, authorized downloads and cleanup."""

from __future__ import annotations

from typing import Callable, NamedTuple, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from . import storage_bridge_logs
from .storage_cleanup import execute_storage_cleanup
from .storage_inventory import _storage_format_size


class StorageRoutes(NamedTuple):
    router: APIRouter
    get_storage_info: Callable
    get_history_backup_files: Callable
    cleanup_storage: Callable


def create_router(get_db, *, inventory, require_remote_management_enabled, runtime_state) -> StorageRoutes:
    router = APIRouter()

    @router.get("/api/storage-info")
    def get_storage_info():
        """返回项目各类文件的存储占用情况。

    统计口径：每个文件只归入一个分类，列表项之和应等于总占用。
    """
        return inventory().get_storage_info()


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
        files = [item for item in export_inventory(storage_inventory.base_dir / "outputs")
                 if storage_inventory.category_for_path(storage_inventory.base_dir / "outputs" / item["name"], storage_inventory.base_dir) == "outputs"]
        for item in files:
            item["size_fmt"] = _storage_format_size(item["size"])
        return {"files": files, "count": len(files), "size": sum(f["size"] for f in files)}


    @router.get("/api/storage/exports/download")
    def storage_export_download(request: Request, name: str):
        require_remote_management_enabled(request)
        from backend.storage_exports import export_path
        try:
            path = export_path(inventory().base_dir / "outputs", name)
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
    - categories: ["node_missing", ...]  # 当 type="bridge_log_sections" 时使用
    """
        require_remote_management_enabled(request)
        body = await request.json()
        return await execute_storage_cleanup(body, inventory(), get_db=get_db, runtime_state=runtime_state)

    return StorageRoutes(router, get_storage_info, get_history_backup_files, cleanup_storage)

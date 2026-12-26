"""Document APIs shared by manual import, linked SMS and assisted downloads."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any, Callable, Dict

from fastapi import File, HTTPException, Request, UploadFile

from .judicial_delivery_parsing import _court_delivery_params, _valid_document
from .judicial_documents import MAX_DOCUMENT_MB, JudicialDocuments, _friendly_browser_error
from .judicial_inbox import _now


def register_document_routes(
    app,
    delivery: JudicialDocuments,
    *,
    get_message: Callable[[int], Dict[str, Any]],
    process_document: Callable[..., Any],
) -> None:
    @app.get("/api/case-manager/judicial-messages/{message_id}/documents")
    def list_message_documents(message_id: int):
        message = get_message(message_id)
        return {"items": message["documents"]}

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/discover")
    def rediscover_message_documents(message_id: int):
        message = get_message(message_id)
        return {"items": delivery.discover_documents(message_id, message.get("raw_body") or "")}

    @app.get("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download-progress")
    async def message_document_download_progress(message_id: int, document_id: int):
        with delivery.get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE id=? AND message_id=?",
                (document_id, message_id),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文书任务不存在")
        return delivery.progress.snapshot(message_id, document_id)

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download")
    async def download_message_document(message_id: int, document_id: int, request: Request):
        body = await request.json()
        with delivery.get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE id=? AND message_id=?",
                (document_id, message_id),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文书任务不存在")
        document, progress = await delivery.progress.run(
            message_id, document_id,
            lambda: process_document(document_id, int(body.get("case_id") or 0)),
        )
        return {"ok": True, "document": document, "progress": progress}

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/archive")
    async def archive_message_document(message_id: int, document_id: int, request: Request):
        body = await request.json()
        case_id = int(body.get("case_id") or 0)
        if not case_id:
            raise HTTPException(status_code=400, detail="请选择归档案件")
        with delivery.get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE id=? AND message_id=?",
                (document_id, message_id),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文书任务不存在")
        return {"ok": True, "document": delivery.archive_document(document_id, case_id)}

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/import")
    async def import_message_document(message_id: int, document_id: int, file: UploadFile = File(...)):
        filename = file.filename or "法院文书"
        content = await file.read(delivery.byte_limit() + 1)
        if len(content) > delivery.byte_limit():
            raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
        valid, detected = _valid_document(content, filename, file.content_type or "")
        if not valid:
            raise HTTPException(status_code=400, detail="请选择 PDF、Word 或图片文书")
        if Path(filename).suffix.lower() != detected:
            filename = f"{Path(filename).stem}{detected}"
        with delivery.get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE id=? AND message_id=?",
                (document_id, message_id),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="文书任务不存在")
            staging_path = delivery.stage_document(document_id, content, filename)
            conn.execute(
                """UPDATE case_manager_message_documents
                   SET status='waiting_confirmation',staging_path=?,original_filename=?,mime_type=?,
                       sha256=?,last_error='',updated_at=? WHERE id=?""",
                (
                    staging_path,
                    filename[:240],
                    (file.content_type or "")[:120],
                    hashlib.sha256(content).hexdigest(),
                    _now(),
                    document_id,
                ),
            )
            conn.commit()
        return {"ok": True, "document": next(item for item in delivery.document_rows(message_id) if item["id"] == document_id)}

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/browser-download")
    async def browser_download_message_document(message_id: int, document_id: int):
        with delivery.get_db() as conn:
            row = conn.execute(
                """SELECT d.*,m.matched_case_id FROM case_manager_message_documents d
                   JOIN case_manager_judicial_messages m ON m.id=d.message_id
                   WHERE d.id=? AND d.message_id=?""",
                (document_id, message_id),
            ).fetchone()
        if not row or not row["source_url"]:
            raise HTTPException(status_code=404, detail="没有可接管的文书链接")
        delivery.validate_url(row["source_url"])
        # Public links sent by 人民法院在线服务 expose a document-list API.
        # Resolve it directly so old “登录接管” tasks also become zero-click and
        # collect every attachment instead of closing after the first download.
        if _court_delivery_params(row["source_url"]):
            item = await process_document(
                document_id,
                int(row["matched_case_id"] or 0),
            )
            return {
                "ok": True,
                "document": item,
                "documents": delivery.document_rows(message_id),
            }
        try:
            from playwright.async_api import TimeoutError as PlaywrightTimeoutError
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise HTTPException(status_code=501, detail="当前版本未安装浏览器接管组件") from exc
        with delivery.get_db() as conn:
            conn.execute(
                "UPDATE case_manager_message_documents SET status='needs_login',last_error='',updated_at=? WHERE id=?",
                (_now(), document_id),
            )
            conn.commit()
        try:
            async with async_playwright() as playwright:
                launch_options: Dict[str, Any] = {
                    "headless": False,
                    "args": ["--no-first-run", "--no-default-browser-check"],
                }
                executable = delivery.browser_executable()
                if executable:
                    launch_options["executable_path"] = executable
                browser = await playwright.chromium.launch(**launch_options)
                try:
                    context = await browser.new_context(accept_downloads=True)
                    loop = asyncio.get_running_loop()
                    download_future: asyncio.Future[Any] = loop.create_future()
                    disconnected_future: asyncio.Future[bool] = loop.create_future()
                    attached_pages: set[int] = set()

                    def receive_download(download: Any) -> None:
                        if not download_future.done():
                            download_future.set_result(download)

                    def attach_page(page: Any) -> None:
                        page_key = id(page)
                        if page_key in attached_pages:
                            return
                        attached_pages.add(page_key)
                        page.on("download", receive_download)

                    def browser_disconnected() -> None:
                        if not disconnected_future.done():
                            disconnected_future.set_result(True)

                    context.on("page", attach_page)
                    browser.on("disconnected", browser_disconnected)
                    page = await context.new_page()
                    attach_page(page)
                    try:
                        await page.goto(row["source_url"], wait_until="domcontentloaded", timeout=90_000)
                    except PlaywrightTimeoutError:
                        # The page can remain interactive even when a dynamic court
                        # platform never reaches the DOMContentLoaded milestone.
                        pass
                    done, _ = await asyncio.wait(
                        {download_future, disconnected_future},
                        timeout=300,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if download_future not in done:
                        if disconnected_future in done:
                            raise RuntimeError("Target page, context or browser has been closed")
                        raise asyncio.TimeoutError("waiting for browser download")
                    download = download_future.result()
                    failure = await download.failure()
                    if failure:
                        raise RuntimeError(f"download canceled: {failure}")
                    download_path = await download.path()
                    if not download_path:
                        raise RuntimeError("浏览器未返回下载文件")
                    downloaded_file = Path(download_path)
                    if downloaded_file.stat().st_size > delivery.byte_limit():
                        raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
                    content = downloaded_file.read_bytes()
                    filename = download.suggested_filename or row["original_filename"] or "法院文书"
                finally:
                    if browser.is_connected():
                        await browser.close()
            valid, detected = _valid_document(content, filename)
            if not valid:
                raise HTTPException(status_code=400, detail="浏览器下载的内容不是可识别文书")
            if Path(filename).suffix.lower() != detected:
                filename = f"{Path(filename).stem}{detected}"
            staging_path = delivery.stage_document(document_id, content, filename)
            with delivery.get_db() as conn:
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='waiting_confirmation',staging_path=?,original_filename=?,sha256=?,
                           last_error='',updated_at=? WHERE id=?""",
                    (
                        staging_path,
                        filename[:240],
                        hashlib.sha256(content).hexdigest(),
                        _now(),
                        document_id,
                    ),
                )
                conn.commit()
            return {"ok": True, "document": next(item for item in delivery.document_rows(message_id) if item["id"] == document_id)}
        except HTTPException:
            raise
        except Exception as exc:
            friendly_error = _friendly_browser_error(exc)
            with delivery.get_db() as conn:
                conn.execute(
                    "UPDATE case_manager_message_documents SET status='needs_login',last_error=?,updated_at=? WHERE id=?",
                    (friendly_error, _now(), document_id),
                )
                conn.commit()
            raise HTTPException(status_code=408, detail=friendly_error) from exc

"""Request-local transfer counters for judicial message document downloads."""
from __future__ import annotations

import asyncio
import time
from contextvars import ContextVar
from typing import Any, Awaitable, Callable

from fastapi import HTTPException


class JudicialDownloadProgress:
    def __init__(
        self,
        start_center_job: Callable[[int], Any] | None,
        update_center_job: Callable[[Any, dict[str, Any]], Any] | None,
    ) -> None:
        self._snapshots: dict[tuple[int, int], dict[str, Any]] = {}
        self._current: ContextVar[dict[str, Any] | None] = ContextVar(
            "judicial_download_progress", default=None,
        )
        self._start_center_job = start_center_job
        self._update_center_job = update_center_job

    def snapshot(self, message_id: int, document_id: int) -> dict[str, Any]:
        return dict(self._snapshots.get((message_id, document_id), {"status": "idle"}))

    def is_running(self, message_id: int, document_id: int) -> bool:
        return self._snapshots.get((message_id, document_id), {}).get("status") == "running"

    def report(self, **values: Any) -> None:
        progress = self._current.get()
        if progress is None:
            return
        progress.update(values)
        center_id = progress.get("_center_id")
        if not center_id or self._update_center_job is None:
            return
        stamp = time.monotonic()
        if values.keys() != {"received_bytes"} or stamp - progress.get("_center_stamp", 0) > 0.4:
            progress["_center_stamp"] = stamp
            self._update_center_job(center_id, progress)

    def begin_file(self, filename: str) -> None:
        self.report(phase="downloading", filename=filename, received_bytes=0, total_bytes=0)

    def complete_file(self, failed: bool = False) -> None:
        progress = self._current.get()
        if progress is not None:
            field = "failed_files" if failed else "completed_files"
            progress[field] += 1
            self.report()

    async def run(
        self,
        message_id: int,
        document_id: int,
        download: Callable[[], Awaitable[dict[str, Any]]],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if self.is_running(message_id, document_id):
            raise HTTPException(status_code=409, detail="文书正在下载，请查看进度")
        # Keep finished results for drawer reopen/reconnect, within a fixed limit.
        while len(self._snapshots) >= 64:
            finished = next(
                (key for key, value in self._snapshots.items() if value["status"] != "running"),
                None,
            )
            if finished is None:
                raise HTTPException(status_code=429, detail="下载任务较多，请稍后重试")
            self._snapshots.pop(finished)
        progress = {
            "status": "running", "phase": "preparing", "filename": "",
            "received_bytes": 0, "total_bytes": 0, "total_files": 0,
            "completed_files": 0, "failed_files": 0, "error": "",
        }
        if self._start_center_job is not None:
            progress["_center_id"] = self._start_center_job(document_id)
        self._snapshots[message_id, document_id] = progress
        token = self._current.set(progress)
        try:
            document = await download()
            if document.get("status") == "needs_login":
                progress.update(status="needs_action", error=document.get("last_error") or "请完成页面验证")
            else:
                if not progress["completed_files"] and not progress["failed_files"]:
                    progress.update(total_files=1, completed_files=1)
                progress["status"] = "partial" if progress["failed_files"] else "completed"
            return document, dict(progress)
        except asyncio.CancelledError:
            progress.update(status="failed", error="下载已中断，请重试")
            raise
        except Exception as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else exc
            progress.update(status="failed", error=str(detail)[:1000])
            raise
        finally:
            try:
                self.report()
            finally:
                self._current.reset(token)

"""Document discovery, transfer, staging and archive transactions for judicial SMS."""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import os
import re
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Sequence

import httpx
from fastapi import HTTPException

from .judicial_automation import record_delivery_notice
from .judicial_delivery_parsing import (
    _court_delivery_params, _gzac_delivery_params, _infer_document_type,
    _is_court_payment_page, _is_court_platform_homepage, _is_gzac_search_url,
    _valid_document, dismissal_appeal_number, document_opening_text, judgment_stage,
)
from .judicial_download_progress import JudicialDownloadProgress
from .judicial_inbox import _json, _loads, _now
from .judicial_judgment_reminders import create_judgment_reminder
from .judicial_message_outputs import JudicialMessageOutputs
from .judicial_preservation import is_preservation_delivery
from .judicial_preservation_writes import has_docket_conflict, source_path, verify_original
from .judicial_sms_parsing import _norm, extract_document_urls, normalize_case_no
from .platform_capabilities import source_chromium_install_hint


# Documents are still buffered in memory during validation and archiving.
# Allow large scanned evidence bundles while keeping a finite resource bound.
MAX_DOCUMENT_MB = 500


def _friendly_browser_error(exc: BaseException) -> str:
    text = str(exc or "")
    lowered = text.lower()
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "timeout" in lowered:
        return "等待下载超时。请重试，完成登录后在法院页面点击下载。"
    if "target page, context or browser has been closed" in lowered or "browser has been closed" in lowered:
        return "接管窗口已关闭，未取得文书。请重试并在窗口内完成登录和下载。"
    if "executable doesn't exist" in lowered or "failed to launch" in lowered:
        return source_chromium_install_hint(exc) or "浏览器未能启动。请确认 Google Chrome 可正常打开后重试。"
    if "download" in lowered and ("canceled" in lowered or "cancelled" in lowered):
        return "文书下载已取消，请重试或使用“手动导入”。"
    return "浏览器接管未取得文书。请重试，或下载后使用“手动导入”。"


def _document_filename(message: Dict[str, Any], original: str, suffix: str, document_type: str = "") -> str:
    received = str(message.get("received_at") or "")[:10].replace("-", "") or dt.date.today().strftime("%Y%m%d")
    institution = re.sub(r'[<>:"/\\|?*]', "_", str(message.get("institution") or "法院"))
    category = re.sub(r'[<>:"/\\|?*]', "_", str(document_type or message.get("category") or ""))
    if not document_type and category in {"", "材料或电子送达", "裁判文书送达", "其他重要通知"}:
        original_name = re.sub(r'[<>:"/\\|?*]', "_", Path(original).stem).strip(" ._")
        return f"{original_name or '法院文书'}{suffix}"
    category = category or "司法文书"
    case_numbers = _loads(message.get("case_numbers_json"), [])
    case_no = re.sub(r'[<>:"/\\|?*]', "_", str(case_numbers[0] if case_numbers else "待确认案号"))
    return f"{received}_{institution}_{category}_{case_no}{suffix}"


def response_filename(response: httpx.Response, fallback: str = "法院文书") -> str:
    disposition = response.headers.get("content-disposition") or ""
    match = re.search(r"filename\\*?=(?:UTF-8''|[\"']?)([^\"';]+)", disposition, re.I)
    if match:
        return urllib.parse.unquote(match.group(1))
    return Path(urllib.parse.urlparse(str(response.url)).path).name or fallback


class JudicialDocuments:
    """One store and progress tracker per application, shared by all delivery providers."""

    def __init__(
        self,
        get_db: Callable[[], Any],
        callbacks: Dict[str, Callable[..., Any]],
        outputs: JudicialMessageOutputs,
        *,
        staging_dir: Callable[[], Path],
        byte_limit: Callable[[], int],
        validate_url: Callable[[str], None],
        case_numbers: Callable[[bytes, str], List[str]],
        browser_executable: Callable[[], str],
    ):
        self.get_db = get_db
        self.callbacks = callbacks
        self.outputs = outputs
        self.staging_dir = staging_dir
        self.byte_limit = byte_limit
        self.validate_url = validate_url
        self.case_numbers = case_numbers
        self.browser_executable = browser_executable
        self.progress = JudicialDownloadProgress(
            callbacks.get("download_center_start"), callbacks.get("download_center_progress"),
        )

    def document_rows(self, message_id: int) -> List[Dict[str, Any]]:
        with self.get_db() as conn:
            rows = conn.execute(
                """SELECT d.*,COALESCE(f.relative_path,'') AS relative_path,
                          COALESCE(f.absolute_path,'') AS absolute_path
                   FROM case_manager_message_documents d
                   LEFT JOIN case_manager_files f ON f.id=d.file_id
                   WHERE d.message_id=? ORDER BY d.id""",
                (message_id,),
            ).fetchall()
        items = [dict(row) for row in rows]
        hashes = {hashlib.sha256(item['source_url'].encode()).hexdigest() for item in items
                  if _court_delivery_params(item.get('source_url') or '')}
        with self.get_db() as conn:
            receipts = {key: row['status'] for key in hashes
                        if (row := conn.execute('SELECT status FROM judicial_court_receipts WHERE link_hash=?', (key,)).fetchone())}
        for item in items:
            if has_docket_conflict(item):
                item["preservation_conflict"] = True
            if _court_delivery_params(item.get('source_url') or ''):
                link_hash = hashlib.sha256(item['source_url'].encode()).hexdigest()
                item['court_receipt_status'] = receipts.get(link_hash, 'not_submitted')
            error = item.get("last_error") or ""
            if (
                "BrowserType." in error
                or "Target page, context or browser has been closed" in error
                or "Browser logs:" in error
            ):
                item["last_error"] = _friendly_browser_error(RuntimeError(error))
        return items

    def discover_documents(
        self,
        message_id: int,
        body: str,
        attachments: Sequence[Dict[str, str]] | None = None,
    ) -> List[Dict[str, Any]]:
        stamp = _now()
        with self.get_db() as conn:
            if not conn.execute(
                "SELECT 1 FROM case_manager_judicial_messages WHERE id=?", (message_id,)
            ).fetchone():
                raise HTTPException(status_code=404, detail="短信不存在")
            urls = extract_document_urls(body)
            gzac_params = _gzac_delivery_params(body)
            if gzac_params:
                # The GZAC search page itself is not a document.  Persist one
                # dedicated task containing the SMS lookup credentials, so the
                # downloader can verify the case and enumerate every attachment
                # through the official public interface.
                conn.execute(
                    """INSERT OR IGNORE INTO case_manager_message_documents
                       (message_id,source_kind,source_url,source_path,original_filename,status,created_at,updated_at)
                       VALUES (?,'gzac_delivery',?,?,?,'discovered',?,?)""",
                    (
                        message_id,
                        gzac_params["source_url"],
                        _json({
                            "case_year": gzac_params["case_year"],
                            "case_no": gzac_params["case_no"],
                            "query_code": gzac_params["query_code"],
                        }),
                        "广州仲裁委电子送达",
                        stamp,
                        stamp,
                    ),
                )
            for url in urls:
                if _is_court_platform_homepage(url) or _is_gzac_search_url(url) or _is_court_payment_page(url):
                    continue
                name = Path(urllib.parse.urlparse(url).path).name or "法院文书"
                conn.execute(
                    """INSERT OR IGNORE INTO case_manager_message_documents
                       (message_id,source_kind,source_url,original_filename,status,created_at,updated_at)
                       VALUES (?,'url',?,?,'discovered',?,?)""",
                    (message_id, url, name[:240], stamp, stamp),
                )
            # Older versions treated the optional “也可以登录平台” homepage as
            # another document. Remove only unfinished task rows; real archived
            # files and manually imported content are never touched.
            stale_rows = conn.execute(
                """SELECT id,source_url FROM case_manager_message_documents
                   WHERE message_id=? AND source_kind='url'
                     AND status IN ('discovered','needs_login','failed','cancelled')
                     AND COALESCE(staging_path,'')='' AND file_id IS NULL""",
                (message_id,),
            ).fetchall()
            for stale in stale_rows:
                if (
                    _is_court_platform_homepage(stale["source_url"] or "")
                    or _is_gzac_search_url(stale["source_url"] or "")
                    or _is_court_payment_page(stale["source_url"] or "")
                ):
                    if self.progress.is_running(message_id, int(stale["id"])):
                        continue
                    conn.execute(
                        "DELETE FROM case_manager_message_documents WHERE id=?",
                        (int(stale["id"]),),
                    )
            for item in attachments or []:
                source_path = _norm(item.get("path"))
                if not source_path:
                    continue
                conn.execute(
                    """INSERT OR IGNORE INTO case_manager_message_documents
                       (message_id,source_kind,source_path,original_filename,mime_type,status,created_at,updated_at)
                       VALUES (?,'attachment',?,?,?,'discovered',?,?)""",
                    (
                        message_id,
                        source_path,
                        (_norm(item.get("name")) or Path(source_path).name)[:240],
                        _norm(item.get("mime_type"))[:120],
                        stamp,
                        stamp,
                    ),
                )
            conn.commit()
        return self.document_rows(message_id)

    def case_folder_available(self, case_id: int) -> bool:
        """Whether a matched case currently has a usable local folder binding."""
        if not case_id:
            return False
        getter = self.callbacks.get("get_folder_binding")
        if getter is None:
            return False
        try:
            binding = getter(int(case_id), required=False)
        except Exception:
            return False
        return bool(binding.get("available"))

    def stage_document(self, document_id: int, content: bytes, filename: str) -> str:
        suffix = Path(filename).suffix.lower() or ".bin"
        final_path = self.staging_dir() / f"{document_id}-{hashlib.sha256(content).hexdigest()[:16]}{suffix}"
        fd, temporary = tempfile.mkstemp(prefix=".judicial-", suffix=".tmp", dir=str(self.staging_dir()))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, final_path)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        return str(final_path)

    def archive_document(
        self,
        document_id: int,
        case_id: int,
        content: bytes | None = None,
        filename: str = "",
        mime_type: str = "",
        *,
        automatic: bool = False,
        preservation_hash: str = "",
    ) -> Dict[str, Any]:
        with self.get_db() as conn:
            row = conn.execute(
                """SELECT d.*,m.received_at,m.institution,m.category,m.case_numbers_json
                   FROM case_manager_message_documents d
                   JOIN case_manager_judicial_messages m ON m.id=d.message_id
                   WHERE d.id=?""",
                (document_id,),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文书任务不存在")
        document = dict(row)
        if preservation_hash and (document["sha256"] != preservation_hash or has_docket_conflict(document)
                                  or document["case_id"] not in (None, case_id)):
            raise HTTPException(409, "送达文书或关联案件已变化，请刷新短信后重试")
        if document["status"] == "archived" and document.get("file_id") and document["case_id"] == case_id:
            return next(item for item in self.document_rows(int(document["message_id"])) if item["id"] == document_id)
        if content is None:
            staging = Path(document.get("staging_path") or "")
            if not staging.is_file():
                raise HTTPException(status_code=409, detail="文书尚未下载完成")
            content = staging.read_bytes()
        original = filename or document.get("original_filename") or "法院文书"
        valid, detected = _valid_document(content, original, mime_type or document.get("mime_type") or "")
        if not valid:
            raise HTTPException(status_code=400, detail="下载内容不是可识别的法院文书")
        notice_numbers = _loads(document.get("case_numbers_json"), [])
        opening_text = document_opening_text(content, detected)
        if "民事裁定书" in re.sub(r"\s+", "", opening_text)[:300]:
            judgment_number = dismissal_appeal_number(opening_text, content, detected)
            stage = "ruling" if judgment_number else ""
        else:
            stage, judgment_number = judgment_stage(opening_text, original, notice_numbers)
        digest = hashlib.sha256(content).hexdigest()
        if preservation_hash and digest != preservation_hash:
            raise HTTPException(409, "保全文书已变更，请刷新短信后重试")
        with self.get_db() as conn:
            duplicate = conn.execute(
                """SELECT * FROM case_manager_files
                   WHERE case_id=? AND category='court_document' AND sha256=?
                   ORDER BY id LIMIT 1""",
                (case_id, digest),
            ).fetchone()
            if duplicate and preservation_hash:
                # Do not discard an intact staged copy on a stale archive hit.
                candidate = {"status": "archived", "case_id": case_id, "file_id": duplicate["id"], "sha256": digest}
                verify_original(source_path(conn, candidate, self.staging_dir()), digest)
        if duplicate:
            file_item = dict(duplicate)
        else:
            output_name = _document_filename(
                document,
                original,
                detected,
                _infer_document_type(content, detected, original),
            )
            file_item = self.callbacks["store_case_file"](
                case_id,
                "court_document",
                output_name,
                content,
                mime_type=mime_type or document.get("mime_type") or "",
                source_type="judicial_message",
                source_id=int(document["message_id"]),
                original_filename=filename or document.get("original_filename") or "",
                metadata={
                    "document_id": document_id,
                    "source_url": document.get("source_url") or "",
                    "source_kind": document.get("source_kind") or "",
                },
            )
        stamp = _now()
        with self.get_db() as conn:
            conn.execute(
                """UPDATE case_manager_message_documents
                   SET status='archived',case_id=?,file_id=?,final_filename=?,sha256=?,
                       staging_path='',last_error='',updated_at=? WHERE id=?""",
                (
                    case_id,
                    int(file_item["id"]),
                    Path(file_item["absolute_path"]).name,
                    digest,
                    stamp,
                    document_id,
                ),
            )
            if is_preservation_delivery(opening_text, original):
                conn.execute("""UPDATE case_manager_judicial_messages SET category='保全/执行'
                    WHERE id=? AND category IN ('','材料或电子送达','裁判文书送达','其他重要通知')
                    AND workflow_status<>'confirmed'""", (document["message_id"],))
            self.callbacks["add_audit_log"](
                conn,
                case_id,
                "judicial_document",
                document_id,
                "created",
                f"归档法院文书：{Path(file_item['absolute_path']).name}",
                {},
                {"路径": file_item["relative_path"]},
                {"路径": "电子送达归档"},
            )
            appeal_id = None
            if stage and (not notice_numbers or judgment_number in {normalize_case_no(x) for x in notice_numbers}):
                appeal_id = create_judgment_reminder(conn, document, case_id, stage, judgment_number, stamp, automatic)
            hearing_links = []
            if automatic:
                if re.search(r"开庭通知", re.sub(r"\s+", "", opening_text)[:240]):
                    hearing_links = self.outputs.add_archived_arbitration_hearing(conn, document, case_id, opening_text)
                count = conn.execute(
                    """SELECT COUNT(DISTINCT file_id) FROM case_manager_message_documents
                       WHERE message_id=? AND case_id=? AND status='archived'""",
                    (document["message_id"], case_id),
                ).fetchone()[0]
                record_delivery_notice(conn, source="judicial_sms", source_id=int(document["message_id"]),
                                       case_id=case_id, file_count=count)
            conn.commit()
        if appeal_id:
            self.outputs.sync_output_calendar("appeal", appeal_id)
        for item in hearing_links:
            if item["target_type"] == "hearing":
                self.outputs.sync_output_calendar("hearing", item["target_id"])
        staging_path = document.get("staging_path") or ""
        if staging_path:
            try:
                Path(staging_path).unlink(missing_ok=True)
            except OSError:
                pass
        return dict(next(item for item in self.document_rows(int(document["message_id"])) if item["id"] == document_id))

    async def fetch_url_document(self, url: str) -> tuple[bytes, str, str]:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(45.0, connect=15.0),
            follow_redirects=False,
            # Some court delivery gateways return a false “data does not
            # exist” page to non-browser user agents. Use a normal browser UA
            # while retaining the same SSRF and size checks below.
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/pdf,application/octet-stream;q=0.9,*/*;q=0.8",
            },
        ) as client:
            return await self.stream_url_document(client, url)

    async def stream_url_document(self, client: httpx.AsyncClient, url: str) -> tuple[bytes, str, str]:
        current = url
        for _ in range(6):
            self.validate_url(current)
            async with client.stream("GET", current, follow_redirects=False) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise HTTPException(status_code=502, detail="下载地址重定向不完整")
                    current = urllib.parse.urljoin(current, location)
                    continue
                if response.status_code >= 400:
                    raise HTTPException(status_code=502, detail=f"文书下载失败（HTTP {response.status_code}）")
                declared = int(response.headers.get("content-length") or 0)
                if response.headers.get("content-encoding"):
                    declared = 0  # aiter_bytes reports decoded, not wire bytes.
                if declared > self.byte_limit():
                    raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
                self.progress.report(total_bytes=declared, received_bytes=0)
                chunks: List[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > self.byte_limit():
                        raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
                    chunks.append(chunk)
                    self.progress.report(received_bytes=total)
                return b"".join(chunks), response_filename(response), response.headers.get("content-type") or ""
        raise HTTPException(status_code=502, detail="下载地址重定向次数过多")

    def store_download(
        self,
        document: Dict[str, Any],
        document_id: int,
        case_id: int,
        content: bytes,
        safe_name: str,
        content_type: str,
        detected: str,
        *,
        automatic: bool,
    ) -> Dict[str, Any] | None:
        """Return an archived document or leave a staged file awaiting confirmation."""
        if Path(safe_name).suffix.lower() != detected:
            safe_name = f"{Path(safe_name).stem}{detected}"
        target_case = int(case_id or document.get("matched_case_id") or 0)
        message_numbers = {
            normalize_case_no(item) for item in _loads(document.get("case_numbers_json"), []) if item
        }
        content_numbers = {
            normalize_case_no(item) for item in self.case_numbers(content, detected) if item
        }
        has_conflict = bool(message_numbers and content_numbers and message_numbers.isdisjoint(content_numbers))
        if automatic and has_conflict:
            target_case = 0
        stage_note = ""
        if target_case and not self.case_folder_available(target_case):
            stage_note = (
                f"关联案件（#{target_case}）尚未绑定可用的本地文件夹，"
                "文书已保存到应用暂存区；绑定后点击“确认案件并归档”完成归档"
            )
            target_case = 0
        if target_case:
            return self.archive_document(document_id, target_case, content, safe_name, content_type, automatic=automatic)
        staging_path = self.stage_document(document_id, content, safe_name)
        with self.get_db() as conn:
            conn.execute(
                """UPDATE case_manager_message_documents
                   SET status='waiting_confirmation',staging_path=?,original_filename=?,mime_type=?,
                       sha256=?,last_error=?,updated_at=? WHERE id=?""",
                (
                    staging_path,
                    safe_name[:240],
                    content_type[:120],
                    hashlib.sha256(content).hexdigest(),
                    "；".join(
                        note
                        for note in (
                            "文书案号与短信不一致，请人工确认" if has_conflict else "",
                            stage_note,
                        )
                        if note
                    ),
                    _now(),
                    document_id,
                ),
            )
            conn.commit()
        return None

    async def process_delivery_manifest(
        self,
        document: Dict[str, Any],
        manifest: List[Dict[str, Any]],
        fetch_document: Callable[[Dict[str, Any]], Awaitable[tuple[bytes, str, str]]],
        case_id: int,
        automatic: bool,
        *,
        gzac: bool = False,
    ) -> Dict[str, Any]:
        message_id = int(document["message_id"])
        parent_kind = "gzac_delivery" if gzac else "url"
        child_kind = "gzac_delivery_item" if gzac else "delivery_item"
        assignments: List[tuple[int, Dict[str, Any]]] = []
        parent_status = _norm(document.get("status"))
        parent_name = Path(
            _norm(document.get("final_filename") or document.get("original_filename"))
        ).stem
        parent_match = next(
            (
                index for index, item in enumerate(manifest)
                if parent_name and Path(item["filename"]).stem == parent_name
            ),
            -1,
        )
        stamp = _now()
        with self.get_db() as conn:
            for index, item in enumerate(manifest):
                use_parent = (
                    document.get("source_kind") == child_kind
                    or (
                        document.get("source_kind") == parent_kind
                        and (
                            (parent_status != "archived" and index == 0)
                            or (parent_status == "archived" and index == parent_match)
                        )
                    )
                )
                if use_parent:
                    item_id = int(document["id"])
                else:
                    conn.execute(
                        """INSERT OR IGNORE INTO case_manager_message_documents
                           (message_id,source_kind,source_url,source_path,original_filename,status,created_at,updated_at)
                           VALUES (?,?,?,?,?,'discovered',?,?)""",
                        (
                            message_id,
                            child_kind,
                            document["source_url"],
                            item["key"],
                            item["filename"][:240],
                            stamp,
                            stamp,
                        ),
                    )
                    child = conn.execute(
                        """SELECT id FROM case_manager_message_documents
                           WHERE message_id=? AND source_kind=?
                             AND source_url=? AND source_path=?""",
                        (message_id, child_kind, document["source_url"], item["key"]),
                    ).fetchone()
                    if not child:
                        continue
                    item_id = int(child["id"])
                assignments.append((item_id, item))
            conn.commit()

        self.progress.report(total_files=len(assignments))
        successes = 0
        failures: List[str] = []
        for item_id, item in assignments:
            self.progress.begin_file(item["filename"])
            with self.get_db() as conn:
                current = conn.execute(
                    "SELECT status FROM case_manager_message_documents WHERE id=?",
                    (item_id,),
                ).fetchone()
                if current and current["status"] == "archived":
                    successes += 1
                    self.progress.complete_file()
                    continue
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='downloading',attempts=attempts+1,original_filename=?,
                           last_error='',updated_at=? WHERE id=?""",
                    (item["filename"][:240], _now(), item_id),
                )
                conn.commit()
            try:
                content, fetched_name, content_type = await fetch_document(item)
                self.progress.report(phase="saving", received_bytes=len(content))
                filename = item["filename"] or fetched_name
                valid, detected = _valid_document(content, filename, content_type)
                if not valid:
                    raise HTTPException(status_code=400, detail="下载内容不是可识别的仲裁文书" if gzac else "下载内容不是可识别的法院文书")
                self.store_download(
                    document, item_id, case_id, content, filename, content_type, detected,
                    automatic=automatic,
                )
                successes += 1
                self.progress.complete_file()
            except Exception as exc:
                self.progress.complete_file(failed=True)
                detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                failures.append(f"{item['filename']}：{detail}")
                self.progress.report(error=failures[0][:1000])
                with self.get_db() as conn:
                    conn.execute(
                        """UPDATE case_manager_message_documents
                           SET status='failed',last_error=?,updated_at=? WHERE id=?""",
                        (str(detail)[:1000], _now(), item_id),
                    )
                    conn.commit()
        if not successes:
            raise HTTPException(
                status_code=502,
                detail=failures[0] if failures else ("广州仲裁委送达材料下载失败" if gzac else "法院送达链接中的文书下载失败"),
            )
        return next(
            item for item in self.document_rows(message_id)
            if int(item["id"]) == int(document["id"])
        )

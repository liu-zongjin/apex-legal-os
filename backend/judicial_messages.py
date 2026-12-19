from __future__ import annotations

import asyncio
import base64
from calendar import monthrange
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import platform
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import traceback
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import httpx
from fastapi import File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import ai_config
from .ai_client import api_config, call_ai_with_fallback, model_available
from .ai_config import ALLOWED_MODELS, DEFAULT_AI_MODEL, effective_purpose_model
from .case_automation import case_folder_lock
from .apple_messages_store import (
    _apple_date,
    _attributed_text,
    _best_message_body,
    _message_attachments_by_rowid,
    _message_bodies_by_rowid,
    _message_rows,
    full_disk_access_target,
)
from .judicial_download_progress import JudicialDownloadProgress
from .judicial_preservation import is_preservation_delivery, preservation_suggestion
from .judicial_preservation_writes import (
    checked_sources, confirmed_records, has_docket_conflict, preservation_links, preservation_target,
    source_path, verify_original,
)
from .matter_local_links import local as require_local_matter_request
from .judicial_delivery_parsing import (
    GZAC_API_ORIGIN,
    GZAC_SEARCH_HOSTS,
    document_opening_text,
    _court_delivery_params,
    _document_case_numbers,
    _gdems_delivery_id,
    _gdems_document_manifest,
    _gzac_delivery_params,
    _gzac_sms_ref_id,
    _gzac_sms_search_id,
    _html_download_candidates,
    _infer_document_type,
    _is_court_payment_page,
    _is_court_platform_homepage,
    _is_gdems_identity_page,
    _is_gzac_search_url,
    _valid_document,
    judgment_stage,
)
from .judicial_automation import automation_enabled, delivery_archive_filter, record_delivery_notice, record_hearing_notice
from .case_manager_values import parse_date
from .legal_deadlines import civil_judgment_appeal_deadline
from .judicial_sms_parsing import (
    CATEGORY_RULES,
    _datetime_candidates,
    _norm,
    classify_text,
    extract_case_numbers,
    extract_document_urls,
    extract_fields,
    extract_institution,
    has_original_hearing_time,
    is_bankruptcy_meeting_notice,
    is_verification_code_text,
    judicial_text_score,
    normalize_case_no,
)
from .platform_capabilities import source_chromium_install_hint


MESSAGE_DB = Path.home() / "Library" / "Messages" / "chat.db"

async def _verify_court_phones(client, endpoint, params, phones):
    suffixes = list(dict.fromkeys(p[-4:] for p in phones[:3] if re.fullmatch(r'1\d{10}', p)))
    if not suffixes:
        raise HTTPException(status_code=400, detail='请先在司法短信设置中填写收件手机号')
    for index, suffix in enumerate(suffixes):
        if index:
            await asyncio.sleep(3)
        response = await client.post(endpoint, json={**params, 'jylx': 'sjhm', 'jyz': suffix})
        response.raise_for_status()
        result = response.json()
        if result.get('code') == 200:
            return
        message = _norm(result.get('msg') or result.get('message'))
        if any(s in message for s in ('频繁', '次数', '限制', '稍后', '锁定')) or not any(s in message for s in ('核验失败', '信息错误', '验证失败')):
            raise HTTPException(status_code=502, detail='法院核验服务暂不可用，请稍后重试')
    raise HTTPException(status_code=400, detail='所有预置收件手机号均未通过核验，请检查司法短信设置')

MESSAGE_ATTACHMENT_DIR = Path.home() / "Library" / "Messages" / "Attachments"
JUDICIAL_STAGING_DIR = Path(
    os.environ.get("LEGAL_KB_DATA_DIR", str(Path(__file__).resolve().parent))
) / "judicial_downloads"
# Documents are still buffered in memory during validation and archiving.
# Allow large scanned evidence bundles while keeping a finite resource bound.
MAX_DOCUMENT_MB = 500
MAX_DOCUMENT_BYTES = MAX_DOCUMENT_MB * 1024 * 1024
PROMPT_VERSION = "judicial-sms-v1"
IRRELEVANT_DISPOSITION = "irrelevant-v4"
REPLAYABLE_IRRELEVANT_DISPOSITIONS = ("irrelevant", "irrelevant-v2", "irrelevant-v3")
CATEGORIES = [
    "开庭/庭询/听证",
    "材料或电子送达",
    "立案/受理/平台状态",
    "举证/答辩/补正期限",
    "裁判文书送达",
    "上诉/异议/复议期限",
    "调解/谈话/询问",
    "缴费/退费",
    "保全/执行",
    "变更/取消",
    "其他重要通知",
]
STATUS_LABELS = {
    "pending": "待分类",
    "suggested": "建议确认",
    "confirmed": "已归类/关联",
    "auto_written": "自动归入",
    "ignored": "已忽略",
}


def _browser_executable() -> str:
    """Prefer an installed system browser over Playwright's bundled Chromium."""
    configured = os.environ.get("LEGAL_KB_BROWSER_EXECUTABLE", "").strip()
    candidates = [
        configured,
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        str(Path.home() / "Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ]
    return next((item for item in candidates if item and Path(item).is_file()), "")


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

def _now() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _gzac_document_params(document: Dict[str, Any]) -> Dict[str, str]:
    """Read the normalized GZAC credentials stored on a document task."""
    values = _loads(document.get("source_path"), {})
    if not isinstance(values, dict):
        return {}
    year = _norm(values.get("case_year"))
    case_no = _norm(values.get("case_no"))
    code = _norm(values.get("query_code")).lower()
    if not re.fullmatch(r"20\d{2}", year) or not re.fullmatch(r"\d{1,6}", case_no):
        return {}
    if not re.fullmatch(r"[a-z0-9]{4,6}", code):
        return {}
    return {"case_year": year, "case_no": case_no, "query_code": code}


def _gzac_delivery_item_key(document: Dict[str, Any]) -> str:
    values = _loads(document.get("source_path"), {})
    return _norm(values.get("key"))[:500] if isinstance(values, dict) else ""


def _validate_public_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(status_code=400, detail="仅允许下载公开的 HTTP/HTTPS 链接")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"}:
        raise HTTPException(status_code=400, detail="不允许访问本机或内网链接")
    try:
        addresses = {
            item[4][0] for item in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        }
    except socket.gaierror as exc:
        raise HTTPException(status_code=502, detail=f"无法解析下载地址：{host}") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
        if (
            ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified
        ):
            raise HTTPException(status_code=400, detail="不允许访问本机或内网链接")


def _safe_attachment_path(path_text: str) -> Path:
    path = Path(path_text.replace("~", str(Path.home()), 1)).expanduser().resolve()
    try:
        path.relative_to(MESSAGE_ATTACHMENT_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="短信附件路径不在信息附件目录内") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="短信附件尚未同步到本机")
    return path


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


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(value: Any, fallback: Any) -> Any:
    try:
        return json.loads(value or "")
    except (TypeError, ValueError, json.JSONDecodeError):
        return fallback


AUTO_FIRST_JUDGMENT_APPEAL_NOTE = "由一审判决送达时间自动生成"
AUTO_FIRST_JUDGMENT_HOLIDAY_NOTE = f"{AUTO_FIRST_JUDGMENT_APPEAL_NOTE}。待核休假安排。"
_SMS_NOTE_PREFIX = "来源：司法短信。"
_LEGACY_SMS_PENDING_NOTES = {
    "first": _SMS_NOTE_PREFIX + "按短信收到日暂估一审上诉期限（15天），请核实实际送达日期。",
    "second": _SMS_NOTE_PREFIX + "按短信收到日暂估再审申请期限（6个月），请核实二审判决生效日期。",
}
_LEGACY_SMS_RECORDED_NOTES = {
    "first": _SMS_NOTE_PREFIX + "按案件已登记的一审判决送达日期计算上诉期限（15天）。",
    "second": _SMS_NOTE_PREFIX + "按案件已登记的二审判决生效日期计算再审申请期限（6个月）。",
}
_SMS_PENDING_NOTE = _SMS_NOTE_PREFIX + "待核送达日。请对照一张网送达记录和短信收到时间，核实后登记。"
_SMS_HOLIDAY_NOTE = _SMS_NOTE_PREFIX + "待核休假安排。请根据公布的放假调休安排核对上诉期届满日。"


def judgment_deadline_date(start: dt.date, stage: str) -> Optional[dt.date]:
    if stage == "first":
        return civil_judgment_appeal_deadline(start)
    years, month = divmod(start.month - 1 + 6, 12)
    year = start.year + years
    month += 1
    return dt.date(year, month, min(start.day, monthrange(year, month)[1]))


def judgment_deadline_note(stage: str, recorded: bool, *, holiday_unconfirmed: bool = False) -> str:
    if not recorded:
        return _SMS_PENDING_NOTE
    if holiday_unconfirmed:
        return _SMS_HOLIDAY_NOTE
    if stage == "first":
        return _SMS_NOTE_PREFIX + "按案件已登记的一审判决送达日计算上诉期限（15天，末日遇休假日顺延）。"
    return _SMS_NOTE_PREFIX + "按案件已登记的二审判决送达日生成六个月再审审查提醒。"


def judgment_deadline_fields(stage: str, *, recorded_start: Optional[dt.date], received_at: Any = None) -> Dict[str, Any]:
    start = recorded_start or parse_date(received_at)
    deadline = judgment_deadline_date(recorded_start, stage) if recorded_start else None
    period_days = None
    if deadline:
        period_days = 15 if stage == "first" else (deadline - recorded_start).days
    return {
        "start_at": start.isoformat() if start else "",
        "period_days": period_days,
        "deadline_at": deadline.isoformat() if deadline else "",
        "notes": judgment_deadline_note(stage, bool(recorded_start), holiday_unconfirmed=bool(recorded_start and not deadline)),
    }


def legacy_judgment_deadline_matches(item: Dict[str, Any], stage: str) -> bool:
    start = parse_date(item.get("start_at"))
    deadline = parse_date(item.get("deadline_at"))
    if not start or not deadline:
        return False
    elapsed = (deadline - start).days
    if item.get("period_days") != elapsed:
        return False
    if stage == "first":
        return elapsed == 15
    return elapsed > 0 and deadline == judgment_deadline_date(start, stage)


def is_generated_judgment_reminder(item: Dict[str, Any], stage: str) -> bool:
    note = item.get("notes")
    if note in {_SMS_PENDING_NOTE, _SMS_HOLIDAY_NOTE}:
        return not item.get("deadline_at")
    if note == judgment_deadline_note(stage, True):
        return True
    if note == _LEGACY_SMS_PENDING_NOTES[stage] and item.get("updated_at") != item.get("created_at"):
        return False
    return note in {_LEGACY_SMS_PENDING_NOTES[stage], _LEGACY_SMS_RECORDED_NOTES[stage]} and legacy_judgment_deadline_matches(item, stage)


def judgment_reminder_status(item: Dict[str, Any]) -> str:
    if item.get("deadline_at"):
        return ""
    if item.get("notes") == _SMS_PENDING_NOTE:
        return "待核送达日"
    if item.get("notes") in {_SMS_HOLIDAY_NOTE, AUTO_FIRST_JUDGMENT_HOLIDAY_NOTE}:
        return "待核休假安排"
    return ""


def judgment_deadline_key(case_id: int, stage: str, case_no: str) -> str:
    return hashlib.sha256(f"judicial-judgment|{case_id}|{stage}|{normalize_case_no(case_no)}".encode()).hexdigest()


def repair_legacy_judgment_reminders(conn: sqlite3.Connection) -> None:
    tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('case_manager_appeals','case_manager_audit_logs')"
    )}
    if "case_manager_appeals" not in tables:
        return
    audit_guard = ""
    if "case_manager_audit_logs" in tables:
        audit_guard = """AND NOT EXISTS (
            SELECT 1 FROM case_manager_audit_logs l
            WHERE l.case_id=a.case_id AND l.entity_type='appeal' AND l.entity_id=a.id
        )"""
    cursor = conn.execute(
        f"""SELECT a.id,a.case_id,a.appeal_type,a.case_no,a.court,a.start_at,a.period_days,
                   a.deadline_at,a.notes,a.source_key,a.created_at,a.updated_at
            FROM case_manager_appeals a WHERE a.notes IN (?,?,?,?) {audit_guard}""",
        (*_LEGACY_SMS_PENDING_NOTES.values(), _LEGACY_SMS_RECORDED_NOTES["first"], AUTO_FIRST_JUDGMENT_APPEAL_NOTE),
    )
    columns = [column[0] for column in cursor.description]
    for row in cursor.fetchall():
        item = dict(zip(columns, row))
        stage = {"上诉": "first", "再审审查": "second"}.get(item["appeal_type"])
        if not stage or not legacy_judgment_deadline_matches(item, stage):
            continue
        note = item["notes"]
        start = parse_date(item["start_at"])
        if note == AUTO_FIRST_JUDGMENT_APPEAL_NOTE:
            raw_key = f'first_judgment_appeal|{item["case_id"]}|{_norm(item["case_no"])}|{_norm(item["court"])}'
            if stage != "first" or item["source_key"] != hashlib.sha256(raw_key.encode()).hexdigest():
                continue
            deadline = judgment_deadline_date(start, stage)
            fields = {
                "period_days": 15 if deadline else None,
                "deadline_at": deadline.isoformat() if deadline else "",
                "notes": AUTO_FIRST_JUDGMENT_APPEAL_NOTE if deadline else AUTO_FIRST_JUDGMENT_HOLIDAY_NOTE,
            }
            if all(item[key] == value for key, value in fields.items()):
                continue
        else:
            if item["source_key"] != judgment_deadline_key(item["case_id"], stage, item["case_no"]):
                continue
            if not is_generated_judgment_reminder(item, stage):
                continue
            recorded = note == _LEGACY_SMS_RECORDED_NOTES[stage]
            fields = judgment_deadline_fields(stage, recorded_start=start if recorded else None, received_at=start)
        conn.execute(
            """UPDATE case_manager_appeals SET period_days=?,deadline_at=?,notes=?,updated_at=? WHERE id=?""",
            (fields["period_days"], fields["deadline_at"], fields["notes"], _now(), item["id"]),
        )


def _ensure_schema(get_db: Callable[[], Any]) -> None:
    stamp = _now()
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS case_manager_message_settings (
                id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 1,
                poll_interval_seconds INTEGER NOT NULL DEFAULT 300,
                backfill_days INTEGER NOT NULL DEFAULT 90, ai_enabled INTEGER NOT NULL DEFAULT 1,
                ai_model TEXT NOT NULL DEFAULT '', hmac_secret TEXT NOT NULL DEFAULT '',
                last_source_rowid INTEGER NOT NULL DEFAULT 0, initial_scan_completed INTEGER NOT NULL DEFAULT 0,
                last_scan_started_at TEXT DEFAULT '', last_scan_completed_at TEXT DEFAULT '',
                last_success_at TEXT DEFAULT '', last_error TEXT DEFAULT '', last_db_mtime TEXT DEFAULT '',
                last_message_at TEXT DEFAULT '', recipient_phones_json TEXT DEFAULT '[]', updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS case_manager_judicial_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT, source_guid TEXT DEFAULT '', source_rowid INTEGER DEFAULT 0,
                fingerprint TEXT NOT NULL UNIQUE, sender TEXT DEFAULT '', service TEXT DEFAULT '',
                received_at TEXT NOT NULL, raw_body TEXT DEFAULT '', institution TEXT DEFAULT '',
                category TEXT DEFAULT '', extracted_json TEXT DEFAULT '{}', analysis_json TEXT DEFAULT '{}',
                candidate_cases_json TEXT DEFAULT '[]', suggested_case_id INTEGER,
                matched_case_id INTEGER, case_numbers_json TEXT DEFAULT '[]', workflow_status TEXT NOT NULL DEFAULT 'pending',
                decision_mode TEXT DEFAULT '', relevance_score INTEGER DEFAULT 0, category_confidence INTEGER DEFAULT 0,
                case_confidence INTEGER DEFAULT 0, ai_model TEXT DEFAULT '', prompt_version TEXT DEFAULT '',
                analysis_error TEXT DEFAULT '', analyzed_at TEXT DEFAULT '', confirmed_at TEXT DEFAULT '',
                imported_scan_run_id INTEGER DEFAULT 0, is_new INTEGER NOT NULL DEFAULT 0,
                is_deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT DEFAULT '',
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                FOREIGN KEY(suggested_case_id) REFERENCES case_manager_cases(id) ON DELETE SET NULL,
                FOREIGN KEY(matched_case_id) REFERENCES case_manager_cases(id) ON DELETE SET NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_case_manager_jm_guid ON case_manager_judicial_messages(source_guid) WHERE source_guid<>'';
            CREATE INDEX IF NOT EXISTS idx_case_manager_jm_status_time ON case_manager_judicial_messages(workflow_status,received_at DESC);
            CREATE INDEX IF NOT EXISTS idx_case_manager_jm_case ON case_manager_judicial_messages(matched_case_id,suggested_case_id);
            CREATE TABLE IF NOT EXISTS case_manager_message_fingerprints (
                fingerprint TEXT PRIMARY KEY, source_guid TEXT DEFAULT '', source_rowid INTEGER DEFAULT 0,
                received_at TEXT DEFAULT '', disposition TEXT NOT NULL DEFAULT 'irrelevant', created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS case_manager_trusted_senders (
                sender TEXT PRIMARY KEY, institution TEXT DEFAULT '', verified INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS case_manager_message_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER NOT NULL, case_id INTEGER NOT NULL,
                target_type TEXT NOT NULL, target_id INTEGER NOT NULL, creation_mode TEXT NOT NULL,
                target_created_at TEXT NOT NULL, created_at TEXT NOT NULL,
                UNIQUE(message_id,target_type),
                FOREIGN KEY(message_id) REFERENCES case_manager_judicial_messages(id) ON DELETE CASCADE,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_case_manager_message_links_target ON case_manager_message_links(target_type,target_id);
            CREATE TABLE IF NOT EXISTS case_manager_message_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL,
                source_kind TEXT NOT NULL DEFAULT 'url',
                source_url TEXT DEFAULT '',
                source_path TEXT DEFAULT '',
                original_filename TEXT DEFAULT '',
                mime_type TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'discovered',
                case_id INTEGER,
                staging_path TEXT DEFAULT '',
                file_id INTEGER,
                final_filename TEXT DEFAULT '',
                sha256 TEXT DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(message_id,source_kind,source_url,source_path),
                FOREIGN KEY(message_id) REFERENCES case_manager_judicial_messages(id) ON DELETE CASCADE,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE SET NULL,
                FOREIGN KEY(file_id) REFERENCES case_manager_files(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_case_manager_message_documents
                ON case_manager_message_documents(message_id,status,created_at);
            CREATE TABLE IF NOT EXISTS case_manager_message_scan_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL, completed_at TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'running', scanned_count INTEGER DEFAULT 0, candidate_count INTEGER DEFAULT 0,
                auto_written_count INTEGER DEFAULT 0, error TEXT DEFAULT ''
            );
            """
        )
        message_columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_judicial_messages)").fetchall()}
        added_is_new = "is_new" not in message_columns
        migrations = (
            ("imported_scan_run_id", "INTEGER DEFAULT 0"),
            ("is_new", "INTEGER NOT NULL DEFAULT 0"),
            ("is_deleted", "INTEGER NOT NULL DEFAULT 0"),
            ("deleted_at", "TEXT DEFAULT ''"),
        )
        for column, definition in migrations:
            if column not in message_columns:
                conn.execute(f"ALTER TABLE case_manager_judicial_messages ADD COLUMN {column} {definition}")
        settings_columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_message_settings)").fetchall()}
        if "recipient_phones_json" not in settings_columns:
            conn.execute(
                "ALTER TABLE case_manager_message_settings ADD COLUMN recipient_phones_json TEXT DEFAULT '[]'"
            )
        if "court_phone_suffix" not in settings_columns:
            conn.execute("ALTER TABLE case_manager_message_settings ADD COLUMN court_phone_suffix TEXT DEFAULT ''")
        conn.execute("CREATE TABLE IF NOT EXISTS judicial_court_verified (link_hash TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE IF NOT EXISTS judicial_court_receipts (link_hash TEXT PRIMARY KEY, status TEXT NOT NULL, updated_at TEXT NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_case_manager_jm_new ON case_manager_judicial_messages(is_deleted,is_new,created_at DESC)")
        # On the first upgrade, preserve the most recent non-empty scan as the
        # visible “new messages” batch instead of making every historical row new.
        if added_is_new:
            latest_import = conn.execute(
                """SELECT id,started_at,completed_at FROM case_manager_message_scan_runs
                   WHERE status='completed' AND candidate_count>0
                   ORDER BY id DESC LIMIT 1"""
            ).fetchone()
            if latest_import:
                conn.execute(
                    """UPDATE case_manager_judicial_messages
                       SET is_new=1,imported_scan_run_id=?
                       WHERE created_at>=? AND created_at<=? AND COALESCE(is_deleted,0)=0""",
                    (latest_import["id"], latest_import["started_at"], latest_import["completed_at"]),
                )
        # Use the column's empty default for new installs. Never refill a saved list at startup.
        row = conn.execute("SELECT id FROM case_manager_message_settings WHERE id=1").fetchone()
        if not row:
            conn.execute(
                """INSERT INTO case_manager_message_settings
                   (id,enabled,poll_interval_seconds,backfill_days,ai_enabled,ai_model,hmac_secret,updated_at)
                   VALUES (1,1,300,90,1,?,?,?)""",
                (DEFAULT_AI_MODEL, secrets.token_hex(32), stamp),
            )
        conn.execute(
            """INSERT OR IGNORE INTO case_manager_trusted_senders(sender,institution,verified,created_at,updated_at)
               VALUES ('12368','人民法院',0,?,?)""", (stamp, stamp)
        )
        conn.commit()


def annotate_message_sources(get_db: Callable[[], Any], items: List[Dict[str, Any]], item_type: str = "") -> List[Dict[str, Any]]:
    if not items:
        return items
    keys = [(item_type or _norm(item.get("item_type")), int(item.get("id") or 0)) for item in items]
    keys = [(preservation_target(item_id) if kind == "preservation" else kind, item_id) for kind, item_id in keys]
    valid = [(kind, item_id) for kind, item_id in keys if kind and item_id]
    if not valid:
        return items
    try:
        rows = []
        with get_db() as conn:
            for start in range(0, len(valid), 300):
                batch = valid[start:start + 300]
                clauses = " OR ".join("(l.target_type=? AND l.target_id=?)" for _ in batch)
                args: List[Any] = []
                for kind, item_id in batch:
                    args.extend([kind, item_id])
                rows.extend(conn.execute(
                    f"""SELECT l.target_type,l.target_id,l.message_id,l.creation_mode,m.received_at
                         FROM case_manager_message_links l JOIN case_manager_judicial_messages m ON m.id=l.message_id
                         WHERE {clauses}""", args,
                ).fetchall())
        mapping = {(row["target_type"], int(row["target_id"])): dict(row) for row in rows}
        for item, key in zip(items, keys):
            source = mapping.get(key)
            if source:
                item["source_message_id"] = source["message_id"]
                item["message_created_mode"] = source["creation_mode"]
                item["message_source_received_at"] = source["received_at"]
        return items
    except sqlite3.OperationalError:
        return items


def _sms_model_policy(current: str) -> Dict[str, Any]:
    """List selectable models without exposing credentials or losing a saved, hidden preference."""
    prefs = ai_config.load_ai_prefs()
    selected = (prefs.get("purpose_models") or {}).get("judicial_messages", "")
    hidden = set(prefs.get("hidden_models", []))
    default = ai_config.effective_default_model()
    groups = []
    configured = default_configured = False
    for provider in ai_config.ASK_MODEL_CATALOG:
        models = provider["models"]
        if not models:
            continue
        # One credential lookup per provider, including user-defined APIs.
        try:
            url, key, _ = api_config(models[0][0])
        except ValueError:  # A custom API may have just been removed.
            continue
        if not url or not key:
            continue
        if any(value == current for value, _ in models):
            configured = True
        if any(value == default for value, _ in models):
            default_configured = True
        visible = [{"value": value, "label": label} for value, label in models
                   if value not in hidden and value in ALLOWED_MODELS]
        if visible:
            groups.append({"provider": provider["id"], "name": provider["name"],
                           "label": provider["group"], "models": visible})
    return {
        "selected": selected, "default_model": default, "default_label": ai_config.ask_model_label(default),
        "default_configured": default_configured, "default_hidden": default in hidden,
        "current_label": ai_config.ask_model_label(current), "configured": configured, "hidden": current in hidden,
        "groups": groups,
    }


def register_judicial_message_routes(
    app: Any,
    get_db: Callable[[], Any],
    callbacks: Dict[str, Callable[..., Any]],
) -> None:
    _ensure_schema(get_db)
    JUDICIAL_STAGING_DIR.mkdir(parents=True, exist_ok=True)
    scheduler: Dict[str, Any] = {"task": None, "scan_lock": None}
    # Short-lived in-memory sessions for recipient verification. Phone
    # numbers, captcha answers, and SMS codes are never written to disk.
    delivery_verifications: Dict[int, Dict[str, Any]] = {}
    active_document_downloads: set[tuple[int, str]] = set()

    download_progress = JudicialDownloadProgress(
        callbacks.get("download_center_start"), callbacks.get("download_center_progress"),
    )

    def verification_session(document_id: int) -> Dict[str, Any]:
        session = delivery_verifications.get(document_id)
        if not session or session.get("expires_at", 0) < dt.datetime.now().timestamp():
            delivery_verifications.pop(document_id, None)
            raise HTTPException(status_code=410, detail="验证会话已过期，请重新获取图形验证码")
        return session

    def verification_document(message_id: int, document_id: int) -> Dict[str, Any]:
        with get_db() as conn:
            row = conn.execute(
                """SELECT d.*,m.matched_case_id,m.suggested_case_id,m.case_numbers_json
                   FROM case_manager_message_documents d
                   JOIN case_manager_judicial_messages m ON m.id=d.message_id
                   WHERE d.id=? AND d.message_id=?""",
                (document_id, message_id),
            ).fetchone()
        if not row or not _gdems_delivery_id(row["source_url"] or ""):
            raise HTTPException(status_code=404, detail="这不是可内嵌验证的电子送达链接")
        return dict(row)

    async def gdems_request(
        session: Dict[str, Any], method: str, url: str, **kwargs: Any
    ) -> httpx.Response:
        _validate_public_url(url)
        client: httpx.AsyncClient = session["client"]
        try:
            response = await client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="电子送达平台暂时无法访问") from exc
        return response

    async def close_verification(document_id: int) -> None:
        session = delivery_verifications.pop(document_id, None)
        if session:
            await session["client"].aclose()

    def gdems_client(source_url: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(45.0, connect=15.0),
            follow_redirects=True,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
                ),
                "Referer": source_url,
            },
        )

    def response_filename(response: httpx.Response, fallback: str = "法院文书") -> str:
        disposition = response.headers.get("content-disposition") or ""
        match = re.search(r"filename\\*?=(?:UTF-8''|[\"']?)([^\"';]+)", disposition, re.I)
        if match:
            return urllib.parse.unquote(match.group(1))
        return Path(urllib.parse.urlparse(str(response.url)).path).name or fallback

    async def collect_gdems_browser_downloads(session: Dict[str, Any]) -> List[tuple[bytes, str, str, str]]:
        """Use the verified cookies in a headless browser and collect files from UI actions/XHR."""
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return []
        collected: List[tuple[bytes, str, str, str]] = []
        seen: set[str] = set()
        diagnostics: List[str] = []

        def add(content: bytes, filename: str, content_type: str, url: str) -> None:
            if len(content) > MAX_DOCUMENT_BYTES:
                return
            valid, detected = _valid_document(content, filename, content_type)
            if not valid:
                return
            digest = hashlib.sha256(content).hexdigest()
            if digest in seen:
                return
            seen.add(digest)
            if Path(filename).suffix.lower() != detected:
                filename = f"{Path(filename).stem or '法院文书'}{detected}"
            collected.append((content, filename, content_type, url))

        try:
            async with async_playwright() as playwright:
                options: Dict[str, Any] = {"headless": True}
                executable = _browser_executable()
                if executable:
                    options["executable_path"] = executable
                diagnostics.append(f"browser executable={executable or 'bundled'}")
                browser = await playwright.chromium.launch(**options)
                try:
                    context = await browser.new_context(accept_downloads=True)
                    cookies = []
                    for cookie in session["client"].cookies.jar:
                        cookies.append({
                            "name": cookie.name,
                            "value": cookie.value,
                            "domain": cookie.domain or "sd.gdems.com",
                            "path": cookie.path or "/",
                            "secure": bool(cookie.secure),
                        })
                    diagnostics.append(f"cookies {[(item['name'], item['domain'], item['path']) for item in cookies]}")
                    if cookies:
                        await context.add_cookies(cookies)
                    pending: List[asyncio.Task[Any]] = []

                    async def proxy_gdems(route: Any, request: Any) -> None:
                        """Run delivery-page traffic through the verified HTTP session.

                        The gateway closes connections from headless Chrome, but
                        accepts the same requests from httpx. Keeping the DOM in
                        Chromium while proxying its network calls preserves the
                        site's JavaScript-generated download requests.
                        """
                        try:
                            method = request.method.upper()
                            request_headers = {
                                key: value for key, value in request.headers.items()
                                if key.lower() not in {
                                    "host", "content-length", "cookie", "accept-encoding",
                                    "connection", "sec-fetch-dest", "sec-fetch-mode",
                                    "sec-fetch-site", "sec-ch-ua", "sec-ch-ua-mobile",
                                    "sec-ch-ua-platform",
                                }
                            }
                            body = request.post_data_buffer if method not in {"GET", "HEAD"} else None
                            response = await gdems_request(
                                session,
                                method,
                                request.url,
                                headers=request_headers,
                                content=body,
                            )
                            response_headers = {
                                key: value for key, value in response.headers.items()
                                if key.lower() not in {
                                    "content-encoding", "content-length", "transfer-encoding",
                                    "connection", "set-cookie",
                                }
                            }
                            diagnostics.append(
                                f"proxy {method} {response.status_code} "
                                f"{response.headers.get('content-type','')[:50]} "
                                f"{len(response.content)} {request.url[:300]}"
                            )
                            await route.fulfill(
                                status=response.status_code,
                                headers=response_headers,
                                body=response.content,
                            )
                        except Exception as exc:
                            diagnostics.append(f"proxy-error {request.method} {request.url[:250]} {exc}")
                            await route.abort("failed")

                    await context.route("https://sd.gdems.com/**", proxy_gdems)

                    async def capture_response(response: Any) -> None:
                        try:
                            parsed_url = urllib.parse.urlparse(response.url)
                            if parsed_url.hostname != "sd.gdems.com":
                                return
                            content_type = response.headers.get("content-type", "")
                            disposition = response.headers.get("content-disposition", "")
                            resource_type = response.request.resource_type
                            interesting = (
                                resource_type in {"document", "xhr", "fetch"}
                                or bool(disposition)
                                or any(value in content_type.lower() for value in ("pdf", "word", "image/", "octet-stream", "zip"))
                            )
                            if not interesting:
                                return
                            content = await response.body()
                            diagnostics.append(
                                f"{response.status} {response.request.method} {resource_type} "
                                f"{content_type[:50]} {len(content)} {response.url[:300]}"
                            )
                            match = re.search(r"filename\\*?=(?:UTF-8''|[\"']?)([^\"';]+)", disposition, re.I)
                            filename = urllib.parse.unquote(match.group(1)) if match else Path(parsed_url.path).name
                            add(content, filename or "法院文书", content_type, response.url)
                        except Exception as exc:
                            diagnostics.append(f"response-error {response.url[:200]} {exc}")

                    async def capture_download(download: Any) -> None:
                        try:
                            path = await download.path()
                            if path:
                                add(Path(path).read_bytes(), download.suggested_filename or "法院文书", "", download.url)
                        except Exception as exc:
                            diagnostics.append(f"download-error {exc}")

                    def on_response(response: Any) -> None:
                        pending.append(asyncio.create_task(capture_response(response)))

                    def on_download(download: Any) -> None:
                        pending.append(asyncio.create_task(capture_download(download)))

                    def attach_download_listener(target_page: Any) -> None:
                        target_page.on("download", on_download)

                    context.on("response", on_response)
                    context.on("page", attach_download_listener)
                    page = await context.new_page()
                    attach_download_listener(page)
                    try:
                        await page.goto(session["source_url"], wait_until="domcontentloaded", timeout=45_000)
                    except Exception as exc:
                        # Delivery pages commonly keep polling and may never
                        # reach a quiet lifecycle state. The DOM is still usable.
                        diagnostics.append(f"goto-warning {type(exc).__name__}: {exc}")
                    await page.wait_for_timeout(1_500)
                    diagnostics.append(f"page {page.url} title={await page.title()} frames={len(page.frames)}")
                    try:
                        diagnostics.append("body " + re.sub(r"\s+", " ", (await page.locator("body").inner_text())[:2000]))
                        elements = await page.locator("a,button,input,[onclick],[role=button]").evaluate_all(
                            "els => els.slice(0,200).map(e => ({tag:e.tagName,text:(e.innerText||e.value||e.title||e.alt||'').trim(),href:e.href||'',onclick:e.getAttribute('onclick')||''}))"
                        )
                        diagnostics.append("elements " + _json(elements)[:12000])
                    except Exception as exc:
                        diagnostics.append(f"dom-error {exc}")
                    # The authenticated site uses JavaScript handlers rather than
                    # ordinary hrefs. Click only document-oriented controls.
                    selectors = (
                        "a:has-text('下载')", "button:has-text('下载')", "input[value*='下载']",
                        "a:has-text('查看文书')", "button:has-text('查看文书')",
                        "a:has-text('预览')", "button:has-text('预览')",
                        "a:has-text('查看材料')", "button:has-text('查看材料')",
                        "[title*='下载']", "[aria-label*='下载']", "[onclick*='download' i]", "[onclick*='wj' i]",
                    )
                    for frame in page.frames:
                        for selector in selectors:
                            try:
                                locator = frame.locator(selector)
                                count = min(await locator.count(), 30)
                            except Exception as exc:
                                diagnostics.append(f"selector-error {selector} {exc}")
                                continue
                            for index in range(count):
                                try:
                                    diagnostics.append(f"click {selector} #{index}")
                                    await locator.nth(index).click(timeout=4_000)
                                    await page.wait_for_timeout(700)
                                except Exception as exc:
                                    diagnostics.append(f"click-error {selector} #{index} {exc}")
                                    continue
                    await page.wait_for_timeout(2_000)
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)
                finally:
                    await browser.close()
        except Exception as exc:
            diagnostics.append(f"collector-error {type(exc).__name__}: {exc}")
            diagnostics.append(traceback.format_exc()[-8000:])
        finally:
            session["download_diagnostics"] = diagnostics[-300:]
        return collected

    def document_rows(message_id: int) -> List[Dict[str, Any]]:
        with get_db() as conn:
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
        with get_db() as conn:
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
        message_id: int,
        body: str,
        attachments: Sequence[Dict[str, str]] | None = None,
    ) -> List[Dict[str, Any]]:
        stamp = _now()
        with get_db() as conn:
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
                    if download_progress.is_running(message_id, int(stale["id"])):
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
        return document_rows(message_id)

    def case_folder_available(case_id: int) -> bool:
        """Whether a matched case currently has a usable local folder binding."""
        if not case_id:
            return False
        getter = callbacks.get("get_folder_binding")
        if getter is None:
            return False
        try:
            binding = getter(int(case_id), required=False)
        except Exception:
            return False
        return bool(binding.get("available"))

    def stage_document(document_id: int, content: bytes, filename: str) -> str:
        suffix = Path(filename).suffix.lower() or ".bin"
        final_path = JUDICIAL_STAGING_DIR / f"{document_id}-{hashlib.sha256(content).hexdigest()[:16]}{suffix}"
        fd, temporary = tempfile.mkstemp(prefix=".judicial-", suffix=".tmp", dir=str(JUDICIAL_STAGING_DIR))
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
        document_id: int,
        case_id: int,
        content: bytes | None = None,
        filename: str = "",
        mime_type: str = "",
        *,
        automatic: bool = False,
        preservation_hash: str = "",
    ) -> Dict[str, Any]:
        with get_db() as conn:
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
            return next(item for item in document_rows(int(document["message_id"])) if item["id"] == document_id)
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
        stage, judgment_number = judgment_stage(opening_text, original, notice_numbers)
        digest = hashlib.sha256(content).hexdigest()
        if preservation_hash and digest != preservation_hash:
            raise HTTPException(409, "保全文书已变更，请刷新短信后重试")
        with get_db() as conn:
            duplicate = conn.execute(
                """SELECT * FROM case_manager_files
                   WHERE case_id=? AND category='court_document' AND sha256=?
                   ORDER BY id LIMIT 1""",
                (case_id, digest),
            ).fetchone()
            if duplicate and preservation_hash:
                # Do not discard an intact staged copy on a stale archive hit.
                candidate = {"status": "archived", "case_id": case_id, "file_id": duplicate["id"], "sha256": digest}
                verify_original(source_path(conn, candidate, JUDICIAL_STAGING_DIR), digest)
        if duplicate:
            file_item = dict(duplicate)
        else:
            output_name = _document_filename(
                document,
                original,
                detected,
                _infer_document_type(content, detected, original),
            )
            file_item = callbacks["store_case_file"](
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
        with get_db() as conn:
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
            callbacks["add_audit_log"](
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
                    hearing_links = add_archived_arbitration_hearing(conn, document, case_id, opening_text)
                count = conn.execute(
                    """SELECT COUNT(DISTINCT file_id) FROM case_manager_message_documents
                       WHERE message_id=? AND case_id=? AND status='archived'""",
                    (document["message_id"], case_id),
                ).fetchone()[0]
                record_delivery_notice(conn, source="judicial_sms", source_id=int(document["message_id"]),
                                       case_id=case_id, file_count=count)
            conn.commit()
        if appeal_id:
            sync_output_calendar("appeal", appeal_id)
        for item in hearing_links:
            if item["target_type"] == "hearing":
                sync_output_calendar("hearing", item["target_id"])
        staging_path = document.get("staging_path") or ""
        if staging_path:
            try:
                Path(staging_path).unlink(missing_ok=True)
            except OSError:
                pass
        return dict(next(item for item in document_rows(int(document["message_id"])) if item["id"] == document_id))

    def add_archived_arbitration_hearing(conn, document, case_id, text):
        message = conn.execute(
            "SELECT * FROM case_manager_judicial_messages WHERE id=? AND matched_case_id=? AND is_deleted=0",
            (document["message_id"], case_id),
        ).fetchone()
        if not message or not automation_enabled(conn, "sms_write"):
            return []
        fields = extract_fields(text, document.get("received_at") or "", allow_inferred_year=False)
        fields["institution"] = fields.get("institution") or document.get("institution") or ""
        if not is_future_arbitration_hearing(fields):
            return []
        numbers = set(fields.get("case_numbers") or [])
        saved_numbers = conn.execute("SELECT case_no FROM case_manager_case_numbers WHERE case_id=?", (case_id,)).fetchall()
        matched = numbers & {normalize_case_no(row["case_no"]) for row in saved_numbers}
        if len(matched) != 1:
            return []
        fields["case_no"] = matched.pop()
        if conn.execute("SELECT 1 FROM case_manager_message_links WHERE message_id=? AND target_type='hearing'", (document["message_id"],)).fetchone():
            return []
        return create_outputs(conn, dict(message), case_id, "开庭/庭询/听证", ["hearing", "ledger"], fields, "auto")

    def create_judgment_reminder(conn, document, case_id, stage, case_no, stamp, automatic):
        dates = conn.execute(
            """SELECT case_no,first_judgment_served_at,second_judgment_effective_at
               FROM case_manager_case_numbers WHERE case_id=?""", (case_id,),
        ).fetchall()
        field = "first_judgment_served_at" if stage == "first" else "second_judgment_effective_at"
        recorded = {
            date for row in dates if normalize_case_no(row["case_no"]) == case_no
            if (date := parse_date(row[field]))
        }
        fields = judgment_deadline_fields(
            stage,
            recorded_start=next(iter(recorded)) if len(recorded) == 1 else None,
            received_at=document.get("received_at"),
        )
        if not fields["start_at"]:
            return None
        case = conn.execute("SELECT title FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()
        appeal_type = "上诉" if stage == "first" else "再审审查"
        existing = conn.execute(
            "SELECT appeal_type,case_no FROM case_manager_appeals WHERE case_id=?", (case_id,),
        ).fetchall()
        aliases = {"上诉", "上诉期"} if stage == "first" else {"再审审查", "申请再审", "再审申请"}
        if any(item["appeal_type"] in aliases and normalize_case_no(item["case_no"]) == case_no for item in existing):
            return None
        key = judgment_deadline_key(case_id, stage, case_no)
        created = conn.execute(
            """INSERT INTO case_manager_appeals
               (case_id,title,appeal_type,start_at,period_days,deadline_at,case_no,court,notes,created_at,updated_at,source_key)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source_key) DO NOTHING""",
            (case_id, case["title"], appeal_type, fields["start_at"], fields["period_days"], fields["deadline_at"],
             case_no, document.get("institution") or "", fields["notes"], stamp, stamp, key),
        )
        if not created.rowcount:
            return None
        item_id = int(created.lastrowid)
        conn.execute(
            """INSERT OR IGNORE INTO case_manager_message_links
               (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at) VALUES (?,?,'appeal',?,?,?,?)""",
            (document["message_id"], case_id, item_id, "auto" if automatic else "manual", stamp, stamp),
        )
        return item_id

    def sync_output_calendar(kind: str, item_id: int) -> None:
        callback = callbacks.get("auto_sync_if_enabled")
        if callback:
            try:
                callback(kind, item_id, force=kind == "todo")
            except Exception as exc:
                print(f"[judicial-messages] calendar sync failed for {kind} {item_id}: {exc}")

    async def fetch_url_document(url: str) -> tuple[bytes, str, str]:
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
            return await stream_url_document(client, url)

    async def stream_url_document(client: httpx.AsyncClient, url: str) -> tuple[bytes, str, str]:
        current = url
        for _ in range(6):
            _validate_public_url(current)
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
                if declared > MAX_DOCUMENT_BYTES:
                    raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
                download_progress.report(total_bytes=declared, received_bytes=0)
                chunks: List[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_DOCUMENT_BYTES:
                        raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
                    chunks.append(chunk)
                    download_progress.report(received_bytes=total)
                return b"".join(chunks), response_filename(response), response.headers.get("content-type") or ""
        raise HTTPException(status_code=502, detail="下载地址重定向次数过多")

    async def court_delivery_manifest(url: str) -> List[Dict[str, str]]:
        """Resolve every file in a public court SMS delivery link without login."""
        params = _court_delivery_params(url)
        if not params:
            return []
        parsed = urllib.parse.urlparse(url)
        endpoint = urllib.parse.urlunparse((
            parsed.scheme,
            parsed.netloc,
            "/yzw/yzw-zxfw-sdfw/api/v1/sdfw/getWsListBySdbhNew",
            "",
            "",
            "",
        ))
        _validate_public_url(endpoint)
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(45.0, connect=15.0),
                follow_redirects=False,
                headers={
                    "User-Agent": "Mozilla/5.0 LegalKnowledgeBase/1.0",
                    "Origin": f"{parsed.scheme}://{parsed.netloc}",
                    "Referer": f"{parsed.scheme}://{parsed.netloc}/zxfw/",
                },
            ) as client:
                link_hash = hashlib.sha256(url.encode()).hexdigest()
                with get_db() as conn:
                    verified = conn.execute("SELECT 1 FROM judicial_court_verified WHERE link_hash=?", (link_hash,)).fetchone()
                    row = conn.execute("SELECT recipient_phones_json FROM case_manager_message_settings WHERE id=1").fetchone()
                    phones = _loads(row[0] or '[]', []) if row else []
                if not verified:
                    check_url = endpoint.replace('getWsListBySdbhNew', 'getSfhyKg')
                    state = await client.post(check_url, json=params)
                    state.raise_for_status()
                    status = state.json()
                    if status.get('code') != 200:
                        raise HTTPException(status_code=502, detail='法院身份核验状态读取失败')
                    if status.get('data') is True or status.get('data') == 'true':
                        await _verify_court_phones(client, endpoint.replace('getWsListBySdbhNew', 'checkSdryxx'), params, phones)
                        with get_db() as conn:
                            conn.execute('INSERT OR IGNORE INTO judicial_court_verified(link_hash) VALUES (?)', (link_hash,))
                            conn.commit()
                response = await client.post(endpoint, json=params)
                response.raise_for_status()
                payload = response.json()
                if isinstance(payload, dict) and payload.get('code') == 200 and isinstance(payload.get('data'), list) and payload['data']:
                    # The court's SMS page submits this after loading the list.
                    # Record uncertainty before sending: a timeout may still have
                    # changed the court's state.
                    with get_db() as conn:
                        previous = conn.execute('SELECT status FROM judicial_court_receipts WHERE link_hash=?', (link_hash,)).fetchone()
                        if not previous or previous['status'] != 'confirmed':
                            conn.execute('INSERT OR REPLACE INTO judicial_court_receipts VALUES (?,?,?)', (link_hash, 'unconfirmed', _now()))
                            conn.commit()
                    if not previous or previous['status'] != 'confirmed':
                        try:
                            receipt = await client.post(endpoint.replace('getWsListBySdbhNew', 'updateSdxxBySdzt'), json=params)
                            receipt.raise_for_status()
                            receipt_payload = receipt.json()
                            if isinstance(receipt_payload, dict) and receipt_payload.get('code') == 200:
                                with get_db() as conn:
                                    conn.execute('INSERT OR REPLACE INTO judicial_court_receipts VALUES (?,?,?)', (link_hash, 'confirmed', _now()))
                                    conn.commit()
                        except (httpx.HTTPError, ValueError):
                            pass
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status_code=502, detail="法院送达页文件清单读取失败") from exc
        if response.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"法院送达页文件清单读取失败（HTTP {response.status_code}）",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="法院送达页未返回有效文件清单") from exc
        if not isinstance(payload, dict) or payload.get("code") != 200 or not isinstance(payload.get("data"), list):
            raise HTTPException(
                status_code=502,
                detail=(_norm(payload.get("msg") or payload.get("message")) if isinstance(payload, dict) else "") or "法院送达页未返回文件清单",
            )
        items: List[Dict[str, str]] = []
        seen: set[str] = set()
        for index, raw in enumerate(payload["data"][:100]):
            if not isinstance(raw, dict):
                continue
            file_url = _norm(raw.get("wjlj"))
            if not file_url:
                continue
            _validate_public_url(file_url)
            extension = _norm(raw.get("c_wjgs")).lower().lstrip(".")
            stem = re.sub(r'[<>:"/\\|?*]', "_", _norm(raw.get("c_wsmc"))).strip(" ._")
            url_name = urllib.parse.unquote(Path(urllib.parse.urlparse(file_url).path).name)
            filename = f"{stem}.{extension}" if stem and extension else url_name or f"法院文书-{index + 1}"
            key = _norm(raw.get("c_wsbh")) or hashlib.sha256(
                urllib.parse.urlunsplit((*urllib.parse.urlsplit(file_url)[:3], "", "")).encode()
            ).hexdigest()
            if key in seen:
                continue
            seen.add(key)
            items.append({"key": key, "url": file_url, "filename": filename})
        if not items:
            raise HTTPException(status_code=404, detail="法院送达链接中没有可下载文书")
        return items

    async def gzac_delivery_manifest(
        document: Dict[str, Any], client: httpx.AsyncClient
    ) -> List[Dict[str, str]]:
        """Verify one GZAC SMS lookup and return its official attachment list.

        The first request establishes the website session.  The second request
        must use that same session; it returns the temporary file codes which
        the public delivery page normally renders after a user presses 查询.
        """
        params = _gzac_document_params(document)
        if not params:
            raise HTTPException(status_code=400, detail="广州仲裁委短信缺少可用的案件年份、编号或查询码")
        lookup_url = f"{GZAC_API_ORIGIN}/mod-openinterface/caseInfo/getSecretaryInfo"
        materials_url = f"{GZAC_API_ORIGIN}/mod-case/mod/delivery/getSmsAndEmailUrlData"
        _validate_public_url(lookup_url)
        _validate_public_url(materials_url)
        try:
            lookup_response = await client.post(
                lookup_url,
                json={
                    "collectNo": "",
                    "caseYear": params["case_year"],
                    "caseNo": params["case_no"],
                    "code": params["query_code"],
                },
            )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="广州仲裁委查询服务暂时无法访问") from exc
        if lookup_response.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"广州仲裁委查询验证失败（HTTP {lookup_response.status_code}）",
            )
        try:
            lookup_payload = lookup_response.json()
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="广州仲裁委查询服务未返回有效数据") from exc
        lookup_data = lookup_payload.get("data") if isinstance(lookup_payload, dict) else None
        delivery_cid = _norm(lookup_data.get("deliveryCid")) if isinstance(lookup_data, dict) else ""
        if not delivery_cid:
            detail = _norm(lookup_payload.get("message")) if isinstance(lookup_payload, dict) else ""
            raise HTTPException(status_code=404, detail=detail or "未查询到可下载的广州仲裁委送达材料")

        # The portal's own page posts the SMS link's ``s`` value as ``cid``
        # (and ``mc`` as ``refId``); without that matching call the materials
        # endpoint refuses to return the attachment list.  Fall back to the
        # verified lookup id for SMS variants that lack the ``s`` parameter.
        search_id = _gzac_sms_search_id(_norm(document.get("source_url")))
        cid_candidates: List[str] = []
        for candidate in (search_id, delivery_cid):
            if candidate and candidate not in cid_candidates:
                cid_candidates.append(candidate)
        ref_id = _gzac_sms_ref_id(_norm(document.get("source_url")))
        cid_for_urls = ""
        materials_error = ""
        for cid in cid_candidates:
            request_data: Dict[str, str] = {"cid": cid}
            if ref_id:
                request_data["refId"] = ref_id
            try:
                materials_response = await client.post(materials_url, json=request_data)
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail="广州仲裁委送达材料清单读取失败") from exc
            if materials_response.status_code != 200:
                materials_error = f"广州仲裁委送达材料清单读取失败（HTTP {materials_response.status_code}）"
                continue
            try:
                materials_payload = materials_response.json()
            except ValueError as exc:
                raise HTTPException(status_code=502, detail="广州仲裁委送达材料页未返回有效清单") from exc
            data = materials_payload.get("data") if isinstance(materials_payload, dict) else None
            result_file = data.get("resultFile") if isinstance(data, dict) else None
            raw_items = result_file.get("materialContent") if isinstance(result_file, dict) else None
            if isinstance(raw_items, str):
                raw_items = _loads(raw_items, [])
            if isinstance(raw_items, list) and raw_items:
                cid_for_urls = cid
                break
            materials_error = _norm(materials_payload.get("message")) or "广州仲裁委查询结果中没有可下载材料"
        if not cid_for_urls:
            raise HTTPException(status_code=404, detail=materials_error)
        delivery_id = cid_for_urls

        result: List[Dict[str, str]] = []
        seen: set[str] = set()
        for index, raw in enumerate(raw_items[:100]):
            if not isinstance(raw, dict):
                continue
            # The portal passes the entry's file code (or, on current data
            # exports, its file name) as ``fileCode`` when downloading.
            file_code = _norm(
                raw.get("fileCode") or raw.get("storageCode") or _norm(raw.get("name"))
            )[:500]
            if not file_code or file_code in seen:
                continue
            seen.add(file_code)
            name = re.sub(r'[<>:"/\\|?*]', "_", _norm(raw.get("name"))).strip(" ._")
            filename = name or f"广州仲裁委文书-{index + 1}"
            download_query = {"fileCode": file_code, "deliveryId": delivery_id}
            preflight_query = dict(download_query)
            if ref_id:
                download_query["deliveryMainCid"] = ref_id
                preflight_query["deliveryMainCid"] = ref_id
            result.append({
                "key": file_code,
                "filename": filename,
                "url": f"{GZAC_API_ORIGIN}/mod-case/mod/manageFile/downloadDeliveryAttr?{urllib.parse.urlencode(download_query)}",
                "preflight_url": f"{GZAC_API_ORIGIN}/mod-case/mod/manageFile/downloadDeliveryAttrBefore?{urllib.parse.urlencode(preflight_query)}",
            })
        if not result:
            raise HTTPException(status_code=404, detail="广州仲裁委查询结果中没有可下载材料")
        return result

    async def fetch_gzac_document(
        client: httpx.AsyncClient, preflight_url: str, download_url: str
    ) -> tuple[bytes, str, str]:
        """Pass the portal's public download-limit check, then stream one file."""
        _validate_public_url(preflight_url)
        try:
            preflight = await client.get(preflight_url)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="广州仲裁委文书下载校验失败") from exc
        if preflight.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"广州仲裁委文书下载校验失败（HTTP {preflight.status_code}）")
        try:
            allowed = preflight.json().get("data")
        except (ValueError, AttributeError) as exc:
            raise HTTPException(status_code=502, detail="广州仲裁委文书下载校验未返回有效结果") from exc
        if not allowed:
            raise HTTPException(status_code=429, detail="广州仲裁委提示该文书下载次数过多，请稍后重试")

        current = download_url
        for _ in range(6):
            _validate_public_url(current)
            try:
                async with client.stream("GET", current) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise HTTPException(status_code=502, detail="广州仲裁委文书下载重定向不完整")
                        current = urllib.parse.urljoin(current, location)
                        continue
                    if response.status_code >= 400:
                        raise HTTPException(status_code=502, detail=f"广州仲裁委文书下载失败（HTTP {response.status_code}）")
                    declared = int(response.headers.get("content-length") or 0)
                    if response.headers.get("content-encoding"):
                        declared = 0  # aiter_bytes reports decoded, not wire bytes.
                    if declared > MAX_DOCUMENT_BYTES:
                        raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
                    download_progress.report(total_bytes=declared, received_bytes=0)
                    chunks: List[bytes] = []
                    total = 0
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > MAX_DOCUMENT_BYTES:
                            raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
                        chunks.append(chunk)
                        download_progress.report(received_bytes=total)
                    disposition = response.headers.get("content-disposition") or ""
                    match = re.search(r"filename\\*?=(?:UTF-8''|[\"']?)([^\"';]+)", disposition, re.I)
                    filename = urllib.parse.unquote(match.group(1)) if match else Path(urllib.parse.urlparse(current).path).name
                    return b"".join(chunks), filename or "广州仲裁委文书", response.headers.get("content-type") or ""
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail="广州仲裁委文书下载失败") from exc
        raise HTTPException(status_code=502, detail="广州仲裁委文书下载重定向次数过多")

    async def process_court_delivery(
        document: Dict[str, Any],
        case_id: int = 0,
        automatic: bool = False,
    ) -> Dict[str, Any]:
        """Download, validate, and stage/archive every item in one delivery link."""
        manifest = await court_delivery_manifest(document["source_url"])
        target_key = _norm(document.get("source_path")) if document.get("source_kind") == "delivery_item" else ""
        if target_key:
            manifest = [item for item in manifest if item["key"] == target_key]
            if not manifest:
                raise HTTPException(status_code=404, detail="法院送达链接中已找不到该文书")

        return await process_delivery_manifest(document, manifest, fetch_url_document, case_id, automatic)

    async def process_delivery_manifest(
        document: Dict[str, Any],
        manifest: List[Dict[str, str]],
        fetch_document: Callable[..., Any],
        case_id: int,
        automatic: bool,
    ) -> Dict[str, Any]:
        message_id = int(document["message_id"])
        assignments: List[tuple[int, Dict[str, str]]] = []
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
        with get_db() as conn:
            for index, item in enumerate(manifest):
                use_parent = (
                    document.get("source_kind") == "delivery_item"
                    or (
                        document.get("source_kind") == "url"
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
                           VALUES (?,'delivery_item',?,?,?,'discovered',?,?)""",
                        (
                            message_id,
                            document["source_url"],
                            item["key"],
                            item["filename"][:240],
                            stamp,
                            stamp,
                        ),
                    )
                    child = conn.execute(
                        """SELECT id FROM case_manager_message_documents
                           WHERE message_id=? AND source_kind='delivery_item'
                             AND source_url=? AND source_path=?""",
                        (message_id, document["source_url"], item["key"]),
                    ).fetchone()
                    if not child:
                        continue
                    item_id = int(child["id"])
                assignments.append((item_id, item))
            conn.commit()

        download_progress.report(total_files=len(assignments))
        successes = 0
        failures: List[str] = []
        for item_id, item in assignments:
            download_progress.begin_file(item["filename"])
            with get_db() as conn:
                current = conn.execute(
                    "SELECT status FROM case_manager_message_documents WHERE id=?",
                    (item_id,),
                ).fetchone()
                if current and current["status"] == "archived":
                    successes += 1
                    download_progress.complete_file()
                    continue
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='downloading',attempts=attempts+1,original_filename=?,
                           last_error='',updated_at=? WHERE id=?""",
                    (item["filename"][:240], _now(), item_id),
                )
                conn.commit()
            try:
                content, fetched_name, content_type = await fetch_document(item["url"])
                download_progress.report(phase="saving", received_bytes=len(content))
                filename = item["filename"] or fetched_name
                valid, detected = _valid_document(content, filename, content_type)
                if not valid:
                    raise HTTPException(status_code=400, detail="下载内容不是可识别的法院文书")
                if Path(filename).suffix.lower() != detected:
                    filename = f"{Path(filename).stem}{detected}"
                item_target = int(case_id or document.get("matched_case_id") or 0)
                message_numbers = {
                    normalize_case_no(value)
                    for value in _loads(document.get("case_numbers_json"), [])
                    if value
                }
                content_numbers = {
                    normalize_case_no(value)
                    for value in _document_case_numbers(content, detected)
                    if value
                }
                has_conflict = bool(
                    message_numbers and content_numbers and message_numbers.isdisjoint(content_numbers)
                )
                if automatic and has_conflict:
                    item_target = 0
                stage_note = ""
                if item_target and not case_folder_available(item_target):
                    stage_note = (
                        f"关联案件（#{item_target}）尚未绑定可用的本地文件夹，"
                        "文书已保存到应用暂存区；绑定后点击“确认案件并归档”完成归档"
                    )
                    item_target = 0
                if item_target:
                    archive_document(item_id, item_target, content, filename, content_type, automatic=automatic)
                else:
                    staging_path = stage_document(item_id, content, filename)
                    with get_db() as conn:
                        conn.execute(
                            """UPDATE case_manager_message_documents
                               SET status='waiting_confirmation',staging_path=?,original_filename=?,
                                   mime_type=?,sha256=?,last_error=?,updated_at=? WHERE id=?""",
                            (
                                staging_path,
                                filename[:240],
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
                                item_id,
                            ),
                        )
                        conn.commit()
                successes += 1
                download_progress.complete_file()
            except Exception as exc:
                download_progress.complete_file(failed=True)
                detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                failures.append(f"{item['filename']}：{detail}")
                download_progress.report(error=failures[0][:1000])
                with get_db() as conn:
                    conn.execute(
                        """UPDATE case_manager_message_documents
                           SET status='failed',last_error=?,updated_at=? WHERE id=?""",
                        (str(detail)[:1000], _now(), item_id),
                    )
                    conn.commit()
        if not successes:
            raise HTTPException(
                status_code=502,
                detail=failures[0] if failures else "法院送达链接中的文书下载失败",
            )
        return next(
            item for item in document_rows(message_id)
            if int(item["id"]) == int(document["id"])
        )

    async def gzac_browser_materials(
        document: Dict[str, Any], only_name: str = ""
    ) -> List[Dict[str, Any]]:
        """Load the GZAC delivery page in a browser and collect the attachments.

        The official page encrypts its lookup body (SM4 ``{"v": ...}``) and
        encrypts every query parameter, so a plain httpx call can neither
        request the material list nor download a file.  Driving the real page
        replicates the site's own flow: the SPA requests the list itself and
        each attachment download is triggered with the page's own handler.
        """
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
        from playwright.async_api import async_playwright

        params = _gzac_document_params(document)
        if not params:
            raise HTTPException(status_code=400, detail="广州仲裁委短信缺少可用的案件年份、编号或查询码")
        source_url = _norm(document.get("source_url"))
        search_id = _gzac_sms_search_id(source_url)
        ref_id = _gzac_sms_ref_id(source_url)
        if not search_id:
            lookup_url = f"{GZAC_API_ORIGIN}/mod-openinterface/caseInfo/getSecretaryInfo"
            _validate_public_url(lookup_url)
            lookup_json = {
                "collectNo": "",
                "caseYear": params["case_year"],
                "caseNo": params["case_no"],
                "code": params["query_code"],
            }
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(45.0, connect=15.0)
                ) as client:
                    response = await client.post(lookup_url, json=lookup_json)
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=502, detail="广州仲裁委查询服务暂时无法访问"
                ) from exc
            payload = response.json() if response.status_code == 200 else {}
            data = payload.get("data") if isinstance(payload, dict) else None
            search_id = _norm(data.get("deliveryCid")) if isinstance(data, dict) else ""
            if not search_id:
                detail = _norm(payload.get("message")) if isinstance(payload, dict) else ""
                raise HTTPException(
                    status_code=404,
                    detail=detail or "未查询到可下载的广州仲裁委送达材料",
                )
        params_pairs = [("deliveryId", search_id)]
        if ref_id:
            params_pairs += [("src", "sms"), ("mc", ref_id)]
        page_url = (
            f"{GZAC_API_ORIGIN}/secretary/showEmailAndSms?"
            + urllib.parse.urlencode(params_pairs)
        )
        holder: Dict[str, Any] = {}

        async with async_playwright() as playwright:
            launch_options: Dict[str, Any] = {
                "args": ["--no-first-run", "--no-default-browser-check"],
            }
            executable = _browser_executable()
            if executable:
                launch_options["executable_path"] = executable
            try:
                browser = await playwright.chromium.launch(**launch_options)
            except Exception:
                launch_options.pop("executable_path", None)
                browser = await playwright.chromium.launch(**launch_options)
            try:
                context = await browser.new_context(accept_downloads=True)
                page = await context.new_page()

                async def on_response(response):
                    url = response.url or ""
                    if "getSmsAndEmailUrlData" in url and "data" not in holder:
                        try:
                            body_json = await response.json()
                        except Exception:
                            return
                        holder["data"] = (
                            body_json.get("data") if isinstance(body_json, dict) else None
                        )

                page.on("response", on_response)
                try:
                    await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
                except PlaywrightTimeoutError:
                    pass
                await page.wait_for_timeout(4000)
                payload = holder.get("data")
                if not isinstance(payload, dict):
                    raise HTTPException(
                        status_code=404,
                        detail="未查询到可下载的广州仲裁委送达材料（页面会话未返回清单）",
                    )
                result_file = payload.get("resultFile") or {}
                raw_items = result_file.get("materialContent")
                if isinstance(raw_items, str):
                    raw_items = _loads(raw_items, [])
                result: List[Dict[str, Any]] = []
                for index, raw in enumerate(raw_items[:100] if isinstance(raw_items, list) else []):
                    if not isinstance(raw, dict):
                        continue
                    original_name = _norm(raw.get("name"))
                    key = _norm(
                        raw.get("fileCode") or raw.get("storageCode") or original_name
                    )[:500]
                    if not key:
                        continue
                    display_name = re.sub(
                        r'[<>:"/\\|?*]', "_", original_name
                    ).strip(" ._") or f"广州仲裁委文书-{index + 1}"
                    if only_name and original_name != only_name:
                        continue
                    result.append(
                        {"key": key, "filename": display_name, "original_name": original_name}
                    )
                if not result:
                    raise HTTPException(
                        status_code=404, detail="广州仲裁委查询结果中没有可下载材料"
                    )
                for item in result:
                    original_name = item["original_name"]
                    target = page.get_by_text(original_name or item["filename"], exact=True)
                    try:
                        async with page.expect_download(timeout=60000) as download_info:
                            await target.wait_for(state="visible", timeout=20000)
                            await target.nth(0).click()
                        download = await download_info.value
                        item["content_type"] = (
                            "application/pdf"
                            if item["filename"].lower().endswith(".pdf")
                            else "application/octet-stream"
                        )
                    except Exception as exc:
                        raise HTTPException(
                            status_code=502,
                            detail=f"广州仲裁委文书下载失败（{item['filename']}：{exc}）",
                        ) from exc
                    try:
                        download_path = await download.path()
                        if download_path and os.path.exists(download_path):
                            with open(download_path, "rb") as fetched:
                                item["content"] = fetched.read()
                    except Exception as exc:
                        raise HTTPException(
                            status_code=502,
                            detail=f"广州仲裁委文书读取失败（{item['filename']}：{exc}）",
                        ) from exc
                    if not item.get("content"):
                        raise HTTPException(
                            status_code=502,
                            detail=f"广州仲裁委文书下载失败（{item['filename']}：内容为空）",
                        )

                return result
            finally:
                if browser.is_connected():
                    await browser.close()

    async def process_gzac_delivery(
        document: Dict[str, Any],
        case_id: int = 0,
        automatic: bool = False,
    ) -> Dict[str, Any]:
        """Download every attachment from a verified GZAC SMS delivery.

        The official page encrypts both the lookup body and the per-file query
        parameters, so a plain httpx call frequently fails; whenever it does,
        fall back to driving the real page inside a browser.
        """
        message_id = int(document["message_id"])
        target_key = (
            _gzac_delivery_item_key(document)
            if document.get("source_kind") == "gzac_delivery_item"
            else ""
        )
        httpx_headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
            "Origin": GZAC_API_ORIGIN,
            "Referer": f"{GZAC_API_ORIGIN}/search/",
            "Accept": "application/json, text/plain, */*",
        }
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(45.0, connect=15.0),
                follow_redirects=False,
                headers=httpx_headers,
            ) as client:
                manifest = await gzac_delivery_manifest(document, client)
                if target_key:
                    manifest = [item for item in manifest if item["key"] == target_key]
                    if not manifest:
                        raise HTTPException(
                            status_code=404, detail="广州仲裁委送达清单中已找不到该文书"
                        )
        except HTTPException as httpx_exc:
            # The site rejects plain requests; drive the official page and
            # download with its own handler instead.
            only_name = _norm(document.get("original_filename")) if target_key else ""
            manifest = await gzac_browser_materials(document, only_name=only_name)
            if not manifest:
                raise HTTPException(
                    status_code=404,
                    detail=_norm(httpx_exc.detail) or "未查询到可下载的广州仲裁委送达材料",
                )

        assignments: List[tuple[int, Dict[str, Any]]] = []
        parent_status = _norm(document.get("status"))
        parent_name = Path(
            _norm(document.get("final_filename") or document.get("original_filename"))
        ).stem
        parent_match = next(
            (
                index
                for index, item in enumerate(manifest)
                if parent_name and Path(item["filename"]).stem == parent_name
            ),
            -1,
        )
        stamp = _now()
        with get_db() as conn:
            for index, item in enumerate(manifest):
                use_parent = (
                    document.get("source_kind") == "gzac_delivery_item"
                    or (
                        document.get("source_kind") == "gzac_delivery"
                        and (
                            (parent_status != "archived" and index == 0)
                            or (parent_status == "archived" and index == parent_match)
                        )
                    )
                )
                if use_parent:
                    item_id = int(document["id"])
                else:
                    child_source_path = _json(
                        {**_gzac_document_params(document), "key": item["key"]}
                    )
                    conn.execute(
                        """INSERT OR IGNORE INTO case_manager_message_documents
                           (message_id,source_kind,source_url,source_path,original_filename,status,created_at,updated_at)
                           VALUES (?,'gzac_delivery_item',?,?,?,'discovered',?,?)""",
                        (
                            message_id,
                            document["source_url"],
                            child_source_path,
                            item["filename"][:240],
                            stamp,
                            stamp,
                        ),
                    )
                    child = conn.execute(
                        """SELECT id FROM case_manager_message_documents
                           WHERE message_id=? AND source_kind='gzac_delivery_item'
                             AND source_url=? AND source_path=?""",
                        (message_id, document["source_url"], child_source_path),
                    ).fetchone()
                    if not child:
                        continue
                    item_id = int(child["id"])
                assignments.append((item_id, item))
            conn.commit()

        download_progress.report(total_files=len(assignments))
        successes = 0
        failures: List[str] = []
        for item_id, item in assignments:
            download_progress.begin_file(item["filename"])
            with get_db() as conn:
                current = conn.execute(
                    "SELECT status FROM case_manager_message_documents WHERE id=?", (item_id,)
                ).fetchone()
                if current and current["status"] == "archived":
                    successes += 1
                    download_progress.complete_file()
                    continue
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='downloading',attempts=attempts+1,original_filename=?,
                           last_error='',updated_at=? WHERE id=?""",
                    (item["filename"][:240], _now(), item_id),
                )
                conn.commit()
            try:
                if "content" in item:
                    content = item["content"]
                    fetched_name = ""
                    content_type = item.get("content_type") or "application/octet-stream"
                else:
                    async with httpx.AsyncClient(
                        timeout=httpx.Timeout(45.0, connect=15.0),
                        follow_redirects=False,
                        headers=httpx_headers,
                    ) as client:
                        content, fetched_name, content_type = await fetch_gzac_document(
                            client, item["preflight_url"], item["url"]
                        )
                download_progress.report(phase="saving", received_bytes=len(content))
                filename = item["filename"] or fetched_name
                valid, detected = _valid_document(content, filename, content_type)
                if not valid:
                    raise HTTPException(status_code=400, detail="下载内容不是可识别的仲裁文书")
                if Path(filename).suffix.lower() != detected:
                    filename = f"{Path(filename).stem}{detected}"
                item_target = int(case_id or document.get("matched_case_id") or 0)
                message_numbers = {
                    normalize_case_no(value)
                    for value in _loads(document.get("case_numbers_json"), [])
                    if value
                }
                content_numbers = {
                    normalize_case_no(value)
                    for value in _document_case_numbers(content, detected)
                    if value
                }
                has_conflict = bool(
                    message_numbers and content_numbers and message_numbers.isdisjoint(content_numbers)
                )
                if automatic and has_conflict:
                    item_target = 0
                stage_note = ""
                if item_target and not case_folder_available(item_target):
                    stage_note = (
                        f"关联案件（#{item_target}）尚未绑定可用的本地文件夹，"
                        "文书已保存到应用暂存区；绑定后点击“确认案件并归档”完成归档"
                    )
                    item_target = 0
                if item_target:
                    archive_document(item_id, item_target, content, filename, content_type, automatic=automatic)
                else:
                    staging_path = stage_document(item_id, content, filename)
                    with get_db() as conn:
                        conn.execute(
                            """UPDATE case_manager_message_documents
                               SET status='waiting_confirmation',staging_path=?,original_filename=?,
                                   mime_type=?,sha256=?,last_error=?,updated_at=? WHERE id=?""",
                            (
                                staging_path,
                                filename[:240],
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
                                item_id,
                            ),
                        )
                        conn.commit()
                successes += 1
                download_progress.complete_file()
            except Exception as exc:
                download_progress.complete_file(failed=True)
                detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                failures.append(f"{item['filename']}：{detail}")
                download_progress.report(error=failures[0][:1000])
                with get_db() as conn:
                    conn.execute(
                        """UPDATE case_manager_message_documents
                           SET status='failed',last_error=?,updated_at=? WHERE id=?""",
                        (str(detail)[:1000], _now(), item_id),
                    )
                    conn.commit()
        if not successes:
            raise HTTPException(
                status_code=502,
                detail=failures[0] if failures else "广州仲裁委送达材料下载失败",
            )
        return next(
            item for item in document_rows(message_id)
            if int(item["id"]) == int(document["id"])
        )

    async def gdems_page_downloads(
        session: Dict[str, Any], page: httpx.Response,
    ) -> List[tuple[bytes, str, str, str]]:
        gdems_manifest = _gdems_document_manifest(page.text, str(page.url))
        candidates = [item["url"] for item in gdems_manifest]
        candidate_names = {item["url"]: item["filename"] for item in gdems_manifest}
        if not candidates:
            candidates = _html_download_candidates(page.text, str(page.url))
            candidate_names = {}
        downloads: List[tuple[bytes, str, str, str]] = []
        for url in candidates:
            try:
                response = await gdems_request(session, "GET", url)
                if response.status_code >= 400 or len(response.content) > MAX_DOCUMENT_BYTES:
                    continue
                disposition = response.headers.get("content-disposition") or ""
                match = re.search(r"filename\\*?=(?:UTF-8''|[\"']?)([^\"';]+)", disposition, re.I)
                filename = (
                    urllib.parse.unquote(match.group(1))
                    if match else candidate_names.get(url) or Path(urllib.parse.urlparse(str(response.url)).path).name
                )
                valid, detected = _valid_document(response.content, filename, response.headers.get("content-type") or "")
                if not valid:
                    continue
                if Path(filename).suffix.lower() != detected:
                    filename = f"{Path(filename).stem or '法院文书'}{detected}"
                digest = hashlib.sha256(response.content).hexdigest()
                if digest not in {hashlib.sha256(item[0]).hexdigest() for item in downloads}:
                    downloads.append((response.content, filename, response.headers.get("content-type") or "", url))
            except HTTPException:
                continue
        if not downloads:
            downloads = await collect_gdems_browser_downloads(session)
        return downloads

    async def process_gdems_delivery(
        document: Dict[str, Any], case_id: int, automatic: bool,
    ) -> Dict[str, Any]:
        document_id = int(document["id"])
        message_id = int(document["message_id"])
        source_url = document["source_url"]
        delivery_id = _gdems_delivery_id(source_url)

        def needs_action(hint: str) -> Dict[str, Any]:
            with get_db() as conn:
                conn.execute(
                    "UPDATE case_manager_message_documents SET status='needs_login',last_error=?,updated_at=? WHERE id=?",
                    (hint, _now(), document_id),
                )
                conn.commit()
            return next(item for item in document_rows(message_id) if item["id"] == document_id)

        async with gdems_client(source_url) as client:
            session = {"client": client, "source_url": source_url, "delivery_id": delivery_id}
            page = await gdems_request(session, "GET", source_url)
            if page.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"送达页打开失败（HTTP {page.status_code}）")
            identity_page = (
                _gdems_delivery_id(str(page.url)) == delivery_id
                and _is_gdems_identity_page(page.text)
            )
            manifest = _gdems_document_manifest(page.text, str(page.url))
            if identity_page:
                if automatic:
                    return needs_action("送达页需要核验收件手机号后四位，请点击“验证并下载”")
                suffixes = list(dict.fromkeys(str(phone)[-4:] for phone in settings()["recipient_phones"][:3]))
                if not suffixes:
                    return needs_action("请先在司法短信设置中填写预置收件手机号，或打开原链接手动核验")
                endpoint = "https://sd.gdems.com/v3/dzsd/verifyIdentity"
                for suffix in suffixes:
                    response = await gdems_request(
                        session, "POST", endpoint, follow_redirects=False,
                        headers={"Origin": "https://sd.gdems.com"},
                        data={"id": delivery_id, "mode": "phone", "code": suffix},
                    )
                    if response.status_code == 429:
                        return needs_action("送达平台限制核验频率，请稍后重试")
                    if not response.is_success:
                        raise HTTPException(status_code=502, detail="送达平台暂时无法核验，请稍后重试")
                    try:
                        payload = response.json()
                    except ValueError as exc:
                        raise HTTPException(status_code=502, detail="送达平台未返回有效的核验结果") from exc
                    if not isinstance(payload, dict):
                        raise HTTPException(status_code=502, detail="送达平台未返回有效的核验结果")
                    if str(payload.get("result")) == "1":
                        break
                    error = _norm(payload.get("errorDetail"))
                    if any(word in error for word in ("频繁", "次数", "限制", "锁定", "稍后")):
                        return needs_action("送达平台限制核验，请稍后重试")
                    if not any(word in error for word in ("核验失败", "验证失败", "不匹配", "不一致", "不正确", "信息错误")):
                        return needs_action("送达平台暂时无法核验，请稍后重试或打开原链接核实")
                else:
                    return needs_action("预置收件手机号未通过核验，请检查司法短信设置或打开原链接手动核验")

                page = await gdems_request(session, "GET", source_url)
                if page.status_code >= 400 or _is_gdems_identity_page(page.text):
                    raise HTTPException(status_code=502, detail="手机号核验已通过，但送达文书页面未能打开")
                manifest = _gdems_document_manifest(page.text, str(page.url))
            elif not manifest:
                if _valid_document(page.content, "", page.headers.get("content-type") or "")[1] == "verification":
                    return needs_action("送达页需要图形验证码和短信验证码，请点击“在此验证并归档”")
                return needs_action("请打开原送达链接核实，或下载文书后手动导入")

            if manifest:
                async def fetch_document(url: str) -> tuple[bytes, str, str]:
                    try:
                        return await stream_url_document(client, url)
                    except httpx.HTTPError as exc:
                        raise HTTPException(status_code=502, detail="电子送达文书暂时无法下载") from exc
            else:
                downloads = await gdems_page_downloads(session, page)
                if not downloads:
                    raise HTTPException(status_code=502, detail="手机号核验已通过，但未取得送达文书，请重试或打开原链接核实")
                downloaded = {url: (content, name, mime) for content, name, mime, url in downloads}
                manifest = [{"url": url, "filename": name} for url, (_, name, _) in downloaded.items()]

                async def fetch_document(url: str) -> tuple[bytes, str, str]:
                    return downloaded[url]

            for item in manifest:
                # Keep keys compatible with items created by the earlier SMS-code flow.
                item["key"] = hashlib.sha256(item["url"].encode()).hexdigest()
            if document["source_kind"] == "delivery_item":
                manifest = [item for item in manifest if item["key"] == document["source_path"]]
                if not manifest:
                    raise HTTPException(status_code=404, detail="送达链接中已找不到该文书")
            return await process_delivery_manifest(document, manifest, fetch_document, case_id, automatic)

    async def process_document(document_id: int, case_id: int = 0, automatic: bool = False) -> Dict[str, Any]:
        with get_db() as conn:
            row = conn.execute(
                """SELECT d.*,m.matched_case_id,m.suggested_case_id,m.received_at,m.institution,
                          m.category,m.case_numbers_json
                   FROM case_manager_message_documents d
                   JOIN case_manager_judicial_messages m ON m.id=d.message_id
                   WHERE d.id=?""",
                (document_id,),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="文书任务不存在")
        document = dict(row)
        source_url = document.get("source_url") or ""
        key = (int(document["message_id"]), source_url or str(document_id))
        if key in active_document_downloads:
            raise HTTPException(status_code=409, detail="此送达链接的文书正在获取，请查看进度")
        active_document_downloads.add(key)
        try:
            if _gdems_delivery_id(source_url):
                return await process_gdems_delivery(document, case_id, automatic)
            if _court_delivery_params(document.get("source_url") or ""):
                return await process_court_delivery(document, case_id, automatic)
            if document.get("source_kind") in {"gzac_delivery", "gzac_delivery_item"}:
                return await process_gzac_delivery(document, case_id, automatic)
            download_progress.report(total_files=1)
            download_progress.begin_file(document.get("original_filename") or "法院文书")
            with get_db() as conn:
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='downloading',attempts=attempts+1,last_error='',updated_at=? WHERE id=?""",
                    (_now(), document_id),
                )
                conn.commit()
            cached_path = ""
            cached_name = ""
            cached_type = ""
            if document["source_kind"] == "url" and document.get("source_url"):
                with get_db() as conn:
                    cached = conn.execute(
                        """SELECT d.staging_path,d.original_filename,d.mime_type,
                                  COALESCE(f.absolute_path,'') AS absolute_path
                           FROM case_manager_message_documents d
                           LEFT JOIN case_manager_files f ON f.id=d.file_id
                           WHERE d.id<>? AND d.source_url=? AND d.sha256<>''
                           ORDER BY CASE WHEN d.status='archived' THEN 0 ELSE 1 END,d.id LIMIT 1""",
                        (document_id, document["source_url"]),
                    ).fetchone()
                if cached:
                    candidate = cached["absolute_path"] or cached["staging_path"] or ""
                    if candidate and Path(candidate).is_file():
                        cached_path = candidate
                        cached_name = cached["original_filename"] or Path(candidate).name
                        cached_type = cached["mime_type"] or ""
            if cached_path:
                content = Path(cached_path).read_bytes()
                filename = cached_name
                content_type = cached_type
            elif document["source_kind"] == "attachment":
                path = _safe_attachment_path(document["source_path"])
                if path.stat().st_size > MAX_DOCUMENT_BYTES:
                    raise HTTPException(status_code=413, detail=f"短信附件超过 {MAX_DOCUMENT_MB}MB 限制")
                content = path.read_bytes()
                filename = document.get("original_filename") or path.name
                content_type = document.get("mime_type") or mimetypes.guess_type(filename)[0] or ""
            else:
                content, filename, content_type = await fetch_url_document(document["source_url"])
            download_progress.report(phase="saving", received_bytes=len(content))
            valid, detected = _valid_document(content, filename, content_type)
            if not valid and detected in {"login", "verification", "interaction"}:
                access_messages = {
                    "login": "链接需要账号登录；请点击“登录并下载”完成后续操作",
                    "verification": "送达页需要核验收件手机号和短信验证码（无需账号登录）；请点击“验证并下载”",
                    "interaction": "链接是公开网页，需要在页面内选择并下载文书；请点击“打开并下载”",
                }
                with get_db() as conn:
                    conn.execute(
                        """UPDATE case_manager_message_documents
                           SET status='needs_login',last_error=?,
                               updated_at=? WHERE id=?""",
                        (access_messages[detected], _now(), document_id),
                    )
                    conn.commit()
                return next(item for item in document_rows(int(document["message_id"])) if item["id"] == document_id)
            if not valid:
                raise HTTPException(status_code=400, detail="下载内容不是 PDF、Word 或可识别图片文书")
            safe_name = filename or f"法院文书{detected}"
            if Path(safe_name).suffix.lower() != detected:
                safe_name = f"{Path(safe_name).stem}{detected}"
            target_case = int(case_id or document.get("matched_case_id") or 0)
            message_numbers = {
                normalize_case_no(item) for item in _loads(document.get("case_numbers_json"), []) if item
            }
            content_numbers = {
                normalize_case_no(item) for item in _document_case_numbers(content, detected) if item
            }
            has_conflict = bool(message_numbers and content_numbers and message_numbers.isdisjoint(content_numbers))
            if automatic and has_conflict:
                target_case = 0
            stage_note = ""
            if target_case and not case_folder_available(target_case):
                stage_note = (
                    f"关联案件（#{target_case}）尚未绑定可用的本地文件夹，"
                    "文书已保存到应用暂存区；绑定后点击“确认案件并归档”完成归档"
                )
                target_case = 0
            if target_case:
                return archive_document(document_id, target_case, content, safe_name, content_type, automatic=automatic)
            staging_path = stage_document(document_id, content, safe_name)
            with get_db() as conn:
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
            return next(item for item in document_rows(int(document["message_id"])) if item["id"] == document_id)
        except HTTPException as exc:
            with get_db() as conn:
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='failed',last_error=?,updated_at=? WHERE id=?""",
                    (str(exc.detail)[:1000], _now(), document_id),
                )
                conn.commit()
            raise
        except Exception as exc:
            with get_db() as conn:
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='failed',last_error=?,updated_at=? WHERE id=?""",
                    (str(exc)[:1000], _now(), document_id),
                )
                conn.commit()
            raise HTTPException(status_code=502, detail=f"文书处理失败：{exc}") from exc
        finally:
            active_document_downloads.discard(key)

    def settings() -> Dict[str, Any]:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM case_manager_message_settings WHERE id=1").fetchone()
            senders = [dict(item) for item in conn.execute("SELECT * FROM case_manager_trusted_senders ORDER BY sender").fetchall()]
        data = dict(row) if row else {}
        data.pop('court_id_suffix', None)  # Retire the earlier local-only setting.
        data['court_phone_suffix'] = data.get('court_phone_suffix') or ''
        data.pop("hmac_secret", None)
        data["recipient_phones"] = [
            value for value in _loads(data.pop("recipient_phones_json", "[]"), [])
            if re.fullmatch(r"1\d{10}", str(value))
        ]
        data["ai_model"] = effective_purpose_model("judicial_messages")
        data["trusted_senders"] = senders
        data["categories"] = CATEGORIES
        policy = data["ai_model_policy"] = _sms_model_policy(data["ai_model"])
        data["available_models"] = [item["value"] for group in policy["groups"] for item in group["models"]]
        data["python_executable"] = sys.executable
        data["messages_database"] = str(MESSAGE_DB)
        return data

    def fingerprint(body: str, sender: str, received_at: str, guid: str = "") -> str:
        with get_db() as conn:
            secret = conn.execute("SELECT hmac_secret FROM case_manager_message_settings WHERE id=1").fetchone()[0]
        payload = "|".join([guid, sender, received_at, body]).encode("utf-8", errors="ignore")
        return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()

    def trusted_sender(sender: str, institution: str) -> bool:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM case_manager_trusted_senders WHERE sender=? AND verified=1", (sender,)).fetchone()
        if not row:
            return False
        expected = _norm(row["institution"])
        return not expected or bool(institution and (expected in institution or institution in expected))

    def relevance_score(body: str, sender: str) -> int:
        if is_verification_code_text(body):
            return 0
        score = judicial_text_score(body)
        with get_db() as conn:
            if conn.execute("SELECT 1 FROM case_manager_trusted_senders WHERE sender=?", (sender,)).fetchone(): score += 25
        return min(score, 100)

    def case_candidates(extracted: Dict[str, Any], body: str) -> Tuple[Optional[int], int, List[Dict[str, Any]], str]:
        numbers = [normalize_case_no(value) for value in extracted.get("case_numbers") or []]
        with get_db() as conn:
            rows = conn.execute(
                """SELECT c.id,c.title,c.case_type,c.current_stage,n.case_no,n.court
                   FROM case_manager_cases c LEFT JOIN case_manager_case_numbers n ON n.case_id=c.id
                   WHERE COALESCE(c.source_status,'active')='active'"""
            ).fetchall()
            parties = conn.execute(
                """SELECT p.case_id,p.name FROM case_manager_parties p JOIN case_manager_cases c ON c.id=p.case_id
                   WHERE COALESCE(c.source_status,'active')='active' AND COALESCE(p.name,'')<>''"""
            ).fetchall()
        exact_ids = {int(row["id"]) for row in rows if normalize_case_no(row["case_no"]) in numbers and normalize_case_no(row["case_no"])}
        by_case: Dict[int, Dict[str, Any]] = {}
        for row in rows:
            item = by_case.setdefault(int(row["id"]), {"id": int(row["id"]), "title": row["title"], "case_type": row["case_type"], "current_stage": row["current_stage"], "case_numbers": [], "courts": [], "parties": [], "score": 0, "reasons": []})
            if row["case_no"]: item["case_numbers"].append(row["case_no"])
            if row["court"]: item["courts"].append(row["court"])
        for row in parties:
            if int(row["case_id"]) in by_case:
                by_case[int(row["case_id"])]["parties"].append(row["name"])
        if len(exact_ids) == 1:
            case_id = next(iter(exact_ids)); item = by_case[case_id]; item["score"] = 100; item["reasons"] = ["案号唯一精确匹配"]
            return case_id, 100, [item], "exact_unique"
        if len(exact_ids) > 1:
            candidates = [by_case[item_id] for item_id in exact_ids]
            for item in candidates: item["score"] = 70; item["reasons"] = ["案号对应多个在办案件"]
            return None, 0, candidates, "exact_conflict"
        institution = extracted.get("institution") or ""
        for item in by_case.values():
            if item["title"] and item["title"] in body:
                item["score"] += 55; item["reasons"].append("短信包含案件名称")
            party_hits = {name for name in item["parties"] if len(name) >= 2 and name in body}
            if party_hits:
                item["score"] += min(50, 24 * len(party_hits)); item["reasons"].append("短信包含当事人")
            if institution and any(institution in court or court in institution for court in item["courts"] if court):
                item["score"] += 15; item["reasons"].append("受理机构相符")
            item["score"] = min(item["score"], 95)
        candidates = sorted((item for item in by_case.values() if item["score"]), key=lambda x: (-x["score"], x["id"]))[:5]
        if candidates and candidates[0]["score"] >= 55 and (len(candidates) == 1 or candidates[0]["score"] - candidates[1]["score"] >= 20):
            return candidates[0]["id"], candidates[0]["score"], candidates, "fuzzy_unique"
        return None, 0, candidates, "unmatched"

    async def ai_analysis(body: str, extracted: Dict[str, Any], candidates: List[Dict[str, Any]], selected_model: str) -> Tuple[Dict[str, Any], str]:
        minimal = [{k: item.get(k) for k in ("id", "title", "case_numbers", "courts", "parties")} for item in candidates[:5]]
        prompt = {
            "sms": body[:5000],
            "local_extraction": extracted,
            "candidate_cases": minimal,
            "allowed_categories": CATEGORIES,
        }
        result, actual_model = await call_ai_with_fallback(
            selected_model,
            [
                {"role": "system", "content": "你是法律案件短信分类器。只能根据输入事实判断，不得补充事实。只返回JSON对象，字段为 relevance(boolean)、institution、category、case_id(integer或null)、case_confidence(0-100)、category_confidence(0-100)、event_at、location、event_type、summary、conflicts(array)、reason。case_id只能从候选案件中选择，category只能从允许类别中选择。"},
                {"role": "user", "content": _json(prompt)},
            ],
            temperature=0,
            max_tokens=1000,
        )
        content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.I)
        data = json.loads(content)
        if data.get("category") not in CATEGORIES:
            data["category"] = ""
        allowed_ids = {int(item["id"]) for item in candidates}
        try: selected_id = int(data.get("case_id") or 0)
        except (TypeError, ValueError): selected_id = 0
        if selected_id not in allowed_ids:
            data["case_id"] = None
        return data, actual_model

    def refresh_saved_schedule(message: Dict[str, Any], extracted: Dict[str, Any]) -> bool:
        if (
            not extracted.get("hearing_schedule_change")
            and (extracted.get("category") or message.get("category")) in {"变更/取消", "开庭/庭询/听证"}
            and message.get("raw_body")
        ):
            # Older confirmed messages cannot be reanalyzed in the drawer.
            # Refresh their schedule suggestion from the saved text without writing case records.
            received_at = message.get("received_at") or ""
            refreshed = extract_fields(
                message["raw_body"], received_at,
                allow_inferred_year=not str(message.get("service") or "").startswith("manual-") or bool(received_at),
            )
            if refreshed.get("hearing_schedule_change"):
                extracted.update({key: refreshed[key] for key in (
                    "hearing_schedule_change", "event_at", "datetimes", "event_type",
                )})
                return True
        return False

    def default_destinations(category: str, extracted: Dict[str, Any]) -> List[str]:
        schedule_change = extracted.get("hearing_schedule_change")
        if schedule_change == "unscheduled":
            return ["ledger"]
        if extracted.get("event_at") and (schedule_change == "rescheduled" or category == "开庭/庭询/听证"
                or (category == "调解/谈话/询问" and extracted.get("event_type") == "询问")):
            return ["hearing", "ledger"]
        if extracted.get("event_at") and category in {"举证/答辩/补正期限", "上诉/异议/复议期限"}:
            return ["todo"]
        return ["ledger"]

    def create_outputs(conn: Any, message: Dict[str, Any], case_id: int, category: str, destinations: Iterable[str], fields: Dict[str, Any], creation_mode: str) -> List[Dict[str, Any]]:
        case = conn.execute("SELECT * FROM case_manager_cases WHERE id=? AND COALESCE(source_status,'active')='active'", (case_id,)).fetchone()
        if not case:
            raise HTTPException(status_code=404, detail="关联案件不存在或已结案")
        stamp = _now(); links: List[Dict[str, Any]] = []
        extracted = _loads(message.get("extracted_json"), {})
        if refresh_saved_schedule(message, extracted) and creation_mode == "manual":
            conn.execute("UPDATE case_manager_judicial_messages SET extracted_json=? WHERE id=?", (_json(extracted), message["id"]))
        title = _norm(fields.get("title")) or _norm(case["title"])
        summary = _norm(fields.get("summary")) or extracted.get("summary") or _norm(message.get("raw_body"))[:180]
        submitted_event_at = _norm(fields.get("event_at"))
        event_at = submitted_event_at or extracted.get("event_at") or ""
        location = _norm(fields.get("location")) or extracted.get("location") or ""
        event_type = _norm(fields.get("event_type")) or extracted.get("event_type") or category
        case_no = _norm(fields.get("case_no")) or next(iter(_loads(message.get("case_numbers_json"), [])), "")
        institution = _norm(fields.get("institution")) or message.get("institution") or ""
        source_key = hashlib.sha256(f"judicial-message|{message['id']}".encode()).hexdigest()
        for target_type in dict.fromkeys(destinations):
            if target_type not in {"hearing", "todo", "ledger", "memo"}:
                continue
            existing = conn.execute("SELECT target_id,creation_mode FROM case_manager_message_links WHERE message_id=? AND target_type=?", (message["id"], target_type)).fetchone()
            if existing and target_type != "hearing":
                links.append({"target_type": target_type, "target_id": int(existing["target_id"])})
                continue
            if target_type == "hearing":
                hearing_at = event_at.replace("T", " ", 1)
                if existing:
                    target_id = int(existing["target_id"])
                    hearing = conn.execute("SELECT case_id,hearing_at FROM case_manager_hearings WHERE id=?", (target_id,)).fetchone()
                    if hearing:
                        if hearing["case_id"] != case_id:
                            raise HTTPException(status_code=409, detail="这条短信已在其他案件写入开庭提醒，请核对关联案件")
                        previous_at = _norm(hearing["hearing_at"]).replace("T", " ", 1)[:16]
                        if creation_mode == "manual" and existing["creation_mode"] != "existing" and submitted_event_at and hearing_at[:16] != previous_at:
                            conn.execute("UPDATE case_manager_hearings SET hearing_at=?,updated_at=? WHERE id=?", (hearing_at, stamp, target_id))
                            callbacks["sync_hearing_to_case_ledger"](conn, target_id)
                        links.append({"target_type": target_type, "target_id": target_id})
                        continue
                    # A reminder deleted from its own list can be recreated from the SMS.
                    conn.execute("DELETE FROM case_manager_message_links WHERE message_id=? AND target_type='hearing'", (message["id"],))
                if not hearing_at:
                    raise HTTPException(status_code=400, detail="创建开庭记录需要明确时间")
                same_time = conn.execute(
                    """SELECT id,case_no,created_at FROM case_manager_hearings WHERE case_id=?
                       AND SUBSTR(REPLACE(REPLACE(hearing_at,'T',' '),'/','-'),1,16)=? ORDER BY id""",
                    (case_id, hearing_at.replace("/", "-")[:16]),
                ).fetchall()
                matching_number = normalize_case_no(case_no)
                duplicate = next((item for item in same_time if normalize_case_no(item["case_no"]) == matching_number), None)
                if not duplicate and len(same_time) == 1 and (not matching_number or not normalize_case_no(same_time[0]["case_no"])):
                    duplicate = same_time[0]
                if duplicate:
                    # Preserve reminders created from another SMS, a court scan or the manual form.
                    conn.execute(
                        """INSERT INTO case_manager_message_links
                           (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                           VALUES (?,?,'hearing',?,'existing',?,?)""",
                        (message["id"], case_id, int(duplicate["id"]), duplicate["created_at"], stamp),
                    )
                    links.append({"target_type": target_type, "target_id": int(duplicate["id"])})
                    continue
                cur = conn.execute(
                    """INSERT INTO case_manager_hearings(case_id,title,reminder_type,hearing_at,location,case_no,court,court_contact,party_contact,notes,created_at,updated_at,source_key)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (case_id,title,event_type or "开庭",hearing_at,location,case_no,institution,"","",f"来源：司法短信\n{summary}",stamp,stamp,source_key),
                ); target_id = int(cur.lastrowid)
                callbacks["sync_hearing_to_case_ledger"](conn, target_id)
                if creation_mode == "auto":
                    record_hearing_notice(conn, source="judicial_sms", hearing_id=target_id)
            elif target_type == "todo":
                if not event_at: raise HTTPException(status_code=400, detail="创建待办需要明确提醒或截止时间")
                cur = conn.execute(
                    """INSERT INTO case_manager_todos(case_id,title,todo_title,remind_at,notes,status,created_at,updated_at,source_key)
                       VALUES (?,?,?,?,?,'pending',?,?,?)""",
                    (case_id,title,event_type or category,event_at,f"来源：司法短信\n{summary}",stamp,stamp,source_key),
                ); target_id = int(cur.lastrowid)
            elif target_type == "ledger":
                project_id = callbacks["ensure_case_research_project"](conn, case_id)
                cur = conn.execute(
                    """INSERT INTO research_case_ledgers(project_id,title,content,happened_at,source_type,source_id,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (project_id,f"司法短信：{category}",f"机构：{institution}\n案号：{case_no}\n事项：{summary}\n\n原短信：\n{message.get('raw_body') or ''}",message.get("received_at") or stamp,"case_manager_sms",message["id"],stamp,stamp),
                ); target_id = int(cur.lastrowid)
            else:
                project_id = callbacks["ensure_case_research_project"](conn, case_id)
                markdown = f"## 事项摘要\n\n{summary}\n\n## 原短信\n\n{message.get('raw_body') or ''}\n\n- 来源机构：{institution}\n- 接收时间：{message.get('received_at') or ''}\n- 案号：{case_no}"
                cur = conn.execute(
                    """INSERT INTO research_memos(project_id,title,question,markdown,sources_json,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?)""",
                    (project_id,f"司法短信备忘：{category}",summary,markdown,_json([{"type":"judicial_message","id":message["id"]}]),stamp,stamp),
                ); target_id = int(cur.lastrowid)
            conn.execute(
                """INSERT INTO case_manager_message_links(message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                   VALUES (?,?,?,?,?,?,?)""", (message["id"],case_id,target_type,target_id,creation_mode,stamp,stamp),
            )
            links.append({"target_type": target_type, "target_id": target_id})
        callbacks["add_audit_log"](conn,case_id,"judicial_message",int(message["id"]),"created",f"{('短信自动创建' if creation_mode == 'auto' else '确认司法短信')}：{category}",{}, {"短信": summary}, {"短信":"事项"})
        return links

    def strict_auto_allowed(message: Dict[str, Any], extracted: Dict[str, Any], local_case_id: Optional[int], match_mode: str, ai: Dict[str, Any]) -> bool:
        category = extracted.get("category") or ""
        event_type = extracted.get("event_type") or ""
        time_sensitive = category in {"开庭/庭询/听证", "举证/答辩/补正期限", "上诉/异议/复议期限"} or (category == "调解/谈话/询问" and event_type == "询问")
        event_at = extracted.get("event_at") or ""
        future = future_event(event_at)
        return bool(
            time_sensitive and future and local_case_id and match_mode == "exact_unique"
            and trusted_sender(message.get("sender") or "", extracted.get("institution") or "")
            and ai and not (ai.get("conflicts") or [])
            and ai.get("category") == category and int(ai.get("case_id") or 0) == int(local_case_id)
            and _norm(ai.get("event_at")).replace("T", " ")[:16] == _norm(event_at).replace("T", " ")[:16]
            and int(ai.get("category_confidence") or 0) == 100 and int(ai.get("case_confidence") or 0) == 100
        )

    def future_event(value: str) -> bool:
        try:
            return dt.datetime.fromisoformat(value).replace(tzinfo=None) > dt.datetime.now()
        except ValueError:
            return False

    def is_future_arbitration_hearing(fields: Dict[str, Any]) -> bool:
        return bool(
            re.search(r"仲裁(?:委员会|院|委)$", fields.get("institution") or "")
            and fields.get("category") == "开庭/庭询/听证" and fields.get("event_type") == "开庭"
            and not fields.get("hearing_schedule_change") and len(fields.get("datetimes") or []) == 1
            and future_event(fields.get("event_at") or "")
        )

    def promote_suggested_message(message: Dict[str, Any]) -> bool:
        message_id = int(message["id"])
        case_id = int(message.get("suggested_case_id") or 0)
        category = message.get("category") or ""
        if not case_id or not category or message.get("decision_mode") == "manual" or str(message.get("service") or "").startswith("manual-"):
            return False
        candidates = _loads(message.get("candidate_cases_json"), [])
        ai = _loads(message.get("analysis_json"), {})
        exact = len(candidates) == 1 and candidates[0].get("reasons") == ["案号唯一精确匹配"]
        if not exact and (ai.get("conflicts") or any("案号对应多个在办案件" in item.get("reasons", []) for item in candidates)):
            return False
        extracted = _loads(message.get("extracted_json"), {})
        local = extract_fields(message.get("raw_body") or "", message.get("received_at") or "")
        hearing = is_future_arbitration_hearing(local)
        strict = strict_auto_allowed(message, extracted, case_id, "exact_unique" if exact else "", ai)
        destinations = []
        if hearing:
            destinations = ["hearing", "ledger"]
            extracted.update({key: local[key] for key in ("event_at", "location", "event_type")})
        elif strict:
            destinations = ["hearing" if category in {"开庭/庭询/听证", "调解/谈话/询问"} else "todo"]
        stamp = _now()
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not automation_enabled(conn, "sms_write"):
                return False
            latest = conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=? AND is_deleted=0", (message_id,)).fetchone()
            if not latest or latest["workflow_status"] != "suggested" or latest["decision_mode"] == "manual" or latest["suggested_case_id"] != case_id:
                return False
            kind = conn.execute("SELECT case_kind FROM case_manager_cases WHERE id=? AND COALESCE(source_status,'active')='active'", (case_id,)).fetchone()
            if not kind:
                return False
            if strict and kind["case_kind"] == "series_child" and "ledger" not in destinations:
                destinations.append("ledger")
            links = create_outputs(conn, dict(latest), case_id, category, destinations, extracted, "auto") if destinations else []
            conn.execute(
                """UPDATE case_manager_judicial_messages SET matched_case_id=?,workflow_status='auto_written',
                   decision_mode='auto',confirmed_at=?,updated_at=? WHERE id=?""",
                (case_id, stamp, stamp, message_id),
            )
            conn.commit()
        for link in links:
            if link["target_type"] in {"hearing", "todo"}:
                sync_output_calendar(link["target_type"], link["target_id"])
        return True

    async def download_matched_documents(message_id: int, case_id: int) -> None:
        if not case_folder_available(case_id):
            return
        for document in document_rows(message_id):
            with get_db() as conn:
                if not (automation_enabled(conn, "sms_write") and automation_enabled(conn, "sms_downloads")):
                    return
                linked = conn.execute(
                    """SELECT sender,institution,received_at FROM case_manager_judicial_messages
                       WHERE id=? AND matched_case_id=? AND is_deleted=0""",
                    (message_id, case_id),
                ).fetchone()
                if not linked or not delivery_archive_filter(conn)(linked["received_at"]):
                    return
            source_url = document.get("source_url") or ""
            trusted = trusted_sender(linked["sender"], linked["institution"])
            supported = document["source_kind"] in {"attachment", "gzac_delivery", "gzac_delivery_item"} or (
                trusted and source_url
            )
            if document["status"] != "discovered" or not supported:
                continue
            try:
                await process_document(int(document["id"]), case_id, automatic=True)
            except HTTPException as exc:
                # Some multi-file providers raise before the first document row is updated.
                with get_db() as conn:
                    conn.execute(
                        """UPDATE case_manager_message_documents SET status='failed',last_error=?,updated_at=?
                           WHERE id=? AND status='discovered'""",
                        (str(exc.detail)[:1000], _now(), document["id"]),
                    )
                    conn.commit()

    async def analyze_saved(message_id: int, allow_auto: bool = True) -> Dict[str, Any]:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=?", (message_id,)).fetchone()
            config = conn.execute("SELECT * FROM case_manager_message_settings WHERE id=1").fetchone()
        if not row: raise HTTPException(status_code=404, detail="短信不存在")
        config = dict(config); config["ai_model"] = effective_purpose_model("judicial_messages")
        message = dict(row); body = message.get("raw_body") or ""
        manual = str(message.get('service') or '').startswith('manual-')
        if manual:
            allow_auto = False
        if not body or message.get("is_deleted") or message.get("workflow_status") == "ignored":
            return message
        discover_documents(message_id, body)
        extracted = extract_fields(body, message.get("received_at") or "", allow_inferred_year=not manual or bool(message.get('received_at')))
        if extracted.get("category") in ("", "材料或电子送达", "裁判文书送达", "其他重要通知") and is_preservation_delivery(body):
            extracted["category"] = "保全/执行"
        local_case_id, local_confidence, candidates, _ = case_candidates(extracted, body)
        ai: Dict[str, Any] = {}; actual_model = ""; error = ""
        if config["ai_enabled"] and model_available(config["ai_model"]):
            try:
                ai, actual_model = await ai_analysis(body, extracted, candidates, config["ai_model"])
            except Exception as exc:
                error = str(exc)[:1000]
        elif config["ai_enabled"]:
            error = f"AI 模型未配置密钥：{config['ai_model']}"
        suggested_case_id = local_case_id
        case_confidence = local_confidence
        if not suggested_case_id and ai.get("case_id"):
            suggested_case_id = int(ai["case_id"]); case_confidence = min(int(ai.get("case_confidence") or 0), 89)
        category = extracted.get("category") or ai.get("category") or ""
        category_confidence = 95 if extracted.get("category") else min(int(ai.get("category_confidence") or 0), 89)
        if ai.get("category") == extracted.get("category") and category:
            category_confidence = min(100, max(category_confidence, int(ai.get("category_confidence") or 0)))
        if ai.get("event_at") and not extracted.get("event_at") and extracted.get("hearing_schedule_change") != "unscheduled":
            extracted["event_at"] = _norm(ai.get("event_at"))
        for field in ("location", "event_type", "summary"):
            if not extracted.get(field) and ai.get(field): extracted[field] = _norm(ai[field])
        extracted["category"] = category
        already_linked = bool(message.get("matched_case_id"))
        if already_linked:
            suggested_case_id = int(message["matched_case_id"])
            status = message.get("workflow_status") or "confirmed"
        else:
            status = "suggested" if suggested_case_id and category else "pending"
        stamp = _now()
        with get_db() as conn:
            conn.execute(
                """UPDATE case_manager_judicial_messages SET institution=?,category=?,extracted_json=?,analysis_json=?,
                   candidate_cases_json=?,suggested_case_id=COALESCE(matched_case_id,?),case_numbers_json=?,
                   workflow_status=CASE WHEN matched_case_id IS NULL THEN ? ELSE workflow_status END,category_confidence=?,
                   case_confidence=?,ai_model=?,prompt_version=?,analysis_error=?,analyzed_at=?,updated_at=?
                   WHERE id=? AND is_deleted=0 AND workflow_status<>'ignored'""",
                (extracted.get("institution") or "",category,_json(extracted),_json(ai),_json(candidates),suggested_case_id,
                 _json(extracted.get("case_numbers") or []),status,category_confidence,case_confidence,actual_model,PROMPT_VERSION,error,stamp,stamp,message_id),
            ); conn.commit()
            refreshed = dict(conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=?", (message_id,)).fetchone())
        if allow_auto and promote_suggested_message(refreshed):
            await download_matched_documents(message_id, int(refreshed["suggested_case_id"]))
            refreshed = get_message(message_id)
        return refreshed

    def process_saved_suggestions() -> int:
        with get_db() as conn:
            if not automation_enabled(conn, "sms_write"):
                return 0
            suggestions = conn.execute(
                """SELECT m.* FROM case_manager_judicial_messages m
                   JOIN case_manager_cases c ON c.id=m.suggested_case_id
                   WHERE m.workflow_status='suggested' AND m.decision_mode<>'manual' AND m.is_deleted=0
                     AND m.source_rowid>0 AND m.service NOT LIKE 'manual-%' AND m.category<>''
                     AND COALESCE(c.source_status,'active')='active'
                     AND m.candidate_cases_json NOT LIKE '%案号对应多个在办案件%'
                     AND COALESCE(json_array_length(m.analysis_json,'$.conflicts'),0)=0
                   ORDER BY m.received_at DESC,m.id DESC LIMIT 40""",
            ).fetchall()
        return sum(promote_suggested_message(dict(message)) for message in suggestions)

    async def process_matched_documents() -> None:
        with get_db() as conn:
            if not (automation_enabled(conn, "sms_write") and automation_enabled(conn, "sms_downloads")):
                return
            conn.create_function("within_delivery_archive_scope", 1, delivery_archive_filter(conn))
            matches = conn.execute(
                """SELECT m.id,m.matched_case_id FROM case_manager_judicial_messages m
                   JOIN case_manager_cases c ON c.id=m.matched_case_id
                   JOIN case_manager_folder_bindings b ON b.case_id=m.matched_case_id
                   WHERE m.workflow_status='auto_written' AND m.is_deleted=0
                     AND within_delivery_archive_scope(m.received_at)
                     AND COALESCE(c.source_status,'active')='active' AND EXISTS (
                         SELECT 1 FROM case_manager_message_documents d WHERE d.message_id=m.id AND d.status='discovered'
                         AND (d.source_kind IN ('attachment','gzac_delivery','gzac_delivery_item') OR EXISTS (
                             SELECT 1 FROM case_manager_trusted_senders s WHERE s.sender=m.sender AND s.verified=1
                         ))
                     )
                   ORDER BY m.received_at DESC,m.id DESC LIMIT 12""",
            ).fetchall()
        for message in matches:
            await download_matched_documents(int(message["id"]), int(message["matched_case_id"]))

    def get_message(message_id: int) -> Dict[str, Any]:
        with get_db() as conn:
            row = conn.execute(
                """SELECT m.*,COALESCE(c.title,'') AS case_title FROM case_manager_judicial_messages m
                   LEFT JOIN case_manager_cases c ON c.id=COALESCE(m.matched_case_id,m.suggested_case_id) WHERE m.id=?""", (message_id,),
            ).fetchone()
            if not row: raise HTTPException(status_code=404, detail="短信不存在")
            links = [dict(item) for item in conn.execute("SELECT * FROM case_manager_message_links WHERE message_id=? ORDER BY id", (message_id,)).fetchall()]
            if any(link["target_type"].startswith("preservation:") for link in links):
                links = [link for link in links if not link["target_type"].startswith("preservation:")]
                links.extend(preservation_links(conn, message_id))
            hearing = next((link for link in links if link["target_type"] == "hearing"), None)
            linked_hearing = conn.execute("SELECT hearing_at FROM case_manager_hearings WHERE id=?", (hearing["target_id"],)).fetchone() if hearing else None
            if hearing and linked_hearing is None:
                links.remove(hearing)
            appeal = next((link for link in links if link["target_type"] == "appeal"), None)
            if appeal:
                linked_appeal = conn.execute("SELECT * FROM case_manager_appeals WHERE id=?", (appeal["target_id"],)).fetchone()
                if linked_appeal:
                    appeal["reminder_status"] = judgment_reminder_status(dict(linked_appeal))
                else:
                    links.remove(appeal)
        data = dict(row); data["links"] = links
        discover_documents(message_id, data.get("raw_body") or "")
        data["documents"] = [doc for doc in document_rows(message_id) if not (
            doc.get("source_kind") == "url" and _is_court_payment_page(doc.get("source_url") or "")
            and not doc.get("file_id") and not doc.get("staging_path")
        )]
        for key in ("extracted_json", "analysis_json", "candidate_cases_json", "case_numbers_json"):
            data[key[:-5] if key.endswith("_json") else key] = _loads(data.get(key), [] if key.endswith("cases_json") or key == "case_numbers_json" else {})
        extracted = data["extracted"]
        stored_event_at = _norm(extracted.get("event_at")).replace("T", " ", 1)[:16]
        refresh_saved_schedule(data, extracted)
        if linked_hearing and extracted.get("hearing_schedule_change") != "unscheduled":
            actual = _norm(linked_hearing["hearing_at"])
            # Offer the corrected suggestion when the linked reminder still has the old extracted time.
            suggested_at = _norm(extracted.get("event_at")).replace("T", " ", 1)[:16]
            if actual.replace("T", " ", 1)[:16] != stored_event_at or suggested_at == stored_event_at:
                extracted["event_at"] = actual
        data["status_label"] = STATUS_LABELS.get(data.get("workflow_status"), data.get("workflow_status"))
        data["default_destinations"] = default_destinations(data.get("category") or "", extracted)
        return data

    def repair_saved_bodies() -> List[int]:
        """Restore previously truncated pending bodies from their source rows.

        Ignored messages are intentionally excluded because ignoring a message
        is also the user's request to erase its body from the application DB.
        Fingerprints stay unchanged so the repair cannot affect deduplication.
        """
        with get_db() as conn:
            saved = [dict(row) for row in conn.execute(
                """SELECT id,source_rowid,raw_body,received_at,institution,category
                   FROM case_manager_judicial_messages
                   WHERE workflow_status IN ('pending','suggested')
                     AND source_rowid>0 AND raw_body<>''"""
            ).fetchall()]
        source_bodies = _message_bodies_by_rowid(
            MESSAGE_DB,
            [int(item["source_rowid"] or 0) for item in saved],
        )
        repaired: List[int] = []
        stamp = _now()
        with get_db() as conn:
            for item in saved:
                current = _norm(item.get("raw_body"))
                source = _norm(source_bodies.get(int(item["source_rowid"] or 0)))
                # Only extend a known prefix. This avoids replacing user-visible
                # content if Apple changes a row or the decoder selects a
                # different attributed-string field in a future schema.
                if not source or len(source) <= len(current) + 3 or current not in source:
                    continue
                extracted = extract_fields(source, item.get("received_at") or "")
                conn.execute(
                    """UPDATE case_manager_judicial_messages
                       SET raw_body=?,institution=?,category=?,extracted_json=?,case_numbers_json=?,
                           analysis_json='{}',analysis_error='',analyzed_at='',updated_at=?
                       WHERE id=? AND workflow_status IN ('pending','suggested')""",
                    (
                        source,
                        extracted.get("institution") or item.get("institution") or "",
                        extracted.get("category") or item.get("category") or "",
                        _json(extracted),
                        _json(extracted.get("case_numbers") or []),
                        stamp,
                        int(item["id"]),
                    ),
                )
                repaired.append(int(item["id"]))
            conn.commit()
        return repaired

    async def _scan_once_unlocked(manual: bool = False) -> Dict[str, Any]:
        started = _now()
        with get_db() as conn:
            config = dict(conn.execute("SELECT * FROM case_manager_message_settings WHERE id=1").fetchone())
            cur = conn.execute("INSERT INTO case_manager_message_scan_runs(started_at,status) VALUES (?,'running')", (started,)); run_id = int(cur.lastrowid)
            conn.execute("UPDATE case_manager_message_settings SET last_scan_started_at=?,last_error='',updated_at=? WHERE id=1", (started,started)); conn.commit()
        if not config["enabled"] and not manual:
            return {"ok": True, "disabled": True}
        cursor_from = int(config["last_source_rowid"] or 0)
        processed_highwater = cursor_from
        scanned = candidates_count = auto_count = repaired_count = 0; error = ""
        try:
            # The private Mac currently runs Apple Command Line Tools Python 3.8,
            # where asyncio.to_thread() is not available yet. run_in_executor()
            # provides the same non-blocking database read behavior on 3.8+.
            loop = asyncio.get_running_loop()
            repaired_ids = await loop.run_in_executor(None, repair_saved_bodies)
            repaired_count = len(repaired_ids)
            # Re-run classification and matching, but never auto-create a
            # historical hearing or todo merely because its body was repaired.
            for message_id in repaired_ids:
                await analyze_saved(message_id, False)
            auto_count += process_saved_suggestions()
            with get_db() as conn:
                cutoff = (dt.datetime.now() - dt.timedelta(days=max(1, int(config["backfill_days"] or 90)))).isoformat(sep=" ")
                legacy_ignored = conn.execute(
                    """SELECT fingerprint,source_rowid FROM case_manager_message_fingerprints
                       WHERE disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3') AND source_rowid>0 AND received_at>=?
                       ORDER BY source_rowid LIMIT 1000""",
                    (cutoff,),
                ).fetchall()
            replay_ids = {int(row["source_rowid"]) for row in legacy_ignored}
            rows, highwater = await loop.run_in_executor(
                None,
                _message_rows,
                MESSAGE_DB,
                int(config["last_source_rowid"] or 0),
                not bool(config["initial_scan_completed"]),
                int(config["backfill_days"] or 90),
                tuple(replay_ids),
            )
            replay_seen = {int(item["source_rowid"]) for item in rows} & replay_ids
            # Missing or expired source messages cannot be reconsidered again.
            with get_db() as conn:
                for row in legacy_ignored:
                    if int(row["source_rowid"]) not in replay_seen:
                        conn.execute(
                            "UPDATE case_manager_message_fingerprints SET disposition=? WHERE fingerprint=? AND disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3')",
                            (IRRELEVANT_DISPOSITION, row["fingerprint"]),
                        )
                conn.commit()
            for item in rows:
                scanned += 1
                digest = fingerprint(item["body"], item["sender"], item["received_at"], item["source_guid"])
                with get_db() as conn:
                    known = conn.execute("SELECT disposition FROM case_manager_message_fingerprints WHERE fingerprint=?", (digest,)).fetchone()
                    if (known and not (int(item["source_rowid"]) in replay_ids and known["disposition"] in REPLAYABLE_IRRELEVANT_DISPOSITIONS)) or conn.execute("SELECT 1 FROM case_manager_judicial_messages WHERE fingerprint=? OR (source_guid<>'' AND source_guid=?)", (digest,item["source_guid"])).fetchone():
                        processed_highwater = max(processed_highwater, int(item["source_rowid"] or 0))
                        continue
                score = relevance_score(item["body"], item["sender"])
                if score < 45:
                    with get_db() as conn:
                        conn.execute("INSERT INTO case_manager_message_fingerprints(fingerprint,source_guid,source_rowid,received_at,disposition,created_at) VALUES (?,?,?,?,?,?) ON CONFLICT(fingerprint) DO UPDATE SET disposition=excluded.disposition WHERE disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3')", (digest,item["source_guid"],item["source_rowid"],item["received_at"],IRRELEVANT_DISPOSITION,_now())); conn.commit()
                    processed_highwater = max(processed_highwater, int(item["source_rowid"] or 0))
                    continue
                candidates_count += 1; stamp = _now(); extracted = extract_fields(item["body"], item["received_at"])
                with get_db() as conn:
                    conn.execute("DELETE FROM case_manager_message_fingerprints WHERE fingerprint=? AND disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3')", (digest,))
                    cur = conn.execute(
                        """INSERT INTO case_manager_judicial_messages(source_guid,source_rowid,fingerprint,sender,service,received_at,raw_body,institution,category,extracted_json,case_numbers_json,relevance_score,imported_scan_run_id,is_new,created_at,updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                        (item["source_guid"],item["source_rowid"],digest,item["sender"],item["service"],item["received_at"],item["body"],extracted["institution"],extracted["category"],_json(extracted),_json(extracted["case_numbers"]),score,run_id,stamp,stamp),
                    ); message_id = int(cur.lastrowid); conn.commit()
                discover_documents(message_id, item["body"], item.get("attachments") or [])
                analyzed = await analyze_saved(message_id, True)
                if analyzed.get("workflow_status") == "auto_written": auto_count += 1
                processed_highwater = max(processed_highwater, int(item["source_rowid"] or 0))
            await process_matched_documents()
            with get_db() as conn:
                for row in legacy_ignored:
                    conn.execute(
                        "UPDATE case_manager_message_fingerprints SET disposition=? WHERE fingerprint=? AND disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3')",
                        (IRRELEVANT_DISPOSITION, row["fingerprint"]),
                    )
                conn.commit()
            completed = _now(); mtime = ""
            try: mtime = dt.datetime.fromtimestamp(MESSAGE_DB.stat().st_mtime).replace(microsecond=0).isoformat(sep=" ")
            except OSError: pass
            with get_db() as conn:
                conn.execute("""UPDATE case_manager_message_settings SET last_source_rowid=?,initial_scan_completed=1,last_scan_completed_at=?,last_success_at=?,last_error='',last_db_mtime=?,last_message_at=COALESCE((SELECT MAX(received_at) FROM case_manager_judicial_messages),'') ,updated_at=? WHERE id=1""", (highwater,completed,completed,mtime,completed))
                conn.execute("UPDATE case_manager_message_scan_runs SET completed_at=?,status='completed',scanned_count=?,candidate_count=?,auto_written_count=? WHERE id=?", (completed,scanned,candidates_count,auto_count,run_id)); conn.commit()
            return {"ok": True, "scanned": scanned, "candidates": candidates_count, "auto_written": auto_count, "repaired_count": repaired_count, "cursor_from": cursor_from, "cursor_to": highwater}
        except Exception as exc:
            error = str(exc)[:1000]; completed = _now()
            if "authorization denied" in error.lower() or "not authorized" in error.lower(): error = f"没有读取“信息”数据库的权限。请为 {full_disk_access_target()} 授予“完全磁盘访问权限”。"
            with get_db() as conn:
                conn.execute("UPDATE case_manager_message_settings SET last_source_rowid=MAX(last_source_rowid,?),last_scan_completed_at=?,last_error=?,updated_at=? WHERE id=1", (processed_highwater,completed,error,completed))
                conn.execute("UPDATE case_manager_message_scan_runs SET completed_at=?,status='failed',error=? WHERE id=?", (completed,error,run_id)); conn.commit()
            if manual: raise HTTPException(status_code=503, detail=error)
            return {"ok": False, "error": error}

    async def scan_once(manual: bool = False) -> Dict[str, Any]:
        # Startup scheduling and a user's “立即扫描” can occur at nearly the
        # same time. Serialize them so cursor and repair work never overlap.
        if scheduler["scan_lock"] is None:
            scheduler["scan_lock"] = asyncio.Lock()
        async with scheduler["scan_lock"]:
            return await _scan_once_unlocked(manual)

    def health() -> Dict[str, Any]:
        exists = stale = False
        permission_error = db_mtime = ""
        source_status = "unavailable"
        try:
            mtime = MESSAGE_DB.stat().st_mtime
            exists = True
            conn = sqlite3.connect(f"{MESSAGE_DB.as_uri()}?mode=ro", uri=True, timeout=2)
            try:
                # Verify the two required scan columns without loading any message text.
                row = conn.execute("SELECT date,is_from_me FROM message LIMIT 1").fetchone()
                # Opening the database can create an empty WAL even without changes.
                try:
                    wal = Path(f"{MESSAGE_DB}-wal").stat()
                    if wal.st_size:
                        mtime = max(mtime, wal.st_mtime)
                except OSError:
                    pass  # The optional log can disappear after a checkpoint.
            finally:
                conn.close()
            source_status = "empty" if row is None else "ready"
            db_mtime = dt.datetime.fromtimestamp(mtime).isoformat(sep=" ", timespec="seconds")
            stale = dt.datetime.now().timestamp() - mtime > 86400
        except (OSError, sqlite3.Error) as exc:
            # SQLite can hide the system's permission error behind SQLITE_CANTOPEN.
            error = exc
            if "unable to open database file" in str(exc).lower():
                try:
                    with MESSAGE_DB.open("rb"):
                        pass
                except OSError as cause:
                    error = cause
            permission_error = str(error)
            if isinstance(error, FileNotFoundError):
                exists = False
                source_status = "missing"
            elif isinstance(error, PermissionError) or any(reason in permission_error.lower() for reason in (
                    "authorization denied", "not authorized", "permission denied", "operation not permitted")):
                source_status = "permission"
        with get_db() as conn:
            config = dict(conn.execute("SELECT * FROM case_manager_message_settings WHERE id=1").fetchone())
            automation = {key: automation_enabled(conn, key) for key in ("sms_write", "sms_downloads")}
            counts = {row["workflow_status"]: row["count"] for row in conn.execute("SELECT workflow_status,count(*) AS count FROM case_manager_judicial_messages WHERE COALESCE(is_deleted,0)=0 GROUP BY workflow_status").fetchall()}
            new_row = conn.execute(
                """SELECT count(*) AS count,COALESCE(MAX(created_at),'') AS latest_at
                   FROM case_manager_judicial_messages
                   WHERE COALESCE(is_deleted,0)=0 AND COALESCE(is_new,0)=1"""
            ).fetchone()
        config["ai_model"] = effective_purpose_model("judicial_messages")
        config["ai_model_label"] = ai_config.ask_model_label(config["ai_model"])
        ai_ready = bool(config["ai_enabled"] and model_available(config["ai_model"]))
        return {
            "source_status": source_status, "permission_granted": source_status in ("ready", "empty"),
            "permission_error": permission_error, "database_exists": exists, "database_mtime": db_mtime,
            "source_stale": stale, "ai_ready": ai_ready, "counts": counts, "automation": automation,
            "new_count": int(new_row["count"] or 0), "latest_new_at": new_row["latest_at"] or "",
            "settings": {k: v for k, v in config.items() if k not in ("hmac_secret", "court_phone_suffix")},
            "python_executable": full_disk_access_target(), "messages_database": str(MESSAGE_DB),
        }

    @app.get("/api/case-manager/judicial-messages/status")
    def message_status(): return health()

    @app.post("/api/case-manager/judicial-messages/setup/{action}")
    def message_setup(action: str, request: Request):
        if request.headers.get("origin") not in (None, str(request.base_url).rstrip("/")):
            raise HTTPException(403, "请在本机 Stella 中打开短信设置")
        require_local_matter_request(request)
        if sys.platform != "darwin":
            raise HTTPException(501, "仅支持在 Mac 上打开短信同步设置")

        if action == "enable":
            # The full settings form also replaces phone numbers, AI and sender preferences.
            with get_db() as conn:
                conn.execute("UPDATE case_manager_message_settings SET enabled=1,updated_at=? WHERE id=1", (_now(),))
                conn.commit()
            return {"ok": True}

        # Only fixed destinations and the server's own permission target are allowed.
        if action == "permissions":
            major = platform.mac_ver()[0].partition(".")[0]
            pane = "com.apple.preference.security" if major.isdigit() and int(major) < 13 else "com.apple.settings.PrivacySecurity.extension"
            args = [f"x-apple.systempreferences:{pane}?Privacy_AllFiles"]
            fallback = "请手动打开“系统设置”→“隐私与安全性”→“完全磁盘访问权限”。"
        elif action == "reveal":
            target = Path(full_disk_access_target())
            if not target.is_absolute() or not target.exists():
                raise HTTPException(404, "找不到需要授权的程序，请重新启动 Stella 后再试。")
            args = ["-R", str(target)]
            fallback = "请复制程序路径，在添加程序时按 ⇧⌘G 粘贴路径。"
        elif action == "messages":
            args = ["/System/Applications/Messages.app"]
            fallback = "请在 Mac 上手动打开“信息”应用。"
        else:
            raise HTTPException(400, "不支持此短信设置操作")
        try:
            subprocess.run(["/usr/bin/open", *args], check=True, capture_output=True, timeout=5)
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(500, "未能自动打开。" + fallback) from exc
        return {"ok": True}

    @app.get("/api/case-manager/judicial-messages/settings")
    def get_message_settings(): return settings()

    @app.post("/api/case-manager/judicial-messages/import-preview")
    async def preview_manual_message(request: Request):
        """Read a bounded text/image input without writing messages or case records."""
        form = await request.form()
        text = str(form.get('text') or '')
        source = 'manual-text'
        upload = form.get('file')
        if upload and hasattr(upload, 'read'):
            raw = await upload.read(8 * 1024 * 1024 + 1)
            await upload.close()
            if len(raw) > 8 * 1024 * 1024:
                raise HTTPException(413, '导入文件不能超过 8MB')
            suffix = Path(upload.filename or '').suffix.lower()
            if suffix == '.txt':
                try:
                    text = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
                except UnicodeError:
                    raise HTTPException(400, '请使用 UTF-8 或 UTF-16 编码的文本文件')
                source = 'manual-text'
            elif suffix in {'.png', '.jpg', '.jpeg', '.webp'}:
                from PIL import Image
                from io import BytesIO
                try:
                    with Image.open(BytesIO(raw)) as image:
                        if image.width * image.height > 20_000_000:
                            raise ValueError('image size')
                        image.verify()
                except Exception:
                    raise HTTPException(400, '请选择有效且不超过 2000 万像素的短信截图')
                from .court_directory import ocr_image_bytes
                text = await run_in_threadpool(ocr_image_bytes, raw)
                source = 'manual-image'
            else:
                raise HTTPException(400, '请选择 TXT 文本或 PNG、JPEG、WebP 截图')
        text = text.strip()
        if not text or len(text) > 100_000:
            raise HTTPException(400, '未识别到文字，或文字超过 10 万字；请检查后重新导入')
        return {'text': text, 'source': source, 'requires_confirmation': True}

    @app.post("/api/case-manager/judicial-messages/import")
    async def import_manual_message(request: Request):
        if request.headers.get('content-type', '').split(';', 1)[0].lower() != 'application/json':
            raise HTTPException(415, '请使用应用中的确认导入操作')
        body = await request.json()
        text = str(body.get('text') or '').strip()
        sender = str(body.get('sender') or '').strip()
        received = str(body.get('received_at') or '').strip()
        if body.get('confirmed') is not True or not text or len(text) > 100_000 or len(sender) > 100:
            raise HTTPException(400, '请核对短信内容后确认导入')
        if received:
            try:
                received = dt.datetime.fromisoformat(received).isoformat(timespec='seconds')
            except ValueError:
                raise HTTPException(400, '接收时间格式不正确；不确定时请留空')
        source = 'manual-image' if body.get('source') == 'manual-image' else 'manual-text'
        checksum = fingerprint(text, sender, received, 'manual-v1')
        stamp = _now()
        extracted = extract_fields(text, received, allow_inferred_year=bool(received))
        with get_db() as conn:
            row = conn.execute('SELECT id FROM case_manager_judicial_messages WHERE fingerprint=?', (checksum,)).fetchone()
            if row:
                return {'ok': True, 'duplicate': True, 'id': row['id']}
            cursor = conn.execute('''INSERT OR IGNORE INTO case_manager_judicial_messages
                (source_guid,fingerprint,sender,service,received_at,raw_body,institution,category,
                 extracted_json,case_numbers_json,relevance_score,is_new,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,1,?,?)''',
                ('manual:' + checksum, checksum, sender, source, received, text,
                 extracted.get('institution', ''), extracted.get('category', ''), _json(extracted),
                 _json(extracted.get('case_numbers', [])), relevance_score(text, sender), stamp, stamp))
            if not cursor.rowcount:
                existing = conn.execute('SELECT id FROM case_manager_judicial_messages WHERE fingerprint=?', (checksum,)).fetchone()
                return {'ok': True, 'duplicate': True, 'id': existing['id']}
            message_id = cursor.lastrowid
            conn.commit()
        # Imported text and OCR never bypass the existing human confirmation workflow.
        await analyze_saved(message_id, False)
        return {'ok': True, 'duplicate': False, 'id': message_id}

    @app.put("/api/case-manager/judicial-messages/settings")
    async def save_message_settings(request: Request):
        body = await request.json(); stamp = _now()
        from .platform_capabilities import enabled
        if not enabled('messages_sync'):
            body['enabled'] = False
        interval = max(60, min(int(body.get("poll_interval_seconds") or 300), 3600))
        backfill = max(1, min(int(body.get("backfill_days") or 90), 3650))
        # Omission preserves inheritance and later edits in AI API 管理. An explicit
        # empty selection means "follow default", even when the effective IDs match.
        model = effective_purpose_model("judicial_messages")
        change_model = False
        if "ai_model" in body:
            if not isinstance(body["ai_model"], str):
                raise HTTPException(400, "请选择分析模型或跟随默认模型")
            choice = body["ai_model"].strip()
            policy = _sms_model_policy(model)
            change_model = choice != policy["selected"]
            if change_model:
                if callbacks.get("require_management"):
                    callbacks["require_management"](request)
                if choice and not any(item["value"] == choice for group in policy["groups"] for item in group["models"]):
                    raise HTTPException(400, "此模型已隐藏或服务未配置，请重新选择或在 AI API 管理中调整")
                model = choice or policy["default_model"]
        recipient_phones: List[str] = []
        suffix = str(body['court_phone_suffix']).strip().upper() if 'court_phone_suffix' in body else None
        if suffix and not re.fullmatch(r'[0-9]{4}', suffix):
            raise HTTPException(status_code=400, detail='手机号后四位须为四位数字')
        for raw in body.get("recipient_phones") or []:
            phone = re.sub(r"\D", "", _norm(raw))
            if phone and not re.fullmatch(r"1\d{10}", phone):
                raise HTTPException(status_code=400, detail=f"收件手机号格式不正确：{raw}")
            if phone and phone not in recipient_phones:
                recipient_phones.append(phone)
        if len(recipient_phones) > 3:
            raise HTTPException(status_code=400, detail='最多设置三个收件手机号，请删除多余号码后保存')
        with get_db() as conn:
            if suffix is not None:
                conn.execute('UPDATE case_manager_message_settings SET court_phone_suffix=? WHERE id=1', (suffix,))
            conn.execute("UPDATE case_manager_message_settings SET enabled=?,poll_interval_seconds=?,backfill_days=?,ai_enabled=?,ai_model=?,recipient_phones_json=?,updated_at=? WHERE id=1", (1 if body.get("enabled", True) else 0,interval,backfill,1 if body.get("ai_enabled", True) else 0,model,_json(recipient_phones),stamp))
            if "trusted_senders" in body:
                conn.execute("DELETE FROM case_manager_trusted_senders")
                for item in body.get("trusted_senders") or []:
                    sender = _norm(item.get("sender"))
                    if sender: conn.execute("INSERT INTO case_manager_trusted_senders(sender,institution,verified,created_at,updated_at) VALUES (?,?,?,?,?)", (sender,_norm(item.get("institution")),1 if item.get("verified") else 0,stamp,stamp))
            conn.commit()
        if change_model:
            prefs = ai_config.load_ai_prefs()
            purposes = dict(prefs.get("purpose_models") or {})
            if choice:
                purposes["judicial_messages"] = choice
            else:
                purposes.pop("judicial_messages", None)
            ai_config.save_ai_prefs({**prefs, "purpose_models": purposes})
        return {"ok": True, "settings": settings()}

    @app.get("/api/case-manager/judicial-messages")
    def list_messages(q: str = "", status: str = "", category: str = "", institution: str = "", case_no: str = "", case_id: int = 0, date_from: str = "", date_to: str = "", new_only: int = 0, page: int = 1, page_size: int = 50, home: bool = False):
        # Include historical deliveries before counting and paging. Never open
        # files for the list or replace a classification confirmed by hand.
        display_category = """CASE WHEN m.workflow_status<>'confirmed'
            AND m.category IN ('','材料或电子送达','裁判文书送达','其他重要通知')
            AND (preservation_delivery(m.raw_body,'') OR EXISTS (
                SELECT 1 FROM case_manager_message_documents d WHERE d.message_id=m.id
                AND preservation_delivery('',COALESCE(NULLIF(d.original_filename,''),d.final_filename,''))))
            THEN '保全/执行' ELSE m.category END"""
        where = ["COALESCE(m.is_deleted,0)=0"]; args: List[Any] = []
        if home: where.append("m.workflow_status<>'ignored'")
        if new_only: where.append("COALESCE(m.is_new,0)=1")
        if status: where.append("m.workflow_status=?"); args.append(status)
        if category: where.append(f"{display_category}=?"); args.append(category)
        if institution: where.append("m.institution LIKE ?"); args.append(f"%{institution}%")
        if case_no: where.append("m.case_numbers_json LIKE ?"); args.append(f"%{case_no}%")
        if case_id: where.append("COALESCE(m.matched_case_id,m.suggested_case_id)=?"); args.append(case_id)
        if date_from: where.append("date(m.received_at)>=date(?)"); args.append(date_from)
        if date_to: where.append("date(m.received_at)<=date(?)"); args.append(date_to)
        if q:
            where.append(f"(m.raw_body LIKE ? OR m.institution LIKE ? OR {display_category} LIKE ? OR m.case_numbers_json LIKE ? OR c.title LIKE ?)"); args.extend([f"%{q}%"]*5)
        size = max(1,min(page_size,200)); offset = max(0,page-1)*size
        sql_where = " AND ".join(where)
        with get_db() as conn:
            conn.create_function("preservation_delivery", 2, is_preservation_delivery, deterministic=True)
            total = conn.execute(f"SELECT count(*) FROM case_manager_judicial_messages m LEFT JOIN case_manager_cases c ON c.id=COALESCE(m.matched_case_id,m.suggested_case_id) WHERE {sql_where}", args).fetchone()[0]
            rows = conn.execute(f"""SELECT m.*,COALESCE(c.title,'') AS case_title,{display_category} AS display_category FROM case_manager_judicial_messages m
                 LEFT JOIN case_manager_cases c ON c.id=COALESCE(m.matched_case_id,m.suggested_case_id)
                 WHERE {sql_where} ORDER BY datetime(m.received_at) DESC,m.id DESC LIMIT ? OFFSET ?""", [*args,size,offset]).fetchall()
        items = []
        for row in rows:
            if home:
                item = {key: row[key] for key in ("id", "received_at", "category", "institution", "workflow_status",
                                                 "matched_case_id", "suggested_case_id", "case_numbers_json", "case_title")}
                if row["category"] == "变更/取消":
                    fields = _loads(row["extracted_json"], {})
                    times = fields.get("datetimes") or []
                    if (fields.get("hearing_schedule_change") == "rescheduled" and len(times) == 2
                            and times[1] == fields.get("event_at") and times[0] != times[1]
                            and has_original_hearing_time(row["raw_body"], row["received_at"], times[0])):
                        item["original_hearing_at"], item["replacement_hearing_at"] = times
            else:
                item = dict(row)
                item.pop("display_category")
                item["raw_body_preview"] = (item.get("raw_body") or "")[:260]
                item.pop("analysis_json", None)
                item.pop("extracted_json", None)
            item["category"] = row["display_category"]
            item["status_label"] = STATUS_LABELS.get(item["workflow_status"],item["workflow_status"])
            items.append(item)
        return {"items":items,"total":total,"page":page,"page_size":size,"categories":CATEGORIES,"statuses":STATUS_LABELS}

    @app.post("/api/case-manager/judicial-messages/read-bulk")
    async def read_messages_bulk(request: Request):
        body = await request.json()
        message_ids = list(dict.fromkeys(int(value) for value in (body.get("message_ids") or []) if int(value) > 0))
        mark_all = bool(body.get("all_new"))
        if not mark_all and not message_ids:
            raise HTTPException(status_code=400, detail="请选择需要标记为已读的短信")
        stamp = _now()
        with get_db() as conn:
            if mark_all:
                cur = conn.execute(
                    "UPDATE case_manager_judicial_messages SET is_new=0,updated_at=? WHERE COALESCE(is_deleted,0)=0 AND is_new=1",
                    (stamp,),
                )
            else:
                placeholders = ",".join("?" for _ in message_ids)
                cur = conn.execute(
                    f"UPDATE case_manager_judicial_messages SET is_new=0,updated_at=? WHERE id IN ({placeholders}) AND COALESCE(is_deleted,0)=0",
                    [stamp, *message_ids],
                )
            conn.commit()
        return {"ok":True,"read_count":int(cur.rowcount or 0)}

    @app.post("/api/case-manager/judicial-messages/delete-bulk")
    async def delete_messages_bulk(request: Request):
        body = await request.json()
        message_ids = list(dict.fromkeys(int(value) for value in (body.get("message_ids") or []) if int(value) > 0))
        if not message_ids:
            raise HTTPException(status_code=400, detail="请选择需要删除的短信")
        if len(message_ids) > 500:
            raise HTTPException(status_code=400, detail="单次最多删除500条短信")
        stamp = _now(); placeholders = ",".join("?" for _ in message_ids)
        with get_db() as conn:
            rows = conn.execute(
                f"""SELECT id,fingerprint,source_guid,source_rowid,received_at
                    FROM case_manager_judicial_messages
                    WHERE id IN ({placeholders}) AND COALESCE(is_deleted,0)=0""",
                message_ids,
            ).fetchall()
            deleted_ids = [int(row["id"]) for row in rows]
            linked_count = 0
            if deleted_ids:
                deleted_placeholders = ",".join("?" for _ in deleted_ids)
                linked_count = int(conn.execute(
                    f"SELECT count(DISTINCT message_id) FROM case_manager_message_links WHERE message_id IN ({deleted_placeholders})",
                    deleted_ids,
                ).fetchone()[0] or 0)
                for row in rows:
                    conn.execute(
                        "INSERT OR REPLACE INTO case_manager_message_fingerprints(fingerprint,source_guid,source_rowid,received_at,disposition,created_at) VALUES (?,?,?,?,?,?)",
                        (row["fingerprint"],row["source_guid"],row["source_rowid"],row["received_at"],"deleted",stamp),
                    )
                # Soft-delete the inbox record so linked hearings, todos,
                # ledgers and memos keep their source relation and audit trail.
                conn.execute(
                    f"""UPDATE case_manager_judicial_messages
                        SET raw_body='',sender='',service='',institution='',category='',
                            extracted_json='{{}}',analysis_json='{{}}',candidate_cases_json='[]',
                            case_numbers_json='[]',analysis_error='',is_new=0,is_deleted=1,
                            deleted_at=?,updated_at=?
                        WHERE id IN ({deleted_placeholders})""",
                    [stamp, stamp, *deleted_ids],
                )
            conn.commit()
        return {"ok":True,"deleted_count":len(deleted_ids),"deleted_ids":deleted_ids,"linked_count":linked_count,"skipped_count":len(message_ids)-len(deleted_ids)}

    @app.get("/api/case-manager/judicial-messages/{message_id}/documents")
    def list_message_documents(message_id: int):
        message = get_message(message_id)
        return {"items": message["documents"]}

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/discover")
    def rediscover_message_documents(message_id: int):
        message = get_message(message_id)
        return {"items": discover_documents(message_id, message.get("raw_body") or "")}

    @app.get("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download-progress")
    async def message_document_download_progress(message_id: int, document_id: int):
        with get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE id=? AND message_id=?",
                (document_id, message_id),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文书任务不存在")
        return download_progress.snapshot(message_id, document_id)

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download")
    async def download_message_document(message_id: int, document_id: int, request: Request):
        body = await request.json()
        with get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE id=? AND message_id=?",
                (document_id, message_id),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文书任务不存在")
        document, progress = await download_progress.run(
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
        with get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE id=? AND message_id=?",
                (document_id, message_id),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文书任务不存在")
        return {"ok": True, "document": archive_document(document_id, case_id)}

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/import")
    async def import_message_document(message_id: int, document_id: int, file: UploadFile = File(...)):
        filename = file.filename or "法院文书"
        content = await file.read(MAX_DOCUMENT_BYTES + 1)
        if len(content) > MAX_DOCUMENT_BYTES:
            raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
        valid, detected = _valid_document(content, filename, file.content_type or "")
        if not valid:
            raise HTTPException(status_code=400, detail="请选择 PDF、Word 或图片文书")
        if Path(filename).suffix.lower() != detected:
            filename = f"{Path(filename).stem}{detected}"
        with get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE id=? AND message_id=?",
                (document_id, message_id),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="文书任务不存在")
            staging_path = stage_document(document_id, content, filename)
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
        return {"ok": True, "document": next(item for item in document_rows(message_id) if item["id"] == document_id)}

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/browser-download")
    async def browser_download_message_document(message_id: int, document_id: int):
        with get_db() as conn:
            row = conn.execute(
                """SELECT d.*,m.matched_case_id FROM case_manager_message_documents d
                   JOIN case_manager_judicial_messages m ON m.id=d.message_id
                   WHERE d.id=? AND d.message_id=?""",
                (document_id, message_id),
            ).fetchone()
        if not row or not row["source_url"]:
            raise HTTPException(status_code=404, detail="没有可接管的文书链接")
        _validate_public_url(row["source_url"])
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
                "documents": document_rows(message_id),
            }
        try:
            from playwright.async_api import TimeoutError as PlaywrightTimeoutError
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise HTTPException(status_code=501, detail="当前版本未安装浏览器接管组件") from exc
        with get_db() as conn:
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
                executable = _browser_executable()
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
                    if downloaded_file.stat().st_size > MAX_DOCUMENT_BYTES:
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
            staging_path = stage_document(document_id, content, filename)
            with get_db() as conn:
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
            return {"ok": True, "document": next(item for item in document_rows(message_id) if item["id"] == document_id)}
        except HTTPException:
            raise
        except Exception as exc:
            friendly_error = _friendly_browser_error(exc)
            with get_db() as conn:
                conn.execute(
                    "UPDATE case_manager_message_documents SET status='needs_login',last_error=?,updated_at=? WHERE id=?",
                    (friendly_error, _now(), document_id),
                )
                conn.commit()
            raise HTTPException(status_code=408, detail=friendly_error) from exc

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/verification/start")
    async def start_document_verification(message_id: int, document_id: int):
        document = verification_document(message_id, document_id)
        await close_verification(document_id)
        client = gdems_client(document["source_url"])
        session = {
            "client": client,
            "source_url": document["source_url"],
            "delivery_id": _gdems_delivery_id(document["source_url"]),
            "expires_at": dt.datetime.now().timestamp() + 10 * 60,
        }
        delivery_verifications[document_id] = session
        try:
            page = await gdems_request(session, "GET", document["source_url"])
            if page.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"送达页打开失败（HTTP {page.status_code}）")
            if (
                _gdems_delivery_id(str(page.url)) == session["delivery_id"]
                and _is_gdems_identity_page(page.text)
            ):
                await close_verification(document_id)
                return {"ok": True, "mode": "phone_suffix"}
            captcha_url = urllib.parse.urljoin(str(page.url), "/servlet/validateCodeServlet")
            captcha = await gdems_request(session, "GET", captcha_url)
            if captcha.status_code != 200 or not captcha.content:
                raise HTTPException(status_code=502, detail="图形验证码获取失败")
        except BaseException:
            await close_verification(document_id)
            raise
        media_type = (captcha.headers.get("content-type") or "image/jpeg").split(";", 1)[0]
        return {
            "ok": True,
            "captcha": f"data:{media_type};base64,{base64.b64encode(captcha.content).decode('ascii')}",
            "expires_in": 600,
        }

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/verification/send-code")
    async def send_document_verification_code(message_id: int, document_id: int, request: Request):
        verification_document(message_id, document_id)
        session = verification_session(document_id)
        body = await request.json()
        phone = re.sub(r"\D", "", _norm(body.get("phone")))
        captcha = _norm(body.get("captcha"))
        if not re.fullmatch(r"1\d{10}", phone):
            raise HTTPException(status_code=400, detail="请输入正确的 11 位收件手机号")
        if not captcha:
            raise HTTPException(status_code=400, detail="请输入图形验证码")
        endpoint = urllib.parse.urljoin(session["source_url"], "/v3/dzsd/getCode")
        response = await gdems_request(
            session,
            "POST",
            endpoint,
            data={"id": session["delivery_id"], "photoCode": captcha, "number": phone},
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="送达平台未返回有效的验证码结果") from exc
        if str(payload.get("result")) != "1":
            raise HTTPException(status_code=400, detail=_norm(payload.get("errorDetail")) or "验证码发送失败")
        session["expires_at"] = dt.datetime.now().timestamp() + 10 * 60
        return {"ok": True, "message": "短信验证码已发送", "retry_after": 120}

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/verification/complete")
    async def complete_document_verification(message_id: int, document_id: int, request: Request):
        document = verification_document(message_id, document_id)
        session = verification_session(document_id)
        body = await request.json()
        code = _norm(body.get("code"))
        case_id = int(body.get("case_id") or document.get("matched_case_id") or document.get("suggested_case_id") or 0)
        if not code and not session.get("verified"):
            raise HTTPException(status_code=400, detail="请输入短信验证码")
        if not session.get("verified"):
            endpoint = urllib.parse.urljoin(session["source_url"], "/v3/dzsd/validateCode")
            response = await gdems_request(
                session,
                "POST",
                endpoint,
                data={"id": session["delivery_id"], "code": code},
            )
            try:
                payload = response.json()
            except ValueError as exc:
                raise HTTPException(status_code=502, detail="送达平台未返回有效的验证结果") from exc
            if str(payload.get("result")) != "1":
                raise HTTPException(status_code=400, detail=_norm(payload.get("errorDetail")) or "短信验证码不正确")
            session["verified"] = True
            session["expires_at"] = dt.datetime.now().timestamp() + 10 * 60

        page = await gdems_request(session, "GET", session["source_url"])
        if page.status_code >= 400:
            raise HTTPException(status_code=502, detail="验证成功，但文书页面打开失败")
        try:
            (JUDICIAL_STAGING_DIR / f"gdems-page-{document_id}.html").write_text(
                page.text, encoding="utf-8"
            )
        except OSError:
            pass
        downloads = await gdems_page_downloads(session, page)
        if not downloads:
            diagnostic_path = JUDICIAL_STAGING_DIR / f"gdems-diagnostic-{document_id}.log"
            try:
                diagnostic_path.write_text(
                    "\n".join(session.get("download_diagnostics") or []), encoding="utf-8"
                )
            except OSError:
                pass
            raise HTTPException(
                status_code=502,
                detail="收件验证已通过，自动下载仍未取得文书；可直接点击“重试自动下载”，无需再次获取验证码",
            )
        result_ids: List[int] = []
        stamp = _now()
        for index, (content, filename, content_type, source_url) in enumerate(downloads):
            item_id = document_id
            if index:
                key = hashlib.sha256(source_url.encode()).hexdigest()
                with get_db() as conn:
                    conn.execute(
                        """INSERT OR IGNORE INTO case_manager_message_documents
                           (message_id,source_kind,source_url,source_path,original_filename,status,created_at,updated_at)
                           VALUES (?,'delivery_item',?,?,?,'discovered',?,?)""",
                        (message_id, document["source_url"], key, filename[:240], stamp, stamp),
                    )
                    row = conn.execute(
                        """SELECT id FROM case_manager_message_documents
                           WHERE message_id=? AND source_kind='delivery_item' AND source_url=? AND source_path=?""",
                        (message_id, document["source_url"], key),
                    ).fetchone()
                    conn.commit()
                    item_id = int(row["id"])
            staging_path = stage_document(item_id, content, filename)
            with get_db() as conn:
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='waiting_confirmation',staging_path=?,original_filename=?,mime_type=?,
                           sha256=?,last_error='',updated_at=? WHERE id=?""",
                    (staging_path, filename[:240], content_type[:120], hashlib.sha256(content).hexdigest(), stamp, item_id),
                )
                conn.commit()
            if case_id:
                archive_document(item_id, case_id)
            result_ids.append(item_id)
        await close_verification(document_id)
        return {
            "ok": True,
            "archived": bool(case_id),
            "downloaded_count": len(result_ids),
            "documents": document_rows(message_id),
        }

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/open")
    def open_message_document(message_id: int, document_id: int):
        item = next(
            (row for row in document_rows(message_id) if int(row["id"]) == document_id),
            None,
        )
        if not item:
            raise HTTPException(status_code=404, detail="文书任务不存在")
        path = item.get("absolute_path") if item["status"] == "archived" else item.get("staging_path")
        if not path or not Path(path).is_file():
            raise HTTPException(status_code=404, detail="文书文件当前不可用")
        if sys.platform != "darwin":
            raise HTTPException(status_code=501, detail="当前系统不支持 Finder 打开")
        subprocess.Popen(["open", "-R", path])
        return {"ok": True}

    def preservation_draft(message, *, scan=False):
        if message["is_deleted"] or message["workflow_status"] == "ignored":
            return {}
        with get_db() as conn:
            paths = {doc["id"]: source_path(conn, doc, JUDICIAL_STAGING_DIR) for doc in message["documents"]}
        for doc in message["documents"]:
            doc["preservation_available"] = bool(doc["sha256"] and paths[doc["id"]])
        return preservation_suggestion(
            message, message["documents"], scan=scan,
            resolve_path=lambda doc: paths[doc["id"]] if doc["preservation_available"] else None,
        )

    @app.get("/api/case-manager/judicial-messages/{message_id}")
    def message_detail(message_id: int, request: Request = None):
        message = get_message(message_id)
        if request is None or any(link["target_type"] == "preservation" for link in message["links"]):
            return message
        try:
            require_local_matter_request(request)
        except HTTPException:
            # Remote clients can still read SMS details, but never inspect host files.
            return message
        draft = preservation_draft(message)
        message["preservation_suggestion"] = draft
        if draft.get("detected"):
            if message["workflow_status"] != "confirmed" and message["category"] in (
                    "", "材料或电子送达", "裁判文书送达", "其他重要通知"):
                message["category"] = "保全/执行"
            if draft["document_ids"]:
                message["default_destinations"].append("preservation")
        return message

    @app.post("/api/case-manager/judicial-messages/{message_id}/preservation-scan")
    def scan_preservation_documents(message_id: int, request: Request):
        require_local_matter_request(request)
        return {"preservation_suggestion": preservation_draft(get_message(message_id), scan=True)}

    @app.post("/api/case-manager/judicial-messages/scan")
    async def scan_messages(): return await scan_once(True)

    @app.post("/api/case-manager/judicial-messages/{message_id}/reanalyze")
    async def reanalyze_message(message_id: int): return await analyze_saved(message_id, True)

    @app.post("/api/case-manager/judicial-messages/{message_id}/confirm")
    async def confirm_message(message_id: int, request: Request):
        body = await request.json(); case_id = int(body.get("case_id") or 0); category = _norm(body.get("category")); destinations = body.get("destinations") or []
        if not case_id or category not in CATEGORIES:
            raise HTTPException(status_code=400, detail="请选择案件及短信类别")
        wants_preservation = "preservation" in destinations
        if wants_preservation:
            require_local_matter_request(request)

        def confirmable_message(conn):
            row = conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=?", (message_id,)).fetchone()
            if not row or row["is_deleted"] or row["workflow_status"] == "ignored":
                raise HTTPException(status_code=404, detail="短信不存在")
            if row["matched_case_id"] and row["matched_case_id"] != case_id and (wants_preservation or conn.execute(
                """SELECT 1 FROM case_manager_message_links WHERE message_id=?
                   UNION ALL SELECT 1 FROM case_manager_message_documents WHERE message_id=? AND status='archived' LIMIT 1""",
                (message_id, message_id),
            ).fetchone()):
                raise HTTPException(status_code=409, detail="这条短信已写入或归档至其他案件，请核对关联案件")
            return dict(row)

        def commit_outputs(records=(), source_hashes=None):
            stamp = _now()
            with get_db() as conn:
                conn.execute("BEGIN IMMEDIATE")
                row = confirmable_message(conn)
                if records and preservation_links(conn, message_id):
                    return []
                if destinations:
                    links = create_outputs(conn, row, case_id, category, destinations, body.get("fields") or {}, "manual")
                    if records:
                        ids = {i for record in records for i in record["document_ids"]}
                        paths = checked_sources(conn, message_id, case_id, ids, source_hashes,
                                                JUDICIAL_STAGING_DIR, archived_only=True)
                        title = conn.execute("SELECT title FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()[0]
                        written = set()
                        for record in records:
                            sources = [paths[i] for i in record["document_ids"]]
                            item_id = callbacks["save_sms_preservation"](
                                conn, {**record, "case_id": case_id, "title": title}, sources,
                            )
                            if item_id in written:
                                continue
                            written.add(item_id)
                            conn.execute("""INSERT INTO case_manager_message_links
                                (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                                VALUES (?,?,?,?,'manual',?,?)""",
                                (message_id, case_id, preservation_target(item_id), item_id, stamp, stamp))
                            links.append({"target_type": "preservation", "target_id": item_id})
                    conn.execute(
                        """UPDATE case_manager_judicial_messages SET matched_case_id=?,category=?,workflow_status='confirmed',
                           decision_mode='manual',confirmed_at=?,updated_at=? WHERE id=?""",
                        (case_id, category, stamp, stamp, message_id),
                    )
                else:
                    case = conn.execute("SELECT 1 FROM case_manager_cases WHERE id=? AND COALESCE(source_status,'active')='active'", (case_id,)).fetchone()
                    if row["matched_case_id"] != case_id or not case:
                        raise HTTPException(status_code=400, detail="请选择写入目标，或先确认关联案件")
                    links = []
                conn.commit()
            return links

        def confirm_local_preservations():
            # Archive only explicitly selected, already downloaded originals.
            # The existing archive is durable even when the later batch fails.
            records = confirmed_records(body.get("preservation_records"))
            ids = {i for record in records for i in record["document_ids"]}
            hashes = body.get("preservation_document_hashes", {})
            with callbacks["preservation_sync_lock"]():
                with case_folder_lock:
                    with get_db() as conn:
                        confirmable_message(conn)
                        if preservation_links(conn, message_id):
                            return []
                        if not conn.execute("""SELECT 1 FROM case_manager_cases
                                WHERE id=? AND COALESCE(source_status,'active')='active'""", (case_id,)).fetchone():
                            raise HTTPException(404, "关联案件不存在或已结案")
                    if not case_folder_available(case_id):
                        raise HTTPException(409, "请先在案件信息中绑定可用的本地文件夹，再重试写入财产保全")
                    with get_db() as conn:
                        checked_sources(conn, message_id, case_id, ids, hashes, JUDICIAL_STAGING_DIR)
                    for doc_id in sorted(ids):
                        archive_document(doc_id, case_id, preservation_hash=hashes[str(doc_id)])
                    links = commit_outputs(records, hashes)
                for link in links:
                    if link["target_type"] == "preservation":
                        sync_output_calendar("preservation", link["target_id"])
            return links

        async def run_confirmation():
            yield {"stage": "writing"}
            links = await run_in_threadpool(confirm_local_preservations) if wants_preservation else commit_outputs()
            yield {"stage": "syncing"}
            for link in links:
                if link["target_type"] in {"hearing","todo"}:
                    sync_output_calendar(link["target_type"], link["target_id"])
            documents = [] if wants_preservation else list(document_rows(message_id))
            total = len(documents)
            failures = []
            yield {"stage": "documents", "completed": 0, "total": total}
            for index, document in enumerate(documents):
                document_id = int(document["id"])
                with get_db() as conn:
                    current = conn.execute("SELECT status FROM case_manager_message_documents WHERE id=?", (document_id,)).fetchone()
                try:
                    if current and current["status"] in {"discovered", "failed", "needs_login"}:
                        await process_document(document_id, case_id)
                    elif current and current["status"] in {"waiting_confirmation", "downloaded", "verified"}:
                        archive_document(document_id, case_id)
                except HTTPException as exc:
                    failures.append({"id": document_id, "error": str(exc.detail)[:1000]})
                yield {"stage": "documents", "completed": index + 1, "total": total}
            # A generic delivery URL may reveal a preservation notice only after download.
            # Offer the draft for review without writing a new destination on this pass.
            message = await run_in_threadpool(message_detail, message_id, request) if documents else get_message(message_id)
            yield {"stage": "done", "ok": True, "message": message, "document_failures": failures}

        if request.query_params.get("stream") == "1":
            async def stream():
                try:
                    async for event in run_confirmation():
                        yield json.dumps(event, ensure_ascii=False) + "\n"
                except Exception as exc:
                    yield json.dumps({"stage": "error", "message": str(getattr(exc, "detail", "") or "处理失败，请查看短信状态后重试")}, ensure_ascii=False) + "\n"
            return StreamingResponse(stream(), media_type="application/x-ndjson")
        result = None
        async for result in run_confirmation():
            pass
        return {"ok": True, "message": result["message"], "document_failures": result["document_failures"]}

    @app.post("/api/case-manager/judicial-messages/{message_id}/ignore")
    def ignore_message(message_id: int):
        stamp = _now()
        with get_db() as conn:
            row = conn.execute("SELECT fingerprint,source_guid,source_rowid,received_at,workflow_status FROM case_manager_judicial_messages WHERE id=?", (message_id,)).fetchone()
            if not row: raise HTTPException(status_code=404, detail="短信不存在")
            if row["workflow_status"] not in {"pending", "suggested"}: raise HTTPException(status_code=409, detail="已处理或已写入案件的短信不能直接忽略")
            conn.execute("INSERT OR REPLACE INTO case_manager_message_fingerprints(fingerprint,source_guid,source_rowid,received_at,disposition,created_at) VALUES (?,?,?,?,?,?)", (row["fingerprint"],row["source_guid"],row["source_rowid"],row["received_at"],"ignored",stamp))
            conn.execute("UPDATE case_manager_judicial_messages SET raw_body='',workflow_status='ignored',decision_mode='manual',updated_at=? WHERE id=?", (stamp,message_id)); conn.commit()
        return {"ok":True}

    @app.post("/api/case-manager/judicial-messages/ignore-bulk")
    async def ignore_messages_bulk(request: Request):
        body = await request.json()
        message_ids = list(dict.fromkeys(int(value) for value in (body.get("message_ids") or []) if int(value) > 0))
        if not message_ids:
            raise HTTPException(status_code=400, detail="请选择需要忽略的短信")
        if len(message_ids) > 500:
            raise HTTPException(status_code=400, detail="单次最多处理500条短信")
        stamp = _now(); placeholders = ",".join("?" for _ in message_ids)
        with get_db() as conn:
            rows = conn.execute(
                f"""SELECT id,fingerprint,source_guid,source_rowid,received_at
                    FROM case_manager_judicial_messages
                    WHERE id IN ({placeholders}) AND workflow_status IN ('pending','suggested')""",
                message_ids,
            ).fetchall()
            eligible_ids = [int(row["id"]) for row in rows]
            for row in rows:
                conn.execute(
                    "INSERT OR REPLACE INTO case_manager_message_fingerprints(fingerprint,source_guid,source_rowid,received_at,disposition,created_at) VALUES (?,?,?,?,?,?)",
                    (row["fingerprint"],row["source_guid"],row["source_rowid"],row["received_at"],"ignored",stamp),
                )
            if eligible_ids:
                eligible_placeholders = ",".join("?" for _ in eligible_ids)
                conn.execute(
                    f"UPDATE case_manager_judicial_messages SET raw_body='',workflow_status='ignored',decision_mode='manual',updated_at=? WHERE id IN ({eligible_placeholders})",
                    [stamp, *eligible_ids],
                )
            conn.commit()
        return {"ok":True,"ignored_count":len(eligible_ids),"ignored_ids":eligible_ids,"skipped_count":len(message_ids)-len(eligible_ids)}

    @app.post("/api/case-manager/judicial-messages/{message_id}/undo")
    def undo_auto_message(message_id: int):
        with get_db() as conn:
            message = conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=?", (message_id,)).fetchone()
            if not message or message["workflow_status"] != "auto_written": raise HTTPException(status_code=400, detail="只能撤销短信自动创建且尚未修改的记录")
            if any(key[0] == message_id for key in active_document_downloads) or conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE message_id=? AND status='archived' LIMIT 1", (message_id,),
            ).fetchone():
                raise HTTPException(status_code=409, detail="文书正在下载或已归档，请在文书列表中处理")
            links = [dict(row) for row in conn.execute("SELECT * FROM case_manager_message_links WHERE message_id=? AND creation_mode='auto'", (message_id,)).fetchall()]
            tables = {"hearing":"case_manager_hearings","todo":"case_manager_todos","ledger":"research_case_ledgers"}
            for link in links:
                table = tables.get(link["target_type"])
                if not table: raise HTTPException(status_code=409, detail="该短信包含不能自动撤销的记录")
                target = conn.execute(f"SELECT updated_at FROM {table} WHERE id=?", (link["target_id"],)).fetchone()
                if target and _norm(target["updated_at"]) != _norm(link["target_created_at"]): raise HTTPException(status_code=409, detail="自动创建的记录已被人工修改，请在对应列表中处理")
            for link in links:
                callbacks["delete_calendar_sync_record"](link["target_type"],link["target_id"])
                if link["target_type"] == "hearing": conn.execute("DELETE FROM research_case_ledgers WHERE source_type='case_manager_hearing' AND source_id=?", (link["target_id"],))
                conn.execute(f"DELETE FROM {tables[link['target_type']]} WHERE id=?", (link["target_id"],))
            conn.execute("DELETE FROM case_manager_message_links WHERE message_id=?", (message_id,))
            conn.execute("UPDATE case_manager_judicial_messages SET workflow_status='suggested',decision_mode='manual',matched_case_id=NULL,confirmed_at='',updated_at=? WHERE id=?", (_now(),message_id)); conn.commit()
        return {"ok":True,"message":get_message(message_id)}

    async def scheduler_loop() -> None:
        await asyncio.sleep(5)
        while True:
            try: await scan_once(False)
            except Exception as exc: print(f"[judicial-messages] scan failed: {exc}")
            with get_db() as conn: interval = int(conn.execute("SELECT poll_interval_seconds FROM case_manager_message_settings WHERE id=1").fetchone()[0] or 300)
            await asyncio.sleep(max(60,min(interval,3600)))

    @app.on_event("startup")
    async def start_message_scheduler():
        from .platform_capabilities import enabled
        if not enabled('messages_sync'): return
        if os.environ.get("JUDICIAL_SMS_SCHEDULER_DISABLED") == "1": return
        if scheduler["task"] is None or scheduler["task"].done(): scheduler["task"] = asyncio.create_task(scheduler_loop())

    @app.on_event("shutdown")
    async def stop_message_scheduler():
        if scheduler["task"]: scheduler["task"].cancel(); scheduler["task"] = None

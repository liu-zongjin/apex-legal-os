"""Local judicial SMS inbox, source links and list operations."""

from __future__ import annotations

import datetime as dt
import json
import secrets
import sqlite3
from typing import Any, Callable, Dict, List

from fastapi import HTTPException, Request

from . import ai_config
from .judicial_preservation import is_preservation_delivery
from .judicial_preservation_writes import preservation_target
from .judicial_sms_parsing import _norm, has_original_hearing_time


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


def _now() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(value: Any, fallback: Any) -> Any:
    try:
        return json.loads(value or "")
    except (TypeError, ValueError, json.JSONDecodeError):
        return fallback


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
                (ai_config.DEFAULT_AI_MODEL, secrets.token_hex(32), stamp),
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


def register_inbox_routes(app, get_db: Callable[[], Any]) -> None:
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
                 WHERE {sql_where} ORDER BY datetime(CASE
                    WHEN m.service IN ('manual-phone','manual-iphone-shortcut','manual-iphone-shortcut-retry') AND m.received_at=''
                    THEN m.created_at ELSE m.received_at END) DESC,m.id DESC LIMIT ? OFFSET ?""", [*args,size,offset]).fetchall()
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


def register_ignore_routes(app, get_db: Callable[[], Any]) -> None:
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

"""Settings and home notices for automated judicial case work."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
from pathlib import Path

from fastapi import HTTPException, Request

from .matter_local_links import local
from .platform_files import has_opener, run as run_desktop


DEFAULTS = {"court_hearings": True, "court_deliveries": True, "sms_write": True, "sms_downloads": False}
SOURCE_LABELS = {"court_online": "一张网", "judicial_sms": "司法短信"}
DELIVERY_ARCHIVE_SCOPE_KEY = "judicial_delivery_archive_scope"
DELIVERY_ARCHIVE_SCOPES = ("new", "recent", "all")
COURT_DELIVERY_TIMEZONE = dt.timezone(dt.timedelta(hours=8))


def add_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS case_manager_judicial_automation_settings (
        key TEXT PRIMARY KEY, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS case_manager_judicial_automation_notices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL CHECK(kind IN ('hearing','delivery')),
        source TEXT NOT NULL CHECK(source IN ('court_online','judicial_sms')),
        source_id INTEGER NOT NULL,
        case_id INTEGER NOT NULL REFERENCES case_manager_cases(id) ON DELETE CASCADE,
        hearing_id INTEGER REFERENCES case_manager_hearings(id) ON DELETE CASCADE,
        file_count INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL,
        dismissed INTEGER NOT NULL DEFAULT 0,
        UNIQUE(kind,source,source_id,case_id))""")
    conn.execute("""CREATE INDEX IF NOT EXISTS idx_judicial_automation_notices_visible
        ON case_manager_judicial_automation_notices(dismissed,kind,updated_at DESC,id DESC)""")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_judicial_automation_notice_hearing
        ON case_manager_judicial_automation_notices(hearing_id) WHERE hearing_id IS NOT NULL""")


def automation_enabled(conn, key):
    default = DEFAULTS[key]
    row = conn.execute("SELECT enabled FROM case_manager_judicial_automation_settings WHERE key=?", (key,)).fetchone()
    return bool(row[0]) if row else default


def _delivery_archive_window(conn) -> tuple[str, dt.datetime | None]:
    row = conn.execute(
        "SELECT value_json,updated_at FROM app_preferences WHERE preference_key=?",
        (DELIVERY_ARCHIVE_SCOPE_KEY,),
    ).fetchone()
    if not row:
        return "new", dt.datetime.now(dt.timezone.utc)
    scope = json.loads(row[0])
    if scope == "all":
        return scope, None
    since = dt.datetime.fromisoformat(row[1])
    if scope == "recent":
        since -= dt.timedelta(days=30)
    return scope, since


def delivery_archive_filter(conn, *, naive_timezone: dt.tzinfo | None = None):
    """Build a date predicate usable both in SQLite queries and before downloading."""
    _, since = _delivery_archive_window(conn)

    def includes(value) -> bool:
        if since is None:
            return True
        timestamp = str(value or "").strip()
        try:
            if len(timestamp) in (10, 13) and timestamp.isascii() and timestamp.isdecimal():
                scale = 1000 if len(timestamp) == 13 else 1
                received_at = dt.datetime.fromtimestamp(int(timestamp) / scale, dt.timezone.utc)
            else:
                iso = timestamp.replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-")
                received_at = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
        except (ValueError, OverflowError, OSError):
            return False
        if received_at.tzinfo is None:
            received_at = received_at.replace(tzinfo=naive_timezone).astimezone()
        return received_at >= since

    return includes


def record_hearing_notice(conn, *, source, hearing_id):
    conn.execute("""INSERT INTO case_manager_judicial_automation_notices
        (kind,source,source_id,case_id,hearing_id,updated_at)
        SELECT 'hearing',?,id,case_id,id,? FROM case_manager_hearings WHERE id=?
        ON CONFLICT DO NOTHING""", (source, dt.datetime.now().isoformat(timespec="microseconds"), hearing_id))


def record_delivery_notice(conn, *, source, source_id, case_id, file_count):
    if file_count < 1:
        return
    conn.execute("""INSERT INTO case_manager_judicial_automation_notices
        (kind,source,source_id,case_id,file_count,updated_at) VALUES ('delivery',?,?,?,?,?)
        ON CONFLICT(kind,source,source_id,case_id) DO UPDATE SET
          file_count=excluded.file_count, updated_at=excluded.updated_at, dismissed=0
        WHERE excluded.file_count>case_manager_judicial_automation_notices.file_count""",
        (source, source_id, case_id, file_count, dt.datetime.now().isoformat(timespec="microseconds")))


def _home_delivery_files(conn):
    # Local file metadata survives removal of the original portal record.
    rows = conn.execute("""
        SELECT n.id AS notice_id, f.id AS file_id, f.relative_path
        FROM case_manager_judicial_automation_notices n
        JOIN case_manager_files f ON f.case_id=n.case_id AND f.category='court_document'
        WHERE n.dismissed=0 AND n.kind='delivery' AND n.source='court_online'
          AND f.source_type='court_online_attachment'
          AND CASE WHEN json_valid(f.metadata_json) THEN
              json_extract(f.metadata_json,'$.automatic')=1
              AND json_extract(f.metadata_json,'$.court_online_record_id')=n.source_id END
        UNION ALL
        SELECT DISTINCT n.id, f.id, f.relative_path
        FROM case_manager_judicial_automation_notices n
        JOIN case_manager_message_documents d ON d.message_id=n.source_id AND d.case_id=n.case_id
        JOIN case_manager_files f ON f.id=d.file_id AND f.case_id=n.case_id
        WHERE n.dismissed=0 AND n.kind='delivery' AND n.source='judicial_sms' AND d.status='archived'
        ORDER BY notice_id, file_id
    """)
    files = {}
    for row in rows:
        names = files.setdefault(row["notice_id"], [])
        if len(names) < 3:
            names.append(Path(row["relative_path"].replace("\\", "/")).name)
    return files


def home_notices(conn):
    from .case_automation import COURT_DOCUMENT_SUBDIR

    items = []
    for kind in ("hearing", "delivery"):
        rows = conn.execute("""SELECT n.*, c.title, h.hearing_at, h.location, b.subdirs_json
            FROM case_manager_judicial_automation_notices n
            JOIN case_manager_cases c ON c.id=n.case_id
            LEFT JOIN case_manager_hearings h ON h.id=n.hearing_id AND h.case_id=n.case_id
            LEFT JOIN case_manager_folder_bindings b ON b.case_id=n.case_id
            WHERE n.dismissed=0 AND n.kind=? AND COALESCE(c.source_status,'active')='active'
              AND (n.kind='delivery' OR h.id IS NOT NULL)
            ORDER BY n.updated_at DESC,n.id DESC""", (kind,)).fetchall()
        if kind == "delivery" and rows:
            files = _home_delivery_files(conn)
        for row in rows:
            item = {"id": row["id"], "title": row["title"], "source_label": SOURCE_LABELS[row["source"]],
                    "updated_at": row["updated_at"]}
            if kind == "hearing":
                item.update(type="autoHearings", label="自动添加开庭", summary=row["location"], due_at=row["hearing_at"],
                            target={"kind": "case", "view": "hearings", "item_id": row["hearing_id"]})
            else:
                try:
                    folder = json.loads(row["subdirs_json"] or "{}").get("court_document")
                except (ValueError, AttributeError):
                    folder = None
                count = row["file_count"]
                folder = folder or COURT_DOCUMENT_SUBDIR
                item.update(type="autoDeliveries", label="自动归档文书", file_count=count,
                            delivery_files=files.get(row["id"], []),
                            summary=f"已保存 {count} 份文书至 {folder}", due_at=row["updated_at"],
                            target={"kind": "deliveryFolder", "notice_id": row["id"]})
            items.append(item)
    return items


def register_routes(app, get_db):
    # Establish the default at first use of this version, before the background
    # schedulers can process any existing delivery records.
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO app_preferences(preference_key,value_json,updated_at) VALUES(?,?,?)",
            (DELIVERY_ARCHIVE_SCOPE_KEY, json.dumps("new"), dt.datetime.now(dt.timezone.utc).isoformat()),
        )
        conn.commit()

    @app.get("/api/case-manager/judicial-automation/delivery-archive-scope")
    def read_delivery_archive_scope():
        with get_db() as conn:
            scope, since = _delivery_archive_window(conn)
        return {"scope": scope, "since": since.isoformat() if since else None}

    @app.put("/api/case-manager/judicial-automation/delivery-archive-scope")
    def save_delivery_archive_scope(body: dict):
        scope = body.get("scope")
        if scope not in DELIVERY_ARCHIVE_SCOPES:
            raise HTTPException(400, "请选择有效的自动归档时间范围")
        with get_db() as conn:
            conn.execute(
                """INSERT INTO app_preferences(preference_key,value_json,updated_at) VALUES(?,?,?)
                   ON CONFLICT(preference_key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at
                   WHERE app_preferences.value_json<>excluded.value_json""",
                (DELIVERY_ARCHIVE_SCOPE_KEY, json.dumps(scope), dt.datetime.now(dt.timezone.utc).isoformat()),
            )
            scope, since = _delivery_archive_window(conn)
            conn.commit()
        return {"scope": scope, "since": since.isoformat() if since else None}

    @app.get("/api/case-manager/judicial-automation/settings")
    def read_settings():
        with get_db() as conn:
            return {key: automation_enabled(conn, key) for key in DEFAULTS}

    @app.patch("/api/case-manager/judicial-automation/settings")
    def save_settings(body: dict, request: Request):
        if body.keys() - DEFAULTS.keys() or any(type(value) is not bool for value in body.values()):
            raise HTTPException(400, "自动化设置须为有效的开关值")
        if body.get("sms_downloads"):
            local(request)
        with get_db() as conn:
            conn.executemany("""INSERT INTO case_manager_judicial_automation_settings (key,enabled) VALUES (?,?)
                ON CONFLICT(key) DO UPDATE SET enabled=excluded.enabled""", body.items())
            conn.commit()
            return {key: automation_enabled(conn, key) for key in DEFAULTS}

    @app.post("/api/case-manager/judicial-automation/notices/{notice_id}/dismiss")
    def dismiss_notice(notice_id: int):
        with get_db() as conn:
            conn.execute("UPDATE case_manager_judicial_automation_notices SET dismissed=1 WHERE id=?", (notice_id,))
            conn.commit()
        return {"ok": True}

    @app.post("/api/case-manager/judicial-automation/notices/{notice_id}/open-folder")
    def open_delivery_folder(notice_id: int, request: Request):
        from .case_automation import case_folder_lock, get_folder_binding

        local(request)
        if not has_opener():
            raise HTTPException(501, "当前系统不支持打开本地文件夹")
        with get_db() as conn:
            row = conn.execute("""SELECT n.case_id FROM case_manager_judicial_automation_notices n
                JOIN case_manager_cases c ON c.id=n.case_id
                WHERE n.id=? AND n.kind='delivery' AND COALESCE(c.source_status,'active')='active'""", (notice_id,)).fetchone()
        if not row:
            raise HTTPException(404, "送达归档提醒不存在")
        with case_folder_lock:
            binding = get_folder_binding(get_db, row["case_id"], required=True)
            root = Path(binding["real_path"])
            folder = root / binding["subdirs"]["court_document"]
            if folder.parent != root or folder.is_symlink() or not folder.is_dir():
                raise HTTPException(404, "送达归档文件夹已移动或暂不可用")
            try:
                run_desktop(["open", str(folder)], check=True, capture_output=True, timeout=15)
            except (OSError, subprocess.SubprocessError):
                raise HTTPException(500, "无法打开送达归档文件夹") from None
        return {"ok": True}

"""Judgment delivery reminders, including repair of legacy generated deadlines."""

from __future__ import annotations

import datetime as dt
import hashlib
import sqlite3
from calendar import monthrange
from typing import Any, Dict, Optional

from .case_manager_values import parse_date, to_iso
from .judicial_sms_parsing import _norm, normalize_case_no
from .legal_deadlines import civil_judgment_appeal_deadline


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


RULING_RECEIPT_NOTE = _SMS_NOTE_PREFIX + "一审裁定驳回起诉，上诉期10天。按短信与法院回执确认同日暂算，末日遇休假日顺延，请核对实际送达日。"


def judgment_deadline_date(start: dt.date, stage: str) -> Optional[dt.date]:
    if stage in {"first", "ruling"}:
        return civil_judgment_appeal_deadline(start, ruling=stage == "ruling")
    years, month = divmod(start.month - 1 + 6, 12)
    year = start.year + years
    month += 1
    return dt.date(year, month, min(start.day, monthrange(year, month)[1]))


def judgment_deadline_note(stage: str, recorded: bool, *, holiday_unconfirmed: bool = False) -> str:
    if not recorded:
        return _SMS_PENDING_NOTE
    if holiday_unconfirmed:
        return _SMS_HOLIDAY_NOTE
    if stage == "ruling":
        return _SMS_NOTE_PREFIX + "一审裁定驳回起诉，按已登记送达日计算上诉期限（10天，末日遇休假日顺延）。"
    if stage == "first":
        return _SMS_NOTE_PREFIX + "按案件已登记的一审判决送达日计算上诉期限（15天，末日遇休假日顺延）。"
    return _SMS_NOTE_PREFIX + "按案件已登记的二审判决送达日生成六个月再审审查提醒。"


def judgment_deadline_fields(stage: str, *, recorded_start: Optional[dt.date], received_at: Any = None) -> Dict[str, Any]:
    start = recorded_start or parse_date(received_at)
    deadline = judgment_deadline_date(recorded_start, stage) if recorded_start else None
    period_days = None
    if deadline:
        period_days = {"first": 15, "ruling": 10}.get(stage, (deadline - recorded_start).days)
    return {
        "start_at": start.isoformat() if start else "",
        "period_days": period_days,
        "deadline_at": deadline.isoformat() if deadline else "",
        "notes": judgment_deadline_note(stage, bool(recorded_start), holiday_unconfirmed=bool(recorded_start and not deadline)),
    }


def create_judgment_reminder(conn, document, case_id, stage, case_no, stamp, automatic):
    dates = conn.execute(
        """SELECT case_no,first_judgment_served_at,second_judgment_effective_at
           FROM case_manager_case_numbers WHERE case_id=?""", (case_id,),
    ).fetchall()
    field = "first_judgment_served_at" if stage in {"first", "ruling"} else "second_judgment_effective_at"
    recorded = {
        date for row in dates if normalize_case_no(row["case_no"]) == case_no
        if (date := parse_date(row[field]))
    }
    received = parse_date(document.get("received_at"))
    stage_note = ""
    if stage == "ruling" and not recorded and received:
        link_hash = hashlib.sha256((document.get("source_url") or "").encode()).hexdigest()
        receipt = conn.execute(
            "SELECT updated_at FROM judicial_court_receipts WHERE link_hash=? AND status='confirmed'", (link_hash,),
        ).fetchone()
        if receipt and parse_date(receipt["updated_at"]) == received:
            recorded.add(received)
            stage_note = RULING_RECEIPT_NOTE
    fields = judgment_deadline_fields(
        stage,
        recorded_start=next(iter(recorded)) if len(recorded) == 1 else None,
        received_at=document.get("received_at"),
    )
    if stage_note and fields["deadline_at"]:
        fields["notes"] = stage_note
    if not fields["start_at"]:
        return None
    case = conn.execute("SELECT title FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()
    appeal_type = "上诉" if stage in {"first", "ruling"} else "再审审查"
    aliases = {"上诉", "上诉期"} if stage in {"first", "ruling"} else {"再审审查", "申请再审", "再审申请"}
    matches = [row for row in conn.execute(
        "SELECT * FROM case_manager_appeals WHERE case_id=?", (case_id,),
    ) if row["appeal_type"] in aliases and normalize_case_no(row["case_no"]) == case_no]
    key = judgment_deadline_key(case_id, stage, case_no)
    if matches:
        # Entering a service date before archival creates a default 15-day reminder.
        if stage != "ruling" or len(matches) != 1 or len(recorded) != 1:
            return None
        row = matches[0]
        raw_key = f'first_judgment_appeal|{case_id}|{_norm(row["case_no"])}|{_norm(row["court"])}'
        if (row["notes"] not in {AUTO_FIRST_JUDGMENT_APPEAL_NOTE, AUTO_FIRST_JUDGMENT_HOLIDAY_NOTE}
                or row["source_key"] != hashlib.sha256(raw_key.encode()).hexdigest()
                or row["start_at"] != fields["start_at"]):
            return None
        item_id = row["id"]
        updated = conn.execute(
            """UPDATE case_manager_appeals SET period_days=?,deadline_at=?,notes=?,updated_at=?,source_key=?
               WHERE id=? AND NOT EXISTS (SELECT 1 FROM case_manager_audit_logs
                   WHERE entity_type='appeal' AND entity_id=? AND action='updated')""",
            (fields["period_days"], fields["deadline_at"], fields["notes"], stamp, key, item_id, item_id),
        )
        if not updated.rowcount:
            return None
    else:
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
    if stage == "ruling":
        return note == RULING_RECEIPT_NOTE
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
            (fields["period_days"], fields["deadline_at"], fields["notes"], to_iso(dt.datetime.now()), item["id"]),
        )

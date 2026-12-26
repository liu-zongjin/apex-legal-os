"""Calendar occurrences, reminder records and judgment deadline reconciliation."""

from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .case_calendar import TODO_RECURRENCE_OPTIONS, normalize_todo_recurrence
from .case_manager_values import norm, normalize_case_no, now_iso, parse_date, parse_datetime, row_dict
from .judicial_judgment_reminders import (
    AUTO_FIRST_JUDGMENT_APPEAL_NOTE, AUTO_FIRST_JUDGMENT_HOLIDAY_NOTE, RULING_RECEIPT_NOTE,
    is_generated_judgment_reminder, judgment_deadline_fields, judgment_deadline_key, judgment_reminder_status,
)
from .legal_deadlines import civil_judgment_appeal_deadline


def add_months(value: dt.datetime, months: int) -> dt.datetime:
    """Advance a timestamp while keeping month-end reminders predictable."""
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    next_month = dt.date(year + (month == 12), (month % 12) + 1, 1)
    last_day = (next_month - dt.timedelta(days=1)).day
    return value.replace(year=year, month=month, day=min(value.day, last_day))


def advance_todo_occurrence(value: dt.datetime, recurrence: str) -> Optional[dt.datetime]:
    if recurrence == "weekly":
        return value + dt.timedelta(days=7)
    if recurrence == "semimonthly":
        return value + dt.timedelta(days=15)
    if recurrence == "monthly":
        return add_months(value, 1)
    if recurrence == "bimonthly":
        return add_months(value, 2)
    if recurrence == "quarterly":
        return add_months(value, 3)
    if recurrence == "semiannual":
        return add_months(value, 6)
    return None


def todo_occurrences_between(rows: Iterable[Any], start_date: dt.date, end_date: dt.date, limit: int) -> List[Dict[str, Any]]:
    """Expand recurring todos for the in-app calendar without altering storage."""
    start_at = dt.datetime.combine(start_date, dt.time.min)
    results: List[Dict[str, Any]] = []
    for row in rows:
        item = row_dict(row)
        occurrence = parse_datetime(item.get("remind_at"))
        recurrence = normalize_todo_recurrence(item.get("recurrence"))
        if not occurrence:
            continue
        if recurrence:
            while occurrence < start_at:
                next_occurrence = advance_todo_occurrence(occurrence, recurrence)
                if not next_occurrence:
                    break
                occurrence = next_occurrence
        while occurrence and occurrence.date() <= end_date:
            if occurrence.date() >= start_date:
                expanded = {**item, "due_at": occurrence.isoformat(sep=" ")}
                if recurrence:
                    expanded["recurrence"] = recurrence
                    expanded["recurrence_label"] = TODO_RECURRENCE_OPTIONS[recurrence]
                results.append(expanded)
                if len(results) >= limit:
                    return results
            if not recurrence:
                break
            occurrence = advance_todo_occurrence(occurrence, recurrence)
    return results


def reminder_bucket(date_text: str) -> str:
    due = parse_date(date_text)
    if not due:
        return "none"
    today = dt.date.today()
    delta = (due - today).days
    if delta < 0:
        return "overdue"
    if delta == 0:
        return "today"
    if delta <= 7:
        return "week"
    if delta <= 30:
        return "month"
    return "future"


def is_current_reminder(date_text: str, overdue_days: int = 15) -> bool:
    """Include future reminders and reminders overdue by no more than the grace period."""
    due = parse_date(date_text)
    if not due:
        return False
    return due >= dt.date.today() - dt.timedelta(days=overdue_days)


def annotate_appeal_status(item: Dict[str, Any]) -> Dict[str, Any]:
    if status := judgment_reminder_status(item):
        return {**item, "deadline_at": "", "period_days": None, "reminder_status": status}
    return item


def appeal_event(row) -> Dict[str, Any]:
    item = annotate_appeal_status(dict(row))
    status = item.get("reminder_status")
    return {**item, "item_type": "appeal", "label": status or "上诉/异议",
            "event_type": status or item["appeal_type"], "reminder_type": status or item["appeal_type"],
            "due_at": item["start_at"] if status else item["deadline_at"],
            "detail": item["notes"] if status else item["case_no"]}


def source_key(*parts: Any) -> str:
    raw = "|".join(norm(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def merge_text_values(*values: Any) -> str:
    seen = set()
    merged: List[str] = []
    for value in values:
        text = norm(value)
        if not text:
            continue
        for part in text.replace("；", "\n").replace(" | ", "\n").splitlines():
            item = part.strip()
            if item and item not in seen:
                seen.add(item)
                merged.append(item)
    return "\n".join(merged)


def merge_record_text(existing: Dict[str, Any], incoming: Dict[str, Any], field: str) -> str:
    return merge_text_values(existing.get(field), incoming.get(field))


def upsert_hearing(conn, item: Dict[str, Any]) -> int:
    stamp = now_iso()
    existing = conn.execute(
        """SELECT * FROM case_manager_hearings
           WHERE case_id=? AND title=? AND reminder_type=? AND hearing_at=? AND location=?
           ORDER BY id LIMIT 1""",
        (
            item["case_id"],
            item["title"],
            item.get("reminder_type") or "开庭",
            item.get("hearing_at") or "",
            item.get("location") or "",
        ),
    ).fetchone()
    if existing:
        current = row_dict(existing)
        conn.execute(
            """UPDATE case_manager_hearings
               SET case_no=?, court=?, court_contact=?, party_contact=?, notes=?,
                   created_at=COALESCE(NULLIF(created_at, ''), ?), updated_at=?
               WHERE id=?""",
            (
                merge_record_text(current, item, "case_no"),
                merge_record_text(current, item, "court"),
                merge_record_text(current, item, "court_contact"),
                merge_record_text(current, item, "party_contact"),
                merge_record_text(current, item, "notes"),
                item.get("created_at") or stamp,
                item.get("updated_at") or stamp,
                current["id"],
            ),
        )
        return int(current["id"])
    key = item.get("source_key") or source_key("hearing", item.get("case_id"), item.get("title"), item.get("reminder_type"), item.get("hearing_at"), item.get("location"))
    cur = conn.execute(
        """INSERT INTO case_manager_hearings
           (case_id, title, reminder_type, hearing_at, location, case_no, court, court_contact, party_contact, notes, created_at, updated_at, source_key)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(source_key) DO UPDATE SET
             case_id=excluded.case_id, title=excluded.title, reminder_type=excluded.reminder_type,
             hearing_at=excluded.hearing_at, location=excluded.location, case_no=excluded.case_no,
             court=excluded.court, court_contact=excluded.court_contact, party_contact=excluded.party_contact,
             notes=excluded.notes, updated_at=excluded.updated_at
           RETURNING id""",
        (
            item["case_id"], item["title"], item.get("reminder_type") or "开庭", item.get("hearing_at") or "",
            item.get("location") or "", item.get("case_no") or "", item.get("court") or "",
            item.get("court_contact") or "", item.get("party_contact") or "", item.get("notes") or "",
            item.get("created_at") or stamp, item.get("updated_at") or stamp, key,
        ),
    )
    row = cur.fetchone()
    return int(row[0])


def upsert_todo(conn, item: Dict[str, Any]) -> int:
    stamp = now_iso()
    todo_title = item.get("todo_title") or item.get("reminder_type") or "待办事项"
    recurrence = normalize_todo_recurrence(item.get("recurrence"))
    existing = conn.execute(
        """SELECT * FROM case_manager_todos
           WHERE case_id IS ? AND title=? AND todo_title=? AND remind_at=? AND COALESCE(recurrence, '')=?
             AND COALESCE(source_key, '') NOT LIKE 'case-record-todo:%'
           ORDER BY id LIMIT 1""",
        (
            item["case_id"],
            item["title"],
            todo_title,
            item.get("remind_at") or "",
            recurrence,
        ),
    ).fetchone()
    if existing:
        current = row_dict(existing)
        conn.execute(
            """UPDATE case_manager_todos
               SET notes=?, recurrence=?, status=?, updated_at=?
               WHERE id=?""",
            (
                merge_record_text(current, item, "notes"),
                recurrence,
                item.get("status") or current.get("status") or "pending",
                item.get("updated_at") or stamp,
                current["id"],
            ),
        )
        return int(current["id"])
    key = item.get("source_key") or source_key("todo", item.get("case_id"), item.get("title"), todo_title, item.get("remind_at"), recurrence)
    cur = conn.execute(
        """INSERT INTO case_manager_todos
           (case_id, title, todo_title, remind_at, recurrence, notes, status, created_at, updated_at, source_key)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(source_key) DO UPDATE SET
             case_id=excluded.case_id, title=excluded.title, todo_title=excluded.todo_title,
             remind_at=excluded.remind_at, recurrence=excluded.recurrence, notes=excluded.notes, status=excluded.status,
             updated_at=excluded.updated_at
           RETURNING id""",
        (
            item["case_id"], item["title"], todo_title, item.get("remind_at") or "",
            recurrence, item.get("notes") or "", item.get("status") or "pending",
            item.get("created_at") or stamp, item.get("updated_at") or stamp, key,
        ),
    )
    row = cur.fetchone()
    return int(row[0])


def upsert_preservation(conn, item: Dict[str, Any]) -> tuple[int, dict]:
    stamp = now_iso()
    existing = conn.execute(
        """SELECT * FROM case_manager_preservations
           WHERE case_id=? AND title=? AND preservation_type=? AND asset_content=?
             AND start_at=? AND deadline_at=? AND COALESCE(period_years, '')=COALESCE(?, '')
           ORDER BY id LIMIT 1""",
        (
            item["case_id"],
            item["title"],
            item.get("preservation_type") or "",
            item.get("asset_content") or "",
            item.get("start_at") or "",
            item.get("deadline_at") or "",
            item.get("period_years"),
        ),
    ).fetchone()
    if existing:
        current = row_dict(existing)
        conn.execute(
            """UPDATE case_manager_preservations
               SET notes=?, created_at=COALESCE(NULLIF(created_at, ''), ?), updated_at=?
               WHERE id=?""",
            (
                merge_record_text(current, item, "notes") if item.get("notes") else current["notes"],
                item.get("created_at") or stamp,
                item.get("updated_at") or stamp,
                current["id"],
            ),
        )
        return int(current["id"]), current
    key = item.get("source_key") or source_key("preservation", item.get("case_id"), item.get("title"), item.get("preservation_type"), item.get("asset_content"), item.get("start_at"), item.get("deadline_at"), item.get("period_years"))
    cur = conn.execute(
        """INSERT INTO case_manager_preservations
           (case_id, title, preservation_type, asset_content, start_at, deadline_at, period_years, notes, created_at, updated_at, source_key)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(source_key) DO UPDATE SET
             case_id=excluded.case_id, title=excluded.title, preservation_type=excluded.preservation_type,
             asset_content=excluded.asset_content, start_at=excluded.start_at, deadline_at=excluded.deadline_at,
             period_years=excluded.period_years, notes=excluded.notes, updated_at=excluded.updated_at
           RETURNING id""",
        (
            item["case_id"], item["title"], item.get("preservation_type") or "", item.get("asset_content") or "",
            item.get("start_at") or "", item.get("deadline_at") or "", item.get("period_years"),
            item.get("notes") or "", item.get("created_at") or stamp, item.get("updated_at") or stamp, key,
        ),
    )
    row = cur.fetchone()
    return int(row[0]), {}


def upsert_appeal(conn, item: Dict[str, Any]) -> int:
    stamp = now_iso()
    existing = conn.execute(
        """SELECT * FROM case_manager_appeals
           WHERE case_id=? AND title=? AND appeal_type=? AND start_at=?
             AND COALESCE(period_days, '')=COALESCE(?, '') AND deadline_at=?
           ORDER BY id LIMIT 1""",
        (
            item["case_id"],
            item["title"],
            item.get("appeal_type") or "",
            item.get("start_at") or "",
            item.get("period_days"),
            item.get("deadline_at") or "",
        ),
    ).fetchone()
    if existing:
        current = row_dict(existing)
        conn.execute(
            """UPDATE case_manager_appeals
               SET case_no=?, court=?, court_contact=?, party_contact=?, notes=?,
                   created_at=COALESCE(NULLIF(created_at, ''), ?), updated_at=?
               WHERE id=?""",
            (
                merge_record_text(current, item, "case_no"),
                merge_record_text(current, item, "court"),
                merge_record_text(current, item, "court_contact"),
                merge_record_text(current, item, "party_contact"),
                merge_record_text(current, item, "notes"),
                item.get("created_at") or stamp,
                item.get("updated_at") or stamp,
                current["id"],
            ),
        )
        return int(current["id"])
    key = item.get("source_key") or source_key("appeal", item.get("case_id"), item.get("title"), item.get("appeal_type"), item.get("start_at"), item.get("period_days"), item.get("deadline_at"))
    cur = conn.execute(
        """INSERT INTO case_manager_appeals
           (case_id, title, appeal_type, start_at, period_days, deadline_at, case_no, court, court_contact, party_contact, notes, created_at, updated_at, source_key)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(source_key) DO UPDATE SET
             case_id=excluded.case_id, title=excluded.title, appeal_type=excluded.appeal_type,
             start_at=excluded.start_at, period_days=excluded.period_days, deadline_at=excluded.deadline_at,
             case_no=excluded.case_no, court=excluded.court, court_contact=excluded.court_contact,
             party_contact=excluded.party_contact, notes=excluded.notes, updated_at=excluded.updated_at
           RETURNING id""",
        (
            item["case_id"], item["title"], item.get("appeal_type") or "", item.get("start_at") or "",
            item.get("period_days"), item.get("deadline_at") or "", item.get("case_no") or "",
            item.get("court") or "", item.get("court_contact") or "", item.get("party_contact") or "",
            item.get("notes") or "", item.get("created_at") or stamp, item.get("updated_at") or stamp, key,
        ),
    )
    row = cur.fetchone()
    return int(row[0])


def save_judgment_appeals(conn, case_id: int, case_title: str) -> Tuple[List[int], List[int]]:
    case_numbers = [dict(row) for row in conn.execute(
        "SELECT * FROM case_manager_case_numbers WHERE case_id=? ORDER BY sort_order,id", (case_id,),
    )]
    existing = [dict(row) for row in conn.execute(
        """SELECT a.*, EXISTS(SELECT 1 FROM case_manager_audit_logs l
               WHERE l.entity_type='appeal' AND l.entity_id=a.id AND l.action='updated') AS manually_edited
           FROM case_manager_appeals a WHERE a.case_id=?""", (case_id,),
    )]
    existing_by_key = {row["source_key"]: row for row in existing}
    manual_notes = {AUTO_FIRST_JUDGMENT_APPEAL_NOTE, AUTO_FIRST_JUDGMENT_HOLIDAY_NOTE}
    auto_manual = {row["id"] for row in existing if row["notes"] in manual_notes and not row["manually_edited"]
                   and row["source_key"] == source_key("first_judgment_appeal", case_id, row["case_no"], row["court"])}
    removed_ids = set(auto_manual)
    generated_sms = set()
    changed_ids = []
    for stage, field, types in (
        ("first", "first_judgment_served_at", {"上诉", "上诉期"}),
        ("second", "second_judgment_effective_at", {"再审审查", "申请再审", "再审申请"}),
    ):
        dates_by_number = {}
        for number_row in case_numbers:
            number = normalize_case_no(number_row["case_no"])
            served = parse_date(number_row[field])
            if number and served:
                dates_by_number.setdefault(number, set()).add(served)
        for reminder in existing:
            number = normalize_case_no(reminder["case_no"])
            reminder_stage = stage
            if stage == "first" and reminder["source_key"] == judgment_deadline_key(case_id, "ruling", number):
                reminder_stage = "ruling"
            if (not number or reminder["appeal_type"] not in types
                    or reminder["source_key"] != judgment_deadline_key(case_id, reminder_stage, number)):
                continue
            generated_sms.add((stage, number))
            if reminder["manually_edited"] or not is_generated_judgment_reminder(reminder, reminder_stage):
                continue
            dates = dates_by_number.get(number, set())
            recorded_start = next(iter(dates)) if len(dates) == 1 else None
            if not dates and reminder["notes"] == RULING_RECEIPT_NOTE:
                continue
            received_at = None
            if recorded_start is None:
                source = conn.execute(
                    """SELECT m.received_at FROM case_manager_message_links l
                       JOIN case_manager_judicial_messages m ON m.id=l.message_id
                       WHERE l.target_type='appeal' AND l.target_id=? AND l.case_id=? ORDER BY l.id LIMIT 1""",
                    (reminder["id"], case_id),
                ).fetchone()
                if source:
                    received_at = source["received_at"]
                elif judgment_reminder_status(reminder) == "待核送达日":
                    received_at = reminder["start_at"]
            fields = judgment_deadline_fields(reminder_stage, recorded_start=recorded_start, received_at=received_at)
            if any(reminder[key] != value for key, value in fields.items()):
                conn.execute(
                    """UPDATE case_manager_appeals SET start_at=:start_at,period_days=:period_days,
                       deadline_at=:deadline_at,notes=:notes,updated_at=:updated_at WHERE id=:id""",
                    {**fields, "updated_at": now_iso(), "id": reminder["id"]},
                )
                changed_ids.append(reminder["id"])

    for number_row in case_numbers:
        served = parse_date(number_row["first_judgment_served_at"])
        number = normalize_case_no(number_row["case_no"])
        if not served or ("first", number) in generated_sms:
            continue
        if number and any(
            row["id"] not in auto_manual
            and row["appeal_type"] in {"上诉", "上诉期"} and normalize_case_no(row["case_no"]) == number
            for row in existing
        ):
            continue
        deadline = civil_judgment_appeal_deadline(served)
        key = source_key("first_judgment_appeal", case_id, number_row["case_no"], number_row["court"])
        row = existing_by_key.get(key)
        fields = {
            "title": case_title, "start_at": served.isoformat(),
            "period_days": 15 if deadline else None, "deadline_at": deadline.isoformat() if deadline else "",
            "notes": AUTO_FIRST_JUDGMENT_APPEAL_NOTE if deadline else AUTO_FIRST_JUDGMENT_HOLIDAY_NOTE,
        }
        if row:
            if row["id"] not in auto_manual:
                continue
            removed_ids.discard(row["id"])
            if any(row[field] != value for field, value in fields.items()):
                conn.execute(
                    """UPDATE case_manager_appeals SET title=:title,start_at=:start_at,period_days=:period_days,
                       deadline_at=:deadline_at,notes=:notes,updated_at=:updated_at WHERE id=:id""",
                    {**fields, "updated_at": now_iso(), "id": row["id"]},
                )
                changed_ids.append(row["id"])
        else:
            stamp = now_iso()
            inserted = conn.execute(
                """INSERT INTO case_manager_appeals
                   (case_id,title,appeal_type,start_at,period_days,deadline_at,case_no,court,notes,created_at,updated_at,source_key)
                   VALUES (?,?,'上诉',?,?,?,?,?,?,?,?,?) ON CONFLICT(source_key) DO NOTHING""",
                (case_id, case_title, fields["start_at"], fields["period_days"], fields["deadline_at"],
                 number_row["case_no"], number_row["court"], fields["notes"], stamp, stamp, key),
            )
            if inserted.rowcount:
                changed_ids.append(int(inserted.lastrowid))
    conn.executemany("DELETE FROM case_manager_appeals WHERE id=?", [(item_id,) for item_id in removed_ids])
    return changed_ids, sorted(removed_ids)

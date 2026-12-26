"""Apply one add-only phone operation and its durable receipt atomically."""
from datetime import date, datetime
import hashlib
from html import escape
import json
import re

from fastapi import HTTPException

from .case_calendar import DEFAULT_REMINDER_TIME
from .case_manager_values import to_iso
from .research_records import _ensure_case_research_project


_FIELDS = {
    "case": {"title", "case_number", "client", "opponent", "court", "notes"},
    "todo": {"case_id", "title", "due_date", "notes"},
    "case_note": {"case_id", "notes"},
}


def _validate(key, kind, data):
    if not isinstance(key, str) or not re.fullmatch("[a-fA-F0-9]{64}", key):
        raise HTTPException(422, "同步记录编号无效。")
    if not isinstance(kind, str) or kind not in _FIELDS or not isinstance(data, dict) or data.keys() - _FIELDS[kind]:
        raise HTTPException(422, "手机同步只支持新增案件、待办和案件备忘录。")
    item = {}
    for field in _FIELDS[kind]:
        value = data.get(field, "")
        if field == "case_id":
            if type(value) is not int or not 0 < value < 2**63:
                raise HTTPException(422, "请选择有效的关联案件。")
        else:
            if (not isinstance(value, str) or len(value) > (30000 if field == "notes" else 500)
                    or "\x00" in value or re.search(r"[\ud800-\udfff]", value)):
                raise HTTPException(422, "手机记录内容无效或过长。")
            value = value.strip()
        item[field] = value
    if kind == "case_note" and not item["notes"]:
        raise HTTPException(422, "请填写案情记录。")
    if kind != "case_note" and not item["title"]:
        raise HTTPException(422, "请填写案件名称或待办事项。")
    if kind == "case" and item["client"] and item["client"] == item["opponent"]:
        raise HTTPException(422, "委托人与对方当事人相同，请核对。")
    if kind == "todo" and item["due_date"]:
        try:
            if date.fromisoformat(item["due_date"]).isoformat() != item["due_date"]:
                raise ValueError
        except ValueError:
            raise HTTPException(422, "提醒日期请填写有效的年、月、日。") from None
    return item


def _previous(conn, key, digest):
    # No names, text or pairing credentials are stored in the receipt. Deleting
    # business data must not make a delayed retry recreate it.
    conn.execute("""CREATE TABLE IF NOT EXISTS phone_case_receipts (
        operation_key TEXT PRIMARY KEY, payload_digest TEXT NOT NULL,
        item_id INTEGER NOT NULL, case_id INTEGER NOT NULL
    ) WITHOUT ROWID""")
    row = conn.execute("SELECT * FROM phone_case_receipts WHERE operation_key=?", (key,)).fetchone()
    if row:
        if row["payload_digest"] != digest:
            raise HTTPException(409, "同一条手机记录已同步过其他内容，请核对。")
        return {"id": row["item_id"], "case_id": row["case_id"]}


def _remember(conn, key, digest, item_id, case_id):
    conn.execute("""INSERT INTO phone_case_receipts(operation_key,payload_digest,item_id,case_id)
                    VALUES (?,?,?,?)""", (key, digest, item_id, case_id))


def _new_case(services, key, digest, data):
    def lookup(conn):
        existing = _previous(conn, key, digest)
        return existing["case_id"] if existing else None

    def record(conn, case_id, add_party):
        # Names alone do not identify a person or company. Reuse the native
        # import path without copying identity data out of an existing profile.
        parties = [(group, data[field]) for field, group in (("client", "client"), ("opponent", "other"))
                   if data[field]]
        for index, (group, name) in enumerate(parties):
            add_party(conn, case_id, {
                "party_group": group, "name": name, "party_type": "其他", "role": "",
                "identity_code": "", "contact_person": "", "phone": "",
            }, index)
        _remember(conn, key, digest, case_id, case_id)

    # Leave procedural roles and stages unspecified. The normal case service
    # resolves client and opponent archives and writes the creation audit.
    case_id = services["save_case_record"]({
        "title": data["title"], "memo": data["notes"], "require_new_case": True,
        "stage_selection_explicit": True,
        "case_numbers": [{"case_no": data["case_number"], "court": data["court"]}]
                        if data["case_number"] or data["court"] else [],
    }, on_new_case=record, lookup_creation=lookup)
    return {"id": case_id, "case_id": case_id}


def _new_todo(conn, services, data):
    when = to_iso(f"{data['due_date']} {DEFAULT_REMINDER_TIME}") if data["due_date"] else ""
    # The editor merges by time and title. A queued phone item may never
    # change notes or reopen a completed item with that natural key.
    if conn.execute("""SELECT 1 FROM case_manager_todos WHERE case_id=?
                        AND TRIM(COALESCE(NULLIF(todo_title,''),title))=?
                        AND (COALESCE(remind_at,'') IN (?,?) OR datetime(remind_at)=datetime(?)) LIMIT 1""",
                    (data["case_id"], data["title"], when, data["due_date"], when)).fetchone():
        raise HTTPException(409, "该时间已有同名待办，未覆盖已有事项。")
    return services["save_imported_todo"](conn, {
        "case_id": data["case_id"], "todo_title": data["title"], "remind_at": when, "notes": data["notes"],
    })


def _new_memo(conn, data):
    project = _ensure_case_research_project(conn, data["case_id"])
    content = data["notes"]
    if "<" in content:
        # The desktop memo editor accepts rich text. Phone input is plain text.
        content = "<p>" + escape(content).replace("\n", "<br>") + "</p>"
    stamp = datetime.now().isoformat()
    row = conn.execute("""INSERT INTO research_case_memo_entries
                          (project_id,title,content,happened_at,created_at,updated_at)
                          VALUES (?,'手机补充案情',?,'',?,?)""", (project, content, stamp, stamp))
    conn.execute("UPDATE research_projects SET updated_at=? WHERE id=?", (stamp, project))
    return row.lastrowid


def apply_case_item(key: str, kind: str, data: dict) -> dict:
    item = _validate(key, kind, data)
    key = key.lower()
    digest = hashlib.sha256(json.dumps([kind, item], sort_keys=True).encode()).hexdigest()
    from .main import case_manager_services, get_db
    if kind == "case":
        return _new_case(case_manager_services, key, digest, item)
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        previous = _previous(conn, key, digest)
        if previous:
            return previous
        case_id = item["case_id"]
        active = conn.execute("""SELECT 1 FROM case_manager_cases c
            LEFT JOIN case_manager_cases p ON p.id=c.parent_series_id
            WHERE c.id=? AND COALESCE(c.source_status,'active')='active'
            AND (COALESCE(c.case_kind,'ordinary')<>'series_child'
                 OR (p.case_kind='series' AND COALESCE(p.source_status,'active')='active'))""",
            (case_id,)).fetchone()
        if not active:
            raise HTTPException(409, "关联案件已不存在或不在办理中，请重新选择。")
        saved = _new_todo(conn, case_manager_services, item) if kind == "todo" else _new_memo(conn, item)
        _remember(conn, key, digest, saved, case_id)
        return {"id": saved, "case_id": case_id}

"""Read projections shared by the series workbench, child table and workbooks."""

from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException

from .case_calendar import TODO_RECURRENCE_OPTIONS
from .case_manager_values import parse_date, parse_datetime, row_dict as _row
from .case_number_display import CASE_NUMBER_DISPLAY_SELECTION, read_case_number_display_selection
from .judicial_judgment_reminders import judgment_reminder_status
from .series_profile import (
    _detail_contact_selection, _json, _profile_columns, _profile_custom_fields,
    _profile_detail_field_mappings, _profile_public_field_order, _profile_public_field_settings,
    _profile_settings, _text, sanitize_cell_format,
)


SERIES_ATTENTION_BUCKETS = ("overdue", "upcoming", "needs_review", "history")
SERIES_REMINDER_TABLES = {
    "todo": ("case_manager_todos", "remind_at", "todo_title", "notes"),
    "hearing": ("case_manager_hearings", "hearing_at", "reminder_type", "location"),
    "preservation": ("case_manager_preservations", "deadline_at", "preservation_type", "asset_content"),
    "appeal": ("case_manager_appeals", "deadline_at", "appeal_type", "case_no"),
}
SERIES_REMINDER_SCOPE = """COALESCE(c.source_status,'active')<>'deleted'
    AND (c.id=? OR (c.parent_series_id=? AND c.case_kind='series_child'))"""


def require_case(conn: Any, case_id: int, kind: str = "") -> Dict[str, Any]:
    item = _row(conn.execute("SELECT * FROM case_manager_cases WHERE id=?", (case_id,)).fetchone())
    if not item or (kind and item.get("case_kind") != kind):
        raise HTTPException(status_code=404, detail="系列案件或子案件不存在")
    return item


def series_column_label(profile: Dict[str, Any], field: str) -> str:
    key = _text(field)
    for column in _profile_columns(profile):
        if _text(column.get("key")) == key:
            return _text(column.get("label")) or key
    return key


def format_series_audit_summary(summary: Any, profile: Dict[str, Any]) -> str:
    text = _text(summary)
    labels = {_text(column.get("key")): _text(column.get("label")) for column in _profile_columns(profile)}

    def replace(match: re.Match[str]) -> str:
        prefix, field = match.group(1), match.group(2)
        label = labels.get(field)
        if label:
            return f"{prefix}{label}"
        if field.startswith("custom_"):
            return f"{prefix}自定义列（已删除）"
        return match.group(0)

    return re.sub(r"(表格(?:内编辑|单元格格式)：)([A-Za-z0-9_]+)", replace, text)


def series_audit_logs(conn: Any, case_id: int, profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    logs = [_row(row) for row in conn.execute(
        "SELECT * FROM case_manager_audit_logs WHERE case_id=? ORDER BY datetime(created_at) DESC,id DESC LIMIT 200",
        (case_id,),
    ).fetchall()]
    for log in logs:
        log["summary"] = format_series_audit_summary(log.get("summary"), profile)
    return logs


def custom_values(conn: Any, child_id: int) -> Dict[str, str]:
    return {
        _text(row["column_key"]): _text(row["value_text"])
        for row in conn.execute(
            "SELECT column_key,value_text FROM case_manager_series_cell_values WHERE child_case_id=?",
            (child_id,),
        ).fetchall()
    }


def cell_formats(conn: Any, child_id: int) -> Dict[str, Dict[str, Any]]:
    return normalize_cell_formats(conn.execute(
        "SELECT column_key,format_json FROM case_manager_series_cell_formats WHERE child_case_id=?",
        (child_id,),
    ))


def normalize_cell_formats(rows: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        try:
            value = json.loads(row["format_json"] or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            value = {}
        normalized = sanitize_cell_format(value)
        if normalized:
            result[_text(row["column_key"])] = normalized
    return result


def series_public_parties(conn: Any, series_id: int) -> List[Dict[str, Any]]:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_clients)")}

    def client_field(column: str, alias: str) -> str:
        return f"c.{column} AS {alias}" if column in columns else f"'' AS {alias}"

    return [_row(row) for row in conn.execute(
        f"""SELECT p.*,c.client_type,c.contact_person AS client_contact_person,c.phone AS client_phone,
                   c.identity_code AS client_identity_code,c.address AS client_address,
                   {client_field('legal_representative', 'client_legal_representative')},
                   {client_field('registered_capital', 'client_registered_capital')},
                   {client_field('registration_status', 'client_registration_status')}
            FROM case_manager_parties p LEFT JOIN case_manager_clients c
              ON p.party_group='client' AND (c.id=p.client_id OR (p.client_id IS NULL AND c.name=p.name))
            WHERE p.case_id=? ORDER BY p.sort_order,p.id""", (series_id,)
    )]


def effective_claims(conn: Any, child_id: int, series_id: int) -> List[Dict[str, Any]]:
    common = [_row(r) for r in conn.execute(
        "SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (series_id,)
    ).fetchall()]
    own = [_row(r) for r in conn.execute(
        "SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (child_id,)
    ).fetchall()]
    return merge_claims(common, own)


def merge_claims(common: List[Dict[str, Any]], own: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    overrides = {int(c["parent_claim_id"]): c for c in own if c.get("parent_claim_id")}
    result: List[Dict[str, Any]] = []
    for base in common:
        override = overrides.get(int(base["id"]))
        if not override or override.get("claim_mode") == "inherit":
            result.append({**base, "source": "common", "claim_mode": "inherit"})
        elif override.get("claim_mode") == "exclude":
            continue
        elif override.get("claim_mode") == "supplement":
            merged = dict(base)
            for key in ("claim_text", "calculation_basis", "legal_basis", "notes"):
                extra = _text(override.get(key))
                if extra:
                    merged[key] = "\n".join(x for x in [_text(base.get(key)), extra] if x)
            if _text(override.get("amount_text")):
                merged["amount_text"] = _text(override.get("amount_text"))
            merged.update({"source": "supplement", "claim_mode": "supplement", "override_id": override["id"]})
            result.append(merged)
        else:
            result.append({**override, "source": "replace", "claim_mode": "replace"})
    result.extend({**claim, "source": "child"} for claim in own if not claim.get("parent_claim_id") and claim.get("claim_mode") != "exclude")
    return result


def amount_totals(claims: Iterable[Dict[str, Any]]) -> Dict[str, str]:
    totals: Dict[str, Decimal] = {}
    for claim in claims:
        raw = _text(claim.get("amount_text")).replace(",", "").replace("，", "")
        if not raw:
            continue
        try:
            amount = Decimal(raw)
        except InvalidOperation:
            continue
        currency = _text(claim.get("currency")) or "CNY"
        totals[currency] = totals.get(currency, Decimal("0")) + amount
    return {key: format(value, "f") for key, value in totals.items()}


def parse_table_amount(value: Any, default_currency: str = "CNY") -> Tuple[str, Optional[Decimal]]:
    raw = _text(value)
    if not raw:
        return default_currency or "CNY", None
    currency = _text(default_currency) or "CNY"
    upper = raw.upper()
    if any(mark in upper for mark in ("HK$", "HKD", "港币", "港元")):
        currency = "HKD"
    elif any(mark in upper for mark in ("US$", "USD", "美元")) or ("$" in raw and "HK$" not in upper):
        currency = "USD"
    elif any(mark in raw for mark in ("€", "欧元")) or "EUR" in upper:
        currency = "EUR"
    elif any(mark in raw for mark in ("￥", "¥", "人民币")) or "RMB" in upper:
        currency = "CNY"
    negative = raw.startswith("(") and raw.endswith(")")
    cleaned = raw.replace(",", "").replace("，", "").replace(" ", "")
    matches = re.findall(r"[-+]?\d+(?:\.\d+)?", cleaned)
    if not matches:
        return currency, None
    try:
        amount = Decimal(matches[0])
    except InvalidOperation:
        return currency, None
    return currency, -amount if negative and amount > 0 else amount


def table_amount_totals(conn: Any, series_id: int, children: Iterable[Dict[str, Any]], columns: Iterable[Dict[str, Any]]) -> Tuple[Dict[str, str], int, List[str]]:
    amount_columns = [column for column in columns if column.get("semantic_type") == "amount"]
    if not amount_columns:
        return {}, 0, []
    keys = [column["key"] for column in amount_columns]
    values: Dict[int, Dict[str, str]] = defaultdict(dict)
    for row in conn.execute(
        """SELECT child_case_id,column_key,value_text FROM case_manager_series_cell_values
           WHERE series_case_id=? AND column_key IN (SELECT value FROM json_each(?))""", (series_id, _json(keys))
    ):
        values[row["child_case_id"]][row["column_key"]] = row["value_text"]
    totals: Dict[str, Decimal] = {}
    parsed_count = 0
    for child in children:
        child_values = values.get(int(child["id"]), {})
        for column in amount_columns:
            key = _text(column.get("key"))
            raw = child.get(key) if key in child else child_values.get(key, "")
            currency, amount = parse_table_amount(raw, _text(column.get("currency")) or "CNY")
            if amount is None:
                continue
            parsed_count += 1
            totals[currency] = totals.get(currency, Decimal("0")) + amount
    return ({key: format(value, "f") for key, value in totals.items()}, parsed_count,
            [_text(item.get("label")) for item in amount_columns])


def series_core_stats(conn: Any, series_id: int, children: List[Dict[str, Any]], columns: List[Dict[str, Any]],
                      common_claims: List[Dict[str, Any]]) -> Dict[str, Any]:
    visible_children = [child for child in children if child.get("source_status") != "deleted"]
    claims: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for row in conn.execute(
        """SELECT cl.* FROM case_manager_claims cl WHERE cl.case_id IN (
               SELECT id FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child'
                 AND COALESCE(source_status,'active')<>'deleted'
           ) ORDER BY cl.case_id,cl.sort_order,cl.id""", (series_id,)
    ):
        claims[row["case_id"]].append(_row(row))
    stages: Dict[str, int] = {}
    totals: Dict[str, Decimal] = {}
    for child in visible_children:
        stage = _text(child.get("current_stage")) or "待补充"
        stages[stage] = stages.get(stage, 0) + 1
        for currency, amount in amount_totals(merge_claims(common_claims, claims.get(child["id"], []))).items():
            totals[currency] = totals.get(currency, Decimal("0")) + Decimal(amount)
    custom_totals, custom_amount_count, amount_column_labels = table_amount_totals(conn, series_id, visible_children, columns)
    structured_totals = {key: format(value, "f") for key, value in totals.items()}
    return {
        "total": len(visible_children),
        "active": sum(item.get("source_status") == "active" for item in visible_children),
        "archived": sum(item.get("source_status") == "archived" for item in visible_children),
        "deleted": len(children) - len(visible_children),
        "stage_distribution": stages,
        "claim_totals": custom_totals if custom_amount_count else structured_totals,
        "structured_claim_totals": structured_totals,
        "table_amount_totals": custom_totals,
        "amount_source": "table_columns" if custom_amount_count else "structured_claims",
        "amount_columns": amount_column_labels,
        "amount_cells_count": custom_amount_count,
    }


def merged_text(common: str, mode: str, difference: str) -> str:
    if mode == "not_applicable":
        return ""
    if mode == "replace":
        return difference
    if mode == "supplement":
        return "\n\n".join(x for x in [common, difference] if x)
    return common


def reminder_stats(conn: Any, case_ids: List[int]) -> Dict[str, int]:
    if not case_ids:
        return {"overdue": 0, "next_7_days": 0, "reminder_total": 0}
    marks = ",".join("?" for _ in case_ids)
    rows = conn.execute(reminder_date_union(marks), case_ids * len(SERIES_REMINDER_TABLES))
    return dated_reminder_stats((row["due_at"] for row in rows), dt.date.today())


def reminder_date_union(scope: str) -> str:
    queries = []
    for kind, (table, date_field, _, _) in SERIES_REMINDER_TABLES.items():
        status = " AND COALESCE(status,'pending')<>'completed'" if kind == "todo" else ""
        queries.append(f"SELECT case_id,{date_field} AS due_at FROM {table} WHERE case_id IN ({scope}){status}")
    return " UNION ALL ".join(queries)


def series_reminder_dates(conn: Any, series_id: int) -> Dict[int, List[Any]]:
    scoped = """WITH scoped AS (SELECT id FROM case_manager_cases
                WHERE id=? OR (parent_series_id=? AND case_kind='series_child')) """
    return group_reminder_dates(conn.execute(
        scoped + reminder_date_union("SELECT id FROM scoped"), (series_id, series_id)
    ))


def group_reminder_dates(rows: Iterable[Any]) -> Dict[int, List[Any]]:
    dates = defaultdict(list)
    for row in rows:
        dates[row["case_id"]].append(row["due_at"])
    return dates


def dated_reminder_stats(values: Iterable[Any], today: dt.date) -> Dict[str, int]:
    end = today + dt.timedelta(days=7)
    dates = []
    for value in values:
        day = _text(value)[:10]
        if not day:
            continue
        try:
            dates.append(dt.date.fromisoformat(day))
        except ValueError:
            pass
    return {
        "overdue": sum(1 for value in dates if value < today),
        "next_7_days": sum(1 for value in dates if today <= value <= end),
        "reminder_total": len(dates),
    }


def series_reminder_rows(conn: Any, series_id: int) -> List[Dict[str, Any]]:
    items = []
    for kind, (table, date_field, label_field, detail_field) in SERIES_REMINDER_TABLES.items():
        rows = conn.execute(
            f"""SELECT r.*, c.series_code, c.series_display_name, c.source_status, c.title AS case_title
                FROM {table} r JOIN case_manager_cases c ON c.id=r.case_id
                WHERE {SERIES_REMINDER_SCOPE}""", (series_id, series_id)
        )
        for row in rows:
            source = _row(row)
            status = judgment_reminder_status(source) if kind == "appeal" else ""
            source_date = _text(source.get(date_field))
            if not (source_date or status):
                continue
            items.append({
                "item_type": kind, "id": source["id"], "case_id": source["case_id"],
                "label": status or source.get(label_field) or "", "due_at": source_date,
                "case_no": _text(source.get("case_no")),
                "detail": source.get("notes" if status else detail_field) or "",
                "series_code": source.get("series_code") or "",
                "series_display_name": "系列事项" if source["case_id"] == series_id else (
                    source.get("series_display_name") or source["case_title"]
                ),
                "source_status": source["source_status"], "reminder_status": status,
                "completed": kind == "todo" and source.get("status") == "completed",
                "recurrence": source.get("recurrence") if kind == "todo" else "",
            })
    return items


def attach_attention_case_identity(conn: Any, series_id: int, columns: List[Dict[str, Any]],
                                   attention: Dict[str, Any]) -> None:
    items = [item for group in attention.values() for item in group["items"] if item["case_id"] != series_id]
    if not items:
        return
    roles = {role: rank for rank, role in enumerate((
        "申请人", "原告", "上诉人", "申请执行人", "被申请人", "被告", "被上诉人", "被执行人", "第三人",
    ))}
    party_columns = {column["key"]: column["label"] for column in columns
                     if column["key"].startswith("custom_") and column.get("label") in roles}
    rows = conn.execute(
        """WITH selected AS (SELECT value AS id FROM json_each(?))
           SELECT n.case_id,'number' AS kind,'' AS role,n.case_no AS value,n.sort_order,n.id
           FROM case_manager_case_numbers n WHERE n.case_id IN (SELECT id FROM selected)
           UNION ALL
           SELECT p.case_id,p.party_group,p.role,p.name,p.sort_order,p.id
           FROM case_manager_parties p WHERE p.case_id IN (SELECT id FROM selected)
           UNION ALL
           SELECT v.child_case_id,'column',v.column_key,v.value_text,0,v.id
           FROM case_manager_series_cell_values v WHERE v.series_case_id=?
             AND v.child_case_id IN (SELECT id FROM selected)
             AND v.column_key IN (SELECT value FROM json_each(?))
           ORDER BY sort_order,id""",
        (_json(sorted({item["case_id"] for item in items})), series_id, _json(list(party_columns))),
    )
    numbers = defaultdict(dict)
    parties = defaultdict(list)
    for row in rows:
        case_id, kind, role, value = row["case_id"], row["kind"], _text(row["role"]), _text(row["value"])
        if not value:
            continue
        if kind == "number":
            numbers[case_id][value] = None
        elif kind == "column":
            role = party_columns[role]
            parties[case_id].append((10 + roles[role], role, value))
        else:
            rank = roles.get(role, 20 if kind != "client" else 21)
            parties[case_id].append((rank, role or "当事人", value))
    for item in items:
        case_id = item["case_id"]
        case_numbers = list(numbers[case_id])
        if not item["case_no"] and len(case_numbers) == 1:
            item["case_no"] = case_numbers[0]
        if parties[case_id]:
            rank, role, _ = min(parties[case_id], key=lambda party: party[0])
            names = list(dict.fromkeys(name for priority, label, name in parties[case_id]
                                       if (priority, label) == (rank, role)))
            item["case_participant"] = ("、".join(names[:2]) + ("等" if len(names) > 2 else ""))
            item["case_participant_role"] = role


def series_attention(items: List[Dict[str, Any]], today: dt.date, selected_bucket: str,
                     selected_page: int, *, todo_occurrences_between: Optional[Callable[..., Any]]) -> Dict[str, Any]:
    end = today + dt.timedelta(days=7)
    buckets: Dict[str, List[Tuple[dt.date, Dict[str, Any]]]] = {key: [] for key in SERIES_ATTENTION_BUCKETS}
    for item in items:
        due = parse_date(item["due_at"])
        recurrence = _text(item.get("recurrence")).lower()
        if item["completed"] or item["source_status"] == "archived":
            bucket = "history"
        elif item["reminder_status"] or not due:
            bucket = "needs_review"
        elif recurrence and recurrence in TODO_RECURRENCE_OPTIONS and todo_occurrences_between:
            anchor = parse_datetime(item["due_at"])
            if anchor:
                inputs = [{**item, "remind_at": anchor.replace(tzinfo=None).isoformat(), "recurrence": recurrence}]
                for occurrence in todo_occurrences_between(inputs, today, end, 2):
                    occurrence_date = parse_date(occurrence["due_at"])
                    if occurrence_date:
                        buckets["upcoming"].append((occurrence_date, {
                            **item, "due_at": occurrence["due_at"], "occurrence_at": occurrence["due_at"],
                        }))
                continue
            bucket = "needs_review"
        elif due < today:
            kind = item["item_type"]
            if kind in {"preservation", "appeal"}:
                reason = "已过保全节点，待核处理状态" if kind == "preservation" else "已过上诉或异议期限，待核处理状态"
                item = {**item, "reminder_status": reason}
                bucket = "needs_review"
            else:
                bucket = "overdue" if kind == "todo" else "history"
        elif due <= end:
            bucket = "upcoming"
        else:
            continue
        buckets[bucket].append((due or dt.date.min, item))
    result = {}
    for bucket, rows in buckets.items():
        rows.sort(key=lambda pair: (pair[0], pair[1]["due_at"], pair[1]["item_type"], pair[1]["id"]),
                  reverse=bucket in {"overdue", "history"})
        page, size = (selected_page, 50) if bucket == selected_bucket else (1, 8)
        offset = (page - 1) * size
        result[bucket] = {"page": page, "page_size": size, "total": len(rows), "items": [
            {**item, "detail": item["detail"][:240]} for _, item in rows[offset:offset + size]
        ]}
    return result


def child_detail(conn: Any, child_id: int) -> Dict[str, Any]:
    child = require_case(conn, child_id, "series_child")
    series_id = int(child.get("parent_series_id") or 0)
    series = require_case(conn, series_id, "series")
    profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
    child["display_name"] = child.get("series_display_name") or child.get("title")
    child["series_id"] = series_id
    child["series_title"] = series.get("title") or ""
    child["detail_contact_selection"] = _detail_contact_selection(child.get("detail_contact_selection_json"))
    child["parties"] = [_row(r) for r in conn.execute("SELECT * FROM case_manager_parties WHERE case_id=? ORDER BY sort_order,id", (child_id,)).fetchall()]
    child["case_numbers"] = [_row(r) for r in conn.execute("SELECT * FROM case_manager_case_numbers WHERE case_id=? ORDER BY sort_order,id", (child_id,)).fetchall()]
    child[CASE_NUMBER_DISPLAY_SELECTION] = read_case_number_display_selection(conn, child_id)
    child["claims"] = [_row(r) for r in conn.execute("SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (child_id,)).fetchall()]
    child["effective_claims"] = effective_claims(conn, child_id, series_id)
    child["claim_totals"] = amount_totals(child["effective_claims"])
    child["custom_values"] = custom_values(conn, child_id)
    child["cell_formats"] = cell_formats(conn, child_id)
    child["milestones"] = [_row(r) for r in conn.execute("SELECT * FROM case_manager_milestones WHERE case_id=? ORDER BY datetime(happened_at),sort_order,id", (child_id,)).fetchall()]
    for table, key in (("case_manager_todos", "todos"), ("case_manager_hearings", "hearings"), ("case_manager_preservations", "preservations"), ("case_manager_appeals", "appeals")):
        child[key] = [_row(r) for r in conn.execute(f"SELECT * FROM {table} WHERE case_id=? ORDER BY id DESC", (child_id,)).fetchall()]
    for appeal in child["appeals"]:
        if status := judgment_reminder_status(appeal):
            appeal["reminder_status"] = status
    child["effective_facts"] = merged_text(_text(profile.get("common_facts")), _text(child.get("facts_mode")) or "inherit", _text(child.get("facts_difference")))
    child["effective_contract_terms"] = merged_text(_text(profile.get("common_contract_terms")), _text(child.get("contract_mode")) or "inherit", _text(child.get("contract_difference")))
    child["audit_logs"] = series_audit_logs(conn, child_id, profile)
    summary = child_summary(conn, child)
    for key in ("clients", "opponents", "case_no", "court", "latest_milestone", "next_milestone", "risk", "reminder_stats"):
        child[key] = summary.get(key)
    return child


def child_summary(conn: Any, child: Dict[str, Any]) -> Dict[str, Any]:
    cid = int(child["id"])
    parties = [_row(r) for r in conn.execute("SELECT party_group,role,name FROM case_manager_parties WHERE case_id=? ORDER BY sort_order,id", (cid,)).fetchall()]
    numbers = [_row(r) for r in conn.execute("SELECT case_no,court FROM case_manager_case_numbers WHERE case_id=? ORDER BY sort_order,id", (cid,)).fetchall()]
    milestones = [_row(r) for r in conn.execute("SELECT * FROM case_manager_milestones WHERE case_id=? ORDER BY datetime(happened_at),id", (cid,)).fetchall()]
    return child_summary_projection(child, parties, numbers, milestones, effective_claims(conn, cid, int(child["parent_series_id"])),
                                    reminder_stats(conn, [cid]), custom_values(conn, cid), cell_formats(conn, cid))


def child_summary_projection(child, parties, numbers, milestones, claims, stats, values, formats) -> Dict[str, Any]:
    latest = next((item for item in reversed(milestones) if item.get("milestone_status") == "completed"), None)
    upcoming = next((item for item in milestones if item.get("milestone_status") == "planned"), None)
    return {
        **child,
        "display_name": child.get("series_display_name") or child.get("title"),
        "clients": "、".join(p["name"] for p in parties if p.get("party_group") == "client" and p.get("name")),
        "opponents": "、".join(p["name"] for p in parties if p.get("party_group") != "client" and p.get("name")),
        "case_no": "\n".join(n["case_no"] for n in numbers if n.get("case_no")),
        "court": "\n".join(n["court"] for n in numbers if n.get("court")),
        "latest_milestone": latest,
        "next_milestone": upcoming,
        "claim_totals": amount_totals(claims),
        "risk": "overdue" if stats["overdue"] else "",
        "reminder_stats": stats,
        "custom_values": values,
        "cell_formats": formats,
        "detail_contact_selection": _detail_contact_selection(child.get("detail_contact_selection_json") or child.get("detail_contact_selection")),
    }


def series_child_summaries(conn, children, common_claims, today, *, dates=None) -> List[Dict[str, Any]]:
    if not children:
        return []

    selected_ids = _json([child["id"] for child in children])
    if dates is None:
        dates = group_reminder_dates(conn.execute(
            "WITH selected(id) AS (SELECT value FROM json_each(?)) "
            + reminder_date_union("SELECT id FROM selected"), (selected_ids,)
        ))

    def group(table: str, columns: str, order: str, owner: str = "case_id"):
        rows = conn.execute(
            f"""SELECT {columns} FROM {table} WHERE {owner} IN (
                   SELECT value FROM json_each(?)
               ) ORDER BY {owner},{order}""", (selected_ids,)
        )
        result = defaultdict(list)
        for row in rows:
            result[row[owner]].append(_row(row))
        return result

    parties = group("case_manager_parties", "case_id,party_group,role,name", "sort_order,id")
    numbers = group("case_manager_case_numbers", "case_id,case_no,court", "sort_order,id")
    milestones = group("case_manager_milestones", "*", "datetime(happened_at),id")
    claims = group("case_manager_claims", "*", "sort_order,id")
    values = group("case_manager_series_cell_values", "child_case_id,column_key,value_text", "column_key", "child_case_id")
    formats = group("case_manager_series_cell_formats", "child_case_id,column_key,format_json", "column_key", "child_case_id")
    summaries = []
    for child in children:
        cid = child["id"]
        summaries.append(child_summary_projection(
            child, parties[cid], numbers[cid], milestones[cid], merge_claims(common_claims, claims[cid]),
            dated_reminder_stats(dates.get(cid, []), today),
            {_text(row["column_key"]): _text(row["value_text"]) for row in values[cid]},
            normalize_cell_formats(formats[cid]),
        ))
    return summaries


def split_party_names(value: Any) -> List[str]:
    names: List[str] = []
    for part in re.split(r"[、，,；;\n]+", _text(value)):
        name = _text(part)
        if name and name not in names:
            names.append(name)
    return names


def child_counterparty_short_name(conn: Any, series_id: int, child_id: int, display: str = "", code: str = "") -> str:
    parties = [_row(row) for row in conn.execute(
        "SELECT party_group,role,name FROM case_manager_parties WHERE case_id=? ORDER BY sort_order,id",
        (child_id,),
    ).fetchall()]
    opponents: List[str] = []
    clients: List[str] = []
    for party in parties:
        name = _text(party.get("name"))
        if not name:
            continue
        target = clients if _text(party.get("party_group")) == "client" else opponents
        if name not in target:
            target.append(name)
    if opponents:
        return "、".join(opponents)

    profile = _row(conn.execute(
        "SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)
    ).fetchone())
    party_tokens = ("对方", "申请人", "被申请人", "原告", "被告", "上诉人", "被上诉人", "债权人", "债务人", "业主", "购房人", "承租人", "出租人", "当事人")
    columns = [
        column for column in _profile_columns(profile)
        if _text(column.get("key")).startswith("custom_")
        and (_text(column.get("source")) in {"parties", "clients", "opponents"}
             or any(token in _text(column.get("label")) for token in party_tokens))
    ]
    columns.sort(key=lambda column: next(
        (index for index, token in enumerate(party_tokens) if token in _text(column.get("label"))),
        len(party_tokens),
    ))
    values = custom_values(conn, child_id)
    for column in columns:
        candidates = split_party_names(values.get(_text(column.get("key"))))
        candidates = [name for name in candidates if name not in clients]
        if candidates:
            return "、".join(candidates)
    fallback = _text(display)
    if not fallback or fallback == _text(code):
        fallback = _text(code) or fallback
    return fallback or "子案"


def series_detail(conn: Any, series_id: int, include_children: bool = True, *, public_view: bool = False) -> Dict[str, Any]:
    series = require_case(conn, series_id, "series")
    profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
    profile["table_columns"] = _profile_columns(profile)
    profile["table_settings"] = _profile_settings(profile)
    profile["custom_fields"] = _profile_custom_fields(profile)
    profile["public_field_order"] = _profile_public_field_order(profile)
    profile["public_field_settings"] = _profile_public_field_settings(profile)
    profile["detail_field_mappings"] = _profile_detail_field_mappings(profile)
    series["profile"] = profile
    series["parties"] = series_public_parties(conn, series_id)
    series["common_claims"] = [_row(r) for r in conn.execute("SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (series_id,)).fetchall()]
    children = [_row(r) for r in conn.execute(
        "SELECT * FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' ORDER BY series_order,id", (series_id,)
    ).fetchall()]
    visible_ids = {series_id, *(child["id"] for child in children if child.get("source_status") != "deleted")}
    reminder_dates = series_reminder_dates(conn, series_id)
    today = dt.date.today()
    series["stats"] = {
        **series_core_stats(conn, series_id, children, profile["table_columns"], series["common_claims"]),
        **dated_reminder_stats((date for cid in visible_ids for date in reminder_dates.get(cid, [])), today),
    }
    if public_view:
        series["child_party_rollup"] = []
        if not series["parties"]:
            parties = conn.execute(
                """SELECT p.party_group,p.name FROM case_manager_parties p
                   JOIN case_manager_cases c ON c.id=p.case_id
                   WHERE c.parent_series_id=? AND c.case_kind='series_child' AND COALESCE(c.source_status,'active')<>'deleted'
                   ORDER BY c.series_order,c.id,p.party_group,p.sort_order,p.id""", (series_id,)
            )
            roles = {"client": "委托人", "other": "对方当事人"}
            series["child_party_rollup"] = [
                {"party_group": group, "role": roles[group], "name": name}
                for group, name in dict.fromkeys(("client" if row["party_group"] == "client" else "other", _text(row["name"]))
                                                 for row in parties) if name
            ]
        return series
    if include_children:
        series["children"] = series_child_summaries(conn, children, series["common_claims"], today, dates=reminder_dates)
    series["audit_logs"] = series_audit_logs(conn, series_id, profile)
    return series

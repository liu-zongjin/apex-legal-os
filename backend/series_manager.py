"""Register series and child routes, owning write transactions and calendar callbacks."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
import uuid
from collections import OrderedDict
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

from fastapi import File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from .case_manager_values import now_iso as _now, row_dict as _row
from .case_number_display import save_case_number_display_selection
from .judicial_judgment_reminders import judgment_reminder_status
from .series_bulk import register_series_bulk_routes
from .series_intake import (
    INTAKE_FIELDS, INTAKE_FILE_LIMIT, INTAKE_NUMBER_LIMIT, INTAKE_TEXT_LIMIT,
    extract_series_intake_upload, intake_case_no, intake_matches, intake_target,
    intake_value, parse_series_intake,
)
from .series_profile import (
    BUILTIN_COLUMN_KEYS, CELL_ALIGNMENTS, CELL_BACKGROUNDS, CELL_VERTICAL_ALIGNMENTS,
    DEFAULT_SERIES_COLUMNS, DEFAULT_TABLE_SETTINGS, EDITABLE_CASE_FIELDS,
    _detail_contact_selection, _json, _profile_columns, _profile_custom_fields,
    _profile_detail_field_mappings, _profile_public_field_order, _profile_public_field_settings,
    _profile_settings, _sanitize_columns, _text, sanitize_cell_format,
)
from .series_queries import (
    SERIES_ATTENTION_BUCKETS, SERIES_REMINDER_SCOPE, SERIES_REMINDER_TABLES,
    attach_attention_case_identity, cell_formats, child_counterparty_short_name, child_detail,
    child_summary, require_case, series_attention, series_child_summaries, series_column_label,
    series_core_stats, series_detail, series_public_parties, series_reminder_rows,
)
from .series_records import (
    public_claim_removal_impact, public_claim_value, public_editor_rows, public_party_value,
    replace_case_numbers, replace_claims, replace_milestones, replace_parties, save_public_parties,
)
from .series_schema import ensure_series_schema
from .series_table_editing import remap_text_format, remap_format_edits, validate_table_value
from .series_workbook import (
    generic_import_diff, generic_row_to_child, parse_series_workbook, render_series_workbook,
)


SERIES_KINDS = {"ordinary", "series", "series_child"}
INHERIT_MODES = {"inherit", "supplement", "replace", "not_applicable"}
MILESTONE_TYPES = ["立案/受理", "送达", "开庭", "裁判", "执行", "回款", "结案", "自定义"]


def register_series_manager_routes(app: Any, get_db: Callable[[], Any], *, calendar_hooks: Optional[Dict[str, Callable[..., Any]]] = None) -> None:
    ensure_series_schema(get_db)
    import_previews: Dict[str, Dict[str, Any]] = {}
    SERIES_HISTORY_LIMIT = 10
    save_judgment_appeals = (calendar_hooks or {}).get("save_judgment_appeals")
    sync_judgment_calendar = (calendar_hooks or {}).get("sync_judgment_calendar")
    todo_occurrences_between = (calendar_hooks or {}).get("todo_occurrences_between")

    def sync_lifecycle_calendar(case_ids: Iterable[int], operation: str) -> None:
        key = "sync_case_calendar_items_if_enabled" if operation == "restore" else "clear_case_calendar_items"
        callback = (calendar_hooks or {}).get(key)
        if callback:
            for case_id in case_ids:
                callback(case_id)

    def persist_child_judgment_appeals(
        conn: Any, child_id: int, body: Dict[str, Any],
    ) -> Optional[Tuple[List[int], List[int]]]:
        if save_judgment_appeals and "case_numbers" in body:
            title = require_case(conn, child_id, "series_child")["title"]
            return save_judgment_appeals(conn, child_id, title)
        return None

    def rows_for_case(conn: Any, table: str, case_ids: Iterable[int]) -> List[Dict[str, Any]]:
        ids = [int(value) for value in case_ids]
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        return [_row(row) for row in conn.execute(
            f"SELECT * FROM {table} WHERE case_id IN ({marks}) ORDER BY id", ids
        ).fetchall()]

    def capture_series_snapshot(conn: Any, series_id: int) -> Dict[str, Any]:
        """Capture every field touched by an Excel import, including soft-deleted rows."""
        series = require_case(conn, series_id, "series")
        profile = _row(conn.execute(
            "SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)
        ).fetchone())
        children = [_row(row) for row in conn.execute(
            "SELECT * FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' ORDER BY series_order,id",
            (series_id,),
        ).fetchall()]
        case_ids = [series_id, *[int(item["id"]) for item in children]]
        return {
            "version": 1,
            "series": series,
            "profile": profile,
            "children": children,
            "parties": rows_for_case(conn, "case_manager_parties", case_ids),
            "case_numbers": rows_for_case(conn, "case_manager_case_numbers", case_ids),
            "claims": rows_for_case(conn, "case_manager_claims", case_ids),
            "milestones": rows_for_case(conn, "case_manager_milestones", case_ids),
            "cell_values": [_row(row) for row in conn.execute(
                "SELECT * FROM case_manager_series_cell_values WHERE series_case_id=? ORDER BY id", (series_id,)
            ).fetchall()],
            "cell_formats": [_row(row) for row in conn.execute(
                "SELECT * FROM case_manager_series_cell_formats WHERE series_case_id=? ORDER BY id", (series_id,)
            ).fetchall()],
        }

    def create_series_history(conn: Any, series_id: int, operation: str, summary: Dict[str, Any]) -> int:
        snapshot = capture_series_snapshot(conn, series_id)
        cur = conn.execute(
            """INSERT INTO case_manager_series_history
               (series_case_id,operation,summary_json,snapshot_json,created_at)
               VALUES (?,?,?,?,?)""",
            (series_id, _text(operation) or "excel_import", _json(summary or {}), _json(snapshot), _now()),
        )
        history_ids = [int(row[0]) for row in conn.execute(
            """SELECT history_id FROM case_manager_series_history
               WHERE series_case_id=? ORDER BY datetime(created_at) DESC,history_id DESC""",
            (series_id,),
        ).fetchall()]
        for history_id in history_ids[SERIES_HISTORY_LIMIT:]:
            conn.execute("DELETE FROM case_manager_series_history WHERE history_id=?", (history_id,))
        return int(cur.lastrowid)

    def restore_rows_with_ids(conn: Any, table: str, rows: Iterable[Dict[str, Any]], case_ids: Iterable[int]) -> None:
        ids = [int(value) for value in case_ids]
        if ids:
            marks = ",".join("?" for _ in ids)
            conn.execute(f"DELETE FROM {table} WHERE case_id IN ({marks})", ids)
        allowed_case_ids = set(ids)
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for row in rows:
            if row.get("case_id") is not None and int(row.get("case_id") or 0) not in allowed_case_ids:
                continue
            values = {key: value for key, value in row.items() if key in columns}
            if "id" not in values:
                continue
            names = list(values)
            marks = ",".join("?" for _ in names)
            conn.execute(
                f"INSERT INTO {table} ({','.join(names)}) VALUES ({marks})",
                [values[name] for name in names],
            )

    def restore_series_snapshot(conn: Any, series_id: int, snapshot: Dict[str, Any]) -> None:
        if int((snapshot.get("series") or {}).get("id") or 0) != series_id:
            raise HTTPException(status_code=400, detail="历史版本与当前系列不匹配")
        require_case(conn, series_id, "series")
        snapshot_children = snapshot.get("children") if isinstance(snapshot.get("children"), list) else []
        snapshot_by_id = {int(item["id"]): item for item in snapshot_children if item.get("id")}
        current_children = [_row(row) for row in conn.execute(
            "SELECT * FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' ORDER BY id", (series_id,)
        ).fetchall()]
        current_ids = {int(item["id"]) for item in current_children}
        child_ids = sorted(current_ids | set(snapshot_by_id))

        case_columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_cases)").fetchall()}
        series_row = snapshot.get("series") or {}
        for row in [series_row, *snapshot_children]:
            row_id = int(row.get("id") or 0)
            if not row_id or (row_id != series_id and row_id not in current_ids):
                continue
            values = {key: value for key, value in row.items() if key in case_columns and key != "id"}
            if values:
                assignments = ",".join(f"{key}=?" for key in values)
                conn.execute(f"UPDATE case_manager_cases SET {assignments} WHERE id=?", [*values.values(), row_id])

        stamp = _now()
        for child in current_children:
            child_id = int(child["id"])
            if child_id not in snapshot_by_id:
                conn.execute(
                    "UPDATE case_manager_cases SET pre_delete_status=COALESCE(NULLIF(pre_delete_status,''),source_status),source_status='deleted',deleted_at=?,updated_at=? WHERE id=?",
                    (stamp, stamp, child_id),
                )

        profile = snapshot.get("profile") or {}
        profile_columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_series_profiles)").fetchall()}
        profile_values = {key: value for key, value in profile.items() if key in profile_columns and key != "series_case_id"}
        if profile_values:
            assignments = ",".join(f"{key}=?" for key in profile_values)
            conn.execute(f"UPDATE case_manager_series_profiles SET {assignments} WHERE series_case_id=?", [*profile_values.values(), series_id])

        all_case_ids = [series_id, *child_ids]
        restore_rows_with_ids(conn, "case_manager_parties", snapshot.get("parties") or [], all_case_ids)
        restore_rows_with_ids(conn, "case_manager_case_numbers", snapshot.get("case_numbers") or [], all_case_ids)
        # Clearing common claims cascades to child overrides. Restore common
        # claims first, then restore the child rows that point at them.
        restore_rows_with_ids(conn, "case_manager_claims", snapshot.get("claims") or [], [series_id])
        restore_rows_with_ids(conn, "case_manager_claims", snapshot.get("claims") or [], child_ids)
        restore_rows_with_ids(conn, "case_manager_milestones", snapshot.get("milestones") or [], all_case_ids)

        for table, key in (("case_manager_series_cell_values", "cell_values"), ("case_manager_series_cell_formats", "cell_formats")):
            conn.execute(f"DELETE FROM {table} WHERE series_case_id=?", (series_id,))
            table_columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for row in snapshot.get(key) or []:
                values = {name: value for name, value in row.items() if name in table_columns}
                names = list(values)
                if not names:
                    continue
                marks = ",".join("?" for _ in names)
                conn.execute(f"INSERT INTO {table} ({','.join(names)}) VALUES ({marks})", [values[name] for name in names])

        restored_series = require_case(conn, series_id, "series")
        for child in snapshot_children:
            child_id = int(child.get("id") or 0)
            if child_id:
                sync_child_title(conn, restored_series, child_id, _text(child.get("series_display_name")), _text(child.get("series_code")), stamp)

    def audit(conn: Any, case_id: int, action: str, summary: str, changes: Optional[List[Dict[str, Any]]] = None, batch_id: str = "") -> None:
        stamp = _now()
        # Table values and formats may live outside the case row. Touch both
        # ownership levels in the same transaction as the edit and its audit.
        conn.execute(
            """UPDATE case_manager_cases SET updated_at=? WHERE id=? OR id=(
                SELECT parent_series_id FROM case_manager_cases
                WHERE id=? AND case_kind='series_child'
            )""",
            (stamp, case_id, case_id),
        )
        if batch_id:
            summary = f"[{batch_id[:8]}] {summary}"
        conn.execute(
            """INSERT INTO case_manager_audit_logs
               (case_id,entity_type,entity_id,action,summary,changes_json,actor,created_at)
               VALUES (?,'series',?,?,?,?,'本机用户',?)""",
            (case_id, case_id, action, summary, _json(changes or []), stamp),
        )

    def replace_cell_format(conn: Any, series_id: int, child_id: int, field: str, raw: Any) -> Dict[str, Any]:
        normalized = sanitize_cell_format(raw)
        if not normalized:
            conn.execute(
                "DELETE FROM case_manager_series_cell_formats WHERE child_case_id=? AND column_key=?",
                (child_id, field),
            )
            return {}
        stamp = _now()
        conn.execute(
            """INSERT INTO case_manager_series_cell_formats
               (series_case_id,child_case_id,column_key,format_json,created_at,updated_at)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(child_case_id,column_key) DO UPDATE SET format_json=excluded.format_json,updated_at=excluded.updated_at""",
            (series_id, child_id, field, _json(normalized), stamp, stamp),
        )
        return normalized

    def replace_custom_values(conn: Any, series_id: int, child_id: int, values: Dict[str, Any], merge: bool = True) -> None:
        if not merge:
            conn.execute("DELETE FROM case_manager_series_cell_values WHERE child_case_id=?", (child_id,))
        stamp = _now()
        for key, value in (values or {}).items():
            column_key = _text(key)
            if not column_key or column_key in BUILTIN_COLUMN_KEYS:
                continue
            conn.execute(
                """INSERT INTO case_manager_series_cell_values
                   (series_case_id,child_case_id,column_key,value_text,created_at,updated_at)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(child_case_id,column_key) DO UPDATE SET value_text=excluded.value_text,updated_at=excluded.updated_at""",
                (series_id, child_id, column_key, _text(value), stamp, stamp),
            )

    def sync_child_title(conn: Any, series: Dict[str, Any], child_id: int, display: str = "", code: str = "", stamp: str = "") -> str:
        child = require_case(conn, child_id, "series_child")
        child_code = _text(code) or _text(child.get("series_code"))
        child_display = _text(display) or _text(child.get("series_display_name"))
        short_name = child_counterparty_short_name(conn, int(series["id"]), child_id, child_display, child_code)
        suffix = short_name if short_name.endswith("案") else f"{short_name}案"
        base_title = f"{_text(series.get('title'))}·{suffix}"
        title = base_title
        duplicate = conn.execute("SELECT id FROM case_manager_cases WHERE title=? AND id<>?", (title, child_id)).fetchone()
        if duplicate:
            title = f"{base_title}（{child_code or child_id}）"
        duplicate = conn.execute("SELECT id FROM case_manager_cases WHERE title=? AND id<>?", (title, child_id)).fetchone()
        if duplicate:
            title = f"{base_title}（{child_id}）"
        if title != _text(child.get("title")):
            changed_at = stamp or _now()
            conn.execute("UPDATE case_manager_cases SET title=?,updated_at=? WHERE id=?", (title, changed_at, child_id))
            for table in ("case_manager_todos", "case_manager_hearings", "case_manager_preservations", "case_manager_appeals"):
                conn.execute(f"UPDATE {table} SET title=?,updated_at=? WHERE case_id=?", (title, changed_at, child_id))
        return title

    def validate_mode(value: Any) -> str:
        mode = _text(value) or "inherit"
        return mode if mode in INHERIT_MODES else "inherit"

    def create_child_record(conn: Any, series: Dict[str, Any], body: Dict[str, Any], order: Optional[int] = None) -> int:
        stamp = _now()
        code = _text(body.get("series_code"))
        display = _text(body.get("display_name") or body.get("series_display_name"))
        if not display:
            raise HTTPException(status_code=400, detail="子案件名称不能为空")
        if not code:
            next_number = conn.execute("SELECT count(*)+1 FROM case_manager_cases WHERE parent_series_id=?", (series["id"],)).fetchone()[0]
            # Manual numbering may already occupy count + 1. Reserve deleted
            # codes too, so a later restore cannot collide with an auto code.
            while conn.execute(
                "SELECT 1 FROM case_manager_cases WHERE parent_series_id=? AND series_code=?",
                (series["id"], f"{int(next_number):03d}"),
            ).fetchone():
                next_number += 1
            code = f"{int(next_number):03d}"
        duplicate = conn.execute(
            "SELECT 1 FROM case_manager_cases WHERE parent_series_id=? AND series_code=? AND source_status<>'deleted'",
            (series["id"], code),
        ).fetchone()
        if duplicate:
            raise HTTPException(status_code=409, detail=f"系列内编号“{code}”已存在")
        storage_title = f"{series['title']} · {code} · {display}"
        if conn.execute("SELECT 1 FROM case_manager_cases WHERE title=?", (storage_title,)).fetchone():
            storage_title += f" · {uuid.uuid4().hex[:6]}"
        if order is not None:
            sort_order = max(0, int(order))
            conn.execute(
                """UPDATE case_manager_cases SET series_order=series_order+1
                   WHERE parent_series_id=? AND case_kind='series_child' AND series_order>=?""",
                (series["id"], sort_order),
            )
        else:
            sort_order = int(conn.execute("SELECT COALESCE(MAX(series_order),-1)+1 FROM case_manager_cases WHERE parent_series_id=?", (series["id"],)).fetchone()[0])
        cur = conn.execute(
            """INSERT INTO case_manager_cases
               (title,case_type,current_stage,court_contact,party_contact,memo,source_status,deleted_at,archived_at,pinned,
                created_at,updated_at,case_kind,parent_series_id,series_code,series_order,series_display_name,
                facts_mode,facts_difference,contract_mode,contract_difference,other_differences,case_focus,pre_delete_status,detail_contact_selection_json)
               VALUES (?,?,?,?,?,?,'active','','',0,?,?,'series_child',?,?,?,?,?,?,?,?,?,?,?,?)""",
            (storage_title, _text(body.get("case_type")) or _text(series.get("case_type")), _text(body.get("current_stage")),
             _text(body.get("court_contact")), _text(body.get("party_contact")), _text(body.get("memo")), stamp, stamp,
             series["id"], code, sort_order, display, validate_mode(body.get("facts_mode")), _text(body.get("facts_difference")),
             validate_mode(body.get("contract_mode")), _text(body.get("contract_difference")),
             _text(body.get("other_differences")), _text(body.get("case_focus")), "",
             _json(_detail_contact_selection(body.get("detail_contact_selection")))),
        )
        child_id = int(cur.lastrowid)
        parties = body.get("parties")
        if parties is None:
            parties = [_row(r) for r in conn.execute("SELECT party_group,role,name,credit_code FROM case_manager_parties WHERE case_id=? ORDER BY sort_order,id", (series["id"],)).fetchall()]
        replace_parties(conn, child_id, parties)
        replace_case_numbers(conn, child_id, body.get("case_numbers") or [])
        replace_claims(conn, child_id, body.get("claims") or [])
        replace_milestones(conn, child_id, body.get("milestones") or [])
        replace_custom_values(conn, int(series["id"]), child_id, body.get("custom_values") or {})
        sync_child_title(conn, series, child_id, display, code, stamp)
        audit(conn, child_id, "created", "创建系列子案")
        return child_id

    def update_child_record(conn: Any, child_id: int, body: Dict[str, Any]) -> None:
        child = require_case(conn, child_id, "series_child")
        series = require_case(conn, int(child["parent_series_id"]), "series")
        stamp = _now()
        code = _text(body.get("series_code")) or _text(child.get("series_code"))
        display = _text(body.get("display_name") or body.get("series_display_name")) or _text(child.get("series_display_name"))
        duplicate = conn.execute(
            """SELECT 1 FROM case_manager_cases
               WHERE parent_series_id=? AND series_code=? AND id<>? AND source_status<>'deleted'""",
            (series["id"], code, child_id),
        ).fetchone()
        if duplicate:
            raise HTTPException(status_code=409, detail=f"系列内编号“{code}”已存在")
        def next_text(key: str) -> str:
            return _text(body.get(key)) if key in body else _text(child.get(key))
        conn.execute(
            """UPDATE case_manager_cases SET title=?,case_type=?,current_stage=?,court_contact=?,party_contact=?,memo=?,
               series_code=?,series_display_name=?,facts_mode=?,facts_difference=?,contract_mode=?,contract_difference=?,
               other_differences=?,case_focus=?,detail_contact_selection_json=?,updated_at=? WHERE id=?""",
            (_text(child.get("title")), next_text("case_type") or _text(series.get("case_type")), next_text("current_stage"),
             next_text("court_contact"), next_text("party_contact"), next_text("memo"), code, display,
             validate_mode(body.get("facts_mode") if "facts_mode" in body else child.get("facts_mode")), next_text("facts_difference"),
             validate_mode(body.get("contract_mode") if "contract_mode" in body else child.get("contract_mode")),
             next_text("contract_difference"), next_text("other_differences"), next_text("case_focus"),
             _json(_detail_contact_selection(body.get("detail_contact_selection"))) if "detail_contact_selection" in body
             else _text(child.get("detail_contact_selection_json") or "{}"), stamp, child_id),
        )
        if "parties" in body:
            replace_parties(conn, child_id, body.get("parties") or [])
        if "case_numbers" in body:
            replace_case_numbers(conn, child_id, body.get("case_numbers") or [])
        if "claims" in body:
            replace_claims(conn, child_id, body.get("claims") or [])
        if "milestones" in body:
            replace_milestones(conn, child_id, body.get("milestones") or [])
        if "custom_values" in body:
            replace_custom_values(conn, int(series["id"]), child_id, body.get("custom_values") or {})
        sync_child_title(conn, series, child_id, display, code, stamp)
        audit(conn, child_id, "updated", "编辑系列子案")

    def update_inline_value(conn: Any, series_id: int, child_id: int, field: str, value: Any) -> None:
        child = require_case(conn, child_id, "series_child")
        if int(child.get("parent_series_id") or 0) != series_id:
            raise HTTPException(status_code=404, detail="子案件不属于该系列")
        text_value = _text(value)
        profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
        column = next((column for column in _profile_columns(profile) if column["key"] == field), {})
        try:
            validate_table_value(text_value, column)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"“{column.get('label', field)}”：{exc}") from exc
        if field in EDITABLE_CASE_FIELDS:
            if field == "display_name" and not text_value:
                raise HTTPException(status_code=400, detail="子案名称不能为空")
            update_child_record(conn, child_id, {field: text_value})
            return
        if field in {"clients", "opponents"}:
            group = "client" if field == "clients" else "other"
            existing = [_row(r) for r in conn.execute(
                "SELECT party_group,role,name,credit_code FROM case_manager_parties WHERE case_id=? ORDER BY sort_order,id",
                (child_id,),
            ).fetchall()]
            kept = [item for item in existing if item.get("party_group") != group]
            names = [name.strip() for name in text_value.replace("，", "、").replace(",", "、").split("、") if name.strip()]
            role = "委托人" if group == "client" else "对方当事人"
            replace_parties(conn, child_id, [*kept, *({"party_group": group, "role": role, "name": name} for name in names)])
            sync_child_title(conn, require_case(conn, series_id, "series"), child_id)
            audit(conn, child_id, "updated", f"表格内编辑：{'委托人' if group == 'client' else '对方当事人'}")
            return
        if field in {"case_no", "court"}:
            numbers = [_row(r) for r in conn.execute(
                "SELECT * FROM case_manager_case_numbers WHERE case_id=? ORDER BY sort_order,id", (child_id,)
            ).fetchall()]
            counterpart = "court" if field == "case_no" else "case_no"
            previous_counterpart = "\n".join(_text(item.get(counterpart)) for item in numbers if _text(item.get(counterpart)))
            # The table edits the entire displayed column, not only its first row.
            # Keep counterpart fields and filing metadata on their existing records.
            lines = [line.strip() for line in text_value.splitlines() if line.strip()]
            # Match unchanged lines before assigning edited/new lines. Deleting the
            # first number must not attach the second number to its filing dates.
            assigned = [None] * len(lines)
            used = set()
            for line_index, line in enumerate(lines):
                match = next((index for index, item in enumerate(numbers)
                              if index not in used and _text(item.get(field)) == line), None)
                if match is not None:
                    assigned[line_index] = match
                    used.add(match)
            remaining = [index for index in range(len(numbers)) if index not in used]
            ordered = []
            for line, match in zip(lines, assigned):
                if match is None:
                    match = remaining.pop(0) if remaining else None
                item = dict(numbers[match]) if match is not None else {}
                if match is not None:
                    used.add(match)
                item[field] = line
                ordered.append(item)
            for index, item in enumerate(numbers):
                if index not in used:
                    ordered.append({**item, field: ""})
            numbers = ordered
            next_counterpart = "\n".join(_text(item.get(counterpart)) for item in numbers if _text(item.get(counterpart)))
            if next_counterpart != previous_counterpart:
                counterpart_format = dict(cell_formats(conn, child_id).get(counterpart) or {})
                counterpart_format.pop("runs", None)
                replace_cell_format(conn, series_id, child_id, counterpart, counterpart_format)
            replace_case_numbers(conn, child_id, numbers)
            audit(conn, child_id, "updated", f"表格内编辑：{'案号' if field == 'case_no' else '受理机构'}")
            return
        profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
        column_keys = {item["key"] for item in _profile_columns(profile)}
        if field not in column_keys:
            raise HTTPException(status_code=400, detail="该列不存在或已被删除")
        replace_custom_values(conn, series_id, child_id, {field: text_value})
        sync_child_title(conn, require_case(conn, series_id, "series"), child_id)
        audit(conn, child_id, "updated", f"表格内编辑：{series_column_label(profile, field)}")

    # Idempotently upgrade existing series-child display titles without changing substantive case data.
    with get_db() as conn:
        existing_series = [_row(row) for row in conn.execute(
            "SELECT * FROM case_manager_cases WHERE case_kind='series'"
        ).fetchall()]
        for series in existing_series:
            child_rows = conn.execute(
                "SELECT id,series_code,series_display_name FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' ORDER BY series_order,id",
                (series["id"],),
            ).fetchall()
            for child in child_rows:
                sync_child_title(conn, series, int(child["id"]), _text(child["series_display_name"]), _text(child["series_code"]))
        conn.commit()

    @app.get("/api/case-manager/series-options")
    def series_options(kind: str, q: str = "", limit: int = 80):
        query = _text(q).lower()
        max_items = max(10, min(int(limit or 80), 300))
        with get_db() as conn:
            if kind == "clients":
                rows = conn.execute("SELECT id,name,identity_code,client_type,contact_person,phone FROM case_manager_clients ORDER BY name LIMIT 1000").fetchall()
                items = [{"id": row["id"], "value": _text(row["name"]), "label": _text(row["name"]), "identity_code": _text(row["identity_code"]), "meta": " · ".join(value for value in [_text(row["client_type"]), _text(row["contact_person"]), _text(row["phone"]), _text(row["identity_code"])] if value)} for row in rows]
            elif kind == "opponents":
                rows = conn.execute("SELECT id,name,identity_code FROM case_manager_opponents ORDER BY name LIMIT 1000").fetchall()
                items = [{"id": row["id"], "value": _text(row["name"]), "label": _text(row["name"]), "identity_code": _text(row["identity_code"]), "meta": _text(row["identity_code"])} for row in rows]
            elif kind == "parties":
                rows = conn.execute(
                    """SELECT id,name,identity_code,'委托人库' source FROM case_manager_clients
                       UNION ALL SELECT id,name,identity_code,'对方库' source FROM case_manager_opponents
                       ORDER BY name LIMIT 1600"""
                ).fetchall()
                items = [{"id": row["id"], "value": _text(row["name"]), "label": _text(row["name"]), "meta": " · ".join(x for x in [_text(row["source"]), _text(row["identity_code"])] if x)} for row in rows]
            else:
                sql_by_kind = {
                    "case_types": "SELECT DISTINCT case_type value FROM case_manager_cases WHERE case_type<>'' ORDER BY value",
                    "stages": "SELECT DISTINCT current_stage value FROM case_manager_cases WHERE current_stage<>'' ORDER BY value",
                    "party_roles": "SELECT DISTINCT role value FROM case_manager_parties WHERE role<>'' ORDER BY value",
                    "courts": "SELECT DISTINCT court value FROM case_manager_case_numbers WHERE court<>'' ORDER BY value",
                    "number_types": "SELECT DISTINCT number_type value FROM case_manager_case_numbers WHERE number_type<>'' ORDER BY value",
                }
                defaults = {
                    "stages": ["待补充", "立案", "一审", "二审", "再审审查", "执行", "仲裁", "调解", "已结案"],
                    "party_roles": ["委托人", "原告", "被告", "第三人", "申请人", "被申请人", "申请执行人", "被执行人"],
                    "number_types": ["一审", "二审", "再审", "执行", "仲裁"],
                }
                if kind not in sql_by_kind:
                    raise HTTPException(status_code=400, detail="不支持的候选数据类型")
                values = [_text(row[0]) for row in conn.execute(sql_by_kind[kind]).fetchall()]
                values.extend(defaults.get(kind, []))
                seen: set[str] = set()
                items = []
                for value in values:
                    if value and value not in seen:
                        seen.add(value)
                        items.append({"value": value, "label": value, "meta": ""})
        if query:
            items = [item for item in items if query in (item.get("label") or "").lower() or query in (item.get("meta") or "").lower()]
        return {"items": items[:max_items]}

    @app.post("/api/case-manager/series")
    async def create_series(request: Request):
        body = await request.json()
        title = _text(body.get("title"))
        if not title:
            raise HTTPException(status_code=400, detail="系列案件名称不能为空")
        initial_preview_token = _text(body.get("initial_import_preview_id"))
        initial_preview = import_previews.get(initial_preview_token) if initial_preview_token else None
        if initial_preview_token and not initial_preview:
            raise HTTPException(status_code=404, detail="首批子案导入预览已失效，请重新上传")
        if initial_preview and int(initial_preview.get("series_id") or 0) != 0:
            raise HTTPException(status_code=400, detail="首批子案导入预览无效")
        initial_parsed = (initial_preview or {}).get("parsed") or {}
        if initial_preview and initial_parsed.get("errors"):
            raise HTTPException(status_code=400, detail="首批子案表格仍有错误")
        profile = body.get("profile") or {}
        series_memo = _text(profile.get("series_memo"))
        memo = series_memo if "series_memo" in profile else _text(body.get("memo"))
        stamp = _now()
        with get_db() as conn:
            existing = conn.execute(
                "SELECT case_kind,source_status FROM case_manager_cases WHERE title=? AND source_status<>'deleted' LIMIT 1",
                (title,),
            ).fetchone()
            if existing:
                location = "归档案件" if _text(existing["source_status"]) == "archived" else "在办案件"
                kind = "系列案件" if _text(existing["case_kind"]) == "series" else "普通案件"
                raise HTTPException(status_code=409, detail=f"{location}中已有同名{kind}，请打开原记录或修改系列案件名称")
            deleted_matches = conn.execute(
                "SELECT id FROM case_manager_cases WHERE title=? AND source_status='deleted' ORDER BY id",
                (title,),
            ).fetchall()
            for deleted in deleted_matches:
                deleted_id = int(deleted["id"])
                tombstone_title = f"{title} · 已删除 #{deleted_id}"
                conn.execute(
                    "UPDATE case_manager_cases SET title=?,updated_at=? WHERE id=?",
                    (tombstone_title, stamp, deleted_id),
                )
                audit(conn, deleted_id, "renamed", "为重新创建同名案件释放已删除记录的名称")
            cur = conn.execute(
                """INSERT INTO case_manager_cases
                   (title,case_type,current_stage,court_contact,party_contact,memo,source_status,deleted_at,archived_at,pinned,
                    created_at,updated_at,case_kind,parent_series_id,series_code,series_order,series_display_name)
                   VALUES (?,?,?,?,?,?,'active','','',0,?,?,'series',NULL,'',0,'')""",
                (title, _text(body.get("case_type")), _text(body.get("current_stage")), _text(body.get("court_contact")),
                 _text(body.get("party_contact")), memo, stamp, stamp),
            )
            series_id = int(cur.lastrowid)
            initial_columns = initial_parsed.get("columns") if initial_parsed.get("generic") else None
            conn.execute(
                """INSERT INTO case_manager_series_profiles
                   (series_case_id,common_facts,common_contract_terms,series_memo,custom_fields_json,public_field_order_json,public_field_settings_json,table_columns_json,table_settings_json,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (series_id, _text(profile.get("common_facts")), _text(profile.get("common_contract_terms")),
                 _text(profile.get("series_memo")), _json(_profile_custom_fields({"custom_fields_json": _json(profile.get("custom_fields") or [])})), _json(_profile_public_field_order({"public_field_order_json": _json(profile.get("public_field_order") or [])})), _json(_profile_public_field_settings({"public_field_settings_json": _json(profile.get("public_field_settings") or [])})), _json(_sanitize_columns(initial_columns or profile.get("table_columns") or DEFAULT_SERIES_COLUMNS)),
                 _json(DEFAULT_TABLE_SETTINGS), stamp, stamp),
            )
            replace_parties(conn, series_id, body.get("parties") or [])
            replace_claims(conn, series_id, body.get("common_claims") or [], parent_kind=True)
            series = require_case(conn, series_id, "series")
            for index, child in enumerate(body.get("children") or []):
                create_child_record(conn, series, child, index)
            if initial_preview and initial_parsed.get("generic"):
                imported_columns = _sanitize_columns(initial_parsed.get("columns") or [])
                start_order = len(body.get("children") or [])
                for offset, row in enumerate(initial_parsed.get("generic_rows") or []):
                    child_body = generic_row_to_child(row, imported_columns, start_order + offset)
                    # Initial imports must never overwrite pasted children with the same code.
                    create_child_record(conn, series, child_body, start_order + offset)
            audit(conn, series_id, "created", "创建系列案件")
            conn.commit()
            if initial_preview_token:
                import_previews.pop(initial_preview_token, None)
            return series_detail(conn, series_id)

    @app.get("/api/case-manager/series/{series_id}")
    def get_series(series_id: int, view: str = ""):
        with get_db() as conn:
            conn.execute("BEGIN")
            return series_detail(conn, series_id, public_view=view == "public")

    @app.get("/api/case-manager/series/{series_id}/overview")
    def get_series_overview(series_id: int, attention_bucket: str = "", attention_page: int = 1):
        if attention_bucket and attention_bucket not in SERIES_ATTENTION_BUCKETS:
            raise HTTPException(status_code=422, detail="无效的事项分类")
        with get_db() as conn:
            conn.execute("BEGIN")
            series = require_case(conn, series_id, "series")
            profile = _row(conn.execute(
                "SELECT table_columns_json FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)
            ).fetchone())
            common_claims = [_row(row) for row in conn.execute(
                "SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (series_id,)
            )]
            children = [_row(row) for row in conn.execute(
                """SELECT * FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child'
                   ORDER BY series_order,id""", (series_id,)
            )]
            columns = _profile_columns(profile)
            stats = series_core_stats(conn, series_id, children, columns, common_claims)
            active_children = [child for child in children if child.get("source_status") == "active"]
            numbered_ids = {row["case_id"] for row in conn.execute(
                """SELECT n.case_id,n.case_no FROM case_manager_case_numbers n
                   WHERE n.case_id IN (SELECT id FROM case_manager_cases
                                      WHERE parent_series_id=? AND case_kind='series_child' AND source_status='active')""",
                (series_id,),
            ) if _text(row["case_no"])}
            reminders = series_reminder_rows(conn, series_id)
            today = dt.date.today()
            attention = series_attention(
                reminders, today, attention_bucket, max(1, attention_page),
                todo_occurrences_between=todo_occurrences_between,
            )
            attach_attention_case_identity(conn, series_id, columns, attention)
        stats.update(overdue=attention["overdue"]["total"], next_7_days=attention["upcoming"]["total"],
                     reminder_total=len(reminders))
        return {
            **{key: series[key] for key in ("id", "title", "case_type", "current_stage", "source_status")},
            "today": today.isoformat(), "stats": stats, "attention": attention,
            "data_gaps": {
                "missing_stage": sum(_text(child.get("current_stage")) in {"", "待补充"} for child in active_children),
                "missing_case_no": sum(child["id"] not in numbered_ids for child in active_children),
            },
        }

    @app.get("/api/case-manager/series/{series_id}/attention/{item_type}/{item_id}")
    def get_series_attention_item(series_id: int, item_type: str, item_id: int):
        if item_type not in SERIES_REMINDER_TABLES:
            raise HTTPException(status_code=404, detail="系列案件事项不存在")
        table = SERIES_REMINDER_TABLES[item_type][0]
        with get_db() as conn:
            require_case(conn, series_id, "series")
            item = _row(conn.execute(
                f"""SELECT r.* FROM {table} r JOIN case_manager_cases c ON c.id=r.case_id
                    WHERE r.id=? AND {SERIES_REMINDER_SCOPE}""", (item_id, series_id, series_id)
            ).fetchone())
        if not item:
            raise HTTPException(status_code=404, detail="系列案件事项不存在")
        if item_type == "appeal" and (status := judgment_reminder_status(item)):
            item.update(deadline_at="", period_days=None, reminder_status=status)
        return item

    @app.put("/api/case-manager/series/{series_id}")
    async def update_series(series_id: int, request: Request):
        body = await request.json()
        with get_db() as conn:
            current = require_case(conn, series_id, "series")
            title = _text(body.get("title")) or _text(current.get("title"))
            existing = conn.execute(
                """SELECT case_kind,source_status FROM case_manager_cases
                   WHERE title=? AND id<>? AND source_status<>'deleted' LIMIT 1""",
                (title, series_id),
            ).fetchone()
            if existing:
                location = "归档案件" if _text(existing["source_status"]) == "archived" else "在办案件"
                kind = "系列案件" if _text(existing["case_kind"]) == "series" else "普通案件"
                raise HTTPException(status_code=409, detail=f"{location}中已有同名{kind}，请打开原记录或修改系列案件名称")
            stamp = _now()
            profile = body.get("profile") or {}
            current_profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
            series_memo = _text(profile.get("series_memo")) if "series_memo" in profile else _text(current_profile.get("series_memo"))
            memo = series_memo if "series_memo" in profile else (_text(body.get("memo")) if "memo" in body else _text(current.get("memo")))
            court_contact = _text(body.get("court_contact")) if "court_contact" in body else _text(current.get("court_contact"))
            party_contact = _text(body.get("party_contact")) if "party_contact" in body else _text(current.get("party_contact"))
            conn.execute(
                """UPDATE case_manager_cases SET title=?,case_type=?,current_stage=?,court_contact=?,party_contact=?,memo=?,updated_at=? WHERE id=?""",
                (title, _text(body.get("case_type")), _text(body.get("current_stage")), court_contact,
                 party_contact, memo, stamp, series_id),
            )
            if title != current.get("title"):
                for table in ("case_manager_todos", "case_manager_hearings", "case_manager_preservations", "case_manager_appeals"):
                    conn.execute(f"UPDATE {table} SET title=?,updated_at=? WHERE case_id=?", (title, stamp, series_id))
            if title != current.get("title"):
                renamed_series = {**current, "id": series_id, "title": title}
                children = conn.execute(
                    "SELECT id,series_code,series_display_name FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child'",
                    (series_id,),
                ).fetchall()
                for child in children:
                    sync_child_title(conn, renamed_series, int(child["id"]), _text(child["series_display_name"]), _text(child["series_code"]), stamp)
            next_columns = profile.get("table_columns") if "table_columns" in profile else _profile_columns(current_profile)
            next_settings = profile.get("table_settings") if "table_settings" in profile else _profile_settings(current_profile)
            next_custom_fields = profile.get("custom_fields") if "custom_fields" in profile else _profile_custom_fields(current_profile)
            next_public_field_order = profile.get("public_field_order") if "public_field_order" in profile else _profile_public_field_order(current_profile)
            next_public_field_settings = profile.get("public_field_settings") if "public_field_settings" in profile else _profile_public_field_settings(current_profile)
            conn.execute(
                """UPDATE case_manager_series_profiles SET common_facts=?,common_contract_terms=?,series_memo=?,custom_fields_json=?,public_field_order_json=?,public_field_settings_json=?,table_columns_json=?,table_settings_json=?,updated_at=? WHERE series_case_id=?""",
                (_text(profile.get("common_facts")), _text(profile.get("common_contract_terms")), series_memo,
                 _json(_profile_custom_fields({"custom_fields_json": _json(next_custom_fields)})), _json(_profile_public_field_order({"public_field_order_json": _json(next_public_field_order)})), _json(_profile_public_field_settings({"public_field_settings_json": _json(next_public_field_settings)})), _json(_sanitize_columns(next_columns)), _json(_profile_settings({"table_settings_json": _json(next_settings)})), stamp, series_id),
            )
            if "parties" in body:
                replace_parties(conn, series_id, body.get("parties") or [])
            if "common_claims" in body:
                replace_claims(conn, series_id, body.get("common_claims") or [], parent_kind=True)
            audit(conn, series_id, "updated", "修改系列共性信息")
            conn.commit()
            return series_detail(conn, series_id)

    public_case_fields = {"title", "case_type", "current_stage", "court_contact", "party_contact"}
    public_text_fields = {"common_facts", "common_contract_terms"}
    public_setting_fields = {
        "public_field_order": ("public_field_order_json", _profile_public_field_order),
        "public_field_settings": ("public_field_settings_json", _profile_public_field_settings),
    }

    @app.patch("/api/case-manager/series/{series_id}/public")
    async def update_series_public(series_id: int, request: Request):
        body = await request.json()
        changes = body.get("changes") if isinstance(body, dict) else None
        if not isinstance(changes, dict) or not changes:
            raise HTTPException(400, "请选择要保存的公共信息字段")
        preview = body.get("preview_claim_removals") is True
        with get_db() as conn:
            conn.execute("BEGIN" if preview else "BEGIN IMMEDIATE")
            series = require_case(conn, series_id, "series")
            if series.get("source_status") == "deleted":
                raise HTTPException(409, "该系列已移入垃圾站，请恢复后编辑")
            profile = _row(conn.execute(
                "SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)
            ).fetchone())
            case_updates, profile_updates, saved = {}, {}, {}
            party_rows = claim_rows = party_next = claim_next = None
            custom_fields = _profile_custom_fields(profile)
            custom_changed = False
            for field, change in changes.items():
                if not isinstance(change, dict) or not {"expected", "value"} <= change.keys():
                    raise HTTPException(400, "公共字段缺少编辑前后的值")
                value = change["value"]
                if field in public_case_fields | public_text_fields | {"series_memo"}:
                    if not isinstance(value, str):
                        raise HTTPException(400, "公共文本字段格式无效")
                    value = _text(value)
                    if field == "title" and not value:
                        raise HTTPException(400, "请填写系列案件名称")
                    if field in public_case_fields:
                        current = _text(series.get(field))
                        if current != value:
                            case_updates[field] = value
                    elif field in public_text_fields:
                        current = _text(profile.get(field))
                        if current != value:
                            profile_updates[field] = value
                    else:
                        current = _text(series.get("memo")) or _text(profile.get("series_memo"))
                        if current != value:
                            case_updates["memo"] = profile_updates["series_memo"] = value
                elif field in public_setting_fields:
                    column, normalize = public_setting_fields[field]
                    if not isinstance(value, list):
                        raise HTTPException(400, "公共字段设置格式无效")
                    current = normalize(profile)
                    value = normalize({column: _json(value)})
                    if current != value:
                        profile_updates[column] = _json(value)
                elif field == "parties":
                    party_rows = series_public_parties(conn, series_id)
                    current = [public_party_value(row) for row in party_rows]
                    value = public_editor_rows(value, current, field)
                    if current != value:
                        party_next = value
                elif field == "common_claims":
                    claim_rows = [_row(row) for row in conn.execute(
                        "SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (series_id,)
                    )]
                    current = [public_claim_value(row) for row in claim_rows]
                    value = public_editor_rows(value, current, field)
                    if current != value:
                        claim_next = value
                elif field.startswith("custom:") and (key := field[len("custom:"):]):
                    current = next((item for item in custom_fields if item["key"] == key), None)
                    if value is not None:
                        if not isinstance(value, dict) or not all(isinstance(value.get(name), str) for name in ("label", "value")) or not _text(value["label"]):
                            raise HTTPException(400, "请填写自定义字段名称")
                        value = {"key": key, "label": _text(value["label"]), "value": _text(value["value"])}
                    if current != value:
                        index = custom_fields.index(current) if current is not None else len(custom_fields)
                        custom_fields[index:index + 1] = [value] if value is not None else []
                        custom_changed = True
                else:
                    raise HTTPException(400, "包含无法编辑的公共字段")
                if current != change["expected"] and current != value:
                    raise HTTPException(409, "该公共字段已有更新，本次输入已保留。请重新打开系列核对后再保存。")
                saved[field] = value

            impact = public_claim_removal_impact(conn, claim_rows, claim_next) if claim_next is not None else []
            if preview:
                return {"claim_removals": impact}
            if impact and body.get("acknowledged_override_ids") != [item["override_id"] for item in impact]:
                raise HTTPException(409, "待删除的共同请求仍有子案关联。请重新核对影响范围并确认。")
            if custom_changed:
                profile_updates["custom_fields_json"] = _json(custom_fields)
            title = case_updates.get("title")
            if title and conn.execute(
                "SELECT 1 FROM case_manager_cases WHERE title=? AND id<>? AND source_status<>'deleted' LIMIT 1",
                (title, series_id),
            ).fetchone():
                raise HTTPException(409, "在办或归档案件中已有同名案件，请更换系列案件名称")
            if case_updates or profile_updates or party_next is not None or claim_next is not None:
                stamp = _now()
                if case_updates:
                    columns = ",".join(f"{key}=?" for key in case_updates)
                    conn.execute(f"UPDATE case_manager_cases SET {columns},updated_at=? WHERE id=?",
                                 (*case_updates.values(), stamp, series_id))
                if title:
                    for table in ("case_manager_todos", "case_manager_hearings", "case_manager_preservations", "case_manager_appeals"):
                        conn.execute(f"UPDATE {table} SET title=?,updated_at=? WHERE case_id=?", (title, stamp, series_id))
                    renamed = {**series, "title": title}
                    for child in conn.execute(
                        "SELECT id,series_code,series_display_name FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child'",
                        (series_id,),
                    ).fetchall():
                        sync_child_title(conn, renamed, child["id"], _text(child["series_display_name"]), _text(child["series_code"]), stamp)
                if profile_updates:
                    columns = ",".join(f"{key}=?" for key in profile_updates)
                    conn.execute(f"UPDATE case_manager_series_profiles SET {columns},updated_at=? WHERE series_case_id=?",
                                 (*profile_updates.values(), stamp, series_id))
                if party_next is not None:
                    save_public_parties(conn, series_id, party_next, party_rows, stamp)
                if claim_next is not None:
                    replace_claims(conn, series_id, claim_next, parent_kind=True, stable_ids=True)
                audit(conn, series_id, "updated", "修改系列共性信息")
            if "parties" in changes:
                saved["parties"] = series_public_parties(conn, series_id) if party_next is not None else party_rows
            stats = None
            if "common_claims" in changes:
                saved["common_claims"] = [_row(row) for row in conn.execute(
                    "SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (series_id,)
                )] if claim_next is not None else claim_rows
                children = [_row(row) for row in conn.execute(
                    "SELECT * FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child'", (series_id,)
                )]
                stats = series_core_stats(conn, series_id, children, _profile_columns(profile), saved["common_claims"])
            conn.commit()
            return {"values": saved, **({"stats": stats} if stats is not None else {})}

    def intake_preview(series_id: int, drafts: List[Dict[str, Any]]) -> Dict[str, Any]:
        with get_db() as conn:
            series = require_case(conn, series_id, "series")
            matches = intake_matches(conn, (draft["case_no"] for draft in drafts))
            common_names = [row[0] for row in conn.execute(
                "SELECT name FROM case_manager_parties WHERE case_id=? AND TRIM(name)<>'' ORDER BY sort_order,id", (series_id,),
            )]
        return {"items": [{**draft, "match": intake_target(matches[draft["case_no"]], series_id)} for draft in drafts],
                "common_names": list(dict.fromkeys(common_names)), "series_case_type": _text(series.get("case_type"))}

    @app.post("/api/case-manager/series/{series_id}/intake-preview")
    def preview_child_intake(series_id: int, body: Dict[str, Any]):
        if "case_numbers" in body:
            values = body["case_numbers"]
            if not isinstance(values, list) or len(values) > INTAKE_NUMBER_LIMIT:
                raise HTTPException(status_code=400, detail="一次最多核对 20 个案号。")
            numbers = list(dict.fromkeys(number for value in values if (number := intake_case_no(value))))
            return intake_preview(series_id, [{"case_no": number} for number in numbers])
        text = body.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > INTAKE_TEXT_LIMIT:
            raise HTTPException(status_code=400, detail="请粘贴 24,000 字以内的通知或文书正文。")
        return intake_preview(series_id, parse_series_intake(text, "粘贴的正文"))

    @app.post("/api/case-manager/series/{series_id}/intake-upload")
    async def preview_child_intake_upload(series_id: int, file: UploadFile = File(...)):
        with get_db() as conn:
            require_case(conn, series_id, "series")
        try:
            data = await file.read(INTAKE_FILE_LIMIT + 1)
            if not data or len(data) > INTAKE_FILE_LIMIT:
                raise HTTPException(status_code=400, detail="请选择 12 MB 以内的非空文件。")
            filename = intake_value(file.filename)
            text = await run_in_threadpool(extract_series_intake_upload, data, filename)
        finally:
            await file.close()
        if len(text) > INTAKE_TEXT_LIMIT:
            raise HTTPException(status_code=400, detail="材料文字超过 24,000 字，请缩小材料范围。")
        drafts = parse_series_intake(text, filename)
        return await run_in_threadpool(intake_preview, series_id, drafts)

    @app.post("/api/case-manager/series/{series_id}/intake-commit")
    def commit_child_intake(series_id: int, body: Dict[str, Any]):
        case_no = intake_case_no(body.get("case_no"))
        if not case_no:
            raise HTTPException(status_code=400, detail="请核对完整案号。")
        expected_id = body.get("expected_case_id")
        if expected_id is not None and (type(expected_id) is not int or expected_id < 1):
            raise HTTPException(status_code=400, detail="请选择匹配的子案。")
        values = {key: intake_value(body.get(key)) for key in INTAKE_FIELDS}
        calendar_changes = None
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            series = require_case(conn, series_id, "series")
            if series.get("source_status") == "deleted":
                raise HTTPException(status_code=409, detail="请先恢复已删除的系列案。")
            target = intake_target(intake_matches(conn, [case_no])[case_no], series_id)
            if target["status"] == "blocked":
                raise HTTPException(status_code=409, detail=target["reason"])
            if expected_id is not None and target.get("id") != expected_id:
                raise HTTPException(status_code=409, detail="匹配结果已变化，请重新核对案号。")
            if target["status"] == "existing":
                child_id = target["id"]
                filled = [key for key in target["missing"] if expected_id == child_id and values[key]]
                for key in filled:
                    if key == "court":
                        conn.execute("UPDATE case_manager_case_numbers SET court=?,updated_at=? WHERE id=? AND case_id=?",
                                     (values[key], _now(), target["number_id"], child_id))
                    else:
                        conn.execute(f"UPDATE case_manager_cases SET {key}=? WHERE id=?", (values[key], child_id))
                if filled:
                    audit(conn, child_id, "updated", "收案时补齐空白字段", [
                        {"field": key, "label": INTAKE_FIELDS[key], "before": "", "after": values[key]} for key in filled
                    ])
                    conn.commit()
                return {"status": "updated" if filled else "existing", "child_id": child_id, "filled": filled,
                        "series_code": target["series_code"], "display_name": target["display_name"]}
            display_name = intake_value(body.get("display_name"))
            if not display_name:
                raise HTTPException(status_code=400, detail="请核对子案名称。")
            child = {"display_name": display_name, "case_type": values["case_type"], "current_stage": values["current_stage"],
                     "case_numbers": [{"case_no": case_no, "court": values["court"], "number_type": intake_value(body.get("number_type"), 50)}]}
            parties = body.get("parties")
            if parties is not None and (not isinstance(parties, list) or len(parties) > INTAKE_NUMBER_LIMIT):
                raise HTTPException(status_code=400, detail="一次最多补充 20 名子案当事人。")
            if parties:
                combined = [_row(row) for row in conn.execute(
                    "SELECT party_group,role,name,credit_code FROM case_manager_parties WHERE case_id=? ORDER BY sort_order,id", (series_id,),
                )]
                inherited = {party["name"].strip() for party in combined}
                for party in parties:
                    if not isinstance(party, dict):
                        continue
                    name = intake_value(party.get("name"), 100)
                    if not name or name in inherited:
                        continue
                    inherited.add(name)
                    combined.append({"name": name, "role": intake_value(party.get("role"), 50),
                                     "party_group": "client" if party.get("party_group") == "client" else "other"})
                child["parties"] = combined
            child_id = create_child_record(conn, series, child)
            code = conn.execute("SELECT series_code FROM case_manager_cases WHERE id=?", (child_id,)).fetchone()[0]
            audit(conn, series_id, "updated", f"从材料新增子案 {display_name}")
            calendar_changes = persist_child_judgment_appeals(conn, child_id, child)
            conn.commit()
        if sync_judgment_calendar and calendar_changes:
            sync_judgment_calendar(*calendar_changes)
        return {"status": "created", "child_id": child_id, "series_code": code, "display_name": display_name}

    @app.get("/api/case-manager/series/{series_id}/children")
    def list_children(series_id: int, q: str = "", stage: str = "", status: str = "all", risk: str = "", sort: str = "series_order", direction: str = "asc", page: int = 1, page_size: int = 100):
        with get_db() as conn:
            conn.execute("BEGIN")
            require_case(conn, series_id, "series")
            where = ["c.parent_series_id=?", "c.case_kind='series_child'"]
            args: List[Any] = [series_id]
            if status in {"active", "archived", "deleted"}:
                where.append("c.source_status=?")
                args.append(status)
            if stage:
                where.append("c.current_stage=?")
                args.append(stage)
            if risk == "overdue":
                where.append("""(
                    EXISTS (SELECT 1 FROM case_manager_todos t WHERE t.case_id=c.id AND COALESCE(t.status,'pending')<>'completed' AND t.remind_at<>'' AND date(t.remind_at)<date('now','localtime'))
                    OR EXISTS (SELECT 1 FROM case_manager_hearings h WHERE h.case_id=c.id AND h.hearing_at<>'' AND date(h.hearing_at)<date('now','localtime'))
                    OR EXISTS (SELECT 1 FROM case_manager_preservations p WHERE p.case_id=c.id AND p.deadline_at<>'' AND date(p.deadline_at)<date('now','localtime'))
                    OR EXISTS (SELECT 1 FROM case_manager_appeals a WHERE a.case_id=c.id AND a.deadline_at<>'' AND date(a.deadline_at)<date('now','localtime'))
                )""")
            if q:
                pattern = f"%{q}%"
                where.append("""(c.series_code LIKE ? OR c.series_display_name LIKE ? OR c.case_focus LIKE ? OR c.other_differences LIKE ?
                    OR EXISTS (SELECT 1 FROM case_manager_parties p WHERE p.case_id=c.id AND (p.name LIKE ? OR p.role LIKE ?))
                    OR EXISTS (SELECT 1 FROM case_manager_case_numbers n WHERE n.case_id=c.id AND (n.case_no LIKE ? OR n.court LIKE ?))
                    OR EXISTS (SELECT 1 FROM case_manager_claims cl WHERE cl.case_id=c.id AND cl.claim_text LIKE ?)
                    OR EXISTS (SELECT 1 FROM case_manager_milestones m WHERE m.case_id=c.id AND (m.title LIKE ? OR m.notes LIKE ?))
                    OR EXISTS (SELECT 1 FROM case_manager_series_cell_values cv WHERE cv.child_case_id=c.id AND cv.value_text LIKE ?))""")
                args.extend([pattern] * 12)
            sql_where = " AND ".join(where)
            total = int(conn.execute(f"SELECT count(*) FROM case_manager_cases c WHERE {sql_where}", args).fetchone()[0])
            size = max(1, min(int(page_size or 100), 200))
            offset = (max(1, int(page or 1)) - 1) * size
            order_column = {
                "series_order": "c.series_order", "code": "c.series_code", "name": "c.series_display_name",
                "stage": "c.current_stage", "status": "c.source_status", "updated": "c.updated_at",
            }.get(sort, "c.series_order")
            order_direction = "DESC" if direction.lower() == "desc" else "ASC"
            rows = [_row(r) for r in conn.execute(
                f"SELECT c.* FROM case_manager_cases c WHERE {sql_where} ORDER BY {order_column} {order_direction},c.id {order_direction} LIMIT ? OFFSET ?",
                [*args, size, offset],
            ).fetchall()]
            common_claims = [_row(row) for row in conn.execute(
                "SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (series_id,)
            )] if rows else []
            items = series_child_summaries(conn, rows, common_claims, dt.date.today())
            return {"items": items, "total": total, "page": max(1, page), "page_size": size}

    @app.post("/api/case-manager/series/{series_id}/children")
    async def create_child(series_id: int, request: Request):
        body = await request.json()
        with get_db() as conn:
            series = require_case(conn, series_id, "series")
            requested_order = body.get("series_order")
            child_id = create_child_record(conn, series, body, int(requested_order) if requested_order is not None else None)
            audit(conn, series_id, "updated", f"新增子案 {_text(body.get('display_name'))}")
            calendar_changes = persist_child_judgment_appeals(conn, child_id, body)
            conn.commit()
            detail = child_detail(conn, child_id)
        if sync_judgment_calendar and calendar_changes:
            sync_judgment_calendar(*calendar_changes)
        return detail

    @app.post("/api/case-manager/series/{series_id}/children/insert")
    async def insert_children(series_id: int, request: Request):
        body = await request.json()
        count = max(1, min(int(body.get("count") or 1), 100))
        position = max(0, int(body.get("position") or 0))
        with get_db() as conn:
            series = require_case(conn, series_id, "series")
            visible_count = int(conn.execute(
                """SELECT count(*) FROM case_manager_cases
                   WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted'""",
                (series_id,),
            ).fetchone()[0])
            position = min(position, visible_count)
            created_ids: List[int] = []
            for offset in range(count):
                sequence = int(conn.execute(
                    "SELECT count(*)+1 FROM case_manager_cases WHERE parent_series_id=?",
                    (series_id,),
                ).fetchone()[0])
                child_id = create_child_record(
                    conn,
                    series,
                    {"display_name": f"新子案 {sequence}"},
                    position + offset,
                )
                created_ids.append(child_id)
            batch_id = uuid.uuid4().hex
            audit(conn, series_id, "updated", f"在主表第 {position + 1} 行前插入 {count} 个子案", batch_id=batch_id)
            conn.commit()
            return {
                "ok": True,
                "batch_id": batch_id,
                "items": [child_detail(conn, child_id) for child_id in created_ids],
            }

    @app.put("/api/case-manager/series/{series_id}/children/order")
    async def reorder_children(series_id: int, request: Request):
        body = await request.json()
        requested = [int(value) for value in body.get("child_ids") or [] if int(value or 0) > 0]
        if len(requested) != len(set(requested)):
            raise HTTPException(status_code=400, detail="子案排序中存在重复项目")
        with get_db() as conn:
            require_case(conn, series_id, "series")
            rows = conn.execute(
                """SELECT id FROM case_manager_cases
                   WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted'
                   ORDER BY series_order,id""",
                (series_id,),
            ).fetchall()
            existing = [int(row[0]) for row in rows]
            if set(requested) != set(existing) or len(requested) != len(existing):
                raise HTTPException(status_code=400, detail="请在清除筛选后对全部可见子案排序")
            stamp = _now()
            for order, child_id in enumerate(requested):
                conn.execute(
                    "UPDATE case_manager_cases SET series_order=?,updated_at=? WHERE id=?",
                    (order, stamp, child_id),
                )
            audit(conn, series_id, "updated", "调整系列子案行顺序")
            conn.commit()
        return {"ok": True, "child_ids": requested}

    @app.get("/api/case-manager/series/{series_id}/children/{child_id}")
    def get_child(series_id: int, child_id: int):
        with get_db() as conn:
            child = child_detail(conn, child_id)
            if int(child["series_id"]) != series_id:
                raise HTTPException(status_code=404, detail="子案件不属于该系列")
            return child

    @app.put("/api/case-manager/series/{series_id}/children/{child_id}")
    async def update_child(series_id: int, child_id: int, request: Request):
        body = await request.json()
        with get_db() as conn:
            child = require_case(conn, child_id, "series_child")
            if int(child.get("parent_series_id") or 0) != series_id:
                raise HTTPException(status_code=404, detail="子案件不属于该系列")
            update_child_record(conn, child_id, body)
            save_case_number_display_selection(conn, child_id, body)
            calendar_changes = persist_child_judgment_appeals(conn, child_id, body)
            conn.commit()
            detail = child_detail(conn, child_id)
        if sync_judgment_calendar and calendar_changes:
            sync_judgment_calendar(*calendar_changes)
        return detail

    @app.post("/api/case-manager/series/{series_id}/table/insert-copy")
    async def insert_table_copy(series_id: int, request: Request):
        body = await request.json()
        if not isinstance(body, dict) or len(_json(body).encode("utf-8")) > 4_000_000:
            raise HTTPException(status_code=400, detail="表格请求无效或过大，请分批操作")
        snapshot = body.get("snapshot")
        copied_rows = {}
        if snapshot is not None:
            if not isinstance(snapshot, dict) or not isinstance(snapshot.get("rows"), list):
                raise HTTPException(status_code=400, detail="复制快照无效")
            if len(_json(snapshot).encode("utf-8")) > 4_000_000:
                raise HTTPException(status_code=400, detail="复制内容过大，请分批操作")
            if "columns" in snapshot and (not isinstance(snapshot["columns"], list) or len(snapshot["columns"]) > 500 or any(not isinstance(column, dict) or not isinstance(column.get("key"), str) or not isinstance(column.get("label"), str) for column in snapshot["columns"])):
                raise HTTPException(status_code=400, detail="复制的列设置无效")
            for row in snapshot["rows"]:
                if not isinstance(row, dict) or not isinstance(row.get("values"), dict) or not isinstance(row.get("formats", {}), dict):
                    raise HTTPException(status_code=400, detail="复制快照无效")
                if any(not isinstance(value, str) or len(value) > 50000 for value in row["values"].values()):
                    raise HTTPException(status_code=400, detail="复制单元格内容无效或过长")
                copied_rows[str(row.get("id"))] = row
        axis = body.get("axis")
        if axis not in {"row", "column"} or body.get("side") not in {"before", "after"}:
            raise HTTPException(status_code=400, detail="插入位置无效")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            series = require_case(conn, series_id, "series")
            profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
            columns = _profile_columns(profile)
            history_ids = [row[0] for row in conn.execute("SELECT id FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted' ORDER BY id", (series_id,)).fetchall()] if body.get("record_history") else []
            if len(history_ids) > 500:
                raise HTTPException(status_code=400, detail="完整撤销每次支持不超过 500 个子案的系列")
            before_scope = table_scope(conn, series_id, history_ids, True) if body.get("record_history") else None
            created_ids = []
            created_keys = []
            if axis == "row":
                ids = body.get("source_ids")
                if not isinstance(ids, list) or not 1 <= len(ids) <= 100 or any(type(value) is not int or value <= 0 for value in ids) or type(body.get("target_id")) is not int:
                    raise HTTPException(status_code=400, detail="每次复制 1 至 100 行")
                sources = []
                for raw_id in dict.fromkeys(ids):
                    child = require_case(conn, int(raw_id), "series_child")
                    if int(child.get("parent_series_id") or 0) != series_id or child.get("source_status") == "deleted":
                        raise HTTPException(status_code=400, detail="复制源不属于当前系列或已删除")
                    source = child_summary(conn, child)
                    if snapshot is not None:
                        copied = copied_rows.get(str(child["id"]))
                        if copied is None:
                            raise HTTPException(status_code=400, detail="复制快照缺少源子案")
                        source = {**source, **copied["values"], "cell_formats": copied.get("formats", {}), "_copied_fields": set(copied["values"])}
                    sources.append(source)
                target = require_case(conn, int(body.get("target_id") or 0), "series_child")
                if int(target.get("parent_series_id") or 0) != series_id:
                    raise HTTPException(status_code=400, detail="插入目标不属于当前系列")
                position = int(target.get("series_order") or 0) + (1 if body["side"] == "after" else 0)
                for offset, source in enumerate(sources):
                    # New identity, independent folder/ledger; copy only displayed editable fields.
                    number = int(conn.execute("SELECT count(*)+1 FROM case_manager_cases WHERE parent_series_id=?", (series_id,)).fetchone()[0])
                    while conn.execute("SELECT 1 FROM case_manager_cases WHERE parent_series_id=? AND series_code=? AND source_status<>'deleted'", (series_id, str(number).zfill(3))).fetchone():
                        number += 1
                    child_id = create_child_record(conn, series, {"series_code": str(number).zfill(3), "display_name": source.get("display_name") or source.get("series_display_name") or "复制子案"}, position + offset)
                    for column in columns:
                        field = column["key"]
                        if (snapshot is not None and field not in source.get("_copied_fields", set())) or field == "series_code" or column.get("source") == "derived" or column.get("field_type") == "readonly":
                            continue
                        value = source.get(field, (source.get("custom_values") or {}).get(field, ""))
                        update_inline_value(conn, series_id, child_id, field, value)
                        replace_cell_format(conn, series_id, child_id, field, (source.get("cell_formats") or {}).get(field, {}))
                    created_ids.append(child_id)
            else:
                keys = body.get("source_keys")
                if not isinstance(keys, list) or not 1 <= len(keys) <= 50 or any(not isinstance(key, str) for key in keys) or not isinstance(body.get("target_key"), str):
                    raise HTTPException(status_code=400, detail="每次复制 1 至 50 列")
                lookup = {column["key"]: column for column in columns}
                target_key = body.get("target_key")
                if target_key not in lookup or any(key not in lookup for key in keys):
                    raise HTTPException(status_code=400, detail="源列或目标列不存在")
                position = next(i for i, column in enumerate(columns) if column["key"] == target_key) + (1 if body["side"] == "after" else 0)
                additions = []
                children = [child_summary(conn, _row(row)) for row in conn.execute("SELECT * FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted' ORDER BY series_order,id", (series_id,)).fetchall()]
                for key in dict.fromkeys(keys):
                    saved_columns = {column["key"]: column for column in (snapshot or {}).get("columns", [])}
                    source = saved_columns.get(key, lookup[key])
                    new_key = "custom_" + uuid.uuid4().hex
                    additions.append({**source, "key": new_key, "label": source["label"] + " 副本", "source": "custom", "field_type": "text", "hidden": False})
                    created_keys.append(new_key)
                next_columns = _sanitize_columns(columns[:position] + additions + columns[position:])
                conn.execute("UPDATE case_manager_series_profiles SET table_columns_json=?,updated_at=? WHERE series_case_id=?", (_json(next_columns), _now(), series_id))
                for child in children:
                    for key, new_key in zip(dict.fromkeys(keys), created_keys):
                        copied = copied_rows.get(str(child["id"])) if snapshot is not None else None
                        if snapshot is not None and (copied is None or key not in copied["values"]):
                            continue
                        value = copied["values"][key] if copied else child.get(key, (child.get("custom_values") or {}).get(key, ""))
                        update_inline_value(conn, series_id, child["id"], new_key, value)
                        replace_cell_format(conn, series_id, child["id"], new_key, ((copied.get("formats") if copied else child.get("cell_formats")) or {}).get(key, {}))
            audit(conn, series_id, "updated", "在系列主表插入复制的行列")
            token = None
            if before_scope is not None:
                affected = history_ids + created_ids
                token = remember_table_operation(series_id, before_scope, table_scope(conn, series_id, affected, True), affected, created_ids, True)
            conn.commit()
        return {"ok": True, "ids": created_ids, "keys": created_keys, "undo_token": token}

    def apply_table_updates(conn: Any, series_id: int, updates: List[Dict[str, Any]]) -> None:
        require_case(conn, series_id, "series")
        profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
        columns = {item["key"]: item for item in _profile_columns(profile)}
        normalized = []
        for update in updates:
            if not isinstance(update, dict):
                raise HTTPException(status_code=400, detail="单元格参数无效")
            try:
                child_id = int(update.get("childId"))
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="子案标识无效")
            field = _text(update.get("field"))
            column = columns.get(field)
            if not column or ("value" in update and (column.get("field_type") == "readonly" or column.get("source") == "derived")):
                raise HTTPException(status_code=400, detail=f"“{column.get('label', field) if column else field}”列不可编辑或不存在")
            child = require_case(conn, child_id, "series_child")
            if int(child.get("parent_series_id") or 0) != series_id:
                raise HTTPException(status_code=404, detail="子案件不属于该系列")
            if "value" in update and (not isinstance(update["value"], str) or len(update["value"]) > 50000):
                raise HTTPException(status_code=400, detail="单元格应为文本且不超过 50000 字符")
            current = child_summary(conn, child)
            current_value = current.get(field, (current.get("custom_values") or {}).get(field, ""))
            if "expectedValue" in update and str(current_value or "") != update["expectedValue"]:
                raise HTTPException(status_code=409, detail="单元格已被其他操作修改，请刷新核对后重试")
            if "expectedFormat" in update and cell_formats(conn, child_id).get(field, {}) != update["expectedFormat"]:
                raise HTTPException(status_code=409, detail="单元格格式已变化，请刷新核对后重试")
            normalized.append((child_id, field, update))
        # One transaction also covers structured parties/case numbers and audit rows.
        for child_id, field, update in normalized:
            if "value" in update:
                previous = child_summary(conn, require_case(conn, child_id, "series_child"))
                previous_value = previous.get(field, (previous.get("custom_values") or {}).get(field, ""))
                previous_format = cell_formats(conn, child_id).get(field, {})
                edited_format = None
                if "edits" in update:
                    try:
                        edited_format = remap_format_edits(str(previous_value or ""), update["value"], previous_format, update["edits"])
                    except (ValueError, UnicodeError) as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
                update_inline_value(conn, series_id, child_id, field, update["value"])
                if "format" not in update:
                    saved = child_summary(conn, require_case(conn, child_id, "series_child"))
                    saved_value = saved.get(field, (saved.get("custom_values") or {}).get(field, ""))
                    mapped = remap_text_format(update["value"], str(saved_value or ""), edited_format) if edited_format is not None else remap_text_format(str(previous_value or ""), str(saved_value or ""), previous_format)
                    replace_cell_format(conn, series_id, child_id, field, mapped)
            if "format" in update:
                replace_cell_format(conn, series_id, child_id, field, update["format"])

    # Process-local bounded undo journals: no migration, background timer or business-data cache file.
    table_journals: Any = OrderedDict()

    def table_scope(conn: Any, series_id: int, ids: List[int], include_profile: bool) -> Dict[str, Any]:
        marks = ",".join("?" for _ in ids)
        result: Dict[str, Any] = {"cases": [_row(row) for row in conn.execute(
            f"SELECT * FROM case_manager_cases WHERE parent_series_id=? AND id IN ({marks}) ORDER BY id", [series_id, *ids]).fetchall()] if ids else [], "tables": {}}
        for table, owner in (("case_manager_parties", "case_id"), ("case_manager_case_numbers", "case_id"), ("case_manager_series_cell_values", "child_case_id"), ("case_manager_series_cell_formats", "child_case_id")):
            result["tables"][table] = [_row(row) for row in conn.execute(f"SELECT * FROM {table} WHERE {owner} IN ({marks}) ORDER BY id", ids).fetchall()] if ids else []
        result["profile"] = _row(conn.execute("SELECT series_case_id,table_columns_json,table_settings_json FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone()) if include_profile else None
        return result

    def table_scope_hash(scope: Dict[str, Any]) -> str:
        def canonical(value: Any) -> Any:
            if isinstance(value, dict):
                return {key: canonical(item) for key, item in value.items() if key not in {"created_at", "updated_at"}}
            if isinstance(value, list):
                return [canonical(item) for item in value]
            return value
        return hashlib.sha256(_json(canonical(scope)).encode("utf-8")).hexdigest()

    def restore_table_scope(conn: Any, series_id: int, scope: Dict[str, Any], created_ids: List[int]) -> None:
        ids = [item["id"] for item in scope["cases"]]
        for row in scope["cases"]:
            names = [name for name in row if name not in {"id", "parent_series_id", "case_kind"}]
            conn.execute(f"UPDATE case_manager_cases SET {','.join(name+'=?' for name in names)} WHERE id=? AND parent_series_id=?", [*[row[name] for name in names], row["id"], series_id])
        for child_id in created_ids:
            if child_id not in ids:
                conn.execute("UPDATE case_manager_cases SET source_status='deleted',pre_delete_status='active',deleted_at=?,updated_at=? WHERE id=? AND parent_series_id=?", (_now(), _now(), child_id, series_id))
        for table, owner in (("case_manager_parties", "case_id"), ("case_manager_case_numbers", "case_id"), ("case_manager_series_cell_values", "child_case_id"), ("case_manager_series_cell_formats", "child_case_id")):
            if not ids:
                continue
            marks = ",".join("?" for _ in ids)
            saved = scope["tables"][table]
            saved_ids = {row["id"] for row in saved}
            current_ids = [row[0] for row in conn.execute(f"SELECT id FROM {table} WHERE {owner} IN ({marks})", ids).fetchall()]
            for row_id in current_ids:
                if row_id not in saved_ids:
                    conn.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
            for row in saved:
                names = list(row)
                changes = ','.join(name+'=excluded.'+name for name in names if name != 'id')
                conn.execute(f"INSERT INTO {table} ({','.join(names)}) VALUES ({','.join('?' for _ in names)}) ON CONFLICT(id) DO UPDATE SET {changes}", [row[name] for name in names])
        if scope.get("profile"):
            row = scope["profile"]
            names = [name for name in row if name != "series_case_id"]
            conn.execute(f"UPDATE case_manager_series_profiles SET {','.join(name+'=?' for name in names)} WHERE series_case_id=?", [*[row[name] for name in names], series_id])

    def remember_table_operation(series_id, before, after, affected, created_ids, include_profile):
        encoded_before, encoded_after = _json(before), _json(after)
        size = len(encoded_before.encode("utf-8")) + len(encoded_after.encode("utf-8"))
        if size > 4_000_000:
            raise HTTPException(status_code=400, detail="本次操作涉及的数据过多，无法完整撤销，请缩小区域")
        token = uuid.uuid4().hex
        now = time.monotonic()
        for old_token in list(table_journals):
            if now - table_journals[old_token]["time"] > 1800:
                del table_journals[old_token]
        while table_journals and (len(table_journals) >= 16 or sum(item["size"] for item in table_journals.values()) + size > 12_000_000):
            table_journals.popitem(last=False)
        table_journals[token] = {"series_id": series_id, "before": encoded_before, "after": encoded_after, "ids": affected, "created": created_ids, "profile": include_profile, "expected": table_scope_hash(after), "applied": True, "size": size, "time": now}
        return token

    @app.post("/api/case-manager/series/{series_id}/table/paste")
    async def paste_series_table(series_id: int, request: Request):
        body = await request.json()
        if not isinstance(body, dict) or len(_json(body).encode("utf-8")) > 4_000_000:
            raise HTTPException(status_code=400, detail="粘贴内容无效或过大")
        matrix, row_ids, keys = body.get("matrix"), body.get("row_ids"), body.get("keys")
        if not isinstance(matrix, list) or not matrix or not all(isinstance(row, list) and row for row in matrix):
            raise HTTPException(status_code=400, detail="粘贴区域无效")
        width = len(matrix[0])
        if any(len(row) != width for row in matrix) or len(matrix) * width > 10000 or any(not isinstance(value, str) or len(value) > 50000 for row in matrix for value in row):
            raise HTTPException(status_code=400, detail="请粘贴不超过 10000 格的矩形文本区域")
        if not isinstance(row_ids, list) or any(type(value) is not int or value <= 0 for value in row_ids) or len(set(row_ids)) != len(row_ids) or not isinstance(keys, list) or any(not isinstance(key, str) for key in keys) or len(set(keys)) != len(keys):
            raise HTTPException(status_code=400, detail="目标行列标识无效")
        r, c = body.get("row"), body.get("column")
        if type(r) is not int or type(c) is not int or not 0 <= r <= len(row_ids) or not 0 <= c <= len(keys):
            raise HTTPException(status_code=400, detail="粘贴位置无效")
        needed_rows, needed_columns = max(0, r + len(matrix) - len(row_ids)), max(0, c + width - len(keys))
        if needed_rows > 100 or needed_columns > 50:
            raise HTTPException(status_code=400, detail="单次最多新增 100 行、50 列，请分批粘贴")
        cut = body.get("cut") or []
        if not isinstance(cut, list) or len(cut) > 10000 or any(not isinstance(cell, dict) or type(cell.get("childId")) is not int or not isinstance(cell.get("field"), str) or not isinstance(cell.get("value"), str) for cell in cut):
            raise HTTPException(status_code=400, detail="剪切源无效")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            series = require_case(conn, series_id, "series")
            profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
            columns = _profile_columns(profile)
            if any(key not in {column["key"] for column in columns} for key in keys):
                raise HTTPException(status_code=409, detail="目标列已变化，请刷新后重试")
            affected = list(dict.fromkeys([*row_ids[r:r+len(matrix)], *[cell["childId"] for cell in cut]]))
            for child_id in set(affected):
                child = require_case(conn, child_id, "series_child")
                if child.get("parent_series_id") != series_id or child.get("source_status") == "deleted":
                    raise HTTPException(status_code=409, detail="目标或剪切源子案已变化")
            if len(affected) > 500:
                raise HTTPException(status_code=400, detail="每次请操作不超过 500 个子案")
            before = table_scope(conn, series_id, affected, bool(needed_columns))
            created_ids = []
            for offset in range(needed_rows):
                code = uuid.uuid4().hex[:10]
                child_id = create_child_record(conn, series, {"series_code": code, "display_name": "粘贴子案 " + code})
                created_ids.append(child_id)
                row_ids.append(child_id)
            if needed_columns:
                additions = [{"key": "custom_" + uuid.uuid4().hex, "label": f"粘贴列 {i+1}", "source": "custom", "field_type": "text", "width": 160} for i in range(needed_columns)]
                columns = _sanitize_columns([*columns, *additions])
                keys.extend(column["key"] for column in additions)
                conn.execute("UPDATE case_manager_series_profiles SET table_columns_json=?,updated_at=? WHERE series_case_id=?", (_json(columns), _now(), series_id))
            updates = []
            formats = body.get("formats")
            if formats is not None and (not isinstance(formats, list) or len(formats) != len(matrix) or any(not isinstance(row, list) or len(row) != width for row in formats)):
                raise HTTPException(status_code=400, detail="粘贴格式区域不匹配")
            for y, row in enumerate(matrix):
                for x, value in enumerate(row):
                    update = {"childId": row_ids[r+y], "field": keys[c+x], "value": value}
                    if formats is not None:
                        update["format"] = formats[y][x]
                    updates.append(update)
            targets = {(cell["childId"], cell["field"]) for cell in updates}
            for source in cut:
                child = child_summary(conn, require_case(conn, source["childId"], "series_child"))
                value = child.get(source["field"], (child.get("custom_values") or {}).get(source["field"], ""))
                if str(value or "") != source["value"] or ("expectedFormat" in source and cell_formats(conn, source["childId"]).get(source["field"], {}) != source["expectedFormat"]):
                    raise HTTPException(status_code=409, detail="剪切源内容或格式已变化，请重新剪切")
                if (source["childId"], source["field"]) not in targets:
                    updates.append({**source, "value": "", "format": {}, "expectedValue": source["value"]})
            apply_table_updates(conn, series_id, updates)
            affected.extend(created_ids)
            after = table_scope(conn, series_id, affected, bool(needed_columns))
            token = remember_table_operation(series_id, before, after, affected, created_ids, bool(needed_columns))
            conn.commit()
        return {"ok": True, "undo_token": token, "created_ids": created_ids}

    @app.post("/api/case-manager/series/{series_id}/table/delete")
    async def delete_series_table_region(series_id: int, request: Request):
        body = await request.json()
        if not isinstance(body, dict) or len(_json(body).encode("utf-8")) > 100_000:
            raise HTTPException(status_code=400, detail="删除范围无效")
        axis = body.get("axis")
        ids, keys = body.get("ids", []), body.get("keys", [])
        if axis not in {"row", "column"} or not isinstance(ids, list) or not isinstance(keys, list):
            raise HTTPException(status_code=400, detail="删除范围无效")
        if axis == "row" and (not 1 <= len(ids) <= 500 or any(type(value) is not int for value in ids)):
            raise HTTPException(status_code=400, detail="请选择 1 至 500 行")
        if axis == "column" and (not 1 <= len(keys) <= 50 or any(not isinstance(key, str) for key in keys)):
            raise HTTPException(status_code=400, detail="请选择 1 至 50 列")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            require_case(conn, series_id, "series")
            profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
            columns = _profile_columns(profile)
            affected = list(dict.fromkeys(ids)) if axis == "row" else [row[0] for row in conn.execute("SELECT id FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' ORDER BY id", (series_id,)).fetchall()]
            if len(affected) > 500:
                raise HTTPException(status_code=400, detail="完整撤销每次支持不超过 500 个子案的系列")
            for child_id in affected:
                child = require_case(conn, child_id, "series_child")
                if child.get("parent_series_id") != series_id or (axis == "row" and child.get("source_status") == "deleted"):
                    raise HTTPException(status_code=409, detail="子案不属于当前系列或已删除")
            before = table_scope(conn, series_id, affected, axis == "column")
            if axis == "row":
                for child_id in affected:
                    conn.execute("UPDATE case_manager_cases SET pre_delete_status=source_status,source_status='deleted',deleted_at=?,updated_at=? WHERE id=?", (_now(), _now(), child_id))
            else:
                valid = {column["key"] for column in columns}
                if any(key not in valid for key in keys):
                    raise HTTPException(status_code=409, detail="目标列已变化，请刷新后重试")
                next_columns = [column for column in columns if column["key"] not in keys]
                if not next_columns or not any(not column.get("hidden") for column in next_columns):
                    raise HTTPException(status_code=400, detail="主表至少保留一列显示")
                conn.execute("UPDATE case_manager_series_profiles SET table_columns_json=?,updated_at=? WHERE series_case_id=?", (_json(next_columns), _now(), series_id))
                for key in keys:
                    if key.startswith("custom_"):
                        conn.execute("DELETE FROM case_manager_series_cell_values WHERE series_case_id=? AND column_key=?", (series_id, key))
                        conn.execute("DELETE FROM case_manager_series_cell_formats WHERE series_case_id=? AND column_key=?", (series_id, key))
            after = table_scope(conn, series_id, affected, axis == "column")
            token = remember_table_operation(series_id, before, after, affected, [], axis == "column")
            audit(conn, series_id, "updated", "删除系列主表行" if axis == "row" else "删除系列主表列")
            conn.commit()
        return {"ok": True, "undo_token": token}

    @app.post("/api/case-manager/series/{series_id}/table/paste-replay")
    async def replay_series_paste(series_id: int, request: Request):
        body = await request.json()
        if not isinstance(body, dict) or body.get("direction") not in {"undo", "redo"}:
            raise HTTPException(status_code=400, detail="撤销参数无效")
        entry = table_journals.get(str(body.get("token")))
        if not entry or entry["series_id"] != series_id or time.monotonic() - entry["time"] > 1800:
            raise HTTPException(status_code=409, detail="此表格操作的撤销记录已过期，请使用现有数据核对，不会自动覆盖")
        undo = body["direction"] == "undo"
        if undo != entry["applied"]:
            raise HTTPException(status_code=409, detail="撤销状态已变化")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            require_case(conn, series_id, "series")
            current = table_scope(conn, series_id, entry["ids"], entry["profile"])
            if table_scope_hash(current) != entry["expected"]:
                raise HTTPException(status_code=409, detail="相关子案已发生后续修改，无法覆盖，请先核对")
            restore_table_scope(conn, series_id, json.loads(entry["before"] if undo else entry["after"]), entry["created"])
            audit(conn, series_id, "updated", "撤销表格操作" if undo else "重做表格操作")
            expected = table_scope_hash(table_scope(conn, series_id, entry["ids"], entry["profile"]))
            conn.commit()
        entry["expected"], entry["applied"], entry["time"] = expected, not undo, time.monotonic()
        return {"ok": True}

    @app.post("/api/case-manager/series/{series_id}/cells/batch")
    async def update_series_cells(series_id: int, request: Request):
        body = await request.json()
        if not isinstance(body, dict) or len(_json(body).encode("utf-8")) > 4_000_000:
            raise HTTPException(status_code=400, detail="表格请求无效或过大，请分批操作")
        updates = body.get("updates")
        if not isinstance(updates, list) or not 1 <= len(updates) <= 10000:
            raise HTTPException(status_code=400, detail="每批需要 1 至 10000 个单元格")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            apply_table_updates(conn, series_id, updates)
            conn.commit()
        return {"ok": True, "count": len(updates)}

    @app.patch("/api/case-manager/series/{series_id}/children/{child_id}/cell")
    async def update_child_cell(series_id: int, child_id: int, request: Request):
        body = await request.json()
        field = _text(body.get("field"))
        if not field:
            raise HTTPException(status_code=400, detail="缺少要修改的列")
        with get_db() as conn:
            existing_format = cell_formats(conn, child_id).get(field) or {}
            previous = child_summary(conn, require_case(conn, child_id, "series_child"))
            previous_value = previous.get(field, (previous.get("custom_values") or {}).get(field, ""))
            if "expected_value" in body and str(previous_value or "") != body["expected_value"]:
                raise HTTPException(status_code=409, detail="单元格已变化，输入尚未保存，请刷新核对后重试")
            update_inline_value(conn, series_id, child_id, field, body.get("value"))
            conn.execute("DELETE FROM case_manager_series_cell_formats WHERE child_case_id=? AND column_key=?", (child_id, field))
            preserved_format = {
                key: existing_format[key]
                for key, allowed in (
                    ("align", CELL_ALIGNMENTS),
                    ("vertical_align", CELL_VERTICAL_ALIGNMENTS),
                    ("cell_background", CELL_BACKGROUNDS),
                )
                if existing_format.get(key) in allowed
            }
            if body.get("preserve_format"):
                saved = child_summary(conn, require_case(conn, child_id, "series_child"))
                saved_value = saved.get(field, (saved.get("custom_values") or {}).get(field, ""))
                preserved_format = remap_text_format(str(previous_value or ""), str(saved_value or ""), existing_format)
            if preserved_format:
                replace_cell_format(conn, series_id, child_id, field, preserved_format)
            conn.commit()
            return child_summary(conn, require_case(conn, child_id, "series_child"))

    @app.patch("/api/case-manager/series/{series_id}/children/{child_id}/cell-format")
    async def update_child_cell_format(series_id: int, child_id: int, request: Request):
        body = await request.json()
        field = _text(body.get("field"))
        if not field:
            raise HTTPException(status_code=400, detail="缺少要设置格式的列")
        with get_db() as conn:
            child = require_case(conn, child_id, "series_child")
            if int(child.get("parent_series_id") or 0) != series_id:
                raise HTTPException(status_code=404, detail="子案件不属于该系列")
            profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
            if field not in {item["key"] for item in _profile_columns(profile)}:
                raise HTTPException(status_code=400, detail="该列不存在或已被删除")
            normalized = replace_cell_format(conn, series_id, child_id, field, body.get("format"))
            audit(conn, child_id, "updated", f"表格单元格格式：{series_column_label(profile, field)}")
            conn.commit()
            return {"field": field, "format": normalized}

    @app.delete("/api/case-manager/series/{series_id}/children/{child_id}")
    def delete_child(series_id: int, child_id: int):
        stamp = _now()
        with get_db() as conn:
            child = require_case(conn, child_id, "series_child")
            if int(child.get("parent_series_id") or 0) != series_id:
                raise HTTPException(status_code=404, detail="子案件不属于该系列")
            if child.get("source_status") != "deleted":
                conn.execute(
                    "UPDATE case_manager_cases SET pre_delete_status=?,source_status='deleted',pinned=0,deleted_at=?,updated_at=? WHERE id=?",
                    (_text(child.get("source_status")) or "active", stamp, stamp, child_id),
                )
            audit(conn, child_id, "deleted", "从系列主表删除子案并移入垃圾站")
            audit(conn, series_id, "updated", f"删除子案 {_text(child.get('series_display_name'))}")
            conn.commit()
        sync_lifecycle_calendar([child_id], "delete")
        return {"ok": True}

    @app.put("/api/case-manager/series/{series_id}/columns")
    async def update_series_columns(series_id: int, request: Request):
        body = await request.json()
        if not isinstance(body, dict) or len(_json(body).encode("utf-8")) > 2_000_000:
            raise HTTPException(status_code=400, detail="列设置无效或过大")
        columns = _sanitize_columns(body.get("columns") or [])
        deleted_keys = {_text(value) for value in body.get("deleted_keys") or [] if _text(value)}
        with get_db() as conn:
            require_case(conn, series_id, "series")
            current_profile = _row(conn.execute("SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)).fetchone())
            incoming = body.get("settings") if isinstance(body.get("settings"), dict) else {}
            settings = _profile_settings({"table_settings_json": _json({**_profile_settings(current_profile), **incoming})})
            conn.execute(
                "UPDATE case_manager_series_profiles SET table_columns_json=?,table_settings_json=?,updated_at=? WHERE series_case_id=?",
                (_json(columns), _json(settings), _now(), series_id),
            )
            if deleted_keys:
                marks = ",".join("?" for _ in deleted_keys)
                conn.execute(
                    f"DELETE FROM case_manager_series_cell_values WHERE series_case_id=? AND column_key IN ({marks})",
                    [series_id, *sorted(deleted_keys)],
                )
                conn.execute(
                    f"DELETE FROM case_manager_series_cell_formats WHERE series_case_id=? AND column_key IN ({marks})",
                    [series_id, *sorted(deleted_keys)],
                )
            audit(conn, series_id, "updated", "调整系列子案主表列", changes=[{"columns": columns, "deleted_keys": sorted(deleted_keys)}])
            conn.commit()
        return {"items": columns, "settings": settings}

    @app.put("/api/case-manager/series/{series_id}/detail-field-mappings")
    async def update_detail_field_mappings(series_id: int, request: Request):
        body = await request.json()
        mappings = _profile_detail_field_mappings({"detail_field_mappings_json": _json(body.get("mappings") or [])})
        with get_db() as conn:
            require_case(conn, series_id, "series")
            profile = _row(conn.execute(
                "SELECT * FROM case_manager_series_profiles WHERE series_case_id=?", (series_id,)
            ).fetchone())
            column_keys = {item["key"] for item in _profile_columns(profile)} | BUILTIN_COLUMN_KEYS
            mappings = [item for item in mappings if item["source_key"] in column_keys]
            conn.execute(
                "UPDATE case_manager_series_profiles SET detail_field_mappings_json=?,updated_at=? WHERE series_case_id=?",
                (_json(mappings), _now(), series_id),
            )
            audit(conn, series_id, "updated", "调整子案详情字段映射", changes=[{"detail_field_mappings": mappings}])
            conn.commit()
        return {"mappings": mappings}

    register_series_bulk_routes(
        app, get_db, audit=audit, sync_lifecycle_calendar=sync_lifecycle_calendar,
    )

    @app.post("/api/case-manager/series/{series_id}/archive")
    async def archive_series(series_id: int, request: Request):
        body = await request.json()
        force = bool(body.get("force"))
        stamp = _now()
        with get_db() as conn:
            require_case(conn, series_id, "series")
            active = int(conn.execute("SELECT count(*) FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' AND source_status='active'", (series_id,)).fetchone()[0])
            if active and not force:
                raise HTTPException(status_code=409, detail=f"仍有 {active} 个在办子案；请逐案结案或确认强制归档")
            batch_id = uuid.uuid4().hex
            calendar_ids = [series_id]
            if force:
                calendar_ids.extend(int(row[0]) for row in conn.execute(
                    "SELECT id FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' AND source_status='active'", (series_id,)
                ).fetchall())
                conn.execute("UPDATE case_manager_cases SET source_status='archived',archived_at=?,deleted_at='',updated_at=? WHERE parent_series_id=? AND case_kind='series_child' AND source_status='active'", (stamp, stamp, series_id))
            conn.execute("UPDATE case_manager_cases SET source_status='archived',archived_at=?,deleted_at='',pinned=0,updated_at=? WHERE id=?", (stamp, stamp, series_id))
            audit(conn, series_id, "archived", "强制全部结案并归档" if force else "归档系列案件", batch_id=batch_id)
            conn.commit()
        await run_in_threadpool(sync_lifecycle_calendar, calendar_ids, "archive")
        return {"ok": True, "batch_id": batch_id}

    @app.post("/api/case-manager/series/{series_id}/restore")
    def restore_series(series_id: int):
        with get_db() as conn:
            require_case(conn, series_id, "series")
            conn.execute("UPDATE case_manager_cases SET source_status='active',archived_at='',deleted_at='',updated_at=? WHERE id=?", (_now(), series_id))
            audit(conn, series_id, "restored", "恢复系列案件；子案状态保持不变")
            conn.commit()
        sync_lifecycle_calendar([series_id], "restore")
        return {"ok": True}

    @app.delete("/api/case-manager/series/{series_id}")
    def delete_series(series_id: int):
        stamp = _now()
        with get_db() as conn:
            require_case(conn, series_id, "series")
            rows = conn.execute("SELECT id,source_status FROM case_manager_cases WHERE (id=? OR parent_series_id=?) AND source_status<>'deleted'", (series_id, series_id)).fetchall()
            for row in rows:
                conn.execute("UPDATE case_manager_cases SET pre_delete_status=?,source_status='deleted',deleted_at=?,archived_at='',updated_at=? WHERE id=?", (_text(row["source_status"]) or "active", stamp, stamp, row["id"]))
            audit(conn, series_id, "deleted", "系列案件及全部子案移入垃圾站")
            conn.commit()
        sync_lifecycle_calendar([int(row["id"]) for row in rows], "delete")
        return {"ok": True}

    @app.get("/api/case-manager/series/{series_id}/daily-reminders")
    def daily_reminders(series_id: int, date: str = "", item_type: str = ""):
        with get_db() as conn:
            require_case(conn, series_id, "series")
            items = series_reminder_rows(conn, series_id)
        groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        fields = ("item_type", "id", "case_id", "label", "due_at", "detail", "series_code", "series_display_name")
        for item in items:
            day = item["due_at"][:10]
            kind = item["item_type"]
            if not day or item["completed"] or (date and day != date[:10]) or (item_type and kind != item_type):
                continue
            groups.setdefault((day, kind), []).append({field: item[field] for field in fields})
        return {"groups": [{"date": key[0], "item_type": key[1], "count": len(values), "items": values} for key, values in sorted(groups.items())]}

    @app.post("/api/case-manager/series-create/import-preview")
    async def preview_initial_series_import(file: UploadFile = File(...)):
        try:
            data = await file.read()
            parsed = parse_series_workbook(data, initial=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"无法读取Excel：{exc}") from exc
        preview_id = uuid.uuid4().hex
        import_previews[preview_id] = {"series_id": 0, "parsed": parsed, "created_at": _now()}
        return {
            "preview_id": preview_id,
            "mode": "smart_table",
            "sheet": parsed.get("sheet"),
            "header_row": parsed.get("header_row"),
            "counts": {"children": len(parsed.get("generic_rows") or []), "columns": len(parsed.get("columns") or [])},
            "series_codes": [row["series_code"] for row in parsed.get("generic_rows") or []],
            "columns": [{key: value for key, value in column.items() if key != "excel_index"} for column in parsed.get("columns") or []],
            "samples": (parsed.get("generic_rows") or [])[:8],
            "errors": parsed["errors"],
        }

    @app.post("/api/case-manager/series/{series_id}/import-preview")
    async def preview_series_import(series_id: int, file: UploadFile = File(...)):
        with get_db() as conn:
            require_case(conn, series_id, "series")
            existing_child_count = int(conn.execute(
                """SELECT count(*) FROM case_manager_cases
                   WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted'""",
                (series_id,),
            ).fetchone()[0])
        try:
            data = await file.read()
            parsed = parse_series_workbook(data, initial=False)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"无法读取Excel：{exc}") from exc
        diff = None
        if parsed.get("generic"):
            if existing_child_count and not parsed.get("has_stable_key"):
                parsed.setdefault("errors", []).append({
                    "sheet": parsed.get("sheet", ""), "row": parsed.get("header_row", 1),
                    "message": "当前系列已有子案，必须保留“编号/序号/子案编号”列，系统才能安全识别修改、删除和回退对象",
                })
            elif existing_child_count and parsed.get("missing_stable_key_rows"):
                missing_rows = "、".join(str(row) for row in parsed["missing_stable_key_rows"][:20])
                suffix = "等" if len(parsed["missing_stable_key_rows"]) > 20 else ""
                parsed.setdefault("errors", []).append({
                    "sheet": parsed.get("sheet", ""), "row": 0,
                    "message": f"第 {missing_rows} 行缺少编号，无法安全判断是新增还是修改{suffix}；请补齐编号后再导入",
                })
            with get_db() as conn:
                diff = generic_import_diff(conn, series_id, parsed)
        preview_id = uuid.uuid4().hex
        import_previews[preview_id] = {"series_id": series_id, "parsed": parsed, "created_at": _now()}
        if parsed.get("generic"):
            return {
                "preview_id": preview_id,
                "mode": "smart_table",
                "sheet": parsed.get("sheet"),
                "header_row": parsed.get("header_row"),
                "counts": {"children": len(parsed.get("generic_rows") or []), "columns": len(parsed.get("columns") or [])},
                "columns": [{key: value for key, value in column.items() if key != "excel_index"} for column in parsed.get("columns") or []],
                "samples": (parsed.get("generic_rows") or [])[:5],
                "errors": parsed["errors"],
                "diff": diff,
                "has_stable_key": bool(parsed.get("has_stable_key")),
                "missing_stable_key_rows": parsed.get("missing_stable_key_rows") or [],
            }
        return {"preview_id": preview_id, "mode": "standard_workbook", "counts": {key: len(parsed[key]) for key in ("children", "parties", "case_numbers", "claims", "milestones")}, "errors": parsed["errors"]}

    @app.post("/api/case-manager/series/{series_id}/import-commit")
    async def commit_series_import(series_id: int, request: Request):
        body = await request.json()
        preview_token = _text(body.get("preview_id"))
        preview = import_previews.get(preview_token)
        if not preview or int(preview["series_id"]) != series_id:
            raise HTTPException(status_code=404, detail="导入预览已失效，请重新上传")
        parsed = preview["parsed"]
        if parsed["errors"]:
            raise HTTPException(status_code=400, detail="导入文件仍有错误，未写入任何数据")
        if parsed.get("generic"):
            batch_id = uuid.uuid4().hex
            columns = _sanitize_columns(parsed.get("columns") or [])
            with get_db() as conn:
                series = require_case(conn, series_id, "series")
                diff = generic_import_diff(conn, series_id, parsed)
                history_id = create_series_history(
                    conn, series_id, "excel_import",
                    {**(diff.get("summary") or {}), "batch_id": batch_id},
                )
                conn.execute(
                    "UPDATE case_manager_series_profiles SET table_columns_json=?,updated_at=? WHERE series_case_id=?",
                    (_json(columns), _now(), series_id),
                )
                incoming_codes = {
                    _text(row.get("series_code")) for row in parsed.get("generic_rows") or []
                    if _text(row.get("series_code"))
                }
                existing_children = [_row(row) for row in conn.execute(
                    """SELECT id,series_code,source_status FROM case_manager_cases
                       WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted'""",
                    (series_id,),
                ).fetchall()]
                if parsed.get("has_stable_key"):
                    for child in existing_children:
                        if _text(child.get("series_code")) in incoming_codes:
                            continue
                        stamp = _now()
                        conn.execute(
                            """UPDATE case_manager_cases SET pre_delete_status=COALESCE(NULLIF(pre_delete_status,''),source_status),
                               source_status='deleted',deleted_at=?,updated_at=? WHERE id=?""",
                            (stamp, stamp, child["id"]),
                        )
                        audit(conn, int(child["id"]), "deleted", f"Excel导入中因行缺失移入垃圾站：编号 {_text(child.get('series_code'))}", batch_id=batch_id)
                for index, row in enumerate(parsed.get("generic_rows") or []):
                    child_body = generic_row_to_child(row, columns, index)
                    existing = conn.execute(
                        """SELECT id,source_status FROM case_manager_cases
                           WHERE parent_series_id=? AND case_kind='series_child' AND series_code=?
                           ORDER BY CASE WHEN source_status='deleted' THEN 1 ELSE 0 END,id DESC LIMIT 1""",
                        (series_id, child_body["series_code"]),
                    ).fetchone()
                    if existing:
                        update_child_record(conn, int(existing["id"]), child_body)
                        conn.execute(
                            "UPDATE case_manager_cases SET source_status='active',deleted_at='',pre_delete_status='',series_order=? WHERE id=?",
                            (index, existing["id"]),
                        )
                    else:
                        create_child_record(conn, series, child_body, index)
                audit(conn, series_id, "imported", f"智能表格导入 {len(parsed.get('generic_rows') or [])} 个子案、{len(columns)} 列；新增 {diff['summary']['added']}、修改 {diff['summary']['updated']}、移入垃圾站 {diff['summary']['deleted']}", batch_id=batch_id)
                conn.execute(
                    "INSERT INTO case_manager_series_batches(batch_id,series_case_id,operation,summary_json,created_at) VALUES (?,?,?,?,?)",
                    (batch_id, series_id, "smart_excel_import", _json({"children": len(parsed.get("generic_rows") or []), "columns": len(columns), **diff["summary"], "history_id": history_id}), _now()),
                )
                conn.commit()
            import_previews.pop(preview_token, None)
            return {"ok": True, "batch_id": batch_id, "history_id": history_id, "children": len(parsed.get("generic_rows") or []), "columns": len(columns), "diff": diff}
        by_code: Dict[str, Dict[str, Any]] = {}
        for item in parsed["children"]:
            code = _text(item["子案编号"])
            by_code[code] = {
                "series_code": code, "display_name": _text(item["子案名称"]), "case_type": _text(item["案件类型"]),
                "current_stage": _text(item["当前阶段"]), "facts_mode": _text(item["案情模式"]), "facts_difference": _text(item["案情差异"]),
                "contract_mode": _text(item["合同模式"]), "contract_difference": _text(item["合同差异"]), "other_differences": _text(item["其他差异"]),
                "case_focus": _text(item["侧重点"]), "memo": _text(item["备忘"]), "parties": [], "case_numbers": [], "claims": [], "milestones": [],
            }
        for item in parsed["parties"]:
            target = by_code.get(_text(item["子案编号"]))
            if target is not None:
                target["parties"].append({"party_group": "client" if _text(item["类别"]) in {"委托人", "client"} else "other", "role": _text(item["诉讼地位"]), "name": _text(item["名称"]), "credit_code": _text(item["统一社会信用代码"])})
        for item in parsed["case_numbers"]:
            target = by_code.get(_text(item["子案编号"]))
            if target is not None:
                target["case_numbers"].append({"number_type": _text(item["性质"]), "case_no": _text(item["案号"]), "court": _text(item["受理机构"]), "handler_contact": _text(item["承办人联系方式"]), "first_filing_at": _text(item["一审立案时间"]), "first_judgment_served_at": _text(item["一审判决送达时间"]), "second_filing_at": _text(item["二审立案时间"]), "second_judgment_effective_at": _text(item["二审判决生效时间"])})
        for item in parsed["claims"]:
            target = by_code.get(_text(item["子案编号"]))
            if target is not None:
                target["claims"].append({"parent_claim_ref": _text(item["共同请求编号"]), "claim_mode": _text(item["处理方式"]), "claim_code": _text(item["请求编号"]), "claim_text": _text(item["请求内容"]), "amount_text": _text(item["金额"]), "currency": _text(item["币种"]), "calculation_basis": _text(item["计算口径"]), "legal_basis": _text(item["依据"]), "notes": _text(item["备注"])})
        for item in parsed["milestones"]:
            target = by_code.get(_text(item["子案编号"]))
            if target is not None:
                target["milestones"].append({"milestone_type": _text(item["节点类型"]), "title": _text(item["标题"]), "milestone_status": _text(item["状态"]), "happened_at": _text(item["时间"]), "notes": _text(item["备注"])})
        batch_id = uuid.uuid4().hex
        with get_db() as conn:
            series = require_case(conn, series_id, "series")
            current_children = [_row(row) for row in conn.execute(
                """SELECT id,series_code,source_status FROM case_manager_cases
                   WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted'""",
                (series_id,),
            ).fetchall()]
            current_codes = {_text(item.get("series_code")) for item in current_children}
            incoming_codes = set(by_code)
            import_summary = {
                "added": len(incoming_codes - current_codes),
                "updated": len(incoming_codes & current_codes),
                "deleted": len(current_codes - incoming_codes),
                "unchanged": 0,
                "before": len(current_codes),
                "after": len(incoming_codes),
                "batch_id": batch_id,
            }
            history_id = create_series_history(conn, series_id, "excel_import", import_summary)
            imported_series = parsed.get("series") or {}
            if imported_series:
                stamp = _now()
                conn.execute("UPDATE case_manager_cases SET case_type=COALESCE(NULLIF(?,''),case_type),updated_at=? WHERE id=?", (_text(imported_series.get("case_type")), stamp, series_id))
                conn.execute(
                    """UPDATE case_manager_series_profiles SET common_facts=?,common_contract_terms=?,series_memo=?,updated_at=?
                       WHERE series_case_id=?""",
                    (_text(imported_series.get("common_facts")), _text(imported_series.get("common_contract_terms")),
                     _text(imported_series.get("series_memo")), stamp, series_id),
                )
            common_claims = []
            for item in parsed["claims"]:
                if _text(item["子案编号"]):
                    continue
                common_claims.append({"claim_code": _text(item["请求编号"]), "claim_text": _text(item["请求内容"]),
                    "amount_text": _text(item["金额"]), "currency": _text(item["币种"]),
                    "calculation_basis": _text(item["计算口径"]), "legal_basis": _text(item["依据"]), "notes": _text(item["备注"])})
            if common_claims:
                replace_claims(conn, series_id, common_claims, parent_kind=True)
            common_rows = [_row(r) for r in conn.execute(
                "SELECT id,claim_code FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (series_id,)
            ).fetchall()]
            common_by_code = {_text(item.get("claim_code")): int(item["id"]) for item in common_rows}
            common_ids = {int(item["id"]) for item in common_rows}
            for child in by_code.values():
                for claim in child["claims"]:
                    ref = _text(claim.pop("parent_claim_ref", ""))
                    if not ref:
                        claim["parent_claim_id"] = None
                    elif ref in common_by_code:
                        claim["parent_claim_id"] = common_by_code[ref]
                    elif ref.isdigit() and int(ref) in common_ids:
                        claim["parent_claim_id"] = int(ref)
                    else:
                        raise HTTPException(status_code=400, detail=f"共同请求编号“{ref}”不存在")
            for current in current_children:
                if _text(current.get("series_code")) in incoming_codes:
                    continue
                stamp = _now()
                conn.execute(
                    """UPDATE case_manager_cases SET pre_delete_status=COALESCE(NULLIF(pre_delete_status,''),source_status),
                       source_status='deleted',deleted_at=?,updated_at=? WHERE id=?""",
                    (stamp, stamp, current["id"]),
                )
                audit(conn, int(current["id"]), "deleted", f"Excel导入中因行缺失移入垃圾站：编号 {_text(current.get('series_code'))}", batch_id=batch_id)
            for index, child in enumerate(by_code.values()):
                existing = conn.execute(
                    """SELECT id,source_status FROM case_manager_cases
                       WHERE parent_series_id=? AND case_kind='series_child' AND series_code=?
                       ORDER BY CASE WHEN source_status='deleted' THEN 1 ELSE 0 END,id DESC LIMIT 1""",
                    (series_id, child["series_code"]),
                ).fetchone()
                if existing:
                    update_child_record(conn, int(existing["id"]), child)
                    conn.execute(
                        "UPDATE case_manager_cases SET source_status='active',deleted_at='',pre_delete_status='',series_order=? WHERE id=?",
                        (index, existing["id"]),
                    )
                else:
                    create_child_record(conn, series, child, index)
            audit(conn, series_id, "imported", f"Excel导入 {len(by_code)} 个子案；新增 {import_summary['added']}、修改 {import_summary['updated']}、移入垃圾站 {import_summary['deleted']}", batch_id=batch_id)
            conn.execute("INSERT INTO case_manager_series_batches(batch_id,series_case_id,operation,summary_json,created_at) VALUES (?,?,?,?,?)", (batch_id, series_id, "excel_import", _json({"children": len(by_code), **import_summary, "history_id": history_id}), _now()))
            conn.commit()
        import_previews.pop(preview_token, None)
        return {"ok": True, "batch_id": batch_id, "history_id": history_id, "children": len(by_code), "diff": {"summary": import_summary}}

    @app.get("/api/case-manager/series/{series_id}/history")
    def list_series_history(series_id: int):
        with get_db() as conn:
            require_case(conn, series_id, "series")
            rows = conn.execute(
                """SELECT history_id,operation,summary_json,created_at
                   FROM case_manager_series_history
                   WHERE series_case_id=? ORDER BY datetime(created_at) DESC,history_id DESC LIMIT ?""",
                (series_id, SERIES_HISTORY_LIMIT),
            ).fetchall()
        items = []
        for row in rows:
            try:
                summary = json.loads(row[2] or "{}")
            except (TypeError, ValueError, json.JSONDecodeError):
                summary = {}
            items.append({
                "history_id": int(row[0]), "operation": _text(row[1]),
                "summary": summary if isinstance(summary, dict) else {}, "created_at": row[3],
            })
        return {"items": items, "limit": SERIES_HISTORY_LIMIT}

    @app.post("/api/case-manager/series/{series_id}/history/{history_id}/restore")
    def restore_series_history(series_id: int, history_id: int):
        with get_db() as conn:
            require_case(conn, series_id, "series")
            row = conn.execute(
                """SELECT history_id,summary_json,snapshot_json FROM case_manager_series_history
                   WHERE history_id=? AND series_case_id=?""",
                (history_id, series_id),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="历史版本不存在或已超过保留期限")
            try:
                snapshot = json.loads(row[2] or "{}")
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                raise HTTPException(status_code=409, detail="历史版本数据已损坏，无法回退") from exc
            current_children = int(conn.execute(
                """SELECT count(*) FROM case_manager_cases
                   WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted'""",
                (series_id,),
            ).fetchone()[0])
            restore_history_id = create_series_history(
                conn, series_id, "history_restore",
                {"restored_history_id": int(history_id), "before_children": current_children},
            )
            restore_series_snapshot(conn, series_id, snapshot)
            batch_id = uuid.uuid4().hex
            audit(conn, series_id, "restored", f"回退到导入历史版本 #{history_id}", batch_id=batch_id)
            conn.commit()
            return {"ok": True, "history_id": restore_history_id, "restored_history_id": int(history_id)}

    @app.get("/api/case-manager/series/{series_id}/export")
    def export_series(series_id: int):
        with get_db() as conn:
            data = series_detail(conn, series_id, include_children=False)
            children = [child_detail(conn, int(r[0])) for r in conn.execute("SELECT id FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child' ORDER BY series_order,id", (series_id,)).fetchall()]
        output = render_series_workbook(data, children)
        filename = f"系列案件-{data['title']}.xlsx"
        return StreamingResponse(
            output,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
        )

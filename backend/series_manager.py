from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import io
import json
import re
import secrets
import uuid
import time
from collections import OrderedDict, defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

import openpyxl
from fastapi import File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter, range_boundaries
from starlette.concurrency import run_in_threadpool
from .case_calendar import TODO_RECURRENCE_OPTIONS
from .case_manager_values import parse_date, parse_datetime
from .case_number_display import (
    CASE_NUMBER_DISPLAY_SELECTION, read_case_number_display_selection, save_case_number_display_selection,
)
from .hearing_case_numbers import hearing_case_number_updates, sync_hearing_case_numbers
from .judicial_messages import judgment_reminder_status
from .series_intake import (
    INTAKE_FIELDS, INTAKE_FILE_LIMIT, INTAKE_NUMBER_LIMIT, INTAKE_TEXT_LIMIT,
    extract_series_intake_upload, intake_case_no, intake_matches, intake_target,
    intake_value, parse_series_intake,
)
from .series_table_editing import remap_text_format, remap_format_edits, sanitize_table_metadata, validate_table_value


SERIES_KINDS = {"ordinary", "series", "series_child"}
INHERIT_MODES = {"inherit", "supplement", "replace", "not_applicable"}
CLAIM_MODES = {"common", "inherit", "replace", "supplement", "exclude", "add"}
MILESTONE_STATUSES = {"planned", "completed", "cancelled"}
MILESTONE_TYPES = ["立案/受理", "送达", "开庭", "裁判", "执行", "回款", "结案", "自定义"]

DEFAULT_SERIES_COLUMNS = [
    {"key": "series_code", "label": "编号", "field_type": "text", "source": "builtin", "width": 92},
    {"key": "display_name", "label": "子案名称", "field_type": "text", "source": "builtin", "width": 210},
    {"key": "clients", "label": "委托人", "field_type": "lookup", "source": "clients", "width": 170},
    {"key": "opponents", "label": "对方当事人", "field_type": "lookup", "source": "opponents", "width": 190},
    {"key": "case_type", "label": "案由", "field_type": "lookup", "source": "case_types", "width": 170},
    {"key": "case_no", "label": "案号", "field_type": "text", "source": "builtin", "width": 165},
    {"key": "court", "label": "法院/仲裁委", "field_type": "lookup", "source": "courts", "width": 180},
    {"key": "current_stage", "label": "阶段", "field_type": "lookup", "source": "stages", "width": 120},
    {"key": "latest_milestone", "label": "最近节点", "field_type": "readonly", "source": "derived", "width": 135},
    {"key": "next_milestone", "label": "下一节点", "field_type": "readonly", "source": "derived", "width": 135},
    {"key": "claim_totals", "label": "请求金额", "field_type": "readonly", "source": "derived", "width": 135},
    {"key": "other_differences", "label": "差异", "field_type": "textarea", "source": "builtin", "width": 190},
    {"key": "case_focus", "label": "侧重点", "field_type": "textarea", "source": "builtin", "width": 180},
    {"key": "memo", "label": "备忘", "field_type": "textarea", "source": "builtin", "width": 180},
]

BUILTIN_COLUMN_KEYS = {item["key"] for item in DEFAULT_SERIES_COLUMNS} | {
    "court_contact", "party_contact", "facts_difference", "contract_difference", "source_status"
}
EDITABLE_CASE_FIELDS = {
    "series_code", "display_name", "case_type", "current_stage", "court_contact", "party_contact",
    "memo", "facts_difference", "contract_difference", "other_differences", "case_focus",
}

HEADER_ALIASES = {
    "series_code": {"编号", "序号", "子案编号", "案件编号", "序列号"},
    "display_name": {"子案名称", "案件名称", "名称", "项目名称"},
    "clients": {"委托人", "委托方", "客户", "我方", "申请人（我方）", "原告（我方）"},
    "opponents": {"对方", "对方当事人", "对方主体", "相对方"},
    "case_type": {"案件类型", "案由", "纠纷类型"},
    "case_no": {"案号", "案件案号", "法院案号", "仲裁案号"},
    "court": {"受理机构", "法院", "仲裁委", "法院/仲裁委", "审理机构"},
    "current_stage": {"当前阶段", "阶段", "案件阶段", "进度", "当前进度"},
    "other_differences": {"其他差异", "差异", "个案差异", "特殊情况"},
    "case_focus": {"侧重点", "案件侧重点", "重点", "处理重点"},
    "memo": {"备忘", "备注", "案件备忘", "说明"},
}

AMOUNT_HEADER_TOKENS = (
    "标的金额", "诉讼标的", "仲裁标的", "请求金额", "涉案金额", "争议金额", "合同金额",
    "合同价款", "欠款金额", "本金金额", "赔偿金额", "总金额", "合计金额", "金额", "价款",
)
DEFAULT_TABLE_SETTINGS = {"freeze_columns": 2, "freeze_rows": 0}
SERIES_ATTENTION_BUCKETS = ("overdue", "upcoming", "needs_review", "history")
SERIES_REMINDER_TABLES = {
    "todo": ("case_manager_todos", "remind_at", "todo_title", "notes"),
    "hearing": ("case_manager_hearings", "hearing_at", "reminder_type", "location"),
    "preservation": ("case_manager_preservations", "deadline_at", "preservation_type", "asset_content"),
    "appeal": ("case_manager_appeals", "deadline_at", "appeal_type", "case_no"),
}
SERIES_REMINDER_SCOPE = """COALESCE(c.source_status,'active')<>'deleted'
    AND (c.id=? OR (c.parent_series_id=? AND c.case_kind='series_child'))"""
BULK_CASE_FIELDS = {
    "current_stage": "当前阶段", "court_contact": "审理机构联系", "party_contact": "当事人联系",
    "memo": "备忘", "facts_mode": "案情适用方式", "facts_difference": "案情差异",
    "contract_mode": "合同适用方式", "contract_difference": "合同差异",
    "other_differences": "其他差异", "case_focus": "侧重点",
}
BULK_COLLECTIONS = {
    "parties": ("case_manager_parties", "party_operation", "当事人", {
        "party_group": "分组", "role": "身份", "name": "姓名或名称", "credit_code": "信用代码/证件号码",
    }, ("party_group", "role", "name")),
    "case_numbers": ("case_manager_case_numbers", "number_operation", "案号", {
        "number_type": "程序", "case_no": "案号", "court": "受理机构", "handler_contact": "承办人联系",
        "first_filing_at": "一审立案", "first_judgment_served_at": "一审裁判送达",
        "second_filing_at": "二审立案", "second_judgment_effective_at": "二审裁判生效",
    }, ("number_type", "case_no", "court")),
    "claims": ("case_manager_claims", "claim_operation", "本案请求", {
        "claim_mode": "适用方式", "parent_claim_id": "关联共同请求 ID", "claim_code": "编号", "claim_text": "请求",
        "amount_text": "金额", "currency": "币种", "calculation_basis": "计算依据", "legal_basis": "法律依据", "notes": "备注",
    }, ("claim_code", "claim_text")),
}
BULK_LIFECYCLE_STATUS = {"archive": "archived", "restore": "active", "delete": "deleted"}
BULK_DISPLAY_VALUES = {
    "active": "在办", "archived": "已归档", "deleted": "垃圾站", "client": "委托方", "other": "对方及其他",
    "inherit": "沿用", "replace": "替换", "supplement": "补充", "exclude": "不适用", "add": "新增",
    "not_applicable": "不适用", "completed": "已完成", "planned": "计划中", "cancelled": "已取消",
}
BULK_REMINDER_FIELDS = {
    "add_todo": ("待办", {"todo_title": "名称", "remind_at": "提醒时间", "notes": "备注"}),
    "add_hearing": ("开庭提醒", {
        "reminder_type": "类型", "hearing_at": "时间", "location": "地点", "case_no": "案号", "court": "受理机构",
        "court_contact": "审理机构联系", "party_contact": "当事人联系", "notes": "备注",
    }),
}
BULK_MILESTONE_FIELDS = {
    "milestone_type": "类型", "title": "标题", "milestone_status": "状态", "happened_at": "时间", "notes": "备注",
}
BULK_PREVIEW_OPERATIONS = set(BULK_LIFECYCLE_STATUS) | set(BULK_REMINDER_FIELDS) | {"set_fields", "add_milestone", "hide", "unhide"}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _row(row: Any) -> Dict[str, Any]:
    return dict(row) if row else {}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _detail_contact_selection(raw: Any) -> Dict[str, List[str]]:
    """Normalize per-child contact groups selected for series-table display."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            raw = {}
    if not isinstance(raw, dict):
        return {}
    result: Dict[str, List[str]] = {}
    for column_key, group_ids in raw.items():
        column = _text(column_key)
        if not column:
            continue
        if isinstance(group_ids, str):
            group_ids = [group_ids]
        if not isinstance(group_ids, list):
            continue
        values: List[str] = []
        for group_id in group_ids:
            value = _text(group_id)
            if value and value not in values:
                values.append(value)
        result[column] = values[:50]
    return result


def _case_columns(conn: Any) -> set[str]:
    return {r[1] for r in conn.execute("PRAGMA table_info(case_manager_cases)").fetchall()}


def _default_columns_json() -> str:
    return _json(DEFAULT_SERIES_COLUMNS)


def _profile_columns(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        raw = json.loads(profile.get("table_columns_json") or "[]")
    except (TypeError, ValueError):
        raw = []
    return _sanitize_columns(raw) if isinstance(raw, list) and raw else [dict(item) for item in DEFAULT_SERIES_COLUMNS]


def _profile_settings(profile: Dict[str, Any]) -> Dict[str, Any]:
    try:
        raw = json.loads(profile.get("table_settings_json") or "{}")
    except (TypeError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    try:
        freeze_columns = max(0, min(int(raw.get("freeze_columns", 2)), 30))
    except (TypeError, ValueError):
        freeze_columns = 2
    try:
        freeze_rows = max(0, min(int(raw.get("freeze_rows", 0)), 20))
    except (TypeError, ValueError):
        freeze_rows = 0
    return {"freeze_columns": freeze_columns, "freeze_rows": freeze_rows, **sanitize_table_metadata(raw)}


def _profile_custom_fields(profile: Dict[str, Any]) -> List[Dict[str, str]]:
    try:
        raw = json.loads(profile.get("custom_fields_json") or "[]")
    except (TypeError, ValueError, json.JSONDecodeError):
        raw = []
    fields: List[Dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(item, dict):
            continue
        label = _text(item.get("label"))
        key = _text(item.get("key")) or f"custom_{index + 1}"
        if not label or key in seen:
            continue
        seen.add(key)
        fields.append({"key": key, "label": label, "value": _text(item.get("value"))})
    return fields


def _profile_public_field_order(profile: Dict[str, Any]) -> List[str]:
    try:
        raw = json.loads(profile.get("public_field_order_json") or "[]")
    except (TypeError, ValueError, json.JSONDecodeError):
        raw = []
    if not isinstance(raw, list):
        return []
    return [value for value in (_text(item) for item in raw) if value]


def _profile_public_field_settings(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        raw = json.loads(profile.get("public_field_settings_json") or "[]")
    except (TypeError, ValueError, json.JSONDecodeError):
        raw = []
    if not isinstance(raw, list):
        return []
    result, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        key = _text(item.get("key"))
        if not key or key in seen:
            continue
        seen.add(key)
        result.append({"key": key, "label": _text(item.get("label")), "hidden": bool(item.get("hidden"))})
    return result


DETAIL_MAPPING_TARGETS = {
    "parties.other", "contacts", "memo", "case_type", "current_stage", "case_no", "court",
}


def _profile_detail_field_mappings(profile: Dict[str, Any]) -> List[Dict[str, str]]:
    """Return stable, safe display mappings for a series' child-case detail view."""
    try:
        raw = json.loads(profile.get("detail_field_mappings_json") or "[]")
    except (TypeError, ValueError, json.JSONDecodeError):
        raw = []
    if not isinstance(raw, list):
        return []
    result: List[Dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        source_key = _text(item.get("source_key"))
        target_key = _text(item.get("target_key"))
        marker = (source_key, target_key)
        if not source_key or target_key not in DETAIL_MAPPING_TARGETS or marker in seen:
            continue
        seen.add(marker)
        result.append({"source_key": source_key, "target_key": target_key})
    return result


def _custom_key(label: str) -> str:
    return "custom_" + hashlib.sha1(label.encode("utf-8")).hexdigest()[:12]


def _header_builtin(label: str) -> str:
    normalized = _text(label).replace(" ", "").replace("\n", "")
    for key, aliases in HEADER_ALIASES.items():
        if normalized in {item.replace(" ", "") for item in aliases}:
            return key
    return ""


def _is_amount_header(label: str) -> bool:
    normalized = _text(label).replace(" ", "").replace("\n", "")
    return any(token in normalized for token in AMOUNT_HEADER_TOKENS)


def _sanitize_columns(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(items or []):
        label = _text(raw.get("label"))
        key = _text(raw.get("key")) or (_header_builtin(label) or _custom_key(label or f"列{index + 1}"))
        if not label or key in seen:
            continue
        seen.add(key)
        source = _text(raw.get("source")) or ("builtin" if key in BUILTIN_COLUMN_KEYS else "custom")
        field_type = _text(raw.get("field_type")) or ("lookup" if source in {"clients", "opponents", "parties", "case_types", "stages", "courts", "party_roles", "number_types"} else "text")
        semantic_type = _text(raw.get("semantic_type")) if "semantic_type" in raw else ("amount" if _is_amount_header(label) and key != "claim_totals" else "")
        currency = _text(raw.get("currency")) or "CNY"
        if key in {"latest_milestone", "next_milestone", "claim_totals", "source_status"}:
            field_type, source = "readonly", "derived"
        elif semantic_type == "amount":
            field_type = "amount"
        try:
            width = max(80, min(int(raw.get("width") or 150), 420))
        except (TypeError, ValueError):
            width = 150
        result.append({"key": key, "label": label, "field_type": field_type, "source": source, "width": width,
                       "semantic_type": semantic_type, "currency": currency,
                       "manual_width": bool(raw.get("manual_width")),
                       "hidden": bool(raw.get("hidden"))})
        validation = raw.get("validation")
        if isinstance(validation, dict) and validation.get("type") in {"text", "number", "amount", "date", "choice"}:
            if key not in BUILTIN_COLUMN_KEYS or validation["type"] in {"text", "choice"}:
                result[-1]["validation"] = {"type": validation["type"], "required": bool(validation.get("required"))}
                if validation["type"] == "choice":
                    result[-1]["validation"]["values"] = list(dict.fromkeys(value[:500] for value in (validation.get("values") if isinstance(validation.get("values"), list) else [])[:1000] if isinstance(value, str) and value))
    return result or [dict(item) for item in DEFAULT_SERIES_COLUMNS]


def ensure_series_schema(get_db: Callable[[], Any]) -> None:
    """Idempotent additive migration. Existing rows remain ordinary cases."""
    with get_db() as conn:
        columns = _case_columns(conn)
        additions = {
            "case_kind": "TEXT NOT NULL DEFAULT 'ordinary'",
            "parent_series_id": "INTEGER",
            "series_code": "TEXT DEFAULT ''",
            "series_order": "INTEGER DEFAULT 0",
            "series_display_name": "TEXT DEFAULT ''",
            "facts_mode": "TEXT DEFAULT 'inherit'",
            "facts_difference": "TEXT DEFAULT ''",
            "contract_mode": "TEXT DEFAULT 'inherit'",
            "contract_difference": "TEXT DEFAULT ''",
            "other_differences": "TEXT DEFAULT ''",
            "case_focus": "TEXT DEFAULT ''",
            "pre_delete_status": "TEXT DEFAULT ''",
            "detail_contact_selection_json": "TEXT DEFAULT '{}'",
            "series_row_hidden": "INTEGER NOT NULL DEFAULT 0",
        }
        for name, declaration in additions.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE case_manager_cases ADD COLUMN {name} {declaration}")
        conn.execute("UPDATE case_manager_cases SET case_kind='ordinary' WHERE COALESCE(case_kind, '')='' OR case_kind NOT IN ('ordinary','series','series_child')")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cases_kind_parent ON case_manager_cases(case_kind,parent_series_id,series_order,id)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_profiles (
                series_case_id INTEGER PRIMARY KEY,
                common_facts TEXT DEFAULT '',
                common_contract_terms TEXT DEFAULT '',
                series_memo TEXT DEFAULT '',
                custom_fields_json TEXT DEFAULT '[]',
                public_field_order_json TEXT DEFAULT '[]',
                public_field_settings_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        profile_columns = {r[1] for r in conn.execute("PRAGMA table_info(case_manager_series_profiles)").fetchall()}
        if "table_columns_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN table_columns_json TEXT DEFAULT '[]'")
        if "table_settings_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN table_settings_json TEXT DEFAULT '{}'")
        if "custom_fields_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN custom_fields_json TEXT DEFAULT '[]'")
        if "public_field_order_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN public_field_order_json TEXT DEFAULT '[]'")
        if "public_field_settings_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN public_field_settings_json TEXT DEFAULT '[]'")
        if "detail_field_mappings_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN detail_field_mappings_json TEXT DEFAULT '[]'")
        conn.execute(
            "UPDATE case_manager_series_profiles SET table_columns_json=? WHERE COALESCE(table_columns_json,'') IN ('','[]')",
            (_default_columns_json(),),
        )
        conn.execute(
            "UPDATE case_manager_series_profiles SET table_settings_json=? WHERE COALESCE(table_settings_json,'') IN ('','{}')",
            (_json(DEFAULT_TABLE_SETTINGS),),
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_cell_values (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                series_case_id INTEGER NOT NULL,
                child_case_id INTEGER NOT NULL,
                column_key TEXT NOT NULL,
                value_text TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(child_case_id,column_key),
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE,
                FOREIGN KEY(child_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_series_cells_parent_child ON case_manager_series_cell_values(series_case_id,child_case_id,column_key)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_cell_formats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                series_case_id INTEGER NOT NULL,
                child_case_id INTEGER NOT NULL,
                column_key TEXT NOT NULL,
                format_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(child_case_id,column_key),
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE,
                FOREIGN KEY(child_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_series_cell_formats_parent_child ON case_manager_series_cell_formats(series_case_id,child_case_id,column_key)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                parent_claim_id INTEGER,
                claim_mode TEXT NOT NULL DEFAULT 'add',
                claim_code TEXT DEFAULT '',
                claim_text TEXT NOT NULL DEFAULT '',
                amount_text TEXT DEFAULT '',
                currency TEXT DEFAULT 'CNY',
                calculation_basis TEXT DEFAULT '',
                legal_basis TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                sort_order INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE,
                FOREIGN KEY(parent_claim_id) REFERENCES case_manager_claims(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_claims_case_sort ON case_manager_claims(case_id,sort_order,id)")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_claim_override_unique ON case_manager_claims(case_id,parent_claim_id) WHERE parent_claim_id IS NOT NULL")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_milestones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                milestone_type TEXT NOT NULL DEFAULT '自定义',
                title TEXT NOT NULL DEFAULT '',
                milestone_status TEXT NOT NULL DEFAULT 'completed',
                happened_at TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                sort_order INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_milestones_case_time ON case_manager_milestones(case_id,happened_at,id)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_batches (
                batch_id TEXT PRIMARY KEY,
                series_case_id INTEGER NOT NULL,
                operation TEXT NOT NULL,
                summary_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_history (
                history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                series_case_id INTEGER NOT NULL,
                operation TEXT NOT NULL DEFAULT 'excel_import',
                summary_json TEXT NOT NULL DEFAULT '{}',
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_series_history_series_time ON case_manager_series_history(series_case_id,created_at DESC,history_id DESC)")
        conn.commit()


def register_series_manager_routes(app: Any, get_db: Callable[[], Any], *, calendar_hooks: Optional[Dict[str, Callable[..., Any]]] = None) -> None:
    ensure_series_schema(get_db)
    import_previews: Dict[str, Dict[str, Any]] = {}
    bulk_preview_secret = secrets.token_bytes(32)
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

    def require_case(conn: Any, case_id: int, kind: str = "") -> Dict[str, Any]:
        item = _row(conn.execute("SELECT * FROM case_manager_cases WHERE id=?", (case_id,)).fetchone())
        if not item or (kind and item.get("case_kind") != kind):
            raise HTTPException(status_code=404, detail="系列案件或子案件不存在")
        return item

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

    CELL_ALIGNMENTS = {"left", "center", "right"}
    CELL_VERTICAL_ALIGNMENTS = {"top", "center", "bottom"}
    CELL_BACKGROUNDS = {"yellow"}

    def sanitize_cell_format(raw: Any) -> Dict[str, Any]:
        if not isinstance(raw, dict):
            return {}
        sanitized: List[Dict[str, Any]] = []
        for item in raw.get("runs") or []:
            if not isinstance(item, dict):
                continue
            try:
                start, end = int(item.get("start")), int(item.get("end"))
            except (TypeError, ValueError):
                continue
            if start < 0 or end <= start or end - start > 50000:
                continue
            run: Dict[str, Any] = {"start": start, "end": end}
            for key in ("bold", "italic", "underline"):
                if item.get(key):
                    run[key] = True
            if item.get("color") == "red":
                run["color"] = "red"
            if item.get("highlight") == "yellow":
                run["highlight"] = "yellow"
            if len(run) > 2:
                sanitized.append(run)
            if len(sanitized) >= 1000:
                break
        align = raw.get("align")
        result: Dict[str, Any] = {"runs": sanitized} if sanitized else {}
        if align in CELL_ALIGNMENTS:
            result["align"] = align
        vertical_align = raw.get("vertical_align")
        if vertical_align in CELL_VERTICAL_ALIGNMENTS:
            result["vertical_align"] = vertical_align
        if raw.get("cell_background") in CELL_BACKGROUNDS:
            result["cell_background"] = raw["cell_background"]
        return result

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

    def party_directory_ids(conn: Any, group: str, name: str, credit_code: str, stamp: str) -> Tuple[Optional[int], Optional[int]]:
        if not name:
            return None, None
        if group == "client":
            conn.execute(
                """INSERT OR IGNORE INTO case_manager_clients
                   (client_type,name,identity_code,address,contact_person,phone,invoice_info,created_at,updated_at)
                   VALUES ('单位',?,?, '', '', '', '', ?,?)""",
                (name, credit_code, stamp, stamp),
            )
            row = conn.execute("SELECT id FROM case_manager_clients WHERE name=?", (name,)).fetchone()
            return row[0] if row else None, None
        conn.execute(
            """INSERT OR IGNORE INTO case_manager_opponents
               (opponent_type,name,identity_code,address,contact_person,phone,notes,created_at,updated_at)
               VALUES ('单位',?,?, '', '', '', '', ?,?)""",
            (name, credit_code, stamp, stamp),
        )
        row = conn.execute("SELECT id FROM case_manager_opponents WHERE name=?", (name,)).fetchone()
        return None, row[0] if row else None

    def replace_parties(conn: Any, case_id: int, parties: Iterable[Dict[str, Any]]) -> None:
        stamp = _now()
        conn.execute("DELETE FROM case_manager_parties WHERE case_id=?", (case_id,))
        for index, party in enumerate(parties or []):
            group = "client" if _text(party.get("party_group")) == "client" else "other"
            name = _text(party.get("name"))
            role = _text(party.get("role"))
            credit_code = _text(party.get("credit_code"))
            if not (name or role):
                continue
            client_id, opponent_id = party_directory_ids(conn, group, name, credit_code, stamp)
            conn.execute(
                """INSERT INTO case_manager_parties
                   (case_id,party_group,role,name,credit_code,client_id,opponent_id,sort_order,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (case_id, group, role, name, credit_code, client_id, opponent_id, index, stamp, stamp),
            )

    def replace_case_numbers(conn: Any, case_id: int, numbers: Iterable[Dict[str, Any]]) -> None:
        stamp = _now()
        conn.execute("DELETE FROM case_manager_case_numbers WHERE case_id=?", (case_id,))
        for index, item in enumerate(numbers or []):
            values = {
                "number_type": _text(item.get("number_type")),
                "case_no": _text(item.get("case_no")),
                "court": _text(item.get("court")),
                "handler_contact": _text(item.get("handler_contact")),
                "first_filing_at": _text(item.get("first_filing_at"))[:10],
                "first_judgment_served_at": _text(item.get("first_judgment_served_at"))[:10],
                "second_filing_at": _text(item.get("second_filing_at"))[:10],
                "second_judgment_effective_at": _text(item.get("second_judgment_effective_at"))[:10],
            }
            if not any(values.values()):
                continue
            conn.execute(
                """INSERT INTO case_manager_case_numbers
                   (case_id,number_type,case_no,court,handler_contact,sort_order,first_filing_at,
                    first_judgment_served_at,second_filing_at,second_judgment_effective_at,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (case_id, values["number_type"], values["case_no"], values["court"], values["handler_contact"], index,
                 values["first_filing_at"], values["first_judgment_served_at"], values["second_filing_at"],
                 values["second_judgment_effective_at"], stamp, stamp),
            )

    def replace_claims(
        conn: Any, case_id: int, claims: Iterable[Dict[str, Any]], parent_kind: bool = False, *, stable_ids: bool = False,
    ) -> None:
        stamp = _now()
        claims = list(claims or [])
        if parent_kind:
            # Preserve stable common-claim ids so child inherit/replace/exclude
            # links survive edits to the common template.
            existing = [_row(r) for r in conn.execute(
                "SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (case_id,)
            ).fetchall()]
            by_code = {_text(item.get("claim_code")): item for item in existing if _text(item.get("claim_code"))}
            by_id = {item["id"]: item for item in existing}
            retained: set[int] = set()
            for index, claim in enumerate(claims):
                code = _text(claim.get("claim_code"))
                if not stable_ids and not code:
                    code = f"R{index + 1:03d}"
                current = by_id.get(claim.get("id")) if stable_ids else by_code.get(code)
                if current:
                    retained.add(int(current["id"]))
                    if stable_ids and public_claim_value(current) == claim and current["sort_order"] == index:
                        continue
                values = (
                    code, _text(claim.get("claim_text")), _text(claim.get("amount_text")),
                    _text(claim.get("currency")) or "CNY", _text(claim.get("calculation_basis")),
                    _text(claim.get("legal_basis")), _text(claim.get("notes")), index, stamp,
                )
                if current:
                    conn.execute(
                        """UPDATE case_manager_claims SET claim_mode='common',claim_code=?,claim_text=?,amount_text=?,currency=?,
                           calculation_basis=?,legal_basis=?,notes=?,sort_order=?,updated_at=? WHERE id=?""",
                        (*values, current["id"]),
                    )
                else:
                    cur = conn.execute(
                        """INSERT INTO case_manager_claims
                           (case_id,parent_claim_id,claim_mode,claim_code,claim_text,amount_text,currency,
                            calculation_basis,legal_basis,notes,sort_order,created_at,updated_at)
                           VALUES (?,NULL,'common',?,?,?,?,?,?,?,?,?,?)""",
                        (case_id, *values[:-1], stamp, stamp),
                    )
                    retained.add(int(cur.lastrowid))
            for item in existing:
                if int(item["id"]) not in retained:
                    conn.execute("DELETE FROM case_manager_claims WHERE id=?", (item["id"],))
            return
        conn.execute("DELETE FROM case_manager_claims WHERE case_id=?", (case_id,))
        for index, claim in enumerate(claims):
            mode = _text(claim.get("claim_mode")) or ("common" if parent_kind else "add")
            if parent_kind:
                mode = "common"
            elif mode not in CLAIM_MODES - {"common"}:
                mode = "add"
            parent_claim_id = claim.get("parent_claim_id") or None
            conn.execute(
                """INSERT INTO case_manager_claims
                   (case_id,parent_claim_id,claim_mode,claim_code,claim_text,amount_text,currency,
                    calculation_basis,legal_basis,notes,sort_order,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (case_id, parent_claim_id, mode, _text(claim.get("claim_code")), _text(claim.get("claim_text")),
                 _text(claim.get("amount_text")), _text(claim.get("currency")) or "CNY",
                 _text(claim.get("calculation_basis")), _text(claim.get("legal_basis")), _text(claim.get("notes")),
                 index, stamp, stamp),
            )

    def replace_milestones(conn: Any, case_id: int, milestones: Iterable[Dict[str, Any]]) -> None:
        stamp = _now()
        conn.execute("DELETE FROM case_manager_milestones WHERE case_id=?", (case_id,))
        for index, item in enumerate(milestones or []):
            mtype = _text(item.get("milestone_type")) or "自定义"
            status = _text(item.get("milestone_status")) or "completed"
            if status not in MILESTONE_STATUSES:
                status = "completed"
            conn.execute(
                """INSERT INTO case_manager_milestones
                   (case_id,milestone_type,title,milestone_status,happened_at,notes,sort_order,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (case_id, mtype, _text(item.get("title")) or mtype, status, _text(item.get("happened_at")),
                 _text(item.get("notes")), index, stamp, stamp),
            )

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
                         selected_page: int) -> Dict[str, Any]:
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
                    existing = conn.execute(
                        """SELECT id FROM case_manager_cases
                           WHERE parent_series_id=? AND case_kind='series_child' AND series_code=? AND source_status<>'deleted'""",
                        (series_id, child_body["series_code"]),
                    ).fetchone()
                    if existing:
                        update_child_record(conn, int(existing["id"]), child_body)
                    else:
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
            attention = series_attention(reminders, today, attention_bucket, max(1, attention_page))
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
    public_claim_fields = ("claim_code", "claim_text", "amount_text", "currency", "calculation_basis", "legal_basis", "notes")

    def public_claim_value(row: Dict[str, Any]) -> Dict[str, Any]:
        return {"id": row["id"], **{key: _text(row.get(key)) for key in public_claim_fields}}

    def public_party_value(row: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": row["id"], "party_group": "client" if row.get("party_group") == "client" else "other",
            **{key: _text(row.get(key)) for key in ("role", "name", "credit_code")},
        }

    def public_editor_rows(raw: Any, current: List[Dict[str, Any]], field: str) -> List[Dict[str, Any]]:
        fields = public_claim_fields if field == "common_claims" else ("party_group", "role", "name", "credit_code")
        if not isinstance(raw, list):
            raise HTTPException(400, "请提交完整的公共记录行")
        allowed_ids = {row["id"] for row in current}
        used_ids = set()
        result = []
        for row in raw:
            if not isinstance(row, dict) or any(not isinstance(row.get(key, ""), str) for key in fields):
                raise HTTPException(400, "公共记录行包含无效字段")
            record_id = row.get("id")
            if record_id is not None and (
                type(record_id) is not int or record_id not in allowed_ids or record_id in used_ids
            ):
                raise HTTPException(409, "公共记录行已变化，请重新打开该系列核对")
            if record_id is not None:
                used_ids.add(record_id)
            values = {key: _text(row.get(key)) for key in fields}
            if field == "parties":
                if values["party_group"] not in {"client", "other"} or not (values["name"] or values["role"] or record_id):
                    raise HTTPException(400, "请填写公共当事人的名称或诉讼地位")
            elif not (record_id or values["claim_text"] or values["amount_text"]):
                raise HTTPException(400, "请填写共同请求的内容或金额")
            result.append({"id": record_id, **values})
        if field == "common_claims":
            codes = {row["claim_code"] for row in result if row["claim_code"]}
            sequence = 1
            for row in result:
                if row["id"] is None and not row["claim_code"]:
                    while f"R{sequence:03d}" in codes:
                        sequence += 1
                    row["claim_code"] = f"R{sequence:03d}"
                    codes.add(row["claim_code"])
        return result

    def save_public_parties(conn: Any, series_id: int, rows, before, stamp: str) -> None:
        existing = {row["id"]: row for row in before}
        retained = set()
        for index, row in enumerate(rows):
            record_id = row["id"]
            group, role, name, credit = (row[key] for key in ("party_group", "role", "name", "credit_code"))
            old = existing.get(record_id)
            if old:
                retained.add(record_id)
                old_values = public_party_value(old)
                if old_values == row and old["sort_order"] == index:
                    continue
                if old_values["party_group"] == group and old_values["name"] == name:
                    group = old["party_group"]
                    client_id, opponent_id = old["client_id"], old["opponent_id"]
                else:
                    client_id, opponent_id = party_directory_ids(conn, group, name, credit, stamp)
                conn.execute(
                    """UPDATE case_manager_parties
                       SET party_group=?,role=?,name=?,credit_code=?,client_id=?,opponent_id=?,sort_order=?,updated_at=?
                       WHERE id=?""",
                    (group, role, name, credit, client_id, opponent_id, index, stamp, record_id),
                )
            else:
                client_id, opponent_id = party_directory_ids(conn, group, name, credit, stamp)
                conn.execute(
                    """INSERT INTO case_manager_parties
                       (case_id,party_group,role,name,credit_code,client_id,opponent_id,sort_order,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (series_id, group, role, name, credit, client_id, opponent_id, index, stamp, stamp),
                )
        conn.executemany("DELETE FROM case_manager_parties WHERE id=?",
                         [(record_id,) for record_id in existing.keys() - retained])

    def public_claim_removal_impact(conn: Any, before, after) -> List[Dict[str, Any]]:
        ids = sorted({row["id"] for row in before} - {row["id"] for row in after})
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        return [_row(row) for row in conn.execute(
            f"""SELECT o.parent_claim_id AS claim_id,o.id AS override_id,c.id AS case_id,
                       c.series_code,c.series_display_name AS display_name
                FROM case_manager_claims o JOIN case_manager_cases c ON c.id=o.case_id
                WHERE o.parent_claim_id IN ({marks}) ORDER BY o.parent_claim_id,c.series_order,c.id,o.id""", ids
        )]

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
                elif field.startswith("custom:") and (key := field.removeprefix("custom:")):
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

    def selected_child_ids(conn: Any, series_id: int, body: Dict[str, Any]) -> List[int]:
        ids = [int(value) for value in body.get("child_ids") or [] if int(value or 0) > 0]
        if body.get("scope") == "filter":
            filters = body.get("filters") or {}
            where = ["parent_series_id=?", "case_kind='series_child'"]
            args: List[Any] = [series_id]
            if _text(filters.get("stage")):
                where.append("current_stage=?")
                args.append(_text(filters.get("stage")))
            if _text(filters.get("status")) in {"active", "archived", "deleted"}:
                where.append("source_status=?")
                args.append(_text(filters.get("status")))
            ids = [int(r[0]) for r in conn.execute(f"SELECT id FROM case_manager_cases WHERE {' AND '.join(where)}", args).fetchall()]
        valid = []
        for child_id in ids:
            row = conn.execute("SELECT 1 FROM case_manager_cases WHERE id=? AND parent_series_id=? AND case_kind='series_child'", (child_id, series_id)).fetchone()
            if row:
                valid.append(child_id)
        if not valid:
            raise HTTPException(status_code=400, detail="请选择系列子案")
        return valid

    def read_bulk_preview_request(body: Any) -> Tuple[List[int], str, Dict[str, Any]]:
        if not isinstance(body, dict) or body.get("scope") == "filter":
            raise HTTPException(status_code=400, detail="请明确选择要预览的子案")
        ids = body.get("child_ids")
        if not isinstance(ids, list) or not ids or any(type(value) is not int or not 0 < value < 2**63 for value in ids):
            raise HTTPException(status_code=400, detail="请选择有效的系列子案")
        operation = _text(body.get("operation"))
        if operation not in BULK_PREVIEW_OPERATIONS:
            raise HTTPException(status_code=400, detail="无效的批量操作")
        payload = body.get("payload", {})
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="批量参数格式无效")
        if operation == "set_fields":
            for field in BULK_CASE_FIELDS:
                if field in payload and not isinstance(payload[field], str):
                    raise HTTPException(status_code=400, detail=f"{BULK_CASE_FIELDS[field]}必须是文本")
            for field, (_, mode_field, label, fields, _) in BULK_COLLECTIONS.items():
                if field not in payload:
                    continue
                items = payload[field]
                if (not isinstance(items, list) or payload.get(mode_field, "replace") not in {"append", "replace", "remove"}
                        or any(not isinstance(item, dict) for item in items)):
                    raise HTTPException(status_code=400, detail=f"{label}的批量参数格式无效")
                for item in items:
                    for key in fields:
                        value = item.get(key)
                        if key == "parent_claim_id":
                            if value in (None, "", 0) and not isinstance(value, bool):
                                continue
                            try:
                                if type(value) in {int, str} and 0 < int(value) < 2**63:
                                    continue
                            except ValueError:
                                pass
                        elif value is None or isinstance(value, str):
                            continue
                        raise HTTPException(status_code=400, detail=f"{label}的{fields[key]}格式无效")
        if operation == "add_milestone" and not isinstance(payload.get("milestone", {}), dict):
            raise HTTPException(status_code=400, detail="关键节点参数格式无效")
        return list(dict.fromkeys(ids)), operation, payload

    def bulk_collection_items(
        field: str, existing: List[Dict[str, Any]], payload: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        _, mode_field, _, _, identity = BULK_COLLECTIONS[field]
        mode = _text(payload.get(mode_field)) or "replace"
        incoming = payload.get(field) or []
        if mode == "replace":
            return list(incoming)
        if mode == "remove":
            def key(item: Dict[str, Any]) -> Tuple[str, ...]:
                return tuple(_text(item.get(value)) for value in identity)

            removed = {key(item) for item in incoming}
            return [item for item in existing if key(item) not in removed]
        return [*existing, *incoming]

    def bulk_collection_values(field: str, rows: List[Dict[str, Any]], *, incoming: bool = False) -> List[Dict[str, str]]:
        fields = BULK_COLLECTIONS[field][3]
        parts = []
        for item in rows:
            values = {key: _text(item.get(key)) for key in fields}
            if incoming and field == "parties":
                if not (values["name"] or values["role"]):
                    continue
                values["party_group"] = "client" if values["party_group"] == "client" else "other"
            elif incoming and field == "case_numbers":
                if not any(values.values()):
                    continue
                for key in ("first_filing_at", "first_judgment_served_at", "second_filing_at", "second_judgment_effective_at"):
                    values[key] = values[key][:10]
            elif incoming and field == "claims":
                if values["claim_mode"] not in CLAIM_MODES - {"common"}:
                    values["claim_mode"] = "add"
                if values["parent_claim_id"]:
                    values["parent_claim_id"] = str(int(values["parent_claim_id"]))
                values["currency"] = values["currency"] or "CNY"
            parts.append(values)
        return parts

    def bulk_collection_change(field: str, label: str, before: List[Dict[str, str]], after: List[Dict[str, str]]) -> Dict[str, str]:
        fields = BULK_COLLECTIONS[field][3]
        return bulk_preview_change(field, label, "\n".join(bulk_preview_text(row, fields) for row in before),
                                   "\n".join(bulk_preview_text(row, fields) for row in after))

    def bulk_preview_text(values: Dict[str, Any], fields: Dict[str, str]) -> str:
        parts = []
        for key, label in fields.items():
            value = _text(values.get(key))
            if value:
                shown = BULK_DISPLAY_VALUES.get(value, value) if key in {"party_group", "claim_mode", "milestone_status"} else value
                parts.append(f"{label}：{shown}")
        return " · ".join(parts)

    def bulk_preview_change(field: str, label: str, before: Any, after: Any) -> Dict[str, str]:
        before_text = "" if before is None else str(before)
        after_text = "" if after is None else str(after)
        if field in {"source_status", "facts_mode", "contract_mode"}:
            before_text = BULK_DISPLAY_VALUES.get(before_text, before_text)
            after_text = BULK_DISPLAY_VALUES.get(after_text, after_text)
        return {"field": field, "label": label, "before": before_text, "after": after_text}

    def bulk_digest(value: Any) -> str:
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def read_bulk_preview_state(
        conn: Any, series_id: int, ids: List[int], operation: str, payload: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Dict[int, List[Dict[str, Any]]]]]:
        series = require_case(conn, series_id, "series")
        encoded_ids = _json(ids)
        children = {row["id"]: _row(row) for row in conn.execute(
            """SELECT * FROM case_manager_cases WHERE parent_series_id=? AND case_kind='series_child'
               AND id IN (SELECT value FROM json_each(?))""", (series_id, encoded_ids),
        )}
        if len(children) != len(ids):
            raise HTTPException(status_code=400, detail="所选子案中有记录不存在或不属于此系列，请重新选择")
        if operation not in {"restore", "delete"} and any(row.get("source_status") == "deleted" for row in children.values()):
            raise HTTPException(status_code=400, detail="所选子案中有记录已移入垃圾站，请重新选择")
        scoped_tables = {field: spec[0] for field, spec in BULK_COLLECTIONS.items()
                         if operation == "set_fields" and field in payload}
        if operation == "add_milestone":
            scoped_tables["milestones"] = "case_manager_milestones"
        if operation == "add_hearing" and _text(payload.get("case_no")):
            scoped_tables["case_numbers"] = "case_manager_case_numbers"
        collections: Dict[str, Dict[int, List[Dict[str, Any]]]] = {
            field: {child_id: [] for child_id in ids} for field in scoped_tables
        }
        for field, table in scoped_tables.items():
            for row in conn.execute(
                f"""SELECT * FROM {table} WHERE case_id IN (SELECT value FROM json_each(?))
                    ORDER BY case_id,sort_order,id""", (encoded_ids,),
            ):
                collections[field][row["case_id"]].append(_row(row))
        if "claims" in scoped_tables:
            common_claims = {r["id"]: _row(r) for r in conn.execute(
                "SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (series_id,),
            )}
            collections["common_claims"] = {series_id: list(common_claims.values())}
            for child_id in ids:
                linked = set()
                for claim in bulk_collection_items("claims", collections["claims"][child_id], payload):
                    raw_parent = claim.get("parent_claim_id")
                    try:
                        parent_id = int(raw_parent or 0)
                    except (TypeError, ValueError):
                        parent_id = -1
                    if parent_id and (parent_id not in common_claims or parent_id in linked):
                        raise HTTPException(status_code=400, detail="共同请求不存在或同一子案存在重复关联")
                    if parent_id:
                        linked.add(parent_id)
        return series, [children[child_id] for child_id in ids], collections

    def project_bulk_preview(
        series: Dict[str, Any], children: List[Dict[str, Any]],
        collections: Dict[str, Dict[int, List[Dict[str, Any]]]], operation: str, payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        rows = []
        for child in children:
            child_id = child["id"]
            changes = []
            if operation == "set_fields":
                for field, label in BULK_CASE_FIELDS.items():
                    if field in payload and child.get(field) != payload[field]:
                        changes.append(bulk_preview_change(field, label, child.get(field), payload[field]))
                for field, (_, _, label, _, _) in BULK_COLLECTIONS.items():
                    if field in collections:
                        before = collections[field][child_id]
                        after = bulk_collection_items(field, before, payload)
                        before_values = bulk_collection_values(field, before)
                        after_values = bulk_collection_values(field, after, incoming=True)
                        if before_values != after_values:
                            changes.append(bulk_collection_change(field, label, before_values, after_values))
            elif operation in {"hide", "unhide"}:
                before = bool(int(child.get("series_row_hidden") or 0))
                after = operation == "hide"
                if before != after:
                    changes.append(bulk_preview_change("series_row_hidden", "主表行", "隐藏" if before else "显示", "隐藏" if after else "显示"))
            elif operation == "add_milestone":
                item = payload.get("milestone") or {}
                kind = _text(item.get("milestone_type")) or "自定义"
                status = _text(item.get("milestone_status"))
                value = {**item, "milestone_type": kind, "title": _text(item.get("title")) or kind,
                         "milestone_status": status if status in MILESTONE_STATUSES else "completed"}
                changes.append(bulk_preview_change("milestone", "新增关键节点", "", bulk_preview_text(value, BULK_MILESTONE_FIELDS)))
                stage = _text(payload.get("current_stage"))
                if payload.get("sync_stage") and stage and child.get("current_stage") != stage:
                    changes.append(bulk_preview_change("current_stage", "当前阶段", child.get("current_stage"), stage))
            elif operation in BULK_REMINDER_FIELDS:
                label, fields = BULK_REMINDER_FIELDS[operation]
                value = {**payload, "reminder_type": _text(payload.get("reminder_type")) or "开庭"}
                changes.append(bulk_preview_change(operation, "新增" + label, "", bulk_preview_text(value, fields)))
                if operation == "add_hearing" and "case_numbers" in collections:
                    before = collections["case_numbers"][child_id]
                    after = [dict(row) for row in before]
                    if list(hearing_case_number_updates(after, payload)):
                        changes.append(bulk_collection_change(
                            "case_numbers", "同步案号及受理机构", bulk_collection_values("case_numbers", before),
                            bulk_collection_values("case_numbers", after),
                        ))
            else:
                previous = _text(child.get("source_status")) or "active"
                following = BULK_LIFECYCLE_STATUS[operation]
                if previous != following:
                    changes.append(bulk_preview_change("source_status", "案件状态", previous, following))
                if operation != "restore" and child.get("pinned"):
                    changes.append(bulk_preview_change("pinned", "置顶", "已置顶", "取消置顶"))
            rows.append({
                "id": child_id, "series_code": _text(child.get("series_code")),
                "display_name": _text(child.get("series_display_name")) or child["title"], "changes": changes,
            })
        series_changes = []
        if operation == "restore" and series.get("source_status") != "active":
            series_changes.append(bulk_preview_change("source_status", "系列案状态", series.get("source_status"), "active"))
        return {
            "operation": operation, "count": len(rows),
            "changed_count": sum(bool(row["changes"]) for row in rows), "rows": rows,
            "series_changes": series_changes,
        }

    def bulk_preview_signature(value: str) -> str:
        return hmac.new(bulk_preview_secret, value.encode(), hashlib.sha256).hexdigest()

    def preview_bulk_children(series_id: int, body: Dict[str, Any]) -> Dict[str, Any]:
        ids, operation, payload = read_bulk_preview_request(body)
        with get_db() as conn:
            conn.execute("BEGIN")
            series, children, collections = read_bulk_preview_state(conn, series_id, ids, operation, payload)
        fingerprint = bulk_digest([ids, operation, payload, series, children, collections])
        challenge = f"{uuid.uuid4().hex}.{int(time.time()) + 900}.{fingerprint}"
        return {
            **project_bulk_preview(series, children, collections, operation, payload),
            "preview_token": f"{challenge}.{bulk_preview_signature(challenge)}",
        }

    @app.post("/api/case-manager/series/{series_id}/children/bulk-preview")
    async def get_bulk_children_preview(series_id: int, request: Request):
        return await run_in_threadpool(preview_bulk_children, series_id, await request.json())

    def guard_bulk_confirmation(
        conn: Any, series_id: int, body: Dict[str, Any],
    ) -> Tuple[str, List[int], Dict[str, str], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        token = body.get("preview_token")
        if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}\.[0-9]{1,12}\.[0-9a-f]{64}\.[0-9a-f]{64}", token):
            raise HTTPException(status_code=409, detail="批量预览无效，请重新核对")
        batch_id, expires, fingerprint, signature = token.split(".")
        ids, operation, payload = read_bulk_preview_request(body)
        receipt = {"request": bulk_digest([series_id, ids, operation, payload]), "token": bulk_digest(token)}
        existing = conn.execute(
            "SELECT series_case_id,operation,summary_json FROM case_manager_series_batches WHERE batch_id=?", (batch_id,),
        ).fetchone()
        if existing:
            saved = json.loads(existing["summary_json"])
            if (existing["series_case_id"] == series_id and existing["operation"] == operation
                    and saved.get("preview_receipt") == receipt):
                return batch_id, ids, receipt, None, {
                    "ok": True, "batch_id": batch_id, "count": saved["count"], "changed_count": saved["changed_count"],
                }
            raise HTTPException(status_code=409, detail="这次预览与已保存的批量操作不一致，请重新核对")
        challenge = token.rsplit(".", 1)[0]
        if not hmac.compare_digest(bulk_preview_signature(challenge), signature) or int(expires) <= time.time():
            raise HTTPException(status_code=409, detail="批量预览已失效，请重新核对")
        try:
            series, children, collections = read_bulk_preview_state(conn, series_id, ids, operation, payload)
        except HTTPException as exc:
            if exc.status_code not in {400, 404}:
                raise
            raise HTTPException(status_code=409, detail="预览后子案范围或内容已变化，请重新核对") from exc
        current = bulk_digest([ids, operation, payload, series, children, collections])
        if not hmac.compare_digest(current, fingerprint):
            raise HTTPException(status_code=409, detail="预览后子案范围或内容已变化，请重新核对")
        return batch_id, ids, receipt, project_bulk_preview(series, children, collections, operation, payload), None

    def apply_bulk_children(series_id: int, body: Dict[str, Any]) -> Tuple[Dict[str, Any], List[int]]:
        operation = _text(body.get("operation"))
        payload = body.get("payload") or {}
        batch_id = uuid.uuid4().hex
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            require_case(conn, series_id, "series")
            preview = receipt = None
            if "preview_token" in body:
                batch_id, ids, receipt, preview, replay = guard_bulk_confirmation(conn, series_id, body)
                if replay:
                    return replay, []
            else:
                ids = selected_child_ids(conn, series_id, body)
            stamp = _now()
            scoped_fields = {
                row["id"]: {change["field"] for change in row["changes"]} for row in preview["rows"] if row["changes"]
            } if preview else None
            affected_ids = list(scoped_fields) if scoped_fields is not None else ids
            for child_id in affected_ids:
                before = require_case(conn, child_id, "series_child")
                if operation == "set_fields":
                    allowed = set(BULK_CASE_FIELDS)
                    if scoped_fields is not None:
                        allowed &= scoped_fields[child_id]
                    values = {key: payload.get(key) for key in allowed if key in payload}
                    if values:
                        assignments = ",".join(f"{key}=?" for key in values)
                        conn.execute(f"UPDATE case_manager_cases SET {assignments},updated_at=? WHERE id=?", [*values.values(), stamp, child_id])
                    for field, replace in (("parties", replace_parties), ("case_numbers", replace_case_numbers), ("claims", replace_claims)):
                        if field not in payload or (scoped_fields is not None and field not in scoped_fields[child_id]):
                            continue
                        table = BULK_COLLECTIONS[field][0]
                        existing = [_row(r) for r in conn.execute(
                            f"SELECT * FROM {table} WHERE case_id=? ORDER BY sort_order,id", (child_id,),
                        )]
                        replace(conn, child_id, bulk_collection_items(field, existing, payload))
                elif operation in {"hide", "unhide"}:
                    next_hidden = 1 if operation == "hide" else 0
                    if int(before.get("series_row_hidden") or 0) != next_hidden:
                        conn.execute(
                            "UPDATE case_manager_cases SET series_row_hidden=?,updated_at=? WHERE id=?",
                            (next_hidden, stamp, child_id),
                        )
                elif operation == "add_milestone":
                    item = payload.get("milestone") or {}
                    existing = [_row(r) for r in conn.execute("SELECT * FROM case_manager_milestones WHERE case_id=? ORDER BY sort_order,id", (child_id,)).fetchall()]
                    replace_milestones(conn, child_id, [*existing, item])
                    if payload.get("sync_stage") and _text(payload.get("current_stage")):
                        conn.execute("UPDATE case_manager_cases SET current_stage=?,updated_at=? WHERE id=?", (_text(payload.get("current_stage")), stamp, child_id))
                elif operation in {"add_todo", "add_hearing"}:
                    child = require_case(conn, child_id, "series_child")
                    if operation == "add_todo":
                        conn.execute("""INSERT INTO case_manager_todos(case_id,title,todo_title,remind_at,notes,status,created_at,updated_at,source_key)
                            VALUES (?,?,?,?,?,'pending',?,?,?)""", (child_id, child["title"], _text(payload.get("todo_title")), _text(payload.get("remind_at")), _text(payload.get("notes")), stamp, stamp, uuid.uuid4().hex))
                    else:
                        conn.execute("""INSERT INTO case_manager_hearings(case_id,title,reminder_type,hearing_at,location,case_no,court,court_contact,party_contact,notes,created_at,updated_at,source_key)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (child_id, child["title"], _text(payload.get("reminder_type")) or "开庭", _text(payload.get("hearing_at")), _text(payload.get("location")), _text(payload.get("case_no")), _text(payload.get("court")), _text(payload.get("court_contact")), _text(payload.get("party_contact")), _text(payload.get("notes")), stamp, stamp, uuid.uuid4().hex))
                        sync_hearing_case_numbers(conn, {**payload, "case_id": child_id})
                elif operation in BULK_LIFECYCLE_STATUS:
                    next_status = BULK_LIFECYCLE_STATUS[operation]
                    pre = _text(before.get("source_status")) or "active"
                    if pre != next_status:
                        deleted_at = stamp if next_status == "deleted" else ""
                        archived_at = stamp if next_status == "archived" else ""
                        conn.execute("UPDATE case_manager_cases SET source_status=?,pre_delete_status=?,deleted_at=?,archived_at=?,updated_at=? WHERE id=?", (next_status, pre if next_status == "deleted" else _text(before.get("pre_delete_status")), deleted_at, archived_at, stamp, child_id))
                    if operation != "restore":
                        conn.execute("UPDATE case_manager_cases SET pinned=0 WHERE id=?", (child_id,))
                else:
                    raise HTTPException(status_code=400, detail="无效的批量操作")
                audit(conn, child_id, "updated", f"批量操作：{operation}", batch_id=batch_id)
            if operation == "restore" and (affected_ids or (preview and preview["series_changes"])):
                conn.execute("UPDATE case_manager_cases SET source_status='active',archived_at='',deleted_at='',updated_at=? WHERE id=? AND case_kind='series'", (stamp, series_id))
            summary: Dict[str, Any] = {"count": len(ids), "payload": payload}
            result: Dict[str, Any] = {"ok": True, "batch_id": batch_id, "count": len(ids)}
            if receipt is not None:
                summary.update(preview_receipt=receipt, changed_count=len(affected_ids))
                result["changed_count"] = len(affected_ids)
            conn.execute("INSERT INTO case_manager_series_batches(batch_id,series_case_id,operation,summary_json,created_at) VALUES (?,?,?,?,?)", (batch_id, series_id, operation, _json(summary), stamp))
            if affected_ids or (preview and preview["series_changes"]):
                audit(conn, series_id, "updated", f"对子案执行批量操作：{operation}（{len(affected_ids)}案）", batch_id=batch_id)
            conn.commit()
        return result, affected_ids

    @app.post("/api/case-manager/series/{series_id}/children/bulk")
    async def bulk_children(series_id: int, request: Request):
        body = await request.json()
        result, affected_ids = await run_in_threadpool(apply_bulk_children, series_id, body)
        operation = _text(body.get("operation"))
        if affected_ids and operation in BULK_LIFECYCLE_STATUS:
            await run_in_threadpool(sync_lifecycle_calendar, affected_ids, operation)
        return result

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

    def workbook_payload(workbook: Any) -> Dict[str, Any]:
        result: Dict[str, Any] = {"series": {}, "children": [], "parties": [], "case_numbers": [], "claims": [], "milestones": []}
        errors: List[Dict[str, Any]] = []
        sheet_map = {"系列信息": "series", "子案件": "children", "当事人": "parties", "案号": "case_numbers", "请求项": "claims", "进度节点": "milestones"}
        headers = {
            "children": ["子案编号", "子案名称", "案件类型", "当前阶段", "案情模式", "案情差异", "合同模式", "合同差异", "其他差异", "侧重点", "备忘"],
            "parties": ["子案编号", "类别", "诉讼地位", "名称", "统一社会信用代码"],
            "case_numbers": ["子案编号", "性质", "案号", "受理机构", "承办人联系方式", "一审立案时间", "一审判决送达时间", "二审立案时间", "二审判决生效时间"],
            "claims": ["子案编号", "共同请求编号", "处理方式", "请求编号", "请求内容", "金额", "币种", "计算口径", "依据", "备注"],
            "milestones": ["子案编号", "节点类型", "标题", "状态", "时间", "备注"],
        }
        if "系列信息" in workbook.sheetnames:
            ws = workbook["系列信息"]
            for row in ws.iter_rows(min_row=2, values_only=True):
                if row and row[0]:
                    result["series"] = {"title": _text(row[0]), "case_type": _text(row[1] if len(row) > 1 else ""), "common_facts": _text(row[2] if len(row) > 2 else ""), "common_contract_terms": _text(row[3] if len(row) > 3 else ""), "series_memo": _text(row[4] if len(row) > 4 else "")}
                    break
        for sheet_name, key in sheet_map.items():
            if key == "series" or sheet_name not in workbook.sheetnames:
                continue
            ws = workbook[sheet_name]
            actual = [_text(cell.value) for cell in ws[1]]
            missing = [name for name in headers[key] if name not in actual]
            if missing:
                errors.append({"sheet": sheet_name, "row": 1, "message": f"缺少列：{'、'.join(missing)}"})
                continue
            positions = {name: actual.index(name) for name in headers[key]}
            for row_number, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
                if not any(value not in (None, "") for value in values):
                    continue
                record = {name: values[index] if index < len(values) else "" for name, index in positions.items()}
                result[key].append(record)
                if key == "children" and not (_text(record["子案编号"]) and _text(record["子案名称"])):
                    errors.append({"sheet": sheet_name, "row": row_number, "message": "子案编号和子案名称不能为空"})
        codes = [_text(item["子案编号"]) for item in result["children"]]
        duplicates = sorted({code for code in codes if code and codes.count(code) > 1})
        if duplicates:
            errors.append({"sheet": "子案件", "row": 0, "message": f"子案编号重复：{'、'.join(duplicates)}"})
        result["errors"] = errors
        return result

    def generic_workbook_payload(workbook: Any) -> Dict[str, Any]:
        preferred = next(
            (name for name in ("系列案件总表", "系列子案主表") if name in workbook.sheetnames),
            workbook.sheetnames[0],
        )
        worksheet = workbook[preferred]
        best_row = 1
        best_score = -1
        if preferred == "系列案件总表" and worksheet.auto_filter.ref:
            _, best_row, _, _ = range_boundaries(worksheet.auto_filter.ref)
        else:
            for row_number in range(1, min(15, worksheet.max_row) + 1):
                values = [_text(cell.value) for cell in worksheet[row_number]]
                nonempty = sum(1 for value in values if value)
                semantic = sum(2 for value in values if _header_builtin(value))
                score = nonempty + semantic
                if nonempty >= 2 and score > best_score:
                    best_score, best_row = score, row_number
        headers = [_text(cell.value) for cell in worksheet[best_row]]
        columns: List[Dict[str, Any]] = []
        seen: set[str] = set()
        default_by_key = {item["key"]: item for item in DEFAULT_SERIES_COLUMNS}
        for index, label in enumerate(headers):
            if not label:
                continue
            builtin = _header_builtin(label)
            if not builtin:
                compact = label.replace(" ", "")
                if not any(item.get("key") == "display_name" for item in columns) and any(token in compact for token in ("姓名", "名称", "房号", "铺号")):
                    builtin = "display_name"
            key = builtin or _custom_key(label)
            if key in seen:
                key = _custom_key(f"{label}-{index}")
                builtin = ""
            seen.add(key)
            base = dict(default_by_key.get(builtin) or {})
            party_like = any(token in label for token in ("原告", "被告", "申请人", "被申请人", "第三人", "执行人", "业主", "购房人", "承租人", "出租人"))
            source = base.get("source") or ("parties" if party_like else "custom")
            semantic_type = "amount" if _is_amount_header(label) and builtin != "claim_totals" else ""
            field_type = "amount" if semantic_type else (base.get("field_type") or ("lookup" if party_like else "text"))
            columns.append({
                "key": key, "label": label, "field_type": field_type, "source": source,
                "width": base.get("width", max(110, min(240, len(label) * 22))), "excel_index": index,
                "recognized_as": builtin or ("金额列（自动汇总）" if semantic_type else "自定义列"),
                "semantic_type": semantic_type, "currency": "CNY",
            })
        if not columns:
            return {"generic": True, "sheet": preferred, "header_row": best_row, "columns": [], "generic_rows": [], "errors": [{"sheet": preferred, "row": best_row, "message": "没有识别到表头"}]}
        keys = {item["key"] for item in columns}
        has_stable_key = "series_code" in keys
        if "series_code" not in keys:
            columns.insert(0, {**DEFAULT_SERIES_COLUMNS[0], "excel_index": -1, "recognized_as": "自动生成"})
        if "display_name" not in keys:
            columns.insert(1, {**DEFAULT_SERIES_COLUMNS[1], "excel_index": -1, "recognized_as": "自动生成"})
        rows: List[Dict[str, Any]] = []
        missing_stable_key_rows: List[int] = []
        for row_number, values in enumerate(worksheet.iter_rows(min_row=best_row + 1, values_only=True), start=best_row + 1):
            if not any(value not in (None, "") for value in values):
                continue
            item: Dict[str, Any] = {"_row": row_number}
            for column in columns:
                index = int(column.get("excel_index", -1))
                if index >= 0:
                    item[column["key"]] = _text(values[index] if index < len(values) else "")
            if not _text(item.get("series_code")):
                if has_stable_key:
                    missing_stable_key_rows.append(row_number)
                item["series_code"] = f"{len(rows) + 1:03d}"
            if not _text(item.get("display_name")):
                candidate = next((_text(item.get(column["key"])) for column in columns if int(column.get("excel_index", -1)) >= 0 and _text(item.get(column["key"]))), "")
                item["display_name"] = candidate or f"第{row_number}行子案"
            rows.append(item)
        errors: List[Dict[str, Any]] = []
        codes = [item["series_code"] for item in rows]
        duplicates = sorted({code for code in codes if codes.count(code) > 1})
        if duplicates:
            errors.append({"sheet": preferred, "row": 0, "message": f"识别到重复编号：{'、'.join(duplicates)}"})
        return {
            "generic": True, "sheet": preferred, "header_row": best_row, "columns": columns,
            "generic_rows": rows, "errors": errors, "has_stable_key": has_stable_key,
            "missing_stable_key_rows": missing_stable_key_rows,
        }

    def generic_row_to_child(row: Dict[str, Any], columns: List[Dict[str, Any]], index: int) -> Dict[str, Any]:
        child: Dict[str, Any] = {}
        for key in EDITABLE_CASE_FIELDS:
            if key in row:
                child[key] = row.get(key)
        child["series_code"] = _text(row.get("series_code")) or f"{index + 1:03d}"
        child["display_name"] = _text(row.get("display_name")) or f"第{index + 1}个子案"
        if "clients" in row or "opponents" in row:
            parties: List[Dict[str, Any]] = []
            for field, group, role in (("clients", "client", "委托人"), ("opponents", "other", "对方当事人")):
                names = _text(row.get(field)).replace("，", "、").replace(",", "、").split("、")
                parties.extend({"party_group": group, "role": role, "name": name.strip()} for name in names if name.strip())
            child["parties"] = parties
        if "case_no" in row or "court" in row:
            child["case_numbers"] = [{"case_no": _text(row.get("case_no")), "court": _text(row.get("court"))}]
        child["custom_values"] = {
            column["key"]: row.get(column["key"], "")
            for column in columns if column["key"] not in BUILTIN_COLUMN_KEYS
        }
        return child

    def generic_import_diff(conn: Any, series_id: int, parsed: Dict[str, Any]) -> Dict[str, Any]:
        """Compare an uploaded main sheet with the current non-deleted child rows."""
        columns = parsed.get("columns") or []
        rows = parsed.get("generic_rows") or []
        comparable_columns = [
            column for column in columns
            if column.get("field_type") != "readonly" and column.get("source") != "derived"
        ]
        current_children = [_row(row) for row in conn.execute(
            """SELECT * FROM case_manager_cases
               WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted'
               ORDER BY series_order,id""",
            (series_id,),
        ).fetchall()]
        current_by_code: Dict[str, Dict[str, Any]] = {}
        for child in current_children:
            current_by_code[_text(child.get("series_code"))] = child_summary(conn, child)

        def value_for(item: Dict[str, Any], column: Dict[str, Any]) -> str:
            key = _text(column.get("key"))
            if key in item:
                return _text(item.get(key))
            return _text((item.get("custom_values") or {}).get(key))

        def field_changes(before: Dict[str, Any], after: Dict[str, Any]) -> List[Dict[str, str]]:
            changes: List[Dict[str, str]] = []
            for column in comparable_columns:
                old_value = value_for(before, column)
                new_value = value_for(after, column)
                if old_value != new_value:
                    changes.append({
                        "key": _text(column.get("key")), "label": _text(column.get("label")),
                        "before": old_value, "after": new_value,
                    })
            return changes

        incoming_by_code: Dict[str, Dict[str, Any]] = {}
        changes: List[Dict[str, Any]] = []
        for row in rows:
            code = _text(row.get("series_code"))
            incoming_by_code[code] = row
            current = current_by_code.get(code)
            if current is None:
                changes.append({
                    "type": "added", "code": code, "name": _text(row.get("display_name")),
                    "fields": [
                        {"key": _text(column.get("key")), "label": _text(column.get("label")),
                         "before": "", "after": value_for(row, column)}
                        for column in comparable_columns if value_for(row, column)
                    ],
                })
                continue
            fields = field_changes(current, row)
            if fields:
                changes.append({"type": "updated", "code": code, "name": _text(row.get("display_name")) or _text(current.get("display_name")), "fields": fields})

        deleted = []
        if parsed.get("has_stable_key"):
            for code, current in current_by_code.items():
                if code and code not in incoming_by_code:
                    deleted.append({
                        "type": "deleted", "code": code,
                        "name": _text(current.get("display_name")), "fields": [],
                    })
            changes.extend(deleted)
        summary = {
            "added": sum(1 for item in changes if item["type"] == "added"),
            "updated": sum(1 for item in changes if item["type"] == "updated"),
            "deleted": sum(1 for item in changes if item["type"] == "deleted"),
            "unchanged": max(0, len(current_by_code) - sum(1 for item in changes if item["type"] in {"updated", "deleted"})),
            "before": len(current_by_code),
            "after": len(rows),
        }
        return {
            "summary": summary,
            "changes": changes[:300],
            "truncated": len(changes) > 300,
            "deletions_enabled": bool(parsed.get("has_stable_key")),
        }

    def smart_workbook_payload(workbook: Any) -> Dict[str, Any]:
        if "系列案件总表" in workbook.sheetnames or "系列子案主表" in workbook.sheetnames:
            return generic_workbook_payload(workbook)
        if "子案件" in workbook.sheetnames:
            expected = {"子案编号", "子案名称", "案件类型", "当前阶段", "案情模式", "案情差异", "合同模式", "合同差异", "其他差异", "侧重点", "备忘"}
            actual = {_text(cell.value) for cell in workbook["子案件"][1]}
            if expected.issubset(actual):
                return workbook_payload(workbook)
        return generic_workbook_payload(workbook)

    @app.post("/api/case-manager/series-create/import-preview")
    async def preview_initial_series_import(file: UploadFile = File(...)):
        try:
            data = await file.read()
            workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
            parsed = generic_workbook_payload(workbook)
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
            workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
            parsed = smart_workbook_payload(workbook)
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
        workbook = openpyxl.Workbook()
        table_columns = _profile_columns(data.get("profile") or {})
        visible_children = [child for child in children if child.get("source_status") != "deleted"]
        main_sheet = workbook.active
        main_sheet.title = "系列案件总表"
        main_sheet.sheet_properties.tabColor = "A63D35"
        main_sheet.sheet_view.showGridLines = False
        main_sheet.sheet_view.zoomScale = 90

        title_fill = PatternFill("solid", fgColor="A63D35")
        section_fill = PatternFill("solid", fgColor="F3E7E5")
        label_fill = PatternFill("solid", fgColor="F7F3F2")
        header_fill = PatternFill("solid", fgColor="273449")
        white_font = Font(name="微软雅黑", color="FFFFFF", bold=True)
        title_font = Font(name="微软雅黑", color="FFFFFF", bold=True, size=16)
        label_font = Font(name="微软雅黑", color="6B3A35", bold=True, size=10)
        body_font = Font(name="微软雅黑", color="172033", size=10)
        light_side = Side(style="thin", color="D9DEE7")
        medium_side = Side(style="medium", color="B8C0CC")
        cell_border = Border(left=light_side, right=light_side, top=light_side, bottom=light_side)
        section_border = Border(left=medium_side, right=medium_side, top=medium_side, bottom=medium_side)
        max_columns = max(len(table_columns), 8)
        last_summary_col = get_column_letter(max_columns)

        def style_merged_row(row: int, fill: PatternFill, border: Border) -> None:
            for column_index in range(1, max_columns + 1):
                cell = main_sheet.cell(row=row, column=column_index)
                cell.fill = fill
                cell.border = border

        main_sheet.merge_cells(f"A1:{last_summary_col}1")
        main_sheet["A1"] = f"{data['title']}｜系列案件总表"
        main_sheet["A1"].fill = title_fill
        main_sheet["A1"].font = title_font
        main_sheet["A1"].alignment = Alignment(horizontal="left", vertical="center")
        style_merged_row(1, title_fill, Border())
        main_sheet.row_dimensions[1].height = 34

        stats = data.get("stats") or {}
        total_texts = []
        for currency, raw_amount in (stats.get("claim_totals") or {}).items():
            try:
                amount_text = format(Decimal(_text(raw_amount)), ",.2f")
            except InvalidOperation:
                amount_text = _text(raw_amount)
            symbol = {"CNY": "¥", "USD": "$", "HKD": "HK$", "EUR": "€"}.get(currency, "")
            total_texts.append(f"{currency} {symbol}{amount_text}".strip())
        request_total = "；".join(total_texts) or "—"
        summary_pairs = [
            ("系列名称", data.get("title", "")),
            ("案由", data.get("case_type", "") or "—"),
            ("子案总数", stats.get("total", 0)),
            ("在办", stats.get("active", 0)),
            ("已归档", stats.get("archived", 0)),
            ("垃圾站", stats.get("deleted", 0)),
            ("逾期事项", stats.get("overdue", 0)),
            ("未来7日", stats.get("next_7_days", 0)),
        ]
        for index, (label, value) in enumerate(summary_pairs):
            row = 3 + index // 4
            column = 1 + (index % 4) * 2
            label_cell = main_sheet.cell(row=row, column=column, value=label)
            value_cell = main_sheet.cell(row=row, column=column + 1, value=value)
            label_cell.fill = label_fill
            label_cell.font = label_font
            value_cell.font = Font(name="微软雅黑", color="172033", bold=True, size=10)
            for cell in (label_cell, value_cell):
                cell.border = cell_border
                cell.alignment = Alignment(vertical="center", wrap_text=True)
        main_sheet.row_dimensions[3].height = 26
        main_sheet.row_dimensions[4].height = 26

        amount_note = "、".join(stats.get("amount_columns") or [])
        amount_note = f"按主表金额列（{amount_note}）汇总" if amount_note else "按有效请求项汇总"
        main_sheet["A6"] = "请求金额"
        main_sheet["A6"].fill = section_fill
        main_sheet["A6"].font = label_font
        main_sheet["A6"].border = section_border
        main_sheet.merge_cells(f"B6:{last_summary_col}6")
        main_sheet["B6"] = f"{request_total}　·　{amount_note}"
        main_sheet["B6"].font = Font(name="微软雅黑", color="A63D35", bold=True, size=11)
        main_sheet["B6"].alignment = Alignment(vertical="center", wrap_text=True)
        for column_index in range(2, max_columns + 1):
            main_sheet.cell(row=6, column=column_index).border = section_border
        main_sheet.row_dimensions[6].height = 30

        narrative_rows = (
            (8, "共同基本案情", data["profile"].get("common_facts", "")),
            (10, "共同合同条款", data["profile"].get("common_contract_terms", "")),
            (12, "系列备忘", data["profile"].get("series_memo", "")),
        )
        for row, label, value in narrative_rows:
            main_sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=max_columns)
            main_sheet.cell(row=row, column=1, value=label).fill = section_fill
            main_sheet.cell(row=row, column=1).font = label_font
            main_sheet.cell(row=row, column=1).alignment = Alignment(vertical="center")
            style_merged_row(row, section_fill, section_border)
            main_sheet.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=max_columns)
            value_cell = main_sheet.cell(row=row + 1, column=1, value=_text(value) or "暂无记录")
            value_cell.font = body_font
            value_cell.alignment = Alignment(vertical="top", wrap_text=True)
            style_merged_row(row + 1, PatternFill(fill_type=None), section_border)
            main_sheet.row_dimensions[row].height = 22
            main_sheet.row_dimensions[row + 1].height = min(72, max(28, 18 * ((len(_text(value)) // 90) + 1)))

        table_header_row = 15
        for column_index, column in enumerate(table_columns, start=1):
            cell = main_sheet.cell(row=table_header_row, column=column_index, value=column["label"])
            cell.fill = header_fill
            cell.font = white_font
            cell.border = cell_border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        main_sheet.row_dimensions[table_header_row].height = 30

        for child in visible_children:
            parties = child.get("parties") or []
            numbers = child.get("case_numbers") or []
            milestones = child.get("milestones") or []
            complete = [item for item in milestones if item.get("milestone_status") == "completed"]
            planned = [item for item in milestones if item.get("milestone_status") == "planned"]
            values = {
                **child,
                "display_name": child.get("display_name") or child.get("series_display_name") or "",
                "clients": "、".join(_text(item.get("name")) for item in parties if item.get("party_group") == "client" and _text(item.get("name"))),
                "opponents": "、".join(_text(item.get("name")) for item in parties if item.get("party_group") != "client" and _text(item.get("name"))),
                "case_no": "\n".join(_text(item.get("case_no")) for item in numbers if _text(item.get("case_no"))),
                "court": "\n".join(_text(item.get("court")) for item in numbers if _text(item.get("court"))),
                "latest_milestone": _text((complete[-1] if complete else {}).get("title")),
                "next_milestone": _text((planned[0] if planned else {}).get("title")),
                "claim_totals": "；".join(f"{currency} {amount}" for currency, amount in (child.get("claim_totals") or {}).items()),
            }
            values.update(child.get("custom_values") or {})
            output_row: List[Any] = []
            for column in table_columns:
                raw_value = values.get(column["key"], "")
                if column.get("semantic_type") == "amount":
                    _, parsed_amount = parse_table_amount(raw_value, _text(column.get("currency")) or "CNY")
                    raw_value = float(parsed_amount) if parsed_amount is not None else raw_value
                output_row.append(raw_value)
            main_sheet.append(output_row)

        last_data_row = max(table_header_row, main_sheet.max_row)
        for row in main_sheet.iter_rows(min_row=table_header_row + 1, max_row=last_data_row, max_col=len(table_columns)):
            wrapped_lines = 1
            for index, cell in enumerate(row):
                column = table_columns[index]
                cell.font = body_font
                cell.border = cell_border
                cell.alignment = Alignment(
                    horizontal="right" if column.get("semantic_type") == "amount" else "left",
                    vertical="top",
                    wrap_text=True,
                )
                if column.get("semantic_type") == "amount" and isinstance(cell.value, (int, float, Decimal)):
                    cell.number_format = '#,##0.00'
                text_length = len(_text(cell.value))
                wrapped_lines = max(wrapped_lines, min(10, (text_length // max(10, int(column.get("width", 150)) // 8)) + 1))
            main_sheet.row_dimensions[row[0].row].height = min(180, max(24, wrapped_lines * 18))

        for column_index, column in enumerate(table_columns, start=1):
            width = max(11, min(48, int(column.get("width") or 150) / 7.2))
            main_sheet.column_dimensions[get_column_letter(column_index)].width = width
        main_sheet.auto_filter.ref = f"A{table_header_row}:{get_column_letter(len(table_columns))}{last_data_row}"
        settings = data.get("profile", {}).get("table_settings") or DEFAULT_TABLE_SETTINGS
        freeze_columns = min(max(int(settings.get("freeze_columns", 2)), 0), len(table_columns))
        freeze_rows = min(max(int(settings.get("freeze_rows", 0)), 0), len(visible_children))
        main_sheet.freeze_panes = main_sheet.cell(row=table_header_row + 1 + freeze_rows, column=freeze_columns + 1)
        main_sheet.print_title_rows = f"{table_header_row}:{table_header_row}"
        main_sheet.print_area = f"A1:{get_column_letter(max(len(table_columns), 8))}{last_data_row}"
        main_sheet.page_setup.orientation = "landscape"
        main_sheet.page_setup.fitToWidth = 1
        main_sheet.page_setup.fitToHeight = 0
        main_sheet.sheet_properties.pageSetUpPr.fitToPage = True
        main_sheet.sheet_properties.outlinePr.summaryBelow = True

        first = workbook.create_sheet("系列信息")
        first.append(["系列名称", "案件类型", "共同基本案情", "共同合同条款", "系列备忘"])
        first.append([data["title"], data.get("case_type", ""), data["profile"].get("common_facts", ""), data["profile"].get("common_contract_terms", ""), data["profile"].get("series_memo", "")])
        specs = {
            "子案件": ["子案编号", "子案名称", "案件类型", "当前阶段", "案情模式", "案情差异", "合同模式", "合同差异", "其他差异", "侧重点", "备忘"],
            "当事人": ["子案编号", "类别", "诉讼地位", "名称", "统一社会信用代码"],
            "案号": ["子案编号", "性质", "案号", "受理机构", "承办人联系方式", "一审立案时间", "一审判决送达时间", "二审立案时间", "二审判决生效时间"],
            "请求项": ["子案编号", "共同请求编号", "处理方式", "请求编号", "请求内容", "金额", "币种", "计算口径", "依据", "备注"],
            "进度节点": ["子案编号", "节点类型", "标题", "状态", "时间", "备注"],
        }
        sheets = {}
        for name, headers in specs.items():
            sheets[name] = workbook.create_sheet(name)
            sheets[name].append(headers)
        common_code_by_id = {int(claim["id"]): claim.get("claim_code", "") for claim in data.get("common_claims") or []}
        for claim in data.get("common_claims") or []:
            sheets["请求项"].append(["", claim.get("claim_code", ""), "common", claim.get("claim_code", ""), claim.get("claim_text", ""), claim.get("amount_text", ""), claim.get("currency", ""), claim.get("calculation_basis", ""), claim.get("legal_basis", ""), claim.get("notes", "")])
        for child in children:
            code = child.get("series_code", "")
            sheets["子案件"].append([code, child.get("display_name", ""), child.get("case_type", ""), child.get("current_stage", ""), child.get("facts_mode", ""), child.get("facts_difference", ""), child.get("contract_mode", ""), child.get("contract_difference", ""), child.get("other_differences", ""), child.get("case_focus", ""), child.get("memo", "")])
            for party in child["parties"]:
                sheets["当事人"].append([code, "委托人" if party.get("party_group") == "client" else "其他当事人", party.get("role", ""), party.get("name", ""), party.get("credit_code", "")])
            for item in child["case_numbers"]:
                sheets["案号"].append([code, item.get("number_type", ""), item.get("case_no", ""), item.get("court", ""), item.get("handler_contact", ""), item.get("first_filing_at", ""), item.get("first_judgment_served_at", ""), item.get("second_filing_at", ""), item.get("second_judgment_effective_at", "")])
            for claim in child["claims"]:
                sheets["请求项"].append([code, common_code_by_id.get(int(claim.get("parent_claim_id") or 0), ""), claim.get("claim_mode", ""), claim.get("claim_code", ""), claim.get("claim_text", ""), claim.get("amount_text", ""), claim.get("currency", ""), claim.get("calculation_basis", ""), claim.get("legal_basis", ""), claim.get("notes", "")])
            for item in child["milestones"]:
                sheets["进度节点"].append([code, item.get("milestone_type", ""), item.get("title", ""), item.get("milestone_status", ""), item.get("happened_at", ""), item.get("notes", "")])
        for sheet in workbook.worksheets[1:]:
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            sheet.sheet_state = "veryHidden"
        workbook.active = 0
        output = io.BytesIO()
        workbook.save(output)
        output.seek(0)
        filename = f"系列案件-{data['title']}.xlsx"
        return StreamingResponse(
            output,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
        )

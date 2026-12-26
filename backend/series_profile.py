"""Series field definitions and normalization of stored profile and cell settings."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, List

from .series_table_editing import sanitize_table_metadata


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


def _text(value: Any) -> str:
    return str(value or "").strip()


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

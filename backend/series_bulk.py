"""Preview and commit selected series child edits, with per-application receipts."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .case_manager_values import now_iso as _now, row_dict as _row
from .hearing_case_numbers import hearing_case_number_updates, sync_hearing_case_numbers
from .series_profile import _json, _text
from .series_queries import require_case
from .series_records import (
    CLAIM_MODES, MILESTONE_STATUSES, replace_case_numbers, replace_claims, replace_milestones, replace_parties,
)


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


def register_series_bulk_routes(
    app: Any, get_db: Callable[[], Any], *,
    audit: Callable[..., None], sync_lifecycle_calendar: Callable[[Iterable[int], str], None],
) -> None:
    bulk_preview_secret = secrets.token_bytes(32)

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

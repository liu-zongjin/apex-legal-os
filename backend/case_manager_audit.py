"""Case history labels, change detection and transaction-local audit writes."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from .case_manager_values import now_iso, row_dict


CASE_AUDIT_LABELS = {
    "title": "案件名称",
    "case_type": "案件类型",
    "current_stage": "当前阶段",
    "court_contact": "裁判机关经办人联系方式",
    "party_contact": "委托方及对方当事人联系方式",
    "memo": "备忘录",
    "parties": "当事人",
    "case_numbers": "案号及审理节点",
    "source_status": "案件状态",
    "pinned": "置顶状态",
}
ENTITY_AUDIT_FIELDS = {
    "todo": {
        "todo_title": "待办事项",
        "remind_at": "提醒时间",
        "recurrence": "重复提醒",
        "status": "状态",
        "completed_at": "完成时间",
        "notes": "备注",
    },
    "hearing": {
        "reminder_type": "类型",
        "hearing_at": "开庭时间",
        "location": "开庭地点",
        "case_no": "案号",
        "court": "受理机构",
        "court_contact": "裁判机关经办人联系方式",
        "party_contact": "委托方及对方联系方式",
        "notes": "备注",
    },
    "preservation": {
        "preservation_type": "类型",
        "asset_content": "保全财产内容",
        "start_at": "起算时间",
        "deadline_at": "截止时间",
        "period_years": "期限（年）",
        "notes": "备注",
    },
    "appeal": {
        "appeal_type": "类型",
        "start_at": "起算时间",
        "period_days": "期限（天）",
        "deadline_at": "截止时间",
        "case_no": "案号",
        "court": "受理机构",
        "court_contact": "裁判机关经办人联系方式",
        "party_contact": "委托方及对方联系方式",
        "notes": "备注",
    },
}
ENTITY_AUDIT_NAMES = {
    "case": "案件",
    "todo": "待办事项",
    "hearing": "开庭提醒",
    "preservation": "财产保全",
    "appeal": "上诉/异议期",
}


def audit_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (dict, list)):
        if not value:
            return ""
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value).strip()


def case_audit_state(conn, case_id: int) -> Dict[str, Any]:
    case = row_dict(conn.execute("SELECT * FROM case_manager_cases WHERE id=?", (case_id,)).fetchone())
    if not case:
        return {}
    parties = [
        row_dict(r) for r in conn.execute(
            "SELECT party_group,role,name,credit_code FROM case_manager_parties WHERE case_id=? ORDER BY sort_order,id",
            (case_id,),
        ).fetchall()
    ]
    case_numbers = [
        row_dict(r) for r in conn.execute(
            """SELECT number_type,case_no,court,first_filing_at,first_judgment_served_at,
                      second_filing_at,second_judgment_effective_at
               FROM case_manager_case_numbers WHERE case_id=? ORDER BY sort_order,id""",
            (case_id,),
        ).fetchall()
    ]
    return {
        "title": case.get("title") or "",
        "case_type": case.get("case_type") or "",
        "current_stage": case.get("current_stage") or "",
        "court_contact": case.get("court_contact") or "",
        "party_contact": case.get("party_contact") or "",
        "memo": case.get("memo") or "",
        "parties": parties,
        "case_numbers": case_numbers,
        "source_status": case.get("source_status") or "active",
        "pinned": bool(case.get("pinned")),
    }


def add_audit_log(
    conn,
    case_id: int,
    entity_type: str,
    entity_id: int,
    action: str,
    summary: str,
    before: Optional[Dict[str, Any]] = None,
    after: Optional[Dict[str, Any]] = None,
    labels: Optional[Dict[str, str]] = None,
    created_at: str = "",
) -> None:
    if not case_id:
        return  # Ordinary todos have no owning case audit timeline.
    before = before or {}
    after = after or {}
    labels = labels or {}
    changes = []
    keys = list(labels.keys()) if labels else list(dict.fromkeys([*before.keys(), *after.keys()]))
    for key in keys:
        old = audit_text(before.get(key))
        new = audit_text(after.get(key))
        if old == new:
            continue
        changes.append({
            "field": key,
            "label": labels.get(key) or key,
            "before": old,
            "after": new,
        })
    if action == "updated" and not changes:
        return
    conn.execute(
        """INSERT INTO case_manager_audit_logs
           (case_id, entity_type, entity_id, action, summary, changes_json, actor, created_at)
           VALUES (?, ?, ?, ?, ?, ?, '本机用户', ?)""",
        (
            case_id,
            entity_type,
            int(entity_id or 0),
            action,
            summary,
            json.dumps(changes, ensure_ascii=False),
            created_at or now_iso(),
        ),
    )


def audit_row(conn, table: str, item_id: int) -> Dict[str, Any]:
    if not item_id:
        return {}
    return row_dict(conn.execute(f"SELECT * FROM {table} WHERE id=?", (item_id,)).fetchone())

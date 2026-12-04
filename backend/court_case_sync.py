"""Case detail projection and local field sync planning for Court Online."""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from .court_online_store import _json, _parse_hearing_at
from .judicial_delivery_parsing import judgment_stage
from .judicial_sms_parsing import normalize_case_no


def build_court_case_payload(conn: Any, row: Any) -> dict[str, Any]:
    """把一条“我的案件”官网记录解析为统一的详情字典。

    详情展示（court_case_detail）与“同步到案件”（sync-plan / sync）共用，
    保证同一官网记录解析出的字段一致。
    """
    item = dict(row)
    linked_title = ""
    if item.get("linked_case_id"):
        hit = conn.execute("SELECT title FROM case_manager_cases WHERE id=?", (item["linked_case_id"],)).fetchone()
        linked_title = str(hit[0] or "") if hit else ""
    try:
        raw = json.loads(item.get("raw_json") or "{}")
    except json.JSONDecodeError:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}

    def local_date(value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        try:
            parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone()
            return parsed.strftime("%Y-%m-%d")
        except ValueError:
            return text[:10]

    def plain(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, (dict, list)):
            return _json(value)
        text = str(value).strip()
        return "" if text in ("None", "null", "0") and value not in (0, 0.0) else text

    case_number = plain(raw.get("cah") or item.get("case_number"))
    court_current = plain(raw.get("cfydmTranslateText"))
    court_from = plain(raw.get("cysfyTranslateText"))
    case_identifier = plain(raw.get("cajbh"))
    case_mark = plain(raw.get("cajbs"))
    if case_mark == case_identifier:
        case_mark = ""
    amount = ""
    try:
        raw_amount = float(raw.get("dlabdje") or 0)
    except (TypeError, ValueError):
        raw_amount = 0.0
    if raw_amount > 0:
        amount_text = f"{raw_amount:,.2f}".rstrip("0").rstrip(".")
        amount = f"¥ {amount_text}"
    hearing_at = plain(raw.get("dktsj") or raw.get("cktsj"))
    if hearing_at:
        hearing_at = _parse_hearing_at(hearing_at)

    mapped_keys = {
        "cah", "cajmc", "claay", "cywlx", "cywlxTranslateText", "cajlb", "cajlbTranslateText",
        "cfydm", "cfydmTranslateText", "cysfy", "cysfyTranslateText", "ccbr", "ccbrTranslateText",
        "ccbspt", "ccbsptTranslateText", "cajjzjd", "cajjzjdTranslateText", "cjafs", "cjafsTranslateText",
        "ccyr", "dlarq", "djarq", "dzhgxsj", "cusername", "dlabdje", "cajbh", "cajbs",
        "cysah", "dktsj", "cktsj", "dsxrq", "dcjsj", "csycx", "csycxTranslateText",
    }
    raw_fields: list[dict[str, str]] = []
    for key in sorted(raw):
        if key in mapped_keys:
            continue
        value = raw[key]
        if isinstance(value, (dict, list)):
            continue
        if value is None or str(value).strip() in ("", "None", "null"):
            continue
        raw_fields.append({"key": key, "value": plain(value)})

    return {
        "id": item["id"],
        "ajlb": item.get("ajlb") or "",
        "case_number": case_number or "",
        "case_name": plain(item.get("case_name") or raw.get("cajmc")) or "",
        "cause": plain(item.get("cause") or raw.get("claay")) or "",
        "business_type": plain(item.get("business_type") or raw.get("cywlxTranslateText")) or "",
        "stage": plain(item.get("stage") or raw.get("cajjzjdTranslateText")) or "",
        "adjudication": plain(item.get("adjudication") or raw.get("cjafsTranslateText")) or "",
        "department": plain(item.get("department") or raw.get("ccbsptTranslateText")) or "",
        "judge": plain(item.get("judge") or raw.get("ccbrTranslateText")) or "",
        "parties": plain(item.get("parties") or raw.get("ccyr")) or "",
        "filing_date": local_date(item.get("filing_date") or raw.get("dlarq")),
        "judgment_date": local_date(item.get("judgment_date") or raw.get("djarq")),
        "update_date": local_date(item.get("update_date") or raw.get("dzhgxsj")),
        "first_seen": local_date(item.get("first_seen")),
        "linked_case_id": item.get("linked_case_id") or 0,
        "linked_case_title": linked_title,
        "case_identifier": case_identifier,
        "case_mark": case_mark,
        "case_category": plain(raw.get("cajlbTranslateText")),
        "procedure": plain(raw.get("csycxTranslateText")),
        "original_number": plain(raw.get("cysah")),
        "current_court": court_current,
        "transfer_court": court_from if court_from != court_current else "",
        "hearing_at": hearing_at,
        "served_date": _judgment_service_date(conn, item.get("account_id") or "", case_number),
        "amount": amount,
        "account": plain(raw.get("cusername")),
        "record_time": local_date(raw.get("dcjsj")),
        "raw_fields": raw_fields,
    }


def _compact_case_no(value: Any) -> str:
    return re.sub(r"[\s（）()《》〈〉·.]", "", str(value or ""))


def _judgment_service_date(conn: Any, account_id: str, case_number: str) -> str:
    number = normalize_case_no(case_number)
    if not number:
        return ""
    records = conn.execute(
        """SELECT r.title,
                  CASE WHEN json_valid(r.raw_json) THEN json_extract(r.raw_json,'$.sdsj') END AS served_at,
                  a.filename
           FROM case_manager_court_online_records r
           LEFT JOIN case_manager_court_online_attachments a ON a.record_id=r.id
           WHERE r.kind='delivery' AND r.account_id=? AND r.delivery_status='2'
             AND r.case_number IN (?,?)""",
        (account_id, number, number.translate(str.maketrans("（）", "()"))),
    )
    dates = set()
    for record in records:
        if not any(judgment_stage("", name, [number])[1] == number
                   for name in (record["title"], record["filename"]) if name):
            continue
        try:
            served = dt.datetime.fromisoformat(str(record["served_at"] or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if served.tzinfo is not None:
            served = served.astimezone(dt.timezone(dt.timedelta(hours=8)))
        dates.add(served.date().isoformat())
    return next(iter(dates)) if len(dates) == 1 else ""


def _infer_instance(procedure: str, case_number: str) -> str:
    """按官网审理程序与案号判断本案属于一审还是二审。

    二审、终审、再审与二审案号归入二审列，其余按一审处理。
    """
    text = f"{procedure or ''} {case_number or ''}"
    if re.search(r"二审|第二审|终审|再审|(?:民|刑|行|知)(?:辖)?终", text):
        return "second"
    if re.search(r"一审|(?:民|刑|行|知)(?:辖)?初", text):
        return "first"
    return "first"


def _instance_label(instance: str) -> str:
    return "二审" if instance == "second" else "一审"


def build_court_case_sync_plan(conn: Any, payload: dict[str, Any], local: dict[str, Any]) -> dict[str, Any]:
    """智能检测官网案件可同步到本地案件的字段，生成待确认计划。

    审级判定：官网“审理程序”或案号中包含二审/终审/再审判为二审，
    其余按一审处理。案号记录定位：优先匹配规范化案号完全一致的本地
    案号记录；没有则选同一审级的第一条记录；无同审级记录时提示新建。
    """
    case_id = int(local.get("id") or 0)
    court_no = _compact_case_no(payload.get("case_number"))
    numbers = [dict(r) for r in conn.execute(
        "SELECT * FROM case_manager_case_numbers WHERE case_id=? ORDER BY sort_order,id",
        (case_id,),
    ).fetchall()] if case_id else []
    instance = _infer_instance(payload.get("procedure"), payload.get("case_number"))
    matched = False
    target = None
    if court_no and re.search(r"\d", court_no):
        for item in numbers:
            if _compact_case_no(item.get("case_no")) == court_no:
                target, matched = item, True
                break
    if target is None and numbers:
        want = _instance_label(instance)
        for item in numbers:
            if want in str(item.get("number_type") or ""):
                target = item
                break

    fields: list[dict[str, Any]] = []

    def add_field(key: str, label: str, source_label: str, source_value: str,
                  target_label: str, current_value: str, reason: str,
                  action: str = "") -> None:
        if not source_value:
            return
        if not action:
            if str(current_value or "").strip() == source_value:
                action = "same"
            elif str(current_value or "").strip():
                action = "overwrite"
            else:
                action = "new"
        fields.append({
            "key": key,
            "label": label,
            "source_label": source_label,
            "source_value": source_value,
            "target_label": target_label,
            "current_value": str(current_value or ""),
            "action": action,
            "reason": reason,
        })

    filing_key = "second_filing_at" if instance == "second" else "first_filing_at"
    judgment_key = "second_judgment_effective_at" if instance == "second" else "first_judgment_served_at"
    procedure_text = payload.get("procedure") or "未标注"
    add_field(
        "filing_at", f"{_instance_label(instance)}立案时间", "立案日期",
        payload.get("filing_date"), f"案号记录·{_instance_label(instance)}立案时间",
        (target or {}).get(filing_key),
        f"官网审理程序“{procedure_text}”判定为{_instance_label(instance)}案件",
    )
    add_field(
        "judgment_at", f"{_instance_label(instance)}判决送达时间", "电子送达时间",
        payload.get("served_date") if matched or not target else "",
        f"案号记录·{_instance_label(instance)}判决送达时间",
        (target or {}).get(judgment_key),
        "一张网已签收、案号一致的判决书送达记录",
    )
    add_field(
        "court", "承办法院", "承办法院",
        payload.get("current_court"), "案号记录·受理机构",
        (target or {}).get("court"), "官网记录的承办法院",
    )
    judge = payload.get("judge")
    if judge:
        current_contact = str(local.get("court_contact") or "")
        if f"姓名：{judge}" in current_contact:
            add_field("judge", "承办法官", "承办法官", judge,
                      "案件信息·裁判机关经办人（联系与备忘）", judge,
                      "官网记录的承办法官，已存在", action="same")
        else:
            add_field("judge", "承办法官", "承办法官", judge,
                      "案件信息·裁判机关经办人（联系与备忘）", current_contact or "（空）",
                      "官网记录的承办法官，追加到案件联系与备忘", action="append")

    return {
        "court_case": {
            "id": payload.get("id"),
            "case_number": payload.get("case_number") or "",
            "case_name": payload.get("case_name") or "",
            "procedure": payload.get("procedure") or "",
            "instance": instance,
            "instance_label": _instance_label(instance),
            "filing_date": payload.get("filing_date") or "",
            "judgment_date": payload.get("judgment_date") or "",
            "served_date": payload.get("served_date") or "",
            "current_court": payload.get("current_court") or "",
            "judge": judge or "",
        },
        "target": {
            "case_id": case_id,
            "case_title": local.get("title") or "",
            "number_row_id": (target or {}).get("id") or 0,
            "number_type": (target or {}).get("number_type") or "",
            "case_no": (target or {}).get("case_no") or "",
            "create_new": not bool(target),
            "matched_case_no": matched,
        },
        "fields": fields,
    }

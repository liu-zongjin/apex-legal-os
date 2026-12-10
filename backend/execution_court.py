"""Verified field preparation for application-for-enforcement drafts.

These helpers do not call the court, create drafts, or submit applications.
The one-click writer must first verify the official dictionaries and template.
"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException


EXECUTION_CASE_TYPE = "1501_000001-1002"
_MANUAL_CASE_NUMBER = re.compile(r"\([0-9]{4}\)(?:最高法|[\u4e00-\u9fa5])[0-9]{0,4}[\u4e00-\u9fa5]{1,4}[0-9]{1,10}(?:[-—][0-9]{1,10})?号")
EXECUTION_ROLES = {"applicants": "1501_100225-1", "respondents": "1501_100225-2"}
EXECUTION_PERSON_DOCUMENT_TYPES = {
    "居民身份证": ("1501_000015-1", "居民身份证"),
    "身份证": ("1501_000015-1", "居民身份证"),
    "公民身份号码": ("1501_000015-1", "居民身份证"),
    "港澳居民来往内地通行证": ("1501_000015-4", "港澳居民来往内地通行证"),
}
EXECUTION_TARGETS = {
    "金钱给付": ("1501_100279-1", "monetary_amount", "sqzxbdje"),
    "行为": ("1501_100279-3", "target_behavior", "sqzxbdxw"),
    "财产性权益": ("1501_100279-4", "target_property_rights", "sqzxbdccxql"),
    "动产": ("1501_100279-5", "target_movable", "sqzxbddc"),
    "不动产": ("1501_100279-6", "target_immovable", "sqzxbdbdc"),
}


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def resolve_basis_category(label: str, official_options: Any) -> tuple[str, str]:
    """Use an exact, unique court-returned category; never guess its code."""
    wanted = _text(label)
    if not wanted or not isinstance(official_options, list):
        raise HTTPException(422, "请核对执行依据类别和官网选项")
    matches = {
        (_text(item.get("value")), _text(item.get("text")))
        for item in official_options if isinstance(item, dict)
        and _text(item.get("text")) == wanted
        and re.fullmatch(r"1501_11400101-[0-9]+", _text(item.get("value")))
    }
    if len(matches) != 1:
        raise HTTPException(422, f"官网执行依据类别「{wanted}」未能唯一匹配，请核对")
    return next(iter(matches))


def build_execution_basis_updates(facts: dict[str, Any], draft: dict[str, Any],
                                  official_options: Any, linked_case: dict[str, Any] | None, *,
                                  manual_issuer: tuple[str, str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Mirror the portal's linked-case and manual-entry options for the effective basis."""
    from .automated_filing import _normalise_court_name

    draft_id = _text(draft.get("id"))
    court_id = _text(draft.get("fyid") or draft.get("fyId"))
    if not draft_id or not court_id or _text(draft.get("ajlx")) != EXECUTION_CASE_TYPE:
        raise HTTPException(409, "官网草稿的案件类型或法院信息不一致，请核对")

    expected_number = _text(facts.get("basis_document_number")) or _text(facts.get("basis_number"))
    issuer = _text(facts.get("basis_issuer"))
    original = {"layyId": draft_id, "fyId": court_id, "ysfyid": "", "ysajbh": "", "ysfymc": ""}
    if linked_case is not None:
        number = _text(linked_case.get("cah"))
        issuer_id = _text(linked_case.get("nfydm"))
        issuer_name = _text(linked_case.get("cfydmTranslateText"))
        case_id = _text(linked_case.get("cajbh"))
        case_identity = _text(linked_case.get("cajbs"))
        if not all((number, issuer_id, issuer_name, case_id, case_identity)):
            raise HTTPException(422, "官网关联案件信息不完整，请在官网核对")
        if _case_number(expected_number) != _case_number(number):
            raise HTTPException(422, "执行依据文书文号与官网关联案号不一致，请核对")
        if issuer and _normalise_court_name(issuer) != _normalise_court_name(issuer_name):
            raise HTTPException(422, "作出执行依据单位与该文号在官网对应的裁判法院不一致，请核对")
        original.update({"ysfyid": issuer_id, "ysajbh": case_id, "ysfymc": issuer_name, "ysajAjbs": case_identity})
    else:
        if manual_issuer is None:
            raise HTTPException(422, "请核对执行依据文书对应的作出执行依据单位")
        number = _manual_case_number(expected_number)
        issuer_id, issuer_name = manual_issuer
    original["ysajah"] = number
    code, label = resolve_basis_category(facts.get("basis_type", ""), official_options)
    basis = {"layyId": draft_id, "fyId": court_id, "zxyjlb": code, "zxyjmc": label,
             "zxyjAh": number, "jbjg": issuer_id, "jbjgMc": issuer_name}
    return original, basis


def build_execution_target_update(facts: dict[str, Any], basis: dict[str, Any]) -> dict[str, Any]:
    """Prepare the reviewed execution reason, request and target details."""
    reason, request = _text(facts.get("execution_reason")), _text(facts.get("request"))
    if not reason or not request:
        raise HTTPException(422, "请补充执行理由和执行请求")
    if len(reason) > 1000 or len(request) > 1000:
        raise HTTPException(422, "执行理由和执行请求分别不能超过 1000 字")
    labels = [item.strip() for item in re.split(r"[、,，;；\n]+", _text(facts.get("target_types"))) if item.strip()]
    if len(labels) != len(set(labels)) or any(label not in EXECUTION_TARGETS for label in labels):
        raise HTTPException(422, "请核对执行标的类型：金钱给付、行为、财产性权益、动产或不动产")
    payload = dict(basis)
    payload.update({"zxyjzw": reason, "zxqq": request,
                    "sqzxbdzl": ",".join(EXECUTION_TARGETS[label][0] for label in labels)})
    for label, (_, local_key, official_key) in EXECUTION_TARGETS.items():
        value = _text(facts.get(local_key))
        if label not in labels:
            if value:
                raise HTTPException(422, f"请先在执行标的类型中选择「{label}」")
            payload[official_key] = None if label == "金钱给付" else ""
            continue
        if not value:
            raise HTTPException(422, f"请补充「{label}」的执行标的信息")
        if label == "金钱给付":
            if not re.fullmatch(r"(?:0|[1-9]\d{0,12})(?:\.\d{1,2})?", value):
                raise HTTPException(422, "请核对申请执行标的金额（最多两位小数）")
            try:
                if Decimal(value) < 0:
                    raise HTTPException(422, "申请执行标的金额不能为负数")
            except InvalidOperation as exc:
                raise HTTPException(422, "请核对申请执行标的金额") from exc
        elif len(value) > 300:
            raise HTTPException(422, f"「{label}」的执行标的信息不能超过 300 字")
        payload[official_key] = value
    return payload


def execution_party_payload(party: dict[str, Any], role: str, draft: dict[str, Any]) -> dict[str, Any]:
    """Reuse the civil identity adapter, substituting the official execution role."""
    from .automated_filing import _party_payload
    if role not in EXECUTION_ROLES:
        raise HTTPException(422, "不支持的执行当事人角色")
    if _text(draft.get("ajlx")) != EXECUTION_CASE_TYPE:
        raise HTTPException(409, "官网草稿不是申请执行类型")
    payload = _party_payload(party, "plaintiffs" if role == "applicants" else "defendants", draft)
    payload["ssdw"] = EXECUTION_ROLES[role]
    if party.get("identity_type") == "natural_person":
        label = _text(party.get("document_type")) or "居民身份证"
        if label not in EXECUTION_PERSON_DOCUMENT_TYPES:
            raise HTTPException(422, f"自然人证件类型“{label}”暂不支持自动写入，请在官网核对")
        payload["zjlx"], payload["czjlx"] = EXECUTION_PERSON_DOCUMENT_TYPES[label]
    else:
        representative = party.get("legal_representative") if isinstance(party.get("legal_representative"), dict) else {}
        if _text(representative.get("document_number")):
            label = _text(representative.get("document_type")) or "居民身份证"
            if label not in EXECUTION_PERSON_DOCUMENT_TYPES:
                raise HTTPException(422, f"法定代表人证件类型“{label}”暂不支持自动写入，请在官网核对")
            payload["fddbrzjlx"], payload["cfddbrzjlx"] = EXECUTION_PERSON_DOCUMENT_TYPES[label]
    return payload


EXECUTION_MATERIAL_SLOTS = {
    "execution_application": "执行申请书",
    "enforcement_basis": "执行依据文书",
    "effectiveness_proof": "执行依据文书",
    "identity": "申请人身份材料",
    "authority": "授权委托书及代理人身份证明",
    "agent_identity": "授权委托书及代理人身份证明",
    "lawyer_certificate": "授权委托书及代理人身份证明",
    "law_firm_letter": "授权委托书及代理人身份证明",
    "service_address": "送达地址确认书",
}


def execution_material_slot(material: dict[str, Any]) -> str:
    explicit = _text(material.get("official_slot"))
    if explicit:
        return explicit
    if "收款账户确认书" in _text(material.get("name")):
        return "收款账户确认书"
    if _text(material.get("category")) == "identity" and any(x in _text(material.get("name")) for x in ("被执行人", "被告")):
        return "其他材料"
    return EXECUTION_MATERIAL_SLOTS.get(_text(material.get("category")), "其他材料")


def _case_number(value: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", _text(value)))


def _manual_case_number(value: str) -> str:
    number = _case_number(value)
    if not _MANUAL_CASE_NUMBER.fullmatch(number):
        raise HTTPException(422, "执行依据文书文号不符合官网手动录入的案号格式，请核对")
    return number.replace("(", "（").replace(")", "）")


def _matches_execution_basis(record: Any, expected: dict[str, Any]) -> bool:
    return (isinstance(record, dict)
            and _text(record.get("zxyjlb")) == _text(expected["zxyjlb"])
            and _case_number(record.get("zxyjAh")) == _case_number(expected["zxyjAh"])
            and _text(record.get("jbjg")) == _text(expected["jbjg"]))


def _detail(detail: Any) -> dict[str, Any]:
    if not isinstance(detail, dict):
        raise HTTPException(502, "无法读取官网草稿")
    return detail.get("layyxq") if isinstance(detail.get("layyxq"), dict) else detail


async def run_execution_draft(facts: dict[str, Any], materials: list[dict[str, Any]], state: dict[str, Any],
                              api, upload, checkpoint) -> dict[str, Any]:
    """Write a reviewed execution draft; never submit it to the court.

    ``checkpoint`` persists the state before each non-idempotent request.  An
    uncertain request may only be resumed after a unique official read-back.
    """
    from .automated_filing import (
        _agent_payload, _draft_id_from_create_result, _filing_tree_nodes,
        _normalise_court_name, _official_filing_applicant, _party_document_number,
        _party_name,
    )

    state = dict(state or {})
    state["phase"] = "running"
    async def mark(stage: str, message: str, **changes):
        state.update(changes)
        state.update({"stage": stage, "message": message})
        await checkpoint(dict(state))

    court_name, number = _text(facts.get("court_name")), _text(facts.get("basis_number"))
    if not court_name or not number or _text(facts.get("basis_type")) != "民商":
        raise HTTPException(422, "请核对执行法院、民商依据类别和原审案号")
    if _text(facts.get("representation_mode")) != "lawyer_agent":
        raise HTTPException(422, "当前申请执行写入支持律师代理，请先核对申请人身份")
    applicants, respondents = facts.get("applicants"), facts.get("respondents")
    if not isinstance(applicants, list) or not applicants or not isinstance(respondents, list) or not respondents:
        raise HTTPException(422, "请补充申请执行人和被执行人")
    if len(applicants) != 1:
        raise HTTPException(422, "多个申请执行人的代理关系请在官网核对")
    dummy = {"id": "preflight", "fyid": "preflight", "ajlx": EXECUTION_CASE_TYPE}
    for role, parties in (("applicants", applicants), ("respondents", respondents)):
        for party in parties:
            if not isinstance(party, dict) or not _text(party.get("address")):
                raise HTTPException(422, "请补充当事人的完整身份和地址")
            if _text(party.get("nationality")) != "中国":
                raise HTTPException(422, "请核对当事人的国别或地区；非中国国别请在官网办理")
            document_type = _text(party.get("document_type"))
            allowed = {"", *EXECUTION_PERSON_DOCUMENT_TYPES} if party.get("identity_type") == "natural_person" else {"", "统一社会信用代码", "统一社会信用代码证"}
            if document_type not in allowed:
                raise HTTPException(422, "当事人证件类型不支持自动写入，请在官网核对")
            execution_party_payload(party, role, dummy)
    agents = [a for a in (facts.get("agents") or []) if isinstance(a, dict) and _text(a.get("name"))]
    if not agents:
        raise HTTPException(422, "请补充律师代理人资料")
    for agent in agents:
        if (_text(agent.get("document_type")) not in {"", "身份证", "居民身份证", "公民身份号码"}
                or (_text(agent.get("document_number")) and _text(agent.get("document_number")) == _text(agent.get("practice_number")))):
            raise HTTPException(422, "代理人身份证号与律师执业证号不能混用，请核对代理人证件资料")
        _agent_payload(agent, {"id": "preflight", "dwmc": "preflight"}, dummy)
    build_execution_target_update(facts, {})
    selected = [m for m in materials if isinstance(m, dict) and m.get("selected") and m.get("readable")]
    if not any(m.get("category") == "execution_application" for m in selected):
        raise HTTPException(422, "请勾选可读取的执行申请书")
    if not any(m.get("category") == "enforcement_basis" for m in selected):
        raise HTTPException(422, "请勾选可读取的执行依据文书")
    for item in selected:
        if not Path(_text(item.get("path"))).is_file():
            raise HTTPException(422, f"材料无法读取：{_text(item.get('name'))}")

    await mark("court", "正在核对法院和原审案件")
    tree = await api("GET", "/yzw-zxfw-lafw/api/v3/pz/court/tree/all")
    requested = _normalise_court_name(court_name)
    matches = {_text(x.get("value")) for x in _filing_tree_nodes(tree)
               if _normalise_court_name(x.get("text")) == requested and _text(x.get("value"))}
    if len(matches) != 1:
        raise HTTPException(422, "执行法院未能在官网目录唯一匹配")
    court_id = next(iter(matches))
    court = await api("GET", "/yzw-zxfw-lafw/api/v3/pz/fyinfo/" + court_id)
    types = await api("GET", "/yzw-zxfw-lafw/api/v3/pz/fy/ajlx/" + court_id + "/zx")
    if (not isinstance(court, dict) or _text(court.get("id")) != court_id or not _text(court.get("sfId"))
            or not isinstance(types, list) or not any(isinstance(x, dict) and x.get("value") == EXECUTION_CASE_TYPE for x in types)):
        raise HTTPException(422, "官网未确认该法院支持申请执行")
    if state.get("court_id") and state["court_id"] != court_id:
        raise HTTPException(409, "该任务已有其他法院的草稿，请在官网核对")
    options = await api("GET", "/yzw-zxfw-lafw/api/v3/layy/listMz")
    resolve_basis_category("民商", options)
    cases = await api("POST", "/yzw-zxfw-ajfw/api/v1/ysajlist", {
        "sfsx": 1, "ajlb": "1501_000001-0300;1501_000001-1300;", "sfid": _text(court["sfId"]),
    })
    if not isinstance(cases, list):
        raise HTTPException(502, "官网未返回可关联案件列表，请稍后重试")
    basis_number = _text(facts.get("basis_document_number")) or number
    basis_case_number = _case_number(basis_number)
    case_matches = [x for x in cases if isinstance(x, dict) and _case_number(x.get("cah")) == basis_case_number]
    if len(case_matches) > 1:
        raise HTTPException(422, "执行依据文书文号在官网匹配到多件案件，请在官网核对")
    case = case_matches[0] if case_matches else None
    manual_issuer = None
    if case is None:
        if basis_case_number == _case_number(number):
            raise HTTPException(422, "执行依据案号未在官网列表匹配，请在官网核对")
        manual_number = _manual_case_number(basis_number)
        issuer = _text(facts.get("basis_issuer"))
        if not issuer:
            raise HTTPException(422, "请补充执行依据文书对应的作出执行依据单位")
        issuer_list = await api("GET", "/yzw-zxfw-lafw/api/v3/pz/fy/" + court_id)
        choices = [(_text(x.get("value")), _text(x.get("text"))) for x in _filing_tree_nodes(issuer_list)]
        exact = {code: name for code, name in choices if code and name == issuer}
        matches = exact or {code: name for code, name in choices
                            if code and name and _normalise_court_name(name) == _normalise_court_name(issuer)}
        if len(matches) != 1:
            raise HTTPException(422, "作出执行依据单位未能在官网选项唯一匹配，请核对法院全称")
        manual_issuer = next(iter(matches.items()))
        official_case = await api("GET", "/yzw-zxfw-ajfw/api/v1/ajxx/" + quote(manual_number, safe=""))
        if official_case is not None:
            if not isinstance(official_case, dict):
                raise HTTPException(502, "官网未返回可核对的案件状态，请稍后重试")
            if _text(official_case.get("cajjzjd")) not in {"1501_000004-10", "1501_000004-11", "1501_000004-12"}:
                raise HTTPException(422, "官网显示执行依据案号尚未结案，请核对")
            if not _text(official_case.get("dsxrq")) and _text(official_case.get("cajlb")) != "1501_000001-1300":
                raise HTTPException(422, "官网尚未确认执行依据案号生效，请核对")
    template = await api("GET", "/yzw-zxfw-lafw/api/v3/pz/layymb/" + court_id + "/" + EXECUTION_CASE_TYPE)
    slots = template.get("sscl") if isinstance(template, dict) else None
    slot_names = [_text(x.get("name")) for x in slots or [] if isinstance(x, dict)]
    planned = [(item, execution_material_slot(item)) for item in selected]
    missing = [str(item.get("name") or "材料") for item, slot in planned if slot_names.count(slot) != 1]
    if missing:
        raise HTTPException(422, "以下材料未找到唯一官网栏位，请核对：" + "、".join(missing))
    keys = [(slot, Path(_text(item.get("path"))).name) for item, slot in planned]
    if len(keys) != len(set(keys)):
        raise HTTPException(422, "同一官网栏位存在同名文件，请先区分文件名")
    planned_names = {(slot, slot + "-" + filename) for slot, filename in keys}
    if any((entry.get("slot"), entry.get("name")) not in planned_names for entry in state.get("uploaded", []) if isinstance(entry, dict)):
        raise HTTPException(409, "已上传材料与当前选择不一致，请先在官网核对")

    draft_id = _text(state.get("draft_id"))
    if not draft_id:
        if state.get("pending"):
            raise HTTPException(409, "上次创建草稿结果未确认，请先到官网核对，避免重复创建")
        profile = await api("GET", "/yzw-zxfw-sxfw/api/v1/user/info")
        payload = {"fyid": court_id, "sfid": _text(court["sfId"]), "citymc": _text(court.get("cs")),
                   **_official_filing_applicant(facts, profile), "ajcx": "", "ajlx": EXECUTION_CASE_TYPE,
                   "tjcgsqsfqr": "", "ajlb": "zx", "pcSqrLx": "", "ftmc": "",
                   "sfzscq": "1501_000010-2", "sfysla": "1501_000010-2", "lafs": 2}
        await mark("create", "正在创建官网草稿", pending={"kind": "create"}, court_id=court_id)
        draft_id = _draft_id_from_create_result(await api("POST", "/yzw-zxfw-lafw/api/v3/layy", payload))
        if not draft_id:
            raise HTTPException(409, "官网未确认草稿编号，请先在官网核对")
        await mark("create", "官网草稿已创建", draft_id=draft_id, pending=None)

    async def read():
        d = _detail(await api("GET", "/yzw-zxfw-lafw/api/v3/layy/layyxq/" + draft_id + "/0"))
        layy = d.get("layy") if isinstance(d.get("layy"), dict) else {}
        if _text(layy.get("id")) != draft_id or _text(layy.get("fyid")) != court_id or _text(layy.get("ajlx")) != EXECUTION_CASE_TYPE:
            raise HTTPException(409, "官网草稿类型或法院不一致，请核对")
        return d, layy

    detail, layy = await read()
    original, basis = build_execution_basis_updates(facts, layy, options, case, manual_issuer=manual_issuer)
    if ((_text(layy.get("ysajbh")) and _text(layy.get("ysajbh")) != original["ysajbh"])
            or (_text(layy.get("ysajah")) and _case_number(layy.get("ysajah")) != _case_number(original["ysajah"]))):
        raise HTTPException(409, "官网草稿已有其他案号，请先核对")
    previous_bases = detail.get("zxyjs") or []
    if len(previous_bases) > 1 or any(not _matches_execution_basis(item, basis) for item in previous_bases):
        raise HTTPException(409, "官网执行依据与本地信息不一致，请先核对")
    pending = state.get("pending") or {}
    if pending.get("kind") == "party":
        role, doc = pending.get("role"), _text(pending.get("document_number"))
        expected = [p for p in (applicants if role == "applicants" else respondents if role == "respondents" else []) if _text(p.get("document_number")) == doc]
        found = [x for x in detail.get("dsrs") or [] if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES.get(role) and _party_document_number(x) == doc and len(expected) == 1 and _party_name(x) == _text(expected[0].get("name")) and _text(x.get("id"))]
        if len(found) != 1:
            raise HTTPException(409, "上次当事人写入结果未确认，请先在官网核对")
        await mark("parties", "已回读此前写入的当事人", pending=None)
    elif pending.get("kind") == "agent":
        doc = _text(pending.get("document_number"))
        applicants_found = [x for x in detail.get("dsrs") or [] if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES["applicants"] and _party_document_number(x) == _text(applicants[0].get("document_number"))]
        found = [x for x in detail.get("dlrs") or [] if isinstance(x, dict) and _text(x.get("zjhm")) == doc and len(applicants_found) == 1 and _text(x.get("bdlrid")) == _text(applicants_found[0].get("id"))]
        if len(found) != 1 or len([x for x in agents if _text(x.get("document_number")) == doc]) != 1:
            raise HTTPException(409, "上次代理人写入结果未确认，请先在官网核对")
        await mark("agents", "已回读此前写入的代理人", pending=None)
    elif pending.get("kind") == "material":
        slot_name, file_name = _text(pending.get("slot")), _text(pending.get("name"))
        candidates = [item for item, slot in planned if slot == slot_name and slot + "-" + Path(_text(item.get("path"))).name == file_name]
        found = [f for slot in detail.get("sscls") or [] if isinstance(slot, dict) and _text(slot.get("clmc")) == slot_name for f in slot.get("wjs") or [] if isinstance(f, dict) and _text(f.get("wjmc") or f.get("name")) == file_name]
        if len(candidates) != 1 or len(found) != 1:
            raise HTTPException(409, "上次材料写入结果未确认，请先在官网核对")
        file_stat = Path(_text(candidates[0].get("path"))).stat()
        version = {"size": file_stat.st_size, "mtime_ns": file_stat.st_mtime_ns}
        if any(pending.get(k) != v for k, v in version.items()):
            raise HTTPException(409, "待确认的材料已发生变化，请先在官网核对")
        recorded = [x for x in state.get("uploaded", []) if isinstance(x, dict) and (x.get("slot") != slot_name or x.get("name") != file_name)]
        await mark("materials", "已回读此前登记的材料", pending=None, uploaded=recorded + [{"slot": slot_name, "name": file_name, **version}])
    elif pending.get("kind") not in (None, "basis"):
        raise HTTPException(409, "上次官网写入结果未确认，请先核对")
    await mark("basis", "正在关联执行依据案件" if case is not None else "正在按官网手动录入方式写入执行依据")
    await api("PATCH", "/yzw-zxfw-lafw/api/v3/layy/ysxx", original)
    detail, layy = await read()
    if (_case_number(layy.get("ysajah")) != _case_number(original["ysajah"])
            or any(_text(layy.get(k)) != _text(original[k]) for k in ("ysajbh", "ysfyid"))):
        raise HTTPException(502, "官网执行依据案号信息未回读一致")
    bases = detail.get("zxyjs") or []
    if len(bases) > 1:
        raise HTTPException(409, "官网存在多项执行依据，请先核对")
    if bases:
        existing = bases[0]
        if not _matches_execution_basis(existing, basis):
            raise HTTPException(409, "官网执行依据与本地信息不一致，请先核对")
        basis = dict(existing)
        if (state.get("pending") or {}).get("kind") == "basis":
            await mark("basis", "已回读此前写入的执行依据", pending=None)
    else:
        if (state.get("pending") or {}).get("kind") == "basis":
            raise HTTPException(409, "上次执行依据写入结果未确认，请先在官网核对")
        await mark("basis", "正在保存执行依据", pending={"kind": "basis"})
        await api("PATCH", "/yzw-zxfw-lafw/api/v3/zxyj", basis)
        detail, layy = await read()
        bases = detail.get("zxyjs") or []
        if len(bases) != 1 or not _matches_execution_basis(bases[0], basis):
            raise HTTPException(502, "执行依据未回读一致，请在官网核对")
        basis = dict(bases[0])
        await mark("basis", "执行依据已回读", pending=None)
    target = build_execution_target_update(facts, basis)
    await api("PATCH", "/yzw-zxfw-lafw/api/v3/zxyj", target)
    detail, layy = await read()
    bases = detail.get("zxyjs") or []
    if len(bases) != 1 or not _matches_execution_basis(bases[0], target):
        raise HTTPException(502, "执行依据未回读一致，请在官网核对")
    saved = bases[0]
    for key in ("zxyjzw", "zxqq", "sqzxbdzl", "sqzxbdxw", "sqzxbdccxql", "sqzxbddc", "sqzxbdbdc"):
        if _text(saved.get(key)) != _text(target.get(key)):
            raise HTTPException(502, "执行请求或标的信息未回读一致")
    try:
        if _text(target.get("sqzxbdje")) and Decimal(_text(saved.get("sqzxbdje"))) != Decimal(_text(target["sqzxbdje"])):
            raise HTTPException(502, "执行标的金额未回读一致")
    except InvalidOperation as exc:
        raise HTTPException(502, "执行标的金额未回读一致") from exc

    for role, parties in (("applicants", applicants), ("respondents", respondents)):
        for index, party in enumerate(parties, 1):
            await mark("parties", f"正在写入{'申请执行人' if role == 'applicants' else '被执行人'} {index}/{len(parties)}")
            detail, layy = await read()
            rows = [x for x in detail.get("dsrs") or [] if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES[role]]
            name, doc = _text(party.get("name")), _text(party.get("document_number"))
            candidates = [x for x in rows if _party_name(x) == name and _party_document_number(x) == doc]
            conflicts = [x for x in rows if (_party_name(x) == name or _party_document_number(x) == doc) and x not in candidates]
            if len(candidates) > 1 or conflicts:
                raise HTTPException(409, "官网当事人存在重复或身份冲突，请先核对")
            pending = state.get("pending") or {}
            if pending and pending != {"kind": "party", "role": role, "document_number": doc}:
                raise HTTPException(409, "上次官网写入结果未确认，请先核对")
            payload = execution_party_payload(party, role, layy)
            if candidates:
                if pending:
                    await mark("parties", "已回读此前写入的当事人", pending=None)
                payload.update({"id": _text(candidates[0].get("id")), "edit": True, "noDelete": True})
                await api("PATCH", "/yzw-zxfw-lafw/api/v3/layy/dsr", payload)
            else:
                if pending:
                    raise HTTPException(409, "上次当事人写入结果未确认，请先在官网核对")
                await mark("parties", "正在创建当事人", pending={"kind": "party", "role": role, "document_number": doc})
                await api("POST", "/yzw-zxfw-lafw/api/v3/layy/dsr", payload)
            detail, _ = await read()
            found = [x for x in detail.get("dsrs") or [] if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES[role] and _party_name(x) == name and _party_document_number(x) == doc and _text(x.get("id"))]
            if len(found) != 1:
                raise HTTPException(502, "当事人未唯一回读，请在官网核对")
            fields = ("dwmc", "dwzsd", "zzlx", "zzhm", "fddbrxm", "fddbrzw", "fddbrzjlx", "fddbrzjhm", "fddbrsjhm") if party.get("identity_type") == "legal_entity" else ("xm", "zjlx", "zjhm", "dz", "sjhm", "xb")
            if any(_text(payload.get(k)) and _text(found[0].get(k)) != _text(payload.get(k)) for k in fields):
                raise HTTPException(502, "当事人证件或负责人信息未回读一致，请在官网核对")
            await mark("parties", "当事人已写入并回读", pending=None)

    detail, _ = await read()
    for role, parties in (("applicants", applicants), ("respondents", respondents)):
        expected = {(_text(x.get("name")), _text(x.get("document_number"))) for x in parties}
        actual = {(_party_name(x), _party_document_number(x)) for x in detail.get("dsrs") or []
                  if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES[role] and (_party_name(x) or _party_document_number(x))}
        if actual != expected:
            raise HTTPException(409, "官网当事人与当前核对名单不一致，请先在官网处理")

    detail, layy = await read()
    applicant = next((x for x in detail.get("dsrs") or [] if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES["applicants"] and _party_document_number(x) == _text(applicants[0].get("document_number"))), None)
    if not applicant:
        raise HTTPException(409, "官网未找到申请执行人，不能绑定代理人")
    for index, agent in enumerate(agents, 1):
        await mark("agents", f"正在写入代理人 {index}/{len(agents)}")
        detail, layy = await read()
        doc, practice = _text(agent.get("document_number")), _text(agent.get("practice_number"))
        candidates = [x for x in detail.get("dlrs") or [] if isinstance(x, dict) and (_text(x.get("zjhm")) == doc or _text(x.get("zyzh")) == practice)]
        if len(candidates) > 1 or any((_text(x.get("zjhm")) and _text(x.get("zjhm")) != doc) or (_text(x.get("zyzh")) and _text(x.get("zyzh")) != practice) for x in candidates):
            raise HTTPException(409, "官网代理人资料有冲突，请先核对")
        pending = state.get("pending") or {}
        if pending and pending != {"kind": "agent", "document_number": doc}:
            raise HTTPException(409, "上次官网写入结果未确认，请先核对")
        payload = _agent_payload(agent, applicant, layy)
        payload["ssdw"] = EXECUTION_ROLES["applicants"]
        if candidates:
            if pending:
                await mark("agents", "已回读此前写入的代理人", pending=None)
            payload.update({"id": _text(candidates[0].get("id")), "edit": True, "noDelete": True})
            await api("PATCH", "/yzw-zxfw-lafw/api/v3/layy/dlr", payload)
        else:
            if pending:
                raise HTTPException(409, "上次代理人写入结果未确认，请先在官网核对")
            await mark("agents", "正在创建代理人", pending={"kind": "agent", "document_number": doc})
            await api("POST", "/yzw-zxfw-lafw/api/v3/layy/dlr", payload)
        detail, _ = await read()
        found = [x for x in detail.get("dlrs") or [] if isinstance(x, dict) and _text(x.get("zjhm")) == doc and _text(x.get("bdlrid")) == _text(applicant.get("id"))]
        if len(found) != 1:
            raise HTTPException(502, "代理人与申请人的关系未回读一致")
        if any(_text(payload.get(k)) and _text(found[0].get(k)) != _text(payload.get(k)) for k in ("xm", "zjhm", "zyzh", "zyjg", "sjhm")):
            raise HTTPException(502, "代理人证件或执业信息未回读一致，请在官网核对")
        await mark("agents", "代理人已写入并回读", pending=None)

    for index, (item, slot_name) in enumerate(planned, 1):
        await mark("materials", f"正在处理材料 {index}/{len(planned)}：{_text(item.get('name'))}")
        detail, layy = await read()
        found_slots = [x for x in detail.get("sscls") or [] if isinstance(x, dict) and _text(x.get("clmc")) == slot_name]
        if len(found_slots) != 1 or not _text(found_slots[0].get("id")):
            raise HTTPException(409, f"官网材料栏位“{slot_name}”未能唯一匹配")
        slot, source = found_slots[0], Path(_text(item.get("path")))
        official_name = slot_name + "-" + source.name
        stat = source.stat()
        file_version = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        files = [x for x in slot.get("wjs") or [] if isinstance(x, dict) and _text(x.get("wjmc") or x.get("name")) == official_name]
        pending = state.get("pending") or {}
        marker = {"kind": "material", "slot": slot_name, "name": official_name, **file_version}
        if pending and pending != marker:
            raise HTTPException(409, "上次材料写入结果未确认，请先核对")
        if len(files) > 1:
            raise HTTPException(409, "官网存在重复材料，请先核对")
        if files:
            prior = [x for x in state.get("uploaded", []) if isinstance(x, dict) and x.get("slot") == slot_name and x.get("name") == official_name]
            if pending != marker and (len(prior) != 1 or any(prior[0].get(k) != v for k, v in file_version.items())):
                raise HTTPException(409, "官网存在同名材料，但无法确认与当前文件一致，请先核对")
            recorded = [x for x in state.get("uploaded", []) if isinstance(x, dict) and (x.get("slot") != slot_name or x.get("name") != official_name)]
            await mark("materials", "材料已在官网登记", pending=None, uploaded=recorded + [{"slot": slot_name, "name": official_name, **file_version}])
            continue
        if pending:
            raise HTTPException(409, "上次材料写入结果未确认，请先在官网核对")
        object_path = await upload(source, court_id, _text(slot.get("cllx")))
        after_upload = source.stat()
        if after_upload.st_size != stat.st_size or after_upload.st_mtime_ns != stat.st_mtime_ns:
            raise HTTPException(409, "材料上传期间发生变化，请重新核对")
        await mark("materials", "正在登记材料", pending=marker)
        next_index = max([int(x.get("xh") or 0) for x in slot.get("wjs") or [] if isinstance(x, dict)] or [0]) + 1
        await api("POST", "/yzw-zxfw-lafw/api/v3/layy/ssclfj", {
            "wjbh": object_path, "layyid": draft_id, "fyId": court_id, "wjmc": official_name,
            "path": object_path, "ssclid": _text(slot.get("id")), "cllx": _text(slot.get("cllx")),
            "clmc": slot_name, "bccl": "", "name": official_name, "extname": source.suffix.lower().lstrip("."), "url": "", "xh": next_index,
        })
        detail, _ = await read()
        slot = next((x for x in detail.get("sscls") or [] if isinstance(x, dict) and _text(x.get("clmc")) == slot_name), {})
        if len([x for x in slot.get("wjs") or [] if isinstance(x, dict) and _text(x.get("wjmc") or x.get("name")) == official_name]) != 1:
            raise HTTPException(502, "材料登记未回读一致，请在官网核对")
        recorded = [x for x in state.get("uploaded", []) if isinstance(x, dict) and (x.get("slot") != slot_name or x.get("name") != official_name)]
        await mark("materials", "材料已上传并回读", pending=None, uploaded=recorded + [{"slot": slot_name, "name": official_name, **file_version}])
    await mark("complete", "草稿已写入，请在官网核对并完成送达材料及最终提交", phase="complete", pending=None)
    return state

"""Prepare, write and verify application-for-enforcement drafts."""
from __future__ import annotations

import hashlib
import json
import asyncio
import re
import unicodedata
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import HTTPException


EXECUTION_CASE_TYPE = "1501_000001-1002"
EXECUTION_PROPERTY_SLOT = "被申请人财产线索"
EXECUTION_PROPERTY_API = "/yzw-zxfw-lafw/api/v3/layy/zxxs"
_PAYMENT_PROFILE_API = "/yzw-zxfw-yhfw/api/v1/grxx/skzh"
_PAYMENT_ATTACH_API = "/yzw-zxfw-lafw/api/v3/layy/skzhxx"
_PAYMENT_SLOT_CODE = "11800016-36"
_PAYMENT_SLOT_NAME = "收款账户确认书"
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


def execution_case_name(facts: dict[str, Any]) -> str:
    """Build the execution title from the reviewed names in their current order."""
    sides = []
    for role in EXECUTION_ROLES:
        parties = facts.get(role)
        if not isinstance(parties, list) or not parties:
            return ""
        names = [_text(party.get("name") if isinstance(party, dict) else party)
                 if isinstance(party, (dict, str)) else "" for party in parties]
        if not all(names):
            return ""
        # The court's list abbreviates each side after two names.
        sides.append("、".join(names[:2]) + ("等" if len(names) > 2 else ""))
    return f"{sides[0]}与{sides[1]}首次执行一案"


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
        # The execution wizard renders company registration and representative
        # nationality separately. The civil adapter only has the latter (gj).
        payload.update({"zcdq": payload["gj"], "czcdq": payload["cgj"]})
        if _text(party.get("mobile")):
            payload["sjhm"] = _text(party["mobile"])
        representative = party.get("legal_representative") if isinstance(party.get("legal_representative"), dict) else {}
        if _text(representative.get("document_number")):
            label = _text(representative.get("document_type")) or "居民身份证"
            if label not in EXECUTION_PERSON_DOCUMENT_TYPES:
                raise HTTPException(422, f"法定代表人证件类型“{label}”暂不支持自动写入，请在官网核对")
            payload["fddbrzjlx"], payload["cfddbrzjlx"] = EXECUTION_PERSON_DOCUMENT_TYPES[label]
    return payload


def _execution_party_field_mismatches(record: dict[str, Any], payload: dict[str, Any]) -> list[str]:
    fields = {
        "dsrlx": "主体类型", "gj": "国别或地区", "sjhm": "联系电话",
    }
    if "dwmc" in payload:
        fields.update({
            "gj": "法定代表人国别或地区", "dwmc": "单位名称", "dwzsd": "住所地", "zzlx": "证照类型",
            "zzhm": "统一社会信用代码", "zcdq": "注册登记地国别或地区", "czcdq": "注册登记地国别或地区",
            "fddbrxm": "法定代表人姓名",
            "fddbrzw": "职务", "fddbrzjlx": "法定代表人证件类型", "fddbrzjhm": "法定代表人证件号码",
            "fddbrsjhm": "法定代表人联系电话",
        })
    else:
        fields.update({"xm": "姓名", "zjlx": "证件类型", "zjhm": "证件号码", "dz": "住址", "xb": "性别"})
    return list(dict.fromkeys(label for key, label in fields.items()
                              if _text(payload.get(key)) and _text(record.get(key)) != _text(payload[key])))


def execution_party_matches(record: dict[str, Any], payload: dict[str, Any]) -> bool:
    return not _execution_party_field_mismatches(record, payload)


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
    "property_clues": "被申请人财产线索",
}


def execution_material_slot(material: dict[str, Any]) -> str:
    explicit = _text(material.get("official_slot"))
    if explicit:
        return explicit
    name = _text(material.get("name"))
    category = _text(material.get("category"))
    if _PAYMENT_SLOT_NAME in name:
        return _PAYMENT_SLOT_NAME
    if category == "identity" and any(x in name for x in ("被执行人", "被告")):
        return "其他材料"
    return EXECUTION_MATERIAL_SLOTS.get(category, "其他材料")


def _execution_slot_kind(value: str) -> str:
    name = re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))
    name = re.sub(r"\((?:如有|选传|选填|非必传|非必填)\)$", "", name)
    if name == "线索材料" or re.fullmatch(r"(?:被申请人|被执行人)?财产线索(?:材料|及(?:相关)?(?:(?:证据|证明)?材料|证据|证明))?", name):
        return EXECUTION_PROPERTY_SLOT
    if re.fullmatch(r"其[他它](?:(?:诉讼|立案|执行|补充|相关|证明)?材料|与(?:案件|执行)相关的材料)?", name):
        return "其他材料"
    return name


def _execution_upload_materials(materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from .execution_filing import execution_is_payment_account_source

    return [item for item in materials if isinstance(item, dict) and item.get("selected") and item.get("readable")
            and not item.get("generated_online") and not execution_is_payment_account_source(item)
            and _execution_slot_kind(execution_material_slot(item)) != _PAYMENT_SLOT_NAME]


def plan_execution_materials(selected: list[dict[str, Any]], slot_names: list[str]) -> list[tuple[dict[str, Any], str]]:
    """Keep the real template label and require a single destination for each file."""
    planned, missing = [], []
    for item in selected:
        desired = execution_material_slot(item)
        # An explicit portal label wins over semantic aliases. Default mappings
        # require uniqueness, even if one of two synonyms is spelled exactly.
        exact = [name for name in slot_names if name == desired]
        matches = exact if _text(item.get("official_slot")) and exact else [
            name for name in slot_names if _execution_slot_kind(name) == _execution_slot_kind(desired)
        ]
        if len(matches) != 1:
            missing.append(f"{_text(item.get('name')) or '材料'}（{desired}）")
        else:
            planned.append((item, matches[0]))
    if missing:
        raise HTTPException(422, "以下材料未找到唯一官网栏位，请核对：" + "、".join(missing))
    return planned


def _property_rows(detail: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in detail.get("zxxses") or [] if isinstance(row, dict) and _text(row.get("id"))]


async def _property_files(api, draft_id: str, row: dict[str, Any]) -> list[dict[str, Any]]:
    path = f"/yzw-zxfw-lafw/api/v3/layy/ssclfj/list/{quote(draft_id, safe='')}/{quote(_text(row['id']), safe='')}"
    files = await api("GET", path)
    if not isinstance(files, list):
        raise HTTPException(502, "未能读取官网线索附件")
    return [file for file in files if isinstance(file, dict)]


def _property_name(item: dict[str, Any]) -> str:
    return Path(_text(item.get("path"))).name


async def _read_property_write(api, draft_id: str, detail: dict[str, Any], marker: dict[str, Any]) -> dict[str, Any]:
    name = marker["name"]
    rows = [row for row in _property_rows(detail)
            if _text(row.get("bzxrId")) == marker["respondent_id"] and _text(row.get("xsnr")) == name]
    if len(rows) != 1:
        raise HTTPException(409, f"财产线索「{name}」的写入结果未确认，请先在官网核对")
    files = await _property_files(api, draft_id, rows[0])
    matches = [file for file in files if _text(file.get("wjmc") or file.get("name")) == name
               and _text(file.get("wjbh") or file.get("path")) == marker["object_path"]]
    if len(matches) != 1:
        raise HTTPException(409, f"未能确认财产线索「{name}」的官网附件")
    return {"slot": EXECUTION_PROPERTY_SLOT, "name": name, "size": marker["size"],
            "mtime_ns": marker["mtime_ns"], "clue_id": _text(rows[0]["id"]),
            "respondent_id": marker["respondent_id"], "reference": _material_reference(matches[0])}


def _execution_property_documents(item: dict[str, Any]) -> list[str]:
    explicit = item.get("property_respondents", [item.get("property_respondent")])
    return list(dict.fromkeys(value.strip() for value in explicit if isinstance(value, str) and value.strip())) if isinstance(explicit, list) else []


async def _property_respondents(item: dict[str, Any], source: Path, respondents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from .automated_filing import _party_document_number, _party_name, _read_text

    reviewed = _execution_property_documents(item)
    if reviewed:
        matches = [party for party in respondents if _party_document_number(party) in reviewed]
        if (len(matches) == len(reviewed)
                and {_party_document_number(party) for party in matches} == set(reviewed)
                and len({_text(party.get("id")) for party in matches if _text(party.get("id"))}) == len(reviewed)):
            return matches
        return []
    if len(respondents) == 1:
        return respondents if _text(respondents[0].get("id")) else []
    raw_text = await asyncio.get_running_loop().run_in_executor(None, _read_text, source)
    text = re.sub(r"\s+", "", raw_text)
    matches = [party for party in respondents if _party_name(party)
               and re.sub(r"\s+", "", _party_name(party)) in text]
    if len(matches) != 1 or not _text(matches[0].get("id")):
        return []
    name = re.escape(re.sub(r"\s+", "", _party_name(matches[0])))
    # A name in the case history or a party's representative label is not
    # evidence of ownership. Require the actual property designation.
    ownership = rf"{name}(?:的)?名下|(?:权利人|所有权人|户名)[：:]{name}(?=[，。；、;]|$)"
    return matches if re.search(ownership, text) else []


def _is_property_checkpoint(entry: dict[str, Any], name: str, respondent_id: str) -> bool:
    return bool(entry.get("clue_id") and entry.get("name") == name and entry.get("respondent_id") == respondent_id)


def defer_unavailable_execution_other_materials(
    selected: list[dict[str, Any]], slot_names: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep other materials pending when the portal has no such slot."""
    if not slot_names or any(_execution_slot_kind(name) == "其他材料" for name in slot_names):
        return selected, []
    uploadable, deferred = [], []
    for item in selected:
        if _execution_slot_kind(execution_material_slot(item)) == "其他材料":
            deferred.append(item)
        else:
            uploadable.append(item)
    return uploadable, deferred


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


def _matches_original_case(layy: dict[str, Any], original: dict[str, Any]) -> bool:
    return (_case_number(layy.get("ysajah")) == _case_number(original["ysajah"])
            and all(_text(layy.get(key)) == _text(original[key]) for key in ("ysajbh", "ysfyid")))


def _matches_execution_target(record: dict[str, Any], expected: dict[str, Any]) -> bool:
    fields = ("zxyjzw", "zxqq", "sqzxbdzl", "sqzxbdxw", "sqzxbdccxql", "sqzxbddc", "sqzxbdbdc")
    if any(_text(record.get(key)) != _text(expected.get(key)) for key in fields):
        return False
    actual_amount = _text(record.get("sqzxbdje"))
    expected_amount = _text(expected.get("sqzxbdje"))
    if not expected_amount:
        return not actual_amount
    try:
        return Decimal(actual_amount) == Decimal(expected_amount)
    except InvalidOperation:
        return False


def _material_reference(file: Any) -> str:
    return _text(file.get("id") or file.get("wjbh") or file.get("path")) if isinstance(file, dict) else ""


def _detail(detail: Any) -> dict[str, Any]:
    if not isinstance(detail, dict):
        raise HTTPException(502, "无法读取官网草稿")
    return detail.get("layyxq") if isinstance(detail.get("layyxq"), dict) else detail


def execution_official_check(facts: dict[str, Any], materials: list[dict[str, Any]],
                             state: dict[str, Any], response: Any) -> dict[str, Any]:
    """Compare a read-only official snapshot with the lawyer's local review."""
    from .automated_filing import _normalise_court_name, _party_document_number, _party_name
    from .execution_filing import normalize_execution_payment_account

    detail = _detail(response)
    layy = detail.get("layy") or {}
    if (not isinstance(layy, dict) or _text(layy.get("id")) != state["draft_id"]
            or _text(layy.get("ajlx")) != EXECUTION_CASE_TYPE
            or _text(layy.get("fyid") or layy.get("fyId")) != state.get("court_id")):
        raise HTTPException(409, "官网草稿编号、法院或案件类型不一致")

    warnings, review_issues = [], []

    def issue(kind: str, message: str, **target: Any) -> None:
        warnings.append(message)
        review_issues.append({"kind": kind, "message": message, **target})

    court_name = _text(layy.get("fymc") or layy.get("cfymc"))
    if court_name and _normalise_court_name(court_name) != _normalise_court_name(facts.get("court_name")):
        warnings.append("执行法院与本地核对信息不一致")
    case_name = _text(layy.get("ajmc"))
    reviewed_name = _text(facts.get("case_name"))
    if not case_name:
        issue("case_name", "官网草稿未登记案件名称")
    elif reviewed_name and case_name != reviewed_name:
        issue("case_name", "官网案件名称与本地确认的名称不一致")
    bases = [row for row in detail.get("zxyjs") or [] if isinstance(row, dict)]
    basis = bases[0] if len(bases) == 1 else {}
    if not basis:
        warnings.append(f"官网执行依据应为一项，实际回读 {len(bases)} 项")
    else:
        if _case_number(basis.get("zxyjAh")) != _case_number(facts.get("basis_document_number") or facts.get("basis_number")):
            warnings.append("执行依据文书文号与本地不一致")
        if _text(basis.get("zxyjmc")) != _text(facts.get("basis_type")):
            warnings.append("执行依据类别与本地不一致")
        if _text(facts.get("basis_issuer")) and _normalise_court_name(basis.get("jbjgMc")) != _normalise_court_name(facts["basis_issuer"]):
            warnings.append("作出执行依据单位与本地不一致")
        try:
            target = build_execution_target_update(facts, {})
        except HTTPException as exc:
            warnings.append(str(exc.detail))
        else:
            if not _matches_execution_target(basis, target):
                warnings.append("执行请求、理由或执行标的与本地不一致")

    parties = [row for row in detail.get("dsrs") or [] if isinstance(row, dict)]
    expected_party_count = 0
    applicant_ids = set()
    for role, role_code in EXECUTION_ROLES.items():
        title = "申请执行人" if role == "applicants" else "被执行人"
        for index, party in enumerate(facts.get(role) or [], 1):
            expected_party_count += 1
            prefix = f"{title} {index}"
            if not isinstance(party, dict):
                warnings.append(f"{prefix}身份字段尚未核对")
                continue
            rows = [row for row in parties if _text(row.get("ssdw")) == role_code
                    and _party_name(row) == _text(party.get("name"))
                    and _party_document_number(row) == _text(party.get("document_number"))]
            if len(rows) != 1 or not _text(rows[0].get("id")):
                warnings.append(f"{prefix}未在官网唯一匹配")
                continue
            row = rows[0]
            if role == "applicants":
                applicant_ids.add(_text(row["id"]))
            try:
                payload = execution_party_payload(party, role, layy)
            except HTTPException as exc:
                warnings.append(f"{prefix} {exc.detail}")
                continue
            mismatches = _execution_party_field_mismatches(row, payload)
            if role == "applicants" and not _text(row.get("sjhm")) and "联系电话" not in mismatches:
                mismatches.append("联系电话")
            if role == "applicants" and "联系电话" in mismatches:
                message = f"{prefix}的联系电话与本地不一致" if _text(party.get("mobile")) else f"{prefix}缺少联系电话"
                issue("applicant_phone", message, index=index - 1)
                mismatches.remove("联系电话")
            if mismatches:
                warnings.append(f"{prefix}下列字段为空或与本地不一致：" + "、".join(mismatches))

    agents = [row for row in detail.get("dlrs") or [] if isinstance(row, dict)]
    expected_agents = [row for row in facts.get("agents") or [] if isinstance(row, dict) and _text(row.get("name"))]
    for index, agent in enumerate(expected_agents, 1):
        rows = [row for row in agents if _text(row.get("zjhm")) == _text(agent.get("document_number"))
                and _text(row.get("bdlrid")) in applicant_ids]
        fields = {"xm": "name", "zyzh": "practice_number", "zyjg": "law_firm", "sjhm": "mobile"}
        if len(rows) != 1 or any(_text(agent.get(v)) and _text(rows[0].get(k)) != _text(agent[v]) for k, v in fields.items()):
            warnings.append(f"代理人 {index}的身份、执业资料或代理关系未回读一致")

    slots = [row for row in detail.get("sscls") or [] if isinstance(row, dict)]
    slot_names = [_text(row.get("clmc")) for row in slots]
    files = Counter((_text(slot.get("clmc")), _text(file.get("wjmc") or file.get("name")))
                    for slot in slots for file in slot.get("wjs") or [] if isinstance(file, dict))
    clue_rows = _property_rows(detail)
    clue_file_count = sum(len(row.get("wjs") or []) for row in clue_rows)
    has_property_slot = any(_execution_slot_kind(slot) == EXECUTION_PROPERTY_SLOT for slot in slot_names)
    material_indices = {id(item): index for index, item in enumerate(materials)}
    selected = _execution_upload_materials(materials)
    expected_material_count = len(selected)
    uploadable, deferred = defer_unavailable_execution_other_materials(selected, slot_names)
    pending_material_count = 0
    for item in deferred:
        name = _text(item.get("name")) or Path(_text(item.get("path"))).name
        issue("unavailable_slot", f"材料「{name}」已归为其他材料。当前官网草稿无此栏位，请在官网核对补交方式",
              index=material_indices[id(item)])
    for item in uploadable:
        name = Path(_text(item.get("path"))).name
        if not has_property_slot and _execution_slot_kind(execution_material_slot(item)) == EXECUTION_PROPERTY_SLOT:
            reviewed_docs = _execution_property_documents(item)
            valid_respondents = {_text(row.get("id")) for row in parties
                                 if _text(row.get("ssdw")) == EXECUTION_ROLES["respondents"]
                                 and (not reviewed_docs or _party_document_number(row) in reviewed_docs)}
            attached = Counter(_text(row.get("bzxrId")) for row in clue_rows
                               if _text(row.get("bzxrId")) in valid_respondents
                               for file in row.get("wjs") or [] if _text(file.get("wjmc") or file.get("name")) == name)
            expected_links = len(reviewed_docs) or 1
            expected_material_count += expected_links - 1
            missing_links = max(0, expected_links - len(attached))
            pending_material_count += missing_links
            if missing_links or sum(attached.values()) != expected_links:
                message = f"财产线索「{name}」未在官网唯一回读，请核对对应被执行人及附件"
                if not reviewed_docs and len(valid_respondents) > 1 and not attached:
                    message = f"财产线索「{name}」尚未登记，请勾选所有对应被执行人后更新草稿"
                elif reviewed_docs and missing_links:
                    message = f"财产线索「{name}」还有 {missing_links} 名已选被执行人未回读到附件"
                issue("property_clue", message, index=material_indices[id(item)])
            continue
        try:
            [(_, slot)] = plan_execution_materials([item], slot_names)
        except HTTPException:
            slot = ""
        if not slot or files[slot, f"{slot}-{name}"] != 1:
            if not slot or not files[slot, f"{slot}-{name}"]:
                pending_material_count += 1
            issue("material", f"材料「{_text(item.get('name')) or name}」未在预期官网栏位唯一回读",
                  index=material_indices[id(item)])

    service_slot = _execution_service_address_slot(slots)
    service_files = service_slot.get("wjs") if service_slot else None
    service_attached = isinstance(service_files, list) and bool(service_files)
    service_result = state.get("service_address") or {}
    service_verified = _verified_execution_service_address(service_slot, service_result, _execution_service_contact_key(facts.get("service_contact")))
    if not any("送达地址确认书" in execution_material_slot(item) for item in selected):
        expected_material_count += 1
        if not service_attached:
            pending_material_count += 1
    if service_attached and not service_verified:
        issue("service_official", "官网已附送达地址确认书，请核对签名和送达信息")
    elif not service_attached:
        contact_issue = execution_service_input_issue(facts.get("service_contact"))
        if contact_issue:
            issue("service_contact", contact_issue["warning"], missing_fields=contact_issue["missing_fields"])
        else:
            issue("service_official", _text(service_result.get("warning")) or "官网未回读到送达地址确认书")

    account_slots = [slot for slot in slots if _text(slot.get("cllx")) == _PAYMENT_SLOT_CODE
                     or _execution_slot_kind(_text(slot.get("clmc"))) == _PAYMENT_SLOT_NAME]
    payment_slot = execution_payment_account_slot(account_slots)
    account = normalize_execution_payment_account(facts.get("payment_account"))
    payment_available = bool(account_slots)
    payment_attached = False
    payment_verified = False
    if payment_slot:
        result = state.get("payment_account") or {}
        account_files = [file for file in payment_slot.get("wjs") or [] if isinstance(file, dict)]
        own_files = [file for file in account_files if _text(file.get("ssryId")) in applicant_ids and _material_reference(file)]
        payment_attached = len(account_files) == len(own_files) == 1
        applicants = facts.get("applicants") or []
        account_key = execution_payment_account_key(account, applicants[0] if len(applicants) == 1 else None)
        payment_verified = payment_attached and bool(account_key) and (
            result.get("status") == "generated"
            and result.get("account_key") == account_key
            and result.get("slot_id") == _text(payment_slot.get("id"))
            and result.get("applicant_id") == _text(own_files[0].get("ssryId"))
            and result.get("file_key") == _material_reference(own_files[0])
        )
        expected_material_count += 1
        if not payment_attached:
            pending_material_count += 1
        if not payment_attached:
            if account_files:
                message = "官网已有收款账户确认书附件，请核对是否正确关联到申请执行人"
            elif not account.get("confirmed"):
                message = "请填写户名、账号和开户行全称，核对后生成收款账户确认书"
            else:
                message = _text(result.get("warning")) or "官网尚未回读到收款账户确认书，请核对账户资料"
            issue("payment_account", message)
        elif not payment_verified and (account.get("confirmed") or result.get("status") == "needs_review"):
            issue("payment_account", "官网收款账户确认书已登记，请核对账户资料是否仍适用")
    elif payment_available or any(account.get(key) for key in ("holder", "account_number", "bank_name")):
        issue("payment_account", "未找到唯一的官网收款账户确认书栏位，请到官网核对")
    return {
        "court_name": court_name, "case_name": case_name, "basis_type": _text(basis.get("zxyjmc")),
        "basis_document_number": _text(basis.get("zxyjAh")), "basis_issuer": _text(basis.get("jbjgMc")),
        "execution_request": _text(basis.get("zxqq")), "execution_reason": _text(basis.get("zxyjzw")),
        "monetary_amount": _text(basis.get("sqzxbdje")),
        "party_count": len(parties), "expected_party_count": expected_party_count,
        "agent_count": len(agents), "expected_agent_count": len(expected_agents),
        "material_count": sum(files.values()) + clue_file_count, "expected_material_count": expected_material_count,
        "pending_material_count": pending_material_count, "manual_material_count": len(deferred),
        "material_slots": sum(bool(slot.get("wjs")) for slot in slots) + bool(clue_file_count),
        "material_slot_names": [name for name in slot_names if name] + (["线索材料（案件信息页）"] if not has_property_slot else []),
        "payment_account_available": payment_available, "payment_account_generated": payment_attached,
        "payment_account_verified": payment_verified,
        "service_address_generated": service_attached, "service_address_verified": service_verified,
        "field_warnings": warnings, "review_issues": review_issues,
    }


def _execution_service_address_slot(slots: Any) -> dict[str, Any] | None:
    if not isinstance(slots, list):
        return None
    matches = [slot for slot in slots if isinstance(slot, dict) and "送达地址确认书" in _text(slot.get("clmc"))]
    return matches[0] if len(matches) == 1 else None


def execution_service_input_issue(service: Any) -> dict[str, Any] | None:
    service = service if isinstance(service, dict) else {}
    labels = {"mobile": "送达手机号码", "address": "送达地址"}
    missing = [key for key in labels if not _text(service.get(key))]
    if not missing:
        return None
    fields = "和".join(labels[key] for key in missing)
    return {
        "missing_fields": missing,
        "warning": f"请补充{fields}，也可复用已保存的送达信息。确认后更新官网草稿以生成确认书。",
    }


def _execution_service_contact_key(service: Any) -> str:
    service = service if isinstance(service, dict) else {}
    values = [_text(service.get(key)) for key in ("mobile", "address")]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def _verified_execution_service_address(slot: dict[str, Any] | None, result: dict[str, Any], contact_key: str) -> bool:
    if not slot or result.get("status") != "generated" or result.get("contact_key") != contact_key:
        return False
    slot_id, files = _text(slot.get("ssclid") or slot.get("id")), slot.get("wjs")
    file_key = _material_reference(files[0]) if isinstance(files, list) and len(files) == 1 else ""
    return bool(slot_id and file_key and result.get("slot_id") == slot_id and result.get("file_key") == file_key)


async def _write_execution_service_address(facts: dict[str, Any], state: dict[str, Any], api, read, mark) -> None:
    from .automated_filing import _service_address_inputs, _service_address_payload

    await mark("service_address", "正在核对送达地址确认书栏位")
    detail, draft = await read()
    slot = _execution_service_address_slot(detail.get("sscls"))
    slot_id = _text(slot.get("ssclid") or slot.get("id")) if slot else ""
    files = slot.get("wjs") if slot and slot.get("wjs") is not None else []
    prior = state.get("service_address") or {}
    pending = state.get("pending") or {}
    service = facts.get("service_contact")
    contact_key = _execution_service_contact_key(service)
    file_key = _material_reference(files[0]) if isinstance(files, list) and len(files) == 1 else ""

    async def record(status: str, message: str, **result: Any) -> None:
        await mark("service_address", message, service_address={
            "status": status, "file_count": len(files) if isinstance(files, list) else 0, **result,
        }, pending=None)

    if pending.get("kind") == "service_address":
        if slot_id != pending.get("slot_id") or not file_key:
            raise HTTPException(409, "上次生成送达地址确认书结果未确认，请在官网核对该草稿的送达栏位")
        if pending.get("contact_key") == contact_key:
            await record("generated", "已回读此前生成的送达地址确认书", slot_id=slot_id, file_key=file_key,
                         contact_key=contact_key, signature_version=pending.get("signature_version"),
                         signature_time=pending.get("signature_time"))
            return
    elif pending:
        raise HTTPException(409, "上次官网写入结果未确认，请先核对")

    if not slot_id or not isinstance(files, list):
        warning = "官网草稿未返回可唯一确认的送达地址确认书栏位，请在官网复核"
        await record("needs_review", warning, warning=warning)
        return
    if files:
        if _verified_execution_service_address(slot, prior, contact_key):
            await record("generated", "官网草稿已附送达地址确认书", **{
                key: prior.get(key) for key in ("slot_id", "file_key", "contact_key", "signature_version", "signature_time")
            })
            return
        warning = "官网已有送达地址确认书，请核对签名和送达信息"
        await record("attached", warning, warning=warning)
        return
    issue = execution_service_input_issue(service)
    if issue:
        await record("needs_review", issue["warning"], **issue)
        return
    try:
        address_id, warning, signature = await _service_address_inputs(api, service)
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        warning = str(exc.detail)
        await record("needs_review", warning, warning=warning)
        return
    if warning:
        await record("needs_review", warning, warning=warning)
        return
    payload = _service_address_payload(slot, draft, service, address_id, signature)
    generation = {"slot_id": slot_id, "contact_key": contact_key, "signature_version": _text(signature.get("version")),
                  "signature_time": _text(signature.get("qssj"))}
    await mark("service_address", "正在生成送达地址确认书", pending={"kind": "service_address", **generation})
    await api("POST", "/yzw-zxfw-lafw/api/v3/layy/ssclfj/upload", payload)
    detail, _ = await read()
    attached = _execution_service_address_slot(detail.get("sscls"))
    files = attached.get("wjs") if attached else None
    if (not isinstance(files, list) or len(files) != 1 or not _material_reference(files[0])
            or _text(attached.get("ssclid") or attached.get("id")) != slot_id):
        raise HTTPException(502, "官网未回读到唯一的送达地址确认书，请核对草稿")
    await record("generated", "送达地址确认书已生成并回读", file_key=_material_reference(files[0]), **generation)


def execution_payment_account_slot(slots: Any) -> dict[str, Any] | None:
    if not isinstance(slots, list):
        return None
    matches = [slot for slot in slots if isinstance(slot, dict) and _text(slot.get("cllx")) == _PAYMENT_SLOT_CODE]
    return matches[0] if len(matches) == 1 else None


def execution_payment_account_key(account: Any, applicant: Any) -> str:
    if not isinstance(account, dict) or account.get("confirmed") is not True or not isinstance(applicant, dict):
        return ""
    values = [_text(account.get(field)) for field in ("holder", "account_number", "bank_name")]
    if not all(values):
        return ""
    values += [_text(applicant.get(field)) for field in ("name", "identity_type", "document_number")]
    values.append(_text(account.get("contact_phone") or applicant.get("mobile")))
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def _payment_bank_key(value: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", _text(value))).replace("股份有限公司", "")


async def _execution_payment_bank(api, bank_name: str) -> dict[str, str]:
    def options(rows: Any) -> list[dict[str, Any]]:
        return [item for item in rows if isinstance(item, dict) and _text(item.get("value")) and _text(item.get("text"))] if isinstance(rows, list) else []

    path = _PAYMENT_PROFILE_API + "/khhList"
    bank = _payment_bank_key(bank_name)
    categories = options(await api("GET", path, {"pcCode": "0", "limit": "", "name": "", "lhh": ""}))
    matches = [row for row in categories if bank.startswith(_payment_bank_key(row["text"])) and _payment_bank_key(row["text"])]
    if matches:
        max_prefix = max(len(_payment_bank_key(row["text"])) for row in matches)
        matches = [row for row in matches if len(_payment_bank_key(row["text"])) == max_prefix]
    if len(matches) != 1:
        raise HTTPException(422, "未能从官网银行目录唯一匹配开户行类别，请核对完整开户行名称")
    category = matches[0]
    branches = options(await api("GET", path, {
        "pcCode": _text(category["value"]), "limit": 20,
        "name": bank[len(_payment_bank_key(category["text"])):] or bank_name, "lhh": "",
    }))
    branches = [row for row in branches if _payment_bank_key(row["text"]) == bank]
    if len(branches) != 1:
        raise HTTPException(422, "未能从官网银行目录唯一匹配开户支行，请核对完整开户行名称")
    branch = branches[0]
    return {"khhlb": _text(category["value"]), "khhlbMc": _text(category["text"]),
            "skrkhh": _text(branch["text"]), "lhh": _text(branch["value"])}


def _payment_document_paths(file: dict[str, Any]) -> set[str]:
    # Saved profile documents expose a preview URL, while draft attachments
    # can expose an object path. Signed preview queries are not file identity.
    paths = set()
    for key in ("wjbh", "path", "wjyl", "url"):
        value = _text(file.get(key))
        if value:
            try:
                path = urlsplit(value).path.strip("/")
            except ValueError:
                continue
            if path and "/" in path:
                paths.add(path)
    return paths


async def _execution_signed_payment_profile(api, expected: dict[str, str]) -> dict[str, Any] | None:
    page = await api("POST", _PAYMENT_PROFILE_API + "/list", {"pageNum": 1, "pageSize": 1000})
    records = page.get("data") if isinstance(page, dict) else None
    if isinstance(page, dict) and str(page.get("total")) == "0" and records is None:
        return None
    if not isinstance(records, list) or not isinstance(page.get("total"), (int, str)) or not str(page["total"]).isdigit():
        raise HTTPException(502, "无法读取官网已保存的收款账户目录")
    if int(page["total"]) > len(records):
        raise HTTPException(409, "官网收款账户目录未完整回读，请在官网核对是否已有确认书")
    candidates = []
    for record in records:
        if not isinstance(record, dict) or _text(record.get("skrxm")) != expected["skrxm"] or not _text(record.get("bh")):
            continue
        listed_number = _text(record.get("skrzh"))
        if re.fullmatch(r"[0-9]+", listed_number) and listed_number != expected["skrzh"]:
            continue
        detail = await api("GET", _PAYMENT_PROFILE_API + "/detail", {"bh": _text(record["bh"])})
        if not isinstance(detail, dict) or not all(_text(detail.get(key)) for key in ("skrxm", "zjhm", "skrzh", "skrkhh")):
            raise HTTPException(409, "同名收款账户详情未完整回读，请在官网核对是否已有确认书")
        if any(_text(detail.get(key)) != expected[key] for key in ("skrxm", "zjhm", "skrzh")):
            continue
        if (_payment_bank_key(detail["skrkhh"]) != _payment_bank_key(expected["skrkhh"])
                or (expected["lxfs"] and _text(detail.get("lxfs")) != expected["lxfs"])):
            raise HTTPException(409, "官网同一收款账户的银行或联系方式与本地资料不同，请在官网核对")
        candidates.append({"bh": _text(record["bh"]),
                           "wjmc": _text(record.get("wjmc") or detail.get("wjmc")),
                           "wjyl": _text(record.get("wjyl") or detail.get("wjyl"))})
    if len(candidates) > 1:
        raise HTTPException(409, "官网有多份内容相同的收款账户确认书，请在官网选择")
    if not candidates:
        return None
    profile = candidates[0]
    if not _text(profile.get("wjmc")) or not _text(profile.get("wjyl")):
        raise HTTPException(409, "官网已保存同一收款账户但未回读到签名确认书，请在官网核对")
    return profile


async def _write_execution_payment_account(facts: dict[str, Any], state: dict[str, Any], api, read, mark) -> None:
    from .automated_filing import _party_document_number, _party_name, _service_address_signature

    detail, draft = await read()
    slot = execution_payment_account_slot(detail.get("sscls"))
    if not slot and not isinstance(facts.get("payment_account"), dict) and not state.get("payment_account"):
        return
    slot_id = _text(slot.get("id")) if slot else ""
    pending = state.get("pending") or {}
    prior = state.get("payment_account") or {}
    applicant = facts["applicants"][0]
    account = facts.get("payment_account")
    account = account if isinstance(account, dict) else {}
    key = execution_payment_account_key(account, applicant)
    name = _text(applicant.get("name"))
    document = _text(applicant.get("document_number"))
    found = [row for row in detail.get("dsrs") or [] if isinstance(row, dict)
             and _text(row.get("ssdw")) == EXECUTION_ROLES["applicants"]
             and _party_name(row) == name and _party_document_number(row) == document]
    applicant_id = _text(found[0].get("id")) if len(found) == 1 else ""
    files = (slot.get("wjs") or []) if slot else []
    matches = [file for file in files if isinstance(file, dict) and _text(file.get("ssryId")) == applicant_id]
    base = {"slot_id": slot_id, "applicant_id": applicant_id, "account_key": key}

    async def record(status: str, message: str, **extra: Any) -> None:
        await mark("payment_account", message, pending=None, payment_account={
            "status": status, "file_count": len(matches), **base, **extra,
        })

    if pending and any(pending.get(field) != value or not value for field, value in base.items()):
        raise HTTPException(409, "此前收款账户操作尚未确认，当前资料有变化，请到官网核对后再继续")
    if not slot_id:
        warning = "官网未回读到收款账户确认书栏位，请在官网核对"
        await record("needs_review", warning, warning=warning)
        return
    if not applicant_id:
        warning = "官网未回读到唯一对应的申请执行人，请先核对当事人"
        await record("needs_review", warning, warning=warning)
        return

    async def reconcile_attachment() -> None:
        nonlocal matches
        current, _ = await read()
        current_slot = execution_payment_account_slot(current.get("sscls"))
        matches = [file for file in (current_slot.get("wjs") or []) if isinstance(file, dict)
                   and _text(file.get("ssryId")) == applicant_id] if current_slot else []
        attached = matches[0] if len(matches) == 1 else {}
        ref = _material_reference(attached)
        checkpoint = state.get("pending") or {}
        same_file = checkpoint.get("attachment_ref") == ref
        same_source = bool(_payment_document_paths(attached) & set(checkpoint.get("profile_paths") or []))
        if (not current_slot or _text(current_slot.get("id")) != slot_id
                or not ref or (not same_file and not same_source)):
            raise HTTPException(409, "收款账户确认书的关联结果未能唯一回读，请在官网核对申请执行人名下附件")
        await record("generated", "已回读申请执行人名下的收款账户确认书", file_key=ref)

    if pending.get("kind") == "payment_account_attachment":
        await reconcile_attachment()
        return
    if files and not pending:
        ref = _material_reference(matches[0]) if len(matches) == 1 else ""
        if key and ref and prior.get("status") == "generated" and prior.get("file_key") == ref and all(prior.get(field) == value for field, value in base.items()):
            await record("generated", "官网草稿已关联收款账户确认书", file_key=ref)
        else:
            warning = "官网已存在收款账户确认书，请在申请执行人信息中核对签名和账户"
            await record("attached" if len(matches) == 1 else "needs_review", warning, warning=warning)
        return
    if files:
        raise HTTPException(409, "官网收款账户确认书栏位已有附件，请先核对后继续")
    if not key:
        warning = "请核对户名、账号和开户行，并确认生成收款账户确认书后更新官网草稿"
        await record("needs_review", warning, warning=warning)
        return
    account_number = account.get("account_number")
    if (_text(account.get("holder")) != name or not document or len(name) > 30
            or not isinstance(account_number, str) or not re.fullmatch(r"[0-9]{6,40}", account_number.strip())):
        warning = "收款人须与申请执行人一致，且账号须为完整数字，请核对账户信息"
        await record("needs_review", warning, warning=warning)
        return
    expected = {"skrxm": name, "zjhm": document, "skrzh": account_number.strip(), "skrkhh": _text(account["bank_name"]),
                "lxfs": _text(account.get("contact_phone") or applicant.get("mobile"))}
    await mark("payment_account", "正在核对官网收款账户及签名确认书")
    try:
        profile = await _execution_signed_payment_profile(api, expected)
        if profile is None and pending.get("kind") == "payment_account_profile":
            raise HTTPException(409, "此前生成收款账户确认书的结果未能回读，请在官网个人信息中核对")
        if profile is None:
            if applicant.get("identity_type") != "legal_entity":
                raise HTTPException(422, "自然人收款账户请先在官网签名制作确认书，保存后可由 Stella 匹配关联")
            if not re.fullmatch(r"1[3-9][0-9]{9}", expected["lxfs"]):
                raise HTTPException(422, "请填写已核对的收款联系方式（11位手机号码）")
            bank = await _execution_payment_bank(api, expected["skrkhh"])
            page = await api("POST", "/yzw-zxfw-ajfw/api/v1/dzqm/dzqmList", {"pageNum": 1, "limit": 1000})
            signatures = page.get("data", page.get("records")) if isinstance(page, dict) else page
            if isinstance(signatures, dict):
                signatures = signatures.get("records") or signatures.get("data")
            signature_rows = signatures if isinstance(signatures, list) else []
            total = _text(page.get("total")) if isinstance(page, dict) else ""
            if total.isdigit() and int(total) > len(signature_rows):
                raise HTTPException(422, "官网签名列表未完整回读，请在官网核对可用签名")
            signature = _service_address_signature([row for row in signature_rows if isinstance(row, dict)])
            if not signature:
                raise HTTPException(422, "官网未匹配到唯一可用的已保存电子签名，请在官网签名制作确认书")
            await mark("payment_account", "正在使用官网已保存签名生成收款账户确认书",
                       pending={"kind": "payment_account_profile", **base})
            await api("POST", _PAYMENT_PROFILE_API + "/add", {
                **expected, **bank, "sfbrzh": "3", "qmPath": _text(signature["osspath"]),
            })
            profile = await _execution_signed_payment_profile(api, expected)
            if profile is None:
                raise HTTPException(409, "官网已接收生成请求但未回读到确认书，请到官网个人信息核对")
    except HTTPException as exc:
        if state.get("pending") or exc.status_code not in {409, 422}:
            raise
        await record("needs_review", str(exc.detail), warning=str(exc.detail))
        return
    attachment_marker = {
        "kind": "payment_account_attachment", **base, "profile_paths": sorted(_payment_document_paths(profile)),
    }
    await mark("payment_account", "正在将收款账户确认书关联至申请执行人", pending=attachment_marker)
    attached = await api("POST", _PAYMENT_ATTACH_API, {
        "dsrId": applicant_id, "layyId": _text(draft["id"]), "fyid": _text(draft["fyid"]),
        "dsrmc": name, "skzhxxId": _text(profile["bh"]), "ssclid": slot_id, "clmc": _text(slot.get("clmc")),
    })
    if isinstance(attached, dict) and _text(attached.get("ssryId")) == applicant_id and _material_reference(attached):
        await mark("payment_account", "官网已确认收款账户确认书关联，正在回读",
                   pending={**attachment_marker, "attachment_ref": _material_reference(attached)})
    await reconcile_attachment()


async def _resolve_execution_court(facts: dict[str, Any], api) -> dict[str, Any]:
    from .automated_filing import _filing_tree_nodes, _normalise_court_name

    court_name, number = _text(facts.get("court_name")), _text(facts.get("basis_number"))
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
    options = await api("GET", "/yzw-zxfw-lafw/api/v3/layy/listMz")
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
    slot_names = [_text(x['name']) for x in slots or []
                  if isinstance(x, dict) and _text(x.get('name')) and _text(x.get('sfxs')) in {"", "1"}]
    original, basis = build_execution_basis_updates(
        facts, {"id": "lookup", "fyid": court_id, "ajlx": EXECUTION_CASE_TYPE},
        options, case, manual_issuer=manual_issuer,
    )
    original.pop("layyId")
    basis.pop("layyId")
    return {"court_id": court_id, "province_id": _text(court["sfId"]), "city": _text(court.get("cs")),
            "original": original, "basis": basis, "slots": slot_names}


async def run_execution_draft(facts: dict[str, Any], materials: list[dict[str, Any]], state: dict[str, Any],
                              api, upload, checkpoint) -> dict[str, Any]:
    """Write a reviewed execution draft; never submit it to the court.

    ``checkpoint`` persists the state before each non-idempotent request.  An
    uncertain request may only be resumed after a unique official read-back.
    """
    from .automated_filing import (
        _agent_payload, _draft_id_from_create_result, _official_filing_applicant, _party_document_number,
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
    selected = _execution_upload_materials(materials)
    if not any(m.get("category") == "execution_application" for m in selected):
        raise HTTPException(422, "请勾选可读取的执行申请书")
    if not any(m.get("category") == "enforcement_basis" for m in selected):
        raise HTTPException(422, "请勾选可读取的执行依据文书")
    for item in selected:
        if not Path(_text(item.get("path"))).is_file():
            raise HTTPException(422, f"材料无法读取：{_text(item.get('name'))}")

    draft_id = _text(state.get("draft_id"))
    if not draft_id and state.get("pending"):
        raise HTTPException(409, "上次创建草稿结果未确认，请先到官网核对，避免重复创建")
    resolution_key = [_text(facts.get(key)) for key in
                      ("court_name", "basis_type", "basis_number", "basis_document_number", "basis_issuer")]
    resolution = state.get("court_resolution") or {}
    if draft_id and resolution.get("key") == resolution_key:
        await mark("resume", "正在核对原官网草稿，继续未完成的步骤")
    else:
        await mark("court", "正在核对法院和原审案件")
        resolution = {**await _resolve_execution_court(facts, api), "key": resolution_key}
    court_id = resolution["court_id"]
    if state.get("court_id") and state["court_id"] != court_id:
        raise HTTPException(409, "该任务已有其他法院的草稿，请在官网核对")
    slot_names = resolution["slots"]
    has_property_slot = any(_execution_slot_kind(slot) == EXECUTION_PROPERTY_SLOT for slot in slot_names)
    available_slots = slot_names if has_property_slot else slot_names + [EXECUTION_PROPERTY_SLOT]
    if state.get("material_slots") != available_slots:
        await mark("court", "已读取官网材料栏位", material_slots=available_slots)
    uploadable, deferred = defer_unavailable_execution_other_materials(selected, slot_names)
    properties = [item for item in uploadable if not has_property_slot
                  and _execution_slot_kind(execution_material_slot(item)) == EXECUTION_PROPERTY_SLOT]
    property_names = {_property_name(item) for item in properties}
    if len(property_names) != len(properties):
        raise HTTPException(422, "财产线索存在同名文件，请区分文件名")
    planned = plan_execution_materials([item for item in uploadable if item not in properties], slot_names)
    keys = [(slot, Path(_text(item.get("path"))).name) for item, slot in planned]
    if len(keys) != len(set(keys)):
        raise HTTPException(422, "同一官网栏位存在同名文件，请先区分文件名")
    planned_names = {(slot, slot + "-" + filename) for slot, filename in keys}
    planned_names.update((EXECUTION_PROPERTY_SLOT, name) for name in property_names)
    if not draft_id:
        profile = await api("GET", "/yzw-zxfw-sxfw/api/v1/user/info")
        payload = {"fyid": court_id, "sfid": resolution["province_id"], "citymc": resolution["city"],
                   **_official_filing_applicant(facts, profile), "ajcx": "", "ajlx": EXECUTION_CASE_TYPE,
                   "tjcgsqsfqr": "", "ajlb": "zx", "pcSqrLx": "", "ftmc": "",
                   "sfzscq": "1501_000010-2", "sfysla": "1501_000010-2", "lafs": 2}
        await mark("create", "正在创建官网草稿", pending={"kind": "create"}, court_id=court_id, court_resolution=resolution)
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
    original = {**resolution["original"], "layyId": draft_id}
    basis = {**resolution["basis"], "layyId": draft_id}
    if ((_text(layy.get("ysajbh")) and _text(layy.get("ysajbh")) != original["ysajbh"])
            or (_text(layy.get("ysajah")) and _case_number(layy.get("ysajah")) != _case_number(original["ysajah"]))):
        raise HTTPException(409, "官网草稿已有其他案号，请先核对")
    previous_bases = detail.get("zxyjs") or []
    if len(previous_bases) > 1 or any(not _matches_execution_basis(item, basis) for item in previous_bases):
        raise HTTPException(409, "官网执行依据与本地信息不一致，请先核对")
    if state.get("court_resolution") != resolution:
        await mark("resume", "已核对官网草稿和执行依据", court_resolution=resolution, court_id=court_id)

    def official_files(slot_name, file_name):
        return [item for slot in detail.get("sscls") or [] if isinstance(slot, dict) and _text(slot.get("clmc")) == slot_name
                for item in slot.get("wjs") or [] if isinstance(item, dict) and _text(item.get("wjmc") or item.get("name")) == file_name]

    uploaded = [entry for entry in state.get("uploaded", []) if isinstance(entry, dict)]
    for entry in uploaded:
        key = (entry.get("slot"), entry.get("name"))
        property_exists = entry.get("clue_id") and any(_text(row.get("id")) == entry["clue_id"] for row in _property_rows(detail))
        if key not in planned_names and (property_exists or official_files(*key)):
            raise HTTPException(409, f"官网仍保留已取消或改栏的材料「{key[1]}」，请移除旧附件后继续")
    retained = [entry for entry in uploaded if (entry.get("slot"), entry.get("name")) in planned_names]
    if retained != uploaded:
        await mark("materials", "已核对官网中移除的旧附件", uploaded=retained)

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
        found = official_files(slot_name, file_name)
        if len(candidates) != 1 or len(found) != 1:
            raise HTTPException(409, "上次材料写入结果未确认，请先在官网核对")
        file_stat = Path(_text(candidates[0].get("path"))).stat()
        version = {"size": file_stat.st_size, "mtime_ns": file_stat.st_mtime_ns}
        if any(pending.get(k) != v for k, v in version.items()):
            raise HTTPException(409, "待确认的材料已发生变化，请先在官网核对")
        recorded = [x for x in state.get("uploaded", []) if isinstance(x, dict) and (x.get("slot") != slot_name or x.get("name") != file_name)]
        await mark("materials", "已回读此前登记的材料", pending=None, uploaded=recorded + [
            {"slot": slot_name, "name": file_name, **version, "reference": _material_reference(found[0])},
        ])
    elif pending.get("kind") == "service_address":
        await _write_execution_service_address(facts, state, api, read, mark)
    elif pending.get("kind") in {"payment_account_profile", "payment_account_attachment"}:
        await _write_execution_payment_account(facts, state, api, read, mark)
    elif pending.get("kind") == "property_clue":
        match = next((item for item in properties if _property_name(item) == pending.get("name")), None)
        if match is None:
            raise HTTPException(409, "待确认的财产线索已移除，请先在官网核对")
        reviewed = _execution_property_documents(match)
        if reviewed and not any(
            isinstance(row, dict) and _text(row.get("ssdw")) == EXECUTION_ROLES["respondents"]
            and _text(row.get("id")) == pending.get("respondent_id") and _party_document_number(row) in reviewed
            for row in detail.get("dsrs") or []
        ):
            raise HTTPException(409, "待确认财产线索的被执行人已变化，请先在官网核对")
        stat = Path(match["path"]).stat()
        if (stat.st_size, stat.st_mtime_ns) != (pending.get("size"), pending.get("mtime_ns")):
            raise HTTPException(409, "待确认的财产线索已变化，请先在官网核对")
        entry = await _read_property_write(api, draft_id, detail, pending)
        retained = [prior for prior in state.get("uploaded", [])
                    if not _is_property_checkpoint(prior, entry["name"], entry["respondent_id"])]
        await mark("materials", "已回读此前登记的财产线索", pending=None, uploaded=retained + [entry])
    elif pending.get("kind") not in (None, "basis"):
        raise HTTPException(409, "上次官网写入结果未确认，请先核对")
    if not _matches_original_case(layy, original):
        await mark("basis", "正在关联执行依据案件" if original["ysajbh"] else "正在按官网手动录入方式写入执行依据")
        await api("PATCH", "/yzw-zxfw-lafw/api/v3/layy/ysxx", original)
        detail, layy = await read()
        if not _matches_original_case(layy, original):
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
        if state.get("pending"):
            raise HTTPException(409, "请先核对上次未确认的官网操作，再保存执行依据")
        await mark("basis", "正在保存执行依据", pending={"kind": "basis"})
        await api("PATCH", "/yzw-zxfw-lafw/api/v3/zxyj", basis)
        detail, layy = await read()
        bases = detail.get("zxyjs") or []
        if len(bases) != 1 or not _matches_execution_basis(bases[0], basis):
            raise HTTPException(502, "执行依据未回读一致，请在官网核对")
        basis = dict(bases[0])
        await mark("basis", "执行依据已回读", pending=None)
    target = build_execution_target_update(facts, basis)
    if not _matches_execution_target(basis, target):
        await mark("basis", "正在保存执行请求及标的信息")
        await api("PATCH", "/yzw-zxfw-lafw/api/v3/zxyj", target)
        detail, layy = await read()
        bases = detail.get("zxyjs") or []
        if len(bases) != 1 or not _matches_execution_basis(bases[0], target):
            raise HTTPException(502, "执行依据未回读一致，请在官网核对")
        if not _matches_execution_target(bases[0], target):
            raise HTTPException(502, "执行请求或标的信息未回读一致")

    for role, parties in (("applicants", applicants), ("respondents", respondents)):
        for index, party in enumerate(parties, 1):
            rows = [x for x in detail.get("dsrs") or [] if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES[role]]
            name, doc = _text(party.get("name")), _text(party.get("document_number"))
            candidates = [x for x in rows if _party_name(x) == name and _party_document_number(x) == doc]
            conflicts = [x for x in rows if (_party_name(x) == name or _party_document_number(x) == doc) and x not in candidates]
            if len(candidates) > 1 or conflicts:
                raise HTTPException(409, "官网当事人存在重复或身份冲突，请先核对")
            payload = execution_party_payload(party, role, layy)
            if (role == "applicants" and party.get("identity_type") == "legal_entity"
                    and not _text(payload.get("sjhm")) and not (candidates and _text(candidates[0].get("sjhm")))):
                preset = _text(facts.get("_execution_company_phone_preset"))
                if preset:
                    payload["sjhm"] = preset
            if candidates and _text(candidates[0].get("id")) and execution_party_matches(candidates[0], payload):
                continue
            await mark("parties", f"正在写入{'申请执行人' if role == 'applicants' else '被执行人'} {index}/{len(parties)}")
            if candidates:
                existing = candidates[0]
                if not _text(existing.get("id")):
                    raise HTTPException(409, "官网当事人记录缺少编号，请先核对")
                if not _text(payload.get("sjhm")) and _text(existing.get("sjhm")):
                    payload["sjhm"] = _text(existing["sjhm"])
                payload.update({"id": _text(existing.get("id")), "edit": True, "noDelete": True})
                await api("PATCH", "/yzw-zxfw-lafw/api/v3/layy/dsr", payload)
            else:
                if state.get("pending"):
                    raise HTTPException(409, "请先核对上次未确认的官网操作，再添加当事人")
                await mark("parties", "正在创建当事人", pending={"kind": "party", "role": role, "document_number": doc})
                await api("POST", "/yzw-zxfw-lafw/api/v3/layy/dsr", payload)
            detail, layy = await read()
            found = [x for x in detail.get("dsrs") or [] if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES[role] and _party_name(x) == name and _party_document_number(x) == doc and _text(x.get("id"))]
            if len(found) != 1:
                raise HTTPException(502, "当事人未唯一回读，请在官网核对")
            if not execution_party_matches(found[0], payload):
                raise HTTPException(502, "当事人证件或负责人信息未回读一致，请在官网核对")
            if not candidates:
                state["pending"] = None
            await mark("parties", "当事人已写入并回读")

    for role, parties in (("applicants", applicants), ("respondents", respondents)):
        expected = {(_text(x.get("name")), _text(x.get("document_number"))) for x in parties}
        actual = {(_party_name(x), _party_document_number(x)) for x in detail.get("dsrs") or []
                  if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES[role] and (_party_name(x) or _party_document_number(x))}
        if actual != expected:
            raise HTTPException(409, "官网当事人与当前核对名单不一致，请先在官网处理")

    official_name = _text(layy.get("ajmc"))
    intended_name = _text(facts.get("case_name")) or official_name or execution_case_name(facts)
    if intended_name and official_name != intended_name:
        await mark("basic_info", "正在补写官网草稿案件名称")
        await api("PATCH", "/yzw-zxfw-lafw/api/v3/layy", {"id": draft_id, "ajmc": intended_name})
        detail, layy = await read()
        if _text(layy.get("ajmc")) != intended_name:
            raise HTTPException(502, "官网草稿未回读到预期的案件名称，请在官网核对")
        await mark("basic_info", "案件名称已写入并回读")

    applicant = next((x for x in detail.get("dsrs") or [] if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES["applicants"] and _party_document_number(x) == _text(applicants[0].get("document_number"))), None)
    if not applicant:
        raise HTTPException(409, "官网未找到申请执行人，不能绑定代理人")
    agent_fields = ("xm", "zjhm", "zyzh", "zyjg", "sjhm", "bdlrid")

    def agent_matches(record, payload):
        return all(not _text(payload.get(k)) or _text(record.get(k)) == _text(payload.get(k)) for k in agent_fields)

    for index, agent in enumerate(agents, 1):
        doc, practice = _text(agent.get("document_number")), _text(agent.get("practice_number"))
        candidates = [x for x in detail.get("dlrs") or [] if isinstance(x, dict) and (_text(x.get("zjhm")) == doc or _text(x.get("zyzh")) == practice)]
        if len(candidates) > 1 or any((_text(x.get("zjhm")) and _text(x.get("zjhm")) != doc) or (_text(x.get("zyzh")) and _text(x.get("zyzh")) != practice) for x in candidates):
            raise HTTPException(409, "官网代理人资料有冲突，请先核对")
        payload = _agent_payload(agent, applicant, layy)
        payload["ssdw"] = EXECUTION_ROLES["applicants"]
        if candidates and _text(candidates[0].get("id")) and agent_matches(candidates[0], payload):
            continue
        await mark("agents", f"正在写入代理人 {index}/{len(agents)}")
        if candidates:
            if not _text(candidates[0].get("id")):
                raise HTTPException(409, "官网代理人记录缺少编号，请先核对")
            payload.update({"id": _text(candidates[0].get("id")), "edit": True, "noDelete": True})
            await api("PATCH", "/yzw-zxfw-lafw/api/v3/layy/dlr", payload)
        else:
            if state.get("pending"):
                raise HTTPException(409, "请先核对上次未确认的官网操作，再添加代理人")
            await mark("agents", "正在创建代理人", pending={"kind": "agent", "document_number": doc})
            await api("POST", "/yzw-zxfw-lafw/api/v3/layy/dlr", payload)
        detail, layy = await read()
        found = [x for x in detail.get("dlrs") or [] if isinstance(x, dict) and _text(x.get("zjhm")) == doc and _text(x.get("bdlrid")) == _text(applicant.get("id"))]
        if len(found) != 1:
            raise HTTPException(502, "代理人与申请人的关系未回读一致")
        if not agent_matches(found[0], payload):
            raise HTTPException(502, "代理人证件或执业信息未回读一致，请在官网核对")
        if not candidates:
            state["pending"] = None
        await mark("agents", "代理人已写入并回读")

    for index, (item, slot_name) in enumerate(planned, 1):
        found_slots = [x for x in detail.get("sscls") or [] if isinstance(x, dict) and _text(x.get("clmc")) == slot_name]
        if len(found_slots) != 1 or not _text(found_slots[0].get("id")):
            raise HTTPException(409, f"官网材料栏位“{slot_name}”未能唯一匹配")
        slot, source = found_slots[0], Path(_text(item.get("path")))
        official_name = slot_name + "-" + source.name
        stat = source.stat()
        file_version = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        files = [x for x in slot.get("wjs") or [] if isinstance(x, dict) and _text(x.get("wjmc") or x.get("name")) == official_name]
        pending = state.get("pending") or {}
        if len(files) > 1:
            raise HTTPException(409, "官网存在重复材料，请先核对")
        if files:
            prior = [x for x in state.get("uploaded", []) if isinstance(x, dict) and x.get("slot") == slot_name and x.get("name") == official_name]
            if (len(prior) != 1 or any(prior[0].get(k) != v for k, v in file_version.items())
                    or (prior[0].get("reference") and prior[0]["reference"] != _material_reference(files[0]))):
                raise HTTPException(409, "官网存在同名材料，但无法确认与当前文件一致，请先核对")
            continue
        if pending:
            raise HTTPException(409, "请先核对上次未确认的官网操作，再上传材料")
        await mark("materials", f"正在处理材料 {index}/{len(planned)}：{_text(item.get('name'))}")
        object_path = await upload(source, court_id, _text(slot.get("cllx")))
        after_upload = source.stat()
        if after_upload.st_size != stat.st_size or after_upload.st_mtime_ns != stat.st_mtime_ns:
            raise HTTPException(409, "材料上传期间发生变化，请重新核对")
        await mark("materials", "正在登记材料", pending={"kind": "material", "slot": slot_name, "name": official_name, **file_version})
        next_index = max([int(x.get("xh") or 0) for x in slot.get("wjs") or [] if isinstance(x, dict)] or [0]) + 1
        await api("POST", "/yzw-zxfw-lafw/api/v3/layy/ssclfj", {
            "wjbh": object_path, "layyid": draft_id, "fyId": court_id, "wjmc": official_name,
            "path": object_path, "ssclid": _text(slot.get("id")), "cllx": _text(slot.get("cllx")),
            "clmc": slot_name, "bccl": "", "name": official_name, "extname": source.suffix.lower().lstrip("."), "url": "", "xh": next_index,
        })
        detail, layy = await read()
        attached = official_files(slot_name, official_name)
        if len(attached) != 1:
            raise HTTPException(502, "材料登记未回读一致，请在官网核对")
        recorded = [x for x in state.get("uploaded", []) if isinstance(x, dict) and (x.get("slot") != slot_name or x.get("name") != official_name)]
        await mark("materials", "材料已上传并回读", pending=None, uploaded=recorded + [
            {"slot": slot_name, "name": official_name, **file_version, "reference": _material_reference(attached[0])},
        ])
    deferred_names = [_text(item.get("name")) for item in deferred]
    official_respondents = [row for row in detail.get("dsrs") or [] if isinstance(row, dict)
                            and _text(row.get("ssdw")) == EXECUTION_ROLES["respondents"]]
    for item in properties:
        source, name = Path(item["path"]), _property_name(item)
        owners = await _property_respondents(item, source, official_respondents)
        if not owners:
            deferred_names.append(name)
            continue
        stat = source.stat()
        version = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        rows = [row for row in _property_rows(detail) if _text(row.get("xsnr")) == name]
        owner_ids = {_text(owner["id"]) for owner in owners}
        if any(_text(row.get("bzxrId")) not in owner_ids for row in rows):
            raise HTTPException(409, f"官网仍保留「{name}」原关联的被执行人，请先核对线索记录")
        for respondent in owners:
            respondent_id = _text(respondent["id"])
            owner_rows = [row for row in rows if _text(row.get("bzxrId")) == respondent_id]
            if owner_rows:
                prior = [entry for entry in state.get("uploaded", [])
                         if _is_property_checkpoint(entry, name, respondent_id)]
                if (len(owner_rows) != 1 or len(prior) != 1 or _text(owner_rows[0]["id"]) != prior[0]["clue_id"]
                        or any(prior[0].get(key) != value for key, value in version.items())):
                    raise HTTPException(409, f"官网已有同名财产线索「{name}」，请核对被执行人和附件")
                files = await _property_files(api, draft_id, owner_rows[0])
                if len(files) != 1 or prior[0].get("reference") != _material_reference(files[0]):
                    raise HTTPException(409, f"财产线索「{name}」的官网附件已发生变化")
                continue
            await mark("materials", f"正在上传财产线索：{name}")
            object_path = await upload(source, court_id, "")
            after_upload = source.stat()
            if any(value != getattr(after_upload, "st_" + key) for key, value in version.items()):
                raise HTTPException(409, "财产线索上传期间发生变化，请重新核对")
            marker = {"kind": "property_clue", "name": name, "respondent_id": respondent_id,
                      "object_path": object_path, **version}
            await mark("materials", f"正在登记财产线索：{name}", pending=marker)
            await api("POST", EXECUTION_PROPERTY_API, {
                "id": "", "layyid": draft_id, "fyId": court_id, "bzxrId": respondent_id,
                "bzxrMc": _party_name(respondent), "xsnr": name, "xsTgr": _text(layy.get("sqrmc")),
                "ywlx": "layy", "path": "layy", "clmc": "线索材料", "edit": True,
                "wjs": [{"wjbh": object_path, "layyid": draft_id, "fyId": court_id, "wjmc": name,
                         "path": object_path, "name": name, "extname": source.suffix.lower().lstrip("."),
                         "url": "", "xh": 1}],
            })
            detail, layy = await read()
            entry = await _read_property_write(api, draft_id, detail, marker)
            retained = [prior for prior in state.get("uploaded", [])
                        if not _is_property_checkpoint(prior, name, respondent_id)]
            await mark("materials", "财产线索已上传并回读", pending=None, uploaded=retained + [entry])
    await _write_execution_service_address(facts, state, api, read, mark)
    await _write_execution_payment_account(facts, state, api, read, mark)
    message = "草稿已写入，请进行提交前复核"
    if deferred_names:
        message += "。以下材料待核对：" + "、".join(deferred_names)
    await mark("complete", message, phase="complete", pending=None)
    return state

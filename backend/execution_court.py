"""Prepare, write and verify application-for-enforcement drafts."""
from __future__ import annotations

import hashlib
import json
import asyncio
import re
import unicodedata
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import HTTPException


EXECUTION_CASE_TYPE = "1501_000001-1002"
# Match only the portal's generated text, never a shorter free-form reason.
# This expression is also used in the controlled browser after the party list renders.
EXECUTION_REASON_TEMPLATE = (
    r"^(?:因)?申请执行人[^。]+与被执行人[^。]+一案，[^。]*法律文书已发生法律效力。"
    r"被执行人未履行/未全部履行生效法律文书确定的给付义务，特向你院申请强制执行。$"
)
EXECUTION_PROPERTY_SLOT = "被申请人财产线索"
EXECUTION_PROPERTY_API = "/yzw-zxfw-lafw/api/v3/layy/zxxs"
_EXECUTION_AGENT_TYPE = "委托代理"
_EXECUTION_AGENT_COUNTRY = "1501_GB0006-156"
_EXECUTION_YES_NO = {"是": "1501_000010-1", "否": "1501_000010-2"}
_FILING_CODE_PATH = "/yzw-zxfw-lafw/api/v3/layy/code"
_EXECUTION_OTHER_SLOT = "其他材料"
_PAYMENT_PROFILE_API = "/yzw-zxfw-yhfw/api/v1/grxx/skzh"
_PAYMENT_ATTACH_API = "/yzw-zxfw-lafw/api/v3/layy/skzhxx"
_PAYMENT_SLOT_CODE = "11800016-36"
_PAYMENT_SLOT_NAME = "收款账户确认书"
_MANUAL_CASE_NUMBER = re.compile(r"\([0-9]{4}\)(?:最高法|[\u4e00-\u9fa5])[0-9]{0,4}[\u4e00-\u9fa5]{1,4}[0-9]{1,10}(?:[-—][0-9]{1,10})?号")
EXECUTION_ROLES = {"applicants": "1501_100225-1", "respondents": "1501_100225-2"}
_COMPANY_PHONE_FIELDS = {"fddbrgddh", "gddh", "sjhm"}
EXECUTION_PERSON_DOCUMENT_TYPES = {
    "居民身份证": ("1501_000015-1", "居民身份证"),
    "身份证": ("1501_000015-1", "居民身份证"),
    "公民身份号码": ("1501_000015-1", "居民身份证"),
    "公民身份证": ("1501_000015-1", "居民身份证"),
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


# These names identify the same document. Travel permits, residence permits,
# and Hong Kong identity cards are separate documents with their own numbers.
_DOCUMENT_TYPE_ALIASES = {
    "居民身份证": {"身份证", "公民身份证", "公民身份号码", "公民身分证", "居民身分证", "身份证号", "身份证号码",
                  "中华人民共和国居民身份证", "中国居民身份证"},
    "香港永久性居民身份证": {"香港永久居民身份证", "香港永久性居民身分证", "香港永久居民身分证"},
    "香港居民身份证": {"香港身份证", "香港居民身分证", "香港身分证"},
    "港澳居民来往内地通行证": {"港澳居民往来内地通行证", "回乡证", "港澳居民回乡证", "香港居民回乡证",
                           "澳门居民回乡证", "香港居民来往内地通行证", "澳门居民来往内地通行证",
                           "港澳居民来往内地通行证(回乡证)", "港澳居民往来内地通行证(回乡证)",
                           "回乡证(港澳居民来往内地通行证)"},
    "港澳居民来往内地通行证(非中国籍)": {"港澳居民往来内地通行证(非中国籍)"},
    "港澳居民居住证": set(),
    "台湾居民来往大陆通行证": {"台湾居民往来大陆通行证", "台胞证"},
    "护照": set(),
}
_DOCUMENT_TYPE_TRADITIONAL = str.maketrans("證來內鄉陸國臺灣護華門", "证来内乡陆国台湾护华门")
_DOCUMENT_PAIR_FIELDS = ("document_type", "document_number", "document_candidates")


def _document_label(value: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", _text(value))).translate(_DOCUMENT_TYPE_TRADITIONAL)


def execution_document_type_key(value: Any) -> str:
    label = _document_label(value)
    return next((key for key, aliases in _DOCUMENT_TYPE_ALIASES.items() if label in aliases), label)


def _document_number_key(value: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", _text(value))).upper()


def _document_number_matches_type(kind: str, number: str) -> bool:
    number = _document_number_key(number)
    if kind == "居民身份证":
        return bool(re.fullmatch(r"[0-9]{17}[0-9X]|[0-9]{15}", number))
    if kind in {"香港永久性居民身份证", "香港居民身份证"}:
        return bool(re.fullmatch(r"[A-Z]{1,2}[0-9]{6}(?:[0-9A]|\([0-9A]\))?", number))
    if kind == "港澳居民来往内地通行证":
        return bool(re.fullmatch(r"[HM][0-9]{8}(?:[0-9]{2})?", number))
    if kind == "港澳居民来往内地通行证(非中国籍)":
        return bool(re.fullmatch(r"[HM]A[0-9]{7}", number))
    return True


def _execution_document_candidates(holder: dict[str, Any], *, include_alternates=True) -> list[tuple[str, str]]:
    extra = holder.get("document_candidates") if include_alternates else None
    candidates, seen = [], set()
    for item in (holder, *(extra if isinstance(extra, list) else [])):
        if not isinstance(item, dict):
            continue
        label = _text(item.get("document_type"))
        number = _text(item.get("document_number"))
        if not label and number and _document_number_matches_type("居民身份证", number):
            label = "居民身份证"
        key = execution_document_type_key(label), _document_number_key(number)
        if label and number and key not in seen:
            candidates.append((label, number))
            seen.add(key)
    return candidates


def _execution_document_holders(facts: dict[str, Any]):
    for role in EXECUTION_ROLES:
        for index, party in enumerate(facts.get(role) or []):
            if not isinstance(party, dict):
                continue
            representative = party.get("legal_representative")
            if party.get("identity_type") == "natural_person":
                yield role, index, party, party
            elif isinstance(representative, dict) and any(representative.get(field) for field in _DOCUMENT_PAIR_FIELDS):
                yield role, index, party, representative


def _identity_fingerprint(fields: tuple[str, ...]) -> str:
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


def _execution_document_key(candidate: tuple[str, str]) -> str:
    label, number = candidate
    return _identity_fingerprint((execution_document_type_key(label), _document_number_key(number)))


def _execution_document_holder_key(party: dict[str, Any], holder: dict[str, Any]) -> str:
    name = _text(party.get("name"))
    if holder is party:
        return _identity_fingerprint(("natural_person", name))
    return _identity_fingerprint(("legal_representative", name, _document_number_key(party.get("document_number")),
                                  _text(holder.get("name"))))


def _execution_document_source(holder: dict[str, Any], candidate_key: str) -> str:
    primary = _execution_document_candidates(holder, include_alternates=False)
    return "primary" if primary and _execution_document_key(primary[0]) == candidate_key else "alternate"


def execution_document_matches(facts: dict[str, Any]) -> dict[str, Any]:
    """Expose only matching results whose holder and paired evidence are still current."""
    run = facts.get("execution_run") or {}
    selections = run.get("identity_documents") if isinstance(run, dict) else None
    matches = {}
    if not isinstance(selections, dict):
        return matches
    for role, index, party, holder in _execution_document_holders(facts):
        group = selections.get(role)
        saved = group.get(str(index)) if isinstance(group, dict) else None
        if not isinstance(saved, dict) or saved.get("holder") != _execution_document_holder_key(party, holder):
            continue
        candidate_key, label = saved.get("candidate"), _text(saved.get("label"))
        if label and any(_execution_document_key(pair) == candidate_key for pair in _execution_document_candidates(holder)):
            matches.setdefault(role, {})[str(index)] = {
                "label": label, "verified": saved.get("verified") is True,
                "source": _execution_document_source(holder, candidate_key),
            }
    return matches


def _execution_document_options(codes: Any) -> list[tuple[str, str]]:
    rows = codes.get("sfzjlx") if isinstance(codes, dict) else None
    options = list(dict.fromkeys((_text(item.get("value")), _text(item.get("text")))
                                 for item in rows if isinstance(item, dict)
                                 and _text(item.get("value")) and _text(item.get("text")))) if isinstance(rows, list) else []
    if not options or len({code for code, _ in options}) != len(options):
        raise HTTPException(502, "暂未从官网读取到有效的证件类型选项，请稍后更新草稿")
    return options


def _known_document_type_match(source: str, official: str) -> bool:
    return source == official or (source == "香港永久性居民身份证" and official == "香港居民身份证")


def _direct_document_options(label: str, options: list[tuple[str, str]]) -> list[tuple[str, str]]:
    exact = [option for option in options if _document_label(option[1]) == _document_label(label)]
    kind = execution_document_type_key(label)
    equivalent = [option for option in options if _known_document_type_match(kind, execution_document_type_key(option[1]))]
    return exact or equivalent


async def _choose_execution_document(candidates, options, saved, classify_document):
    if not candidates:
        return None, "document_pair_missing"
    admissible = [(label, number) for label, number in candidates
                  if _document_number_matches_type(execution_document_type_key(label), number)]
    if not admissible:
        return None, "document_number_format"
    matches = [(candidate, _direct_document_options(candidate[0], options)) for candidate in admissible]
    direct = [(candidate, choices[0]) for candidate, choices in matches if len(choices) == 1]
    for candidate, option in direct:
        numbers = {_document_number_key(pair[1]) for pair, match in direct if match == option}
        if len(numbers) == 1:
            return (candidate, option), ""
    if direct:
        return None, "document_number_conflict"
    saved_option = (saved.get("code"), saved.get("label"))
    if saved_option in options:
        previous = next((item for item in admissible if _execution_document_key(item) == saved.get("candidate")), None)
        if previous:
            return (previous, saved_option), ""
    # A known document with no corresponding option must never be remapped to
    # another known document. The model can identify unfamiliar source labels.
    unresolved = [candidate for candidate, choices in matches if not choices
                  and execution_document_type_key(candidate[0]) not in _DOCUMENT_TYPE_ALIASES]
    if unresolved and classify_document:
        choice = await classify_document([label for label, _ in unresolved], [label for _, label in options])
        if (isinstance(choice, (tuple, list)) and len(choice) == 2 and all(type(index) is int for index in choice)
                and 0 <= choice[0] < len(unresolved) and 0 <= choice[1] < len(options)):
            candidate, option = unresolved[choice[0]], options[choice[1]]
            if not _document_number_matches_type(execution_document_type_key(option[1]), candidate[1]):
                return None, "document_number_format"
            if sum(execution_document_type_key(label) == execution_document_type_key(candidate[0])
                   for label, _ in unresolved) > 1:
                return None, "document_number_conflict"
            if sum(label == option[1] for _, label in options) == 1:
                return (candidate, option), ""
    if unresolved or any(choices for _, choices in matches):
        return None, "document_option_uncertain"
    return None, "document_option_unavailable"


def _execution_document_problem(prefix: str, reason: str, candidates: list[tuple[str, str]], *, natural: bool) -> str:
    count = len(candidates)
    if reason == "document_pair_missing":
        return f"{prefix}缺少完整的证件类型和号码，请从原件补录一组证件信息。"
    if reason == "document_number_conflict":
        return f"{prefix}同一证件类型有多个号码，请核对原件并保留正确的一组。"
    if reason == "document_option_uncertain":
        return f"{prefix}的证件类型未能与官网选项唯一匹配，请核对原件上的证件名称。"
    action = "如有另一份证件，请同时补录它的类型和号码。" if count == 1 else "请核对其他证件的类型和号码。"
    if reason == "document_number_format":
        if count == 1 and not natural:
            kind = execution_document_type_key(candidates[0][0])
            described = f"一组「{kind}」信息" if kind in _DOCUMENT_TYPE_ALIASES else "一组证件信息"
            return f"{prefix}当前只有{described}，号码格式与证件类型不符。请核对原件。{action}"
        return f"{prefix}的证件号码格式与证件类型不符，请核对原件。{action}"
    return f"官网没有与{prefix}的证件类型对应的选项。{action}"


def _applied_execution_documents(facts: dict[str, Any], selected: dict[str, Any], *,
                                 official_parties=()) -> tuple[dict[str, Any], dict]:
    from .automated_filing import _party_document_number, _party_name

    facts = {**facts, **{role: list(facts.get(role) or []) for role in EXECUTION_ROLES}}
    options = {}
    for role, index, party, holder in _execution_document_holders(facts):
        saved = selected.get(role, {}).get(str(index), {})
        if saved.get("holder") and saved["holder"] != _execution_document_holder_key(party, holder):
            continue
        candidate = next((item for item in _execution_document_candidates(holder)
                          if _execution_document_key(item) == saved.get("candidate")), None)
        if candidate and saved.get("code") and saved.get("label"):
            kind = execution_document_type_key(saved["label"])
            number = (_document_number_key(candidate[1]) if kind in {
                "居民身份证", "香港永久性居民身份证", "香港居民身份证", "港澳居民来往内地通行证",
                "港澳居民来往内地通行证(非中国籍)",
            } else candidate[1])
            if party is holder:
                existing = [_party_document_number(row) for row in official_parties if isinstance(row, dict)
                            and _text(row.get("ssdw")) == EXECUTION_ROLES[role]
                            and _party_name(row) == _text(party.get("name"))
                            and _document_number_key(_party_document_number(row)) == _document_number_key(number)]
                if len(existing) == 1:
                    number = existing[0]
            document = {**holder, "document_type": saved["label"], "document_number": number}
            facts[role][index] = document if party is holder else {**party, "legal_representative": document}
            options[role, index] = (saved["code"], saved["label"])
    return facts, options


async def resolve_execution_identity_documents(facts, codes, *, classify_document=None, state=None, official_parties=()):
    from .automated_filing import _gender_from_id_number, _party_document_number, _party_name

    previous = (state or {}).get("identity_documents") or {}
    holders = list(_execution_document_holders(facts))
    if not holders:
        return {}
    options = _execution_document_options(codes)
    selected, issues = {}, []
    for role, index, party, holder in holders:
        natural = party is holder
        title = "申请执行人" if role == "applicants" else "被执行人"
        prefix = f"{title} {index + 1}" + ("" if natural else "法定代表人")
        field = "document_type" if natural else "legal_representative"
        candidates = _execution_document_candidates(holder)
        rows = [row for row in official_parties if isinstance(row, dict)
                and _text(row.get("ssdw")) == EXECUTION_ROLES[role] and _party_name(row) == _text(party.get("name"))]
        if natural and len(rows) == 1:
            # Reuse the already identified natural party when its document is
            # still among the evidence. Never add a second row for the name.
            number = _document_number_key(_party_document_number(rows[0]))
            if number:
                candidates = [item for item in candidates if _document_number_key(item[1]) == number]
                if not candidates:
                    issues.append({"field": "document_number", "role": role, "index": index,
                                   "reason": "existing_document_number_mismatch",
                                   "message": f"{prefix}的证件号码与现有官网草稿不一致，请先核对"})
                    continue
        holder_key = _execution_document_holder_key(party, holder)
        saved = previous.get(role, {}).get(str(index), {})
        if saved.get("holder") and saved["holder"] != holder_key:
            saved = {}
        choice, reason = await _choose_execution_document(candidates, options, saved, classify_document)
        if not choice:
            issues.append({"field": field, "role": role, "index": index, "reason": reason,
                           "candidate_count": len(candidates),
                           "message": _execution_document_problem(prefix, reason, candidates, natural=natural)})
            continue
        candidate, (code, label) = choice
        if natural and _text(party.get("gender")) not in {"男", "女", "1", "2"} and (
                execution_document_type_key(label) != "居民身份证" or not _gender_from_id_number(_document_number_key(candidate[1]))[0]):
            issues.append({"field": "gender", "role": role, "index": index, "message": f"请补充或核对{prefix}的性别"})
            continue
        candidate_key = _execution_document_key(candidate)
        source_type = execution_document_type_key(candidate[0])
        selection = {"candidate": candidate_key, "holder": holder_key, "code": code, "label": label,
                     "verified": False, "source": _execution_document_source(holder, candidate_key)}
        if source_type in _DOCUMENT_TYPE_ALIASES:
            selection["source_type"] = source_type
        if len(rows) == 1 and _text(rows[0].get("id")):
            row = rows[0]
            code_field, number_field = ("zjlx", "zjhm") if natural else ("fddbrzjlx", "fddbrzjhm")
            selection["verified"] = (_party_document_number(row) == _text(party.get("document_number")) or natural) and (
                _text(row.get(code_field)) == code
                and _document_number_key(row.get(number_field)) == _document_number_key(candidate[1]))
        selected.setdefault(role, {})[str(index)] = selection
    if issues:
        raise HTTPException(422, {"message": issues[0]["message"], "issues": issues, "identity_documents": selected})
    return selected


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
    code, label = resolve_basis_category(facts.get("basis_type", ""), official_options)
    if label == "国内仲裁":
        from .execution_filing import arbitration_basis_issues

        issues = arbitration_basis_issues(facts)
        if issues:
            raise HTTPException(422, {"message": issues[0]["message"], "issues": issues})
        # The portal's original-case picker is restricted to these court categories.
        if linked_case or code.rsplit("-", 1)[-1] in {"1", "2", "3", "4", "10"}:
            raise HTTPException(422, "官网仲裁类别与原审案件选项冲突，请核对")
        number = _text(facts["basis_document_number"])
        issuer_id, issuer_name = "", issuer
    elif linked_case is not None:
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
    original["ysajah"] = "" if label == "国内仲裁" else number
    basis = {"layyId": draft_id, "fyId": court_id, "zxyjlb": code, "zxyjmc": label,
             "zxyjAh": number, "jbjg": issuer_id, "jbjgMc": issuer_name}
    return original, basis


def _execution_target_values(facts: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    payload, issues = {}, []
    for field, official, label in (("request", "zxqq", "执行请求"), ("execution_reason", "zxyjzw", "执行理由")):
        value = _text(facts.get(field))
        payload[official] = value
        if not value:
            source_issue = _text(facts.get("execution_reason_issue")) if field == "execution_reason" else ""
            issues.append({"field": field, "message": source_issue or f"请补充{label}"})
        elif len(value.encode("utf-16-le")) // 2 > 1000:
            message = ("执行理由全文已保留，超过官网输入框的 1000 字限制"
                       if field == "execution_reason" else f"{label}超过官网的 1000 字限制")
            issues.append({"field": field, "message": message})
    labels = [item.strip() for item in re.split(r"[、,，;；\n]+", _text(facts.get("target_types"))) if item.strip()]
    if len(labels) != len(set(labels)) or any(label not in EXECUTION_TARGETS for label in labels):
        issues.append({"field": "target_types", "message": "请核对执行标的类型（金钱给付、行为、财产性权益、动产或不动产）"})
        return payload, issues
    payload["sqzxbdzl"] = ",".join(EXECUTION_TARGETS[label][0] for label in labels)
    for label, (_, local_key, official_key) in EXECUTION_TARGETS.items():
        value = _text(facts.get(local_key))
        if label not in labels:
            if value:
                issues.append({"field": "target_types", "message": f"请先在执行标的类型中选择「{label}」"})
            payload[official_key] = None if label == "金钱给付" else ""
            continue
        if not value:
            issues.append({"field": local_key, "message": f"请补充「{label}」的执行标的信息"})
        elif label == "金钱给付" and not re.fullmatch(r"(?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,2})?", value):
            issues.append({"field": local_key, "message": "请核对申请执行标的金额（最多两位小数）"})
        elif len(value) > 300:
            issues.append({"field": local_key, "message": f"「{label}」的执行标的信息不能超过 300 字"})
        payload[official_key] = value
    return payload, issues


def build_execution_target_update(facts: dict[str, Any], basis: dict[str, Any]) -> dict[str, Any]:
    """Prepare the reviewed execution reason, request and target details."""
    values, issues = _execution_target_values(facts)
    if issues:
        raise HTTPException(422, issues[0]["message"])
    return {**basis, **values}


def _execution_company_phone_fields(template: Any) -> dict[str, str]:
    result = {}
    for role, official_role in (("applicants", "yg"), ("respondents", "bg")):
        group = template.get(official_role) if isinstance(template, dict) else None
        fields = group.get("fr") if isinstance(group, dict) else None
        if not isinstance(fields, list):
            result[role] = ""
            continue
        matches = [_text(field.get("cFieldName")) for field in fields if isinstance(field, dict)
                   and re.sub(r"\s+", "", _text(field.get("cFieldLabel"))) == "联系电话"]
        result[role] = matches[0] if len(matches) == 1 and matches[0] in _COMPANY_PHONE_FIELDS else ""
    return result


def _execution_agent_address_field(template: Any) -> str:
    group = template.get("dlr") if isinstance(template, dict) else None
    fields = group.get("ls") if isinstance(group, dict) else None
    if not isinstance(fields, list):
        return ""
    names = [(re.sub(r"[\s*＊]", "", _text(field.get("cFieldLabel"))), _text(field.get("cFieldName")))
             for field in fields if isinstance(field, dict)]
    matches = {name for label, name in names if label == "现住址"}
    if not matches:
        matches = {name for label, name in names if label in {"住址", "联系地址"}}
    key = next(iter(matches)) if len(matches) == 1 else ""
    return key if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{1,24}", key) else ""


def _execution_party_phone_field(party: dict[str, Any], role: str, resolution: dict[str, Any]) -> str:
    if party.get("identity_type") == "natural_person":
        return "sjhm"
    return (resolution.get("company_phone_fields") or {}).get(role, "fddbrgddh")


def execution_party_payload(party: dict[str, Any], role: str, draft: dict[str, Any], *,
                            company_phone_field: str = "fddbrgddh",
                            facts: dict | None = None, existing: dict | None = None,
                            document_option: tuple[str, str] | None = None) -> dict[str, Any]:
    """Reuse the civil identity adapter, substituting the official execution role."""
    from .automated_filing import _party_payload
    if role not in EXECUTION_ROLES:
        raise HTTPException(422, "不支持的执行当事人角色")
    if _text(draft.get("ajlx")) != EXECUTION_CASE_TYPE:
        raise HTTPException(409, "官网草稿不是申请执行类型")
    payload = _party_payload(party, "plaintiffs" if role == "applicants" else "defendants", draft,
                             execution=True, facts=facts, existing=existing)
    payload["ssdw"] = EXECUTION_ROLES[role]
    if party.get("identity_type") == "natural_person":
        label = _text(party.get("document_type")) or "居民身份证"
        option = document_option or EXECUTION_PERSON_DOCUMENT_TYPES.get(label)
        if not option:
            raise HTTPException(422, f"自然人证件类型“{label}”暂不支持自动写入，请在官网核对")
        payload["zjlx"], payload["czjlx"] = option
        if document_option and execution_document_type_key(option[1]) != "居民身份证":
            payload.update(csrq="", nl="")
    else:
        # The execution wizard renders company registration and representative
        # nationality separately. The civil adapter only has the latter (gj).
        payload.update({"zcdq": payload["gj"], "czcdq": payload["cgj"]})
        company_phone = payload.pop("fddbrgddh", "")
        if company_phone_field in _COMPANY_PHONE_FIELDS and _text(party.get("mobile")):
            payload[company_phone_field] = company_phone
        representative = party.get("legal_representative") if isinstance(party.get("legal_representative"), dict) else {}
        if _text(representative.get("document_number")):
            label = _text(representative.get("document_type")) or "居民身份证"
            option = document_option or EXECUTION_PERSON_DOCUMENT_TYPES.get(label)
            if not option:
                raise HTTPException(422, f"法定代表人证件类型“{label}”暂不支持自动写入，请在官网核对")
            payload["fddbrzjlx"], payload["cfddbrzjlx"] = option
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
            "fddbrsjhm": "法定代表人联系电话", "fddbrgddh": "联系电话", "gddh": "联系电话",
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
        return _EXECUTION_OTHER_SLOT
    return EXECUTION_MATERIAL_SLOTS.get(category, _EXECUTION_OTHER_SLOT)


def _execution_slot_kind(value: str) -> str:
    name = re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))
    name = re.sub(r"\((?:如有|选传|选填|非必传|非必填)\)$", "", name)
    if name == "线索材料" or re.fullmatch(r"(?:被申请人|被执行人|被保全人)?财产线索(?:材料|及(?:相关)?(?:(?:证据|证明)?材料|证据|证明))?", name):
        return EXECUTION_PROPERTY_SLOT
    if re.fullmatch(r"其[他它](?:(?:诉讼|立案|执行|补充|相关|证明|与(?:案件|执行)相关的)?(?:材料|资料))?", name):
        return _EXECUTION_OTHER_SLOT
    return name


def _execution_upload_materials(materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from .execution_filing import execution_is_payment_account_source

    return [item for item in materials if isinstance(item, dict) and item.get("selected") and item.get("readable")
            and not item.get("generated_online") and not execution_is_payment_account_source(item)
            and _execution_slot_kind(execution_material_slot(item)) != _PAYMENT_SLOT_NAME]


def _execution_material_destination(item: dict[str, Any], slot_names: list[str]) -> str:
    desired = execution_material_slot(item)
    # An explicit portal label wins over semantic aliases. Default mappings
    # require uniqueness, even if one of two synonyms is spelled exactly.
    exact = [name for name in slot_names if name == desired]
    matches = exact if _text(item.get("official_slot")) and exact else [
        name for name in slot_names if _execution_slot_kind(name) == _execution_slot_kind(desired)
    ]
    return matches[0] if len(matches) == 1 else ""


def _execution_skip_unmapped_other(item: dict[str, Any], slot_names: list[str]) -> bool:
    return (_execution_slot_kind(execution_material_slot(item)) == _EXECUTION_OTHER_SLOT
            and all(_execution_slot_kind(name) != _EXECUTION_OTHER_SLOT for name in slot_names))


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


def _property_content(item: dict[str, Any], party: dict[str, Any]) -> str:
    from .automated_filing import _party_document_number
    from .execution_filing import substantive_property_content

    number = _party_document_number(party)
    matches = [_text(row.get("content")) for row in item.get("property_clues", [])
               if number and _party_document_number(row) == number]
    if len(matches) != 1 or not substantive_property_content(matches[0], _property_name(item)):
        return ""
    return matches[0].replace("\r\n", "\n")


def _property_files_named(row, name):
    return [file for file in row.get("wjs") or [] if isinstance(file, dict)
            and _text(file.get("wjmc") or file.get("name")) == name]


async def _read_property_write(api, draft_id: str, detail: dict[str, Any], marker: dict[str, Any]) -> dict[str, Any]:
    name = marker["name"]
    matches = []
    for row in _property_rows(detail):
        if _text(row.get("bzxrId")) != marker["respondent_id"]:
            continue
        content = _text(row.get("xsnr")).replace("\r\n", "\n")
        if not content or _identity_fingerprint((content,)) != marker.get("content_hash"):
            continue
        row["wjs"] = await _property_files(api, draft_id, row)
        matches.extend((row, file) for file in _property_files_named(row, name)
                       if _text(file.get("wjbh") or file.get("path")) == marker["object_path"])
    if len(matches) != 1:
        raise HTTPException(409, f"财产线索「{name}」的被执行人、线索内容或附件未回读一致，请先在官网核对")
    row, file = matches[0]
    return {"slot": EXECUTION_PROPERTY_SLOT, "name": name, "size": marker["size"],
            "mtime_ns": marker["mtime_ns"], "clue_id": _text(row["id"]), "content_hash": marker["content_hash"],
            "respondent_id": marker["respondent_id"], "reference": _material_reference(file)}


def _execution_property_documents(item: dict[str, Any]) -> list[str]:
    explicit = item.get("property_respondents", [item.get("property_respondent")])
    return list(dict.fromkeys(re.sub(r"\s+", "", value).upper() for value in explicit
                         if isinstance(value, str) and value.strip())) if isinstance(explicit, list) else []


def _property_owner_statements(text: str, respondents: list[dict[str, Any] | str]) -> Iterator[tuple[str, set[str]]]:
    from .automated_filing import _party_name

    names = {re.sub(r"\s+", "", _party_name(party) if isinstance(party, dict) else party)
             for party in respondents if isinstance(party, (dict, str))}
    names.discard("")
    if not names:
        return
    alternatives = [r"\s*".join(map(re.escape, name)) for name in sorted(names, key=len, reverse=True)]
    name_pattern = "(?:" + "|".join(alternatives) + ")"
    role = r"(?:被执行人|被申请人|被保全人)\s*[：:]?\s*"
    owner = rf"(?:{role})?{name_pattern}"
    more_owners = rf"(?:\s*[、，,及和与]\s*{owner})*"
    owner_list = rf"{owner}{more_owners}"
    named_targets = rf"{role}{name_pattern}{more_owners}"
    # Match affirmative designations and the named targets of operative measures.
    # A bare party name in the procedural history does not establish ownership.
    labelled = r"(?<![原非])(?:权利人|产权人|财产所有人|所有权人|户名)\s*(?:[：:]|为)\s*"
    action = r"(?:继续|续行)?\s*(?:予以)?\s*(?:查封|冻结|扣押|续封|续冻|续扣)(?:[、或](?:查封|冻结|扣押))*"
    boundary = rf"(?:^|[\n，,。；;：:]|{action})\s*"
    property_type = r"(?:银行存款|银行账户|账户资金|股权|不动产|房屋|房产|车辆|设备|财产|土地使用权)"
    possession = r"(?:名下(?:的)?|(?:所有|持有|享有)?的)"
    property_intro = r"(?:下列|以下|上述|前述|列明|涉案)?\s*"
    operative_start = r"(?:^|[\n。；;：:])\s*(?:[一二三四五六七八九十0-9]+[、.．]\s*)?(?:对|将)\s*"
    negative_action = re.compile(rf"(?:不予|无需|不得|未|不|解除|撤销|取消)\s*(?:予以)?\s*{action}")
    statements = re.finditer(
        rf"{labelled}(?P<labelled>{owner_list})(?=[^\S\n]*(?:[\n，,。；;]|$))"
        rf"|{boundary}(?P<designated>{owner_list})(?:的)?\s*名下"
        rf"|{action}\s*(?P<account>{owner})\s*[于在][^。；;\n]{{2,100}}银行[^。；;\n]{{0,60}}开[立设]"
        rf"|{action}\s*(?P<attached>{owner_list})\s*{possession}\s*{property_intro}{property_type}"
        rf"|{operative_start}(?P<targeted>{owner_list})\s*{possession}\s*{property_intro}{property_type}[^。；;]{{0,80}}?{action}"
        rf"|{operative_start}(?P<role_target>{named_targets})\s*[,，]?\s*{action}",
        text,
        re.MULTILINE,
    )
    for statement in statements:
        quote = statement[0].lstrip("\n，,。；;：: ")
        quote_start = statement.end() - len(quote)
        prefix = re.split(r"[\n。；;：:]", text[max(0, quote_start - 8):quote_start])[-1]
        if not statement.group("labelled") and negative_action.search(prefix + quote):
            continue
        owners = (statement.group("labelled") or statement.group("designated") or statement.group("account") or statement.group("attached")
                  or statement.group("targeted") or statement.group("role_target") or "")
        yield quote, {
            re.sub(r"\s+", "", candidate[0]) for candidate in re.finditer(name_pattern, owners)
        }


def execution_property_owner_evidence(text: str, respondents: list[dict[str, Any] | str]) -> list[str]:
    """Retain literal ownership statements from native or transcribed material."""
    return list(dict.fromkeys(quote for quote, _ in _property_owner_statements(text, respondents)))


def execution_property_quotes(text: str, respondents: list[dict[str, Any]]) -> list[dict[str, str]]:
    """For local transcription, keep only literal, single-owner asset lines for review."""
    from .automated_filing import _party_document_number

    quotes = {}
    for line in re.split(r"[\n。；;]", text):
        if not re.search(r"(?:账号|账户|卡号|银行|产权证|权证|车牌|坐落|房产|不动产|股权).{0,120}\d", line):
            continue
        if re.search(r"不予|解除|未予|撤销|无法辨认|申请执行人收款", line):
            continue
        owners = _property_owners_from_evidence(line, respondents)
        if len(owners) == 1 and (number := _party_document_number(owners[0])):
            quotes.setdefault(number, {})[line.strip()] = None
    return [{"document_number": number, "content": "\n".join(lines), "pages": ""}
            for number, lines in quotes.items() if sum(len(line)+1 for line in lines) <= 10000]


def _property_owners_from_evidence(text: str, respondents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from .automated_filing import _party_name

    names = {name for _, owners in _property_owner_statements(text, respondents) for name in owners}
    matches = [party for party in respondents if re.sub(r"\s+", "", _party_name(party)) in names]
    return matches if len(matches) == len(names) else []


def _property_version(item: dict[str, Any]) -> dict[str, int]:
    source = Path(_text(item.get("path")))
    try:
        stat = source.stat()
    except OSError:
        return {}
    return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _property_evidence_text(item: dict[str, Any], version: dict[str, int]) -> str:
    evidence = item.get("property_owner_evidence")
    if (version and isinstance(evidence, list) and item.get("size_bytes") == version["size"]
            and item.get("mtime_ns") == version["mtime_ns"]):
        return "\n".join(quote for quote in evidence if isinstance(quote, str))
    return ""


def _property_respondent_key(party: dict[str, Any]) -> str:
    from .automated_filing import _party_document_number, _party_name

    return _identity_fingerprint((re.sub(r"\s+", "", _party_name(party)), _party_document_number(party)))


def execution_property_matches(facts: dict[str, Any], materials: list[dict[str, Any]]) -> dict[str, Any]:
    """Project evidence-based choices separately from the user's manual selections."""
    from .automated_filing import _party_document_number, _party_name

    run = facts.get("execution_run") or {}
    targets = run.get("property_targets") or {}
    reviewed_respondents = facts.get("respondents") or []
    facts, _ = _applied_execution_documents(facts, run.get("identity_documents") or {})
    respondents = [party for party in facts.get("respondents") or [] if isinstance(party, dict)]
    result = {}
    for index, item in enumerate(materials):
        if (not isinstance(item, dict) or not item.get("readable") or _execution_property_documents(item)
                or _execution_slot_kind(execution_material_slot(item)) != EXECUTION_PROPERTY_SLOT):
            continue
        name = _property_name(item)
        target = targets.get(name) or {}
        if not item.get("property_owner_evidence") and target.get("source") != "material":
            continue
        version = _property_version(item)
        if not version:
            continue
        target_current = (target.get("source") == "material" and target.get("path") == item.get("path")
                          and all(target.get(key) == value for key, value in version.items()))
        text = _property_evidence_text(item, version)
        owners = _property_owners_from_evidence(text, respondents)
        if not owners and not text and target_current:
            known = set(target.get("respondent_keys") or [])
            owners = [party for party in respondents if _property_respondent_key(party) in known]
            if len(owners) != len(known):
                owners = []
        if not owners or not all(_party_document_number(party) for party in owners):
            continue
        keys = {_property_respondent_key(party) for party in owners}
        if len(keys) != len(owners):
            continue
        verified = False
        if target_current and keys == set(target.get("respondent_keys") or []):
            ids = set(target.get("respondent_ids") or [])
            checked = {entry.get("respondent_id") for entry in run.get("uploaded", [])
                       if isinstance(entry, dict) and entry.get("name") == name and entry.get("clue_id")
                       and entry.get("content_hash") and not facts.get("execution_local_changes")
                       and all(entry.get(key) == value for key, value in version.items())}
            verified = len(ids) == len(keys) and ids <= checked
        owner_objects = {id(party) for party in owners}
        reviewed_owners = [reviewed_respondents[i] for i, party in enumerate(facts["respondents"])
                           if id(party) in owner_objects]
        result[str(index)] = {
            "respondents": [{"name": _party_name(party), "document_number": _party_document_number(party)}
                            for party in reviewed_owners],
            "verified": verified,
        }
    return result


async def _property_respondents(item: dict[str, Any], source: Path, respondents: list[dict[str, Any]],
                                version: dict[str, int]) -> list[dict[str, Any]]:
    from .automated_filing import _party_document_number, _read_text

    reviewed = _execution_property_documents(item)
    if reviewed:
        matches = [party for party in respondents if _party_document_number(party) in reviewed]
        if (len(matches) == len(reviewed)
                and {_party_document_number(party) for party in matches} == set(reviewed)
                and len({_text(party.get("id")) for party in matches if _text(party.get("id"))}) == len(reviewed)):
            return matches
        return []
    owners = _property_owners_from_evidence(_property_evidence_text(item, version), respondents)
    if not owners:
        raw_text = await asyncio.get_running_loop().run_in_executor(None, _read_text, source)
        owners = _property_owners_from_evidence(raw_text, respondents)
    ids = {_text(party.get("id")) for party in owners} - {""}
    return owners if len(ids) == len(owners) else []


def _is_property_checkpoint(entry: dict[str, Any], name: str, respondent_id: str) -> bool:
    return bool(entry.get("clue_id") and entry.get("name") == name and entry.get("respondent_id") == respondent_id)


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
            and _text(record.get("jbjg")) == _text(expected["jbjg"])
            and (expected["zxyjmc"] != "国内仲裁" or (
                _text(record.get("zxyjmc")) == expected["zxyjmc"]
                and _case_number(record.get("jbjgMc")) == _case_number(expected["jbjgMc"]))))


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
                             state: dict[str, Any], response: Any, *, agent_address_default="") -> dict[str, Any]:
    """Compare a read-only official snapshot with the lawyer's local review."""
    from .automated_filing import (_agent_payload, _agent_principal_id, _normalise_court_name, _party_document_number, _party_name,
                                   _material_names, _material_version_matches)
    from .execution_filing import normalize_execution_payment_account

    facts = execution_draft_facts(facts)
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
        issuer_key = _case_number if facts.get("basis_type") == "国内仲裁" else _normalise_court_name
        if _text(facts.get("basis_issuer")) and issuer_key(basis.get("jbjgMc")) != issuer_key(facts["basis_issuer"]):
            warnings.append("作出执行依据单位与本地不一致")
        target, target_issues = _execution_target_values(facts)
        for target_issue in target_issues:
            if target_issue["field"] == "execution_reason":
                issue("execution_reason", target_issue["message"])
            else:
                warnings.append(target_issue["message"])
        if not target_issues:
            if _text(basis.get("zxyjzw")) != target["zxyjzw"]:
                issue("execution_reason", "官网执行理由与本地全文不一致")
            if not _matches_execution_target(basis, {**target, "zxyjzw": basis.get("zxyjzw")}):
                warnings.append("执行请求或执行标的与本地不一致")

    parties = [row for row in detail.get("dsrs") or [] if isinstance(row, dict)]
    facts, document_options = _applied_execution_documents(facts, state.get("identity_documents") or {}, official_parties=parties)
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
            phone_field = _execution_party_phone_field(party, role, state.get("court_resolution") or {})
            try:
                payload = execution_party_payload(party, role, layy, company_phone_field=phone_field,
                                                  facts=facts, existing=row,
                                                  document_option=document_options.get((role, index - 1)))
            except HTTPException as exc:
                warnings.append(f"{prefix} {exc.detail}")
                continue
            mismatches = _execution_party_field_mismatches(row, payload)
            if role == "applicants" and not _text(row.get(phone_field)) and "联系电话" not in mismatches:
                mismatches.append("联系电话")
            if role == "applicants" and "联系电话" in mismatches:
                if not phone_field:
                    message = f"{prefix}的联系电话栏位未能在官网模板唯一匹配，请在官网核对"
                else:
                    message = f"{prefix}的联系电话与本地不一致" if _text(row.get(phone_field)) else f"{prefix}缺少联系电话"
                issue("applicant_phone", message, index=index - 1)
                mismatches.remove("联系电话")
            if role == "respondents" and not phone_field and _text(party.get("mobile")):
                warnings.append(f"{prefix}的联系电话栏位未能在官网模板唯一匹配，请在官网核对")
            if mismatches:
                warnings.append(f"{prefix}下列字段为空或与本地不一致：" + "、".join(mismatches))

    agents = [row for row in detail.get("dlrs") or [] if isinstance(row, dict)]
    expected_agents = [(index, row) for index, row in enumerate(facts.get("agents") or [], 1)
                       if isinstance(row, dict) and _text(row.get("name"))]
    agent_resolution = state.get("court_resolution") or {}
    for index, agent in expected_agents:
        prefix = f"代理人 {index}"
        try:
            rows = [{**r, "bdlrid": _agent_principal_id(r)} for r in agents
                    if _text(r.get("zjhm")) == _text(agent.get("document_number"))
                    and _agent_principal_id(r) in applicant_ids]
        except HTTPException as exc:
            warnings.append(f"{prefix}：{exc.detail}")
            continue
        if len(rows) != 1:
            warnings.append(f"{prefix}的证件号码或代理关系未回读一致")
            continue
        record = rows[0]
        represented = next(party for party in parties if _text(party.get("id")) == _text(record.get("bdlrid")))
        try:
            payload = _agent_payload(agent, represented, layy)
        except HTTPException as exc:
            warnings.append(f"{prefix}：{exc.detail}")
            continue
        payload.update(_execution_agent_extra_fields(agent, agent_resolution, agent_address_default))
        for field, label in _execution_agent_field_mismatches(record, payload, agent_resolution):
            if field == "representation_mode":
                warnings.append(f"{prefix}的代理类型未回读为委托代理，更新官网草稿时会自动补写")
            else:
                issue("agent_field", f"{prefix}的{label}为空或与本地不一致", index=index - 1, field=field)

    slots = [row for row in detail.get("sscls") or [] if isinstance(row, dict)]
    slot_names = [_text(row.get("clmc")) for row in slots if _text(row.get("id"))]
    files = Counter((_text(slot.get("clmc")), _text(file.get("wjmc") or file.get("name")))
                    for slot in slots for file in slot.get("wjs") or [] if isinstance(file, dict))
    clue_rows = _property_rows(detail)
    clue_file_count = sum(len(row.get("wjs") or []) for row in clue_rows)
    has_property_slot = any(_execution_slot_kind(slot) == EXECUTION_PROPERTY_SLOT for slot in slot_names)
    material_indices = {id(item): index for index, item in enumerate(materials)}
    selected = _execution_upload_materials(materials)
    planned = [(item, _execution_material_destination(item, slot_names)) for item in selected
               if _execution_material_destination(item, slot_names)]
    names = _material_names(planned, state.get("uploaded") or [])
    expected_material_count = len(selected)
    pending_material_count = manual_material_count = skipped_material_count = 0
    for item in selected:
        name = Path(_text(item.get("path"))).name
        if not has_property_slot and _execution_slot_kind(execution_material_slot(item)) == EXECUTION_PROPERTY_SLOT:
            reviewed_docs = _execution_property_documents(item)
            valid_respondents = {_text(row.get("id")) for row in parties
                                 if _text(row.get("ssdw")) == EXECUTION_ROLES["respondents"]
                                 and (not reviewed_docs or _party_document_number(row) in reviewed_docs)}
            resolved = (state.get("property_targets") or {}).get(name) or {}
            try:
                stat = Path(_text(item.get("path"))).stat()
                version = (stat.st_size, stat.st_mtime_ns)
            except OSError:
                version = None
            same_source = version == (resolved.get("size"), resolved.get("mtime_ns"))
            prior_versions = {(entry.get("size"), entry.get("mtime_ns")) for entry in state.get("uploaded", [])
                              if entry.get("clue_id") and entry.get("name") == name}
            changed_source = bool(prior_versions and prior_versions != {version})
            resolved_ids = set(resolved.get("respondent_ids") or []) if same_source and not reviewed_docs else set()
            if resolved_ids:
                valid_respondents &= resolved_ids
            expected = {_text(party.get("id")): _property_content(item, party) for party in parties
                        if _text(party.get("id")) in valid_respondents}
            attached = Counter()
            mismatched = False
            for row in clue_rows:
                owner = _text(row.get("bzxrId"))
                for file in _property_files_named(row, name):
                    prior = [entry for entry in state.get("uploaded", []) if _is_property_checkpoint(entry, name, owner)]
                    if (not expected.get(owner) or _text(row.get("xsnr")).replace("\r\n", "\n") != expected[owner]
                            or len(prior) != 1 or prior[0]["clue_id"] != _text(row.get("id"))
                            or prior[0].get("reference") != _material_reference(file)):
                        mismatched = True
                    else:
                        attached[owner] += 1
            expected_links = len(reviewed_docs) or len(resolved_ids) or 1
            expected_material_count += expected_links - 1
            missing_links = max(0, expected_links - len(valid_respondents.intersection(attached)))
            pending_material_count += missing_links
            if changed_source or mismatched or missing_links or sum(attached.values()) != expected_links or attached.keys() - valid_respondents:
                message = f"财产线索「{name}」未在官网唯一回读，请核对对应被执行人及附件"
                if changed_source:
                    message = f"财产线索「{name}」的本地文件与已登记的附件版本不同，请核对附件"
                elif mismatched:
                    message = f"财产线索「{name}」的官网线索内容、对应被执行人或附件与本地不一致，请逐人核对"
                elif not reviewed_docs and not resolved_ids and not attached:
                    message = f"财产线索「{name}」尚未关联。材料中未找到明确的对应被执行人，请核对裁定或清单后选择。"
                elif (reviewed_docs or resolved_ids) and missing_links:
                    message = f"财产线索「{name}」还有 {missing_links} 名对应被执行人未回读到线索内容和附件"
                issue("property_clue", message, index=material_indices[id(item)])
            continue
        slot = _execution_material_destination(item, slot_names)
        if not slot and _execution_skip_unmapped_other(item, slot_names):
            skipped_material_count += 1
            expected_material_count -= 1
        elif not slot:
            manual_material_count += 1
            label = _text(item.get("name")) or name
            message = f"材料「{label}」未能唯一匹配官网栏位「{execution_material_slot(item)}」"
            issue("unavailable_slot", message, index=material_indices[id(item)])
        else:
            official_name = names[id(item)]
            label = _text(item.get("relative_path") or item.get("name")) or name
            if files[slot, official_name] != 1:
                if not files[slot, official_name]:
                    pending_material_count += 1
                issue("material", f"材料「{label}」未在预期官网栏位唯一回读", index=material_indices[id(item)])
                continue
            remote = next(file for row in slots if _text(row.get("clmc")) == slot
                          for file in row.get("wjs") or [] if isinstance(file, dict)
                          and _text(file.get("wjmc") or file.get("name")) == official_name)
            prior = [entry for entry in state.get("uploaded") or [] if isinstance(entry, dict)
                     and entry.get("slot") == slot and entry.get("name") == official_name]
            if len(prior) != 1 or not _material_version_matches(item, prior[0], remote):
                issue("material", f"材料「{label}」的本地版本或官网附件引用无法核实，请核对", index=material_indices[id(item)])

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
    raw_account = facts.get("payment_account")
    raw_account = raw_account if isinstance(raw_account, dict) else {}
    raw_account = {**raw_account, "source_conflict": bool(facts.get("payment_account_source_conflict"))}
    account = normalize_execution_payment_account(raw_account)
    account["source_conflict"] = raw_account["source_conflict"]
    payment_available = bool(account_slots)
    payment_attached = False
    payment_verified = False
    if payment_slot:
        result = state.get("payment_account") or {}
        account_files = [file for file in payment_slot.get("wjs") or [] if isinstance(file, dict)]
        own_files = [file for file in account_files if _text(file.get("ssryId")) in applicant_ids and _material_reference(file)]
        payment_attached = len(account_files) == len(own_files) == 1
        applicants = facts.get("applicants") or []
        applicant = applicants[0] if len(applicants) == 1 else None
        account_key = execution_payment_account_key(account, applicant)
        legacy_key = execution_payment_account_key(raw_account, applicant, legacy=True)
        payment_verified = payment_attached and bool(account_key) and (
            result.get("status") == "generated"
            and result.get("account_key") in {account_key, legacy_key}
            and result.get("slot_id") == _text(payment_slot.get("id"))
            and result.get("applicant_id") == _text(own_files[0].get("ssryId"))
            and result.get("file_key") == _material_reference(own_files[0])
        )
        input_issue = _execution_payment_input_issue(facts, account, applicant)
        result_warning = _text(result.get("warning"))
        if account_key and result.get("account_key") not in {account_key, legacy_key}:
            result_warning = ""
        expected_material_count += 1
        if not payment_attached:
            pending_material_count += 1
        if not payment_attached:
            if account_files:
                message = "官网已有收款账户确认书附件，请核对是否正确关联到申请执行人"
                issue("payment_account", message, action="official")
            elif input_issue:
                issue("payment_account", **input_issue)
            else:
                message = result_warning or "官网尚未回读到收款账户确认书，请更新官网草稿"
                issue("payment_account", message, action=(result.get("action", "edit") if result_warning else "edit"),
                      field=(result.get("field", "") if result_warning else ""))
        elif not payment_verified and input_issue:
            issue("payment_account", **input_issue)
        elif not payment_verified and (account_key or result.get("status") == "needs_review"):
            issue("payment_account", result_warning or "已附官网收款账户确认书，请更新草稿以核对签名账户",
                  action=(result.get("action", "edit") if result_warning else "edit"),
                  field=(result.get("field", "") if result_warning else ""))
    elif payment_available or any(account.get(key) for key in ("holder", "account_number", "bank_name")):
        issue("payment_account", "未找到唯一的官网收款账户确认书栏位，请到官网核对", action="official")
    return {
        "court_name": court_name, "case_name": case_name, "basis_type": _text(basis.get("zxyjmc")),
        "basis_document_number": _text(basis.get("zxyjAh")), "basis_issuer": _text(basis.get("jbjgMc")),
        "execution_request": _text(basis.get("zxqq")), "execution_reason": _text(basis.get("zxyjzw")),
        "monetary_amount": _text(basis.get("sqzxbdje")),
        "party_count": len(parties), "expected_party_count": expected_party_count,
        "agent_count": len(agents), "expected_agent_count": len(expected_agents),
        "material_count": sum(files.values()) + clue_file_count, "expected_material_count": expected_material_count,
        "pending_material_count": pending_material_count, "manual_material_count": manual_material_count,
        "skipped_material_count": skipped_material_count,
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


def _execution_payment_input_issue(facts: dict[str, Any], account: dict[str, Any], applicant: Any) -> dict[str, Any]:
    if not account.get("confirmed") and facts.get("payment_account_source_conflict"):
        source = facts.get("payment_account_source_issue")
        if isinstance(source, dict) and _text(source.get("message")):
            edit_reasons = {"applicant_mismatch", "saved_value_mismatch", "multiple_accounts"}
            return {"message": _text(source["message"]), "field": _text(source.get("field")),
                    "action": "edit" if source.get("reason") in edit_reasons else "recognize"}
        return {"message": "此前未能确定本案收款账户，请重新识别材料或核对本地填写", "action": "recognize"}
    applicant = applicant if isinstance(applicant, dict) else {}
    if account.get("holder") and account["holder"] != _text(applicant.get("name")):
        return {"message": "收款户名与本案申请执行人不一致，请核对户名", "field": "holder", "action": "edit"}
    number = _text(account.get("account_number"))
    if number and not re.fullmatch(r"[0-9]{6,40}", number):
        return {"message": "收款账号不完整，请核对完整账号", "field": "account_number", "action": "edit"}
    return {}


def execution_payment_account_key(account: Any, applicant: Any, *, legacy: bool = False) -> str:
    from .execution_filing import comparable_execution_bank_name

    if not isinstance(applicant, dict):
        return ""
    account = account if isinstance(account, dict) else {}
    name, identity_type, document = (_text(applicant.get(field)) for field in ("name", "identity_type", "document_number"))
    values = [_text(account.get(field)) for field in ("holder", "account_number", "bank_name")]
    holder, number, _ = values
    if (not name or not document or (holder and holder != name)
            or (number and not re.fullmatch(r"[0-9]{6,40}", number))
            or (account.get("source_conflict") and not account.get("confirmed"))):
        return ""
    if not legacy:
        values[2] = comparable_execution_bank_name(values[2])
    values += [name, identity_type, document]
    values.append(_text(account.get("contact_phone") or (applicant.get("mobile") if legacy else "")))
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def _payment_bank_key(value: Any) -> str:
    from .execution_filing import comparable_execution_bank_name

    return comparable_execution_bank_name(_text(value))


class _PaymentReviewIssue(HTTPException):
    def __init__(self, field: str, message: str, *, status_code: int = 422):
        super().__init__(status_code, message)
        self.field = field


async def _execution_payment_bank(api, bank_name: str) -> dict[str, str]:
    def options(rows: Any) -> list[dict[str, Any]]:
        return [item for item in rows if isinstance(item, dict) and _text(item.get("value")) and _text(item.get("text"))] if isinstance(rows, list) else []

    path = _PAYMENT_PROFILE_API + "/khhList"
    bank = _payment_bank_key(bank_name)
    categories = options(await api("GET", path, {"pcCode": "0", "limit": "", "name": "", "lhh": ""}))
    matches = []
    for category in categories:
        label = _payment_bank_key(category["text"])
        if not label:
            continue
        # The court lists e.g. 建设银行 as the category but 中国建设银行 in its branches.
        if bank.startswith(label):
            matches.append((category, label))
        elif not label.startswith("中国") and bank.startswith("中国" + label):
            matches.append((category, "中国" + label))
    if matches:
        max_prefix = max(len(prefix) for _, prefix in matches)
        matches = [(category, prefix) for category, prefix in matches if len(prefix) == max_prefix]
    if len(matches) != 1:
        raise _PaymentReviewIssue("bank_name", "未能从官网银行目录唯一匹配开户行类别，请核对完整开户行名称")
    category, prefix = matches[0]
    branches = options(await api("GET", path, {
        "pcCode": _text(category["value"]), "limit": 20,
        "name": bank[len(prefix):] or bank_name, "lhh": "",
    }))
    branches = [row for row in branches if _payment_bank_key(row["text"]) == bank]
    if len(branches) != 1:
        raise _PaymentReviewIssue("bank_name", "未能从官网银行目录唯一匹配开户支行，请核对完整开户行名称")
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


async def _execution_payment_profile(api, expected: dict[str, str]) -> dict[str, Any] | None:
    page = await api("POST", _PAYMENT_PROFILE_API + "/list", {"pageNum": 1, "pageSize": 1000})
    records = page.get("data") if isinstance(page, dict) else None
    if isinstance(page, dict) and str(page.get("total")) == "0" and records is None:
        return None
    if not isinstance(records, list) or not isinstance(page.get("total"), (int, str)) or not str(page["total"]).isdigit():
        raise HTTPException(502, "无法读取官网已保存的收款账户目录")
    if int(page["total"]) > len(records):
        raise HTTPException(409, "官网收款账户目录未完整回读，请在官网核对是否已有确认书")
    candidates = []
    rejected_fields = set()
    for record in records:
        if not isinstance(record, dict) or _text(record.get("skrxm")) != expected["skrxm"] or not _text(record.get("bh")):
            continue
        listed_number = _text(record.get("skrzh"))
        if expected["skrzh"] and re.fullmatch(r"[0-9]+", listed_number) and listed_number != expected["skrzh"]:
            continue
        detail = await api("GET", _PAYMENT_PROFILE_API + "/detail", {"bh": _text(record["bh"])})
        if not isinstance(detail, dict) or not all(_text(detail.get(key)) for key in ("skrxm", "zjhm", "skrzh", "skrkhh")):
            raise HTTPException(409, "同名收款账户详情未完整回读，请在官网核对是否已有确认书")
        if any(expected[key] and _text(detail.get(key)) != expected[key] for key in ("skrxm", "zjhm", "skrzh")):
            continue
        if not re.fullmatch(r"[0-9]{6,40}", _text(detail["skrzh"])):
            raise HTTPException(409, "官网收款账户未回读到完整账号，请在官网核对")
        if expected["skrkhh"] and _payment_bank_key(detail["skrkhh"]) != _payment_bank_key(expected["skrkhh"]):
            rejected_fields.add("bank_name")
            continue
        existing_phone = re.sub(r"[\s-]+", "", unicodedata.normalize("NFKC", _text(detail.get("lxfs"))))
        if expected["lxfs"] and existing_phone != expected["lxfs"]:
            rejected_fields.add("contact_phone")
            continue
        candidates.append({"bh": _text(record["bh"]), "sfbrzh": _text(detail.get("sfbrzh") or record.get("sfbrzh")),
                           "bank_name": _text(detail["skrkhh"]),
                           "wjmc": _text(record.get("wjmc") or detail.get("wjmc")),
                           "wjyl": _text(record.get("wjyl") or detail.get("wjyl"))})
    signed = [profile for profile in candidates if profile["wjmc"] and profile["wjyl"]]
    if signed:
        candidates = signed
    if len(candidates) > 1:
        raise HTTPException(409, "官网有多份符合当前资料的收款账户确认书，请补充本案使用的账号和开户行")
    if not candidates:
        if "contact_phone" in rejected_fields:
            raise _PaymentReviewIssue("contact_phone", "官网同一收款账户的联系电话与本地填写不一致，请核对收款账户联系电话", status_code=409)
        if "bank_name" in rejected_fields:
            raise _PaymentReviewIssue("bank_name", "官网同一收款账户的开户行与本地填写不一致，请核对开户行", status_code=409)
        return None
    profile = candidates[0]
    if bool(profile["wjmc"]) != bool(profile["wjyl"]):
        raise HTTPException(409, "同名收款账户的签名确认书回读不完整，请在官网核对")
    return profile


async def _write_execution_payment_account(facts: dict[str, Any], state: dict[str, Any], api, read, mark,
                                           *, materials=()) -> None:
    from .automated_filing import _party_document_number, _party_name, _service_address_signature
    from .execution_filing import normalize_execution_bank_name, normalize_execution_payment_account

    detail, draft = await read()
    slot = execution_payment_account_slot(detail.get("sscls"))
    if not slot and not isinstance(facts.get("payment_account"), dict) and not state.get("payment_account"):
        return
    slot_id = _text(slot.get("id")) if slot else ""
    pending = state.get("pending") or {}
    prior = state.get("payment_account") or {}
    applicant = facts["applicants"][0]
    raw = facts.get("payment_account")
    raw = {**(raw if isinstance(raw, dict) else {}), "source_conflict": bool(facts.get("payment_account_source_conflict"))}
    account = normalize_execution_payment_account(raw)
    account["source_conflict"] = raw["source_conflict"]
    key = execution_payment_account_key(account, applicant)
    legacy_key = execution_payment_account_key(raw, applicant, legacy=True)
    accepted_keys = {value for value in (key, legacy_key) if value}
    name = _text(applicant.get("name"))
    document = _text(applicant.get("document_number"))
    found = [row for row in detail.get("dsrs") or [] if isinstance(row, dict)
             and _text(row.get("ssdw")) == EXECUTION_ROLES["applicants"]
             and _party_name(row) == name and _party_document_number(row) == document]
    applicant_id = _text(found[0].get("id")) if len(found) == 1 else ""
    files = (slot.get("wjs") or []) if slot else []
    matches = [file for file in files if isinstance(file, dict) and _text(file.get("ssryId")) == applicant_id]
    base = {"slot_id": slot_id, "applicant_id": applicant_id, "account_key": key}
    resolved_bank_name = ""

    async def record(status: str, message: str, **extra: Any) -> None:
        await mark("payment_account", message, pending=None, payment_account={
            "status": status, "file_count": len(matches), **base, "bank_name": resolved_bank_name, **extra,
        })

    if pending and (pending.get("account_key") not in accepted_keys or not slot_id or not applicant_id
                    or pending.get("slot_id") != slot_id or pending.get("applicant_id") != applicant_id):
        raise HTTPException(409, "此前收款账户操作尚未确认，当前资料有变化，请到官网核对后再继续")
    if not slot_id:
        warning = "官网未回读到收款账户确认书栏位，请在官网核对"
        await record("needs_review", warning, warning=warning, action="official")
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
        if (not current_slot or _text(current_slot.get("id")) != slot_id or len(current_slot.get("wjs") or []) != 1
                or not ref or (not same_file and not same_source)):
            raise HTTPException(409, "收款账户确认书的关联结果未能唯一回读，请在官网核对申请执行人名下附件")
        await record("generated", "已回读申请执行人名下的收款账户确认书", file_key=ref,
                     bank_name=checkpoint.get("bank_name", ""))

    if pending.get("kind") == "payment_account_attachment":
        await reconcile_attachment()
        return
    attached_file = matches[0] if len(files) == len(matches) == 1 else {}
    attached_ref = _material_reference(attached_file)
    if (key and attached_ref and prior.get("status") == "generated" and prior.get("file_key") == attached_ref
            and prior.get("account_key") in accepted_keys and prior.get("slot_id") == slot_id
            and prior.get("applicant_id") == applicant_id):
        await record("generated", "官网草稿已关联收款账户确认书", file_key=attached_ref,
                     bank_name=prior.get("bank_name", ""))
        return
    if files and pending:
        raise HTTPException(409, "官网收款账户确认书栏位已有附件，请先核对后继续")
    if files and not attached_ref:
        warning = "官网收款账户确认书未能唯一关联到本案申请执行人，请在官网核对"
        await record("needs_review", warning, warning=warning, action="official")
        return
    if not key:
        issue = _execution_payment_input_issue(facts, account, applicant)
        warning = issue.pop("message", "申请执行人的身份信息不完整，请核对申请执行人姓名和证件号码")
        await record("needs_review", warning, warning=warning, **issue)
        return
    approved = account.get("confirmed") is True
    source = _text(account.get("source_path"))
    source_verified = False
    if not approved and raw.get("source_verified") is True:
        matching_source = any(item.get("selected") and item.get("readable") and item.get("path") == source
                              for item in materials)
        if source and matching_source:
            try:
                stat = Path(source).stat()
            except OSError:
                pass
            else:
                source_verified = ((stat.st_size, stat.st_mtime_ns) == (account.get("source_size_bytes"), account.get("source_mtime_ns"))
                                   and _text(account.get("source_applicant_document_number")) in {"", document})
        if not source_verified and not pending:
            warning = "已识别的收款账户资料有变动，请重新识别后更新草稿"
            await record("needs_review", warning, warning=warning, action="recognize")
            return
    expected = {"skrxm": name, "zjhm": document, "skrzh": _text(account.get("account_number")),
                "skrkhh": _text(account.get("bank_name")), "lxfs": _text(account.get("contact_phone"))}
    if expected["lxfs"] and not re.fullmatch(r"1[3-9][0-9]{9}", expected["lxfs"]):
        warning = "请核对收款账户联系电话（11位手机号码）"
        await record("needs_review", warning, warning=warning, field="contact_phone")
        return
    await mark("payment_account", "正在核对官网收款账户及签名确认书")
    try:
        profile = await _execution_payment_profile(api, expected)
        signed = bool(profile and profile.get("wjyl"))
        if profile:
            resolved_bank_name = normalize_execution_bank_name(profile["bank_name"])
        if pending.get("kind") == "payment_account_profile" and (
                not signed or (pending.get("profile_id") and pending["profile_id"] != profile["bh"])):
            raise HTTPException(409, "此前生成收款账户确认书的结果未能回读，请在官网个人信息中核对")
        if files:
            if signed and _payment_document_paths(attached_file) & _payment_document_paths(profile):
                await record("generated", "官网现有确认书已与申请执行人及签名账户匹配", file_key=attached_ref,
                             bank_name=normalize_execution_bank_name(profile["bank_name"]))
            else:
                warning = "官网已有收款账户确认书，请核对附件与本案使用的收款账户"
                await record("needs_review", warning, warning=warning, action="official")
            return
        if not signed:
            missing = next(((field, label) for field, label in (("holder", "户名"), ("account_number", "账号"), ("bank_name", "开户行"))
                            if not account.get(field)), None)
            if missing:
                field, label = missing
                raise _PaymentReviewIssue(field, f"官网没有可复用的收款确认书，请补充收款账户{label}")
            if not (approved or source_verified):
                if not resolved_bank_name:
                    resolved_bank_name = normalize_execution_bank_name((await _execution_payment_bank(api, expected["skrkhh"]))["skrkhh"])
                warning = "请核对户名、账号和开户行，确认用于本案执行款后更新官网草稿"
                await record("needs_review", warning, warning=warning, action="confirm")
                return
            # These are the portal's payee choices relative to its logged-in
            # lawyer: company account or an individual receiving the funds.
            payee_type = "3" if applicant.get("identity_type") == "legal_entity" else "2"
            if profile and profile.get("sfbrzh") != payee_type:
                warning = "官网已有同一收款账户，但账户类型无法匹配，请在官网核对"
                await record("needs_review", warning, warning=warning, action="official")
                return
            if len(name) > 30:
                raise HTTPException(422, "收款户名超过官网长度限制，请在官网核对")
            expected["lxfs"] = expected["lxfs"] or _text(facts.get("_execution_payment_phone_default"))
            if not re.fullmatch(r"1[3-9][0-9]{9}", expected["lxfs"]):
                warning = "请填写收款联系方式或补充本案代理人手机号码"
                await record("needs_review", warning, warning=warning, field="contact_phone")
                return
            bank = await _execution_payment_bank(api, expected["skrkhh"])
            resolved_bank_name = normalize_execution_bank_name(bank["skrkhh"])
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
                warning = "官网未匹配到唯一可用的代理人电子签名，请在官网选择或保存签名"
                await record("needs_review", warning, warning=warning, action="official")
                return
            existing = {"bh": profile["bh"]} if profile else {}
            await mark("payment_account", "正在使用官网已保存签名生成收款账户确认书",
                       pending={"kind": "payment_account_profile", **base, "profile_id": existing.get("bh", "")})
            await api("POST", _PAYMENT_PROFILE_API + "/add", {
                **existing, **expected, **bank, "sfbrzh": payee_type, "qmPath": _text(signature["osspath"]),
            })
            profile = await _execution_payment_profile(api, expected)
            if not profile or not profile.get("wjyl") or (existing and profile["bh"] != existing["bh"]):
                raise HTTPException(409, "官网已接收生成请求但未回读到确认书，请到官网个人信息核对")
    except HTTPException as exc:
        if state.get("pending") or exc.status_code not in {409, 422, 502}:
            raise
        await record("needs_review", str(exc.detail), warning=str(exc.detail), field=getattr(exc, "field", ""))
        return
    attachment_marker = {
        "kind": "payment_account_attachment", **base, "profile_paths": sorted(_payment_document_paths(profile)),
        "bank_name": normalize_execution_bank_name(profile["bank_name"]),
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

    court_name = _text(facts.get("court_name"))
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
    case = manual_issuer = None
    if facts.get("basis_type") == "国内仲裁":
        if _text(court["sfId"]) == "110000" and isinstance(options, list):
            options = [item for item in options if isinstance(item, dict) and item.get("value") != "1501_11400101-6"]
    else:
        case, manual_issuer = await _resolve_execution_case(facts, court, api)
    original, basis = build_execution_basis_updates(
        facts, {"id": "lookup", "fyid": court_id, "ajlx": EXECUTION_CASE_TYPE},
        options, case, manual_issuer=manual_issuer,
    )
    original.pop("layyId")
    basis.pop("layyId")
    template = await api("GET", "/yzw-zxfw-lafw/api/v3/pz/layymb/" + court_id + "/" + EXECUTION_CASE_TYPE)
    slots = template.get("sscl") if isinstance(template, dict) else None
    slot_names = [_text(x['name']) for x in slots or []
                  if isinstance(x, dict) and _text(x.get('name')) and _text(x.get('sfxs')) in {"", "1"}]
    return {"court_id": court_id, "province_id": _text(court["sfId"]), "city": _text(court.get("cs")),
            "original": original, "basis": basis, "slots": slot_names,
            "company_phone_fields": _execution_company_phone_fields(template),
            "agent_address_field": _execution_agent_address_field(template)}


async def _resolve_execution_case(facts: dict[str, Any], court: dict[str, Any], api):
    from .automated_filing import _filing_tree_nodes, _normalise_court_name

    court_id, number = _text(court["id"]), _text(facts.get("basis_number"))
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
        same_as_original = basis_case_number == _case_number(number)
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
        if official_case is None and same_as_original:
            raise HTTPException(422, "执行依据案号未在官网列表匹配，官网也未能确认该文书生效，请核对案号")
        if official_case is not None:
            if not isinstance(official_case, dict):
                raise HTTPException(502, "官网未返回可核对的案件状态，请稍后重试")
            official_number = _case_number(official_case.get("cah"))
            official_issuer = _text(official_case.get("nfydm"))
            if ((official_number and official_number != basis_case_number)
                    or (official_issuer and official_issuer != manual_issuer[0])):
                raise HTTPException(422, "官网回读的执行依据案号或作出单位与当前资料不一致")
            if _text(official_case.get("cajjzjd")) not in {"1501_000004-10", "1501_000004-11", "1501_000004-12"}:
                raise HTTPException(422, "官网显示执行依据案号尚未结案，请核对")
            if not _text(official_case.get("dsxrq")) and _text(official_case.get("cajlb")) != "1501_000001-1300":
                raise HTTPException(422, "官网尚未确认执行依据案号生效，请核对")
    return case, manual_issuer


def _execution_agent_type_matches(record: dict[str, Any], code: str) -> bool:
    label = _text(record.get("cdllx"))
    official = _text(record.get("dllx"))
    if (label or official) != _EXECUTION_AGENT_TYPE:
        return False
    if code:
        return official in {code, _EXECUTION_AGENT_TYPE}
    return True


def _execution_agent_extra_fields(agent: dict[str, Any], resolution: dict[str, Any], default_address: str) -> dict[str, str]:
    aid = _text(agent.get("legal_aid")) or "否"
    delivery = _text(agent.get("electronic_delivery")) or "是"
    result = {"ssdw": EXECUTION_ROLES["applicants"], "dllx": _text(resolution.get("agent_type")),
              "cdllx": _EXECUTION_AGENT_TYPE, "gj": _EXECUTION_AGENT_COUNTRY, "cgj": "中国"}
    yes_no = resolution.get("agent_yes_no") or _EXECUTION_YES_NO
    if aid in yes_no:
        result.update(flyz=yes_no[aid], cflyz=aid)
    if delivery in yes_no:
        result.update(sfdzsd=yes_no[delivery], csfdzsd=delivery)
    address_field = _text(resolution.get("agent_address_field"))
    if address_field:
        result[address_field] = _text(agent.get("address")) or default_address
    return result


def _execution_agent_field_mismatches(record: dict[str, Any], payload: dict[str, Any],
                                     resolution: dict[str, Any]) -> list[tuple[str, str]]:
    fields = [("xm", "name", "姓名"), ("zjhm", "document_number", "证件号码"),
              ("zyzh", "practice_number", "律师执业证号"), ("zyjg", "law_firm", "单位"),
              ("sjhm", "mobile", "联系电话"), ("bdlrid", "represented_party", "被代理人")]
    address_field = _text(resolution.get("agent_address_field"))
    if address_field:
        fields.append((address_field, "address", "现住址"))
    mismatches = [(local, label) for key, local, label in fields
                  if _text(payload.get(key)) and _text(record.get(key)) != _text(payload.get(key))]
    if not address_field:
        mismatches.append(("address", "官网现住址栏位"))
    for key, label_key, local, label in (
            ("dlrlx", "cdlrlx", "agent_type", "代理人类型"),
            ("zjlx", "czjlx", "document_type", "证件类型"),
            ("gj", "cgj", "nationality", "国别或地区"),
            ("flyz", "cflyz", "legal_aid", "是否法律援助"),
            ("sfdzsd", "csfdzsd", "electronic_delivery", "同意电子送达")):
        expected, expected_label = _text(payload.get(key)), _text(payload.get(label_key))
        official, official_label = _text(record.get(key)), _text(record.get(label_key))
        if expected and (official not in {expected, expected_label} or (official_label or official) != expected_label):
            mismatches.append((local, label))
    if not _execution_agent_type_matches(record, _text(resolution.get("agent_type"))):
        mismatches.append(("representation_mode", "代理类型"))
    return mismatches


def execution_draft_facts(facts: dict[str, Any]) -> dict[str, Any]:
    """Resolve field defaults for current and previously saved tasks."""
    from .execution_filing import projected_execution_basis_type

    facts = dict(facts)
    category = projected_execution_basis_type(facts)
    if category:
        if not _text(facts.get("basis_type")):
            facts["basis_type_inferred"] = True
        facts["basis_type"] = category
    agents = facts.get("agents")
    if _text(facts.get("representation_mode")) in {"", "unknown"} and isinstance(agents, list) and any(
            isinstance(agent, dict) and _text(agent.get("name")) for agent in agents):
        facts["representation_mode"] = "lawyer_agent"
    amount = unicodedata.normalize("NFKC", _text(facts.get("monetary_amount")))
    formatted = re.fullmatch(r"(?:人民币|¥)?\s*((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,2})?)\s*元?", amount)
    if formatted:
        facts["monetary_amount"] = formatted[1].replace(",", "")
    if not _text(facts.get("target_types")):
        labels = [label for label, (_, field, _) in EXECUTION_TARGETS.items() if _text(facts.get(field))]
        if labels:
            facts["target_types"] = "、".join(labels)
    return facts


def execution_preflight(facts: dict[str, Any], materials: list[dict[str, Any]], *, check_files=False,
                        agent_address_default="") -> list[dict[str, Any]]:
    """Report actionable blockers before allocating or mutating an official draft."""
    from .automated_filing import _gender_from_id_number, _validate_agent_certificates, _party_document_number, _party_name
    from .execution_filing import arbitration_basis_issues, execution_basis_number_category

    facts = execution_draft_facts(facts)
    issues = []

    def issue(field: str, message: str, **location: Any) -> None:
        issues.append({"field": field, "message": message, **location})

    for key, conflict in (facts.get("execution_conflicts") or {}).items():
        issue(key, conflict["message"], conflict=True)
    if not _text(facts.get("court_name")):
        issue("court_name", "请补充执行法院")
    category = _text(facts.get("basis_type"))
    number_category = execution_basis_number_category(facts)
    if facts.get("basis_type_conflict"):
        issue("basis_type", "材料中的执行依据类别不一致，请核对本次申请所依据的生效文书")
    elif category == "国内仲裁":
        issues.extend(arbitration_basis_issues(facts))
    elif (category and category != "民商") or (number_category and number_category != "民商"):
        issue("basis_type", "该执行依据类别暂不支持自动写入，可在官网办理")
    elif not category and not facts.get("basis_document_number_unresolved"):
        issue("basis_type", "未能从现有材料确定执行依据类别，请核对本次申请所依据的文书")
    if category != "国内仲裁" and not (_text(facts.get("basis_number")) or _text(facts.get("basis_document_number"))):
        issue("basis_number", "请补充原审案号或执行依据文书文号")
    if facts.get("basis_document_number_unresolved"):
        issue("basis_document_number", "未能从材料核实执行依据文书文号，请核对本次申请所依据的生效文书")
    if _text(facts.get("representation_mode")) != "lawyer_agent":
        issue("representation_mode", "当前自动写入支持律师代理，请核对申请人身份")

    for role, title in (("applicants", "申请执行人"), ("respondents", "被执行人")):
        parties = facts.get(role)
        if not isinstance(parties, list) or not parties:
            issue(role, f"请补充{title}")
            continue
        if role == "applicants" and len(parties) != 1:
            issue(role, "多个申请执行人的代理关系请在官网核对")
        for index, party in enumerate(parties):
            prefix = f"{title} {index + 1}"
            location = {"role": role, "index": index}
            party = party if isinstance(party, dict) else {}
            for field, label in (("name", "姓名或名称"), ("document_number", "证件号码"), ("address", "地址")):
                if not _text(party.get(field)) and not (field == "document_number"
                        and party.get("identity_type") == "natural_person" and _execution_document_candidates(party)):
                    issue(field, f"请补充{prefix}的{label}", **location)
            kind = _text(party.get("identity_type"))
            if kind not in {"natural_person", "legal_entity"}:
                issue("identity_type", f"请核对{prefix}的主体类型", **location)
            nationality = _text(party.get("nationality"))
            if not nationality:
                issue("nationality", f"请补充{prefix}的国别或地区", **location)
            elif nationality != "中国":
                issue("nationality", f"{prefix}的国别或地区暂不支持自动写入，可在官网办理", **location)
            if kind == "legal_entity" and _text(party.get("document_type")) not in {"", "统一社会信用代码", "统一社会信用代码证"}:
                issue("document_type", f"{prefix}的证件类型暂不支持自动写入，可在官网办理", **location)
            if kind == "natural_person" and (_text(party.get("document_number")) or _execution_document_candidates(party)):
                gender = _text(party.get("gender"))
                candidates = _execution_document_candidates(party)
                if gender not in {"男", "女", "1", "2"} and not any(
                        _gender_from_id_number(_document_number_key(number))[0] for _, number in candidates):
                    issue("gender", f"请补充或核对{prefix}的性别", **location)

    agents = facts.get("agents")
    agent_fields = ("name", "document_number", "practice_number", "law_firm", "mobile", "address")
    edited_agents = [(index, agent) for index, agent in enumerate(agents if isinstance(agents, list) else [])
                     if isinstance(agent, dict) and any(_text(agent.get(field)) for field in agent_fields)]
    if not edited_agents:
        issue("agents", "请补充律师代理人资料")
    for index, agent in edited_agents:
        location = {"role": "agents", "index": index}
        for field, label in (("name", "姓名"), ("document_number", "身份证号"), ("practice_number", "律师执业证号"),
                             ("law_firm", "律师事务所"), ("mobile", "联系电话")):
            if not _text(agent.get(field)):
                issue(field, f"请补充代理人 {index + 1}的{label}", **location)
        if not (_text(agent.get("address")) or agent_address_default):
            issue("address", f"请填写代理人 {index + 1}的现住址，或在 Stella 设置保存律所地址", **location)
        if _text(agent.get("nationality")) not in {"", "中国", "中华人民共和国"}:
            issue("nationality", f"代理人 {index + 1}的国别或地区暂不支持自动写入，可在官网办理", **location)
        for field, label in (("legal_aid", "是否法律援助"), ("electronic_delivery", "是否同意电子送达")):
            if _text(agent.get(field)) not in {"", *_EXECUTION_YES_NO}:
                issue(field, f"请核对代理人 {index + 1}{label}", **location)
        if _text(agent.get("document_type")) not in {"", "身份证", "居民身份证", "公民身份号码", "公民身份证"}:
            issue("document_type", f"代理人 {index + 1}的证件类型需要核对", **location)
        if _text(agent.get("document_number")) and _text(agent.get("document_number")) == _text(agent.get("practice_number")):
            issue("document_number", f"代理人 {index + 1}的身份证号与律师执业证号不能混用", **location)

    _, target_issues = _execution_target_values(facts)
    issues.extend(target_issues)

    selected = _execution_upload_materials(materials)
    for index, item in enumerate(materials):
        if item not in selected or _execution_slot_kind(execution_material_slot(item)) != EXECUTION_PROPERTY_SLOT:
            continue
        docs = _execution_property_documents(item)
        respondents = [p for p in facts.get("respondents", []) if isinstance(p, dict)]
        if docs:
            owners = [p for p in respondents if _party_document_number(p) in docs]
            if len(owners) != len(docs) or {_party_document_number(p) for p in owners} != set(docs):
                issue("property_clues", f"请重新选择「{item['name']}」对应的被执行人", index=index)
                continue
        else:
            owners = _property_owners_from_evidence(_property_evidence_text(item, _property_version(item)), respondents)
        missing = [_party_name(owner) for owner in owners if not _property_content(item, owner)]
        if missing:
            issue("property_clues", f"请在「{item['name']}」中补充{'、'.join(missing)}的具体财产线索", index=index)
        elif not owners and item.get("property_clues") == []:
            issue("property_clues", f"请选择「{item['name']}」对应的被执行人并填写财产线索", index=index)
        if check_files and "size_bytes" in item and _property_version(item) != {
            "size": item["size_bytes"], "mtime_ns": item.get("mtime_ns")
        } and (docs or item.get("property_clues")):
            issue("property_clues", f"「{item['name']}」已发生变化，请重新识别财产线索", index=index)
    if any(m.get("category") == "lawyer_certificate" for m in selected):
        try:
            _validate_agent_certificates(facts, selected, require_all=False)
        except HTTPException as exc:
            issue("materials", exc.detail)
    for category, label in (("execution_application", "执行申请书"), ("enforcement_basis", "执行依据文书")):
        if not any(item.get("category") == category for item in selected):
            issue(category, f"请勾选可读取的{label}")
    if check_files:
        for item in selected:
            if (_execution_slot_kind(execution_material_slot(item)) != _EXECUTION_OTHER_SLOT
                    and not Path(_text(item.get("path"))).is_file()):
                issue("materials", f"材料无法读取：{_text(item.get('name'))}")
    return issues


async def run_execution_draft(facts: dict[str, Any], materials: list[dict[str, Any]], state: dict[str, Any],
                              api, upload, checkpoint, *, classify_document=None) -> dict[str, Any]:
    """Write a reviewed execution draft; never submit it to the court.

    ``checkpoint`` persists the state before each non-idempotent request.  An
    uncertain request may only be resumed after a unique official read-back.
    """
    from .automated_filing import (
        _agent_payload, _draft_id_from_create_result, _official_filing_applicant, _party_document_number,
        _party_name, _agent_principal_id, _official_agent_matches, _existing_agent_payload,
        _write_agent_with_readback, _register_material_with_readback, _agent_snapshots,
        _IncompleteAgentSnapshot,
    )

    facts = execution_draft_facts(facts)
    agent_address_default = _text(facts.get("_execution_agent_address_default"))
    issues = execution_preflight(facts, materials, check_files=True, agent_address_default=agent_address_default)
    if issues:
        raise HTTPException(422, {"message": issues[0]["message"], "issues": issues})
    state = dict(state or {})
    state["phase"] = "running"
    async def mark(stage: str, message: str, **changes):
        state.update(changes)
        state.update({"stage": stage, "message": message})
        await checkpoint(dict(state))

    agents = [a for a in (facts.get("agents") or []) if isinstance(a, dict) and _text(a.get("name"))]
    selected = _execution_upload_materials(materials)

    draft_id = _text(state.get("draft_id"))
    if not draft_id and state.get("pending"):
        raise HTTPException(409, "上次创建草稿结果未确认，请先到官网核对，避免重复创建")
    resolution_key = [_text(facts.get(key)) for key in
                      ("court_name", "basis_type", "basis_number", "basis_document_number", "basis_issuer")]
    resolution = state.get("court_resolution") or {}
    if draft_id and resolution.get("key") == resolution_key:
        await mark("resume", "正在核对原官网草稿，继续未完成的步骤")
    else:
        await mark("court", "正在核对法院和执行依据")
        resolution = {**await _resolve_execution_court(facts, api), "key": resolution_key}
    court_id = resolution["court_id"]
    if state.get("court_id") and state["court_id"] != court_id:
        raise HTTPException(409, "该任务已有其他法院的草稿，请在官网核对")
    if "company_phone_fields" not in resolution or "agent_address_field" not in resolution:
        template = await api("GET", "/yzw-zxfw-lafw/api/v3/pz/layymb/" + court_id + "/" + EXECUTION_CASE_TYPE)
        resolution = {**resolution, "company_phone_fields": _execution_company_phone_fields(template),
                      "agent_address_field": _execution_agent_address_field(template)}
    if not resolution["agent_address_field"]:
        raise HTTPException(502, "未能从官网模板匹配律师现住址栏位，请稍后更新草稿")
    need_agent_codes = not _text(resolution.get("agent_type")) or not resolution.get("agent_yes_no")
    need_document_codes = any(_execution_document_holders(facts))
    codes = await api("GET", _FILING_CODE_PATH) if need_agent_codes or need_document_codes else None
    if need_agent_codes:

        def option(group, label):
            choices = codes.get(group) if isinstance(codes, dict) else None
            matches = {_text(item.get("value")) for item in choices if isinstance(item, dict)
                       and _text(item.get("text")) == label and _text(item.get("value"))} if isinstance(choices, list) else set()
            return matches.pop() if len(matches) == 1 else ""

        agent_type = _text(resolution.get("agent_type")) or option("dllx", _EXECUTION_AGENT_TYPE)
        if not agent_type:
            raise HTTPException(502, "暂未从官网读取到唯一的委托代理选项，请稍后更新草稿")
        yes_no = resolution.get("agent_yes_no") or {label: option("sf", label) for label in _EXECUTION_YES_NO}
        if not all(yes_no.values()) or len(set(yes_no.values())) != len(_EXECUTION_YES_NO):
            raise HTTPException(502, "暂未从官网读取到法律援助的是否选项，请稍后更新草稿")
        resolution = {**resolution, "agent_type": agent_type, "agent_yes_no": yes_no}

    async def read():
        d = _detail(await api("GET", "/yzw-zxfw-lafw/api/v3/layy/layyxq/" + draft_id + "/0"))
        layy = d.get("layy") if isinstance(d.get("layy"), dict) else {}
        if _text(layy.get("id")) != draft_id or _text(layy.get("fyid")) != court_id or _text(layy.get("ajlx")) != EXECUTION_CASE_TYPE:
            raise HTTPException(409, "官网草稿类型或法院不一致，请核对")
        return d, layy

    existing = await read() if draft_id else None
    official_parties = (existing[0].get("dsrs") or []) if existing else []
    chosen = await resolve_execution_identity_documents(facts, codes, classify_document=classify_document,
                                                         state=state, official_parties=official_parties)
    facts, document_options = _applied_execution_documents(facts, chosen, official_parties=official_parties)
    if chosen != (state.get("identity_documents") or {}):
        await mark("court", "已匹配官网证件类型", identity_documents=chosen)
    applicants, respondents = facts["applicants"], facts["respondents"]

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

    detail, layy = existing if existing else await read()
    slot_names = [_text(slot.get("clmc")) for slot in detail.get("sscls") or []
                  if isinstance(slot, dict) and _text(slot.get("id")) and _text(slot.get("clmc"))]
    has_property_slot = any(_execution_slot_kind(slot) == EXECUTION_PROPERTY_SLOT for slot in slot_names)
    available_slots = slot_names if has_property_slot else slot_names + [EXECUTION_PROPERTY_SLOT]
    if state.get("material_slots") != available_slots:
        await mark("court", "已读取官网草稿材料栏位", material_slots=available_slots)
    properties, planned, deferred = [], [], []
    for item in selected:
        if not has_property_slot and _execution_slot_kind(execution_material_slot(item)) == EXECUTION_PROPERTY_SLOT:
            properties.append(item)
        elif slot := _execution_material_destination(item, slot_names):
            if _execution_slot_kind(slot) == _EXECUTION_OTHER_SLOT and not Path(_text(item.get("path"))).is_file():
                raise HTTPException(422, f"材料无法读取：{_text(item.get('name'))}")
            planned.append((item, slot))
        elif not _execution_skip_unmapped_other(item, slot_names):
            deferred.append(item)
    property_names = {_property_name(item) for item in properties}
    if len(property_names) != len(properties):
        raise HTTPException(422, "财产线索存在同名文件，请区分文件名")
    from .automated_filing import _material_names, _material_source_key, _material_version_matches
    names = _material_names(planned, state.get("uploaded") or [])
    planned_names = {(slot, names[id(item)]) for item, slot in planned}
    planned_names.update((EXECUTION_PROPERTY_SLOT, name) for name in property_names)
    original = {**resolution["original"], "layyId": draft_id}
    basis = {**resolution["basis"], "layyId": draft_id}
    if basis["zxyjmc"] == "国内仲裁" and any(_text(layy.get(key)) for key in ("ysajbh", "ysajah", "ysfyid", "ysfymc", "ysajAjbs")):
        raise HTTPException(409, "官网草稿已关联原审案件，不能直接改为国内仲裁，请先核对")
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

    def agent_principal():
        matches = [p for p in detail.get("dsrs") or [] if isinstance(p, dict)
                   and _text(p.get("ssdw")) == EXECUTION_ROLES["applicants"]
                   and _party_document_number(p) == _text(applicants[0].get("document_number"))]
        if len(matches) > 1:
            raise HTTPException(409, "官网有重复的申请执行人，已保留原代理关系")
        if not matches or not _text(matches[0].get("id")):
            raise _IncompleteAgentSnapshot(409, "官网暂未返回申请执行人编号，已保留原代理关系")
        return matches[0]

    def agent_card(lawyer):
        principal = agent_principal()
        official = detail.get("dlrs") or []
        rows = _official_agent_matches(lawyer, official)
        if len(rows) > 1:
            raise HTTPException(409, "官网存在多张同一律师的代理人卡，已保留原记录。请在官网代理人页核对重复项")
        if not rows:
            return None
        row = rows[0]
        if _text(row.get("ssdw")) == EXECUTION_ROLES["respondents"]:
            raise HTTPException(409, "官网代理人已关联被执行人，已保留原委托人")
        _existing_agent_payload({**_agent_payload(lawyer, principal, layy),
                                 "ssdw": EXECUTION_ROLES["applicants"]}, row)
        return {**row, "bdlrid": _agent_principal_id(row)}

    async def existing_agent(lawyer, *, pending_create=False):
        use_current = True

        async def snapshot():
            nonlocal use_current, detail, layy
            if not use_current:
                detail, layy = await read()
            use_current = False
            return agent_card(lawyer)

        # Check an apparently empty agent list twice. Once a POST was sent
        # an empty list is never grounds for creating another card.
        empty = False
        async for card in _agent_snapshots(snapshot):
            if card or (empty and not pending_create):
                return card
            empty = True
        raise HTTPException(409, "官网暂未返回代理人卡，未重复新增。继续写入时会先自动回读原草稿")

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
        lawyers = [x for x in agents if _text(x.get("document_number")) == doc]
        if len(lawyers) != 1:
            raise HTTPException(409, "上次写入的代理人与当前资料不一致，未重复新增")
        await existing_agent(lawyers[0], pending_create=True)
        await mark("agents", "已回读此前写入的代理人", pending=None)
    elif pending.get("kind") == "material":
        slot_name, file_name = _text(pending.get("slot")), _text(pending.get("name"))
        candidates = [item for item, slot in planned if slot == slot_name and names[id(item)] == file_name]
        found = official_files(slot_name, file_name)
        if len(candidates) != 1 or len(found) != 1:
            raise HTTPException(409, "上次材料写入结果未确认，请先在官网核对")
        file_stat = Path(_text(candidates[0].get("path"))).stat()
        version = {"size": file_stat.st_size, "mtime_ns": file_stat.st_mtime_ns}
        if (any(pending.get(k) != v for k, v in version.items())
                or (pending.get("source_key") and pending["source_key"] != _material_source_key(candidates[0]))
                or (pending.get("object_key") and pending["object_key"] != _text(found[0].get("wjbh") or found[0].get("path")))):
            raise HTTPException(409, "待确认的材料已发生变化，请先在官网核对")
        recorded = [x for x in state.get("uploaded", []) if isinstance(x, dict) and (x.get("slot") != slot_name or x.get("name") != file_name)]
        await mark("materials", "已回读此前登记的材料", pending=None, uploaded=recorded + [
            {"slot": slot_name, "name": file_name, **version, "reference": _material_reference(found[0]),
             "source_key": _material_source_key(candidates[0]), "object_key": _text(found[0].get("wjbh") or found[0].get("path"))},
        ])
    elif pending.get("kind") == "service_address":
        await _write_execution_service_address(facts, state, api, read, mark)
    elif pending.get("kind") in {"payment_account_profile", "payment_account_attachment"}:
        await _write_execution_payment_account(facts, state, api, read, mark, materials=materials)
    elif pending.get("kind") == "property_clue":
        match = next((item for item in properties if _property_name(item) == pending.get("name")), None)
        if match is None:
            raise HTTPException(409, "待确认的财产线索已移除，请先在官网核对")
        reviewed = _execution_property_documents(match)
        owner = next((row for row in detail.get("dsrs") or [] if isinstance(row, dict)
                      and _text(row.get("ssdw")) == EXECUTION_ROLES["respondents"]
                      and _text(row.get("id")) == pending.get("respondent_id")), None)
        if (not owner or (reviewed and _party_document_number(owner) not in reviewed)
                or pending.get("content_hash") != _identity_fingerprint((_property_content(match, owner),))):
            raise HTTPException(409, "待确认财产线索的被执行人或线索内容已变化，请先在官网核对")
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
        await mark("basis", "执行依据已回读", pending=None)

    for role, parties in (("applicants", applicants), ("respondents", respondents)):
        for index, party in enumerate(parties, 1):
            rows = [x for x in detail.get("dsrs") or [] if isinstance(x, dict) and _text(x.get("ssdw")) == EXECUTION_ROLES[role]]
            name, doc = _text(party.get("name")), _text(party.get("document_number"))
            candidates = [x for x in rows if _party_name(x) == name and _party_document_number(x) == doc]
            conflicts = [x for x in rows if (_party_name(x) == name or _party_document_number(x) == doc) and x not in candidates]
            if len(candidates) > 1 or conflicts:
                raise HTTPException(409, "官网当事人存在重复或身份冲突，请先核对")
            phone_field = _execution_party_phone_field(party, role, resolution)
            payload = execution_party_payload(party, role, layy, company_phone_field=phone_field,
                                              facts=facts, existing=candidates[0] if candidates else None,
                                              document_option=document_options.get((role, index - 1)))
            if (phone_field and role == "applicants" and party.get("identity_type") == "legal_entity"
                    and not _text(payload.get(phone_field)) and not (candidates and _text(candidates[0].get(phone_field)))):
                preset = _text(facts.get("_execution_company_phone_preset"))
                if preset:
                    payload[phone_field] = preset
            if candidates and _text(candidates[0].get("id")) and execution_party_matches(candidates[0], payload):
                continue
            await mark("parties", f"正在写入{'申请执行人' if role == 'applicants' else '被执行人'} {index}/{len(parties)}")
            if candidates:
                existing = candidates[0]
                if not _text(existing.get("id")):
                    raise HTTPException(409, "官网当事人记录缺少编号，请先核对")
                if phone_field and not _text(payload.get(phone_field)) and _text(existing.get(phone_field)):
                    payload[phone_field] = _text(existing[phone_field])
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
            mismatches = _execution_party_field_mismatches(found[0], payload)
            if mismatches:
                title = "申请执行人" if role == "applicants" else "被执行人"
                raise HTTPException(502, f"{title} {index}的以下字段未回读一致：{'、'.join(mismatches)}。请在官网核对")
            if not candidates:
                state["pending"] = None
            selection = chosen.get(role, {}).get(str(index - 1))
            if selection:
                chosen[role][str(index - 1)] = {**selection, "verified": True}
            await mark("parties", "当事人已写入并回读", identity_documents=chosen)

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

    for index, agent in enumerate(agents, 1):
        async def read_match():
            nonlocal detail, layy
            detail, layy = await read()
            return agent_card(agent)

        async def rejected():
            await mark("agents", "官网未接受代理人信息", pending=None)

        previous = await existing_agent(agent)
        payload = _agent_payload(agent, agent_principal(), layy)
        payload.update(_execution_agent_extra_fields(agent, resolution, agent_address_default))
        if previous:
            payload = _existing_agent_payload(payload, previous)
            if not _execution_agent_field_mismatches(previous, payload, resolution):
                continue
            await mark("agents", f"正在补全代理关系 {index}/{len(agents)}")
        else:
            if state.get("pending"):
                raise HTTPException(409, "上次官网写入结果未确认，未重复新增代理人")
            await mark("agents", f"正在写入代理人 {index}/{len(agents)}",
                       pending={"kind": "agent", "document_number": _text(agent["document_number"])})
        saved = await _write_agent_with_readback(
            api, payload, read_match, lambda row: not _execution_agent_field_mismatches(row, payload, resolution),
            rejected=rejected,
        )
        mismatches = _execution_agent_field_mismatches(saved, payload, resolution)
        if mismatches:
            labels = "、".join(label for _, label in mismatches)
            raise HTTPException(502, f"代理人 {index}的以下字段未回读一致：{labels}。请在官网核对")
        await mark("agents", "已核对官网代理人及委托关系", pending=None)

    for index, (item, slot_name) in enumerate(planned, 1):
        found_slots = [x for x in detail.get("sscls") or [] if isinstance(x, dict) and _text(x.get("clmc")) == slot_name]
        if len(found_slots) != 1 or not _text(found_slots[0].get("id")):
            raise HTTPException(409, f"官网材料栏位“{slot_name}”未能唯一匹配")
        slot, source = found_slots[0], Path(_text(item.get("path")))
        official_name = names[id(item)]
        stat = source.stat()
        file_version = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        files = [x for x in slot.get("wjs") or [] if isinstance(x, dict) and _text(x.get("wjmc") or x.get("name")) == official_name]
        pending = state.get("pending") or {}
        if len(files) > 1:
            raise HTTPException(409, "官网存在重复材料，请先核对")
        if files:
            prior = [x for x in state.get("uploaded", []) if isinstance(x, dict) and x.get("slot") == slot_name and x.get("name") == official_name]
            if len(prior) != 1 or not _material_version_matches(item, prior[0], files[0]):
                raise HTTPException(409, "官网存在同名材料，但无法确认与当前文件一致，请先核对")
            continue
        if pending:
            raise HTTPException(409, "请先核对上次未确认的官网操作，再上传材料")
        await mark("materials", f"正在处理材料 {index}/{len(planned)}：{_text(item.get('name'))}")
        object_path = await upload(source, court_id, _text(slot.get("cllx")))
        after_upload = source.stat()
        if after_upload.st_size != stat.st_size or after_upload.st_mtime_ns != stat.st_mtime_ns:
            raise HTTPException(409, "材料上传期间发生变化，请重新核对")
        await mark("materials", "正在登记材料", pending={"kind": "material", "slot": slot_name, "name": official_name,
                                                  "source_key": _material_source_key(item), "object_key": object_path, **file_version})
        next_index = max([int(x.get("xh") or 0) for x in slot.get("wjs") or [] if isinstance(x, dict)] or [0]) + 1

        async def read_files():
            nonlocal detail, layy
            detail, layy = await read()
            current = [s for s in detail.get("sscls") or [] if isinstance(s, dict) and _text(s.get("clmc")) == slot_name]
            if len(current) != 1 or current[0].get("id") != slot.get("id"):
                return []
            return official_files(slot_name, official_name)

        attached = await _register_material_with_readback(api, {
            "wjbh": object_path, "layyid": draft_id, "fyId": court_id, "wjmc": official_name,
            "path": object_path, "ssclid": _text(slot.get("id")), "cllx": _text(slot.get("cllx")),
            "clmc": slot_name, "bccl": "", "name": official_name, "extname": source.suffix.lower().lstrip("."), "url": "", "xh": next_index,
        }, read_files, item, file_version)
        recorded = [x for x in state.get("uploaded", []) if isinstance(x, dict) and (x.get("slot") != slot_name or x.get("name") != official_name)]
        await mark("materials", "材料已上传并回读", pending=None, uploaded=recorded + [
            {"slot": slot_name, "name": official_name, **file_version, "reference": _material_reference(attached),
             "source_key": _material_source_key(item), "object_key": object_path},
        ])
    deferred_names = [_text(item.get("name")) for item in deferred]
    official_respondents = [row for row in detail.get("dsrs") or [] if isinstance(row, dict)
                            and _text(row.get("ssdw")) == EXECUTION_ROLES["respondents"]]
    property_targets = dict(state.get("property_targets") or {})
    if properties:
        # The portal may return only clue IDs in the draft. A filename identifies
        # the attachment, never the text of a clue.
        for row in _property_rows(detail):
            row["wjs"] = await _property_files(api, draft_id, row)
    existing_clues = _property_rows(detail)
    for item in properties:
        source, name = Path(item["path"]), _property_name(item)
        stat = source.stat()
        version = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        owners = await _property_respondents(item, source, official_respondents, version)
        if not owners:
            deferred_names.append(name)
            if name in property_targets:
                property_targets.pop(name)
                await mark("materials", f"财产线索待补充被执行人信息：{name}", property_targets=dict(property_targets))
            continue
        source_after_read = source.stat()
        if (source_after_read.st_size, source_after_read.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
            raise HTTPException(409, "财产线索识别期间发生变化，请重新核对")
        if any(not _property_content(item, owner) for owner in owners):
            deferred_names.append(f"{name}（请补充具体财产线索）")
            continue
        prior_ids = {entry["clue_id"] for entry in state.get("uploaded", [])
                     if entry.get("clue_id") and entry.get("name") == name}
        rows = [row for row in existing_clues if _property_files_named(row, name)
                or _text(row["id"]) in prior_ids or _text(row.get("xsnr")) == name]
        if prior_ids - {_text(row["id"]) for row in rows}:
            raise HTTPException(409, f"官网已登记的财产线索「{name}」未能回读，请先核对")
        owner_ids = [_text(owner["id"]) for owner in owners]
        if any(_text(row.get("bzxrId")) not in owner_ids for row in rows):
            raise HTTPException(409, f"官网仍保留「{name}」原关联的被执行人，请先核对线索记录")
        target = {**version, "path": item["path"], "respondent_ids": owner_ids,
                  "source": "manual" if _execution_property_documents(item) else "material",
                  "respondent_keys": [_property_respondent_key(owner) for owner in owners]}
        if property_targets.get(name) != target:
            property_targets[name] = target
            await mark("materials", f"已匹配财产线索对应的被执行人：{name}", property_targets=dict(property_targets))
        for respondent in owners:
            respondent_id = _text(respondent["id"])
            content = _property_content(item, respondent)
            owner_rows = [row for row in rows if _text(row.get("bzxrId")) == respondent_id]
            if owner_rows:
                prior = [entry for entry in state.get("uploaded", [])
                         if _is_property_checkpoint(entry, name, respondent_id)]
                if (len(owner_rows) != 1 or len(prior) != 1 or _text(owner_rows[0]["id"]) != prior[0]["clue_id"]
                        or any(prior[0].get(key) != value for key, value in version.items())):
                    raise HTTPException(409, f"官网已有同名财产线索「{name}」，请核对被执行人和附件")
                files = owner_rows[0]["wjs"]
                if len(files) != 1 or not _property_files_named(owner_rows[0], name) or prior[0].get("reference") != _material_reference(files[0]):
                    raise HTTPException(409, f"财产线索「{name}」的官网附件已发生变化")
                if _text(owner_rows[0].get("xsnr")).replace("\r\n", "\n") != content:
                    raise HTTPException(409, f"「{_party_name(respondent)}」已有线索内容与本地不一致，请在官网编辑原线索并保存，避免重复登记")
                continue
            await mark("materials", f"正在上传财产线索：{name}")
            object_path = await upload(source, court_id, "")
            after_upload = source.stat()
            if any(value != getattr(after_upload, "st_" + key) for key, value in version.items()):
                raise HTTPException(409, "财产线索上传期间发生变化，请重新核对")
            marker = {"kind": "property_clue", "name": name, "respondent_id": respondent_id,
                      "object_path": object_path, "content_hash": _identity_fingerprint((content,)), **version}
            await mark("materials", f"正在登记财产线索：{name}", pending=marker)
            await api("POST", EXECUTION_PROPERTY_API, {
                "id": "", "layyid": draft_id, "fyId": court_id, "bzxrId": respondent_id,
                "bzxrMc": _party_name(respondent), "xsnr": content, "xsTgr": _text(layy.get("sqrmc")),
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
    await _write_execution_payment_account(facts, state, api, read, mark, materials=materials)
    detail, layy = await read()
    bases = detail.get("zxyjs") or []
    if len(bases) != 1 or not _matches_execution_basis(bases[0], basis):
        raise HTTPException(409, "官网执行依据已变化，请先核对")
    target = build_execution_target_update(facts, bases[0])
    needs_write = not _matches_execution_target(bases[0], target)
    if needs_write:
        await mark("basis", "正在保存执行理由、请求及标的信息")
        await api("PATCH", "/yzw-zxfw-lafw/api/v3/zxyj", target)

    async def read_target():
        snapshot, draft = await read()
        rows = snapshot.get("zxyjs") or []
        if (len(rows) != 1 or not _matches_execution_basis(rows[0], basis)
                or _text(rows[0].get("id")) != _text(target.get("id"))):
            raise HTTPException(502, "执行依据未回读一致，请在官网核对")
        current = rows[0]
        if not _matches_execution_target(current, {**target, "zxyjzw": current.get("zxyjzw")}):
            raise HTTPException(502, "执行请求或标的信息未回读一致")
        return current, draft

    # A delayed template update can follow a successful first GET, including
    # on resume. Require two matching reads and allow just one targeted repair.
    current, draft = await read_target() if needs_write else (bases[0], layy)
    for attempt in range(2):
        if _text(current.get("zxyjzw")) == target["zxyjzw"]:
            await asyncio.sleep(0.4)
            current, draft = await read_target()
            if _text(current.get("zxyjzw")) == target["zxyjzw"]:
                break
        reason = re.sub(r"\s+", "", _text(current.get("zxyjzw")))
        if (attempt or not current.get("id") or draft.get("zt") != "11800007-100"
                or not re.fullmatch(EXECUTION_REASON_TEMPLATE, reason)):
            raise HTTPException(502, "官网未回读完整执行理由，请核对草稿中的执行理由")
        await mark("basis", "官网重新生成了执行理由，正在恢复申请书全文")
        await api("PATCH", "/yzw-zxfw-lafw/api/v3/zxyj", {**current, "zxyjzw": target["zxyjzw"]})
        current, draft = await read_target()
    await mark("basis", "已回读完整执行理由、请求及标的信息")
    message = "草稿已写入，请进行提交前复核"
    if deferred_names:
        message += "。以下材料待核对：" + "、".join(deferred_names)
    await mark("complete", message, phase="complete", pending=None)
    return state

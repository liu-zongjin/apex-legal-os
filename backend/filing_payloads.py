"""Map reviewed civil filing fields to court values and compare draft read-back."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from fastapi import HTTPException

from .filing_causes import _case_terms, _role_label
from .filing_materials import _generate_service_online, _service_address_signature
from .filing_parties import (
    ID_CARD_CODE, LEGAL_ENTITY_CODE, NATURAL_PERSON_CODE, PARTY_ROLE_CODES, PARTY_ROLE_LABELS,
    UNIFIED_CREDIT_CODE, _birth_and_age_from_id_number, _dedupe_agents, _dedupe_parties,
    _gender_from_id_number, _identity_conflict, _match_official_party, _party_document_number,
    _party_name, _represented_numbers,
)
from .filing_profiles import _agent_mobile, _first_phone, _primary_agent
from .filing_readback import _IncompleteAgentSnapshot, _agent_principal_id, _existing_agent_payload
from .filing_values import _identity_key, _norm


FILING_API_PATH = "/yzw-zxfw-lafw/api/v3"
CIVIL_CAUSE_TREE_GROUP = "0300"
CIVIL_CASE_CATEGORY = "sp"


def _official_claim_amount(value: Any) -> str:
    """Convert yuan or ten-thousand yuan to exact yuan, down to one fen."""
    text = "0" if value == 0 else _norm(value)
    if not text:
        return ""
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).replace("圆", "元")
    matched = re.fullmatch(r"(?:人民币)?[¥￥]?([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.([0-9]+))?(万)?(?:元整?)?", compact)
    if not matched:
        return ""
    whole, fraction, wan = matched.groups()
    shift = 4 if wan else 0
    fraction = (fraction or "").rstrip("0")
    if len(fraction) > shift + 2:
        return ""
    yuan = whole.replace(",", "") + fraction[:shift].ljust(shift, "0")
    cents = fraction[shift:]
    return (yuan.lstrip("0") or "0") + ("." + cents if cents else "")


_CLAIM_AMOUNT_ERROR = "标的额请填写数字金额，可用元或万元，换算为元后须精确到分"


def _filing_detail_sections(detail: Any) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return the official detail's common sections regardless of its wrapper.

    The court response exposes them under ``data.layyxq``.  Some older nodes
    flatten that object, so accepting both formats keeps reads compatible.  A
    previous outer-only lookup made an already-created party look absent on a
    retry, which caused a second POST for every party.
    """
    payload = detail if isinstance(detail, dict) else {}
    nested = payload.get("layyxq")
    source = nested if isinstance(nested, dict) else payload
    layy = source.get("layy") if isinstance(source.get("layy"), dict) else payload.get("layy")
    parties = source.get("dsrs") if isinstance(source.get("dsrs"), list) else payload.get("dsrs")
    agents = source.get("dlrs") if isinstance(source.get("dlrs"), list) else payload.get("dlrs")
    materials = source.get("sscls") if isinstance(source.get("sscls"), list) else payload.get("sscls")
    return (
        layy if isinstance(layy, dict) else {},
        [item for item in (parties or []) if isinstance(item, dict)],
        [item for item in (agents or []) if isinstance(item, dict)],
        [item for item in (materials or []) if isinstance(item, dict)],
    )


def _official_filing_applicant(facts: dict[str, Any], profile: Any) -> dict[str, str]:
    if not isinstance(profile, dict) or not _norm(profile.get("cId")) or not _norm(profile.get("cJs")) or not _norm(profile.get("cDsrlx")):
        raise HTTPException(status_code=422, detail="一张网未返回完整的申请人资料，请核对当前账号身份并重新登录")
    mode = _norm(facts.get("representation_mode"))
    role = _norm(facts.get("applicant_role"))
    if mode in {"", "unknown"}:
        if role in {"本人申请", "当事人本人", "本人"}:
            mode = "self"
        elif role in {"代理人", "为他人或公司等组织申请"}:
            mode = "agent"
        else:
            raise HTTPException(status_code=422, detail="请在提交前确认页核对申请人身份")
    is_proxy = mode in {"agent", "lawyer_agent", "employee_agent", "legal_representative"}
    if is_proxy and _norm(profile["cDsrlx"]) != NATURAL_PERSON_CODE:
        raise HTTPException(status_code=422, detail="当前一张网账号类型仅支持本人申请，请核对账号和申请人身份")
    # These are the account-role rules of the official filing form. The
    # server binds the applicant from the Token. sfid is a province code.
    applicant_type = "11800011-1"
    if _norm(profile["cJs"]) == "1":
        applicant_type = "11800011-3" if is_proxy else "11800011-2"
    return {"sqrsf": "11800010-2" if is_proxy else "11800010-1", "sqrlx": applicant_type}


def _draft_id_from_create_result(value: Any) -> str:
    if isinstance(value, str) and re.fullmatch(r"[0-9A-Za-z_-]{8,128}", value.strip()):
        return value.strip()
    if not isinstance(value, dict):
        return ""
    for key in ("id", "layyid", "layyId"):
        if _norm(value.get(key)):
            return _norm(value.get(key))
    for key in ("layy", "data", "result"):
        nested = value.get(key)
        draft_id = _draft_id_from_create_result(nested)
        if draft_id:
            return draft_id
    return ""


def _agent_bindings(facts: dict, parties: list[dict]) -> list[tuple[dict, dict]]:
    bindings = []
    for agent in _dedupe_agents(facts.get("agents") or [facts.get("agent")]):
        numbers = _represented_numbers(agent, facts)
        if not numbers:
            raise HTTPException(422, f"请选择“{agent['name']}”的委托人")
        for number in numbers:
            rows = [row for row in parties if _party_document_number(row) == number
                    and _norm(row.get("ssdw")) == PARTY_ROLE_CODES["plaintiffs"]]
            if len(rows) > 1:
                raise HTTPException(409, f"官网有多张对应“{agent['name']}”委托人的原告卡，已保留原记录")
            if not rows or not _norm(rows[0].get("id")):
                raise _IncompleteAgentSnapshot(409, f"官网尚未返回“{agent['name']}”对应的原告编号，已保留原草稿")
            bindings.append((agent, rows[0]))
    if not bindings and facts.get("representation_mode") == "lawyer_agent":
        raise HTTPException(422, "未找到本案代理人，请在代理人栏选择受托人")
    return bindings


def _official_agent_matches(agent: dict, rows: list[dict]) -> list[dict]:
    candidates = []
    name = _identity_key(agent.get("name"))
    for row in rows:
        if not isinstance(row, dict):
            continue
        official = {"document_number": row.get("zjhm"), "practice_number": row.get("zyzh")}
        # The account card may be visible before either document arrives.
        # A name alone permits a later read, never an update or a new card.
        if name and name == _identity_key(row.get("xm")) and not any(_norm(v) for v in official.values()):
            raise _IncompleteAgentSnapshot(409, "官网同名代理人卡暂未返回证件信息，未重复新增")
        if not any(_identity_key(agent.get(k)) and _identity_key(agent.get(k)) == _identity_key(v)
                   for k, v in official.items()):
            continue
        if _identity_conflict(agent, official):
            raise HTTPException(409, f"官网“{agent['name']}”的证件号与执业证号不一致，请先核对")
        if _norm(row.get("xm")) and _identity_key(row["xm"]) != name:
            raise HTTPException(409, f"官网与本地的代理人姓名不一致，请核对“{agent['name']}”的证件信息")
        candidates.append(row)
    return candidates


def _civil_agent_matches(payload: dict, row: dict) -> bool:
    return bool(row and _agent_principal_id(row) == payload["bdlrid"]
                and all(not _norm(payload.get(key)) or _identity_key(payload[key]) == _identity_key(row.get(key))
                        for key in ("xm", "zjhm", "zyzh", "zyjg", "sjhm")))


def _agent_write_plan(facts: dict, parties: list[dict], rows: list[dict], layy: dict) -> list[dict]:
    """Reserve cards with explicit relationships first, never by list position."""
    from itertools import groupby

    plan, used = [], set()
    bindings = _agent_bindings(facts, parties)
    for agent, links in groupby(bindings, key=lambda pair: pair[0]):
        _civil_document_option(agent, lawyer=True)
        intended = [_agent_payload(agent, person, layy) for _, person in links]
        principals = {p["bdlrid"] for p in intended}
        if len(principals) != len(intended):
            raise HTTPException(409, "官网委托人编号重复，未改动现有代理关系")
        bound, unbound = {}, []
        for row in _official_agent_matches(agent, rows):
            principal = _agent_principal_id(row)
            if not principal:
                name = _identity_key(row.get("bdlrMc") or row.get("bdlrmc"))
                if not name:
                    unbound.append(row)
                    continue
                named = [p["bdlrid"] for p in intended if _identity_key(p["bdlrMc"]) == name]
                if len(named) != 1:
                    raise HTTPException(409, f"“{agent['name']}”的官网委托人名称与本案授权无法唯一对应，已保留原卡")
                principal = named[0]
            if principal not in principals:
                raise HTTPException(409, f"官网“{agent['name']}”已关联其他委托人，请在官网代理人页核实被代理人")
            if principal in bound:
                raise HTTPException(409, f"官网“{agent['name']}”有重复代理人卡，请在官网代理人页核对重复项")
            bound[principal] = row
        # OCR may leave the signed-in lawyer's own card without a principal.
        # One remaining card and one authorized grantor is the only safe fill.
        if unbound:
            remaining = principals - bound.keys()
            if len(unbound) != 1 or len(remaining) != 1:
                raise HTTPException(409, f"“{agent['name']}”有未绑定的代理人卡，无法唯一对应委托人。请在官网代理人页核实被代理人")
            bound[remaining.pop()] = unbound[0]
        for payload in intended:
            if payload["bdlrid"] in bound:
                payload = _existing_agent_payload(payload, bound[payload["bdlrid"]])
                if payload["id"] in used:
                    raise HTTPException(409, "官网代理人记录无法唯一对应，已保留原记录")
                used.add(payload["id"])
            plan.append(payload)
    if len(used) != len(rows):
        raise HTTPException(409, "官网草稿另有代理人，请在官网代理人页核实姓名和委托人。原记录已保留")
    return plan


def _civil_document_option(person: dict, *, lawyer: bool = False) -> tuple[str, str]:
    from .execution_court import EXECUTION_PERSON_DOCUMENT_TYPES, execution_document_type_key

    label = _norm(person.get("document_type"))
    number = _norm(person.get("document_number"))
    if not label and number and not re.fullmatch(r"\d{17}[0-9Xx]|\d{15}", number):
        raise HTTPException(422, "证件类型无法由号码确定")
    kind = execution_document_type_key(label or "居民身份证")
    if kind == "居民身份证" and re.fullmatch(r"1[3-9]\d{9}", _identity_key(number).replace("-", "")):
        raise HTTPException(422, "身份证号码疑似手机号，请核对证件原件")
    option = EXECUTION_PERSON_DOCUMENT_TYPES.get(kind)
    if not option or (lawyer and kind != "居民身份证"):
        raise HTTPException(422, f"证件类型“{label}”未匹配到官网选项，请核对")
    return option


def _civil_identity_issue(party: dict) -> str:
    if _norm(party.get("nationality")) not in ("", "中国", "中华人民共和国", "中国大陆"):
        return "国别或地区未匹配到官网选项"
    entity = _norm(party.get("identity_type")) == "legal_entity"
    if entity and _norm(party.get("document_type")) not in ("", "统一社会信用代码", "统一社会信用代码证", "统一社会信用代码证书"):
        return "单位证件类型未匹配到官网选项"
    holder = (party.get("legal_representative") or {}) if entity else party
    if not isinstance(holder, dict):
        return "负责人资料不完整"
    if holder.get("document_number"):
        try:
            _civil_document_option(holder)
        except HTTPException as exc:
            return ("负责人" if entity else "") + str(exc.detail)
    return ""


def _missing_official_required_fields(facts: dict[str, Any], materials: list[dict] | None = None) -> list[str]:
    """Validate the fields marked required on the court's online filing form."""
    terms = _case_terms(facts.get("cause"))
    missing: list[str] = []
    for key, label in (("court_name", "受诉法院"), ("cause", "案由"), ("case_name", "案件名称"), ("lawsuit_request", terms["request_label"])):
        if not _norm(facts.get(key)):
            missing.append(label)
    if _identity_key(facts.get("case_name")).isdigit():
        missing.append("案件名称不能仅填数字")
    party_details = facts.get("party_details") if isinstance(facts.get("party_details"), dict) else {}
    for role in ("plaintiffs", "defendants", "third_parties"):
        parties = _dedupe_parties(party_details.get(role))
        if role in {"plaintiffs", "defendants"} and not parties:
            missing.append(_role_label(role, terms))
        for index, party in enumerate(parties, start=1):
            if not isinstance(party, dict):
                missing.append(f"{_role_label(role, terms)} {index} 的完整资料")
                continue
            prefix = f"{_role_label(role, terms)} {index}"
            issue = _civil_identity_issue(party)
            if issue:
                missing.append(prefix + issue)
            for key, label in (("name", "姓名/名称"), ("identity_type", "主体类型"), ("document_number", "证件号码"), ("nationality", "国别或地区"), ("address", "住所地/住址")):
                if not _norm(party.get(key)) or (key == "identity_type" and _norm(party.get(key)) == "unknown"):
                    missing.append(f"{prefix}{label}")
            if _norm(party.get("identity_type")) == "natural_person" and not _norm(party.get("gender")) and not _gender_from_id_number(_norm(party.get("document_number")))[0]:
                missing.append(f"{prefix}性别")
    if _norm(facts.get("representation_mode")) == "lawyer_agent":
        agents = _dedupe_agents(facts.get("agents"))
        if not agents:
            agents = _dedupe_agents([facts.get("agent")])
        if not agents:
            missing.append("律师代理人资料")
        for index, agent in enumerate(agents, start=1):
            if not isinstance(agent, dict):
                missing.append(f"代理人 {index} 的完整资料")
                continue
            if agent.get("document_number"):
                try:
                    _civil_document_option(agent, lawyer=True)
                except HTTPException as exc:
                    missing.append(f"代理人 {index}{exc.detail}")
            if not _represented_numbers(agent, facts):
                missing.append(f"代理人 {index}的委托人")
            if any(other is not agent and _identity_key(other["name"]) == _identity_key(agent["name"]) for other in agents):
                missing.append(f"代理人 {index}同名且证件信息冲突")
            for key, label in (("name", "姓名"), ("document_number", "证件号码"), ("practice_number", "律师执业证号"), ("law_firm", "律师事务所")):
                if not _norm(agent.get(key)):
                    missing.append(f"代理人 {index}{label}")
    elif _dedupe_agents(facts.get("agents")) or _dedupe_agents([facts.get("agent")]):
        if _norm(facts.get("representation_mode")) in {"", "unknown"}:
            missing.append("代理身份/权限（已填写代理人，请选择）")
    if materials is not None and not _generate_service_online(materials):
        return missing
    service = facts.get("service_contact") if isinstance(facts.get("service_contact"), dict) else {}
    for key, label in (("mobile", "送达手机号码"), ("address", "送达地址")):
        if not _norm(service.get(key)):
            missing.append(label)
    return missing


def _party_payload(party: dict[str, Any], role: str, layy: dict[str, Any], *, execution: bool = False,
                   facts: dict | None = None, existing: dict | None = None) -> dict[str, Any]:
    """Convert a reviewed party card to the fields verified in the lawyer demo.

    Values are intentionally derived only from the confirmation card and the
    current draft; we never infer a person, identity number, or organisation
    code that the lawyer has not confirmed.
    """
    if role not in PARTY_ROLE_CODES:
        raise HTTPException(status_code=422, detail="不支持的当事人角色")
    name = _norm(party.get("name"))
    if not name:
        raise HTTPException(status_code=422, detail=f"{PARTY_ROLE_LABELS[role]}名称不能为空")
    identity_type = _norm(party.get("identity_type"))
    document_number = _norm(party.get("document_number"))
    if identity_type not in {"legal_entity", "natural_person"}:
        raise HTTPException(status_code=422, detail=f"请确认“{name}”的主体类型")
    if not document_number:
        raise HTTPException(status_code=422, detail=f"请补充“{name}”的证件号码")
    if not execution:
        issue = _civil_identity_issue(party)
        if issue:
            raise HTTPException(422, f"“{name}”的{issue}")
    country = (_norm(party.get("nationality")) or "中国") if execution else "中国"
    base = {
        "layyid": _norm(layy.get("id")),
        "fyId": _norm(layy.get("fyid") or layy.get("fyId")),
        # These are the verified 人民法院在线服务网 dictionary values, not
        # display-only values.  Sending merely ``156`` leaves 国别/地区 blank.
        "ssdw": PARTY_ROLE_CODES[role], "gj": "1501_GB0006-156", "cgj": country,
    }
    if not base["layyid"] or not base["fyId"]:
        raise HTTPException(status_code=409, detail="官网草稿缺少法院或草稿标识，请重新创建草稿")
    if identity_type == "legal_entity":
        representative = party.get("legal_representative") if isinstance(party.get("legal_representative"), dict) else {}
        # This is a filing contact only. Never store the lawyer's fallback as
        # a verified phone in the client archive or replace a portal contact.
        phone = _first_phone(representative.get("mobile")) or _norm((existing or {}).get("fddbrsjhm"))
        if role == "plaintiffs" and not phone and facts and facts.get("representation_mode") == "lawyer_agent":
            phone = _agent_mobile(_primary_agent(facts).get("mobile"))
        rep_code, rep_label = "", ""
        if _norm(representative.get("document_number")):
            rep_code, rep_label = (ID_CARD_CODE, "居民身份证") if execution else _civil_document_option(representative)
        return {
            **base,
            "dwmc": name,
            "dwzsd": _norm(party.get("address")),
            "zzlx": UNIFIED_CREDIT_CODE,
            "zzhm": document_number,
            "fddbrxm": _norm(representative.get("name")),
            "fddbrzw": _norm(representative.get("title")),
            "fddbrzjlx": rep_code,
            "cfddbrzjlx": rep_label,
            "fddbrzjhm": _norm(representative.get("document_number")),
            "fddbrsjhm": phone,
            "fddbrgddh": _first_phone(party.get("mobile")) or _norm((existing or {}).get("fddbrgddh")),
            "dwxz": "",
            "dsrlx": LEGAL_ENTITY_CODE,
            "cdsrlx": "法人",
            "czzlx": "统一社会信用代码证",
        }
    gender_code, gender_label = _gender_from_id_number(document_number)
    selected_gender = _norm(party.get("gender"))
    if selected_gender in {"男", "1"}:
        gender_code, gender_label = "1", "男"
    elif selected_gender in {"女", "2"}:
        gender_code, gender_label = "2", "女"
    if not gender_code:
        raise HTTPException(status_code=422, detail=f"请补充或核对自然人“{name}”的性别")
    code, label = (ID_CARD_CODE, "居民身份证") if execution else _civil_document_option(party)
    birth_date, age = _birth_and_age_from_id_number(document_number) if code == ID_CARD_CODE else ("", "")
    return {
        **base,
        "xm": name,
        "zjlx": code, "czjlx": label,
        "zjhm": document_number,
        "sjhm": _first_phone(party.get("mobile")) or _norm((existing or {}).get("sjhm")),
        "dz": _norm(party.get("address")),
        "dsrlx": NATURAL_PERSON_CODE,
        "cdsrlx": "自然人",
        "xb": f"1501_GB0001-{gender_code}", "cxb": gender_label,
        "csrq": birth_date, "nl": age,
    }


def _agent_payload(agent: dict[str, Any], plaintiff: dict[str, Any], layy: dict[str, Any]) -> dict[str, Any]:
    """Build the lawyer-agent payload verified from the normal filing flow."""
    name = _norm(agent.get("name"))
    identity_number = _norm(agent.get("document_number"))
    practice_number = _norm(agent.get("practice_number"))
    firm = _norm(agent.get("law_firm"))
    if not all((name, identity_number, practice_number, firm)):
        raise HTTPException(status_code=422, detail="律师代理需补全姓名、身份证号、执业证号和律师事务所")
    layy_id = _norm(layy.get("id"))
    court_id = _norm(layy.get("fyid") or layy.get("fyId"))
    represented_id = _norm(plaintiff.get("id"))
    represented_name = _party_name(plaintiff)
    if not all((layy_id, court_id, represented_id, represented_name)):
        raise HTTPException(status_code=409, detail="官网草稿中未找到原告，不能绑定律师代理")
    return {
        "bdlrid": represented_id,
        "bdlrMc": represented_name,
        "dlrlx": "1501_000013-1", "cdlrlx": "执业律师",
        "xm": name, "zjlx": ID_CARD_CODE, "czjlx": "居民身份证", "zjhm": identity_number,
        "zyzh": practice_number, "zyjg": firm, "sjhm": _first_phone(agent.get("mobile")),
        "ssdw": PARTY_ROLE_CODES["plaintiffs"],
        "csrq": "", "nl": "", "xb": "", "cxb": "",
        "layyid": layy_id, "fyId": court_id,
    }


def _filing_basic_warnings(facts: dict[str, Any], layy: dict[str, Any]) -> list[str]:
    warnings = []
    if _norm(facts.get("api_cause_code")) and _norm(facts.get("api_cause_code")) != _norm(layy.get("laayMz")):
        warnings.append("官网案由代码未回读一致")
    for local, official, label in (("case_name", "ajmc", "案件名称"),):
        if _norm(facts.get(local)) and re.sub(r"\s+", "", _norm(facts.get(local))) != re.sub(r"\s+", "", _norm(layy.get(official))):
            warnings.append(f"官网{label}未回读一致")
    expected_amount = _official_claim_amount(facts.get("claim_amount"))
    if expected_amount and _official_claim_amount(layy.get("sqbdje")) != expected_amount:
        warnings.append("官网标的额未回读一致")
    for key, label in (("hearing_procedure", "程序/审判请求"), ("prior_case", "既往关联案件")):
        if _norm(facts.get(key)):
            warnings.append(f"{label}未单独写入官网，请在官网核对")
    return warnings


def _filing_party_warnings(facts: dict[str, Any], rows: list[dict[str, Any]]) -> list[str]:
    warnings: list[str] = []
    details = facts.get("party_details") if isinstance(facts.get("party_details"), dict) else {}
    for role in PARTY_ROLE_CODES:
        for index, party in enumerate(_dedupe_parties(details.get(role)), 1):
            name = _norm(party.get("name"))
            number = _party_document_number(party)
            row = _match_official_party(rows, PARTY_ROLE_CODES[role], name, number)
            prefix = f"{PARTY_ROLE_LABELS[role]}{index}"
            if not row:
                warnings.append(f"官网{prefix}未回读到")
                continue
            try:
                expected = _party_payload(party, role, {"id": "verification", "fyid": "verification"},
                                          facts=facts, existing=row)
            except HTTPException:
                warnings.append(f"本地{prefix}资料不完整，无法逐项比对")
                continue
            fields = [("dwmc" if party.get("identity_type") == "legal_entity" else "xm", "姓名/名称"),
                      ("zzhm" if party.get("identity_type") == "legal_entity" else "zjhm", "证件号码"),
                      ("zzlx" if party.get("identity_type") == "legal_entity" else "zjlx", "证件类型"),
                      ("dwzsd" if party.get("identity_type") == "legal_entity" else "dz", "住所地"),
                      ("dsrlx", "主体类型"), ("gj", "国别或地区代码"), ("cgj", "国别或地区")]
            if party.get("identity_type") == "legal_entity":
                fields.extend((("czzlx", "单位证件类型名称"), ("fddbrzjlx", "负责人证件类型"),
                               ("cfddbrzjlx", "负责人证件类型名称"), ("fddbrxm", "负责人姓名"), ("fddbrzw", "负责人职务"),
                               ("fddbrzjhm", "负责人证件号码"), ("fddbrsjhm", "负责人电话"), ("fddbrgddh", "单位电话")))
            else:
                fields.extend((("czjlx", "证件类型名称"), ("sjhm", "联系电话"), ("xb", "性别")))
            for key, label in fields:
                if _norm(expected.get(key)) and re.sub(r"\s+", "", _norm(expected.get(key))).upper() != re.sub(r"\s+", "", _norm(row.get(key))).upper():
                    warnings.append(f"官网{prefix}{label}未回读一致")
    return warnings


def _filing_agent_warnings(facts: dict, rows: list[dict], parties: list[dict]) -> list[str]:
    if _norm(facts.get("representation_mode")) != "lawyer_agent":
        return []
    warnings = []
    try:
        bindings = _agent_bindings(facts, parties)
    except HTTPException as exc:
        return [str(exc.detail)]
    for index, (agent, plaintiff) in enumerate(bindings, 1):
        try:
            candidates = _official_agent_matches(agent, rows)
            matches = [item for item in candidates if _agent_principal_id(item) == _norm(plaintiff["id"])]
        except HTTPException as exc:
            warnings.append(f"代理人{index}的委托人关系无法确认：{exc.detail}")
            continue
        if len(matches) != 1:
            warnings.append(f"官网代理人{index}的委托人未回读一致")
            continue
        row = matches[0]
        if any(_norm(row.get(k)) and _identity_key(_party_name(plaintiff)) != _identity_key(row[k])
               for k in ("bdlrMc", "bdlrmc")):
            warnings.append(f"官网代理人{index}的委托人名称未回读一致")
        for local, official, label in (("name", "xm", "姓名"), ("document_number", "zjhm", "证件号码"),
                                       ("practice_number", "zyzh", "执业证号"), ("law_firm", "zyjg", "律师事务所"),
                                       ("mobile", "sjhm", "手机号码")):
            if _norm(agent.get(local)) and re.sub(r"\s+", "", _norm(agent.get(local))).upper() != re.sub(r"\s+", "", _norm(row.get(official))).upper():
                warnings.append(f"官网代理人{index}{label}未回读一致")
    return warnings


def _postal_address(item: dict[str, Any]) -> str:
    """The court stores a region code in dz, a region label in dzMc and the street in xxdz."""
    region, detail = _norm(item.get("dzMc")), _norm(item.get("xxdz"))
    if detail:
        # Some users include city and district again in the free-text street field.
        # Remove only the exact overlapping administrative prefix.
        region = re.sub(r"\s+", "", region)
        detail = re.sub(r"\s+", "", detail)
        for start in (0, *(m.end() for m in re.finditer(r"省|自治区|市", region))):
            prefix = region[start:]
            if prefix and detail.startswith(prefix):
                return region + detail[len(prefix):]
        return region + detail
    for key in ("address", "sddz", "yjdz", "mailAddress", "mailingAddress", "detailAddress"):
        if _norm(item.get(key)):
            return _norm(item[key])
    fallback = _norm(item.get("dz"))
    return fallback if not region and not fallback.isdigit() else ""


def _service_address_choice(addresses: Any, service: Any) -> tuple[str, str]:
    """Only pick a uniquely matching saved address, or flag an opaque sole record."""
    records = [item for item in addresses if isinstance(item, dict) and _norm(item.get("bh"))] if isinstance(addresses, list) else []
    if not records:
        raise HTTPException(status_code=422, detail="当前一张网账号没有已保存的邮寄送达地址，请先在官网个人信息中保存后继续")
    service = service if isinstance(service, dict) else {}
    def normalise_address(value: Any) -> str:
        text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", _norm(value))).lower()
        return re.sub(r"(\d+)楼", r"\1层", text)

    def same_address(left: str, right: str) -> bool:
        if left == right:
            return True
        province = r"^[^省市区]{2,8}省"
        left_province, right_province = re.match(province, left), re.match(province, right)
        if bool(left_province) == bool(right_province):
            return False
        return (left[left_province.end():] == right if left_province
                else right[right_province.end():] == left)

    wanted = normalise_address(service.get("address"))
    phone_keys = ("mobile", "phone", "sjhm", "lxdh")
    def values(item: dict[str, Any], keys: tuple[str, ...]) -> set[str]:
        return {re.sub(r"\s+", "", _norm(item.get(key))) for key in keys if _norm(item.get(key))}
    matches = [item for item in records if wanted and same_address(wanted, normalise_address(_postal_address(item)))]
    mobile = re.sub(r"\s+", "", _norm(service.get("mobile")))
    if len(matches) > 1 and mobile:
        matches = [item for item in matches if mobile in values(item, phone_keys)]
    if len(matches) == 1:
        return _norm(matches[0]["bh"]), ""
    if len(records) == 1 and not matches:
        exposed = _postal_address(records[0])
        if wanted and (exposed or _norm(records[0].get("dz"))):
            raise HTTPException(status_code=422, detail="Stella 送达地址与官网邮寄地址不一致，请对照后选择本案地址")
        return _norm(records[0]["bh"]), "官网只返回一条保存的送达地址，但无法自动核对其内容，请在官网确认"
    raise HTTPException(status_code=422, detail="无法唯一匹配送达地址，请对照官网邮寄地址。如有同址记录，请在官网选择后继续")


def _court_records(page: Any) -> list[dict[str, Any]]:
    data = page.get("data", page.get("records")) if isinstance(page, dict) else page
    if isinstance(data, dict):
        data = data.get("records") or data.get("data")
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


async def _saved_postal_addresses(api) -> list[dict[str, Any]]:
    page = await api("POST", "/yzw-zxfw-yhfw/api/v1/grxx/yjsd/list", {"pageNum": 1, "pageSize": 1000})
    return [item for item in _court_records(page) if _norm(item.get("bh"))]


async def _service_address_inputs(api, service: Any) -> tuple[str, str, dict[str, Any]]:
    addresses = await _saved_postal_addresses(api)
    address_id, address_warning = _service_address_choice(addresses, service)
    signatures = _court_records(await api("POST", "/yzw-zxfw-ajfw/api/v1/dzqm/dzqmList", {"pageNum": 1, "pageSize": 1000}))
    signatures = [item for item in signatures if _norm(item.get("osspath"))]
    if not signatures:
        raise HTTPException(status_code=422, detail="当前一张网账号没有已保存的电子签名，请先在官网完成签名后继续")
    signature = _service_address_signature(signatures)
    if not signature:
        raise HTTPException(status_code=422, detail="当前一张网账号有多份已保存的电子签名，请在官网草稿中选择签名并生成送达地址确认书，再回到 Stella 继续")
    return address_id, address_warning, signature


def _service_address_payload(slot: dict[str, Any], draft: dict[str, Any], service: Any,
                             address_id: str, signature: dict[str, Any]) -> dict[str, Any]:
    service = service if isinstance(service, dict) else {}
    return {
        **slot, "qmPath": _norm(signature.get("osspath")), "sddzxxId": address_id,
        "sjhm": _first_phone(service.get("mobile")), "email": "", "layyid": _norm(draft.get("id")),
        "fyId": _norm(draft.get("fyid") or draft.get("fyId")), "ssclid": _norm(slot.get("ssclid") or slot.get("id")),
    }

"""Resolve local filing profiles, service defaults and contact phones."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from typing import Any

from .filing_parties import _identity_conflict
from .filing_values import _identity_key, _loads, _norm


def _agent_with_profile(agent: dict, saved: dict, notes: list[str]) -> dict:
    """A practice certificate misread as an ID can be corrected only on an exact match."""
    agent = dict(agent)
    practice = _identity_key(agent.get("practice_number"))
    if (practice and agent.get("document_type") in ("律师执业证", "律师执业证书")
            and _identity_key(agent.get("document_number")) == practice == _identity_key(saved.get("practice_number"))
            and re.fullmatch(r"\d{17}[\dX]", _identity_key(saved.get("document_number")))):
        agent.update(document_number=saved["document_number"], document_type="居民身份证")
        notes.append(f"{agent['name']} 的身份证号已从匹配的律师资料库带入，请核对")
    if _identity_conflict(agent, saved):
        notes.append(f"{agent['name']} 的证件号码或执业证号与律师资料库不一致，已保留本案资料")
        return agent
    return _merge_party(agent, saved)


def _execution_default_service_contact(conn: Any, saved: dict | None = None) -> dict[str, str] | None:
    """One complete saved pair must match every contact field already specified."""
    saved = saved or {}
    mobile, address = _norm(saved.get("mobile")), _norm(saved.get("address"))
    if mobile and address:
        return None
    pairs = set()
    for row in conn.execute("SELECT mobile,address FROM automated_filing_service_contacts"):
        phone, place = _norm(row["mobile"]), _norm(row["address"])
        if not phone or not place:
            continue
        if mobile and _identity_key(phone) != _identity_key(mobile):
            continue
        if address and _identity_key(place) != _identity_key(address):
            continue
        pairs.add((mobile or phone, address or place))
        if len(pairs) > 1:
            return None
    if not pairs:
        return None
    phone, place = pairs.pop()
    return {"mobile": phone, "address": place}


def _execution_agent_address_default(conn: Any) -> str:
    from .appearance import read_appearance_profile

    try:
        return _norm(read_appearance_profile(conn).get("firm_address"))
    except sqlite3.OperationalError as exc:
        if "no such table: app_preferences" not in str(exc):
            raise
        return ""


def _filing_phone_presets(conn: Any):
    return conn.execute(
        "SELECT mobile,note FROM automated_filing_legal_rep_phones "
        "ORDER BY CASE WHEN note='默认' THEN 0 ELSE 1 END, datetime(updated_at) DESC, mobile LIMIT 50"
    ).fetchall()


def _first_phone(value: Any) -> str:
    """Keep one contact per field, including a landline's area code and extension."""
    raw = _norm(value)
    text = unicodedata.normalize("NFKC", raw)
    first = re.split(r"[,、;/|\\\n\r]+|(?:或者|或|以及|和|及)(?=\s*\+?\d)", text, maxsplit=1)[0].strip()
    # Distinguish adjacent phone numbers from spaces within a single mobile.
    mobile = re.match(r"^(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?=\s+\+?\d|1[3-9]\d{9})", first)
    if mobile:
        first = mobile.group()
    else:
        pair = re.match(r"^(.{7,}?)\s+(?=\+?[\d()-]{7,})", first)
        if pair and len(re.sub(r"\D", "", pair[1])) >= 7:
            first = pair[1]
    if first and first != text:
        return re.sub(r"^(?:联系电话|电话|手机号码?|手机|座机)\s*:\s*", "", first)
    return raw


def _filing_phones(facts: dict) -> None:
    """Normalize review and write data without changing source documents or contact archives."""
    contacts = [facts.get("service_contact"), facts.get("agent")]
    if isinstance(facts.get("agents"), list):
        contacts.extend(facts["agents"])
    details = facts.get("party_details") if isinstance(facts.get("party_details"), dict) else facts
    for role in ("plaintiffs", "defendants", "third_parties", "applicants", "respondents"):
        for party in details.get(role) if isinstance(details.get(role), list) else []:
            if isinstance(party, dict):
                contacts.extend((party, party.get("legal_representative")))
    for contact in contacts:
        if isinstance(contact, dict) and contact.get("mobile"):
            contact["mobile"] = _first_phone(contact["mobile"])


def _agent_mobile(value: Any) -> str:
    phone = re.sub(r"[\s-]+", "", unicodedata.normalize("NFKC", _first_phone(value)))
    return phone if re.fullmatch(r"1[3-9][0-9]{9}", phone) else ""


def _saved_agent_phone(conn: Any, agent: dict) -> str:
    name = _norm(agent["name"])
    profile = conn.execute("SELECT mobile,document_number,practice_number FROM automated_filing_agent_profiles WHERE name=?", (name,)).fetchone()
    if profile and _identity_conflict(agent, dict(profile)):
        return ""
    if profile and (phone := _agent_mobile(profile["mobile"])):
        return phone
    try:
        rows = conn.execute("SELECT phone FROM suohan_lawyers WHERE name=?", (name,)).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table: suohan_lawyers" not in str(exc):
            raise
        return ""
    matches = {phone for row in rows if (phone := _agent_mobile(row["phone"]))}
    return matches.pop() if len(matches) == 1 else ""


def _default_agent_phones(conn: Any, facts: dict) -> list[int]:
    agents = facts.get("agents") or []
    filled = []
    for index, agent in enumerate(agents):
        if not isinstance(agent, dict) or not _norm(agent.get("name")) or _norm(agent.get("mobile")):
            continue
        if sum(isinstance(a, dict) and _identity_key(a.get("name")) == _identity_key(agent["name"]) for a in agents) != 1:
            continue
        phone = _saved_agent_phone(conn, agent)
        if phone:
            agent["mobile"] = phone
            filled.append(index)
    return filled


def _opponent_profile(profile: dict) -> dict:
    """Older archives can contain the filing lawyer's presets. Use case-specific phones only."""
    result = dict(profile)
    result.pop("mobile", None)
    if isinstance(result.get("legal_representative"), dict):
        result["legal_representative"] = dict(result["legal_representative"])
        result["legal_representative"].pop("mobile", None)
    return result


def _primary_agent(facts: dict) -> dict:
    agents = facts.get("agents") or [facts.get("agent")]
    return next((item for item in agents if isinstance(item, dict) and _norm(item.get("name"))), {})


def _execution_payment_phone_default(conn: Any, facts: dict[str, Any]) -> str:
    agent = _primary_agent(facts)
    return (_agent_mobile(agent.get("mobile")) or _saved_agent_phone(conn, agent)) if agent else ""


def _party_from_library(row: Any, *, role: str) -> dict[str, Any]:
    legal_entity = _norm(row["party_type"]) not in {"个人", "自然人"}
    saved = _loads(row["filing_profile_json"], {}) if "filing_profile_json" in row.keys() else {}
    has = lambda key: _norm(row[key]) if key in row.keys() else ""
    legacy = {
        "name": _norm(row["name"]),
        "identity_type": "legal_entity" if legal_entity else "natural_person",
        "document_type": has("document_type") or ("统一社会信用代码" if legal_entity else "居民身份证"),
        "document_number": _norm(row["identity_code"]), "nationality": has("nationality") or "中国", "gender": has("gender"),
        "mobile": _norm(row["phone"]), "address": _norm(row["address"]),
        "legal_representative": {"name": _norm(row["legal_representative"]), "title": _norm(row["legal_representative_title"]), "document_type": has("legal_representative_document_type"), "document_number": has("legal_representative_document_number"), "mobile": has("legal_representative_mobile")},
        "library": "clients" if role == "plaintiffs" else "opponents",
        "library_id": row["id"],
    }
    merged = _merge_party(legacy, saved if isinstance(saved, dict) else {})
    merged["library"] = legacy["library"]; merged["library_id"] = legacy["library_id"]
    return merged


def _merge_party(ai_party: dict[str, Any], library_party: dict[str, Any] | None, *, allow_alternate: bool = False) -> dict[str, Any]:
    """Keep all AI facts; only fill blanks from an exactly-named library record."""
    result = dict(library_party or {})
    if not allow_alternate and _identity_conflict(ai_party, result):
        return dict(ai_party)
    for key, value in ai_party.items():
        if key == "legal_representative":
            base = dict(result.get(key) or {})
            if not allow_alternate and isinstance(value, dict) and (_identity_conflict(value, base) or (
                    value.get("name") and base.get("name") and _identity_key(value["name"]) != _identity_key(base["name"]))):
                base = {}
            for subkey, subvalue in (value or {}).items():
                if _norm(subvalue): base[subkey] = subvalue
            result[key] = base
        elif _norm(value) or isinstance(value, (int, float)):
            result[key] = value
    return result

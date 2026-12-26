"""Reconcile reviewed parties and mandates with the court’s draft and OCR rows."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from fastapi import HTTPException

from .court_filing_ocr import _proven_organisation_ocr_variant
from .filing_values import _identity_key, _norm


PARTY_ROLE_CODES = {"plaintiffs": "1501_030109-1", "defendants": "1501_030109-2", "third_parties": "1501_030109-5"}
PARTY_ROLE_LABELS = {"plaintiffs": "原告", "defendants": "被告", "third_parties": "第三人"}
NATURAL_PERSON_CODE = "1501_000011-1"
LEGAL_ENTITY_CODE = "1501_000011-2"
ID_CARD_CODE = "1501_000015-1"
UNIFIED_CREDIT_CODE = "1501_000031-4"


def _identity_conflict(left: dict, right: dict) -> bool:
    return any(_identity_key(left.get(key)) and _identity_key(right.get(key))
               and _identity_key(left[key]) != _identity_key(right[key])
               for key in ("document_number", "practice_number"))


def _dedupe_agents(items: Any) -> list[dict[str, Any]]:
    """Keep one editable agent card per person, preserving the fullest data."""
    result: list[dict[str, Any]] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not _norm(item.get("name")):
            continue
        name = _norm(item["name"])
        # OCR and DOCX extraction commonly insert internal spaces in Chinese
        # names (for example “周  曦”).  They still identify the same lawyer.
        matches = [other for other in result if _identity_key(name) == _identity_key(other["name"])
                   and not _identity_conflict(item, other)]
        if len(matches) != 1:
            existing = dict(item)
            existing["name"] = name
            result.append(existing)
            continue
        existing = matches[0]
        for key, value in item.items():
            if not _norm(existing.get(key)) and _norm(value):
                existing[key] = value
    return result


def _dedupe_parties(items: Any) -> list[dict[str, Any]]:
    """Keep one reviewed party card per identity, retaining the fullest card.

    Models occasionally return a party once from the complaint and once from
    an identity attachment.  The confirmation screen and the court API both
    need one party in that situation.  Prefer the document number where it is
    available; otherwise fall back to the whitespace-insensitive name.
    """
    result: list[dict[str, Any]] = []
    by_identity: dict[str, dict[str, Any]] = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not _norm(item.get("name")):
            continue
        name = _norm(item.get("name"))
        number = re.sub(r"\s+", "", _norm(item.get("document_number"))).upper()
        compact_name = re.sub(r"\s+", "", name)
        key = f"id:{number}" if number else f"name:{compact_name}"
        existing = by_identity.get(key)
        if existing is None:
            existing = dict(item)
            existing["name"] = name
            by_identity[key] = existing
            result.append(existing)
            continue
        for field, value in item.items():
            if field == "legal_representative" and isinstance(value, dict):
                representative = dict(existing.get(field) or {})
                for subfield, subvalue in value.items():
                    if not _norm(representative.get(subfield)) and _norm(subvalue):
                        representative[subfield] = subvalue
                existing[field] = representative
            elif not _norm(existing.get(field)) and _norm(value):
                existing[field] = value
    return result


def _authority_agent_names(text: str, profiles: dict | None = None) -> list[str]:
    """Extract every 委托书 “受委托人” before asking the model to enrich it."""
    names: list[str] = []
    for value in re.findall(
        r"受\s*委\s*托\s*人\s*[：:]\s*(.{2,80}?)(?=\n|受\s*委\s*托\s*人|工\s*作\s*单\s*位|现\s*授\s*权|$)",
        str(text or ""),
    ):
        # A scanned line can preserve the telephone number while mangling a
        # short Chinese name.  The number printed immediately after an
        # authorised lawyer is still documentary evidence, so use it to
        # recover the matching firm profile rather than retaining OCR noise.
        phone = re.search(r"1[3-9]\d{9}", value)
        matches = [profile_name for profile_name, profile in (profiles or {}).items()
                   if phone and _norm(profile.get("mobile")) == phone.group(0)]
        matched_profile = matches[0] if len(matches) == 1 else ""
        name = re.split(r"(?:联系电话|电话|手机)\s*[：:]?", value.strip())[0].strip(" ，,。;；")
        name = re.sub(r"(?:律师|先生|女士)\s*$", "", name).strip()
        if matched_profile and not re.search(r"[㐀-鿿]", name):
            name = matched_profile
        # Word processors frequently place spaces between Chinese name
        # characters (for example “周  曦”); they do not create a new person.
        name = re.sub(r"\s+", "", name)
        if 1 < len(name) <= 12 and name not in names:
            names.append(name)
    return names


def _party_name(value: dict[str, Any]) -> str:
    return _norm(value.get("dwmc") or value.get("xm") or value.get("name"))


def _party_document_number(value: dict[str, Any]) -> str:
    return re.sub(r"\s+", "", _norm(value.get("zzhm") or value.get("zjhm") or value.get("document_number"))).upper()


def _match_official_party(existing: list[dict[str, Any]], role_code: str, name: str, number: str) -> dict[str, Any] | None:
    """Match a reviewed party to an existing official row.

    A newly-created Court Online draft can asynchronously create one empty
    party row for each role.  Its name may already be populated, but its
    identity type and document number are blank or wrong.  That is an editable
    placeholder, not a second party: prefer it before making a POST.
    """
    rows = [item for item in existing if isinstance(item, dict)]
    candidates = [item for item in rows if _norm(item.get("ssdw")) == role_code]
    document = re.sub(r"\s+", "", _norm(number)).upper()
    if document:
        matched = next((item for item in candidates if _party_document_number(item) == document), None)
        if matched:
            return matched
    # An existing row with the same displayed name is still the best match
    # when the document has not yet been saved by the official wizard.
    matched = next((item for item in candidates if name and _party_name(item) == name
                    and not (document and _party_document_number(item))), None)
    if matched:
        return matched
    # Never repurpose a named, document-less OCR card for a *different*
    # reviewed party.  OCR commonly produces a nearly-spelled organisation
    # card; treating it as a generic empty slot would overwrite that card and
    # still leave the actual reviewed organisation missing.  A blank-name row
    # is the only safe generic placeholder.
    matched = next((item for item in candidates if not _party_document_number(item) and not _party_name(item)), None)
    if matched:
        return matched
    # A Court Online draft may report a party's litigation status (``ssdw``)
    # under a different value than the role code this client sent.  With no
    # same-role candidate we must fall back to a globally-unique identity key
    # before ever POSTing a new row, otherwise re-running a stage on a draft
    # that already holds these parties silently appends a second copy of each.
    # The document number (ID card / unified social credit code) is unique, so
    # it is a safe cross-role key when no same-role row matched.
    if document:
        matched = next((item for item in rows if _party_document_number(item) == document), None)
        if matched:
            return matched
    # As a last resort, an empty (not-yet-filled) placeholder row with the same
    # displayed name is still this person's editable card, never a new party.
    if name:
        matched = next((item for item in rows if not _party_document_number(item) and _party_name(item) == name), None)
        if matched:
            return matched
    return None


def _party_write_plan(rows: list[dict], facts: dict) -> dict:
    """Reserve exact IDs before assigning named OCR cards or genuinely empty slots."""
    available = [row for row in rows if isinstance(row, dict)]
    keys = [(role, _party_name(party), _party_document_number(party)) for role in PARTY_ROLE_CODES
            for party in _dedupe_parties((facts.get("party_details") or {}).get(role))]
    plan = {}

    def reserve(key, candidates):
        if not candidates:
            return
        row = candidates[0]
        row_id = _norm(row.get("id"))
        if len(candidates) != 1 or not row_id or sum(_norm(other.get("id")) == row_id for other in available) != 1:
            raise HTTPException(409, f"官网“{key[1]}”的当事人卡无法唯一对应，请核对草稿")
        plan[key] = row
        available.remove(row)

    for key in keys:
        role, name, number = key
        if not number:
            raise HTTPException(422, f"请补充“{name}”的证件号码")
        exact = [row for row in available if _party_document_number(row) == number]
        if any(_norm(row.get("ssdw")) in PARTY_ROLE_CODES.values() and
               _norm(row.get("ssdw")) != PARTY_ROLE_CODES[role] for row in exact):
            raise HTTPException(409, f"官网“{name}”的诉讼地位与本案不一致，请核对草稿")
        reserve(key, exact)
    for key in keys:
        if key in plan:
            continue
        role, name, number = key
        same = [row for row in available if _party_name(row) == name and
                _norm(row.get("ssdw")) in ("", PARTY_ROLE_CODES[role])]
        if any(_party_document_number(row) for row in same):
            raise HTTPException(409, f"官网“{name}”的证件号码与本案不一致，已保留原卡")
        if same and sum(other[:2] == key[:2] and other not in plan for other in keys) > 1:
            raise HTTPException(409, f"官网存在同名的“{name}”，请核对各自证件")
        reserve(key, same)
    for key in keys:
        if key not in plan:
            empty = [row for row in available if _norm(row.get("ssdw")) == PARTY_ROLE_CODES[key[0]]
                     and not _party_document_number(row) and not _party_name(row)
                     and not any(_norm(row.get(k)) for k in ("dz", "dwzsd", "sjhm", "fddbrxm", "fddbrzjhm"))]
            reserve(key, empty[:1])
    return plan


def _official_autofill_covers_local_parties(rows: list[dict[str, Any]], facts: dict[str, Any]) -> bool:
    """True only after the court OCR has produced a named card for each party.

    Court OCR often emits a card with the name/address but no identity number.
    That card is still safe to PATCH with the reviewed identity fields. An
    unnamed default card is never accepted, so the API cannot create a second
    card while recognition is still pending.
    """
    details = facts.get("party_details") if isinstance(facts.get("party_details"), dict) else {}
    local_parties = [
        party for role in PARTY_ROLE_CODES
        for party in _dedupe_parties(details.get(role))
        if isinstance(party, dict) and _norm(party.get("name"))
    ]
    if not local_parties:
        return False
    for party in local_parties:
        name = _norm(party.get("name"))
        number = re.sub(r"\s+", "", _norm(party.get("document_number"))).upper()
        if number:
            if not any(
                _party_document_number(row) == number
                or (_party_name(row) == name and not _party_document_number(row))
                for row in rows if isinstance(row, dict)
            ):
                return False
        elif not any(_party_name(row) == name for row in rows if isinstance(row, dict)):
            return False
    return True


def _complete_proven_ocr_matches(rows: list[dict[str, Any]], facts: dict[str, Any], *, require_variant: bool = True) -> dict[tuple[str, str, str], dict[str, Any]]:
    """Return an unambiguous complete mapping, including proven organisation OCR errors.

    This fast path must never turn a missing party into an early POST. Every
    reviewed party needs a distinct, identified official row, and each row
    must have exactly one candidate. Approximate matches require the same
    role, representative and full address and the browser guard's narrow
    single-character organisation rule. Unknown/conflicting IDs are excluded.
    """
    details = facts.get("party_details") if isinstance(facts.get("party_details"), dict) else {}
    parties = [(role, party) for role in PARTY_ROLE_CODES for party in _dedupe_parties(details.get(role))]
    if not parties:
        return {}
    matches: dict[tuple[str, str, str], dict[str, Any]] = {}
    used_ids: set[str] = set()
    has_variant = False
    for role, party in parties:
        name = _norm(party.get("name"))
        number = _party_document_number(party)
        representative = party.get("legal_representative") if isinstance(party.get("legal_representative"), dict) else {}
        reviewed = {"dwmc": name, "dwzsd": _norm(party.get("address")), "fddbrxm": _norm(representative.get("name"))}
        candidates = []
        for row in rows:
            if not isinstance(row, dict) or not _norm(row.get("id")):
                continue
            row_number = _party_document_number(row)
            same_role = _norm(row.get("ssdw")) == PARTY_ROLE_CODES[role]
            variant_evidence = bool(party.get("identity_type") == "legal_entity" and same_role
                                    and _proven_organisation_ocr_variant(reviewed, row))
            if row_number and row_number != number and same_role and (_party_name(row) == name or variant_evidence):
                return {}
            exact = bool((number and row_number == number) or
                         (same_role and _party_name(row) == name and (not row_number or row_number == number)))
            variant = bool(not row_number and variant_evidence)
            if exact or variant:
                candidates.append((row, variant and not exact))
        if len(candidates) != 1:
            return {}
        row, variant = candidates[0]
        row_id = _norm(row.get("id"))
        if row_id in used_ids:
            return {}
        used_ids.add(row_id)
        matches[(role, name, number)] = row
        has_variant = has_variant or variant
    return matches if has_variant or not require_variant else {}


def _official_placeholder(item: Any, rows: list[dict[str, Any]]) -> bool:
    """Whether an official party row is an empty card materialised by the wizard.

    The court's “完善案件信息” wizard renders one placeholder card per role when
    a draft is loaded into it, typed ``1501_000011-3`` (非法人组织) with no
    document number.  These rows are not a party the client wrote; counting them
    as a duplicate makes every review report a false "too many parties".
    """
    if not isinstance(item, dict):
        return True
    if _party_document_number(item):
        return False
    # A same-role row that shares its displayed name but already carries a
    # document number is the real card, so this document-less row is its
    # duplicated placeholder.
    name = _party_name(item)
    role = _norm(item.get("ssdw"))
    for other in rows:
        if other is item or not isinstance(other, dict):
            continue
        if (_party_document_number(other) and _party_name(other) == name and _norm(other.get("ssdw")) == role):
            return True
    dsrlx = _norm(item.get("dsrlx"))
    return (not name) or dsrlx == "1501_000011-3" or not dsrlx


def _one_ocr_character_away(left: Any, right: Any) -> bool:
    """Whether two non-empty OCR fields differ by at most one character.

    This deliberately is not broad fuzzy matching.  It is used only with a
    document-less wizard card, the same litigation role, and both the name
    *and* address, so that a one-character OCR omission can be cleaned up
    after its confirmed, document-carrying replacement exists.
    """
    a = re.sub(r"\s+", "", _norm(left))
    b = re.sub(r"\s+", "", _norm(right))
    if not a or not b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(one != two for one, two in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    index_a = index_b = edits = 0
    while index_a < len(a) and index_b < len(b):
        if a[index_a] == b[index_b]:
            index_a += 1; index_b += 1
            continue
        edits += 1
        if edits > 1:
            return False
        index_b += 1
    return True


def _same_named_or_proven_ocr_variant(item: dict[str, Any], candidate: dict[str, Any]) -> bool:
    """Return true only for an exact party name or a very narrow OCR variant."""
    name = _party_name(item)
    candidate_name = _party_name(candidate)
    if name and name == candidate_name:
        return True
    if _norm(item.get("ssdw")) != _norm(candidate.get("ssdw")):
        return False
    address = _norm(item.get("dwzsd") or item.get("dz"))
    candidate_address = _norm(candidate.get("dwzsd") or candidate.get("dz"))
    return bool(address and candidate_address and _one_ocr_character_away(name, candidate_name)
                and _one_ocr_character_away(address, candidate_address))


def _effective_official_parties(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Count every named card shown by the court, including incomplete duplicates.

    A missing document or organisation type is not evidence that a card is
    invisible. Hiding those rows made the review say 4/4 while the wizard had 8.
    """
    return [item for item in rows if isinstance(item, dict)
            and (_party_name(item) or _party_document_number(item))]


def _party_review_issues(rows: list[dict]) -> list[str]:
    """An incomplete card may already have linked data. Never delete it on a readback."""
    issues, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = _party_name(row) or "未命名当事人"
        if not _party_document_number(row):
            issues.append(f"官网有待核对的空卡或证件不完整的当事人卡（{name}）")
            continue
        key = (_norm(row.get("ssdw")), _party_document_number(row))
        if key in seen:
            issues.append(f"官网“{name}”有重复当事人卡，请核对资料和代理关系后处理")
        seen.add(key)
    return issues


def _gender_from_id_number(number: str) -> tuple[str, str]:
    """Return the court's sex code and label from an 18-digit PRC ID number."""
    value = _norm(number).upper()
    if len(value) == 18 and value[:17].isdigit():
        return ("1", "男") if int(value[16]) % 2 else ("2", "女")
    return "", ""


def _birth_and_age_from_id_number(number: str) -> tuple[str, int | str]:
    """Derive the court-form birth date and age from a valid PRC ID number."""
    value = _norm(number).upper()
    if len(value) != 18 or not value[:17].isdigit():
        return "", ""
    try:
        born = dt.datetime.strptime(value[6:14], "%Y%m%d").date()
    except ValueError:
        return "", ""
    today = dt.date.today()
    return born.isoformat(), today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _represented_numbers(agent: dict, facts: dict) -> list[str]:
    plaintiffs = _dedupe_parties((facts.get("party_details") or {}).get("plaintiffs"))
    valid = {_party_document_number(p) for p in plaintiffs} - {""}
    selected = agent.get("represented_numbers")
    if not selected and len(plaintiffs) == 1:
        return sorted(valid)
    if not isinstance(selected, list):
        return []
    numbers = list(dict.fromkeys(_identity_key(value) for value in selected))
    return numbers if set(numbers) <= valid else []


def _infer_represented_parties(facts: dict, documents: list[dict], profiles: dict,
                               issues: list[str] | None = None) -> None:
    """Tie an authorization to a named grantor and lawyer in that same document."""
    plaintiffs = _dedupe_parties((facts.get("party_details") or {}).get("plaintiffs"))
    links = {}
    for document in documents:
        if document.get("category") != "authority":
            continue
        source = document.get("native_text") or document.get("text") or ""
        grantors = re.findall(r"(?<!受)委托人(?:（[^）\n]*）)?[:：]([^\n，,。；;]+)", re.sub(r"[ \t　]", "", source))
        numbers = set()
        for name in grantors:
            matches = [p for p in plaintiffs if _identity_key(p["name"]) == _identity_key(name)]
            if len(matches) == 1 and _party_document_number(matches[0]):
                numbers.add(_party_document_number(matches[0]))
        if len(numbers) != 1:
            continue
        for name in _authority_agent_names(source, profiles):
            links.setdefault(_identity_key(name), set()).update(numbers)
    for agent in facts.get("agents") or []:
        if not isinstance(agent, dict):
            continue
        numbers = links.get(_identity_key(agent.get("name")))
        if numbers:
            previous = {_identity_key(n) for n in agent.get("represented_numbers") or [] if n}
            if previous and previous != numbers:
                if issues is not None:
                    expected = "、".join(p["name"] for p in plaintiffs if _party_document_number(p) in numbers)
                    issues.append(f"{agent['name']} 已选的委托人与授权书所载的{expected}不一致，请核对")
                continue
            agent["represented_numbers"] = sorted(numbers)

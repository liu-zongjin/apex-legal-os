"""Court attachment slots, file versions, certificate choices and service signatures."""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from .filing_documents import _internal_approval
from .filing_parties import _dedupe_agents
from .filing_values import _identity_key, _norm


AGENT_MATERIALS = {"authority", "agent_identity", "lawyer_certificate", "law_firm_letter"}
MATERIAL_SLOT_NAMES = {
    "complaint": "起诉状",
    "evidence_index": "证据目录及证据材料",
    "evidence": "证据目录及证据材料",
    "identity": "当事人身份证明",
    "authority": "委托代理人委托手续和身份材料",
    "lawyer_certificate": "委托代理人委托手续和身份材料",
    "law_firm_letter": "委托代理人委托手续和身份材料",
    "agent_identity": "委托代理人委托手续和身份材料",
    "service_address": "送达地址确认书",
    "other": "其他材料",
}
SERVICE_ADDRESS_SIGNATURE_VERSION = "20251027175751"
SERVICE_ADDRESS_SIGNATURE_TIME = "2025-10-27 17:57:51"


def _material_source_key(item: dict) -> str:
    source = str(item.get("relative_path") or item["path"]) if not item.get("persistent") else "certificate:" + str(item["path"])
    return hashlib.sha256(source.encode()).hexdigest()


def _material_names(planned: list[tuple[dict, str]], records: list[dict]) -> dict:
    """Keep the original basename when unique, and do not change a previously saved name."""
    counts = Counter((slot, Path(item["path"]).name) for item, slot in planned)
    saved = {(row.get("slot"), row.get("source_key")): row.get("name") for row in records if isinstance(row, dict)}
    names = {}
    for item, slot in planned:
        key, path = _material_source_key(item), Path(item["path"])
        suffix = f"-{key[:8]}" if counts[slot, path.name] > 1 else ""
        names[id(item)] = saved.get((slot, key)) or f"{slot}-{path.stem}{suffix}{path.suffix}"
    if len(set(names.values())) != len(planned):
        raise HTTPException(422, "材料名称无法唯一匹配，请核对同名文件")
    return names


def _material_version(item: dict) -> dict:
    try:
        stat = Path(item["path"]).stat()
    except OSError:
        raise HTTPException(422, f"材料无法读取：{item.get('name')}")
    return {"mtime_ns": stat.st_mtime_ns, "size": stat.st_size}


def _material_version_matches(item: dict, record: dict, remote: dict) -> bool:
    from .execution_court import _material_reference

    try:
        version = _material_version(item)
    except HTTPException:
        return False
    if record.get("source_key") and record["source_key"] != _material_source_key(item):
        return False
    if any(record.get(k) != v for k, v in version.items()):
        return False
    if record.get("reference") and record["reference"] != _material_reference(remote):
        return False
    reference = _norm(remote.get("wjbh") or remote.get("path"))
    if record.get("object_key") and reference and reference != record["object_key"]:
        return False
    return bool(record.get("reference") or (record.get("object_key") and reference))


def _material_slot(material: dict[str, Any], slots: list[dict[str, Any]]) -> dict[str, Any] | None:
    target_name = MATERIAL_SLOT_NAMES.get(_norm(material.get("category")), "其他材料")
    matches = [slot for slot in slots if _norm(slot.get("clmc")) == target_name]
    return matches[0] if len(matches) == 1 else None


def _civil_attachment_plan(materials: list[dict], records: list[dict], agent_only: bool = False) -> list[tuple]:
    planned = [(item, MATERIAL_SLOT_NAMES.get(_norm(item.get("category")), "其他材料")) for item in materials
               if item.get("selected") and item.get("readable") and not item.get("generated_online")
               and (not agent_only or item.get("category") in AGENT_MATERIALS)]
    names = _material_names(planned, records)
    return [(item, slot, names[id(item)]) for item, slot in planned]


def _slot_files(slot: dict, name: str) -> list[dict]:
    return [file for file in slot.get("wjs") or [] if isinstance(file, dict)
            and _norm(file.get("wjmc") or file.get("name")) == name]


def _civil_attachment_warnings(job: dict, slots: list[dict]) -> list[str]:
    records = job["facts"].get("api_material_records") or []
    warnings = []
    for item, slot, name in _civil_attachment_plan(job["materials"], records):
        files = _slot_files(_material_slot(item, slots) or {}, name)
        prior = [row for row in records if row.get("name") == name and row.get("slot") == slot]
        label = item.get("relative_path") if not item.get("persistent") else item.get("name")
        if len(files) != 1:
            warnings.append(f"「{label or name}」在官网“{slot}”中缺失或重复")
        elif len(prior) != 1 or not _material_version_matches(item, prior[0], files[0]):
            warnings.append(f"「{label or name}」的本地版本或官网附件引用无法核实")
    return warnings


def _retain_certificate_choice(material: dict, previous: dict, choice: dict) -> None:
    """Keep an explicit local assignment only for the same scanned file."""
    if material.get("category") != "lawyer_certificate" or material.get("persistent"):
        return
    if (not previous or previous.get("category") != material["category"]
            or any(material.get(k) != previous.get(k) for k in ("path", "size_bytes", "mtime_ns"))):
        return
    name = _norm(choice.get("assigned_agent", previous.get("assigned_agent")))
    if name:
        material["assigned_agent"] = name[:100]
    else:
        material.pop("assigned_agent", None)


def _certificate_owner(item: dict, names: dict) -> str:
    # The library's binding and explicit filenames take precedence over a UI
    # assignment. Only a generic scan with one possible owner needs no choice.
    if item.get("agent_name") or item.get("persistent"):
        return _identity_key(item.get("agent_name"))
    stem = _identity_key(Path(str(item.get("name") or "")).stem)
    matches = [key for key in names if key in stem]
    if len(matches) == 1:
        return matches[0]
    if len(names) == 1 and re.fullmatch(r"[\d年._()\-]*(?:律师)?执业证(?:书|复印件|扫描件|照片)?[\d年._()\-]*", stem):
        return next(iter(names))
    return _identity_key(item.get("assigned_agent"))


def _select_library_certificates(materials: list[dict], names) -> None:
    # A readable local licence for this attorney already covers the slot.
    # Keep an explicit request for both copies, but never add the second one by default.
    known = {_identity_key(name): name for name in names if _norm(name)}
    local = {_certificate_owner(m, known) for m in materials
             if m.get("category") == "lawyer_certificate" and m.get("selected") and m.get("readable")
             and not m.get("persistent")}
    for cert in materials:
        if cert.get("persistent") and cert.get("category") == "lawyer_certificate":
            key = _identity_key(cert.get("agent_name"))
            cert["selected"] = bool(key in known and cert.get("readable") and not cert.get("excluded_by_user")
                                    and (key not in local or cert.get("included_by_user")))


def _package_notices(materials: list[dict], facts: dict) -> list[str]:
    # Existing drafts are read-only here. Surface questionable attachments
    # without removing an uploaded file or changing any saved selections.
    names = {_identity_key(a["name"]): a["name"] for a in _dedupe_agents(facts.get("agents") or [facts.get("agent")])}
    local, library, notices = set(), set(), []
    for item in materials:
        if not item.get("selected") or not item.get("readable"):
            continue
        if _internal_approval(item.get("name") or ""):
            notices.append(f"已选内部审批材料「{item['name']}」，请核对是否需要随案上传")
        if item.get("category") == "lawyer_certificate":
            (library if item.get("persistent") else local).add(_certificate_owner(item, names))
    for key in sorted(local & library & names.keys()):
        notices.append(f"{names[key]} 的执业证同时选中了材料文件夹和默认库中的文件，请核对是否重复")
    return notices


def _validate_agent_certificates(facts: dict, materials: list[dict], *, require_all: bool = True) -> None:
    names = {_identity_key(a["name"]): a["name"] for a in _dedupe_agents(facts.get("agents") or [facts.get("agent")])}
    covered = set()
    for item in materials:
        if item.get("category") != "lawyer_certificate" or not item.get("selected") or not item.get("readable"):
            continue
        owner = _certificate_owner(item, names)
        if owner not in names:
            raise HTTPException(422, f"请核对律师执业证对应的代理人：{item.get('name')}")
        covered.add(owner)
    missing = [name for key, name in names.items() if key not in covered]
    if require_all and missing:
        raise HTTPException(422, "请补充或指定以下律师的执业证：" + "、".join(missing))


def _generate_service_online(materials: list[dict]) -> bool:
    # Legacy jobs may predate the online row. Never replace a local document.
    choices = [item for item in materials if item.get("generated_online")]
    if any(item.get("category") == "service_address" for item in materials):
        return False
    return not choices or any(item.get("selected") for item in choices)


def _service_address_slot(slots: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the actual official upload slot, never an account-level flag."""
    return next((slot for slot in slots if "送达地址确认书" in _norm(slot.get("clmc"))), None)


def _service_address_is_attached(slots: list[dict[str, Any]]) -> bool:
    slot = _service_address_slot(slots)
    return bool(slot and isinstance(slot.get("wjs"), list) and slot.get("wjs"))


def _service_address_signature(signatures: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Prefer the previously designated signature. Otherwise require one distinct saved choice."""
    available = {_norm(item.get("osspath")): item for item in signatures if _norm(item.get("osspath"))}
    designated = next((item for item in available.values()
                       if _norm(item.get("version")) == SERVICE_ADDRESS_SIGNATURE_VERSION
                       and _norm(item.get("qssj")) == SERVICE_ADDRESS_SIGNATURE_TIME), None)
    return designated or (next(iter(available.values())) if len(available) == 1 else None)

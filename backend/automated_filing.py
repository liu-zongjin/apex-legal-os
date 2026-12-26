"""Assemble the local filing workbench and prepare reviewed civil and execution drafts."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable

import httpx  # Keep the shared client accessible to integrations replacing the court transport.
from fastapi import HTTPException, Request

from .court_online_service import (
    _active_account_id, automated_filing_api_call, automated_filing_upload_file, filing_account_scope,
)

# Execution filing and the task workspace also import the shared helpers here.
from .cause_catalog import _cause_from_document_roles
from .filing_values import _identity_key, _json, _loads, _norm, _now
from .filing_causes import (
    OFFICIAL_CAUSE_GROUP_CIVIL_FIRST_INSTANCE, _all_cause_candidates, _case_terms,
    _cause_dict_fresh, _normalise_cause, _normalise_court_name, _role_label,
    _store_cause_dict, _verified_cause_candidates,
)
from .filing_documents import (
    AI_DOCUMENT_MAX_CHARS, AI_EXTRACTION_TIMEOUT_SECONDS, AI_MAX_SOURCE_DOCUMENTS,
    AI_OCR_TIMEOUT_SECONDS, AI_PARSE_TIMEOUT_SECONDS, _ai_prompt, _ai_source_materials,
    _application_cause_from_text, _civil_case_name, _classify, _classify_execution_document,
    _extract_facts, _extract_full_facts_reason, _generate_case_short_title, _internal_approval,
    _local_ocr_text, _model_json, _read_text,
)
from .filing_parties import (
    ID_CARD_CODE, LEGAL_ENTITY_CODE, NATURAL_PERSON_CODE, PARTY_ROLE_CODES, PARTY_ROLE_LABELS,
    UNIFIED_CREDIT_CODE, _authority_agent_names, _birth_and_age_from_id_number,
    _complete_proven_ocr_matches, _dedupe_agents, _dedupe_parties, _effective_official_parties,
    _gender_from_id_number, _identity_conflict, _infer_represented_parties, _match_official_party,
    _official_autofill_covers_local_parties, _official_placeholder, _party_document_number,
    _party_name, _party_review_issues, _party_write_plan, _represented_numbers,
    _same_named_or_proven_ocr_variant,
)
from .filing_materials import (
    AGENT_MATERIALS, MATERIAL_SLOT_NAMES, _civil_attachment_plan, _civil_attachment_warnings,
    _generate_service_online, _material_names, _material_slot, _material_source_key,
    _material_version, _material_version_matches, _package_notices, _retain_certificate_choice,
    _select_library_certificates, _service_address_is_attached, _service_address_signature,
    _service_address_slot, _slot_files, _validate_agent_certificates,
)
from .filing_readback import (
    _IncompleteAgentSnapshot, _agent_principal_id, _agent_snapshots, _existing_agent_payload,
    _register_material_with_readback, _write_agent_with_readback,
)
from .filing_profiles import (
    _agent_mobile, _agent_with_profile, _default_agent_phones, _execution_agent_address_default,
    _execution_default_service_contact, _execution_payment_phone_default, _filing_phone_presets,
    _filing_phones, _first_phone, _merge_party, _opponent_profile, _party_from_library,
    _primary_agent, _saved_agent_phone,
)
from .filing_payloads import (
    CIVIL_CASE_CATEGORY, CIVIL_CAUSE_TREE_GROUP, FILING_API_PATH, _CLAIM_AMOUNT_ERROR,
    _agent_bindings, _agent_payload, _agent_write_plan, _civil_agent_matches, _civil_document_option,
    _civil_identity_issue, _court_records, _draft_id_from_create_result, _filing_agent_warnings,
    _filing_basic_warnings, _filing_detail_sections, _filing_party_warnings, _missing_official_required_fields,
    _official_agent_matches, _official_claim_amount, _official_filing_applicant, _party_payload,
    _postal_address, _saved_postal_addresses, _service_address_choice, _service_address_inputs,
    _service_address_payload,
)
from .filing_jobs import (
    COURT_UI_FLOW, INTERRUPTED_API_STAGES, MATERIAL_DESTINATIONS, _changed_civil_stages,
    _clear_changed_execution_document_issues, _complete_agent_sync, _ensure_schema, _event,
    _execution_revision, _invalidate_civil_steps, _job_dict, _latest_api_events, _with_library_certificates,
    _workbuddy_job, register_filing_job_routes, register_filing_progress_routes,
)
from .filing_court_routes import register_filing_court_routes
from .filing_reference_routes import register_filing_reference_routes


logger = logging.getLogger(__name__)


MAX_FILES = 500
MAX_FILE_BYTES = 50 * 1024 * 1024
ALLOWED_SUFFIXES = {".pdf", ".doc", ".docx", ".jpg", ".jpeg", ".png"}


def _redact_pii(value: Any) -> str:
    """Strip identity numbers and mobile numbers before surfacing a court error."""
    text = str(value or "")
    text = re.sub(r"\d{17}[\dXx]", "[SN]", text)
    text = re.sub(r"[0-9A-Z]{18}", "[SN]", text)
    text = re.sub(r"1[3-9]\d{9}", "[MOBILE]", text)
    return text


async def refresh_official_cause_dict(get_db: Callable[[], Any]) -> dict[str, Any]:
    """Refresh the local official cause dictionary from the court's own listing.

    ``/yzw-zxfw-lafw/api/v3/ysla/ay/pz`` returns a grouped national cause
    taxonomy whose ``value`` is the exact ``laayMz`` code the drafting API
    accepts.  It runs only on demand and never blocks the main filing flow: any
    failure is reported, and the previously cached dictionary (if any) stays in
    place so an unseen cause can still resolve from a past refresh.
    """
    try:
        payload = await automated_filing_api_call("GET", "/yzw-zxfw-lafw/api/v3/ysla/ay/pz")
    except Exception as exc:
        return {"ok": False, "error": str(exc), "count": 0}
    if not isinstance(payload, dict):
        return {"ok": False, "error": "官网未返回案由字典", "count": 0}
    with get_db() as conn:
        count = _store_cause_dict(conn, payload.get("data") or payload)
    return {"ok": True, "count": count, "stored_at": _now()}


async def _ensure_cause_dict(get_db: Callable[[], Any]) -> None:
    """Preload the official cause dictionary once if it is empty or stale.

    Best-effort and never blocks the filing flow: an empty or stale cache is
    refreshed in the background while the job continues to the verified
    read-back records and, only if those miss, to the manual fallback.
    """
    try:
        with get_db() as conn:
            if _cause_dict_fresh(conn):
                return
        result = await refresh_official_cause_dict(get_db)
        if result.get("ok"):
            return
    except Exception:
        return


_PLEADING_FIELDS = {
    "court_name": "受诉法院", "cause": "案由", "claim_amount": "标的额",
    "lawsuit_request": "诉讼请求", "facts_reason": "事实与理由", "case_name": "案件名称",
}


def _merge_pleading(facts: dict, extracted: dict, previous: dict, materials: list[dict],
                    issues: list[str]) -> dict:
    """Refresh unedited fields when a single, readable pleading is replaced."""
    versions = sorted([_material_source_key(m), m.get("size_bytes"), m.get("mtime_ns")]
                      for m in materials if m.get("category") == "complaint"
                      and m.get("selected") and m.get("readable") and m.get("path"))
    old_versions = previous.get("pleading_versions") or []
    changed = bool(old_versions) and versions != old_versions
    old = previous.get("automatic_values") or {}
    automatic, differences = {}, {}
    readable = len(versions) == 1 and not issues

    def normalized(key, value):
        if key == "claim_amount":
            return _official_claim_amount(value) or _identity_key(value)
        return _identity_key(value)

    for key, label in _PLEADING_FIELDS.items():
        current, incoming = _norm(facts.get(key)), _norm(extracted.get(key))
        untouched = key in old and normalized(key, old[key]) == normalized(key, current)
        if incoming and (not current or (untouched and changed and readable)):
            facts[key] = automatic[key] = incoming
            continue
        if untouched:
            automatic[key] = old[key]
        if not current or incoming and normalized(key, current) == normalized(key, incoming):
            continue
        # A generated title and a model's summary can vary between reads of
        # the same document. Keep the reviewed text without a routine pause.
        if key in ("facts_reason", "case_name") and not changed:
            continue
        if not incoming and not (changed and (untouched or key in ("lawsuit_request", "claim_amount"))):
            continue
        if incoming and not changed and untouched and key == "lawsuit_request":
            continue
        differences[key] = {"label": label, "suggested": incoming}
        issues.append(f"已保留原{label}，请核对与本次文书的差异" if incoming else f"新文书未能核实原{label}，请核对")
    return {"pleading_versions": versions, "automatic_values": automatic, "differences": differences}


def _require_opponent_phones(conn, facts, confirmed, *, execution=False):
    """Consent belongs to this write request and its checked revision, never to AI facts."""
    if confirmed is True:
        return
    details = facts if execution else facts.get("party_details") or {}
    roles = ("respondents",) if execution else ("defendants", "third_parties")
    def phone(value):
        return _identity_key(value).replace("-", "")
    reserved = {phone(a.get("mobile")) for a in (facts.get("agents") or [facts.get("agent")]) if isinstance(a, dict)}
    reserved.update(phone(r["mobile"]) for r in _filing_phone_presets(conn))
    for role in roles:
        for party in details.get(role) or []:
            party = party if isinstance(party, dict) else {}
            numbers = {phone(party.get("mobile"))}
            if party.get("identity_type") == "legal_entity":
                numbers.add(phone((party.get("legal_representative") or {}).get("mobile")))
            numbers.discard("")
            if not numbers or numbers & reserved:
                raise HTTPException(422, "请先核对对方当事人电话，勾选确认后再写入一张网草稿。")


def _filing_folder_files(folder_path: str, selected_folders: Any = None) -> tuple[Path, list[Path]]:
    root = Path(folder_path).expanduser().resolve()
    if not root.is_dir():
        raise HTTPException(status_code=422, detail="请选择可读取的“网上立案”文件夹")
    folders = [root]
    if selected_folders is not None:
        if not isinstance(selected_folders, list) or not selected_folders or not all(isinstance(p, str) and p for p in selected_folders):
            raise HTTPException(status_code=422, detail="请选择至少一个案件子文件夹")
        folders = []
        for value in selected_folders:
            candidate = Path(value).expanduser().resolve()
            if root not in candidate.parents or not candidate.is_dir():
                raise HTTPException(status_code=422, detail="所选文件夹必须是案件文件夹内可读取的子文件夹")
            if candidate not in folders:
                folders.append(candidate)
    def unreadable(error):
        location = Path(error.filename or root)
        raise HTTPException(422, f"无法完整读取目录「{location.name}」，请检查访问权限后重新扫描。") from error

    files = set()
    for folder in folders:
        # Path.rglob can silently skip unreadable subdirectories. Never report a partial scan as complete.
        for directory, children, names in os.walk(folder, onerror=unreadable):
            children[:] = [name for name in children if not name.startswith(".")]
            for name in names:
                if name.startswith("."):
                    continue
                path = Path(directory) / name
                resolved = path.resolve()
                if folder in resolved.parents and path.is_file():
                    files.add(resolved)
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=422, detail=f"文件夹文件超过 {MAX_FILES} 份，请先整理后扫描")
    return root, sorted(files, key=lambda item: str(item).lower())


def _scan_folder(folder_path: str, selected_folders: Any = None) -> tuple[Path, list[dict[str, Any]], dict[str, Any], list[str]]:
    root, files = _filing_folder_files(folder_path, selected_folders)
    materials: list[dict[str, Any]] = []
    warnings: list[str] = []
    complaint_text = ""
    for path in files:
        suffix = path.suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            warnings.append(f"未纳入提交包的文件类型：{path.name}")
            continue
        stat = path.stat()
        size = stat.st_size
        category = _classify(path.name)
        label, destination = MATERIAL_DESTINATIONS[category]
        material = {"name": path.name, "path": str(path), "relative_path": str(path.relative_to(root)), "category": category,
                    "label": label, "destination": destination, "size_bytes": size, "mtime_ns": stat.st_mtime_ns,
                    "readable": size > 0 and size <= MAX_FILE_BYTES,
                    "selected": size > 0 and size <= MAX_FILE_BYTES and not _internal_approval(path.name)}
        if _internal_approval(path.name):
            material.update(label="内部审批表", destination="内部材料 · 默认不上传")
        materials.append(material)
        if size == 0:
            warnings.append(f"空文件：{path.name}")
        elif size > MAX_FILE_BYTES:
            warnings.append(f"超过 50MB：{path.name}")
        if category == "complaint" and not complaint_text:
            complaint_text = _read_text(path)
    facts = _extract_facts(complaint_text)
    # 申请类案件（如确认仲裁协议效力）的核心文书是《申请书》而非《民事
    # 起诉状》。识别出案由后，把核心文书展示标签同步切换，避免列表里出现
    # “民事起诉状=申请书.pdf”的错位。官网“立案信息·起诉状”栏位保持不变。
    terms = _case_terms(facts.get("cause"))
    for material in materials:
        if material.get("category") == "complaint":
            material["label"] = terms["document_label"]
    if not complaint_text and any(item["category"] == "complaint" for item in materials):
        warnings.append(f"未能从{'申请书' if terms['case_kind'] == 'application' else '起诉状'}提取文字；请在确认页补充或核对立案信息")
    for category in ("complaint", "evidence_index", "evidence", "identity"):
        if not any(item["category"] == category and item["selected"] for item in materials):
            warnings.append(f"未识别到{terms['document_label'] if category == 'complaint' else MATERIAL_DESTINATIONS[category][0]}")
    if not any(item["category"] == "service_address" and item["selected"] for item in materials):
        label, destination = MATERIAL_DESTINATIONS["service_address_online"]
        materials.append({"name": label, "path": "", "relative_path": "官网在线生成", "category": "service_address_online",
                          "label": label, "destination": destination, "size_bytes": 0, "readable": True, "selected": True,
                          "generated_online": True})
    return root, materials, facts, list(dict.fromkeys(warnings))


def _filing_tree_nodes(nodes: Any):
    if isinstance(nodes, list):
        for node in nodes:
            if isinstance(node, dict):
                yield node
                yield from _filing_tree_nodes(node.get("children"))


async def _official_civil_cause(cause: str) -> tuple[str, str]:
    result = await automated_filing_api_call(
        "GET", "/yzw-zxfw-lafw/api/v1/ay/tree/batch", {"lbs": CIVIL_CAUSE_TREE_GROUP},
    )
    data = result.get("data", result) if isinstance(result, dict) else {}
    roots = data.get(CIVIL_CAUSE_TREE_GROUP) if isinstance(data, dict) else None
    if not isinstance(roots, list) or not roots:
        raise HTTPException(status_code=502, detail="一张网未返回民事案由目录，请稍后重试")
    requested = _normalise_cause(cause)
    matches = {}
    for node in _filing_tree_nodes(roots):
        label = _norm(node.get("name"))
        code = _norm(node.get("id"))
        if (_normalise_cause(label) == requested and re.fullmatch(r"[0-9A-Za-z_-]+", code)
                and _norm(node.get("disabled")).lower() not in {"1", "true"}):
            matches[code] = label
    if len(matches) != 1:
        detail = "存在同名选项" if matches else "未查询到该案由"
        raise HTTPException(status_code=422, detail=f"一张网民事案由目录中「{requested}」{detail}，请核对案由全称后继续")
    code, label = next(iter(matches.items()))
    return label, code


async def _official_filing_court(court_name: str) -> dict[str, str]:
    tree = await automated_filing_api_call("GET", f"{FILING_API_PATH}/pz/court/tree/all")
    if not isinstance(tree, list) or not tree:
        raise HTTPException(status_code=502, detail="一张网未返回受诉法院目录，请稍后重试")
    exact, abbreviated = set(), set()
    requested = _normalise_court_name(court_name)
    for node in _filing_tree_nodes(tree):
        label = _norm(node.get("text"))
        code = _norm(node.get("value"))
        if not re.fullmatch(r"[0-9A-Za-z_-]+", code):
            continue
        if label == court_name:
            exact.add(code)
        elif requested and _normalise_court_name(label) == requested:
            abbreviated.add(code)
    matches = exact or abbreviated
    if len(matches) != 1:
        detail = "匹配到多家法院" if matches else "未找到该法院"
        raise HTTPException(status_code=422, detail=f"一张网受诉法院目录中「{court_name}」{detail}，请核对法院全称后继续")
    court_id = next(iter(matches))
    court, case_types = await asyncio.gather(
        automated_filing_api_call("GET", f"{FILING_API_PATH}/pz/fyinfo/{court_id}"),
        automated_filing_api_call("GET", f"{FILING_API_PATH}/pz/fy/ajlx/{court_id}/{CIVIL_CASE_CATEGORY}"),
    )
    if (not isinstance(court, dict) or _norm(court.get("id")) != court_id
            or _normalise_court_name(court.get("fyMc")) != requested or not _norm(court.get("sfId"))):
        raise HTTPException(status_code=502, detail=f"一张网未返回「{court_name}」的完整法院资料，请稍后重试")
    if not isinstance(case_types, list):
        raise HTTPException(status_code=502, detail=f"一张网未返回「{court_name}」的可选案件类型，请稍后重试")
    if not any(isinstance(item, dict) and _norm(item.get("value")) == OFFICIAL_CAUSE_GROUP_CIVIL_FIRST_INSTANCE
               for item in case_types):
        raise HTTPException(status_code=422, detail=f"一张网未为「{court_name}」开放民事一审网上立案，请核对法院和案件类型")
    return {"fyid": court_id, "sfid": _norm(court["sfId"]), "citymc": _norm(court.get("cs"))}


def register_automated_filing_routes(
    app: Any,
    get_db: Callable[[], Any],
    *,
    parse_file: Callable[[Path], dict[str, Any]] | None = None,
    call_ai: Callable[[str, list[dict[str, str]]], Any] | None = None,
) -> None:
    _ensure_schema(get_db)
    running_api_jobs: set[int] = set()
    execution_recognition: dict[int, dict[str, Any] | None] = {}
    cause_dict_refreshing: bool = False

    register_filing_job_routes(
        app, get_db, running_api_jobs=running_api_jobs, execution_recognition=execution_recognition, call_ai=call_ai,
    )
    register_filing_reference_routes(app, get_db, phone_presets=lambda conn: _filing_phone_presets(conn))

    @app.get("/api/automated-filing/cause-dict")
    def cause_dict():
        """Return the cached official cause dictionary plus its freshness."""
        with get_db() as conn:
            refreshed = _cause_dict_fresh(conn)
            items = _all_cause_candidates(conn)
        return {"ok": True, "refreshed": refreshed, "count": len(items),
                "items": items, "note": "以下为官网案由目录缓存，含精确案由代码；非法院页面字段映射。"}

    @app.post("/api/automated-filing/cause-dict/refresh")
    async def cause_dict_refresh():
        """Read the court's own cause listing and cache it. Never submits anything."""
        result = await refresh_official_cause_dict(get_db)
        return result

    @app.post("/api/automated-filing/execution-preview")
    async def execution_preview(request: Request):
        """只读取本机材料，不创建任务或向法院发送数据。"""
        from .execution_filing import preview_folder
        body = await request.json()
        folder = _norm(body.get("folder_path"))
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, preview_folder, folder)

    @app.post("/api/automated-filing/scan")
    async def scan(request: Request):
        nonlocal cause_dict_refreshing
        body = await request.json()
        if body.get("filing_kind") == "execution":
            from .execution_filing import execution_document_selection, scan_execution
            _, vision = await execution_document_selection()
            return await asyncio.get_running_loop().run_in_executor(
                None, lambda: scan_execution(get_db, body, allow_local_ocr=not vision),
            )
        if body.get("filing_kind") not in (None, "", "civil"):
            raise HTTPException(status_code=422, detail="未知立案类型")
        selected_folders = body.get("selected_folders")
        root, materials, _local_facts, warnings = _scan_folder(_norm(body.get("folder_path")), selected_folders)
        scope_paths = sorted(set(str(Path(p).expanduser().resolve()) for p in selected_folders)) if selected_folders is not None else None
        task_key = str(root) if scope_paths is None else "scoped:" + _json([str(root), scope_paths])
        # Folder scanning is only an inventory step. Preserve previously
        # reviewed facts for the same task; a retry must not erase them.
        facts: dict[str, Any] = {}
        with get_db() as conn:
            # Expose the official cause dictionary from the first scan so the
            # review panel's cause dropdown is usable before AI extraction runs.
            facts["court_cause_candidates"] = _verified_cause_candidates(conn)
            materials = _with_library_certificates(conn, materials)
        stamp = _now()
        with get_db() as conn:
            existing = conn.execute("SELECT * FROM automated_filing_jobs WHERE real_path=?", (task_key,)).fetchone()
            if existing:
                existing_facts = _loads(existing["facts_json"], {})
                if int(existing["id"]) in running_api_jobs or _norm(existing["status"]) in INTERRUPTED_API_STAGES:
                    raise HTTPException(status_code=409, detail="官网执行进行中，请等待当前步骤结束后再操作")
                if existing_facts.get("api_draft_id"):
                    raise HTTPException(
                        status_code=409,
                        detail="该文件夹已创建一张网官网草稿。为避免覆盖已写入的信息，当前不允许重新扫描；请继续查看 API 执行状态。",
                    )
                job_id = int(existing["id"])
                if body.get("job_id") == job_id and body.get("expected_revision") and body["expected_revision"] != _execution_revision(existing):
                    raise HTTPException(409, "任务已在其他窗口发生更改，请刷新后重试")
                candidates = facts.get("court_cause_candidates", [])
                facts = existing_facts if isinstance(existing_facts, dict) else {}
                facts["court_cause_candidates"] = candidates
                if body.get("job_id") == job_id and isinstance(body.get("facts"), dict):
                    facts.update({key: value for key, value in body["facts"].items()
                                  if isinstance(key, str) and not key.startswith("api_")})
                if selected_folders is None:
                    facts.pop("filing_selected_folders", None)
                else:
                    facts["filing_selected_folders"] = scope_paths
                old_materials = _loads(existing["materials_json"], [])
                previous = {item.get("path"): item for item in old_materials if isinstance(item, dict)}
                choices = {item.get("path"): item for item in body.get("materials") or []
                           if body.get("job_id") == job_id and isinstance(item, dict)}
                for item in materials:
                    old = previous.get(item.get("path"), {})
                    choice = choices.get(item.get("path"), {})
                    item["selected"] = bool(choice.get("selected", old.get("selected", item.get("selected"))))
                    if item.get("persistent"):
                        for key in ("excluded_by_user", "included_by_user"):
                            item[key] = bool(choice.get(key, old.get(key)))
                    _retain_certificate_choice(item, old, choice)
                ai = _loads(existing["ai_json"], {})
                provenance = {k: ai[k] for k in ("pleading_versions", "automatic_values") if k in ai}
                updated = conn.execute("UPDATE automated_filing_jobs SET folder_path=?,folder_name=?,status='review_ready',facts_json=?,materials_json=?,warnings_json=?,ai_json=?,confirmed_at='',updated_at=? WHERE id=? AND facts_json IS ? AND materials_json IS ? AND ai_json IS ? AND status IS ?",
                                       (str(root), root.name, _json(facts), _json(materials), _json(warnings), _json(provenance), stamp, job_id,
                                        existing["facts_json"], existing["materials_json"], existing["ai_json"], existing["status"]))
                if updated.rowcount != 1:
                    raise HTTPException(status_code=409, detail="扫描期间任务已更改，已保留现有资料；请重新操作")
            else:
                if selected_folders is not None:
                    facts["filing_selected_folders"] = scope_paths
                cursor = conn.execute("INSERT INTO automated_filing_jobs(folder_path,real_path,folder_name,status,facts_json,materials_json,warnings_json,created_at,updated_at) VALUES(?,?,?,'review_ready',?,?,?,?,?)",
                                      (str(root), task_key, root.name, _json(facts), _json(materials), _json(warnings), stamp, stamp))
                job_id = int(cursor.lastrowid)
            _event(conn, job_id, "scan", "已扫描立案文件夹并生成材料映射", {"file_count": len(materials), "warning_count": len(warnings)})
            conn.commit()
            result = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        # Preload the official cause dictionary without blocking the task.  A
        # fresh copy lets a cause with no prior read-back resolve automatically
        # instead of stopping at the manual-selection step.  Bounded by a short
        # wait so an unreachable court never delays the scanned job.
        if not cause_dict_refreshing:
            cause_dict_refreshing = True
            try:
                with get_db() as conn:
                    need_refresh = not _cause_dict_fresh(conn)
                if need_refresh:
                    await asyncio.wait_for(_ensure_cause_dict(get_db), timeout=10)
            except Exception:
                pass
            finally:
                cause_dict_refreshing = False
        return result

    @app.post("/api/automated-filing/jobs/{job_id}/reclassify-materials")
    async def reclassify_materials(job_id: int, request: Request = None):
        """Refresh only local material classification; never changes the official draft."""
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        if _workbuddy_job(job):
            raise HTTPException(409, "请在 AI 任务中心重新选择本次立案材料。")
        if job["facts"].get("filing_kind") == "execution":
            from .execution_filing import execution_document_selection, scan_execution
            body = await request.json() if request is not None else {}
            scan_body = {
                "folder_path": job["folder_path"], "selected_folders": job["facts"].get("filing_selected_folders"),
                "job_id": job_id, "expected_revision": body.get("expected_revision", job["revision"]),
            }
            _, vision = await execution_document_selection()
            return await asyncio.get_running_loop().run_in_executor(
                None, lambda: scan_execution(get_db, scan_body, allow_local_ocr=not vision),
            )
        body = await request.json() if request is not None and await request.body() else {}
        if job_id in running_api_jobs or (body.get("expected_revision") and body["expected_revision"] != job["revision"]):
            raise HTTPException(409, "任务正在写入或已变更，请刷新后重试")
        root, fresh_materials, _, warnings = _scan_folder(job["folder_path"], job["facts"].get("filing_selected_folders"))
        old_by_path = {str(item.get("path")): item for item in job["materials"] if isinstance(item, dict)}
        for item in fresh_materials:
            old = old_by_path.get(str(item.get("path")))
            if old:
                item["selected"] = bool(old.get("selected", item["selected"]))
                _retain_certificate_choice(item, old, {})
        with get_db() as conn:
            fresh_materials = _with_library_certificates(conn, fresh_materials + [item for item in job["materials"] if item.get("persistent")])
            if job["facts"].get("api_draft_id"):
                _invalidate_civil_steps(conn, job_id, _changed_civil_stages({}, {}, job["materials"], fresh_materials))
            conn.execute("UPDATE automated_filing_jobs SET materials_json=?,warnings_json=?,updated_at=? WHERE id=?",
                         (_json(fresh_materials), _json(warnings), _now(), job_id))
            _event(conn, job_id, "reclassify_materials", "已刷新本地材料分类；官网草稿未被改动", {"file_count": len(fresh_materials)})
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.post("/api/automated-filing/jobs/{job_id}/ai-extract")
    async def ai_extract(job_id: int, request: Request = None):
        body = await request.json() if request is not None and await request.body() else {}
        payment_only = isinstance(body, dict) and body.get("execution_payment_only") is True
        if not payment_only and (not parse_file or not call_ai):
            raise HTTPException(status_code=503, detail="当前未配置 Stella AI 识别能力")
        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            job = _job_dict(conn, row)
            if _workbuddy_job(job):
                raise HTTPException(409, "请在 AI 任务中心重新识别，或直接在表单中核对。")
            if payment_only and (job["facts"].get("filing_kind") != "execution" or body.get("expected_revision") != job.get("revision")):
                raise HTTPException(409, "申请执行任务已变化，请刷新后重新识别收款账户")
            if job_id in running_api_jobs:
                raise HTTPException(409, "官网写入进行中，请等待结束后再识别")
            if job["facts"].get("api_draft_id") or job["status"] == "confirmed" or str(job["status"]).startswith("api_"):
                raise HTTPException(status_code=409, detail="任务已确认或已进入官网执行，不能覆盖已确认信息")
            baseline = (row["facts_json"], row["materials_json"], row["ai_json"], row["status"])
        if job["facts"].get("filing_kind") == "execution":
            from .execution_filing import EXECUTION_SCALAR_FIELDS, extract_execution_job, recognize_execution_payment
            if job_id in execution_recognition:
                raise HTTPException(409, "正在识别本案材料，请等待识别结束")
            if payment_only:
                execution_recognition[job_id] = None
                try:
                    return await recognize_execution_payment(get_db, job, baseline, call_ai)
                finally:
                    execution_recognition.pop(job_id, None)

            preview_fields = {key for key in EXECUTION_SCALAR_FIELDS if not _norm(job["facts"].get(key))}
            preview_revision = job["revision"]

            def report(stage: str, completed: int, total: int, *, preview: dict[str, Any] | None = None):
                values = execution_recognition.get(job_id, {}).get("preview", {})
                if preview is not None:
                    values = {key: value for key, value in preview.items() if key in preview_fields
                              and isinstance(value, str) and value.strip() and len(value) <= AI_DOCUMENT_MAX_CHARS}
                execution_recognition[job_id] = {"stage": stage, "completed": completed, "total": total,
                                                 "preview_revision": preview_revision, "preview": values}

            report("materials", 0, 0)
            try:
                return await extract_execution_job(get_db, job, baseline, parse_file, call_ai, progress=report)
            finally:
                execution_recognition.pop(job_id, None)
        scoped = job["facts"].get("filing_selected_folders") is not None
        from .execution_filing import _execution_page_text, _execution_source_profile, execution_document_selection
        from .file_vision import VISUAL_SUFFIXES, read_visual_pages

        model, vision = await execution_document_selection()
        visual_budget = 32
        # Read the current authorization before opening a certificate cached by a previous scan.
        recognition_materials = [item for item in job["materials"] if not item.get("persistent")]
        source_materials = _ai_source_materials(recognition_materials)
        eligible = [item for item in recognition_materials if item.get("category") in {
            "complaint", "authority", "identity", "agent_identity", "lawyer_certificate", "law_firm_letter"
        } and item.get("path") and item.get("readable") and item.get("selected", not item.get("persistent"))]
        selected_paths = {str(item.get("path")) for item in source_materials}
        source_issues = [f"材料超过识别数量上限，未读取：{item.get('name', '')}"
                         for item in eligible if str(item.get("path")) not in selected_paths]
        blocking_issues = [f"请核对未读取的核心材料：{item.get('name', '')}" for item in eligible
                           if item["category"] in {"authority", "complaint"} and str(item["path"]) not in selected_paths]
        ocr_slots = asyncio.Semaphore(4)

        async def run_local_ocr(path: Path, pages: list[int] | None = None) -> str:
            async with ocr_slots:
                loop = asyncio.get_running_loop()
                if pages is None:
                    return await loop.run_in_executor(None, _local_ocr_text, path)
                return await loop.run_in_executor(None, _local_ocr_text, path, pages)

        async def read_source(item: dict[str, Any]) -> dict[str, Any]:
            nonlocal visual_budget
            path = Path(str(item["path"]))
            name = str(item["name"])
            if not path.is_file():
                return {"name": name, "warning": f"未能读取材料：{name}"}
            loop = asyncio.get_running_loop()
            native_text = (await loop.run_in_executor(None, _read_text, path)).strip()
            parsed: dict[str, Any] = {}
            try:
                parsed = await asyncio.wait_for(
                    asyncio.get_running_loop().run_in_executor(None, parse_file, path),
                    timeout=AI_PARSE_TIMEOUT_SECONDS,
                )
                if not isinstance(parsed, dict):
                    parsed = {}
                text = str(parsed.get("content") or "").strip()
            except Exception:
                parsed = {}
                text = ""
                if native_text:
                    source_issues.append(f"{name} 的完整解析未完成，仅使用直接提取的文字，请核对")
            warnings: list[str] = []
            ocr_used = visual_used = False
            page_numbers = [number for number in (parsed.get("ocr_pages") or []) if type(number) is int and number > 0]
            if vision and path.suffix.lower() in VISUAL_SUFFIXES:
                pages = [number - 1 for number in page_numbers]
                try:
                    inspection = await loop.run_in_executor(
                        None, lambda: _execution_source_profile(path, detail_material=item.get("category") in {"identity", "agent_identity"}),
                    )
                    pages = sorted({n - 1 for n in page_numbers} | set(inspection["visual_pages"]))
                    if pages:
                        limit = 32 if item.get("category") == "complaint" else 8
                        selected = pages[:min(limit, visual_budget)]
                        visual_budget -= len(selected)
                        transcriptions = {}
                        if selected:
                            readings = await asyncio.wait_for(read_visual_pages(
                                [{"path": path, "name": name, "visual_pages": selected}], model, call_ai,
                            ), timeout=AI_EXTRACTION_TIMEOUT_SECONDS * len(selected))
                            transcriptions = {page: reading["chunk_text"] for page, reading in zip(selected, readings)
                                              if _norm(reading.get("chunk_text"))}
                        missed = [str(page + 1) for page in pages if page not in transcriptions]
                        if missed:
                            warnings.append(f"{name} 的扫描页未完整识别：" + "、".join(missed))
                        visual_used = bool(transcriptions)
                        text = await loop.run_in_executor(
                            None, lambda: _execution_page_text(path, native_text, transcriptions, replace_visual=True),
                        )
                        native_text = text
                    else:
                        text = native_text or text
                except (OSError, ValueError, RuntimeError, asyncio.TimeoutError, HTTPException) as exc:
                    if isinstance(exc, HTTPException) and exc.status_code == 409:
                        raise
                    text = native_text or text
                    affected = "、".join(str(page + 1) for page in pages)
                    warnings.append(f"{name} 的原页识读未完成，请核对扫描页" + (f"：{affected}" if affected else ""))
            elif parsed.get("needs_ocr") or not (text or native_text):
                try:
                    if path.suffix.lower() == ".pdf" and page_numbers:
                        requested_pages = page_numbers[:32 if item.get("category") == "complaint" else 8]
                        results = await asyncio.wait_for(asyncio.gather(*(
                            run_local_ocr(path, [number]) for number in requested_pages
                        )), timeout=AI_OCR_TIMEOUT_SECONDS)
                        ocr_pages = {number - 1: _norm(value) for number, value in zip(requested_pages, results)}
                        missing_pages = [number for number in page_numbers if not ocr_pages.get(number - 1)]
                        if missing_pages:
                            warnings.append(f"{name} 的扫描页未完整识别：" + "、".join(map(str, missing_pages)))
                        text = await loop.run_in_executor(None, _execution_page_text, path, native_text, ocr_pages)
                        native_text = text or native_text
                        ocr_used = any(ocr_pages.values())
                    else:
                        ocr_text = await asyncio.wait_for(run_local_ocr(path), timeout=AI_OCR_TIMEOUT_SECONDS)
                        ocr_used = bool(_norm(ocr_text))
                        text = _norm(ocr_text) or native_text
                        if parsed.get("needs_ocr") and not ocr_used:
                            warnings.append(f"{name} 的扫描页未能完成本机 OCR")
                except (asyncio.TimeoutError, OSError, ValueError, RuntimeError):
                    text = native_text
                    warnings.append(f"{name} 的本机 OCR 未完成")
            elif not text:
                text = native_text
            if text:
                if len(text) > AI_DOCUMENT_MAX_CHARS:
                    warnings.append(f"{name} 仅前 {AI_DOCUMENT_MAX_CHARS} 字参与 AI 识别，请核对其余内容")
                return {"name": name, "category": item.get("category", ""), "text": text,
                        "native_text": native_text or text, "ocr_used": ocr_used, "visual_used": visual_used, "warnings": warnings}
            return {"name": name, "warnings": warnings, "warning": f"未能从材料提取文字：{name}"}

        parsed_sources = ([await read_source(item) for item in source_materials] if vision else
                          await asyncio.gather(*(read_source(item) for item in source_materials)))
        documents = [item for item in parsed_sources if item.get("text")]
        for source, item in zip(source_materials, parsed_sources):
            messages = list(item.get("warnings") or [])
            if item.get("warning"):
                messages.append(item["warning"])
            source_issues.extend(messages)
            if source["category"] in {"complaint", "authority"}:
                blocking_issues.extend(messages)
        # A stored certificate is relevant only when the authorization itself
        # identifies that lawyer (or the user has explicitly selected it).
        authorized = {re.sub(r"\s+", "", name) for document in documents if document.get("category") == "authority"
                      for name in _authority_agent_names(document.get("native_text") or document.get("text") or "")}
        if authorized:
            _select_library_certificates(job["materials"], authorized)
        matching_certificates = [item for item in job["materials"] if not scoped and item.get("persistent") and item.get("readable")
                                 and item.get("selected")
                                 and item.get("category") == "lawyer_certificate" and item.get("path")
                                 and not item.get("excluded_by_user") and str(item.get("path")) not in selected_paths
                                 and (re.sub(r"\s+", "", _norm(item.get("agent_name"))) in authorized
                                      or (not authorized and item.get("selected")))]
        available = max(0, AI_MAX_SOURCE_DOCUMENTS - len(source_materials))
        for item in matching_certificates[available:]:
            source_issues.append(f"材料超过识别数量上限，未读取：{item.get('name', '')}")
        matched = matching_certificates[:available]
        certificates = ([await read_source(item) for item in matched] if vision else
                        await asyncio.gather(*(read_source(item) for item in matched)))
        for item in certificates:
            source_issues.extend(item.get("warnings") or [])
            if item.get("warning"):
                source_issues.append(item["warning"])
            if item.get("text"):
                documents.append(item)
        if not documents:
            if not source_materials:
                raise HTTPException(status_code=422, detail=(
                    "未能开始 AI 识别：当前文件夹未识别到立案核心文书。请绑定“网上立案”文件夹，"
                    "其中应包含《申请书》（申请确认仲裁协议效力）或《民事起诉状》、授权委托书、"
                    "当事人主体资料（身份证/营业执照）。若当前绑定的是仲裁案卷等过程材料，请改绑"
                    "包含上述文书的“网上立案”子文件夹后重试。"))
            raise HTTPException(status_code=422, detail=(
                "未能从核心文书读取文字，无法进行 AI 识别。请确认《申请书》/《民事起诉状》、授权委托书、"
                "当事人主体资料的扫描件清晰可读；本次已尝试识别："
                + "、".join(str(item.get("name")) for item in source_materials)))
        complaint_document = next((item for item in documents if item.get("category") == "complaint"), None)
        if not complaint_document:
            blocking_issues.append("未读取到起诉状或申请书，请检查文件名和内容")
        complaint_text = (complaint_document.get("native_text") or complaint_document.get("text") or "") if complaint_document else ""
        document_facts = _extract_facts(complaint_text)
        with get_db() as conn:
            cause_candidates = _verified_cause_candidates(conn, _norm(document_facts.get("court_name")))
        try:
            # 立案识别只需小而确定的 JSON，不能复用长篇问答的续写/修复策略。
            result = await asyncio.wait_for(
                call_ai(model, _ai_prompt(documents, cause_candidates)),
                timeout=AI_EXTRACTION_TIMEOUT_SECONDS,
            )
            answer = result[0] if isinstance(result, (tuple, list)) else result
            extracted = _model_json(str(answer or ""))
        except asyncio.TimeoutError as exc:
            raise HTTPException(status_code=504, detail="AI 识别超过 75 秒未完成，已停止本次请求；请重试或检查起诉状、授权委托书和主体资料是否清晰") from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Stella AI 识别失败，请检查当前模型配置后重试") from exc
        useful_scalars = ("court_name", "cause", "lawsuit_request", "claim_amount", "case_name", "facts_reason")
        has_facts = any(_norm(extracted.get(key)) for key in useful_scalars)
        has_people = any(isinstance(item, dict) and _norm(item.get("name")) or isinstance(item, str) and _norm(item)
                         for key in ("plaintiffs", "defendants", "third_parties", "agents")
                         for item in (extracted.get(key) if isinstance(extracted.get(key), list) else []))
        contact = extracted.get("service_contact") if isinstance(extracted.get("service_contact"), dict) else {}
        if not (has_facts or has_people or any(_norm(contact.get(key)) for key in ("mobile", "address"))):
            raise HTTPException(status_code=502, detail="AI 未返回可用的结构化识别结果")
        # A role-qualified cause from the pleading outranks a model's choice of
        # a neighbouring label.  This is deliberately narrow: if the document
        # does not state an unambiguous capacity relationship, keep the AI
        # suggestion for the lawyer to review rather than manufacture a cause.
        role_cause, role_basis = _cause_from_document_roles(complaint_text)
        if role_cause:
            extracted["cause"] = role_cause
            extracted["cause_decision"] = {
                "source": "document_party_capacity",
                "basis": role_basis,
                "confidence": 0.95,
                "needs_review": True,
            }
        elif not _norm(extracted.get("cause")):
            # 申请类（如确认仲裁协议效力）的文书通常不打印“案由”标题，只写
            # “申请人/被申请人”与“请求事项”。文书本身明确时按官网词条固定。
            application_cause = _application_cause_from_text(complaint_text)
            if application_cause:
                extracted["cause"] = application_cause
                extracted["cause_decision"] = {
                    "source": "document_application",
                    "basis": "申请书载明就仲裁协议效力提出申请，官网对应案由为“申请确认仲裁协议效力”",
                    "confidence": 0.92,
                    "needs_review": True,
                }
        # 同名资料库记录只补齐 AI 未识别到的字段；材料中明确识别出的内容
        # 优先，以免把本次立案材料的最新地址、电话或证件号覆盖掉。但名称是
        # 唯一例外：统一社会信用代码/证件号唯一确定一家主体，当库中同名代码
        # 对应的名称与 AI 识别的不一致时，以库中已核实的名称为准，防止 OCR
        # 把“穗”等生僻字误读成“和感”这类低级错误。
        library_parties: dict[str, dict[str, dict[str, Any]]] = {"plaintiffs": {}, "defendants": {}, "third_parties": {}}
        library_by_code: dict[str, dict[str, dict[str, Any]]] = {"plaintiffs": {}, "defendants": {}, "third_parties": {}}

        def _index_library(role: str, party: dict[str, Any]) -> None:
            for lookup, key in ((library_parties[role], _identity_key(party.get("name"))),
                                (library_by_code[role], _identity_key(party.get("document_number")))):
                if key:
                    # Keep an ambiguous key unavailable even when more matching rows follow.
                    lookup[key] = party if key not in lookup else {}

        with get_db() as conn:
            try:
                for row in conn.execute("SELECT id,name,client_type AS party_type,identity_code,document_type,nationality,gender,address,legal_representative,legal_representative_title,legal_representative_document_type,legal_representative_document_number,legal_representative_mobile,phone,COALESCE(filing_profile_json,'{}') AS filing_profile_json FROM case_manager_clients").fetchall():
                    _index_library("plaintiffs", _party_from_library(row, role="plaintiffs"))
                for row in conn.execute("SELECT id,name,opponent_type AS party_type,identity_code,document_type,nationality,gender,address,legal_representative,'' AS legal_representative_title,legal_representative_document_type,legal_representative_document_number,legal_representative_mobile,phone,COALESCE(filing_profile_json,'{}') AS filing_profile_json FROM case_manager_opponents").fetchall():
                    party = _opponent_profile(_party_from_library(row, role="defendants"))
                    _index_library("defendants", party)
                    _index_library("third_parties", party)
            except Exception:
                pass
        name_corrections: list[dict[str, str]] = []
        for role in ("plaintiffs", "defendants", "third_parties"):
            values = extracted.get(role)
            if isinstance(values, list):
                reconciled: list[dict[str, Any]] = []
                for item in values:
                    if not isinstance(item, dict):
                        reconciled.append(item)
                        continue
                    number = _identity_key(item.get("document_number"))
                    by_code = library_by_code[role].get(number)
                    corrected_name = _norm(by_code.get("name")) if by_code else ""
                    ai_name = _norm(item.get("name"))
                    if corrected_name and corrected_name != ai_name:
                        item = dict(item)
                        item["name"] = corrected_name
                        name_corrections.append({"role": role, "from": ai_name, "to": corrected_name})
                    merged = _merge_party(item, by_code or library_parties[role].get(_identity_key(item.get("name"))))
                    if corrected_name:
                        merged["name"] = corrected_name
                    reconciled.append(merged)
                extracted[role] = _dedupe_parties(reconciled)
        # The readable authorization is the source of truth for who may act
        # in this filing.  Default-library certificates can belong to other
        # cases, so they must never expand this list.
        agents = extracted.get("agents") if isinstance(extracted.get("agents"), list) else []
        with get_db() as conn:
            profiles = { _identity_key(row["name"]): {key: _norm(row[key]) for key in ("name", "document_type", "document_number", "practice_number", "law_firm", "mobile")}
                         for row in conn.execute("SELECT name,document_type,document_number,practice_number,law_firm,mobile FROM automated_filing_agent_profiles").fetchall() }
        authority_names = []
        for document in documents:
            if document.get("category") == "authority":
                authority_names.extend(_authority_agent_names(document.get("native_text") or document.get("text") or "", profiles))
        authority_names = list(dict.fromkeys(authority_names))
        if authority_names:
            found = _dedupe_agents(agents)
            agents = []
            for name in authority_names:
                matches = [item for item in found if _identity_key(item["name"]) == _identity_key(name)]
                agents.extend({**item, "name": name} for item in (matches or [{}]))
        if not agents and isinstance(extracted.get("agent"), dict):
            agents = [extracted["agent"]]
        for agent in agents:
            if isinstance(agent, dict):
                agent.pop("represented_numbers", None)
        agent_notes = []
        agents = _dedupe_agents([
            _agent_with_profile(item, profiles.get(_identity_key(item.get("name")), {}), agent_notes)
            for item in agents if isinstance(item, dict) and _norm(item.get("name"))
        ])
        blocking_issues.extend(note for note in agent_notes if "不一致" in note)
        source_issues.extend(agent_notes)
        if agents:
            previous_agents = _dedupe_agents(job["facts"].get("agents") or [job["facts"].get("agent")])
            for index, agent in enumerate(agents):
                old = [a for a in previous_agents if _identity_key(a["name"]) == _identity_key(agent["name"])]
                if len(old) == 1 and not _identity_conflict(old[0], agent):
                    agents[index] = _merge_party(old[0], agent)
                elif old:
                    blocking_issues.append(f"{agent['name']} 的本次证件与原记录冲突，请核对代理人")
            if not authority_names:
                current_names = {_identity_key(item["name"]) for item in agents}
                agents.extend(item for item in previous_agents if _identity_key(item["name"]) not in current_names)
            elif (job["facts"].get("representation_mode") in (None, "", "unknown")
                  and extracted.get("representation_mode") in (None, "", "unknown")):
                extracted["representation_mode"] = "lawyer_agent"
            extracted["agents"] = agents
            extracted["agent"] = agents[0]
        if _norm(extracted.get("cause")):
            extracted["cause"] = _normalise_cause(extracted["cause"])
        facts = dict(job["facts"])
        full_facts_reason = _extract_full_facts_reason(
            complaint_document.get("native_text") or complaint_document.get("text") if complaint_document else ""
        )
        if full_facts_reason:
            extracted["facts_reason"] = full_facts_reason
        provenance = _merge_pleading(facts, extracted, job["ai"], job["materials"], blocking_issues)
        preserved_existing = any(_norm(facts.get(k)) and _norm(extracted.get(k)) and facts[k] != extracted[k]
                                 for k in _PLEADING_FIELDS)
        for key in ("case_type", "hearing_procedure", "representation_mode", "agent", "agents"):
            value = extracted.get(key)
            if value not in (None, "", [], {}):
                if key in {"agent", "agents"} or facts.get(key) in (None, "", [], {}, "unknown"):
                    facts[key] = value
                elif facts[key] != value:
                    preserved_existing = True
        if isinstance(extracted.get("service_contact"), dict):
            service = dict(facts.get("service_contact") or {})
            incoming = extracted["service_contact"]
            has_contact = any(_norm(service.get(k)) for k in ("mobile", "address"))
            same_contact = any(_norm(service.get(k)) and _identity_key(service[k]) == _identity_key(incoming.get(k))
                               for k in ("mobile", "address"))
            conflict = any(_norm(service.get(k)) and _norm(incoming.get(k))
                           and _identity_key(service[k]) != _identity_key(incoming[k]) for k in ("mobile", "address"))
            if not has_contact or (same_contact and not conflict):
                for key in ("mobile", "address", "email"):
                    if _norm(incoming.get(key)) and not _norm(service.get(key)):
                        service[key] = incoming[key]
            facts["service_contact"] = service
        if cause_candidates:
            facts["court_cause_candidates"] = cause_candidates
        if _normalise_cause(extracted.get("cause")) == _normalise_cause(facts.get("cause")):
            if isinstance(extracted.get("cause_decision"), dict):
                facts["cause_decision"] = extracted["cause_decision"]
            elif _normalise_cause(job["facts"].get("cause")) != _normalise_cause(facts.get("cause")):
                facts.pop("cause_decision", None)
        party_details = dict(facts.get("party_details") or {})
        for key in ("plaintiffs", "defendants", "third_parties"):
            value = extracted.get(key)
            if not isinstance(value, list) or not value:
                continue
            previous = _dedupe_parties(party_details.get(key))
            incoming = _dedupe_parties([item if isinstance(item, dict) else {"name": str(item)} for item in value])
            combined: list[dict[str, Any]] = []
            used: set[int] = set()
            for item in incoming:
                number = _party_document_number(item)
                name = re.sub(r"\s+", "", _norm(item.get("name")))
                candidates = [old for old in previous if id(old) not in used]
                matches = [old for old in candidates if number and _party_document_number(old) == number]
                if not matches:
                    matches = [old for old in candidates if name and _identity_key(old.get("name")) == _identity_key(name)
                               and not (number and _party_document_number(old) and number != _party_document_number(old))]
                match = matches[0] if len(matches) == 1 else None
                if match:
                    used.add(id(match))
                    if name and _identity_key(match.get("name")) != _identity_key(name):
                        blocking_issues.append(f"同一证件对应的名称有差异，请核对{match['name']}与{name}")
                old = dict(match or {})
                if old.get("identity_type") == "unknown":
                    old.pop("identity_type")
                combined.append(_merge_party(old, item))
            unmatched = [item for item in previous if id(item) not in used]
            if unmatched and incoming:
                label = _role_label(key, _case_terms(facts.get("cause")))
                blocking_issues.append(f"新文书未能匹配原{label}资料，请核对" + "、".join(p["name"] for p in unmatched))
            combined.extend(unmatched)
            party_details[key] = _dedupe_parties(combined)
            facts[key] = [item["name"] for item in party_details[key]]
        if party_details:
            facts["party_details"] = party_details
        _infer_represented_parties(facts, documents, profiles, blocking_issues)
        materials = list(job["materials"])
        recognized_agent_names = {_identity_key(item.get("name")) for item in extracted.get("agents") or [] if isinstance(item, dict)}
        if authority_names or recognized_agent_names:
            _select_library_certificates(materials, recognized_agent_names)
        valid_categories = set(MATERIAL_DESTINATIONS)
        material_by_name = {}
        for item in materials:
            name = str(item.get("name"))
            material_by_name[name] = item if name not in material_by_name else None
        for item in extracted.get("material_classifications") or []:
            if not isinstance(item, dict) or float(item.get("confidence") or 0) < 0.75:
                continue
            target = material_by_name.get(str(item.get("name") or ""))
            category = str(item.get("category") or "")
            if target and target.get("selected") and not target.get("persistent") and not target.get("generated_online") and category in valid_categories and category != "service_address_online":
                label, destination = MATERIAL_DESTINATIONS[category]
                target.update({"category": category, "label": label, "destination": destination,
                               "ai_confidence": float(item.get("confidence") or 0), "ai_reason": str(item.get("reason") or "")})
        actual_model = result[2] if isinstance(result, (tuple, list)) and len(result) > 2 else "workbuddy"
        review_notes = [str(note).strip() for note in (extracted.get("review_notes") or []) if str(note).strip()]
        source_issues.extend(blocking_issues)
        review_notes.extend(source_issues)
        if preserved_existing:
            review_notes.append("已保留本页原有填写；如需重新识别某字段，可清空该字段后重试")
        _filing_phones(facts)
        missing_fields = _missing_official_required_fields(facts, materials)
        if missing_fields:
            review_notes.append("仍需核对或补充必填项：" + "、".join(missing_fields[:8]) + ("等" if len(missing_fields) > 8 else ""))
        for correction in name_corrections:
            role_label = _role_label(correction["role"], _case_terms(facts.get("cause")))
            review_notes.append(f"{role_label}名称已按本地资料库的统一社会信用代码/证件号校正：{correction['from']} → {correction['to']}")
            review_notes.append(f"校对提示：{correction['to']} 请与营业执照/文书逐字核对后再确认。")
        cause_decision = facts.get("cause_decision") if isinstance(facts.get("cause_decision"), dict) else {}
        if cause_decision.get("needs_review") and _norm(cause_decision.get("basis")):
            review_notes.append("案由需核对：" + _norm(cause_decision["basis"]))
        ai_data = {"model": str(actual_model or "当前 AI API 设置"), "status": "partial" if source_issues or missing_fields else "complete", "field_confidence": extracted.get("field_confidence") or {},
                   "review_notes": list(dict.fromkeys(review_notes)), "documents": [item["name"] for item in documents], "updated_at": _now()}
        ai_data.update(provenance)
        ai_data["vision_documents"] = [item["name"] for item in documents if item.get("visual_used")]
        ai_data["source_issues"] = list(dict.fromkeys(source_issues))
        ai_data["blocking_issues"] = list(dict.fromkeys(blocking_issues))
        ai_data["ocr_documents"] = [item["name"] for item in documents if item.get("ocr_used")]
        with get_db() as conn:
            current_row = conn.execute("SELECT facts_json,materials_json,ai_json,status FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if current_row and tuple(current_row) != baseline:
                old_facts, current_facts = _loads(baseline[0], {}), _loads(current_row["facts_json"], {})
                metadata = ("case_short_name", "case_short_name_for")
                if (isinstance(old_facts, dict) and isinstance(current_facts, dict)
                        and {k: v for k, v in old_facts.items() if k not in metadata} == {k: v for k, v in current_facts.items() if k not in metadata}
                        and tuple(current_row)[1:] == baseline[1:]):
                    for key in metadata:
                        if key in current_facts:
                            facts[key] = current_facts[key]
                    baseline = tuple(current_row)
            updated = conn.execute("UPDATE automated_filing_jobs SET facts_json=?,materials_json=?,ai_json=?,updated_at=? WHERE id=? AND facts_json IS ? AND materials_json IS ? AND ai_json IS ? AND status IS ?",
                                   (_json(facts), _json(materials), _json(ai_data), _now(), job_id, *baseline))
            if updated.rowcount != 1:
                raise HTTPException(status_code=409, detail="识别期间任务已更改，已保留现有资料；请重新识别")
            _event(conn, job_id, "ai_extract", "Stella AI 已完成结构化识别，请核对待补充字段", {"documents": ai_data["documents"], "model": ai_data["model"], "status": ai_data["status"]})
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.post("/api/automated-filing/jobs/{job_id}/confirm")
    async def confirm(job_id: int, request: Request):
        body = await request.json()
        facts = body.get("facts") if isinstance(body.get("facts"), dict) else {}
        materials = body.get("materials") if isinstance(body.get("materials"), list) else []
        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="自动化立案任务不存在")
            if str(row["real_path"]).startswith("execution:"):
                raise HTTPException(status_code=409, detail="申请执行官网流程尚待验证，暂不能确认并写入官网")
            if job_id in running_api_jobs:
                raise HTTPException(409, "正在写入官网草稿，请等待当前步骤完成")
            if body.get("expected_revision") and body["expected_revision"] != _execution_revision(row):
                raise HTTPException(409, "任务已在其他窗口发生更改，请刷新后重试")
            original = _loads(row["facts_json"], {})
            if body.get("automatic") is True:
                ai = _loads(row["ai_json"], {})
                blockers = ai.get("blocking_issues", ai.get("source_issues")) or []
                if blockers:
                    raise HTTPException(422, blockers[0])
                # An inferred cause is advisory. The writer resolves the exact,
                # unique, enabled official option before creating a draft.
            merged_facts = dict(original)
            agent_only = body.get("agent_only") is True
            if agent_only:
                legacy_lawyer = (original.get("representation_mode") in (None, "", "unknown")
                                 and original.get("applicant_role") in ("代理人", "为他人或公司等组织申请")
                                 and facts.get("representation_mode") == "lawyer_agent")
                if not original.get("api_draft_id") or not (original.get("representation_mode") == "lawyer_agent" or legacy_lawyer):
                    raise HTTPException(409, "仅可补同步已有律师代理草稿")
                facts = {key: facts[key] for key in ("agents", "agent") if key in facts}
                merged_facts["representation_mode"] = "lawyer_agent"
            elif original.get("api_draft_id") and any(key in facts and _norm(facts[key]) != _norm(original.get(key))
                                                       for key in ("court_name", "case_type", "representation_mode")):
                raise HTTPException(409, "已有官网草稿的法院、案件类型或申请身份不一致，请核对原草稿")
            merged_facts.update({key: value for key, value in facts.items() if isinstance(key, str) and not key.startswith("api_") and key not in {"filing_selected_folders", "filing_kind"}})
            merged_facts["agents"] = _dedupe_agents(merged_facts.get("agents") if "agents" in merged_facts else [merged_facts.get("agent")])
            party_details = merged_facts.get("party_details") if isinstance(merged_facts.get("party_details"), dict) else {}
            if not agent_only:
                merged_facts["cause"] = _normalise_cause(merged_facts.get("cause"))
                if merged_facts["cause"] != _normalise_cause(original.get("cause")):
                    merged_facts.pop("cause_decision", None)
                merged_facts["party_details"] = {
                    role: _dedupe_parties(party_details.get(role))
                    for role in ("plaintiffs", "defendants", "third_parties")
                }
                for role in ("plaintiffs", "defendants", "third_parties"):
                    merged_facts[role] = [item["name"] for item in merged_facts["party_details"][role]]
            _filing_phones(merged_facts)
            _default_agent_phones(conn, merged_facts)
            merged_facts["agent"] = merged_facts["agents"][0] if merged_facts["agents"] else {}
            contact = merged_facts.get("service_contact") or {}
            if not agent_only and isinstance(contact, dict):
                saved_contact = _execution_default_service_contact(conn, contact)
                if saved_contact:
                    merged_facts["service_contact"] = {**contact, **saved_contact}
            before = _loads(row["materials_json"], [])
            stored_materials = _with_library_certificates(conn, _loads(row["materials_json"], []))
            if materials:
                selected = {str(item.get("path")): bool(item.get("selected")) for item in materials if isinstance(item, dict)}
                choices = {item.get("path"): item for item in materials if isinstance(item, dict)}
                for item in stored_materials:
                    if agent_only and item.get("category") not in AGENT_MATERIALS:
                        continue
                    if item.get("path") in selected:
                        item["selected"] = selected[item["path"]]
                        choice = choices[item["path"]]
                        if item.get("persistent"):
                            for key in ("excluded_by_user", "included_by_user"):
                                item[key] = bool(choice.get(key, item.get(key)))
                        else:
                            _retain_certificate_choice(item, item, choice)
            missing = [MATERIAL_DESTINATIONS[key][0] for key in ("complaint", "evidence", "identity") if not any(item.get("category") == key and item.get("selected") and item.get("readable") for item in stored_materials)]
            if missing and not agent_only:
                raise HTTPException(status_code=422, detail="缺少：" + "、".join(missing))
            if _norm(merged_facts.get("representation_mode")) == "lawyer_agent":
                missing_agent_materials = [MATERIAL_DESTINATIONS[key][0] for key in ("authority", "lawyer_certificate")
                                           if not any(item.get("category") == key and item.get("selected") and item.get("readable") for item in stored_materials)]
                if missing_agent_materials:
                    raise HTTPException(status_code=422, detail="律师代理材料未勾选或缺失：" + "、".join(missing_agent_materials))
                _validate_agent_certificates(merged_facts, stored_materials)
            missing_fields = []
            terms = _case_terms(merged_facts.get("cause"))
            if _norm(merged_facts.get("claim_amount")) and not _official_claim_amount(merged_facts["claim_amount"]):
                missing_fields.append(_CLAIM_AMOUNT_ERROR)
            if (_norm(merged_facts.get("representation_mode")) in {"", "unknown"}
                    and _norm(merged_facts.get("applicant_role")) not in {"本人申请", "当事人本人", "本人", "代理人", "为他人或公司等组织申请"}):
                missing_fields.append("申请人身份")
            if not _norm(merged_facts.get("court_name")):
                missing_fields.append("受诉法院")
            if not _norm(merged_facts.get("cause")):
                missing_fields.append("案由")
            if not _norm(merged_facts.get("lawsuit_request")):
                missing_fields.append(terms["request_label"])
            if not merged_facts.get("plaintiffs") or not merged_facts.get("defendants"):
                missing_fields.append(terms["parties_label"])
            if missing_fields and not agent_only:
                raise HTTPException(status_code=422, detail="请补充：" + "、".join(missing_fields))
            official_missing = _missing_official_required_fields(merged_facts, stored_materials)
            if agent_only:
                official_missing = [issue for issue in official_missing if issue.startswith(("代理人", "律师代理人"))]
            if official_missing:
                raise HTTPException(status_code=422, detail="人民法院在线立案必填项未完成：" + "、".join(official_missing))
            current_status = str(row["status"] or "")
            api_draft_exists = bool(merged_facts.get("api_draft_id"))
            next_status = current_status if api_draft_exists else "confirmed"
            if api_draft_exists:
                changed = _changed_civil_stages(original, merged_facts, before, stored_materials)
                if agent_only:
                    changed &= {"api_agent", "api_materials"}
                _invalidate_civil_steps(conn, job_id, changed, agent_only=agent_only)
                if changed and not agent_only and current_status == "api_service_address_generated":
                    next_status = "api_draft_created"
            automatic = body.get("automatic") is True
            confirmed_at = row["confirmed_at"] if automatic or agent_only else _now()
            conn.execute("UPDATE automated_filing_jobs SET status=?,facts_json=?,materials_json=?,confirmed_at=?,updated_at=? WHERE id=?",
                         (next_status, _json(merged_facts), _json(stored_materials), confirmed_at, _now(), job_id))
            message = ("已保存本次补同步的律师资料" if agent_only else
                       "已自动校验立案信息与上传清单" if automatic else "已保存立案信息与上传清单")
            _event(conn, job_id, "confirm", message, {"selected_count": sum(bool(item.get("selected")) for item in stored_materials),
                                                      "api_draft_exists": api_draft_exists, "automatic": automatic})
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.post("/api/automated-filing/jobs/{job_id}/execution-save")
    async def execution_save(job_id: int, request: Request):
        from .execution_filing import (
            mark_execution_changes,
            EXECUTION_SCALAR_FIELDS, apply_execution_material_choices, execution_document_selection, merge_execution_basis_type, merge_execution_payment_account,
            merge_execution_reason_edit, merge_execution_review_parties, recover_execution_reason, resolve_execution_conflicts, restrict_execution_payment_provenance,
        )
        body = await request.json()
        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise HTTPException(404, "自动化立案任务不存在")
            if not str(row["real_path"]).startswith("execution:"):
                raise HTTPException(409, "该任务不是申请执行")
            if job_id in running_api_jobs:
                raise HTTPException(409, "官网写入进行中，请等待结束后再编辑")
            if body.get('expected_revision') != _execution_revision(row):
                raise HTTPException(409, '任务已在其他窗口发生更改，请刷新后重试')
            facts = _loads(row["facts_json"], {})
            incoming = body.get("facts") if isinstance(body.get("facts"), dict) else {}
            merge_execution_basis_type(facts, incoming)
            materials = _with_library_certificates(conn, _loads(row["materials_json"], []))
            stored_reason = facts.get("execution_reason")
            await asyncio.get_running_loop().run_in_executor(None, recover_execution_reason, facts, materials)
            if incoming.get("execution_reason") != stored_reason or incoming.get("execution_reason_reviewed") is True:
                merge_execution_reason_edit(facts, incoming)
            prior_parties = {key: facts.get(key) for key in ("applicants", "respondents")}
            for key in (*EXECUTION_SCALAR_FIELDS, "case_name", "applicants", "respondents", "agents", "service_contact"):
                if key not in {"basis_type", "execution_reason"} and key in incoming:
                    facts[key] = (merge_execution_review_parties(facts.get(key), incoming[key])
                                  if key in {"applicants", "respondents"} else incoming[key])
            _filing_phones(facts)
            resolve_execution_conflicts(facts, incoming)
            _clear_changed_execution_document_issues(facts, prior_parties)
            if "payment_account" in incoming:
                facts["payment_account"] = merge_execution_payment_account(facts.get("payment_account"), incoming["payment_account"])
            restrict_execution_payment_provenance(facts)
            choices = {str(item.get("path")): item for item in (body.get("materials") or []) if isinstance(item, dict)}
            for item in materials:
                choice = choices.get(str(item.get("path")))
                if choice is not None:
                    apply_execution_material_choices(item, choice)
            allow_ocr = not _workbuddy_job(row) and not (await execution_document_selection())[1]
            await asyncio.get_running_loop().run_in_executor(
                None, lambda: recover_execution_reason(facts, materials, allow_local_ocr=allow_ocr),
            )
            mark_execution_changes(facts, materials, row['facts_json'], row['materials_json'])
            updated = conn.execute("UPDATE automated_filing_jobs SET facts_json=?,materials_json=?,updated_at=? WHERE id=? AND facts_json IS ? AND materials_json IS ? AND ai_json IS ? AND status IS ?", (_json(facts), _json(materials), _now(), job_id, row['facts_json'], row['materials_json'], row['ai_json'], row['status']))
            if updated.rowcount != 1:
                raise HTTPException(409, '任务已在其他窗口发生更改，请刷新后重试')
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.get("/api/automated-filing/jobs/{job_id}/execution-run")
    async def execution_run_status(job_id: int):
        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if not row or not str(row["real_path"]).startswith("execution:"):
                raise HTTPException(404, "申请执行任务不存在")
            facts = _loads(row["facts_json"], {})
            state = facts.get("execution_run") if isinstance(facts.get("execution_run"), dict) else {}
            if state.get("phase") == "running" and job_id not in running_api_jobs:
                state.update({"phase": "failed", "message": "本机服务重启，已暂停写入。继续时将核对原草稿并接续未完成步骤"})
                facts["execution_run"] = state
                updated = conn.execute(
                    "UPDATE automated_filing_jobs SET facts_json=?,status='execution_failed',updated_at=? "
                    "WHERE id=? AND facts_json IS ? AND status IS ?",
                    (_json(facts), _now(), job_id, row["facts_json"], row["status"]),
                )
                if updated.rowcount == 1:
                    _event(conn, job_id, "execution_api", state["message"], status="failed")
                conn.commit()
                row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            return _job_dict(conn, row)

    @app.post("/api/automated-filing/jobs/{job_id}/execution-run")
    async def start_execution_run(job_id: int, request: Request):
        from .execution_court import execution_draft_facts, execution_preflight, run_execution_draft
        from .execution_filing import execution_document_selection, recover_execution_reason
        body = await request.json()
        account_id = _active_account_id()
        if job_id in running_api_jobs:
            raise HTTPException(409, "官网写入正在进行")
        if job_id in execution_recognition:
            raise HTTPException(409, "正在识别本案材料，请等待识别结束")
        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if not row or not str(row["real_path"]).startswith("execution:"):
                raise HTTPException(404, "申请执行任务不存在")
            if body.get("expected_revision") != _execution_revision(row):
                raise HTTPException(409, "任务已在其他窗口发生更改，请刷新后重试")
            facts = execution_draft_facts(_loads(row["facts_json"], {}))
            state = facts.get("execution_run") if isinstance(facts.get("execution_run"), dict) else {}
            if state.get("account_id") and state["account_id"] != account_id:
                raise HTTPException(409, "请切回开始本次立案的一张网账号")
            materials = _with_library_certificates(conn, _loads(row["materials_json"], []))
            from_workbuddy = _workbuddy_job(row)
            allow_ocr = not from_workbuddy and not (await execution_document_selection())[1]
            await asyncio.get_running_loop().run_in_executor(
                None, lambda: recover_execution_reason(facts, materials, allow_local_ocr=allow_ocr),
            )
            agent_address_default = _execution_agent_address_default(conn)
            _filing_phones(facts)
            _default_agent_phones(conn, facts)
            issues = execution_preflight(facts, materials, check_files=True, agent_address_default=agent_address_default)
            if issues:
                raise HTTPException(422, {"message": issues[0]["message"], "issues": issues})
            service = facts.get("service_contact") if isinstance(facts.get("service_contact"), dict) else {}
            default_service = _execution_default_service_contact(conn, service)
            if default_service:
                facts["service_contact"] = {**service, **default_service}
            _require_opponent_phones(conn, facts, body.get("opponent_phones_confirmed"), execution=True)
            phone_presets = _filing_phone_presets(conn)
            company_phone_preset = _norm(phone_presets[0]["mobile"]) if phone_presets else ""
            payment_phone_default = _execution_payment_phone_default(conn, facts)
            if job_id in execution_recognition:
                raise HTTPException(409, "正在识别本案材料，请等待识别结束")
            if _active_account_id() != account_id:
                raise HTTPException(409, "一张网账号在准备期间已切换，请核对后重新写入")
            state = {**state, "account_id": account_id, "phase": "running", "message": "正在准备官网写入"}
            state.pop("issues", None)
            facts.pop("execution_local_changes", None)
            facts["execution_run"] = state
            saved = conn.execute("UPDATE automated_filing_jobs SET facts_json=?,status='execution_running',updated_at=? WHERE id=? AND facts_json IS ? AND materials_json IS ? AND ai_json IS ? AND status IS ?", (_json(facts), _now(), job_id, row["facts_json"], row["materials_json"], row["ai_json"], row["status"]))
            if saved.rowcount != 1:
                raise HTTPException(409, "任务正在更新，请刷新后重试")
            _event(conn, job_id, "execution_api", state["message"], status="running")
            conn.commit()
            run_facts = {**facts, "_execution_agent_address_default": agent_address_default,
                         "_execution_company_phone_preset": company_phone_preset,
                         "_execution_payment_phone_default": payment_phone_default}
        running_api_jobs.add(job_id)

        async def classify_document(candidates, options):
            if call_ai:
                return await _classify_execution_document(candidates, options, call_ai)

        async def checkpoint(value):
            if _active_account_id() != account_id:
                raise HTTPException(409, "一张网账号已切换，请切回原账号")
            with get_db() as conn:
                current = conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
                if not current:
                    raise HTTPException(404, "申请执行任务不存在")
                updated = _loads(current["facts_json"], {})
                updated["execution_run"] = value
                phase = value.get("phase")
                conn.execute("UPDATE automated_filing_jobs SET facts_json=?,status=?,updated_at=? WHERE id=?", (_json(updated), "execution_complete" if phase == "complete" else "execution_running", _now(), job_id))
                _event(conn, job_id, "execution_api", str(value.get("message") or "官网写入中"), {"stage": value.get("stage")}, status="done" if phase == "complete" else "running")
                conn.commit()

        async def run():
            try:
                with filing_account_scope(account_id):
                    await run_execution_draft(run_facts, materials, state, automated_filing_api_call,
                                              automated_filing_upload_file, checkpoint,
                                              classify_document=None if from_workbuddy else classify_document)
            except Exception as exc:
                error = exc.detail if isinstance(exc, HTTPException) else str(exc)
                issues = error.get("issues") if isinstance(error, dict) else None
                detail = str((error.get("message") if issues else error) or type(exc).__name__)
                if not issues:
                    logger.exception("申请执行草稿写入未完成（job=%s）", job_id)
                with get_db() as conn:
                    current = conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
                    if current:
                        updated = _loads(current["facts_json"], {})
                        stopped = updated.get("execution_run") if isinstance(updated.get("execution_run"), dict) else {}
                        stopped.update({"phase": "failed", "message": detail[:500]})
                        if issues:
                            stopped["issues"] = issues
                            if isinstance(error.get("identity_documents"), dict):
                                stopped["identity_documents"] = error["identity_documents"]
                        updated["execution_run"] = stopped
                        conn.execute("UPDATE automated_filing_jobs SET facts_json=?,status='execution_failed',updated_at=? WHERE id=?", (_json(updated), _now(), job_id))
                        _event(conn, job_id, "execution_api", "官网写入已暂停", {"error": detail[:500]}, status="failed")
                        conn.commit()
            finally:
                running_api_jobs.discard(job_id)

        asyncio.create_task(run())
        return {"ok": True, "message": "已开始写入申请执行草稿"}

    # Callers can replace the account and court transport after route registration.
    # Resolve these helpers on demand, as the original inline handlers did.
    register_filing_court_routes(
        app, get_db, running_api_jobs=running_api_jobs, active_account_id=lambda: _active_account_id(),
        api_call=lambda *args, **kwargs: automated_filing_api_call(*args, **kwargs),
        upload_file=lambda *args, **kwargs: automated_filing_upload_file(*args, **kwargs),
        resolve_court=lambda name: _official_filing_court(name),
        resolve_cause=lambda cause: _official_civil_cause(cause),
        require_opponent_phones=_require_opponent_phones,
    )
    register_filing_progress_routes(app, get_db, running_api_jobs=running_api_jobs)

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import hmac
import ipaddress
from itertools import combinations
import json
import mimetypes
import os
import platform
import re
import socket
import sqlite3
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import ai_config
from .ai_client import api_config, call_ai_with_fallback, model_available
from .ai_config import ALLOWED_MODELS, DEFAULT_AI_MODEL, effective_purpose_model
from .case_automation import case_folder_lock
from .case_recognition_agents import recognition_agent
from .apple_messages_store import (
    _apple_date,
    _attributed_text,
    _best_message_body,
    _message_attachments_by_rowid,
    _message_bodies_by_rowid,
    _message_rows,
    full_disk_access_target,
)
from .judicial_documents import MAX_DOCUMENT_MB, JudicialDocuments, _document_filename, _friendly_browser_error
from .judicial_document_routes import register_document_routes
from .judicial_delivery_court import _verify_court_phones, process_court_delivery
from .judicial_delivery_gdems import process_gdems_delivery, register_verification_routes
from .judicial_delivery_gzac import _gzac_delivery_item_key, _gzac_document_params, process_gzac_delivery
from .judicial_preservation import is_preservation_delivery, preservation_suggestion
from .judicial_preservation_writes import (
    checked_sources, confirmed_records, has_docket_conflict, preservation_links, preservation_target,
    source_path,
)
from .matter_local_links import local as require_local_matter_request
from .judicial_delivery_parsing import (
    GZAC_API_ORIGIN,
    GZAC_SEARCH_HOSTS,
    document_opening_text,
    dismissal_appeal_number,
    _court_delivery_params,
    _document_case_numbers,
    _gdems_delivery_id,
    _gdems_document_manifest,
    _gzac_delivery_params,
    _gzac_sms_ref_id,
    _gzac_sms_search_id,
    _html_download_candidates,
    _infer_document_type,
    _is_court_payment_page,
    _is_court_platform_homepage,
    _is_gdems_identity_page,
    _is_gzac_search_url,
    _valid_document,
    judgment_stage,
)
from .judicial_automation import automation_enabled, delivery_archive_filter
from .judicial_inbox import (
    CATEGORIES, STATUS_LABELS, _ensure_schema, _json, _loads, _now, annotate_message_sources,
    register_ignore_routes, register_inbox_routes,
)
# Keep existing imports by calendar, series and migration consumers working.
from .judicial_judgment_reminders import (
    AUTO_FIRST_JUDGMENT_APPEAL_NOTE, AUTO_FIRST_JUDGMENT_HOLIDAY_NOTE, RULING_RECEIPT_NOTE,
    create_judgment_reminder, is_generated_judgment_reminder, judgment_deadline_date,
    judgment_deadline_fields, judgment_deadline_key, judgment_deadline_note, judgment_reminder_status,
    legacy_judgment_deadline_matches, repair_legacy_judgment_reminders,
)
from .judicial_message_outputs import JudicialMessageOutputs, default_destinations, refresh_saved_schedule
from .judicial_sms_parsing import (
    IPHONE_MESSAGE_WORDS,
    CATEGORY_RULES,
    _datetime_candidates,
    _norm,
    classify_text,
    extract_case_numbers,
    extract_document_urls,
    extract_fields,
    extract_institution,
    is_bankruptcy_meeting_notice,
    is_verification_code_text,
    judicial_text_score,
    normalize_case_no,
)


MESSAGE_DB = Path.home() / "Library" / "Messages" / "chat.db"
MESSAGE_ATTACHMENT_DIR = Path.home() / "Library" / "Messages" / "Attachments"
JUDICIAL_STAGING_DIR = Path(
    os.environ.get("LEGAL_KB_DATA_DIR", str(Path(__file__).resolve().parent))
) / "judicial_downloads"
MAX_DOCUMENT_BYTES = MAX_DOCUMENT_MB * 1024 * 1024
PROMPT_VERSION = "judicial-sms-v1"
IRRELEVANT_DISPOSITION = "irrelevant-v4"
REPLAYABLE_IRRELEVANT_DISPOSITIONS = ("irrelevant", "irrelevant-v2", "irrelevant-v3")


def _browser_executable() -> str:
    """Prefer an installed system browser over Playwright's bundled Chromium."""
    configured = os.environ.get("LEGAL_KB_BROWSER_EXECUTABLE", "").strip()
    from .windows_components import browser_executable
    candidates = [
        browser_executable(), configured,
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        str(Path.home() / "Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ]
    return next((item for item in candidates if item and Path(item).is_file()), "")


def _validate_public_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(status_code=400, detail="仅允许下载公开的 HTTP/HTTPS 链接")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"}:
        raise HTTPException(status_code=400, detail="不允许访问本机或内网链接")
    try:
        addresses = {
            item[4][0] for item in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        }
    except socket.gaierror as exc:
        raise HTTPException(status_code=502, detail=f"无法解析下载地址：{host}") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
        if (
            ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified
        ):
            raise HTTPException(status_code=400, detail="不允许访问本机或内网链接")


def _safe_attachment_path(path_text: str) -> Path:
    path = Path(path_text.replace("~", str(Path.home()), 1)).expanduser().resolve()
    try:
        path.relative_to(MESSAGE_ATTACHMENT_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="短信附件路径不在信息附件目录内") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="短信附件尚未同步到本机")
    return path


async def _analyze_manual_sms(agent, text: str, extracted: Dict[str, Any]) -> Dict[str, Any]:
    # The agent classifies only this message. The case list stays on this machine.
    return await agent.extract(
        "分析用户确认导入的司法短信。category 必须从 allowed_categories 选择，category_confidence 为 0 至 100 的整数。"
        "summary 简要写明通知事项、明确的时间及需办理的事项，区分原定安排和变更结果，不推算期限或补充事实。"
        "institution、event_type、location 逐字摘录机构、事项类型、地点，未明确则留空。"
        "不要推断年份或关联案件。只返回上述六个字段的 JSON 对象。",
        _json({"sms": text, "local_extraction": extracted, "allowed_categories": CATEGORIES}),
        validate=lambda result: _validate_manual_sms(result, text, agent.name),
    )


def _validate_manual_sms(result: Dict[str, Any], text: str, agent_name: str) -> Dict[str, Any]:
    try:
        confidence = int(result.get("category_confidence") or 0)
    except (TypeError, ValueError, OverflowError):
        confidence = -1
    summary = result.get("summary")
    if (result.get("category") not in CATEGORIES or not 0 <= confidence <= 100
            or not isinstance(summary, str) or not summary.strip()):
        raise HTTPException(502, f"{agent_name} 返回的短信分析不完整，未导入，请重试。")
    analysis = {"category": result["category"], "category_confidence": confidence, "summary": summary.strip()}
    for key in ("institution", "event_type", "location"):
        value = result.get(key)
        if isinstance(value, str) and value.strip() and value.strip() in text:
            analysis[key] = value.strip()
    return analysis


def _sms_model_policy(current: str) -> Dict[str, Any]:
    """List selectable models without exposing credentials or losing a saved, hidden preference."""
    prefs = ai_config.load_ai_prefs()
    selected = (prefs.get("purpose_models") or {}).get("judicial_messages", "")
    hidden = set(prefs.get("hidden_models", []))
    default = ai_config.effective_default_model()
    groups = []
    configured = default_configured = False
    for provider in ai_config.ASK_MODEL_CATALOG:
        models = provider["models"]
        if not models:
            continue
        # One credential lookup per provider, including user-defined APIs.
        try:
            url, key, _ = api_config(models[0][0])
        except ValueError:  # A custom API may have just been removed.
            continue
        if not url or not key:
            continue
        if any(value == current for value, _ in models):
            configured = True
        if any(value == default for value, _ in models):
            default_configured = True
        visible = [{"value": value, "label": label} for value, label in models
                   if value not in hidden and value in ALLOWED_MODELS]
        if visible:
            groups.append({"provider": provider["id"], "name": provider["name"],
                           "label": provider["group"], "models": visible})
    return {
        "selected": selected, "default_model": default, "default_label": ai_config.ask_model_label(default),
        "default_configured": default_configured, "default_hidden": default in hidden,
        "current_label": ai_config.ask_model_label(current), "configured": configured, "hidden": current in hidden,
        "groups": groups,
    }


def register_judicial_message_routes(
    app: Any,
    get_db: Callable[[], Any],
    callbacks: Dict[str, Callable[..., Any]],
) -> None:
    _ensure_schema(get_db)
    from . import phone_sms
    if hasattr(app, "state"):
        app.state.save_phone_sms = lambda workspace, device, item, delivery=None: phone_sms.save(
            get_db, workspace, device, item, delivery)
    outputs = JudicialMessageOutputs(get_db, callbacks)
    JUDICIAL_STAGING_DIR.mkdir(parents=True, exist_ok=True)
    scheduler: Dict[str, Any] = {"task": None, "scan_lock": None}
    active_document_downloads: set[tuple[int, str]] = set()
    delivery = JudicialDocuments(
        get_db, callbacks, outputs,
        staging_dir=lambda: JUDICIAL_STAGING_DIR,
        byte_limit=lambda: MAX_DOCUMENT_BYTES,
        validate_url=lambda url: _validate_public_url(url),
        case_numbers=lambda content, suffix: _document_case_numbers(content, suffix),
        browser_executable=lambda: _browser_executable(),
    )

    async def process_document(document_id: int, case_id: int = 0, automatic: bool = False) -> Dict[str, Any]:
        with get_db() as conn:
            row = conn.execute(
                """SELECT d.*,m.matched_case_id,m.suggested_case_id,m.received_at,m.institution,
                          m.category,m.case_numbers_json
                   FROM case_manager_message_documents d
                   JOIN case_manager_judicial_messages m ON m.id=d.message_id
                   WHERE d.id=?""",
                (document_id,),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="文书任务不存在")
        document = dict(row)
        source_url = document.get("source_url") or ""
        key = (int(document["message_id"]), source_url or str(document_id))
        if key in active_document_downloads:
            raise HTTPException(status_code=409, detail="此送达链接的文书正在获取，请查看进度")
        active_document_downloads.add(key)
        try:
            if _gdems_delivery_id(source_url):
                return await process_gdems_delivery(delivery, document, case_id, automatic, settings)
            if _court_delivery_params(document.get("source_url") or ""):
                return await process_court_delivery(delivery, document, case_id, automatic)
            if document.get("source_kind") in {"gzac_delivery", "gzac_delivery_item"}:
                return await process_gzac_delivery(delivery, document, case_id, automatic)
            delivery.progress.report(total_files=1)
            delivery.progress.begin_file(document.get("original_filename") or "法院文书")
            with get_db() as conn:
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='downloading',attempts=attempts+1,last_error='',updated_at=? WHERE id=?""",
                    (_now(), document_id),
                )
                conn.commit()
            cached_path = ""
            cached_name = ""
            cached_type = ""
            if document["source_kind"] == "url" and document.get("source_url"):
                with get_db() as conn:
                    cached = conn.execute(
                        """SELECT d.staging_path,d.original_filename,d.mime_type,
                                  COALESCE(f.absolute_path,'') AS absolute_path
                           FROM case_manager_message_documents d
                           LEFT JOIN case_manager_files f ON f.id=d.file_id
                           WHERE d.id<>? AND d.source_url=? AND d.sha256<>''
                           ORDER BY CASE WHEN d.status='archived' THEN 0 ELSE 1 END,d.id LIMIT 1""",
                        (document_id, document["source_url"]),
                    ).fetchone()
                if cached:
                    candidate = cached["absolute_path"] or cached["staging_path"] or ""
                    if candidate and Path(candidate).is_file():
                        cached_path = candidate
                        cached_name = cached["original_filename"] or Path(candidate).name
                        cached_type = cached["mime_type"] or ""
            if cached_path:
                content = Path(cached_path).read_bytes()
                filename = cached_name
                content_type = cached_type
            elif document["source_kind"] == "attachment":
                path = _safe_attachment_path(document["source_path"])
                if path.stat().st_size > MAX_DOCUMENT_BYTES:
                    raise HTTPException(status_code=413, detail=f"短信附件超过 {MAX_DOCUMENT_MB}MB 限制")
                content = path.read_bytes()
                filename = document.get("original_filename") or path.name
                content_type = document.get("mime_type") or mimetypes.guess_type(filename)[0] or ""
            else:
                content, filename, content_type = await delivery.fetch_url_document(document["source_url"])
            delivery.progress.report(phase="saving", received_bytes=len(content))
            valid, detected = _valid_document(content, filename, content_type)
            if not valid and detected in {"login", "verification", "interaction"}:
                access_messages = {
                    "login": "链接需要账号登录；请点击“登录并下载”完成后续操作",
                    "verification": "送达页需要核验收件手机号和短信验证码（无需账号登录）；请点击“验证并下载”",
                    "interaction": "链接是公开网页，需要在页面内选择并下载文书；请点击“打开并下载”",
                }
                with get_db() as conn:
                    conn.execute(
                        """UPDATE case_manager_message_documents
                           SET status='needs_login',last_error=?,
                               updated_at=? WHERE id=?""",
                        (access_messages[detected], _now(), document_id),
                    )
                    conn.commit()
                return next(item for item in delivery.document_rows(int(document["message_id"])) if item["id"] == document_id)
            if not valid:
                raise HTTPException(status_code=400, detail="下载内容不是 PDF、Word 或可识别图片文书")
            archived = delivery.store_download(
                document, document_id, case_id, content, filename or f"法院文书{detected}",
                content_type, detected, automatic=automatic,
            )
            if archived is not None:
                return archived
            return next(item for item in delivery.document_rows(int(document["message_id"])) if item["id"] == document_id)
        except HTTPException as exc:
            with get_db() as conn:
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='failed',last_error=?,updated_at=? WHERE id=?""",
                    (str(exc.detail)[:1000], _now(), document_id),
                )
                conn.commit()
            raise
        except Exception as exc:
            with get_db() as conn:
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='failed',last_error=?,updated_at=? WHERE id=?""",
                    (str(exc)[:1000], _now(), document_id),
                )
                conn.commit()
            raise HTTPException(status_code=502, detail=f"文书处理失败：{exc}") from exc
        finally:
            active_document_downloads.discard(key)

    def settings() -> Dict[str, Any]:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM case_manager_message_settings WHERE id=1").fetchone()
            senders = [dict(item) for item in conn.execute("SELECT * FROM case_manager_trusted_senders ORDER BY sender").fetchall()]
        data = dict(row) if row else {}
        data.pop('court_id_suffix', None)  # Retire the earlier local-only setting.
        data['court_phone_suffix'] = data.get('court_phone_suffix') or ''
        data.pop("hmac_secret", None)
        data["recipient_phones"] = [
            value for value in _loads(data.pop("recipient_phones_json", "[]"), [])
            if re.fullmatch(r"1\d{10}", str(value))
        ]
        data["ai_model"] = effective_purpose_model("judicial_messages")
        data["trusted_senders"] = senders
        data["categories"] = CATEGORIES
        policy = data["ai_model_policy"] = _sms_model_policy(data["ai_model"])
        data["available_models"] = [item["value"] for group in policy["groups"] for item in group["models"]]
        data["python_executable"] = sys.executable
        data["messages_database"] = str(MESSAGE_DB)
        return data

    def fingerprint(body: str, sender: str, received_at: str, guid: str = "") -> str:
        with get_db() as conn:
            secret = conn.execute("SELECT hmac_secret FROM case_manager_message_settings WHERE id=1").fetchone()[0]
        payload = "|".join([guid, sender, received_at, body]).encode("utf-8", errors="ignore")
        return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()

    def relevance_score(body: str, sender: str) -> int:
        if is_verification_code_text(body):
            return 0
        score = judicial_text_score(body)
        with get_db() as conn:
            if conn.execute("SELECT 1 FROM case_manager_trusted_senders WHERE sender=?", (sender,)).fetchone(): score += 25
        return min(score, 100)

    def case_candidates(extracted: Dict[str, Any], body: str) -> Tuple[Optional[int], int, List[Dict[str, Any]], str]:
        numbers = [normalize_case_no(value) for value in extracted.get("case_numbers") or []]
        with get_db() as conn:
            rows = conn.execute(
                """SELECT c.id,c.title,c.case_type,c.current_stage,n.case_no,n.court
                   FROM case_manager_cases c LEFT JOIN case_manager_case_numbers n ON n.case_id=c.id
                   WHERE COALESCE(c.source_status,'active')='active'"""
            ).fetchall()
            parties = conn.execute(
                """SELECT p.case_id,p.name FROM case_manager_parties p JOIN case_manager_cases c ON c.id=p.case_id
                   WHERE COALESCE(c.source_status,'active')='active' AND COALESCE(p.name,'')<>''"""
            ).fetchall()
        exact_ids = {int(row["id"]) for row in rows if normalize_case_no(row["case_no"]) in numbers and normalize_case_no(row["case_no"])}
        by_case: Dict[int, Dict[str, Any]] = {}
        for row in rows:
            item = by_case.setdefault(int(row["id"]), {"id": int(row["id"]), "title": row["title"], "case_type": row["case_type"], "current_stage": row["current_stage"], "case_numbers": [], "courts": [], "parties": [], "score": 0, "reasons": []})
            if row["case_no"]: item["case_numbers"].append(row["case_no"])
            if row["court"]: item["courts"].append(row["court"])
        for row in parties:
            if int(row["case_id"]) in by_case:
                by_case[int(row["case_id"])]["parties"].append(row["name"])
        if len(exact_ids) == 1:
            case_id = next(iter(exact_ids)); item = by_case[case_id]; item["score"] = 100; item["reasons"] = ["案号唯一精确匹配"]
            return case_id, 100, [item], "exact_unique"
        if len(exact_ids) > 1:
            candidates = [by_case[item_id] for item_id in exact_ids]
            for item in candidates: item["score"] = 70; item["reasons"] = ["案号对应多个在办案件"]
            return None, 0, candidates, "exact_conflict"
        institution = extracted.get("institution") or ""
        for item in by_case.values():
            if item["title"] and item["title"] in body:
                item["score"] += 55; item["reasons"].append("短信包含案件名称")
            party_hits = {name for name in item["parties"] if len(name) >= 2 and name in body}
            if party_hits:
                item["score"] += min(50, 24 * len(party_hits)); item["reasons"].append("短信包含当事人")
            if institution and any(institution in court or court in institution for court in item["courts"] if court):
                item["score"] += 15; item["reasons"].append("受理机构相符")
            item["score"] = min(item["score"], 95)
        candidates = sorted((item for item in by_case.values() if item["score"]), key=lambda x: (-x["score"], x["id"]))[:5]
        if candidates and candidates[0]["score"] >= 55 and (len(candidates) == 1 or candidates[0]["score"] - candidates[1]["score"] >= 20):
            return candidates[0]["id"], candidates[0]["score"], candidates, "fuzzy_unique"
        return None, 0, candidates, "unmatched"

    async def ai_analysis(body: str, extracted: Dict[str, Any], candidates: List[Dict[str, Any]], selected_model: str) -> Tuple[Dict[str, Any], str]:
        minimal = [{k: item.get(k) for k in ("id", "title", "case_numbers", "courts", "parties")} for item in candidates[:5]]
        prompt = {
            "sms": body[:5000],
            "local_extraction": extracted,
            "candidate_cases": minimal,
            "allowed_categories": CATEGORIES,
        }
        result, actual_model = await call_ai_with_fallback(
            selected_model,
            [
                {"role": "system", "content": "你是法律案件短信分类器。只能根据输入事实判断，不得补充事实。只返回JSON对象，字段为 relevance(boolean)、institution、category、case_id(integer或null)、case_confidence(0-100)、category_confidence(0-100)、event_at、location、event_type、summary、conflicts(array)、reason。case_id只能从候选案件中选择，category只能从允许类别中选择。"},
                {"role": "user", "content": _json(prompt)},
            ],
            temperature=0,
            max_tokens=1000,
        )
        content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.I)
        data = json.loads(content)
        if data.get("category") not in CATEGORIES:
            data["category"] = ""
        allowed_ids = {int(item["id"]) for item in candidates}
        try: selected_id = int(data.get("case_id") or 0)
        except (TypeError, ValueError): selected_id = 0
        if selected_id not in allowed_ids:
            data["case_id"] = None
        return data, actual_model

    async def download_matched_documents(message_id: int, case_id: int) -> None:
        if not delivery.case_folder_available(case_id):
            return
        for document in delivery.document_rows(message_id):
            with get_db() as conn:
                if not (automation_enabled(conn, "sms_write") and automation_enabled(conn, "sms_downloads")):
                    return
                linked = conn.execute(
                    """SELECT sender,institution,received_at FROM case_manager_judicial_messages
                       WHERE id=? AND matched_case_id=? AND is_deleted=0""",
                    (message_id, case_id),
                ).fetchone()
                if not linked or not delivery_archive_filter(conn)(linked["received_at"]):
                    return
            source_url = document.get("source_url") or ""
            trusted = outputs.trusted_sender(linked["sender"], linked["institution"])
            supported = document["source_kind"] in {"attachment", "gzac_delivery", "gzac_delivery_item"} or (
                trusted and source_url
            )
            if document["status"] != "discovered" or not supported:
                continue
            try:
                await process_document(int(document["id"]), case_id, automatic=True)
            except HTTPException as exc:
                # Some multi-file providers raise before the first document row is updated.
                with get_db() as conn:
                    conn.execute(
                        """UPDATE case_manager_message_documents SET status='failed',last_error=?,updated_at=?
                           WHERE id=? AND status='discovered'""",
                        (str(exc.detail)[:1000], _now(), document["id"]),
                    )
                    conn.commit()

    def match_sms(extracted, body):
        if extracted.get("category") in ("", "材料或电子送达", "裁判文书送达", "其他重要通知") and is_preservation_delivery(body):
            extracted["category"] = "保全/执行"
        return case_candidates(extracted, body)

    def store_analysis(conn, message_id, extracted, match, ai, actual_model, error=""):
        local_case_id, local_confidence, candidates, _ = match
        suggested_case_id = local_case_id
        case_confidence = local_confidence
        if not suggested_case_id and ai.get("case_id"):
            suggested_case_id = int(ai["case_id"]); case_confidence = min(int(ai.get("case_confidence") or 0), 89)
        category = extracted.get("category") or ai.get("category") or ""
        category_confidence = 95 if extracted.get("category") else min(int(ai.get("category_confidence") or 0), 89)
        if ai.get("category") == extracted.get("category") and category:
            category_confidence = min(100, max(category_confidence, int(ai.get("category_confidence") or 0)))
        if ai.get("event_at") and not extracted.get("event_at") and extracted.get("hearing_schedule_change") != "unscheduled":
            extracted["event_at"] = _norm(ai.get("event_at"))
        for field in ("location", "event_type", "summary"):
            if not extracted.get(field) and ai.get(field): extracted[field] = _norm(ai[field])
        extracted["category"] = category
        # The SQL preserves any confirmed association, including one made while AI was running.
        status = "suggested" if suggested_case_id and category else "pending"
        stamp = _now()
        conn.execute(
            """UPDATE case_manager_judicial_messages SET institution=?,category=?,extracted_json=?,analysis_json=?,
               candidate_cases_json=?,suggested_case_id=COALESCE(matched_case_id,?),case_numbers_json=?,
               workflow_status=CASE WHEN matched_case_id IS NULL THEN ? ELSE workflow_status END,category_confidence=?,
               case_confidence=?,ai_model=?,prompt_version=?,analysis_error=?,analyzed_at=?,updated_at=?
               WHERE id=? AND is_deleted=0 AND workflow_status<>'ignored'""",
            (extracted.get("institution") or "",category,_json(extracted),_json(ai),_json(candidates),suggested_case_id,
             _json(extracted.get("case_numbers") or []),status,category_confidence,case_confidence,actual_model,PROMPT_VERSION,error,stamp,stamp,message_id),
        )

    async def analyze_saved(message_id: int, allow_auto: bool = True) -> Dict[str, Any]:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=?", (message_id,)).fetchone()
            config = conn.execute("SELECT * FROM case_manager_message_settings WHERE id=1").fetchone()
        if not row: raise HTTPException(status_code=404, detail="短信不存在")
        config = dict(config); config["ai_model"] = effective_purpose_model("judicial_messages")
        message = dict(row); body = message.get("raw_body") or ""
        manual = str(message.get('service') or '').startswith('manual-')
        if manual:
            allow_auto = False
        if not body or message.get("is_deleted") or message.get("workflow_status") == "ignored":
            return message
        delivery.discover_documents(message_id, body)
        extracted = extract_fields(body, message.get("received_at") or "", allow_inferred_year=not manual or bool(message.get('received_at')))
        match = match_sms(extracted, body)
        ai: Dict[str, Any] = {}; actual_model = ""; error = ""
        if config["ai_enabled"] and model_available(config["ai_model"]):
            try:
                ai, actual_model = await ai_analysis(body, extracted, match[2], config["ai_model"])
            except Exception as exc:
                error = str(exc)[:1000]
        elif config["ai_enabled"]:
            error = f"AI 模型未配置密钥：{config['ai_model']}"
        with get_db() as conn:
            store_analysis(conn, message_id, extracted, match, ai, actual_model, error)
            conn.commit()
            refreshed = dict(conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=?", (message_id,)).fetchone())
        if allow_auto and outputs.promote_suggested_message(refreshed):
            await download_matched_documents(message_id, int(refreshed["suggested_case_id"]))
            refreshed = get_message(message_id)
        return refreshed

    async def process_matched_documents() -> None:
        with get_db() as conn:
            if not (automation_enabled(conn, "sms_write") and automation_enabled(conn, "sms_downloads")):
                return
            conn.create_function("within_delivery_archive_scope", 1, delivery_archive_filter(conn))
            matches = conn.execute(
                """SELECT m.id,m.matched_case_id FROM case_manager_judicial_messages m
                   JOIN case_manager_cases c ON c.id=m.matched_case_id
                   JOIN case_manager_folder_bindings b ON b.case_id=m.matched_case_id
                   WHERE m.workflow_status='auto_written' AND m.is_deleted=0
                     AND within_delivery_archive_scope(m.received_at)
                     AND COALESCE(c.source_status,'active')='active' AND EXISTS (
                         SELECT 1 FROM case_manager_message_documents d WHERE d.message_id=m.id AND d.status='discovered'
                         AND (d.source_kind IN ('attachment','gzac_delivery','gzac_delivery_item') OR EXISTS (
                             SELECT 1 FROM case_manager_trusted_senders s WHERE s.sender=m.sender AND s.verified=1
                         ))
                     )
                   ORDER BY m.received_at DESC,m.id DESC LIMIT 12""",
            ).fetchall()
        for message in matches:
            await download_matched_documents(int(message["id"]), int(message["matched_case_id"]))

    def get_message(message_id: int) -> Dict[str, Any]:
        with get_db() as conn:
            row = conn.execute(
                """SELECT m.*,COALESCE(c.title,'') AS case_title FROM case_manager_judicial_messages m
                   LEFT JOIN case_manager_cases c ON c.id=COALESCE(m.matched_case_id,m.suggested_case_id) WHERE m.id=?""", (message_id,),
            ).fetchone()
            if not row: raise HTTPException(status_code=404, detail="短信不存在")
            links = [dict(item) for item in conn.execute("SELECT * FROM case_manager_message_links WHERE message_id=? ORDER BY id", (message_id,)).fetchall()]
            if any(link["target_type"].startswith("preservation:") for link in links):
                links = [link for link in links if not link["target_type"].startswith("preservation:")]
                links.extend(preservation_links(conn, message_id))
            hearing = next((link for link in links if link["target_type"] == "hearing"), None)
            linked_hearing = conn.execute("SELECT hearing_at FROM case_manager_hearings WHERE id=?", (hearing["target_id"],)).fetchone() if hearing else None
            if hearing and linked_hearing is None:
                links.remove(hearing)
            appeal = next((link for link in links if link["target_type"] == "appeal"), None)
            if appeal:
                linked_appeal = conn.execute("SELECT * FROM case_manager_appeals WHERE id=?", (appeal["target_id"],)).fetchone()
                if linked_appeal:
                    appeal["reminder_status"] = judgment_reminder_status(dict(linked_appeal))
                else:
                    links.remove(appeal)
        data = dict(row); data["links"] = links
        delivery.discover_documents(message_id, data.get("raw_body") or "")
        data["documents"] = [doc for doc in delivery.document_rows(message_id) if not (
            doc.get("source_kind") == "url" and _is_court_payment_page(doc.get("source_url") or "")
            and not doc.get("file_id") and not doc.get("staging_path")
        )]
        for key in ("extracted_json", "analysis_json", "candidate_cases_json", "case_numbers_json"):
            data[key[:-5] if key.endswith("_json") else key] = _loads(data.get(key), [] if key.endswith("cases_json") or key == "case_numbers_json" else {})
        extracted = data["extracted"]
        stored_event_at = _norm(extracted.get("event_at")).replace("T", " ", 1)[:16]
        refresh_saved_schedule(data, extracted)
        if linked_hearing and extracted.get("hearing_schedule_change") != "unscheduled":
            actual = _norm(linked_hearing["hearing_at"])
            # Offer the corrected suggestion when the linked reminder still has the old extracted time.
            suggested_at = _norm(extracted.get("event_at")).replace("T", " ", 1)[:16]
            if actual.replace("T", " ", 1)[:16] != stored_event_at or suggested_at == stored_event_at:
                extracted["event_at"] = actual
        data["status_label"] = STATUS_LABELS.get(data.get("workflow_status"), data.get("workflow_status"))
        data["default_destinations"] = default_destinations(data.get("category") or "", extracted)
        return data

    def repair_saved_bodies() -> List[int]:
        """Restore previously truncated pending bodies from their source rows.

        Ignored messages are intentionally excluded because ignoring a message
        is also the user's request to erase its body from the application DB.
        Fingerprints stay unchanged so the repair cannot affect deduplication.
        """
        with get_db() as conn:
            saved = [dict(row) for row in conn.execute(
                """SELECT id,source_rowid,raw_body,received_at,institution,category
                   FROM case_manager_judicial_messages
                   WHERE workflow_status IN ('pending','suggested')
                     AND source_rowid>0 AND raw_body<>''"""
            ).fetchall()]
        source_bodies = _message_bodies_by_rowid(
            MESSAGE_DB,
            [int(item["source_rowid"] or 0) for item in saved],
        )
        repaired: List[int] = []
        stamp = _now()
        with get_db() as conn:
            for item in saved:
                current = _norm(item.get("raw_body"))
                source = _norm(source_bodies.get(int(item["source_rowid"] or 0)))
                # Only extend a known prefix. This avoids replacing user-visible
                # content if Apple changes a row or the decoder selects a
                # different attributed-string field in a future schema.
                if not source or len(source) <= len(current) + 3 or current not in source:
                    continue
                extracted = extract_fields(source, item.get("received_at") or "")
                conn.execute(
                    """UPDATE case_manager_judicial_messages
                       SET raw_body=?,institution=?,category=?,extracted_json=?,case_numbers_json=?,
                           analysis_json='{}',analysis_error='',analyzed_at='',updated_at=?
                       WHERE id=? AND workflow_status IN ('pending','suggested')""",
                    (
                        source,
                        extracted.get("institution") or item.get("institution") or "",
                        extracted.get("category") or item.get("category") or "",
                        _json(extracted),
                        _json(extracted.get("case_numbers") or []),
                        stamp,
                        int(item["id"]),
                    ),
                )
                repaired.append(int(item["id"]))
            conn.commit()
        return repaired

    async def _scan_once_unlocked(manual: bool = False) -> Dict[str, Any]:
        started = _now()
        with get_db() as conn:
            config = dict(conn.execute("SELECT * FROM case_manager_message_settings WHERE id=1").fetchone())
            cur = conn.execute("INSERT INTO case_manager_message_scan_runs(started_at,status) VALUES (?,'running')", (started,)); run_id = int(cur.lastrowid)
            conn.execute("UPDATE case_manager_message_settings SET last_scan_started_at=?,last_error='',updated_at=? WHERE id=1", (started,started)); conn.commit()
        if not config["enabled"] and not manual:
            return {"ok": True, "disabled": True}
        cursor_from = int(config["last_source_rowid"] or 0)
        processed_highwater = cursor_from
        scanned = candidates_count = auto_count = repaired_count = 0; error = ""
        try:
            # The private Mac currently runs Apple Command Line Tools Python 3.8,
            # where asyncio.to_thread() is not available yet. run_in_executor()
            # provides the same non-blocking database read behavior on 3.8+.
            loop = asyncio.get_running_loop()
            repaired_ids = await loop.run_in_executor(None, repair_saved_bodies)
            repaired_count = len(repaired_ids)
            # Re-run classification and matching, but never auto-create a
            # historical hearing or todo merely because its body was repaired.
            for message_id in repaired_ids:
                await analyze_saved(message_id, False)
            auto_count += outputs.process_saved_suggestions()
            with get_db() as conn:
                cutoff = (dt.datetime.now() - dt.timedelta(days=max(1, int(config["backfill_days"] or 90)))).isoformat(sep=" ")
                legacy_ignored = conn.execute(
                    """SELECT fingerprint,source_rowid FROM case_manager_message_fingerprints
                       WHERE disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3') AND source_rowid>0 AND received_at>=?
                       ORDER BY source_rowid LIMIT 1000""",
                    (cutoff,),
                ).fetchall()
            replay_ids = {int(row["source_rowid"]) for row in legacy_ignored}
            rows, highwater = await loop.run_in_executor(
                None,
                _message_rows,
                MESSAGE_DB,
                int(config["last_source_rowid"] or 0),
                not bool(config["initial_scan_completed"]),
                int(config["backfill_days"] or 90),
                tuple(replay_ids),
            )
            replay_seen = {int(item["source_rowid"]) for item in rows} & replay_ids
            # Missing or expired source messages cannot be reconsidered again.
            with get_db() as conn:
                for row in legacy_ignored:
                    if int(row["source_rowid"]) not in replay_seen:
                        conn.execute(
                            "UPDATE case_manager_message_fingerprints SET disposition=? WHERE fingerprint=? AND disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3')",
                            (IRRELEVANT_DISPOSITION, row["fingerprint"]),
                        )
                conn.commit()
            for item in rows:
                scanned += 1
                digest = fingerprint(item["body"], item["sender"], item["received_at"], item["source_guid"])
                with get_db() as conn:
                    known = conn.execute("SELECT disposition FROM case_manager_message_fingerprints WHERE fingerprint=?", (digest,)).fetchone()
                    if (known and not (int(item["source_rowid"]) in replay_ids and known["disposition"] in REPLAYABLE_IRRELEVANT_DISPOSITIONS)) or conn.execute("SELECT 1 FROM case_manager_judicial_messages WHERE fingerprint=? OR (source_guid<>'' AND source_guid=?)", (digest,item["source_guid"])).fetchone():
                        processed_highwater = max(processed_highwater, int(item["source_rowid"] or 0))
                        continue
                score = relevance_score(item["body"], item["sender"])
                if score < 45:
                    with get_db() as conn:
                        conn.execute("INSERT INTO case_manager_message_fingerprints(fingerprint,source_guid,source_rowid,received_at,disposition,created_at) VALUES (?,?,?,?,?,?) ON CONFLICT(fingerprint) DO UPDATE SET disposition=excluded.disposition WHERE disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3')", (digest,item["source_guid"],item["source_rowid"],item["received_at"],IRRELEVANT_DISPOSITION,_now())); conn.commit()
                    processed_highwater = max(processed_highwater, int(item["source_rowid"] or 0))
                    continue
                candidates_count += 1; stamp = _now(); extracted = extract_fields(item["body"], item["received_at"])
                with get_db() as conn:
                    conn.execute("DELETE FROM case_manager_message_fingerprints WHERE fingerprint=? AND disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3')", (digest,))
                    cur = conn.execute(
                        """INSERT INTO case_manager_judicial_messages(source_guid,source_rowid,fingerprint,sender,service,received_at,raw_body,institution,category,extracted_json,case_numbers_json,relevance_score,imported_scan_run_id,is_new,created_at,updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                        (item["source_guid"],item["source_rowid"],digest,item["sender"],item["service"],item["received_at"],item["body"],extracted["institution"],extracted["category"],_json(extracted),_json(extracted["case_numbers"]),score,run_id,stamp,stamp),
                    ); message_id = int(cur.lastrowid); conn.commit()
                delivery.discover_documents(message_id, item["body"], item.get("attachments") or [])
                analyzed = await analyze_saved(message_id, True)
                if analyzed.get("workflow_status") == "auto_written": auto_count += 1
                processed_highwater = max(processed_highwater, int(item["source_rowid"] or 0))
            await process_matched_documents()
            with get_db() as conn:
                for row in legacy_ignored:
                    conn.execute(
                        "UPDATE case_manager_message_fingerprints SET disposition=? WHERE fingerprint=? AND disposition IN ('irrelevant','irrelevant-v2','irrelevant-v3')",
                        (IRRELEVANT_DISPOSITION, row["fingerprint"]),
                    )
                conn.commit()
            completed = _now(); mtime = ""
            try: mtime = dt.datetime.fromtimestamp(MESSAGE_DB.stat().st_mtime).replace(microsecond=0).isoformat(sep=" ")
            except OSError: pass
            with get_db() as conn:
                conn.execute("""UPDATE case_manager_message_settings SET last_source_rowid=?,initial_scan_completed=1,last_scan_completed_at=?,last_success_at=?,last_error='',last_db_mtime=?,last_message_at=COALESCE((SELECT MAX(received_at) FROM case_manager_judicial_messages),'') ,updated_at=? WHERE id=1""", (highwater,completed,completed,mtime,completed))
                conn.execute("UPDATE case_manager_message_scan_runs SET completed_at=?,status='completed',scanned_count=?,candidate_count=?,auto_written_count=? WHERE id=?", (completed,scanned,candidates_count,auto_count,run_id)); conn.commit()
            return {"ok": True, "scanned": scanned, "candidates": candidates_count, "auto_written": auto_count, "repaired_count": repaired_count, "cursor_from": cursor_from, "cursor_to": highwater}
        except Exception as exc:
            error = str(exc)[:1000]; completed = _now()
            if "authorization denied" in error.lower() or "not authorized" in error.lower(): error = f"没有读取“信息”数据库的权限。请为 {full_disk_access_target()} 授予“完全磁盘访问权限”。"
            with get_db() as conn:
                conn.execute("UPDATE case_manager_message_settings SET last_source_rowid=MAX(last_source_rowid,?),last_scan_completed_at=?,last_error=?,updated_at=? WHERE id=1", (processed_highwater,completed,error,completed))
                conn.execute("UPDATE case_manager_message_scan_runs SET completed_at=?,status='failed',error=? WHERE id=?", (completed,error,run_id)); conn.commit()
            if manual: raise HTTPException(status_code=503, detail=error)
            return {"ok": False, "error": error}

    async def scan_once(manual: bool = False) -> Dict[str, Any]:
        # Startup scheduling and a user's “立即扫描” can occur at nearly the
        # same time. Serialize them so cursor and repair work never overlap.
        if scheduler["scan_lock"] is None:
            scheduler["scan_lock"] = asyncio.Lock()
        async with scheduler["scan_lock"]:
            return await _scan_once_unlocked(manual)

    def health() -> Dict[str, Any]:
        exists = stale = False
        permission_error = db_mtime = ""
        source_status = "unavailable"
        try:
            mtime = MESSAGE_DB.stat().st_mtime
            exists = True
            conn = sqlite3.connect(f"{MESSAGE_DB.as_uri()}?mode=ro", uri=True, timeout=2)
            try:
                # Verify the two required scan columns without loading any message text.
                row = conn.execute("SELECT date,is_from_me FROM message LIMIT 1").fetchone()
                # Opening the database can create an empty WAL even without changes.
                try:
                    wal = Path(f"{MESSAGE_DB}-wal").stat()
                    if wal.st_size:
                        mtime = max(mtime, wal.st_mtime)
                except OSError:
                    pass  # The optional log can disappear after a checkpoint.
            finally:
                conn.close()
            source_status = "empty" if row is None else "ready"
            db_mtime = dt.datetime.fromtimestamp(mtime).isoformat(sep=" ", timespec="seconds")
            stale = dt.datetime.now().timestamp() - mtime > 86400
        except (OSError, sqlite3.Error) as exc:
            # SQLite can hide the system's permission error behind SQLITE_CANTOPEN.
            error = exc
            if "unable to open database file" in str(exc).lower():
                try:
                    with MESSAGE_DB.open("rb"):
                        pass
                except OSError as cause:
                    error = cause
            permission_error = str(error)
            if isinstance(error, FileNotFoundError):
                exists = False
                source_status = "missing"
            elif isinstance(error, PermissionError) or any(reason in permission_error.lower() for reason in (
                    "authorization denied", "not authorized", "permission denied", "operation not permitted")):
                source_status = "permission"
        with get_db() as conn:
            config = dict(conn.execute("SELECT * FROM case_manager_message_settings WHERE id=1").fetchone())
            automation = {key: automation_enabled(conn, key) for key in ("sms_write", "sms_downloads")}
            counts = {row["workflow_status"]: row["count"] for row in conn.execute("SELECT workflow_status,count(*) AS count FROM case_manager_judicial_messages WHERE COALESCE(is_deleted,0)=0 GROUP BY workflow_status").fetchall()}
            new_row = conn.execute(
                """SELECT count(*) AS count,COALESCE(MAX(created_at),'') AS latest_at
                   FROM case_manager_judicial_messages
                   WHERE COALESCE(is_deleted,0)=0 AND COALESCE(is_new,0)=1"""
            ).fetchone()
        config["ai_model"] = effective_purpose_model("judicial_messages")
        config["ai_model_label"] = ai_config.ask_model_label(config["ai_model"])
        ai_ready = bool(config["ai_enabled"] and model_available(config["ai_model"]))
        return {
            "source_status": source_status, "permission_granted": source_status in ("ready", "empty"),
            "permission_error": permission_error, "database_exists": exists, "database_mtime": db_mtime,
            "source_stale": stale, "ai_ready": ai_ready, "counts": counts, "automation": automation,
            "new_count": int(new_row["count"] or 0), "latest_new_at": new_row["latest_at"] or "",
            "settings": {k: v for k, v in config.items() if k not in ("hmac_secret", "court_phone_suffix")},
            "python_executable": full_disk_access_target(), "messages_database": str(MESSAGE_DB),
        }

    @app.get("/api/case-manager/judicial-messages/status")
    def message_status(): return health()

    @app.get("/api/case-manager/judicial-messages/setup/iphone-switches")
    def iphone_switches(request: Request):
        require_local_matter_request(request)
        if (request.scope.get('stella.phone') or request.headers.get('x-stella-desktop') != '1'
                or request.headers.get('origin') not in (None, str(request.base_url).rstrip('/'))):
            raise HTTPException(403, "仅限本机 Stella 操作。")
        # Keep bodies inside SQLite. Don't recommend a subset based on
        # messages already selected by that phone's own enabled switches.
        checks = ','.join('instr(raw_body, ?) > 0' for _ in IPHONE_MESSAGE_WORDS)
        with get_db() as conn:
            rows = conn.execute(f"""SELECT {checks} FROM (
                SELECT raw_body FROM case_manager_judicial_messages
                WHERE is_deleted=0 AND workflow_status<>'ignored' AND raw_body<>''
                  AND service NOT LIKE 'manual-iphone-shortcut%'
                  AND service<>'manual-phone'
                ORDER BY id DESC LIMIT 200)""", IPHONE_MESSAGE_WORDS).fetchall()
        # At most 127 choices. Prefer the first rows in the editor on ties.
        # If even one notice falls outside the hints, avoid recommending a subset.
        matches = [frozenset(i for i, hit in enumerate(row) if hit) for row in rows]
        positions = ()
        if matches and all(matches):
            indices = range(len(IPHONE_MESSAGE_WORDS))
            positions = next(choice for size in range(1, len(indices) + 1)
                             for choice in combinations(indices, size)
                             if all(not hits.isdisjoint(choice) for hits in matches))
        return JSONResponse({"total": len(matches), "matched": sum(map(bool, matches)),
                             "positions": [i + 1 for i in positions]},
                            headers={"Cache-Control": "private, no-store"})

    @app.post("/api/case-manager/judicial-messages/setup/{action}")
    def message_setup(action: str, request: Request):
        if request.headers.get("origin") not in (None, str(request.base_url).rstrip("/")):
            raise HTTPException(403, "请在本机 Stella 中打开短信设置")
        require_local_matter_request(request)
        if sys.platform != "darwin":
            raise HTTPException(501, "仅支持在 Mac 上打开短信同步设置")

        if action == "enable":
            # The full settings form also replaces phone numbers, AI and sender preferences.
            with get_db() as conn:
                conn.execute("UPDATE case_manager_message_settings SET enabled=1,updated_at=? WHERE id=1", (_now(),))
                conn.commit()
            return {"ok": True}

        # Only fixed destinations and the server's own permission target are allowed.
        if action == "permissions":
            major = platform.mac_ver()[0].partition(".")[0]
            pane = "com.apple.preference.security" if major.isdigit() and int(major) < 13 else "com.apple.settings.PrivacySecurity.extension"
            args = [f"x-apple.systempreferences:{pane}?Privacy_AllFiles"]
            fallback = "请手动打开“系统设置”→“隐私与安全性”→“完全磁盘访问权限”。"
        elif action == "reveal":
            target = Path(full_disk_access_target())
            if not target.is_absolute() or not target.exists():
                raise HTTPException(404, "找不到需要授权的程序，请重新启动 Stella 后再试。")
            args = ["-R", str(target)]
            fallback = "请复制程序路径，在添加程序时按 ⇧⌘G 粘贴路径。"
        elif action == "messages":
            args = ["/System/Applications/Messages.app"]
            fallback = "请在 Mac 上手动打开“信息”应用。"
        else:
            raise HTTPException(400, "不支持此短信设置操作")
        try:
            subprocess.run(["/usr/bin/open", *args], check=True, capture_output=True, timeout=5)
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(500, "未能自动打开。" + fallback) from exc
        return {"ok": True}

    @app.get("/api/case-manager/judicial-messages/settings")
    def get_message_settings(): return settings()

    @app.post("/api/case-manager/judicial-messages/import-preview")
    async def preview_manual_message(request: Request):
        """Read a bounded text/image input without writing messages or case records."""
        if "x-stella-recognition-agent" in request.headers:
            raise HTTPException(409, "请刷新页面，从下方“确认导入并分析”选择智能体。")
        form = await request.form()
        text = str(form.get('text') or '')
        source = 'manual-text'
        upload = form.get('file')
        if upload and hasattr(upload, 'read'):
            raw = await upload.read(8 * 1024 * 1024 + 1)
            await upload.close()
            if len(raw) > 8 * 1024 * 1024:
                raise HTTPException(413, '导入文件不能超过 8MB')
            suffix = Path(upload.filename or '').suffix.lower()
            if suffix == '.txt':
                try:
                    text = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
                except UnicodeError:
                    raise HTTPException(400, '请使用 UTF-8 或 UTF-16 编码的文本文件')
                source = 'manual-text'
            elif suffix in {'.png', '.jpg', '.jpeg', '.webp'}:
                from PIL import Image
                from io import BytesIO
                try:
                    with Image.open(BytesIO(raw)) as image:
                        if image.width * image.height > 20_000_000:
                            raise ValueError('image size')
                        image.verify()
                except Exception:
                    raise HTTPException(400, '请选择有效且不超过 2000 万像素的短信截图')
                from .court_directory import ocr_image_bytes
                text = await run_in_threadpool(ocr_image_bytes, raw)
                source = 'manual-image'
            else:
                raise HTTPException(400, '请选择 TXT 文本或 PNG、JPEG、WebP 截图')
        text = text.strip()
        if not text or len(text) > 100_000:
            raise HTTPException(400, '未识别到文字，或文字超过 10 万字；请检查后重新导入')
        return {'text': text, 'source': source, 'requires_confirmation': True}

    pending_imports = set()

    @app.post("/api/case-manager/judicial-messages/import")
    async def import_manual_message(request: Request):
        if request.headers.get('content-type', '').split(';', 1)[0].lower() != 'application/json':
            raise HTTPException(415, '请使用应用中的确认导入操作')
        body = await request.json()
        text = str(body.get('text') or '').strip()
        sender = str(body.get('sender') or '').strip()
        received = str(body.get('received_at') or '').strip()
        if body.get('confirmed') is not True or not text or len(text) > 100_000 or len(sender) > 100:
            raise HTTPException(400, '请核对短信内容后确认导入')
        if received:
            try:
                received = dt.datetime.fromisoformat(received).isoformat(timespec='seconds')
            except ValueError:
                raise HTTPException(400, '接收时间格式不正确；不确定时请留空')
        source = 'manual-image' if body.get('source') == 'manual-image' else 'manual-text'
        checksum = fingerprint(text, sender, received, 'manual-v1')
        agent = recognition_agent(request, "sms")
        with get_db() as conn:
            row = conn.execute('SELECT id FROM case_manager_judicial_messages WHERE fingerprint=?', (checksum,)).fetchone()
            if row:
                return {'ok': True, 'duplicate': True, 'id': row['id']}
        if checksum in pending_imports:
            raise HTTPException(409, '该短信正在分析，请勿重复导入。')
        extracted = extract_fields(text, received, allow_inferred_year=bool(received))
        if agent:
            # Analyze before inserting so a failed or revoked request remains retryable.
            # No open database transaction spans the model call.
            pending_imports.add(checksum)
            try:
                analysis = await _analyze_manual_sms(agent, text, extracted)
            finally:
                pending_imports.discard(checksum)
            extracted["summary"] = analysis["summary"]
            if not extracted.get("institution"):
                extracted["institution"] = analysis.get("institution", "")
            match = match_sms(extracted, text)
            if extracted.get("category") == "其他重要通知":
                extracted["category"] = ""
        stamp = _now()
        with get_db() as conn:
            cursor = conn.execute('''INSERT OR IGNORE INTO case_manager_judicial_messages
                (source_guid,fingerprint,sender,service,received_at,raw_body,institution,category,
                 extracted_json,case_numbers_json,relevance_score,is_new,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,1,?,?)''',
                ('manual:' + checksum, checksum, sender, source, received, text,
                 extracted.get('institution', ''), extracted.get('category', ''), _json(extracted),
                 _json(extracted.get('case_numbers', [])), relevance_score(text, sender), stamp, stamp))
            if not cursor.rowcount:
                existing = conn.execute('SELECT id FROM case_manager_judicial_messages WHERE fingerprint=?', (checksum,)).fetchone()
                return {'ok': True, 'duplicate': True, 'id': existing['id']}
            message_id = cursor.lastrowid
            if agent:
                store_analysis(conn, message_id, extracted, match, analysis, agent.name)
            conn.commit()
        # Manual imports never create calendar entries or automatically link a case.
        if agent:
            delivery.discover_documents(message_id, text)
        else:
            await analyze_saved(message_id, False)
        return {'ok': True, 'duplicate': False, 'id': message_id}

    @app.put("/api/case-manager/judicial-messages/settings")
    async def save_message_settings(request: Request):
        body = await request.json(); stamp = _now()
        from .platform_capabilities import enabled
        if not enabled('messages_sync'):
            body['enabled'] = False
        interval = max(60, min(int(body.get("poll_interval_seconds") or 300), 3600))
        backfill = max(1, min(int(body.get("backfill_days") or 90), 3650))
        # Omission preserves inheritance and later edits in AI API 管理. An explicit
        # empty selection means "follow default", even when the effective IDs match.
        model = effective_purpose_model("judicial_messages")
        change_model = False
        if "ai_model" in body:
            if not isinstance(body["ai_model"], str):
                raise HTTPException(400, "请选择分析模型或跟随默认模型")
            choice = body["ai_model"].strip()
            policy = _sms_model_policy(model)
            change_model = choice != policy["selected"]
            if change_model:
                if callbacks.get("require_management"):
                    callbacks["require_management"](request)
                if choice and not any(item["value"] == choice for group in policy["groups"] for item in group["models"]):
                    raise HTTPException(400, "此模型已隐藏或服务未配置，请重新选择或在 AI API 管理中调整")
                model = choice or policy["default_model"]
        recipient_phones: List[str] = []
        suffix = str(body['court_phone_suffix']).strip().upper() if 'court_phone_suffix' in body else None
        if suffix and not re.fullmatch(r'[0-9]{4}', suffix):
            raise HTTPException(status_code=400, detail='手机号后四位须为四位数字')
        for raw in body.get("recipient_phones") or []:
            phone = re.sub(r"\D", "", _norm(raw))
            if phone and not re.fullmatch(r"1\d{10}", phone):
                raise HTTPException(status_code=400, detail=f"收件手机号格式不正确：{raw}")
            if phone and phone not in recipient_phones:
                recipient_phones.append(phone)
        if len(recipient_phones) > 3:
            raise HTTPException(status_code=400, detail='最多设置三个收件手机号，请删除多余号码后保存')
        with get_db() as conn:
            if suffix is not None:
                conn.execute('UPDATE case_manager_message_settings SET court_phone_suffix=? WHERE id=1', (suffix,))
            conn.execute("UPDATE case_manager_message_settings SET enabled=?,poll_interval_seconds=?,backfill_days=?,ai_enabled=?,ai_model=?,recipient_phones_json=?,updated_at=? WHERE id=1", (1 if body.get("enabled", True) else 0,interval,backfill,1 if body.get("ai_enabled", True) else 0,model,_json(recipient_phones),stamp))
            if "trusted_senders" in body:
                conn.execute("DELETE FROM case_manager_trusted_senders")
                for item in body.get("trusted_senders") or []:
                    sender = _norm(item.get("sender"))
                    if sender: conn.execute("INSERT INTO case_manager_trusted_senders(sender,institution,verified,created_at,updated_at) VALUES (?,?,?,?,?)", (sender,_norm(item.get("institution")),1 if item.get("verified") else 0,stamp,stamp))
            conn.commit()
        if change_model:
            prefs = ai_config.load_ai_prefs()
            purposes = dict(prefs.get("purpose_models") or {})
            if choice:
                purposes["judicial_messages"] = choice
            else:
                purposes.pop("judicial_messages", None)
            ai_config.save_ai_prefs({**prefs, "purpose_models": purposes})
        return {"ok": True, "settings": settings()}

    register_inbox_routes(app, get_db)

    register_document_routes(app, delivery, get_message=get_message, process_document=process_document)
    register_verification_routes(app, delivery)

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/open")
    def open_message_document(message_id: int, document_id: int):
        item = next(
            (row for row in delivery.document_rows(message_id) if int(row["id"]) == document_id),
            None,
        )
        if not item:
            raise HTTPException(status_code=404, detail="文书任务不存在")
        path = item.get("absolute_path") if item["status"] == "archived" else item.get("staging_path")
        if not path or not Path(path).is_file():
            raise HTTPException(status_code=404, detail="文书文件当前不可用")
        if sys.platform != "darwin":
            raise HTTPException(status_code=501, detail="当前系统不支持 Finder 打开")
        subprocess.Popen(["open", "-R", path])
        return {"ok": True}

    def preservation_draft(message, *, scan=False):
        if message["is_deleted"] or message["workflow_status"] == "ignored":
            return {}
        with get_db() as conn:
            paths = {doc["id"]: source_path(conn, doc, JUDICIAL_STAGING_DIR) for doc in message["documents"]}
        for doc in message["documents"]:
            doc["preservation_available"] = bool(doc["sha256"] and paths[doc["id"]])
        return preservation_suggestion(
            message, message["documents"], scan=scan,
            resolve_path=lambda doc: paths[doc["id"]] if doc["preservation_available"] else None,
        )

    @app.get("/api/case-manager/judicial-messages/{message_id}")
    def message_detail(message_id: int, request: Request = None):
        message = get_message(message_id)
        if request is None or any(link["target_type"] == "preservation" for link in message["links"]):
            return message
        try:
            require_local_matter_request(request)
        except HTTPException:
            # Remote clients can still read SMS details, but never inspect host files.
            return message
        draft = preservation_draft(message)
        message["preservation_suggestion"] = draft
        if draft.get("detected"):
            if message["workflow_status"] != "confirmed" and message["category"] in (
                    "", "材料或电子送达", "裁判文书送达", "其他重要通知"):
                message["category"] = "保全/执行"
            if draft["document_ids"]:
                message["default_destinations"].append("preservation")
        return message

    @app.post("/api/case-manager/judicial-messages/{message_id}/preservation-scan")
    def scan_preservation_documents(message_id: int, request: Request):
        require_local_matter_request(request)
        return {"preservation_suggestion": preservation_draft(get_message(message_id), scan=True)}

    @app.post("/api/case-manager/judicial-messages/scan")
    async def scan_messages(): return await scan_once(True)

    @app.post("/api/case-manager/judicial-messages/{message_id}/reanalyze")
    async def reanalyze_message(message_id: int): return await analyze_saved(message_id, True)

    @app.post("/api/case-manager/judicial-messages/{message_id}/confirm")
    async def confirm_message(message_id: int, request: Request):
        body = await request.json(); case_id = int(body.get("case_id") or 0); category = _norm(body.get("category")); destinations = body.get("destinations") or []
        if not case_id or category not in CATEGORIES:
            raise HTTPException(status_code=400, detail="请选择案件及短信类别")
        wants_preservation = "preservation" in destinations
        if wants_preservation:
            require_local_matter_request(request)

        def confirmable_message(conn):
            row = conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=?", (message_id,)).fetchone()
            if not row or row["is_deleted"] or row["workflow_status"] == "ignored":
                raise HTTPException(status_code=404, detail="短信不存在")
            if row["matched_case_id"] and row["matched_case_id"] != case_id and (wants_preservation or conn.execute(
                """SELECT 1 FROM case_manager_message_links WHERE message_id=?
                   UNION ALL SELECT 1 FROM case_manager_message_documents WHERE message_id=? AND status='archived' LIMIT 1""",
                (message_id, message_id),
            ).fetchone()):
                raise HTTPException(status_code=409, detail="这条短信已写入或归档至其他案件，请核对关联案件")
            return dict(row)

        def commit_outputs(records=(), source_hashes=None):
            stamp = _now()
            with get_db() as conn:
                conn.execute("BEGIN IMMEDIATE")
                row = confirmable_message(conn)
                if records and preservation_links(conn, message_id):
                    return []
                if destinations:
                    links = outputs.create_outputs(conn, row, case_id, category, destinations, body.get("fields") or {}, "manual")
                    if records:
                        ids = {i for record in records for i in record["document_ids"]}
                        paths = checked_sources(conn, message_id, case_id, ids, source_hashes,
                                                JUDICIAL_STAGING_DIR, archived_only=True)
                        title = conn.execute("SELECT title FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()[0]
                        written = set()
                        for record in records:
                            sources = [paths[i] for i in record["document_ids"]]
                            item_id = callbacks["save_sms_preservation"](
                                conn, {**record, "case_id": case_id, "title": title}, sources,
                            )
                            if item_id in written:
                                continue
                            written.add(item_id)
                            conn.execute("""INSERT INTO case_manager_message_links
                                (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                                VALUES (?,?,?,?,'manual',?,?)""",
                                (message_id, case_id, preservation_target(item_id), item_id, stamp, stamp))
                            links.append({"target_type": "preservation", "target_id": item_id})
                    conn.execute(
                        """UPDATE case_manager_judicial_messages SET matched_case_id=?,category=?,workflow_status='confirmed',
                           decision_mode='manual',confirmed_at=?,updated_at=? WHERE id=?""",
                        (case_id, category, stamp, stamp, message_id),
                    )
                else:
                    case = conn.execute("SELECT 1 FROM case_manager_cases WHERE id=? AND COALESCE(source_status,'active')='active'", (case_id,)).fetchone()
                    if row["matched_case_id"] != case_id or not case:
                        raise HTTPException(status_code=400, detail="请选择写入目标，或先确认关联案件")
                    links = []
                conn.commit()
            return links

        def confirm_local_preservations():
            # Archive only explicitly selected, already downloaded originals.
            # The existing archive is durable even when the later batch fails.
            records = confirmed_records(body.get("preservation_records"))
            ids = {i for record in records for i in record["document_ids"]}
            hashes = body.get("preservation_document_hashes", {})
            with callbacks["preservation_sync_lock"]():
                with case_folder_lock:
                    with get_db() as conn:
                        confirmable_message(conn)
                        if preservation_links(conn, message_id):
                            return []
                        if not conn.execute("""SELECT 1 FROM case_manager_cases
                                WHERE id=? AND COALESCE(source_status,'active')='active'""", (case_id,)).fetchone():
                            raise HTTPException(404, "关联案件不存在或已结案")
                    if not delivery.case_folder_available(case_id):
                        raise HTTPException(409, "请先在案件信息中绑定可用的本地文件夹，再重试写入财产保全")
                    with get_db() as conn:
                        checked_sources(conn, message_id, case_id, ids, hashes, JUDICIAL_STAGING_DIR)
                    for doc_id in sorted(ids):
                        delivery.archive_document(doc_id, case_id, preservation_hash=hashes[str(doc_id)])
                    links = commit_outputs(records, hashes)
                for link in links:
                    if link["target_type"] == "preservation":
                        outputs.sync_output_calendar("preservation", link["target_id"])
            return links

        async def run_confirmation():
            yield {"stage": "writing"}
            links = await run_in_threadpool(confirm_local_preservations) if wants_preservation else commit_outputs()
            yield {"stage": "syncing"}
            for link in links:
                if link["target_type"] in {"hearing","todo"}:
                    outputs.sync_output_calendar(link["target_type"], link["target_id"])
            documents = [] if wants_preservation else list(delivery.document_rows(message_id))
            total = len(documents)
            failures = []
            yield {"stage": "documents", "completed": 0, "total": total}
            for index, document in enumerate(documents):
                document_id = int(document["id"])
                with get_db() as conn:
                    current = conn.execute("SELECT status FROM case_manager_message_documents WHERE id=?", (document_id,)).fetchone()
                try:
                    if current and current["status"] in {"discovered", "failed", "needs_login"}:
                        await process_document(document_id, case_id)
                    elif current and current["status"] in {"waiting_confirmation", "downloaded", "verified"}:
                        delivery.archive_document(document_id, case_id)
                except HTTPException as exc:
                    failures.append({"id": document_id, "error": str(exc.detail)[:1000]})
                yield {"stage": "documents", "completed": index + 1, "total": total}
            # A generic delivery URL may reveal a preservation notice only after download.
            # Offer the draft for review without writing a new destination on this pass.
            message = await run_in_threadpool(message_detail, message_id, request) if documents else get_message(message_id)
            yield {"stage": "done", "ok": True, "message": message, "document_failures": failures}

        if request.query_params.get("stream") == "1":
            async def stream():
                try:
                    async for event in run_confirmation():
                        yield json.dumps(event, ensure_ascii=False) + "\n"
                except Exception as exc:
                    yield json.dumps({"stage": "error", "message": str(getattr(exc, "detail", "") or "处理失败，请查看短信状态后重试")}, ensure_ascii=False) + "\n"
            return StreamingResponse(stream(), media_type="application/x-ndjson")
        result = None
        async for result in run_confirmation():
            pass
        return {"ok": True, "message": result["message"], "document_failures": result["document_failures"]}

    register_ignore_routes(app, get_db)

    @app.post("/api/case-manager/judicial-messages/{message_id}/undo")
    def undo_auto_message(message_id: int):
        with get_db() as conn:
            message = conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=?", (message_id,)).fetchone()
            if not message or message["workflow_status"] != "auto_written": raise HTTPException(status_code=400, detail="只能撤销短信自动创建且尚未修改的记录")
            if any(key[0] == message_id for key in active_document_downloads) or conn.execute(
                "SELECT 1 FROM case_manager_message_documents WHERE message_id=? AND status='archived' LIMIT 1", (message_id,),
            ).fetchone():
                raise HTTPException(status_code=409, detail="文书正在下载或已归档，请在文书列表中处理")
            links = [dict(row) for row in conn.execute("SELECT * FROM case_manager_message_links WHERE message_id=? AND creation_mode='auto'", (message_id,)).fetchall()]
            tables = {"hearing":"case_manager_hearings","todo":"case_manager_todos","ledger":"research_case_ledgers"}
            for link in links:
                table = tables.get(link["target_type"])
                if not table: raise HTTPException(status_code=409, detail="该短信包含不能自动撤销的记录")
                target = conn.execute(f"SELECT updated_at FROM {table} WHERE id=?", (link["target_id"],)).fetchone()
                if target and _norm(target["updated_at"]) != _norm(link["target_created_at"]): raise HTTPException(status_code=409, detail="自动创建的记录已被人工修改，请在对应列表中处理")
            for link in links:
                callbacks["delete_calendar_sync_record"](link["target_type"],link["target_id"])
                if link["target_type"] == "hearing": conn.execute("DELETE FROM research_case_ledgers WHERE source_type='case_manager_hearing' AND source_id=?", (link["target_id"],))
                conn.execute(f"DELETE FROM {tables[link['target_type']]} WHERE id=?", (link["target_id"],))
            conn.execute("DELETE FROM case_manager_message_links WHERE message_id=?", (message_id,))
            conn.execute("UPDATE case_manager_judicial_messages SET workflow_status='suggested',decision_mode='manual',matched_case_id=NULL,confirmed_at='',updated_at=? WHERE id=?", (_now(),message_id)); conn.commit()
        return {"ok":True,"message":get_message(message_id)}

    async def scheduler_loop() -> None:
        await asyncio.sleep(5)
        while True:
            try: await scan_once(False)
            except Exception as exc: print(f"[judicial-messages] scan failed: {exc}")
            with get_db() as conn: interval = int(conn.execute("SELECT poll_interval_seconds FROM case_manager_message_settings WHERE id=1").fetchone()[0] or 300)
            await asyncio.sleep(max(60,min(interval,3600)))

    @app.on_event("startup")
    async def start_message_scheduler():
        from .platform_capabilities import enabled
        if not enabled('messages_sync'): return
        if os.environ.get("JUDICIAL_SMS_SCHEDULER_DISABLED") == "1": return
        if scheduler["task"] is None or scheduler["task"].done(): scheduler["task"] = asyncio.create_task(scheduler_loop())

    @app.on_event("shutdown")
    async def stop_message_scheduler():
        if scheduler["task"]: scheduler["task"].cancel(); scheduler["task"] = None

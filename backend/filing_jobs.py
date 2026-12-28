"""Filing job storage, revision checks, stage history and progress views."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException

from .filing_causes import _case_terms, _normalise_cause
from .filing_documents import AI_EXTRACTION_TIMEOUT_SECONDS, _civil_case_name, _generate_case_short_title
from .filing_materials import _package_notices
from .filing_parties import _dedupe_agents
from .filing_profiles import (
    _default_agent_phones, _execution_agent_address_default, _execution_payment_phone_default, _filing_phones,
)
from .filing_values import _json, _loads, _norm, _now


MATERIAL_DESTINATIONS = {
    "complaint": ("民事起诉状", "立案信息 · 起诉状"),
    "evidence_index": ("证据目录", "立案材料 · 证据目录"),
    "evidence": ("证据材料", "立案材料 · 证据"),
    "identity": ("当事人主体资格证明", "立案材料 · 身份/主体资格"),
    "service_address": ("送达地址确认书", "立案材料 · 其他材料"),
    "service_address_online": ("送达地址确认书（官网在线生成）", "在线表单 · 送达地址确认书"),
    "authority": ("授权委托书", "立案材料 · 代理材料"),
    "lawyer_certificate": ("律师执业证", "立案材料 · 代理材料"),
    "law_firm_letter": ("律师事务所函", "立案材料 · 代理材料"),
    "agent_identity": ("代理人身份证明", "立案材料 · 代理材料"),
    "other": ("待律师确认", "立案材料 · 待确认"),
}
COURT_UI_FLOW = (
    {"id": "pick_case_type", "title": "选择案件类型", "action": "民事一审", "selector_hint": ".fd-children-item.fd-children-blue"},
    {"id": "select_court", "title": "选择受诉法院与立案类型", "action": "按已确认的法院、民事一审继续"},
    {"id": "basic_info", "title": "填写基本立案信息", "action": "填入案由、案件名称、诉讼请求与标的"},
    {"id": "materials", "title": "上传诉讼材料", "action": "按材料映射顺序上传锁定文件"},
    {"id": "parties", "title": "核对并补全当事人", "action": "以官网对起诉状的回填结果为基础校正"},
    {"id": "agent", "title": "填写代理人", "action": "按已确认的代理权限填写"},
    {"id": "service_address", "title": "生成送达地址确认书", "action": "在官网在线生成并由律师核对"},
    {"id": "review", "title": "提交前总核对", "action": "核对所有字段和材料，不点击提交"},
    {"id": "final_hold", "title": "停在提交立案申请前", "action": "暂停，交由律师完成最终提交", "terminal": True},
)
INTERRUPTED_API_STAGES = {
    "api_creating_draft": "api_create_draft",
    "api_writing_basic_info": "api_basic_info",
    "api_running_ocr": "api_ocr",
    "api_writing_parties": "api_parties",
    "api_writing_agent": "api_agent",
    "api_uploading_materials": "api_materials",
    "api_generating_service_address": "api_service_address",
}


def _ensure_schema(get_db: Callable[[], Any]) -> None:
    with get_db() as conn:
        conn.executescript("""
          CREATE TABLE IF NOT EXISTS automated_filing_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_path TEXT NOT NULL, real_path TEXT NOT NULL UNIQUE, folder_name TEXT DEFAULT '',
              status TEXT NOT NULL DEFAULT 'draft', facts_json TEXT DEFAULT '{}', materials_json TEXT DEFAULT '[]',
            warnings_json TEXT DEFAULT '[]', ai_json TEXT DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, confirmed_at TEXT DEFAULT ''
          );
          CREATE TABLE IF NOT EXISTS automated_filing_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL, stage TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'done', message TEXT DEFAULT '', detail_json TEXT DEFAULT '{}', created_at TEXT NOT NULL,
            FOREIGN KEY(job_id) REFERENCES automated_filing_jobs(id) ON DELETE CASCADE
          );
          CREATE INDEX IF NOT EXISTS idx_automated_filing_events_job ON automated_filing_events(job_id,id DESC);
          CREATE TABLE IF NOT EXISTS automated_filing_agent_profiles (
            name TEXT PRIMARY KEY, document_type TEXT DEFAULT '居民身份证', document_number TEXT DEFAULT '',
            practice_number TEXT DEFAULT '', law_firm TEXT DEFAULT '', mobile TEXT DEFAULT '',
            updated_at TEXT NOT NULL
          );
          CREATE TABLE IF NOT EXISTS automated_filing_service_contacts (
            mobile TEXT NOT NULL, address TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY(mobile,address)
          );
          CREATE TABLE IF NOT EXISTS automated_filing_legal_rep_phones (
            mobile TEXT NOT NULL PRIMARY KEY, note TEXT DEFAULT '', updated_at TEXT NOT NULL
          );
          CREATE TABLE IF NOT EXISTS automated_filing_lawyer_certificates (
            id INTEGER PRIMARY KEY AUTOINCREMENT, agent_name TEXT NOT NULL, file_path TEXT NOT NULL UNIQUE,
            file_name TEXT NOT NULL, updated_at TEXT NOT NULL
          );
          CREATE TABLE IF NOT EXISTS automated_filing_cause_dict (
            cause TEXT NOT NULL, cause_code TEXT NOT NULL, group_code TEXT DEFAULT '',
            source TEXT DEFAULT 'official', updated_at TEXT NOT NULL,
            PRIMARY KEY(cause,cause_code)
          );
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(automated_filing_jobs)").fetchall()}
        if "ai_json" not in columns:
            conn.execute("ALTER TABLE automated_filing_jobs ADD COLUMN ai_json TEXT DEFAULT '{}'")
        # The case-management tables predate online filing's full party form.
        # Keep its extra fields in a forward-compatible JSON column so a later
        # filing can restore them without discarding the existing manager data.
        for table in ("case_manager_clients", "case_manager_opponents"):
            try:
                columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
                if columns and "filing_profile_json" not in columns:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN filing_profile_json TEXT DEFAULT '{{}}'")
            except Exception:
                pass
        conn.commit()


def _event(conn: Any, job_id: int, stage: str, message: str, detail: Any = None, status: str = "done") -> None:
    conn.execute("INSERT INTO automated_filing_events(job_id,stage,status,message,detail_json,created_at) VALUES(?,?,?,?,?,?)",
                 (job_id, stage, status, message, _json(detail or {}), _now()))


def _latest_api_events(conn: Any, job_id: int) -> dict:
    """History is paginated, but the state of each stage must never be truncated."""
    result = {}
    for row in conn.execute("""SELECT * FROM automated_filing_events WHERE id IN (
            SELECT MAX(id) FROM automated_filing_events WHERE job_id=? AND stage LIKE 'api_%' GROUP BY stage
        )""", (job_id,)):
        event = dict(row)
        event["detail"] = _loads(event.pop("detail_json", "{}"), {})
        result[event["stage"]] = event
    return result


def _changed_civil_stages(old: dict, new: dict, before: list, after: list) -> set:
    def changes(*keys):
        return any((old.get(key) or "") != (new.get(key) or "") for key in keys)

    def files(items, category=None):
        return {(item.get("path"), item.get("category"), item.get("size_bytes"), item.get("mtime_ns"))
                for item in items if item.get("selected") and (not category or item.get("category") == category)}

    stages = set()
    if changes("case_name", "cause", "claim_amount", "lawsuit_request", "facts_reason"):
        stages.add("api_basic_info")
    if changes("party_details"):
        stages.update(("api_parties", "api_agent"))
    if changes("representation_mode", "agents"):
        stages.add("api_agent")
    if (changes("service_contact") or files(before, "service_address_online") != files(after, "service_address_online")
            or files(before, "service_address") != files(after, "service_address")):
        stages.add("api_service_address")
    if files(before) != files(after):
        stages.add("api_materials")
    if files(before, "complaint") != files(after, "complaint"):
        stages.update(("api_ocr", "api_parties", "api_agent"))
    return stages


def _invalidate_civil_steps(conn: Any, job_id: int, stages: set, *, agent_only: bool = False) -> None:
    if stages:
        latest = _latest_api_events(conn, job_id)
        for stage in sorted(stages):
            previous = latest.get(stage, {})
            if previous.get("status") == "done" or (not agent_only and previous.get("detail", {}).get("agent_only")):
                _event(conn, job_id, stage, "本地资料已更新，等待重新核对", {"agent_only": agent_only}, status="pending")
                if not agent_only:
                    conn.execute("""UPDATE automated_filing_jobs SET status='api_draft_created'
                                    WHERE id=? AND status='api_service_address_generated'""", (job_id,))


def _complete_agent_sync(conn, job_id, stage, message, detail):
    # A partial repair cannot finish an unrelated or previously incomplete stage.
    event = _latest_api_events(conn, job_id).get(stage, {})
    if event.get("status") == "pending" and event["detail"].get("agent_only"):
        _event(conn, job_id, stage, message, detail)
    else:
        _event(conn, job_id, "sync_agent" if stage == "api_agent" else "sync_agent_materials", message, detail)


def _with_library_certificates(conn: Any, materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Refresh the library inventory without selecting new, unreviewed files."""
    rows = conn.execute("SELECT agent_name,file_path,file_name FROM automated_filing_lawyer_certificates").fetchall()
    old = {str(item.get("path")): item for item in materials if item.get("persistent")}
    result = [item for item in materials if not item.get("persistent")]
    for row in rows:
        path = Path(row["file_path"])
        if not path.is_file():
            continue
        result.append({"name": row["file_name"], "path": str(path), "relative_path": "默认律师执业证库",
                       "category": "lawyer_certificate", "label": "律师执业证",
                       "destination": MATERIAL_DESTINATIONS["lawyer_certificate"][1],
                       "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns, "readable": True,
                       "excluded_by_user": bool(old.get(str(path), {}).get("excluded_by_user")),
                       "included_by_user": bool(old.get(str(path), {}).get("included_by_user")),
                       "selected": bool(old.get(str(path), {}).get("selected", False)),
                       **({"official_slot": old[str(path)]["official_slot"]} if old.get(str(path), {}).get("official_slot") else {}),
                       "agent_name": row["agent_name"], "persistent": True})
    return result


def _clear_changed_execution_document_issues(facts: dict, prior: dict) -> None:
    state = facts.get("execution_run") or {}
    issues = state.get("issues") or []
    if not issues:
        return

    def evidence(snapshot, role, index, field):
        parties = snapshot.get(role) or []
        party = parties[index] if 0 <= index < len(parties) else {}
        if not isinstance(party, dict):
            return ()
        holder = (party.get("legal_representative") or {}) if field == "legal_representative" else party
        if not isinstance(holder, dict):
            return ()
        return (party.get("name"), holder.get("name"), holder.get("document_type"),
                holder.get("document_number"), holder.get("document_candidates") or [])

    remaining = []
    for item in issues:
        role, index, field = item.get("role"), item.get("index"), item.get("field")
        if (role in {"applicants", "respondents"} and isinstance(index, int)
                and field in {"document_type", "document_number", "legal_representative"}
                and evidence(facts, role, index, field) != evidence(prior, role, index, field)):
            continue
        remaining.append(item)
    if len(remaining) != len(issues):
        facts["execution_run"] = {**state, "issues": remaining, "message": (
            remaining[0]["message"] if remaining else "证件资料已更新，可继续写入官网草稿")}


def _execution_revision(row: Any) -> str:
    facts = _loads(row["facts_json"], {})
    if isinstance(facts, dict):
        for key in ("case_short_name", "case_short_name_for"):
            facts.pop(key, None)
    return hashlib.sha256(_json([facts, row['materials_json'], row['ai_json'], row['status']]).encode()).hexdigest()


def _workbuddy_job(row) -> bool:
    """The server assigns this namespace. It survives manual field edits and retries."""
    return str(row["real_path"]).startswith(("workbuddy:", "execution:workbuddy:", "codex:", "execution:codex:", "kimi:", "execution:kimi:", "harness:", "execution:harness:"))


def _job_dict(conn: Any, row: Any, *, recover_reason: bool = False) -> dict[str, Any]:
    if not row:
        raise HTTPException(status_code=404, detail="自动化立案任务不存在")
    value = dict(row)
    value['revision'] = _execution_revision(row)
    value["facts"] = _loads(value.pop("facts_json", "{}"), {})
    value["facts"]["filing_kind"] = "execution" if str(value.get("real_path") or "").startswith("execution:") else "civil"
    if isinstance(value["facts"], dict):
        value["facts"]["cause"] = _normalise_cause(value["facts"].get("cause"))
        value["facts"]["case_kind"] = _case_terms(value["facts"].get("cause"))["case_kind"]
        value["facts"]["case_terms"] = _case_terms(value["facts"].get("cause"))
        if value["facts"]["filing_kind"] == "execution":
            from .execution_court import (
                execution_case_name, execution_document_matches, execution_draft_facts, execution_payment_account_key,
            )
            from .execution_filing import normalize_execution_payment_account

            facts = value["facts"] = execution_draft_facts(value["facts"])
            value["execution_document_matches"] = execution_document_matches(facts)
            value["suggested_case_name"] = execution_case_name(facts)
            value["suggested_payment_contact_phone"] = _execution_payment_phone_default(conn, facts)
            value["suggested_agent_address"] = _execution_agent_address_default(conn)
            if isinstance(facts.get("payment_account"), dict):
                account = normalize_execution_payment_account(facts["payment_account"])
                result = (facts.get("execution_run") or {}).get("payment_account") or {}
                applicants = facts.get("applicants") or []
                account_key = execution_payment_account_key({**account, "source_conflict": facts.get("payment_account_source_conflict")},
                                                            applicants[0] if len(applicants) == 1 else None)
                if account_key and result.get("account_key") == account_key and result.get("bank_name"):
                    account["bank_name"] = result["bank_name"]
                if account["bank_name"]:
                    facts["payment_account"]["bank_name"] = account["bank_name"]
        else:
            if (_workbuddy_job(row) and value.get("status") == "review_ready" and not value.get("confirmed_at")
                    and not value["facts"].get("api_draft_id") and not _norm(value["facts"].get("case_name"))):
                # Previously returned drafts get a review value, without writing during a GET.
                title = _civil_case_name(value["facts"])
                if title:
                    value["facts"]["case_name"] = title
                    value["defaulted_case_name"] = True
            agents = _dedupe_agents(value["facts"].get("agents"))
            if agents:
                value["facts"]["agents"] = agents
                value["facts"]["agent"] = agents[0]
    _filing_phones(value["facts"])
    value["defaulted_agent_phones"] = _default_agent_phones(conn, value["facts"])
    value["materials"] = _with_library_certificates(conn, _loads(value.pop("materials_json", "[]"), []))
    if value["facts"]["filing_kind"] == "execution":
        from .execution_court import execution_preflight, execution_property_matches

        if recover_reason:
            from .execution_filing import recover_execution_reason

            recover_execution_reason(value["facts"], value["materials"])
        value["execution_preflight"] = execution_preflight(value["facts"], value["materials"],
                                                            agent_address_default=value["suggested_agent_address"])
        value["execution_property_matches"] = execution_property_matches(value["facts"], value["materials"])
    value["warnings"] = _loads(value.pop("warnings_json", "[]"), [])
    value["package_notices"] = _package_notices(value["materials"], value["facts"])
    value["ai"] = _loads(value.pop("ai_json", "{}"), {})
    if value["facts"]["filing_kind"] == "execution" and value["facts"].get("execution_reason"):
        from .execution_filing import _MISSING_REASON

        ai = value["ai"]
        source = value["facts"].get("execution_reason_source")
        if isinstance(ai.get("review_notes"), list):
            resolved = {_MISSING_REASON.format(item.get("name")) for item in value["materials"]
                        if item.get("category") == "execution_application" and item.get("selected")}
            ai["review_notes"] = [note for note in ai["review_notes"] if not isinstance(note, str) or note not in resolved]
        if source:
            if not isinstance(ai.get("field_sources"), dict):
                ai["field_sources"] = {}
            ai["field_sources"]["execution_reason"] = source
    value["events"] = []
    for event in conn.execute("SELECT * FROM automated_filing_events WHERE job_id=? ORDER BY id DESC LIMIT 80", (value["id"],)).fetchall():
        item = dict(event); item["detail"] = _loads(item.pop("detail_json", "{}"), {}); value["events"].append(item)
    return value


def recover_interrupted_api_execution(get_db: Callable[[], Any], running_api_jobs: set[int], job_id: int) -> bool:
    """Make an in-memory task interrupted by a local restart resumable.

    Token API work runs as a background task.  A local service restart
    necessarily ends that task, but its last ``running`` state remains in
    SQLite.  Do not leave the lawyer looking at a task that can no longer
    advance; preserve the official draft and completed steps, then expose
    the first unfinished step as a normal resumable failure.
    """
    if job_id in running_api_jobs:
        return False
    with get_db() as conn:
        row = conn.execute("SELECT status FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return False
        stage = INTERRUPTED_API_STAGES.get(_norm(row["status"]))
        if not stage:
            return False
        conn.execute("UPDATE automated_filing_jobs SET status='api_failed',updated_at=? WHERE id=?", (_now(), job_id))
        _event(
            conn,
            job_id,
            stage,
            "本机服务重启导致本分项中断，官网草稿和已完成步骤已保留，可继续执行",
            {
                "error": "本机服务重启导致后台任务中断；请从当前分项继续 Token API 执行。",
                "interrupted_by_local_restart": True,
            },
            status="failed",
        )
        conn.commit()
    return True


def register_filing_job_routes(
    app: Any, get_db: Callable[[], Any], *, running_api_jobs: set[int],
    execution_recognition: dict[int, dict[str, Any] | None],
    call_ai: Callable[[str, list[dict[str, str]]], Any] | None,
) -> None:
    @app.get("/api/automated-filing/jobs/latest")
    def latest_job():
        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs ORDER BY datetime(updated_at) DESC,id DESC LIMIT 1").fetchone()
            return {"job": _job_dict(conn, row, recover_reason=True) if row else None}

    @app.get("/api/automated-filing/jobs")
    def list_jobs(filing_kind: str = ""):
        """Limit each task list independently. Older callers can still request the combined list."""
        # Match _job_dict's case-sensitive namespace, including legacy civil jobs without a facts tag.
        filters = {"": "", "execution": "WHERE real_path GLOB 'execution:*'",
                   "civil": "WHERE real_path NOT GLOB 'execution:*'"}
        if filing_kind not in filters:
            raise HTTPException(422, "不支持的立案类型")
        with get_db() as conn:
            rows = conn.execute(f"SELECT * FROM automated_filing_jobs {filters[filing_kind]} "
                                "ORDER BY datetime(updated_at) DESC,id DESC LIMIT 100").fetchall()
            return {"jobs": [_job_dict(conn, row) for row in rows]}

    @app.get("/api/automated-filing/jobs/{job_id}")
    def get_job(job_id: int):
        with get_db() as conn:
            progress = execution_recognition.get(job_id)
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone(),
                            recover_reason=progress is None)
            if progress is not None and progress["preview_revision"] == job.get("revision"):
                job["execution_recognition"] = progress
            return job

    @app.post("/api/automated-filing/jobs/{job_id}/short-name")
    async def generate_short_name(job_id: int):
        """Generate and cache a compact case title for the task rail.

        The left task rail must keep a fixed height; a very long official case
        name (every party in full) would otherwise grow a card without bound.
        We abbreviate parties via AI once, then reuse the cached result.
        """
        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="自动化立案任务不存在")
            job = _job_dict(conn, row)
        facts = job["facts"] if isinstance(job.get("facts"), dict) else {}
        full = _norm(facts.get("case_name"))
        cached = _norm(facts.get("case_short_name"))
        cached_for = _norm(facts.get("case_short_name_for"))
        if not full:
            return {"short_name": ""}
        if cached and cached_for == full:
            return {"short_name": cached}
        if not call_ai or _workbuddy_job(job):
            return {"short_name": ""}
        try:
            short_name = await asyncio.wait_for(
                _generate_case_short_title(facts, call_ai),
                timeout=AI_EXTRACTION_TIMEOUT_SECONDS,
            )
        except (asyncio.TimeoutError, Exception):
            short_name = ""
        if short_name:
            with get_db() as conn:
                current = conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
                if not current or _norm(_loads(current["facts_json"], {}).get("case_name")) != full:
                    return {"short_name": ""}
                data = _loads(current["facts_json"], {})
                data["case_short_name"] = short_name
                data["case_short_name_for"] = full
                conn.execute("UPDATE automated_filing_jobs SET facts_json=?,updated_at=? WHERE id=?",
                             (_json(data), _now(), job_id))
                conn.commit()
        return {"short_name": short_name}

    @app.delete("/api/automated-filing/jobs/{job_id}")
    def delete_job(job_id: int):
        """Remove only the saved task record; the lawyer's source folder is never touched."""
        with get_db() as conn:
            row = conn.execute("SELECT id,folder_name,real_path FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="自动化立案任务不存在")
            if job_id in running_api_jobs or job_id in execution_recognition:
                raise HTTPException(409, "官网写入进行中，请等待结束后再删除任务")
            conn.execute("DELETE FROM automated_filing_events WHERE job_id=?", (job_id,))
            conn.execute("DELETE FROM automated_filing_jobs WHERE id=?", (job_id,))
            conn.commit()
        return {"ok": True, "folder_name": _norm(row["folder_name"])}


def register_filing_progress_routes(app: Any, get_db: Callable[[], Any], *, running_api_jobs: set[int]) -> None:
    @app.get("/api/automated-filing/jobs/{job_id}/execution-plan")
    def execution_plan(job_id: int):
        """返回已核验的执行计划；最终提交始终不触发官网操作。"""
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        if job["facts"].get("filing_kind") == "execution":
            return {"job_id": job_id, "ready": False, "steps": [], "uploads": [], "message": "申请执行官网流程尚待验证"}
        materials = [item for item in job["materials"] if item.get("selected")]
        return {"job_id": job_id, "ready": job["status"] in {"confirmed", "api_draft_created", "api_basic_info_written", "api_materials_uploaded", "api_ocr_completed", "api_parties_written", "api_agent_written", "api_service_address_generated"}, "steps": COURT_UI_FLOW,
                "uploads": [{"name": item.get("name"), "destination": item.get("destination"), "category": item.get("category"), "generated_online": bool(item.get("generated_online"))} for item in materials]}

    @app.get("/api/automated-filing/jobs/{job_id}/execution-status")
    def execution_status(job_id: int):
        """Return an explicit Token API progress snapshot.

        Confirmation deliberately does not start court-side writes.  Exposing
        that distinction keeps a quiet, waiting task from looking like a
        stalled background job.  A stale running state left by a local restart
        is reconciled before the snapshot is returned.
        """
        recover_interrupted_api_execution(get_db, running_api_jobs, job_id)
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
            event_by_stage = _latest_api_events(conn, job_id)
        step_definitions = [
            ("api_create_draft", "创建官网草稿", "创建可编辑草稿并取得官网草稿编号"),
            ("api_basic_info", "写入基本信息", "写入受诉法院、案由、案件名称等字段"),
            ("api_materials", "上传材料", "先上传原始起诉状及已勾选材料，等待官网识别"),
            ("api_ocr", "识别起诉状", "自动识别；完整、部分或无结果均继续处理"),
            ("api_parties", "核对并补全当事人", "按证件号、同角色姓名合并；仅为缺失当事人创建卡片"),
            ("api_agent", "写入代理人", "写入经律师核对的代理人资料"),
            ("api_service_address", "生成送达地址确认书", "使用已保存的送达地址和电子签名生成确认书"),
        ]
        steps = []
        for stage, title, description in step_definitions:
            event = event_by_stage.get(stage)
            detail = dict(event.get("detail") or {}) if event else {}
            if stage == "api_basic_info" and isinstance(detail.get("field_warnings"), list):
                obsolete = {"官网诉讼请求未回读一致", "事实与理由未单独写入官网，请在官网核对"}
                detail["field_warnings"] = [warning for warning in detail["field_warnings"] if warning not in obsolete]
            steps.append({
                "id": stage, "title": title, "description": description,
                "state": str(event.get("status")) if event and event.get("status") in {"done", "running", "failed"} else "pending",
                "message": event.get("message", "") if event else "",
                "updated_at": event.get("created_at", "") if event else "",
                "detail": detail,
            })
        completed = sum(item["state"] == "done" for item in steps)
        field_warnings = list(dict.fromkeys(
            warning for item in steps for warning in (
                list((item.get("detail") or {}).get("field_warnings") or [])
                + ([str((item.get("detail") or {}).get("verification_warning"))] if (item.get("detail") or {}).get("verification_warning") else [])
            ) if warning
        ))
        active = next((item for item in steps if item["state"] == "running"), None)
        failed = next((item for item in steps if item["state"] == "failed"), None)
        if job_id in running_api_jobs and not active:
            phase, is_running = "running", True
            summary = "正在衔接官网写入步骤"
        elif active:
            phase, is_running = "running", True
            summary = f"正在执行“{active['title']}”；状态会在每个官网 Token API 调用完成后自动更新。"
        elif failed:
            phase, is_running = "failed", False
            summary = f"“{failed['title']}”未完成，后续步骤已自动停止。处理提示中的问题后可继续执行。"
        elif job["status"] == "confirmed" and completed == 0:
            phase, is_running = "waiting_start", False
            summary = "信息已确认，尚未发起 Token API 写入；当前没有后台接口请求在运行。"
        elif completed == len(steps):
            phase, is_running = "complete", False
            summary = ("Token API 各阶段已完成，但部分字段未回读一致，请到官网逐项核对。" if field_warnings
                       else "Token API 各阶段已完成，等待律师在官网进行最终提交前核对。")
        elif completed:
            phase, is_running = "paused_between_steps", False
            summary = "已有阶段完成；当前等待下一分项 API 校准，不代表后台请求卡住。"
        else:
            phase, is_running = "not_ready", False
            summary = "请先完成立案信息确认，之后才可进入 Token API 分项校准。"
        return {
            "job_id": job_id, "job_status": job["status"], "updated_at": job["updated_at"], "revision": job["revision"],
            "confirmed_at": job["confirmed_at"], "draft_id": _norm(job["facts"].get("api_draft_id")),
            "phase": phase, "is_running": is_running, "completed_count": completed,
            "total_count": len(steps), "summary": summary, "steps": steps, "field_warnings": field_warnings,
        }

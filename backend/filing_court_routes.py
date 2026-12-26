"""Court draft steps, resumable writes and verification under the job's account."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
from functools import wraps
from pathlib import Path
from typing import Any, Callable

import httpx
from fastapi import HTTPException

from .court_online_service import filing_account_scope
from .filing_causes import OFFICIAL_CAUSE_GROUP_CIVIL_FIRST_INSTANCE, _case_terms, _normalise_court_name
from .filing_jobs import (
    _complete_agent_sync, _event, _job_dict, _latest_api_events, recover_interrupted_api_execution,
)
from .filing_materials import (
    _civil_attachment_plan, _civil_attachment_warnings, _generate_service_online, _material_slot,
    _material_source_key, _material_version, _material_version_matches, _service_address_is_attached,
    _service_address_slot, _slot_files,
)
from .filing_parties import (
    PARTY_ROLE_CODES, PARTY_ROLE_LABELS, _complete_proven_ocr_matches, _dedupe_agents, _dedupe_parties,
    _effective_official_parties, _official_autofill_covers_local_parties, _official_placeholder,
    _party_document_number, _party_name, _party_review_issues, _party_write_plan, _represented_numbers,
)
from .filing_payloads import (
    CIVIL_CASE_CATEGORY, FILING_API_PATH, _CLAIM_AMOUNT_ERROR, _agent_write_plan, _civil_agent_matches,
    _draft_id_from_create_result, _filing_agent_warnings, _filing_basic_warnings, _filing_detail_sections,
    _filing_party_warnings, _official_claim_amount, _official_filing_applicant, _party_payload,
    _postal_address, _saved_postal_addresses, _service_address_inputs, _service_address_payload,
)
from .filing_readback import (
    _IncompleteAgentSnapshot, _agent_snapshots, _register_material_with_readback, _write_agent_with_readback,
)
from .filing_values import _identity_key, _json, _loads, _norm, _now


logger = logging.getLogger(__name__)


def register_filing_court_routes(
    app: Any, get_db: Callable[[], Any], *, running_api_jobs: set[int],
    active_account_id: Callable[[], str], api_call: Callable[..., Any], upload_file: Callable[..., Any],
    resolve_court: Callable[[str], Any], resolve_cause: Callable[[str], Any],
    require_opponent_phones: Callable[..., None],
) -> None:
    civil_writers: dict[int, asyncio.Task] = {}

    def require_filing_account(operation=None, *, read_only=False):
        if operation is None:
            return lambda fn: require_filing_account(fn, read_only=read_only)

        @wraps(operation)
        async def checked(job_id: int, *args, **kwargs):
            account_id = active_account_id()
            with get_db() as conn:
                row = conn.execute("SELECT facts_json, real_path FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="自动化立案任务不存在")
            if str(row["real_path"]).startswith("execution:"):
                raise HTTPException(status_code=409, detail="申请执行官网流程尚待验证")
            owner = _loads(row["facts_json"], {}).get("api_account_id")
            if owner and owner != account_id:
                raise HTTPException(status_code=409, detail="请切回开始本次立案的一张网账号后继续")
            internal = civil_writers.get(job_id) is asyncio.current_task()
            if not internal and job_id in running_api_jobs:
                raise HTTPException(409, "本案正在写入，请等待本次写入结束")
            writer = not internal and not read_only
            if writer:
                running_api_jobs.add(job_id)
            try:
                with filing_account_scope(account_id):
                    return await operation(job_id, *args, **kwargs)
            finally:
                if writer:
                    running_api_jobs.discard(job_id)
        return checked

    @app.get("/api/automated-filing/jobs/{job_id}/postal-addresses")
    async def postal_addresses(job_id: int):
        with get_db() as conn:
            row = conn.execute("SELECT facts_json,real_path FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(404, "自动化立案任务不存在")
        facts = _loads(row["facts_json"], {})
        owner = ((facts.get("execution_run") or {}).get("account_id") if str(row["real_path"]).startswith("execution:")
                 else facts.get("api_account_id"))
        account_id = active_account_id()
        if owner and owner != account_id:
            raise HTTPException(409, "请切回开始本次立案的一张网账号后继续")
        with filing_account_scope(account_id):
            records = await _saved_postal_addresses(api_call)
        return {"addresses": [_postal_address(item) for item in records]}

    @app.post("/api/automated-filing/jobs/{job_id}/api-execute/create-draft")
    @require_filing_account
    async def api_execute_create_draft(job_id: int):
        """Create one editable draft using the official court and account data."""
        account_id = active_account_id()
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
            if job["facts"].get("filing_kind") == "execution":
                raise HTTPException(status_code=409, detail="申请执行官网流程尚待验证")
            facts = job["facts"]
            if facts.get("api_account_id") and facts["api_account_id"] != account_id:
                raise HTTPException(status_code=409, detail="请切回开始本次立案的一张网账号后继续")
            existing_id = _norm(facts.get("api_draft_id"))
            if existing_id:
                conn.execute("UPDATE automated_filing_jobs SET status='api_draft_created',updated_at=? WHERE id=?", (_now(), job_id))
                _event(conn, job_id, "api_create_draft", "官网草稿已存在，本次自动复用", {"draft_id": existing_id})
                conn.commit()
                return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
            if job["status"] not in {"confirmed", "api_failed", "api_creating_draft"}:
                raise HTTPException(status_code=409, detail="请先完成立案信息确认")
            legacy_attempt = conn.execute(
                """SELECT 1 FROM automated_filing_events
                   WHERE job_id=? AND stage='api_create_draft' AND status='failed'
                     AND detail_json LIKE '%未返回草稿编号%' LIMIT 1""",
                (job_id,),
            ).fetchone() is not None

        pending_message = "一张网未确认本次草稿编号。请在官网核对草稿，已有草稿可在官网继续填写。Stella 已暂停，避免误用别的草稿或重复创建"
        if facts.get("api_draft_attempt") or legacy_attempt:
            raise HTTPException(status_code=409, detail=pending_message)
        court_name = _norm(facts.get("court_name"))
        with filing_account_scope(account_id):
            if _norm(facts.get("case_type")) not in {"", "民事一审"}:
                raise HTTPException(status_code=422, detail="当前 Token API 自动创建草稿支持民事一审")
            court, (label, cause_code), profile = await asyncio.gather(
                resolve_court(court_name),
                resolve_cause(facts["cause"]),
                api_call("GET", "/yzw-zxfw-sxfw/api/v1/user/info"),
            )
            applicant = _official_filing_applicant(facts, profile)
            court_id = court["fyid"]
            pending = {
                "court_id": court_id, "court_name": court_name, "cause_label": label, "cause_code": cause_code,
                "cause_for": facts["cause"],
            }
            with get_db() as conn:
                row = conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="自动化立案任务不存在")
                current = _loads(row["facts_json"], {})
                if current.get("api_draft_id") or current.get("api_draft_attempt") or any(
                    _norm(current.get(key)) != _norm(facts.get(key))
                    for key in ("court_name", "cause", "case_type", "representation_mode", "applicant_role")
                ):
                    raise HTTPException(status_code=409, detail="草稿状态或已确认信息发生变化，请刷新任务后继续")
                current.update({"api_draft_attempt": pending, "api_account_id": account_id})
                reserved = conn.execute(
                    "UPDATE automated_filing_jobs SET facts_json=? WHERE id=? AND facts_json=?",
                    (_json(current), job_id, row["facts_json"]),
                ).rowcount
                if reserved != 1:
                    raise HTTPException(status_code=409, detail="草稿任务正在更新，请稍后继续")
                conn.commit()

            payload = {
                **court, **applicant, "ajcx": "", "ajlx": OFFICIAL_CAUSE_GROUP_CIVIL_FIRST_INSTANCE,
                "tjcgsqsfqr": "", "ajlb": CIVIL_CASE_CATEGORY, "pcSqrLx": "", "ftmc": "",
                "sfzscq": "1501_000010-2", "sfysla": "1501_000010-2", "lafs": 2,
            }
            try:
                created = await api_call("POST", f"{FILING_API_PATH}/layy", payload)
            except HTTPException as exc:
                if exc.status_code in {401, 403, 409, 422}:
                    # A rejected request can be corrected and retried. Keep
                    # the guard for a timeout or any unknown write outcome.
                    with get_db() as conn:
                        row = conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
                        if row:
                            current = _loads(row["facts_json"], {})
                            if current.get("api_draft_attempt") == pending:
                                current.pop("api_draft_attempt")
                                current.pop("api_account_id", None)
                                conn.execute("UPDATE automated_filing_jobs SET facts_json=? WHERE id=? AND facts_json=?",
                                             (_json(current), job_id, row["facts_json"]))
                                conn.commit()
                raise
            draft_id = _draft_id_from_create_result(created)

            if not draft_id:
                raise HTTPException(status_code=409, detail=pending_message)

        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="自动化立案任务不存在")
            current = _loads(row["facts_json"], {})
            current.pop("api_draft_attempt", None)
            current.update({"api_draft_id": draft_id, "api_account_id": account_id})
            current.update({
                "api_court_id": pending["court_id"], "api_court_name": pending["court_name"],
                "api_cause_code": pending["cause_code"], "api_cause_label": pending["cause_label"],
                "api_cause_for": pending["cause_for"],
            })
            conn.execute("UPDATE automated_filing_jobs SET status='api_draft_created',facts_json=?,updated_at=? WHERE id=?",
                         (_json(current), _now(), job_id))
            _event(conn, job_id, "api_create_draft", "已通过 Token API 创建官网可编辑草稿",
                   {"draft_id": draft_id, "court_id": pending["court_id"]})
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.post("/api/automated-filing/jobs/{job_id}/api-execute/basic-info")
    @require_filing_account
    async def api_execute_basic_info(job_id: int):
        """Write reviewed cause and basic filing text to the editable draft."""
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        if job["facts"].get("filing_kind") == "execution":
            raise HTTPException(status_code=409, detail="申请执行官网流程尚待验证")
        facts = job["facts"]
        draft_id = _norm(facts.get("api_draft_id"))
        if not draft_id:
            raise HTTPException(status_code=409, detail="尚未创建官网草稿，不能写入基本信息")
        if facts.get("api_court_name") and _normalise_court_name(facts["api_court_name"]) != _normalise_court_name(facts.get("court_name")):
            raise HTTPException(status_code=409, detail="已创建的官网草稿属于原受诉法院，请核对法院后继续")
        raw_claim_amount = _norm(facts.get("claim_amount"))
        official_claim_amount = _official_claim_amount(raw_claim_amount)
        if raw_claim_amount and not official_claim_amount:
            raise HTTPException(
                status_code=422, detail=_CLAIM_AMOUNT_ERROR,
            )
        account_id = active_account_id()
        if facts.get("api_account_id") and facts["api_account_id"] != account_id:
            raise HTTPException(status_code=409, detail="请切回开始本次立案的一张网账号后继续")
        with filing_account_scope(account_id):
            cause = _norm(facts.get("cause"))
            if facts.get("api_cause_for") == cause and facts.get("api_cause_code") and facts.get("api_cause_label"):
                cause_label, cause_code = facts["api_cause_label"], facts["api_cause_code"]
            else:
                cause_label, cause_code = await resolve_cause(cause)
            payload = {
                "id": draft_id, "laayMz": cause_code, "laay": cause_label, "gxhYs": "",
                "ajmc": _norm(facts.get("case_name")), "ssqq": _norm(facts.get("lawsuit_request")),
            }
            if official_claim_amount:
                payload["sqbdje"] = official_claim_amount
            await api_call("PATCH", f"{FILING_API_PATH}/layy", payload)
            verified = await api_call("GET", f"{FILING_API_PATH}/layy/layyxq/{draft_id}/0")
        layy, _parties, _agents, _materials = _filing_detail_sections(verified)
        if _norm(layy.get("laayMz")) != cause_code:
            raise HTTPException(status_code=502, detail="官网草稿未回读到已确认的案由，请稍后继续或到官网核对草稿")
        field_warnings = _filing_basic_warnings(facts, layy)
        with get_db() as conn:
            row = conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            current = _loads(row["facts_json"], {})
            current.update({"api_cause_for": cause, "api_cause_label": cause_label, "api_cause_code": cause_code})
            conn.execute("UPDATE automated_filing_jobs SET status='api_basic_info_written',facts_json=?,updated_at=? WHERE id=?",
                         (_json(current), _now(), job_id))
            _event(conn, job_id, "api_basic_info", "已通过 Token API 写入并回读官网基本信息", {"draft_id": draft_id, "cause_code": cause_code, "official_case_name": _norm(layy.get("ajmc")), "claim_amount_yuan": official_claim_amount, "field_warnings": field_warnings})
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.post("/api/automated-filing/jobs/{job_id}/api-execute/ocr")
    @require_filing_account
    async def api_execute_ocr(job_id: int):
        """Run the court's material-page OCR before touching party records."""
        clock = asyncio.get_running_loop().time
        started_at = clock()
        ocr_request_seconds = None
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        facts = job["facts"]
        draft_id = _norm(facts.get("api_draft_id"))
        if not draft_id:
            raise HTTPException(status_code=409, detail="尚未创建官网草稿，不能执行起诉状识别")

        # On a retry, a prior OCR call may already have created some cards.
        # Read those first: calling OCR a second time is exactly what can
        # append another copy.  Only a truly empty draft receives the OCR
        # request.
        existing_detail = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
        if not isinstance(existing_detail, dict):
            raise HTTPException(status_code=502, detail="无法在识别前读取官网草稿详情")
        _initial_layy, latest_rows, _initial_agents, _initial_materials = _filing_detail_sections(existing_detail)
        saw_named_row = any(_party_name(row) for row in latest_rows)
        if not saw_named_row:
            # This is the same approved draft endpoint invoked by the official
            # material page's “下一步”.  It does not submit, sign, or verify the
            # filing.  Trigger it once in the controlled API flow so a later
            # party write never races court-side recognition.
            request_started_at = clock()
            await api_call("GET", "/yzw-zxfw-lafw/api/v3/layy/ocr", {"layyId": draft_id})
            ocr_request_seconds = round(clock() - request_started_at, 2)
        consecutive_failures = 0
        # OCR 处理扫描材料可能耗时较长，官网回读偶发超时/瞬时报错属正常。
        # 单次失败只短暂等待重试；仅当连续多次失败才中断并上报真实原因。
        # 等待时间受限而非固定循环次数：官网 OCR 通常在几十秒内给出结果；
        # 而“申请确认仲裁协议效力”等特别程序办案点本就不会自动生成当事人
        # 卡（此前已验证），到期即按“未识别”补齐，避免长时间空等。
        is_application = _case_terms(facts.get("cause"))["case_kind"] == "application"
        wait_seconds = 40 if is_application else 90
        polling_started_at = clock()
        deadline = polling_started_at + wait_seconds
        proven_variant = False
        while True:
            try:
                detail = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
            except Exception as exc:
                consecutive_failures += 1
                if consecutive_failures >= 5 or asyncio.get_running_loop().time() >= deadline:
                    raise
                logger.warning("官网识别回读暂不可用（第 %s 次，job=%s）：%s", consecutive_failures, job_id, repr(exc))
                await asyncio.sleep(1.0)
                continue
            consecutive_failures = 0
            if not isinstance(detail, dict):
                raise HTTPException(status_code=502, detail="官网 OCR 已触发，但无法回读草稿详情")
            _layy, latest_rows, _agents, _materials = _filing_detail_sections(detail)
            saw_named_row = saw_named_row or any(_party_name(row) for row in latest_rows)
            if _official_autofill_covers_local_parties(latest_rows, facts):
                state, message = "recognized", "官网已识别起诉状并生成当事人卡"
                break
            if _complete_proven_ocr_matches(latest_rows, facts):
                state, message = "recognized", "官网已识别全部当事人，将按已核对资料校正机构名称"
                proven_variant = True
                break
            if asyncio.get_running_loop().time() >= deadline:
                # OCR may return only some cards.  Recognition is now complete
                # enough to reconcile: existing cards are PATCHed and every
                # missing reviewed party is created exactly once in the next
                # stage.  Do not turn a partial OCR result into a manual stop.
                state = "partial_recognized" if saw_named_row else "not_recognized"
                message = (
                    "官网仅识别出部分当事人；将更新已有卡并自动补齐缺失卡"
                    if saw_named_row else "官网未识别出当事人；将按已确认信息自动创建当事人卡"
                )
                break
            await asyncio.sleep(0.5)
        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            updated_facts = _loads(row["facts_json"], {})
            updated_facts["api_ocr_state"] = state
            updated_facts["api_ocr_proven_variant"] = proven_variant
            conn.execute("UPDATE automated_filing_jobs SET status='api_ocr_completed',facts_json=?,updated_at=? WHERE id=?", (_json(updated_facts), _now(), job_id))
            _event(conn, job_id, "api_ocr", message, {
                "draft_id": draft_id,
                "official_party_count": len(latest_rows),
                "ocr_state": state,
                "ocr_request_seconds": ocr_request_seconds,
                "poll_seconds": round(clock() - polling_started_at, 2),
                "total_seconds": round(clock() - started_at, 2),
                "proven_variant": proven_variant,
            })
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.post("/api/automated-filing/jobs/{job_id}/api-execute/parties")
    @require_filing_account
    async def api_execute_parties(job_id: int):
        """Reconcile every OCR outcome with the reviewed party cards.

        OCR is run and bounded in the preceding stage.  For every reviewed
        party, reuse an official card by document number, then same-role name;
        only a missing card is created.  Partial/no OCR is therefore a normal
        input, rather than a reason to stop the filing workflow.
        """
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        facts = job["facts"]
        draft_id = _norm(facts.get("api_draft_id"))
        if not draft_id:
            raise HTTPException(status_code=409, detail="尚未创建官网草稿，不能写入当事人")
        async def read_stable_party_rows(min_attempt: int = 0, min_stable: int = 2) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            """Wait for OCR to create named party rows.

            The material upload can finish before the court's OCR result is
            written to ``dsrs``.  Waiting here is safe; POSTing during that
            gap is what previously made the OCR result a duplicate.
            """
            last_signature: tuple[tuple[str, str, str], ...] | None = None
            stable_reads = 0
            latest_layy: dict[str, Any] = {}
            latest_rows: list[dict[str, Any]] = []
            for attempt in range(50):
                detail = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
                if not isinstance(detail, dict):
                    raise HTTPException(status_code=502, detail="未能读取官网草稿详情")
                latest_layy, latest_rows, _agents, _materials = _filing_detail_sections(detail)
                signature = tuple(sorted((
                    _norm(item.get("id")), _norm(item.get("ssdw")), _party_document_number(item)
                ) for item in latest_rows))
                stable_reads = stable_reads + 1 if signature == last_signature else 0
                last_signature = signature
                if _official_autofill_covers_local_parties(latest_rows, facts) and stable_reads >= min_stable:
                    return latest_layy, latest_rows
                if attempt >= min_attempt and stable_reads >= min_stable:
                    return latest_layy, latest_rows
                await asyncio.sleep(0.3)
            return latest_layy, latest_rows

        layy, existing = await read_stable_party_rows()
        ocr_state = _norm(facts.get("api_ocr_state"))
        if ocr_state not in {"recognized", "partial_recognized", "not_recognized"}:
            raise HTTPException(status_code=409, detail="当事人阶段必须在官网 OCR 阶段完成后执行；请从完整 Token API 流程续跑。")
        proven_matches = {}
        if facts.get("api_ocr_proven_variant"):
            # On a retry a previous PATCH may already have corrected every
            # variant. Exact, unique matches remain safe and must be reusable.
            proven_matches = _complete_proven_ocr_matches(existing, facts, require_variant=False)
            if not proven_matches:
                raise HTTPException(status_code=409, detail="官网识别的当事人卡发生变化，无法安全确认对应关系；请核对官网草稿后重试。")
        plan = proven_matches or _party_write_plan(existing, facts)
        created, updated, skipped = 0, 0, 0
        party_details = facts.get("party_details") if isinstance(facts.get("party_details"), dict) else {}
        for role in ("plaintiffs", "defendants", "third_parties"):
            parties = _dedupe_parties(party_details.get(role))
            if not isinstance(parties, list):
                parties = [{"name": name} for name in (facts.get(role) or [])]
            for party in parties:
                if not isinstance(party, dict):
                    party = {"name": str(party)}
                name = _norm(party.get("name"))
                number = _norm(party.get("document_number"))
                matched = plan.get((role, name, _party_document_number(party)))
                if proven_matches and not matched:
                    raise HTTPException(status_code=409, detail="官网当事人卡对应关系不完整，已停止写入以避免重复。")
                payload = _party_payload(party, role, layy, facts=facts, existing=matched)
                if matched and _norm(matched.get("id")):
                    # The ordinary filing flow creates an editable row first in
                    # some courts.  Patch that row rather than adding another
                    # party with the same role/name.
                    payload.update({"id": _norm(matched.get("id")), "edit": True, "noDelete": True})
                    await api_call("PATCH", "/yzw-zxfw-lafw/api/v3/layy/dsr", payload)
                    updated += 1
                    continue
                # OCR is no longer running.  A missing official match is a
                # genuine missing card, including the partial-OCR case.
                if ocr_state in {"recognized", "partial_recognized", "not_recognized"}:
                    await api_call("POST", "/yzw-zxfw-lafw/api/v3/layy/dsr", payload)
                    created += 1
                    continue
        # A write must never silently produce an extra party.  Match each
        # reviewed party against the official rows individually (document
        # number first, then name) instead of grouping by the litigation-status
        # key ``ssdw``.  Some court nodes echo that key under a different value
        # or leave it blank, which previously made a successful write look like
        # zero rows and stopped the workflow with a false "missing party".
        _layy, verified_parties = await read_stable_party_rows(min_attempt=14, min_stable=3)
        expected_by_role = {role: len(_dedupe_parties((facts.get("party_details") or {}).get(role))) for role in PARTY_ROLE_CODES}
        expected_count = sum(expected_by_role.values())

        local_parties: list[tuple[str, str, str]] = []
        for role in PARTY_ROLE_CODES:
            for party in _dedupe_parties((facts.get("party_details") or {}).get(role)):
                if isinstance(party, dict) and _norm(party.get("name")):
                    local_parties.append((role, _norm(party.get("name")), re.sub(r"\s+", "", _norm(party.get("document_number"))).upper()))

        official_rows = [item for item in verified_parties if isinstance(item, dict)]
        matched_ids: set[int] = set()
        unmatched_local: list[str] = []
        for role, name, document in local_parties:
            match = None
            if document:
                match = next((row for row in official_rows if id(row) not in matched_ids and _party_document_number(row) == document), None)
            if not match and not document:
                match = next((row for row in official_rows if id(row) not in matched_ids and name and _party_name(row) == name), None)
            if not match:
                unmatched_local.append(f"{PARTY_ROLE_LABELS[role]}“{name}”")
            else:
                matched_ids.add(id(match))

        extra_rows: list[str] = []
        for row in official_rows:
            if id(row) not in matched_ids and not _official_placeholder(row, official_rows):
                extra_rows.append(_party_name(row) or "无名行")

        # A non-matching OCR row is not proof that a reviewed party is
        # missing.  The reviewed cards have already been written and read
        # back above.  Keeping such a row for the final review is safer than
        # deleting a possibly meaningful OCR result, and it must not prevent
        # agents / service-address data from being written.
        # Only a reviewed party that cannot be read back is a hard failure.
        problems: list[str] = []
        count_parts: list[str] = []
        for role in PARTY_ROLE_CODES:
            count_parts.append(f"{PARTY_ROLE_LABELS[role]} {expected_by_role[role]} 名")
        if unmatched_local:
            problems.append("官网未回读到：" + "、".join(unmatched_local))
        if problems:
            # Surface what the court actually returned so the mismatch can be
            # traced. Only inert structure is reported (name, subject type,
            # whether an identity number was echoed back), never the number.
            diagnostic: list[str] = []
            try:
                diagnostic_detail = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
                _diag_layy, diag_rows, _diag_agents, _diag_mats = _filing_detail_sections(diagnostic_detail)
                for row in diag_rows:
                    diagnostic.append(f"名={_party_name(row) or '空'},主体={_norm(row.get('dsrlx'))},证件号={'有' if _party_document_number(row) else '无'}")
                diagnostic_msg = "官网回读 dsrs：" + ("；".join(diagnostic) if diagnostic else "为空（0 名）")
            except Exception:
                diagnostic_msg = "官网回读 dsrs：诊断请求也失败"
            problems.append(diagnostic_msg)
            raise HTTPException(
                status_code=409,
                detail="官网当事人与本地预案不一致，已停止后续写入：" + "；".join(problems) +
                       "；请打开官网草稿核对并在官网补充或修正当事人后重新执行本分项",
            )
        with get_db() as conn:
            conn.execute("UPDATE automated_filing_jobs SET status='api_parties_written',updated_at=? WHERE id=?", (_now(), job_id))
            _event(conn, job_id, "api_parties", "已通过 Token API 写入并回读官网草稿当事人", {"created": created, "updated": updated, "already_present": skipped, "expected_count": expected_count, "official_count": len(verified_parties), "party_roles": count_parts, "ocr_state": ocr_state, "unmatched_ocr_card_count": len(extra_rows), "field_warnings": _filing_party_warnings(facts, verified_parties)})
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.post("/api/automated-filing/jobs/{job_id}/api-execute/agent")
    @require_filing_account
    async def api_execute_agent(job_id: int, agent_only: bool = False):
        """Bind the reviewed lawyer agent to the plaintiff in the official draft."""
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        facts = job["facts"]
        if _norm(facts.get("representation_mode")) != "lawyer_agent":
            if agent_only:
                raise HTTPException(409, "当前草稿无需律师代理")
            with get_db() as conn:
                conn.execute("UPDATE automated_filing_jobs SET status='api_agent_written',updated_at=? WHERE id=?", (_now(), job_id))
                _event(conn, job_id, "api_agent", "当前草稿无需律师代理人写入，已自动跳过", {"skipped": True})
                conn.commit()
                return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        draft_id = _norm(facts.get("api_draft_id"))
        if not draft_id:
            raise HTTPException(status_code=409, detail="尚未创建官网草稿，不能写入代理人")
        detail_path = f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0"
        pending = _norm(facts.get("api_pending_agent"))

        def checkpoint(key: str):
            nonlocal pending
            with get_db() as conn:
                row = conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
                stored = _loads(row["facts_json"], {}) if row else {}
                if stored.get("api_draft_id") != draft_id:
                    raise HTTPException(409, "当前任务对应的草稿已经变化，已停止代理人写入")
                if key:
                    stored["api_pending_agent"] = key
                else:
                    stored.pop("api_pending_agent", None)
                conn.execute("UPDATE automated_filing_jobs SET facts_json=?,updated_at=? WHERE id=?",
                             (_json(stored), _now(), job_id))
                conn.commit()
            pending = key

        async def rejected():
            checkpoint("")

        def key_for(item):
            # Key the only unresolved POST without duplicating ID numbers.
            return hashlib.sha256(_json([draft_id, _identity_key(item["zjhm"]), item["bdlrid"]]).encode()).hexdigest()

        seen_cards = {}

        async def read_plan():
            detail = await api_call("GET", detail_path)
            layy, parties, rows, _ = _filing_detail_sections(detail)
            if _norm(layy.get("id")) != draft_id or (facts.get("api_court_id") and
                    _norm(layy.get("fyid") or layy.get("fyId")) != _norm(facts["api_court_id"])):
                raise HTTPException(409, "官网草稿或法院与当前任务不一致，未写入代理人")
            plan = _agent_write_plan(facts, parties, rows, layy)
            # A stale detail response during a multi-lawyer write can omit a
            # previously seen card. Do not turn its absence into a new POST.
            for item in plan:
                key = key_for(item)
                if key in seen_cards and not item.get("id"):
                    raise _IncompleteAgentSnapshot(409, "已识别的代理人卡暂未回读到，未重复新增")
                if item.get("id") and seen_cards.setdefault(key, item["id"]) != item["id"]:
                    raise HTTPException(409, "官网代理人卡编号已变化，已保留最新记录")
            return plan, rows, parties

        # The court may insert the account's card shortly after OCR. Before
        # adding any new row give the detail view a chance to reflect it.
        checked_empty = False
        async for agents, verified_agents, parties in _agent_snapshots(read_plan):
            if pending:
                if any(p.get("id") and key_for(p) == pending for p in agents):
                    checkpoint("")
                else:
                    continue
            if checked_empty or all(p.get("id") for p in agents):
                break
            checked_empty = True
        if pending:
            raise HTTPException(409, "上次新增的代理人卡尚未回读到，未重复新增。请稍后继续写入，系统会自动核对原草稿")

        created = updated = unchanged = 0
        for index in range(len(agents)):
            payload = agents[index]
            key = key_for(payload)

            async def read_match():
                nonlocal agents, verified_agents, parties
                agents, verified_agents, parties = await read_plan()
                current = agents[index]
                if key_for(current) != key:
                    raise HTTPException(409, "官网委托人记录已变化，已保留原代理关系")
                return next((r for r in verified_agents if current.get("id") and _norm(r.get("id")) == current["id"]), None)

            if payload.get("id"):
                previous = next(r for r in verified_agents if _norm(r.get("id")) == payload["id"])
                if _civil_agent_matches(payload, previous):
                    unchanged += 1
                    continue
                updated += 1
            else:
                checkpoint(key)
                created += 1
            await _write_agent_with_readback(api_call, payload, read_match,
                                             lambda row: _civil_agent_matches(payload, row), rejected=rejected)
            if pending:
                checkpoint("")
        field_warnings = _filing_agent_warnings(facts, verified_agents, parties)
        if any("委托人" in issue or "执业证号不一致" in issue for issue in field_warnings):
            raise HTTPException(409, "、".join(field_warnings))
        if len(verified_agents) != len(agents):
            raise HTTPException(
                status_code=502,
                detail=f"官网代理人回读数量异常：应为 {len(agents)} 名，实际为 {len(verified_agents)} 名；已停止后续写入，请先在官网草稿核对",
            )
        with get_db() as conn:
            if not agent_only:
                conn.execute("UPDATE automated_filing_jobs SET status='api_agent_written',updated_at=? WHERE id=?", (_now(), job_id))
            report = _complete_agent_sync if agent_only else _event
            report(conn, job_id, "api_agent", "已核对官网代理人及委托关系" if unchanged == len(agents) else "已补全并回读官网代理人及委托关系",
                   {"created": created, "updated": updated, "already_present": unchanged, "expected_count": len(agents),
                    "official_count": len(verified_agents), "field_warnings": field_warnings})
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.post("/api/automated-filing/jobs/{job_id}/api-execute/materials")
    @require_filing_account
    async def api_execute_materials(job_id: int, agent_only: bool = False):
        """Upload selected files to their reviewed official material slots.

        Each file is first uploaded with an official short-lived signature, then
        registered on the current draft.  Re-running the stage skips a file
        only when its local version and official reference agree.
        """
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        facts, materials = job["facts"], job["materials"]
        draft_id = _norm(facts.get("api_draft_id"))
        if not draft_id:
            raise HTTPException(status_code=409, detail="尚未创建官网草稿，不能上传材料")
        detail = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
        if not isinstance(detail, dict):
            raise HTTPException(status_code=502, detail="未能读取官网草稿详情")
        layy, _parties, _agents, slots = _filing_detail_sections(detail)
        if _norm(layy.get("id")) != draft_id:
            raise HTTPException(409, "官网返回的草稿与当前任务不一致，未上传材料")
        if not slots:
            raise HTTPException(status_code=409, detail="官网草稿尚未生成材料栏位，请先完成基本信息和当事人")
        from .execution_court import _material_reference

        records = list(facts.get("api_material_records") or [])
        stage = "sync_agent_materials" if agent_only else "api_materials"

        def checkpoint(record: dict):
            records[:] = [row for row in records if row.get("source_key") != record["source_key"]]
            records.append(record)
            with get_db() as conn:
                row = conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
                data = _loads(row["facts_json"], {}) if row else {}
                if data.get("api_draft_id") != draft_id:
                    raise HTTPException(409, "草稿对应关系变化，已暂停材料登记")
                data["api_material_records"] = records
                conn.execute("UPDATE automated_filing_jobs SET facts_json=?,updated_at=? WHERE id=?", (_json(data), _now(), job_id))
                conn.commit()

        uploaded, skipped, unsupported = 0, 0, []
        next_index = {
            _norm(slot.get("id")): max([int(item.get("xh") or 0) for item in (slot.get("wjs") or []) if isinstance(item, dict)] or [0]) + 1
            for slot in slots if isinstance(slot, dict)
        }
        upload_plan = []
        for material, slot_name, official_name in _civil_attachment_plan(materials, records, agent_only):
            source = Path(material["path"])
            slot = _material_slot(material, slots)
            if not slot or not _norm(slot.get("id")):
                unsupported.append(_norm(material.get("name")))
                continue
            version = _material_version(material)
            display = material.get("relative_path") or source.name
            if material.get("mtime_ns") and (version["mtime_ns"], version["size"]) != (material["mtime_ns"], material.get("size_bytes")):
                raise HTTPException(409, f"扫描后材料发生变化：{display}，请重新核对")
            files = _slot_files(slot, official_name)
            prior = [row for row in records if row.get("name") == official_name and row.get("slot") == slot_name]
            if files and (len(files) != 1 or len(prior) != 1 or not _material_version_matches(material, prior[0], files[0])):
                raise HTTPException(409, f"官网已有同名材料，版本无法核实：{display}")
            if prior and not files and prior[0].get("pending"):
                raise HTTPException(409, f"尚未确认上次登记结果：{display}，请在官网核对")
            if files and prior[0].get("pending"):
                checkpoint({**prior[0], "pending": False, "reference": _material_reference(files[0])})
            upload_plan.append((material, source, slot, official_name, version, bool(files)))
        if unsupported:
            raise HTTPException(status_code=422, detail="以下材料未找到官网对应栏位：" + "、".join(unsupported))

        total = len(upload_plan)
        for position, (_material, source, slot, official_name, version, present) in enumerate(upload_plan, start=1):
            display_name = _norm(_material.get("name")) or source.name
            if present:
                skipped += 1
                with get_db() as conn:
                    _event(conn, job_id, stage, f"官网已存在材料：{display_name}", {
                        "file_name": display_name, "progress_current": position, "progress_total": total,
                        "upload_state": "官网已登记，跳过重复上传", "already_present": True,
                    }, status="running")
                    conn.commit()
                continue
            with get_db() as conn:
                _event(conn, job_id, stage, f"正在上传材料 {position}/{total}：{display_name}", {
                    "file_name": display_name, "progress_current": position, "progress_total": total,
                    "upload_state": "正在通过官网 Token API 上传", "material_slot": _norm(slot.get("clmc")),
                }, status="running")
                conn.commit()
            object_path = await upload_file(source, _norm(layy.get("fyid") or layy.get("fyId")), _norm(slot.get("cllx")))
            if _material_version(_material) != version:
                raise HTTPException(409, f"上传期间材料发生变化：{display_name}")
            slot_id = _norm(slot.get("id"))
            record = {"source_key": _material_source_key(_material), "slot": _norm(slot.get("clmc")),
                      "name": official_name, "object_key": object_path, **version}
            checkpoint({**record, "pending": True})

            async def read_files():
                latest = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
                current, _, _, current_slots = _filing_detail_sections(latest)
                target = _material_slot(_material, current_slots)
                if _norm(current.get("id")) != draft_id or not target or _norm(target.get("id")) != slot_id:
                    return []
                return _slot_files(target, official_name)

            attached = await _register_material_with_readback(api_call, {
                "wjbh": object_path, "layyid": _norm(layy.get("id")), "fyId": _norm(layy.get("fyid") or layy.get("fyId")),
                "wjmc": official_name, "path": object_path, "ssclid": slot_id,
                "cllx": _norm(slot.get("cllx")), "clmc": _norm(slot.get("clmc")), "bccl": "",
                "name": official_name, "extname": source.suffix.lower().lstrip("."), "url": "",
                "xh": next_index[slot_id],
            }, read_files, _material, version)
            next_index[slot_id] += 1
            checkpoint({**record, "reference": _material_reference(attached)})
            uploaded += 1
            with get_db() as conn:
                _event(conn, job_id, stage, f"已上传并登记官网材料 {position}/{total}：{display_name}", {
                    "file_name": display_name, "progress_current": position, "progress_total": total,
                    "upload_state": "官网已接收，正在刷新真实材料页", "material_slot": _norm(slot.get("clmc")),
                }, status="running")
                conn.commit()
            # The Token API is the actual uploader.  Reload the already-open
            # read-only draft-detail page only after this file has been
            # registered, so the canvas reveals the genuine, incrementally
            # updated file list.  This page never loads the draft into the
            # court wizard, so it materialises no extra placeholder party card;
            # a visual refresh must never interrupt a court-side upload.
            try:
                async with httpx.AsyncClient(timeout=12) as client:
                    await client.post(f"http://127.0.0.1:{int(os.environ.get('PORT', '8000'))}/api/case-manager/court-online/browser/refresh-filing-materials", json={
                        "draft_id": _norm(layy.get("id")),
                    })
            except Exception:
                pass
        with get_db() as conn:
            if not agent_only:
                conn.execute("UPDATE automated_filing_jobs SET status='api_materials_uploaded',updated_at=? WHERE id=?", (_now(), job_id))
            report = _complete_agent_sync if agent_only else _event
            report(conn, job_id, "api_materials", "代理材料已同步" if agent_only else "材料已上传并登记到官网草稿",
                   {"uploaded": uploaded, "already_present": skipped, "progress_total": total})
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    @app.post("/api/automated-filing/jobs/{job_id}/api-execute/service-address")
    @require_filing_account
    async def api_execute_service_address(job_id: int, replace: bool = False):
        """Generate and register the official online service-address confirmation.

        The court page requires a pre-existing postal-address record and a
        saved signature. Use the designated or sole signature on this account.
        """
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        facts = job["facts"]
        draft_id = _norm(facts.get("api_draft_id"))
        if not draft_id:
            raise HTTPException(status_code=409, detail="尚未创建官网草稿，不能生成送达地址确认书")
        detail = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
        if not isinstance(detail, dict):
            raise HTTPException(status_code=502, detail="未能读取官网草稿详情")
        layy, _parties, _agents, slots = _filing_detail_sections(detail)
        if not _generate_service_online(job["materials"]):
            attached = _service_address_is_attached(slots)
            if replace:
                raise HTTPException(409, "本案未选择在线生成送达地址确认书，已保留原件")
            message = "已按选择保留送达地址确认书" if attached else "未选择在线生成送达地址确认书，请在官网核对"
            with get_db() as conn:
                conn.execute("UPDATE automated_filing_jobs SET status='api_service_address_generated',updated_at=? WHERE id=?", (_now(), job_id))
                _event(conn, job_id, "api_service_address", message, {"skipped": True, "verification_warning": "" if attached else message})
                conn.commit()
                return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        service_slot = _service_address_slot(slots)
        if not service_slot:
            raise HTTPException(status_code=422, detail="官网草稿没有送达地址确认书上传栏位")
        already_attached = _service_address_is_attached(slots)
        signature, address_id = None, ""
        address_warning = "官网已有送达地址确认书，无法自动核对其内容，请在官网确认" if already_attached and not replace else ""
        if not already_attached or replace:
            address_id, address_warning, signature = await _service_address_inputs(
                api_call, facts.get("service_contact"),
            )
        if already_attached and replace:
            # The user has selected a specific saved electronic signature.  To
            # avoid retaining a confirmation generated with another signature,
            # remove only the current draft's confirmation file(s), then attach
            # a freshly generated replacement below.
            for file_item in service_slot.get("wjs") or []:
                if not isinstance(file_item, dict) or not _norm(file_item.get("id")):
                    continue
                delete_payload = dict(service_slot)
                delete_payload.update({
                    "id": _norm(file_item.get("id")), "layyid": _norm(layy.get("id")),
                    "fyId": _norm(layy.get("fyid") or layy.get("fyId")),
                    "ssclid": _norm(service_slot.get("ssclid") or service_slot.get("id")),
                    "path": "layy", "ywlx": "layy",
                })
                await api_call("POST", "/yzw-zxfw-lafw/api/v3/layy/ssclfj/delete", delete_payload)
            detail = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
            _detail_layy, _detail_parties, _detail_agents, slots = _filing_detail_sections(detail)
            service_slot = _service_address_slot(slots)
            if not service_slot or _service_address_is_attached(slots):
                raise HTTPException(status_code=502, detail="官网未移除原送达地址确认书，已停止替换")
            already_attached = False
        if signature:
            # The material page does not use the case-space ``isMake`` flag.
            # It posts the configured upload slot to this endpoint, which both
            # creates the PDF and attaches it to the draft's required slot.
            payload = _service_address_payload(service_slot, layy, facts.get("service_contact"), address_id, signature)
            await api_call("POST", "/yzw-zxfw-lafw/api/v3/layy/ssclfj/upload", payload)
            verified = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
            _verified_layy, _verified_parties, _verified_agents, verified_slots = _filing_detail_sections(verified)
            if not _service_address_is_attached(verified_slots):
                raise HTTPException(status_code=502, detail="官网未将送达地址确认书挂入立案材料栏位")
        with get_db() as conn:
            conn.execute("UPDATE automated_filing_jobs SET status='api_service_address_generated',updated_at=? WHERE id=?", (_now(), job_id))
            _event(conn, job_id, "api_service_address", "已确认官网草稿已附送达地址确认书", {
                "already_present": already_attached, "replaced": replace,
                "signature_version": _norm((signature or {}).get("version")),
                "signature_time": _norm((signature or {}).get("qssj")),
                "verification_warning": address_warning,
            })
            conn.commit()
            return _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())

    async def run_token_api_execution(job_id: int, account_id: str) -> None:
        stages = [
            ("api_create_draft", "api_creating_draft", "正在通过 Token API 创建官网草稿", api_execute_create_draft),
            ("api_basic_info", "api_writing_basic_info", "正在通过 Token API 写入基本信息", api_execute_basic_info),
            ("api_materials", "api_uploading_materials", "正在通过 Token API 上传材料", api_execute_materials),
            ("api_ocr", "api_running_ocr", "正在自动执行官网起诉状识别", api_execute_ocr),
            ("api_parties", "api_writing_parties", "正在核对并补全官网识别的当事人", api_execute_parties),
            ("api_agent", "api_writing_agent", "正在核对并补全代理关系", api_execute_agent),
            ("api_service_address", "api_generating_service_address", "正在通过 Token API 生成送达地址确认书", api_execute_service_address),
        ]
        current_stage = "api_create_draft"
        civil_writers[job_id] = asyncio.current_task()
        try:
            # A retry must resume at the first unfinished stage.  Replaying a
            # successful POST is unsafe because the court API appends another
            # party/agent row rather than treating it as an update.
            with get_db() as conn:
                completed_stages = {stage for stage, event in _latest_api_events(conn, job_id).items()
                                    if event["status"] == "done"}
            for stage, running_status, message, operation in stages:
                current_stage = stage
                if stage in completed_stages:
                    continue
                with get_db() as conn:
                    conn.execute("UPDATE automated_filing_jobs SET status=?,updated_at=? WHERE id=?", (running_status, _now(), job_id))
                    _event(conn, job_id, stage, message, status="running")
                    conn.commit()
                # Do not drive the official browser during Token execution.
                # Besides being unnecessary for the API workflow, loading a
                # draft back into the court wizard shares its local session
                # state and can cause the wizard to materialise an additional
                # blank party card.  Token API calls are the sole writer for
                # an automated-filing draft; the workbench shows only their
                # read-back result.
                if active_account_id() != account_id:
                    raise HTTPException(status_code=409, detail="一张网账号已切换，请切回开始本次立案的账号后继续")
                with filing_account_scope(account_id):
                    await operation(job_id)
            with get_db() as conn:
                conn.execute("UPDATE automated_filing_jobs SET status='api_service_address_generated',updated_at=? WHERE id=?",
                             (_now(), job_id))
                conn.commit()
        except Exception as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            if not detail:
                detail = f"{type(exc).__name__}: {str(repr(exc))}"
            logger.exception("Token API 分项执行失败（stage=%s job=%s）", current_stage, job_id)
            with get_db() as conn:
                conn.execute("UPDATE automated_filing_jobs SET status='api_failed',updated_at=? WHERE id=?", (_now(), job_id))
                _event(conn, job_id, current_stage, "Token API 分项执行未完成", {"error": str(detail)}, status="failed")
                conn.commit()
        finally:
            civil_writers.pop(job_id, None)
            running_api_jobs.discard(job_id)

    @app.post("/api/automated-filing/jobs/{job_id}/api-execute")
    async def start_token_api_execution(job_id: int, expected_revision: str = "", opponent_phones_confirmed: bool = False):
        """Start the complete non-submission Token API workflow in the background."""
        recover_interrupted_api_execution(get_db, running_api_jobs, job_id)
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        if job["facts"].get("filing_kind") == "execution":
            raise HTTPException(status_code=409, detail="申请执行官网流程尚待验证")
        if job_id in running_api_jobs:
            return {"ok": True, "started": False, "message": "Token API 已在执行中"}
        if expected_revision and expected_revision != job["revision"]:
            raise HTTPException(409, "任务发生更改，请刷新后重试")
        if _norm(job["facts"].get("claim_amount")) and not _official_claim_amount(job["facts"]["claim_amount"]):
            raise HTTPException(422, _CLAIM_AMOUNT_ERROR)
        if job["status"] not in {"confirmed", "api_failed", "api_draft_created", "api_basic_info_written", "api_materials_uploaded", "api_ocr_completed", "api_parties_written", "api_agent_written", "api_service_address_generated"}:
            raise HTTPException(status_code=409, detail="请先完成立案信息确认后再启动 Token API")
        with get_db() as conn:
            require_opponent_phones(conn, job["facts"], bool(expected_revision) and opponent_phones_confirmed)
        account_id = active_account_id()
        if job["facts"].get("api_account_id") and job["facts"]["api_account_id"] != account_id:
            raise HTTPException(status_code=409, detail="请切回开始本次立案的一张网账号后继续")
        running_api_jobs.add(job_id)
        asyncio.create_task(run_token_api_execution(job_id, account_id))
        return {"ok": True, "started": True, "message": "已启动 Token API 分项执行；将在正式提交前自动停止"}

    @app.get("/api/automated-filing/jobs/{job_id}/execution-official-check")
    async def execution_check(job_id: int):
        from .execution_court import _detail, _property_files, _property_rows, execution_official_check

        with get_db() as conn:
            row = conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone()
            if not row or not str(row["real_path"]).startswith("execution:"):
                raise HTTPException(404, "申请执行任务不存在")
            job = _job_dict(conn, row)
        facts = job["facts"]
        state = facts.get("execution_run") or {}
        draft_id = _norm(state.get("draft_id"))
        if state.get("phase") != "complete" or not re.fullmatch(r"[A-Za-z0-9_-]+", draft_id):
            raise HTTPException(409, "请先完成官网草稿写入")
        if facts.get("execution_local_changes"):
            raise HTTPException(409, "本地修改尚未写入官网草稿，请更新后再复核")
        account_id = active_account_id()
        if state.get("account_id") != account_id:
            raise HTTPException(409, "请切回开始本次立案的一张网账号")
        with filing_account_scope(account_id):
            detail = _detail(await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0"))
            for clue in _property_rows(detail):
                clue["wjs"] = await _property_files(api_call, draft_id, clue)
        return {"checked_at": _now(), "revision": job["revision"],
                **execution_official_check(facts, job["materials"], state, detail,
                                           agent_address_default=job["suggested_agent_address"])}

    @app.get("/api/automated-filing/jobs/{job_id}/official-check")
    @require_filing_account(read_only=True)
    async def official_check(job_id: int):
        """Read back the official draft for the lawyer's final pre-submit check."""
        with get_db() as conn:
            job = _job_dict(conn, conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
        facts = job["facts"]
        draft_id = _norm(facts.get("api_draft_id"))
        if not draft_id:
            raise HTTPException(status_code=409, detail="尚未创建官网草稿")
        detail = await api_call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
        if not isinstance(detail, dict):
            raise HTTPException(status_code=502, detail="未能读取官网草稿详情")
        layy, official_parties, official_agents, materials = _filing_detail_sections(detail)
        effective_parties = _effective_official_parties(official_parties)
        service_made = _service_address_is_attached(materials)
        field_warnings = (_filing_basic_warnings(facts, layy) + _filing_party_warnings(facts, official_parties)
                          + _civil_attachment_warnings(job, materials) + job["package_notices"]
                          + _party_review_issues(official_parties) + _filing_agent_warnings(facts, official_agents, official_parties))
        with get_db() as conn:
            address_event = _latest_api_events(conn, job_id).get("api_service_address")
        if address_event and address_event["status"] == "done":
            warning = (address_event.get("detail") or {}).get("verification_warning")
            if warning:
                field_warnings.append(str(warning))
        return {
            "checked_at": _now(), "draft_ready": True,
            "court_name": _norm(layy.get("fymc")), "case_type": _norm(layy.get("cajlx")),
            "case_name": _norm(layy.get("ajmc")),
            # The official detail currently returns a cause code in laayMz.  The
            # lawyer-confirmed cause name is more useful for the review screen;
            # retain the official code separately for traceability.
            "cause": _norm(layy.get("laay")) or _norm(layy.get("laaymc")) or _norm(facts.get("cause")) or _norm(layy.get("laayMz")),
            "official_cause_code": _norm(layy.get("laayMz")),
            # Include named, incomplete OCR duplicates in the visible count;
            # otherwise a failed cleanup can misleadingly report 4 / 4.
            "party_count": len(effective_parties),
            "placeholder_party_count": sum(_official_placeholder(row, official_parties) for row in official_parties),
            "revision": job["revision"],
            "removed_placeholder_cards": 0, "placeholder_delete_errors": [],
            "removed_exact_duplicate_cards": 0, "exact_duplicate_delete_errors": [],
            "placeholder_no_id_count": sum(1 for item in official_parties if _official_placeholder(item, official_parties) and not item.get("id")),
            "placeholder_no_id_reason": "",
            # A compact, non-document diagnostic is returned with the final
            # review.  It makes delayed court-side duplicate creation visible
            # instead of reporting only a misleading aggregate count.
            "party_rows": [{
                "id": _norm(item.get("id")), "role": _norm(item.get("ssdw")),
                "name": _party_name(item), "identity_type": _norm(item.get("dsrlx")),
                "document_number": _norm(item.get("zzhm") or item.get("zjhm")),
                "placeholder": _official_placeholder(item, official_parties),
            } for item in official_parties if isinstance(item, dict)],
            "agent_count": len(official_agents),
            "material_count": sum(len(slot.get("wjs") or []) for slot in materials if isinstance(slot, dict)),
            "material_slots": sum(bool(slot.get("wjs")) for slot in materials if isinstance(slot, dict)),
            "service_address_generated": service_made,
            "field_warnings": list(dict.fromkeys(field_warnings)),
            "service_address_file_count": len((_service_address_slot(materials) or {}).get("wjs") or []),
            "expected_party_count": sum(len(_dedupe_parties((facts.get("party_details") or {}).get(role))) for role in PARTY_ROLE_CODES),
            "expected_agent_count": sum(max(1, len(_represented_numbers(agent, facts))) for agent in _dedupe_agents(facts.get("agents"))) if _norm(facts.get("representation_mode")) == "lawyer_agent" else 0,
            # The online confirmation is also a required uploaded material once
            # its dedicated slot has been populated, even though it has no local
            # source file in the bound folder.
            "expected_material_count": sum(1 for item in job["materials"] if item.get("selected") and item.get("readable") and not item.get("generated_online")) + int(any(item.get("selected") and item.get("generated_online") for item in job["materials"])),
        }

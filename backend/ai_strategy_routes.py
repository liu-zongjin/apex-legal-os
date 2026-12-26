"""AI strategy versions, validation, simulation and live debugging."""

from __future__ import annotations

import datetime
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from . import ai_strategy


class AIStrategyConfigRequest(BaseModel):
    config: Dict[str, Any]


class AIStrategySaveRequest(AIStrategyConfigRequest):
    change_summary: str = ""
    base_version_id: Optional[int] = None


class AIStrategySimulationRequest(AIStrategyConfigRequest):
    question: str
    source_mode: str = "hybrid"
    case_search: bool = False


class AIStrategyDebugRequest(BaseModel):
    question: str
    model: str = ""
    source_mode: str = "hybrid"
    case_search: bool = False


def create_router(get_db, *, ask_question) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ai-strategies/active")
    def api_get_active_ai_strategy():
        conn = get_db()
        try:
            strategy = ai_strategy.active_strategy(conn)
            strategy["editable_sections"] = ["classification", "retrieval", "routing", "generation"]
            strategy["security_notice"] = "来源隔离、密钥保护、引用真实性和禁止暴露内部推理为系统锁定规则。"
            return strategy
        finally:
            conn.close()


    @router.post("/api/ai-strategies/validate")
    def api_validate_ai_strategy(data: AIStrategyConfigRequest):
        return ai_strategy.validate_config(data.config)


    @router.post("/api/ai-strategies/simulate")
    def api_simulate_ai_strategy(data: AIStrategySimulationRequest):
        checked = ai_strategy.validate_config(data.config)
        if not checked["valid"]:
            return checked
        result = ai_strategy.simulate(
            data.question, checked["normalized_config"],
            source_mode=data.source_mode, case_search=data.case_search,
        )
        result["valid"] = True
        result["warnings"] = checked["warnings"]
        return result


    @router.post("/api/ai-strategies")
    def api_create_ai_strategy(data: AIStrategySaveRequest):
        conn = get_db()
        try:
            try:
                result = ai_strategy.create_and_activate(
                    conn, data.config, data.change_summary, data.base_version_id,
                )
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            if not result.get("valid"):
                raise HTTPException(status_code=422, detail=result)
            return result
        finally:
            conn.close()


    @router.get("/api/ai-strategies/versions")
    def api_list_ai_strategy_versions(limit: int = Query(50, ge=1, le=100)):
        conn = get_db()
        try:
            return {"versions": ai_strategy.list_versions(conn, limit)}
        finally:
            conn.close()


    @router.post("/api/ai-strategies/{version_id}/activate")
    def api_activate_ai_strategy(version_id: int):
        conn = get_db()
        try:
            try:
                return ai_strategy.activate_as_new_version(conn, version_id)
            except LookupError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        finally:
            conn.close()


    @router.post("/api/ai-strategies/debug-run")
    async def api_debug_run_ai_strategy(data: AIStrategyDebugRequest):
        """Run the production chain without creating an AI conversation/history record."""
        started = datetime.datetime.now()
        request_id = "debug_" + uuid.uuid4().hex[:16]
        result = await ask_question(
            question=data.question,
            model=data.model,
            article_ids=None,
            source_mode=data.source_mode,
            request_id=request_id,
            case_search=data.case_search,
        )
        result["debug_run"] = True
        result["elapsed_ms"] = int((datetime.datetime.now() - started).total_seconds() * 1000)
        return result

    return router

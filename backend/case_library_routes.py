"""Case library provider status, structured searches and saved runs."""

from __future__ import annotations

import datetime
import json
import sqlite3
from typing import Callable, List, Optional

from fastapi import APIRouter, Query, HTTPException
from pydantic import BaseModel

from .ai_config import ALURIS_MCP_URL
from .aluris_mcp import AlurisMCPError, GONGBAO_EXACT_HIT_MARKER, get_library_stats as get_aluris_library_stats
from .case_research import search_cases_structured
from .pkulaw_mcp import PkuLawMCPError, status as pkulaw_mcp_status
from .preference_routes import CASE_SEARCH_SOURCE_SOURCES, case_search_source_preference
from .yuandian_cases import source_status as yuandian_case_source_status
from .yuandian_mcp import YuandianMCPError, get_balance as get_yuandian_mcp_balance


class CaseLibrarySearchPayload(BaseModel):
    query: str
    top_k: int = 6
    verify_sources: bool = True
    project_id: Optional[int] = None
    sources: Optional[List[str]] = None


def create_router(get_db: Callable[[], sqlite3.Connection]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/case-library/status")
    async def case_library_status():
        """检查法随·案例库 MCP 连通性，并返回远端案例统计。"""
        try:
            stats = await get_aluris_library_stats()
            return {
                "connected": True,
                "name": "法随·案例库 MCP",
                "url": ALURIS_MCP_URL,
                "stats": stats,
                "optional_sources": [yuandian_case_source_status()],
            }
        except AlurisMCPError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc


    @router.get("/api/yuandian/status")
    async def yuandian_mcp_status():
        """返回元典 MCP 连通状态及当前账户可用积分。"""
        try:
            balance = await get_yuandian_mcp_balance()
            return {"ok": True, **balance}
        except YuandianMCPError as exc:
            return {"ok": False, "error": str(exc)}


    @router.get("/api/pkulaw/status")
    async def pkulaw_mcp_status_endpoint():
        """返回北大法宝 MCP 的本地配置状态；不返回授权信息。"""
        try:
            return {"ok": True, **(await pkulaw_mcp_status())}
        except PkuLawMCPError as exc:
            return {"ok": False, "error": str(exc)}


    @router.post("/api/case-library/search")
    async def case_library_search(payload: CaseLibrarySearchPayload):
        """在法律操作系统内直接调用法随权威案例检索。"""
        query = str(payload.query or "").strip()
        if not query:
            raise HTTPException(status_code=400, detail="检索问题不能为空")
        try:
            sources = payload.sources or CASE_SEARCH_SOURCE_SOURCES[case_search_source_preference(get_db)]
            research = await search_cases_structured(
                query, payload.top_k, verify_sources=payload.verify_sources, sources=sources
            )
            result = research["result"]
            now = datetime.datetime.now().isoformat()
            conn = get_db()
            memo_id = None
            try:
                if payload.project_id is not None and not conn.execute(
                    "SELECT id FROM research_projects WHERE id=?", (payload.project_id,)
                ).fetchone():
                    raise HTTPException(status_code=404, detail="研究项目不存在")
                cur = conn.execute(
                    """INSERT INTO case_search_runs
                   (project_id,query,query_plan_json,cases_json,coverage_json,metrics_json,result_markdown,created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                    (
                        payload.project_id, query,
                        json.dumps(research["query_plan"], ensure_ascii=False),
                        json.dumps(research["cases"], ensure_ascii=False),
                        json.dumps(research["coverage"], ensure_ascii=False),
                        json.dumps(research["metrics"], ensure_ascii=False),
                        result, now,
                    ),
                )
                run_id = cur.lastrowid
                if payload.project_id is not None:
                    memo_title = f"案例检索：{research['query_plan']['core_issue'][:50]}"
                    sources = [
                        {
                            "title": case.get("title", ""),
                            "case_number": case.get("case_number", ""),
                            "url": case.get("source_url", ""),
                            "verification": case.get("verification", {}),
                        }
                        for case in research["cases"]
                    ]
                    memo_cur = conn.execute(
                        """INSERT INTO research_memos
                       (project_id,title,question,markdown,sources_json,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?)""",
                        (
                            payload.project_id, memo_title, query, result,
                            json.dumps(sources, ensure_ascii=False), now, now,
                        ),
                    )
                    memo_id = memo_cur.lastrowid
                    conn.execute(
                        "UPDATE research_projects SET updated_at=? WHERE id=?",
                        (now, payload.project_id),
                    )
                conn.commit()
            finally:
                conn.close()
            official_fallback_used = GONGBAO_EXACT_HIT_MARKER in result and "aluris" in sources
            source_labels = {
                "aluris": "法随·案例库 MCP",
                "wikisource": "网络公开裁判文书案例数据库（公开存档）",
                "yuandian": "元典案例库",
            }
            used_names = [
                source_labels.get(name, name)
                for name in (research["coverage"].get("sources_used") or sources)
            ]
            source_text = " + ".join(used_names)
            if official_fallback_used:
                source_text = "法随·案例库 MCP + 最高人民法院公报官网精确校验"
            return {
                "ok": True,
                "source": source_text,
                "source_url": ALURIS_MCP_URL if "aluris" in sources else "https://zh.wikisource.org/",
                "official_fallback_used": official_fallback_used,
                "result": result,
                "query_plan": research["query_plan"],
                "cases": research["cases"],
                "coverage": research["coverage"],
                "metrics": research["metrics"],
                "retrieval_runs": research["retrieval_runs"],
                "errors": research["errors"],
                "run_id": run_id,
                "project_id": payload.project_id,
                "memo_id": memo_id,
            }
        except AlurisMCPError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc


    @router.get("/api/case-library/search-runs")
    def list_case_library_search_runs(limit: int = 50, project_id: Optional[int] = None):
        safe_limit = max(1, min(int(limit or 50), 200))
        conn = get_db()
        if project_id is None:
            rows = conn.execute(
                """SELECT id,project_id,query,coverage_json,metrics_json,created_at
               FROM case_search_runs ORDER BY id DESC LIMIT ?""",
                (safe_limit,),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT id,project_id,query,coverage_json,metrics_json,created_at
               FROM case_search_runs WHERE project_id=? ORDER BY id DESC LIMIT ?""",
                (project_id, safe_limit),
            ).fetchall()
        conn.close()
        runs = []
        for row in rows:
            item = dict(row)
            item["coverage"] = json.loads(item.pop("coverage_json") or "{}")
            item["metrics"] = json.loads(item.pop("metrics_json") or "{}")
            runs.append(item)
        return {"runs": runs}


    @router.get("/api/case-library/search-runs/{run_id}")
    def get_case_library_search_run(run_id: int):
        conn = get_db()
        row = conn.execute("SELECT * FROM case_search_runs WHERE id=?", (run_id,)).fetchone()
        conn.close()
        if not row:
            raise HTTPException(status_code=404, detail="案例检索记录不存在")
        item = dict(row)
        for key in ("query_plan", "cases", "coverage", "metrics"):
            item[key] = json.loads(item.pop(f"{key}_json") or ("[]" if key == "cases" else "{}"))
        return item

    return router


def create_cached_source_router() -> tuple[APIRouter, Callable]:
    router = APIRouter()

    @router.get('/api/public-case/cached-source')
    def public_case_cached_source(title: str = Query(..., min_length=1, max_length=512)):
        from .public_case_web import cached_source_record
        record = cached_source_record(title)
        if record is None:
            raise HTTPException(status_code=404, detail='没有保存该页面的来源文本')
        return record

    return router, public_case_cached_source

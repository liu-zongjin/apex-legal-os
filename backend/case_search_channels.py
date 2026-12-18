"""Explicit, request-scoped database access for the standalone case researcher."""
from __future__ import annotations

import asyncio
import json
import re

from fastapi import HTTPException

from . import mcp_manager

CASE_DATABASES = ("aluris", "yuandian_case", "pkulaw_case", "qcc_case")


def case_source_options(allowed):
    """Local configuration only. Do not probe a server or return endpoint credentials."""
    options = []
    for key in CASE_DATABASES:
        server = mcp_manager._server_payload(mcp_manager._definition(key))
        options.append(dict(id=key, name=server["name"], configured=server["configured"],
                            allowed=key in allowed, usable=bool(server["usable"] and key in allowed)))
    return options


def confirmed_databases(selection, consent, options):
    ids = tuple(dict.fromkeys(v.strip() for v in selection.split(",") if v.strip()))
    if not consent:
        raise HTTPException(409, "请先确认本次使用专业法律数据库 MCP 会消耗对应第三方积分。")
    if not ids or not set(ids).issubset(CASE_DATABASES):
        raise HTTPException(400, "请指定至少一个有效的案例数据库。")
    available = {item["id"] for item in options if item["usable"]}
    if not set(ids).issubset(available):
        raise HTTPException(409, "所选案例库未配置或当前策略未启用。请检查配置后重新选择，本次未调用数据库。")
    return ids


async def _fetch(provider, query):
    if provider == "aluris":
        from .aluris_mcp import call_aluris_tool
        from .case_research import parse_case_search_markdown
        # The general-purpose wrapper also queries the public gazette.
        raw = await call_aluris_tool("search_authoritative_cases", {"query": query[:1000], "top_k": 6})
        return parse_case_search_markdown(raw, provider), False
    if provider == "qcc_case":
        from .qcc_mcp import search_cases, _json_value
        raw = await search_cases(query, top_k=6)
        rows = []
        for part in raw.split("\n\n---\n\n"):
            payload = _json_value(re.sub(r"^【[^\n]+】\s*", "", part.strip()))
            if isinstance(payload, dict) and isinstance(payload.get("案例列表"), list):
                rows.extend(payload["案例列表"])
        return rows, False
    if provider == "yuandian_case":
        from .yuandian_mcp import research_cases as search_cases
    elif provider == "pkulaw_case":
        from .pkulaw_mcp import search_cases
    else:
        raise ValueError("未知案例库")
    result = await search_cases(query, top_k=6)
    return json.loads(result["result"])["案例"], bool(result.get("errors"))


def _candidate(provider, label, row):
    from .case_research import _calendar_date
    from .public_case_web import _CASE_NUMBER_RE, _holding, adjudicated_facts
    if not isinstance(row, dict):
        return None

    def field(*keys):
        return next((row[k].strip() for k in keys if isinstance(row.get(k), str) and row[k].strip()), "")

    number = field("案号", "case_number")
    if not _CASE_NUMBER_RE.fullmatch(number):
        return None
    excerpt = field("裁判依据片段", "裁判观点", "案例摘要", "裁判要旨", "案件摘要",
                    "matched_excerpt", "holding", "factual_summary", "关键事实")
    # Digests and snippets stay leads. Only a matched detail with an identifiable
    # court reasoning section is eligible for the same quotation checks as web cases.
    detail = provider == "yuandian_case" and row.get("同案详情原文") is True
    holding = _holding(excerpt) if detail else ""
    facts = adjudicated_facts(excerpt) if holding else ""
    url = field("原文链接", "source_url")
    if not re.fullmatch(r"https?://[^\s/?#@\[\]()<>]+(?:[/?#][^\s\[\]()<>]*)?", url):
        url = ""
    return dict(title=field("案名", "案件标题", "案件名称", "案例名称", "title")[:240] or number,
                court=field("法院", "审理法院", "court")[:100], case_number=number,
                judgment_date=_calendar_date(field("裁判日期", "判决日期", "judgment_date")),
                source=label + " MCP" + ("（同案详情节选）" if holding else ""),
                source_kind="case_mcp", source_url=url, retrieved_by=[provider],
                viewpoint="neutral", body_fetched=bool(holding), matched_excerpt=excerpt[:1600],
                holding=holding, adjudicated_facts=facts, facts_text=facts,
                factual_summary=field("关键事实", "factual_summary")[:1000] or facts)


async def search_case_databases(query, providers):
    async def retrieve(provider):
        name = mcp_manager._definition(provider)["name"]
        warning = ""
        cases = []
        try:
            rows, partial = await asyncio.wait_for(_fetch(provider, query), timeout=52)
            cases = [c for c in (_candidate(provider, name, row) for row in rows) if c]
            if partial:
                warning = "部分检索或详情读取未完成"
        except asyncio.TimeoutError:
            warning = "检索超时，未自动重试"
        except Exception:
            # Isolate failures across providers. A vendor exception may contain a key or request URL.
            warning = "未取得可用结果，请核对服务状态、配置及第三方积分"
        run = dict(source=provider, query=query, result_count=len(cases), channel="mcp", name=name)
        error = dict(source=name, message=warning, channel="mcp") if warning else None
        return cases, run, error

    results = await asyncio.gather(*(retrieve(key) for key in dict.fromkeys(providers)))
    return {"cases": [c for rows, _, _ in results for c in rows],
            "retrieval_runs": [run for _, run, _ in results],
            "errors": [e for _, _, e in results if e]}

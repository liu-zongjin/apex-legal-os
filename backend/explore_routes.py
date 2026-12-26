"""Explore page, enterprise intelligence, legal search and verified batch import."""

from __future__ import annotations

import sqlite3

import aiofiles
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import HTMLResponse

from . import article_authors, explore_search
from .article_text import (
    _find_explore_article, _valid_explore_original, extract_summary,
    extract_text_with_structure, html_to_processing_text, is_meaningful_article_text, normalize_content,
)
from .domain_classification import classify_domains
from .finchina_mcp import FinChinaError, query_company_intelligence


def create_router(get_db, *, frontend_dir, save_article, generate_summary) -> APIRouter:
    router = APIRouter()

    @router.get("/knowledge-expand")
    async def knowledge_expand_page():
        """探索页面"""
        file_path = frontend_dir / "knowledge-expand.html"
        if file_path.exists():
            async with aiofiles.open(str(file_path), mode='r', encoding='utf-8') as f:
                content = await f.read()
            headers = {
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache"
            }
            return HTMLResponse(content=content, headers=headers)
        else:
            raise HTTPException(status_code=404, detail="探索页面不存在")


    @router.get("/api/knowledge-expand/enterprise-options")
    def knowledge_expand_enterprise_options(q: str = ""):
        """Search legal entities from both client and opponent information libraries."""
        keyword = str(q or "").strip()[:120]
        with get_db() as conn:
            existing_tables = {
                row[0]
                for row in conn.execute(
                    """SELECT name FROM sqlite_master
                   WHERE type='table' AND name IN ('case_manager_clients','case_manager_opponents')"""
                ).fetchall()
            }
            if not existing_tables:
                return {"companies": [], "total": 0, "query": keyword}

            candidates = []
            if "case_manager_clients" in existing_tables:
                candidates.append(
                    """SELECT id,trim(name) AS name,upper(trim(identity_code)) AS identity_code,industry,region,updated_at,
                          '客户信息库' AS library,0 AS library_priority
                   FROM case_manager_clients
                   WHERE trim(COALESCE(name,''))<>'' AND trim(client_type)='单位'"""
                )
            if "case_manager_opponents" in existing_tables:
                candidates.append(
                    """SELECT id,trim(name) AS name,upper(trim(identity_code)) AS identity_code,industry,region,updated_at,
                          '对方信息库' AS library,1 AS library_priority
                   FROM case_manager_opponents
                   WHERE trim(COALESCE(name,''))<>'' AND trim(opponent_type)='单位'"""
                )

            candidate_sql = " UNION ALL ".join(candidates)
            params = []
            filter_sql = ""
            if keyword:
                escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                pattern = f"%{escaped}%"
                filter_sql = "WHERE name LIKE ? ESCAPE '\\' OR identity_code LIKE ? ESCAPE '\\'"
                params.extend([pattern, pattern])

            cte = f"""WITH candidates AS ({candidate_sql}),
            filtered AS (SELECT * FROM candidates {filter_sql}),
            ranked AS (
                SELECT *,ROW_NUMBER() OVER (
                    PARTITION BY name ORDER BY COALESCE(identity_code,'')='',library_priority ASC,updated_at DESC,id DESC
                ) AS name_rank
                FROM filtered
            ),
            sources AS (
                SELECT name,GROUP_CONCAT(library,'、') AS libraries
                FROM (SELECT DISTINCT name,library,library_priority FROM filtered ORDER BY library_priority)
                GROUP BY name
            )"""
            total = conn.execute(
                f"{cte} SELECT COUNT(DISTINCT name) FROM filtered",
                params,
            ).fetchone()[0]
            order_params = list(params)
            if keyword:
                order_sql = ("CASE WHEN r.identity_code=? COLLATE NOCASE OR r.name=? THEN 0 "
                             "WHEN r.name LIKE ? ESCAPE '\\' OR r.identity_code LIKE ? ESCAPE '\\' THEN 1 ELSE 2 END,")
                order_params.extend([keyword, keyword, f"{escaped}%", f"{escaped}%"])
            else:
                order_sql = ""
            limit = 50 if keyword else 20
            rows = conn.execute(
                f"""{cte}
                SELECT r.id,r.name,r.identity_code,r.industry,r.region,s.libraries AS library
                FROM ranked r JOIN sources s ON s.name=r.name
                WHERE r.name_rank=1
                ORDER BY {order_sql} r.updated_at DESC,r.name ASC LIMIT {limit}""",
                order_params,
            ).fetchall()
        return {"companies": [dict(row) for row in rows], "total": int(total or 0), "query": keyword}


    @router.post("/api/knowledge-expand/enterprise-intelligence")
    async def knowledge_expand_enterprise_intelligence(request: Request):
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("invalid request payload")
            days = int(body.get("days") or 7)
            limit = int(body.get("limit_per_category") or 50)
        except (OverflowError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="企业情报查询参数无效") from exc
        try:
            return await query_company_intelligence(
                body.get("companies", []),
                body.get("categories", ["judicial", "penalty", "news"]),
                days=days,
                limit_per_category=limit,
            )
        except FinChinaError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


    @router.post("/api/knowledge-expand/search")
    async def knowledge_expand_search(request: Request):
        """
    检索指定时间范围内权威来源发布的指定领域相关文章。
    返回最多100条结果，并返回各来源的抓取诊断。
    支持参数：
    - domains: 专业领域列表
    - sources: 来源名称列表（空则使用所有来源）
    - days: 近N天（如 3, 7, 30）
    - date_from: 自定义起始日期（YYYY-MM-DD）
    - date_to: 自定义结束日期（YYYY-MM-DD）
    - query: 可选主题。空格连接共现词，逗号或顿号分隔备选主题。
    """
        return await explore_search.search(
            request, get_db=get_db, extract_text_with_structure=extract_text_with_structure,
        )


    @router.post("/api/knowledge-expand/import-batch")
    async def knowledge_expand_import_batch(request: Request, background_tasks: BackgroundTasks):
        """安全批量导入探索中已完成正文验证的结果，单次最多20条。"""
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误")

        items = payload.get("items", []) if isinstance(payload, dict) else []
        if not isinstance(items, list) or not items:
            raise HTTPException(status_code=400, detail="请至少选择一条正文已验证内容")
        if len(items) > 20:
            raise HTTPException(status_code=400, detail="单次最多批量导入20条内容")

        results = []
        imported = duplicates = failed = 0
        for raw_item in items:
            item = raw_item if isinstance(raw_item, dict) else {}
            url = str(item.get("url", "") or "").strip()
            title = str(item.get("title", "") or "").strip()
            source = str(item.get("source_name") or item.get("source") or "").strip()
            pre_content = str(item.get("body_text", "") or "")
            author = str(item.get("author", "") or "").strip()

            try:
                if item.get("verification_level") != "content_verified":
                    raise ValueError("仅正文已验证内容可批量入库")
                if not title or not _valid_explore_original(url):
                    raise ValueError("标题缺失或原文链接无效")
                with get_db() as conn:
                    existing = _find_explore_article(conn, url)
                if existing:
                    duplicates += 1
                    results.append({"url": url, "status": "duplicate", "article_id": existing})
                    continue
                if not pre_content or len(pre_content) > 200000:
                    raise ValueError("正文为空或超出单篇长度限制")

                content = normalize_content(pre_content)
                processing_text = html_to_processing_text(content)
                if not is_meaningful_article_text(processing_text, min_len=50):
                    raise ValueError("正文内容不足，无法入库")

                summary = extract_summary(processing_text)
                domains = classify_domains(processing_text, title=title, summary=summary)
                tags = [f"来源:{source}"] if source else []

                try:
                    article_id = save_article(
                        title=title,
                        content=content,
                        summary=summary,
                        domains=domains,
                        source_type="url",
                        source_url=url,
                        tags=tags,
                        auto_author=article_authors.identify_author(title, processing_text, url, byline=author),
                        check_duplicate=True,
                    )
                    if is_meaningful_article_text(processing_text, min_len=80):
                        background_tasks.add_task(generate_summary, article_id, title, processing_text, summary)
                    imported += 1
                    results.append({"url": url, "status": "imported", "article_id": article_id})
                except (ValueError, sqlite3.IntegrityError):
                    with get_db() as conn:
                        existing = _find_explore_article(conn, url, content)
                    if not existing:
                        raise ValueError("无法定位相同正文，请先核对知识库中的相似文章")
                    duplicates += 1
                    results.append({"url": url, "status": "duplicate", "article_id": existing})
            except Exception as item_error:
                failed += 1
                results.append({"url": url, "status": "failed", "message": str(item_error)})

        return {
            "total": len(items),
            "imported": imported,
            "duplicates": duplicates,
            "failed": failed,
            "results": results,
        }

    return router

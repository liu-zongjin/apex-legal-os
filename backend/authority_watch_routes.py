"""Authority monitor compatibility routes backed by the existing radar pipeline."""

import asyncio
import datetime
import json
import sqlite3
from typing import Callable, NamedTuple

from anyio import from_thread
from fastapi import APIRouter, Form, HTTPException
from pydantic import BaseModel, Field

from .article_authors import identify_author


class AuthorityWatchTaskPayload(BaseModel):
    name: str
    domains: list = []
    keywords: list = []
    sources: list = []
    frequency_hours: int = Field(default=24, ge=0, le=8760)
    enabled: int = Field(default=1, ge=0, le=1)


class AuthorityWatchRoutes(NamedTuple):
    router: APIRouter
    import_result: Callable[[int], dict]


def create_router(
    get_db: Callable[[], sqlite3.Connection],
    *,
    run_radar_task,
    delete_radar_task,
    fetch_webpage,
    plain_article_text,
    normalize_content,
    compute_hash,
    classify_domains,
    extract_summary,
    save_article,
    is_meaningful_article_text,
    generate_and_store_ai_summary,
    add_article_to_research_project,
) -> AuthorityWatchRoutes:
    router = APIRouter()

    def _watch_task_to_dict(row) -> dict:
        data = dict(row)
        for key in ("domains", "keywords", "sources"):
            try:
                data[key] = json.loads(data.get(key) or "[]")
            except Exception:
                data[key] = []
        return data


    @router.get("/api/authority-watch/tasks")
    def list_authority_watch_tasks():
        with get_db() as conn:
            rows = conn.execute("SELECT * FROM authority_watch_tasks ORDER BY updated_at DESC").fetchall()
        return {"tasks": [_watch_task_to_dict(row) for row in rows]}


    @router.post("/api/authority-watch/tasks")
    def create_authority_watch_task(payload: AuthorityWatchTaskPayload):
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        cur = conn.execute(
            "INSERT INTO authority_watch_tasks (name, domains, keywords, sources, frequency_hours, enabled, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (payload.name, json.dumps(payload.domains, ensure_ascii=False), json.dumps(payload.keywords, ensure_ascii=False), json.dumps(payload.sources, ensure_ascii=False), payload.frequency_hours or 24, int(payload.enabled), now, now)
        )
        conn.commit()
        task = _watch_task_to_dict(conn.execute("SELECT * FROM authority_watch_tasks WHERE id=?", (cur.lastrowid,)).fetchone())
        conn.close()
        return task


    @router.put("/api/authority-watch/tasks/{task_id}")
    def update_authority_watch_task(task_id: int, payload: AuthorityWatchTaskPayload):
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        cur = conn.execute(
            """UPDATE authority_watch_tasks SET name=?, domains=?, keywords=?, sources=?, frequency_hours=?, enabled=?,
               updated_at=CASE WHEN last_status='running' THEN updated_at ELSE ? END WHERE id=?""",
            (payload.name, json.dumps(payload.domains, ensure_ascii=False), json.dumps(payload.keywords, ensure_ascii=False), json.dumps(payload.sources, ensure_ascii=False), payload.frequency_hours or 24, int(payload.enabled), now, task_id)
        )
        if cur.rowcount == 0:
            conn.close()
            raise HTTPException(status_code=404, detail="监控任务不存在")
        conn.commit()
        task = _watch_task_to_dict(conn.execute("SELECT * FROM authority_watch_tasks WHERE id=?", (task_id,)).fetchone())
        conn.close()
        return task


    @router.delete("/api/authority-watch/tasks/{task_id}")
    def delete_authority_watch_task(task_id: int):
        return delete_radar_task(task_id)


    @router.post("/api/authority-watch/tasks/{task_id}/run")
    async def run_authority_watch_task(task_id: int):
        """兼容旧入口，统一复用探索雷达流水线。"""
        return await run_radar_task(task_id)


    @router.get("/api/authority-watch/results")
    def list_authority_watch_results(status: str = ""):
        conn = get_db()
        where = []
        if status == "unread":
            where.append("is_read=0 AND is_ignored=0")
        elif status == "importable":
            where.append("is_imported=0 AND is_ignored=0")
        elif status == "imported":
            where.append("is_imported=1")
        elif status == "ignored":
            where.append("is_ignored=1")
        sql = "SELECT * FROM authority_watch_results"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY created_at DESC LIMIT 200"
        rows = conn.execute(sql).fetchall()
        conn.close()
        return {"results": [dict(r) for r in rows]}


    @router.post("/api/authority-watch/results/{result_id}/import")
    def import_authority_watch_result(result_id: int):
        with get_db() as conn:
            row = conn.execute("SELECT * FROM authority_watch_results WHERE id=?", (result_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="监控结果不存在")
            if row["verification_level"] == "structured_data" or not row["url"].startswith(("http://", "https://")):
                raise HTTPException(status_code=400, detail="仅带原文链接的法律资料可以入库")
            existing = conn.execute(
                "SELECT id FROM articles WHERE id=? OR source_url=? ORDER BY id DESC LIMIT 1",
                (row["imported_article_id"], row["url"]),
            ).fetchone()

        article_id = existing["id"] if existing else None
        already_imported = bool(article_id)
        if not article_id:
            title, content = row["title"], row["body_text"] or ""
            article_data = {}
            cached_excerpt = "\n\n" in content and content.split("\n\n", 1)[1].strip() == (row["summary"] or "").strip()
            if (row["verification_level"] != "content_verified" or cached_excerpt
                    or not is_meaningful_article_text(plain_article_text(content), min_len=80)):
                # The source may be temporarily inaccessible. A cached verified body can
                # still be imported; titles and search snippets are never substituted.
                try:
                    article_data = fetch_webpage(row["url"])
                    content = article_data.get("content") or ""
                    title = article_data.get("title") or title
                except Exception as exc:
                    raise HTTPException(status_code=422, detail="暂未能取得可入库的原文，请打开来源核验后重试") from exc
            content = normalize_content(content)
            article_text = plain_article_text(content)
            if not is_meaningful_article_text(article_text, min_len=80):
                raise HTTPException(status_code=422, detail="原文正文不足，请打开来源核验后重试")
            summary = extract_summary(article_text)
            domains = classify_domains(article_text, title=title, summary=summary)
            if domains == ["综合法律"]:
                domains = [row["domain"]] if row["domain"] else []
            try:
                article_id = save_article(title, content, summary, domains, "url", source_url=row["url"],
                                          auto_author=identify_author(title, article_text, row["url"],
                                                                      byline=article_data.get("author", ""),
                                                                      account=article_data.get("account", "")),
                                          tags=[row["source_name"]] if row["source_name"] else [])
            except (ValueError, sqlite3.IntegrityError):
                with get_db() as conn:
                    existing = conn.execute(
                        "SELECT id FROM articles WHERE source_url=? OR source_hash=? ORDER BY id DESC LIMIT 1",
                        (row["url"], compute_hash(content[:2000])),
                    ).fetchone()
                if not existing:
                    raise
                article_id = existing["id"]
                already_imported = True
        with get_db() as conn:
            conn.execute(
                "UPDATE authority_watch_results SET is_imported=1, imported_article_id=?, is_read=1 WHERE id=?",
                (article_id, result_id),
            )
            conn.commit()
        if not already_imported:
            def schedule_summary():
                asyncio.create_task(generate_and_store_ai_summary(article_id, title, article_text, summary))

            # Both legacy HTTP and radar batch imports use an AnyIO worker.
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                from_thread.run_sync(schedule_summary)
            else:
                schedule_summary()
        return {"success": True, "article_id": article_id, "already_imported": already_imported}


    @router.post("/api/authority-watch/results/{result_id}/add-to-project")
    def add_watch_result_to_project(result_id: int, project_id: int = Form(...)):
        with get_db() as conn:
            if not conn.execute("SELECT 1 FROM research_projects WHERE id=?", (project_id,)).fetchone():
                raise HTTPException(status_code=404, detail="研究项目不存在")
        imported = import_authority_watch_result(result_id)
        article_id = imported.get("article_id")
        if not article_id:
            raise HTTPException(status_code=500, detail="入库失败，无法加入项目")
        return add_article_to_research_project(project_id, article_id, added_from="authority_watch")

    return AuthorityWatchRoutes(router, import_authority_watch_result)

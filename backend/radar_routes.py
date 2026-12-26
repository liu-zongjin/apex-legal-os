"""Explore monitoring tasks, original links, inbox actions and daily digests."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import quote, urlparse

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from . import radar_digest, radar_tasks
from .ask_local_search import escape_like_pattern


class RadarReadScope(BaseModel):
    task_id: int = 0
    domain: str = ""
    source: str = ""
    verification: str = ""
    q: str = ""
    through_result_id: Optional[int] = None


async def _radar_request_body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="请求格式错误") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="请求格式错误")
    return body


def _is_wechat_temporary_url(url: str = "", source_name: str = "") -> bool:
    parsed = urlparse(url or "")
    host = parsed.netloc.lower()
    return (
        "微信" in (source_name or "")
        or host.endswith("mp.weixin.qq.com")
        or host.endswith("weixin.sogou.com")
    )


def _sogou_wechat_search_url(title: str) -> str:
    """生成可直接打开的搜狗微信搜索页；搜狗查询框只保留前 40 个字符。"""
    query = re.sub(r"\s+", " ", title or "").strip()[:40]
    return "https://weixin.sogou.com/weixin?type=2&s_from=input&ie=utf8&query=" + quote(query)


def _is_expiring_sogou_wechat_link(url: str = "") -> bool:
    """搜狗 /link 跳转地址依赖临时 token，保存后不再作为可复用原文链接。"""
    parsed = urlparse(url or "")
    return parsed.netloc.lower().endswith("weixin.sogou.com") and parsed.path.lower().startswith("/link")


def _radar_inbox_scope(status: str, task_id: int, domain: str, source: str, verification: str, q: str):
    states = {
        "unread": "r.is_read=0 AND r.is_ignored=0", "read": "r.is_read=1 AND r.is_ignored=0",
        "ignored": "r.is_ignored=1", "imported": "r.is_imported=1",
    }
    where, args = [states.get(status, "1=1")], []
    if task_id:
        where.append("EXISTS (SELECT 1 FROM authority_watch_result_tasks rt WHERE rt.result_id=r.id AND rt.task_id=?)")
        args.append(task_id)
    for field, value in (("domain", domain), ("source_name", source), ("verification_level", verification)):
        if value:
            where.append(f"r.{field}=?")
            args.append(value)
    if query := q.strip()[:120]:
        pattern = f"%{escape_like_pattern(query)}%"
        where.append("(r.title LIKE ? ESCAPE '\\' OR r.summary LIKE ? ESCAPE '\\' OR r.source_name LIKE ? ESCAPE '\\')")
        args.extend([pattern] * 3)
    return " AND ".join(where), args


def create_router(get_db, *, clock, run_task, import_result, generate_digest) -> APIRouter:
    router = APIRouter()

    @router.get("/api/knowledge-expand/radars")
    def list_knowledge_radars():
        return radar_tasks.list_radars(get_db)


    @router.post("/api/knowledge-expand/radars")
    async def create_knowledge_radar(request: Request):
        body = await _radar_request_body(request)
        return radar_tasks.create_radar(body, get_db=get_db, clock=clock)


    @router.put("/api/knowledge-expand/radars/{task_id}")
    async def update_knowledge_radar(task_id: int, request: Request):
        body = await _radar_request_body(request)
        return radar_tasks.update_radar(task_id, body, get_db=get_db, clock=clock)


    @router.delete("/api/knowledge-expand/radars/{task_id}")
    def delete_knowledge_radar(task_id: int):
        return radar_tasks.delete_radar(task_id, get_db=get_db, clock=clock)


    @router.post("/api/knowledge-expand/radars/{task_id}/run")
    async def run_knowledge_radar(task_id: int):
        return await run_task(task_id)


    @router.get("/api/knowledge-expand/original-url/{result_id}")
    async def resolve_knowledge_expand_original_url(result_id: int):
        with get_db() as conn:
            row = conn.execute("SELECT id,title,url,source_name,domain,published_at,summary,body_text FROM authority_watch_results WHERE id=?", (result_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="情报不存在")
        original_url = row["url"] or ""
        if _is_expiring_sogou_wechat_link(original_url) or (_is_wechat_temporary_url(original_url, row["source_name"] or "") and not original_url):
            return {
                "url": _sogou_wechat_search_url(row["title"] or ""),
                "status": "search_fallback",
                "message": "微信公众号原链接已失效，已直接打开搜狗微信搜索页",
                "original_url": original_url,
            }
        return {"url": original_url, "status": "original", "message": "原文链接可直接打开", "original_url": original_url}


    @router.get("/api/knowledge-expand/radar-results/{result_id}")
    def get_radar_result_detail(result_id: int):
        """返回新情报/简报中的完整记录，供结构化数据在应用内查看详情。"""
        with get_db() as conn:
            row = conn.execute("SELECT * FROM authority_watch_results WHERE id=?", (result_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="情报不存在")
            data = dict(row)
            task_rows = conn.execute(
                """SELECT t.id,t.name FROM authority_watch_result_tasks rt
               JOIN authority_watch_tasks t ON t.id=rt.task_id
               WHERE rt.result_id=? ORDER BY rt.first_seen_at""",
                (result_id,),
            ).fetchall()
        data["radar_ids"] = [r["id"] for r in task_rows]
        data["radar_names"] = [r["name"] for r in task_rows]
        return data


    @router.get("/api/knowledge-expand/open-original/{result_id}")
    async def redirect_knowledge_expand_original(result_id: int):
        resolved = await resolve_knowledge_expand_original_url(result_id)
        url = resolved.get("url") or ""
        if not url:
            raise HTTPException(status_code=404, detail="原文链接不存在")
        return RedirectResponse(url=url, status_code=302)


    @router.get("/api/knowledge-expand/radar-inbox")
    def radar_inbox(status: str = "unread", task_id: int = 0, domain: str = "", source: str = "", verification: str = "",
                    q: str = "", offset: int = 0, limit: int = 300, brief: bool = False):
        where, args = _radar_inbox_scope(status, task_id, domain, source, verification, q)
        offset, limit = max(0, offset), max(1, min(300, limit))
        fields = ("id,task_id,title,url,source_name,published_at,summary,domain,is_read,is_imported,"
                  "imported_article_id,is_ignored,created_at,verification_level") if brief else "r.*"
        with get_db() as conn:
            conn.execute("BEGIN")
            rows = [dict(r) for r in conn.execute(
                f"""SELECT {fields} FROM authority_watch_results r WHERE {where}
                ORDER BY r.created_at DESC, r.id DESC LIMIT ? OFFSET ?""", (*args, limit, offset)
            ).fetchall()]
            total, newest_id = conn.execute(
                f"SELECT COUNT(*),COALESCE(MAX(id),0) FROM authority_watch_results r WHERE {where}", args
            ).fetchone()
            unread = radar_tasks.unread_count(conn)
            by_id = {row["id"]: row for row in rows}
            for row in rows:
                row.update(radar_names=[], radar_ids=None)
            if by_id:
                placeholders = ",".join("?" for _ in by_id)
                associations = conn.execute(
                    f"""SELECT rt.result_id, t.id, t.name FROM authority_watch_result_tasks rt
                    JOIN authority_watch_tasks t ON t.id=rt.task_id
                    WHERE rt.result_id IN ({placeholders}) ORDER BY t.id""", list(by_id),
                ).fetchall()
                for result_id, task_id, name in associations:
                    row = by_id[result_id]
                    if name not in row["radar_names"]:
                        row["radar_names"].append(name)
                    row["radar_ids"] = f"{row['radar_ids']},{task_id}" if row["radar_ids"] else str(task_id)
            facets = {
                "tasks": [dict(r) for r in conn.execute("SELECT id,name FROM authority_watch_tasks ORDER BY name").fetchall()],
                "domains": [r[0] for r in conn.execute("SELECT DISTINCT domain FROM authority_watch_results WHERE domain<>'' ORDER BY domain").fetchall()],
                "sources": [r[0] for r in conn.execute("SELECT DISTINCT source_name FROM authority_watch_results WHERE source_name<>'' ORDER BY source_name").fetchall()],
                "verifications": [r[0] for r in conn.execute("SELECT DISTINCT verification_level FROM authority_watch_results WHERE verification_level<>'' ORDER BY verification_level").fetchall()],
            }
        next_offset = offset + len(rows)
        return {"results": rows, "unread": unread, "facets": facets, "total": total, "newest_id": newest_id,
                "next_offset": next_offset if rows and next_offset < total else None}


    @router.post("/api/knowledge-expand/radar-inbox/mark-all-read")
    def mark_radar_inbox_read(scope: RadarReadScope):
        where, args = _radar_inbox_scope("unread", scope.task_id, scope.domain, scope.source, scope.verification, scope.q)
        if scope.through_result_id is not None:
            where += " AND r.id<=?"
            args.append(scope.through_result_id)
        with get_db() as conn:
            updated = conn.execute(f"UPDATE authority_watch_results AS r SET is_read=1 WHERE {where}", args).rowcount
            unread = radar_tasks.unread_count(conn)
            conn.commit()
        return {"success": True, "updated": updated, "unread": unread}


    @router.post("/api/knowledge-expand/radar-inbox/batch")
    async def batch_radar_inbox_action(request: Request):
        body = await _radar_request_body(request)
        raw_ids = body.get("result_ids") or []
        if not isinstance(raw_ids, list):
            raise HTTPException(status_code=400, detail="动态编号格式无效")
        try:
            result_ids = list(dict.fromkeys(int(value) for value in raw_ids if type(value) is int or isinstance(value, str)))
        except (ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="动态编号格式无效") from exc
        if any(not 0 < value <= 2**63 - 1 for value in result_ids):
            raise HTTPException(status_code=400, detail="动态编号格式无效")
        action = body.get("action")
        if not result_ids:
            raise HTTPException(status_code=400, detail="请至少选择一条情报")
        if len(result_ids) > 20:
            raise HTTPException(status_code=400, detail="单次最多处理20条情报")
        placeholders = ",".join("?" for _ in result_ids)
        if action in ("read", "unread", "ignore"):
            updates = {"read": "is_read=1", "unread": "is_read=0,is_ignored=0", "ignore": "is_ignored=1,is_read=1"}
            with get_db() as conn:
                updated = conn.execute(f"UPDATE authority_watch_results SET {updates[action]} WHERE id IN ({placeholders})", result_ids).rowcount
                conn.commit()
            return {"success": True, "updated": updated}
        if action != "import":
            raise HTTPException(status_code=400, detail="无效批量操作")

        with get_db() as conn:
            allowed = {r[0] for r in conn.execute(
                f"SELECT id FROM authority_watch_results WHERE id IN ({placeholders}) AND verification_level='content_verified'", result_ids
            ).fetchall()}
        results = []
        for result_id in result_ids:
            if result_id not in allowed:
                results.append({"id": result_id, "status": "failed", "message": "仅正文已验证内容可批量入库"})
                continue
            try:
                imported = await run_in_threadpool(import_result, result_id)
                if imported.get("article_id"):
                    results.append({"id": result_id, "status": "duplicate" if imported.get("already_imported") else "imported", "article_id": imported["article_id"]})
                else:
                    results.append({"id": result_id, "status": "failed", "message": "正文未保存到知识库"})
            except HTTPException as exc:
                results.append({"id": result_id, "status": "failed", "message": str(exc.detail)[:300]})
        return {
            "total": len(results),
            "imported": sum(r["status"] == "imported" for r in results),
            "duplicates": sum(r["status"] == "duplicate" for r in results),
            "failed": sum(r["status"] == "failed" for r in results),
            "results": results,
        }


    @router.post("/api/knowledge-expand/radar-inbox/{result_id}/status")
    async def update_radar_result_status(result_id: int, request: Request):
        body = await _radar_request_body(request)
        action = body.get("action")
        updates = {"read": "is_read=1", "unread": "is_read=0", "ignore": "is_ignored=1,is_read=1"}
        if not isinstance(action, str) or action not in updates:
            raise HTTPException(status_code=400, detail="无效操作")
        with get_db() as conn:
            updated = conn.execute(f"UPDATE authority_watch_results SET {updates[action]} WHERE id=?", (result_id,)).rowcount
            if not updated:
                raise HTTPException(status_code=404, detail="情报不存在")
            conn.commit()
        return {"success": True}


    @router.get("/api/knowledge-expand/radar-digests")
    def list_radar_digests(brief: bool = False):
        with get_db() as conn:
            if brief:
                return {"digests": radar_digest.digest_index(conn, 90)}
            rows = conn.execute("SELECT * FROM radar_digests ORDER BY digest_date DESC LIMIT 90").fetchall()
            return {"digests": [dict(row) for row in rows]}


    @router.get("/api/knowledge-expand/radar-digests/{digest_id}")
    def get_radar_digest(digest_id: int, brief: bool = False):
        with get_db() as conn:
            row = conn.execute("SELECT * FROM radar_digests WHERE id=?", (digest_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="晨报不存在")
            return radar_digest.digest_with_results(conn, row, brief)


    @router.post("/api/knowledge-expand/radar-digests/{digest_id}/read")
    def mark_radar_digest_read(digest_id: int, through_created_at: str = ""):
        with get_db() as conn:
            cur = conn.execute(
                "UPDATE radar_digests SET is_read=1 WHERE id=? AND (?='' OR created_at=?)",
                (digest_id, through_created_at, through_created_at),
            )
            if not cur.rowcount:
                if conn.execute("SELECT 1 FROM radar_digests WHERE id=?", (digest_id,)).fetchone():
                    raise HTTPException(status_code=409, detail="简报已更新，重新打开后可查看新增动态")
                raise HTTPException(status_code=404, detail="晨报不存在")
            conn.commit()
        return {"success": True}


    @router.post("/api/knowledge-expand/radar-digests/generate")
    async def generate_radar_digest_now():
        digest = await generate_digest(True)
        return digest or {"success": True, "generated": False, "message": "过去24小时暂无新增更新"}

    return router

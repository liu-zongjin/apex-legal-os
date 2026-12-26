"""Persist radar tasks and run source checks with the existing SQLite claim."""

from __future__ import annotations

import asyncio
import datetime
import json
import re
import sqlite3
from typing import Awaitable, Callable, Optional

from fastapi import HTTPException

from .explore_search import _expand_topic_groups
from .finchina_mcp import FinChinaError


def _radar_task_dict(row) -> dict:
    data = dict(row)
    for key in ("domains", "keywords", "sources", "delivery_channels", "search_config"):
        try:
            data[key] = json.loads(data.get(key) or ("{}" if key == "search_config" else "[]"))
        except Exception:
            data[key] = {} if key == "search_config" else []
    data["effective_search_config"] = _radar_search_config(data)
    return data


def _radar_search_config(task: dict) -> dict:
    config = task.get("search_config")
    if isinstance(config, dict) and config:
        return dict(config)
    domains = task.get("domains") or ["民事诉讼程序"]
    keywords = task.get("keywords") or []
    return {
        "domains": domains,
        "sources": task.get("sources") or [],
        "keywords": keywords if isinstance(keywords, dict) else {domain: keywords for domain in domains},
        "days": max(3, int(task.get("frequency_hours") or 24) // 24 + 2),
    }


def _next_run_at(now: datetime.datetime, hours: int) -> str:
    return (now + datetime.timedelta(hours=max(1, min(8760, hours or 24)))).isoformat()


def _radar_coverage(data: dict, is_enterprise: bool) -> tuple[str, str]:
    if is_enterprise:
        status = data.get("coverage_status", "available")
        missing = len(data.get("errors") or {})
        if status == "failed":
            return "failed", "财汇本次未返回所选维度，请检查连接后重试"
        if status == "partial":
            return "partial", f"{missing} 个查询维度部分或全部未返回"
        return "success", ""
    stats = data.get("sourceStats") or []
    unavailable = [s for s in stats if s.get("status") in {"failed", "unavailable"}]
    partial = [s for s in stats if s not in unavailable and s.get("listFailures")]
    if stats and len(unavailable) == len(stats):
        return "failed", "本次未能访问所选来源，请检查来源设置或网络后重试"
    if unavailable or partial:
        failed_sources = "、".join(s["source"] for s in [*unavailable, *partial][:4])
        return "partial", f"{len(unavailable) + len(partial)} 个来源未完整返回（{failed_sources}）"
    return "success", ""


def unread_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM authority_watch_results WHERE is_read=0 AND is_ignored=0").fetchone()[0]


def list_radars(get_db: Callable[[], sqlite3.Connection]) -> dict:
    with get_db() as conn:
        rows = conn.execute("""SELECT t.*,
          (SELECT count(*) FROM authority_watch_result_tasks rt WHERE rt.task_id=t.id) result_count,
          (SELECT count(*) FROM authority_watch_result_tasks rt JOIN authority_watch_results r ON r.id=rt.result_id WHERE rt.task_id=t.id AND r.is_read=0 AND r.is_ignored=0) unread_count
          FROM authority_watch_tasks t ORDER BY t.updated_at DESC""").fetchall()
    return {"radars": [_radar_task_dict(r) for r in rows]}


def create_radar(
    body: dict, *, get_db: Callable[[], sqlite3.Connection], clock: Callable[[], datetime.datetime],
) -> dict:
    name = str(body.get("name", "")).strip()
    config = body.get("search_config") or {}
    if not isinstance(config, dict):
        raise HTTPException(status_code=400, detail="监测条件格式无效")
    is_enterprise = config.get("mode") == "finchina"
    if not name:
        raise HTTPException(status_code=400, detail="请输入监测名称")
    if is_enterprise and not config.get("companies"):
        raise HTTPException(status_code=400, detail="请至少选择一家企业")
    if not is_enterprise:
        topic_groups = _expand_topic_groups(config.get("query", ""))
        if not topic_groups and not config.get("domains"):
            raise HTTPException(status_code=400, detail="请输入检索主题，或选择一个专业领域")
        if config.get("date_from") and config.get("date_to"):
            try:
                start = datetime.date.fromisoformat(config["date_from"])
                end = datetime.date.fromisoformat(config["date_to"])
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="日期范围无效") from exc
            if end < start:
                raise HTTPException(status_code=400, detail="日期范围无效")
            # New monitoring tasks must move forward even when started from a fixed search interval.
            config["days"] = max(1, min(3650, (end - start).days))
            for key in ("date_from", "date_to"):
                config.pop(key, None)
    now = clock().isoformat()
    channels = body.get("delivery_channels") or ["in_app"]
    with get_db() as conn:
        cur = conn.execute("""INSERT INTO authority_watch_tasks
          (name,domains,keywords,sources,frequency_hours,enabled,last_checked_at,created_at,updated_at,next_run_at,last_status,last_error,delivery_channels,search_config)
          VALUES (?,?,?,?,24,1,NULL,?,?,?,'idle','',?,?)""",
          (name, json.dumps(config.get("domains", []), ensure_ascii=False), json.dumps(config.get("keywords", {}), ensure_ascii=False),
           json.dumps(config.get("sources", []), ensure_ascii=False), now, now, now,
           json.dumps(channels, ensure_ascii=False), json.dumps(config, ensure_ascii=False)))
        conn.commit()
        row = conn.execute("SELECT * FROM authority_watch_tasks WHERE id=?", (cur.lastrowid,)).fetchone()
    return _radar_task_dict(row)


def update_radar(
    task_id: int, body: dict, *, get_db: Callable[[], sqlite3.Connection], clock: Callable[[], datetime.datetime],
) -> dict:
    fields, values = [], []
    for key in ("name", "enabled", "frequency_hours"):
        if key not in body:
            continue
        value = body[key]
        if key == "name":
            if not isinstance(value, str) or not (value := value.strip()) or len(value) > 120:
                raise HTTPException(status_code=400, detail="请输入监测名称")
        else:
            try:
                value = int(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise HTTPException(status_code=400, detail="关注状态或检查间隔无效") from exc
            if (key == "enabled" and value not in (0, 1)) or (key == "frequency_hours" and not 1 <= value <= 8760):
                raise HTTPException(status_code=400, detail="关注状态或检查间隔无效")
        fields.append(f"{key}=?")
        values.append(value)
    for key in ("delivery_channels", "search_config"):
        if key in body:
            fields.append(f"{key}=?"); values.append(json.dumps(body[key], ensure_ascii=False))
    if not fields:
        raise HTTPException(status_code=400, detail="没有可更新字段")
    fields.append("updated_at=CASE WHEN last_status='running' THEN updated_at ELSE ? END")
    values.append(clock().isoformat())
    values.append(task_id)
    with get_db() as conn:
        cur = conn.execute(f"UPDATE authority_watch_tasks SET {','.join(fields)} WHERE id=?", values)
        conn.commit()
        if not cur.rowcount: raise HTTPException(status_code=404, detail="雷达任务不存在")
        row = conn.execute("SELECT * FROM authority_watch_tasks WHERE id=?", (task_id,)).fetchone()
    return _radar_task_dict(row)


def delete_radar(
    task_id: int, *, get_db: Callable[[], sqlite3.Connection], clock: Callable[[], datetime.datetime],
) -> dict:
    with get_db() as conn:
        stale = (clock() - datetime.timedelta(hours=1)).isoformat()
        deleted = conn.execute(
            "DELETE FROM authority_watch_tasks WHERE id=? AND (COALESCE(last_status,'')<>'running' OR updated_at<=?)",
            (task_id, stale),
        ).rowcount
        if not deleted and conn.execute("SELECT 1 FROM authority_watch_tasks WHERE id=?", (task_id,)).fetchone():
            raise HTTPException(status_code=409, detail="这项监测正在检查，请在检查结束后删除")
        conn.commit()
    return {"success": True}


async def run_radar_task(
    task_id: int,
    *,
    scheduled: bool,
    get_db: Callable[[], sqlite3.Connection],
    clock: Callable[[], datetime.datetime],
    query_legal: Callable[[dict], Awaitable[dict]],
    query_company_intelligence: Callable[..., Awaitable[dict]],
    compute_hash: Callable[[str], str],
) -> Optional[dict]:
    start = clock()
    claimed_at = start.isoformat()
    stale = (start - datetime.timedelta(hours=1)).isoformat()
    due = "AND enabled=1 AND (next_run_at IS NULL OR next_run_at<=?)" if scheduled else ""
    with get_db() as conn:
        claimed = conn.execute(
            f"""UPDATE authority_watch_tasks SET last_status='running', last_error='', updated_at=?
                WHERE id=? AND (COALESCE(last_status,'')<>'running' OR updated_at<=?) {due}""",
            (claimed_at, task_id, stale, claimed_at) if scheduled else (claimed_at, task_id, stale),
        ).rowcount
        if not claimed:
            if scheduled:
                return None
            if not conn.execute("SELECT 1 FROM authority_watch_tasks WHERE id=?", (task_id,)).fetchone():
                raise HTTPException(status_code=404, detail="雷达任务不存在")
            raise HTTPException(status_code=409, detail="这项监测正在检查，请稍后查看结果")
        task = _radar_task_dict(conn.execute("SELECT * FROM authority_watch_tasks WHERE id=?", (task_id,)).fetchone())
        conn.commit()
    config = task["effective_search_config"]
    is_enterprise = config.get("mode") == "finchina"
    try:
        if is_enterprise:
            data = await query_company_intelligence(
                config.get("companies") or [],
                config.get("categories") or ["judicial", "penalty", "news"],
                days=int(config.get("days") or 7),
                limit_per_category=int(config.get("limit_per_category") or 50),
            )
        else:
            data = await query_legal(config)
        status, warning = _radar_coverage(data, is_enterprise)
        if status == "failed":
            raise HTTPException(status_code=502, detail=warning)
        now = clock().isoformat()
        inserted = linked = 0
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute(
                "SELECT frequency_hours FROM authority_watch_tasks WHERE id=? AND last_status='running' AND updated_at=?",
                (task_id, claimed_at),
            ).fetchone()
            if not current:
                raise HTTPException(status_code=409, detail="本次检查已被更新的任务运行替代")
            for item in data.get("results", []):
                original_url = str(item.get("url") or "")
                url = original_url.split("#")[0].rstrip("/")
                if not url:
                    continue
                title = re.sub(r"\s+", " ", str(item.get("title", "") or "")).strip()
                published = item.get("date") or ""
                body = item.get("body_text") or ""
                verification = item.get("verification_level") or "source_verified"
                if verification == "structured_data":
                    # A provider may return the same disclosure link for separate company events.
                    identity = json.dumps([url, title, published, body], ensure_ascii=False)
                    content_hash = compute_hash("radar:company:" + identity)
                    existing = conn.execute(
                        """SELECT id,verification_level FROM authority_watch_results
                           WHERE content_hash=? OR (verification_level='structured_data' AND url=?
                               AND title=? AND COALESCE(published_at,'')=? AND COALESCE(body_text,'')=?)
                           ORDER BY id DESC LIMIT 1""",
                        (content_hash, original_url, title, published, body),
                    ).fetchone()
                else:
                    content_hash = compute_hash("radar:legal:" + url)
                    existing = conn.execute(
                        """SELECT id,verification_level FROM authority_watch_results
                           WHERE COALESCE(verification_level,'')<>'structured_data'
                             AND (content_hash IN (?,?) OR url IN (?,?))
                           ORDER BY id DESC LIMIT 1""",
                        (content_hash, compute_hash(url[:2000]), url, original_url),
                    ).fetchone()
                if existing:
                    result_id = existing["id"]
                    if (item.get("verification_level") == "content_verified" and item.get("body_text")
                            and existing["verification_level"] in (None, "", "unverified", "source_verified")):
                        conn.execute(
                            "UPDATE authority_watch_results SET verification_level='content_verified', body_text=? WHERE id=?",
                            (item["body_text"], result_id),
                        )
                else:
                    cur = conn.execute(
                        """INSERT INTO authority_watch_results
                        (task_id,title,url,source_name,published_at,summary,domain,content_hash,body_text,created_at,verification_level)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (task_id, title, original_url, item.get("source_name", ""), published,
                         (item.get("summary") or item.get("search_proof") or item.get("body_text") or "")[:500],
                         item.get("domain", ""), content_hash,
                         body, now, verification)
                    )
                    result_id = cur.lastrowid
                    inserted += 1
                cur = conn.execute("INSERT OR IGNORE INTO authority_watch_result_tasks (result_id,task_id,first_seen_at) VALUES (?,?,?)", (result_id, task_id, now))
                linked += cur.rowcount
            interval = int(current["frequency_hours"] or 24)
            conn.execute("UPDATE authority_watch_tasks SET last_checked_at=?,next_run_at=?,last_status=?,last_error=?,updated_at=? WHERE id=?",
                         (now, _next_run_at(clock(), interval), status, warning, now, task_id))
            conn.commit()
        return {"success": True, "status": status, "warning": warning, "matched": len(data.get("results", [])),
                "inserted": inserted, "linked": linked, "checked_at": now}
    except (Exception, asyncio.CancelledError) as exc:
        detail = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        now = clock().isoformat()
        interrupted = isinstance(exc, asyncio.CancelledError)
        with get_db() as conn:
            conn.execute(
                """UPDATE authority_watch_tasks SET last_status=?,last_error=?,next_run_at=?,updated_at=?
                   WHERE id=? AND last_status='running' AND updated_at=?""",
                ("idle" if interrupted else "failed", detail[:500], now if interrupted else _next_run_at(clock(), 1),
                 now, task_id, claimed_at),
            )
            conn.commit()
        if isinstance(exc, FinChinaError):
            raise HTTPException(status_code=502, detail=detail) from exc
        raise

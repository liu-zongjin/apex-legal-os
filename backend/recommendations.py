"""Daily article recommendations and feedback endpoints."""

from __future__ import annotations

import datetime
import hashlib
import json
from collections import Counter
from contextlib import closing
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .article_authors import missing_author


class RecommendationFeedback(BaseModel):
    article_id: int
    action: str
    context: str = "recommendations"
    recommendation_date: Optional[str] = None
    extra: Optional[dict] = None


def _safe_json_list(raw: str) -> list:
    try:
        value = json.loads(raw or "[]")
        return value if isinstance(value, list) else []
    except (ValueError, TypeError):
        return []


def _recommendation_hash(seed: str, article_id: int, modulo: int = 1000) -> int:
    digest = hashlib.sha256(f"{seed}:{article_id}".encode("utf-8")).hexdigest()
    return int(digest[:10], 16) % modulo


def _article_source_label(article: dict) -> str:
    if article.get("source_type") == "url":
        raw = article.get("source_url") or ""
        try:
            host = urlparse(raw).hostname or ""
            return (host[4:] if host.startswith("www.") else host) or "网页"
        except ValueError:
            return "网页"
    if article.get("source_type") == "national_law":
        return "国家法律法规数据库"
    path = article.get("source_filename") or article.get("source_localpath") or "文档"
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def _reading_load(content_len: int) -> str:
    if content_len < 1500:
        return "短读"
    if content_len < 6000:
        return "中等"
    if content_len < 30000:
        return "长读"
    return "重读"


_GROUPS = {
    "must_read": ("今日必看", "优先推荐在办案件相关资料与近期收录的实务文章"),
    "related_old": ("相关旧知", "结合笔记、近期阅读和本轮主题回看旧文"),
    "tidy_value": ("待整理", "这些资料还缺少领域或署名"),
    "cold_start": ("随机发现", "看看其他领域的资料"),
}


def _case_links(conn, today):
    # Only article IDs and a schedule flag leave this query. Do not load party names or case files.
    return dict(conn.execute("""
        WITH upcoming AS (
            SELECT case_id FROM case_manager_hearings
            WHERE substr(hearing_at, 1, 10) BETWEEN :today AND :until
            UNION
            SELECT case_id FROM case_manager_todos
            WHERE status = 'pending' AND substr(remind_at, 1, 10) BETWEEN :today AND :until
        )
        SELECT link.article_id, MAX(upcoming.case_id IS NOT NULL)
        FROM research_project_articles link
        JOIN research_projects p ON p.id = link.project_id
        JOIN case_manager_cases c ON c.id = p.case_id
        LEFT JOIN upcoming ON upcoming.case_id = c.id
        WHERE COALESCE(c.source_status, 'active') = 'active'
        GROUP BY link.article_id
    """, {"today": today.isoformat(), "until": (today + datetime.timedelta(days=6)).isoformat()}))


def _candidates(conn, today, seed, exclude_ids):
    cases = _case_links(conn, today)
    feedback = {}
    for row in conn.execute("""
        SELECT article_id, action, COUNT(*) AS cnt FROM recommendation_feedback
        WHERE created_at >= ? GROUP BY article_id, action
    """, ((datetime.datetime.now() - datetime.timedelta(days=45)).isoformat(),)):
        feedback.setdefault(row["article_id"], {})[row["action"]] = row["cnt"]

    # Count articles, not highlights. An excluded card can still supply topic context.
    case_topics, note_topics, read_topics = Counter(), Counter(), Counter()
    articles = []
    for row in conn.execute("""
        SELECT a.id, a.title, a.summary, a.domains, a.tags, a.source_type,
               a.source_url, a.source_filename, a.source_localpath, a.created_at,
               (SELECT COUNT(*) FROM notes n WHERE n.article_id = a.id) AS note_count
        FROM articles a LEFT JOIN national_law_articles law ON law.article_id = a.id
        WHERE (law.status_code IS NULL OR law.status_code NOT IN (1, 2, 4))
          AND (a.content <> '' OR COALESCE(a.summary, '') <> '')
    """):
        article = dict(row)
        aid = article["id"]
        actions = feedback.get(aid, {})
        if "not_interested" in actions or "dismissed" in actions:
            continue
        domains = list(dict.fromkeys(d.strip() for d in _safe_json_list(article["domains"])
                                     if isinstance(d, str) and d.strip()))
        if aid in cases:
            case_topics.update(domains)
        if article["note_count"]:
            note_topics.update(domains)
        if "opened" in actions:
            read_topics.update(domains)
        if aid not in exclude_ids:
            article["domains"] = domains
            articles.append(article)

    for item in articles:
        aid = item["id"]
        domains = item["domains"]
        actions = feedback.get(aid, {})
        item["tags"] = [t.strip() for t in _safe_json_list(item["tags"]) if isinstance(t, str) and t.strip()]
        source = item["source_label"] = _article_source_label(item)
        item.pop("source_localpath")
        official = item["source_type"] == "national_law" or (
            item["source_type"] == "url" and (source == "gov.cn" or source.endswith(".gov.cn"))
        )
        practice_topic = next((term for term in (
            "指导性案例", "入库案例", "典型案例", "裁判规则", "裁判要旨", "司法解释", "会议纪要", "仲裁规则",
        ) if term in item["title"]), None)
        try:
            age = (today - datetime.date.fromisoformat(item["created_at"][:10])).days
        except (ValueError, TypeError):
            age = -1
        recent = 0 <= age <= 14
        notes = item["note_count"]
        score = 20 + (8 if (item["summary"] or "").strip() else 0)
        reasons = []
        topic = max(domains, key=case_topics.__getitem__, default="")
        if aid in cases:
            score += 54 if cases[aid] else 24
            reasons.append("关联案件在未来 7 天内有日程" if cases[aid] else "已关联在办案件")
        elif case_topics[topic]:
            score += 18 + min(6, case_topics[topic])
            reasons.append(f"与在办案件资料同属{topic}")
        if notes:
            reasons.append(f"本文有你的 {notes} 条笔记")
        note_topic = max(domains, key=note_topics.__getitem__, default="")
        read_topic = max(domains, key=read_topics.__getitem__, default="")
        if not notes and note_topics[note_topic]:
            score += min(12, 6 + note_topics[note_topic] * 2)
            reasons.append(f"你在 {note_topics[note_topic]} 篇{note_topic}文章中做过笔记")
        elif "opened" not in actions and read_topics[read_topic]:
            score += min(12, 6 + read_topics[read_topic] * 2)
            reasons.append(f"你近期打开过{read_topic}相关文章")
        if official:
            score += 15
            reasons.append("国家法律法规数据库收录" if item["source_type"] == "national_law" else f"收录自 {source}")
        if practice_topic:
            score += 8
            reasons.append(f"{practice_topic}专题研读")
        if recent and not reasons:
            reasons.append("今日收录" if age == 0 else f"{age} 天前收录")
        score -= min(36, actions.get("opened", 0) * 20)
        score -= min(48, actions.get("skipped", 0) * 32)
        if "done" in actions:
            score -= 45
        elif "read" in actions:
            # Both recommendation views historically send "read" for 待读.
            score -= 8
        score += _recommendation_hash(seed, aid) / 1000
        item["score"] = round(score, 1)
        item["sort_key"] = score
        item["reason"] = reasons[0] if reasons else ""
        # Strongly prefer fresh material for the first group and annotated or older work for review.
        item["must_read"] = score + (16 if recent else 0) - (10 if notes and not cases.get(aid) else 0)
        item["related_old"] = score + (20 if age >= 30 else 0) + (24 if notes else 0)
        item["tidy_value"] = not domains or any(t.startswith("作者:") and missing_author(t[3:]) for t in item["tags"])
        item["cold_start"] = not reasons and not item["tidy_value"]
    return articles


def _build_recommendations(get_db, limit: int = 8, refresh: int = 0, exclude_ids: Optional[set] = None):
    today = datetime.date.today()
    seed = f"{today}:{max(0, refresh)}"
    with closing(get_db()) as conn:
        pool = _candidates(conn, today, seed, exclude_ids or set())
        flat, categories = [], []
        titles, topics = set(), set()
        for key, (title, hint) in _GROUPS.items():
            if len(flat) >= limit:
                break
            primary = key in ("must_read", "related_old")
            candidates = pool if primary else [item for item in pool if item[key]]
            if key == "related_old":
                for item in candidates:
                    shared = next((d for d in item["domains"] if d in topics), None)
                    if shared:
                        item[key] += 12
                        if not item["reason"]:
                            item["reason"] = f"{shared}专题延伸阅读"

            items, frequency = [], Counter()

            def priority(item):
                base = item[key] if primary else item["sort_key"]
                domain = item["domains"][0] if item["domains"] else ""
                return (item["title"].strip() not in titles, base - frequency[domain] * 10, item["id"])

            for _ in range(min(4 if primary else 2, limit - len(flat), len(candidates))):
                item = max(candidates, key=priority)
                pool.remove(item)
                if not primary:
                    candidates.remove(item)
                items.append(item)
                titles.add(item["title"].strip())
                frequency[item["domains"][0] if item["domains"] else ""] += 1
                if key == "must_read":
                    topics.update(item["domains"])
                item["category"] = key
                if key == "tidy_value":
                    item["reason"] = "尚未归类" if not item["domains"] else "可补充文章署名"
                elif not item["reason"]:
                    item["reason"] = f"{item['domains'][0]}专题阅读" if item["domains"] else "知识库选读"
            if items:
                categories.append({"key": key, "title": title, "hint": hint, "items": items})
                flat.extend(items)

        # Keep the existing flat reserve for clients that request extra alternatives.
        if len(flat) < limit:
            pool.sort(key=lambda row: row["sort_key"], reverse=True)
            for item in pool[:limit - len(flat)]:
                item["category"] = "related_old"
                item["reason"] = item["reason"] or "知识库选读"
                flat.append(item)
        if flat:
            marks = ",".join("?" for _ in flat)
            lengths = dict(conn.execute(f"SELECT id, LENGTH(content) FROM articles WHERE id IN ({marks})",
                                        [item["id"] for item in flat]))
            for item in flat:
                item["reading_load"] = _reading_load(lengths.get(item["id"]) or 0)
                for key in _GROUPS:
                    del item[key]

    return {"date": today.isoformat(), "refresh": refresh, "total": len(flat), "categories": categories, "items": flat}


def create_router(get_db):
    router = APIRouter()

    @router.get("/api/recommendations/today")
    def get_today_recommendations(limit: int = 8, refresh: int = 0, exclude_ids: Optional[str] = None):
        """今日推荐：规则评分、按日稳定，refresh 用于换一批。"""
        limit = max(1, min(limit, 24))
        refresh = max(0, min(refresh, 30))
        parsed_exclude_ids = set()
        if exclude_ids:
            for raw_id in exclude_ids.split(","):
                raw_id = raw_id.strip()
                if raw_id.isdigit():
                    parsed_exclude_ids.add(int(raw_id))
        return _build_recommendations(get_db, limit=limit, refresh=refresh, exclude_ids=parsed_exclude_ids)


    @router.post("/api/recommendations/feedback")
    def record_recommendation_feedback(payload: RecommendationFeedback):
        """记录推荐反馈，用于降低重复推荐。"""
        allowed_actions = {"opened", "skipped", "not_interested", "read", "done", "dismissed"}
        action = (payload.action or "").strip()
        if action not in allowed_actions:
            raise HTTPException(status_code=400, detail="不支持的反馈类型")

        recommendation_date = payload.recommendation_date or datetime.datetime.now().date().isoformat()
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        article = conn.execute("SELECT id FROM articles WHERE id=?", (payload.article_id,)).fetchone()
        if not article:
            conn.close()
            raise HTTPException(status_code=404, detail="文章不存在")
        cur = conn.execute(
            """INSERT INTO recommendation_feedback
               (article_id, action, context, recommendation_date, extra_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                payload.article_id,
                action,
                (payload.context or "recommendations")[:60],
                recommendation_date,
                json.dumps(payload.extra or {}, ensure_ascii=False),
                now,
            ),
        )
        conn.commit()
        conn.close()
        return {"success": True, "id": cur.lastrowid, "created_at": now}

    return router

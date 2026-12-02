"""Daily article recommendations and feedback endpoints."""

from __future__ import annotations

import datetime
import hashlib
import json
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel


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
    except Exception:
        return []


def _recommendation_hash(seed: str, article_id: int, modulo: int = 1000) -> int:
    digest = hashlib.sha256(f"{seed}:{article_id}".encode("utf-8")).hexdigest()
    return int(digest[:10], 16) % modulo


def _article_source_label(article: dict) -> str:
    if article.get("source_type") == "url":
        raw = article.get("source_url") or ""
        try:
            host = urlparse(raw).netloc.replace("www.", "")
            return host or "网页"
        except Exception:
            return "网页"
    return article.get("source_filename") or article.get("source_localpath") or "文档"


def _reading_load(content_len: int) -> str:
    if content_len < 1500:
        return "短读"
    if content_len < 6000:
        return "中等"
    if content_len < 30000:
        return "长读"
    return "重读"


def _build_recommendations(get_db, limit: int = 8, refresh: int = 0, exclude_ids: Optional[set] = None):
    today = datetime.datetime.now().date()
    today_key = today.isoformat()
    seed = f"{today_key}:{max(0, refresh)}"
    exclude_ids = exclude_ids or set()

    conn = get_db()
    article_rows = conn.execute("""
        SELECT a.id, a.title, a.summary, a.domains, a.tags, a.source_type,
               a.source_url, a.source_filename, a.source_localpath, a.created_at,
               LENGTH(a.content) AS content_len,
               COUNT(n.id) AS note_count
        FROM articles a
        LEFT JOIN notes n ON n.article_id = a.id
        GROUP BY a.id
    """).fetchall()

    interest_rows = conn.execute("""
        SELECT DISTINCT a.domains
        FROM articles a
        LEFT JOIN notes n ON n.article_id = a.id
        WHERE n.id IS NOT NULL
    """).fetchall()
    feedback_rows = conn.execute("""
        SELECT article_id, action, COUNT(*) AS cnt, MAX(created_at) AS latest
        FROM recommendation_feedback
        WHERE created_at >= date('now', '-45 days')
        GROUP BY article_id, action
    """).fetchall()
    conn.close()

    interest_counter = {}
    for row in interest_rows:
        for domain in _safe_json_list(row["domains"]):
            domain = str(domain).strip()
            if domain:
                interest_counter[domain] = interest_counter.get(domain, 0) + 1

    feedback_by_article = {}
    for row in feedback_rows:
        feedback_by_article.setdefault(row["article_id"], {})[row["action"]] = {
            "count": row["cnt"],
            "latest": row["latest"],
        }

    quality_terms = (
        "最高人民法院", "人民法院案例库", "指导性案例", "典型案例", "法院",
        "裁判规则", "司法解释", "公报", "纪要", "案例库",
    )
    scored = []
    for row in article_rows:
        article = dict(row)
        if article["id"] in exclude_ids:
            continue
        title = article.get("title") or ""
        summary = article.get("summary") or ""
        source_label = _article_source_label(article)
        search_text = " ".join([title, summary, source_label, article.get("source_url") or ""])
        domains = [str(d).strip() for d in _safe_json_list(article.get("domains")) if str(d).strip()]
        tags = [str(t).strip() for t in _safe_json_list(article.get("tags")) if str(t).strip()]
        content_len = int(article.get("content_len") or 0)
        feedback = feedback_by_article.get(article["id"], {})

        if feedback.get("not_interested") or feedback.get("dismissed"):
            continue

        score = 20
        reasons = []
        high_quality_source = any(term in search_text for term in quality_terms)
        related_domains = [d for d in domains if d in interest_counter]

        if len(summary.strip()) >= 40:
            score += 18
        elif summary.strip():
            score += 8

        if 600 <= content_len <= 12000:
            score += 18
            reasons.append("阅读负担适中")
        elif 12000 < content_len <= 50000:
            score += 6
        elif content_len > 200000:
            score -= 16

        if high_quality_source:
            score += 26
            reasons.append("权威来源或案例材料")

        if related_domains:
            related_bonus = min(24, 12 + sum(interest_counter.get(d, 0) for d in related_domains) * 3)
            score += related_bonus
            reasons.append(f"与你关注的{related_domains[0]}相关")

        note_count = int(article.get("note_count") or 0)
        if note_count:
            score += min(14, note_count * 4)
            reasons.append("已有笔记主题延伸")

        if not domains:
            score -= 5
            if high_quality_source:
                score += 6
                reasons.append("未分类但来源质量较高")

        created_day = None
        try:
            created_day = datetime.datetime.fromisoformat((article.get("created_at") or "")[:10]).date()
            age_days = (today - created_day).days
            if 0 <= age_days <= 14:
                score += 10
                reasons.append("近期收录但尚未充分利用")
            elif age_days >= 90:
                score += 4
        except Exception:
            age_days = 9999

        if feedback.get("opened"):
            score -= min(28, feedback["opened"]["count"] * 12)
        if feedback.get("skipped"):
            score -= min(22, feedback["skipped"]["count"] * 10)
        if feedback.get("read") or feedback.get("done"):
            score -= 35

        # A tiny deterministic jitter keeps each day fresh without changing on refresh.
        score += _recommendation_hash(seed, article["id"], 15) / 10

        if not reasons:
            if domains:
                reasons.append(f"{domains[0]}领域旧知回看")
            else:
                reasons.append("适合顺手浏览和整理")

        if high_quality_source or score >= 58:
            category = "must_read"
        elif related_domains or note_count:
            category = "related_old"
        elif not domains or "作者:未知" in tags:
            category = "tidy_value"
        else:
            category = "cold_start"

        scored.append({
            "id": article["id"],
            "title": title,
            "summary": summary,
            "domains": domains,
            "tags": tags,
            "source_type": article.get("source_type"),
            "source_url": article.get("source_url"),
            "source_filename": article.get("source_filename"),
            "source_label": source_label,
            "created_at": article.get("created_at"),
            "note_count": note_count,
            "score": round(score, 1),
            "reason": "；".join(reasons[:2]),
            "reading_load": _reading_load(content_len),
            "category": category,
            "sort_key": score * 1000 + _recommendation_hash(seed + ":rank", article["id"], 999),
        })

    scored.sort(key=lambda item: item["sort_key"], reverse=True)

    category_meta = {
        "must_read": {"title": "今日必看", "hint": "权威来源、近期材料或综合评分较高的内容"},
        "related_old": {"title": "相关旧知", "hint": "与你的笔记和常看领域有关"},
        "tidy_value": {"title": "待整理但有价值", "hint": "值得顺手标记、补分类或回看"},
        "cold_start": {"title": "随机发现", "hint": "从旧知识里捞出的备用内容"},
    }
    buckets = {key: [] for key in category_meta}
    used = set()
    quota = {"must_read": 3, "related_old": 3, "tidy_value": 2, "cold_start": 2}
    for item in scored:
        bucket = buckets.get(item["category"], buckets["cold_start"])
        if len(bucket) < quota.get(item["category"], 2):
            bucket.append(item)
            used.add(item["id"])

    flat = [item for key in ("must_read", "related_old", "tidy_value", "cold_start") for item in buckets[key]]
    if len(flat) < limit:
        for item in scored:
            if item["id"] not in used:
                flat.append(item)
                used.add(item["id"])
            if len(flat) >= limit:
                break
    else:
        flat = flat[:limit]

    categories = []
    flat_ids = {item["id"] for item in flat}
    for key in ("must_read", "related_old", "tidy_value", "cold_start"):
        items = [item for item in buckets[key] if item["id"] in flat_ids]
        if items:
            categories.append({"key": key, **category_meta[key], "items": items})

    return {
        "date": today_key,
        "refresh": refresh,
        "total": len(flat),
        "categories": categories,
        "items": flat,
    }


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

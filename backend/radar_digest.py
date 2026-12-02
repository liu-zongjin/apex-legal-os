"""Build, store and deliver the legal radar's daily digest."""

from __future__ import annotations

import datetime
import json
import os
import sqlite3
from typing import Awaitable, Callable, Optional

import httpx

from . import ai_config


def _build_rule_digest(rows: list, digest_date: str) -> str:
    source_counts, domain_counts = {}, {}
    for r in rows:
        source_counts[r["source_name"] or "其他"] = source_counts.get(r["source_name"] or "其他", 0) + 1
        domain_counts[r["domain"] or "待分类"] = domain_counts.get(r["domain"] or "待分类", 0) + 1
    verified = sum(1 for r in rows if (r["verification_level"] or "") == "content_verified")
    source_verified = sum(1 for r in rows if (r["verification_level"] or "") == "source_verified")
    enterprise = sum(1 for r in rows if (r["verification_level"] or "") == "structured_data")
    lines = [
        f"# 法律雷达晨报 · {digest_date}",
        "",
        f"本期有 **{len(rows)}** 条更新。正文已核验 {verified} 条，来源已核验 {source_verified} 条，企业动态 {enterprise} 条。",
        "",
    ]
    if rows:
        lines += ["## 重点情报"]
        for r in rows[:8]:
            source = r["source_name"] or "未知来源"
            domain = r["domain"] or "待分类"
            published = (r["published_at"] or "日期待核验")[:10]
            summary = (r["summary"] or "").strip()
            if len(summary) > 90:
                summary = summary[:90].rstrip() + "…"
            lines.append(f"- {r['title']}｜{source}｜{domain}｜{published}")
            if summary:
                lines.append(f"  {summary}")
        lines += ["", "## 来源分布"]
        lines += [f"- {k}：{v} 条" for k, v in sorted(source_counts.items(), key=lambda x: -x[1])[:8]]
        lines += ["", "## 领域变化"]
        lines += [f"- {k}：{v} 条" for k, v in sorted(domain_counts.items(), key=lambda x: -x[1])[:8]]
    else:
        lines += ["## 今日概况", "- 暂无新增情报。"]
    return "\n".join(lines)


async def store_daily_digest(
    force: bool,
    *,
    get_db: Callable[[], sqlite3.Connection],
    clock: Callable[[], datetime.datetime],
    call_ai: Callable[..., Awaitable[tuple[dict, str]]],
    ai_enabled: bool,
) -> Optional[dict]:
    now = clock(); digest_date = now.strftime("%Y-%m-%d")
    if not force and now.hour < 9: return None
    stamp = now.isoformat()
    webhook = os.environ.get("FEISHU_RADAR_WEBHOOK_URL", "").strip()
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM radar_digests WHERE digest_date=?", (digest_date,)).fetchone()
        if existing and not force: return dict(existing)
        previous = conn.execute(
            "SELECT created_at FROM radar_digests WHERE digest_date<? ORDER BY digest_date DESC LIMIT 1", (digest_date,)
        ).fetchone()
        since = previous["created_at"] if previous else (now - datetime.timedelta(hours=24)).isoformat()
        try:
            previous_ids = json.loads(existing["result_ids_json"] or "[]") if existing else []
        except (TypeError, ValueError):
            previous_ids = []
        if not isinstance(previous_ids, list):
            previous_ids = []
        # Refreshing the first day's digest keeps entries from its original lookback.
        rows = conn.execute(
            """SELECT id,title,source_name,published_at,summary,domain,verification_level FROM authority_watch_results
               WHERE (created_at>? OR id IN (SELECT value FROM json_each(?))) AND created_at<=? AND is_ignored=0
               ORDER BY created_at DESC,id DESC""", (since, json.dumps(previous_ids), stamp)
        ).fetchall()
        if not rows:
            return dict(existing) if existing else None
        result_ids = [row["id"] for row in rows]
        changed = not existing or result_ids != previous_ids
        status = (existing["feishu_status"] or "disabled") if existing else "disabled"
        deliverable = []
        task_ids = set()
        association_rows = conn.execute(
            """SELECT rt.result_id,t.id,t.delivery_channels FROM authority_watch_result_tasks rt
               JOIN authority_watch_tasks t ON t.id=rt.task_id
               WHERE rt.result_id IN (SELECT value FROM json_each(?))""", (json.dumps(result_ids),)
        ).fetchall()
        deliverable_ids = set()
        for association in association_rows:
            task_ids.add(association["id"])
            try:
                channels = json.loads(association["delivery_channels"] or "[]")
            except (TypeError, ValueError):
                continue
            if isinstance(channels, list) and "feishu" in channels:
                deliverable_ids.add(association["result_id"])
        if webhook and status not in {"sending", "sent"}:
            deliverable = [row for row in rows if row["id"] in deliverable_ids]
        if not changed and not deliverable:
            return dict(existing)
    if changed:
        markdown = _build_rule_digest(rows, digest_date)
        # AI 晨报失败时始终保留上面的规则版，通知与收件箱不会因此中断。
        if ai_enabled:
            try:
                source_text = "\n".join(f"- {r['title']}｜{r['source_name']}｜{r['domain']}｜{(r['summary'] or '')[:180]}" for r in rows[:40])
                ai_data, _ = await call_ai(
                    ai_config.effective_purpose_model("radar_digest"),
                    [
                        {"role": "system", "content": "你是法律情报编辑。请生成简洁、客观、可追溯的中文晨报，不补充材料中不存在的事实。"},
                        {"role": "user", "content": f"请根据以下新增情报生成晨报，包含新增数量、重点内容、来源分布、领域变化和推荐阅读。使用 Markdown，但不要输出原始 URL，不要使用过长单行。\n\n{source_text}"},
                    ],
                    temperature=0.2,
                    max_tokens=1800,
                )
                ai_markdown = ai_data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                if ai_markdown:
                    markdown = ai_markdown
            except Exception as exc:
                print(f"[radar] AI digest fallback: {exc}")
    else:
        markdown = existing["markdown"]
    payload = (f"法律雷达晨报 · {digest_date}", markdown, json.dumps(result_ids),
               json.dumps(sorted(task_ids)), "sending" if deliverable else status)
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT * FROM radar_digests WHERE digest_date=?", (digest_date,)).fetchone()
        if current and (not existing or any(current[key] != existing[key] for key in ("created_at", "result_ids_json", "feishu_status"))):
            return dict(current)
        if existing:
            conn.execute("""UPDATE radar_digests SET title=?,markdown=?,result_ids_json=?,task_ids_json=?,feishu_status=?,
                            created_at=?,is_read=CASE WHEN ? THEN 0 ELSE is_read END WHERE id=?""",
                         (*payload, stamp if changed else existing["created_at"], bool(set(result_ids) - set(previous_ids)), existing["id"]))
            digest_id = existing["id"]
        else:
            cur = conn.execute("INSERT INTO radar_digests (digest_date,title,markdown,result_ids_json,task_ids_json,feishu_status,created_at) VALUES (?,?,?,?,?,?,?)",
                               (digest_date, *payload, stamp))
            digest_id = cur.lastrowid
        conn.execute("UPDATE authority_watch_tasks SET last_digest_at=?", (stamp,))
        conn.commit()
    if deliverable:
        # Store the local digest before making the external request. An interrupted
        # send may already have reached Feishu, so leave it marked as sending.
        status = "failed"
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                text = _build_rule_digest(deliverable, digest_date)[:3500]
                resp = await client.post(webhook, json={"msg_type": "text", "content": {"text": text}})
                response = resp.json() if resp.is_success else None
                if isinstance(response, dict) and response.get("code", response.get("StatusCode")) == 0:
                    status = "sent"
        except (httpx.RequestError, ValueError):
            pass
        with get_db() as conn:
            conn.execute("UPDATE radar_digests SET feishu_status=? WHERE id=?", (status, digest_id))
            conn.commit()
    with get_db() as conn:
        return dict(conn.execute("SELECT * FROM radar_digests WHERE id=?", (digest_id,)).fetchone())


def digest_index(conn: sqlite3.Connection, limit: int) -> list[dict]:
    return [dict(row) for row in conn.execute(
        """SELECT id, digest_date, title, is_read, feishu_status, created_at,
                  CASE WHEN json_valid(result_ids_json) THEN COALESCE(json_array_length(result_ids_json), 0) ELSE 0 END AS result_count
           FROM radar_digests ORDER BY digest_date DESC LIMIT ?""", (limit,)
    ).fetchall()]


def digest_with_results(conn: sqlite3.Connection, row: sqlite3.Row, brief: bool = False) -> dict:
    data = dict(row)
    try:
        result_ids = [int(x) for x in json.loads(data.get("result_ids_json") or "[]") if str(x).isdigit()]
    except Exception:
        result_ids = []
    if not result_ids:
        data["results"] = []
        return data
    body_field = "" if brief else "body_text,"
    rows = [dict(r) for r in conn.execute(
        f"""SELECT id,title,url,source_name,published_at,summary,domain,{body_field}
                  verification_level,is_read,is_imported,imported_article_id,is_ignored,created_at
             FROM authority_watch_results
             WHERE id IN (SELECT value FROM json_each(?))""",
        (json.dumps(result_ids),),
    ).fetchall()]
    by_id = {int(r["id"]): r for r in rows}
    data["results"] = [by_id[i] for i in result_ids if i in by_id]
    return data

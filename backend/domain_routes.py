"""Routes for the article library's professional domains and review queue."""

import datetime
import hashlib
import json
import re
import sqlite3
from typing import Callable, Iterable

from fastapi import APIRouter, Body, HTTPException, Query

from . import domain_taxonomy as domain_taxonomy_module
from .article_catalog import article_subcategory_labels
from .article_paragraphs import _plain_article_text
from .domain_classification import clean_domain_text


# Older databases may retain a pending proposal after its name was created or suppressed.
_AVAILABLE_TOPIC = """
    available_topic(s.name,s.parent_id)
    AND NOT EXISTS (SELECT 1 FROM domain_taxonomy_suppressed_children c
                    WHERE c.parent_id=s.parent_id AND c.name=s.name)
    AND (s.parent_id IS NOT NULL OR NOT EXISTS (
        SELECT 1 FROM domain_taxonomy_suppressed_roots r WHERE r.name=s.name))
    AND NOT EXISTS (SELECT 1 FROM domain_suggestions d
                    WHERE d.status='dismissed' AND d.parent_id IS s.parent_id AND d.name=s.name)
"""


def _register_topic_filter(conn):
    catalog = domain_taxonomy_module.taxonomy(conn)
    conn.create_function("available_topic", 2,
                         lambda name, parent: not domain_taxonomy_module.topic_conflict(catalog, name, parent),
                         deterministic=True)


def _check_name(conn, name, parent_id, skip_id=None):
    if not 2 <= len(name) <= 40 or domain_taxonomy_module.is_source_label(name):
        raise HTTPException(status_code=400, detail="请输入有效的主题分类名称")
    if domain_taxonomy_module.topic_key(name) in {"综合法律", "待分类"}:
        raise HTTPException(status_code=400, detail="请选择具体的专业领域或主题名称。")
    conflict = domain_taxonomy_module.topic_conflict(domain_taxonomy_module.taxonomy(conn), name, parent_id, skip_id=skip_id)
    if conflict:
        raise HTTPException(status_code=409, detail=conflict)


def _suggestion_review_key(conn, suggestion_id):
    """Bind all pages to the same destination and article list, including skipped articles."""
    rows = conn.execute("""
        SELECT s.id,s.name,s.parent_id,p.name,s.keywords_json,a.id,a.title,a.excluded_auto_domains
        FROM domain_suggestions s LEFT JOIN domain_taxonomy p ON p.id=s.parent_id
        JOIN domain_suggestion_articles e ON e.suggestion_id=s.id
        JOIN articles a ON a.id=e.article_id
        WHERE s.id=? ORDER BY e.article_id
    """, (suggestion_id,))
    digest = hashlib.sha256()
    for row in rows:
        digest.update(json.dumps(tuple(row), ensure_ascii=False).encode())
    return digest.hexdigest()


def create_router(
    get_db: Callable[[], sqlite3.Connection],
    *,
    legal_domains: Iterable[str],
    rule_domain_proposal: Callable[..., dict],
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/domains")
    def get_domains():
        """Return legacy fields plus the approved two-level taxonomy."""
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            domain_taxonomy_module.ensure_roots(conn, legal_domains)
            result = domain_taxonomy_module.category_rows(conn)
            conn.commit()
            return result
        finally:
            conn.close()

    @router.get("/api/domains/pending-count")
    def get_pending_domain_count():
        conn = get_db()
        try:
            row = conn.execute("SELECT COUNT(*) FROM domain_classification_jobs WHERE status='needs_review'").fetchone()
            return {"count": row[0]}
        finally:
            conn.close()

    @router.post("/api/domains/categories")
    def create_domain_category(payload: dict = Body(...)):
        name = str(payload.get("name") or "").strip()
        parent_id = payload.get("parent_id")
        keywords = payload.get("keywords") or []
        if not 2 <= len(name) <= 40 or domain_taxonomy_module.is_source_label(name):
            raise HTTPException(status_code=400, detail="请输入有效的主题分类名称")
        if not isinstance(keywords, list) or any(not isinstance(word, str) for word in keywords) or len(keywords) > 8:
            raise HTTPException(status_code=400, detail="识别词最多8个")
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if parent_id is not None:
                if type(parent_id) is not int:
                    raise HTTPException(status_code=400, detail="所属领域无效")
                parent = conn.execute("SELECT id,parent_id FROM domain_taxonomy WHERE id=?", (parent_id,)).fetchone()
                if not parent or parent["parent_id"] is not None:
                    raise HTTPException(status_code=400, detail="二级分类只能建在专业领域下")
            _check_name(conn, name, parent_id)
            cur = conn.execute(
                "INSERT INTO domain_taxonomy(name,parent_id,keywords_json,created_at) VALUES (?,?,?,?)",
                (name, parent_id, json.dumps([word.strip()[:30] for word in keywords if word.strip()], ensure_ascii=False), datetime.datetime.now().isoformat()),
            )
            if parent_id is not None:
                conn.execute("DELETE FROM domain_taxonomy_suppressed_children WHERE parent_id=? AND name=?", (parent_id, name))
            else:
                conn.execute("DELETE FROM domain_taxonomy_suppressed_roots WHERE name=?", (name,))
            conn.execute("""UPDATE domain_suggestions SET status='approved'
                            WHERE status='pending' AND parent_id IS ? AND name=?""", (parent_id, name))
            # Registration alone never schedules an unreviewed full-library rewrite.
            conn.commit()
            return {"id": cur.lastrowid, "name": name, "parent_id": parent_id}
        finally:
            conn.close()

    @router.delete("/api/domains/categories/{category_id}")
    def delete_domain_subcategory(category_id: int):
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            child = conn.execute(
                "SELECT id,name,parent_id FROM domain_taxonomy WHERE id=?", (category_id,)
            ).fetchone()
            if child is None:
                raise HTTPException(status_code=404, detail="子分类不存在")
            if child["parent_id"] is None:
                raise HTTPException(status_code=400, detail="此处只能删除二级子分类")
            affected = conn.execute(
                "SELECT COUNT(*) FROM article_subcategory_choices WHERE subcategory_id=? AND mode<>'excluded'",
                (category_id,),
            ).fetchone()[0]
            conn.execute(
                "INSERT OR IGNORE INTO domain_taxonomy_suppressed_children(parent_id,name) VALUES (?,?)",
                (child["parent_id"], child["name"]),
            )
            conn.execute(
                "UPDATE domain_suggestions SET status='dismissed' WHERE parent_id=? AND name=? AND status='pending'",
                (child["parent_id"], child["name"]),
            )
            conn.execute("DELETE FROM domain_taxonomy WHERE id=?", (category_id,))
            conn.commit()
            return {"ok": True, "affected_articles": affected}
        finally:
            conn.close()

    @router.put("/api/domains/categories/{category_id}/rename")
    def rename_domain_subcategory(category_id: int, payload: dict = Body(...)):
        name = str(payload.get("name") or "").strip()
        if not 2 <= len(name) <= 40 or domain_taxonomy_module.is_source_label(name):
            raise HTTPException(status_code=400, detail="请输入有效的主题分类名称")
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            child = conn.execute("SELECT name,parent_id FROM domain_taxonomy WHERE id=?", (category_id,)).fetchone()
            if not child:
                raise HTTPException(status_code=404, detail="子分类不存在")
            if child["parent_id"] is None:
                raise HTTPException(status_code=400, detail="此处只能重命名二级子分类")
            if name != child["name"]:
                _check_name(conn, name, child["parent_id"], category_id)
                conn.execute("INSERT OR IGNORE INTO domain_taxonomy_suppressed_children(parent_id,name) VALUES (?,?)", (child["parent_id"], child["name"]))
                conn.execute("DELETE FROM domain_taxonomy_suppressed_children WHERE parent_id=? AND name=?", (child["parent_id"], name))
                conn.execute("UPDATE domain_suggestions SET status='dismissed' WHERE parent_id=? AND name=? AND status='pending'", (child["parent_id"], child["name"]))
                conn.execute("UPDATE domain_taxonomy SET name=? WHERE id=?", (name, category_id))
            conn.commit()
            return {"id": category_id, "name": name}
        finally:
            conn.close()

    @router.post("/api/domains/categories/reorder")
    def reorder_domain_subcategories(payload: dict = Body(...)):
        parent_id = payload.get("parent_id")
        ids = payload.get("ids")
        if not isinstance(parent_id, int) or not isinstance(ids, list) or any(not isinstance(value, int) for value in ids):
            raise HTTPException(status_code=400, detail="子分类顺序格式不正确")
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = [row[0] for row in conn.execute(
                "SELECT id FROM domain_taxonomy WHERE parent_id=? ORDER BY sort_order,id", (parent_id,)
            )]
            if not existing or len(ids) != len(existing) or set(ids) != set(existing):
                raise HTTPException(status_code=409, detail="子分类已发生变化，请刷新后重试")
            for index, child_id in enumerate(ids):
                conn.execute("UPDATE domain_taxonomy SET sort_order=? WHERE id=?", (index, child_id))
            conn.commit()
            return {"ids": ids}
        finally:
            conn.close()

    @router.get("/api/domains/categories/merge-preview")
    def preview_domain_merge(source_id: int, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=50)):
        with get_db() as conn:
            conn.execute("BEGIN")
            result = domain_taxonomy_module.merge_plan(conn, source_id)
            if result is None:
                raise HTTPException(status_code=409, detail="同名分类已变化，请刷新目录")
            plan, _ = result
            return {**plan, "items": plan["items"][offset:offset + limit], "has_more": offset + limit < plan["total"]}

    @router.post("/api/domains/categories/merge")
    def merge_domain_categories(payload: dict = Body(...)):
        source_id = payload.get("source_id")
        if type(source_id) is not int or type(payload.get("target_id")) is not int or not payload.get("review_key"):
            raise HTTPException(status_code=400, detail="请先核对合并预览")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            result = domain_taxonomy_module.merge_plan(conn, source_id)
            if result is None or any(result[0][key] != payload[key] for key in ("target_id", "review_key")):
                raise HTTPException(status_code=409, detail="目录或文章归属已变化，请重新核对后合并")
            plan, rows = result
            if plan["conflicts"]:
                raise HTTPException(status_code=409, detail="部分文章的分类选择有冲突，请先核对这些文章的标签")
            domain_taxonomy_module.merge_children(conn, plan, rows)
            membership = domain_taxonomy_module.domain_membership_sql(conn, "articles", "?")
            parent = plan["target_domain"]
            parent_count = conn.execute("SELECT COUNT(*) FROM articles WHERE " + membership,
                                        (parent, parent)).fetchone()[0]
            return {"id": plan["target_id"], "domain": plan["target_domain"], "name": plan["target_name"],
                    "count": plan["total"], "domain_count": parent_count}

    @router.get("/api/domains/suggestions")
    def list_domain_suggestions():
        conn = get_db()
        try:
            conn.execute("BEGIN")
            _register_topic_filter(conn)
            rows = conn.execute(f"""SELECT s.id,s.name,s.parent_id,s.keywords_json,s.article_id,s.created_at,
                                   p.name AS parent_name,a.title AS article_title,
                                   (SELECT COUNT(*) FROM domain_suggestion_articles e WHERE e.suggestion_id=s.id) AS support_count
                            FROM domain_suggestions s
                            LEFT JOIN domain_taxonomy p ON p.id=s.parent_id
                            LEFT JOIN articles a ON a.id=s.article_id
                            WHERE s.status='pending' AND {_AVAILABLE_TOPIC}
                              AND length(s.name)<=CASE WHEN s.parent_id IS NULL THEN 8 ELSE 12 END
                              AND (SELECT COUNT(*) FROM domain_suggestion_articles e WHERE e.suggestion_id=s.id)>=2
                            ORDER BY support_count DESC,s.id DESC LIMIT 100""").fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    @router.get("/api/domains/suggestions/page")
    def page_domain_suggestions(q: str = "", filter: str = "all", offset: int = Query(0, ge=0),
                                limit: int = Query(20, ge=1, le=50)):
        """Bounded review list for large historical classification batches."""
        if filter not in {"all", "supported", "roots", "children", "single"}:
            raise HTTPException(status_code=400, detail="建议筛选条件无效")
        conn = get_db()
        try:
            conn.execute("BEGIN")
            _register_topic_filter(conn)
            support = "(SELECT COUNT(*) FROM domain_suggestion_articles e WHERE e.suggestion_id=s.id)"
            conditions = [_AVAILABLE_TOPIC, "s.status='pending'",
                          "length(s.name)<=CASE WHEN s.parent_id IS NULL THEN 8 ELSE 12 END",
                          support + ("=1" if filter == "single" else ">=2")]
            params: list = []
            keyword = "".join(q.split())[:80]
            if keyword:
                conditions.append("(REPLACE(s.name,' ','') LIKE ? ESCAPE '\\' OR REPLACE(p.name,' ','') LIKE ? ESCAPE '\\')")
                escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                params.extend([f"%{escaped}%", f"%{escaped}%"])
            if filter == "roots":
                conditions.append("s.parent_id IS NULL")
            elif filter == "children":
                conditions.append("s.parent_id IS NOT NULL")
            base = " FROM domain_suggestions s LEFT JOIN domain_taxonomy p ON p.id=s.parent_id WHERE " + " AND ".join(conditions)
            total = conn.execute("SELECT COUNT(*)" + base, params).fetchone()[0]
            rows = conn.execute("""SELECT s.id,s.name,s.parent_id,s.article_id,s.created_at,
                                p.name AS parent_name,a.title AS article_title,
                                (SELECT COUNT(*) FROM domain_suggestion_articles e WHERE e.suggestion_id=s.id) AS support_count,
                                (SELECT json_group_array(json_object('id',id,'title',title)) FROM (
                                    SELECT example.id,example.title FROM domain_suggestion_articles e
                                    JOIN articles example ON example.id=e.article_id
                                    WHERE e.suggestion_id=s.id AND trim(example.title)<>''
                                    ORDER BY e.article_id LIMIT 2
                                )) AS example_articles,
                                (SELECT json_group_array(parent_name) FROM (
                                    SELECT parent.name AS parent_name FROM domain_taxonomy child
                                    JOIN domain_taxonomy parent ON parent.id=child.parent_id
                                    WHERE child.name=s.name AND child.parent_id IS NOT s.parent_id
                                    ORDER BY parent.sort_order,parent.id
                                )) AS other_parents"""
                                + base.replace(" WHERE ", " LEFT JOIN articles a ON a.id=s.article_id WHERE ", 1)
                                + " ORDER BY support_count DESC,s.id DESC LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()
            items = []
            for row in rows:
                examples = json.loads(row["example_articles"])
                items.append(dict(row, example_articles=examples, example_titles=[item["title"] for item in examples],
                                  review_key=_suggestion_review_key(conn, row["id"]),
                                  other_parents=json.loads(row["other_parents"])))
            return {"total": total, "items": items, "has_more": offset + len(rows) < total}
        finally:
            conn.close()

    @router.get("/api/domains/suggestions/{suggestion_id}/articles")
    def domain_suggestion_articles(suggestion_id: int, offset: int = Query(0, ge=0),
                                   limit: int = Query(20, ge=1, le=50)):
        """Show current, verifiable matches without guessing why an article was originally linked."""
        conn = get_db()
        try:
            conn.execute("BEGIN")
            suggestion = conn.execute("SELECT name FROM domain_suggestions WHERE id=? AND status='pending'",
                                      (suggestion_id,)).fetchone()
            if not suggestion:
                raise HTTPException(status_code=404, detail="建议不存在或已处理")
            name = suggestion["name"]
            total = conn.execute("SELECT COUNT(*) FROM domain_suggestion_articles WHERE suggestion_id=?",
                                 (suggestion_id,)).fetchone()[0]
            rows = conn.execute("""SELECT a.id,a.title,a.summary,a.content,a.domains,a.excluded_auto_domains
                                   FROM domain_suggestion_articles e JOIN articles a ON a.id=e.article_id
                                   WHERE e.suggestion_id=? ORDER BY e.article_id LIMIT ? OFFSET ?""",
                                (suggestion_id, limit, offset)).fetchall()
            labels = article_subcategory_labels(conn, [row["id"] for row in rows])
            items = []
            for row in rows:
                domains = set(domain_taxonomy_module._items(row["domains"]))
                domains.difference_update(domain_taxonomy_module._items(row["excluded_auto_domains"]))
                paths = [f"{label['domain']} › {name}" for label in labels[row["id"]]
                         if label["name"] == name and label["domain"] in domains]
                if name in (row["title"] or ""):
                    source = "标题含主题名"
                elif name in _plain_article_text(row["summary"]):
                    source = "摘要含主题名"
                elif name in _plain_article_text(row["content"]):
                    source = "正文含主题名"
                else:
                    source = "历史推荐记录"
                items.append({"id": row["id"], "title": row["title"], "match_source": source,
                              "existing_paths": paths})
            return {"total": total, "has_more": offset + len(items) < total, "items": items,
                    "review_key": _suggestion_review_key(conn, suggestion_id)}
        finally:
            conn.close()

    @router.get("/api/domains/discovery-status")
    def domain_discovery_status():
        conn = get_db()
        try:
            conn.execute("BEGIN")
            _register_topic_filter(conn)
            total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
            queued = conn.execute("SELECT COUNT(*) FROM domain_classification_jobs WHERE status='queued'").fetchone()[0]
            pending, single = conn.execute(f"""
                SELECT COUNT(CASE WHEN support>=2 THEN 1 END),
                       COUNT(CASE WHEN support=1 THEN 1 END)
                FROM (
                    SELECT s.parent_id,s.name,COUNT(*) AS support FROM domain_suggestions s
                    JOIN domain_suggestion_articles e ON e.suggestion_id=s.id
                    WHERE s.status='pending' AND {_AVAILABLE_TOPIC} AND length(s.name)<=CASE WHEN s.parent_id IS NULL THEN 8 ELSE 12 END
                    GROUP BY s.id
                ) s""").fetchone()
            return {"total": total, "queued": queued, "processed": total - queued,
                    "pending_suggestions": pending, "single_suggestions": single}
        finally:
            conn.close()

    @router.post("/api/domains/suggestions/scan")
    def scan_domain_suggestions(after_id: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=100)):
        """Collect local evidence without reassigning articles or starting AI jobs."""
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            _register_topic_filter(conn)
            rows = conn.execute("""SELECT id,title,summary,content,domains,manual_domains,excluded_auto_domains
                                   FROM articles WHERE id>? ORDER BY id LIMIT ?""", (after_id, limit + 1)).fetchall()
            articles = rows[:limit]
            # Existing AI proposals need independent evidence too. Require the whole topic in a title
            # and an assigned parent, never an inferred parent or a short, ambiguous keyword.
            topics = {}
            for topic in conn.execute(f"""
                    SELECT s.id,s.name,p.name AS parent_name FROM domain_suggestions s
                    LEFT JOIN domain_taxonomy p ON p.id=s.parent_id
                    WHERE s.status='pending' AND length(s.name) BETWEEN 4 AND
                          CASE WHEN s.parent_id IS NULL THEN 8 ELSE 12 END
                      AND {_AVAILABLE_TOPIC}"""):
                topics.setdefault(topic["parent_name"], []).append(topic)
            for article in articles:
                title = clean_domain_text(article["title"], keep_citations=True)
                excluded = set(domain_taxonomy_module._items(article["excluded_auto_domains"]))
                roots = domain_taxonomy_module.visible_domains(article)
                for parent in [None, *roots]:
                    for topic in topics.get(parent, ()):
                        if topic["name"] in title and topic["name"] not in excluded:
                            conn.execute("""INSERT OR IGNORE INTO domain_suggestion_articles(suggestion_id,article_id)
                                            VALUES (?,?)""", (topic["id"], article["id"]))
                # Preserve explicitly filed articles when checking a sparse title.
                proposal = rule_domain_proposal(conn, article)
                candidates = proposal["suggestions"]
                existing = set(roots) - set(proposal["domains"]) - set(domain_taxonomy_module._items(article["manual_domains"]))
                if existing:
                    summary = clean_domain_text(_plain_article_text(article["summary"])) or clean_domain_text(_plain_article_text(article["content"]))[:1000]
                    candidates.extend(domain_taxonomy_module.rule_child_candidates(conn, title, summary, existing))
                for candidate in candidates:
                    domain_taxonomy_module.suggest(conn, candidate["name"], candidate["parent_id"],
                                                   article["id"], candidate["keywords"])
            conn.commit()
            return {"scanned": len(articles), "next_after_id": articles[-1]["id"] if articles else None,
                    "has_more": len(rows) > limit}
        finally:
            conn.close()

    @router.post("/api/domains/discover")
    def restart_domain_discovery():
        """Explicitly retry content analysis after the user changes AI settings."""
        conn = get_db()
        try:
            conn.execute("""INSERT INTO domain_classification_jobs(article_id,status,updated_at)
                        SELECT id,'queued',datetime('now') FROM articles WHERE content IS NOT NULL
                        ON CONFLICT(article_id) DO UPDATE SET status='queued',updated_at=excluded.updated_at""")
            count = conn.execute("SELECT COUNT(*) FROM domain_classification_jobs WHERE status='queued'").fetchone()[0]
            conn.commit()
            return {"queued": count}
        finally:
            conn.close()

    @router.post("/api/domains/suggestions/{suggestion_id}/approve")
    def approve_domain_suggestion(suggestion_id: int, payload: dict = Body(None)):
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            _register_topic_filter(conn)
            row = conn.execute("SELECT * FROM domain_suggestions WHERE id=? AND status='pending'", (suggestion_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="建议不存在或已处理")
            # Old clients sent no body. A keyed request must match in this write transaction.
            if payload is not None and payload.get("review_key") != _suggestion_review_key(conn, suggestion_id):
                raise HTTPException(status_code=409, detail="相关文章或所属领域已变化，本次未采纳。请重新核对。")
            support = conn.execute("SELECT COUNT(*) FROM domain_suggestion_articles WHERE suggestion_id=?", (suggestion_id,)).fetchone()[0]
            if support < 2 or len(row["name"]) > (8 if row["parent_id"] is None else 12):
                raise HTTPException(status_code=409, detail="分类建议需有至少两篇文章支持，且名称应为简明主题")
            _check_name(conn, row["name"], row["parent_id"])
            if not conn.execute(f"SELECT 1 FROM domain_suggestions s WHERE s.id=? AND {_AVAILABLE_TOPIC}", (suggestion_id,)).fetchone():
                raise HTTPException(status_code=409, detail="该分类已忽略或停用，请刷新建议")
            node_id = conn.execute(
                "INSERT INTO domain_taxonomy(name,parent_id,keywords_json,created_at) VALUES (?,?,?,?)",
                (row["name"], row["parent_id"], row["keywords_json"], datetime.datetime.now().isoformat()),
            ).lastrowid
            conn.execute("UPDATE domain_suggestions SET status='approved' WHERE id=?", (suggestion_id,))
            # Only add the approved link to its supporting articles. Re-running the
            # classifier here used to change unrelated articles and remove old labels.
            parent_name = (conn.execute("SELECT name FROM domain_taxonomy WHERE id=?", (row["parent_id"],)).fetchone()[0]
                           if row["parent_id"] is not None else row["name"])
            linked = 0
            articles = conn.execute("""SELECT a.id,a.domains,a.excluded_auto_domains FROM articles a
                                      JOIN domain_suggestion_articles s ON s.article_id=a.id
                                      WHERE s.suggestion_id=?""", (suggestion_id,)).fetchall()
            for article in articles:
                if parent_name in domain_taxonomy_module._items(article["excluded_auto_domains"]):
                    continue
                roots = domain_taxonomy_module._items(article["domains"])
                add = [] if parent_name in roots else [parent_name]
                domain_taxonomy_module.apply_reviewed_changes(conn, article, {
                    "add": add, "proposed": roots + add, "added_ids": [node_id] if row["parent_id"] else [],
                }, set())
                linked += 1
            conn.commit()
            return {"id": node_id, "name": row["name"], "parent_id": row["parent_id"], "linked": linked}
        finally:
            conn.close()

    @router.post("/api/domains/suggestions/{suggestion_id}/dismiss")
    def dismiss_domain_suggestion(suggestion_id: int):
        conn = get_db()
        try:
            cur = conn.execute("UPDATE domain_suggestions SET status='dismissed' WHERE id=? AND status='pending'", (suggestion_id,))
            conn.commit()
            if not cur.rowcount:
                raise HTTPException(status_code=404, detail="建议不存在或已处理")
            return {"ok": True}
        finally:
            conn.close()

    def _unmatched_labels(article, proposal, target, labels, remove, removed, reasons):
        """Describe this rule pass, not how (or why) a historical label was first assigned."""
        body = _plain_article_text(article["content"] or "")
        summary = article["summary"] or body[:1000]
        area = "摘要" if article["summary"] else "正文前 1000 字"
        unmatched = []
        for cid in removed:
            parent = target["child_parents"][cid]
            label = labels[cid]
            terms = domain_taxonomy_module.child_terms(parent, label)
            terms = [term for term in terms if len(term) >= 2]
            in_summary = next((term for term in terms if term in summary), None)
            in_body = next((term for term in terms if term in body), None)
            if cid in reasons:
                reason = reasons[cid]
            elif parent not in target["roots"]:
                reason = f"本次未自动识别出「{parent}」，因此没有检查这个子分类。"
            elif in_summary or any(term in article["title"] for term in terms):
                reason = "识别词在其他词组、引文或次要位置出现，未形成独立主题。"
            elif in_body:
                reason = f"正文有「{in_body}」，标题和{area}里未找到识别词。"
            elif terms:
                examples = "、".join(terms[:3])
                reason = f"标题和{area}里未找到识别词（{examples}{'等' if len(terms) > 3 else ''}）。"
            else:
                reason = "该子分类还没有可用于自动匹配的识别词。"
            unmatched.append({"key": f"c:{cid}", "label": f"{parent} › {label['name']}", "reason": reason})
        for name in remove:
            if name in target["manual"]:
                continue
            if domain_taxonomy_module.is_source_label(name):
                reason = "网址只作为文章来源保存，不参与领域匹配。"
            elif name == "综合法律":
                reason = "这是未识别出具体领域时的默认标记。"
            elif name in domain_taxonomy_module._items(article["excluded_auto_domains"]):
                reason = "你已将这个领域排除在自动归类之外。"
            else:
                reason = reasons.get(name) or "本次没有匹配到这个领域的识别词或下属主题。"
            dependencies = [f"c:{cid}" for cid in removed if target["child_parents"][cid] == name]
            unmatched.append({"key": f"r:{name}", "label": name, "reason": reason, "requires": dependencies})
        return unmatched

    def _domain_reclassification_diff(conn, article, proposal, mode, reasons):
        target = domain_taxonomy_module.classification_target(
            conn, article, proposal["domains"], proposal["subcategories"])
        existing = domain_taxonomy_module._items(article["domains"])
        current = {cid for cid, choice in target["choices"].items()
                   if choice != "excluded" and target["child_parents"].get(cid) in existing}
        labels = {row["id"]: row for row in conn.execute("SELECT id,name,keywords_json FROM domain_taxonomy")}
        added = sorted(target["children"] - current)
        removed = sorted(current - target["children"])
        add = [name for name in target["roots"] if name not in existing]
        remove = [name for name in existing if name not in target["roots"]]
        if mode == "supplement":
            # Do not duplicate a topic while its old path is awaiting merge review.
            current_topics = {domain_taxonomy_module.topic_key(labels[cid]["name"]) for cid in current}
            added = [cid for cid in added if domain_taxonomy_module.topic_key(labels[cid]["name"]) not in current_topics]
            # An old label not recognized by this pass is not a request to remove it.
            remove, removed = [], []
        elif mode == "review":
            add, added = [], []
            removed = [cid for cid in removed if target["choices"][cid] == "auto"]
        diff = {"add": add, "remove": remove, "proposed": target["roots"],
                "subcategory_add": [labels[cid]["name"] for cid in added],
                "subcategory_remove": [labels[cid]["name"] for cid in removed],
                "has_changes": bool(add or remove or added or removed)}
        if mode == "supplement":
            evidence = [f"{name} · {proposal['root_evidence'][name]}" for name in add if name in proposal["root_evidence"]]
            evidence.extend(f"{labels[cid]['name']} · {proposal['child_evidence'][cid]}" for cid in added
                            if cid in proposal["child_evidence"])
            diff.update(proposed=list(dict.fromkeys(existing + add)), added_ids=added, evidence=evidence,
                        added_paths=[f"{target['child_parents'][cid]} › {labels[cid]['name']}" for cid in added])
        elif mode == "review":
            unmatched = _unmatched_labels(article, proposal, target, labels, remove, removed, reasons) if remove or removed else []
            diff.update(proposed=existing, unmatched=unmatched, has_changes=bool(unmatched))
        if diff["has_changes"]:
            # Bind the user's selection to the article, manual choices and the exact proposed update.
            review = [mode, dict(article), target["choices"], sorted(target["children"]), proposal, diff]
            diff["review_key"] = hashlib.sha256(json.dumps(review, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        return diff

    @router.get("/api/domains/reclassify/preview")
    def preview_domain_reclassification(after_id: int = 0, limit: int = Query(50, ge=1, le=100), mode: str = "legacy"):
        if mode not in ("legacy", "supplement", "review") or not 0 <= after_id < 2**63:
            raise HTTPException(status_code=400, detail="请选择检查方式")
        conn = get_db()
        try:
            conn.execute("BEGIN")
            rows = conn.execute("""SELECT id,title,summary,content,domains,manual_domains,excluded_auto_domains
                                   FROM articles WHERE id>? ORDER BY id LIMIT ?""", (after_id, limit + 1)).fetchall()
            articles = rows[:limit]
            changes = []
            for article in articles:
                reasons = {} if mode == "review" else None
                proposal = rule_domain_proposal(conn, article, reasons=reasons)
                existing = domain_taxonomy_module._items(article["domains"])
                diff = _domain_reclassification_diff(conn, article, proposal, mode, reasons)
                if mode != "legacy":
                    changes.append({"id": article["id"], "title": article["title"], "existing": existing, **diff})
                    continue
                suggestions = proposal["suggestions"] + [dict(row) for row in conn.execute(
                    """SELECT s.id,s.name,s.parent_id FROM domain_suggestions s
                   JOIN domain_suggestion_articles e ON e.suggestion_id=s.id
                   WHERE e.article_id=? AND s.status='pending'""", (article["id"],),
                )]
                suggestions = list({(item["parent_id"], item["name"]): item for item in suggestions}.values())
                changes.append({"id": article["id"], "title": article["title"], "existing": existing,
                                **diff,
                                "subcategories": proposal["subcategories"], "suggestions": suggestions,
                                "needs_ai": proposal["needs_ai"]})
            return {"mode": mode, "items": changes, "next_after_id": articles[-1]["id"] if articles else None,
                    "has_more": len(rows) > limit}
        finally:
            conn.close()

    @router.post("/api/domains/reclassify/apply")
    def apply_domain_reclassification(payload: dict = Body(...)):
        mode = payload.get("mode", "legacy")
        if mode not in ("legacy", "supplement", "review") or (mode != "legacy" and "selected" not in payload):
            raise HTTPException(status_code=400, detail="请选择检查方式和要更新的内容")
        # Older clients explicitly supplied the batch bounds. Never interpret an empty or
        # misspelled selection as permission to replace the first 50 articles' classifications.
        if "selected" not in payload and (not {"after_id", "limit"}.intersection(payload)
                                          or set(payload) - {"mode", "after_id", "limit"}):
            raise HTTPException(status_code=400, detail="请选择本批需要更新的文章")
        after_id = payload.get("after_id", 0)
        limit = payload.get("limit", 50)
        if type(after_id) is not int or not 0 <= after_id < 2**63 or type(limit) is not int or not 1 <= limit <= 100:
            raise HTTPException(status_code=400, detail="检查范围无效，请重新检查")
        keys = {}
        removals = {}
        if "selected" in payload:
            selected = payload["selected"]
            if not isinstance(selected, list) or not 1 <= len(selected) <= limit:
                raise HTTPException(status_code=400, detail="请选择本批需要更新的文章")
            for item in selected:
                if (not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] <= 0
                        or item["id"] in keys or not isinstance(item.get("review_key"), str) or not item["review_key"]):
                    raise HTTPException(status_code=400, detail="所选文章或预览信息无效")
                keys[item["id"]] = item["review_key"]
                if mode == "review":
                    wanted = item.get("remove_keys")
                    if (not isinstance(wanted, list) or not wanted or not all(isinstance(k, str) for k in wanted)
                            or len(set(wanted)) != len(wanted)):
                        raise HTTPException(status_code=400, detail="请逐项勾选要移除的分类")
                    removals[item["id"]] = set(wanted)
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            articles = conn.execute("SELECT id,title,summary,content,domains,manual_domains,excluded_auto_domains FROM articles WHERE id>? ORDER BY id LIMIT ?",
                                    (after_id, limit)).fetchall()
            updates = []
            for article in articles:
                if keys and article["id"] not in keys:
                    continue
                reasons = {} if mode == "review" else None
                proposal = rule_domain_proposal(conn, article, reasons=reasons)
                diff = _domain_reclassification_diff(conn, article, proposal, mode, reasons)
                if diff["has_changes"] and (not keys or keys[article["id"]] == diff["review_key"]):
                    if mode == "review":
                        allowed = {row["key"]: row.get("requires", []) for row in diff["unmatched"]}
                        wanted = removals[article["id"]]
                        if not wanted.issubset(allowed) or any(not wanted.issuperset(allowed[k]) for k in wanted):
                            raise HTTPException(status_code=400, detail="请核对所选分类，保留子分类时也要保留所属领域")
                    updates.append((article, proposal, diff))
            if keys and len(updates) != len(keys):
                raise HTTPException(status_code=409, detail="文章或分类已变化，本批未更新。请重新检查后再确认。")
            for article, proposal, diff in updates:
                if mode != "legacy":
                    domain_taxonomy_module.apply_reviewed_changes(conn, article, diff, removals.get(article["id"], set()))
                    continue
                for candidate in proposal["suggestions"]:
                    domain_taxonomy_module.suggest(conn, candidate["name"], candidate["parent_id"], article["id"],
                                                   candidate["keywords"])
                domain_taxonomy_module.apply_classification(
                    conn, article["id"], proposal["domains"], proposal["subcategories"],
                    status="queued" if proposal["needs_ai"] else "done",
                )
            conn.commit()
            return {"processed": len(updates), "scanned": len(articles), "next_after_id": articles[-1]["id"] if articles else None}
        finally:
            conn.close()

    @router.put("/api/domains/rename")
    def rename_domain(payload: dict = Body(...)):
        """重命名专业领域：同步更新所有文章，避免留下孤立标签。"""
        old = str(payload.get("old") or "").strip()
        new = str(payload.get("new") or "").strip()
        if not old or not new:
            raise HTTPException(status_code=400, detail="缺少旧名称或新名称")
        if old == new:
            return {"ok": True, "updated": 0}
        conn = get_db()
        updated = 0
        try:
            conn.execute("BEGIN IMMEDIATE")
            source = conn.execute("SELECT id FROM domain_taxonomy WHERE parent_id IS NULL AND name=?", (old,)).fetchone()
            _check_name(conn, new, None, source[0] if source else None)
            rows = conn.execute("SELECT id, domains FROM articles").fetchall()
            if any(new in domain_taxonomy_module._items(row["domains"]) for row in rows):
                raise HTTPException(status_code=409, detail="同名专业领域已存在")
            if not source and not any(old in domain_taxonomy_module._items(row["domains"]) for row in rows):
                raise HTTPException(status_code=404, detail="该专业领域已变化，请刷新目录")
            for row in rows:
                domains = domain_taxonomy_module._items(row["domains"])
                if old not in domains:
                    continue
                merged = []
                for item in domains:
                    value = new if item == old else item
                    if value not in merged:
                        merged.append(value)
                conn.execute(
                    "UPDATE articles SET domains=? WHERE id=?",
                    (json.dumps(merged, ensure_ascii=False), row["id"]),
                )
                updated += 1
            conn.execute("UPDATE domain_taxonomy SET name=? WHERE name=? AND parent_id IS NULL", (new, old))
            domain_taxonomy_module.update_job_domain_names(conn, {old: new}, set())
            conn.execute("INSERT OR IGNORE INTO domain_taxonomy_suppressed_roots(name) VALUES (?)", (old,))
            conn.execute("DELETE FROM domain_taxonomy_suppressed_roots WHERE name=?", (new,))
            for column in ("manual_domains", "excluded_auto_domains"):
                for article in conn.execute(f"SELECT id,{column} FROM articles"):
                    values = domain_taxonomy_module._items(article[column])
                    if old in values:
                        conn.execute(f"UPDATE articles SET {column}=? WHERE id=?",
                                     (domain_taxonomy_module._json(dict.fromkeys(new if value == old else value for value in values)), article["id"]))
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "updated": updated}

    @router.delete("/api/domains/{name}")
    def delete_domain(name: str):
        """从所有文章中移除某个专业领域。"""
        target = str(name or "").strip()
        if not target:
            raise HTTPException(status_code=400, detail="缺少名称")
        conn = get_db()
        updated = 0
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("SELECT id, domains FROM articles").fetchall()
            for row in rows:
                domains = domain_taxonomy_module._items(row["domains"])
                if target not in domains:
                    continue
                remaining = [item for item in domains if item != target]
                conn.execute(
                    "UPDATE articles SET domains=? WHERE id=?",
                    (json.dumps(remaining, ensure_ascii=False), row["id"]),
                )
                updated += 1
            conn.execute("DELETE FROM domain_taxonomy WHERE name=? AND parent_id IS NULL", (target,))
            domain_taxonomy_module.update_job_domain_names(conn, {}, {target})
            conn.execute("INSERT OR IGNORE INTO domain_taxonomy_suppressed_roots(name) VALUES (?)", (target,))
            for column in ("manual_domains", "excluded_auto_domains"):
                for article in conn.execute(f"SELECT id,{column} FROM articles"):
                    values = domain_taxonomy_module._items(article[column])
                    if target in values:
                        conn.execute(f"UPDATE articles SET {column}=? WHERE id=?",
                                     (json.dumps([value for value in values if value != target], ensure_ascii=False), article["id"]))
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "updated": updated}

    return router

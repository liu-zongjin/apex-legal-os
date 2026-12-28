"""Rule proposals and asynchronous article classification against the current taxonomy."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
from typing import Callable

from . import ai_config, domain_taxonomy
from .ai_responses import extract_choice
from .article_paragraphs import _plain_article_text
from .domain_classification import LEGAL_DOMAINS_V2, clean_domain_text
from .legal_knowledge import content_hash, parse_model_json


def rule_domain_proposal(
    conn: sqlite3.Connection, article: sqlite3.Row, *, classify_domains: Callable, reasons=None,
) -> dict:
    title = clean_domain_text(article["title"], keep_citations=True)
    abstract = clean_domain_text(_plain_article_text(article["summary"] or ""))[:1200]
    content = _plain_article_text(article["content"] or "")
    body = clean_domain_text(content[:30000])
    summary = abstract or body[:1000]
    catalog = domain_taxonomy.taxonomy(conn)
    available = {root["name"] for root in catalog}
    excluded = set(domain_taxonomy._items(article["excluded_auto_domains"]))
    manual = domain_taxonomy._items(article["manual_domains"])
    root_evidence = {}
    roots = [name for name in classify_domains(content, title=title, summary=abstract, reasons=reasons, evidence=root_evidence)
             if name in available and name not in excluded]
    extra = {}
    for root in catalog:
        name = root["name"]
        if name in LEGAL_DOMAINS_V2 or name in excluded:
            continue
        evidence = domain_taxonomy.additional_root_reason(root, title, summary)
        if evidence:
            extra[name] = evidence
        elif reasons is not None:
            reasons[name] = f"标题和摘要未明确涉及「{name}」的核心主题，仅凭正文提及不会添加这个领域。"
    # An accepted specialist domain named in the title takes precedence over
    # background mentions. Manual assignments are outside the automatic limit.
    ordered = [name for name in extra if extra[name].startswith("标题")] + roots
    ordered.extend(name for name in extra if name not in ordered)
    if reasons is not None:
        for name in ordered[5:]:
            reasons[name] = "另有 5 个领域的主题依据更明确。"
    roots = ordered[:5]
    effective = list(dict.fromkeys(roots + [name for name in manual if name not in excluded]))
    children = domain_taxonomy.matched_children(catalog, title, summary, effective, body, reasons)
    if not abstract:
        # Without a summary the matcher uses the opening passage instead.
        for matches in (children, extra):
            for key, reason in matches.items():
                matches[key] = reason.replace("摘要开头", "正文开头").replace("摘要", "正文前 1000 字")
    suggestions = domain_taxonomy.rule_child_candidates(conn, title, summary, effective)
    covered = {candidate["parent_id"] for candidate in suggestions}
    covered.update(root["id"] for root in catalog if any(child["id"] in children for child in root["children"]))
    unresolved = [root["name"] for root in catalog if root["name"] in effective and root["id"] not in covered]
    return {"domains": roots, "subcategories": list(children), "suggestions": suggestions,
            "unresolved": unresolved, "needs_ai": not effective or bool(unresolved),
            "child_evidence": children, "root_evidence": {**root_evidence, **extra}}


def _classification_prompt(article: sqlite3.Row, catalog: list, proposal: dict) -> tuple[list, str]:
    # Ask for gaps only. AI must not re-expand a resolved article into
    # every domain mentioned by a citation or an incidental example.
    eligible = set(proposal["unresolved"])
    if not eligible:
        eligible = {root["name"] for root in catalog} - set(domain_taxonomy._items(article["excluded_auto_domains"]))
    owners = {child["id"] for _, child in domain_taxonomy.preferred_children(catalog).values()}
    options = [{"id": root["id"], "name": root["name"],
                "children": [{"id": c["id"], "name": c["name"]} for c in root["children"]
                             if c["id"] in owners and (root["name"], domain_taxonomy.topic_key(c["name"]))
                             not in domain_taxonomy.CHILD_TOPIC_TERMS]}
               for root in catalog if root["name"] in eligible]
    prompt = (
        "根据文章内容进行法律专业领域分类。只能选择目录中的已有类别；如确无合适类别，"
        "仅当现有目录无法容纳，且主题能覆盖多篇不同文章时，才在 suggestions 中提出最多2个新领域或子分类。"
        "子分类须是稳定、宽泛的法律主题，名称不超过12字；一级领域不超过8字。"
        "单篇案例争点、裁判结论、法条名、文章标题及其缩写均不得作为分类建议。"
        "只补充目录中未解决的主题，每个领域最多一个子类。仅有引文、案情背景或一般用语时留空。"
        "不得根据网址、作者、来源网站分类。只返回 JSON 对象："
        '{"domains":["现有一级名称"],"subcategories":[现有子类ID],'
        '"suggestions":[{"name":"可复用主题名称","parent_id":现有一级ID或null,"keywords":["识别词"]}]}。'
        f"\n已识别领域：{json.dumps(proposal['domains'], ensure_ascii=False)}"
        f"\n目录：{json.dumps(options, ensure_ascii=False)}"
        f"\n标题：{article['title']}\n摘要：{article['summary']}"
        f"\n正文节选：{_plain_article_text(article['content'] or '')[:5500]}"
    )
    return options, prompt


def _merge_model_topics(proposal: dict, options: list, parsed: dict, candidates: list) -> None:
    domain_taxonomy.fill_unresolved_topics(proposal, options, parsed)
    proposed = parsed.get("suggestions")
    if not isinstance(proposed, list):
        proposed = [parsed["suggestion"]] if isinstance(parsed.get("suggestion"), dict) else []
    valid_parent = {root["id"] for root in options}
    for candidate in proposed[:2]:
        if not isinstance(candidate, dict) or not isinstance(candidate.get("name"), str):
            continue
        parent = candidate.get("parent_id")
        if parent is None or (type(parent) is int and parent in valid_parent):
            words = candidate.get("keywords")
            candidates.append({"name": candidate["name"], "parent_id": parent,
                               "keywords": [word for word in words if isinstance(word, str)][:8]
                               if isinstance(words, list) else []})


async def classify_queued_article(
    article_id: int, *, get_db: Callable, rule_domain_proposal: Callable, call_ai: Callable,
) -> None:
    conn = get_db()
    try:
        conn.execute("BEGIN")
        article = conn.execute("SELECT id,title,summary,content,domains,manual_domains,excluded_auto_domains FROM articles WHERE id=?", (article_id,)).fetchone()
        if article is None:
            conn.rollback()
            conn.execute("""DELETE FROM domain_classification_jobs WHERE article_id=?
                            AND NOT EXISTS (SELECT 1 FROM articles WHERE id=?)""", (article_id, article_id))
            conn.commit()
            return
        fingerprint = hashlib.sha256(((article["title"] or "") + (article["content"] or "")).encode()).hexdigest()
        proposal = rule_domain_proposal(conn, article)
        catalog = domain_taxonomy.taxonomy(conn)
        choice_sql = "SELECT subcategory_id,mode FROM article_subcategory_choices WHERE article_id=?"
        choices = dict(conn.execute(choice_sql, (article_id,)))
        # The article INSERT trigger queues an independent domain pass. A
        # task center import must use local taxonomy rules even with a provider.
        imported = conn.execute(
            """SELECT content_hash FROM knowledge_extraction_jobs
               WHERE article_id=? AND trigger_type IN ('workbuddy','codex','kimi','harness') AND status='completed'
               ORDER BY id DESC LIMIT 1""", (article_id,),
        ).fetchone()
        local_only = bool(imported and imported[0] == content_hash(article["content"]))
        conn.commit()
        unresolved = local_only and proposal["needs_ai"]
        candidates = list(proposal["suggestions"])
        if not local_only and proposal["needs_ai"] and _plain_article_text(article["content"] or "").strip():
            options, prompt = _classification_prompt(article, catalog, proposal)
            try:
                data, _model = await call_ai(
                    ai_config.effective_purpose_model("summary"),
                    [{"role": "system", "content": "你是法律知识库分类助手。仅根据文章主题判断。"}, {"role": "user", "content": prompt}],
                    temperature=0, max_tokens=450,
                )
                answer, _, finish = extract_choice(data)
                if finish in {"length", "max_tokens"}:
                    raise ValueError("分类结果不完整")
                parsed = parse_model_json(answer)
                _merge_model_topics(proposal, options, parsed, candidates)
            except Exception as exc:
                unresolved = True
                print(f"[domain-classification] AI unavailable for article {article_id}: {exc}")
        # Never hold a write lock during a model call. Edits or a concurrent
        # catalog change invalidate the answer, leaving the job for a fresh pass.
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT id,title,summary,content,domains,manual_domains,excluded_auto_domains FROM articles WHERE id=?",
                               (article_id,)).fetchone()
        if (current and all(current[k] == article[k] for k in ("title", "summary", "content"))
                and dict(conn.execute(choice_sql, (article_id,))) != choices):
            # A review can add a child under an unchanged parent during inference.
            # Retrying immediately would undo the newer decision just as surely.
            conn.execute("""UPDATE domain_classification_jobs SET status='needs_review'
                            WHERE article_id=? AND status='queued'""", (article_id,))
            conn.commit()
            return
        if current != article or catalog != domain_taxonomy.taxonomy(conn):
            conn.rollback()
            return
        for candidate in candidates:
            domain_taxonomy.suggest(conn, candidate["name"], candidate["parent_id"], article_id, candidate["keywords"])
        assigned = proposal["domains"] or domain_taxonomy._items(article["manual_domains"])
        status = "needs_review" if not assigned or unresolved else "done"
        changed = domain_taxonomy.apply_classification(
            conn, article_id, proposal["domains"], proposal["subcategories"],
            status=status, expected_hash=fingerprint, preserve_auto=unresolved,
        )
        if changed:
            conn.commit()
        else:
            conn.rollback()
    finally:
        conn.close()


async def domain_classification_loop(*, get_db: Callable, classify_article: Callable) -> None:
    while True:
        try:
            conn = get_db()
            try:
                rows = conn.execute("SELECT article_id FROM domain_classification_jobs WHERE status='queued' ORDER BY updated_at LIMIT 10").fetchall()
            finally:
                conn.close()
            for row in rows:
                await classify_article(row[0])
        except Exception as exc:
            print(f"[domain-classification] worker error: {exc}")
        await asyncio.sleep(3)

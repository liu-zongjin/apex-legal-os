"""Scoped article retrieval, exact lookups and reviewed local material."""

from __future__ import annotations

from contextlib import closing
import re

import httpx

from . import ask_intent
from .ask_intent import explicit_subquestions as _explicit_ask_subquestions
from .ask_evidence import LocalEvidence, ResearchScope
from .ask_local_search import (
    article_evidence_parts, find_exact_provisions as _find_exact_provisions,
    requests_entire_library, scoped_article_texts,
)
from .legal_provisions import exact_provision_requests
from .ask_progress_routes import _ask_progress_event


def _exact_provision_response(match: dict, model: str, source_mode: str) -> dict:
    """One checkable locator per provision, including nonadjacent articles."""
    blocks, sources, citations = [], {}, []
    previous = None
    for item in match['provisions']:
        ident, text = item['article_id'], item['text']
        if previous != ident:
            blocks.append(f"《{item['title']}》相关条文原文如下：")
            previous = ident
        blocks.append('> ' + text.replace('\n', '\n> '))
        sources[ident] = dict(id=ident, title=item['title'], source=item['source'])
        citations.append(dict(**sources[ident], article_id=ident, heading=item['heading'],
                              paragraph_index=item['paragraph_index'], quote=text, excerpt=text[:240],
                              char_start=item['char_start'], char_end=item['char_end'], verified=True))
    return {
        'answer': '\n\n'.join(blocks),
        'reasoning': None,
        'is_reasoning_model': False,
        'sources': list(sources.values()),
        'cited_sources': citations,
        'articles_found': len(sources),
        'approved_knowledge_used': 0,
        'case_library_used': False,
        'case_library_error': None,
        'national_law_used': False,
        'national_law_error': None,
        'external_sources': [],
        'source_mode': source_mode,
        'model_used': model,
        'retrieval_mode': 'exact_provision',
    }


def _search_ask_articles(question, conn, top_k, article_ids=None, original_question=None, plan_tasks=None, *, search, supports_tasks):
    """One scope, term budget and ranking pass for the original question and its tasks."""
    original = original_question or question
    explicit = _explicit_ask_subquestions(original, limit=6)
    parts = [part for part in explicit or ask_intent.task_spans(original, plan_tasks, limit=6) if part != question]
    if supports_tasks():
        options = {'task_queries': parts} if len(parts) >= 2 else {}
        return search(question, conn, top_k=top_k, article_ids=article_ids, **options), []

    # SQLite before 3.35 lacks materialized CTEs. Keep the bounded fallback
    # and apply the same article whitelist to every subquery.
    parts = parts[:3]
    searches = [question] + parts
    groups = [search(q, conn, top_k=top_k, article_ids=article_ids) for q in searches]
    if not parts:
        return groups[0], []
    counts = [len(group) for group in groups[1:]]
    selected, seen = [], set()
    for index in range(max((len(group) for group in groups), default=0)):
        for group in groups:
            if index >= len(group):
                continue
            article = group[index]
            if article['id'] not in seen:
                selected.append(article)
                seen.add(article['id'])
                if len(selected) >= top_k:
                    return selected, counts
    return selected, counts


def _get_kb_meta(conn) -> dict:
    """获取知识库文章总数和目录预览"""
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    rows = conn.execute("SELECT id, title FROM articles ORDER BY id LIMIT 50").fetchall()
    titles = [{"id": r[0], "title": r[1]} for r in rows]
    return {"total": total, "titles": titles}


def _is_kb_meta_question(question: str) -> bool:
    """判断是否是询问知识库本身信息的元问题"""
    META_PATTERNS = [
        "知识库", "几篇", "多少篇", "有哪些文章", "有哪些内容", "有哪些法",
        "收录了", "包含哪些", "有什么文章", "文章列表", "有几篇", "包括哪些",
        "有哪些资料", "有哪些法规", "有哪些法律", "有哪些案例", "收集了",
        "入库", "库里", "库中",
    ]
    # “有哪些案例/法规” is usually a substantive research request. A catalog
    # question must actually refer to the collection, not merely mention laws.
    return (bool(re.search(r'知识库|库里|库中|收录|收集|入库|文章列表|多少篇|几篇', question))
            and bool(re.search(r'多少|几篇|哪些文章|文章列表|目录|统计|总数|包含哪些|收录了哪些', question))
            and not re.search(r'检索|查找|寻找|分析|对比|支持.{0,20}观点', question))


def _is_casual_chat(question: str) -> bool:
    """判断是否是日常闲聊（与法律/知识库无关）"""
    CASUAL_PATTERNS = [
        "你好", "您好", "hello", "hi", "早上好", "下午好", "晚上好",
        "谢谢", "感谢", "再见", "拜拜",
        "天气", "吃饭", "心情", "开心", "难过",
        "你是谁", "你叫什么", "你能做什么", "怎么使用", "帮助",
    ]
    q_lower = question.lower().strip().rstrip('？?。！!')
    # Substring matching classified “请帮助检索…” and English words containing
    # “hi” as chat. General task understanding is handled by the semantic router.
    return q_lower in CASUAL_PATTERNS


def collect_local(
    scope: ResearchScope, *, get_db, collection_label, load_catalog, search_articles, exact_response,
) -> LocalEvidence | dict:
    """Return a final answer for exact queries or the evidence for the next step."""
    retrieval = scope.strategy["config"]["retrieval"]
    policy = 'collection' if collection_label or (scope.scoped_ids and scope.classification["is_integrate"]) else 'case' if scope.classification["case_intent"] else 'ordinary'
    article_budget = retrieval[policy + '_total_budget']
    kb_total = 0
    kb_overview_text = ""
    relevant_articles = []
    subquestion_counts = []
    if not scope.mcp_only:
        with closing(get_db()) as conn:
            if scope.local_only and not (scope.scoped_ids or scope.skill_id or scope.case_search) and re.fullmatch(
                r'(?:请问)?(?:我[的]?)?(?:本地)?(?:知识库|库里|库中)(?:里|中)?(?:一共|总共|共)?'
                r'(?:有|收录了?)?(?:多少|几)篇文章[？?。，,]?(?:只(?:报|答|写)篇数)?[。！!？?]?',
                re.sub(r'\s+', '', scope.original_question),
            ):
                total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
                return {"answer": f"{total} 篇", "sources": [], "cited_sources": [], "external_sources": [],
                        "source_mode": scope.route.source_mode, "retrieval_mode": "article_count", "model_used": "",
                        "research_trace": ["已在本地统计全库文章篇数。"]}

            # “某法第N条原文”属于可确定定位的查询：直接从本地原文切出完整条文，
            # 不再让通用语义检索或模型决定该条文是否存在。
            if (
                scope.strategy["config"]["classification"]["exact_provision_enabled"]
                and not scope.forced_case_search and not scope.effective_mcp_sources
                and not scope.is_meta and not scope.is_casual
            ):
                # Short-circuit only when the user's own request is a complete provision
                # lookup; a rewritten follow-up must not erase additional requirements.
                targets = exact_provision_requests(scope.original_question)
                exact_match = _find_exact_provisions(
                    scope.original_question, conn, article_ids=scope.scoped_ids or None, requests=targets
                )
                if targets and not exact_match and scope.local_only:
                    _ask_progress_event(scope.request_id, "complete", "未能逐条定位本轮请求的原文", status="complete")
                    return {
                        "answer": "本次在所选知识库范围内未能按题名、版本和条号唯一定位请求的全部原文。"
                                  "请确认题名和条号，或选择对应版本的原文后重试。",
                        "articles_found": 0, "sources": [], "cited_sources": [], "external_sources": [],
                        "source_mode": scope.route.source_mode, "retrieval_mode": "unresolved_provision", "model_used": "",
                        "strategy_decision": scope.classification,
                    }
                if exact_match:
                    _ask_progress_event(
                        scope.request_id, "exact_provision", "已从本地法规原文精确定位目标条文",
                        data={"law_title": exact_match.get("title") or "", "article_id": exact_match.get("id")},
                    )
                    response_payload = exact_response(exact_match, scope.model, scope.route.source_mode)
                    response_payload.update({
                        "strategy_version_id": scope.strategy["id"],
                        "strategy_version": scope.strategy["version_label"],
                        "strategy_decision": scope.classification,
                    })
                    _ask_progress_event(scope.request_id, "complete", "问答完成", status="complete")
                    return response_payload

            if scope.scoped_ids:
                marks = ','.join('?' for _ in scope.scoped_ids)
                kb_titles = [dict(row) for row in conn.execute(
                    f"SELECT id,title FROM articles WHERE id IN ({marks}) ORDER BY id", scope.scoped_ids)]
                kb_total = len(kb_titles)
            else:
                kb_meta = load_catalog(conn)
                kb_titles, kb_total = kb_meta["titles"], kb_meta["total"]
            scope_name = collection_label or ('所选范围' if scope.scoped_ids else '本知识库')
            kb_overview_lines = [f"【知识库概览】{scope_name}共收录 {kb_total} 篇文章，以下为目录预览："]
            for t in kb_titles[:50]:
                kb_overview_lines.append(f"  · [{t['id']}] {t['title']}")
            if kb_total > 50:
                kb_overview_lines.append(f"  …（还有 {kb_total - 50} 篇文章未列出）")
            kb_overview_text = "\n".join(kb_overview_lines)

            if not scope.is_meta and not scope.is_casual:
                _ask_progress_event(scope.request_id, 'local_search_start', '正在指定范围内检索本地资料')
                relevant_articles, subquestion_counts = search_articles(
                    scope.route.question, conn,
                    top_k=retrieval[policy + "_top_k"],
                    article_ids=scope.scoped_ids or None,
                    original_question=scope.original_question,
                    plan_tasks=scope.route.intent_plan.get('tasks'),
                )
                read_ids = scope.scoped_ids or None
                if not scope.scoped_ids and requests_entire_library(scope.original_question):
                    read_ids = [row[0] for row in conn.execute(
                        "SELECT id FROM articles ORDER BY created_at DESC,id LIMIT ?", (article_budget // 32 + 1,))]
                relevant_articles = scoped_article_texts(
                    conn, read_ids, relevant_articles, article_budget, exhaustive=scope.classification["is_integrate"])
                if subquestion_counts:
                    _ask_progress_event(scope.request_id, "subquestion_retrieval",
                        f"已对原话中的 {len(subquestion_counts)} 个要点分别补充本地检索；命中不代表证据充分",
                        data={"candidate_counts": subquestion_counts})
                _ask_progress_event(
                    scope.request_id, "local_retrieval",
                    f"本地知识库检索完成，召回 {len(relevant_articles)} 篇相关文章",
                    data={"article_count": len(relevant_articles)},
                )

    # Title-only candidates must not displace later evidence or change its article ID.
    per_article = retrieval[policy + '_per_article_limit']
    if (scope.classification["is_integrate"] or len(scope.scoped_ids) == 1) and (not scope.scoped_ids or len(relevant_articles) == len(scope.scoped_ids)):
        per_article = article_budget
    context_parts, sources, partial = article_evidence_parts(relevant_articles, article_budget, per_article)
    article_context_text = "\n\n".join(context_parts)
    coverage_notes = []
    if scope.scoped_ids and not scope.mcp_only and not scope.is_meta and not scope.is_casual:
        if (scope.classification["is_integrate"] and len(sources) < len(scope.scoped_ids)) or partial:
            coverage_notes.append(f"所选 {len(scope.scoped_ids)} 篇文章中，本轮提供 {len(sources)} 篇正文"
                                  + ("，部分为节选" if partial else "") + "。未提供的内容不能视为不存在。")
    elif scope.classification["is_integrate"] and not (scope.mcp_only or scope.is_meta or scope.is_casual) and (partial or len(sources) < kb_total):
        coverage_notes.append(f"本轮提供 {len(sources)} 篇知识库正文" + ("，部分为节选" if partial else "")
                              + "，不能据此认定已覆盖全库。")

    research_trace = (
        ["AI 已先行识别并自动选择 MCP 来源：" + "、".join(sorted(scope.route.auto_mcp_sources))]
        if scope.route.auto_mcp_sources else []
    )

    if scope.route.intent_plan['status'] == 'ready' and scope.route.intent_plan['uncertainties']:
        research_trace.append("任务分析提示可能存在：" + "、".join(scope.route.intent_plan['uncertainties']) + "；需结合原话判断。")
    if subquestion_counts:
        research_trace.append("原话要点分别检索到候选文章数：" +
                              "、".join(str(count) for count in subquestion_counts) +
                              "；候选命中不代表内容足以支持结论。")

    return LocalEvidence(
        sources, relevant_articles, context_parts, article_context_text, kb_overview_text,
        coverage_notes, research_trace,
    )


async def add_reviewed_material(
    scope: ResearchScope, local: LocalEvidence, *, get_db, approved_knowledge_context,
) -> None:
    # ── 已审核法律知识层：只读取 approved，待审核/驳回/需复核永不进入问答 ──
    knowledge_context_text = ""
    knowledge_context_citations = []
    if not scope.mcp_only and not scope.is_meta and not scope.is_casual:
        with closing(get_db()) as conn:
            knowledge_context_text, knowledge_context_citations = approved_knowledge_context(
                conn, scope.route.question, article_ids=scope.scoped_ids or None, limit=3 if scope.classification["case_intent"] else 6
            )
        existing_source_ids = {int(item.get("id") or 0) for item in local.sources}
        for citation in knowledge_context_citations:
            if citation["article_id"] not in existing_source_ids:
                local.sources.append({
                    "id": citation["article_id"], "title": citation["title"], "source": "",
                })
                existing_source_ids.add(citation["article_id"])

    # ── WorkBuddy 增强模式：调用 MCP Bridge 获取语义级知识库上下文 ─
    mcp_extra_context = ""
    if not scope.mcp_only and not scope.local_only and scope.model == "workbuddy" and not scope.scoped_ids:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                mcp_resp = await client.post(
                    "http://localhost:3099/call",
                    json={"name": "search_articles", "arguments": {"keyword": scope.route.question.strip(), "limit": 8}}
                )
                if mcp_resp.status_code == 200:
                    mcp_data = mcp_resp.json()
                    if mcp_data.get("ok") and mcp_data.get("result"):
                        mcp_text = mcp_data["result"]["content"][0]["text"]
                        mcp_extra_context = (
                            "\n\n" + "=" * 60 + "\n"
                            "【WorkBuddy 语义检索结果】（法律 AI 语义引擎深度检索）\n"
                            + mcp_text + "\n" + "=" * 60 + "\n\n"
                        )
        except Exception:
            mcp_extra_context = ""

    local.knowledge_context_text = knowledge_context_text
    local.knowledge_context_citations = knowledge_context_citations
    local.mcp_extra_context = mcp_extra_context

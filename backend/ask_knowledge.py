"""Coordinate routing, exact lookups, evidence collection and citation-checked generation."""

from __future__ import annotations

from typing import Callable, NamedTuple

from fastapi import HTTPException

from . import ask_single_source, national_law_qa
from .ai_strategy import classify_question as classify_ai_question
from .ask_ai_runtime import _readable_exception_message
from .ask_context import normalise_conversation_context as _normalise_ask_conversation_context
from .ask_evidence import ExternalEvidence, ResearchScope
from .ask_intent import needs_intent_plan as _ask_needs_intent_plan
from .ask_local_evidence import (
    _exact_provision_response, _is_casual_chat, _is_kb_meta_question, add_reviewed_material, collect_local,
)
from .ask_local_search import needs_collection_read
from .ask_company_evidence import collect_company
from .ask_legal_evidence import collect_legal
from .ask_personal_evidence import collect_personal
from .ask_planning import _ask_source_coverage, _enterprise_mcp_query_text
from .ask_progress_routes import _AI_STRATEGY_REQUEST_SNAPSHOT, _ask_progress_event
from .ask_prompt import MCP_SOURCE_LABELS
from .ask_research_answer import generate_answer
from .ask_routing import route_ask_sources
from .legal_provisions import exact_provision_requests
from .national_law_mcp import NationalLawError


class KnowledgeServices(NamedTuple):
    """Live application adapters pinned at the start of a question."""
    quark_enabled: bool
    load_document: Callable
    case_sources: Callable
    get_db: Callable
    strategy_snapshot: Callable
    plan_intent: Callable
    resolve_follow_up: Callable
    plan_sources: Callable
    direct_answer: Callable
    load_catalog: Callable
    search_articles: Callable
    national_laws: Callable
    plan_company: Callable
    approved_knowledge: Callable
    skill_instruction: Callable
    fallback_model: Callable
    call_answer: Callable
    finalize_citations: Callable


async def answer_knowledge(question, model, source_mode, request_id, skill_id, conversation_context, *,
                            services: KnowledgeServices, single_article,
                            article_ids=None, case_search=False, law_target=None, drive_items=None,
                            collection_label='', prepared_plan=None):
    follow_up_context = _normalise_ask_conversation_context(conversation_context)
    original_question = question
    # A deep-copied strategy snapshot is pinned for the whole request. Saving a
    # new version while this request is running only affects the next request.
    strategy = _AI_STRATEGY_REQUEST_SNAPSHOT.get() or services.strategy_snapshot(services.get_db)
    strategy_config = strategy["config"]
    strategy_version_id = strategy["id"]
    _ask_progress_event(request_id, "received", "已接收问题，开始识别任务类型与检索范围")
    route = await route_ask_sources(
        original_question,
        source_mode=source_mode,
        model=model,
        history=follow_up_context,
        has_article_scope=bool(article_ids),
        case_search=case_search,
        routing=strategy_config["routing"],
        quark_enabled=services.quark_enabled,
        default_case_sources=services.case_sources,
        needs_intent_plan=_ask_needs_intent_plan,
        plan_intent=services.plan_intent,
        resolve_follow_up=services.resolve_follow_up,
        plan_auto_mcp=services.plan_sources,
        exact_law_lookup=bool(law_target), prepared_plan=prepared_plan,
        progress=lambda phase, message, **kwargs: _ask_progress_event(request_id, phase, message, **kwargs),
    )
    source_mode = route.source_mode
    intent_plan = route.intent_plan
    if task_kind := route.direct_task_kind:
        result = await services.direct_answer(
            original_question, model, conversation_context, skill_id, request_id,
            'direct_ai_web' if task_kind == 'web' else 'direct_ai', intent_plan=intent_plan,
        )
        result['task_understanding'] = intent_plan
        result['source_mode'] = source_mode
        result['task_route'] = task_kind
        return result

    question = route.question  # Retrieval aid only; the original remains authoritative.
    selected_mcp_sources = route.selected_mcp_sources
    effective_mcp_sources = route.auto_mcp_sources | selected_mcp_sources
    local_only = source_mode == "local_only"
    public_web_case_mode = source_mode == "public_web_cases"
    mcp_only = bool(selected_mcp_sources)
    national_law_only = mcp_only and effective_mcp_sources == {"national_law"}
    scoped_ids = []
    if article_ids:
        try:
            scoped_ids = list(dict.fromkeys(int(value) for value in article_ids.split(',') if value.strip()))
        except ValueError:
            raise HTTPException(status_code=400, detail="文章范围参数无效")
        if not scoped_ids:
            raise HTTPException(status_code=400, detail="文章范围不能为空")

    # 判断问题类型，决定检索策略。
    is_meta = _is_kb_meta_question(question)
    is_casual = _is_casual_chat(question)
    forced_case_search = bool(case_search) and not is_meta and not is_casual
    classification = classify_ai_question(
        question, strategy_config, forced_case=forced_case_search,
        is_meta=is_meta, is_casual=is_casual,
    )
    case_intent = classification["case_intent"]
    law_intent = classification["law_intent"]
    _ask_progress_event(
        request_id,
        "decompose",
        "已完成问题拆解",
        data={
            "case_research": case_intent,
            "case_report_mode": forced_case_search,
            "law_research": law_intent,
            "knowledge_scope": "指定文章" if scoped_ids else "全部知识",
            "selected_sources": (
                sorted(effective_mcp_sources)
                if effective_mcp_sources else (["local-only"] if local_only else ["hybrid-auto"])
            ),
            "strategy_version_id": strategy_version_id,
            "strategy_version": strategy["version_label"],
            "matched_rules": {
                "case": classification["case_hits"],
                "law": classification["law_hits"],
                "integrate": classification["integrate_hits"],
            },
        },
    )

    if national_law_only and law_target:
        _ask_progress_event(request_id, "national_law", "正在核对国家法规库的现行版本和条号")
        try:
            answer, external, trace, verified = await national_law_qa.lookup(
                law_target, services.load_document,
            )
        except NationalLawError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        _ask_progress_event(request_id, "complete", trace[-1], status="complete")
        return {
            "answer": answer, "sources": [], "cited_sources": None, "external_sources": external,
            "articles_found": 0, "approved_knowledge_used": 0, "model_used": "",
            "national_law_used": bool(external), "national_law_error": None,
            "source_mode": source_mode, "case_search_enabled": False,
            "source_coverage": _ask_source_coverage(["national_law"], {"national_law": verified}, {}),
            "research_trace": trace, "strategy_decision": classification,
        }

    # 夸克官方网盘助手已经完成“文件检索 → 文件理解 → 回答”的完整链路。
    # 单源模式直接交付其原始回答，避免再次交给通用模型改写或混入本地知识。
    if services.quark_enabled and selected_mcp_sources == {"quark_drive"}:
        return await ask_single_source.answer_drive(
            question, request_id, source_mode, strategy, strategy_version_id, classification, _ask_progress_event,
            items=drive_items,
        )

    # 邮箱单源模式：查收邮件、读取正文、收集发票附件都由邮箱适配器
    # 完成，直接交付其结果，不再混入本地知识或其它 MCP 来源。
    if selected_mcp_sources in ({"qq_mail"}, {"qq_exmail"}, {"netease_exmail"}):
        result = await ask_single_source.answer_mail(
            question, request_id, next(iter(selected_mcp_sources)), source_mode, strategy,
            strategy_version_id, classification, _ask_progress_event,
        )
        result["task_understanding"] = intent_plan
        return result

    is_integrate = (classification["is_integrate"] or needs_collection_read(original_question)
                    or needs_collection_read(question))
    classification["is_integrate"] = is_integrate
    # One selected result should have the reader's original paragraphs,
    # citation checks and recovery. Keep exact law and case lookups separate.
    if (len(scoped_ids) == 1 and not (mcp_only or forced_case_search or effective_mcp_sources
                                      or public_web_case_mode or is_meta or is_casual)
            and not (law_intent and not local_only) and not exact_provision_requests(original_question)):
        from . import ai_input
        ai_input.SCOPE.get()['intent_plan'] = intent_plan
        result = await single_article(
            scoped_ids[0], original_question, model, request_id, skill_id, conversation_context,
            resolved_question=question)
        return dict(result, sources=[dict(id=scoped_ids[0], title=result['article_title'])],
                    source_mode=source_mode, articles_found=1, strategy_decision=classification,
                    strategy_version_id=strategy_version_id, strategy_version=strategy["version_label"],
                    task_understanding=intent_plan)

    scope = ResearchScope(
        route, original_question, model, request_id, skill_id, strategy, classification,
        scoped_ids, case_search, is_meta, is_casual,
    )
    local = collect_local(
        scope, get_db=services.get_db, collection_label=collection_label, load_catalog=services.load_catalog,
        search_articles=services.search_articles, exact_response=_exact_provision_response,
    )
    if isinstance(local, dict):
        return local

    external = ExternalEvidence()
    research_trace = local.research_trace
    await collect_personal(scope, external, research_trace, drive_items=drive_items, quark_enabled=services.quark_enabled)
    await collect_legal(scope, external, research_trace, national_law_context_search=services.national_laws)
    await collect_company(
        scope, external, research_trace, plan_query=services.plan_company, query_text=_enterprise_mcp_query_text,
    )

    # 在 MCP-only 模式下，绝不允许“没有证据包”时回退到本地知识库或让模型
    # 依靠记忆作答。多来源中全部调用失败/未返回内容时，直接返回可操作的提示。
    selected_mcp_contexts, selected_mcp_errors = external.contexts, external.errors
    routed_mcp_sources = effective_mcp_sources or selected_mcp_sources
    source_coverage = _ask_source_coverage(routed_mcp_sources, selected_mcp_contexts, selected_mcp_errors)
    if mcp_only and not any(selected_mcp_contexts[source] for source in routed_mcp_sources):
        selected_names = "、".join(MCP_SOURCE_LABELS[source] for source in sorted(routed_mcp_sources))
        failed_names = "；".join(
            f"{MCP_SOURCE_LABELS[source]}：{selected_mcp_errors[source]}"
            for source in sorted(routed_mcp_sources) if selected_mcp_errors[source]
        )
        if national_law_only and not failed_names:
            answer = "国家法规库未查到匹配的法条。请提供法规名称和条号，例如「民法典第110条」，也可以问「民事诉讼法有多少条」。"
        else:
            answer = f"所选 MCP（{selected_names}）当前未返回可用于回答的数据。请核对企业名称、案号或检索词后重试。"
        if failed_names:
            answer += f"\n\n调用情况：{failed_names}"
        _ask_progress_event(request_id, "complete", "所选 MCP 未返回可用数据，未使用本地知识库", status="complete")
        return {
            "source_coverage": source_coverage,
            "task_understanding": intent_plan,
            "answer": answer,
            "sources": [],
            "cited_sources": None,
            "external_sources": [],
            "articles_found": 0,
            "approved_knowledge_used": 0,
            "source_mode": source_mode,
            "case_search_enabled": forced_case_search,
            "model_used": model,
            "research_trace": research_trace or None,
            "strategy_version_id": strategy_version_id,
            "strategy_version": strategy["version_label"],
            "strategy_decision": classification,
        }

    await add_reviewed_material(scope, local, get_db=services.get_db, approved_knowledge_context=services.approved_knowledge)
    return await generate_answer(
        scope, local, external, source_coverage,
        skill_instruction=services.skill_instruction(skill_id, question),
        fallback_model=services.fallback_model, call_answer=services.call_answer,
        finalize_citations=services.finalize_citations,
        error_message=_readable_exception_message,
    )

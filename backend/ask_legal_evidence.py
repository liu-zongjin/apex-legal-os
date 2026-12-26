"""Case-law and legislation retrieval respecting manual and automatic source selection."""

from __future__ import annotations

import asyncio

from fastapi import HTTPException

from . import national_law_qa

from .aluris_mcp import AlurisMCPError, GONGBAO_EXACT_HIT_MARKER, search_authoritative_cases
from .case_research import CASE_SOURCE_MCP, CASE_SOURCE_PUBLIC, search_cases_structured
from .national_law_mcp import NationalLawError
from .pkulaw_mcp import PkuLawMCPError, search_cases as search_pkulaw_mcp_cases, search_laws as search_pkulaw_mcp_laws
from .yuandian_mcp import YuandianMCPError, research_cases as research_yuandian_mcp_cases, search_laws as search_yuandian_mcp_laws
from .ask_progress_routes import _ask_progress_event
from .ask_evidence import ExternalEvidence, ResearchScope


async def collect_legal(
    scope: ResearchScope, evidence: ExternalEvidence, research_trace: list, *, national_law_context_search,
) -> None:
    effective_mcp_sources = scope.effective_mcp_sources
    use_aluris_mcp = "aluris" in effective_mcp_sources
    use_national_law_mcp = "national_law" in effective_mcp_sources
    use_yuandian_case_mcp = "yuandian_case" in effective_mcp_sources
    use_yuandian_law_mcp = "yuandian_law" in effective_mcp_sources
    use_pkulaw_case_mcp = "pkulaw_case" in effective_mcp_sources
    use_pkulaw_law_mcp = "pkulaw_law" in effective_mcp_sources
    aluris_only = scope.mcp_only and effective_mcp_sources == {"aluris"}
    national_law_only = scope.mcp_only and effective_mcp_sources == {"national_law"}
    # ── 法随·案例库 MCP：为法律问题补充最高法、最高检和法答网权威案例 ─
    case_library_context = ""
    case_library_error = ""
    gongbao_exact_hit = False
    if scope.mcp_only and use_aluris_mcp:
        case_search_sources = list(CASE_SOURCE_MCP)
    elif scope.public_web_case_mode:
        case_search_sources = list(CASE_SOURCE_PUBLIC)
    else:
        # 混合问答里的案例检索跟随用户在设置中选定的默认召回层。
        case_search_sources = [
            source for source in scope.route.automatic_case_sources
            if source not in CASE_SOURCE_MCP or source in scope.route.allowed_mcp_sources
        ]
    uses_case_mcp = "aluris" in case_search_sources
    uses_public_cases = "wikisource" in case_search_sources
    should_search_case_library = (
        scope.public_web_case_mode
        or use_aluris_mcp
        or (scope.forced_case_search and not scope.mcp_only and not scope.local_only)
        or (
            not scope.mcp_only
            and not scope.local_only
            and not scope.scoped_ids
            and not scope.is_casual
            and scope.classification["case_intent"]
            and not (
                scope.is_meta
                and not any(marker in scope.route.question for marker in ("案例", "裁判", "判决", "判例", "争点"))
            )
        )
    )
    if should_search_case_library and case_search_sources:
        try:
            wants_case_research = scope.public_web_case_mode or scope.forced_case_search or use_aluris_mcp or any(
                marker in scope.route.question for marker in (
                    "案例", "裁判", "判决", "类案", "支持与不支持", "相反观点"
                )
            )
            if wants_case_research or uses_public_cases:
                case_research = await search_cases_structured(
                    scope.route.question, top_k=6,
                    verify_sources=uses_case_mcp,
                    sources=case_search_sources,
                )
                case_text = case_research["result"]
            else:
                case_text = await search_authoritative_cases(scope.route.question, top_k=6)
            gongbao_exact_hit = uses_case_mcp and GONGBAO_EXACT_HIT_MARKER in case_text
            if uses_case_mcp:
                case_header = "【法随·案例库 MCP 权威案例检索结果】"
                case_note = (
                    "以下内容来自法随 MCP；完整案名查询还会由最高人民法院公报官网作精确校验，"
                    "以补充远端向量库可能漏召回的公报案例。"
                    "仅可依据其中展示的裁判规则、原文依据、案号和原文链接作答；正式引用前应打开原文核验上下文。"
                )
                research_trace.extend([
                    "识别案例检索争点与权威性要求",
                    "检索法随权威案例库并核验可用原文链接",
                ])
                _ask_progress_event(
                    scope.request_id, "aluris_cases", "法随权威案例检索与来源检查完成",
                    data={"result_chars": len(case_text)},
                )
            if uses_public_cases:
                public_case_note = (
                    "标注为公开存档的案例来自网络公开裁判文书案例数据库，属社区搬运的裁判文书扫描或转录。"
                    "引用时请注明“公开存档、非法院官方发布”，并打开原文核对案号、法院与裁判理由。"
                    "不得把存档案例说成指导性案例或公报案例，也不得补写未提供的事实。"
                )
                if uses_case_mcp:
                    case_header = "【法随·案例库 MCP 与公开互联网案例检索结果】"
                    case_note = "请按每项检索结果标注的来源分别引用。" + public_case_note
                else:
                    case_header = "【公开互联网案例检索结果（网络公开裁判文书案例数据库）】"
                    case_note = public_case_note
                research_trace.append("按争点检索公开互联网案例存档，并标注来源与核验级别")
                _ask_progress_event(
                    scope.request_id, "public_cases", "公开互联网案例检索完成",
                    data={"result_chars": len(case_text)},
                )
            case_library_context = (
                "\n\n" + "=" * 60 + "\n"
                + case_header + "\n"
                + case_note + "\n"
                + case_text
                + "\n" + "=" * 60 + "\n\n"
            ) if case_text.strip() else ""
        except AlurisMCPError as exc:
            if aluris_only:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            # 混合模式下远端案例库不可用时仍允许本地知识库正常回答。
            case_library_error = str(exc)

    # ── 国家法律法规数据库 MCP：补充现行或待生效的法规原文 ──────────
    national_law_context = ""
    national_law_sources = []
    national_law_error = ""
    # A scoped selection is a priority for local material, not a substitute for
    # an authoritative provision when the user explicitly asks for its text.
    scoped_provision_lookup = bool(scope.scoped_ids and scope.classification["law_intent"] and not scope.local_only and not scope.public_web_case_mode and not scope.mcp_only
        and any(word in scope.original_question for word in ('原文', '全文', '条文原文'))
        and any(word in scope.original_question for word in ('法', '条例', '规定', '司法解释')))
    should_search_national_laws = (
        use_national_law_mcp
        or (
            scope.route.mcp_auto_allowed and "national_law" in scope.route.allowed_mcp_sources
            and (not scope.scoped_ids or scoped_provision_lookup) and not scope.is_casual
            and (scope.classification["law_intent"] or scope.classification["case_intent"])
            and not (scope.is_meta and not any(marker in scope.route.question for marker in ("法律", "法规", "法条", "规定", "效力")))
        )
    )
    if should_search_national_laws:
        try:
            national_law_context, national_law_sources = await national_law_context_search(scope.route.question)
            research_trace.append("检索国家法规库相关现行法条")
            if national_law_sources:
                research_trace.append("核验法规名称、效力状态及官方出处")
            _ask_progress_event(
                scope.request_id, "national_law", "国家法规库检索完成" if national_law_sources else "国家法规库未返回匹配的法条",
                data={"source_count": len(national_law_sources)},
            )
        except NationalLawError as exc:
            if national_law_only:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            # 混合模式或双 MCP 模式下，单个远端来源失败不阻断其他来源。
            national_law_error = str(exc)

    # ── 元典 MCP：案例与法律法规是两套独立、可组合的数据源 ──────────
    yuandian_case_context = ""
    yuandian_case_error = ""
    should_search_yuandian_cases = use_yuandian_case_mcp or (
        scope.route.mcp_auto_allowed and "yuandian_case" in scope.route.allowed_mcp_sources
        and uses_case_mcp and not scope.scoped_ids and not scope.is_casual
        and scope.classification["case_intent"]
        and not (scope.is_meta and not any(marker in scope.route.question for marker in ("案例", "裁判", "判决", "判例", "争点")))
    )
    if should_search_yuandian_cases:
        try:
            yuandian_case_research = await research_yuandian_mcp_cases(scope.route.question, top_k=10)
            yuandian_case_text = yuandian_case_research["result"]
            research_trace.extend(yuandian_case_research.get("steps") or [])
            yuandian_case_context = (
                "\n\n" + "=" * 60 + "\n【元典·案例库 MCP 检索结果】\n"
                "以下数据来自元典案例 MCP 的实际返回。只能引用其中展示的案名、案号、事实、裁判观点和链接；"
                "未返回的内容不得补写。\n" + yuandian_case_text
                + "\n" + "=" * 60 + "\n\n"
            ) if yuandian_case_text.strip() else ""
            _ask_progress_event(
                scope.request_id,
                "yuandian_cases",
                f"元典分层案例检索完成，入选 {yuandian_case_research.get('case_count', 0)} 件，详情核验 {yuandian_case_research.get('verified_count', 0)} 件",
                data={
                    "selected_count": yuandian_case_research.get("case_count", 0),
                    "detail_verified_count": yuandian_case_research.get("verified_count", 0),
                    "query_plan": yuandian_case_research.get("query_plan") or {},
                },
            )
        except YuandianMCPError as exc:
            if scope.route.selected_mcp_sources == {"yuandian_case"}:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            yuandian_case_error = str(exc)

    # ── 北大法宝 MCP：语义与关键词双路检索案例 ─────────────────
    pkulaw_case_context = ""
    pkulaw_case_error = ""
    should_search_pkulaw_cases = use_pkulaw_case_mcp or (
        scope.route.mcp_auto_allowed and "pkulaw_case" in scope.route.allowed_mcp_sources
        and uses_case_mcp and not scope.scoped_ids and not scope.is_casual
        and scope.classification["case_intent"]
        and not (scope.is_meta and not any(marker in scope.route.question for marker in ("案例", "裁判", "判决", "判例", "争点")))
    )
    if should_search_pkulaw_cases:
        try:
            pkulaw_case_research = await search_pkulaw_mcp_cases(scope.route.question, top_k=10)
            pkulaw_case_text = pkulaw_case_research["result"]
            pkulaw_case_context = (
                "\n\n" + "=" * 60 + "\n【北大法宝·案例库 MCP 检索结果】\n"
                "以下数据来自北大法宝 MCP 的实际返回。只能引用其中展示的案名、案号、法院、事实、裁判观点和链接；"
                "未返回的字段不得补写。\n" + pkulaw_case_text
                + "\n" + "=" * 60 + "\n\n"
            ) if pkulaw_case_text.strip() else ""
            research_trace.extend([
                "北大法宝案例库：并行执行语义检索与关键词检索",
                "北大法宝案例库：按案号/案名去重并保留实际返回字段",
            ])
            _ask_progress_event(
                scope.request_id, "pkulaw_cases",
                f"北大法宝案例检索完成，入选 {pkulaw_case_research.get('case_count', 0)} 件",
                data={"selected_count": pkulaw_case_research.get("case_count", 0)},
            )
        except PkuLawMCPError as exc:
            if scope.route.selected_mcp_sources == {"pkulaw_case"}:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            pkulaw_case_error = str(exc)

    yuandian_law_context = ""
    yuandian_law_error = ""
    should_search_yuandian_laws = use_yuandian_law_mcp or (
        scope.route.mcp_auto_allowed and "yuandian_law" in scope.route.allowed_mcp_sources
        and (not scope.scoped_ids or scoped_provision_lookup) and not scope.is_casual
        and (scope.classification["law_intent"] or scope.classification["case_intent"])
        and not (scope.is_meta and not any(marker in scope.route.question for marker in ("法律", "法规", "法条", "规定", "效力", "原文")))
    )
    if should_search_yuandian_laws:
        try:
            yuandian_law_text = await search_yuandian_mcp_laws(scope.route.question, top_k=6)
            research_trace.extend([
                "识别法规名称、条号、效力状态与检索关键词",
                "检索元典现行及尚未生效法律法规",
                "核验法规名称、条号和检索命中原文",
            ])
            yuandian_law_context = (
                "\n\n" + "=" * 60 + "\n【元典·法律法规 MCP 检索结果】\n"
                "以下数据来自元典法律法规 MCP 的实际返回。引用时应写明法规名称、条号和效力状态；"
                "不得使用模型记忆补写未展示的条文。\n" + yuandian_law_text
                + "\n" + "=" * 60 + "\n\n"
            ) if yuandian_law_text.strip() else ""
            _ask_progress_event(scope.request_id, "yuandian_law", "元典法律法规检索完成")
        except YuandianMCPError as exc:
            if scope.route.selected_mcp_sources == {"yuandian_law"}:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            yuandian_law_error = str(exc)

    # ── 北大法宝 MCP：现行法规语义/关键词及指定条文查询 ──────────
    pkulaw_law_context = ""
    pkulaw_law_error = ""
    should_search_pkulaw_laws = use_pkulaw_law_mcp or (
        scope.route.mcp_auto_allowed and "pkulaw_law" in scope.route.allowed_mcp_sources
        and (not scope.scoped_ids or scoped_provision_lookup) and not scope.is_casual
        and (scope.classification["law_intent"] or scope.classification["case_intent"])
        and not (scope.is_meta and not any(marker in scope.route.question for marker in ("法律", "法规", "法条", "规定", "效力", "原文")))
    )
    if should_search_pkulaw_laws:
        try:
            pkulaw_law_research = await search_pkulaw_mcp_laws(scope.route.question, top_k=8)
            pkulaw_law_text = pkulaw_law_research["result"]
            pkulaw_law_context = (
                "\n\n" + "=" * 60 + "\n【北大法宝·法律法规 MCP 检索结果】\n"
                "以下数据来自北大法宝 MCP 的实际返回。引用时应写明法规名称、条文内容、时效状态和链接；"
                "未返回的条文或效力信息不得补写。\n" + pkulaw_law_text
                + "\n" + "=" * 60 + "\n\n"
            ) if pkulaw_law_text.strip() else ""
            research_trace.extend([
                "北大法宝法律法规库：执行现行有效法规语义检索与关键词检索",
                "北大法宝法律法规库：核对实际返回的法规字段与时效状态",
            ])
            _ask_progress_event(
                scope.request_id, "pkulaw_law", "北大法宝法律法规检索完成",
                data={"selected_count": pkulaw_law_research.get("law_count", 0)},
            )
        except PkuLawMCPError as exc:
            if scope.route.selected_mcp_sources == {"pkulaw_law"}:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            pkulaw_law_error = str(exc)


    evidence.national_law_sources = national_law_sources
    evidence.uses_case_mcp = uses_case_mcp
    evidence.uses_public_cases = uses_public_cases
    evidence.gongbao_exact_hit = gongbao_exact_hit
    evidence.record("aluris", case_library_context, case_library_error)
    evidence.record("national_law", national_law_context, national_law_error)
    evidence.record("yuandian_case", yuandian_case_context, yuandian_case_error)
    evidence.record("yuandian_law", yuandian_law_context, yuandian_law_error)
    evidence.record("pkulaw_case", pkulaw_case_context, pkulaw_case_error)
    evidence.record("pkulaw_law", pkulaw_law_context, pkulaw_law_error)


async def national_law_context(question: str, limit: int = 6, *, load_document, search_national_laws, get_national_law_hits) -> tuple[str, list]:
    """检索国家库并返回可直接放入问答提示词的逐字法条。"""
    target = national_law_qa.parse_lookup(question)
    if target:
        text, official, _, verified = await national_law_qa.lookup(target, load_document)
        if not verified:
            return "", []
        return "\n\n【国家法律法规数据库 MCP 核验结果】\n" + text + "\n\n", official
    exact = True
    search = await search_national_laws(
        question, search_scope="fulltext", exact=True, statuses=[3, 4], limit=limit,
    )
    rows = search.get("results") or []
    if not rows:
        exact = False
        search = await search_national_laws(
            question, search_scope="fulltext", exact=False, statuses=[3, 4], limit=limit,
        )
        rows = search.get("results") or []
    if not rows:
        return "", []
    hit_results = await asyncio.gather(
        *(get_national_law_hits(row["bbbs"], question, exact=exact) for row in rows),
        return_exceptions=True,
    )
    blocks, sources, remaining = [], [], 16000
    for row, hits in zip(rows, hit_results):
        if isinstance(hits, Exception) or not hits:
            continue
        quoted = "\n".join(f"- {text}" for text in hits[:12])
        block = (
            f"《{row['title']}》｜{row['status_label']}｜{row['category']}｜{row['issuer']}\n"
            f"公布日期：{row['published_at'] or '未提供'}；施行日期：{row['effective_at'] or '未提供'}\n"
            f"官方原文：{row['source_url']}\n命中法条：\n{quoted}"
        )
        if len(block) > remaining:
            block = block[:remaining]
        if not block:
            break
        blocks.append(block)
        sources.append({
            "name": "国家法律法规数据库", "title": row["title"], "url": row["source_url"],
            "status": row["status_label"], "bbbs": row["bbbs"],
        })
        remaining -= len(block)
        if remaining <= 500:
            break
    if not blocks:
        if all(isinstance(hit, NationalLawError) for hit in hit_results):
            raise hit_results[0]
        return "", []
    context = (
        "\n\n" + "=" * 60 + "\n【国家法律法规数据库 MCP 检索结果】\n"
        "以下均为国家库返回的有效或尚未生效法规命中原文。引用时必须写明法规全称、条号、效力状态和官方链接；"
        "不得补写未展示的条文。\n\n" + "\n\n".join(blocks) + "\n" + "=" * 60 + "\n\n"
    )
    return context, sources

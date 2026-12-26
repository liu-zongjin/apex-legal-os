"""Build the final prompt and audit the answer against the evidence the model received."""

from __future__ import annotations

import json
import re
from typing import Any, Dict

from fastapi import HTTPException

from . import ask_intent, ask_single_source
from .ai_config import ALURIS_MCP_URL, FINCHINA_MCP_URL
from .ai_artifacts import INSTRUCTION as AI_ARTIFACT_INSTRUCTION
from .aluris_mcp import GONGBAO_BASE_URL
from .ask_citations import parse_cited_sources as _parse_cited_sources, visible_article_text
from .ask_evidence import ExternalEvidence, LocalEvidence, ResearchScope
from .ask_progress_routes import _ask_progress_event
from .ask_prompt import build_research_prompt
from .ask_routing import AUTO_MCP_SOURCE_CATALOG as _AUTO_MCP_SOURCE_CATALOG
from .pkulaw_mcp import server_config as pkulaw_mcp_server_config
from .qcc_mcp import source_status as qcc_mcp_source_status
from .yuandian_mcp import server_config as yuandian_mcp_server_config


_CASE_NUMBER_RE = re.compile(r"[（(]\d{4}[）)][^\s，。；：:、\]）)]{2,35}?号")


def _audit_external_case_citations(answer: str, evidence_context: str) -> Dict[str, Any]:
    """检查回答中每个案号是否确实存在于本次外部案例证据包。"""
    normalise = lambda value: re.sub(r"\s+", "", str(value or "")).replace("(", "（").replace(")", "）")
    allowed_text = normalise(evidence_context)
    cited = list(dict.fromkeys(normalise(item) for item in _CASE_NUMBER_RE.findall(str(answer or ""))))
    unsupported = [item for item in cited if item not in allowed_text]
    return {
        "cited_case_numbers": cited,
        "unsupported_case_numbers": unsupported,
        "passed": not unsupported,
    }


def _case_search_report_instruction(enabled: bool) -> str:
    if not enabled:
        return ""
    return """

【案例检索报告模式】
用户已主动开启“案例检索”。即使问题中没有“检索案例”等字样，也必须把它作为案例研究任务处理，并输出标题为“案例检索报告”的完整报告，不得退化为一般法律咨询答复。
报告依次包括：一、检索问题与事实指纹；二、检索范围、检索式、否定记录和核验方法；三、结论摘要；四、现行法律依据；五、高度相似案例（标明其中的权威案例）；六、辅助及反向案例；七、类案对比与适用分析；八、程序结论与实体成立条件；九、检索局限及原文核验提示。
“高度相似案例”中应分别标明权威案例与直接相关普通案例；“辅助及反向案例”中应明确列出限制性或相反案例。
先按事实结构相似度分组，再在同一相似度组内按权威层级排序。不得仅因法院层级较高而把事实方向相反或只涉及相邻争点的案例列为高度相似案例。
用户指定了法院层级（如中级人民法院）、地域（如广东省）、审判程序等筛选条件时，必须在“检索范围”中复述并严格执行：完全符合筛选条件且事实同型的案例作为首要依据；事实同型但层级或地域不符合筛选条件的案例单独成组、明确标注“不符合筛选条件”，不得与符合筛选条件的案例混排，也不得用其替代符合条件案例作为主要结论；检索结果未命中任何符合筛选条件的案例时必须明示“本次检索未命中符合筛选条件的案例”，再以同型案例和不符层级案例分层说明实务口径。
涉及前诉、后诉、先后履行、权利转让等时序时，必须用表格展示“前序事件→后序事件”，明确方向一致、方向相反或无法判断；方向相反的案例只能列入“反向案例”。
高度相似及主要案例统一使用表格，至少包含：相关度、案号/法院/日期/程序、事实方向、关键事实与法院实际裁判规则、裁判结果、适用边界、全文核验状态。每件案例的法院观点必须来自“本院认为”或可识别的裁判要旨，不得把当事人主张写成法院观点。
“不构成重复起诉”等程序结论与诉讼请求能否获得实体支持必须分别回答；不得用程序结论推导实体请求必然成立。可能重复受偿的，应区分其属于重复起诉、判项限制还是执行扣减问题。
只有事实结构和核心争点均可比、但裁判结论相反的案例，才能作为裁判分歧依据。存在明确撤诉、放弃权利、同一被告、不同保证方式等特殊事实的案例，应列为适用边界，不得与同构案例简单计数对比。
每件入选案例都必须说明来源类型、案号、法院、裁判日期、关键事实、裁判结果、支持的命题及适用边界；字段缺失必须明示。没有检索到某一类案例时应写明“本次检索未命中”，不得用弱相关案例凑数，也不得把“建议以后调整检索词”作为未完成本轮必要检索的替代。
"""


def _external_sources(external: ExternalEvidence) -> list[dict]:
    sources = []
    if external.contexts['aluris'] and external.uses_case_mcp:
        sources.append({
            'name': '法随·案例库 MCP',
            'title': '法随·案例库 MCP',
            'url': ALURIS_MCP_URL,
        })
    if external.contexts['aluris'] and external.uses_public_cases:
        sources.append({
            'name': '公开互联网案例',
            'title': '网络公开裁判文书案例数据库',
            'url': 'https://zh.wikisource.org/',
        })
    if external.gongbao_exact_hit:
        sources.append({
            'name': '最高人民法院公报官网',
            'title': '最高人民法院公报官网精确校验',
            'url': GONGBAO_BASE_URL,
        })
    sources.extend(external.national_law_sources)
    if external.contexts['yuandian_case']:
        sources.append({
            'name': '元典·案例库 MCP',
            'title': '元典·案例库 MCP',
            'url': yuandian_mcp_server_config('case')[0],
        })
    if external.contexts['yuandian_law']:
        sources.append({
            'name': '元典·法律法规 MCP',
            'title': '元典·法律法规 MCP',
            'url': yuandian_mcp_server_config('law')[0],
        })
    if external.contexts['pkulaw_case']:
        sources.append({
            'name': '北大法宝·案例库 MCP',
            'title': '北大法宝·案例库 MCP',
            'url': pkulaw_mcp_server_config('case_semantic')[0],
        })
    if external.contexts['pkulaw_law']:
        sources.append({
            'name': '北大法宝·法律法规 MCP',
            'title': '北大法宝·法律法规 MCP',
            'url': pkulaw_mcp_server_config('law_search')[0],
        })
    if external.contexts['qcc_company']:
        sources.append({
            'name': '企查查·企业信息 MCP',
            'title': '企查查·企业信息 MCP',
            'url': qcc_mcp_source_status('company')['url'],
        })
    if external.contexts['qcc_history'] and (not external.qcc_history_dependency):
        sources.append({
            'name': '企查查·历史信息 MCP',
            'title': '企查查·历史信息 MCP',
            'url': qcc_mcp_source_status('history')['url'],
        })
    if external.contexts['qcc_executive'] and (not external.qcc_executive_dependency):
        sources.append({
            'name': '企查查·董监高画像 MCP',
            'title': '企查查·董监高画像 MCP',
            'url': qcc_mcp_source_status('executive')['url'],
        })
    if external.contexts['qcc_risk']:
        sources.append({
            'name': '企查查·司法风险 MCP',
            'title': '企查查·司法风险 MCP',
            'url': qcc_mcp_source_status('risk')['url'],
        })
    if external.contexts['qcc_case']:
        sources.append({
            'name': '企查查·司法案例 MCP',
            'title': '企查查·司法案例 MCP',
            'url': qcc_mcp_source_status('case')['url'],
        })
    if external.contexts['qcc_law']:
        sources.append({
            'name': '企查查·法律法规 MCP',
            'title': '企查查·法律法规 MCP',
            'url': qcc_mcp_source_status('regulation')['url'],
        })
    if external.contexts['finchina']:
        sources.append({
            'name': '万得财汇 MCP',
            'title': '万得财汇 MCP',
            'url': FINCHINA_MCP_URL,
        })
    if external.contexts['quark_drive']:
        sources.append({
            'name': '夸克网盘 MCP',
            'title': ask_single_source.drive_scope_label(external.quark_drive_result),
            'url': 'https://pan.quark.cn',
        })
    if external.contexts['qq_mail']:
        sources.append({
            'name': 'QQ邮箱 MCP',
            'title': 'QQ 邮箱（IMAP）',
            'url': 'https://mail.qq.com',
        })
    if external.contexts['qq_exmail']:
        sources.append({
            'name': '腾讯企业邮箱 MCP',
            'title': '腾讯企业邮箱（IMAP）',
            'url': 'https://exmail.qq.com',
        })
    if external.contexts['netease_exmail']:
        sources.append({
            'name': '网易企业邮箱 MCP',
            'title': '网易企业邮箱（IMAP）',
            'url': 'https://mail.qiye.163.com/static/sirius-web/?version=1789102496212/#mailbox',
        })
    return sources


async def generate_answer(
    scope: ResearchScope, local: LocalEvidence, external: ExternalEvidence, source_coverage: list,
    *, skill_instruction, fallback_model, call_answer, finalize_citations, error_message,
) -> dict:
    system_prompt, user_message = build_research_prompt(
        scope.route.question,
        source_mode=scope.route.source_mode,
        mcp_only=scope.mcp_only,
        allowed_mcp_sources=scope.route.allowed_mcp_sources,
        routed_mcp_sources=scope.effective_mcp_sources,
        mcp_contexts=external.contexts,
        workbuddy_context=local.mcp_extra_context,
        kb_overview_text=local.kb_overview_text,
        article_context_text=local.article_context_text,
        knowledge_context_text=local.knowledge_context_text,
        is_meta=scope.is_meta,
        is_casual=scope.is_casual,
        is_integrate=scope.classification["is_integrate"],
        skill_instruction=skill_instruction + "\n\n" + AI_ARTIFACT_INSTRUCTION,
        case_report_instruction=_case_search_report_instruction(scope.forced_case_search),
        additional_instruction=scope.strategy["config"]["generation"].get("additional_instruction", ""),
    )

    # 调用 AI API。
    ai_max_tokens = (
        scope.strategy["config"]["generation"]["integrate_max_tokens"]
        if scope.classification["is_integrate"] else scope.strategy["config"]["generation"]["ordinary_max_tokens"]
    )
    # WorkBuddy 增强模式：实际调用 MiniMax，workbuddy 仅是前端标识符
    _actual_model = fallback_model() if scope.model == "workbuddy" else scope.model
    try:
        from . import ai_input
        user_message += "\n\n用户原始问题（最终回答以此为准；检索补全仅供参考）：\n" + scope.original_question + "\n请逐项回应原问题，保留主体、时间和限制；仅依据实际提供的资料，资料不足、查询失败或对象不明确时明确说明，不得把未查到写成不存在。"
        if scope.route.intent_plan['status'] == 'ready':
            user_message += "\n\n【任务理解辅助，非用户原话的替代；遗漏或冲突以原话为准】\n" + json.dumps(scope.route.intent_plan, ensure_ascii=False)
        if local.coverage_notes:
            user_message += "\n" + "\n".join(local.coverage_notes)
        if source_coverage:
            user_message += ("\n\n本次来源查询状态（未返回或失败不代表记录不存在）：\n" +
                             "\n".join(_AUTO_MCP_SOURCE_CATALOG.get(item["source"], item["source"]).split("：", 1)[0] + "：" + item["status"] for item in source_coverage))
        ai_input.register(scope.route.question, [*external.contexts.items(),
            ('local_articles', local.article_context_text), ('approved_knowledge', local.knowledge_context_text),
            ('kb_catalog', local.kb_overview_text), ('workbuddy', local.mcp_extra_context)])
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ]
        _ask_progress_event(
            scope.request_id,
            "model_input",
            "已组装证据包并提交给所选大模型",
            data={
                "model": _actual_model,
                "question_chars": len(scope.route.question),
                "local_context_chars": len(local.article_context_text) + len(local.knowledge_context_text),
                "case_context_chars": (
                    len(external.contexts["aluris"]) + len(external.contexts["yuandian_case"])
                    + len(external.contexts["pkulaw_case"]) + len(external.contexts["qcc_case"])
                ),
                "law_context_chars": len(external.contexts["national_law"]) + len(external.contexts["yuandian_law"]) + len(external.contexts["pkulaw_law"]),
                "system_instruction_chars": len(system_prompt),
            },
        )
        answer, reasoning, actual_model = await call_answer(
            _actual_model,
            messages,
            temperature=(scope.strategy["config"]["generation"]["legal_temperature"] if (scope.classification["case_intent"] or scope.classification["law_intent"]) else scope.strategy["config"]["generation"]["ordinary_temperature"]),
            max_tokens=ai_max_tokens,
            continuation_tokens=2500,
            max_continuations=1,
        )
        if actual_model != _actual_model:
            _ask_progress_event(
                scope.request_id,
                "model_fallback",
                "所选模型未及时完成，已由备用模型继续生成",
                data={"requested_model": _actual_model, "actual_model": actual_model},
            )

        citation_audit = {"passed": True, "cited_case_numbers": [], "unsupported_case_numbers": []}
        # 一致性校验必须覆盖本次允许引用的全部案例证据源。此前遗漏了
        # qcc_case_context，导致模型引用企查查真实返回的案号时被误判为
        # “证据包中不存在”，即使重写仍可能再次失败并丢弃整份报告。
        selected_sections = (ai_input.SCOPE.get() or {}).get('seen_sections', {})
        external_case_evidence = ''.join(''.join(selected_sections[name]) if name in selected_sections else external.contexts[name]
                                         for name in ('aluris', 'yuandian_case', 'pkulaw_case', 'qcc_case'))
        if scope.mcp_only and external_case_evidence:
            citation_audit = _audit_external_case_citations(answer, external_case_evidence)
            if not citation_audit["passed"]:
                unsupported = "、".join(citation_audit["unsupported_case_numbers"])
                repair_messages = messages + [
                    {"role": "assistant", "content": answer},
                    {
                        "role": "user",
                        "content": (
                            f"引用一致性检查发现下列案号不在本次证据包中：{unsupported}。"
                            "请从头重写一份可独立阅读的完整答案，删除这些案号及其相关陈述；"
                            "只能保留系统消息实际提供的案例字段，不得补写。控制在5000个汉字以内。"
                        ),
                    },
                ]
                answer, _, actual_model = await call_answer(
                    actual_model, repair_messages, temperature=0.08,
                    max_tokens=6500, continuation_tokens=2500, max_continuations=0,
                )
                citation_audit = _audit_external_case_citations(answer, external_case_evidence)
                if not citation_audit["passed"]:
                    raise HTTPException(
                        status_code=502,
                        detail="案例引用一致性检查未通过，请重新生成。",
                    )

        # 判断是否为推理模型
        REASONING_MODELS = {
            "deepseek-reasoner",
            "deepseek-ai/DeepSeek-R1",
            "doubao:Doubao-Seed-2.0-pro"
        }
        is_reasoning_model = actual_model in REASONING_MODELS

        # ── 解析 AI 输出中的 [REF:...] 引用标记（宽容解析）──
        citation_warnings = local.coverage_notes + list(external.quark_drive_result.get("notices") or [])
        if scope.mcp_only:
            # MCP-only 回答不进入本地文章引用解析，避免意外关联任何本地资料。
            clean_answer, _ = _parse_cited_sources(answer, {})
            cited_sources = []
        else:
            clean_answer, cited_sources = finalize_citations(
                answer,
                scope.route.question,
                {s["id"]: s["title"] for s in local.sources},
                allowed_article_ids=scope.scoped_ids or None,
                visible=visible_article_text(ai_input.SCOPE.get(), articles=local.sources, parts=local.context_parts,
                                             approved=local.knowledge_context_citations),
                warnings=citation_warnings,
                require_citations=(scope.local_only or bool(scope.scoped_ids)) and not scope.is_meta and not scope.is_casual,
            )
            ask_intent.check_collection_citations(
                scope.original_question, 'knowledge', (s['id'] for s in local.sources),
                (s['id'] for s in cited_sources), citation_warnings)
        # 补充 source 字段（从已检索到的 sources 中提取）
        for cs in cited_sources:
            src_info = next((s for s in local.sources if s["id"] == cs["id"]), None)
            cs["source"] = src_info["source"] if src_info else ""

        _ask_progress_event(
            scope.request_id,
            "validation",
            "回答生成完毕，已完成本地引用解析与输出完整性检查",
            data={
                "verified_local_citation_count": len(cited_sources),
                "external_case_citation_count": len(citation_audit["cited_case_numbers"]),
                "external_case_citation_audit_passed": citation_audit["passed"],
            },
        )

        # WorkBuddy 增强模式：model_used 显示为 "workbuddy"
        if scope.model == "workbuddy":
            actual_model = "workbuddy"

        response_payload = {
            "answer": clean_answer,
            # reasoning_content 是模型内部推理草稿，不应进入界面、历史或导出。
            # 可审计流程由 research_trace 单独提供。
            "reasoning": None,
            "is_reasoning_model": is_reasoning_model,
            "sources": local.sources,
            "cited_sources": cited_sources if cited_sources else None,
            "articles_found": len(local.relevant_articles),
            "approved_knowledge_used": len(local.knowledge_context_citations),
            **external.status_fields(),
            "quark_drive_scope_folders": int(external.quark_drive_result.get("scope_folders") or 0),
            "quark_drive_scope_files": int(external.quark_drive_result.get("scope_files") or 0),
            "quark_drive_scope_names": external.quark_drive_result.get("scope_names") or [],
            "research_trace": local.research_trace or None,
            "external_sources": _external_sources(external),
            "source_mode": scope.route.source_mode,
            "case_search_enabled": scope.forced_case_search,
            "model_used": actual_model,
            "citation_audit": citation_audit,
            "source_coverage": source_coverage,
            "task_understanding": scope.route.intent_plan,
            "warnings": citation_warnings + [_AUTO_MCP_SOURCE_CATALOG.get(item["source"], item["source"]).split("：", 1)[0] + "：" + item["status"] + "；不能据此认定相关记录不存在"
                         for item in source_coverage if item["status"] != "返回资料"],
            "strategy_version_id": scope.strategy["id"],
            "strategy_version": scope.strategy["version_label"],
            "strategy_decision": scope.classification,
        }
        _ask_progress_event(scope.request_id, "complete", "问答完成", status="complete")
        return response_payload

    except HTTPException as e:
        detail = str(e.detail or "").strip() or "问答服务发生未提供详情的异常"
        _ask_progress_event(scope.request_id, "error", detail[:180], status="error")
        raise
    except Exception as e:
        detail = error_message(e)
        _ask_progress_event(scope.request_id, "error", f"问答失败：{detail[:180]}", status="error")
        raise HTTPException(status_code=500, detail=f"问答失败：{detail}")

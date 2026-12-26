"""Source-mode validation and retrieval routing for knowledge-base questions."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass

from fastapi import HTTPException

from . import ai_input


AUTO_MCP_SOURCE_CATALOG = {
    "aluris": "法随权威案例库：指导案例、公报案例、典型案例及法答网案例",
    "national_law": "国家法律法规数据库：现行或待生效法规原文、效力状态",
    "yuandian_case": "元典案例库：普通裁判文书、权威案例、案例详情",
    "yuandian_law": "元典法律法规：法规、法条的语义/关键词检索及详情",
    "pkulaw_case": "北大法宝案例库：案例语义检索、关键词检索、裁判内容",
    "pkulaw_law": "北大法宝法律法规：法规与指定条文的精确查询",
    "qcc_company": "企查查企业信息：工商、开票/发票资料、税号、开户行、联系方式、股东、实控人、年报、财务、分支机构等",
    "qcc_history": "企查查历史信息：历史工商变更、历史风险记录、历史任职与投资",
    "qcc_executive": "企查查董监高画像：现任/历史任职、对外任职、持股与个人关联信息",
    "qcc_risk": "企查查司法风险：涉诉、失信、被执行、限高、处罚、欠税、抵押质押、破产等企业风险",
    "qcc_case": "企查查司法案例：普通及权威裁判案例、案例溯源",
    "qcc_law": "企查查法律法规：法规法条检索及引用溯源",
    "finchina": "万得财汇企业数据：企业画像、财务、股权、司法、处罚、信用评级、担保及经营情报",
    "qq_mail": "QQ邮箱：查收邮件、读取邮件内容、收集发票账单等邮件附件",
    "qq_exmail": "腾讯企业邮箱：查收企业邮件、读取邮件内容、收集发票账单等邮件附件",
    "netease_exmail": "网易企业邮箱：查收企业邮件、读取邮件内容、收集发票账单等邮件附件",
}

_AUTO_ENTERPRISE_INFO_MARKERS = (
    "发票", "开票", "税号", "纳税人识别号", "开户行", "工商信息",
    "工商登记", "登记信息", "注册资本", "法定代表人", "股东", "实控人", "联系方式", "企业年报",
)
ENTERPRISE_HISTORY_MARKERS = (
    "历史工商", "历史登记", "历史信息", "历史变更", "变更记录", "工商沿革",
    "历史沿革", "曾用名", "更名前", "变更情况",
)
ENTERPRISE_PEOPLE_MARKERS = (
    "交叉任职", "交叉任用", "共同任职", "共同人员", "重合人员", "主要人员",
    "董监高", "高管", "董事", "监事", "经理", "历史任职", "任职情况",
)
ENTERPRISE_RISK_MARKERS = (
    "失信", "被执行", "限高", "欠税", "司法风险", "经营异常",
)


def mandatory_auto_mcp_sources(question: str, mandatory: dict | None = None) -> list[str]:
    """对具有唯一数据归属的高确定性问题提供不可漏掉的路由护栏。"""
    text = str(question or "")
    result = []
    policy = mandatory or {"company_info": ["qcc_company"], "company_risk": ["qcc_risk"]}
    if any(marker in text for marker in _AUTO_ENTERPRISE_INFO_MARKERS):
        result.extend(policy.get("company_info") or [])
    if any(marker in text for marker in ENTERPRISE_HISTORY_MARKERS):
        result.extend(policy.get("company_history") or [])
    if any(marker in text for marker in ENTERPRISE_PEOPLE_MARKERS):
        result.extend(policy.get("company_people") or [])
    if any(marker in text for marker in ENTERPRISE_RISK_MARKERS):
        result.extend(policy.get("company_risk") or [])
    return result


def auto_mcp_allowed(source_mode: str, mcp_only: bool) -> bool:
    """用户显式限定数据源时不得自动补检 MCP。

    「仅本地知识库」与「仅用公开互联网案例」都是对数据来源的承诺：
    前者不得补检 MCP，后者不得补检任何案例 MCP，否则界面承诺与实际
    检索范围不一致。
    """
    return not mcp_only and source_mode not in ("local_only", "public_web_cases")


async def plan_auto_mcp_sources(
    question: str,
    allowed_sources: set | None = None,
    max_sources: int = 3,
    mandatory: dict | None = None,
    model: str | None = None,
    *,
    default_model: str,
    call_ai,
    extract_choice,
    parse_json,
) -> set:
    """按用户诉求从允许范围内选择实际需要调用的 MCP。"""
    allowed = AUTO_MCP_SOURCE_CATALOG.keys() if allowed_sources is None else allowed_sources
    catalog = {
        source: description for source, description in AUTO_MCP_SOURCE_CATALOG.items()
        if source in allowed
    }
    if not catalog:
        return set()
    schema = {"task": "research", "sources": [], "reason": ""}
    messages = [
        {
            "role": "system",
            "content": (
                "你是法律操作系统的MCP来源路由器。必须先判断用户问题是否需要结构化外部数据。"
                "只选择能直接提供所需事实或原文的来源，最多3个；不要因来源可用就全部选择。"
                "企业的发票/开票资料、税号、开户行、工商、联系方式等问题必须选择qcc_company；"
                "企业历史工商、历史登记、历史变更或沿革问题必须选择qcc_history；"
                "企业主要人员、董监高、任职或交叉任职问题必须选择qcc_executive；"
                "企业司法信用风险优先qcc_risk；纯本地文章总结或闲聊返回空数组。"
                "同时按当前任务目的而非个别关键词判断task："
                "answer=普通交流、创作、改写、翻译、解释概念或只需处理用户已给文本；"
                "research=需要本地资料、真实案例、准确法条或企业事实；"
                "web=需要当前公开网络信息且上述专用数据源不适用。"
                "题材涉及法律不等于必须检索，例如创作或润色法律主题文本仍可为answer。"
                "最新价格/天气/新闻不能按已有知识回答。不要因历史曾检索就忽略当前已换任务。"
                "只输出合法JSON，不要解释。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"用户原话：{question}\n"
                f"用户允许使用的来源：{json.dumps(catalog, ensure_ascii=False)}\n"
                f"按此结构返回：{json.dumps(schema, ensure_ascii=False)}"
            ),
        },
    ]
    try:
        raw_result, _ = await asyncio.wait_for(
            call_ai(
                model or default_model, messages, temperature=0.0, max_tokens=300
            ),
            timeout=10.0,
        )
        raw_answer, _reasoning, _finish_reason = extract_choice(raw_result)
        plan = parse_json(raw_answer)
        if isinstance(plan, dict) and ai_input.SCOPE.get() is not None:
            ai_input.SCOPE.get()['task'] = plan.get('task') if plan.get('task') in {'answer', 'research', 'web'} else 'research'
        proposed = plan.get("sources") if isinstance(plan, dict) else []
        if isinstance(plan, dict) and plan.get('task') == 'answer' and proposed == []:
            return set()
        if isinstance(proposed, list):
            selected = [
                str(source).strip() for source in proposed
                if str(source).strip() in catalog
            ]
            prioritized = [
                source for source in mandatory_auto_mcp_sources(question, mandatory)
                if source in catalog
            ] + selected
            return set(list(dict.fromkeys(prioritized))[:max(1, min(int(max_sources), 5))])
    except Exception:
        pass

    # AI 路由暂不可用时，对高确定性的企业专项问题保底；这不是主路由。
    return {
        source for source in mandatory_auto_mcp_sources(question, mandatory)
        if source in catalog
    }


def explicit_external_lookup(question: str) -> bool:
    """Protect clear lookup requests from an erroneous direct-answer route."""
    text = (question or '').strip()
    if re.search(r'润色|改写|翻译|写一段|写个|起草', text):
        return False
    return bool(re.search(r'(?:查询|查找|检索|核查|核实|调查|搜索|查一下|查一查).{0,60}(?:公司|企业|工商|股东|任职|司法|风险|案例|法条|法规|法律数据库)', text))


_LEGACY_SOURCE_MODES = {
    "aluris_only": {"aluris"},
    "national_law_only": {"national_law"},
    "mcp_both": {"aluris", "national_law"},
}


def _selected_sources(source_mode: str, allowed: set[str]) -> tuple[str, set[str]]:
    if source_mode in {"hybrid", "local_only", "public_web_cases"}:
        return source_mode, set()
    if source_mode not in _LEGACY_SOURCE_MODES and not source_mode.startswith("mcp:"):
        return "hybrid", set()

    # An invalid explicit source selection must never switch into hybrid mode.
    requested = _LEGACY_SOURCE_MODES.get(source_mode)
    if requested is None:
        requested = {source.strip() for source in source_mode[4:].split(",") if source.strip()}
    invalid = requested - allowed
    if not requested or invalid:
        detail = "、".join(sorted(invalid)) or "空选择"
        raise HTTPException(status_code=400, detail=f"MCP 来源参数无效：{detail}")
    return source_mode, set(requested)


@dataclass(frozen=True)
class AskSourceRoute:
    source_mode: str
    question: str
    intent_plan: dict
    allowed_mcp_sources: set[str]
    selected_mcp_sources: set[str]
    auto_mcp_sources: set[str]
    automatic_case_sources: list[str]
    mcp_auto_allowed: bool
    direct_task_kind: str | None


async def route_ask_sources(
    question: str,
    *,
    source_mode: str,
    model: str,
    history: list,
    has_article_scope: bool,
    case_search: bool,
    routing: dict,
    quark_enabled: bool,
    default_case_sources,
    needs_intent_plan,
    plan_intent,
    resolve_follow_up,
    plan_auto_mcp,
    progress,
    exact_law_lookup=False,
    prepared_plan=None,
) -> AskSourceRoute:
    """Resolve the retrieval question and the providers allowed to answer it."""
    allowed = set(routing["allowed_sources"])
    if not quark_enabled:
        allowed.discard("quark_drive")
    source_mode, selected = _selected_sources(source_mode, allowed)
    if selected == {"quark_drive"} or (selected == {"national_law"} and exact_law_lookup):
        # Both direct adapters use the original request. An unrelated earlier
        # turn must not change the requested title, article or drive material.
        return AskSourceRoute(
            source_mode=source_mode, question=question, intent_plan={"status": "skipped"},
            allowed_mcp_sources=allowed, selected_mcp_sources=selected, auto_mcp_sources=set(),
            automatic_case_sources=[], mcp_auto_allowed=False, direct_task_kind=None,
        )
    auto_allowed = auto_mcp_allowed(source_mode, bool(selected))
    automatic_case_sources = default_case_sources() if auto_allowed else []
    auto_candidates = allowed & AUTO_MCP_SOURCE_CATALOG.keys()
    if auto_allowed and "aluris" not in automatic_case_sources:
        auto_candidates -= {"aluris", "yuandian_case", "pkulaw_case", "qcc_case"}
    if selected:
        permitted_for_plan = selected
    elif has_article_scope or source_mode in {"local_only", "public_web_cases"}:
        permitted_for_plan = set()
    else:
        permitted_for_plan = auto_candidates

    if prepared_plan is None and needs_intent_plan(question):
        progress("intent_start", "正在分析用户原话和当前任务范围")
    intent_plan = prepared_plan or await plan_intent(question, history, model, permitted_for_plan)
    if prepared_plan is None and intent_plan["status"] != "skipped":
        progress(
            "intent_plan",
            "已提取原话中的任务要点，继续核对资料范围" if intent_plan["status"] == "ready"
            else "任务分析暂不可用，将保留原话继续处理",
            data={"tasks": intent_plan.get("tasks", []), "uncertainties": intent_plan.get("uncertainties", [])},
        )
    retrieval_question = await resolve_follow_up(question, history)
    if retrieval_question != question:
        progress("follow_up_context", "已结合本对话上文补全本次续问的检索对象")

    automatic_sources = set()
    direct_task_kind = None
    if source_mode == "hybrid" and not has_article_scope:
        if intent_plan.get("task_kind") in {"answer", "research", "web"}:
            task_kind = intent_plan["task_kind"]
            if task_kind == "answer" and explicit_external_lookup(question):
                task_kind = "research"
            proposed = [source for source in intent_plan.get("sources", []) if source in auto_candidates]
            mandatory = [] if task_kind == "answer" and not proposed else [
                source for source in mandatory_auto_mcp_sources(retrieval_question, routing["mandatory"])
                if source in auto_candidates
            ]
            maximum = max(1, min(int(routing["max_auto_sources"]), 5))
            automatic_sources = set(list(dict.fromkeys(mandatory + proposed))[:maximum])
            if (scope := ai_input.SCOPE.get()) is not None:
                scope["task"] = task_kind
        else:
            automatic_sources = await plan_auto_mcp(
                retrieval_question, allowed_sources=auto_candidates,
                max_sources=routing["max_auto_sources"], mandatory=routing["mandatory"], model=model,
            )
            task_kind = (ai_input.SCOPE.get() or {}).get("task")
        if task_kind == "answer" and explicit_external_lookup(question):
            task_kind = "research"
            automatic_sources.update(
                source for source in mandatory_auto_mcp_sources(question, routing["mandatory"])
                if source in auto_candidates
            )
        if (not automatic_sources and not case_search and task_kind in {"answer", "web"}
                and not re.search(r"知识库|本地资料|本地文章", question)):
            direct_task_kind = task_kind
            progress(
                "task_route",
                "已按当前任务选择直接回答" if task_kind == "answer" else "已按当前任务选择公开网页检索",
            )

    if automatic_sources:
        labels = [AUTO_MCP_SOURCE_CATALOG[source].split("：", 1)[0] for source in sorted(automatic_sources)]
        progress(
            "auto_mcp_route", "AI 已识别问题所需的 MCP 来源：" + "、".join(labels),
            data={"auto_selected_sources": sorted(automatic_sources)},
        )
    elif len(selected) > 1:
        # All manually selected providers are queried, independent of model routing.
        progress(
            "selected_mcp_route", "将按用户勾选范围调用全部 MCP 来源",
            data={"allowed_sources": sorted(selected), "routed_sources": sorted(selected)},
        )
    return AskSourceRoute(
        source_mode=source_mode, question=retrieval_question, intent_plan=intent_plan,
        allowed_mcp_sources=allowed, selected_mcp_sources=selected, auto_mcp_sources=automatic_sources,
        automatic_case_sources=automatic_case_sources, mcp_auto_allowed=auto_allowed,
        direct_task_kind=direct_task_kind,
    )

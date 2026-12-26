"""Company research and the optional history and executive lookups."""

from __future__ import annotations

from fastapi import HTTPException

from .ask_routing import (
    ENTERPRISE_HISTORY_MARKERS as _AUTO_ENTERPRISE_HISTORY_MARKERS,
    ENTERPRISE_PEOPLE_MARKERS as _AUTO_ENTERPRISE_PEOPLE_MARKERS,
)
from .finchina_mcp import FinChinaError, search_company as search_finchina_company
from .qcc_mcp import (
    QccMCPError, company_response_covers_fields as qcc_company_response_covers_fields,
    extract_company_names as qcc_extract_company_names, search_cases as search_qcc_mcp_cases,
    search_executive as search_qcc_mcp_executive, search_history as search_qcc_mcp_history,
    search_company as search_qcc_mcp_company, search_laws as search_qcc_mcp_laws, search_risk as search_qcc_mcp_risk,
)
from .ask_progress_routes import _ask_progress_event
from .ask_evidence import ExternalEvidence, ResearchScope


async def collect_company(
    scope: ResearchScope, evidence: ExternalEvidence, research_trace: list, *, plan_query, query_text,
) -> None:
    effective_mcp_sources = scope.effective_mcp_sources
    use_qcc_company_mcp = "qcc_company" in effective_mcp_sources
    use_qcc_history_mcp = "qcc_history" in effective_mcp_sources
    use_qcc_executive_mcp = "qcc_executive" in effective_mcp_sources
    use_qcc_risk_mcp = "qcc_risk" in effective_mcp_sources
    use_qcc_case_mcp = "qcc_case" in effective_mcp_sources
    use_qcc_law_mcp = "qcc_law" in effective_mcp_sources
    use_finchina_mcp = "finchina" in effective_mcp_sources
    # ── 企业类 MCP 查询规划：先用轻量 AI 把口语问题转为实体 + 意图，再检索 ──
    enterprise_query_plan = {"company_name": "", "person_name": "", "intent": ""}
    enterprise_mcp_query = scope.route.question
    if use_qcc_company_mcp or use_qcc_risk_mcp or use_finchina_mcp:
        enterprise_query_plan = await plan_query(scope.route.question)
        enterprise_mcp_query = query_text(scope.route.question, enterprise_query_plan)
        if enterprise_query_plan.get("company_name"):
            plan_note = f"企业主体「{enterprise_query_plan['company_name']}」"
            if enterprise_query_plan.get("person_name"):
                plan_note += f"，关联人员「{enterprise_query_plan['person_name']}」"
            if enterprise_query_plan.get("intent") == "related_companies":
                plan_note += "，意图「查询人员关联企业」"
            research_trace.append("AI 已解析自然语言查询：" + plan_note)
            _ask_progress_event(scope.request_id, "enterprise_plan", "已识别企业主体、人员与查询意图")

    # ── 企查查 MCP：企业信息 / 司法风险 / 司法案例 / 法律法规，仅显式选择时调用 ──
    qcc_company_context = ""
    qcc_company_error = ""
    qcc_history_context = ""
    qcc_history_error = ""
    qcc_executive_context = ""
    qcc_executive_error = ""
    qcc_company_text = ""
    # 自动模式可在策略允许的范围补齐历史与董监高证据。
    # 手动模式各服务为独立选项，只调用用户勾选的服务。
    enterprise_has_history_request = bool(
        qcc_extract_company_names(scope.route.question)
        and any(marker in scope.route.question for marker in _AUTO_ENTERPRISE_HISTORY_MARKERS)
    )
    enterprise_has_people_request = bool(
        qcc_extract_company_names(scope.route.question)
        and any(marker in scope.route.question for marker in _AUTO_ENTERPRISE_PEOPLE_MARKERS)
    )
    if use_qcc_company_mcp:
        try:
            qcc_company_text = await search_qcc_mcp_company(enterprise_mcp_query)
            research_trace.extend([
                "企查查：识别企业主体（完整名称或统一社会信用代码）",
                "企查查：按用户诉求选择并调用对应的企业专项信息能力",
            ])
            qcc_company_context = (
                "\n\n" + "=" * 60 + "\n【企查查·企业信息 MCP 检索结果】\n"
                "以下数据来自企查查企业信息 MCP 按用户诉求调用的专项工具。只能引用实际返回的"
                "工商、开票、联系方式、年报、股权、财务等字段；未返回的字段不得补写，数值应保留原始精度。\n"
                + qcc_company_text
                + "\n" + "=" * 60 + "\n\n"
            ) if qcc_company_text.strip() else ""
            _ask_progress_event(scope.request_id, "qcc_company", "企查查企业信息核验完成")
        except QccMCPError as exc:
            if scope.route.selected_mcp_sources == {"qcc_company"}:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            qcc_company_error = str(exc)

    # 企业信息 Server 的专项调用已经按用户问题补齐变更记录和主要人员。
    # 只有缺少对应证据时才依赖历史/董监高 Server，避免在历史 Server 未授权、
    # 或董监高 Server 要求人员双锚时重复调用并制造“整体无结果”。
    qcc_company_has_history_evidence = qcc_company_response_covers_fields(
        qcc_company_text,
        ("变更记录", "高级管理人员备案", "负责人变更", "历史工商"),
    )
    qcc_company_has_people_evidence = qcc_company_response_covers_fields(
        qcc_company_text,
        ("主要人员", "关键人员", "董监高", "高级管理人员备案"),
    )
    qcc_history_dependency = (
        use_qcc_company_mcp
        and scope.route.mcp_auto_allowed
        and "qcc_history" in scope.route.allowed_mcp_sources
        and enterprise_has_history_request
        and not use_qcc_history_mcp
        and not qcc_company_has_history_evidence
    )
    qcc_executive_dependency = (
        use_qcc_company_mcp
        and scope.route.mcp_auto_allowed
        and "qcc_executive" in scope.route.allowed_mcp_sources
        and enterprise_has_people_request
        and not use_qcc_executive_mcp
        and not qcc_company_has_people_evidence
    )

    if use_qcc_history_mcp or qcc_history_dependency:
        try:
            qcc_history_text = await search_qcc_mcp_history(enterprise_mcp_query)
            research_trace.extend([
                "企查查历史信息：按全部企业主体查询历史工商变更与历史任职资料",
                "企查查历史信息：保留各企业分组结果，供后续交叉比对",
            ])
            qcc_history_context = (
                "\n\n" + "=" * 60 + "\n【企查查·历史信息 MCP 检索结果】\n"
                "以下数据来自企查查历史信息 MCP。必须按企业分组核对历史变更、历史任职和投资记录；"
                "未返回的历史字段不得推断，同名人员不得直接认定为同一人。\n"
                + qcc_history_text
                + "\n" + "=" * 60 + "\n\n"
            ) if qcc_history_text.strip() else ""
            _ask_progress_event(scope.request_id, "qcc_history", "企查查历史工商信息核验完成")
        except QccMCPError as exc:
            qcc_history_error = str(exc)

    if use_qcc_executive_mcp or qcc_executive_dependency:
        try:
            qcc_executive_text = await search_qcc_mcp_executive(
                enterprise_mcp_query,
                company_evidence=qcc_company_text,
            )
            research_trace.extend([
                "企查查董监高画像：按全部企业主体查询现任与历史任职",
                "企查查董监高画像：对人员姓名、职务和时间范围保留结构化证据",
            ])
            qcc_executive_context = (
                "\n\n" + "=" * 60 + "\n【企查查·董监高画像 MCP 检索结果】\n"
                "以下数据来自企查查董监高画像 MCP。交叉任职结论必须建立在两个企业均有实际返回、"
                "姓名与职务/时间能够对应的基础上；仅同名或缺失另一企业记录时不得下确定结论。\n"
                + qcc_executive_text
                + "\n" + "=" * 60 + "\n\n"
            ) if qcc_executive_text.strip() else ""
            _ask_progress_event(scope.request_id, "qcc_executive", "企查查董监高任职信息核验完成")
        except QccMCPError as exc:
            qcc_executive_error = str(exc)

    # 将自动补充的历史/任职证据并入企业信息证据包。
    if qcc_history_dependency and qcc_history_context:
        qcc_company_context += qcc_history_context
    if qcc_executive_dependency and qcc_executive_context:
        qcc_company_context += qcc_executive_context
    # 依赖能力的成功结果会归入用户选定的“企业信息”证据包；对应失败也必须
    # 一并保留，否则模型可能把“没有历史/任职证据”误写成“没有历史/任职记录”。
    dependency_notes = []
    if qcc_company_error:
        dependency_notes.append(f"企查查企业信息专项调用失败：{qcc_company_error}")
    if qcc_history_dependency and qcc_history_error:
        dependency_notes.append(f"企查查历史信息专项调用失败：{qcc_history_error}")
    if qcc_executive_dependency and qcc_executive_error:
        dependency_notes.append(f"企查查董监高专项调用失败：{qcc_executive_error}")
    if dependency_notes and qcc_company_context:
        qcc_company_context += (
            "\n\n【企查查企业信息依赖调用状态】\n"
            + "\n".join(dependency_notes)
            + "\n"
        )

    qcc_risk_context = ""
    qcc_risk_error = ""
    if use_qcc_risk_mcp:
        try:
            qcc_risk_text = await search_qcc_mcp_risk(enterprise_mcp_query)
            research_trace.extend([
                "企查查：读取当前司法风险工具清单并按用户诉求选择专项能力",
                "企查查：整理实际调用维度的风险记录与明细入口",
            ])
            qcc_risk_context = (
                "\n\n" + "=" * 60 + "\n【企查查·司法风险 MCP 检索结果】\n"
                "以下数据来自企查查司法风险 MCP 按用户诉求调用的专项工具。只能陈述返回中展示的风险因子"
                "与条目数（如失信、被执行、裁判文书、立案等），未调用的维度不得推断；零条目表述为“未发现公开记录”，"
                "不得断言“一定没有”。\n"
                + qcc_risk_text
                + "\n" + "=" * 60 + "\n\n"
            ) if qcc_risk_text.strip() else ""
            _ask_progress_event(scope.request_id, "qcc_risk", "企查查司法风险扫描完成")
        except QccMCPError as exc:
            if scope.route.selected_mcp_sources == {"qcc_risk"}:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            qcc_risk_error = str(exc)

    qcc_case_context = ""
    qcc_case_error = ""
    if use_qcc_case_mcp:
        try:
            qcc_case_text = await search_qcc_mcp_cases(scope.route.question, top_k=8)
            research_trace.extend([
                "企查查司法案例：并行执行普通案例与权威案例检索",
                "企查查司法案例：按案号与案件标题去重并保留实际返回字段",
            ])
            qcc_case_context = (
                "\n\n" + "=" * 60 + "\n【企查查·司法案例 MCP 检索结果】\n"
                "以下数据来自企查查司法案例 MCP 的实际返回。只能引用其中展示的案号、法院、"
                "裁判日期、文书摘要与详情页链接；未返回的字段不得补写。\n"
                + qcc_case_text
                + "\n" + "=" * 60 + "\n\n"
            ) if qcc_case_text.strip() else ""
            _ask_progress_event(scope.request_id, "qcc_cases", "企查查司法案例检索完成")
        except QccMCPError as exc:
            if scope.route.selected_mcp_sources == {"qcc_case"}:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            qcc_case_error = str(exc)

    qcc_law_context = ""
    qcc_law_error = ""
    if use_qcc_law_mcp:
        try:
            qcc_law_text = await search_qcc_mcp_laws(scope.route.question, top_k=6)
            research_trace.extend([
                "企查查法律法规：语义召回与关键词定位双路检索法条",
                "企查查法律法规：核对法规名称、条号与时效状态",
            ])
            qcc_law_context = (
                "\n\n" + "=" * 60 + "\n【企查查·法律法规 MCP 检索结果】\n"
                "以下数据来自企查查法律法规 MCP 的实际返回。引用时应写明法规名称、条号和"
                "效力状态；不得使用模型记忆补写未展示的条文。\n"
                + qcc_law_text
                + "\n" + "=" * 60 + "\n\n"
            ) if qcc_law_text.strip() else ""
            _ask_progress_event(scope.request_id, "qcc_law", "企查查法律法规检索完成")
        except QccMCPError as exc:
            if scope.route.selected_mcp_sources == {"qcc_law"}:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            qcc_law_error = str(exc)

    # ── 万得财汇 MCP：企业画像与多维风险扫描，仅显式选择时调用 ──
    finchina_context = ""
    finchina_error = ""
    if use_finchina_mcp:
        try:
            finchina_text = await search_finchina_company(enterprise_mcp_query)
            research_trace.extend([
                "财汇：从问题中解析企业主体并核验工商画像",
                "财汇：读取能力清单并按用户诉求选择对应二级专项工具",
            ])
            finchina_context = (
                "\n\n" + "=" * 60 + "\n【万得财汇 MCP 检索结果】\n"
                "以下数据来自万得财汇（企业预警通）MCP 按用户诉求选择的专项工具。只能引用其中展示的工商画像"
                "字段、已调用维度计数与事件摘要；未调用或未返回的字段不得补写，风险事件应注明其来源与级别。\n"
                + finchina_text
                + "\n" + "=" * 60 + "\n\n"
            ) if finchina_text.strip() else ""
            _ask_progress_event(scope.request_id, "finchina", "财汇企业画像与风险扫描完成")
        except FinChinaError as exc:
            if scope.route.selected_mcp_sources == {"finchina"}:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            finchina_error = str(exc)

    evidence.qcc_history_dependency = qcc_history_dependency
    evidence.qcc_executive_dependency = qcc_executive_dependency
    evidence.record("qcc_company", qcc_company_context, qcc_company_error)
    evidence.record("qcc_history", qcc_history_context, qcc_history_error)
    evidence.record("qcc_executive", qcc_executive_context, qcc_executive_error)
    evidence.record("qcc_risk", qcc_risk_context, qcc_risk_error)
    evidence.record("qcc_case", qcc_case_context, qcc_case_error)
    evidence.record("qcc_law", qcc_law_context, qcc_law_error)
    evidence.record("finchina", finchina_context, finchina_error)

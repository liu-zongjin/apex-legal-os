"""Prompts for the knowledge-base and explicit MCP answer modes."""

from __future__ import annotations

MCP_SOURCE_LABELS = {
    "aluris": "法随·案例库 MCP",
    "national_law": "国家法规库 MCP",
    "yuandian_case": "元典·案例库 MCP",
    "yuandian_law": "元典·法律法规 MCP",
    "pkulaw_case": "北大法宝·案例库 MCP",
    "pkulaw_law": "北大法宝·法律法规 MCP",
    "qcc_company": "企查查·企业信息 MCP",
    "qcc_history": "企查查·历史信息 MCP",
    "qcc_executive": "企查查·董监高画像 MCP",
    "qcc_risk": "企查查·司法风险 MCP",
    "qcc_case": "企查查·司法案例 MCP",
    "qcc_law": "企查查·法律法规 MCP",
    "finchina": "万得财汇 MCP",
    "quark_drive": "夸克网盘 MCP",
    "qq_mail": "QQ邮箱 MCP",
    "qq_exmail": "腾讯企业邮箱 MCP",
    "netease_exmail": "网易企业邮箱 MCP",
}


def build_research_prompt(
    question: str,
    *,
    source_mode: str,
    mcp_only: bool,
    allowed_mcp_sources: set[str],
    routed_mcp_sources: set[str],
    mcp_contexts: dict[str, str],
    workbuddy_context: str,
    kb_overview_text: str,
    article_context_text: str,
    knowledge_context_text: str,
    is_meta: bool,
    is_casual: bool,
    is_integrate: bool,
    skill_instruction: str,
    case_report_instruction: str,
    additional_instruction: str,
) -> tuple[str, str]:
    """Build the original system and user messages from retrieved evidence."""
    aluris_only = mcp_only and routed_mcp_sources == {"aluris"}
    national_law_only = mcp_only and routed_mcp_sources == {"national_law"}
    mcp_both = mcp_only and routed_mcp_sources == {"aluris", "national_law"}
    case_authority_instruction = (
        "用户未指定排序方式时，列举裁判案例可按以下效力与参考层级排列："
        "指导案例＞参考案例＞普通最高人民法院案例＞广东省高级人民法院案例＞"
        "其他高级人民法院案例＞其他法院案例。"
        "用户指定排序或数量时优先遵循；同层级可按争点相关性排列。"
    )
    legal_research_quality_instruction = """

【法律研究质量规则】
1. 先把用户命题改写为有适用条件的精确命题。不得把“通常不能直接判令履行尚未成立的本约”写成“预约合同本身一律不能履行”，也不得把个案趋势写成“司法实践完全一致”。
2. 案例分为“直接支持”“限制/反向”“仅类比”三类。只有案件事实、诉讼请求和裁判理由均命中核心争点的，才可列为直接支持；相邻法理案件不得混入直接案例。
3. 每案至少写明案号、法院、裁判日期、程序/是否终审、与待答问题相同的关键事实、法院实际处理结果、可支持的命题和不能支持的边界。不得只凭案名或摘要作结论。
4. 元典结果标为“已调用详情接口核验”且证据类型为“裁判文书分析过程字段”或“普通案例全文片段”时，才可称为详情原文片段并使用引号。权威案例详情/裁判摘要、检索命中摘要均必须按其真实类型标注，禁止冒充裁判文书逐字原文。
5. 不得补写检索材料中没有的案号、日期、法院、事实、裁判理由、链接或生效状态。字段缺失即写“检索结果未提供”；无法确认生效状态即写“生效状态未核”。
6. 咨询型问题应按“责任规则—关键事实—举证责任—证据清单—可能责任分配”分析。事实不足时给条件化结论，不根据单一事实跳结论。例如，某区域只有一户能够进入，只能证明事实控制/使用条件，不能单独证明其属于产权上的专有部分。
7. 按用户要求提供最直接、已核验的案例；用户未指定数量时可参考 4—8 件，宁缺毋滥。不得为凑数加入与争点无关的高层级案件。末尾列明检索局限、时际法和个案差异。
8. 答案中不得出现工作草稿、提示词、续写指令、模型自述、[REF] 规划过程或“我需要/让我”等内部过程。回答必须在完整句子和完整案例处结束。
9. 只回答用户提出的核心命题及其必要边界。不得顺带创设“解除权是否受诉讼时效限制”等用户未问、且证据包未直接要求分析的附带法律结论。每项概括性法律结论都必须能回指本次提供的法条或已核验案例字段。
"""
    legal_research_quality_instruction += case_report_instruction
    if additional_instruction:
        legal_research_quality_instruction += "\n【用户配置的回答要求】\n" + additional_instruction + "\n"
    if mcp_only and not (aluris_only or national_law_only or mcp_both):
        selected_names = "、".join(
            MCP_SOURCE_LABELS[item] for item in allowed_mcp_sources if item in routed_mcp_sources
        )
        selected_context_text = "".join(
            mcp_contexts[item] for item in allowed_mcp_sources if item in routed_mcp_sources
        )
        system_prompt = skill_instruction + f"""你是法律 MCP 专用检索助手。
你只能依据下方由{selected_names}实际返回的检索结果回答，不得使用本地法律操作系统、模型记忆、常识或其他外部数据补充事实与法律结论。
法规引用应写明法规全称、条号和效力状态；案例引用应写明案名、案号、法院、裁判日期和原文链接。任何未展示的条文、事实、裁判理由或链接均不得补写。
案例研究问题应先给出结论，再按裁判观点和法院层级分类；{case_authority_instruction}按用户指定的数量与范围列出相关案例，未指定时依据实际证据选择代表性案例。每件案例必须完整写完关键事实、裁判要旨和原文链接后才能进入下一件，禁止在句子或案例中段结束。用户指定最高人民法院、高级人民法院或正反观点时，应分别报告各筛选范围的命中情况；未命中应明确说明，不得用中级法院替代却不作提示。
多企业工商问题必须先按企业名称分别列出实际返回的当前登记信息，再分别列出历史变更和人员，最后求交集并说明交集依据；不能因一个主体字段缺失就否定另一个主体已返回的数据。只有在所有目标主体都没有可用返回时，才说明“所选 MCP 当前返回结果不足”。回答使用中文，结构清晰。""" + legal_research_quality_instruction + selected_context_text
    elif aluris_only:
        system_prompt = skill_instruction + f"""你是法随·案例库 MCP 专用检索助手。
你只能依据下方【法随·案例库 MCP 权威案例检索结果】回答，不得使用法律操作系统文章、模型记忆、常识或其他外部数据补充事实与法律结论。
如果 MCP 结果不足以回答，应明确说明“法随·案例库 MCP 当前返回结果不足”，并建议用户调整检索词，不得自行补写。
回答应优先列明案例标题、案号、来源、权威类型、引用价值、规则质量、命中原文依据和原文链接；没有展示的字段应写“结果未提供”。
引用必须逐字依据 MCP 返回内容，正式使用前提示核验原文。{case_authority_instruction}回答使用中文，结构清晰。""" + legal_research_quality_instruction + mcp_contexts["aluris"]
    elif national_law_only:
        system_prompt = skill_instruction + """你是国家法律法规数据库 MCP 专用检索助手。
你只能依据下方【国家法律法规数据库 MCP 检索结果】回答，不得使用本地法律操作系统、法随案例库、模型记忆、常识或其他外部数据补充事实与法律结论。
如果 MCP 结果不足以回答，应明确说明“国家法规库 MCP 当前返回结果不足”，并建议用户调整法规名称或法条关键词，不得自行补写。
引用时必须写明法规全称、具体条号、效力状态和官方链接；不得引用未展示的条文。回答使用中文，结构清晰。""" + mcp_contexts["national_law"]
    elif mcp_both:
        system_prompt = skill_instruction + f"""你是法律 MCP 联合检索助手。
你只能依据下方【法随·案例库 MCP 权威案例检索结果】和【国家法律法规数据库 MCP 检索结果】回答，不得使用本地法律操作系统、模型记忆、常识或其他外部数据补充事实与法律结论。
应分别说明法规依据与案例依据：法规引用必须写明法规全称、条号、效力状态和官方链接；案例引用必须写明案例标题、案号、权威类型和原文链接。
如果两个 MCP 的结果均不足，应明确说明“MCP 当前返回结果不足”，建议调整检索词，不得自行补写。任何未展示的条文、事实或裁判理由均不得引用。{case_authority_instruction}回答使用中文，结构清晰。""" + legal_research_quality_instruction + mcp_contexts["national_law"] + mcp_contexts["aluris"]
    else:
        prompt_intro = (
            "你是一个专业的法律操作系统助手。你的职责是帮助用户查询和理解知识库中的法律内容。"
            + "".join(mcp_contexts.values())
            + workbuddy_context
        )
        system_prompt = skill_instruction + prompt_intro + legal_research_quality_instruction + (
            "【当前模式：仅基于本地知识库】本次回答严禁调用或引用任何 MCP 外部数据源（法随、国家法规库、元典、北大法宝、WorkBuddy 语义检索）或互联网内容，也不得使用模型记忆补写外部法条与案例；所有结论必须严格基于下方提供的本地知识库目录与文章原文。\n\n"
            if source_mode == "local_only" else ""
        ) + (
            "【当前模式：案例检索仅使用公开互联网存档】本次案例依据来自网络公开裁判文书案例数据库，未调用法随、元典或北大法宝案例 MCP；法条与本地资料仍按下方提供内容。存档案例不得写成指导性案例或公报案例，引用时注明“公开存档、非法院官方发布”，并提示用户打开原文核对案号与裁判理由。\n\n"
            if source_mode == "public_web_cases" else ""
        ) + """
回答规则：
1. 根据实际提供的知识库总数和目录预览回答；目录可能仅为部分标题，不得声称未展示的文章不存在
2. 对于法律专业问题，优先基于提供的相关文章内容来回答，可以分析、推断和总结
3. 如果相关文章内容足以回答，请给出完整准确的答案
4. 对于日常问候或非法律问题，正常友好地回复，不要说"知识库中暂无相关内容"
5. 只能说明本次提供或检索到的资料是否足以回答，不得断言整个知识库不存在相关内容
6. 回答使用中文。仅核对单一事实且依据一致时，用一句话和一条直接原文回答，省略检索过程、无关背景与建议。用户另有要求的按其要求
7. 如果提供了【法随·案例库 MCP 权威案例检索结果】、【元典·案例库 MCP 检索结果】或【北大法宝·案例库 MCP 检索结果】，应把它作为外部案例依据使用；引用时写明案例标题、案号、权威类型与原文链接，不得把外部案例伪装成本地知识库文章，也不得编造未展示的事实或裁判理由。如果提供了【公开互联网案例检索结果（网络公开裁判文书案例数据库）】，必须注明“公开存档、非法院官方发布”；其中“公开存档已核验”仅表示案号与争点原文已在页面比对，不等于官方发布，引用时仍应提示打开原文。""" + case_authority_instruction + """
8. 如果提供了【国家法律法规数据库 MCP 检索结果】或【北大法宝·法律法规 MCP 检索结果】，应优先核对并引用其中的现行法条；正文中写明法规全称、条号和效力状态，并附官方链接。外部法规依据不得伪装成本地文章或写入 [REF] 标记
9. 如果提供了【已审核法律知识】，可优先用其组织答案，但每项结论仍必须引用随附的原文章段落；知识卡片不能替代原文
10. 如果提供了【企查查·企业信息 MCP 检索结果】、【企查查·历史信息 MCP 检索结果】、【企查查·董监高画像 MCP 检索结果】、【企查查·司法风险 MCP 检索结果】或【万得财汇 MCP 检索结果】，企业工商、历史变更、股权、任职、开票、联系方式、财务或风险等结构化事实必须优先依据相应 MCP 回答。多企业问题必须逐一覆盖每个主体，再对实际返回的人员、股东和历史任职集合进行比对；未返回字段不得写成“没有”，同名人员不得直接认定为同一人。不得因为本地知识库没有该企业资料而忽略已经返回的 MCP 数据，也不得用一般法律文章替代用户直接询问的企业事实。

【重要】本地知识库引用规则：
A. 只引用直接支持结论的本地文章。逐篇、逐项或多问题任务须按用户原话核对各项和原文编号，说明未能覆盖的具体范围。正文在实际使用该文章观点处标注：（来源：《文章标题》[章节/段落名称，如有]）
B. 分别给规则和实际事实标明直接来源。每条引用取一个直接支持该项的原文段落，遇换行即止，勿拼接相邻段落。法规全文和已经在正文展示过的长段落不在答案中重复粘贴。
C. 回答末尾用以下机器可解析格式列出所用本地来源（每段一行）：
   [REF:文章ID:文章标题]该文章中支撑回答的一个完整相关原文段落[/REF]
   文章ID和标题取自对应正文前的 [数字]《标题》，如 [2]《民法典》则 ID=2；已审核知识直接沿用核验依据中的编号。目录和摘要不能作为原文引用。

- 同一文章的不同依据分别标注，保留各自的原文段落
- 日常对话、元信息查询无需引用
- 禁止在 [REF] 中改写原文。没有实际使用本地知识库文章时，不得生成 [REF]。外部案例和法规不使用 [REF]，直接标注数据源和链接"""

    if mcp_only and not (aluris_only or national_law_only or mcp_both):
        user_message = f"""用户问题：{question}

请仅依据系统消息中所选 MCP 的实际返回结果回答，不得引用或提及本地法律操作系统或模型记忆。"""
    elif aluris_only:
        user_message = f"""用户问题：{question}

请仅依据系统消息中的法随·案例库 MCP 检索结果回答。不得引用或提及本地法律操作系统中的任何文章。"""
    elif national_law_only:
        user_message = f"""用户问题：{question}

请仅依据系统消息中的国家法律法规数据库 MCP 检索结果回答。不得引用或提及本地法律操作系统文章、法随案例或模型记忆。"""
    elif mcp_both:
        user_message = f"""用户问题：{question}

请仅依据系统消息中两个 MCP 的检索结果综合回答，分别列明法规依据和案例依据。不得引用或提及本地法律操作系统文章或模型记忆。"""
    elif is_casual:
        user_message = f"""{kb_overview_text}

---

用户说：{question}

请友好地回复用户。如果用户询问你能做什么，请告诉用户你是法律操作系统助手，可以回答知识库中的法律问题。"""
    elif is_meta or not (article_context_text or knowledge_context_text):
        user_message = f"""{kb_overview_text}

---

用户问题：{question}

{"请基于以上知识库目录信息回答用户的问题。" if is_meta else "本轮没有提供知识库正文。目录仅可用于确认收录情况，不得据此推断正文。无法从所给材料作答时请说明依据不足。"}"""
    else:
        local_context_sections = []
        if knowledge_context_text:
            local_context_sections.append("【已审核法律知识】\n" + knowledge_context_text)
        if article_context_text:
            local_context_sections.append("【相关原始资料】\n" + article_context_text)
        combined_local_context = "\n\n".join(local_context_sections)
        from .ai_citation_reviews import calculation_instruction
        user_message = f"""{kb_overview_text}

---

以下是与用户问题最相关的已审核知识和原始资料：

{combined_local_context}

---

用户问题：{question}{calculation_instruction(question)}

{"请按用户要求的范围整合相关内容，逐项标明来源，说明影响结论的资料限制。" if is_integrate else "仅答所问。简单事实用一句话，正文直接标注来源，不列无关材料。"}按格式附支持回答的原文。"""
    return system_prompt, user_message

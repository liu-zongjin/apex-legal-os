"""Fixed local WorkBuddy drafts. Never interpolate form contents into a launch URL."""
from collections import Counter
import json
import re
from urllib.parse import quote

from .intake_materials import MATERIAL_GUIDE

WRITE = "以实际写入回执为准，重试沿用原 request_id。"
PHONE = "这是 Stella 随手记。请确认 stella-local 权限，本次不读案情、不新增。以后按随手记规则处理分享。"
SHORT = {
    "create_case": "按所附材料建案，委托人由我点选。",
    "save_article": "保留网页原格式收录文章，生成目录、摘要和关联知识，并完成本机向量化。",
    "add_todo": "按我说的事项和时间记一条待办。",
    "archive": "把本次附件原件归档到我指定的案件。",
    "recent": "列出最近收录的三篇文章和链接。",
    "today": "查看今天的开庭和待办，提醒我时间冲突。",
    "find_case": "按我提供的案号、当事人或关键词查案件。",
    "inventory": "清点指定案件的材料，列出待核实的缺口。",
    "research": "只查本地知识库，附原文依据和链接。",
    "notes": "把本次讨论整理成去标识的知识笔记并收录。",
    "deadlines": "核对未来七天已登记的保全、上诉和异议期限。",
    "brief": "设置本机工作日早上 8:30 的日程晨报，只在这里回复。",
    "digest": "设置本机每周五 17:00 的阅读回顾，只在这里回复。",
}
WORKFLOWS = {}


def _draft(key, group, title, subtitle, scopes, text):
    WORKFLOWS[key] = text
    return {"id": key, "group": group, "title": title, "subtitle": subtitle,
            "scopes": scopes.split(), "prompt": PHONE if key == "phone" else "请用 stella-local " + SHORT[key]}


# Keep the same template for the case drawer, desktop shortcuts, and copy fallback.
_DRAFTS = (
    _draft("create_case", "案件", "从材料建案", "上传起诉状、合同等，选定委托人", "create_case",
           "交回可供确认的建案草稿 case_draft。按原文分列当事人、案号、法院、联系人及完整诉请。"
           "合并同一主体的互补资料，保留身份冲突和不同诉讼地位。" + MATERIAL_GUIDE +
           "用 case_type_basis 摘录支持案由的关键原文。title 用主要当事人名称和案由拟写，"
           "不得照搬材料标题、文件名、日期或编号。未知省略，无需常规提醒或另写摘要。"
           "委托人由用户在 Stella 选择，不代选、不直接建案。"),
    _draft("save_article", "知识", "收录文章", "保留网页格式，生成目录、摘要和关联知识", "create_article",
           "收录本次一篇文章，保留全文、标题、署名、来源及可用的网页格式，附目录 toc、摘要 summary 和有原文引证的关联知识 claims。"
           "缺全文请说明。报告格式保留情况、目录项数、知识条数和本机向量化状态。" + WRITE),
    _draft("add_todo", "日程", "记一条待办", "说出事项、提醒时间和关联案件", "create_todo",
           "按用户指定的事项和本地时间新增一条待办，说明提醒时间及关联案件。未指定案件则独立保存，案件不唯一时由用户选择。" + WRITE),
    _draft("archive", "案件", "归档材料", "把附件保存到已绑定目录的案件", "add_material",
           "将 files 所列原件归档到指定案件，列明各文件保存结果。每份仅传 case_id、filename 和对应的 request_id，原件由 Stella 保存。" + WRITE),
    _draft("recent", "知识", "最近收录", "按入库时间回看最近三篇文章", "article_details",
           "列出最近入库的三篇文章，按入库时间倒序列明标题、时间和文章链接。不修改资料。"),
    _draft("today", "日程", "今日安排", "查看开庭、待办和时间冲突", "schedule",
           "按本机日期列出今天全部开庭和未完成待办，附总数、时间冲突和链接。注明信息缺口，不修改日程。"),
    _draft("find_case", "案件", "查案件", "用案号、当事人或关键词定位", "cases",
           "列出与所给案号、当事人或关键词匹配的案件，每案列明案名、案号、阶段、法院及链接。"),
    _draft("inventory", "案件", "清点材料", "整理材料清单，指出需要核对的缺口", "case_materials",
           "交付指定案件的分类材料清单，列明名称、编号和待核线索。清单未见仅标待核，不断言缺失。不修改或外发资料。"),
    _draft("research", "知识", "检索知识库", "围绕一个问题查找相关依据", "knowledge",
           "仅依据 Stella 本地知识库回答问题，附相关资料、原文片段和链接，区分原文与判断，说明依据不足之处。"),
    _draft("notes", "知识", "沉淀讨论要点", "将选中的讨论整理成一篇知识笔记", "create_article",
           "将本次讨论收录为一篇去标识的知识笔记，列明问题、依据、结论与待核点，附目录 toc、摘要 summary 和有原文依据的关联知识 claims。"
           "不补造来源，不带入其他对话。" + WRITE),
    _draft("deadlines", "日程", "核对近期期限", "查看未来七天的保全、上诉及异议期限", "deadlines",
           "按日期列出未来七天（含今天）已登记的全部保全、上诉及异议期限，附案件、提醒和链接。"
           "不推算未记载期限，不把读取失败当作无事项。"),
    _draft("brief", "定时任务", "工作日晨报", "工作日早上汇总日程与冲突", "schedule",
           "请在 WorkBuddy 设置本机工作日 8:30 晨报，列明 Stella 当日全部开庭和未完成待办及总数，时间冲突置顶。"
           "仅在本任务回复，不外发。离线、权限不足或未能设置时如实说明。"),
    _draft("digest", "定时任务", "每周阅读回顾", "每周五整理七天内新收录的文章", "article_details",
           "请在 WorkBuddy 设置本机每周五 17:00 阅读回顾，按主题列出 Stella 最近七天入库的全部文章标题和链接。"
           "不读笔记，仅在本任务回复，不外发。无法设置时请说明。"),
    _draft("phone", "手机", "Stella 随手记", "置顶后在手机上续聊", "", PHONE),
)
SHORTCUTS = {item["id"]: item for item in _DRAFTS}
CENTER_TASKS = {
    "pdf_split": {"title": "智能拆分 PDF", "scopes": []},
    "filing": {"title": "一张网自动化立案", "scopes": ["case_materials"]},
    "study": {"title": "法律研究", "scopes": []},
}


def _model_capabilities(item):
    """Project catalogue values only. Desktop session settings and load are not cached here."""
    result = {}
    credits = item.get("credits")
    if isinstance(credits, str) and re.fullmatch(r"x[0-9]{1,4}(?:\.[0-9]{1,6})?", credits):
        result["credit_multiplier"] = credits[1:]

    reasoning = item.get("reasoning")
    if isinstance(reasoning, dict) and item.get("supportsReasoning") is not False:
        levels = reasoning.get("supportedEfforts")
        allowed = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
        efforts = [level for level in allowed if isinstance(levels, list) and level in levels]
        if reasoning.get("canDisableThinking") is True and "none" not in efforts:
            efforts.insert(0, "none")
        if efforts:
            result["efforts"] = efforts
        default = reasoning.get("defaultEffort") or reasoning.get("effort")
        if default in allowed and (not levels or default in efforts):
            result["default_effort"] = default

    window = item.get("contextWindow")
    lengths = window.get("supportedLengths") if isinstance(window, dict) else None
    if isinstance(lengths, list):
        sizes = sorted({n for n in lengths if type(n) is int and 0 < n <= 10**9})
        if sizes:
            result["context_windows"] = sizes[:16]
            default = window.get("defaultLength")
            if type(default) is int and default in result["context_windows"]:
                result["default_window"] = default
    limit = item.get("maxInputTokens")
    if "context_windows" not in result and type(limit) is int and 0 < limit <= 10**9:
        result["max_input_tokens"] = limit
    return result


def handoff_models(directory):
    """Expose task model IDs, labels and allowlisted capabilities from the local product cache."""
    cache = directory / "cache"
    try:
        if cache.is_symlink():
            return []
        files = sorted(cache.glob("acc-product-config-*.json"), key=lambda p: p.lstat().st_mtime_ns, reverse=True)
    except OSError:
        return []
    # A base configuration may be written just after the effective desktop catalog.
    fallback = []
    for path in files[:12]:
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
                continue
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        if not isinstance(config, dict) or config.get("productName") != "WorkBuddy":
            continue
        agents, models = config.get("agents"), config.get("models")
        if not isinstance(agents, list) or not isinstance(models, list):
            continue
        ids = next((a.get("models") for a in agents if isinstance(a, dict) and a.get("name") == "cli"), None)
        if not isinstance(ids, list):
            continue
        names, entries = {}, {}
        for item in models:
            if not isinstance(item, dict) or item.get("disabled") or item.get("supportsToolCall") is False:
                continue
            key, label = item.get("id"), item.get("name")
            if (isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", key)
                    and isinstance(label, str) and 0 < len(label.strip()) <= 100 and label.isprintable()):
                names[key] = label.strip()
                entries[key] = item
        enabled = dict.fromkeys(k for k in ids if isinstance(k, str) and k in names)
        counts = Counter(names[k] for k in enabled)
        options = [{"model": k, "name": names[k] if counts[names[k]] == 1
                    else f"{names[k]} · {k}", **_model_capabilities(entries[k])} for k in enabled]
        if "modelTiers" in config or "fast-model" in enabled:
            return options
        if not fallback:
            fallback = options
    return fallback


# Explicit routing key for the case workbench and its delivery templates.
CASE_WORKFLOWS = {
    "timeline": "案件时间轴", "case_visualization": "诉讼可视化", "material_analysis": "材料分析",
    "knowledge_match": "案件关联知识", "fact_check": "核对文书事实", "evidence_book": "按文书编排证据",
    "case_research": "案件研究",
}


def task_prompt(key, task_id, workflow=""):
    if key == "organize_folder":
        return (f"整理案件文件夹。请用 stella-local 的 stella_read_task 仅传 task_id={task_id} 领取任务，"
                "快速准确地给材料选好文件夹，用 stella_submit_task 交回建议 JSON。若返回 state=reading，"
                "用 stella_read_task 传 task_id 和 page=next_page 继续领取并交回，直到 done。禁止修改或归档文件。")
    if key == "create_case":
        return (f"从材料建案。请用 stella-local 的 stella_read_task 仅传 task_id={task_id} 领取任务，"
                "按返回说明核对材料，用 stella_submit_task 交回草稿。")
    title = CASE_WORKFLOWS.get(workflow) or (SHORTCUTS.get(key) or CENTER_TASKS.get(key, {})).get("title", "自定义任务")
    return f"请用 stella-local 读取任务 {task_id}（{title}），处理后把结果交回 Stella。"


def task_url(key, task_id="", model="", workflow=""):
    if task_id:
        url = "workbuddy://task?action=start&prompt=" + quote(task_prompt(key, task_id, workflow), safe="")
        return url + ("&model=" + quote(model, safe="") if model else "")
    return "workbuddy://task?action=start&prompt=" + quote(SHORTCUTS[key]["prompt"], safe="")

"""争点感知的权威案例检索、结构化与来源核验。"""

from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Any, Dict, Iterable, List, Sequence
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from .aluris_mcp import AlurisMCPError, search_authoritative_cases
from .case_authority import case_authority_level, sort_cases_by_authority
from .case_issue import (
    build_fact_fingerprint,
    build_search_constraints,
    constraint_hit,
    evaluate_case_fit,
    match_tier_order,
)
from .yuandian_cases import is_enabled as yuandian_enabled, search_yuandian_cases


_OUTPUT_INSTRUCTION_MARKERS = (
    "请检索", "请查询", "请搜索", "请列出", "分别列出", "每案给出", "并说明",
    "整理成", "按权威", "仅保留", "删除无法", "原文链接",
)
_LEGAL_TERMS = (
    "建设工程价款", "优先受偿权", "债权转让", "受让人", "承包人", "实际施工人",
    "执行异议", "破产", "抵押权", "担保", "合同效力", "违约责任", "侵权责任",
    "股权转让", "劳动关系", "竞业限制", "公司人格否认", "诉讼时效", "除斥期间",
    "善意取得", "表见代理", "代位权", "撤销权", "从权利", "专属性",
    "放弃债权", "无偿转让", "免除债务", "诉讼费", "案件受理费", "按件收费",
)
_OFFICIAL_HOST_SUFFIXES = (
    "court.gov.cn", "chinacourt.org", "npc.gov.cn", "gov.cn", "spp.gov.cn",
)
# 案例召回层：aluris=法随 MCP（权威精选），wikisource=网络公开裁判文书案例数据库公开存档，yuandian=元典（需显式开启）。
CASE_SOURCE_MCP: tuple[str, ...] = ("aluris",)
CASE_SOURCE_PUBLIC: tuple[str, ...] = ("wikisource",)
CASE_SOURCE_ALL: tuple[str, ...] = ("aluris", "wikisource", "yuandian")
_WIKISOURCE_HOSTS = ("zh.wikisource.org", "wikisource.org")
_SCOPE_LIMIT = re.compile(
    r"(仅限(?:于|在)?|限于|限在|限定(?:在|于)?|[只仅](?:要|看|查(?:找)?|检索|保留|接受))"
    r"([^，。；！？,;!?\n]+)"
)
_PROCEDURE_BY_DOCKET = {"初": "一审", "终": "二审", "再": "再审"}
_DATE_TEXT = r"(?:[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}|[0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日)"
_DECISION_DATE_FIELD = r"(?:裁判|判决|裁定)(?:日期|时间)"
_DATE_SCOPE_LIMIT = r"(?:仅限(?:于)?|限于|仅(?:看|检索|查找|保留)|只(?:看|要|检索|查找|限))"
_DECISION_DOCUMENT = r"(?:案件|案例|裁判(?:文书)?|判决(?:书)?|裁定(?:书)?)"
_DECISION_DATE_TARGET = rf"(?:作出(?:的)?|的){_DECISION_DOCUMENT}"


def _normalize_case_sources(sources: Iterable[str] | None) -> tuple[str, ...]:
    if sources is None:
        return CASE_SOURCE_MCP
    if isinstance(sources, str):
        raise AlurisMCPError("案例来源必须为来源列表")
    cleaned = []
    for item in sources:
        value = str(item or "").strip().lower()
        if value not in CASE_SOURCE_ALL:
            raise AlurisMCPError("存在未知案例来源，请重新选择")
        if value in CASE_SOURCE_ALL and value not in cleaned:
            cleaned.append(value)
    if not cleaned:
        raise AlurisMCPError("未选择案例来源")
    return tuple(cleaned)
_SECTION_LABELS = (
    "适用场景", "规则来源", "案例详情摘要", "命中原文依据", "来源位置",
    "裁判规则", "引用摘要", "原文链接", "案例编号", "说明",
)


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def _strip_output_instructions(query: str) -> str:
    text = re.sub(r"\s+", " ", str(query or "")).strip()
    cut = len(text)
    for marker in _OUTPUT_INSTRUCTION_MARKERS:
        pos = text.find(marker)
        if pos > 3:
            cut = min(cut, pos)
    core = text[:cut].strip(" ，。；：:？?")
    return core or text[:500]


def _essential_terms(core_issue: str) -> List[str]:
    terms = [term for term in _LEGAL_TERMS if term in core_issue]
    if "建设工程" in core_issue and "建设工程价款" not in terms:
        terms.append("建设工程")
    return terms[:8]


def _explicit_scope_constraints(question: str) -> Dict[str, Any]:
    from .public_case_planning import scope_text
    scope_clauses = [
        clause for prefix, clause in _SCOPE_LIMIT.findall(scope_text(question))
        # “只要” also introduces factual conditions. Require a case/court
        # object when treating it as a source restriction.
        if prefix != "只要" or clause.strip().endswith(
            ("案例", "裁判", "判例", "判决", "判决书", "裁定", "裁定书", "文书", "法院", "高院", "中院", "一审", "二审", "再审")
        )
    ]
    constraints = build_search_constraints("、".join(scope_clauses))
    if any(constraints[key] for key in ("court_levels", "strict_regions", "procedures")):
        return constraints
    return {}


def _calendar_date(value: str) -> str:
    if not re.fullmatch(_DATE_TEXT, value):
        return ""
    try:
        return date(*(int(part) for part in re.findall(r"[0-9]+", value))).isoformat()
    except ValueError:
        return ""


def _judgment_date_scope(question: str) -> tuple[Dict[str, str], bool]:
    """Interpret explicit, day-precision decision-date constraints only."""
    explicit_field = re.compile(
        rf"(?:{_DATE_SCOPE_LIMIT}(?:查)?{_DECISION_DATE_FIELD}(?:范围)?(?:在|为|是|[:：])?|"
        rf"{_DECISION_DATE_FIELD}(?:范围(?:[:：]|为|在)?|{_DATE_SCOPE_LIMIT}|[:：]|为|在|(?=自|从|截至|不早于|不晚于)))"
    )
    bounds: Dict[str, str] = {}
    alternative_date = False
    for raw_clause in re.split(r"[，。；！？,;!?\n]", question):
        clause = _compact(raw_clause)
        prefix = explicit_field.match(clause)
        target = re.fullmatch(rf"{_DATE_SCOPE_LIMIT}(.+?)(?:期间)?作出(?:的)?{_DECISION_DOCUMENT}", clause)
        if prefix:
            expression = re.sub(rf"(?:期间)?{_DECISION_DATE_TARGET}$", "", clause[prefix.end():])
        elif target:
            expression = target.group(1)
        else:
            alternative_date |= bool(re.match(rf"(?:或(?:者)?|另行?)(?:查找|检索)?(?:自|从)?{_DATE_TEXT}", clause))
            continue
        if expression.endswith("期间"):
            expression = expression[:-2]
        closed = re.fullmatch(rf"(?:自|从|在)?({_DATE_TEXT})(?:至|到|—|～|~)({_DATE_TEXT})(?:止)?", expression)
        start = re.fullmatch(rf"(?:自|从|不早于)({_DATE_TEXT})(?:起)?|({_DATE_TEXT})(?:起|及以后|及之后)", expression)
        end = re.fullmatch(rf"(?:截至|截止(?:到)?|不晚于)({_DATE_TEXT})(?:止)?|({_DATE_TEXT})(?:止|及以前|及之前)", expression)
        if closed:
            proposed = dict(zip(("from", "through"), closed.groups()))
        elif start:
            proposed = {"from": next(value for value in start.groups() if value)}
        elif end:
            proposed = {"through": next(value for value in end.groups() if value)}
        elif re.fullmatch(_DATE_TEXT, expression):
            proposed = {"from": expression, "through": expression}
        else:
            return {}, True
        for key, value in proposed.items():
            normalized = _calendar_date(value)
            if not normalized or (key in bounds and bounds[key] != normalized):
                return {}, True
            bounds[key] = normalized
    if bounds and (alternative_date or (
        bounds.get("from") and bounds.get("through") and bounds["from"] > bounds["through"]
    )):
        return {}, True
    return bounds, False


def _docket_lookup(question: str, docket_pattern, *, allow_request_words=False):
    exact = docket_pattern.fullmatch(question)
    if exact or not allow_request_words:
        return exact
    match = docket_pattern.search(question)
    if not match:
        return None
    prefix = _compact(question[:match.start()])
    suffix = _compact(question[match.end():])
    lookup = r'(?:请(?:帮我|给我)?|帮我)?(?:查询|查看|查找|检索|寻找|定位|打开|核对|获取|给出|提供|找)(?:一下)?[「『“"《]?'
    document = r'[」』”"》]?(?:的)?(?:(?:裁判文书|判决书|判决|裁定书|裁定)(?:的)?)?(?:原文|全文|公开链接|原文链接|链接)?[。！？?!.]*'
    if re.fullmatch(lookup, prefix) and re.fullmatch(document, suffix):
        return match
    return None


def build_case_query_plan(query: str) -> Dict[str, Any]:
    """去掉交付格式噪声，生成中性、支持、反对三路召回计划。

    用户指定的法院层级/地域等筛选条件单独解析为 search_constraints，
    不进入召回查询式；召回后按约束命中优先排序。
    """
    original = str(query or "").strip()
    if not original:
        raise AlurisMCPError("检索问题不能为空")
    core = _strip_output_instructions(original)
    constraints = build_search_constraints(core)
    for word in constraints.get("constraint_words") or []:
        core = core.replace(word, " ")
    terms = _essential_terms(core)
    fingerprint = build_fact_fingerprint(core)

    if fingerprint.get("kind") == "sequential_guarantee_claims":
        required_groups = fingerprint["required_groups"]
        strict_issue_match = True
        queries = [
            {"id": f"directional_{index + 1}", "viewpoint": "neutral", "query": route}
            for index, route in enumerate(fingerprint["query_routes"])
        ]
        queries.extend([
            {"id": "support", "viewpoint": "support", "query": fingerprint["semantic_queries"][1]},
            {"id": "oppose", "viewpoint": "oppose", "query": f"{fingerprint['semantic_queries'][0]} 构成重复起诉 不得另行起诉"},
        ])
        terms = ["连带保证人", "主债务人", "重复起诉", "可分之诉", "分别起诉", "重复受偿"]
        neutral = support = oppose = ""
    elif all(marker in core for marker in ("建设工程", "债权转让", "优先受偿")):
        neutral = "建设工程价款债权转让 受让人 优先受偿权"
        support = "建设工程价款债权转让 从权利随主债权转让 受让人承继优先受偿权"
        oppose = "建设工程价款优先受偿权 专属于承包人 不随债权转让 受让人不享有"
        required_groups = [
            ["建设工程价款", "工程价款"],
            ["债权转让", "受让人", "转让债权"],
            ["优先受偿权", "优先受偿"],
        ]
        strict_issue_match = True
    elif ("撤销" in core and any(marker in core for marker in ("放弃债权", "放弃到期债权", "无偿", "免除债务"))) \
            or "撤销权" in core:
        # 债权人撤销权诉讼费争点：三路分别对应中性召回、按件/非财产口径、按标的额/财产口径，
        # 与实践中并存的两种收费做法对应，避免“予以支持/不予支持”式扩展答非所问。
        issue_terms = " ".join(
            term for term in ("债权人撤销权", "放弃到期债权", "撤销债务人", "无偿转让", "免除债务")
            if term in core or term in terms
        ) or "债权人撤销权 放弃到期债权"
        if any(marker in core for marker in ("诉讼费", "受理费", "收费", "交纳")):
            neutral = f"{issue_terms} 案件受理费"
            support = f"{issue_terms} 按件收费 非财产案件"
            oppose = f"{issue_terms} 按诉讼标的额 分段累计交纳 财产案件"
        else:
            neutral = issue_terms
            support = f"{issue_terms} 予以支持 可以撤销"
            oppose = f"{issue_terms} 不予支持 不得撤销"
        required_groups = [
            ["撤销权", "撤销债务人"],
            ["放弃债权", "放弃到期债权", "免除债务", "无偿转让", "无偿处分"],
        ]
        if any(marker in core for marker in ("诉讼费", "受理费", "收费", "交纳")):
            required_groups.append(["案件受理费", "诉讼费", "按件收费", "非财产案件", "标的额"])
        strict_issue_match = True
    else:
        neutral = core
        support = f"{core} 予以支持 可以 认可 构成"
        oppose = f"{core} 不予支持 不得 不能 不构成"
        required_groups = [[term] for term in terms[:4]]
        strict_issue_match = False

    if fingerprint.get("kind") != "sequential_guarantee_claims":
        queries = [
            {"id": "neutral", "viewpoint": "neutral", "query": neutral},
            {"id": "support", "viewpoint": "support", "query": support},
            {"id": "oppose", "viewpoint": "oppose", "query": oppose},
        ]
    seen = set()
    queries = [item for item in queries if not (item["query"] in seen or seen.add(item["query"]))]
    return {
        "original_query": original,
        "core_issue": core,
        "essential_terms": terms,
        "required_term_groups": required_groups,
        "strict_issue_match": strict_issue_match,
        "fact_fingerprint": fingerprint,
        "queries": queries,
        "search_constraints": constraints,
    }


def _field(block: str, label: str) -> str:
    labels = "|".join(re.escape(item) for item in _SECTION_LABELS)
    match = re.search(
        rf"^{re.escape(label)}[：:]\s*(.*?)(?=^(?:{labels})[：:]|\Z)",
        block,
        flags=re.MULTILINE | re.DOTALL,
    )
    return re.sub(r"\n{2,}", "\n", match.group(1)).strip() if match else ""


def _metadata(block: str) -> Dict[str, str]:
    line = next((line for line in block.splitlines() if line.startswith("来源：")), "")
    result: Dict[str, str] = {}
    for part in re.split(r"\s*\|\s*", line):
        if "：" in part:
            key, value = part.split("：", 1)
            result[key.strip()] = value.strip()
    return result


def _infer_court(detail: str, authority_type: str) -> str:
    match = re.search(r"法院\s+([^；;\n]+)", detail)
    if match:
        return match.group(1).strip()
    if "最高法" in authority_type:
        return "最高人民法院"
    return ""


def _infer_viewpoint(text: str) -> str:
    compact = _compact(text)
    oppose = ("不予支持", "不享有", "不得主张", "不能主张", "不随", "专属于", "优先权消灭")
    support = ("予以支持", "应予支持", "可以主张", "一并转让", "随主债权", "受让人取得")
    oppose_hits = sum(marker in compact for marker in oppose)
    support_hits = sum(marker in compact for marker in support)
    if oppose_hits > support_hits:
        return "oppose"
    if support_hits > oppose_hits:
        return "support"
    return "neutral"


def parse_case_search_markdown(markdown: str, query_id: str = "neutral") -> List[Dict[str, Any]]:
    """把法随 Markdown 卡片解析成稳定字段；缺失字段保持空值，不让模型补写。"""
    text = str(markdown or "")
    matches = list(re.finditer(r"^##\s+(?:\d+\.\s*|精确命中：)(.+?)\s*$", text, re.MULTILINE))
    cases: List[Dict[str, Any]] = []
    for index, match in enumerate(matches):
        title = match.group(1).strip()
        block = text[match.end(): matches[index + 1].start() if index + 1 < len(matches) else len(text)]
        meta = _metadata(block)
        detail = _field(block, "案例详情摘要")
        holding = _field(block, "裁判规则")
        excerpt = _field(block, "命中原文依据")
        link_value = _field(block, "原文链接")
        link_match = re.search(r"\[[^\]]+\]\((https?://[^)]+)\)", link_value)
        case_number = meta.get("案号", "")
        if not case_number:
            number_match = re.search(r"[（(]\d{4}[）)][^\s；;，,。]{2,35}?号", detail + "\n" + block)
            case_number = number_match.group(0) if number_match else ""
        score_text = meta.get("综合分", "0")
        try:
            remote_score = float(score_text)
        except ValueError:
            remote_score = 0.0
        combined = "\n".join((title, detail, excerpt, holding))
        cases.append({
            "title": title,
            "case_number": case_number,
            "court": _infer_court(detail, meta.get("权威类型", "")),
            "judgment_date": _calendar_date(meta.get("裁判日期") or meta.get("判决日期") or meta.get("裁定日期") or ""),
            "year": meta.get("年份", ""),
            "source": meta.get("来源", ""),
            "authority_type": meta.get("权威类型", ""),
            "citation_value": meta.get("引用价值", ""),
            "rule_quality": meta.get("规则质量", ""),
            "factual_summary": detail,
            "matched_excerpt": excerpt,
            "holding": holding,
            "source_url": link_match.group(1) if link_match else "",
            "remote_score": remote_score,
            "viewpoint": _infer_viewpoint(combined),
            "retrieved_by": [query_id],
            "raw_markdown": f"## {title}\n{block.strip()}",
        })
    return cases


def _dedupe_key(case: Dict[str, Any]) -> str:
    if case.get("case_number"):
        return "number:" + re.sub(r"[（）()]", "", _compact(case["case_number"])).lower()
    if case.get("source_url"):
        parts = urlsplit(case["source_url"])
        return "url:" + (parts.netloc + parts.path).lower().rstrip("/")
    return "title:" + re.sub(r"[^\w\u4e00-\u9fff]", "", case.get("title", "")).lower()


def deduplicate_cases(cases: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def priority(row):
        return (row.get("body_fetched") is True, row.get("source_kind") != "case_mcp",
                not row.get("indexed_copy"), row.get("remote_score", 0))

    merged: Dict[str, Dict[str, Any]] = {}
    for case in cases:
        key = _dedupe_key(case)
        if key not in merged:
            merged[key] = dict(case)
            continue
        current = merged[key]
        current["retrieved_by"] = sorted(set(current["retrieved_by"] + case["retrieved_by"]))
        if priority(case) > priority(current):
            preserved_queries = current["retrieved_by"]
            if (current.get("indexed_copy") and not case.get("indexed_copy")) or current.get("source_kind") == "case_mcp":
                current.clear()
            current.update(case)
            current["retrieved_by"] = preserved_queries
    return list(merged.values())


def _authority_score(case: Dict[str, Any]) -> float:
    rank, _ = case_authority_level(case)
    return (1.0, 0.92, 0.84, 0.76, 0.68, 0.5)[rank]


def _issue_score(case: Dict[str, Any], plan: Dict[str, Any]) -> tuple[float, str, List[str]]:
    text = _compact("\n".join(str(case.get(key, "")) for key in (
        "title", "factual_summary", "matched_excerpt", "holding"
    )))
    groups = plan.get("required_term_groups") or []
    group_hits = [any(_compact(term) in text for term in group) for group in groups]
    matched = [term for term in plan.get("essential_terms", []) if _compact(term) in text]
    if not groups:
        return 0.5, "related", matched
    ratio = sum(group_hits) / len(group_hits)
    if ratio == 1:
        return 1.0, "direct", matched
    if ratio >= 0.5:
        return 0.55 + ratio * 0.2, "related", matched
    return ratio * 0.5, "weak", matched


def _case_procedure(case: Dict[str, Any]) -> str:
    number = _compact(case.get("case_number") or "")
    match = re.fullmatch(r"[（(]\d{4}[）)][^（）()号]{1,30}[民刑行赔]([初终再申])\d+号", number)
    if match:
        return _PROCEDURE_BY_DOCKET.get(match.group(1), "")
    title = _compact(case.get("title") or "")
    match = re.search(r"(一审|二审|再审)(?:民事|刑事|行政|国家赔偿)?(?:判决|裁定)书$", title)
    return match.group(1) if match else ""


def rank_cases(cases: List[Dict[str, Any]], plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    constraints = plan.get("search_constraints") or {}
    for case in cases:
        issue_score, issue_match, matched = _issue_score(case, plan)
        if case.get("source_kind") in {"wikisource", "public_web"}:
            # Topic terms in pleadings do not establish a court holding.
            holding = _compact(case.get("holding", ""))
            groups = plan.get("required_term_groups") or []
            if not holding or not all(any(_compact(t) in holding for t in g) for g in groups):
                issue_match = "related" if issue_match != "weak" else "weak"
            if case.get("body_fetched") is False:
                issue_match = "weak"
        case["issue_score"] = round(issue_score, 4)
        case["issue_match"] = issue_match
        case["matched_issue_terms"] = matched
        case["authority_score"] = _authority_score(case)
        court = str(case.get("court") or "")
        if not court:
            heading = re.match(r"^([^（(：:]{2,35}人民法院)(?=[（(：:]|$)", str(case.get("title") or ""))
            court = heading.group(1) if heading else ""
        constraint_result = constraint_hit(
            court,
            constraints,
            procedure_text=_case_procedure(case) if constraints.get("procedures") else "",
        )
        case["constraint_match"] = constraint_result["constraint_match"]
        case["constraint_hit"] = constraint_result["constraint_hit"]
        case["constraint_notes"] = constraint_result["notes"]
        retrieval_bonus = min(len(case.get("retrieved_by", [])) * 0.03, 0.09)
        fit = evaluate_case_fit((
            case.get("title"), case.get("factual_summary"), case.get("matched_excerpt"), case.get("holding")
        ), plan.get("fact_fingerprint") or {})
        case.update(fit)
        if (plan.get("fact_fingerprint") or {}).get("kind") != "sequential_guarantee_claims":
            case["match_tier"] = "related" if issue_match != "weak" else "weak"
            case["fit_score"] = issue_score
        constraint_bonus = 0.0
        if case.get("constraint_hit") is True:
            constraint_bonus = 0.18
        elif case.get("constraint_hit") is False:
            constraint_bonus = -0.15
        case["final_score"] = round(
            issue_score * 0.30
            + case["fit_score"] * 0.35
            + float(case.get("remote_score", 0)) * 0.25
            + case["authority_score"] * 0.07
            + retrieval_bonus
            + constraint_bonus,
            4,
        )
    if (plan.get("fact_fingerprint") or {}).get("strict_direction"):
        prepared = sort_cases_by_authority(cases)
        return sorted(prepared, key=lambda case: (
            match_tier_order(case.get("match_tier", "weak")),
            int(case.get("authority_rank", 5)),
            -float(case.get("final_score") or 0),
        ))
    return sort_cases_by_authority(cases, constraints=constraints)


def _is_official_url(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == suffix or host.endswith("." + suffix) for suffix in _OFFICIAL_HOST_SUFFIXES)


def _is_public_archive(case: Dict[str, Any]) -> bool:
    if case.get("source_kind") == "wikisource":
        return True
    host = (urlsplit(str(case.get("source_url") or "")).hostname or "").lower()
    return any(host == item or host.endswith("." + item) for item in _WIKISOURCE_HOSTS)


def _archive_verification(case: Dict[str, Any]) -> Dict[str, Any]:
    """公开存档页在检索阶段已取到原文，不再重复联网；核验级别止于 public_archive。"""
    notes = ["网络公开裁判文书案例数据库公共存档页，检索时已取原文；属社区存档，非法院官方发布"]
    if case.get("body_fetched") is False:
        notes = ["网络公开裁判文书案例数据库公共存档页，本次只取到检索摘要（正文接口限流）；案号与争点命中句来自摘要，引用前请点开原文核对"]
    stale = case.get("cache_status") == "stale"
    if stale:
        notes = [f"公开存档正文来自既有缓存，抓取时间 {case.get('cached_at', '')}，本次未重新取得该正文"]
    return {
        "authority_status": "public_archive",
        "link_status": "stale_cache" if stale else "fetched_during_search",
        "identifier_match": bool(case.get("case_number") and case.get("body_fetched")),
        "holding_match": bool(case.get("holding") and case.get("body_fetched")),
        "status": "archived" if case.get("body_fetched") and case.get("case_number") and case.get("holding") else "unverified",
        "notes": notes,
    }


async def verify_case_source(case: Dict[str, Any], timeout: float = 6.0) -> Dict[str, Any]:
    url = str(case.get("source_url") or "")
    verification = {
        "authority_status": "official" if _is_official_url(url) else ("secondary" if url else "missing"),
        "link_status": "missing" if not url else "not_checked",
        "identifier_match": False,
        "holding_match": False,
        "status": "unverified",
        "notes": [],
    }
    if not url:
        verification["notes"].append("结果未提供原文链接")
        return verification
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.get(url, headers={"User-Agent": "legal-kb-source-verifier/1.0"})
            response.raise_for_status()
        verification["link_status"] = "reachable"
        visible = _compact(BeautifulSoup(response.text[:2_000_000], "lxml").get_text(" "))
        title = _compact(case.get("title", ""))
        number = _compact(case.get("case_number", ""))
        verification["identifier_match"] = bool(
            (number and number in visible) or (title and len(title) >= 6 and title in visible)
        )
        excerpt = _compact(case.get("matched_excerpt", ""))
        probes = [excerpt[:30], excerpt[30:60]] if len(excerpt) >= 30 else [excerpt]
        verification["holding_match"] = bool(excerpt and any(probe and probe in visible for probe in probes))
        if verification["authority_status"] == "official" and verification["identifier_match"] and verification["holding_match"]:
            verification["status"] = "verified"
        elif verification["identifier_match"] or verification["holding_match"]:
            verification["status"] = "partial"
            verification["notes"].append("页面可打开，但案号/案名与裁判依据尚未全部匹配")
        else:
            verification["notes"].append("页面可打开，但正文未匹配案号、案名或裁判依据")
    except (httpx.HTTPError, ValueError) as exc:
        verification["link_status"] = "unreachable"
        verification["notes"].append(f"原文链接暂不可核验：{type(exc).__name__}")
    return verification


def format_structured_case_markdown(cases: List[Dict[str, Any]], coverage: Dict[str, Any]) -> str:
    if not cases:
        return "未检得符合当前争点约束的可用案例。"
    lines = ["【争点感知、多路召回与来源核验结果】", ""]
    status_labels = {
        "verified": "已核验官方原文",
        "archived": "公开存档已核验",
        "partial": "部分核验",
        "unverified": "未核验",
    }
    source_labels = {
        "aluris": "法随·案例库 MCP",
        "wikisource": "网络公开裁判文书案例数据库（公开存档）",
        "yuandian": "元典案例库",
    }
    used = [source_labels.get(name, name) for name in (coverage.get("sources_used") or [])]
    if used:
        lines = [lines[0], "检索来源：" + "、".join(used), ""]
    if coverage.get("related_fallback"):
        lines.extend([
            "公开存档中未检得完全命中全部争点要素的案例，以下为部分相关候选，仅供检索参考，不足以单独作为裁判依据。",
            "",
        ])
    for index, case in enumerate(cases, 1):
        verification = case.get("verification") or {}
        constraint_label = {
            True: "筛选条件：命中",
            False: "筛选条件：未命中（" + "、".join(case.get("constraint_notes") or ["不符合指定层级/地域"]) + "）",
        }.get(case.get("constraint_hit"), "")
        status_text = status_labels.get(verification.get("status", "unverified"), verification.get("status", "unverified"))
        if case.get("body_fetched") is False:
            status_text = "公开存档摘要（未取正文）"
        if case.get("cache_status") == "stale":
            status_text += f"（缓存正文，抓取于 {case.get('cached_at', '')}）"
        lines.extend([
            f"## {index}. {case['title']}", "",
            f"权威顺序：{case.get('authority_order_label') or case_authority_level(case)[1]}  |  观点：{case['viewpoint']}  |  争点匹配：{case['issue_match']}  |  核验状态：{status_text}",
            f"类案层级：{case.get('match_tier', 'related')}  |  事实方向：{case.get('detected_direction', 'unknown')}  |  方向匹配：{case.get('direction_match', 'not_applicable')}",
            f"来源：{case.get('source') or '结果未提供'}  |  权威类型：{case.get('authority_type') or '结果未提供'}  |  案号：{case.get('case_number') or '结果未提供'}  |  法院：{case.get('court') or '结果未提供'}  |  年份：{case.get('year') or '结果未提供'}",
        ])
        if constraint_label:
            lines.append(constraint_label)
        if case.get("judgment_date"):
            lines.append(f"裁判日期：{case['judgment_date']}")
        lines.extend([
            "", "命中原文依据：", case.get("matched_excerpt") or "结果未提供", "",
            "裁判规则：", case.get("holding") or "结果未提供", "",
            f"原文链接：{case.get('source_url') or '结果未提供'}", "",
        ])
    missing = coverage.get("missing_viewpoints") or []
    if missing:
        lines.append("覆盖提示：未检得可识别的" + "、".join(missing) + "观点案例，不以一般性案例填充。")
    return "\n".join(lines).strip()


async def search_cases_structured(
    query: str,
    top_k: int = 6,
    *,
    verify_sources: bool = True,
    sources: Sequence[str] = CASE_SOURCE_MCP,
    query_plan: Dict[str, Any] | None = None,
    constraint_question: str | None = None,
    rank_issue_groups: Sequence[Sequence[str]] | None = None,
    case_providers: Sequence[str] = (),
) -> Dict[str, Any]:
    """执行多路召回，返回兼容 Markdown 和结构化案例。

    ``sources`` 决定召回层：``aluris``（法随 MCP）、``wikisource``（网络公开裁判文书案例数据库公开存档）、
    ``yuandian``（元典，需显式配置）。用户可以只选公开互联网，此时不触碰任何 MCP。
    ``constraint_question`` 可提供改写前的用户问题，保留明确的排他性范围和案号查询。
    ``rank_issue_groups`` 只分配已取得的公开正文位置，保持外部查询、向量批次和候选上限。
    """
    from .public_case_web import _CASE_NUMBER_RE
    from .public_case_discovery import _docket_key, supplied_document_urls
    from .public_case_planning import generic_case_plan

    # Only an explicitly authorized database search can omit the usual sources.
    normalized = () if case_providers and not sources else _normalize_case_sources(sources)
    scope_question = str(query if constraint_question is None else constraint_question).strip()
    docket = _docket_lookup(scope_question, _CASE_NUMBER_RE, allow_request_words=constraint_question is not None)
    if docket and constraint_question is not None:
        query = docket.group(0)
        query_plan = None
    if query_plan is not None:
        plan=query_plan
    elif normalized == CASE_SOURCE_PUBLIC:
        plan=dict(generic_case_plan(query),semantic_review=True,document_urls=supplied_document_urls(query))
    elif docket and constraint_question is not None:
        plan = generic_case_plan(query)
    else:
        plan=build_case_query_plan(query)
    explicit_constraints = _explicit_scope_constraints(scope_question)
    date_scope, unresolved_date_scope = _judgment_date_scope(scope_question)
    scope_warnings = (
        ["裁判日期条件存在歧义、冲突或缺少完整日期，本次未据此筛选。"]
        if unresolved_date_scope else []
    )
    unchanged_query = constraint_question is None or scope_question == str(query).strip()
    constraints = dict(plan.get("search_constraints") or {}) if unchanged_query and not docket else {}
    # The original scope clause has priority over mentions in the rest of the question
    # and over free-form retrieval rewrites. Procedural references in facts are soft.
    if explicit_constraints:
        constraints = explicit_constraints
    else:
        constraints.pop("procedures", None)
    if date_scope:
        constraints["judgment_date"] = date_scope
    plan = dict(plan, search_constraints=constraints)
    hard_scope = bool(explicit_constraints or (
        unchanged_query and plan.get("semantic_review") and ("wikisource" in normalized or case_providers)
        and (constraints.get("court_levels") or constraints.get("strict_regions"))
    ))
    per_query_k = max(2, min(int(top_k or 6), 6))
    parsed: List[Dict[str, Any]] = []
    errors = []
    retrieval_runs = []
    if "aluris" in normalized:
        results = await asyncio.gather(
            *(search_authoritative_cases(item["query"], per_query_k) for item in plan["queries"]),
            return_exceptions=True,
        )
        for item, result in zip(plan["queries"], results):
            if isinstance(result, Exception):
                errors.append({"query_id": item["id"], "message": str(result)})
                continue
            query_cases = parse_case_search_markdown(result, item["id"])
            retrieval_runs.append({
                "source": "aluris", "query_id": item["id"],
                "query": item["query"], "result_count": len(query_cases)
            })
            parsed.extend(query_cases)
    async def public_search():
        from .public_case_web import PublicCaseError, search_public_cases

        try:
            public_plan = dict(plan, source_budget=min(52, plan.get("source_budget", 60))) if case_providers else plan
            request = search_public_cases(public_plan, limit=10 if plan.get("semantic_review") else per_query_k + 1)
            # Leave time before the outer 65-second research deadline to merge
            # any database results already paid for, even if the web stalls.
            return await asyncio.wait_for(request, 58) if case_providers else await request
        except asyncio.TimeoutError:
            return {"cases": [], "retrieval_runs": [], "errors": [
                {"source": "wikisource", "message": "公开检索超时，保留其他来源结果"}
            ]}
        except (PublicCaseError, ValueError) as exc:
            return {"cases": [], "retrieval_runs": [], "errors": [
                {"source": "wikisource", "message": str(exc)}
            ]}

    jobs = [public_search()] if "wikisource" in normalized else []
    if case_providers:
        from .case_search_channels import search_case_databases
        jobs.append(search_case_databases(query, case_providers))
    for batch in await asyncio.gather(*jobs):
        retrieval_runs.extend(batch["retrieval_runs"])
        errors.extend(batch["errors"])
        for case in batch["cases"]:
            case["viewpoint"] = "neutral"  # General support/deny wording cannot determine stance on the user proposition.
            parsed.append(case)
    if "yuandian" in normalized and yuandian_enabled():
        # 元典可能按积分计费，只有用户同时配置 Key 和显式开关后才执行；每路最多10条。
        yuandian_results = await asyncio.gather(
            *(search_yuandian_cases(item["query"], per_query_k, item["id"]) for item in plan["queries"]),
            return_exceptions=True,
        )
        for item, result in zip(plan["queries"], yuandian_results):
            if isinstance(result, Exception):
                errors.append({"query_id": item["id"], "source": "yuandian", "message": str(result)})
                continue
            retrieval_runs.append({
                "source": "yuandian", "query_id": item["id"],
                "query": item["query"], "result_count": len(result),
            })
            for case in result:
                combined = "\n".join((case.get("title", ""), case.get("factual_summary", "")))
                case["viewpoint"] = _infer_viewpoint(combined)
            parsed.extend(result)
    if not parsed and errors and "aluris" in normalized:
        raise AlurisMCPError(errors[0]["message"] or "法随案例库检索失败")

    leads = [c for c in parsed if c.get("source_kind") in {"wikisource", "public_web"} and
             (c.get("body_fetched") is not True or not c.get("case_number") or not c.get("holding"))]
    parsed = [c for c in parsed if c not in leads]
    ranked = rank_cases(deduplicate_cases(parsed), plan)
    if "wikisource" in normalized:
        ranked.sort(key=lambda c: ({"direct": 0, "related": 1, "weak": 2}.get(c.get("issue_match"), 3), -c.get("final_score", 0)))
    scoped = ranked
    scoped_out = []
    unresolved_date_count = 0
    if hard_scope or date_scope:
        scoped = []
        for case in ranked:
            if hard_scope and not case.get("constraint_hit"):
                scoped_out.append(dict(case, lead_reason="outside_requested_scope"))
                continue
            if date_scope:
                judgment_date = _calendar_date(str(case.get("judgment_date") or ""))
                if not judgment_date:
                    unresolved_date_count += 1
                    scoped_out.append(dict(
                        case, lead_reason="unverified_judgment_date",
                        constraint_notes=["来源未提供可核对的完整裁判日期"],
                    ))
                    continue
                if judgment_date < date_scope.get("from", judgment_date) or judgment_date > date_scope.get("through", judgment_date):
                    scoped_out.append(dict(
                        case, lead_reason="outside_requested_scope", constraint_notes=["裁判日期不在指定范围内"],
                    ))
                    continue
                case["constraint_hit"] = True
                case["constraint_match"] = "met"
            scoped.append(case)
    if docket:
        docket_number = _docket_key(docket.group(0))
        scoped = [case for case in scoped if _docket_key(str(case.get("case_number") or "")) == docket_number]
        leads = [case for case in leads if _docket_key(str(case.get("case_number") or "")) == docket_number]
    database_leads = [c for c in scoped if c.get("source_kind") == "case_mcp" and not c.get("body_fetched")]
    scoped = [c for c in scoped if c.get("source_kind") != "case_mcp" or c.get("body_fetched")]
    # 弱相关结果不进入最终卡片；若全弱则返回空数组，避免用一般案例填充争点。
    allowed_matches = {"direct"} if plan.get("strict_issue_match") else {"direct", "related"}
    eligible = [case for case in scoped if case["issue_match"] in allowed_matches]
    if plan.get("semantic_review") and ("wikisource" in normalized or case_providers):
        # Lexical scores rank candidates; only grounded semantic assessment can
        # establish a match. Never discard a paraphrased judgment before review.
        eligible = [c for c in scoped if c.get("body_fetched") and c.get("case_number") and c.get("holding")]
    hybrid_diagnostics=None
    if plan.get("semantic_review") and eligible:
        from .case_hybrid import hybrid_rank
        from functools import partial
        path_queries=[dict(p,context=' '.join(plan.get('context_terms',[])[:1])) for p in plan.get('research_paths',[])]
        eligible,hybrid_diagnostics=await asyncio.get_running_loop().run_in_executor(None,partial(hybrid_rank,query,eligible,paths=path_queries))
    limit = max(1, min(int(top_k or 6), 24 if plan.get("semantic_review") else 10))
    if hybrid_diagnostics and (hybrid_diagnostics.get("vector_available") or hybrid_diagnostics.get("path_channels")):
        from .case_hybrid import hybrid_shortlist
        selected = hybrid_shortlist(eligible, limit)
    else:
        if not hard_scope and (constraints.get("court_levels") or constraints.get("strict_regions")):
            eligible.sort(key=lambda case: not case.get("constraint_hit"))
        selected = eligible[:limit]
    if rank_issue_groups and not docket and "wikisource" in normalized and selected:
        from .case_hybrid import balance_case_issues

        if plan.get('material_issues'):
            from .case_material_research import material_shortlist
            selected = await asyncio.get_running_loop().run_in_executor(
                None, material_shortlist, eligible, selected, limit, plan)
        else:
            selected = balance_case_issues(eligible, selected, limit, rank_issue_groups)
    related_fallback = False
    if not selected and "wikisource" in normalized and not plan.get("strict_issue_match") and not docket:
        # 公开存档按标题命中，召回面窄于权威库；严格争点筛选若全军覆没，
        # 退回“部分相关”候选并显式标注，避免用户只看到“未检得”。
        related_candidates = [
            case for case in scoped if case.get("issue_match") in {"direct", "related"}
        ][:min(2, limit)]
        if related_candidates:
            selected = related_candidates
            related_fallback = True
    if verify_sources and selected:
        pending = [case for case in selected if not _is_public_archive(case) and case.get("source_kind") not in {"public_web", "case_mcp"}]
        verified = await asyncio.gather(*(verify_case_source(case) for case in pending)) if pending else []
        by_identity = {id(case): verification for case, verification in zip(pending, verified)}
        for case in selected:
            if case.get("source_kind") == "case_mcp":
                case["verification"] = {
                    "authority_status": "secondary", "link_status": "not_checked",
                    "identifier_match": True, "holding_match": True, "status": "partial",
                    "notes": ["已取得同案详情说理节选，未独立核对原站和生效状态"],
                }
                continue
            if case.get("indexed_copy"):
                case["verification"] = {
                    "authority_status": "secondary", "link_status": "indexed_copy",
                    "identifier_match": True, "holding_match": True, "status": "partial",
                    "notes": ["仅核对公开索引留存的带落款正文，未复核原站及生效状态"],
                }
                continue
            case["verification"] = by_identity.get(id(case)) or (_archive_verification(case) if _is_public_archive(case) else {
                "authority_status": "official" if _is_official_url(case.get("source_url", "")) else "secondary",
                "link_status": "fetched_during_search", "identifier_match": True, "holding_match": True,
                "status": "partial", "notes": ["已读取网页裁判文字；尚未独立核验发布身份及生效状态"]})
    else:
        for case in selected:
            case["verification"] = _archive_verification(case) if _is_public_archive(case) else {
                "authority_status": "official" if _is_official_url(case.get("source_url", "")) else "unknown",
                "link_status": "not_checked",
                "identifier_match": False,
                "holding_match": False,
                "status": "unverified",
                "notes": ["本次请求未执行链接核验"],
            }

    counts = {"support": 0, "oppose": 0, "neutral": 0}
    for case in selected:
        counts[case["viewpoint"]] = counts.get(case["viewpoint"], 0) + 1
    coverage = {
        "counts": counts,
        "sources_used": [*normalized, *case_providers],
        "retrieval_sources": sorted({r.get("source", "unknown") for r in retrieval_runs}),
        "missing_viewpoints": [label for key, label in (("support", "支持"), ("oppose", "反对")) if counts.get(key, 0) == 0],
        "candidate_count": len(ranked),
        "selected_count": len(selected),
        "constraint_eligible": bool(date_scope) or any(constraints.get(key) for key in ("court_levels", "strict_regions", "procedures")),
        "constraint_hit_count": sum(bool(case.get("constraint_hit")) for case in selected),
        "outside_requested_scope_count": len(scoped_out) - unresolved_date_count,
        "judgment_date_scope": bool(date_scope),
        "unverified_judgment_date_count": unresolved_date_count,
        "related_fallback": related_fallback,
    }
    metrics = {
        "direct_issue_rate": round(
            sum(case["issue_match"] == "direct" for case in selected) / len(selected), 4
        ) if selected else 0.0,
        "official_source_rate": round(
            sum((case.get("verification") or {}).get("authority_status") == "official" for case in selected) / len(selected), 4
        ) if selected else 0.0,
        "verified_source_rate": round(
            sum((case.get("verification") or {}).get("status") == "verified" for case in selected) / len(selected), 4
        ) if selected else 0.0,
        "public_archive_rate": round(
            sum((case.get("verification") or {}).get("authority_status") == "public_archive" for case in selected) / len(selected), 4
        ) if selected else 0.0,
        "opposing_viewpoint_covered": bool(counts.get("support") and counts.get("oppose")),
        "constraint_hit_rate": round(
            sum(bool(case.get("constraint_hit")) for case in selected) / len(selected), 4
        ) if selected else 0.0,
    }
    for case in selected:
        case.pop("raw_markdown", None)
    from .public_web_search import evidence_excerpt
    for case in selected:
        if case.get("source_kind") in {"wikisource", "public_web"}:
            terms = [t for g in plan.get("required_term_groups", []) for t in g]
            case["holding_original"] = case.get("holding", "")
            case["holding"] = evidence_excerpt(case.get("holding", ""), terms, 9000 if plan.get("semantic_review") else 5000)
    result = format_structured_case_markdown(selected, coverage)
    if errors:
        result += "\n\n检索限制：" + "；".join(str(e.get("message", "")) for e in errors[:3])
    if not selected and errors and not normalized:
        pass
    elif not selected and errors and "aluris" not in normalized:
        result = (
            "本次公开互联网检索未获得可用的直接相关裁判。部分检索或正文读取未完成（"
            + "；".join(str(item.get("message") or "") for item in errors[:3])
            + "）。这不代表相关案例不存在。请稍后重试或提供候选原文链接。"
        )
    if scope_warnings:
        result += "\n\n" + "；".join(scope_warnings)
    return {
        "candidate_audit": [{"case_number":c.get("case_number",""),"title":c.get("title",""),"selected":any(c is item for item in selected),"path_scores":c.get("retrieval_scores",{}).get("paths",{})} for c in ranked[:64]] if plan.get("semantic_review") else [],
        "hybrid_retrieval": hybrid_diagnostics,
        "database_leads": database_leads,
        "leads": [
            {"title": c.get("title"), "source_url": c.get("source_url"), "body_fetched": c.get("body_fetched"),
             "reason": c.get("lead_reason", "unverified_body"), "constraint_notes": c.get("constraint_notes", [])}
            for c in (scoped_out + leads)[:10]
        ],
        "query_plan": plan,
        "cases": selected,
        "coverage": coverage,
        "scope_warnings": scope_warnings,
        "metrics": metrics,
        "errors": errors,
        "result": result,
        "retrieval_runs": retrieval_runs,
    }

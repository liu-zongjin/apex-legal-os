"""Orchestrate Explore legal searches and persist their reproducible conditions."""

from __future__ import annotations

import asyncio
import datetime
import json
import re
import sqlite3
import unicodedata
from typing import Any, Callable

from fastapi import HTTPException, Request

from .explore_article import (
    _ARTICLE_TITLE_HINTS,
    _EXPLORE_PUBLICATION_TZ,
    _is_knowledge_ready_article,
    classify_by_body,
    fetch_article_body,
)
from .explore_sources import (
    _has_wechat_source_proof,
    fetch_wechat_search_fallback,
    fetch_with_httpx,
    fetch_with_playwright,
    load_search_sources,
)


_EXPLORE_HISTORY_QUERY_KEY = "__explore_query__"
_EXPLORE_HISTORY_COVERAGE_KEY = "__explore_coverage__"


def _expand_topic_groups(value: str) -> list[tuple[str, ...]]:
    if not isinstance(value, str) or len(value) > 120:
        raise HTTPException(status_code=400, detail="检索主题最多120个字符")
    normalized = unicodedata.normalize("NFKC", value).strip().casefold()
    groups = list(dict.fromkeys(
        tuple(re.findall(r"[^\s\"“”《》]+", group))
        for group in re.split(r"[,、;\n]+", normalized)
    ))
    groups = [group for group in groups if group]
    if value.strip() and not groups:
        raise HTTPException(status_code=400, detail="请输入有效的检索主题")
    if len(groups) > 8 or any(len(group) > 8 for group in groups):
        raise HTTPException(status_code=400, detail="最多输入8组主题，每组最多8个词")
    return groups


def _expand_topic_score(groups: list[tuple[str, ...]], title: str, text: str = "") -> int:
    title = unicodedata.normalize("NFKC", title).casefold()
    if any(all(term in title for term in group) for group in groups):
        return 2
    combined = title + " " + unicodedata.normalize("NFKC", text).casefold()
    return int(any(all(term in combined for term in group) for group in groups))


def _expand_saved_articles(conn, items: list[dict]) -> None:
    urls = list(dict.fromkeys(item["url"] for item in items if isinstance(item.get("url"), str) and item["url"]))
    saved = {}
    if urls:
        placeholders = ",".join("?" for _ in urls)
        saved = dict(conn.execute(
            f"SELECT source_url, MAX(id) FROM articles WHERE source_url IN ({placeholders}) GROUP BY source_url", urls
        ).fetchall())
    for item in items:
        url = item.get("url")
        article_id = saved.get(url) if isinstance(url, str) else None
        if article_id:
            item["article_id"] = article_id
        else:
            item.pop("article_id", None)


async def search(
    request: Request, *, get_db: Callable[[], Any], extract_text_with_structure: Callable[[Any], str],
) -> dict:
    """
    检索指定时间范围内权威来源发布的指定领域相关文章。
    返回最多100条结果，并返回各来源的抓取诊断。
    支持参数：
    - domains: 专业领域列表
    - sources: 来源名称列表（空则使用所有来源）
    - days: 近N天（如 3, 7, 30）
    - date_from: 自定义起始日期（YYYY-MM-DD）
    - date_to: 自定义结束日期（YYYY-MM-DD）
    - query: 可选主题。空格连接共现词，逗号或顿号分隔备选主题。
    """
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="请求格式错误")

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="请求格式错误")
    raw_query = body.get("query")
    if raw_query is None:
        raw_query = ""
    topic_groups = _expand_topic_groups(raw_query)
    query = raw_query.strip()

    domains = body.get("domains", [])
    sources_filter = body.get("sources", [])
    req_keywords = body.get("keywords", {})
    if (not isinstance(domains, list) or not all(isinstance(d, str) for d in domains)
            or not isinstance(sources_filter, list) or not all(isinstance(s, str) for s in sources_filter)
            or not isinstance(req_keywords, dict) or any(
                not isinstance(domain, str)
                or domain in {_EXPLORE_HISTORY_QUERY_KEY, _EXPLORE_HISTORY_COVERAGE_KEY}
                or not domain.strip()
                or not isinstance(terms, list)
                or not all(isinstance(term, str) and term.strip() for term in terms)
                for domain, terms in req_keywords.items()
            )):
        raise HTTPException(status_code=400, detail="检索来源、领域或关键词格式无效")
    if any(not value.strip() for value in sources_filter):
        raise HTTPException(status_code=400, detail="来源名称不能为空")
    domains = list(dict.fromkeys(domain.strip() for domain in domains if domain.strip()))
    sources_filter = list(dict.fromkeys(source.strip() for source in sources_filter))
    if not domains and not topic_groups:
        raise HTTPException(status_code=400, detail="请输入检索主题，或选择一个专业领域")

    days = body.get("days")
    date_from = body.get("date_from")
    date_to = body.get("date_to")

    today = datetime.datetime.now(_EXPLORE_PUBLICATION_TZ).date()
    if date_from not in (None, "") or date_to not in (None, ""):
        if date_from in (None, "") or date_to in (None, ""):
            raise HTTPException(status_code=400, detail="请选择完整的起止日期")
        try:
            start_date = datetime.datetime.strptime(date_from, "%Y-%m-%d").date()
            end_date = datetime.datetime.strptime(date_to, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="日期格式错误，请使用 YYYY-MM-DD 格式")
        if end_date < start_date:
            raise HTTPException(status_code=400, detail="结束日期须晚于或等于开始日期")
        date_from, date_to = start_date.isoformat(), end_date.isoformat()
        days = None
        date_range_label = f"检索范围：{date_from} ~ {date_to}"
    else:
        if days in (None, ""):
            days = 3
        elif isinstance(days, str) and re.fullmatch(r"[0-9]{1,4}", days.strip()):
            days = int(days)
        elif type(days) is not int:
            raise HTTPException(status_code=400, detail="检索天数无效")
        if not 1 <= days <= 3650:
            raise HTTPException(status_code=400, detail="检索天数应在1至3650天内")
        start_date, end_date = today - datetime.timedelta(days=days), today
        day_names = {3: "三天", 7: "七天", 30: "一个月"}
        date_range_label = f"检索近{day_names.get(days, str(days) + '天')}：{start_date.isoformat()} ~ {end_date.isoformat()}"

    persist_history = body.get("_persist_history") is not False

    # 领域关键词映射（扩充版）
    DOMAIN_KEYWORDS = {
        "建设工程": [
            "建设工程", "施工合同", "建筑施工", "工程监理", "招投标", "工程造价",
            "工程款", "施工单位", "建筑工程", "竣工验收", "分包合同", "总承包",
            "EPC", "PPP", "实际施工人", "发包人", "承包人", "总承包人",
            "工程转包", "违法分包", "挂靠", "资质", "监理合同", "施工合同",
            "工程质量", "工期", "停工", "工程款优先权", "建设工程合同"
        ],
        "破产": [
            "破产", "重整", "清算", "债权申报", "债权人会议", "债务人", "破产程序", "管理人",
            "破产清算", "破产重整", "和解", "取回权", "破产债权", "破产财产", "别除权", "撤销权",
            "破产费用", "共益债务", "债权人委员会", "破产申请", "破产受理", "宣告破产",
            "债权清偿", "债务人财产", "破产宣告", "重整计划", "和解协议"
        ],
        "财税": [
            "税务", "税收", "企业所得税", "个人所得税", "增值税", "消费税", "土地增值税",
            "税务稽查", "税务筹划", "发票管理", "印花税", "房产税", "土地使用税", "税务处理",
            "税务处罚", "偷税", "逃税", "避税", "税务代理", "纳税申报", "税务登记",
            "税务稽查", "税务争议", "税务行政复议"
        ],
        "公司与股权": [
            "股权", "股份", "股东", "董事会", "上市公司", "公司法", "股东大会",
            "股权转让", "股权激励", "注册资本", "公司章程", "公司治理", "公司设立", "公司注销",
            "公司合并", "公司分立", "公司解散", "公司清算", "关联交易", "同业竞争",
            "公司决议", "股东会", "董事会", "公司借贷", "公司担保"
        ],
        "土地与房产": [
            "土地", "房产", "房地产", "宅基地", "征地", "拆迁", "土地使用权", "土地出让",
            "商品房", "不动产", "物业管理", "租赁", "房屋买卖", "房产证", "土地承包",
            "农用地", "建设用地", "土地征收", "土地流转", "小产权房", "安置房",
            "土地管理", "耕地保护", "土地利用"
        ],
        "城市更新": [
            "城市更新", "旧改", "棚改", "城中村", "改造", "拆迁安置", "三旧改造", "微改造",
            "集体土地", "拆迁补偿", "征拆补偿", "土地整备", "旧村庄改造", "旧厂房改造",
            "旧城镇改造", "村改", "留用地", "安置补偿", "拆赔比", "城中村改造",
            "城市更新办法", "旧城改造"
        ],
        "民事诉讼程序": [
            "民事", "诉讼", "立案", "审理", "判决", "执行", "仲裁", "调解", "一审", "二审",
            "再审", "上诉", "管辖", "证据", "送达", "保全", "会议纪要", "举证", "质证",
            "证人出庭", "鉴定", "勘验", "诉讼时效", "诉讼请求", "反诉", "第三人",
            "缺席判决", "财产保全", "行为保全", "先予执行", "强制执行", "执行异议",
            "民事诉讼", "民事案件", "民事判决", "民事执行"
        ],
        "行政诉讼程序": [
            "行政复议", "行政诉讼", "行政处罚", "行政许可", "行政强制", "行政赔偿",
            "政府信息公开", "行政行为", "行政主体", "抽象行政行为", "具体行政行为",
            "行政登记", "行政确认", "行政裁决", "行政收费", "红头文件",
            "行政诉讼", "行政案件", "行政判决", "行政复议决定"
        ],
        "刑民交叉": [
            "刑民交叉", "刑事附带民事", "先刑后民", "先民后刑", "刑民并行", "经济犯罪",
            "合同诈骗", "非法吸收公众存款", "集资诈骗", "挪用资金", "职务侵占",
            "非法经营", "组织领导传销", "洗钱", "信用卡诈骗", "票据诈骗",
            "刑事犯罪", "刑事责任", "刑事案件", "刑事判决"
        ],
    }

    keywords_map = {domain: list(dict.fromkeys(term.strip() for term in terms))
                    for domain, terms in req_keywords.items()}
    unresolved = [domain for domain in domains if domain not in keywords_map]
    if unresolved:
        with get_db() as conn:
            for domain in unresolved:
                rows = conn.execute(
                    "SELECT keyword, source FROM expand_domain_keywords WHERE domain=? ORDER BY id",
                    (domain,),
                ).fetchall()
                excluded = {row["keyword"] for row in rows if row["source"] == "excluded"}
                custom = [row["keyword"] for row in rows if row["source"] != "excluded" and row["keyword"]]
                candidates = custom or DOMAIN_KEYWORDS.get(domain, [domain])
                keywords_map[domain] = [term for term in candidates if term not in excluded]

    # A selected field is evaluated independently of unrelated classifications.
    classification_keywords = (
        {domain: keywords_map[domain] for domain in domains}
        if domains else {**DOMAIN_KEYWORDS, **keywords_map}
    )

    def matches_domain(title: str, text: str = "", target_domain: str = "") -> str:
        """检查标题/摘要是否匹配指定领域"""
        combined = (title + " " + text).lower()
        return target_domain if any(kw.lower() in combined for kw in keywords_map.get(target_domain, [])) else ""

    all_results = []
    source_stats = {}
    body_fetch_slots = asyncio.Semaphore(16)

    async def fetch_candidate_body(url: str) -> dict:
        async with body_fetch_slots:
            return await fetch_article_body(url, extract_text_with_structure=extract_text_with_structure)

    source_map = load_search_sources(get_db)

    async def fetch_source(src):
        """
        抓取来源列表页 → 正文质量验证 → 领域复核 → 日期过滤。
        2026-04-30 重构核心逻辑：
        1. 遍历来源URL，合并去重
        2. 宽松预筛：标题命中领域关键词 OR 含通用法律词汇
        3. 正文抓取（扩展到30条，增加覆盖率）
        4. 正文质量验证：字符数≥300 且 非新闻稿（见 _is_news_style）
        5. 领域复核（classify_by_body）
        6. 日期覆盖 + 区间过滤
        """
        stats = {
            "source": src.get("name", ""),
            "candidates": 0,
            "preMatched": 0,
            "fetched": 0,
            "matched": 0,
            "sourceOnly": 0,
            "listFailures": 0,
            "listChecked": 0,
            "rejected": {},
            "status": "ok",
        }
        source_stats[src.get("name", "")] = stats
        try:
            # ── 阶段0：从所有URL抓取列表，合并去重 ──
            all_items = []
            seen_item_urls = set()
            if src.get("content_type") != "wechat_official":
                for list_url in src.get("urls", []):
                    url_items = await fetch_with_httpx(list_url, max_items=60)
                    if src["use_playwright"] and not url_items:
                        rendered_items = await fetch_with_playwright(list_url, max_items=60)
                        if rendered_items is not None:
                            url_items = rendered_items
                    if url_items is None:
                        stats["listFailures"] += 1
                        continue
                    stats["listChecked"] += 1
                    for item in url_items:
                        u = item.get('url', '').strip().rstrip('/')
                        if u and u not in seen_item_urls:
                            seen_item_urls.add(u)
                            all_items.append(item)

            if src.get("content_type") == "wechat_official":
                fallback_items = await fetch_wechat_search_fallback(
                    src, max_items=36, domains=domains, keywords_map=keywords_map, topic_groups=topic_groups,
                )
                stats["listFailures"] += int(fallback_items is None)
                stats["listChecked"] += int(fallback_items is not None)
                for item in fallback_items or []:
                    u = item.get('url', '').strip().rstrip('/')
                    if u and u not in seen_item_urls:
                        seen_item_urls.add(u)
                        all_items.append(item)
                print(f"[knowledge-expand] wechat candidates {src.get('name')}: {len(all_items)}")

            stats["candidates"] = len(all_items)
            if not all_items:
                stats["status"] = "failed" if not stats["listChecked"] else "no_candidates"
                if src.get("content_type") == "wechat_official":
                    print(f"[knowledge-expand] no wechat candidates: {src.get('name')}")
                return []

            # ── 阶段1：预筛 ──
            GENERIC_LAW_KEYWORDS = [
                "判决", "裁定", "法院", "案件", "审判", "执行", "法律", "司法",
                "条例", "规定", "通知", "解释", "意见", "决定", "办法", "规范",
                "诉讼", "仲裁", "律师", "合同", "权益", "纠纷", "赔偿", "损害",
            ]

            pre_matched = []
            for item in all_items:
                title = item.get('title', '')
                search_text = f"{title} {item.get('search_proof', '')}"
                # 1. 优先：命中选定领域关键词
                hit_domain = None
                for domain in domains:
                    if matches_domain(search_text if src.get("content_type") == "wechat_official" else title, target_domain=domain):
                        hit_domain = domain
                        break
                topic_hint = _expand_topic_score(topic_groups, title, item.get('search_proof', '')) if topic_groups else 0
                if hit_domain or topic_hint:
                    item['source'] = src["name"]
                    item['content_type'] = src.get("content_type", "")
                    item['list_date'] = item.get('date', '')
                    item['pre_domain'] = hit_domain or ''
                    item['_topic_hint'] = topic_hint
                    pre_matched.append(item)
                    continue

                # 2. 次之：含通用法律词汇（降级信任）
                title_lower = search_text.lower() if src.get("content_type") == "wechat_official" else title.lower()
                legal_title = any(word in title_lower for word in GENERIC_LAW_KEYWORDS)
                if legal_title or (topic_groups and any(word in title for word in _ARTICLE_TITLE_HINTS)):
                    item['source'] = src["name"]
                    item['content_type'] = src.get("content_type", "")
                    item['list_date'] = item.get('date', '')
                    item['pre_domain'] = ''
                    pre_matched.append(item)

            if not pre_matched:
                stats["status"] = "no_relevant_candidates"
                if src.get("content_type") == "wechat_official":
                    print(f"[knowledge-expand] no wechat pre-match: {src.get('name')} candidates={len(all_items)}")
                return []

            stats["preMatched"] = len(pre_matched)

            # ── 阶段2：先抓时间范围内的候选，再抓日期未知项 ──
            # 列表页并不总按发布时间排序；旧逻辑直接截前30条，较新的文章可能根本
            # 没有进入正文抓取。已知过期项排在最后，但仍保留作正文日期纠错兜底。
            def candidate_priority(item):
                raw = (item.get('list_date') or item.get('date') or '')[:10]
                try:
                    candidate_date = datetime.date.fromisoformat(raw)
                    freshness = 2 if start_date <= candidate_date <= end_date else 0
                except ValueError:
                    freshness, candidate_date = 1, datetime.date.min
                return (freshness, item.get('_topic_hint', 0), candidate_date)

            pre_matched.sort(key=candidate_priority, reverse=True)
            fetch_limit = 36 if src.get("content_type") == "wechat_official" else 40
            if topic_groups:
                to_fetch = []
                body_budget = 14
                for item in pre_matched:
                    if not item.get('_topic_hint'):
                        if body_budget == 0:
                            continue
                        body_budget -= 1
                    to_fetch.append(item)
                    if len(to_fetch) == fetch_limit:
                        break
            else:
                to_fetch = pre_matched[:fetch_limit]
            stats["fetched"] = len(to_fetch)
            body_results = await asyncio.gather(
                *[fetch_candidate_body(it['url']) for it in to_fetch],
                return_exceptions=True
            )

            matched = []
            reject_stats = {"no_body": 0, "provenance": 0, "proof": 0, "low_quality": 0, "article_quality": 0, "domain": 0, "date": 0, "topic": 0}
            for i, item in enumerate(to_fetch):
                body_data = body_results[i] if not isinstance(body_results[i], Exception) else {}
                body_date = body_data.get('date', '')
                body_text = body_data.get('body_text', '')
                body_title = body_data.get('body_title', '')
                item['_resolved_date'] = body_date or item.get('list_date', '')
                body_text_from_search = False
                if src.get("content_type") == "wechat_official":
                    search_proof = re.sub(r"\s+", " ", item.get("search_proof", "") or "").strip()
                    antispider_text = f"{body_title} {body_text[:800]}"
                    if (
                        (not body_text or len(body_text) < 450 or "此验证码用于确认" in antispider_text or "VerifyCode" in antispider_text)
                        and len(search_proof) >= 60
                    ):
                        body_text = f"{item.get('title', '')}\n\n{search_proof}"
                        body_title = body_title or item.get('title', '')
                        body_text_from_search = True
                if not body_text:
                    reject_stats["no_body"] += 1
                    continue
                # 从正文中提取作者信息（用于添加到知识库时保持排版）
                body_author = body_data.get('author', '')
                if not body_author:
                    author_match = re.search(r'作者[:：]\s*([^\s，,。.]+)', body_text[:500])
                    if author_match:
                        body_author = author_match.group(1).strip()

                # 用正文标题覆盖列表标题
                if body_title and len(body_title) > len(item.get('title', '')):
                    item['title'] = body_title

                # 即使正文随后因篇幅/版式门槛未通过，也保留正文分类结果，供检索页
                # 的“来源已核验”候选使用；这不会绕过最终入库时的正文校验。
                item['_body_domains'] = classify_by_body(body_text, item.get('title', ''), classification_keywords)

                if src.get("content_type") == "wechat_official":
                    account_hint = (src.get("account_query") or "").strip()
                    provenance_text = f"{item.get('title', '')} {body_title} {body_text[:1500]} {item.get('search_proof', '')}"
                    if account_hint and account_hint not in provenance_text:
                        reject_stats["provenance"] += 1
                        item['_deny_source_only'] = True
                        continue
                    weak_wechat_proof = False
                    if item.get("wechat_source_proof_required"):
                        if not _has_wechat_source_proof(provenance_text, account_hint):
                            weak_wechat_proof = True
                    low_quality_markers = [
                        "商品货号", "当前库存", "马上购买", "加入收藏",
                        "顾客评分", "图书评论", "发表评价",
                        "����", "ͷ����", "�й�",
                    ]
                    if any(marker in body_text[:2500] for marker in low_quality_markers):
                        reject_stats["low_quality"] += 1
                        item['_deny_source_only'] = True
                        continue

                if topic_groups:
                    item['_topic_body_score'] = _expand_topic_score(topic_groups, item.get('title', ''), body_text)
                    if not item['_topic_body_score']:
                        reject_stats["topic"] += 1
                        continue
                if body_text_from_search:
                    reject_stats["no_body"] += 1
                    continue

                # ── 阶段3：正文质量验证 ──
                title_for_check = item.get('title', '')
                if not _is_knowledge_ready_article(
                    title_for_check,
                    body_text,
                    item.get('content_type', '')
                ):
                    if src.get("content_type") == "wechat_official":
                        generic_hits = sum(1 for kw in GENERIC_LAW_KEYWORDS if kw in (title_for_check + body_text[:2000]))
                        if len(body_text) < 600 or generic_hits < 2:
                            reject_stats["article_quality"] += 1
                            continue
                    else:
                        reject_stats["article_quality"] += 1
                        continue

                # ── 日期覆盖策略 ──
                final_date = body_date if body_date else item.get('list_date', '')
                item['date'] = final_date

                # ── 正文领域复核 ──
                body_domains = item['_body_domains']
                if topic_groups and not domains:
                    item['domain'] = body_domains[0] if body_domains else ''
                elif body_domains:
                    matched_domains = [d for d in body_domains if d in domains]
                    if matched_domains:
                        item['domain'] = matched_domains[0]
                    elif item.get('pre_domain'):
                        item['domain'] = item['pre_domain']
                    else:
                        reject_stats["domain"] += 1
                        continue
                elif item.get('pre_domain'):
                    item['domain'] = item['pre_domain']
                else:
                    reject_stats["domain"] += 1
                    continue

                # ── 日期过滤 ──
                date_str = item.get('date', '')
                if src.get("content_type") == "wechat_official" and item.get("wechat_source_proof_required") and weak_wechat_proof and not date_str:
                    reject_stats["proof"] += 1
                    continue
                if not date_str or not (start_date.isoformat() <= date_str <= end_date.isoformat()):
                    reject_stats["date"] += 1
                    continue

                # ── 核心修复：将预抓的正文和作者存入 item ──
                # 前端 addToKB 传给 submit_url 的 content，跳过后端重复抓取
                # 保证排版与手动添加链接完全一致
                item['body_text'] = body_text
                item['author'] = body_author
                item['verification_level'] = 'content_verified'
                item.pop('_body_domains', None)
                item.pop('_resolved_date', None)

                matched.append(item)

            # ── 阶段5：保留“来源与发布日期已验证”的高可信候选 ──
            # 权威站点经常临时限制正文访问，旧逻辑会把标题、发布日期、原文链接均已
            # 验证的内容全部丢弃。检索页应先展示这些候选；真正加入知识库时仍会再次
            # 抓取正文，因此不会降低入库质量。
            matched_urls = {m.get('url', '').split('#')[0].rstrip('/') for m in matched}
            source_only_count = 0
            for item in to_fetch:
                normalized_url = item.get('url', '').split('#')[0].rstrip('/')
                fallback_domains = [
                    d for d in (item.get('_body_domains') or []) if d in domains
                ]
                fallback_domain = item.get('pre_domain') or (fallback_domains[0] if fallback_domains else '')
                if not normalized_url or normalized_url in matched_urls or item.get('_deny_source_only'):
                    continue
                if topic_groups:
                    if not item.get('_topic_body_score', item.get('_topic_hint', 0)):
                        continue
                    if domains and not fallback_domain:
                        continue
                    fallback_domain = fallback_domain or next(iter(item.get('_body_domains') or []), '')
                elif not fallback_domain:
                    continue
                list_date = (
                    item.get('_resolved_date') or item.get('list_date') or item.get('date') or ''
                )[:10]
                if not list_date or not (start_date.isoformat() <= list_date <= end_date.isoformat()):
                    continue
                fallback_item = dict(item)
                fallback_item['date'] = list_date
                fallback_item['domain'] = fallback_domain
                fallback_item['body_text'] = ''
                fallback_item['author'] = ''
                fallback_item.pop('_body_domains', None)
                fallback_item.pop('_resolved_date', None)
                fallback_item['verification_level'] = 'source_verified'
                matched.append(fallback_item)
                matched_urls.add(normalized_url)
                source_only_count += 1

            if src.get("content_type") == "wechat_official":
                print(f"[knowledge-expand] wechat matched {src.get('name')}: {len(matched)} reject={reject_stats}")
            stats["matched"] = len(matched)
            stats["sourceOnly"] = source_only_count
            stats["rejected"] = reject_stats
            if not matched:
                stats["status"] = "all_filtered"
            return matched
        except Exception as exc:
            stats["status"] = "failed"
            stats["error"] = type(exc).__name__
            print(f"[knowledge-expand] source failed {src.get('name')}: {type(exc).__name__}: {exc}")
            return []

    # 根据来源过滤器筛选来源
    if sources_filter:
        legacy_wechat_names = {
            "最高人民法院微信公众号", "最高人民检察院微信公众号", "司法部微信公众号",
            "中国普法微信公众号", "人民法院报微信公众号", "检察日报微信公众号"
        }
        known_names = {source["name"] for source in source_map}
        wechat_name = next(source["name"] for source in source_map if source["id"] == "wechat_sogou")
        sources_filter = list(dict.fromkeys(
            wechat_name if name in legacy_wechat_names and name not in known_names else name
            for name in sources_filter
        ))
        filtered_sources = [s for s in source_map if s["name"] in sources_filter]
    else:
        filtered_sources = source_map

    # 并行抓取所有来源
    results_by_source = await asyncio.gather(*[fetch_source(s) for s in filtered_sources])

    for source_results in results_by_source:
        all_results.extend(source_results)

    # 同一原文出现在多个列表时，保留取得正文的结果。
    by_url = {}
    for r in all_results:
        url_key = r.get('url', '').strip().rstrip('/')
        previous = by_url.get(url_key)
        if url_key and (previous is None or (
            r["verification_level"] == "content_verified" and previous["verification_level"] != "content_verified"
        )):
            by_url[url_key] = r

    final_results = sorted(by_url.values(), key=lambda item: item["date"], reverse=True)[:100]

    # 字段映射：前端期望 source_name / content_type / source_url
    # 同时保留 body_text（带段落结构的正文，用于添加到知识库时保持排版）
    for r in final_results:
        r['source_name'] = r.pop('source', '') or ''
        r['content_type'] = r.get('content_type', '')
        r.pop('_topic_hint', None)
        r.pop('_topic_body_score', None)

    stats = list(source_stats.values())
    stats.extend({"source": source, "status": "unavailable"} for source in sources_filter if source not in source_stats)
    total_candidates = sum(source.get("candidates", 0) for source in stats)
    history_id = None
    search_config = {"query": query, "domains": domains, "sources": sources_filter, "keywords": keywords_map}
    if date_from and date_to:
        search_config.update(date_from=date_from, date_to=date_to)
    else:
        search_config["days"] = days
    if persist_history:
        try:
            with get_db() as conn:
                _expand_saved_articles(conn, final_results)
                history_keywords = {
                    **keywords_map,
                    _EXPLORE_HISTORY_QUERY_KEY: query,
                    _EXPLORE_HISTORY_COVERAGE_KEY: {"source_stats": stats, "total_candidates": total_candidates},
                }
                history = conn.execute(
                    """INSERT INTO expand_search_history
                       (domains, sources, keywords, date_range, days, date_from, date_to, result_count, results_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        json.dumps(domains, ensure_ascii=False),
                        json.dumps(sources_filter, ensure_ascii=False),
                        json.dumps(history_keywords, ensure_ascii=False),
                        date_range_label,
                        days,
                        date_from or '',
                        date_to or '',
                        len(final_results),
                        json.dumps(final_results, ensure_ascii=False),
                    ),
                )
                conn.commit()
                history_id = history.lastrowid
        except sqlite3.Error as history_error:
            print(f"[knowledge-expand] save history failed: {history_error}")

    return {
        "results": final_results,
        "query": query,
        "search_config": search_config,
        "history_id": history_id,
        "dateRange": date_range_label,
        "totalScanned": len(all_results),
        "totalMatched": len(by_url),
        "totalCandidates": total_candidates,
        "sourceStats": stats,
    }

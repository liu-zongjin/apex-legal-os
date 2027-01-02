"""Extract dates and article content and apply Explore's legal-article filters."""

from __future__ import annotations

import asyncio
from .windows_components import headless_options
import datetime
import re
from typing import Any, Callable

import httpx
from bs4 import BeautifulSoup

from .article_authors import identify_author, page_byline


_EXPLORE_PUBLICATION_TZ = datetime.timezone(datetime.timedelta(hours=8), name="Asia/Shanghai")


def _expand_date_from_match(match: re.Match) -> str:
    try:
        return datetime.date(*(int(part) for part in match.groups())).isoformat()
    except ValueError:
        return ""


def _expand_date_metadata(raw: str) -> str:
    try:
        timestamp = datetime.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        match = re.search(r'(\d{4})[年\-/]?(\d{1,2})[月\-/]?(\d{1,2})', raw)
        return _expand_date_from_match(match) if match else ""
    if timestamp.tzinfo is not None:
        timestamp = timestamp.astimezone(_EXPLORE_PUBLICATION_TZ)
    return timestamp.date().isoformat()


def extract_date_from_url(url: str) -> str:
    """从URL中提取日期，如 t20251227 或 /2025/12/27/"""
    import re
    # 匹配 tYYYYMMDD 或 _YYYYMMDD 或 /YYYYMMDD
    patterns = [
        r'[t_](\d{4})(\d{2})(\d{2})',
        r'/(\d{4})/(\d{2})/(\d{2})/',
        r'/(\d{4})(\d{2})(\d{2})\.html',
    ]
    for p in patterns:
        m = re.search(p, url)
        if m:
            if date := _expand_date_from_match(m):
                return date
    return ''


def _clean_page_for_article_extract(soup: BeautifulSoup) -> None:
    """移除导航、侧栏、脚本等噪音，避免列表页正文误判。"""
    for tag in soup.find_all(['script', 'style', 'nav', 'header', 'footer',
                              'aside', 'noscript', 'iframe', 'form']):
        tag.decompose()
    for sel in [
        '.nav', '.navbar', '.menu', '.breadcrumb', '.crumb', '.sidebar',
        '.footer', '.header', '.search', '.pagination',
        '.pages', '.pagebar', '.page-nav', '.share', '.related', '.recommend', '.copyright',
        '#nav', '#header', '#footer', '#sidebar'
    ]:
        for el in soup.select(sel):
            el.decompose()

def _link_density(el) -> float:
    text_len = len(el.get_text('', strip=True)) or 1
    link_len = sum(len(a.get_text('', strip=True)) for a in el.find_all('a'))
    return link_len / text_len

def _article_container_score(el) -> int:
    text = el.get_text(separator='\n', strip=True)
    text_len = len(text)
    if text_len < 200:
        return -1000
    paragraphs = [p.get_text(strip=True) for p in el.find_all(['p', 'div'])
                  if len(p.get_text(strip=True)) >= 40]
    h_count = len(el.find_all(['h1', 'h2', 'h3']))
    link_count = len(el.find_all('a'))
    density = _link_density(el)
    score = min(text_len // 80, 80) + len(paragraphs) * 5 + h_count * 4
    if density > 0.25:
        score -= int(density * 120)
    if link_count >= 12 and len(paragraphs) <= 3:
        score -= 50
    return score

def _pick_article_body(soup: BeautifulSoup):
    """选择最像单篇文章正文的容器，拒绝链接密度高的列表容器。"""
    _clean_page_for_article_extract(soup)
    selectors = [
        'article', '#article', '#article_content', '#contentText',
        '.article-content', '.article-body', '.article-con', '.article_text',
        '.post-content', '.entry-content', '.news-content', '.detail-content',
        '.detail_txt', '.TRS_Editor', '.trs_article', '.trs_paper', '.zoom',
        '#UCAP-CONTENT', '.pages_content', '.trs_editor_view', '[class*="trs_paper"]',
        '.detail_content', '.detail-cont', '.detail_cont',
        '.news_detail', '.news_detail_content', '.text_content', '.text_cont',
        '.main-content', '.main-content-inner', '.page-content', '.content-inner',
        '.content', '.article', '.articles'
    ]
    candidates = []
    for sel in selectors:
        candidates.extend(soup.select(sel))
    if soup.body:
        candidates.append(soup.body)
    if not candidates:
        candidates.append(soup)
    candidates = list(dict.fromkeys(candidates))
    candidates.sort(key=_article_container_score, reverse=True)
    best = candidates[0]
    if _article_container_score(best) < 0 or _link_density(best) > 0.35:
        return None
    return best

def _clean_extracted_article_text(text: str) -> str:
    """清理政府网站正文中的分页标记、页脚和版权残留。"""
    if not text:
        return ''
    text = re.sub(r'/ewebeditor:page(?:ewebeditor:page\s*title="[^"]*")?', '\n', text, flags=re.I)
    text = re.sub(r'尾部\s+start.*$', '', text, flags=re.S)
    text = re.sub(r'<div class="footNav".*$', '', text, flags=re.S | re.I)
    text = re.sub(r'检察日报数字报\|正义网\|.*$', '', text, flags=re.S)
    text = re.sub(r'Copyrights?©.*$', '', text, flags=re.S | re.I)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


async def fetch_article_body(
    url: str, timeout: float = 20.0, *, extract_text_with_structure: Callable[[Any], str],
) -> dict:
    """
        抓取文章正文，提取：
        - date: 发布时间（从元数据或正文提取）
        - body_text: 正文文本（用于领域分类）
        - body_title: 正文标题（可能比列表标题更完整）
        返回 {'date': str, 'body_text': str, 'body_title': str}
        """
    result = {'date': '', 'body_text': '', 'body_title': ''}
    try:
        # ── 优先用 httpx（快速，成功率极高）──
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                resp = await client.get(url, headers={
                    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                    'Accept-Language': 'zh-CN,zh;q=0.9',
                })
                if resp.status_code != 200:
                    raise Exception("HTTP " + str(resp.status_code))
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, 'html.parser')
                result['date'] = _extract_date_from_body_html(soup, url)
                metadata = page_byline(soup, url)
                best_body = _pick_article_body(soup)
                if best_body is None:
                    return result
                result['body_text'] = _clean_extracted_article_text(extract_text_with_structure(best_body))
                title_tag = soup.find('h1') or soup.find('h2') or soup.find('title')
                if title_tag:
                    result['body_title'] = title_tag.get_text(strip=True)[:200]
                result['author'] = identify_author(result['body_title'], result['body_text'], url, **metadata).name
                return result
        except Exception:
            pass

        # ── 回退：Playwright（极少使用，仅用于纯JS渲染的SPA）──
        try:
            from playwright.async_api import async_playwright
            from bs4 import BeautifulSoup
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True, **headless_options())
                ctx = await browser.new_context(
                    user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
                )
                pg = await ctx.new_page()
                try:
                    await pg.goto(url, wait_until='domcontentloaded', timeout=int(timeout * 1000))
                    await asyncio.sleep(2)
                except Exception:
                    pass
                html = await pg.content()
                await browser.close()
                soup = BeautifulSoup(html, 'html.parser')
                result['date'] = _extract_date_from_body_html(soup, url)
                metadata = page_byline(soup, url)
                best_body = _pick_article_body(soup)
                if best_body is None:
                    return result
                result['body_text'] = _clean_extracted_article_text(extract_text_with_structure(best_body))
                title_tag = soup.find('h1') or soup.find('h2') or soup.find('title')
                if title_tag:
                    result['body_title'] = title_tag.get_text(strip=True)[:200]
                result['author'] = identify_author(result['body_title'], result['body_text'], url, **metadata).name
                return result
        except Exception:
            pass
    except Exception:
        return result
    return result


def _extract_date_from_body_html(soup: BeautifulSoup, url: str = '') -> str:
    """
        从正文 HTML 中提取发布日期，按优先级依次尝试：
        1. <meta> 标签（og:published_time、article:published_time）
        2. 正文区域内的日期文本（发布于/发布时间/发布日期 等引导词）
        3. 页面底部的页脚信息（来源/编辑/审核等元数据行）
        4. URL 兜底
        """
    import re

    # ── 优先级1：<meta> 标签 ──
    meta_patterns = [
        ('og:published_time', False),
        ('article:published_time', False),
        ('citation_publication_date', False),
        ('pubdate', True),
        ('publishdate', True),
        ('date', True),
    ]
    for name, _ in meta_patterns:
        # 政府站点对同一字段会混用 name/property/itemprop，
        # 不再根据预设只查其中一种写法。
        tag = (
            soup.find('meta', attrs={'name': name}) or
            soup.find('meta', property=name) or
            soup.find('meta', attrs={'itemprop': name})
        )
        if tag and tag.get('content'):
            if date := _expand_date_metadata(str(tag['content'])):
                return date

    # ── 优先级2：正文区域日期文本 ──
    # 先找到正文主体区域（排除导航、侧栏、页脚）
    body_area = None
    for sel in ['.article-content', '.article-body', '.content', '#article', '.post-content',
                 '.news-content', '.detail-content', '.text', 'article', '.main-content']:
        body_area = soup.select_one(sel)
        if body_area and len(body_area.get_text()) > 100:
            break
    if not body_area:
        body_area = soup.body or soup

    body_text = body_area.get_text(separator=' ', strip=True)[:1200]

    # 日期引导词 + 日期的正则（支持多种格式）
    lead_patterns = [
        # "发布时间：2025年12月27日" / "发布时间:2025-12-27"
        r'发布(?:时间|日期|于)\s*[:：]?\s*(\d{4})[年\-/](\d{1,2})[月\-/](\d{1,2})',
        # "2025年12月27日发布"
        r'(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日\s*发布',
    ]
    for pat in lead_patterns:
        for match in re.finditer(pat, body_text):
            if date := _expand_date_from_match(match):
                return date

    # ── 优先级3：页脚元数据行 ──
    for sel in ['.info', '.meta', '.footer-info', '.article-info', '.source',
                 '.tips', '.article-source', '.time', '.date-info']:
        info_el = soup.select_one(sel)
        if info_el:
            info_text = info_el.get_text(separator=' ', strip=True)
            # 页脚中明确标注的发布或日期字段。
            meta_m = re.search(
                r'(?:发布日期|发布时间|发布于|日期|时间)[:：\s]+(\d{4})[年\-/](\d{1,2})[月\-/](\d{1,2})',
                info_text
            )
            if meta_m:
                if date := _expand_date_from_match(meta_m):
                    return date

    # ── 优先级4：URL 兜底 ──
    return extract_date_from_url(url)


def classify_by_body(body_text: str, title: str, domain_keywords: dict) -> list:
    """
        基于正文文本 + 标题对文章进行领域分类。
        返回匹配上的领域列表（按置信度排序）。
        算法：统计各领域关键词在正文中出现的次数，考虑密度（每千字出现次数）
              和位置权重（标题区×4，前200字×2）
        仅在检索范围有效关键词中确定文章所属领域。
        """
    if not body_text and not title:
        return []

    body_text = body_text.lower()
    combined = title.lower() + ' ' + body_text
    # 取前300字模拟"标题区"
    prefix = combined[:300]

    results = []  # [(domain, score)]

    for domain, keywords in domain_keywords.items():
        score = 0
        hit_count = 0
        # 统计标题区（前300字）的命中（权重×2）
        for kw in keywords:
            kw_l = kw.lower()
            prefix_count = prefix.count(kw_l)
            body_count = body_text.count(kw_l) - prefix_count
            body_count = max(0, body_count)
            total = prefix_count * 2 + body_count
            if total > 0:
                score += total
                hit_count += 1

        if hit_count >= 1:
            # 计算密度（每千字命中次数，防止短文刷分）
            word_count = max(1, len(body_text) // 2)  # 粗估中文字数
            density = score / (word_count / 1000)
            # 综合得分 = 原始分 + 密度加分
            final_score = score + density * 5
            results.append((domain, final_score))

    # 按得分降序，取前2个
    results.sort(key=lambda x: x[1], reverse=True)
    return [r[0] for r in results[:2]]


_ARTICLE_TITLE_HINTS = [
    '法学', '理论', '研究', '观点', '前沿', '实务', '案例', '典型案例',
    '指导性案例', '参考案例', '司法解释', '解释', '解读', '理解与适用',
    '适用', '会议纪要', '纪要', '新闻稿', '发布会', '白皮书',
    '规定', '办法', '意见', '通知', '决定', '答复', '批复', '规则',
    '裁判', '判决', '裁定', '纠纷', '案件', '审理', '办理',
]

_SECTION_TITLE_RE = re.compile(
    r'^(?:首页|主页|.+首页|.+公告网|.+公开网|.+案例报道|.+宽带视听|.+信箱|'
    r'.*审判业务|中国法院网|中国检察网|.*人民法院|.*人民检察院)$'
)

def _looks_like_section_title(text: str) -> bool:
    """短标题才按栏目名处理，避免误伤“……-中国法院网”这类文章标题。"""
    compact = re.sub(r'\s+', '', text or '')
    if not compact:
        return True
    if any(hint in compact for hint in _ARTICLE_TITLE_HINTS):
        return False
    return len(compact) <= 24 and bool(_SECTION_TITLE_RE.match(compact))


def _is_aggregation_like_page(title: str, body_text: str) -> bool:
    """识别首页、栏目页、信息聚合页，而不是单篇可入库文章。"""
    compact_title = re.sub(r'\s+', '', title or '')
    if _looks_like_section_title(compact_title):
        return True

    lines = [ln.strip() for ln in re.split(r'[\n\r]+', body_text or '') if ln.strip()]
    if not lines:
        return True

    short_lines = sum(1 for ln in lines if len(ln) <= 28)
    date_lines = sum(1 for ln in lines if re.search(r'\d{4}[-年/.]\d{1,2}[-月/.]\d{1,2}', ln))
    nav_lines = sum(1 for ln in lines if any(w in ln for w in [
        '首页', '上一页', '下一页', '更多', '检索', '搜索', '栏目', '频道', '导航',
        '登录', '注册', '网站地图', '友情链接'
    ]))
    if len(lines) >= 10 and short_lines / len(lines) > 0.7 and date_lines >= 3:
        return True
    if len(lines) >= 8 and nav_lines >= 4:
        return True
    if body_text.count('当前位置') >= 2 or body_text.count('更多') >= 8:
        return True
    return False

def _is_knowledge_ready_article(title: str, body_text: str, content_type: str = "") -> bool:
    """
        只保留可直接入库的文字类内容：
        法学理论/前沿观点/实务文章/典型案例/司法解释/法律解读/理解与适用/
        重要法律发布会新闻稿/会议纪要等。
        """
    title = (title or '').strip()
    body_text = (body_text or '').strip()
    if len(body_text) < 450:
        return False
    if _is_aggregation_like_page(title, body_text):
        return False
    if _is_news_style_article(title, body_text):
        return False

    allow_title_hints = [
        '法学', '理论', '研究', '观点', '前沿', '实务', '案例', '典型案例',
        '指导性案例', '参考案例', '司法解释', '解释', '解读', '理解与适用',
        '适用', '会议纪要', '纪要', '新闻稿', '发布会', '答记者问',
        '规定', '办法', '意见', '通知', '决定', '批复', '答复', '规则',
        '裁判', '判决', '裁定', '审理', '办理', '纠纷', '白皮书',
    ]
    allow_body_hints = [
        '裁判要旨', '基本案情', '裁判结果', '典型意义', '指导意义',
        '法条链接', '相关法条', '理解与适用', '司法解释', '会议纪要',
        '法律依据', '适用法律', '答记者问', '新闻发布会', '发布会',
        '最高人民法院', '最高人民检察院', '全国人大常委会',
        '联合发布', '贯彻实施', '民营经济促进法', '第一批',
        '案情简介', '案例', '要旨', '专家点评',
    ]
    title_score = sum(1 for kw in allow_title_hints if kw in title)
    body_score = sum(1 for kw in allow_body_hints if kw in body_text[:3000])
    paragraph_count = len([ln for ln in re.split(r'[\n\r]+', body_text) if len(ln.strip()) >= 35])

    strong_source_type = content_type in {
        'case_study', 'guiding_case', 'judicial_interpretation',
        'judicial_document', 'official_release', 'legislation'
    }
    if '典型案例' in title and paragraph_count >= 2 and len(body_text) >= 800:
        return True
    if strong_source_type and paragraph_count >= 3:
        return title_score >= 1 or body_score >= 1 or len(body_text) >= 1200
    return (title_score >= 1 and paragraph_count >= 3) or body_score >= 2


def _is_news_style_article(title: str, body_text: str) -> bool:
    """
        判断是否为"新闻稿/信息咨询页"（而非实质性法律文章）。
        新闻稿特征：标题含领导人名字+职务，或正文很短且含大量会议报道模式。
        """
    title = title.strip()
    # ── 标题新闻格式过滤 ──
    # "习近平同XX会谈" / "习近平会见XX" / "张军强调..." / "应勇指出..."
    NEWS_TITLE_PATTERNS = [
        r'^习近平', r'^张军', r'^应勇', r'^周强',
        r'^丁薛祥', r'^陈文清', r'^王小洪',
    ]
    import re
    for pat in NEWS_TITLE_PATTERNS:
        if re.match(pat, title):
            return True

    # 含"会见"、"会谈"、"致贺信"、"调研"——典型领导人活动新闻
    if any(kw in title for kw in ['会见', '会谈', '致贺信', '致贺词', '调研', '视察', '主持']):
        # 进一步：标题较短（<15字）且含会见/会谈 → 强新闻
        if len(title) < 20:
            return True

    # ── 正文新闻格式过滤 ──
    # 如果正文开头500字内全是会议报道模式，且正文很短（<800字）
    body_prefix = body_text[:500] if body_text else ''
    if len(body_text) < 800:
        # 短正文：计算"会议/活动报道"特征词密度
        meeting_words = ['会议', '指出', '强调', '指出', '会见', '会谈',
                        '出席', '参加', '主持', '国务院', '政治局', '党委']
        meeting_count = sum(body_prefix.count(w) for w in meeting_words)
        if meeting_count >= 4:
            return True  # 大量会议报道词 → 新闻稿

    return False

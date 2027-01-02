"""Load configured Explore sources and retrieve article candidates from their lists."""

from __future__ import annotations

import asyncio
from .windows_components import headless_options
import datetime
import re
from typing import Any, Callable
from urllib.parse import quote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .explore_article import (
    _ARTICLE_TITLE_HINTS,
    _EXPLORE_PUBLICATION_TZ,
    _expand_date_from_match,
    _expand_date_metadata,
    _looks_like_section_title,
    extract_date_from_url,
)


# ── 全局链接质量过滤 ──
# URL级黑名单（典型非文章页面）
_SKIP_URL_PARTS = [
    'javascript:', 'mailto:', '/login', '/register', '/user',
    '/search', '/help', '/about', '/contact', '/feedback',
    '/sitemap', '/rss', '/feed', '/api/', '/static/',
    '/default', '/column', '/node', '/channel', '/category',
    '/index_', '/list', '/more', '/zt/', '/zhuanti/',
    'default.html', 'home.html',
]
_SKIP_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.pdf', '.zip', '.doc', '.docx', '.xls', '.xlsx'}

# 标题级黑名单（栏目/频道/导航类标题）
_SKIP_TITLE_PATTERNS = [
    '法院名录', '法院概况', '法院简介', '机构设置', '联系我们',
    '工作平台', '下载中心', '网站地图', '网站首页', '返回首页',
    '首页', '上一页', '下一页', '跳转至', '更多>>', '更多新闻',
    '>>更多', '更多', '更多>>', '查看更多',
    '登录', '注册', '找回密码', '用户中心', '我的收藏',
    '投诉', '举报', '调查', '投票', '问卷', '留言板',
    '法律文库', '资料下载', '法院文化', '法院建设',
    '工作报告', '信息公开', '数据统计', '年度报表',
    '记者问答', '媒体联络', '执行信息公开网',
    '中国执行信息公开网', '审判业务', '宽带视听',
    '院长信箱', '信箱', '中国法院网-中国法院案例报道',
]


def _is_valid_link(href: str, text: str, base_url: str) -> bool:
    """判断链接是否为有效文章链接（过滤导航/栏目/图片/锚点等）"""
    if not href or not text:
        return False
    text = text.strip()
    # 文字太短（导航项等）
    if len(text) < 4:
        return False
    if _looks_like_section_title(text):
        return False
    # 剥离URL中的#锚点（常见于政府网站，不影响内容）
    href = href.split('#')[0]
    if not href:
        return False
    href_lower = href.lower()
    # 跳过特殊协议和典型非文章路径
    for skip in _SKIP_URL_PARTS:
        if skip in href_lower:
            return False
    # 跳过文件扩展名
    try:
        parsed = urlparse(urljoin(base_url, href))
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    path = parsed.path.lower()
    if parsed.netloc.endswith('mp.weixin.qq.com') and path in ('/s', '/s/'):
        return True
    for ext in _SKIP_EXTS:
        if path.endswith(ext):
            return False
    # 跳过路径极短的（通常是栏目首页，如 /gengduo/ 而不是 /gengduo/article_xxx.html）
    path_segments = [s for s in path.strip('/').split('/') if s]
    last = path_segments[-1] if path_segments else ''
    if not path_segments:
        return False
    if last in ('index.shtml', 'index.html', 'index.htm', 'default.html', 'home.html'):
        return False
    if len(path_segments) <= 2:
        if last.isdigit() and int(last) < 10000:
            return False
        if not re.search(r'\d{4,}|[a-z]*\d+[a-z]*|t\d{8}', last, re.I):
            return False
    # 标题黑名单过滤
    for skip_title in _SKIP_TITLE_PATTERNS:
        if skip_title in text:
            return False
    # 标题含"更多"且无实质内容的（栏目页入口）
    if text in ('更多', '更多>>', '更多新闻', '>>更多', '查看更多') or text.startswith('更多') and len(text) < 10:
        return False
    # 短标题不等于导航项。原先 14 字的门槛会误伤大量
    # “XX规定”“XX意见”等正文，只拒绝极短且无文章特征的链接。
    if len(text) <= 6 and not any(hint in text for hint in _ARTICLE_TITLE_HINTS):
        return False
    return True

def _extract_link_date(text: str, href: str) -> str:
    """从链接文本或URL中提取日期"""
    import re
    m = re.search(r"timeConvert\(['\"]?(\d{10})['\"]?\)", text)
    if m:
        try:
            return datetime.datetime.fromtimestamp(int(m.group(1)), _EXPLORE_PUBLICATION_TZ).date().isoformat()
        except (OSError, OverflowError, ValueError):
            pass
    for match in re.finditer(r'(\d{4})[年\-\/.](\d{1,2})[月\-\/.](\d{1,2})', text):
        if date := _expand_date_from_match(match):
            return date
    return extract_date_from_url(href)

def _unwrap_search_url(href: str) -> str:
    """提取搜索结果跳转链接中的真实目标 URL。"""
    from urllib.parse import parse_qs, unquote, urlparse
    if not href:
        return ""
    parsed = urlparse(href)
    qs = parse_qs(parsed.query)
    for key in ("url", "u", "target", "src"):
        values = qs.get(key)
        if values and values[0].startswith(("http://", "https://")):
            return unquote(values[0])
    return href

def _has_wechat_source_proof(text: str, account: str) -> bool:
    """判断搜索摘要/正文中是否能证明内容来自指定官方微信公众号。"""
    if not text or not account:
        return False
    compact = re.sub(r'[\s:：\-_｜|·“”"\'《》【】（）()\[\]<>]+', '', text)
    account_compact = re.sub(r'\s+', '', account)
    return (
        f"{account_compact}微信公众号" in compact or
        f"{account_compact}微信公众平台" in compact or
        f"来源{account_compact}微信公众号" in compact or
        (f"来源{account_compact}" in compact and "微信" in compact) or
        (account_compact in compact and "mp.weixin.qq.com" in text)
    )

def _extract_listed_articles(page_html: str, page_url: str, limit: int) -> list[dict]:
    soup = BeautifulSoup(page_html, 'html.parser')
    items = []
    seen_urls = set()
    for tag in soup.find_all('a', href=True):
        href = tag.get('href', '')
        text = (tag.get('title') or tag.get_text(separator=' ', strip=True)).strip()
        if not _is_valid_link(href, text, page_url):
            continue
        url = urljoin(page_url, href).split('#')[0].rstrip('/')
        if url in seen_urls:
            continue
        seen_urls.add(url)
        row = tag.find_parent(['li', 'tr']) or tag.parent
        published = row.find('time', datetime=True) if row else None
        row_text = " ".join(
            part.strip() for part in row.strings
            if part.strip() and not any(parent is tag for parent in part.parents)
        ) if row else ""
        date = _expand_date_metadata(published['datetime']) if published else ''
        date = date or _extract_link_date(row_text, url)
        items.append({'title': text[:200], 'url': url, 'date': date})
        if len(items) == limit:
            break
    return items

async def fetch_with_playwright(url: str, max_items: int = 60) -> list | None:
    """用 Playwright 抓取列表页，返回 [{title, url, date}]，最多max_items条"""
    try:
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, **headless_options())
            context = await browser.new_context(
                user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
            )
            page = await context.new_page()
            response = await page.goto(url, wait_until='domcontentloaded', timeout=30000)
            if response is None or not response.ok:
                return None
            await asyncio.sleep(2)
            content = await page.content()
            page_url = page.url
            await browser.close()

        return _extract_listed_articles(content, page_url, max_items)
    except Exception:
        return None

async def fetch_with_httpx(url: str, max_items: int = 60) -> list | None:
    """用 httpx 直接请求（不依赖JS渲染的页面）"""
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(url, headers={
                'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
            })
            if resp.status_code != 200:
                return None
            return _extract_listed_articles(resp.text, str(resp.url), max_items)
    except Exception:
        return None


async def fetch_wechat_search_fallback(
    src: dict, max_items: int = 60, *, domains: list[str],
    keywords_map: dict[str, list[str]], topic_groups: list[tuple[str, ...]],
) -> list | None:
    """
        微信公众号按“搜狗微信”作为统一信源处理：用领域关键词搜索微信文章，
        不再区分或校验具体公众号名称。
        """
    account = (src.get("account_query") or "").strip()
    terms = []
    seen_terms = set()
    def add_term(term):
        term = str(term or "").strip()
        if len(term) >= 2 and term not in seen_terms:
            seen_terms.add(term)
            terms.append(term)
    if topic_groups:
        terms = [" ".join(group) for group in topic_groups]
    else:
        for domain in domains:
            add_term(domain)
        for idx in range(4):
            for domain in domains:
                domain_keywords = keywords_map.get(domain) or []
                if idx < len(domain_keywords):
                    add_term(domain_keywords[idx])
        for term in ["典型案例", "司法解释", "指导性案例", "审理", "执行"]:
            add_term(term)

    priority_terms = list(terms)

    sogou_search_terms = []
    for term in priority_terms[:12]:
        if topic_groups:
            sogou_search_terms.append(term)
        elif term in ("案例", "典型案例", "指导性案例", "司法解释"):
            sogou_search_terms.extend([
                f"{term} 法院",
                f"{term} 司法",
                f"{term} 检察",
                f"{term} 法律",
            ])
        else:
            sogou_search_terms.append(f"{term} 法律")
    sogou_urls = []
    seen_sogou_terms = set()
    for term in sogou_search_terms:
        if term in seen_sogou_terms:
            continue
        seen_sogou_terms.add(term)
        sogou_urls.append(
            "https://weixin.sogou.com/weixin?type=2&s_from=input&ie=utf8&query=" + quote(term)
        )

    queries = []
    for term in priority_terms[:5]:
        if topic_groups:
            quoted_terms = " ".join(f'"{word}"' for word in term.split())
            queries.append(f"site:mp.weixin.qq.com/s {quoted_terms}")
        elif account:
            queries.append(f'"据{account}微信公众号消息" {term}')
            queries.append(f'"来源：{account}微信公众号" {term}')
            queries.append(f'"{account}微信公众号" {term} 法律')
        else:
            queries.append(f'site:mp.weixin.qq.com/s "{term}" 法律')
            queries.append(f'site:weixin.sogou.com/link "{term}" 微信')
            queries.append(f'"{term}" "微信公众平台" 法律')

    items = []
    seen_urls = set()
    responded = False

    def sign_sogou_wechat_link(href: str) -> str:
        """模拟搜狗微信结果页点击时追加的 k/h 参数，否则部分链接会只返回中转页。"""
        if "weixin.sogou.com/link" not in href or "&k=" in href or "?k=" in href:
            return href
        marker = "url="
        pos = href.find(marker)
        if pos < 0:
            return href
        k = 1
        h_pos = pos + len(marker) + 21 + k
        if h_pos >= len(href):
            return href
        sep = "&" if "?" in href else "?"
        return f"{href}{sep}k={k}&h={quote(href[h_pos])}"

    def add_candidate(href: str, text: str, search_url: str, snippet: str = "") -> bool:
        href = _unwrap_search_url(href)
        if not href:
            return False
        if href.startswith("/"):
            href = urljoin(search_url, href)
        if not href.startswith(("http://", "https://")):
            return False
        href = sign_sogou_wechat_link(href)

        parsed = urlparse(href)
        host = parsed.netloc.lower()
        path = parsed.path.lower()
        is_wechat_article = host.endswith("mp.weixin.qq.com") and path in ("/s", "/s/")
        is_sogou_wechat_link = host.endswith("weixin.sogou.com") and path.startswith("/link")
        if not is_wechat_article and not is_sogou_wechat_link:
            return False

        text = re.sub(r"\s+", " ", text or "").strip()
        snippet = re.sub(r"\s+", " ", snippet or text).strip()
        if any(marker in (text + snippet) for marker in ("验证码", "VerifyCode", "异常访问", "请输入验证码")):
            return False
        if not text or len(text) < 4:
            return False
        if is_wechat_article and not _is_valid_link(href, text, search_url):
            return False
        if is_sogou_wechat_link and _looks_like_section_title(text):
            return False

        full_url = href.split("#")[0].rstrip("/")
        if full_url in seen_urls:
            return False
        seen_urls.add(full_url)
        items.append({
            "title": text[:200],
            "url": full_url,
            "date": _extract_link_date(snippet or text, full_url),
            "wechat_source_proof_required": False,
            "search_proof": snippet[:500],
        })
        return True

    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            for search_url in sogou_urls:
                try:
                    resp = await client.get(search_url, headers={
                        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36",
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
                        "Referer": "https://weixin.sogou.com/",
                    })
                except Exception as e:
                    print(f"[knowledge-expand] sogou wechat request failed {src.get('name')}: {e}")
                    continue
                if resp.status_code != 200 or not resp.text:
                    print(f"[knowledge-expand] sogou wechat bad status {src.get('name')}: {resp.status_code}")
                    continue
                if any(marker in str(resp.url) for marker in ("antispider", "captcha")):
                    continue
                responded = True

                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "html.parser")
                result_blocks = soup.select(".txt-box, .news-box li, li")
                if not result_blocks:
                    result_blocks = soup.find_all("a", href=True)
                added_for_search = 0
                for block in result_blocks:
                    links = block.find_all("a", href=True) if hasattr(block, "find_all") else [block]
                    block_text = block.get_text(separator=" ", strip=True) if hasattr(block, "get_text") else ""
                    for tag in links:
                        text = tag.get_text(separator=" ", strip=True)
                        if add_candidate(tag.get("href", ""), text, search_url, block_text):
                            added_for_search += 1
                            if len(items) >= max_items:
                                return items
                            if added_for_search >= 3:
                                break
                    if added_for_search >= 3:
                        break

            for q in queries:
                search_url = "https://www.bing.com/search?q=" + quote(q) + "&count=20"
                try:
                    resp = await client.get(search_url, headers={
                        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36",
                        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
                    })
                except Exception as e:
                    print(f"[knowledge-expand] wechat fallback request failed {src.get('name')}: {e}")
                    continue
                if resp.status_code != 200 or not resp.text:
                    print(f"[knowledge-expand] wechat fallback bad status {src.get('name')}: {resp.status_code}")
                    continue
                if any(marker in str(resp.url) for marker in ("challenge", "captcha")):
                    continue
                responded = True

                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup.find_all("a", href=True):
                    href = _unwrap_search_url(tag.get("href", ""))
                    if not href.startswith(("http://", "https://")):
                        continue
                    parsed = urlparse(href)
                    host = parsed.netloc.lower()
                    if any(skip_host in host for skip_host in (
                        "bing.com", "baidu.com", "google.com", "so.com",
                        "toutiao.com", "weibo.com"
                    )):
                        continue
                    text = tag.get_text(separator=" ", strip=True)
                    result_block = tag.find_parent(["li", "div"])
                    snippet = result_block.get_text(separator=" ", strip=True) if result_block else text
                    mentions_account = (
                        (account and (account in text or account in snippet)) or
                        "微信公众号" in text or "微信公众号" in snippet or
                        "微信公众平台" in text or "微信公众平台" in snippet
                    )
                    if not ("mp.weixin.qq.com/s" in href or "weixin.sogou.com/link" in href or mentions_account):
                        continue
                    add_candidate(href, text, search_url, snippet)
                    if len(items) >= max_items:
                        return items
    except Exception as e:
        print(f"[knowledge-expand] wechat fallback failed {src.get('name')}: {e}")
    return items[:max_items] if responded else None


def load_search_sources(get_db: Callable[[], Any]) -> list[dict]:
    # ── 默认来源定义（URL可被数据库覆盖）──
    # ⚠️ 2026-04-30 重构：原最高人民法院(court.gov.cn/shenpan/*)已全部404，
    #    改为使用经测试验证可用的权威来源。
    # 策略：只用有实质性法律内容的列表页（法规条文/案例分析/指导文件），不依赖新闻/公告类来源。
    source_map = [
        # ── 最高人民检察院·典型案例 ──────────────────────────────────
        # 经测试确认有30+真实案例，文章为案例分析而非新闻报道
        {
            "id": "spp_dxal",
            "name": "最高检·典型案例",
            "urls": [
                "https://www.spp.gov.cn/spp/zgjdxal/index.shtml",
            ],
            "use_playwright": False,  # 静态HTML，无需JS渲染
            "content_type": "case_study",  # 典型案例分析
        },
        # ── 最高人民检察院·指导性案例 ────────────────────────────────
        # 经测试确认有30+批指导性案例
        {
            "id": "spp_zdtxal",
            "name": "最高检·指导性案例",
            "urls": [
                "https://www.spp.gov.cn/spp/jczdal/index.shtml",
            ],
            "use_playwright": False,  # 静态HTML，无需JS渲染
            "content_type": "guiding_case",
        },
        # ── 最高人民检察院·重要司法解释/文件 ─────────────────────────
        # 发布厅(网上发布厅)含两高联合发布的司法解释
        {
            "id": "spp_wsfbt",
            "name": "最高检·司法解释发布",
            "urls": [
                "https://www.spp.gov.cn/spp/wsfbt/index.shtml",
            ],
            "use_playwright": False,  # 静态HTML，无需JS渲染
            "content_type": "judicial_interpretation",
        },
        {
            "id": "spp_qwfb",
            "name": "最高检·权威发布",
            "urls": [
                "https://www.spp.gov.cn/spp/qwfb/index.shtml",
            ],
            "use_playwright": False,
            "content_type": "official_release",
        },
        {
            "id": "court_jieshi",
            "name": "最高法·司法解释",
            "urls": [
                "https://www.court.gov.cn/fabu/gengduo/16.html",
            ],
            "use_playwright": False,
            "content_type": "judicial_interpretation",
        },
        {
            "id": "court_wenjian",
            "name": "最高法·司法文件",
            "urls": [
                "https://www.court.gov.cn/fabu/gengduo/17.html",
            ],
            "use_playwright": False,
            "content_type": "judicial_document",
        },
        {
            "id": "court_typical_cases",
            "name": "最高法·典型案例发布",
            "urls": [
                "https://www.court.gov.cn/zixun/gengduo/104.html",
                "https://www.court.gov.cn/zixun/gengduo/104_2.html",
            ],
            "use_playwright": False,
            "content_type": "case_study",
        },
        {
            "id": "court_trial_updates",
            "name": "最高法·审判业务动态",
            "urls": [
                "https://www.court.gov.cn/shenpan.html",
                "https://www.court.gov.cn/shenpan/gengduo/77.html",
                "https://www.court.gov.cn/zixun/gengduo/23.html",
                "https://www.court.gov.cn/zixun/gengduo/24.html",
                "https://www.court.gov.cn/zixun/gengduo/25.html",
                "https://www.court.gov.cn/zixun/gengduo/26.html",
                "https://www.court.gov.cn/zixun/gengduo/39.html",
                "https://www.court.gov.cn/fabu.html",
            ],
            "use_playwright": False,
            "content_type": "mixed",
        },
        {
            "id": "court_gongbao_guiding",
            "name": "最高法公报·指导性案例",
            "urls": [
                "http://gongbao.court.gov.cn/ArticleList.html?serial_no=al",
            ],
            "use_playwright": False,
            "content_type": "guiding_case",
        },
        # ── 广东法院·典型案例 ───────────────────────────────────────
        # 经测试确认有具体案例(破产/知识产权/营商环境等)，带分页
        {
            "id": "gd_dxal",
            "name": "广东法院·典型案例",
            "urls": [
                "https://www.gdcourts.gov.cn/gsxx/quanweifabu/anlihuicui/index.html",
                "https://www.gdcourts.gov.cn/gsxx/quanweifabu/anlihuicui/index_2.html",
                "https://www.gdcourts.gov.cn/gsxx/quanweifabu/anlihuicui/index_3.html",
            ],
            "use_playwright": False,  # 静态HTML，无需JS渲染
            "content_type": "case_study",
        },
        # ── 全国人大网·法律草案/立法动态 ────────────────────────────
        # 经测试确认有法律条文列表，法律类内容
        {
            "id": "npc",
            "name": "全国人大网·法律草案",
            "urls": [
                "http://www.npc.gov.cn/npc/c2/c12435/c12488/index.html",
                "http://www.npc.gov.cn/npc/c2/c12435/c12490/index.html",
            ],
            "use_playwright": False,  # httpx正常抓取
            "content_type": "legislation",
        },
        {
            "id": "spp_prosecution_business",
            "name": "最高检·检察业务",
            "urls": [
                "https://www.spp.gov.cn/spp/jcyw/index.shtml",
                "https://www.spp.gov.cn/spp/zgjpufzjc/index.shtml",
                "https://www.spp.gov.cn/spp/zgjzdfzjc/index.shtml",
                "https://www.spp.gov.cn/spp/zgjjjfzjc/index.shtml",
                "https://www.spp.gov.cn/spp/zgjmsjc/index.shtml",
                "https://www.spp.gov.cn/spp/zgjxzjc/index.shtml",
                "https://www.spp.gov.cn/spp/zgjgyssjc/index.shtml",
                "https://www.spp.gov.cn/spp/jsjc/index.shtml",
                "https://www.spp.gov.cn/spp/wcnrjc/index.shtml",
                "https://www.spp.gov.cn/spp/zgjkgssjc/index.shtml",
                "https://www.spp.gov.cn/spp/ajgl/index.shtml",
                "https://www.spp.gov.cn/spp/sfgg/index.shtml",
                "https://www.spp.gov.cn/spp/flzcyj/index.shtml",
                "https://www.spp.gov.cn/spp/llyj/index.shtml",
            ],
            "use_playwright": False,
            "content_type": "mixed",
        },
        # ── 中国法院网·法律研究/司法解释 ─────────────────────────────
        # 经测试确认有法律文章，含司法解释类内容
        {
            "id": "chinacourt",
            "name": "中国法院网",
            "urls": [
                "http://www.chinacourt.org/index.shtml",
            ],
            "use_playwright": False,
            "content_type": "mixed",
        },
        # ── 国家法律法规数据库 ─────────────────────────────────────────
        # JavaScript SPA，必须用Playwright
        {
            "id": "flk",
            "name": "国家法律法规数据库",
            "urls": ["https://flk.npc.gov.cn/"],
            "use_playwright": False,  # 静态HTML，httpx已足够
            "content_type": "legislation",
        },
        # ── 北大法宝·司法案例 ─────────────────────────────────────────
        # JavaScript SPA，必须用Playwright
        {
            "id": "chinalawinfo",
            "name": "北大法宝·司法案例",
            "urls": ["https://www.chinalawinfo.com/jindian-sifa/"],
            "use_playwright": False,  # 静态HTML，httpx已足够
            "content_type": "case_study",
        },
        # ── 微信公众号文章检索 ───────────────────────────────────────
        # 不限定具体公众号，以搜狗微信作为泛化信源，按领域关键词检索微信文章。
        {
            "id": "wechat_sogou",
            "name": "微信公众号文章（搜狗微信）",
            "urls": ["https://weixin.sogou.com/"],
            "use_playwright": True,
            "content_type": "wechat_official",
        },
    ]

    # 从数据库加载来源覆盖（URL覆盖）及自定义来源
    with get_db() as conn:
        # 应用用户对默认来源的 URL 覆盖
        ov_cursor = conn.execute("SELECT source_id, name, url FROM expand_source_overrides")
        source_overrides = {row[0]: {"name": row[1], "url": row[2]} for row in ov_cursor.fetchall()}
        for s in source_map:
            ov = source_overrides.get(s["id"])
            if ov and ov.get("url"):
                s["urls"] = [ov["url"]]  # 用户覆盖URL，替换列表
            if ov and ov.get("name"):
                s["name"] = ov["name"]

        # 加载自定义来源
        cursor = conn.execute("SELECT id, name, url FROM expand_custom_sources")
        for row in cursor.fetchall():
            source_map.append({
                "id": f"custom_{row[0]}",
                "name": row[1],
                "urls": [row[2]],
                "use_playwright": True
            })
    return source_map

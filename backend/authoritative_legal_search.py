"""Search public, authoritative Chinese legal websites.

This adapter deliberately accepts no caller-supplied URL.  It queries a fixed search
endpoint and only returns links whose final host is on the authority allow-list, so
the knowledge-base fallback cannot be used as a general-purpose web proxy.
"""

from __future__ import annotations

import base64
import html
import re
from typing import Any, Dict, List
from urllib.parse import parse_qs, quote_plus, urlparse

import httpx
from bs4 import BeautifulSoup


SEARCH_ENDPOINT = "https://www.bing.com/search"
AUTHORITY_SITE_QUERY = (
    "(site:gov.cn OR site:npc.gov.cn OR site:court.gov.cn OR site:spp.gov.cn "
    "OR site:shiac.org OR site:bjac.org.cn OR site:gzac.org OR site:gziac.cn)"
)
INSTITUTION_HOSTS = {
    "npc.gov.cn": "全国人大网",
    "court.gov.cn": "最高人民法院",
    "gongbao.court.gov.cn": "最高人民法院公报",
    "spp.gov.cn": "最高人民检察院",
    "shiac.org": "上海国际经济贸易仲裁委员会（上海国际仲裁中心）",
    "bjac.org.cn": "北京仲裁委员会",
    "gzac.org": "广州仲裁委员会",
    "gziac.cn": "广州仲裁委员会",
}


class AuthoritativeSearchError(RuntimeError):
    pass


def _normalized_host(url: str) -> str:
    try:
        parsed = urlparse(url)
        if (parsed.scheme not in {"http", "https"} or parsed.username is not None
                or parsed.port not in (None, 80, 443) or "\\" in parsed.netloc):
            return ""
        host = (parsed.hostname or "").lower().rstrip(".")
        return host if re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", host) else ""
    except ValueError:
        return ""


def is_authoritative_url(url: str) -> bool:
    host = _normalized_host(url)
    if not host:
        return False
    if host == "gov.cn" or host.endswith(".gov.cn"):
        return True
    return any(host == allowed or host.endswith("." + allowed) for allowed in INSTITUTION_HOSTS)


def authority_name(url: str) -> str:
    host = _normalized_host(url)
    for allowed, label in sorted(INSTITUTION_HOSTS.items(), key=lambda item: len(item[0]), reverse=True):
        if host == allowed or host.endswith("." + allowed):
            return label
    if host == "gov.cn" or host.endswith(".gov.cn"):
        return host[4:] if host.startswith("www.") else host
    return host


def _unwrap_bing_url(url: str) -> str:
    """Keep normal result links and safely unwrap common Bing redirect links."""
    host = _normalized_host(url)
    if not (host == "bing.com" or host.endswith(".bing.com") or url.startswith("/ck/a?")):
        return url
    params = parse_qs(urlparse(url).query)
    for key in ("url", "u", "r"):
        value = (params.get(key) or [""])[0]
        if key == "u" and value.startswith("a1"):
            # Bing encodes the entire target, including its query string.
            encoded = value[2:]
            try:
                value = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True).decode()
            except ValueError:
                continue
        if value.startswith(("http://", "https://")):
            return value
    return url


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", html.unescape(str(value or ""))).strip()


def _result_title(title: str) -> str:
    # Highlight spans are inline. Keep the edition, but not a publisher's
    # website label, as part of the title used by the knowledge directory.
    title = re.sub(r"(?:\s*[-_|—]\s*|\s+)(?:[\w.]+\.(?:cn|org)|[\u4e00-\u9fff]{2,30}"
                   r"(?:网站|政府网|人民法院|人民检察院|人大网|门户网))$", "", _clean_text(title), flags=re.I)
    return re.sub(r"(?<=[\u4e00-\u9fff）])\s+(?=[\u4e00-\u9fff（])", "", title)


def _title_key(text: str) -> str:
    return re.sub(r"[\W_]", "", text).lower()


def parse_search_results(page_html: str, limit: int = 10, *, query: str = "") -> List[Dict[str, str]]:
    soup = BeautifulSoup(page_html or "", "html.parser")
    if not soup.select_one("li.b_algo h2 a[href], .b_no"):
        raise AuthoritativeSearchError("官网检索服务未返回可读取的结果，请稍后重试")
    terms = [_title_key(part) for part in query.split()]
    results: List[Dict[str, str]] = []
    seen = set()
    for item in soup.select("li.b_algo")[:40]:
        link = item.select_one("h2 a[href]")
        if not link:
            continue
        url = _unwrap_bing_url(str(link.get("href") or "")).split("#", 1)[0]
        if not is_authoritative_url(url):
            continue
        canonical = url.rstrip("/")
        if canonical in seen:
            continue
        # The web importer supports HTML and PDF, not Word binaries or archives.
        path = urlparse(url).path.lower()
        if path.endswith((".doc", ".docx", ".xls", ".xlsx", ".zip", ".rar")):
            continue
        title = _result_title(link.get_text())
        if len(title) < 2 or re.search(r"解读|答记者问|征求意见稿|草案|的说明|新闻发布会", title):
            continue
        snippet_node = item.select_one(".b_caption p") or item.select_one("p")
        snippet = _clean_text(snippet_node.get_text() if snippet_node else "")[:500]
        match_text = _title_key(title)
        if re.search(r"\d+号", query):
            match_text += _title_key(snippet)
        if not all(term in match_text for term in terms):
            continue
        seen.add(canonical)
        results.append({
            "title": title[:240],
            "url": url,
            "source": authority_name(url),
            "host": _normalized_host(url),
            "snippet": snippet,
            "verification_level": "official_domain",
            "import_url": url,
        })
    # Only the JS-only SHIAC listing needs a separate download. Never infer a
    # match from the issuer alone: one issuer publishes many texts and editions.
    for row in results:
        if row["host"] in ("www.shiac.org", "shiac.org") and urlparse(row["url"]).path == "/pc/SHIAC":
            downloads = [d["url"] for d in results if d["host"] == row["host"]
                         and _title_key(d["title"]) == _title_key(row["title"])
                         and (urlparse(d["url"]).path.lower().endswith(".pdf") or "/download/" in d["url"])]
            row["import_url"] = downloads[0] if len(downloads) == 1 else ""
    return [row for row in results if row["import_url"]][:max(1, min(int(limit or 10), 20))]


async def search_authoritative_legal_web(query: str, limit: int = 10) -> Dict[str, Any]:
    safe_query = _clean_text(query)[:200]
    if not safe_query:
        raise AuthoritativeSearchError("检索内容不能为空")
    safe_limit = max(1, min(int(limit or 10), 20))
    params = {"q": f'"{safe_query}" {AUTHORITY_SITE_QUERY}', "count": str(max(12, safe_limit * 2))}
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            response = await client.get(SEARCH_ENDPOINT, params=params, headers=headers)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise AuthoritativeSearchError("权威官网检索暂时不可用，请稍后重试") from exc
    return {
        "query": safe_query,
        "search_url": SEARCH_ENDPOINT + "?q=" + quote_plus(params["q"]),
        "results": parse_search_results(response.text, safe_limit, query=safe_query),
    }

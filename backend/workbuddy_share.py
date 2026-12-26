"""Public articles shared directly into Stella. No browser session or active page content."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
import zlib
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup
from fastapi import HTTPException

from .article_authors import identify_author
from .article_text import html_to_processing_text, is_meaningful_article_text
from .article_web_import import HEADERS, parse_webpage_html
from .public_web_search import public_get


_INCOMPLETE = ("未收录。未取得完整网页正文。可用 WorkBuddy 已获授权的网页阅读能力读取原文，"
               "沿用 request_id 提交 url、title、完整纯文本 content、toc、summary 和 claims，并说明纯文本无法保留网页样式。"
               "仍不可读时请用户补发正文或文件。")
_UNCERTAIN = ("未收录。内容用途不明确，请在 WorkBuddy 用 AskUserQuestion 提供合适选项（收录原文、"
              "记待办、暂不处理）。用户选择收录后沿用 request_id，传 intent=explicit。")
_LEGAL = re.compile(
    r"民法典|新法新规|民商法|行政法|经济法|商法|宪法|法理学|刑法|诉讼法|仲裁法|公司法|劳动法|知识产权|法律|法学|司法解释|法释〔|法条|"
    r"人民法院|人民检察院|最高法|最高检|判决书|裁定书|裁决书|指导性案例|裁判案例|裁判文书|裁判要旨|裁判规则|"
    r"中华人民共和国.{1,18}法|行政法规|条例|法治|行政复议|检察机关|合同纠纷|违约责任|侵权责任|执行异议|诉讼|仲裁|法答网|司法案例|审判实务|审判研究|刑事|辩护|辩护人|律师实务"
)
_PROMOTION = re.compile(
    r"扫码报名|报名方式|报名费|立即报名|报名通道|培训时间|开课时间|培训费|课程安排|课程大纲|"
    r"招生简章|招募令|限时优惠|讲座预告|会议通知|招聘启事"
)
_FORMAT = re.compile(r"司法解释|法律法规|裁决书|法释〔|新规|解读|评析|研究|浅析|论证|辨析|适用|实务|释义|解答|修订|施行|案例|规定|裁判|判决|裁定|要旨|第[一二三四五六七八九十百]+条")
_BLOCKED = re.compile(r"安全验证|验证后继续访问|环境异常|访问过于频繁|内容已被发布者删除|登录后(?:查看|阅读)|订阅后(?:查看|阅读)|付费后阅读|剩余内容请")


def _web_url(value):
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower().rstrip(".")
        if not host or host == "localhost" or host.endswith((".local", ".localhost", ".internal")):
            return False
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host:
                return False
        else:
            if not address.is_global or address.is_multicast:
                return False
        if re.search(r"(?:^|[?&])(?:access_token|auth_token|password|x-amz-signature|x-oss-signature)=", parts.query, re.I):
            return False
        return (parts.scheme in ("http", "https")
                and parts.port in (None, 80, 443) and parts.username is None
                and not re.search(r"[\\\s\x00-\x1f\x7f]", value))
    except ValueError:
        return False


_UNSAFE = "未收录。仅允许读取公开文章，不能访问内网、带凭据或私密的链接。请勿改用其他工具访问该地址。"


class IncompletePage(HTTPException):
    def __init__(self):
        super().__init__(422, _INCOMPLETE)


class _PublicTransport(httpx.AsyncHTTPTransport):
    async def handle_async_request(self, request):
        # Connect to the checked IP. Preserve the original Host and TLS name.
        host = request.url.raw_host.decode("ascii")
        port = request.url.port or (443 if request.url.scheme == "https" else 80)
        results = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        ips = [ipaddress.ip_address(row[4][0]) for row in results]
        if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
            raise HTTPException(422, _UNSAFE)
        ip = min(ips, key=lambda addr: addr.version)
        headers = request.headers.copy()
        headers.pop("cookie", None)
        target = httpx.Request("GET", request.url.copy_with(host=str(ip)), headers=headers,
                               extensions={**request.extensions, "sni_hostname": host})
        return await super().handle_async_request(target)


async def _public_page(url):
    async def allowed(link):
        if not _web_url(link):
            raise HTTPException(422, _UNSAFE)
        return True

    # WeChat inlines several MB of application scripts in even a short article.
    limit = 12 * 1024 * 1024 if urlsplit(url).hostname == "mp.weixin.qq.com" else 3_000_000
    async with httpx.AsyncClient(headers={**HEADERS, "Accept-Encoding": "gzip, deflate"}, trust_env=False,
                                 transport=_PublicTransport(trust_env=False, limits=httpx.Limits(max_keepalive_connections=0)),
                                 follow_redirects=False) as client:
        return await public_get(client, url, host_validator=allowed, timeout=9, max_bytes=limit)


def _read_page(url):
    try:
        response = asyncio.run(asyncio.wait_for(_public_page(url), timeout=24))
    except (ValueError, OSError, httpx.InvalidURL, httpx.HTTPError, asyncio.TimeoutError, zlib.error) as exc:
        raise IncompletePage() from exc
    final = str(response.url)
    if response.status_code != 200 or "html" not in response.headers.get("content-type", "").lower():
        raise IncompletePage()
    try:
        markup = response.content.decode("utf-8", "replace") if response.url.host == "mp.weixin.qq.com" else response.text
        article = parse_webpage_html(markup, final, public_share=True)
    except ValueError as exc:
        raise IncompletePage() from exc
    html = article["content"]
    if len(html) > 3_000_000:
        raise IncompletePage()
    # The imported fragment can be opened later in the reader. Do not keep
    # private/credentialed resource URLs, even if embedded by a public page.
    hints = []
    if "<img" in html or "<a " in html or "<h" in html:
        soup = BeautifulSoup(html, "html.parser")
        changed = False
        for node in soup.select("img[src],a[href]"):
            attr = "src" if node.name == "img" else "href"
            if not node[attr].startswith(("#", "mailto:", "data:image/")) and not _web_url(node[attr]):
                changed = True
                if attr == "src":
                    node.decompose()
                else:
                    del node[attr]
        if changed:
            html = str(soup)
        # Plain text alone loses the typography the model needs to distinguish
        # headings from short prose. Hints never become the submitted outline.
        remaining = 3600
        for heading in soup.select("h1,h2,h3,h4,h5,h6"):
            label = " ".join(heading.get_text().split())
            if not 1 <= len(label) <= 180 or heading.find_parent(["figure", "blockquote", "table", "li", "pre"]):
                continue
            remaining -= len(json.dumps(label, ensure_ascii=False).encode()) + 2
            if remaining < 0:
                break
            hints.append(label)
    return article["title"], html_to_processing_text(html), {
        "byline": article["author"], "account": article["account"], "web_html": html, "heading_hints": hints,
    }


def shared_article(item):
    """Return the extracted title, plain text and source metadata before the write."""
    url = item.url
    if not _web_url(url):
        raise HTTPException(422, _UNSAFE)
    if item.content is None:
        title, text, metadata = _read_page(url)
    elif item.title:
        title, text, metadata = item.title, item.content, {}
    else:
        raise HTTPException(422, "提供正文时须同时提供文章标题。")
    title, text = " ".join(title.split()), text.strip()
    if (not title or len(title) > 200 or len(text) > 200000 or text == title
            or _BLOCKED.search(title + text[:1000]) or not is_meaningful_article_text(text, min_len=50)):
        raise IncompletePage()
    if item.intent == "auto":
        # A navigation/footer disclaimer is not evidence of a legal article.
        evidence = re.split(r"法律声明|免责声明|版权声明", title + "\n" + text[:2000], maxsplit=1)[0]
        signals = set(_LEGAL.findall(evidence))
        if re.search(r"运动会|赛事|球赛|运动员|参赛选手", evidence):
            signals.difference_update({"裁判案例", "裁判规则", "裁判要旨"})
        if (_PROMOTION.search(evidence) or not signals
                or not (_FORMAT.search(evidence) or len(signals) >= 2)
                or re.search(r"模板|范本|空白表格|课程预告|培训通知|邀请函", title)):
            raise HTTPException(422, _UNCERTAIN)
    html = metadata.pop("web_html", "")
    hints = metadata.pop("heading_hints", [])
    return title, text, {"source_type": "url", "source_url": url, "web_html": html,
                         "heading_hints": hints,
                         "auto_author": identify_author(title, text, url, **metadata)}

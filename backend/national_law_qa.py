"""Resolve explicit legal titles against the current official edition only."""
from __future__ import annotations

import re
from typing import NamedTuple

from . import national_law_mcp as npc
from .article_structure import STRUCTURAL_RE
from .ask_local_search import _PROVISION_HEADING_RE, _provision_spans
from .article_paragraphs import _plain_article_text
from .legal_provisions import (
    _NUMBER, _number, exact_provision_requests, law_title_key, matches_law_title,
)


_ALIASES = {
    "民诉": "民事诉讼法", "民诉法": "民事诉讼法", "刑诉": "刑事诉讼法", "刑诉法": "刑事诉讼法",
    "行诉法": "行政诉讼法", "民诉法解释": "最高人民法院关于适用《中华人民共和国民事诉讼法》的解释",
    "民诉解释": "最高人民法院关于适用《中华人民共和国民事诉讼法》的解释",
}
_ARTICLE = re.compile(rf"第({_NUMBER})条(?:之({_NUMBER}))?")


class Lookup(NamedTuple):
    title: str
    numbers: tuple[int, ...]  # Empty for an article count.


def parse_lookup(question: str):
    """Only self-contained requests for a count or literal text, never analysis."""
    text = re.sub(r"\s+", "", question or "").rstrip("？?。！!")
    if not text or len(text) > 200:
        return None
    text = re.sub(r"^(?:请问|请查询|查询|查一下|请提供|请列出|帮我查(?:一下)?|我国|现行有效的?|现行的?)+", "", text)
    count = re.fullmatch(r"(.+?)(?:全文|全法)?(?:总计|总共|一共|共)?(?:有|为)?(?:多少|几)条(?:文|规定)?", text)
    if count:
        title = count[1]
        numbers = ()
    else:
        text = re.sub(r"^(民诉|刑诉)(?=第)", r"\1法", text)
        targets = exact_provision_requests(text + "原文" if text.endswith("条") else text)
        if not targets or len({t for t, _ in targets}) != 1:
            return None
        title = targets[0][0]
        numbers = tuple(n for _, n in targets)
    if title.startswith("《") and title.endswith("》"):
        title = title[1:-1]
    title = _ALIASES.get(title, title)
    if (not re.fullmatch(r"[\u3400-\u9fff《》（）()]{1,110}(?:法典|法|条例|规定|办法|规则|解释|决定)", title)
            or re.search(r"^(?:请|帮|该|此|这|上述|上面|前述|本法|如何|解读|分析|对比|比较|解释|结合|根据|依据)", title)
            or re.search(r"修订前|修改前|旧版|草案|原来的|(?:法典?|》)[和与及].+法", title)):
        return None
    return Lookup(title, numbers)


def _toc_labels(toc):
    if not isinstance(toc, dict):
        return
    title = str(toc.get("title") or "").strip()
    if _ARTICLE.fullmatch(title):
        yield title
    for child in toc.get("children") or []:
        yield from _toc_labels(child)


def _count(labels):
    """Require consecutive primary and inserted numbers, rejecting duplicates."""
    last = suffix = total = 0
    for label in labels:
        match = _ARTICLE.fullmatch(label)
        if not match:
            return 0
        number = _number(match[1])
        if match[2]:
            if not last or number != last or _number(match[2]) != suffix + 1:
                return 0
            suffix += 1
        elif number == last + 1:
            last, suffix = number, 0
        else:
            return 0
        total += 1
    return total


def _article_text(span):
    # The next chapter heading may appear before the next article heading.
    lines = []
    for line in span["text"][len(span["heading"]):].strip().splitlines():
        if STRUCTURAL_RE.fullmatch(line.strip()) or line.strip() in {"附则", "附　则", "附件"}:
            break
        if line.strip():
            lines.append(line.strip())
    return span["heading"] + "　" + "\n\n".join(lines) if lines else ""


async def lookup(target: Lookup, load_document):
    """Return verified text, source and trace; never substitute a similarly named law."""
    search = await npc.search_national_laws(target.title, search_scope="title", exact=True, statuses=[3], limit=15)
    key = law_title_key(target.title)
    matches = [row for row in search["results"] if row["status_code"] == 3 and matches_law_title(row["title"], key)]
    if len(matches) != 1:
        return "国家法规库未能唯一确定这部法规的现行有效版本。请用《法规全称》加条号或“共多少条”重试。", [], ["按法规标题检索现行有效版本，未能唯一匹配"], False
    detail = await npc.get_national_law_detail(matches[0]["bbbs"])
    if detail["status_code"] != 3 or not matches_law_title(detail["title"], key):
        raise npc.NationalLawError("国家法规库的标题或效力信息发生变化，请重新检索。")
    title = detail["title"]
    source = dict(name="国家法律法规数据库", title=title, url=detail["source_url"],
                  status=detail["status_label"], bbbs=detail["bbbs"])
    trace = [f"在国家法律法规数据库核对《{title}》及其效力状态"]
    toc = detail.get("toc")
    total = 0
    if not target.numbers and isinstance(toc, dict) and matches_law_title(str(toc.get("title") or ""), key):
        total = _count(_toc_labels(toc))
    if total:
        trace.append("按官方目录逐条核对条号和增补条文")
    else:
        _, html, _ = await load_document(detail["bbbs"], detail)
        if not target.numbers:
            total = _count(m[1] for m in _PROVISION_HEADING_RE.finditer(_plain_article_text(html)))
            trace.append("目录不足，以官方正文中的连续条号核对条数")
    if target.numbers:
        spans = _provision_spans(html, target.numbers)
        texts = [_article_text(spans[n]) if spans.get(n) else "" for n in target.numbers]
        if not all(texts):
            return f"已找到《{title}》，但未能从现行正文中完整定位所问条文。请核对条号或查看官方原文。", [source], trace, False
        body = f"《{title}》（现行有效）\n\n" + "\n\n".join(texts)
        trace.append("按独立条号从官方正文提取完整条文及各款")
    elif total:
        body = f"现行有效的《{title}》共 **{total} 条**。"
    else:
        return f"《{title}》的目录和正文未提供可连续核对的条号，暂无法确认总条数。", [source], trace, False
    return body + f"\n\n[国家法律法规数据库原文]({source['url']})", [source], trace, True

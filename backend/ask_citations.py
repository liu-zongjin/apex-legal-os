"""Parse model citations and verify their locations against local articles."""

from __future__ import annotations

import re
from typing import Any, Callable


def parse_cited_sources(answer: str, id_title_map: dict = None, paragraph_map: dict = None):
    """
    解析 AI 输出中的 [REF:...] 引用标记，返回 (clean_answer, cited_sources)。

    支持以下格式变体（AI 可能不严格遵守格式）：
    - [REF:46:中华人民共和国企业破产法]摘要[/REF]   ← 标准格式
    - [REF:46 中华人民共和国企业破产法]摘要[/REF]   ← AI 可能用空格代替第二个冒号
    - [REF:中华人民共和国企业破产法]摘要[/REF]      ← AI 直接用标题（无ID）

    id_title_map: {id: title} 字典，用于通过标题反查正确ID（修正AI给出的错误ID）
    """
    import re as _re

    # 构建标题→ID的反向映射（用于纠正AI的错误ID）
    title_to_id = {}
    if id_title_map:
        for art_id, art_title in id_title_map.items():
            # 精确匹配和部分匹配都建立索引
            title_to_id[art_title] = art_id
            # 去掉括号内容的简短标题也建立索引（如"企业破产法"→46）
            short = _re.sub(r'[（(].*?[）)]', '', art_title).strip()
            if short and short != art_title:
                title_to_id[short] = art_id

    paragraph_map = paragraph_map or {}

    # 新格式：[REF:文章ID:段落号]摘要[/REF]
    paragraph_ref_pattern = _re.compile(
        r'\[REF:(\d+):(\d+)\](.*?)\[/REF\]',
        _re.DOTALL
    )

    cited_sources = []
    seen_keys = set()

    for m in paragraph_ref_pattern.finditer(answer):
        art_id = int(m.group(1))
        para_idx = int(m.group(2))
        art_title = id_title_map.get(art_id, f"文章 {art_id}") if id_title_map else f"文章 {art_id}"
        excerpt = m.group(3).strip()
        para_info = paragraph_map.get((art_id, para_idx), {})
        key = (art_id, para_idx)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        cited_sources.append({
            "id": art_id,
            "article_id": art_id,
            "title": art_title,
            "paragraph_index": para_idx,
            "excerpt": excerpt[:240],
            "quote": para_info.get("text") or excerpt[:800],
            "char_start": para_info.get("char_start"),
            "char_end": para_info.get("char_end"),
            "heading": para_info.get("heading", ""),
        })

    # 宽容的旧正则：[REF:可选数字+可选冒号/空格+标题]摘要[/REF]
    ref_pattern = _re.compile(
        r'\[REF:(\d+[: ])?([^\]]+)\](.*?)\[/REF\]',
        _re.DOTALL
    )

    seen_ids = set()

    for m in ref_pattern.finditer(answer):
        if paragraph_ref_pattern.fullmatch(m.group(0)):
            continue
        raw_id_part = (m.group(1) or '').strip(' :')
        art_title = m.group(2).strip()
        art_excerpt = m.group(3).strip()

        # 确定文章ID：优先通过标题反查，其次用AI给的数字，最后为None
        art_id = None
        # 1. 先用标题反查（最可靠）
        if id_title_map:
            # 完整匹配
            if art_title in title_to_id:
                art_id = title_to_id[art_title]
            else:
                # 模糊匹配：看AI给的标题是否是某篇文章标题的子串
                for real_title, real_id in title_to_id.items():
                    if art_title in real_title or real_title in art_title:
                        art_id = real_id
                        art_title = real_title  # 用真实标题覆盖
                        break
        # 2. AI给了数字ID，且标题反查失败时，直接用（可能有误）
        if art_id is None and raw_id_part:
            try:
                candidate_id = int(raw_id_part)
                if id_title_map and candidate_id in id_title_map:
                    art_id = candidate_id
                    art_title = id_title_map[candidate_id]  # 用真实标题
            except ValueError:
                pass

        if art_id is None:
            continue  # 无法确定ID，跳过

        if art_id not in seen_ids and (art_id, None) not in seen_keys:
            seen_ids.add(art_id)
            cited_sources.append({
                "id": art_id,
                "article_id": art_id,
                "title": art_title,
                "excerpt": art_excerpt[:150],
                "quote": art_excerpt[:800],
            })

    # 从回答中清除引用标记
    clean_answer = paragraph_ref_pattern.sub('', answer)
    clean_answer = ref_pattern.sub('', clean_answer).strip()
    clean_answer = _re.sub(r'\[REF:[^\]]+\]', '', clean_answer)
    clean_answer = clean_answer.replace('[/REF]', '')
    clean_answer = _re.sub(r'\n{3,}', '\n\n', clean_answer).strip()

    return clean_answer, cited_sources


def finalize_qa_citations(
    answer: str,
    question: str,
    id_title_map: dict,
    allowed_article_ids: list | None,
    *,
    get_db: Callable[[], Any],
    search_paragraphs_for_qa: Callable[..., list[dict]],
):
    """Validate model citations against the DB and attach stable paragraph locations.

    Only explicit model citations whose quoted text is found in the allowed article
    are returned. Locating a quote does not establish that it supports a conclusion.
    """
    from difflib import SequenceMatcher

    allowed_ids = {int(i) for i in (allowed_article_ids or id_title_map.keys()) if i is not None}
    conn = get_db()
    candidates = search_paragraphs_for_qa(
        question, conn, top_k=16, article_ids=sorted(allowed_ids) if allowed_ids else None
    )
    paragraph_map = {(p["article_id"], p["paragraph_index"]): p for p in candidates}
    clean_answer, cited = parse_cited_sources(answer, id_title_map, paragraph_map)

    verified = []
    seen = set()
    for citation in cited:
        article_id = int(citation.get("article_id") or citation.get("id") or 0)
        if not article_id or (allowed_ids and article_id not in allowed_ids):
            continue
        paragraph_index = citation.get("paragraph_index")
        paragraph = paragraph_map.get((article_id, paragraph_index)) if paragraph_index else None
        if paragraph is None and paragraph_index:
            row = conn.execute(
                """SELECT article_id, paragraph_index, text, char_start, char_end, heading
                   FROM article_paragraphs WHERE article_id=? AND paragraph_index=?""",
                (article_id, int(paragraph_index)),
            ).fetchone()
            if row:
                paragraph = dict(row)

        # 模型偶尔会给出正确原文却写错段落号。段落号与引文内容明显不一致时，
        # 不信任编号，改为在本文候选段落中按文本相似度重新定位。
        claimed = (citation.get("excerpt") or "").strip()
        if paragraph is not None and len(claimed) >= 8:
            canonical = (paragraph.get("text") or paragraph.get("quote") or "").strip()
            similarity = SequenceMatcher(None, claimed[:500], canonical[:1200]).ratio()
            if claimed not in canonical and canonical not in claimed and similarity < 0.28:
                paragraph = None

        if paragraph is None:
            same_article = [p for p in candidates if int(p["article_id"]) == article_id]
            claimed = (citation.get("excerpt") or citation.get("quote") or "").strip()
            if not same_article:
                rows = conn.execute(
                    """SELECT article_id, paragraph_index, text, char_start, char_end, heading
                       FROM article_paragraphs WHERE article_id=? ORDER BY paragraph_index""",
                    (article_id,),
                ).fetchall()
                same_article = [dict(row) for row in rows]
            if same_article and claimed:
                paragraph = next((p for p in same_article if claimed in (p.get("text") or "")), None)
        if paragraph is None or not claimed or claimed not in (paragraph.get("text") or paragraph.get("quote") or ""):
            continue

        key = (article_id, int(paragraph["paragraph_index"]))
        if key in seen:
            continue
        seen.add(key)
        quote = (paragraph.get("text") or paragraph.get("quote") or "").strip()
        verified.append({
            "id": article_id,
            "article_id": article_id,
            "title": id_title_map.get(article_id, citation.get("title") or f"文章 {article_id}"),
            "paragraph_index": int(paragraph["paragraph_index"]),
            "heading": paragraph.get("heading") or "",
            "quote": quote,
            "excerpt": quote[:240],
            "char_start": paragraph.get("char_start"),
            "char_end": paragraph.get("char_end"),
            "verified": True,
        })

    # A matching quote may establish location, but never invent a citation for
    # a deadline merely because a different paragraph contains the same number.
    if any(marker in question for marker in ('期限', '多久', '多少天', '审限', '时限')):
        deadline_pattern = re.compile(r'[零〇一二三四五六七八九十百千万两\d]+(?:个?月|日|天|年|小时)')
        deadlines = set(deadline_pattern.findall(clean_answer))
        if deadlines:
            verified = [item for item in verified if deadlines.intersection(deadline_pattern.findall(item.get('quote') or ''))]
    conn.close()
    return clean_answer, verified

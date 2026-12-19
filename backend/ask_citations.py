"""Parse model citations and verify their locations against local articles."""

from __future__ import annotations

import re
from collections import defaultdict
from contextlib import closing
from typing import Any, Callable

from .evidence_semantics import evidence_gap


_PARAGRAPH = re.compile(r'\[REF:(\d{1,18}):(\d{1,18})\](.*?)\[/REF\]', re.DOTALL)
_REFERENCE = re.compile(r'\[REF:(?:(\d{1,18})[: ])?([^\]]+)\](.*?)\[/REF\]', re.DOTALL)


def parse_cited_sources(answer: str, id_title_map: dict = None, paragraph_map: dict = None, *, for_review=False):
    """Accept paragraph references and the legacy ID/title or title-only form."""
    titles = id_title_map or {}
    aliases = defaultdict(set)
    for ident, title in titles.items():
        aliases[title].add(ident)
        short = re.sub(r'[（(].*?[）)]', '', title).strip()
        if short:
            aliases[short].add(ident)

    cited, seen = [], set()
    for pattern in (_PARAGRAPH, _REFERENCE):
        for match in pattern.finditer(answer):
            paragraph = pattern is _PARAGRAPH
            if not paragraph and _PARAGRAPH.fullmatch(match[0]):
                continue
            ident = int(match[1]) if match[1] else None
            index = int(match[2]) if paragraph else None
            if not paragraph:
                title = match[2].strip().strip('《》')
                candidates = aliases.get(title, set())
                # A unique title can recover an unknown ID. Never override an
                # existing article's identity or guess between two versions.
                if ident not in candidates:
                    if ident in titles or len(candidates) != 1:
                        continue
                    ident, = candidates
            key = ident, index
            if not for_review and key in seen:
                continue
            seen.add(key)
            excerpt = match[3].strip()
            item = dict(id=ident, article_id=ident, title=titles.get(ident, f'文章 {ident}'),
                        excerpt=excerpt if for_review else excerpt[:240 if paragraph else 150],
                        quote=excerpt[:800])
            if paragraph:
                info = (paragraph_map or {}).get(key, {})
                item.update(paragraph_index=index, quote=info.get('text') or item['quote'],
                            char_start=info.get('char_start'), char_end=info.get('char_end'),
                            heading=info.get('heading', ''))
            cited.append(item)
    clean = _REFERENCE.sub('', answer)
    clean = re.sub(r'\[REF:[^\]]+\]|\[/REF\]', '', clean)
    return re.sub(r'\n{3,}', '\n\n', clean).strip(), cited


def visible_article_text(scope, *, articles=(), parts=(), approved=(), article_id=None, paragraphs=None):
    """Map each supplied original to its own ID, after model budget clipping.

    Use the records assembled by the caller, never an ID read from article
    content. Catalog entries, model summaries and unrelated records cannot
    turn a quote into evidence, even if their wording happens to match.
    """
    seen = scope.get('seen_sections')
    if seen is None:
        # A direct adapter may receive the assembled messages without fitting.
        seen = {label: [text] for label, text in scope.get('sections', [])}
    visible = defaultdict(list)
    if article_id is not None:
        for text in seen.get('article_paragraphs', []):
            if not paragraphs:
                visible[article_id].append((None, text))
                continue
            for marker in re.finditer(r'(?m)^\[REF:(\d{1,18}):(\d{1,18})\][^\n]*\n', text):
                ident, index = int(marker[1]), int(marker[2])
                p = paragraphs.get((ident, index))
                if p and text.startswith(p['text'], marker.end()):
                    visible[ident].append((index, p['text']))
        return visible

    shown = seen.get('local_articles', []) + seen.get('collection_articles', [])
    for source, part in zip(articles, parts):
        # A fitted section can keep a whole record or end partway through
        # the last one. Match the actual record prefix before taking its body.
        heading = re.search(r'\n正文(?:节选|（[^\n]*?）)?：', part)
        if not heading:
            continue
        for text in shown:
            pos = text.find(part[:heading.end()])
            if pos >= 0:
                sent = text[pos:pos + len(part)]
                if part.startswith(sent):
                    visible[source['id']].append((None, sent[heading.end():]))
    for citation in approved:
        ident, index, quote = citation['article_id'], citation['paragraph_index'], citation['quote']
        reference = f'[REF:{ident}:{index}]{quote}[/REF]'
        if any(reference in text for text in seen.get('approved_knowledge', [])):
            visible[ident].append((index, quote))
    return visible


def _locate(conn, candidates, citation, visible):
    """Use exact text, including the end of long quotes. Recover only a unique location."""
    ident = citation['article_id']
    index = citation.get('paragraph_index')
    claimed = citation['excerpt']
    if not claimed:
        return None
    locations = None if visible is None else {
        n for n, text in visible.get(ident, ()) if claimed in text
    }
    if locations is not None and not locations:
        return None

    def eligible(p):
        return (p['article_id'] == ident and claimed in p['text']
                and (locations is None or None in locations or p['paragraph_index'] in locations))

    hits = [p for p in candidates if eligible(p)]
    direct = next((p for p in hits if p['paragraph_index'] == index), None)
    # A numbered paragraph can be trusted only when its marker was supplied.
    # In an unnumbered excerpt the same words may occur in a hidden passage.
    numbered = locations is None or (index is not None and index in locations)
    if direct and numbered:
        return direct
    if visible is None and any(p['article_id'] == ident for p in candidates):
        return hits[0] if len(hits) == 1 else None
    rows = conn.execute(
        """SELECT article_id, paragraph_index, text, char_start, char_end, heading
           FROM article_paragraphs WHERE article_id=? AND instr(text, ?) > 0
           ORDER BY paragraph_index=? DESC LIMIT 2""", (ident, claimed, index)).fetchall()
    if rows and (len(rows) == 1 or (numbered and rows[0]['paragraph_index'] == index)) and eligible(rows[0]):
        return dict(rows[0])
    return None


def _locate_joined_lines(conn, citation, visible):
    """A single indexed paragraph may store original line breaks as spaces."""
    ident, claimed = citation['article_id'], citation['excerpt']
    if visible is None or 'paragraph_index' in citation or not 0 < len(claimed) <= 4000:
        return None
    compact = claimed.replace('\n', '')
    shown = [text for n, text in visible.get(ident, ()) if n is None and len(text) <= 32768
             and '\n' in text and compact in text.replace('\n', '')]
    if not compact or not shown:
        return None
    # A clipped last line or a repeated passage outside the excerpt is not evidence.
    row = conn.execute("SELECT substr(content, 1, 32769) FROM articles WHERE id=?", (ident,)).fetchone()
    if not row or not row[0] or len(row[0]) > 32768:
        return None
    source = row[0]
    flat = source.replace('\n', '')
    pos = flat.find(compact)
    if pos < 0 or flat.find(compact, pos + 1) >= 0:
        return None
    offsets = [i for i, ch in enumerate(source) if ch != '\n']
    start, end = offsets[pos], offsets[pos + len(compact) - 1] + 1
    quote = source[start:end]
    if ((start and source[start - 1] != '\n') or (end < len(source) and source[end] != '\n')
            or '\n' not in quote or claimed not in (quote, compact)):
        return None
    indexed = [(None, text.replace('\n', ' ')) for text in shown if quote in text]
    p = _locate(conn, (), dict(citation, excerpt=quote.replace('\n', ' ')), {ident: indexed})
    if (p and p['char_start'] is not None and p['char_end'] is not None
            and 0 <= p['char_start'] <= start and end <= p['char_end'] <= len(source)
            and source[p['char_start']:p['char_end']].replace('\n', ' ') == p['text']):
        return dict(p, text=quote)
    return None


def finalize_qa_citations(
    answer: str,
    question: str,
    id_title_map: dict,
    allowed_article_ids: list | None,
    *,
    get_db: Callable[[], Any],
    search_paragraphs_for_qa: Callable[..., list[dict]],
    visible=None,
    warnings=None,
    require_citations=False,
):
    """Check the original in both the current model input and the selected local scope."""
    allowed_ids = {int(i) for i in (id_title_map if allowed_article_ids is None else allowed_article_ids)}
    if visible is not None:
        allowed_ids.intersection_update(visible)
    clean, cited = parse_cited_sources(answer, id_title_map, for_review=True)
    eligible = [c for c in cited if c['article_id'] in allowed_ids]
    verified, seen = [], set()
    invalid = len(eligible) < answer.count('[REF:')
    if eligible:
        with closing(get_db()) as conn:
            candidates = search_paragraphs_for_qa(
                question, conn, top_k=16, article_ids=sorted(allowed_ids))
            for citation in eligible:
                p = _locate(conn, candidates, citation, visible)
                if not p:
                    p = _locate_joined_lines(conn, citation, visible)
                # A model can enclose a leading document title in book marks.
                # Only recover the exact unmarked text in the supplied paragraph.
                title, excerpt = citation['title'], citation['excerpt']
                if (not p and visible is not None and title and excerpt.startswith(f'《{title}》')
                        and len(excerpt) > len(title) + 2):
                    bare = title + excerpt[len(title)+2:]
                    if (citation.get('paragraph_index'), bare) in visible[citation['article_id']]:
                        citation = dict(citation, excerpt=bare)
                        p = _locate(conn, candidates, citation, visible)
                if not p:
                    invalid = True
                    continue
                ident, index = p['article_id'], p['paragraph_index']
                if (ident, index) in seen:
                    continue
                seen.add((ident, index))
                quote = p['text'].strip()
                if visible is not None and not any(quote in text and n in (None, index)
                                                   for n, text in visible[ident]):
                    quote = citation['excerpt']
                verified.append(dict(id=ident, article_id=ident, title=id_title_map.get(ident, citation['title']),
                                     paragraph_index=index, heading=p.get('heading') or '', quote=quote,
                                     excerpt=quote[:240], char_start=p.get('char_start'),
                                     char_end=p.get('char_end'), verified=True))

    if any(marker in question for marker in ('期限', '多久', '多少天', '审限', '时限')):
        deadline_pattern = re.compile(r'[零〇一二三四五六七八九十百千万两\d]+(?:个?月|日|天|年|小时)')
        deadlines = set(deadline_pattern.findall(clean))
        if deadlines:
            verified = [item for item in verified if deadlines.intersection(deadline_pattern.findall(item['quote']))]

    if warnings is not None:
        if invalid or (require_citations and not verified):
            warnings.append('部分引用缺失，或无法同时在本轮提供的材料和所选原文中定位。相关结论请核对原文后使用。')
        # One unambiguous assertion and one citation. A list of sources at the
        # end of a multi-claim answer does not identify which source backs what.
        if len(verified) == 1 and len(cited) == 1 and not re.search(r'[。！？；\n]', clean.rstrip('。！？；')):
            gap = evidence_gap(clean.replace('**', ''), [verified[0]['quote']])
            if gap:
                warnings.append('待核实。' + gap)
    return clean, verified

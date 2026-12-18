"""Bound public case previews to a saved message, a docket and a literal passage."""
from __future__ import annotations

import asyncio
import hashlib
import re
from urllib.parse import unquote, urlsplit

import httpx

from .public_case_discovery import _docket_key, _parse_document, _source_group, parse_page
from .public_case_semantics import _contains_quote
from .public_case_web import _CASE_NUMBER_RE, _page_cache_store, cached_page


def _key(url, number, indexed):
    identity = url + '\n' + _docket_key(number)
    return 'case-text:' + ('index:' if indexed else 'page:') + hashlib.sha256(identity.encode()).hexdigest()


def result_sources(cases):
    """Keep the actual retrieved text in the existing local page cache only."""
    from .case_search_report import report_evidence
    cards, pages = [], {}
    for case in cases:
        url, number = case['source_url'], case['case_number']
        text = case.pop('_source_text', '')
        indexed = bool(case.get('indexed_copy'))
        database = case.get("source_kind") == "case_mcp"
        if text and not database:
            pages[_key(url, number, indexed)] = text
        assessment = case['semantic_assessment']
        card = dict(title=case['title'], url=url, source_type='case_mcp' if database else 'public_case', case_number=number,
                    excerpt=assessment['quote'], indexed_copy=indexed)
        if assessment['stance'] == 'related':
            # A reference has a verified passage but is never affirmative evidence.
            card.update(report_evidence(case,passages=assessment['quote']))
        else:
            card.update(report_evidence(case))
        if not card.get('report_case'):
            card['report_unavailable'] = '缺少可独立核对的连续裁判理由'
        cards.append(card)
    _page_cache_store(pages)
    return cards


def saved_reference(data, index):
    """Older cards may have only a URL and title. Their text is a locator, not proof."""
    sources = data.get('sources') or []
    if not 0 <= index < len(sources):
        return None
    source = sources[index]
    if not isinstance(source,dict) or source.get('source_type') != 'public_case':
        return None
    url, title = source.get('url'), source.get('title')
    if not isinstance(url,str) or not isinstance(title,str) or not url.startswith(('https://','http://')):
        return None
    try:
        target = urlsplit(url)
        if not target.hostname or target.username is not None or target.port not in (None,80,443):
            return None
    except ValueError:
        return None
    saved = source.get('report_case') or {}
    if not isinstance(saved,dict):
        return None
    number = source.get('case_number') or saved.get('number')
    quote = source.get('excerpt') or saved.get('excerpt')
    indexed = source.get('indexed_copy',saved.get('indexed_copy'))
    if not number or not quote:
        if (data.get('context') or {}).get('type') != 'public_web_cases':
            return None
        blocks = re.split(r'(?m)^## \d+\. ',data.get('answer',''))[1:]
        matches = [b for b in blocks if b.startswith(title+'\n案号：') and '[查看原文]('+url+')' in b]
        if len(matches)!=1:
            return None
        block = matches[0]
        header = re.match(r'案号：([^；\n]+)；法院：',block[len(title)+1:])
        passage = re.search(r'\n法院说理：\n> ([^\n]+(?:\n> [^\n]+)*)',block)
        if not header or not passage:
            return None
        number, quote = header[1], passage[1].replace('\n> ','\n')
        indexed = '索引留存' in block
    if (not isinstance(number,str) or not _CASE_NUMBER_RE.fullmatch(number)
            or not isinstance(quote,str) or not 10<=len(quote)<=2000):
        return None
    return dict(title=title,url=url,number=number,quote=quote,indexed=bool(indexed))


def _matches(case, ref):
    return bool(case and _docket_key(case['case_number'])==_docket_key(ref['number'])
                and _contains_quote(ref['quote'],case['holding']))


def cached_judgment(ref):
    from .public_case_web import cached_source_record, parse_judgment_page
    for indexed in dict.fromkeys([ref['indexed'],False,True]):
        row = cached_page(_key(ref['url'],ref['number'],indexed))
        if row:
            case = _parse_document(ref['title'],ref['url'],row['wikitext'],[],indexed=indexed,keep_text=True)
            if _matches(case,ref):
                return dict(case,cached_at=row['created_at'])
    if urlsplit(ref['url']).hostname=='zh.wikisource.org':
        title = unquote(urlsplit(ref['url']).path.split('/',2)[-1]).replace('_',' ')
        page = cached_source_record(title)
        if page:
            case = parse_judgment_page(title,page['source_text'])
            if _matches(case,ref):
                return dict(case,_source_text=page['body_text'],cached_at=page['cached_at'])
    return None


async def _restore(ref):
    """Only revisit recognized archives. No caller-provided destinations or queries."""
    from .public_case_indexes import search_exa
    from .public_case_transport import CaseRoutes
    from .public_case_web import USER_AGENT
    url = ref['url']
    if _source_group(url) != 'archive':
        return None
    target = urlsplit(url)
    if target.username is not None or target.port not in (None,80,443) or target.query or target.fragment:
        return None
    async def from_index():
        # Use only a public docket or a Wikisource document path, never the
        # user's question, local metadata or excerpt.
        query = [ref['number']]
        if target.hostname == 'zh.wikisource.org':
            match = re.fullmatch(r'/(?:wiki|zh-hans|zh-cn)/([^/]+)',target.path)
            title = unquote(match[1]).replace('_',' ') if match else ''
            if re.fullmatch(r'[^/\\?#\x00-\x1f]{2,220}(?:判决书|裁定书)',title):
                query.insert(0,title)
        rows = await search_exa(query,(target.hostname,),page_chars=15000)
        for label, link, _, text in rows:
            if urlsplit(link).hostname != target.hostname or not text:
                continue
            case = _parse_document(label,link,text,[],indexed=True,keep_text=True)
            if _matches(case,ref):
                return case

    async def from_site():
        client=CaseRoutes({'User-Agent':USER_AGENT})
        try:
            response=await client.public_get(url, document=True)
            if response.is_success and 'html' in response.headers.get('content-type',''):
                case = parse_page(ref['title'],str(response.request.url),response.content,[],require_caption=True,keep_text=True)
                if _matches(case,ref):
                    return case
        finally:
            await client.aclose()

    for read in ((from_index,from_site) if ref['indexed'] else (from_site,from_index)):
        try:
            case = await asyncio.wait_for(read(),timeout=12)
        except (asyncio.TimeoutError,httpx.HTTPError,ValueError):
            continue
        if case:
            return case
    return None


async def preview_source(data, index):
    ref = saved_reference(data,index)
    if not ref:
        raise ValueError('未找到与此回答对应的裁判来源。')
    case = cached_judgment(ref)
    if not case:
        try:
            case = await asyncio.wait_for(_restore(ref),timeout=25)
        except (asyncio.TimeoutError,httpx.HTTPError,ValueError):
            case = None
        if case and case.get('_source_text'):
            _page_cache_store({_key(ref['url'],ref['number'],case.get('indexed_copy')):case['_source_text']})
    if not case or not case.get('_source_text'):
        return dict(excerpt=ref['quote'],case_number=ref['number'],excerpt_only=True)
    return dict(body_text=case['_source_text'],excerpt=ref['quote'],case_number=case['case_number'],
                court=case.get('court'),judgment_date=case.get('judgment_date'),cached_at=case.get('cached_at'),
                indexed_copy=bool(case.get('indexed_copy')))

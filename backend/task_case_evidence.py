"""Check agent citations against the original version and pages supplied by this task."""
from __future__ import annotations

from collections import Counter, defaultdict
import re

from fastapi import HTTPException

from .case_folder_materials import _key
from .case_source_preview import CitationIndex
from .case_visualization import _review_digest
from .evidence_semantics import quote_context, support_gap
from .task_case_scope import _original, _text


def mark_page_read(task, action, result):
    """Only called for successful material reads. A search result is not a read."""
    number = result['file_id']
    pages = task.setdefault('citation_pages', {}).setdefault(number, {})
    if action == 'workspace':
        pages[0] = None  # The complete file was handed over, not necessarily read by the model.
    elif action in ('read', 'document', 'image'):
        for part in (result, *result.get('_document_parts', ())):
            page = part['source_page']
            if part.get('embedded_image') or (action == 'image' and part.get('embedded_images')):
                continue
            if part.get('image_jpeg'):
                pages[page] = None
            elif part.get('text') and pages.get(page, ()) is not None:
                # Long documents can be served in several pieces on one
                # logical page. Record offsets only, never a copy of the text.
                start = part.get('offset', 0)
                end = start + len(part['text'])
                spans = []
                for a, b in sorted((*pages.get(page, ()), (start, end))):
                    if spans and a <= spans[-1][1]:
                        spans[-1] = (spans[-1][0], max(b, spans[-1][1]))
                    else:
                        spans.append((a, b))
                pages[page] = tuple(spans)


def _native_text(path, pdf, page):
    from .case_file_parser import parse_file
    if pdf is not None:
        if page > len(pdf):
            return '', '引用页码超出原件范围。'
        from .file_vision import profile_page
        # A full-page scan may also carry a hidden OCR text layer.
        text, visual = profile_page(pdf[page - 1], min_image_coverage=.5)
        if visual:
            return '', '扫描页须对照原图复核。'
    else:
        text = _text(path, pdf, page, lambda file, allow: parse_file(file, False, ocr_page=None))
    return (text, '') if text.strip() else ('', '未取得原生文字，扫描件须对照原图复核。')


def verify_references(task, get_db, refs):
    """Return contexts only to the local checker. Never persist or transmit surrounding text."""
    scope = task.get('materials')
    entries = scope.entries if scope else {}
    counts = Counter(_key(item.name) for item in entries.values())
    counts.update(_key(name) for name in task.get('names', []))
    grouped = defaultdict(lambda: defaultdict(list))
    contexts = {}
    for ref in refs:
        number = ref.get('file_id')
        item = entries.get(number)
        if item is None or number not in task.get('opened', {}):
            ref['verification_note'] = '未提供可核实的原件编号或本次任务未调阅该原件。'
            continue
        if ref.get('path') and ref['path'] != item.name:
            ref['verification_note'] = '材料编号和文件名不一致，请核对原件。'
            continue
        ref['path'] = item.name
        if counts[_key(item.name)] != 1:
            ref['verification_note'] = '存在同名材料，请核对引用的原件。'
            continue
        version = _review_digest([item.relative, item.version])
        if ref.get('version', version) != version:
            ref['verification_note'] = '引文版本不符，请重新核对原件。'
            continue
        ref['version'] = version
        locator = ref.get('locator', '')
        match = re.fullmatch(r'第\s*(\d{1,6})\s*页', locator)
        page = ref.get('page', int(match[1]) if match else None)
        if item.suffix != '.pdf' and page is None:
            page = 1
        if (not page or match and int(match[1]) != page or item.suffix != '.pdf' and page != 1
                or item.suffix == '.pdf' and locator and not match):
            ref['verification_note'] = '请核对原件页码。PDF 请注明单一物理页。'
            continue
        seen = task.get('citation_pages', {}).get(number, {})
        if 0 not in seen and page not in seen:
            ref['verification_note'] = '本次任务未调阅该页。'
            continue
        ref['page'] = page
        if item.suffix == '.pdf':
            ref['locator'] = f'第 {page} 页'
        else:
            ref['locator'] = '原件正文，按引句定位'
        grouped[number][page].append(ref)

    # Bound the cost of a large or malformed reply. Read each cited original only once.
    remaining_bytes, remaining_pages, remaining_chars = 128 * 1024**2, 300, 1_200_000
    for number, pages in grouped.items():
        item = entries[number]
        error = '超出本次原件核对范围，请分组复核。'
        if scope.case_id and not get_db:
            error = '当前无法核对案件目录，请重新选材。'
        elif item.version[3] <= remaining_bytes and remaining_pages and remaining_chars > 0:
            remaining_bytes -= item.version[3]
            try:
                scope.verify(get_db, item)
                with _original(scope, item, for_reading=True) as (path, pdf):
                    for page, citations in pages.items():
                        if not remaining_pages or remaining_chars <= 0:
                            break
                        remaining_pages -= 1
                        text, note = _native_text(path, pdf, page)
                        remaining_chars -= len(text)
                        if remaining_chars < 0:
                            break
                        seen = task.get('citation_pages', {}).get(number, {})
                        spans = None if 0 in seen else seen.get(page, ())
                        if spans is None:
                            spans = [(0, len(text))]
                        index = None
                        for ref in citations:
                            quote = ref['quote']
                            matched = not note and len(quote) >= 4 and any(text.find(quote, a, b) >= 0 for a, b in spans)
                            if matched and (quote[0].isdigit() or quote[-1].isdigit()):
                                # A literal substring may be only the tail of a larger amount.
                                index = index or CitationIndex([text])
                                matched = bool(index.find(quote, verbatim=True, source_spans=spans, limit=1))
                            if not matched:
                                ref['verification_note'] = note or '已调阅范围内未逐字命中引句，请核对原文和页码。'
                            else:
                                contexts[id(ref)] = quote_context(quote, text)
                                ref.update(verified=True, verification_note='已逐字匹配原文，证明力待复核。')
                scope.verify(get_db, item)
            except HTTPException as exc:
                error = ('原件或目录绑定已变化，请重新选材。' if exc.status_code == 409
                         else '无法读取原件，请对照原文复核。')
                for citations in pages.values():
                    for ref in citations:
                        contexts.pop(id(ref), None)
                        ref.update(verified=False, verification_note=error)
        for citations in pages.values():
            for ref in citations:
                ref.setdefault('verification_note', error)
    return contexts


def claim_gap(claim, refs, contexts, *, check_support=True):
    matches = [(ref['quote'], contexts[id(ref)]) for ref in refs if id(ref) in contexts]
    if not matches:
        return refs[0]['verification_note'] if refs else '未提供原文引句，结论待核。'
    return support_gap(claim, matches) if check_support else ''

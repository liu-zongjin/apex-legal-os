"""Locate literal citations and map them back to the original readable text."""
import re
import csv
import io
import json
import shutil
import subprocess
import time
import hashlib
import threading
import os
import sys
from array import array
from bisect import bisect_right
from collections import defaultdict, OrderedDict
from dataclasses import dataclass
from html import escape
from itertools import groupby, islice

from .citation_preview_cache import reuse_pdf_citation
from .file_text import read_docx_blocks

_PAGE_MARKER = re.compile(r'(?m)^【第[ \t]*\d+[ \t]*页】[ \t]*\r?(?:\n|$)')
_FULLWIDTH_ASCII = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
_LAYOUT_CHARACTERS = frozenset('\u00ad\u200b\u200c\u200d\u200e\u200f\ufeff')
_GROUPED_NUMBER = re.compile(r'(?<![\d.,，])\d{1,3}(?:[,，]\d{3})+(?!\d|[,，]\d)')


def _compact(text):
    text = text.translate(_FULLWIDTH_ASCII)
    separators = {i for match in _GROUPED_NUMBER.finditer(text) for i in range(*match.span()) if text[i] in ',，'}
    chars = []
    offsets = array('I')
    gap = None
    for i, char in enumerate(text):
        if char.isspace():
            gap = i
            continue
        if char in _LAYOUT_CHARACTERS or i in separators:
            continue
        # Word cells and paragraph breaks must not join two independent numbers.
        if gap is not None and chars and chars[-1].isdigit() and char.isdigit():
            chars.append(' ')
            offsets.append(gap)
        chars.append(char)
        offsets.append(i)
        gap = None
    return ''.join(chars), offsets


class CitationIndex:
    def __init__(self, parts):
        self.parts = tuple(parts)
        self.starts = []
        offset = 0
        for part in self.parts:
            self.starts.append(offset)
            offset += len(part) + 1
        self.text, self.offsets = _compact('\n'.join(self.parts))

    def find(self, quote):
        needle, _ = _compact(_PAGE_MARKER.sub('', quote))
        if len(needle) < 4:
            return []
        hits = []
        offset = 0
        while (start := self.text.find(needle, offset)) >= 0:
            end = start + len(needle)
            offset = end
            if needle[0].isdigit() and self._number_continues(start - 1, -1):
                continue
            if needle[-1].isdigit() and self._number_continues(end, 1):
                continue
            left, right = self.offsets[start], self.offsets[end - 1] + 1
            first = bisect_right(self.starts, left) - 1
            last = bisect_right(self.starts, right - 1) - 1
            ranges = []
            for part in range(first, last + 1):
                beginning = self.starts[part]
                lo, hi = max(0, left - beginning), min(len(self.parts[part]), right - beginning)
                if lo < hi:
                    ranges.append((part, lo, hi))
            if ranges:
                hits.append(ranges)
        return hits

    def _number_continues(self, position, direction):
        if not 0 <= position < len(self.text):
            return False
        adjacent = self.text[position]
        next_position = position + direction
        return adjacent.isdigit() or (adjacent == '.' and 0 <= next_position < len(self.text)
                                     and self.text[next_position].isdigit()
                                     and abs(self.offsets[next_position] - self.offsets[position]) == 1
                                     and abs(self.offsets[position - direction] - self.offsets[position]) == 1)


def _marked(text, ranges):
    parts = []
    offset = 0
    for start, end in ranges:
        parts.extend((escape(text[offset:start]), '<mark>', escape(text[start:end]), '</mark>'))
        offset = end
    parts.append(escape(text[offset:]))
    return ''.join(parts)


class WordPreview:
    def __init__(self, path):
        self.blocks = list(read_docx_blocks(path))
        parts = []
        self.part_blocks = []
        for block in self.blocks:
            cells = block.cells or (block.text,)
            parts.extend(cells)
            self.part_blocks.extend([block] * len(cells))
        self.index = CitationIndex(parts)

    def locator(self, hits):
        if len(hits) > 1:
            return f'Word · 匹配 {len(hits)} 处'
        if not hits:
            return ''
        first = self.part_blocks[hits[0][0][0]].location
        last = self.part_blocks[hits[0][-1][0]].location
        return f'Word {first}' if first == last else f'Word {first}至{last}'

    def html(self, hits):
        ranges = defaultdict(list)
        for hit in hits:
            for part, start, end in hit:
                ranges[part].append((start, end))
        parts = []
        index = 0
        for table, blocks in groupby(self.blocks, key=lambda block: block.table):
            if table:
                parts.append(f'<div class="word-table"><table><caption>第{table}表</caption><tbody>')
            for block in blocks:
                if block.cells:
                    end = index + len(block.cells)
                    styled = ' class="match"' if any(i in ranges for i in range(index, end)) else ''
                    label = escape(block.location.rsplit('表', 1)[-1])
                    cells = ''.join(f'<td>{_marked(cell, ranges.get(i, ()))}</td>'
                                    for i, cell in enumerate(block.cells, index))
                    parts.append(f'<tr{styled}><th scope="row">{label}</th>{cells}</tr>')
                    index = end
                else:
                    styled = ' class="match"' if index in ranges else ''
                    body = _marked(block.text, ranges.get(index, ()))
                    parts.append(f'<section{styled}><header><small>{escape(block.location)}</small></header><p>{body}</p></section>')
                    index += 1
            if table:
                parts.append('</tbody></table></div>')
        return ''.join(parts)


def highlight_pdf_citation(page, quote):
    """Annotate the in-memory display page and return its first hit as a vertical fraction."""
    import fitz

    lines = []
    for block in page.get_text('rawdict', flags=fitz.TEXTFLAGS_TEXT, sort=True)['blocks']:
        for line in block.get('lines', []):
            lines.append([char for span in line['spans'] for char in span['chars']])
    index = CitationIndex(''.join(char['c'] for char in line) for line in lines)
    rectangles = []
    hits = index.find(quote)
    if len(hits) != 1:
        return None
    for hit in hits:
        for line, start, end in hit:
            rect = fitz.Rect()
            for glyph in lines[line][start:end]:
                rect |= fitz.Rect(glyph['bbox'])
            if not rect.is_empty:
                rectangles.append(rect)
    if not rectangles:
        return None
    mark = page.add_highlight_annot(rectangles)
    mark.update(opacity=.42)
    first = rectangles[0] * page.rotation_matrix
    return ((first.y0 + first.y1) / 2 - page.rect.y0) / page.rect.height


_ocr_cache = OrderedDict()
_ocr_pending = {}
_ocr_lock = threading.Lock()
_OCR_MULTILINGUAL = 'chi_sim+eng'
_OCR_CHINESE = 'chi_sim'


def _local_ocr_lines(png, width, height, *, language=_OCR_MULTILINGUAL):
    """Reuse bounded page recognition in memory; equal in-flight requests share work."""
    page_key = (hashlib.sha256(png).digest(), width, height)
    key = (*page_key, language)
    with _ocr_lock:
        multilingual = (*page_key, _OCR_MULTILINGUAL)
        if multilingual in _ocr_cache or (
            multilingual in _ocr_pending and key not in _ocr_cache and key not in _ocr_pending
        ):
            key = multilingual
        if key in _ocr_cache:
            _ocr_cache.move_to_end(key)
            return _ocr_cache[key]
        event = _ocr_pending.get(key)
        owner = event is None
        if owner:
            event = _ocr_pending[key] = threading.Event()
    if not owner:
        if not event.wait(30):
            return None
        with _ocr_lock:
            return _ocr_cache.get(key)
    result = None
    try:
        language = key[-1]
        if language == _OCR_MULTILINGUAL:
            result = _recognize_ocr_lines(png, width, height)
        else:
            result = _recognize_ocr_lines(png, width, height, language=language)
        return result
    finally:
        with _ocr_lock:
            # Do not cache errors: a subsequently available helper should work.
            if result is not None:
                _ocr_cache[key] = result
                _ocr_cache.move_to_end(key)
                while len(_ocr_cache) > 32:
                    _ocr_cache.popitem(last=False)
            _ocr_pending.pop(key, None)
            event.set()


def _recognize_ocr_lines(png, width, height, *, language=_OCR_MULTILINGUAL):
    """Get line boxes from the local OS or local Tesseract, never a cloud service."""
    from pathlib import Path
    from .native_helpers import macos_helper

    binary = macos_helper('APEXVisionOCR')
    swift = shutil.which('swift')
    helper = Path(__file__).with_name('court_directory_vision_ocr.swift')
    def vision(command):
        try:
            result = subprocess.run(command, input=png, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    timeout=8, check=True)
            items = json.loads(result.stdout).get('items', [])
            lines = [{'text': item['text'], 'rect': (item['x'] * width, item['y'] * height,
                     (item['x'] + item['width']) * width, (item['y'] + item['height']) * height)}
                     for item in items if isinstance(item, dict) and item.get('text') and
                     all(isinstance(item.get(key), (int, float)) for key in ('x', 'y', 'width', 'height'))]
            if lines:
                return sorted(lines, key=lambda item: (item['rect'][1], item['rect'][0]))
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            pass
        return None
    if binary:
        lines = vision([str(binary)])
        if lines is not None:
            return lines
    tesseract = shutil.which('tesseract')
    # macOS LaunchAgents usually have a minimal PATH, which omits Homebrew.
    # Resolve its standard prefixes explicitly without modifying the process PATH.
    if not tesseract and sys.platform == 'darwin':
        tesseract = next((path for path in ('/opt/homebrew/bin/tesseract', '/usr/local/bin/tesseract')
                          if os.path.isfile(path) and os.access(path, os.X_OK)), None)
    recognized_empty = False
    try:
        if not tesseract:
            raise OSError('local Tesseract unavailable')
        # Keep source resolution and coordinates. Tesseract thresholds an
        # intensity image internally, so avoid feeding it three color channels.
        from PIL import Image
        grayscale = io.BytesIO()
        with Image.open(io.BytesIO(png)) as source:
            source.convert('L').save(grayscale, 'PNG', compress_level=1)
        result = subprocess.run([tesseract, 'stdin', 'stdout', '-l', language, 'tsv'], input=grayscale.getvalue(),
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8, check=True)
        groups = {}
        for row in csv.DictReader(io.StringIO(result.stdout.decode('utf-8')), delimiter='\t'):
            text = row.get('text', '').strip()
            if not text:
                continue
            key = tuple(row.get(name) for name in ('block_num', 'par_num', 'line_num'))
            left, top, w, h = (int(row[name]) for name in ('left', 'top', 'width', 'height'))
            group = groups.setdefault(key, {'text': [], 'rects': []})
            group['text'].append(text)
            group['rects'].append((left, top, left + w, top + h))
        lines = []
        for group in groups.values():
            boxes = group['rects']
            lines.append({'text': ' '.join(group['text']),
                          'rect': (min(box[0] for box in boxes), min(box[1] for box in boxes),
                                   max(box[2] for box in boxes), max(box[3] for box in boxes))})
        if lines:
            return sorted(lines, key=lambda item: (item['rect'][1], item['rect'][0]))
        recognized_empty = True
    except (OSError, ValueError, KeyError, UnicodeError, subprocess.SubprocessError):
        pass
    if language == _OCR_MULTILINGUAL and swift and helper.is_file():
        lines = vision([swift, str(helper)])
        if lines is not None:
            return lines
    return [] if recognized_empty else None


def _citation_hits(index, quote):
    hits = index.find(quote)
    if hits:
        return hits, False, True
    compact, _ = _compact(_PAGE_MARKER.sub('', quote))
    if len(compact) < 24:
        return [], False, False
    # A long, literal substring is only an approximate locator.
    length = min(32, len(compact))
    starts = sorted(set((0, (len(compact) - length) // 2, len(compact) - length)))
    candidates = []
    for start in starts:
        found = index.find(compact[start:start + length])
        if len(found) > 1:
            return found, True, False
        if found:
            candidates.append((start, found[0]))
    if candidates:
        lines = {line for _, candidate in candidates for line, _, _ in candidate}
        first_start, first_hit = candidates[0]
        last_start, last_hit = candidates[-1]
        if max(lines) - min(lines) > 3:
            return [first_hit, last_hit], True, False
        first_end = (first_hit[-1][0], first_hit[-1][2])
        strong = last_start - first_start >= length and first_end <= last_hit[0][:2]
        if strong:
            return [first_hit + last_hit], True, True
        return [first_hit], True, False

    # An OCR transcription can differ by punctuation or a few characters.
    # Two independent, unique anchors must appear in order in a short passage.
    anchors = []
    for start in range(0, len(compact) - 15, 16):
        found = index.find(compact[start:start + 16])
        if len(found) > 1:
            return found, True, False
        if found:
            anchors.append(found[0])
    if len(anchors) < 2:
        return [], False, False
    if any((left[-1][0], left[-1][2]) > right[0][:2] for left, right in zip(anchors, anchors[1:])):
        return [], False, False
    lines = {line for hit in anchors for line, _, _ in hit}
    if max(lines) - min(lines) > 6:
        return [], False, False
    return [[part for hit in anchors for part in hit]], True, True


@dataclass
class _PageMatch:
    status: str
    rectangles: tuple = ()
    strong: bool = False
    has_text: bool = False


def _native_page_match(page, quote):
    import fitz

    lines = []
    for block in page.get_text('rawdict', flags=fitz.TEXTFLAGS_TEXT, sort=True)['blocks']:
        for line in block.get('lines', []):
            lines.append([char for span in line['spans'] for char in span['chars']])
    index = CitationIndex(''.join(char['c'] for char in line) for line in lines)
    hits, partial, strong = _citation_hits(index, quote)
    has_text = bool(index.text)
    if len(hits) != 1:
        return _PageMatch('ambiguous' if hits else 'not_found', has_text=has_text)
    rectangles = []
    for line, start, end in hits[0]:
        rect = fitz.Rect()
        for glyph in lines[line][start:end]:
            rect |= fitz.Rect(glyph['bbox'])
        if not rect.is_empty:
            rectangles.append(rect * page.rotation_matrix)
    status = ('partial_text' if partial else 'exact_text') if rectangles else 'not_found'
    return _PageMatch(status, tuple(rectangles), strong, has_text)


def _page_needs_ocr(page, match):
    return match.status in ('not_found', 'partial_text') and (
        not match.has_text or bool(page.get_images())
    )


def _citation_pixmap(page):
    import fitz

    scale = min(1.6, 1600 / max(page.rect.width, page.rect.height))
    return page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, annots=True), scale


def _scan_page_match(pixmap, scale, quote, native, *, preferred=False):
    import fitz
    from .native_helpers import macos_helper

    png = pixmap.tobytes('png')
    compact_quote, _ = _compact(quote)
    chinese_only = (
        preferred
        and len(re.findall(r'[\u3400-\u9fff]', compact_quote)) >= 8
        and not any(char.isalpha() and not '\u3400' <= char <= '\u9fff' for char in compact_quote)
    )
    if chinese_only and not macos_helper('APEXVisionOCR'):
        # Running one language model is faster on Chinese pleadings. Trust this
        # shortcut only when it finds the full literal quotation on the cited page.
        observed = _local_ocr_lines(png, pixmap.width, pixmap.height, language=_OCR_CHINESE)
        if observed is not None:
            exact = CitationIndex(line['text'] for line in observed).find(quote)
            if len(exact) > 1:
                return _PageMatch('ambiguous')
            if exact:
                to_page = fitz.Matrix(1 / scale, 1 / scale)
                rectangles = tuple(fitz.Rect(observed[line]['rect']) * to_page for line, _, _ in exact[0])
                return _PageMatch('local_ocr', rectangles, strong=True)
    observed = _local_ocr_lines(png, pixmap.width, pixmap.height)
    if observed is None:
        return _PageMatch('unavailable')
    hits, partial, strong = _citation_hits(CitationIndex(line['text'] for line in observed), quote)
    if len(hits) > 1:
        return _PageMatch('ambiguous')
    if hits and (not partial or not native.rectangles):
        to_page = fitz.Matrix(1 / scale, 1 / scale)
        return _PageMatch('partial_ocr' if partial else 'local_ocr',
                          tuple(fitz.Rect(observed[line]['rect']) * to_page for line, _, _ in hits[0]),
                          strong)
    return native


def _render_citation_image(page, match, raster=None):
    import fitz
    from PIL import Image, ImageDraw

    pixmap, scale = raster if raster is not None else _citation_pixmap(page)
    if not match.rectangles:
        return pixmap.tobytes('png'), match.status, None
    pixels = fitz.Matrix(scale, scale)
    rectangles = [rect * pixels for rect in match.rectangles]
    image = Image.frombytes('RGB', (pixmap.width, pixmap.height), pixmap.samples)
    draw = ImageDraw.Draw(image, 'RGBA')
    for rect in rectangles:
        draw.rectangle(tuple(rect), fill=(255, 220, 55, 105))
    output = io.BytesIO()
    image.save(output, 'PNG', compress_level=1)
    focus = (rectangles[0].y0 + rectangles[0].y1) / 2 / pixmap.height
    return output.getvalue(), match.status, max(0, min(1, focus))


@reuse_pdf_citation
def render_pdf_citation(path, page_number, quote, *, text_only=False):
    """Locate a citation in its recorded page or within a bounded nearby search."""
    import fitz

    with fitz.open(path) as document:
        if document.needs_pass or not len(document) or page_number < 1:
            raise ValueError('预览页码无效')
        if page_number > len(document):
            page_number = 1
        page = document[page_number - 1]
        if text_only:
            # AI 依据预览只核对这一页已有的文字层，同时保留未定位的原页。
            match = _native_page_match(page, quote) if quote else _PageMatch('not_found')
            return _render_citation_image(page, match), page_number
        initial = _native_page_match(page, quote)
        raster = None
        if len(_compact(quote)[0]) < 4:
            return _render_citation_image(page, initial), page_number
        if _page_needs_ocr(page, initial):
            raster = _citation_pixmap(page)
            initial = _scan_page_match(*raster, quote, initial, preferred=True)
        if initial.status in ('exact_text', 'local_ocr', 'ambiguous', 'unavailable') or (
            initial.strong and initial.rectangles
        ):
            return _render_citation_image(page, initial, raster), page_number

        def unresolved(status):
            return _render_citation_image(page, _PageMatch(status), raster), page_number

        # Probe text layers without rendering their page images. Prioritize nearby
        # scanned pages and stop within the foreground search budget.
        nearby = (number for distance in range(1, 31)
                  for number in (page_number - distance, page_number + distance)
                  if 1 <= number <= len(document))
        found = {}
        pending = []
        exact_count = 0
        if initial.rectangles:
            found[page_number] = initial
        for number in islice(nearby, 30):
            other = document[number - 1]
            match = _native_page_match(other, quote)
            if match.status == 'ambiguous':
                return unresolved('ambiguous')
            if match.status == 'exact_text':
                exact_count += 1
                if exact_count > 1:
                    return unresolved('ambiguous')
            if match.rectangles:
                found[number] = match
            if _page_needs_ocr(other, match):
                pending.append((number, match))

        if len(document) - 1 > 30 or len(pending) > 8:
            return unresolved('scan_limit')
        deadline = time.monotonic() + 30
        for number, native in pending:
            if time.monotonic() >= deadline:
                return unresolved('scan_limit')
            other_raster = _citation_pixmap(document[number - 1])
            match = _scan_page_match(*other_raster, quote, native)
            if match.status in ('ambiguous', 'unavailable'):
                return unresolved(match.status)
            if match.rectangles:
                found[number] = match
            if match.status == 'local_ocr':
                exact_count += 1
                if exact_count > 1:
                    return unresolved('ambiguous')
        exact = [(number, match) for number, match in found.items()
                 if match.status in ('exact_text', 'local_ocr')]
        candidates = exact or list(found.items())
        if len(candidates) > 1:
            return unresolved('ambiguous')
        if candidates:
            number, match = candidates[0]
            return _render_citation_image(document[number - 1], match, raster if number == page_number else None), number
        return unresolved('not_found')

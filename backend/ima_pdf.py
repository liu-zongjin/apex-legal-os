"""Read a small, explicit page range of an ima PDF. No file or OCR cache."""
from __future__ import annotations

import csv
import difflib
import http.client
import io
import ipaddress
import os
import re
import shutil
import socket
import ssl
import struct
import subprocess
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

from .case_source_preview import _FULLWIDTH_ASCII, _recognize_ocr_lines
from .ima_client import MEDIA_HEADERS


class PdfError(Exception):
    """Only fixed, user-facing error messages may leave the signed media boundary."""


class _MissingBookmark(PdfError):
    """An absent bookmark can be checked against page footers. A conflicting one cannot."""


_BLOCK = 32 * 1024
_LIMIT = 2 * 1024 * 1024
_UNMAPPED = '书签无法唯一对应这段印刷页，请改用 PDF 页序。'


def _connect(host):
    # Connect to the verified address but preserve the hostname for TLS and Host.
    ips = [ipaddress.ip_address(info[4][0])
           for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise PdfError('ima 文件地址不可用。')
    address = str(min(ips, key=lambda ip: ip.version))
    client = http.client.HTTPSConnection(host, timeout=12, context=ssl.create_default_context())
    client._create_connection = lambda _, timeout, source: socket.create_connection(
        (address, 443), timeout, source)
    return client


class _Ranges:
    """Seekable, operation-local block reader. Never fall back to a full-body GET."""

    def __init__(self, media, cancelled, *, reading=False):
        self.reading = reading
        self.cancelled = cancelled
        self.deadline = time.monotonic() + 120
        self.check()
        raw = media['url']
        url = urlsplit(raw)
        if (url.scheme != 'https' or url.port not in (None, 443) or url.username is not None
                or not (url.hostname or '').endswith(('.ima.myqcloud.com', '.ima.qq.com'))
                or re.search(r'[\\\s\x00-\x1f\x7f]', raw) or not url.path.startswith('/')):
            raise PdfError('ima 文件地址不可用。')
        self.path = url.path + ('?' + url.query if url.query else '')
        self.headers = {k: v for k, v in (media.get('headers') or {}).items()
                        if k.lower() in MEDIA_HEADERS}
        self.client = _connect(url.hostname)
        self.blocks = {}
        self.pos = self.size = self.bytes = 0
        self.version = None

    def check(self):
        if self.cancelled and self.cancelled():
            raise PdfError('已取消原文核对。')
        if time.monotonic() > self.deadline:
            raise PdfError('核对超时，请缩小页码范围。')

    def block(self, index, through=None):
        if index in self.blocks:
            return self.blocks[index]
        self.check()
        if len(self.blocks) >= _LIMIT // _BLOCK:
            raise PdfError('已达 2 MiB 读取上限，请缩小范围或在 ima 查看。')
        # The parser reads the trailer backwards, xref records a few bytes
        # at a time and page streams in longer runs. Coalesce adjacent blocks
        # on one TLS connection. Never fetch a gap between distant objects.
        first = last = index
        room = min(8, _LIMIT // _BLOCK - len(self.blocks))
        if self.size:
            eof = (self.size - 1) // _BLOCK
            last = min(eof, index + room - 1, through if through is not None else index)
            if self.reading and self.size >= 2 * _LIMIT and len(self.blocks) < 24 and last == index:
                if index == eof:
                    first = max(0, index - 5)
                elif index >= max(eof - 64, eof * 0.90):
                    first = max(0, index - 7)
                else:
                    last = min(eof, index + 3)
            for i in range(first, index):
                if i in self.blocks:
                    first = i + 1
            for i in range(index + 1, last + 1):
                if i in self.blocks:
                    last = i - 1
                    break
        start = first * _BLOCK
        end = (last + 1) * _BLOCK - 1
        self.client.request('GET', self.path, headers={**self.headers, 'Range': f'bytes={start}-{end}'})
        with self.client.getresponse() as response:
            if response.status in (401, 403):
                raise PdfError('ima 原件授权不可用，请重新选择文件或在客户端查看。')
            span = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.getheader('Content-Range', ''))
            if (response.status != 206 or not span or int(span[1]) != start
                    or int(span[2]) != min(end, int(span[3]) - 1) or int(span[2]) < start
                    or response.getheader('Content-Encoding', 'identity') != 'identity'):
                raise PdfError('该文件不支持安全分段读取，已停止，请在 ima 查看。')
            version = (int(span[3]), response.getheader('ETag'), response.getheader('Last-Modified'))
            if self.version and self.version != version:
                raise PdfError('核对时原件发生变化，请重新选择。')
            self.version = version
            self.size = version[0]
            length = int(span[2]) + 1 - start
            if response.getheader('Content-Length') != str(length):
                raise PdfError('文件分段长度异常，已停止核对。')
            data = response.read(length)
            if len(data) != length:
                raise PdfError('未完整取得指定文件分段。')
            self.bytes += length
            for offset in range(0, length, _BLOCK):
                self.blocks[first + offset // _BLOCK] = data[offset:offset + _BLOCK]
            return self.blocks[index]

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = (0, self.pos, self.size)[whence] + offset
        if self.pos < 0:
            raise ValueError('negative offset')
        return self.pos

    def read(self, size=-1):
        self.check()
        stop = self.size if size < 0 else min(self.size, self.pos + size)
        chunks = []
        while self.pos < stop:
            index, offset = divmod(self.pos, _BLOCK)
            chunk = self.block(index, (stop - 1) // _BLOCK)[offset:offset + stop - self.pos]
            if not chunk:
                raise EOFError
            chunks.append(chunk)
            self.pos += len(chunk)
        return b''.join(chunks)


def _bookmarks(root, requested, check):
    """Resolve literal numeric outlines only. Never extrapolate from a single offset."""
    first = root['/Outlines'].get('/First') if '/Outlines' in root else None
    stack = [first] if first else []
    labels, seen = {}, set()
    while stack:
        check()
        ref = stack.pop()
        key = (ref.idnum, ref.generation)
        if key in seen or len(seen) >= 10000:
            raise PdfError(_UNMAPPED)
        seen.add(key)
        node = ref.get_object()
        stack.extend(node.get(k) for k in ('/First', '/Next') if k in node)
        label = str(node.get('/Title', '')).strip()
        if not re.fullmatch(r'[0-9]{1,6}', label) or int(label) not in requested:
            continue
        dest = node['/Dest'] if '/Dest' in node else None
        if dest is None and '/A' in node and node['/A'].get('/S') == '/GoTo' and '/D' in node['/A']:
            dest = node['/A']['/D']
        if not isinstance(dest, list) or not dest or not hasattr(dest[0], 'idnum') or int(label) in labels:
            raise PdfError(_UNMAPPED)
        labels[int(label)] = (dest[0].idnum, dest[0].generation)
    if not labels:
        raise _MissingBookmark(_UNMAPPED)
    if len(labels) != len(requested) or len(set(labels.values())) != len(requested):
        raise PdfError(_UNMAPPED)
    return {ref: n for n, ref in labels.items()}


def _selected(root, requested, numbering, check):
    # PdfReader.pages flattens the entire tree, often forcing a fetch for every page.
    # Walk only the required branches for physical pages and only leaf references
    # (not the page contents) when resolving numeric bookmarks.
    mapping = _bookmarks(root, requested, check) if numbering == 'print' else {}
    selected = []

    def visit(node, start, attrs, depth):
        check()
        if depth > 24:
            raise PdfError('PDF 页树异常，无法安全定位。')
        attrs = {**attrs, **{k: node.get(k) for k in ('/Resources', '/MediaBox', '/CropBox', '/Rotate')
                             if k in node}}
        children = node['/Kids']
        flat = len(children) == node['/Count']
        for ref in children:
            if not mapping and start > requested[-1]:
                break
            branch = None if flat else ref.get_object()
            if branch and '/Kids' in branch:
                count = int(branch['/Count'])
                if mapping or start + count > requested[0]:
                    visit(branch, start, attrs, depth + 1)
                start += count
                continue
            label = mapping.get((ref.idnum, ref.generation))
            if label is not None or (not mapping and start in requested):
                selected.append((start, str(label or ''), ref, attrs))
                if len(selected) > len(requested):
                    raise PdfError(_UNMAPPED)
            start += 1

    visit(root['/Pages'], 1, {}, 0)
    if mapping and ([int(item[1]) for item in selected] != list(requested)
                    or selected[-1][0] - selected[0][0] != len(selected) - 1):
        raise PdfError(_UNMAPPED)
    if len(selected) != len(requested):
        raise PdfError('指定页码超出 PDF 范围。')
    return selected


def _single_page(reader, ref, attrs):
    from PyPDF2 import PageObject, PdfWriter
    from PyPDF2.generic import NameObject

    source = ref.get_object()
    if source['/Type'] != '/Page':
        raise PdfError('无法确认 PDF 页序。')
    page = PageObject(reader)
    # Exclude annotations, links and parent pointers referencing unrelated pages.
    for key in ('/Type', '/Contents', '/MediaBox', '/CropBox', '/Rotate', '/Resources', '/UserUnit', '/Group'):
        value = source.get(key, attrs.get(key))
        if value is not None:
            page[NameObject(key)] = value
    out = io.BytesIO()
    writer = PdfWriter()
    writer.add_page(page)
    writer.write(out)
    return out.getvalue()


def _footer_label(sheet):
    import fitz
    rows = []
    for block in sheet.get_text('blocks'):
        rect = fitz.Rect(block[:4]) * sheet.rotation_matrix
        if block[6] or rect.y0 < sheet.rect.height * 0.90 or rect.y1 > sheet.rect.height:
            continue
        text = block[4].strip().translate(_FULLWIDTH_ASCII)
        match = re.fullmatch(r'[·•]? *([1-9][0-9]{0,5}) *[·•]?', text)
        if match:
            rows.append((int(match[1]), rect.y0 / sheet.rect.height))
    return rows[0] if len(rows) == 1 else None


def _check_bookmark(sheet, printed):
    # A numeric outline can refer to the physical sheet or a section number.
    # A conflicting footer rules it out as a confirmed printed page.
    if printed:
        footer = _footer_label(sheet)
        if footer and footer[0] != int(printed):
            raise PdfError('数字书签与原页页脚不一致，请改用 PDF 页序核对。')


def _page_by_footer(reader, root, count, requested, check, companion=None):
    """Confirm an isolated printed number on the target and an adjacent page.

    Read at most three pages through the same bounded stream. A single observed
    offset only selects a candidate. Never return it without checking the text.
    """
    import fitz

    def footer(number, neighbor=False):
        check()
        if not 1 <= number <= count:
            raise PdfError(_UNMAPPED)
        entry = _selected(root, [number], 'pdf', check)[0]
        with fitz.open(stream=_single_page(reader, *entry[2:]), filetype='pdf') as doc:
            label = _footer_label(doc[0])
            if not label:
                raise PdfError(_UNMAPPED)
            # This sheet was already required for the two-footer check. Never
            # issue another media read or delay a page turn for speculative I/O.
            if neighbor and companion is not None:
                try:
                    companion.update(page=number, total=count, printed=str(label[0]),
                                     image=_reader_image(doc[0]).tobytes('png'), ocr=False,
                                     highlights=[], matched=False, warning='')
                except (RuntimeError, ValueError, MemoryError):
                    pass
            return entry, *label

    anchor, initial, position = footer(requested)
    offset = requested - initial
    if not 0 <= offset <= 64:
        raise PdfError(_UNMAPPED)
    candidate = requested + offset
    target, label, y = footer(candidate) if offset else (anchor, initial, position)
    if label != requested or abs(position - y) > 0.025:
        raise PdfError(_UNMAPPED)
    step = 1 if candidate < count else -1
    _, adjacent, y_other = footer(candidate + step, neighbor=True)
    if adjacent != requested + step or abs(y_other - y) > 0.025:
        raise PdfError(_UNMAPPED)
    return target


def _scan_paragraphs(lines):
    """Conservative single-column candidates. An indent or a short prior line ends a paragraph."""
    if not lines:
        return []
    left = min(line['rect'][0] for line in lines)
    right = max(line['rect'][2] for line in lines)
    paragraphs = []
    previous = None
    for line in lines:
        x, y, _, bottom = line['rect']
        height = max(bottom - y, 1)
        if (not previous or x - left > height or y - previous[3] > height
                or right - previous[2] > height * 1.5 or y < previous[3] - height / 2):
            paragraphs.append([])
        paragraphs[-1].append(line['text'])
        previous = line['rect']
    return ['\n'.join(group) for group in paragraphs]


def _ocr_rows(page):
    """Return local recognition lines and their raster coordinate system."""
    import fitz
    scale = min(2.5, 2400 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
    return _recognize_page(pix.tobytes('png'), pix.width, pix.height), pix.width, pix.height


def _recognize_page(png, width, height):
    binary = shutil.which('tesseract') or next((p for p in ('/opt/homebrew/bin/tesseract', '/usr/local/bin/tesseract')
                                               if os.access(p, os.X_OK)), None)
    if binary:
        try:
            result = subprocess.run([binary, 'stdin', 'stdout', '-l', 'chi_sim', '--psm', '6', 'tsv'],
                                    input=png, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    env={**os.environ, 'OMP_THREAD_LIMIT': '1'}, timeout=15, check=True)
            lines = {}
            for row in csv.DictReader(io.StringIO(result.stdout.decode('utf-8')), delimiter='\t', quoting=csv.QUOTE_NONE):
                if not (row.get('text') or '').strip():
                    continue
                key = row['block_num'], row['par_num'], row['line_num']
                x, y, w, h = (int(row[k]) for k in ('left', 'top', 'width', 'height'))
                line = lines.setdefault(key, {'rect': (x, y, x + w, y + h), 'text': ''})
                x0, y0, x1, y1 = line['rect']
                line['rect'] = (min(x, x0), min(y, y0), max(x + w, x1), max(y + h, y1))
                line['text'] += row['text']
            return list(lines.values())
        except (subprocess.SubprocessError, UnicodeError, OSError, ValueError, KeyError, csv.Error):
            return []
    return _recognize_ocr_lines(png, width, height) or []


def _ocr(page, match):
    lines = _ocr_rows(page)[0]
    if match in ('paragraph', 'related'):
        return _scan_paragraphs(lines)
    return _phrase_parts((line['rect'], line['text']) for line in lines)


def _literal(text):
    # Keep punctuation (including digit group separators) for phrase searches.
    return ''.join(text.translate(_FULLWIDTH_ASCII).split())


def _separate(previous, current):
    """Keep a wrapped line, but don't stitch distant text or a footer into a quote."""
    height = max(1, min(previous[3] - previous[1], current[3] - current[1]))
    return (current[1] - previous[3] > height or previous[1] - current[1] > height
            or current[0] - previous[2] > height * 2)


def _phrase_parts(lines):
    parts = []
    previous = None
    for rect, text in lines:
        if not text.strip():
            continue
        if previous is None or _separate(previous, rect):
            parts.append([])
        parts[-1].append(text.strip())
        previous = rect
    return ['\n'.join(group) for group in parts]


def _native_parts(page, match):
    import fitz
    if match in ('paragraph', 'related'):
        return [b[4].strip() for b in page.get_text('blocks', sort=True) if b[6] == 0 and b[4].strip()]
    # A single block can contain text from both columns. Work with the same
    # visual lines as the reader when checking a literal or a keyword.
    raw = page.get_text('dict', flags=fitz.TEXTFLAGS_TEXT, sort=True)
    return _phrase_parts((line['bbox'], ''.join(span['text'] for span in line['spans']))
                         for block in raw['blocks'] for line in block.get('lines', ()))


def _excerpt(parts, terms, match):
    # Keep a separator between unrelated passages. A term itself contains no spaces.
    compact = ' '.join(_literal(part) for part in parts)
    spans = [(pos, pos + len(term)) for term in terms if (pos := compact.find(term)) >= 0]
    if not spans or (match in ('all', 'paragraph') and len(spans) != len(terms)):
        return '', 0, False
    if match == 'paragraph':
        candidates = [part for part in parts if _contains_all(_literal(part), terms)]
        if candidates:
            return _excerpt([candidates[0]], terms, 'all')[0], len(candidates), False
        return _excerpt(parts, terms, 'all')[0], 0, True
    text = '\n'.join(parts)
    offsets, base = [], 0
    for part in parts:
        offsets.extend(base + i for i, char in enumerate(part) if not char.isspace())
        base += len(part) + 1
        offsets.append(base - 1)  # separator between parts
    first = offsets[min(pos for pos, _ in spans)]
    last = offsets[max(stop for _, stop in spans) - 1] + 1
    start, stop = max(0, first - 65), min(len(text), last + 105)
    if stop - start > 480:
        excerpt = text[start:start + 240].strip() + ' … ' + text[stop - 240:stop].strip()
    else:
        excerpt = text[start:stop].strip()
    hits = 1 if match == 'all' else sum(compact.count(term) for term in terms)
    return excerpt, hits, False


def _contains_all(text, terms):
    return all(term in text for term in terms)


_RELATED_SKIP = frozenset((
    '如何 是否 认为 能否 哪些 有何 应当 可以 不能 应该 需要 什么 关于 对于 以及 根据 相关 进行 其中 规定 '
    '本章 本节 含义 司法 适用于 规则 要求 理解与适用 相关性 书名 文中 原因 讨论 '
    '问题 具体 有关 情况 主要 观点 作者 本书 书中 理解 适用 条文 本条 法律 司法解释 解释 原文 出处 页码 '
    '请问 请根据 分别 说明 分析 提供 总结 概括 论述 依据 回答 部分 内容 条款 结论 理由 查找 检索 '
    '简述 区分 一段 找出 一并 给出 第一本 第二本 两本'
).split())


def _related_terms(query):
    try:
        import jieba
    except ImportError:
        raise PdfError('本机缺少中文分词组件，无法按问题查找相关段落。') from None
    return {word for word in jieba.cut_for_search(query.translate(_FULLWIDTH_ASCII).lower())
            if len(word) >= 2 and word not in _RELATED_SKIP and not word.isdigit() and word.isalnum()}


def _page_match(parts, terms, match):
    if match != 'related':
        return (*_excerpt(parts, terms, match), {})

    # Rank only text actually observed on this page. Quotes never cross block
    # boundaries and keep the source's words and punctuation for reader_page.
    best, snippet, quote, hits = 0.0, '', '', 0
    text = '\n'.join(parts)
    for block in re.finditer(r'[^。！？\n]{1,240}[。！？]?', text):
        line = block[0]
        words = _literal(line).lower()
        if len(words) < 6 or re.search(r'(?:\.{3,}|[…⋯]+|·{3,})\d+$', words):
            continue
        found = {w for w in terms if w in words}
        if not found:
            continue
        heading = len(words) <= 50 and re.match(
            r'^(?:[一二三四五六七八九十]+、|\([一二三四五六七八九十0-9]+\)|[0-9]+[.、])', words)
        context = _literal(text[block.start():block.end() + 180]).lower()
        coverage = sum(1 for w in terms if w in context)
        if len(terms) > 1 and coverage == 1 and max(map(len, found)) == 2 and not heading:
            continue
        score = sum(min(len(w), 5) + 0.4 * min(context.count(w) - 1, 3) for w in found)
        # A concise subsection heading is a better reading target than a
        # repetition of the entire statutory provision earlier in the chapter.
        score += coverage
        if heading and not re.search(r'[，。；,;]', words):
            score += min(26, len(found) * 5)
        # Running titles, publication data and chapter headers are weak evidence.
        if re.search(r'^(?:第.{1,8}[章节篇]|目录|索引)|(?:出版社|主编|ISBN|版权所有)', words, re.I):
            score *= 0.15
        elif not heading and len(words) < 12:
            score *= 0.5
        hits += 1
        if score > best:
            best = score
            focus = min(words.index(w) for w in found)
            offsets = [i for i, ch in enumerate(line) if not ch.isspace()]
            start = max(0, min(offsets[min(focus, len(offsets) - 1)] - 12, len(line) - 45))
            quote = line[start:start + 45].strip()
            pos = block.start() + start
            snippet = text[max(0, pos - 85):pos + 275].strip()
    return snippet, hits, False, {'score': round(best, 2), 'quote': quote}


def _needs_ocr(page, has_text):
    import fitz
    # A header logo on a native text page does not warrant another OCR pass.
    return not has_text or any(fitz.Rect(image['bbox']).get_area() >= page.rect.get_area() * 0.25
                               for image in page.get_image_info())


@contextmanager
def _document(media, start, end, numbering, cancelled, *, allow_footer=False, companion=None):
    if (type(start) is not int or type(end) is not int or not 1 <= start <= end
            or end - start >= 10 or numbering not in ('pdf', 'print')):
        raise PdfError('请指定连续 1 至 10 页。')
    try:
        import fitz
        from PyPDF2 import PdfReader
        from PyPDF2.errors import DependencyError
    except ImportError:
        raise PdfError('本机缺少 PDF 阅读组件，请在 ima 查看原文。') from None
    stream = None
    try:
        stream = _Ranges(media, cancelled, reading=allow_footer)
        if not stream.block(0).startswith(b'%PDF-'):
            raise PdfError('该文件不是可读取的 PDF。')
        try:
            reader = PdfReader(stream, strict=True)
        except DependencyError:
            raise PdfError('该 PDF 受保护，请在 ima 查看。') from None
        if reader.is_encrypted:
            raise PdfError('该 PDF 受保护，请在 ima 查看。')
        root = reader.trailer['/Root']
        count = int(root['/Pages']['/Count'])
        if count < 1 or (numbering == 'pdf' and end > count):
            raise PdfError('指定页码超出 PDF 范围。')
        try:
            chosen = _selected(root, range(start, end + 1), numbering, stream.check)
        except _MissingBookmark:
            if not allow_footer or start != end:
                raise
            chosen = [_page_by_footer(reader, root, count, start, stream.check, companion)]
        yield reader, count, chosen, stream
        stream.check()
    except PdfError:
        raise
    except (OSError, http.client.HTTPException):
        raise PdfError('读取 ima 原件失败，请检查连接或重新选择。') from None
    except Exception:
        # The transport and PDF libraries can put signed URLs or PDF bytes in errors.
        raise PdfError('无法安全解析指定 PDF 页，请在 ima 核对原文。') from None
    finally:
        if stream is not None:
            stream.client.close()


def verify(media, start, end, numbering, query, match, cancelled=None):
    if not isinstance(query, str) or len(query) > 256 or match not in ('phrase', 'all', 'any', 'paragraph', 'related'):
        raise PdfError('请选择查找方式，检索文字不超过 256 字。')
    split = [query] if match == 'phrase' else re.split(r'[\s,，、;；]+', query)
    terms = list(dict.fromkeys(term for item in split if (term := _literal(item))))
    if not terms:
        raise PdfError('请输入要核对的原句或关键词。')
    pages = []
    with _document(media, start, end, numbering, cancelled) as (reader, count, chosen, stream):
        import fitz
        if match == 'related':
            terms = _related_terms(query)
        for number, printed, ref, attrs in chosen:
            stream.check()
            with fitz.open(stream=_single_page(reader, ref, attrs), filetype='pdf') as doc:
                page = doc[0]
                parts = _native_parts(page, match)
                if sum(map(len, parts)) > 100000:
                    raise PdfError('单页文本过长，已停止核对，请在 ima 查看。')
                _check_bookmark(page, printed)
                excerpt, hits, page_only, detail = _page_match(parts, terms, match)
                ocr = bool(terms) and not excerpt and _needs_ocr(page, bool(parts))
                warning = ''
                if ocr:
                    stream.check()
                    recognized = _ocr(page, match)
                    if not recognized:
                        warning = '本页本机 OCR 不可用或未读出文字，请查看原页。'
                    else:
                        excerpt, hits, page_only, detail = _page_match(recognized, terms, match)
                        warning = '本机 OCR 可能有误，请对照原页。'
                if not terms:
                    warning = '请在问题中补充具体主题词。'
                elif match == 'related' and hits:
                    warning += '按问题用词匹配的候选段落，请对照原文。'
                elif page_only:
                    warning += '仅同页命中，未能确认同段。'
                elif hits and match == 'paragraph':
                    warning += '按版面推断的同段候选，请核对原页。'
                elif hits and match == 'all' and len(terms) > 1:
                    warning += '同页命中，请核对是否同段。'
                if hits > 1:
                    warning += '摘录仅展示部分命中。'
                pages.append(dict(page=number, printed=printed, matched=bool(hits), hits=hits,
                                  page_only=page_only, snippet=excerpt, ocr=ocr, warning=warning, **detail))
        return dict(pages=pages, total=count, bytes=stream.bytes)


def _quote_boxes(lines, needle, width, height, rotation=None):
    """Locate a continuous literal across wrapped lines, retaining punctuation.

    Native lines have one box per glyph in unrotated coordinates. An OCR
    line has a single box already oriented like the rendered page.
    """
    import fitz

    offsets, text = [], []
    previous_box = None
    for index, line in enumerate(lines):
        if not line:
            continue
        if previous_box is not None and _separate(previous_box, line[0][1]):
            # The normalized needle never contains whitespace.
            text.append(' ')
            offsets.append(None)
        previous_box = line[-1][1]
        for glyph, box in line:
            value = _literal(glyph)
            if value:
                text.append(value)
                offsets.extend([(index, box)] * len(value))
                if len(offsets) > 100000:
                    raise PdfError('单页文字过多，请清空引文后查看原页。')
    content = ''.join(text)
    start = content.find(needle)
    if start < 0:
        return [], bool(content), False
    rows = []
    previous = None
    for line, box in offsets[start:start + len(needle)]:
        if line != previous:
            rows.append(fitz.Rect())
            previous = line
        rows[-1] |= fitz.Rect(box)
    result = []
    for box in rows:
        if rotation is not None:
            box = box * rotation
        box &= fitz.Rect(0, 0, width, height)
        if not box.is_empty:
            result.append([box.x0 / width, box.y0 / height, box.width / width, box.height / height])
    return result, True, content.find(needle, start + 1) >= 0


def _locate_quote(page, needle, check, *, allow_ocr=True):
    import fitz

    raw = page.get_text('rawdict', flags=fitz.TEXTFLAGS_TEXT, sort=True)
    lines = ([(char['c'], char['bbox']) for span in line['spans'] for char in span['chars']]
             for block in raw['blocks'] for line in block.get('lines', ()))
    boxes, has_text, more = _quote_boxes(lines, needle, page.rect.width, page.rect.height, page.rotation_matrix)
    ocr = allow_ocr and not boxes and _needs_ocr(page, has_text)
    if ocr:
        check()
        observed, width, height = _ocr_rows(page)
        if not observed:
            return [], True, '本机 OCR 未读出文字，请直接核对原页。'
        boxes, _, more = _quote_boxes(([(line['text'], line['rect'])] for line in observed), needle, width, height)
    warning = '本机 OCR 按行标出候选文字，请对照原页。' if ocr else ''
    if not boxes:
        warning = '本页 OCR 未定位到引文，请对照原页。' if ocr else '本页未定位到连续引文，请对照原页。'
    elif more:
        warning += '本页有多处命中，已定位第一处。'
    return boxes, ocr, warning


def _reader_image(page):
    import fitz
    # Use the OCR resolution for display too. A single render serves both the
    # Retina reader and, only when needed, the deferred local OCR pass.
    scale = min(2.5, 2400 / max(page.rect.width, page.rect.height))
    return page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, annots=True)


def _fragment(page, needle, check):
    # This is a reading aid only. Never promote a substring to an exact hit,
    # use it to correct page numbers, or join distant blocks to manufacture it.
    if len(needle) < 16:
        return [], ''
    text = _literal(page.get_text('text', sort=True))
    if not text or len(text) > 12000:
        return [], ''
    part = difflib.SequenceMatcher(None, needle, text, autojunk=False).find_longest_match()
    if part.size < max(14, len(needle) * 2 / 3) or part.size == len(needle):
        return [], ''
    literal = needle[part.a:part.a + part.size]
    boxes, _, warning = _locate_quote(page, literal, check, allow_ocr=False)
    if not boxes or warning:
        return [], ''
    return boxes, f'仅部分匹配，已标出连续 {part.size} 字，请核对整句。'


def finish_marks(view, query):
    # Only a PNG rendered here, never a caller-supplied image or URL.
    png = view['image']
    width, height = struct.unpack('>II', png[16:24])
    lines = _recognize_page(png, width, height)
    boxes, _, more = _quote_boxes(([(line['text'], line['rect'])] for line in lines),
                                   _literal(query), width, height)
    if boxes:
        note = '本机 OCR 按行标出候选文字，请对照原页。'
        if more:
            note += '本页有多处命中，已定位第一处。'
        return dict(view, pending=False, highlights=boxes, matched=True, ocr=True,
                    warning=view.get('footer', '') + note)
    warning = view['warning']
    if not view['highlights']:
        warning += '本页 OCR 未定位到引文，请对照原页。' if lines else '本机 OCR 未读出文字，请核对原页。'
    return dict(view, pending=False, ocr=True, warning=warning)


def _adjacent_quote(reader, count, stream, number, sheet, page, needle):
    """Correct a misplaced footer citation only with a unique literal on a neighboring sheet."""
    import fitz

    _, y = _footer_label(sheet)  # confirmed by _page_by_footer
    root = reader.trailer['/Root']
    found = None
    for step in (1, -1):
        other = number + step
        if not 1 <= other <= count or page + step < 1:
            continue
        entry = _selected(root, [other], 'pdf', stream.check)[0]
        with fitz.open(stream=_single_page(reader, *entry[2:]), filetype='pdf') as doc:
            neighbor = doc[0]
            boxes, _, warning = _locate_quote(neighbor, needle, stream.check, allow_ocr=False)
            if not boxes:
                continue
            footer = _footer_label(neighbor)
            if found or warning or not footer or footer[0] != page + step or abs(y - footer[1]) > 0.025:
                return None
            found = other, str(footer[0]), boxes, _reader_image(neighbor)
    return found


def reader_page(media, page, numbering, query, cancelled=None, *, defer_ocr=False):
    """Render one authorized page. Navigation without a query never runs OCR."""
    if not isinstance(query, str) or len(query) > 256:
        raise PdfError('核对引文不能超过 256 字。')
    needle = _literal(query)
    companion = {} if defer_ocr and numbering == 'print' else None
    with _document(media, page, page, numbering, cancelled, allow_footer=True,
                   companion=companion) as (reader, count, chosen, stream):
        import fitz
        number, printed, ref, attrs = chosen[0]
        with fitz.open(stream=_single_page(reader, ref, attrs), filetype='pdf') as doc:
            stream.check()
            sheet = doc[0]
            _check_bookmark(sheet, printed)
            boxes, ocr, warning = [], False, ''
            if needle:
                boxes, ocr, warning = _locate_quote(sheet, needle, stream.check, allow_ocr=not defer_ocr)
            pending = bool(needle and not boxes and defer_ocr and _needs_ocr(sheet, bool(sheet.get_text())))
            footer = ''
            if numbering == 'print' and not printed:
                printed = str(page)
                footer = '依据本页和相邻页的页脚定位，请核对印刷页码。'
                # Check a possible competing OCR match before changing pages.
                if not boxes and len(needle) >= 12:
                    adjacent = _adjacent_quote(reader, count, stream, number, sheet, page, needle)
                    if adjacent and pending:
                        boxes, ocr, warning = _locate_quote(sheet, needle, stream.check)
                        pending = False
                    if adjacent and not boxes:
                        number, printed, boxes, image = adjacent
                        return dict(image=image.tobytes('png'), page=number, total=count, printed=printed,
                                    version=stream.version,
                                    highlights=boxes, ocr=False, matched=True,
                                    warning=f'回答标注印刷页 {page}，连续引文实际命中相邻的印刷页 {printed}。')
            stream.check()
            matched = bool(boxes)
            if pending:
                warning = ''
            if not matched and needle:
                boxes, fragment = _fragment(sheet, needle, stream.check)
                warning = fragment or warning
            result = dict(image=_reader_image(sheet).tobytes('png'), page=number, total=count, printed=printed,
                          highlights=boxes, ocr=ocr, matched=matched, warning=footer + warning)
            if defer_ocr:
                result.update(version=stream.version, companion=companion)
            if pending:
                result.update(pending=True, footer=footer)
            return result


def preview(media, page, cancelled=None):
    return reader_page(media, page, 'pdf', '', cancelled)['image']

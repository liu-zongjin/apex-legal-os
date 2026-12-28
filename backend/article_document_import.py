"""Read Word, plaintext, and spreadsheet documents for article import."""

from __future__ import annotations

import html
import re
from pathlib import Path

from .article_structure import ARTICLE_RE, classify_article_block, is_heading_class
from .article_text import extract_title_from_text


def _docx_runs(paragraph):
    # 与 paragraph.text 的顺序一致，保留超链接的可见文字。
    for item in paragraph.iter_inner_content():
        yield from getattr(item, 'runs', (item,))


def _docx_run_html(run, text: str, *, marker: bool = False) -> str:
    """保留 Word 中可安全表达的行内格式，不带入字体、字号等外部样式。"""
    if not text:
        return ''
    value = html.escape(text).replace('\n', '<br>')
    if run.bold and not marker:
        value = f"<strong>{value}</strong>"
    if run.italic:
        value = f"<em>{value}</em>"
    if run.underline:
        value = f"<u>{value}</u>"
    return value


def _docx_paragraph_inline_html(paragraph) -> str:
    return ''.join(_docx_run_html(run, run.text) for run in _docx_runs(paragraph))


def _docx_statute_blocks(paragraph):
    """有些法规用 Word 手动换行分隔条、款、项，一个段落可容纳整章。"""
    lines = [[]]
    for run in _docx_runs(paragraph):
        for index, part in enumerate(run.text.split('\n')):
            if index:
                lines.append([])
            if part:
                lines[-1].append((run, part))

    for line in lines:
        raw = ''.join(part for _, part in line)
        text = raw.lstrip()
        if not text:
            continue
        clause = ARTICLE_RE.match(text)
        # 条号可能跨多个 run，也可能与后文共用一个 run。按原文字位切分后再转义。
        start = len(raw) - len(text)
        end = start + len(clause.group().strip()) if clause else start
        body_start = len(raw) - len(raw[end:].lstrip())
        marker, body = [], []
        offset = 0
        for run, part in line:
            if offset < end:
                marker.append(_docx_run_html(run, part[max(0, start - offset):end - offset], marker=True))
            body.append(_docx_run_html(run, part[max(0, body_start - offset):]))
            offset += len(part)
        prefix = f'<strong>{"".join(marker)}</strong>　' if clause else ''
        cls = ' class="body-list-item"' if classify_article_block(text) == 'body-list-item' else ''
        yield f'<p{cls}>{prefix}{"".join(body)}</p>'


def _docx_to_article_html(doc) -> tuple[str, str]:
    """
    把 Word 的原生段落边界转为知识库安全 HTML。

    这个转换只做“格式映射”：保留段落、居中标题、目录、章节、列表及
    加粗/斜体/下划线，不再调用通用的智能分段规则。
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    nonempty = [(idx, p) for idx, p in enumerate(doc.paragraphs) if (p.text or '').strip()]
    if not nonempty:
        return "", ""

    # 官方法规 Word 常因纸张宽度把一个标题排成连续的两个居中段。
    # Web 端应让浏览器按容器宽度自然换行，因此合并连续的页首居中标题行。
    title_items = []
    for idx, paragraph in nonempty:
        if idx > nonempty[0][0] and idx != title_items[-1][0] + 1:
            break
        if paragraph.alignment != WD_ALIGN_PARAGRAPH.CENTER:
            break
        text = re.sub(r'[\s\u3000]+', '', paragraph.text or '')
        if not text or re.fullmatch(r'目\s*录', text):
            break
        title_items.append((idx, paragraph))
    title_indices = {idx for idx, _ in title_items}
    document_title = ''.join(re.sub(r'[\s\u3000]+', '', p.text or '') for _, p in title_items)
    if not document_title:
        document_title = re.sub(r'\s+', ' ', nonempty[0][1].text or '').strip()

    blocks = []
    if title_items:
        blocks.append(f'<p class="body-document-title">{html.escape(document_title)}</p>')

    in_toc = False
    toc_entry_count = 0
    for idx, paragraph in nonempty:
        if idx in title_indices:
            continue
        raw_text = paragraph.text or ''
        text = re.sub(r'[\t\u00a0\u3000 ]+', ' ', raw_text).strip()
        if not text:
            continue
        compact = re.sub(r'\s+', '', text)
        style_name = str(getattr(getattr(paragraph, 'style', None), 'name', '') or '').lower()
        centered = paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER

        if re.fullmatch(r'目录', compact):
            in_toc = True
            toc_entry_count = 0
            first_toc_heading = ''
            blocks.append('<p class="body-toc-heading">目录</p>')
            continue

        if ARTICLE_RE.match(text):
            in_toc = False
            blocks.extend(_docx_statute_blocks(paragraph))
            continue

        if in_toc:
            toc_class = classify_article_block(text)
            is_toc_structure = is_heading_class(toc_class) and len(text) <= 100
            # 正文首章常紧接目录。只比对首个标题，避免不同章的同名节提前截断目录。
            if toc_entry_count < 2 or (is_toc_structure and compact != first_toc_heading):
                if is_toc_structure:
                    first_toc_heading = first_toc_heading or compact
                    toc_entry_count += 1
                blocks.append(f'<p class="body-toc-entry">{_docx_paragraph_inline_html(paragraph)}</p>')
                continue
            in_toc = False

        # 通过/修订说明是法规题名的辅助元信息，与正文视觉层级分开。
        if (text.startswith(('（', '(')) and text.endswith(('）', ')'))
                and re.search(r'\d{4}年.*(?:通过|修订|修正|公布)', text)):
            blocks.append(f'<p class="body-document-meta">{_docx_paragraph_inline_html(paragraph)}</p>')
            continue

        is_word_heading = style_name.startswith('heading') or style_name.startswith('标题')
        semantic_class = classify_article_block(
            text,
            source_tag='h2' if is_word_heading else '',
            explicit_heading=is_word_heading,
        )
        if semantic_class:
            blocks.append(f'<p class="{semantic_class}">{_docx_paragraph_inline_html(paragraph)}</p>')
            continue

        cls = ' class="body-centered"' if centered else ''
        blocks.append(f'<p{cls}>{_docx_paragraph_inline_html(paragraph)}</p>')

    return document_title, '\n'.join(blocks)


def parse_docx(file_path: str, preserve_source_format: bool = False) -> dict:
    """解析 Word 文档。

    Word 本身已经提供可靠的段落、标题样式、对齐和列表边界，因此所有来源
    都优先保留原生结构为安全 HTML；参数仅为旧调用兼容保留。
    """
    from docx import Document
    from . import article_word
    from io import BytesIO
    path = Path(file_path)
    raw = path.read_bytes() if path.suffix.lower() == ".docx" and path.stat().st_size <= article_word.LIMIT else None
    doc = Document(BytesIO(raw) if raw else file_path)
    title, content = _docx_to_article_html(doc)
    word_source = None
    source = article_word.editable_import(raw) if raw else None
    if source:
        confirmed, reading, pending = article_word.projections(source[1])
        if pending or doc.tables:
            content = confirmed
        word_source = (raw, reading if pending else content)
    if not title:
        title = Path(file_path).stem
    return {"title": title, "content": content, "format_preserved": True, "word_source": word_source}


def parse_txt(file_path: str) -> dict:
    """解析纯文本文件"""
    for enc in ['utf-8', 'gbk', 'gb2312', 'utf-16']:
        try:
            with open(file_path, 'r', encoding=enc) as f:
                content = f.read()
            break
        except Exception:
            content = ""
    title = extract_title_from_text(content, Path(file_path).stem)
    return {"title": title, "content": content}


def parse_xlsx(file_path: str) -> dict:
    """Read workbook structure, including legacy XLS and uncached formulas."""
    from .article_spreadsheets import parse_spreadsheet
    return parse_spreadsheet(file_path)

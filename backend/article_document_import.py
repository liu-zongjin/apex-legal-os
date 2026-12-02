"""Read Word, plaintext, and spreadsheet documents for article import."""

from __future__ import annotations

import html
import re
from pathlib import Path

from .article_structure import classify_article_block, is_heading_class
from .article_text import extract_title_from_text


def _docx_paragraph_inline_html(paragraph) -> str:
    """保留 Word 中可安全表达的行内格式，不带入字体、字号等外部样式。"""
    parts = []
    for run in paragraph.runs:
        value = html.escape(run.text or "")
        if not value:
            continue
        if run.bold:
            value = f"<strong>{value}</strong>"
        if run.italic:
            value = f"<em>{value}</em>"
        if run.underline:
            value = f"<u>{value}</u>"
        parts.append(value)
    return ''.join(parts) or html.escape(paragraph.text or "")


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
            blocks.append('<p class="body-toc-heading">目录</p>')
            continue

        is_chapter = bool(re.match(r'^第[一二三四五六七八九十百千零〇两\d]+[章节编部分]\s*', text))
        if in_toc:
            toc_class = classify_article_block(text)
            is_toc_structure = is_heading_class(toc_class) and len(text) <= 100
            # 目录通常由连续结构标题构成；已有至少两项后遇到正文，即退出目录。
            # 这比依赖“正文首章必须居中”更可靠，后者曾把整部司法解释都标成目录。
            if is_toc_structure:
                toc_entry_count += 1
                blocks.append(f'<p class="body-toc-entry">{_docx_paragraph_inline_html(paragraph)}</p>')
                continue
            if toc_entry_count < 2:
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

        inline_html = _docx_paragraph_inline_html(paragraph)
        clause = re.match(r'^(第[一二三四五六七八九十百千\d]+条)(?:\s+|&nbsp;)*', text)
        if clause and '<' not in inline_html:
            marker = html.escape(clause.group(1))
            rest = html.escape(text[clause.end():].lstrip())
            inline_html = f'<strong>{marker}</strong>　{rest}'
        cls = ' class="body-centered"' if centered else ''
        blocks.append(f'<p{cls}>{inline_html}</p>')

    return document_title, '\n'.join(blocks)


def parse_docx(file_path: str, preserve_source_format: bool = False) -> dict:
    """解析 Word 文档。

    Word 本身已经提供可靠的段落、标题样式、对齐和列表边界，因此所有来源
    都优先保留原生结构为安全 HTML；参数仅为旧调用兼容保留。
    """
    from docx import Document
    doc = Document(file_path)
    title, content = _docx_to_article_html(doc)
    if not title:
        title = Path(file_path).stem
    return {"title": title, "content": content, "format_preserved": True}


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

"""Render saved AI answers and case research exports as Markdown or DOCX."""

from __future__ import annotations

import datetime
import re
from typing import Any, Callable

from .ai_artifacts import extract_artifacts, markdown_table
from .word_review_comments import ReviewComments, separate_review_notices


def _ai_ask_context_label(context: Any) -> str:
    if not isinstance(context, dict):
        return "全部知识"
    kind = context.get("type")
    if kind == "fada":
        return f"法答网 · {context.get('title') or '全部答问'}"
    if kind == "article":
        return f"文章 · {context.get('title') or '未命名文章'}"
    if kind == "tag":
        return f"标签 · {context.get('tag') or '未命名标签'}"
    if kind == "category":
        return f"目录 · {context.get('catName') or '未命名目录'}"
    if kind == "domain":
        return f"领域 · {context.get('domain') or '未命名领域'}"
    if kind == "author":
        return f"作者 · {context.get('author') or '未知作者'}"
    if kind == "results":
        return "当前检索结果"
    if kind == "case_research":
        return "案件研究 · 案件资料问答"
    return "全部知识"


def format_source_lines(items: list) -> list[str]:
    result = []
    seen = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("name") or item.get("source") or "来源").strip()
        url = str(item.get("url") or item.get("source_url") or "").strip()
        excerpt = str(item.get("excerpt") or item.get("quote") or "").strip()
        metadata = [str(item[key]) for key in ("case_number", "court", "judgment_date", "year") if item.get(key)]
        if metadata:
            title = " · ".join([title, *metadata])
        value = f"{title}：{url}" if url else title
        if item.get("citation_status") == "cited" and item.get("citation_index"):
            value = f"【依据{item['citation_index']}】{value}"
        if excerpt:
            value += f" — {excerpt}"
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def export_source_groups(items):
    cited, candidates = [], []
    for item in items or []:
        if isinstance(item, dict):
            group = candidates if item.get("citation_status") == "candidate" else cited
            group.append(item)
    return [
        ("回答来源", format_source_lines(cited)),
        ("检索所得材料", format_source_lines(candidates)),
    ]


def source_reviews(items):
    """Keep source qualifications available outside the printed bibliography."""
    for item in items or ():
        if isinstance(item, dict) and item.get("source_note"):
            label = item.get("title") or item.get("name") or item.get("source") or "来源"
            yield f"{label} · {item['source_note']}"


def build_markdown(data: dict) -> str:
    created = ""
    if data.get("created_at_ms"):
        created = datetime.datetime.fromtimestamp(data["created_at_ms"] / 1000).strftime("%Y-%m-%d %H:%M")
    metadata = [
        f"- 知识范围：{_ai_ask_context_label(data.get('context'))}",
        f"- AI 模型：{data.get('model') or '未记录'}",
    ]
    if created:
        metadata.append(f"- 生成时间：{created}")
    if data.get("case_title"):
        metadata.append(f"- 关联案件：{data['case_title']}")
    sections = [
        "# 法律操作系统 AI增强",
        "\n".join(metadata),
        "## 问题\n\n" + data["question"].strip(),
        "## 回答\n\n" + separate_review_notices(data["answer"])[0].strip(),
    ]
    for heading, lines in export_source_groups(data.get("sources")):
        if lines:
            sections.append(f"## {heading}\n\n" + "\n".join(f"- {line}" for line in lines))
    safe_trace = safe_research_trace_text(data.get("reasoning"))
    if safe_trace:
        sections.append("## 检索与核验记录\n\n" + safe_trace)
    return "\n\n".join(sections).strip() + "\n"


def safe_research_trace_text(value: Any) -> str:
    """只导出可审计的检索步骤，不导出模型 reasoning_content / 思维链。"""
    lines = []
    for raw_line in str(value or "").splitlines():
        line = raw_line.strip()
        if re.match(r"^（第\s*\d+\s*步）", line):
            lines.append(line)
    return "\n".join(lines)


def utf8_bom_markdown_bytes(markdown: str) -> bytes:
    """为本地 Markdown 下载显式写入 UTF-8 BOM，避免系统默认编码误判中文。"""
    return ("\ufeff" + str(markdown or "")).encode("utf-8")


def _add_ai_export_inline_markdown(
    paragraph,
    text: str,
    *,
    muted: bool = False,
    font_name: str = "Microsoft YaHei",
) -> None:
    """渲染常用 Markdown 行内强调与链接，保持 Word 内容可编辑。"""
    from docx.shared import RGBColor
    from docx.oxml.ns import qn

    def apply_export_font(run) -> None:
        run.font.name = font_name
        fonts = run._element.get_or_add_rPr().rFonts
        fonts.set(qn("w:ascii"), font_name)
        fonts.set(qn("w:hAnsi"), font_name)
        fonts.set(qn("w:eastAsia"), font_name)

    pattern = re.compile(r'(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))')
    cursor = 0
    for match in pattern.finditer(text or ""):
        if match.start() > cursor:
            run = paragraph.add_run(text[cursor:match.start()])
            apply_export_font(run)
            if muted:
                run.font.color.rgb = RGBColor(100, 100, 100)
        token = match.group(0)
        if token.startswith("**"):
            run = paragraph.add_run(token[2:-2])
            apply_export_font(run)
            run.bold = True
        else:
            link = re.match(r'\[([^\]]+)\]\(([^)]+)\)', token)
            label, url = link.groups() if link else (token, "")
            run = paragraph.add_run(f"{label}（{url}）" if url else label)
            apply_export_font(run)
            run.font.color.rgb = RGBColor(31, 78, 121)
            run.underline = True
        cursor = match.end()
    if cursor < len(text or ""):
        run = paragraph.add_run(text[cursor:])
        apply_export_font(run)
        if muted:
            run.font.color.rgb = RGBColor(100, 100, 100)


WORD_LAYOUTS = {
    "legal_standard": {
        "body_font": "仿宋_GB2312", "body_size": 12,
        "heading1_font": "黑体", "heading1_size": 14,
        "heading2_font": "仿宋_GB2312", "heading2_size": 12,
        "title_font": "黑体", "title_size": 20,
        "line_spacing": 24, "body_before": 0, "body_after": 12,
        "heading1_before": 24, "heading1_after": 12,
        "heading2_before": 0, "heading2_after": 12,
        "margins_cm": (3.0, 2.5, 2.5, 2.5),
        "page_size_cm": (21.0, 29.7),
        "accent": (0, 0, 0), "first_line_chars": 2,
    },
    "court_document": {
        "body_font": "仿宋_GB2312", "body_size": 16,
        "heading1_font": "黑体", "heading1_size": 16,
        "heading2_font": "仿宋_GB2312", "heading2_size": 16,
        "title_font": "方正小标宋简体", "title_size": 22,
        "line_spacing": 28, "body_before": 0, "body_after": 0,
        "heading1_before": 28, "heading1_after": 14,
        "heading2_before": 0, "heading2_after": 0,
        "margins_cm": (3.2, 2.8, 3.0, 2.6),
        "page_size_cm": (21.0, 29.7),
        "accent": (0, 0, 0), "first_line_chars": 2,
    },
    "official_document": {
        "body_font": "仿宋_GB2312", "body_size": 16,
        "heading1_font": "黑体", "heading1_size": 16,
        "heading2_font": "楷体_GB2312", "heading2_size": 16,
        "title_font": "方正小标宋简体", "title_size": 22,
        "line_spacing": 28, "body_before": 0, "body_after": 0,
        "heading1_before": 28, "heading1_after": 14,
        "heading2_before": 0, "heading2_after": 0,
        "margins_cm": (3.7, 3.5, 2.8, 2.6),
        "page_size_cm": (21.0, 29.7),
        "accent": (0, 0, 0), "first_line_chars": 2,
    },
    "law_firm_report": {
        "body_font": "Microsoft YaHei", "body_size": 11,
        "heading1_font": "Microsoft YaHei", "heading1_size": 16,
        "heading2_font": "Microsoft YaHei", "heading2_size": 13,
        "title_font": "Microsoft YaHei", "title_size": 23,
        "line_spacing": 20, "body_before": 0, "body_after": 8,
        "heading1_before": 16, "heading1_after": 8,
        "heading2_before": 10, "heading2_after": 6,
        "margins_cm": (2.54, 2.54, 2.54, 2.54),
        "page_size_cm": (21.0, 29.7),
        "accent": (46, 116, 181), "first_line_chars": 0,
    },
}


_CITATION = re.compile(r'【\s*依据\s*(\d+(?:\s*[,，、;；]\s*\d+)*)\s*】|'
                       r'\[(FILE|WEB|citation|文件|网页)\s*:?\s*(\d+)\]', re.I)
_REF = re.compile(r'\[/?REF(?::[^\]\r\n]+)?\]', re.I)


def clean_answer_for_word(answer: str) -> str:
    """Remove interface citation markers from a standalone Word answer only."""
    value = str(answer or "")
    value = re.sub(r'(\*\*|__)\s*(?:【\s*依据\s*\d+(?:\s*[,，、;；]\s*\d+)*\s*】\s*)+\1', '', value)
    value = re.sub(r'【\s*依据\s*\d+(?:\s*[,，、;；]\s*\d+)*\s*】', '', value)
    value = re.sub(r'\[(?:FILE|WEB|citation)\s*:\s*\d+\]', '', value, flags=re.I)
    value = re.sub(r'\[(?:文件|网页)\s*\d+\]', '', value)
    # Historical REF wrappers contain actual source text: remove the tags only.
    return separate_review_notices(_REF.sub('', value))[0].strip()


def _word_answer(data):
    """Keep addressable evidence in the document, even when it is downloaded on its own."""
    answer = data['answer']
    if not data.get('artifact_only'):
        for item in extract_artifacts(answer):
            if item['format'] in ('md', 'txt'):
                # The auto-generated attachment may be an exact copy of the visible answer.
                before, _, after = answer.partition(item['source'])
                body = item['content'].strip()
                title, _, rest = body.partition('\n')
                if before.strip() == body or (title.startswith('# ') and before.strip() == rest.strip()):
                    before = ''
                answer = before + body + after

    answer, notices = separate_review_notices(answer, context=data.get("_warning_context", ""))
    cards, references = {}, {}
    for card in data.get('sources') or []:
        if not isinstance(card, dict) or card.get('citation_status') == 'candidate':
            continue
        if card.get('citation_index'):
            key = '依据' + str(card['citation_index'])
        elif match := re.fullmatch(r'(file|web)-(\d+)', str(card.get('id'))):
            # File indexes can be sparse, and web indexes start again at one.
            key = ('文件' if match[1] == 'file' else '网页') + match[2]
        else:
            # The single-library route removes REF wrappers before saving. Keep its
            # located text without attributing it to an arbitrary sentence or file.
            if (card.get('verified') is True and card.get('article_id') and card.get('quote')
                    and type(card.get('paragraph_index')) is int and card['paragraph_index'] > 0
                    and (not data.get('multiple_artifacts') or card['quote'] in answer)):
                references[f'原文{len(references)+1}'] = card
            continue
        cards[key] = card if key not in cards else None

    unresolved = {}

    def retain(match):
        kind = {'file': '文件', 'web': '网页', 'citation': '依据'}.get(
            (match[2] or '').lower(), match[2] or '依据')
        labels, missing = [], []
        for number in re.findall(r'\d+', match[1] or match[3]):
            key = kind + number
            if cards.get(key):
                references[key] = cards[key]
                labels.append('〔' + key + '〕')
            else:
                missing.append(key)
        if missing:
            # In pleadings these strings can be literal file numbers. Neither
            # normalize them nor assign a source to a missing/ambiguous number.
            unresolved[match[0]] = '、'.join(missing) + '未能对应唯一出处，请核对引用。'
            return match[0]
        return ''.join(labels)

    answer = _CITATION.sub(retain, answer)
    return _REF.sub('', answer).strip(), references, unresolved, notices


def add_firm_header_logo(header, logo, width_twips=None):
    """Use only the configured firm mark, with the same bounds on every Word export."""
    from io import BytesIO
    from PIL import Image
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Cm, Pt

    with Image.open(BytesIO(logo)) as image:
        ratio = image.width / max(1, image.height)
        width_cm = min(width_twips*2.54/1440, 1.6*ratio) if width_twips else min(10.0, 1.2*ratio)
    header.alignment = WD_ALIGN_PARAGRAPH.CENTER
    header.paragraph_format.first_line_indent = Pt(0)
    header.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
    header.add_run().add_picture(BytesIO(logo), width=Cm(width_cm))


def render_docx(
    data: dict,
    layout: str,
    *,
    resolve_layout: Callable[[str], dict],
    logo=None,
) -> bytes:
    """按用户选择的受控排版预设生成正式、可编辑的法律问答 DOCX。"""
    from io import BytesIO
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor, Twips

    preset = resolve_layout(layout)

    doc = Document()
    comments = ReviewComments(doc)
    section = doc.sections[0]
    page_width, page_height = preset.get("page_size_cm", (21.0, 29.7))
    section.page_width, section.page_height = Cm(page_width), Cm(page_height)
    top, bottom, left, right = preset["margins_cm"]
    section.top_margin, section.bottom_margin = Cm(top), Cm(bottom)
    section.left_margin, section.right_margin = Cm(left), Cm(right)
    section.header_distance = section.footer_distance = Cm(1.25)
    structured = preset.get("sample",{}).get("version")==3
    blocks = []
    toc_index = None
    if preset.get("sample"):
        from .word_sample import (HEADINGS, apply_document_defaults, apply_page, export_plan,
                                  format_block, finish_document, structured_plan)
        if not structured:
            apply_page(doc, section, preset["sample"])

    def set_font(run, size=11, color=None, bold=None, font_name=None):
        selected_font = font_name or preset["body_font"]
        run.font.name = selected_font
        run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), selected_font)
        run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), selected_font)
        run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), selected_font)
        run.font.size = Pt(size)
        if color:
            run.font.color.rgb = RGBColor(*color)
        if bold is not None:
            run.bold = bold

    def configure_style(style_name, font_name, size, *, bold=False, before=0, after=0, first_line=0):
        style = doc.styles[style_name]
        style.font.name = font_name
        style._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), font_name)
        style._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), font_name)
        style._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), font_name)
        style.font.size = Pt(size)
        style.font.bold = bold
        style.font.color.rgb = RGBColor(*preset["accent"])
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        style.paragraph_format.line_spacing = Pt(preset["line_spacing"])
        style.paragraph_format.first_line_indent = Pt(first_line)
        return style

    body_indent = preset["body_size"] * preset["first_line_chars"]
    if not structured:
        configure_style(
            "Normal", preset["body_font"], preset["body_size"],
            before=preset.get("body_before", 0), after=preset["body_after"], first_line=body_indent,
        )
        configure_style(
            "Heading 1", preset["heading1_font"], preset["heading1_size"], bold=preset.get("heading1_bold", True),
            before=preset["heading1_before"], after=preset["heading1_after"],
        ).paragraph_format.keep_with_next = True
        configure_style(
            "Heading 2", preset["heading2_font"], preset["heading2_size"], bold=preset.get("heading2_bold", True),
            before=preset["heading2_before"], after=preset["heading2_after"],
        ).paragraph_format.keep_with_next = True
        configure_style(
            "Heading 3", preset["heading2_font"], preset["heading2_size"], bold=preset.get("heading2_bold", True),
            before=preset["heading2_before"], after=preset["heading2_after"],
        ).paragraph_format.keep_with_next = True
    for list_style in ("List Bullet", "List Number"):
        configure_style(
            list_style, preset["body_font"], preset["body_size"],
            after=preset["body_after"],
        )

    artifact_only = bool(data.get("artifact_only"))
    answer_only = bool(data.get("answer_only"))
    sample_page = preset.get("sample",{}).get("page",{}) if answer_only or structured else {}
    if sample_page:
        apply_document_defaults(doc,sample_page)
    if not structured:
        header = section.header.paragraphs[0]
        header.text = "" if artifact_only or answer_only else (data.get("header_title") or "法律操作系统 · AI增强导出")
        header.alignment = WD_ALIGN_PARAGRAPH.CENTER if answer_only else WD_ALIGN_PARAGRAPH.RIGHT
        if answer_only and logo and sample_page.get("useLogo",True):
            add_firm_header_logo(header, logo, sample_page.get("logoWidth"))
            if "logoWidth" in sample_page:
                header.paragraph_format.space_before = Twips(sample_page.get("logoOffset",0))
                header.paragraph_format.space_after = Pt(0)
        for run in header.runs:
            set_font(run, 9, (110, 110, 110), font_name=preset["body_font"])
        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        numbering = sample_page.get("footerNumber","default")
        if numbering != "none":
            if numbering == "default":
                set_font(footer.add_run("第 "), 8.5, (120, 120, 120), font_name=preset["body_font"])
            else:
                footer.paragraph_format.first_line_indent = Pt(0)
                footer.paragraph_format.space_before = footer.paragraph_format.space_after = Pt(0)
                footer.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
            page_run = footer.add_run()
            field_begin = OxmlElement("w:fldChar"); field_begin.set(qn("w:fldCharType"), "begin")
            field_code = OxmlElement("w:instrText"); field_code.set(qn("xml:space"), "preserve"); field_code.text = " PAGE "
            field_separate = OxmlElement("w:fldChar"); field_separate.set(qn("w:fldCharType"), "separate")
            field_value = OxmlElement("w:t"); field_value.text = "1"
            field_end = OxmlElement("w:fldChar"); field_end.set(qn("w:fldCharType"), "end")
            page_run._r.extend((field_begin, field_code, field_separate, field_value, field_end))
            set_font(page_run, 8.5, (120, 120, 120), font_name=preset["body_font"])
            if numbering == "default":
                set_font(footer.add_run(" 页"), 8.5, (120, 120, 120), font_name=preset["body_font"])
            else:
                set_font(page_run, 9, (0,0,0), font_name=preset["body_font"])

    if not artifact_only and not answer_only:
        title = doc.add_paragraph()
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        title.paragraph_format.space_after = Pt(preset["heading1_after"])
        set_font(
            title.add_run(data.get("document_title") or "法律操作系统 AI增强"),
            preset["title_size"], preset["accent"], True, preset["title_font"],
        )
        if structured:
            format_block(title,"title",preset)
            blocks.append((title,"title"))
        subtitle = doc.add_paragraph()
        subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
        subtitle.paragraph_format.space_after = Pt(preset["heading1_after"])
        context_label = _ai_ask_context_label(data.get("context"))
        meta = f"知识范围：{context_label}    AI 模型：{data.get('model') or '未记录'}"
        if data.get("case_title"):
            meta += f"    关联案件：{data['case_title']}"
        set_font(subtitle.add_run(meta), 9.5, (100, 100, 100), font_name=preset["body_font"])

    def add_table(rows, shape=None):
        table = doc.add_table(rows=0, cols=len(rows[0]), style="Table Grid")
        if structured:
            blocks.append((table,"table"))
        # Give long excerpts more room than row numbers and short status labels.
        available = section.page_width - section.left_margin - section.right_margin
        minimum = [Pt((1.5 + min(6, len(title.strip()))) * preset['body_size']) for _, title in rows[0]]
        weights = [min(18, max(len(value.strip()) for _, value in column)) for column in zip(*rows)]
        extra = max(0, available - sum(minimum))
        scale = min(1, available / sum(minimum))
        table.autofit = False
        for column, width, weight in zip(table.columns, minimum, weights):
            column.width = int(width * scale + extra * weight / max(1, sum(weights)))
        if shape:
            for column, width in zip(table.columns, shape["widths"]):
                column.width = Twips(width)
        for index, values in enumerate(rows):
            row = table.add_row()
            row._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))
            if not index:
                row._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))
            for cell, (_, text) in zip(row.cells, values):
                p = cell.paragraphs[0]
                p.paragraph_format.first_line_indent = Pt(0)
                p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
                text = re.sub(r'<br\s*/?>', '\n', text.strip().replace(r'\|', '|'), flags=re.I)
                if re.fullmatch(r'(?:〔(?:依据|文件|网页)\d+〕){2,}', text):
                    text = text.replace('〕〔', '〕\n〔')
                _add_ai_export_inline_markdown(p, text, font_name=preset["body_font"])
                if not index and not shape:
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p.paragraph_format.keep_with_next = True
                    for run in p.runs:
                        run.bold = True

        if shape:
            from .word_sample_table import restore_table
            restore_table(table,shape,rows,preset)

    def add_markdown_block(markdown: str, *, reasoning: bool = False, notes=None):
        nonlocal toc_index
        lines = (markdown or "").splitlines()
        variants, markers, literal, grids = {}, set(), set(), {}
        if structured and not reasoning:
            plan,variants,markers,literal,grids = structured_plan(doc,lines,preset,tables=answer_only,markdown=True)
        else:
            plan = export_plan(doc, lines, preset, markdown=True) if preset.get("sample") and not reasoning else {}
        index = 0
        fence = ''
        while index < len(lines):
            if index in markers:
                if toc_index is None:
                    toc_index = len(blocks)
                index += 1
                continue
            if index in literal:
                p = doc.add_paragraph(lines[index])
                format_block(p,"body",preset)
                blocks.append((p,"literal"))
                index += 1
                continue
            line = lines[index].strip()
            if line.startswith(('```', '~~~')):
                fence = '' if fence and line.startswith(fence) else line[:3]
            rows = grids.get(index) if structured else (markdown_table(lines, index) if answer_only and not fence else [])
            if rows:
                index += len(rows) + 1
                sample = preset.get("sample",{})
                from .word_sample_table import collect_totals, select_table
                shape = select_table(sample, len(doc.tables), rows)
                if shape:
                    index = collect_totals(shape,rows,lines,index)
                    add_table(rows,shape)
                else:
                    add_table(rows)
                continue
            index += 1
            if not line or re.fullmatch(r'-{3,}', line):
                continue
            if index-1 in plan and not re.match(r'^[-*•]\s+',line):
                role,number = plan[index-1]
                style = "Heading "+role[-1] if role in HEADINGS else (
                    "Heading 1" if role in ("factsHeading","review") else None)
                p = doc.add_paragraph(style=style)
                value = re.sub(r"^#{1,10}\s+", "", line.lstrip("> ")).strip()
                if structured:
                    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
                _add_ai_export_inline_markdown(p, value, font_name=preset["body_font"])
                fmt = variants.get(index-1)
                if notes and fmt and "_inline" in fmt and "[^" in value:
                    from .word_sample_notes import include_note_spans
                    fmt = include_note_spans(p.text,fmt)
                format_block(p,role,preset,number,fmt=fmt)
                if structured:
                    blocks.append((p,role))
            elif line.startswith("### "):
                p = doc.add_paragraph(style="Heading 3")
                _add_ai_export_inline_markdown(p, line[4:], font_name=preset["heading2_font"])
            elif line.startswith("## "):
                p = doc.add_paragraph(style="Heading 2")
                _add_ai_export_inline_markdown(p, line[3:], font_name=preset["heading2_font"])
            elif line.startswith("# "):
                if answer_only and not doc.paragraphs and not doc.tables:
                    p = doc.add_paragraph()
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p.paragraph_format.first_line_indent = Pt(0)
                    p.paragraph_format.keep_with_next = True
                    set_font(p.add_run(line[2:]), preset["title_size"], preset["accent"], True, preset["title_font"])
                else:
                    p = doc.add_paragraph(style="Heading 1")
                    _add_ai_export_inline_markdown(p, line[2:], font_name=preset["heading1_font"])
            elif re.match(r'^[-*•]\s+', line):
                p = doc.add_paragraph(style="List Bullet")
                p.paragraph_format.left_indent = Pt(preset["body_size"] * 2)
                p.paragraph_format.first_line_indent = Pt(-preset["body_size"])
                _add_ai_export_inline_markdown(p, re.sub(r'^[-*•]\s+', '', line), muted=reasoning, font_name=preset["body_font"])
            elif not answer_only and re.match(r'^\d+[.、]\s*', line):
                p = doc.add_paragraph(style="List Number")
                p.paragraph_format.left_indent = Pt(preset["body_size"] * 2)
                p.paragraph_format.first_line_indent = Pt(-preset["body_size"])
                _add_ai_export_inline_markdown(p, re.sub(r'^\d+[.、]\s*', '', line), muted=reasoning, font_name=preset["body_font"])
            else:
                p = doc.add_paragraph()
                _add_ai_export_inline_markdown(p, line.lstrip('> ').strip(), muted=reasoning, font_name=preset["body_font"])

    if not answer_only and (data.get("question") or "").strip():
        doc.add_heading(data.get("question_heading") or "问题", level=1)
        add_markdown_block(data["question"])
    if not answer_only and data.get("answer_heading", "回答"):
        doc.add_heading(data.get("answer_heading") or "回答", level=1)
    if answer_only:
        answer, references, unresolved, notices = _word_answer(data)
    else:
        answer, notices = separate_review_notices(data["answer"])
        notices.extend(data.get("_review_notices", ()))
        notices.extend(source_reviews(data.get("sources")))
        references, unresolved = {}, {}
    notes = {}
    if structured and answer_only and "[^" in answer and not data.get("_literal_notes"):
        from .word_sample_notes import split_notes
        answer, notes = split_notes(answer)
    add_markdown_block(answer,notes=notes)
    if notices or unresolved:
        # Find anchors after inline styling and table merges, before generated
        # TOC entries and source excerpts can duplicate a citation.
        body = doc._element.body
        if notices:
            anchor = next(body.iter(qn("w:p")), None)
            if anchor is None:
                anchor = doc.add_paragraph()._p
            for notice in notices:
                comments.add(anchor, notice)
        if unresolved:
            for paragraph in body.iter(qn("w:p")):
                text = ''.join(t.text or '' for t in paragraph.iter(qn("w:t")))
                for citation in _CITATION.finditer(text):
                    comments.add(paragraph, unresolved.get(citation[0]))
    if references:
        doc.add_heading('引文与出处', level=1)
        for key, card in references.items():
            title = card.get('title') or card.get('name') or '未标明标题'
            paragraph = card.get('paragraph_index')
            location = card.get('locator') or card.get('heading')
            if type(paragraph) is int and paragraph > 0:
                location = f'{location} · 第{paragraph}段' if location else f'第{paragraph}段'
            details = [title, location, card.get('url')]
            line = doc.add_paragraph()
            if not location and not card.get('url'):
                comments.add(line._p, '原文位置待核。')
            comments.add(line._p, card.get('source_note'))
            line.paragraph_format.first_line_indent = Pt(0)
            line.paragraph_format.keep_with_next = True
            line.add_run(f'〔{key}〕').bold = True
            line.add_run(' · '.join(str(part) for part in details if part))
            quotes = [card.get('quote') or card.get('excerpt'), *(card.get('word_quotes') or [])]
            if card.get('vision') or card.get('ocr'):
                comments.add(line._p, '识读文字，请核对原页。')
            for quote in dict.fromkeys(q for q in quotes if isinstance(q, str) and q.strip()):
                doc.add_paragraph(quote)
    if not answer_only:
        for heading, lines in export_source_groups(data.get("sources")):
            if not lines:
                continue
            doc.add_heading(heading, level=1)
            for line in lines:
                p = doc.add_paragraph(style="List Bullet")
                p.paragraph_format.left_indent = Pt(preset["body_size"] * 2)
                p.paragraph_format.first_line_indent = Pt(-preset["body_size"])
                _add_ai_export_inline_markdown(p, line, font_name=preset["body_font"])
    safe_trace = '' if answer_only else safe_research_trace_text(data.get("reasoning"))
    if safe_trace:
        doc.add_heading("检索与核验记录", level=1)
        add_markdown_block(safe_trace, reasoning=True)

    if structured:
        finish_document(doc,preset,blocks,logo,toc_index=toc_index)
        if notes:
            from .word_sample_notes import apply_notes
            if not apply_notes(doc,blocks,preset,notes):
                # A marker consumed by a link or heading cannot become a
                # footnote safely. Preserve every reference and definition.
                return render_docx(dict(data,_literal_notes=True),layout,resolve_layout=lambda _:preset,logo=logo)
    comments.apply()
    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()

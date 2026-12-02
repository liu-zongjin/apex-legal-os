"""Built-in Word layout and an offline reading preview for engagement contracts."""
from __future__ import annotations

import base64
from html import escape
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.text.run import Run


def write_builtin_template(path: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = Mm(26)
    section.top_margin, section.bottom_margin = Mm(27), Mm(24)
    style = document.styles["Normal"]
    style.font.size = Pt(11)
    style.paragraph_format.line_spacing = 1.4
    style.paragraph_format.space_after = Pt(7)
    style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "宋体")
    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    header.add_run("{{firm.logo}}")
    title = document.add_paragraph("委托代理合同")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.runs[0].bold = True
    title.runs[0].font.size = Pt(21)
    for line in (
        "{{firm.code}}　{{contract.cover_month}}",
        "甲方（委托人）：{{client.details}}",
        "送达地址：{{client.address}}　电子邮箱：{{client.email}}",
        "乙方（律师事务所）：{{firm.name}}",
        "统一社会信用代码：{{firm.credit_code}}",
        "地址：{{firm.address}}　电话：{{firm.phone}}",
        "甲方因{{engagement.background_matter}}，聘请乙方律师在{{engagement.background_stage}}阶段担任委托代理人。",
    ):
        document.add_paragraph(line)
    sections = (
        ("第一条　委托代理事项", (
            "乙方接受甲方委托，委派律师在下列{{engagement.matter_label}}中担任甲方的委托代理人。",
            "案件名称：{{case.title}}", "案号：{{case.number}}",
            "对方当事人：{{opponents.names}}　案由：{{case.type}}",
            "审判／仲裁机构：{{case.court}}　争议标的额：{{case.subject_amount}}",
            "{{engagement.scope}}",
        )),
        ("第二条　委托代理权限", ("{{engagement.authority_lines}}",)),
        ("第三条　代理律师", ("乙方委派{{engagement.lawyers}}担任代理律师。",)),
        ("第四条　律师代理费", (
            "{{engagement.fee_clause}}", "收款户名：{{firm.name}}",
            "开户银行：{{firm.bank}}　银行账号：{{firm.account}}",
        )),
        ("第五条　合同份数与签署", (
            "本合同一式{{engagement.copies}}份。",
            "甲方（签字或盖章）：________________",
            "乙方（盖章）：{{firm.name}}",
            "签署日期：{{engagement.sign_date}}",
        )),
    )
    for label, paragraphs in sections:
        heading = document.add_paragraph()
        heading.paragraph_format.keep_with_next = True
        heading.add_run(label).bold = True
        for paragraph in paragraphs:
            document.add_paragraph(paragraph)
    document.save(path)


def render_reading_preview(docx_path: Path) -> Path:
    """Show document text, basic run styles and tables when pagination is unavailable."""
    document = Document(docx_path)
    wrappers = {qn(f"w:{name}") for name in ("sdt", "sdtContent", "hyperlink", "customXml", "smartTag", "ins", "fldSimple")}

    def visible_children(element, tags):
        for child in element:
            if child.tag in tags:
                yield child
            elif child.tag in wrappers:
                yield from visible_children(child, tags)

    def render_paragraph(paragraph: Paragraph) -> str:
        parts = []
        for element in visible_children(paragraph._p, {qn("w:r")}):
            run = Run(element, paragraph)
            text = escape(run.text or "").replace("\n", "<br>")
            if text:
                for enabled, tag in ((run.bold, "b"), (run.italic, "i"), (run.underline, "u")):
                    if enabled:
                        text = f"<{tag}>{text}</{tag}>"
                parts.append(text)
            for blip in run._r.xpath(".//a:blip"):
                part = paragraph.part.related_parts.get(blip.get(qn("r:embed")))
                if part and part.content_type in {"image/png", "image/jpeg", "image/gif"}:
                    encoded = base64.b64encode(part.blob).decode("ascii")
                    parts.append(f'<img alt="" src="data:{part.content_type};base64,{encoded}">')
        align = {WD_ALIGN_PARAGRAPH.CENTER: "center", WD_ALIGN_PARAGRAPH.RIGHT: "right"}.get(paragraph.alignment, "left")
        return f'<p style="text-align:{align}">{"".join(parts) or escape(paragraph.text)}</p>'

    def render_container(element, parent) -> str:
        blocks = []
        for block in visible_children(element, {qn("w:p"), qn("w:tbl")}):
            if block.tag == qn("w:p"):
                blocks.append(render_paragraph(Paragraph(block, parent)))
            else:
                table = Table(block, parent)
                rows = []
                for row in table.rows:
                    cells = "".join(f"<td>{render_container(cell._tc, cell)}</td>" for cell in row.cells)
                    rows.append(f"<tr>{cells}</tr>")
                blocks.append("<table>" + "".join(rows) + "</table>")
        return "".join(blocks)

    preview = docx_path.with_suffix(".html")
    stories = {"header": [], "footer": []}
    seen_parts = set()
    for section in document.sections:
        prefixes = [""]
        if section.different_first_page_header_footer:
            prefixes.append("first_page_")
        if document.settings.odd_and_even_pages_header_footer:
            prefixes.append("even_page_")
        for kind in stories:
            for prefix in prefixes:
                story = getattr(section, prefix + kind)
                if not story.is_linked_to_previous and story.part.partname not in seen_parts:
                    stories[kind].append(render_container(story._element, story))
                    seen_parts.add(story.part.partname)
    body = "".join(stories["header"]) + render_container(document.element.body, document) + "".join(stories["footer"])
    preview.write_text(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<style>body{margin:0;background:#e8ebf0;color:#242528;font:15px/1.65 system-ui}'
        'main{box-sizing:border-box;max-width:794px;background:white;min-height:90vh;margin:12px auto;padding:6%}'
        'p{margin:0 0 .65em;white-space:pre-wrap;overflow-wrap:anywhere}img{max-width:100%;max-height:14rem}'
        'table{width:100%;border-collapse:collapse;margin:.5em 0}td{border:1px solid #ddd;padding:.4em}</style>'
        f'<main>{body}</main></html>', encoding="utf-8",
    )
    return preview

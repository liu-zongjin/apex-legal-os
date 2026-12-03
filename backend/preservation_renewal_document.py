"""Render renewal applications using the reference forms' Word layout."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from datetime import date
from io import BytesIO

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Twips


_HALF_LINE = (157, 50)
_FULL_LINE = (313, 100)
_TWO_LINES = (625, 200)

# The table data always arrives as (account holder, account number, bank, period).
_TABLE_LAYOUTS = {
    "litigation": ((0, 1, 2, 3), (2020, 2207, 1972, 2320), (720, 961), 4998),
    "construction": ((0, 2, 1, 3), (1316, 2699, 2347, 2160), (0, 0), 0),
    "arbitration": ((0, 1, 2), (2985, 2755, 2905), (567, 567), 5072),
}


def _word_element(tag, **attributes):
    element = OxmlElement(f"w:{tag}")
    for key, value in attributes.items():
        element.set(qn(f"w:{key}"), str(value))
    return element


def _font(run, *, size, bold=False, family="仿宋"):
    run.font.name = family
    run.font.size = Pt(size)
    run.bold = bold
    properties = run._element.get_or_add_rPr()
    fonts = properties.rFonts
    fonts.set(qn("w:eastAsia"), family)
    fonts.set(qn("w:cs"), family)
    fonts.set(qn("w:hint"), "eastAsia")
    properties.append(_word_element("lang", val="en-US", eastAsia="zh-CN"))


def _paragraph(
    document,
    text,
    *,
    align=WD_ALIGN_PARAGRAPH.LEFT,
    size=14,
    bold=False,
    family="仿宋",
    line=24,
    before=(0, 0),
    after=_FULL_LINE,
    indent=False,
    keep_next=False,
    outline_level=9,
    emphasis="",
):
    paragraph = document.add_paragraph()
    paragraph.alignment = align
    formatting = paragraph.paragraph_format
    formatting.widow_control = False
    formatting.keep_with_next = keep_next
    formatting.line_spacing = Pt(line) if line else 1.0
    formatting.space_before = Twips(before[0])
    formatting.space_after = Twips(after[0])
    properties = paragraph._p.get_or_add_pPr()
    spacing = properties.spacing
    for side, value in (("before", before[1]), ("after", after[1])):
        if value:
            # Word's Chinese paragraph spacing is expressed in hundredths of a line.
            # Keep the twip equivalent as well for renderers that read absolute values.
            spacing.set(qn(f"w:{side}Lines"), str(value))
    if indent:
        formatting.first_line_indent = Pt(28)
        properties.ind.set(qn("w:firstLineChars"), "200")
    properties.append(_word_element("outlineLvl", val=outline_level))

    if emphasis and emphasis in text:
        lead, _, tail = text.partition(emphasis)
        _font(paragraph.add_run(lead), size=size, bold=bold, family=family)
        _font(paragraph.add_run(emphasis), size=size, bold=True, family=family)
        _font(paragraph.add_run(tail), size=size, bold=bold, family=family)
    else:
        _font(paragraph.add_run(text), size=size, bold=bold, family=family)
    properties.append(deepcopy(paragraph.runs[0]._element.rPr))
    return paragraph


def _configure_page(document):
    section = document.sections[0]
    section.page_width = Twips(11906)
    section.page_height = Twips(16838)
    section.top_margin = section.bottom_margin = Twips(1440)
    section.left_margin = section.right_margin = Twips(1800)
    section.header_distance = Twips(851)
    section.footer_distance = Twips(992)
    columns = section._sectPr.find(qn("w:cols"))
    columns.set(qn("w:num"), "1")
    columns.set(qn("w:space"), "425")
    grid = section._sectPr.find(qn("w:docGrid"))
    grid.set(qn("w:type"), "lines")
    grid.set(qn("w:linePitch"), "312")
    grid.set(qn("w:charSpace"), "0")

    settings = document.settings.element
    settings.find(qn("w:defaultTabStop")).set(qn("w:val"), "420")
    settings.find(qn("w:characterSpacingControl")).set(qn("w:val"), "compressPunctuation")
    for option in settings.xpath("w:compat/w:compatSetting[@w:name='compatibilityMode']"):
        option.set(qn("w:val"), "14")


def _case_number_lines(variant, case_numbers):
    numbers = [(label.rstrip("：:"), value.strip()) for label, value in case_numbers if value.strip()]
    if variant in {"construction", "construction_property"} and len(numbers) > 1:
        label, first = numbers[0]
        if all(other in ("", label) for other, _ in numbers[1:]):
            lead = f"{label}:{first}" if label else first
            return [f"{lead}/", "/".join(value for _, value in numbers[1:])]
    lines = []
    for label, value in numbers:
        separator = "：" if label == "保全案号" else ":"
        line = f"{label}{separator}{value}" if label else value
        lines.append(f"{line}    " if variant == "arbitration" and label == "仲裁案号" else line)
    return lines


def _add_property_table(document, variant, property_rows):
    positions, widths, heights, percent = _TABLE_LAYOUTS.get(variant, _TABLE_LAYOUTS["litigation"])
    period = "冻结期间" if variant == "construction" else "冻结期限"
    headings = ("户名", "账号", "开户行", period)
    table = document.add_table(rows=0, cols=len(positions))
    table.style = "Table Grid"
    if percent:
        width = table._tbl.tblPr.find(qn("w:tblW"))
        width.set(qn("w:type"), "pct")
        width.set(qn("w:w"), str(percent))
    for column, width in zip(table.columns, widths):
        column.width = Twips(width)

    for index, values in enumerate((headings, *property_rows)):
        row = table.add_row()
        is_header = index == 0
        row_height = heights[0 if is_header else 1]
        if row_height:
            row.height = Twips(row_height)
            row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
        if is_header:
            row._tr.get_or_add_trPr().append(_word_element("tblHeader"))
        for cell, column in zip(row.cells, positions):
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.0
            _font(paragraph.add_run(values[column]), size=12, bold=is_header)


def render_preservation_renewal_docx(
    *,
    variant: str,
    court: str,
    case_numbers: Sequence[tuple[str, str]],
    applicant: str,
    facts: Sequence[str],
    request: str,
    signature_date: date,
    agent: str = "",
    property_rows: Sequence[tuple[str, str, str, str]] = (),
    attachment_title: str = "",
    title: str = "续封申请书",
    asset_emphasis: str = "",
) -> bytes:
    """Place verified metadata and generated prose in the selected reference layout."""
    document = Document()
    _configure_page(document)
    document.core_properties.title = title
    document.core_properties.subject = "财产保全"
    document.core_properties.author = ""
    document.core_properties.last_modified_by = ""
    document.core_properties.comments = ""

    enforcement = variant == "enforcement"
    _paragraph(
        document, title, align=WD_ALIGN_PARAGRAPH.CENTER, size=20, bold=True,
        family="黑体", line=None, before=_FULL_LINE if enforcement else (0, 0),
        after=_HALF_LINE, keep_next=True,
    )
    metadata_gap = _HALF_LINE if enforcement else (0, 0)
    for line in _case_number_lines(variant, case_numbers):
        _paragraph(
            document, line, align=WD_ALIGN_PARAGRAPH.RIGHT, size=14 if enforcement else 12,
            line=22, before=metadata_gap, after=metadata_gap, keep_next=True, outline_level=0,
        )
    _paragraph(
        document, f"{court.rstrip('：:')}：", bold=True,
        before=(0, 0) if enforcement else _FULL_LINE,
        after=_FULL_LINE if enforcement else _HALF_LINE, keep_next=True,
    )
    for fact in facts:
        _paragraph(document, fact, align=WD_ALIGN_PARAGRAPH.JUSTIFY, indent=True, emphasis=asset_emphasis)
    if property_rows:
        _add_property_table(document, variant, property_rows)
    _paragraph(
        document, request, align=WD_ALIGN_PARAGRAPH.JUSTIFY, indent=True,
        before=(0, 0) if enforcement or variant == "construction_property" else _TWO_LINES,
    )

    if enforcement:
        _paragraph(document, "", keep_next=True)
    sign_after = _FULL_LINE if enforcement else _HALF_LINE
    applicant_padding = " " if enforcement else "      " if variant == "arbitration" else "  "
    _paragraph(
        document, f"申请人：{applicant}{applicant_padding}", align=WD_ALIGN_PARAGRAPH.RIGHT,
        after=sign_after, keep_next=True,
    )
    if agent:
        agent_padding = "        " if enforcement else "      \t\t\t"
        _paragraph(
            document, f"委托代理人：{agent}{agent_padding}", align=WD_ALIGN_PARAGRAPH.RIGHT,
            after=sign_after, keep_next=True,
        )
    date_text = f"{signature_date.year}年{signature_date.month}月{signature_date.day}日"
    date_padding = "    " if enforcement else "    \t" if variant == "arbitration" else "    \t\t"
    _paragraph(document, f"{date_text}{date_padding}", align=WD_ALIGN_PARAGRAPH.RIGHT)
    if attachment_title:
        if variant != "arbitration":
            _paragraph(document, "", keep_next=True)
        _paragraph(document, f"附：{attachment_title}", bold=True)

    output = BytesIO()
    document.save(output)
    return output.getvalue()

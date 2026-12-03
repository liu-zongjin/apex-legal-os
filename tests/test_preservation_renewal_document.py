from datetime import date
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

from backend.preservation_renewal_document import render_preservation_renewal_docx


def _render(variant, case_numbers, **fields):
    return render_preservation_renewal_docx(
        variant=variant,
        court="示例区人民法院",
        case_numbers=case_numbers,
        applicant="示例申请人",
        facts=["申请人与被申请人之间的财产纠纷一案，前次查封了示例资产。"],
        request="申请续行查封前述资产。",
        signature_date=date(2026, 12, 3),
        **fields,
    )


def test_arbitration_document_preserves_the_case_number_and_body_roles_without_branding():
    content = _render(
        "arbitration", [("仲裁案号", "（2026）示仲1号"), ("保全案号", "（2026）示财保2号")],
    )
    document = Document(BytesIO(content))
    section = document.sections[0]
    assert (section.page_width.twips, section.page_height.twips) == (11906, 16838)
    assert (section.top_margin.twips, section.bottom_margin.twips) == (1440, 1440)
    assert (section.left_margin.twips, section.right_margin.twips) == (1800, 1800)
    assert not any(name.startswith(("word/header", "word/media/")) for name in ZipFile(BytesIO(content)).namelist())

    title, arbitration, preservation, court, facts, request, applicant, signed_on = document.paragraphs
    assert (title.alignment, title.runs[0].font.name, title.runs[0].font.size.pt, title.runs[0].bold) == (
        WD_ALIGN_PARAGRAPH.CENTER, "黑体", 20, True,
    )
    assert arbitration.text.strip() == "仲裁案号:（2026）示仲1号"
    assert preservation.text == "保全案号：（2026）示财保2号"
    assert preservation.alignment == WD_ALIGN_PARAGRAPH.RIGHT
    assert preservation.paragraph_format.line_spacing.pt == 22
    assert preservation.runs[0].font.size.pt == 12
    assert (court.text, court.alignment, court.runs[0].bold) == ("示例区人民法院：", WD_ALIGN_PARAGRAPH.LEFT, True)
    assert facts.paragraph_format.line_spacing.pt == 24
    assert facts._p.pPr.ind.get(qn("w:firstLineChars")) == "200"
    assert facts.runs[0]._element.rPr.rFonts.get(qn("w:eastAsia")) == "仿宋"
    assert request._p.pPr.spacing.get(qn("w:beforeLines")) == "200"
    assert applicant.alignment == signed_on.alignment == WD_ALIGN_PARAGRAPH.RIGHT


def test_asset_table_and_attachment_follow_their_reference_roles():
    content = _render(
        "construction", [("案号", "示例案号一"), ("案号", "示例案号二")],
        property_rows=[("示例户名", "1234", "示例银行", "2027年1月1日")],
        attachment_title="财产保全情况告知书",
    )
    document = Document(BytesIO(content))
    table = document.tables[0]
    assert [cell.text for cell in table.rows[0].cells] == ["户名", "开户行", "账号", "冻结期间"]
    assert [cell.text for cell in table.rows[1].cells] == ["示例户名", "示例银行", "1234", "2027年1月1日"]
    assert table._tbl.getnext() is document.paragraphs[5]._p
    assert document.paragraphs[5].text == "申请续行查封前述资产。"
    assert document.paragraphs[-1].text == "附：财产保全情况告知书"
    assert document.paragraphs[-1].runs[0].bold

    property_document = Document(BytesIO(_render(
        "construction_property", [("案号", "示例案号")], asset_emphasis="示例资产",
    )))
    assert [(run.text, run.bold) for run in property_document.paragraphs[3].runs if run.bold] == [("示例资产", True)]
    assert property_document.paragraphs[4].paragraph_format.space_before.pt == 0

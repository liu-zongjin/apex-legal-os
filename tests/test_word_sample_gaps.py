"""Blank paragraph positions and ideographic spaces must not absorb body styles."""
import asyncio
from io import BytesIO
import json

from docx import Document
from docx.enum.text import WD_BREAK
from docx.shared import Pt, Twips

from backend.ask_export_rendering import render_docx
from backend.word_sample import recognize, validated
from backend.word_layout_routes import _validated_custom_word_layout


def _layout(doc):
    out = BytesIO()
    doc.save(out)
    layout = asyncio.run(recognize(out.getvalue()))["layout"]
    return _validated_custom_word_layout(json.loads(json.dumps(layout)))


def _render(layout, answer):
    output = render_docx(dict(answer=answer, answer_only=True), "custom", resolve_layout=lambda _: layout)
    return Document(BytesIO(output))


def test_sparse_gaps_are_attached_to_positions_not_longest_body():
    doc = Document()
    doc.add_paragraph("法律意见书")
    for i in range(12):
        if i % 4 == 0:
            doc.add_paragraph().paragraph_format.line_spacing = Twips(360+i)
        doc.add_paragraph("旧稿。" * (14 if i % 4 == 0 else 1))
    layout = _layout(doc)
    assert "旧稿" not in str(layout)
    answer = "# 法律意见书\n" + "新内容。\n"*16
    out = _render(layout, answer)
    blanks = [(i, p.paragraph_format.line_spacing.twips)
              for i, p in enumerate(out.paragraphs) if not p.text]
    assert blanks == [(1, 360), (6, 364), (11, 368)]
    assert len(out.paragraphs) == 20
    assert len(_render(layout, "# 法律意见书\n内容。").paragraphs) == 3


def test_leading_and_trailing_gaps_keep_each_mark_and_are_not_headings():
    doc = Document()
    doc.add_paragraph().paragraph_format.space_before = Pt(9)
    doc.add_paragraph("法律意见书")
    for size in (7, 8, 9, 10):
        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = Pt(size+5)
    doc.add_heading("旧标题", 1)
    doc.add_paragraph("正文。")
    doc.add_paragraph().paragraph_format.line_spacing = Pt(12)
    doc.add_paragraph().paragraph_format.line_spacing = Pt(17)
    out = _render(_layout(doc), "# 法律意见书\n## 新标题\n甲。\n乙。")
    paras = out.paragraphs
    assert [p.text for p in paras] == ["", "法律意见书", "", "", "", "", "新标题", "甲。", "乙。", "", ""]
    assert paras[0].paragraph_format.space_before.pt == 9
    assert [p.paragraph_format.line_spacing.pt for p in paras[2:6] + paras[-2:]] == [12, 13, 14, 15, 12, 17]
    assert not any(p._p.xpath("w:pPr/w:outlineLvl") for p in paras if not p.text)


def test_repeated_fullwidth_padding_and_position_specific_exceptions():
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_heading("　旧小节", 1)
    doc.add_paragraph("　　旧内容。")
    doc.add_heading("另一个旧小节", 1)
    doc.add_paragraph("　　第二段。")
    doc.add_paragraph("代理人：旧名　　")
    layout = _layout(doc)
    out = _render(layout, "# 法律意见书\n## 前言\n**新案**甲。\n## 结论\n　　新案乙。\n新案丙。\n代理人：甲")
    assert [p.text for p in out.paragraphs] == [
        "法律意见书", "　前言", "　　新案甲。", "结论", "　　新案乙。", "　　新案丙。", "代理人：甲　　"]
    assert next(run for run in out.paragraphs[2].runs if "新案" in run.text).bold


def test_no_duplicate_page_or_section_separators():
    doc = Document()
    doc.add_paragraph("律师函")
    doc.add_page_break()
    doc.add_paragraph("旧内容。")
    doc.add_section()
    doc.add_paragraph().paragraph_format.line_spacing = Pt(17)
    doc.add_heading("旧标题", 1)
    out = _render(_layout(doc), "# 律师函\n新正文。\n## 新标题")
    assert [p.text for p in out.paragraphs] == ["律师函", "", "新正文。", "", "", "新标题"]
    assert out.paragraphs[1]._p.xpath(".//w:br/@w:type")==["page"]
    assert not out.paragraphs[2].paragraph_format.page_break_before
    assert out.paragraphs[3]._p.xpath("w:pPr/w:sectPr")
    assert out.paragraphs[4].paragraph_format.line_spacing.pt == 17


def test_page_breaks_before_text_after_text_and_in_separate_paragraphs():
    doc = Document()
    doc.add_paragraph("律师函")
    doc.add_paragraph("旧甲。")
    p = doc.add_paragraph()
    p.add_run("　")
    p.add_run().add_break(WD_BREAK.PAGE)
    p.add_run("旧乙。")
    doc.add_paragraph("旧丙。").add_run().add_break(WD_BREAK.PAGE)
    doc.add_paragraph("旧丁。")
    doc.add_page_break()
    doc.add_paragraph()
    doc.add_paragraph("旧戊。")
    p = doc.add_paragraph()
    p.add_run().add_break(WD_BREAK.PAGE)
    p.add_run("旧己。")
    layout = _layout(doc)
    assert [(b["role"],b["index"]) for b in layout["sample"]["breaks"]] == [
        ("body", i) for i in (2, 4, 5, 6)]
    out = _render(layout, "# 律师函\n甲。\n乙。\n丙。\n丁。\n戊。\n己。")
    assert [p.text for p in out.paragraphs] == ["律师函", "甲。", "　乙。", "丙。", "丁。", "", "", "戊。", "己。"]
    assert out.paragraphs[5]._p.xpath(".//w:br/@w:type")==["page"]
    assert [p.text for p in out.paragraphs if p.paragraph_format.page_break_before] == [
        "　乙。", "丁。", "己。"]


def test_legacy_gaps_remain_supported():
    doc = Document()
    doc.add_paragraph("律师函")
    doc.add_paragraph("正文。")
    layout = _layout(doc)
    profile = layout["sample"]
    profile["version"] = 2
    profile["body"].update(blankBefore=1, beforeGap={"line": 355, "lineRule": "exact"})
    layout["sample"] = validated(profile)
    out = _render(layout, "# 律师函\n新正文。")
    assert [p.text for p in out.paragraphs] == ["律师函", "", "新正文。"]
    assert out.paragraphs[1].paragraph_format.line_spacing.twips == 355


def test_adjacent_and_final_manual_breaks_keep_their_blank_paragraph_order():
    doc = Document()
    doc.add_paragraph("律师函")
    doc.add_page_break()
    doc.add_paragraph().paragraph_format.line_spacing = Pt(16)
    doc.add_page_break()
    doc.add_page_break()
    doc.add_paragraph("说明。")
    doc.add_page_break()
    out = _render(_layout(doc), "# 律师函\n新正文。")
    assert [i for i, p in enumerate(out.paragraphs) if p._p.xpath(".//w:br[@w:type='page']")] == [1, 3, 4, 6]
    assert out.paragraphs[2].paragraph_format.line_spacing.pt == 16


def test_mixed_padding_respects_run_order_and_does_not_duplicate_partial_edges():
    from backend.word_sample_gaps import restore_gaps

    doc = Document()
    doc.add_paragraph("律师函")
    doc.add_paragraph("\t  　　说明。　\xa0\t")
    layout = _layout(doc)
    out = _render(layout, "# 律师函\n新正文。")
    assert out.paragraphs[-1].text == "\t  　　新正文。　\xa0\t"
    target = Document()
    p = target.add_paragraph()
    p.add_run("\t")
    p.add_run("新正文。").bold = True
    p.add_run("\t")
    for _ in range(2):
        restore_gaps(target, [(p._p, "body")], layout)
        assert p.text == "\t  　　新正文。　\xa0\t"
        assert p.runs[1].bold
    p = target.add_paragraph("\t 新正文。\xa0\t")
    restore_gaps(target, [(p._p, "body")], layout)
    assert p.text == "\t  　　新正文。　\xa0\t"


def test_extra_paragraphs_before_section_do_not_move_later_gaps_and_breaks():
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("旧甲。")
    doc.add_section()
    doc.add_heading("结论", 1)
    doc.add_paragraph().paragraph_format.line_spacing = Pt(14)
    doc.add_paragraph("    旧乙。")
    doc.add_page_break()
    doc.add_paragraph("旧丙。")
    layout = _layout(doc)
    out = _render(layout, "# 法律意见书\n甲。\n新增。\n新增。\n## 结论\n乙。\n丙。")
    assert [p.text for p in out.paragraphs] == [
        "法律意见书", "甲。", "新增。", "新增。", "", "结论", "", "    乙。", "", "丙。"]
    assert out.paragraphs[-4].paragraph_format.line_spacing.pt == 14
    assert out.paragraphs[-2]._p.xpath(".//w:br[@w:type='page']")
    short = _render(layout, "# 法律意见书\n甲。\n另增一段。\n另增一段。")
    assert [p.text for p in short.paragraphs] == ["法律意见书", "甲。", "另增一段。", "另增一段。"]

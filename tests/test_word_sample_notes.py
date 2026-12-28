"""Synthetic Word footnotes. The original note and field must never enter exports."""
import asyncio
from io import BytesIO
import json
from zipfile import ZipFile

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.opc.constants import CONTENT_TYPE, RELATIONSHIP_TYPE
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart
from docx.oxml import OxmlElement
from docx.shared import Pt
import pytest

from backend.ask_export_rendering import render_docx
from backend.word_layout_routes import _validated_custom_word_layout
from backend.word_sample import W, _xml, recognize
from backend.word_sample_notes import apply_notes, include_note_spans, split_notes, validate_notes


def _element(tag, **attrs):
    node = OxmlElement("w:"+tag)
    for k, v in attrs.items():
        node.set(W+k, str(v))
    return node


def _source(*, mixed=False):
    doc = Document()
    doc.add_paragraph("法律意见书")
    p = doc.add_paragraph("原稿正文。")
    ref = p.add_run()
    ref.font.name = "Cambria"
    ref.font.size = Pt(9)
    ref.font.superscript = True
    ref._r.append(_element("footnoteReference", id=22))
    root = _element("footnotes")
    for key, kind in ((24, "separator"), (25, "continuationSeparator")):
        special = _element("footnote", id=key, type=kind)
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Pt(28)
        p.add_run()._r.append(_element(kind))
        special.append(p._p)
        root.append(special)
    note = _element("footnote", id=22)
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = Pt(15.5)
    p.paragraph_format.keep_together = True
    p.paragraph_format.first_line_indent = Pt(0)
    marker = p.add_run()
    marker.font.superscript = True
    marker.font.size = Pt(8)
    marker._r.append(_element("footnoteRef"))
    r = p.add_run(" 原稿脚注禁止复用。")
    r.font.name = "Arial"
    r.font.size = Pt(10.5)
    if mixed:
        p.add_run("旧词").underline = True
    p.add_run()._r.append(_element("fldSimple", instr="INCLUDETEXT OldSource"))
    note.append(p._p)
    root.append(note)
    part = XmlPart(PackURI("/word/footnotes.xml"), CONTENT_TYPE.WML_FOOTNOTES, root, doc.part.package)
    doc.part.relate_to(part, RELATIONSHIP_TYPE.FOOTNOTES)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _layout():
    result = asyncio.run(recognize(_source()))
    return _validated_custom_word_layout(json.loads(json.dumps(result["layout"])))


def _render(layout, answer, **extra):
    return render_docx({"answer_only": True, "answer": answer, **extra},
                       "custom", resolve_layout=lambda _: layout)


def test_named_footnote_style_and_per_note_spacing_are_distinct_from_text_size():
    doc = Document()
    text_style = doc.styles.add_style("Footnote Text", WD_STYLE_TYPE.PARAGRAPH, builtin=True)
    text_style.font.size = Pt(9)
    reference = doc.styles.add_style("Footnote Reference", WD_STYLE_TYPE.CHARACTER, builtin=True)
    reference.font.superscript = True
    doc.add_paragraph("法律意见书")
    paragraph = doc.add_paragraph("原稿正文。")
    root = _element("footnotes")
    for key, size in ((0, 14), (1, None)):
        ref = paragraph.add_run(style=reference)
        ref.font.size = Pt(14)
        ref._r.append(_element("footnoteReference", id=key))
        note = _element("footnote", id=key)
        p = doc.add_paragraph(style=text_style)
        marker = p.add_run(style=reference)
        marker.font.size = Pt(14)
        marker._r.append(_element("footnoteRef"))
        pad = p.add_run(" ")
        if size:
            pad.font.size = Pt(size)
        p.add_run("原稿注释。").font.size = Pt(10.5)
        note.append(p._p)
        root.append(note)
    part = XmlPart(PackURI("/word/footnotes.xml"), CONTENT_TYPE.WML_FOOTNOTES, root, doc.part.package)
    doc.part.relate_to(part, RELATIONSHIP_TYPE.FOOTNOTES)
    buf = BytesIO()
    doc.save(buf)
    result = asyncio.run(recognize(buf.getvalue()))
    layout = _validated_custom_word_layout(json.loads(json.dumps(result["layout"])))
    assert "原稿" not in str(layout)
    raw = _render(layout, "# 法律意见书\n新稿[^1][^2]。\n\n[^1]: 甲\n[^2]: 乙")
    out = Document(BytesIO(raw))
    assert out.styles["Footnote Text"].font.size.pt == 9
    assert out.styles["Footnote Reference"].font.superscript
    with ZipFile(BytesIO(raw)) as z:
        notes = _xml(z, "word/footnotes.xml", required=True)
        assert len(notes[2:]) == 2
        for note, size, text in zip(notes[2:], (28, 18), ("甲", "乙")):
            marker, pad, content = note.find(W+"p").findall(W+"r")
            assert marker.find(W+"footnoteRef") is not None
            assert marker.find(W+"rPr/"+W+"rStyle").get(W+"val") == "FootnoteReference"
            assert pad.find(W+"t").text == " "
            assert pad.find(W+"rPr/"+W+"sz").get(W+"val") == str(size)
            assert content.find(W+"t").text == text
            assert content.find(W+"rPr/"+W+"sz").get(W+"val") == "21"


def test_fresh_native_notes_keep_measured_layout_and_separate_evidence():
    layout = _layout()
    profile = layout["sample"]["notes"]
    assert profile["paragraph"]["sz"] == 21
    assert profile["paragraph"]["line"] == 310
    assert profile["separator"]["firstLine"] == 560
    assert profile["reference"]["sz"] == 18 and profile["marker"]["sz"] == 16
    assert not any(s in str(layout) for s in ("原稿", "OldSource", "INCLUDETEXT"))
    answer = ("# 法律意见书\n正文**重点**[^1]，仍保留【依据1】。\n另段[^2]。\n\n"
              "[^1]: 本次脚注甲。\n[^2]: 本次脚注乙。")
    raw = _render(layout, answer, sources=[{"citation_index": 1, "title": "新证据"}])
    doc = Document(BytesIO(raw))
    assert [p.text for p in doc.paragraphs[:3]] == ["法律意见书", "正文重点，仍保留〔依据1〕。", "另段。"]
    assert any("新证据" in p.text for p in doc.paragraphs)
    assert any(r.bold and r.text == "重点" for r in doc.paragraphs[1].runs)
    assert doc._element.xpath(".//w:footnoteReference/@w:id") == ["1", "2"]
    assert doc._element.xpath(".//w:r[w:footnoteReference]/w:rPr/w:sz/@w:val") == ["18","18"]
    assert doc.styles["Footnote Text"].font.size.pt == 10.5
    assert doc.settings.element.xpath("w:footnotePr/w:footnote/@w:id") == ["-1", "0"]
    assert any(rel.reltype == RELATIONSHIP_TYPE.FOOTNOTES for rel in doc.part.rels.values())
    with ZipFile(BytesIO(raw)) as z:
        tree = _xml(z, "word/footnotes.xml", required=True)
        assert [n.get(W+"id") for n in tree] == ["-1", "0", "1", "2"]
        assert [n.text for n in tree.iter(W+"t")] == [" 本次脚注甲。", " 本次脚注乙。"]
        assert len(list(tree.iter(W+"footnoteRef"))) == 2
        assert tree[2].find(f"{W}p/{W}pPr/{W}spacing").get(W+"line") == "310"
        assert tree[2].find(f"{W}p/{W}r/{W}rPr/{W}sz").get(W+"val") == "16"
        assert not any(s.encode() in z.read("word/footnotes.xml") for s in ("原稿", "OldSource", "INCLUDETEXT"))
    plain = _render(layout, "# 法律意见书\n新正文，无脚注。")
    with ZipFile(BytesIO(plain)) as z:
        assert "word/footnotes.xml" not in z.namelist()


@pytest.mark.parametrize("answer", [
    "正文[^1]。",
    "正文。\n[^1]: 未引用",
    "正文[^1]。\n[^2]: 对应不上",
    "正文[^1][^1]。\n[^1]: 重复引用",
    "正文[^1]。\n[^1]: 甲\n[^1]: 乙",
    "正文[^1]。\n[^1]: 甲\n[^2]: 乙",
    "正文[^2]。\n[^2]: 跳号",
    "正文[^2]。\n另段[^1]。\n[^1]: 甲\n[^2]: 乙",
    "正文[^1]。\n[^1]: 甲\n    续行",
    "正文[^1]。\n[^1]: 甲\n\n    续段",
    "[链接][^1]\n[^1]: 链接地址",
    "正文[^1](示例)\n[^1]: 链接地址",
    "正文[链接](https://example.invalid/[^1])。\n[^1]: 地址内示例",
    "正文[附注[^1]](https://example.invalid/)。\n[^1]: 链接内示例",
    "~~~~\n~~~\n代码[^1]\n~~~~\n[^1]: 甲",
    "~~~\n~~~示例\n代码[^1]\n~~~\n[^1]: 甲",
    "段一[^\n1]。\n[^1]: 甲",
    "# 标题[^1]\n正文。\n[^1]: 甲",
    "目录[^1]\n[^1]: 甲",
    "| 文本[^1] | 数据 |\n|---|---|\n[^1]: 甲",
    "~~~\n代码[^1]\n~~~\n[^1]: 甲",
    "`示例[^1]`\n[^1]: 甲",
    "正文\\[^1]\n[^1]: 甲",
    "正文[^1]\n[^1]: 转引[^1]",
    "正文【依据1】[FILE:2]〔依据3〕。\n[^1]: 甲",
])
def test_unsupported_notations_are_left_verbatim(answer):
    assert split_notes(answer) == (answer, {})


def test_render_target_mismatch_cannot_partially_convert():
    doc = Document()
    p = doc.add_paragraph("首段[^1]。")
    q = doc.add_heading("标题[^2]", 1)
    notes = {"1": "新注甲", "2": "新注乙"}
    assert not apply_notes(doc, [(p, "body"), (q, "heading1")], {}, notes)
    assert p.text == "首段[^1]。" and q.text == "标题[^2]"
    assert not any(rel.reltype == RELATIONSHIP_TYPE.FOOTNOTES for rel in doc.part.rels.values())
    q.clear()
    q.add_run("次段[^")
    q.add_run("2]。")
    assert not apply_notes(doc, [(p, "body"), (q, "body")], {}, notes)
    assert q.text == "次段[^2]。"


def test_note_profile_rejects_text_and_markup():
    raw = {"paragraph":{"line":310, "text":"旧文字"}, "reference":{"sz":16, "instr":"旧指令"},
           "prefix":"旧文字", "separator":{"xml":"<xml/>"}, "old":"正文", "namedMarker":True,
           "count":2, "inline":{"1":{"leading":[["旧文字",{}]]}, "2":{"leading":[[" "*9,{}]]}}}
    assert validate_notes(raw) == {"paragraph":{"line":310}, "reference":{"sz":16}, "separator":{}}


def test_temporary_markers_do_not_change_reusable_inline_measurements():
    answer = "首段[^1][^2]尾[^3]。\n\n[^1]: 注甲\n[^2]: 注乙\n[^3]: 注丙"
    text, notes = split_notes(answer)
    assert notes == {"1":"注甲", "2":"注乙", "3":"注丙"}
    fmt = {"_inline":{"spans":[[2,0],[2,1]], "locales":[[4,"zh-CN"]]}}
    adjusted = include_note_spans(text, fmt)
    assert adjusted["_inline"]["spans"] == [[2,0],[14,1]]
    assert adjusted["_inline"]["locales"] == [[16,"zh-CN"]]
    assert fmt["_inline"]["spans"] == [[2,0],[2,1]]
    assert include_note_spans(text+"变长", fmt) == fmt
    assert include_note_spans("首段尾。[^1]", fmt)["_inline"]["spans"] == [[2,0],[6,1]]


def test_inline_note_formatting_needs_matching_count_and_length():
    result = asyncio.run(recognize(_source(mixed=True)))
    layout = _validated_custom_word_layout(result["layout"])
    assert "旧词" not in str(layout)
    for tail, count, expect in (("新词", 1, True), ("新内容", 1, False), ("新词", 2, False)):
        text = "甲" * len("原稿脚注禁止复用。") + tail
        extra_ref, extra_def = ("[^2]", "\n[^2]: 乙") if count == 2 else ("", "")
        raw = _render(layout, f"# 法律意见书\n正文[^1]{extra_ref}。\n\n[^1]: {text}{extra_def}")
        with ZipFile(BytesIO(raw)) as z:
            notes = _xml(z, "word/footnotes.xml", required=True)
            assert "".join(n.text or "" for n in notes[2].iter(W+"t")).strip() == text
            assert (notes[2].find(".//"+W+"u") is not None) == expect


def test_role_mismatch_falls_back_to_the_complete_answer():
    answer = "# 法律意见书\n一、事项[^1]\n正文。\n[^1]: 这条定义应保留。"
    assert split_notes(answer)[1]
    raw = _render(_layout(), answer)
    doc = Document(BytesIO(raw))
    assert [p.text for p in doc.paragraphs][-3:] == ["一、事项[^1]", "正文。", "[^1]: 这条定义应保留。"]
    with ZipFile(BytesIO(raw)) as z:
        assert "word/footnotes.xml" not in z.namelist()


def test_definition_shaped_last_table_row_preserves_all_cells():
    answer = "# 法律意见书\n正文[^1]。\n项目 | 数据\n---|---\n[^1]: 示例 | 资料"
    assert split_notes(answer) == (answer, {})
    raw = _render(_layout(), answer)
    doc = Document(BytesIO(raw))
    assert doc.paragraphs[-1].text == "正文[^1]。"
    assert [cell.text for cell in doc.tables[0].rows[-1].cells] == ["[^1]: 示例", "资料"]
    with ZipFile(BytesIO(raw)) as z:
        assert "word/footnotes.xml" not in z.namelist()

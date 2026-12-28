"""Anonymous TOC recognition and regeneration tests."""
from io import BytesIO
import json

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.shared import Pt, Twips
from docx.text.paragraph import Paragraph

from backend.word_sample import W, _apply
from backend.word_sample_toc import apply_toc, measure_toc, validated_toc


def field_part(p, value):
    if value in ("begin", "separate", "end"):
        item = OxmlElement("w:fldChar")
        item.set(W+"fldCharType", value)
    else:
        item = OxmlElement("w:instrText")
        item.text = value
    p.add_run()._r.append(item)


def measure_doc(doc):
    def measure(element):
        p = Paragraph(element, doc._body)
        fmt = {}
        _apply(fmt, element.pPr, {}, paragraph=True)
        for r in p.runs:
            if r.text:
                _apply(fmt, r._r.rPr, {}, paragraph=False)
                break
        return p.text, fmt, p.style.name, None, None

    return measure_toc(doc._element.body, measure, [])


def test_multiline_toc_uses_indents_and_excludes_nested_page_fields():
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("目  录")
    for i in range(3):
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Twips(i*240)
        p.paragraph_format.tab_stops.add_tab_stop(Twips(8030), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        if not i:
            for part in ("begin", " TO", 'C \\o "1-3" \\h ', "separate"):
                field_part(p, part)
        p.add_run("旧标题\t").font.size = Pt(13-i)
        for part in ("begin", " PAGEREF _TocOld ", "separate"):
            field_part(p, part)
        p.add_run("187")
        field_part(p, "end")
    field_part(p, "end")
    doc.add_page_break()
    doc.add_paragraph("正文")
    toc, ignored = measure_doc(doc)
    assert toc["title"] == "目  录"
    assert toc["afterTitle"] and toc["breakAfter"]
    assert toc["levels"] == 3
    assert [toc["entries"][str(k)]["sz"] for k in (1, 2, 3)] == [26, 24, 22]
    assert toc["entries"]["2"]["tabs"] == [{"val":"right", "pos":8030, "leader":"dot"}]
    assert [p.text for p in doc.paragraphs if p._p not in ignored] == ["法律意见书", "正文"]
    assert all(item not in json.dumps(toc, ensure_ascii=False) for item in ("旧标题", "187", "_TocOld"))


def test_sdt_gallery_and_localized_styles_without_field():
    doc = Document()
    sdt = OxmlElement("w:sdt")
    gallery = OxmlElement("w:docPartGallery")
    gallery.set(W+"val", "Table of Contents")
    sdt.append(gallery)
    content = OxmlElement("w:sdtContent")
    sdt.append(content)
    doc._element.body.insert(0, sdt)
    content.append(doc.add_paragraph("目录", "TOC Heading")._p)
    for name in ("TOC 1", "目录 2"):
        style = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.style_id = "style"+name[-1]
        content.append(doc.add_paragraph("旧标题", style)._p)
    doc.add_paragraph("正文")
    toc, ignored = measure_doc(doc)
    assert not toc["afterTitle"]
    assert toc["levels"] == 2 and set(toc["entries"]) == {"1", "2"}
    assert ignored == {sdt}
    assert "旧标题" not in json.dumps(toc, ensure_ascii=False)


def test_new_bookmarks_native_toc_and_pageref_are_bound_to_the_new_document():
    doc = Document()
    title = doc.add_paragraph("法律意见书")
    existing = OxmlElement("w:bookmarkStart")
    existing.set(W+"id", "1")
    existing.set(W+"name", "_TocStella2")
    title._p.append(existing)
    h1 = doc.add_heading("首节", 1)
    h2 = doc.add_heading("第二层标题", 2)
    h3 = doc.add_heading("仅在正文", 3)
    layout = {"body_font":"宋体", "body_size":12, "sample":{"toc":{
        "title":"目录", "levels":2, "afterTitle":True, "breakAfter":True,
        "entries":{"2":{"sz":23, "left":450, "color":"123456"}},
    }}}
    rows = [(h1, 1), (h2, 2), (h3, 3)]
    first, last = apply_toc(doc, layout, rows, h1._p, {h1._p:"一、"})
    assert first.text == "目录" and last.text.strip() == h2.text
    assert apply_toc(doc, layout, rows, h1._p) is None
    buf = BytesIO()
    doc.save(buf)
    output = Document(buf)
    title, toc, p1, p2, separator, one, two, three = output.paragraphs
    assert separator._p.xpath(".//w:br/@w:type") == ["page"]
    assert p1.text.strip() == "一、首节" and p2.text.strip() == two.text
    assert p2.style.name == "TOC 2"
    assert p2.style.font.size.pt == 11.5
    assert p2.style.paragraph_format.left_indent.twips == 450
    assert not three._p.xpath(".//w:bookmarkStart")
    assert output.settings.element.find(W+"updateFields").get(W+"val") == "true"
    choices = list(output._element.iter("{http://schemas.openxmlformats.org/markup-compatibility/2006}Choice"))
    assert len(choices) == 2
    assert all(c.nsmap[c.get("Requires")] == "http://schemas.microsoft.com/office/word/2012/wordml" for c in choices)
    assert choices[0].find(".//"+W+"instrText").text.strip().startswith('TOC \\o "1-2"')
    assert choices[1].find(".//"+W+"fldChar").get(W+"fldCharType") == "end"
    for row, heading in ((p1, one), (p2, two)):
        target = heading._p.find(W+"bookmarkStart")
        assert target.get(W+"id") != "1" and target.get(W+"name") != "_TocStella2"
        assert row._p.find(W+"hyperlink").get(W+"anchor") == target.get(W+"name")
        assert row._p.find(W+"r/"+W+"instrText").text.strip() == "PAGEREF "+target.get(W+"name")+" \\h"
        assert heading._p.find(W+"bookmarkEnd").get(W+"id") == target.get(W+"id")


def test_no_synthetic_entries_and_no_unsanitized_field_switches():
    doc = Document()
    p = doc.add_paragraph("目录")
    doc.add_paragraph("正文中提到目录不应生成 Word 目录。")
    assert measure_doc(doc) == ({}, set())
    raw = {"levels": 3, "title": "旧单位", "entries":{"4":{"sz":20, "xml":"<PRIVATE/>"}},
           "instruction":"INCLUDETEXT old.docx", "breakAfter":"false"}
    safe = validated_toc(raw)
    assert safe["entries"] == {"4":{"sz":20}}
    assert "title" not in safe and "instruction" not in safe and not safe["breakAfter"]
    assert validated_toc({"levels":True}) == validated_toc({"levels":10}) == {}
    assert apply_toc(doc, {"sample":{"toc":safe}}, [], p._p) is None
    assert doc.settings.element.find(W+"updateFields") is None


def test_unclosed_toc_does_not_swallow_body_and_no_global_refresh_for_existing_draft():
    doc = Document()
    toc = doc.add_paragraph()
    field_part(toc, "begin")
    field_part(toc, 'TOC \\o "1-2" \\n')
    field_part(toc, "separate")
    doc.add_paragraph("本案正文。")
    fmt, skipped = measure_doc(doc)
    assert fmt["noPages"] and skipped == {toc._p}
    draft = Document()
    h = draft.add_heading("新标题", 1)
    apply_toc(draft, {"sample":{"toc":fmt}, "body_font":"宋体", "body_size":12}, [(h, 1)], h._p, refresh=False)
    assert draft.settings.element.find(W+"updateFields") is None
    assert "PAGEREF" not in draft._element.xml
    assert draft.paragraphs[0].text == h.text


def test_uncached_field_uses_native_toc_styles_through_save_and_render():
    import asyncio
    from backend.ask_export_rendering import render_docx
    from backend.word_layout_routes import _validated_custom_word_layout
    from backend.word_sample import recognize

    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("目    录")
    base = doc.styles.add_style("旧案样式名", WD_STYLE_TYPE.PARAGRAPH)
    base.font.size = Pt(11.5)
    for level in range(1, 4):
        style = doc.styles.add_style(f"TOC {level}", WD_STYLE_TYPE.PARAGRAPH)
        style.style_id = f"contentsLocal{level}"
        style.base_style = base
        style.paragraph_format.left_indent = Twips(level*100)
    p = doc.add_paragraph()
    field = OxmlElement("w:fldSimple")
    field.set(W+"instr", 'TOC \\o "1-3" \\h \\b oldReference')
    p._p.append(field)
    doc.add_page_break()
    for level in range(1, 4):
        doc.add_heading(f"旧案标题{level}", level)
    doc.add_paragraph("旧案正文。")
    buf = BytesIO()
    doc.save(buf)
    result = asyncio.run(recognize(buf.getvalue()))
    assert result["paragraphs"] == 5
    layout = _validated_custom_word_layout(json.loads(json.dumps(result["layout"])))
    assert layout["sample"]["toc"]["entries"]["3"]["sz"] == 23
    text = "# 法律意见书\n[TOC]\n## 首层\n### 次层\n#### 综合分析\n正文。"
    out = Document(BytesIO(render_docx({"answer_only":True, "answer":text}, "test", resolve_layout=lambda _:layout)))
    assert [p.text.strip() for p in out.paragraphs[:5]] == ["法律意见书", "目    录", "首层", "次层", "综合分析"]
    assert out.paragraphs[4].paragraph_format.left_indent.twips == 300
    assert out.paragraphs[5]._p.xpath(".//w:br/@w:type") == ["page"]
    assert not out.paragraphs[6].paragraph_format.page_break_before
    assert not any(word in out._element.xml + str(layout) for word in ("旧案", "oldReference", "[TOC]"))


def test_toc_follows_cover_even_when_its_paragraph_count_changes():
    import asyncio
    from backend.ask_export_rendering import render_docx
    from backend.word_layout_routes import _validated_custom_word_layout
    from backend.word_sample import recognize

    doc = Document()
    doc.add_paragraph("案例检索报告")
    for n in range(6):
        doc.add_paragraph(f"旧案封面内容{n}")
    doc.add_page_break()
    doc.add_paragraph("目录")
    field = OxmlElement("w:fldSimple")
    field.set(W+"instr", 'TOC \\o "1-3"')
    doc.add_paragraph()._p.append(field)
    doc.add_page_break()
    doc.add_heading("旧案标题", 1)
    doc.add_paragraph("旧案正文。")
    buf = BytesIO()
    doc.save(buf)
    layout = _validated_custom_word_layout(json.loads(json.dumps(asyncio.run(recognize(buf.getvalue()))["layout"])))
    assert "旧案" not in str(layout)
    for count in (6, 3, 8, 0):
        cover = [f"本次封面内容{i}" for i in range(count)]
        text = "\n".join(["# 案例检索报告", *cover, "## 争议问题", "正文。"])
        output = Document(BytesIO(render_docx({"answer_only":True, "answer":text}, "test", resolve_layout=lambda _:layout)))
        paragraphs = [p.text.strip() for p in output.paragraphs if p.text.strip()]
        assert paragraphs == ["案例检索报告", *cover, "目录", "争议问题", "争议问题", "正文。"]
        assert output.settings.element.find(W+"updateFields").get(W+"val") == "true"
        assert len(output._element.xpath(".//w:br[@w:type='page']")) == 2


def test_toc_anchor_checks_cover_and_lead_and_falls_back_on_mismatch():
    from backend.word_sample_toc import capture_anchor, toc_anchor

    def positions(*roles):
        return [("untrusted text", role) for role in roles]

    toc = {"levels":3, "afterTitle":True}
    capture_anchor(toc, positions("title", "body", "body", "table", "toc", "body", "heading1"))
    safe = validated_toc(toc)
    assert "untrusted" not in str(safe)
    assert toc_anchor(safe, positions("title", "body", "table", "body", "heading1")) == 3
    assert toc_anchor(safe, positions("body", "body", "table", "body", "heading1")) == 3
    assert toc_anchor(safe, positions("title", "body", "heading1", "body", "table", "body", "heading1")) == 1
    assert toc_anchor(safe, positions("body", "heading1")) == 0
    assert toc_anchor({"afterTitle": True}, positions("title", "body", "heading1")) == 1
    assert toc_anchor({}, positions("title", "heading1")) == 0
    for invalid in (["<xml/>"], ["body"]*100, [None], "body", []):
        toc["anchor"] = {"cover":invalid, "lead":["heading1"]}
        assert "anchor" not in validated_toc(toc)


def _regenerate(doc, answer):
    import asyncio
    from backend.ask_export_rendering import render_docx
    from backend.word_layout_routes import _validated_custom_word_layout
    from backend.word_sample import recognize

    buf = BytesIO()
    doc.save(buf)
    raw = asyncio.run(recognize(buf.getvalue()))["layout"]
    layout = _validated_custom_word_layout(json.loads(json.dumps(raw)))
    output = render_docx({"answer_only":True, "answer":answer}, "custom", resolve_layout=lambda _:layout)
    return layout, Document(BytesIO(output))


def test_contents_style_size_and_independent_tab_and_page_fonts():
    doc = Document()
    doc.styles["Normal"].font.size = Pt(14)
    doc.add_paragraph("法律意见书")
    doc.add_paragraph().paragraph_format.line_spacing = Pt(16)
    doc.add_page_break().paragraph_format.line_spacing = Pt(19)
    doc.add_paragraph("目录").alignment = 1
    style = doc.styles.add_style("TOC 1", WD_STYLE_TYPE.PARAGRAPH)
    style.font.size = Pt(11)
    p = doc.add_paragraph(style=style)
    p._p.get_or_add_pPr().get_or_add_ind().set(W+"firstLineChars", "200")
    for part in ("begin", 'TOC \\o "1-1" \\b OldBookmark', "separate"):
        field_part(p, part)
    r = p.add_run("原范本旧条目")
    r.font.name, r.font.size = "Arial", Pt(12)
    r = p.add_run("\t")
    r.font.name, r.font.size = "Times New Roman", Pt(10)
    for part in ("begin", "PAGEREF OldBookmark", "separate"):
        field_part(p, part)
    r = p.add_run("796")
    r.font.name, r.font.size = "Cambria", Pt(9)
    field_part(p, "end")
    field_part(p, "end")
    doc.add_page_break().paragraph_format.line_spacing = Pt(20)
    h = doc.add_heading("原范本旧条目", 1)
    h._p.get_or_add_pPr().get_or_add_ind().set(W+"firstLineChars", "200")
    doc.add_paragraph("旧正文。")
    layout, out = _regenerate(doc, "# 法律意见书\n## 本次标题\n正文。")
    title, blank, page, contents, entry, sep, heading, body = out.paragraphs
    assert blank.paragraph_format.line_spacing.pt == 16
    assert page.paragraph_format.line_spacing.pt == 19
    assert page._p.xpath(".//w:br/@w:type") == ["page"]
    assert sep.paragraph_format.line_spacing.pt == 20
    assert contents.style.base_style.name == "Normal"
    assert entry.style.font.size.pt == 11
    assert entry._p.xpath("w:hyperlink/w:r/w:rPr/w:sz/@w:val") == ["24"]
    assert entry._p.xpath("w:r[w:tab]/w:rPr/w:rFonts/@w:ascii") == ["Times New Roman"]
    assert entry._p.xpath("w:r[w:instrText]/w:rPr/w:rFonts/@w:ascii") == ["Cambria"]
    assert entry.text.strip() == heading.text == "本次标题"
    assert not any(t in str(layout) + out._element.xml for t in ("OldBookmark", "原范本", ">796<"))
    toc = layout["sample"]["toc"]
    toc["suffixes"]["1"]["page"].update(xml="unsafe", instr="unsafe", tabs=[{"val":"right","pos":8900}])
    assert "unsafe" not in str(validated_toc(toc))
    assert "tabs" not in validated_toc(toc)["suffixes"]["1"]["page"]


def test_toc_end_in_its_own_section_paragraph_keeps_one_separator():
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_page_break()
    doc.add_paragraph("目录")
    p = doc.add_paragraph()
    for part in ("begin", 'TOC \\o "1-1"', "separate"):
        field_part(p, part)
    p.add_run("原目录行\t304")
    doc.add_section()
    end = doc.paragraphs[-1]
    field_part(end, "end")
    end.paragraph_format.line_spacing = Pt(22)
    doc.add_heading("原目录行", 1)
    doc.add_paragraph("正文。")
    layout, out = _regenerate(doc, "# 法律意见书\n## 甲\n## 乙\n正文。")
    assert layout["sample"]["toc"]["endSection"]
    assert len(out.sections) == 2
    assert [p.text.strip() for p in out.paragraphs] == [
        "法律意见书", "", "目录", "甲", "乙", "", "甲", "乙", "正文。"]
    mark = out.paragraphs[5]
    assert mark.paragraph_format.line_spacing.pt == 22
    assert mark._p.xpath("w:pPr/w:sectPr")
    assert mark._p.xpath(".//w:fldChar/@w:fldCharType") == ["end"]
    assert mark._p.xpath(".//w:rPr/w:vanish")
    assert not mark._p.xpath(".//w:instrText|.//w:t")
    assert not validated_toc({"levels":1,"endSection":True}).get("endSection")


def test_empty_toc_styled_paragraph_after_field_is_a_gap():
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("目录")
    style = doc.styles.add_style("TOC 1", WD_STYLE_TYPE.PARAGRAPH)
    p = doc.add_paragraph(style=style)
    for part in ("begin", 'TOC \\o "1-1"', "separate"):
        field_part(p, part)
    p.add_run("原目录行\t830")
    end = doc.add_paragraph(style=style)
    field_part(end, "end")
    end.paragraph_format.line_spacing = Pt(17)
    doc.add_paragraph(style=style).paragraph_format.line_spacing = Pt(18)
    doc.add_page_break().paragraph_format.line_spacing = Pt(19)
    doc.add_heading("原目录行", 1)
    doc.add_paragraph("正文。")
    layout, out = _regenerate(doc, "# 法律意见书\n## 本次标题\n正文。")
    assert not layout["sample"]["toc"].get("endSection")
    assert [p.text.strip() for p in out.paragraphs] == [
        "法律意见书", "目录", "本次标题", "", "", "", "本次标题", "正文。"]
    assert [p.paragraph_format.line_spacing.pt for p in out.paragraphs[3:6]] == [17,18,19]
    assert out.paragraphs[5]._p.xpath(".//w:br/@w:type") == ["page"]


def test_unlinked_styled_gallery_or_manual_toc_is_not_duplicated():
    layout = {"body_font":"宋体", "body_size":12, "sample":{"toc":{"title":"目录","levels":2}}}
    for variant in ("gallery", "style", "manual"):
        doc = Document()
        doc.add_paragraph("申请书")
        doc.add_paragraph("目录")
        if variant == "gallery":
            sdt = OxmlElement("w:sdt")
            gallery = OxmlElement("w:docPartGallery")
            gallery.set(W+"val", "Table of Contents")
            sdt.append(gallery)
            content = OxmlElement("w:sdtContent")
            content.append(doc.add_paragraph("同名章节")._p)
            sdt.append(content)
            doc._element.body.insert(2, sdt)
        elif variant == "style":
            style = doc.styles.add_style("目录 1", WD_STYLE_TYPE.PARAGRAPH)
            style.style_id = "Localized"
            doc.add_paragraph("同名章节", style=style)
        else:
            doc.add_paragraph("同名章节…… 5")
        h = doc.add_heading("同名章节", 1)
        before = doc._element.xml
        assert apply_toc(doc, layout, [(h, 1)], h._p, refresh=False) is None
        assert doc._element.xml == before


def test_distinct_repeated_headings_get_unique_case_insensitive_bookmarks():
    doc = Document()
    cover = doc.add_paragraph("申请书")
    for bid, name in (("01", "Reserved"), ("10", "_tocstella2")):
        mark = OxmlElement("w:bookmarkStart")
        mark.set(W+"id", bid)
        mark.set(W+"name", name)
        cover._p.append(mark)
        end = OxmlElement("w:bookmarkEnd")
        end.set(W+"id", bid)
        cover._p.append(end)
    a, b = (doc.add_heading("同名标题", 1) for _ in range(2))
    layout = {"body_font":"宋体", "body_size":12, "sample":{"toc":{"levels":1}}}
    apply_toc(doc, layout, [(a, 1), (a, 1), (b, 1)], a._p)
    links = doc._element.xpath(".//w:hyperlink/@w:anchor")
    assert len(links) == 2
    assert len(set(x.casefold() for x in [*links, "_tocstella2"])) == 3
    for link, heading in zip(links, (a,b)):
        assert heading._p.xpath("w:bookmarkStart/@w:name") == [link]
        assert int(heading._p.xpath("w:bookmarkStart/@w:id")[0]) not in (1,10)


def test_table_cells_mentioning_contents_do_not_suppress_the_live_index():
    doc = Document()
    table = doc.add_table(1,2)
    table.cell(0,0).text = "目录"
    table.cell(0,1).text = "摘要…… 1"
    heading = doc.add_heading("新章", 1)
    layout = {"body_font":"宋体", "body_size":12, "sample":{"toc":{"levels":1}}}
    assert apply_toc(doc, layout, [(heading,1)], heading._p)
    assert doc.paragraphs[0].text.strip() == "新章"


def test_toc_partial_page_suppression_keeps_all_links_and_new_levels():
    doc = Document()
    p = doc.add_paragraph()
    for part in ("begin", r'TOC \o "2-4" \n "3-4" \b OldRange', "separate", "end"):
        field_part(p, part)
    toc, skipped = measure_doc(doc)
    assert skipped == {p._p}
    assert toc["noPageRange"] == [3,4] and not toc["noPages"]
    assert "OldRange" not in str(toc)
    draft = Document()
    headings = [(draft.add_heading(f"层级{level}", level), level) for level in range(1,6)]
    layout = {"body_font":"宋体", "body_size":12, "sample":{"toc":toc}}
    apply_toc(draft, layout, headings, headings[0][0]._p)
    assert [p.text for p in draft.paragraphs[:3]] == ["层级2\t", "层级3", "层级4"]
    assert len(draft._element.xpath(".//w:hyperlink")) == 3
    codes = [x.text for x in draft._element.iter(W+"instrText")]
    assert len(codes) == 2 and "PAGEREF" in codes[1]
    assert r'\n "3-4"' in codes[0] and "OldRange" not in codes[0]
    for value in ([True,3],[2,10],[3,1],"3-4",{"1":2}):
        assert "noPageRange" not in validated_toc(dict(toc, noPageRange=value))

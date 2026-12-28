"""Same template, different text. Locations are based on structure, not old paragraphs."""
import asyncio
from io import BytesIO
import json
from zipfile import ZipFile

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.shared import Cm, Pt, Twips
from lxml.etree import SubElement

from backend import pleading_files as pleading, word_sample
from backend.ask_export_rendering import render_docx
from backend.word_layout_routes import _validated_custom_word_layout

W = word_sample.W


def contents(doc):
    doc.add_paragraph("目 录")
    p = doc.add_paragraph()
    field = SubElement(p._p,W+"fldSimple",{W+"instr":' TOC \\o "1-4" '})
    SubElement(SubElement(field,W+"r"),W+"t").text = "旧案绝密目录"


def package(doc):
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def render(layout, answer):
    raw = render_docx({"answer_only":True,"answer":answer},"custom",resolve_layout=lambda _:layout)
    with ZipFile(BytesIO(raw)) as archive:
        assert all("旧案".encode() not in archive.read(n) for n in archive.namelist())
    return Document(BytesIO(raw))


def learn(doc):
    report = asyncio.run(word_sample.recognize(package(doc)))
    assert "旧案" not in json.dumps(report,ensure_ascii=False)
    return _validated_custom_word_layout(json.loads(json.dumps(report["layout"])))


def test_nine_levels_dont_collapse_into_legal_roles_or_the_toc():
    doc = Document()
    doc.add_heading("法律意见书",0)
    contents(doc)
    headings = ["争议情况","法律依据","关于追偿","计算方法","问题分析","细节","子细节","说明","附注"]
    for i,name in enumerate(headings,1):
        p = doc.add_heading(name,i)
        if i==4:
            style = doc.styles.add_style("旧案自定义标题",WD_STYLE_TYPE.PARAGRAPH)
            style.base_style = p.style
            style.paragraph_format.left_indent = Twips(525)
            p.style = style
            p.runs[0].underline = True
        p.runs[0].font.size = Pt(20-i)
        doc.add_paragraph("旧案文字。")
    layout = learn(doc)
    assert all(layout["sample"][f"heading{i}"]["sz"] == 40-i*2 for i in range(1,10))
    text = "# 法律意见书\n[TOC]\n" + "\n".join(
        "#"*(i+1)+" "+name+"\n不同的正文。" for i,name in enumerate(headings,1))
    out = render(layout,text)
    first = out.paragraphs[0]
    assert first.alignment==0
    assert len(out._element.xpath(".//w:bookmarkStart"))==4
    result = [p for p in out.paragraphs if p.style.name.startswith("Heading ")]
    assert [p.text for p in result]==headings
    for i,p in enumerate(result,1):
        assert p.style.name==f"Heading {i}"
        assert p.style.font.size.pt==20-i
        assert p._p.xpath("w:pPr/w:outlineLvl/@w:val")==[str(i-1)]
        assert p.runs[0].font.size.pt==20-i
    assert result[3].paragraph_format.left_indent.twips==525 and result[3].runs[0].underline
    assert out.paragraphs[-1].text=="不同的正文。"


def test_first_landscape_columns_do_not_leak_into_portrait_section():
    doc = Document()
    sec = doc.sections[0]
    sec.orientation=WD_ORIENT.LANDSCAPE
    sec.page_width,sec.page_height=Cm(29.7),Cm(21)
    sec.header.paragraphs[0].text="旧案抬头"
    sec._sectPr.find(W+"cols").set(W+"num","2")
    vertical = OxmlElement("w:vAlign")
    vertical.set(W+"val","center")
    sec._sectPr.insert_element_before(vertical,"w:docGrid")
    doc.add_paragraph("法律意见书")
    doc.add_heading("旧案简述",1)
    doc.add_paragraph("旧案。")
    sec = doc.add_section()
    sec.orientation=WD_ORIENT.PORTRAIT
    sec.page_width,sec.page_height=Cm(21),Cm(29.7)
    sec.left_margin=Twips(1900)
    sec._sectPr.remove(sec._sectPr.find(W+"vAlign"))
    sec._sectPr.find(W+"cols").attrib.pop(W+"num")
    sec.header.is_linked_to_previous=False
    sec.footer.is_linked_to_previous=False
    SubElement(sec.footer.paragraphs[0]._p,W+"fldSimple",{W+"instr":" PAGE "})
    doc.add_heading("旧案评估",1)
    doc.add_paragraph("旧案内容。")
    layout = learn(doc)
    layout["header_text"]="本次抬头"
    layout=_validated_custom_word_layout(layout)
    out = render(layout,"# 法律意见书\n## 项目情况\n扩展正文。\n多个新增段落。\n## 结果分析\n说明。")
    a,b=out.sections
    assert a.orientation==WD_ORIENT.LANDSCAPE and b.orientation==WD_ORIENT.PORTRAIT
    assert a._sectPr.xpath("w:cols/@w:num")==["2"] and not b._sectPr.xpath("w:cols/@w:num")
    assert a._sectPr.xpath("w:vAlign/@w:val")==["center"] and not b._sectPr.xpath("w:vAlign")
    assert b.left_margin.twips==1900 and b.page_height > b.page_width
    assert a.header.paragraphs[0].text=="本次抬头" and b.header.paragraphs[0].text==""
    assert b.footer._element.xpath(".//w:instrText/text()")==[" PAGE "]
    assert out.paragraphs[4]._p.xpath("w:pPr/w:sectPr")
    assert out.paragraphs[5].text=="结果分析"
    assert len(render(layout,"# 法律意见书\n## 项目情况\n无附页。").sections)==1


def test_preserves_directory_words_outside_a_leading_marker():
    doc = Document()
    doc.add_paragraph("法律意见书")
    contents(doc)
    doc.add_heading("旧案标题",1)
    doc.add_paragraph("旧案正文。")
    layout = learn(doc)
    out = render(layout,"# 法律意见书\n## 目录\n本段涉及目录。\n附件：\n目录\n附件清单。")
    assert [p.text for p in out.paragraphs].count("目录")==2
    out = render(layout,"# 法律意见书\n[TOC]\n## 最新结论\n本段涉及目录。\n附件：\n目录\n附件清单。")
    assert [p.text for p in out.paragraphs][-3:]==["附件：","目录","附件清单。"]
    assert "[TOC]" not in out._element.xml


def test_empty_sections_at_both_ends_and_adjacent_boundaries_keep_own_geometry():
    doc = Document()
    doc.sections[0].left_margin = Twips(1000)
    doc.add_section().left_margin = Twips(1100)
    doc.add_paragraph("法律意见书")
    doc.add_section().left_margin = Twips(1200)
    doc.add_section().left_margin = Twips(1300)
    doc.add_paragraph("旧案正文。")
    doc.add_section().left_margin = Twips(1400)
    doc.add_paragraph().paragraph_format.line_spacing = Pt(17)
    out = render(learn(doc), "# 法律意见书\n新正文。\n新增一段。")
    assert [s.left_margin.twips for s in out.sections] == [1000, 1100, 1200, 1300, 1400]
    assert [i for i, p in enumerate(out.paragraphs) if p._p.xpath("w:pPr/w:sectPr")] == [0, 2, 3, 6]
    assert out.paragraphs[-1].paragraph_format.line_spacing.pt == 17


def test_missing_middle_section_keeps_link_target_without_carrying_its_page_restart():
    doc = Document()
    first = doc.sections[0]
    SubElement(first.footer.paragraphs[0]._p, W+"fldSimple", {W+"instr": "PAGE"})
    doc.add_paragraph("法律意见书")
    middle = doc.add_section()
    middle.footer.is_linked_to_previous = False
    middle.header.is_linked_to_previous = False
    middle.header.paragraphs[0].text = "旧案抬头"
    SubElement(middle._sectPr, W+"pgNumType", {W+"start": "8"})
    doc.add_heading("旧案分项", 2)
    last = doc.add_section()
    last._sectPr.remove(last._sectPr.find(W+"pgNumType"))
    doc.add_heading("旧案结论", 1)
    doc.add_paragraph("旧案正文。")
    layout = learn(doc)
    layout["header_text"] = "新稿抬头"
    out = render(layout, "# 法律意见书\n## 新稿结论\n本次正文。")
    first, last = out.sections
    assert first.footer._element.xpath(".//w:instrText/text()") == [" PAGE "]
    assert not last.footer.is_linked_to_previous
    assert not last.footer._element.xpath(".//w:instrText")
    assert last.header.paragraphs[0].text == "新稿抬头"
    assert not last._sectPr.xpath("w:pgNumType")
    full = render(layout, "# 法律意见书\n### 新稿分项\n## 新稿结论\n本次正文。")
    assert full.sections[1]._sectPr.xpath("w:pgNumType/@w:start") == ["8"]
    assert full.sections[2].footer.is_linked_to_previous
    assert not full.sections[2]._sectPr.xpath("w:pgNumType")


def test_section_number_formats_survive_shared_footer_and_reflow():
    doc = Document()
    first = doc.sections[0]
    SubElement(first.footer.paragraphs[0]._p, W+"fldSimple", {W+"instr": " PAGE "})
    SubElement(first._sectPr, W+"pgNumType", {W+"fmt": "decimalFullWidth"})
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("旧案正文。")
    second = doc.add_section()
    second._sectPr.find(W+"pgNumType").attrib.update({
        W+"fmt": "decimalFullWidth2", W+"start": "1", W+"chapStyle": "1", W+"chapSep": "hyphen"})
    doc.add_heading("旧案分析", 1)
    doc.add_paragraph("旧案说明。")
    out = render(learn(doc), "# 法律意见书\n当前正文。\n多一段。\n## 最新分析\n当前说明。")
    first, second = out.sections
    assert first._sectPr.find(W+"pgNumType").attrib == {W+"fmt": "decimalFullWidth"}
    assert first.footer._element.xpath(".//w:instrText/text()") == [" PAGE "]
    assert second.footer.is_linked_to_previous
    assert second._sectPr.find(W+"pgNumType").attrib == {
        W+"fmt": "decimalFullWidth2", W+"start": "1", W+"chapStyle": "1", W+"chapSep": "hyphen"}


def test_pleading_profile_and_existing_native_header_remain_aligned(tmp_path):
    doc = Document()
    doc.add_paragraph("民事答辩状")
    contents(doc)
    doc.add_paragraph("案号：旧案编号").runs[0].font.size=Pt(13)
    doc.add_heading("旧案三级标题",3).runs[0].font.size=Pt(16)
    doc.add_paragraph("旧案正文。").runs[0].font.size=Pt(11)
    original=package(doc)
    layout,_=pleading.style_profile(original)
    assert layout["sample"]["caseNumber"]["sz"]==26
    fresh=Document()
    fresh.add_paragraph("民事答辩状")
    fresh.add_paragraph("案号：本案编号")
    fresh.add_heading("保留本案标题",3)
    fresh.add_paragraph("新正文。")
    fresh.sections[0].header.paragraphs[0].text="本案专用抬头"
    path=tmp_path/"draft.docx"
    fresh.save(path)
    issues=[]
    pleading.apply_layout(path,original,layout,"民事答辩状",issues)
    assert not issues
    result=Document(path)
    assert result.sections[0].header.paragraphs[0].text=="本案专用抬头"
    assert result.paragraphs[-2].runs[0].font.size.pt==16
    assert result.paragraphs[-1].runs[0].font.size.pt==11
    assert len(result._element.xpath(".//w:bookmarkStart"))==1
    assert not result.settings.element.xpath("w:updateFields")


def test_pleading_from_text_keeps_citation_only_in_original_heading(tmp_path):
    doc=Document()
    doc.add_paragraph("民事答辩状")
    contents(doc)
    doc.add_paragraph("案号：旧案编号").runs[0].font.size=Pt(13)
    doc.add_heading("旧案标题",3).runs[0].font.size=Pt(15)
    doc.add_paragraph("旧案正文。").runs[0].font.size=Pt(11)
    original=package(doc)
    layout,_=pleading.style_profile(original)
    path=tmp_path/"new.docx"
    issues=[]
    pleading.from_text("[TOC]\n案号：本案编号\n#### 新的标题[[E1]]\n本案正文。","民事答辩状",path,layout)
    pleading.apply_layout(path,original,layout,"民事答辩状",issues,from_text=True)
    anchors=pleading.references(path,[{"id":"E1"}],issues)
    out=Document(path)
    assert not issues and len(anchors)==1
    assert "[TOC]" not in out._element.xml and "[[E1]]" not in out._element.xml
    assert out._element.xpath(".//w:hyperlink/w:r/w:t/text()")==["新的标题"]
    assert out.paragraphs[-3].runs[0].font.size.pt==13
    assert out.paragraphs[-2].runs[0].font.size.pt==15
    assert out.paragraphs[-2].text=="新的标题我方证据1"

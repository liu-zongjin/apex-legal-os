"""Anonymous versions of layout patterns found during the document audit."""
from copy import deepcopy

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Pt, Twips
from docx.enum.section import WD_SECTION

from backend.word_sample import W, validated
from tests.test_word_sample_gaps import _layout, _render


def test_alternating_body_variants_and_editor_override():
    doc=Document()
    doc.add_paragraph("仲裁申请书")
    doc.add_paragraph("示例说明。").paragraph_format.left_indent=Pt(24)
    doc.add_paragraph("第一段。").runs[0].font.size=Pt(14)
    doc.add_heading("一、事项",1)
    doc.add_paragraph("示例结论。").paragraph_format.left_indent=Pt(36)
    layout=_layout(doc)
    text="# 仲裁申请书\n一段新说明。\n新内容。\n## 二、说明\n新的结论。"
    out=_render(layout,text)
    assert out.paragraphs[1].paragraph_format.left_indent.pt==24
    assert out.paragraphs[2].runs[0].font.size.pt==14
    assert out.paragraphs[4].paragraph_format.left_indent.pt==36
    longer=_render(layout,text.replace("新内容。","新内容。\n新增一段。"))
    assert longer.paragraphs[-1].paragraph_format.left_indent.pt==36
    layout["sample"]["body"]["sz"]=41
    assert _render(layout,text).paragraphs[2].runs[0].font.size.pt==20.5


def test_opening_heading_containing_document_kind_keeps_its_level():
    doc=Document()
    doc.add_heading("示例质证意见",2).runs[0].font.size=Pt(16)
    doc.add_paragraph("说明。")
    layout=_layout(doc)
    assert "title" not in layout["sample"]
    layout["document_type"]="质证意见"
    heading=_render(layout,"### 其他质证意见\n新内容。").paragraphs[0]
    assert heading.style.name=="Heading 2"
    assert heading.runs[0].font.size.pt==16


def test_inline_label_tracks_new_colon_and_never_imports_sample_text():
    doc=Document()
    doc.add_paragraph("法律意见书")
    p=doc.add_paragraph()
    p.add_run("旧文标签：").bold=True
    p.add_run("应当完全删除的旧样本内容。").bold=False
    doc.add_paragraph("正文。")
    layout=_layout(doc)
    assert "旧文" not in str(layout) and "旧样本" not in str(layout)
    changed=_render(layout,"# 法律意见书\n事项：新的内容。\n新的说明。")
    assert [(r.text,r.bold) for r in changed.paragraphs[1].runs]==[("事项：",True),("新的内容。",False)]
    simple=_render(layout,"# 法律意见书\n不带标签的新段落。\n新正文。")
    assert len(simple.paragraphs[1].runs)==1
    assert not simple.paragraphs[1].runs[0].bold


def test_locale_switch_and_padding_never_replace_new_content():
    doc=Document()
    default_lang=OxmlElement("w:lang")
    default_lang.set(W+"eastAsia","zh-CN")
    doc.styles["Normal"].element.get_or_add_rPr().append(default_lang)
    doc.add_paragraph("民事答辩状")
    p=doc.add_paragraph()
    for text,lang in (("示例","zh-CN"),("内容。","zh-TW")):
        item=OxmlElement("w:lang")
        item.set(W+"eastAsia",lang)
        p.add_run(text)._r.get_or_add_rPr().append(item)
    doc.add_paragraph("    说明。")
    doc.add_paragraph("二〇二六年一月一日\t    ")
    layout=_layout(doc)
    out=_render(layout,"# 民事答辩状\n换了新文。\n文字。\n二〇二六年二月三日")
    assert out.paragraphs[1].text=="换了新文。"
    assert out.styles.element.xpath("./w:docDefaults//w:lang/@w:eastAsia")==["zh-CN"]
    assert out.paragraphs[1]._p.xpath(".//w:lang/@w:eastAsia")==["zh-CN","zh-TW"]
    assert out.paragraphs[2].text=="    文字。"
    assert out.paragraphs[-1].text=="二〇二六年二月三日\t    "
    hostile=deepcopy(layout["sample"])
    hostile["paragraphMap"]["inline"]["1"]={"locales":[[5,"不可信"]],"split":[]}
    hostile["edgeSpaces"][0]["start"]="旧案"
    assert "不可信" not in str(validated(hostile)) and "旧案" not in str(validated(hostile))
    hostile["paragraphMap"]["order"]=[-1]
    assert "paragraphMap" not in validated(hostile)


def test_consecutive_sections_with_only_blanks_keep_distinct_boundaries():
    doc=Document()
    doc.add_paragraph("法律意见书")
    doc.sections[0].left_margin=Twips(1111)
    doc.add_section().left_margin=Twips(1222)
    doc.add_paragraph()
    doc.add_paragraph()
    doc.add_section(WD_SECTION.CONTINUOUS).left_margin=Twips(1333)
    doc.add_paragraph()
    doc.add_section(WD_SECTION.CONTINUOUS).left_margin=Twips(1444)
    doc.add_heading("争议",1)
    doc.add_paragraph("依据。")
    out=_render(_layout(doc),"# 法律意见书\n## 新标题\n新的理由。")
    assert [s.left_margin.twips for s in out.sections]==[1111,1222,1333,1444]
    assert [i for i,p in enumerate(out.paragraphs) if p._p.xpath("./w:pPr/w:sectPr")]==[1,4,6]


def test_implicit_margins_respect_explicit_user_changes():
    doc=Document()
    section=doc.sections[0]._sectPr
    section.remove(section.find(W+"pgMar"))
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("说明。")
    layout=_layout(doc)
    assert not _render(layout,"# 法律意见书\n说明。")._element.xpath(".//w:pgMar")
    layout["margins_cm"]=(3,2,3,2)
    assert abs(_render(layout,"# 法律意见书\n说明。").sections[0].top_margin.cm-3)<.001


def test_character_indent_uses_inherited_style_size_and_auto_spacing():
    from docx.enum.style import WD_STYLE_TYPE
    doc=Document()
    doc.styles["Normal"].font.size=Pt(10.5)
    style=doc.styles.add_style("匿名正文",WD_STYLE_TYPE.PARAGRAPH)
    style.font.size=Pt(12)
    spacing=style.element.get_or_add_pPr().get_or_add_spacing()
    spacing.set(W+"beforeAutospacing","1")
    spacing.set(W+"afterAutospacing","1")
    doc.add_paragraph("法律意见书")
    p=doc.add_paragraph("说明。",style=style)
    p.runs[0].font.size=Pt(14)
    props=p._p.get_or_add_pPr()
    props.get_or_add_ind().set(W+"firstLineChars","200")
    props.get_or_add_spacing().set(W+"afterAutospacing","0")
    out=_render(_layout(doc),"# 法律意见书\n另一段说明。")
    actual=out.paragraphs[1]
    assert actual.style.font.size.pt==12 and actual.runs[0].font.size.pt==14
    assert actual._p.pPr.ind.get(W+"firstLineChars")=="200"
    assert actual._p.pPr.spacing.get(W+"beforeAutospacing")=="1"
    assert actual._p.pPr.spacing.get(W+"afterAutospacing")=="0"


def test_automatic_request_numbers_require_matching_structure():
    from backend.word_sample import _new_numbering
    doc=Document()
    doc.add_paragraph("仲裁申请书")
    doc.add_paragraph("仲裁请求：")
    num=_new_numbering(doc,dict(format="chineseCounting",pattern="%1、",suffix="nothing"))
    for text in ("支付款项。","承担费用。"):
        doc.add_paragraph(text)._p.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val=num
    doc.add_paragraph("事实与理由：")
    doc.add_paragraph("说明。")
    layout=_layout(doc)
    def export(requests):
        return _render(layout,"# 仲裁申请书\n仲裁请求：\n"+requests+"\n事实与理由：\n新正文。")
    out=export("返还本金。\n支付利息。")
    assert len(out._element.xpath(".//w:numPr/w:numId"))==2
    assert [p.text for p in out.paragraphs[2:4]]==["返还本金。","支付利息。"]
    for items in ("返还本金。","一、返还本金。\n支付利息。","返还本金。\n三、支付利息。"):
        result=export(items)
        assert not result._element.xpath(".//w:numPr")
        assert [p.text for p in result.paragraphs[2:-2]]==items.splitlines()


def test_native_body_list_keeps_its_own_weight_and_highlight():
    from backend.word_sample import _new_numbering
    doc=Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("说明。")
    num=_new_numbering(doc,dict(format="decimal",pattern="%1、",suffix="nothing"))
    for i in range(2):
        p=doc.add_paragraph("原稿内容。")
        prop=p._p.get_or_add_pPr()
        prop.get_or_add_numPr().get_or_add_numId().val=num
        mark=OxmlElement("w:rPr")
        prop.append(mark)
        p.runs[0].bold=i==0
        if not i:
            flag=OxmlElement("w:b")
            flag.set(W+"val","0")
            mark.append(flag)
        else:
            highlight=OxmlElement("w:highlight")
            highlight.set(W+"val","yellow")
            mark.append(deepcopy(highlight))
            p.runs[0]._r.get_or_add_rPr().append(highlight)
    layout=_layout(doc)
    answer="# 法律意见书\n新说明。\n新稿内容。\n补充意见。"
    out=_render(layout,answer)
    assert len(out._element.xpath(".//w:numPr/w:numId"))==2
    assert out.paragraphs[2].runs[0].bold
    assert out.paragraphs[2]._p.xpath("./w:pPr/w:rPr/w:b/@w:val")==["0"]
    assert out.paragraphs[3]._p.xpath(".//w:highlight/@w:val")==["yellow","yellow"]
    assert not _render(layout,answer.replace("新稿内容。","1. 新稿内容。"))._element.xpath(".//w:numPr")
    assert not _render(layout,answer+"\n再增加一段。")._element.xpath(".//w:highlight")


def test_anonymous_span_boundaries_script_switch_and_spacing():
    doc=Document()
    doc.add_paragraph("法律意见书")
    p=doc.add_paragraph()
    p.add_run("旧文").font.size=Pt(12)
    for tag in ("bookmarkStart","bookmarkEnd"):
        edge=OxmlElement("w:"+tag)
        edge.set(W+"id","1234")
        if tag=="bookmarkStart":
            edge.set(W+"name","_OldCaseName")
        p._p.append(edge)
    props=p.add_run("段落。")._r.get_or_add_rPr()
    for tag,attr,value in (("lang","bidi","ar-SA"),("spacing","val","15")):
        node=OxmlElement("w:"+tag)
        node.set(W+attr,value)
        props.append(node)
    doc.add_paragraph("内容。\u00a0")
    layout=_layout(doc)
    assert "_OldCaseName" not in str(layout) and "旧文" not in str(layout)
    out=_render(layout,"# 法律意见书\n新稿说明。\n新内容。")
    paragraph=out.paragraphs[1]
    assert [r.text for r in paragraph.runs]==["新稿","说明。"]
    assert paragraph._p.xpath("./w:bookmarkStart/@w:name")[0].startswith("_StellaRun")
    assert paragraph._p.xpath("./w:bookmarkStart/@w:id")==paragraph._p.xpath("./w:bookmarkEnd/@w:id")
    assert paragraph._p.xpath("./w:r/w:rPr/w:lang/@w:bidi")==["ar-SA"]
    assert paragraph._p.xpath("./w:r/w:rPr/w:spacing/@w:val")==["15"]
    assert out.paragraphs[2].text=="新内容。\u00a0"
    changed=_render(layout,"# 法律意见书\n换成更长的说明。\n新内容。")
    assert not changed.paragraphs[1]._p.xpath("./w:bookmarkStart")
    assert changed.paragraphs[1].text=="换成更长的说明。"


def test_theme_language_is_fallback_only():
    doc=Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("说明。")
    for lang in doc.styles.element.xpath("./w:docDefaults//w:lang"):
        lang.attrib.pop(W+"eastAsia",None)
    theme=doc.settings.element.find(W+"themeFontLang")
    if theme is None:
        theme=OxmlElement("w:themeFontLang")
        doc.settings.element.append(theme)
    theme.set(W+"eastAsia","zh-CN")
    assert _layout(doc)["sample"]["page"]["eastAsiaLanguage"]=="zh-CN"
    lang=OxmlElement("w:lang")
    lang.set(W+"eastAsia","zh-TW")
    doc.styles["Normal"].element.get_or_add_rPr().append(lang)
    assert _layout(doc)["sample"]["page"]["eastAsiaLanguage"]=="zh-TW"


def test_request_number_does_not_inherit_the_longest_run():
    from backend.word_sample import _new_numbering
    doc=Document()
    doc.add_paragraph("仲裁申请书")
    doc.add_paragraph("仲裁请求：")
    num=_new_numbering(doc,dict(format="chineseCounting",pattern="%1、",suffix="nothing"))
    for _ in range(2):
        p=doc.add_paragraph()
        p.add_run("请求").font.size=Pt(14)
        second=p.add_run("支付相应的费用。")
        second.font.size=Pt(12)
        second.bold=True
        prop=p._p.get_or_add_pPr()
        prop.get_or_add_numPr().get_or_add_numId().val=num
        mark=OxmlElement("w:rPr")
        size=OxmlElement("w:sz")
        size.set(W+"val","28")
        mark.append(size)
        prop.append(mark)
    doc.add_paragraph("事实与理由：")
    doc.add_paragraph("说明。")
    layout=_layout(doc)
    out=_render(layout,"# 仲裁申请书\n仲裁请求：\n一、支付本金。\n二、支付利息。\n事实与理由：\n新说明。")
    for p in out.paragraphs[2:4]:
        assert p._p.xpath("./w:pPr/w:rPr/w:sz/@w:val")==["28"]
        assert p._p.xpath("./w:pPr/w:rPr/w:b/@w:val")==["0"]


def test_cover_then_directory_markers_are_one_anchor_in_both_exports(tmp_path):
    from tests.test_word_sample_sections import contents
    from backend import pleading_files
    doc=Document()
    doc.add_paragraph("法律意见书")
    contents(doc)
    doc.add_heading("原稿标题",1)
    doc.add_paragraph("示例内容。")
    layout=_layout(doc)
    text="出具单位\n目录\n[TOC]\n## 范围\n说明。"
    path=tmp_path/"draft.docx"
    pleading_files.from_text(text,"法律意见书",path,layout)
    for out in (_render(layout,"# 法律意见书\n"+text),Document(path)):
        assert [p.text for p in out.paragraphs[:3]]==["法律意见书","出具单位","目 录"]
        assert "[TOC]" not in out._element.xml
        assert out._element.xpath(".//w:hyperlink/w:r/w:t/text()")==["范围"]
    manual=_render(layout,"# 法律意见书\n目录\n一、范围…… 2\n## 一、范围\n说明。")
    assert [p.text for p in manual.paragraphs]==["法律意见书","目录","一、范围…… 2","一、范围","说明。"]
    example=_render(layout,"# 法律意见书\n````python\n[TOC]\n## 示例\n```\n````\n## 范围\n说明。")
    assert "[TOC]" in example._element.xml
    assert example._element.xpath(".//w:hyperlink/w:r/w:t/text()")==["范围"]
    assert "## 示例" in [p.text for p in example.paragraphs]
    table=_render(layout,"# 法律意见书\n[TOC]\n|## 表头|\n|---|\n|单元格|")
    assert "[TOC]" in table._element.xml and len(table.tables)==1


def test_request_list_never_renumbers_half_a_sequence_or_a_different_start():
    from backend.word_sample import _new_numbering
    doc=Document()
    doc.add_paragraph("仲裁申请书")
    doc.add_paragraph("仲裁请求：")
    num=_new_numbering(doc,dict(format="chineseCounting",pattern="%1、",suffix="nothing"))
    for t in ("支付款项。","承担费用。"):
        doc.add_paragraph(t)._p.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val=num
    doc.add_paragraph("事实与理由：")
    doc.add_paragraph("说明。")
    layout=_layout(doc)
    def out(layout,lines):
        return _render(layout,"# 仲裁申请书\n仲裁请求：\n"+lines+"\n事实与理由：\n解释。")
    for manual in ("一 、支付本金。\n二、支付利息。","一、\n二、其他。","一、支付本金。\n- 二、支付利息。"):
        result=out(layout,manual)
        assert not result._element.xpath(".//w:numPr")
        assert [p.text for p in result.paragraphs[2:4]]==manual.replace("- ","").splitlines()
    definition=doc.part.numbering_part.element.num_having_numId(num)
    definition.add_lvlOverride(ilvl=0).add_startOverride(3)
    result=out(_layout(doc),"支付本金。\n支付利息。")
    assert not result._element.xpath(".//w:numPr")


def test_editor_choice_equal_to_another_variant_still_overrides_the_role():
    doc=Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("不同大小。").runs[0].font.size=Pt(14)
    doc.add_paragraph("较长的一行正文作为主要的格式。").runs[0].font.size=Pt(12)
    layout=_layout(doc)
    assert layout["sample"]["body"]["sz"]==24
    layout["sample"]["body"]["sz"]=28
    layout["body_size"]=14
    result=_render(layout,"# 法律意见书\n新稿。\n新稿后段。")
    assert [p.runs[0].font.size.pt for p in result.paragraphs[1:]]==[14,14]


def test_markdown_emphasis_kept_inside_party_and_request_roles():
    doc=Document()
    for s in ("仲裁申请书","申请人：旧称","仲裁请求：","支付本金。","事实与理由：","说明。"):
        doc.add_paragraph(s).runs[0].bold=False
    out=_render(_layout(doc),"# 仲裁申请书\n申请人：**新称**\n仲裁请求：\n支付**本金**。\n事实与理由：\n其他说明。")
    assert [r.text for p in out.paragraphs for r in p.runs if r.bold]==["新称","本金"]


def test_role_edit_only_changes_the_edited_properties_in_mixed_paragraphs():
    doc=Document()
    doc.add_paragraph("法律意见书")
    quote=doc.add_paragraph()
    quote.paragraph_format.left_indent=Pt(23)
    quote.add_run("示例：").bold=True
    quote.add_run("原来的短语。").bold=False
    doc.add_paragraph("普通段落中的长句，使用主要的正文样式。").runs[0].font.size=Pt(12)
    layout=_layout(doc)
    layout["sample"]["body"]["sz"]=32
    layout["body_size"]=16
    answer="# 法律意见书\n说明：这是新稿。\n新的句子。"
    result=_render(layout,answer)
    assert result.paragraphs[1].paragraph_format.left_indent==Pt(23)
    assert [(r.text,r.bold,r.font.size.pt) for r in result.paragraphs[1].runs]==[
        ("说明：",True,16),("这是新稿。",False,16)]
    assert result.paragraphs[2].runs[0].font.size.pt==16


def test_generated_pleading_and_answer_inherit_same_cjk_defaults(tmp_path):
    from backend.pleading_files import from_text
    doc=Document()
    normal=doc.styles["Normal"]
    normal.font.size=Pt(14)
    language=OxmlElement("w:lang")
    language.set(W+"eastAsia","zh-TW")
    normal.element.get_or_add_rPr().append(language)
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("原稿正文。")
    layout=_layout(doc)
    path=tmp_path/"draft.docx"
    from_text("新的正文。","法律意见书",path,layout)
    for d in (Document(path),_render(layout,"# 法律意见书\n新的正文。")):
        assert d.styles["Normal"].font.size==Pt(14)
        assert d.styles.element.xpath("./w:docDefaults//w:lang/@w:eastAsia")==["zh-TW"]


def test_native_requests_with_typed_tail_and_decimal_amounts():
    from backend.word_sample import _new_numbering
    doc = Document()
    doc.add_paragraph("民事上诉状")
    doc.add_paragraph("上诉请求：")
    n = _new_numbering(doc, dict(format="chineseCounting",pattern="%1、",suffix="nothing"))
    for text in ("撤销判决。","改判。"):
        p = doc.add_paragraph(text)
        p._p.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val = n
    doc.add_paragraph("三、诉讼费。")
    doc.add_paragraph("事实与理由：")
    doc.add_paragraph("旧正文。")
    layout = _layout(doc)
    assert layout["sample"]["number"]["nativePrefix"] == 2
    def render(items):
        return _render(layout,"# 民事上诉状\n上诉请求：\n"+items+"\n事实与理由：\n新正文。")
    out = render("撤销一审。\n驳回请求。\n三、承担费用。")
    assert [bool(p._p.xpath("./w:pPr/w:numPr")) for p in out.paragraphs[2:5]] == [True,True,False]
    assert out.paragraphs[4].text == "三、承担费用。"
    for items in ("第一项。\n第二项。\n六、费用。","撤销一审。\n改判。\n五、费用。","撤销一审。\n改判。"):
        assert not render(items)._element.xpath(".//w:numPr")
    layout["sample"]["number"] = dict(format="decimal",pattern="%1.",suffix="nothing",items=2)
    values = ["1.2万元为第一项损失。", "2.5万元为第二项损失。"]
    out = render("\n".join(values))
    assert not out._element.xpath(".//w:numPr")
    assert [p.text for p in out.paragraphs[2:4]] == values


def test_distinct_heading_indents_and_pagination_do_not_leak_between_variants():
    doc = Document()
    doc.add_paragraph("仲裁反请求申请书")
    doc.styles["Normal"].font.size = Pt(11)
    for n in range(3):
        p = doc.add_heading("示例标题", 1)
        if n < 2:
            p.paragraph_format.page_break_before = True
            p._p.get_or_add_pPr().get_or_add_ind().set(W+"firstLineChars","200")
        else:
            p.paragraph_format.first_line_indent = Pt(0)
        doc.add_paragraph("示例内容。")
    layout = _layout(doc)
    assert layout["document_type"] == "仲裁反请求申请书"
    out = _render(layout,"# 仲裁反请求申请书\n## 范围\n新的正文。\n## 分析\n新段。\n## 意见\n结论。")
    last = out.paragraphs[5]
    assert last.paragraph_format.page_break_before is False
    assert last._p.xpath("./w:pPr/w:ind/@w:firstLineChars") == ["0"]
    assert out.paragraphs[1].paragraph_format.page_break_before
    from backend.word_sample import format_block
    facts = out.add_heading("事实与理由",1)
    format_block(facts,"factsHeading",layout,fmt={"firstLine":480,"textAlignment":"center"})
    assert facts._p.xpath("./w:pPr/w:outlineLvl/@w:val")==["0"]
    assert facts._p.xpath("./w:pPr/w:textAlignment/@w:val")==["center"]


def test_variant_recovery_after_independent_insertions_and_variable_body_lengths():
    from backend.word_sample_variants import plan_variants
    roles = ["title","body","heading1","party","partyDetail","partyEnd","body","body","signature","date"]
    styles = [[r,{"sz":22}] for r in roles] + [["body",{"sz":28}]]
    profile = {r:{"sz":22} for r in roles}
    profile["paragraphMap"] = {"styles":styles, "order":[0,1,2,3,4,5,10,10,8,9], "inline":{}}
    actual = roles[:2]+["heading2"]+roles[2:8]+["body","heading2"]+roles[8:]
    plan = {i:(r,None) for i,r in enumerate(actual)}
    assert plan_variants(plan,profile)[5]["sz"] == 22
    longer = roles[:8]+["body"]+roles[8:]
    result = plan_variants({i:(r,None) for i,r in enumerate(longer)},profile)
    assert [result[i]["sz"] for i in [6,7,8]] == [28,28,28]
    profile["paragraphMap"]["order"] = [0,0,1,2,1]
    plan = {i:(r,None) for i,r in enumerate(["title","body","heading1","body"])}
    plan_variants(plan,profile)
    assert plan[1][0]=="body"


def test_theme_script_logical_indents_and_character_boundaries_survive():
    from backend.word_sample import _apply
    props = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    fonts.set(W+"asciiTheme","minorEastAsia")
    props.append(fonts)
    values = {}
    _apply(values,props,{("minor","cjk"):"宋体",("minor","latin"):"Arial"},paragraph=False)
    assert values["ascii"]=="宋体"
    doc = Document()
    doc.add_paragraph("民事起诉状")
    p = doc.add_paragraph()
    p._p.get_or_add_pPr().get_or_add_ind().set(W+"startChars","100")
    p.add_run("原来").bold=False
    p.add_run("的内容。")
    doc.add_paragraph("正文。")
    out = _render(_layout(doc),"# 民事起诉状\n更新的文字。\n新段落。")
    block = out.paragraphs[1]._p
    assert block.xpath("./w:pPr/w:ind/@w:leftChars")==["100"]
    assert len(block.xpath("./w:bookmarkStart"))==1


def test_single_native_request_between_typed_markers_requires_consistent_neighbours():
    from backend.word_sample import _new_numbering
    doc = Document()
    doc.add_paragraph("民事起诉状")
    doc.add_paragraph("诉讼请求：")
    doc.add_paragraph("1、给付。")
    num = _new_numbering(doc,dict(format="decimal",pattern="%1、",suffix="nothing"))
    doc.part.numbering_part.element.num_having_numId(num).add_lvlOverride(ilvl=0).add_startOverride(2)
    p = doc.add_paragraph("支付利息。")
    p._p.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val = num
    doc.add_paragraph("3、承担费用。")
    doc.add_paragraph("事实与理由：")
    doc.add_paragraph("正文。")
    layout = _layout(doc)
    text="# 民事起诉状\n诉讼请求：\n1、返还。\n支付违约金。\n3、负担费用。\n事实与理由：\n说明。"
    out = _render(layout,text)
    assert [p.text for p in out.paragraphs[2:5]]==["1、返还。","支付违约金。","3、负担费用。"]
    assert out.paragraphs[3]._p.xpath("./w:pPr/w:numPr")
    assert out.part.numbering_part.element.xpath("./w:abstractNum[last()]/w:lvl/w:start/@w:val")==["2"]
    for changed in (text.replace("1、","五、"),text.replace("3、","4、"),text.replace("支付","2、支付")):
        assert not _render(layout,changed)._element.xpath(".//w:numPr")


def test_case_number_before_title_and_soft_break_before_facts():
    doc = Document()
    doc.add_heading("案号",4)
    doc.add_paragraph("答辩状").runs[0].font.size=Pt(22)
    doc.add_paragraph("说明。")
    p = doc.add_paragraph()
    p.add_run(" ")
    p.add_run().add_break()
    p.add_run("事实与理由：")
    doc.add_paragraph("旧稿。")
    out = _render(_layout(doc),"##### 新案号\n答辩状\n正文。\n事实与理由：\n新的理由。")
    assert out.paragraphs[1].runs[0].font.size.pt == 22
    assert out.paragraphs[3].text==" \n事实与理由："
    assert out.paragraphs[-1].text=="新的理由。"

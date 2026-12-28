"""Anonymous private-template artwork. No sample packages, paths or field code."""
import asyncio
from io import BytesIO
import json
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Pt
from PIL import Image, PngImagePlugin

from backend.ask_export_rendering import render_docx
from backend.word_layout_routes import _validated_custom_word_layout
from backend.word_sample import W, recognize
from backend.word_sample_artwork import capture
from backend.word_sample_furniture import _R, _WP, _position_shape


def _png(rgb="navy", size=(320, 32)):
    buf = BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", "private metadata")
    Image.new("RGB", size, rgb).save(buf, "PNG", pnginfo=info)
    buf.seek(0)
    return buf


def _learn(doc):
    buf = BytesIO()
    doc.save(buf)
    local = {}
    result = asyncio.run(recognize(buf.getvalue(), resources=local))
    assert "_resources" not in result["layout"]
    assert "本地秘密" not in json.dumps(result, ensure_ascii=False)
    settings = _validated_custom_word_layout(json.loads(json.dumps(result["layout"])))
    settings["_resources"] = json.loads(json.dumps(local))
    return settings


def _render(layout, text="正文。", logo=None):
    output = render_docx({"answer": "# 法律意见书\n"+text, "answer_only":True},
                         "sample", resolve_layout=lambda _: layout, logo=logo)
    with ZipFile(BytesIO(output)) as z:
        for name in z.namelist():
            if name.endswith((".xml",".rels")):
                assert b"example.invalid" not in z.read(name)
            if name.startswith("word/media/"):
                assert b"private metadata" not in z.read(name)
    return Document(BytesIO(output))


def _doc():
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("正文。")
    return doc


def _hyperlink(p):
    for kind in ("begin", "separate", "end"):
        node = OxmlElement("w:fldChar")
        node.set(W+"fldCharType",kind)
        p.add_run()._r.append(node)
        if kind == "begin":
            instr = OxmlElement("w:instrText")
            instr.text = ' HYPERLINK "https://example.invalid" '
            p.add_run()._r.append(instr)
        if kind == "separate":
            p.add_run("网站").underline = True


def test_private_labels_separate_spaces_and_override():
    doc = _doc()
    h = doc.sections[0].header
    h.paragraphs[0].add_run("示例律师事务所")
    h.add_paragraph("本地秘密第 1 号")
    p = doc.sections[0].footer.paragraphs[0]
    _hyperlink(p)
    p.add_run("  ").font.size = Pt(9)
    p.add_run("地址")
    layout = _learn(doc)
    assert "example.invalid" not in str(layout)
    out = _render(layout).sections[0]
    assert [p.text for p in out.header.paragraphs] == ["示例律师事务所","本地秘密第 1 号"]
    spans = out.footer.paragraphs[0].runs
    assert [r.text for r in spans] == ["网站","  ","地址"]
    assert spans[0].underline and not spans[1].underline
    other = _render(layout, "改稿。").sections[0]
    assert [p.text for p in other.header.paragraphs] == ["示例律师事务所", ""]
    assert not other.footer.paragraphs[0].text.strip()
    layout["header_text"] = "手工指定"
    custom = _render(layout).sections[0]
    assert [p.text for p in custom.header.paragraphs] == ["手工指定",""]


def test_private_banner_and_zero_distance_footer_without_configured_logo():
    doc = _doc()
    h = doc.sections[0].header
    h.paragraphs[0].add_run().add_picture(_png(), width=Pt(240))
    h.paragraphs[0].add_run("本地秘密")
    f = doc.sections[0].footer
    banner = f.paragraphs[0].add_run().add_picture(_png("green"), width=Pt(480))
    banner._inline.set("distL","0")
    banner._inline.docPr.set("descr","private metadata")
    layout = _learn(doc)
    out = _render(layout).sections[0]
    assert len(out.header._element.xpath(".//a:blip")) == 1
    assert out.footer._element.xpath(".//wp:inline/@distL")==["0"]
    assert out.footer._element.xpath(".//wp:extent/@cx")==[str(Pt(480))]
    assert "private metadata" not in out.footer._element.xml
    other = _render(layout,"改稿。").sections[0]
    assert len(other.header._element.xpath(".//a:blip")) == 1
    assert not other.header.paragraphs[0].text
    layout["use_stella_logo"] = True
    logo = BytesIO()
    Image.new("RGB",(320,32),"purple").save(logo,"PNG")
    explicit = _render(layout,logo=logo.getvalue()).sections[0].header
    refs = explicit._element.xpath(".//a:blip/@r:embed")
    assert len(refs)==1
    assert explicit.part.related_parts[refs[0]].blob==logo.getvalue()
    assert explicit.paragraphs[0].text=="本地秘密"
    layout["sample"]["page"]["useLogo"] = False
    assert not _render(layout).sections[0].header._element.xpath(".//a:blip")


def test_source_number_repeated_on_following_pages_and_edited_draft_uses_field():
    doc = _doc()
    for i in range(2,5):
        sec = doc.add_section()
        sec.footer.is_linked_to_previous = False
        sec.footer.paragraphs[0].add_run(str(i))
        doc.add_paragraph("一行。")
    layout = _learn(doc)
    body = "正文。"+"\n一行。"*3
    same = _render(layout,body)
    assert [s.footer.paragraphs[0].text for s in same.sections[1:]] == ["2","3","4"]
    changed = _render(layout,body.replace("正文","更新"))
    assert all(s.footer._element.xpath(".//w:instrText/text()")==[" PAGE "] for s in changed.sections[1:])


def test_ignores_external_image_seal_inactive_and_hidden_label():
    doc = _doc()
    section = doc.sections[0]
    h = section.header
    h.paragraphs[0].add_run("本地秘密").font.hidden = True
    h.add_paragraph().add_run().add_picture(_png(),width=Pt(180))._inline.docPr.set("descr","签章")
    part = h.part
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    rid = part.relate_to("https://example.invalid/logo.png",RT.IMAGE,is_external=True)
    shape = h.add_paragraph().add_run().add_picture(_png(),width=Pt(180))
    shape._inline.xpath(".//a:blip")[0].set(_R+"embed",rid)
    section.first_page_footer.paragraphs[0].add_run("非活动内容")
    assert capture(doc) == {}


def _float(p, data, width, *, behind=True):
    anchor = p.add_run().add_picture(data, width=width)._inline
    _position_shape(anchor,dict(HRef="page",VRef="paragraph",H=-12345,V=54321,behind=behind))
    return anchor


def test_floating_artwork_is_bound_to_empty_lines_and_same_document():
    doc = Document()
    _float(doc.add_paragraph(), _png("green", (180,80)), Pt(240))
    doc.add_paragraph("法律意见书")
    _float(doc.add_paragraph(), _png("green", (260,150)), Pt(240))
    doc.add_paragraph("正文。")
    layout = _learn(doc)
    same = _render(layout)
    assert [i for i,p in enumerate(same.paragraphs) if p._p.xpath(".//wp:anchor")] == [0,2]
    assert same.paragraphs[0]._p.xpath(".//wp:positionH/wp:posOffset/text()")==["-12345"]
    assert same.paragraphs[0]._p.xpath(".//wp:positionV/wp:posOffset/text()")==["54321"]
    changed = _render(layout, "改稿。")
    assert not changed._element.xpath(".//wp:anchor")


def _vector_anchor(p, arrow=False):
    from lxml import etree as ET
    from backend.word_sample import A
    from backend.word_sample_furniture import _blank_shape, _WPS
    inline,shape = _blank_shape(p.add_run(),[Pt(60),Pt(1 if arrow else 30)],textbox=True)
    inline.find(_WP+"docPr").set("descr","本地秘密")
    shape[0].attrib.clear()
    props = shape.find(_WPS+"spPr")
    props.remove(props.find(A+"noFill"))
    line = props.find(A+"ln")
    if arrow:
        props.find(A+"prstGeom").set("prst","straightConnector1")
        props.find(A+"xfrm").set("flipV","1")
        line.clear()
        ET.SubElement(line,A+"tailEnd",type="arrow",w="med",len="lg")
    style = ET.SubElement(shape,_WPS+"style")
    ET.SubElement(ET.SubElement(style,A+"lnRef",idx="1" if arrow else "0"),A+"schemeClr",val="dk1")
    ET.SubElement(ET.SubElement(style,A+"fillRef",idx="0" if arrow else "2"),A+"schemeClr",val="accent1")
    ET.SubElement(shape,_WPS+"bodyPr")
    _position_shape(inline,dict(HRef="column",VRef="paragraph",H=-321,V=int(Pt(13)),behind=not arrow))
    return inline,shape


def test_body_vectors_use_local_theme_colors_and_only_follow_matching_content():
    from backend.word_sample import A
    doc = _doc()
    for _ in range(55):
        doc.add_paragraph("说明。")
    host = doc.add_paragraph("附注。")
    _vector_anchor(host)
    _vector_anchor(host,arrow=True)
    layout = _learn(doc)
    assert "本地秘密" not in str(layout)
    assert "vectors" not in str(layout["sample"])
    body = "正文。"+"\n说明。"*55+"\n附注。"
    out = _render(layout,body)
    assert "本地秘密" not in out._element.xml
    anchors = out.paragraphs[-1]._p.xpath(".//wp:anchor")
    assert len(anchors)==2 and anchors[0].get("behindDoc")=="1" and anchors[1].get("behindDoc")=="0"
    assert anchors[0].findtext(f"{_WP}positionH/{_WP}posOffset")=="-321"
    stops = anchors[0].findall(f".//{A}gradFill/{A}gsLst/{A}gs")
    assert len(stops)==3 and stops[0][0].tag==A+"srgbClr"
    assert stops[0][0].find(A+"tint").get("val")=="50000"
    assert anchors[1].find(".//"+A+"xfrm").get("flipV")=="1"
    assert anchors[1].find(".//"+A+"ln").get("w")=="9525"
    assert anchors[1].find(".//"+A+"tailEnd").attrib=={"type":"arrow","w":"med","len":"lg"}
    changed = _render(layout,body.replace("附注","调整"))
    assert not changed._element.xpath(".//wp:anchor")


def test_body_vectors_reject_hidden_and_non_geometric_objects():
    from lxml import etree as ET
    from backend.word_sample import A
    doc = _doc()
    p = doc.paragraphs[1]
    anchor,shape = _vector_anchor(p)
    anchor.find(_WP+"docPr").set("hidden","1")
    _,shape = _vector_anchor(p)
    ET.SubElement(shape,W+"txbxContent")
    _,shape = _vector_anchor(p)
    shape.find(".//"+A+"prstGeom").set("prst","ellipse")
    _,shape = _vector_anchor(p)
    shape.set(_R+"id","rId1")
    _,shape = _vector_anchor(p)
    shape.find(".//"+A+"fillRef")[0].set("val","unsupported")
    assert capture(doc)=={}


def test_pale_cover_background_reused_only_on_matched_blank_line():
    doc = Document()
    doc.add_paragraph("法律意见书")
    _float(doc.add_paragraph(), _png((220,220,220),(450,160)), Pt(625))
    _float(doc.add_paragraph(), _png("black",(450,160)), Pt(625))
    doc.add_paragraph("正文。")
    layout = _learn(doc)
    same = _render(layout)
    assert len(same._element.xpath(".//wp:anchor")) == 2
    other = _render(layout, "改稿。")
    assert [i for i,p in enumerate(other.paragraphs) if p._p.xpath(".//wp:anchor")] == [1]
    layout["sample"].pop("gaps")
    assert not _render(layout, "改稿。")._element.xpath(".//wp:anchor")


def test_dropped_chapter_keeps_correct_inherited_artwork():
    doc = Document()
    doc.add_paragraph("法律意见书")
    header = doc.sections[0].header
    header.paragraphs[0].add_run().add_picture(_png("green"),width=Pt(180))
    middle = doc.add_section()
    middle.header.is_linked_to_previous = False
    middle.header.paragraphs[0].add_run().add_picture(_png("navy"),width=Pt(180))
    doc.add_heading("分项",2)
    doc.add_section()
    doc.add_heading("结论",1)
    doc.add_paragraph("原有正文。")
    actual = _render(_learn(doc),"## 新结论\n新正文。")
    assert len(actual.sections)==2
    for section, expected in zip(actual.sections, [(0,128,0),(0,0,128)]):
        h = section.header
        [rid] = h._element.xpath(".//a:blip/@r:embed")
        image = Image.open(BytesIO(h.part.related_parts[rid].blob))
        assert image.getpixel((0,0)) == expected


def test_unlabelled_round_red_mark_is_not_persisted():
    doc = _doc()
    doc.sections[0].header.paragraphs[0].add_run().add_picture(_png("red",(200,200)),width=Pt(90))
    assert not capture(doc)


def test_cmyk_banner_preserves_subtractive_colors_without_source_metadata():
    from backend.word_sample_artwork import _raster

    image = Image.new("CMYK", (200, 30), (21, 165, 240, 55))
    exif = image.getexif()
    exif[270] = "private metadata"
    buf = BytesIO()
    image.save(buf, "JPEG", quality=100, exif=exif)
    data = buf.getvalue()
    assert b"private metadata" in data
    with Image.open(BytesIO(data)) as original:
        c, m, y, k = original.getpixel((100, 15))
    out = _raster(data + b"private trailer")
    assert b"private" not in out
    with Image.open(BytesIO(out)) as picture:
        assert picture.format == "PNG" and picture.mode == "RGB"
        assert picture.size == image.size and not picture.getexif()
        assert picture.getpixel((100, 15)) == tuple(max(0, 255 - ink - k) for ink in (c, m, y))


def test_banner_padding_does_not_disqualify_a_masthead():
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("正文。")
    p = doc.sections[0].header.paragraphs[0]
    picture = p.add_run().add_picture(_png(), width=Pt(200))._inline
    crop = OxmlElement("a:srcRect")
    crop.set("t", "-32000")
    picture.xpath(".//a:blip")[0].addnext(crop)
    out = _render(_learn(doc), "改稿。")
    assert out.sections[0].header._element.xpath(".//a:srcRect/@t") == ["-32000"]
    crop.set("t", "32000")
    out = _render(_learn(doc), "改稿。")
    assert not out.sections[0].header._element.xpath(".//a:blip")

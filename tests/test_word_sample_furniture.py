"""Anonymous Word headers/footers, field caches and section links."""
import asyncio
from io import BytesIO
import json
import unittest
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import RGBColor, Pt, Twips
from lxml import etree as ET

from backend.ask_export_rendering import render_docx
from backend.word_sample import W, recognize
from backend.word_sample_furniture import apply_furniture, validated_furniture


def _simple(p, instruction):
    field = OxmlElement("w:fldSimple")
    field.set(W+"instr", instruction)
    p._p.append(field)


def _split(p, instruction):
    for kind in ("begin", "separate", "end"):
        node = OxmlElement("w:fldChar")
        node.set(W+"fldCharType", kind)
        p.add_run()._r.append(node)
        if kind == "begin":
            for segment in (instruction[:3], instruction[3:]):
                instr = OxmlElement("w:instrText")
                instr.text = segment
                p.add_run()._r.append(instr)
        elif kind == "separate":
            cached = p.add_run("旧案号码12345")
            cached.bold = True
            cached.font.size = Pt(9.5)
            cached.font.color.rgb = RGBColor.from_string("224488")


def _recognize(doc):
    buf = BytesIO()
    doc.save(buf)
    result = asyncio.run(recognize(buf.getvalue()))
    assert "旧案" not in json.dumps(result, ensure_ascii=False)
    return result["layout"]


def _render(layout, logo=None):
    raw = render_docx({"answer": "# 法律意见书\n当前正文。", "answer_only": True}, "custom",
                      resolve_layout=lambda _: layout, logo=logo)
    with ZipFile(BytesIO(raw)) as z:
        for name in z.namelist():
            if name.endswith((".xml", ".rels")):
                blob = z.read(name)
                assert "旧案".encode() not in blob
                assert b"INCLUDETEXT" not in blob
    return Document(BytesIO(raw))


class WordFurniture(unittest.TestCase):
    def test_inline_letterhead_keeps_spacing_runs_and_their_effective_sizes(self):
        from PIL import Image
        from backend.word_layout_routes import _validated_custom_word_layout

        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        doc.styles["Normal"].font.size = Pt(15)
        doc.styles["Header"].font.size = Pt(9)
        h = doc.sections[0].header.paragraphs[0]
        h.add_run(" " * 27)
        h.add_run("\u3000\u00a0").font.size = Pt(10.5)
        pic = BytesIO()
        Image.new("RGB", (300, 40), "navy").save(pic, "PNG")
        h.add_run().add_picture(pic, width=Pt(210), height=Pt(28))
        f = doc.sections[0].footer.paragraphs[0]
        f.add_run(" " * 45).font.size = Pt(8)
        _simple(f, " PAGE ")

        data = BytesIO()
        doc.save(data)
        assets = {}
        result = asyncio.run(recognize(data.getvalue(), resources=assets))
        layout = _validated_custom_word_layout(json.loads(json.dumps(result["layout"])))
        layout["_resources"] = json.loads(json.dumps(assets))
        section = _render(layout).sections[0]
        header = section.header.paragraphs[0]
        self.assertEqual([r.text for r in header.runs], [" " * 27, "\u3000\u00a0", ""])
        self.assertEqual([r.font.size.pt for r in header.runs[:2]], [9, 10.5])
        self.assertTrue(header.runs[-1]._r.xpath("w:drawing/wp:inline//a:blip"))
        footer = section.footer.paragraphs[0]
        self.assertEqual(footer.text, " " * 45 + "1")
        self.assertEqual(footer.runs[0].font.size.pt, 8)

    def test_linked_letterhead_uses_new_display_text_without_the_old_target(self):
        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("说明。")
        head = doc.sections[0].header
        head.paragraphs[0].add_run("旧案")
        _split(head.add_paragraph(), ' HYPERLINK "https://example.invalid/old" ')
        layout = _recognize(doc)
        self.assertNotIn("example.invalid",str(layout))
        layout["header_text"] = "新址"+"示"*len("旧案号码12345")
        out = _render(layout).sections[0].header
        self.assertEqual([p.text for p in out.paragraphs],["新址","示"*len("旧案号码12345")])
        self.assertNotIn("HYPERLINK",out._element.xml)
        self.assertNotIn("example.invalid",out._element.xml)

    def test_sequential_literal_footers_convert_to_live_pages_only_as_a_set(self):
        def fields(numbers):
            doc = Document()
            doc.add_paragraph("法律意见书")
            for number in numbers:
                section = doc.add_section()
                section.footer.is_linked_to_previous = False
                section.footer.paragraphs[0].add_run(str(number)).font.size = Pt(9)
                doc.add_paragraph("一段说明。")
            profile = _recognize(doc)["sample"]
            return [part["page"]["furniture"]["footer"][0]["runs"][0].get("field")
                    for part in profile["sections"]]
        self.assertEqual(fields([2,3,4]),["PAGE"]*3)
        self.assertEqual(fields([2,3]),[None]*2)
        self.assertEqual(fields([2,4,5]),[None]*3)

    def test_page_field_uses_delimiter_size_if_result_only_overrides_emphasis(self):
        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        doc.styles["Footer"].font.size = Pt(9)
        footer = doc.sections[0].footer.paragraphs[0]
        _split(footer, " PAGE ")
        footer.add_run(" / ")
        _split(footer, " NUMPAGES ")
        for run in footer.runs:
            if run._r.xpath("w:fldChar"):
                run.font.size = Pt(12)
        next(run for run in footer.runs if run.text.startswith("旧案")).font.size = None
        out = _render(_recognize(doc)).sections[0].footer.paragraphs[0]
        self.assertEqual([(r.font.size.pt, r.bold) for r in out.runs if r.text == "1"],
                         [(12, True), (9.5, True)])
        self.assertEqual(next(r.font.size.pt for r in out.runs if r.text == " / "), 9)

    def test_header_footer_variants_and_fields_in_saved_layout(self):
        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        doc.settings.odd_and_even_pages_header_footer = True
        s = doc.sections[0]
        s.different_first_page_header_footer = True
        pg = OxmlElement("w:pgNumType")
        pg.set(W+"start", "3")
        pg.set(W+"fmt", "lowerRoman")
        s._sectPr.insert_element_before(pg, "w:cols")
        header = s.header.paragraphs[0]
        header.add_run("旧案单位").font.size = Pt(14)
        header.paragraph_format.tab_stops.add_tab_stop(Twips(8230), 2)
        header.add_run("\t")
        _simple(header, " PAGE ")
        border = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for key, value in dict(val="double", sz="8", space="3", color="336699").items():
            bottom.set(W+key, value)
        border.append(bottom)
        header._p.pPr.append(border)
        _simple(s.first_page_header.paragraphs[0], " SECTIONPAGES ")
        _simple(s.even_page_footer.paragraphs[0], " PAGE ")
        footer = s.footer.paragraphs[0]
        footer.alignment = 2
        footer.add_run("第 ")
        _split(footer, r" PAGE \* ROMAN \* MERGEFORMAT ")
        footer.add_run(" 页 共 ")
        _simple(footer, " NUMPAGES ")
        footer.add_run(" 页")
        _split(footer, ' INCLUDETEXT "旧案恶意域" ')
        layout = _recognize(doc)
        self.assertNotIn("INCLUDETEXT", str(layout))
        layout["header_text"] = "新稿标题"
        out = _render(json.loads(json.dumps(layout)))
        self.assertTrue(out.settings.odd_and_even_pages_header_footer)
        fresh = out.sections[0]
        self.assertTrue(fresh.different_first_page_header_footer)
        self.assertEqual(fresh._sectPr.xpath("w:pgNumType/@w:start"), ["3"])
        self.assertEqual(fresh._sectPr.xpath("w:pgNumType/@w:fmt"), ["lowerRoman"])
        h = fresh.header.paragraphs[0]
        self.assertEqual(h.text, "新稿标题\t1")
        self.assertEqual(h.runs[0].font.size.pt, 14)
        self.assertEqual(h._p.xpath("w:pPr/w:pBdr/w:bottom/@w:color"), ["336699"])
        self.assertIn("8230", h._p.xpath("w:pPr/w:tabs/w:tab/@w:pos"))
        for part, expected in ((fresh.first_page_header, " SECTIONPAGES "), (fresh.even_page_footer, " PAGE ")):
            self.assertEqual(part._element.xpath(".//w:instrText/text()"), [expected])
        f = fresh.footer.paragraphs[0]
        self.assertEqual(f.alignment, 2)
        self.assertEqual(f.text, "第 1 页 共 1 页")
        self.assertEqual(f._p.xpath(".//w:instrText/text()"), [r" PAGE \* ROMAN ", " NUMPAGES "])
        # Writer ignores the result's font if its run also contains field delimiters.
        page, count = [r for r in f.runs if r.text == "1"]
        self.assertFalse(page._r.xpath("w:fldChar"))
        self.assertFalse(count._r.xpath("w:fldChar"))
        self.assertTrue(page.bold)
        self.assertEqual(page.font.size.pt, 9.5)
        self.assertEqual(str(page.font.color.rgb), "224488")

    def test_table_logo_replacement_and_explicit_blank_section(self):
        from PIL import Image

        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        header = doc.sections[0].header
        table = header.add_table(1, 2, width=Twips(8200))
        table.columns[0].width, table.columns[1].width = Twips(3200), Twips(5000)
        edges = OxmlElement("w:tblBorders")
        bottom = OxmlElement("w:bottom")
        bottom.set(W+"val", "double")
        bottom.set(W+"sz", "8")
        edges.append(bottom)
        table._tbl.tblPr.insert_element_before(edges, "w:tblLook")
        pic = BytesIO()
        Image.new("RGB", (200, 40), "red").save(pic, "PNG")
        table.cell(0, 0).paragraphs[0].add_run().add_picture(pic, width=Twips(2200))
        _simple(table.cell(0, 1).paragraphs[0], " PAGE ")
        layout = _recognize(doc)
        self.assertFalse(_render(layout).sections[0].header._element.xpath(".//a:blip"))
        logo = BytesIO()
        Image.new("RGB", (200, 40), "green").save(logo, "PNG")
        out = _render(layout, logo.getvalue())
        t = out.sections[0].header.tables[0]
        self.assertEqual([col.width.twips for col in t.columns], [3200, 5000])
        self.assertEqual(t._tbl.xpath("w:tblPr/w:tblBorders/w:bottom/@w:val"), ["double"])
        self.assertEqual(t.cell(0, 0)._tc.xpath(".//wp:extent/@cx"), [str(2200*635)])
        self.assertEqual(t.cell(0, 1)._tc.xpath(".//w:instrText/text()"), [" PAGE "])
        layout["sample"]["page"]["useLogo"] = False
        self.assertFalse(_render(layout, logo.getvalue()).sections[0].header._element.xpath(".//a:blip"))
        second = out.add_section()
        apply_furniture(out, second, {"footer": []}, layout)
        self.assertTrue(second.header.is_linked_to_previous)
        self.assertFalse(second.footer.is_linked_to_previous)
        self.assertEqual(second.footer.paragraphs[0].text, "")

    def test_missing_inline_banner_reserves_baseline_without_media_or_sample_metadata(self):
        from PIL import Image

        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        p = doc.sections[0].header.paragraphs[0]
        p.paragraph_format.line_spacing = 1.5
        pic = BytesIO()
        Image.new("RGB", (300, 40), "red").save(pic, "PNG")
        shape = p.add_run().add_picture(pic, width=Pt(360), height=Pt(37))
        shape._inline.docPr.set("descr", "旧案原始图像说明")
        layout = _recognize(doc)
        token = layout["sample"]["page"]["furniture"]["header"][0]["runs"][0]
        self.assertEqual(token["inlineBox"], [Pt(360), Pt(37)])
        out = _render(layout)
        header = out.sections[0].header
        self.assertEqual(header.paragraphs[0].text, "")
        self.assertEqual(header.paragraphs[0].paragraph_format.line_spacing, 1.5)
        self.assertFalse(header._element.xpath(".//a:blip"))
        self.assertEqual(header._element.xpath(".//wp:inline/wp:extent/@cy"), [str(Pt(37)-635)])
        self.assertEqual(len(header._element.xpath(".//a:noFill")), 2)
        self.assertFalse(any("/media/" in part.partname for part in out.part.package.parts))
        # Re-importing the new Word document must not shrink its header another twip.
        again = _recognize(out)["sample"]["page"]["furniture"]["header"][0]["runs"][0]
        self.assertEqual(again["inlineBox"], token["inlineBox"])
        configured = _render(layout, pic.getvalue()).sections[0].header
        self.assertEqual(len(configured._element.xpath(".//a:blip")), 1)
        self.assertFalse(configured._element.xpath(".//a:noFill"))

    def test_first_page_floating_logo_and_complex_only_field(self):
        from PIL import Image

        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        s = doc.sections[0]
        s.different_first_page_header_footer = True
        doc.styles["Header"].font.size = Pt(9)
        p = s.first_page_header.paragraphs[0]
        pic = BytesIO()
        Image.new("RGB", (200, 40), "red").save(pic, "PNG")
        inline = p.add_run().add_picture(pic, width=Twips(2000))._inline
        anchor = OxmlElement("wp:anchor")
        inline.getparent().replace(inline, anchor)
        for axis, ref, element, value in (("H", "margin", "align", "center"),
                                          ("V", "paragraph", "posOffset", "-12000")):
            pos = OxmlElement("wp:position"+axis)
            pos.set("relativeFrom", ref)
            amount = OxmlElement("wp:"+element)
            amount.text = value
            pos.append(amount)
            anchor.append(pos)
        anchor.extend(list(inline))
        anchor.insert(3, OxmlElement("wp:wrapNone"))
        f = s.footer.paragraphs[0]
        f.add_run("— ")
        _split(f, " PAGE ")
        f.add_run(" —")
        layout = _recognize(doc)
        self.assertFalse(_render(layout).sections[0].first_page_header._element.xpath(".//w:drawing"))
        out = _render(layout, pic.getvalue())
        first = out.sections[0].first_page_header._element
        self.assertEqual(first.xpath("w:p/w:pPr/w:rPr/w:sz/@w:val"), ["18"])
        self.assertEqual(first.xpath(".//wp:anchor/wp:positionV/wp:posOffset/text()"), ["-12000"])
        self.assertEqual(first.xpath(".//wp:anchor/wp:positionH/wp:align/text()"), ["center"])
        self.assertEqual(out.sections[0].footer.paragraphs[0].text, "— 1 —")

    def test_wrapped_logo_keeps_anchor_and_space_with_or_without_configured_banner(self):
        from PIL import Image

        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        header = doc.sections[0].header.paragraphs[0]
        image = BytesIO()
        Image.new("RGB", (400, 100), "red").save(image, "PNG")
        anchor = header.add_run().add_picture(image, width=Pt(240), height=Pt(60))._inline
        anchor.tag = OxmlElement("wp:anchor").tag
        anchor.set("distT", "0")
        anchor.set("distB", "12700")
        for i, (axis, ref, value) in enumerate((("H", "column", "1190000"), ("V", "paragraph", "-152400"))):
            position = OxmlElement("wp:position"+axis)
            position.set("relativeFrom", ref)
            offset = OxmlElement("wp:posOffset")
            offset.text = value
            position.append(offset)
            anchor.insert(i, position)
        anchor.insert(3, OxmlElement("wp:wrapTopAndBottom"))
        layout = _recognize(doc)
        for logo in (None, image.getvalue()):
            out = _render(layout, logo)
            first = out.sections[0].header._element
            self.assertTrue(first.xpath(".//wp:anchor/wp:wrapTopAndBottom"))
            self.assertEqual(first.xpath(".//wp:anchor/wp:positionV/wp:posOffset/text()"), ["-152400"])
            self.assertEqual(first.xpath(".//wp:anchor/wp:positionH/wp:posOffset/text()"), ["1190000"])
            self.assertEqual(first.xpath(".//wp:anchor/@distB"), ["12700"])
            self.assertEqual(first.xpath(".//wp:anchor/@distT"), ["0"])
            self.assertEqual(bool(first.xpath(".//a:blip")), bool(logo))
            if logo:
                self.assertEqual(first.xpath(".//wp:anchor/wp:extent/@cy"), [str(Pt(60))])
            else:
                self.assertFalse(any("/media/" in part.partname for part in out.part.package.parts))

    def test_user_supplied_label_reflows_by_run_length_or_falls_back_to_one_slot(self):
        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        p = doc.sections[0].header.paragraphs[0]
        mark = OxmlElement("w:rPr")
        mark.append(OxmlElement("w:b"))
        p._p.get_or_add_pPr().append(mark)
        p.add_run("旧案")
        r = p.add_run("标题")
        r.font.size = Pt(8)
        r.bold = True
        offset = OxmlElement("w:position")
        offset.set(W+"val", "6")
        r._r.get_or_add_rPr().append(offset)
        layout = _recognize(doc)
        self.assertFalse(_render(layout).sections[0].header.paragraphs[0].text)
        layout["header_text"] = "新稿抬头"
        out = _render(layout).sections[0].header.paragraphs[0]
        self.assertEqual([r.text for r in out.runs], ["新稿", "抬头"])
        self.assertFalse(out.runs[0].bold)
        self.assertTrue(out.runs[1].bold)
        self.assertEqual(out.runs[1].font.size.pt, 8)
        self.assertEqual(out._p.xpath("w:r/w:rPr/w:position/@w:val"), ["6"])
        layout["header_text"] = "另外输入的较长标题"
        self.assertEqual(_render(layout).sections[0].header.paragraphs[0].text, layout["header_text"])

    def test_number_frame_and_modern_textbox_use_only_one_live_field(self):
        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        head = doc.sections[0].header.paragraphs[0]
        props = OxmlElement("w:framePr")
        for k, v in {"xAlign": "right", "y": "-15", "wrap": "around", "hAnchor": "margin",
                     "vAnchor": "text", "x": "旧案", "other": "旧案"}.items():
            props.set(W+k, v)
        head._p.get_or_add_pPr().append(props)
        _simple(head, " PAGE ")
        p = doc.sections[0].footer.paragraphs[0]
        r = p.add_run()
        r.font.size = Pt(9)
        r._r.append(ET.fromstring(f"""
            <mc:AlternateContent xmlns:w="{W[1:-1]}"
             xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
             xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
             xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
             <mc:Choice Requires="wps"><w:drawing><wp:anchor behindDoc="0">
               <wp:positionH relativeFrom="margin"><wp:align>center</wp:align></wp:positionH>
               <wp:positionV relativeFrom="paragraph"><wp:posOffset>-60480</wp:posOffset></wp:positionV>
               <wp:extent cx="1041400" cy="228600"/><wp:wrapNone/>
               <wps:wsp><wps:txbx><w:txbxContent><w:p>
                 <w:r><w:t>旧案</w:t></w:r><w:r><w:t>第</w:t></w:r>
                 <w:fldSimple w:instr="PAGE"/><w:r><w:t>页</w:t></w:r>
                 <w:fldSimple w:instr="INCLUDETEXT 旧案"/>
               </w:p></w:txbxContent></wps:txbx><wps:bodyPr wrap="none" lIns="635"
                 tIns="1270" rIns="旧案" bIns="3600000"/></wps:wsp>
             </wp:anchor></w:drawing></mc:Choice>
             <mc:Fallback><w:pict><w:txbxContent><w:p><w:fldSimple w:instr="PAGE"/>
             </w:p></w:txbxContent></w:pict></mc:Fallback>
            </mc:AlternateContent>"""))
        layout = _recognize(doc)
        layout["footer_text"] = "新填文字"
        out = _render(layout).sections[0]
        frame = out.header._element.xpath(".//w:framePr")[0]
        self.assertEqual(frame.get(W+"xAlign"), "right")
        self.assertEqual(frame.get(W+"y"), "-15")
        footer = out.footer._element
        self.assertEqual(footer.xpath(".//w:instrText/text()"), [" PAGE "])
        self.assertEqual(footer.xpath(".//w:t/text()"), ["第", "1", "页"])
        self.assertEqual(footer.xpath("w:p/w:pPr/w:rPr/w:sz/@w:val"), ["18"])
        self.assertEqual(footer.xpath(".//wp:positionV/wp:posOffset/text()"), ["-60480"])
        self.assertEqual(footer.xpath(".//wp:positionH/wp:align/text()"), ["center"])
        box = next(footer.iter("{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}bodyPr"))
        self.assertEqual([box.get(key) for key in ("lIns", "tIns", "rIns", "bIns")], ["635","1270","0","0"])
        # A template may resolve the Latin typeface while its East Asian
        # theme mapping is empty. Do not substitute a taller body typeface.
        style = layout["sample"]["page"]["furniture"]["footer"][0]["style"]
        style.update(ascii="Times New Roman", eastLocale="zh-CN")
        style.pop("eastAsia", None)
        footer = _render(layout).sections[0].footer._element
        self.assertEqual(footer.xpath("w:p/w:pPr/w:rPr/w:rFonts/@w:eastAsia"), [""])

        # A floating picture may also be anchored to this paragraph. Its
        # position and the page number both depend on the empty host's height.
        from PIL import Image
        from backend.word_sample_furniture import _position_shape
        doc.styles["Footer"].font.size = Pt(10.5)
        p._p.get_or_add_pPr().append(OxmlElement("w:rPr"))
        footer = _render(_recognize(doc)).sections[0].footer._element
        self.assertEqual(footer.xpath("w:p/w:pPr/w:rPr/w:sz/@w:val"), ["21"])
        self.assertEqual(footer.xpath("w:p/w:r/w:rPr/w:sz/@w:val"), ["18"])
        image = BytesIO()
        Image.new("RGB", (200, 40), "navy").save(image, "PNG")
        banner = p.add_run().add_picture(image, width=Pt(200))._inline
        _position_shape(banner, dict(HRef="column", H=12000, VRef="paragraph", V=-8400000, behind=False))
        footer = _render(_recognize(doc)).sections[0].footer._element
        self.assertEqual(footer.xpath("w:p/w:pPr/w:rPr/w:sz/@w:val"), ["21"])
        self.assertEqual(footer.xpath(".//wp:anchor/wp:positionV/wp:posOffset/text()"), ["-60480", "-8400000"])
        self.assertFalse(footer.xpath(".//wp:inline"))

    def test_legacy_textbox_requires_explicit_position_and_rebuilds_geometry_only(self):
        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        p = doc.sections[0].footer.paragraphs[0]
        for pos in ("mso-position-horizontal:center", "margin-left:188.5pt"):
            p.add_run()._r.append(ET.fromstring(f"""
              <w:pict xmlns:w="{W[1:-1]}" xmlns:v="urn:schemas-microsoft-com:vml">
               <v:shape id="旧案" style="position:absolute;width:12pt;height:120pt;{pos};
                   margin-top:-2.25pt;mso-position-horizontal-relative:margin;comment:旧案">
                <v:textbox><w:txbxContent><w:p><w:fldSimple w:instr="PAGE"/>
                </w:p></w:txbxContent></v:textbox>
               </v:shape></w:pict>"""))
        layout = _recognize(doc)
        footer = _render(layout).sections[0].footer._element
        self.assertEqual(footer.xpath(".//w:instrText/text()"), [" PAGE "])
        shapes = footer.findall(".//{urn:schemas-microsoft-com:vml}shape")
        self.assertEqual(len(shapes), 1)
        self.assertIn("margin-left:188.5", shapes[0].get("style"))
        self.assertIn("margin-top:-2.25", shapes[0].get("style"))

    def test_matching_wide_logo_keeps_crop_and_footer_media_is_never_copied(self):
        from PIL import Image

        doc = Document()
        doc.add_paragraph("法律意见书")
        doc.add_paragraph("旧案正文。")
        pic = BytesIO()
        Image.new("RGB", (500, 100), "red").save(pic, "PNG")
        sec = doc.sections[0]
        shape = sec.header.paragraphs[0].add_run().add_picture(pic, width=Pt(360), height=Pt(90))
        crop = OxmlElement("a:srcRect")
        crop.set("t", "-25000")
        shape._inline.graphic.graphicData.pic.blipFill.blip.addnext(crop)
        sec.footer.paragraphs[0].add_run().add_picture(pic, width=Pt(300))
        layout = _recognize(doc)
        blank = _render(layout)
        self.assertFalse(any("/media/" in part.partname for part in blank.part.package.parts))
        self.assertTrue(blank.sections[0].footer._element.xpath(".//wp:inline"))
        out = _render(layout, pic.getvalue()).sections[0]
        self.assertEqual(out.header._element.xpath(".//wp:extent/@cy"), [str(Pt(90))])
        self.assertEqual(out.header._element.xpath(".//a:srcRect/@t"), ["-25000"])
        self.assertFalse(out.footer._element.xpath(".//a:blip"))

    def test_untrusted_layout_revalidated(self):
        invalid = {"header": [{"style": {"raw": "旧案"}, "columns": [30000, 40000],
                               "runs": [{"field": "INCLUDETEXT"}, {"text": "旧案"},
                                        {"field": "PAGE", "switch": "旧案", "raw": "旧案"},
                                        {"logoWidth": -15}, {"position": "旧案"},
                                        {"text": " " * 1000}, {"text": " \u202e "}]}],
                   "pageNumber": {"start": "旧案", "fmt": "旧案", "chapStyle": 10, "chapSep": "旧案"}}
        self.assertEqual(validated_furniture(invalid), {"header": [{"style": {}, "runs": [{"field": "PAGE"}]}]})

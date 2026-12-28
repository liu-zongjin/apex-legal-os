"""Native list numbering on anonymous, freshly generated headings."""
import asyncio
from io import BytesIO
import json
import unittest

from docx import Document
from docx.shared import Pt
from lxml import etree as ET

from backend.ask_export_rendering import render_docx
from backend.word_sample import W, recognize
from backend.word_sample_numbering import apply_numbering, measure_numbering, validated_numbering


def source():
    return ET.fromstring(f"""<w:numbering xmlns:w="{W[1:-1]}">
      <w:abstractNum w:abstractNumId="71">
        <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="chineseCounting"/>
          <w:pStyle w:val="Heading1"/><w:suff w:val="nothing"/><w:lvlText w:val="第%1章"/>
          <w:rPr><w:rFonts w:eastAsia="黑体"/><w:b/><w:color w:val="224466"/>
          <w:sz w:val="36"/><w:vanish/><w:t>旧稿秘密</w:t></w:rPr></w:lvl>
        <w:lvl w:ilvl="1"><w:numFmt w:val="decimal"/><w:pStyle w:val="旧稿样式"/>
          <w:isLgl/><w:suff w:val="space"/><w:lvlText w:val="%1.%2"/></w:lvl>
        <w:lvl w:ilvl="2"><w:numFmt w:val="chineseCountingThousand"/>
          <w:suff w:val="tab"/><w:lvlText w:val="（%3）"/><w:lvlJc w:val="right"/>
          <w:pPr><w:tabs><w:tab w:val="num" w:pos="660"/></w:tabs>
          <w:ind w:left="660" w:hanging="420"/></w:pPr></w:lvl>
        <w:lvl w:ilvl="3"><w:numFmt w:val="decimal"/>
          <w:lvlText w:val="旧稿秘密 %4"/></w:lvl>
      </w:abstractNum>
      <w:num w:numId="41"><w:abstractNumId w:val="71"/>
        <w:lvlOverride w:ilvl="1"><w:startOverride w:val="2"/></w:lvlOverride></w:num>
    </w:numbering>""".encode())


def reference(tree):
    return measure_numbering(tree, {1: ("41", None), 2: ("41", None, "旧稿样式"),
                                    3: ("41", "2"), 4: ("41", "3")}, [])


class HeadingNumbers(unittest.TestCase):
    def test_automatic_list_from_styles_survives_recognition_and_export(self):
        doc = Document()
        doc.add_heading("法律意见书", 0)
        root = doc.part.numbering_part.element
        abstract, num = source()
        root.insert(0, abstract)
        root.append(num)
        for level in (1, 2, 3):
            p = doc.add_heading("旧稿副题", level)
            p.runs[0].font.size = Pt(18-level)
            p.style.element.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val = 41
        doc.add_paragraph("旧稿文字。")
        out = BytesIO()
        doc.save(out)
        layout = asyncio.run(recognize(out.getvalue()))["layout"]
        self.assertNotIn("旧稿", str(layout))
        data = dict(answer="# 法律意见书\n## 第一章 起因\n### 1.2 依据\n#### 细目\n新正文。", answer_only=True)
        saved = Document(BytesIO(render_docx(data, "custom", resolve_layout=lambda _: layout)))
        self.assertEqual([p.text for p in saved.paragraphs], ["法律意见书", "起因", "依据", "细目", "新正文。"])
        self.assertEqual(saved._element.xpath(".//w:numPr/w:ilvl/@w:val"), ["0", "1", "2"])
        numbers = saved.part.numbering_part.element
        sizes = numbers.xpath("w:abstractNum[last()]/w:lvl/w:rPr/w:sz/@w:val")
        self.assertEqual(sizes, ["36", "32", "30"])

    def test_new_numbering_sequence_and_toc_prefixes(self):
        numbers = reference(source())
        self.assertEqual(set(numbers), {"1", "2", "3"})
        self.assertNotIn("旧稿", json.dumps(numbers, ensure_ascii=False))
        doc = Document()
        headings = [(doc.add_heading("第一章 起因", 1), 1), (doc.add_heading("1.2 依据", 2), 2),
                    (doc.add_heading("细目", 3), 3), (doc.add_heading("说明", 3), 3),
                    (doc.add_heading("推论", 2), 2), (doc.add_heading("结论", 1), 1),
                    (doc.add_heading("小结", 2), 2), (doc.add_heading("备注", 3), 3)]
        headings[2][0].paragraph_format.first_line_indent = 0
        labels = apply_numbering(doc, headings, {"sample": {"headingNumbers": numbers}})
        self.assertEqual([labels[p._p] for p, _ in headings],
                         ["第一章", "1.2 ", "（一） ", "（二） ", "1.3 ", "第二章", "2.2 ", "（一） "])
        out = BytesIO()
        doc.save(out)
        saved = Document(out)
        self.assertEqual([p.text for p in saved.paragraphs],
                         ["起因", "依据", "细目", "说明", "推论", "结论", "小结", "备注"])
        props = [p._p.pPr.numPr for p in saved.paragraphs]
        self.assertEqual([n.ilvl.val for n in props], [0, 1, 2, 2, 1, 0, 1, 2])
        self.assertEqual(len({n.numId.val for n in props}), 1)
        root = saved.part.numbering_part.element
        abstract = root.num_having_numId(props[0].numId.val).abstractNumId.val
        pattern = f'w:abstractNum[@w:abstractNumId="{abstract}"]/'
        self.assertEqual(root.xpath(pattern + "w:lvl/w:start/@w:val"), ["1", "2", "1"])
        self.assertEqual(root.xpath(pattern + "w:lvl/w:rPr/w:color/@w:val"), ["224466"])
        self.assertEqual(root.xpath(pattern + "w:lvl/w:pPr/w:ind/@w:hanging"), ["420"])
        self.assertEqual(root.xpath(pattern + "w:lvl/w:pPr/w:tabs/w:tab/@w:pos"), ["660"])
        self.assertFalse(root.xpath(pattern + ".//w:vanish"))
        self.assertFalse(saved.paragraphs[2]._p.xpath("w:pPr/w:ind/@w:firstLine"))

    def test_nonsequential_or_incompatible_markers_preserve_whole_list(self):
        layout = {"sample": {"headingNumbers": reference(source())}}
        for text in ("第三章 保留", "1.5 旧顺序", "1.23 不能截断", "一、原编号", "（二）保留", "IV. 说明"):
            doc = Document()
            headings = [(doc.add_heading("第一章 总则", 1), 1), (doc.add_heading(text, 2), 2)]
            self.assertEqual(apply_numbering(doc, headings, layout), {})
            self.assertEqual([p.text for p in doc.paragraphs], ["第一章 总则", text])
            self.assertFalse(doc._element.xpath(".//w:numPr"))

    def test_validated_again_and_styled_runs_preserved(self):
        numbers = reference(source())
        numbers["1"].update(pattern="<unsafe>%1", raw="旧稿")
        numbers["2"]["format"] = "外部域"
        numbers["3"]["ind"].update(left=6000000, raw="旧稿")
        clean = validated_numbering(numbers)
        self.assertEqual(set(clean), {"3"})
        self.assertNotIn("left", clean["3"]["ind"])
        self.assertNotIn("旧稿", str(clean))
        doc = Document()
        p = doc.add_heading("", 3)
        p.add_run("（")
        p.add_run("一） 特别").bold = True
        p.add_run("说明").italic = True
        apply_numbering(doc, [(p, 3)], {"sample": {"headingNumbers": clean}})
        self.assertEqual(p.text, "特别说明")
        self.assertTrue(next(run for run in p.runs if run.text == "特别").bold)
        self.assertTrue(p.runs[-1].italic)

    def test_override_and_independent_lists(self):
        tree = source()
        override = tree.find(f'{W}num/{W}lvlOverride')
        level = ET.SubElement(override, W+"lvl", {W+"ilvl": "1"})
        ET.SubElement(level, W+"numFmt", {W+"val": "upperRoman"})
        ET.SubElement(level, W+"lvlText", {W+"val": "%2."})
        other = ET.SubElement(tree, W+"num", {W+"numId": "99"})
        ET.SubElement(other, W+"abstractNumId", {W+"val": "71"})
        numbers = measure_numbering(tree, {1: ("99", "0"), 2: ("41", "1")}, [])
        doc = Document()
        headings = [(doc.add_heading("第三章 结论", 1), 1), (doc.add_heading("意见", 2), 2)]
        labels = apply_numbering(doc, headings, {"sample": {"headingNumbers": numbers}})
        self.assertEqual(labels, {headings[1][0]._p: "II. "})
        self.assertEqual(headings[0][0].text, "第三章 结论")
        self.assertIsNone(headings[0][0]._p.pPr.numPr)

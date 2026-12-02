"""Round-trip the mapped Word parts with anonymous, synthetic templates."""

from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls
from lxml import etree
from PIL import Image

from backend.contract_word_template import analyze_docx, fill_docx, validate_docx, validate_mappings


FIELDS = {
    "case.title": {"label": "案件名称"},
    "client.name": {"label": "委托人", "patterns": ("甲方",)},
    "client.address": {"label": "委托人地址"},
    "firm.name": {"label": "律师事务所"},
    "firm.address": {"label": "律所地址"},
    "firm.logo": {"label": "律所标识"},
    "opponents.names": {"label": "对方当事人", "patterns": ("乙方",)},
    "engagement.fee_clause": {"label": "收费条款"},
    "engagement.scope": {"label": "委托事项"},
    "engagement.authorization.receive": {"label": "代收材料"},
}


def _tagged_checkbox(parent):
    holder = parse_xml(
        f'<w:sdt {nsdecls("w", "w14")}><w:sdtPr>'
        '<w:tag w:val="engagement.authorization.receive"/>'
        '<w14:checkbox><w14:checked w14:val="0"/><w14:checkedState w14:val="2611"/>'
        '<w14:uncheckedState w14:val="2610"/></w14:checkbox>'
        '</w:sdtPr><w:sdtContent><w:r><w:t>☐</w:t></w:r></w:sdtContent></w:sdt>'
    )
    parent.append(holder)


def _image(color):
    stream = BytesIO()
    Image.new("RGB", (32, 16), color).save(stream, format="PNG")
    stream.seek(0)
    return stream


class ContractWordTemplateTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "template.docx"

    def test_preserves_styles_tables_textboxes_headers_and_optional_controls(self):
        doc = Document()
        doc.sections[0].header.paragraphs[0].add_run("{{firm.logo}}　{{firm.name}}")
        doc.sections[0].footer.paragraphs[0].add_run("{{case.title}} · 固定页脚")
        paragraph = doc.add_paragraph()
        paragraph.add_run("甲方（委托人）：")
        paragraph.add_run("{{client.").bold = True
        paragraph.add_run("name}}")
        paragraph.add_run("　签章").italic = True
        doc.add_paragraph("地址：＿＿＿")
        doc.add_paragraph("乙方（受托人）：【律所名称】")
        doc.add_paragraph("地址：________")
        row = doc.add_table(rows=1, cols=2).rows[0]
        row.cells[0].text = "收费条款"
        row.cells[1].paragraphs[0].add_run("____").underline = True
        choices = doc.add_paragraph()
        _tagged_checkbox(choices._p)
        choices.add_run(" 代收材料；另约：{{新条目}}")
        doc.add_paragraph()._p.append(parse_xml(
            f'<w:r {nsdecls("w")} xmlns:v="urn:schemas-microsoft-com:vml">'
            '<w:pict><v:shape><v:textbox><w:txbxContent>'
            '<w:p><w:r><w:t>{{engagement.scope}}</w:t></w:r></w:p>'
            '</w:txbxContent></v:textbox></v:shape></w:pict></w:r>'
        ))
        doc.save(self.path)
        structure, mappings, _warnings = analyze_docx(self.path, FIELDS)
        self.assertEqual(structure["tables"], 1)
        self.assertTrue(any(item["locator"]["context"] == "文本框" for item in mappings))
        self.assertEqual(
            [item["semantic_key"] for item in mappings if item["token_text"] == "________"],
            ["firm.address"],
        )
        unknown = next(item for item in mappings if item["token_text"] == "{{新条目}}")
        self.assertFalse(unknown["confirmed"])
        normalized = validate_mappings(self.path, mappings, FIELDS)
        values = {
            "case.title": "匿名案件",
            "client.name": "匿名甲方",
            "client.address": "甲方地址",
            "firm.name": "示例事务所",
            "firm.address": "乙方地址",
            "engagement.fee_clause": "基础费\n支付期限",
            "engagement.scope": "调解及诉讼",
            "engagement.authorization.receive": "true",
        }
        content, missing = fill_docx(self.path, normalized, values, logo=_image("green").getvalue())
        self.assertEqual(missing, [])
        filled = Document(BytesIO(content))
        self.assertEqual(filled.paragraphs[0].text, "甲方（委托人）：匿名甲方　签章")
        self.assertTrue(any(run.bold and "匿名甲方" in run.text for run in filled.paragraphs[0].runs))
        self.assertTrue(filled.paragraphs[0].runs[-1].italic)
        self.assertEqual(filled.paragraphs[1].text, "地址：甲方地址")
        self.assertEqual(filled.paragraphs[3].text, "地址：乙方地址")
        fee = filled.tables[0].cell(0, 1).paragraphs[0]
        self.assertEqual(fee.text, "基础费\n支付期限")
        self.assertTrue(fee.runs[0].underline)
        self.assertIn("示例事务所", filled.sections[0].header.paragraphs[0].text)
        self.assertEqual(filled.sections[0].footer.paragraphs[0].text, "匿名案件 · 固定页脚")
        with ZipFile(self.path) as original, ZipFile(BytesIO(content)) as result:
            self.assertEqual(original.read("word/styles.xml"), result.read("word/styles.xml"))
            self.assertEqual(original.read("word/numbering.xml"), result.read("word/numbering.xml"))
            self.assertIn("docProps/thumbnail.jpeg", original.namelist())
            self.assertNotIn("docProps/thumbnail.jpeg", result.namelist())
            self.assertNotIn(b"metadata/thumbnail", result.read("_rels/.rels"))
            self.assertIn("word/media/stella-contract-logo.png", result.namelist())
            body = result.read("word/document.xml").decode()
            self.assertIn('w14:checked w14:val="1"', body)
            self.assertIn("调解及诉讼", body)
            self.assertIn("{{新条目}}", body)

    def test_fixed_samples_need_confirmation_and_targets_cannot_overlap(self):
        doc = Document()
        doc.add_paragraph("甲方：原名")
        doc.add_paragraph("收费条款")
        doc.add_paragraph("本案固定收费，原约定保持有效。")
        doc.add_paragraph("{{engagement.scope}}")
        doc.add_paragraph("用作签字位置")
        doc.save(self.path)
        structure, mappings, warnings = analyze_docx(self.path, FIELDS)
        client, fee, scope = mappings
        self.assertEqual((client["semantic_key"], fee["semantic_key"]), ("client.name", "engagement.fee_clause"))
        self.assertFalse(client["confirmed"])
        self.assertFalse(fee["confirmed"])
        self.assertTrue(warnings)
        duplicate = deepcopy(scope)
        duplicate["semantic_key"] = "case.title"
        with self.assertRaisesRegex(ValueError, "重叠"):
            validate_mappings(self.path, [scope, duplicate], FIELDS)
        client["confirmed"] = True
        append = {
            "semantic_key": "firm.name", "locator": structure["paragraphs"][4]["locator"],
            "fill_type": "insert_text", "confirmed": True,
        }
        validated = validate_mappings(self.path, [client, fee, scope, append], FIELDS)
        content, _missing = fill_docx(self.path, validated, {
            "client.name": "新委托人", "engagement.fee_clause": "新条款", "firm.name": "匿名律所",
        })
        filled = Document(BytesIO(content))
        self.assertEqual(filled.paragraphs[0].text, "甲方：新委托人")
        self.assertEqual(filled.paragraphs[2].text, "本案固定收费，原约定保持有效。")
        self.assertEqual(filled.paragraphs[3].text, "")
        self.assertEqual(filled.paragraphs[4].text, "用作签字位置匿名律所")

    def test_only_mapped_logo_is_replaced_or_removed(self):
        doc = Document()
        header = doc.sections[0].header
        logo = header.paragraphs[0].add_run().add_picture(_image("red"))
        logo._inline.docPr.set("descr", "律所标识")
        header.add_paragraph().add_run().add_picture(_image("blue"))
        doc.save(self.path)
        _structure, mappings, _warnings = analyze_docx(self.path, FIELDS)
        self.assertEqual([(item["semantic_key"], item["confirmed"]) for item in mappings], [
            ("firm.logo", True), ("", False),
        ])
        content, _missing = fill_docx(self.path, mappings, {})
        with ZipFile(BytesIO(content)) as result:
            header_xml = etree.fromstring(result.read("word/header1.xml"))
            self.assertEqual(len(header_xml.xpath(".//*[local-name()='drawing']")), 1)
            self.assertNotIn("word/media/image1.png", result.namelist())
            self.assertEqual(result.read("word/media/image2.png"), _image("blue").getvalue())
        content, _missing = fill_docx(self.path, mappings, {}, logo=_image("green").getvalue())
        with ZipFile(BytesIO(content)) as result:
            header_xml = etree.fromstring(result.read("word/header1.xml"))
            self.assertEqual(len(header_xml.xpath(".//*[local-name()='drawing']")), 2)
            logo = Image.open(BytesIO(result.read("word/media/stella-contract-logo.png")))
            self.assertEqual(logo.convert("RGBA").getpixel((0, 0)), (0, 128, 0, 255))
            self.assertNotIn("word/media/image1.png", result.namelist())

    def test_replacing_logo_keeps_picture_bytes_referenced_elsewhere(self):
        doc = Document()
        header = doc.sections[0].header.paragraphs[0]
        first = header.add_run().add_picture(_image("red"))
        first._inline.docPr.set("descr", "律所标识")
        header.add_run().add_picture(_image("red"))
        doc.add_paragraph().add_run().add_picture(_image("red"))
        doc.save(self.path)
        _, mappings, _ = analyze_docx(self.path, FIELDS)
        for logo in (None, _image("green").getvalue()):
            with self.subTest(logo_added=logo is not None):
                content, _ = fill_docx(self.path, mappings, {}, logo=logo)
                filled = Document(BytesIO(content))
                self.assertEqual(len(filled.inline_shapes), 1)
                with ZipFile(BytesIO(content)) as result:
                    self.assertEqual(result.read("word/media/image1.png"), _image("red").getvalue())

    def test_replacing_logo_preserves_word_alternate_picture_formats(self):
        doc = Document()
        run = doc.add_paragraph().add_run()
        original = run.add_picture(_image("red"))
        original._inline.docPr.set("descr", "律所标识")
        alternative = run.add_picture(_image("blue"))
        alternate = parse_xml(
            '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
            'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
            '<mc:Choice Requires="wp"/><mc:Fallback/></mc:AlternateContent>'
        )
        run._r.append(alternate)
        alternate[0].append(original._inline.getparent())
        alternate[1].append(alternative._inline.getparent())
        doc.save(self.path)

        _, mappings, _ = analyze_docx(self.path, FIELDS)
        self.assertEqual([(item["semantic_key"], item["confirmed"]) for item in mappings], [("firm.logo", True)])
        output, _ = fill_docx(self.path, mappings, {}, logo=_image("green").getvalue())
        with ZipFile(BytesIO(output)) as result:
            root = etree.fromstring(result.read("word/document.xml"))
            representation = root.xpath(".//*[local-name()='AlternateContent']")[0]
            embedded = representation.xpath(".//*[local-name()='blip']/@*[local-name()='embed']")
            self.assertEqual(embedded, ["rIdStellaContractLogo", "rIdStellaContractLogo"])
            previous = {_image("red").getvalue(), _image("blue").getvalue()}
            self.assertFalse(previous.intersection(result.read(name) for name in result.namelist()))

    def test_line_break_cannot_create_an_automatic_placeholder(self):
        doc = Document()
        content = doc.add_paragraph()
        content.add_run("{{client.").add_break()
        content.add_run("name}}")
        content.add_run("　{{firm.").italic = True
        content.add_run("name}}")
        doc.save(self.path)

        _, mappings, _ = analyze_docx(self.path, FIELDS)
        self.assertEqual([mapping["semantic_key"] for mapping in mappings], ["firm.name"])
        result, _ = fill_docx(self.path, mappings, {"client.name": "示例委托人", "firm.name": "示例律所"})
        self.assertEqual(Document(BytesIO(result)).paragraphs[0].text, "{{client.\nname}}　示例律所")

    def test_party_address_does_not_inherit_role_across_another_party(self):
        doc = Document()
        doc.add_paragraph("甲方：{{client.name}}")
        doc.add_paragraph("地址：____")
        doc.add_paragraph("对方当事人：{{opponents.names}}")
        doc.add_paragraph("地址：____")
        doc.add_paragraph("甲方：{{client.name}}；乙方：{{firm.name}}")
        doc.add_paragraph("地址：____")
        doc.save(self.path)

        _, mappings, _ = analyze_docx(self.path, FIELDS)
        addresses = [item for item in mappings if item["token_text"] == "____"]
        self.assertEqual([(item["semantic_key"], item["confirmed"]) for item in addresses], [
            ("client.address", True), ("", False), ("", False),
        ])

    def test_accepts_full_resolution_logo_from_appearance(self):
        doc = Document()
        doc.add_paragraph("{{firm.logo}}")
        doc.save(self.path)
        _structure, mappings, _warnings = analyze_docx(self.path, FIELDS)
        stream = BytesIO()
        Image.new("RGBA", (4096, 4096)).save(stream, format="PNG")
        logo = stream.getvalue()
        content, _missing = fill_docx(self.path, mappings, {}, logo=logo)
        with ZipFile(BytesIO(content)) as result:
            self.assertEqual(result.read("word/media/stella-contract-logo.png"), logo)

    def test_refuses_installer_or_external_content(self):
        doc = Document()
        field = OxmlElement("w:instrText")
        field.text = " INCLUDETEXT exter"
        doc.add_paragraph().add_run()._r.append(field)
        doc.save(self.path)
        with self.assertRaisesRegex(ValueError, "外部内容"):
            validate_docx(self.path)
        clean = Document()
        clean.add_paragraph("普通模板")
        clean.save(self.path)
        with ZipFile(self.path) as source:
            parts = {name: source.read(name) for name in source.namelist()}
        parts["word/_rels/document.xml.rels"] = parts["word/_rels/document.xml.rels"].replace(
            b"</Relationships>",
            b'<Relationship Id="rIdBad" Type="urn:image" Target="https://example.invalid/image" '
            b'TargetMode="External"/></Relationships>',
        )
        with ZipFile(self.path, "w", ZIP_DEFLATED) as target:
            for name, data in parts.items():
                target.writestr(name, data)
        with self.assertRaisesRegex(ValueError, "外部文件"):
            validate_docx(self.path)

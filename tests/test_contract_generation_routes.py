"""Round-trip contracts through local settings, preview and case-folder archive."""
import base64
import json
import sqlite3
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Inches, Pt
from fastapi import FastAPI
from fastapi.testclient import TestClient
from lxml import html as html_parser
from PIL import Image

from backend import case_automation as contracts, contract_word_template as word
from backend.appearance import register_appearance_routes
from backend.business_profile import KEY as BUSINESS_KEY
from backend.contract_builtin import BUNDLED_CONTRACT, LOCAL_CONTRACT_NAME, builtin_contract_template
from backend.contract_document import render_reading_preview


def test_reading_preview_shows_content_controls_and_inline_text(tmp_path):
    document = Document()
    document.sections[0].different_first_page_header_footer = True
    document.sections[0].header.paragraphs[0].text = "后续正文页眉"
    document.sections[0].first_page_header.paragraphs[0].text = "首页页眉"
    document.sections[0].even_page_header.paragraphs[0].text = "未启用的偶数页页眉"
    paragraph = document.add_paragraph("委托人：")
    control = OxmlElement("w:sdt")
    content = OxmlElement("w:sdtContent")
    control.append(content)
    content.append(paragraph.add_run("示例委托人")._r)
    paragraph._p.append(control)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.append(paragraph.add_run("<示例链接文字>")._r)
    paragraph._p.append(hyperlink)
    paragraph.add_run("带下划线字段").underline = True
    block = OxmlElement("w:sdt")
    block_content = OxmlElement("w:sdtContent")
    block.append(block_content)
    line = document.add_paragraph("可选收费条款")
    line._p.addprevious(block)
    block_content.append(line._p)
    document.add_section().different_first_page_header_footer = False
    document.add_paragraph("后续正文段落")
    output = tmp_path / "preview.docx"
    document.save(output)
    html = render_reading_preview(output).read_text()
    for text in ("首页页眉", "委托人：示例委托人", "&lt;示例链接文字&gt;", "<u>带下划线字段</u>", "可选收费条款"):
        assert text in html
    assert "未启用的偶数页页眉" not in html
    assert html.index("首页页眉") < html.index("可选收费条款") < html.index("后续正文段落")
    assert "后续正文页眉" not in html[:html.index("可选收费条款")]


def _fidelity_word(path):
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Inches(7.5), Inches(10)
    section.top_margin, section.right_margin = Inches(.8), Inches(.6)
    section.bottom_margin, section.left_margin = Inches(.9), Inches(1.05)
    section.different_first_page_header_footer = True
    section.first_page_header.paragraphs[0].text = "COVER HEADER"
    section.header.paragraphs[0].text = "BODY HEADER"

    logo = BytesIO()
    Image.new("RGB", (48, 16), "teal").save(logo, "PNG")
    logo.seek(0)
    section.first_page_header.paragraphs[0].add_run().add_picture(logo, width=Inches(.75))
    document.add_paragraph("CONTRACT COVER", style="Title")
    document.add_page_break()
    paragraph = document.add_paragraph("CUSTOM TERMS")
    paragraph.paragraph_format.first_line_indent = Pt(18)
    paragraph.paragraph_format.line_spacing = Pt(23)
    paragraph.paragraph_format.space_after = Pt(9)
    paragraph.runs[0].font.size = Pt(16)
    table = document.add_table(rows=3, cols=3)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "案号：{{case.number}}"
    table.cell(0, 2).text = "OTHER COLUMN"
    table.cell(1, 0).merge(table.cell(2, 0)).text = "VERTICAL MERGE"
    alternative = (
        '<w:r><w:pict><v:rect style="width:90pt;height:18pt"><v:textbox><w:txbxContent>'
        '<w:p><w:r><w:t>TEXTBOX NOTE</w:t></w:r></w:p>'
        '</w:txbxContent></v:textbox></v:rect></w:pict></w:r>'
    )
    document.add_paragraph()._p.append(parse_xml(
        f'<mc:AlternateContent {nsdecls("w")} '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        f'<mc:Choice Requires="wps">{alternative}</mc:Choice>'
        f'<mc:Fallback>{alternative}</mc:Fallback></mc:AlternateContent>'
    ))
    document.save(path)
    _, mappings, _ = word.analyze_docx(path, contracts.SEMANTIC_FIELDS)
    values = {"case.number": "SAMPLE-CASE-2026"}
    generated, _ = word.fill_docx(path, mappings, values)
    path.write_bytes(generated)
    return path


def test_reading_preview_preserves_custom_page_layout_and_word_objects(tmp_path):
    path = _fidelity_word(tmp_path / "custom.docx")
    document = Document(path)
    assert document.tables[0].cell(0, 0).text == "案号：SAMPLE-CASE-2026"
    reading = html_parser.fromstring(render_reading_preview(path).read_text(encoding="utf-8"))
    first, second = reading.xpath("//article[contains(concat(' ', @class, ' '), ' word-page ')]")

    def style(node):
        return {key.strip(): value.strip() for key, value in (
            declaration.split(":", 1) for declaration in node.get("style", "").split(";") if ":" in declaration
        )}

    assert style(first)["width"] == "540pt"
    assert style(first)["min-height"] == "720pt"
    assert style(first)["padding"].split() == ["57.6pt", "43.2pt", "64.8pt", "75.6pt"]
    assert "COVER HEADER" in first.text_content() and "BODY HEADER" not in first.text_content()
    assert "CONTRACT COVER" in first.text_content() and "CUSTOM TERMS" in second.text_content()
    assert "BODY HEADER" in second.text_content() and "COVER HEADER" not in second.text_content()
    logo, = reading.xpath("//img")
    assert style(logo)["width"] == "54pt" and style(logo)["height"] == "18pt"
    rows = second.xpath(".//table[1]//tr")
    assert len(rows[0].xpath("./td")) == 2
    assert rows[0].xpath("./td[@colspan='2']")[0].text_content() == "案号：SAMPLE-CASE-2026"
    assert rows[1].xpath("./td[@rowspan='2']")[0].text_content() == "VERTICAL MERGE"
    assert second.text_content().count("TEXTBOX NOTE") == 1
    terms, = second.xpath(".//p[normalize-space(.) = 'CUSTOM TERMS']")
    assert style(terms)["text-indent"] == "18pt" and style(terms)["line-height"] == "23pt"


def test_contract_focus_targets_requested_clauses_in_both_previews(tmp_path, monkeypatch):
    import fitz

    obligation = "甲方应向乙方支付律师代理费和工作费用。"
    generic_lawyer = "代理律师应当遵循本条规定。"
    matter = "第一条 委托代理事项"
    court = "3.受理机关：样例法院；案号：样例案号"
    scope = "5.具体委托代理事项：代为办理样例委托事项。"
    appointment = "（一）乙方委派样例律师律师团队作为上述案件中甲方的委托代理人。"
    heading = "第五条  律师代理费收款方案、账号及发票"
    page_lines = ((obligation, generic_lawyer, matter), (court, scope, appointment, heading))
    values = {"engagement.lawyers": "样例律师、另一示例律师", "case.number": "样例案号"}
    path = tmp_path / "focus.docx"
    doc = Document()
    for index, lines in enumerate(page_lines):
        if index:
            doc.add_page_break()
        for content in lines:
            doc.add_paragraph(content)
    doc.save(path)
    for anchors in ({}, values):
        reading = html_parser.fromstring(render_reading_preview(path, anchors=anchors).read_text(encoding="utf-8"))
        anchored_text = {
            key: node.text_content()
            for node in reading.xpath("//*[@data-contract-section]")
            for key in node.get("data-contract-section").split()
        }
        assert {key: anchored_text.get(key) for key in (
            "matter", "case-number", "matter-court", "matter-scope", "lawyer", "fee",
        )} == {
            "matter": matter, "case-number": court, "matter-court": court,
            "matter-scope": scope, "lawyer": appointment, "fee": heading,
        }

    pdf = path.with_suffix(".pdf")
    with fitz.open() as pages:
        for lines in page_lines:
            page = pages.new_page()
            for index, content in enumerate(lines):
                page.insert_text((40, 60 + index * 18), content, fontname="china-s")
        pages.save(pdf)
    monkeypatch.setattr(contracts, "_render_contract_pdf", lambda _: pdf)
    paginated = contracts._render_contract_exact_html(path, anchors=values).read_text()
    first, second = paginated.split('class="contract-rendered-page">')[1:3]
    for section in ("case-number", "matter-scope", "lawyer", "fee"):
        assert f'data-contract-section="{section}"' not in first
        assert f'data-contract-section="{section}"' in second


def test_built_in_cover_requires_matching_brand_and_scope_has_its_own_paragraph(tmp_path):
    private_name = "样例封面律师事务所"
    private_marker = "样例封面专属文字"
    private = word._WordTemplate(BUNDLED_CONTRACT)
    for index, text in ((1, private_marker), (38, f"乙方：{private_name}")):
        paragraph = private.paragraphs[word.MAIN][index]
        word._replace_span(paragraph, word._nodes(paragraph), 0, len(word._text(paragraph)), word._text_elements(text))
    private.changed.add(word.MAIN)
    (tmp_path / LOCAL_CONTRACT_NAME).write_bytes(private.write())

    for firm, cover in ((private_name, True), ("其他样例律师事务所", False), ("", False)):
        source, mappings, values, _digest, transform = builtin_contract_template(tmp_path, {
            "firm.name": firm,
            "engagement.matter_label": "事项",
            "engagement.scope": "代为处理第一项内容。\n代为处理第二项内容。",
            "case.subject_amount": "样例标的额",
        }, {})
        content, missing = word.fill_docx(source, mappings, values, transform=transform)
        assert missing == []
        doc = Document(BytesIO(content))
        text = [paragraph.text for paragraph in doc.paragraphs]
        assert (private_marker in text) is cover
        assert len(doc.sections) == (2 if cover else 1)
        assert "在下列事项中" in "\n".join(text)
        assert any(line.startswith("2.事项类型：") for line in text)
        amount = next(index for index, line in enumerate(text) if line.startswith("4.涉及标的："))
        assert text[amount].strip() == "4.涉及标的：样例标的额"
        assert text[amount + 1] == "5.具体委托代理事项：代为处理第一项内容。\n代为处理第二项内容。"
        if not cover:
            assert text[0] == "民事委托代理合同"
            with ZipFile(BytesIO(content)) as output:
                assert "word/media/image1.png" not in output.namelist()
                assert private_name.encode() not in output.read(word.MAIN)


def test_small_word_template_upload_checks_contents_and_reports_format_separately(tmp_path, monkeypatch):
    def get_db():
        conn = sqlite3.connect(tmp_path / "case.db")
        conn.row_factory = sqlite3.Row
        return conn

    monkeypatch.setattr(contracts, "TEMPLATE_DIR", tmp_path / "templates")
    monkeypatch.setattr(contracts, "PREVIEW_DIR", tmp_path / "previews")
    monkeypatch.setenv("CASE_BINDING_VERIFICATION_DISABLED", "1")
    app = FastAPI()
    contracts.register_case_automation_routes(app, get_db)
    template = Document()
    template.add_paragraph("委托人：{{client.name}}")
    template.add_table(rows=1, cols=1).cell(0, 0).text = "自定义合同版式"
    buffer = BytesIO()
    template.save(buffer)

    with TestClient(app) as client:
        path = "/api/contract-templates"
        filename = "匿名样例．ＤＯＣＸ"
        uploaded = client.post(path, files={"file": (filename, buffer.getvalue(), "application/octet-stream")})
        assert uploaded.status_code == 200, uploaded.text
        assert uploaded.json()["name"] == "匿名样例"
        assert uploaded.json()["original_filename"] == filename
        review = f"{path}/{uploaded.json()['id']}"
        fields = client.post(review + "/analyze").json()["mappings"]
        result = client.post(review + "/preview?format=docx", json={
            "items": fields, "values": {"client.name": "匿名公司"},
        })
        assert result.status_code == 200, result.text
        filled = Document(BytesIO(result.content))
        assert filled.paragraphs[0].text == "委托人：匿名公司"
        assert filled.tables[0].cell(0, 0).text == "自定义合同版式"

        for invalid_name, content, reason in (
            ("匿名样例.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "旧版 Office"),
            ("破损文件.docx", b"sample plain text", "有效的 DOCX"),
            ("空白文件.docx", b"", "文件为空"),
        ):
            invalid = client.post(path, files={"file": (invalid_name, content)})
            assert invalid.status_code == 400
            assert reason in invalid.json()["detail"]
            assert "20 MB" not in invalid.json()["detail"]

        monkeypatch.setattr(contracts, "MAX_TEMPLATE_BYTES", 10)
        oversized = client.post(path, files={"file": ("过大文件.docx", buffer.getvalue())})
        assert oversized.status_code == 413
        assert "20 MB" in oversized.json()["detail"]
        assert len(list((tmp_path / "templates").glob("*.docx"))) == 1


def test_default_template_branding_and_preview_archive(tmp_path, monkeypatch):
    database = tmp_path / "case.db"

    def get_db():
        conn = sqlite3.connect(database)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    with get_db() as conn:
        conn.executescript("""
        CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY, title TEXT, current_stage TEXT, case_type TEXT);
        INSERT INTO case_manager_cases VALUES(1,'匿名合同查验案件','一审','示例纠纷');
        CREATE TABLE case_manager_clients(id INTEGER PRIMARY KEY, client_type TEXT, identity_code TEXT, address TEXT,
            legal_representative TEXT, phone TEXT, legal_representative_title TEXT, contact_person TEXT);
        CREATE TABLE case_manager_parties(id INTEGER PRIMARY KEY, case_id INTEGER, sort_order INTEGER,
            client_id INTEGER, party_group TEXT, name TEXT, credit_code TEXT, role TEXT);
        INSERT INTO case_manager_parties VALUES(1,1,0,NULL,'client','匿名测试委托人','SAMPLE','被告');
        CREATE TABLE case_manager_case_numbers(id INTEGER PRIMARY KEY, case_id INTEGER, sort_order INTEGER,
            number_type TEXT, case_no TEXT, court TEXT);
        INSERT INTO case_manager_case_numbers VALUES(1,1,0,'一审','2026样例1号','示例法院');
        INSERT INTO case_manager_case_numbers VALUES(2,1,1,'','占位案号','占位机构');
        CREATE TABLE suohan_lawyers(id INTEGER PRIMARY KEY,name TEXT,phone TEXT);
        INSERT INTO suohan_lawyers VALUES(1,'示例代理律师','020-00000000');
        CREATE TABLE suohan_stages(id INTEGER PRIMARY KEY,name TEXT);
        CREATE TABLE suohan_courts(id INTEGER PRIMARY KEY,name TEXT,province TEXT,city TEXT);
        CREATE TABLE power_attorney_authority_templates(entrust_type TEXT,authorities_json TEXT);
        """)
    monkeypatch.setattr(contracts, "TEMPLATE_DIR", tmp_path / "templates")
    monkeypatch.setattr(contracts, "PREVIEW_DIR", tmp_path / "previews")

    def converter_unavailable(*_):
        raise OSError("No document converter")

    monkeypatch.setattr(contracts, "_render_contract_exact_html", converter_unavailable)
    monkeypatch.setenv("CASE_BINDING_VERIFICATION_DISABLED", "1")
    app = FastAPI()
    contracts.register_case_automation_routes(app, get_db)
    register_appearance_routes(app, get_db)
    with get_db() as conn:
        conn.execute("INSERT INTO app_preferences VALUES(?,?,?)", (
            BUSINESS_KEY, json.dumps({"firm": {"bank": "旧配置样例银行", "account": "TEST-ACCOUNT"}}), "fixture",
        ))
    root = tmp_path / "case_folder"
    root.mkdir()
    contracts.bind_case_folder(get_db, 1, str(root), root, root.stat())
    image = BytesIO()
    Image.new("RGBA", (8, 4), (20, 100, 140, 255)).save(image, "PNG")
    logo = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()

    with TestClient(app) as client:
        case = "/api/case-manager/cases/1"
        settings = "/api/contract-templates"
        assert client.get("/api/appearance").json()["firm_bank"] == "旧配置样例银行"
        assert client.put("/api/appearance", json={
            "firm_name": "测试律所", "firm_logo": logo, "firm_bank": "", "firm_account": "NEW-TEST-ACCOUNT",
        }).status_code == 200
        state = client.get(case + "/contract-profile").json()
        assert state["default_template"]["kind"] == "builtin"
        assert state["context"]["case"]["number"] == "2026样例1号"
        assert state["context"]["suggested_entrust_type"] == "defendant"
        with get_db() as conn:
            conn.execute("INSERT INTO case_manager_case_numbers VALUES(3,1,2,'执行','2026样例执1号','示例执行法院')")
            conn.execute("INSERT INTO case_manager_case_numbers VALUES(4,1,3,'执行异议','2026样例执异1号','示例异议法院')")
        for stage, expected in (("执行", "2026样例执1号"), ("强制执行", "2026样例执1号"), ("二审", "")):
            preview = client.post(case + "/contracts/preview", json={"profile": {"representation_stage": stage}}).json()
            assert preview["values"]["case.number"] == expected
            assert preview["values"]["engagement.entrust_type"] == ""
        builtin = client.post(case + "/contracts/preview", json={"profile": {
            "lawyers": [{"name": "示例代理律师"}], "authority_lines": ["代为答辩。"],
            "fee_plan": "staged_fixed", "fee_config": {"stage_fees": [
                {"stage": "一审", "amount": "1000"}, {"stage": "执行", "amount": "800"},
            ]}, "fee_amount": "1000", "firm": {"name": "历史覆盖值"},
            "custom_values": {
                "case.number": "手动样例案号", "client.identity_code": "MANUAL-ID",
                "client.legal_representative": "匿名代表人", "client.legal_representative_title": "经理",
                "client.address": "匿名送达地址", "client.phone": "000-00000000",
            },
        }})
        assert builtin.status_code == 200, builtin.text
        result = builtin.json()
        assert result["renderer"] == "approximate"
        assert result["can_export"], result["missing"]
        assert "执行代理费为800元" in result["values"]["engagement.fee_clause"]
        assert result["values"]["engagement.fee_amount"] == ""
        assert result["values"]["firm.name"] == "测试律所"
        assert result["values"]["firm.bank"] == ""
        assert result["values"]["firm.account"] == "NEW-TEST-ACCOUNT"
        assert 'src="data:image/png;base64,' in client.get(result["html_url"]).text
        builtin_word = client.get(result["download_url"]).content
        builtin_text = "\n".join(p.text for p in Document(BytesIO(builtin_word)).paragraphs)
        for text in ("案号：手动样例案号", "统一社会信用代码：MANUAL-ID", "法定代表人：匿名代表人（经理）",
                     "送达地址：匿名送达地址", "联系电话：000-00000000"):
            assert text in builtin_text
        assert all(f"第{ordinal}条" in builtin_text for ordinal in "一二三四五六七八九十")
        assert "第十一条" in builtin_text
        assert "诉讼、仲裁及刑事案件辩护代理合同告知书" in builtin_text
        staged_clause = builtin_text.split("（一）收费方案", 1)[1].split("（二）收款账号", 1)[0]
        assert "一审代理费人民币1000元" in staged_clause
        assert "执行代理费人民币800元" in staged_clause
        assert "二审代理费" not in staged_clause
        assert "本合同仅适用" not in staged_clause
        assert all(f"方案{label}" not in staged_clause for label in "ABCD")
        with ZipFile(BUNDLED_CONTRACT) as source, ZipFile(BytesIO(builtin_word)) as filled:
            for part in ("word/styles.xml", "word/settings.xml", "word/footer1.xml"):
                assert source.read(part) == filled.read(part)
            assert b"NUMPAGES" in filled.read("word/footer3.xml")
        fee_profile = {"lawyers": [{"name": "示例代理律师"}], "authority_lines": ["代为答辩。"]}
        for plan, config, expected in (
            ("fixed", {"base_amount": "  "}, ["固定律师费"]),
            ("pure_risk", {"risk_method": "reduction_rate", "rate": "15"}, []),
            ("pure_risk", {"risk_method": "recovery_tiered", "tiers": [{"threshold": "5万元", "rate": "10％"}]}, []),
            ("base_risk", {"base_amount": "1000", "risk_method": "success_fixed", "success_amount": "2500"}, []),
            ("recovery_tiered", {"base_amount": "1000", "tiers": [{"upper": "20", "rate": "5"},
                                                               {"lower": "10", "rate": "12"}]}, ["回款费率档位区间重叠"]),
        ):
            response = client.post(case + "/contracts/preview", json={"profile": {
                **fee_profile, "fee_plan": plan, "fee_config": config,
            }}).json()
            assert response["missing"] == expected
            if config.get("risk_method") == "recovery_tiered":
                assert response["values"]["engagement.fee_risk_items"] == "实际回款达到5万元时按10%计收"

        for plan, config, expected_text in (
            ("fixed", {"base_amount": "1000"}, "本次法律服务为人民币"),
            ("base_risk", {"base_amount": "1000", "rate": "5", "success_amount_wan": "3"}, "最终承担金额之差额部分的5%"),
            ("recovery_tiered", {"base_amount": "1000", "tiers": [{"upper": "20", "rate": "5"}]},
             "回款金额不足 20 万元的部分，按 5% 计收风险代理费。"),
        ):
            response = client.post(case + "/contracts/preview", json={"profile": {
                **fee_profile, "fee_plan": plan, "fee_config": config,
            }}).json()
            content = client.get(response["download_url"]).content
            paragraphs = "\n".join(p.text for p in Document(BytesIO(content)).paragraphs)
            clause = paragraphs.split("（一）收费方案", 1)[1].split("（二）收款账号", 1)[0]
            assert expected_text in clause
            assert "本合同仅适用" not in clause and "不适用" not in clause
            assert all(f"方案{label}" not in clause for label in "ABCD")

        template = Document()
        template.sections[0].header.paragraphs[0].text = "{{firm.logo}}"
        template.add_paragraph("甲方：{{client.name}}")
        template.add_paragraph("乙方：{{乙方}}")
        paragraph = template.add_paragraph("案号：")
        paragraph.add_run("{{case.").bold = True
        paragraph.add_run("number}}")
        template.add_paragraph("由双方另行确认的原文。")
        buffer = BytesIO()
        template.save(buffer)
        response = client.post(settings, params={"name": "默认 Word 样例"}, files={
            "file": ("draft.docx", buffer.getvalue(),
                     "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        })
        assert response.status_code == 200, response.text
        template_id = response.json()["id"]
        review_path = f"{settings}/{template_id}"
        reviewed = client.post(review_path + "/analyze").json()
        assert client.get(settings + "/default").json()["default_template"]["kind"] == "builtin"
        sample_url = review_path + "/preview"
        assert client.post(sample_url + "?format=docx", json={}).content == buffer.getvalue()
        sample_request = {"items": reviewed["mappings"], "values": {"client.name": "映射示例公司"}}
        sample_word = client.post(sample_url + "?format=docx", json=sample_request)
        assert sample_word.status_code == 200, sample_word.text
        assert Document(BytesIO(sample_word.content)).paragraphs[0].text == "甲方：映射示例公司"
        sample_preview = client.post(sample_url, json=sample_request).json()
        assert sample_preview["renderer"] == "reading"
        assert "映射示例公司" in sample_preview["html"]
        assert "由双方另行确认的原文。" in sample_preview["html"]
        saved = client.put(review_path + "/mappings", json={
            "mapping_revision": reviewed["structure"]["mapping_revision"],
            "items": reviewed["mappings"], "make_default": True,
        })
        assert saved.status_code == 200, saved.text
        assert saved.json()["default_template"]["id"] == template_id
        assert client.put(review_path + "/mappings", json={
            "mapping_revision": reviewed["structure"]["mapping_revision"], "items": reviewed["mappings"],
        }).status_code == 409

        # Older profiles kept a per-case template ID. The current UI previews
        # with the global template and saves the form before exporting.
        form = {"template_id": template_id, "sign_date": "2026-12-03", "contract_copies": "3"}
        assert client.put(case + "/contract-profile", json=form).status_code == 200
        form.pop("template_id")
        old_profile_preview = client.post(case + "/contracts/preview", json={"profile": form}).json()
        assert client.put(case + "/contract-profile", json=form).status_code == 200
        export_after_save = client.post(case + "/contracts/export", json={
            "preview_token": old_profile_preview["preview_token"], "profile": form,
        })
        assert export_after_save.status_code == 200, export_after_save.text

        first = client.post(case + "/contracts/preview", json={}).json()
        assert first["can_export"], first["missing"]
        assert client.put("/api/appearance", json={"firm_name": "更新后测试律所"}).status_code == 200
        assert client.post(case + "/contracts/export", json={"preview_token": first["preview_token"]}).status_code == 409

        current = client.post(case + "/contracts/preview", json={"supersedes_token": first["preview_token"]}).json()
        assert client.get(first["download_url"]).status_code == 404
        word = client.get(current["download_url"]).content
        doc = Document(BytesIO(word))
        assert [p.text for p in doc.paragraphs] == [
            "甲方：匿名测试委托人", "乙方：更新后测试律所", "案号：2026样例1号", "由双方另行确认的原文。",
        ]
        assert doc.paragraphs[2].runs[1].bold
        with ZipFile(BytesIO(word)) as archive:
            assert any(name.startswith("word/media/") for name in archive.namelist())

        exported = client.post(case + "/contracts/export", json={"preview_token": current["preview_token"]})
        assert exported.status_code == 200, exported.text
        assert Path(exported.json()["absolute_path"]).read_bytes() == word
        assert client.post(case + "/contracts/export", json={"preview_token": current["preview_token"]}).status_code == 404
        assert client.put(review_path + "/mappings", json={
            "items": [], "make_default": True,
        }).status_code == 200
        preserve = client.post(case + "/contracts/preview", json={}).json()
        assert client.get(preserve["download_url"]).content == buffer.getvalue()
        assert client.put(settings + "/default", json={"template_id": None}).json()["default_template"]["kind"] == "builtin"

        # A template in the library can be used for one case without changing
        # the installation default. Live and paginated views share one DOCX.
        state = client.get(case + "/contract-profile").json()
        assert state["default_template"]["kind"] == "builtin"
        assert [item["id"] for item in state["available_templates"]] == [-1, template_id]
        choice = {"custom_values": {"template.selection": str(template_id)}}
        assert client.put(case + "/contract-profile", json=choice).status_code == 200
        calls = []

        def paginate_same_word(path, anchors):
            calls.append(path.read_bytes())
            path.with_suffix(".pdf").write_bytes(b"fixture pdf")
            rendered = path.with_suffix(".html")
            rendered.write_text("fixture paginated preview", encoding="utf-8")
            return rendered

        monkeypatch.setattr(contracts, "_render_contract_exact_html", paginate_same_word)
        draft = {"template_id": -1, "preview_mode": "live", "profile": {"engagement_scope": "初稿委托事项"}}
        initial = client.post(case + "/contracts/preview", json=draft).json()
        draft["supersedes_token"] = initial["preview_token"]
        draft["profile"]["engagement_scope"] = "修改后的委托事项"
        updated = client.post(case + "/contracts/preview", json=draft).json()
        assert client.get(initial["html_url"]).status_code == 404
        updated_html = client.get(updated["html_url"]).text
        assert "修改后的委托事项" in updated_html and "初稿委托事项" not in updated_html
        updated_word = Document(BytesIO(client.get(updated["download_url"]).content))
        assert any("修改后的委托事项" in paragraph.text for paragraph in updated_word.paragraphs)
        assert calls == []

        live = client.post(case + "/contracts/preview", json={"preview_mode": "live"}).json()
        assert live["renderer"] == "reading" and live["template_id"] == template_id
        assert calls == []
        live_word = client.get(live["download_url"]).content
        assert live_word == buffer.getvalue()
        live_html = client.get(live["html_url"]).text
        assert "由双方另行确认的原文。" in live_html
        pagination = client.post(live["pagination_url"])
        assert pagination.status_code == 200, pagination.text
        assert client.get(pagination.json()["html_url"]).text == "fixture paginated preview"
        assert client.get(live["html_url"]).text == live_html
        assert client.post(live["pagination_url"]).status_code == 200
        assert calls == [live_word]
        archived = client.post(case + "/contracts/export", json={"preview_token": live["preview_token"]})
        assert archived.status_code == 200, archived.text
        assert Path(archived.json()["absolute_path"]).read_bytes() == live_word
        assert client.post(live["pagination_url"]).status_code == 404

        with get_db() as conn:
            conn.execute("INSERT INTO case_manager_clients VALUES(2,'单位','ARCHIVE-ID','','','','','')")
            conn.execute("INSERT INTO case_manager_parties VALUES(2,1,1,2,'client','另一匿名公司','','被告')")
        overrides = {
            "client.name:匿名测试委托人.identity_code": "FIRST-MANUAL-ID",
            "client.id:2.legal_representative": "匿名第二代表",
            "client.id:2.address": "匿名第二地址",
        }
        assert client.put(case + "/contract-profile", json={"custom_values": overrides}).status_code == 200
        with get_db() as conn:
            conn.execute("UPDATE case_manager_parties SET id=3 WHERE id=2")
        state = client.get(case + "/contract-profile").json()
        assert state["custom_values"] == overrides
        first_party, second_party = state["context"]["clients"]
        assert first_party["identity_code"] == "FIRST-MANUAL-ID"
        assert second_party["legal_representative"] == "匿名第二代表"
        multiple = client.post(case + "/contracts/preview", json={}).json()
        assert multiple["values"]["client.details"].splitlines() == [
            "匿名测试委托人，证件号码：FIRST-MANUAL-ID",
            "另一匿名公司，证件号码：ARCHIVE-ID，法定代表人：匿名第二代表，送达地址：匿名第二地址",
        ]
        multiple_word = client.get(multiple["download_url"]).content
        assert multiple["values"]["client.details"] in "\n".join(p.text for p in Document(BytesIO(multiple_word)).paragraphs)

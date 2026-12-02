"""Round-trip contracts through local settings, preview and case-folder archive."""
import base64
import json
import sqlite3
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from backend import case_automation as contracts
from backend.appearance import register_appearance_routes
from backend.business_profile import KEY as BUSINESS_KEY
from backend.contract_document import render_reading_preview


def test_reading_preview_shows_content_controls_and_inline_text(tmp_path):
    document = Document()
    document.sections[0].different_first_page_header_footer = True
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
    block = OxmlElement("w:sdt")
    block_content = OxmlElement("w:sdtContent")
    block.append(block_content)
    line = document.add_paragraph("可选收费条款")
    line._p.addprevious(block)
    block_content.append(line._p)
    output = tmp_path / "preview.docx"
    document.save(output)
    html = render_reading_preview(output).read_text()
    for text in ("首页页眉", "委托人：示例委托人", "&lt;示例链接文字&gt;", "可选收费条款"):
        assert text in html
    assert "未启用的偶数页页眉" not in html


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
        CREATE TABLE case_manager_clients(id INTEGER PRIMARY KEY, identity_code TEXT, address TEXT,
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
        assert client.put(settings + "/default", json={"template_id": None}).json()["default_template"]["kind"] == "builtin"

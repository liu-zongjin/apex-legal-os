"""Upload -> confirm -> reload -> render with a temporary local preference store."""
from io import BytesIO
import sqlite3
from zipfile import ZipFile

from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend import ask_export_routes, word_layout_routes
from backend.word_sample import W, match_layout
from tests.test_word_sample_notes import _source
from tests.test_word_sample_toc import field_part

URL = "/api/preferences/word-export-layouts"


@pytest.fixture
def local(tmp_path):
    def db():
        conn = sqlite3.connect(tmp_path / "test.db")
        conn.row_factory = sqlite3.Row
        return conn

    with db() as conn:
        conn.execute("CREATE TABLE app_preferences (preference_key TEXT PRIMARY KEY,"
                     "value_json TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.close()
    router = word_layout_routes.create_router(db, resolve_model=None, call_ai=None)
    app = FastAPI()
    app.include_router(router.router)

    def export(answer, preset="auto"):
        # Resolve from storage after a simulated restart, outside the recognizing router.
        layouts = word_layout_routes.create_router(db, resolve_model=None, call_ai=None)
        api = ask_export_routes.create_router(db, load_message=None, call_ai=None,
                                              load_layouts=layouts.load_custom_word_layouts)
        return api.generate_ai_ask_export_docx(dict(answer=answer, answer_only=True), preset)

    with TestClient(app) as client:
        yield client, export, db


def upload(client, doc):
    if isinstance(doc, bytes):
        data = doc
    else:
        stream = BytesIO()
        doc.save(stream)
        data = stream.getvalue()
    result = client.post(URL+"/recognize", content=data, headers={"X-Stella-Word-Sample": "local"})
    assert result.status_code == 200
    return result.json()["layout"]


def test_default_notes_are_local_and_bound_to_body(local):
    client, export, db = local
    draft = upload(client, _source())
    assert client.get(URL).json()["layouts"] == []
    assert "原稿" not in str(draft)
    assert client.post(URL, json=dict(draft, recognition_token="invalid")).status_code == 409
    saved = client.post(URL, json=draft).json()["layout"]
    assert "recognition_token" not in saved
    assert client.get(URL).json()["layouts"] == [saved]
    assert "原稿" not in str(saved)
    with ZipFile(BytesIO(export("# 法律意见书\n原稿正文。"))) as z:
        assert "原稿脚注禁止复用。" in z.read("word/footnotes.xml").decode()
        assert not any(b"OldSource" in z.read(n) for n in z.namelist())
    with ZipFile(BytesIO(export("# 法律意见书\n新稿正文。"))) as z:
        assert "word/footnotes.xml" not in z.namelist()
    with ZipFile(BytesIO(export("# 法律意见书\n原稿正文。[^1]\n\n[^1]: 显式替换"))) as z:
        notes = z.read("word/footnotes.xml").decode()
        assert "显式替换" in notes and "原稿脚注" not in notes
    with db() as conn:
        rows = conn.execute("SELECT value_json FROM app_preferences").fetchall()
    conn.close()
    assert "原稿正文" not in str([r[0] for r in rows])
    assert client.delete(URL+"/"+saved["id"]).status_code == 200
    assert client.post(URL, json=draft).status_code == 409
    with db() as conn:
        assert conn.execute("SELECT count(*) FROM app_preferences").fetchone()[0] == 1
    conn.close()


def test_table_edits_and_relearn_do_not_reuse_private_parts(local):
    client, export, _ = local
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("正文示例。")
    doc.sections[0].header.paragraphs[0].text = "仅限原案的抬头"
    table = doc.add_table(rows=2, cols=2)
    for row, data in zip(table.rows, (("甲", "乙"), ("丙", "丁"))):
        for cell, value in zip(row.cells, data):
            cell.text = value
    answer = "# 法律意见书\n正文示例。\n\n|甲|乙|\n|---|---|\n|丙|丁|"
    saved = client.post(URL, json=upload(client, doc)).json()["layout"]
    assert "仅限" not in str(saved)

    def header(text, preset="auto"):
        return Document(BytesIO(export(text, preset))).sections[0].header.paragraphs[0].text

    assert header(answer) == "仅限原案的抬头"
    assert "仅限" not in header(answer.replace("丁", "戊"))
    assert "仅限" not in header(answer.replace("正文示例", "同长异文"))
    # A client-provided resource reference cannot attach a different card's assets.
    copy = client.post(URL, json=dict(saved, document_type="", _resources={"raw": "ignored"})).json()["layout"]
    assert "template_revision" not in copy and "_resources" not in copy
    assert "仅限" not in header(answer, copy["id"])
    path = URL+"/"+saved["id"]
    updated = client.put(path, json=dict(saved, name="改名")).json()["layout"]
    assert updated["template_revision"] == saved["template_revision"]
    assert header(answer) == "仅限原案的抬头"
    doc.sections[0].header.paragraphs[0].text = "更新后的抬头"
    new = client.put(path, json=upload(client, doc)).json()["layout"]
    assert new["template_revision"] != saved["template_revision"]
    assert header(answer) == "更新后的抬头"
    assert client.put(path, json=dict(new, header_text="指定抬头")).status_code == 200
    assert header(answer) == "指定抬头"


def test_toc_display_numbers_expire_on_reflow(local):
    client, export, _ = local
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("目录")
    p = doc.add_paragraph()
    for part in ("begin", ' TOC \\o "1-3" ', "separate"):
        field_part(p, part)
    p.add_run("示例标题\t")
    for part in ("begin", " PAGEREF _OldName ", "separate"):
        field_part(p, part)
    p.add_run("187")
    field_part(p, "end")
    field_part(p, "end")
    doc.add_heading("示例标题", 1)
    doc.add_paragraph("正文示例。")
    saved = client.post(URL, json=upload(client, doc)).json()["layout"]
    assert "_OldName" not in str(saved)
    answer = "# 法律意见书\n## 示例标题\n正文示例。"

    def numbers(text):
        out = Document(BytesIO(export(text)))
        assert "_OldName" not in out._element.xml
        assert "PAGEREF _TocStella" in out._element.xml
        return [node.text for node in out._element.iter(W+"t")]

    assert "187" in numbers(answer)
    assert "187" not in numbers(answer.replace("标题", "章节"))
    assert "187" not in numbers(answer+"\n新增段落。")
    saved["sample"]["body"]["sz"] = 36
    saved["body_size"] = 18
    assert client.put(URL+"/"+saved["id"], json=saved).status_code == 200
    assert "187" not in numbers(answer)


@pytest.mark.parametrize("lines,kind", [
    (["机构", "委托人", "当事人", "案例检索报告"], "案例检索报告"),
    (["某仲裁委员会", "ARBITRATION", "裁", "决", "书"], "裁决书"),
    (["审查情况", "就被告的质证意见答复如下："], "质证意见"),
])
def test_cover_type_detection_matches_default(local, lines, kind):
    client, _, _ = local
    doc = Document()
    for line in lines+["正文示例。"]:
        doc.add_paragraph(line)
    layout = upload(client, doc)
    assert layout["document_type"] == kind
    assert match_layout([dict(layout, id="test")], "", "\n".join(lines)) == "test"


def test_edited_negation_does_not_inherit_old_strike_marks(local):
    client, export, _ = local
    doc = Document()
    doc.add_paragraph("民事起诉状")
    p = doc.add_paragraph()
    p.add_run("原").font.strike=True
    p.add_run("来的内容。")
    assert client.post(URL,json=upload(client,doc)).status_code==200
    same = Document(BytesIO(export("# 民事起诉状\n原来的内容。")))
    assert same.paragraphs[1].runs[0].font.strike
    changed = Document(BytesIO(export("# 民事起诉状\n不同意支付。")))
    assert changed.paragraphs[1].text=="不同意支付。"
    assert not changed._element.xpath(".//w:strike|.//w:dstrike")


def test_revision_marks_do_not_create_phantom_paragraphs_or_old_text(local):
    from docx.oxml import OxmlElement
    client, export, _ = local
    doc = Document()
    doc.add_paragraph("民事答辩状")
    p = doc.add_paragraph("同意")
    p._p.get_or_add_pPr().append(OxmlElement("w:rPr"))
    p._p.pPr[-1].append(OxmlElement("w:del"))
    deleted = OxmlElement("w:del")
    deleted.append(doc.paragraphs[1].add_run("已删除的旧内容")._r)
    p._p.append(deleted)
    q = doc.add_paragraph()
    inserted = OxmlElement("w:ins")
    inserted.append(q.add_run("撤回。")._r)
    q._p.append(inserted)
    doc.sections[0].header.paragraphs[0].text = "原稿专用抬头"
    draft = upload(client,doc)
    assert "已删除" not in str(draft)
    assert client.post(URL,json=draft).status_code==200
    result = Document(BytesIO(export("# 民事答辩状\n同意撤回。")))
    assert [p.text for p in result.paragraphs]==["民事答辩状","同意撤回。"]
    assert result.sections[0].header.paragraphs[0].text=="原稿专用抬头"
    assert not result._element.xpath(".//w:del|.//w:ins")


def test_legacy_typography_roundtrips_through_the_saved_layout(local,monkeypatch):
    from backend import task_legacy_doc as legacy
    client, export, _ = local
    source=Document()
    source.add_paragraph("民事上诉状")
    source.add_paragraph("旧稿。")
    data=BytesIO()
    source.save(data)
    monkeypatch.setattr(legacy,"is_doc",lambda b:True)
    monkeypatch.setattr(legacy,"convert_doc",lambda b:data.getvalue())
    monkeypatch.setattr(legacy,"doc_typography",lambda b:{"compression":"compressPunctuation","noPunctuationKerning":True})
    draft=upload(client,b"old doc")
    assert client.post(URL,json=draft).status_code==200
    result=Document(BytesIO(export("# 民事上诉状\n新稿。")))
    assert result.settings.element.xpath("./w:noPunctuationKerning/@w:val")==["1"]
    assert result.settings.element.xpath("./w:characterSpacingControl/@w:val")==["compressPunctuation"]


def test_local_edit_resizes_only_the_identified_span(local):
    client, export, db = local
    doc=Document()
    doc.add_paragraph("民事答辩状")
    p=doc.add_paragraph()
    left="双方确认此前已经签订合同，"
    right="其余义务继续履行。"
    p.add_run(left).bold=True
    p.add_run("具体履行期限为十日，")
    p.add_run(right).underline=True
    draft=upload(client,doc)
    assert "contexts" not in str(draft)
    assert client.post(URL,json=draft).status_code==200
    with db() as conn:
        data=str([row[0] for row in conn.execute("SELECT value_json FROM app_preferences")])
    conn.close()
    assert left not in data and right not in data and "履行期限" not in data
    changed="现将付款期限延长至双方另行确定的日期，"
    out=Document(BytesIO(export("# 民事答辩状\n"+left+changed+right)))
    runs=out.paragraphs[1].runs
    assert [r.text for r in runs]==[left,changed,right]
    assert runs[0].bold and runs[-1].underline
    other=Document(BytesIO(export("# 民事答辩状\n全新的段落，表述及长度均无关。")))
    assert not other.paragraphs[1].runs[0].underline


def test_form_boxes_follow_the_new_answer_and_preserve_their_font(local):
    from docx.oxml import OxmlElement
    from backend.file_text import read_docx

    client, export, _ = local
    doc = Document()
    doc.add_paragraph("民事起诉状")
    doc.sections[0].header.paragraphs[0].text = "原件专用页眉"
    table = doc.add_table(2, 2)
    table.cell(0,0).text = "事项"
    table.cell(0,1).text = "选项"
    table.cell(1,0).text = "是否要求"
    p = table.cell(1,1).paragraphs[0]
    for font,code,label in (("Wingdings","F0FE","是"),("Wingdings 2","00A3","否")):
        mark = OxmlElement("w:sym")
        mark.set(W+"font",font)
        mark.set(W+"char",code)
        p.add_run()._r.append(mark)
        p.add_run(label)
    draft = upload(client,doc)
    assert "boxFonts" not in str(draft)
    assert client.post(URL,json=draft).status_code==200
    answer = "# 民事起诉状\n\n|事项|选项|\n|---|---|\n|是否要求|☑是☐否|"
    raw = export(answer)
    assert "☑是☐否" in read_docx(BytesIO(raw))
    assert Document(BytesIO(raw)).sections[0].header.paragraphs[0].text=="原件专用页眉"
    changed = export(answer.replace("☑是☐否","☐是☑否"))
    result = Document(BytesIO(changed))
    assert [(el.get(W+"font"),el.get(W+"char")) for el in result._element.body.iter(W+"sym")]==[
        ("Wingdings","00A8"),("Wingdings 2","0052")]
    assert "☐是☑否" in read_docx(BytesIO(changed))
    assert "原件专用页眉" not in result.sections[0].header.paragraphs[0].text
    incomplete = export(answer.replace("☑是☐否","尚未选择"))
    assert not Document(BytesIO(incomplete))._element.xpath(".//w:sym")
    assert "尚未选择" in read_docx(BytesIO(incomplete))


def test_alternate_drawing_and_vml_text_are_measured_once():
    from lxml import etree as ET
    from backend.file_text import read_docx
    from backend.word_sample import inspect_sample
    doc = Document()
    doc.add_paragraph("民事答辩状")
    run = doc.add_paragraph("图示").add_run()
    node = ET.fromstring(f"""<mc:AlternateContent
      xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:w="{W[1:-1]}">
      <mc:Choice Requires="w"><w:drawing><w:txbxContent>
        <w:p><w:r><w:t>选项甲</w:t></w:r></w:p></w:txbxContent></w:drawing></mc:Choice>
      <mc:Fallback><w:pict><w:txbxContent>
        <w:p><w:r><w:t>选项甲</w:t></w:r></w:p></w:txbxContent></w:pict></mc:Fallback>
    </mc:AlternateContent>""".encode())
    run._r.append(node)
    stream = BytesIO()
    doc.save(stream)
    lines = []
    inspect_sample(stream.getvalue(),measured_lines=lines)
    assert lines==["民事答辩状","图示选项甲"]
    assert read_docx(stream).count("选项甲")==1
    assert len(list(node.iter(W+"t")))==2


def test_cell_lists_require_matching_geometry_and_yield_to_typed_numbers(local):
    from tests.test_word_sample_numbering import source
    client, export, _ = local
    doc = Document()
    doc.add_paragraph("民事起诉状")
    abstract, num = source()
    root = doc.part.numbering_part.element
    root.insert(0,abstract)
    root.append(num)
    table = doc.add_table(rows=2,cols=2)
    table.cell(0,0).text = "名称"
    table.cell(0,1).text = "内容"
    table.cell(1,0).text = "项目"
    cell = table.cell(1,1)
    cell.text = "旧标题"
    for i,p in enumerate([cell.paragraphs[0],cell.add_paragraph("未编号"),cell.add_paragraph("旧标题二")]):
        prop = p._p.get_or_add_pPr().get_or_add_numPr()
        prop.get_or_add_numId().val = 0 if i==1 else 41
        prop.get_or_add_ilvl().val = 0
    assert client.post(URL,json=upload(client,doc)).status_code==200
    def rendered(value):
        raw = export(f"# 民事起诉状\n\n|名称|内容|\n|---|---|\n|项目|{value}|")
        return Document(BytesIO(raw)).tables[0].cell(1,1)
    cell = rendered("新标题<br>说明<br>另一个标题")
    nums = [p._p.xpath("./w:pPr/w:numPr/w:numId/@w:val") for p in cell.paragraphs]
    assert nums[0] and nums==[nums[0],[],nums[0]]
    assert not rendered("第一章 新标题<br>说明<br>第二章 另一个标题")._tc.xpath(".//w:numPr")
    assert not rendered("新标题<br>说明")._tc.xpath(".//w:numPr")

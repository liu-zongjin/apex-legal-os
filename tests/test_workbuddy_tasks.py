"""Isolated desktop -> authenticated connector -> user confirmation handoff."""
import base64
from io import BytesIO
from pathlib import Path
import json
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from backend import workbuddy_stdio, workbuddy_tasks
from backend.workbuddy_quick import task_url
from tests import test_workbuddy_actions, test_workbuddy_connector

DRAFT = {"title": "匿名货款纠纷", "case_type": "买卖合同纠纷",
         "parties": [{"role": "原告", "name": "甲公司"}, {"role": "被告", "name": "乙某"}],
         "contacts": [{"name": "丙某", "organization": "甲公司", "category": "opponent", "phone": "1234567"}],
         "case_numbers": [{"case_no": "（2099）示例1号", "court": "测试法院"}],
         "claims": [{"claim_code": "一", "claim_text": "请求支付货款。"}]}
BASE = "/api/workbuddy/tasks"


def connector_judgment(path, count):
    """Searchable pages with full-page pictures, one bare scan and a decision page."""
    import fitz
    with fitz.open() as pdf:
        pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0,0,620,800), False)
        pixmap.clear_with(250)
        xref = 0
        for n in range(1, count+1):
            page = pdf.new_page()
            xref = page.insert_image(page.rect, xref=xref, pixmap=pixmap)
            if n != 3:
                prefix = "判决如下" if n == 5 else "本院审理"
                page.insert_textbox(fitz.Rect(30,40,550,795), prefix+"本案双方当事人的意见记录在此。"*45,
                                    fontsize=12, fontname="china-s")
        pdf.save(path, deflate=True)


def scanned_bundle(path, repeats=1):
    import fitz
    with fitz.open() as pdf:
        for label in ("买卖合同", "第二条 付款方式", "收款凭证") * repeats:
            with fitz.open() as original:
                page = original.new_page(width=300, height=420)
                page.insert_text((40, 80), label, fontname="china-s", fontsize=18)
                pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
            page = pdf.new_page(width=300, height=420)
            page.insert_image(page.rect, pixmap=pix)
        pdf.save(path, deflate=True)


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.app = test_workbuddy_connector.WorkBuddyConnectorTests()
        self.app.setUp()
        self.addCleanup(self.app.doCleanups)
        self.client, self.call = self.app.client, self.app.call
        self.headers = {"Origin": self.app.origin, "X-Stella-Tasks": "1"}
        self.app.enable(create_case=True, schedule=True, add_material=True, create_todo=True)

    def post(self, operation, status=200, **kwargs):
        r = self.client.post(BASE + "/" + operation, headers=self.headers, json=kwargs)
        self.assertEqual(r.status_code, status, r.text[:300])
        return r.json()

    def prepare(self, kind="create_case", files=(), status=200, **data):
        r = self.client.post(BASE, headers=self.headers, data={"kind": kind, **data},
                             files=[("file", f) for f in files])
        self.assertEqual(r.status_code, status, r.text[:300])
        return r.json().get("id")

    def read(self, key, page=1, status=200):
        r = self.call("stella_read_task", {"task_id": key, "page": page})
        self.assertEqual(r.status_code, status, r.text[:250])
        return r.json()

    def submit(self, key, status=200, **data):
        r = self.call("stella_submit_task", {"task_id": key, **data})
        self.assertEqual(r.status_code, status, r.text[:250])
        return r.json()

    def test_intake_originals(self):
        path = self.app.runtime / "材料.pdf"
        scanned_bundle(path)
        self.headers["X-Stella-Materials"] = "originals-v1"
        key = self.prepare(files=[(path.name,path.read_bytes())]*2)
        info = self.read(key)
        self.assertIn("case_draft", info["instruction"])
        self.assertIn("委托人由用户", info["instruction"])
        self.assertNotRegex(info["rule"] + info["instruction"], "完整核对|核对整份|逐页|next_page")
        copies = [Path(f["workspace_file"]) for f in info["workspace_files"]]
        self.assertEqual(len(set(copies)),2)
        self.assertIsNone(info["next_page"])
        for copy in copies:
            self.assertEqual(copy.read_bytes(),path.read_bytes())
        self.assertEqual(self.submit(key,case_draft=DRAFT)["state"],"review")
        self.post("cancel",id=key)
        self.assertTrue(all(not f.exists() for f in copies))

    def test_legacy_word_reading_preserves_names_images_and_reviews(self):
        from docx import Document
        from PIL import Image
        from backend import pleading_review, task_case_scope, task_local_folders
        image, converted = BytesIO(), BytesIO()
        Image.new("RGB", (24,24), "white").save(image, "PNG")
        doc = Document()
        doc.add_paragraph("匿名凭证金额100元")
        doc.add_picture(image)
        doc.save(converted)
        source = b"legacy Word fixture"
        root = self.app.runtime / "补充"
        root.mkdir()
        original = root / "凭证.DOC"
        original.write_bytes(source)
        with patch("backend.task_legacy_doc.convert_doc", return_value=converted.getvalue()) as convert:
            scope = task_local_folders.combine(None, [task_local_folders.scan(root)])
            convert.assert_not_called()
            key = self.prepare(files=[(original.name,source)])
            first = self.read(key)
            self.assertEqual(first["filename"], original.name)
            self.assertIn("匿名凭证金额100元", first["text"])
            self.assertIn("image_jpeg", self.read(key, 2))
            self.assertEqual(self.submit(key, case_draft=DRAFT)["state"], "review")
            self.app.action.assert_not_called()
            result = task_case_scope.document(scope, dict(file_id=1), None, self.app.parse_file)
            self.assertEqual(result["filename"], "补充/凭证.DOC")
            self.assertIn("匿名凭证金额100元", result["text"])
            self.assertIn("image_jpeg", result["_document_parts"][0])
            task = dict(pleading=dict(files=[(original.name,source)],internal=[]),materials=scope,opened={1:original.name})
            review = pleading_review.SourceReview(task, None)
            for ref in ("C1", "A1"):
                self.assertIn("100元", review._read(ref, {})[0])
            self.assertTrue(all(call.args == (source,) for call in convert.call_args_list))
        self.assertEqual(original.read_bytes(), source)

    @unittest.skipUnless(Path("/usr/bin/textutil").exists(), "本机 Word 转换")
    def test_legacy_word_real_doc_native_copy_isolation_and_archive(self):
        import subprocess
        data = subprocess.run(["/usr/bin/textutil", "-convert", "doc", "-format", "txt", "-stdin", "-stdout"],
                              input="匿名确认书正文".encode(), capture_output=True, check=True, timeout=20).stdout
        files = [("确认书.doc", data)]
        key = self.prepare(files=files)
        self.assertIn("匿名确认书正文", self.read(key)["text"])
        self.assertEqual(self.submit(key, case_draft=DRAFT)["state"], "review")
        self.headers["X-Stella-Materials"] = "originals-v1"
        with patch("backend.task_legacy_doc.convert_doc", side_effect=AssertionError("unexpected conversion")):
            key = self.prepare("custom", files)
            item, = self.read(key)["workspace_files"]
            copy = Path(item["workspace_file"])
            self.assertEqual(copy.suffix, ".doc")
            self.assertEqual(copy.read_bytes(), data)
            self.post("cancel", id=key)
            fixture = test_workbuddy_actions.WorkBuddyActionsTests()
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            case_id, folder = fixture.bound_case()
            self.app.action.side_effect = lambda name, a: fixture.action(name.removeprefix("stella_"), **a)
            key = self.prepare("archive", files, case_id=str(case_id))
            item, = self.read(key)["files"]
            response = self.call("stella_add_material", dict(item, case_id=case_id))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(next(folder.rglob("确认书.doc")).read_bytes(), data)

    def test_legacy_word_rejects_false_type_and_oversized_archive(self):
        invalid = bytes.fromhex("d0cf11e0a1b11ae1") + b"not a Word document"
        self.prepare(files=[("不匹配.doc", invalid)], status=422)
        self.headers["X-Stella-Materials"] = "originals-v1"
        self.prepare("custom", [("不匹配.doc", invalid)], status=422)
        self.prepare("archive", [("不匹配.doc", invalid)], case_id="1", status=422)
        self.prepare("archive", [("过大.doc", b"x"*(workbuddy_tasks.MAX_FILE_BYTES+1))], case_id="1", status=422)
        fixture = test_workbuddy_actions.WorkBuddyActionsTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        case_id, folder = fixture.bound_case()
        fixture.rejected(422, "add_material", case_id=case_id, filename="错误.doc",
                         content_base64=base64.b64encode(invalid).decode())
        self.assertFalse(list(folder.iterdir()))

    def test_pdf_split(self):
        import fitz
        path = self.app.runtime / "卷宗.pdf"
        scanned_bundle(path)
        original = path.read_bytes()
        existing = path.parent / "卷宗（拆分）"
        existing.mkdir()
        with patch("backend.task_pdf_split.platform_files.run") as picker:
            picker.return_value.returncode = 0
            picker.return_value.stdout = str(path)
            chosen = self.post("pdf-select")
        self.assertEqual(chosen["pages"], 3)
        self.assertNotIn(str(path.parent), str(chosen))
        self.prepare("pdf_split", status=409, options=json.dumps({"path":str(path)}))
        self.headers["X-Stella-Retention"] = "7"
        options = json.dumps({"selection": chosen["selection"]})
        key = self.prepare("pdf_split", options=options)
        self.prepare("pdf_split", status=409, options=options)
        self.post("pdf-open",404,id=key)
        result = json.dumps([dict(start=1,end=2,title="买卖合同.pdf"),dict(start=3,end=3,title="../收款:凭证")])
        first = self.read(key)
        self.assertIn("物理页号", first["instruction"])
        self.assertNotIn(str(path.parent), str(first))
        copy = Path(first["workspace_file"])
        self.assertEqual(copy.read_bytes(), original)
        self.assertIsNone(first["next_page"])
        self.assertNotIn("image_jpeg", first)
        copy.write_bytes(b"modified copy")
        for bad in ["已完成", '[{"start":1,"end":2,"title":"x"}]', result.replace('"start": 3','"start": 2')]:
            self.submit(key,422,result=bad)
        self.assertEqual(list(path.parent.glob("卷宗（拆分）*")), [existing])
        self.assertEqual(self.submit(key,result=result)["state"], "done")
        self.submit(key,result=result)
        self.assertFalse(copy.exists())
        folder = existing.with_name(existing.name+" 2")
        self.assertEqual(sorted(p.name for p in folder.iterdir()),["01 买卖合同.pdf","02 收款_凭证.pdf"])
        self.assertEqual(path.read_bytes(), original)
        with fitz.open(str(path)) as source:
            expected = [p.get_pixmap().samples for p in source]
        actual = []
        for item in sorted(folder.iterdir()):
            with fitz.open(str(item)) as doc:
                actual.extend(page.get_pixmap().samples for page in doc)
        self.assertEqual(actual,expected)
        entry = self.post("details",id=key)
        self.assertNotIn(str(path.parent),str(entry))
        saved = entry["saved_id"]
        self.assertNotIn(str(path.parent),str(self.post("saved",id=saved)))
        with patch("backend.task_pdf_split.platform_files.run") as opener:
            opener.return_value.returncode = 0
            self.post("pdf-open",id=key,path="/")
            self.assertEqual(opener.call_args.args[0][-1],str(folder.resolve()))
            self.post("pdf-open",id=saved,archived=True,parent=True)
            self.assertEqual(opener.call_args.args[0][-1],str(folder.parent.resolve()))
            self.post("modify",id=saved,op="delete")
            self.post("pdf-open",404,id=saved,archived=True)
            folder.rename(folder.with_name("已移走"))
            folder.mkdir()
            self.post("pdf-open",404,id=key)
            self.assertEqual(opener.call_count,2)

    def test_pdf_split_whole_bundle(self):
        import fitz
        path = self.app.runtime / "扫描卷.pdf"
        scanned_bundle(path, repeats=40)
        with patch("backend.task_pdf_split.platform_files.run") as picker:
            picker.return_value.returncode = 0
            picker.return_value.stdout = str(path)
            choice = self.post("pdf-select")
        key = self.prepare("pdf_split",options=json.dumps(choice))
        first = self.call("stella_read_task",dict(task_id=key,overview=True)).json()
        self.assertIsNone(first["next_page"])
        self.assertEqual(first["pdf_pages"],120)
        with fitz.open(first["workspace_file"]) as pdf:
            self.assertEqual(len(pdf),120)
            self.assertTrue(all(page.get_images() and not page.get_text() for page in pdf))
        result = [dict(start=i,end=i+2,title="同名材料") for i in range(1,121,3)]
        self.assertEqual(self.submit(key,result=json.dumps(result))["state"],"done")
        self.assertEqual(len(list((path.parent/"扫描卷（拆分）").glob("*.pdf"))),40)

    def test_temporary_split_followup_links_only_the_live_source_then_its_explicit_save(self):
        self.headers.update({"X-Stella-Retention": "temporary", "X-Stella-History": "1"})
        path = self.app.runtime / "原始材料.pdf"
        scanned_bundle(path)
        with patch("backend.task_pdf_split.platform_files.run") as picker:
            picker.return_value.returncode = 0
            picker.return_value.stdout = str(path)
            choice = self.post("pdf-select")
        original = self.prepare("pdf_split", options=json.dumps(choice))
        self.read(original)
        self.submit(original, result=json.dumps([dict(start=1,end=2,title="清单"), dict(start=3,end=3,title="收据")]))
        reply = self.post("continue", source_id=original, text="说明分件依据")["id"]
        self.read(reply)
        self.submit(reply, result="按内容分类")
        live, = self.post("search", query="原始材料 分类")["items"]
        self.assertEqual(live["split_source_id"], original)
        self.assertTrue(live["has_split"])
        self.assertNotIn(str(path.parent), str(live))
        self.post("pdf-open", 404, id=reply)
        saved = self.post("save", id=reply, keep="always")
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=10**12):
            row, = self.post("history", omit_active=True)["items"]
            self.assertTrue(row["has_split"])
            self.assertNotIn("split_source_id", row)
            self.post("pdf-open", 404, id=original)
            with patch("backend.task_pdf_split.platform_files.run") as opener:
                opener.return_value.returncode = 0
                self.post("pdf-open", id=saved["id"], archived=True)
                self.assertEqual(opener.call_args.args[0][-1], str((path.parent/"原始材料（拆分）").resolve()))

    def test_pdf_split_changed_source(self):
        path = self.app.runtime / "扫描.pdf"
        scanned_bundle(path)
        with patch("backend.task_pdf_split.platform_files.run") as picker:
            picker.return_value.returncode = 0
            picker.return_value.stdout = str(path)
            chosen = self.post("pdf-select")
        key = self.prepare("pdf_split",options=json.dumps(chosen))
        self.read(key)
        path.write_bytes(b"changed")
        self.submit(key,409,result='[{"start":1,"end":3,"title":"x"}]')
        self.assertFalse(list(path.parent.glob("扫描（拆分）*")))

    def deadline_source(self):
        with self.app.get_db() as conn:
            conn.executescript("""
                CREATE TABLE case_manager_preservations (
                    id INTEGER PRIMARY KEY, case_id, title, deadline_at, preservation_type, asset_content, start_at, period_years, notes);
                CREATE TABLE case_manager_appeals (
                    id INTEGER PRIMARY KEY, case_id, title, deadline_at, appeal_type, case_no, court, start_at, period_days, notes);
                INSERT INTO case_manager_preservations(case_id,title,deadline_at,notes) VALUES
                    (1,'核对保全期限',date('now','localtime','+6 days'),'无关备注'),
                    (2,'已删除',date('now','localtime'),''),(1,'已过期',date('now','localtime','-1 day'),'');
                INSERT INTO case_manager_appeals(case_id,title,deadline_at,appeal_type) VALUES
                    (3,'核对异议期限',date('now','localtime'),'执行异议'),
                    (1,'超出范围',date('now','localtime','+7 days'),'上诉');
            """)

    def test_deadline_preview_authorization_range_and_paging(self):
        self.deadline_source()
        self.post("preview",403,kind="deadlines")
        self.app.enable(deadlines=True)
        result = self.post("preview",kind="deadlines")
        self.assertEqual([i["title"] for i in result["items"]],["核对异议期限","核对保全期限"])
        self.assertNotIn("无关备注",str(result))
        self.assertNotIn("case_title",str(result))
        self.assertEqual(result["items"][0]["record_date"],result["start"])
        self.assertEqual(result["items"][1]["record_date"],result["end"])
        self.app.enable(deadlines=True,cases=True)
        with self.app.get_db() as conn:
            conn.executemany("INSERT INTO case_manager_appeals(case_id,title,deadline_at) VALUES (1,?,?)",
                             [(str(i),result["start"]) for i in range(12)])
        first = self.post("preview",kind="deadlines")
        self.assertEqual(first["next_offset"],12)
        rest = self.post("preview",kind="deadlines",offset=first["next_offset"])
        self.assertEqual(len(rest["items"]),2)
        self.assertEqual(rest["items"][-1]["case_title"],"示例合同争议")
        self.assertIsNone(rest["next_offset"])
        self.app.enable(cases=True)
        self.post("preview",403,kind="deadlines")

    def test_export_task_result_with_native_word_layouts_and_markdown(self):
        from docx import Document
        key = self.prepare("custom", text="整理材料")
        self.post("export", status=409, id=key, format="md")
        self.read(key)
        answer = "# 核对结果\n\n**需核对**\n\n| 项目 | 说明 |\n| --- | --- |\n| 材料 | 示例 |"
        self.submit(key, result=answer)
        def download(**params):
            return self.client.post(BASE + "/export", json={"id": key, **params}, headers=self.headers)
        md = download(format="md", result="不可替换正文")
        self.assertEqual(md.content.decode("utf-8-sig"), answer)
        self.assertEqual(md.headers["cache-control"], "no-store")
        for layout in ("legal_standard", "law_firm_report", "court_document", "official_document"):
            document = Document(BytesIO(download(format="docx", layout=layout).content))
            self.assertEqual(document.paragraphs[0].text, "核对结果")
            self.assertEqual(document.tables[0].cell(1, 1).text, "示例")
            if layout == "law_firm_report":
                self.assertEqual(document.paragraphs[0].runs[0].font.size.pt, 23)
        self.post("export", status=400, id=key, layout="missing_layout")
        self.post("export", status=422, id=key, format="zip")
        self.post("export", status=409, id=key, chat_index=0)

    def test_agent_attachment_directory_and_long_result_roundtrip(self):
        import fitz
        from docx import Document
        request = "分析" * 2800 + "以末页为准"
        with fitz.open() as pdf:
            for i in range(106):
                pdf.new_page()
            pdf[-1].insert_text((50, 60), "Tail evidence. " * 5)
            files = [(f"f{i}.txt", b"abc") for i in range(9)] + [("many.pdf", pdf.tobytes())]
        key = self.prepare("custom", files, text=request)
        search = dict(task_id=key, find="Tail evidence")
        self.assertEqual(self.call("stella_read_task", search).status_code, 409)
        args = dict(task_id=key, overview=True)
        first = self.call("stella_read_task", args).json()
        self.assertEqual(first["user_request"], request)
        self.assertNotIn("text", first)
        last = first["attachments"][-1]
        self.assertEqual((last["first_page"], last["last_page"]), (10, 115))
        batch = self.call("stella_read_task", search).json()
        self.assertTrue(batch["gaps"])
        while batch["next_page"]:
            batch = self.call("stella_read_task",dict(search,page=batch["next_page"])).json()
        self.assertEqual(batch["matches"][0]["page"],115)
        self.assertNotIn("Tail evidence", str(batch))
        page = self.read(key, 115)
        self.assertIn("Tail evidence", page["text"])
        self.assertEqual(page["source_page"], 106)
        self.assertNotIn("image_jpeg", page)
        img = self.call("stella_read_task", dict(task_id=key, page=115, view="image")).json()
        self.assertIn("image_jpeg", img)
        self.assertNotIn("_pdf", img)
        self.read(key, 116, status=422)
        answer = "    保留缩进\\n\\n" + ("匿名材料完整答复" * 100 + "\\n\\n") * 70 + "末段标记"
        self.submit(key, result=answer)
        self.assertEqual(self.post("details", id=key)["result"], answer)
        self.read(key, 115, status=409)
        def download(fmt):
            return self.client.post(BASE + "/export", json={"id":key,"format":fmt}, headers=self.headers)
        self.assertEqual(download("md").content.decode("utf-8-sig"), answer)
        self.assertIn("末段标记", Document(BytesIO(download("docx").content)).paragraphs[-1].text)

    def test_study_can_finish_without_unnecessary_search(self):
        key = self.prepare("study", text="只整理附件", files=[("a.txt",b"abc")],
                           options=json.dumps(dict(sources=["fada"],format="标准版")))
        self.read(key)
        self.submit(key, result="已整理附件，未检索问答。")
        self.assertEqual(self.post("details", id=key)["study"]["searched"], [])

    def test_native_progress_tracks_actual_parts_and_reuses_confirmation(self):
        key = self.prepare(files=[("a.txt", b"x"*13000), ("a.txt", b"private-source")])
        def progress(**fields):
            return self.post("details", id=key, progress=True, **fields)
        self.assertEqual(progress()["state"], "waiting")
        self.call("stella_read_task", {"task_id":key, "overview":True})
        self.assertTrue(progress()["directory_read"])
        self.call("stella_read_task", {"task_id":key, "find":"private-source"})
        self.assertEqual(progress()["search_count"], 1)
        self.assertEqual([f["read"] for f in progress()["files"]], [0, 0])
        for page in (4, 4, 3):
            self.read(key, page)
        data = progress()
        self.assertEqual(data["last_file"], 1)
        self.assertEqual([event["file"] for event in data["read_events"]], [2])
        self.assertNotIn("files", progress(known_files=data["file_version"]))
        self.assertEqual([(f["read"], f["total"]) for f in data["files"]], [(1,3),(1,1)])
        self.assertNotIn("private-source", str(data))
        self.read(key, 1)
        self.read(key, 2)
        self.submit(key, case_draft=DRAFT)
        self.assertEqual(progress()["draft"]["title"], DRAFT["title"])
        self.assertNotIn("draft", progress(known="review"))
        after = progress(known_files=data["file_version"])
        self.assertEqual(after["files"][0]["read"], 3)
        self.assertEqual([event["file"] for event in after["read_events"]], [2, 1])
        self.app.action.assert_not_called()
        self.post("cancel", id=key)
        self.assertNotIn("files",progress())
        self.assertNotIn("draft",progress())

    def test_jump_does_not_fake_complete_write_review(self):
        key = self.prepare("create_case", files=[("a.txt", b"x"*13000)])
        self.read(key)
        self.read(key, 3)
        found = self.call("stella_read_task", dict(task_id=key,find="xxx")).json()
        self.assertEqual(len(found["matches"]), 3)
        self.submit(key, status=409, case_draft=DRAFT)
        self.read(key, 2)
        self.assertEqual(self.submit(key, case_draft=DRAFT)["state"], "review")

    def test_study_scope_evidence_and_pack(self):
        from zipfile import ZipFile
        sources = ["knowledge", "fada", "files"]
        options = json.dumps(dict(sources=sources, format="知识包"))
        self.app.enable(case_materials=True, knowledge=True, article_details=False)
        self.prepare("study", case_id="1", text="争议", options=options, status=403)
        self.app.enable(case_materials=True, knowledge=True, article_details=True)
        key = self.prepare("study", case_id="1", text="争议", options=options)
        self.assertIn("不进行外部检索", self.read(key)["study"]["rules"])
        sample = self.call("stella_read_task", dict(task_id=key, source="files"))
        self.assertIn("可供读取", sample.text)
        self.assertNotIn("不应看到", sample.text)
        for src, word, evidence in [("knowledge", "示例检索", "实际命中"), ("files", "索引", "可供读取"),
                                    ("fada", "示例问题", "示例答复")]:
            r = self.call("stella_read_task", dict(task_id=key, source=src, query=word))
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIn(evidence, r.text)
            self.assertNotIn("私人注记", r.text)
            self.assertNotIn("/fictional", r.text)
        self.submit(key, result="# 研究报告\n\n示例答复")
        result = self.client.post(BASE + "/export", json={"id": key}, headers=self.headers)
        self.assertEqual(result.status_code, 200)
        with ZipFile(BytesIO(result.content)) as pack:
            self.assertEqual(len(pack.namelist()), 3)
            self.assertTrue(all(pack.read(n).startswith(b'PK') for n in pack.namelist()))
        doc = self.client.post(BASE + "/export", json={"id":key, "format":"docx"}, headers=self.headers)
        self.assertIn("wordprocessingml", doc.headers["content-type"])
        self.app.enable(case_materials=False)
        self.post("export", status=404, id=key)

    def test_study_article_reads_only_selected_text(self):
        import sqlite3
        full = "示例内容" * 1600 + "结尾"
        with sqlite3.connect(self.app.database) as conn:
            conn.execute("INSERT INTO articles (id,title,content) VALUES (9,'测试文章',?)", (full,))
        options = dict(sources=["article"], article_id=9, format="标准版")
        def prepare(status=200, **changes):
            return self.prepare("study", text="这篇文章讲了啥？", status=status, options=json.dumps({**options, **changes}))
        self.app.enable(knowledge=True, article_details=False)
        prepare(403)
        self.app.enable(knowledge=True, article_details=True)
        prepare(422, article_id=None)
        prepare(422, article_id=True)
        prepare(422, sources=["knowledge"])
        prepare(422, sources=["knowledge", "article"])
        prepare(404, article_id=17)
        key = prepare()
        first = self.read(key)
        self.assertEqual(first["study"]["article"], {"id":9, "title":"测试文章"})
        self.assertEqual(list(first["study"]["sources"]), ["article"])
        self.assertNotIn("这是全文", str(first))
        self.assertNotIn("测试笔记", str(first))
        self.assertNotIn("/private", str(first))
        self.assertEqual(self.call("stella_read_task", dict(task_id=key, source="knowledge", query="示例检索")).status_code, 403)
        self.assertEqual(first["attachments"][0]["last_page"], 2)
        last = self.read(key, first["next_page"])
        self.assertEqual(first["text"] + last["text"], full)
        self.assertIsNone(last["next_page"])
        self.submit(key, result="示例结论")
        mixed = prepare(sources=["article", "fada"], article_id=8)
        self.assertEqual(self.read(mixed)["text"], "这是全文。")
        self.submit(mixed, result="按需只分析指定文章，未使用法答网。")
        self.app.enable(article_details=False)
        self.read(mixed, status=404)

    def test_study_no_case_and_refuse_cross_source(self):
        options = dict(sources=["publicweb"], filters=["限定近三年"], format="专题版", side="被告")
        key = self.prepare("study", text="模拟争议", options=json.dumps(options))
        study = self.read(key)["study"]
        self.assertEqual(study["filters"], options["filters"])
        self.assertEqual(study["side"], "被告")
        self.assertIn("WorkBuddy 的公开网页", study["rules"])
        self.assertNotIn("专业案例库", study["rules"])
        self.assertNotIn("stella_read_task", study["rules"])
        self.assertEqual(self.call("stella_read_task", dict(task_id=key, source="files", query="索引")).status_code, 403)
        self.submit(key, result="测试资料")
        self.prepare("study", text="示例", options=json.dumps({**options, "sources":["files"]}), status=422)
        self.prepare("study", text="示例", options=json.dumps({**options, "sources":["other"]}), status=422)

    def test_workbuddy_external_search_is_not_a_stella_source(self):
        key = self.prepare("custom", text="检索相关法规")
        self.assertIn("WorkBuddy 中已授权", self.read(key)["instruction"])
        options = dict(sources=["database"], format="标准版")
        key = self.prepare("study", text="模拟争议", options=json.dumps(options))
        study = self.read(key)["study"]
        self.assertEqual(list(study["sources"]), ["database"])
        self.assertIn("案例库 MCP", study["rules"])
        self.assertIn("不调用 Stella 配置的外部 MCP", study["rules"])
        self.assertIn("去标识", study["rules"])
        self.assertNotIn("公开网页", study["rules"])
        for source in ("database", "publicweb", "knowledge"):
            r = self.call("stella_read_task", dict(task_id=key, source=source, query="示例"))
            self.assertEqual(r.status_code, 403)
        self.submit(key, result="专业库未授权，未完成检索")

    def filing_source(self, kind="civil"):
        from backend.automated_filing import register_automated_filing_routes
        from docx import Document
        from unittest.mock import AsyncMock
        self.no_ai = AsyncMock(side_effect=AssertionError("unexpected AI operation"))
        register_automated_filing_routes(self.client.app, self.app.get_db, call_ai=self.no_ai)
        self.app.enable(case_materials=True)
        root = self.app.runtime / "申请材料"
        root.mkdir()
        doc = Document()
        doc.add_paragraph("模拟申请内容")
        doc.add_paragraph("事实与理由\n未履行原文。\n此致\n示例法院")
        doc.save(root / "申请书.docx")
        doc.paragraphs[-1].text = "事实与理由\n第二个版本。\n此致\n示例法院"
        doc.save(root / "证明.docx")
        doc.save(root / ".hidden.docx")
        source = {"folder": str(root), "type": kind}
        files = self.post("filing-files", **source)["items"]
        self.assertEqual(len(files), 2)
        return dict(source, keys=[m["key"] for m in files])

    def bind_folder(self):
        from backend.case_automation import bind_case_folder, ensure_case_automation_schema, get_folder_binding
        root = self.app.runtime.resolve()
        with self.app.get_db() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT)")
        ensure_case_automation_schema(self.app.get_db)
        bind_case_folder(self.app.get_db, 1, str(root), root, root.stat())
        return get_folder_binding(self.app.get_db, 1)

    def approve(self, scope):
        ticket = self.post("case-review", case_id=1, scope=scope)
        self.assertEqual(ticket["recipient"], "WorkBuddy")
        return dict(scope, review_id=ticket["review_id"], approved_for=ticket["recipient"])

    def test_case_scope_whole_file_without_page_calls(self):
        self.headers["X-Stella-Materials"] = "originals-v1"
        self.app.enable(case_materials=True)
        self.bind_folder()
        path = self.app.runtime / "示例卷.pdf"
        scanned_bundle(path, repeats=4)
        scope = self.approve(dict(self.post("case-scope", case_id=1), paths=[path.name]))
        key = self.prepare("custom", case_id="1", text="只核实一处日期", case_scope=json.dumps(scope))
        info = self.read(key)
        self.assertIn("action=workspace", info["rule"])
        self.assertNotIn("优先用", info["rule"])
        item, = info["case_materials"]["items"]
        copy = self.material(key, "workspace", file_id=item["file_id"])
        self.assertEqual(Path(copy["workspace_file"]).read_bytes(), path.read_bytes())
        self.assertEqual(self.submit(key, result="仅核实指定日期。")["state"], "done")

    def test_local_folder_ticket_and_selection_without_case_grants(self):
        from backend.task_local_folders import scan
        root = self.app.runtime / "资料"
        root.mkdir()
        original = root / "凭证.txt"
        original.write_text("仅在调阅时可见", encoding="utf-8")
        self.headers["X-Stella-Materials"] = "originals-v1"
        with patch("backend.task_local_folders.choose", return_value=scan(root)):
            denied = self.client.post(BASE+"/folder-select", headers={"Origin":self.app.origin}, json={})
            self.assertEqual(denied.status_code, 403)
            selected = self.post("folder-select")
        self.assertEqual(selected["names"], ["凭证.txt"])
        self.assertNotIn(str(self.app.runtime), str(selected))
        self.assertNotIn("仅在调阅时可见", str(selected))
        options = json.dumps(dict(local_folders=[dict(selection=selected["selection"])]))
        self.prepare("custom", options=json.dumps(dict(local_folders=[dict(selection=str(root))])), status=409)
        self.prepare("custom", options=options, case_id="1", text="核对",
                     case_scope=json.dumps(dict(paths=["__CASE_ROOT__"])), status=403)
        key = self.prepare("custom", options=options)
        self.material(key, "list", status=409)
        read = self.read(key)
        self.assertNotIn("仅在调阅时可见", str(read))
        self.assertNotIn(str(root), str(read))
        self.assertEqual(read["case_materials"]["items"][0]["filename"], "资料/凭证.txt")
        self.assertEqual(self.material(key, "read", file_id=1)["text"], "仅在调阅时可见")
        (root / "另一份.txt").write_text("本次未授权", encoding="utf-8")
        self.prepare("custom", options=options, status=409)
        self.material(key, "read", file_id=2, status=403)
        original.write_text("变更版本", encoding="utf-8")
        self.material(key, "workspace", file_id=1, status=409)
        self.post("cancel", id=key)
        self.assertTrue(original.exists())

    def test_local_folder_large_project_uses_windows_picker_without_uploading_contents(self):
        from backend import platform_files, windows_picker
        from backend.workbuddy_tasks import MAX_UPLOAD
        self.headers["X-Stella-Materials"] = "originals-v1"
        root = self.app.runtime / "示例 项目"
        (root / "一审").mkdir(parents=True)
        with (root / "一审/卷宗.pdf").open("wb") as output:
            output.truncate(MAX_UPLOAD + 1)
        with patch.object(platform_files.sys, "platform", "win32"), \
                patch.object(windows_picker, "select_path", side_effect=[None, str(root)]) as picker:
            self.assertEqual(self.post("folder-select"), {"cancelled": True})
            picked = self.post("folder-select")
            self.assertEqual([call.args for call in picker.call_args_list], [("folder",), ("folder",)])
        self.assertEqual(picked["names"], ["一审/卷宗.pdf"])
        with patch("backend.codex_modes.stage", side_effect=AssertionError("unexpected upload")), \
                patch("backend.task_case_scope._copy", side_effect=AssertionError("unexpected read")):
            options = json.dumps(dict(local_folders=[dict(selection=picked["selection"])]))
            key = self.prepare("create_case", options=options)
            item, = self.read(key)["case_materials"]["items"]
            self.assertEqual(item["bytes"], MAX_UPLOAD + 1)
            self.assertEqual(self.submit(key, case_draft=DRAFT)["state"], "review")
            self.app.action.assert_not_called()

    def test_local_folder_archive_requires_explicit_opt_in_and_preserves_originals(self):
        from backend.task_local_folders import scan
        self.headers["X-Stella-Materials"] = "originals-v1"
        root = self.app.runtime / "待整理"
        (root / "子目录").mkdir(parents=True)
        (root / "子目录/归档.txt").write_bytes(b"original")
        with patch("backend.task_local_folders.choose", return_value=scan(root)):
            selected = self.post("folder-select")
        opts = dict(local_folders=[dict(selection=selected["selection"])])
        self.prepare("archive", case_id="1", options=json.dumps(opts), status=422)
        key = self.prepare("archive", [("其他.txt", b"foo")], case_id="1", options=json.dumps(opts))
        self.assertEqual([f["filename"] for f in self.read(key)["files"]], ["其他.txt"])
        self.assertEqual(self.material(key, "read", file_id=1)["text"], "original")
        self.post("cancel",id=key)
        options = json.dumps(dict(opts, archive_folders=True))
        self.prepare("archive", [("归档.txt", b"other")], case_id="1", options=options, status=422)
        key = self.prepare("archive", case_id="1", options=options)
        item, = self.read(key)["files"]
        self.assertEqual(item["filename"], "归档.txt")
        self.assertEqual(self.call("stella_add_material", dict(item, case_id=1)).status_code, 200)
        self.assertEqual(base64.b64decode(self.app.action.call_args.args[1]["content_base64"]), b"original")

    def test_dropped_folder_lifetime_and_bad_manifests(self):
        from backend import codex_modes
        opts = dict(local_folders=[dict(name="材料", paths=["原件/合同.txt"])])
        def send(options, status):
            response = self.client.post(BASE, headers=self.headers, data=dict(kind="custom",options=json.dumps(options)),
                                        files=[("folder_file", ("合同.txt", b"contract"))])
            self.assertEqual(response.status_code, status, response.text[:200])
            return response.json().get("id")
        self.headers["X-Stella-Materials"] = "originals-v1"
        send(opts, 422)
        self.headers["X-Stella-Folder-Drop"] = "1"
        send({},422)
        send(dict(local_folders=[dict(name="材料", paths=["../合同.txt"])]),422)
        workspace = codex_modes.workspace
        copies = []
        def remember(prefix):
            work = workspace(prefix)
            copies.append(Path(work.name))
            return work
        with patch.object(codex_modes,"workspace",side_effect=remember):
            send(dict(opts,workflow="unknown"),422)
            self.assertFalse(copies.pop().exists())
            key = send(opts, 200)
        self.assertEqual(len(copies), 2)
        self.assertTrue(all(path.exists() for path in copies))
        self.read(key)
        self.assertEqual(self.material(key, "read", file_id=1)["text"], "contract")
        self.submit(key, result="已核对")
        self.assertFalse(any(path.exists() for path in copies))

    def test_case_review_requires_correct_recipient_and_identical_files(self):
        self.app.enable(case_materials=True)
        self.bind_folder()
        root = self.app.runtime/"原件"
        root.mkdir()
        (root/"甲.txt").write_text("不进预览的正文")
        scope = dict(self.post("case-scope",case_id=1),paths=["原件/"])
        def send(choice, status=409):
            return self.prepare("custom", case_id="1", text="核对", status=status, case_scope=json.dumps(choice))
        send(scope)
        review = self.post("case-review", case_id=1, scope=scope)
        self.assertEqual(review["names"], ["原件/甲.txt"])
        self.assertNotIn("不进预览的正文", str(review))
        send(dict(scope,review_id=review["review_id"],approved_for="Codex"))
        choice = self.approve(scope)
        (root/"乙.txt").write_text("新增")
        send(choice)
        choice = self.approve(scope)
        send(choice,200)
        send(choice)

    def test_local_scope_for_questions(self):
        from backend import case_files, codex_tasks
        self.post("case-scope", 403, case_id=1)
        self.app.enable(case_materials=True)
        self.bind_folder()
        with self.app.get_db() as conn:
            conn.execute("DROP TABLE case_manager_local_file_index")
        case_files._ensure_schema(self.app.get_db)
        root = self.app.runtime
        (root/"往来").mkdir()
        (root/"往来"/"证言.txt").write_text("仅限所选证言，尾款九万。", encoding="utf8")
        (root/"账本.txt").write_text("范围外内容", encoding="utf8")
        (root/"来函.txt").write_text("已选来函。", encoding="utf8")
        (root/"跳转").symlink_to(root/"账本.txt")
        scope = self.post("case-scope", case_id=1)
        def submit(paths, status=200, binding=scope["binding"], **extra):
            choice = dict(scope, binding=binding, paths=paths)
            if status == 200:
                choice = self.approve(choice)
            return self.prepare("study" if extra else "custom", status=status, text="尾款多少？", case_id="1",
                                case_scope=json.dumps(choice), **extra)
        for paths in [["../账本.txt"], ["__CASE_ROOT__", "往来/"], ["跳转"], ["往来"]]:
            submit(paths, 400)
        submit(["来函.txt"], 409, "old")
        submit(["来函.txt"], 422, options=json.dumps({"sources":["files"],"format":"标准版"}))
        key = submit(["往来/", "来函.txt"])
        self.material(key, "list", status=409)
        info = self.read(key)
        self.assertIsNone(info["next_page"])
        self.assertNotIn("尾款九万", str(info))
        self.assertNotIn(str(root), str(info))
        self.assertNotIn("片段", info["rule"])
        items = info["case_materials"]["items"]
        self.assertEqual({i["filename"] for i in items}, {"往来/证言.txt", "来函.txt"})
        self.assertEqual(self.material(key, "list")["items"], items)
        self.assertNotIn("范围外内容", str(info))
        self.material(key, "read", file_id=3, status=403)
        self.material(key, "read", file_id=True, status=422)
        self.material(key, "read", file_id=1, path="../账本.txt", status=422)
        for i in reversed(items):
            row = self.material(key, "read", file_id=i["file_id"])
            self.assertEqual(row["text"], (root/i["filename"]).read_text())
        self.assertEqual(self.post("details", id=key)["case_opened"], 2)
        self.assertNotIn("stella_read_records", codex_tasks.tools_for(
            {"kind":"custom","case_scope":"selected"}, {"case_materials":True}))
        (root/"来函.txt").write_text("替换后的文件", encoding="utf8")
        changed = next(i for i in items if i["filename"] == "来函.txt")
        self.material(key, "read", file_id=changed["file_id"], status=409)
        self.app.enable(case_materials=False)
        self.material(key, "list", status=404)
        self.read(key, status=404)
        submit(["__CASE_ROOT__"], 403)

    def material(self, key, action, status=200, **params):
        response = self.call("stella_read_case_material", dict(task_id=key, action=action, **params))
        self.assertEqual(response.status_code, status, response.text[:240])
        return response.json()

    def test_agent_selects_any_original_without_stella_ranking(self):
        self.app.enable(case_materials=True)
        self.bind_folder()
        folder = self.app.runtime/"模拟凭证"
        folder.mkdir()
        for i in range(145):
            (folder/f"{i:03}.txt").write_text("例行会议议程。" if i < 144 else "正文"*30000+"尾款期限六日。",encoding="utf8")
        (self.app.runtime/"范围外.txt").write_text("尾款期限八日。",encoding="utf8")
        scope = self.post("case-scope", case_id=1)
        with patch("backend.case_folder_agent._rank", side_effect=AssertionError), \
                patch("backend.task_case_scope._copy", side_effect=AssertionError):
            key = self.prepare("custom", case_id="1", text="查找付款材料",
                               case_scope=json.dumps(self.approve(dict(scope, paths=["模拟凭证/"]))))
            manifest = self.read(key)["case_materials"]
            self.assertNotIn("例行会议", str(manifest))
        self.assertEqual(manifest["total"], 145)
        items = list(manifest["items"])
        while manifest["next_offset"] is not None:
            manifest = self.material(key, "list", offset=manifest["next_offset"])
            items += manifest["items"]
        self.assertEqual([r["file_id"] for r in items], list(range(1,146)))
        self.assertNotIn("范围外", str(items))
        (folder/"新增.txt").write_text("新增文件")
        self.assertEqual(self.material(key, "list")["total"], 145)
        self.material(key, "read", file_id=146, status=403)
        hits, cursor = [], {}
        while True:
            found = self.material(key, "search", query="尾款期限", **cursor)
            hits.extend(found["matches"])
            if not found["next"]:
                break
            cursor = found["next"]
        self.assertEqual([hit["file_id"] for hit in hits], [145])
        self.assertEqual(self.post("details", id=key)["case_opened"], 0)
        self.assertIn("例行会议", self.material(key, "read", file_id=1)["text"])
        text, cursor = "", {"file_id":145}
        while cursor:
            part = self.material(key, "read", **cursor)
            text += part["text"]
            cursor = part["next"]
        self.assertEqual(text, (folder/"144.txt").read_text())
        view = self.post("details", id=key)
        self.assertEqual((view["case_total"],view["case_opened"]), (145,2))
        self.assertNotIn(str(self.app.runtime), str(view))
        self.submit(key, result="已核对")
        self.material(key, "read", file_id=145, status=409)
        self.assertEqual(self.post("details", id=key)["case_opened"], 2)

    def test_case_access_requires_selection_and_stops_on_rebind(self):
        self.app.enable(case_materials=True)
        self.bind_folder()
        key = self.prepare("custom", case_id="1", text="普通关联")
        self.read(key)
        self.material(key, "list", status=403)
        self.submit(key, result="完成")
        root = self.app.runtime
        (root/"材料.txt").write_text("旧内容")
        scope = self.post("case-scope", case_id=1)
        key = self.prepare("study", case_id="1", text="分析材料", options=json.dumps({"format":"标准版","sources":[]}),
                           case_scope=json.dumps(self.approve(dict(scope, paths=["材料.txt"]))))
        self.read(key)
        self.assertEqual(self.material(key, "read", file_id=1)["text"], "旧内容")
        with self.app.get_db() as db:
            db.execute("DELETE FROM case_manager_folder_bindings WHERE case_id=1")
        self.material(key, "list", status=409)
        self.material(key, "read", file_id=1, status=409)

    def test_case_folder_scope(self):
        source = self.filing_source()
        root = self.bind_folder()["real_path"]
        self.post("filing-files", **source, case_id=1, status=409)
        scoped = dict(source, folder=root, subfolders=[source["folder"]])
        key = self.prepare("filing", case_id="1", options=json.dumps(scoped))
        info = self.read(key)
        self.assertEqual(len(info["filing"]["files"]), 2)
        self.assertNotIn(root, json.dumps(info, ensure_ascii=False))
        self.assertEqual(info["case"]["case_id"], 1)

    def test_objection_complaint_uses_civil_template_and_review(self):
        from docx import Document
        source = self.filing_source("execution")
        root = self.app.runtime / "申请材料"
        doc = Document()
        doc.add_paragraph("民事起诉状\n原告（保全申请人）：甲公司\n被告（案外人）：乙\n"
                          "第三人（被保全人）：丙公司\n诉讼请求：判决继续保全查封。\n"
                          "事实与理由：此前为合同纠纷，法院作出执行异议裁定，现依法提起本案诉讼。")
        doc.save(root / "0.docx")
        doc.save(root / "原告民事起诉状（副本）.docx")
        source["keys"] = [m["key"] for m in self.post("filing-files", **source)["items"]
                          if m["name"] in ("0.docx", "原告民事起诉状（副本）.docx")]
        key = self.prepare("filing", options=json.dumps(source))
        info = self.read(key)["filing"]
        self.assertEqual(info["type"], "一审民商事诉讼")
        self.assertIn("申请执行人执行异议之诉", info["rules"])
        self.assertIn("third_parties", info["filing_draft"]["facts"])
        self.assertNotIn("execution_application", info["categories"])
        self.read(key, 2)
        materials = [dict(file_id=i, category="complaint", selected=i == 1) for i in (1, 2)]
        self.submit(key, status=422, filing_draft=dict(
            facts=dict(request="继续保全", applicants=[{"name":"甲公司"}]), materials=materials))
        self.assertFalse(self.client.get("/api/automated-filing/jobs").json()["jobs"])
        facts = dict(court_name="示例法院", cause="执行异议之诉", plaintiffs=[{"name":"甲公司"}],
                     defendants=[{"name":"乙"}], third_parties=[{"name":"丙公司"}],
                     lawsuit_request="判决继续保全查封。", facts_reason="原文")
        self.submit(key, filing_draft=dict(facts=facts, materials=materials))
        job_id = self.post("details", id=key)["receipt"]["filing_id"]
        job = self.client.get(f"/api/automated-filing/jobs/{job_id}").json()
        self.assertEqual(job["facts"]["filing_kind"], "civil")
        self.assertEqual(job["facts"]["case_type"], "民事一审")
        self.assertEqual(job["facts"]["cause"], "申请执行人执行异议之诉")
        self.assertEqual(job["facts"]["case_name"], "甲公司与乙、第三人丙公司申请执行人执行异议之诉")
        self.assertTrue(job["ai"]["defaulted_case_name"])
        self.assertFalse(job["facts"].get("claim_amount"))
        self.assertEqual(job["facts"]["defendants"], ["乙"])
        self.assertEqual(job["facts"]["third_parties"], ["丙公司"])
        self.assertEqual(job["materials"][0]["label"], "民事起诉状")
        self.assertFalse(self.client.get("/api/automated-filing/jobs?filing_kind=execution").json()["jobs"])
        self.no_ai.assert_not_called()

    def test_auto_filing_checks_only_selected_pleadings_and_preserves_real_execution(self):
        from docx import Document
        source = self.filing_source("auto")
        root = self.app.runtime / "申请材料"
        self.prepare("filing", options=json.dumps(source), status=422)
        for name, text in [
                ("一.docx", "民 事 起 诉 状\n原告（案外人）：甲\n被告（申请执行人）：乙\n诉讼请求：停止执行。"),
                ("二.docx", "强制执行申请书\n申请执行人：乙\n申请执行生效判决。"),
                ("三.docx", "民事判决书\n案由：案外人执行异议之诉")]:
            doc = Document()
            doc.add_paragraph(text)
            doc.save(root / name)
        files = {m["name"]: m["key"] for m in self.post("filing-files", **source)["items"]}
        def choose(*names):
            return json.dumps(dict(source, keys=[files[n + ".docx"] for n in names]))
        self.prepare("filing", options=choose("一", "二"), status=422)
        self.assertEqual(self.read(self.prepare("filing", options=choose("一")))["filing"]["type"], "一审民商事诉讼")
        with self.app.get_db() as conn:
            conn.execute("UPDATE case_manager_cases SET case_type='案外人执行异议之诉' WHERE id=1")
        source.update(folder=self.bind_folder()["real_path"], subfolders=[str(root)])
        linked = self.prepare("filing", case_id="1", options=choose("证明"))
        self.assertEqual(self.read(linked)["filing"]["type"], "一审民商事诉讼")
        key = self.prepare("filing", case_id="1", options=choose("二", "三"))
        filing = self.read(key)["filing"]
        self.assertEqual(filing["type"], "申请执行")
        self.read(key, 2)
        self.submit(key, filing_draft=dict(facts={"case_name":"案外人执行异议之诉", "court_name":"示例法院"},
                    materials=[dict(file_id=m["file_id"], selected=True,
                                    category="execution_application" if m["name"] == "二.docx" else "enforcement_basis")
                               for m in filing["files"]]))
        self.assertEqual(len(self.client.get("/api/automated-filing/jobs?filing_kind=execution").json()["jobs"]), 1)
        # The filing subject and the linked case title are distinct search fields.
        self.headers["X-Stella-History"] = "1"
        for operation in ("search", "history"):
            row, = self.post(operation, query="示例合同争议 执行异议")["items"]
            self.assertEqual(row["subject"], "案外人执行异议之诉")
            self.assertIs(row["has_draft"], False)
            self.assertFalse(self.post(operation, query="示例合同争议 未出现")["items"])

    def test_civil_filing_local_review_only(self):
        source = self.filing_source()
        key = self.prepare("filing", options=json.dumps(source))
        info = self.read(key)
        self.assertEqual(info["filing"]["type"], "一审民商事诉讼")
        self.assertNotIn(source["folder"], json.dumps(info, ensure_ascii=False))
        facts = {"case_name":"匿名研究案", "court_name":"示例法院", "cause":"买卖合同纠纷",
                 "lawsuit_request":"模拟请求", "plaintiffs":[{"name":"甲公司","identity_type":"legal_entity"}],
                 "defendants":[{"name":"示例乙", "mobile":"13800000001、13800000002"}], "facts_reason":"示例事实"}
        mat = [{"file_id":1,"category":"complaint","selected":True}, {"file_id":2,"category":"evidence","selected":True}]
        draft = {"facts":facts, "materials":mat}
        self.submit(key, filing_draft=draft, status=409)
        self.assertEqual(self.read(key,2)["file_id"],2)
        for bad in [{**draft,"facts":dict(facts, api_draft_id="fake")}, {**draft,"materials":[mat[0],mat[0]]},
                    {**draft,"materials":[mat[0],dict(mat[1],path="/private")]}]:
            self.submit(key, filing_draft=bad, status=422)
        self.submit(key, result="已发送", status=422)
        self.submit(key, filing_draft=draft)
        self.submit(key, filing_draft=draft)
        receipt = self.post("details",id=key)["receipt"]
        job = self.client.get("/api/automated-filing/jobs/"+str(receipt["filing_id"])).json()
        self.assertEqual(job["facts"]["party_details"]["plaintiffs"][0]["name"], "甲公司")
        self.assertEqual(job["facts"]["party_details"]["defendants"][0]["mobile"], "13800000001")
        self.assertEqual(job["facts"]["defendants"], ["示例乙"])
        self.assertEqual(job["facts"]["lawsuit_request"], "模拟请求")
        self.assertEqual(job["facts"]["case_name"], "匿名研究案")
        self.assertEqual(job["materials"][1]["category"], "evidence")
        self.assertTrue(job["materials"][1]["selected"])
        self.assertEqual(job["status"], "review_ready")
        self.assertEqual(len(self.client.get("/api/automated-filing/jobs?filing_kind=civil").json()["jobs"]), 1)
        with self.app.get_db() as db:
            db.execute("""INSERT INTO automated_filing_jobs(folder_path,real_path,facts_json,created_at,updated_at)
                          VALUES ('/local','/other','{"case_name":"其他来源"}','2099-01-01','2099-01-01')""")
        history = "/api/workbuddy/activity?category=filing"
        row, = self.client.get(history + "&kind=write").json()["items"]
        self.assertEqual(row["subject"], facts["case_name"])
        self.assertEqual(row["details"]["法院"], facts["court_name"])
        self.assertEqual(row["open_in_stella"], "/automation-filing?job_id=" + str(job["id"]))
        self.assertIn("回填本地", row["summary"])
        self.assertEqual(self.client.get(history + "&status=failed").json()["items"], [])
        whole = self.client.get(history).json()["items"]
        self.assertEqual(whole, [row])
        self.assertEqual([step["status"] for step in row["steps"]], ["success"] + ["failed"] * 5 + ["success"])
        self.assertEqual(row["steps"][-1]["label"], "回填立案材料")
        self.assertEqual(self.client.post("/api/workbuddy/activity/search", headers=self.headers,
                                         json={"query":"匿名研究"}).json()["items"], whole)
        for private in ("其他来源", "甲公司", "示例乙", "模拟请求", "示例事实", key, source["folder"]):
            self.assertNotIn(private, str(whole))
        self.no_ai.assert_not_called()

    def test_external_filing_profile_completion(self):
        source = self.filing_source("execution")
        with self.app.get_db() as conn:
            conn.execute("CREATE TABLE case_manager_clients(name,identity_code,address,phone,nationality,filing_profile_json)")
            conn.execute("INSERT INTO case_manager_clients VALUES (?,?,?,?,?,?)",
                         ("委托甲","ABC","旧址","本地电话","中国",'{"confirmed":true}'))
            conn.execute("CREATE TABLE case_manager_opponents(name,identity_code,address,phone,legal_representative_mobile)")
            conn.execute("INSERT INTO case_manager_opponents VALUES ('对方乙','BCD','档案地址','旧号码','旧手机')")
            conn.execute("INSERT INTO automated_filing_agent_profiles(name,document_number,practice_number,law_firm,mobile,updated_at) "
                         "VALUES ('代理甲','本地证号','执业编号','某律所','13800001234','2026')")
        key = self.prepare("filing", options=json.dumps(source))
        flow = self.read(key)
        self.read(key, 2)
        self.assertNotIn("本地证号", str(flow))
        facts = dict(court_name="示例法院", basis_document_number="（2026）粤01民终1号", basis_type="民事判决书",
                     target_types="金钱、金钱给付", monetary_amount="120.50", request="示例请求",
                     applicants=[dict(name="委托甲", document_number="abc", address="新址", identity_type="legal_entity")],
                     respondents=[dict(name="对方乙", document_number="BCD", identity_type="legal_entity", nationality="中国")],
                     agents=[dict(name="代理甲", law_firm="某律所", address="示例地址")])
        conflict = "两份申请书的金额不一致，请选择版本"
        draft = dict(facts=facts, review_notes=["", conflict, " " + conflict],
                     materials=[dict(file_id=1, category="execution_application", selected=True),
                                dict(file_id=2, category="enforcement_basis", selected=True)])
        result = self.submit(key, filing_draft=draft)
        self.assertNotIn("本地证号", str(result))
        job_id = self.post("details", id=key)["receipt"]["filing_id"]
        job = self.client.get(f"/api/automated-filing/jobs/{job_id}").json()
        self.assertEqual(job["ai"]["review_notes"], [conflict])
        self.assertEqual(len(job["ai"]["local_sources"]), 3)
        self.assertIn("执业证号", str(job["ai"]["local_sources"]))
        self.assertNotIn("本地证号", str(job["ai"]["local_sources"]))
        saved = job["facts"]
        party, = saved["applicants"]
        self.assertEqual((party["mobile"], party["nationality"], party["address"]), ("本地电话","中国","新址"))
        self.assertNotIn("confirmed", party)
        other, = saved["respondents"]
        self.assertEqual(other["address"], "档案地址")
        self.assertNotIn("旧号码", str(other))
        self.assertNotIn("旧手机", str(other))
        self.assertEqual(saved["agents"][0]["document_number"], "本地证号")
        self.assertEqual((saved["basis_type"], saved["target_types"]), ("民商", "金钱给付"))
        self.assertEqual(saved["monetary_amount"], "120.50")
        self.assertEqual(job["execution_preflight"], [])
        self.no_ai.assert_not_called()

    def test_external_execution_does_not_guess_disputed_labels_or_amounts(self):
        from backend.workbuddy_filing import _execution_labels
        from backend.execution_court import execution_preflight
        facts = dict(basis_document_number="（2026）粤01刑终1号", basis_type="民事判决书",
                     target_types="金钱、其他", monetary_amount="")
        _execution_labels(facts)
        self.assertEqual(facts["basis_type"], "民事判决书")
        self.assertEqual(facts["target_types"], "金钱、其他")
        self.assertTrue({"basis_type", "target_types"} <= {i["field"] for i in execution_preflight(facts, [])})
        facts.update(target_types="给付金钱、行为", target_behavior="交付物品")
        _execution_labels(facts)
        self.assertEqual(facts["target_types"], "金钱给付、行为")
        self.assertIn("monetary_amount", {i["field"] for i in execution_preflight(facts, [])})

    def test_previous_civil_review_title_preserves_user_values(self):
        self.filing_source()
        facts = dict(cause="买卖合同纠纷", plaintiffs=["甲公司","乙公司"], defendants=["丙"])
        with self.app.get_db() as conn:
            for i, (status, change) in enumerate([
                    ("review_ready", {}), ("review_ready", {"defendants":[]}),
                    ("review_ready", {"case_name":"人工选择的名称"}), ("confirmed", {}),
                    ("review_ready", {"api_draft_id":"existing"})], 1):
                conn.execute("""INSERT INTO automated_filing_jobs
                    (id,folder_path,real_path,status,facts_json,created_at,updated_at)
                    VALUES (?, '/local',?,?,?, '2026', '2026')""",
                    (i, f"codex:sample-{i}", status, json.dumps(dict(facts, **change))))
            conn.commit()
        jobs = [self.client.get(f"/api/automated-filing/jobs/{i}").json() for i in range(1,6)]
        self.assertEqual([job["facts"].get("case_name") for job in jobs],
                         ["甲公司、乙公司与丙买卖合同纠纷", None, "人工选择的名称", None, None])
        self.assertTrue(jobs[0]["defaulted_case_name"])
        with self.app.get_db() as conn:
            self.assertEqual(json.loads(conn.execute("select facts_json from automated_filing_jobs where id=1").fetchone()[0]),facts)
        self.no_ai.assert_not_called()

    def test_external_civil_fill_leaves_decisions_to_user(self):
        source = self.filing_source()
        with self.app.get_db() as conn:
            conn.execute("CREATE TABLE case_manager_clients(name,client_type,identity_code,address)")
            conn.execute("INSERT INTO case_manager_clients VALUES ('委托甲公司','单位','ID01','本案地址')")
            conn.execute("INSERT INTO automated_filing_agent_profiles(name,document_number,practice_number,law_firm,updated_at) "
                         "VALUES ('代理乙','本地证号','LAW02','某律所','2026')")
        key = self.prepare("filing", options=json.dumps(source))
        self.read(key)
        self.read(key, 2)
        facts = dict(plaintiffs=[dict(name="委托甲公司", identity_type="legal_entity", address="本案地址")],
                     representation_mode="lawyer_agent", agents=[dict(name="代理乙", practice_number="LAW02")])
        self.submit(key, filing_draft=dict(facts=facts,
                    materials=[dict(file_id=1, category="complaint", selected=True),
                               dict(file_id=2, category="identity", selected=True)]))
        job_id = self.post("details", id=key)["receipt"]["filing_id"]
        job = self.client.get(f"/api/automated-filing/jobs/{job_id}").json()
        self.assertFalse(job["ai"]["review_notes"])
        self.assertEqual(job["facts"]["party_details"]["plaintiffs"][0]["document_number"], "ID01")
        self.assertEqual(job["facts"]["agent"]["document_number"], "本地证号")
        self.assertNotIn("electronic_delivery", job["facts"]["agent"])
        self.assertFalse(job.get("confirmed_at"))
        self.no_ai.assert_not_called()

    def test_external_filing_rejects_ambiguous_profiles(self):
        from backend.execution_filing import complete_filing_profiles
        self.filing_source()
        with self.app.get_db() as conn:
            conn.execute("CREATE TABLE case_manager_clients(name,identity_code,address)")
            conn.executemany("INSERT INTO case_manager_clients VALUES (?,?,?)",
                             [("重名","A","旧址"),("重名","B","旧址"),("仅姓名","A","旧址"),("不同人","A","旧址")])
            conn.execute("INSERT INTO automated_filing_agent_profiles(name,document_number,practice_number,law_firm,updated_at) "
                         "VALUES ('同名律师','本地证号','本地执业号','某律所','2026')")
            group = dict(applicants=[dict(name="重名", document_number="A"),dict(name="仅姓名"),
                                     dict(name="不同人", document_number="B")],
                         agents=[dict(name="同名律师", law_firm="某律所", practice_number="冲突"),
                                 dict(name="同名律师", law_firm="不同律所"), dict(name="同名律师")])
            sources, notes = [], []
            complete_filing_profiles(conn, group, notes, local_sources=sources)
            self.assertFalse(sources)
            self.assertEqual(len(notes), 1)
            single = dict(agents=[dict(name="同名律师", law_firm="某律所", practice_number="冲突")])
            complete_filing_profiles(conn, single, notes, local_sources=sources)
            self.assertEqual(len(notes), 2)
            self.assertNotIn("本地证号", str(single))
            self.assertNotIn("旧址", str(group))
            self.assertNotIn("本地证号", str(group))

    def test_execution_property_details_require_matching_respondents_and_real_content(self):
        source = self.filing_source("execution")
        key = self.prepare("filing", options=json.dumps(source))
        self.read(key)
        self.read(key, 2)
        facts = {"respondents": [{"name": "示例乙", "document_number": "TEST002"}]}
        clue = dict(file_id=2, category="property_clues", selected=True, property_respondents=["TEST002"])
        draft = dict(facts=facts, materials=[dict(file_id=1, category="execution_application", selected=True), clue])
        entry = dict(document_number="TEST002", content="示例银行，账号000005，已冻结50元。", pages="2")
        self.submit(key, filing_draft=draft, status=422)
        for bad in ([], [dict(entry, content="证明.docx")], [dict(entry, content="详见附件")],
                    [dict(entry, document_number="TEST001")], [entry, entry], [dict(entry, path="local")]):
            clue["property_clues"] = bad
            self.submit(key, filing_draft=draft, status=422)
        clue["property_clues"] = [entry]
        self.submit(key, filing_draft=draft)
        job, = self.client.get("/api/automated-filing/jobs?filing_kind=execution").json()["jobs"]
        self.assertEqual(job["materials"][1]["property_clues"], [entry])
        self.assertNotIn("000005", str(self.client.get("/api/workbuddy/activity?kind=write").json()))
        self.no_ai.assert_not_called()

    def test_execution_filing_keeps_account_unconfirmed(self):
        source = self.filing_source("execution")
        key = self.prepare("filing", options=json.dumps(source))
        self.read(key)
        self.read(key,2)
        facts = {"court_name":"示例法院", "basis_document_number":"模拟文号", "applicants":[{"name":"匿名甲"}],
                 "respondents":[{"name":"匿名乙"}], "request":"给付", "execution_reason":"未履行",
                 "payment_account":{"holder":"匿名甲","account_number":"00000000","bank_name":"示例银行"}}
        draft = {"facts":facts,"materials":[{"file_id":1,"category":"execution_application","selected":True},
                                             {"file_id":2,"category":"payment_account_source","selected":True}]}
        self.submit(key, filing_draft={**draft, "facts":dict(facts, payment_account={"confirmed": True})}, status=422)
        self.submit(key, filing_draft=draft)
        job = self.client.get("/api/automated-filing/jobs?filing_kind=execution").json()["jobs"][0]
        self.assertEqual(job["facts"]["request"], "给付")
        saved = self.client.get("/api/automated-filing/jobs/"+str(job["id"])).json()["facts"]
        self.assertEqual(saved["execution_reason"], "未履行原文。")
        self.assertEqual(saved["execution_reason_source"]["document"], "申请书.docx")
        self.assertFalse(job["facts"]["payment_account"]["confirmed"])
        self.assertFalse(job["materials"][1]["selected"])
        self.assertNotIn("execution_run", job["facts"])
        row, = self.client.get("/api/workbuddy/activity?category=filing&kind=write").json()["items"]
        self.assertEqual(row["details"]["立案类型"], "申请执行")
        self.assertIn("模拟文号", str(row))
        for private in ("00000000", "示例银行", "匿名甲", "申请书.docx"):
            self.assertNotIn(private, str(row))
        self.no_ai.assert_not_called()

    def test_execution_write_uses_only_confirmed_job_and_no_stella_model(self):
        from unittest.mock import AsyncMock
        source = self.filing_source("execution")
        key = self.prepare("filing", options=json.dumps(source))
        self.read(key)
        self.read(key, 2)
        party = dict(identity_type="legal_entity", nationality="中国", address="示例地址")
        attorney = dict(name="示例律师", document_number="TEST-ID", practice_number="TEST-LAW",
                        law_firm="示例律所", mobile="13800000001", address="示例代理人地址",
                        nationality="中国", legal_aid="否", electronic_delivery="否")
        facts = dict(court_name="示例法院", basis_type="民商", basis_number="（2025）示01民初1号",
                     case_name="示例申请执行", representation_mode="lawyer_agent",
                     target_types="金钱给付", monetary_amount="110", request="支付模拟款项",
                     applicants=[dict(party, name="甲公司", document_number="TEST-A")],
                     respondents=[dict(party, name="乙公司", document_number="TEST-B")], agents=[attorney])
        materials = [dict(file_id=1, category="execution_application", selected=True),
                     dict(file_id=2, category="enforcement_basis", selected=True)]
        writer = AsyncMock()
        with patch("backend.automated_filing._active_account_id", return_value="anonymous"), \
             patch("backend.execution_court.run_execution_draft", writer), \
             patch("backend.execution_filing.execution_document_selection", self.no_ai):
            self.submit(key, filing_draft=dict(facts=facts, materials=materials))
            job_id = self.post("details", id=key)["receipt"]["filing_id"]
            url = f"/api/automated-filing/jobs/{job_id}"
            job = self.client.get(url).json()
            self.assertEqual(job["execution_preflight"], [])
            self.assertEqual(self.client.post(url+"/short-name").json(), {"short_name":""})
            self.assertEqual(self.client.post(url+"/reclassify-materials", json={}).status_code, 409)
            self.assertEqual(self.client.post(url+"/ai-extract", json={"execution_payment_only":True,
                             "expected_revision":job["revision"]}).status_code, 409)
            saved = self.client.post(url+"/execution-save", json={"expected_revision":job["revision"],
                                     "facts":job["facts"], "materials":job["materials"]})
            self.assertEqual(saved.status_code, 200, saved.text[:180])
            writer.assert_not_called()
            request = {"expected_revision":saved.json()["revision"]}
            blocked = self.client.post(url+"/execution-run", json=request)
            self.assertEqual(blocked.status_code, 422)
            self.assertIn("对方当事人电话",blocked.text)
            writer.assert_not_called()
            write = self.client.post(url+"/execution-run", json={**request,"opponent_phones_confirmed":True})
            self.assertEqual(write.status_code, 200, write.text[:180])
            writer.assert_awaited_once()
            self.assertIsNone(writer.await_args.kwargs["classify_document"])
            self.assertEqual(writer.await_args.args[0]["agents"][0]["electronic_delivery"], "否")
            self.assertEqual(writer.await_args.args[0]["execution_reason"], "未履行原文。")
            self.assertEqual([m["category"] for m in writer.await_args.args[1]], ["execution_application", "enforcement_basis"])
            self.no_ai.assert_not_called()

    def test_execution_conflicting_versions(self):
        source = self.filing_source("execution")
        key = self.prepare("filing", options=json.dumps(source))
        self.read(key)
        self.read(key, 2)
        mapping = [{"file_id":i, "category":"execution_application", "selected":True} for i in (1, 2)]
        self.submit(key, filing_draft={"facts":{"court_name":"示例法院","execution_reason":"概括"}, "materials":mapping})
        job_id = self.post("details", id=key)["receipt"]["filing_id"]
        facts = self.client.get(f"/api/automated-filing/jobs/{job_id}").json()["facts"]
        self.assertIn("不一致", facts["execution_reason_issue"])
        self.assertFalse(facts.get("execution_reason"))
        self.no_ai.assert_not_called()

    def test_filing_inventory_includes_entire_selected_tree(self):
        source = self.filing_source("auto")
        root = self.app.runtime / "申请材料"
        folder = root / "原告方材料（同时供一张网自动化立案使用）"
        auth = folder / "#委托合同及授权"
        nested = folder / "证据" / "第三组"
        nested.mkdir(parents=True)
        auth.mkdir()
        (auth / "所函.docx").write_bytes(b"a")
        (auth / "业务审批表_示例.docx").write_bytes(b"b")
        (folder / "民事起诉状.docx").write_bytes(b"c")
        (folder / "清单.xlsx").write_bytes(b"d")
        (folder / "同名.pdf").write_bytes(b"e")
        (nested / "同名.pdf").write_bytes(b"f")
        for number in range(60):
            (nested / f"{number}.pdf").write_bytes(b"fixture")
        direct = self.post("filing-files", folder=str(folder), type="auto")
        scoped = self.post("filing-files", subfolders=[str(folder), str(nested)], **source)
        whole = self.post("filing-files", **source)
        self.assertEqual(len(direct["items"]), 64)
        self.assertEqual(len(whole["items"]), 66)
        self.assertEqual({row["key"] for row in direct["items"]}, {row["key"] for row in scoped["items"]})
        self.assertCountEqual(direct["omitted_reasons"].values(), ["律所内部审批表", "不支持的格式"])
        listed = {folder / item["relative_path"] for item in direct["items"]}
        listed.update(folder / name for name in direct["omitted"])
        self.assertEqual(listed, {path for path in folder.rglob("*") if path.is_file()})
        self.no_ai.assert_not_called()

    def test_filing_inventory_reports_inaccessible_subfolder(self):
        source = self.filing_source()
        import os
        scan = os.scandir
        blocked = self.app.runtime / "申请材料" / "待授权目录"
        blocked.mkdir()

        def restricted(path):
            if str(path) == str(blocked.resolve()):
                raise PermissionError(13, "denied", str(blocked))
            return scan(path)

        with patch("os.scandir", side_effect=restricted):
            self.assertIn("待授权目录", str(self.post("filing-files", status=422, **source)))

    def test_filing_goal_whole_delivery_without_reading_checklist(self):
        self.headers["X-Stella-Materials"] = "originals-v1"
        source = self.filing_source("execution")
        folder = Path(source["folder"])
        scanned_bundle(folder / "续封裁定及清单.pdf", repeats=2)
        connector_judgment(folder / "民事判决书.pdf", 12)
        source["keys"] = [m["key"] for m in self.post("filing-files", **source)["items"]]
        key = self.prepare("filing", options=json.dumps(source), text="注意区分执行法院与裁判法院")
        info = self.read(key)
        self.assertIsNone(info["next_page"])
        self.assertEqual(len(info["workspace_files"]), 3)
        for item in info["workspace_files"]:
            self.assertEqual(Path(item["workspace_file"]).read_bytes(), (folder / item["name"]).read_bytes())
        self.assertNotIn("民事判决书.pdf", str(info))
        self.assertEqual(info["user_request"], "注意区分执行法院与裁判法院")
        prompt = info["instruction"] + info["rule"] + info["filing"]["rules"]
        for term in ("完整副本", "阅读范围", "filing_draft", "禁止登录或操作官网", "已冻结金额", "review_notes"):
            self.assertIn(term, prompt)
        self.assertNotRegex(prompt, "逐页|逐份核查|完整核对|核对整份|页图逐张|next_page")

    def test_execution_attachments_skip_pdf_and_recheck_version(self):
        import fitz
        source = self.filing_source("execution")
        root = self.app.runtime / "申请材料"
        doc = root / "00民事判决书.pdf"
        connector_judgment(doc, 12)
        source["keys"] = [m["key"] for m in self.post("filing-files", **source)["items"] if m["name"] != "证明.docx"]
        with patch.object(fitz, "open", side_effect=AssertionError("opened an upload-only judgment")):
            key = self.prepare("filing", options=json.dumps(source))
            data = self.read(key)
            self.assertEqual(data["file_id"], 2)
            self.assertIsNone(data["next_page"])
            self.assertNotIn(doc.name, str(data))
            self.read(key, 2, status=422)
            draft = dict(facts=dict(court_name="执行法院",basis_document_number="（2026）粤01民终1号",
                                    basis_number="（2025）粤0101民初1号", basis_issuer="示例法院"),
                         materials=[dict(file_id=2,category="execution_application",selected=True)])
            self.submit(key, filing_draft=dict(draft, materials=[]), status=422)
            self.submit(key, filing_draft=draft)
            again = self.prepare("filing", options=json.dumps(source))
            self.read(again)
            doc.write_bytes(b"changed")
            self.submit(again, filing_draft=draft, status=409)

    def test_execution_missing_issuer_uses_only_matching_native_heading(self):
        from backend.workbuddy_filing import _complete_basis_from_headers, prepare
        import fitz
        source = self.filing_source("execution")
        root = self.app.runtime / "申请材料"
        for name, court, number in (("一审判决书", "甲市人民法院", "（2025）粤0101民初1号"),
                                    ("二审判决书", "乙市中级人民法院", "（2026）粤01民终2号")):
            with fitz.open() as pdf:
                pdf.new_page().insert_textbox(fitz.Rect(20,20,500,600), court+"\n民事判决书\n"+number,
                                               fontname="china-s", fontsize=12)
                pdf.new_page()
                pdf.save(root / (name+".pdf"))
        source["keys"] = [m["key"] for m in self.post("filing-files", **source)["items"]]
        _, prepared = prepare(None,source,None)
        facts = dict(basis_document_number="（2026）粤01民终2号",court_name="执行法院")
        original = fitz.Page.get_text
        def only_heading(page,*args,**kwargs):
            self.assertEqual(page.number,0)
            return original(page,*args,**kwargs)
        with patch.object(fitz.Page,"get_text",only_heading), patch.object(fitz.Page,"get_pixmap",side_effect=AssertionError()):
            _complete_basis_from_headers(facts,prepared)
            self.assertEqual(facts["basis_issuer"], "乙市中级人民法院")
            self.assertNotIn("basis_number",facts)
            self.assertEqual(facts["court_name"], "执行法院")
            missing = dict(basis_document_number="（2026）粤01民终3号")
            _complete_basis_from_headers(missing,prepared)
            self.assertNotIn("basis_issuer",missing)
            cited = dict(execution_reason="原审（2025）粤0101民初1号，二审（2026）粤01民终2号。")
            _complete_basis_from_headers(cited,prepared)
            self.assertIn("民初1号",cited["basis_number"])
            self.assertIn("民终2号",cited["basis_document_number"])
            self.assertEqual(cited["basis_issuer"],"乙市中级人民法院")
            single = dict(execution_reason="仅提及（2025）粤0101民初1号。")
            _complete_basis_from_headers(single,dict(prepared, basis_attachments=prepared["basis_attachments"][:1]))
            self.assertNotIn("basis_document_number",single)

    def test_workbuddy_judgment_batches_keep_scans_and_reread(self):
        source = self.filing_source("civil")
        name = "二审判决书.pdf"
        connector_judgment(self.app.runtime / "申请材料" / name, 20)
        source["keys"] = [m["key"] for m in self.post("filing-files", **source)["items"] if m["name"] == name]
        key = self.prepare("filing", options=json.dumps(source))
        page, calls, seen, images = 1, 0, [], []
        while page:
            data = self.read(key, page)
            calls += 1
            seen.extend([page] + [x["page"] for x in data.get("additional_parts", [])])
            if "image_jpeg" in data:
                images.append(page)
            self.assertNotIn("_text_layer", data)
            page = data["next_page"]
        self.assertEqual(seen, list(range(1,21)))
        self.assertLess(calls, 12)
        self.assertEqual(images, [1,2,3,5,18,19,20])
        self.assertIn("image_jpeg", self.read(key, 8))

    def test_filing_pdf_on_demand_stays_bound_to_selected_bytes(self):
        import fitz
        source = self.filing_source("auto")
        path = self.app.runtime / "申请材料" / "强制执行申请书.pdf"
        with fitz.open() as pdf:
            pdf.new_page()
            pdf.new_page().insert_text((70, 80), "second")
            pdf.save(path)
        source["keys"] = [m["key"] for m in self.post("filing-files", **source)["items"] if m["name"] == path.name]
        with patch.object(fitz.Page, "get_pixmap", side_effect=AssertionError("eager scan")):
            key = self.prepare("filing", options=json.dumps(source))
        path.write_bytes(b"replaced")
        first = self.read(key)
        self.assertEqual(first["next_page"], 2)
        self.assertIn("image_jpeg", first)
        self.assertNotIn("_scan", first)
        self.assertTrue(first["filing"]["files"][0]["visual"])
        self.submit(key, status=409, filing_draft={})
        second = self.read(key, 2)
        self.assertIn("second", second["text"])
        self.assertIn("image_jpeg", second)
        self.assertIsNone(second["next_page"])
        self.submit(key, status=409, filing_draft=dict(facts={"court_name":"测试法院"},
            materials=[dict(file_id=1, category="execution_application", selected=True)]))

    def test_image_application_transcript_source(self):
        from PIL import Image
        source = self.filing_source("execution")
        Image.new("RGB", (90, 90), "white").save(self.app.runtime / "申请材料" / "扫描.png")
        source["keys"] = [m["key"] for m in self.post("filing-files", **source)["items"] if m["name"].endswith(".png")]
        key = self.prepare("filing", options=json.dumps(source))
        self.assertTrue(self.read(key)["filing"]["files"][0]["visual"])
        draft = {"facts":{"court_name":"示例法院"}, "materials":[{"file_id":1,"category":"execution_application","selected":True}]}
        text = "申请书\n事实与理由\n模拟转录。\n此致"
        self.submit(key, filing_draft=dict(draft, facts=dict(draft["facts"], case_name="甲与乙申请执行人执行异议之诉")), status=422)
        self.submit(key, filing_draft=dict(draft, application_texts=[
            dict(file_id=1, text="民事起诉状\n原告（申请执行人）：甲\n诉讼请求：继续执行。")]), status=422)
        self.submit(key, filing_draft=dict(draft, application_texts=[dict(file_id=2, text=text)]), status=422)
        self.submit(key, filing_draft=dict(draft, application_texts=[dict(file_id=1, text=text)]))
        job_id = self.post("details", id=key)["receipt"]["filing_id"]
        facts = self.client.get(f"/api/automated-filing/jobs/{job_id}").json()["facts"]
        self.assertEqual(facts["execution_reason"], "模拟转录。")
        self.assertEqual(facts["execution_reason_source"]["read_method"], "workbuddy")
        self.no_ai.assert_not_called()

    def test_filing_scope_changes_and_cancel(self):
        source = self.filing_source()
        key = self.prepare("filing", options=json.dumps(source))
        self.read(key)
        self.read(key, 2)
        (self.app.runtime / "申请材料" / "申请书.docx").write_bytes(b"changed")
        self.prepare("filing", options=json.dumps(source), status=409)
        self.submit(key, filing_draft={"facts":{"court_name":"示例法院"},
                    "materials":[dict(file_id=i, category="other", selected=True) for i in (1,2)]},status=409)
        self.post("cancel", id=key)
        self.submit(key, filing_draft={}, status=409)
        self.assertFalse(self.client.get("/api/automated-filing/jobs").json()["jobs"])
        self.app.enable(case_materials=False)
        self.post("filing-files", **source, status=403)

    def test_contract_intake_reviews_evidence_without_saving_signatory_labels(self):
        fixture = test_workbuddy_actions.WorkBuddyActionsTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.app.action.side_effect = lambda name, a: fixture.action(name.removeprefix("stella_"), **a)
        text = "工程款确认书（编号：DEMO-01）甲方一甲公司、甲方二乙公司确认乙方丙公司承建厂房，尚欠工程款。"
        key = self.prepare(files=[("确认书.txt", text.encode())])
        self.assertIn("主要义务", self.read(key)["instruction"])
        self.submit(key, case_draft=dict(title="工程款确认书（编号：DEMO-01）",case_numbers=[dict(case_no="DEMO-01")],
                    parties=[dict(name="甲公司",role="甲方一（甲方）"),dict(name="乙公司",role="甲方二"),
                             dict(name="丙公司",role="乙方")]))
        draft = self.post("details",id=key)["draft"]
        self.assertEqual(draft["title"], "甲公司、乙公司与丙公司建设工程施工合同纠纷")
        self.assertEqual(draft["case_type"], "建设工程施工合同纠纷")
        self.assertIn("承建",draft["case_type_basis"])
        self.assertFalse(draft["case_numbers"])
        self.assertEqual([p["role"] for p in draft["parties"]], [""]*3)
        self.assertEqual(draft["parties"][0]["material_role"], "甲方一（甲方）")
        self.app.action.assert_not_called()
        self.post("confirm",id=key,clients=[2],unassigned=False)
        with fixture.get_db() as db:
            self.assertEqual([r[0] for r in db.execute("SELECT role FROM case_manager_parties")], [""]*3)
            self.assertEqual(tuple(db.execute("SELECT title,case_type,memo,current_stage FROM case_manager_cases").fetchone()),
                             (draft["title"],draft["case_type"],"",""))

    def test_contract_intake_whole_file_respects_model_cause_and_review_edits(self):
        named = workbuddy_tasks._draft(dict(title="甲公司与乙公司房屋租赁合同纠纷",parties=[dict(name="甲公司")]))
        self.assertEqual(named["case_type"],"房屋租赁合同纠纷")
        self.headers["X-Stella-Materials"] = "originals-v1"
        basis = "乙方供应钢材，甲方签收后尚欠货款。"
        key = self.prepare(files=[("工程款确认书.txt", basis.encode())])
        self.read(key)
        self.submit(key, case_draft=dict(title="工程款确认书", case_type="买卖合同纠纷（供货）", case_type_basis=basis,
                    parties=[dict(name="甲公司",material_role="买受人"),dict(name="乙公司",role="供货方")]))
        draft = self.post("details",id=key)["draft"]
        self.assertEqual(draft["case_type"], "买卖合同纠纷")
        self.assertEqual(draft["case_type_basis"], basis)
        self.assertEqual(draft["parties"][1]["material_role"], "供货方")
        self.assertNotIn("工程款",draft["title"])
        draft["title"]="人工确认的案名"
        draft["parties"][0]["role"]="被告"
        self.app.action.return_value = {"id":1,"title":draft["title"],"open_in_stella":"/case-manager?case_id=1"}
        self.post("confirm",id=key,clients=[0],unassigned=False,reviewed_draft=draft)
        saved = self.app.action.call_args.args[1]
        self.assertEqual(saved["title"],draft["title"])
        self.assertEqual(saved["parties"][0]["role"],"被告")
        self.assertNotIn("material_role",saved["parties"][0])
        self.assertNotIn("case_type_basis",saved)

    def test_reviewed_intake_persists_only_checked_fields(self):
        fixture = test_workbuddy_actions.WorkBuddyActionsTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.app.action.side_effect = lambda name, a: fixture.action(name.removeprefix("stella_"), **a)
        key = self.prepare(files=[("匿名.txt", b"test")])
        self.read(key)
        self.submit(key,case_draft=DRAFT)
        edited = dict(title="修改后的案名", parties=[dict(name="乙某",role="被告",party_type="个人")],
                      claims=[dict(claim_text="修正请求")], case_numbers=[dict(court="示例法院")])
        for bad in [None, dict(edited,parties=[dict(name="甲",party_group="client")]),
                    dict(edited,contacts=[dict(category="client",name="甲")]),dict(edited,title="")]:
            self.post("confirm",422,id=key,clients=[0],unassigned=False,reviewed_draft=bad)
        self.post("confirm",422,id=key,clients=[1],unassigned=False,reviewed_draft=edited)
        self.assertEqual(self.post("details",id=key)["draft"],DRAFT)
        self.app.action.assert_not_called()
        answer=self.post("confirm",id=key,clients=[0],unassigned=False,reviewed_draft=edited)
        self.assertEqual(answer["subject"],edited["title"])
        self.assertEqual(self.post("confirm",id=key,clients=[0],unassigned=False)["receipt"],answer["receipt"])
        self.app.action.assert_called_once()
        with fixture.get_db() as db:
            row=db.execute("SELECT title,case_type,party_contact FROM case_manager_cases").fetchone()
            self.assertEqual(tuple(row),("修改后的案名","",""))
            self.assertEqual(tuple(db.execute("SELECT name,party_group FROM case_manager_parties").fetchone()),("乙某","client"))
            self.assertEqual(tuple(db.execute("SELECT court,case_no FROM case_manager_case_numbers").fetchone()),("示例法院",""))

    def test_intake_batched_read_stops_at_scans_and_preserves_required_pages(self):
        from PIL import Image
        image=BytesIO()
        Image.new("RGB",(32,32),"white").save(image,"PNG")
        key=self.prepare(files=[("a.txt",b"a"*12500),("b.txt",b"b"),("scan.png",image.getvalue()),("c.txt",b"c")])
        first=self.call("stella_read_task", dict(task_id=key)).json()
        self.assertEqual(first["next_page"],5)
        self.assertEqual([x["page"] for x in first["additional_parts"]],[2,3,4])
        self.assertEqual(first["text"]+"".join(x["text"] for x in first["additional_parts"]),"a"*12500+"b")
        self.submit(key,409,case_draft=DRAFT)
        second=self.read(key,5)
        self.assertIn("image_jpeg",second)
        self.assertEqual(second["additional_parts"][0]["text"],"c")
        self.assertIsNone(second["next_page"])
        self.assertEqual(self.submit(key,case_draft=DRAFT)["state"],"review")

    def test_workbuddy_catalog_capabilities_are_allowlisted(self):
        cache = self.app.config.parent / "cache"
        cache.mkdir(exist_ok=True)
        (cache / "acc-product-config-test.json").write_text(json.dumps({
            "productName": "WorkBuddy", "agents": [{"name":"cli", "models":["a","b"]}],
            "models": [
                {"id":"a", "name":"Example", "credits":"x0.00", "apiKey":"private",
                 "reasoning":{"defaultEffort":"high","supportedEfforts":["low","high","private",{}],
                              "canDisableThinking":True,"token":"private"},
                 "contextWindow":{"supportedLengths":[1000000,300000,True,300000,-1,"private"],"defaultLength":300000}},
                {"id":"b", "name":"Example", "credits":"x0.5 private", "busyLevel":"idle",
                 "reasoning":{"effort":"medium"}, "contextWindow":[], "maxInputTokens":300000}
            ]}))
        models = self.client.get("/api/workbuddy/settings").json()["handoff_models"]
        self.assertEqual(models, [
            {"model":"a","name":"Example · a","credit_multiplier":"0.00","efforts":["none","low","high"],
             "default_effort":"high","context_windows":[300000,1000000],"default_window":300000},
            {"model":"b","name":"Example · b","default_effort":"medium","max_input_tokens":300000}])

    def test_workbuddy_handoff_model_is_scoped_and_kept_on_reopen(self):
        from urllib.parse import parse_qs, urlsplit
        cache = self.app.config.parent / "cache"
        cache.mkdir(exist_ok=True)
        catalog = cache / "acc-product-config-v3-test.json"
        catalog.write_text(json.dumps({
            "productName": "WorkBuddy", "agents": [{"name":"cli", "models":["fast-model","off","bad&x","fast-model"]}],
            "models": [{"id":"fast-model","name":"快速","apiKey":"never-return"},
                       {"id":"off","name":"disabled","disabled":True}, {"id":"retired","name":"old"},
                       {"id":"bad&x","name":"bad"}]}))
        def models():
            return self.client.get("/api/workbuddy/settings").json()["handoff_models"]
        self.assertEqual(models(), [{"model":"fast-model","name":"快速"}])
        for bad in ("retired", "off", "bad&x", "fast-model&permissionMode=fullAccess"):
            r = self.client.post(BASE, headers={**self.headers,"X-Stella-Model":bad},
                                 data={"kind":"custom","text":"demo"})
            self.assertEqual(r.status_code, 422)
        self.headers["X-Stella-Model"] = "fast-model"
        key = self.prepare(files=[("input.txt",b"fictional")])
        del self.headers["X-Stella-Model"]
        self.assertEqual(self.post("details", id=key)["requested_model"], "快速")
        catalog.write_text("{")
        self.assertEqual(models(), [])
        default = self.prepare("custom", text="demo")
        with patch("backend.workbuddy_connector.sys.platform","darwin"), patch("backend.workbuddy_connector.subprocess.run") as run:
            for task in (key, default, key):
                run.reset_mock()
                self.post("open",id=task,model="off")
                urls = [call.args[0][-1] for call in run.call_args_list]
                self.assertEqual(urls[:-1], ["workbuddy://home"] if task == key else [])
                params = parse_qs(urlsplit(urls[-1]).query)
                self.assertEqual(params.get("model"), ["fast-model"] if task == key else None)
                self.assertIn(task, params["prompt"][0])
                self.assertNotIn("fast-model", params["prompt"][0])
                self.assertNotIn("effort", params)

        def cancel_on_home(url):
            self.assertEqual(url, "workbuddy://home")
            self.post("cancel", id=key)
        with patch("backend.workbuddy_connector._launch_workbuddy_url", side_effect=cancel_on_home) as launch:
            self.post("open", status=409, id=key)
            launch.assert_called_once_with("workbuddy://home")

    def test_case_confirmation_writes_only_once_with_explicit_client(self):
        fixture = test_workbuddy_actions.WorkBuddyActionsTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.app.action.side_effect = lambda name, a: fixture.action(name.removeprefix("stella_"), **a)
        self.headers["X-Stella-Retention"] = "7"
        key = self.prepare(files=[("匿名.txt", "原告甲公司".encode())], text="个案信息")
        url = unquote(task_url("create_case", key))
        self.assertIn(key, url)
        for name in ["匿名", "个案信息", "甲公司", "parties", "AskUserQuestion"]:
            self.assertNotIn(name, url)
        with patch("backend.workbuddy_connector._open_workbuddy") as launch:
            self.post("open", id=key)
            launch.assert_called_once_with("create_case", key)
        self.submit(key, status=409, case_draft=DRAFT)
        self.assertEqual(self.read(key)["text"], "原告甲公司")
        for bad in [{"title": "空", "parties": []}, {**DRAFT, "parties": [{"name": "甲公司", "party_group": "client"}]}]:
            self.submit(key, status=422, case_draft=bad)
        self.assertEqual(self.submit(key, case_draft=DRAFT)["state"], "review")
        self.assertEqual(self.call("stella_create_case", {"request_id": "direct", "title": "跳过确认"}).status_code, 409)
        self.read(key, status=409)
        self.assertEqual(self.post("details", id=key)["draft"], DRAFT)
        for ids, unsure in [([], False), ([0], True), ([2], False), ([False], False)]:
            self.post("confirm", 422, id=key, clients=ids, unassigned=unsure)
        self.app.action.assert_not_called()
        receipt = self.post("confirm", id=key, clients=[0], unassigned=False)["receipt"]
        self.assertEqual(receipt, self.post("confirm", id=key, clients=[0], unassigned=False)["receipt"])
        self.app.action.assert_called_once()
        saved = self.app.action.call_args.args[1]
        self.assertEqual([p["party_group"] for p in saved["parties"]], ["client", "other"])
        self.assertEqual(saved["contacts"][0]["category"], "client")
        with fixture.get_db() as db:
            self.assertEqual(db.execute("SELECT title FROM case_manager_cases").fetchall()[0][0], DRAFT["title"])
        self.assertEqual(receipt["saved_fields"]["委托人"], 1)
        self.assertEqual(receipt["saved_fields"]["其他当事人"], 1)
        self.assertEqual(self.client.get(BASE, headers=self.headers).json()["items"][0]["case_id"], receipt["id"])
        self.assertEqual(self.post("history", case_id=receipt["id"])["items"][0]["subject"], DRAFT["title"])
        history = self.client.get("/api/workbuddy/activity?category=create_case").json()["items"]
        self.assertEqual(len(history), 1)
        self.assertEqual([step["label"] for step in history[0]["steps"] if step["status"] == "success"],
                         ["预填 · 从材料建案", "领取 · 从材料建案", "交回建案草稿", "新建案件"])
        self.assertEqual(history[0]["subject"], DRAFT["title"])
        self.assertIn("委托人", history[0]["details"]["保存内容"])
        for private in ("1234567", "甲公司", "乙某", key):
            self.assertNotIn(private, str(history))

    def test_activity_search_keeps_same_name_tasks_distinct_and_pages_after_grouping(self):
        self.headers["X-Stella-Retention"] = ""
        path = "/api/workbuddy/activity/search"
        with patch("backend.workbuddy_connector._open_workbuddy"):
            keys = [self.prepare("custom", case_id="1", text="私密指令") for _ in range(2)]
            for key in keys:
                self.post("open", id=key)
            for key in reversed(keys):
                self.read(key)
            self.submit(keys[0], result="私密结果")
            self.submit(keys[0], result="私密结果")
            self.submit(keys[1], error="私密报错")
        def search(query, **args):
            response = self.client.post(path, headers=self.headers, json=dict(query=query, **args))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")
            return response.json()
        first = search(" (2099) 示例 01 号 ", limit=1)
        self.assertEqual(first["next_offset"], 1)
        second = search("2099示例01号", limit=1, offset=1)
        self.assertIsNone(second["next_offset"])
        items = first["items"] + second["items"]
        self.assertEqual(search("合同争议")["items"], items)
        self.assertEqual([i["status"] for i in items], ["failed", "success"])
        self.assertEqual(search("示例01号", status="failed")["items"], [items[0]])
        self.assertEqual(search("合同 2099示例", status="success")["items"], [items[1]])
        for row in items:
            self.assertEqual([s["label"].split(" · ")[0] for s in row["steps"]], ["预填", "领取", "交回"])
        for row, expected in zip(items, ("私密报错", "私密结果")):
            detail = self.post("activity", activity_id=row["task_event"])
            trace, = self.post("trace", id=detail["id"])["items"]
            self.assertEqual(trace, row)
            self.assertNotIn("私密", str(trace))
            self.assertEqual(self.client.post(BASE + "/trace", headers={"Origin": self.app.origin},
                                               json={"id":detail["id"]}).status_code, 403)
            self.assertEqual(detail["result"], expected)
            self.assertEqual(detail["request"], "私密指令")
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=10**12):
            self.post("activity", status=404, activity_id=items[1]["id"])
        for private in [*keys, "私密", "task_key", "_case_id", "敏感备注"]:
            self.assertNotIn(private, str(items))
            self.assertEqual(search(private)["items"], [])
        self.assertEqual(self.client.post(path, json={"query":"合同"}).status_code, 403)

    def test_search_live_tasks_matches_multiple_fields_and_returns_only_list_items(self):
        key = self.prepare("custom", text="核对（2099）示例A号", case_id="1",
                           files=[("付款记录.txt", "仅附件正文".encode())])
        self.read(key)
        self.submit(key, result="已核验B款")
        request = "核对其他事项" + "甲" * 100
        other = self.prepare("custom", text=request)
        rows = self.client.get(BASE, headers=self.headers).json()["items"]
        self.assertEqual([row["id"] for row in rows], [other, key])
        for row in rows:
            self.assertIs(row["can_continue"], False)
            self.assertNotIn("brief", row)
        headers = {**self.headers, "X-Stella-History": "1"}
        center = self.client.get(BASE, headers=headers).json()["items"]
        self.assertEqual(center[0]["brief"], request[:72])
        recent = self.client.get(BASE, headers={**headers, "X-Stella-Recent": "1"}).json()["items"]
        for row in recent:
            self.assertNotIn("brief", row)
            self.assertNotIn("can_continue", row)
        center_hit, = self.client.post(BASE + "/search", headers=headers, json={"query":"其他事项"}).json()["items"]
        self.assertEqual(center_hit["brief"], request[:72])
        query = f"自定义任务 示例合同 {rows[1]['created_at'][:10]} (2099)示例a号 付款记录 已核验b"
        response = self.client.post(BASE + "/search", headers={**self.headers, "X-Stella-Recent": "1"},
                                    json={"query": query})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        hit, = response.json()["items"]
        self.assertNotIn("past", response.json())
        self.assertEqual(hit["id"], key)
        self.assertEqual(hit.keys(), rows[1].keys())
        for private in ("示例A号", "付款记录", "已核验B款", "仅附件正文"):
            self.assertNotIn(private, response.text)
        self.assertEqual([row["id"] for row in self.post("search", query="核对")["items"]], [other, key])
        self.assertFalse(self.post("search", query="仅附件正文")["items"])
        self.assertFalse(self.post("search", query="其他事项 已核验")["items"])
        for bad in ("  ", 42, "a" * 161):
            self.post("search", 422, query=bad)
        for headers in ({"Origin": self.app.origin}, {"X-Stella-Tasks": "1"},
                        {**self.headers, "Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.client.post(BASE + "/search", headers=headers, json={"query": "核对"}).status_code, 403)
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=10**12):
            self.assertFalse(self.post("search", query="核对")["items"])

    def test_ima_history_includes_searchable_question_and_all_paths_only_for_ima(self):
        prefix = "仅在腾讯 ima 检索。"
        self.headers["X-Stella-Retention"] = "temporary"
        paths = ["示例库 / " + "长标题" * 25 + "（上）.pdf", '其他库 / 资料[下] "引文".pdf']
        question = "示例问题" * 20 + "\n请逐项标明真实书名和版本。\n核对末行的术语"
        instructions = "\n请查找直接相关的原文及上下文。\n请逐项标明真实书名、章节。\n仅使用已授权的腾讯 ima 连接器。"
        request = prefix + "范围为 " + json.dumps(paths, ensure_ascii=False) + "\n" + question + instructions
        key = self.prepare("custom", text=request)
        self.read(key)
        self.submit(key, result="仅限详情查看的回答")
        unscoped = self.prepare("custom", text=prefix + "按问题中指定的资料检索，范围不明先问我。\r\n"
                               + "第一行\r\n第二行" + instructions.replace("\n", "\r\n"))
        with_file = self.prepare("custom", text=request, files=[("附件.txt", "仅附件".encode())])
        with_case = self.prepare("custom", text=request, case_id="1")
        unrelated = self.prepare("custom", text="另一个任务提及" + request)
        for row in self.post("search", query=prefix)["items"]:
            self.assertNotIn("ima_question", row)
            self.assertNotIn("ima_paths", row)
        self.headers["X-Stella-History"] = "1"
        for row in self.post("search", query="示例问题")["items"]:
            self.assertNotIn("ima_question", row)
            self.assertNotIn("ima_paths", row)
        rows = {row["id"]: row for row in self.post("search", query=prefix)["items"]}
        self.assertEqual(rows[key]["brief"], request[:72])
        self.assertEqual(rows[key]["ima_question"], question)
        self.assertEqual(rows[key]["ima_paths"], paths)
        self.assertNotIn("仅限详情查看的回答", str(rows))
        self.assertNotIn("仅使用已授权", str(rows))
        self.assertEqual(rows[unscoped]["ima_paths"], [])
        self.assertEqual(rows[unscoped]["ima_question"], "第一行\n第二行")
        for task in (with_file, with_case, unrelated):
            self.assertNotIn("ima_question", rows[task])
            self.assertNotIn("ima_paths", rows[task])

    def test_ima_history_bounds_malformed_scope_and_legacy_preview(self):
        prefix = "仅在腾讯 ima 检索。"
        self.headers.update({"X-Stella-History": "1", "X-Stella-Retention": "temporary"})
        for scope in ("[", '[42]', '["\\ud800"]', json.dumps(["x"] * 13)):
            self.prepare("custom", text=prefix + "范围为 " + scope + "\n旧提问\n不应展现的检索指令")
        rows = self.post("search", query=prefix)["items"]
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertEqual(row["ima_paths"], [])
            self.assertEqual(row["ima_question"], "旧提问")

    def ima_request(self, question, paths=()):
        scope = ("范围为 " + json.dumps(paths, ensure_ascii=False)) if paths else "按问题中指定的资料检索，范围不明先问我。"
        return ("仅在腾讯 ima 检索。" + scope + "\r\n" + question +
                "\r\n请查找直接相关的原文及上下文。\r\n请逐项标明真实书名、章节。\r\n仅使用已授权的腾讯 ima 连接器。")

    def ima_history(self, status=200, **params):
        body = {"ima": True, "kind": "custom", "task_title": "ima 知识检索", "query": "", "offset": 0}
        return self.post("history", status, **{**body, **params})

    def test_ima_archive_keeps_original_question_after_expiry_and_restart(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend.workbuddy_connector import create_router

        self.headers.update({"X-Stella-Ima": "1", "X-Stella-Retention": "always"})
        paths = ["甲库 / " + "资料" * 45 + ".pdf", "乙库 / 说明（下册）.pdf"]
        request = self.ima_request("多行提问\r\n最后一行", paths)
        key = self.prepare("custom", text=request)
        active = self.post("details", id=key)
        self.assertEqual((active["keep"], active["title"]), ("always", "ima 知识检索"))
        self.assertLessEqual(active["remaining"], workbuddy_tasks.LIFETIME)
        self.assertFalse(self.ima_history()["items"])
        self.read(key)
        self.assertFalse(self.ima_history()["items"])
        answer = "仅详情可见的原始答复"
        self.submit(key, result=answer)
        row, = self.ima_history()["items"]
        self.assertEqual(row["record_id"], active["record_id"])
        self.assertEqual((row["record_id"], len(row["id"])), (row["id"][:32], 64))
        self.assertEqual((row["state"], row["interrupted"], row["expires"]), ("done", False, None))
        self.assertEqual((row["ima_question"], row["ima_paths"]), ("多行提问\n最后一行", paths))
        self.assertEqual(row["bytes"], self.post("storage", op="summary")["bytes"])
        self.assertTrue(row["created_at"])
        self.assertFalse(row["star"])
        self.assertNotIn(answer, str(row))
        self.assertNotIn("仅使用已授权", str(row))
        for field in ("request", "result", "prompt", "chat", "token"):
            self.assertNotIn(field, row)
        ordinary, = self.post("history")["items"]
        for field in ("ima_paths", "ima_question", "bytes"):
            self.assertNotIn(field, ordinary)
        self.post("modify", op="star", id=row["id"], value=True)
        pending = self.prepare("custom", text=self.ima_request("待发送问题"))
        self.assertEqual(self.ima_history()["items"][0]["id"], row["id"])
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=10**12):
            self.post("details", 404, id=key)
            self.post("details", 404, id=pending)
        api = FastAPI()
        api.include_router(create_router(self.app.runtime, self.app.get_db, self.app.list_articles,
                                         str, workbuddy_config=self.app.config, action=self.app.action))
        with TestClient(api, base_url=self.app.origin, client=("127.0.0.1", 49200)) as self.client:
            restored, = self.ima_history(record_id=row["record_id"])["items"]
            self.assertTrue(restored["star"])
            saved = self.post("saved", id=restored["id"])
            self.assertEqual((saved["request"], saved["result"]), (request, answer))
            self.assertEqual((saved["case"], saved["names"]), (None, []))
            self.assertEqual(row["brief"], saved["request"][:72])
            lost, = self.ima_history(query="待发送问题")["items"]
            self.assertEqual((lost["state"], lost["interrupted"], lost["ima_paths"]), ("failed", True, []))

    def test_ima_archive_matches_question_and_books_before_paging(self):
        # The same text submitted as an ordinary task never becomes an ima archive.
        text = self.ima_request("普通任务")
        self.prepare("custom", text=text)
        self.headers.update({"X-Stella-Ima": "1", "X-Stella-Retention": "always"})
        for i in range(22):
            key = self.prepare("custom", text=self.ima_request("争点 " + str(i), ['乙库 / 书名"下 册".pdf']))
            self.read(key)
            self.submit(key, result="回答关键词")
        first = self.ima_history(query="下册 争点")
        self.assertEqual(first["next_offset"], 20)
        self.assertEqual([r["ima_question"] for r in first["items"]], ["争点 " + str(i) for i in range(21, 1, -1)])
        last = self.ima_history(query="书名 争点", offset=first["next_offset"])
        self.assertIsNone(last["next_offset"])
        self.assertEqual([r["ima_question"] for r in last["items"]], ["争点 1", "争点 0"])
        target = last["items"][-1]
        self.assertEqual(self.ima_history(record_id=target["record_id"])["items"], [target])
        self.assertEqual(len(self.ima_history(query='书名"下')["items"]), 20)
        for term in ("普通任务", "回答关键词", "仅在腾讯", "逐项标明", "直接相关", "范围为", "争点 丙库"):
            self.assertFalse(self.ima_history(query=term)["items"])
        self.post("modify", op="delete", id=first["items"][0]["id"])
        self.assertFalse(self.ima_history(record_id=first["items"][0]["record_id"])["items"])

    def test_ima_search_matches_normalized_books_with_escaped_whitespace(self):
        self.headers.update({"X-Stella-Ima": "1", "X-Stella-Retention": "always"})
        paths = ['资料库 / 新\n书（上）.pdf', '目录 / 另\t册 "下".pdf']
        key = self.prepare("custom", text=self.ima_request("关键词", paths))
        self.read(key)
        self.submit(key, result="核对内容")
        for term in ("新书", "另册", '另册"下', "新书上 关键词"):
            with self.subTest(term=term):
                row, = self.ima_history(query=term)["items"]
                self.assertEqual(row["ima_paths"], paths)
        self.assertFalse(self.ima_history(query="从未出现")["items"])

    def test_ima_live_metadata_excludes_ordinary_copies_and_deleted_records(self):
        self.headers["X-Stella-History"] = "1"
        text = self.ima_request("相同问题")
        ordinary = self.prepare("custom", text=text)
        self.read(ordinary)
        self.submit(ordinary, result="普通任务的答复")
        saved = self.post("details", id=ordinary)["saved_id"]
        self.headers["X-Stella-Retention"] = "temporary"
        workflow = self.prepare("custom", text=text, options='{"workflow":"case_research"}')
        legacy = self.prepare("custom", text=text)
        plain = self.prepare("custom", text="仅在腾讯 ima 检索。普通自定义任务")

        def check():
            rows = {r["id"]: r for r in self.post("search", query="仅在腾讯 ima 检索。")["items"]}
            for key in (ordinary, workflow, plain):
                self.assertIn(key, rows)
                self.assertNotIn("ima_question", rows[key])
                self.assertNotIn("ima_paths", rows[key])
            self.assertEqual(rows[legacy]["ima_question"], "相同问题")

        check()
        self.post("modify", op="delete", id=saved)
        check()
        self.assertFalse(self.ima_history()["items"])
        self.headers.update({"X-Stella-Ima": "1", "X-Stella-Retention": "always"})
        key = self.prepare("custom", text=text)
        self.read(key)
        self.submit(key, result="临时保留的回答")
        row, = self.ima_history()["items"]
        filters = {"type": row["title"], "ids": [row["id"]]}
        preview = self.post("storage", op="preview", filters=filters)
        self.post("storage", op="clear", filters=filters, confirmation=preview["confirmation"])
        self.assertFalse(self.ima_history()["items"])
        self.post("saved", 404, id=row["id"])
        self.assertEqual(self.post("details", id=key)["result"], "临时保留的回答")
        live = {r["id"]: r for r in self.post("search", query="仅在腾讯 ima 检索。")["items"]}
        self.assertNotIn("ima_question", live[key])
        self.assertIn("ima_question", live[legacy])

    def test_ima_case_notes_point_to_one_saved_answer_without_changing_the_task(self):
        with self.app.get_db() as db:
            db.execute("ALTER TABLE case_manager_cases ADD COLUMN deleted_at TEXT DEFAULT ''")
            db.execute("ALTER TABLE case_manager_cases ADD COLUMN created_at TEXT DEFAULT 'original'")
        self.headers.update({"X-Stella-Ima": "1", "X-Stella-Retention": "always"})
        paths = ["样例库 / 版本二.pdf"]
        text = self.ima_request("同一个问题", paths)
        def send(answer):
            key = self.prepare("custom", text=text)
            self.read(key)
            self.submit(key, result=answer)
            return self.post("details", id=key)["record_id"]

        first = send("第一份回答")
        second = send("第二份回答")
        row, = self.ima_history(record_id=first)["items"]
        before = self.post("saved", id=row["id"])

        def action(op, case=1, record=first, status=200):
            params = {} if op == "list" else {"record_id": record}
            if op != "cases":
                params["case_id"] = case
            return self.post("ima-cases", status, op=op, **params)

        self.assertFalse(action("list")["items"])
        action("link", True, status=422)
        action("link", 2, status=404)
        action("link", 4, status=404)
        action("link", record="*"*32, status=422)
        action("open", status=404)
        for _ in range(2):
            self.assertEqual(action("link")["items"], [{"id": 1, "title": "示例合同争议"}])
        action("link", 3)
        self.assertEqual({c["id"] for c in action("cases")["items"]}, {1, 3})
        item, = action("list")["items"]
        self.assertEqual((item["record_id"], item["ima_question"], item["ima_paths"]), (first, "同一个问题", paths))
        self.assertNotIn("第一份回答", str(item))
        self.assertNotIn("敏感备注", str(action("cases")))
        self.assertEqual(action("open")["result"], "第一份回答")
        action("open", record=second, status=404)
        self.assertEqual(self.post("saved", id=row["id"]), before)
        grant = self.app.pairing.read_bytes()
        self.app.pairing.write_text(json.dumps(dict(json.loads(grant), account="other-owner")))
        try:
            self.assertFalse(action("list")["items"])
            for op in ("link", "unlink", "open", "cases"):
                action(op, status=404)
        finally:
            self.app.pairing.write_bytes(grant)
        self.assertEqual(action("open")["result"], "第一份回答")
        action("unlink")
        action("open", status=404)
        self.assertFalse(action("list")["items"])
        self.assertEqual(action("open", 3)["result"], "第一份回答")
        with self.app.get_db() as db:
            db.execute("UPDATE case_manager_cases SET created_at='reused' WHERE id=3")
        self.assertFalse(action("list", 3)["items"])
        self.assertFalse(action("cases")["items"])
        action("open", 3, status=404)
        action("link", 3)
        self.post("modify", op="delete", id=row["id"])
        self.assertFalse(action("list", 3)["items"])
        action("open", 3, status=404)
        self.assertEqual(self.ima_history()["items"][0]["record_id"], second)
        action("link", record=second)
        filters = {"type": row["title"], "ids": [self.ima_history()["items"][0]["id"]]}
        preview = self.post("storage", op="preview", filters=filters)
        self.post("storage", op="clear", filters=filters, confirmation=preview["confirmation"])
        self.assertFalse(action("list")["items"])
        self.headers.pop("X-Stella-Ima")
        unrelated = send("普通任务的回答")
        action("link", record=unrelated, status=404)
        for headers in ({"Origin": self.app.origin}, {**self.headers, "Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.client.post(BASE+"/ima-cases", headers=headers,
                                              json={"op":"list", "case_id":1}).status_code, 403)
        for agent in ("codex", "kimi", "harness"):
            self.assertEqual(self.client.post("/api/"+agent+"/tasks/ima-cases", headers=self.headers,
                                              json={"op":"list", "case_id":1}).status_code, 403)

    def test_ima_archive_rejects_forged_sources_and_cross_agent_queries(self):
        text = self.ima_request("测试")
        self.headers.update({"X-Stella-Ima": "1", "X-Stella-Retention": "always"})
        for bad in ("普通问题", "仅在腾讯 ima 检索。", text.replace("按问题中指定的资料检索，范围不明先问我。", "范围为 [1]")):
            self.prepare("custom", text=bad, status=422)
        self.prepare("research", text=text, status=422)
        self.prepare("custom", text=text, case_id="1", status=422)
        self.prepare("custom", text=text, files=[("附件.txt", b"test")], status=422)
        self.prepare("custom", text=text, options='{"workflow":"case_research"}', status=422)
        self.headers["X-Stella-Retention"] = "temporary"
        self.prepare("custom", text=text, status=422)
        self.headers["X-Stella-Retention"] = "always"
        for params in ({"record_id": "a"*31}, {"record_id": "*"*32}, {"record_id": None}, {"kind": "research"},
                       {"task_title": "自定义任务"}, {"ima": 1}, {"offset": -1}):
            self.ima_history(422, **params)
        for headers in ({"Origin": self.app.origin, "X-Stella-Ima": "1"}, {**self.headers, "Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.client.post(BASE, headers=headers, data={"kind":"custom", "text":text}).status_code, 403)
            self.assertEqual(self.client.post(BASE+"/history", headers=headers, json={"ima":True}).status_code, 403)
        for agent in ("codex", "kimi", "harness"):
            path = "/api/" + agent + "/tasks"
            self.assertEqual(self.client.post(path, headers=self.headers, data={"kind":"custom", "text":text}).status_code, 403)
            self.assertEqual(self.client.post(path+"/history", headers=self.headers, json={"ima":True}).status_code, 403)
        self.assertEqual(self.post("storage", op="summary")["count"], 0)

    def test_ima_archive_preserves_first_answer_during_a_workbuddy_followup(self):
        self.headers.update({"X-Stella-Ima": "1", "X-Stella-Retention": "always"})
        key = self.prepare("custom", text=self.ima_request("原问题"))
        self.read(key)
        self.submit(key, result="原回答")
        row, = self.ima_history()["items"]
        follow = self.post("continue", source_id=key, text="普通追问")
        current, = self.ima_history()["items"]
        self.assertEqual((current["id"], current["state"], current["pending_id"]), (row["id"], "done", follow["id"]))
        self.headers["X-Stella-History"] = "1"
        self.assertFalse(self.post("search", query="仅在腾讯 ima 检索。")["items"])
        self.assertTrue(self.post("search", query="普通追问")["items"])
        self.read(follow["id"])
        self.submit(follow["id"], result="另一段回答")
        self.assertFalse(self.ima_history(query="普通追问")["items"])
        current, = self.ima_history()["items"]
        self.assertNotIn("pending_id", current)
        self.assertEqual(self.post("saved", id=current["id"])["result"], "原回答")

    def test_ima_unanswered_question_stays_unanswered_after_ordinary_followup(self):
        self.headers.update({"X-Stella-Ima": "1", "X-Stella-Retention": "always"})
        key = self.prepare("custom", text=self.ima_request("中断的原提问"))
        self.post("cancel", id=key)
        row, = self.ima_history()["items"]
        saved = self.post("saved", id=row["id"])
        follow = self.post("continue", id=row["id"], revision=saved["revision"], text="另一份任务")
        pending, = self.ima_history()["items"]
        self.assertEqual((pending["state"], pending["pending_id"]), ("failed", follow["id"]))
        self.read(follow["id"])
        self.submit(follow["id"], result="这不是检索回答")
        current, = self.ima_history()["items"]
        self.assertEqual((current["state"], current["interrupted"]), ("failed", True))
        self.assertTrue(current["has_chat"])
        self.assertEqual(self.ima_history(state="failed")["items"], [current])
        self.assertFalse(self.ima_history(state="done")["items"])
        self.assertFalse(self.ima_history(query="另一份任务")["items"])
        ordinary, = self.post("history", state="done")["items"]
        self.assertEqual(ordinary["id"], current["id"])
        saved = self.post("saved", id=current["id"])
        self.assertEqual(saved["result"], "")
        self.assertEqual(saved["chat"][-1]["text"], "这不是检索回答")

    def test_recent_handoffs_keep_only_bound_steps_after_expiry(self):
        self.headers["X-Stella-Retention"] = ""
        headers = {**self.headers, "X-Stella-Recent": "1"}
        first = self.prepare("research", text="内部问题甲")
        second = self.prepare("research", text="内部问题乙")
        query = {"query": "示例检索", "task_id": first}
        self.assertEqual(self.call("stella_search_knowledge",query).status_code,409)
        with patch("backend.workbuddy_connector._open_workbuddy"):
            stamp = self.post("open",id=first)["launched_at"]
        self.read(first)
        self.read(second)
        self.assertEqual(self.call("stella_search_knowledge",query).status_code,200)
        self.assertEqual(self.call("stella_search_knowledge",{"query":"示例检索"}).status_code,200)
        self.assertEqual(self.call("stella_search_knowledge",dict(query,task_id="WB"+"0"*16)).status_code,404)
        self.submit(first,result="已存答复甲")
        self.assertEqual(self.call("stella_search_knowledge",query).status_code,409)
        saved = self.post("save",id=first,keep="always")
        self.submit(second,result="临时答复乙")
        live = self.client.get(BASE,headers=headers).json()
        self.assertFalse(live["past"])
        info = next(t for t in live["items"] if t["id"]==first)
        self.assertEqual(info["launched_at"],stamp)
        self.assertTrue(info["claimed_at"])
        self.assertGreaterEqual(info["run_seconds"],0)
        actual = self.post("details",id=first)["steps"]
        self.assertEqual([s["label"].split(" · ")[0] for s in actual], ["预填","领取","检索知识库","交回"])
        self.assertEqual(len(self.post("details",id=second)["steps"]),2)
        with patch("backend.workbuddy_tasks.time.monotonic",return_value=10**12):
            history = self.client.get(BASE,headers=headers).json()
        self.assertFalse(history["items"])
        self.assertEqual(len(history["past"]),2)
        archived = next(t for t in history["past"] if t.get("archived"))
        self.assertEqual(archived["id"],saved["id"])
        steps = self.post("details",id=archived["id"],past=True)["steps"]
        self.assertEqual(actual,steps)
        for private in [first,second,"内部问题","临时答复","已存答复","示例检索","测试文章","实际命中"]:
            self.assertNotIn(private,str((history,steps)))
        self.post("details",status=404,id=second)
        self.post("details",status=422,id=second,past=True)
        copy = self.post("saved",id=archived["id"])
        self.assertEqual(copy["result"],"已存答复甲")
        self.assertNotIn("steps",copy)
        with_steps = self.post("saved",id=archived["id"],process=True)
        self.assertEqual(with_steps["steps"],steps)
        self.assertEqual(with_steps["result"],copy["result"])
        self.post("modify",id=archived["id"],op="delete")
        self.post("saved",status=404,id=archived["id"],process=True)
        self.assertFalse(any(row.get("archived") for row in self.client.get(BASE,headers=headers).json()["past"]))

    def test_task_permissions_cancel_expiry_and_results(self):
        self.assertEqual(self.client.get(BASE).status_code, 403)
        self.assertEqual(self.client.post(BASE, data={"kind": "today"}).status_code, 403)
        self.prepare("recent", status=403)
        self.prepare(files=[("broken.pdf", b"not pdf")], status=422)
        self.prepare(files=[("../bad.txt", b"outside")], status=422)
        key = self.prepare("today")
        self.assertEqual(self.call("stella_read_task", {"task_id": key}, token="invalid").status_code, 401)
        self.read(key + "1", status=404)
        self.read(key)
        self.submit(key, status=422, case_draft=DRAFT)
        self.submit(key, result="今日无安排")
        self.assertEqual(self.post("details", id=key)["result"], "今日无安排")
        self.assertNotIn("今日无安排", self.client.get(BASE, headers=self.headers).text)
        k = self.prepare("custom", text="分析材料")
        self.post("cancel", id=k)
        self.read(k, status=409)
        self.assertEqual(self.post("details", id=k)["request"], "")
        with patch.object(workbuddy_tasks, "LIFETIME", -1):
            k = self.prepare("custom", text="过期")
        self.read(k, status=404)
        k = self.prepare(text="撤权")
        self.app.enable()
        self.read(k, status=404)
        self.read(key, status=404)
        self.app.action.assert_not_called()

    def test_multi_client_unassigned_and_grant_change(self):
        for clients, extra, unassigned, count in [([0, 1], "", False, 2), ([], "", True, 0), ([], "丁某", False, 1)]:
            key = self.prepare(text="明确选择")
            self.read(key)
            self.submit(key, case_draft=DRAFT)
            self.post("confirm", id=key, clients=clients, extra=extra, unassigned=unassigned)
            payload = self.app.action.call_args.args[1]
            self.assertEqual(sum(p["party_group"] == "client" for p in payload["parties"]), count)
            self.assertEqual(payload["client_selection"], "unassigned" if unassigned else "specified")
        key = self.prepare("custom", text="帮我准备建案")
        self.read(key)
        self.submit(key, case_draft=DRAFT)
        self.app.enable()
        self.app.enable(create_case=True)
        self.post("confirm", 404, id=key, clients=[0], unassigned=False)
        self.assertEqual(self.app.action.call_count, 3)

    def test_native_workbench_result_and_export(self):
        from tests.test_task_case_output import examples
        for kind, body in examples().items():
            key = self.prepare("custom",case_id=1,text="核对交付",options=json.dumps(dict(workflow=kind)))
            goal = self.read(key)
            self.assertIn(next(iter(body)), goal["instruction"])
            self.submit(key,422,result="自由格式")
            self.submit(key,result=json.dumps(body))
            view = self.post("details",id=key)
            self.assertEqual(view["case_output"]["kind"],kind)
            record = self.post("case-record",id=key,case_id=1,workflow=kind)["record"]
            self.assertEqual(record["generated_by"],"WorkBuddy")
            self.post("case-record",409,id=key,case_id=3,workflow=kind)
            self.assertIn("待" if kind == "timeline" else "交付",view["result"])
            live = self.client.post(BASE+"/export",headers=self.headers,json=dict(id=key,format="docx"))
            self.assertEqual(live.content[:2],b"PK")
            saved = self.post("saved",id=self.post("save",id=key,keep="7")["id"])
            self.assertEqual(view["case_output"], saved["case_output"])
            archived = self.post("case-record",id=saved["id"],case_id=1,workflow=kind,archived=True)
            self.assertEqual(archived["record"]["id"],record["id"])
            response = self.client.post(BASE+"/saved-export",headers=self.headers,
                json=dict(id=saved["id"],revision=saved["revision"],format="json"))
            self.assertEqual(response.status_code,200)
            self.assertNotIn("/private",response.text)
            if kind == "timeline":
                for style, media in (("axis","image/svg+xml"),("dual","image/png")):
                    preview = self.client.post(BASE+"/export",headers=self.headers,
                        json=dict(id=key,format="preview",case_options=dict(style=style)))
                    self.assertEqual(preview.headers["content-type"],media)
                rows = view["case_output"]["timeline_events"]
                self.assertEqual([r["date_precision"] for r in rows],["month","day","unknown"])
        key = self.prepare("custom",text="起草要点",options='{"workflow":"case_research"}')
        self.assertIn("多级标题",self.read(key)["instruction"])
        self.submit(key,result="# 争议焦点")
        self.assertEqual(self.post("details",id=key)["result"],"# 争议焦点")

    def test_native_visualization_contract(self):
        def request(ids, status=200):
            return self.prepare("custom", case_id=1, text="生成图稿", status=status, options=json.dumps(
                dict(workflow="case_visualization", diagram_templates=ids)))

        request(["unknown"], 422)
        key = request(["party-relationships", "issues-positions"])
        goal = self.read(key)
        self.assertIn("当事人及法律关系图 | network", goal["instruction"])
        self.assertIn("争点与双方意见对照表 | comparison", goal["instruction"])
        self.assertNotIn("财产线索", goal["instruction"])
        self.submit(key, 422, result="一、文字版关系图")
        graph = dict(template_id="party-relationships", document=dict(title="租赁双方", layout="network",
            nodes=[dict(id="a", label="甲", x=300, y=220, status="supported"), dict(id="b", label="乙")],
            edges=[dict(id="e", label="出租房屋", **{"from":"a","to":"b"}, source_ids=["s"])],
            sources=[dict(id="s",path="/tmp/合同.pdf", locator="第一页",quote="甲出租房屋给乙")]))
        table = dict(template_id="issues-positions", document=dict(title="各方意见",layout="comparison",
            columns=[dict(id="a",label="争点"),dict(id="b",label="乙")],rows=[dict(id="r",cells=["交付","否认"]) ]))
        self.submit(key, 422, result=json.dumps(dict(diagrams=[graph])))
        graph["document"]["edges"][0]["to"]="missing"
        self.submit(key, 422, result=json.dumps(dict(diagrams=[table,graph])))
        graph["document"]["edges"][0]["to"]="b"
        self.submit(key, result=json.dumps(dict(diagrams=[table,graph])))
        reply = json.loads(self.post("details",id=key)["result"])
        self.assertEqual(reply["format"], "stella-visualization-v1")
        first, second = reply["diagrams"]
        self.assertEqual(first["document"]["sources"][0]["path"],"合同.pdf")
        self.assertNotIn("x",first["document"]["nodes"][0])
        self.assertEqual(first["document"]["nodes"][0]["status"],"uncertain")
        self.assertEqual(second["document"]["rows"][0]["cells"],["交付","否认"])

    def test_case_result_route_survives_restart_without_guessing_from_text(self):
        self.headers["X-Stella-Retention"] = ""
        workflow = "case_visualization"
        search = {"case_id": 1, "workflow": workflow}
        query = lambda: self.post("case-results", **search)["items"]
        self.prepare("custom", text="诉讼可视化", case_id=1)
        self.assertEqual(query(), [])
        self.prepare("custom", text="核对", options='{"workflow":["timeline"]}', status=422)
        self.prepare("custom", text="核对", options='{"workflow":"arbitrary"}', status=422)
        self.post("case-results",422,case_id=True,workflow=workflow)
        original = "按我自己的方式画图"
        self.headers["X-Stella-Materials"] = "originals-v1"
        path = self.app.runtime/"材料.pdf"
        scanned_bundle(path)
        key = self.prepare("custom", files=[(path.name,path.read_bytes())], text=original, case_id=1,
                           options=json.dumps({"workflow":workflow}))
        row, = query()
        self.assertEqual((row["id"],row["state"],row["title"]), (key,"waiting","诉讼可视化"))
        with patch("backend.workbuddy_connector._launch_workbuddy_url") as launch:
            self.post("open",id=key)
        prompt = unquote(launch.call_args.args[0])
        self.assertIn("诉讼可视化",prompt)
        self.assertNotIn(original,prompt)
        goal = self.read(key)
        self.assertEqual(goal["user_request"],original)
        self.assertEqual(Path(goal["workspace_files"][0]["workspace_file"]).read_bytes(),path.read_bytes())
        self.assertIsNone(goal["next_page"])
        self.assertNotIn("study",goal)
        self.submit(key,422,result="文字版图稿")
        self.submit(key,result=json.dumps(dict(diagrams=[dict(template_id="fund-flow",document=None,reason="缺少流水")])))
        reply = self.post("details",id=key)["result"]
        self.assertEqual(json.loads(reply)["diagrams"][0]["reason"],"缺少流水")
        self.assertNotIn("result",query()[0])
        self.assertEqual(self.post("details",id=key)["result"],reply)
        self.assertEqual(self.post("case-results",case_id=3,workflow=workflow)["items"],[])
        self.assertEqual(self.post("case-results",case_id=1,workflow="timeline")["items"],[])
        self.assertFalse(self.post("history")["items"])
        saved = self.post("save",id=key,keep="7")
        self.assertEqual(self.post("history",case_id=1,kind="custom",task_title="诉讼可视化")["items"][0]["id"],saved["id"])
        self.assertFalse(self.post("history",case_id=1,kind="custom",task_title="自定义任务")["items"])
        self.assertEqual([item["id"] for item in query()],[key])
        with patch("backend.workbuddy_tasks.time.monotonic",return_value=10**12):
            row, = query()
        self.assertTrue(row["archived"])
        self.assertEqual(row["id"],saved["id"])
        record = self.post("saved",id=row["id"])
        self.assertEqual((record["case"]["case_id"],record["workflow"],record["result"]),(1,workflow,reply))
        self.post("modify",id=row["id"],op="delete")
        self.assertEqual(query(),[])

    def test_template_recommendation_returns_native_choices(self):
        key=self.prepare("custom",case_id=1,text="推荐模板",options=json.dumps(
            dict(workflow="case_visualization",recommend_templates=True)))
        self.assertIn("recommendations",self.read(key)["instruction"])
        self.submit(key,422,result="推荐资金流向图")
        choices=[dict(template_id="fund-flow",reason="核对付款关系")]
        self.submit(key,result=json.dumps(dict(recommendations=choices)))
        record=self.post("case-record",case_id=1,id=key,workflow="case_visualization")["record"]
        self.assertEqual(record["recommendations"],choices)
        self.assertEqual(record["diagrams"],[])

    def test_history_search_and_trace_discard_results_after_permissions_change(self):
        from contextlib import contextmanager
        from backend.database import read_snapshot

        self.headers["X-Stella-History"] = "1"
        key = self.prepare("custom", text="匿名要求")
        self.read(key)
        self.submit(key, result="匿名回答")
        saved = self.post("save", id=key, keep="always")
        for op in ("search", "history"):
            self.assertTrue(self.post(op, query="匿名要求 匿名回答")["items"])
            for name in ("codex", "chat", "legal_standard"):
                self.assertFalse(self.post(op, query=name)["items"])

        @contextmanager
        def changed(get_db):
            # Simulate a settings change before the final grant check without
            # holding the very read transaction that would block its audit log.
            with read_snapshot(get_db) as snapshot:
                yield snapshot
            self.app.enable(schedule=True)

        with patch("backend.workbuddy_connector.read_snapshot", changed):
            self.post("trace", status=409, archived=True, id=saved["id"])

        def revoked(*args):
            self.assertEqual(self.client.delete("/api/workbuddy/settings", headers=self.headers).status_code, 200)
            return True

        with patch("backend.workbuddy_connector.matches_terms", side_effect=revoked):
            result = self.post("search", status=403, query="匿名要求")
            self.assertNotIn("匿名要求", str(result))

    def test_history_omits_bound_tasks_before_paging_and_restores_expired_copies(self):
        self.headers["X-Stella-Retention"] = "always"
        # Sixteen live tasks overlap the newest saved records. Twenty-one older copies remain.
        for i in range(37):
            key = self.prepare("custom", text=f"核对账单{i}", options='{"workflow":"case_research"}')
            self.read(key)
            self.submit(key, result="核对完成")
        latest = self.post("history")["items"][0]
        self.assertEqual(latest["brief"], "核对账单36")
        self.assertEqual(latest["workflow"], "case_research")
        self.assertIs(latest["has_chat"], False)
        self.assertNotIn("live_id", latest)
        page = self.post("history", omit_active=True)
        self.assertEqual(page["next_offset"], 20)
        self.assertEqual([item["brief"] for item in page["items"]], [f"核对账单{i}" for i in range(20, 0, -1)])
        end = self.post("history", omit_active=True, offset=page["next_offset"])
        self.assertIsNone(end["next_offset"])
        self.assertEqual([item["brief"] for item in end["items"]], ["核对账单0"])
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=10**12):
            restored = self.post("history", omit_active=True)["items"][0]
            self.assertEqual(restored, latest)

    def test_cancelled_task_does_not_hide_its_retained_input_in_the_journal(self):
        self.headers["X-Stella-History"] = "1"
        key = self.prepare("custom", text="核对签收日期", case_id="1")
        self.assertFalse(self.post("history", omit_active=True)["items"])
        cancelled = self.post("cancel", id=key)
        self.assertEqual(cancelled["state"], "cancelled")
        tracking = self.client.get(BASE, headers={**self.headers, "X-Stella-Recent": "1"}).json()
        self.assertEqual([(t["id"], t["state"]) for t in tracking["items"]], [(key, "cancelled")])
        self.assertFalse(self.client.get(BASE, headers=self.headers).json()["items"])
        row, = self.post("history", query="签收日期", case_id=1, state="failed", omit_active=True)["items"]
        self.assertEqual(row["id"], cancelled["snapshot_id"])
        self.assertEqual(row["brief"], "核对签收日期")
        self.assertNotIn("live_id", row)
        self.post("modify", id=row["id"], op="delete")
        self.assertFalse(self.post("history", query="签收日期")["items"])
        self.assertFalse(self.post("search", query="签收日期")["items"])

    def test_continue_workbuddy_only_with_visible_text_and_one_journal_entry(self):
        original = self.prepare("custom", files=[("原附件.txt","仅旧原件中的文字".encode())],
                                text="核对交付日期", case_id="1")
        self.read(original)
        self.submit(original, result="交付日为十日")
        key = self.post("save", id=original, keep="7")["id"]
        saved = self.post("saved", id=key)
        first = dict(id=key, revision=saved["revision"], text="归纳争议")
        self.post("continue", 409, **dict(first, revision="old"))
        follow = self.post("continue", **first)
        self.assertEqual(follow["state"], "waiting")
        self.assertNotIn("归纳争议", follow["prompt"])
        self.post("continue", 409, **first)
        details = self.read(follow["id"])
        self.assertFalse(details["attachments"])
        self.assertNotIn("case", details)
        for text in ("交付日为十日", "核对交付日期", "归纳争议"):
            self.assertIn(text, details["user_request"])
        for text in ("仅旧原件中的文字", "原附件.txt", original, "示例合同"):
            self.assertNotIn(text, str(details))
        self.submit(follow["id"], result="第一轮答复")
        self.assertEqual(self.post("history", query="第一轮答复")["items"][0]["id"], key)
        latest = self.post("saved", id=key)
        self.assertEqual(latest["result"], saved["result"])
        self.assertEqual(latest["expires"], saved["expires"])
        self.assertEqual(latest["chat"], [dict(who="user", text="归纳争议"),dict(who="workbuddy", text="第一轮答复")])
        self.post("continue", 409, source_id=original, text="重复请求")
        self.post("save", 409, id=original, keep="always")
        again = self.post("continue", source_id=follow["id"], text="补充说明")
        self.assertEqual(self.read(again["id"])["user_request"].count("第一轮答复"), 1)
        self.submit(again["id"], result="第二轮答复")
        self.assertEqual(len(self.post("history")["items"]), 1)
        self.assertEqual(len(self.post("saved", id=key)["chat"]), 4)
        self.assertFalse(self.post("history", omit_active=True)["items"])
        page = self.client.get(BASE,headers={**self.headers,"X-Stella-History":"1"}).json()
        self.assertEqual([item["id"] for item in page["items"]], [again["id"]])
        self.assertIs(page["items"][0]["can_followup"], True)
        entry = self.post("details", id=again["id"])
        export = self.client.post(BASE+"/export",headers=self.headers,
            json={"id":again["id"],"format":"md","chat_index":2,"revision":entry["revision"]})
        self.assertEqual(export.content.decode("utf-8-sig"), "第一轮答复")

    def test_workbuddy_temporary_followup_stays_temporary(self):
        self.headers["X-Stella-Retention"] = "temporary"
        self.headers["X-Stella-History"] = "1"
        original = self.prepare("research", text="先问一次", files=[("初始清单.txt", b"input")], case_id=1)
        self.read(original)
        self.submit(original, result="初次回答")
        cancelled = self.post("continue", source_id=original, text="这轮取消")
        self.post("cancel", id=cancelled["id"])
        item, = self.client.get(BASE, headers=self.headers).json()["items"]
        self.assertEqual(item["id"], original)
        recent = self.client.get(BASE, headers={**self.headers, "X-Stella-Recent": "1"}).json()
        self.assertEqual([r["id"] for r in recent["items"]], [original])
        self.assertFalse(recent["past"])
        second = self.post("continue", source_id=original, text="再问一次")
        self.post("continue", 409, source_id=original, text="过时窗口")
        self.post("save", 409, id=original, keep="always")
        delivered = self.read(second["id"])
        self.assertIn("初次回答", delivered["user_request"])
        self.assertNotIn("初始清单", str(delivered))
        self.submit(second["id"], result="再次回答")
        third = self.post("continue", source_id=second["id"], text="追问第三次")
        prompt = self.read(third["id"])["user_request"]
        for text in ("初次回答", "再次回答", "再问一次", "追问第三次"):
            self.assertEqual(prompt.count(text), 1)
        self.submit(third["id"], result="最终答复")
        self.assertFalse(self.post("history")["items"])
        item, = self.client.get(BASE, headers=self.headers).json()["items"]
        self.assertEqual((item["id"], item["case_id"], item["history_kind"]), (third["id"], 1, "research"))
        self.assertNotIn("初始清单", str(item))
        self.assertEqual(self.post("search", query="初次回答 初始清单 最终答复")["items"][0]["id"], third["id"])
        self.post("save", id=third["id"], keep="always")
        self.post("save", id=third["id"], keep="7")
        row, = self.post("history", kind="research", case_id=1, query="初次回答 初始清单 最终答复")["items"]
        self.assertFalse(self.post("history", omit_active=True)["items"])
        self.assertEqual(row["id"], self.post("details", id=third["id"])["saved_id"])

    def test_cancelled_followup_uses_complete_saved_history_instead_of_older_live_turn(self):
        self.headers["X-Stella-History"] = "1"
        original = self.prepare("custom", text="核对交付")
        self.read(original)
        self.submit(original, result="初次回答")
        follow = self.post("continue", source_id=original, text="补充追问")
        self.post("cancel", id=follow["id"])
        self.assertFalse(self.client.get(BASE, headers=self.headers).json()["items"])
        row, = self.post("history", omit_active=True, query="补充追问 初次回答")["items"]
        self.assertTrue(row["can_followup"])
        self.post("save", 409, id=original, keep="always")
        saved = self.post("saved", id=row["id"])
        again = self.post("continue", id=row["id"], revision=saved["revision"], text="继续说明")
        self.assertIn("补充追问", self.read(again["id"])["user_request"])
        self.assertFalse(self.post("history", omit_active=True)["items"])

    def test_journal_filters_follow_original_case_type_files_and_favorite_after_expiry(self):
        key = self.prepare("research", files=[("原证据.txt", "未授权正文".encode())], case_id=1, text="核对交付")
        self.read(key)
        self.submit(key, result="交付在先")
        copy = self.post("details", id=key)["saved_id"]
        self.post("modify", id=copy, op="star", value=True)
        saved = self.post("saved", id=copy)
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=10**12):
            self.assertFalse(self.client.get(BASE, headers=self.headers).json()["items"])
        reply = self.post("continue", id=copy, revision=saved["revision"], text="本轮追问")
        self.assertNotIn("原证据", str(self.read(reply["id"])))
        self.headers["X-Stella-History"] = "1"
        view, = self.post("search", query="原证据 本轮追问 示例合同")["items"]
        self.assertEqual((view["id"], view["case_id"], view["history_kind"]), (reply["id"], 1, "research"))
        self.assertIs(view["star"], True)
        self.assertIs(view["can_followup"], False)
        self.assertNotIn("原证据", str(view))
        self.assertFalse(self.post("search", query="未授权正文")["items"])
        self.assertFalse(self.post("history", omit_active=True)["items"])
        self.post("modify", id=copy, op="star", value=False)
        row, = self.client.get(BASE, headers=self.headers).json()["items"]
        self.assertIs(row["star"], False)

    def test_journal_draft_filter_before_paging_and_only_visible_followup_context(self):
        from backend.task_results import Results
        from backend.workbuddy_activity import Activity
        store = Results(Activity(self.app.runtime))
        self.addCleanup(store.close)
        task = dict(id="first", state="done", kind="custom", title="起草文书", drafting=True, created_at="2099-01-01",
                    request="", names=[], result="收到一份文稿", case=None, draft_result=dict(saved=True, case_id=0, id="v1"),
                    chat=[dict(who="workbuddy", text="内部进度", phase="commentary")])
        key = store.save(task, "always")["id"]
        for i in range(21):
            store.save(dict(task, id=str(i), draft_result={"plan": "先查收据"}), "always")
        first = self.post("history")
        self.assertTrue(all(row["can_followup"] and not row["has_draft"] for row in first["items"]))
        self.assertIsNotNone(first["next_offset"])
        filtered = self.post("history", has_draft=True)
        self.assertIsNone(filtered["next_offset"])
        row, = filtered["items"]
        self.assertEqual(row["id"], key)
        self.assertIs(row["can_followup"], False)
        self.assertIs(row["has_draft"], True)

    def test_optional_local_result_search_export_and_expiry(self):
        self.headers["X-Stella-Retention"] = ""
        result_path = self.app.pairing.with_name("results.sqlite3")
        key = self.prepare("custom", files=[("证据.txt","仅原件中的信息".encode())], text="核对付款",case_id="1")
        self.read(key)
        self.submit(key,result="承诺付款日期")
        self.assertFalse(result_path.exists())
        self.assertFalse(self.post("history")["items"])
        item = self.post("save",id=key,keep="7",star=True)
        self.assertTrue(item["expires"])
        record = self.post("saved",id=item["id"])
        self.assertIs(record["has_chat"], False)
        self.assertEqual(record["names"],["证据.txt"])
        self.assertNotIn("仅原件中的信息",str(record))
        self.assertNotIn(key,str(record))
        self.assertNotIn("仅原件中的信息".encode(),result_path.read_bytes())
        results = self.post("history",query="示例合同 承诺",kind="custom",star=True)
        self.assertEqual(results["items"][0]["id"],item["id"])
        self.assertNotIn("workflow", results["items"][0])
        self.assertFalse(self.post("history", query="示例合同 承诺", omit_active=True)["items"])
        self.assertEqual(self.post("history",case_id=1)["items"], results["items"])
        self.assertFalse(self.post("history",case_id=3)["items"])
        self.assertFalse(self.post("history",**{"from":"2099-02-01"})["items"])
        self.post("modify",id=item["id"],op="star",value=False)
        self.assertFalse(self.post("history",star=True)["items"])
        self.assertEqual(self.post("preview",kind="today")["items"],[])
        self.assertNotIn("核对付款",self.client.get("/api/workbuddy/activity").text)
        event = next(row["id"] for row in self.client.get("/api/workbuddy/activity").json()["items"]
                     if row["label"].startswith("交回"))
        with patch("backend.workbuddy_tasks.time.monotonic",return_value=10**12):
            self.assertTrue(self.post("activity",activity_id=event)["archived"])
            trace, = self.post("trace", archived=True, id=item["id"])["items"]
            self.assertEqual(trace["id"], event)
            self.post("trace", status=404, archived=True, id="0"*64)
        response = self.client.post(BASE+"/saved-export",headers=self.headers,json={"id":item["id"],"format":"md","revision":record["revision"]})
        self.assertEqual(response.content.decode("utf-8-sig"),"承诺付款日期")
        with patch("backend.task_results.time.time",return_value=item["expires"]+1):
            self.assertFalse(self.post("history")["items"])
        self.post("saved",404,id=item["id"])

    def test_task_storage_preview_rechecks_scope_and_protects_stars(self):
        def add(name, case="1", kind="custom"):
            key = self.prepare(kind, text=name, case_id=case)
            self.read(key)
            self.submit(key, result="已核实" + name)
            return key, self.post("details", id=key)["saved_id"]

        denied = self.client.post(BASE+"/storage", headers={"Origin":self.app.origin}, json={"op":"summary"})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.post("storage", op="summary")["count"], 0)
        key, first = add("待清理甲")
        _, favorite = add("保留乙")
        _, other = add("另案丙", "3")
        _, other_type = add("研究丁", "", "research")
        stats = self.post("storage", op="summary")
        self.assertEqual(stats["count"], 4)
        self.assertEqual({c["id"] for c in stats["cases"]}, {0,1,3})
        self.assertNotIn("待清理甲", str(stats))
        self.assertEqual(len(stats["types"]),2)
        item, = self.post("history", query="甲")["items"]
        stamp = item["created_at"][:10]
        filters = {"from":stamp, "to":stamp, "case_id":1, "type":item["title"]}
        for bad in ({"from":"x"}, {"from":"2027-01-01","to":"2026-01-01"}, {"case_id":False}, {"unsafe":1}):
            self.post("storage", 422, op="preview", filters=bad)
        for excluded in ({"from":"2099-12-31"}, {"to":"2001-01-01"}, {"type":"其他"}):
            self.assertEqual(self.post("storage", op="preview", filters=excluded)["count"], 0)
        initial = self.post("storage", op="preview", filters=filters)
        self.assertEqual(initial["count"], 2)
        self.post("modify", op="star", id=favorite, value=True)
        self.post("storage", 409, op="clear", filters=filters, confirmation=initial["confirmation"])
        preview = self.post("storage", op="preview", filters=filters)
        self.assertEqual((preview["count"],preview["stars"]), (1,1))
        self.assertGreater(preview["bytes"],0)
        self.post("storage",409,op="clear",filters=filters)
        self.post("storage",409,op="clear",filters={"case_id":1},confirmation=preview["confirmation"])
        cleared = self.post("storage",op="clear",filters=filters,confirmation=preview["confirmation"])
        self.assertEqual(cleared["count"], 1)
        self.post("storage",409,op="clear",filters=filters,confirmation=preview["confirmation"])
        self.post("saved",404,id=first)
        self.assertNotIn("saved_id", self.post("details", id=key))
        self.assertEqual({r["id"] for r in self.post("history",query="已核实")["items"]}, {favorite,other,other_type})
        updated = self.post("storage",op="summary")
        self.assertEqual(updated["bytes"], stats["bytes"]-preview["bytes"])
        self.assertEqual(updated["stars"], 1)

    def test_index_and_cleanup_stay_with_owner_and_revision(self):
        from fastapi import HTTPException
        from backend.task_result_storage import manage
        from backend.task_results import Results
        from backend.workbuddy_activity import Activity
        store = Results(Activity(self.app.runtime))
        self.addCleanup(store.close)
        def add(key, owner, answer):
            task = dict(id=key,account=owner,state="done",kind="custom",title="自定义任务",
                        created_at="2026-12-26 12:00:00",request="核对",result=answer,names=[],case=None,
                        chat=[{"who":"user","text":"（２０２６）粤甲"}, {"who":"tool","text":"无关字段"}])
            return store.save(task,"always")["id"]

        def search(owner, query):
            return [r["id"] for r in store.search(owner,{"query":query},history=True)["items"]]

        first = add("first","one",'合同 "金额"')
        second = add("second","two","另案收款")
        self.assertEqual(search("one",'(2026)粤 "金额" 合同'), [first])
        self.assertEqual(search("one","甲"), [first])
        self.assertFalse(search("one","无关字段"))
        self.assertFalse(search("one","另案"))
        with store.db() as db:
            if store.indexed:
                self.assertTrue(db.execute("SELECT rowid FROM history_fts WHERE history_fts MATCH ?", ('"合 同"',)).fetchone())
        def action(op, **kwargs):
            return manage(store, "one", "test", dict(op=op,filters={},**kwargs), set())[0]
        self.assertEqual(action("summary")["count"], 1)
        preview = action("preview")
        self.assertEqual(add("first","one","复核交付"),first)
        self.assertFalse(search("one","金额"))
        self.assertEqual(search("one","复核交付"),[first])
        with self.assertRaises(HTTPException) as conflict:
            action("clear",confirmation=preview["confirmation"])
        self.assertEqual(conflict.exception.status_code,409)
        action("clear",confirmation=action("preview")["confirmation"])
        self.assertFalse(search("one","复核交付"))
        self.assertEqual(search("two","另案"),[second])
        with store.db() as db:
            if store.indexed:
                for term in ("合 同","复 核"):
                    self.assertFalse(db.execute("SELECT rowid FROM history_fts WHERE history_fts MATCH ?", ('"'+term+'"',)).fetchone())

    def test_expired_favorite_survives_until_unstarred(self):
        self.headers["X-Stella-Retention"] = "7"
        self.headers["X-Stella-History"] = "1"
        key = self.prepare("custom", text="到期收藏")
        self.read(key)
        self.submit(key,result="确认收藏")
        row, = self.post("history")["items"]
        self.post("modify", op="star", id=row["id"], value=True)
        with patch("backend.task_results.time.time", return_value=row["expires"]+1):
            kept, = self.post("history", query="确认收藏")["items"]
            self.assertTrue(kept["star"])
            self.assertIsNone(kept["expires"])
            saved = self.post("saved", id=row["id"])
            follow = self.post("continue", id=row["id"], revision=saved["revision"], text="到期后追问")
            self.read(follow["id"])
            self.submit(follow["id"], result="收藏追问答复")
            live, = self.post("search", query="收藏追问答复")["items"]
            self.assertEqual(live.get("saved_id"), row["id"])
            self.assertTrue(live["star"])
            self.assertEqual(self.post("details", id=follow["id"]).get("saved_id"), row["id"])
            self.post("modify", op="star", id=row["id"], value=False)
            self.assertFalse(self.post("history")["items"])
            transient = self.post("continue", source_id=follow["id"], text="仅临时追问")
            self.assertIn("收藏追问答复", self.read(transient["id"])["user_request"])
            self.submit(transient["id"], result="临时答复")
            self.assertFalse(self.post("history")["items"])

    def test_copy_expires_during_workbuddy_handoff_without_resaving_the_conversation(self):
        self.headers["X-Stella-Retention"] = "7"
        key = self.prepare("custom", text="核对清单")
        self.read(key)
        self.submit(key, result="原有记录")
        row, = self.post("history")["items"]
        saved = self.post("saved", id=row["id"])
        with patch("backend.task_results.time.time", return_value=row["expires"] - 60):
            follow = self.post("continue", id=row["id"], revision=saved["revision"], text="到期前追问")
            self.read(follow["id"])
            self.submit(follow["id"], result="本轮答复")
        with patch("backend.task_results.time.time", return_value=row["expires"] + 1):
            self.assertFalse(self.post("history")["items"])
            transient = self.post("continue", source_id=follow["id"], text="到期后追问")
            prompt = self.read(transient["id"])["user_request"]
            for text in ("原有记录", "到期前追问", "本轮答复"):
                self.assertEqual(prompt.count(text), 1)
            self.submit(transient["id"], result="临时答复")
            self.assertFalse(self.post("history")["items"])

    def test_delete_persistent_copy_leaves_live_result_and_no_automatic_resave(self):
        self.headers["X-Stella-Retention"] = "always"
        key = self.prepare("custom",text="比较账单")
        self.read(key)
        self.submit(key,result="账单已核对")
        first, = self.post("history")["items"]
        self.assertIsNone(first["expires"])
        self.post("modify",op="delete",id=first["id"])
        self.assertFalse(self.post("history")["items"])
        live = self.post("details",id=key)
        self.assertNotIn("saved_id",live)
        self.assertEqual(live["result"],"账单已核对")

    def test_todo_retries_require_same_arguments_and_specified_case(self):
        key = self.prepare("add_todo", text="提醒跟进", case_id="1")
        self.assertEqual(self.read(key)["return_via"], "stella_create_todo")
        payload = {"request_id": key, "case_id": 1, "title": "提醒跟进"}
        self.assertEqual(self.call("stella_create_todo", {**payload, "case_id": 3}).status_code, 422)
        self.assertEqual(self.call("stella_create_todo", payload).status_code, 200)
        self.assertTrue(self.call("stella_create_todo", payload).json()["replayed"])
        self.assertEqual(self.call("stella_create_todo", {**payload, "title": "变更"}).status_code, 409)
        self.app.action.assert_called_once()
        self.assertEqual(self.post("details", id=key)["state"], "done")

    def test_handoff_pagination_scanned_pdf_docx_and_image(self):
        import fitz
        from PIL import Image
        from zipfile import ZipFile
        buf, word = BytesIO(), BytesIO()
        Image.new("RGB", (64, 64), "white").save(buf, "PNG")
        with ZipFile(word, "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>匿名文书</w:t></w:r></w:p></w:body></w:document>')
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_image(page.rect, stream=buf.getvalue())
            key = self.prepare("custom", [("a.txt", b"a" * 6500), ("b.pdf", doc.tobytes()),
                                          ("c.docx", word.getvalue()), ("d.png", buf.getvalue())])
        self.read(key, 2, status=422)
        self.assertEqual(self.read(key)["next_page"], 2)
        self.assertIn("匿名文书", self.read(key, 4)["text"])
        self.assertEqual(len(self.read(key, 2)["text"]), 500)
        self.assertIn("image_jpeg", self.read(key, 3))
        self.assertIn("匿名文书", self.read(key, 4)["text"])
        with patch.object(workbuddy_stdio, "call_stella", return_value=self.read(key, 5)):
            result = workbuddy_stdio.respond({"id": 1, "jsonrpc": "2.0", "method": "tools/call",
                                              "params": {"name": "stella_read_task"}}, self.app.pairing)["result"]
        self.assertEqual(result["content"][1]["mimeType"], "image/jpeg")
        self.assertIsNone(json.loads(result["content"][0]["text"])["next_page"])
        self.submit(key, result="完成")

    def test_multiple_material_writes_share_the_handoff_and_each_filename_is_searchable(self):
        key = self.prepare("archive", [("甲.txt", b"alpha"), ("乙.txt", b"beta")], case_id="1")
        info = self.read(key)
        self.app.action.side_effect = [dict(id=i, title=name, case_id=1, open_in_stella="/case-files?case_id=1")
                                       for i, name in enumerate(["甲.txt", "乙.txt"], 1)]
        for file in info["files"]:
            self.assertEqual(self.call("stella_add_material", {**file, "case_id": 1}).status_code, 200)
        for term in ("甲.txt", "乙.txt", "示例01号"):
            result = self.client.post("/api/workbuddy/activity/search", headers=self.headers, json={"query":term})
            row, = result.json()["items"]
            self.assertEqual(row["subject"], "甲.txt、乙.txt")
            self.assertEqual([s["kind"] for s in row["steps"]], ["read", "write", "write"])
            self.assertNotIn(key, result.text)

    def test_archive_receipt_bound_to_original_and_target(self):
        self.assertEqual(self.post("cases", query="示例合同")["items"][0]["case_id"], 1)
        key = self.prepare("archive", [("归档.txt", b"original")], case_id="1")
        file = self.read(key)["files"][0]
        self.submit(key, status=422, result="虚报成功")
        for args in ({"case_id": 2}, {"case_id": 1, "filename": "other.txt"}, {"case_id": 1, "content_base64": "fake"}):
            self.assertEqual(self.call("stella_add_material", {**file, **args}).status_code, 422)
        for replay in (False, True):
            r = self.call("stella_add_material", {**file, "case_id": 1})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json().get("replayed", False), replay)
        self.app.action.assert_called_once()
        self.assertEqual(base64.b64decode(self.app.action.call_args.args[1]["content_base64"]), b"original")
        self.assertEqual(self.post("details", id=key)["state"], "done")

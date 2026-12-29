"""Real task routes with anonymous Word files, temporary grants and a fake Codex server."""
import base64
from contextlib import ExitStack
from io import BytesIO
import json
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from fastapi import HTTPException

from backend.pleading_delivery import Delivery
from tests import test_codex_tasks as codex, test_harness_tasks as harness, test_kimi_tasks as kimi
from tests import test_pleadings as drafts
from tests.test_workbuddy_tasks import BASE


def options(info, kind="defence", instruction="按本次手改稿补充履行情况。"):
    return dict(mode="rewrite", case_id=info["case_id"], kind=kind, base=info["id"],
                base_sha256=info["documents"][kind]["sha256"], instruction=instruction)


class RewriteTests(unittest.TestCase):
    setUp = drafts.DraftTests.setUp
    start = drafts.DraftTests.start
    finish = drafts.DraftTests.finish
    read = drafts.DraftTests.read
    submit = drafts.DraftTests.submit
    post = drafts.DraftTests.post
    material = drafts.DraftTests.material
    approve = drafts.DraftTests.approve
    bind_folder = drafts.DraftTests.bind_folder
    editor_copy = drafts.DraftTests.editor_copy

    def test_ambiguous_overlapping_amount_rejected_in_both_edit_paths(self):
        from backend import pleading_files, pleading_rewrite
        doc = Document()
        doc.add_paragraph("应收10000元。")
        path = self.root / "金额.docx"
        doc.save(path)
        original = path.read_bytes()
        edit = dict(paragraph=1, old="000", new="24")
        with self.assertRaises(HTTPException):
            pleading_rewrite._apply(original, [edit], self.root)
        with self.assertRaises(HTTPException):
            pleading_files.references(path, [], [], changes=[edit])
        self.assertEqual(path.read_bytes(), original)

    def test_implicit_hidden_paragraph_and_character_styles_not_sent(self):
        from backend.pleading_rewrite import _parts
        for name in ("Normal", "Default Paragraph Font"):
            with self.subTest(style=name):
                doc = Document()
                doc.styles[name].font.hidden = True
                doc.add_paragraph("默认隐藏的内部备注")
                data = BytesIO()
                doc.save(data)
                self.assertEqual(_parts(data.getvalue())[1], [])

    def test_followup_reads_selected_saved_document_not_siblings_or_evidence(self):
        job = self.start(["defence", "brief", "list", "folder"])
        self.read(job)
        self.material(job, "workspace", file_id=1)
        info = self.finish(job, documents=[dict(kind="defence", text="初稿意见。"),
                                           dict(kind="brief", text="同批其他稿件。")],
                           evidence=[dict(name="原始材料", source="C1", pages="1", purpose="不交给追问")])
        doc = Document()
        doc.sections[0].header.paragraphs[0].text = "页眉"
        p = doc.add_paragraph("新版 方案。")
        p.add_run("隐藏内容").font.hidden = True
        for tag, text in (("del", "已删除"), ("ins", "新增")):
            mark = OxmlElement("w:" + tag)
            mark.append(p.add_run(text)._r)
            p._p.append(mark)
        doc.add_table(1, 1).cell(0, 0).text = "表格 123"
        buf = BytesIO()
        doc.save(buf)
        revised = self.post("pleading-revise", case_id=1, version_id=info["id"], replacement="defence",
                            editor_sha256=options(info)["base_sha256"], blob=base64.b64encode(buf.getvalue()).decode())
        selection = dict(kind="defence", version_id=revised["id"])
        other = self.original()
        self.post("continue", 409, source_id=job, text="核对", draft_ref=dict(selection, version_id=other["id"]))
        self.post("continue", 422, source_id=job, text="核对", draft_ref=dict(selection, file="材料.pdf"))
        next_id = self.post("continue", source_id=job, text="文稿写了什么？", draft_ref=selection)["id"]
        request = dict(task_id=next_id, view="draft")
        self.assertEqual(self.call("stella_read_task", request).status_code, 403)
        first = self.read(next_id)
        self.assertIn("版本 2", first["instruction"])
        self.assertIn("共 12 字", first["instruction"])
        self.assertNotIn("新版", str(first))
        self.assertNotIn("case_materials", first)
        selected = self.call("stella_read_task", request).json()
        self.assertEqual(selected["text"], "新版 方案。新增\n表格 123")
        self.assertEqual(selected["characters"], 12)
        self.assertNotIn("同批", str(selected))
        self.assertNotIn("原始材料", str(selected))
        self.assertEqual(self.call("stella_read_task", dict(request, char_offset=-1)).status_code, 422)
        self.submit(next_id, result="已核对。")
        self.assertEqual(self.call("stella_read_task", request).status_code, 403)
        path = self.root / revised["destination"] / revised["documents"]["defence"]["file"]
        path.write_bytes(drafts.sample("外部手改本"))
        self.post("continue", 409, source_id=next_id, text="请核对", draft_ref=selection)
        self.assertIn("外部手改本", Document(path).paragraphs[1].text)

    def original(self):
        job = self.start(["defence", "brief", "list", "folder"])
        self.read(job)
        self.material(job, "workspace", file_id=1)
        return self.finish(job, documents=[dict(kind="defence", text="旧稿占位。"),
                                            dict(kind="brief", text="不发送兄弟文书。")],
                           review=["不发送前次核对。"],
                           evidence=[dict(name="案卷合同", source="C1", pages="1", purpose="载明履行期限")])

    def rewrite(self, opts, status=200, uploads=(), **extra):
        data = dict(kind="custom", text=opts["instruction"], options=json.dumps({"pleadings":opts}))
        data.update(extra)
        response = self.client.post(BASE, headers=self.headers, data=data, files=uploads)
        self.assertEqual(response.status_code, status, response.text[:300])
        return response.json().get("id")

    def test_from_saved_manual_edit_only_selected_body_no_material_grant(self):
        info = self.original()
        doc = Document()
        doc.sections[0].header.paragraphs[0].text = "不发送页眉"
        doc.sections[0].footer.paragraphs[0].text = "不发送页脚"
        p = doc.add_paragraph()
        p.add_run("用户手改稿").bold = True
        p.add_run("已付")
        p.add_run("金额应核实。")
        p.add_run("不发送隐藏文本").font.hidden = True
        hidden = doc.styles.add_style("Secret", WD_STYLE_TYPE.CHARACTER)
        hidden.font.hidden = True
        inherited = doc.styles.add_style("Inherited", WD_STYLE_TYPE.CHARACTER)
        inherited.base_style = hidden
        p.add_run("不发送继承隐藏样式", style=inherited)
        for part in ("begin", "separate", "end"):
            node = OxmlElement("w:fldChar")
            node.set(qn("w:fldCharType"), part)
            p.add_run()._r.append(node)
            if part == "separate":
                p.add_run("不发送域内容")
        doc.add_table(1, 1).cell(0, 0).text = "原表格"
        buf = BytesIO()
        doc.save(buf)
        saved = self.post("pleading-revise", case_id=1, version_id=info["id"],
                          replacement="defence", editor_sha256=options(info)["base_sha256"],
                          blob=base64.b64encode(buf.getvalue()).decode())
        old = self.root / saved["destination"]
        before = {p.relative_to(old):p.read_bytes() for p in old.rglob("*") if p.is_file()}
        self.app.enable(case_materials=False)
        request = options(saved, instruction="按本次手改稿补充履行情况。\n保留原表格。")
        job = self.rewrite(request, text=request["instruction"].replace("\n", "\r\n"))
        data = self.read(job)
        self.assertEqual(data["user_request"], request["instruction"])
        self.assertEqual(data["pleadings"]["paragraphs"], [dict(id=1, text="用户手改稿已付金额应核实。"),
                                                          dict(id=2, text="原表格")])
        self.assertNotIn("case", data)
        self.assertNotIn("case_materials", data)
        self.assertNotIn("workspace_files", data)
        for secret in ("不发送", "旧稿占位", "案卷合同", "材料.pdf", "甲公司", request["base"]):
            self.assertNotIn(secret, json.dumps(data, ensure_ascii=False))
        result = self.finish(job, edits=[dict(paragraph=1, old="已付金额", new="履行情况", after=["新增一段。"]),
                                         dict(paragraph=2, old="原表格", new="核对表格")],
                             review=["请核对新表。"])
        self.assertTrue(result["saved"])
        headers = {**self.headers, "X-Stella-History": "1"}
        live, = self.client.post(BASE + "/search", headers=headers, json={"query": "手改稿"}).json()["items"]
        self.assertEqual(live["case_id"], 1)
        self.assertIs(live["has_draft"], True)
        saved_row, = self.post("history", case_id=1, query="手改稿", has_draft=True)["items"]
        self.assertEqual(saved_row["id"], live["saved_id"])
        self.assertFalse(self.post("history", case_id=3, query="手改稿", has_draft=True)["items"])
        self.assertEqual(result["series"], saved["series"])
        self.assertEqual(result["version"], saved["version"]+1)
        self.assertIn("请核对新表。", result["review"])
        self.assertEqual(result["documents"]["defence"]["delivery"], "AI 续改稿")
        folder = self.root / result["destination"]
        self.assertNotEqual(old, folder)
        for relative, original in before.items():
            self.assertEqual((old/relative).read_bytes(), original)
            if str(relative) != saved["documents"]["defence"]["file"]:
                self.assertEqual((folder/relative).read_bytes(), original)
        blob, digest = self.editor_copy("defence", case_id=1, version_id=result["id"])
        self.assertEqual(digest, options(result)["base_sha256"])
        with ZipFile(BytesIO(buf.getvalue())) as first, ZipFile(BytesIO(blob)) as second:
            self.assertEqual(first.namelist(), second.namelist())
            for name in first.namelist():
                if name != "word/document.xml":
                    self.assertEqual(first.read(name), second.read(name))
        changed = Document(BytesIO(blob))
        self.assertTrue(changed.paragraphs[0].runs[0].bold)
        self.assertTrue(changed.paragraphs[0].text.startswith("用户手改稿履行情况应核实。"))
        self.assertEqual(changed.paragraphs[1].text, "新增一段。")
        self.assertEqual(changed.tables[0].cell(0,0).text, "核对表格")
        # The retained document, rather than live task memory, is sufficient.
        next_job = self.rewrite(options(result))
        self.assertIn("新增一段。", json.dumps(self.read(next_job), ensure_ascii=False))

    def test_rejects_other_inputs_unknown_versions_and_edits_to_changed_source(self):
        info = self.original()
        opts = options(info)
        for other in (dict(base="0"*32), dict(kind="unknown"), dict(case_id=0)):
            self.rewrite(dict(opts, **other), status=404)
        for extra in (dict(uploads=[("file", ("旁件.txt", b"extra"))]), dict(case_id=1), dict(text="私自更改指令")):
            self.rewrite(opts, status=422, **extra)
        self.rewrite(dict(opts, base_sha256="1"*64), status=409)
        self.rewrite(dict(opts, items=[]), status=422)
        for agent, owner in (("Codex",""), ("WorkBuddy","other")):
            store = Delivery(self.root, self.app.get_db, agent, owner)
            with self.assertRaises(HTTPException) as error:
                store.load(1, opts["base"])
            self.assertEqual(error.exception.status_code, 404)
        job = self.rewrite(opts)
        data = self.read(job)
        index = next(p["id"] for p in data["pleadings"]["paragraphs"] if "旧稿占位" in p["text"])
        valid = dict(paragraph=index, old="旧稿占位", new="核对履行情况")
        for edit in (dict(valid, old="不存在"), dict(valid, paragraph=99), dict(valid, kind="brief"),
                     dict(valid, new="跨行\n编辑")):
            self.submit(job, status=422, result=json.dumps(dict(edits=[edit])))
        self.submit(job, status=422, result=json.dumps(dict(edits=[valid, valid])))
        self.submit(job, status=422, result=json.dumps(dict(edits=[valid], documents=[])))
        original = self.root / info["destination"] / info["documents"]["defence"]["file"]
        original.write_bytes(drafts.sample())
        self.submit(job, status=409, result=json.dumps(dict(edits=[valid])))
        self.rewrite(opts, status=409)
        original.write_bytes(b"changed")
        self.rewrite(opts, status=409)

    def test_source_change_after_build_is_not_published(self):
        info = self.original()
        job = self.rewrite(options(info))
        data = self.read(job)
        index = next(p["id"] for p in data["pleadings"]["paragraphs"] if "旧稿占位" in p["text"])
        original = self.root / info["destination"] / info["documents"]["defence"]["file"]
        publish = Delivery.publish
        def race(*args, **kwargs):
            original.write_bytes(drafts.sample())
            return publish(*args, **kwargs)
        with patch.object(Delivery, "publish", race):
            self.submit(job, status=409, result=json.dumps(dict(
                edits=[dict(paragraph=index, old="旧稿占位", new="修改")])))
        self.assertNotIn("draft_result", self.post("details", id=job))
        self.assertEqual(len(list(original.parent.parent.iterdir())), 1)

    def test_grant_owner_must_match_at_pickup_and_submission(self):
        info = self.original()
        job = self.rewrite(options(info))
        credentials = self.app.pairing.read_bytes()
        switched = json.dumps(dict(json.loads(credentials), account="another-user"))
        self.app.pairing.write_text(switched)
        self.read(job, status=403)
        self.app.pairing.write_bytes(credentials)
        self.read(job)
        self.app.pairing.write_text(switched)
        self.submit(job, status=403, result=json.dumps(dict(
            edits=[dict(paragraph=2, old="旧稿占位", new="另存版本")])))


class _AgentRewrite:
    tool_result = codex.CodexTests.tool_result

    def run_task(self, opts, response, *, answer=None):
        data = dict(kind="custom", text=opts.get("instruction", "首次起草"), options=json.dumps(dict(pleadings=opts)))
        result = self.client.post(self.base, headers=self.headers, data=data)
        self.assertEqual(result.status_code, 200, result.text[:250])
        self.key = result.json()["id"]
        received = self.tool_result()
        self.server.tool("stella_submit_task", task_id=self.key, result=json.dumps(response))
        self.assertEqual(self.tool_result()["state"], "done")
        if answer:
            self.server.emit("item/completed", item=dict(type="agentMessage", text=answer))
        self.server.complete()
        return received, self.wait(lambda t:not t["running"])["draft_result"]

    def test_draft_followup_in_live_then_expired_session(self):
        self.grant(knowledge=True, cases=True, case_materials=False)
        self.headers.update({"X-Stella-Codex-Mode":"isolated", "X-Stella-Materials":"originals-v1",
                             "X-Stella-Retention":"always"})
        _, original = self.run_task(dict(items=[dict(kind="defence")], identity="被告", stage="一审", local_save=True),
                                    dict(documents=[dict(kind="defence", text="仅正文可见的 5 元。")]))
        selection = dict(version_id=original["id"], kind="defence")
        def post(method, **body):
            r = self.client.post(self.base + "/" + method, headers=self.headers, json=body)
            self.assertEqual(r.status_code, 200, r.text[:300])
            return r.json()

        self.server.hold_reply = True
        post("reply", id=self.key, draft_ref=selection, text="你起草的这篇答辩状有多少个字？")
        self.wait(lambda t:t["running"] and self.server.turn == 2)
        prompt = self.server.params["input"][-1]["text"]
        self.assertIn("共 14 字", prompt)
        self.assertNotIn("仅正文可见", prompt)
        self.server.emit("item/completed",item=dict(type="agentMessage", text="统计完成。"))
        self.server.complete()
        done = self.wait(lambda t:not t["running"])
        key = done["saved_id"]
        saved = post("saved", id=key)
        self.assertEqual(done["draft_turn"], 0)
        self.assertEqual(saved["draft_turn"], 0)
        questions = [line for line in saved["chat"] if line["who"]=="user"]
        self.assertIn("版本 1 · 本机统计 14 字", questions[0].get("draft_label", ""))
        self.assertNotIn("仅正文可见", str(saved))
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=time.monotonic()+7201):
            r = self.client.post(self.base + "/details", headers=self.headers, json={"id":self.key})
            self.assertEqual(r.status_code, 404)
        self.key = post("continue", id=key, revision=saved["revision"], text="核心意见是什么？",
                        draft_ref=selection)["id"]
        self.wait(lambda t:t["running"] and self.server.turn == 3)
        self.assertEqual(self.server.tool_names, ["stella_read_task"])
        self.assertIn("view=draft", self.server.params["input"][-1]["text"])
        self.server.tool("stella_read_task", task_id=self.key, view="draft")
        body = self.tool_result()
        self.assertEqual(body["text"], "民事答辩状\n仅正文可见的 5 元。")
        self.assertEqual(body["characters"], 14)
        self.server.emit("item/completed",item=dict(type="agentMessage", text="已读取文稿。"))
        self.server.complete()
        self.assertEqual(self.wait(lambda t:not t["running"])["draft_turn"], 0)
        reopened = post("saved", id=key)
        self.assertNotIn("仅正文可见", str(reopened))
        self.assertEqual([m.get("draft_label") for m in reopened["chat"] if m["who"]=="user"],
                         [questions[0]["draft_label"]]*2)
        supplement = dict(id=self.key, revision=post("details", id=self.key)["revision"],
                          text="结合新增附件核对", draft_ref=selection)
        response = self.client.post(self.base, headers=self.headers,
                                    data=dict(kind="supplement", text=json.dumps(supplement)),
                                    files={"file":("补充.txt", "本次附加的文字".encode())})
        self.assertEqual(response.status_code, 200, response.text[:200])
        self.wait(lambda t:t["running"] and self.server.turn == 4)
        self.server.tool("stella_read_task", task_id=self.key, view="draft")
        self.assertEqual(self.tool_result()["text"], body["text"])
        self.server.tool("stella_read_task", task_id=self.key, page=1)
        self.assertIn("本次附加", self.tool_result()["text"])
        self.server.complete()
        self.wait(lambda t:not t["running"])
        post("reply", id=self.key, text="不引用文稿")
        self.wait(lambda t:t["running"] and self.server.turn == 5)
        self.server.tool("stella_read_task", task_id=self.key, view="draft")
        self.tool_result(False)
        self.server.complete()

    def test_local_versions_across_isolated_and_native_modes(self):
        self.grant(knowledge=True, cases=True, case_materials=False)
        self.headers.update({"X-Stella-Codex-Mode":"isolated", "X-Stella-Materials":"originals-v1"})
        _, original = self.run_task(dict(items=[dict(kind="defence")], identity="被告", stage="一审", local_save=True),
                                    dict(documents=[dict(kind="defence", text="首份文稿。")]))
        self.assertTrue(original["local"])
        for mode in self.modes:
            source, old, new = original, "首份文稿", "另存版本" if mode == "isolated" else "另一份修改"
            self.headers["X-Stella-Codex-Mode"] = mode
            received, revised = self.run_task(options(source), dict(edits=[dict(paragraph=2, old=old, new=new)]))
            self.assertTrue(revised["local"] and revised["saved"])
            self.assertEqual(revised["series"], source["series"])
            self.assertNotEqual(revised["id"], source["id"])
            self.assertNotIn("stella_search_knowledge", self.server.tool_names)
            self.assertNotIn("stella_read_case_material", self.server.tool_names)
            self.assertNotIn("stella_read_records", self.server.tool_names)
            self.assertNotIn("首次起草", json.dumps(received, ensure_ascii=False))
            self.assertIn(old, received["pleadings"]["paragraphs"][1]["text"])
            result = self.client.post(self.base + "/pleading-editor", headers=self.headers,
                                      json=dict(kind="defence", case_id=0, version_id=revised["id"]))
            self.assertEqual(result.status_code, 200)
            self.assertIn(new, Document(BytesIO(result.content)).paragraphs[1].text)


class EmbeddedRewriteTests(_AgentRewrite, unittest.TestCase):
    base = "/api/codex/tasks"
    modes = ("isolated", "native")
    setUp = codex.CodexTests.setUp
    grant = codex.CodexTests.grant
    post = codex.CodexTests.post
    wait = codex.CodexTests.wait

    def test_draft_delivery_turn_survives_followups(self):
        self.grant(cases=True)
        self.headers.update({"X-Stella-Codex-Mode":"isolated", "X-Stella-Materials":"originals-v1",
                             "X-Stella-Retention":"always"})
        opts = dict(items=[dict(kind="complaint")], identity="原告", stage="一审", local_save=True)
        r = self.client.post(self.base, headers=self.headers, data=dict(
            kind="custom", text="起草诉状", options=json.dumps(dict(pleadings=opts))))
        self.key = r.json()["id"]
        self.tool_result()
        self.post("reply", text="补充请求利息")
        self.server.tool("stella_submit_task", task_id=self.key, result=json.dumps(dict(
            documents=[dict(kind="complaint", text="支付合同余款及利息。")])))
        self.assertEqual(self.tool_result()["state"], "done")
        self.server.complete()
        done = self.wait(lambda t:not t["running"])
        self.assertEqual(done["draft_turn"], 1)
        self.post("reply", text="请说明起草依据")
        self.wait(lambda t:not t["running"] and self.server.turn == 2)
        saved = self.post("saved", id=done["saved_id"])
        self.assertEqual(saved["draft_turn"], 1)
        self.assertEqual([m["text"] for m in saved["chat"] if m["who"] == "user"], ["补充请求利息", "请说明起草依据"])
        self.assertEqual(saved["draft_version"]["version_id"], done["draft_result"]["id"])

    def test_live_saved_draft_read_to_end_with_no_access_to_another_version(self):
        self.grant()
        self.headers.update({"X-Stella-Codex-Mode":"isolated", "X-Stella-Materials":"originals-v1"})
        _, original = self.run_task(dict(items=[dict(kind="complaint")], identity="原告", stage="一审", local_save=True),
                                    dict(documents=[dict(kind="complaint", text="甲"*16000 + "\n末段。")]))
        saved = self.post("saved", id=self.post("details")["saved_id"])
        self.server.hold_reply = True
        same = self.post("continue", id=saved["id"], revision=saved["revision"], live_id=self.key,
                         text="最后一段是什么？", draft_ref=dict(version_id=original["id"], kind="complaint"))
        self.assertEqual(same["id"], self.key)
        self.wait(lambda t:t["running"] and self.server.turn == 2)
        self.server.tool("stella_read_task", task_id=self.key, view="draft", version_id="0"*32)
        self.tool_result(False)
        self.server.tool("stella_read_task", task_id=self.key, view="draft")
        first = self.tool_result()
        self.assertEqual(first["characters"], 16008)
        self.assertNotIn("末段", first["text"])
        self.server.tool("stella_read_task", task_id=self.key, view="draft", char_offset=first["next_char_offset"])
        last = self.tool_result()
        self.assertTrue(last["text"].endswith("末段。"))
        self.assertIsNone(last["next_char_offset"])
        self.server.complete()


class KimiRewriteTests(_AgentRewrite, unittest.TestCase):
    base = "/api/kimi/tasks"
    modes = ("isolated",)
    setUp = kimi.KimiTests.setUp
    grant = kimi.KimiTests.grant
    post = kimi.KimiTests.post
    wait = kimi.KimiTests.wait


class HarnessRewriteTests(_AgentRewrite, unittest.TestCase):
    base = "/api/harness/tasks"
    modes = ("isolated", "native")
    grant = harness.HarnessTests.grant
    post = harness.HarnessTests.post
    action = harness.HarnessTests.action
    wait = harness.HarnessTests.wait
    transport = harness.HarnessTests.transport

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.enterContext = stack.enter_context
        harness.HarnessTests.setUp(self)

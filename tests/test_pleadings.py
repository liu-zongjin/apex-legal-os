"""Anonymous local task fixtures. Never connect to a real account, Word or case database."""
import json
import base64
import hashlib
import os
import shutil
import subprocess
import unittest
from unittest.mock import patch
import itertools
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.shared import Cm, Pt
import fitz

from tests import test_workbuddy_tasks as handoff


def sample(text="（2099）示范民初12号"):
    doc = Document()
    doc.add_heading("民事答辩状",0)
    doc.add_paragraph(text)
    doc.add_paragraph("答辩意见应当结合各方陈述和原始凭证，逐项说明事实依据。")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


class DraftTests(unittest.TestCase):
    post = handoff.HandoffTests.post
    read = handoff.HandoffTests.read
    material = handoff.HandoffTests.material
    submit = handoff.HandoffTests.submit
    approve = handoff.HandoffTests.approve
    bind_folder = handoff.HandoffTests.bind_folder

    def setUp(self):
        handoff.HandoffTests.setUp(self)
        self.headers["X-Stella-Materials"]="originals-v1"
        self.app.enable(case_materials=True)
        self.bind_folder()
        self.root = self.app.runtime.resolve()
        self.ctx = self.post("pleading-context", case_id=1)
        self.assertTrue(self.ctx["writable"])
        self.pdf = self.root / "材料.pdf"
        handoff.scanned_bundle(self.pdf)

    def start(self, kinds, templates=(), status=200, **opts):
        scope = dict(self.post("case-scope",case_id=1),paths=[self.pdf.name],pleadings=True)
        choice = dict(identity="甲公司 · 被告",stage="一审",items=[
            dict(kind=x) if isinstance(x,str) else x for x in kinds
        ], binding=self.ctx["binding"],output=self.ctx["output"],autosave=True)
        choice.update(opts)
        request = dict(kind="custom",case_id=1,text="起草",case_scope=json.dumps(self.approve(scope)),
                       options=json.dumps(dict(pleadings=choice)))
        r = self.client.post(handoff.BASE,headers=self.headers,data=request,files=[("sample",f) for f in templates])
        self.assertEqual(r.status_code,status,r.text[:300])
        return r.json().get("id")

    def finish(self, key, **data):
        self.assertEqual(self.submit(key,result=json.dumps(data))["state"],"done")
        return self.post("details",id=key)["draft_result"]

    def save_presets(self, options, templates=(), status=200):
        response = self.client.post(handoff.BASE + "/pleading-presets",headers=self.headers,
                                    data={"options":json.dumps(options)},files=[("sample",f) for f in templates])
        self.assertEqual(response.status_code,status,response.text[:300])
        if status==200:
            self.assertEqual(response.headers["cache-control"],"no-store")
            return response.json()["presets"]

    def test_settings_presets_apply_to_all_preserve_skills_and_remove_independently(self):
        with patch("backend.pleading_tasks.catalog",return_value={"trial":{"id":"trial","source":"Stella"}}):
            documents = self.post("pleading-skills")["documents"]
            presets = self.save_presets(dict(targets={"appeal":None},samples=[],skill="trial"))
        targets = {name:presets.get(name,{}).get("stamp") for name in documents if name not in ("folder","custom")}
        templates = [("甲.docx",sample("第一份示例。")),("乙.docx",sample("第二份示例。"))]
        settings = dict(targets=targets,samples=[dict(sample=0),dict(sample=1)],reference="layout",
                        auto_apply=True,layout_index=1)
        presets = self.save_presets(settings,templates)
        self.assertEqual(presets.keys(),targets.keys())
        self.assertEqual(len(set(p["stamp"] for p in presets.values())),len(targets))
        for name, preset in presets.items():
            self.assertEqual(preset["names"],["甲.docx","乙.docx"])
            self.assertEqual(preset["layout_index"],1)
            self.assertTrue(preset["auto_apply"])
            self.assertEqual(preset["skill"],"trial" if name=="appeal" else "")
        copy = dict(source="brief",samples=[dict(preset=presets["brief"]["stamp"],index=1),dict(sample=0)],
                    reference="writing",targets={k:presets[k]["stamp"] for k in ("defence","appeal")})
        updated = self.save_presets(copy,[templates[0]])
        self.assertEqual(updated["appeal"]["skill"],"trial")
        self.assertFalse(updated["defence"]["auto_apply"])
        self.assertEqual(updated["defence"]["names"],["乙.docx","甲.docx"])
        self.assertEqual(updated["brief"],presets["brief"])
        cleared = self.save_presets(dict(targets={k:updated[k]["stamp"] for k in ("brief","appeal")},samples=[]))
        self.assertNotIn("brief",cleared)
        self.assertEqual(cleared["appeal"]["skill"],"trial")
        self.assertEqual(cleared["appeal"]["names"],[])
        refs = [dict(preset=cleared["defence"]["stamp"],index=i) for i in range(2)]
        key = self.start([dict(kind="defence",reference="writing",samples=refs)],mode="plan")
        rule, = self.read(key)["pleadings"]["items"]
        self.assertEqual([Path(s["sample_copy"]).read_bytes() for s in rule["samples"]],[t[1] for t in templates[::-1]])
        self.post("cancel",id=key)
        self.assertNotIn("appeal",self.save_presets(dict(targets={"appeal":cleared["appeal"]["stamp"]},samples=[],skill="")))

    def test_settings_presets_recheck_authorization_stamps_and_rollback(self):
        templates = [("示例.docx",sample())]
        settings = dict(targets={"brief":None},samples=[dict(sample=0)],reference="layout",auto_apply=True)
        self.save_presets(dict(settings,reference="both"),templates,422)
        for invalid in ("custom","folder","../brief"):
            self.save_presets(dict(settings,targets={invalid:None}),templates,422)
        self.save_presets(settings,[("不可用.docx",b"not a document")],422)
        self.save_presets(dict(settings,layout_index=1),templates,422)
        self.save_presets(dict(settings,skill="unavailable"),templates,409)
        previous = self.save_presets(settings,templates)
        stamp = previous["brief"]["stamp"]
        self.save_presets(dict(settings,targets={"appeal":None,"brief":None}),templates,409)
        self.save_presets(dict(settings,source="brief",samples=[dict(preset="stale",index=0)]),(),409)
        update = dict(settings,targets={"brief":stamp,"appeal":None})
        replace = os.replace
        def fail_second(src,dst):
            if Path(dst).name=="appeal.json":
                raise OSError("No space")
            return replace(src,dst)
        with patch("backend.pleading_samples.os.replace",side_effect=fail_second):
            self.save_presets(update,templates,409)
        self.assertEqual(self.post("pleading-skills")["presets"],previous)
        root = next((self.root/"data"/"pleading-presets").iterdir())
        self.assertEqual({path.name for path in root.iterdir()},{"brief.json",stamp+".docx"})
        from backend.pleading_samples import fingerprint
        grant = json.loads(self.app.pairing.read_bytes())
        def switch_account(blob):
            self.app.pairing.write_text(json.dumps(dict(grant,account="another-user")))
            return fingerprint(blob)
        with patch("backend.pleading_samples.fingerprint",side_effect=switch_account):
            self.save_presets(update,templates,409)
        self.assertEqual(self.post("pleading-skills")["presets"],{})
        self.app.pairing.write_text(json.dumps(grant))
        self.assertEqual(self.post("pleading-skills")["presets"],previous)
        self.headers.pop("X-Stella-Tasks")
        self.save_presets(update,templates,403)

    def test_regular_draft_remember_keeps_layout_default_but_never_auto_sends_originals(self):
        settings = dict(targets={"brief":None},samples=[dict(sample=0)],reference="layout",auto_apply=True)
        preset = self.save_presets(settings,[("参考.docx",sample())])["brief"]
        for reference in ("layout","both"):
            item = dict(kind="brief",samples=[dict(preset=preset["stamp"],index=0)],remember=True,reference=reference)
            job = self.start([item],mode="plan")
            self.post("cancel",id=job)
            preset = self.post("pleading-skills")["presets"]["brief"]
            self.assertEqual(preset["auto_apply"],reference=="layout")

    def test_shared_presets_seed_once_keep_individuals_and_check_draft_stamps(self):
        templates = [("示例甲.docx",sample("甲")),("示例乙.docx",sample("乙"))]
        options = dict(samples=[dict(sample=0),dict(sample=1)],reference="layout",layout_index=1,auto_apply=True)
        skills = {"personal":{"id":"personal","source":"WorkBuddy"},"stella-demo":{"id":"stella-demo","source":"Stella"}}
        with patch("backend.pleading_tasks.catalog",return_value=skills):
            self.save_presets(dict(options,targets={"brief":None},skill="personal"),templates)
            personal = self.save_presets(dict(options,targets={"defence":None},skill="stella-demo"),templates)
        enable = dict(set_shared=True,shared=False,seed=True)
        with patch("backend.pleading_samples._write_copy",side_effect=OSError("full")):
            self.save_presets(enable,status=409)
        state = self.post("pleading-skills")
        self.assertFalse(state["shared_exists"])
        self.assertEqual(state["personal_count"],2)
        shared = self.save_presets(enable)
        self.assertNotEqual(shared["brief"]["stamp"],personal["brief"]["stamp"])
        self.assertEqual(shared["brief"]["skill"],"")
        self.assertEqual(shared["defence"]["skill"],"stella-demo")
        self.assertTrue(shared["brief"]["auto_apply"])
        self.assertEqual(shared["brief"]["layout_index"],1)
        self.save_presets(enable,status=409)
        with patch("backend.pleading_tasks.catalog",return_value=skills):
            self.save_presets(dict(samples=[],shared=True,targets={"appeal":None},skill="personal"),status=409)
        self.start([dict(kind="brief",remember=True,skill="named:example")],shared=True,status=422)
        item = dict(kind="brief",samples=[dict(preset=shared["brief"]["stamp"],index=1)],remember=True,
                    preset_stamp=shared["brief"]["stamp"],reference="writing")
        self.start([item],status=409)
        job = self.start([item],shared=True,mode="plan")
        rule, = self.read(job)["pleadings"]["items"]
        self.assertEqual(Path(rule["sample_copy"]).read_bytes(),templates[1][1])
        self.post("cancel",id=job)
        self.start([dict(item,samples=[])],shared=True,status=409)
        updated = self.post("pleading-skills")["presets"]
        self.assertFalse(updated["brief"]["auto_apply"])
        self.assertEqual(updated["brief"]["names"],["示例乙.docx"])
        disabled = self.save_presets(dict(set_shared=False,shared=True,seed=False))
        self.assertEqual(disabled,personal)
        self.assertEqual(self.save_presets(enable),updated)

    def test_shared_preset_switch_during_upload_cannot_write_to_previous_library(self):
        from backend import pleading_samples
        self.save_presets(dict(set_shared=True,shared=False,seed=False))
        write = pleading_samples._write_copy
        def switch(path,blob,copies,key):
            write(path,blob,copies,key)
            pleading_samples.switch_library(path.parent.parent/"local",True,False,False,lambda:None)
        with patch("backend.pleading_samples._write_copy",side_effect=switch):
            self.save_presets(dict(shared=True,targets={"brief":None},samples=[dict(sample=0)]),
                              [("示例.docx",sample())],status=409)
        self.assertFalse(self.post("pleading-skills")["shared"])
        self.assertEqual(self.save_presets(dict(set_shared=True,shared=False,seed=False)),{})

    def editor_copy(self, kind, **version):
        response = self.client.post(handoff.BASE + "/pleading-editor", headers=self.headers,
                                    json=dict(version, kind=kind))
        self.assertEqual(response.status_code, 200, response.content[:120])
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["content-type"],
                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        self.assertEqual(response.headers["x-document-hash"], hashlib.sha256(response.content).hexdigest())
        return response.content, response.headers["x-document-hash"]

    def test_editor_snapshot_and_save_new_version_without_rewriting_other_files(self):
        job = self.start(["defence", "list", "folder"])
        self.read(job)
        self.material(job, "workspace", file_id=1)
        info = self.finish(job, documents=[dict(kind="defence", text="请核对合同及签收记录。")],
                           evidence=[dict(name="合同", source="C1", pages="1", purpose="载明履行期限")])
        version = dict(case_id=1, version_id=info["id"])
        directory = self.root / info["destination"]
        before = {p.relative_to(directory): p.read_bytes() for p in directory.rglob("*") if p.is_file()}
        source, digest = self.editor_copy("defence", **version)
        filename = Path(info["documents"]["defence"]["file"])
        self.assertEqual(source, before[filename])
        changed = sample("请核实签收时间及履行期限。")
        request = dict(version, replacement="defence", editor_sha256=digest,
                       blob=base64.b64encode(changed).decode())
        revised = self.post("pleading-revise", **request)
        self.assertNotEqual(revised["destination"], info["destination"])
        self.assertEqual(revised["version"], info["version"] + 1)
        for relative, original in before.items():
            self.assertEqual((directory / relative).read_bytes(), original)
            self.assertEqual((self.root / revised["destination"] / relative).read_bytes(),
                             changed if relative == filename else original)
        self.assertEqual(self.editor_copy("defence", case_id=1, version_id=revised["id"])[0], changed)
        self.assertEqual(self.post("pleading-revise", **request)["id"], revised["id"])
        self.assertEqual(len(self.post("pleading-history", case_id=1)["items"]), 2)
        # A retried identical save must not report success if someone changed the published version.
        published = self.root / revised["destination"] / filename
        external = sample("其他程序另行修改的文稿。")
        published.write_bytes(external)
        self.post("pleading-revise", status=409, **request)
        self.assertEqual(published.read_bytes(), external)
        self.assertEqual(len(self.post("pleading-history", case_id=1)["items"]), 2)

    def test_editor_list_keeps_table_bytes_and_updates_proof_purpose(self):
        job = self.start(["list"])
        self.read(job)
        self.material(job, "workspace", file_id=1)
        info = self.finish(job, evidence=[dict(name="收据", source="C1", pages="1", purpose="收款事实")])
        version = dict(case_id=1, version_id=info["id"])
        source, digest = self.editor_copy("list", **version)
        doc = Document(BytesIO(source))
        purpose = "已收到首笔款项。"
        doc.tables[0].rows[1].cells[2].text = purpose
        buf = BytesIO()
        doc.save(buf)
        revised = self.post("pleading-revise", **version, replacement="list", editor_sha256=digest,
                            blob=base64.b64encode(buf.getvalue()).decode())
        self.assertEqual(revised["evidence"][0]["purpose"], purpose)
        self.assertEqual(self.editor_copy("list", case_id=1, version_id=revised["id"])[0], buf.getvalue())
        self.assertEqual(self.editor_copy("list", **version)[0], source)

    def test_editor_rejects_conflict_invalid_kind_and_combined_revision(self):
        job = self.start(["defence"])
        self.read(job)
        info = self.finish(job, documents=[dict(kind="defence", text="查验付款时间。")])
        version = dict(case_id=1, version_id=info["id"])
        _, digest = self.editor_copy("defence", **version)
        request = dict(version, replacement="defence", editor_sha256=digest,
                       blob=base64.b64encode(sample("新的文字")).decode())
        for extra, code in (({"replacement": "folder"}, 422), ({"editor_sha256": 1}, 409),
                            ({"editor_sha256": ""}, 409), ({"accept": []}, 409),
                            ({"blob": "not a docx"}, 422), ({"blob": "YWJj"}, 422)):
            with self.subTest(fields=list(extra)):
                self.post("pleading-revise", status=code, **dict(request, **extra))
        for action in ("order", "accept"):
            with self.subTest(action=action):
                self.post("pleading-revise", status=409, **version, editor_sha256=digest, **{action: []})
        legacy = base64.b64encode(bytes.fromhex("d0cf11e0a1b11ae1")).decode()
        with patch("backend.task_legacy_doc.convert_doc", return_value=sample("不应转换")) as convert:
            self.post("pleading-revise", status=422, **dict(request, blob=legacy))
            convert.assert_not_called()
        path = self.root / info["destination"] / info["documents"]["defence"]["file"]
        manual = sample("律师已经在别处改写。")
        path.write_bytes(manual)
        self.post("pleading-revise", status=409, **request)
        self.assertEqual(path.read_bytes(), manual)
        actual, fresh = self.editor_copy("defence", **version)
        self.assertEqual(actual, manual)
        self.assertNotEqual(fresh, digest)
        self.assertEqual(len(self.post("pleading-history", case_id=1)["items"]), 1)

    def test_editor_requires_local_task_headers_and_uses_only_registered_documents(self):
        job = self.start(["defence", "folder"])
        self.read(job)
        self.material(job, "workspace", file_id=1)
        info = self.finish(job, documents=[dict(kind="defence", text="请核对付款时间。")],
                           evidence=[dict(name="收据", source="C1", pages="1", purpose="收款事实")])
        version = dict(case_id=1, version_id=info["id"])
        _, digest = self.editor_copy("defence", **version)
        for headers in ({"Origin": self.app.origin}, dict(self.headers, Origin="https://example.invalid")):
            for path, action in (("pleading-editor", dict(kind="defence")),
                                 ("pleading-revise", dict(replacement="defence", editor_sha256=digest,
                                                          blob=base64.b64encode(sample()).decode()))):
                response = self.client.post(handoff.BASE + "/" + path, headers=headers, json=dict(version, **action))
                self.assertEqual(response.status_code, 403)
        for kind in (None, ["defence"], "folder", "../other.docx", info["evidence"][0]["file"]):
            self.post("pleading-editor", **version, kind=kind, status=404)
        self.post("pleading-editor", kind="defence", case_id=2, version_id=info["id"], status=404)
        self.assertEqual(len(self.post("pleading-history", case_id=1)["items"]), 1)

    def test_editor_temporary_draft_requires_task_and_cannot_revise_until_saved(self):
        job = self.start(["defence"], autosave=False)
        self.read(job)
        info = self.finish(job, documents=[dict(kind="defence", text="未存入案件的临时答辩。")])
        version = dict(case_id=1, version_id=info["id"])
        self.assertFalse(info["saved"])
        self.post("pleading-editor", kind="defence", **version, status=404)
        self.post("pleading-editor", kind="defence", id=job, **dict(version, case_id=2), status=409)
        source, digest = self.editor_copy("defence", id=job, **version)
        self.assertIn("临时答辩", "".join(p.text for p in Document(BytesIO(source)).paragraphs))
        request = dict(version, id=job, replacement="defence", editor_sha256=digest,
                       blob=base64.b64encode(sample("试改")).decode())
        self.post("pleading-revise", status=422, **request)
        self.assertEqual(self.post("pleading-history", case_id=1)["items"], [])
        self.assertEqual(self.editor_copy("defence", id=job, **version)[0], source)
        saved = self.post("pleading-save", id=job, **version)
        self.assertTrue(saved["saved"])
        self.assertEqual(self.editor_copy("defence", **version)[0], source)
        self.assertTrue(self.post("pleading-revise", **request)["saved"])

    def test_editor_revocation_expires_temporary_task_without_hiding_saved_case_copy(self):
        saved_job = self.start(["defence"])
        self.read(saved_job)
        saved = self.finish(saved_job, documents=[dict(kind="defence", text="存案稿。")])
        source, _ = self.editor_copy("defence", case_id=1, version_id=saved["id"])
        job = self.start(["defence"], autosave=False)
        self.read(job)
        draft = self.finish(job, documents=[dict(kind="defence", text="临时稿。")])
        temporary = dict(id=job, case_id=1, version_id=draft["id"])
        _, digest = self.editor_copy("defence", **temporary)
        self.app.enable(case_materials=False)
        self.post("pleading-editor", kind="defence", status=404, **temporary)
        self.post("pleading-revise", status=404, replacement="defence", editor_sha256=digest,
                  blob=base64.b64encode(sample()).decode(), **temporary)
        self.assertEqual(self.editor_copy("defence", case_id=1, version_id=saved["id"])[0], source)

    def test_editor_refuses_changed_during_read_damaged_and_oversized_drafts(self):
        job = self.start(["defence"])
        self.read(job)
        info = self.finish(job, documents=[dict(kind="defence", text="待核对稿。")])
        request = dict(case_id=1, version_id=info["id"], kind="defence")
        path = self.root / info["destination"] / info["documents"]["defence"]["file"]
        with patch("backend.pleading_delivery.word.digest", return_value="0" * 64):
            self.post("pleading-editor", status=409, **request)
        path.write_bytes(b"invalid")
        self.post("pleading-editor", status=422, **request)
        with path.open("wb") as stream:
            stream.truncate(16 * 1024 ** 2 + 1)
        self.post("pleading-editor", status=413, **request)

    def test_retained_plan_and_question_survive_temporary_task_expiry(self):
        self.headers["X-Stella-Retention"] = "always"
        expected = {}
        for field, message in (("plan", "先核对交货时间，再核算欠款。"), ("question", "请明确本次代表哪一方？")):
            job = self.start(["defence"], mode="plan" if field == "plan" else "draft")
            self.read(job)
            self.finish(job, **{field: message})
            key = self.post("details", id=job)["saved_id"]
            expected[key] = {"plan": message, "question": field == "question"}
        clock = handoff.workbuddy_tasks.time
        with patch.object(handoff.workbuddy_tasks, "time", wraps=clock) as fake:
            fake.monotonic.return_value = clock.monotonic() + 10000
            rows = self.post("history", case_id=1, kind="custom", task_title="起草文书", omit_active=True)["items"]
        self.assertEqual({row["id"] for row in rows}, set(expected))
        self.assertFalse(self.post("history", has_draft=True)["items"])
        for row in rows:
            self.assertIsNone(row["expires"])
            self.assertIs(row["has_draft"], False)
            self.assertIs(row["can_followup"], True)
            saved = self.post("saved", id=row["id"])
            self.assertTrue(saved["drafting"])
            self.assertEqual(saved["draft_result"], expected[row["id"]])
            self.assertNotIn("draft_version", saved)
        self.assertFalse(self.post("pleading-history", case_id=1)["items"])

    def test_retained_pleading_links_to_case_version_only_when_requested(self):
        for keep in ("", "always"):
            self.headers["X-Stella-Retention"] = keep
            job = self.start(["response"])
            self.read(job)
            info = self.finish(job, documents=[dict(kind="response", text="仅在案件初稿中保留的正文。")])
            self.assertTrue(info["saved"])
            rows = self.post("history", case_id=1)["items"]
            if not keep:
                self.assertFalse(rows)
                self.assertNotIn("saved_id", self.post("details", id=job))
                continue
            row, = rows
            saved = self.post("saved", id=row["id"])
            self.assertTrue(saved["drafting"])
            self.assertEqual(saved["draft_version"], {"case_id": 1, "version_id": info["id"]})
            self.assertEqual(self.post("pleading-load", **saved["draft_version"])["destination"], info["destination"])
            self.assertNotIn("draft_result", saved)
            self.assertNotIn(info["destination"], str(saved))
            self.assertNotIn("仅在案件初稿中保留的正文", str(saved))

    def test_retained_temporary_pleading_updates_same_record_on_case_save(self):
        self.headers["X-Stella-Retention"] = "always"
        job = self.start(["defence"], autosave=False)
        workspace = self.read(job)["pleadings"]["output_dir"]
        body = "本段只属于尚未存案的文书。"
        note = "临时文书内部复核事项"
        info = self.finish(job, documents=[dict(kind="defence", text=body)], review=[note])
        self.assertFalse(info["saved"])
        key = self.post("details", id=job)["saved_id"]
        before = self.post("saved", id=key)
        self.assertTrue(before["drafting"])
        self.assertTrue(before["draft_temporary"])
        live, = self.client.get(handoff.BASE, headers={**self.headers, "X-Stella-History": "1"}).json()["items"]
        self.assertIs(live["has_draft"], True)
        self.assertNotIn("draft_result", live)
        self.assertFalse(self.post("history", has_draft=True)["items"])
        self.assertNotIn("draft_result", before)
        self.assertNotIn("draft_version", before)
        database = self.app.pairing.with_name("results.sqlite3").read_bytes()
        for private in (workspace, body, note, job, info["id"]):
            self.assertNotIn(private.encode(), database)
        version = dict(case_id=1, version_id=info["id"])
        follow = self.post("continue", source_id=job, text="核对已交答辩")["id"]
        self.read(follow)
        self.submit(follow, result="答辩内容已核对")
        row, = self.client.get(handoff.BASE, headers={**self.headers, "X-Stella-History": "1"}).json()["items"]
        self.assertEqual((row["id"], row["draft_source_id"], row["has_draft"]), (follow, job, True))
        follow_detail = self.post("details", id=follow)
        self.assertEqual(follow_detail.get("draft_source_id"), job)
        self.assertNotIn("draft_result",follow_detail)
        self.assertNotIn(job, str(self.post("saved",id=key)))
        self.assertNotIn("local_drafts", row)
        self.assertTrue(self.post("pleading-save", id=job, **version)["saved"])
        row, = self.post("history", has_draft=True)["items"]
        self.assertEqual(row["id"], key)
        self.assertIs(row["has_draft"], True)
        self.assertNotIn("draft_version", row)
        after = self.post("saved", id=key)
        self.assertEqual(after["draft_version"], version)
        self.assertEqual(after["chat"][-1]["text"], "答辩内容已核对")
        self.assertEqual(self.post("details", id=follow)["draft_version"], version)
        self.assertFalse(after.get("draft_temporary"))
        self.assertNotEqual(after["revision"], before["revision"])
        self.assertNotIn(note, str(after))

    def test_temporary_followup_keeps_manually_saved_draft_but_never_the_draft_grant(self):
        self.headers.update({"X-Stella-Retention":"temporary", "X-Stella-History":"1"})
        job = self.start(["defence"], autosave=False)
        self.read(job)
        doc = self.finish(job, documents=[dict(kind="defence", text="本次临时文稿。")])
        follow = self.post("continue", source_id=job, text="补充说明")["id"]
        self.read(follow)
        self.submit(follow, result="补充意见")
        _, digest = self.editor_copy("defence", id=job, case_id=1, version_id=doc["id"])
        saved = self.post("pleading-revise", id=job, case_id=1, version_id=doc["id"], local=True,
                          replacement="defence", editor_sha256=digest, blob=base64.b64encode(sample("仅手改稿")).decode())
        self.assertEqual(self.post("details", id=job)["local_drafts"], {"defence": saved["id"]})
        for text in ("再次说明", "最后一问"):
            follow = self.post("continue", source_id=follow, text=text)["id"]
            self.assertNotIn("仅手改稿", str(self.read(follow)))
            self.submit(follow, result="回复")
            self.assertEqual(self.post("details",id=follow)["draft_version"], {"case_id":0, "version_id":saved["id"]})
        row, = self.client.get(handoff.BASE, headers=self.headers).json()["items"]
        self.assertEqual(row["draft_source_id"], job)
        self.assertNotIn("local_drafts", row)
        self.assertNotIn(saved["id"], str(row))
        self.assertFalse(self.post("history")["items"])
        self.app.enable(case_materials=False)
        row, = self.client.get(handoff.BASE, headers=self.headers).json()["items"]
        self.assertTrue(row["has_draft"])
        self.assertNotIn("draft_source_id", row)
        self.assertNotIn("draft_source_id",self.post("details",id=follow))
        self.post("details", id=job, status=404)

    def test_draft_reorder_supplement_and_accept(self):
        key = self.start(["defence","challenge","list","folder"], priority=[self.pdf.name])
        task = self.read(key)
        self.assertEqual(task["pleadings"]["priority"],["C1"])
        workspace = Path(task["pleadings"]["output_dir"])
        (workspace / "答辩.docx").write_bytes(sample("对方证据1与[[E1]]不符。尚欠50元。"))
        response = dict(documents=[dict(kind="defence",file="答辩.docx"),dict(kind="challenge",text="详见[[E2]]。")],
            evidence=[dict(name="合同",source="C1",pages="1-2",purpose="明确当事人及付款义务"),
                      dict(name="收据",source="C1",pages="3",purpose="已经付款")])
        self.submit(key,result=json.dumps(response),status=403)
        self.material(key,"workspace",file_id=1)
        result = self.finish(key,**response)
        self.assertTrue(result["saved"],result.get("save_error"))
        dest = self.root/result["destination"]
        with fitz.open(dest/"证据合集/01 合同.pdf") as pdf:
            self.assertEqual(len(pdf),2)
        path = dest/"民事答辩状.docx"
        manual = Document(path)
        manual.add_paragraph("人工补写。")
        manual.save(path)
        revised = self.post("pleading-revise",case_id=1,version_id=result["id"],order=["E2","E1"])
        self.assertEqual(revised["version"],2)
        folder = self.root/revised["destination"]
        self.assertTrue((folder/"证据合集/01 收据.pdf").exists())
        self.assertEqual(Document(folder/"我方证据清单.docx").tables[0].rows[1].cells[1].text,"收据")
        self.assertIn("对方证据1与我方证据2不符。",Document(folder/path.name).paragraphs[1].text)
        self.assertIn("我方证据1",Document(path).paragraphs[1].text)
        self.assertEqual(Document(folder/path.name).paragraphs[-1].text,"人工补写。")
        amend = self.start(["defence","list","folder"],mode="amend",base=revised["id"])
        self.assertIn("人工补写",self.read(amend)["pleadings"]["previous"]["existing"]["defence"])
        self.material(amend,"workspace",file_id=1)
        changed = self.finish(amend,evidence=[dict(id="E3",name="付款凭证",purpose="核减金额",source="C1")],
            changes=[dict(kind="defence",old="我方证据2不符。尚欠50元",new="我方证据2不符。尚欠30元",reason="收到新凭证")])
        self.assertEqual(len(changed["evidence"]),3)
        self.assertIn("尚欠50元",Document(self.root/changed["destination"]/path.name).paragraphs[1].text)
        final = self.post("pleading-revise",case_id=1,version_id=changed["id"],accept=[0])
        duplicate = self.post("pleading-revise",case_id=1,version_id=changed["id"],accept=[0])
        self.assertEqual(duplicate["id"],final["id"])
        self.assertIn("尚欠30元",Document(self.root/final["destination"]/path.name).paragraphs[1].text)
        self.assertEqual(len(self.post("pleading-history",case_id=1)["items"]),4)
        self.post("pleading-load",case_id=2,version_id=final["id"],status=404)

    @unittest.skipUnless(shutil.which("textutil"), "macOS Word fixture")
    def test_doc_sample_preset_duplicate_review_and_revision(self):
        from backend import task_legacy_doc
        def as_doc(content):
            return subprocess.check_output(["textutil", "-convert", "doc", "-format", "txt", "-stdin", "-stdout"],
                                           input=content.encode("utf-8"))
        raw = as_doc("民事起诉状\n原告：甲示例公司\n诉讼请求\n请求判令支付价款。\n事实和理由\n合同签订后仍未履行义务。")
        self.assertTrue(task_legacy_doc.is_doc(raw))
        with patch.object(task_legacy_doc, "_office", return_value=None):
            self.assertIn("甲示例公司", "".join(p.text for p in Document(BytesIO(task_legacy_doc.convert_doc(raw))).paragraphs))
        ref = dict(kind="complaint", samples=[dict(sample=0), dict(sample=1)], remember=True)
        job = self.start([ref], [("旧诉状.DOC", raw), ("重选.doc", raw)], mode="plan")
        rule, = self.read(job)["pleadings"]["items"]
        self.assertEqual(len(rule["samples"]), 1)
        self.assertIn("layout",rule)
        self.assertIn("甲示例公司", "".join(p.text for p in Document(rule["sample_copy"]).paragraphs))
        self.finish(job,plan="按本案情况准备。")
        preset = self.post("pleading-skills")["presets"]["complaint"]
        self.assertEqual(preset["names"], ["旧诉状.DOC"])
        item = dict(kind="complaint",preset=preset["stamp"],reference="layout")
        self.pdf = self.root / "同一原件.doc"
        self.pdf.write_bytes(raw)
        job = self.start([item,"list"])
        rule = self.read(job)["pleadings"]["items"][0]
        self.assertNotIn("sample_copy",rule)
        self.assertNotIn("甲示例公司",str(rule))
        self.material(job,"workspace",file_id=1)
        docs = [dict(kind="complaint",text="本次诉请依据本案合同。")]
        for conflict in (dict(documents=docs,evidence=[dict(source="C1",name="证据",purpose="证明签收")]),
                         dict(documents=[dict(docs[0],sources=["C1 本案合同"])])):
            self.submit(job,status=422,result=json.dumps(conflict))
        self.post("cancel",id=job)
        job = self.start([item])
        self.read(job)
        info = self.finish(job,documents=docs)
        dest = self.root / info["destination"] / "民事起诉状.docx"
        before = dest.read_bytes()
        revised = self.post("pleading-revise",case_id=1,version_id=info["id"],replacement="complaint",
                            blob=base64.b64encode(as_doc("民事起诉状\n另行修订的新稿。")).decode())
        self.assertEqual(dest.read_bytes(),before)
        updated=Document(self.root / revised["destination"] / dest.name)
        self.assertIn("另行修订的新稿。","".join(p.text for p in updated.paragraphs))

    def test_raw_template_plan_and_layout_only(self):
        blob = sample("机密旧案")
        item = dict(kind="defence",sample=0,remember=True)
        job = self.start([item],[("旧稿.docx",blob)],mode="plan")
        rule, = self.read(job)["pleadings"]["items"]
        self.assertEqual(Path(rule["sample_copy"]).read_bytes(),blob)
        self.assertEqual(self.finish(job,plan="争点和证据")["plan"],"争点和证据")
        self.assertFalse(Path(rule["sample_copy"]).exists())
        self.assertEqual(self.post("pleading-history",case_id=1)["items"],[])
        preset = self.post("pleading-skills")["presets"]["defence"]
        # A pre-collection installation only stored a single name and stamp.
        legacy=next((self.app.runtime/"data"/"pleading-presets").glob("*/defence.json"))
        legacy.write_text(json.dumps({k:preset[k] for k in ("skill","reference","stamp","name")}),encoding="utf-8")
        self.assertEqual(self.post("pleading-skills")["presets"]["defence"]["names"],["旧稿.docx"])
        job = self.start([dict(kind="defence",preset=preset["stamp"],reference="layout")], autosave=False)
        rule, = self.read(job)["pleadings"]["items"]
        self.assertIn("layout",rule)
        self.assertNotIn("机密旧案",json.dumps(rule,ensure_ascii=False))
        self.assertNotIn("sample_copy",rule)
        info = self.finish(job,documents=[dict(kind="defence",text="本案意见。")])
        self.assertFalse(info["saved"])
        args = dict(case_id=1,id=job,version_id=info["id"])
        r = self.client.post(handoff.BASE+"/pleading-download",headers=self.headers,json=args)
        self.assertTrue(r.content.startswith(b"PK"))
        self.assertTrue(self.post("pleading-save",**args)["saved"])
        refs = [dict(preset=preset["stamp"],index=0),dict(sample=0)]
        job=self.start([dict(kind="defence",samples=refs,remember=True)],
                       [("新定稿.docx",sample("另一纠纷"))],mode="plan")
        items=self.read(job)["pleadings"]["items"][0]["samples"]
        self.assertEqual(Path(items[0]["sample_copy"]).read_bytes(),blob)
        self.finish(job,plan="根据本案材料准备答辩。")
        updated=self.post("pleading-skills")["presets"]["defence"]
        self.assertEqual(updated["names"],["旧稿.docx","新定稿.docx"])

    def test_internal_material_cannot_enter_output(self):
        job = self.start(["list","folder"],internal=[self.pdf.name])
        self.read(job)
        self.material(job,"workspace",file_id=1)
        result = self.finish(job,evidence=[dict(name="内部意见",purpose="分析",source="C1")])
        self.assertFalse(result["saved"])
        self.assertFalse(result["evidence"])
        self.assertIn("内部分析",result["review"][0])

    def test_independent_multi_sample_preset_layout_and_isolation(self):
        def old(label,cm):
            doc=Document()
            doc.add_heading("仲裁申请书",0)
            doc.add_paragraph(label+"。申请人：旧案公司。")
            doc.sections[0].left_margin=Cm(cm)
            fp=BytesIO()
            doc.save(fp)
            return fp.getvalue()
        blobs=[old("海上运输合同纠纷",4),old("建设工程合同纠纷",2),old("劳动合同纠纷",2)]
        templates=[("旧案定稿.docx",b) for b in blobs]
        drafts=[dict(kind="defence",samples=[dict(sample=i) for i in (0,1,2,0)],remember=True),
                dict(kind="challenge",reference="writing",samples=[dict(sample=2)])]
        job=self.start(drafts,templates,mode="plan")
        task=self.read(job)
        first,second=task["pleadings"]["items"]
        self.assertEqual(first["layout_policy"],"common")
        self.assertIn(first["layout_basis"],["S2","S3"])
        self.assertNotIn("layout_basis",second)
        self.assertEqual(second["samples"],[first["samples"][2]])
        self.assertEqual([Path(s["sample_copy"]).read_bytes() for s in first["samples"]],blobs)
        self.assertNotIn("旧案定稿",json.dumps(task,ensure_ascii=False))
        self.assertNotIn("旧案公司",json.dumps(task,ensure_ascii=False))
        self.assertEqual(first["title"],"民事答辩状")
        self.assertIn("法律关系",task["instruction"])
        self.assertIn("独立依据",task["instruction"])
        self.finish(job,plan="只就本案履行和交货提出意见。")
        preset=self.post("pleading-skills")["presets"]["defence"]
        self.assertEqual(len(preset["names"]),3)
        refs=[dict(preset=preset["stamp"],index=i) for i in (2,0)]
        item=dict(kind="defence",reference="layout",samples=refs+[dict(sample=0)],layout_index=1,remember=True)
        job=self.start([item],[templates[1]])
        rule,=self.read(job)["pleadings"]["items"]
        self.assertEqual(rule["layout_basis"],"S2")
        self.assertNotIn("sample_copy",json.dumps(rule))
        self.assertNotIn("旧案公司",json.dumps(rule,ensure_ascii=False))
        self.assertAlmostEqual(rule["layout"]["margins_cm"][2],4,places=2)
        info=self.finish(job,documents=[dict(kind="defence",text="买卖双方已核实交付记录。")])
        path=self.root/info["destination"]/"民事答辩状.docx"
        self.assertAlmostEqual(Document(path).sections[0].left_margin.cm,4,places=2)
        self.start([item],[templates[1]],status=409)
        new=self.post("pleading-skills")["presets"]["defence"]
        self.assertEqual(new["layout_index"],1)
        job=self.start([dict(kind="defence",samples=[dict(preset=new["stamp"],index=i) for i in range(3)])],mode="plan")
        group=self.read(job)["pleadings"]["items"][0]["samples"]
        self.assertEqual([Path(ref["sample_copy"]).read_bytes() for ref in group],[blobs[2],blobs[0],blobs[1]])
        self.finish(job,plan="按本案合同核实证据。")

    def test_common_layout_by_feature_and_explicit_override(self):
        def example(margin,points,spacing):
            doc=Document()
            doc.add_heading("民事答辩状",0)
            body=doc.add_paragraph("特定旧稿的租赁关系和租金请求不能写入本次货物交付的争议。")
            body.runs[0].font.size=Pt(points)
            body.paragraph_format.line_spacing=Pt(spacing)
            doc.sections[0].left_margin=Cm(margin)
            fp=BytesIO()
            doc.save(fp)
            return ("另一份定稿.docx",fp.getvalue())
        # Each feature independently agrees in two of three. No single file has all three.
        templates=[example(4,12,21),example(4,15,22),example(2,15,21)]
        refs=[dict(sample=i) for i in range(3)]
        job=self.start([dict(kind="defence",samples=refs,reference="layout"),
                        dict(kind="brief",samples=refs),
                        dict(kind="challenge",samples=refs,reference="layout",layout_index=0)],templates)
        first,second,third=self.read(job)["pleadings"]["items"]
        self.assertNotIn("sample_copy",json.dumps(first))
        self.assertNotIn("特定旧稿",json.dumps(first,ensure_ascii=False))
        self.assertEqual(second["common_layout"]["body"]["sz"],30)
        self.assertEqual(second["common_layout"]["body"]["line"],420)
        self.assertEqual(third["layout"]["body_size"],12)
        result=self.finish(job,documents=[dict(kind="defence",text="本案就交货凭证进行答辩。"),
                                          dict(kind="brief",text="本案代理意见。",style_samples=["S1","S2","S3"]),
                                          dict(kind="challenge",text="本案质证意见。")])
        doc=Document(self.root/result["destination"]/"民事答辩状.docx")
        self.assertAlmostEqual(doc.sections[0].left_margin.cm,4,places=2)
        self.assertEqual(doc.paragraphs[1].runs[0].font.size.pt,15)
        self.assertEqual(doc.paragraphs[1].paragraph_format.line_spacing.pt,21)
        self.assertNotIn("未确认读过","".join(result["review"]))

    def test_other_case_not_a_source_and_check_all_example_bodies(self):
        original="（2099）示范民初120号"
        copy=sample(original+"。原告：远岛公司。转让价款179万元。依据《示例条例》第三条。")
        item=dict(kind="appeal",samples=[dict(sample=0),dict(sample=1)])
        job=self.start([item,"response","folder"],[("前案.docx",sample("第一份")),("乙案.docx",copy)])
        task=self.read(job)
        path=Path(task["pleadings"]["output_dir"])/"成稿.docx"
        doc=Document(BytesIO(copy))
        doc.core_properties.title="另一文件名"
        doc.save(path)
        result=dict(documents=[dict(kind="response",file="成稿.docx"),dict(kind="appeal",text="本案上诉理由。")])
        self.submit(job,status=422,result=json.dumps(result))
        new=Document()
        new.sections[0].header.paragraphs[0].text=original
        new.add_paragraph("原告：远岛公司。租金179万元。根据《示例条例》第三条应予核减。")
        new.save(path)
        result["documents"][0]["sources"]=["S2 第1页"]
        self.submit(job,status=422,result=json.dumps(result))
        result["documents"][0]["sources"]=["C1 第1页的 S1 型设备"]
        result["documents"][1]["style_samples"]=["S1"]
        result["evidence"]=[dict(name="旧稿",source="S2",purpose="不能引用旧稿")]
        self.submit(job,status=422,result=json.dumps(result))
        self.material(job,"workspace",file_id=1)
        result["evidence"]=[dict(name="合同",source="C1",purpose="交货日期")]
        info=self.finish(job,**result)
        notes="".join(info["review"])
        self.assertIn("未确认读过第2 份",notes)
        for value in ("二审答辩状页眉","案号","当事人","金额","具体法条"):
            self.assertIn(value,notes)
        self.assertNotIn("远岛公司",notes)
        self.assertEqual(len(info["evidence"]),1)

    def test_invalid_example_indices_and_colliding_attachment(self):
        templates=[("旧稿.docx",sample())]
        for refs in ([dict(sample=True)], [dict(sample=2)], [dict(preset="bad",index=0,sample=0)], "bad"):
            self.start([dict(kind="brief",samples=refs)],templates,status=422)
        self.start([dict(kind="brief",sample=0,layout_index=1)],templates,status=422)
        raw=templates[0][1]
        opts=dict(pleadings=dict(items=[dict(kind="brief",sample=0)]))
        result=self.client.post(handoff.BASE,headers=self.headers,
            data=dict(kind="custom",text="本案意见",options=json.dumps(opts)),
            files=[("file",("附件.docx",raw)),("sample",("旧稿.docx",raw))])
        self.assertEqual(result.status_code,422)
        self.assertIn("同时出现",result.json()["detail"])

    def test_history_after_grant_expiry_and_evidence_substitution(self):
        job=self.start(["response","list","folder"])
        self.read(job)
        self.material(job,"workspace",file_id=1)
        info=self.finish(job,documents=[dict(kind="response",text="详见[[E1]]。",
                         sources=["C1 第1页 货款金额","C2 未能核对"])],
                         evidence=[dict(name="回单",source="C1",pages="1",purpose="证明已付金额")])
        pending=self.start(["challenge"])
        self.read(pending)
        clock=handoff.workbuddy_tasks.time
        with patch.object(handoff.workbuddy_tasks,"time",wraps=clock) as fake:
            fake.monotonic.return_value=clock.monotonic()+10000
            self.read(job,status=404)
            self.read(pending,status=404)
        args=dict(version_id=info["id"],case_id=1)
        self.assertEqual(len(self.post("pleading-history",case_id=1)["items"]),1)
        saved=self.post("pleading-load",**args)
        self.assertIn("材料.pdf",saved["documents"]["response"]["sources"][0])
        self.assertIn("C2",str(saved["review"]))
        relative=saved["evidence"][0]["file"]
        (self.root/saved["destination"]/relative).write_bytes(b"wrong pages")
        for item in (relative,None):
            error=self.post("pleading-download",file=item,status=409,**args)
            self.assertIn("回单",error["detail"])

    def test_all_35_output_combinations(self):
        for main in ("complaint","arbitration","defence","arb_defence","response"):
            for size in range(1,4):
                for kinds in itertools.combinations([main,"list","folder"],size):
                    with self.subTest(kinds=kinds):
                        key=self.start(kinds,autosave=False)
                        self.read(key)
                        docs=[dict(kind=main,text="测试起草正文。")] if main in kinds else []
                        items=[]
                        if "list" in kinds or "folder" in kinds:
                            self.material(key,"workspace",file_id=1)
                            items=[dict(name="合同",source="C1",purpose="约定交货日期")]
                        data=self.finish(key,documents=docs,evidence=items)
                        self.assertFalse(data["missing"])
                        self.assertEqual(set(data["documents"]),set(kinds)-{"folder"})
                        self.assertEqual(data["folder"],"folder" in kinds)
                        if items:
                            self.assertEqual("file" in data["evidence"][0],"folder" in kinds)

    def test_large_local_bundle_and_exclusions(self):
        originals=self.root/"原始卷"
        originals.mkdir()
        (originals/"内部").mkdir()
        (originals/"内部"/"不得提供.txt").write_text("内部要求")
        (originals/"内部意见.txt").write_text("不外传")
        for i in range(145):
            (originals/("%03d.eml"%i)).write_bytes(b"message" if i<112 else b"x"*(2*1024**2))
        scope=self.approve(dict(self.post("case-scope", case_id=1),paths=["原始卷/"],pleadings=True,
                                exclude=["原始卷/内部/","原始卷/内部意见.txt"]))
        opts=dict(items=[dict(kind="folder")],priority=["原始卷/144.eml"],binding=self.ctx["binding"],
                  output=self.ctx["output"],autosave=True)
        key=handoff.HandoffTests.prepare(self,"custom",text="组卷",case_id=1,case_scope=json.dumps(scope),
                                         options=json.dumps(dict(pleadings=opts)))
        data=self.read(key)
        self.assertEqual(data["case_materials"]["total"],145)
        self.assertEqual(data["pleadings"]["priority"],["C145"])
        self.assertEqual(self.post("details",id=key)["case_opened"],0)
        tail=self.material(key,"list",offset=80)
        self.assertEqual(tail["items"][-1]["filename"],"原始卷/144.eml")
        rows=[]
        for n in range(145,112,-1):
            self.material(key,"workspace",file_id=n)
            rows.append(dict(source="C"+str(n),name="往来邮件"+str(n),purpose="证明交付通知的时间"))
        result=self.finish(key,evidence=rows)
        self.assertTrue(result["saved"])
        files=list((self.root/result["destination"]/"证据合集").iterdir())
        self.assertEqual(len(files),33)
        self.assertGreater(sum(p.stat().st_size for p in files),64*1024**2)

    def test_retry_save_only_and_missing_draft(self):
        job=self.start(["response"])
        self.read(job)
        with patch("backend.pleading_delivery.shutil.copyfile",side_effect=OSError("full")):
            data=self.finish(job,documents=[dict(kind="response",text="答辩意见")])
        self.assertFalse(data["saved"])
        self.assertIn("save_error",data)
        args=dict(case_id=1,id=job,version_id=data["id"])
        self.assertTrue(self.post("pleading-save",**args)["saved"])
        self.assertTrue(self.post("pleading-save",**args)["saved"])
        self.assertEqual(len(self.post("pleading-history",case_id=1)["items"]),1)
        job=self.start(["appeal","response"])
        self.read(job)
        incomplete=self.finish(job,documents=[dict(kind="response",text="仅二审答辩意见。")])
        self.assertEqual(incomplete["missing"],["民事上诉状"])
        self.assertFalse(incomplete["saved"])

    def test_autosave_exception_keeps_checked_draft(self):
        job = self.start(["defence"])
        self.read(job)
        with self.assertLogs("backend.pleading_actions", level="ERROR") as logs, \
                patch("backend.pleading_delivery.Delivery.publish", side_effect=AttributeError("敏感路径")):
            info = self.finish(job, documents=[dict(kind="defence", text="已核对的答辩意见。")])
        self.assertFalse(info["saved"])
        self.assertIn("重试保存", info["save_error"])
        self.assertIn("AttributeError", str(logs.output))
        self.assertNotIn("敏感路径", str(logs.output) + str(info))
        self.assertFalse(self.post("pleading-history", case_id=1)["items"])
        args = dict(id=job, case_id=1, version_id=info["id"])
        name = info["documents"]["defence"]["file"]
        download = self.client.post(handoff.BASE + "/pleading-download", headers=self.headers,
                                    json=dict(args, file=name))
        self.assertEqual(download.status_code, 200)
        saved = self.post("pleading-save", **args)
        self.assertTrue(saved["saved"])
        self.assertNotIn("save_error", saved)
        self.assertEqual(download.content, (self.root / saved["destination"] / name).read_bytes())

    def test_refuse_template_as_result_and_arbitrary_files(self):
        job=self.start([dict(kind="complaint",sample=0)],[("旧案.docx",sample())])
        data=self.read(job)["pleadings"]
        root=Path(data["output_dir"])
        old=Path(data["items"][0]["sample_copy"])
        (root/"重复.docx").write_bytes(old.read_bytes())
        for filename in ("../外部.docx",old.name,"重复.docx"):
            self.submit(job,status=422,result=json.dumps(dict(documents=[dict(kind="complaint",file=filename)])))
        self.finish(job,documents=[dict(kind="complaint",text="按新案办理。")])

    def test_renamed_old_case_cannot_become_evidence(self):
        blob=sample("另一案件的当事人")
        self.pdf=self.root/"证据原件.docx"
        self.pdf.write_bytes(blob)
        for extra in ([],["folder"]):
            job=self.start([dict(kind="complaint",sample=0),"list"]+extra,[("旧稿.docx",blob)])
            self.read(job)
            self.material(job,"workspace",file_id=1)
            self.submit(job,status=422,result=json.dumps(dict(
                documents=[dict(kind="complaint",text="本案请求。")],
                evidence=[dict(name="通知书",source="C1",purpose="证明已送达")])))
        job=self.start([dict(kind="brief",samples=[dict(sample=0),dict(sample=1)])],
                       [("其他案件.docx",sample()),("前案定稿.docx",blob)])
        self.read(job)
        self.material(job,"workspace",file_id=1)
        self.submit(job,status=422,result=json.dumps(dict(
            documents=[dict(kind="brief",text="主张合同已届期。",sources=["C1 第3页"])])))
        self.assertEqual(self.post("pleading-history",case_id=1)["items"],[])

    def test_both_appeals_remittance_and_separate_decisions(self):
        with fitz.open() as pdf:
            for name in ("合同","签收单","结算单","20万元回单"):
                pdf.new_page().insert_text((60,80),name,fontname="china-s")
            pdf.save(self.root/"二审.pdf")
        self.pdf=self.root/"二审.pdf"
        roles=dict(identity="甲公司 · 上诉人及被上诉人",stage="二审")
        task=self.start(["appeal","response","list","folder"],**roles)
        self.read(task)
        self.material(task,"workspace",file_id=1)
        docs={"appeal":"民事上诉状","response":"二审答辩状"}
        base=self.finish(task,documents=[dict(kind=k,text="结算单见[[E3]]。原判称「证据3」。对方证据3。尚欠50万元。")
                                       for k in docs],
                         evidence=[dict(source="C1",pages=str(i),name=name,purpose="核对"+name)
                                   for i,name in enumerate(("合同","签收单","结算单"),1)])
        amend=self.start(["appeal","response","list","folder"],mode="amend",base=base["id"],**roles)
        self.read(amend)
        self.material(amend,"workspace",file_id=1)
        next_version=self.finish(amend,evidence=[dict(id="E4",name="回单",purpose="核对入账",source="C1",pages="4")],
            changes=[dict(kind=k,old="尚欠50万元",new="尚欠30万元",reason="若回单未入账，50万元减去20万元") for k in docs])
        inserted=self.post("pleading-revise",case_id=1,version_id=next_version["id"],order=["E1","E2","E4","E3"])
        def content(version,kind):
            return "".join(p.text for p in Document(self.root/version["destination"]/(docs[kind]+".docx")).paragraphs)
        folder=self.root/inserted["destination"]
        self.assertIn("回单",Document(folder/"我方二审证据清单.docx").tables[0].rows[3].cells[1].text)
        with fitz.open(folder/"证据合集/03 回单.pdf") as check:
            self.assertIn("20万元回单",check[0].get_text().replace(" ",""))
        for k in docs:
            self.assertIn("我方证据4。原判称「证据3」。对方证据3。尚欠50万元",content(inserted,k))
            self.assertIn("我方证据3。",content(base,k))
        decided=self.post("pleading-revise",case_id=1,version_id=inserted["id"],accept=[0],decline=[1])
        self.assertIn("尚欠30万元",content(decided,"appeal"))
        self.assertIn("尚欠50万元",content(decided,"response"))
        self.assertIn("两份文书",str(decided["review"]))
        restored=self.post("pleading-revise",case_id=1,version_id=decided["id"],order=["E1","E2","E3"])
        self.assertIn("我方证据3。",content(restored,"appeal"))
        self.assertIn("移除回单",str(restored["review"]))

    def test_agent_table_and_deleted_citation(self):
        job=self.start(["defence","list","folder"])
        work=Path(self.read(job)["pleadings"]["output_dir"])
        self.material(job,"workspace",file_id=1)
        doc=Document()
        table=doc.add_table(rows=3,cols=4)
        for row,values in zip(table.rows,[("序号","页数","证据名称","证明目的"),("1","1","收据","给付价款"),("2","2","合同","约定价款")]):
            for c,v in zip(row.cells,values):
                c.text=v
        doc.save(work/"目录.docx")
        result=self.finish(job,documents=[dict(kind="defence",text="见[[E1]]和[[E2]]。对方证据2不完整。"),
            dict(kind="list",file="目录.docx")],evidence=[
            dict(name="收据",pages="3",source="C1",purpose="已付款"),
            dict(name="合同",pages="1-2",source="C1",purpose="证明合同")])
        self.assertEqual(result["evidence"][0]["purpose"],"给付价款")
        other=self.post("pleading-revise",version_id=result["id"],case_id=1,order=["E2"])
        text=Document(self.root/other["destination"]/"民事答辩状.docx").paragraphs[1].text
        self.assertEqual(text,"见我方证据1。对方证据2不完整。")
        self.assertIn("失去依据",str(other["review"]))

    def test_excluded_replaced_and_invalid_scope(self):
        job=self.start(["folder"])
        self.read(job)
        self.material(job,"workspace",file_id=1)
        self.pdf.write_bytes(b"changed")
        self.submit(job,status=409,result=json.dumps(dict(evidence=[dict(name="合同",source="C1",purpose="证明合同")])))
        self.assertEqual(self.post("pleading-history",case_id=1)["items"],[])

    def test_distinct_stella_and_workbuddy_guides_and_templates(self):
        from backend import pleading_tasks
        a = self.root/"a"/"SKILL.md"
        b = self.root/"b"/"SKILL.md"
        for file,text in [(a,"甲标题体例"),(b,"乙标题体例")]:
            file.parent.mkdir()
            file.write_text(text,encoding="utf-8")
        catalog={
            "native":dict(id="native",source="WorkBuddy",name="写作",path=str(a)),
            "stella-test":dict(id="stella-test",source="Stella",name="写作"),
        }
        first,second=sample("甲旧案"),sample("乙旧案")
        with patch.object(pleading_tasks,"catalog",return_value=catalog), \
                patch.object(pleading_tasks.skill_manager,"_find_skill",return_value=(b,dict(name="写作"))):
            visible=self.post("pleading-skills")["skills"]
            self.assertTrue(all("path" not in item for item in visible))
            job=self.start([dict(kind="appeal",skill="native",sample=0,reference="writing"),
                            dict(kind="response",skill="stella-test",sample=1)],
                            [("同名.docx",first),("同名.docx",second)],mode="plan")
        data=self.read(job)["pleadings"]
        self.assertEqual(data["skill_guides"],{"native":"甲标题体例","stella-test":"乙标题体例"})
        self.assertEqual([Path(row["sample_copy"]).read_bytes() for row in data["items"]],[first,second])
        self.finish(job,plan="分别起草上诉状和答辩状")

    def _remounted_draft(self, *, legacy=False):
        from backend import case_folder_native, task_case_scope
        # Supply a verified locator even on hosts without native bookmarks.
        with self.app.get_db() as conn:
            conn.execute("UPDATE case_manager_folder_bindings SET native_locator='volume-a', "
                         "updated_at='2001-01-01 00:00:00' WHERE case_id=1")
        match = patch.object(case_folder_native, "matches", return_value=True)
        match.start()
        self.addCleanup(match.stop)
        job = self.start(["defence"])
        self.read(job)
        info = self.finish(job, documents=[dict(kind="defence", text="请核对合同。")])
        self.assertTrue(info["saved"], info.get("save_error"))
        path, = (self.root / "data/pleading-versions").glob("*/1/" + info["id"] + ".json")
        if legacy:
            record = json.loads(path.read_bytes())
            record.pop("folder_identity", None)
            path.write_text(json.dumps(record), encoding="utf-8")
        stat_version = task_case_scope._stat_version
        def remounted(stat):
            return (stat.st_dev + 3, *stat_version(stat)[1:])
        change = patch.object(task_case_scope, "_stat_version", remounted)
        change.start()
        self.addCleanup(change.stop)
        self.assertNotEqual(task_case_scope.binding(self.app.get_db, 1), self.ctx["binding"])
        return info, path, self.root / info["destination"] / info["documents"]["defence"]["file"]

    def test_legacy_draft_after_remount_loads_latest_and_keeps_originals(self):
        info, record, doc = self._remounted_draft(legacy=True)
        before = record.read_bytes(), doc.read_bytes()
        request = dict(case_id=1, version_id=info["id"])
        self.assertEqual(self.post("pleading-load", latest=True, **request)["id"], info["id"])
        original, digest = self.editor_copy("defence", **request)
        self.assertEqual(original, before[1])
        edited = sample("律师核定的版本。")
        saved = self.post("pleading-revise", replacement="defence", editor_sha256=digest,
                          blob=base64.b64encode(edited).decode(), **request)
        self.assertEqual(self.post("pleading-load", latest=True, **request)["id"], saved["id"])
        self.assertEqual(self.editor_copy("defence", case_id=1, version_id=saved["id"])[0], edited)
        self.assertEqual((record.read_bytes(), doc.read_bytes()), before)

    def test_legacy_remount_requires_original_files_and_no_later_rebind(self):
        from backend.case_automation import bind_case_folder
        from backend import pleading_files
        info, _, doc = self._remounted_draft(legacy=True)
        request = dict(case_id=1, version_id=info["id"])
        original = doc.read_bytes()
        doc.write_bytes(sample("改动过的旧稿。"))
        self.post("pleading-load", status=409, **request)
        doc.write_bytes(original)
        with patch.object(pleading_files, "digest", side_effect=PermissionError):
            self.post("pleading-load", status=409, **request)
        other = self.root / "另一案件"
        shutil.copytree(doc.parent, other / info["destination"])
        digest = pleading_files.digest

        def rebind_during_read(path):
            bind_case_folder(self.app.get_db, 1, str(other), other, other.stat())
            return digest(path)

        with patch.object(pleading_files, "digest", side_effect=rebind_during_read) as checking:
            self.post("pleading-load", status=409, **request)
            checking.assert_called_once_with(doc)
        # The same bytes and relative names copied to a newly bound root are insufficient.
        self.post("pleading-load", status=409, **request)

    def test_legacy_remount_without_native_identity_stays_closed(self):
        info, _, _ = self._remounted_draft(legacy=True)
        with self.app.get_db() as conn:
            conn.execute("UPDATE case_manager_folder_bindings SET native_locator=NULL WHERE case_id=1")
        with patch("backend.case_folder_native.capture", return_value=None):
            self.post("pleading-load", case_id=1, version_id=info["id"], status=409)

    def test_saved_draft_after_remount_keeps_manual_edits_and_rejects_other_binding(self):
        info, record, doc = self._remounted_draft()
        request = dict(case_id=1, version_id=info["id"])
        edited = sample("外部程序手改。")
        doc.write_bytes(edited)
        self.assertEqual(self.editor_copy("defence", **request)[0], edited)
        self.assertNotIn("folder_identity", self.post("pleading-load", **request))
        self.assertNotIn("volume-a", record.read_text(encoding="utf-8"))
        with self.app.get_db() as conn:
            conn.execute("UPDATE case_manager_folder_bindings SET native_locator='volume-b' WHERE case_id=1")
        self.post("pleading-load", status=409, **request)

    def test_saved_draft_uses_only_the_verified_migration_to_the_current_binding(self):
        info, record, doc = self._remounted_draft()
        before = record.read_bytes(), doc.read_bytes()
        request = dict(case_id=1, version_id=info["id"])
        with self.app.get_db() as conn:
            conn.execute("UPDATE case_manager_folder_bindings SET native_locator='volume-b' WHERE case_id=1")
            conn.execute("""INSERT INTO case_manager_folder_migrations
                            SELECT case_id,inode+1,'volume-a',inode,native_locator
                            FROM case_manager_folder_bindings WHERE case_id=1""")
        self.post("pleading-load", status=409, **request)
        with self.app.get_db() as conn:
            conn.execute("UPDATE case_manager_folder_migrations SET previous_inode=current_inode WHERE case_id=1")
        self.assertEqual(self.post("pleading-load", **request)["id"], info["id"])
        self.assertEqual((record.read_bytes(), doc.read_bytes()), before)
        with self.app.get_db() as conn:
            conn.execute("UPDATE case_manager_folder_bindings SET native_locator='volume-c' WHERE case_id=1")
        self.post("pleading-load", status=409, **request)

    def test_output_rename_during_drafting_keeps_sources_and_saves_to_current_folder(self):
        from backend.case_automation import save_case_folder_names
        self.pdf = self.root / "合同.txt"
        self.pdf.write_text("已收款120元。", encoding="utf-8")
        job = self.start(["response"])
        selected = self.read(job)["case_materials"]
        self.material(job, "workspace", file_id=1)
        output = "#" + self.ctx["output"]
        settings = save_case_folder_names(self.app.get_db, {"ai_answer": output})
        self.assertEqual(settings["pending_count"], 0)
        (self.root / "新增材料.txt").write_text("未获授权", encoding="utf-8")
        self.assertEqual(self.read(job)["case_materials"], selected)
        self.assertEqual(self.material(job, "list"), selected)
        self.material(job, "workspace", file_id=2, status=403)
        self.material(job, "workspace", file_id=1)
        info = self.finish(job, documents=[dict(kind="response", text="已收款120元，尚欠80元。", sources=["C1"])])
        self.assertIn("80元", str(info["checks"]["金额"]))
        self.assertNotIn("120元", str(info["checks"]["金额"]))
        self.assertTrue(info["saved"], info.get("save_error"))
        self.assertTrue(info["destination"].startswith(output + "/文书起草/"))
        self.assertFalse((self.root / self.ctx["output"]).exists())
        self.assertEqual(self.post("pleading-load", case_id=1, version_id=info["id"])["destination"], info["destination"])

    def test_output_rename_while_copying_preserves_existing_versions(self):
        from backend.case_automation import save_case_folder_names
        with self.app.get_db() as conn:
            conn.execute("ALTER TABLE case_manager_local_file_index ADD COLUMN relative_path TEXT")
        first = self.start(["response"])
        self.read(first)
        previous = self.finish(first, documents=[dict(kind="response", text="原有答辩意见。")])
        filename = "二审答辩状.docx"
        original = (self.root / previous["destination"] / filename).read_bytes()
        job = self.start(["response"])
        self.read(job)
        copy = shutil.copyfile
        def rename_during_copy(src, dest):
            result = copy(src, dest)
            if Path(dest).name == filename:
                save_case_folder_names(self.app.get_db, {"ai_answer": "新成果"})
            return result
        with patch("backend.pleading_delivery.shutil.copyfile", side_effect=rename_during_copy):
            info = self.finish(job, documents=[dict(kind="response", text="本次答辩意见。")])
        self.assertTrue(info["saved"], info.get("save_error"))
        self.assertTrue(info["destination"].startswith("新成果/文书起草/"))
        self.assertTrue((self.root / info["destination"] / filename).is_file())
        prior = self.post("pleading-load", case_id=1, version_id=previous["id"])
        self.assertTrue(prior["destination"].startswith("新成果/文书起草/"))
        self.assertEqual((self.root / prior["destination"] / filename).read_bytes(), original)
        self.assertFalse((self.root / self.ctx["output"]).exists())
        self.assertFalse(list(self.root.rglob(".起草-*")))

    def test_output_rename_does_not_allow_changed_original_or_rebound_case(self):
        from backend.case_automation import bind_case_folder, save_case_folder_names
        job = self.start(["response"])
        self.read(job)
        self.material(job, "workspace", file_id=1)
        save_case_folder_names(self.app.get_db, {"ai_answer": "新工作成果"})
        self.pdf.write_bytes(b"replaced")
        self.material(job, "workspace", file_id=1, status=409)
        self.submit(job, status=409, result=json.dumps(dict(
            documents=[dict(kind="response", text="已收款120元。", sources=["C1"])])))
        other = self.root / "另一案卷"
        other.mkdir()
        bind_case_folder(self.app.get_db, 1, str(other), other, other.stat())
        self.material(job, "list", status=409)
        info = self.finish(job, documents=[dict(kind="response", text="仅交回答辩意见。")])
        self.assertFalse(info["saved"])
        self.assertIn("save_error", info)
        self.assertFalse(list(other.iterdir()))

    def test_client_role_named_destination_and_permission_scope(self):
        from backend.case_automation import save_case_folder_names
        with self.app.get_db() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS case_manager_parties (case_id INTEGER,party_group TEXT,name TEXT,role TEXT)")
            conn.execute("INSERT INTO case_manager_parties(case_id,party_group,name,role) VALUES(1,'client','甲公司','被上诉人')")
            conn.execute("INSERT INTO case_manager_parties(case_id,party_group,name,role) VALUES(1,'other','乙公司','上诉人')")
            conn.execute("UPDATE case_manager_cases SET current_stage='二审' WHERE id=1")
        settings=save_case_folder_names(self.app.get_db, {"ai_answer":"测试工作稿"})
        self.assertEqual(settings["pending_count"],0)
        self.ctx=self.post("pleading-context",case_id=1)
        self.assertEqual(self.ctx["clients"],[dict(name="甲公司",role="被上诉人")])
        self.assertEqual(self.ctx["current_stage"],"二审")
        job=self.start(["response"])
        self.read(job)
        info=self.finish(job,documents=[dict(kind="response",text="结合本案材料予以答复。")])
        self.assertTrue(info["destination"].startswith("测试工作稿/文书起草/"))
        self.assertTrue((self.root/info["destination"]/"二审答辩状.docx").is_file())
        bad=self.client.post(handoff.BASE+"/pleading-load",headers={"Origin":self.app.origin},
                             json=dict(case_id=1,version_id=info["id"]))
        self.assertEqual(bad.status_code,403)

    def test_manual_changed_paragraph_requires_review(self):
        job=self.start(["defence","list","folder"])
        self.read(job)
        self.material(job,"workspace",file_id=1)
        info=self.finish(job,documents=[dict(kind="defence",text="见[[E1]]。")],
             evidence=[dict(name="合同",source="C1",pages="1-2",purpose="约定履行期限"),
                       dict(name="付款",source="C1",pages="3",purpose="已经支付")])
        base=self.root/info["destination"]
        reply=Document(base/"民事答辩状.docx")
        reply.paragraphs[1].add_run("此段经主办律师确认。")
        reply.save(base/"民事答辩状.docx")
        sheet=Document(base/"我方证据清单.docx")
        sheet.tables[0].rows[1].cells[2].text="律师补充的证明目的"
        sheet.save(base/"我方证据清单.docx")
        result=self.post("pleading-revise",case_id=1,version_id=info["id"],order=["E2","E1"])
        self.assertIn("手改",str(result["review"]))
        self.assertEqual(result["evidence"][1]["purpose"],"律师补充的证明目的")
        self.assertIn("经主办律师确认",Document(self.root/result["destination"]/"民事答辩状.docx").paragraphs[1].text)
    def test_chosen_layout_on_native_word_retains_arguments_and_formats_signature(self):
        from docx.oxml.ns import qn
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import OxmlElement
        from PIL import Image
        from docx.shared import Inches
        style = Document()
        sec = style.sections[0]
        sec.left_margin = Cm(3.7)
        sec.header_distance = Cm(.88)
        banner = BytesIO()
        Image.new("RGB",(90,18),"blue").save(banner,"PNG")
        sec.header.paragraphs[0].add_run().add_picture(BytesIO(banner.getvalue()),width=Inches(2.2))
        field = OxmlElement("w:fldSimple")
        field.set(qn("w:instr")," PAGE ")
        sec.footer.paragraphs[0]._p.append(field)
        style.add_paragraph("民事答辩状")
        case = style.add_paragraph("案号：（2099）样民初813号")
        case.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        heading = style.add_paragraph("一、旧合同下另一方无权主张该项目的权利。")
        heading.runs[0].bold = True
        heading.runs[0].font.size = Pt(17)
        body = style.add_paragraph("此前合同的权利义务与本案并无关系。旧案法律意见不得沿用。")
        body.runs[0].font.size = Pt(13)
        body.runs[0]._r.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"),"仿宋")
        body.paragraph_format.line_spacing = Pt(25)
        body.paragraph_format.space_after = Pt(7)
        style.add_paragraph("此致")
        style.add_paragraph("某市人民法院")
        style.add_paragraph("答辩人：前案公司").alignment=WD_ALIGN_PARAGRAPH.RIGHT
        style.add_paragraph("二〇九九年一月五日")
        stream=BytesIO()
        style.save(stream)
        item=dict(kind="defence",samples=[dict(sample=0),dict(sample=1)],layout_index=1)
        job=self.start([item],[("其他文书.docx",sample()),("按此排版.docx",stream.getvalue())])
        data=self.read(job)["pleadings"]
        rule,=data["items"]
        self.assertEqual(rule["layout_basis"],"S2")
        self.assertEqual(rule["layout"]["body_size"],13)
        self.assertNotIn("前案公司",str(rule["layout"]))
        self.assertEqual(len(rule["samples"]),2)
        current=Document()
        lines=["民事答辩状","案号：（2099）样民初52号","一、应以本次验收为准。","承包人已经交货且办理验收。",
               "此致","本案法院","答辩人：本案主体","二〇九九年三月三日"]
        for line in lines:
            current.add_paragraph(line)
        current.save(Path(data["output_dir"])/"本案答辩.docx")
        result=self.finish(job,documents=[dict(kind="defence",file="本案答辩.docx",style_samples=["S1","S2"])])
        doc=Document(self.root/result["destination"]/"民事答辩状.docx")
        self.assertEqual([p.text for p in doc.paragraphs],lines)
        self.assertAlmostEqual(doc.sections[0].left_margin.cm,3.7,places=2)
        self.assertAlmostEqual(doc.sections[0].header_distance.cm,.88,places=2)
        self.assertIn("a:blip",doc.sections[0].header._element.xml)
        self.assertIn("PAGE",doc.sections[0].footer._element.xml)
        self.assertEqual(doc.paragraphs[1].alignment,WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertEqual(doc.paragraphs[2].runs[0].font.size.pt,17)
        self.assertEqual(doc.paragraphs[3].runs[0].font.size.pt,13)
        self.assertEqual(doc.paragraphs[3].runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")),"仿宋")
        self.assertEqual(doc.paragraphs[3].paragraph_format.line_spacing.pt,25)
        self.assertEqual(doc.paragraphs[3].paragraph_format.space_after.pt,7)
        self.assertEqual(doc.paragraphs[-2].alignment,WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertNotIn("版式",result["checks"])

    def test_checks_read_real_attachment_not_summary_or_unrelated_file(self):
        source="被告：匿名公司。暂定价为25.08万元。合同约定“付清价款后十日内交付货物”。"
        unrelated="欠款250,080.00元。付清价款后十五日内交付货物。"
        old=sample("被告：匿名公司。合同暂定价250,800元。原告：异案主体。")
        opts = dict(pleadings=dict(items=[dict(kind="defence",sample=0,reference="writing")]))
        r = self.client.post(handoff.BASE,headers=self.headers,data=dict(kind="custom",text="仅答辩",
            options=json.dumps(opts)),files=[("file",("供货合同.txt",source.encode())),
            ("file",("其他材料.txt",unrelated.encode())),("sample",("范本.docx",old))])
        self.assertEqual(r.status_code,200,r.text[:100])
        job = r.json()["id"]
        task=self.read(job)
        self.assertNotIn("layout",task["pleadings"]["items"][0])
        doc=Document()
        doc.sections[0].left_margin=Cm(4.5)
        doc.add_paragraph("民事答辩状")
        doc.add_paragraph("被告：匿名公司。正本暂定价250,800元。约定“付清价款后十日内交付货物”。")
        doc.add_paragraph("欠款250,080.00元。约定“付清价款后十五日内交付货物”。")
        doc.add_paragraph("原告：异案主体。").runs[0].font.hidden=True
        f=Path(task["pleadings"]["output_dir"])/"意见.docx"
        doc.save(f)
        expected=f.read_bytes()
        info=self.finish(job,documents=[dict(kind="defence",file="意见.docx",sources=["A1 "+unrelated])])
        checks=info["checks"]
        self.assertIn("250,080.00元",str(checks["金额"]))
        self.assertIn("供货合同.txt",str(checks["金额"]))
        self.assertNotIn("250,800元",str(checks))
        self.assertIn("第3段",str(checks["引文"]))
        self.assertNotIn("第2段",str(checks))
        self.assertIn("隐藏文字",str(checks["旧案信息"]))
        self.assertNotIn("异案主体",str(checks))
        self.assertNotIn("版式",checks)
        req=self.client.post(handoff.BASE+"/pleading-download",headers=self.headers,
            json=dict(case_id=0,id=job,version_id=info["id"],file="民事答辩状.docx"))
        self.assertEqual(req.content,expected)

    def test_check_only_opened_cited_pages_local_ocr_and_missing_text(self):
        def run(key):
            return self.finish(key,documents=[dict(kind="brief",text="合同金额为164,530元。",
                           sources=["C1 第2页 第7条 误写164530元"])])["checks"]
        with patch("backend.case_source_preview._recognize_ocr_lines",return_value=[dict(text="实际价款164,350元")]) as ocr:
            job=self.start(["brief"])
            self.read(job)
            self.assertIn("未调阅",str(run(job)))
            ocr.assert_not_called()
            job=self.start(["brief"])
            self.read(job)
            self.material(job,"workspace",file_id=1)
            info=run(job)
            self.assertIn("材料.pdf》第2页",str(info["金额"]))
            self.assertIn("扫描页",str(info["核对范围"]))
            ocr.assert_called_once()
            ocr.return_value=None
            job=self.start(["brief"])
            self.read(job)
            self.material(job,"workspace",file_id=1)
            info=run(job)
            self.assertNotIn("金额",info)
            self.assertIn("未能读取",str(info["核对范围"]))

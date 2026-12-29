"""Fictional appellate response through Harness routes with an offline scripted transport."""
from io import BytesIO
import base64
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from docx import Document

from backend.harness_tasks import HarnessTasks
from backend.task_results import continuation
from tests import test_harness_tasks as harness, test_workbuddy_tasks as handoff
from tests.test_pleadings import sample


POINTS = [
    dict(issue="签收", opinion="维持一审交付认定", source="A3 第1页", doubt="无"),
    dict(issue="付款", opinion="核对60万元", source="A4 第1页", doubt="核对尾款"),
    dict(issue="无关理由", opinion="申请回避", source="待核", doubt="待核"),
]
FINAL = "维持交付认定，按签收单与流水核对55万元。\n\n依据　A3 签收单、A4 付款回单。"


class HarnessPlanTests(unittest.TestCase):
    setUp = harness.HarnessTests.setUp
    transport = harness.HarnessTests.transport
    post = harness.HarnessTests.post
    action = harness.HarnessTests.action
    grant = harness.HarnessTests.grant
    wait = harness.HarnessTests.wait
    bind_folder = handoff.HandoffTests.bind_folder

    def pickup(self):
        result = self.server.responses.get(timeout=3)
        self.assertTrue(result["success"], result)
        return json.loads(result["contentItems"][0]["text"])

    def start_draft(self, *, native=False, linked=False, plan=True, skill=False):
        self.grant(case_materials=True)
        samples, doc = [], dict(kind="response")
        if skill:
            doc["skill"] = "stella-mock"
            guide = self.fixture.runtime / "SKILL.md"
            guide.write_text("逐项回应相应上诉理由", encoding="utf-8")
            entry = dict(id="mock", name="虚构二审写作技能", enabled=True, display_name="二审答辩状")
            self.enterContext(patch("backend.skill_manager.discover_skills", return_value={"skills": [entry]}))
            self.enterContext(patch("backend.skill_manager._find_skill", return_value=(guide, entry)))
        if native:
            samples = [("sample", ("另一案定稿.docx", sample()))]
            doc["sample"] = 0
        opts = dict(items=[doc], identity="虚构卖方 · 被上诉人", stage="二审", mode="plan" if plan else "draft")
        fields = dict(kind="custom", text="起草二审答辩状，暂按60万元，考虑申请回避。")
        if linked:
            self.app = self.fixture
            self.bind_folder()
            ctx = self.action("pleading-context", case_id=1)
            opts.update(autosave=True, binding=ctx["binding"], output=ctx["output"])
            self.material = self.fixture.runtime / "诉讼资料.txt"
            self.material.write_text("示例合同及签收记录", encoding="utf-8")
            scope = dict(self.action("case-scope", case_id=1), paths=[self.material.name], pleadings=True)
            ticket = self.action("case-review", case_id=1, scope=scope)
            self.assertEqual(ticket["recipient"], "DeepSeek Harness")
            fields.update(case_id=1, case_scope=json.dumps(dict(scope, review_id=ticket["review_id"],
                                                              approved_for=ticket["recipient"])))
        files = [("file", (name + ".txt", content.encode())) for name, content in (
            ("一审判决", "买卖合同示例，确认交货"), ("上诉状", "上诉人对签收及尾款有异议"),
            ("签收单", "签收人确认收货"), ("付款回单", "货款55万元"))]
        response = self.client.post("/api/harness/tasks",
            headers={**self.headers, "X-Stella-Codex-Mode": "native" if native else "isolated",
                     "X-Stella-Goal-Rounds": "4"},
            data=dict(fields, options=json.dumps(dict(pleadings=opts))), files=files+samples)
        self.assertEqual(response.status_code, 200, response.text[:350])
        self.key = response.json()["id"]
        return self.pickup()

    def finish(self, data):
        self.server.tool("stella_submit_task", task_id=self.key, result=json.dumps(data))
        self.assertEqual(self.pickup()["state"], "done")
        self.server.complete()
        return self.wait(lambda t: not t["running"])

    def propose(self, **kwargs):
        initial = self.start_draft(**kwargs)
        self.assertEqual(initial["pleadings"]["mode"], "plan")
        self.assertIn("points", initial["instruction"])
        self.assertEqual(self.server.options["goal_rounds"], 0)
        self.assertTrue(self.server.options["review"])
        self.assertNotIn("goal", self.action("details", id=self.key))
        self.action("pause", 409, id=self.key)
        task = self.finish(dict(points=POINTS))
        draft = task["draft_result"]
        self.assertIn("60万元", draft["plan"])
        self.assertEqual(self.action("saved", id=task["saved_id"])["draft_result"], draft)
        self.assertEqual(self.server.turn, 1)
        self.review = draft["review_key"]
        return initial

    def confirm(self):
        self.action("pleading-confirm", 422, id=self.key, plan=" ", review_key=self.review)
        self.action("pleading-confirm", 409, id=self.key, plan=FINAL, review_key="stale")
        self.action("reply", 409, id=self.key, text="不要等待确认")
        new = self.action("pleading-confirm", id=self.key, plan=FINAL, review_key=self.review)
        self.assertEqual(new["id"], self.key)
        self.assertEqual(new["request"], FINAL)
        self.assertNotIn("draft_result", new)
        self.action("pleading-confirm", 409, id=self.key, plan=FINAL, review_key=self.review)
        assignment = self.pickup()
        self.assertFalse(self.server.options["review"])
        self.assertEqual(new["goal"]["limit"], 4)
        self.assertEqual(self.server.options["goal_rounds"], 4)
        self.assertNotIn("60万元", str(assignment))
        self.assertNotIn("申请回避", str(assignment))
        self.assertEqual(assignment["user_request"], FINAL)
        self.assertEqual(assignment["pleadings"]["mode"], "draft")
        self.assertIn("最新全文", assignment["instruction"])
        return assignment

    def download(self, doc):
        file = doc["documents"]["response"]["file"]
        response = self.client.post("/api/harness/tasks/pleading-download", headers=self.headers,
            json=dict(id=self.key, case_id=0, version_id=doc["id"], file=file))
        self.assertEqual(response.status_code, 200)
        word = Document(BytesIO(response.content))
        body = "".join(p.text for p in word.paragraphs)
        self.assertIn("55万元", body)
        self.assertNotIn("60万元", body)
        self.assertNotIn("示范民初", body)
        self.assertNotIn("申请回避", body)
        self.assertIn("付款回单", str(doc["documents"]["response"]["sources"]))
        return word

    def test_native_review_to_new_session_preserves_selected_inputs(self):
        before = self.propose(native=True, skill=True)
        old = Path(self.server.options["cwd"])
        new = self.confirm()
        work = Path(self.server.options["cwd"])
        self.assertNotEqual(work, old)
        self.assertFalse(old.exists())
        self.assertEqual(len(before["workspace_files"]), len(new["workspace_files"]))
        self.assertEqual(before["pleadings"]["skill_guides"], new["pleadings"]["skill_guides"])
        self.assertIn("逐项回应", new["pleadings"]["skill_guides"]["stella-mock"])
        self.assertTrue((work / new["pleadings"]["items"][0]["sample_copy"]).is_file())
        word = Document()
        word.sections[0].header.paragraphs[0].text = "虚构答辩文书"
        word.add_paragraph("付款回单记载55万元，签收单载明收货。")
        word.save(work / "答辩.docx")
        result = self.finish(dict(documents=[dict(kind="response", file="答辩.docx",
            sources=["A4 第1页 付款金额"])]))["draft_result"]
        self.assertEqual(result["documents"]["response"]["delivery"], "原生 DOCX")
        self.download(result)

    def test_isolated_review_resplit_and_text_delivery(self):
        self.propose()
        first = dict(POINTS[0], start="维持交付认定", opinion="不写入重拆原文", source="A80 第3页")
        second = dict(POINTS[1], start="依据　A3", source="A4 付款回单")
        with patch.object(HarnessTasks, "recognize", return_value=json.dumps(dict(points=[first,second]))) as run:
            result = self.action("pleading-resplit", plan=FINAL, review_key=self.review)
            self.assertEqual("".join(r["text"] for r in result["points"]), FINAL)
            self.assertEqual(result["points"][0]["source"], "待核")
            self.assertEqual(result["points"][1]["source"], "A4 付款回单")
            self.assertEqual(run.call_args.args[-1], FINAL)
            self.assertNotIn("60万元", run.call_args.args[-2])
            self.assertEqual(self.server.turn, 1)
            run.return_value = json.dumps(dict(points=[second,first]))
            self.action("pleading-resplit", 422, plan=FINAL, review_key=self.review)
        self.confirm()
        self.assertIsNone(self.server.options["cwd"])
        completed = self.finish(dict(documents=[dict(kind="response", text=FINAL, sources=["A4 第1页 付款金额"])]))
        saved = self.action("saved", id=completed["saved_id"])
        for record in (completed, saved):
            opening = record.get("opening_request", record["request"])
            questions = [opening] + [m["text"] for m in record["chat"] if m["who"] == "user"]
            self.assertEqual(questions, ["起草二审答辩状，暂按60万元，考虑申请回避。", FINAL])
            self.assertEqual(record["draft_turn"], 1)
        _, prompt, _ = continuation(saved, "harness", "请核对依据。")
        self.assertEqual(prompt.count("维持交付认定，按签收单"), 1)
        result = completed["draft_result"]
        self.assertEqual(result["documents"]["response"]["delivery"], "Stella 本机排版")
        self.download(result)

    def test_expired_review_cannot_renew_originals_but_text_can_be_split(self):
        self.propose()
        with patch("backend.workbuddy_tasks.time.monotonic", return_value=time.monotonic()+7300):
            self.action("pleading-confirm", 404, id=self.key, plan=FINAL, review_key=self.review)
        answer = dict(points=[dict(POINTS[0], start="维持交付认定")])
        with patch.object(HarnessTasks, "recognize", return_value=json.dumps(answer)) as run:
            self.action("pleading-resplit", plan=FINAL, review_key=self.review)
            self.assertEqual(run.call_args.args[-1], FINAL)
            self.client.delete("/api/harness/settings", headers=self.headers)
            self.official.return_value = "fixture-B"
            self.grant()
            self.action("pleading-resplit", 409, plan=FINAL, review_key=self.review)
            run.assert_called_once()

    def test_review_refuses_changed_original(self):
        self.propose(linked=True)
        self.material.write_text("证据已变化", encoding="utf-8")
        self.action("pleading-confirm", 409, id=self.key, plan=FINAL, review_key=self.review)
        self.assertEqual(self.server.turn, 1)

    def test_direct_isolated_selected_skill_and_revision_keep_original(self):
        result = self.start_draft(plan=False, linked=True, skill=True)
        self.assertIn("逐项回应", result["pleadings"]["skill_guides"]["stella-mock"])
        self.assertNotIn("path", result["pleadings"]["items"][0]["skill"])
        info = self.finish(dict(documents=[dict(kind="response", text=FINAL,
            skill_used="虚构二审写作技能", sources=["A4 第1页 付款金额"])]))["draft_result"]
        self.assertTrue(info["saved"])
        path = self.fixture.runtime / info["destination"] / "二审答辩状.docx"
        original = path.read_bytes()
        changed = sample("补充一项签收意见")
        updated = self.action("pleading-revise", case_id=1,version_id=info["id"], replacement="response",
                              blob=base64.b64encode(changed).decode())
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual((self.fixture.runtime / updated["destination"] / path.name).read_bytes(), changed)
        self.assertEqual(updated["review_version"], 1)
        self.assertEqual(updated["version"], 2)
        self.assertEqual(updated["documents"]["response"]["delivery"], "手改稿")

    def test_direct_native_text_is_explicitly_labelled(self):
        result = self.start_draft(native=True, plan=False, skill=True)
        self.assertIn("逐项回应", result["pleadings"]["skill_guides"]["stella-mock"])
        self.assertTrue(Path(result["pleadings"]["items"][0]["skill"]["path"]).is_file())
        result = self.finish(dict(documents=[dict(kind="response", text=FINAL, sources=["A4 第1页 付款金额"])]))["draft_result"]
        self.assertIn("未收到原生 DOCX", result["documents"]["response"]["delivery"])
        self.download(result)

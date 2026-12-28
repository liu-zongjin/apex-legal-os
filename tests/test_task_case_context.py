"""An explicit review is shared via the same consent as its original, never as chat history."""
import hashlib
import json

from backend.case_workflows import CaseWorkflowService
from tests import test_workbuddy_tasks as tasks


class TestReviewedCase:
    def setup_method(self):
        t = self.t = tasks.HandoffTests()
        t.setUp()
        t.app.enable(case_materials=True)
        t.bind_folder()
        self.service = CaseWorkflowService(t.app.get_db, None, None)
        self.root = t.app.runtime.resolve()
        self.doc = self.root / "回执.txt"
        self.doc.write_text("甲公司已收到工程款10万元。", encoding="utf8")
        self.scope = dict(t.post("case-scope", case_id=1), paths=[self.doc.name])
        self.ref = dict(path=self.doc.name, locator="原件正文", quote=self.doc.read_text(),
                        sha256=hashlib.sha256(self.doc.read_bytes()).hexdigest())
        self.job = dict(id="a"*32, kind="fact_check", case_id=1, created_at="2026-01-03", revision=1,
                        status="completed", results=[dict(id="1", statement_type="fact", status="supported",
                        claim=self.ref["quote"], review_status="confirmed", review_note="复核记录", evidence=[self.ref])])
        self.service.directory(self.root, self.job["id"], create=True)
        self.save()

    def teardown_method(self):
        self.t.doCleanups()

    def save(self):
        self.service.save(self.root, self.job)

    def review(self, include=True):
        return self.t.post("case-review", case_id=1, scope=self.scope, with_reviews=include)

    def create(self, review, keys, status=200, **kwargs):
        choice=dict(self.scope, review_id=review["review_id"], approved_for=review["recipient"],
                    review_keys=keys, case_only=True)
        return self.t.prepare("custom", case_id="1", text="核对回执", status=status, case_scope=json.dumps(choice), **kwargs)

    def test_selected_rows_only_with_live_version_and_consent(self):
        row = self.job["results"][0]
        self.job["results"].extend([
            dict(row, id="2", review_status="pending", claim="未确认事实"),
            dict(row, id="3", claim="范围外", evidence=[dict(self.ref,path="另一份.txt")]),
            dict(row, id="4", status="contradicted", claim="争议金额"),
            dict(row, id="5", claim="未核原文", evidence=[dict(self.ref,verified=False)]),
            dict(row, id="6", claim="旧版扫描文字", evidence=[dict(self.ref,ocr=True)]),
        ])
        self.save()
        empty=self.review(False)
        assert empty["reviewed"] == []
        preview = self.review()
        assert [r["statement"] for r in preview["reviewed"]] == [row["claim"],"争议金额"]
        assert preview["reviewed"][1]["decision"] == "确认存在反证"
        selected = [preview["reviewed"][0]["key"]]
        self.create(empty, selected, 403)
        self.create(self.review(), ["unknown"], 403)
        key = self.create(preview, selected)
        self.t.material(key, "reviewed", status=409)
        info = self.t.read(key)
        assert info["reviewed_count"] == 1 and "复核记录" not in str(info["case_materials"])
        result = self.t.material(key, "reviewed")
        assert result["items"][0]["note"] == "复核记录" and result["total"] == 1
        assert "争议金额" not in str(result) and str(self.root) not in str(result)
        assert self.t.post("details",id=key)["case_opened"] == 0
        self.job["revision"] += 1
        self.save()
        self.t.material(key, "reviewed", status=409)
        self.t.post("cancel", id=key)
        self.t.material(key, "reviewed", status=409)

    def test_changed_file_or_lawyer_review_invalidates_preview(self):
        preview = self.review()
        keys=[preview["reviewed"][0]["key"]]
        self.job["results"][0]["review_note"]="新意见"
        self.save()
        self.create(preview, keys, 409)
        self.doc.write_text("甲公司尚未收款。", encoding="utf8")
        assert not self.review()["reviewed"]

    def test_preflight_and_delivery_agree(self):
        key = self.create(self.review(), [], options=json.dumps({"workflow":"fact_check"}))
        self.t.read(key)
        self.t.material(key, "read", file_id=1)
        quote=self.ref["quote"]
        evidence=[dict(file_id=1, page=1, quote=quote)]
        data=dict(claim=quote, evidence=evidence)
        assert self.t.material(key, "check_claim", **data)["status"] == "supported"
        data["claim"]=quote.replace("10万", "100万")
        assert self.t.material(key, "check_claim", **data)["status"] == "inference"
        answer=json.dumps({"results":[dict(data,status="supported",reason="回执记载。")]})
        self.t.submit(key, result=answer)
        row=self.t.post("details",id=key)["case_output"]["results"][0]
        assert row["status"] == "inference" and row["evidence"][0]["verified"]
        assert row["review_status"] == "pending"

    def test_partial_amount_is_not_a_verbatim_quote_on_repeated_receipts(self):
        text = "".join(f"甲公司第{i}期已收到工程款10万元。" for i in range(1, 10))
        self.doc.write_text(text, encoding="utf8")
        key = self.create(self.review(), [])
        self.t.read(key)
        self.t.material(key, "read", file_id=1)
        for quote in ("0万元。", "已收到工程款1"):
            result = self.t.material(key, "check_claim", claim=quote,
                                     evidence=[dict(file_id=1, page=1, quote=quote)])
            assert result["status"] == "inference"
            assert not result["evidence"][0]["verified"]

    def test_numeric_quote_must_be_complete_inside_a_read_range(self):
        text = ("。" * 12000).join(("5000元。", "15000元。", "5000元。"))
        self.doc.write_text(text, encoding="utf8")
        key = self.create(self.review(), [])
        self.t.read(key)
        data = dict(claim="5000元。", evidence=[dict(file_id=1, page=1, quote="5000元。")])
        self.t.material(key, "read", file_id=1, offset=text.index("15000元。") + 1)
        assert not self.t.material(key, "check_claim", **data)["evidence"][0]["verified"]
        self.t.material(key, "read", file_id=1, offset=text.rindex("5000元。"))
        assert self.t.material(key, "check_claim", **data)["evidence"][0]["verified"]

    def _write_related(self, key, date, **data):
        job = dict(self.job, id=key*32, created_at=date, **data)
        self.service.directory(self.root, job["id"], create=True)
        self.service.save(self.root, job)
        return job

    def test_unrelated_fact_does_not_erase_confirmation_and_old_plans_cannot_revive_it(self):
        first = self.job["results"][0]
        self._write_related("b", "2026-01-04", results=[dict(first, claim="发票尚未提供", review_status="pending")])
        preview = self.review()
        assert [row["statement"] for row in preview["reviewed"]] == [first["claim"]]
        keys = [preview["reviewed"][0]["key"]]
        task = self.create(preview, keys)
        self.t.read(task)
        assert self.t.material(task, "reviewed")["items"][0]["statement"] == first["claim"]
        self._write_related("c", "2026-01-05", kind="evidence_plan", reference_task_id=self.job["id"],
                            reference_revision=1, results=[dict(first, review_note="旧证据方案里的意见")])
        assert len(self.review()["reviewed"]) == 1
        for decision in ("rejected", "amended", "pending"):
            self._write_related("d", "2026-01-06", results=[dict(first, review_status=decision)])
            assert self.review()["reviewed"] == []
        self.t.material(task, "reviewed", status=409)
        self.t.post("cancel", id=task)

    def test_cross_task_order_contradiction_and_ambiguous_dates(self):
        first = self.job["results"][0]
        # A newer record in UTC despite its wall clock reading one hour earlier.
        self.job.update(created_at="2026-01-03T18:00:00+08:00")
        self.save()
        second = dict(first, status="contradicted", review_note="反证")
        self._write_related("b", "2026-01-03T17:00:00+00:00", results=[second])
        entry, = self.review()["reviewed"]
        assert entry["decision"] == "确认存在反证"
        self._write_related("c", "2026-01-03T17:00:00+00:00", results=[first])
        assert self.review()["reviewed"] == []

    def test_timeline_records_are_per_source_and_never_return_after_child_removal(self):
        source = dict(self.ref, quote="甲公司已收到工程款10万元。")
        first = dict(id="event-001", description="甲公司已收到工程款10万元", review_status="confirmed",
                     evidence=[source], date_text="", review_note="第一次确认")
        job = self._write_related("b", "2026-01-04", kind="timeline", results=[], sources=[source], timeline_events=[first])
        other = self.root / "签收.txt"
        other.write_text("乙公司签收货物。", encoding="utf-8")
        self.scope["paths"].append(other.name)
        ref = dict(path=other.name, quote=other.read_text(), locator="正文", sha256=hashlib.sha256(other.read_bytes()).hexdigest())
        event = dict(first, description=ref["quote"], evidence=[ref], review_note="另件确认")
        self._write_related("c", "2026-01-05", kind="timeline", results=[], sources=[ref], timeline_events=[event])

        def notes():
            return {r["note"] for r in self.review()["reviewed"] if r["decision"] == "已确认事件"}

        assert notes() == {"第一次确认", "另件确认"}
        child = self._write_related("d", "2026-01-06", kind="timeline", results=[], sources=[source],
                                    parent_timeline_id=job["id"], parent_revision=1,
                                    inherited_paths=[source["path"]], timeline_events=[first])
        assert notes() == {"第一次确认", "另件确认"}
        job.update(revision=2)
        self.service.save(self.root, job)
        assert notes() == {"另件确认"}
        child.update(parent_revision=2, timeline_events=[], timeline_purged_ids=["event-001"], revision=2)
        self.service.save(self.root, child)
        assert notes() == {"另件确认"}

    def test_old_amount_mismatch_and_duplicate_sentences_are_not_reusable(self):
        first = self.job["results"][0]
        self.job["results"] = [dict(first, claim=first["claim"].replace("万元", "元"))]
        self.save()
        assert not self.review()["reviewed"]
        self.job["results"] = [first, dict(first, id="2", status="contradicted")]
        self.save()
        assert not self.review()["reviewed"]


def test_committed_agent_review_is_reusable_across_tasks_until_lawyer_rejects_it():
    import pytest
    from fastapi import HTTPException
    from backend.task_case_context import reviewed_rows, selected_reviews
    from backend.task_case_output import checked_output, mark_page_read, native_record, source_bindings
    from backend.task_case_scope import ACCESS, access, binding, prepare
    from backend.workbuddy_tasks import Tasks
    from tests.test_case_workflows import WorkflowTests

    fixture = WorkflowTests()
    fixture.setUp()
    try:
        service = fixture.service
        db = service.get_db
        claim = "甲公司已收到工程款10万元。"
        original = fixture.root / "收款确认.txt"
        original.write_text(claim, encoding="utf-8")

        def new_scope(get_db):
            return prepare(get_db, 1, dict(paths=[original.name], access=ACCESS, binding=binding(get_db, 1)))

        task = dict(id="anonymous-review", case=dict(case_id=1), created_at="2026-01-01T12:00:00",
                    workflow="fact_check", state="reading", scopes=[])
        Tasks.attach_materials(task, new_scope(db), 0)
        page = access(task["materials"], dict(action="read", file_id=1, page=1), db, service.parse_file)
        task["opened"][1] = page["filename"]
        mark_page_read(task, "read", page)
        proposed = dict(claim=claim, status="supported", reason="收款确认记载。",
                        evidence=[dict(file_id=1, page=1, quote=claim)])
        task.update(state="done", case_output=checked_output(
            "fact_check", json.dumps(dict(results=[proposed])), task=task, get_db=db))
        source_bindings(task)
        saved = native_record(task, "Codex", service, commit=True)
        row, = saved["results"]
        assert row["evidence"][0]["verified"] and row["review_status"] == "pending"
        assert not reviewed_rows(task["materials"], db)

        def review(revision, status, note):
            response = fixture.client.put(f'/api/case-workflows/cases/1/tasks/{saved["id"]}/review',
                                          json=dict(revision=revision, reviews=[dict(id=row["id"], status=status, note=note)]))
            assert response.status_code == 200, response.text
            return response.json()["revision"]

        confirmed = review(saved["revision"], "confirmed", "已核对原件。")
        reader = CaseWorkflowService(db, None, None)
        assert reader.load(1, saved["id"])[1]["revision"] == confirmed
        followup = dict(id="anonymous-followup", kind="custom", scopes=[])
        Tasks.attach_materials(followup, new_scope(reader.get_db), 0)
        scope = followup["materials"]
        entry, = reviewed_rows(scope, reader.get_db)
        keys = [entry["key"]]
        selected, = selected_reviews(scope, reader.get_db, keys)
        assert selected["statement"] == claim and selected["note"] == "已核对原件。"
        assert selected["sources"][0]["file_id"] == 1
        assert str(fixture.root) not in repr(selected)

        review(confirmed, "rejected", "对收款用途有异议，撤回此前确认。")
        assert not reviewed_rows(scope, reader.get_db)
        with pytest.raises(HTTPException) as stale:
            selected_reviews(scope, reader.get_db, keys)
        assert stale.value.status_code == 409
    finally:
        fixture.tearDown()

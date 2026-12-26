"""Anonymous regressions for filing recognition and court read-back."""
import asyncio
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import fitz
from fastapi import HTTPException

from backend import automated_filing as filing, filing_documents


class App:
    def __init__(self):
        self.routes = {}

    def _route(self, method, path):
        def register(fn):
            self.routes[(method, path)] = fn
            return fn
        return register

    def get(self, path): return self._route("GET", path)
    def post(self, path): return self._route("POST", path)
    def delete(self, path): return self._route("DELETE", path)


class Request:
    def __init__(self, body): self.payload = body
    async def json(self): return self.payload
    async def body(self): return json.dumps(self.payload).encode()


def docx(path, *paragraphs):
    body = "".join(f"<w:p><w:r><w:t>{item}</w:t></w:r></w:p>" for item in paragraphs)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", f'<w:document xmlns:w="urn:w"><w:body>{body}</w:body></w:document>')


class FilingRecognitionRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="filing-regression-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "网上立案"
        self.root.mkdir()
        self.db = Path(self.temp.name) / "anonymous.db"
        self.answer = {"court_name": "示例人民法院"}
        self.messages = None
        self.parser = lambda path: {"content": filing._read_text(path)}
        self.app = App()
        capability = patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=False))
        capability.start()
        self.addCleanup(capability.stop)

        async def ai(model, messages):
            self.messages = messages
            return json.dumps(self.answer, ensure_ascii=False), "", "example-model"

        self.ai = ai
        filing.register_automated_filing_routes(self.app, self.get_db, parse_file=lambda path: self.parser(path), call_ai=self.ai)

    @contextmanager
    def get_db(self):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    async def scan(self, **extra):
        async def no_network(_): return None
        route = self.app.routes[("POST", "/api/automated-filing/scan")]
        with patch.object(filing, "_ensure_cause_dict", no_network):
            return await route(Request({"folder_path": str(self.root), **extra}))

    async def extract(self, job_id):
        return await self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/ai-extract")](job_id)

    def save_facts(self, job_id, facts, ai=None):
        with self.get_db() as conn:
            conn.execute("UPDATE automated_filing_jobs SET facts_json=?, ai_json=? WHERE id=?",
                         (json.dumps(facts, ensure_ascii=False), json.dumps(ai or {}), job_id))
            conn.commit()

    async def scan_ready_execution(self, **extra_facts):
        number = "（2025）粤0101民初1234号"
        docx(self.root / "执行申请书.docx", "申请执行人：示例公司", "执行请求：支付示例款项", "事实与理由：示例生效判决。")
        docx(self.root / "民事判决书.docx", "示例人民法院", "民事判决书", number)
        job = await self.scan(filing_kind="execution")
        self.save_facts(job["id"], {
            **job["facts"], "court_name": "示例人民法院", "basis_type": "民商", "basis_number": number,
            "representation_mode": "lawyer_agent", "request": "支付示例款项",
            "target_types": "金钱给付", "monetary_amount": "120.50",
            "applicants": [{"name": "示例公司", "identity_type": "legal_entity", "document_number": "FIXTURE-A",
                            "address": "示例地址甲", "nationality": "中国", "mobile": ""}],
            "respondents": [{"name": "示例被执行人公司", "identity_type": "legal_entity", "document_number": "FIXTURE-B",
                             "address": "示例地址乙", "nationality": "中国", "mobile": "13800000009"}],
            "agents": [{"name": "示例代理人", "document_number": "FIXTURE-ID", "practice_number": "FIXTURE-LAW",
                        "law_firm": "示例律所", "mobile": "13800000001", "address": "示例律师地址"}],
            **extra_facts,
        })
        return self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}")](job["id"])

    def test_execution_run_is_isolated_and_blocks_edits_while_running(self):
        from backend import execution_court

        async def scenario():
            job = await self.scan_ready_execution()
            started, release = asyncio.Event(), asyncio.Event()
            async def writer(facts, materials, state, api, upload, checkpoint, *, classify_document):
                await checkpoint({**state, 'phase': 'running', 'stage': 'basis', 'message': '正在核对执行依据'})
                started.set()
                await release.wait()
                await checkpoint({**state, 'phase': 'complete', 'stage': 'complete', 'message': '草稿已写入'})
            run = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-run")]
            status = self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}/execution-run")]
            save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
            with patch.object(filing, '_active_account_id', return_value='anonymous'), patch.object(execution_court, 'run_execution_draft', writer):
                await run(job['id'], Request({'expected_revision': job['revision']}))
                await started.wait()
                current = await status(job['id'])
                self.assertEqual(current['facts']['execution_run']['stage'], 'basis')
                with self.assertRaises(HTTPException):
                    await save(job['id'], Request({'expected_revision': current['revision'], 'facts': {}}))
                release.set()
                await asyncio.sleep(0)
                self.assertEqual((await status(job['id']))['facts']['execution_run']['phase'], 'complete')
        asyncio.run(scenario())

    def test_saved_edit_invalidates_check_but_preserves_remote_record_until_update(self):
        from backend import execution_court

        async def scenario():
            saved = {"draft_id": "draft", "phase": "complete", "account_id": "anonymous", "court_id": "court"}
            job = await self.scan_ready_execution(execution_run=saved)
            base = "/api/automated-filing/jobs/{job_id}"
            save = self.app.routes[("POST", base + "/execution-save")]
            run = self.app.routes[("POST", base + "/execution-run")]
            check = self.app.routes[("GET", base + "/execution-official-check")]
            get = self.app.routes[("GET", base)]
            job_id = job["id"]
            await save(job_id, Request({"expected_revision": job["revision"], "facts": {"monetary_amount": "260.33"}}))
            updated = get(job_id)
            self.assertTrue(updated["facts"]["execution_local_changes"])
            self.assertEqual(updated["facts"]["execution_run"], saved)
            with self.assertRaisesRegex(HTTPException, "本地修改"):
                await check(job_id)

            async def writer(facts, materials, state, api, upload, checkpoint, **kwargs):
                self.assertEqual(facts["monetary_amount"], "260.33")
                self.assertEqual(state["draft_id"], "draft")
                await checkpoint({**state, "phase": "complete", "message": "草稿已更新"})

            with patch.object(filing, "_active_account_id", return_value="anonymous"), \
                    patch.object(execution_court, "run_execution_draft", writer), \
                    patch.object(filing, "automated_filing_api_call", new=AsyncMock(return_value={
                        "layy": {"id": "draft", "fyid": "court", "ajlx": execution_court.EXECUTION_CASE_TYPE}})):
                await run(job_id, Request({"expected_revision": updated["revision"]}))
                await asyncio.sleep(0)
                finished = get(job_id)
                self.assertEqual(finished["facts"]["execution_run"]["phase"], "complete")
                self.assertNotIn("execution_local_changes", finished["facts"])
                self.assertEqual((await check(job_id))["revision"], finished["revision"])

        asyncio.run(scenario())

    def test_replacing_execution_application_refreshes_automatic_values_and_surfaces_manual_conflicts(self):
        async def scenario():
            file = self.root / "执行申请书.docx"
            docx(file, "申请执行人：示例甲", "执行请求：支付100元", "事实与理由：依据示例判决。")
            self.answer = {"request": "支付100元", "monetary_amount": "100", "target_types": "金钱给付"}
            first = await self.scan(filing_kind="execution")
            first = await self.extract(first["id"])
            self.assertEqual(first["ai"]["automatic_values"]["request"], "支付100元")
            docx(file, "申请执行人：示例甲", "执行请求：支付2000元", "事实与理由：第二版。")
            self.answer.update(request="支付2000元", monetary_amount="2000")
            await self.scan(filing_kind="execution", job_id=first["id"], expected_revision=first["revision"])
            second = await self.extract(first["id"])
            self.assertEqual(second["facts"]["request"], "支付2000元")
            self.assertEqual(second["facts"]["monetary_amount"], "2000")
            self.assertNotIn("execution_conflicts", second["facts"])
            docx(file, "申请执行人：示例甲", "执行请求：支付30000元", "事实与理由：第三版。")
            self.answer.update(request="支付30000元", monetary_amount="30000")
            await self.scan(filing_kind="execution", job_id=first["id"], expected_revision=second["revision"],
                            facts={"monetary_amount": "28000"})
            third = await self.extract(first["id"])
            self.assertEqual(third["facts"]["monetary_amount"], "28000")
            self.assertEqual(third["facts"]["execution_conflicts"]["monetary_amount"]["suggested"], "30000")
            self.assertTrue(any(issue.get("conflict") for issue in third["execution_preflight"]))
            save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
            kept = await save(third["id"], Request({"expected_revision": third["revision"],
                              "facts": {"monetary_amount": "28000", "execution_conflicts_resolved": ["monetary_amount"]}}))
            self.assertNotIn("execution_conflicts", kept["facts"])
            rerun = await self.extract(first["id"])
            self.assertEqual(rerun["facts"]["monetary_amount"], "28000")
            self.assertNotIn("execution_conflicts", rerun["facts"])

        asyncio.run(scenario())

    def test_task_list_filters_by_source_namespace_before_limiting(self):
        jobs = self.app.routes[("GET", "/api/automated-filing/jobs")]
        with self.get_db() as conn:
            # A historical civil record has no kind in its facts. Both types may use the same folder.
            conn.executemany(
                "INSERT INTO automated_filing_jobs (folder_path,real_path,created_at,updated_at) "
                "VALUES (?,?,'2026-01-01','2026-01-01')",
                [("/same", "/same"), ("/same", "execution:/same")] +
                [("/case", f"execution:/case/{i}") for i in range(100)])
            conn.commit()
        civil = jobs(filing_kind="civil")["jobs"]
        self.assertEqual([(item["id"], item["facts"]["filing_kind"]) for item in civil], [(1, "civil")])
        execution = jobs(filing_kind="execution")["jobs"]
        self.assertEqual([item["id"] for item in execution], list(range(102, 2, -1)))
        self.assertTrue(all(item["facts"]["filing_kind"] == "execution" for item in execution))
        self.assertEqual(len(jobs()["jobs"]), 100)
        with self.assertRaises(filing.HTTPException):
            jobs(filing_kind="other")

    def test_execution_phone_is_defaulted_only_for_unambiguous_lawyer(self):
        with self.get_db() as conn:
            conn.execute("CREATE TABLE suohan_lawyers(name TEXT, phone TEXT)")
            conn.execute("INSERT INTO suohan_lawyers VALUES ('示例甲', '13800000004')")
            conn.commit()
        agent = {"name": "示例甲", "practice_number": "LAW-001"}
        job = asyncio.run(self.scan_ready_execution(agents=[agent]))
        self.assertEqual(job["facts"]["agents"][0]["mobile"], "13800000004")
        self.assertEqual(job["defaulted_agent_phones"], [0])
        party = {"name": "示例公司", "document_number": "919999000000000002", "identity_type": "legal_entity"}
        draft = {"id": "draft", "fyid": "court"}
        payload = filing._party_payload(party, "plaintiffs", draft, facts=job["facts"], execution=True)
        self.assertEqual(payload["fddbrsjhm"], "13800000004")
        get = self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}")]
        with self.get_db() as conn:
            conn.execute("INSERT INTO suohan_lawyers VALUES ('示例甲', '13800000005')")
            conn.commit()
        self.assertFalse(get(job["id"])["facts"]["agents"][0].get("mobile"))
        payload = filing._party_payload(party, "plaintiffs", draft, facts=get(job["id"])["facts"], execution=True)
        self.assertFalse(payload["fddbrsjhm"])
        with self.get_db() as conn:
            conn.execute("INSERT INTO automated_filing_agent_profiles(name,practice_number,mobile,updated_at) VALUES (?,?,?,?)",
                         ("示例甲", "LAW-002", "13800000006", "2026-01-01"))
            conn.commit()
        self.assertFalse(get(job["id"])["facts"]["agents"][0].get("mobile"))

    def test_execution_case_name_suggestion_does_not_become_an_explicit_edit(self):
        docx(self.root / "执行申请书.docx", "申请执行人：示例甲", "被执行人：示例乙")
        job = asyncio.run(self.scan(filing_kind="execution"))
        save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
        job = asyncio.run(save(job["id"], Request({
            "expected_revision": job["revision"],
            "facts": {"applicants": [{"name": "示例甲"}], "respondents": [{"name": "示例乙"}]},
        })))
        self.assertEqual(job["suggested_case_name"], "示例甲与示例乙首次执行一案")
        self.assertNotIn("case_name", job["facts"])
        custom = "律师核对的示例名称"
        job = asyncio.run(save(job["id"], Request({"expected_revision": job["revision"], "facts": {"case_name": custom}})))
        rescanned = asyncio.run(self.scan(filing_kind="execution", job_id=job["id"], expected_revision=job["revision"]))
        self.assertEqual(rescanned["facts"]["case_name"], custom)
        self.assertEqual(rescanned["suggested_case_name"], "示例甲与示例乙首次执行一案")

    def test_execution_classifies_against_portal_labels_and_reports_field_issues(self):
        from backend import execution_court

        async def scenario():
            job = await self.scan_ready_execution()
            start = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-run")]
            status = self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}/execution-run")]
            issue = {"field": "legal_representative", "role": "applicants", "index": 0,
                     "message": "申请执行人 1 法定代表人的证件未匹配官网选项"}
            material = ["材料中的证件称呼"]
            options = ["居民身份证", "港澳居民来往内地通行证"]

            async def writer(facts, materials, state, api, upload, checkpoint, *, classify_document):
                choice = await classify_document(material, options)
                if choice is None:
                    raise HTTPException(422, {"message": issue["message"], "issues": [issue]})
                await checkpoint({**state, "phase": "complete", "message": "草稿已写入"})

            async def status_after_run(current):
                await start(current["id"], Request({"expected_revision": current["revision"]}))
                async def wait_until_finished():
                    while True:
                        finished = await status(current["id"])
                        if finished["facts"]["execution_run"]["phase"] != "running":
                            return finished
                        await asyncio.sleep(0)
                return await asyncio.wait_for(wait_until_finished(), timeout=2)

            with patch.object(filing, "_active_account_id", return_value="anonymous"), \
                 patch.object(execution_court, "run_execution_draft", writer):
                self.answer = {"candidate": 0, "option": 4}
                failed = await status_after_run(job)
                self.assertEqual(failed["facts"]["execution_run"]["issues"], [issue])
                self.assertEqual(failed["execution_preflight"], [])
                self.assertEqual(json.loads(self.messages[1]["content"]),
                                 {"材料证件类型": material, "官网证件类型": options})
                self.answer = {"candidate": 0, "option": 1}
                completed = await status_after_run(failed)
                self.assertEqual(completed["facts"]["execution_run"]["phase"], "complete")
                self.assertNotIn("issues", completed["facts"]["execution_run"])

        asyncio.run(scenario())

    def test_execution_run_preflight_does_not_mutate_job_until_fields_are_valid(self):
        from backend import execution_court

        async def scenario():
            job = await self.scan_ready_execution(basis_type="", basis_document_number="（2026）粤01行终678号")
            route_root = "/api/automated-filing/jobs/{job_id}"
            start = self.app.routes[("POST", route_root + "/execution-run")]
            save = self.app.routes[("POST", route_root + "/execution-save")]
            detail = self.app.routes[("GET", route_root)]
            writer = AsyncMock()
            with patch.object(filing, "_active_account_id", return_value="anonymous"), \
                 patch.object(execution_court, "run_execution_draft", writer):
                for _ in range(2):
                    with self.assertRaises(HTTPException) as caught:
                        await start(job["id"], Request({"expected_revision": job["revision"]}))
                    self.assertEqual(caught.exception.status_code, 422)
                    self.assertEqual([item["field"] for item in caught.exception.detail["issues"]], ["basis_type"])
                blocked = detail(job["id"])
                self.assertEqual((blocked["revision"], blocked["events"]), (job["revision"], job["events"]))
                writer.assert_not_awaited()
                corrected = await save(job["id"], Request({"expected_revision": job["revision"], "facts": {
                    "basis_document_number": "（2026）粤01民终901号",
                }}))
                self.assertEqual(corrected["execution_preflight"], [])
                self.assertEqual(corrected["facts"]["basis_type"], "民商")
                await start(job["id"], Request({"expected_revision": corrected["revision"]}))
                await asyncio.sleep(0)
                writer.assert_awaited_once()
                self.assertEqual(writer.await_args.args[0]["basis_type"], "民商")

        asyncio.run(scenario())

    def test_legacy_reason_stays_visible_but_needs_explicit_review_before_writing(self):
        async def scenario():
            job = await self.scan_ready_execution()
            reason = "此前保存的示例执行理由。"
            legacy = {key: value for key, value in job["facts"].items() if not key.startswith("execution_reason")}
            self.save_facts(job["id"], {**legacy, "execution_reason": reason})
            (self.root / "执行申请书.docx").unlink()
            base = "/api/automated-filing/jobs/{job_id}"
            detail = self.app.routes[("GET", base)]
            save = self.app.routes[("POST", base + "/execution-save")]
            view = detail(job["id"])
            self.assertNotIn("execution_reason", view["facts"])
            self.assertEqual(view["facts"]["execution_reason_legacy_draft"], reason)
            self.assertTrue(any(issue["field"] == "execution_reason" for issue in view["execution_preflight"]))
            updated = await save(job["id"], Request({"expected_revision": view["revision"], "facts": {
                "execution_reason": reason,
            }}))
            self.assertNotIn("execution_reason", updated["facts"])
            self.assertEqual(updated["facts"]["execution_reason_legacy_draft"], reason)
            reviewed = await save(job["id"], Request({"expected_revision": updated["revision"], "facts": {
                "execution_reason": reason, "execution_reason_reviewed": True,
            }}))
            self.assertEqual(reviewed["facts"]["execution_reason"], reason)
            self.assertTrue(reviewed["facts"]["execution_reason_manually_edited"])

        asyncio.run(scenario())

    def test_execution_start_does_not_bind_an_account_switched_during_preflight(self):
        from backend import execution_court

        async def scenario():
            job = await self.scan_ready_execution()
            base = "/api/automated-filing/jobs/{job_id}"
            start = self.app.routes[("POST", base + "/execution-run")]
            detail = self.app.routes[("GET", base)]
            writer = AsyncMock()
            with patch.object(filing, "_active_account_id", side_effect=["original", "changed"]), \
                 patch.object(execution_court, "run_execution_draft", writer):
                with self.assertRaises(HTTPException) as caught:
                    await start(job["id"], Request({"expected_revision": job["revision"]}))
            self.assertEqual(caught.exception.status_code, 409)
            self.assertIn("账号在准备期间已切换", caught.exception.detail)
            self.assertEqual(detail(job["id"])["revision"], job["revision"])
            writer.assert_not_awaited()

        asyncio.run(scenario())

    def test_execution_payment_reading_blocks_parallel_recognition_and_draft_write(self):
        from backend import execution_filing

        async def scenario():
            job = await self.scan_ready_execution()
            base = "/api/automated-filing/jobs/{job_id}"
            extract = self.app.routes[("POST", base + "/ai-extract")]
            start = self.app.routes[("POST", base + "/execution-run")]
            request = Request({"execution_payment_only": True, "expected_revision": job["revision"]})
            started, release = asyncio.Event(), asyncio.Event()

            async def recognize(*args):
                started.set()
                await release.wait()
                return job

            with patch.object(execution_filing, "recognize_execution_payment", recognize), \
                 patch.object(filing, "_active_account_id", return_value="anonymous"):
                pending = asyncio.create_task(extract(job["id"], request))
                await asyncio.wait_for(started.wait(), timeout=1)
                try:
                    for route, body in ((extract, None), (extract, request), (start, request)):
                        with self.subTest(route=route.__name__, payment_only=bool(body)), self.assertRaises(HTTPException) as caught:
                            await route(job["id"], body)
                        self.assertEqual(caught.exception.status_code, 409)
                        self.assertIn("正在识别本案材料", caught.exception.detail)
                finally:
                    release.set()
                    await pending
                self.assertEqual(await extract(job["id"], request), job)

        asyncio.run(scenario())

    def test_execution_defaults_only_empty_contacts_from_one_saved_pair(self):
        from backend import execution_court

        pair = {"mobile": "13800000000", "address": "示例送达地址"}
        base = "/api/automated-filing"
        references = self.app.routes[("GET", f"{base}/reference-data")]
        save_contact = self.app.routes[("POST", f"{base}/reference-data/service-contacts")]
        save = self.app.routes[("POST", f"{base}/jobs/{{job_id}}/execution-save")]
        run = self.app.routes[("POST", f"{base}/jobs/{{job_id}}/execution-run")]
        detail = self.app.routes[("GET", f"{base}/jobs/{{job_id}}")]

        async def scenario():
            empty = {"mobile": "", "address": ""}
            partial = {"mobile": "13800000001", "address": ""}
            job = await self.scan_ready_execution(service_contact=empty,
                                                  execution_run={"draft_id": "example-draft", "phase": "complete"})
            applicants = job["facts"]["applicants"]
            await save_contact(Request(pair))
            self.assertEqual(references()["execution_default_service_contact"], pair)
            self.assertEqual(detail(job["id"])["facts"]["service_contact"], empty)

            async def verify_after_run(expected):
                completed = asyncio.Event()

                async def writer(facts, materials, state, api, upload, checkpoint, *, classify_document):
                    self.assertEqual(facts["service_contact"], expected)
                    self.assertEqual(facts["applicants"], applicants)
                    self.assertEqual(state["draft_id"], "example-draft")
                    await checkpoint({**state, "phase": "complete"})
                    completed.set()

                current = detail(job["id"])
                with patch.object(filing, "_active_account_id", return_value="anonymous"), \
                     patch.object(execution_court, "run_execution_draft", writer):
                    await run(job["id"], Request({"expected_revision": current["revision"]}))
                    await asyncio.wait_for(completed.wait(), timeout=2)
                return detail(job["id"])

            current = await verify_after_run(pair)
            self.assertEqual(current["facts"]["service_contact"], pair)
            await save(job["id"], Request({"expected_revision": current["revision"],
                                          "facts": {"service_contact": partial}}))
            current = await verify_after_run(partial)
            # An exact match on one side can fill its unique counterpart.
            await save(job["id"], Request({"expected_revision": current["revision"],
                                          "facts": {"service_contact": {"address": pair["address"]}}}))
            current = await verify_after_run(pair)
            await save_contact(Request({"mobile": pair["mobile"], "address": "另一处送达地址"}))
            self.assertIsNone(references()["execution_default_service_contact"])
            await save(job["id"], Request({"expected_revision": current["revision"],
                                          "facts": {"service_contact": empty}}))
            current = await verify_after_run(empty)
            ambiguous = {"mobile": pair["mobile"], "address": ""}
            await save(job["id"], Request({"expected_revision": current["revision"],
                                          "facts": {"service_contact": ambiguous}}))
            await verify_after_run(ambiguous)
            await save_contact(Request({"mobile": "13800000002", "address": "示例乙地"}))
            with self.get_db() as conn:
                self.assertEqual(filing._execution_default_service_contact(conn, {"mobile": "13800000002"}),
                                 {"mobile": "13800000002", "address": "示例乙地"})

        asyncio.run(scenario())

    def test_execution_checkpoint_survives_service_restart(self):
        from backend import execution_court

        checkpoint_keys = {
            "draft_id": "example-draft",
            "stage": "materials",
            "uploaded": [{"slot": "执行申请书", "name": "example.pdf", "size": 128, "mtime_ns": 500}],
        }

        async def first_process():
            job = await self.scan_ready_execution()
            saved = asyncio.Event()

            async def writer(facts, materials, state, api, upload, checkpoint, *, classify_document):
                await checkpoint({**state, **checkpoint_keys})
                saved.set()
                await asyncio.Future()

            run = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-run")]
            with patch.object(filing, "_active_account_id", return_value="anonymous"), patch.object(execution_court, "run_execution_draft", writer):
                await run(job["id"], Request({"expected_revision": job["revision"]}))
                await saved.wait()
                return job["id"]

        job_id = asyncio.run(first_process())
        self.app = App()
        filing.register_automated_filing_routes(self.app, self.get_db, parse_file=self.parser, call_ai=self.ai)

        async def second_process():
            complete = asyncio.Event()

            async def writer(facts, materials, state, api, upload, checkpoint, *, classify_document):
                self.assertEqual({key: state[key] for key in checkpoint_keys}, checkpoint_keys)
                await checkpoint({**state, "phase": "complete"})
                complete.set()

            status = self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}/execution-run")]
            run = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-run")]
            current = await status(job_id)
            self.assertEqual(current["status"], "execution_failed")
            self.assertEqual({key: current["facts"]["execution_run"][key] for key in checkpoint_keys}, checkpoint_keys)
            with patch.object(filing, "_active_account_id", return_value="anonymous"), patch.object(execution_court, "run_execution_draft", writer):
                await run(job_id, Request({"expected_revision": current["revision"]}))
                await asyncio.wait_for(complete.wait(), 1)
            self.assertEqual((await status(job_id))["status"], "execution_complete")

        asyncio.run(second_process())

    def test_execution_preview_does_not_modify_civil_job_or_access_court(self):
        docx(self.root / "民事起诉状.docx", "原告：示例企业")
        job = asyncio.run(self.scan())
        docx(self.root / "执行申请书.docx", "申请执行人：示例企业", "被执行人：示例个人", "执行请求：支付款项。", "事实和理由：略。")
        outside = Path(self.temp.name) / "外部判决书.pdf"
        outside.write_bytes(b"outside")
        (self.root / "不应读取.pdf").symlink_to(outside)
        with self.get_db() as conn:
            before = tuple(conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job["id"],)).fetchone())
        route = self.app.routes[("POST", "/api/automated-filing/execution-preview")]
        with patch.object(filing, "automated_filing_api_call", side_effect=AssertionError("unexpected court call")):
            result = asyncio.run(route(Request({"folder_path": str(self.root)})))
        self.assertEqual(result["facts"]["applicants"], ["示例企业"])
        self.assertEqual(result["facts"]["respondents"], ["示例个人"])
        self.assertEqual(result["facts"]["request"], "支付款项。")
        self.assertNotIn("不应读取.pdf", [item["name"] for item in result["materials"]])
        with self.get_db() as conn:
            after = tuple(conn.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job["id"],)).fetchone())
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM automated_filing_jobs").fetchone()[0], 1)
        self.assertEqual(before, after)
        with self.assertRaises(HTTPException):
            asyncio.run(route(Request({"folder_path": ""})))

    def test_execution_task_is_isolated_and_cannot_call_civil_court(self):
        docx(self.root / "执行申请书.docx", "申请执行人：示例甲", "被执行人：示例乙")
        civil = asyncio.run(self.scan())
        execution = asyncio.run(self.scan(filing_kind="execution"))
        self.assertNotEqual(civil['id'], execution['id'])
        self.assertEqual(execution['facts']['filing_kind'], 'execution')
        save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
        result = asyncio.run(save(execution['id'], Request({'expected_revision': execution['revision'], 'facts': {'filing_kind': 'civil', 'basis_type': '民商', 'execution_reason': '示例理由', 'monetary_amount': '120.50', 'basis_document_number': '示例文号', 'representation_mode': 'lawyer_agent', 'service_contact': {'mobile': '13800000000', 'address': '示例送达地址'}}})))
        self.assertEqual(result['facts']['filing_kind'], 'execution')
        self.assertEqual(result['facts']['basis_type'], '民商')
        self.assertEqual(result['facts']['monetary_amount'], '120.50')
        self.assertEqual(result['facts']['basis_document_number'], '示例文号')
        self.assertEqual(result['facts']['representation_mode'], 'lawyer_agent')
        self.assertEqual(result['facts']['service_contact']['address'], '示例送达地址')
        result = asyncio.run(save(execution['id'], Request({'expected_revision': result['revision'], 'facts': {'agents': [{'name':'示例律师'}, {'name':'', 'practice_number':'待核对号码'}]}})))
        self.assertEqual(result['facts']['agents'][1]['practice_number'], '待核对号码')
        with self.assertRaises(HTTPException):
            asyncio.run(save(execution['id'], Request({'expected_revision': execution['revision'], 'facts': {'basis_type': '过时数据'}})))
        refreshed = asyncio.run(self.scan(filing_kind='execution', job_id=execution['id'], expected_revision=result['revision'], facts={'request':'示例请求', 'execution_reason':'修订理由', 'filing_kind':'civil'}, materials=[{'path': execution['materials'][0]['path'], 'selected': False}]))
        self.assertEqual(refreshed['facts']['request'], '示例请求')
        self.assertEqual(refreshed['facts']['execution_reason'], '修订理由')
        self.assertEqual(refreshed['facts']['service_contact']['mobile'], '13800000000')
        self.assertEqual(refreshed['facts']['filing_kind'], 'execution')
        self.assertFalse(refreshed['materials'][0]['selected'])
        with patch.object(filing, '_active_account_id', return_value='anonymous'), patch.object(filing, 'automated_filing_api_call', side_effect=AssertionError('court call')):
            for path in ('create-draft', 'basic-info', 'ocr', 'parties', 'agent', 'materials', 'service-address'):
                route = self.app.routes[("POST", f"/api/automated-filing/jobs/{{job_id}}/api-execute/{path}")]
                with self.subTest(path=path), self.assertRaises(HTTPException):
                    asyncio.run(route(execution['id']))
            with self.assertRaises(HTTPException):
                asyncio.run(self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}/official-check")](execution['id']))

    def test_execution_scan_uses_vision_and_does_not_fallback_to_ocr_on_failure(self):
        from PIL import Image
        Image.new('RGB', (30, 30), 'white').save(self.root / '执行申请书.png')
        with patch('backend.execution_filing._execution_local_page_text', return_value={}):
            job = asyncio.run(self.scan(filing_kind='execution'))
        self.answer = {'court_name': '示例法院', 'execution_reason': '示例执行理由', 'target_types': '金钱给付', 'monetary_amount': '120.50', 'applicants': [{'name': '示例甲'}]}
        async def read_pages(files, model, call_ai):
            self.assertEqual(files[0]['visual_pages'], [0])
            return [{'chunk_text': '申请执行人：示例甲\n事实与理由：原件中的完整执行理由。\n此致\n示例法院'}]
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', side_effect=read_pages), \
             patch.object(filing, '_local_ocr_text', side_effect=AssertionError('unexpected OCR')):
            result = asyncio.run(self.extract(job['id']))
        self.assertEqual(result['facts']['applicants'][0]['name'], '示例甲')
        self.assertEqual(result['facts']['execution_reason'], '原件中的完整执行理由。')
        self.assertEqual(result['ai']['field_sources']['execution_reason']['read_method'], 'page_transcription')
        self.assertEqual(result['facts']['monetary_amount'], '120.50')
        self.assertEqual(result['ai']['vision_documents'], ['执行申请书.png'])
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', new=AsyncMock(side_effect=HTTPException(502, 'vision failed'))), \
             patch.object(filing, '_local_ocr_text', side_effect=AssertionError('unexpected OCR')):
            with self.assertRaises(HTTPException):
                asyncio.run(self.extract(job['id']))

    def test_execution_searchable_scan_uses_page_image_and_keeps_other_native_pages(self):
        from PIL import Image
        from backend.file_vision import read_visual_pages

        image_path = Path(self.temp.name) / "page-scan.png"
        Image.new("RGB", (40, 40), "white").save(image_path)
        with fitz.open() as pdf:
            native_page = pdf.new_page()
            for row in range(12):
                native_page.insert_text((50, 40 + row * 14), "Usable native text from the original filing.")
            native_page.insert_image(fitz.Rect(50, 220, 80, 250), filename=str(image_path))
            scanned_page = pdf.new_page()
            scanned_page.insert_image(scanned_page.rect, filename=str(image_path))
            for row in range(12):
                scanned_page.insert_text((50, 40 + row * 14), "STALE SEARCH LAYER FROM SCANNED FILING.", render_mode=3)
            pdf.save(self.root / "执行申请书.pdf")
        job = asyncio.run(self.scan(filing_kind="execution"))
        seen_pages = []

        async def read_images(files, model, _):
            seen_pages.extend(files[0]["visual_pages"])

            async def configured_model(selected_model, messages):
                self.assertEqual(selected_model, "deepseek-flash")
                image_message = messages[-1]["content"][-1]
                self.assertTrue(image_message["image_url"]["url"].startswith("data:image/jpeg;base64,"))
                return "事实与理由：来自扫描原页的示例事实。", "", selected_model

            return await read_visual_pages(files, model, configured_model)

        with patch("backend.ai_config.effective_purpose_model", return_value="deepseek-flash"), \
             patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
             patch("backend.file_vision.read_visual_pages", side_effect=read_images), \
             patch.object(filing, "_local_ocr_text", side_effect=AssertionError("unexpected OCR")):
            result = asyncio.run(self.extract(job["id"]))
        self.assertEqual(seen_pages, [1])
        self.assertIn("Usable native text", self.messages[1]["content"])
        self.assertNotIn("STALE SEARCH LAYER", self.messages[1]["content"])
        self.assertEqual(result["facts"]["execution_reason"], "来自扫描原页的示例事实。")
        self.assertEqual(result["ai"]["vision_documents"], ["执行申请书.pdf"])

    def test_execution_recognition_previews_grounded_fields_while_ai_is_pending(self):
        number = "（2026）粤01民终123号"
        docx(self.root / "执行申请书.docx", "申请执行人：示例公司", "执行请求：支付示例款项。",
             "事实与理由：示例判决已经生效。", "此致", "材料中的示例人民法院",
             f"执行依据文书文号：{number}")

        async def scenario():
            job = await self.scan(filing_kind="execution")
            self.save_facts(job["id"], {"filing_kind": "execution", "court_name": "律师已核对的示例人民法院"})
            started, release = asyncio.Event(), asyncio.Event()

            async def ai(model, messages):
                started.set()
                await release.wait()
                return json.dumps({"court_name": "材料中的示例人民法院"}, ensure_ascii=False)

            app = App()
            filing.register_automated_filing_routes(app, self.get_db, parse_file=self.parser, call_ai=ai)
            get_job = app.routes[("GET", "/api/automated-filing/jobs/{job_id}")]
            recognize = app.routes[("POST", "/api/automated-filing/jobs/{job_id}/ai-extract")]
            with patch("backend.ai_config.effective_purpose_model", return_value="example-model"), \
                 patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=False)):
                pending = asyncio.create_task(recognize(job["id"]))
                try:
                    await asyncio.wait_for(started.wait(), 5)
                    current = get_job(job["id"])
                    progress = current["execution_recognition"]
                    self.assertEqual(progress["stage"], "fields")
                    self.assertEqual(progress["preview_revision"], current["revision"])
                    self.assertEqual(progress["preview"]["request"], "支付示例款项。")
                    self.assertEqual(progress["preview"]["basis_document_number"], number)
                    self.assertEqual(progress["preview"]["execution_reason"], "示例判决已经生效。")
                    self.assertNotIn("court_name", progress["preview"])
                    self.assertNotIn("request", current["facts"])
                finally:
                    release.set()
                await pending
            finalized = get_job(job["id"])
            self.assertNotIn("execution_recognition", finalized)
            self.assertEqual(finalized["facts"]["request"], "支付示例款项。")
            self.assertEqual(finalized["facts"]["court_name"], "律师已核对的示例人民法院")

        asyncio.run(scenario())

    def test_execution_reason_recovers_untruncated_application_and_preserves_local_edit(self):
        source = self.root / '强制执行申请书.docx'
        first = '示例事实。' * 1450
        last = '最后一段包含原申请列出的付款条件和金额。'
        original = first + '\n' + last
        docx(source, '强制执行申请书', '申请执行人：示例甲', '二、事实及理由：', first, last, '此致', '示例法院')
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.assertEqual(job['facts']['execution_reason'], original)
        old_facts = {key: value for key, value in job['facts'].items() if not key.startswith('execution_reason')}
        self.save_facts(job['id'], {**old_facts, 'execution_reason': '旧模型摘要'})
        recovered = self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}")](job["id"])
        self.assertEqual(recovered['facts']['execution_reason'], original)
        self.answer = {'court_name': '示例法院', 'execution_reason': '模型摘要'}
        result = asyncio.run(self.extract(job['id']))
        self.assertEqual(result['facts']['execution_reason'], original)
        self.assertEqual(result['ai']['field_sources']['execution_reason']['document'], source.name)
        self.assertNotIn(last, self.messages[1]['content'])
        save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
        draft = asyncio.run(save(job["id"], Request({"expected_revision": result["revision"], "facts": {"execution_reason": "律师核对后的完整原文"}})))
        self.assertNotIn('execution_reason_source', draft['facts'])
        again = asyncio.run(self.extract(job['id']))
        self.assertEqual(again['facts']['execution_reason'], '律师核对后的完整原文')
        self.assertNotIn('execution_reason', again['ai']['field_sources'])

    def test_execution_reason_refuses_conflicting_selected_versions(self):
        docx(self.root / '执行申请书-草稿.docx', '事实与理由：示例草稿。')
        docx(self.root / '执行申请书-签章.docx', '事实与理由：示例签章原文。')
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.assertNotIn('execution_reason', job['facts'])
        self.assertIn('不一致', job['facts']['execution_reason_issue'])
        save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
        draft = next(item for item in job['materials'] if item['name'] == '执行申请书-草稿.docx')
        result = asyncio.run(save(job['id'], Request({"expected_revision": job["revision"],
                                                     "materials": [{"path": draft["path"], "selected": False}]})))
        self.assertEqual(result['facts']['execution_reason'], '示例签章原文。')

    def test_execution_reason_refuses_incomplete_visual_pages(self):
        from PIL import Image

        image = self.root / '强制执行申请书.png'
        Image.new('RGB', (30, 30), 'white').save(image)
        with patch('backend.execution_filing._execution_local_page_text', return_value={}):
            job = asyncio.run(self.scan(filing_kind='execution'))
        self.answer = {'court_name': '示例法院', 'execution_reason': '模型摘要'}
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', new=AsyncMock(return_value=[
                 {'chunk_text': '事实与理由：原文［无法辨认］。\n此致\n示例法院'}])):
            result = asyncio.run(self.extract(job['id']))
        self.assertNotIn('execution_reason', result['facts'])
        self.assertIn('未能在', result['facts']['execution_reason_issue'])

    def test_execution_prose_keeps_last_lines_in_order_beside_a_tall_seal(self):
        from backend.execution_filing import _execution_reason_section
        cells = [
            (.12, .10, .20, .02, '事实与理由：'),
            (.18, .14, .68, .02, '示例第一段。'),
            (.12, .17, .40, .02, '仍属第一段。'),
            (.18, .21, .68, .02, '现申请依法'),
            (.12, .24, .42, .03, '执行。'),
            (.45, .27, .22, .09, '［无法辨认］'),
            (.18, .28, .06, .02, '此致'),
            (.12, .31, .24, .02, '示例人民法院'),
        ]
        data = {"items": [dict(x=x, y=y, width=w, height=h, text=t) for x, y, w, h, t in reversed(cells)]}
        output = subprocess.CompletedProcess([], 0, stdout=json.dumps(data).encode())
        with patch.object(filing_documents, '_VISION_OCR_BIN', sys.executable), patch.object(filing_documents, 'run_desktop', return_value=output):
            text = filing_documents._vision_ocr_text(b'fixture', prose=True)
        self.assertEqual(_execution_reason_section(text)[0], '示例第一段。仍属第一段。\n现申请依法执行。')

    def test_execution_recovers_previous_failed_scan_without_changing_reviewed_input(self):
        from PIL import Image
        path = self.root / "01 强制执行申请书.pdf"
        page = Image.new("RGB", (100, 100), "white")
        page.save(path, save_all=True, append_images=[page])
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=True)):
            job = asyncio.run(self.scan(filing_kind="execution"))
        issue = f"未能在「{path.name}」定位完整的「事实与理由」，请核对原件"
        facts = {**job['facts'], 'execution_reason_issue': issue, 'basis_type': '仲裁', 'basis_type_inferred': True,
                 'basis_issuer': '广州仲裁委员会', 'basis_document_number': '（2025）穗仲案字第0017号'}
        self.save_facts(job['id'], facts, {'review_notes': [issue, '保留其余提示']})
        get = self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}")]
        save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
        body = "示例裁决已生效。\n义务尚未履行。\n依法申请执行。"
        with patch.object(filing, '_local_ocr_text', side_effect=['请求事项：支付示例款项。', '事实与理由：\n未读到结尾。']):
            self.assertNotIn("execution_reason", get(job["id"])["facts"])
        with patch.object(filing, '_local_ocr_text', side_effect=lambda p, pages, **kw:
                          "请求事项：支付示例款项。" if pages == [1] else f"示例页眉\n事实与理由：\n{body}\n此致\n示例法院\n［无法辨认］"):
            recovered = get(job["id"])
            self.assertEqual(recovered["facts"]["basis_type"], "国内仲裁")
            self.assertEqual(recovered["facts"]["execution_reason"], body)
            self.assertEqual(recovered["facts"]["execution_reason_source"]["read_method"], "local_ocr")
            self.assertFalse(any(i["field"] in ("basis_type", "basis_number", "execution_reason")
                                 for i in recovered["execution_preflight"]))
            self.assertEqual(recovered["ai"]["review_notes"], ["保留其余提示"])
            saved = asyncio.run(save(job["id"], Request({"expected_revision": recovered["revision"],
                                                         "facts": {"basis_type": "国内仲裁", "execution_reason": body}})))
        self.assertNotIn("execution_reason_manually_edited", saved["facts"])
        self.assertTrue(saved["facts"]["basis_type_inferred"])
        with patch.object(filing, "_local_ocr_text", side_effect=AssertionError("unnecessary OCR")):
            self.assertEqual(get(job["id"])["facts"]["execution_reason"], body)
            manual = asyncio.run(save(job["id"], Request({"expected_revision": saved["revision"],
                                                         "facts": {"execution_reason": "已手工核对。"}})))
            self.assertEqual(manual["facts"]["execution_reason"], "已手工核对。")
        self.assertIsNone(self.messages)

    def test_execution_visual_award_transcription_keeps_only_complete_application_section(self):
        from PIL import Image
        path = self.root / "01 强制执行申请书.pdf"
        page = Image.new("RGB", (100, 100), "white")
        page.save(path, save_all=True, append_images=[page])
        number = "（2025）穗仲案字第0017号"
        body = f"广州仲裁委员会于2025年1月1日作出{number}《仲裁裁决书》。\n\n未履行。\n\n现申请执行。"
        self.answer = {"court_name": "示例法院", "basis_document_number": number,
                       "basis_type": "民商", "execution_reason": "不要采用概述"}
        pages = [{"chunk_text": "强制执行申请书\n请求事项：给付。\n第 1 页"},
                 {"chunk_text": f"示例律师事务所\nEXAMPLE LAW FIRM\n## **事实与理由：**\n{body}\n**此致**\n示例法院\n印章［无法辨认］"}]
        with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
             patch("backend.file_vision.read_visual_pages", new=AsyncMock(return_value=pages)), \
             patch.object(filing, "_local_ocr_text", side_effect=AssertionError("unnecessary OCR")):
            job = asyncio.run(self.scan(filing_kind="execution"))
            result = asyncio.run(self.extract(job["id"]))
        self.assertEqual(result["facts"]["basis_type"], "国内仲裁")
        self.assertEqual(result["facts"]["basis_issuer"], "广州仲裁委员会")
        self.assertEqual(result["facts"]["request"], "给付。")
        self.assertEqual(result["facts"]["execution_reason"], body)
        self.assertNotIn("execution_reason_issue", result["facts"])
        self.assertEqual(result["ai"]["field_sources"]["execution_reason"]["document"], path.name)

    def test_completed_visual_scan_retries_a_missing_heading_only(self):
        from PIL import Image
        path = self.root / "执行申请书.pdf"
        Image.new("RGB", (50, 50), "white").save(path)
        visual = AsyncMock(return_value=[{"chunk_text": "请求事项：示例。\n转写漏掉标题。\n此致"}])
        text = "事实与理由：本机从原页读取的完整原文。\n此致\n示例法院"
        with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
             patch("backend.file_vision.read_visual_pages", new=visual), \
             patch.object(filing, "_local_ocr_text", return_value=text) as local:
            job = asyncio.run(self.scan(filing_kind="execution"))
            result = asyncio.run(self.extract(job["id"]))
            self.assertEqual(result["facts"]["execution_reason"], "本机从原页读取的完整原文。")
            self.assertEqual(result["ai"]["ocr_documents"], [path.name])
            local.assert_called_once_with(path.resolve(), [1], prose=True)
            local.reset_mock()
            for bad in ("事实与理由：原文［无法辨认］。\n此致", "事实与理由：甲。\n事实与理由：乙。"):
                visual.return_value = [{"chunk_text": bad}]
                invalid = asyncio.run(self.extract(job["id"]))
                self.assertNotIn("execution_reason", invalid["facts"])
                self.assertIn("execution_reason_issue", invalid["facts"])
            local.assert_not_called()

    def test_execution_reason_with_text_only_model_scans_all_application_pages_locally(self):
        import fitz
        from PIL import Image

        bitmap = self.root / 'fixture-page.png'
        Image.new('RGB', (30, 30), 'white').save(bitmap)
        path = self.root / '强制执行申请书.pdf'
        with fitz.open() as document:
            for _ in range(2):
                page = document.new_page(width=100, height=100)
                page.insert_image(page.rect, filename=str(bitmap))
            document.save(path)
        bitmap.unlink()
        with patch('backend.execution_filing._execution_local_page_text', return_value={
            0: '强制执行申请书\n事实和理由：原件首页。',
            1: '原件次页。\n此致\n示例法院',
        }) as ocr:
            job = asyncio.run(self.scan(filing_kind='execution'))
            reloaded = self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}")](job["id"])
        ocr.assert_called_once_with(path.resolve(), [0, 1], application=True)
        self.assertEqual(reloaded['facts']['execution_reason'], '原件首页。\n\n原件次页。')
        self.assertEqual(reloaded['facts']['execution_reason_source']['document'], path.name)

    def test_visual_execution_scan_and_save_defer_image_reason_to_visual_recognition(self):
        from PIL import Image

        Image.new("RGB", (30, 30), "white").save(self.root / "执行申请书.png")
        original = "事实与理由：扫描原页的示例事实。\n此致\n示例法院"
        reading = AsyncMock(return_value=[{"chunk_text": original}])

        async def workflow():
            job = await self.scan(filing_kind="execution")
            save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
            job = await save(job["id"], Request({"expected_revision": job["revision"]}))
            refresh = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/reclassify-materials")]
            job = await refresh(job["id"], Request({"expected_revision": job["revision"]}))
            self.assertNotIn("execution_reason", job["facts"])
            self.assertIn("未完整读取", job["facts"]["execution_reason_issue"])
            reading.assert_not_awaited()
            return await self.extract(job["id"])

        with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
             patch("backend.file_vision.read_visual_pages", new=reading), \
             patch.object(filing, "_local_ocr_text", side_effect=AssertionError("unexpected OCR")):
            result = asyncio.run(workflow())
        reading.assert_awaited_once()
        self.assertEqual(result["facts"]["execution_reason"], "扫描原页的示例事实。")

    def test_execution_classifies_scanned_property_clues_and_preserves_review_choices(self):
        from PIL import Image
        docx(self.root / '执行申请书.docx', '申请执行人：示例甲')
        scan = self.root / '扫描_001.png'
        Image.new('RGB', (30, 30), 'white').save(scan)
        docx(self.root / '通知函.docx', '通知函', '请按时递交材料。')
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.assertEqual(next(m for m in job['materials'] if m['name'] == scan.name)['category'], 'other')
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', new=AsyncMock(return_value=[{
                 'chunk_text': '示例人民法院\n民事裁定书\n裁定如下：继续查封附件所列不动产。'}])):
            job = asyncio.run(self.extract(job['id']))
        materials = {m['name']: m for m in job['materials']}
        self.assertEqual(materials[scan.name]['category'], 'property_clues')
        self.assertEqual(materials['通知函.docx']['label'], '其他材料')
        self.assertNotIn(scan.name, self.messages[1]['content'])
        save = self.app.routes[('POST', '/api/automated-filing/jobs/{job_id}/execution-save')]
        saved = asyncio.run(save(job['id'], Request({'expected_revision': job['revision'], 'materials': [
            {'path': materials[scan.name]['path'], 'selected': False, 'official_slot': '其他材料'},
        ]})))
        refresh = self.app.routes[('POST', '/api/automated-filing/jobs/{job_id}/reclassify-materials')]
        with patch.object(filing, 'automated_filing_api_call', side_effect=AssertionError('unexpected court call')):
            with self.assertRaises(HTTPException) as stale:
                asyncio.run(refresh(job['id'], Request({'expected_revision': job['revision']})))
            self.assertEqual(stale.exception.status_code, 409)
            job = asyncio.run(refresh(job['id'], Request({'expected_revision': saved['revision']})))
        material = next(m for m in job['materials'] if m['name'] == scan.name)
        self.assertEqual(material['category'], 'property_clues')
        self.assertEqual(material['official_slot'], '其他材料')
        self.assertFalse(material['selected'])

    def test_edited_property_clue_survives_only_same_version_rescan(self):
        path = self.root / "续封裁定及清单.docx"
        docx(path, "财产清单", "示例账户")
        job = asyncio.run(self.scan(filing_kind="execution"))
        save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
        details = [dict(document_number="TEST1", content="示例银行，账号000001，已冻结30元。", pages="2")]
        item = dict(job["materials"][0], property_clues=details, property_respondents=["TEST1"], selected=True)
        saved = asyncio.run(save(job["id"], Request({"expected_revision": job["revision"], "materials": [item]})))
        refresh = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/reclassify-materials")]
        same = asyncio.run(refresh(job["id"], Request({"expected_revision": saved["revision"]})))
        self.assertEqual(same["materials"][0]["property_clues"], details)
        docx(path, "财产清单", "已换版，归属及账号另行核对")
        changed = asyncio.run(refresh(job["id"], Request({"expected_revision": same["revision"]})))
        self.assertNotIn("property_clues", changed["materials"][0])
        self.assertNotIn("property_respondents", changed["materials"][0])

    def test_property_vision_reads_each_page_before_long_judgments_and_keeps_literal_owners(self):
        from PIL import Image
        from backend.execution_court import execution_property_owner_evidence

        docx(self.root / "执行申请书.docx", "申请执行人：示例申请人")
        bitmap = Path(self.temp.name) / "sample-scan.png"
        Image.new("RGB", (30, 30), "white").save(bitmap)
        clue = self.root / "续封裁定及清单.pdf"
        for path, count in [(clue, 6), *[(self.root / f"民事判决书{index}.pdf", 8) for index in range(4)]]:
            with fitz.open() as pdf:
                for _ in range(count):
                    page = pdf.new_page(width=100, height=100)
                    page.insert_image(page.rect, filename=str(bitmap))
                pdf.save(path)
        respondents = [{"name": "示例被执行人甲", "document_number": "TEST1"}, {"name": "示例被执行人乙", "document_number": "TEST2"}]
        self.answer = {"court_name": "示例人民法院", "respondents": respondents}
        replies = {
            0: "民事裁定书\n裁定如下：继续冻结示例被执行人甲于示例银行甲支行开立的账号为0001的账户内存款100元。",
            3: "财产清单\n户名：示例被执行人乙，示例银行乙支行，账号0002，应冻结100元，已冻结20元。",
        }
        read_clue_pages = []
        fail_page = True

        async def fake_ai(model, messages):
            if isinstance(messages[-1]["content"], list):
                self.assertIn("逐字摘录", messages[0]["content"])
                self.assertIn("不转写整页", messages[0]["content"])
                page = messages[-1]["content"][0]["page"]
                return replies.get(page, "［本页无财产归属文字］"), "", model
            return await self.ai(model, messages)

        filing.register_automated_filing_routes(self.app, self.get_db, parse_file=lambda path: self.parser(path), call_ai=fake_ai)

        async def read_images(files, model, callback):
            if files[0]["path"] != clue.resolve():
                return [{"chunk_text": "示例判决页"} for _ in files[0]["visual_pages"]]
            page, = files[0]["visual_pages"]
            read_clue_pages.append(page)
            if fail_page and page == 3:
                raise HTTPException(502, "示例视觉失败")
            reply, _, _ = await callback(model, [
                {"role": "system", "content": "原页转写"},
                {"role": "user", "content": [{"page": page}]},
            ])
            return [{"chunk_text": reply}]

        job = asyncio.run(self.scan(filing_kind="execution"))
        with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
             patch("backend.file_vision.read_visual_pages", side_effect=read_images), \
             patch.object(filing, "_local_ocr_text", side_effect=AssertionError("unexpected OCR")):
            incomplete = asyncio.run(self.extract(job["id"]))
            self.assertEqual(read_clue_pages, list(range(6)))
            self.assertTrue(any(clue.name in note and "第 4 页" in note for note in incomplete["ai"]["review_notes"]))
            item = next(item for item in incomplete["materials"] if item["name"] == clue.name)
            self.assertFalse(item.get("property_owner_evidence"))
            fail_page = False
            read_clue_pages.clear()
            complete = asyncio.run(self.extract(job["id"]))
        self.assertEqual(read_clue_pages, list(range(6)))
        item = next(item for item in complete["materials"] if item["name"] == clue.name)
        expected_quotes = execution_property_owner_evidence("\n".join(replies.values()), respondents)
        self.assertEqual(len(expected_quotes), 2)
        self.assertEqual(item["property_owner_evidence"], expected_quotes)
        self.assertEqual([entry["document_number"] for entry in item["property_clues"]], ["TEST1", "TEST2"])
        self.assertIn("账号为0001", item["property_clues"][0]["content"])
        self.assertNotIn("0002", item["property_clues"][0]["content"])
        self.assertIn("应冻结100元，已冻结20元", item["property_clues"][1]["content"])
        self.assertNotIn(clue.name, self.messages[1]["content"])

    def test_execution_payment_uses_native_text_without_sending_bank_details_to_main_prompt(self):
        docx(self.root / "执行申请书.docx", "申请执行人：示例甲公司")
        docx(self.root / "附件一.docx", "户 名：示例甲公司", "银行账号：０００１ ０００２ ０００３",
             "开户网点：示例银行示例支行", "收款人手机号：13800000000")
        job = asyncio.run(self.scan(filing_kind="execution"))
        item = next(item for item in job["materials"] if item["name"] == "附件一.docx")
        self.assertEqual(item["category"], "payment_account_source")
        job = asyncio.run(self.extract(job["id"]))
        self.assertEqual(job["facts"]["payment_account"], {
            "holder": "示例甲公司", "account_number": "000100020003", "bank_name": "示例银行示例支行",
            "contact_phone": "13800000000", "confirmed": False, "source_name": "附件一.docx",
        })
        self.assertNotIn("附件一.docx", self.messages[1]["content"])
        self.assertNotIn("０００１", self.messages[1]["content"])

    def test_execution_payment_default_uses_matching_primary_agent_on_legacy_jobs(self):
        docx(self.root / "执行申请书.docx", "申请执行人：示例甲公司")
        job = asyncio.run(self.scan(filing_kind="execution"))
        with self.get_db() as conn:
            conn.executemany("INSERT INTO automated_filing_agent_profiles(name,mobile,updated_at) VALUES (?, ?, '')", [
                ("示例律师甲", "13800000012"), ("示例律师乙", "13800000013"),
            ])
            conn.commit()
        self.save_facts(job["id"], {**job["facts"], "agents": [{"name": "示例律师甲"}, {"name": "示例律师乙"}],
                                    "payment_account": {"bank_name": "广东省省（自治区）示例银行城区支行", "contact_phone": ""}})
        status = self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}/execution-run")]
        current = asyncio.run(status(job["id"]))
        self.assertEqual(current["suggested_payment_contact_phone"], "13800000012")
        self.assertEqual(current["facts"]["payment_account"], {"bank_name": "示例银行城区支行", "contact_phone": ""})

    def test_execution_payment_marks_arbitrary_screenshot_and_uses_configured_vision(self):
        from PIL import Image
        path = self.root / "截图001.png"
        Image.new("RGB", (24, 24), "white").save(path)
        job = asyncio.run(self.scan(filing_kind="execution"))
        save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
        saved = asyncio.run(save(job["id"], Request({"expected_revision": job["revision"], "materials": [
            {"path": str(path.resolve()), "selected": True, "payment_account_source": True},
        ]})))
        self.assertTrue(next(item for item in saved["materials"] if item["name"] == path.name)["payment_account_source"])
        reading = AsyncMock(return_value=[{"chunk_text":
                                          "户名\n示例甲公司\n银行卡号\n0001-0002-0003\n开户银行\n示例银行支行"}])
        with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
             patch("backend.file_vision.read_visual_pages", new=reading):
            job = asyncio.run(self.extract(job["id"]))
        self.assertEqual(job["facts"]["payment_account"]["account_number"], "000100020003")
        self.assertFalse(job["facts"]["payment_account"]["confirmed"])
        self.assertEqual(job["facts"]["payment_account"]["source_name"], path.name)
        self.assertEqual(reading.await_args.args[0][0]["path"], path.resolve())

    def test_execution_payment_scanned_refund_reports_vision_failure_without_ocr(self):
        from PIL import Image

        docx(self.root / '执行申请书.docx', '申请执行人：示例甲公司')
        account_file = self.root / '诉讼费退费账户确认书.pdf'
        Image.new('RGB', (100, 100), 'white').save(account_file)
        job = asyncio.run(self.scan(filing_kind='execution'))
        failed_vision = AsyncMock(side_effect=HTTPException(422, '视觉识读没有返回结果'))
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', new=failed_vision), \
             patch.object(filing, '_local_ocr_text', side_effect=AssertionError('unexpected OCR')):
            job = asyncio.run(self.extract(job['id']))
        failed_vision.assert_awaited_once()
        self.assertNotIn('payment_account', job['facts'])
        self.assertEqual(job['facts']['payment_account_source_issue']['reason'], 'source_not_fully_read')
        self.assertEqual(job['facts']['payment_account_source_issue']['source_name'], account_file.name)
        self.assertNotIn('退费账号', self.messages[1]['content'])

    def test_execution_payment_local_retry_keeps_original_draft_and_skips_other_documents(self):
        from PIL import Image

        account_file = self.root / '诉讼费退费账户确认书.pdf'
        Image.new('RGB', (100, 100), 'white').save(account_file)
        prior = {'phase': 'complete', 'draft_id': 'anonymous-draft', 'message': '草稿已写入'}
        job = asyncio.run(self.scan_ready_execution(execution_run=prior, payment_account_source_conflict=True))
        route = self.app.routes[('POST', '/api/automated-filing/jobs/{job_id}/ai-extract')]
        body = {'execution_payment_only': True, 'expected_revision': job['revision']}
        transcription = '诉讼费退费账户确认书\n户名：示例公司\n账号：000100020003\n开户行：示例银行城区支行'
        with patch.object(filing, '_local_ocr_text', return_value=transcription) as local, \
             patch('backend.file_vision.read_visual_pages', new=AsyncMock(side_effect=AssertionError('local retry must not call vision'))):
            updated = asyncio.run(route(job['id'], Request(body)))
            with self.assertRaises(HTTPException) as stale:
                asyncio.run(route(job['id'], Request(body)))
        local.assert_called_once_with(account_file.resolve(), [1])
        self.assertEqual(stale.exception.status_code, 409)
        self.assertIsNone(self.messages)
        self.assertEqual(updated['facts']['execution_run'], prior)
        self.assertTrue(updated["facts"]["execution_local_changes"])
        self.assertEqual(updated['facts']['payment_account']['source_name'], account_file.name)
        self.assertFalse(updated['facts']['payment_account']['confirmed'])

    def test_execution_payment_only_uses_visual_model_and_reports_incomplete_without_ocr(self):
        from PIL import Image

        account_file = self.root / "诉讼费退费账户确认书.pdf"
        Image.new("RGB", (100, 100), "white").save(account_file)
        prior = {"phase": "complete", "draft_id": "anonymous-draft", "message": "草稿已写入"}
        job = asyncio.run(self.scan_ready_execution(execution_run=prior))
        route = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/ai-extract")]
        transcription = "诉讼费退费账户确认书\n户名：示例公司\n账号：000100020003\n开户行：示例银行城区支行"
        reading = AsyncMock(side_effect=[[{"chunk_text": transcription}], HTTPException(422, "视觉识读失败")])

        async def retry(current):
            return await route(current["id"], Request({"execution_payment_only": True, "expected_revision": current["revision"]}))

        with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
             patch("backend.file_vision.read_visual_pages", new=reading), \
             patch.object(filing, "_local_ocr_text", side_effect=AssertionError("unexpected OCR")):
            first = asyncio.run(retry(job))
            second = asyncio.run(retry(first))
        self.assertEqual(reading.await_count, 2)
        self.assertEqual(reading.await_args.args[0][0]["path"], account_file.resolve())
        self.assertEqual(first["facts"]["payment_account"]["account_number"], "000100020003")
        self.assertEqual(second["facts"]["payment_account"], first["facts"]["payment_account"])
        self.assertIn("未能完整读取账户原页", second["facts"]["payment_account_source_issue"]["message"])
        self.assertEqual(second["facts"]["execution_run"], prior)

    def test_unreadable_second_payment_file_preserves_the_unique_readable_suggestion(self):
        from PIL import Image

        docx(self.root / '执行申请书.docx', '申请执行人：示例甲公司')
        docx(self.root / '收款账户资料.docx', '收款账户资料', '户名：示例甲公司',
             '账号：000100020003', '开户行：示例银行城区支行')
        Image.new('RGB', (100, 100), 'white').save(self.root / '收款账户补充截图.pdf')
        job = asyncio.run(self.scan(filing_kind='execution'))
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', new=AsyncMock(side_effect=HTTPException(422, '识读失败'))), \
             patch.object(filing, '_local_ocr_text', return_value=''):
            job = asyncio.run(self.extract(job['id']))
        account = job['facts']['payment_account']
        self.assertEqual(account['account_number'], '000100020003')
        self.assertFalse(account['confirmed'])
        self.assertNotIn('source_verified', account)
        self.assertEqual(job['facts']['payment_account_source_issue']['source_name'], '收款账户补充截图.pdf')

    def test_execution_payment_preserves_confirmed_existing_account_when_sources_conflict(self):
        docx(self.root / "执行申请书.docx", "申请执行人：示例甲公司")
        for index in (1, 2):
            docx(self.root / f"收款账户资料{index}.docx", "户名：示例甲公司",
                 f"账号：00000000000{index}", "开户行：示例银行")
        original = {"holder": "示例甲公司", "account_number": "000123000456", "bank_name": "原示例支行", "confirmed": True}
        job = asyncio.run(self.scan(filing_kind="execution"))
        self.save_facts(job["id"], {**job["facts"], "payment_account": original})
        job = asyncio.run(self.extract(job["id"]))
        self.assertEqual(job["facts"]["payment_account"], original)
        self.assertTrue(any("多组收款账户" in note for note in job["ai"]["review_notes"]))

    def test_execution_payment_rejects_a_model_candidate_from_a_masked_ocr_token(self):
        from PIL import Image
        path = self.root / "银行卡截图.png"
        Image.new("RGB", (24, 24), "white").save(path)
        job = asyncio.run(self.scan(filing_kind="execution"))
        self.answer = {"holder": "示例甲公司", "account_number": "123456789012", "bank_name": "示例银行"}
        reading = AsyncMock(return_value=[{"chunk_text": "示例甲公司\n***-123456789012\n示例银行"}])
        with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
             patch("backend.file_vision.read_visual_pages", new=reading):
            job = asyncio.run(self.extract(job["id"]))
        self.assertNotIn("payment_account", job["facts"])
        self.assertTrue(any("未能识别唯一完整" in note for note in job["ai"]["review_notes"]))
        self.assertIsNotNone(self.messages)
        reading.return_value = [{"chunk_text": "示例甲公司\n1234 5678 9012\n示例银行"}]
        with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
             patch("backend.file_vision.read_visual_pages", new=reading):
            job = asyncio.run(self.extract(job["id"]))
        self.assertEqual(job["facts"]["payment_account"]["account_number"], "123456789012")
        self.assertFalse(job["facts"]["payment_account"]["confirmed"])

    def test_execution_mixed_pdf_keeps_native_pages_and_rejects_invalid_model_result(self):
        from PIL import Image
        img = self.root / 'temp.png'
        Image.new('RGB', (200, 200), 'white').save(img)
        pdf = fitz.open()
        pdf.new_page().insert_image(fitz.Rect(0, 0, 200, 200), filename=str(img))
        pdf.new_page().insert_text((72, 72), 'NATIVE PAGE')
        pdf.save(self.root / '执行申请书.pdf')
        pdf.close()
        img.unlink()
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.answer = {'request': '示例请求'}
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=False)), patch.object(filing, '_local_ocr_text', return_value='SCANNED PAGE'):
            asyncio.run(self.extract(job['id']))
        prompt = self.messages[1]['content']
        self.assertLess(prompt.index('SCANNED PAGE'), prompt.index('NATIVE PAGE'))
        self.answer = {'applicants': 'not a list', 'review_notes': 'invalid'}
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=False)), patch.object(filing, '_local_ocr_text', return_value='SCANNED PAGE'):
            with self.assertRaises(HTTPException):
                asyncio.run(self.extract(job['id']))

    def test_execution_uses_exact_library_matches_only_for_missing_fields(self):
        docx(self.root / '执行申请书.docx', '申请执行人：示例甲', '被执行人：示例乙')
        with self.get_db() as conn:
            conn.execute('CREATE TABLE case_manager_clients (name TEXT, client_type TEXT, identity_code TEXT, document_type TEXT, legal_representative TEXT, legal_representative_title TEXT, filing_profile_json TEXT)')
            conn.execute('INSERT INTO case_manager_clients VALUES (?,?,?,?,?,?,?)', ('示例甲', '企业', 'ID1', '统一社会信用代码', '示例丙', '总经理', '{}'))
            conn.execute('INSERT INTO automated_filing_agent_profiles(name,document_type,document_number,practice_number,law_firm,mobile,updated_at) VALUES (?,?,?,?,?,?,?)', ('示例律师', '居民身份证', 'ID2', 'TEST123', '示例律所', '', '2026-01-01'))
            conn.commit()
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.answer = {'applicants': [{'name': '示例甲', 'address': '材料地址'}], 'agents': [{'name':'示例律师'}]}
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=False)):
            result = asyncio.run(self.extract(job['id']))
        applicant = result['facts']['applicants'][0]
        self.assertEqual(applicant['identity_type'], 'legal_entity')
        self.assertEqual(applicant['legal_representative']['name'], '示例丙')
        self.assertEqual(applicant['address'], '材料地址')
        self.assertEqual(result['facts']['agents'][0]['practice_number'], 'TEST123')
        self.assertEqual(result['facts']['agents'][0]['law_firm'], '示例律所')
        self.assertIn('"legal_representative"', self.messages[1]['content'])
        self.answer = {'applicants': [{'name': '示例甲', 'address': '不同地址', 'mobile': '13800000000'}, {'name': '新增候选'}]}
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=False)):
            result = asyncio.run(self.extract(job['id']))
        self.assertEqual(result['facts']['applicants'][0]['address'], '材料地址')
        self.assertEqual(result['facts']['applicants'][0]['mobile'], '13800000000')
        self.assertTrue(any('新增候选' in note for note in result['ai']['review_notes']))

    def test_execution_recognizes_both_representative_documents_and_keeps_pairs_through_review(self):
        from PIL import Image
        from backend.file_vision import profile

        id_card = {"document_type": "香港永久性居民身份证", "document_number": "Z000000(0)"}
        permit = {"document_type": "港澳居民来往内地通行证", "document_number": "H00000001"}
        earlier = {"document_type": id_card["document_type"], "document_number": "0000 0000 0000"}
        docx(self.root / "执行申请书.docx", "申请执行人：示例单位", "法定代表人：示例甲")
        docx(self.root / "示例甲香港永久性居民身份证.docx", "香港永久性居民身份证", "示例甲",
             id_card["document_number"], earlier["document_number"])
        image_path = Path(self.temp.name) / "scanned-fixture.png"
        Image.new("RGB", (24, 24), "white").save(image_path)
        with fitz.open() as pdf:
            for _ in range(3):
                pdf.new_page().insert_image(fitz.Rect(0, 0, 300, 300), filename=str(image_path))
            pdf.save(self.root / "扫描补充材料.pdf")
        mixed_name = "主体资格证明.pdf"
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((50, 30), "港澳居民", fontname="china-s")
            page.insert_text((170, 30), "来往内地", fontname="china-s")
            page.insert_text((50, 45), "示例甲", fontname="china-s")
            page.insert_text((50, 60), "出生日期", fontname="china-s")
            for row in range(6):
                page.insert_text((50, 55 + row * 12), "Readable text layer without the identity card details.")
            page.insert_text((50, 140), f"{permit['document_number']} 07")
            page.insert_text((50, 155), "MAINLAND TRAVEL")
            page.insert_text((50, 170), "通行证 持证人", fontname="china-s")
            page.insert_text((50, 185), "换证次数", fontname="china-s")
            page.insert_image(fitz.Rect(50, 300, 350, 600), filename=str(image_path))
            pdf.save(self.root / mixed_name)
        self.assertEqual(profile(self.root / mixed_name)["visual_pages"], [])
        self.answer = {"applicants": [{
            "name": "示例单位", "identity_type": "legal_entity",
            "legal_representative": {"name": "示例甲", **earlier, "document_candidates": [
                {**permit, "document_number": permit["document_number"] + "07"},
            ]},
        }]}

        async def scenario():
            job = await self.scan(filing_kind="execution")
            self.save_facts(job["id"], {**job["facts"], "applicants": [{
                "name": "示例单位", "identity_type": "legal_entity",
                "legal_representative": {"name": "示例甲", **earlier},
            }]})
            incomplete_transcription = "通行证原页文字未完整识别"
            read_pages = []

            async def transcribe(items, *_):
                name = items[0]["name"]
                page, = items[0]["visual_pages"]
                read_pages.append((name, page))
                if name == mixed_name:
                    return [{"chunk_text": incomplete_transcription}]
                if page == 0:
                    return [{"chunk_text": "港澳居民來往內地通行證\n姓名：示例乙\n證件號碼：H00000009"}]
                if page == 1:
                    raise HTTPException(422, "示例页无法识别")
                return [{"chunk_text": "附件末页"}]

            with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
                 patch("backend.execution_filing._read_text", side_effect=lambda path:
                       "" if path.name == mixed_name else filing._read_text(path)), \
                 patch("backend.file_vision.read_visual_pages", new=transcribe):
                job = await self.extract(job["id"])
            self.assertIn((mixed_name, 0), read_pages)
            self.assertIn(("扫描补充材料.pdf", 2), read_pages)
            self.assertTrue(any("第 2 页未能识别" in note for note in job["ai"]["review_notes"]))
            self.assertIn(incomplete_transcription, self.messages[1]["content"])
            self.assertNotIn(f"{permit['document_number']} 07", self.messages[1]["content"])
            self.assertIn(id_card["document_number"], self.messages[1]["content"])
            representative = job["facts"]["applicants"][0]["legal_representative"]
            self.assertEqual(representative["document_number"], id_card["document_number"])
            self.assertEqual(representative["document_candidates"], [id_card, permit])
            self.assertEqual(next(m for m in job["materials"] if m["name"] == "扫描补充材料.pdf")["category"], "other")

            save = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/execution-save")]
            applicant = {"name": "示例单位", "identity_type": "legal_entity"}
            applicant["legal_representative"] = {"name": "示例甲", **permit}
            job = await self.scan(filing_kind="execution", job_id=job["id"], expected_revision=job["revision"],
                                  facts={"applicants": [applicant]})
            representative = job["facts"]["applicants"][0]["legal_representative"]
            self.assertEqual(representative["document_number"], permit["document_number"])
            self.assertEqual(representative["document_candidates"], [id_card, permit])

            applicant["legal_representative"] = {"name": "示例甲", "document_type": "回乡证", "document_number": "H00000002"}
            job = await save(job["id"], Request({"expected_revision": job["revision"], "facts": {"applicants": [applicant]}}))
            self.assertEqual(job["facts"]["applicants"][0]["legal_representative"]["document_candidates"], [id_card])

            applicant["legal_representative"] = {"name": "示例乙"}
            job = await save(job["id"], Request({"expected_revision": job["revision"], "facts": {"applicants": [applicant]}}))
            self.assertEqual(job["facts"]["applicants"][0]["legal_representative"], {"name": "示例乙"})

        asyncio.run(scenario())

    def test_execution_rejects_conflicting_library_id_and_maps_chinese_type(self):
        docx(self.root / '执行申请书.docx', '执行申请书')
        with self.get_db() as conn:
            conn.execute('CREATE TABLE case_manager_clients (name TEXT, client_type TEXT, identity_code TEXT, address TEXT, filing_profile_json TEXT)')
            conn.execute('INSERT INTO case_manager_clients VALUES (?,?,?,?,?)', ('示例甲', '企业', 'ID1', '资料库地址', '{}'))
            conn.commit()
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.answer = {'applicants':[{'name':'示例甲', 'identity_type':'法人', 'document_number':'ID2'}]}
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=False)):
            result = asyncio.run(self.extract(job['id']))
        party = result['facts']['applicants'][0]
        self.assertEqual(party['identity_type'], 'legal_entity')
        self.assertFalse(party.get('address'))
        self.assertTrue(any('不一致' in note for note in result['ai']['review_notes']))

    def test_execution_keeps_applicant_company_phone_separate_from_representative_and_agent(self):
        docx(self.root / '执行申请书.docx', '申请执行人：示例甲', '申请执行人：示例乙')
        with self.get_db() as conn:
            conn.execute('CREATE TABLE case_manager_clients (name TEXT, client_type TEXT, identity_code TEXT, phone TEXT)')
            conn.execute('INSERT INTO case_manager_clients VALUES (?, ?, ?, ?)', ('示例甲', '单位', 'ID1', '010-12345678'))
            conn.commit()
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.answer = {
            'applicants': [
                {'name': '示例甲', 'identity_type': 'legal_entity', 'document_number': 'ID1', 'mobile': '138 0000 0001',
                 'legal_representative': {'name': '示例法定代表人', 'mobile': '13800000001'}},
                {'name': '示例乙', 'identity_type': 'legal_entity', 'mobile': '13800000002'},
            ],
            'agents': [{'name': '示例律师', 'mobile': '13800000002'}],
            'field_sources': {'applicants[1].mobile': '示例代理材料'},
        }
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=False)):
            result = asyncio.run(self.extract(job['id']))
        parties = {party['name']: party for party in result['facts']['applicants']}
        self.assertEqual(parties['示例甲']['mobile'], '010-12345678')
        self.assertEqual(parties['示例甲']['legal_representative']['mobile'], '13800000001')
        self.assertFalse(parties['示例乙'].get('mobile'))
        self.assertEqual(result['facts']['agents'][0]['mobile'], '13800000002')
        self.assertNotIn('applicants[1].mobile', result['ai']['field_sources'])
        self.assertTrue(any('示例乙' in note and '单位联系电话' in note for note in result['ai']['review_notes']))

    def test_execution_distinguishes_lawyer_certificate_from_identity(self):
        docx(self.root / '执行申请书.docx', '执行申请书')
        with self.get_db() as conn:
            conn.execute('INSERT INTO automated_filing_agent_profiles(name,document_type,document_number,practice_number,law_firm,mobile,updated_at) VALUES (?,?,?,?,?,?,?)', ('示例律师', '居民身份证', '990000199001010050', 'LAW001', '示例律所', '', '2026-01-01'))
            conn.commit()
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.answer = {'agents': [{'name': '示例律师', 'document_type': '律师执业证', 'document_number': 'LAW001', 'practice_number': 'LAW001'}]}
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=False)):
            result = asyncio.run(self.extract(job['id']))
        agent = result['facts']['agents'][0]
        self.assertEqual(agent['document_type'], '居民身份证')
        self.assertEqual(agent['document_number'], '990000199001010050')
        self.assertEqual(agent['practice_number'], 'LAW001')
        self.assertTrue(any('身份证号已从匹配的律师资料库' in note for note in result['ai']['review_notes']))

    def test_execution_reads_only_authorized_library_certificate(self):
        docx(self.root / '执行申请书.docx', '申请执行人：示例甲')
        docx(self.root / '授权委托书.docx', '受委托人：示例甲律师')
        matched = Path(self.temp.name) / 'matched.docx'
        other = Path(self.temp.name) / 'other.docx'
        docx(matched, '示例律师执业证')
        docx(other, '其他律师执业证')
        with self.get_db() as conn:
            for name, path in (('示例甲', matched), ('其他律师', other)):
                conn.execute('INSERT INTO automated_filing_lawyer_certificates(agent_name,file_path,file_name,updated_at) VALUES(?,?,?,?)', (name, str(path), path.name, '2026-01-01'))
            conn.commit()
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.answer = {'applicants':[{'name':'示例甲'}]}
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=False)):
            result = asyncio.run(self.extract(job['id']))
        self.assertIn('matched.docx', result['ai']['documents'])
        self.assertNotIn('other.docx', result['ai']['documents'])

    def test_representative_phone_defaults_are_explicit_and_preserved(self):
        save = self.app.routes[("POST", "/api/automated-filing/reference-data/legal-rep-phones")]
        read = self.app.routes[("GET", "/api/automated-filing/reference-data")]
        asyncio.run(save(Request({"mobile": "13800000001"})))
        self.assertEqual(read()["default_legal_rep_phone"], "")
        asyncio.run(save(Request({"mobile": "13800000002", "note": "默认"})))
        asyncio.run(save(Request({"mobile": "13800000002"})))
        self.assertEqual(read()["default_legal_rep_phone"], "13800000002")
        asyncio.run(save(Request({"mobile": "13800000001", "note": "默认"})))
        result = read()
        self.assertEqual(result["default_legal_rep_phone"], "13800000001")
        self.assertEqual(set(result["legal_rep_phones"]), {"13800000001", "13800000002"})

    def test_historical_inapplicable_basic_warnings_are_not_repeated(self):
        job = asyncio.run(self.scan())
        with self.get_db() as conn:
            filing._event(conn, job["id"], "api_basic_info", "已回读", {"field_warnings": [
                "官网诉讼请求未回读一致", "事实与理由未单独写入官网，请在官网核对", "官网案件名称未回读一致"]})
            conn.commit()
        result = self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}/execution-status")](job["id"])
        self.assertEqual(result["field_warnings"], ["官网案件名称未回读一致"])

    def test_reviewed_representative_phone_is_written_for_both_roles(self):
        for role in ("defendants", "third_parties"):
            party = {"name": "示例单位", "identity_type": "legal_entity", "document_number": "919999000000000002",
                     "legal_representative": {"name": "示例负责人", "mobile": "13800000001"}}
            payload = filing._party_payload(party, role, {"id": "draft", "fyid": "court"})
            self.assertEqual(payload["ssdw"], filing.PARTY_ROLE_CODES[role])
            self.assertEqual(payload["fddbrsjhm"], "13800000001")

    def test_rescan_preserves_saved_and_current_edits_and_selection(self):
        docx(self.root / "民事起诉状.docx", "示例起诉状")
        async def run():
            first = await self.scan()
            self.save_facts(first["id"], {"court_name": "此前已保存法院"}, {"updated_at": "old"})
            materials = [{**item, "selected": False} for item in first["materials"]]
            return await self.scan(job_id=first["id"], facts={"court_name": "当前手工填写法院"}, materials=materials)
        result = asyncio.run(run())
        self.assertEqual(result["facts"]["court_name"], "当前手工填写法院")
        self.assertEqual(result["ai"], {})
        self.assertFalse(next(item for item in result["materials"] if item["category"] == "complaint")["selected"])

    def test_selected_subfolders_limit_scan_and_reclassification(self):
        first = self.root / "材料一"
        nested = first / "子目录"
        other = self.root / "材料二"
        nested.mkdir(parents=True)
        other.mkdir()
        docx(nested / "民事起诉状.docx", "示例起诉状")
        docx(other / "不应读取.docx", "无关文件")
        docx(self.root / "根目录.docx", "无关文件")
        async def run():
            job = await self.scan(selected_folders=[str(first), str(nested), str(first)])
            refreshed = await self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/reclassify-materials")](job["id"])
            return job, refreshed
        job, refreshed = asyncio.run(run())
        self.assertEqual(set(job["facts"]["filing_selected_folders"]), {str(first.resolve()), str(nested.resolve())})
        for result in (job, refreshed):
            paths = [item["path"] for item in result["materials"] if item.get("path")]
            self.assertEqual(paths, [str((nested / "民事起诉状.docx").resolve())])
        with self.assertRaises(HTTPException):
            asyncio.run(self.scan(selected_folders=[str(self.root.parent)]))
        with self.assertRaises(HTTPException):
            asyncio.run(self.scan(selected_folders=[]))

    def test_inferred_cause_is_reviewed_after_drafting_but_real_conflicts_block(self):
        docx(self.root / "民事起诉状.docx", "示例")
        for name in ("证据材料.pdf", "原告营业执照.pdf"):
            (self.root / name).write_bytes(b"example")
        job = asyncio.run(self.scan())
        parties = [{"name": n, "identity_type": "legal_entity", "document_number": n,
                    "nationality": "中国", "address": "示例地址"} for n in ("A", "B")]
        facts = {"court_name": "示例法院", "case_name": "示例案", "cause": "申请执行人执行异议之诉",
                 "cause_decision": {"source": "document_party_capacity", "needs_review": True},
                 "lawsuit_request": "示例请求", "representation_mode": "self",
                 "party_details": {"plaintiffs": parties[:1], "defendants": parties[1:]},
                 "service_contact": {"mobile": "13800000000", "address": "示例地址"}}
        route = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/confirm")]
        for errors in (["当事人身份冲突"], []):
            with self.get_db() as conn:
                ai = {"status": "partial", "source_issues": ["其他附件未读取"], "blocking_issues": errors}
                conn.execute("UPDATE automated_filing_jobs SET facts_json=?,ai_json=? WHERE id=?",
                             (json.dumps(facts), json.dumps(ai), job["id"]))
                conn.commit()
            body = Request({"facts": facts, "materials": job["materials"], "automatic": True})
            if errors:
                with self.assertRaisesRegex(filing.HTTPException, "当事人身份冲突"):
                    asyncio.run(route(job["id"], body))
            else:
                saved = asyncio.run(route(job["id"], body))
                self.assertEqual(saved["status"], "confirmed")
                self.assertFalse(saved["confirmed_at"])
                self.assertTrue(saved["facts"]["cause_decision"]["needs_review"])
                self.assertTrue(saved["events"][0]["detail"]["automatic"])

    def test_confirm_preserves_subfolder_scope_and_distinct_tasks(self):
        first, second = self.root / "甲", self.root / "乙"
        first.mkdir(); second.mkdir()
        docx(first / "民事起诉状.docx", "示例")
        (first / "证据材料.pdf").write_bytes(b"example")
        (first / "原告营业执照.pdf").write_bytes(b"example")
        docx(second / "民事起诉状.docx", "其他")
        party = lambda name, number: {"name": name, "identity_type": "legal_entity", "document_number": number,
                                      "nationality": "中国", "address": "示例地址"}
        facts = {"court_name": "示例法院", "case_name": "示例案", "cause": "示例纠纷", "lawsuit_request": "示例请求",
                 "representation_mode": "self", "party_details": {"plaintiffs": [party("甲", "A")],
                 "defendants": [party("乙", "B")], "third_parties": []},
                 "service_contact": {"mobile": "13800000000", "address": "示例地址"}, "filing_selected_folders": [str(second)]}
        async def run():
            one = await self.scan(selected_folders=[str(first)])
            two = await self.scan(selected_folders=[str(second)])
            confirmed = await self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/confirm")](one["id"], Request({"facts": facts, "materials": one["materials"]}))
            refreshed = await self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/reclassify-materials")](one["id"])
            return one, two, confirmed, refreshed
        one, two, confirmed, refreshed = asyncio.run(run())
        self.assertNotEqual(one["id"], two["id"])
        self.assertEqual(confirmed["facts"]["filing_selected_folders"], [str(first.resolve())])
        self.assertTrue(all(str(first.resolve()) in item["path"] for item in refreshed["materials"] if item.get("path")))

    def test_confirm_during_recognition_cannot_be_overwritten(self):
        docx(self.root / "民事起诉状.docx", "示例起诉状")
        (self.root / "证据材料.pdf").write_bytes(b"example")
        (self.root / "原告营业执照.pdf").write_bytes(b"example")
        async def run():
            started, release = asyncio.Event(), asyncio.Event()
            async def ai(model, messages):
                started.set()
                await release.wait()
                return json.dumps({"court_name": "AI法院"}, ensure_ascii=False)
            app = App()
            filing.register_automated_filing_routes(app, self.get_db, parse_file=lambda path: {"content": "示例"}, call_ai=ai)
            scanned = await self.scan()
            pending = asyncio.create_task(app.routes[("POST", "/api/automated-filing/jobs/{job_id}/ai-extract")](scanned["id"]))
            await asyncio.wait_for(started.wait(), 5)
            party = lambda name, number: {"name": name, "identity_type": "legal_entity", "document_number": number,
                                          "nationality": "中国", "address": "示例地址"}
            facts = {"court_name": "人工法院", "case_name": "人工案名", "cause": "示例纠纷", "lawsuit_request": "示例请求",
                     "representation_mode": "self", "party_details": {"plaintiffs": [party("甲", "A")],
                     "defendants": [party("乙", "B")], "third_parties": []},
                     "service_contact": {"mobile": "13800000000", "address": "示例地址"}}
            confirm = app.routes[("POST", "/api/automated-filing/jobs/{job_id}/confirm")]
            await confirm(scanned["id"], Request({"facts": facts, "materials": scanned["materials"]}))
            release.set()
            with self.assertRaises(HTTPException) as raised:
                await pending
            self.assertEqual(raised.exception.status_code, 409)
            return app.routes[("GET", "/api/automated-filing/jobs/{job_id}")](scanned["id"])
        result = asyncio.run(run())
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["facts"]["case_name"], "人工案名")
        self.assertEqual(result["facts"]["party_details"]["plaintiffs"][0]["name"], "甲")

    def test_background_short_title_does_not_interrupt_recognition(self):
        docx(self.root / "民事起诉状.docx", "示例起诉状")
        async def run():
            started, release = asyncio.Event(), asyncio.Event()
            async def ai(model, messages):
                started.set()
                await release.wait()
                return json.dumps({"court_name": "示例法院"}, ensure_ascii=False)
            app = App()
            filing.register_automated_filing_routes(app, self.get_db, parse_file=lambda path: {"content": "示例"}, call_ai=ai)
            job = await self.scan()
            task = asyncio.create_task(app.routes[("POST", "/api/automated-filing/jobs/{job_id}/ai-extract")](job["id"]))
            await asyncio.wait_for(started.wait(), 5)
            with self.get_db() as conn:
                row = conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE id=?", (job["id"],)).fetchone()
                facts = json.loads(row["facts_json"])
                facts.update({"case_short_name": "示例简称", "case_short_name_for": "示例案件"})
                conn.execute("UPDATE automated_filing_jobs SET facts_json=? WHERE id=?", (json.dumps(facts, ensure_ascii=False), job["id"]))
                conn.commit()
            release.set()
            return await task
        result = asyncio.run(run())
        self.assertEqual(result["facts"]["court_name"], "示例法院")
        self.assertEqual(result["facts"]["case_short_name"], "示例简称")

    def test_authorized_agent_keeps_ai_fields_and_previous_missing_fields(self):
        docx(self.root / "民事起诉状.docx", "示例起诉状")
        docx(self.root / "授权委托书.docx", "受委托人：张三", "工作单位：示例律师事务所")
        self.answer = {"agents": [{"name": "张三", "document_number": "AI-ID", "practice_number": "AI-PRACTICE",
                                   "law_firm": "示例律师事务所"}], "representation_mode": "lawyer_agent"}
        async def run():
            job = await self.scan()
            self.save_facts(job["id"], {"agents": [{"name": "张三", "mobile": "13800000000"}]})
            return await self.extract(job["id"])
        result = asyncio.run(run())
        agent = result["facts"]["agent"]
        self.assertEqual(agent["document_number"], "AI-ID")
        self.assertEqual(agent["practice_number"], "AI-PRACTICE")
        self.assertEqual(agent["mobile"], "13800000000")

    def test_partial_party_results_retain_previously_entered_fields(self):
        docx(self.root / "民事起诉状.docx", "示例起诉状")
        self.answer = {"plaintiffs": [{"name": "示例甲", "identity_type": "legal_entity"}]}
        async def run():
            job = await self.scan()
            self.save_facts(job["id"], {"party_details": {"plaintiffs": [{"name": "示例甲", "document_number": "SAVED-ID",
                                                                            "address": "已确认地址"}]}})
            return await self.extract(job["id"])
        party = asyncio.run(run())["facts"]["party_details"]["plaintiffs"][0]
        self.assertEqual(party["document_number"], "SAVED-ID")
        self.assertEqual(party["address"], "已确认地址")

    def test_rerecognition_preserves_reviewed_values_and_fills_blanks(self):
        docx(self.root / "民事起诉状.docx", "示例起诉状")
        self.answer = {"court_name": "AI建议法院", "case_name": "AI建议案名",
                       "plaintiffs": [{"name": "示例甲", "address": "AI建议地址", "document_number": "AI-ID"}]}
        async def run():
            job = await self.scan()
            self.save_facts(job["id"], {"court_name": "已核对法院", "party_details": {"plaintiffs": [
                {"name": "示例甲", "address": "已核对地址"}]}})
            return await self.extract(job["id"])
        result = asyncio.run(run())
        self.assertEqual(result["facts"]["court_name"], "已核对法院")
        self.assertEqual(result["facts"]["case_name"], "AI建议案名")
        party = result["facts"]["party_details"]["plaintiffs"][0]
        self.assertEqual(party["address"], "已核对地址")
        self.assertEqual(party["document_number"], "AI-ID")
        self.assertTrue(any("已保留" in note for note in result["ai"]["review_notes"]))

    def test_new_civil_pleading_updates_automated_fields_and_keeps_manual_difference(self):
        path = self.root / "民事起诉状.docx"
        docx(path, "请求支付100元")
        self.answer = {"claim_amount": "100", "court_name": "示例法院", "lawsuit_request": "请求支付100元"}
        first = asyncio.run(self.scan())
        initial = asyncio.run(self.extract(first["id"]))
        docx(path, "请求支付2000元")
        self.answer.update(claim_amount="2000", lawsuit_request="请求支付2000元")
        asyncio.run(self.scan(job_id=first["id"], expected_revision=initial["revision"]))
        updated = asyncio.run(self.extract(first["id"]))
        self.assertEqual(updated["facts"]["claim_amount"], "2000")
        self.assertEqual(updated["facts"]["lawsuit_request"], "请求支付2000元")
        self.assertFalse(updated["ai"]["blocking_issues"])
        docx(path, "请求支付30000元")
        self.answer.update(claim_amount="3万元", lawsuit_request="请求支付30000元")
        asyncio.run(self.scan(job_id=first["id"], expected_revision=updated["revision"], facts={"claim_amount": "28000"}))
        reviewed = asyncio.run(self.extract(first["id"]))
        self.assertEqual(reviewed["facts"]["claim_amount"], "28000")
        self.assertEqual(reviewed["facts"]["lawsuit_request"], "请求支付30000元")
        self.assertEqual(reviewed["ai"]["differences"]["claim_amount"]["suggested"], "3万元")
        confirm = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/confirm")]
        with self.assertRaisesRegex(HTTPException, "标的额"):
            asyncio.run(confirm(first["id"], Request({"automatic": True, "expected_revision": reviewed["revision"]})))

    def test_civil_default_contact_and_resumed_stage_after_long_history(self):
        docx(self.root / "民事起诉状.docx", "示例诉请")
        (self.root / "证据材料.pdf").write_bytes(b"demo")
        (self.root / "原告营业执照.pdf").write_bytes(b"demo")
        job = asyncio.run(self.scan())
        job_id = job["id"]
        base = "/api/automated-filing/jobs/{job_id}"
        confirm, status = self.app.routes[("POST", base + "/confirm")], self.app.routes[("GET", base + "/execution-status")]
        get = self.app.routes[("GET", base)]
        person = {"name": "甲公司", "identity_type": "legal_entity", "document_number": "DOC-A",
                  "nationality": "中国", "address": "示例地址"}
        facts = {"court_name": "示例法院", "case_name": "示例案", "cause": "买卖合同纠纷",
                 "lawsuit_request": "请求履行", "representation_mode": "self",
                 "party_details": {"plaintiffs": [person], "defendants": [{**person, "name": "乙公司", "document_number": "DOC-B"}]},
                 "service_contact": {"email": "example@example.org"}}
        with self.get_db() as conn:
            conn.execute("INSERT INTO automated_filing_service_contacts(mobile,address,updated_at) VALUES(?,?,?)",
                         ("13800000001", "示例送达地址", "2026-01-01"))
            conn.commit()
        saved = asyncio.run(confirm(job_id, Request({"facts": facts, "automatic": True, "expected_revision": job["revision"]})))
        self.assertFalse(saved["confirmed_at"])
        self.assertEqual(saved["facts"]["service_contact"],
                         {"mobile": "13800000001", "address": "示例送达地址", "email": "example@example.org"})
        self.assertEqual(status(job_id)["phase"], "waiting_start")
        with self.assertRaisesRegex(HTTPException, "其他窗口"):
            asyncio.run(confirm(job_id, Request({"facts": facts, "expected_revision": job["revision"]})))
        steps = status(job_id)["steps"]
        with self.get_db() as conn:
            conn.execute("UPDATE automated_filing_jobs SET facts_json=?,status='api_service_address_generated' WHERE id=?",
                         (json.dumps({**saved["facts"], "api_draft_id": "demo"}), job_id))
            for step in steps:
                if step["id"] == "api_materials":
                    for n in range(110):
                        filing._event(conn, job_id, step["id"], f"附件{n}", status="running")
                filing._event(conn, job_id, step["id"], "已写入")
            conn.commit()
        self.assertEqual(len(get(job_id)["events"]), 80)
        self.assertEqual(status(job_id)["phase"], "complete")
        self.assertEqual(status(job_id)["completed_count"], 7)
        current = get(job_id)
        saved = asyncio.run(confirm(job_id, Request({"facts": {"claim_amount": "1.02万元"},
                                                     "expected_revision": current["revision"]})))
        self.assertEqual(saved["status"], "api_draft_created")
        self.assertEqual([step["id"] for step in status(job_id)["steps"] if step["state"] != "done"], ["api_basic_info"])
        self.assertEqual(status(job_id)["phase"], "paused_between_steps")

    def test_approval_and_duplicate_certificate_defaults_for_both_filing_types(self):
        approval = self.root / "业务审批表_演示公司_20261212.docx"
        docx(approval, "INTERNAL-APPROVAL")
        docx(self.root / "授权委托书.docx", "受委托人：周甲")
        docx(self.root / "26年 周甲执业证.docx", "LOCAL-CERT")
        stored = Path(self.temp.name) / "archive.docx"
        docx(stored, "ARCHIVE-CERT")
        with self.get_db() as conn:
            conn.execute("INSERT INTO automated_filing_lawyer_certificates(agent_name,file_path,file_name,updated_at) VALUES(?,?,?,?)",
                         ("周甲", str(stored), stored.name, "2026-01-01"))
            conn.commit()
        self.answer = {"agents": [{"name": "周甲"}], "court_name": "示例法院"}
        for kind, name in (("civil", "民事起诉状"), ("execution", "执行申请书")):
            with self.subTest(kind=kind):
                docx(self.root / (name + ".docx"), name)
                job = asyncio.run(self.scan(filing_kind=kind))
                result = asyncio.run(self.extract(job["id"]))
                self.assertNotIn("INTERNAL-APPROVAL", self.messages[-1]["content"])
                self.assertNotIn("ARCHIVE-CERT", self.messages[-1]["content"])
                choices = {m["name"]: m for m in result["materials"]}
                self.assertFalse(choices[approval.name]["selected"])
                self.assertFalse(choices[stored.name]["selected"])
                self.assertTrue(choices["26年 周甲执业证.docx"]["selected"])
                self.assertFalse(result["package_notices"])
                choices[approval.name]["selected"] = True
                choices[stored.name].update(selected=True, included_by_user=True)
                asyncio.run(self.scan(filing_kind=kind, job_id=job["id"], expected_revision=result["revision"],
                                      materials=result["materials"]))
                after = asyncio.run(self.extract(job["id"]))
                self.assertEqual(len(after["package_notices"]), 2, after["materials"])
        self.assertFalse(filing._internal_approval("证据三：工程业务审批表及附图.pdf"))

    def test_execution_ignores_stale_and_explicitly_excluded_library_certificates(self):
        docx(self.root / "执行申请书.docx", "申请执行人：示例公司")
        authorization = self.root / "授权委托书.docx"
        docx(authorization, "受委托人：周甲")
        with self.get_db() as conn:
            for name in ("周甲", "周乙"):
                path = Path(self.temp.name) / (name + ".docx")
                docx(path, name + "执业证")
                conn.execute("INSERT INTO automated_filing_lawyer_certificates(agent_name,file_path,file_name,updated_at) VALUES(?,?,?,?)",
                             (name, str(path), path.name, "2026-01-01"))
            conn.commit()
        job = asyncio.run(self.scan(filing_kind="execution"))
        self.answer = {"agents": [{"name": "周甲"}, {"name": "周乙"}]}
        first = asyncio.run(self.extract(job["id"]))
        self.assertEqual([m["agent_name"] for m in first["materials"] if m.get("persistent") and m["selected"]], ["周甲"])
        self.assertEqual([a["name"] for a in first["facts"]["agents"]], ["周甲"])
        docx(authorization, "受委托人：周乙")
        for m in first["materials"]:
            if m.get("agent_name") == "周乙":
                m.update(excluded_by_user=True, selected=False)
        asyncio.run(self.scan(filing_kind="execution", job_id=job["id"], expected_revision=first["revision"],
                              materials=first["materials"]))
        updated = asyncio.run(self.extract(job["id"]))
        self.assertFalse({"周甲.docx", "周乙.docx"} & set(updated["ai"]["documents"]))
        self.assertFalse(any(m["selected"] for m in updated["materials"] if m.get("persistent")))
        self.assertIn("agents", updated["facts"]["execution_conflicts"])

    def test_facts_reason_uses_original_text_unless_already_reviewed(self):
        docx(self.root / "民事起诉状.docx", "事实与理由", "完整的原文事实。", "此致")
        self.answer = {"court_name": "示例法院", "facts_reason": "模型摘要"}
        async def run():
            job = await self.scan()
            first = await self.extract(job["id"])
            self.save_facts(job["id"], {"facts_reason": "人工核对原文"})
            second = await self.extract(job["id"])
            return first, second
        first, second = asyncio.run(run())
        self.assertEqual(first["facts"]["facts_reason"], "完整的原文事实。")
        self.assertEqual(second["facts"]["facts_reason"], "人工核对原文")

    def test_mixed_pdf_ocr_preserves_scanned_and_selectable_pages_in_order(self):
        path = self.root / "民事起诉状.pdf"
        pdf = fitz.open()
        pdf.new_page().insert_text((30, 80), "FIRST PAGE")
        pdf.new_page()
        pdf.save(path)
        pdf.close()
        self.parser = lambda _: {"needs_ocr": True, "content": "", "ocr_pages": [2]}
        calls = []
        def local_ocr(path, pages=None):
            calls.append(pages)
            return "SECOND SCANNED PAGE"
        async def run():
            job = await self.scan()
            return await self.extract(job["id"])
        with patch.object(filing_documents, "_read_pdf", return_value="FIRST PAGE"), patch.object(filing, "_local_ocr_text", side_effect=local_ocr):
            result = asyncio.run(run())
        prompt = self.messages[-1]["content"]
        self.assertLess(prompt.index("FIRST PAGE"), prompt.index("SECOND SCANNED PAGE"))
        self.assertEqual(calls, [[2]])
        self.assertEqual(result["ai"]["ocr_documents"], ["民事起诉状.pdf"])

    def test_incomplete_ocr_and_missing_complaint_report_partial_results(self):
        docx(self.root / "授权委托书.docx", "受委托人：张三")
        self.answer = {"agents": [{"name": "张三"}]}
        async def run():
            job = await self.scan()
            return await self.extract(job["id"])
        result = asyncio.run(run())
        self.assertEqual(result["ai"]["status"], "partial")
        self.assertTrue(any("未读取到起诉状" in note for note in result["ai"]["review_notes"]))

    def test_unreadable_scanned_page_is_reported_instead_of_silent_success(self):
        path = self.root / "民事起诉状.pdf"
        pdf = fitz.open()
        pdf.new_page().insert_text((30, 80), "FIRST PAGE")
        pdf.new_page()
        pdf.save(path)
        pdf.close()
        self.parser = lambda _: {"needs_ocr": True, "content": "", "ocr_pages": [2]}
        async def run():
            job = await self.scan()
            return await self.extract(job["id"])
        with patch.object(filing_documents, "_read_pdf", return_value="FIRST PAGE"), patch.object(filing, "_local_ocr_text", return_value=""):
            result = asyncio.run(run())
        self.assertEqual(result["ai"]["status"], "partial")
        self.assertTrue(any("扫描页未完整识别：2" in note for note in result["ai"]["review_notes"]))

    def test_civil_visual_model_reads_only_missing_pages_and_never_falls_back_on_failure(self):
        path = self.root / "民事起诉状.pdf"
        with fitz.open() as doc:
            doc.new_page().insert_text((48, 60), "Native text contract claim " * 5)
            doc.new_page()
            doc.save(str(path))
        self.parser = lambda _: {"content": "Native text contract claim", "ocr_pages": [2], "needs_ocr": True}
        job = asyncio.run(self.scan())
        vision = AsyncMock(side_effect=[[{"chunk_text": "示例扫描页中的诉讼请求"}], HTTPException(422, "原页读取失败")])
        with patch("backend.ai_capabilities.resolve_image_input", new=AsyncMock(return_value=True)), \
                patch("backend.file_vision.read_visual_pages", vision), \
                patch.object(filing, "_local_ocr_text", side_effect=AssertionError("unexpected OCR")):
            result = asyncio.run(self.extract(job["id"]))
            self.assertIn("示例扫描页中的诉讼请求", self.messages[-1]["content"])
            self.assertEqual(result["ai"]["vision_documents"], [path.name])
            self.assertEqual(vision.await_args.args[0][0]["visual_pages"], [1])
            failed = asyncio.run(self.extract(job["id"]))
        self.assertEqual(vision.await_count, 2)
        self.assertEqual(failed["ai"]["status"], "partial")
        self.assertTrue(any("原页识读未完成" in message and "2" in message
                            for message in failed["ai"]["source_issues"]))

    def test_civil_selects_only_current_authorization_and_documents(self):
        docx(self.root / "民事起诉状.docx", "本次起诉状")
        docx(self.root / "旧版民事起诉状.docx", "OLD-COMPLAINT")
        authority = self.root / "授权委托书.docx"
        docx(authority, "委托人：示例甲公司", "受委托人：示例乙")
        with self.get_db() as conn:
            for name, body in (("示例甲", "OLD-CERT"), ("示例乙", "NEW-CERT")):
                path = Path(self.temp.name) / (name + ".docx")
                docx(path, body)
                conn.execute("INSERT INTO automated_filing_lawyer_certificates(agent_name,file_path,file_name,updated_at) VALUES(?,?,?,?)",
                             (name, str(path), path.name, "2026-01-01"))
            conn.commit()
        job = asyncio.run(self.scan())
        for item in job["materials"]:
            if "旧版" in item["name"]:
                item["selected"] = False
            if item.get("agent_name") == "示例甲":
                item["selected"] = True
        self.answer = {"agents": [{"name": "示例乙", "practice_number": "LAW-B"}],
                       "plaintiffs": [{"name": "示例甲公司", "document_number": "EXAMPLE-A"},
                                      {"name": "示例乙公司", "document_number": "EXAMPLE-B"}]}
        asyncio.run(self.scan(job_id=job["id"], expected_revision=job["revision"], materials=job["materials"],
                              facts={"agents": [{"name": "示例甲", "practice_number": "LAW-A"}]}))
        result = asyncio.run(self.extract(job["id"]))
        self.assertNotIn("OLD-COMPLAINT", self.messages[-1]["content"])
        self.assertNotIn("OLD-CERT", self.messages[-1]["content"])
        self.assertIn("NEW-CERT", self.messages[-1]["content"])
        self.assertEqual([agent["name"] for agent in result["facts"]["agents"]], ["示例乙"])
        self.assertEqual(result["facts"]["agents"][0]["represented_numbers"], ["EXAMPLE-A"])
        self.assertEqual(result["facts"]["representation_mode"], "lawyer_agent")
        self.assertEqual([item["agent_name"] for item in result["materials"]
                          if item.get("persistent") and item["selected"]], ["示例乙"])

    def test_only_authorized_lawyer_certificate_is_read_from_library(self):
        docx(self.root / "民事起诉状.docx", "示例起诉状")
        docx(self.root / "授权委托书.docx", "受委托人：张三")
        authorized = Path(self.temp.name) / "authorized.docx"
        unrelated = Path(self.temp.name) / "unrelated.docx"
        docx(authorized, "AUTHORIZED-CERTIFICATE")
        docx(unrelated, "UNRELATED-CERTIFICATE")
        with self.get_db() as conn:
            conn.executemany("INSERT INTO automated_filing_lawyer_certificates(agent_name,file_path,file_name,updated_at) VALUES(?,?,?,?)",
                             [("张三", str(authorized), authorized.name, "2026-01-01"),
                              ("李四", str(unrelated), unrelated.name, "2026-01-01")])
            conn.commit()
        self.answer = {"agents": [{"name": "张三", "practice_number": "CERT-ID"}]}
        async def run():
            job = await self.scan()
            return await self.extract(job["id"])
        result = asyncio.run(run())
        prompt = self.messages[-1]["content"]
        self.assertIn("AUTHORIZED-CERTIFICATE", prompt)
        self.assertNotIn("UNRELATED-CERTIFICATE", prompt)
        self.assertEqual(result["facts"]["agent"]["practice_number"], "CERT-ID")
        self.assertTrue(next(item for item in result["materials"] if item.get("agent_name") == "张三")["selected"])
        self.assertFalse(next(item for item in result["materials"] if item.get("agent_name") == "李四")["selected"])

    def test_metadata_only_response_fails_without_claiming_success(self):
        docx(self.root / "民事起诉状.docx", "示例起诉状")
        self.answer = {"review_notes": ["没有提取到字段"]}
        async def run():
            job = await self.scan()
            with self.assertRaises(HTTPException) as raised:
                await self.extract(job["id"])
            self.assertEqual(raised.exception.status_code, 502)
            return self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}")](job["id"])
        self.assertEqual(asyncio.run(run())["ai"], {})

    def test_truncated_model_response_is_rejected_with_explanation(self):
        # Import the full app in a fresh process: Python 3.8 integrations can
        # otherwise bind startup locks to an event loop closed by earlier tests.
        script = '''
import asyncio
from unittest.mock import AsyncMock, patch
from fastapi import HTTPException
from backend import main
payload = {"choices": [{"message": {"content": '{"court_name":"示例法院"}'}, "finish_reason": "length"}]}
call = AsyncMock(return_value=(payload, "example-model"))
with patch.object(main.ai_config_module, "effective_purpose_model", return_value="example-model"), \\
     patch.object(main, "ALLOWED_MODELS", {"example-model"}), \\
     patch.object(main, "_call_ai_with_fallback", call):
    try:
        asyncio.run(main._automated_filing_call_ai("example-model", [{"role":"user", "content":"示例"}]))
    except HTTPException as exc:
        assert "输出长度限制" in exc.detail
    else:
        raise AssertionError("truncated response was accepted")
assert call.await_args.kwargs["max_tokens"] == 4000
'''
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_filing_image_transport_keeps_the_model_resolved_for_the_original_pages(self):
        script = '''
import asyncio
from unittest.mock import AsyncMock, patch
from backend import main
messages = [{"role": "user", "content": [
    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,eA=="}},
]}]
payload = {"choices": [{"message": {"content": "示例证件"}, "finish_reason": "stop"}]}
call = AsyncMock(return_value=(payload, "deepseek-flash"))
with patch.object(main.ai_config_module, "effective_purpose_model", return_value="deepseek-v4-pro"), \
     patch.object(main, "_call_ai_with_fallback", call):
    result = asyncio.run(main._automated_filing_call_ai("deepseek-flash", messages))
assert result == ("示例证件", "", "deepseek-flash")
assert call.await_args.args == ("deepseek-flash", messages)
'''
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_sources_include_agent_documents_but_not_unselected_library_certificate(self):
        items = [{"name": category, "category": category, "path": "/" + category, "readable": True, "size_bytes": 1}
                 for category in ("complaint", "authority", "agent_identity", "lawyer_certificate", "law_firm_letter", "identity", "evidence")]
        items.append({"name": "other-lawyer", "category": "lawyer_certificate", "path": "/other", "readable": True,
                      "persistent": True, "selected": False, "size_bytes": 1})
        categories = [item["category"] for item in filing._ai_source_materials(items)]
        self.assertEqual(categories, ["complaint", "authority", "agent_identity", "lawyer_certificate", "law_firm_letter", "identity"])

    def test_court_field_mismatches_and_address_ambiguity_are_visible(self):
        facts = {"case_name": "示例案件", "lawsuit_request": "示例请求", "claim_amount": "3000",
                 "party_details": {"plaintiffs": [{"name": "示例公司", "identity_type": "legal_entity",
                                                     "document_number": "ID-1", "address": "示例地址"}]}}
        basic = filing._filing_basic_warnings(facts, {"ajmc": "", "ssqq": "", "sqbdje": "0"})
        parties = filing._filing_party_warnings(facts, [{"id": "1", "ssdw": filing.PARTY_ROLE_CODES["plaintiffs"],
                                                         "dsrlx": filing.LEGAL_ENTITY_CODE, "dwmc": "示例公司"}])
        self.assertEqual(len(basic), 2)
        self.assertFalse(any("诉讼请求" in item or "事实与理由" in item for item in basic))
        self.assertTrue(any("证件号码" in item for item in parties))
        self.assertTrue(any("住所地" in item for item in parties))
        records = [{"bh": "one", "address": "甲地"}, {"bh": "two", "address": "乙地"}]
        self.assertEqual(filing._service_address_choice(records, {"address": "乙地"}), ("two", ""))
        with self.assertRaises(HTTPException):
            filing._service_address_choice(records, {"address": "丙地"})
        address_id, warning = filing._service_address_choice([{"bh": "opaque"}], {"address": "甲地"})
        self.assertEqual(address_id, "opaque")
        self.assertIn("无法自动核对", warning)

    def test_service_confirmation_uses_uniquely_matched_court_address(self):
        async def run():
            job = await self.scan()
            self.save_facts(job["id"], {"api_draft_id": "draft", "service_contact": {"mobile": "13800000000", "address": "示例市示例区示例路8号A座16层", "email": "old@example.invalid"}})
            slot = {"id": "service", "ssclid": "service", "clmc": filing.MATERIAL_SLOT_NAMES["service_address"], "wjs": []}
            writes = []
            async def api(method, path, payload=None):
                if path.endswith("/yjsd/list"):
                    return [{"bh": "one", "address": "甲地"}, {"bh": "two", "dz": "440100000000", "dzMc": "示例省示例市示例区", "xxdz": "示例市示例区示例路8号Ａ座16楼"}]
                if path.endswith("/dzqmList"):
                    return [{"version": "example", "osspath": "signature"}]
                if path.endswith("/ssclfj/upload"):
                    writes.append(payload)
                    slot["wjs"].append({"id": "generated"})
                    return {}
                return {"layy": {"id": "draft", "fyid": "court"}, "dsrs": [], "dlrs": [], "sscls": [slot]}
            route = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/api-execute/service-address")]
            with patch.object(filing, "_active_account_id", return_value="test-account"), patch.object(filing, "automated_filing_api_call", side_effect=api):
                result = await route(job["id"])
            return result, writes
        result, writes = asyncio.run(run())
        self.assertEqual(result["status"], "api_service_address_generated")
        self.assertEqual(writes[0]["sddzxxId"], "two")
        self.assertEqual(writes[0]["sjhm"], "13800000000")
        self.assertEqual(writes[0]["email"], "")

    def test_split_court_address_rejects_real_conflicts_and_ambiguous_matches(self):
        record = {"bh": "one", "dz": "440100000000", "dzMc": "示例省示例市示例区", "xxdz": "示例路8号Ａ座16楼"}
        self.assertEqual(filing._service_address_choice([record], {"address": "示例市示例区示例路8号A座16层"}), ("one", ""))
        for address in ("示例市示例区示例路8号A座17层", "另一省示例市示例区示例路8号A座16层", "示例市示例区示例路9号A座16层"):
            with self.subTest(address=address), self.assertRaises(HTTPException):
                filing._service_address_choice([record], {"address": address})
        with self.assertRaises(HTTPException):
            filing._service_address_choice([record, {**record, "bh": "two"}], {"address": "示例市示例区示例路8号A座16层"})

    def test_basic_info_stage_records_readback_warnings(self):
        async def run():
            job = await self.scan()
            self.save_facts(job["id"], {"api_draft_id": "draft", "cause": "示例纠纷", "case_name": "示例案名",
                                        "lawsuit_request": "示例请求", "claim_amount": "3000"})
            async def api(method, path, payload=None):
                return {} if method == "PATCH" else {"layy": {"id": "draft", "laayMz": "code", "ajmc": "", "ssqq": ""}}
            route = self.app.routes[("POST", "/api/automated-filing/jobs/{job_id}/api-execute/basic-info")]
            with patch.object(filing, "_active_account_id", return_value="test-account"), \
                    patch.object(filing, "_official_civil_cause", new=AsyncMock(return_value=("示例纠纷", "code"))), \
                    patch.object(filing, "automated_filing_api_call", side_effect=api):
                await route(job["id"])
            return self.app.routes[("GET", "/api/automated-filing/jobs/{job_id}/execution-status")](job["id"])
        status = asyncio.run(run())
        self.assertTrue(any("案件名称" in warning for warning in status["field_warnings"]))
        self.assertFalse(any("诉讼请求" in warning for warning in status["field_warnings"]))


if __name__ == "__main__":
    unittest.main()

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

from backend import automated_filing as filing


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
    def __init__(self, body): self.body = body
    async def json(self): return self.body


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

    def test_execution_run_is_isolated_and_blocks_edits_while_running(self):
        from backend import execution_court
        docx(self.root / "执行申请书.docx", "申请执行人：示例公司")

        async def scenario():
            job = await self.scan(filing_kind='execution')
            started, release = asyncio.Event(), asyncio.Event()
            async def writer(facts, materials, state, api, upload, checkpoint):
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

    def test_execution_defaults_only_empty_contacts_from_one_saved_pair(self):
        from backend import execution_court

        docx(self.root / "执行申请书.docx", "申请执行人：示例公司")
        pair = {"mobile": "13800000000", "address": "示例送达地址"}
        base = "/api/automated-filing"
        references = self.app.routes[("GET", f"{base}/reference-data")]
        save_contact = self.app.routes[("POST", f"{base}/reference-data/service-contacts")]
        save = self.app.routes[("POST", f"{base}/jobs/{{job_id}}/execution-save")]
        run = self.app.routes[("POST", f"{base}/jobs/{{job_id}}/execution-run")]
        detail = self.app.routes[("GET", f"{base}/jobs/{{job_id}}")]

        async def scenario():
            applicant = {"name": "示例公司", "mobile": ""}
            empty = {"mobile": "", "address": ""}
            partial = {"mobile": "13800000001", "address": ""}
            job = await self.scan(filing_kind="execution")
            self.save_facts(job["id"], {
                "applicants": [applicant], "service_contact": empty,
                "execution_run": {"draft_id": "example-draft", "phase": "complete"},
            })
            await save_contact(Request(pair))
            self.assertEqual(references()["execution_default_service_contact"], pair)
            self.assertEqual(detail(job["id"])["facts"]["service_contact"], empty)

            async def verify_after_run(expected):
                completed = asyncio.Event()

                async def writer(facts, materials, state, api, upload, checkpoint):
                    self.assertEqual(facts["service_contact"], expected)
                    self.assertEqual(facts["applicants"], [applicant])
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
            await save_contact(Request({"mobile": pair["mobile"], "address": "另一处送达地址"}))
            self.assertIsNone(references()["execution_default_service_contact"])
            await save(job["id"], Request({"expected_revision": current["revision"],
                                          "facts": {"service_contact": empty}}))
            await verify_after_run(empty)

        asyncio.run(scenario())

    def test_execution_checkpoint_survives_service_restart(self):
        from backend import execution_court

        docx(self.root / "执行申请书.docx", "申请执行人：示例公司")
        checkpoint_keys = {
            "draft_id": "example-draft",
            "stage": "materials",
            "uploaded": [{"slot": "执行申请书", "name": "example.pdf", "size": 128, "mtime_ns": 500}],
        }

        async def first_process():
            job = await self.scan(filing_kind="execution")
            saved = asyncio.Event()

            async def writer(facts, materials, state, api, upload, checkpoint):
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

            async def writer(facts, materials, state, api, upload, checkpoint):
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
        job = asyncio.run(self.scan(filing_kind='execution'))
        self.answer = {'court_name': '示例法院', 'execution_reason': '示例执行理由', 'target_types': '金钱给付', 'monetary_amount': '120.50', 'applicants': [{'name': '示例甲'}]}
        async def read_pages(files, model, call_ai):
            self.assertEqual(files[0]['visual_pages'], [0])
            return [{'chunk_text': '申请执行人：示例甲'}]
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', side_effect=read_pages), \
             patch.object(filing, '_local_ocr_text', side_effect=AssertionError('unexpected OCR')):
            result = asyncio.run(self.extract(job['id']))
        self.assertEqual(result['facts']['applicants'][0]['name'], '示例甲')
        self.assertEqual(result['facts']['execution_reason'], '示例执行理由')
        self.assertEqual(result['facts']['monetary_amount'], '120.50')
        self.assertEqual(result['ai']['vision_documents'], ['执行申请书.png'])
        with patch('backend.ai_capabilities.resolve_image_input', new=AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', new=AsyncMock(side_effect=HTTPException(502, 'vision failed'))), \
             patch.object(filing, '_local_ocr_text', side_effect=AssertionError('unexpected OCR')):
            with self.assertRaises(HTTPException):
                asyncio.run(self.extract(job['id']))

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
        with patch.object(filing, "_read_pdf", return_value="FIRST PAGE"), patch.object(filing, "_local_ocr_text", side_effect=local_ocr):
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
        with patch.object(filing, "_read_pdf", return_value="FIRST PAGE"), patch.object(filing, "_local_ocr_text", return_value=""):
            result = asyncio.run(run())
        self.assertEqual(result["ai"]["status"], "partial")
        self.assertTrue(any("扫描页未完整识别：2" in note for note in result["ai"]["review_notes"]))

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
                    return [{"bh": "one", "address": "甲地"}, {"bh": "two", "dz": "440100000000", "dzMc": "示例省示例市示例区", "xxdz": "示例路8号Ａ座16楼"}]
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

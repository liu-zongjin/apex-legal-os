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

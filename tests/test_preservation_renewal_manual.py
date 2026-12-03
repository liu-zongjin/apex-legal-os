import asyncio
import datetime as dt
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

from backend.case_automation import bind_case_folder
from backend.preservation_renewals import PreservationRenewals, register_manual_routes
from tests.case_manager_fixture import case_manager_client


class ManualPreservationRenewalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.folder = root / "case"
        self.folder.mkdir()
        remote, self.db = case_manager_client(root / "cases.db")
        self.addCleanup(remote.close)
        self.remote = remote
        with self.db() as conn:
            conn.execute("""INSERT INTO case_manager_cases(id,title,case_type,created_at,updated_at)
                VALUES (1,'匿名案件','合同纠纷','now','now')""")
            conn.execute("""INSERT INTO case_manager_parties(case_id,party_group,role,name,created_at,updated_at)
                VALUES (1,'client','申请人','示例公司','now','now')""")
        bind_case_folder(self.db, 1, str(self.folder), self.folder, self.folder.stat())
        self.today = dt.date(2026, 12, 4)
        self.calls = []
        self.gate = None
        self.facts = ["示例公司因合同履行争议申请了财产保全。"]

        async def model(name, messages, **kwargs):
            self.calls.append(json.loads(messages[-1]["content"]))
            if self.gate:
                await asyncio.get_running_loop().run_in_executor(None, self.gate.wait, 5)
            content = json.dumps({"facts": self.facts})
            return {"choices": [{"message": {"content": content}}]}, name

        self.worker = PreservationRenewals(self.db, model, None, None, lambda: "deepseek-flash", lambda: self.today)
        register_manual_routes(remote.app, self.worker)
        remote.app.add_event_handler("shutdown", self.worker.stop)
        self.local = TestClient(remote.app, base_url="http://localhost", client=("127.0.0.1", 12843))
        self.addCleanup(self.local.close)

    def add(self, days):
        deadline = (self.today + dt.timedelta(days=days)).isoformat()
        result = self.local.post("/api/case-manager/preservations", json={
            "case_id": 1, "title": "匿名案件", "preservation_type": "冻结", "asset_content": "测试账户余额",
            "renewal_court": "某市某区人民法院", "deadline_at": deadline,
        })
        self.assertEqual(result.status_code, 200, result.text)
        item_id = result.json()["id"]
        return item_id, f"/api/case-manager/preservations/{item_id}/renewal", {"case_id": 1, "deadline": deadline}

    def finish(self, route, context):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            response = self.local.get(route, params=context)
            self.assertEqual(response.status_code, 200, response.text)
            latest = response.json()
            if latest["renewal_status"] != "processing":
                return latest
            time.sleep(0.01)
        self.fail("续封任务未在测试限时内结束")

    def test_generated_ahead_of_automatic_window_without_duplicate_or_overwrite(self):
        with self.local:
            self.gate = threading.Event()
            _, route, context = self.add(90)
            self.assertEqual(self.remote.post(f"{route}/generate", json=context).status_code, 403)
            self.assertEqual(self.local.get(route, params=context).json()["renewal_status"], "")
            try:
                for _ in range(2):
                    response = self.local.post(f"{route}/generate", json=context)
                    self.assertEqual(response.status_code, 202, response.text)
                    self.assertEqual(response.json()["renewal_status"], "processing")
            finally:
                self.gate.set()
            state = self.finish(route, context)
            self.assertEqual(state["renewal_status"], "generated", state)
            self.assertIn("签字并邮寄", state["renewal_message"])
            self.assertNotIn("自动", state["renewal_message"])
            document_path = self.folder / state["renewal_file"]
            self.assertTrue(any("测试账户余额" in paragraph.text for paragraph in Document(document_path).paragraphs))
            document_path.write_bytes(b"user-draft-edit")
            second = self.local.post(f"{route}/generate", json=context)
            self.assertEqual(second.status_code, 200, second.text)
            self.assertEqual(second.json()["renewal_file"], state["renewal_file"])
            self.assertEqual(list(self.folder.glob("*.docx")), [document_path])
            self.assertEqual(document_path.read_bytes(), b"user-draft-edit")
            self.assertEqual(len(self.calls), 1)

    def test_manual_retry_bypasses_failed_backoff_and_uses_past_deadline_wording(self):
        with self.local:
            _, route, context = self.add(-2)
            self.facts = []
            self.assertEqual(self.local.post(f"{route}/generate", json=context).status_code, 202)
            self.assertEqual(self.finish(route, context)["renewal_status"], "failed")
            self.facts = ["法院曾就该合同争议采取财产保全措施。"]
            self.assertEqual(self.local.post(f"{route}/generate", json=context).status_code, 202)
            state = self.finish(route, context)
            self.assertEqual(state["renewal_status"], "generated", state)
            text = "\n".join(p.text for p in Document(self.folder / state["renewal_file"]).paragraphs)
            self.assertIn("期限截至2026年12月2日", text)
            self.assertNotIn("将于2026年12月2日届满", text)
            self.assertEqual(len(self.calls), 2)

    def test_stale_context_is_rejected_and_edit_during_generation_prevents_output(self):
        with self.local:
            item_id, route, context = self.add(15)
            stale = {**context, "deadline": "2027-02-01"}
            self.assertEqual(self.local.post(f"{route}/generate", json=stale).status_code, 409)
            self.assertEqual(self.local.get(route, params=stale).status_code, 409)
            self.gate = threading.Event()
            try:
                self.assertEqual(self.local.post(f"{route}/generate", json=context).status_code, 202)
                asyncio.run(self.worker.scan())
                with self.db() as conn:
                    conn.execute("UPDATE case_manager_preservations SET asset_content='发生修改' WHERE id=?", (item_id,))
            finally:
                self.gate.set()
            state = self.finish(route, context)
            self.assertEqual(state["renewal_status"], "failed", state)
            self.assertIn("已变化", state["renewal_message"])
            self.assertEqual(list(self.folder.glob("*.docx")), [])
            self.assertLessEqual(len(self.calls), 1)

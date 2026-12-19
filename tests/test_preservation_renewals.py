"""Exercise scheduled renewals through case APIs, an isolated DB and real Word output."""
import asyncio
import datetime as dt
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from docx import Document
from fastapi.testclient import TestClient

from backend.case_automation import bind_case_folder, store_case_file
from backend.matter_local_links import add_renewal_notices
from backend.preservation_renewals import PreservationRenewals, home_renewals
from tests.case_manager_fixture import case_manager_client


class PreservationRenewalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.client, self.db = case_manager_client(self.root / "cases.db")
        self.addCleanup(self.client.close)
        self.local = TestClient(self.client.app, base_url="http://localhost", client=("127.0.0.1", 12345))
        self.addCleanup(self.local.close)
        self.folder = self.root / "匿名案件"
        self.folder.mkdir()
        self.today = dt.date(2026, 12, 3)
        self.expected = self.today + dt.timedelta(days=45)
        self.calls = []
        self.facts = ["示例公司与测试公司因合同履行产生争议，法院已采取财产保全措施。"]
        self.accounts = None
        self.worker = PreservationRenewals(
            self.db, self.call_ai, lambda path: {"content": path.read_text(encoding="utf-8")},
            None, lambda: "deepseek-flash", lambda: self.today,
        )
        with self.db() as conn:
            conn.execute("""INSERT INTO case_manager_cases(id,title,case_type,created_at,updated_at)
                VALUES (1,'匿名案件','合同纠纷','now','now')""")
            conn.executemany("""INSERT INTO case_manager_parties(case_id,party_group,role,name,created_at,updated_at)
                VALUES (1,?,?,?,'now','now')""", [
                ("client", "申请人", "示例公司"), ("opponent", "被申请人", "测试公司"),
            ])
            conn.execute("""INSERT INTO case_manager_case_numbers(case_id,number_type,case_no,court,created_at,updated_at)
                VALUES (1,'一审','（2026）虚0101民初7号','示例市示例区人民法院','now','now')""")
        bind_case_folder(self.db, 1, str(self.folder), self.folder, self.folder.stat())

    async def call_ai(self, model, messages, **kwargs):
        self.calls.append(json.loads(messages[-1]["content"]))
        result = {"facts": self.facts, "accounts": self.accounts}
        await asyncio.sleep(0)
        return {"choices": [{"message": {"content": json.dumps(result)}}]}, model

    def add(self, deadline=None, **fields):
        response = self.local.post("/api/case-manager/preservations", json={
            "case_id": 1, "title": "匿名案件", "preservation_type": "冻结", "asset_content": "测试公司账户余额",
            "deadline_at": (deadline or self.expected).isoformat(), **fields,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def items(self):
        with self.db() as conn:
            return home_renewals(conn, self.today)

    def retry(self):
        with self.db() as conn:
            conn.execute("UPDATE case_manager_preservation_renewals SET retry_at=''")

    def test_exact_threshold_concurrent_scans_and_local_open(self):
        item_id = self.add()
        self.add(self.expected + dt.timedelta(days=1))
        self.add(self.today - dt.timedelta(days=1))
        self.add(preservation_type="解除保全")
        self.assertEqual(self.items(), [])

        async def tick():
            await asyncio.gather(self.worker.scan(), self.worker.scan())
            await self.worker.scan()

        asyncio.run(tick())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(list(self.folder.glob("*.docx"))), 1)
        item, = self.items()
        self.assertEqual((item["id"], item["renewal_status"]), (item_id, "generated"))
        self.assertIn("签字并邮寄", item["summary"])
        self.assertNotIn(str(self.folder), item["renewal_file"])
        document = Document(self.folder / item["renewal_file"])
        content = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("示例市示例区人民法院", content)
        self.assertIn("测试公司账户余额", content)
        self.assertNotIn("word/header1.xml", [str(part.partname).lstrip("/") for part in document.part.package.parts])
        route = f"/api/case-manager/preservations/{item_id}/renewal/open-folder"
        self.assertEqual(self.client.post(route).status_code, 403)
        with patch("backend.preservation_renewals.has_opener", return_value=True), patch(
            "backend.preservation_renewals.run_desktop"
        ) as opener:
            self.assertEqual(self.local.post(route).status_code, 200)
            self.assertEqual(opener.call_args.args[0], ["open", str(self.folder)])
            (self.folder / item["renewal_file"]).unlink()
            self.assertEqual(self.local.post(route).status_code, 404)

    def test_arbitration_requires_original_court_and_uses_only_tagged_material(self):
        self.facts = ["示例公司与测试公司因合同纠纷一案，示例仲裁委员会已受理（2026）示仲7号仲裁。"]
        self.accounts = [["测试公司", "123456789", "示例银行"], ["无关公司", "987654321", "虚构银行"]]
        notice = self.root / "notice.txt"
        notice.write_text("另一市示例区人民法院\n财产保全情况告知书\n（2026）虚0202执保8号", encoding="utf-8")
        application = self.root / "application.txt"
        application.write_text("申请人：示例公司\n此致\n另一市示例区人民法院", encoding="utf-8")
        unrelated = self.root / "unrelated.txt"
        unrelated.write_text("不得发送这段通用快捷方式文本", encoding="utf-8")
        with self.db() as conn:
            conn.execute("UPDATE case_manager_cases SET current_stage='仲裁' WHERE id=1")
            conn.execute("""INSERT INTO case_manager_case_numbers(case_id,number_type,case_no,court,created_at,updated_at)
                VALUES (1,'仲裁','（2026）示仲7号','示例仲裁委员会','now','now')""")
        fields = {"asset_content": "户名：测试公司；账号：123456789；开户行：示例银行"}
        item_id = self.add(**fields)
        links_url = f"/api/case-manager/matters/preservations/{item_id}/local-links"
        self.assertEqual(self.local.post(links_url, json={"path": str(unrelated)}).status_code, 200)
        asyncio.run(self.worker.scan())
        self.assertEqual(len(self.calls), 0)
        self.assertEqual(self.items()[0]["renewal_status"], "failed")
        self.assertIn("原保全法院", self.items()[0]["summary"])

        changes = {
            **fields, "case_id": 1, "title": "匿名案件", "preservation_type": "冻结",
            "deadline_at": self.expected.isoformat(),
            "renewal_materials": {"preservation_notice": str(notice), "initial_application": str(application)},
        }
        edit_url = f"/api/case-manager/preservations/{item_id}"
        self.assertEqual(self.client.put(edit_url, json=changes).status_code, 403)
        response = self.local.put(edit_url, json=changes)
        self.assertEqual(response.status_code, 200, response.text)
        asyncio.run(self.worker.scan())
        call, = self.calls
        self.assertEqual(call["原保全法院"], "另一市示例区人民法院")
        self.assertEqual(set(call["绑定材料"]), {"财产保全情况告知书", "原财产保全申请书"})
        self.assertNotIn(str(self.root), str(call))
        link_roles = {link["reference_role"] for link in self.local.get(links_url).json()["items"]}
        self.assertEqual(link_roles, {"", "preservation_notice", "initial_application"})
        row, = self.client.get("/api/case-manager/preservations").json()["items"]
        self.assertEqual(row["renewal_material_count"], 2)
        self.assertEqual(row["renewal_status"], "generated")
        document = Document(self.folder / row["renewal_file"])
        self.assertEqual(len(document.tables[0].rows), 2)
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        for token in ("仲裁案号:（2026）示仲7号", "保全案号：（2026）虚0202执保8号", "另一市示例区人民法院"):
            self.assertIn(token, text)

    def archive(self, name, content):
        file = store_case_file(self.db, 1, "court_document", name, content, source_type="judicial_message")
        return Path(file["absolute_path"])

    def test_judicial_materials_supplement_manual_slots_and_reach_scheduled_document(self):
        import fitz

        with fitz.open() as pdf:
            pdf.new_page().insert_text((52, 75), "虚构市西区人民法院查封裁定书\n（2026）虚0202执保8号", fontname="china-s")
            order = self.archive("查封裁定.pdf", pdf.tobytes())
        notice = self.archive("财产保全告知书.txt", "财产保全告知书\n（2026）虚0202执保8号\n已办理登记".encode())
        assets = self.archive("查封财产清单.txt", "查封财产清单\n测试公司名下示例房产，查封至2027年1月17日。".encode())
        unrelated = self.archive("其它材料.txt", "不关联的材料".encode())
        manual = self.root / "手动告知书.txt"
        manual.write_text("手动选择的情况说明", encoding="utf-8")
        application = self.root / "原申请书.txt"
        application.write_text("申请人：示例公司", encoding="utf-8")
        fields = {"preservation_type": "查封", "asset_content": "测试公司名下示例房产"}
        item_id = self.add(**fields, renewal_materials={"preservation_notice": str(manual)})
        links_url = f"/api/case-manager/matters/preservations/{item_id}/local-links"
        for file in (unrelated, assets):
            self.assertEqual(self.local.post(links_url, json={"path": str(file)}).status_code, 200)
        with self.db() as conn:
            self.assertEqual(add_renewal_notices(conn, item_id, [order, notice, assets, order, manual]), 3)
            self.assertEqual(add_renewal_notices(conn, item_id, [order, assets]), 0)
        edit = self.local.put(f"/api/case-manager/preservations/{item_id}", json={
            **fields, "case_id": 1, "title": "匿名案件", "deadline_at": self.expected.isoformat(),
            "renewal_materials": {"initial_application": str(application)},
        })
        self.assertEqual(edit.status_code, 200, edit.text)
        links = {link["path"]: link["reference_role"] for link in self.local.get(links_url).json()["items"]}
        self.assertEqual(links, {
            str(order): "judicial_preservation", str(assets): "judicial_preservation",
            str(notice): "judicial_preservation", str(unrelated): "",
            str(manual): "preservation_notice", str(application): "initial_application",
        })
        asyncio.run(self.worker.scan())
        asyncio.run(self.worker.scan())
        self.assertEqual(self.worker.status(item_id)["renewal_status"], "generated")
        call, = self.calls
        self.assertEqual(call["原保全法院"], "虚构市西区人民法院")
        self.assertEqual(call["绑定材料"]["原财产保全申请书"], "申请人：示例公司")
        self.assertEqual(call["绑定材料"]["财产保全情况告知书"], "手动选择的情况说明")
        delivered = call["绑定材料"]["司法送达保全文书"]
        for token in ("查封裁定书", "已办理登记", "查封财产清单"):
            self.assertIn(token, delivered)
        self.assertNotIn("不关联的材料", str(call))
        self.assertNotIn(str(self.root), str(call))
        document, = self.folder.glob("*.docx")
        text = "\n".join(p.text for p in Document(document).paragraphs)
        for token in ("虚构市西区人民法院", "（2026）虚0202执保8号", "续行查封", "测试公司名下示例房产", "2027年1月17日"):
            self.assertIn(token, text)

    def test_judicial_role_requires_confirmation_and_rejects_replacement_or_case_change(self):
        item_id = self.add()
        notice = self.archive("查封清单.txt", "已归档的查封清单".encode())
        links_url = f"/api/case-manager/matters/preservations/{item_id}/local-links"
        self.assertEqual(self.local.post(links_url, json={
            "path": str(notice), "reference_role": "judicial_preservation",
        }).status_code, 400)
        with self.db() as conn:
            add_renewal_notices(conn, item_id, [notice])
            conn.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES (2,'另一案件','now','now')")
        notice.write_text("被替换的内容", encoding="utf-8")
        asyncio.run(self.worker.scan())
        self.assertIn("归档记录不一致", self.worker.status(item_id)["renewal_message"])
        self.assertEqual(self.calls, [])
        self.assertEqual(list(self.folder.glob("*.docx")), [])
        moved = self.local.put(f"/api/case-manager/preservations/{item_id}", json={
            "case_id": 2, "title": "另一案件", "preservation_type": "查封",
            "asset_content": "示例房产", "deadline_at": self.expected.isoformat(),
        })
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(self.local.get(links_url).json()["items"], [])
        self.assertTrue(notice.exists())

    def test_judicial_scan_uses_local_ocr_only_for_a_text_only_model(self):
        from PIL import Image

        image = io.BytesIO()
        Image.new("RGB", (128, 128), "white").save(image, "PNG")
        notice = self.archive("扫描告知书.png", image.getvalue())
        item_id = self.add()
        with self.db() as conn:
            add_renewal_notices(conn, item_id, [notice])

        self.worker.read_vision = AsyncMock(side_effect=RuntimeError("simulated vision failure"))
        with patch("backend.preservation_renewals.ocr_image_bytes", return_value="测试市西区人民法院\n保全清单") as ocr:
            with patch("backend.preservation_renewals.resolve_image_input", return_value=True):
                asyncio.run(self.worker.scan())
                self.assertEqual(self.worker.status(item_id)["renewal_status"], "failed")
                self.worker.read_vision.assert_awaited_once()
                self.assertIn("image_url", self.worker.read_vision.await_args.args[1][-1]["content"][1])
                ocr.assert_not_called()
                self.assertEqual(self.calls, [])
            self.retry()
            with patch("backend.preservation_renewals.resolve_image_input", return_value=False):
                asyncio.run(self.worker.scan())
                ocr.assert_called_once()
        self.assertEqual(self.worker.status(item_id)["renewal_status"], "generated")
        call, = self.calls
        self.assertEqual(call["原保全法院"], "测试市西区人民法院")
        self.assertIn("本机 OCR", call["绑定材料"]["司法送达保全文书"])

    def test_restart_recovers_document_written_before_status_commit(self):
        self.add()
        actual_link = os.link

        def interrupted(source, destination):
            actual_link(source, destination)
            raise OSError("simulated error after file publish")

        with patch("backend.preservation_renewals.os.link", side_effect=interrupted):
            asyncio.run(self.worker.scan())
        self.assertEqual(self.items()[0]["renewal_status"], "failed")
        already_saved, = self.folder.glob("*.docx")
        self.assertIn("续封申请书", Document(io.BytesIO(already_saved.read_bytes())).paragraphs[0].text)
        self.retry()
        asyncio.run(self.worker.scan())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.items()[0]["renewal_status"], "generated")
        self.assertEqual(list(self.folder.glob("*.docx")), [already_saved])

    def test_edit_during_generation_cannot_publish_stale_application(self):
        item_id = self.add()
        old_model = self.worker.call_ai

        async def edit_during_generation(*args, **kwargs):
            with self.db() as conn:
                conn.execute("UPDATE case_manager_preservations SET asset_content='已修改的财产' WHERE id=?", (item_id,))
            return await old_model(*args, **kwargs)

        self.worker.call_ai = edit_during_generation
        asyncio.run(self.worker.scan())
        self.assertEqual(list(self.folder.glob("*.docx")), [])
        self.assertEqual(self.items(), [])
        self.worker.call_ai = old_model
        asyncio.run(self.worker.scan())
        row, = self.items()
        document = Document(self.folder / row["renewal_file"])
        self.assertTrue(any("已修改的财产" in paragraph.text for paragraph in document.paragraphs))

    def test_case_folder_selection_validates_and_persists_selected_file(self):
        source = self.folder / '续封资料'
        source.mkdir()
        notice = source / '告知书.txt'
        notice.write_text('示例告知书', encoding='utf-8')
        body = {
            'case_id': 1, 'title': '匿名案件', 'preservation_type': '冻结',
            'asset_content': '匿名财产', 'deadline_at': self.expected.isoformat(),
            'renewal_materials': {'preservation_notice': {'case_relative_path': '续封资料/告知书.txt'}},
        }
        response = self.local.post('/api/case-manager/preservations', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        item_id = response.json()['id']
        links = self.local.get(f'/api/case-manager/matters/preservations/{item_id}/local-links').json()['items']
        self.assertEqual(links[0]['path'], str(notice))
        outside = self.root / 'outside.txt'
        outside.write_text('不属于案件文件夹', encoding='utf-8')
        for bad_path in ('../outside.txt', str(outside), '续封资料', '不存在.txt'):
            bad = {**body, 'renewal_materials': {'preservation_notice': {'case_relative_path': bad_path}}}
            self.assertIn(self.local.put(f'/api/case-manager/preservations/{item_id}', json=bad).status_code, (400, 404))
        self.assertEqual(self.client.post('/api/case-manager/preservations', json=body).status_code, 403)
        links = self.local.get(f'/api/case-manager/matters/preservations/{item_id}/local-links').json()['items']
        self.assertEqual(links[0]['path'], str(notice))

        new_folder = self.root / '新案件文件夹'
        new_folder.mkdir()

        def rebind_after_validation(_get_db, _case_id):
            bind_case_folder(self.db, 1, str(new_folder), new_folder, new_folder.stat())
            return self.folder

        with patch('backend.case_files._bound_root', side_effect=rebind_after_validation):
            response = self.local.put(f'/api/case-manager/preservations/{item_id}', json=body)
        self.assertEqual(response.status_code, 409)
        links = self.local.get(f'/api/case-manager/matters/preservations/{item_id}/local-links').json()['items']
        self.assertEqual(links[0]['path'], str(notice))

    def test_home_cache_signature_tracks_renewal_without_duplicate_item(self):
        from backend import main

        self.today = dt.date.today()
        item_id = self.add(self.today + dt.timedelta(days=12))
        with patch.object(main, "get_db", self.db):
            before = main._home_reminder_local_signature()
            asyncio.run(self.worker.scan())
            self.assertNotEqual(before, main._home_reminder_local_signature())
            payload = main._build_home_local_reminders()
        self.assertEqual(payload["counts"]["preservation_renewals"], 1)
        self.assertEqual(payload["counts"]["preservations"], 0)
        self.assertEqual([(item["type"], item["id"]) for item in payload["items"]],
                         [("preservationRenewals", item_id)])

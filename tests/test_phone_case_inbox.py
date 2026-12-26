"""Exercise mobile receipts, cases, reminders and memos on isolated production schemas."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException

from backend import case_manager, main, phone_case_inbox as inbox
from backend.database import connect_database
from backend.database_bootstrap import init_db
from backend.phone_offline import read_cases
from backend.series_schema import ensure_series_schema


class PhoneCaseInboxTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.path = Path(self.temp) / "sample.db"
        init_db(self.path, self.db)
        services = case_manager.register_case_manager_routes(
            FastAPI(), self.db, Path(__file__).parents[1] / "frontend",
        )
        ensure_series_schema(self.db)
        self.enterContext(patch.object(main, "get_db", self.db))
        self.enterContext(patch.object(main, "case_manager_services", services))

    def db(self):
        return connect_database(self.path, close_on_exit=True)

    def reject(self, status, key, kind, data):
        with self.assertRaises(HTTPException) as caught:
            inbox.apply_case_item(key, kind, data)
        self.assertEqual(caught.exception.status_code, status)

    def create(self, **details):
        result = inbox.apply_case_item("a" * 64, "case", {"title": "示例案件", **details})
        self.assertEqual(result["case_id"], result["id"])
        return result["id"]

    def test_offline_projection_and_native_parties_numbers_audit_and_memo(self):
        case = self.create(case_number="（2026）例字第1号", court="示例法院", client="示例委托人",
                           opponent="示例对方", notes="建案备忘")
        todo = inbox.apply_case_item("b" * 64, "todo", {
            "case_id": case, "title": "交换证据", "due_date": "2027-02-10", "notes": "记得原件",
        })
        memo = inbox.apply_case_item("c" * 64, "case_note", {"case_id": case, "notes": "已核对原件"})
        self.assertEqual((todo["case_id"], memo["case_id"]), (case, case))
        with self.db() as db:
            row, = read_cases(db)
            self.assertEqual((row["client"], row["opponent"]), ("示例委托人", "示例对方"))
            self.assertEqual((row["case_number"], row["court"]), ("（2026）例字第1号", "示例法院"))
            self.assertEqual(row["todos"], ["2027-02-10 交换证据"])
            self.assertIn("已核对原件", row["notes"])
            self.assertEqual(tuple(db.execute("SELECT current_stage,memo FROM case_manager_cases").fetchone()),
                             ("", "建案备忘"))
            self.assertEqual(tuple(db.execute("SELECT id,remind_at,notes FROM case_manager_todos").fetchone()),
                             (todo["id"], "2027-02-10 09:00:00", "记得原件"))
            self.assertEqual(tuple(db.execute("SELECT id, content FROM research_case_memo_entries").fetchone()),
                             (memo["id"], "已核对原件"))
            self.assertEqual([r[0] for r in db.execute("SELECT entity_type FROM case_manager_audit_logs ORDER BY id")],
                             ["case", "todo"])
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_concurrent_retries_create_only_one_of_each_and_survive_desktop_edits(self):
        def concurrent(key, kind, data):
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: inbox.apply_case_item(key, kind, data), range(4)))
            self.assertEqual(results, [results[0]] * 4)
            return results[0]

        original = {"title": "示例原名"}
        case = concurrent("a" * 64, "case", original)
        reminder = {"title": "补交原件", "case_id": case["id"]}
        todo = concurrent("b" * 64, "todo", reminder)
        note = {"case_id": case["id"], "notes": "手机记录"}
        memo = concurrent("c" * 64, "case_note", note)
        with self.db() as db:
            db.execute("UPDATE case_manager_cases SET title='桌面已改名'")
            db.execute("UPDATE case_manager_todos SET status='completed',notes='已办理'")
            db.execute("UPDATE research_case_memo_entries SET content='桌面补正'")
        self.assertEqual(inbox.apply_case_item("a" * 64, "case", original), case)
        self.assertEqual(inbox.apply_case_item("b" * 64, "todo", reminder), todo)
        self.assertEqual(inbox.apply_case_item("c" * 64, "case_note", note), memo)
        with self.db() as db:
            self.assertEqual([r[0] for r in db.execute("SELECT title FROM case_manager_cases")], ["桌面已改名"])
            self.assertEqual([tuple(r) for r in db.execute("SELECT status, notes FROM case_manager_todos")],
                             [("completed", "已办理")])
            self.assertEqual([r[0] for r in db.execute("SELECT content FROM research_case_memo_entries")], ["桌面补正"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM phone_case_receipts").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM case_manager_audit_logs").fetchone()[0], 2)

    def test_existing_names_and_changed_payload_cannot_replace_a_desktop_record(self):
        case = self.create(notes="原文")
        self.reject(409, "a" * 64, "case", {"title": "内容不一致"})
        self.reject(409, "d" * 64, "case", {"title": "示例案件", "notes": "修改"})
        item = {"title": "核对", "case_id": case}
        inbox.apply_case_item("b" * 64, "todo", item)
        with self.db() as db:
            db.execute("UPDATE case_manager_todos SET status='completed', notes='保留'")
        self.reject(409, "e" * 64, "todo", {**item, "notes": "不要覆盖"})
        self.reject(409, "b" * 64, "case_note", {"case_id": case, "notes": "类型不符"})
        with self.db() as db:
            self.assertEqual(db.execute("SELECT memo FROM case_manager_cases").fetchone()[0], "原文")
            self.assertEqual(tuple(db.execute("SELECT status,notes FROM case_manager_todos").fetchone()),
                             ("completed", "保留"))

    def test_import_reuses_profiles_without_copying_identifiers_and_keeps_memos_plain(self):
        self.create(client="示例委托人")
        with self.db() as db:
            db.execute("UPDATE case_manager_clients SET identity_code='TEST-ONLY', address='示例地址'")
        case = inbox.apply_case_item("b" * 64, "case", {
            "title": "另一示例案件", "client": "示例委托人", "court": "示例法院",
        })["id"]
        note = "原文 <b>标题</b>\n金额 < 100 & 证据齐全"
        inbox.apply_case_item("c" * 64, "case_note", {"case_id": case, "notes": note})
        with self.db() as db:
            profile, = db.execute("SELECT id,identity_code,address FROM case_manager_clients")
            self.assertEqual(tuple(profile)[1:], ("TEST-ONLY", "示例地址"))
            self.assertEqual(tuple(db.execute("SELECT client_id,credit_code FROM case_manager_parties WHERE case_id=?",
                                              (case,)).fetchone()), (profile["id"], ""))
            self.assertNotIn("<b>", db.execute("SELECT content FROM research_case_memo_entries").fetchone()[0])
            row = next(item for item in read_cases(db) if item["id"] == case)
            self.assertEqual(row["court"], "示例法院")
            self.assertIn(note, row["notes"])

    def test_date_only_reminder_conflicts_and_deleted_items_are_not_restored_by_retries(self):
        case = self.create()
        item = {"title": "核对原件", "case_id": case, "due_date": "2028-02-29"}
        saved = inbox.apply_case_item("b" * 64, "todo", item)
        with self.db() as db:
            db.execute("UPDATE case_manager_todos SET remind_at='2028-02-29'")
        self.reject(409, "c" * 64, "todo", item)
        with self.db() as db:
            db.execute("DELETE FROM case_manager_todos")
        self.assertEqual(inbox.apply_case_item("b" * 64, "todo", item), saved)
        with self.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM case_manager_todos").fetchone()[0], 0)

    def test_rollback_after_case_receipt_and_before_memo_receipt(self):
        with patch.object(case_manager, "add_audit_log", side_effect=HTTPException(409, "模拟写入中断")):
            self.reject(409, "a" * 64, "case", {"title": "示例案件", "client": "匿名委托人"})
        with self.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM case_manager_clients").fetchone()[0], 0)
        case = self.create()
        note = {"case_id": case, "notes": "内容"}
        with patch.object(inbox, "_remember", side_effect=HTTPException(409, "模拟写入中断")):
            self.reject(409, "b" * 64, "case_note", note)
        with self.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM research_projects").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM phone_case_receipts").fetchone()[0], 1)
        self.assertGreater(inbox.apply_case_item("b" * 64, "case_note", note)["id"], 0)

    def test_series_children_require_active_child_and_parent(self):
        case = self.create()
        with self.db() as db:
            db.execute("UPDATE case_manager_cases SET case_kind='series'")
            child = db.execute("""INSERT INTO case_manager_cases(title,case_kind,parent_series_id,created_at,updated_at)
                                VALUES('示例子案','series_child',?,'old','old')""", (case,)).lastrowid
        note = {"case_id": child, "notes": "子案说明"}
        inbox.apply_case_item("b" * 64, "case_note", note)
        with self.db() as db:
            self.assertEqual(db.execute("SELECT case_id FROM research_projects").fetchone()[0], child)
            db.execute("UPDATE case_manager_cases SET source_status='archived' WHERE id=?", (case,))
        self.reject(409, "c" * 64, "case_note", note)
        self.reject(409, "d" * 64, "todo", {"case_id": child, "title": "已归档"})
        with self.db() as db:
            db.execute("UPDATE case_manager_cases SET source_status='active' WHERE id=?", (case,))
            db.execute("UPDATE case_manager_cases SET source_status='deleted' WHERE id=?", (child,))
        self.reject(409, "c" * 64, "case_note", note)

    def test_untrusted_inputs_cannot_select_paths_update_records_or_supply_invalid_dates(self):
        self.reject(422, "invalid", "case", {"title": "测试"})
        self.reject(409, "a" * 64, "case_note", {"case_id": 100, "notes": "不存在的案件"})
        for kind, data in [
            ("case", {"title": "   "}), ("case", {"title": "示例", "folder_path": "test.txt"}),
            ("case", {"title": "示例", "require_new_case": False}),
            ("case", {"title": "名" * 501}),
            ("case", {"title": "示例", "client": "同名", "opponent": "同名"}),
            ("todo", {"case_id": 1, "title": "测试", "due_date": "2027-02-29"}),
            ("todo", {"case_id": 1, "title": "测试", "status": "completed"}),
            ("case_note", {"case_id": True, "notes": "书面意见"}),
            ("case_note", {"case_id": 1, "notes": "记录", "resources_json": "[]"}),
            ("case_note", {"case_id": 1, "notes": "记" * 30001}),
            ("case_note", {"case_id": 1, "notes": ""}), ("delete", {"case_id": 1}),
        ]:
            with self.subTest(kind=kind, data=data):
                self.reject(422, "b" * 64, kind, data)

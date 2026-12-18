import datetime as dt
import sqlite3
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import judicial_automation as automation
from backend.case_automation import COURT_DOCUMENT_SUBDIR


class JudicialAutomationTests(unittest.TestCase):
    def setUp(self):
        self.profile = TemporaryDirectory()
        self.addCleanup(self.profile.cleanup)
        self.root = Path(self.profile.name)

        @contextmanager
        def get_db():
            with sqlite3.connect(self.root / "fixture.db") as conn:
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys=ON")
                yield conn

        self.get_db = get_db
        with get_db() as conn:
            conn.executescript("""CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT,source_status TEXT);
                CREATE TABLE case_manager_hearings(id INTEGER PRIMARY KEY,case_id INTEGER,hearing_at TEXT,location TEXT);
                CREATE TABLE case_manager_folder_bindings(case_id INTEGER PRIMARY KEY,subdirs_json TEXT);
                CREATE TABLE case_manager_files(id INTEGER PRIMARY KEY,case_id,category,relative_path,source_type,metadata_json);
                CREATE TABLE case_manager_message_documents(message_id,case_id,file_id,status);
                CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT);
                INSERT INTO case_manager_cases VALUES(6,'示例案件','active');
                INSERT INTO case_manager_hearings VALUES(10,6,'2027-01-15 09:15','第一法庭');""")
            automation.add_schema(conn)
        app = FastAPI()
        automation.register_routes(app, get_db)
        self.client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 56789))

    def test_delivery_scope_uses_a_persistent_start_and_expands_only_on_selection(self):
        route = "/api/case-manager/judicial-automation/delivery-archive-scope"
        initial = self.client.get(route).json()
        self.assertEqual(initial["scope"], "new")
        since = dt.datetime.fromisoformat(initial["since"])
        with self.get_db() as conn:
            matches = automation.delivery_archive_filter(conn, naive_timezone=automation.COURT_DELIVERY_TIMEZONE)
            self.assertFalse(matches((since - dt.timedelta(seconds=1)).isoformat()))
            self.assertFalse(matches(""))
            self.assertFalse(matches("日期待核"))
            self.assertTrue(matches(initial["since"]))
            later = since.astimezone(automation.COURT_DELIVERY_TIMEZONE) + dt.timedelta(seconds=1)
            self.assertTrue(matches(later.replace(tzinfo=None).isoformat(sep=" ")))
            self.assertTrue(matches(str(int(later.timestamp() * 1000))))
        self.assertEqual(self.client.put(route, json={"scope": "new"}).json(), initial)
        self.assertEqual(self.client.put(route, json={"scope": "invalid"}).status_code, 400)
        self.assertEqual(self.client.get(route).json(), initial)

        before = dt.datetime.now(dt.timezone.utc)
        recent = self.client.put(route, json={"scope": "recent"}).json()
        recent_since = dt.datetime.fromisoformat(recent["since"])
        self.assertGreaterEqual(recent_since + dt.timedelta(days=30), before)
        self.assertLessEqual(recent_since + dt.timedelta(days=30), dt.datetime.now(dt.timezone.utc))
        with self.get_db() as conn:
            matches = automation.delivery_archive_filter(conn)
            self.assertFalse(matches((recent_since - dt.timedelta(seconds=1)).isoformat()))
            self.assertTrue(matches(recent["since"]))
        restarted = FastAPI()
        automation.register_routes(restarted, self.get_db)
        with TestClient(restarted) as client:
            self.assertEqual(client.get(route).json(), recent)
            self.assertEqual(client.put(route, json={"scope": "all"}).json(), {"scope": "all", "since": None})
        with self.get_db() as conn:
            self.assertTrue(automation.delivery_archive_filter(conn)(""))
        reset = self.client.put(route, json={"scope": "new"}).json()
        self.assertGreater(dt.datetime.fromisoformat(reset["since"]), since)
        self.assertEqual(self.client.get(route).json(), reset)

    def test_settings_are_independent_and_receipt_download_is_opt_in(self):
        route = "/api/case-manager/judicial-automation/settings"
        self.assertEqual(self.client.get(route).json(), automation.DEFAULTS)
        self.assertEqual(self.client.patch(route, json={"sms_downloads": "true"}).status_code, 400)
        self.assertEqual(self.client.patch(route, json={"sms_downloads": True}, headers={"X-Forwarded-For": "192.0.2.1"}).status_code, 403)
        self.assertEqual(self.client.patch(route, json={"court_hearings": False, "sms_downloads": True}).json(),
                         {**automation.DEFAULTS, "court_hearings": False, "sms_downloads": True})
        with self.get_db() as conn:
            self.assertFalse(automation.automation_enabled(conn, "court_hearings"))
            self.assertTrue(automation.automation_enabled(conn, "court_deliveries"))

    def test_home_includes_later_pages_and_distinguishes_same_case_archives(self):
        from backend import main
        from tests.case_manager_fixture import case_manager_client

        client, get_db = case_manager_client(self.root / "home.db")
        self.addCleanup(client.close)
        with get_db() as conn:
            conn.execute("""INSERT INTO case_manager_cases(id,title,created_at,updated_at)
                            VALUES(1,'示例案件','now','now')""")
            for i in range(1, 24):
                automation.record_delivery_notice(conn, source="court_online", source_id=i, case_id=1, file_count=1)
                conn.execute("""INSERT INTO case_manager_judicial_messages
                    (id,fingerprint,received_at,is_new,is_deleted,category,created_at,updated_at)
                    VALUES(?,?,?,1,?,'通知','now','now')""",
                    (i, str(i), f"2026-01-{24-i:02} 10:00:00", i == 23))
            conn.execute("UPDATE case_manager_judicial_automation_notices SET updated_at='2026-02-01T13:50:00'")
            conn.execute("""INSERT INTO case_manager_files
                (case_id,category,relative_path,absolute_path,sha256,source_type,metadata_json,created_at)
                VALUES (1,'court_document','归档/通知.pdf','/private/通知.pdf','a','court_online_attachment',
                        '{"automatic":true,"court_online_record_id":23}','now'),
                       (1,'court_document','归档/传票.pdf','/private/传票.pdf','b','court_online_attachment',
                        '{"automatic":true,"court_online_record_id":22}','now'),
                       (1,'court_document','归档/手动.pdf','/private/手动.pdf','c','court_online_attachment',
                        '{"automatic":false,"court_online_record_id":23}','now')""")
        with patch.object(main, "get_db", get_db), patch.dict(main._HOME_REMINDER_CACHE, clear=True):
            local = main._home_reminder_local()
            payload = main._home_reminder_response(local, {"items": [
                {"id": "900", "type": "mail", "due_at": "2026-01-01 10:00"},
                {"id": "1", "type": "mail", "due_at": "2026-01-01 15:00"},
            ], "errors": []})
            self.assertEqual(payload["counts"]["autoDeliveries"], 23)
            self.assertEqual(payload["counts"]["judicial_messages"], 22)
            deliveries = [r for r in payload["items"] if r["type"] == "autoDeliveries"]
            self.assertEqual([r["delivery_files"] for r in deliveries[:2]], [["通知.pdf"], ["传票.pdf"]])
            self.assertEqual([r["id"] for r in payload["items"] if r["type"] == "judicialMessages"], list(range(1, 23)))
            self.assertEqual([r["id"] for r in payload["items"] if r["type"] == "mail"], ["1", "900"])
            with get_db() as conn:
                conn.execute("UPDATE case_manager_judicial_automation_notices SET dismissed=1 WHERE id=?",
                             (deliveries[-1]["id"],))
            self.assertEqual(main._home_reminder_local()["counts"]["autoDeliveries"], 22)

    def test_sms_archive_lists_distinct_files_for_the_matching_case(self):
        with self.get_db() as conn:
            automation.record_delivery_notice(conn, source="judicial_sms", source_id=9, case_id=6, file_count=4)
            conn.executescript("""
                INSERT INTO case_manager_files(id,case_id,relative_path) VALUES
                    (1,7,'其他/戊.pdf'), (2,6,'归档/甲.pdf'), (3,6,'归档/乙.pdf'),
                    (4,6,'归档/丙.pdf'), (5,6,'归档/丁.pdf');
                INSERT INTO case_manager_message_documents VALUES
                    (9,7,1,'archived'), (9,6,2,'archived'), (9,6,2,'archived'),
                    (9,6,3,'archived'), (9,6,4,'archived'), (9,6,5,'archived');
            """)
            delivery, = automation.home_notices(conn)
            self.assertEqual(delivery["delivery_files"], ["甲.pdf", "乙.pdf", "丙.pdf"])
            self.assertEqual(delivery["file_count"], 4)

    def test_notices_report_only_new_work_and_open_the_bound_delivery_folder(self):
        def record(count):
            with self.get_db() as conn:
                automation.record_hearing_notice(conn, source="court_online", hearing_id=10)
                automation.record_hearing_notice(conn, source="judicial_sms", hearing_id=10)
                automation.record_delivery_notice(conn, source="court_online", source_id=20, case_id=6, file_count=count)
                return automation.home_notices(conn)

        hearing, delivery = record(2)
        self.assertEqual(hearing["target"]["item_id"], 10)
        self.assertEqual(delivery["file_count"], 2)
        self.assertIn(COURT_DOCUMENT_SUBDIR, delivery["summary"])
        route = f"/api/case-manager/judicial-automation/notices/{delivery['id']}"
        folder = self.root / COURT_DOCUMENT_SUBDIR
        folder.mkdir()
        with patch.object(automation, "has_opener", return_value=True), patch.object(automation, "run_desktop") as opener, \
             patch("backend.case_automation.get_folder_binding", return_value={"real_path": str(self.root), "subdirs": {"court_document": folder.name}}):
            self.assertEqual(self.client.post(f"{route}/open-folder").status_code, 200)
            self.assertEqual(opener.call_args.args[0], ["open", str(folder)])
        self.assertEqual(self.client.post(f"{route}/dismiss").status_code, 200)
        self.assertEqual(record(2), [hearing])
        _, revised_delivery = record(3)
        self.assertEqual(revised_delivery["id"], delivery["id"])
        self.assertEqual(revised_delivery["file_count"], 3)

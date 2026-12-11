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

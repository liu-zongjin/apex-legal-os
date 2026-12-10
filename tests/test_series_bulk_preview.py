"""Read-only previews and confirmation receipts against an anonymous SQLite database."""
import unittest
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.series_manager import register_series_manager_routes
from tests import test_series_manager as fixtures


class SeriesBulkPreviewTests(unittest.TestCase):
    setUp = fixtures.SeriesManagerTests.setUp
    tearDown = fixtures.SeriesManagerTests.tearDown
    create_series = fixtures.SeriesManagerTests.create_series

    def series_and_ids(self):
        series = self.create_series()
        return f"/api/case-manager/series/{series['id']}/children", [row["id"] for row in series["children"]]

    def preview(self, path, operation, ids, **payload):
        body = {"child_ids": ids, "operation": operation, "payload": payload}
        response = self.client.post(path + "/bulk-preview", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        return preview, {**body, "preview_token": preview["preview_token"]}

    def count(self, table):
        with self.get_db() as conn:
            return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def test_preview_resolves_unique_exact_selection_without_writing(self):
        path, (first, second) = self.series_and_ids()
        before = self.count("case_manager_audit_logs")
        preview, request = self.preview(path, "set_fields", [second, first, second], current_stage="执行")
        self.assertEqual(preview["count"], 2)
        self.assertEqual(preview["changed_count"], 1)
        self.assertEqual([row["id"] for row in preview["rows"]], [second, first])
        self.assertEqual(preview["rows"][0]["changes"], [])
        self.assertEqual(preview["rows"][1]["changes"], [
            {"field": "current_stage", "label": "当前阶段", "before": "一审", "after": "执行"}
        ])
        self.assertEqual(self.count("case_manager_series_batches"), 0)
        self.assertEqual(self.count("case_manager_audit_logs"), before)

        saved = self.client.post(path + "/bulk", json=request)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["changed_count"], 1)
        self.assertEqual(self.client.get(f"{path}/{first}").json()["current_stage"], "执行")
        self.assertEqual(self.count("case_manager_audit_logs"), before + 2)

    def test_stale_value_and_changed_payload_reject_entire_batch(self):
        path, ids = self.series_and_ids()
        _, request = self.preview(path, "set_fields", ids, memo="匿名预览备忘")
        tampered = self.client.post(path + "/bulk", json={**request, "child_ids": ids[:1]})
        self.assertEqual(tampered.status_code, 409)
        tampered = self.client.post(path + "/bulk", json={**request, "payload": {"memo": "篡改内容"}})
        self.assertEqual(tampered.status_code, 409)
        # Change the underlying value within the same timestamp so the full value must be checked.
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_cases SET memo=? WHERE id=?", ("另一处最新备忘", ids[1]))
        rejected = self.client.post(path + "/bulk", json=request)
        self.assertEqual(rejected.status_code, 409)
        self.assertNotEqual(self.client.get(f"{path}/{ids[0]}").json()["memo"], "匿名预览备忘")
        self.assertEqual(self.client.get(f"{path}/{ids[1]}").json()["memo"], "另一处最新备忘")
        self.assertEqual(self.count("case_manager_series_batches"), 0)

    def test_foreign_or_deleted_child_cannot_silently_drop_from_preview(self):
        path, (first, second) = self.series_and_ids()
        body = {"child_ids": [first, 1], "operation": "set_fields", "payload": {"memo": "匿名内容"}}
        self.assertEqual(self.client.post(path + "/bulk-preview", json=body).status_code, 400)
        self.assertEqual(self.count("case_manager_series_batches"), 0)
        _, request = self.preview(path, "set_fields", [first, second], memo="匿名内容")
        self.assertEqual(self.client.delete(f"{path}/{second}").status_code, 200)
        self.assertEqual(self.client.post(path + "/bulk", json=request).status_code, 409)
        self.assertEqual(self.client.post(path + "/bulk-preview", json=request).status_code, 400)
        self.assertNotEqual(self.client.get(f"{path}/{first}").json()["memo"], "匿名内容")

    def test_same_todo_confirmation_replays_across_connections_and_restart(self):
        path, ids = self.series_and_ids()
        preview, request = self.preview(path, "add_todo", ids, todo_title="匿名待办", remind_at="2027-01-02")
        self.assertEqual(self.count("case_manager_todos"), 0)
        self.assertTrue(all("匿名待办" in row["changes"][0]["after"] for row in preview["rows"]))
        with ThreadPoolExecutor(max_workers=2) as pool:
            both = [pool.submit(self.client.post, path + "/bulk", json=request) for _ in range(2)]
            first, repeated = [future.result() for future in both]
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(repeated.json(), first.json())
        fresh_app = FastAPI()
        register_series_manager_routes(fresh_app, self.get_db)
        fresh_client = TestClient(fresh_app)
        self.assertEqual(fresh_client.post(path + "/bulk", json=request).json(), first.json())
        self.assertEqual(self.count("case_manager_todos"), 2)
        self.assertEqual(self.count("case_manager_series_batches"), 1)

    def test_hearing_preview_includes_actual_case_number_merge(self):
        path, (first, second) = self.series_and_ids()
        preview, request = self.preview(path, "add_hearing", [first], case_no="(2026)匿名民终19号",
                                        court="匿名法院", hearing_at="2026-12-12 10:00")
        self.assertEqual(self.count("case_manager_hearings"), 0)
        self.assertEqual(self.count("case_manager_case_numbers"), 0)
        changes = {change["field"]: change for change in preview["rows"][0]["changes"]}
        self.assertIn("匿名法院", changes["add_hearing"]["after"])
        self.assertIn("（2026）匿名民终19号", changes["case_numbers"]["after"])
        self.assertEqual(self.client.post(path + "/bulk", json=request).status_code, 200)
        first_case = self.client.get(f"{path}/{first}").json()
        other_case = self.client.get(f"{path}/{second}").json()
        self.assertEqual(first_case["case_numbers"][0]["case_no"], "（2026）匿名民终19号")
        self.assertEqual(first_case["case_numbers"][0]["number_type"], "二审")
        self.assertEqual(other_case["case_numbers"], [])

    def test_lifecycle_preview_includes_parent_restore_and_replay_does_not_duplicate_calendar(self):
        events = []

        def record(case_id):
            with self.get_db() as conn:
                row = conn.execute("SELECT source_status FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()
            events.append((case_id, row["source_status"]))

        fresh_app = FastAPI()
        register_series_manager_routes(fresh_app, self.get_db, calendar_hooks={
            "sync_case_calendar_items_if_enabled": record,
        })
        self.client = TestClient(fresh_app)
        path, (first, second) = self.series_and_ids()
        self.assertEqual(self.client.post(path.removesuffix("/children") + "/archive", json={"force": True}).status_code, 200)
        preview, request = self.preview(path, "restore", [first])
        self.assertEqual(preview["series_changes"], [
            {"field": "source_status", "label": "系列案状态", "before": "已归档", "after": "在办"}
        ])
        self.assertEqual(events, [])
        first_run = self.client.post(path + "/bulk", json=request)
        self.assertEqual(first_run.status_code, 200, first_run.text)
        self.assertEqual(self.client.post(path + "/bulk", json=request).json(), first_run.json())
        self.assertEqual(events, [(first, "active")])
        self.assertEqual(self.client.get(f"{path}/{second}").json()["source_status"], "archived")

"""Save case-number display selections through the ordinary and series case routes."""

import tempfile
import unittest
from pathlib import Path

from tests.case_manager_fixture import case_manager_client


class CaseNumberDisplayTests(unittest.TestCase):
    number_a = {"number_type": "一审", "case_no": "（2026）示例民初1号", "court": "匿名法院"}
    number_b = {
        "number_type": "再审审查", "case_no": "（2026）示例民申2号", "court": "匿名上级法院",
        "handler_contact": "匿名经办记录", "first_filing_at": "2026-11-12",
    }
    selected = [[number_b["number_type"], number_b["case_no"], number_b["court"]]]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.client, _ = case_manager_client(Path(tmp.name) / "case.sqlite")
        self.addCleanup(self.client.close)

    def test_selection_survives_round_trip_and_unrelated_save(self):
        payload = {"title": "匿名案件", "case_numbers": [self.number_a, self.number_b]}
        created = self.client.post("/api/case-manager/cases", json=payload)
        self.assertEqual(created.status_code, 200, created.text)
        case = created.json()
        self.assertIsNone(case["case_number_display_selection"])
        save_path = f"/api/case-manager/cases/{case['id']}"
        detail_path = f"/api/case-manager/cases?case_id={case['id']}"

        reordered = {**payload, "case_numbers": [self.number_b, self.number_a]}
        saved = self.client.put(save_path, json={**reordered, "case_number_display_selection": self.selected})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["case_number_display_selection"], self.selected)

        self.assertEqual(self.client.put(save_path, json={**reordered, "memo": "另存备注"}).status_code, 200)
        detail = self.client.get(detail_path).json()
        self.assertEqual(detail["case_number_display_selection"], self.selected)
        self.assertEqual([row["case_no"] for row in detail["case_numbers"]],
                         [self.number_b["case_no"], self.number_a["case_no"]])
        self.assertEqual(detail["case_numbers"][0]["handler_contact"], self.number_b["handler_contact"])
        snapshot = self.client.get("/api/case-manager/offline-snapshot").json()
        self.assertEqual(snapshot["cases"]["active"][0]["case_number_display_selection"], self.selected)

        cleared = self.client.put(save_path, json={**reordered, "case_number_display_selection": []})
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertEqual(self.client.get(detail_path).json()["case_number_display_selection"], [])

    def test_invalid_preference_rolls_back_changes_to_number_rows(self):
        payload = {"title": "匿名案件", "case_numbers": [self.number_b], "case_number_display_selection": self.selected}
        created = self.client.post("/api/case-manager/cases", json=payload)
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["case_number_display_selection"], self.selected)
        case_id = created.json()["id"]
        rejected = self.client.put(f"/api/case-manager/cases/{case_id}",
                                   json={**payload, "case_numbers": [], "case_number_display_selection": ["无效"]})
        self.assertEqual(rejected.status_code, 400)
        detail = self.client.get(f"/api/case-manager/cases?case_id={case_id}").json()
        self.assertEqual(detail["case_numbers"][0]["case_no"], self.number_b["case_no"])
        self.assertEqual(detail["case_number_display_selection"], self.selected)

    def test_series_child_selection_is_also_available_offline(self):
        created = self.client.post("/api/case-manager/series", json={
            "title": "匿名系列",
            "children": [{"display_name": "匿名子案", "case_numbers": [self.number_a, self.number_b]}],
        })
        self.assertEqual(created.status_code, 200, created.text)
        series = created.json()
        child_id = series["children"][0]["id"]
        path = f"/api/case-manager/series/{series['id']}/children/{child_id}"
        saved = self.client.put(path, json={"case_number_display_selection": self.selected})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.client.get(path).json()["case_number_display_selection"], self.selected)
        snapshot = self.client.get("/api/case-manager/offline-snapshot").json()
        child = snapshot["cases"]["active"][0]["series_children"][0]
        self.assertEqual(child["case_number_display_selection"], self.selected)

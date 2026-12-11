import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.database import connect_database
from backend.judicial_messages import judgment_deadline_note
from tests.case_manager_fixture import case_manager_client


class SeriesOverviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.client, self.get_db = case_manager_client(Path(temporary.name) / "series.db")
        self.addCleanup(self.client.close)
        self.today = dt.date.today()
        self.stamp = self.today.isoformat()

    def create_series(self, title, count):
        response = self.client.post("/api/case-manager/series", json={
            "title": title,
            "profile": {"common_facts": "匿名共同案情", "table_columns": [
                {"key": "custom_amount", "label": "标的金额", "semantic_type": "amount"},
            ]},
            "common_claims": [{"claim_code": "R1", "claim_text": "共同请求", "amount_text": "5.10"}],
            "children": [{"display_name": f"示例子案 {index}", "custom_values": {"custom_amount": "1.20"}}
                         for index in range(count)],
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def day(self, delta):
        return (self.today + dt.timedelta(days=delta)).isoformat()

    def test_hearing_identity_uses_the_linked_case_and_preserves_the_event_case_number(self):
        series = self.create_series("匿名身份系列", 2)
        first, second = [child["id"] for child in series["children"]]
        with self.get_db() as db:
            column = {"key": "custom_applicant", "label": "申请人", "source": "parties"}
            db.execute("UPDATE case_manager_series_profiles SET table_columns_json=? WHERE series_case_id=?",
                       (json.dumps([column]), series["id"]))
            db.execute("""INSERT INTO case_manager_series_cell_values(series_case_id,child_case_id,column_key,value_text,created_at,updated_at)
                          VALUES (?,?,'custom_applicant','匿名申请人',?,?)""", (series["id"], first, self.stamp, self.stamp))
            db.execute("""INSERT INTO case_manager_parties(case_id,party_group,role,name,created_at,updated_at)
                          VALUES (?,'other','原告','匿名原告',?,?)""", (second, self.stamp, self.stamp))
            db.executemany("""INSERT INTO case_manager_case_numbers(case_id,case_no,created_at,updated_at)
                               VALUES (?,?,?,?)""", [(first, "旧案号", self.stamp, self.stamp), (second, "唯一案号", self.stamp, self.stamp)])
            db.executemany("""INSERT INTO case_manager_hearings(case_id,title,reminder_type,hearing_at,case_no,created_at,updated_at)
                               VALUES (?,'匿名案件','开庭',?,?,?,?)""",
                           [(first, self.day(1), "开庭事项案号", self.stamp, self.stamp),
                            (second, self.day(2), "", self.stamp, self.stamp)])
        overview = self.client.get(f"/api/case-manager/series/{series['id']}/overview").json()
        actual = [(item["case_participant_role"], item["case_participant"], item["case_no"])
                  for item in overview["attention"]["upcoming"]["items"]]
        self.assertEqual(actual, [("申请人", "匿名申请人", "开庭事项案号"), ("原告", "匿名原告", "唯一案号")])

    def add_todo(self, db, case_id, label, date, *, status="pending", recurrence=""):
        return db.execute(
            """INSERT INTO case_manager_todos(case_id,title,todo_title,remind_at,status,recurrence,created_at,updated_at)
               VALUES (?, '匿名案件', ?, ?, ?, ?, ?, ?)""",
            (case_id, label, date, status, recurrence, self.stamp, self.stamp),
        ).lastrowid

    def test_attention_classifies_real_reminders_and_preserves_source_scope(self):
        series = self.create_series("匿名系列", 3)
        root = f"/api/case-manager/series/{series['id']}"
        active, archived, deleted = [child["id"] for child in series["children"]]
        foreign = self.create_series("另一匿名系列", 1)["children"][0]["id"]
        with self.get_db() as db:
            db.execute("UPDATE case_manager_cases SET source_status='archived' WHERE id=?", (archived,))
            db.execute("UPDATE case_manager_cases SET source_status='deleted' WHERE id=?", (deleted,))
            db.execute("UPDATE case_manager_cases SET series_row_hidden=1,current_stage='待补充' WHERE id=?", (active,))
            overdue = self.add_todo(db, active, "未完成", self.day(-1))
            completed = self.add_todo(db, active, "已完成", self.day(-2), status="completed")
            recurring = self.add_todo(db, active, "每周", self.day(-7), recurrence="weekly")
            parent = self.add_todo(db, series["id"], "系列事项", self.day(3))
            self.add_todo(db, series["id"], "八日后", self.day(8))
            archived_item = self.add_todo(db, archived, "已归档", self.day(-2))
            deleted_item = self.add_todo(db, deleted, "已删除", self.day(0))
            foreign_item = self.add_todo(db, foreign, "外部案件", self.day(0))
            hearing = db.execute(
                """INSERT INTO case_manager_hearings(case_id,title,reminder_type,hearing_at,created_at,updated_at)
                   VALUES (?,'匿名案件','开庭',?,?,?)""", (active, self.day(-1), self.stamp, self.stamp),
            ).lastrowid
            appeal = db.execute(
                """INSERT INTO case_manager_appeals(case_id,title,appeal_type,start_at,notes,created_at,updated_at)
                   VALUES (?,'匿名案件','上诉',?,?,?,?)""",
                (active, self.day(-2), judgment_deadline_note("first", False), self.stamp, self.stamp),
            ).lastrowid
            dated_appeal = db.execute(
                """INSERT INTO case_manager_appeals(case_id,title,appeal_type,deadline_at,created_at,updated_at)
                   VALUES (?,'匿名案件','上诉',?,?,?)""", (active, self.day(-1), self.stamp, self.stamp),
            ).lastrowid
            preservation = db.execute(
                """INSERT INTO case_manager_preservations(case_id,title,preservation_type,deadline_at,created_at,updated_at)
                   VALUES (?,'匿名案件','财产保全',?,?,?)""", (active, self.day(-1), self.stamp, self.stamp),
            ).lastrowid

        response = self.client.get(root + "/overview")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["today"], self.stamp)
        self.assertEqual(data["data_gaps"], {"missing_stage": 1, "missing_case_no": 1})
        self.assertEqual(data["stats"]["overdue"], 1)
        self.assertEqual(data["stats"]["next_7_days"], 3)
        groups = data["attention"]
        self.assertEqual([item["id"] for item in groups["overdue"]["items"]], [overdue])
        upcoming = groups["upcoming"]["items"]
        self.assertEqual([item["id"] for item in upcoming], [recurring, parent, recurring])
        self.assertEqual(upcoming[0]["occurrence_at"][:10], self.stamp)
        self.assertEqual(upcoming[-1]["occurrence_at"][:10], self.day(7))
        self.assertEqual({(item["item_type"], item["id"]) for item in groups["history"]["items"]},
                         {("hearing", hearing), ("todo", completed), ("todo", archived_item)})
        self.assertEqual({(item["item_type"], item["id"], item["reminder_status"], item["due_at"])
                          for item in groups["needs_review"]["items"]}, {
            ("appeal", appeal, "待核送达日", ""),
            ("appeal", dated_appeal, "已过上诉或异议期限，待核处理状态", self.day(-1)),
            ("preservation", preservation, "已过保全节点，待核处理状态", self.day(-1)),
        })
        self.assertEqual(self.client.get(f"{root}/attention/todo/{recurring}").json()["remind_at"], self.day(-7))
        self.assertEqual(self.client.get(f"{root}/attention/appeal/{appeal}").json()["reminder_status"], "待核送达日")
        for item in (deleted_item, foreign_item):
            self.assertEqual(self.client.get(f"{root}/attention/todo/{item}").status_code, 404)
        daily = self.client.get(root + "/daily-reminders").json()["groups"]
        self.assertNotIn(deleted, {item["case_id"] for group in daily for item in group["items"]})
        legacy = self.client.get(root).json()["children"]
        paginated = self.client.get(root + "/children").json()["items"]
        self.assertEqual(legacy, paginated)

    def test_projection_preserves_amounts_bounds_and_public_party_rollup(self):
        series = self.create_series("匿名大型系列", 30)
        root = f"/api/case-manager/series/{series['id']}"
        child_id = series["children"][0]["id"]
        with self.get_db() as db:
            for index in range(58):
                self.add_todo(db, child_id, f"匿名事项 {index}", self.day(-1))
            db.execute(
                """INSERT INTO case_manager_parties(case_id,party_group,role,name,created_at,updated_at)
                   VALUES (?,'client','委托人','匿名机构',?,?)""", (child_id, self.stamp, self.stamp),
            )
        statements = []

        def traced_connect(*args, **kwargs):
            conn = connect_database(*args, **kwargs)
            conn.set_trace_callback(statements.append)
            return conn

        with patch("tests.case_manager_fixture.connect_database", side_effect=traced_connect):
            response = self.client.get(root + "/overview")
        self.assertEqual(response.status_code, 200, response.text)
        overview = response.json()
        reads = [statement for statement in statements if statement.lstrip().startswith(("SELECT", "PRAGMA", "WITH"))]
        self.assertLessEqual(len(reads), 12)
        self.assertFalse(any(statement.lstrip().startswith(("UPDATE", "DELETE", "INSERT")) for statement in statements))
        self.assertTrue({"profile", "children", "audit_logs"}.isdisjoint(overview))
        self.assertEqual(overview["stats"]["claim_totals"], {"CNY": "36.00"})
        self.assertEqual(overview["stats"]["structured_claim_totals"], {"CNY": "153.00"})
        self.assertEqual(len(overview["attention"]["overdue"]["items"]), 8)
        first = self.client.get(root + "/overview?attention_bucket=overdue").json()["attention"]["overdue"]
        second = self.client.get(root + "/overview?attention_bucket=overdue&attention_page=2").json()["attention"]["overdue"]
        self.assertEqual((len(first["items"]), len(second["items"]), second["total"]), (50, 8, 58))
        self.assertTrue({item["id"] for item in first["items"]}.isdisjoint(item["id"] for item in second["items"]))
        public = self.client.get(root + "?view=public").json()
        self.assertTrue({"children", "audit_logs"}.isdisjoint(public))
        self.assertEqual(public["parties"], [])
        self.assertEqual(public["child_party_rollup"], [{"party_group": "client", "role": "委托人", "name": "匿名机构"}])
        self.assertEqual(public["profile"]["common_facts"], "匿名共同案情")
        statements.clear()
        with patch("tests.case_manager_fixture.connect_database", side_effect=traced_connect):
            legacy = self.client.get(root).json()
        reads = [statement for statement in statements if statement.lstrip().startswith(("SELECT", "PRAGMA", "WITH"))]
        self.assertLessEqual(len(reads), 16)
        self.assertEqual(legacy["stats"]["claim_totals"], overview["stats"]["claim_totals"])
        self.assertEqual(len(legacy["children"]), 30)
        self.assertIn("audit_logs", legacy)
        statements.clear()
        with patch("tests.case_manager_fixture.connect_database", side_effect=traced_connect):
            page = self.client.get(root + "/children?sort=series_order&direction=desc&page=2&page_size=20").json()
        reads = [statement for statement in statements if statement.lstrip().startswith(("SELECT", "PRAGMA", "WITH"))]
        self.assertLessEqual(len(reads), 11)
        self.assertEqual(page, {"items": legacy["children"][9::-1], "total": 30, "page": 2, "page_size": 20})

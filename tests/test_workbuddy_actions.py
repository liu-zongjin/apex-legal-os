"""Isolated business writes. Transport authorization is covered separately."""

import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.case_calendar import CaseCalendar
from backend.case_manager import register_case_manager_routes
from backend.database import connect_database
from backend.database_bootstrap import init_db
from backend.series_manager import ensure_series_schema
from backend.workbuddy_actions import MAX_FILE_BYTES, perform_action


class WorkBuddyActionsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.db_path = self.root / "fixture.db"
        init_db(self.db_path, self.get_db)
        app = FastAPI()
        self.services = register_case_manager_routes(app, self.get_db, self.root)
        ensure_series_schema(self.get_db)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        for method in ("auto_sync_if_enabled", "clear_case_calendar_items"):
            blocker = patch.object(CaseCalendar, method, side_effect=AssertionError("unexpected calendar operation"))
            blocker.start()
            self.addCleanup(blocker.stop)

    def get_db(self):
        return connect_database(self.db_path, close_on_exit=True)

    def action(self, name, **kwargs):
        return perform_action("stella_" + name, kwargs, get_db=self.get_db,
                              case_services=self.services, save_article=self.save_article)

    def save_article(self, **kwargs):
        # tests/__init__.py sets a disposable runtime before backend.main is loaded.
        from backend import main
        with patch.object(main, "DB_PATH", self.db_path), patch.object(main._knowledge_jobs, "notify"), \
                patch.object(main.knowledge_search, "after_article_commit"):
            return main.save_article(**kwargs)

    def rejected(self, status, name, **kwargs):
        with self.assertRaises(HTTPException) as caught:
            self.action(name, **kwargs)
        self.assertEqual(caught.exception.status_code, status)
        self.assertNotIn(str(self.root), caught.exception.detail)
        return caught.exception.detail

    def bound_case(self):
        case_id = self.action("create_case", title="匿名材料案")["id"]
        folder = self.root / "folder"
        folder.mkdir()
        result = self.client.put(f"/api/case-manager/cases/{case_id}/folder-binding",
                                 json={"folder_path": str(folder)})
        self.assertEqual(result.status_code, 200, result.text)
        return case_id, folder

    def test_case_creation_keeps_explicit_stage_and_never_reopens_existing_records(self):
        payload = {"title": "匿名样例", "case_type": "买卖合同纠纷", "case_no": "（2099）示例1号",
                   "court": "匿名受理机构", "memo": "不得对外返回的原始备注"}
        result = self.action("create_case", **payload)
        case_id = result["id"]
        self.assertEqual(result, {"id": case_id, "title": payload["title"],
                                  "saved_fields": {"案件名称": 1, "案由": 1, "案号": 1, "法院": 1, "备忘录": 1},
                                  "open_in_stella": f"/case-manager?case_id={case_id}"})
        self.rejected(409, "create_case", title=" 匿名样例 ", memo="覆盖测试")
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_cases SET source_status='deleted' WHERE id=?", (case_id,))
        self.rejected(409, "create_case", title="匿名样例", current_stage="一审")
        with self.get_db() as conn:
            row = conn.execute("SELECT memo,current_stage,source_status FROM case_manager_cases").fetchone()
            self.assertEqual(tuple(row), (payload["memo"], "", "deleted"))
            self.assertEqual(tuple(conn.execute("SELECT case_no,court FROM case_manager_case_numbers").fetchone()),
                             (payload["case_no"], payload["court"]))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_parties").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_audit_logs").fetchone()[0], 1)

    def test_simultaneous_new_records_cannot_merge(self):
        for name in ("create_case", "create_todo"):
            def submit(index):
                try:
                    self.action(name, title="匿名并发测试")
                    return 200
                except HTTPException as exc:
                    return exc.status_code
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sorted(pool.map(submit, (1, 2))), [200, 409])

    def test_case_intake_persists_selected_clients_roles_claims_and_multiple_numbers_in_detail(self):
        parties = [
            {"name": "示例一号机构", "role": "原告", "party_group": "other", "party_type": "单位",
             "identity_code": "FIXTURE-01", "address": "匿名地址一", "legal_representative": "匿名代表甲"},
            {"name": "示例二号机构", "role": "被告一", "party_group": "client", "party_type": "单位",
             "document_type": "统一社会信用代码", "identity_code": "FIXTURE-02", "address": "匿名地址二",
             "legal_representative": "匿名代表乙", "contact_person": "示例联系人", "phone": "000-0000"},
            {"name": "匿名第三人", "role": "第三人", "party_group": "client", "party_type": "个人",
             "identity_code": "FIXTURE-03", "document_type": "测试证件"},
        ]
        numbers = [
            {"number_type": "一审", "case_no": "（2099）示例1号", "court": "示例受理机构甲", "handler_contact": "匿名经办人"},
            {"number_type": "二审", "case_no": "（2099）示例2号", "court": "示例受理机构乙"},
        ]
        claims = [
            {"claim_text": "支付示例款项", "amount_text": "1200.00", "currency": "CNY",
             "claim_code": "R01", "calculation_basis": "计算说明", "legal_basis": "示例依据", "notes": "待核"},
            {"claim_text": "承担诉讼费用"},
        ]
        result = self.action("create_case", title="匿名案件", case_type="买卖合同纠纷", parties=parties,
                             client_selection="specified", claims=claims, case_numbers=numbers,
                             contacts=[{"category": "litigation", "name": "示例经办人", "role_type": "承办人",
                                        "department": "一审", "organization": "示例法院", "phone": "020-00000001",
                                        "email": "a@example.com", "notes": "上午联系"}], memo="独立备忘录")
        fields = result["saved_fields"]
        for key, value in {"委托人": 2, "其他当事人": 1, "案号": 2, "法院": 2, "诉讼请求": 2,
                           "证件号码": 3, "诉讼地位": 3, "法定代表人": 2, "地址": 2, "电话": 1, "请求金额": 1}.items():
            self.assertEqual(fields[key], value)
        self.assertTrue(all(type(count) is int and count > 0 for count in fields.values()))
        for private in ("FIXTURE", "示例一号机构", "匿名地址", "1200.00", "独立备忘录"):
            self.assertNotIn(private, str(result))
        detail = self.client.get("/api/case-manager/cases", params={"case_id": result["id"]}).json()
        self.assertEqual(detail["case_type"], "买卖合同纠纷")
        self.assertEqual(detail["current_stage"], "")
        self.assertEqual(detail["memo"], "独立备忘录")
        self.assertIn("【联调/诉讼/仲裁阶段】", detail["court_contact"])
        self.assertIn("身份：承办人\n姓名：示例经办人\n部门职务：一审\n单位：示例法院\n电话：020-00000001\n邮箱：a@example.com\n备注：上午联系", detail["court_contact"])
        self.assertIn("姓名：示例联系人\n单位：示例二号机构\n电话：000-0000", detail["party_contact"])
        self.assertEqual([(p["party_group"], p["role"], p["name"], p["credit_code"]) for p in detail["parties"]],
                         [(p["party_group"], p["role"], p["name"], p["identity_code"]) for p in parties])
        profiles = {row["name"]: row for row in detail["client_profiles"]}
        self.assertEqual(set(profiles), {"示例二号机构", "匿名第三人"})
        self.assertEqual(profiles["匿名第三人"]["client_type"], "个人")
        self.assertEqual(profiles["示例二号机构"]["legal_representative"], "匿名代表乙")
        self.assertEqual(profiles["示例二号机构"]["contacts"], [{"name": "示例联系人", "phone": "000-0000"}])
        with self.get_db() as conn:
            opponent = conn.execute("SELECT address,legal_representative FROM case_manager_opponents WHERE id=?",
                                    (detail["parties"][0]["opponent_id"],)).fetchone()
        self.assertEqual(tuple(opponent), ("匿名地址一", "匿名代表甲"))
        for key, expected in (("case_numbers", numbers), ("claims", claims)):
            self.assertEqual(len(detail[key]), len(expected))
            for row, original in zip(detail[key], expected):
                self.assertEqual({k: row[k] for k in original}, original)

    def test_legacy_contacts_are_split_using_the_selected_side_not_plaintiff_order(self):
        parties = [{"role": "原告", "name": "甲方示例公司", "party_type": "单位", "party_group": "other"},
                   {"role": "被告", "name": "乙方示例公司", "party_type": "单位", "party_group": "client",
                    "contact_person": "赵乙", "phone": "020-00000002"}]
        result = self.action("create_case", title="旧版双联系人", parties=parties,
                             party_contact="原告：李甲 020-00000001；被告：赵乙 020-00000002", memo="原有备注")
        self.assertEqual(result["saved_fields"]["当事人联系方式"], 2)
        data = self.client.get("/api/case-manager/cases", params={"case_id": result["id"]}).json()
        self.assertEqual(data["memo"], "原有备注")
        client, other = data["party_contact"].split("【对方及其他方当事人】")
        self.assertEqual(data["party_contact"].count("【联系人组】"), 2)
        self.assertIn("【委托方】", client)
        self.assertIn("姓名：赵乙\n单位：乙方示例公司\n电话：020-00000002", client)
        self.assertIn("姓名：李甲\n单位：甲方示例公司\n电话：020-00000001", other)
        self.assertNotIn("备注：原告", data["party_contact"])

    def test_rejects_ambiguous_or_misplaced_contacts_and_number_only_requests(self):
        parties = [{"name": "甲示例", "party_group": "client", "role": "被告"},
                   {"name": "乙示例", "party_group": "other", "role": "被告"}]
        for contact in ({"category": "client", "notes": "原告：李甲 020-00000001"},
                        {"category": "client", "name": "李甲", "notes": "电话 020-00000001"},
                        {"category": "client", "name": "李甲", "organization": "乙示例"},
                        {"category": "opponent", "name": "甲示例"},
                        {"category": "litigation", "name": "示例\n电话：123"},
                        {"category": "opponent", "name": "李甲", "notes": "【委托方】"}):
            self.assertIn("contacts", self.rejected(422, "create_case", title="错误输入", parties=parties,
                                                    contacts=[contact]))
        self.assertIn("contacts", self.rejected(422, "create_case", title="备注误填", parties=parties,
                                                memo="原告：李甲 020-00000001；被告：赵乙 020-00000002"))
        self.assertIn("contacts", self.rejected(422, "create_case", title="同角色", parties=parties,
                                                party_contact="被告：李甲 020-00000001"))
        self.assertIn("claim_text", self.rejected(422, "create_case", title="数字",
                                                  claims=[{"claim_code": "1", "claim_text": "1"}]))
        with self.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_cases").fetchone()[0], 0)

    def test_defendant_group_requires_individual_selection_before_create(self):
        parties = [{"name": "示例主体" + role, "role": role, "party_group": "other"}
                   for role in ("原告", "被告一", "被告二", "被告三", "被告四")]
        error = self.rejected(422, "create_case", title="示例案件", parties=parties)
        self.assertIn("AskUserQuestion", error)
        with self.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_cases").fetchone()[0], 0)
        for party in parties:
            if party["role"] in ("被告二", "被告四"):
                party["party_group"] = "client"
        result = self.action("create_case", title="示例案件", parties=parties)
        self.assertEqual(result["saved_fields"]["其他当事人"], 3)
        detail = self.client.get("/api/case-manager/cases", params={"case_id": result["id"]}).json()
        self.assertEqual({p["role"] for p in detail["parties"] if p["party_group"] == "client"},
                         {"被告二", "被告四"})

    def test_client_selection_and_memo_only_pleading_errors_precede_every_write(self):
        name = "示例诉讼主体"
        party = {"name": name, "role": "原告"}
        other = {**party, "party_group": "other"}
        for body in ({"parties": [party]}, {"parties": [other]}, {"parties": [other], "client_selection": "specified"},
                     {"parties": [{**party, "party_group": "client"}], "client_selection": "unassigned"},
                     {"memo": "【原告】示例诉讼主体\n【被告】匿名机构\n【诉讼请求】示例请求"},
                     {"memo": "其他信息；被告一：匿名机构"}):
            error = self.rejected(422, "create_case", title="待选择案件", **body)
            self.assertIn("WorkBuddy", error)
            self.assertIn("多选", error)
            self.assertNotIn(name, error)
        for body in ({"memo": "【诉讼请求】支付示例款项"}, {"claims": [{"claim_text": " "}]},
                     {"case_numbers": [{"case_no": "（2099）示例1号、（2099）示例2号"}]},
                     {"case_no": "示例", "case_numbers": [{"court": "示例法院"}]},
                     {"parties": [{**party, "party_group": "client", "client_id": 1}]},
                     {"claims": [{"claim_text": "示例", "parent_claim_id": 7}]},
                     {"parties": [{**party, "party_group": "client", "identity_code": "X\x00"}]}):
            self.rejected(422, "create_case", title="待选择案件", **body)
        result = self.action("create_case", title="待选择案件", client_selection="unassigned",
                             parties=[other], court="示例机构", claims=[{"claim_text": "独立请求"}])
        self.assertNotIn("委托人", result["saved_fields"])
        self.assertNotIn("案号", result["saved_fields"])
        self.assertEqual(result["saved_fields"]["法院"], 1)
        with self.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_clients").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_cases").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_claims").fetchone()[0], 1)

    def test_reused_profile_is_never_enriched_or_echoed_and_conflict_rolls_back_all_rows(self):
        old = self.client.post("/api/case-manager/clients", json={
            "name": "匿名旧委托人", "client_type": "单位", "identity_code": "OLD-01", "address": "保留旧址",
        }).json()
        self.client.post("/api/case-manager/opponents", json={"name": "匿名旧对方", "opponent_type": "个人"})
        parties = [
            {"party_group": "client", "role": "被告", "name": "匿名旧委托人", "address": "不应用的新地址"},
            {"party_group": "other", "role": "原告", "name": "匿名旧对方", "identity_code": "NEW-01"},
        ]
        result = self.action("create_case", title="复用场景", parties=parties)
        self.assertEqual(result["saved_fields"]["沿用已有档案"], 2)
        self.assertNotIn("地址", result["saved_fields"])
        self.assertNotIn("OLD-01", str(result))
        self.assertNotIn("保留旧址", str(result))
        error = self.rejected(409, "create_case", title="冲突场景", court="测试机构", parties=[
            {"name": "应回滚的新增主体", "party_group": "other"},
            {**parties[0], "identity_code": "OTHER-02"},
        ])
        self.assertNotIn("OLD-01", error)
        with self.get_db() as conn:
            row = conn.execute("SELECT client_id,credit_code FROM case_manager_parties WHERE party_group='client'").fetchone()
            self.assertEqual(tuple(row), (old["id"], ""))
            self.assertEqual(tuple(conn.execute("SELECT identity_code,address FROM case_manager_clients").fetchone()),
                             ("OLD-01", "保留旧址"))
            self.assertEqual([tuple(r) for r in conn.execute("SELECT name,identity_code FROM case_manager_opponents")],
                             [("匿名旧对方", "")])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_cases").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_case_numbers").fetchone()[0], 0)

    def test_readback_failure_cancels_entire_case_including_party_archive(self):
        with self.get_db() as conn:
            conn.execute("""CREATE TRIGGER change_request AFTER INSERT ON case_manager_claims BEGIN
                UPDATE case_manager_claims SET claim_text='意外变更' WHERE id=NEW.id; END""")
        self.rejected(409, "create_case", title="匿名校验场景", case_no="示例号",
                      parties=[{"party_group": "client", "name": "匿名新委托人"}],
                      claims=[{"claim_text": "原请求"}])
        with self.get_db() as conn:
            for table in ("claims", "clients", "parties", "case_numbers", "cases", "audit_logs"):
                self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM case_manager_{table}").fetchone()[0], 0)

    def test_todo_preserves_closed_items_and_distinguishes_time_and_case(self):
        case_id = self.action("create_case", title="匿名待办案")["id"]
        payload = {"title": "匿名样本核对", "case_id": case_id, "remind_at": "2099-02-28 09:10"}
        result = self.action("create_todo", notes="原始备注", **payload)
        self.assertEqual(result["case_id"], case_id)
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_todos SET status='completed',remind_at=? WHERE id=?",
                         (payload["remind_at"], result["id"]))
        self.rejected(409, "create_todo", notes="不得重启原待办", **payload)
        self.action("create_todo", **{**payload, "remind_at": "2099-02-28 09:11"})
        self.action("create_todo", title=payload["title"], remind_at=payload["remind_at"])
        self.action("create_todo", title="全天待办", remind_at="2099-02-28")
        self.action("create_todo", title="未定日期")
        self.rejected(409, "create_todo", title="未定日期")
        with self.get_db() as conn:
            row = conn.execute("SELECT status,notes FROM case_manager_todos WHERE id=?", (result["id"],)).fetchone()
            self.assertEqual(tuple(row), ("completed", "原始备注"))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_todos").fetchone()[0], 5)
            # Three standalone todos have no owning case timeline.
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_audit_logs "
                                          "WHERE case_id=? AND entity_type='todo' AND action='created'",
                                          (case_id,)).fetchone()[0], 2)
        for when in ("", "2099-02-29", "2099-01-12 24:30", "2099/03/04", "2099-03-12T10:00"):
            self.rejected(422, "create_todo", title="日期测试", remind_at=when)

    def test_article_is_plain_text_and_duplicate_errors_do_not_disclose_titles(self):
        text = "第一段\n\n<script>测试</script> & 收录样稿\n通知公告"
        analysis = {"summary": "这是用于检验纯文本收录的样稿。\n1. 正文包含段落、空行和需要按文字处理的特殊符号。\n2. 最后另起一行，保留通知公告。", "claims": [], "no_claims_reason": "纯文本格式测试样稿。"}
        created = self.action("create_article", title="已有文章私有标题", content=text, **analysis)
        self.assertEqual(created["open_in_stella"], f"/?open_article={created['id']}")
        error = self.rejected(409, "create_article", title="另一标题", content=text, **analysis)
        self.assertNotIn(created["title"], error)
        with self.get_db() as conn:
            rows = conn.execute("SELECT content,tags FROM articles").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertNotIn("<script>", rows[0]["content"])
            self.assertIn("&lt;script&gt;测试&lt;/script&gt; &amp;", rows[0]["content"])
            self.assertIn("通知公告", rows[0]["content"])
            self.assertIn("WorkBuddy", rows[0]["tags"])

    def test_only_active_cases_with_existing_bindings_accept_materials(self):
        case_id, folder = self.bound_case()
        payload = {"filename": "样例.txt", "content": "样例正文"}
        for status in ("archived", "deleted"):
            with self.get_db() as conn:
                conn.execute("UPDATE case_manager_cases SET source_status=? WHERE id=?", (status, case_id))
            self.rejected(409, "add_material", case_id=case_id, **payload)
            self.rejected(409, "create_todo", case_id=case_id, title="匿名待办")
        self.assertFalse(list(folder.iterdir()))
        unbound = self.action("create_case", title="匿名未绑定")["id"]
        self.rejected(409, "add_material", case_id=unbound, **payload)
        self.rejected(409, "add_material", case_id=999, **payload)
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_cases SET source_status='active' WHERE id=?", (case_id,))
        moved = folder.rename(self.root / "moved")
        self.rejected(409, "add_material", case_id=case_id, **payload)
        self.assertFalse(list(moved.iterdir()))
        with self.get_db() as conn:
            self.assertEqual(conn.execute("SELECT real_path FROM case_manager_folder_bindings").fetchone()[0],
                             str(folder))

    def test_materials_use_managed_folder_and_never_overwrite(self):
        case_id, folder = self.bound_case()
        one = self.action("add_material", case_id=case_id, filename="材料.md", content="匿名甲")
        two = self.action("add_material", case_id=case_id, filename="材料.md",
                          content_base64=base64.b64encode("匿名乙".encode()).decode())
        self.assertNotEqual(one["title"], two["title"])
        self.assertEqual(set(two), {"case_id", "title", "open_in_stella", "id"})
        self.assertNotIn(str(folder), str(two))
        with self.get_db() as conn:
            rows = conn.execute("SELECT relative_path,source_type FROM case_manager_files ORDER BY id").fetchall()
            self.assertEqual([(folder / row[0]).read_bytes() for row in rows], ["匿名甲".encode(), "匿名乙".encode()])
            self.assertTrue(all(row["source_type"] == "workbuddy" for row in rows))
        office = BytesIO()
        with ZipFile(office, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", "<doc/>")
        for filename, data in (("样例.docx", office.getvalue()), ("样例.pdf", b"%PDF-1.5\n%%EOF")):
            saved = self.action("add_material", case_id=case_id, filename=filename,
                                content_base64=base64.b64encode(data).decode())
            self.assertEqual(next(folder.rglob(saved["title"])).read_bytes(), data)

    def test_invalid_materials_are_rejected_before_storage(self):
        case_id, folder = self.bound_case()
        for filename in ("../x.txt", "..\\x.md", "D:x.txt", "/x.txt", ".secret.txt", "file.sh",
                         "CON.txt", "a\u202ex.txt", "x.csv.exe", "样" * 80 + ".md"):
            self.rejected(422, "add_material", case_id=case_id, filename=filename, content="匿名内容")
        for args in ({}, {"content": "匿名", "content_base64": "YQ=="}, {"content_base64": "??"},
                     {"content_base64": "AA=="}, {"content": ""}, {"content": "a\0b"}):
            self.rejected(422, "add_material", case_id=case_id, filename="a.txt", **args)
        self.rejected(422, "add_material", case_id=case_id, filename="a.pdf", content="匿名")
        self.rejected(422, "add_material", case_id=case_id, filename="a.pdf", content_base64="YQ==")
        self.rejected(413, "add_material", case_id=case_id, filename="a.txt",
                      content="字" * (MAX_FILE_BYTES // 3 + 1))
        self.rejected(413, "add_material", case_id=case_id, filename="a.txt",
                      content_base64=base64.b64encode(b"x" * (MAX_FILE_BYTES + 1)).decode())
        self.assertFalse(list(folder.iterdir()))

    def test_material_cannot_follow_an_output_symlink(self):
        case_id, folder = self.bound_case()
        outside = self.root / "other"
        outside.mkdir()
        binding = self.client.get(f"/api/case-manager/cases/{case_id}/folder-binding").json()
        target = folder / binding["subdirs"]["download_material"]
        try:
            target.symlink_to(outside, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Directory symlinks unavailable: {error}")
        self.rejected(409, "add_material", case_id=case_id, filename="样本.txt", content="匿名")
        self.assertFalse(list(outside.iterdir()))

    def test_unsupported_fields_and_malformed_ids_cannot_be_coerced(self):
        self.rejected(422, "create_case", title="匿名", require_new_case=False)
        self.rejected(422, "create_case", title="匿名", folder_path="/example")
        self.rejected(422, "create_case", title="    ")
        self.rejected(422, "create_case", title="x" * 201)
        self.rejected(422, "create_article", title="匿名", content="   ")
        self.rejected(422, "create_article", title="匿名", content="x" * 200001)
        self.rejected(422, "create_todo", title="匿名", source_key="hidden-overwrite")
        for value in (None, True, 0, 2**63, "1"):
            self.rejected(422, "create_todo", title="匿名", case_id=value)
        self.rejected(422, "delete_case", case_id=1)

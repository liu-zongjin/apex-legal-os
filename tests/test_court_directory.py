import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.court_directory import register_court_directory_routes


class CourtDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "directory.db"

        def get_db():
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            return conn

        self.get_db = get_db
        app = FastAPI()
        register_court_directory_routes(app, get_db, Path(self.temp_dir.name))
        self.client = TestClient(app)

    def tearDown(self):
        self.temp_dir.cleanup()

    def import_entries(self, entries, source=None):
        with self.get_db() as conn:
            cur = conn.execute(
                """INSERT INTO court_directory_import_batches
                   (url,title,raw_text,published_at,status,extraction_json,created_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (source or "https://example.com/%s" % len(entries), "样例", "", "2026-01-01", "preview", json.dumps(entries, ensure_ascii=False), "2026-01-02"),
            )
            conn.commit()
        response = self.client.post(f"/api/court-directory/import-batches/{cur.lastrowid}/confirm")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_same_name_isolated_by_court_and_department_contact_kept(self):
        self.import_entries([
            {"court": "广州市中级人民法院", "department": "民一庭", "name": "示七某", "position": "法官", "phone": "13800000500"},
            {"court": "深圳市中级人民法院", "department": "民一庭", "name": "示七某", "position": "法官", "phone": "13900000800"},
            {"court": "广州市中级人民法院", "department": "执行局", "name": "", "position": "", "phone": "020-12345678"},
        ])
        items = self.client.get("/api/court-directory/contacts?q=示七某").json()["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual(len({item["court_id"] for item in items}), 2)
        department = self.client.get("/api/court-directory/contacts?q=执行局").json()["items"]
        self.assertEqual(department[0]["entity_kind"], "department")

    def test_history_is_preserved_and_manual_status_overrides_default_search(self):
        self.import_entries([
            {"court": "广州市中级人民法院", "department": "民一庭", "name": "李四", "position": "法官", "phone": "13800000500"},
            {"court": "广州市中级人民法院", "department": "民二庭", "name": "李四", "position": "法官", "phone": "13900000800"},
        ])
        person = self.client.get("/api/court-directory/contacts?q=李四").json()["items"][0]
        detail = self.client.get(f"/api/court-directory/people/{person['person_id']}").json()
        self.assertEqual(len(detail["contacts"]), 2)
        self.assertEqual(len(detail["affiliations"]), 2)
        first_contact = detail["contacts"][0]["id"]
        response = self.client.put("/api/court-directory/status", json={"target_kind": "contact", "target_id": first_contact, "status": "invalid"})
        self.assertEqual(response.status_code, 200)
        visible = self.client.get("/api/court-directory/contacts?q=李四").json()["items"]
        self.assertEqual(len(visible), 1)
        visible_response = self.client.get("/api/court-directory/contacts?q=李四").json()
        self.assertEqual(visible_response["total"], 1)
        historical_response = self.client.get("/api/court-directory/contacts?q=李四&include_history=true").json()
        historical = historical_response["items"]
        # 列表按人员归集，同一人员的历史号码在详情时间线中保留。
        self.assertEqual(len(historical), 1)
        self.assertEqual(historical_response["total"], 1)
        detail_after = self.client.get(f"/api/court-directory/people/{person['person_id']}").json()
        self.assertEqual(len(detail_after["contacts"]), 2)

    def test_unknown_court_in_case_or_import_text_never_creates_tree_node(self):
        self.import_entries([
            {"court": "2026年3月20日收到材料", "department": "", "name": "示七某", "position": "法官", "phone": "13800000500"},
        ])
        courts = self.client.get("/api/court-directory/courts").json()["items"]
        self.assertFalse(any(item["name"] == "2026年3月20日收到材料" for item in courts))
        self.assertEqual(self.client.get("/api/court-directory/contacts?q=示七某").json()["items"], [])

    def test_line_based_wechat_directory_pairs_names_with_the_following_phone_only(self):
        raw = """广州市中级人民法院通讯录
立案庭（诉讼服务中心）
内勤组
组长
车莉
83210306
法官助理
刘莹莹
83210285
刑事审判第一庭
内勤组
王智
83210341
刑一庭外线
83210400"""
        response = self.client.post("/api/court-directory/import-preview", json={
            "raw_text": raw,
            "court": "广州市中级人民法院",
        })
        self.assertEqual(response.status_code, 200, response.text)
        entries = response.json()["entries"]
        self.assertEqual(
            {(item["name"], item["phone"]) for item in entries},
            {("车莉", "83210306"), ("刘莹莹", "83210285"), ("王智", "83210341")},
        )
        self.assertTrue(all(item["department"] in {"立案庭", "刑事审判第一庭"} for item in entries))

    def test_table_directory_uses_external_phone_and_applies_title_department(self):
        raw = """刑庭通讯录
姓名 | 外线电话 | 内线电话
杨扬 | 81852023 | 82023
杨虹虹 | 81852019 | 82019
姚莉雅 | 81852029 | 82029
潘巧茹〔内勤〕 | 81852028 | 82028
"""
        response = self.client.post("/api/court-directory/import-preview", json={
            "raw_text": raw,
            "court": "佛山市南海区人民法院",
        })
        self.assertEqual(response.status_code, 200, response.text)
        entries = response.json()["entries"]
        self.assertEqual(
            [(item["name"], item["phone"]) for item in entries],
            [("杨扬", "81852023"), ("杨虹虹", "81852019"), ("姚莉雅", "81852029"), ("潘巧茹", "81852028")],
        )
        self.assertTrue(all(item["department"] == "刑事审判庭" for item in entries))

    def test_html_table_rows_never_borrow_a_later_row_phone(self):
        raw = """网页正文被压平，不应用于表格导入
部门\t姓名\t电话
立案庭（诉讼服务中心）\t冯静雯\t39122570
立案庭（诉讼服务中心）\t莫晓雪\t
立案庭（诉讼服务中心）\t张继辉\t39122564
"""
        response = self.client.post("/api/court-directory/import-preview", json={
            "raw_text": raw,
            "court": "广州市番禺区人民法院",
        })
        self.assertEqual(response.status_code, 200, response.text)
        entries = response.json()["entries"]
        self.assertEqual(
            [(item["name"], item["phone"]) for item in entries],
            [("冯静雯", "39122570"), ("张继辉", "39122564")],
        )

    def test_html_table_inherits_merged_department_and_expands_extension_prefix(self):
        raw = """拨打方式为 020-8300+以下4位号码
部 门\t人 员\t电话号码
刑事审判庭\t梁夏生\t8648
梁晓文\t8708
郑昕\t8512
"""
        response = self.client.post("/api/court-directory/import-preview", json={
            "raw_text": raw,
            "court": "广州市天河区人民法院",
        })
        self.assertEqual(response.status_code, 200, response.text)
        entries = response.json()["entries"]
        self.assertEqual(
            [(item["name"], item["phone"]) for item in entries],
            [("梁夏生", "02083008648"), ("梁晓文", "02083008708"), ("郑昕", "02083008512")],
        )
        self.assertTrue(all(item["department"] == "刑事审判庭" for item in entries))

    def test_name_accepts_any_nonempty_source_or_manual_value(self):
        self.import_entries([
            {"court": "广州市中级人民法院", "department": "立案庭", "name": "示七某", "position": "", "phone": "13800000500"},
        ])
        person = self.client.get("/api/court-directory/contacts?q=示七某").json()["items"][0]
        response = self.client.put(
            f"/api/court-directory/people/{person['person_id']}/name",
            json={"name": "值班窗口-A（夜班）"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        detail = self.client.get(f"/api/court-directory/people/{person['person_id']}").json()
        self.assertEqual(detail["person"]["name"], "值班窗口-A（夜班）")

    def test_department_and_person_results_share_all_pages(self):
        court = "广州市中级人民法院"
        self.import_entries([
            {"court": court, "name": f"示例人员{i:03d}", "department": "民一庭", "phone": "020-80000000"}
            for i in range(260)
        ] + [
            {"court": court, "department": f"示例窗口{i:03d}", "phone": "12368"}
            for i in range(302)
        ])
        self.import_entries([{"court": "北京市高级人民法院", "name": "范围外样例", "phone": "010-80000000"}])
        courts = self.client.get("/api/court-directory/courts").json()["items"]
        parent = next(c for c in courts if c["name"] == "广东省高级人民法院")
        self.assertEqual(parent["contact_count"], 562)
        params = {"court_id": parent["id"], "limit": 200}
        pages = [self.client.get("/api/court-directory/contacts", params={**params, "offset": offset}).json()
                 for offset in (0, 200, 400, 600)]
        self.assertTrue(all(page["total"] == 562 for page in pages))
        self.assertEqual([len(page["items"]) for page in pages], [200, 200, 162, 0])
        self.assertEqual(len({row["name"] for page in pages for row in page["items"]}), 562)
        filters = self.client.get("/api/court-directory/filters", params={"court_id": parent["id"]}).json()
        self.assertTrue(all(dept["court_name"] == court for dept in filters["departments"]))
        search = self.client.get("/api/court-directory/contacts", params={"q": "（０２０）８０００ ００００"}).json()
        self.assertEqual(search["total"], 260)
        self.assertEqual(search["items"][0]["primary_phone"], "020-80000000")

    def test_edit_is_atomic_and_returning_to_previous_department_keeps_active_assignment(self):
        court = "广州市中级人民法院"
        entry = {"court": court, "department": "民一庭", "name": "示例甲", "position": "法官", "phone": "020-80000001"}
        self.import_entries([entry], source="https://example.com/first")
        self.import_entries([entry], source="https://example.com/second")
        person = self.client.get("/api/court-directory/contacts?q=示例甲").json()["items"][0]
        path = f"/api/court-directory/people/{person['person_id']}"
        detail = self.client.get(path).json()
        self.assertEqual(len(detail["contacts"]), 2)
        contact_id = detail["contacts"][0]["id"]
        response = self.client.put(path, json={"name": "修订乙", "department": "执行局", "position": "书记员",
                                              "contacts": [{"id": contact_id, "phone": "无效号码"}]})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(path).json(), detail)

        for dept, position in [("执行局", "书记员"), ("民一庭", "法官"), ("执行局", "书记员")]:
            response = self.client.post(path + "/transfer", json={"department": dept, "position": position})
            self.assertEqual(response.status_code, 200, response.text)
        data = self.client.get(path).json()
        active = [a for a in data["affiliations"] if not a["ended_at"]]
        self.assertEqual([(a["department"], a["position"]) for a in active], [("执行局", "书记员")])
        self.assertEqual(self.client.get("/api/court-directory/contacts?position=法官").json()["total"], 0)
        history = self.client.get("/api/court-directory/contacts?position=法官&include_history=true").json()
        self.assertEqual(history["items"][0]["department"], "民事审判第一庭")
        response = self.client.put(path, json={"contacts": [{"id": contact_id, "status": "invalid"}]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/court-directory/contacts").json()["total"], 0)
        self.assertEqual(len(self.client.get(path).json()["contacts"]), 2)

    def test_public_html_uses_actual_cells_and_invalid_preview_remains_retryable(self):
        url = "https://example.com/directory"
        source = """<article><h1>广州市中级人民法院通讯录</h1><table>
        <tr><th>部 门</th><th>人员</th><th>职务</th><th>内线</th><th>外线电话</th></tr>
        <tr><td rowspan="3">立案庭</td><td>无号码</td><td>书记员</td><td>8000</td><td></td></tr>
        <tr><td>示例甲</td><td>法官</td><td>8001</td><td>020-80000001<br>020-80000002</td></tr>
        <tr><td>示例乙</td><td>法官</td><td>8002</td><td></td></tr>
        </table></article>"""
        response = httpx.Response(200, text=source, request=httpx.Request("GET", url))
        with patch("backend.court_directory.public_get", return_value=response):
            preview = self.client.post("/api/court-directory/import-preview", json={"url": url}).json()
        self.assertEqual([(row["name"], row["department"], row["position"], row["phone"]) for row in preview["entries"]],
                         [("示例甲", "立案庭", "法官", "020-80000001"), ("示例甲", "立案庭", "法官", "020-80000002")])
        entries = [{**entry, "_i": i} for i, entry in enumerate(preview["entries"])]
        confirm = f"/api/court-directory/import-batches/{preview['batch_id']}/confirm"
        invalid = [{**entries[0], "court": "未收录样例"}, entries[1]]
        self.assertEqual(self.client.post(confirm, json={"entries": invalid}).status_code, 400)
        self.assertEqual(self.client.get("/api/court-directory/contacts").json()["total"], 0)
        self.assertEqual(self.client.post(confirm, json={"entries": entries}).json()["imported"], 2)
        self.assertTrue(self.client.post(confirm, json={"entries": entries}).json()["already_confirmed"])
        match = self.client.get("/api/court-directory/contacts?q=02080000001").json()["items"][0]
        self.assertEqual(match["primary_phone"], "020-80000001")
        self.assertEqual(len(match["phones"].split(",")), 2)

    def test_discovery_preserves_words_and_distinguishes_verification_from_empty_results(self):
        path = "/api/court-directory/discover"
        url = "https://weixin.sogou.com/weixin"
        challenge = httpx.Response(200, text="<h1>请输入验证码</h1>", request=httpx.Request("GET", url))
        with patch("backend.court_directory.public_get", return_value=challenge) as fetch:
            result = self.client.post(path, json={"query": "法院   联系电话"}).json()
        self.assertEqual(result["status"], "limited")
        self.assertEqual(result["query"], "法院 联系电话")
        self.assertEqual(httpx.URL(fetch.call_args.args[1]).params["query"], "法院 联系电话")
        empty = httpx.Response(200, text='<div class="no-result">没有找到相关内容</div>', request=httpx.Request("GET", url))
        with patch("backend.court_directory.public_get", return_value=empty):
            self.assertEqual(self.client.post(path, json={}).json()["status"], "empty")
        results = httpx.Response(200, text="""<ul class="news-list">
          <li><h3><a href="/link?url=sample">示例法院通讯录</a></h3></li>
          <li><h3><a href="http://mp.weixin.qq.com/s/sample">示例法院联系电话</a></h3></li>
          </ul>""", request=httpx.Request("GET", url))
        with patch("backend.court_directory.public_get", return_value=results):
            items = self.client.post(path, json={}).json()["items"]
        self.assertEqual([item["title"] for item in items], ["示例法院通讯录", "示例法院联系电话"])
        self.assertEqual(items[1]["url"], "https://mp.weixin.qq.com/s/sample")

    def test_discovery_ranks_local_directories_and_filters_hiring_and_other_regions(self):
        path = "/api/court-directory/discover"
        new_results = httpx.Response(200, text="""<ol class="js-results"><li class="js-result-card-data"></li></ol>
          <div hidden>
            <article class="result-card"><a href="https://mp.weixin.qq.com/s/hiring">临溪法院招聘公告</a>
              <p>法院招聘联系电话</p></article>
            <article class="result-card"><a href="https://mp.weixin.qq.com/s/far">远山法院联系方式</a></article>
            <article class="result-card"><a href="https://mp.weixin.qq.com/s/visit">过来临溪法院办事</a>
              <p>留存了各庭室更新电话</p></article>
            <article class="result-card"><a href="https://mp.weixin.qq.com/s/region">青川市法院联系方式</a>
              <p>含临溪法院部门电话</p></article>
            <article class="result-card"><a href="https://mp.weixin.qq.com/s/local" class="text-yb-h2">临溪法院通讯录</a>
              <a href="https://mp.weixin.qq.com/s/local">&lt;section&gt;同一篇文章的摘要&lt;/section&gt;</a></article>
          </div>""", request=httpx.Request("GET", "https://www.sogou.com/iweixin"))
        with patch("backend.court_directory.public_get", return_value=new_results):
            result = self.client.post(path, json={"query": "临溪法院 通讯录"}).json()
            none = self.client.post(path, json={"query": "云岸法院 电话"}).json()
        self.assertEqual(result["status"], "ok")
        self.assertEqual([(item["title"], item["snippet"]) for item in result["items"]],
                         [("临溪法院通讯录", "同一篇文章的摘要"), ("过来临溪法院办事", "留存了各庭室更新电话"),
                          ("青川市法院联系方式", "含临溪法院部门电话")])
        self.assertEqual((none["status"], none["items"]), ("no_directory", []))

    def test_article_preview_reports_wechat_verification_and_keeps_pasted_table_rows(self):
        path = "/api/court-directory/import-preview"
        url = "http://mp.weixin.qq.com/s/sample"
        challenge = httpx.Response(200, text="<h1>环境异常</h1><p>完成验证后即可继续访问。</p>",
                                   request=httpx.Request("GET", "https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha"))
        unavailable = httpx.Response(200, text="<h1>该内容已被发布者删除</h1>",
                                     request=httpx.Request("GET", "https://mp.weixin.qq.com/s/sample"))
        for page, label in [(challenge, "微信要求完成访问验证"), (unavailable, "微信提示文章已下架")]:
            with patch("backend.court_directory.public_get", return_value=page) as transport:
                response = self.client.post(path, json={"url": url})
                self.assertEqual(transport.call_args.args[1], "https://mp.weixin.qq.com/s/sample")
            self.assertEqual(response.status_code, 422)
            self.assertIn(label, response.json()["detail"])
        plain = "部门\n姓名\n电话\n立案庭\n匿名甲\n匿名乙\n020-80000002"
        copied = """<table><tr><th>部门</th><th>姓名</th><th>电话</th></tr>
            <tr><td rowspan="2">立案庭</td><td>匿名甲</td><td></td></tr>
            <tr><td>匿名乙</td><td>020-80000002</td></tr></table>"""
        with patch("backend.court_directory.public_get") as transport:
            preview = self.client.post(path, json={"url": url, "raw_text": plain, "raw_html": copied,
                                                   "court": "广州市中级人民法院"})
            transport.assert_not_called()
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual([(e["name"], e["department"], e["phone"]) for e in preview.json()["entries"]],
                         [("匿名乙", "立案庭", "020-80000002")])
        self.assertEqual(self.client.get("/api/court-directory/contacts").json()["total"], 0)

    def test_case_sync_does_not_cross_pair_names_or_reinsert_manually_changed_data(self):
        from backend.database_bootstrap import init_db

        init_db(self.db_path, self.get_db)
        note = "一审法官：示例甲 电话：020-80000001，书记员：示例乙 电话：020-80000002\n一审法官 电话：020-80000003"
        with self.get_db() as conn:
            case_id = conn.execute("""INSERT INTO case_manager_cases(title,created_at,updated_at)
                VALUES('匿名案件','2026-01-01','2026-01-01')""").lastrowid
            conn.execute("""INSERT INTO case_manager_case_numbers(case_id,case_no,court,handler_contact,created_at,updated_at)
                VALUES(?,?,?,?,?,?)""", (case_id, "示例案号", "广州市中级人民法院", note,
                    "2026-01-01", "2026-01-01"))
        sync = "/api/court-directory/backfill-cases"
        self.assertEqual(self.client.post(sync).json()["contacts"], 2)
        items = self.client.get("/api/court-directory/contacts").json()["items"]
        self.assertEqual({row["name"]: row["phones"] for row in items},
                         {"示例甲": "020-80000001", "示例乙": "020-80000002"})
        person = next(row for row in items if row["name"] == "示例甲")
        path = f"/api/court-directory/people/{person['person_id']}"
        detail = self.client.get(path).json()
        self.assertEqual(detail["contacts"][0]["case_number"], "示例案号")
        self.assertEqual(self.client.put(path, json={"name": "更正甲"}).status_code, 200)
        self.assertEqual(self.client.post(sync).json()["contacts"], 0)
        self.assertEqual(self.client.get("/api/court-directory/contacts?q=示例甲").json()["total"], 0)
        with self.get_db() as conn:
            conn.execute("""INSERT INTO case_manager_case_numbers(case_id,case_no,court,handler_contact,created_at,updated_at)
                VALUES(?,?,?,?,?,?)""", (case_id, "第二个示例案号", "深圳市中级人民法院", note, "2026-01-01", "2026-01-01"))
        self.assertEqual(self.client.post(sync).json()["contacts"], 2)
        self.assertEqual(len(self.client.get(path).json()["contacts"]), 1)

    def test_photo_preview_uses_local_ocr_and_retains_source(self):
        vision_text = "部门 | 姓名 | 电话\n立案庭 | 示例甲 | 020-80000000"
        with patch("backend.court_directory._vision_ocr_image", return_value=vision_text), patch.dict(
            "sys.modules", {"pytesseract": None}
        ):
            preview = self.client.post("/api/court-directory/import-image-preview",
                                       params={"court": "广州市中级人民法院"},
                                       files={"file": ("通讯录.png", b"fixture", "image/png")}).json()
        self.assertEqual(len(preview["entries"]), 1)
        self.assertEqual(preview["entries"][0]["name"], "示例甲")
        self.assertEqual(preview["entries"][0]["department"], "立案庭")
        path = f"/api/court-directory/import-batches/{preview['batch_id']}/confirm"
        self.assertEqual(self.client.post(path).json()["imported"], 1)
        person = self.client.get("/api/court-directory/contacts").json()["items"][0]
        contact = self.client.get(f"/api/court-directory/people/{person['person_id']}").json()["contacts"][0]
        self.assertTrue(contact["source_url"].startswith("image-ocr:"))
        self.assertTrue(contact["recorded_at"])

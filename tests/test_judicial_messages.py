import asyncio
import datetime as dt
import hashlib
import hmac
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs

from backend import judicial_messages as jm
from backend.judicial_sms_parsing import judicial_mail_hint
from backend.judicial_automation import add_schema as add_automation_schema
from backend.judicial_automation import register_routes as register_judicial_automation_routes
from backend.case_automation import COURT_DOCUMENT_SUBDIR, bind_case_folder
from backend.migrations import migrate_database
from tests.case_manager_fixture import case_manager_client
from backend.judicial_messages import (
    _attributed_text,
    _best_message_body,
    _browser_executable,
    _court_delivery_params,
    _ensure_schema,
    _friendly_browser_error,
    _gdems_delivery_id,
    _gdems_document_manifest,
    _gzac_delivery_item_key,
    _gzac_delivery_params,
    _gzac_document_params,
    _gzac_sms_ref_id,
    _gzac_sms_search_id,
    _is_gzac_search_url,
    _html_download_candidates,
    _is_court_platform_homepage,
    _message_rows,
    annotate_message_sources,
    classify_text,
    extract_document_urls,
    extract_case_numbers,
    extract_fields,
    is_verification_code_text,
    normalize_case_no,
    register_judicial_message_routes,
    _valid_document,
)


class JudicialMessageParsingTests(unittest.TestCase):
    def test_home_mail_uses_only_judicial_envelope_signals(self):
        number = "（2026）穗仲案字第888号"
        self.assertEqual(judicial_mail_hint(number + "开庭通知书", "示例仲裁委员会")["judicial"]["case_numbers"], [number])
        self.assertIn("judicial", judicial_mail_hint("补正通知", "示例人民法院"))
        self.assertEqual(judicial_mail_hint("送达验证码 999999", "人民法院"), {})
        self.assertEqual(judicial_mail_hint("包裹已送达", "示例物流"), {})
        self.assertEqual(judicial_mail_hint("开庭实务培训", "示例课堂"), {})

    def test_court_payment_page_is_not_a_delivery_document(self):
        self.assertTrue(jm._is_court_payment_page('http://my.e-court.gov.cn:8090/pay/payDetail?CBh=example'))
        self.assertFalse(jm._is_court_payment_page('https://my.e-court.gov.cn/documents/file.pdf'))
        self.assertFalse(jm._is_court_payment_page('https://example.com/pay/payDetail'))

    def test_court_phone_verification_sequence(self):
        async def run():
            attempts = []
            def handler(request):
                suffix = json.loads(request.content)['jyz']
                attempts.append(suffix)
                return jm.httpx.Response(200, json={'code': 200} if suffix == '0002' else {'code': 500, 'msg': '核验失败'}, request=request)
            async with jm.httpx.AsyncClient(transport=jm.httpx.MockTransport(handler)) as client:
                with patch.object(jm.asyncio, 'sleep', new_callable=AsyncMock) as sleep:
                    with self.assertRaises(jm.HTTPException) as error:
                        await jm._verify_court_phones(client, 'https://court.example/check', {}, [])
                    self.assertEqual(error.exception.status_code, 400)
                    self.assertEqual(attempts, [])
                    await jm._verify_court_phones(client, 'https://court.example/check', {}, ['13800000001', '13800000002', '13800000003'])
                    self.assertEqual(attempts, ['0001', '0002'])
                    sleep.assert_awaited_once_with(3)
                    attempts.clear()
                    with self.assertRaises(jm.HTTPException) as error:
                        await jm._verify_court_phones(client, 'https://court.example/check', {}, ['13800000001', '13800000003', '13800000004'])
                    self.assertIn('均未通过', error.exception.detail)
                    self.assertEqual(attempts, ['0001', '0003', '0004'])
            def limited(request):
                return jm.httpx.Response(200, json={'code': 500, 'msg': '核验失败，操作频繁'}, request=request)
            async with jm.httpx.AsyncClient(transport=jm.httpx.MockTransport(limited)) as client:
                with patch.object(jm.asyncio, 'sleep', new_callable=AsyncMock) as sleep:
                    with self.assertRaises(jm.HTTPException) as error:
                        await jm._verify_court_phones(client, 'https://court.example/check', {}, ['13800000001', '13800000002'])
                    self.assertIn('稍后重试', error.exception.detail)
                    sleep.assert_not_awaited()
        asyncio.run(run())

    def test_attributed_body_keeps_curly_quotes_and_commas(self):
        full = (
            "【广州法院】您好！您通过12368诉讼信息服务平台提交的工单现已办结，"
            "答复内容为“2026.7.3下午已电话联系”，满意请回复A，基本满意请回复B。"
        )
        blob = b"NSString\x00NSObject\x01" + full.encode("utf-8") + b"\x02iI\x00"
        self.assertEqual(_attributed_text(blob), full)
        truncated = full.split("“", 1)[0]
        self.assertEqual(_best_message_body(truncated, blob), full)

    def test_case_number_normalization_and_extraction(self):
        text = "广州市中级人民法院通知：案号 (2026) 粤01民终 1234号，请按时参加庭询。"
        self.assertEqual(extract_case_numbers(text), ["（2026）粤01民终1234号"])
        self.assertEqual(normalize_case_no("（2026） 粤 01 民终 1234 号"), "（2026）粤01民终1234号")

    def test_fixed_categories(self):
        self.assertEqual(classify_text("定于明日开庭审理"), "开庭/庭询/听证")
        self.assertEqual(classify_text("请在期限内完成电子送达文书查收"), "材料或电子送达")
        self.assertEqual(classify_text("举证期限截止前提交证据"), "举证/答辩/补正期限")
        self.assertEqual(classify_text("原开庭时间取消，另行通知"), "变更/取消")
        self.assertEqual(classify_text("普通快递已经到达驿站"), "")

    def test_bankruptcy_creditors_meeting_notice(self):
        body = (
            "【通知服务商】刘先生您好！某公司等18家关联企业第二次债权人会议，"
            "定于2026年10月12日14:00以网络方式召开。会议前将收到通知短信，"
            "请根据短信提示获取验证码方式登录系统观看会议直播、投票表决。\n"
            "某公司等18家关联企业管理人\n2026年9月30日"
        )
        fields = extract_fields(body, "2026-09-30 15:15:00")
        self.assertEqual(fields["category"], "其他重要通知")
        self.assertEqual(fields["event_at"], "2026-10-12 14:00")
        self.assertEqual(fields["institution"], "某公司等18家关联企业管理人")
        self.assertFalse(is_verification_code_text(body))
        self.assertFalse(jm.is_bankruptcy_meeting_notice("银行债权人会议营销活动"))

    def test_verification_codes_are_not_case_reminders(self):
        self.assertTrue(is_verification_code_text("【广州仲裁委员会】您的验证码是：899177"))
        self.assertTrue(is_verification_code_text("这是您预览司法文书材料的验证码V4A3，120秒内有效"))
        self.assertFalse(is_verification_code_text("案号（2026）粤01民终123号，开庭验证码为123456"))
        self.assertFalse(is_verification_code_text("请用手机号获取验证码方式登录系统参加债权人会议"))

    def test_extract_fields_with_afternoon_time(self):
        fields = extract_fields(
            "【广州市中级人民法院】案号：（2026）粤01民终1234号，2026年8月2日下午3时30分开庭，地点：第九法庭。",
            "2026-07-22 10:00:00",
        )
        self.assertEqual(fields["category"], "开庭/庭询/听证")
        self.assertEqual(fields["institution"], "广州市中级人民法院")
        self.assertEqual(fields["event_at"], "2026-08-02 15:30")
        self.assertIn("第九法庭", fields["location"])

    def test_rescheduled_hearing_uses_the_replacement_time(self):
        fields = extract_fields(
            "【示例仲裁委员会】本案原定于2026年12月2日09时30分开庭，"
            "现因故变更为2026年12月15日 14时30分在第六仲裁庭开庭。",
            "2026-11-24 18:00:00",
        )
        self.assertEqual(fields["category"], "变更/取消")
        self.assertEqual(fields["hearing_schedule_change"], "rescheduled")
        self.assertEqual(fields["event_type"], "开庭")
        self.assertEqual(fields["event_at"], "2026-12-15 14:30")

    def test_delayed_notice_never_reinterprets_explicit_year(self):
        body = "【模拟法院】原定于2026 年 12 月 2 日09:30开庭，现改为2026年12月15日14:30开庭。"
        fields = extract_fields(body, "2027-01-01 09:00")
        self.assertEqual(fields["datetimes"], ["2026-12-02 09:30", "2026-12-15 14:30"])
        self.assertEqual(fields["event_at"], "2026-12-15 14:30")
        # A genuinely yearless date in the same notice can still be inferred.
        fields = extract_fields("【模拟法院】原定2026年12月2日09:30开庭，现改为1月6日14:30开庭。",
                                "2027-01-01 09:00")
        self.assertEqual(fields["datetimes"], ["2026-12-02 09:30", "2027-01-06 14:30"])
        self.assertEqual(fields["event_at"], "2027-01-06 14:30")
        self.assertEqual(extract_fields("2025年2月29日09:30开庭", "2024-01-01")["datetimes"], [])

    def test_rescheduled_hearing_infers_the_new_year_only_when_allowed(self):
        text = "开庭时间由2026年12月2日09:30调整至12月15日下午2时30分，请准时出席。"
        fields = extract_fields(text, "2026-11-24 18:00:00")
        self.assertEqual(fields["event_at"], "2026-12-15 14:30")
        fields = extract_fields(text, allow_inferred_year=False)
        self.assertEqual(fields["hearing_schedule_change"], "unscheduled")
        self.assertEqual(fields["event_at"], "")

    def test_hearing_reschedule_keeps_half_hour_and_ignores_a_cancellation_instruction(self):
        fields = extract_fields(
            "原定2026年12月2日9时30分开庭，现变更至2026年12月15日下午2点半开庭。"
            "如需申请取消开庭，请联系。"
        )
        self.assertEqual(fields["hearing_schedule_change"], "rescheduled")
        self.assertEqual(fields["event_at"], "2026-12-15 14:30")

    def test_cancelled_hearing_has_no_event_time(self):
        for text in (
            "原定于2026年12月2日09时30分开庭，现因故取消，另行通知。",
            "原定于2026年12月2日09时30分开庭，现改至2026-12-15，具体时间另行通知。",
            "原定于2026年12月2日09时30分开庭因故改期至明日、具体时间另行通知。",
            "原定于2026年12月2日09时30分开庭，改期至2026年12月15日14时30分开庭，后因故取消。",
        ):
            with self.subTest(text=text):
                fields = extract_fields(text)
                self.assertEqual(fields["hearing_schedule_change"], "unscheduled")
                self.assertEqual(fields["event_at"], "")

    def test_cancellation_of_original_hearing_preserves_replacement_time(self):
        fields = extract_fields(
            "开庭时间调整至2026年12月15日14时30分，原开庭安排取消。",
        )
        self.assertEqual(fields["hearing_schedule_change"], "rescheduled")
        self.assertEqual(fields["event_at"], "2026-12-15 14:30")

    def test_changed_filing_deadline_does_not_reschedule_the_hearing(self):
        fields = extract_fields(
            "原定于2026年12月2日09时30分开庭，举证期限变更至2026年12月1日14时30分。",
        )
        self.assertNotIn("hearing_schedule_change", fields)
        self.assertEqual(fields["event_at"], "2026-12-02 09:30")

    def test_document_links_and_login_pages(self):
        text = "请查收 https://example.com/doc.pdf，备用链接：https://example.com/login。"
        self.assertEqual(
            extract_document_urls(text),
            ["https://example.com/doc.pdf", "https://example.com/login"],
        )
        self.assertEqual(_valid_document(b"%PDF-1.7", "notice.bin"), (True, ".pdf"))
        self.assertEqual(
            _valid_document("<html><title>登录</title></html>".encode(), "download", "text/html"),
            (False, "login"),
        )
        verification_page = """
            <html><input placeholder="请输入您的手机号码">
            <input id="validateCode"><script>$.post('/v3/dzsd/getCode')</script>
            <label>短信验证码</label></html>
        """
        self.assertEqual(
            _valid_document(verification_page.encode(), "delivery", "text/html;charset=UTF-8"),
            (False, "verification"),
        )
        self.assertEqual(
            _valid_document(b"<html><a href='/document'>view</a></html>", "delivery", "text/html"),
            (False, "interaction"),
        )

    def test_court_delivery_url_is_distinguished_from_optional_login_homepage(self):
        delivery = (
            "https://zxfw.court.gov.cn/zxfw/#/pagesAjkj/app/wssd/index"
            "?qdbh=queue-id&sdbh=delivery-id&sdsin=sms-token"
        )
        self.assertEqual(
            _court_delivery_params(delivery),
            {
                "qdbh": "queue-id",
                "sdbh": "delivery-id",
                "sdsin": "sms-token",
                "mm": "",
            },
        )
        self.assertFalse(_is_court_platform_homepage(delivery))
        self.assertTrue(_is_court_platform_homepage("https://zxfw.court.gov.cn/"))
        self.assertTrue(_is_court_platform_homepage("https://zxfw.court.gov.cn/zxfw/"))

    def test_gdems_delivery_page_helpers(self):
        url = "https://sd.gdems.com/v3/dzsd/3KTOxA9aPL5l0UjL"
        self.assertEqual(_gdems_delivery_id(url), "3KTOxA9aPL5l0UjL")
        self.assertEqual(_gdems_delivery_id("https://example.com/v3/dzsd/abc123"), "")
        links = _html_download_candidates(
            "<script src='/static/app.js'></script><a href='/v3/dzsd/download?id=8'>下载文书</a>",
            url,
        )
        self.assertEqual(links, ["https://sd.gdems.com/v3/dzsd/download?id=8"])
        html = """
        <script>
        function downloadWs(id) {
          var url = "/v3/dzsd/d/link-123/" + "delivery-token/" + id;
          window.open(url);
        }
        </script>
        <div class="wsClass" onclick="downloadWs('doc-one')">
          <img src="/static/pdf.png"><label>保全告知书 .pdf</label>
        </div>
        <div class="wsClass" onclick="downloadWs('doc-two')">
          <label>裁定书 .pdf</label>
        </div>
        """
        self.assertEqual(
            _gdems_document_manifest(html, url),
            [
                {
                    "key": "doc-one",
                    "url": "https://sd.gdems.com/v3/dzsd/d/link-123/delivery-token/doc-one",
                    "filename": "保全告知书.pdf",
                },
                {
                    "key": "doc-two",
                    "url": "https://sd.gdems.com/v3/dzsd/d/link-123/delivery-token/doc-two",
                    "filename": "裁定书.pdf",
                },
            ],
        )

    def test_gzac_sms_lookup_credentials_are_extracted_strictly(self):
        text = (
            "【广州仲裁委员会】案号：（2024）穗仲案字第36589号，请登录 "
            "https://new.gzac.org/search/?s=delivery-id&src=sms&mc=reference-id "
            "查询案件相关材料，联系方式查询码：3f84d6。"
        )
        params = _gzac_delivery_params(text)
        self.assertEqual(
            params,
            {
                "case_year": "2024",
                "case_no": "36589",
                "query_code": "3f84d6",
                "source_url": "https://new.gzac.org/search/?s=delivery-id&src=sms&mc=reference-id",
            },
        )
        self.assertTrue(_is_gzac_search_url(params["source_url"]))
        self.assertFalse(_is_gzac_search_url("https://new.gzac.org/secretary/showEmailAndSms"))
        self.assertEqual(_gzac_delivery_params("查询码 3f84d6，请访问 https://new.gzac.org/search/"), {})
        document = {"source_path": '{"case_year":"2024","case_no":"36589","query_code":"3f84d6","key":"file-code"}'}
        self.assertEqual(_gzac_document_params(document), {"case_year": "2024", "case_no": "36589", "query_code": "3f84d6"})
        self.assertEqual(_gzac_delivery_item_key(document), "file-code")

    def test_gzac_sms_search_id_is_extracted_for_materials_lookup(self):
        url = "https://new.gzac.org/search?s=delivery-id&src=sms&mc=reference-id"
        self.assertEqual(_gzac_sms_search_id(url), "delivery-id")
        self.assertEqual(_gzac_sms_search_id("https://new.gzac.org/search"), "")
        self.assertEqual(_gzac_sms_ref_id(url), "reference-id")

    def test_browser_takeover_errors_are_user_friendly(self):
        error = RuntimeError(
            "BrowserType.launch_persistent_context: "
            "Target page, context or browser has been closed\nBrowser logs: ..."
        )
        message = _friendly_browser_error(error)
        self.assertIn("接管窗口已关闭", message)
        self.assertNotIn("BrowserType", message)
        self.assertTrue(_browser_executable() == "" or Path(_browser_executable()).is_file())


class JudicialMessageStorageTests(unittest.TestCase):
    gdems_delivery_path = "/v3/dzsd/test-delivery"
    gdems_identity_page = """<!doctype html><html>
        <title>身份核验</title>
        <input aria-label="证件号码后四位">
        <button>切换输入手机号后四位</button>
        <script src="/v3/static/wssd/verify.js?v=1"></script>
    </html>"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.app_db = self.root / "app.db"

        def get_db():
            conn = sqlite3.connect(self.app_db)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            return conn

        self.get_db = get_db
        with self.get_db() as conn:
            conn.executescript(
                """
                CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT,source_status TEXT DEFAULT 'active');
                CREATE TABLE case_manager_todos(id INTEGER PRIMARY KEY,case_id INTEGER,title TEXT,updated_at TEXT);
                """
            )
            conn.execute("INSERT INTO case_manager_cases(id,title) VALUES (1,'测试案件')")
            conn.execute("INSERT INTO case_manager_todos(id,case_id,title,updated_at) VALUES (7,1,'提交材料','2026-07-22 10:00:00')")
            add_automation_schema(conn)
            conn.commit()
        _ensure_schema(self.get_db)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_schema_defaults_are_privacy_conscious(self):
        with self.get_db() as conn:
            settings = conn.execute("SELECT * FROM case_manager_message_settings WHERE id=1").fetchone()
            trusted = conn.execute("SELECT * FROM case_manager_trusted_senders WHERE sender='12368'").fetchone()
        self.assertEqual(settings["poll_interval_seconds"], 300)
        self.assertEqual(settings["backfill_days"], 90)
        self.assertTrue(settings["hmac_secret"])
        self.assertEqual(trusted["verified"], 0)
        with self.get_db() as conn:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_judicial_messages)").fetchall()}
        self.assertTrue({"imported_scan_run_id", "is_new", "is_deleted", "deleted_at"}.issubset(columns))
        self.assertEqual(json.loads(settings["recipient_phones_json"]), [])

    def test_recipient_phone_deletions_survive_settings_reopen_and_restart(self):
        path = "/api/case-manager/judicial-messages/settings"
        keep = ["13800000003", "13800000001"]
        legacy = keep + ["18600001011", "17600000902"]
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_message_settings SET recipient_phones_json=? WHERE id=1",
                         (json.dumps(legacy),))

        def restart():
            app = self._route_app()
            register_judicial_message_routes(app, self.get_db, {})
            return app.routes[("GET", path)], app.routes[("PUT", path)]

        with patch.object(jm, "JUDICIAL_STAGING_DIR", self.root / "staging"), \
             patch.object(jm, "effective_purpose_model", return_value=jm.DEFAULT_AI_MODEL), \
             patch("backend.ai_config.load_ai_prefs", return_value={}), patch("backend.ai_config.save_ai_prefs"):
            read, save = restart()
            self.assertEqual(read()["recipient_phones"], legacy)
            for phones in (keep, [], keep + ["13800000002"]):
                with self.subTest(count=len(phones)):
                    request = SimpleNamespace(json=AsyncMock(return_value={"recipient_phones": phones}))
                    saved = asyncio.run(save(request))
                    self.assertEqual(saved["settings"]["recipient_phones"], phones)
                    self.assertEqual(read()["recipient_phones"], phones)
                    read, save = restart()
                    self.assertEqual(read()["recipient_phones"], phones)
                    with self.get_db() as conn:
                        raw = conn.execute("SELECT recipient_phones_json FROM case_manager_message_settings WHERE id=1").fetchone()[0]
                    self.assertEqual(json.loads(raw), phones)
            with self.assertRaises(jm.HTTPException) as error:
                asyncio.run(save(SimpleNamespace(json=AsyncMock(return_value={"recipient_phones": legacy}))))
            self.assertEqual(error.exception.status_code, 400)
            self.assertEqual(read()["recipient_phones"], keep + ["13800000002"])

    def test_message_source_annotation(self):
        with self.get_db() as conn:
            conn.execute(
                """INSERT INTO case_manager_judicial_messages
                   (id,fingerprint,received_at,workflow_status,created_at,updated_at)
                   VALUES (3,'fingerprint','2026-07-22 09:00:00','auto_written','2026-07-22','2026-07-22')"""
            )
            conn.execute(
                """INSERT INTO case_manager_message_links
                   (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                   VALUES (3,1,'todo',7,'auto','2026-07-22 10:00:00','2026-07-22 10:00:00')"""
            )
            conn.commit()
        items = annotate_message_sources(self.get_db, [{"id": 7, "title": "提交材料"}], "todo")
        self.assertEqual(items[0]["source_message_id"], 3)
        self.assertEqual(items[0]["message_created_mode"], "auto")

    @staticmethod
    def _route_app():
        class RouteApp:
            def __init__(self):
                self.routes = {}

            def _decorator(self, method, path):
                def register(fn):
                    self.routes[(method, path)] = fn
                    return fn
                return register

            def get(self, path): return self._decorator("GET", path)
            def post(self, path): return self._decorator("POST", path)
            def put(self, path): return self._decorator("PUT", path)
            def on_event(self, event): return self._decorator(event, event)

        return RouteApp()

    def _seed_gzac_delivery_message(self, body, url):
        with self.get_db() as conn:
            conn.execute(
                """CREATE TABLE case_manager_files(
                       id INTEGER PRIMARY KEY,case_id INTEGER,category TEXT,sha256 TEXT,
                       relative_path TEXT,absolute_path TEXT)"""
            )
            conn.execute(
                """INSERT INTO case_manager_judicial_messages
                   (id,fingerprint,received_at,raw_body,workflow_status,matched_case_id,created_at,updated_at)
                   VALUES (8,'gzac-fingerprint','2026-09-04 16:10:00',?,'pending',1,'2026-09-04','2026-09-04')""",
                (body,),
            )
            conn.execute(
                """INSERT INTO case_manager_message_documents
                   (message_id,source_kind,source_url,source_path,original_filename,status,created_at,updated_at)
                   VALUES (8,'gzac_delivery',?,?,'广州仲裁委电子送达','discovered','2026-09-04','2026-09-04')""",
                (url, json.dumps({"case_year": "2024", "case_no": "36589", "query_code": "3f84d6"})),
            )
            conn.commit()
        return int(
            self.get_db()
            .execute("SELECT id FROM case_manager_message_documents WHERE message_id=8")
            .fetchone()[0]
        )

    def _seed_gdems_delivery(self, phones):
        url = f"https://sd.gdems.com{self.gdems_delivery_path}"
        with self.get_db() as conn:
            conn.execute(
                """CREATE TABLE case_manager_files(
                       id INTEGER PRIMARY KEY,case_id INTEGER,category TEXT,sha256 TEXT,
                       relative_path TEXT,absolute_path TEXT)"""
            )
            conn.execute(
                """INSERT INTO case_manager_judicial_messages
                   (id,fingerprint,received_at,raw_body,workflow_status,created_at,updated_at)
                   VALUES (8,'gdems-fixture','2026-01-01',?,'pending','2026-01-01','2026-01-01')""",
                (url,),
            )
            cursor = conn.execute(
                """INSERT INTO case_manager_message_documents
                   (message_id,source_kind,source_url,original_filename,status,created_at,updated_at)
                   VALUES (8,'url',?,'test-delivery','needs_login','2026-01-01','2026-01-01')""",
                (url,),
            )
            conn.execute(
                "UPDATE case_manager_message_settings SET recipient_phones_json=? WHERE id=1",
                (json.dumps(phones),),
            )
            conn.commit()
        return cursor.lastrowid

    def _call_gdems_route(self, document_id, action, handle_request, body=None, callbacks=None):
        app = self._route_app()
        original_client = jm.httpx.AsyncClient
        clients = []

        def portal(request):
            self.assertEqual(request.url.host, "sd.gdems.com")
            return handle_request(request)

        def create_client(*args, **kwargs):
            client = original_client(*args, transport=jm.httpx.MockTransport(portal), **kwargs)
            clients.append(client)
            return client

        async def run():
            path = "/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/" + action
            route = app.routes[("POST", path)]
            args = (8, document_id)
            if body is not None:
                args += (SimpleNamespace(json=AsyncMock(return_value=body)),)
            try:
                return await route(*args)
            finally:
                for client in clients:
                    await client.aclose()

        with patch.object(jm, "JUDICIAL_STAGING_DIR", self.root / "staging"), \
             patch.object(jm, "_validate_public_url"), \
             patch.object(jm.httpx, "AsyncClient", side_effect=create_client), \
             patch.object(jm.asyncio, "sleep", new_callable=AsyncMock):
            register_judicial_message_routes(app, self.get_db, callbacks or {})
            return asyncio.run(run())

    def test_gdems_download_verifies_distinct_phone_suffixes_and_stages_both_documents(self):
        self._check_gdems_download(case_folder_available=False)

    def test_gdems_download_archives_both_documents_when_case_folder_is_available(self):
        self._check_gdems_download(case_folder_available=True)

    def _check_gdems_download(self, case_folder_available):
        document_id = self._seed_gdems_delivery(["13800000001", "13900000001", "13800000002"])
        attempts = []
        downloads = {
            "/v3/dzsd/d/test-delivery/test-token/notice": b"%PDF-1.7\nnotice",
            "/v3/dzsd/d/test-delivery/test-token/decision": b"%PDF-1.7\ndecision",
        }
        verified_page = """<!doctype html><html><script>
            function downloadWs(id) {
                window.open('/v3/dzsd/d/test-delivery/' + 'test-token/' + id);
            }
            </script>
            <div class="wsClass" onclick="downloadWs('notice')"><label>送达通知书 .pdf</label></div>
            <div class="wsClass" onclick="downloadWs('decision')"><label>裁定书 .pdf</label></div>
        </html>"""

        def portal(request):
            path = request.url.path
            if request.method == "POST":
                self.assertEqual(path, "/v3/dzsd/verifyIdentity")
                form = parse_qs(request.content.decode())
                code = form["code"][0]
                self.assertEqual(form, {"id": ["test-delivery"], "mode": ["phone"], "code": [code]})
                self.assertNotIn(code, attempts)
                attempts.append(code)
                if code == "0001":
                    return jm.httpx.Response(200, json={"result": "0", "errorDetail": "手机号后四位不匹配"})
                self.assertEqual(code, "0002")
                return jm.httpx.Response(200, json={"result": "1"}, headers={
                    "Set-Cookie": "fixture_session=verified; Path=/; Secure; HttpOnly",
                })
            self.assertEqual(request.method, "GET")
            verified = "fixture_session=verified" in request.headers.get("cookie", "")
            if path == self.gdems_delivery_path:
                return jm.httpx.Response(200, text=verified_page if verified else self.gdems_identity_page,
                                         headers={"Content-Type": "text/html; charset=utf-8"})
            self.assertTrue(verified)
            self.assertIn(path, downloads)
            return jm.httpx.Response(200, content=downloads[path], headers={"Content-Type": "application/pdf"})

        case_folder = self.root / "bound-case"
        case_folder.mkdir()

        def store_case_file(case_id, category, filename, content, **kwargs):
            self.assertEqual((case_id, category), (1, "court_document"))
            path = case_folder / filename
            path.write_bytes(content)
            with self.get_db() as conn:
                cursor = conn.execute(
                    """INSERT INTO case_manager_files(case_id,category,sha256,relative_path,absolute_path)
                       VALUES (?,?,?,?,?)""",
                    (case_id, category, hashlib.sha256(content).hexdigest(), filename, str(path)),
                )
                conn.commit()
            return {"id": cursor.lastrowid, "relative_path": filename, "absolute_path": str(path)}

        result = self._call_gdems_route(document_id, "download", portal, body={"case_id": 1}, callbacks={
            "get_folder_binding": lambda case_id, required=False: {"available": case_folder_available},
            "store_case_file": store_case_file,
            "add_audit_log": lambda *args, **kwargs: None,
        })
        self.assertEqual(attempts, ["0001", "0002"])
        self.assertEqual(result["progress"]["completed_files"], 2)
        with self.get_db() as conn:
            rows = conn.execute(
                """SELECT d.original_filename,d.status,d.staging_path,d.last_error,f.absolute_path
                   FROM case_manager_message_documents d LEFT JOIN case_manager_files f ON f.id=d.file_id
                   WHERE d.message_id=8 ORDER BY d.id"""
            ).fetchall()
        self.assertEqual([row["original_filename"] for row in rows], ["送达通知书.pdf", "裁定书.pdf"])
        if case_folder_available:
            self.assertEqual([row["status"] for row in rows], ["archived", "archived"])
            self.assertTrue(all(Path(row["absolute_path"]).parent == case_folder for row in rows))
            self.assertEqual([Path(row["absolute_path"]).read_bytes() for row in rows], list(downloads.values()))
        else:
            self.assertEqual([row["status"] for row in rows], ["waiting_confirmation", "waiting_confirmation"])
            self.assertTrue(all("尚未绑定可用的本地文件夹" in row["last_error"] for row in rows))
            self.assertEqual([Path(row["staging_path"]).read_bytes() for row in rows], list(downloads.values()))

    def test_gdems_empty_recipient_list_never_attempts_phone_verification(self):
        document_id = self._seed_gdems_delivery([])
        requests = []

        def portal(request):
            requests.append((request.method, request.url.path))
            return jm.httpx.Response(200, text=self.gdems_identity_page)

        result = self._call_gdems_route(document_id, "download", portal, body={})
        self.assertEqual(requests, [("GET", self.gdems_delivery_path)])
        self.assertIn("填写预置收件手机号", result["document"]["last_error"])

    def test_gdems_download_stops_after_rate_limit_or_unknown_verification_failure(self):
        document_id = self._seed_gdems_delivery(["13800000001", "13800000002"])
        for status, error, hint in (
            (429, "", "稍后重试"),
            (200, "核验失败，操作频繁", "稍后重试"),
            (200, "该送达链接已失效", "打开原链接"),
        ):
            with self.subTest(status=status, error=error):
                attempts = []

                def portal(request):
                    if request.method == "GET":
                        self.assertEqual(request.url.path, self.gdems_delivery_path)
                        return jm.httpx.Response(200, text=self.gdems_identity_page)
                    self.assertEqual(request.url.path, "/v3/dzsd/verifyIdentity")
                    attempts.extend(parse_qs(request.content.decode())["code"])
                    return jm.httpx.Response(status, json={"result": "0", "errorDetail": error})

                result = self._call_gdems_route(document_id, "download", portal, body={})
                self.assertEqual(attempts, ["0001"])
                self.assertEqual(result["document"]["status"], "needs_login")
                self.assertIn(hint, result["document"]["last_error"])

    def test_gdems_verification_start_only_fetches_captcha_for_legacy_page(self):
        document_id = self._seed_gdems_delivery([])
        captcha_path = "/servlet/validateCodeServlet"
        for mode, page in (
            ("phone_suffix", self.gdems_identity_page),
            ("legacy", "<html><script>$.post('/v3/dzsd/getCode')</script>短信验证码</html>"),
        ):
            with self.subTest(mode=mode):
                paths = []

                def portal(request):
                    self.assertEqual(request.method, "GET")
                    paths.append(request.url.path)
                    if request.url.path == self.gdems_delivery_path:
                        return jm.httpx.Response(200, text=page)
                    self.assertEqual(request.url.path, captcha_path)
                    return jm.httpx.Response(200, content=b"fixture-captcha", headers={"Content-Type": "image/png"})

                result = self._call_gdems_route(document_id, "verification/start", portal)
                if mode == "phone_suffix":
                    self.assertEqual(paths, [self.gdems_delivery_path])
                    self.assertEqual(result["mode"], "phone_suffix")
                    self.assertFalse(result.get("captcha"))
                else:
                    self.assertEqual(paths, [self.gdems_delivery_path, captcha_path])
                    self.assertEqual(result["captcha"], "data:image/png;base64,Zml4dHVyZS1jYXB0Y2hh")

    def _check_live_court_download_progress(self, known_size, receipt_success=True):
        url = "https://zxfw.court.gov.cn/zxfw/#/pagesAjkj/app/wssd/index?qdbh=test&sdbh=delivery"
        document_id = self._seed_gzac_delivery_message("测试送达", url)
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_message_documents SET source_kind='url' WHERE id=?", (document_id,))
            conn.execute("UPDATE case_manager_message_settings SET recipient_phones_json=? WHERE id=1", (json.dumps(['13800001234']),))
            conn.commit()
        app = self._route_app()
        original_client = jm.httpx.AsyncClient

        class JsonRequest:
            async def json(self):
                return {}

        async def exercise():
            started, release = asyncio.Event(), asyncio.Event()
            verifications = []
            receipts = []

            class SlowDocument(jm.httpx.AsyncByteStream):
                async def __aiter__(self):
                    yield b"%PDF-1.7\n"
                    started.set()
                    await release.wait()
                    yield b"fixture"

            def respond(request):
                if request.url.path.endswith('getSfhyKg'):
                    return jm.httpx.Response(200, json={'code': 200, 'data': True}, request=request)
                if request.url.path.endswith('checkSdryxx'):
                    verifications.append(json.loads(request.content))
                    return jm.httpx.Response(200, json={'code': 200}, request=request)
                if request.url.path.endswith('updateSdxxBySdzt'):
                    receipts.append(json.loads(request.content))
                    return jm.httpx.Response(200, json={'code': 200 if receipt_success else 500}, request=request)
                if request.method == "POST":
                    return jm.httpx.Response(200, json={"code":200,"data":[
                        {"c_wsbh":"first", "c_wsmc":"材料一", "c_wjgs":"pdf", "wjlj":"https://court.example/first.pdf"},
                        {"c_wsbh":"second", "c_wsmc":"材料二", "c_wjgs":"pdf", "wjlj":"https://court.example/second.pdf"},
                    ]}, request=request)
                if "second.pdf" in str(request.url):
                    return jm.httpx.Response(503, request=request)
                headers = {"content-length":"16"} if known_size else {}
                return jm.httpx.Response(200, stream=SlowDocument(), headers=headers, request=request)

            transport = jm.httpx.MockTransport(respond)
            with patch.object(jm, "JUDICIAL_STAGING_DIR", self.root / "staging"), \
                 patch.object(jm, "_validate_public_url", lambda value: None), \
                 patch.object(jm, "_document_case_numbers", return_value=[]), \
                 patch.object(jm.httpx, "AsyncClient", side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)):
                register_judicial_message_routes(app, self.get_db, {})
                progress_route = app.routes[("GET", "/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download-progress")]
                download_route = app.routes[("POST", "/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download")]
                self.assertEqual((await progress_route(8, document_id))["status"], "idle")
                with self.assertRaises(jm.HTTPException) as missing:
                    await progress_route(9, document_id)
                self.assertEqual(missing.exception.status_code, 404)
                task = asyncio.create_task(download_route(8, document_id, JsonRequest()))
                try:
                    await asyncio.wait_for(started.wait(), 2)
                    progress = await progress_route(8, document_id)
                    self.assertEqual(progress["status"], "running")
                    self.assertEqual(progress["filename"], "材料一.pdf")
                    self.assertEqual(progress["received_bytes"], 9)
                    self.assertEqual(progress["total_bytes"], 16 if known_size else 0)
                    self.assertEqual(progress["total_files"], 2)
                    self.assertEqual(progress["completed_files"], 0)
                    with self.assertRaises(jm.HTTPException) as duplicate:
                        await download_route(8, document_id, JsonRequest())
                    self.assertEqual(duplicate.exception.status_code, 409)
                finally:
                    release.set()
                result = await asyncio.wait_for(task, 2)
                self.assertEqual(result['document']['court_receipt_status'], 'confirmed' if receipt_success else 'unconfirmed')
                self.assertEqual(receipts[0], {'qdbh': 'test', 'sdbh': 'delivery', 'sdsin': '', 'mm': ''})
                final = await progress_route(8, document_id)
                self.assertEqual(final, result["progress"])
                self.assertEqual(final["status"], "partial")
                self.assertEqual(final["completed_files"], 1)
                self.assertEqual(final["failed_files"], 1)
                self.assertIn("材料二.pdf", final["error"])
                self.assertEqual(progress["completed_files"], 0)  # returned snapshots are independent
                self.assertEqual(verifications[0]['jyz'], '1234')
                self.assertEqual(verifications[0]['jylx'], 'sjhm')
                await download_route(8, document_id, JsonRequest())
                self.assertEqual(len(verifications), 1)
                self.assertEqual(len(receipts), 1 if receipt_success else 2)

        asyncio.run(exercise())

    def test_live_court_download_progress_known_size_and_partial_failure(self):
        self._check_live_court_download_progress(True)

    def test_live_court_download_progress_unknown_size_and_partial_failure(self):
        self._check_live_court_download_progress(False)

    def test_court_receipt_failure_does_not_prevent_download_and_can_retry(self):
        self._check_live_court_download_progress(True, receipt_success=False)

    def test_large_document_download_and_import_above_old_limit(self):
        document_id = self._seed_gzac_delivery_message("测试送达", "https://court.example/bundle.pdf")
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_message_documents SET source_kind='url' WHERE id=?", (document_id,))
            conn.commit()
        content = b"%PDF-1.7\n" + b"0" * (51 * 1024 * 1024)
        original_client = jm.httpx.AsyncClient
        transport = jm.httpx.MockTransport(lambda request: jm.httpx.Response(
            200, content=content, headers={"content-type": "application/pdf"}, request=request,
        ))

        class JsonRequest:
            async def json(self):
                return {}

        class Upload:
            filename = "大文件.pdf"
            content_type = "application/pdf"

            async def read(self, size):
                return content[:size]

        app = self._route_app()
        with patch.object(jm, "JUDICIAL_STAGING_DIR", self.root / "staging"), \
             patch.object(jm, "_validate_public_url", lambda value: None), \
             patch.object(jm, "_document_case_numbers", return_value=[]), \
             patch.object(jm.httpx, "AsyncClient", side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)):
            register_judicial_message_routes(app, self.get_db, {})
            for route, args in (
                ("download", (JsonRequest(),)),
                ("import", (Upload(),)),
            ):
                with self.subTest(route=route):
                    result = asyncio.run(app.routes[("POST", f"/api/case-manager/judicial-messages/{{message_id}}/documents/{{document_id}}/{route}")](8, document_id, *args))
                    document = result["document"]
                    self.assertEqual(document["status"], "waiting_confirmation")
                    self.assertEqual(Path(document["staging_path"]).stat().st_size, len(content))
                    self.assertEqual(document["sha256"], hashlib.sha256(content).hexdigest())
                    if route == "download":
                        self.assertEqual(result["progress"]["status"], "completed")
                        self.assertEqual(result["progress"]["completed_files"], 1)

    def test_document_download_still_bounds_declared_and_streamed_size(self):
        document_id = self._seed_gzac_delivery_message("测试送达", "https://court.example/bundle.pdf")
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_message_documents SET source_kind='url' WHERE id=?", (document_id,))
            conn.commit()

        class JsonRequest:
            async def json(self):
                return {}

        original_client = jm.httpx.AsyncClient
        for headers, content, limit in (
            ({"content-length": str(jm.MAX_DOCUMENT_BYTES + 1)}, b"%PDF-1.7", jm.MAX_DOCUMENT_BYTES),
            ({}, b"%PDF-1.7\n" + b"0" * 1024, 1024),
        ):
            with self.subTest(headers=headers):
                def respond(request):
                    response = jm.httpx.Response(200, content=content, headers=headers, request=request)
                    if not headers:
                        del response.headers["content-length"]
                    return response
                transport = jm.httpx.MockTransport(respond)
                app = self._route_app()
                with patch.object(jm, "JUDICIAL_STAGING_DIR", self.root / "staging"), \
                     patch.object(jm, "_validate_public_url", lambda value: None), \
                     patch.object(jm, "MAX_DOCUMENT_BYTES", limit), \
                     patch.object(jm.httpx, "AsyncClient", side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)):
                    register_judicial_message_routes(app, self.get_db, {})
                    with self.assertRaises(jm.HTTPException) as raised:
                        asyncio.run(app.routes[("POST", "/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download")](8, document_id, JsonRequest()))
                self.assertEqual(raised.exception.status_code, 413)
                self.assertEqual(raised.exception.detail, "文书超过 500MB 限制")
                row = self.get_db().execute("SELECT status,last_error,staging_path FROM case_manager_message_documents WHERE id=?", (document_id,)).fetchone()
                self.assertEqual(row["status"], "failed")
                self.assertEqual(row["last_error"], "文书超过 500MB 限制")
                self.assertFalse(row["staging_path"])

    def test_gzac_delivery_stages_files_when_case_folder_not_bound(self):
        class FakeResponse:
            def __init__(self, payload=None, content=b"", headers=None):
                self.status_code = 200
                self._payload = payload
                self.content = content
                self.headers = headers or {}

            def json(self):
                return self._payload

            async def aiter_bytes(self):
                yield self.content

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def post(self, url, **kwargs):
                if "getSecretaryInfo" in url:
                    return FakeResponse(payload={"data": {"deliveryCid": "delivery-1"}})
                materials = json.dumps(
                    [
                        {"storageCode": "file-1", "name": "送达回证.pdf"},
                        {"storageCode": "file-2", "name": "仲裁通知书.pdf"},
                    ]
                )
                return FakeResponse(payload={"data": {"resultFile": {"materialContent": materials}}})

            async def get(self, url):
                return FakeResponse(payload={"data": True})

            def stream(self, method, url):
                if "downloadDeliveryAttrBefore" in url:
                    return FakeResponse(payload={"data": True})
                return FakeResponse(content=b"%PDF-1.7\nfake-gzac", headers={"content-type": "application/pdf"})

        class JsonRequest:
            async def json(self):
                return {}

        body = (
            "【广州仲裁委员会】案号：（2024）穗仲案字第36589号，"
            "请访问 https://new.gzac.org/search/?s=delivery-id&src=sms&mc=reference-id ，"
            "联系方式查询码：3f84d6。"
        )
        url = "https://new.gzac.org/search/?s=delivery-id&src=sms&mc=reference-id"
        document_id = self._seed_gzac_delivery_message(body, url)
        staging_dir = self.root / "staging"
        binding_calls = []

        def offline_binding(case_id, required=False):
            binding_calls.append(case_id)
            return {"case_id": case_id, "bound": True, "available": False}

        app = self._route_app()
        with patch.object(jm, "JUDICIAL_STAGING_DIR", staging_dir), \
             patch.object(jm, "_validate_public_url", lambda value: None), \
             patch.object(jm.httpx, "AsyncClient", return_value=FakeClient()):
            register_judicial_message_routes(
                app,
                self.get_db,
                {"get_folder_binding": offline_binding},
            )
            result = asyncio.run(
                app.routes[
                    ("POST", "/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download")
                ](8, document_id, JsonRequest())
            )
        self.assertEqual(binding_calls, [1, 1])
        parent = result["document"]
        self.assertEqual(parent["status"], "waiting_confirmation")
        self.assertIn("尚未绑定可用的本地文件夹", parent["last_error"] or "")
        self.assertTrue(parent["staging_path"])
        self.assertTrue(Path(parent["staging_path"]).is_file())
        rows = self.get_db().execute(
            "SELECT id,source_kind,source_path,original_filename,status,last_error,staging_path FROM case_manager_message_documents WHERE message_id=8 ORDER BY id"
        ).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["original_filename"], "仲裁通知书.pdf")
        self.assertEqual(rows[1]["status"], "waiting_confirmation")
        self.assertIn("尚未绑定可用的本地文件夹", rows[1]["last_error"] or "")
        self.assertTrue(rows[1]["staging_path"] and Path(rows[1]["staging_path"]).is_file())

        child = dict(rows[1])
        self.assertEqual(child["source_kind"], "gzac_delivery_item")
        self.assertEqual(jm._gzac_delivery_item_key(child), "file-2")
        (self.root / "retry").mkdir()
        with patch.object(jm, "JUDICIAL_STAGING_DIR", self.root / "retry"), \
             patch.object(jm, "_validate_public_url", lambda value: None), \
             patch.object(jm.httpx, "AsyncClient", return_value=FakeClient()):
            retry = asyncio.run(
                app.routes[
                    ("POST", "/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download")
                ](8, child["id"], JsonRequest())
            )
        self.assertEqual(retry["progress"]["total_files"], 1)
        self.assertEqual(retry["document"]["id"], child["id"])
        self.assertEqual(retry["document"]["original_filename"], "仲裁通知书.pdf")
        self.assertEqual(Path(retry["document"]["staging_path"]).parent, self.root / "retry")
        self.assertEqual(self.get_db().execute(
            "SELECT COUNT(*) FROM case_manager_message_documents WHERE message_id=8"
        ).fetchone()[0], 2)

    def test_gzac_delivery_archives_when_case_folder_available(self):
        class FakeResponse:
            def __init__(self, payload=None, content=b"", headers=None):
                self.status_code = 200
                self._payload = payload
                self.content = content
                self.headers = headers or {}

            def json(self):
                return self._payload

            async def aiter_bytes(self):
                yield self.content

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def post(self, url, **kwargs):
                if "getSecretaryInfo" in url:
                    return FakeResponse(payload={"data": {"deliveryCid": "delivery-1"}})
                materials = json.dumps([{"storageCode": "file-1", "name": "送达回证.pdf"}])
                return FakeResponse(payload={"data": {"resultFile": {"materialContent": materials}}})

            async def get(self, url):
                return FakeResponse(payload={"data": True})

            def stream(self, method, url):
                if "downloadDeliveryAttrBefore" in url:
                    return FakeResponse(payload={"data": True})
                return FakeResponse(content=b"%PDF-1.7\nfake-gzac", headers={"content-type": "application/pdf"})

        class JsonRequest:
            async def json(self):
                return {}

        body = (
            "【广州仲裁委员会】案号：（2024）穗仲案字第36589号，"
            "请访问 https://new.gzac.org/search/?s=delivery-id&src=sms&mc=reference-id ，"
            "联系方式查询码：3f84d6。"
        )
        url = "https://new.gzac.org/search/?s=delivery-id&src=sms&mc=reference-id"
        document_id = self._seed_gzac_delivery_message(body, url)
        staging_dir = self.root / "staging"
        case_dir = self.root / "bound-case"
        case_dir.mkdir()

        def online_binding(case_id, required=False):
            return {"case_id": case_id, "bound": True, "available": True, "real_path": str(case_dir)}

        def store_case_file(case_id, category, filename, content, **kwargs):
            absolute = str(case_dir / "#Stella电子送达归档" / filename)
            with self.get_db() as conn:
                cursor = conn.execute(
                    "INSERT INTO case_manager_files(case_id,category,relative_path,absolute_path) VALUES (?,?,?,?)",
                    (case_id, category, filename, absolute),
                )
                conn.commit()
                file_id = int(cursor.lastrowid)
            return {"id": file_id, "relative_path": filename, "absolute_path": absolute}

        app = self._route_app()
        with patch.object(jm, "JUDICIAL_STAGING_DIR", staging_dir), \
             patch.object(jm, "_validate_public_url", lambda value: None), \
             patch.object(jm.httpx, "AsyncClient", return_value=FakeClient()):
            register_judicial_message_routes(
                app,
                self.get_db,
                {
                    "get_folder_binding": online_binding,
                    "store_case_file": store_case_file,
                    "add_audit_log": lambda *args, **kwargs: None,
                },
            )
            result = asyncio.run(
                app.routes[
                    ("POST", "/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download")
                ](8, document_id, JsonRequest())
            )
        parent = result["document"]
        self.assertEqual(parent["status"], "archived")
        self.assertEqual(parent["case_id"], 1)
        self.assertEqual(int(parent["file_id"] or 0) > 0, True)
        self.assertNotIn("尚未绑定", parent["last_error"] or "")

    def test_gzac_sms_creates_a_single_official_delivery_task(self):
        class RouteApp:
            def __init__(self):
                self.routes = {}

            def _decorator(self, method, path):
                def register(fn):
                    self.routes[(method, path)] = fn
                    return fn
                return register

            def get(self, path): return self._decorator("GET", path)
            def post(self, path): return self._decorator("POST", path)
            def put(self, path): return self._decorator("PUT", path)
            def on_event(self, event): return self._decorator(event, event)

        body = (
            "【广州仲裁委员会】案号：（2024）穗仲案字第36589号，"
            "请访问 https://new.gzac.org/search/?s=delivery-id&src=sms&mc=reference-id ，"
            "联系方式查询码：3f84d6。"
        )
        with self.get_db() as conn:
            conn.execute("CREATE TABLE case_manager_files(id INTEGER PRIMARY KEY,relative_path TEXT,absolute_path TEXT)")
            conn.execute(
                """INSERT INTO case_manager_judicial_messages
                   (id,fingerprint,received_at,raw_body,workflow_status,created_at,updated_at)
                   VALUES (8,'gzac-fingerprint','2026-09-04 16:10:00',?,'pending','2026-09-04','2026-09-04')""",
                (body,),
            )
            conn.commit()
        app = RouteApp()
        register_judicial_message_routes(app, self.get_db, {})
        result = app.routes[("GET", "/api/case-manager/judicial-messages/{message_id}")](8)
        self.assertEqual(len(result["documents"]), 1)
        document = result["documents"][0]
        self.assertEqual(document["source_kind"], "gzac_delivery")
        self.assertEqual(document["original_filename"], "广州仲裁委电子送达")
        self.assertNotIn("3f84d6", document["source_url"])

    def test_bulk_delete_clears_message_but_preserves_linked_case_record(self):
        class RouteApp:
            def __init__(self):
                self.routes = {}

            def _decorator(self, method, path):
                def register(fn):
                    self.routes[(method, path)] = fn
                    return fn
                return register

            def get(self, path): return self._decorator("GET", path)
            def post(self, path): return self._decorator("POST", path)
            def put(self, path): return self._decorator("PUT", path)
            def on_event(self, event): return self._decorator(event, event)

        class JsonRequest:
            async def json(self):
                return {"message_ids": [4]}

        with self.get_db() as conn:
            conn.execute(
                """INSERT INTO case_manager_judicial_messages
                   (id,fingerprint,received_at,raw_body,workflow_status,is_new,created_at,updated_at)
                   VALUES (4,'delete-fingerprint','2026-07-24 09:00:00','敏感短信正文','confirmed',1,'2026-07-24','2026-07-24')"""
            )
            conn.execute(
                """INSERT INTO case_manager_message_links
                   (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                   VALUES (4,1,'todo',7,'manual','2026-07-24','2026-07-24')"""
            )
            conn.commit()
        app = RouteApp()
        register_judicial_message_routes(app, self.get_db, {})
        result = asyncio.run(app.routes[("POST", "/api/case-manager/judicial-messages/delete-bulk")](JsonRequest()))
        self.assertEqual(result["deleted_count"], 1)
        self.assertEqual(result["linked_count"], 1)
        with self.get_db() as conn:
            message = conn.execute("SELECT raw_body,is_deleted,is_new FROM case_manager_judicial_messages WHERE id=4").fetchone()
            link = conn.execute("SELECT 1 FROM case_manager_message_links WHERE message_id=4").fetchone()
            disposition = conn.execute("SELECT disposition FROM case_manager_message_fingerprints WHERE fingerprint='delete-fingerprint'").fetchone()[0]
        self.assertEqual(message["raw_body"], "")
        self.assertEqual(message["is_deleted"], 1)
        self.assertEqual(message["is_new"], 0)
        self.assertIsNotNone(link)
        self.assertEqual(disposition, "deleted")

    def _sms_health(self, messages_db):
        app = self._route_app()
        with patch.object(jm, "MESSAGE_DB", messages_db), \
             patch.object(jm, "JUDICIAL_STAGING_DIR", self.root / "staging"), \
             patch.object(jm, "effective_purpose_model", return_value=jm.DEFAULT_AI_MODEL), \
             patch.object(jm, "model_available", return_value=False):
            register_judicial_message_routes(app, self.get_db, {})
            return app.routes[("GET", "/api/case-manager/judicial-messages/status")]()

    def test_sms_health_distinguishes_missing_denied_and_unavailable(self):
        source = self.root / "chat.db"
        missing = self._sms_health(source)
        self.assertEqual(missing["source_status"], "missing")
        self.assertFalse(missing["database_exists"])
        self.assertFalse(source.exists())

        def denied_stat():
            raise PermissionError("operation not permitted")

        denied = self._sms_health(SimpleNamespace(stat=denied_stat))
        self.assertEqual(denied["source_status"], "permission")
        self.assertFalse(denied["permission_granted"])

        source.write_bytes(b"not a SQLite database")
        damaged = self._sms_health(source)
        self.assertEqual(damaged["source_status"], "unavailable")
        self.assertTrue(damaged["database_exists"])
        self.assertFalse(damaged["permission_granted"])

        connect = sqlite3.connect

        def cannot_open(path, *args, **kwargs):
            if kwargs.get("uri"):
                raise sqlite3.OperationalError("unable to open database file")
            return connect(path, *args, **kwargs)

        with patch.object(jm.sqlite3, "connect", side_effect=cannot_open):
            self.assertEqual(self._sms_health(source)["source_status"], "unavailable")
            with patch.object(Path, "open", side_effect=PermissionError("access denied")):
                denied = self._sms_health(source)
                self.assertEqual(denied["source_status"], "permission")
                self.assertFalse(denied["permission_granted"])

    def test_sms_health_checks_empty_and_active_wal_without_scanning(self):
        import os
        from contextlib import closing

        source = self.root / "chat.db"
        with closing(sqlite3.connect(source)) as conn:
            conn.execute("CREATE TABLE message(date INTEGER, is_from_me INTEGER, text TEXT)")
            conn.execute("PRAGMA journal_mode=WAL")
            old = (dt.datetime.now() - dt.timedelta(days=3)).timestamp()
            os.utime(source, (old, old))
            empty = self._sms_health(source)
            self.assertEqual(empty["source_status"], "empty")
            self.assertTrue(empty["permission_granted"])
            self.assertTrue(empty["source_stale"])

            conn.execute("INSERT INTO message VALUES(1,0,'示例法院开庭通知')")
            conn.commit()
            ready = self._sms_health(source)
        self.assertEqual(ready["source_status"], "ready")
        self.assertTrue(ready["permission_granted"])
        self.assertFalse(ready["source_stale"])
        self.assertFalse(ready["permission_error"])
        with self.get_db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM case_manager_message_scan_runs").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM case_manager_judicial_messages").fetchone()[0], 0)

    def test_read_only_messages_fixture_and_backfill(self):
        messages_db = self.root / "chat.db"
        conn = sqlite3.connect(messages_db)
        conn.executescript(
            """
            CREATE TABLE handle(ROWID INTEGER PRIMARY KEY,id TEXT);
            CREATE TABLE message(
                ROWID INTEGER PRIMARY KEY,guid TEXT,text TEXT,attributedBody BLOB,
                handle_id INTEGER,service TEXT,date INTEGER,is_from_me INTEGER
            );
            """
        )
        conn.execute("INSERT INTO handle(ROWID,id) VALUES (1,'12368')")
        apple_epoch = dt.datetime(2001, 1, 1)
        recent_seconds = int((dt.datetime.now() - apple_epoch).total_seconds() * 1_000_000_000)
        old_seconds = int((dt.datetime.now() - dt.timedelta(days=120) - apple_epoch).total_seconds() * 1_000_000_000)
        conn.execute("INSERT INTO message VALUES (1,'old','旧短信',NULL,1,'SMS',?,0)", (old_seconds,))
        conn.execute("INSERT INTO message VALUES (2,'new','法院开庭通知',NULL,1,'SMS',?,0)", (recent_seconds,))
        conn.execute("INSERT INTO message VALUES (3,'mine','我发送的内容',NULL,1,'SMS',?,1)", (recent_seconds,))
        conn.commit(); conn.close()

        rows, highwater = _message_rows(messages_db, 0, True, 90)
        self.assertEqual([row["source_guid"] for row in rows], ["new"])
        self.assertEqual(rows[0]["sender"], "12368")
        self.assertEqual(highwater, 2)

        conn = sqlite3.connect(messages_db)
        conn.execute("INSERT INTO message VALUES (4,'incremental','法院新增开庭通知',NULL,1,'SMS',?,0)", (recent_seconds,))
        conn.execute("INSERT INTO message VALUES (5,'old-late-row','很久以前的法院通知',NULL,1,'SMS',?,0)", (old_seconds,))
        conn.commit(); conn.close()

        incremental, next_highwater = _message_rows(messages_db, highwater, False, 90)
        self.assertEqual([row["source_guid"] for row in incremental], ["incremental"])
        self.assertEqual(next_highwater, 5)
        repeated, final_highwater = _message_rows(messages_db, next_highwater, False, 90)
        self.assertEqual(repeated, [])
        self.assertEqual(final_highwater, 5)
        replayed, replay_highwater = _message_rows(messages_db, next_highwater, False, 90, (2,))
        self.assertEqual([row["source_guid"] for row in replayed], ["new"])
        self.assertEqual(replay_highwater, next_highwater)

    def test_scan_reconsiders_previously_ignored_creditors_meeting(self):
        body = (
            "【通知服务商】某公司等18家关联企业第二次债权人会议，"
            "定于2026年10月12日14:00以网络方式召开，请获取验证码方式登录系统投票表决。\n"
            "某公司等18家关联企业管理人"
        )
        sender, guid = "1068449029613", "creditors-meeting-guid"
        received_at = dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")
        apple_seconds = int((dt.datetime.now().astimezone() - dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc)).total_seconds() * 1_000_000_000)
        received_at = jm._apple_date(apple_seconds)
        messages_db = self.root / "chat.db"
        with sqlite3.connect(messages_db) as conn:
            conn.executescript(
                "CREATE TABLE handle(ROWID INTEGER PRIMARY KEY,id TEXT);"
                "CREATE TABLE message(ROWID INTEGER PRIMARY KEY,guid TEXT,text TEXT,attributedBody BLOB,handle_id INTEGER,service TEXT,date INTEGER,is_from_me INTEGER);"
            )
            conn.execute("INSERT INTO handle VALUES (1,?)", (sender,))
            conn.execute("INSERT INTO message VALUES (1,?,?,NULL,1,'SMS',?,0)", (guid, body, apple_seconds))
        with self.get_db() as conn:
            conn.execute("ALTER TABLE case_manager_cases ADD COLUMN case_type TEXT DEFAULT ''")
            conn.execute("ALTER TABLE case_manager_cases ADD COLUMN current_stage TEXT DEFAULT ''")
            conn.execute("CREATE TABLE case_manager_case_numbers(id INTEGER PRIMARY KEY,case_id INTEGER,case_no TEXT,court TEXT)")
            conn.execute("CREATE TABLE case_manager_parties(id INTEGER PRIMARY KEY,case_id INTEGER,name TEXT)")
            conn.execute("CREATE TABLE case_manager_files(id INTEGER PRIMARY KEY,relative_path TEXT,absolute_path TEXT)")
            secret = conn.execute("SELECT hmac_secret FROM case_manager_message_settings WHERE id=1").fetchone()[0]
            digest = hmac.new(secret.encode(), "|".join((guid, sender, received_at, body)).encode(), hashlib.sha256).hexdigest()
            conn.execute(
                "INSERT INTO case_manager_message_fingerprints(fingerprint,source_guid,source_rowid,received_at,disposition,created_at) VALUES (?,?,?,?,?,?)",
                (digest, guid, 1, received_at, "irrelevant-v3", received_at),
            )
            conn.execute("UPDATE case_manager_message_settings SET last_source_rowid=1,initial_scan_completed=1,ai_enabled=0 WHERE id=1")
        app = self._route_app()
        register_judicial_message_routes(app, self.get_db, {})
        with patch.object(jm, "MESSAGE_DB", messages_db):
            result = asyncio.run(app.routes[("POST", "/api/case-manager/judicial-messages/scan")]())
        self.assertEqual(result["candidates"], 1)
        with self.get_db() as conn:
            saved = conn.execute("SELECT category,raw_body FROM case_manager_judicial_messages").fetchone()
            legacy = conn.execute("SELECT disposition FROM case_manager_message_fingerprints WHERE fingerprint=?", (digest,)).fetchone()
        self.assertEqual(saved["category"], "其他重要通知")
        self.assertEqual(saved["raw_body"], body)
        self.assertIsNone(legacy)
        with patch.object(jm, "MESSAGE_DB", messages_db):
            repeated = asyncio.run(app.routes[("POST", "/api/case-manager/judicial-messages/scan")]())
        self.assertEqual(repeated["candidates"], 0)
        with self.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM case_manager_judicial_messages").fetchone()[0], 1)


class JudicialAutomationWorkflowTests(unittest.TestCase):
    sms_path = "/api/case-manager/judicial-messages"
    archive_scope_path = "/api/case-manager/judicial-automation/delivery-archive-scope"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        staging = patch.object(jm, "JUDICIAL_STAGING_DIR", self.root / "staging")
        staging.start()
        self.addCleanup(staging.stop)
        self.client, self.db = case_manager_client(self.root / "case-manager.db")
        self.addCleanup(self.client.close)
        register_judicial_automation_routes(self.client.app, self.db)
        self.archive_since = dt.datetime.fromisoformat(self.client.get(self.archive_scope_path).json()["since"])
        with self.db() as conn:
            conn.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES (1,'示例案件','old','old')")
            conn.execute("UPDATE case_manager_message_settings SET ai_enabled=0")
        self.case_dir = self.root / "示例案件文件"
        self.case_dir.mkdir()
        bind_case_folder(self.db, 1, str(self.case_dir), self.case_dir, self.case_dir.stat())

    def test_sms_setup_opens_only_the_requested_mac_destination(self):
        from fastapi.testclient import TestClient

        local = TestClient(self.client.app, base_url="http://localhost", client=("127.0.0.1", 12345))
        self.addCleanup(local.close)
        target = self.root / "Stella helper"
        target.touch()
        with patch.object(jm, "sys", SimpleNamespace(platform="darwin")), \
                patch.dict(jm.os.environ, LEGAL_KB_FDA_TARGET=str(target)), \
                patch.object(jm.platform, "mac_ver", return_value=("15.2", (), "")), \
                patch.object(jm.subprocess, "run") as run:
            for action, args in [
                ("permissions", ["x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_AllFiles"]),
                ("reveal", ["-R", str(target)]),
                ("messages", ["/System/Applications/Messages.app"]),
            ]:
                with self.subTest(action=action):
                    response = local.post(f"{self.sms_path}/setup/{action}", headers={"Origin": "http://localhost"},
                                          json={"path": "/ignored", "url": "https://ignored.example"})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(run.call_args.args[0], ["/usr/bin/open", *args])
            self.assertEqual(run.call_count, 3)
            with patch.object(jm.platform, "mac_ver", return_value=("12.6", (), "")):
                self.assertEqual(local.post(f"{self.sms_path}/setup/permissions").status_code, 200)
                self.assertEqual(run.call_args.args[0][-1], "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles")
            run.side_effect = jm.subprocess.TimeoutExpired("open", 5)
            failed = local.post(f"{self.sms_path}/setup/permissions")
            self.assertEqual(failed.status_code, 500)
            self.assertIn("隐私与安全性", failed.json()["detail"])

    def test_iphone_switches_cover_independent_history_without_disclosing_messages(self):
        from fastapi.testclient import TestClient
        from backend.phone_sync_routes import allowed_request

        path = self.sms_path + "/setup/iphone-switches"
        local = TestClient(self.client.app, base_url="http://localhost", client=("127.0.0.1", 12345))
        self.addCleanup(local.close)
        headers = {"X-Stella-Desktop": "1"}
        self.assertFalse(allowed_request("GET", path))
        self.assertEqual(self.client.get(path, headers=headers).status_code, 403)
        self.assertEqual(local.get(path).status_code, 403)
        for key, value in (("Origin", "http://localhost:9876"), ("X-Forwarded-For", "192.168.1.1")):
            self.assertEqual(local.get(path, headers={**headers, key:value}).status_code, 403)

        def check(total, matched, positions):
            response = local.get(path, headers=headers)
            self.assertIn("no-store", response.headers["cache-control"])
            self.assertEqual(response.json(), dict(total=total, matched=matched, positions=positions))

        check(0, 0, [])
        def record(body):
            return self.insert_sms(body, "2026-11-26 09:00", "示例案号")
        for i, assignment in enumerate(("is_deleted=1", "workflow_status='ignored'",
                "service='manual-iphone-shortcut'", "service='manual-iphone-shortcut-retry'",
                "service='manual-phone'")):
            identity = record(f"电子送达平台第{i}次通知")
            with self.db() as conn:
                conn.execute(f"UPDATE case_manager_judicial_messages SET {assignment} WHERE id=?", (identity,))
        check(0, 0, [])
        record("仲裁委员会开庭通知")
        record("仲裁院缴费通知")
        check(2, 2, [2])
        record("人民法院送达通知")
        check(3, 3, [1, 2])
        record("没有匹配词的旧通知")
        check(4, 3, [])
        # A greedy first term would need three switches. The newer
        # 200 rows have a two-switch cover, despite overlaps with 法.
        with self.db() as conn:
            conn.executemany("""INSERT INTO case_manager_judicial_messages
                (fingerprint,received_at,raw_body,service,created_at,updated_at)
                VALUES (?,'now',?,'SMS','now','now')""",
                [(str(i), ("法院仲裁", "法庭平台", "仲裁", "平台")[i%4]) for i in range(200)])
        check(200, 200, [2, 4])
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM case_manager_judicial_messages").fetchone()[0], 209)

    def test_setup_enable_only_changes_the_schedule_switch(self):
        from fastapi.testclient import TestClient

        path = self.sms_path + "/setup/enable"
        with self.db() as conn:
            conn.execute("""UPDATE case_manager_message_settings SET enabled=0,
                            poll_interval_seconds=600,recipient_phones_json='["13800000001"]'""")
            before = dict(conn.execute("SELECT * FROM case_manager_message_settings").fetchone())
        local = TestClient(self.client.app, base_url="http://localhost", client=("127.0.0.1", 12345))
        self.addCleanup(local.close)
        with patch.object(jm, "sys", SimpleNamespace(platform="darwin")):
            self.assertEqual(self.client.post(path).status_code, 403)
            self.assertEqual(local.post(path).status_code, 200)
        with self.db() as conn:
            after = dict(conn.execute("SELECT * FROM case_manager_message_settings").fetchone())
        self.assertEqual(after, {**before, "enabled": 1, "updated_at": after["updated_at"]})

    def test_sms_setup_rejects_remote_and_invalid_launches(self):
        from fastapi.testclient import TestClient

        local = TestClient(self.client.app, base_url="http://localhost", client=("127.0.0.1", 12345))
        self.addCleanup(local.close)
        path = f"{self.sms_path}/setup/"
        with patch.object(jm.subprocess, "run") as run:
            with patch.object(jm, "sys", SimpleNamespace(platform="darwin")):
                self.assertEqual(self.client.post(path + "permissions").status_code, 403)
                for headers in [{"Origin": "http://localhost:9999"}, {"X-Forwarded-For": "192.0.2.1"}]:
                    self.assertEqual(local.post(path + "messages", headers=headers).status_code, 403)
                self.assertEqual(local.post(path + "unknown").status_code, 400)
                with patch.object(jm, "full_disk_access_target", return_value=str(self.root / "missing")):
                    self.assertEqual(local.post(path + "reveal").status_code, 404)
            with patch.object(jm, "sys", SimpleNamespace(platform="win32")):
                self.assertEqual(local.post(path + "messages").status_code, 501)
            run.assert_not_called()

    def insert_sms(self, body, received_at, number):
        with self.db() as conn:
            return int(conn.execute(
                """INSERT INTO case_manager_judicial_messages
                   (source_rowid, fingerprint, received_at, raw_body, case_numbers_json, service,created_at,updated_at)
                   VALUES (1,?,?,?,?,'SMS','old','old')""",
                (hashlib.sha256((body + received_at).encode()).hexdigest(), received_at, body, json.dumps([number], ensure_ascii=False)),
            ).lastrowid)

    def prepare_preservation(self, *, unrelated=True):
        from docx import Document
        from fastapi.testclient import TestClient
        from io import BytesIO

        local = TestClient(self.client.app, base_url="http://localhost", client=("127.0.0.1", 12345))
        self.addCleanup(local.close)
        number = "（2026）虚0101民初7号"
        message_id = self.insert_sms(
            "请查收送达文书 https://example.test/a https://example.test/b" + (" https://example.test/unrelated" if unrelated else ""),
            "2026-12-01 12:00", number)
        path = f"{self.sms_path}/{message_id}"
        docs = local.get(path).json()["documents"]
        for doc, title, lines in [
            (docs[0], "查封财产清单", [
                "一、查封测试公司名下示例路1号房屋，查封期限自2026年1月1日至2028年12月31日。",
                "二、冻结测试公司名下示例银行账户，冻结期限至2027年1月17日。",
            ]),
            (docs[1], "查封裁定书", []),
        ]:
            original = Document()
            for line in ["示例市示例区人民法院", title, number, *lines]:
                original.add_paragraph(line)
            buffer = BytesIO()
            original.save(buffer)
            result = local.post(f"{path}/documents/{doc['id']}/import",
                                files={"file": (title + ".docx", buffer.getvalue())})
            self.assertEqual(result.status_code, 200, result.text)
        detail = local.get(path).json()
        payload = {"case_id": 1, "category": detail["category"], "destinations": detail["default_destinations"],
                   "preservation_records": detail["preservation_suggestion"]["records"],
                   "preservation_document_hashes": {str(d["id"]): d["sha256"] for d in detail["documents"]}}
        return local, path, payload

    def test_archive_only_returns_new_preservation_draft_for_review_without_writing_it(self):
        local, path, _ = self.prepare_preservation(unrelated=False)
        with patch("backend.case_automation._set_court_document_default_tag"), patch.object(
                jm.httpx, "AsyncClient", side_effect=AssertionError("不应下载额外文件")):
            result = local.post(path + "/confirm", json={
                "case_id": 1, "category": "材料或电子送达", "destinations": ["ledger"],
            })
        self.assertEqual(result.status_code, 200, result.text)
        message = result.json()["message"]
        self.assertEqual(len(message["preservation_suggestion"]["records"]), 2)
        self.assertIn("preservation", message["default_destinations"])
        self.assertEqual([doc["status"] for doc in message["documents"]], ["archived", "archived"])
        self.assertEqual(local.get("/api/case-manager/preservations").json()["items"], [])

    def test_confirm_preservation_archives_only_selected_sources_and_generates_due_application(self):
        from docx import Document
        from backend.preservation_renewals import PreservationRenewals

        local, path, payload = self.prepare_preservation()
        self.assertEqual(payload["category"], "保全/执行")
        self.assertEqual(set(payload["destinations"]), {"ledger", "preservation"})
        self.assertEqual(local.get(self.sms_path, params={"category": "保全/执行"}).json()["total"], 1)
        self.assertEqual(local.get(self.sms_path, params={"category": "材料或电子送达"}).json()["total"], 0)
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM case_manager_preservations").fetchone()[0], 0)
            conn.execute("""INSERT INTO case_manager_parties(case_id,party_group,role,name,created_at,updated_at)
                            VALUES (1,'client','申请人','示例公司','now','now')""")
        with patch("backend.case_automation._set_court_document_default_tag"), patch(
                "backend.case_calendar.CaseCalendar.calendar_settings", return_value={"enabled": 1}), patch(
                "backend.case_calendar.CaseCalendar.sync_calendar_item") as sync, patch.object(
                jm.httpx, "AsyncClient", side_effect=AssertionError("保全写入不得触发签收")):
            result = local.post(path + "/confirm?stream=1", json=payload)
            event = json.loads(result.text.splitlines()[-1])
            self.assertEqual(event["stage"], "done", event)
            message = event["message"]
            self.assertEqual([d["status"] for d in message["documents"]], ["archived", "archived", "discovered"])
            links = [link for link in message["links"] if link["target_type"] == "preservation"]
            self.assertEqual([(link["deadline_at"], link["renewal_material_count"]) for link in links],
                             [("2028-12-31", 2), ("2027-01-17", 2)])
            self.assertEqual(local.post(path + "/confirm", json=payload).status_code, 200)
            self.assertEqual(sync.call_count, 2)
        rows = local.get("/api/case-manager/preservations").json()["items"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["source_message_id"] == message["id"] for row in rows))
        self.assertEqual({row["preservation_type"] for row in rows}, {"查封", "冻结"})
        calls = []

        async def draft(model, messages, **kwargs):
            calls.append(json.loads(messages[-1]["content"]))
            return {"choices": [{"message": {"content": json.dumps({"facts": ["示例公司申请财产保全。"]})}}]}, model

        def read_word(filename):
            return {"content": "\n".join(p.text for p in Document(filename).paragraphs)}

        worker = PreservationRenewals(self.db, draft, read_word, None, lambda: "deepseek-flash", lambda: dt.date(2026, 12, 3))
        asyncio.run(worker.scan())
        self.assertEqual(len(calls), 1)
        self.assertIn("查封裁定书", str(calls[0]["绑定材料"]))
        self.assertIn("查封财产清单", str(calls[0]["绑定材料"]))
        output, = list(self.case_dir.glob("续封申请书*.docx"))
        content = "\n".join(p.text for p in Document(output).paragraphs)
        self.assertIn("示例银行账户", content)
        self.assertNotIn("示例路1号房屋", content)

    def test_preservation_source_identity_validation_and_batch_rollback(self):
        local, path, payload = self.prepare_preservation()
        url = path + "/confirm"
        self.assertEqual(self.client.post(url, json=payload).status_code, 403)
        self.assertEqual(self.client.post(path + "/preservation-scan").status_code, 403)
        item, second = payload["preservation_records"]
        for change, status in [({"deadline_at": ""}, 400), ({"start_at": "2030-01-01"}, 400),
                               ({"document_ids": [999]}, 409)]:
            bad = {**payload, "preservation_records": [item, {**second, **change}]}
            self.assertEqual(local.post(url, json=bad).status_code, status)
        stale = {**payload, "preservation_document_hashes": {str(item["document_ids"][0]): "old"}}
        self.assertEqual(local.post(url, json=stale).status_code, 409)
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM case_manager_files").fetchone()[0], 0)
        with patch("backend.case_automation._set_court_document_default_tag"), patch(
                "backend.case_manager.add_renewal_notices", side_effect=[1, jm.HTTPException(409, "第二组材料失效")]):
            self.assertEqual(local.post(url, json=payload).status_code, 409)
        with self.db() as conn:
            for table in ["case_manager_message_links", "case_manager_preservations", "case_manager_matter_local_links",
                          "research_case_ledgers"]:
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0, table)
            self.assertEqual(conn.execute("SELECT count(*) FROM case_manager_files").fetchone()[0], 2)
            conn.execute("UPDATE case_manager_judicial_messages SET workflow_status='auto_written',matched_case_id=1")
        # Reopen a previously auto-associated delivery and supplement the preservation only.
        payload["destinations"] = ["preservation"]
        self.assertEqual(local.post(url, json={**payload, "case_id": 2}).status_code, 409)
        saved = local.post(url, json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(len(saved.json()["message"]["links"]), 2)
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM case_manager_files").fetchone()[0], 2)

    def test_preservation_conflicting_docket_and_stale_archive_never_consume_staged_source(self):
        local, path, payload = self.prepare_preservation()
        first_id = payload["preservation_records"][0]["document_ids"][0]
        with self.db() as conn:
            conn.execute("""UPDATE case_manager_message_documents SET last_error='文书案号与短信不一致，请人工确认'
                            WHERE id=?""", (first_id,))
        detail = local.get(path).json()
        original = detail["documents"][0]
        self.assertTrue(original["preservation_conflict"])
        self.assertFalse(original["preservation_available"])
        self.assertNotIn(first_id, detail["preservation_suggestion"]["document_ids"])
        self.assertEqual(local.post(path + "/confirm", json=payload).status_code, 409)
        with self.db() as conn:
            conn.execute("UPDATE case_manager_message_documents SET last_error='' WHERE id=?", (first_id,))
            conn.execute("""INSERT INTO case_manager_files
                (case_id,category,relative_path,absolute_path,sha256,created_at)
                VALUES (1,'court_document','已移动.docx',?,?,'old')""",
                (str(self.case_dir / "已移动.docx"), original["sha256"]))
        self.assertEqual(local.post(path + "/confirm", json=payload).status_code, 409)
        self.assertTrue(Path(original["staging_path"]).is_file())
        self.assertEqual(local.get(path).json()["documents"][0]["status"], "waiting_confirmation")

    def test_preservation_merge_preserves_manual_notes_and_retry_respects_edits(self):
        local, path, payload = self.prepare_preservation()
        api = "/api/case-manager/preservations"
        record = payload["preservation_records"][0]
        manual = {**record, "title": "示例案件", "case_id": 1, "notes": "保留原文；标点与顺序。"}
        item_id = local.post(api, json=manual).json()["id"]
        payload["preservation_records"] = [record]
        with patch("backend.case_automation._set_court_document_default_tag"):
            self.assertEqual(local.post(path + "/confirm", json=payload).status_code, 200)
        item, = local.get(api).json()["items"]
        self.assertEqual((item["id"], item["notes"], item["renewal_material_count"]), (item_id, manual["notes"], 2))
        manual["asset_content"] = "校正后的房屋地址"
        self.assertEqual(local.put(f"{api}/{item_id}", json=manual).status_code, 200)
        self.assertEqual(local.post(path + "/confirm", json=payload).status_code, 200)
        item, = local.get(api).json()["items"]
        self.assertEqual(item["asset_content"], manual["asset_content"])
        with self.db() as conn:
            conn.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES (2,'其他案件','old','old')")
        self.assertEqual(local.put(f"{api}/{item_id}", json={**manual, "case_id": 2}).status_code, 200)
        item, = local.get(api).json()["items"]
        self.assertEqual(item["renewal_material_count"], 0)
        self.assertNotIn("source_message_id", item)
        self.assertNotIn("preservation", [link["target_type"] for link in local.get(path).json()["links"]])

    def test_inbox_bulk_actions_preserve_confirmed_messages(self):
        first = self.insert_sms("示例待核短信", "2026-11-26 09:00", "匿名1号")
        second = self.insert_sms("示例已确认短信", "2026-11-26 10:00", "匿名2号")
        with self.db() as conn:
            conn.execute("UPDATE case_manager_judicial_messages SET is_new=1")
            conn.execute("UPDATE case_manager_judicial_messages SET workflow_status='confirmed' WHERE id=?", (second,))
        result = self.client.post(f"{self.sms_path}/read-bulk", json={"message_ids": [first]})
        self.assertEqual(result.json()["read_count"], 1)
        unread = self.client.get(self.sms_path, params={"new_only": 1}).json()["items"]
        self.assertEqual([item["id"] for item in unread], [second])
        result = self.client.post(f"{self.sms_path}/ignore-bulk", json={"message_ids": [first, second]})
        self.assertEqual(result.json()["ignored_ids"], [first])
        self.assertEqual(self.client.post(f"{self.sms_path}/{second}/ignore").status_code, 409)
        home = self.client.get(self.sms_path, params={"home": True}).json()["items"]
        self.assertEqual([item["id"] for item in home], [second])

    def test_case_home_reads_pending_schedule_change_without_opening_message(self):
        number = "（2026）穗仲案字第888号"
        body = f"【示例仲裁委员会】案号：{number}，原定于2026年12月2日09时30分开庭，现改为2026年12月15日14时30分开庭。"
        message_id = self.insert_sms(body, "2026-11-26 09:00", number)
        with self.db() as conn:
            conn.execute("UPDATE case_manager_judicial_messages SET is_new=1,category='变更/取消',extracted_json=? WHERE id=?",
                         (json.dumps(extract_fields(body)), message_id))
        data = self.client.get(self.sms_path, params={"home": "true"}).json()["items"][0]
        self.assertEqual(data["original_hearing_at"], "2026-12-02 09:30")
        self.assertEqual(data["replacement_hearing_at"], "2026-12-15 14:30")
        self.assertNotIn("raw_body", data)
        self.assertNotIn("extracted_json", data)
        self.assertEqual(self.client.get(self.sms_path).json()["items"][0]["is_new"], 1)

    def test_case_home_requires_an_explicit_original_hearing_time(self):
        number = "（2026）例民初1号"
        received = "2026-12-17 09:00"
        notices = [
            ("开庭时间由2026年12月18日12时调整至2026年12月19日9时。", True),
            ("请于2026年12月18日12时前提交材料，开庭时间调整至2026年12月19日9时。", False),
            ("原定于2026年12月18日12时截止举证，开庭时间调整至2026年12月19日9时。", False),
        ]
        for notice, paired in notices:
            with self.subTest(notice=notice):
                body = f"【示例人民法院】{number}，{notice}"
                fields = extract_fields(body, received)
                self.assertEqual(fields["event_at"], "2026-12-19 09:00")
                message_id = self.insert_sms(body, received, number)
                with self.db() as conn:
                    conn.execute("UPDATE case_manager_judicial_messages SET category=?,extracted_json=? WHERE id=?",
                                 (fields["category"], json.dumps(fields), message_id))
                data = self.client.get(self.sms_path, params={"home": "true"}).json()["items"][0]
                self.assertEqual(data["id"], message_id)
                self.assertEqual(data["category"], "变更/取消")
                if paired:
                    self.assertEqual(data["original_hearing_at"], "2026-12-18 12:00")
                    self.assertEqual(data["replacement_hearing_at"], "2026-12-19 09:00")
                else:
                    self.assertNotIn("original_hearing_at", data)
                    self.assertNotIn("replacement_hearing_at", data)

    def test_arbitration_hearing_deduplication_and_manual_fallback(self):
        number = "（2026）穗仲案字第888号"
        tomorrow = dt.date.today() + dt.timedelta(days=1)
        with self.db() as conn:
            conn.execute(
                "INSERT INTO case_manager_case_numbers(case_id,case_no,court,created_at,updated_at) VALUES (1,?,'示例仲裁委员会','old','old')",
                (number,),
            )
        for second, hour in enumerate(["09", "09", "15"]):
            disabled = hour == "15"
            if disabled:
                with self.db() as conn:
                    conn.execute("INSERT INTO case_manager_judicial_automation_settings VALUES ('sms_write',0)")
            body = f"【示例仲裁委员会】案号：{number}，定于{tomorrow.isoformat()} {hour}:30在第六仲裁庭开庭，庭室地址为：测试路1号，敬请准时到庭。"
            message_id = self.insert_sms(body, f"2026-01-01 08:30:0{second}", number)
            response = self.client.post(f"{self.sms_path}/{message_id}/reanalyze")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["workflow_status"], "suggested" if disabled else "auto_written")
        response = self.client.post(f"{self.sms_path}/{message_id}/confirm", json={
            "case_id": 1, "category": "开庭/庭询/听证", "destinations": ["hearing"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        with self.db() as conn:
            hearings = conn.execute("SELECT hearing_at FROM case_manager_hearings ORDER BY hearing_at").fetchall()
            notices = conn.execute("SELECT source FROM case_manager_judicial_automation_notices WHERE kind='hearing'").fetchall()
        self.assertEqual([row[0] for row in hearings], [f"{tomorrow} 09:30", f"{tomorrow} 15:30"])
        self.assertEqual([row[0] for row in notices], ["judicial_sms"])

    def test_archived_dismissal_ruling_uses_ten_days_and_reconciles_service_date(self):
        from io import BytesIO
        from docx import Document

        number = "（2026）虚0101民初123号"
        url = "https://example.test/ruling"
        mid = self.insert_sms(f"请查收{number}文书 {url}", "2026-12-23 08:00", number)
        detail = self.client.get(f"{self.sms_path}/{mid}").json()
        stem = f"{self.sms_path}/{mid}/documents/{detail['documents'][0]['id']}"
        doc = Document()
        doc.add_paragraph("示例人民法院 民 事 裁 定 书 " + number)
        for _ in range(35):
            doc.add_paragraph("案件审理过程")
        doc.add_paragraph("裁定如下：驳回原告甲的起诉。")
        notice = doc.add_paragraph("如不服本裁定，可以在裁定书送达之日起十日内，向本院递\n交上诉状。")
        buf = BytesIO()
        doc.save(buf)
        with self.db() as conn:
            conn.execute("INSERT INTO judicial_court_receipts VALUES (?, 'confirmed', '2026-12-23 09:00')",
                         (hashlib.sha256(url.encode()).hexdigest(),))
        response = self.client.post(stem + "/import", files={"file": ("民事裁定书.docx", buf.getvalue())})
        self.assertEqual(response.status_code, 200, response.text)
        with patch("backend.case_automation._set_court_document_default_tag"):
            for _ in range(2):
                response = self.client.post(stem + "/archive", json={"case_id": 1})
                self.assertEqual(response.status_code, 200, response.text)

        def check(start, end, days):
            items = self.client.get("/api/case-manager/appeals").json()["items"]
            self.assertEqual([(a["case_no"], a["appeal_type"], a["start_at"], a["deadline_at"], a["period_days"])
                              for a in items], [(number, "上诉", start, end, days)])

        check("2026-12-23", "2027-01-04", 10)
        for index, served in enumerate(("", "2026-12-28", "")):
            result = self.client.put("/api/case-manager/cases/1", json={"title": "示例案件", "case_numbers": [
                {"case_no": number, "first_judgment_served_at": served}]})
            self.assertEqual(result.status_code, 200, result.text)
            if index == 0:
                check("2026-12-23", "2027-01-04", 10)
            elif served:
                check(served, "2027-01-07", 10)
        check("2026-12-23", "", None)
        notice.text = "本裁定为终审裁定。"
        buf = BytesIO()
        doc.save(buf)
        self.assertFalse(jm.dismissal_appeal_number("民事裁定书" + number, buf.getvalue(), ".docx"))

    def test_ruling_reuses_only_unedited_default_appeal(self):
        number = "（2026）虚0101民初125号"
        mid = self.insert_sms("示例裁定书", "2026-12-23", number)
        response = self.client.put("/api/case-manager/cases/1", json={"title": "示例案件", "case_numbers": [
            {"case_no": number, "first_judgment_served_at": "2026-12-23"}]})
        self.assertEqual(response.status_code, 200, response.text)
        with self.db() as conn:
            row = conn.execute("SELECT id,period_days FROM case_manager_appeals").fetchone()
            self.assertEqual(row["period_days"], 15)
            args = (conn, {"message_id": mid}, 1, "ruling", number, jm._now(), True)
            conn.execute("UPDATE case_manager_appeals SET notes='人工核定'")
            self.assertIsNone(jm.create_judgment_reminder(*args))
            conn.execute("UPDATE case_manager_appeals SET notes=?", (jm.AUTO_FIRST_JUDGMENT_APPEAL_NOTE,))
            self.assertEqual(jm.create_judgment_reminder(*args), row["id"])
            self.assertIsNone(jm.create_judgment_reminder(*args))
            self.assertEqual([tuple(r) for r in conn.execute("SELECT period_days,deadline_at FROM case_manager_appeals")],
                             [(10, "2027-01-04")])

    def test_archived_judgments_wait_for_service_date_then_generate_deduplicated_deadlines(self):
        from io import BytesIO
        from PIL import Image

        buffer = BytesIO()
        Image.new("RGB", (5, 5)).save(buffer, "PNG")
        png = buffer.getvalue()
        attachments = (
            ("2026-01-31", "（2026）粤0101民初101号", "民事判决书.png"),
            ("2026-08-31", "（2026）粤01民终102号", "民事判决书.png"),
            ("2026-09-03", "（2026）粤01民终102号", "民事判决书.png"),
            ("2026-09-04", "（2026）粤01民终103号", "对民事判决书的质证意见.png"),
        )
        message_ids = []
        for received_at, number, filename in attachments:
            body = f"【示例人民法院】请查收{number}文书 https://example.test/delivery"
            message_id = self.insert_sms(body, received_at, number)
            message_ids.append(message_id)
            detail = self.client.get(f"{self.sms_path}/{message_id}").json()
            document_id = detail["documents"][0]["id"]
            stem = f"{self.sms_path}/{message_id}/documents/{document_id}"
            self.assertEqual(self.client.post(f"{stem}/import", files={"file": (filename, png, "image/png")}).status_code, 200)
            with patch("backend.case_automation._set_court_document_default_tag"):
                saved = self.client.post(f"{stem}/archive", json={"case_id": 1})
                self.assertEqual(saved.status_code, 200, saved.text)
                self.assertEqual(self.client.post(f"{stem}/archive", json={"case_id": 1}).status_code, 200)
        with self.db() as conn:
            rows = conn.execute("SELECT id,appeal_type,start_at,period_days,deadline_at,notes FROM case_manager_appeals ORDER BY id").fetchall()
        appeal_ids = [row["id"] for row in rows]
        self.assertEqual([tuple(row)[1:5] for row in rows], [
            ("上诉", "2026-01-31", None, ""), ("再审审查", "2026-08-31", None, ""),
        ])
        for message_id, appeal_id in zip(message_ids, appeal_ids):
            detail = self.client.get(f"{self.sms_path}/{message_id}").json()
            link = next(link for link in detail["links"] if link["target_type"] == "appeal")
            self.assertEqual((link["target_id"], link["reminder_status"]), (appeal_id, "待核送达日"))
        calendar_url = "/api/case-manager/events?types=appeal&start=2026-01-31&end=2027-03-02"
        events = self.client.get(calendar_url).json()["items"]
        self.assertEqual([(item["date"], item["label"], item["days_left"]) for item in events], [
            ("2026-01-31", "待核送达日", None), ("2026-08-31", "待核送达日", None),
        ])
        self.assertTrue((self.case_dir / COURT_DOCUMENT_SUBDIR).is_dir())
        case_dates = {"title": "示例案件", "case_numbers": [
            {"case_no": "（2026）粤0101民初101号", "first_judgment_served_at": "2026-02-02"},
            {"case_no": "（2026）粤01民终102号", "second_judgment_effective_at": "2026-09-02"},
        ]}
        revised = self.client.put("/api/case-manager/cases/1", json=case_dates)
        self.assertEqual(revised.status_code, 200, revised.text)
        with self.db() as conn:
            rows = conn.execute("SELECT id,appeal_type,start_at,deadline_at FROM case_manager_appeals ORDER BY id").fetchall()
        self.assertEqual([tuple(row) for row in rows], [
            (appeal_ids[0], "上诉", "2026-02-02", "2026-02-24"),
            (appeal_ids[1], "再审审查", "2026-09-02", "2027-03-02"),
        ])
        events = self.client.get(calendar_url).json()["items"]
        self.assertEqual([(item["date"], item["event_type"]) for item in events], [
            ("2026-02-24", "上诉"), ("2027-03-02", "再审审查"),
        ])
        case_dates["case_numbers"][0]["first_judgment_served_at"] = ""
        cleared = self.client.put("/api/case-manager/cases/1", json=case_dates)
        self.assertEqual(cleared.status_code, 200, cleared.text)
        with self.db() as conn:
            row = conn.execute("SELECT start_at,period_days,deadline_at FROM case_manager_appeals WHERE id=?", (appeal_ids[0],)).fetchone()
        self.assertEqual(tuple(row), ("2026-01-31", None, ""))

    def test_judgment_reminder_migration_preserves_linked_and_edited_records(self):
        pending_first = "来源：司法短信。按短信收到日暂估一审上诉期限（15天），请核实实际送达日期。"
        pending_second = "来源：司法短信。按短信收到日暂估再审申请期限（6个月），请核实二审判决生效日期。"
        recorded_first = "来源：司法短信。按案件已登记的一审判决送达日期计算上诉期限（15天）。"
        recorded_manual = "由一审判决送达时间自动生成"
        first = "（2026）粤0101民初101号"
        second = "（2026）粤01民终102号"
        confirmed = "（2026）粤0101民初103号"
        entered = "（2026）粤0101民初104号"
        edited = "（2026）粤0101民初105号"
        entered_key = hashlib.sha256(f"first_judgment_appeal|1|{entered}|".encode()).hexdigest()
        message_id = self.insert_sms("示例判决文书送达", "2026-02-02", first)
        legacy_rows = [
            (1, "上诉", first, "2026-02-02", 15, "2026-02-17", pending_first, jm.judgment_deadline_key(1, "first", first)),
            (2, "再审审查", second, "2026-08-31", 181, "2027-02-28", pending_second, jm.judgment_deadline_key(1, "second", second)),
            (3, "上诉", confirmed, "2026-02-02", 15, "2026-02-17", recorded_first, jm.judgment_deadline_key(1, "first", confirmed)),
            (4, "上诉", entered, "2026-02-02", 15, "2026-02-17", recorded_manual, entered_key),
            (5, "上诉", edited, "2026-02-02", 15, "2026-02-17", pending_first, jm.judgment_deadline_key(1, "first", edited)),
            (6, "上诉", first, "2026-02-02", 15, "2026-02-17", recorded_manual, "manual:appeal:sample"),
        ]
        with self.db() as conn:
            conn.execute("DELETE FROM schema_migrations WHERE version=33")
            conn.executemany(
                """INSERT INTO case_manager_appeals
                   (id,appeal_type,case_no,start_at,period_days,deadline_at,notes,source_key,case_id,title,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,1,'示例案件','2026-02-02','2026-02-02')""",
                legacy_rows,
            )
            conn.execute(
                """INSERT INTO case_manager_message_links
                   (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                   VALUES (?,1,'appeal',1,'auto','2026-02-02','2026-02-02')""",
                (message_id,),
            )
            conn.execute("""INSERT INTO case_manager_calendar_sync
                (item_type,item_id,calendar_uid,updated_at) VALUES ('appeal',1,'anonymous-calendar-id','old')""")
            conn.execute("""INSERT INTO case_manager_audit_logs
                (case_id,entity_type,entity_id,action,created_at) VALUES (1,'appeal',5,'updated','2026-02-02')""")

        database = self.root / "case-manager.db"
        backups = self.root / "backups"
        self.assertEqual(migrate_database(database, backups), [33])
        self.assertEqual(migrate_database(database, backups), [])
        with self.db() as conn:
            rows = [dict(row) for row in conn.execute("SELECT * FROM case_manager_appeals ORDER BY id")]
            self.assertEqual([row["source_key"] for row in rows], [row[-1] for row in legacy_rows])
            self.assertEqual([row["deadline_at"] for row in rows], ["", "", "2026-02-24", "2026-02-24", "2026-02-17", "2026-02-17"])
            self.assertEqual([row["period_days"] for row in rows], [None, None, 15, 15, 15, 15])
            self.assertTrue(all("待核送达日" in row["notes"] for row in rows[:2]))
            self.assertEqual(conn.execute("SELECT target_id FROM case_manager_message_links WHERE message_id=?", (message_id,)).fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT calendar_uid FROM case_manager_calendar_sync WHERE item_type='appeal' AND item_id=1").fetchone()[0], "anonymous-calendar-id")
        with sqlite3.connect(next(backups.glob("*-before-v33-*.db"))) as original:
            self.assertEqual(original.execute("SELECT deadline_at FROM case_manager_appeals WHERE id=1").fetchone()[0], "2026-02-17")

    def test_sms_download_opt_in_archives_pending_attachments_and_groups_notice(self):
        no = "（2026）粤0101民初66号"
        received = (self.archive_since + dt.timedelta(seconds=1)).astimezone().replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
        body = f"【示例人民法院】请查收{no}电子送达材料。"
        with self.db() as conn:
            conn.execute(
                "INSERT INTO case_manager_case_numbers(case_id,case_no,court,created_at,updated_at) VALUES (1,?,'示例人民法院','old','old')",
                (no,),
            )
        message_id = self.insert_sms(body, received, no)
        for index in range(2):
            filename = f"送达材料{index}.pdf"
            source = self.root / filename
            source.write_bytes(f"%PDF-1.7\nexample-{index}".encode())
            with self.db() as conn:
                conn.execute(
                    """INSERT INTO case_manager_message_documents
                       (message_id,source_kind,source_path,original_filename,created_at,updated_at)
                       VALUES (?,'attachment',?,?,'old','old')""",
                    (message_id, str(source), filename),
                )
        response = self.client.post(f"{self.sms_path}/{message_id}/reanalyze")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["workflow_status"], "auto_written")
        self.assertEqual([item["status"] for item in response.json()["documents"]], ["discovered", "discovered"])
        with self.db() as conn:
            conn.execute("INSERT INTO case_manager_judicial_automation_settings VALUES ('sms_downloads',1)")
        with patch.object(jm, "_message_rows", return_value=([], 0)), \
                patch.object(jm, "_safe_attachment_path", side_effect=Path), \
                patch("backend.case_automation._set_court_document_default_tag"):
            for _ in range(2):
                scanned = self.client.post(f"{self.sms_path}/scan")
                self.assertEqual(scanned.status_code, 200, scanned.text)
        with self.db() as conn:
            grouped = conn.execute("SELECT source,source_id,file_count FROM case_manager_judicial_automation_notices WHERE kind='delivery'").fetchall()
        self.assertEqual([tuple(row) for row in grouped], [("judicial_sms", message_id, 2)])
        self.assertEqual(len(list((self.case_dir / COURT_DOCUMENT_SUBDIR).glob("*.pdf"))), 2)

    def test_sms_historical_documents_follow_the_saved_scope(self):
        number = "（2026）粤0101民初66号"
        with self.db() as conn:
            conn.execute(
                "INSERT INTO case_manager_case_numbers(case_id,case_no,court,created_at,updated_at) VALUES (1,?,'示例人民法院','old','old')",
                (number,),
            )
            conn.execute("INSERT INTO case_manager_judicial_automation_settings VALUES ('sms_downloads',1)")
        with patch.object(jm, "_message_rows", return_value=([], 0)), \
                patch.object(jm, "_safe_attachment_path", side_effect=Path) as read_attachment, \
                patch("backend.case_automation._set_court_document_default_tag"):
            for age in (15, 90):
                received = (self.archive_since - dt.timedelta(days=age)).isoformat()
                message_id = self.insert_sms(f"【示例人民法院】请查收{number}电子送达材料。", received, number)
                source = self.root / f"送达材料{age}.pdf"
                source.write_bytes(f"%PDF-1.7\nexample-{age}".encode())
                with self.db() as conn:
                    conn.execute(
                        """INSERT INTO case_manager_message_documents
                           (message_id,source_kind,source_path,original_filename,created_at,updated_at)
                           VALUES (?,'attachment',?,?,'old','old')""",
                        (message_id, str(source), source.name),
                    )
                response = self.client.post(f"{self.sms_path}/{message_id}/reanalyze")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["workflow_status"], "auto_written")
                self.assertEqual(response.json()["documents"][0]["status"], "discovered")
            for scope, count in (("new", 0), ("recent", 1), ("all", 2)):
                self.assertEqual(self.client.put(self.archive_scope_path, json={"scope": scope}).status_code, 200)
                response = self.client.post(f"{self.sms_path}/scan")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(read_attachment.call_count, count)
                self.assertEqual(len(list((self.case_dir / COURT_DOCUMENT_SUBDIR).glob("*.pdf"))), count)
            self.assertEqual([Path(call.args[0]).name for call in read_attachment.call_args_list],
                             ["送达材料15.pdf", "送达材料90.pdf"])

    def test_hearing_time_can_come_from_an_archived_arbitration_notice(self):
        from docx import Document

        case_no = "（2026）穗仲案字第606号"
        tomorrow = dt.date.today() + dt.timedelta(days=1)
        notice = Document()
        notice.add_paragraph("示例仲裁委员会")
        notice.add_paragraph("开庭通知书")
        notice.add_paragraph(f"案号：{case_no}，本案定于{tomorrow} 10:30开庭，开庭地点：测试路3号。")
        attachment = self.root / "开庭通知书.docx"
        notice.save(attachment)
        body = f"【示例仲裁委员会】请查收{case_no}电子送达材料。"
        received = (self.archive_since + dt.timedelta(seconds=1)).isoformat()
        message_id = self.insert_sms(body, received, case_no)
        with self.db() as conn:
            conn.execute(
                "INSERT INTO case_manager_case_numbers(case_id,case_no,court,created_at,updated_at) VALUES (1,?,'示例仲裁委员会','old','old')",
                (case_no,),
            )
            conn.execute("INSERT INTO case_manager_judicial_automation_settings VALUES ('sms_downloads',1)")
            conn.execute(
                """INSERT INTO case_manager_message_documents
                   (message_id,source_kind,source_path,original_filename,created_at,updated_at)
                   VALUES (?,'attachment',?,?,'old','old')""", (message_id, str(attachment), attachment.name),
            )
        with patch.object(jm, "_safe_attachment_path", side_effect=Path), patch("backend.case_automation._set_court_document_default_tag"):
            response = self.client.post(f"{self.sms_path}/{message_id}/reanalyze")
        self.assertEqual(response.status_code, 200, response.text)
        with self.db() as conn:
            hearings = conn.execute("SELECT hearing_at,location FROM case_manager_hearings").fetchall()
        self.assertEqual([tuple(row) for row in hearings], [(f"{tomorrow} 10:30", "测试路3号")])


if __name__ == "__main__":
    unittest.main()

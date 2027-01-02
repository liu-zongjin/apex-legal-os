"""Exercise the assembled SMS setup flow without invoking macOS or reading messages."""
import os
import unittest
from pathlib import Path
from urllib.parse import urlsplit


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
SMS = "/api/case-manager/judicial-messages"
AUTOMATION = "/api/case-manager/judicial-automation/settings"


@unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated browser test")
class JudicialSetupBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.source = "permission"
        self.writes = []
        self.errors = []
        self.settings = None
        self.saved_settings = []

    def tearDown(self):
        self.assertFalse(self.errors)

    def status(self):
        return {"source_status": self.source, "permission_granted": self.source in ("ready", "empty"),
                "database_exists": self.source != "missing", "python_executable": "/Example/python3",
                "counts": {}, "settings": {"enabled": 1, "initial_scan_completed": 0}}

    def serve(self, route):
        request = route.request
        url = urlsplit(request.url)
        if url.netloc != "localhost:9876":
            return route.abort()
        if url.path == "/api/platform-capabilities":
            return route.fulfill(json={"platform": "darwin", "judicial_message_input": "messages"})
        if url.path == SMS + "/status" and request.method == "GET":
            return route.fulfill(json=self.status())
        if self.settings is not None and url.path == SMS + "/settings":
            if request.method == "PUT":
                self.saved_settings.append(request.post_data_json)
                return route.fulfill(json={"ok": True})
            return route.fulfill(json=self.settings)
        if url.path.startswith(SMS) and request.method != "GET":
            self.writes.append((request.method, url.path[len(SMS):]))
            return route.fulfill(json={"ok": True, "scanned": 2, "candidates": 0})
        if url.path.startswith("/api/"):
            return route.fulfill(json={"items": [], "total": 0, "authenticated": True, "server_reachable": True})
        name = "case-manager.html" if url.path == "/case-manager" else url.path.removeprefix("/static/")
        file = (FRONTEND / name).resolve()
        if file.is_relative_to(FRONTEND) and file.is_file():
            return route.fulfill(path=file)
        return route.fulfill(status=404, body="")

    def visit(self, *, setup=True, **options):
        page = self.browser.new_page(locale="zh-CN", service_workers="block", reduced_motion="reduce", **options)
        self.addCleanup(page.close)
        page.set_default_timeout(6000)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.route("**/*", self.serve)
        page.goto("http://localhost:9876/case-manager?tab=judicialMessages")
        page.locator("#jmStartSetup").wait_for()
        if setup:
            page.locator("#jmStartSetup").click()
            page.locator("#jmSetup").wait_for()
        return page

    def test_windows_shows_new_phone_notice_without_refresh_or_manual_upload(self):
        page = self.browser.new_page(locale='zh-CN', service_workers='block', reduced_motion='reduce')
        self.addCleanup(page.close)
        page.set_default_timeout(6000)
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        page.route("**/*", self.serve)
        page.route("**/api/platform-capabilities", lambda r: r.fulfill(json={
            'platform':'windows','judicial_message_input':'manual'}))
        rows = []
        replies = []
        def phone_updates(route):
            if not replies:
                replies.append('baseline')
                return route.fulfill(json={'enabled':True,'areas':[],'revision':'local:0'})
            if len(replies) == 1:
                replies.append(route)
                return
            return route.fulfill(json={'enabled':True,'areas':[],'revision':'local:1'})
        page.route("**/api/phone-sync/changes*", phone_updates)
        page.route("**/api/case-manager/judicial-messages?*", lambda r: r.fulfill(json={
            'items':rows,'total':len(rows)}))
        page.goto("http://localhost:9876/case-manager?tab=judicialMessages")
        page.get_by_role('button',name='连接手机收司法短信',exact=True).wait_for()
        self.assertIn('iPhone 用自带的「快捷指令」', page.locator('.jm-status-strip').inner_text())
        page.add_script_tag(path=str(FRONTEND/'phone-sync-refresh.js'))
        for _ in range(40):
            if len(replies) > 1:
                break
            page.wait_for_timeout(50)
        self.assertEqual(len(replies),2)
        rows.append(dict(id=42,service='manual-phone',sender='12368',received_at='',is_new=1,
                         workflow_status='pending',raw_body_preview='【模拟法院】开庭通知，自动到达'))
        replies[1].fulfill(json={'enabled':True,'areas':['judicial'],'revision':'local:1'})
        page.locator('.jm-card.is-new').get_by_text('【模拟法院】开庭通知，自动到达').wait_for()
        self.assertEqual(self.writes,[])

    def test_windows_manual_import_after_late_platform_reply_and_rerender(self):
        self.settings = {"enabled": True, "poll_interval_seconds": 300, "backfill_days": 90}
        page = self.browser.new_page(locale="zh-CN", service_workers="block", reduced_motion="reduce")
        self.addCleanup(page.close)
        page.set_default_timeout(6000)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.route("**/*", self.serve)
        pending = []
        page.route("**/api/platform-capabilities", lambda route: pending.append(route))
        page.goto("http://localhost:9876/case-manager?tab=judicialMessages", wait_until="domcontentloaded")
        page.locator("#jmStartSetup").wait_for()
        page.evaluate("openJudicialSettings()")
        page.locator("#jmInterval").fill("")
        page.locator("#jmAiEnabled").evaluate("el => el.click()")
        pending[0].fulfill(json={"platform":"windows", "judicial_message_input":"manual"})
        page.locator("#jmEnabled").wait_for(state="detached")
        self.assertTrue(page.locator("#jmAiEnabled").is_checked())
        page.evaluate("saveJudicialSettings()")
        self.assertFalse(self.saved_settings[0]["enabled"])
        self.assertEqual(self.saved_settings[0]["poll_interval_seconds"], 300)
        self.assertTrue(self.saved_settings[0]["ai_enabled"])
        page.get_by_role("button", name="导入短信", exact=True).wait_for()
        page.evaluate("renderJudicialMessages(true)")
        page.get_by_role("button", name="导入短信", exact=True).click()
        page.locator("#jmImportText").wait_for()
        self.assertEqual(self.writes, [])

    def test_watch_setup_lesson_and_resume_without_opening_system_settings(self):
        from playwright.sync_api import expect

        page = self.browser.new_page(locale="zh-CN", service_workers="block", reduced_motion="reduce")
        self.addCleanup(page.close)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        # Let WebKit and Chromium handle the player's in-memory blob URLs.
        page.route("http://localhost:9876/**", self.serve)
        shell = "http://localhost:9876/test-shell"
        page.route(shell, lambda route: route.fulfill(content_type="text/html", body="""
            <meta charset="utf-8">
            <link rel="stylesheet" href="/static/stella-welcome.css">
            <script>localStorage.setItem('stella.welcome.dismissed.v1', '1')</script>
            <script src="/static/stella-welcome.js"></script>
            <iframe width="1024" height="680" src="/case-manager?tab=judicialMessages"></iframe>
        """))
        page.goto(shell)
        frame = page.frame_locator("iframe")
        frame.locator("#jmStartSetup").click(timeout=6000)
        frame.get_by_role("button", name="看操作演示").click(timeout=6000)
        expect(page.locator("#stella-welcome h2")).to_contain_text("从 Mac")
        expect(page.locator("#stella-welcome .welcome-seek")).to_be_enabled()
        page.locator("#stella-welcome .welcome-play").click(timeout=6000)
        page.wait_for_function("document.querySelector('#stella-welcome video').currentTime > 0.1", timeout=6000)
        page.keyboard.press("Escape")
        expect(page.locator("#stella-welcome")).to_be_hidden()
        expect(frame.locator("#jmSetupPrimary")).to_have_text("打开设置并找到程序")
        self.assertEqual(self.writes, [])

    def test_mac_automatic_setup_requires_one_explicit_enable_and_no_extra_scan(self):
        from playwright.sync_api import expect

        page = self.visit(setup=False)
        health = self.status()
        health.update(ai_ready=True, automation={"sms_write": True, "sms_downloads": True})
        health["settings"].update(enabled=0, ai_enabled=True, poll_interval_seconds=420, backfill_days=30)
        page.route("**/judicial-messages/status", lambda r: r.fulfill(json=health))
        page.evaluate("openJudicialSyncGuide()")
        primary = page.locator("#jmSetupPrimary")
        expect(primary).to_have_text("打开设置并找到程序")
        health.update(source_status="ready", permission_granted=True)
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(primary).to_have_text("开启自动收件")
        guide = page.locator("#jmSetup")
        for words in ("7 分钟", "30 天", "AI 模型", "签收回执", "无需在 iPhone 上设置快捷指令"):
            self.assertIn(words, guide.inner_text())
        expect(page.locator("#jmSetupPage button:visible")).to_have_count(0)
        self.assertEqual(self.writes, [])
        def enable(route):
            self.writes.append((route.request.method, "/setup/enable"))
            health["settings"]["enabled"] = 1
            return route.fulfill(json={"ok": True})
        page.route("**/setup/enable", enable)
        with page.expect_request("**/setup/enable"):
            primary.click()
        expect(primary).to_have_text("查看司法短信")
        expect(guide.locator("h3")).to_have_text("已开启自动收件")
        primary.click()
        expect(guide).to_be_hidden()
        expect(page.locator(".jm-list .empty")).to_contain_text("自动收件已开启")
        expect(page.locator("#jmStartSetup")).to_have_count(0)
        page.evaluate("openJudicialSyncGuide()")
        expect(primary).to_have_text("查看司法短信")
        self.assertEqual(self.writes, [("POST", "/setup/enable")])

    def test_mac_automatic_setup_never_guesses_confirmation_or_silently_enables(self):
        from playwright.sync_api import expect

        page = self.visit(setup=False)
        health = self.status()
        health.update(source_status="ready", permission_granted=True)
        health["settings"]["enabled"] = 0
        page.route("**/judicial-messages/status", lambda r: r.fulfill(json=health))
        page.route("**/setup/enable", lambda r: r.fulfill(json={"ok": False}))
        page.evaluate("openJudicialSyncGuide()")
        primary = page.locator("#jmSetupPrimary")
        primary.click()
        expect(page.locator("#jmSetupStatus")).to_contain_text("没有确认开启成功")
        expect(primary).to_have_text("开启自动收件")
        page.locator("#jmMoreActions summary").click()
        page.get_by_role("button", name="只扫描这一次").click()
        expect(primary).to_have_text("返回短信列表")
        self.assertEqual(self.writes, [("POST", "/scan")])

    def test_rechecks_do_not_start_a_scan(self):
        from playwright.sync_api import expect

        page = self.visit()
        primary = page.locator("#jmSetupPrimary")
        expect(page.locator("#jmSetup h3")).to_contain_text("允许")
        self.assertNotIn("/Example/", page.locator("#jmSetup").inner_text())
        with page.expect_response("**/setup/permissions"), page.expect_response("**/setup/reveal"):
            primary.click()
        expect(primary).to_be_enabled()
        self.source = "ready"
        with page.expect_response("**/judicial-messages/status"):
            page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(primary).to_contain_text("扫描")
        with page.expect_response("**/judicial-messages/status"):
            page.locator("#jmSetupCheck").click()
        self.assertCountEqual(self.writes, [("POST", "/setup/permissions"), ("POST", "/setup/reveal")])
        primary.click()
        expect(page.locator("#jmSetup h3")).to_contain_text("没有新的司法短信")
        self.assertEqual(self.writes[-1], ("POST", "/scan"))

    def test_missing_and_empty_messages_and_late_check_after_manual_import(self):
        from playwright.sync_api import expect

        self.source = "missing"
        page = self.visit()
        for source, title in (("missing", "打开"), ("empty", "没有短信")):
            if source != self.source:
                self.source = source
                with page.expect_response("**/judicial-messages/status"):
                    page.locator("#jmSetupCheck").click()
            expect(page.locator("#jmSetup h3")).to_contain_text(title)
            with page.expect_response("**/setup/messages"):
                page.locator("#jmSetupPrimary").click()
        pending = []
        page.route("**/judicial-messages/status", lambda route: pending.append(route), times=1)
        with page.expect_request("**/judicial-messages/status"):
            page.locator("#jmSetupCheck").click()
        page.locator("#jmSetupManual").click()
        draft = page.locator("#jmImportText")
        draft.fill("匿名短信草稿")
        self.source = "ready"
        with page.expect_request_finished(lambda request: request.url.endswith(SMS + "/status")):
            pending.pop().fulfill(json=self.status())
        page.evaluate("new Promise(requestAnimationFrame)")
        expect(draft).to_have_value("匿名短信草稿")
        self.assertEqual(self.writes, [("POST", "/setup/messages")] * 2)

    def test_model_groups_follow_default_and_refresh_from_ai_settings(self):
        from playwright.sync_api import expect

        models = [{"label": f"测试模型 {n}", "value": f"test:wire-{n}"} for n in range(12)]
        policy = {"selected": "", "default_model": "test:wire-7", "default_label": "测试模型 7",
                  "current_label": "测试模型 7", "configured": True, "default_configured": True,
                  "groups": [{"name": "Example", "label": "示例平台", "provider": "test", "models": models}]}
        self.settings = {"enabled": True, "ai_enabled": True, "ai_model": "test:wire-7",
                         "ai_model_policy": policy, "available_models": ["hidden-model", "test:wire-7"]}
        page = self.browser.new_page(locale="zh-CN", service_workers="block", reduced_motion="reduce")
        self.addCleanup(page.close)
        page.set_default_timeout(6000)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.route("**/*", self.serve)
        shell = "http://localhost:9876/settings-shell"
        page.route(shell, lambda route: route.fulfill(content_type="text/html", body="""
            <script>window.changes = []
            window.addEventListener('apex:ai-purpose-models-changed', e => changes.push(e.detail))</script>
            <iframe width="1100" height="760" src="/case-manager?tab=judicialMessages"></iframe>
        """))
        page.goto(shell)
        frame = page.frame_locator("iframe")
        frame.locator("#jmStartSetup").wait_for()
        settings = frame.get_by_role("button", name="设置", exact=True)
        settings.click()
        trigger = frame.locator("#jmAiModel")
        expect(trigger).to_have_text("跟随默认 · 测试模型 7")
        trigger.click()
        expect(frame.locator("#jmModelList summary")).to_contain_text("示例平台")
        expect(frame.locator("#jmModelList button:visible")).to_have_count(0)
        expect(frame.locator("#jmModelPanel")).not_to_contain_text("hidden-model")
        search = frame.locator("#jmModelSearch")
        search.fill("Example")
        expect(frame.locator("#jmModelList button:visible")).to_have_count(12)
        search.fill("wire11")
        expect(frame.locator("#jmModelList button:visible")).to_have_count(1)
        search.press("Enter")
        expect(trigger).to_have_text("单独指定 · 测试模型 11")
        frame.locator("#jmInterval").fill("14")
        frame.locator("#jmSaveSettings").click()
        expect(frame.locator("#drawer")).to_be_hidden()
        self.assertEqual(self.saved_settings[0]["ai_model"], "test:wire-11")
        self.assertEqual(page.evaluate("changes"), [{"source": "judicial-messages", "keys": ["judicial_messages"]}])
        settings.click()
        frame.locator("#jmInterval").fill("17")
        policy.update(selected="test:wire-7", hidden=True, groups=[])
        page.evaluate("""window.dispatchEvent(new CustomEvent('apex:ai-purpose-models-changed',
            {detail:{source:'ai-api-manager',keys:['judicial_messages']}}))""")
        expect(trigger).to_have_text("单独指定 · 测试模型 7")
        expect(frame.locator("#jmModelNote")).to_contain_text("已隐藏")
        expect(frame.locator("#jmInterval")).to_have_value("17")
        trigger.click()
        frame.locator("#jmModelPanel > .jm-dd-option").click()
        frame.locator("#jmSaveSettings").click()
        expect(frame.locator("#drawer")).to_be_hidden()
        self.assertEqual(self.saved_settings[1]["ai_model"], "")
        policy.update(selected="", configured=False, default_configured=False)
        settings.click()
        expect(trigger).to_be_disabled()
        expect(frame.locator("#jmModelNote")).to_contain_text("尚未配置")
        frame.locator("#jmInterval").fill("16")
        frame.locator("#jmSaveSettings").click()
        expect(frame.locator("#drawer")).to_be_hidden()
        self.assertNotIn("ai_model", self.saved_settings[2])

    def test_settings_keep_phone_order_and_save_only_changed_controls_in_dark_mode(self):
        from playwright.sync_api import expect

        phones = ["13800000003", "13800000001"]
        sender = {"sender": "12368", "institution": "示例机构", "verified": True}
        settings = {"enabled": 0, "ai_enabled": 1, "poll_interval_seconds": 300, "backfill_days": 90,
                    "ai_model": "example-model", "ai_model_policy": {
                        "selected": "", "default_label": "示例模型", "default_model": "example-model",
                        "groups": [{"name": "Example", "provider": "example", "label": "示例", "models": [
                            {"value": "example-model", "label": "示例模型"},
                            {"value": "example-model-2", "label": "示例模型 2"}]}]},
                    "recipient_phones": phones, "trusted_senders": [sender]}
        automation = {"sms_write": False, "sms_downloads": False}

        def respond(route):
            request = route.request
            path = urlsplit(request.url).path
            if request.method == "GET":
                return route.fulfill(json=automation if path == AUTOMATION else settings)
            self.writes.append((request.method, path, request.post_data_json))
            return route.fulfill(json={"ok": True})

        page = self.visit(setup=False, color_scheme="dark", viewport={"width": 390, "height": 844})
        for path in (SMS + "/settings", AUTOMATION):
            page.route("http://localhost:9876" + path, respond)
        page.evaluate("openJudicialSettings()")
        expect(page.locator("#jmSaveSettings")).to_be_visible()
        enabled, ai = page.locator("#jmEnabled"), page.locator("#jmAiEnabled")
        expect(enabled).not_to_be_checked()
        expect(ai).to_be_checked()
        enabled.check()
        page.locator("#jmInterval").fill("")
        enabled.uncheck()
        expect(page.locator("#jmInterval")).to_have_value("5")
        expect(page.locator("#jmInterval")).to_be_disabled()
        enabled.check()
        page.locator("#jmAiModel").click()
        page.locator("#jmModelDd .jm-dd-option").filter(has_text="示例模型 2").click()
        ai.uncheck()
        auto, download = page.locator("#jmAutoWrite"), page.locator("#jmAutoDownload")
        expect(download).to_be_disabled()
        auto.check()
        expect(download).to_be_enabled()
        auto.uncheck()
        expect(download).to_be_disabled()
        page.locator("#jmInterval").fill("12")
        page.locator("#jmBackfill").fill("31")
        page.locator("#jmPhonesGroup > summary").click()
        numbers = page.locator("#jmRecipientPhones input[type=tel]")
        for index, phone in enumerate(phones):
            expect(numbers.nth(index)).to_have_value(phone)
        numbers.nth(1).fill("138")
        page.locator("#jmSaveSettings").click()
        expect(page.locator("#jmSettingsError")).to_contain_text("11 位")
        self.assertFalse(self.writes)
        numbers.nth(1).fill("13800000002")
        expect(page.locator("#jmSettingsError")).to_be_empty()
        page.locator("#jmSendersGroup > summary").click()
        expect(page.locator("#jmTrustedSenders input[data-sender]").first).to_have_value(sender["sender"])
        for selector in ("#drawer", "#drawerBody", "#drawerFoot", "#jmSmsSettings"):
            self.assertLessEqual(page.locator(selector).evaluate("el => el.scrollWidth - el.clientWidth"), 1, selector)
        page.locator("#jmSaveSettings").click()
        expect(page.locator("#drawer")).to_be_hidden()
        self.assertEqual(self.writes, [("PUT", SMS + "/settings", {
            "enabled": True, "ai_enabled": False, "ai_model": "example-model-2", "poll_interval_seconds": 720,
            "backfill_days": 31, "recipient_phones": [phones[0], "13800000002"], "trusted_senders": [sender],
        })])

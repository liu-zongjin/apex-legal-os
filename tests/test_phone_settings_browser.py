"""Check phone sync navigation in the assembled local desktop workspace."""
import os
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
HOST = "127.0.0.1:19801"
FINGERPRINT = ":".join(["AA", "BB", "CC", "DD"] * 8)
ANDROID_FILE = b"PK\x03\x04isolated browser fixture"


@unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated browser test")
class PhoneSettingsBrowser(unittest.TestCase):
    def serve(self, route):
        url = urlsplit(route.request.url)
        if url.netloc != HOST:
            return route.abort()
        path = url.path
        if path == "/":
            return route.fulfill(body=self.html, content_type="text/html")
        if path == "/api/platform-capabilities":
            return route.fulfill(json=self.platform)
        if path == "/case-manager":
            return route.fulfill(path=FRONTEND / "case-manager.html", content_type="text/html")
        if path == "/api/case-manager/judicial-messages/status":
            return route.fulfill(json={"source_status":"permission", "database_exists":True, "counts":{},
                                       "settings":{"enabled": False}, "python_executable":"/Example/python3"})
        if path.startswith("/api/case-manager/judicial-messages") and route.request.method != "GET":
            self.writes.append(path)
            return route.fulfill(json={})
        if path == "/api/phone-sync/status":
            self.assertEqual(route.request.method, "GET")
            self.assertEqual(route.request.headers.get("x-stella-desktop"), "1")
            if getattr(self, 'status_unavailable', False):
                return route.fulfill(status=503, json={'detail':'未能检查连接。'})
            return route.fulfill(json=self.status)
        if path == "/api/download-center/records" and route.request.method == "POST":
            record = route.request.post_data_json
            self.assertEqual(record["category"], "settings")
            self.assertEqual(record["case_id"], 0)
            if record.get("name", "").endswith(".apk"):
                return route.fulfill(json=dict(record, id="android-lab"))
            return route.fulfill(json=dict(record, id="shortcut-lab"))
        if path in ("/api/phone-sync/sms-android-file", "/api/download-center/records/android-lab/file"):
            if path.startswith('/api/phone-sync'):
                self.assertEqual(route.request.method, 'GET')
                self.assertEqual(route.request.headers.get('x-stella-desktop'), '1')
            if route.request.method == 'POST':
                self.assertIn(ANDROID_FILE, route.request.post_data_buffer)
                return route.fulfill(json={"status":"completed"})
            return route.fulfill(body=ANDROID_FILE,content_type='application/vnd.android.package-archive')
        if path == "/api/phone-sync/sms-android-bluetooth":
            self.assertEqual(route.request.method, 'POST')
            self.assertEqual(route.request.headers.get('x-stella-desktop'), '1')
            self.assertEqual(route.request.post_data_json, {})
            if getattr(self, 'bluetooth_missing', False):
                return route.fulfill(status=503,json={'detail':'打不开蓝牙传送窗口。请用数据线。'})
            self.status['sms'].pop('android', None)
            return route.fulfill(json=self.status)
        if path in ("/api/phone-sync/sms-android", "/api/phone-sync/sms-android-close"):
            self.assertEqual(route.request.method, 'POST')
            self.assertEqual(route.request.headers.get('x-stella-desktop'), '1')
            sms = self.status['sms']
            if path.endswith('-close'):
                self.assertEqual(route.request.post_data_json, dict(attempt=sms['android']['attempt']))
                sms.pop('android')
            elif getattr(self, 'no_apk', False):
                return route.fulfill(status=503,json={'detail':'这台电脑缺少短信助手安装包。'})
            else:
                self.assertEqual(route.request.post_data_json, {})
                sms['android'] = dict(qr="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'/>",
                                      expires_at=time.time()+120, attempt=str(time.monotonic_ns()),downloaded=False)
            return route.fulfill(json=self.status)
        if path == "/api/download-center/records/shortcut-lab/file":
            file = self.shortcut_download
            if route.request.method == "POST":
                self.assertTrue(file.body in route.request.post_data_buffer, 'downloaded file bytes changed')
                return route.fulfill(json={"status": "completed"})
            return route.fulfill(body=file.body, headers=dict(file.headers))
        if path == "/api/phone-sync/sms-iphone-store":
            from backend.phone_shortcut import STORE, qr_data_uri
            return route.fulfill(json=dict(qr=qr_data_uri(STORE)))
        if path in ("/api/phone-sync/sms-inbox-file", "/api/phone-sync/sms-probe-file", "/api/phone-sync/sms-repair-file",
                    "/api/phone-sync/sms-apple-file"):
            from backend.phone_shortcut import attachment
            self.assertEqual(route.request.method, "GET")
            self.assertEqual(route.request.headers.get("x-stella-desktop"), "1")
            file = self.shortcut_download = (attachment(apple=True, repair=True) if path.endswith('repair-file') else
                                             attachment(apple=True) if path.endswith('apple-file') else
                                             attachment(probe=True) if path.endswith('probe-file') else attachment(inbox=True))
            return route.fulfill(body=file.body, headers=dict(file.headers))
        if path in ("/api/phone-sync/sms-shortcut", "/api/phone-sync/sms-shortcut-close"):
            self.assertEqual(route.request.method, "POST")
            self.assertEqual(route.request.headers.get("x-stella-desktop"), "1")
            data = route.request.post_data_json
            if path.endswith("-close"):
                self.assertEqual(data, {})
            else:
                self.assertIn(data, ({"inbox":True}, {"apple":True}, {"probe":True}, {"apple":True, "repair":True},
                                     {"apple":True, "use_ip":True}, {"apple":True, "use_ip":False},
                                     {"apple":True, "repair":True, "use_ip":True},
                                     {"apple":True, "repair":True, "use_ip":False}))
            if getattr(self, "missing_encoder", False):
                return route.fulfill(status=503, json={"detail": "二维码组件不可用，请改用「保存到电脑」。"})
            self.status["sms"]["shortcut"] = None if path.endswith("-close") else {
                "qr": "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'/>",
                "expires_at": time.time()+120, "downloaded": False, "opened":False,
                "can_switch":data.get("apple",False), "using_ip":data.get("use_ip",False), **data,
            }
            return route.fulfill(json=self.status)
        if path == "/api/phone-sync/duration":
            self.assertEqual(route.request.method, "POST")
            days = route.request.post_data_json["days"]
            self.assertIn(days, (0, 360, 90))
            self.status["grant_days"] = days
            for device in self.status["devices"]:
                device["expires_at"] = int(time.time()) + days * 86400 if days else 0
            return route.fulfill(json=self.status)
        if path == "/api/phone-sync/sms-apple-trial":
            self.fail("The current iPhone guide must not start a diagnostic")
        if path in ("/api/phone-sync/sms-apple-retry", "/api/phone-sync/sms-iphone-close"):
            self.assertEqual(route.request.method, "POST")
            data = route.request.post_data_json
            if path.endswith("-retry"):
                self.assertEqual(data, {})
                self.status['sms'].pop('apple_error', None)
            else:
                self.closes.append(data)
                ticket = self.status['sms'].get('pairing')
                if ticket and data == dict(attempt=ticket['attempt'], apple=bool(ticket.get('apple'))):
                    self.status['sms']['pairing'] = None
            return route.fulfill(json=self.status)
        if path == "/api/phone-sync/sms-apple-pair":
            self.assertEqual(route.request.method, "POST")
            self.assertEqual(route.request.headers.get("x-stella-desktop"), "1")
            self.invites += 1
            invite = dict(apple=True,iphone=True,automatic=True,attempt=f'code-{self.invites}',expires_at=time.time()+120,
                          address="192.168.1.8", fingerprint="SHA256:"+'b'*43,
                          qr="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'/>")
            self.status.update(enabled=True,running=True,ip=invite['address'],url="https://192.168.1.8:18867",pairing=None)
            self.status['sms'].update(pairing=invite,shortcut=None)
            return route.fulfill(json=self.status)
        if path == "/api/phone-sync/sms-android-pair-close":
            self.assertEqual(route.request.method, 'POST')
            ticket = self.status['sms']['pairing']
            self.assertEqual(route.request.post_data_json, {'attempt': ticket['attempt']})
            self.status['sms']['pairing'] = None
            return route.fulfill(json=self.status)
        if path == "/api/phone-sync/sms-pair":
            automatic = route.request.post_data_json.get('automatic') is True
            invite = {'automatic':automatic,'address':self.status['ip'],'pin_hint':'aabbccddaabb',
                      'qr':"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'/>",
                      'expires_at':time.time()+120}
            if route.request.post_data_json.get('iphone'):
                invite.update(iphone=True, attempt="synthetic-attempt")
                self.status.update(enabled=True,running=True,url="https://192.168.1.8:18867",
                                   ip="192.168.1.8",fingerprint=FINGERPRINT)
            elif automatic and not self.status['enabled']:
                self.status.update(enabled=True,running=True,url="https://192.168.1.8:18867",
                                   ip="192.168.1.8",fingerprint=FINGERPRINT)
                invite['address'] = self.status['ip']
            if automatic and not invite.get('iphone'):
                invite['attempt'] = 'android-test'
            self.status.update(sms={'pairing':invite,'devices':[],
                                    'bluetooth_install':self.status['sms'].get('bluetooth_install',False)}, pairing=None)
            return route.fulfill(json=self.status)
        if path == "/api/phone-sync/pair":
            self.assertEqual(route.request.method, "POST")
            payload = route.request.post_data_json
            if payload:
                self.assertEqual(payload, {"use_ip": True, "ip": self.status["ip"]})
            self.status.update(url="https://192.168.1.9:18867" if payload else "https://work-mac.local:18867", fingerprint=FINGERPRINT,
                               pairing={"qr": "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'/>",
                                        "expires_at": time.time() + 120})
            return route.fulfill(json=self.status)
        if path.startswith("/api/"):
            fixtures = {
                "/api/phone-sync/changes": {"enabled": False},
                "/api/server-status": {"status": "running"},
                "/api/articles": {"articles": [], "total": 0},
                "/api/domains": [], "/api/authors": [], "/api/custom-tags": [],
                "/api/tag-categories": [], "/api/saved-views": [],
            }
            return route.fulfill(json=fixtures.get(path, {}))
        name = "stella-brand.png" if path == "/brand-logo.png" else path.removeprefix("/static/")
        asset = (FRONTEND / name).resolve()
        if asset.is_relative_to(FRONTEND) and asset.is_file():
            return route.fulfill(path=asset)
        return route.fulfill(status=404)

    def workspace(self, platform):
        from playwright.sync_api import sync_playwright
        self.platform = platform
        self.invites = 0
        self.closes = []
        self.writes = []
        from starlette.requests import Request
        from backend.phone_sync import render_page

        request = Request({"type": "http", "method": "GET", "path": "/", "scheme": "http",
                           "server": ("127.0.0.1", 19801), "query_string": b"",
                           "client": ("127.0.0.1", 12345), "headers": [(b"host", HOST.encode())]})
        self.html = render_page((FRONTEND / "index.html").read_text(encoding="utf-8"), request, workspace=True)
        self.status = {
            "enabled": False, "running": False, "addresses": ["192.168.1.8"], "ip": "",
            "url": "", "fingerprint": "", "devices": [], "pairing": None, "error": "", "sms":{"devices":[], "apple_scanner":True},
        }
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = playwright.chromium.launch(headless=True)
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1280, "height": 800},
                                service_workers="block", reduced_motion="reduce")
        page.set_default_timeout(6000)
        page.add_init_script("if (top === window) localStorage.setItem('stella.welcome.dismissed.v1', '1')")
        page.route("**/*", self.serve)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://" + HOST + "/")
        page.wait_for_function("appStartupComplete")
        page.locator("#sidebar-settings-btn").click()

        return page, errors

    def test_android_offline_transfer_no_browser_or_grant_until_explicit_connection(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"darwin", "judicial_message_input":"messages"})
        self.status['sms']['bluetooth_install'] = True
        self.status['addresses'] = []
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        page.locator('[data-sms-os="android"]').click()
        panel = page.locator('#phone-sync-sms')
        transfer = panel.locator('[data-action="sms-android-bluetooth"]')
        sender = panel.locator('#phone-sync-sms-android-send')
        connect = panel.locator('[data-action="sms-auto"]')
        expect(transfer).to_be_enabled()
        expect(connect).to_be_disabled()
        expect(panel.locator('[data-action="sms-android"]')).to_be_hidden()
        self.bluetooth_missing = True
        transfer.click()
        expect(panel.locator('#phone-sync-sms-android-status')).to_contain_text('请用数据线')
        expect(panel.locator('[data-action="sms-android-file"]')).to_be_visible()
        self.bluetooth_missing = False
        transfer.click()
        expect(sender).to_be_visible()
        expect(sender).to_contain_text('Stella-Android.zip')
        expect(sender).to_contain_text('解压')
        self.assertFalse(self.status['enabled'] or self.status['sms'].get('pairing'))
        expect(panel.locator('img:visible')).to_have_count(0)
        self.status['addresses'] = ['192.168.1.8']
        page.set_viewport_size({"width":390,"height":844})
        transfer.click()
        expect(connect).to_be_enabled()
        self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth"))
        connect.click()
        expect(panel.locator('#phone-sync-sms-invite')).to_be_visible()
        expect(sender).to_be_hidden()
        expect(transfer).to_be_hidden()
        expect(panel.locator('#phone-sync-sms-android-image')).to_be_hidden()
        self.assertTrue(self.status['sms']['pairing']['automatic'])
        panel.locator('[data-action="sms-android-pair-close"]').click()
        expect(transfer).to_be_visible()
        expect(panel.locator('#phone-sync-sms-invite')).to_be_hidden()
        self.assertIsNone(panel.locator('#phone-sync-sms-image').get_attribute('src'))
        self.assertIsNone(self.status['sms']['pairing'])
        self.assertFalse(self.writes or errors)

    def test_android_download_is_distinct_from_pairing(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows", "judicial_message_input":"manual"})
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        panel = page.locator("#phone-sync-sms")
        install = panel.locator('[data-action="sms-android"]')
        qr = panel.locator('#phone-sync-sms-android-image')
        connect = panel.locator('[data-action="sms-auto"]')
        notice = panel.locator('#phone-sync-sms-android-status')
        expect(qr).to_be_hidden()
        expect(install).to_have_text('扫码安装短信助手')
        self.no_apk = True
        install.click()
        expect(notice).to_contain_text('缺少短信助手安装包')
        expect(connect).to_be_enabled()
        self.no_apk = False
        install.click()
        expect(qr).to_be_visible()
        expect(panel.locator('#phone-sync-sms-android-panel')).to_contain_text('请停止下载')
        expect(panel.locator('#phone-sync-sms-invite')).to_be_hidden()
        expect(panel.locator('[data-action="sms-pair"]')).to_be_hidden()
        self.assertFalse(self.status['enabled'])
        page.set_viewport_size({"width":390,"height":844})
        self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.status['sms']['android']['downloaded'] = True
        expect(panel.locator('#phone-sync-sms-android-progress')).to_contain_text('装好了吗')
        self.assertFalse(self.status['enabled'] or self.status['sms'].get('pairing'))
        page.locator('[data-sms-os="harmony"]').click()
        self.assertIsNone(qr.get_attribute('src'))
        page.locator('[data-sms-os="android"]').click()
        expect(qr).to_be_visible()
        panel.get_by_role('button', name='关闭安装码').click()
        expect(qr).to_be_hidden()
        self.assertIsNone(qr.get_attribute('src'))
        with page.expect_download() as download:
            panel.get_by_role('button', name='保存到电脑').click()
        self.assertEqual(download.value.suggested_filename, 'Stella 短信助手.apk')
        # Native downloads bypass the mocked transport. serve() checks the staged bytes.
        self.assertEqual(urlsplit(download.value.url).path, "/api/download-center/records/android-lab/file")
        self.assertFalse(self.status['enabled'])
        install.click()
        expect(qr).to_be_visible()
        self.status['sms']['android']['expires_at'] = time.time()-1
        expect(qr).to_be_hidden()
        expect(notice).to_contain_text('安装码已过期')
        install.click()
        expect(qr).to_be_visible()
        install.click()
        expect(connect).to_have_text('已安装，显示自动收件码')
        connect.click()
        expect(panel.locator('#phone-sync-sms-android-connect #phone-sync-sms-invite')).to_be_visible()
        expect(panel.locator('[data-action="sms-pair"]')).to_be_hidden()
        expect(panel.locator('#phone-sync-sms-hint')).to_contain_text('一致，允许自动收件')
        panel.locator('.android-help summary').click()
        expect(panel.locator('.android-help')).to_contain_text('允许受限制的设置')
        expect(panel.locator('.android-help')).to_contain_text('这可能同时允许读取以前的短信')
        self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.assertIsNone(qr.get_attribute('src'))
        self.assertTrue(self.status['sms']['pairing']['automatic'])
        self.assertFalse(self.status['pairing'] or self.writes or errors)
        self.status['sms'].update(pairing=None, devices=[dict(id='fixture', automatic=True, test=1, received=0)])
        expect(panel.locator('#phone-sync-sms-android-ready')).to_be_visible()
        expect(panel.locator('#phone-sync-sms-invite')).to_be_hidden()
        self.assertIsNone(panel.locator('#phone-sync-sms-image').get_attribute('src'))
        expect(panel.locator('[data-action="sms-pair"]')).to_be_visible()

    def test_mac_iphone_opens_real_sms_assistant_without_creating_an_invite(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"darwin", "judicial_message_input":"messages"})
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        expect(page.locator('[data-sms-os="ios"]')).to_have_attribute("aria-pressed", "true")
        panel = page.locator("#phone-sync-sms")
        expect(panel).to_contain_text("不用扫码")
        expect(panel.locator(".btn-primary:visible")).to_have_count(1)
        expect(panel.locator(".btn-primary:visible")).to_have_text("设置自动收件")
        expect(panel.locator('[data-sms-steps="ios"] button:visible')).to_have_count(1)
        expect(panel.locator('[data-action="sms-pair"]')).to_be_hidden()
        expect(panel.locator('#phone-sync-sms-apple-resume')).to_be_hidden()
        self.assertNotIn("Windows", panel.inner_text())
        trial = panel.locator("#phone-sync-sms-trial")
        add = panel.locator('[data-action="sms-apple"]')
        expect(add).to_be_hidden()
        expect(panel.locator("#phone-sync-sms-ios-options")).to_be_hidden()
        trial.locator(":scope > summary").click()
        expect(panel.locator('[data-action="sms-probe"]')).to_be_hidden()
        expect(panel.locator('#phone-sync-sms-ios-limit')).to_contain_text('设置自动收件')
        expect(panel.get_by_role('button', name='扫码连接 iPhone')).to_be_visible()
        expect(panel.locator('[data-action="sms-pair"]')).to_be_visible()
        expect(add).to_be_hidden()
        expect(panel.locator("#phone-sync-sms-ios-options")).to_be_hidden()
        panel.locator('#phone-sync-sms-legacy > summary').click()
        expect(panel.locator("#phone-sync-sms-ios-options")).to_be_visible()
        trial.locator(":scope > summary").click()
        expect(add).to_be_hidden()
        panel.get_by_role("button", name="设置自动收件", exact=True).click()
        expect(page.locator("#settings-modal-overlay")).to_be_hidden()
        assistant = page.frame_locator('.tab-page.active iframe').locator('#jmSetup')
        expect(assistant).to_be_visible()
        expect(assistant).to_contain_text("打开设置")
        self.assertFalse(self.writes)
        self.assertNotIn("shortcut", self.status["sms"])
        self.assertFalse(self.status["enabled"])
        self.assertEqual(errors, [])

    def test_apple_probe_only_reports_delivery_after_check_and_never_opens_pairing(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows", "judicial_message_input":"manual"})
        self.status['sms']['probe_available'] = True
        page.set_viewport_size({"width":390,"height":844})
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        page.locator('[data-sms-os="ios"]').click()
        panel = page.locator('#phone-sync-sms')
        expect(panel.locator('[data-action="sms-apple"]')).to_be_hidden()
        panel.locator('#phone-sync-sms-trial > summary').click()
        panel.get_by_role('button', name='测试连接', exact=True).click()
        card = panel.locator('#phone-sync-sms-shortcut')
        expect(card).to_contain_text('Stella 连接测试')
        expect(card.locator('[data-action="sms-qr-added"]')).to_be_hidden()
        expect(card.locator('[data-action="sms-qr-updated"]')).to_be_hidden()
        expect(card.locator('img')).to_be_visible()
        self.assertTrue(self.status["sms"]["shortcut"]["probe"])
        panel.locator('#phone-sync-sms-ios-options summary').click()
        expect(panel.locator('#phone-sync-sms-probe-help')).to_be_visible()
        expect(panel.locator('#phone-sync-sms-ios-options')).to_contain_text('重新下载也无法解决')
        with page.expect_download() as download:
            panel.get_by_role('button', name='保存到电脑').click()
        self.assertEqual(download.value.suggested_filename, 'Stella 连接测试.shortcut')
        self.status["sms"]["shortcut"]["downloaded"] = True
        expect(card).to_contain_text('扫同一个码')
        expect(card).not_to_contain_text('电脑收到了测试')
        expect(card).to_contain_text('右下角')
        self.assertTrue(card.evaluate("el => el.scrollWidth <= el.clientWidth+1"))
        card.get_by_role('button', name='刷新测试码').click()
        expect(card).to_contain_text('用 iPhone 相机')
        self.assertTrue(self.status["sms"]["shortcut"]["probe"])
        self.status['sms']['shortcut']['expires_at'] = time.time() - 1
        expect(card).to_be_hidden()
        expect(panel.locator('#phone-sync-sms-ios-status')).to_contain_text('测试码已过期')
        panel.get_by_role('button', name='测试连接', exact=True).click()
        expect(card).to_be_visible()
        self.status['sms']['shortcut']['checked'] = True
        expect(card).to_contain_text('电脑收到了测试')
        expect(card).to_contain_text('没有开启自动收件')
        expect(card.locator('img')).to_be_hidden()
        card.get_by_role('button', name='完成').click()
        expect(card).to_be_hidden()
        self.assertFalse(self.status['enabled'] or self.status['sms'].get('pairing') or self.writes)
        self.assertFalse(errors)

    def test_apple_scan_opens_a_readable_mobile_page_before_the_signed_file(self):
        from playwright.sync_api import sync_playwright, expect
        from backend import phone_shortcut as files
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            phone = browser.new_page(viewport={'width': 320, 'height': 680}, is_mobile=True,
                                     has_touch=True, service_workers='block', accept_downloads=True)
            phone.set_default_timeout(5000)
            for repair, name, source in ((True, 'Stella 重新连接', files.REPAIR_FILE),
                                         (False, files.APPLE_NAME, files.APPLE_FILE)):
                ticket = dict(path=files._path(page=True), repair=repair)
                url = 'https://' + HOST + ticket['path']
                calls = []

                def serve(route):
                    req = route.request
                    calls.append(req.url)
                    if req.url == url:
                        result = files._apple_page(ticket)
                    elif req.url == url + '.shortcut':
                        result = files.attachment(apple=True, repair=repair)
                    else:
                        return route.abort()
                    return route.fulfill(body=result.body, headers=dict(result.headers))

                phone.route('**/*', serve)
                phone.goto(url)
                link = phone.get_by_role('link', name='下载「' + name + '」')
                expect(link).to_be_visible()
                expect(link).to_be_in_viewport()
                if not repair:
                    scan = phone.get_by_role('link', name='打开扫码')
                    expect(scan).to_be_in_viewport()
                    self.assertEqual(scan.get_attribute('href'), files.APPLE_SCANNER)
                    self.assertNotIn(ticket['path'], files.APPLE_SCANNER)
                else:
                    expect(phone.get_by_role('link', name='打开收件设置')).to_have_count(0)
                self.assertTrue(phone.evaluate('document.body.scrollWidth <= innerWidth'))
                self.assertEqual(calls, [url])
                with phone.expect_download() as download:
                    link.tap()
                self.assertEqual(download.value.suggested_filename, name + '.shortcut')
                self.assertEqual(download.value.path().read_bytes(), source.read_bytes())
                self.assertEqual(calls, [url, url + '.shortcut'])
                phone.unroute('**/*', serve)
            browser.close()

    def test_apple_mobile_launch_keeps_editor_and_scanner_separate(self):
        from playwright.sync_api import sync_playwright, expect
        from backend import phone_shortcut as files
        from urllib.parse import parse_qs, urlsplit
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            phone = browser.new_page(viewport={'width':320, 'height':680}, is_mobile=True, has_touch=True)
            for _ in range(2):
                ticket = dict(path=files._path(page=True))
                # A rescan navigates to a new ticket. set_content() on the
                # old page retains its scroll offset after opening help.
                url = 'https://' + HOST + ticket['path']
                page = files._apple_page(ticket)
                phone.route(url, lambda route: route.fulfill(body=page.body, headers=dict(page.headers)), times=1)
                phone.goto(url)
                expect(phone.get_by_role('link', name='下载「Stella 司法收件」')).to_be_in_viewport()
                scan = phone.get_by_role('link', name='打开扫码')
                expect(scan).to_be_in_viewport()
                self.assertEqual(scan.get_attribute('href'), files.APPLE_SCANNER)
                self.assertNotIn(ticket['path'], files.APPLE_SCANNER)
                editor = phone.get_by_role('link', name='打开收件设置')
                expect(editor).to_be_visible()
                self.assertEqual(editor.get_attribute('href'), files.APPLE_EDITOR)
                uri = urlsplit(editor.get_attribute('href'))
                self.assertEqual((uri.scheme, uri.netloc, uri.path, uri.fragment),
                                 ('shortcuts', 'open-shortcut', '', ''))
                self.assertEqual(parse_qs(uri.query, keep_blank_values=True), dict(name=[files.APPLE_NAME]))
                self.assertNotIn(ticket['path'], files.APPLE_EDITOR)
                self.assertEqual(phone.locator('a[href^="shortcuts://run-shortcut"]').count(), 1)
                self.assertEqual(phone.locator('a').count(), 3)
                help_box = phone.locator('details').filter(has_text='没打开相机')
                help_box.locator('summary').tap()
                expect(help_box.locator('p').first).to_be_visible()
                expect(help_box).to_contain_text('名字后面有数字也可以')
                expect(help_box).to_contain_text('扫码连接电脑')
                setup = phone.locator('section').filter(has=editor)
                expect(setup).to_contain_text('打开「自动化」')
                expect(setup).to_contain_text('保持「运行前确认」关闭')
                expect(setup).to_contain_text('只会检查含「法」')
                expect(setup).to_contain_text('前 7 项')
                expect(setup).to_contain_text('最后一项是每天补发')
                expect(phone.locator('main')).to_contain_text('沿用已有连接')
                setup.locator('summary').tap()
                expect(setup.locator('details p').first).to_be_visible()
                expect(setup).to_contain_text('卡片中间')
                self.assertTrue(phone.evaluate('document.body.scrollWidth <= innerWidth'))
            phone.set_content(files._apple_page().body.decode())
            expect(phone.locator('a')).to_have_count(0)
            browser.close()

    def test_apple_older_desktop_does_not_advertise_the_new_scanner(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows","judicial_message_input":"manual"})
        self.status['sms'].pop('apple_scanner')
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        page.locator('[data-sms-os="ios"]').click()
        panel = page.locator('#phone-sync-sms')
        expect(panel.locator('#phone-sync-sms-apple-note')).to_contain_text('请重新打开电脑上的 Stella')
        for name in ('apple', 'apple-repair', 'apple-added'):
            expect(panel.locator('[data-action="sms-' + name + '"]')).to_be_hidden()
        self.assertFalse(self.invites or errors)

    def test_apple_window_resume_after_wifi_change_recovers_without_reissuing_a_code(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"darwin", "judicial_message_input":"messages"})
        page.evaluate("Object.defineProperty(document, 'hidden', {configurable:true, value:true})")
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        expect(page.locator('#phone-sync-state')).to_contain_text('回到 Stella')
        page.evaluate("delete document.hidden; window.dispatchEvent(new Event('focus'))")
        panel = page.locator('#phone-sync-sms')
        panel.locator('#phone-sync-sms-trial > summary').click()
        panel.get_by_role('button', name='扫码连接 iPhone').click()
        add = panel.locator('#phone-sync-sms-shortcut')
        expect(add).to_contain_text('扫码打开「Stella 司法收件」')
        page.evaluate("""Object.defineProperty(document, 'hidden', {configurable:true, value:true});
                         document.dispatchEvent(new Event('visibilitychange'))""")
        expect(add).to_be_hidden()
        self.assertIsNone(add.locator('img').get_attribute('src'))
        self.status['sms']['shortcut'] = None
        self.status['addresses'] = ['192.168.2.19']
        page.evaluate("delete document.hidden; window.dispatchEvent(new Event('pageshow'))")
        again = panel.get_by_role('button', name='重新显示添加码')
        expect(again).to_be_visible()
        self.assertIsNone(self.status['sms']['shortcut'])
        again.click()
        expect(add).to_contain_text('扫码打开「Stella 司法收件」')
        self.assertFalse(self.invites or self.writes or errors)

    def test_apple_reinstall_keeps_the_two_codes_and_the_final_check_separate(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"darwin", "judicial_message_input":"messages"})
        page.set_viewport_size({"width":390,"height":844})
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        panel = page.locator('#phone-sync-sms')
        guide = panel.locator('#phone-sync-sms-ios-guide')
        add = panel.locator('#phone-sync-sms-shortcut')
        panel.locator('#phone-sync-sms-trial > summary').click()
        panel.get_by_role('button', name='扫码连接 iPhone').click()
        expect(add).to_contain_text('扫码打开「Stella 司法收件」')
        expect(add.locator('[data-action="sms-qr-updated"]')).to_be_hidden()
        self.assertFalse(self.status['enabled'] or self.invites)
        sms = self.status['sms']
        self.assertTrue(sms['shortcut']['apple'])
        self.assertNotIn('repair', sms['shortcut'])
        expect(add).to_contain_text('隔空投送')
        help_button = add.locator('#phone-sync-sms-download-help > summary')
        expect(add.locator('[data-action="sms-shortcut-file"]')).to_be_hidden()
        expect(add.locator('[data-action="sms-shortcut-refresh"]')).to_be_hidden()
        help_button.click()
        expect(add.get_by_role('button', name='保存到电脑')).to_be_visible()
        with page.expect_response('**/sms-shortcut'):
            add.get_by_role('button', name='换个码再扫').click()
        self.assertNotIn('repair', sms['shortcut'])
        self.assertTrue(sms['shortcut']['using_ip'])
        with page.expect_response('**/sms-shortcut'):
            add.get_by_role('button', name='换个码再扫').click()
        self.assertFalse(sms['shortcut']['using_ip'])
        sms['shortcut']['opened'] = True
        expect(add).to_contain_text('在手机上添加')
        self.assertFalse(self.invites)
        sms['shortcut']['downloaded'] = True
        expect(add).to_contain_text('Safari 的下载箭头')
        sms['shortcut'] = None
        expect(add).to_be_hidden()
        expect(panel.locator('#phone-sync-sms-ios-status')).to_contain_text('旧码已失效')
        panel.get_by_role('button', name='重新显示添加码').click()
        expect(add).to_contain_text('扫码打开「Stella 司法收件」')
        self.assertTrue(sms['shortcut']['apple'])
        self.assertNotIn('repair', sms['shortcut'])
        self.assertFalse(self.invites)
        help_button.click()
        with page.expect_download() as download:
            panel.locator('[data-action="sms-shortcut-file"]').click()
        self.assertEqual(download.value.suggested_filename, 'Stella 司法收件.shortcut')
        add.get_by_role('button', name='显示连接码', exact=True).click()
        expect(add).to_be_hidden()
        expect(guide.locator('img')).to_be_visible()
        expect(guide.locator('.ios-run-card')).to_have_text('Stella 司法收件')
        expect(guide).to_contain_text('点刚添加的指令右上角 ▶')
        self.assertNotIn('Safari', guide.inner_text())
        expect(guide.locator('#phone-sync-sms-run-help')).to_contain_text('打开扫码')
        expect(guide).not_to_contain_text('Stella 重新连接')
        self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth+1"))
        self.assertEqual(self.invites, 1)
        device = dict(apple=True, automatic=True, id='fresh', test=0, received=0, pending_attempt='code-1')
        sms.update(devices=[device], pairing=None)
        expect(guide).to_contain_text('正在等 iPhone 确认')
        expect(guide.locator('img')).to_be_hidden()
        expect(guide).not_to_contain_text('iPhone 已连接')
        device.pop('pending_attempt')
        device.update(confirmed='code-1', test=1, content_ready=True, notice_ready=True)
        expect(guide).to_contain_text('iPhone 已连接')
        guide.get_by_role('button', name='完成', exact=True).click()
        expect(panel.locator('[data-action="sms-apple-repair"]')).to_have_text('显示新连接码')
        self.assertEqual(self.invites, 1)
        panel.get_by_role('button', name='显示新连接码', exact=True).click()
        expect(guide.locator('#phone-sync-sms-step-code')).to_be_visible()
        expect(guide).not_to_contain_text('iPhone 已连接')
        expect(add).to_be_hidden()
        self.assertEqual(self.invites, 2)
        guide.locator('#phone-sync-sms-repair-help summary').click()
        expect(guide).to_contain_text('删了或留着都可以')
        guide.get_by_role('button', name='重新扫码连接').click()
        expect(add).to_be_visible()
        self.assertEqual(self.closes[-1], {'attempt':'code-2', 'apple':True})
        self.assertEqual(self.invites, 2)
        self.assertEqual(sms['devices'], [device])
        self.assertFalse(errors)

    def test_repair_from_failed_scan_closes_only_the_current_invite(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows","judicial_message_input":"manual"})
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        page.locator('[data-sms-os="ios"]').click()
        panel = page.locator('#phone-sync-sms')
        guide = panel.locator('#phone-sync-sms-ios-guide')
        expect(panel.locator('#phone-sync-sms-apple-resume button:visible')).to_have_count(1)
        panel.get_by_role('button', name='扫码连接 iPhone').click()
        panel.get_by_role('button', name='显示连接码', exact=True).click()
        expect(guide.locator('#phone-sync-sms-step-title')).to_have_text('点刚添加的指令右上角 ▶')
        expect(guide).to_contain_text('无法与 SSH 服务器连接')
        guide.locator('#phone-sync-sms-repair-help summary').click()
        expect(guide).to_contain_text('不用改设置')
        expect(guide).not_to_contain_text('打开设置')
        guide.get_by_role('button', name='重新扫码连接').click()
        expect(panel.locator('#phone-sync-sms-shortcut')).to_contain_text('Stella 司法收件')
        self.assertEqual(self.closes, [{'attempt':'code-1', 'apple':True}])
        self.assertIsNone(self.status['sms']['pairing'])
        panel.get_by_role('button', name='关闭添加码').click()
        panel.locator('#phone-sync-sms-trial > summary').click()
        panel.locator('#phone-sync-sms-legacy > summary').click()
        panel.get_by_role('button', name='已添加「Stella 司法收件」，直接扫码').click()
        expect(guide.locator('#phone-sync-sms-step-title')).to_have_text('用「Stella 司法收件」扫这个码')
        expect(guide.locator('#phone-sync-sms-step-text')).to_contain_text('扫码连接电脑')
        expect(guide.locator('#phone-sync-sms-trouble')).to_be_hidden()
        expect(guide.locator('.ios-run-card')).to_have_text('Stella 司法收件')
        self.assertFalse(errors)

    def test_apple_native_guide_is_distinct_and_waits_for_the_same_attempt(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows", "judicial_message_input":"manual"})
        page.set_viewport_size({"width":390,"height":844})
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        page.locator('[data-sms-os="ios"]').click()
        panel = page.locator('#phone-sync-sms')
        expect(panel.locator('[data-action="sms-start"]')).to_be_hidden()
        expect(panel.locator('[data-action="sms-probe"]')).to_be_hidden()
        expect(panel.locator('[data-sms-steps="ios"] button:visible')).to_have_count(1)
        expect(panel.locator('[data-sms-steps="ios"] button:visible')).to_have_text('扫码连接 iPhone')
        expect(panel.locator('[data-action="sms-pair"]')).to_be_hidden()
        panel.locator('#phone-sync-sms-trial > summary').click()
        expect(panel.locator('#phone-sync-sms-ios-limit')).to_contain_text('不用更改手机设置')
        expect(panel.locator('#phone-sync-sms-ios-options')).to_be_hidden()
        panel.locator('#phone-sync-sms-legacy > summary').click()
        expect(panel.locator('#phone-sync-sms-trial')).to_contain_text('允许运行脚本')
        expect(panel.locator('#phone-sync-sms-trial')).to_contain_text('按内容收件，不限发件号码')
        expect(panel.locator('#phone-sync-sms-trial')).to_contain_text('其他快捷指令')
        panel.locator('[data-action="sms-apple"]').click()
        add = panel.locator('#phone-sync-sms-shortcut')
        expect(add).to_contain_text('Stella 司法收件')
        self.assertFalse(self.status['enabled'])
        expect(add).not_to_contain_text('文件夹')
        expect(add.locator('[data-action="sms-qr-updated"]')).to_be_hidden()
        add.get_by_role('button',name='显示连接码', exact=True).click()
        guide = panel.locator('#phone-sync-sms-ios-guide')
        examples = guide.locator('#phone-sync-sms-run-examples')
        expect(examples).to_be_hidden()
        guide.locator('#phone-sync-sms-run-help summary').click()
        expect(examples).to_be_visible()
        expect(examples).to_contain_text('右上角')
        expect(examples).to_contain_text('右下角')
        expect(guide).not_to_contain_text('卡片中间')
        expect(guide).not_to_contain_text('我的 iPhone')
        expect(guide).not_to_contain_text('文件夹')
        expect(guide.locator('img')).to_be_visible()
        script_help = guide.locator('#phone-sync-sms-script-help')
        script_help.locator('summary').click()
        expect(script_help).not_to_contain_text('打开设置')
        expect(script_help).to_contain_text('允许运行脚本')
        expect(script_help).to_contain_text('脚本操作已停用')
        expect(script_help).to_contain_text('电脑密码')
        guide.get_by_text('手机问是否信任这台电脑？').click()
        expect(guide).to_contain_text('SHA256:')
        self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth+1"))
        d = dict(apple=True, automatic=True, id='new', test=1,confirmed='other',received=0)
        old = dict(iphone=True, automatic=True,id='other',test=1,confirmed='code-1',received=0)
        self.status['sms'].update(devices=[d,old],pairing=None)
        expect(guide.locator('img')).to_be_hidden()
        expect(examples).to_be_hidden()
        expect(script_help).to_be_hidden()
        expect(guide).to_contain_text('还没有收到手机确认')
        guide.get_by_role('button',name='刷新连接码').click()
        expect(guide.locator('img')).to_be_visible()
        expect(script_help).to_have_js_property('open',False)
        self.assertFalse(self.status['sms'].get('shortcut'))
        d['confirmed']='code-1'
        self.status['sms']['pairing']['expires_at'] = time.time()-1
        expect(guide.locator('img')).to_be_hidden()
        expect(guide).to_contain_text('还没有收到手机确认')
        d.update(confirmed='code-2', content_ready=True, notice_ready=True)
        expect(guide).to_contain_text('iPhone 已连接')
        expect(script_help).to_be_hidden()
        expect(guide).to_contain_text('点蓝色 ❯ 展开')
        example = guide.locator('#phone-sync-sms-switch-example')
        expect(example).to_be_visible()
        expect(example.locator('div')).to_have_text(['自动化打开', '运行前确认关闭'])
        expect(example.locator('button, input, [role=switch]')).to_have_count(0)
        expect(guide).to_contain_text('只会检查含「法」')
        expect(guide).to_contain_text('可能漏收仲裁')
        expect(guide).to_contain_text('前 7 项')
        expect(guide).not_to_contain_text('立即运行')
        expect(guide).not_to_contain_text('已开启自动收件')
        expect(guide.get_by_role('button', name='测试锁屏收件')).to_have_count(0)
        expect(guide).not_to_contain_text('已收到司法通知')
        help_panel = panel.locator('#phone-sync-sms-automation')
        help_panel.locator('summary').click()
        expect(help_panel).to_contain_text('前 7 项')
        expect(help_panel).to_contain_text('蓝色')
        expect(help_panel).to_contain_text('锁定时允许运行')
        expect(help_panel).to_contain_text('「信息包含 法」')
        expect(help_panel).to_contain_text('「法」「仲裁」「债」「平台」「审判流程」「12368」「号」')
        expect(help_panel).to_contain_text('第一项写着「法院」')
        expect(help_panel).to_contain_text('无需选发件人')
        expect(help_panel).to_contain_text('仲裁')
        expect(help_panel).to_contain_text('债权人会议')
        expect(help_panel).to_contain_text('10:00')
        expect(help_panel).to_contain_text('可能漏收')
        expect(help_panel).not_to_contain_text('立即运行')
        d['delivered_at'] = time.time()
        # After confirmation the normal status poll slows to eight seconds.
        expect(guide).to_contain_text('新短信已送达', timeout=12000)
        expect(guide).not_to_contain_text('打开收件设置')
        expect(example).to_be_hidden()
        guide.get_by_role('button',name='完成',exact=True).click()
        expect(panel.locator('#phone-sync-sms-apple-note')).to_contain_text('新短信已送达')
        help_panel.get_by_role('button', name='更新收件指令').click()
        expect(add).to_contain_text('不用解绑')
        add.get_by_role('button', name='沿用已有连接', exact=True).click()
        expect(guide).to_contain_text('正在等手机再次确认')
        expect(guide.locator('img')).to_be_hidden()
        self.assertEqual(self.status['sms']['devices'], [d, old])
        self.assertEqual(self.invites, 2)
        self.assertFalse(self.writes)
        self.assertFalse(errors)

    def test_apple_pair_interruption_and_saved_connection_do_not_replace_the_invitation(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"darwin", "judicial_message_input":"messages"})
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        panel = page.locator('#phone-sync-sms')
        guide = panel.locator('#phone-sync-sms-ios-guide')
        start = panel.locator('[data-action="sms-apple-added"]')
        panel.locator('#phone-sync-sms-trial > summary').click()
        expect(start).to_be_hidden()
        self.assertFalse(self.status['enabled'])
        panel.get_by_role('button', name='扫码连接 iPhone').click()
        panel.get_by_role('button', name='显示连接码', exact=True).click()
        expect(guide.locator('img')).to_be_visible()
        sms = self.status['sms']
        ticket = sms['pairing']
        phone = dict(apple=True, automatic=True, id='first', test=0, received=0,
                     pending_attempt=ticket['attempt'],fingerprint=ticket['fingerprint'])
        sms.update(devices=[phone], pairing=None)
        expect(guide).to_contain_text('已收到扫码')
        expect(guide.locator('img')).to_be_hidden()
        expect(guide.get_by_role('button', name='刷新连接码')).to_be_hidden()
        guide.get_by_text('手机问是否信任这台电脑？').click()
        expect(guide).to_contain_text(ticket['fingerprint'])
        guide.get_by_role('button', name='退出引导').click()
        expect(start).to_have_text('继续连接')
        start.click()
        expect(guide).to_contain_text('检查连接并补发')
        expect(guide.locator('img')).to_be_hidden()
        phone.update(confirmed=phone.pop('pending_attempt'), test=100)
        phone.pop('fingerprint')
        expect(guide).to_contain_text('这次运行的是旧指令')
        guide.get_by_role('button', name='完成').click()
        expect(start).to_have_text('检查连接')
        expect(panel.locator('#phone-sync-sms-apple-note')).to_contain_text('旧版只收 12368')
        # Installing a newer file must reuse the saved grant. Never create a
        # new invitation or report a connection based on an old confirmation.
        panel.locator('#phone-sync-sms-legacy > summary').click()
        download = panel.locator('[data-action="sms-apple"]')
        update = panel.get_by_role('button', name='更新收件指令', exact=True)
        update.click()
        card = panel.locator('#phone-sync-sms-shortcut')
        expect(card).to_contain_text('不用解绑')
        expect(card.get_by_role('button', name='显示连接码', exact=True)).to_be_visible()
        card.get_by_role('button', name='沿用已有连接').click()
        expect(guide).to_contain_text('正在等手机再次确认')
        expect(guide.locator('img')).to_be_hidden()
        self.assertIsNone(sms['shortcut'])
        self.assertEqual(self.invites, 1)
        phone.update(test=102, content_ready=True, notice_ready=True)
        expect(guide).to_contain_text('iPhone 已连接')
        guide.get_by_role('button', name='完成').click()
        expect(update).to_be_hidden()
        expect(panel.locator('#phone-sync-sms-apple-note')).to_contain_text('正在等第一条')
        # The list still shows 102. The status call made by the button must
        # treat the unseen confirmation at 105 as the baseline, not success.
        phone['test'] = 105
        start.click()
        expect(guide).to_contain_text('不用扫码')
        expect(guide.locator('img')).to_be_hidden()
        sms['devices'].append(dict(apple=True,id='other',test=110,received=120,confirmed='other'))
        sms['apple_error'] = True
        guide.get_by_role('button',name='重试接收').click()
        expect(guide).to_contain_text('正在等手机再次确认')
        phone['test'] = 130
        expect(guide).to_contain_text('iPhone 已连接')
        guide.get_by_role('button', name='完成').click()
        expect(start).to_have_text('选择手机')
        download.click()
        card.get_by_role('button', name='沿用连接，选择手机').click()
        expect(panel.locator('[data-apple-check]').first).to_be_focused()
        expect(guide).to_be_hidden()
        start.click()
        expect(panel.locator('[data-apple-check]').first).to_be_focused()
        rows = panel.locator('#phone-sync-sms-list p')
        expect(rows.first).to_contain_text('等待第一条司法短信')
        expect(rows.last).to_contain_text('上次收件')
        self.assertEqual(self.invites, 1)
        self.assertFalse(self.closes or self.writes or errors)

    def test_apple_waits_for_inbox_rows_not_checks_or_existing_trial(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows", "judicial_message_input":"manual"})
        page.set_viewport_size({"width":390, "height":844})
        phone = dict(apple=True, id='first', test=100, received=50, content_ready=True, trial_ready=True,
                     trial=dict(code='9999', expires_at=time.time()+500, arrived=42))
        self.status.update(enabled=True, running=True, ip='192.168.1.8',url='https://192.168.1.8:18867')
        self.status['sms']['devices'] = [phone]
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        page.locator('[data-sms-os="ios"]').click()
        panel = page.locator('#phone-sync-sms')
        expect(panel.get_by_role('button', name='更新收件指令')).to_be_visible()
        expect(panel.locator('[data-action="sms-apple-test"]')).to_have_count(0)
        panel.get_by_role('button', name='检查连接').click()
        guide = panel.locator('#phone-sync-sms-ios-guide')
        expect(guide).to_contain_text('正在等手机再次确认')
        phone.update(test=105, notice_ready=True)
        expect(guide).to_contain_text('iPhone 已连接')
        guide.get_by_role('button', name='完成').click()
        status = panel.locator('#phone-sync-sms-apple-note')
        expect(status).to_contain_text('正在等第一条司法短信')
        expect(status).not_to_contain_text('已送达')
        self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth+1"))
        phone.update(received=106, retried_at=106)
        expect(status).to_contain_text('待发短信已补发', timeout=12000)
        expect(status).not_to_contain_text('新短信已送达')
        phone.update(received=109, delivered_at=109)
        expect(status).to_contain_text('新短信已送达', timeout=12000)
        expect(status).to_contain_text('案件系统 → 司法短信')
        self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth+1"))
        self.assertFalse(self.invites or self.writes or errors)

    def test_apple_switch_guide_uses_only_local_counts_and_never_treats_a_hint_as_delivery(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows", "judicial_message_input":"manual"})
        phone = dict(apple=True, id='first', test=42, received=0, content_ready=True, notice_ready=True)
        self.status.update(enabled=True, running=True, ip='192.168.1.8',url='https://192.168.1.8:18867')
        self.status['sms']['devices'] = [phone]
        requests = []
        delayed = []
        plan = dict(total=43, matched=43, positions=[2])
        def answer(route):
            requests.append(route.request.method)
            self.assertEqual(route.request.headers.get('x-stella-desktop'), '1')
            if len(requests) == 1:
                return delayed.append(route)
            return route.fulfill(json=plan)
        page.route('**/judicial-messages/setup/iphone-switches', answer)
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        expect(page.locator('[data-sms-os="ios"]')).to_have_attribute("aria-pressed", "true")
        panel = page.locator('#phone-sync-sms')
        tips = panel.locator('#phone-sync-sms-automation > summary')
        expect(tips).to_be_visible()
        self.assertFalse(requests)
        with page.expect_request('**/judicial-messages/setup/iphone-switches'):
            tips.click()
        box = panel.locator('#phone-sync-sms-switch-guide')
        expect(box).to_contain_text('正在')
        # A placeholder for the wrong word is a real instruction to a user.
        self.assertFalse(box.locator('#phone-sync-sms-switch-example').is_visible())
        delayed.pop().fulfill(json=plan)
        expect(box).to_contain_text('先开这一栏')
        expect(box).to_contain_text('第 2 栏「仲裁」')
        expect(box).to_contain_text('43 条旧短信')
        expect(box.locator('#phone-sync-sms-switch-word')).to_have_text('仲裁')
        expect(box).to_contain_text('新短信可能用别的词')
        expect(panel).not_to_contain_text('已开启自动收件')
        expect(panel.locator('#phone-sync-sms-apple-note')).to_contain_text('正在等第一条')
        tips.click()
        expect(box).to_be_hidden()
        plan.update(matched=41, positions=[])
        tips.click()
        expect(box).to_contain_text('有 2 条不含这些词')
        expect(box).to_contain_text('前 7 项')
        expect(box).not_to_contain_text('先开这一栏')
        tips.click()
        expect(box).to_be_hidden()
        plan.update(total=0, matched=0, positions=[])
        tips.click()
        expect(box).to_contain_text('先开第 1 栏「法」')
        expect(box).to_contain_text('还没有可对照的旧短信')
        expect(box).to_contain_text('可能漏收仲裁')
        expect(box.locator('#phone-sync-sms-switch-word')).to_have_text('法')
        page.locator('[data-sms-os="android"]').click()
        expect(box).to_be_hidden()
        expect(page.locator('[data-sms-steps="android"]')).to_be_visible()
        self.assertEqual(requests, ['GET','GET','GET'])
        self.assertFalse(self.writes or self.invites or errors)

    def test_apple_confirmation_follows_network_and_pause_without_repairing(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform": "windows", "judicial_message_input": "manual"})
        phone = dict(apple=True, id='paired', test=10, received=0, content_ready=True, notice_ready=True)
        self.status.update(enabled=True, running=True, ip='192.168.1.8', url='https://192.168.1.8:18867')
        self.status['sms']['devices'] = [phone]
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        panel = page.locator('#phone-sync-sms')
        guide = panel.locator('#phone-sync-sms-ios-guide')
        title = guide.locator('#phone-sync-sms-step-title')
        panel.get_by_role('button', name='检查连接', exact=True).click()
        expect(guide).to_contain_text('正在等手机再次确认')
        phone.update(test=20)
        expect(title).to_have_text('iPhone 已连接')

        def resume(**status):
            self.status.update(**status)
            with page.expect_response('**/api/phone-sync/status'):
                page.evaluate("""Object.defineProperty(document, 'hidden', {configurable:true, value:true});
                    document.dispatchEvent(new Event('visibilitychange'));
                    delete document.hidden; window.dispatchEvent(new Event('pageshow'))""")

        resume(addresses=[], running=False)
        expect(title).to_contain_text('等待网络', timeout=1500)
        expect(guide.locator('#phone-sync-sms-switch-guide')).to_be_hidden()
        resume(addresses=['192.168.2.19'], enabled=False)
        expect(title).to_contain_text('已暂停')
        resume(enabled=True, running=True, ip='192.168.2.19', url='https://192.168.2.19:18867')
        expect(title).to_contain_text('已配对')
        expect(guide).not_to_contain_text('iPhone 已连接')
        expect(guide).to_contain_text('连回原来的 Wi-Fi')
        expect(guide).to_contain_text('检查连接并补发')
        expect(guide.locator('#phone-sync-sms-switch-guide')).to_be_visible()
        self.status['sms']['apple_error'] = True
        resume()
        expect(title).to_contain_text('暂时无法接收')
        guide.get_by_role('button', name='重试接收').click()
        expect(title).to_contain_text('已配对')
        self.assertNotIn('apple_error', self.status['sms'])
        self.status_unavailable = True
        resume()
        expect(title).to_contain_text('暂时无法确认')
        expect(guide.locator('#phone-sync-sms-switch-guide')).to_be_hidden()
        self.status_unavailable = False
        phone.update(test=21)
        resume()
        expect(title).to_have_text('iPhone 已连接')
        expect(guide).not_to_contain_text('连回原来的 Wi-Fi')
        expect(guide).not_to_contain_text('新短信已送达')
        phone.update(received=22, delivered_at=22)
        resume()
        expect(guide).to_contain_text('新短信已送达')
        expect(guide.locator('#phone-sync-sms-switch-guide')).to_be_hidden()
        self.assertFalse(self.invites or self.closes or self.writes or errors)

    def test_apple_displays_only_the_selected_devices_own_receipts(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"darwin", "judicial_message_input":"messages"})
        first = dict(apple=True, id='first', test=42, received=0, content_ready=True, notice_ready=True)
        second = dict(first, id='other', received=50, delivered_at=50)
        self.status.update(enabled=True, running=True, ip='192.168.1.8',url='https://192.168.1.8:18867')
        self.status['sms']['devices'] = [first, second]
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        rows = page.locator('#phone-sync-sms-list p')
        expect(rows.first).to_contain_text('等待第一条司法短信')
        expect(rows.first).not_to_contain_text('已送达')
        expect(rows.last).to_contain_text('新短信已送达')
        self.assertFalse(self.invites or self.writes or errors)

    def test_apple_new_code_only_on_explicit_rescan_and_scoped_exit(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows", "judicial_message_input":"manual"})
        page.set_viewport_size({"width":390,"height":844})
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        page.locator('[data-sms-os="ios"]').click()
        panel = page.locator('#phone-sync-sms')
        guide = panel.locator('#phone-sync-sms-ios-guide')
        panel.get_by_role('button', name='扫码连接 iPhone').click()
        panel.get_by_role('button', name='显示连接码', exact=True).click()
        expect(guide.locator('img')).to_be_visible()
        sms = self.status['sms']
        self.status_unavailable = True
        expect(guide.locator('#phone-sync-sms-step-title')).to_contain_text('暂时无法确认')
        expect(guide.locator('img')).to_be_hidden()
        expect(guide.locator('#phone-sync-sms-verify-code')).to_be_empty()
        self.status_unavailable = False
        expect(guide.locator('img')).to_be_visible()
        expect(guide.locator('#phone-sync-sms-verify-code')).to_contain_text('SHA256:')
        self.assertEqual(self.invites, 1)
        sms.update(devices=[dict(apple=True, id='first',test=0,received=0,pending_attempt='code-1')],pairing=None)
        guide.locator('#phone-sync-sms-rescan summary').click()
        guide.get_by_role('button', name='显示新连接码').click()
        expect(guide.locator('img')).to_be_visible()
        self.assertEqual(self.invites, 2)
        guide.get_by_role('button', name='退出引导').click()
        expect(guide).to_be_hidden()
        page.wait_for_function("!document.querySelector('#settings-section-phone-sync').hasAttribute('aria-busy')")
        self.assertEqual(self.closes, [dict(attempt='code-2', apple=True)])
        self.assertIsNone(sms['pairing'])
        self.assertEqual(len(sms['devices']), 1)
        self.assertFalse(self.writes or errors)

    def test_iphone_guide_waits_for_this_pairing_before_automation(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows", "judicial_message_input":"manual"})
        page.set_viewport_size({"width":390,"height":844})
        page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]").click()
        page.locator('[data-sms-os="ios"]').click()
        panel = page.locator("#phone-sync-sms")
        guide = panel.locator("#phone-sync-sms-ios-guide")
        title = guide.locator('h4')
        image = guide.locator('img')
        panel.locator('#phone-sync-sms-trial > summary').click()
        panel.locator('#phone-sync-sms-older > summary').click()
        panel.get_by_role("button",name="已添加「Stella 法院短信」").click()
        self.assertFalse(self.status['enabled'])
        guide.get_by_role("button",name="显示连接码").click()
        expect(image).to_be_visible()
        expect(title).to_contain_text("扫码")
        self.assertTrue(self.status["sms"]["pairing"]["iphone"])
        expect(panel.locator('#phone-sync-sms-image')).to_be_hidden()
        guide.locator("#phone-sync-sms-trouble > summary").click()
        expect(guide).to_contain_text("右下角")
        expect(guide.locator('#phone-sync-sms-run-examples')).to_be_hidden()
        expect(guide.locator('#phone-sync-sms-script-help')).to_be_hidden()
        device = dict(iphone=True, automatic=True, id="synthetic", confirmed="older", test=1, received=0)
        self.status["sms"].update(devices=[device],pairing=None)
        expect(image).to_be_hidden()
        expect(guide).to_contain_text("还没有收到手机确认")
        expect(title).to_contain_text("扫码")
        device.update(confirmed="synthetic-attempt")
        advance = guide.locator('[data-action="sms-next"]')
        expect(title).to_contain_text("电脑已收到连接确认")
        advance.click()
        advance.click()
        expect(title).to_contain_text("选择「信息」")
        guide.get_by_role("button",name="上一步").click()
        for stage in ('自动化','选择「信息」','12368','立即运行','Stella 法院短信','时间','每天自动补发','收件结果'):
            expect(title).to_contain_text(stage)
            expect(guide.locator(".btn-primary:visible")).to_have_count(1)
            self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth"))
            advance.click()
        expect(guide).to_be_hidden()
        expect(panel).to_contain_text("尚未收到司法短信")
        device.update(received=int(time.time()))
        expect(panel).to_contain_text("已收到 iPhone 投递的司法短信", timeout=12000)
        self.assertEqual(errors, [])

    def test_phone_sync_before_backup_and_reachable_from_search(self):
        from playwright.sync_api import expect
        page, errors = self.workspace({"platform":"windows", "judicial_message_input":"manual"})
        phone = page.locator(".settings-sidebar > .settings-nav-item[data-settings-section=phone-sync]")
        switch = page.locator("#phone-sync-switch")

        def check_panel():
            expect(phone).to_have_attribute("aria-current", "page")
            expect(switch).to_be_visible()
            expect(switch).to_be_enabled()
            expect(switch).to_have_attribute("aria-checked", "false")
            expect(page.locator("#phone-sync-state")).to_have_text("开启手机同步")
            expect(page.locator("#phone-sync-error")).to_be_empty()

        expect(phone).to_have_text("手机同步")
        expect(page.locator(".settings-nav-item[data-settings-section=phone-sync] + "
                            ".settings-nav-item[data-settings-section=backup]")).to_be_visible()
        page.locator(".settings-nav-item[data-settings-section=workspace]").click()
        expect(page.locator("#settings-section-offline-cache")).to_be_visible()
        expect(page.locator("[data-settings-group=workspace] #phone-sync-switch")).to_have_count(0)
        expect(switch).to_be_hidden()

        phone.click()
        check_panel()
        expect(page.locator("#settings-group-intro-phone-sync")).to_contain_text("电脑连接手机热点")
        expect(page.locator("#phone-sync-note")).to_contain_text("授权后")
        duration = page.get_by_role("group", name="设备授权期限")
        expect(duration.get_by_text("永久")).to_have_attribute("aria-pressed", "true")
        duration.get_by_text("360 天").click()
        expect(duration.get_by_text("360 天")).to_have_attribute("aria-pressed", "true")
        self.assertFalse(self.status["enabled"])
        page.locator(".settings-nav-item[data-settings-section=backup]").click()
        expect(page.locator("#settings-section-backup")).to_be_visible()
        expect(switch).to_be_hidden()

        page.locator("#settings-search").fill("手机同步")
        page.locator("#settings-search-results button").filter(has_text="手机同步").first.click()
        check_panel()
        page.locator(".settings-nav-item[data-settings-section=backup]").click()
        self.status.update(enabled=True, addresses=[], ip="192.168.1.8",
                           devices=[{"id": "abc", "name": "iPhone · Safari", "created_at": 1, "last_seen": 2}])
        phone.click()
        expect(page.locator("#phone-sync-state")).to_have_text("等待网络连接")
        page.locator('[data-sms-os="ios"]').click()
        expect(page.locator('[data-action="sms-shortcut"]')).to_be_disabled()
        expect(page.locator('#phone-sync-sms-ios-options')).to_be_hidden()
        page.locator('#phone-sync-sms-trial > summary').click()
        page.locator('#phone-sync-sms-older > summary').click()
        expect(page.locator('[data-action="sms-shortcut-file"]')).to_be_enabled()
        expect(page.locator('#phone-sync-sms-state')).to_contain_text("可先保存到电脑")
        page.locator('#phone-sync-sms-older > summary').click()
        page.locator('[data-sms-os="android"]').click()
        expect(page.locator("#phone-sync-list")).to_contain_text("iPhone · Safari")
        expect(page.locator("#phone-sync-count")).to_have_text("1")
        expect(page.locator("#phone-sync-list time")).to_be_visible()
        expect(duration.get_by_text("360 天")).to_have_attribute("aria-pressed", "true")
        duration.get_by_text("90 天").click()
        expect(page.locator("#phone-sync-list")).to_contain_text("到期")
        duration.get_by_text("永久").click()
        expect(page.locator("#phone-sync-list")).not_to_contain_text("到期")
        expect(page.get_by_role("button", name="解除授权")).to_be_visible()
        expect(page.locator("#phone-sync-pair")).to_be_hidden()
        self.status.update(running=True, addresses=["192.168.1.9"], ip="192.168.1.9",
                           url="https://work-mac.local:18867", hostname="work-mac.local", fingerprint="AA:AA")
        page.get_by_role("button", name="重新检查", exact=True).click()
        expect(page.locator("#phone-sync-state")).to_have_text("手机同步已开启")
        expect(page.locator("#phone-sync-url")).to_have_text("https://work-mac.local:18867")
        expect(page.locator("#phone-sync-url")).to_be_hidden()
        expect(page.get_by_role("button", name="扫码连接手机")).to_be_visible()
        expect(page.locator("#phone-sync-visual")).to_be_visible()
        expect(page.locator("#phone-sync-pair")).to_be_hidden()
        expect(page.locator("#phone-sync-error")).to_be_empty()
        page.locator("#phone-sync-help summary").click()
        page.locator('[data-action="ip-pair"]').click()
        expect(page.locator("#phone-sync-pair")).to_be_visible()
        expect(page.locator("#phone-sync-visual")).to_be_hidden()
        expect(page.locator("#phone-sync-instructions")).to_be_visible()
        expect(page.get_by_role("button", name="改用电脑名称扫码")).to_be_visible()
        page.locator("#phone-sync-cert summary").press("Enter")
        expect(page.locator("#phone-sync-url")).to_be_visible()
        expect(page.locator("#phone-sync-url")).to_have_text("https://192.168.1.9:18867")
        fingerprint = page.locator("#phone-sync-fingerprint")
        self.assertEqual(fingerprint.text_content(), FINGERPRINT)
        expect(page.locator("#phone-sync-fallback")).to_be_hidden()
        section = page.locator("#settings-section-phone-sync")
        for width in (1280, 768, 390):
            page.set_viewport_size({"width": width, "height": 844})
            self.assertTrue(duration.evaluate("el => el.scrollWidth <= el.clientWidth"), width)
            expect(fingerprint).to_be_visible()
            self.assertTrue(section.evaluate("el => el.scrollWidth <= el.clientWidth"), width)
            self.assertTrue(fingerprint.evaluate("el => el.scrollWidth <= el.clientWidth"), width)
        expect(page.locator("#phone-sync-image")).to_be_visible()
        page.get_by_role("button", name="改用电脑名称扫码").click()
        expect(page.locator("#phone-sync-url")).to_have_text("https://work-mac.local:18867")
        expect(page.get_by_role("button", name="刷新二维码")).to_be_visible()
        page.locator("#phone-sync-cert summary").press("Enter")
        expect(fingerprint).to_be_hidden()
        page.locator('[data-sms-os="ios"]').click()
        ios_steps = page.locator('[data-sms-steps="ios"]')
        expect(ios_steps).to_contain_text('让 iPhone 和电脑连上同一个 Wi-Fi')
        expect(page.locator('[data-action="sms-mac"]')).to_be_hidden()
        self.assertNotIn("STELLA-", ios_steps.inner_text())
        self.assertNotIn("文件夹", ios_steps.inner_text())
        expect(ios_steps.locator('#phone-sync-sms-trial')).to_have_js_property('open', True)
        ios_steps.locator('#phone-sync-sms-older > summary').click()
        ios_steps.locator('.ios-intro summary').click()
        expect(ios_steps).to_contain_text("只能在手机上测试")
        self.assertNotIn('打开同步助手', ios_steps.inner_text())
        ios_steps.locator('.ios-intro summary').click()
        expect(ios_steps).to_contain_text('快捷指令')
        expect(page.locator('[data-action="sms-auto"]')).to_be_hidden()
        expect(page.locator('[data-action="sms-pair"]')).to_be_visible()
        shortcut = page.locator('#phone-sync-sms-shortcut')
        image = page.locator('#phone-sync-sms-shortcut-image')
        expect(shortcut).to_be_hidden()
        self.assertNotIn("shortcut", self.status["sms"])
        ios_steps.locator('#phone-sync-sms-ios-options summary').click()
        with page.expect_download() as download:
            ios_steps.get_by_role("button", name="保存到电脑").click()
        self.assertEqual(download.value.suggested_filename, "Stella 法院短信.shortcut")
        # This fixture intercepts fetches only. Check the staged bytes in serve()
        # and the requested native download destination without a server on HOST.
        self.assertEqual(urlsplit(download.value.url).path, "/api/download-center/records/shortcut-lab/file")
        self.assertNotIn("shortcut", self.status["sms"])
        ios_steps.get_by_role("button", name="连接 iPhone", exact=True).click()
        expect(ios_steps.locator('#phone-sync-sms-step-title')).to_contain_text("安装 Scriptable")
        expect(ios_steps.locator('#phone-sync-sms-step-code')).to_be_visible()
        self.missing_encoder = True
        ios_steps.get_by_role("button", name="装好了，下一步").click()
        expect(ios_steps).to_contain_text("二维码组件不可用")
        expect(shortcut).to_be_hidden()
        self.missing_encoder = False
        ios_steps.get_by_role("button", name="装好了，下一步").click()
        expect(shortcut).to_be_visible()
        expect(ios_steps).not_to_contain_text("二维码组件不可用")
        expect(shortcut).to_contain_text("秒后失效")
        expect(page.locator('#phone-sync-image')).to_be_hidden()
        self.status["sms"]["shortcut"]["downloaded"] = True
        expect(shortcut).to_contain_text("在 iPhone 上点「添加快捷指令」")
        expect(shortcut).not_to_contain_text("同步成功")
        shortcut.get_by_role("button", name="我已添加").click()
        guide = page.locator("#phone-sync-sms-ios-guide")
        expect(guide).to_be_visible()
        expect(image).to_be_hidden()
        expect(page.locator("#phone-sync-image")).to_be_hidden()
        expect(guide).to_contain_text("准备连接这台电脑")
        expect(guide).not_to_contain_text("STELLA-")
        expect(guide).not_to_contain_text("文件夹")
        guide.get_by_role("button", name="退出引导").click()
        expect(guide).to_be_hidden()
        ios_steps.get_by_role("button", name="连接 iPhone", exact=True).click()
        ios_steps.get_by_role("button", name="装好了，下一步").click()
        expect(shortcut).to_be_visible()
        self.assertTrue(section.evaluate("el => el.scrollWidth <= el.clientWidth"))
        page.locator('[data-sms-os="harmony"]').click()
        self.assertIsNone(image.get_attribute("src"))
        page.locator('[data-sms-os="ios"]').click()
        shortcut.get_by_role("button", name="关闭添加码").click()
        expect(shortcut).to_be_hidden()
        self.assertIsNone(image.get_attribute("src"))
        expect(page.locator('#phone-sync-image')).to_be_visible()
        ios_steps.get_by_role("button", name="连接 iPhone", exact=True).click()
        ios_steps.get_by_role("button", name="装好了，下一步").click()
        expect(shortcut).to_be_visible()
        self.status["sms"]["shortcut"]["expires_at"] = time.time()-1
        expect(shortcut).to_be_hidden()
        self.assertIsNone(image.get_attribute("src"))
        page.locator('[data-sms-os="harmony"]').click()
        expect(page.locator('[data-action="sms-auto"]')).to_be_hidden()
        expect(page.locator('[data-sms-steps="harmony"]')).to_contain_text('尚未支持自动收件')
        page.locator('[data-sms-os="android"]').click()
        expect(page.locator('[data-sms-steps="android"]')).to_be_visible()
        expect(page.locator('[data-sms-steps="android"]')).to_contain_text("开启自动补漏")
        expect(page.locator(".sms-privacy")).to_contain_text("按内容识别各号码")
        expect(page.locator(".sms-privacy")).not_to_contain_text("12368")
        page.locator(".android-help summary").click()
        expect(page.get_by_text("没看到授权按钮", exact=True)).to_be_visible()
        self.assertTrue(section.evaluate("el => el.scrollWidth <= el.clientWidth"))
        page.locator(".android-help summary").click()
        page.locator('[data-action="sms-auto"]').click()
        expect(page.locator('#phone-sync-sms-hint')).to_contain_text('aabbccddaabb')
        expect(page.locator('#phone-sync-sms-hint')).to_contain_text('浏览器无法自动收件')
        self.assertTrue(section.evaluate("el => el.scrollWidth <= el.clientWidth"))
        page.locator('[data-sms-os="ios"]').click()
        expect(page.locator('#phone-sync-sms-invite')).to_be_hidden()
        self.assertIsNone(page.locator("#phone-sync-sms-image").get_attribute("src"))
        page.locator('[data-sms-os="android"]').click()
        expect(page.locator('#phone-sync-sms-invite')).to_be_visible()
        page.locator('[data-sms-os="harmony"]').click()
        expect(page.locator('#phone-sync-sms-invite')).to_be_hidden()
        page.locator('[data-action="sms-pair"]').click()
        expect(page.locator('#phone-sync-sms-hint')).to_contain_text('手动补录')
        backup = page.locator(".settings-nav-item[data-settings-section=backup]")
        backup.click()
        self.assertIsNone(page.locator("#phone-sync-sms-image").get_attribute("src"))
        device = {"automatic": True, "id": "synthetic-handset", "test": 0, "received": 0}
        self.status["sms"] = {"devices": [device]}
        phone.click()
        page.locator('[data-sms-os="android"]').click()
        sms_state = page.locator('#phone-sync-sms-state')
        expect(sms_state).to_contain_text('等待手机完成连接测试')
        backup.click()
        device['test'] = int(time.time())
        phone.click()
        expect(sms_state).to_contain_text('等待第一条')
        expect(page.locator('#phone-sync-sms-list')).not_to_contain_text('上次收件')
        backup.click()
        device['received'] = int(time.time())
        phone.click()
        expect(sms_state).to_contain_text('已收到手机投递')
        expect(page.locator('#phone-sync-sms-list')).to_contain_text('上次收件')
        expect(page.locator('[data-action="sms-auto"]')).to_have_text('配对另一台手机')
        self.assertEqual(errors, [])

    def test_home_screen_and_safari_confirm_matching_numbers_without_a_second_qr(self):
        self.check_home_link(automatic=False)

    def test_safari_and_home_screen_link_without_confirmation_or_clipboard(self):
        self.check_home_link(automatic=True)

    def check_home_link(self, *, automatic):
        from playwright.sync_api import expect, sync_playwright
        from tests.test_phone_offline_browser import PhoneOfflineBrowser

        origin = "https://" + HOST
        state = {"waiting": False, "approved": False, "linked": False}

        def serve(route):
            url = urlsplit(route.request.url)
            if url.netloc != HOST:
                return route.abort()
            if url.path == "/phone-pair":
                return route.fulfill(path=FRONTEND / "phone-pair.html", content_type="text/html")
            if url.path == "/phone-pair/home":
                data = route.request.post_data_json
                if data["action"] == "prepare":
                    self.assertIs(route.request.frame.page, safari)
                    state["size"] = data["screen"]
                    return route.fulfill(json={"ready":False})
                if data["action"] == "install":
                    self.assertIs(route.request.frame.page, app)
                    state["linked"] = automatic and state.get("size") == data["screen"]
                    return route.fulfill(json={"ready":state["linked"]})
                self.assertFalse(automatic)
                if data["action"] == "start":
                    state["waiting"] = True
                    return route.fulfill(json={"claim": "private", "code": "012345"})
                if data["action"] == "approve":
                    self.assertEqual(data, {"action":"approve", "id":"request"})
                    state["approved"] = True
                    return route.fulfill(json={"approved": True})
                self.assertEqual(data, {"action":"claim", "claim":"private"})
                state["linked"] = state["approved"]
                return route.fulfill(json={"ready":state["linked"]})
            if url.path == "/api/phone-sync/changes":
                if route.request.frame.page == app:
                    return route.fulfill(status=401, json={})
                data = {"enabled": True, "revision":"test:0", "areas":[]}
                if state["waiting"] and not state["approved"]:
                    data["home_request"] = {"id":"request", "code":"012345"}
                return route.fulfill(json=data)
            if url.path == "/":
                if route.request.frame.page == app:
                    self.assertTrue(state["linked"])
                    return route.fulfill(body="<main>Stella</main>", content_type="text/html")
                return route.fulfill(content_type="text/html", body="""<!doctype html>
                    <html data-phone-sync="lan"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
                    <link rel="stylesheet" href="/static/apex-design-tokens.css">
                    <link rel="stylesheet" href="/static/mobile-install.css">
                    <script defer src="/static/mobile-install.js"></script>
                    <script defer src="/static/phone-sync-refresh.js"></script></head>
                    <body><section id="tab-page-main"><div class="topbar"></div></section></body></html>""")
            if url.path.startswith("/static/"):
                return route.fulfill(path=FRONTEND / Path(url.path).name)
            return route.abort()

        with sync_playwright() as driver:
            browser = PhoneOfflineBrowser.launch(driver)
            try:
                def phone():
                    p = browser.new_page(is_mobile=True, has_touch=True, service_workers="block",
                                         user_agent="Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile Safari/604.1",
                                         viewport={"width": 375, "height": 812})
                    p.route("**/*", serve)
                    p.set_default_timeout(6000)
                    return p

                safari, app = phone(), phone()
                app.add_init_script("Object.defineProperty(navigator, 'standalone', {value: true})")
                safari.bring_to_front()
                safari.goto(origin)
                app.bring_to_front()
                app.goto(origin + "/phone-pair")
                if automatic:
                    expect(app.locator("main")).to_have_text("Stella")
                    self.assertTrue(state["linked"])
                    self.assertEqual(safari.locator("#mi-approval").count(), 0)
                    self.assertEqual(app.url, origin + "/")
                    return
                app.locator("#use-browser").click()
                expect(app.locator("#home-code")).to_have_text("012345")
                safari.bring_to_front()
                safari.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                card = safari.locator("#mi-approval")
                expect(card.locator("strong")).to_have_text("012345")
                self.assertFalse(state["linked"])
                self.assertTrue(card.evaluate("el => el.scrollWidth <= el.clientWidth"),
                                card.evaluate("el => [el.outerHTML,el.scrollWidth,el.clientWidth]"))
                card.get_by_role("button", name="确认连接").click()
                expect(card.locator("h2")).to_have_text("已确认连接")
                app.bring_to_front()
                app.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                expect(app.locator("main")).to_have_text("Stella")
                self.assertTrue(state["linked"])
                self.assertNotIn("private", app.url)
            finally:
                browser.close()

    def test_separate_home_screen_storage_accepts_only_a_confirmed_link_from_this_computer(self):
        from playwright.sync_api import expect, sync_playwright

        origin = "https://" + HOST
        submitted = []

        def serve_pair(route):
            request = route.request
            if request.url == origin + "/phone-pair":
                return route.fulfill(path=FRONTEND / "phone-pair.html")
            if request.url == origin + "/api/phone-sync/changes":
                return route.fulfill(status=401, json={})
            if request.url == origin + "/phone-pair/confirm":
                submitted.append(request.post_data_json)
                return route.fulfill(json={"ready": True})
            if request.url == origin + "/":
                return route.fulfill(content_type="text/html", body="<main>Stella</main>")
            return route.abort()

        with sync_playwright() as driver:
            browser = driver.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 320, "height": 640}, has_touch=True,
                                        is_mobile=True, service_workers="block")
                page.add_init_script("Object.defineProperty(navigator, 'standalone', {value:true})")
                page.route("**/*", serve_pair)
                page.goto(origin + "/phone-pair")
                expect(page.locator("#use-browser")).to_be_visible()
                expect(page.locator("#pair-link")).to_be_hidden()
                page.locator("#other").click()
                expect(page.locator("small")).to_contain_text("这部手机的热点")
                field = page.locator("#pair-link")
                confirm = page.locator("#confirm")
                expect(field).to_be_visible()
                token = "a" * 43
                for link in ("https://other.invalid/phone-pair#", origin + "/phone-pair?x=1#",
                             origin + "/other#", origin + "/phone-pair#invalid"):
                    field.fill(link + token)
                    expect(field).to_have_value("")
                    expect(confirm).to_be_disabled()
                field.fill(origin + "/phone-pair#" + token)
                expect(field).to_have_value("")
                expect(confirm).to_be_enabled()
                self.assertEqual(submitted, [])
                confirm.click()
                expect(page).to_have_url(origin + "/")
                self.assertEqual(submitted[0]["token"], token)
                self.assertRegex(submitted[0]["browser"], r"^[0-9a-f]{32}$")
                page.goto(origin + "/phone-pair#" + token)
                confirm.click()
                expect(page).to_have_url(origin + "/")
                self.assertEqual(submitted, [submitted[0]] * 2)
            finally:
                browser.close()

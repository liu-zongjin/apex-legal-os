"""Check phone sync navigation in the assembled local desktop workspace."""
import os
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
HOST = "127.0.0.1:19801"
FINGERPRINT = ":".join(["AA", "BB", "CC", "DD"] * 8)


@unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated browser test")
class PhoneSettingsBrowser(unittest.TestCase):
    def serve(self, route):
        url = urlsplit(route.request.url)
        if url.netloc != HOST:
            return route.abort()
        path = url.path
        if path == "/":
            return route.fulfill(body=self.html, content_type="text/html")
        if path == "/api/phone-sync/status":
            self.assertEqual(route.request.method, "GET")
            self.assertEqual(route.request.headers.get("x-stella-desktop"), "1")
            return route.fulfill(json=self.status)
        if path == "/api/phone-sync/duration":
            self.assertEqual(route.request.method, "POST")
            days = route.request.post_data_json["days"]
            self.assertIn(days, (0, 360, 90))
            self.status["grant_days"] = days
            for device in self.status["devices"]:
                device["expires_at"] = int(time.time()) + days * 86400 if days else 0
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

    def test_phone_sync_before_backup_and_reachable_from_search(self):
        from playwright.sync_api import expect, sync_playwright
        from starlette.requests import Request
        from backend.phone_sync import render_page

        request = Request({"type": "http", "method": "GET", "path": "/", "scheme": "http",
                           "server": ("127.0.0.1", 19801), "query_string": b"",
                           "client": ("127.0.0.1", 12345), "headers": [(b"host", HOST.encode())]})
        self.html = render_page((FRONTEND / "index.html").read_text(encoding="utf-8"), request, workspace=True)
        self.status = {
            "enabled": False, "running": False, "addresses": ["192.168.1.8"], "ip": "",
            "url": "", "fingerprint": "", "devices": [], "pairing": None, "error": "",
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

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
        if path == "/api/phone-sync/pair":
            self.assertEqual(route.request.method, "POST")
            self.assertEqual(route.request.post_data_json, {"use_ip": True, "ip": self.status["ip"]})
            self.status.update(url="https://192.168.1.9:18867", fingerprint=FINGERPRINT,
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
        expect(page.get_by_role("button", name="刷新二维码")).to_be_visible()
        page.locator("#phone-sync-cert summary").press("Enter")
        expect(page.locator("#phone-sync-url")).to_be_visible()
        expect(page.locator("#phone-sync-url")).to_have_text("https://192.168.1.9:18867")
        fingerprint = page.locator("#phone-sync-fingerprint")
        self.assertEqual(fingerprint.text_content(), FINGERPRINT)
        expect(page.locator("#phone-sync-fallback")).to_be_hidden()
        section = page.locator("#settings-section-phone-sync")
        for width in (1280, 768, 390):
            page.set_viewport_size({"width": width, "height": 844})
            expect(fingerprint).to_be_visible()
            self.assertTrue(section.evaluate("el => el.scrollWidth <= el.clientWidth"), width)
            self.assertTrue(fingerprint.evaluate("el => el.scrollWidth <= el.clientWidth"), width)
        expect(page.locator("#phone-sync-image")).to_be_visible()
        page.locator("#phone-sync-cert summary").press("Enter")
        expect(fingerprint).to_be_hidden()
        self.assertEqual(errors, [])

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
                self.assertEqual(submitted, [{"token": token}])
            finally:
                browser.close()

"""Exercise the phone UI and real IndexedDB outbox without a network or Stella database."""
import os
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "https://127.0.0.1"
WORKSPACE = "a" * 32


@unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated browser test")
class PhoneOfflineBrowser(unittest.TestCase):
    def serve(self, route):
        req = route.request
        url = urlsplit(req.url)
        if url.netloc != "127.0.0.1":
            return route.abort()
        path = url.path
        if path in ("/", "/phone-offline"):
            html = (FRONTEND / "phone-offline.html").read_text(encoding="utf-8")
            if path == "/":
                html = html.replace("data-offline-shell",
                                    f'data-workspace="{WORKSPACE}" data-until="{int(time.time()) + 3600}"')
            return route.fulfill(body=html, content_type="text/html")
        if path.startswith("/static/") and Path(path).name in {
            "phone-offline.css", "phone-offline-ui.js", "phone-offline.js",
            "color-theme.js", "apex-design-tokens.css",
        }:
            return route.fulfill(path=FRONTEND / Path(path).name)
        if path == "/api/phone-sync/changes" and self.peer:
            return route.fulfill(json={"enabled": True, "workspace": self.peer})
        if path == "/api/phone-sync/index" and self.peer == WORKSPACE:
            return route.fulfill(json={"cases": [{"id": 7, "title": "示例案件", "todos": ["整理材料"]}]})
        if path == "/api/phone-sync/inbox":
            self.posts.append(req.post_data_json)
            self.assertEqual(self.peer, WORKSPACE)
            self.assertEqual(req.headers.get("x-stella-workspace"), WORKSPACE)
            if self.posts[-1]["kind"] == "article" and self.lose_receipt:
                self.lose_receipt = False
                return route.fulfill(json={})  # HTTP 200 alone must not clear a draft.
            return route.fulfill(json={"id": 7, "case_id": 7})
        return route.abort()

    def test_filter_discards_rows_from_the_previous_page(self):
        from playwright.sync_api import expect, sync_playwright

        self.peer = WORKSPACE
        with sync_playwright() as driver:
            browser = driver.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 375, "height": 812}, is_mobile=True,
                                        has_touch=True, service_workers="block")
                page.route("**/*", self.serve)
                cases = [{"id": i, "title": ("匹配" if i % 2 else "其他") + str(i), "todos": []}
                         for i in range(1, 101)]
                page.route("**/api/phone-sync/index", lambda route: route.fulfill(json={"cases": cases}))
                page.goto(ORIGIN)
                page.locator("#phone-offline-entry").click()
                rows = page.locator("#po-cases [data-case-id]")
                expect(rows).to_have_count(40)
                page.locator("[data-action=more]").click()
                expect(rows).to_have_count(80)
                page.locator(".po-search input").fill("匹配")
                expect(rows).to_have_count(40)
                page.locator("[data-action=more]").click()
                expect(rows).to_have_count(50)
                self.assertTrue(all(text.startswith("匹配") for text in rows.all_text_contents()))
            finally:
                browser.close()

    def test_resume_on_original_computer_and_keep_unacknowledged_draft(self):
        from playwright.sync_api import expect, sync_playwright

        self.peer, self.posts, self.lose_receipt = None, [], True
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = playwright.chromium.launch(headless=True)
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 375, "height": 812}, is_mobile=True,
                                has_touch=True, service_workers="block")
        page.add_init_script("Object.defineProperty(navigator, 'serviceWorker', {value: undefined})")
        page.route("**/*", self.serve)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(5000)
        page.goto(ORIGIN)
        view = page.locator("#phone-offline-view")
        expect(view.locator("#po-warning")).to_be_visible()
        view.locator("[data-action=new-case]").click()
        view.locator("form[data-kind=case] [name=title]").fill("示例案件")
        submit = view.locator("button[type=submit]:visible")
        submit.click()
        view.locator("[data-case-id]").click()
        view.locator("[data-action=todo]").click()
        view.locator("form[data-kind=todo] [name=title]").fill("整理材料")
        submit.click()
        expect(view.locator("[data-page=detail]")).to_contain_text("整理材料")
        view.locator("[data-action=back]").click()
        view.locator("[data-tab=collect]").click()
        view.locator("[data-action=article]").click()
        view.locator("[name=content]").fill("离线正文")
        submit.click()
        expect(view.locator("#po-queue details")).to_have_count(3)

        # Serve the shell directly, simulating a same-origin restart with no worker.
        self.peer = "b" * 32
        page.goto(ORIGIN + "/phone-offline")
        expect(view.locator("#po-message")).to_contain_text("另一台电脑")
        expect(view.locator("#po-count")).to_have_text("3")
        self.assertEqual(self.posts, [])
        self.peer = WORKSPACE
        # An incomplete case acknowledgement must not detach its reminder.
        page.route("**/api/phone-sync/inbox", lambda route: route.fulfill(json={"id": 7}), times=1)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(view.locator("#po-message")).to_be_empty()
        expect(view.locator("#po-status")).to_contain_text("电脑离线")
        expect(view.locator("#po-count")).to_have_text("3")
        self.assertEqual(self.posts, [])
        page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(view.locator("#po-message")).to_contain_text("已同步 2 项")
        self.assertEqual([op["kind"] for op in self.posts], ["case", "todo", "article"])
        self.assertEqual(len({op["id"] for op in self.posts}), 3)
        self.assertEqual(self.posts[1]["data"], {"title": "整理材料", "case_id": 7})
        self.assertEqual(self.posts[2]["data"]["content"], "离线正文")

        self.peer = None
        page.reload()
        expect(view.locator("#po-count")).to_have_text("1")
        view.locator("[data-tab=pending]").click()
        expect(view.locator("#po-queue")).to_contain_text("离线正文")
        self.peer = WORKSPACE
        page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(view.locator("#po-message")).to_contain_text("已同步 1 项")
        expect(view.locator("#po-queue")).to_have_text("暂无待同步内容")
        self.assertEqual(self.posts[3:], [self.posts[2]])  # Same idempotency key.
        self.peer = None
        page.reload()
        view.locator("[data-tab=pending]").click()
        expect(view.locator("#po-queue")).to_have_text("暂无待同步内容")
        self.assertEqual(errors, [])

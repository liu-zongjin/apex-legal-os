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
    @staticmethod
    def launch(driver):
        webkit = os.getenv("STELLA_TEST_WEBKIT_PATH")
        if webkit:
            return driver.webkit.launch(headless=True, executable_path=webkit)
        return driver.chromium.launch(headless=True)

    def serve(self, route):
        req = route.request
        url = urlsplit(req.url)
        if url.netloc != "127.0.0.1":
            return route.abort()
        path = url.path
        if path in ("/", "/phone-offline") or (path == "/case-manager" and not self.peer):
            html = (FRONTEND / "phone-offline.html").read_text(encoding="utf-8")
            if path == "/" and not getattr(self, "cached_root", False):
                until = getattr(self, "until", int(time.time()) + 3600)
                html = html.replace("data-offline-shell", f'data-workspace="{WORKSPACE}" data-until="{until}"')
                if hasattr(self, "phone_name"):
                    html = html.replace('data-phone-sync="lan"', f'data-phone-sync="lan" data-phone-name="{self.phone_name}"')
            return route.fulfill(body=html, content_type="text/html")
        if path.startswith("/static/") and Path(path).name in {
            "phone-offline.css", "phone-offline-ui.js", "phone-offline.js", "phone-sync-refresh.js",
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

    def cached_phone(self, *, disconnect=True):
        from playwright.sync_api import expect, sync_playwright

        self.peer, self.posts = WORKSPACE, []
        cases = [
            {"id": 7, "title": "示例案件", "case_number": "示例民初017号", "todos": [],
             "details": {
                 "case_type": "示例纠纷", "current_stage": "一审", "memo": "示例摘要",
                 "party_contact": "示例代理人", "court_contact": "示例书记员",
                 "parties": [{"party_group": "client", "role": "原告", "name": "示例委托人"}],
                 "case_numbers": [{"number_type": "一审", "case_no": "示例民初017号",
                                   "court": "示例法院", "handler_contact": "示例承办人"}],
                 "records": [{"title": f"办案记录{i}", "content": f"正文{i} " + "X" * 90}
                             for i in range(1, 13)],
                 "ledgers": [{"title": "办案台账", "content": "<img src=x onerror=alert()>"}],
                 "todos": [{"todo_title": "已核对原件", "status": "completed", "completed_at": "2026-01-01"}],
                 "hearings": [{"hearing_at": "2026-01-05 09:30", "location": "示例法庭"}],
                 "preservations": [{"asset_content": "示例保全财产", "deadline_at": "2026-05-06"}],
                 "appeals": [{"appeal_type": "示例上诉", "deadline_at": "2026-07-08"}],
             }},
            {"id": 8, "title": "归档案件", "archived": True, "todos": [], "details": {"memo": "已归档摘要"}},
        ]
        driver = sync_playwright().start()
        self.addCleanup(driver.stop)
        browser = self.launch(driver)
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 320, "height": 640}, is_mobile=True,
                                has_touch=True, service_workers="block")
        page.set_default_timeout(5000)
        if hasattr(self, "until"):
            page.clock.install(time=self.until - 60)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(self.assertEqual, errors, [])
        page.route("**/*", self.serve)
        page.route("**/api/phone-sync/index", lambda route: route.fulfill(json={"cases": cases}), times=1)
        page.goto(ORIGIN)
        page.locator("#phone-offline-entry").click()
        expect(page.locator("#po-cases [data-case-id]")).to_have_count(2)
        # No further case data is served. The route supplies only the cached shell and assets.
        if disconnect:
            self.peer = None
        return page

    def test_authorization_changes_reach_the_offline_snapshot_without_reloading(self):
        from playwright.sync_api import expect

        self.until = int(time.time()) + 60
        page = self.cached_phone()
        page.route("**/phone-pair", lambda r: r.fulfill(content_type="text/html", body="<p>Pair</p>"))
        update = """status => window.StellaOffline.changed([], status)"""
        check = """async until => new Promise(resolve => {
          const db = indexedDB.open('stella-phone-offline');
          db.onsuccess = () => {
            const active = db.result.transaction('records').objectStore('records').get('active');
            active.onsuccess = () => { db.result.close(); resolve(active.result?.until === until); };
          };
        })"""
        page.evaluate(update, {"workspace": WORKSPACE, "until": 0})
        page.wait_for_function(check, arg=0)
        page.clock.fast_forward(61000)
        expect(page.locator("#po-cases [data-case-id]")).to_have_count(2)
        page.evaluate(update, {"workspace": WORKSPACE, "until": self.until + 20})
        page.wait_for_function(check, arg=self.until + 20)
        page.clock.fast_forward(21000)
        expect(page).to_have_url(ORIGIN + "/phone-pair")

    def test_open_case_list_expires_even_when_the_next_sync_is_minutes_away(self):
        from playwright.sync_api import expect

        self.until = int(time.time()) + 60
        page = self.cached_phone(disconnect=False)
        page.route("**/phone-pair", lambda r: r.fulfill(content_type="text/html", body="<p>Pair</p>"))
        page.clock.fast_forward(61000)
        expect(page).to_have_url(ORIGIN + "/phone-pair", timeout=2500)
        self.assertFalse(page.evaluate("""async () => new Promise(resolve => {
            const db = indexedDB.open('stella-phone-offline');
            db.onsuccess = () => {
                const active = db.result.transaction('records').objectStore('records').get('active');
                active.onsuccess = () => resolve(!!active.result);
            };
        })"""))

    def test_offline_case_details_after_restart_and_local_additions(self):
        from playwright.sync_api import expect

        page = self.cached_phone()
        self.assertFalse(page.evaluate("StellaOfflineView.openCase(8, 'ledger', true)"))
        self.assertTrue(page.evaluate("StellaOfflineView.openCase(7, 'memo', true)"))
        expect(page.locator('[data-group="备忘录"]')).to_be_visible()
        page.goto(ORIGIN + "/phone-offline")
        view = page.locator("#phone-offline-view")
        expect(view.locator("#po-status")).to_contain_text("正在自动重连")
        search = view.locator(".po-search input")
        for query in ("民初017", "示例书记员"):
            search.fill(query)
            rows = view.locator("#po-cases [data-case-id]")
            expect(rows).to_have_count(1)
            expect(rows).to_have_attribute("data-case-id", "7")
        view.locator("#po-cases [data-case-id='7']").click()
        detail = view.locator("[data-page=detail]")
        for text in ("示例纠纷", "一审", "示例委托人", "示例承办人", "示例书记员", "示例代理人",
                     "正文6", "已核对原件", "示例法庭", "示例保全财产", "示例上诉"):
            expect(detail).to_contain_text(text)
        self.assertTrue(view.locator(".po-scroll").evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.assertEqual(detail.locator("img").count(), 0)
        expect(detail).to_contain_text("<img src=x onerror=alert()>")
        detail.locator('[data-group="备忘录"] .po-more').click()
        expect(detail).to_contain_text("正文12")
        for action, field, value in (("case_note", "notes", "现场补记"), ("todo", "title", "现场待办")):
            detail.locator(f"[data-action={action}]").click()
            form = view.locator(f"form[data-kind={action}]")
            form.locator(f"[name={field}]").fill(value)
            form.locator("[type=submit]").click()
        for text in ("现场补记", "现场待办", "正文6", "正文12", "已核对原件"):
            expect(detail).to_contain_text(text)
        self.assertEqual(self.posts, [])
        view.locator("[data-action=back]").click()
        search.fill("")
        view.locator("#po-cases [data-case-id='8']").click()
        expect(detail).to_contain_text("已归档摘要")
        expect(detail.locator("[data-action=case_note], [data-action=todo]")).to_have_count(0)

    def test_case_frame_routes_offline_to_the_same_top_level_store(self):
        from playwright.sync_api import expect

        page = self.cached_phone(disconnect=False)
        view = page.locator("#phone-offline-view")
        view.locator("[data-action=close]").click()
        page.evaluate("""() => {
            const frame = document.createElement('iframe');
            frame.srcdoc = '<script src="/static/phone-offline-ui.js"></script>';
            document.body.append(frame);
        }""")
        page.wait_for_function("() => !!frames[0].StellaOfflineView")
        self.assertFalse(page.evaluate("frames[0].StellaOfflineView.openOfflineCase(7)"))
        self.peer = None
        page.evaluate("window.dispatchEvent(new Event('offline'))")
        self.assertTrue(page.evaluate("frames[0].StellaOfflineView.openOfflineCase(7, 'ledger')"))
        expect(view.locator("[data-page=detail]")).to_contain_text("办案台账")
        self.assertTrue(page.evaluate("frames[0].StellaOfflineView.openOfflineCase(8)"))
        expect(view.locator("[data-page=detail]")).to_contain_text("已归档摘要")

    def test_offline_case_deep_link_uses_persisted_details(self):
        from playwright.sync_api import expect

        page = self.cached_phone()
        page.goto(ORIGIN + "/case-manager?case_id=7")
        detail = page.locator("#phone-offline-view [data-page=detail]")
        expect(detail).to_be_visible()
        expect(detail).to_contain_text("示例承办人")

    def test_offline_entry_receives_desktop_edits_after_reconnecting(self):
        from playwright.sync_api import expect

        page = self.cached_phone()
        page.goto(ORIGIN + "/phone-offline")
        expect(page.locator("#po-cases")).to_contain_text("示例案件")
        self.peer = WORKSPACE
        updated = False

        def notify(route):
            nonlocal updated
            if "since=" in route.request.url:
                updated = True
            route.fulfill(json={"enabled": True, "workspace": WORKSPACE,
                                "revision": "epoch:2" if updated else "epoch:1",
                                "areas": ["cases"] if updated else []})

        def index(route):
            title = "电脑新修改的案件" if updated else "原案件"
            route.fulfill(json={"cases": [{"id": 7, "title": title, "todos": []}]})

        page.route("**/api/phone-sync/changes*", notify)
        page.route("**/api/phone-sync/index", index)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(page.locator("#po-cases")).to_contain_text("电脑新修改的案件")

    def test_reconnect_without_online_event_or_long_poll_reply(self):
        from playwright.sync_api import expect

        page = self.cached_phone(disconnect=False)
        view = page.locator("#phone-offline-view")
        view.locator("[data-action=close]").click()
        # A Wi-Fi handover may leave the previous long poll hanging. Safari
        # need not send an online event when cellular data remains available.
        held = []
        page.route("**/api/phone-sync/changes?*", lambda route: held.append(route))
        page.evaluate("window.dispatchEvent(new Event('offline'))")
        expect(view).to_be_visible()
        expect(page.locator("#phone-offline-entry")).to_have_attribute("data-offline", "false", timeout=4500)
        expect(view).to_be_hidden()
        self.assertTrue(held)
        for route in held:
            route.abort()

    def test_cached_ip_entry_offers_only_the_named_homepage_without_pending_work(self):
        from playwright.sync_api import expect

        self.phone_name = "work-mac.local"
        page = self.cached_phone()
        page.goto(ORIGIN + "/phone-offline?case_id=0")
        hint = page.locator("#po-address")
        expect(hint.locator("a")).to_have_attribute("href", "https://work-mac.local/")
        expect(hint.locator("a")).to_have_attribute("rel", "noreferrer noopener")
        self.assertTrue(hint.evaluate("el => el.scrollWidth <= el.clientWidth"))
        page.evaluate("StellaOffline.add('todo', {title:'现场补记', case_id:7})")
        expect(hint.locator("a")).to_have_count(0)
        expect(hint).to_contain_text("先在原网络完成待同步")
        page.locator('[data-tab=pending]').click()
        connection = page.locator("#po-connection")
        expect(connection).to_be_visible()
        expect(connection.locator("strong")).to_have_text("127.0.0.1")
        expect(connection.locator("a")).to_have_attribute("href", "/?phone-check=1")
        expect(connection.locator("a")).to_have_attribute("target", "_blank")
        self.assertTrue(connection.evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.assertFalse(self.posts)

    def test_reconnect_restores_idle_home_screen_only_after_sync(self):
        from playwright.sync_api import expect

        page = self.cached_phone()
        self.cached_root = True
        page.goto(ORIGIN)
        expect(page.locator("#po-status")).to_contain_text("正在自动重连")
        page.evaluate("StellaOffline.add('todo', {title:'待同步任务', case_id:7})")
        expect(page.locator("#po-count")).to_have_text("1")
        self.peer, self.cached_root = WORKSPACE, False
        page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(page.locator("#phone-offline-entry")).to_be_visible()
        expect(page.locator("#phone-offline-view")).to_be_hidden()
        self.assertEqual([op["kind"] for op in self.posts], ["todo"])

    def test_cached_home_waits_for_slow_desktop_start_without_online_event(self):
        from playwright.sync_api import expect

        page = self.cached_phone()
        for title in ("任务一", "任务二", "任务三"):
            page.evaluate("title => StellaOffline.add('todo', {title, case_id:7})", title)
        self.cached_root = True
        # Wi-Fi stays connected. The first check fails, then a cold connection
        # takes longer than the service worker's five-second shell fallback.
        page.add_init_script("""
            const realFetch = window.fetch;
            window.fetch = async (url, options) => {
                if ('offlineShell' in document.documentElement.dataset && url.startsWith('/api/phone-sync/changes')) {
                    if (!window.desktopStarted) throw new TypeError('connection refused');
                    await new Promise(resolve => setTimeout(resolve, 5500));
                }
                return realFetch(url, options);
            };
        """)
        page.goto(ORIGIN)
        expect(page.locator("#po-count")).to_have_text("3")
        expect(page.locator("#po-status")).to_contain_text("正在自动重连")
        self.peer, self.cached_root = WORKSPACE, False
        page.evaluate("window.desktopStarted = true")
        expect(page.locator("#phone-offline-entry")).to_be_visible(timeout=14000)
        self.assertEqual([op["data"]["title"] for op in self.posts], ["任务一", "任务二", "任务三"])
        self.assertEqual(len({op["id"] for op in self.posts}), 3)

    def test_foreground_replaces_stalled_index_and_keeps_open_draft(self):
        from playwright.sync_api import expect

        page = self.cached_phone(disconnect=False)
        view = page.locator("#phone-offline-view")
        view.locator("[data-action=new-case]").click()
        field = view.locator("form[data-kind=case] [name=title]")
        field.fill("未提交的内容")
        held = []
        page.route("**/api/phone-sync/index", lambda route: held.append(route), times=1)
        with page.expect_request("**/api/phone-sync/index"):
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.evaluate("window.dispatchEvent(new Event('offline'))")
        self.peer = None
        page.evaluate("StellaOffline.add('todo', {title:'换网时保存', case_id:7})")
        expect(view.locator("#po-count")).to_have_text("1")
        self.peer = WORKSPACE
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(view.locator("#po-status")).to_contain_text("已连接电脑", timeout=3000)
        expect(view.locator("#po-count")).to_be_empty()
        expect(field).to_have_value("未提交的内容")
        self.assertEqual([op["kind"] for op in self.posts], ["todo"])
        for route in held:
            route.abort()

    def test_new_poll_recovers_a_stalled_offline_check_without_waiting_for_timeout(self):
        from playwright.sync_api import expect

        page = self.cached_phone()
        page.evaluate("StellaOffline.add('todo', {title:'离线待办', case_id:7})")
        self.peer = WORKSPACE
        polls, checks = [], []

        def changes(route):
            if "x-stella-workspace" in route.request.headers:
                checks.append(route)
                if len(checks) == 1:
                    return  # The previous network never replies.
            else:
                polls.append(route)
                if len(polls) == 1:
                    return route.abort()
            route.fulfill(json={"enabled": True, "workspace": WORKSPACE, "revision": "epoch:1"})

        page.route("**/api/phone-sync/changes*", changes)
        page.goto(ORIGIN + "/phone-offline")
        expect(page.locator("#po-count")).to_have_text("1")
        expect(page.locator("#po-count")).to_be_empty(timeout=4000)
        self.assertGreaterEqual(len(checks), 2)  # Fresh workspace check before uploading.
        self.assertEqual([op["data"]["title"] for op in self.posts], ["离线待办"])
        checks[0].abort()

    def test_slow_periodic_check_does_not_disconnect_a_recovered_phone(self):
        from playwright.sync_api import expect

        page = self.cached_phone(disconnect=False)
        page.clock.install()
        page.goto(ORIGIN + "/phone-offline")
        expect(page.locator("#po-status")).to_contain_text("已连接电脑")
        page.clock.pause_at(time.time() + 1)
        held = []
        page.route("**/api/phone-sync/changes", lambda route: held.append(route))
        with page.expect_request("**/api/phone-sync/changes"):
            page.clock.fast_forward(16000)
        page.clock.run_for(5500)
        self.assertFalse(page.evaluate("StellaOffline.offline"))
        held[0].fulfill(json={"enabled": True, "workspace": WORKSPACE})
        expect(page.locator("#po-status")).to_contain_text("已连接电脑")

    def test_network_switch_keeps_a_pending_write_until_its_receipt(self):
        from playwright.sync_api import expect

        page = self.cached_phone()
        page.goto(ORIGIN + "/phone-offline")
        expect(page.locator("#po-status")).to_contain_text("正在自动重连")
        identity = page.evaluate("StellaOffline.add('todo', {title:'换网期间的待办', case_id:7})")
        held = []
        page.route("**/api/phone-sync/inbox", lambda route: held.append(route), times=1)
        self.peer = WORKSPACE
        with page.expect_request("**/api/phone-sync/inbox"):
            page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(page.locator("#po-status")).to_contain_text("正在同步")
        page.evaluate("for (const type of ['offline', 'online']) window.dispatchEvent(new Event(type))")
        self.assertEqual(held[0].request.post_data_json["id"], identity)
        expect(page.locator("#po-count")).to_have_text("1")
        with page.expect_request("**/api/phone-sync/index"):
            held[0].fulfill(json={"id": 71, "case_id": 7})
        expect(page.locator("#po-count")).to_be_empty()
        expect(page.locator("#po-status")).to_contain_text("已连接电脑")
        self.assertFalse(self.posts, "a second POST was sent while waiting for the receipt")

    def test_filter_discards_rows_from_the_previous_page(self):
        from playwright.sync_api import expect, sync_playwright

        self.peer = WORKSPACE
        with sync_playwright() as driver:
            browser = self.launch(driver)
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
        browser = self.launch(playwright)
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
        expect(view.locator("#po-status")).to_contain_text("正在自动重连")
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

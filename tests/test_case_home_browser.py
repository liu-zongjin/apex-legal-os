"""Smoke-test the assembled workspace against an isolated case-manager database."""
import datetime as dt
import os
from pathlib import Path
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

from tests.case_manager_fixture import case_manager_client

ROOT = Path(__file__).resolve().parents[1] / "frontend"
API = "/api/case-manager/"
ORIGIN = "http://stella-home.test"


@unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated browser test")
class CaseHomeBrowser(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.client, self.db = case_manager_client(Path(tmp.name) / "home.db")
        self.addCleanup(self.client.close)
        self.today = dt.date.today()
        titles = ["松屿建设与青禾置业工程款纠纷", "白榆设备买卖合同纠纷", "青岚设计合同纠纷",
                  "栖湖公寓租赁合同纠纷", "南川商贸货款执行案", "云舟运输合同纠纷", "云舟运输保险合同纠纷"]
        self.ids = []
        for i, title in enumerate(titles):
            court = "示例市明湖区人民法院"
            data = {"title": title, "current_stage": "一审", "case_numbers": [
                {"number_type": "一审", "case_no": f"（2026）例0106民初{16208+i}号", "court": court,
                 "handler_contact": f"法官梁知行 020-0000{1601+i*10}\n书记员周宁 020-0000{1602+i*10}"}
            ]}
            if i == 0:
                data["case_numbers"].append({"case_no": "（2026）例0106财保301号", "court": court,
                                           "number_type": "保全", "handler_contact": "书记员许铃 020-00001712"})
            res = self.client.post(API+"cases", json=data)
            self.assertEqual(res.status_code, 200, res.text[:200])
            self.ids.append(res.json()["id"])
        with self.db() as con:
            for cid, title in zip(self.ids, titles):
                con.execute("UPDATE case_manager_cases SET title=? WHERE id=?", (title, cid))
                con.execute("DELETE FROM case_manager_parties WHERE case_id=?", (cid,))
                for role, name in [("原告", "示例市松屿建设有限公司" if cid == self.ids[0] else "示例委托人"),
                                   ("被告", "示例市青禾置业有限公司"), ("第三人", "示例知衡工程管理有限公司")]:
                    con.execute("""INSERT INTO case_manager_parties(case_id,party_group,role,name,created_at,updated_at)
                                VALUES(?,?,?,?,?,?)""", (cid, "client" if role == "原告" else "other", role, name, "old", "old"))
            con.execute("UPDATE case_manager_cases SET pinned=1 WHERE id=?", (self.ids[0],))
            for offset, ix, title in [(0,1,"核对庭审材料"), (1,1,"开庭"), (2,2,"开庭"), (5,0,"举证期限届满"),
                                      (9,4,"核对付款凭证"), (12,3,"开庭"), (21,5,"整理质证意见")]:
                date = str(self.today + dt.timedelta(days=offset))
                if title == "开庭":
                    con.execute("""INSERT INTO case_manager_hearings(case_id,title,reminder_type,hearing_at,case_no,created_at,updated_at)
                                VALUES(?,?,?,?,?,?,?)""", (self.ids[ix], titles[ix], title, date+" 09:30",
                                                       f"（2026）例0106民初{16208+ix}号", "old", "old"))
                else:
                    con.execute("""INSERT INTO case_manager_todos(case_id,title,todo_title,remind_at,created_at,updated_at)
                                  VALUES(?,?,?,?,?,?)""", (self.ids[ix], titles[ix], title, date+" 14:30", "old","old"))

    def serve(self, route):
        url = urlsplit(route.request.url)
        if url.hostname != 'stella-home.test':
            return route.abort()
        path = url.path
        if path.startswith("/api/"):
            series_read = route.request.method == "GET" and path.startswith(API + "series/")
            if series_read or path in {API + x for x in ("dashboard","events","cases","todos","hearings","preservations","appeals",
                                                        "offline-snapshot","judicial-messages")}:
                response = self.client.get(path + "?" + url.query)
                return route.fulfill(status=response.status_code, json=response.json())
            payload = {"items":[], "total":0}
            if path.endswith("/session-status"):
                payload = {"server_reachable":True,"authenticated":True}
            if path in ("/api/domains","/api/authors","/api/tag-categories"):
                payload = []
            if path == "/api/articles":
                payload["articles"] = []
            if path == "/api/server-status":
                payload = {"status":"running"}
            if path == API+"court-online/records":
                payload["items"] = [
                    {"id":1,"kind":"todo","title":"立案材料待补正","case_name":"云舟运输合同纠纷","unread":True},
                    {"id":2,"kind":"delivery","title":"补充证据材料","case_name":"松屿建设","unread":True,"attachments":[{"id":1}]},
                    {"id":3,"kind":"delivery","title":"开庭通知书","case_name":"白榆设备买卖","case_archive_count":1,"attachments":[{"id":2}]},
                    {"id":4,"kind":"message","title":"法院通知","case_name":"青岚设计","unread":True}]
            if path == API+"court-online/readings":
                query = parse_qs(url.query)
                self.assertEqual(query.get("cache_only"), ["true"])
                if "case_no" not in query:
                    payload["total"] = 11
                    payload["items"] = [{"id":i,"linked_case_title":"松屿建设与青禾置业工程款纠纷","status_label":"已通过"}
                                        for i in range(11,1,-1)]
                elif query["case_no"] == ["(2026)例0106财保301号"]:
                    payload["total"] = 1
                    payload["items"] = [{"id":1,"case_number":"（2026）例0106财保301号",
                                         "linked_case_id":self.ids[0],"status_label":"待审查","updated_at":"2026-12-16T17:05:00+00:00"}]
            return route.fulfill(json=payload)
        name = {"/":"index.html","/case-manager":"case-manager.html","/case-workflows":"case-workflows.html"}.get(path, path.removeprefix("/static/"))
        file = (ROOT/name).resolve()
        if file.is_relative_to(ROOT) and file.is_file():
            return route.fulfill(path=file)
        return route.fulfill(status=404, body="")

    def open_home(self, motion="reduce"):
        from playwright.sync_api import sync_playwright
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        webkit = os.environ.get("STELLA_TEST_WEBKIT_PATH")
        browser = playwright.webkit.launch(headless=True, executable_path=webkit) if webkit else playwright.chromium.launch(headless=True)
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width":1470,"height":923},device_scale_factor=2,
                                locale="zh-CN", service_workers="block", reduced_motion=motion)
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)[:180]))
        page.route("**/*", self.serve)
        page.add_init_script("""if (location.origin === 'http://stella-home.test') {
            localStorage.setItem('legal_kb_launch_workspace','case');
            localStorage.setItem('stella.welcome.dismissed.v1', '1');
            }""")
        page.goto(ORIGIN+"/?launch=1")
        frame = page.frame_locator(".tab-page.active iframe.tab-iframe")
        def shot(name):
            directory = os.environ.get("STELLA_HOME_TEST_SCREENSHOTS")
            if directory:
                page.screenshot(path=Path(directory) / (name+".png"), scale="css")
                if name in {"case", "lookup"}:
                    page.screenshot(path=Path(directory) / (name+"-retina.png"), scale="device")

        frame.locator("#caseHome .cardrow").first.wait_for()
        return page, frame, errors, shot

    def assert_header_blend(self, page, x, depth=1, max_delta=3):
        from io import BytesIO
        from PIL import Image

        # Sample the painted background away from buttons and selected-tab shadows.
        edge = page.locator("#tab-content-area").bounding_box()["y"]
        strip = page.screenshot(scale="css", clip={
            "x": x, "y": edge - 1, "width": 4, "height": depth + 1,
        })
        pixels = Image.open(BytesIO(strip)).convert("RGB")
        for col in range(pixels.width):
            before = pixels.getpixel((col, 0))
            for row in range(1, pixels.height):
                after = pixels.getpixel((col, row))
                self.assertLessEqual(max(abs(a-b) for a, b in zip(before, after)), max_delta,
                                     (x + col, row, before, after))

    def test_drawer_and_article_header_blend(self):
        page, frame, errors, _ = self.open_home()
        page.route(ORIGIN + "/api/articles/42", lambda route: route.fulfill(json={
            "id": 42, "title": "示例文章", "content": "<p>示例正文</p>", "domains": [], "notes": [],
        }))
        for tab in ("cases", "preservations"):
            frame.locator("body").evaluate("""(_, [tab, id]) => openDetail(tab, id,
                encodeURIComponent(JSON.stringify({id, title:'示例案件', preservation_type:'冻结'})))""",
                [tab, self.ids[0]])
            frame.locator("#drawerMask.show").wait_for()
            self.assert_header_blend(page, page.locator("#tab-content-area").bounding_box()["x"] + 8)
            frame.locator("#drawerCloseButton").click()
            frame.locator("#drawerMask").wait_for(state="hidden")

        page.evaluate("openArticleInTab(42, '示例文章')")
        toolbar = page.locator(".tab-page.active .tab-article-toolbar")
        toolbar.wait_for()
        # The old eight-pixel fade had no single hard edge but still formed a visible stripe.
        self.assert_header_blend(page, page.viewport_size["width"] - 330, depth=8, max_delta=6)
        self.assertEqual(errors, [])

    def test_series_home_summary_and_intake(self):
        progress = "核对变更事项与后续安排。" * 12
        series = self.client.post(API + "series", json={
            "title": "示例房屋买卖系列案", "case_type": "房屋买卖合同纠纷", "current_stage": progress,
            "parties":[{"party_group":"client", "name":"示例甲公司"}],
            "children":[{"display_name":"示例乙", "case_numbers":[{
                "case_no":"（2026）示仲字第301号","court":"示例仲裁委员会","number_type":"仲裁"
            }]},{"display_name":"示例丙"},{"display_name":"示例丁"}],
        }).json()
        with self.db() as con:
            for name, status in [("示例丙","archived"),("示例丁","deleted")]:
                con.execute("UPDATE case_manager_cases SET source_status=? WHERE parent_series_id=? AND series_display_name=?",
                            (status,series["id"],name))
        page, frame, errors, shot = self.open_home()
        loc = frame.locator
        page.set_viewport_size({"width":1600,"height":870})
        loc("#searchQ").fill("示例房屋买卖")
        loc(f'.liner[data-stella-case-id="{series["id"]}"] .cardrow').click()
        summary = loc("#dataView .home-series-facts")
        self.assertTrue(loc('.case-actions [data-act="seriesTable"]').is_visible())
        self.assertFalse(loc('.case-actions [data-act="onlineCase"]').count())
        self.assertEqual(loc(".home-series-counts b").all_text_contents(), ["2","1"])
        self.assertEqual(loc(".home-series-info span").get_attribute("title"), progress)
        self.assertNotIn("未登记", loc("#dataView").inner_text())
        self.assertIn("示例甲公司", loc("#dataView").inner_text())
        for view in ["classic","agenda","columns"]:
            loc(".home-customize").click()
            loc(f'[data-home-view="{view}"]').click()
            loc('[data-layout="save"]').click()
            for width, height in [(1600,870),(1024,740),(390,844)]:
                page.set_viewport_size({"width":width,"height":height})
                self.assertTrue(summary.evaluate("""async el => {
                    await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                    const [info,counts]=[...el.children].map(n=>n.getBoundingClientRect());
                    return el.scrollWidth<=el.clientWidth+1 && counts.right<=el.getBoundingClientRect().right+1
                      && (info.right<=counts.left+1 || info.bottom<=counts.top+1);
                }"""), (view,width))
            page.set_viewport_size({"width":1600,"height":870})
        shot("series-summary")
        loc("#searchQ").fill("示例乙")
        self.assertIn("示仲字第301号", loc("#dataView .facts").inner_text())
        self.assertIn("示例仲裁委员会", loc("#dataView .facts").inner_text())
        self.assertEqual(loc(".case-actions button").count(), 3)
        self.assertFalse(loc('.case-actions [data-act="onlineCase"]').count())
        loc("#searchQ").fill("示例房屋买卖")
        loc(f'.liner[data-stella-case-id="{series["id"]}"] .cardrow').click()
        loc('[data-act="seriesTable"]').click()
        loc('.series-table-wrap').wait_for()
        loc(".series-intake-entry").click()
        self.assertTrue(loc("#seriesIntakeChoose").is_visible())
        self.assertTrue(loc("#seriesIntakeReadText").is_disabled())
        shot("series-intake")
        self.assertFalse(errors,errors)

    def test_series_create_form_and_intake(self):
        from base64 import b64encode
        from io import BytesIO
        import openpyxl
        page, frame, errors, shot = self.open_home()
        loc = frame.locator
        created = []

        def create(route):
            response = self.client.post(API + "series", json=route.request.post_data_json)
            if response.is_success:
                created.append(response.json())
            route.fulfill(status=response.status_code, json=response.json())

        def upload(route):
            # Playwright WebKit exposes only the multipart headers in intercepted file requests.
            if os.environ.get("STELLA_TEST_WEBKIT_PATH"):
                self.assertIn(b'name="file"', route.request.post_data_buffer)
                response = self.client.post(API + "series-create/import-preview",
                                            files={"file":("示例子案.xlsx", output.getvalue())})
            else:
                response = self.client.post(API + "series-create/import-preview", content=route.request.post_data_buffer,
                                            headers={"Content-Type":route.request.headers["content-type"]})
            route.fulfill(status=response.status_code, json=response.json())

        page.route(ORIGIN + API + "series", create)
        page.route(ORIGIN + API + "series-create/import-preview", upload)
        loc("#topAddCaret").click()
        loc('#topAddMenu button:has-text("新建系列案件")').click()
        submit = loc('#seriesCreateButton')
        switch = loc('#seriesCreateIntake')
        self.assertFalse(switch.is_checked())
        self.assertTrue(loc('#seriesCreateExcel').evaluate("el=>el.getBoundingClientRect().bottom<innerHeight"))
        shot("series-create")
        for width in (1024, 768, 390):
            page.set_viewport_size({"width": width, "height": 844})
            self.assertTrue(loc('#seriesWorkspaceBody').evaluate("""async el=>{
                await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                const title = document.getElementById('seriesFormTitle');
                return el.scrollWidth<=el.clientWidth+1 && title.clientWidth>=title.closest('.series-form-grid').clientWidth-4
                    && document.getElementById('seriesCreateButton').getBoundingClientRect().right<=innerWidth+1;
            }"""), width)
            shot("series-create-"+str(width))
        page.set_viewport_size({"width":1470,"height":923})
        page.emulate_media(color_scheme="dark")
        loc("html.dark-mode").wait_for()
        shot("series-create-dark")
        page.emulate_media(color_scheme="light")
        loc("html:not(.dark-mode)").wait_for()
        submit.click()
        self.assertIn("系列案件名称", loc("#seriesFormNotice").inner_text())
        self.assertTrue(loc("#seriesFormTitle").evaluate('el=>el===document.activeElement'))
        loc("#seriesFormTitle").fill("示例锦园商品房买卖合同系列纠纷")
        loc('#seriesCreateParties [data-series-lookup="clients"]').fill("示例甲公司")
        loc(".series-create-add").click()
        loc("#seriesCreateParties .series-create-remove").last.click()
        self.assertEqual(loc("#seriesCreateParties [data-series-party-row]").count(),1)
        loc(".series-create-extra summary").first.click()
        loc("#seriesFormFacts").fill("示例共同事实")
        loc(".series-create-extra summary").first.click()
        claims = loc(".series-create-extra > details > summary").nth(1)
        claims.click()
        loc("#seriesPublicClaimRows + button").click()
        loc('[data-public-claim-field="claim_text"]').fill("示例共同请求")
        loc("#seriesPublicClaimRows + button").click()
        loc('[data-public-claim-field="claim_text"]').last.fill("优先处理的请求")
        loc('[data-public-claim-field="amount_text"]').last.fill("123.45")
        loc("#seriesPublicClaimRows + button").click()
        loc('[data-public-claim-field="claim_text"]').last.fill("另一项请求")
        grips = loc("#seriesPublicClaimRows .apex-reorder-grip")
        grips.nth(1).evaluate("el => el.scrollIntoView({block:'center'})")
        grips.nth(1).hover()
        first = grips.first.bounding_box()
        # The first grip is fully visible. Hovering over it must not scroll the
        # surrounding form away from the pointer and cancel the move.
        scroll_top = loc("#seriesWorkspaceBody").evaluate("el => el.scrollTop")
        page.mouse.down()
        page.mouse.move(first["x"] + 12, first["y"] + 10, steps=10)
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        self.assertEqual(loc("#seriesWorkspaceBody").evaluate("el => el.scrollTop"), scroll_top)
        page.mouse.up()
        self.assertTrue(grips.first.evaluate("el => el === document.activeElement"))
        self.assertEqual(loc('[data-public-claim-field="claim_text"]').first.input_value(), "优先处理的请求")
        claims.click()
        contacts = loc(".series-create-extra > details > summary").last
        contacts.click()
        loc('#seriesCreateForm [name="memo"]').fill("示例备忘")
        loc('#seriesCreateForm [name="memo"]').scroll_into_view_if_needed()
        shot("series-create-contacts")
        contacts.click()
        loc("#seriesCreatePaste summary").click()
        paste = loc("#seriesFormChildren")
        paste.fill("001\t")
        submit.click()
        self.assertIn("第 1 行",loc("#seriesCreatePasteStatus").inner_text())
        self.assertFalse(created)
        workbook = openpyxl.Workbook()
        workbook.active.append(["序号", "案件名称", "标的金额"])
        workbook.active.append(["001", "示例子案一", "130000"])
        output = BytesIO()
        workbook.save(output)
        loc("#seriesCreateExcel").evaluate("""(target, encoded)=>{
            const file = new File([Uint8Array.from(atob(encoded), c=>c.charCodeAt(0))], '示例子案.xlsx',
                {type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
            const dataTransfer = new DataTransfer();
            dataTransfer.items.add(file);
            target.dispatchEvent(new DragEvent('drop', {dataTransfer, bubbles:true, cancelable:true}));
        }""", b64encode(output.getvalue()).decode())
        loc("#seriesInitialImportPreview :is(table,.series-create-error)").first.wait_for()
        self.assertTrue(loc("#seriesInitialImportPreview table").is_visible(), (loc("#seriesInitialImportPreview").inner_text(), errors))
        paste.fill("001\t示例子案二")
        self.assertIn("重复",loc("#seriesCreatePasteStatus").inner_text())
        paste.fill("\t示例子案二\t仲裁\t示例甲、示例乙")
        self.assertIn("2 个子案",loc("#seriesCreateCount").inner_text())
        switch.check()
        self.assertIn("收案",submit.inner_text())
        loc("#seriesCreatePaste summary").click()
        loc("#seriesWorkspaceBody").evaluate("el=>el.scrollTop=0")
        shot("series-create-preview")
        submit.click()
        loc("#seriesIntakeChoose").wait_for()
        self.assertEqual(len(created), 1)
        result = created[0]
        self.assertEqual(result["profile"]["common_facts"], "示例共同事实")
        self.assertEqual(result["memo"], "示例备忘")
        self.assertEqual(result["parties"][0]["name"], "示例甲公司")
        self.assertEqual([row["claim_text"] for row in result["common_claims"]], ["优先处理的请求", "示例共同请求", "另一项请求"])
        self.assertEqual(result["common_claims"][0]["amount_text"], "123.45")
        self.assertEqual({child["series_code"]:child["display_name"] for child in result["children"]},
                         {"001":"示例子案一", "002":"示例子案二"})
        loc("#seriesSide .series-side-head button").click()
        loc("body").evaluate("()=>closeSeriesWorkspace()")
        loc("#topAddCaret").click()
        loc('#topAddMenu button:has-text("新建系列案件")').click()
        self.assertFalse(switch.is_checked())
        self.assertEqual(loc("#seriesInitialImportPreview").inner_text(), "")
        loc("#seriesFormTitle").fill(result["title"])
        submit.click()
        loc("#seriesFormNotice.show").wait_for()
        self.assertIn("同名", loc("#seriesFormNotice").inner_text())
        self.assertEqual(loc("#seriesFormTitle").input_value(), result["title"])
        loc("#seriesFormTitle").fill("仅填写名称的测试系列")
        submit.click()
        loc(".series-view-tab[aria-current]").wait_for()
        self.assertEqual(len(created), 2)
        self.assertEqual(created[-1]["parties"], [])
        self.assertEqual(created[-1]["children"], [])
        self.assertFalse(loc("#seriesSide").is_visible())
        self.assertFalse(errors,errors)

    def test_series_header_continues_case_background(self):
        series = self.client.post(API + "series", json={
            "title": "示例买卖合同系列案", "children": [{"display_name": "示例子案"}],
        }).json()
        page, frame, errors, shot = self.open_home()
        page.evaluate("id => openCaseManagerTab({caseId:id})", series["id"])
        loc = frame.locator
        loc('.series-view-tab[aria-current]').wait_for()
        self.assertFalse(loc("#drawerMask").is_visible())
        loc('[data-series-workspace-tab="children"]').click()
        loc('.series-table-wrap').wait_for()
        box = page.locator(".tab-page.active iframe.tab-iframe").bounding_box()
        for mode in ("light", "dark"):
            page.emulate_media(color_scheme=mode)
            loc("html.dark-mode" if mode == "dark" else "html:not(.dark-mode)").wait_for()
            self.assert_header_blend(page, box["x"] + 8)
            shot("series-header-" + mode)
        page.set_viewport_size({"width": 900, "height": 780})
        self.assertFalse(loc("#tabs").is_visible())
        loc('.series-back-link').click()
        loc('#tabs [data-tab="cases"]').wait_for()
        self.assertFalse(loc("#drawer").is_visible())
        self.assertEqual(errors, [])

    def test_dark_home_contrast(self):
        page, frame, errors, shot = self.open_home()
        search = frame.locator("#searchQ")
        page.emulate_media(color_scheme="dark")
        frame.locator("html.dark-mode").wait_for()

        def check_text(target):
            # Composite translucent surfaces in paint order before measuring the text.
            contrast = target.evaluate("""el => {
                const ctx = document.createElement('canvas').getContext('2d');
                const paint = color => { ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1); };
                const layers = [];
                for (let n = el; n; n = n.parentElement) layers.push(getComputedStyle(n).backgroundColor);
                layers.reverse().forEach(paint);
                const luminance = () => {
                    const [r, g, b] = Array.from(ctx.getImageData(0, 0, 1, 1).data, v => {
                        v /= 255;
                        return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;
                    });
                    return .2126*r + .7152*g + .0722*b;
                };
                const bg = luminance();
                paint(getComputedStyle(el).color);
                const fg = luminance();
                return (Math.max(fg,bg) + .05) / (Math.min(fg,bg) + .05);
            }""")
            self.assertGreaterEqual(contrast, 4.5, str(target))

        row = frame.locator("#bucket .liner:not(.chosen) .cardrow").first
        row.hover()
        check_text(row.locator("b"))
        check_text(row.locator("small"))
        shot("dark-hover")
        search.fill("松屿 书记员电话")
        check_text(frame.locator("#echo .major").first)
        search.fill("无匹配示例案件")
        check_text(frame.locator("#bucket .empty"))
        check_text(frame.locator("#bucket .empty .ghost"))
        self.assertEqual(errors, [])

    def test_home_layout_full_storage(self):
        page, frame, errors, _ = self.open_home()
        loc = frame.locator
        split = loc(".home-split")
        cards = loc("[data-home-card]")
        loc("#nextDates .dated").first.wait_for()
        # Fill this isolated browser's real localStorage, leaving IndexedDB available.
        used = page.evaluate("""() => {
            let n = 0;
            for (let step = 1024 * 1024; step; step >>= 1) {
                while (n < 12 * 1024 * 1024) {
                    try { localStorage.setItem('test-cache', 'x'.repeat(n + step)); }
                    catch (e) { if (e.name !== 'QuotaExceededError') throw e; break; }
                    n += step;
                }
            }
            return n;
        }""")
        self.assertTrue(0 < used < 12 * 1024 * 1024)

        def center(item):
            r = item.bounding_box()
            return r["x"] + r["width"]/2, r["y"] + r["height"]/2

        def inspect_layout():
            loc("#nextDates .dated").first.wait_for()
            return (int(split.get_attribute("aria-valuenow")),
                    cards.evaluate_all("els=>els.map(el=>el.dataset.homeCard)"))

        x,y = center(split)
        height = sum(loc(selector).bounding_box()["height"] for selector in ("#caseHome .group","#homeFeeds"))
        page.mouse.move(x,y)
        page.mouse.down()
        page.mouse.move(x,y-.12*height,steps=8)
        page.mouse.up()
        page.mouse.click(*center(loc("#homeCases > .head")),delay=530)
        loc(".home-layout-actions").wait_for()
        page.mouse.move(*center(cards.last))
        page.mouse.down()
        page.mouse.move(*center(cards.first),steps=10)
        page.mouse.up()
        loc('[data-layout="save"]').click()
        loc(".home-layout-actions").wait_for(state="hidden")
        saved = (49, ["net","inbox","sched"])
        self.assertEqual(inspect_layout(), saved)
        loc(".top-refresh-btn").click()
        loc('.top-refresh-btn[aria-busy]').wait_for(state="hidden")
        self.assertEqual(inspect_layout(), saved)
        page.reload()
        self.assertEqual(inspect_layout(), saved)
        self.assertEqual(page.evaluate("localStorage.getItem('test-cache').length"), used)
        # A range selection alone must commit to the same fallback before a reload.
        loc('#ranges [data-ref="30"]').click()
        page.reload()
        self.assertEqual(inspect_layout(), saved)
        self.assertEqual(loc('#ranges [aria-pressed="true"]').get_attribute("data-ref"), "30")
        self.assertEqual(loc("#nextDates .dated").count(), 7)
        # A completed drag also survives reloading before leaving layout mode.
        split.press("Enter")
        page.mouse.move(*center(cards.first))
        page.mouse.down()
        page.mouse.move(*center(cards.last),steps=8)
        page.mouse.up()
        page.reload()
        changed = (49, ["inbox","sched","net"])
        self.assertEqual(inspect_layout(), changed)
        split.press("Enter")
        loc('[data-layout="reset"]').click()
        loc(".inbox .home-move").press("ArrowRight")
        loc('[data-layout="cancel"]').click()
        loc(".home-layout-actions").wait_for(state="hidden")
        page.reload()
        self.assertEqual(inspect_layout(), changed)
        # The shell frees space without opening mail. A stale layout cannot win
        # when writes to localStorage become possible again.
        page.evaluate("""() => {
            const size = localStorage.getItem('test-cache').length;
            localStorage.removeItem('test-cache');
            localStorage.setItem('cm_home_layout_v1', JSON.stringify({ratio:68,order:['sched','inbox','net'],range:14}));
            localStorage.setItem('qqmail_cache_v2_qq_mail_inbox', JSON.stringify({
                mails: {'1': {_detail: {body:'x'.repeat(size - 8192)}}}, order: ['1']
            }));
        }""")
        page.goto(ORIGIN + "/?native-shell=1&launch=2&reload=1")
        page.wait_for_function("localStorage.getItem('qqmail_cache_v2_qq_mail_inbox') === null")
        page.evaluate("localStorage.setItem('test-reclaimed', 'x'.repeat(1024 * 1024))")
        self.assertEqual(inspect_layout(), changed)
        page.goto(ORIGIN + "/case-manager?tab=home")
        page.locator('.home-split[aria-valuenow="49"]').wait_for()
        self.assertEqual(page.locator('#ranges [aria-pressed="true"]').get_attribute("data-ref"), "30")
        self.assertEqual(page.locator("[data-home-card]").evaluate_all(
            "els=>els.map(el=>el.dataset.homeCard)"), changed[1])
        page.locator(".home-customize").click()
        page.locator('[data-home-view="columns"]').click()
        page.locator(".net .home-replace").click()
        page.locator('[data-widget-choice="todos"]').click()
        page.locator('[data-layout="save"]').click()
        page.locator(".home-layout-actions").wait_for(state="hidden")
        page.reload()
        page.locator('#caseHome[data-summary="columns"] [data-home-card="todos"] .widget-item').first.wait_for()
        self.assertEqual(page.locator('#ranges [aria-pressed="true"]').get_attribute("data-ref"), "30")
        self.assertEqual(page.locator("[data-home-card]").evaluate_all(
            "els=>els.map(el=>el.dataset.homeCard)"), ["inbox","sched","todos"])
        self.assertFalse(errors,errors)

    def test_home_layout_storage_failure(self):
        page, frame, errors, _ = self.open_home()
        loc = frame.locator
        page.evaluate("""() => {
            const set = Storage.prototype.setItem, put = IDBObjectStore.prototype.put;
            Storage.prototype.setItem = function(key, value) {
                if (key === 'cm_home_layout_v1') throw new DOMException('full','QuotaExceededError');
                return set.call(this,key,value);
            };
            IDBObjectStore.prototype.put = function(value, key) {
                if (key === 'cm_home_layout_v1') throw new DOMException('blocked','InvalidStateError');
                return put.apply(this,arguments);
            };
        }""")
        split = loc(".home-split")
        split.press("Enter")
        split.press("ArrowDown")
        loc('[data-layout="save"]').click()
        loc("#toast.show").filter(has_text="首页布局未保存").wait_for()
        self.assertTrue(loc('.home-layout-actions').is_visible())
        loc('[data-layout="cancel"]').click()
        loc('.home-layout-actions').wait_for(state="hidden")
        self.assertEqual(split.get_attribute("aria-valuenow"),"61")
        self.assertFalse(errors,errors)

    def test_home_layout(self):
        page, frame, errors, shot = self.open_home("no-preference")
        loc = frame.locator
        loc("#homeFeeds .inbox .action").first.wait_for()
        loc("#nextDates .dated").first.wait_for()
        home = loc("#caseHome")
        split = loc(".home-split")
        cards = loc("[data-home-card]")

        def order():
            return cards.evaluate_all("els=>els.map(el=>el.dataset.homeCard)")

        def center(item):
            r = item.bounding_box()
            return r["x"] + r["width"]/2, r["y"] + r["height"]/2

        def resize(delta):
            x, y = center(split)
            page.mouse.move(x,y)
            page.mouse.down()
            page.mouse.move(x, y + delta, steps=8)
            page.mouse.up()
            page.wait_for_timeout(90)

        def grip_opacity():
            return loc(".home-grip > span").evaluate("""async el => {
                await Promise.all(el.getAnimations().map(anim => anim.finished));
                return parseFloat(getComputedStyle(el).opacity);
            }""")

        def check_fit():
            overflow = home.evaluate("""el=>[el,...el.querySelectorAll(
                '.group,.bottom,.panelx,.head,.home-stream,.shortcuts,#nextDates,#ranges,.home-divider'
            )].filter(n=>n.scrollWidth>n.clientWidth+1).map(n=>[n.className,n.scrollWidth,n.clientWidth])""")
            self.assertEqual(overflow, [])
            self.assertTrue(home.evaluate("el=>el.scrollHeight<=el.clientHeight+1"))
            self.assertTrue(home.evaluate("""el=>el.querySelector('.group').getBoundingClientRect().top >=
                document.querySelector('.topbar').getBoundingClientRect().bottom - 1"""))

        initial = ["inbox","sched","net"]
        self.assertEqual(order(), initial)
        self.assertEqual(loc('#ranges [aria-pressed="true"]').get_attribute("data-ref"), "7")
        loc('#ranges [data-ref="14"]').click()
        self.assertLess(grip_opacity(), .1)
        x, y = center(split)
        page.mouse.move(x, y - 6)  # Inside the gap, outside the thin visual bar.
        self.assertGreater(grip_opacity(), .6)
        # A normal input, a brief click and a pointer moving before the hold deadline never start a drag.
        loc("#searchQ").click(delay=520)
        self.assertTrue(loc("#searchQ").evaluate("el=>el===document.activeElement"))
        x,y = center(loc("#homeCases > .head"))
        page.mouse.click(x,y)
        page.mouse.move(x,y)
        page.mouse.down()
        page.mouse.move(x+16,y)
        page.wait_for_timeout(510)
        page.mouse.up()
        self.assertFalse(loc(".home-layout-actions").is_visible())
        page.mouse.click(x,y,delay=540)
        loc(".home-layout-actions").wait_for()
        self.assertGreater(grip_opacity(), .6)
        shot("edit")
        # Drag the actual panel over two neighbours. A background feed refresh must keep the lifted node.
        start = center(cards.first)
        end = center(cards.last)
        page.mouse.move(*start)
        page.mouse.down()
        page.mouse.move(start[0]+96,start[1],steps=4)
        page.wait_for_timeout(60)
        self.assertGreater(center(loc(".inbox"))[0], start[0]+70)
        home.evaluate("()=>caseHomeRefreshFeeds()")
        self.assertTrue(loc(".inbox.is-lifted").is_visible())
        page.mouse.move(*end,steps=12)
        page.mouse.up()
        page.wait_for_timeout(250)
        self.assertEqual(order(), ["sched","net","inbox"])
        self.assertFalse(loc("#caseHomePanel").is_visible())
        check_fit()
        resize(-190)
        check_fit()
        shot("edit-tall-feeds")
        self.assertLess(loc("#caseHome .group").bounding_box()["height"],300)
        loc('[data-layout="save"]').click()
        page.reload()
        loc("#nextDates .dated").first.wait_for()
        self.assertEqual(order(), ["sched","net","inbox"])
        self.assertLess(loc("#caseHome .group").bounding_box()["height"],300)
        self.assertEqual(loc('#ranges [aria-pressed="true"]').get_attribute("data-ref"), "14")
        self.assertEqual(loc("#nextDates .dated").count(), 6)
        loc("#ranges button").last.click()
        self.assertEqual(loc("#ranges button").last.get_attribute("aria-pressed"),"true")
        # Keep holding the lower panel and drag immediately, then cancel the entire layout draft.
        x,y = center(loc(".sched .head"))
        page.mouse.move(x,y)
        page.mouse.down()
        page.wait_for_timeout(530)
        page.mouse.move(*center(cards.last),steps=12)
        page.mouse.up()
        page.wait_for_timeout(240)
        self.assertEqual(order(), ["net","inbox","sched"])
        resize(380)
        loc('[data-layout="cancel"]').click()
        page.wait_for_timeout(240)
        self.assertEqual(order(), ["sched","net","inbox"])
        self.assertLess(loc("#caseHome .group").bounding_box()["height"],300)
        resize(460)
        page.mouse.move(*center(loc("#homeCases > .head")))
        self.assertLess(grip_opacity(), .1)
        self.assertLess(loc("#homeFeeds").bounding_box()["height"],180)
        shot("compact-feeds")
        check_fit()
        for width,height in [(1024,768),(1250,800),(1470,923)]:
            page.set_viewport_size({"width":width,"height":height})
            page.wait_for_timeout(100)
            for key in ["Home","End"]:
                split.press(key)
                page.wait_for_timeout(100)
                check_fit()
                shot("limit-%d-%s"%(width,key))
        self.assertGreater(grip_opacity(), .6)
        split.press("Enter")
        loc('[data-layout="reset"]').click()
        page.wait_for_timeout(230)
        self.assertEqual(order(),initial)
        loc(".net .home-move").press("ArrowLeft")
        loc('[data-layout="save"]').click()
        self.assertEqual(order(), ["inbox","net","sched"])
        page.set_viewport_size({"width":390,"height":844})
        split.scroll_into_view_if_needed()
        split.press("Enter")
        split.press("ArrowDown")
        shot("edit-mobile")
        x,y = center(cards.first)
        page.mouse.move(x,y)
        page.mouse.down()
        page.mouse.move(x,830,steps=10)
        page.wait_for_timeout(440)
        page.mouse.up()
        page.wait_for_timeout(240)
        self.assertEqual(order(), ["net","sched","inbox"])
        loc('[data-layout="cancel"]').click()
        page.wait_for_timeout(240)
        self.assertEqual(order(), ["inbox","net","sched"])
        split.press("Enter")
        split.press("ArrowDown")
        loc('.inbox .home-move').press("ArrowDown")
        loc('[data-layout="save"]').click()
        self.assertEqual(order(), ["net","inbox","sched"])
        self.assertLessEqual(home.evaluate("el=>el.scrollWidth-el.clientWidth"),1)
        page.set_viewport_size({"width":1470,"height":923})
        page.wait_for_timeout(230)
        self.assertAlmostEqual(int(split.get_attribute("aria-valuenow")),61,delta=1)
        check_fit()
        page.reload()
        loc("#nextDates .dated").first.wait_for()
        self.assertEqual(loc('#ranges [aria-pressed="true"]').get_attribute("data-ref"), "30")
        self.assertEqual(loc("#nextDates .dated").count(), 7)
        loc('#ranges [data-ref="7"]').click()
        page.reload()
        loc("#nextDates .dated").first.wait_for()
        self.assertEqual(loc('#ranges [aria-pressed="true"]').get_attribute("data-ref"), "7")
        self.assertEqual(loc("#nextDates .dated").count(), 4)
        self.assertFalse(errors,errors)

    def test_home_custom_cards_and_views(self):
        with self.db() as con:
            con.execute("""INSERT INTO case_manager_appeals(case_id,title,appeal_type,deadline_at,created_at,updated_at)
                           VALUES(?,?,?,?,?,?)""", (self.ids[2], "青岚设计合同纠纷", "判决上诉期",
                           str(self.today+dt.timedelta(days=3)), "old", "old"))
        page, frame, errors, shot = self.open_home()
        loc = frame.locator
        loc("#nextDates .dated").first.wait_for()
        home = loc("#caseHome")
        def layout():
            return home.evaluate("""el=>[el.dataset.summary,...Array.from(el.querySelectorAll('[data-home-card]'),
                card=>card.dataset.homeCard)]""")

        def replace(old, new):
            loc(f'[data-home-card="{old}"] .home-replace').click()
            loc(f'[data-widget-choice="{new}"]').click()
            self.assertTrue(loc(f'[data-home-card="{new}"] .home-card-body').evaluate('el=>el.inert'))

        loc(".home-customize").click()
        loc('[data-home-view="columns"]').click()
        loc(".inbox .home-replace").press("Enter")
        self.assertEqual(loc(".home-options button").count(),4)
        shot("card-library")
        page.keyboard.press("Escape")
        loc("#caseHomePanel").wait_for(state="hidden")
        self.assertTrue(loc(".home-views").is_visible())
        replace("inbox","todos")
        replace("net","deadlines")
        replace("sched","hearings")
        replace("hearings","todos")
        self.assertEqual(layout(), ["columns","hearings","todos","deadlines"])
        loc('[data-layout="save"]').click()
        page.reload()
        loc('[data-home-card="todos"] .widget-item').first.wait_for()
        self.assertEqual(layout(), ["columns","hearings","todos","deadlines"])
        self.assertIn("余 3 日", loc('[data-home-card="deadlines"]').inner_text())
        self.assertEqual(loc('[data-home-card="hearings"] .widget-row').count(),3)
        self.assertLess(loc("#dataView .people").bounding_box()["x"],loc("#dataView .contacts").bounding_box()["x"])
        loc('[data-act="widgetComplete"]').first.click()
        loc('#completeDialogMask.show').wait_for()
        loc('#completeDialogMask').evaluate('()=>closeCompleteTodoDialog()')
        loc('[data-home-card="hearings"] .widget-item').first.click()
        loc('#drawer.show').wait_for()
        self.assertIn("白榆",loc("#drawerBody").inner_text())
        loc('#drawer').evaluate('()=>closeEditor()')
        shot("case-columns")
        loc(".home-customize").click()
        loc('[data-home-view="agenda"]').click()
        replace("deadlines","contacts")
        loc('[data-layout="save"]').click()
        loc(".cardrow").filter(has_text="白榆").click()
        loc("#caseDates .case-date").first.wait_for()
        self.assertEqual(loc("#caseDates .case-date").count(),2)
        self.assertNotIn("判决上诉期",loc("#caseDates").inner_text())
        loc('#caseDates [data-act="casePlan"]').click()
        self.assertEqual(loc("#caseHomePanel .dated").count(),2)
        loc('#caseHomePanel [data-act="close"]').click()
        loc('#caseDates [data-act="caseTodo"]').click()
        self.assertEqual(loc('#drawerBody [name="case_id"]').input_value(),str(self.ids[1]))
        loc('#drawer').evaluate('()=>closeEditor()')
        loc("#caseDates .case-date").first.click()
        self.assertIn("核对庭审材料",loc("#drawerBody").inner_text())
        loc('#drawer').evaluate('()=>closeEditor()')
        home.evaluate("""el=>{
          const snapshot=state.offlineSnapshot;
          const active=snapshot.cases.active.map(item=>({...item,court_contact:serializeContactGroups({
            litigation:[{name:'示例经办人',phone:'020-0000100'+item.id,pinned:true,order:1}]
          },'court')}));
          caseHomeReceiveSnapshot({...snapshot,cases:{active}},{cached:false});
        }""")
        lookup = loc(".widget-search input")
        lookup.fill("示例经办人 青岚")
        home.evaluate("()=>caseHomeRefreshFeeds()")
        self.assertTrue(lookup.evaluate("el=>el===document.activeElement"))
        self.assertEqual(loc('[data-act="widgetCase"]').count(),1)
        self.assertEqual(loc(".widget-copy").get_attribute("data-ref"),"020-0000100"+str(self.ids[2]))
        shot("case-agenda")
        loc('[data-act="widgetCase"]').click()
        self.assertIn("青岚",loc("#dataView h2").inner_text())
        self.assertIn("判决上诉期",loc("#caseDates").inner_text())
        self.assertNotIn("核对庭审材料",loc("#caseDates").inner_text())
        loc(".home-customize").click()
        loc('[data-layout="reset"]').click()
        self.assertEqual(layout(), ["classic","inbox","sched","net"])
        loc('[data-layout="cancel"]').click()
        page.reload()
        loc(".widget-search input").wait_for()
        self.assertEqual(layout(), ["agenda","hearings","todos","contacts"])
        for width in (1024,390):
            page.set_viewport_size({"width":width,"height":800})
            loc(".home-customize").click()
            replace("contacts","deadlines")
            loc('[data-home-view="columns"]').click()
            self.assertEqual(home.evaluate("""el=>[el,...el.querySelectorAll(
              '.home-divider,.head,.vdetails,.home-widget,.widget-list,.participants'
            )].filter(n=>n.scrollWidth>n.clientWidth+1).map(n=>n.className)"""),[])
            loc('[data-layout="cancel"]').click()
        self.assertFalse(errors,errors)

    def test_scroll_hand_cases(self):
        page, frame, errors, _ = self.open_home()
        loc = frame.locator
        loc("#nextDates .dated").first.wait_for()
        bucket = loc("#bucket")
        bucket.evaluate("""el=>{
          const active=Array.from({length:430},(_,i)=>({id:i+100,title:'示例工程合同纠纷第'+(i+1)+'件'}));
          caseHomeReceiveSnapshot({cases:{active}},{cached:false});
        }""")
        self.assertTrue(bucket.evaluate("""el=>{
          const first = el.querySelector('.cardrow'), detail = $('dataView').firstElementChild;
          const event = $('nextDates').firstElementChild;
          first.focus({preventScroll:true});
          caseHomeRefreshFeeds();
          return document.activeElement === first && first.isConnected && event.isConnected && detail.isConnected;
        }"""))
        bucket.evaluate("""el=>{
          el.scrollTop=el.scrollHeight;
        }""")
        loc('[data-stella-case-id="529"] .cardrow').click()
        self.assertIn('第430件',loc("#dataView h2").inner_text())
        self.assertLessEqual(loc('#bucket .liner').count(),60)
        top = bucket.evaluate('el=>el.scrollTop')
        self.assertGreater(top,0)
        bucket.evaluate('()=>caseHomeRefreshFeeds()')
        self.assertAlmostEqual(bucket.evaluate('el=>el.scrollTop'),top,delta=1)
        self.assertEqual(loc('#bucket .chosen').get_attribute('data-stella-case-id'),'529')
        self.assertEqual(loc('#caseHome').evaluate('el=>el.scrollTop'),0)
        loc('#searchQ').press('ArrowUp')
        self.assertIn('第429件',loc('#dataView h2').inner_text())
        loc('#searchQ').fill("第37件")
        self.assertEqual(loc('#bucket .liner').count(),1)
        self.assertIn('第37件',loc('#dataView h2').inner_text())
        loc('#searchQ').press('Escape')
        self.assertEqual(bucket.evaluate('el=>el.scrollTop'),0)
        self.assertFalse(errors,errors)

    def test_home_action_group(self):
        page, frame, errors, _ = self.open_home()
        loc = frame.locator
        actions = loc('.case-actions')
        self.assertEqual(actions.locator('button').evaluate_all('nodes => nodes.map(n => n.dataset.act)'),
                         ['hub', 'detail', 'folder', 'onlineCase'])
        self.assertEqual(actions.locator('small:visible').count(), 4)
        loc('.cardrow').filter(has_text='白榆').click()
        self.assertEqual(actions.locator('button').evaluate_all('nodes => nodes.map(n => n.dataset.ref)'),
                         [str(self.ids[1])] * 4)
        actions.locator('[data-act="detail"]').press('Enter')
        loc('#drawerMask.show').wait_for()
        self.assertIn("白榆", loc("#drawer").inner_text())
        loc('#drawerCloseButton').click()
        loc('#drawerMask').wait_for(state='hidden')
        loc('.home-split').press('Home')
        self.assertEqual(actions.locator('small:visible').count(), 0)
        actions.locator('[data-act="hub"]').click()
        hub = page.locator('.tab-page.active iframe[title="案件中台"]')
        hub.wait_for()
        self.assertEqual(parse_qs(urlsplit(hub.get_attribute('src')).query)['case_id'], [str(self.ids[1])])
        self.assertFalse(errors, errors)

    def test_home_review_contacts(self):
        page, frame, errors, shot = self.open_home(motion="no-preference")
        loc = frame.locator
        item = self.client.get(API + f"cases?case_id={self.ids[0]}").json()
        item["court_contact"] = loc("#caseHome").evaluate("""() => serializeContactGroups({
            litigation: Array.from({length: 5}, (_,i) => ({name:'示例联系人'+i, phone:'020-0000200'+i,
                organization:'示例市其他法院', order:i}))}, 'court')""")
        page.route("**/api/case-manager/cases?case_id=*", lambda r: r.fulfill(json=item))
        loc("#caseHome").evaluate("(_,item)=>caseHomeReceiveSnapshot({cases:{active:[item]}})", item)
        loc("#dataView .unassigned").click()
        section = loc("#case-detail-contacts")
        current = loc('#caseDetailNav [aria-controls="case-detail-contacts"][aria-current="location"]')
        current.wait_for(timeout=2500)
        section.locator('[data-contact-expand][aria-expanded="true"]').wait_for()
        self.assertFalse(section.locator('.contact-table-collapsed').count())
        self.assertIn('示例联系人4', section.inner_text())
        self.assertTrue(section.evaluate("""async el => {
            await Promise.all(document.getElementById('drawer').getAnimations().map(a=>a.finished));
            await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
            const body = document.getElementById('drawerBody').getBoundingClientRect();
            const top = el.getBoundingClientRect().top;
            return top >= body.top-1 && top < body.top+48 && el.hasAttribute('data-case-current');
        }"""))
        shot("review-contacts")
        loc("#drawerCloseButton").click()
        loc("#drawerMask").wait_for(state="hidden")
        loc('.case-actions [data-act="detail"]').click()
        section.locator('[data-contact-expand][aria-expanded="false"]').wait_for()
        self.assertFalse(current.count())
        self.assertFalse(errors, errors)

    def test_home_review_series_contacts(self):
        series = self.client.post(API+"series", json={
            "title":"示例合同系列案", "current_stage":"一审", "children":[{"display_name":"示例乙"}],
            "parties":[{"party_group":"client","name":"示例甲公司"}],
        }).json()
        page, frame, errors, _ = self.open_home()
        loc = frame.locator
        item = self.client.get(API+f"series/{series['id']}?view=public").json()
        item["court_contact"] = loc("#caseHome").evaluate("""() => serializeContactGroups({
            enforcement: Array.from({length:4}, (_,i)=>({name:'示例执行联系人'+i, order:i}))
        },'court')""")
        page.route("**/api/case-manager/series/*?view=public", lambda r: r.fulfill(json=item))
        loc("#caseHome").evaluate("""(_,item)=>caseHomeReceiveSnapshot({cases:{
            active:[{...item,case_kind:'series',current_stage:'一审'}]}})""", item)
        loc('#dataView .unassigned').click()
        loc('.series-public-contact [data-contact-expand][aria-expanded="true"]').wait_for()
        loc('.series-public-index [aria-current="location"]').filter(has_text="共同联系与备忘").wait_for()
        self.assertTrue(loc('.series-public-contact > h3').evaluate("el=>el.getBoundingClientRect().top>=0 && el.getBoundingClientRect().bottom < innerHeight"))
        self.assertFalse(errors, errors)

    def test_home_compressed_number(self):
        page, frame, errors, shot = self.open_home()
        loc = frame.locator
        loc('.home-customize').click()
        loc('[data-home-view="columns"]').click()
        loc('[data-layout="save"]').click()
        loc("#caseHome").evaluate("""() => {
            const example = {...caseHomeSelected(), current_stage:'一审', case_numbers:
                ['一审','诉前调解','财产保全'].map((number_type,i)=>({number_type,
                    case_no:'（2026）例0106'+['民初','民诉前调','财保'][i]+(32543+i)+(i===1?'0':'')+'号',
                    court:'示例市明湖区人民法院'}))};
            caseHomeReceiveSnapshot({cases:{active:[example]}});
        }""")
        group = loc("#caseHome .group")
        facts = loc("#dataView .facts")
        for width, height in [(1470,410),(1360,340),(1080,310),(1080,200),(1360,200),(1470,435)]:
            page.set_viewport_size({"width":width,"height":923})
            group.evaluate("(el,h)=>el.style.flex='0 0 '+h+'px'", height)
            for i in range(3):
                facts.locator(f'.chooser [data-ref="{i}"]').click()
                number = facts.locator('.field .val').first
                self.assertTrue(number.inner_text().endswith(('32543号','325440号','32545号')[i]))
                self.assertTrue(number.evaluate("""el=>{
                    const range = document.createRange();
                    range.selectNodeContents(el);
                    const text = range.getBoundingClientRect(), box = el.getBoundingClientRect();
                    const copy = el.nextElementSibling.getBoundingClientRect();
                    const facts = el.closest('.facts').getBoundingClientRect();
                    return text.width>0 && text.right<=box.right+1 && text.bottom<=box.bottom+1 &&
                        text.left>=box.left-1 && text.right<=copy.left+1 && copy.right<=facts.right+1 &&
                        text.bottom<=facts.bottom+1 &&
                        el.closest('.facts').scrollHeight<=el.closest('.facts').clientHeight+1;
                }"""), (width,height,i))
                if width == 1470 and height == 410 and not i:
                    shot("compressed-number")
        self.assertFalse(errors, errors)

    def test_home_case_folder(self):
        page, frame, errors, _ = self.open_home()
        opened = []

        def open_folder(route):
            opened.append((route.request.method, urlsplit(route.request.url).path))
            if len(opened) == 1:
                return route.fulfill(json={"ok": True})
            return route.fulfill(status=409, json={"detail": "请先为案件绑定本地文件夹"})

        page.route("**/api/case-manager/cases/*/folder-binding/open", open_folder)
        loc = frame.locator
        folder = loc("#dataView").get_by_role("button", name="打开本地案件文件夹")
        loc('#dataView [data-act="stage"][data-ref="1"]').click()
        with page.expect_response("**/folder-binding/open"):
            folder.click()
        self.assertFalse(loc("#drawer.show").is_visible())
        loc("#searchQ").fill("白榆")
        folder.press("Enter")
        loc("#toast.show").filter(has_text="请先为案件绑定本地文件夹").wait_for()
        loc("#caseHome").evaluate("()=>{noteCaseServerFailure(true); enterOfflineMode()}")
        folder.click()
        loc("#toast.show").filter(has_text="连接本地服务").wait_for()
        self.assertEqual(opened, [("POST", f"{API}cases/{cid}/folder-binding/open") for cid in self.ids[:2]])
        self.assertFalse(errors, errors)

    def test_home_summary_whole_rows(self):
        page, frame, errors, shot = self.open_home()
        loc = frame.locator
        card = loc("#dataView")
        card.evaluate("""() => {
            const item = {
                id: 999, title: '示例建设工程施工合同纠纷'.repeat(8),
                parties: Array.from({length: 12}, (_,i) => ({role: i ? '被告' : '原告',
                    name: '示例建设工程有限公司'.repeat(i ? 1 : 6) + i, party_group: i ? 'other' : 'client'})),
                case_numbers: Array.from({length: 10}, (_,i) => ({number_type:'恢复执行',
                    case_no:'（2026）例01执恢' + (3000+i) + '号', court:'示例市明湖区人民法院',
                    handler_contact:'法官示例甲 020-00001234'})),
                court_contact: serializeContactGroups({litigation: Array.from({length: 4}, (_,i) =>
                    ({name:'示例联系人' + i, phone:'020-0000300' + i, pinned:true, order:i}))}, 'court')
            };
            caseHomeReceiveSnapshot({cases:{active:[item]}});
        }""")

        def check_rows():
            problems = card.evaluate("""async el => {
                await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
                const result = [];
                const bounds = el.getBoundingClientRect();
                const boxes = [];
                for (const sel of ['.head','.facts','.people','.contacts','.case-dates','.summary-sections']) {
                    if (!el.querySelector(sel)) continue;
                    const box = el.querySelector(sel).getBoundingClientRect();
                    if (!box.width) continue;
                    if (box.top < bounds.top-1 || box.bottom > bounds.bottom+1 ||
                        box.left < bounds.left-1 || box.right > bounds.right+1) result.push([sel, 'outside']);
                    for (const other of boxes) {
                        if (Math.min(other.right,box.right)-Math.max(other.left,box.left)>1 &&
                            Math.min(other.bottom,box.bottom)-Math.max(other.top,box.top)>1) result.push([sel,'overlap']);
                    }
                    boxes.push(box);
                }
                const actions = [...el.querySelectorAll('.case-actions button')];
                const top = actions[0].getBoundingClientRect().top;
                for (const button of actions) {
                    const r = button.getBoundingClientRect();
                    if (r.top !== top || r.height < 32 || r.right > bounds.right || button.scrollWidth > button.clientWidth+1 ||
                        !button.innerText.trim()) result.push([button.dataset.act,'clipped']);
                }
                const visible = el.querySelector('.summary-sections').offsetWidth;
                for (const sel of ['.people','.contacts']) {
                    const list = el.querySelector(sel);
                    const box = list.getBoundingClientRect();
                    if (visible && !box.width) continue;
                    const rows = Array.from(list.querySelectorAll('.info'), row => row.getBoundingClientRect());
                    if (box.height < rows[0].height - 1) result.push([sel, 'empty']);
                    for (const r of rows) {
                        const visible = Math.min(r.bottom, box.bottom) - Math.max(r.top, box.top);
                        if (visible > 1 && visible < r.height - 1) result.push([sel, visible, r.height]);
                    }
                }
                if (!el.querySelector('.people').offsetHeight && !el.querySelector('.contacts').offsetHeight &&
                    !el.querySelector('.case-dates')?.offsetHeight) result.push('empty section');
                for (const n of [el,el.querySelector('.vdetails')]) {
                    if (n.scrollWidth > n.clientWidth+1 || n.scrollHeight > n.clientHeight+1) result.push('card overflow');
                }
                return result;
            }""")
            self.assertEqual(problems, [], card.bounding_box())

        split = loc(".home-split")
        for key in ["Home", "ArrowDown", "ArrowDown", "ArrowDown", "End"]:
            split.press(key)
            check_rows()
        group = loc("#caseHome .group")
        for height in [282, 304, 321, 336, 340, 386, 410, 474]:
            group.evaluate("(el,h)=>el.style.flex='0 0 '+h+'px'", height)
            check_rows()
        group.evaluate("el=>el.style.removeProperty('flex')")
        for sel in [".people", ".contacts"]:
            card.locator(sel + " .info").last.scroll_into_view_if_needed()
            self.assertGreater(card.locator(sel).evaluate("el=>el.scrollTop"), 0)
        card.evaluate("()=>caseHomeShow(true)")
        check_rows()
        page.set_viewport_size({"width":390,"height":844})
        split.press("Home")
        check_rows()
        loc('.summary-sections [data-ref="contacts"]').click()
        check_rows()
        self.assertTrue(card.locator(".contacts .copy").first.is_visible())
        shot("short-summary")
        self.assertFalse(errors, errors)

    def test_home_reflow_while_resizing(self):
        page, frame, errors, shot = self.open_home()
        loc = frame.locator
        loc("#nextDates .dated").first.wait_for()
        loc(".cardrow").filter(has_text="白榆").click()
        home, split = loc("#caseHome"), loc(".home-split")
        for view,percent in [("classic",41),("columns",43),("agenda",36)]:
            loc(".home-customize").click()
            loc(f'[data-home-view="{view}"]').click()
            loc('[data-layout="save"]').click()
            split.press("End")
            r = split.bounding_box()
            total = sum(loc(s).bounding_box()['height'] for s in ('#caseHome .group', '#homeFeeds'))
            x,y = r['x']+r['width']/2,r['y']+r['height']/2
            page.mouse.move(x,y)
            page.mouse.down()
            page.mouse.move(x,y+total*percent/100-loc('#caseHome .group').bounding_box()['height'],steps=6)
            page.mouse.up()
            split.evaluate("el=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
            self.assertEqual(split.get_attribute('aria-valuenow'),str(percent))
            self.assertTrue(home.evaluate("""el=>{
                const r=n=>n.getBoundingClientRect(), b=r(el.querySelector('#bucket'));
                const chosen=r(el.querySelector('.liner.chosen')), title=r(el.querySelector('#dataView h2'));
                return chosen.height>=57 && chosen.top>=b.top-1 && chosen.bottom<=b.bottom+1 &&
                    title.top-r(el.querySelector('#dataView')).top>=12 &&
                    el.querySelector('.vdetails').scrollHeight<=el.querySelector('.vdetails').clientHeight+1;
            }"""))
            if view=='classic':
                self.assertLess(loc('.facts').bounding_box()['x'],loc('.people').bounding_box()['x'])
            if view=='columns':
                self.assertLess(loc('.people').bounding_box()['x'],loc('.contacts').bounding_box()['x'])
                self.assertLess(loc('.facts').bounding_box()['height'],65)
            if view=='agenda':
                self.assertGreaterEqual(loc('.case-dates').bounding_box()['height'],loc('.case-date').first.bounding_box()['height'])
                loc('.summary-sections [data-ref="contacts"]').press('Enter')
                loc('.contacts .copy').first.click(trial=True)
                home.evaluate('()=>caseHomeShow(true)')
                self.assertTrue(loc('.contacts').is_visible())
                loc('.summary-sections [data-ref="dates"]').click()
                loc('#caseDates [data-act="casePlan"]').click()
                self.assertEqual(loc('#caseHomePanel .dated').count(),2)
                loc('#caseHomePanel [data-act="close"]').click()
            shot('reflow-'+view)
            split.press('Home')
            loc('.summary-sections [data-ref="parties"]').click()
            loc('.people .copy').last.click(trial=True)
            split.press('End')
            loc('.contacts').wait_for(state='visible')
        self.assertFalse(errors,errors)

    def test_home_inbox_return(self):
        page, frame, errors, shot = self.open_home()
        loc = frame.locator
        loc(".inbox .feed .action").first.wait_for()
        source = page.evaluate("tabState.activeTabId")
        page.route("**/qq-mail?*", lambda route: route.fulfill(path=ROOT / "qq-mail.html"))
        scope = {"account_scope":"test-account", "cache_scope":"test-folder"}
        mails = [{"uid":str(i), "date":"2026-12-19 14:00", "from":"office@example.test",
                  "subject":f"示例通知 {i}", "read":True} for i in (32,33)]

        def mailbox(route):
            path = urlsplit(route.request.url).path
            payload = {}
            if path.endswith("/status"):
                payload = dict(scope, ok=True, total=2, latency_ms=2)
            elif path.endswith("/mails"):
                payload = dict(scope, mails=mails)
            elif path.endswith(("/32","/33")):
                payload = dict(scope, **mails[int(path[-2:])-32], body="示例正文", body_render_version=3, attachments=[])
            route.fulfill(json=payload)

        page.route("**/api/qq-mail/**", mailbox)
        page.route("**/judicial-messages/{1,14}", lambda route: route.fulfill(json={
            "id":int(urlsplit(route.request.url).path.split("/")[-1]), "raw_body":"示例开庭短信", "category":"开庭通知",
            "workflow_status":"pending", "case_numbers":[], "documents":[]}))
        loc("#caseHome").evaluate("""() => {
          caseHomeFeed.sms = Array.from({length:22}, (_, i) => ({
            id:i+1, category:'示例开庭通知 '+(i+1), received_at:'2026-12-20 09:00', institution:'示例法院',
            workflow_status:'pending'
          }));
          Object.assign(caseHomeFeed.sms[0],{original_hearing_at:'2026-12-21 10:00', replacement_hearing_at:'2026-12-22 10:00'});
          window.parent.caseHomeMailReminders = () => Array.from({length:20},(_,i)=>({
            title:'示例通知 '+(20+i), due_at:'2026-12-19 14:00', judicial:{case_numbers:[]},
            target:{account:'netease_exmail', cache_scope:'test-folder',uid:20+i},summary:'示例机构'
          }));
          caseHomeRefreshFeeds();
        }""")
        panel = loc("#caseHomePanel.hp-inbox[open]")
        search = panel.locator("input")
        def select_row(kind, ref):
            panel.locator(f'[data-filter="{kind}"]').click()
            search.fill("示例")
            row = panel.locator(f'[data-ref="{ref}"]')
            row.evaluate("el=>el.scrollIntoView({block:'center'})")
            top = panel.locator(".hp-list").evaluate("el=>el.scrollTop")
            self.assertGreater(top, 100)
            row.click()
            return top

        def restored(kind, ref, top):
            panel.wait_for()
            self.assertEqual(search.input_value(), "示例")
            self.assertEqual(panel.locator('[aria-pressed="true"]').get_attribute("data-filter"),kind)
            self.assertEqual(panel.evaluate("()=>document.activeElement.dataset.ref"),ref)
            self.assertAlmostEqual(panel.locator(".hp-list").evaluate("el=>el.scrollTop"),top,delta=1)

        # Direct card, reschedule preview, and full SMS drawer all return to the inbox.
        loc('.inbox [data-ref="sms-1"]').click()
        loc('[data-act="deliverySMS"]').click()
        loc("#drawer.show .jm-raw").wait_for()
        loc("#drawerCloseButton").click()
        panel.wait_for()
        top = select_row("sms","sms-14")
        loc("#drawer.show .jm-raw").wait_for()
        self.assertEqual(loc("#drawer .jm-raw").inner_text(),"示例开庭短信")
        loc("#drawerCloseButton").press("Escape")
        restored("sms","sms-14",top)
        panel.locator('[data-ref="sms-14"]').click()
        loc("#drawer.show #drawerFoot button").first.click()
        restored("sms","sms-14",top)
        remaining = panel.evaluate("()=>caseHomeFeed.sms.filter(row=>row.id!==14)")
        page.route("**/judicial-messages?home=true*", lambda route: route.fulfill(json={"items":remaining}))
        page.route("**/judicial-messages/14/ignore", lambda route: route.fulfill(json={"ok":True}))
        panel.locator('[data-ref="sms-14"]').click()
        page.once("dialog",lambda dialog: dialog.accept())
        loc("#drawer.show #drawerFoot").get_by_text("忽略本条").click()
        panel.wait_for()
        panel.locator('[data-ref="sms-14"]').wait_for(state="detached")
        self.assertTrue(panel.locator('[data-ref="sms-15"]').is_visible())
        self.assertEqual(search.input_value(),"示例")
        self.assertEqual(panel.locator('[aria-pressed="true"]').get_attribute("data-filter"),"sms")
        self.assertAlmostEqual(panel.locator(".hp-list").evaluate("el=>el.scrollTop"),top,delta=1)
        ref = "mail-netease_exmail-test-folder-32"
        top = select_row("mail",ref)
        loc('#caseHomePanel [data-act="close"]').click()
        restored("mail",ref,top)
        row = panel.locator(f'[data-ref="{ref}"]')
        row.click()
        loc('#caseHomePanel [data-act="deliveryMail"]').press("Escape")
        restored("mail",ref,top)
        # The iframe load event can precede completion of mailbox configuration.
        held = []
        page.route("**/api/mcp-servers", lambda route: held.append(route), times=1)
        page.add_init_script("""window.addEventListener('message', event => {
          if (event.data?.type === 'openHomeReminderMail') document.body.dataset.reminderReceived = '1';
        })""")
        for action in ("back","escape","switch","close"):
            row.click()
            loc('[data-act="deliveryMail"]').click()
            if action == "back":
                loc("body[data-reminder-received]").wait_for()
                held.pop().fulfill(json={"servers":[]})
            loc("#detail-subject").filter(has_text="示例通知 32").wait_for()
            back = loc("#detail-back")
            back.wait_for()
            self.assertEqual(back.inner_text(),"返回收件与送达")
            if action == "back":
                shot("inbox-mail")
                back.click()
            elif action == "escape":
                back.press("Escape")
            elif action == "switch":
                page.evaluate("activateCaseHome()")
            else:
                page.evaluate("closeTab(tabState.activeTabId)")
            restored("mail",ref,top)
            self.assertEqual(page.evaluate("tabState.activeTabId"),source)
        panel.locator('[data-act="close"]').click()
        loc("#caseHomePanel").wait_for(state="hidden")
        # A normal mailbox visit has no shortcut to a previous case inbox.
        page.evaluate("openNeteaseExmailTab()")
        loc('[data-uid="33"] .mail-open').click()
        loc("#detail-subject").filter(has_text="示例通知 33").wait_for()
        self.assertFalse(loc("#detail-back").is_visible())
        self.assertFalse(errors,errors)

    def test_case_home(self):
        page, frame, errors, shot = self.open_home()
        self.assertEqual(frame.locator("#bucket .liner").count(), len(self.ids))
        search = frame.locator("#searchQ")
        search.evaluate("""el=>{window.copies = []; Object.defineProperty(navigator,'clipboard',
            {value:{writeText:text=>window.copies.push(text)}})}""")
        loc = frame.locator
        loc("#nextDates .dated").first.wait_for()
        loc("#bucket .cardrow").filter(has_text="松屿").first.click()
        page.mouse.move(67, 70)
        page.wait_for_timeout(200)
        shot("case")

        def navigation_style():
            host = page.locator("#tab-bar").evaluate("""bar => [
                getComputedStyle(document.body).backgroundImage, bar.getBoundingClientRect().height,
                getComputedStyle(bar.querySelector('.workspace-tab-group.active')).borderRadius]""")
            inner = loc("#tabs").evaluate("""tabs => {
                const style = getComputedStyle(tabs);
                const active = tabs.querySelector('.tab.active');
                return [tabs.getBoundingClientRect().top, tabs.clientHeight, style.borderRadius,
                  style.backgroundColor, getComputedStyle(active).color, getComputedStyle(active, '::before').display,
                  document.querySelector('.syncTray').clientHeight, document.querySelector('#offlineStatus svg').clientWidth];
            }""")
            return host, inner

        def assert_card_spacing(tab):
            # Compare the visible edges, including the embedded workspace's own top bar.
            card = loc("#content .jm-hero, #content .calendar-board").first
            card.wait_for()
            # Read the active tab in one evaluation as the iframe can update its host title.
            group_bottom = page.locator("#tab-bar .workspace-tab-group.active:visible").first.evaluate(
                "group => group.getBoundingClientRect().bottom")
            nav = loc("#tabs").bounding_box()
            above = nav["y"] - group_bottom
            below = card.bounding_box()["y"] - nav["y"] - nav["height"]
            self.assertGreater(above, 0)
            self.assertAlmostEqual(above, below, delta=2, msg=(tab, above, below))

        home_style = navigation_style()
        self.assertTrue(loc('#offlineStatus svg').is_visible())
        self.assertIn("020-00001602", loc("#dataView").inner_text())
        self.assertEqual(loc("#dataView .people .info").count(), 3)
        self.assertEqual(loc("#nextDates .dated").count(), 4)
        for days, count in [(14,6),(30,7),(7,4)]:
            loc(f'#ranges [data-ref="{days}"]').click()
            self.assertEqual(loc("#nextDates .dated").count(), count)
        loc('[data-act="plan"]').click()
        self.assertEqual(loc("#caseHomePanel .dated").count(), 4)
        shot("agenda")
        loc("#caseHomePanel .dated").first.click()
        loc("#drawer.show").wait_for()
        shot("event")
        loc("#drawerFoot button").first.click()
        loc("#drawer.show").wait_for(state="hidden")
        search.fill("松屿 书记员电话")
        search.press("Enter")
        self.assertEqual(search.evaluate("()=>window.copies"), [])
        shot("lookup")
        loc('#dataView [data-act="stage"][data-ref="1"]').click()
        search.press("Enter")
        self.assertEqual(search.evaluate("()=>window.copies"), ["020-00001712"])
        with self.db() as con:
            con.execute("UPDATE case_manager_cases SET title=? WHERE id=?", ("松屿建设工程款纠纷（已修改）", self.ids[0]))
        loc(".top-refresh-btn").click()
        loc(".top-refresh-btn[aria-busy]").wait_for(state="detached")
        self.assertIn("已修改", loc("#dataView").inner_text())
        self.assertIn("020-00001712", loc("#dataView").inner_text())
        self.assertNotIn("020-00001602", loc("#dataView").inner_text())
        loc('[data-act="onlineCase"]').click()
        loc('#caseHomePanel .hp-row[data-group="readings"]').wait_for()
        self.assertIn("财保301号", loc("#caseHomePanel").inner_text())
        self.assertIn("待审查", loc("#caseHomePanel").inner_text())
        self.assertNotIn("已通过", loc("#caseHomePanel").inner_text())
        loc('#caseHomePanel [data-act="close"]').click()
        loc('[data-act="filing"]').click()
        self.assertIn("松屿", loc("#caseHomePanel").inner_text())
        loc('#caseHomePanel [data-act="close"]').click()
        search.fill("云舟 法官电话")
        search.press("Enter")
        self.assertEqual(len(search.evaluate("()=>window.copies")), 1)
        search.press("ArrowDown")
        search.press("Enter")
        self.assertEqual(len(search.evaluate("()=>window.copies")), 2)
        search.fill("不存在的示例案件")
        self.assertIn("未找到案件", loc("#bucket").inner_text())
        search.press("Escape")
        loc('#allnav button').click()
        loc('.table-cases').wait_for()
        self.assertEqual(loc("#tabs .active").get_attribute("data-tab"),"cases")
        self.assertIn("案件列表", loc('#tabs .active').inner_text())
        self.assertEqual("案件列表", loc('.list-hero h2').inner_text())
        if os.environ.get("STELLA_HOME_TEST_SCREENSHOTS"):
            loc("#toast.show").wait_for(state="hidden", timeout=4000)
        shot("list")
        assert_card_spacing("cases")
        self.assertEqual(navigation_style(), home_style)
        for tab in ["todos","hearings","preservations","appeals","judicialMessages","caseCalendar"]:
            loc(f'#tabs [data-tab="{tab}"]').click()
            loc(f'#tabs .active[data-tab="{tab}"]').wait_for()
            self.assertEqual(navigation_style(), home_style, tab)
            assert_card_spacing(tab)
            if tab == "todos":
                loc(".table-wrap").get_by_text("核对庭审材料", exact=True).first.wait_for()
                page.mouse.move(67,70)
                shot("todos")
                page.set_viewport_size({"width":1280,"height":800})
                assert_card_spacing(tab)
                page.set_viewport_size({"width":1470,"height":923})
            self.assertTrue(loc("#topAddBtn").is_visible(), tab)
            if tab == "judicialMessages":
                page.mouse.move(67,70)
                shot("sms")
            if tab == "caseCalendar":
                page.set_viewport_size({"width":390,"height":844})
                page.wait_for_timeout(120)
                # Late dashboard totals and the SMS marker used to push the active tab off screen.
                loc('#tabs').evaluate("""() => {
                    const dashboard = state.dashboard;
                    state.dashboard = {counts:{cases:62,todos:12,hearings:6,preservations:15,
                        appeals:1,judicial_messages_pending:103}};
                    renderStats();
                    $('judicialMessageBadge').classList.add('has-new');
                    state.dashboard = dashboard;
                }""")
                page.wait_for_timeout(120)
                self.assertTrue(loc('#tabs').evaluate("""nav => {
                    const a = nav.querySelector('.active').getBoundingClientRect(), b = nav.getBoundingClientRect();
                    return a.left >= b.left && a.right <= b.right - 16;
                }"""))
                loc("#tabs").evaluate("""() => { $('judicialMessageBadge').classList.remove('has-new'); renderStats(); }""")
        def assert_above_bottom_bar(element):
            box = element.bounding_box()
            self.assertLessEqual(box["y"] + box["height"], page.locator("#tab-bar").bounding_box()["y"])
        loc('.mobile-calendar-event').last.wait_for()
        loc('.case-calendar').evaluate('el=>el.scrollTop=el.scrollHeight')
        assert_above_bottom_bar(loc('.mobile-calendar-event').last)
        loc('.mobile-calendar-event').last.click()
        loc('#drawer.show #drawerTitle').filter(has_text="详情").wait_for()
        loc('#drawerFoot button').first.click()
        loc('#tabs [data-tab="judicialMessages"]').click()
        loc('.jm-list').wait_for()
        loc('#tabs').evaluate("""async () => {
            await loadJudicialMessages();
            const jm = state.judicialMessages;
            jm.items = Array.from({length: 10}, (_, i) => ({id:i+1, category:'开庭通知',
                institution:'示例法院', workflow_status:'pending', raw_body_preview:'请核对开庭信息'}));
            jm.total = jm.pageSize * 2;
            renderJudicialMessages();
        }""")
        loc('.jm-card-select').first.check()
        loc('.jm-list').evaluate('el=>el.scrollTop=el.scrollHeight')
        bulk = loc('.jm-bulk-float.is-visible')
        assert_above_bottom_bar(bulk)
        self.assertTrue(bulk.evaluate("""el => [...el.querySelectorAll('button')].every(b =>
            b.scrollHeight <= b.clientHeight && b.scrollWidth <= b.clientWidth)"""))
        pager = loc('.jm-pager').bounding_box()
        self.assertLessEqual(pager['y'] + pager['height'], bulk.bounding_box()['y'])
        shot("sms-mobile")
        # Two clicks before the response must still target the displayed next page.
        sms_pages = "**/case-manager/judicial-messages?page=*"
        page.route(sms_pages, lambda route: route.fulfill(json={"total":100, "items":[
            {"id":51, "workflow_status":"pending", "raw_body_preview":"下一页的短信"}]}))
        loc('.jm-pager button').last.evaluate("button => { button.click(); button.click(); }")
        loc('.jm-card-body').filter(has_text="下一页的短信").wait_for()
        self.assertIn("2/2", loc('.jm-pager').inner_text())
        page.unroute(sms_pages)
        loc('#tabs [data-tab="cases"]').click()
        loc('#mobileFilters .mobile-filter-search').wait_for()
        shot("list-mobile")
        self.assertTrue(loc('#mobileFilters').evaluate("""filters => {
            const bar = filters.closest('.topbar');
            return filters.getBoundingClientRect().top >= document.getElementById('tabs').getBoundingClientRect().bottom
                && bar.scrollWidth <= bar.clientWidth + 1;
        }"""))
        # Keep the pointer away from the host's hover menu when the toolbar moves back to the top.
        page.mouse.move(350,380)
        page.set_viewport_size({"width":1470,"height":923})
        loc('.list-hero [data-apex-page-search]').fill("松屿")
        loc('.list-hero [data-apex-page-search]').press("Alt+5")
        search.wait_for()
        self.assertTrue(search.evaluate("el=>el===document.activeElement"))
        search.press("Escape")
        self.assertEqual(loc('.list-hero [data-apex-page-search]').input_value(),"松屿")
        loc('[data-tab="home"]').click()
        loc('#bucket .liner').first.wait_for()
        loc("#topAddBtn").click()
        loc("#drawer.show").wait_for()
        loc('#drawer.show').evaluate("()=>closeEditor()")
        loc('#drawer.show').wait_for(state="hidden")
        for width,height in [(1470,923),(1280,800),(1024,768),(768,840),(761,840),(760,840),(390,844)]:
            page.set_viewport_size({"width":width,"height":height})
            page.wait_for_timeout(120)
            metrics = loc("#caseHome").evaluate("""el => [el.scrollWidth-el.clientWidth,el.scrollHeight-el.clientHeight,
              ...['#bucket','#dataView','#nextDates'].map(s=>{const t=el.querySelector(s);return t.scrollHeight-t.clientHeight})]""")
            shot(str(width))
            self.assertLessEqual(metrics[0],1,(width,metrics))
            if width>=1024:
                self.assertGreater(metrics[2],0,(width,metrics))
                self.assertLessEqual(max(metrics[:2]+metrics[3:]),1,(width,metrics))
        page.set_viewport_size({"width":1440,"height":900})
        page.evaluate("()=>{document.documentElement.classList.add('dark-mode');document.body.classList.add('dark-mode')}")
        search.evaluate("()=>applyCaseManagerTheme(true)")
        page.wait_for_timeout(200)
        shot("dark")
        dark_fill = loc("#tabs").evaluate("nav => getComputedStyle(nav, '::after').backgroundImage")
        self.assertNotEqual(dark_fill, "none")
        page.set_viewport_size({"width":390,"height":844})
        self.assertEqual(loc("#tabs .active").evaluate("tab => getComputedStyle(tab).backgroundImage"), dark_fill)
        loc("#caseHome").evaluate("el=>el.scrollTop=el.scrollHeight")
        assert_above_bottom_bar(loc("#caseHome .net"))
        shot("dark-mobile")
        loc("#caseHome").evaluate("el=>el.scrollTop=0")
        page.set_viewport_size({"width":1440,"height":900})
        loc('[data-act="deliveryAll"]').click()
        shot("dark-inbox")
        loc('#caseHomePanel [data-act="close"]').click()
        page.evaluate("()=>{document.documentElement.classList.remove('dark-mode');document.body.classList.remove('dark-mode')}")
        search.evaluate("()=>applyCaseManagerTheme(false)")
        # An offline transition must not leave online-only messages or mail on screen.
        search.evaluate("()=>{noteCaseServerFailure(true); enterOfflineMode()}")
        self.assertIn("联网后查看", loc("#homeFeeds .inbox").inner_text())
        self.assertEqual(loc("#bucket .liner").count(), len(self.ids))
        search.fill("松屿 书记员电话")
        self.assertIn("020-00001712", loc("#bucket").inner_text())
        search.press("Escape")
        search.evaluate("()=>applyCaseServerConnection(true)")
        loc("#homeFeeds .inbox .feed button").first.wait_for()
        self.assertGreaterEqual(search.evaluate("()=> offlineApi('/api/case-manager/court-online/status').record_count"),0)
        # Same-stage records must remain distinguishable without pushing contacts off the screen.
        page.set_viewport_size({"width":1470,"height":923})
        search.evaluate("""() => {
          const names = ['恢复执行','再审审查','再审审查','首次执行','二审','执行保全','一审','诉前联调','财产保全','一审'];
          const marks = ['执恢','民申','民申','执','民终','执保','民初','民诉前调','财保','民初'];
          const active = state.offlineSnapshot.cases.active;
          const example = {
            ...active[0], id:999, title:'松屿建设集团有限公司与示例市青禾置业有限公司、示例知衡工程管理有限公司等建设工程施工合同纠纷',
            parties:[...active[0].parties,{role:'被告',name:'示例商贸有限公司'},{role:'第三人',name:'示例设计有限公司'}],
            case_numbers:names.map((name,i)=>({number_type:name,case_no:'（2026）例01'+marks[i]+(30010+i)+'号',
                court:i===9?'示例市临江区人民法院':'示例市明湖区人民法院',handler_contact:'书记员示例甲 020-0000200'+i}))
          };
          caseHomeReceiveSnapshot({cases:{active:[example,...active.slice(1)]}});
          caseHomePick(caseHome.found.findIndex(({c})=>c.id==='999'));
        }""")
        chooser = loc("#dataView .hp-switch")
        self.assertEqual(loc("#dataView .people .info").count(), 5)
        self.assertIn("共 10 项", chooser.inner_text())
        self.assertLessEqual(loc("#dataView").evaluate("el=>el.scrollHeight-el.clientHeight"),1)
        self.assertTrue(loc("#bucket .chosen .descr small").evaluate(
            "el=>el.getBoundingClientRect().height < 25"))
        shot("many")
        self.assertIsNone(chooser.get_attribute("title"))
        menu = loc("#caseHomeStages")
        proc_query = menu.locator("input")
        search.focus()
        chooser.hover()
        menu.wait_for()
        self.assertTrue(search.evaluate("el => document.activeElement === el"))
        self.assertFalse(loc("#caseHomePanel").is_visible())
        self.assertEqual(chooser.get_attribute("aria-expanded"), "true")
        self.assertEqual(menu.locator(".hp-row").count(), 10)
        self.assertEqual(menu.locator(".hp-current").count(), 1)
        self.assertAlmostEqual(menu.bounding_box()["y"], chooser.bounding_box()["y"] + chooser.bounding_box()["height"] + 8, delta=2)
        self.assertTrue(menu.evaluate("""el => {
            const r = el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(r.left + 48, r.top - 4));
        }"""))
        shot("stages")
        proc_query.hover()
        search.hover()
        menu.wait_for(state="hidden")
        self.assertEqual(chooser.get_attribute("aria-expanded"), "false")
        chooser.hover()
        menu.locator(".hp-row").filter(has_text="30010号").click()
        self.assertFalse(menu.is_visible())
        self.assertIn("执恢30010号",loc("#dataView .facts").inner_text())
        chooser.hover()
        menu.wait_for()
        chooser.click()
        self.assertTrue(proc_query.evaluate("el => document.activeElement === el"))
        proc_query.fill("没有的阶段")
        self.assertTrue(menu.locator(".hp-empty").is_visible())
        proc_query.fill("一审")
        proc_query.hover()
        search.hover()
        page.wait_for_timeout(300)
        self.assertEqual(menu.locator(".hp-row:visible").count(), 2)
        search.evaluate("() => caseHomeRows(true)")
        self.assertEqual(proc_query.input_value(), "一审")
        proc_query.press("ArrowDown")
        self.assertTrue(menu.locator(".hp-row:visible").first.evaluate("el=>document.activeElement===el"))
        page.keyboard.press("ArrowDown")
        self.assertTrue(menu.locator(".hp-row:visible").last.evaluate("el=>document.activeElement===el"))
        page.keyboard.press("Escape")
        menu.wait_for(state="hidden")
        self.assertTrue(chooser.evaluate("el=>document.activeElement===el"))
        chooser.press("ArrowDown")
        proc_query.press("Control+f")
        menu.wait_for(state="hidden")
        self.assertTrue(chooser.evaluate("el=>document.activeElement===el"))
        chooser.press("ArrowDown")
        proc_query.fill("一审 30019 临江")
        proc_query.press("Enter")
        self.assertIn("民初30019号",loc("#dataView .facts").inner_text())
        self.assertIn("临江",loc("#dataView .facts").inner_text())
        self.assertIn("020-00002009",loc("#dataView .contacts").inner_text())
        self.assertIn("一审",loc("#bucket .chosen .stage").inner_text())
        self.assertFalse(menu.is_visible())
        loc('#dataView .facts .copy').first.click()
        self.assertIn("民初30019号", search.evaluate("()=>window.copies.at(-1)"))
        if os.environ.get("STELLA_HOME_TEST_SCREENSHOTS"):
            loc("#toast.show").wait_for(state="hidden", timeout=4000)
        chooser.press("Enter")
        self.assertIn("民初30019号",menu.locator(".hp-current").inner_text())
        for width,height in [(1024,768),(390,844),(1470,923)]:
            page.set_viewport_size({"width":width,"height":height})
            chooser.scroll_into_view_if_needed()
            self.assertLessEqual(menu.locator(".hp-list").evaluate("el=>el.scrollWidth-el.clientWidth"),1)
            if width == 390:
                shot("stages-mobile")
            self.assertTrue(menu.evaluate("""async el=>{
                await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
                const r=el.getBoundingClientRect();
                return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight;
            }"""))
        proc_query.press("Escape")
        menu.wait_for(state="hidden")
        # Case pins stay in sheet order even when a court abbreviation and multiple
        # enforcement numbers prevent a unique match. A specific clerk still follows the number.
        page.set_viewport_size({"width":1600,"height":870})
        search.evaluate("""() => {
          const item = caseHomeSelected();
          const court_contact = serializeContactGroups({
            litigation:[{name:'审判员示例甲、书记员示例乙',phone:'020-00003001',pinned:true,order:0}],
            enforcement:[{name:'示例丙法官',organization:'明湖法院',phone:'020-00003002',pinned:true,order:1}]
          },'court');
          const case_numbers = item.case_numbers.map(n => n.number_type === '首次执行' ? {...n,handler_contact:''} : n);
          caseHomeReceiveSnapshot({cases:{active:[{...item,case_numbers,court_contact}]}});
        }""")
        chooser.press("Enter")
        menu.locator(".hp-row").filter(has_text="首次执行").click()
        contacts = loc("#dataView .contacts")
        self.assertEqual(contacts.locator(".val").all_text_contents(), ["审判员示例甲、书记员示例乙","示例丙法官"])
        self.assertEqual(contacts.get_by_role("img", name="已置顶").count(),2)
        self.assertEqual(contacts.locator(".phone").all_text_contents(), ["020-00003001","020-00003002"])
        self.assertLessEqual(loc("#dataView").evaluate("el=>el.scrollHeight-el.clientHeight"),1)
        shot("pinned")
        contacts.locator(".copy").last.click()
        self.assertEqual(search.evaluate("()=>window.copies.at(-1)"),"020-00003002")
        chooser.press("Enter")
        menu.locator(".hp-row").filter(has_text="30019号").click()
        self.assertEqual(contacts.locator(".phone").all_text_contents(), ["020-00003001","020-00003002","020-00002009"])
        search.evaluate("""() => {
          const item = caseHomeSelected();
          const no = caseHome.found[caseHome.index].c.numbers[caseHome.proc].no;
          const titles = ['管辖权异议申请书、代理意见及证据目录','送达通知','材料待核对','事项申请','开庭传票','补充举证通知书',
            '询问笔录','审理进度通知','补充材料','受理通知书','缴费通知','立案通知'];
          const rows = titles.map((title,i)=>({title,kind:['delivery','message','todo','message'][i%4],
            published_at:'2026-12-'+(26-i)+' 14:30',case_number:no,id:300+i,unread:i<2}));
          item.court_online = {records:[...rows,{kind:'message',title:'排除其他程序',case_number:'其他案号'}]};
          caseHomeFeed.court = rows;
          caseHomeFeed.sms = [{id:10,category:'开庭通知',received_at:'2026-12-27 13:44',institution:'示例市临江区人民法院'}];
          window.parent.caseHomeMailReminders = () => [{title:'提交质证意见及补充证据材料的通知',due_at:'2026-12-27 11:30',
            target:{account:'qq_mail',cache_scope:'test',uid:32},summary:'示例仲裁委员会',judicial:{case_numbers:[]}}];
        }""")
        loc('[data-act="onlineCase"]').click()
        loc('#caseHomePanel .hp-row').first.wait_for()
        self.assertNotIn("排除其他程序",loc("#caseHomePanel").inner_text())
        self.assertEqual(loc("#caseHomePanel .hp-row").count(),12)
        if os.environ.get("STELLA_HOME_TEST_SCREENSHOTS"):
            loc("#toast.show").wait_for(state="hidden", timeout=4000)
        shot("court")
        loc('#caseHomePanel [data-filter="message"]').click()
        self.assertEqual(loc("#caseHomePanel .hp-row:visible").count(),6)
        loc('#caseHomePanel [data-act="close"]').click()
        loc('[data-act="deliveryAll"]').click()
        shot("inbox")
        loc('#caseHomePanel [data-filter="mail"]').click()
        self.assertEqual(loc("#caseHomePanel .hp-row:visible").count(),1)
        loc('#caseHomePanel input').fill("质证")
        loc("#caseHomePanel .hp-row:visible").click()
        self.assertIn("打开邮件",loc("#caseHomePanel").inner_text())
        loc('#caseHomePanel [data-act="inboxBack"]').click()
        self.assertEqual(loc('#caseHomePanel input').input_value(),"质证")
        self.assertEqual(loc('#caseHomePanel [data-filter="mail"]').get_attribute('aria-pressed'),'true')
        loc('#caseHomePanel input').fill("")
        loc('#caseHomePanel [data-filter="all"]').click()
        for width,height in [(1024,768),(390,844),(1470,923)]:
            page.set_viewport_size({"width":width,"height":height})
            self.assertLessEqual(loc("#caseHomePanel .hp-list").evaluate("el=>el.scrollWidth-el.clientWidth"),1)
            if width == 390:
                shot("inbox-390")
        loc('#caseHomePanel [data-act="close"]').click()
        search.evaluate("""()=>openCalendarEvent({item_type:'todo',label:'待办',event_type:'团队业务培训',
            due_at:'2027-01-15 14:00',days_left:29})""")
        loc("#drawer.show").wait_for()
        self.assertNotIn("案件名称",loc("#drawerBody").inner_text())
        self.assertNotIn("暂无数据",loc("#drawerBody").inner_text())
        shot("todo")
        loc("#drawerFoot button").first.click()
        loc("#drawer.show").wait_for(state="hidden")
        # A single long record must keep every party, procedure and action reachable.
        search.evaluate("""() => caseHomeReceiveSnapshot({cases:{active:[{
          id: 999, title:'匿名建设工程合同纠纷'.repeat(16),
          parties:Array.from({length:15},(_,i)=>({role:'第三人', name:'匿名公司'.repeat(12)+i})),
          case_numbers:Array.from({length:9},(_,i)=>({number_type:'一审',case_no:'（2026）例01民初'+i+'号',court:'示例法院'}))
        }]}})""")
        self.assertEqual(loc("#bucket .liner").count(), 1)
        self.assertLessEqual(loc("#bucket .liner").bounding_box()["height"], 77)
        self.assertEqual(loc("#dataView .people .info").count(), 15)
        self.assertGreater(loc("#dataView .people").evaluate("el=>el.scrollHeight-el.clientHeight"),0)
        self.assertLessEqual(loc("#dataView").evaluate("el=>el.scrollHeight-el.clientHeight"),1)
        chooser = loc("#dataView .hp-switch")
        self.assertLessEqual(chooser.evaluate("el => el.scrollWidth - el.clientWidth"), 1)
        shot("long")
        loc("#dataView .people .info").last.scroll_into_view_if_needed()
        self.assertGreater(loc("#dataView .people").evaluate("el=>el.scrollTop"),0)
        chooser.click()
        last_stage = menu.locator('[data-act="procedure"]').last
        last_stage.scroll_into_view_if_needed()
        self.assertTrue(last_stage.evaluate("""el => {
            const r = el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(r.left+r.width/2, r.top+r.height/2));
        }"""))
        rect = last_stage.bounding_box()
        page.mouse.click(rect["x"] + rect["width"]/2, rect["y"] + rect["height"]/2)
        self.assertIn("民初8号", loc("#dataView .facts").inner_text())
        for width in [1440,1024,390]:
            page.set_viewport_size({"width": width,"height":850})
            self.assertLessEqual(loc("#caseHome").evaluate("el => el.scrollWidth - el.clientWidth"),1)
            self.assertLessEqual(loc("#dataView").evaluate("el => el.scrollWidth - el.clientWidth"),1)
        search.evaluate("()=>caseHomeReceiveSnapshot({cases:{active:[]}})")
        self.assertIn("暂无在办案件", loc("#bucket").inner_text())
        self.assertNotIn("示例法院", loc("#dataView").inner_text())
        self.assertFalse(errors, errors)

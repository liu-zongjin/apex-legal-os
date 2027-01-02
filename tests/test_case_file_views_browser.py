"""Exercise the complete file page against a synthetic, in-memory organizer."""

import os
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
VIEWS = "/api/case-manager/cases/7/organizer/views"
ORGANIZER_TITLE = "匿名案件 · 工程结算争议及第三批补充证据与鉴定材料审查（测试卷）"


def file(index):
    name = f"样例{index}.txt"
    return dict(
        id=str(index),
        name=name,
        path=name if index == 1 else f"目录/{index}/{name}",
        size=980,
        stages=["一审", "二审"] if index == 1 else ["二审"],
        parties=["委托方" + str(index)],
        kinds=["证据"],
        specials=[],
        available=index != 3,
        ai_supported=True,
        events=[
            dict(date="2026-11-01", label="收到", estimated=False),
            dict(date="2026-11-01", label="转交", estimated=False),
            dict(date="", label="日期不详", estimated=True),
        ]
        if index == 1
        else [],
    )


@unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated browser test")
class CaseFileViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        webkit = os.environ.get("STELLA_TEST_WEBKIT_PATH")
        if webkit:
            executable = Path(webkit).resolve()
            if not executable.match("ms-playwright/webkit-*/pw_run.sh"):
                raise ValueError("Use a Playwright WebKit bundle")
            cls.browser = playwright.webkit.launch(headless=True, executable_path=executable)
        else:
            cls.browser = playwright.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.writes, self.errors, self.loads, self.previews = [], [], [], []
        self.files = [file(i) for i in range(1, 501)]
        self.targets = [
            dict(id="original", label="原件", copy=False),
            dict(id="copy", label="副本 · 工作备份", copy=True),
        ]
        self.rev = 1
        self.conflict = False
        self.bound_path = "/demo"
        self.disk = {"": [dict(file(1), is_directory=False)]}
        self.invalidate_during_lookup = False
        self.missing_copy = False
        self.page = self.browser.new_page(
            locale="zh-CN",
            service_workers="block",
            reduced_motion="reduce",
            viewport={"width": 1440, "height": 900},
        )
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(4000)
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        self.page.route("**/*", self.serve)
        self.page.add_init_script("window.EventSource=class {addEventListener(){} close(){}}")

    def tearDown(self):
        self.assertFalse(self.errors)

    def serve(self, route):
        request = route.request
        # WebKit also routes object URLs for locally rendered PDF pages.
        if request.url.startswith("blob:http://localhost:9876/"):
            return route.continue_()
        url = urlsplit(request.url)
        if url.netloc != "localhost:9876":
            return route.abort()
        path = url.path
        query = parse_qs(url.query)
        if path == "/host":
            return route.fulfill(
                content_type="text/html",
                body="""
                <script>
                window.drafts = [];
                addEventListener("message",event=>{
                  if(event.data?.type==="apex:workbuddy-draft") drafts.push(event.data.draft);
                });
                </script>
                <iframe class="case-files-frame" src="/case-files?case_id=7&title=example"
                        width="1240" height="770"></iframe>""",
            )
        if path.startswith("/api/download-center/"):
            if path.endswith("/file") and request.method == "GET":
                return route.fulfill(content_type="application/zip", body=b"PK")
            return route.fulfill(json=dict(id="download", source="案件文件", name="匿名.zip", status="completed"))
        if path.endswith("/folder-binding"):
            return route.fulfill(json={"real_path": self.bound_path, "bound": True})
        if path.endswith("/local-files/list"):
            directory = query.get("path", [""])[0]
            if directory and self.invalidate_during_lookup:
                self.rev += 1
            return route.fulfill(json={"path": directory, "items": self.disk.get(directory, [])})
        if path.endswith("/local-files/search"):
            return route.fulfill(json={"items": [dict(file(1), is_directory=False)]})
        if path.endswith("/organizer/home"):
            return route.fulfill(
                json=dict(title="匿名案件", bound="/demo", history=[], models=dict(items=[], default_model=""),
                          last_view=getattr(self, "latest", None))
            )
        if path == VIEWS + "/preview":
            self.previews.append((query["target"][0], query["id"][0]))
            return route.fulfill(json={"preview_kind": "text", "content": "预览 " + " ".join(self.previews[-1])})
        if request.method != "GET":
            payload = request.post_data_json
            self.writes.append((path, payload))
            if path.endswith("/local-files/preview"):
                return route.fulfill(json={"preview_kind": "text", "content": "文件内容 " + payload["path"]})
            if path.endswith("/local-files/rename"):
                old, new = payload["path"], payload["new_name"]
                parent, slash, _ = old.rpartition("/")
                item = next(f for f in self.disk[parent] if f["path"] == old)
                item.update(name=new, path=parent + slash + new)
                return route.fulfill(json={"old_path": old, "path": item["path"]})
            if path == VIEWS + "/export":
                return route.fulfill(content_type="application/zip", body=b"PK")
            if path == VIEWS + "/selection":
                if payload["revision"] != self.rev:
                    return route.fulfill(status=409, json={"detail": "文件版本已变化，请刷新后核对"})
                return route.fulfill(json=dict(files=[item for item in self.files if item["id"] in payload["ids"]]))
            if path == VIEWS + "/edit":
                if self.conflict or payload["revision"] != self.rev:
                    self.rev += 1
                    return route.fulfill(status=409, json={"detail": "分类已更改，请刷新重试"})
                self.rev += 1
                if payload["action"] == "undo":
                    self.files = [file(i) for i in range(1, 501)]
                for row in self.files:
                    if row["id"] not in payload.get("ids", []):
                        continue
                    tags = row[payload["field"]]
                    if payload["action"] != "add":
                        tags.remove(payload.get("previous", payload["value"]))
                    if payload["action"] != "remove":
                        tags.append(payload["value"])
        if path in (VIEWS, VIEWS + "/edit"):
            target = payload["target"] if request.method == "POST" else query.get("target", ["original"])[0]
            self.loads.append(target)
            if not self.targets:
                return route.fulfill(
                    json=dict(revision=0, targets=[], target="", items=[], can_undo=False, error="")
                )
            if self.missing_copy and target == "copy":
                return route.fulfill(
                    json=dict(
                        revision=self.rev,
                        targets=self.targets,
                        target=target,
                        items=[dict(file(1), available=False)],
                        error="副本目录已变化",
                    )
                )
            return route.fulfill(
                json=dict(
                    revision=self.rev,
                    targets=self.targets,
                    batch=getattr(self, "latest", {}).get("id", ""),
                    target=target,
                    items=self.files + [self.files[0]],
                    can_undo=self.rev > 1,
                )
            )
        if path.startswith("/api/"):
            return route.fulfill(json={})
        name = "case-files.html" if path == "/case-files" else path.removeprefix("/static/")
        asset = (FRONTEND / name).resolve()
        if asset.is_relative_to(FRONTEND) and asset.is_file():
            return route.fulfill(path=asset)
        return route.fulfill(status=404, body="")

    def visit(self, extra=""):
        self.page.goto("http://localhost:9876/case-files?case_id=7&title=" + "匿名案件" * 8 + extra)
        self.page.locator(".column").wait_for()
        return self.page

    def choose(self, selector, label):
        self.page.locator(selector).click()
        self.page.locator(".settings-choices [role=option]").filter(has_text=label).click()

    def test_completed_case_reopens_views_and_separates_hints_from_receipts(self):
        self.files = self.files[:3]
        self.latest = dict(id="test1", target="original")
        self.files[0].update(events=[], links=["原告 · 甲公司"], parties=["来源待核"],
                             link_reason="文件名含甲公司")
        self.files[1].update(specials=["管辖权异议"], events=[
            dict(date="2026-06-30", label="文件名标注日期", marker=True, estimated=False)
        ])
        p = self.page
        p.goto("http://localhost:9876/case-files?case_id=7")
        p.locator("[data-view=kinds][aria-pressed=true]").wait_for()
        p.locator("#cfvFiles .apf-open").first.wait_for()
        self.assertIn("3 份 · 1 条日期线索", p.inner_text("#cfvTotal"))
        p.locator("[data-view=events]").click()
        self.assertIn("样例2", p.locator("#cfvFiles .apf-open").first.inner_text())
        p.locator("[data-view=parties]").click()
        p.locator('[data-key="原告 · 甲公司"]').click()
        self.assertIn("文件名含甲公司", p.locator("#cfvFiles").inner_text())
        p.locator("#cfvFiles .apf-open").first.click()
        p.locator("[data-view=specials]").click()
        self.assertIn("全部专项材料 · 1 份", p.inner_text("#cfvCount"))
        p.locator('[data-key=""]').click()
        self.assertIn("无专项标记 · 2 份", p.inner_text("#cfvCount"))
        p.reload()
        p.locator("[data-view=specials][aria-pressed=true]").wait_for()
        p.locator("#cfvFiles .apf-open").first.wait_for()
        # The hub sends a generic request with no pinned result. Respect the
        # preference only for the batch actually returned by the catalog.
        p.evaluate("StellaFileViews.openResult({caseId:7,view:'kinds',target:''})")
        p.locator("#cfvFiles .apf-open").first.wait_for()
        self.assertTrue(p.locator("[data-view=specials][aria-pressed=true]").is_visible())
        self.latest["id"] = "test2"
        p.evaluate("StellaFileViews.openResult({caseId:7,view:'kinds',target:''})")
        p.locator("#cfvFiles .apf-open").first.wait_for()
        self.assertTrue(p.locator("[data-view=kinds][aria-pressed=true]").is_visible())
        p.locator("[data-view=disk]").click()
        p.reload()
        p.locator(".file-row").wait_for()
        self.assertTrue(p.locator("[data-view=disk][aria-pressed=true]").is_visible())
        self.assertFalse(self.writes)

    def test_events_identity_filtering_bounds_and_disk_isolation(self):
        p = self.visit()
        p.locator(".file-row").click()
        p.locator("[data-view=events]").click()
        p.locator('[data-key="2026-11-01"]').click()
        self.assertIn("500 份 · 3 次事件", p.inner_text("#cfvTotal"))
        self.assertIn("1 份 / 2 次事件", p.inner_text("#cfvCount"))
        p.locator("#cfvFiles .apf-open").click()
        p.get_by_text("预览 original 1", exact=True).wait_for()
        self.assertIn("推定", p.inner_text("#cfvInfo"))
        p.locator("#cfvExpand").click()
        p.locator("#previewBody .preview-text").wait_for()
        p.keyboard.press("Escape")
        p.locator("[data-view=parties]").click()
        self.assertLessEqual(p.locator("#cfvGroups button").count(), 51)
        p.fill("#cfvFindGroup", "委托方231")
        p.locator('[data-key="委托方231"]').click()
        p.locator("#cfvFiles .apf-check").check()
        p.locator("#cfvFiles .apf-open").click()
        p.get_by_text("预览 original 231", exact=True).wait_for()
        p.fill("#cfvFindFile", "样例231")
        p.locator("[data-view=kinds]").click()
        self.assertEqual(p.input_value("#cfvFindFile"), "样例231")
        self.assertTrue(p.locator("#cfvFiles .apf-check").is_checked())
        self.assertEqual(self.previews.count(("original", "231")), 1)
        p.locator("[data-view=disk]").click()
        p.locator("[data-view=specials]").click()
        p.locator("#cfvRefresh:enabled").wait_for()
        self.assertEqual(p.input_value("#cfvFindFile"), "样例231")
        self.assertTrue(p.locator("#cfvFiles .apf-check").is_checked())
        self.assertEqual(p.inner_text("#cfvPreview"), "预览 original 231")
        self.assertEqual(self.previews.count(("original", "231")), 1)
        p.fill("#cfvFindFile", "")
        self.assertLessEqual(p.locator("#cfvFiles .apf-row").count(), 50)
        p.fill("#cfvFindFile", "目录/208/")
        self.assertIn("样例208", p.inner_text("#cfvFiles"))
        self.assertTrue(p.locator("#toolbar").is_hidden())
        for key in ("Control+x", "Control+v", "Control+o", "Backspace"):
            p.locator("#cfvSelected").focus()
            p.keyboard.press(key)
        p.evaluate("document.body.dispatchEvent(new Event('paste',{bubbles:true,cancelable:true}))")
        p.locator("[data-view=disk]").click()
        p.locator("#askBtn:enabled").wait_for()
        self.assertIn("样例1", p.inner_text("#selectionSummary"))
        self.assertEqual(self.writes, [])

    def test_scroll_through_all_groups_files_and_checks_without_paging(self):
        p = self.visit()
        p.locator("[data-view=parties]").click()
        first = p.locator('#cfvFiles [data-id="1"] .apf-check')
        last = p.locator('#cfvFiles [data-id="500"] .apf-check')
        first.check()
        for host in ("#cfvFiles", "#cfvGroups"):
            p.locator(host).evaluate("el => el.scrollTop = el.scrollHeight")
        last.check()
        p.locator('[data-key="委托方500"]').wait_for()
        self.assertLessEqual(p.locator("#cfvFiles .apf-row").count(), 50)
        self.assertLessEqual(p.locator("#cfvGroups button").count(), 51)
        self.assertIn("2 份", p.inner_text("#cfvSelected"))
        last.press("Home")
        first.and_(p.locator(":focus")).wait_for()
        self.assertTrue(first.is_checked())
        p.keyboard.press("End")
        last.and_(p.locator(":focus")).wait_for()
        self.assertTrue(last.is_checked())
        p.locator('[data-key="委托方500"]').click()
        self.assertEqual(p.locator("#cfvFiles .apf-row").count(), 1)
        self.assertTrue(last.is_checked())
        p.fill("#cfvFindFile", "样例500")
        p.locator("#cfvSelected").click()
        self.assertEqual(p.locator("#cfvFiles .apf-row").count(), 2)
        self.assertTrue(first.is_checked())
        self.assertTrue(last.is_checked())
        p.fill("#cfvFindFile", "样例1")
        self.assertIn("1 / 2 份", p.inner_text("#cfvCount"))
        p.locator("#cfvEdit").click()
        self.assertIn("1 份在当前列表之外", p.inner_text("#dialogText"))
        p.locator("#dialogCancel").click()
        p.locator("#cfvSelected").click()
        self.assertEqual(p.input_value("#cfvFindFile"), "样例500")
        self.assertTrue(last.is_checked())
        self.assertFalse(self.writes)

    def test_scrolled_selection_survives_viewport_changes_and_drag(self):
        p = self.visit()
        p.locator("[data-view=stages]").click()
        p.locator('[data-key="二审"]').click()
        p.locator('.apf-row[data-id="2"] .apf-check').check()
        p.locator("#cfvFiles").evaluate("el => el.scrollTop = el.scrollHeight")
        tail = p.locator('.apf-row[data-id="500"]')
        tail.locator(".apf-check").check()
        p.set_viewport_size({"width": 1024, "height": 640})
        tail.drag_to(p.locator('[data-key="一审"]'))
        p.locator('[data-key="一审"] small').get_by_text("3", exact=True).wait_for()
        self.assertEqual(len(self.writes), 1)
        endpoint, change = self.writes[0]
        self.assertEqual(endpoint, VIEWS + "/edit")
        self.assertEqual(change["ids"], ["2", "500"])
        self.assertEqual(change["value"], "一审")
        self.assertEqual(change["action"], "add")

    def test_one_document_in_two_groups_never_includes_unchecked_neighbours(self):
        self.files = [
            dict(file(1), stages=["甲", "乙"]),
            dict(file(2), stages=["甲"]),
            dict(file(3), stages=["乙"], available=True),
        ]
        self.files[0]["events"] = self.files[0]["events"][:2]
        self.page.goto("http://localhost:9876/host")
        p = self.page.frame_locator("iframe")
        p.locator("[data-view=stages]").click()
        p.locator('[data-key="甲"]').click()
        self.assertIn("全案 3 份", p.locator("#cfvTotal").inner_text())
        self.assertIn("甲 · 2 份", p.locator("#cfvCount").inner_text())
        p.locator('.apf-row[data-id="1"] .apf-check').check()
        p.locator('[data-key="乙"]').click()
        self.assertIn("乙 · 2 份", p.locator("#cfvCount").inner_text())
        self.assertTrue(p.locator('.apf-row[data-id="1"] .apf-check').is_checked())
        p.locator('.apf-row[data-id="1"] .apf-check').check()
        self.assertIn("1 份", p.locator("#cfvSelected").inner_text())
        p.locator("[data-view=events]").click()
        p.locator('[data-key="2026-11-01"]').click()
        self.assertIn("1 份 / 2 次事件", p.locator("#cfvCount").inner_text())
        for button in ("cfvOpenSelected", "cfvExport", "cfvTask"):
            p.locator("#" + button).click()
            self.assertEqual(p.locator("#cfvBatchList").inner_text(), self.files[0]["path"])
            p.locator("#dialogConfirm").click()
            p.locator("#dialogMask").wait_for(state="hidden")
        self.page.wait_for_function("window.drafts.length===1")
        selection = {"target": "original", "revision": 1, "ids": ["1"]}
        self.assertEqual(
            self.writes,
            [
                (VIEWS + "/open", {"target": "original", "id": "1"}),
                (VIEWS + "/export", selection),
                (VIEWS + "/selection", selection),
            ],
        )
        self.assertEqual(
            self.page.evaluate("drafts"),
            [dict(kind="custom", limited=True, caseId=7, caseTitle="example", paths=[self.files[0]["path"]])],
        )

    def test_cross_group_edits_drag_and_undo_do_not_send_paths(self):
        p = self.visit()
        p.locator("[data-view=stages]").click()
        p.locator('[data-key="一审"]').click()
        p.locator('.apf-row[data-id="1"] .apf-check').check()
        p.locator('[data-key="二审"]').click()
        p.locator('.apf-row[data-id="2"] .apf-check').check()
        p.locator("#cfvSelected").click()
        self.assertEqual(p.locator("#cfvFiles .apf-row").count(), 2)
        p.locator("#cfvEdit").click()
        p.fill("#cfvValue", "复核")
        p.locator("#dialogConfirm").click()
        p.locator('[data-key="复核"]').wait_for()
        self.assertEqual(
            self.writes[-1],
            (
                VIEWS + "/edit",
                {
                    "action": "add",
                    "ids": ["1", "2"],
                    "field": "stages",
                    "value": "复核",
                    "revision": 1,
                    "target": "original",
                },
            ),
        )
        p.locator('[data-key="复核"]').click()
        p.locator("#cfvEdit").click()
        self.choose("#cfvAction", "更正分类")
        p.fill("#cfvValue", "执行")
        p.locator("#dialogConfirm").click()
        p.locator('[data-key="执行"]').wait_for()
        self.assertEqual(self.writes[-1][1]["previous"], "复核")
        p.locator('[data-key="执行"]').click()
        p.locator("#cfvEdit").click()
        self.choose("#cfvAction", "移除分类")
        p.locator("#dialogConfirm").click()
        p.locator('[data-key="执行"]').wait_for(state="detached")
        self.assertEqual(self.writes[-1][1]["action"], "remove")
        p.locator("#cfvClear").click()
        p.locator('[data-key="二审"]').click()
        p.locator('.apf-row[data-id="2"]').drag_to(p.locator('[data-key="一审"]'))
        p.locator('[data-key="一审"] small').get_by_text("2", exact=True).wait_for()
        self.assertEqual(self.writes[-1][1]["ids"], ["2"])
        self.assertEqual(self.writes[-1][1]["action"], "add")
        p.locator("#cfvUndo").click()
        p.locator('[data-key="一审"] small').get_by_text("1", exact=True).wait_for()
        self.assertEqual(self.writes[-1][1], {"action": "undo", "target": "original", "revision": 5})
        self.assertEqual({path for path, _ in self.writes}, {VIEWS + "/edit"})

    def test_copy_open_reveal_and_narrow_layout(self):
        long_name = "补充鉴定意见书与送达凭证" * 6 + ".docx"
        self.files[2].update(name=long_name, path="证据/" * 8 + long_name)
        p = self.visit()
        p.locator("[data-view=specials]").click()
        p.locator('.apf-row[data-id="2"] .apf-check').check()
        self.choose("#cfvTarget", "工作备份")
        p.locator('.apf-row[data-id="1"] .apf-open').click()
        p.get_by_text("预览 copy 1", exact=True).wait_for()
        self.assertTrue(p.is_hidden("#cfvInFolder"))
        self.assertTrue(p.is_disabled("#cfvSelected"))
        p.get_by_role("button", name="打开副本").click()
        p.get_by_role("button", name="定位副本").click()
        p.locator('.apf-row[data-id="3"] .apf-open').click()
        self.assertIn(long_name, p.locator("#cfvName").get_attribute("title"))
        self.assertTrue(p.is_disabled("#cfvOpen"))
        self.assertTrue(p.is_disabled("#cfvReveal"))
        self.assertEqual(
            self.writes, [(VIEWS + "/" + action, {"id": "1", "target": "copy"}) for action in ("open", "reveal")]
        )
        for width in [1440, 1024, 891, 890, 768, 390, 320]:
            p.set_viewport_size({"width": width, "height": 768})
            p.emulate_media(color_scheme="dark" if width in (1024, 768, 390) else "light")
            self.assertTrue(
                p.evaluate("""() => document.documentElement.scrollWidth <= innerWidth &&
                ['.app','#cfvPanes','#cfvWorkspace','.cfv-tools','#cfvNav','#cfvInspector'].every(s=>{
                  const e=document.querySelector(s);return e.scrollWidth <= e.clientWidth+1 && e.clientHeight>0;
                })"""),
                width,
            )

    def test_narrow_preview_keyboard_returns_to_the_list_and_reexpands(self):
        p = self.visit()
        p.set_viewport_size({"width": 390, "height": 780})
        p.locator("[data-view=stages]").click()
        first = p.locator('.apf-row[data-id="1"] .apf-open')
        first.press("Enter")
        p.get_by_text("预览 original 1", exact=True).wait_for()
        self.assertTrue(p.evaluate("cfvInspector.contains(document.activeElement)"))
        p.keyboard.press("Tab")
        self.assertFalse(p.evaluate("Boolean(document.activeElement.closest('.cfv-pane'))"))
        p.keyboard.press("Escape")
        p.locator("#cfvInspector").wait_for(state="hidden")
        first.and_(p.locator(":focus")).wait_for()
        p.locator('.apf-row[data-id="1"] .apf-check').check()
        first.click()
        p.locator("#cfvSelected").click()
        p.locator("#cfvInspector").wait_for(state="hidden")
        first.click()
        p.locator("#cfvCollapse").click()
        p.set_viewport_size({"width": 1120, "height": 720})
        p.locator("#cfvOpen:enabled").wait_for()
        self.assertTrue(p.is_visible("#cfvExpand"))
        self.assertEqual(p.inner_text("#cfvPreview"), "预览 original 1")
        self.assertFalse(self.writes)

    def test_disk_drop_requires_local_drag_and_explicit_confirmation(self):
        self.disk[""] = [
            dict(file(1), path="样例1.txt", is_directory=False),
            dict(name="收件", path="收件", is_directory=True),
        ]
        p = self.visit()
        src = p.locator('.file-row[data-path="样例1.txt"]')
        dst = p.locator('.file-row[data-path="收件"]')
        dst.evaluate("""el => {
          const dataTransfer = new DataTransfer();
          dataTransfer.setData("text/case-file-paths", JSON.stringify(["样例1.txt"]));
          el.dispatchEvent(new DragEvent("drop", {dataTransfer, bubbles:true, cancelable:true}));
        }""")
        self.assertTrue(p.is_hidden("#dialogMask"))
        self.assertFalse(self.writes)
        src.drag_to(dst)
        p.locator("#dialogMask").wait_for()
        self.assertIn("收件", p.inner_text("#dialogMask"))
        self.assertFalse(self.writes)
        p.locator("#dialogCancel").click()
        self.assertFalse(self.writes)
        src.drag_to(dst)
        p.locator("#dialogConfirm").click()
        p.locator("#dialogMask").wait_for(state="hidden")
        self.assertEqual(
            self.writes,
            [("/api/case-manager/cases/7/local-files/move", {"paths": ["样例1.txt"], "target_directory": "收件"})],
        )

    def test_disk_keyboard_actions_and_refresh_of_missing_file(self):
        self.bound_path = r"C:\案件\测试归档"
        self.page.add_init_script("""Object.defineProperty(navigator, 'platform', {value:'Win32'});
            Object.defineProperty(navigator, 'userAgent', {value:'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'});
        """)
        self.disk[""] = [dict(file(1), path="样例1.txt", is_directory=False)]
        p = self.visit()
        p.locator(".file-row .disk-check").check()
        p.locator("#diskPreview").press("Enter")
        p.locator("#previewBody").get_by_text("文件内容 样例1.txt").wait_for()
        p.keyboard.press("Escape")
        p.locator("#diskMore").click()
        self.assertNotIn("访达", p.inner_text("#diskPopover"))
        self.assertIn("回收站", p.inner_text("#trashBtn"))
        p.locator("#trashBtn").press("Enter")
        p.locator("#dialogMask").wait_for()
        self.assertIn("样例1.txt", p.inner_text("#dialogMask"))
        self.assertFalse(p.locator("[data-inline-rename]").count())
        p.locator("#dialogCancel").press("Enter")
        p.locator("#dialogMask").wait_for(state="hidden")
        self.disk[""].clear()
        p.evaluate("refreshColumns()")
        self.assertEqual(p.evaluate("selectedItems().map(i=>i.path)"), [])
        self.assertTrue(p.is_disabled("#trashBtn"))
        self.assertEqual(self.writes, [("/api/case-manager/cases/7/local-files/preview", {"path": "样例1.txt"})])

    def test_browsing_does_not_select_a_parent_or_drop_explicit_checks(self):
        self.disk = {
            "": [dict(name="附件", path="附件", is_directory=True), dict(file(1), is_directory=False)],
            "附件": [
                dict(name="已核对", path="附件/已核对", is_directory=True),
                dict(file(2), path="附件/样例2.txt", is_directory=False),
            ],
        }
        p = self.visit()
        p.locator('.file-row[data-path="样例1.txt"] .disk-check').check()
        folder = p.locator("#workspace").get_by_role("button", name="附件", exact=True)
        folder.click()
        p.locator('.file-row[data-path="附件/样例2.txt"] .disk-check').check()
        self.assertFalse(p.locator('.file-row[data-path="附件"] .disk-check').is_checked())
        self.assertEqual(p.evaluate("selectedItems().map(i=>i.path)"), ["样例1.txt", "附件/样例2.txt"])
        self.assertIn("2 项", p.inner_text("#selectionSummary"))
        p.locator("#moveBtn").click()
        p.locator('#moveFolders [data-to="附件"]').click()
        p.locator('#moveFolders [data-to="附件/已核对"]').click()
        p.locator("#moveFolders .empty").wait_for()
        self.assertTrue(p.is_enabled("#dialogConfirm"))
        self.assertIn("已核对", p.inner_text("#moveTarget"))
        p.keyboard.press("Escape")
        p.locator("#diskClear").click()
        p.locator('.file-row[data-path="附件/样例2.txt"] .apf-open').click()
        folder.click()
        self.assertEqual(p.locator(".disk-check:checked").count(), p.evaluate("selectedItems().length"))
        self.assertEqual(p.is_visible("#diskOptions"), bool(p.evaluate("selectedItems().length")))
        self.assertFalse(self.writes)

    def test_shift_selection_follows_visible_search_order_and_failure_clears_it(self):
        p = self.visit()
        hits = [dict(file(i), path=f"样例{i}.txt", is_directory=False) for i in (3, 1, 4, 2)]
        p.route("**/local-files/search?**", lambda route: route.fulfill(json={"items": hits}))
        p.fill("#fileSearch", "样例")
        p.locator(".search-row").first.wait_for()
        p.locator("#sortDirection").click()
        rows = p.locator(".search-row")
        expected = [f"样例{i}.txt" for i in (4, 3, 2, 1)]
        self.assertEqual(rows.evaluate_all("els => els.map(e=>e.dataset.path)"), expected)
        rows.nth(0).locator(".apf-open").click()
        rows.nth(2).locator(".apf-open").click(modifiers=["Shift"])
        self.assertEqual(p.evaluate("selectedItems().map(i=>i.path)"), expected[:3])
        self.assertEqual(p.locator(".search-row .disk-check:checked").count(), 3)
        p.route("**/local-files/search?**", lambda route: route.fulfill(status=503, json={"detail": "无法搜索"}))
        with p.expect_response(lambda r: "/local-files/search" in r.url and r.status == 503):
            p.fill("#fileSearch", "证据")
        p.locator("#workspace .empty").get_by_text("搜索失败", exact=False).wait_for()
        rows.first.wait_for(state="detached")
        self.assertEqual(p.evaluate("selectedItems().length"), 0)
        self.assertTrue(p.is_hidden("#diskOptions"))
        self.assertFalse(self.writes)

    def test_reopen_checked_item_for_rename_after_browsing_and_refresh(self):
        self.disk = {
            "": [dict(name=d, path=d, is_directory=True) for d in ("卷一", "卷二")],
            "卷一": [dict(file(1), path="卷一/样例1.txt", is_directory=False)],
            "卷二": [],
        }
        p = self.visit()
        p.locator('.file-row[data-path="卷一"] .apf-open').click()
        p.locator('.file-row[data-path="卷一/样例1.txt"] .disk-check').check()
        p.locator('.file-row[data-path="卷二"] .apf-open').click()
        p.locator('.column[data-column-path="卷二"]').wait_for()
        p.evaluate("refreshColumns()")
        self.assertEqual(p.evaluate("selectedItems().map(i=>i.path)"), ["卷一/样例1.txt"])
        p.locator("#renameBtn").click()
        p.locator("[data-inline-rename]").wait_for()
        self.assertEqual(p.locator("[data-inline-rename]").input_value(), "样例1.txt")
        p.locator("[data-inline-rename-action=cancel]").click()
        self.assertTrue(p.locator('.file-row[data-path="卷一/样例1.txt"] .disk-check').is_checked())
        self.assertFalse(self.writes)

    def test_root_read_failure_can_retry_without_rebinding(self):
        p = self.visit()
        p.locator(".file-row .disk-check").check()
        p.route("**/local-files/list?**", lambda r: r.fulfill(status=503, json={"detail": "离线"}), times=1)
        p.locator("#diskRefresh").click()
        retry = p.get_by_role("button", name="重新连接")
        retry.wait_for()
        self.assertFalse(p.is_visible("#diskOptions"))
        self.assertEqual(p.evaluate("selectedItems().length"), 0)
        retry.click()
        p.locator(".file-row").wait_for()
        self.assertTrue(p.is_visible("#cfvOrganize"))
        self.assertFalse(self.writes)

    def test_new_folder_click_supersedes_an_inflight_read(self):
        self.disk = {
            "": [dict(name=d, path=d, is_directory=True) for d in ("卷一", "卷二")],
            "卷一": [dict(file(1), path="卷一/样例1.txt", is_directory=False)],
            "卷二": [dict(file(2), path="卷二/样例2.txt", is_directory=False)],
        }
        p = self.visit()
        # Hold both responses. The first click returns after the second click
        # but before the second response, which must still win.
        p.evaluate("""() => {
          const read = window.readColumn;
          window.release = {};
          window.readColumn = async (...args) => {
            const result = await read(...args);
            if (result.path) await new Promise(done => window.release[result.path] = done);
            return result;
          };
        }""")
        for directory in ("卷一", "卷二"):
            p.locator("#workspace").get_by_role("button", name=directory, exact=True).click()
            p.wait_for_function("name => Boolean(window.release[name])", arg=directory)
        p.evaluate("window.release['卷一']()")
        self.assertFalse(p.locator('.column[data-column-path="卷一"]').count())
        p.evaluate("window.release['卷二']()")
        p.locator('.file-row[data-path="卷二/样例2.txt"]').wait_for()
        self.assertEqual(p.locator("#columns .column").count(), 2)
        self.assertFalse(self.writes)

    def test_batch_cut_rejects_same_destination_names_before_moving(self):
        self.disk = {
            "": [
                dict(name=d, path=d, is_directory=True) for d in ("原件", "归档")
            ] + [dict(name="同名.txt", path="同名.txt", is_directory=False)],
            "原件": [dict(name="同名.TXT", path="原件/同名.TXT", is_directory=False)],
        }
        p = self.visit()
        p.locator('.file-row[data-path="同名.txt"] .disk-check').check()
        p.locator('.file-row[data-path="原件"] .apf-open').click()
        p.locator('.file-row[data-path="原件/同名.TXT"] .disk-check').check()
        p.locator("#diskMore").click()
        p.locator("#diskCut").click()
        p.locator('.file-row[data-path="归档"] .apf-open').click()
        p.locator('.column[data-column-path="归档"]').wait_for()
        p.locator("#diskMore").click()
        p.locator("#diskPaste").click()
        p.locator("#toast").get_by_text("同名", exact=False).wait_for()
        self.assertFalse(self.writes)

    def test_mouse_can_save_an_inline_rename(self):
        p = self.visit()
        p.set_viewport_size({"width": 390, "height": 780})
        p.locator(".file-row .apf-open").click()
        p.locator("#renameBtn").click()
        p.locator("#workspace [data-inline-rename]").fill("已核对的收件记录.txt")
        p.locator("#workspace [data-inline-rename-action=save]").click()
        p.locator('.file-row[data-path="已核对的收件记录.txt"]').wait_for()
        self.assertEqual(self.writes, [
            ("/api/case-manager/cases/7/local-files/rename", {"path": "样例1.txt", "new_name": "已核对的收件记录.txt"})
        ])

    def test_closing_preview_discards_an_already_received_late_response(self):
        self.disk[""] = [dict(file(i), path=f"样例{i}.txt", is_directory=False) for i in (1, 2)]
        p = self.visit()
        # Reproduce a request that has already received its data when the user
        # closes the preview, so aborting the network alone is insufficient.
        p.evaluate("""() => {
          const read = window.api;
          window.api = async (...args) => {
            const result = await read(...args);
            if (result.content === '文件内容 样例1.txt') {
              await new Promise(resolve => window.releaseFirst = resolve);
            }
            return result;
          };
        }""")
        p.locator('.file-row[data-path="样例1.txt"]').click()
        p.locator("#diskPreview").click()
        p.wait_for_function("Boolean(window.releaseFirst)")
        p.locator("#previewClose").click()
        p.locator('.file-row[data-path="样例2.txt"]').click()
        p.locator("#diskPreview").click()
        p.get_by_text("文件内容 样例2.txt", exact=True).wait_for()
        p.evaluate("releaseFirst()")
        self.assertIn("样例2.txt", p.inner_text("#previewTitle"))
        self.assertEqual(p.inner_text("#previewBody"), "文件内容 样例2.txt")

    def nested_file(self):
        item = dict(file(2), name="同名.txt", path="材料 #1/附件/同名.txt", is_directory=False)
        other = dict(file(1), name="同名.txt", path="同名.txt", is_directory=False)
        self.files = [other, item]
        self.disk = {
            "": [other, dict(name="材料 #1", path="材料 #1", is_directory=True)],
            "材料 #1": [dict(name="附件", path="材料 #1/附件", is_directory=True)],
            "材料 #1/附件": [item],
        }
        p = self.visit()
        p.locator('.file-row[data-path="同名.txt"]').click()
        p.locator("[data-view=stages]").click()
        p.locator('[data-key="二审"]').click()
        p.locator('.apf-row[data-id="1"] .apf-check').check()
        p.locator('.apf-row[data-id="2"] .apf-open').click()
        p.get_by_text("预览 original 2", exact=True).wait_for()
        p.fill("#cfvFindFile", "同名")
        return p

    def test_locate_only_the_verified_original_in_the_directory(self):
        p = self.nested_file()
        p.set_viewport_size({"width": 390, "height": 780})
        self.assertTrue(p.evaluate("cfvInspector.scrollWidth <= cfvInspector.clientWidth"))
        p.get_by_role("button", name="在实际目录中查看").click()
        path = self.files[1]["path"]
        active = p.locator("#columns .file-row.checked.active")
        active.wait_for()
        self.assertEqual(active.get_attribute("data-path"), path)
        self.assertEqual(p.locator("#columns .file-row.checked").count(), 1)
        self.assertEqual(p.locator("#columns .column").count(), 3)
        self.assertEqual(p.evaluate("selectedItems().map(i => i.path)"), [path])
        self.assertEqual(self.writes, [(VIEWS + "/selection", dict(target="original", revision=1, ids=["2"]))] * 2)
        p.locator("[data-view=stages]").click()
        p.locator("#cfvRefresh:enabled").wait_for()
        self.assertEqual(p.inner_text("#cfvPreview"), "预览 original 2")
        self.assertEqual(p.input_value("#cfvFindFile"), "同名")
        self.assertTrue(p.locator('.apf-row[data-id="1"] .apf-check').is_checked())
        self.assertFalse(p.locator('.apf-row[data-id="2"] .apf-check').is_checked())

    def test_locate_rejects_a_version_change_during_directory_walk(self):
        p = self.nested_file()
        self.invalidate_during_lookup = True
        p.locator("#cfvInFolder").click()
        p.locator("#toast").get_by_text("文件版本已变化", exact=False).wait_for()
        self.assertTrue(p.is_visible("#cfvInspector"))
        self.assertEqual(p.evaluate("selectedItems().map(i => i.path)"), ["同名.txt"])
        self.assertEqual(p.locator("#columns .column").count(), 1)
        self.assertEqual({route for route, _ in self.writes}, {VIEWS + "/selection"})

    def test_locate_scrolls_to_an_offscreen_original_in_an_existing_column(self):
        self.files = [dict(f, path=f["name"], is_directory=False) for f in self.files]
        self.disk[""] = self.files
        p = self.visit()
        target = p.locator('.file-row[data-path="样例500.txt"]')
        self.assertFalse(target.count())
        p.locator("[data-view=kinds]").click()
        p.locator("#cfvFindFile").fill("样例500")
        p.locator('.apf-row[data-id="500"] .apf-open').click()
        p.locator("#cfvInFolder").click()
        target.locator(".disk-check:checked").wait_for()
        self.assertTrue(target.evaluate("""el => {
          const row = el.getBoundingClientRect(), list = el.closest('.column-list').getBoundingClientRect();
          return row.top >= list.top - 1 && row.bottom <= list.bottom + 1;
        }"""))
        self.assertEqual(p.evaluate("selectedItems().map(i=>i.path)"), ["样例500.txt"])

    def test_organizer_entry_never_scans_without_user_action(self):
        p = self.visit()
        p.locator(".file-row .disk-check").check()
        original = p.url
        panel = p.locator("main#organizerPage .stella-organizer")
        for browser_back in (False, True):
            p.locator("#cfvOrganize").click()
            panel.locator("[data-cmd=scan]").wait_for()
            self.assertEqual(p.url, original + "#organizer")
            self.assertTrue(p.is_hidden("#workspace"))
            self.assertFalse(p.locator("dialog.stella-organizer").count())
            p.evaluate("""() => {
              for (const event of ['cut','paste'])
                document.body.dispatchEvent(new Event(event, {bubbles:true,cancelable:true}));
            }""")
            self.assertIsNone(p.evaluate("state.clipboard"))
            if browser_back:
                p.go_back()
            else:
                panel.locator("[data-cmd=close]").click()
            panel.wait_for(state="hidden")
            p.locator("#workspace").wait_for()
            p.wait_for_url(original)
            self.assertEqual(p.url, original)
            self.assertTrue(p.locator(".file-row .disk-check").is_checked())
        self.assertFalse(self.writes)
        self.assertFalse(self.loads)

    def test_litigation_stage_order_in_draft_and_classification(self):
        stages = ["二审", "执行", "立案", "一审"]
        self.files = [dict(file(i), stages=[stage]) for i, stage in enumerate(stages, 1)]
        preview = [
            dict(id=f["id"], src=f["name"], dst=f["stages"][0]+"/"+f["name"], stage=f["stages"][0],
                 action="move", party="我方", kind="证据", reading="未读", supported=True)
            for f in self.files
        ]
        draft = dict(id="demo", revision=1, state="preview", business="court", strategy="time",
                     recommendation="time", date_style="date", special=True, files=preview, skipped=[])
        p = self.visit()
        p.route("**/organizer/scan", lambda route: route.fulfill(json=draft))
        p.locator("[data-view=stages]").click()
        p.locator("#cfvGroups [data-key]").first.wait_for()
        expected = ["立案", "一审", "二审", "执行"]
        self.assertEqual(p.locator("#cfvGroups [data-key]").evaluate_all("rows=>rows.map(r=>r.dataset.key)"), expected)
        p.locator("#cfvOrganize").click()
        p.locator("[data-cmd=scan]").click()
        p.locator(".org-list .org-folder").first.wait_for()
        for selector in (".org-list .org-folder strong", ".org-destinations button[data-destination] strong"):
            self.assertEqual(p.locator(selector).all_text_contents(), expected)

    def test_result_shortcuts_open_exact_copy_and_leave_disk_selection_intact(self):
        p = self.visit()
        p.locator(".file-row").click()
        target = "copy-" + "a"*24
        self.targets[1]["id"] = target
        draft = dict(id="demo", revision=9, state="complete", target=target, copy="/demo-copy",
                     files=[dict(self.review_files()[0],result="copied",action="copy")], skipped=[])
        p.route("**/organizer/scan", lambda route: route.fulfill(json=draft))
        p.route("**/organizer/open-folder", lambda route: (self.writes.append(("open",route.request.post_data_json)),
                                                          route.fulfill(json={"ok":True})))
        for key in ("events","stages","parties","kinds","specials"):
            p.locator("#cfvOrganize").click()
            p.locator("[data-cmd=scan]").click()
            p.locator(".org-view-links").wait_for()
            self.assertEqual(p.locator(".org-view-links button").all_text_contents(),
                             ["时间轴","阶段","当事人","材料性质","专项程序"])
            self.assertEqual(p.locator("[data-cmd=cleanup]").count(),0)
            if key == "events":
                p.locator("[data-cmd=openFolder]").click()
                p.locator(".org-msg").filter(has_text="已在").wait_for()
            p.locator(f'[data-cmd="view:{key}"]').click()
            p.locator(f'[data-view="{key}"][aria-pressed=true]').wait_for()
            p.locator("#cfvFiles .apf-open").first.wait_for()
            self.assertEqual(p.input_value("#cfvTarget"), target)
        p.locator("[data-view=disk]").click()
        self.assertTrue(p.locator(".file-row .disk-check").is_checked())
        self.assertEqual(self.writes, [("open",{"draft_id":"demo","revision":9})])

    def test_completed_history_has_visible_views_and_cleanup_requires_confirmation(self):
        p = self.visit()
        draft = dict(id="demo", revision=9, state="complete", target="original", copy="",
                     files=[dict(self.review_files()[0],result="moved")], skipped=[])
        p.route("**/organizer/scan", lambda route: route.fulfill(json=draft))
        p.locator("#cfvOrganize").click()
        p.locator("[data-cmd=scan]").click()
        p.locator(".org-view-links").wait_for()
        for width in (1440, 780, 390):
            p.set_viewport_size({"width":width, "height":830})
            self.assertTrue(p.locator(".org-controls").evaluate("""el=>{
              const box=el.getBoundingClientRect();
              return el.scrollWidth<=el.clientWidth+1 &&
                [...el.querySelectorAll('.org-view-links button,[data-cmd=openFolder]')].every(b=>{
                  const r=b.getBoundingClientRect();
                  return r.top>=box.top-1 && r.bottom<=box.bottom+1 && r.width>35 && r.height>=30;
                })
            }"""))
            if os.getenv("STELLA_UI_CAPTURE"):
                p.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"]) / f"results-{width}.png"))
        p.locator("[data-cmd=cleanup]").click()
        p.locator('[data-cmd="confirm:cleanup"]').wait_for()
        p.locator("[data-cmd=dismiss]").click()
        self.assertFalse(self.writes)

    def mixed_organizer_preview(self):
        files = []
        for i in range(1, 170):
            keep = i % 9 == 0
            stage = "一审" if i <= 100 else "二审"
            name = f"原处保留{i:03}.bin" if keep else f"证据清单{i:03}.pdf"
            if i in (1, 169):
                name = "补充材料交接记录" * 8 + name
            src = f"收件/{stage}/附件/{name}"
            files.append(dict(
                id=str(i), src=src, dst=src if keep else f"{stage}/日期待核/{name}",
                stage=stage, party="来源待核", kind="证据", received="", submitted="",
                keep=keep, supported=not keep, action="keep" if keep else "move",
                reading="格式不支持" if keep else "仅看名称",
            ))
        return self.open_organizer_preview(files), files

    def open_organizer_preview(self, files, **state):
        draft = dict(id="demo", revision=1, state="preview", business="court", strategy="time",
                     recommendation="time", date_style="date", special=True, files=files, skipped=[], **state)
        models = dict(items=[dict(value="demo", label="模拟模型")], default_model="demo")
        home = dict(title=ORGANIZER_TITLE, bound="/demo", history=[], models=models)

        def revise(route):
            change = route.request.post_data_json
            self.writes.append(("revise", change))
            if change.get("reclassify"):
                return route.fulfill(json=dict(draft, revision=2, outdated=False))
            item = next(f for f in files if f["id"] == change["ids"][0])
            if change["fields"].get("party"):
                for f in files:
                    if f["id"] in change["ids"]:
                        f.update(party=change["fields"]["party"], basis="manual", locked=True)
            elif change["fields"].get("keep"):
                item.update(dst=item["src"], review="", action="keep", keep=True)
            else:
                item.update(dst=change["fields"]["override"], review="", action="move", basis="manual", locked=True)
            route.fulfill(json=dict(draft, revision=2, can_restore=True))

        p = self.visit()
        p.route("**/organizer/home", lambda route: route.fulfill(json=home))
        p.route("**/organizer/scan", lambda route: route.fulfill(json=draft))
        p.route("**/organizer/revise", revise)
        p.locator("#cfvOrganize").click()
        p.locator("[data-cmd=scan]").click()
        p.locator(".org-stale" if state.get("outdated") else ".org-list .org-file").first.wait_for()
        return p

    @staticmethod
    def review_files():
        def entry(i, action, source, target="", reason=""):
            return dict(id=str(i), src=source, dst=target or source, action=action, keep=action=="keep",
                        reading="仅看名称", basis="local", supported=True, review=reason)

        return [
            entry(1, "move", "收件/传票.pdf", "一审/传票.pdf"),
            entry(2, "review", "收件/未分类/附件.pdf", reason="无法确定材料属于哪个阶段"),
            entry(3, "keep", "归档/不参与.pdf"),
            entry(4, "stay", "二审/通知书.pdf"),
        ]

    def test_organizer_reopens_only_exact_task_and_handles_expiry(self):
        p = self.visit()
        draft = dict(id="demo", revision=3, state="waiting", business="court", strategy="party",
                     recommendation="party", date_style="date", special=True, files=self.review_files(),
                     skipped=[], agent="workbuddy", running=False, expires=2200000000)
        summary = dict(id="demo", count=4, state="waiting", strategy="party", updated=1700000000)
        home = dict(title=ORGANIZER_TITLE, bound="/demo", history=[summary], models=dict(items=[]))
        reads, stops = [], []

        def details(route):
            reads.append(route.request.post_data_json)
            route.fulfill(status=404, json={"detail": "任务已失效"})

        def stop(route):
            stops.append(route.request.post_data_json)
            route.fulfill(json=dict(draft, state="preview", revision=4))

        p.route("**/organizer/home", lambda r: r.fulfill(json=home))
        p.route("**/organizer/draft?*", lambda r: r.fulfill(json=draft))
        p.route("**/organizer/stop", stop)
        p.route("**/workbuddy/tasks/details", details)
        p.evaluate("""() => {
          sessionStorage.setItem('stella:organizer-task:7:workbuddy:demo:3','current');
          sessionStorage.setItem('stella:organizer-task:7:workbuddy:demo:2','previous');
        }""")
        p.locator("#cfvOrganize").click()
        p.locator(".org-history").click()
        p.get_by_text("这次任务已失效", exact=False).wait_for()
        self.assertEqual(reads, [dict(id="current")])
        self.assertEqual(stops, [dict(draft_id="demo", revision=3)])
        self.assertIsNone(p.evaluate("sessionStorage.getItem('stella:organizer-task:7:workbuddy:demo:3')"))
        self.assertFalse(self.writes)

    def test_organizer_return_from_extension_refreshes_waiting_preview(self):
        p = self.visit()
        summary = dict(id="demo", count=4, state="waiting", strategy="time", updated=1700000000)
        home = dict(title=ORGANIZER_TITLE, bound="/demo", history=[summary], models=dict(items=[]))
        draft = dict(id="demo", revision=3, state="waiting", business="court", strategy="time",
                     recommendation="time", date_style="date", special=True, files=self.review_files(),
                     skipped=[], agent="workbuddy", running=False, expires=2200000000)
        p.route("**/organizer/home", lambda r: r.fulfill(json=home))
        p.route("**/organizer/draft?*", lambda r: r.fulfill(json=draft))
        # Simulate the suspended browser timer while the external app has focus.
        p.evaluate("""() => {
          const later=window.setTimeout;
          window.setTimeout=(fn,ms,...args)=>later(fn,fn.name==='poll'&&ms>0?60000:ms,...args);
        }""")
        p.locator("#cfvOrganize").click()
        p.locator(".org-history").click()
        p.get_by_role("heading", name="等待交回").wait_for()
        draft.update(state="preview", revision=4)
        draft["files"][0].update(basis="ai", reading="未调阅")
        p.evaluate("window.dispatchEvent(new Event('focus'))")
        p.get_by_text("只看名称与目录 1 份", exact=False).wait_for()
        self.assertFalse(self.writes)

    def test_organizer_reopens_corrected_destinations_and_offers_optional_changes(self):
        p = self.visit()
        summary = dict(id="demo", count=4, state="preview", strategy="time", updated=1700000000)
        home = dict(title=ORGANIZER_TITLE, bound="/demo", history=[summary], models=dict(items=[]))
        files = self.review_files()
        draft = dict(id="demo", revision=3, state="preview", business="court", strategy="time",
                     recommendation="time", date_style="date", special=True, files=files, skipped=[],
                     agent="workbuddy", needs_route_review=True, running=False)
        calls = []

        def revise(route):
            change = route.request.post_data_json
            calls.append(change)
            if change.get("review_routes"):
                files[0].update(action="stay", dst=files[0]["src"], route_adjusted=True, basis="ai",
                                reason="保留原送达目录")
                files[1].update(action="move", dst="异议/附件.pdf", review="", route_adjusted=True, basis="ai")
                files[3].update(suggested_path="其他位置/通知书.pdf")
                draft.update(revision=4, route_review_version=1, needs_route_review=False, can_restore=True)
            else:
                files[3].update(action="move", dst=files[3].pop("suggested_path"), basis="manual")
                draft.update(revision=5)
            route.fulfill(json=draft)

        p.route("**/organizer/home", lambda r: r.fulfill(json=home))
        p.route("**/organizer/draft?*", lambda r: r.fulfill(json=draft))
        p.route("**/organizer/revise", revise)
        p.locator("#cfvOrganize").click()
        p.locator(".org-history").click()
        p.get_by_role("button", name="更多筛选").click()
        p.get_by_role("button", name="复核调整 2").click()
        self.assertEqual(calls, [dict(draft_id="demo", revision=3, review_routes=True)])
        self.assertEqual(p.locator(".org-list .org-file").count(), 2)
        self.assertIn("保留原送达目录", p.locator(".org-list").inner_text())
        p.get_by_role("button", name="核对移动清单").click()
        self.assertTrue(p.get_by_role("button", name="确认移动 1 份").is_visible())
        p.locator("[data-cmd=dismiss]").click()
        p.get_by_role("button", name="另有建议 1").click()
        self.assertIn("其他位置", p.locator(".org-list").inner_text())
        p.get_by_role("button", name="采用建议").click()
        p.get_by_text("将移动 2", exact=True).wait_for()
        self.assertEqual(calls[1:], [dict(draft_id="demo", revision=4, ids=["4"],
                                          fields={"override": "其他位置/通知书.pdf"})])
        self.assertFalse(self.writes)

    def test_organizer_preparation_filter_does_not_submit_or_move(self):
        files = self.review_files()
        files[1].update(preparation="原告", review_note="补证清单第 7 项的候选稿")
        p = self.open_organizer_preview(files)
        p.get_by_text("备证线索 1", exact=True).click()
        self.assertIn("原告备证线索", p.locator(".org-list .org-file").inner_text())
        self.assertTrue(p.locator('.org-destinations [data-destination="一审"]').is_visible())
        p.locator('.org-destinations [data-destination="一审"]').click()
        self.assertIn("传票.pdf", p.locator(".org-list").inner_text())
        self.assertFalse(self.writes)

    def test_organizer_shows_unread_chat_as_a_related_clue_only(self):
        files = self.review_files()
        files[1].update(related_preparation="原告", reading="未调阅", src="截图.png", dst="截图.png")
        p = self.open_organizer_preview(files)
        p.get_by_text("备证线索 1", exact=True).click()
        self.assertIn("汇编中的原告备证线索 · AI 未单独阅读此图", p.locator(".org-list .org-file").inner_text())
        self.assertFalse(self.writes)

    def test_organizer_adjusts_only_a_complete_packet_in_preview(self):
        files = [dict(self.review_files()[0], id=str(i), src=f"聊天记录/2024010{i}.pdf",
                      dst=f"一审/聊天记录/2024010{i}.pdf", bundle="聊天记录") for i in range(1, 4)]
        p = self.open_organizer_preview(files + [dict(self.review_files()[0], id="4")])
        adjust = p.get_by_role("button", name="整组调整", exact=True)
        adjust.wait_for()
        p.locator("#orgSearch").fill("20240101")
        adjust.wait_for(state="hidden")
        p.locator("#orgSearch").fill("")
        adjust.click()
        p.get_by_text("一起修改 3 份文件").wait_for()
        p.locator('[data-preset="原告"]').click()
        p.locator('[data-cmd="save:"]').click()
        p.locator('[data-cmd="restore"]').wait_for()
        self.assertEqual(self.writes, [
            ("revise", dict(draft_id="demo", revision=1, ids=["1","2","3"], fields={"party":"原告"}))
        ])
        self.assertFalse(adjust.count())

    def test_organizer_previews_original_and_scrolls_without_sending_or_moving(self):
        from io import BytesIO
        from PIL import Image

        files = self.review_files()
        files[0]["dst"] = "一审/01 传票.pdf"
        files[1]["src"] = files[1]["dst"] = "来件/报告.docx"
        files[1]["action"] = "move"
        files[1]["dst"] = "一审/报告.docx"
        files[1]["review"] = ""
        p = self.open_organizer_preview(files)
        calls = []
        png = BytesIO()
        Image.new("RGB", (180, 270), "white").save(png, format="PNG")

        def preview(route):
            req = route.request.post_data_json
            calls.append(req)
            if req["file_id"] == "2":
                return route.fulfill(content_type="text/plain", body="<em>只读文字</em>")
            if req["file_id"] == "3":
                return route.fulfill(status=409, json={"detail": "文件已变化"})
            route.fulfill(
                content_type="image/png", body=png.getvalue(),
                headers={"X-Preview-Pages": "120", "X-Preview-Id": "local"},
            )

        p.route("**/organizer/preview", preview)
        original = p.locator('[data-cmd="file:1"]')
        original.click()
        reader = p.locator(".org-reader")
        pages = reader.locator(".org-pages")
        pages.locator('[data-paper="1"] img').wait_for()
        self.assertEqual(calls[0], {"draft_id":"demo", "revision":1, "file_id":"1", "page":1})
        pages.evaluate("s => s.scrollTop=s.scrollHeight")
        pages.locator('[data-paper="120"] img').wait_for()
        self.assertTrue(any(c["page"] == 120 and c.get("preview_id") == "local" for c in calls))
        self.assertLess(len(calls), 10)
        self.assertLess(pages.locator("img").count(), 10)
        reader.locator("[data-cmd=wide]").click()
        self.assertTrue(p.locator(".org-list").is_hidden())
        reader.locator("[data-cmd=nextFile]").click()
        self.assertEqual(reader.locator("pre").inner_text(), "<em>只读文字</em>")
        self.assertFalse(reader.locator("em, img").count())
        self.assertNotIn("preview_id", calls[-1])
        p.keyboard.press("Escape")
        self.assertTrue(reader.is_hidden())
        self.assertEqual(p.evaluate("document.activeElement.dataset.cmd"), "file:2")
        p.set_viewport_size({"width":390,"height":730})
        p.locator('[data-option=filter][data-value=keep]').click()
        p.locator(".org-list .org-file").click()
        reader.get_by_text("文件已变化").wait_for()
        self.assertTrue(p.locator(".org-list").is_hidden())
        reader.locator("[data-cmd=closeReader]").click()
        self.assertTrue(p.locator(".org-list").is_visible())
        self.assertFalse(self.writes)

    def test_organizer_opens_linked_book_at_exact_page_and_returns_without_writing(self):
        from io import BytesIO
        from PIL import Image

        files = self.review_files()
        files[0]["book_match"] = dict(book="2", pages=[74, 75], book_party="原告", party="", similar=True,
                                      register="4", register_page=3, item_number=7)
        files[3]["src"] = "一审/证据清单.pdf"
        files[1]["src"] = "一审/原告证据册.pdf"
        p = self.open_organizer_preview(files)
        calls = []
        png = BytesIO()
        Image.new("RGB", (180, 270), "white").save(png, format="PNG")

        def preview(route):
            req = route.request.post_data_json
            calls.append((req["file_id"], req["page"]))
            route.fulfill(content_type="image/png", body=png.getvalue(),
                          headers={"X-Preview-Pages": {"2": "88", "4": "5"}.get(req["file_id"], "1")})

        p.route("**/organizer/preview", preview)
        p.get_by_text("有对应页 1", exact=True).click()
        self.assertEqual(p.locator(".org-list .org-file").count(), 1)
        p.locator('[data-cmd="file:1"]').click()
        p.locator(".org-reader [data-paper='1'] img").wait_for()
        self.assertIn("连续多页相似", p.locator(".org-reader").inner_text())
        p.get_by_text("查看原告证据册第 74 页").click()
        p.locator(".org-reader [data-paper='74'] img").wait_for()
        self.assertEqual(calls[1], ("2", 74))
        self.assertFalse(p.locator(".org-reader [data-cmd^='edit:']").count())
        p.get_by_text("返回原件").click()
        p.locator(".org-reader [data-paper='1'] img").wait_for()
        self.assertEqual(calls[-1], ("1", 1))
        p.get_by_text("查清单第 7 项").click()
        p.locator(".org-reader [data-paper='3'] img").wait_for()
        self.assertIn(("4", 3), calls)
        self.assertFalse(p.locator(".org-reader [data-cmd^='edit:']").count())
        p.get_by_text("返回原件").click()
        p.locator(".org-reader [data-paper='1'] img").wait_for()
        self.assertEqual(calls[-1], ("1", 1))
        self.assertFalse(self.writes)

    def test_organizer_review_is_not_a_move_and_ai_still_needs_authorization(self):
        p = self.open_organizer_preview(self.review_files(), agent="native")
        requests = []
        p.on("request", lambda r: requests.append(r.url) if r.method != "GET" else None)
        self.assertIn("本机预览", p.locator(".org-plan").inner_text())
        for key, title in (("changed", "将移动"), ("keep", "留在原处"), ("stay", "位置不变"), ("review", "待判断")):
            choice = p.locator(f'[data-option=filter][data-value="{key}"]')
            self.assertIn(title + " 1", choice.inner_text())
            choice.click()
            self.assertEqual(p.locator(".org-list .org-file").count(), 1)
        reason = "无法确定材料属于哪个阶段"
        self.assertIn(reason, p.locator(".org-list .org-file").inner_text())
        p.locator(".org-list .org-edit").click()
        self.assertIn(reason, p.locator(".org-sheet").inner_text())
        p.locator("[data-cmd=dismiss]").click()
        p.locator("[data-cmd=analyze]").click()
        info = p.locator(".org-check-info")
        rows = p.locator(".org-check-list ol li")
        self.assertIn("1 份待判断", info.inner_text())
        self.assertEqual(rows.count(), 3)
        self.assertEqual(rows.filter(has_text="附件.pdf").count(), 1)
        self.assertFalse(rows.filter(has_text="不参与.pdf").count())
        self.assertIn("只在需要时读正文", info.inner_text())
        p.locator(".org-manifest input[type=search]").fill("附件")
        info.get_by_role("button", name="全面阅读").click()
        self.assertTrue(p.locator('[data-cmd="send:full"]').is_visible())
        self.assertEqual(rows.count(), 1)
        self.assertEqual(p.locator(".org-mf-count").inner_text(), "1 / 3 份")
        info.get_by_role("button", name="按需阅读").click()
        self.assertTrue(p.locator('[data-cmd="send:smart"]').is_visible())
        p.locator("[data-cmd=dismiss]").click()
        self.assertEqual("核对移动清单", p.locator("[data-cmd=apply]").inner_text())
        self.assertIn("1 份待判断，暂不移动", p.locator(".stella-organizer footer").inner_text())
        p.locator("[data-cmd=apply]").click()
        self.assertEqual(rows.count(), 1)
        self.assertIn("传票.pdf", rows.inner_text())
        self.assertIn("3 份文件保持原样", info.inner_text())
        self.assertIn("1 份待判断", info.inner_text())
        self.assertTrue(p.get_by_role("button", name="确认移动 1 份").is_visible())
        p.locator("[data-cmd=dismiss]").click()
        self.assertFalse(requests)
        self.assertFalse(self.writes)

    def test_organizer_drag_review_to_known_folder_changes_only_the_preview(self):
        files = self.review_files()
        files[0]["basis"] = "ai"
        p = self.open_organizer_preview(files)
        self.assertIn("AI 分析后预览", p.locator(".org-plan").inner_text())
        p.locator("[data-option=filter][data-value=review]").click()
        self.assertFalse(p.locator('[data-destination="收件/未分类"]').count())
        p.locator(".org-list .org-file").drag_to(p.locator('.org-destinations [data-destination="一审"]'))
        p.locator('[data-cmd="restore"]').wait_for()
        self.assertEqual(self.writes, [
            ("revise", dict(draft_id="demo", revision=1, ids=["2"], fields={"override": "一审/附件.pdf"}))
        ])
        self.assertFalse(p.locator("[data-option=filter][data-value=review]").count())
        self.assertEqual(p.locator(".org-list .org-file").count(), 2)

    def test_organizer_all_review_allows_manual_resolution_or_explicit_exclusion(self):
        p = self.open_organizer_preview(self.review_files()[1:2])
        self.assertEqual(p.locator("[data-option=filter][data-value=review]").get_attribute("aria-pressed"), "true")
        self.assertTrue(p.locator("[data-cmd=analyze]").is_enabled())
        self.assertFalse(p.locator("[data-cmd=apply]:enabled").count())
        self.assertFalse(p.locator(".org-destinations [data-destination]").count())
        p.locator(".org-list .org-edit").click()
        self.assertTrue(p.locator("[data-cmd=child]").is_enabled())
        p.locator("[data-cmd=dismiss]").click()
        p.locator(".org-list .org-hold").click()
        p.locator("[data-cmd=restore]").wait_for()
        self.assertEqual(self.writes, [
            ("revise", dict(draft_id="demo", revision=1, ids=["2"], fields={"keep": True}))
        ])
        self.assertTrue(p.locator("[data-cmd=analyze]").is_disabled())
        self.assertFalse(p.locator("[data-cmd=apply]:enabled").count())

    def test_organizer_old_preview_requires_explicit_local_reclassification(self):
        p = self.open_organizer_preview(self.review_files(), outdated=True)
        self.assertFalse(p.locator("[data-cmd=apply], [data-cmd=analyze], .org-list .org-file").count())
        self.assertFalse(self.writes)
        p.get_by_role("button", name="重新预览").click()
        p.locator("[data-option=filter][data-value=review]").wait_for()
        self.assertEqual(self.writes, [("revise", dict(draft_id="demo", revision=1, reclassify=True))])
        self.assertTrue(p.locator("[data-cmd=apply]").is_enabled())

    def test_organizer_tree_search_reveals_collapsed_ancestors_and_restores_the_tree(self):
        parent = "一审/鉴定程序"
        deep = parent + "/收件/第一批/补充鉴材/造价/图纸/第三册/末级明细"
        # No physical entries for any ancestor. The last file goes directly in the case root.
        targets = [deep, parent + "/第二批", parent + "以外", "二审", ""]
        files = [
            dict(id=str(i), src=f"收件/附件{i}.pdf", dst=f"{folder}/附件{i}.pdf".lstrip("/"),
                 stage="一审", action="move", party="我方", kind="证据", supported=True, reading="仅看名称")
            for i, folder in enumerate(targets, 1)
        ]
        p = self.open_organizer_preview(files)
        tree = p.locator(".org-destinations")
        links = tree.locator("[data-destination]")
        leaf = tree.locator(f'[data-destination="{deep}"]')
        branch = tree.locator(f'[data-branch="{parent}"]')
        search = tree.locator("#orgFolderSearch")
        rows = p.locator(".org-list .org-file")
        tree.locator('[data-destination=""]').click()
        self.assertIn("案件主文件夹", p.locator(".org-current").inner_text())
        self.assertEqual(rows.get_attribute("data-cmd"), "file:5")
        tree.locator(f'[data-destination="{parent}"]').click()
        self.assertEqual(rows.evaluate_all("els => els.map(el => el.dataset.cmd).sort()"), ["file:1", "file:2"])
        tree.locator("[data-cmd=expand]").click()
        leaf.wait_for()
        self.assertEqual(leaf.locator("strong").inner_text(), "末级明细")
        branch.click()
        leaf.wait_for(state="hidden")
        before = links.evaluate_all("els => els.map(el => el.dataset.destination)")
        search.fill("末级明细")
        leaf.wait_for()
        self.assertEqual(links.count(), len(deep.split("/")))
        search.fill("")
        self.assertEqual(links.evaluate_all("els => els.map(el => el.dataset.destination)"), before)
        search.fill("末级明细")
        leaf.click()
        self.assertEqual(rows.get_attribute("data-cmd"), "file:1")
        search.fill("")
        tree.locator(".org-root").click()
        self.assertEqual(rows.count(), len(files))
        self.assertFalse(self.writes)

    def test_organizer_preview_separates_changes_from_files_kept_in_place(self):
        p, files = self.mixed_organizer_preview()
        changed = p.locator("[data-option=filter][data-value=changed]")
        kept = p.locator("[data-option=filter][data-value=keep]")
        self.assertTrue(p.is_visible(".org-destinations"))
        self.assertTrue(p.locator("[data-option=business]").first.is_hidden())
        self.assertIn("151", changed.inner_text())
        self.assertIn("18", kept.inner_text())

        # Scroll through the actual rendered windows so an offscreen misplaced file also fails.
        all_files = p.locator("[data-option=filter][data-value=all]")
        for button, keep in ((all_files, None), (kept, True), (changed, False)):
            if keep is not None:
                button.click()
            self.assertEqual(button.get_attribute("aria-pressed"), "true")
            rows = p.locator(".org-list").evaluate("""async list => {
                const seen = new Map();
                list.scrollTop = 0;
                for (;;) {
                    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                    for (const file of list.querySelectorAll('.org-file')) {
                        seen.set(file.closest('[data-cfs-index]').dataset.cfsIndex, file.dataset.cmd);
                    }
                    const before = list.scrollTop;
                    list.scrollTop += list.clientHeight;
                    if (list.scrollTop === before) break;
                }
                return [...seen.values()];
            }""")
            self.assertCountEqual(rows, ["file:" + f["id"] for f in files if keep is None or f["keep"] == keep])
            self.assertTrue(p.locator(".org-list").evaluate("el => el.scrollWidth <= el.clientWidth + 1"))
        p.locator("[data-option=section][data-value=rules]").click()
        p.locator("[data-option=business]").first.wait_for()
        self.assertFalse(p.locator("details[data-more=rules]").evaluate("el => el.open"))
        self.assertFalse(self.writes)

    def test_organizer_analysis_reviews_only_eligible_paths_and_cancel_sends_nothing(self):
        p, files = self.mixed_organizer_preview()
        folder = p.locator('.org-destinations [data-destination="一审"]')
        folder.click()
        preview = p.locator(".org-list")
        preview.evaluate("el => el.scrollTop = el.scrollHeight")
        last = preview.locator('[data-cmd="file:100"]')
        last.wait_for()
        offset = preview.evaluate("el => el.scrollTop")
        self.assertGreater(offset, 0)
        requests = []
        p.on("request", lambda request: requests.append(request.url) if request.method != "GET" else None)
        p.locator("[data-cmd=analyze]").click()
        checkpoint = p.locator(".org-checkpoint")
        checklist = checkpoint.locator(".org-check-list")
        checklist.wait_for()
        self.assertFalse(p.locator("dialog[open]").count())
        self.assertIn(ORGANIZER_TITLE, checkpoint.locator("h2").inner_text())
        self.assertIn("模拟模型", checkpoint.inner_text())
        self.assertFalse(requests)
        search = checkpoint.locator(".org-manifest input[type=search]")
        rows = checkpoint.locator(".org-manifest ol li button")
        rows.first.wait_for()
        count = checkpoint.locator(".org-mf-count")
        self.assertEqual(count.inner_text(), "151 / 151 份")
        checkpoint.locator('.org-mf-folders [data-folder="收件/一审/附件"]').click()
        self.assertEqual(count.inner_text(), "89 / 151 份")
        checkpoint.locator(".org-mf-all").click()
        search.fill("原处保留")
        rows.first.wait_for(state="hidden")
        self.assertEqual(count.inner_text(), "0 / 151 份")
        search.fill("证据清单169")
        rows.click()
        self.assertIn(files[-1]["src"], checkpoint.locator(".org-mf-detail").inner_text())
        self.assertEqual(count.inner_text(), "1 / 151 份")
        self.assertIn("151 份", checkpoint.locator(".org-mf-scope").inner_text())
        checkpoint.locator("[data-cmd=dismiss]").click()
        checkpoint.wait_for(state="hidden")
        last.wait_for()
        self.assertEqual(folder.get_attribute("aria-pressed"), "true")
        self.assertAlmostEqual(preview.evaluate("el => el.scrollTop"), offset, delta=1)
        self.assertFalse(requests)
        self.assertFalse(self.writes)

    def test_organizer_nested_folders_preserve_filename_and_save_only_to_preview(self):
        name = "交接清单（补充版）.v2.pdf"
        files = [dict(id="1", src="卷宗/" + name, dst="一审/" + name, action="move", stage="一审",
                      party="我方", kind="证据", reading="仅看名称", supported=True)]
        p = self.open_organizer_preview(files)
        p.locator(".org-list .org-edit").click()
        self.assertFalse(p.locator("dialog[open]").count())
        p.locator("[data-cmd=child]").click()
        child = p.locator("#orgChild")
        warning = p.locator(".org-sheet [role=alert]")
        for invalid in ("CON.txt", "目录/子目录", "证据" * 45):
            child.fill(invalid)
            p.locator("[data-cmd=append]").click()
            self.assertTrue(warning.inner_text().strip())
            self.assertTrue(child.is_visible())
            self.assertEqual(p.locator(".org-crumbs button").last.inner_text(), "一审")
        p.locator("[data-cmd=skipChild]").click()
        self.assertFalse(warning.inner_text())
        parts = ["鉴定程序", "第一批送鉴材料", "造价鉴定"]
        for part in parts:
            p.locator("[data-cmd=child]").click()
            child.fill(part)
            p.locator("[data-cmd=append]").click()
            self.assertEqual(p.locator(".org-crumbs button").last.inner_text(), part)
        self.assertFalse(self.writes)
        p.locator('[data-cmd^="save:"]').click()
        p.locator("[data-cmd=restore]").wait_for()
        folder = "/".join(["一审", *parts])
        self.assertEqual(p.locator(".org-list .org-folder strong").inner_text(), folder)
        self.assertEqual(p.locator(".org-list .org-file strong").inner_text(), name)
        self.assertEqual(self.writes, [
            ("revise", dict(draft_id="demo", revision=1, ids=["1"], fields={"override": folder + "/" + name}))
        ])

    def test_organizer_drag_only_changes_the_draft_and_escape_cancels(self):
        files = [
            dict(id=str(i), src=f"卷宗/证据{i:03}.pdf", dst=f"一审/{(i-1)//5+1:03}/证据{i:03}.pdf",
                 action="move", stage="一审", party="我方", kind="证据", reading="未读", supported=True)
            for i in range(1, 501)
        ]
        p = self.open_organizer_preview(files)
        source = p.locator('.org-list [data-cmd="file:1"]')
        source.hover()
        box = source.bounding_box()
        p.mouse.down()
        p.mouse.move(box["x"] + 40, box["y"] + 15, steps=7)
        p.locator(".stella-organizer.org-dragging").wait_for()
        p.keyboard.press("Escape")
        p.mouse.up()
        p.locator(".stella-organizer.org-dragging").wait_for(state="detached")
        self.assertFalse(self.writes)
        source.drag_to(p.locator('.org-destinations [data-destination="一审/002"]'))
        p.locator('[data-cmd="restore"]').wait_for()
        self.assertEqual(self.writes, [
            ("revise", dict(draft_id="demo", revision=1, ids=["1"], fields={"override": "一审/002/证据001.pdf"}))
        ])
        p.locator(".org-list").evaluate("el => el.scrollTop = el.scrollHeight")
        p.locator('.org-list [data-cmd="file:500"]').wait_for()
        self.assertLessEqual(p.locator(".org-list .org-file").count(), 50)
        tree = p.locator(".org-destinations")
        branch = tree.locator('[data-branch="一审"]')
        branch.click()
        self.assertEqual(branch.get_attribute("aria-expanded"), "false")
        offset = p.locator(".org-list").evaluate("el => el.scrollTop")
        p.locator('.org-list button.org-folder[data-destination="一审/100"]').click()
        target = tree.locator('[data-destination="一审/100"][aria-pressed=true]')
        target.wait_for()
        self.assertTrue(target.evaluate("""el => {
            const row = el.getBoundingClientRect(), host = el.closest('.org-options-list').getBoundingClientRect();
            return row.top >= host.top - 1 && row.bottom <= host.bottom + 1;
        }"""))
        self.assertEqual(p.locator(".org-list .org-file").evaluate_all("rows => rows.map(r => r.dataset.cmd)"),
                         [f"file:{i}" for i in range(496, 501)])
        tree.locator(".org-options-list").evaluate("el => el.scrollTop = 0")
        self.assertEqual(branch.get_attribute("aria-expanded"), "true")
        tree.locator(".org-root").click()
        p.locator('.org-list [data-cmd="file:500"]').wait_for()
        # Dismissing the drag confirmation frees up one extra line above the list.
        top, limit = p.locator(".org-list").evaluate("el => [el.scrollTop, el.scrollHeight - el.clientHeight]")
        self.assertAlmostEqual(top, min(limit, offset), delta=1)
        self.assertEqual(len(self.writes), 1)

    def test_conflict_reloads_and_empty_result_recovers(self):
        self.targets.clear()
        p = self.visit()
        p.locator("[data-view=stages]").click()
        p.locator("#cfvEmpty").get_by_text("完成案件文件夹整理", exact=False).wait_for()
        self.assertTrue(p.is_hidden("#cfvTarget"))
        self.targets.append(dict(id="original", label="测试", copy=False))
        p.evaluate("window.dispatchEvent(new CustomEvent('apex:organizer-updated',{detail:{caseId:7}}))")
        p.locator('.apf-row[data-id="1"] .apf-check').check()
        p.locator("#cfvEdit").click()
        p.fill("#cfvValue", "执行")
        self.conflict = True
        p.locator("#dialogConfirm").click()
        p.locator("#toast").get_by_text("分类已更改", exact=False).wait_for()
        p.locator("#dialogMask").wait_for(state="hidden")
        p.locator("#cfvRefresh:enabled").wait_for()
        self.assertEqual(len(self.loads), 3)
        self.assertEqual(len(self.writes), 1)
        self.assertFalse(p.locator('[data-key="执行"]').count())

    def test_disconnected_copy_does_not_block_originals(self):
        self.missing_copy = True
        p = self.visit()
        p.locator("[data-view=parties]").click()
        p.locator('.apf-row[data-id="2"] .apf-check').check()
        self.choose("#cfvTarget", "工作备份")
        p.get_by_text("副本目录已变化", exact=False).wait_for()
        self.assertTrue(p.is_hidden("#cfvBatch"))
        self.assertTrue(p.is_disabled("#cfvEdit"))
        self.choose("#cfvTarget", "原件")
        p.locator('.apf-row[data-id="2"] .apf-open').click()
        p.get_by_text("预览 original 2", exact=True).wait_for()
        self.assertFalse(self.writes)

    def test_embedded_picker_does_not_load_classifications(self):
        self.disk = {
            "": [dict(name="卷一", path="卷一", is_directory=True), dict(file(1), path="样例1.txt", is_directory=False)],
            "卷一": [dict(file(2), path="卷一/样例2.txt", is_directory=False)],
        }
        p = self.visit("&workflow_picker=1")
        self.assertTrue(p.locator("#cfvNav").is_hidden())
        self.assertTrue(p.is_hidden("#diskMore"))
        p.evaluate("""() => {
          window.assignments=[];
          addEventListener('message', e => {
            if (e.data?.type === 'apex:workflow-assign') assignments.push(e.data.paths);
          });
          postMessage({type:'apex:workflow-status',version:1,caseId:7,
              categories:[{code:'brief'}],allowMultiple:true},location.origin);
        }""")
        p.locator("html.workflow-multi-picker").wait_for()
        p.get_by_label("选中 样例1.txt").check()
        self.assertIn("1 项", p.inner_text("#archiveSelectionCount"))
        p.get_by_role("button", name="卷一", exact=True).press("Enter")
        p.get_by_label("选中 样例2.txt").check()
        self.assertIn("2 项", p.inner_text("#archiveSelectionCount"))
        p.locator("#archiveAssignBtn").click()
        p.wait_for_function("assignments.length === 1")
        self.assertEqual(p.evaluate("assignments"), [["样例1.txt", "卷一/样例2.txt"]])
        self.assertFalse(self.writes)
        self.assertFalse(self.loads)

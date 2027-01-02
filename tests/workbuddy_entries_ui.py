"""Opt-in Stella workspace interaction checks with no network, server or external app."""
import os
import json
from backend.task_visualization import checked_result
from pathlib import Path

from playwright.sync_api import sync_playwright

from backend.workbuddy_quick import SHORTCUTS

FRONT = Path(__file__).resolve().parents[1] / "frontend"
origin = "http://127.0.0.1:43210"


def check_entries(browser, engine):
    """Actual workspace with local fixtures. Page entries never create tasks by themselves."""
    from urllib.parse import urlsplit
    page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block",
                            device_scale_factor=2, reduced_motion="reduce")
    page.set_default_timeout(6000)
    page.add_init_script("if (window === top) localStorage.setItem('stella.welcome.dismissed.v1','1')")
    errors, writes, inventories = [], [], []
    reviewed, native = [], []
    routed = []
    chart_reply = None
    page.on("pageerror", lambda err: errors.append(str(err)))
    names = {1: "匿名甲与匿名乙建设工程施工合同纠纷" * 3, 2: "匿名乙买卖合同纠纷"}
    cases = [dict(id=k, title=v, case_kind="ordinary", source_status="active") for k, v in names.items()]
    def route_local(route):
        request = route.request
        if request.url.startswith("blob:" + origin + "/"):
            return route.continue_()
        if not request.url.startswith(origin + "/"):
            return route.abort()
        path = urlsplit(request.url).path
        if path.endswith("/local-files/events"):
            return route.fulfill(content_type="text/event-stream",body="event: ready\ndata: {}\n\n")
        if path.startswith("/static/"):
            asset = (FRONT / path[8:]).resolve()
            if asset.is_file() and FRONT in asset.parents:
                return route.fulfill(path=asset)
            return route.abort()
        if path in ("/", "/case-workflows", "/case-manager", "/case-archive", "/case-files",
                    "/workbuddy-manager", "/automation-filing"):
            return route.fulfill(path=FRONT / ((path[1:] or "index") + ".html"))
        if path in ("/api/workbuddy/tasks/case-results", "/api/codex/tasks/case-results"):
            here = request.post_data_json == {"case_id":2,"workflow":"case_visualization"}
            return route.fulfill(json={"items":routed if here and "workbuddy" in path else []})
        if path == "/api/workbuddy/tasks" and request.method == "POST":
            assert '"diagram_templates":["fund-flow"]' in request.post_data
            return route.fulfill(status=422,json=dict(detail="已核对模拟模板"))
        if path == "/api/workbuddy/tasks/case-record":
            from backend.task_case_output import native_record
            assert not request.post_data_json.get("commit")
            task = dict(id="saved",case=dict(case_id=2),workflow="case_visualization",archived=True,
                        created_at=routed[0]["created_at"],state="done",result=chart_reply)
            return route.fulfill(json=dict(record=native_record(task,"WorkBuddy"),revision="v1"))
        if path == "/api/workbuddy/tasks/saved" and request.post_data_json.get("id")=="study-fixture":
            return route.fulfill(json=dict(kind="study",state="done",title="匿名问答",request="待复核事项",
                result="## 研究结论\n\n核对交付凭证",artifacts=[],created_at="2026-12-23T12:00:00"))
        if path == "/api/ai-ask/history/save":
            writes.append(path)
        if path == "/api/workbuddy/tasks/case-scope":
            return route.fulfill(json=dict(binding="fixture",access="agent_read_v1"))
        if path == "/api/workbuddy/tasks/pleading-context":
            return route.fulfill(json=dict(binding="fixture",access="agent_read_v1",current_stage="二审",
                clients=[dict(name="甲公司",role="被上诉人")],output="本案示例工作成果"))
        if path == "/api/workbuddy/tasks/pleading-skills":
            from backend.pleading_files import DOCS
            return route.fulfill(json=dict(skills=[],presets={},documents=DOCS))
        if path == "/api/workbuddy/tasks/pleading-history":
            return route.fulfill(json=dict(items=[]))
        # The quick page compares live tasks with the latest saved conversation.
        # Only this metadata query may bypass the unexpected-write assertion below.
        if (path == "/api/workbuddy/tasks/history" and request.method == "POST"
                and request.headers.get("x-stella-tasks") == "1"
                and request.post_data_json == {"omit_active": True, "offset": 0}):
            return route.fulfill(json={"items": [], "next_offset": None})
        if path == "/api/workbuddy/tasks/case-review":
            reviewed.append(request.post_data_json)
            return route.fulfill(json=dict(review_id="review",recipient="WorkBuddy",summary="1 份原件",names=["材料/付款.pdf"]))
        if path.startswith(("/api/workbuddy/", "/api/automated-filing/")) and request.method != "GET":
            if path not in ("/api/workbuddy/tasks/filing-files", "/api/automated-filing/folders"):
                writes.append(path)
                return route.abort()
        data = {"items": [], "total": 0}
        if path == "/api/ai-task-center":
            data = dict(workbuddy=True, codex=False)
        elif path == "/api/workbuddy/settings":
            data = dict(enabled=True, registered=True, task_handoff=True, shortcuts=list(SHORTCUTS.values()),
                        permissions={k:True for a in SHORTCUTS.values() for k in a["scopes"]} | {"case_materials":True})
        elif path == "/api/case-manager/cases/1/folder-binding" and "_picker=1" not in request.frame.url:
            data = dict(real_path="/example", available=True, bound=True)
        elif path in ("/api/case-manager/cases/1/organizer/home", "/api/case-manager/cases/2/organizer/home"):
            data = dict(title=names[int(path.split("/")[4])], bound="/example",
                        history=[dict(id="finished",state="complete",updated=1,count=1,strategy="time")],
                        models=dict(items=[], default_model=""))
        elif path == "/api/case-manager/cases/1/organizer/draft" and request.method == "GET":
            data = dict(id="finished",revision=2,state="complete",target="original",copy="",skipped=[],
                        files=[dict(id="1",src="对账单.pdf",dst="一审/对账单.pdf",result="moved",action="move")])
        elif path == "/api/case-manager/cases/1/organizer/views" and request.method == "GET":
            data = dict(target="original",batch="finished",targets=[dict(id="original",label="原件",copy=False)],revision=2,
                        items=[dict(id="1",name="对账单.pdf",path="一审/对账单.pdf",stages=["一审"],events=[],
                                    parties=[],kinds=["证据"],specials=[],size=321,available=True)])
        elif path.startswith(("/api/case-manager/cases/1/organizer/", "/api/case-manager/cases/2/organizer/")):
            writes.append(path)
            return route.abort()
        elif path == "/api/case-manager/cases/1/local-files/list":
            data = dict(path="", items=[dict(name=name, path=name, is_directory=False, ai_supported=True)
                                        for name in ("模拟答辩稿.docx", "对账单.pdf")])
        elif path == "/api/case-workflows/cases/1/tasks" and request.method == "POST":
            writes.append(path)
            return route.abort()
        elif path == "/api/workbuddy/tasks/filing-files":
            inventories.append(request.post_data_json)
            data = {"items":[dict(key=str(i), relative_path=f"申请材料/{i}.pdf") for i in range(3)]}
        elif path == "/api/automated-filing/folders":
            data = {"items":[dict(name="申请材料",path="/example/申请材料")]}
        elif path in ("/api/case-workflows/cases/1", "/api/case-workflows/cases/2"):
            data = cases[int(path[-1])-1]
        elif path.endswith("/timeline-auto"):
            if request.post_data_json:
                native.append(request.post_data_json)
            data = dict(confirmation_required=True,confirmation_token="choice",
                        scan=dict(candidates=[dict(path="材料/合同.pdf"),dict(path="材料/付款.pdf")]))
        elif path.endswith("/visualizations"):
            data = dict(has_folder=True,binding_id="fixture",templates=[
                dict(id="fund-flow",name="资金流向",layout="flow",category="关系",description="往来")])
        elif path.startswith("/api/case-research/") and path.endswith("/articles"):
            data = dict(articles=[],recommendations=[])
        elif path == "/api/case-manager/case-lookup":
            data = {"items": [dict(case, folder_bound=True) for case in cases]}
        elif path in ("/api/case-archive/cases/1", "/api/case-archive/cases/1/scan"):
            data = {"case": {"display_name":names[1]}, "bound":False}
        elif path == "/api/ai-ask/history":
            data = {"conversations":[]}
        elif path == "/api/ai-ask-models":
            data = {"groups":[]}
        elif path == "/api/case-manager/offline-snapshot":
            data = {"cases":{"active":cases,"archived":[]}, "todos":[], "hearings":[], "preservations":[], "appeals":[]}
        elif path.endswith("/session-status"):
            data = {"server_reachable":True, "authenticated":True}
        elif path in ("/api/domains","/api/authors","/api/tag-categories"):
            data = []
        return route.fulfill(json=data)

    page.route("**/*", route_local)
    frame = page.frame_locator(".tab-page.active > iframe.tab-iframe")
    center = page.frame_locator("iframe.workbuddy-frame")
    chips = center.locator("#wb-chips")
    def shot(label, menu_scope=None):
        if os.getenv("STELLA_UI_CAPTURE"):
            clip = None
            if menu_scope:
                boxes = [menu_scope.locator(s).bounding_box() for s in (".wb-context-join", ".wb-context-action")]
                x, y = (max(0, min(b[k] for b in boxes) - 28) for k in ("x", "y"))
                clip = dict(x=x, y=y, width=max(b["x"] + b["width"] for b in boxes) + 28 - x,
                            height=max(b["y"] + b["height"] for b in boxes) + 28 - y)
            page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"]) / f"entry-{engine}-{label}.png"), clip=clip)

    def hover(anchor, scope=frame):
        anchor.hover()
        before = anchor.bounding_box()
        button = scope.get_by_role("button", name="或交给 AI任务中心", exact=True)
        button.wait_for()
        assert before == anchor.bounding_box()
        assert scope.get_by_role("group", name="选择处理方式").get_by_role("button").count() == 1
        box = button.bounding_box()
        join = scope.locator(".wb-context-join").bounding_box()
        panel = scope.locator(".wb-context-action").bounding_box()
        for k, size in (("x","width"), ("y","height")):
            assert max(join[k], panel[k]) <= min(join[k]+join[size], panel[k]+panel[size]) + 1
            assert join[k] <= before[k] + before[size] and join[k]+join[size] >= before[k]
        assert box["x"] >= 0 and box["x"] + box["width"] <= page.viewport_size["width"]
        return button

    def check_motion(scope):
        group = scope.locator(".wb-context-action")
        group.evaluate("""async e => {
          await Promise.all(e.getAnimations({subtree:true}).map(a => a.finished));
        }""")
        assert group.evaluate("""e => getComputedStyle(e, '::before').transitionDuration !== '0s'
                                && getComputedStyle(e, '::before').transform === 'none'
                                && getComputedStyle(e).opacity === '1'""")

    try:
        page.goto(origin + "/?native-shell=1")
        page.wait_for_function("typeof appStartupComplete !== 'undefined' && appStartupComplete")
        assert not page.locator("#tab-bar").get_by_role("button", name="起草文书", include_hidden=True).count()
        page.locator("#workbuddy-task-btn").click()
        center.locator("#wb-pleadings").click()
        center.locator("#wb-pleadings[aria-current=page]").wait_for()
        center.locator(".pl-heading").wait_for()
        assert center.locator("#wb-request").evaluate("e=>document.activeElement===e")
        assert not center.locator(".wb-chip-case").count()
        assert not reviewed and not writes
        shot("draft-start")
        center.locator('#wb-filing-back').click()
        page.evaluate("switchTab('main')")
        hub = page.evaluate("()=>{openCaseWorkflowsTab(1,'','research');return tabState.activeTabId}")
        plus = frame.locator("#knowledgePlus")
        frame.locator("#caseTitleName").filter(has_text="匿名").wait_for()
        action = hover(plus)
        assert action.bounding_box()["y"] >= plus.bounding_box()["y"] + plus.bounding_box()["height"]
        assert frame.locator(".wb-context-action").evaluate("e=>getComputedStyle(e,'::before').transitionDuration === '0s'")
        shot("hub", frame)
        action.click()
        chips.filter(has_text=names[1]).wait_for()
        assert center.locator("#wb-summary").inner_text() == "知识库 · 所选案件材料"
        assert "整个案件文件夹" in center.locator("#wb-scope-trigger").inner_text()
        assert center.locator("#wb-request").evaluate("e=>document.activeElement===e")
        shot("linked")
        assert center.locator('#wb-options [aria-pressed=true]').all_text_contents() == ["知识库","标准版"]
        page.evaluate("id=>switchTab(id)", hub)
        hover(plus)
        plus.click()
        page.locator("#ask-input").fill("请核对本案争点")
        hover(page.locator("#ask-panel-title"), page).click()
        chips.wait_for()
        assert center.locator("#wb-request").input_value() == "请核对本案争点"
        page.evaluate("id=>switchTab(id)", hub)
        frame.locator("#caseTitleSwitch").click()
        frame.locator("#caseResults [data-case-index]").filter(has_text=names[2]).first.click()
        frame.locator("#caseTitleName").filter(has_text=names[2]).wait_for()
        hover(plus).click()
        center.get_by_text("保留当前草稿",exact=True).click()
        assert center.locator("#wb-request").input_value() == "请核对本案争点"
        assert names[1] in chips.inner_text()
        page.evaluate("id=>switchTab(id)", hub)
        page.set_viewport_size({"width":1024,"height":768})
        page.evaluate("setThemeMode('dark')")
        page.emulate_media(reduced_motion="no-preference")
        beside = hover(plus)
        check_motion(frame)
        pen = frame.locator("#pleadingsMode").bounding_box()
        bubble = beside.bounding_box()
        assert bubble["x"]+bubble["width"]<=pen["x"] or bubble["y"]>=pen["y"]+pen["height"]
        shot("dark", frame)
        page.emulate_media(reduced_motion="reduce")
        plus.press("Escape")
        frame.locator(".wb-context-action").wait_for(state="hidden")
        frame.locator("#caseTitleSwitch").press("Tab")
        plus.evaluate("e => {if(document.activeElement !== e) throw Error('original tab order')}")
        plus.press("ArrowDown")
        frame.locator(".wb-context-action button:focus").filter(has_text="或交给 AI任务中心").press("Escape")
        assert plus.evaluate("e=>document.activeElement===e")
        plus.press("ArrowUp")
        frame.locator(".wb-context-action button:focus").press("Shift+Tab")
        plus.press("Shift+Tab")
        frame.locator("#caseTitleSwitch").press("Tab")
        plus.press("Tab")
        frame.locator(".wb-context-action button:focus").press("Enter")
        center.get_by_text("替换草稿",exact=True).click()
        chips.filter(has_text=names[2]).wait_for()
        assert names[1] not in chips.inner_text()
        assert not center.locator("#wb-request").input_value()
        page.evaluate("openAutomatedFilingTab()")
        frame.locator("#filingCivil").click()
        hover(frame.locator("#chooseFolderBtn")).click()
        center.locator("#wb-ask").filter(has_text="一张网自动化立案").wait_for()
        assert "一审民商事诉讼" in center.locator('#wb-options').inner_text()
        assert not center.locator("#wb-send").is_visible()
        assert names[2] not in chips.inner_text()
        page.evaluate("setThemeMode('light')")
        filing = page.evaluate("()=>{openAutomatedFilingTab(1);return tabState.activeTabId}")
        frame.locator("#caseFolderBadge[title]").wait_for(state="attached")
        frame.locator("body").evaluate("""(_,path)=>changeSource({...sourceView(),selectedFolders:[path]})""",
                                       "/example/申请材料")
        heading = frame.locator(".filing-heading")
        button = hover(heading)
        shot("filing", frame)
        header = frame.locator(".wb-context-join").bounding_box()
        choices = frame.locator(".wb-context-choices").bounding_box()
        assert abs(header["width"] - choices["width"]) < 1
        assert header["x"] + header["width"] + 8 <= frame.locator("#filingSwitch").bounding_box()["x"]
        button.click()
        chips.filter(has_text=names[1]).wait_for()
        center.locator(".wb-file-list input").first.wait_for()
        assert center.locator(".wb-filing-origin strong").inner_text() == "申请材料"
        assert center.locator(".wb-file-list input:checked").count() == 3
        assert center.locator('#wb-options [aria-pressed=true]').inner_text() == "申请执行"
        assert inventories == [dict(folder="/example", subfolders=["/example/申请材料"], case_id=1, type="execution")]
        shot("materials")
        # Open a job from a different folder than the case that first opened the tab.
        page.evaluate("id=>switchTab(id)", filing)
        page.emulate_media(reduced_motion="no-preference")
        page.set_viewport_size({"width": 800, "height": 768})
        page.evaluate("StellaTaskCenter.update({workbuddy:true,codex:true})")
        hover(heading)
        check_motion(frame)
        shot("filing-compact", frame)
        bubble = frame.locator(".wb-context-join").bounding_box()
        assert bubble["x"] + bubble["width"] + 8 <= frame.locator("#filingSwitch").bounding_box()["x"]
        assert abs(frame.locator(".filing-heading h1").bounding_box()["x"] -
                   frame.locator(".wb-context-label").first.bounding_box()["x"]) <= 3
        page.mouse.move(bubble["x"] + 25, bubble["y"] + bubble["height"] - 5)
        page.wait_for_timeout(300)  # Dwell on the seam longer than the dismiss delay.
        assert frame.locator(".wb-context-action").is_visible()
        heading.hover()
        assert frame.locator(".wb-context-action").is_visible()
        page.mouse.move(770, 600)
        frame.locator(".wb-context-action").wait_for(state="hidden")
        for count in (3, 4):
            page.evaluate("n => StellaTaskCenter.update({workbuddy:true,codex:true,kimi:true,harness:n===4})", count)
            hover(heading)
            assert frame.locator(".wb-heading .wb-context-mark img").count() == count
            bubble = frame.locator(".wb-context-join").bounding_box()
            assert bubble["x"] + bubble["width"] + 8 <= frame.locator("#filingSwitch").bounding_box()["x"]
            assert abs(frame.locator(".filing-heading h1").bounding_box()["x"] -
                       frame.locator(".wb-context-label").first.bounding_box()["x"]) <= 3
            page.mouse.move(770, 600)
            frame.locator(".wb-context-action").wait_for(state="hidden")
        page.set_viewport_size({"width":1024,"height":768})
        page.evaluate("StellaTaskCenter.update({workbuddy:true,codex:false})")
        page.emulate_media(reduced_motion="reduce")
        frame.locator("body").evaluate("""()=>{
          changeSource({folderPath:'/other'});
          job={id:7,folder_path:'/other',facts:{filing_kind:'execution'},materials:[
            {relative_path:'申请材料/1.pdf',selected:true}, {relative_path:'申请材料/2.pdf',selected:false}]};
        }""")
        hover(frame.locator("#filingExecution")).click()
        center.locator("#wb-options").filter(has_text="已取消案件关联").wait_for()
        center.locator(".wb-file-list input").first.wait_for()
        assert inventories[-1] == dict(folder="/other", subfolders=[], type="execution")
        assert names[1] not in chips.inner_text()
        assert center.locator(".wb-file-list input").evaluate_all("xs => xs.map(x => x.checked)") == [False,True,False]
        for script, selector, title in [
            ("openCaseFilesTab(1)", "#caseTitle", "清点材料"),
            ("openCaseArchiveTab(1)", ".archive-header h1[tabindex='0']", "归档材料"),
            ("openCaseManagerTab({initialTab:'todos'})", "#topAddBtn[aria-label='新建待办']", "记一条待办"),
            ("activateCaseHome()", "#tabs [data-tab=caseCalendar]", "今日安排")]:
            page.evaluate(script)
            if title == "归档材料":
                frame.locator("#caseLabel").filter(has_text=names[1]).wait_for()
                page.mouse.move(2,2)
                frame.locator(selector).evaluate("()=>document.fonts.ready.then(()=>true)")
            if title == "今日安排":
                # The static calendar tab renders before the deferred workspace scripts.
                frame.locator("#caseHome #searchQ").wait_for()
            hover(frame.locator(selector)).click()
            center.locator("#wb-ask").filter(has_text=title).wait_for()
        page.evaluate("switchTab('main')")
        hover(page.locator("#page-title"), page).click()
        center.locator("#wb-ask").filter(has_text="检索知识库").wait_for()
        assert page.locator("iframe.workbuddy-frame").count() == 1
        assert page.locator("iframe.workbuddy-frame").get_attribute("src") == "/workbuddy-manager"
        page.evaluate("activateCaseHome()")
        add = frame.locator("#topAddBtn")
        caret = frame.locator("#topAddCaret")
        hover(add)
        caret.click()
        frame.locator("#topAddDropdown").wait_for()
        assert frame.locator(".wb-context-action").is_hidden()
        caret.click()
        create = hover(add)
        shot("new", frame)
        create.click()
        center.locator("#wb-ask").filter(has_text="从材料建案").wait_for()
        page.evaluate("switchTab('main')")
        hover(page.locator(".sidebar-footer .btn-add"), page).click()
        center.locator("#wb-ask").filter(has_text="收录文章").wait_for()
        page.set_viewport_size({"width":1440,"height":900})
        title = "示例文章 · 资料整理与阅读方法"
        ask = page.evaluate("""title=>{state.currentArticle={id:8,title};openArticleAskPanel(8);return tabState.activeTabId}""", title)
        page.locator("#ask-article-context-title").filter(has_text=title).wait_for()
        page.locator("#ask-input").fill("这篇文章讲了啥？")
        send = page.locator("#ask-send-btn")
        page.emulate_media(reduced_motion="no-preference")
        transfer = hover(send, page)
        check_motion(page)
        assert transfer.bounding_box()["y"] + transfer.bounding_box()["height"] < send.bounding_box()["y"]
        shot("send", page)
        transfer.click()
        chips.filter(has_text=title).wait_for()
        assert center.locator("#wb-request").input_value() == "这篇文章讲了啥？"
        assert center.locator("#wb-summary").inner_text() == "仅指定文章"
        shot("article")
        center.locator("#wb-study-toggle").click()
        assert center.locator('#wb-options [aria-pressed=true]').all_text_contents() == ["指定文章","标准版"]
        assert "无法带入" not in center.locator("#wb-options").inner_text()
        page.evaluate("id=>switchTab(id)", ask)
        page.get_by_role("button", name="退出范围", exact=True).click()
        hover(page.locator("#ask-panel-title"), page).click()
        center.get_by_text("保留当前草稿",exact=True).click()
        assert title in chips.inner_text()
        center.locator(".wb-chip-article .wb-remove").click()
        assert title not in chips.inner_text()
        assert center.locator('#wb-options [aria-pressed=true]').all_text_contents() == ["标准版"]
        assert not center.locator('#wb-options [aria-label="Stella 本地"] [aria-pressed=true]').count()
        page.evaluate("id=>switchTab(id)", ask)
        hover(page.locator("#ask-panel-title"), page).click()
        center.get_by_text("替换草稿",exact=True).click()
        assert center.locator("#wb-summary").inner_text() == "知识库"
        page.evaluate("id=>switchTab(id)",hub)
        frame.locator("#timelineMode").click()
        start = frame.locator("#timelineConfirmStart")
        frame.locator("[data-confirm-path]").first.uncheck()
        handoff = hover(start)
        shot("timeline-choice",frame)
        handoff.click()
        center.get_by_text("替换草稿",exact=True).click()
        center.locator("#wb-ask").filter(has_text="案件时间轴").wait_for()
        assert names[2] in chips.inner_text()
        assert center.locator("#wb-scope-trigger").get_attribute("title") == "材料/付款.pdf"
        assert not reviewed and not native
        center.locator("#wb-send").click()
        center.locator("#wb-case-review").filter(has_text="付款.pdf").wait_for()
        assert center.locator("#wb-case-review").get_by_text("长期保留",exact=True).get_attribute("aria-pressed") == "true"
        assert reviewed == [dict(case_id=2,scope=dict(paths=["材料/付款.pdf"],binding="fixture",access="agent_read_v1"))]
        draft_text = center.locator("#wb-request").input_value()
        center.locator("#wb-review-facts").click()
        center.locator("#wb-case-review").get_by_text("可以直接交办", exact=False).wait_for()
        assert reviewed[-1]['with_reviews'] and center.locator("#wb-approve-case").is_enabled()
        center.get_by_role("button",name="去核对文书事实").click()
        frame.locator("#factMode[aria-pressed=true]").wait_for()
        assert 'case_id=2' in frame.locator("body").evaluate("()=>location.search")
        frame.locator("#caseHubBack").click()
        center.locator("#wb-request").wait_for()
        assert center.locator("#wb-request").input_value() == draft_text
        assert center.locator("#wb-scope-trigger").get_attribute("title") == "材料/付款.pdf"
        assert not center.locator("#wb-case-review").count() and not writes and not native
        center.locator("#wb-filing-back").click()
        center.locator("#wb-categories [data-group=案件]").click()
        origin_tab=page.evaluate("tabState.activeTabId")
        start_organizer=center.locator('#wb-grid [data-wb-start="organize_folder"]')
        start_organizer.click()
        center.locator(".organizer-agent-panel [data-case-index]").first.click()
        agent_page=page.frame_locator(".tab-page.active > iframe.case-organizer-frame")
        agent_page.locator("main#organizerPage [data-cmd=scan]").wait_for()
        assert agent_page.locator("body").evaluate("""()=>
          new URLSearchParams(location.search).get('agent') === 'workbuddy' &&
          StellaOrganizerEntry.taskCenter() === parent.document.querySelector('iframe.workbuddy-frame').contentWindow""")
        agent_page.locator("[data-cmd=close]").click()
        start_organizer.wait_for()
        assert page.evaluate("tabState.activeTabId") == origin_tab
        assert not center.locator(".organizer-agent-panel").count()
        for key in ("timeline","case_visualization","material_analysis","knowledge_match","fact_check","evidence_book","case_research"):
            card = center.locator(f'#wb-grid [data-wb-start="{key}"]')
            card.click()
            assert center.locator("#wb-ask").inner_text() == card.get_attribute("aria-label")
            assert center.locator("#wb-guide").is_visible() and center.locator("#wb-grid").is_hidden()
            assert center.locator("#wb-presets").is_hidden() and center.locator("#wb-public").is_hidden()
            assert center.locator("#wb-filing-steps [aria-current]").inner_text().endswith("确认并发送")
            assert center.locator("#wb-options").is_visible()
            assert center.locator("#wb-send").is_enabled()
            assert center.locator("#wb-request").input_value() == card.evaluate("e=>StellaWorkBuddy.action(e.dataset.wbStart).prompt")
            assert center.locator("#wb-scope-trigger").get_attribute("title") == "材料/付款.pdf"
            if key == 'case_research':
                shot("workflow-cards")
            else:
                center.locator("#wb-filing-back").click()
                assert not center.locator("#wb-request").input_value()
        page.evaluate("id=>switchTab(id)",hub)
        arrow = {"x":start.bounding_box()["width"]-12,"y":15}
        start.click(position=arrow)
        start.click(position=arrow)
        frame.locator(".wb-context-action").wait_for(state="hidden")
        start.click(position=arrow)
        assert frame.get_by_role("button",name="或交给 AI任务中心").evaluate("e=>document.activeElement===e")
        start.click()
        start.wait_for(state="hidden")
        assert native == [dict(confirm_selection=True,confirmation_token="choice",paths=["材料/付款.pdf"])]
        for mode, field, label in (("knowledge","knowledgeFocus","案件关联知识"),("fact","draft","核对文书事实"),
                                   ("book","draft","按文书编排证据"),("agent","agentGoal","材料分析"),
                                   ("visualization","cv-instruction","诉讼可视化"),("research","caseResearchInstruction","案件研究")):
            frame.locator(f"#{mode}Mode").click()
            selector = "#submit"
            if field == "draft":
                frame.locator("#draftOptions summary").click()
            elif mode == "research":
                frame.locator("#caseResearchStartAI").click()
                selector = "#caseResearchGenerateAI"
            elif mode == "visualization":
                frame.locator(".cv-template").first.click()
                selector = '[data-v-action=generate]'
            frame.locator("#"+field).fill("模拟要求"+mode)
            hover(frame.locator(selector)).click()
            center.get_by_text("替换草稿",exact=True).click()
            center.locator("#wb-ask").filter(has_text=label).wait_for()
            assert not center.locator("#wb-scope-trigger[title='材料/付款.pdf']").count()
            if field == "draft":
                assert "文书.txt" in center.locator("#wb-materials").inner_text()
                assert "文书.txt" in center.locator(".wb-document-picker").inner_text()
            else:
                assert "模拟要求"+mode in center.locator("#wb-request").input_value()
            if mode == "visualization":
                assert "资金流向" in center.locator("#wb-request").input_value()
                center.locator("#wb-send").click()
                center.locator("#wb-case-review").get_by_text("仅临时使用").click()
                assert reviewed[-1]["scope"]["paths"] == ["__CASE_ROOT__"]
                center.locator("#wb-approve-case").click()
                center.get_by_text("已核对模拟模板").wait_for()
            page.evaluate("id=>switchTab(id)",hub)
        assert frame.locator("#caseResearchInstruction").input_value() == "模拟要求research"
        frame.locator("#caseResearchCancel").click()
        assert not frame.locator("#caseTaskResults,.case-output-frame").count()
        chart_reply = checked_result(json.dumps({"diagrams":[dict(template_id="party-relationships",
            document=dict(title="租赁关系",layout="network",nodes=[dict(id="a",label="甲公司",detail="出租人"),
                dict(id="b",label="乙公司",detail="承租人")],
                edges=[{"id":"e","from":"a","to":"b","label":"出租商铺","source_ids":["s"]}],
                sources=[dict(id="s",path="合同.pdf",locator="第3条",quote="甲向乙出租商铺")]))]}),["party-relationships"])
        assert center.locator("body").evaluate("""async (_,text)=>{
            const el=StellaWorkBuddy.tasks.resultBody(text,{workflow:'case_visualization',result:text});
            return !el.textContent && !el.querySelector('iframe,article');
        }""",chart_reply)
        routed.append(dict(id="saved",record_id="saved",title="诉讼可视化",state="done",archived=True,created_at="2026-12-20T12:00:00"))
        frame.locator("#visualizationMode").click()
        canvas = frame.locator("#caseVisualization .cv-canvas svg").first
        canvas.wait_for()
        frame.locator('[data-v-part="save-state"]').get_by_text("由 WorkBuddy 生成").wait_for()
        assert "出租商铺" in frame.locator(".cv-canvas").inner_text() or "出租商铺" in canvas.text_content()
        assert frame.locator("body").evaluate("""async (_,text)=>{
            const doc=JSON.parse(text).diagrams[0].document;
            const png=await StellaCaseVisualizationRenderer.exportBlob(doc,'png');
            return png.type==='image/png' && png.size>0;
        }""",chart_reply)
        shot("native-diagram")
        frame.locator("#caseTitleSwitch").click()
        frame.locator("#caseResults [data-case-index]").filter(has_text=names[1]).first.click()
        canvas.wait_for(state="hidden")
        page.wait_for_function("id=>tabState.tabs.find(tab=>tab.id===id).data.caseId===1",arg=hub)
        page.evaluate("()=>switchTab(tabState.tabs.find(tab=>tab.type==='workbuddy_manager').id)")
        center.locator("body").evaluate("""(_,text)=>{
          const task={id:'saved',case:{case_id:2},workflow:'case_visualization',archived:true,result:text};
          const buttons=StellaWorkBuddy.tasks.resultActions(task,text);
          buttons.id='testOpenResult';
          document.body.prepend(buttons);
        }""",chart_reply)
        center.locator("#testOpenResult button").first.click()
        frame.locator(".cv-canvas svg").first.wait_for()
        source_hub = page.evaluate("tabState.activeTabId")
        assert source_hub!=hub  # opened the second case while the first was still open
        frame.locator("#pleadingsMode").click()
        center.get_by_text("替换草稿",exact=True).click()
        center.locator('[data-goal="response"] input:checked').wait_for()
        center.locator('[data-goal="appeal"]').click()
        center.locator(".pl-option").filter(has_text="保存到本案").click()
        assert center.locator(".pl-goal input:checked").count()==2
        center.locator("#wb-request").fill("先核对争点，使用附件中的金额")
        center.locator("#wb-pleadings").click()
        assert center.locator("#wb-draft-choice").is_hidden()
        center.locator("#wb-draft-hub").click()
        assert page.evaluate("tabState.activeTabId")==source_hub
        frame.locator("#pleadingsMode").click()
        center.locator(".pl-area").get_by_text("仅临时保留",exact=False).wait_for()
        assert center.locator("#wb-request").input_value()=="先核对争点，使用附件中的金额"
        assert center.locator(".pl-goal input:checked").count()==2
        scope_summary=center.locator(".pl-materials summary")
        scope_summary.filter(has_text="整个案件文件夹").wait_for()
        assert center.locator("#wb-scope-trigger").is_hidden()
        scope_summary.click()
        center.locator("#wb-scope-trigger").wait_for()
        assert center.locator("#wb-scope-trigger").inner_text().startswith("整个案件文件夹")
        scope_summary.click()
        assert page.locator("iframe.workbuddy-frame").count()==1
        shot("drafting-hub")
        page.evaluate("""()=>openTaskAnswer({question:'匿名研究问题',answer:'## 研究结论\\n\\n核对交付凭证',
                         agent:'codex',artifacts:[],createdAt:'2026-12-23T12:00:00'})""")
        answer = page.locator("#ask-chat-area .ask-msg-ai").last
        answer.get_by_text("由 Codex 生成", exact=True).wait_for()
        answer.locator(".ask-msg-bubble h2").filter(has_text="研究结论").wait_for()
        assert answer.locator(".ask-msg-actions").count()
        # Selecting one file starts a fresh, unsent fact check and preserves another draft in the same case.
        original = page.evaluate("()=>{openCaseWorkflowsTab(1, '', 'fact');return tabState.activeTabId}")
        frame.locator("#draftOptions summary").click()
        frame.locator("#draft").fill("正在修改的文书")
        # The organizer owns a separate tab without unloading the workbench.
        frame.locator("#organizeCase").click()
        organizer = page.frame_locator(".tab-page.active > iframe.case-organizer-frame")
        organizer.locator("main#organizerPage [data-cmd=scan]").wait_for()
        assert not organizer.locator("dialog.stella-organizer").count()
        assert organizer.locator("main#organizerPage").evaluate("""el=>{
          const r=el.getBoundingClientRect();
          return r.x===0 && r.y===0 && Math.abs(r.width-innerWidth)<1 && Math.abs(r.height-innerHeight)<1
        }""")
        organizing = page.evaluate("tabState.activeTabId")
        assert organizing != original
        organizer.locator(".org-history").first.click()
        for view in ("stages", "kinds"):
            organizer.locator(f'[data-cmd="view:{view}"]').click()
            frame.locator(f'[data-view="{view}"][aria-pressed=true]').wait_for()
            frame.locator("#cfvFiles .apf-open").first.wait_for()
            assert page.locator("iframe.case-files-frame").count() == 1
            frame.locator("[data-view=disk]").click()
            page.evaluate("id=>switchTab(id)", organizing)
        organizer.locator("header [data-cmd=home]").click()
        organizer.locator("[data-cmd=close]").click()
        frame.locator("#draft").wait_for()
        assert page.evaluate("tabState.activeTabId") == original
        assert frame.locator("#draft").input_value() == "正在修改的文书"
        # A completed handoff should leave the manager active, with no stale result tab.
        frame.locator("body").evaluate("""() => StellaOrganizerEntry.open({
            caseId:1,title:'示例',agent:'native',draftId:'finished'
        })""")
        frame.locator("[data-view=kinds][aria-pressed=true]").wait_for()
        frame.locator("#cfvFiles .apf-open").first.wait_for()
        page.locator('iframe.case-organizer-frame[src*="draft_id=finished"]').wait_for(state="detached")
        frame.locator("[data-view=stages]").click()
        page.evaluate("id=>switchTab(id)", original)
        assert frame.locator("#draft").input_value() == "正在修改的文书"
        frame.locator("#caseMultiView").click()
        frame.locator("[data-view=stages][aria-pressed=true]").wait_for()
        frame.locator("#cfvFiles .apf-open").first.wait_for()
        assert frame.locator("[data-view=stages][aria-pressed=true]").is_visible()
        frame.locator("[data-view=disk]").click()
        source = page.evaluate("()=>{openCaseFilesTab(1);return tabState.activeTabId}")
        assert source not in (organizing, original)
        document = frame.locator('.file-row[data-path="模拟答辩稿.docx"]')
        document.click()
        check = frame.get_by_role("button", name="核对文书事实", exact=True)
        check.wait_for()
        frame.locator("#cfvOrganize").click()
        organizer.locator("[data-cmd=scan]").wait_for()
        assert page.evaluate("tabState.activeTabId") == organizing
        labels = page.locator("#case-files-tab-floating-menu .workspace-tab-menu-meta").all_text_contents()
        assert {"文件整理", "文件整理 · WorkBuddy", "文件管理与多视图"} <= set(labels)
        assert page.locator("iframe.case-organizer-frame[src*='agent=native']").count() == 1
        organizer.locator("[data-cmd=close]").click()
        document.wait_for()
        assert page.evaluate("tabState.activeTabId") == source
        assert document.locator(".disk-check").is_checked()
        frame.locator('.file-row[data-path="对账单.pdf"]').click(modifiers=["Shift"])
        assert check.is_hidden()
        document.click()
        check.click()
        frame.locator("#draftFile").filter(has_text="模拟答辩稿.docx").wait_for()
        assert frame.locator("#sourceCount").text_content().startswith("0 份")
        assert not frame.locator("#draft").input_value()
        assert page.evaluate("tabState.activeTabId") != original
        assert page.evaluate("""() => !JSON.stringify(tabState.tabs).includes('模拟答辩稿.docx') &&
            !document.querySelector('.tab-page.active > iframe').stellaTask""")
        frame.locator("#caseHubBack").click()
        document.wait_for()
        assert page.evaluate("tabState.activeTabId") == source
        page.evaluate("id=>switchTab(id)", original)
        assert frame.locator("#draft").input_value() == "正在修改的文书"
        # Let WebKit finish the initial history fetch before replacing the whole document.
        with page.expect_event("requestfinished", predicate=lambda req:req.url.endswith("/workbuddy/tasks/history")):
            page.goto(origin+"/workbuddy-manager")
        with page.expect_navigation():
            page.evaluate("""()=>StellaWorkBuddy.tasks.resultLink({id:'study-fixture',archived:true,kind:'study'}).click()""")
        answer.get_by_text("由 WorkBuddy 生成", exact=True).wait_for()
        answer.locator(".ask-msg-bubble h2").filter(has_text="研究结论").wait_for()
        assert "study-fixture" not in page.url
        assert not writes, writes
        assert not errors, errors
        print(engine, "OK: contextual drafts, case change, keyboard, filing selection, task tab reuse and eight case workflows")
    except Exception:
        shot("failure")
        print(errors, writes, page.evaluate("({id:tabState.activeTabId,pending:window.StellaPendingCaseRecord?.key,frames:[...document.querySelectorAll('iframe.tab-iframe')].map(f=>f.contentWindow.location.pathname+f.contentWindow.location.search)})"))
        raise
    finally:
        page.close()


def check_deliveries(browser, engine):
    from urllib.parse import urlsplit
    from backend.task_case_output import checked_output, export, present, copy_text, native_record
    from tests.test_task_case_output import examples
    page = browser.new_page(viewport={"width":1440,"height":900}, service_workers="block", reduced_motion="reduce")
    page.set_default_timeout(5000)
    errors, exports, unexpected, records = [], [], [], []
    page.on("pageerror",lambda error:errors.append(str(error)))
    data = {}
    def route_local(route):
        request = route.request
        path = urlsplit(request.url).path
        if request.url.startswith("blob:" + origin + "/"):
            return route.continue_()
        if not request.url.startswith(origin + "/"):
            return route.abort()
        if path.startswith("/static/"):
            asset = (FRONT / path[8:]).resolve()
            if asset.is_file() and FRONT in asset.parents:
                return route.fulfill(path=asset)
            return route.abort()
        if path in ("/case-workflows","/workbuddy-manager"):
            return route.fulfill(path=FRONT/(path[1:]+".html"))
        if path == "/api/download-center/records" and request.method == "POST":
            records.append(request.post_data_json)
            return route.fulfill(json=dict(records[-1], id=str(len(records))))
        if path.startswith("/api/download-center/records/") and path.endswith("/file"):
            if request.method == "POST":
                return route.fulfill(json={"status":"completed","phase":"已下载"})
            return route.fulfill(content_type="application/octet-stream",body=b"fixture")
        if path.endswith("/case-results"):
            match = request.post_data_json["workflow"] == data.get("workflow") and "workbuddy" in path
            return route.fulfill(json={"items":[dict(id="saved",record_id="saved",title="已存成果",state="done",archived=True,
                created_at="2026-12-20T12:00:00")] if match else []})
        if path == "/api/workbuddy/tasks/case-record":
            params = request.post_data_json
            assert params["case_id"]==(data.get("case") or {}).get("case_id",0) and params["workflow"]==data["workflow"]
            record=native_record(data,"WorkBuddy")
            if params["case_id"] and params["workflow"]=="timeline":
                if params.get("material"):
                    assert params["material"]=="合同.pdf"
                    if params.get("page"):
                        import fitz
                        with fitz.open() as doc:
                            doc.new_page()
                            return route.fulfill(content_type="image/png",body=doc[0].get_pixmap().tobytes("png"),
                                headers={"X-Stella-Citation-Status":"exact_text","X-Stella-Citation-Y":"0.3"})
                    return route.fulfill(json=dict(pages=2,page_basis="原件物理页码"))
                # Simulate a server-verified quote in a live task. It has no saved
                # case hash yet and must still use the scoped preview route.
                event = record["timeline_events"][0]
                event["evidence"][0].update(bound=True, modified_ns="1", verified=True,
                                             verification_note="已逐字匹配原文，证明力待复核。")
                event["verification_note"] = "所列日期未见于已核对的引文，请核对原件。"
            if params.get("commit"):
                records.append(params)
            return route.fulfill(json=dict(record=record,revision="v1"))
        if path == "/api/workbuddy/tasks/saved-export":
            body = request.post_data_json
            assert body["revision"] == "v1"
            response = export(data,body["format"],body.get("case_options"))
            exports.append(body["format"])
            return route.fulfill(body=response.body, content_type=response.media_type, headers=dict(response.headers))
        if path == "/api/workbuddy/settings":
            return route.fulfill(json=dict(enabled=True,registered=True,task_handoff=True,shortcuts=[],permissions={}))
        if path == "/api/ai-task-center":
            return route.fulfill(json=dict(workbuddy=True,codex=False))
        if path=="/api/case-workflows/cases/2":
            return route.fulfill(json=dict(id=2,title="甲与乙买卖合同纠纷"))
        if path=="/api/case-workflows/cases/2/tasks/saved/timeline-name":
            assert request.method == "PUT" and records[-1]["commit"]
            assert request.post_data_json == {"name":"交付经过","previous_name":""}
            data["named"] = dict(native_record(data,"WorkBuddy"),timeline_name="交付经过")
            return route.fulfill(json=dict(id="saved",timeline_name="交付经过"))
        if path=="/api/case-workflows/cases/2/tasks" and data.get("named"):
            return route.fulfill(json={"items":[data["named"]]})
        if path.endswith("/timeline-export-files"):
            assert records and records[-1]["commit"]
            exports.append("pdf")
            return route.fulfill(json=dict(records=[dict(name="双侧时间轴.pdf",path="时间轴成果/双侧时间轴.pdf")]))
        if path.startswith("/api/case-research/") and path.endswith("/articles"):
            return route.fulfill(json=dict(articles=[],recommendations=[]))
        if path.endswith("/timeline-auto") or "material-preview" in path:
            unexpected.append(path)
        return route.fulfill(json={"items":[],"total":0,"groups":[]})
    page.route("**/*",route_local)
    frame = page
    modes = dict(timeline='',material_analysis='tasks',knowledge_match='knowledge',fact_check='fact',
                 evidence_book='evidence',case_research='research')
    for kind, body in {**examples(),"case_research":None}.items():
        data = dict(id="saved",created_at="2026-12-20T12:00:00",archived=True,revision="v1",case=dict(case_id=2),title="模拟交付",state="done",
                    workflow=kind, result="# 案件要点\n\n## 交付争议")
        if body:
            output = checked_output(kind,json.dumps(body))
            data.update(case_output=output,result=copy_text(output))
            present(data)
        page.goto(origin+"/case-workflows?case_id=2&mode="+modes[kind])
        try:
            page.get_by_text("由 WorkBuddy 生成",exact=False).first.wait_for(state="attached")
            assert not page.locator("#caseTaskResults,.case-output-frame,.case-task-report").count()
            if kind == "timeline":
                assert page.locator("#topTimelineExport:visible").count()==1
                frame.locator(".timeline-mini button").nth(1).click()
                frame.locator(".timeline-source-link").first.click()
                frame.locator("#previewQuote").get_by_text("甲公司向乙公司交付商品。").wait_for()
                frame.frame_locator("#sourcePreview").locator("#pageViewer #page").wait_for()
                assert "第 2 / 2 页" in frame.frame_locator("#sourcePreview").locator("#position").inner_text()
                frame.locator("#closePreview").click()
                frame.locator(".timeline-event").first.click()
                frame.locator("#timelineEventReview").wait_for()
                assert "所列日期" in frame.locator("#timelineEventReview [data-event-check]").inner_text()
                assert frame.locator("#timelineEventReview [data-citation-check]").inner_text() == "引句已逐字匹配"
                frame.locator("#closeTimelineReview").click()
                assert frame.locator(".timeline-pair").count() == 3
                assert frame.locator(".timeline-date").first.inner_text() == "2025年1月"
                frame.locator("#refresh").click()
                frame.locator('[data-time-filter="unknown"]').click()
                assert frame.locator(".timeline-pair").count() == 1
                frame.locator("#resetTimelineFilters").click()
                frame.locator("#topTimelineExport").click()
                frame.locator(".export-paper img").wait_for()
                frame.locator('[data-export-style="dual"]').click()
                frame.locator(".export-paper img").wait_for()
                frame.locator("#saveTimeline").click()
                frame.locator(".timeline-export-done").wait_for()
                frame.locator("#timelineDelivery > summary").click()
                frame.locator("body").evaluate("()=>scrollTo(0,0)")
                frame.reload()
                frame.locator(".timeline-workbench").wait_for()
                frame.locator("#timelineMode").hover()
                frame.locator("[data-rename-timeline]").click()
                frame.locator("#timelineName").fill("交付经过")
                assert frame.locator("#timelineRenameSave").inner_text()=="保存到本案"
                frame.locator("#timelineRenameSave").click()
                frame.locator("#timelineRename").wait_for(state="hidden")
                frame.locator("#timelineMode").hover()
                frame.locator("#tasks").get_by_text("交付经过").wait_for()
                assert frame.locator("#tasks [data-job]").count()==1
                page.keyboard.press("Escape")
            if kind == "fact_check":
                frame.locator('[data-fact-filter="missing"]').click()
                reason = frame.locator(".fact-reason").inner_text()
                assert "未调阅" in reason and frame.locator(".fact-material-review").inner_text().count(reason) == 1
                frame.locator('.fact-rail-item[data-fact-select="2"]').click()
                frame.locator(".fact-document-statement").get_by_text("已收到付款。").wait_for()
                selected = frame.locator('[data-fact-filter="missing"]')
                selected.hover()
                assert selected.evaluate("(el)=>getComputedStyle(el).backgroundColor===getComputedStyle(el).borderTopColor")
                assert frame.locator("#saveReview").is_visible()
            if kind == "material_analysis":
                frame.locator('[data-agent-view="focus"]').click()
                frame.locator('.agent-index-button').filter(has_text='材料依据待核').click()
                frame.locator(".agent-findings").get_by_text("材料依据待核").wait_for()
                assert not frame.locator("[data-agent-open-source]").count()
            if kind == "knowledge_match":
                frame.locator(".knowledge-evidence summary").click()
                frame.get_by_text("签收可作为交付凭证。").wait_for()
                assert not frame.locator("[data-knowledge-add]").first.is_visible()
            if kind == "evidence_book":
                frame.locator(".evidence-order-item").click()
                assert frame.locator('[data-field="purpose"]').input_value() == "证明交付义务"
                assert frame.locator("#savePlan").is_visible()
            if kind == "case_research":
                frame.locator("#caseResearchSuggestionText").get_by_text("交付争议").wait_for()
            if os.getenv("STELLA_UI_CAPTURE"):
                page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"output-{engine}-{kind}.png"))
            assert frame.locator("body").evaluate("(el)=>el.scrollWidth<=innerWidth+1")
            data['case']=None
            with page.expect_navigation():
                page.evaluate("task=>StellaCaseTaskResults.navigate(task,'workbuddy')",data)
            page.get_by_text("由 WorkBuddy 生成",exact=False).first.wait_for(state="visible")
            assert 'saved' not in page.url and not page.locator("#caseTaskResults,.case-output-frame").count()
            assert not unexpected, unexpected
            assert not errors, errors
        except Exception:
            print(kind,errors,unexpected,frame.locator("body").inner_text()[:700],flush=True)
            raise
    assert exports.count("preview") >= 2 and "pdf" in exports
    page.close()
    print(engine, "native deliveries passed", flush=True)


if __name__ == "__main__":
    if os.getenv("STELLA_RUN_BROWSER_TESTS") != "1":
        raise SystemExit("Set STELLA_RUN_BROWSER_TESTS=1 for the isolated browser check")
    with sync_playwright() as playwright:
        for engine in (("chromium",) if os.getenv("STELLA_CHROMIUM_ONLY") else ("chromium","webkit")):
            executable = os.getenv("STELLA_TEST_BROWSER_PATH") if engine == "webkit" else None
            if executable:
                assert Path(executable).resolve().name == "pw_run.sh"
            browser = getattr(playwright, engine).launch(headless=True, executable_path=executable)
            try:
                check_deliveries(browser, engine)
                check_entries(browser, engine)
            finally:
                browser.close()

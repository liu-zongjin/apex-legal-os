"""Opt-in integration. Uses the bundled browser, a private loopback app and fictional records."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import sync_playwright
import uvicorn

from tests.test_workbuddy_tasks import DRAFT, HandoffTests
from tests.test_workbuddy_connector import legacy_case_history
from tests.test_workbuddy_actions import WorkBuddyActionsTests
from backend.workbuddy_connector import SCOPES
from backend.workbuddy_activity import Activity

FRONT = Path(__file__).resolve().parents[1] / "frontend"


def check_task_navigation(page, el):
    """Delay real responses so a second action always precedes the first completion."""
    history = el('.wb-nav a[href="#workbuddy-activity-title"]')
    detail = el("#wb-detail")
    first = el("#wb-journal .wb-task-row").filter(has_text="示例任务 7")
    second = el("#wb-journal .wb-task-row").filter(has_text="示例任务 8")
    compose = el("#wb-request")
    reply = detail.locator(".wb-history-reply textarea")
    first.click()
    detail.filter(has_text="匿名回答 7").wait_for()
    reply.fill("待发送的追问")
    waiting = []

    def hold_recent(route):
        if route.request.headers.get("x-stella-recent") == "1" and not waiting:
            waiting.append(route)
        else:
            route.continue_()

    feed = "**/api/workbuddy/tasks"

    def open_from_history():
        history.click()
        target = second.element_handle()
        page.route(feed, hold_recent)
        with page.expect_request(lambda r: r.url.endswith("/workbuddy/tasks") and r.headers.get("x-stella-recent") == "1"):
            target.click()
        return target

    def finish_open(target):
        waiting.pop().continue_()
        page.unroute(feed, hold_recent)
        # The old row is detached while changing pages. Its busy state tracks the original click.
        target.owner_frame().wait_for_function("e=>!e.hasAttribute('aria-busy')", arg=target)

    target = open_from_history()
    previous_visible = detail.filter(has_text="匿名回答 7").is_visible()
    compose.fill("优先保留我的输入")
    finish_open(target)
    detail.filter(has_text="匿名回答 8").wait_for()
    composing = compose.evaluate("e=>document.activeElement===e")
    assert reply.input_value() == ""

    # Opening a task must not steal focus after a subsequent edit in the search area.
    endpoint = "**/api/workbuddy/tasks/details"
    history.click()
    page.route(endpoint, lambda route: waiting.append(route), times=1)
    with page.expect_request(endpoint):
        first.click()
    search = el("#wb-search")
    search.focus()
    waiting.pop().continue_()
    detail.filter(has_text="匿名回答 7").wait_for()
    searching = search.evaluate("e=>document.activeElement===e")
    assert not previous_visible and composing and searching, (previous_visible, composing, searching)
    assert reply.input_value() == "待发送的追问"

    # A later selection wins even if the earlier page activation finishes last.
    target = open_from_history()
    history.click()
    first.click()
    detail.filter(has_text="匿名回答 7").wait_for()
    reply.fill("以新的选择为准")
    finish_open(target)
    assert detail.filter(has_text="匿名回答 7").is_visible()
    assert el("#wb-journal .wb-record-toggle:visible").count() == 0
    assert reply.input_value() == "以新的选择为准"
    reply.fill("")

    history.click()
    page.route(endpoint, lambda route: waiting.append(route), times=1)
    with page.expect_request(endpoint):
        second.click()
    el("body").evaluate("()=>Object.defineProperty(document,'hidden',{value:true,configurable:true})")
    waiting.pop().continue_()
    detail.filter(has_text="匿名回答 8").wait_for()
    assert not detail.evaluate("e=>e.contains(document.activeElement)")
    el("body").evaluate("()=>delete document.hidden")
    compose.fill("")
    detail.get_by_text("收起", exact=True).click()


def test_ui(engine, fixture, origin, launcher):
    def mcp(name, **kwargs):
        message = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": kwargs}}
        res = subprocess.run([sys.executable, "-B", str(fixture.app.pairing.with_name("stdio.py"))], check=True,
                             input=json.dumps(message) + "\n", capture_output=True, text=True, timeout=15)
        result = json.loads(res.stdout)["result"]
        assert not result.get("isError"), result
        return json.loads(result["content"][0]["text"])

    with sync_playwright() as p, tempfile.TemporaryDirectory() as outside:
        assert engine in ("chromium", "webkit")
        executable = os.getenv("STELLA_TEST_BROWSER_PATH") if engine == "webkit" else None
        if executable:
            assert Path(executable).resolve().name == "pw_run.sh"
        browser = getattr(p, engine).launch(headless=True, executable_path=executable)
        page = browser.new_page(viewport={"width": 1440, "height": 860}, reduced_motion="reduce")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda msg: print(msg.text[:160]) if msg.type == "error" else None)
        page.set_default_timeout(6000)
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
        page.route("https://example.invalid/v1/messages", lambda route: route.fulfill(json={"messages": []}))
        page.route("**/api/automated-filing/folder/select", lambda route: route.fulfill(
            json={"folder_path": str(fixture.app.runtime / "申请材料")}))
        case_name = "示例合同争议 · 甲建设集团有限公司与乙工程有限公司建设工程施工合同纠纷"
        case_items = [{"id": 1, "title": case_name, "current_stage": "一审", "case_type": "模拟案由",
                       "case_numbers":[{"case_no":"（2099）示例01号"}]}]
        page.route("**/api/case-manager/case-lookup?*", lambda route: route.fulfill(json={"items":case_items}))
        page.route("**/api/case-manager/court-online/**", lambda route: route.fulfill(json={"logged_in":False}))
        writes, intercepted = [], []
        def intercept_draft(route):
            if route.request.method != "POST":
                return route.continue_()
            intercepted.append(route.request.url.split("?")[0].split("/")[-1])
            route.fulfill(json={"ok": True})
        page.route("**/api/automated-filing/jobs/*/api-execute*", intercept_draft)
        page.route("**/api/automated-filing/jobs/*/execution-run", intercept_draft)
        page.on("request", lambda req: writes.append(req.url) if req.method != "GET" and
                "/api/automated-filing/jobs/" in req.url else None)
        page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText: async t=>window.copied=t}})")
        page.goto(origin + "/")
        frame = page.frame_locator("iframe.workbuddy-frame")
        el = frame.locator
        journal = el("#wb-journal")
        entries = journal.locator(":scope > .wb-journal-item > .wb-saved-row > .wb-record-toggle")
        history = el('.wb-nav a[href="#workbuddy-activity-title"]')
        quick = el('.wb-nav a[href="#wb-quick-title"]')
        filters = el("#wb-history-filter")

        def saved_only():
            filters.click()
            el("#wb-saved-only").click()
            filters.click()

        def entry_ids():
            return entries.evaluate_all("rows=>rows.map(row=>row.dataset.id)")

        def shot(label):
            out = os.getenv("STELLA_UI_CAPTURE")
            if out:
                page.screenshot(path=str(Path(out) / f"tasks-{engine}-{label}.png"))

        root = Path(outside) / "独立参考目录"
        (root / "子目录").mkdir(parents=True)
        (root / "子目录/说明.txt").write_text("供本次参考", encoding="utf-8")

        def select_folder(*, keep=False):
            launches = launcher.call_count
            label = el("#wb-materials .wb-folder-label").filter(has_text=root.name)
            with patch("backend.platform_files.run", return_value=subprocess.CompletedProcess([], 0, str(root), "")) as picker:
                el("#wb-attach").click()
                el(".cx-options .cx-option").filter(has_text="选择文件夹").click()
                label.wait_for()
                picker.assert_called_once()
            label.click()
            el("#wb-materials .wb-folder-list").filter(has_text="子目录/说明.txt").wait_for()
            assert "供本次参考" not in el("#wb-materials").inner_text()
            label.click()
            assert launcher.call_count == launches
            if not keep:
                el("#wb-materials .wb-chip-folder .wb-remove").click()
                assert not label.count()

        def check_reference(task_id, task):
            item, = task["case_materials"]["items"]
            assert item["filename"] == "独立参考目录/子目录/说明.txt"
            read = mcp("stella_read_case_material", task_id=task_id, action="read", file_id=item["file_id"])
            assert read["text"] == "供本次参考"

        try:
            el("#wb-request").wait_for()
            assert el(".wb-card").count() == 6
            request = el("#wb-request")
            el("#workbuddy-activity-message").filter(has_text="还没有任务").wait_for()
            shot("home-empty")
            select_folder()
            el("#wb-keep").click()
            assert el("#wb-keep").get_attribute("aria-expanded") == "true"
            page.keyboard.press("Escape")
            assert el("#wb-keep").evaluate("e=>e===document.activeElement")
            assert el("#wb-keep").get_attribute("aria-expanded") == "false"
            # Each card leads with its own input or a local result. None sends on click.
            el("body").evaluate("""()=>localStorage.setItem('stella.taskPins.workbuddy','["find_case","research"]')""")
            el("#wb-categories [data-group=常用]").click()
            assert el(".wb-launch").count()==1 and el(".wb-launch").first.get_attribute("data-wb-start")=="research"
            el("body").evaluate("()=>localStorage.removeItem('stella.taskPins.workbuddy')")
            el("#wb-categories [data-group=常用]").click()

            def shortcuts():
                return el("#wb-grid [data-wb-start]").evaluate_all("items=>items.map(b=>b.dataset.wbStart)")

            def saved_pins():
                return page.evaluate("JSON.parse(localStorage.getItem('stella.taskPins.workbuddy'))")

            cards = el("#wb-grid .wb-card")
            grips = el("#wb-grid .wb-grip")
            original_pins = shortcuts()
            moved = original_pins[1:] + original_pins[:1]
            assert not grips.count()
            cards.first.hover()
            initial = cards.first.bounding_box()
            page.mouse.down()
            grips.first.wait_for()
            assert cards.first.bounding_box() == initial
            assert el("#wb-customize").get_attribute("aria-expanded") == "true"
            assert saved_pins() is None and not el("#wb-grid .wb-copy").count()
            last = cards.last.bounding_box()
            page.mouse.move(last["x"] + last["width"]/2, last["y"] + last["height"]/2, steps=8)
            page.mouse.up()
            assert saved_pins() == moved
            # In one column the last slot starts offscreen. Moving cards must not
            # pull the page along with them before the pointer reaches the edge.
            page.set_viewport_size({"width":390,"height":480})
            grid = el("#wb-grid")
            grid.evaluate("g=>g.scrollIntoView({block:'start'})")
            handle = el("#wb-grid .wb-grip").first
            handle.hover()
            x = handle.bounding_box()["x"] + 16
            page.mouse.down()
            page.mouse.move(x, 260, steps=8)
            assert abs(grid.bounding_box()["y"]) < 2
            page.mouse.move(x, 470, steps=6)
            el("#wb-results").filter(has_text="第 6 位").wait_for()
            assert saved_pins() == moved
            page.keyboard.press("Escape")
            page.mouse.up()
            assert saved_pins() == moved
            page.set_viewport_size({"width":1440,"height":860})
            el("#wb-customize").click()
            assert not grips.count() and shortcuts() == moved
            cards.first.hover()
            page.mouse.down()
            grips.first.wait_for()
            page.mouse.up()
            assert el("#wb-arrange").is_visible() and el("#wb-grid .wb-unpin").count() == 6
            el("#wb-cancel-pins").click()
            assert request.is_visible() and not request.input_value() and el("#wb-grid").is_visible()
            assert el("body").evaluate("()=>window.copied===undefined") and not launcher.called
            el("#wb-categories [data-group=全部]").click()
            assert el("[data-wb-start=find_case], #wb-grid .wb-grip").count()==0
            keys = shortcuts()
            el("#wb-defaults").click()
            assert el("#wb-grid [data-default-model]").evaluate_all("items=>items.map(b=>b.dataset.defaultModel)")==keys
            for key,label in (("timeline","快速"),("fact_check","Test Model Large")):
                card = el(f"[data-default-model={key}]")
                card.click()
                el("#wb-grid .cx-option").filter(has_text=label).click()
                card.filter(has_text=label).wait_for()
            assert not launcher.called
            shot("default-models")
            el("#wb-defaults").click()
            page.reload()
            el("#wb-grid [data-wb-start]").first.wait_for()
            assert not grips.count() and shortcuts() == moved
            el("#wb-categories [data-group=全部]").click()
            el("[data-wb-start=timeline]").click()
            assert el("#wb-send").is_hidden()
            el("#wb-guide").get_by_text("直接输入案情").click()
            assert "快速" in el("#wb-models").inner_text()
            assert el("#wb-send").is_disabled()
            el("#wb-filing-back").click()
            el("[data-wb-start=case_visualization]").click()
            shot("guide-visualization")
            el("#wb-guide").get_by_text("直接输入案情").click()
            request.fill(request.input_value()+"请围绕模拟合同处理")
            el("#wb-options").get_by_text("资金流向图").click()
            assert el("#wb-send").is_enabled()
            shot("guide-diagram")
            for width in (390, 768, 1440):
                page.set_viewport_size({"width":width,"height":860})
                assert el("#wb-task-home").evaluate("e=>e.scrollWidth<=e.clientWidth+1"), width
            el("#wb-templates").click()
            el("#wb-draft-panel input").fill("模拟制图")
            el("#wb-draft-panel button").filter(has_text="保存指令").click()
            el("#wb-filing-back").click()
            assert request.input_value() == "请围绕模拟合同处理"
            request.fill("")
            el("#wb-templates").click()
            el("#wb-draft-panel button").filter(has_text="模拟制图").click()
            assert el("#wb-ask").inner_text() == "诉讼可视化"
            assert el("#wb-options [aria-pressed=true]").inner_text() == "资金流向图"
            assert request.input_value().count("诉讼图稿") == 1
            el("#wb-filing-back").click()
            assert request.input_value() == "请围绕模拟合同处理"
            el("[data-wb-start=fact_check]").click()
            assert "Test Model Large" in el("#wb-models").inner_text()
            assert "图稿" not in request.input_value() and "核对文书" in request.input_value()
            el("#wb-files").set_input_files([dict(name=name,mimeType="text/plain",buffer=b"example")
                                             for name in ("文书.txt","证据.txt")])
            el(".wb-document-picker > button").click()
            el(".wb-document-picker .cx-option").filter(has_text="文书.txt").click()
            assert "文书.txt" in el(".wb-document-picker").inner_text()
            shot("guide-document")
            el("#wb-materials .wb-remove").first.click()
            assert "文书.txt" not in el(".wb-document-picker").inner_text()
            el("#wb-materials .wb-remove").click()
            el("#wb-filing-back").click()
            assert request.input_value() == "请围绕模拟合同处理"
            request.fill("")
            assert "跟随 WorkBuddy" in el("#wb-models").inner_text()
            el("#wb-defaults").click()
            el("[data-default-model=timeline]").click()
            el("#wb-grid .cx-option").filter(has_text="沿用原设置").click()
            el("[data-default-model=timeline]").filter(has_text="沿用原设置").wait_for()
            assert "Test Model Large" in el("[data-default-model=fact_check]").inner_text()
            el("#wb-defaults").click()
            el("#wb-search").fill("查案件")
            assert el("#wb-grid .wb-launch").count()==0
            el("#wb-search").press("Escape")
            el("#wb-customize").click()
            assert "查案件" not in el("#wb-arrange").inner_text()
            el("#wb-grid .wb-unpin").first.click()
            assert cards.count() == 5
            el("#wb-arrange button").filter(has_text="取消").click()
            assert shortcuts() == keys and saved_pins() == moved
            el('[data-wb-start="inventory"]').click()
            el("#wb-guide").get_by_text("输入案件信息").click()
            assert el("#wb-send").is_disabled() and "不填也可以" not in el("#wb-guide").inner_text()
            request.fill("示例合同争议")
            assert el("#wb-send").is_enabled()
            request.fill("")
            el("#wb-filing-back").click()
            for action in ("save_article","notes","add_todo","research","brief","digest"):
                el('[data-wb-start="'+action+'"]').click()
                assert all(el(sel).is_hidden() for sel in ("#wb-grid","#wb-public","#wb-presets","#wb-models","#wb-layout"))
                if action == "save_article":
                    for width in (320,390,1024,1440):
                        page.set_viewport_size({"width":width,"height":860})
                        assert el("#wb-filing-back").evaluate("""back=>{
                            const a=back.getBoundingClientRect(), b=document.getElementById('wb-send').getBoundingClientRect();
                            return a.width>0 && a.left>=0 && b.right<=innerWidth && Math.abs(a.top-b.top)<=1 &&
                                a.right<b.left && b.left-a.right<=16;
                        }"""), width
                if action in ("brief","digest"):
                    assert el("#wb-send").is_enabled() and request.is_hidden()
                else:
                    assert request.evaluate("e=>e===document.activeElement")
                    assert el("#wb-send").is_disabled()
                    request.fill("示例文本")
                    assert el("#wb-send").is_enabled()
                    request.fill("")
                select_folder()
                shot("guide-"+action)
                el("#wb-filing-back").click()
            for action in ("archive","inventory"):
                el('[data-wb-start="'+action+'"]').click()
                assert el("#wb-send").is_hidden()
                shot("guide-"+action)
                el("#wb-relate").click()
                el("#wb-case-options [data-case-index]").first.click()
                if action=="archive":
                    assert el("#wb-send").is_hidden()
                    select_folder(keep=True)
                    # Reference folders cannot authorize a bulk write to the case.
                    assert el("#wb-send").is_hidden() or el("#wb-send").is_disabled()
                    el(".wb-archive-folder input").check()
                    assert el("#wb-send").is_enabled()
                    el(".wb-archive-folder input").uncheck()
                    assert el("#wb-send").is_disabled()
                    el("#wb-materials .wb-chip-folder .wb-remove").click()
                    el("#wb-files").set_input_files({"name":"证据.txt","mimeType":"text/plain","buffer":b"example"})
                else:
                    select_folder()
                assert el("#wb-send").is_enabled()
                assert case_name in el(".wb-chip-case").inner_text()
                shot("guide-"+action+"-ready")
                page.set_viewport_size({"width":390,"height":860})
                assert el("#wb-compose").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
                page.set_viewport_size({"width":1440,"height":860})
                el("#wb-filing-back").click()
                el(".wb-chip-case .wb-remove").click()
                if action=="archive":
                    el(".wb-chip-file button").click()
            request.fill("保留草稿")
            for action, expected in (("today","暂无已登记"),("recent","测试文章"),("deadlines","核对异议期限")):
                el('[data-wb-start="'+action+'"]').click()
                el("#wb-preview").filter(has_text=expected).wait_for()
                assert el("#wb-compose").is_hidden() and el("#wb-grid").is_hidden()
                shot("guide-"+action)
                el("#wb-preview").get_by_text("返回快捷操作",exact=True).click()
                assert request.input_value()=="保留草稿"
            assert not launcher.called
            request.fill("")
            el("#wb-categories [data-group=常用]").click()
            el("#wb-layout").click()
            el(".ask-word-sample-ai").uncheck()
            from tests.test_word_sample import specimen
            sample_path = Path(outside) / "范本.docx"
            sample_path.write_bytes(specimen())
            with page.expect_response("**/word-export-layouts/recognize") as recognition:
                el(".ask-word-sample-file").set_input_files(sample_path)
            assert recognition.value.ok, (recognition.value.status, recognition.value.request.header_value("content-length"), recognition.value.text()[:120])
            el(".ask-word-sample-summary").filter(has_text="本机识别").wait_for()
            assert el("[name=document_type]").input_value()=="民事答辩状"
            assert el("[name=body_size]").input_value()=="15.5"
            shot("sample")
            page.set_viewport_size({"width":390,"height":800})
            assert el(".ask-word-export-dialog").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            shot("sample-mobile")
            page.set_viewport_size({"width":1440,"height":860})
            el(".ask-word-adjust").click()
            el("[name=body_after]").fill("6.75")
            el(".ask-word-layout-editor-form button[type=submit]").click()
            el("#wb-layout").filter(has_text="民事答辩状版式").wait_for()
            el("#wb-layout").click()
            current=el("[data-relearn-layout]").first
            original_id=current.get_attribute("data-relearn-layout")
            with page.expect_file_chooser() as files:
                current.click()
            from io import BytesIO
            from tests.test_word_sample_pixels import _reference
            complex_sample = BytesIO()
            _reference("combined")[0].save(complex_sample)
            files.value.set_files({"name":"重识别.docx","mimeType":"application/octet-stream","buffer":complex_sample.getvalue()})
            submit=el(".ask-word-layout-editor-form button[type=submit]").filter(has_text="确认更新此版式")
            submit.wait_for()
            el(".ask-word-sample-summary button").click()
            summary = el(".ask-word-sample-summary").inner_text()
            for part in ("一级标题","五级标题","目录至 3 级","2 个分节","页眉","页脚"):
                assert part in summary, summary
            assert el("[name=document_type]").input_value()=="民事答辩状"
            assert el("[name=header_text]").input_value()==""
            el("[name=header_text]").fill("复核意见")
            page.set_viewport_size({"width":390,"height":800})
            assert el(".ask-word-export-dialog").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            page.set_viewport_size({"width":1440,"height":860})
            assert el(".ask-word-layout-editor-form").get_attribute("data-layout-id")==original_id
            submit.click()
            el("#ask-word-export-modal").wait_for(state="hidden")
            el("#wb-layout").click()
            assert el("[data-relearn-layout]").count()==1
            assert el("[data-relearn-layout]").get_attribute("data-relearn-layout")==original_id
            el("[data-edit-layout]").first.click()
            assert el("[name=header_text]").input_value()=="复核意见"
            assert "2 个分节" in el(".ask-word-sample-summary").inner_text()
            el(".ask-word-layout-editor-hide").click()
            el('[data-layout=auto]').click()
            el(".ask-word-export-confirm").click()
            request.evaluate("""el => openAskWordExportModal(null,el,{layout:"auto",question:"起草民事答辩状"})""")
            assert "民事答辩状版式" in el('.ask-word-layout-card.selected').inner_text()
            el(".ask-word-export-cancel").click()
            el("#wb-customize").click()
            el("#wb-grid .wb-grip").first.press("ArrowRight")
            add = el("#wb-arrange .wb-add-pin").filter(has_text="清点材料")
            assert add.is_disabled()
            el("#wb-grid .wb-unpin").last.click()
            add.click()
            el("#wb-customize").click()
            assert shortcuts() == saved_pins() == [moved[1], moved[0], *moved[2:-1], "inventory"]
            el("#wb-customize").click()
            el("#wb-arrange button").filter(has_text="恢复默认").click()
            assert saved_pins() is None and shortcuts() == original_pins
            request.fill("明天下午三点提醒我联系法官")
            el("#wb-suggestions").filter(has_text="明天下午三点").wait_for()
            el("#wb-suggestions button").filter(has_text="记一条待办").click()
            el("#wb-ask").filter(has_text="记一条待办").wait_for()
            el("#wb-filing-back").click()
            request.fill("")
            el("#wb-files").set_input_files({"name":"虚构判决书.txt","mimeType":"text/plain","buffer":b"example"})
            el("#wb-suggestions button").filter(has_text="提取裁判观点").click()
            assert "提取裁判观点" in request.input_value()
            el("#wb-templates").click()
            el("#wb-draft-panel input").fill("读判决")
            el("#wb-draft-panel button").filter(has_text="保存指令").click()
            el("#wb-materials .wb-remove").click()
            request.fill("")
            el("#wb-templates").click()
            el("#wb-draft-panel button").filter(has_text="读判决").click()
            assert "提取裁判观点" in request.input_value()
            assert not el("#wb-materials .wb-chip").count()
            assert not launcher.called
            request.fill("")
            request.click()
            assert request.evaluate("""e => getComputedStyle(e).boxShadow === 'none'
                && getComputedStyle(e).outlineStyle === 'none' && getComputedStyle(e).resize === 'none'""")
            short = request.bounding_box()["height"]
            request.fill("模拟案情\n" * 15)
            assert short < request.bounding_box()["height"] <= 860 * .3 + 1
            request.fill("")
            assert request.bounding_box()["height"] == short
            request.fill("保留案情")
            el("#wb-presets").click()
            page.keyboard.press("ArrowRight")
            el(".wb-study-item").filter(has_text="联合检索类案").click()
            el("#wb-prepare-status button").filter(has_text="保留并补充问题").click()
            assert request.input_value().endswith("\n保留案情")
            assert el("#wb-options").is_visible()
            external = el('#wb-options [aria-label="WorkBuddy"]')
            assert not el('#wb-options [aria-label="Stella 本地"] [aria-pressed=true]').count()
            database = external.locator("button").filter(has_text="专业案例库")
            assert database.get_attribute("aria-pressed") == "false"
            database.click()
            hint = el("#wb-options").inner_text()
            assert "WorkBuddy 可用的网页或已授权 MCP" in hint and "仅发送去标识的检索词" in hint
            assert database.get_attribute("aria-pressed") == "true"
            el(".wb-chip-task button").click()
            assert "保留案情" in request.input_value()
            request.fill("")
            el("#wb-presets").click()
            page.keyboard.press("ArrowLeft")
            page.keyboard.press("Escape")
            filename = "示例项目" * 12 + "结算说明.pdf"
            el("#wb-files").set_input_files({"name": filename, "mimeType": "application/pdf", "buffer": b"example"})
            assert el("#wb-materials .wb-chip span").get_attribute("title") == filename
            for width in (320, 390, 768, 1040, 1440):
                page.set_viewport_size({"width": width, "height": 860})
                assert el("body").evaluate("()=>document.documentElement.scrollWidth <= innerWidth+1"), width
                assert el("#wb-materials").evaluate("e=>e.scrollWidth <= e.clientWidth+1"), width
                if width in (390, 1440):
                    shot(str(width))
            el("#wb-materials .wb-remove").click()
            assert not el("#wb-materials .wb-chip").count()
            el("body").evaluate("el=>[el,el.parentElement].forEach(x=>x.classList.add('dark-mode'))")
            shot("dark")
            el("body").evaluate("el=>[el,el.parentElement].forEach(x=>x.classList.remove('dark-mode'))")
            models = el("#wb-models")
            def pick_model(label):
                models.locator(".wb-tool").click()
                models.locator(".cx-option").filter(has_text=label).click()
                assert label in models.inner_text()
            assert "跟随 WorkBuddy" in models.inner_text()
            assert "思考强度和上下文窗口" in el("#wb-guidance").inner_text()
            # Change the desktop cache while the same composer stays open.
            product = fixture.app.config.parent / "cache" / "acc-product-config-test.json"
            original = product.read_text()
            sample = json.loads(original)
            sample["models"][0].update(credits="x0.00",maxInputTokens=300000)
            sample["models"][1].update(credits="x0.11",
                reasoning={"supportedEfforts":["low","high","max"],"defaultEffort":"high"},
                contextWindow={"supportedLengths":[300000,600000,1000000],"defaultLength":300000})
            for index in range(15):
                key = f"model-{index}"
                sample["agents"][0]["models"].append(key)
                sample["models"].append({"id":key,"name":f"Example {index}","credits":"x0.50"})
            product.write_text(json.dumps(sample))
            models.locator(".wb-tool").click()
            row = models.locator(".cx-option").filter(has_text="Test Model Large")
            row.hover()
            preview = models.locator(".wb-model-preview")
            assert all(value in preview.inner_text() for value in
                       ("0.11×","低 / 高 / 最大","300K / 600K / 1M","目录默认 高 · 300K","在客户端查看"))
            shot("model-info")
            size = page.viewport_size
            page.set_viewport_size({"width":390,"height":780})
            row.locator(".wb-model-summary").wait_for()
            assert "1M" in row.inner_text()
            assert models.locator(".wb-model-menu").evaluate("""m=>{
                const r=m.getBoundingClientRect();
                return r.right<=innerWidth && r.left>=0 && r.top>=0 && r.bottom<=innerHeight;
            }""")
            shot("model-compact")
            # Do not let a resize-induced hover override the keyboard preview.
            page.mouse.move(4, 4)
            page.set_viewport_size(size)
            preview.wait_for()
            page.keyboard.press("Home")
            page.keyboard.press("ArrowDown")
            assert "0.00×" in preview.inner_text() and "输入上限 300K" in preview.inner_text()
            page.keyboard.press("Escape")
            assert "跟随 WorkBuddy" in models.inner_text()
            product.write_text(original.replace("test-large","test-new").replace("Test Model Large","New model"))
            pick_model("New model")
            product.write_text(original)
            models.locator(".wb-tool").click()
            models.locator(".cx-option").filter(has_text="Test Model Large").wait_for()
            assert "请重选模型" in models.locator(".wb-tool").inner_text()
            assert "New model" not in models.inner_text()
            page.keyboard.press("Escape")
            pick_model("Test Model Large")
            page.route("**/api/workbuddy/settings", lambda route: route.fulfill(status=503,json={}),times=1)
            models.locator(".wb-tool").click()
            models.get_by_text("重新获取模型").click()
            models.locator('.cx-option[aria-pressed=true]').filter(has_text="Test Model Large").wait_for()
            page.keyboard.press("Escape")
            el('[data-wb-start="create_case"]').click()
            assert el("#wb-send").is_hidden()
            assert el("#wb-filing-back").is_visible()
            shot("guide-create_case")
            el("#wb-guide button").filter(has_text="粘贴案情").click()
            el("#wb-filing-more").click()
            assert "跟随 WorkBuddy" in models.inner_text()
            pick_model("快速")
            el("#wb-filing-back").click()
            assert "Test Model Large" in models.inner_text()
            pick_model("跟随 WorkBuddy")
            el('[data-wb-start="create_case"]').click()
            select_folder(keep=True)
            assert el("#wb-send").is_visible() and el("#wb-send").is_enabled()
            el("#wb-compose").evaluate("""el=>{const transfer=new DataTransfer();
                transfer.items.add(new File(['匿名起诉状'], '匿名.txt',{type:'text/plain'}));
                el.dispatchEvent(new DragEvent('drop',{dataTransfer:transfer,bubbles:true,cancelable:true}));}""")
            el(".wb-chip").filter(has_text="匿名.txt").wait_for()
            el("#wb-filing-more").click()
            assert "快速" in models.inner_text()
            el("#wb-send").click()
            el(".wb-task-row").first.wait_for()
            el("#wb-prepare-status").filter(has_text="请在 WorkBuddy").wait_for()
            key = launcher.call_args.args[1]
            assert launcher.call_args.kwargs["model"] == "fast-model"
            intake = mcp("stella_read_task", task_id=key)
            check_reference(key, intake)
            assert not intake["next_page"]
            assert Path(intake["workspace_files"][0]["workspace_file"]).read_text() == "匿名起诉状"
            page.evaluate("document.querySelector('iframe').remove()")
            assert mcp("stella_submit_task", task_id=key, case_draft=DRAFT)["state"] == "review"
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            page.locator("#workbuddy-task-btn[data-task-ready]").wait_for()
            page.locator("#system-messages-btn").click()
            page.locator(".stella-message summary").first.click()
            page.locator(".stella-message button.wb-link").click()
            journal.locator(".wb-row-action").filter(has_text="选择委托人").wait_for()
            assert history.get_attribute("aria-current")=="page"
            journal.locator(".wb-row-action").filter(has_text="选择委托人").click()
            el("#wb-attention button").filter(has_text="选择委托人").wait_for()
            confirm = el("#wb-detail .btn-primary")
            assert confirm.is_disabled()
            checks = el(".wb-choices input")
            checks.last.check()
            checks.first.check()
            assert not checks.last.is_checked()
            assert el('#wb-recent #wb-detail').is_visible()
            review_row = journal.locator('.wb-task-row[aria-expanded=true][aria-controls=wb-detail]')
            review_row.filter(has_text=DRAFT['title']).wait_for()
            assert review_row.get_attribute("data-id") == key
            checks.first.focus()
            el("body").evaluate("""async () => {
                const {items} = await (await fetch('/api/workbuddy/tasks',{headers:{'X-Stella-Tasks':'1'}})).json();
                items[0].remaining -= 60;
                window.dispatchEvent(new CustomEvent('apex:workbuddy-tasks', {detail:items}));
            }""")
            assert checks.first.is_checked() and checks.first.evaluate('e=>document.activeElement === e')
            shot("review")
            confirm.click()
            el("#wb-detail .workbuddy-record-link").wait_for()
            assert fixture.app.action.call_count == 1
            el("#wb-relate").click()
            options = el("#wb-case-options [data-case-index]")
            options.first.wait_for()
            assert not el("#wb-case-search").input_value()
            shot("picker")
            options.first.click()
            case_chip = el(".wb-chip-case")
            scope_trigger = el("#wb-scope-trigger")
            scope_dialog = el("#wb-scope").get_by_role("dialog")
            use_selected = scope_dialog.locator("button").filter(has_text="使用所选")
            whole_case = scope_dialog.get_by_role("button", name="整个案件文件夹", exact=True)
            choose_files = scope_dialog.get_by_role("button", name="按需勾选", exact=True)
            remove_scope = scope_dialog.get_by_role("button", name="移除本案材料", exact=True)
            assert case_name in case_chip.inner_text()
            assert "更换案件" in case_chip.locator("#wb-relate").inner_text()
            assert "解除关联" in case_chip.locator(".wb-remove").get_attribute("aria-label")
            assert "添加本地材料" in el("#wb-attach").inner_text()
            assert "整个案件文件夹" in scope_trigger.inner_text()
            assert "WorkBuddy 可按需调阅" in case_chip.inner_text()
            request.fill("梳理本案材料")
            with page.expect_request("**/api/workbuddy/tasks/case-review") as review_request:
                el("#wb-copy-task").click()
            assert review_request.value.post_data_json["scope"]["paths"] == ["__CASE_ROOT__"]
            el("#wb-case-review").get_by_role("button",name="返回调整").click()
            request.fill("")
            scope_trigger.scroll_into_view_if_needed()
            before = request.bounding_box()
            scope_trigger.click()
            assert whole_case.get_attribute("aria-pressed") == "true"
            choose_files.click()
            el("#wb-scope-tree .apf-open").filter(has_text="申请材料").first.click()
            el('#wb-scope-tree input[aria-label="选择文件 申请材料/附件.docx"]').check()
            assert before and before == request.bounding_box()
            assert "整个案件文件夹" in scope_trigger.inner_text()
            shot("scope")
            use_selected.click()
            scope_dialog.wait_for(state="hidden")
            assert "1 个文件" in scope_trigger.inner_text()
            assert scope_trigger.get_attribute("title") == "申请材料/附件.docx"
            case_chip.locator("#wb-relate").click()
            options.first.click()
            assert scope_trigger.get_attribute("title") == "申请材料/附件.docx"
            for cancel in ("取消", "Escape"):
                scope_trigger.click()
                whole_case.click()
                assert scope_dialog.is_visible() and scope_trigger.get_attribute("title") == "申请材料/附件.docx"
                if cancel == "取消":
                    scope_dialog.get_by_role("button", name=cancel, exact=True).click()
                else:
                    page.keyboard.press(cancel)
                scope_dialog.wait_for(state="hidden")
                assert "1 个文件" in scope_trigger.inner_text()
                assert scope_trigger.get_attribute("title") == "申请材料/附件.docx"
            scope_trigger.click()
            remove_scope.click()
            assert case_name in case_chip.inner_text() and "选取本案材料" in scope_trigger.inner_text()
            case_chip.locator("#wb-relate").click()
            options.first.click()
            assert "选取本案材料" in scope_trigger.inner_text()
            scope_trigger.click()
            whole_case.click()
            assert "选取本案材料" in scope_trigger.inner_text()
            use_selected.click()
            assert "整个案件文件夹" in scope_trigger.inner_text()
            scope_trigger.click()
            remove_scope.click()
            case_items.append({"id":2, "title":"另案示例"})
            def binding(route):
                if route.request.post_data_json["case_id"] == 2:
                    return route.fulfill(json={"binding":"case-two","access":"agent_read_v1"})
                route.continue_()
            page.route("**/api/workbuddy/tasks/case-scope", binding)
            case_chip.locator("#wb-relate").click()
            options.filter(has_text="另案示例").click()
            case_items.pop()
            assert "另案示例" in case_chip.inner_text() and "整个案件文件夹" in scope_trigger.inner_text()
            page.unroute("**/api/workbuddy/tasks/case-scope", binding)
            case_items.append({"id":3, "title":"未绑目录示例","folder_bound":False})
            case_chip.locator("#wb-relate").click()
            options.filter(has_text="未绑目录示例").click()
            case_items.pop()
            assert "尚未绑定案件文件夹" in case_chip.inner_text()
            assert "整个案件文件夹" not in scope_trigger.inner_text()
            case_chip.locator(".wb-remove").click()
            assert case_chip.is_hidden() and scope_trigger.is_hidden()
            assert "关联案件" in el("#wb-relate").inner_text()
            el("#wb-relate").click()
            options.first.click()
            assert case_name in case_chip.inner_text() and "整个案件文件夹" in scope_trigger.inner_text()
            scope_trigger.click()
            choose_files.click()
            el('#wb-scope-tree input[aria-label="选择文件夹 申请材料"]').check()
            assert "整个案件文件夹" in scope_trigger.inner_text()
            use_selected.click()
            assert scope_trigger.get_attribute("title") == "申请材料/"
            el("#wb-categories [data-group=案件]").click()
            el('[data-wb-start="material_analysis"]').click()
            assert "分析案件材料" in el("#wb-request").input_value()
            assert el("#wb-scope-trigger").get_attribute("title") == "申请材料/"
            el("#wb-options").get_by_text("查找证据缺口").click()
            el("#wb-request").fill("比较两份材料")
            el("#wb-copy-task").click()
            review = el("#wb-case-review")
            review.wait_for()
            keep = review.get_by_role("button", name="本次保存 7 天")
            assert keep.get_attribute("aria-pressed") == "false" and not el("#wb-prepare-status button").count()
            assert "WorkBuddy" in review.inner_text() and "申请材料/附件.docx" in review.inner_text()
            assert "云端" in review.inner_text() and "民事起诉状" not in review.inner_text()
            assert len(review.locator(".wb-prompt").inner_text().splitlines()) == 3
            shot("review-scope")
            page.set_viewport_size({"width":390,"height":844})
            assert review.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            shot("review-mobile")
            page.set_viewport_size({"width":1440,"height":860})
            keep.click()
            review.get_by_role("button",name="返回调整").click()
            assert el("#wb-request").input_value() == "比较两份材料"
            assert launcher.call_count == 1
            el("#wb-copy-task").click()
            assert keep.get_attribute("aria-pressed") == "false"
            keep.click()
            assert keep.get_attribute("aria-pressed") == "true"
            el("#wb-approve-case").click()
            el("#wb-prepare-status").filter(has_text="已复制").wait_for()
            el("#wb-categories [data-group=常用]").click()
            prompt = el("body").evaluate("()=>window.copied")
            assert "材料分析" in prompt
            assert "示例合同" not in prompt and "比较" not in prompt and launcher.call_count == 1
            key = journal.locator(".wb-task-row").filter(has_text="材料分析").first.get_attribute("data-id")
            assert key in prompt
            info = mcp("stella_read_task", task_id=key)
            assert info["case"]["case_id"] == 1 and info["user_request"].splitlines() == ["比较两份材料", "分析重点：查找证据缺口"], info["user_request"]
            assert "study" not in info and "按需调阅授权资料" in info["rule"]
            manifest = info["case_materials"]["items"]
            assert manifest and all(item["filename"].startswith("申请材料/") for item in manifest)
            assert "text" not in info and not info["next_page"]
            selected = next(item for item in manifest if item["filename"].endswith("附件.docx"))
            copied = mcp("stella_read_case_material",task_id=key,action="workspace",file_id=selected["file_id"])
            assert Path(copied["workspace_file"]).is_file()
            read = mcp("stella_read_case_material",task_id=key,action="read",file_id=selected["file_id"])
            assert "民事起诉状" in read["text"]
            mcp("stella_submit_task", task_id=key, result=json.dumps(dict(analysis_items=[
                dict(type="issue", title="待核对", analysis="<b>仅显示原文</b>",
                     evidence=[dict(path="附件.docx",quote="民事起诉状",locator="第一段")])])))
            el("#workbuddy-refresh").click()
            journal.locator(f'.wb-task-row[data-id="{key}"]').click()
            el(".wb-result-tools").get_by_text("在案件中台查看").wait_for()
            assert not el("#wb-detail .wb-report,#wb-detail .wb-result").count()
            assert "已调阅 1 份" in el("#wb-detail").inner_text()
            shot("scope-result")
            el(".wb-task-actions button").filter(has_text="更改保存期限").click()
            el(".wb-task-actions button").filter(has_text="长期保留并收藏").click()
            el(".wb-task-actions").filter(has_text="已存本机").wait_for()
            history.click()
            el("#wb-log").click()
            case_filter = el("#wb-history-case")
            case_filter.click()
            lookup = el("#wb-history-case-search")
            lookup.press("Escape")
            assert case_filter.evaluate("b=>b===document.activeElement && b.getAttribute('aria-expanded')==='false'")
            case_filter.click()
            lookup.fill("示例01号")
            el("#wb-history-case-menu [data-case-index]").first.wait_for()
            lookup.press("ArrowDown")
            with page.expect_request("**/api/workbuddy/activity/search") as selection:
                lookup.press("Enter")
            assert selection.value.post_data_json["case_id"] == 1
            assert case_name in case_filter.inner_text() and "示例01号" in case_filter.inner_text()
            assert el("#wb-log-back").is_visible() and journal.is_hidden()
            assert el("#wb-history-filters").is_hidden()
            filters.click()
            el('#wb-activity-categories button[value=analysis]').click()
            el('.wb-record-toggle').filter(has_text="材料分析").first.wait_for()
            for width in (320, 390, 1024, 1440):
                page.set_viewport_size({"width":width,"height":860})
                assert el('.workbuddy-activity').evaluate('e=>e.scrollWidth<=e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth')
            shot("history-case")
            page.keyboard.press("Escape")
            assert "案件分析" in el("#wb-applied").inner_text()
            el("#wb-reset-filters").click()
            assert case_name in case_filter.inner_text()
            search = el("#wb-history-search")
            el("#wb-log-back").click()
            el("#wb-journal .wb-saved-row").filter(has_text="材料分析").first.wait_for()
            el("#wb-task-states").get_by_text("已完成").click()
            with page.expect_request("**/api/workbuddy/tasks/search") as live:
                search.fill("示例合同 仅显示原文")
                search.press("Enter")
            assert live.value.post_data_json == {"query":"示例合同 仅显示原文"}
            # The two entry points share one case filter, query and row per task.
            for navigate in (quick, history):
                navigate.click()
                entries.filter(has_text="材料分析").wait_for()
                assert entry_ids() == [key]
                assert case_name in case_filter.inner_text()
                assert search.input_value() == "示例合同 仅显示原文"
            for tab in ("任务对话", "本机保存"):
                if tab=="本机保存":
                    saved_only()
                    el("#wb-stars").click()
                    assert search.input_value()=="示例合同 仅显示原文"
                row=el("#wb-journal .wb-saved-row").filter(has_text="材料分析").first
                row.wait_for()
                assert case_name in case_filter.inner_text()
                filters.click()
                el("#wb-task-types").get_by_text("诉讼可视化",exact=True).click()
                el("#workbuddy-activity-message").filter(has_text="没有匹配记录").wait_for()
                el("#wb-task-types").get_by_text("材料分析",exact=True).click()
                row.wait_for()
                el("#wb-history-from").fill("2026-02-31")
                el("#workbuddy-activity-message").filter(has_text="有效日期").wait_for()
                el("#wb-history-from").fill("")
                row.wait_for()
                filters.click()
                assert "材料分析" in el("#wb-applied").inner_text()
                page.set_viewport_size({"width":390,"height":860})
                assert row.evaluate("r=>r.querySelector('.wb-record-toggle').clientWidth>=r.clientWidth-1 && document.documentElement.scrollWidth<=innerWidth")
                shot("filtered-"+tab)
                page.set_viewport_size({"width":1440,"height":860})
            entries.filter(has_text="材料分析").click()
            el("#wb-journal .wb-result-tools").get_by_text("在案件中台查看").wait_for()
            assert not el("#wb-journal .wb-result").count()
            shot("saved")
            with page.expect_request("**/api/workbuddy/activity/search") as back:
                el("#wb-log").click()
            assert back.value.post_data_json["case_id"] == 1
            assert back.value.post_data_json["query"] == "示例合同 仅显示原文"
            el("#wb-history-clear").click()
            with page.expect_request("**/api/workbuddy/activity?*"):
                el("#wb-history-case-clear").click()
            assert "全部案件" in case_filter.inner_text()
            el("#wb-log-back").click()
            el("#wb-reset-filters").click()
            if el("#wb-stars").get_attribute("aria-pressed")=="true":
                el("#wb-stars").click()
            # A system message must not leave the user in a filtered operation log.
            el("#wb-log").click()
            search.fill("不存在的记录")
            page.locator("iframe.workbuddy-frame").evaluate("""frame=>{
                frame.dataset.recentTasks='workbuddy';
                frame.contentWindow.dispatchEvent(new Event('apex:workbuddy-recent'));
            }""")
            entries.first.wait_for()
            assert not search.input_value() and el("#wb-log-back").is_hidden()
            assert el('#wb-task-states [value=all]').get_attribute("aria-pressed")=="true"
            assert history.get_attribute("aria-current")=="page"
            quick.click()
            launches = launcher.call_count
            request.fill("速览时保留这条要求")
            el('[data-preview="today"]').click()
            el("#wb-preview").filter(has_text="本机查看").wait_for()
            assert el("#wb-preview").bounding_box()["y"] < el("#wb-compose").bounding_box()["y"]
            el("#wb-preview").filter(has_text="暂无已登记").wait_for()
            el('[data-preview="today"]').click()
            assert el("#wb-preview").is_hidden() and request.input_value()=="速览时保留这条要求"
            request.fill("")
            assert launcher.call_count == launches
            with fixture.app.get_db() as conn:
                conn.execute("UPDATE case_manager_todos SET remind_at=date('now','localtime') WHERE id=2")
            el('[data-preview="recent"]').click()
            el("#wb-preview").filter(has_text="测试文章").wait_for()
            el('[data-preview="recent"]').click()
            assert el("#wb-preview").is_hidden()
            el('[data-preview="recent"]').click()
            el("#wb-preview").filter(has_text="测试文章").wait_for()
            el('#wb-preview button[aria-pressed=true]').first.click()
            assert el('#wb-preview button').filter(has_text="总结所选").is_disabled()
            el('#wb-preview button[aria-pressed=false]').first.click()
            el('#wb-preview button').filter(has_text="总结所选").click()
            el('.wb-chip-article').filter(has_text="测试文章").wait_for()
            select_folder()
            assert el('.wb-chip-article').filter(has_text="测试文章").is_visible()
            el("#wb-filing-back").click()
            request.fill("")
            assert launcher.call_count == launches
            el('[data-preview="today"]').click()
            el("#wb-preview button").filter(has_text="检查今天").click()
            assert launcher.call_count == launches
            select_folder(keep=True)
            el("#wb-send").click()
            today = el(".wb-task-row").filter(has_text="今日安排")
            today.click()
            key = today.get_attribute("data-id")
            check_reference(key, mcp("stella_read_task", task_id=key))
            el("#wb-detail button").filter(has_text="取消任务").click()
            el("#wb-detail").get_by_text("保留任务",exact=True).click()
            el("#wb-detail").get_by_text("取消任务",exact=True).click()
            el("#wb-detail button").filter(has_text="确认取消").click()
            el("#wb-detail").filter(has_text="已取消").wait_for()
            el("#wb-detail button").filter(has_text="收起").first.click()
            page.set_viewport_size({"width": 1440, "height": 1030})
            el("body").evaluate("()=>window.scrollTo(0,0)")
            page.mouse.move(4,4)
            shot("home")
            for width in (320, 390, 820, 960, 1131, 1440):
                page.set_viewport_size({"width":width, "height":920})
                assert el('.workbuddy-activity').evaluate("e=>e.scrollWidth <= e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth"), width
                if width in (320,390,960):
                    journal.evaluate("e=>e.scrollIntoView({block:'end'})")
                    shot("home-" + str(width))
            page.set_viewport_size({"width": 1440, "height": 860})
            el("#wb-relate").click()
            options.first.click()
            el("body").evaluate("()=>window.scrollTo(0,0)")
            assert case_chip.locator(":scope > span[title]").get_attribute("title") == case_name
            before = request.bounding_box()
            el("#wb-presets").click()
            assert request.bounding_box() == before
            shot("library")
            page.keyboard.press("ArrowDown")
            page.keyboard.press("Escape")
            assert el("#wb-presets").evaluate("e=>document.activeElement === e")
            el("#wb-presets").click()
            el(".wb-study-item").filter(has_text="法答网观点").click()
            assert el("#wb-library").is_hidden() and el("#wb-options").is_hidden()
            assert request.evaluate("e=>document.activeElement === e")
            assert "更换案件" in case_chip.locator("#wb-relate").inner_text()
            assert "整个案件文件夹" in scope_trigger.inner_text()
            assert "本案索引" not in el("#wb-summary").inner_text()
            scope_trigger.click()
            remove_scope.click()
            assert el("#wb-summary").inner_text() == "法答网"
            assert "选取本案材料" in scope_trigger.inner_text() and "添加本地材料" in el("#wb-attach").inner_text()
            el("#wb-study-toggle").click()
            case_index = el('#wb-options [aria-label="Stella 本地"]').get_by_role("button", name="本案索引", exact=True)
            assert case_index.get_attribute("aria-pressed") == "false"
            case_index.click()
            assert el("#wb-summary").inner_text() == "法答网 · 本案索引"
            el("#wb-study-toggle").click()
            shot("overview")
            el("#wb-presets").click()
            el(".wb-study-item[aria-current]").filter(has_text="法答网观点").wait_for()
            shot("selected")
            el("body").evaluate("el=>[el,el.parentElement].forEach(x=>x.classList.add('dark-mode'))")
            shot("selected-dark")
            el("body").evaluate("el=>[el,el.parentElement].forEach(x=>x.classList.remove('dark-mode'))")
            for width in (320, 390, 960, 1440):
                page.set_viewport_size({"width": width, "height": 860})
                assert el("#wb-library").evaluate("e=>e.scrollWidth <= e.clientWidth+1"), width
                assert el("#wb-compose").evaluate("e=>e.scrollWidth <= e.clientWidth+1"), width
                if width in (320, 390):
                    shot("selected-" + str(width))
            el("#wb-relate").click()
            assert el("#wb-library").is_hidden()
            request.click(position={"x":10,"y":10})
            assert el("#wb-case-select").is_hidden()
            el("#wb-presets").click()
            el("#wb-library button").filter(has_text="类案检索").click()
            el(".wb-study-item").filter(has_text="检索支持类案").click()
            el("#wb-study-toggle").click()
            assert el('#wb-options [aria-label="Stella 本地"] [aria-pressed=true]').inner_text() == "本案索引"
            database.click()
            el("#wb-options button").filter(has_text="被告").click()
            el("#wb-options button").filter(has_text="限定近三年").click()
            assert "支持被告" in el("#wb-request").input_value()
            for width in (320, 390, 768, 960, 1440):
                page.set_viewport_size({"width": width, "height": 860})
                assert el("body").evaluate("()=>document.documentElement.scrollWidth <= innerWidth+1"), width
                assert el("#wb-compose").evaluate("e=>e.scrollWidth <= e.clientWidth+1"), width
                if width in (390, 960):
                    shot("study-" + str(width))
            shot("study")
            request.fill(request.input_value() + "\n" + "请逐项核对检索范围。\n" * 30)
            el("#wb-send").click()
            el("#wb-prepare-status").filter(has_text="请在 WorkBuddy").wait_for()
            key = launcher.call_args.args[1]
            # A reload between prefilling and actually sending must reattach to
            # this handoff, without storing the task ID or content in the browser.
            assert key not in page.evaluate("JSON.stringify(sessionStorage)")
            page.reload()
            journal.locator('.wb-task-row[data-state=pending]').filter(has_text="法律研究").wait_for()
            study = mcp("stella_read_task",task_id=key)["study"]
            assert study["side"] == "被告" and study["filters"] == ["限定近三年"]
            assert set(study["sources"]) == {"files", "publicweb", "database"}
            assert "案例库 MCP" in study["rules"] and "source=files" in study["rules"]
            mcp("stella_read_task",task_id=key,source="files",query="示例检索")
            progress = el("#wb-detail .wb-process")
            progress.filter(has_text="检索 · ").wait_for()
            assert el('.wb-task-row[aria-expanded=true]').get_attribute("data-id")==key
            record=page.evaluate("sessionStorage.getItem('stella.tasks.workbuddy.detail')")
            assert record==fixture.post("details",id=key)["record_id"] and len(record)==32 and int(record,16)>=0
            assert key not in page.evaluate("JSON.stringify(sessionStorage)")
            progress.locator("button").click()
            progress.locator("ol").filter(has_text="领取 · 法律研究").wait_for()
            el("#wb-recent").evaluate("e=>e.scrollIntoView({block:'start'})")
            shot("claimed")
            page.reload()
            progress.filter(has_text="处理中").wait_for()
            # Restoring a detail inside the workspace must not focus the whole panel.
            detail=el("#wb-detail")
            focus_state=detail.evaluate("""e=>({
                active:e===document.activeElement, visible:e.matches(':focus-visible'),
                outline:getComputedStyle(e).outline, offset:getComputedStyle(e).outlineOffset
            })""")
            assert not focus_state["active"] and not focus_state["visible"],focus_state
            shot("restored-detail")
            # Explicit keyboard navigation still lands inside the opened task.
            row = el('.wb-task-row[data-id="' + key + '"]')
            detail.get_by_text("收起", exact=True).click()
            detail.wait_for(state="hidden")
            row.press("Enter")
            progress.filter(has_text="处理中").wait_for()
            assert detail.evaluate("e=>e===document.activeElement && e.matches(':focus-visible') && getComputedStyle(e).outlineStyle!=='none'")
            progress.locator("button").click()
            el("#wb-detail .wb-fullscreen").click()
            assert el("#wb-detail.wb-focus").is_visible()
            shot("claimed-full")
            page.keyboard.press("Escape")
            assert not el("#wb-detail.wb-focus").count()
            lines = el("#wb-detail .cx-lines")
            assert lines.evaluate("e=>{e.scrollTop=48; return e.scrollHeight-e.clientHeight-e.scrollTop>40}")
            report = ("# 匿名检索结果\n\n## 一、摘要\n\n1. **结论**与 `来源`\n2. 详见 https://example.invalid/c_1_2.html。\n\n"
                      "| 案号 | 法院 | 裁判时间 | 依据 | 链接 |\n|---|---|---|---|---|\n"
                      "| 测试 | 示例 | 2026 | 甲\\|乙 | [核对](https://example.invalid) |\n\n"
                      "<img src=x onerror=alert(1)> [测试](javascript:alert(1))")
            mcp("stella_submit_task", task_id=key, result=report)
            result = el("#wb-detail .wb-result")
            assert result.locator("h1").inner_text() == "匿名检索结果"
            assert lines.evaluate("e=>e.scrollTop") == 48
            progress.locator("ol").filter(has_text="交回 · 法律研究").wait_for()
            progress.locator("button").click()
            assert el("#wb-detail .wb-history-reply textarea").is_visible()
            assert result.locator("h2").inner_text() == "一、摘要"
            assert result.locator("ol strong").inner_text() == "结论"
            assert result.locator("code").inner_text() == "来源"
            assert result.locator("td").count() == 5 and result.locator("a").count() == 2
            assert result.locator("td").nth(3).inner_text() == "甲|乙"
            assert result.locator("a").first.get_attribute("href").endswith("c_1_2.html")
            assert not result.locator("img,script,a[href^='javascript:']").count()
            for width in (390, 1440):
                page.set_viewport_size({"width": width, "height": 860})
                assert result.evaluate("e=>document.documentElement.scrollWidth<=innerWidth+1 && e.scrollWidth<=e.clientWidth+1")
                result.evaluate("e=>e.closest('.wb-report').scrollIntoView({block:'start'})")
                shot("result-" + str(width))
            tools = el("#wb-detail .wb-result-tools")
            tools.get_by_text("复制回答").click()
            assert el("body").evaluate("()=>window.copied") == report
            tools.get_by_text("导出与更多").click()
            with page.expect_download() as download:
                tools.get_by_text("导出 MD").click()
            assert download.value.suggested_filename == "匿名检索结果.md"
            assert download.value.path().read_text(encoding="utf-8-sig") == report
            tools.get_by_text("导出 Word").click()
            modal = el("#ask-word-export-modal")
            modal.get_by_text("民事答辩状版式").first.wait_for()
            assert modal.locator("[data-layout]").count() == 5
            page.keyboard.press("Escape")
            modal.wait_for(state="hidden")
            tools.get_by_text("导出 Word").click()
            modal.locator('[data-layout="law_firm_report"]').click()
            shot("word-options")
            with page.expect_download() as download:
                modal.get_by_text("生成 Word",exact=True).click()
            from docx import Document
            doc = Document(download.value.path())
            assert doc.paragraphs[0].runs[0].font.size.pt == 23
            assert doc.tables[0].cell(1,0).text == "测试"
            # Reopen the same report inside a shell with the download center available.
            el("#wb-detail").get_by_text("收起",exact=True).click()
            page.evaluate("""() => {
              window.ApexDownloads = {
                fetch:(path,options,metadata)=>{window.meta=metadata;return fetch(path,options)},
                saveBlobToCase:async(blob,id)=>{window.saved={id,size:blob.size};return {destination:'模拟目录'}}
              };
            }""")
            el(".wb-task-row").filter(has_text="法律研究").first.click()
            tools.get_by_text("导出与更多").click()
            tools.get_by_text("导出 Word").click()
            assert modal.locator('input[value=other]').is_checked()
            modal.locator('input[value=case]').check()
            modal.get_by_text("生成 Word",exact=True).click()
            page.wait_for_function("window.saved?.size > 0")
            assert page.evaluate("saved.id === 1 && meta.case_id === 1 && meta.purpose === 'case'")
            page.evaluate("delete window.ApexDownloads")
            for execution in (True, False):
                el('[data-wb-start="filing"]').click()
                assert not models.is_visible() and not el("#wb-send").is_visible()
                if execution:
                    select_folder(keep=True)
                    assert el("#wb-send").is_hidden() or el("#wb-send").is_disabled()
                if not execution:
                    el("#wb-options button").filter(has_text="从案件选择").click()
                    el("#wb-case-options [data-case-index]").first.click()
                    el(".wb-file-list label").first.wait_for()
                    assert el("#wb-send").is_hidden()
                    shot("filing-directories")
                    el(".wb-file-list label").filter(has_text="申请材料").locator("input").first.check()
                    el("#wb-options button").filter(has_text="查看所选目录").click()
                    el("#wb-options strong").filter(has_text="份材料").wait_for()
                else:
                    el("#wb-options button").filter(has_text="选择本地文件夹").click()
                el(".wb-file-list input").last.wait_for()
                assert el('#wb-options [aria-pressed=true]').inner_text() == "自动识别"
                el("#wb-filing-more").click()
                if execution:
                    assert "跟随 WorkBuddy" in models.inner_text()
                    pick_model("Test Model Large")
                assert "Test Model Large" in models.inner_text()
                if execution:
                    el(".wb-file-list input").last.uncheck()
                    el("#wb-send").click()
                    el("#wb-prepare-status").filter(has_text="未能从所选材料确定立案类型").wait_for()
                    el("#wb-options button").filter(has_text="申请执行").click()
                    assert el(".wb-file-list input:checked").count() == 2
                shot("filing")
                el("#wb-send").click()
                el("#wb-prepare-status").filter(has_text="请在 WorkBuddy").wait_for()
                label = "申请执行" if execution else "一审民商事诉讼"
                assert label in el("#wb-prepare-status").inner_text()
                key = launcher.call_args.args[1]
                assert launcher.call_args.kwargs["model"] == "test-large"
                info = mcp("stella_read_task",task_id=key)
                if execution:
                    check_reference(key, info)
                assert info["filing"]["type"] == label
                assert info["workspace_files"][0]["file_id"] == 1
                assert not info["next_page"]
                assert all(Path(f["workspace_file"]).is_file() for f in info["workspace_files"])
                assert len(info["filing"]["files"]) == (2 if execution else 3)
                step = info
                while step.get("next_page"):
                    step = mcp("stella_read_task",task_id=key,page=step["next_page"])
                party = dict(identity_type="legal_entity",nationality="中国",address="示例地址")
                facts = {"case_name":"示例租赁合同纠纷申请执行案" if execution else "示例建设工程价款执行异议之诉", "court_name":"示例法院",
                         "request" if execution else "lawsuit_request":"测试请求",
                         "applicants" if execution else "plaintiffs":[dict(party,name="甲公司",document_number="TEST-A")],
                         "respondents" if execution else "defendants":[dict(party,name="乙公司",document_number="TEST-B")]}
                if execution:
                    facts.update(representation_mode="lawyer_agent", basis_type="民商", basis_number="（2025）示01民初1号",
                                 target_types="金钱给付", monetary_amount="120",
                                 agents=[dict(name="示例律师",document_number="ID",practice_number="LAW", law_firm="示例律所",
                                              mobile="13800000001",address="示例代理人地址")])
                    categories = ["execution_application","enforcement_basis"]
                else:
                    facts.update(representation_mode="self",cause="申请执行人执行异议之诉",facts_reason="模拟事实",
                                 service_contact={"mobile":"13800000001", "address":"示例地址"})
                    categories = ["evidence","identity","complaint"]
                draft = {"facts":facts, "materials":[dict(file_id=i,category=kind,selected=True) for i,kind in enumerate(categories,1)]}
                mcp("stella_submit_task",task_id=key,filing_draft=draft)
                el("#workbuddy-refresh").click()
                filing_row=journal.locator('.wb-saved-row:has(> [data-id="'+key+'"])')
                filing_row.get_by_text("核对立案材料",exact=True).wait_for()
                filing_row.locator('.wb-task-row').click()
                el("#wb-detail").get_by_text("打开自动化立案核对",exact=True).wait_for()
                filing_row.get_by_text("核对立案材料",exact=True).click()
                review = page.frame_locator("#filing")
                assert review.locator("#execRequest" if execution else "#request").input_value() == "测试请求"
                if execution:
                    assert review.locator("#execReason").input_value() == "未履行原文。"
                else:
                    assert info["case"]["case_id"] == 1
                    assert review.locator("#cause").input_value() == "申请执行人执行异议之诉"
                assert review.locator('[data-material="0"]').first.is_checked()
                assert review.locator("#executionStartBtn" if execution else "#confirmBtn").inner_text() == "写入官网草稿"
                assert review.locator("#executionAutoBtn").is_hidden()
                shot("execution" if execution else "civil")
                assert not writes and not intercepted, writes
                endpoint = "execution-run" if execution else "api-execute"
                review.locator("#executionStartBtn" if execution else "#confirmBtn").click()
                review.locator("#opponentPhoneDialog").wait_for()
                assert "乙公司" in review.locator("#opponentPhoneList").inner_text()
                assert not writes and not intercepted and review.locator("#opponentPhoneApprove").is_disabled()
                assert review.locator("#opponentPhoneDialog").evaluate("el=>el.scrollWidth <= el.clientWidth+1")
                review.locator("#opponentPhoneConsent").check()
                with page.expect_request(lambda req: req.method == "POST" and ("/"+endpoint) in req.url) as run:
                    review.locator("#opponentPhoneApprove").click()
                if execution:
                    assert run.value.post_data_json["opponent_phones_confirmed"] is True
                else:
                    assert "opponent_phones_confirmed=true" in run.value.url
                page.wait_for_timeout(100)
                assert intercepted == [endpoint], intercepted
                assert len(writes) == 2 and writes[0].endswith("/execution-save" if execution else "/confirm"), writes
                writes.clear()
                intercepted.clear()
                page.locator("#filing").evaluate("frame=>frame.remove()")
            # A local receipt from the same connector log, with no browser/network article ingestion.
            article = "工程价款优先受偿权 · 行使期限与起算点的认定"
            Activity(fixture.app.runtime).write("fixture", "stella_create_article", {"request_id":"example"},
                lambda *_: dict(id=8, title=article, open_in_stella="/?open_article=8",
                                saved_fields={"网页原格式":1, "智能目录":12, "关联知识":5, "原文依据":8}))
            history.click()
            el("#wb-log").click()
            el('#wb-activity-categories button[value="article"]').wait_for(state="attached")
            assert el("#wb-history-filters").is_hidden()
            records = el('#workbuddy-activity-list')
            records.locator(":scope > li").first.wait_for()
            shot("history-activity")
            el('.wb-record-toggle').filter(has_text=article).click()
            assert "关联知识 5 条" in el('.wb-record-details:visible').inner_text()
            el("body").evaluate("()=>window.scrollTo(0,0)")
            shot("activity")
            search = el("#wb-history-search")
            search.fill("优先受偿权")
            records.locator(":scope > li").nth(1).wait_for(state="detached")
            assert article in records.inner_text()
            search.fill("不存在的案号")
            el('#workbuddy-activity-message').filter(has_text="未找到").wait_for()
            search.fill("(2099) 示例01号")
            search.press("Enter")
            el(".wb-record-toggle").filter(has_text="示例合同争议").first.wait_for()
            assert article not in records.inner_text()
            search.press("Escape")
            el(".wb-record-toggle").filter(has_text=article).wait_for()
            assert search.input_value() == ""
            search.fill("匿名货款")
            filters.click()
            el('#wb-activity-categories button[value="create_case"]').click()
            el('[data-workbuddy-filter=kind] button[value=write]').click()
            el('.wb-record-toggle').filter(has_text=DRAFT['title']).click()
            assert "委托人" in el('.wb-record-details:visible').inner_text()
            assert "1234567" not in records.inner_text()
            assert el('.wb-record-toggle').count() == 1
            trace = el('.wb-record-details:visible .wb-record-steps li')
            assert trace.locator("strong").all_text_contents() == [
                "预填 · 从材料建案", "领取 · 从材料建案", "调阅 · 从材料建案", "交回建案草稿", "新建案件"]
            shot("task-history")
            with Activity(fixture.app.runtime).db() as db:
                legacy_case_history(db)
            el("#wb-history-clear").click()
            assert search.input_value() == ""
            el('[data-workbuddy-filter=kind] button[value=all]').click()
            inferred = el('.wb-record-toggle').filter(has_text="推测关联")
            inferred.click()
            assert "示例合同争议" in inferred.inner_text() and "3 个步骤" in inferred.inner_text()
            assert trace.locator("strong").all_text_contents() == ["预填 · 从材料建案", "领取 · 从材料建案", "新建案件"]
            el('.wb-record-toggle').filter(has_text="4 次独立预填").click()
            assert el('.wb-prefill-times time').all_text_contents() == ["03:02:55","10:48:25","10:48:30","11:21:09"]
            page.set_viewport_size({"width": 1440, "height": 1000})
            el("body").evaluate("()=>window.scrollTo(0,0)")
            shot("legacy")
            page.set_viewport_size({"width": 390, "height": 860})
            assert records.evaluate("e=>e.scrollWidth <= e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth")
            page.set_viewport_size({"width": 1440, "height": 860})
            el('[data-workbuddy-filter=kind] button[value=write]').click()
            el('#wb-activity-categories button[value="filing"]').click()
            el('.wb-record-toggle').filter(has_text="已回填").first.wait_for()
            assert el('.wb-record-toggle').count() == 2
            el('.wb-record-toggle').first.press("Enter")
            assert "示例法院" in el('.wb-record-details:visible').inner_text()
            assert trace.count() == 3
            assert "13800000001" not in records.inner_text()
            el('.wb-record-toggle').first.evaluate("e=>e.blur()")
            for width in (320, 390, 760, 1024, 1440):
                page.set_viewport_size({"width":width,"height":900})
                page.emulate_media(color_scheme="dark" if width in (390, 1024) else "light")
                assert records.evaluate("e=>e.scrollWidth <= e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth"), width
                if width in (390,1024,1440):
                    shot("activity-filing-" + str(width))
            el('#workbuddy-activity-list .workbuddy-record-link').first.click()
            page.locator("#filing").wait_for()
            assert page.locator("#filing").get_attribute("src") == el('#workbuddy-activity-list .workbuddy-record-link').first.get_attribute("href").removeprefix(origin)
            assert not writes, writes
            fixture.no_ai.assert_not_called()
            assert not errors, errors
            from tests.test_workbuddy_tasks import scanned_bundle
            path = fixture.app.runtime / "合并扫描.pdf"
            scanned_bundle(path)
            page.goto(origin + "/")
            el("#wb-categories [data-group=案件]").click()
            el("[data-wb-start=pdf_split]").click()
            assert el("#wb-send").is_hidden()
            select_folder(keep=True)
            assert el("#wb-send").is_hidden() or el("#wb-send").is_disabled()
            with patch("backend.task_pdf_split.platform_files.run") as picker:
                picker.return_value.returncode = 0
                picker.return_value.stdout = str(path)
                el("#wb-guide button").filter(has_text="选择 PDF").click()
                el("#wb-guide h3").filter(has_text="3 页").wait_for()
            shot("pdf-selected")
            el("#wb-filing-more").click()
            el("#wb-keep").click()
            el("#wb-draft-panel button").filter(has_text="本机 7 天").click()
            el("#wb-send").click()
            el("#wb-prepare-status").filter(has_text="请在 WorkBuddy").wait_for()
            key = launcher.call_args.args[1]
            handed = mcp("stella_read_task",task_id=key)
            check_reference(key, handed)
            assert handed["next_page"] is None and Path(handed["workspace_file"]).read_bytes()==path.read_bytes()
            assert mcp("stella_submit_task",task_id=key,result=json.dumps([
                dict(start=1,end=2,title="买卖合同"),dict(start=3,end=3,title="收款凭证")]))["state"]=="done"
            el("#workbuddy-refresh").click()
            with patch("backend.task_pdf_split.platform_files.run") as opener:
                opener.return_value.returncode = 0
                recent = journal.locator(".wb-saved-row").filter(has_text=path.name)
                recent.get_by_text("打开拆分目录").click()
                el("#wb-detail").filter(has_text="01 买卖合同.pdf").wait_for()
                assert recent.count() == 1 and recent.locator(".wb-task-row").get_attribute("data-id") == key
                shot("pdf-result")
                history.click()
                for tab in ("任务对话","本机保存"):
                    if tab=="任务对话":
                        el("#wb-task-states").get_by_text("已完成").click()
                    else:
                        saved_only()
                    row = el("#wb-journal .wb-saved-row").filter(has_text=path.name)
                    row.get_by_text("打开拆分目录").click()
                    row.get_by_text("原件目录").click()
                    if tab=="本机保存":
                        row.locator(".wb-record-toggle").click()
                        report = el("#wb-journal .wb-history-turns .cx-files")
                        report.locator("li").nth(1).wait_for()
                        assert report.locator("li > span:first-child").all_inner_texts() == ["第 1–2 页","第 3 页"]
                        assert report.locator("li > span:last-child").all_inner_texts() == ["01 买卖合同.pdf","02 收款凭证.pdf"]
                        el("#wb-journal .wb-result-tools").get_by_text("复制回答").click()
                        assert "- 第 1–2 页 · 01 买卖合同.pdf" in el("body").evaluate("()=>window.copied")
                    page.set_viewport_size({"width":390,"height":860})
                    assert row.evaluate("e=>e.scrollWidth<=e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth")
                    shot("pdf-"+tab)
                    page.set_viewport_size({"width":1440,"height":900})
                folder = str((path.parent/"合并扫描（拆分）").resolve())
                assert [call.args[0][-1] for call in opener.call_args_list]==[folder,folder,str(path.parent.resolve()),folder,str(path.parent.resolve())]
                follow = fixture.post("continue", source_id=key, text="核对第一页")["id"]
                fixture.read(follow)
                fixture.submit(follow, result="第一页是买卖合同")
                saved_only()
                linked = journal.locator(f'.wb-task-row[data-id="{follow}"]').locator("..")
                with page.expect_response("**/api/workbuddy/tasks/pdf-open") as opened:
                    linked.get_by_text("打开拆分目录").click()
                assert opened.value.ok and opened.value.request.post_data_json["id"] == key
                assert opener.call_args.args[0][-1] == folder
                assert recent.count() == 1
            for i in range(9):
                key = fixture.prepare("custom",text="示例任务 "+str(i))
                fixture.read(key)
                fixture.submit(key,result="匿名回答 "+str(i))
            key = fixture.prepare("research", text="在知识库里检索工程款优先受偿权，整理一份阅读清单。")
            fixture.read(key)
            mcp("stella_search_knowledge", task_id=key, query="示例检索")
            mcp("stella_read_records", task_id=key, type="article_text", record_id=8)
            fixture.submit(key, result="找到 **1 篇** 相关文章，已核对全文。\n\n建议先读《工程款优先受偿权实务笔记》，重点关注文中关于付款时间、工程结算和催款记录的讨论。")
            fixture.post("save", id=key, keep="7")
            page.reload()
            entries.first.wait_for()
            assert entry_ids() == [key]
            assert el("#wb-history-search").is_hidden() and el("#wb-history-case").is_hidden()
            assert el("#wb-task-states").is_hidden() and el("#workbuddy-next").is_hidden()
            assert el("#workbuddy-activity-title").inner_text()=="最近对话"
            shot("latest-conversation")
            el("#wb-all-conversations").click()
            entries.nth(9).wait_for()
            home_ids = entry_ids()
            assert home_ids[0] == key and len(set(home_ids)) == len(home_ids) <= 20
            assert history.get_attribute("aria-current")=="page"
            assert el("#wb-recent .wb-task-row").count() == 0
            check_task_navigation(page, el)
            assert el(".wb-task-row").first.get_attribute("data-id")==key
            el(".wb-task-row").first.click()
            el("#wb-detail .wb-result").filter(has_text="实务笔记").wait_for()
            assert journal.evaluate("e=>Math.abs(e.getBoundingClientRect().bottom-document.getElementById('wb-detail').getBoundingClientRect().top)<2")
            progress.locator("button").click()
            assert progress.locator("li").count()==4
            for width in (320,390,1440):
                page.set_viewport_size({"width":width,"height":900})
                assert el("#wb-detail").evaluate("e=>e.scrollWidth<=e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth+1")
                assert el(".wb-history-reply").evaluate("e=>e.offsetWidth > e.closest('#wb-detail').clientWidth-50")
            el(".wb-latest-only").evaluate("e=>e.scrollIntoView({block:'start'})")
            shot("conversation")
            el("#wb-detail .wb-fullscreen").click()
            page.emulate_media(color_scheme="dark")
            shot("conversation-dark")
            page.keyboard.press("Escape")
            request.fill("请精简")
            history.click()
            entries.nth(9).wait_for()
            assert entry_ids() == home_ids
            live_row=el(f'#wb-journal .wb-record-toggle[data-id="{key}"]')
            live_row.locator(".wb-row-action").filter(has_text="继续对话").click()
            # The previous detail becomes visible before the selected conversation finishes loading.
            el("#wb-detail .wb-history-reply textarea:focus").wait_for()
            el("#wb-detail .wb-fullscreen").click()
            el("#wb-detail .wb-history-back").click()
            assert not el("#wb-detail.wb-focus").count()
            saved_only()
            el("#wb-history-search").fill("关注文中关于付款时间")
            el("#wb-history-search").press("Enter")
            with page.expect_response("**/api/workbuddy/tasks/saved") as opened:
                el("#wb-journal .wb-record-toggle").click()
            assert opened.value.request.post_data_json["process"] is True
            steps = opened.value.json()["steps"]
            turns = el("#wb-journal .wb-history-turns")
            turns.filter(has_text="实务笔记").wait_for()
            assert "WorkBuddy" in turns.locator(".wb-assistant").inner_text()
            assert "整理一份阅读清单" in turns.locator(".cx-user").inner_text()
            toggle = turns.locator(".wb-process .cx-tool-summary")
            process = turns.locator(".wb-process ol")
            assert toggle.get_attribute("aria-expanded") == "false" and process.is_hidden()
            toggle.click()
            process.locator("li").filter(has_text="交回 · ").locator("time").wait_for()
            assert toggle.get_attribute("aria-expanded") == "true"
            assert len(steps) == 4 and process.locator("time").all_inner_texts() == [s["at"][11:19] for s in steps]
            labels = process.inner_text()
            assert all(s["label"] in labels for s in steps)
            shot("saved-process")
            toggle.click()
            assert toggle.get_attribute("aria-expanded") == "false" and process.is_hidden()
            el("#wb-journal").get_by_text("更多操作",exact=True).click()
            el("#wb-journal").get_by_text("复制对话到新任务",exact=True).click()
            el("#wb-draft-choice").get_by_text("保留当前草稿").wait_for()
            assert request.input_value()=="请精简"
            sends=launcher.call_count
            el("#wb-draft-choice").get_by_text("替换草稿",exact=True).click()
            el(".wb-chip").filter(has_text="上次对话.md").wait_for()
            assert not request.input_value() and launcher.call_count==sends
            el('.wb-nav a[href="#workbuddy-activity-title"]').click()
            el("#wb-journal .wb-record-toggle").first.click()
            follow=el("#wb-journal .wb-history-reply textarea")
            follow.fill("请归纳付款条件")
            with page.expect_response("**/api/workbuddy/tasks/continue") as sent:
                follow.press("Enter")
            assert sent.value.ok, sent.value.text()
            resumed=sent.value.json()["id"]
            el("#wb-detail").filter(has_text="请归纳付款条件").wait_for()
            assert launcher.call_count==sends+1 and launcher.call_args.args[1]==resumed
            assignment=fixture.read(resumed)
            assert "付款条件" in assignment["user_request"] and "实务笔记" in assignment["user_request"]
            assert not assignment["attachments"] and "case" not in assignment
            fixture.submit(resumed,result="继续后的模拟答复")
            el("#workbuddy-refresh").click()
            el("#wb-detail").filter(has_text="继续后的模拟答复").wait_for()
            journal.locator(f'.wb-task-row[data-id="{resumed}"]').wait_for()
            assert entry_ids()==[resumed]
            assert el("#wb-detail .cx-lines").inner_text().count("继续后的模拟答复")==1
            assert el("#wb-detail .wb-history-reply textarea").is_visible()
            assert not errors, errors
            print(engine, "OK: task center, review focus, category filters, expandable history and filing links")
        except Exception:
            shot("failure")
            print(errors, el("body").inner_text()[:420] if page.locator("iframe").count() else "frame closed")
            raise
        finally:
            browser.close()


def run():
    if os.getenv("STELLA_RUN_BROWSER_TESTS") != "1":
        raise SystemExit("Use STELLA_RUN_BROWSER_TESTS=1 for this isolated integration test")
    test = HandoffTests()
    test.setUp()
    test.filing_source()
    test.deadline_source()
    cache = test.app.config.parent / "cache"
    cache.mkdir(exist_ok=True)
    (cache / "acc-product-config-test.json").write_text(json.dumps({
        "productName":"WorkBuddy","agents":[{"name":"cli","models":["fast-model","test-large"]}],
        "models":[{"id":"fast-model","name":"快速"},{"id":"test-large","name":"Test Model Large"}]}))
    root = test.app.runtime / "申请材料"
    from docx import Document
    doc = Document()
    doc.add_paragraph("民事起诉状\n原告（保全申请人）：甲公司\n被告（案外人）：乙公司\n诉讼请求：测试请求")
    doc.save(root / "附件.docx")
    binding = test.bind_folder()
    fixture = WorkBuddyActionsTests()
    fixture.setUp()
    test.app.action.side_effect = lambda name, data: fixture.action(name.removeprefix("stella_"), **data)
    app = test.client.app
    from backend import case_files, main
    with test.app.get_db() as conn:
        conn.execute("DROP TABLE case_manager_local_file_index")
    case_files.register_case_file_routes(app,test.app.get_db,test.app.runtime,parse_file=test.app.parse_file,call_ai=None)
    app.get("/api/preferences/word-export-layouts")(main.get_word_export_layouts)
    app.post("/api/preferences/word-export-layouts")(main.create_word_export_layout)
    app.put("/api/preferences/word-export-layouts/{layout_id}")(main.update_word_export_layout)
    app.post("/api/preferences/word-export-layouts/recognize")(main.recognize_word_export_layout)
    app.get("/api/case-manager/cases/1/folder-binding")(lambda: binding)
    app.mount("/static", StaticFiles(directory=FRONT))
    app.get("/workbuddy-manager")(lambda: FileResponse(FRONT / "workbuddy-manager.html"))
    app.get("/automation-filing")(lambda: FileResponse(FRONT / "automation-filing.html"))
    app.get("/")(lambda: HTMLResponse("""<!doctype html><meta charset="utf-8">
      <meta name="stella-system-messages" content="https://example.invalid/v1/messages">
      <style>body{margin:0}iframe{display:block;width:100vw;height:100vh;border:0}.tab-bar-actions{position:fixed;bottom:0;right:0}</style>
      <script src="/static/apex-system-messages.js" defer></script><script src="/static/ai-task-center.js" defer></script>
      <script src="/static/workbuddy-settings.js" defer></script>
      <div class="tab-bar-actions"><button id="workbuddy-task-btn"></button></div>
      <script>function openWorkbuddyTaskCenter(){if(document.querySelector('iframe'))return;
      const frame=document.createElement('iframe');frame.className='workbuddy-frame';frame.src='/workbuddy-manager';document.body.append(frame);}
      function openAutomatedFilingTab(caseId,id){const frame=document.createElement('iframe');frame.id='filing';
      frame.src='/automation-filing?job_id='+id;frame.style='position:fixed;inset:0;background:white';document.body.append(frame)}
      openWorkbuddyTaskCenter();</script>"""))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = "http://127.0.0.1:" + str(sock.getsockname()[1])
        test.app.origin = origin
        test.headers["Origin"] = origin
        test.client.base_url = origin
        test.app.enable(**dict.fromkeys(SCOPES, True))
        server = uvicorn.Server(uvicorn.Config(app, proxy_headers=False, lifespan="off", log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.02)
            with patch("backend.workbuddy_connector._open_workbuddy") as launch, patch.object(main,"get_db",test.app.get_db):
                test_ui(os.getenv("WB_ENGINE", "chromium"), test, origin, launch)
        finally:
            server.should_exit = True
            thread.join(4)
            fixture.doCleanups()
            test.doCleanups()


if __name__ == "__main__":
    run()

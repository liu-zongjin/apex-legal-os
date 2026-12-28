"""Opt-in task editor navigation in the full Stella shell, using only anonymous in-memory files."""
import argparse
from base64 import b64decode
from hashlib import sha256
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.article_word_editor_ui import FRAME, ORIGIN, serve
from tests.test_pleadings import sample


def check_paper_tools(page, editor, paper):
    line = paper.get_by_text("请核对原文。", exact=True).first
    line.click()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    expect(editor(".doc-quick-format")).to_be_visible()
    box = line.bounding_box()
    assert not page.evaluate("([x,y])=>window.apexOpenSelectionMenuAtPoint(x/innerWidth,y/innerHeight)",
                             [box["x"] + box["width"]/2, box["y"] + box["height"]/2])
    line.click(button="right")
    menu = editor(".word-context-menu")
    expect(menu).to_be_visible()
    expect(editor(".stella-page-context-menu")).to_have_count(0)
    expect(page.locator(".stella-page-context-menu")).to_have_count(0)
    expect(editor(".doc-quick-format")).to_be_hidden()
    if os.getenv("STELLA_UI_CAPTURE"):
        page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"]) /
                                 ("editor-menu-" + page.context.browser.browser_type.name + ".png")))
    for slot in ("edit.cut", "edit.copy", "edit.paste", "edit.selectAll", "paragraph.dialog",
                 "format.clear", "format.copyFormatting", "format.pasteFormatting", "alignment.center",
                 "insert.pageBreak"):
        expect(menu.locator(f'[data-slot="{slot}"]')).to_be_visible(timeout=2000)
    menu.locator('[data-slot="text.bold"]').click()
    expect(menu).to_be_hidden()
    bold = editor('[data-quick-format="bold"]')
    expect(bold).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Meta+Shift+c")
    expect(editor(".word-format-notice")).to_contain_text("已复制格式")
    target = paper.get_by_text("答辩意见应当结合", exact=False).first
    target.click()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    expect(bold).to_have_attribute("aria-pressed", "false")
    page.keyboard.press("Meta+Shift+v")
    expect(bold).to_have_attribute("aria-pressed", "true")
    expect(editor(".word-format-notice")).to_contain_text("已粘贴格式")
    expect(target).to_contain_text("答辩意见应当结合")
    page.keyboard.press("Control+z")
    expect(bold).to_have_attribute("aria-pressed", "false")
    page.keyboard.press("Control+Shift+v")
    expect(bold).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Control+z")
    expect(bold).to_have_attribute("aria-pressed", "false")
    start = target.bounding_box()
    assert page.evaluate("window.stellaHandleNativeReloadShortcut()")
    page.keyboard.press("Shift+F10")
    expect(menu.locator('[data-slot="alignment.right"]')).to_have_attribute("data-active", re.compile(".*"))
    page.keyboard.press("Escape")
    assert target.bounding_box()["x"] > start["x"] + 10
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+z")
    line.click()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Control+Shift+p")
    size = editor(".stella-size input").first
    expect(size).to_be_focused()
    size.fill("小四")
    size.press("Enter")
    expect(size).to_have_value("小四")
    page.keyboard.press("Control+]")
    expect(size).to_have_value("13")
    page.keyboard.press("Control+[")
    expect(size).to_have_value("小四")
    page.keyboard.press("Meta+Alt+c")
    expect(editor(".word-format-notice")).to_contain_text("格式刷已开启")
    # Drag over the target, as with the one-shot toolbar brush.
    dest = target.bounding_box()
    y = dest["y"] + dest["height"]/2
    page.mouse.move(dest["x"]+2, y)
    page.mouse.down()
    page.mouse.move(dest["x"]+48, y, steps=8)
    page.mouse.up()
    expect(size).to_have_value("小四")
    expect(paper).to_contain_text("答辩意见应当结合")
    for _ in range(4):
        page.keyboard.press("Control+z")
    expect(line).to_be_visible()


def check(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block", reduced_motion="reduce")
    page.set_default_timeout(12000)
    page.add_init_script("if (window === top) localStorage.setItem('stella.welcome.dismissed.v1', '1')")
    errors, reads = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: serve(route, None, None))
    # Exercise the same dynamic import and cross-frame handoff as the task result.
    page.route(ORIGIN + "/workbuddy-manager", lambda r: r.fulfill(content_type="text/html", body="""
      <meta charset=utf-8><button>在 Stella 编辑</button><input type=file>
      <script>document.querySelector('button').onclick = async () => {
        const {openEditor} = await import('/static/document-editor-host.js');
        openEditor({agent:'codex', agentKey:'codex', args:{case_id:1,version_id:'test-version'}, kind:'defence',
          base:'/api/codex/tasks', info:{saved:true,id:'test-version',series:'test',case_id:1,version:1,documents:{defence:{file:'匿名测试文稿.docx'}}},
          onContinue(){ throw Error('应由主窗口唤起'); },
          onSaved(saved){ document.body.dataset.saved = saved.version; }});
      };
      document.querySelector('input').onchange = async event => {
        const {openEditor} = await import('/static/document-editor-host.js');
        openEditor({agent:'codex',file:event.target.files[0]});
      }</script>"""))

    versions = {
        "test-version": dict(id="test-version", version=1, case_id=1, saved=True, series="test", date="2026-01-01",
                             documents={"defence": {"file": "匿名测试文稿.docx"}}),
    }
    copies = {"test-version": sample("请核对原文。")}

    def respond(route):
        reads.append(route.request.post_data_json)
        data = copies[reads[-1]["version_id"]]
        route.fulfill(body=data, headers={"X-Document-Hash": sha256(data).hexdigest()})

    def save(route):
        payload = route.request.post_data_json
        assert payload["editor_sha256"] == sha256(copies[payload["version_id"]]).hexdigest()
        number = len(versions) + 1
        key = f"v{number}"
        copies[key] = b64decode(payload["blob"])
        versions[key] = dict(versions["test-version"], id=key, version=number)
        route.fulfill(json=versions[key])

    page.route(ORIGIN + "/api/codex/tasks/pleading-editor", respond)
    page.route(ORIGIN + "/api/codex/tasks/pleading-revise", save)
    page.route(ORIGIN + "/api/codex/tasks/pleading-load", lambda r: r.fulfill(json=versions[r.request.post_data_json["version_id"]]))
    page.route(ORIGIN + "/api/codex/tasks/pleading-history", lambda r: r.fulfill(json=dict(items=list(versions.values()))))
    page.route(ORIGIN + "/api/document-editor/fonts", lambda r: r.fulfill(json=dict(fonts=[])))
    page.goto(ORIGIN)
    page.wait_for_function("appStartupComplete")
    task = page.locator("#workbuddy-task-btn")
    task.click()
    tasks = page.frame_locator("iframe.workbuddy-frame")
    open_file = tasks.get_by_text("在 Stella 编辑")
    open_file.click()
    frame = page.locator(FRAME)
    editor = page.frame_locator(FRAME).locator
    paper = editor("#mount .docx-page").first
    expect(paper).to_contain_text("请核对原文。", timeout=20000)
    home = page.locator("#tab-bar-home-btn")
    assert frame.bounding_box()["y"] >= home.bounding_box()["y"] + home.bounding_box()["height"] - 1
    assert not home.evaluate("el=>!!el.closest('[inert]')")
    assert "匿名测试文稿" not in page.evaluate("sessionStorage.getItem('legal_kb_tabs')")
    check_paper_tools(page, editor, paper)
    paper.get_by_text("请核对原文。").first.click()
    page.keyboard.insert_text("手改")
    expect(paper).to_contain_text("手改")

    # Visiting home or reopening the same version must retain the live editor.
    home.click()
    expect(frame).to_be_hidden()
    page.set_viewport_size({"width": 960, "height": 720})
    page.evaluate("setThemeMode('dark')")
    expect(editor("html.dark-mode")).to_have_count(1)
    group = page.locator('#tab-bar-tabs [data-workspace-group="tools"]')
    group.locator(".tab-title").click()
    page.get_by_role("button", name="前往匿名测试文稿.docx").click()
    expect(paper).to_be_visible()
    expect(editor(".docx-editor.dark")).to_have_count(1)
    expect(paper).to_have_css("background-color", "rgb(255, 255, 255)")
    expect(paper.locator(".docx-page-content")).to_have_css("filter", "none")
    expect(editor("#close")).to_be_in_viewport()
    expect(editor("#save")).to_be_in_viewport()
    expect(editor("#switch-mode")).to_have_attribute("aria-label", "切换到白天模式")
    editor("#switch-mode").click()
    expect(page.locator("html.dark-mode")).to_have_count(0)
    expect(editor("html.dark-mode")).to_have_count(0)
    expect(editor(".docx-editor.dark")).to_have_count(0)
    expect(editor("#switch-mode")).to_have_attribute("aria-label", "切换到黑夜模式")
    paper.get_by_text("手改", exact=False).first.click()
    page.keyboard.press("Control+Shift+Tab")
    expect(open_file).to_be_visible()
    open_file.click()
    expect(paper).to_be_visible()
    expect(frame).to_have_count(1)
    expect(paper).to_contain_text("手改")
    assert len(reads) == 1
    tab = page.evaluate("tabState.activeTabId")
    task.click()
    group.locator(".tab-title").click()
    page.locator(f'[data-overview-close="{tab}"]').click()
    expect(paper).to_be_visible()
    resume = editor("#shelf button").filter(has_text="继续编辑")
    resume.click()
    for close in ("closeAllToolsTabs()", "confirmCloseAllOpenTabs()"):
        page.evaluate(close)
        expect(paper).to_contain_text("手改")
        expect(page.locator("iframe.workbuddy-frame")).to_have_count(1)
        resume.click()
    # A new instance of the task list must return to the same document,
    # and be the instance notified of the saved copy.
    page.evaluate("closeTab(document.querySelector('iframe.workbuddy-frame').parentElement.id)")
    task.click()
    open_file.click()
    expect(paper).to_be_visible()
    expect(paper).to_contain_text("手改")
    assert len(reads) == 1
    editor("#save").click()
    expect(editor("#current")).to_contain_text("版本 2")
    expect(tasks.locator("body")).to_have_attribute("data-saved", "2")
    editor("#save").click()
    assert len(versions) == 2
    page.evaluate("id=>closeTab(id)", tab)
    expect(frame).to_have_count(0)
    expect(open_file).to_be_visible()
    expect(tasks.locator("body")).to_have_attribute("data-saved", "2")
    open_file.click()
    expect(paper).to_contain_text("请核对原文。")
    paper.get_by_text("请核对原文。").first.click()
    page.keyboard.insert_text("再次编辑")
    expect(paper).to_contain_text("再次编辑")
    # Even after closing the task tab, retain the editor and open the right
    # AI on the exact bytes a user has just edited. No send occurs here.
    page.evaluate("closeTab(document.querySelector('iframe.workbuddy-frame').parentElement.id)")
    editor("#continue").click()
    expect(open_file).to_be_visible()
    expect(frame).to_be_hidden()
    assert len(versions) == 3

    def check_draft(key):
        assert page.locator("iframe.workbuddy-frame").evaluate("el=>el.workBuddyDraft") == {
            "kind": "case_workflow", "workflow": "pleadings", "paths": [],
            "rewrite": {"agentKey": "codex", "case_id": 1, "base": key, "kind": "defence",
                        "base_sha256": sha256(copies[key]).hexdigest(),
                        "version": versions[key]["version"], "name": "匿名测试文稿.docx"}}
        assert page.evaluate("""() => tabState.tabs.find(t =>
          t.id === document.querySelector('iframe[data-stella-editor]').parentElement.id
        ).data.returnTabId === document.querySelector('iframe.workbuddy-frame').parentElement.id""")
        page.evaluate("switchTab(document.querySelector('iframe[data-stella-editor]').parentElement.id)")
        expect(frame).to_be_visible()

    check_draft("v3")
    expect(paper).to_contain_text("再次编辑")
    editor("#ver").click()
    editor("#shelf button").filter(has_text="版本 2").click()
    expect(paper).to_contain_text("手改")
    editor("#continue").click()
    expect(open_file).to_be_visible()
    check_draft("v2")
    assert len(versions) == 3
    editor("#close").click()
    expect(frame).to_have_count(0)
    expect(open_file).to_be_visible()
    tasks.locator("input").set_input_files({
        "name": "本机稿.docx", "buffer": sample("本机稿。"),
        "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    })
    expect(paper).to_contain_text("本机稿。")
    expect(editor("#continue")).to_be_hidden()
    paper.get_by_text("本机稿。").first.click()
    page.keyboard.insert_text("临时修改")
    editor("#save").click()
    expect(editor("#current")).to_contain_text("暂存 1")
    page.evaluate("closeTab(tabState.activeTabId)")
    expect(paper).to_contain_text("临时修改")
    expect(resume).to_be_visible()
    assert len(reads) == 3
    assert not errors, errors
    page.close()


def check_local_result(browser):
    """Keeping a temporary AI result must detach subsequent versions from the expiring task."""
    page = browser.new_page(viewport={"width": 960, "height": 720}, service_workers="block")
    page.set_default_timeout(12000)
    errors, saves = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: serve(route, None, None))
    page.route(ORIGIN + "/workbuddy-manager", lambda r: r.fulfill(content_type="text/html", body="""
      <meta charset=utf-8><button>编辑</button><textarea></textarea>
      <script>let reject = true, handed, owner = 'kimi';
      document.querySelector('button').onclick = async () => {
        const {openEditor} = await import('/static/document-editor-host.js');
        openEditor({agent:owner, agentKey:owner, args:{case_id:9,version_id:'temp',id:'source-task'},
          kind:'defence', base:'/api/kimi/tasks',
          info:{saved:false,id:'temp',version:1,documents:{defence:{file:'匿名临时稿.docx'}}},
          onSaved(saved){ document.body.dataset.saved = saved.version; },
          async onContinue(payload){
            if (reject) { reject = false; throw Error('模拟连接失败'); }
            handed = payload;
            document.querySelector('textarea').focus();
          }});
      }</script>"""))
    original = sample("临时稿核对。")
    page.route(ORIGIN + "/api/kimi/tasks/pleading-editor", lambda route: route.fulfill(
        body=original, headers={"X-Document-Hash": sha256(original).hexdigest()}))

    def save(route):
        saves.append(route.request.post_data_json)
        number = len(saves)
        route.fulfill(json=dict(case_id=0, id=f"local-{number}", version=number, saved=True, local=True,
                                documents={"defence": {"file": "匿名本机文稿.docx"}}))

    page.route(ORIGIN + "/api/kimi/tasks/pleading-revise", save)
    page.goto(ORIGIN + "/workbuddy-manager")
    page.get_by_text("编辑").click()
    editor = page.frame_locator(FRAME).locator
    paper = editor("#mount .docx-page").first
    expect(paper).to_contain_text("临时稿核对。")
    expect(editor("#save")).to_have_text("保存到本机")
    expect(editor("#continue")).to_have_text("交给 Kimi 续改")
    editor("#save").click()
    expect(page.locator("body")).to_have_attribute("data-saved", "1")
    expect(editor("#save")).to_have_text("另存新版")
    assert len(saves) == 1 and saves[0]["id"] == "source-task" and saves[0]["local"]
    assert b64decode(saves[0]["blob"]) == original
    paper.get_by_text("临时稿核对。").first.click()
    page.keyboard.insert_text("最新修改")
    expect(paper).to_contain_text("最新修改")
    editor("#continue").click()
    expect(editor("#status")).to_contain_text("模拟连接失败")
    expect(editor("#dirty")).to_have_text("已保存")
    expect(page.locator("body")).to_have_attribute("data-saved", "2")
    assert len(saves) == 2 and saves[1]["version_id"] == "local-1" and saves[1]["case_id"] == 0
    assert "id" not in saves[1] and "local" not in saves[1]
    assert saves[1]["editor_sha256"] == sha256(original).hexdigest()
    editor("#continue").click()
    expect(page.locator(FRAME)).to_have_count(0)
    expect(page.locator("textarea")).to_be_focused()
    assert len(saves) == 2
    handed = page.evaluate("handed")
    assert handed["info"]["id"] == "local-2" and handed["kind"] == "defence"
    assert handed["sha256"] == sha256(b64decode(saves[1]["blob"])).hexdigest()
    page.evaluate("owner = 'harness'")
    page.get_by_text("编辑").click()
    expect(paper).to_contain_text("临时稿核对。")
    expect(editor("#continue")).to_have_text("交给 DeepSeek Harness 续改")
    for width in (1440, 1040, 640, 390, 320):
        page.set_viewport_size({"width": width, "height": 760})
        bar = editor("header.bar")
        overflow = bar.evaluate("e=>e.scrollWidth-e.clientWidth")
        assert overflow <= 1, (width, overflow)
        expect(editor("#continue")).to_be_in_viewport()
        expect(editor("#close")).to_be_in_viewport()
    editor("#close").click()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    if os.getenv("STELLA_RUN_BROWSER_TESTS") != "1":
        raise SystemExit("Opt in with STELLA_RUN_BROWSER_TESTS=1 for this command only")
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    engine = parser.parse_args().browser
    with sync_playwright() as p:
        executable = os.environ.get("STELLA_TEST_BROWSER_PATH") if engine == "webkit" else None
        if executable:
            path = Path(executable).resolve(strict=True)
            assert path.name == "pw_run.sh" and path.parent.name.startswith("webkit-")
            assert path.parent.parent == Path(p.webkit.executable_path).resolve().parent.parent
        browser = getattr(p, engine).launch(headless=True, executable_path=executable)
        try:
            check(browser)
            check_local_result(browser)
        finally:
            browser.close()
    print(engine, "task editor navigation passed")

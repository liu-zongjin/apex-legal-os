"""Opt-in task editor navigation in the full Stella shell, using only anonymous in-memory files."""
import argparse
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from tests.article_word_editor_ui import FRAME, ORIGIN, serve
from tests.test_pleadings import sample


def check_save_label(editor, label):
    expect(editor("#save")).to_have_text(label)
    editor(".wr-quick [aria-label=文件]").click()
    menu = editor('[role=menu][aria-label=文件]')
    item = menu.get_by_role("menuitem", name=label, exact=True)
    expect(item).to_be_visible()
    item.press("Escape")
    expect(menu).to_be_hidden()


def check_zoom(page, editor, paper):
    value, input_box = editor("#zoom-value"), editor("#zoom-percent")
    slider = editor("#paper-tools #zoom-slider")
    expect(slider).to_be_in_viewport()
    expect(value).to_have_text("100%")
    status = editor("#dirty").inner_text()
    width = paper.bounding_box()["width"]
    editor("#zoom-options").click()
    expect(input_box).to_be_focused()
    input_box.fill("401")
    input_box.press("Enter")
    expect(input_box).to_have_attribute("aria-invalid", "true")
    expect(value).to_have_text("100%")
    input_box.fill("１３７％")
    input_box.press("Enter")
    expect(value).to_have_text("137%")
    expect(slider).to_have_value("137")
    assert abs(paper.bounding_box()["width"] - width * 1.37) < 2
    slider.press("ArrowLeft")
    expect(value).to_have_text("136%")
    # A drag previews the new scale until release. A committed edit must
    # update the renderer, rather than leaving a CSS transform over the page.
    slider.evaluate("""el=>{
        for(const n of [128,120,110]){
            el.value=n;el.dispatchEvent(new Event('input',{bubbles:true}));
        }
    }""")
    expect(value).to_have_text("110%")
    expect(editor("#mount[data-zooming]")).to_have_count(1)
    slider.dispatch_event("change")
    expect(editor("#mount[data-zooming]")).to_have_count(0)
    assert abs(paper.bounding_box()["width"] - width * 1.1) < 2
    editor("#zoom-options").click()
    input_box.fill("73")
    input_box.press("Escape")
    expect(input_box).to_be_hidden()
    expect(value).to_have_text("110%")
    editor(".wr-pages").get_by_text("视图", exact=True).click()
    editor(".wr-panel [title=单页]").click()
    expect(paper).to_be_in_viewport(ratio=0.99)
    fitted = value.inner_text()
    page.set_viewport_size({"width": 1440, "height": 690})
    expect(value).not_to_have_text(fitted)
    expect(paper).to_be_in_viewport(ratio=0.99)
    page.set_viewport_size({"width": 1440, "height": 900})
    editor(".wr-panel [title=页宽]").click()
    expect(value).to_have_text(re.compile(r"1[1-9]\d%|[2-4]\d\d%"))
    value.click()
    expect(value).to_have_text("100%")
    editor(".wr-pages").get_by_text("开始", exact=True).click()
    expect(editor("#dirty")).to_have_text(status)
    expect(editor(".wr-quick [aria-label=撤销]")).to_be_disabled()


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
    # An IME holding the physical D key must not open a dialog. Without
    # composition, Ctrl+D formerly deleted the selected character on macOS.
    paper.evaluate("""p => {
        const root=p.closest('.docx-pages');
        root.dispatchEvent(new KeyboardEvent('keydown', {
            bubbles:true, cancelable:true, key:'Process', code:'KeyD', keyCode:229, ctrlKey:true
        }));
    }""")
    expect(editor(".wr-dialog")).to_have_count(0)
    for key in ("Control+d", "Meta+d"):
        page.keyboard.press(key)
        expect(editor(".wr-dialog")).to_contain_text("字体与字符间距")
        page.keyboard.press("Escape")
        expect(editor(".wr-dialog")).to_have_count(0)
        expect(line).to_be_visible()
        assert paper.evaluate("()=>getSelection().toString()") == "请"
    page.keyboard.press("Control+d")
    editor(".wr-dialog input[name=pt]").fill("19")
    editor(".wr-dialog .wr-primary").click()
    expect(editor(".stella-size input").first).to_have_value("19")
    assert paper.evaluate("()=>getSelection().toString()") == "请"
    page.keyboard.press("Control+z")
    expect(line).to_be_visible()
    # Both font shortcuts must survive a different tab or a folded ribbon.
    editor(".wr-pages").get_by_text("插入", exact=True).click()
    page.keyboard.press("Control+Shift+f")
    # This fixture has no local font inventory. Searching the fallback
    # list must not type the query over selected document text.
    fonts = editor(".docx-toolbar__font-search:visible")
    expect(fonts).to_be_focused()
    page.keyboard.type("abc")
    expect(fonts).to_have_value("abc")
    page.keyboard.press("Escape")
    expect(editor("#mount .docx-pages")).to_be_focused()
    assert paper.evaluate("()=>getSelection().toString()") == "请"
    editor(".wr-collapse").click()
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


def check_frame_zoom(page):
    """A nested or reloaded workspace keeps local shortcuts and native scroll."""
    results = page.evaluate("""async () => {
      async function addFrame(doc, existing) {
        const frame = existing || doc.createElement('iframe');
        const ready = new Promise(resolve => frame.addEventListener('load', resolve, {once:true}));
        frame.srcdoc = '<button>test</button>';
        if (!existing) doc.body.append(frame);
        await ready;
        return frame;
      }
      function verify(frame) {
        const win = frame.contentWindow, button = frame.contentDocument.querySelector('button');
        const send = (Ctor,type,values) => button.dispatchEvent(new Ctor(type,{bubbles:true,cancelable:true,...values}));
        let handled = 0;
        button.addEventListener('wheel', e => { if (!e.defaultPrevented && e.ctrlKey) handled++; });
        return [send(win.WheelEvent,'wheel',{deltaY:1}),
          !send(win.WheelEvent,'wheel',{ctrlKey:true,deltaY:1}), handled===1,
          !send(win.KeyboardEvent,'keydown',{metaKey:true,key:'+'}),
          send(win.KeyboardEvent,'keydown',{key:'f'}),
          !send(win.Event,'gesturestart',{})];
      }
      const outer = await addFrame(document);
      try {
        const inner = await addFrame(outer.contentDocument);
        return [verify(outer), verify(inner), verify(await addFrame(document, outer))];
      } finally { outer.remove(); }
    }""")
    assert results == [[True] * 6] * 3, results


def check_page_picker(page, editor):
    toggle, field = editor("#pagination"), editor("#go-page")
    panel = editor("#page-picker")
    editor(".docx-page .docx-line").first.click()
    page.keyboard.press("Control+g")
    expect(field).to_be_focused()
    expect(field).to_have_value("1")
    expect(panel).to_be_in_viewport(ratio=1)
    expect(panel.get_by_text("上一页", exact=True)).to_be_disabled()
    for bad in ("1e0", "-1", "99999"):
        field.fill(bad)
        field.press("Enter")
        expect(field).to_have_attribute("aria-invalid", "true")
        expect(field).to_have_value(bad)
        expect(toggle).to_have_text(re.compile("第 1 /"))
    field.fill("＋２")
    field.press("Enter")
    expect(panel).to_be_hidden()
    expect(toggle).to_have_text(re.compile("第 3 /"))
    page.keyboard.press("Meta+g")
    expect(field).to_have_value("3")
    field.fill("−１")
    panel.get_by_text("跳转", exact=True).click()
    expect(toggle).to_have_text(re.compile("第 2 /"))
    toggle.click()
    field.press("PageDown")
    expect(toggle).to_have_text(re.compile("第 3 /"))
    field.press("PageUp")
    expect(toggle).to_have_text(re.compile("第 2 /"))
    panel.get_by_text("末页", exact=True).click()
    expect(panel.get_by_text("下一页", exact=True)).to_be_disabled()
    panel.get_by_text("首页", exact=True).click()
    expect(toggle).to_have_text(re.compile("第 1 /"))
    expect(field).to_be_focused()
    field.press("Escape")
    expect(panel).to_be_hidden()
    toggle.click()
    editor("#page-bookmarks").click()
    expect(panel).to_be_hidden()
    expect(editor(".docx-nav__goto-controls")).to_be_visible()
    editor(".docx-nav__close").click()
    expect(editor("#dirty")).to_have_text("已保存")


def navigation_sample():
    doc = Document()
    doc.add_paragraph("测试文稿正文")
    for i in range(7):
        doc.add_heading(f"分项说明 {i + 1}", level=2)
    doc.add_page_break()
    doc.add_heading("付款明细", level=1)
    for number, name in enumerate(("PaymentRef", "_HiddenRef"), 1):
        p = doc.add_paragraph()
        start, end = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
        start.set(qn("w:name"), name)
        for marker in (start, end):
            marker.set(qn("w:id"), str(number))
        p._p.append(start)
        p.add_run(f"书签所在段落 {number}")
        p._p.append(end)
    doc.add_page_break()
    doc.add_heading("付款明细", level=1)
    doc.add_paragraph("末页正文")
    data = BytesIO()
    doc.save(data)
    return data.getvalue()


def check_page_destinations(editor):
    toggle, field = editor("#pagination"), editor("#go-page")
    panel = editor("#page-picker")
    rows = panel.get_by_role("option")
    toggle.click()
    expect(editor("#page-context")).to_contain_text("测试文稿正文")
    field.press("ArrowDown")
    expect(rows).to_have_count(6)
    expect(rows.first).to_have_attribute("aria-setsize", "10")
    # Switching versions reattaches the editor to this same static form.
    # Its labels must be reset before the next editor reads them.
    steps = panel.locator("[data-step]")
    expect(steps).to_have_text(["首组", "上一组", "下一组", "末组"])
    field.press("Escape")
    expect(panel).to_be_hidden()
    expect(steps).to_have_text(["首页", "上一页", "下一页", "末页"])
    expect(field).to_have_attribute("aria-expanded", "false")
    assert field.get_attribute("aria-activedescendant") is None
    toggle.click()
    field.press("ArrowDown")
    field.press("PageDown")
    expect(rows).to_have_count(4)
    expect(panel).to_be_in_viewport(ratio=1)
    panel.get_by_text("上一组", exact=True).click()
    expect(rows.first).to_contain_text("分项说明 1")
    # Composing text is provisional; Enter must not jump away from the IME.
    field.dispatch_event("compositionstart")
    field.fill("付款")
    field.press("Enter")
    expect(rows).to_have_count(6)
    field.dispatch_event("compositionend")
    expect(rows).to_have_count(2)
    field.fill("明细 付款")
    expect(rows.first).to_contain_text("第 2 页")
    expect(rows.last).to_contain_text("第 3 页")
    field.press("ArrowDown")
    expect(rows.last).to_have_attribute("aria-selected", "true")
    field.press("Enter")
    expect(panel).to_be_hidden()
    expect(toggle).to_have_text("第 3 / 3 页")
    toggle.click()
    field.fill("_HiddenRef")
    expect(rows).to_have_count(0)
    field.fill("ｐａｙｍｅｎｔref")
    expect(rows).to_have_count(1)
    rows.first.get_by_text("PaymentRef", exact=True).click()
    expect(toggle).to_have_text("第 2 / 3 页")
    expect(panel).to_be_hidden()
    expect(rows).to_have_count(0)
    toggle.click()
    field.fill("1")
    field.press("Enter")
    expect(toggle).to_have_text("第 1 / 3 页")
    expect(editor("#dirty")).to_have_text("已保存")


def check_reload(browser):
    """Reopen native and browser refreshes, with no editor bytes or file handles persisted."""
    page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block", reduced_motion="reduce")
    page.set_default_timeout(12000)
    page.add_init_script("if (window === top) localStorage.setItem('stella.welcome.dismissed.v1', '1')")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda event: errors.append(event.text) if "Sandbox access violation" in event.text else None)
    page.route("**/*", lambda route: serve(route, None, None))
    page.route(ORIGIN + "/api/notes/8", lambda r: r.fulfill(json=[]))
    page.route(ORIGIN + "/api/articles/8/editor-layout", lambda r: r.fulfill(json={}))
    text = "刷新测试段落"
    page.route(ORIGIN + "/api/articles/8", lambda r: r.fulfill(json=dict(
        id=8, title="长文章测试", source_type="manual",
        content="".join(f"<p>{text}{i}</p>" for i in range(200)))))
    page.route(ORIGIN + "/api/document-editor/fonts", lambda r: r.fulfill(json=dict(fonts=[])))
    page.goto(ORIGIN)
    page.wait_for_function("appStartupComplete")
    check_frame_zoom(page)
    page.evaluate("openArticleInTab(8, '长文章测试')")
    page.locator('.tab-page.active[data-article-id="8"] .article-edit-action').click()
    editor = page.frame_locator(FRAME).locator
    viewport = editor(".docx-editor__scroll-container")
    expect(editor(".docx-page").first).to_be_visible(timeout=20000)
    check_page_picker(page, editor)
    editor(".wr-pages").get_by_text("审阅", exact=True).click()
    editor(".wr-panel [title=修订]").click()
    expect(editor(".wr-tracking")).to_have_text("修订中")
    editor("#zoom-in").click()
    expect(editor("#zoom-value")).to_have_text("110%")
    viewport.evaluate("el=>el.scrollTop=2850")
    expect(editor("#pagination")).to_have_text(re.compile("第 3 /"))
    page.reload()
    expect(editor("#zoom-value")).to_have_text("110%", timeout=20000)
    expect(editor(".wr-tracking")).to_have_text("修订中")
    expect(editor("#pagination")).to_have_text(re.compile("第 3 /"))
    assert abs(viewport.evaluate("el=>el.scrollTop")-2850) <= 2
    assert page.evaluate("stellaPrepareEditorReload()")
    assert text not in page.evaluate("sessionStorage.getItem('stella.editor.reload.v1')")
    # The native menu issues a navigation with a changed reload nonce.
    page.goto(ORIGIN + "/?reload=2")
    expect(editor("#pagination")).to_have_text(re.compile("第 3 /"), timeout=20000)
    assert abs(viewport.evaluate("el=>el.scrollTop")-2850) <= 2
    editor("#close").click()
    expect(page.locator(FRAME)).to_have_count(0)
    page.reload()
    expect(page.locator(".tab-page.active .tab-article-body-text")).to_contain_text(text)
    expect(page.locator(FRAME)).to_have_count(0)
    page.evaluate("openDetail(8)")
    page.locator("#btn-edit-body").click()
    expect(editor(".docx-page").first).to_contain_text(text)
    page.reload()
    expect(editor(".docx-page").first).to_contain_text(text, timeout=20000)
    editor("#close").click()
    page.evaluate("closeDetailModal()")

    page.route(ORIGIN + "/workbuddy-manager", lambda r: r.fulfill(content_type="text/html", body="""
      <meta charset=utf-8><button>编辑文稿</button>
      <script>document.querySelector('button').onclick = async () => {
        const {openEditor} = await import('/static/document-editor-host.js');
        openEditor({agent:'Codex', agentKey:'codex', args:{case_id:0,version_id:'v1'}, kind:'defence',
          base:'/api/codex/tasks', info:{saved:true,id:'v1',series:'test',case_id:0,version:1,documents:{defence:{file:'本机示例.docx'}}}});
      }</script>"""))
    reads = []

    def load(route):
        reads.append(route.request.post_data_json)
        route.fulfill(json=dict(case_id=0, id="v2", saved=True, local=True, version=2, series="test",
                                documents={"defence": {"file": "本机示例.docx"}}))

    def read(route):
        data = navigation_sample() if route.request.post_data_json["version_id"] == "v1" else b64decode(reads[0]["blob"])
        route.fulfill(body=data, headers={"X-Document-Hash": sha256(data).hexdigest()})

    page.route(ORIGIN + "/api/codex/tasks/pleading-editor", read)
    page.route(ORIGIN + "/api/codex/tasks/pleading-load", load)
    page.route(ORIGIN + "/api/codex/tasks/pleading-revise", load)
    page.locator("#workbuddy-task-btn").click()
    page.frame_locator(".workbuddy-frame").get_by_text("编辑文稿").click()
    expect(editor("#pagination")).to_have_text("第 1 / 3 页", timeout=20000)
    check_page_destinations(editor)
    paragraph = editor(".docx-page").first.get_by_text("测试文稿正文").first
    paragraph.click()
    page.keyboard.insert_text("改")
    expect(editor("#dirty")).to_have_text("未保存")
    assert not page.evaluate("stellaPrepareEditorReload()")
    current = page.evaluate("tabState.activeTabId")
    page.evaluate("switchTab('main')")
    assert not page.evaluate("stellaPrepareEditorReload()")
    page.evaluate("id=>switchTab(id)", current)
    editor("#save").click()
    expect(editor("#dirty")).to_have_text("已保存")
    assert page.evaluate("stellaPrepareEditorReload()")
    assert "本机示例" not in page.evaluate("sessionStorage.getItem('stella.editor.reload.v1')")
    page.reload()
    expect(editor(".docx-page").first).to_contain_text("改", timeout=20000)
    assert reads[-1] == {"case_id": 0, "version_id": "v2"}, reads[-1].keys()
    assert not errors, errors
    page.close()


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
    check_zoom(page, editor, paper)
    check_paper_tools(page, editor, paper)
    paper.get_by_text("请核对原文。").first.click()
    page.keyboard.insert_text("手改")
    expect(paper).to_contain_text("手改")

    # Expanding the current host keeps unsaved text, the tab and undo history.
    prior_box = frame.bounding_box()
    editor(".wr-extra [aria-label=专注编辑]").click()
    expect(editor(".wr-extra [aria-label=退出专注编辑]")).to_be_visible()
    box = frame.bounding_box()
    assert abs(box["x"]) < 1 and abs(box["y"]) < 1, box
    assert abs(box["width"] - page.viewport_size["width"]) < 1, box
    assert page.evaluate("document.elementFromPoint(5,5).matches('iframe[data-stella-editor]')")
    editor(".wr-extra [aria-label=退出专注编辑]").click()
    expect(editor(".wr-extra [aria-label=专注编辑]")).to_be_visible()
    assert frame.bounding_box() == prior_box
    expect(paper).to_contain_text("手改")
    expect(editor(".wr-quick [aria-label=撤销]")).to_be_enabled()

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
    # Escape dismisses the version picker first, preserving the open search.
    editor(".wr-extra [aria-label=查找和替换]").click()
    query = editor(".wf-pane [aria-label=查找内容]")
    query.fill("再次编辑")
    editor("#ver").click()
    expect(editor("#shelf")).to_be_visible()
    page.keyboard.press("Escape")
    expect(editor("#shelf")).to_be_hidden()
    expect(editor("#ver")).to_be_focused()
    expect(query).to_be_visible()
    expect(query).to_have_value("再次编辑")
    page.keyboard.press("Escape")
    expect(query).to_be_hidden()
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
    assert not page.evaluate("stellaPrepareEditorReload()")
    check_save_label(editor, "暂存新版")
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
    check_save_label(editor, "保存到本机")
    expect(editor("#continue")).to_have_text("交给 Kimi 续改")
    editor("#save").click()
    expect(page.locator("body")).to_have_attribute("data-saved", "1")
    check_save_label(editor, "另存新版")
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
    expect(editor("#filename")).to_have_text("匿名临时稿")
    for width in (1440, 1040, 640, 390, 320):
        page.set_viewport_size({"width": width, "height": 760})
        bar = editor("header.bar")
        overflow = bar.evaluate("e=>e.scrollWidth-e.clientWidth")
        assert overflow <= 1, (width, overflow)
        expect(editor("#filename")).to_be_in_viewport(ratio=1)
        expect(editor("#save")).to_be_in_viewport(ratio=1)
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
            check_reload(browser)
            check(browser)
            check_local_result(browser)
        finally:
            browser.close()
    print(engine, "task editor navigation passed")

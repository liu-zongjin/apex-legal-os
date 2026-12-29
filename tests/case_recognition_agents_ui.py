"""Run the assembled case drawers with anonymous, intercepted responses only."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "http://127.0.0.1:17650"


def check_notice_waits(page, toggle):
    # Resolve even aborted requests to exercise late callbacks during a retry.
    page.evaluate("""() => {
        const originalFetch = window.fetch;
        window.noticeQueue = [];
        noticeQueue.restore = () => { window.fetch = originalFetch; delete window.noticeQueue; };
        window.fetch = (url, options) => {
            if (!String(url).endsWith('/recognize')) return originalFetch(url, options);
            return new Promise(resolve => noticeQueue.push({
                signal: options.signal,
                finish(item) {
                    resolve(new Response(JSON.stringify({item, ai:{used:true}}),
                        {headers:{'Content-Type':'application/json'}}));
                    return new Promise(done => requestAnimationFrame(done));
                }
            }));
        };
    }""")
    source = page.locator(".reminder-notice textarea")
    run = page.locator(".notice-run")
    stop = page.locator(".notice-stop")
    for kind, name in [("todos", "todo_title"), ("appeals", "appeal_type"),
                       ("hearings", "location"), ("preservations", "asset_content")]:
        page.evaluate("kind => openEditor(kind)", kind)
        field = page.locator(f'#drawerBody [name="{name}"]').first
        field.fill("人工填写")
        source.fill("匿名通知")
        expect(stop).to_be_hidden()
        run.click()
        expect(stop).to_have_text("停止等待")
        expect(toggle).to_be_disabled()
        assert not page.evaluate("noticeQueue[0].signal.aborted")
        stop.click()
        assert page.evaluate("noticeQueue[0].signal.aborted")
        expect(source).to_have_value("匿名通知")
        expect(field).to_have_value("人工填写")
        expect(stop).to_be_hidden()
        expect(toggle).to_be_enabled()
        run.click()
        page.evaluate("name => noticeQueue.shift().finish({[name]:'旧结果'})", name)
        expect(run).to_be_disabled()
        expect(toggle).to_be_disabled()
        expect(stop).to_be_visible()
        expect(field).to_have_value("人工填写")
        page.evaluate("name => noticeQueue.shift().finish({[name]:'新结果'})", name)
        expect(field).to_have_value("新结果")
        expect(stop).to_be_hidden()
        run.click()
        page.locator(".notice-clear").click()
        assert page.evaluate("noticeQueue[0].signal.aborted")
        page.evaluate("name => noticeQueue.shift().finish({[name]:'已清空'})", name)
        expect(source).to_have_value("")
        expect(field).to_have_value("新结果")
        expect(run).to_be_enabled()
        expect(toggle).to_be_enabled()
        expect(stop).to_be_hidden()
        source.fill("关闭前的通知")
        run.click()
        page.locator("#drawerCloseButton").click()
        assert page.evaluate("noticeQueue[0].signal.aborted")
        page.evaluate("name => noticeQueue.shift().finish({[name]:'已关闭'})", name)
    page.evaluate("noticeQueue.restore()")


def run(browser, width, appearance):
    flags = {"workbuddy": False, "codex": False, "kimi": False}
    sent, errors, jumps = [], [], []
    sms_api = "/api/case-manager/judicial-messages"
    sms_imports, sms_pending = [], []
    page = browser.new_page(viewport={"width": width, "height": 850}, user_agent="LegalKB-NativeShell Test",
                            color_scheme=appearance, reduced_motion="reduce", service_workers="block")
    page.set_default_timeout(5000)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("popup", lambda *_: jumps.append("popup"))

    def serve(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(ORIGIN + "/"):
            return route.abort()
        if path == "/api/ai-task-center/recognition":
            return route.fulfill(json=flags)
        if path == sms_api + "/import":
            sms_imports.append((req.method, req.headers.get("x-stella-recognition-agent"), req.post_data_json))
            if len(sms_imports) == 1:
                sms_pending.append(route)
                return
            return route.fulfill(json=dict(ok=True, id=71, duplicate=False))
        if path == sms_api + "/71":
            payload = sms_imports[-1][2]
            return route.fulfill(json=dict(id=71, raw_body=payload["text"], sender=payload["sender"],
                                           received_at=payload["received_at"], workflow_status="suggested",
                                           status_label="建议确认", documents=[], case_numbers=[]))
        if path.endswith(("/recognize", "/ai-split", "/import-preview")):
            agent = req.headers.get("x-stella-recognition-agent")
            sent.append((path, agent))
            if path.endswith("/import-preview"):
                return route.fulfill(json=dict(text="匿名短信", source="manual-text", requires_confirmation=True))
            if path.endswith("/ai-split"):
                return route.fulfill(json=dict(contacts=[dict(name="示例法官", phone="020-12345678")]))
            item = dict(todo_title="准备材料", location="第三法庭", appeal_type="上诉", asset_content="测试房屋")
            return route.fulfill(json={"item": item, "files": [], "ai": {"used": True, "model": agent or "fixture"}})
        if path.startswith(("/workbuddy-manager", "/api/workbuddy/", "/api/codex/", "/api/kimi/")):
            jumps.append(path)
        if path.startswith("/api/"):
            return route.fulfill(json=dict(items=[], total=0, counts={}, authenticated=True,
                                           server_reachable=True, ok=True, links=[]))
        name = "case-manager.html" if path == "/case-manager" else path.removeprefix("/static/")
        file = (FRONTEND / name).resolve()
        if file.is_relative_to(FRONTEND) and file.is_file():
            return route.fulfill(path=file)
        return route.fulfill(status=404, body="")

    page.route("**/*", serve)
    page.goto(ORIGIN + "/case-manager?tab=todos")
    page.wait_for_function("window.__apexCaseManagerInteractive && state.serverOnline === true")
    toggle = page.locator("#drawerBody .recognition-toggle").first
    menu = page.locator(".recognition-menu")

    def select(agent, control=toggle):
        control.click()
        expect(menu).to_be_visible()
        assert [label.strip() for label in menu.locator("button").all_text_contents()] == [
            name for name in ("WorkBuddy", "Codex", "Kimi") if flags[name.lower()]]
        box = menu.bounding_box()
        assert 0 <= box["x"] <= width - box["width"] and box["y"] + box["height"] <= 850
        expect(menu.locator("button").first).to_be_focused()
        menu.locator(f'[data-recognition-agent="{agent}"]').click()
        expect(menu).to_have_count(0)

    page.evaluate("openEditor('todos')")
    page.evaluate("refreshRecognitionAgents()")
    expect(toggle).to_be_hidden()
    page.locator("#reminderNoticeText").fill("测试待办")
    page.locator("#recognizeReminderBtn").click()
    expect(page.locator('[name="todo_title"]')).to_have_value("准备材料")
    assert sent.pop() == ("/api/case-manager/todos/recognize", None)
    # Changes in another settings frame update the drawer immediately.
    def changed(**enabled):
        flags.update(enabled)
        page.evaluate("window.dispatchEvent(new StorageEvent('storage', {key:'stella.taskState'}))")
    changed(kimi=True)
    select("kimi")
    expect(page.locator("#reminderNoticeResult")).to_contain_text("Kimi 已提取字段")
    assert sent.pop() == ("/api/case-manager/todos/recognize", "kimi")
    toggle.click()
    expect(menu.locator('[data-recognition-agent="kimi"]')).to_be_visible()
    changed(kimi=False)
    expect(menu).to_have_count(0)
    expect(toggle).to_be_hidden()
    changed(workbuddy=True, kimi=True)
    expect(toggle).to_be_visible()
    # Even when an update event was missed, a revoked agent must not appear.
    flags.update(kimi=False)
    select("workbuddy")
    expect(page.locator("#reminderNoticeResult")).to_contain_text("WorkBuddy 已提取字段")
    assert sent.pop() == ("/api/case-manager/todos/recognize", "workbuddy")
    for kind, name, value, agent in [
        ("todos", "todo_title", "准备材料", "workbuddy"),
        ("hearings", "location", "第三法庭", "codex"),
        ("appeals", "appeal_type", "上诉", "workbuddy"),
        ("preservations", "asset_content", "测试房屋", "codex"),
        ("preservations", "asset_content", "测试房屋", "kimi"),
    ]:
        flags.update(workbuddy=kind != "hearings", codex=kind != "todos", kimi=agent == "kimi")
        page.evaluate("kind => openEditor(kind)", kind)
        page.locator(".reminder-notice textarea").fill("匿名材料")
        toggle.press("ArrowDown")
        expect(menu).to_be_visible()
        page.keyboard.press("Escape")
        expect(toggle).to_be_focused()
        select(agent)
        expect(page.locator(f'#drawerBody [name="{name}"]').first).to_have_value(value)
        assert sent.pop() == (f"/api/case-manager/{kind}/recognize", agent)
    page.evaluate("openEditor('todos')")
    page.locator("#reminderNoticeText").fill("识别过程中修改表单")
    pending = []
    page.route("**/todos/recognize", lambda route: pending.append(route), times=1)
    with page.expect_request("**/todos/recognize"):
        select("workbuddy")
    expect(toggle).to_be_disabled()
    title = page.locator('[name="todo_title"]')
    title.fill("保留人工修改")
    pending.pop().fulfill(json={"item": {"todo_title": "过期结果"}})
    expect(toggle).to_be_enabled()
    expect(title).to_have_value("保留人工修改")
    expect(page.locator("#reminderNoticeResult")).to_contain_text("已保留")
    check_notice_waits(page, toggle)

    # Local file preview never submits the message. The footer uses the current, edited draft.
    page.evaluate("openManualJudicialImport()")
    expect(page.locator("#drawerBody .recognition-toggle")).to_have_count(0)
    sms_toggle = page.locator("#drawerFoot .recognition-toggle")
    commit = page.locator("#jmImportCommit")
    text = page.locator("#jmImportText")
    expect(sms_toggle).to_have_accessible_name("选择智能体，确认导入并分析")
    expect(page.locator("#jmImportPreview")).to_be_disabled()
    page.locator("#jmImportFile").set_input_files({
        "name": "notice.txt", "mimeType": "text/plain", "buffer": "匿名短信".encode(),
    })
    page.locator("#jmImportPreview").click()
    expect(text).to_have_value("匿名短信")
    assert sent.pop() == (sms_api + "/import-preview", None)
    assert not sms_imports
    text.fill("已校对的匿名短信")
    page.locator("#jmImportSender").fill("手工输入")
    page.locator("#jmImportReceived").fill("2099-01-01T08:05")
    draft = dict(text="已校对的匿名短信", sender="手工输入", source="manual-text",
                 received_at="2099-01-01T08:05", confirmed=True)
    with page.expect_request(ORIGIN + sms_api + "/import"):
        select("codex", sms_toggle)
    expect(sms_toggle).to_be_disabled()
    expect(commit).to_be_disabled()
    assert sms_imports == [("POST", "codex", draft)]
    assert sms_imports[0][2]["confirmed"] is True
    sms_pending.pop().fulfill(status=502, json={"detail": "模拟分析失败"})
    expect(page.locator("#jmImportStatus")).to_contain_text("模拟分析失败")
    expect(text).to_have_value(draft["text"])
    expect(page.locator("#jmImportSender")).to_have_value(draft["sender"])
    expect(page.locator("#jmImportReceived")).to_have_value(draft["received_at"])
    expect(commit).to_be_enabled()
    select("workbuddy", sms_toggle)
    original = page.locator("#drawer.show .jm-original .jm-raw")
    expect(original).to_have_text(draft["text"])
    assert sms_imports[1:] == [("POST", "workbuddy", draft)]

    # Even with all agents configured, the regular click must omit the agent header.
    page.evaluate("openManualJudicialImport()")
    expect(sms_toggle).to_be_visible()
    text.fill("直接粘贴的普通短信")
    commit.click()
    expect(original).to_have_text("直接粘贴的普通短信")
    assert sms_imports[2:] == [("POST", None, dict(text="直接粘贴的普通短信", sender="", source="manual-text",
                                                  received_at="", confirmed=True))]
    assert not sent
    page.evaluate("""() => {
        state.editing = {tab:'cases'};
        showMatterEditor('联系与备忘','contacts',contactEditorHtml({}), '保存', () => {});
    }""")
    page.locator("[data-contact-smart-input]").fill("示例法官 020-12345678")
    select("workbuddy")
    preview = page.locator(".contact-split-modal")
    preview.locator("[data-retry]").click()
    expect(preview.locator("[data-confirm]")).to_be_enabled()
    preview.locator("[data-confirm]").click()
    expect(page.locator("[name=contact_phone]").first).to_have_value("020-12345678")
    assert sent == [("/api/case-manager/contacts/ai-split", "workbuddy")] * 2
    select("codex", page.locator(".contact-row-actions .recognition-toggle").first)
    expect(preview.locator("[data-retry]")).to_contain_text("Codex")
    preview.locator("[data-cancel]").click()
    assert sent.pop() == ("/api/case-manager/contacts/ai-split", "codex")
    select("kimi", page.locator(".contact-row-actions .recognition-toggle").first)
    expect(preview.locator("[data-retry]")).to_contain_text("Kimi")
    preview.locator("[data-retry]").click()
    expect(preview.locator("[data-confirm]")).to_be_enabled()
    preview.locator("[data-cancel]").click()
    assert sent[-2:] == [("/api/case-manager/contacts/ai-split", "kimi")] * 2
    assert not jumps and not errors, (jumps, errors)
    page.close()
    print(browser.browser_type.name, width, appearance, "six inline drafts passed")


if __name__ == "__main__" and os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1":
    with sync_playwright() as playwright:
        for engine in (playwright.chromium, playwright.webkit):
            webkit = os.environ.get("STELLA_TEST_WEBKIT_PATH") if engine.name == "webkit" else None
            with engine.launch(headless=True, executable_path=webkit) as browser:
                for width, theme in [(1440, "light"), (420, "dark")]:
                    run(browser, width, theme)

"""Opt-in bundled Chromium check, routed only to a temporary connector and local assets."""
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from tests.test_workbuddy_tasks import HandoffTests


FRONT = Path(__file__).resolve().parents[1] / "frontend"


def check(page, fixture):
    errors, posts = [], []
    page.on("pageerror", lambda error: errors.append(error.stack or str(error)))
    page.set_default_timeout(4000)
    for text in ("普通任务", "收藏任务"):
        key = fixture.prepare("custom", case_id="1", text=text)
        fixture.read(key)
        fixture.submit(key, result="匿名答复")
    saved = fixture.post("details", id=key)["saved_id"]
    fixture.post("modify", op="star", id=saved, value=True)
    home = (FRONT/"index.html").read_text(encoding="utf-8")
    start = home.index('<section class="settings-section" data-settings-group="workspace" id="settings-section-storage"')
    section = home[start:home.index("</section>", start)+10].replace('class="settings-section"', 'class="settings-section active"')
    html = '<div class="settings-modal"><div class="settings-modal-body">' + section + '</div></div>'
    origin = fixture.app.origin

    def route_local(route):
        req = route.request
        path = urlsplit(req.url).path
        if req.url == origin + "/":
            route.fulfill(content_type="text/html", body='<meta charset="utf-8">' + html)
        elif path == "/static/apex-design-tokens.css":
            route.fulfill(path=FRONT/"apex-design-tokens.css", content_type="text/css")
        elif req.url == origin + "/api/workbuddy/tasks/storage":
            assert req.headers["x-stella-tasks"] == "1"
            posts.append(req.post_data_json)
            response = fixture.client.post(path, headers=fixture.headers, json=posts[-1])
            route.fulfill(status=response.status_code, json=response.json())
        elif req.url == origin + "/api/codex/tasks/storage":
            route.fulfill(status=403, json={})
        else:
            route.abort()

    page.route("**/*", route_local)
    page.goto(origin)
    for name in ("style.min.css", "apex-design-tokens.css", "settings-accordion.css", "task-result-storage.css"):
        page.add_style_tag(path=FRONT/name)
    for name in ("apex-date-picker.js", "settings-accordion.js", "task-result-storage.js"):
        page.add_script_tag(path=FRONT/name)
    head = page.locator(".settings-section-head")
    head.click()
    host = page.locator("#task-result-storage")
    click = lambda name: host.get_by_role("button", name=name, exact=True).click()
    click("管理记录")
    assert "未连接或无权限" in host.inner_text() and "收藏 1 条" in host.inner_text()
    click("全部案件")
    host.get_by_role("searchbox").fill("示例")
    host.locator(".trs-options button").filter(has_text="示例").click()
    click("自定义任务")
    host.get_by_label("创建日期从").click()
    page.locator("#apexDatePicker .adp-today").click()
    click("预览清理")
    host.get_by_text("确认清理 1 条").wait_for()
    assert "已跳过 1 条收藏" in host.inner_text()
    assert posts[-1]["filters"]["case_id"] == 1 and posts[-1]["filters"]["type"] == "自定义任务"
    assert posts[-1]["filters"]["from"]
    for width in (1200, 390):
        page.set_viewport_size({"width":width, "height":850})
        assert host.evaluate("el => el.scrollWidth<=el.clientWidth+1 && el.getBoundingClientRect().right<=innerWidth+1")
    click("全部类型")
    assert "确认清理" not in host.inner_text()
    click("预览清理")
    click("取消")
    assert not any(post["op"] == "clear" for post in posts)
    click("预览清理")
    click("确认清理 1 条")
    host.get_by_text("已清理 WorkBuddy 的 1 条本机会话。").wait_for()
    host.get_by_text("管理记录").wait_for()
    assert posts[-2]["confirmation"] and posts[-2]["op"] == "clear"
    assert fixture.post("history")["items"][0]["id"] == saved
    head.click()
    assert not host.inner_text()

    # Exercise the real preference sheet without launching an agent or sending any request.
    source = (FRONT/"workbuddy-manager.html").read_text(encoding="utf-8")
    body = re.search(r"<body[^>]*>(.*)</body>", source, re.S)[1]
    page.set_content(re.sub(r"<script.*?</script>", "", body, flags=re.S))
    page.evaluate("""() => {
      document.body.dataset.agent = 'codex';
      window.StellaWorkBuddy = {expireResults(){}, icon:()=>document.createElement('span'), node:(tag,text='',cls='')=>{
        const n=document.createElement(tag);n.className=cls;n.textContent=text;return n;
      }};
    }""")
    page.add_script_tag(path=FRONT/"apex-case-picker.js")
    page.add_script_tag(path=FRONT/"task-workspace.js")
    assert not errors, errors
    page.evaluate("StellaWorkBuddy.workspace.page('wb-quick-title','codex',true)")
    assert page.evaluate("StellaWorkBuddy.workspace.retention()") == "always"
    page.evaluate("document.getElementById('wb-keep').click()")
    page.get_by_text("仅本次临时使用",exact=True).evaluate("b=>b.click()")
    assert page.evaluate("StellaWorkBuddy.workspace.retention()") == ""
    page.evaluate("StellaWorkBuddy.workspace.sent('workbuddy')")
    assert page.evaluate("StellaWorkBuddy.workspace.retention()") == ""
    page.evaluate("StellaWorkBuddy.workspace.sent('codex')")
    assert page.evaluate("StellaWorkBuddy.workspace.retention()") == "always"
    for value in ("", "7", "30"):
        page.evaluate("v => localStorage.setItem('stella.tasks.codex.keep', JSON.stringify(v))",value)
        assert page.evaluate("StellaWorkBuddy.workspace.retention()") == value
    assert not errors, errors


if __name__ == "__main__":
    assert os.getenv("STELLA_RUN_BROWSER_TESTS") == "1"
    fixture = HandoffTests()
    try:
        fixture.setUp()
        with sync_playwright() as driver, driver.chromium.launch(headless=True) as browser:
            check(browser.new_page(reduced_motion="reduce"), fixture)
        print("Task storage and retention preferences OK")
    finally:
        fixture.doCleanups()

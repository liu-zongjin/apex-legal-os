"""Simulate the official wizard's party watcher. All requests are intercepted."""
import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path

from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.court_filing_ocr import watch_execution_pages


URL = ("https://zxfw.court.gov.cn/zxfw/index.html#/pagesWsla/common/wsla/index?"
       "step=2&layyid=fixture&ajlx=1501_000001-1002&fyid=100")
REASON = "事实与理由第一段。\n\n" + "完整的履行经过及计算依据。" * 48 + "结尾。"
REQUEST = "申请执行示例事项。"
TEMPLATE = ("因申请执行人甲与被执行人乙一案，由示例法院作出的法律文书已发生法律效力。"
            "被执行人未履行/未全部履行生效法律文书确定的给付义务，特向你院申请强制执行。")
WIZARD = """<!doctype html><meta charset="utf-8">
<div id="parties"></div>
<div class="uni-forms-item fd-com-one-row">
  <span class="fd-zxyj-tip">系统已根据您填写的内容自动生成执行理由，请您编辑修改</span>
  <textarea id="reason" maxlength="1000"></textarea>
</div>
<div class="uni-forms-item"><textarea id="request"></textarea></div>
<button>下一步</button>
<script>
window.model = {events: 0, clicks: 0};
document.querySelector('#reason').oninput = e => {model.reason=e.target.value; model.events++};
document.querySelector('button').onclick = () => model.clicks++;
</script>"""


async def run():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE automated_filing_jobs(status TEXT,facts_json TEXT)")
    db.execute("INSERT INTO automated_filing_jobs VALUES('execution_complete',?)", (json.dumps({
        "execution_reason": REASON, "request": REQUEST, "execution_run": {
            "account_id": "fixture-account", "draft_id": "fixture", "phase": "complete", "court_id": "100"}
    }),))
    logs, requests = [], []

    async def intercept(route):
        requests.append(route.request.method)
        await route.fulfill(content_type="text/html", body=WIZARD)

    async def show(page, *, text=TEMPLATE, saved=REASON, draft="fixture", live_request=REQUEST):
        await page.evaluate("""args => {
            const [text, saved, draft, request, live] = args;
            sessionStorage.setItem('layyInfo', JSON.stringify({
                layy:{id:draft, fyid:'100', ajlx:'1501_000001-1002', ajlb:'zx', zt:'11800007-100'},
                zxyjs:[{zxyjzw:saved, zxqq:request}]
            }));
            document.querySelector('#reason').value=text;
            document.querySelector('#request').value=live;
            document.querySelector('#parties').textContent+='当事人';
        }""", [text, saved, draft, REQUEST, live_request])

    async with async_playwright() as pw:
        executable = os.environ.get("STELLA_TEST_CHROMIUM")
        browser = await pw.chromium.launch(headless=True, **({"executable_path": executable} if executable else {}))
        context = await browser.new_context(service_workers="block")
        await context.route("**/*", intercept)
        page = await context.new_page()
        await watch_execution_pages(context, lambda: db, lambda: "fixture-account", lambda *args: logs.append(args))
        for tab in (page, await context.new_page()):
            tab.set_default_timeout(4000)
            tab.on("pageerror", lambda error: logs.append(str(error)))
            if tab is page:
                await tab.goto(URL.split("#")[0])
                await tab.evaluate("hash => location.hash=hash", URL.split("#")[1])
            else:
                await tab.goto(URL)
            await tab.wait_for_function("() => !!window[Symbol.for('stella.executionReason')]")
            for mismatch in (dict(draft="other"), dict(saved="不同草稿正文"), dict(live_request="不同请求"),
                             dict(text="律师已写入其他内容")):
                await show(tab, **mismatch)
                await tab.wait_for_timeout(90)
                assert await tab.evaluate("model.events") == 0
            # A Vue watcher can assign only the value property (no DOM mutation).
            await show(tab, text=REASON)
            await tab.wait_for_timeout(100)
            await tab.evaluate("text => document.querySelector('#reason').value=text", TEMPLATE)
            await tab.wait_for_function("() => model.events === 1")
            assert await tab.locator("#reason").input_value() == REASON
            assert await tab.evaluate("model.reason") == REASON
            assert await tab.locator("#request").input_value() == REQUEST
            await show(tab, text=TEMPLATE[1:])
            await tab.wait_for_function("() => model.events === 2")
            await tab.locator("#reason").fill("律师的本次修改")
            await tab.evaluate("document.querySelector('#parties').textContent='更新当事人'")
            await tab.wait_for_timeout(90)
            assert await tab.locator("#reason").input_value() == "律师的本次修改"
            await show(tab)
            await tab.wait_for_timeout(250)
            assert await tab.locator("#reason").input_value() == TEMPLATE
            assert await tab.evaluate("model.clicks") == 0
            await tab.close()
        await browser.close()
    db.close()
    assert not logs, logs
    assert requests and set(requests) == {"GET"}, requests
    print("PASS: same-tab and new-tab execution reason recovery, request and manual edits preserved")


if __name__ == "__main__" and os.getenv("STELLA_RUN_BROWSER_TESTS") == "1":
    asyncio.run(run())

"""Exercise a saved Word result through an isolated task center and mock agent."""
import os
from pathlib import Path
import time
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from tests.codex_tasks_ui import FRONT, server_for
from tests.test_pleading_rewrite import EmbeddedRewriteTests, options


def check(browser, test, engine):
    origin = test.fixture.origin
    test.headers.update({"Origin":origin, "X-Stella-Codex-Mode":"isolated", "X-Stella-Materials":"originals-v1"})
    test.grant(cases=True)
    _, first = test.run_task(dict(items=[dict(kind="complaint")], identity="原告", stage="一审", local_save=True),
                             dict(documents=[dict(kind="complaint", text="请求支付合同余款。")]),
                             answer="已交回民事起诉状初稿。")
    original = test.key
    key = test.post("details")["saved_id"]
    _, second = test.run_task(options(first, "complaint"), dict(edits=[
        dict(paragraph=2, old="合同余款", new="剩余货款及利息")]))
    with patch("backend.workbuddy_tasks.time.monotonic", return_value=time.monotonic()+7201):
        test.post("details", 404, id=original)
    page = browser.new_page(viewport={"width":1540,"height":830}, reduced_motion="reduce", service_workers="block")
    page.set_default_timeout(8000)
    errors=[]
    page.on("pageerror",lambda error: errors.append(str(error)))
    def route(request):
        url = request.request.url
        path = urlsplit(url).path
        if not url.startswith(origin+"/"):
            return request.abort()
        if path=="/workbuddy-manager":
            return request.fulfill(path=FRONT/"workbuddy-manager.html")
        if path.startswith("/static/"):
            asset = (FRONT/path[8:]).resolve()
            return request.fulfill(path=asset) if FRONT in asset.parents and asset.is_file() else request.abort()
        if path=="/api/ai-task-center" or path.startswith(("/api/codex/","/api/workbuddy/")):
            return request.continue_()
        return request.fulfill(json={"items":[],"groups":[]})
    page.route("**/*",route)
    el=page.locator
    try:
        page.goto(origin+"/workbuddy-manager")
        recent=el('#wb-journal .wb-record-toggle')
        recent.first.wait_for()
        assert recent.count()==1 and recent.get_attribute("data-id")!=key
        recent.click()
        el('#wb-journal .cx-turn-output[data-turn="0"] .pl-version-trigger').filter(has_text="版本 2").wait_for()
        el("#wb-all-conversations").click()
        el(f'#wb-journal .wb-record-toggle[data-id="{key}"]').click()
        old=el("#wb-saved-"+key)
        old.locator(".pl-quote button").filter(has_text="版本 1").wait_for()
        old.locator('.cx-turn-output[data-turn="0"] .pl-version-trigger').click()
        old.locator(".pl-version-choice .cx-option").filter(has_text="版本 2").click()
        old.locator(".pl-quote button").filter(has_text="版本 2").wait_for()
        question=old.locator(".wb-history-reply textarea")
        question.fill("你起草的这篇起诉状有多少个字？")
        saved_toggle=el(f'#wb-journal .wb-record-toggle[data-id="{key}"]')
        saved_toggle.click()
        saved_toggle.click()
        assert question.input_value()=="你起草的这篇起诉状有多少个字？"
        old.locator(".pl-quote button").filter(has_text="版本 2").wait_for()
        assert old.locator(".pl-version-trigger").inner_text()=="版本 2"
        with page.expect_response("**/tasks/continue") as sent:
            question.press("Enter")
        assert sent.value.ok, sent.value.text()
        assert sent.value.request.post_data_json["draft_ref"]==dict(version_id=second["id"],kind="complaint")
        assert sent.value.json()["mode"]=="isolated"
        resumed=sent.value.json()["id"]
        detail=el("#wb-detail")
        detail.locator(".cx-lines").filter(has_text="收到补充问题").wait_for()
        detail.locator(".cx-user small").filter(has_text="版本 2 · 本机统计 17 字").wait_for()
        trigger=detail.locator(".pl-quote .wb-link")
        trigger.filter(has_text="版本 1").wait_for()
        def check_order(container):
            slot=container.locator('.cx-turn-output[data-turn="0"]')
            slot.locator(".pl-version-trigger").filter(has_text="版本 1").wait_for()
            assert container.locator(".pl-delivery").count()==1
            assert slot.evaluate("""s=>s.previousElementSibling.textContent.includes('已交回民事起诉状初稿') &&
                s.nextElementSibling.matches('.cx-user') && s.nextElementSibling.textContent.includes('有多少个字')""")
        check_order(detail)
        detail.locator(".pl-version-trigger").click()
        detail.locator(".pl-version-choice .cx-option").filter(has_text="版本 2").click()
        trigger.filter(has_text="版本 2").wait_for()
        assert "共 17 字" in test.server.params["input"][-1]["text"],test.server.params
        toggle=detail.locator(".wb-fullscreen")
        normal=detail.locator(".cx-chat").bounding_box()["width"]
        toggle.click()
        for width in (1540,960,390,1540):
            page.set_viewport_size({"width":width,"height":830})
            page.emulate_media(color_scheme="dark" if width==960 else "light")
            assert detail.evaluate("""d=>d.scrollWidth<=d.clientWidth+1 &&
                ['.cx-chat','.cx-lines','.pl-delivery','.cx-reply'].every(s=>{
                  const box=d.querySelector(s).getBoundingClientRect();
                  return box.left>=0 && box.left<=24 && innerWidth-box.right<=24 && box.right<=innerWidth+1;
                })"""), width
            if os.getenv("STELLA_UI_CAPTURE"):
                page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-draft-{width}.png"))
        wide=detail.locator(".cx-chat").bounding_box()["width"]
        assert wide>normal, (normal,wide)
        reply=detail.locator(".cx-reply textarea")
        reply.fill("起诉状的核心意见是什么？")
        detail.locator(".pl-version-trigger").click()
        detail.locator(".pl-version-choice .cx-option").filter(has_text="版本 1").click()
        trigger.filter(has_text="版本 1").wait_for()
        with page.expect_response("**/tasks/reply") as sent:
            reply.press("Enter")
        assert sent.value.ok, sent.value.text()
        assert sent.value.request.post_data_json["draft_ref"]["version_id"]==first["id"]
        detail.locator(".cx-user small").filter(has_text="版本 1 · 本机统计 14 字").wait_for()
        trigger.filter(has_text="版本 1").wait_for()
        reply.fill("只参考对话")
        trigger.click()
        detail.locator(".pl-quote .cx-option").filter(has_text="不引用文稿").click()
        toggle.click()
        detail.locator(".wb-history-back").click()
        el(f'#wb-journal .wb-record-toggle[data-id="{resumed}"]').click()
        trigger.filter(has_text="不引用文稿").wait_for()
        assert reply.input_value()=="只参考对话"
        with page.expect_response("**/tasks/reply") as sent:
            reply.press("Enter")
        assert sent.value.ok and "draft_ref" not in sent.value.request.post_data_json
        detail.locator(".cx-user").filter(has_text="只参考对话").wait_for()
        check_order(detail)
        detail.locator(".wb-history-back").click()
        el("#wb-history-filter").click()
        el("#wb-saved-only").click()
        el("#wb-history-filter").click()
        el(f'#wb-journal .wb-record-toggle[data-id="{key}"]').click()
        old.locator(".cx-user").filter(has_text="只参考对话").wait_for()
        check_order(old)
        labels=old.locator(".cx-user small").all_text_contents()
        assert len(labels)==2 and "版本 2" in labels[0] and "版本 1" in labels[1], labels
        if os.getenv("STELLA_UI_CAPTURE"):
            old.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-draft-turns.png"))
        # A missing revision must never cause the restored message to silently
        # cite the initial or latest file.
        question.fill("核对另存的第二版")
        old.locator(".pl-version-trigger").click()
        old.locator(".pl-version-choice .cx-option").filter(has_text="版本 2").click()
        old.locator(".pl-quote .wb-link").filter(has_text="版本 2").wait_for()
        saved_toggle.click()
        def missing_version(route):
            if route.request.post_data_json["version_id"]==second["id"]:
                return route.fulfill(status=409,json={"detail":"所选版本无法载入"})
            return route.fallback()
        page.route("**/pleading-load",missing_version)
        saved_toggle.click()
        old.locator(".wb-history-reply .pl-warning").filter(has_text="已取消引用").wait_for()
        old.locator(".pl-quote .wb-link").filter(has_text="不引用文稿").wait_for()
        assert question.input_value()=="核对另存的第二版"
        assert old.locator(".wb-history-reply").evaluate("e=>e.quoteFields()")=={}
        old.locator(".pl-quote .wb-link").click()
        old.locator(".pl-quote .cx-option").filter(has_text="版本 1").click()
        assert not old.locator(".wb-history-reply .pl-warning").count()
        assert old.locator(".wb-history-reply").evaluate("e=>e.quoteFields()").get("draft_ref",{}).get("version_id")==first["id"]
        assert not errors,errors
        print(engine, "draft chat widths", normal, wide, "version and opt-out checks passed")
    except Exception:
        print(errors, page.locator("body").inner_text()[-600:])
        raise
    finally:
        page.close()


if __name__=="__main__":
    assert os.getenv("STELLA_RUN_BROWSER_TESTS")=="1"
    with sync_playwright() as playwright:
        for engine in ("chromium","webkit"):
            executable = os.environ.get("STELLA_TEST_BROWSER_PATH") if engine=="webkit" else None
            if executable:
                assert Path(executable).resolve().name=="pw_run.sh"
            test=EmbeddedRewriteTests()
            test.setUp()
            try:
                with server_for(test.fixture), getattr(playwright,engine).launch(headless=True,executable_path=executable) as browser:
                    check(browser,test,engine)
            finally:
                test.doCleanups()

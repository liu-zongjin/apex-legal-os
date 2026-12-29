"""Opt-in document font-size checks with a synthetic local DOCX and no network access."""
import argparse
from io import BytesIO
import os
from pathlib import Path

from docx import Document
from playwright.sync_api import expect, sync_playwright

from tests.article_word_editor_ui import FRAME, ORIGIN, serve
from tests.document_editor_ui import INDENTED, LOCAL_TEXT, layout_sample


def check_size(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block", reduced_motion="reduce")
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: serve(route, None, None))
    page.route(ORIGIN + "/workbuddy-manager", lambda route: route.fulfill(content_type="text/html", body="""
      <input type=file>
      <script>document.querySelector('input').onchange = async event => {
        const {openEditor} = await import('/static/document-editor-host.js');
        openEditor({file:event.target.files[0]});
      }</script>"""))
    page.goto(ORIGIN + "/workbuddy-manager")
    page.locator("input").set_input_files({
        "name": "匿名字号核对.docx", "buffer": layout_sample(),
        "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    })
    editor = page.frame_locator(FRAME).locator
    runs = editor(".docx-page").first.locator(".layout-run-text")
    first = runs.filter(has_text=LOCAL_TEXT).first
    selected = runs.filter(has_text=INDENTED).first
    size = editor(".stella-size input").first
    menu = editor(".stella-size-menu")
    def reject_invalid_click():
        size.fill("0")
        editor("#save").click()
        expect(size).to_be_focused()
        expect(size).to_have_value("0")
        expect(editor("#status")).to_contain_text("修正字号")
        expect(editor("#version")).to_have_text("初始副本")

    selected.click()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    expect(size).to_have_value("四号")
    size.click()
    expect(menu.locator("[data-size-name]")).to_have_count(16)
    expect(menu.locator('[aria-selected="true"]')).to_contain_text("四号")
    reject_invalid_click()
    size.press("Escape")
    size.click()
    light = menu.evaluate("m=>getComputedStyle(m).backgroundColor")
    menu.locator('[data-size-name="小四"]').click()
    expect(size).to_have_value("小四")
    expect(editor("#text-size")).to_have_text("小四 · 12 磅")
    for value, display, points in (("四号", "四号", 14), ("小四", "小四", 12), ("14", "四号", 14),
                                   ("10.5", "五号", 10.5), ("１４ 磅", "四号", 14), ("１０．５pt", "五号", 10.5)):
        size.click()
        size.fill(value)
        size.press("Enter")
        expect(size).to_have_value(display)
        expect(editor("#text-size")).to_have_text(f"{display} · {points} 磅")
        rendered = selected.evaluate("el=>parseFloat(getComputedStyle(el).fontSize)")
        assert abs(rendered - points * 96 / 72) < 0.01, (value, rendered)

    # A click on a different run must read its own size without changing either run.
    first.click()
    expect(size).to_have_value("四号")
    selected.click()
    expect(size).to_have_value("五号")
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    size.click()
    size.fill("48")
    size.press("Enter")
    expect(size).to_have_value("48")
    editor("html").evaluate("el=>el.classList.add('dark-mode')")
    expect(editor(".docx-editor.dark")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 730})
    more = editor(".docx-toolbar__more-trigger").first
    expect(size).to_be_hidden()
    more.click()
    size.click()
    expect(menu).to_be_visible()
    expect(menu.locator('[aria-selected="true"]')).to_be_in_viewport()
    assert menu.evaluate("m=>getComputedStyle(m).backgroundColor") != light
    rect = menu.bounding_box()
    assert 0 <= rect["x"] <= 390 - rect["width"] and 0 <= rect["y"] <= 730 - rect["height"], rect
    reject_invalid_click()
    expect(size).to_have_attribute("aria-invalid", "true")
    expect(menu.get_by_role("status")).to_be_in_viewport()
    size.press("Escape")
    expect(size).to_have_value("48")
    size.click()
    menu.locator('[data-size-name="四号"]').click()
    expect(size).to_have_value("四号")
    size.click()
    size.press("ArrowDown")
    size.press("Enter")
    expect(size).to_have_value("小四")
    size.click()
    size.fill("10.5")
    size.press("Control+s")
    expect(editor("#version")).to_have_text("暂存 1")
    raw = page.locator(FRAME).evaluate("""async frame => {
      const host = frame.stellaDocument;
      return Array.from((await host.read((await host.versions())[0])).bytes);
    }""")
    paragraphs = Document(BytesIO(bytes(raw))).paragraphs
    assert paragraphs[0].runs[0].font.size.pt == 14
    assert paragraphs[1].runs[0].font.size.pt == 10.5
    assert not errors, errors
    if browser.browser_type.name == "webkit":
        # WebKit can hang in context.close() with an intercepted editor iframe.
        # Release the fixture and let browser.close() dispose of this context.
        page.locator(FRAME).evaluate("frame => frame.remove()")
        page.unroute_all(behavior="wait")
        page.goto("about:blank")
    else:
        page.context.close()


if __name__ == "__main__":
    if os.environ.get("STELLA_RUN_BROWSER_TESTS") != "1":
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
            check_size(browser)
        finally:
            browser.close()
    print(engine, "document font size passed")

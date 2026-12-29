"""Isolated checks of the shared focus treatment in the workspace and its frames."""
import os
from pathlib import Path
import unittest
from urllib.parse import urlsplit


FRONT = Path(__file__).resolve().parents[1] / "frontend"


@unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated browser test")
class RestoredFocusTests(unittest.TestCase):
    def test_passive_regions_keyboard_navigation_and_controls(self):
        from playwright.sync_api import sync_playwright
        engine = os.getenv("WB_ENGINE", "chromium")
        self.assertIn(engine, ("chromium", "webkit"))
        executable = os.getenv("STELLA_TEST_BROWSER_PATH") if engine == "webkit" else None
        if executable:
            self.assertEqual(Path(executable).resolve().name, "pw_run.sh")
        origin = "http://focus.test"
        assets = {"color-theme.js", "apex-design-tokens.css", "style.min.css", "workbuddy-settings.css"}
        head = """<!doctype html><meta charset="UTF-8">
            <link rel="stylesheet" href="/apex-design-tokens.css">
            <link rel="stylesheet" href="/style.min.css">
            <link rel="stylesheet" href="/workbuddy-settings.css">"""
        pages = {
            "/": head + """
                <script data-accent-only src="/color-theme.js"></script>
                <div class="tab-article-detail">
                  <div class="tab-article-body" role="region" tabindex="0">文章正文</div>
                </div>
                <div class="mn-workspace"><div class="mn-scroll" tabindex="0">笔记</div></div>
                <iframe title="任务中心" src="/child"></iframe>""",
            "/child": head + """
                <script src="/color-theme.js"></script>
                <div class="workbuddy-panel">
                  <h2 tabindex="-1">任务与历史</h2>
                  <section id="wb-detail" tabindex="-1" aria-label="任务详情">
                    <button>全屏对话</button>
                    <div role="button" tabindex="-1">菜单</div>
                    <div role="region" tabindex="0">对话</div>
                    <div aria-invalid="true" tabindex="-1">需核对</div>
                    <textarea aria-label="输入"></textarea>
                  </section>
                </div>""",
        }

        def serve(route):
            path = urlsplit(route.request.url).path
            if path in pages:
                return route.fulfill(content_type="text/html", body=pages[path])
            if path[1:] in assets:
                return route.fulfill(path=FRONT / path[1:])
            return route.abort()

        def outline(item):
            return item.evaluate("""e => {
                if(e.ownerDocument.activeElement!==e) throw Error('focus lost');
                const css=getComputedStyle(e);
                return css.outlineStyle!=='none' && parseFloat(css.outlineWidth)>0;
            }""")

        with sync_playwright() as driver:
            browser = getattr(driver, engine).launch(headless=True, executable_path=executable)
            try:
                page = browser.new_page(reduced_motion="reduce")
                page.set_default_timeout(4000)
                page.route("**/*", serve)
                page.goto(origin)
                frame = page.frame_locator("iframe")
                for mode in ("light", "dark"):
                    page.emulate_media(color_scheme=mode)
                    page.reload()
                    for target in (page.locator(".tab-article-body"), page.locator(".mn-scroll"),
                                   frame.locator("h2"), frame.locator("#wb-detail"), frame.locator("[role=region]")):
                        target.focus()
                        self.assertFalse(outline(target), (engine, mode, target))
                    for selector in ("button", "[role=button]", "[aria-invalid]", "textarea"):
                        target = frame.locator(selector)
                        target.focus()
                        self.assertTrue(outline(target), (engine, mode, selector))
                    page.keyboard.press("Escape")
                    frame.locator("#wb-detail").focus()
                    self.assertTrue(outline(frame.locator("#wb-detail")))
                    page.keyboard.press("Tab")
                    self.assertTrue(outline(frame.locator("button")))
                    frame.locator("button").click()
                    frame.locator("h2").focus()
                    self.assertFalse(outline(frame.locator("h2")))
                    page.locator(".tab-article-body").focus()
                    page.keyboard.press("Tab")
                    self.assertTrue(outline(page.locator(".mn-scroll")))
            finally:
                browser.close()

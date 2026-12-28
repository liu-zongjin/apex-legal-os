"""Exercise PDF reader layers with only in-memory pages and bundled Playwright."""
import argparse
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "http://reader.test/"
PAGES = "".join(
    f'<figure class="pdf-page"><img class="pdf-page-image" '
    f'src="/api/article-pdf/fixture/page-{page:03d}.jpg"></figure>'
    for page in range(1, 13)
)


def serve(route):
    if route.request.url == ORIGIN:
        return route.fulfill(content_type="text/html", body=(
            '<main class="tab-article-body" style="width:600px;height:480px;overflow:auto;padding:0">'
            f'<div id="reader"><div class="pdf-page-gallery">{PAGES}</div></div></main>'
        ))
    if route.request.url.startswith(ORIGIN + "api/article-pdf/"):
        return route.fulfill(content_type="image/svg+xml",
                             body='<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="1600"/>')
    return route.abort()


def check(page):
    page.route("**/*", serve)
    page.goto(ORIGIN)
    page.add_style_tag(content="* { box-sizing:border-box }")
    for name in ("article-reader", "reader-notes-and-dialogs"):
        page.add_style_tag(path=FRONTEND / f"styles/workspace/{name}.css")
    for name in ("article-rendering", "reader-format-and-notes"):
        page.add_script_tag(path=FRONTEND / f"app-source/{name}.js")
    page.add_script_tag(content=r"""
      const root = document.getElementById('reader'), scroller = root.parentElement;
      let active = 0, peak = 0, requests = 0, clicked = 0;
      window.fetch = async url => {
        requests++;
        peak = Math.max(peak, ++active);
        const page = Number(url.match(/page-(\d+)/)[1]);
        await new Promise(done => setTimeout(done, 10));
        active--;
        return {ok: page !== 3, status:404, json: () => ({width:1200, height:1600,
          words:[[120,200,480,240,'页' + page + '示例'],[600,400,680,440,'AB'],[680,400,760,440,'CD']]})};
      };
      const last = root.querySelector('figure:last-child');
      function aligned() {
        const word = last.querySelector('[data-pdf-word]'), img = last.querySelector('img');
        const box = word.getBoundingClientRect(), image = img.getBoundingClientRect();
        const near = (x,y) => Math.abs(x-y)<0.2;
        const anchor = word.querySelector('.note-anchor'), badge = last.querySelector('.pdf-text-badge');
        return near(box.left-image.left, image.width/10-3) && near(box.top-image.top, image.height/8-3) &&
          near(box.width, image.width*.3) && near(parseFloat(getComputedStyle(word).fontSize), image.width/30) &&
          anchor && badge && parseFloat(badge.style.left) === word.offsetLeft + anchor.offsetLeft + anchor.offsetWidth;
      }
    """)
    assert page.evaluate("""async () => {
        enhancePdfPageGalleries(root);
        const immediate = root.querySelectorAll('.pdf-page-note-btn').length;
        await root.pdfLayersReady;
        applyArticleNoteAnchors(root, [
          {id:12,selected_text:'页12示例'}, {id:13,selection_anchor:{version:2,pdf_page:12}}
        ], {onClickNote: id => { clicked = id; }});
        last.scrollIntoView();
        return [immediate, requests, peak, root.querySelectorAll('.pdf-page-text-layer').length,
          last.querySelector('.pdf-page-text-layer').textContent.includes('AB CD')];
    }""") == [12, 12, 6, 11, True]
    page.wait_for_function("aligned()")
    page.evaluate("scroller.style.width = '420px'")
    page.wait_for_function("aligned()")
    assert page.evaluate("""async () => {
        const frame = window.requestAnimationFrame.bind(window);
        let retries = 0;
        window.requestAnimationFrame = fn => { retries++; return frame(fn); };
        scroller.style.display = 'none';
        window.dispatchEvent(new Event('resize'));
        for (let i = 0; i < 4; i++) await new Promise(frame);
        window.requestAnimationFrame = frame;
        scroller.style.width = '660px';
        scroller.style.display = '';
        last.scrollIntoView();
        return retries;
    }""") == 0
    page.wait_for_function("aligned()")
    assert page.evaluate("""() => {
        const selection = getSelection();
        selection.selectAllChildren(last.querySelector('.note-anchor'));
        const quote = selection.toString();
        last.querySelector('.pdf-text-badge').click();
        const first = clicked;
        last.querySelector('.pdf-page-note-badge').click();
        return [quote, first, clicked];
    }""") == ["页12示例", 12, 13]
    assert page.evaluate("""async () => {
        requests = 0;
        root.querySelectorAll('.pdf-page-text-layer').forEach(layer => layer.remove());
        const done = enhancePdfPageGalleries(root);
        root.remove();
        await done;
        return [requests, root.querySelectorAll('.pdf-page-text-layer').length];
    }""") == [6, 0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    parser.add_argument("--webkit-path", type=Path)
    args = parser.parse_args()
    if os.getenv("STELLA_RUN_BROWSER_TESTS") != "1":
        parser.error("Set STELLA_RUN_BROWSER_TESTS=1 for this isolated browser check")
    if args.webkit_path and (args.browser != "webkit" or
                             not args.webkit_path.resolve().match("ms-playwright/webkit-*/pw_run.sh")):
        parser.error("--webkit-path requires the bundled WebKit launcher")
    with sync_playwright() as playwright:
        browser = (playwright.webkit.launch(headless=True, executable_path=args.webkit_path)
                   if args.browser == "webkit" else playwright.chromium.launch(headless=True))
        try:
            check(browser.new_page())
            print(f"{args.browser}: PDF page loading, selection, alignment, notes and close passed")
        finally:
            browser.close()

"""Opt-in checks for Stella's article reader and Word editor on a disposable SQLite library.

STELLA_RUN_BROWSER_TESTS=1 python -m tests.article_word_editor_ui [--browser webkit]
"""
import argparse
import mimetypes
import os
import re
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote, urlsplit

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from backend.document_preview_local import _check_snapshot
from tests.test_article_ai_layout import layout_fixture


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "http://127.0.0.1:17884"
FRAME = "iframe[data-stella-editor]"
FORMATS = ("bold", "highlight", "underline", "italic", "red")
PASSAGE = "供阅读页快捷标记使用。"
LINK = "https://example.invalid/original?id=1"
IMAGE = "/api/article-images/article-1-" + "a" * 32 + ".png"
IMPORTED = "匿名导入文章修订"
NEW = "空白文章修订"


def prepare_library(connect):
    with connect() as conn:
        conn.executescript("""
            ALTER TABLE articles ADD COLUMN source_type TEXT DEFAULT 'file';
            CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY, value_json TEXT, updated_at TEXT);
        """)
        conn.execute("UPDATE articles SET content=content||? WHERE id=1",
                     (f'<p>来源见<a href="{LINK}">原文</a>。</p><p>{PASSAGE}</p>'
                      f'<p><img src="{IMAGE}" alt="匿名示意图"></p>',))


def serve(route, client, connect):
    request = route.request
    # WebKit routes local blob images through the interceptor as well.
    if request.url.startswith("blob:" + ORIGIN + "/"):
        return route.continue_()
    if not request.url.startswith(ORIGIN + "/"):
        return route.abort()
    path = urlsplit(request.url).path
    if path == "/" or path.startswith("/static/"):
        file = FRONTEND / ("index.html" if path == "/" else path[len("/static/"):])
        if file.is_file() and FRONTEND in file.resolve().parents:
            return route.fulfill(path=file, content_type=mimetypes.guess_type(file)[0])
        return route.fulfill(status=404, body="")
    if path == IMAGE:
        png = BytesIO()
        Image.new("RGB", (48, 24), "green").save(png, format="PNG")
        return route.fulfill(body=png.getvalue(), content_type="image/png")
    if path == "/api/articles/blank" and request.method == "POST":
        title = request.post_data_json["title"]
        with connect() as conn:
            article_id = conn.execute("""
                INSERT INTO articles (title,content,source_type,domains,excluded_auto_domains,tags,created_at)
                VALUES (?,?,'manual','[]','[]','[]','2026-01-01')
            """, (title, '<p style="--manual-article-seed:0123456789abcdef0123456789abcdef"><br></p>')).lastrowid
        return route.fulfill(json=dict(success=True, id=article_id, title=title))
    if re.fullmatch(r"/api/(notes(?:/\d+)?|articles/[1-7](/(editor-layout|editor|content))?)", path):
        response = client.request(request.method, path, content=request.post_data_buffer,
                                  headers={"Content-Type": request.headers.get("content-type", "application/json")})
        return route.fulfill(status=response.status_code, body=response.content,
                             content_type=response.headers["content-type"])
    if path == "/api/document-editor/preview":
        # Capture the self-contained package without launching an office app.
        return route.fulfill(status=503, json={"detail": "模拟预览"})
    if path in ("/api/document-editor/word", "/api/document-editor/wps"):
        return route.fulfill(json={"ok": True})
    if path == "/api/document-editor/fonts":
        # The family has no CJK characters. A name heuristic alone would
        # update Latin text but leave the Chinese selection in its old face.
        return route.fulfill(json={"office_apps": ["word", "wps"], "fonts": [
            dict(i=10, family="ExampleSans", alias=["示例仿宋"], weight=400, localOnly=True)
        ]})
    if path == "/api/articles":
        return route.fulfill(json=dict(articles=[], total=0, page=1, page_size=20))
    return route.fulfill(json=[] if path in ("/api/domains", "/api/tag-categories") else {})


def reader_shortcuts(page):
    page.evaluate("openArticleInTab(1, '匿名排版示例')")
    tab = page.locator('.tab-page.active[data-article-id="1"]')
    paragraph = tab.locator(".tab-article-body-text p").filter(has_text=PASSAGE)
    paragraph.evaluate("""p => {
        const range = document.createRange();
        range.selectNodeContents(p);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
    }""")
    paragraph.dispatch_event("mouseup", {"button": 0})
    menu = page.locator(".reader-selection-menu")
    for mark in FORMATS:
        expect(menu.locator(f"[data-reader-format={mark}]")).to_be_visible()
    with page.expect_response("**/api/articles/1/content") as saved:
        menu.locator("[data-reader-format=bold]").click()
    assert saved.value.ok
    page.wait_for_function("!_readerFormatSaving")
    expect(paragraph.locator("b,strong,[style*='font-weight']")).to_have_text(PASSAGE)
    return tab


def word_editor(page, title):
    editor = page.frame_locator(FRAME).locator
    expect(editor("#article-title")).to_have_value(title, timeout=12000)
    editor("#mount .docx-page").first.wait_for()
    expect(editor("#save")).to_be_enabled()
    expect(editor(".assist, #rewrite, #request, #ordinary")).to_have_count(0)
    expect(page.get_by_role("button", name="Word 编辑", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="保存正文", exact=True)).to_have_count(0)
    assert abs(editor("#mount").bounding_box()["width"] - page.locator(FRAME).bounding_box()["width"]) < 1
    return editor


def save_and_close(page, editor, article_id, title):
    editor("#article-title").fill(title)
    with page.expect_response(f"**/api/articles/{article_id}/editor") as saved:
        editor("#save").click()
    assert saved.value.request.method == "PUT" and saved.value.ok, saved.value.text()
    expect(editor("#dirty")).to_contain_text("已保存")
    editor("#close").click()
    expect(page.locator(FRAME)).to_have_count(0)
    expect(page.locator("#edit-body-modal")).to_be_hidden()
    tab = page.locator(f'.tab-page.active[data-article-id="{article_id}"]')
    expect(tab.locator(".tab-article-title")).to_have_text(title)
    return tab.locator(".tab-article-body-text")


def resize_picture(page, editor):
    pic = editor(".docx-page .docx-drawing-image").first
    pic.scroll_into_view_if_needed()
    rect = pic.bounding_box()
    assert rect["width"] == 48 and rect["height"] == 24
    page.mouse.click(rect["x"] + 24, rect["y"] + 12)
    handle = editor('.docx-image-selection-overlay__handle[aria-label="调整右下角大小"]')
    expect(handle).to_be_visible()
    corner = handle.bounding_box()
    x, y = corner["x"] + corner["width"] / 2, corner["y"] + corner["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 48, y + 24, steps=8)
    page.mouse.up()
    expect(pic).to_have_css("width", "96px")
    expect(pic).to_have_css("height", "48px")


def check_reading_marks(page, editor):
    # The reader must not undo the editor's protections on save and reopen.
    offsets = page.evaluate("""() => {
        const body = document.createElement('p');
        const note = {selected_text:'付款', selection_anchor:{
            start:1, end:3, prefix:'甲', suffix:'时，乙付款前', quote:'付款'
        }};
        return ['甲付款时，乙付款前', '甲已付清时，乙付款前', '补充：甲收款时，乙付款前',
                '甲付款项，甲付款时，乙付款前'].map(text=>{
            body.textContent=text;
            return locateArticleNotes(body,[note]).entries[0].match?.startIndex ?? null;
        });
    }""")
    assert offsets == [1, None, None, 6]
    # A legacy cross-paragraph note precedes a note on only the SECOND
    # occurrence of a repeated phrase. Badge order must follow the text.
    badges = editor(".wr-note-layer button")
    expect(badges).to_have_count(2)
    expect(badges.first).to_have_attribute("data-note-key", "n2")
    expect(editor(".wr-note-mark")).to_have_count(3)
    badges.last.click()
    active = editor(".wr-note-card[data-active]")
    expect(active).to_contain_text("第二处的笔记")
    focus = editor(".wr-note-focus")
    expect(focus).to_have_count(1)
    # Measure against the rendered text, not just the card state.
    assert focus.evaluate("""mark=>{
        const walker=document.createTreeWalker(document.querySelector('.docx-page-content'),NodeFilter.SHOW_TEXT);
        const hits=[];
        while(walker.nextNode()){
            const n=walker.currentNode;
            for(const match of n.data.matchAll(/重复条款。/g)){
                const r=document.createRange();
                r.setStart(n,match.index);r.setEnd(n,match.index+match[0].length);
                hits.push(r.getBoundingClientRect().left);
            }
        }
        return hits.length===2 && Math.abs(mark.getBoundingClientRect().left-hits[1])<3;
    }""")
    editor(".wr-note-card[data-note-key=n2] .wr-note-quote").click()
    expect(focus).to_have_count(2)
    expect(active).to_contain_text("跨段旧笔记")
    expect(badges.first).to_have_attribute("aria-pressed", "true")
    editor(".wr-note-tools [aria-label=下一条批注]").click()
    expect(active).to_contain_text("第二处的笔记")
    assert editor(".wh-home .wh-styles").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
    editor(".wr-rail .wr-heading button").click()
    expect(editor(".wr-note-focus")).to_have_count(0)
    expect(badges.first).to_be_visible()
    # The editor captures the pointer on WebKit. A text click must work
    # independently of the numbered button in the page margin.
    mark = editor(".wr-note-mark").first
    mark.scroll_into_view_if_needed()
    rect = mark.bounding_box()
    page.mouse.click(rect["x"] + 6, rect["y"] + rect["height"] / 2)
    expect(active).to_contain_text("跨段旧笔记")
    expect(focus).to_have_count(2)
    editor(".wr-rail .wr-heading button").click()
    expect(editor("#dirty")).to_have_text("已保存")
    with page.expect_download() as copy:
        editor("#download").click()
    with ZipFile(copy.value.path()) as package:
        document = ElementTree.fromstring(package.read("word/document.xml"))
        assert "wr-note" not in ElementTree.tostring(document, encoding="unicode")
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        text, quotes, starts = "", [], {}
        for node in document.iter():
            if node.tag == w + "commentRangeStart":
                starts[node.get(w + "id")] = len(text)
            elif node.tag == w + "commentRangeEnd":
                start = starts[node.get(w + "id")]
                quotes.append((start, text[start:]))
            elif node.tag == w + "t":
                text += node.text or ""
        assert [q for _, q in quotes] == ["本段被错误切开。", "重复条款。"], quotes
        assert quotes[-1][0] == text.rindex("重复条款。")


def check_imported(page, client):
    notes = client.get("/api/notes/1").json()
    tab = reader_shortcuts(page)
    # On a cold start, keep the loader cancellable until the document
    # module is ready. Its uninitialised toolbar should never be visible.
    pending = []
    page.route("**/static/document-editor/main.js", lambda route: pending.append(route), times=1)
    with page.expect_request("**/static/document-editor/main.js"):
        tab.locator(".article-edit-action").click()
    expect(page.locator(FRAME)).to_be_hidden()
    expect(page.locator("#format-toolbar")).to_be_hidden()
    page.locator(".article-word-loading button").click()
    expect(page.locator(FRAME)).to_have_count(0)
    pending[0].abort()
    tab.locator(".article-edit-action").click()
    editor = word_editor(page, "匿名排版示例")
    doc = editor("#mount .docx-page").first
    expect(doc).to_contain_text("原表格")
    check_reading_marks(page, editor)
    # Focusing the workspace must not remount the editor or dismiss a draft.
    frame = page.locator(FRAME)
    original = frame.bounding_box()
    editor(".wr-extra [aria-label=专注编辑]").click()
    expect(frame).to_have_attribute("data-editor-focus", "")
    rect = frame.bounding_box()
    assert abs(rect["x"]) < 1 and abs(rect["y"]) < 1, rect
    assert abs(rect["height"] - page.viewport_size["height"]) < 1, rect
    assert page.evaluate("document.elementFromPoint(5,5).matches('iframe[data-stella-editor]')")
    page.keyboard.press("Escape")
    expect(editor(".wr-extra [aria-label=专注编辑]")).to_be_visible()
    assert frame.bounding_box() == original
    editor(".wr-extra [aria-label=查找和替换]").click()
    query = editor(".wf-pane [aria-label=查找内容]")
    query.fill("重复条款。")
    expect(editor(".wf-summary")).to_contain_text("共 2 处")
    for key, index in (("Enter", 1), ("Enter", 2), ("Shift+Enter", 1)):
        query.press(key)
        expect(query).to_be_focused()
        expect(editor(".wf-summary")).to_contain_text(f"{index} / 2")
    query.press("Escape")
    expect(editor(".wr-found")).to_have_count(0)
    expect(editor("#wr-count")).to_have_text("已选 5 字")
    expect(editor(".wr-note-mark")).to_have_count(3)
    expect(editor("#dirty")).to_have_text("已保存")
    with page.expect_response("**/api/document-editor/preview") as proof:
        editor("#preview").click()
    _check_snapshot(proof.value.request.post_data_buffer)
    expect(editor("#status")).to_contain_text("模拟预览")
    # Changing the title alone must not mark knowledge claims for review, or
    # make a second editor overwrite a source page with its reader projection.
    previous = client.get("/api/articles/1").json()["content"]
    for app, name in (("word", "Microsoft Word"), ("wps", "WPS")):
        editor("#office").click()
        with page.expect_response("**/api/document-editor/" + app) as copy:
            editor("#shelf.office").get_by_text(f"用 {name} 核对", exact=True).click()
        assert copy.value.request.method == "POST"
        _check_snapshot(copy.value.request.post_data_buffer)
        expect(editor("#status")).to_contain_text("已请求 " + name)
    expect(editor("#dirty")).to_have_text("已保存")
    editor("#article-title").fill("只改标题")
    with page.expect_response("**/api/articles/1/editor") as renamed:
        # Try leaving before DOCX serialization has yielded to the host PUT.
        assert page.evaluate("""() => {
            const tab = tabState.activeTabId;
            document.querySelector('iframe[data-stella-editor]').contentDocument.querySelector('#save').click();
            document.getElementById('tab-bar-home-btn').click();
            return tab === tabState.activeTabId;
        }""")
    assert renamed.value.ok and renamed.value.request.post_data_json["content"] == previous
    expect(editor("#dirty")).to_contain_text("已保存")
    resize_picture(page, editor)
    doc.get_by_text("结语。").first.click()
    page.keyboard.insert_text("补充说明")
    expect(doc).to_contain_text("补充")
    editor("#article-title").fill("未保存的草稿")
    editor("#close").click()
    editor("#shelf").get_by_text("继续编辑", exact=True).click()
    expect(editor("#article-title")).to_have_value("未保存的草稿")
    expect(editor("#dirty")).to_contain_text("未保存")
    expect(doc).to_contain_text("补充")
    assert "补充" not in client.get("/api/articles/1").json()["content"]
    body = save_and_close(page, editor, 1, IMPORTED)
    expect(body).to_contain_text("补充")
    expect(body.locator("table td").first).to_contain_text("原表格")
    expect(body.locator(f'a[href="{LINK}"]')).to_have_text("原文")
    expect(body.locator('img[alt="匿名示意图"]')).to_have_attribute("src", IMAGE)
    expect(body.locator(".note-anchor[data-note-id='1']")).to_be_visible()
    assert client.get("/api/notes/1").json() == notes
    saved = client.get("/api/articles/1").json()
    assert "note-anchor" not in saved["content"] and saved["title"] == IMPORTED
    return saved["content"]


def check_blank(page):
    page.evaluate("openSubmitModal()")
    page.locator("#tab-blank").click()
    expect(page.locator("#submit-modal")).not_to_contain_text("普通编辑")
    page.locator("#blank-article-title").fill("新文章")
    page.locator("#btn-create-blank").click()
    editor = word_editor(page, "新文章")
    doc = editor("#mount .docx-page").first
    doc.click(position=dict(x=127, y=115))
    page.keyboard.insert_text("第一段。")
    page.keyboard.press("Enter")
    page.keyboard.insert_text("第二段的重点")
    expect(doc).to_contain_text("第二段的重点")
    page.keyboard.press("Shift+ArrowLeft")
    page.keyboard.press("Shift+ArrowLeft")
    expect(editor(".doc-quick-format")).to_be_visible()
    editor(".docx-toolbar__font-family-trigger").first.click()
    editor("#local-font-search").fill("示例仿宋")
    option = editor('#local-font-options [data-family="ExampleSans"]')
    expect(option.locator("span")).to_have_css("font-family", re.compile("ExampleSans"))
    option.click()
    expect(doc.get_by_text("重点", exact=True).first).to_have_css("font-family", re.compile("ExampleSans"))
    editor(".docx-toolbar__font-family-trigger").first.click()
    expect(option).to_have_attribute("aria-selected", "true")
    expect(editor("#local-font-search")).to_have_attribute("aria-activedescendant", option.get_attribute("id"))
    page.keyboard.press("Escape")
    size = editor(".docx-toolbar__font-size-input").first
    size.click()
    expect(editor(".stella-size-menu [data-size-name]")).to_have_count(16)
    expect(editor(".doc-quick-format")).to_be_hidden()
    size.fill("0")
    size.press("Control+s")
    expect(size).to_be_focused()
    expect(size).to_have_attribute("aria-invalid", "true")
    size.fill("13.5")
    with page.expect_response("**/api/articles/2/editor") as first_save:
        size.press("Meta+s" if page.evaluate("/Mac/.test(navigator.platform)") else "Control+s")
    assert first_save.value.ok and "13.5pt" in first_save.value.request.post_data_json["content"]
    expect(editor("#dirty")).to_have_text("已保存")
    expect(editor('.docx-pages[contenteditable="true"]')).to_be_focused()
    expect(size).to_have_value("13.5")
    size.click()
    editor('.stella-size-menu [data-size-name="三号"]').click()
    expect(size).to_have_value("三号")
    selected = doc.get_by_text("重点", exact=True).first
    rect = selected.bounding_box()
    # The macOS shell consults the host before dispatching a right click.
    assert not page.evaluate("([x,y])=>window.apexOpenSelectionMenuAtPoint(x/innerWidth,y/innerHeight)",
                             [rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2])
    selected.click(button="right")
    pop = editor(".article-context-menu")
    expect(pop).to_be_visible()
    expect(page.locator(".stella-page-context-menu")).to_have_count(0)
    expect(editor(".doc-quick-format")).to_be_hidden()
    for slot in ("edit.cut", "edit.copy", "edit.paste", "edit.selectAll", "paragraph.dialog",
                 "format.clear", "alignment.center"):
        expect(pop.locator(f'[data-slot="{slot}"]')).to_be_visible()
    pop.locator('[data-slot="text.bold"]').click()
    expect(pop).to_be_hidden()
    page.keyboard.press("Shift+F10")
    expect(pop).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowRight")
    expect(pop.locator('[data-slot="text.italic"]')).to_be_focused()
    page.keyboard.press("Enter")
    expect(pop).to_be_hidden()
    for mark in FORMATS:
        button = editor(f"[data-quick-format={mark}]")
        if mark not in ("bold", "italic"):
            button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
    expect(editor(".doc-quick-format")).to_be_visible()
    with page.expect_response("**/api/document-editor/preview") as proof:
        editor("#preview").click()
    with ZipFile(BytesIO(proof.value.request.post_data_buffer)) as archive:
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        runs = ElementTree.fromstring(archive.read("word/document.xml")).iter(w + "r")
        marked = next(r for r in runs if "重点" in "".join(r.itertext()))
        family = marked.find(f"{w}rPr/{w}rFonts")
        assert all(family.get(w + name) == "ExampleSans" for name in ("ascii", "hAnsi", "eastAsia"))
        assert marked.find(f"{w}rPr/{w}sz").get(w + "val") == "32"
    body = save_and_close(page, editor, 2, NEW)
    expect(body.locator("p")).to_have_text(["第一段。", "第二段的重点"])
    paragraph = body.locator("p").last
    expect(paragraph.locator('[style*="font-family"]')).to_have_text("重点")
    for selector in ("b,strong", "u", "i,em", "[style*='background-color']"):
        expect(paragraph.locator(selector)).to_have_text("重点")
    expect(paragraph.locator("[style*='background-color']")).to_have_css("color", "rgb(198, 40, 40)")
    page.locator('.tab-page.active[data-article-id="2"] .article-edit-action').click()
    editor = word_editor(page, NEW)
    marked = editor("#mount .docx-page").first.get_by_text("重点", exact=True).first
    expect(marked).to_have_css("font-family", re.compile("ExampleSans"))
    marked.click()
    page.keyboard.press("Shift+ArrowLeft")
    expect(editor(".doc-quick-format")).to_be_visible()
    for mark in FORMATS:
        expect(editor(f"[data-quick-format={mark}]")).to_have_attribute("aria-pressed", "true")
    editor("#close").click()
    expect(page.locator(FRAME)).to_have_count(0)


def check_unsupported(page, client, connect):
    html = "<table><tr><td>外层<table><tr><td>嵌套内容</td></tr></table></td></tr></table>"
    with connect() as conn:
        conn.execute("""
            INSERT INTO articles (id,title,content,source_type,domains,excluded_auto_domains,tags,created_at)
            VALUES (3,'复杂表格',?,'file','[]','[]','[]','2026-01-01')
        """, (html,))
    page.evaluate("openArticleInTab(3, '复杂表格')")
    page.route("**/api/document-editor/fonts", lambda r: r.fulfill(
        json={"fonts": [], "office_apps": ["wps"]}), times=1)
    page.locator('.tab-page.active[data-article-id="3"] .article-edit-action').click()
    editor = page.frame_locator(FRAME).locator
    expect(editor("#status")).to_contain_text("暂不支持编辑")
    expect(editor("#office")).to_have_text("用 WPS 核对")
    expect(editor("#office")).to_be_disabled()
    expect(editor("#status")).not_to_contain_text("普通编辑")
    expect(editor("#save")).to_be_disabled()
    editor("#close").click()
    expect(page.locator(FRAME)).to_have_count(0)
    expect(page.locator("#edit-body-modal")).to_be_hidden()
    expect(page.locator('.tab-page.active[data-article-id="3"] .tab-article-body-text')).to_contain_text("嵌套内容")
    assert client.get("/api/articles/3").json()["content"] == html


def check_detail_editor(page):
    # Standalone article details overlay the currently selected tab. The
    # editor must not forward tab shortcuts to the page behind that overlay.
    previous = page.evaluate("tabState.activeTabId")
    page.route("**/api/document-editor/fonts", lambda r: r.fulfill(
        json={"fonts": [], "office_apps": ["word"]}), times=1)
    page.evaluate("openDetail(1)")
    page.locator("#btn-edit-body").click()
    ed = word_editor(page, IMPORTED)
    expect(ed(".wr-note-layer button")).to_have_count(2)
    expect(ed(".wr-note-mark")).to_have_count(3)
    expect(ed("#office")).to_have_text("用 Word 核对")
    with page.expect_response("**/api/document-editor/word"):
        ed("#office").click()
    expect(ed("#shelf")).to_be_hidden()
    expect(page.locator("#detail-modal")).to_be_hidden()
    ed("#article-title").dispatch_event("keydown", {"ctrlKey": True, "key": "Tab", "bubbles": True})
    assert page.evaluate("tabState.activeTabId") == previous
    ed("#close").click()
    expect(page.locator(FRAME)).to_have_count(0)
    expect(page.locator("#detail-modal")).to_be_visible()
    expect(page.locator("#detail-title")).to_have_text(IMPORTED)
    page.evaluate("closeDetailModal()")


def check_article_view(page, ed):
    doc = ed("#mount .docx-page").first
    bar = ed("header.bar")
    width = doc.bounding_box()["width"]
    origin = bar.bounding_box()
    ruler = ed(".docx-ruler-frame").first.bounding_box()
    # Expanded Word ribbon occupies two rows. Collapsing it must reclaim the
    # original writing space without switching documents or losing the ruler.
    assert ruler["y"] - origin["y"] < 178
    ed('[aria-label="折叠功能区"]').click()
    expect(ed(".wr-panel")).to_have_count(0)
    assert ed(".docx-ruler-frame").first.bounding_box()["y"] - origin["y"] < 108
    ed('[aria-label="展开功能区"]').click()
    expect(ed(".wr-panel")).to_be_visible()
    ruler = ed(".docx-ruler-frame").first.bounding_box()
    expect(ed(".docx-toolbar__zoom:visible")).to_have_count(0)
    ed("#image-note").click()
    expect(ed("#retention")).to_be_visible()
    expect(ed("#retention")).to_contain_text("保留原图")
    note = ed("#retention").bounding_box()
    assert note["x"] <= ed("#image-note").bounding_box()["x"] < note["x"] + note["width"]
    assert ed(".docx-ruler-frame").first.bounding_box() == ruler
    page.keyboard.press("Escape")
    expect(ed("#retention")).to_be_hidden()

    viewport = ed(".docx-editor__scroll-container")
    vertical = ed(".docx-vertical-ruler")
    horizontal = ed(".docx-horizontal-ruler")
    tick = vertical.get_by_text("2", exact=True)
    viewport.evaluate("v=>v.scrollTop=0")
    assert abs(doc.bounding_box()["y"] - vertical.bounding_box()["y"]) < 1
    assert abs(doc.bounding_box()["x"] - horizontal.bounding_box()["x"]) < 1
    first_tick = tick.bounding_box()
    viewport.evaluate("v=>v.scrollTop=320")
    assert viewport.evaluate("v=>v.scrollTop") > 200
    assert tick.bounding_box() == first_tick
    # Both handles remain reachable when the sheet is taller than the window.
    fit_ruler = ed(".wr-ruler-side > button")
    fit_ruler.click()
    expect(ed(".docx-ruler-marker-bottomMargin")).to_be_in_viewport()
    assert doc.bounding_box()["width"] == width
    fit_ruler.click()
    assert tick.bounding_box() == first_tick
    viewport.evaluate("v=>v.scrollTop=0")

    def wheel(modifier, delta):
        return doc.evaluate("""(el,[key,deltaY])=>el.dispatchEvent(new WheelEvent('wheel',{
            bubbles:true,cancelable:true,clientX:680,clientY:430,[key]:true,deltaY
        }))""", [modifier, delta])

    assert bar.evaluate("""el=>['wheel','keydown','gesturestart'].every(type=>{
        const opts={bubbles:true,cancelable:true,ctrlKey:true,key:'=',deltaY:-80};
        const Ctor=type==='wheel'?WheelEvent:type==='keydown'?KeyboardEvent:Event;
        return !el.dispatchEvent(new Ctor(type,opts));
    })""")
    page.wait_for_timeout(160)
    expect(ed("#zoom-value")).to_have_text("100%")
    assert doc.bounding_box()["width"] == width
    assert wheel("shiftKey", 60)  # ordinary scrolling is not consumed
    assert not wheel("metaKey", -80)
    expect(ed("#zoom-value")).not_to_have_text("100%")
    assert doc.bounding_box()["width"] > width
    assert not wheel("ctrlKey", 80)
    expect(ed("#zoom-value")).to_have_text("100%")
    # WebKit's gesture scale is absolute relative to gesturestart.
    pinch = """async (el,scales)=>{
        function send(name,scale){
            const e = new Event(name,{bubbles:true,cancelable:true});
            Object.assign(e,{scale,clientX:680,clientY:430});
            el.dispatchEvent(e);
        }
        const frame = () => new Promise(requestAnimationFrame);
        const sizes = [];
        const start = el.getBoundingClientRect();
        const x = (680 - start.left) / start.width, y = (430 - start.top) / start.height;
        send('gesturestart',1);
        for (const scale of scales){
            send('gesturechange',scale);
            await frame();
            sizes.push([scale,el.getBoundingClientRect().width]);
        }
        const before = el.getBoundingClientRect();
        send('gestureend',scales.at(-1));
        await frame();
        const after = document.querySelector('#mount .docx-page').getBoundingClientRect();
        return {sizes,shift:Math.hypot(before.left-after.left,before.top-after.top),
            drift:Math.hypot(after.left + x*after.width - 680, after.top + y*after.height - 430)};
    }"""
    sample = doc.evaluate(pinch, [1.037, 1.142, 1.087, 1.5])
    for scale, actual in sample["sizes"]:
        assert abs(actual - width * scale) < 1, sample
    expect(ed("#zoom-value")).to_have_text("150%")
    assert abs(doc.bounding_box()["width"] - width * 1.5) < 1
    assert bar.bounding_box() == origin
    # Zoom back across the horizontal scrolling threshold. The final
    # rendered page should stay where the last preview frame left it.
    sample = doc.evaluate(pinch, [.96, .87, .78, 1 / 1.5])
    assert sample["shift"] < 2, sample
    expect(ed("#zoom-value")).to_have_text("100%")
    # Cross from the centered layout to a page wide enough to freely pan.
    sample = doc.evaluate(pinch, [1.2, 1.45, 1.6, 2, 2.5, 3])
    assert sample["drift"] < 2, sample
    expect(tick).to_be_in_viewport()
    assert abs(vertical.bounding_box()["height"] - doc.bounding_box()["height"]) < 1
    doc.evaluate(pinch, [1/3])
    doc.evaluate(pinch, [1.5])
    ed("#zoom-in").click()
    expect(ed("#zoom-value")).to_have_text("160%")
    ed("#zoom-out").click()
    expect(ed("#zoom-value")).to_have_text("150%")
    ed("#zoom-value").click()
    expect(ed("#zoom-value")).to_have_text("100%")

    # The insertion point is near the top, far from the viewport centre.
    # Enlarging around the centre would move this line above the ruler.
    line = doc.locator(".docx-page-content .docx-line").first
    line.click()
    line.evaluate("""el=>{
        const v = el.closest('.docx-editor__scroll-container');
        v.scrollTop += el.getBoundingClientRect().top - v.getBoundingClientRect().top - 24;
    }""")

    def line_center():
        rect = line.bounding_box()
        return rect["y"] + rect["height"] / 2

    anchor = line_center()
    ed("#zoom-in").click()
    expect(ed("#zoom-value")).to_have_text("110%")
    assert abs(line_center() - anchor) < 2
    ed("#zoom-value").click()
    expect(ed("#zoom-value")).to_have_text("100%")
    assert abs(line_center() - anchor) < 2
    ed("#zoom-fit").click()
    expect(ed("#zoom-fit")).to_have_attribute("aria-pressed", "true")
    original = page.viewport_size
    page.set_viewport_size(dict(width=960, height=720))
    expect(ed("#zoom-value")).not_to_have_text("100%")
    assert bar.evaluate("n=>n.scrollWidth <= n.clientWidth")
    ed("#article-more").click()
    expect(ed("#preview")).to_be_visible()
    expect(ed("#download")).to_be_visible()
    ed("#office").click()
    expect(ed("#shelf.office button")).to_have_text(["用 Microsoft Word 核对", "用 WPS 核对"])
    page.keyboard.press("Escape")
    expect(ed("#shelf")).to_be_hidden()
    expect(ed("#preview")).to_be_hidden()
    # Keyboard access and anchoring must survive the compact layout.
    more = ed("#article-more")
    expect(more).to_be_focused()
    more.press("ArrowDown")
    expect(ed("#preview")).to_be_focused()
    popup = ed("#article-actions").bounding_box()
    anchor_x = more.bounding_box()["x"] + more.bounding_box()["width"] / 2
    assert popup["x"] <= anchor_x <= popup["x"] + popup["width"]
    page.keyboard.press("ArrowUp")
    expect(ed("#download")).to_be_focused()
    page.keyboard.press("Escape")
    expect(more).to_be_focused()
    expect(ed("#preview")).to_be_hidden()
    page.set_viewport_size(original)
    expect(ed("#zoom-value")).to_have_text("100%")
    assert abs(line_center() - anchor) < 3
    expect(ed("#dirty")).to_have_text("已保存")


def check_editor_appearance(page, dark):
    # The toolbar, title and outline may be translucent. Composite their ancestor
    # backgrounds so that a transparent input over a mismatched bar also fails.
    page.wait_for_function("""dark => {
        const doc = document.querySelector('iframe[data-stella-editor]').contentDocument;
        const ctx = doc.createElement('canvas').getContext('2d');
        function paint(color) {
            ctx.fillStyle = color;
            ctx.fillRect(0,0,1,1);
        }
        function light() {
            const [r,g,b] = ctx.getImageData(0,0,1,1).data;
            return .2126*r + .7152*g + .0722*b > 128;
        }
        return ['#article-title','.docx-toolbar__font-family-trigger','.docx-nav__title'].every(selector=>{
            const node = [...doc.querySelectorAll(selector)].find(n=>n.offsetWidth);
            if (!node) return false;
            const backgrounds = [];
            for(let n=node; n; n=n.parentElement) backgrounds.push(doc.defaultView.getComputedStyle(n).backgroundColor);
            paint('white');
            backgrounds.reverse().forEach(paint);
            if (light() === dark) return false;
            paint(doc.defaultView.getComputedStyle(node).color);
            return light() === dark;
        });
    }""", arg=dark)


def check_statute_and_tabs(page, client, connect):
    title = "匿名示例管理办法"
    meta = "（2025年1月1日修正）"
    heading = "第一章　总则"
    content = (f'<p class="body-document-title">{title}</p><p class="body-document-meta">{meta}</p>'
               f'<p class="body-toc-heading">目录</p><p class="body-toc-entry">{heading}</p>'
               '<p class="body-toc-entry">第二章　附则</p>'
               f'<p class="body-heading">{heading}</p><p><strong>第一条</strong>　示例正文。</p>'
               '<p class="body-heading">第二章　附则</p><p>第二条　<span style="color:#365b80">其他事项。</span></p>'
               '<p><img src="https://example.invalid/original.png" alt="外部图片"></p>')
    with connect() as conn:
        conn.execute("""
            INSERT INTO articles (id,title,content,source_type,domains,excluded_auto_domains,tags,created_at)
            VALUES (4,?,?,'file','[]','[]','[]','2026-01-01')
        """, (title, content))
    page.evaluate("setThemeMode('light')")
    page.emulate_media(color_scheme="dark")
    page.evaluate("title => openArticleInTab(4, title)", title)
    page.locator('.tab-page.active[data-article-id="4"] .article-edit-action').click()
    tab_id = page.evaluate("tabState.activeTabId")
    ed = word_editor(page, title)
    check_editor_appearance(page, False)
    styles = page.locator("#body-editor p").evaluate_all("""ps=>ps.map(p=>{
        const s=getComputedStyle(p);
        return {color:s.color, size:parseFloat(s.fontSize), height:parseFloat(s.lineHeight),
            indent:parseFloat(s.textIndent), left:parseFloat(s.paddingLeft)}
    })""")
    frame = page.locator(FRAME)
    home = page.locator("#tab-bar-home-btn")
    assert frame.bounding_box()["y"] >= home.bounding_box()["y"] + home.bounding_box()["height"] - 1
    assert not home.evaluate("el=>!!el.closest('[inert]')")
    doc = ed("#mount .docx-page").first
    for text, index, position in [(title, 0, 0), (meta, 1, 0), ("目录", 2, 0), (heading, 3, 0), (heading, 5, 1)]:
        line = doc.locator(".docx-line").filter(has_text=text).nth(position)
        run = line.locator("span").first
        expect(run).to_have_css("color", styles[index]["color"])
        size = run.evaluate("n=>parseFloat(getComputedStyle(n).fontSize)")
        assert abs(size - styles[index]["size"]) < .4
        if index < 3:
            offset = line.evaluate("""el=>{
                const rects = [...el.querySelectorAll('span')].map(n=>n.getBoundingClientRect());
                const paper = el.closest('.docx-page').getBoundingClientRect();
                return (rects[0].left + rects.at(-1).right - paper.left - paper.right) / 2;
            }""")
            assert abs(offset) < 4, (text, offset)
    headings = ed(".docx-nav__heading")
    expect(headings).to_have_text([heading, "第二章　附则"])
    expect(ed("#paper-tools")).to_be_visible()
    expect(ed(".docx-ruler-frame")).to_have_count(0)
    ed("#rulers").click()
    expect(ed(".docx-ruler-frame")).to_be_visible()
    ruler = ed(".docx-ruler-frame").first.bounding_box()
    outline = ed(".docx-nav__title").bounding_box()
    assert ruler["y"] <= outline["y"] + outline["height"] / 2 <= ruler["y"] + ruler["height"]
    assert outline["x"] + outline["width"] < doc.bounding_box()["x"]
    check_article_view(page, ed)
    headings.last.click()
    page.keyboard.insert_text("修订")
    expect(headings.last).to_have_text("修订第二章　附则")
    expect(doc.locator(".docx-line").filter(has_text="第二章　附则").first).to_have_text("第二章　附则")
    ed('[aria-label="收起文档大纲"]').click()
    expect(headings.first).to_be_hidden()
    ed('[aria-label="打开文档大纲"]').click()
    expect(headings).to_have_count(2)
    with page.expect_response("**/api/document-editor/preview") as preview:
        ed("#preview").click()
    with ZipFile(BytesIO(preview.value.request.post_data_buffer)) as archive:
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        snapshot = ElementTree.fromstring(archive.read("word/document.xml"))
        paragraphs = snapshot.findall(f"{w}body/{w}p")
        def property_at(index, name, attr):
            return paragraphs[index].find(f"{w}pPr/{w}{name}").get(w + attr)
        assert property_at(0, "jc", "val") == property_at(1, "jc", "val") == "center"
        assert abs(int(property_at(3, "ind", "left")) - styles[3]["left"] * 15) <= 1
        assert abs(int(property_at(6, "ind", "firstLine")) - styles[6]["indent"] * 15) <= 1
        assert abs(int(property_at(6, "spacing", "line")) - styles[6]["height"] * 15) <= 1
    expect(ed("#save")).to_be_enabled()
    # Change Stella's explicit appearance with a pending edit and the OS in
    # the opposite mode. The Word snapshot must keep its original ink.
    page.emulate_media(color_scheme="light")
    page.evaluate("state.darkMode = true; applyTheme()")
    check_editor_appearance(page, True)
    expect(ed("#dirty")).to_contain_text("未保存")
    expect(headings.last).to_have_text("修订第二章　附则")
    with page.expect_download() as download:
        ed("#download").click()

    def colors(xml):
        return [c.get(w + "val").upper() for c in xml.iter(w + "color")]

    with ZipFile(download.value.path()) as archive:
        saved_colors = colors(ElementTree.fromstring(archive.read("word/document.xml")))
        assert saved_colors == colors(snapshot) and "365B80" in saved_colors
    page.evaluate("setThemeMode('light')")
    check_editor_appearance(page, False)
    expect(ed("#save")).to_be_enabled()
    doc.get_by_text(title, exact=True).first.click()
    page.keyboard.press("Shift+ArrowRight")
    ed("[data-quick-format=highlight]").click()
    ed("#article-title").fill("切换后保留的草稿")
    home.click()
    expect(frame).to_be_hidden()
    page.evaluate("id => switchTab(id)", tab_id)
    expect(frame).to_be_visible()
    expect(ed("#article-title")).to_have_value("切换后保留的草稿")
    page.evaluate("id => closeTab(id)", tab_id)
    expect(frame).to_be_visible()
    assert client.get("/api/articles/4").json()["content"] == content
    save_and_close(page, ed, 4, "已核对标题")
    saved = client.get("/api/articles/4").json()["content"]
    assert 'body-document-title' in saved and 'background-color' in saved and 'body-document-meta' in saved
    assert '<p class="body-heading">修订第二章　附则</p>' in saved
    assert 'https://example.invalid/original.png' in saved and 'data:image' not in saved
    assert 'font-family' not in saved and 'margin-left' not in saved

    # Starting the converter in night mode must also produce print colours.
    # Comparing each paragraph separately allows text runs split by highlighting.
    page.evaluate("state.darkMode = true; applyTheme()")
    page.locator('.tab-page.active[data-article-id="4"] .article-edit-action').click()
    reopened = word_editor(page, "已核对标题")
    check_editor_appearance(page, True)
    with page.expect_response("**/api/document-editor/preview") as dark_preview:
        reopened("#preview").click()
    with ZipFile(BytesIO(dark_preview.value.request.post_data_buffer)) as archive:
        night = ElementTree.fromstring(archive.read("word/document.xml"))
        assert [set(colors(p)) for p in night.findall(f"{w}body/{w}p")] == [set(colors(p)) for p in paragraphs]
    expect(reopened("#dirty")).to_have_text("已保存")
    reopened("#close").click()
    expect(page.locator(FRAME)).to_have_count(0)
    page.evaluate("setThemeMode('light')")


def check_web_images(page, client, connect):
    title = "网页图文"
    original = "https://mmbiz.qpic.cn/example/0?wx_fmt=png&wxfrom=1"
    direct = "https://static.example.invalid/diagram.jpg"
    proxy = ORIGIN + "/proxy/image?url="
    path = "/proxy/image?url=" + quote(original, safe="")
    html = ('<div class="body-web-import"><p>图片之前</p><p style="text-align:center;line-height:2em">'
            f'<img src="{path}" data-original="{original}" style="width:100%" alt="通报"></p>'
            '<p>图片之后</p><table><caption><div class="body-web-block"><p><span><br></span></p></div></caption>'
            '<tbody><tr><td style="border-style:none">附图</td><td style="border-style:none">'
            f'<p><img src="{direct}" alt="图示"></p></td></tr></tbody></table>'
            '<table><caption><div class="body-web-block"><p><strong>表一</strong></p><p>统计说明</p></div></caption>'
            '<tbody><tr><td>统计内容</td></tr></tbody></table></div>')
    with connect() as conn:
        conn.execute("""
            INSERT INTO articles (id,title,content,source_type,domains,excluded_auto_domains,tags,created_at)
            VALUES (5,?,?,'url','[]','[]','[]','2026-01-01')
        """, (title, html))

    def respond(route):
        source = route.request.url
        if source == ORIGIN + path:
            # The reader can still display this picture after going offline.
            if route.request.frame != page.main_frame:
                return route.abort()
            size, color, fmt = (864, 648), "red", "PNG"
        elif source == proxy + quote(direct, safe=""):
            size, color, fmt = (128, 40), "blue", "JPEG"
        else:
            return route.abort()
        stream = BytesIO()
        Image.new("RGB", size, color).save(stream, format=fmt)
        route.fulfill(body=stream.getvalue(), content_type="image/" + fmt.lower())

    page.route("**/proxy/image?*", respond)
    page.evaluate("title => openArticleInTab(5, title)", title)
    tab = page.locator('.tab-page.active[data-article-id="5"]')
    tab.locator('.tab-article-body-text img[alt="通报"]').evaluate("img => img.decode()")
    for attempt in range(2):
        tab.locator(".article-edit-action").click()
        ed = word_editor(page, title)
        expect(ed("#image-note")).to_be_hidden()
        pics = ed(".docx-page .docx-drawing-image")
        expect(pics).to_have_count(2)
        assert pics.evaluate_all("""els=>Promise.all(els.map(async el=>{
            await el.decode();return [el.naturalWidth, el.naturalHeight];
        }))""") == [[864, 648], [128, 40]]
        rect = pics.first.bounding_box()
        assert 400 < rect["width"] < 600 and abs(rect["height"] / rect["width"] - .75) < .01, rect
        before = ed(".docx-page .docx-line").filter(has_text="图片之前").first.bounding_box()
        after = ed(".docx-page .docx-line").filter(has_text="图片之后").first
        assert before["y"] + before["height"] <= rect["y"] + 1, (before, rect)
        assert rect["y"] + rect["height"] <= after.bounding_box()["y"] + 1, (rect, after.bounding_box())
        expect(pics.last).to_have_css("width", "128px")
        lines = ed(".docx-page .docx-line")
        expect(lines.filter(has_text="表一").first).to_be_visible()
        explanation = lines.filter(has_text="统计说明").first
        expect(explanation).to_be_visible()
        if attempt:
            expect(explanation).to_contain_text("修订")
            ed("#close").click()
            expect(page.locator(FRAME)).to_have_count(0)
            break
        with page.expect_response("**/api/document-editor/preview") as proof:
            ed("#preview").click()
        data = proof.value.request.post_data_buffer
        _check_snapshot(data)
        with ZipFile(BytesIO(data)) as archive:
            w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            tables = ElementTree.fromstring(archive.read("word/document.xml")).findall(f".//{w}tbl")
            assert [t.find(f"{w}tblPr/{w}tblBorders/{w}top").get(w + "val") for t in tables] == ["nil", "single"]
            media = [Image.open(BytesIO(archive.read(n))) for n in archive.namelist() if n.startswith("word/media/")]
            blue, red = sorted(im.getpixel((5, 5))[:3] for im in media)
            assert blue[2] > 245 and red[0] > 245 and max(*blue[:2], *red[1:]) < 10
        explanation.click()
        page.keyboard.press("Enter")
        ed("#save").click()
        expect(ed("#status")).to_contain_text("表题须与原表格相邻")
        assert client.get("/api/articles/5").json()["content"] == html
        ed('.docx-pages[contenteditable="true"]').press("Control+z")
        explanation.click()
        page.keyboard.press("End")
        page.keyboard.insert_text("修订")
        after.click()
        page.keyboard.press("End")
        page.keyboard.insert_text("补充")
        body = save_and_close(page, ed, 5, title)
        expect(body).to_contain_text("补充")
        expect(body.locator('img[alt="通报"]')).to_have_attribute("src", path)
        expect(body.locator('img[alt="通报"]')).to_have_attribute("data-original", original)
        expect(body.locator('img[alt="图示"]')).to_have_attribute("src", direct)
        expect(body.locator("table").first.locator("caption div p span br")).to_have_count(1)
        expect(body.locator("table").first.locator('td img[alt="图示"]')).to_have_count(1)
        expect(body.locator("table").last.locator("caption div p")).to_have_count(2)
        expect(body.locator("table").last.locator("caption p strong")).to_have_text("表一")
        expect(body.locator("table").last.locator("caption p").last).to_contain_text("修订")
        assert "data:image" not in client.get("/api/articles/5").json()["content"]
    page.unroute("**/proxy/image?*", respond)


def check_word_comments(page, client, connect):
    from backend import article_word
    from tests.test_article_word import comments

    original = comments()
    confirmed, _, _ = article_word.projections(article_word.checked(original))
    with connect() as conn:
        conn.execute("""INSERT INTO articles (id,title,content,source_type,domains,excluded_auto_domains,tags,created_at)
                     VALUES (6,'示例清单',?,'file','[]','[]','[]','2026-01-01')""", (confirmed,))
        article_word.store(conn, 6, original, confirmed, None, True)

    page.evaluate("openArticleInTab(6, '示例清单')")
    tab = page.locator('.tab-page.active[data-article-id="6"]')
    tab.locator(".article-edit-action").click()
    ed = word_editor(page, "示例清单")
    ed(".wr-pages").get_by_text("审阅", exact=True).click()
    ed(".wr-panel [title=批注]").click()
    expect(ed(".wr-rail article")).to_have_count(8)
    expect(ed(".wr-note-layer button")).to_have_count(8)
    assert client.get("/api/notes/6").json() == []
    ed(".wr-rail article").first.get_by_text("收录到我的笔记").click()
    expect(ed(".wr-rail").get_by_text("已收录", exact=True)).to_have_count(1)
    assert len(client.get("/api/notes/6").json()) == 1
    ed(".wr-rail").get_by_text("全部收录到我的笔记").click()
    expect(ed(".wr-rail").get_by_text("已收录", exact=True)).to_have_count(8)
    expect(ed(".wr-note-layer button")).to_have_count(8)
    assert len(client.get("/api/notes/6").json()) == 8
    ed(".wr-heading button").click()
    ed(".docx-page-content").get_by_text("材料第1项", exact=True).first.click()
    page.keyboard.press("Home")
    for _ in range(2):
        page.keyboard.press("Shift+ArrowRight")
    expect(ed("#wr-count")).to_have_text("已选 2 字")
    ed(".wr-panel [title=新建批注]").click()
    ed(".wr-rail textarea").fill("阅读页也应显")
    ed("#download").click()
    expect(ed("#status")).to_contain_text("先在侧栏提交或取消")
    expect(ed(".wr-rail textarea")).to_have_value("阅读页也应显")
    ed(".wr-extra [aria-label=查找和替换]").click()
    ed("dialog.wr-dialog").get_by_text("取消", exact=True).click()
    expect(ed(".wr-rail textarea")).to_be_focused()
    page.keyboard.insert_text("示")
    expect(ed(".wr-rail textarea")).to_have_value("阅读页也应显示")
    ed("#close").click()
    ed("#shelf").get_by_text("继续编辑", exact=True).click()
    expect(ed(".wr-rail textarea")).to_be_focused()
    ed(".wr-rail .wr-primary").click()
    expect(ed(".wr-rail article")).to_have_count(9)
    expect(ed(".wr-note-layer button:visible")).to_have_count(9)
    assert len(client.get("/api/notes/6").json()) == 9
    for selector, expected in [("#download", 9), (".wr-panel [title=无批注导出]", 0)]:
        with page.expect_download() as copy:
            ed(selector).click()
        with ZipFile(copy.value.path()) as z:
            if expected:
                entries = ElementTree.fromstring(z.read("word/comments.xml"))
                assert len(entries) == expected
                assert "阅读页也应显示" in "".join(entries.itertext())
            else:
                assert not any("comment" in n.lower() for n in z.namelist())
                assert b"commentRange" not in z.read("word/document.xml")
                assert b"relationships/comments" not in z.read("word/_rels/document.xml.rels")
    # A later edit of a collected note must not replace the original author's words.
    item = next(n for n in client.get("/api/notes/6").json() if n["content"] == "请核查材料第1项")
    assert client.put("/api/notes/" + str(item["id"]), json={"content": "我的核对记录"}).is_success
    ed(".wr-rail").get_by_text("刷新列表", exact=True).click()
    expect(ed(".wr-rail article")).to_have_count(10)
    personal = ed(".wr-rail article").filter(has_text="我的核对记录")
    personal.get_by_text("编辑笔记").click()
    ed(".wr-rail textarea").fill("我的核对记录已更新")
    ed(".wr-rail").get_by_text("新建批注", exact=True).click()
    expect(ed("dialog.wr-dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(ed(".wr-rail textarea")).to_be_focused()
    expect(ed(".wr-rail textarea")).to_have_value("我的核对记录已更新")
    ed(".wr-rail").get_by_text("保存", exact=True).click()
    expect(personal).to_contain_text("我的核对记录已更新")
    with page.expect_download() as copy:
        ed("#download").click()
    with ZipFile(copy.value.path()) as z:
        entries = ElementTree.fromstring(z.read("word/comments.xml"))
        assert len(entries) == 10
        for text in ("请核查材料第1项", "我的核对记录已更新"):
            assert text in "".join(entries.itertext())
    ed("#close").click()
    expect(page.locator(FRAME)).to_have_count(0)
    expect(tab).to_contain_text("阅读页也应显示")
    expect(tab).to_contain_text("我的核对记录已更新")
    assert len(client.get("/api/notes/6").json()) == 9


def check_reader_revisions(page, client, connect):
    title = "匿名合同条款"
    old = "原有的付款期限"
    content = f'<p>{old}须核对。</p><p><a href="{LINK}">来源地址</a><img src="{IMAGE}" alt="示意图"></p>'
    with connect() as conn:
        conn.execute("""INSERT INTO articles (id,title,content,source_type,domains,excluded_auto_domains,tags,created_at)
                     VALUES (7,?,?,'url','[]','[]','[]','2026-01-01')""", (title, content))
    page.evaluate("openArticleInTab(7, '匿名合同条款')")
    tab = page.locator('.tab-page.active[data-article-id="7"]')
    tab.locator(".article-edit-action").click()
    ed = word_editor(page, title)
    ed(".docx-page-content .docx-line").filter(has_text=old).first.click()
    page.keyboard.press("Home")
    for _ in range(2):
        page.keyboard.press("Shift+ArrowRight")
    ed(".wr-pages").get_by_text("审阅", exact=True).click()
    ed(".wr-panel [title=修订选段]").click()
    ed(".wr-rail textarea").fill("变更后")
    ed(".wr-rail .wr-primary").click()
    expect(ed(".wr-rail article")).to_have_count(1)
    expect(ed(".wr-change-card del")).to_have_text("原有")
    expect(ed(".wr-change-card ins")).to_have_text("变更后")
    body = save_and_close(page, ed, 7, title)
    expect(body).to_contain_text("变更后的付款期限")
    expect(body.locator("img")).to_have_attribute("src", IMAGE)
    expect(body.locator("a").filter(has_text="来源地址")).to_have_attribute("href", LINK)
    data = client.get("/api/articles/7").json()
    assert old in data["content"] and "变更后" not in data["content"]
    assert "变更后的付款期限" in data["word_reading_html"]
    tab.locator(".article-edit-action").click()
    ed = word_editor(page, title)
    ed(".wr-pages").get_by_text("审阅", exact=True).click()
    ed(".wr-panel [title=查看修订]").click()
    expect(ed(".wr-rail article")).to_have_count(1)
    expect(ed(".wr-change-card del")).to_have_text("原有")
    expect(ed(".wr-change-card ins")).to_have_text("变更后")
    ed(".wr-rail").get_by_text("全部接受").click()
    expect(ed(".wr-rail article")).to_have_count(0)
    body = save_and_close(page, ed, 7, title)
    expect(body).to_contain_text("变更后的付款期限")
    data = client.get("/api/articles/7").json()
    assert "word_reading_html" not in data and "变更后的付款期限" in data["content"]
    assert IMAGE in data["content"] and LINK in data["content"]


def check_reopen_conflict(page, client, connect, original):
    page.reload()
    page.wait_for_function("appStartupComplete")
    page.evaluate("title => openArticleInTab(1, title)", IMPORTED)
    page.route("**/api/document-editor/fonts", lambda r: r.fulfill(
        json={"fonts": [], "office_apps": []}), times=1)
    page.locator('.tab-page.active[data-article-id="1"] .article-edit-action').click()
    editor = word_editor(page, IMPORTED)
    expect(editor("#office")).to_be_hidden()
    expect(editor("#download")).to_be_enabled()
    expect(editor("#mount .docx-page").first).to_contain_text("补充")
    pic = editor(".docx-page .docx-drawing-image").first
    expect(pic).to_have_css("width", "96px")
    expect(pic).to_have_css("height", "48px")
    with connect() as conn:
        conn.execute("UPDATE articles SET content=content||'<p>其他窗口。</p>' WHERE id=1")
    editor("#article-title").fill("未提交的修改")
    with page.expect_response("**/api/articles/1/editor") as conflict:
        editor("#save").click()
    assert conflict.value.status == 409
    expect(editor("#status")).to_contain_text("其他位置")
    expect(editor("#dirty")).to_contain_text("未保存")
    expect(editor("#article-title")).to_have_value("未提交的修改")
    assert client.get("/api/articles/1").json()["content"] == original + "<p>其他窗口。</p>"
    assert client.get("/api/articles/2").json()["title"] == NEW


def run(browser):
    labels = patch("backend.article_catalog.article_subcategory_labels", return_value={1: [], 2: [], 3: [], 4: [], 5: [], 6: [], 7: []})
    with layout_fixture() as (client, connect, model, rebuild), labels:
        prepare_library(connect)
        page = browser.new_page(viewport=dict(width=1440, height=900), service_workers="block", reduced_motion="reduce")
        page.set_default_timeout(15000)
        page.add_init_script("if (window === top) localStorage.setItem('stella.welcome.dismissed.v1', '1')")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        downloads = []
        page.on("download", lambda download: downloads.append(download.suggested_filename))
        def check_requests(request):
            if request.frame != page.main_frame and (request.url.startswith("https://")
                    or urlsplit(request.url).path.endswith("/images")):
                errors.append("Unexpected external editor request or image upload")
            if request.frame != page.main_frame and urlsplit(request.url).path in (
                "/api/document-editor/rewrite", "/api/ai-task-center/recognition"
            ):
                errors.append("Unexpected article AI request")
        page.on("request", check_requests)
        page.route("**/*", lambda route: serve(route, client, connect))
        page.goto(ORIGIN)
        page.wait_for_function("appStartupComplete")
        expect(page.locator(FRAME)).to_have_count(0)
        original = check_imported(page, client)
        check_blank(page)
        check_unsupported(page, client, connect)
        check_detail_editor(page)
        check_statute_and_tabs(page, client, connect)
        check_web_images(page, client, connect)
        assert client.get("/api/articles/1").json()["content"] == original
        check_word_comments(page, client, connect)
        assert rebuild.call_count == 6
        check_reader_revisions(page, client, connect)
        check_reopen_conflict(page, client, connect, original)
        assert not errors, errors
        assert downloads == ["匿名排版示例-编辑副本.docx", "匿名示例管理办法-编辑副本.docx"] + ["示例清单-编辑副本.docx"]*3, downloads
        model.assert_not_called()
        assert rebuild.call_count == 7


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
            run(browser)
        finally:
            browser.close()
    print(engine, "article Word editor checks passed")

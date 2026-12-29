"""Opt-in document editor integration with a disposable case and synthetic DOCX files."""
import os
import re
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import fitz
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt
from playwright.sync_api import expect, sync_playwright

from backend.document_editor import create_router
from backend.pleading_files import DOCS
from tests import workbuddy_tasks_ui as ui
from tests.test_pleadings import DraftTests
from tests.test_workbuddy_tasks import scanned_bundle


LOCAL_TEXT = "单独导入的文书。"
INDENTED = "核对首行缩进。"


def layout_sample():
    doc = Document()
    for text in (LOCAL_TEXT, INDENTED):
        paragraph = doc.add_paragraph()
        run = paragraph.add_run(text)
        run.font.name = "仿宋"
        run.font.size = Pt(14)
        run._r.rPr.rFonts.set(qn("w:eastAsia"), "仿宋")
        if text == INDENTED:
            paragraph._p.get_or_add_pPr().get_or_add_ind().set(qn("w:firstLineChars"), "200")
    doc.add_paragraph("第二页示例。").paragraph_format.page_break_before = True
    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def check_layout(editor, pages):
    expect(editor("#text-size")).to_have_text("四号 · 14 磅")
    expect(editor(".docx-ruler-frame")).to_have_count(0)
    editor("#rulers").click()
    expect(editor(".docx-ruler-frame")).to_be_visible()
    editor("#rulers").click()
    editor("#zoom-in").click()
    expect(editor("#zoom-value")).to_have_text("110%")
    editor("#zoom-value").click()
    expect(editor("#zoom-value")).to_have_text("100%")
    expect(editor("#retention")).to_be_visible()
    first, second = [pages.locator(".layout-run-text").filter(has_text=text).first
                     for text in (LOCAL_TEXT, INDENTED)]
    expect(second).to_be_visible()
    offset = second.bounding_box()["x"] - first.bounding_box()["x"]
    assert abs(offset - 2 * 14 * 96 / 72) < 0.5, offset
    # Moving the viewport alone must update the status, even with the caret on page 1.
    expect(editor("#pagination")).to_have_text("第 1 / 2 页")
    editor("#pagination").click()
    editor("#go-page").fill("2")
    editor("#go-page").press("Enter")
    expect(editor("#pagination")).to_have_text("第 2 / 2 页")
    pages.evaluate("p=>p.scrollIntoView({block:'start'})")
    expect(editor("#pagination")).to_have_text("第 1 / 2 页")


def case_draft(fixture):
    """Submit a fixed answer through the fixture's in-process connector."""
    fixture.headers["X-Stella-Materials"] = "originals-v1"
    fixture.ctx = fixture.post("pleading-context", case_id=1)
    fixture.pdf = fixture.app.runtime / "匿名材料.pdf"
    scanned_bundle(fixture.pdf)
    job = DraftTests.start(fixture, ["defence"])
    fixture.read(job)
    return DraftTests.finish(fixture, job, documents=[dict(kind="defence", text="请核对合同及签收记录。")])


def check_rewrites(page, editor, pages):
    calls = []
    answers = {"harness": "复核用语", "codex": "待复核", "workbuddy": "仅供核对的文书。"}

    def rewrite(route):
        payload = route.request.post_data_json
        calls.append(payload)
        route.fulfill(json={"text": answers[payload["agent"]]})

    page.route("**/api/document-editor/rewrite", rewrite)

    def suggest(agent, selected):
        editor("#" + agent).click()
        editor("#request").fill("精简表述")
        editor("#rewrite").click()
        expect(editor("#revision")).to_have_value(answers[agent])
        expect(editor("#diff ins").first).to_be_visible()
        assert calls[-1] == {"agent": agent, "text": selected, "instruction": "精简表述"}

    # Only the highlighted character is sent. Rejecting the proposal leaves the DOCX clean.
    expect(editor("#assistant-pane")).to_be_hidden()
    pages.get_by_text(LOCAL_TEXT).first.click()
    page.keyboard.press("Shift+ArrowLeft")
    editor(".quick-rewrite").click()
    expect(editor("#assistant-pane")).to_be_visible()
    expect(editor("#source")).to_have_text(re.compile("^[" + LOCAL_TEXT + "]$"))
    suggest("harness", editor("#source").inner_text())
    editor("#refuse").click()
    expect(pages).to_contain_text(LOCAL_TEXT)
    pages.get_by_text(LOCAL_TEXT).first.click()
    editor("#take").click()
    expect(editor("#source")).to_have_text(LOCAL_TEXT)
    suggest("codex", LOCAL_TEXT)
    editor("#refuse").click()
    expect(pages).to_contain_text(LOCAL_TEXT)
    expect(editor("#dirty")).to_contain_text("临时副本")

    # Request the entire paragraph, adjust the proposed wording, then apply.
    pages.get_by_text(LOCAL_TEXT).first.click()
    editor("#take").click()
    expect(editor("#source")).to_have_text(LOCAL_TEXT)
    suggest("workbuddy", LOCAL_TEXT)
    expect(pages).to_contain_text(LOCAL_TEXT)
    editor("#revision").fill("《收据》记载100元。")
    expect(editor("#review-note")).to_contain_text("数字或编号")
    expect(editor("#review-note")).to_contain_text("引文或文件名")
    editor("#save").click()
    expect(editor("#status")).to_contain_text("先采纳")
    accepted = "用于核对的文书。"
    editor("#revision").fill(accepted)
    expect(editor("#review-note")).to_be_hidden()
    editor("#apply").click()
    expect(pages).to_contain_text(accepted)
    expect(editor("#dirty")).to_contain_text("未保存")

    # An intervening keystroke invalidates the old proposal, even if the user clicks Apply.
    pages.get_by_text(accepted).first.click()
    editor("#take").click()
    suggest("codex", accepted)
    pages.get_by_text(accepted).first.click()
    page.keyboard.insert_text("手改")
    expect(pages).to_contain_text("手改")
    editor("#apply").click()
    expect(editor("#status")).to_contain_text("未覆盖")
    expect(pages).to_contain_text("手改")
    expect(pages).not_to_contain_text(answers["codex"])
    editor("#refuse").click()
    assert len(calls) == 4
    editor("#close").click()
    editor("#shelf button").filter(has_text="继续编辑").click()
    editor("#save").click()
    expect(editor("#current")).to_contain_text("暂存 1")
    expect(editor("#dirty")).to_contain_text("临时副本")
    held = page.locator("iframe[data-stella-editor]").evaluate("""async frame => {
        const host = frame.stellaDocument;
        const version = (await host.versions())[0];
        return Array.from((await host.read(version)).bytes);
    }""")
    saved = Document(BytesIO(bytes(held)))
    unchanged = next(p for p in saved.paragraphs if p.text == INDENTED)
    assert unchanged._p.pPr.ind.get(qn("w:firstLineChars")) == "200"
    assert unchanged._p.pPr.ind.get(qn("w:firstLine")) is None
    assert unchanged.runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")) == "仿宋"
    # Temporary saves disappear on close, so the guard is still needed after saving.
    editor("#close").click()
    editor("#shelf button").filter(has_text="放弃未导出").click()


def preview_pdf():
    # Distinct page orientations make it possible to spot stale images after navigation.
    with fitz.open() as pdf:
        for n, (width, height) in enumerate(((240, 360), (360, 240)), 1):
            sheet = pdf.new_page(width=width, height=height)
            sheet.insert_text((24, 32), f"Test page {n}")
        return pdf.tobytes()


def check_preview(page, editor, runtime):
    sheet, number = editor("#sheet"), editor("#number")

    def check_page(n):
        expect(sheet).to_be_visible()
        expect(number).to_have_value(str(n))
        expect(editor("#pages")).to_have_text("2")
        expect(sheet).to_have_attribute("alt", f"定稿预览第 {n} 页，共 2 页")
        width, height = sheet.evaluate("async img => {await img.decode(); return [img.naturalWidth, img.naturalHeight]}")
        assert width > 0 and height > 0 and (width < height if n == 1 else width > height)

    before = set(runtime.rglob("*.pdf"))
    with page.expect_response("**/api/document-editor/preview") as pdf:
        editor("#preview").click()
    assert pdf.value.ok and pdf.value.headers["x-preview-ticket"]
    check_page(1)
    expect(editor("#prev")).to_be_disabled()
    editor("#next").click()
    check_page(2)
    expect(editor("#next")).to_be_disabled()
    editor("#prev").click()
    check_page(1)
    number.fill("2")
    number.press("Enter")
    check_page(2)
    with page.expect_response("**/api/document-editor/print") as printed:
        editor("#print").click()
    assert printed.value.ok
    assert printed.value.request.post_data_buffer == pdf.value.body()
    assert printed.value.request.headers["x-preview-ticket"] == pdf.value.headers["x-preview-ticket"]
    check_page(2)
    # A backend restart changes the key while the editor and PDF remain live.
    # Do not re-submit a rejected print. The next explicit export must render anew.
    with patch("backend.document_editor._PREVIEW_KEY", b"rotated-test-key"):
        with page.expect_response("**/api/document-editor/print") as rejected:
            editor("#print").click()
        assert rejected.value.status == 403
        expect(editor("#progress")).to_contain_text("预览凭证已失效")
    check_page(2)
    editor("#back").click()
    expect(editor("#proof")).to_be_hidden()
    expect(editor("#mount")).to_have_js_property("inert", False)
    assert sheet.get_attribute("src") is None
    # File export must not navigate the editor iframe into a PDF viewer.
    editor('.wr-quick [aria-label="文件"]').click()
    with page.expect_response("**/api/document-editor/preview") as fresh, page.expect_download() as exported:
        editor(".wr-file-menu button").filter(has_text="导出 PDF").click()
    assert fresh.value.ok
    assert exported.value.suggested_filename.endswith(".pdf")
    assert exported.value.path().read_bytes() == fresh.value.body()
    expect(editor(".docx-page").first).to_be_visible()
    with page.expect_response("**/api/document-editor/print") as printed:
        editor(".wr-print").click()
    assert printed.value.ok
    expect(editor("#mount")).to_have_js_property("inert", False)
    expect(editor("#proof")).to_be_hidden()
    with page.expect_response("**/api/document-editor/print") as printed:
        editor(".wr-print").press("Control+p")
    assert printed.value.ok
    expect(editor("#mount")).to_have_js_property("inert", False)
    assert set(runtime.rglob("*.pdf")) == before


def exercise(engine, fixture, origin, launcher):
    fixture.client.app.include_router(create_router())
    with fixture.app.get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS case_manager_parties "
                     "(case_id INTEGER,party_group TEXT,name TEXT,role TEXT)")
        conn.execute("INSERT INTO case_manager_parties(case_id,party_group,name,role) VALUES(1,'client','甲公司','被告')")
    draft = case_draft(fixture)
    file = draft["documents"]["defence"]["file"]
    original = fixture.app.runtime / draft["destination"] / file
    before = original.read_bytes()
    with sync_playwright() as p, patch("backend.document_preview_local.background_wps_available", return_value=False), \
            patch("backend.document_preview_local.render_editor_pdf",
                  side_effect=lambda _, **view: (preview_pdf(), {"signature": view["expected"], "pages": 2})) as render:
        assert engine in ("chromium", "webkit")
        executable = os.getenv("STELLA_TEST_BROWSER_PATH") if engine == "webkit" else None
        if executable:
            path = Path(executable).resolve(strict=True)
            assert path.name == "pw_run.sh" and path.parent.name.startswith("webkit-")
            assert path.parent.parent == Path(p.webkit.executable_path).resolve().parent.parent
        browser = getattr(p, engine).launch(headless=True, executable_path=executable)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block",
                                    reduced_motion="reduce")
            page.set_default_timeout(16000)
            requests, errors = [], []
            page.on("request", lambda request: requests.append(urlsplit(request.url).path))
            page.on("pageerror", lambda error: errors.append(str(error)))
            downloads = []
            page.on("download", lambda download: downloads.append(download.suggested_filename))
            page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") else r.abort())
            page.route("https://example.invalid/v1/messages", lambda r: r.fulfill(json={"messages": []}))
            page.route("**/api/case-manager/case-lookup?*", lambda r: r.fulfill(
                json={"items": [{"id": 1, "title": "示例合同争议", "current_stage": "一审"}]}))
            page.route("**/api/workbuddy/tasks/pleading-skills", lambda r: r.fulfill(
                json=dict(skills=[], presets={}, documents=DOCS)))
            page.route("**/api/ai-task-center/recognition", lambda r: r.fulfill(
                json={"codex": True, "workbuddy": True, "harness": True}))
            page.route("**/api/document-editor/wps", lambda r: r.abort())
            page.goto(origin + "/")
            tasks = page.locator("iframe.workbuddy-frame")
            el = page.frame_locator("iframe.workbuddy-frame").locator
            frame = page.locator("iframe[data-stella-editor]")
            editor = page.frame_locator("iframe[data-stella-editor]").locator
            pages = editor("#mount .docx-page").first

            def check_closed():
                expect(frame).to_have_count(0)
                expect(tasks).to_have_js_property("inert", False)

            el("#wb-request").wait_for()
            el("#wb-categories [data-group=案件]").click()
            el('[data-wb-start="pleadings"]').click()
            local = el(".pl-heading").get_by_text("打开 DOCX", exact=True)
            local.wait_for()
            assert not any("document-editor" in path for path in requests)
            expect(frame).to_have_count(0)
            with page.expect_file_chooser() as chosen:
                local.click()
            with page.expect_response("**/api/document-editor/fonts") as fonts:
                chosen.value.set_files({
                    "name": "临时核对稿.docx", "buffer": layout_sample(),
                    "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                })
            assert fonts.value.ok and isinstance(fonts.value.json()["fonts"], list)
            expect(pages).to_contain_text(LOCAL_TEXT, timeout=20000)
            expect(editor("#current")).to_contain_text("临时核对稿")
            expect(tasks).to_have_js_property("inert", True)
            assert "/static/document-editor/main.js" in requests
            assert "/static/document-editor/harfbuzz.wasm" in requests
            check_layout(editor, pages)
            check_rewrites(page, editor, pages)
            check_closed()
            assert not any(path.endswith(("/pleading-editor", "/pleading-revise")) for path in requests)

            el("#wb-relate").click()
            el("#wb-case-options [data-case-index]").first.click()
            expect(el(".pl-history")).to_contain_text("本案文稿 · 1")
            el(".pl-history").click()
            el(".pl-area .pl-scroll button").filter(has_text="初稿").click()
            result = el(".pl-area .pl-version .pl-result")
            action = result.get_by_text("在 Stella 编辑", exact=True)
            action.wait_for()
            # Exercise the WKWebView attachment and print path on both engines.
            # Never open an actual system dialog in automated tests.
            page.add_init_script("""if (location.pathname === '/static/document-editor/index.html') {
                Object.defineProperty(navigator, 'userAgent', {value: navigator.userAgent + ' LegalKB-NativeShell'});
            }""")
            assert not any(path.endswith("/pleading-editor") for path in requests)
            with page.expect_response("**/pleading-editor") as copy:
                action.click()
            assert copy.value.ok and copy.value.body() == before
            expect(pages).to_contain_text("请核对合同及签收记录。", timeout=20000)
            expect(editor("#current")).to_contain_text("版本 1")
            render.assert_not_called()
            with patch("backend.document_preview_local.print_preview", return_value=False) as panel:
                check_preview(page, editor, fixture.app.runtime)
                assert panel.call_count == 3
            assert len(downloads) == 1 and downloads[0].endswith(".pdf")
            assert render.call_count == 2
            assert original.read_bytes() == before
            pages.get_by_text("请核对合同及签收记录。").first.click()
            page.keyboard.insert_text("已核验")
            expect(pages).to_contain_text("已核验")
            expect(editor("#dirty")).to_contain_text("未保存")
            with page.expect_response("**/pleading-revise") as revision:
                editor("#save").click()
            assert revision.value.ok, revision.value.status
            saved = revision.value.json()
            assert saved["version"] == 2 and saved["series"] == draft["series"]
            updated = fixture.app.runtime / saved["destination"] / file
            assert updated != original and original.read_bytes() == before
            assert any("已核验" in paragraph.text for paragraph in Document(updated).paragraphs)
            expect(editor("#current")).to_contain_text("版本 2")
            expect(editor("#dirty")).to_contain_text("已保存")
            for version in ("版本 1", "版本 2"):
                expect(editor("#ver")).to_be_enabled()
                editor("#ver").click()
                editor("#shelf:not([hidden]) button").filter(has_text=version).click()
                expect(editor("#current")).to_contain_text(version)
                expect(editor("#dirty")).to_contain_text("已保存")
                expect(pages).to_contain_text("请核对合同及签收记录。" if version == "版本 1" else "已核验")
            editor("#close").click()
            check_closed()
            expect(result.locator(".pl-file-heading").first).to_contain_text("版本 2 · 已存入本案")
            expect(el(".pl-history")).to_contain_text("本案文稿 · 2")
            expect(el(".pl-area .pl-scroll button")).to_contain_text(["版本 2", "初稿"])
            expect(el(".pl-area .pl-scroll button").first).to_contain_text(next(iter(saved["documents"].values()))["title"])
            assert len(fixture.post("pleading-history", case_id=1)["items"]) == 2
            # Opening a version from the card must send those exact bytes to Stella.
            selector = result.locator(".pl-version-trigger")
            options = result.locator(".pl-version-choice .cx-option")
            selector.click()
            options.filter(has_text="版本 1").click()
            expect(selector).to_have_text("版本 1")
            with page.expect_response("**/pleading-editor") as earlier:
                action.click()
            assert earlier.value.ok and earlier.value.body() == before
            expect(editor("#current")).to_contain_text("版本 1")
            expect(pages).not_to_contain_text("已核验")
            editor("#close").click()
            check_closed()
            selector.click()
            options.filter(has_text="版本 2").click()
            expect(selector).to_have_text("版本 2")
            # The paragraph assistant is independent of whole-document revision.
            # Hand the edited copy to the original AI, without submitting a task.
            action.click()
            expect(pages).to_contain_text("已核验")
            editor("#assistant").click()
            editor("#codex").click()
            expect(editor("#continue")).to_have_text("交给 WorkBuddy 续改")
            pages.get_by_text("已核验").first.click()
            page.keyboard.insert_text("最后一次手改")
            expect(pages).to_contain_text("最后一次手改")
            with page.expect_response("**/pleading-revise") as handoff:
                editor("#continue").click()
            final = handoff.value.json()
            assert final["version"] == 3 and final["series"] == saved["series"]
            edited = fixture.app.runtime / final["destination"] / file
            assert any("最后一次手改" in p.text for p in Document(edited).paragraphs)
            check_closed()
            replace = el("#wb-draft-choice").get_by_text("替换草稿", exact=True)
            if replace.is_visible():
                replace.click()
            expect(el(".pl-rewrite-file")).to_contain_text("版本 3")
            expect(el(".pl-rewrite-file")).to_contain_text("WorkBuddy")
            expect(el("#wb-request")).to_have_value("")
            expect(el("#wb-send")).to_be_disabled()
            assert len(fixture.post("pleading-history", case_id=1)["items"]) == 3
            assert [path for path in requests if path.startswith("/api/document-editor/page/")] == [
                "/api/document-editor/page/1", "/api/document-editor/page/2"]
            assert "/api/document-editor/wps" not in requests
            assert not launcher.called and not fixture.no_ai.called
            assert len(downloads) == 1, downloads
            assert not errors, errors
            print(engine, "document editor passed")
        finally:
            browser.close()


if __name__ == "__main__":
    with patch.object(ui, "test_ui", exercise):
        ui.run()

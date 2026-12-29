"""Opt-in editable multi-page regression using the isolated editor host."""
import argparse
from io import BytesIO
import os
from pathlib import Path
from zipfile import ZipFile, ZIP_STORED

from docx import Document
from docx.shared import Cm
from PIL import Image
from fastapi import FastAPI
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from backend import document_editor
from tests import document_editor_table_keys_ui as keys
from tests import document_editor_table_menu_ui as menu
from tests import document_editor_table_position_ui as position
from tests.document_editor_layout_ui import ORIGIN, exercise, check_editor_pdf, paper_sample


def sample():
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "页眉测试"
    doc.sections[0].footer.paragraphs[0].text = "页脚测试"
    for i in range(1, 12):
        if i > 1:
            doc.add_page_break()
        doc.add_paragraph(f"第{i}页，请核对付款日期。")
        if i == 2:
            table = doc.add_table(2, 2, "Table Grid")
            for n, cell in enumerate(table._cells):
                cell.text = "表格内容" + str(n)
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def check(page, ed, kind, started):
    ed.locator(".wr-pages").get_by_text("视图", exact=True).click()
    def click(title):
        ed.locator('.wr-panel [title="'+title+'"]').click()
    def sheet(i):
        return ed.locator('.docx-page[data-page-index="'+str(i-1)+'"]')
    def positions():
        # The surface may swap a page node on the first resize frame.
        return ed.locator(".docx-page").evaluate_all("""nodes => [null, ...nodes.map(node=>{
            const {x,y,width,height}=node.getBoundingClientRect();
            return {x,y,width,height};
        })]""")
    def go(n):
        ed.locator("#pagination").click()
        ed.locator("#go-page").fill(str(n))
        ed.locator("#go-page").press("Enter")
    click("多页")
    expect(ed.locator('#pagination')).to_have_text("第 1–2 / 11 页")
    expect(sheet(2)).to_be_in_viewport(ratio=0.98)
    boxes = positions()
    assert abs(boxes[1]["y"] - boxes[2]["y"]) < 1
    assert boxes[2]["x"] > boxes[1]["x"] + boxes[1]["width"]
    assert boxes[3]["y"] > boxes[1]["y"] + boxes[1]["height"]
    assert ed.locator('.docx-page[data-materialized=true]').count() <= 6
    click("表格虚框")
    cell = sheet(2).locator(".docx-table-cell").last
    expect(cell).to_have_css("outline-style","dashed")
    click("表格虚框")
    old = ed.locator("#zoom-value").inner_text()
    page.set_viewport_size({"width": 1010, "height": 760})
    expect(ed.locator("#zoom-value")).not_to_have_text(old)
    expect(sheet(2)).to_be_in_viewport(ratio=0.98)
    page.set_viewport_size({"width": 1440, "height": 900})
    expect(ed.locator("#zoom-value")).to_have_text(old)
    line = sheet(2).locator(".docx-page-content .docx-line").first
    line_box = line.bounding_box()
    x, y = line_box["x"], line_box["y"] + line_box["height"]/2
    page.mouse.move(x+1, y)
    page.mouse.down()
    page.mouse.move(x+44, y, steps=5)
    page.mouse.up()
    selection = ed.evaluate("getSelection().toString()")
    assert "2" in selection and "1" not in selection, selection
    line.click()
    page.keyboard.insert_text("右页录入")
    expect(sheet(2)).to_contain_text('右页录入')
    expect(sheet(1)).not_to_contain_text('右页录入')
    cell.click()
    page.keyboard.insert_text("单元格改动")
    expect(cell).to_contain_text("单元格改动")
    boundary = cell.bounding_box()
    page.mouse.move(boundary["x"], boundary["y"] + boundary["height"]/2)
    resize = ed.locator(".docx-table-divider-handle").first
    expect(resize).to_be_attached()
    handle = resize.bounding_box()
    x, y = handle["x"]+handle["width"]/2, handle["y"]+handle["height"]*.75
    before = cell.bounding_box()["width"]
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x+25, y, steps=6)
    page.mouse.up()
    assert cell.bounding_box()["width"] < before-15
    cell.click()
    page.keyboard.press("Control+a")
    expect(ed.locator(".docx-cell-selection-rect")).to_have_count(4)
    expect(ed.locator(".wr-pages").get_by_text("表格样式", exact=True)).to_be_in_viewport(ratio=0.99)
    assert ed.locator(".wr-pages").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    if os.getenv("STELLA_UI_CAPTURE"):
        page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"]) / "selected-pages.png"))
    sheet(1).locator(".docx-page-content .docx-line").first.click()
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    doc=Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)"))))
    assert "右页录入" in doc.paragraphs[2].text and "单元格改动" in doc.tables[0].cell(1,1).text
    assert doc.tables[0].columns[0].width > doc.tables[0].columns[1].width
    go(8)
    expect(ed.locator("#pagination")).to_have_text("第 7–8 / 11 页")
    expect(sheet(8)).to_contain_text("第8页")
    ed.locator(".wr-pages").get_by_text("视图", exact=True).click()
    click("单页")
    expect(ed.locator("#pagination")).to_have_text("第 8 / 11 页")
    click("多页")
    expect(ed.locator("#pagination")).to_have_text("第 7–8 / 11 页")
    page.wait_for_function("!!document.querySelector('iframe').stellaDocument.reloadState()?.position")
    page.evaluate("""()=>{
        const f=document.querySelector('iframe'),host=f.stellaDocument;
        host.reloadPosition=host.reloadState().position;
        f.src='/static/document-editor/index.html?restorePages=1';
    }""")
    ed.wait_for_url("**/*restorePages=1")
    expect(ed.locator("#pagination")).to_have_text("第 7–8 / 11 页")
    ed.locator("#zoom-options").click()
    ed.locator('[data-fit=three]').click()
    expect(ed.locator("#pagination")).to_have_text("第 7–9 / 11 页")
    boxes = positions()
    assert boxes[9]["x"] > boxes[8]["x"] > boxes[7]["x"]
    sheet(9).locator(".docx-page-content .docx-line").first.click()
    page.keyboard.insert_text("第三列编辑")
    expect(sheet(9)).to_contain_text("第三列编辑")
    ed.locator(".wr-pages").get_by_text("视图", exact=True).click()
    click("单页")
    expect(ed.locator("#pagination")).to_have_text("第 9 / 11 页")
    boxes = positions()
    assert boxes[9]["y"] > boxes[8]["y"]
    expect(sheet(9)).to_contain_text("第三列编辑")


def picture_sample():
    doc = Document()
    doc.add_paragraph("请核对付款日期和金额。")
    png = BytesIO()
    Image.new("RGB", (640, 320), "steelblue").save(png, "PNG")
    shape = doc.add_picture(BytesIO(png.getvalue()), width=Cm(8))
    for lock in shape._inline.xpath(".//a:graphicFrameLocks"):
        lock.set("noChangeAspect", "0")
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def check_picture(page, ed, kind, started):
    pic = ed.locator(".docx-page .docx-drawing-image").first
    expect(pic).to_be_visible()
    initial = pic.bounding_box()
    pic.click(force=True)
    ed.locator(".wr-pages").get_by_text("图片工具", exact=True).click()
    expect(ed.locator('.wr-panel [title="嵌入型"]')).to_have_attribute("aria-pressed", "true")
    ed.locator('.wr-panel [title="图片大小"]').click()
    dialog = ed.locator(".wr-dialog[open]")
    width, height = [dialog.get_by_label(k+"（厘米）") for k in ("宽", "高")]
    expect(width).to_have_value("8")
    expect(height).to_have_value("4")
    dialog.get_by_text("适应版心").click()
    assert float(width.input_value()) > 8
    dialog.get_by_text("还原尺寸").click()
    expect(width).to_have_value("8")
    link = dialog.get_by_role("button", name="锁定纵横比")
    link.click()
    width.fill("5")
    expect(height).to_have_value("4")
    dialog.get_by_text("还原尺寸").click()
    link.click()
    height.fill("3")
    expect(width).to_have_value("6")
    dialog.get_by_text("确定", exact=True).click()
    expect(dialog).to_have_count(0)

    def scaled(ratio):
        expect(pic).to_be_visible()
        for side in ("width","height"):
            assert abs(pic.bounding_box()[side]-initial[side]*ratio)<1

    scaled(.75)
    ed.locator(".wr-quick [aria-label=撤销]").click()
    scaled(1)
    ed.locator(".wr-quick [aria-label=重做]").click()
    scaled(.75)
    pic.click(force=True)
    ed.locator(".wr-pages").get_by_text("图片工具", exact=True).click()
    ed.locator('.wr-panel [title="水平翻转"]').click()
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    buf = BytesIO(bytes(page.evaluate("Array.from(window.saved)")))
    with ZipFile(buf) as saved, ZipFile(BytesIO(picture_sample())) as original:
        media = "word/media/image1.png"
        assert saved.getinfo(media).compress_type == ZIP_STORED
        assert saved.read(media) == original.read(media)
        assert saved.testzip() is None
    shape = Document(buf).inline_shapes[0]
    assert shape.width == Cm(6) and shape.height == Cm(3)
    assert shape._inline.xpath(".//a:xfrm/@flipH")[0] in ("true","1")
    # Tall scans fit within the text area without changing the source pixels.
    scan = BytesIO()
    Image.new("RGB", (400, 2400), "grey").save(scan, "PNG")
    page.evaluate("window.saved=null")
    ed.get_by_text("请核对付款日期和金额。", exact=True).first.click()
    page.keyboard.press("End")
    ed.locator("#word-ribbon input[type=file]").set_input_files({
        "name":"扫描.png", "mimeType":"image/png", "buffer":scan.getvalue()
    })
    expect(ed.locator(".docx-page .docx-drawing-image")).to_have_count(2)
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    saved = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)"))))
    section = saved.sections[0]
    tall = saved.inline_shapes[0]
    assert abs(tall.height - section.page_height + section.top_margin + section.bottom_margin) < 10
    assert abs(tall.width*6 - tall.height) < 10


def check_print(page, ed, kind, started):
    ed.locator(".wr-pages").get_by_text("视图", exact=True).click()
    ed.locator(".wr-panel [title=多页]").click()
    expect(ed.locator("#mount")).to_have_attribute("data-page-columns", "2")
    check_editor_pdf(page, ed, kind, started)


if __name__ == "__main__":
    if os.environ.get("STELLA_RUN_BROWSER_TESTS") != "1":
        raise SystemExit("Use STELLA_RUN_BROWSER_TESTS=1 on this command only")
    cases = {
        "views": (sample, check),
        "menu": (menu.sample, menu.check_menu),
        "keys": (keys.sample, keys.check),
        "position": (position.sample, position.check),
        "picture": (picture_sample, check_picture),
        "print": (paper_sample, check_print),
    }
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    parser.add_argument("--cases", nargs="+", choices=cases, default=list(cases))
    args = parser.parse_args()
    engine = args.browser
    app = FastAPI()
    app.include_router(document_editor.create_router())
    with sync_playwright() as pw, TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50123)) as api:
        executable = os.environ.get("STELLA_TEST_BROWSER_PATH") if engine == "webkit" else None
        if executable:
            path = Path(executable).resolve(strict=True)
            assert path.name == "pw_run.sh" and path.parent.name.startswith("webkit-")
            assert path.parent.parent == Path(pw.webkit.executable_path).resolve().parent.parent
        browser = getattr(pw, engine).launch(headless=True, executable_path=executable)
        try:
            for case in args.cases:
                fixture, verify = cases[case]
                for article in (False, True):
                    exercise(browser, api, case, article, False, fixture(), verify)
                print(engine, case, "passed in both hosts", flush=True)
        finally:
            browser.close()

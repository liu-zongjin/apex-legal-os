"""Opt-in, offline workloads for the bundled editor. Run as a module."""
from io import BytesIO
from base64 import b64decode
from zipfile import ZipFile
from statistics import median
from time import perf_counter
import json
import os
import subprocess
import sys

from PIL import Image
from docx import Document
from docx.shared import Cm
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from tests.document_editor_layout_ui import (
    FastAPI, ORIGIN, TestClient, document_editor, exercise, sync_playwright,
)


def workload(kind):
    doc = Document()
    doc.add_paragraph("请核对付款日期和金额。")
    text = "本段为匿名测试材料，包含中文、多行文本和日期 2030 年 12 月 31 日。"
    if kind == "long":
        for i in range(900):
            doc.add_paragraph(f"第 {i + 1} 项　" + text * 3)
    if kind == "images":
        # 32 distinct, deterministic PNGs. Avoid both network and image cache hits.
        from random import Random
        random = Random(42)
        for _ in range(32):
            buf = BytesIO()
            image = Image.frombytes("L", (640, 400), random.randbytes(640 * 400))
            image.save(buf, "PNG")
            doc.add_picture(BytesIO(buf.getvalue()), width=Cm(11))
    if kind == "tables":
        for i in range(8):
            table = doc.add_table(rows=18, cols=7)
            table.style = "Table Grid"
            for n, row in enumerate(table.rows):
                for j, cell in enumerate(row.cells):
                    cell.text = f"明细{i}-{n}-{j}" if j else text
            table.cell(0, 1).merge(table.cell(0, 5))
            table.cell(3, 2).merge(table.cell(5, 2))
            table.cell(9, 1).merge(table.cell(10, 2))
            doc.add_paragraph(text)
    if kind == "tracking":
        doc.settings.element.append(OxmlElement("w:trackRevisions"))
        for i in range(300):
            p = doc.add_paragraph(text)
            for j, tag in enumerate(("del", "ins")):
                change = OxmlElement("w:" + tag)
                change.set(qn("w:id"), str(2 * i + j + 1))
                change.set(qn("w:author"), "甲乙"[i % 2])
                run = OxmlElement("w:r")
                value = OxmlElement("w:delText" if not j else "w:t")
                value.text = "修改前" if not j else "修改后"
                run.append(value)
                change.append(run)
                p._p.append(change)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def check_bitmap_limit(browser, api):
    # A valid DOCX may hold PNGs with little internal compression. In this
    # case ZIP STORE alone would stop a previously valid local draft saving.
    from random import Random
    rng = Random(7)
    doc = Document()
    doc.add_paragraph("请核对付款日期和金额。")
    for _ in range(6):
        buf = BytesIO()
        pixels = rng.randbytes(1024 * 128 * 3) + bytes(1024 * 896 * 3)
        Image.frombytes("RGB", (1024, 1024), pixels).save(buf, "PNG", compress_level=0)
        doc.add_picture(BytesIO(buf.getvalue()), width=Cm(6))
    package = BytesIO()
    doc.save(package)
    limit = 16 * 1024**2
    assert package.tell() < limit

    def verify(page, ed, kind, started):
        ed.get_by_text("请核对付款日期和金额。", exact=True).first.click()
        page.keyboard.press("Home")
        page.keyboard.insert_text("修改后")
        ed.locator("#save").click()
        page.wait_for_function("!!window.saved")
        assert page.evaluate("window.saved.length") <= limit
        with ZipFile(package) as before, ZipFile(saved_document(page)) as after:
            media = [n for n in before.namelist() if n.startswith("word/media/")]
            assert sum(before.getinfo(n).file_size for n in media) > limit
            assert "修改后" in after.read("word/document.xml").decode()
            assert all(before.read(n) == after.read(n) for n in media)
    exercise(browser, api, "limit", False, False, package.getvalue(), verify)


def saved_document(page):
    encoded = page.evaluate("""()=>new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result.split(',')[1]);
        reader.onerror=()=>reject(reader.error);
        reader.readAsDataURL(new Blob([window.saved]));
    })""")
    return BytesIO(b64decode(encoded))


def measure(page, ed, kind, started):
    page.set_default_timeout(30000)
    ready = perf_counter() - started
    session = page.context.new_cdp_session(page)
    session.send("Performance.enable")

    browser = page.context.browser.new_browser_cdp_session()
    backing = []
    rss = []

    def heap():
        session.send("HeapProfiler.collectGarbage")
        usage = session.send("Runtime.getHeapUsage")
        backing.append(round(usage["backingStorageSize"] / 2**20, 1))
        # Only the isolated test browser's renderers. RSS includes shared pages
        # and is not a measure of the entire Stella desktop process.
        if sys.platform in ("darwin", "linux"):
            renderers = [str(p["id"]) for p in browser.send("SystemInfo.getProcessInfo")["processInfo"]
                         if p["type"] == "renderer"]
            if renderers:
                values = subprocess.run(["ps", "-o", "rss=", "-p", ",".join(renderers)],
                                        capture_output=True, text=True, timeout=3).stdout.split()
                if values:
                    rss.append(round(sum(map(int, values)) / 1024, 1))
        return round(usage["usedSize"] / 2**20, 1)

    page.wait_for_timeout(400)
    before = heap()
    pages = ed.locator("#pagination").inner_text()
    if kind == "tracking":
        ed.get_by_label("停止修订", exact=True).wait_for()
    ed.get_by_text("请核对付款日期和金额。", exact=True).first.click()
    page.keyboard.press("Home")
    # Include the input dispatch and wait for two frames, not just event handlers.
    samples = []
    for ch in "样本输入验证真实文字编辑":
        t = perf_counter()
        page.keyboard.insert_text(ch)
        ed.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r())))")
        samples.append(round((perf_counter() - t) * 1000))
    assert "样本输入验证真实文字编辑" in ed.locator(".docx-page-content").first.inner_text()
    scroll = ed.locator(".docx-editor__scroll-container").evaluate("""async v=>{
        const frames=[];
        for(let i=0;i<40;i++){
            const t=performance.now();
            v.scrollTop = (v.scrollHeight-v.clientHeight)*(i<20?i:39-i)/19;
            await new Promise(requestAnimationFrame);
            frames.push(Math.round(performance.now()-t));
        }
        return frames;
    }""")
    page.wait_for_timeout(250)
    after = heap()
    t = perf_counter()
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    saved = perf_counter() - t
    assert page.evaluate("window.saved.length") > 1000
    final = heap()
    cell_ms = []
    if kind == "tables":
        ed.get_by_text("明细0-1-1", exact=True).first.click()
        page.keyboard.press("Home")
        for ch in "表格输入测试":
            t = perf_counter()
            page.keyboard.insert_text(ch)
            ed.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r())))")
            cell_ms.append(round((perf_counter() - t) * 1000))
        # A narrow column wraps in the rendered DOM. Verify the underlying
        # cell in a second serialized copy, including merge preservation.
        page.evaluate("window.saved=null")
        ed.locator("#save").click()
        page.wait_for_function("!!window.saved")
        saved_doc = Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)"))))
        cell = saved_doc.tables[0].cell(1, 1).text
        assert "表格输入测试" in cell and "明细0-1-1" in cell, cell
        assert saved_doc.tables[0].cell(9, 1)._tc is saved_doc.tables[0].cell(10, 2)._tc
    browser.detach()
    session.detach()
    print(json.dumps(dict(kind=kind, pages=pages, open_s=round(ready, 2),
                          input_ms=[median(samples), max(samples)],
                          scroll_ms=[median(scroll), max(scroll)],
                          heap_MiB=[before, after, final], backing_MiB=backing, renderer_rss_MiB=rss,
                          cell_ms=[median(cell_ms), max(cell_ms)] if cell_ms else None, save_s=round(saved, 2)),
          ensure_ascii=False), flush=True)
    if kind == "images":
        # Check after timing so the control's saved bytes never count towards
        # steady-state memory. An exposed save buffer must not alias history.
        with ZipFile(saved_document(page)) as first:
            media = [name for name in first.namelist() if name.startswith("word/media/")]
            assert len(media) == 32 and first.testzip() is None
            page.evaluate("window.saved.fill(0); window.saved=null")
            ed.locator("#save").click()
            page.wait_for_function("!!window.saved")
            with ZipFile(saved_document(page)) as again:
                assert first.read("word/document.xml") == again.read("word/document.xml")
                assert all(first.read(n) == again.read(n) for n in media)


if __name__ == "__main__":
    if os.getenv("STELLA_RUN_BROWSER_TESTS") != "1":
        raise SystemExit("Opt in per command with STELLA_RUN_BROWSER_TESTS=1")
    app = FastAPI()
    app.include_router(document_editor.create_router())
    with sync_playwright() as p, TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50123)) as api:
        browser = p.chromium.launch(headless=True)
        try:
            for kind in (sys.argv[1:] or ("long", "images", "tables", "tracking", "limit")):
                if kind == "limit":
                    check_bitmap_limit(browser, api)
                    print("image package limit passed", flush=True)
                    continue
                if kind not in ("long", "images", "tables", "tracking"):
                    raise SystemExit("Unknown workload")
                source = workload(kind)
                exercise(browser, api, kind, False, False, source, measure)
        finally:
            browser.close()

"""Offline TOC integration with a synthetic document, no external programs."""
from base64 import b64encode
from io import BytesIO
import os
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

from docx import Document
from lxml import etree
from playwright.sync_api import expect, sync_playwright

ORIGIN = "http://127.0.0.1:17884"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def sample():
    doc = Document()
    doc.add_paragraph("目录位置")
    for i, name in enumerate(("第一章", "第一节", "细节"), 1):
        doc.add_heading(name, i).paragraph_format.page_break_before = True
        doc.add_paragraph("保留正文" + str(i))
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def exercise(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block")
    page.set_default_timeout(4500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    source = sample()

    def serve(route):
        if not route.request.url.startswith(ORIGIN + "/"):
            return route.abort()
        path = urlsplit(route.request.url).path
        if path.startswith("/static/"):
            file = FRONTEND / path[8:]
            if file.is_file() and FRONTEND in file.resolve().parents:
                return route.fulfill(path=file)
            return route.fulfill(status=404)
        if path == "/":
            return route.fulfill(content_type="text/html", body="""<!doctype html><meta charset="utf-8">
              <style>*{margin:0;border:0}iframe{width:100vw;height:100vh}</style><iframe></iframe>
              <script>
              const f=document.querySelector('iframe'),raw='""" + b64encode(source).decode() + """';
              f.stellaDocument={title:'测试',agentKey:'codex',close(){},
                read:async()=>({bytes:Uint8Array.from(atob(raw),x=>x.charCodeAt(0)),label:'版本 1',v:'v0001'}),
                save:async bytes=>{window.saved=Array.from(bytes);return {v:'v0002',label:'版本 2'}}};
              f.src='/static/document-editor/index.html';
              </script>""")
        return route.fulfill(json={"fonts": []})

    def load():
        page.goto(ORIGIN)
        ed = page.frames[1]
        ed.wait_for_selector(".docx-page")
        ed.get_by_role("button", name="引用", exact=True).click()
        return ed

    def save(*, sample_body=True):
        nonlocal source
        page.evaluate("window.saved=null")
        ed.locator("#save").click()
        page.wait_for_function("!!window.saved")
        source = bytes(page.evaluate("window.saved"))
        z = ZipFile(BytesIO(source))
        doc, styles = [etree.fromstring(z.read("word/" + p + ".xml")) for p in ("document", "styles")]
        if sample_body:
            assert all(("保留正文" + str(i)) in "".join(doc.itertext()) for i in range(1, 4))
        return doc.xpath("//w:sdtContent", namespaces=NS), styles

    def edit():
        ed.get_by_role("button", name="插入目录", exact=True).click()
        expect(ed.locator(".wr-toc")).to_be_visible()

    def submit():
        ed.locator(".wr-dialog .wr-primary").click()
        expect(ed.locator(".wr-dialog")).to_have_count(0)

    page.route("**/*", serve)
    ed = load()
    try:
        edit()
        ed.locator('[name=depth]').fill("2")
        expect(ed.locator(".toc-sheet")).to_contain_text("第一节")
        expect(ed.locator(".toc-sheet")).not_to_contain_text("细节")
        ed.locator('button[title="制表符前导符"]').click()
        ed.get_by_role("menuitemradio", name="虚线", exact=False).click()
        submit()
        (toc,), styles = save()
        assert toc.xpath(".//w:t/text()", namespaces=NS) == ["第一章", "2", "第一节", "3"]
        assert len(toc.xpath(".//w:hyperlink", namespaces=NS)) == 2
        assert styles.xpath('//w:style[@w:styleId="TOC1"]//w:tab[@w:leader="hyphen"]', namespaces=NS)
        assert "细节" not in "".join(toc.itertext())

        ed = load()
        edit()
        expect(ed.locator('[name=depth]')).to_have_value("2")
        expect(ed.locator('button[title="制表符前导符"]')).to_contain_text("虚线")
        ed.locator('[name=depth]').fill("3")
        ed.locator('[name=links]').uncheck()
        ed.locator('[name=right]').uncheck()
        submit()
        ed.get_by_role("button", name="更新目录", exact=True).click()
        ed.get_by_role("button", name="更新页码", exact=True).click()
        (toc,), _ = save()
        assert toc.xpath(".//w:t/text()", namespaces=NS) == ["第一章", " ", "2", "第一节", " ", "3", "细节", " ", "4"]
        assert not toc.xpath(".//w:hyperlink | .//w:tab", namespaces=NS)
        instructions = toc.xpath(".//w:instrText/text()", namespaces=NS)
        assert '\\p " "' in instructions[0] and all("\\h" not in code for code in instructions)
        assert len(instructions) == 4 and "细节" in "".join(toc.itertext())

        edit()
        ed.locator('[name=pages]').uncheck()
        submit()
        (toc,), _ = save()
        instructions = toc.xpath(".//w:instrText/text()", namespaces=NS)
        assert len(instructions) == 1 and "\\n" in instructions[0]
        ed.get_by_role("button", name="删除目录", exact=True).click()
        submit()
        assert not save()[0]
        ed.get_by_role("button", name="撤销", exact=True).click()
        assert len(save()[0]) == 1
        ed.get_by_role("button", name="重做", exact=True).click()
        assert not save()[0]

        doc = Document()
        doc.add_paragraph("原始标题")
        doc.add_paragraph("预留插入位置")
        buf = BytesIO()
        doc.save(buf)
        source = buf.getvalue()
        ed = load()
        edit()
        ed.locator(".wr-dialog .wr-primary").click()
        expect(ed.locator(".wr-dialog [role=alert]")).to_contain_text("没有标题")
        ed.locator(".wr-dialog").get_by_role("button", name="取消", exact=True).click()
        ed.get_by_role("button", name="目录级别", exact=True).click()
        ed.get_by_role("menuitem", name="2 级", exact=True).click()
        edit()
        expect(ed.locator(".toc-sheet")).to_contain_text("原始标题")
        submit()
        (toc,), _ = save(sample_body=False)
        assert "原始标题" in "".join(toc.itertext())
        assert toc.xpath('.//w:pStyle[@w:val="TOC2"]', namespaces=NS)
        assert not toc.xpath('.//w:t[text()="预留插入位置"]', namespaces=NS)
        assert not errors
        print(browser.browser_type.name, "TOC settings, field update, reopen and delete passed")
    except Exception:
        print("errors", errors, "status", ed.locator("#status").text_content(),
              "dialog", ed.locator(".wr-dialog").all_text_contents())
        raise


if __name__ == "__main__":
    assert os.getenv("STELLA_RUN_BROWSER_TESTS") == "1"
    engine = os.getenv("WB_ENGINE", "chromium")
    assert engine in ("chromium", "webkit")
    with sync_playwright() as pw:
        executable = os.getenv("STELLA_TEST_BROWSER_PATH") if engine == "webkit" else None
        if executable:
            path = Path(executable).resolve(strict=True)
            assert path.name == "pw_run.sh" and path.parent.name.startswith("webkit-")
            assert path.parent.parent == Path(pw.webkit.executable_path).resolve().parent.parent
        browser = getattr(pw, engine).launch(headless=True, executable_path=executable)
        try:
            exercise(browser)
        finally:
            browser.close()

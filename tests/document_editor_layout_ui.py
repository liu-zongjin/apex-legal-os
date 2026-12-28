"""Offline Word fidelity checks, opt-in real local WPS with anonymous inputs only."""
import argparse
from base64 import b64encode
from io import BytesIO
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

from docx import Document
from docx.enum.section import WD_SECTION, WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from fastapi import FastAPI
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from backend import document_editor
from tests.article_word_editor_ui import FRONTEND, ORIGIN


def letterhead(doc, header):
    """Exercise a real inline letterhead, page field and a footnote on page one."""
    from PIL import Image, ImageDraw
    from docx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
    from docx.opc.part import Part
    from docx.opc.packuri import PackURI

    badge = Image.new("RGB", (100, 100), "#9a3329")
    pen = ImageDraw.Draw(badge)
    pen.rectangle((6, 6, 93, 93), outline="white", width=4)
    for y in (29, 49, 69):
        pen.line((22, y, 77, y), fill="white", width=5)
    png = BytesIO()
    badge.save(png, "PNG")
    header.clear()
    header.add_run().add_picture(png, width=Cm(0.78))
    header.add_run("   示例律师事务所   ·   匿名排版测试")
    footnotes = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>
        <w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>
        <w:footnote w:id="1"><w:p><w:r><w:footnoteRef/></w:r>
          <w:r><w:t>  本页脚注为格式测试，文中主体均为虚构。</w:t></w:r></w:p></w:footnote>
        </w:footnotes>"""
    part = Part(PackURI("/word/footnotes.xml"), CT.WML_FOOTNOTES, footnotes.encode(), doc.part.package)
    doc.part.relate_to(part, RT.FOOTNOTES)
    run = doc.paragraphs[1].add_run()
    run.font.superscript = True
    footref = OxmlElement("w:footnoteReference")
    footref.set(qn("w:id"), "1")
    run._r.append(footref)


def fixture(kind):
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin, s.right_margin, s.top_margin, s.bottom_margin = Cm(2.5), Cm(2.5), Cm(3.5), Cm(3)
    font = doc.styles["Normal"]
    font.font.name = "Times New Roman"
    font.font.size = Pt(14)
    font.element.rPr.rFonts.set(qn("w:eastAsia"), "苹方-简" if kind == "matched" else "仿宋")
    font.paragraph_format.line_spacing = Pt(28)
    font.paragraph_format.space_after = Pt(0)
    s.header.paragraphs[0].text = "示例文稿 · 匿名测试"
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    s.footer.paragraphs[0]._p.append(fld)
    title = doc.add_paragraph()
    title.alignment = 1
    heading = title.add_run("民事起诉状" if kind != "blind" else "履行情况说明")
    heading.font.size = Pt(22)
    heading.bold = True
    doc.add_paragraph("原告　示例公司")
    doc.add_paragraph("请核对付款日期和金额。")
    if kind in ("full", "matched"):
        letterhead(doc, s.header.paragraphs[0])
        kind = "A"
    if kind == "B":
        wide = doc.add_section(WD_SECTION.NEW_PAGE)
        wide.orientation = WD_ORIENT.LANDSCAPE
        wide.page_width, wide.page_height = Cm(29.7), Cm(21)
        table = doc.add_table(26, 3, "Table Grid")
        for col, name in enumerate(["编号", "材料名称", "证明内容"]):
            table.cell(0, col).text = name
        table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
        for i in range(1, 26):
            table.cell(i, 0).text = str(i)
            table.cell(i, 1).text = "匿名材料" + str(i)
        tail = doc.add_section(WD_SECTION.NEW_PAGE)
        tail.orientation = WD_ORIENT.PORTRAIT
        tail.page_width, tail.page_height = Cm(21), Cm(29.7)
    else:
        for i in range(14 if kind == "A" else 9):
            p = doc.add_paragraph()
            p.paragraph_format.first_line_indent = Pt(28)
            p.add_run(f"第{i+1}段　" + ("本段为匿名排版测试文字，核对标点、中文断行及段落间距。" if kind == "A"
                      else "ABC-2026-001 项下的付款方式、交付条件和结算依据见附件。") * 2)
    doc.add_paragraph("具状人　示例公司").alignment = 2
    buff = BytesIO()
    doc.save(buff)
    return buff.getvalue()


def check_home(page, ed):
    home = ed.locator(".wh-home")
    for width in (1030, 1160, 1320, 1410, 1536, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        expect(home).to_be_visible()
        assert home.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), width
        expect(home.locator("[title=行距]")).to_be_in_viewport()
    # In both modes, dragging across short paragraphs should keep the native
    # selection and only highlight the two actual lines of text.
    rows = ed.locator(".docx-page-content .docx-line")
    start, end = (rows.nth(i).bounding_box() for i in (1, 2))
    page.mouse.move(start["x"] + 1, start["y"] + start["height"] / 2)
    page.mouse.down()
    page.mouse.move(end["x"] + 135, end["y"] + end["height"] / 2, steps=12)
    page.mouse.up()
    strips = ed.locator(".word-selection i")
    expect(strips).to_have_count(2)
    assert "示例公司" in ed.evaluate("getSelection().toString()")
    paper = ed.locator(".docx-page").first.bounding_box()
    assert max(strips.evaluate_all("els=>els.map(el=>el.offsetWidth)")) < paper["width"] * .4
    rows.nth(2).click()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    menu = ed.locator(".wh-menu")
    home.locator("[title=行距]").click()
    expect(menu).to_be_visible()
    assert menu.evaluate("e=>getComputedStyle(e).backgroundColor") != "rgba(0, 0, 0, 0)"
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    for title, option in (("行距", "固定值 26 磅"), ("下划线样式", "双下划线"),
                          ("底纹", "淡蓝"), ("边框", "下框线")):
        home.locator(f"[title='{title}']").click()
        menu.get_by_text(option, exact=True).click()
        expect(menu).to_have_count(0)
    page.evaluate("window.saved=null")
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    doc = Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)"))))
    changed = doc.paragraphs[2]
    assert changed.paragraph_format.line_spacing == Pt(26)
    assert changed._p.xpath("./w:pPr/w:shd/@w:fill") == ["DDEBF7"]
    assert changed._p.xpath("./w:pPr/w:pBdr/w:bottom")
    assert not doc.paragraphs[3]._p.xpath("./w:pPr/w:pBdr")
    assert "double" in changed._p.xpath("./w:r/w:rPr/w:u/@w:val")


def check_menus(page, ed, kind):
    """Use actual DOCX saves from both hosts, including a mixed-orientation original."""
    tabs, panel = ed.locator(".wr-pages"), ed.locator(".wr-panel")
    menu, dialog = ed.locator(".wh-menu"), ed.locator("dialog.wr-dialog")
    lines = ed.locator(".docx-page-content .docx-line")

    def save():
        page.evaluate("window.saved=null")
        ed.locator("#save").click()
        page.wait_for_function("!!window.saved")
        return Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)"))))

    lines.nth(2).click()
    tabs.get_by_text("页面", exact=True).click()
    if kind == "B":
        panel.locator("[title=页面设置]").click()
        dialog.locator("[name=Left]").fill("2.35")
        dialog.get_by_text("整篇文档", exact=True).click()
        dialog.locator(".wr-primary").click()
        doc = save()
        assert [s.orientation == WD_ORIENT.LANDSCAPE for s in doc.sections] == [False, True, False]
        assert [round(s.page_width.cm, 2) for s in doc.sections] == [21, 29.7, 21]
        assert all(round(s.left_margin.cm, 2) == 2.35 for s in doc.sections)
        # Change the first section's starting number, then only the format in all sections.
        for option in ("重新编号", "I, II, III"):
            panel.locator("[title=页码]").click()
            menu.get_by_text("页码格式…").click()
            dialog.get_by_text(option, exact=True).click()
            if option == "重新编号":
                dialog.locator("[name=start]").fill("7")
            else:
                dialog.get_by_text("整篇文档", exact=True).click()
            dialog.locator(".wr-primary").click()
            expect(dialog).to_have_count(0)
        sections = save().sections
        assert [s._sectPr.xpath('w:pgNumType/@w:start') for s in sections] == [["7"], [], []]
        assert all(s._sectPr.xpath('w:pgNumType/@w:fmt') == ["upperRoman"] for s in sections)
        return

    page.set_viewport_size({"width": 760, "height": 560})
    lines.nth(1).click(button="right")
    context = ed.locator(".word-context-menu,.article-context-menu")
    expect(context).to_be_visible()
    expect(context).not_to_contain_text("contextMenu.")
    expect(context.locator('[data-slot="format.copyFormatting"]')).to_contain_text("格式刷")
    context.get_by_text("页面设置…", exact=True).scroll_into_view_if_needed()
    assert context.evaluate("""el=>{
        const rect=el.getBoundingClientRect();
        const area=el.closest('.docx-editor__scroll-container').getBoundingClientRect();
        return rect.top>=area.top && rect.bottom<=area.bottom+1 && el.scrollWidth<=el.clientWidth+1;
    }""")
    context.get_by_text("页面设置…", exact=True).click()
    expect(dialog.locator(".wr-primary")).to_be_in_viewport()
    dialog.get_by_text("横向", exact=True).click()
    expect(dialog.locator("output")).to_contain_text("29.7 × 21")
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    page.set_viewport_size({"width": 1410, "height": 900})
    panel.locator("[title=页边距]").click()
    menu.get_by_text("自定义页边距…").click()
    expect(dialog.locator("output")).to_contain_text("21 × 29.7")
    dialog.locator("[name=Left]").fill("25")
    dialog.locator(".wr-primary").click()
    expect(dialog.locator('[role="alert"]')).to_contain_text("正文")
    dialog.locator("[name=Left]").fill("2.35")
    dialog.get_by_text("横向", exact=True).click()
    dialog.locator(".wr-primary").click()
    panel.locator("[title=纸张大小]").click()
    menu.get_by_text("A5", exact=True).click()
    doc = save()
    s = doc.sections[0]
    assert (round(s.page_width.cm, 2), round(s.page_height.cm, 2), round(s.left_margin.cm, 2)) == (21, 14.8, 2.35)

    tabs.get_by_text("插入", exact=True).click()
    lines.nth(2).click()
    page.keyboard.press("End")
    panel.locator("[title=表格]").click()
    menu.locator('[aria-label="4 列 × 3 行"]').hover()
    expect(menu.locator("button[data-fill]")).to_have_count(12)
    page.keyboard.press("Escape")
    panel.locator("[title=表格]").focus()
    for key in ("ArrowDown", "ArrowRight", "ArrowRight", "ArrowDown"):
        page.keyboard.press(key)
    expect(menu.locator("output")).to_have_text("3 列 × 2 行")
    page.keyboard.press("Enter")
    table = save().tables[0]
    assert (len(table.columns), len(table.rows)) == (3, 2)
    ed.locator(".wr-quick [title=撤销]").click()
    assert not save().tables
    panel.locator("[title=表格]").click()
    menu.get_by_text("插入表格…").click()
    dialog.locator("[name=cols]").fill("0")
    dialog.locator(".wr-primary").click()
    expect(dialog.locator('[role="alert"]')).to_be_visible()
    dialog.locator("[name=cols]").fill("6")
    dialog.locator("[name=rows]").fill("4")
    dialog.locator(".wr-primary").click()
    table = save().tables[0]
    assert (len(table.columns), len(table.rows)) == (6, 4)
    tabs.get_by_text("表格工具", exact=True).click()
    for title, option in (("垂直对齐", "垂直居中"), ("表格边框", "外侧框线"),
                          ("选择", "选择行"), ("单元格底纹", "淡蓝")):
        panel.locator(f'[title="{title}"]').click()
        menu.get_by_text(option, exact=True).click()
    table = save().tables[0]
    assert table.cell(0, 0)._tc.xpath("w:tcPr/w:vAlign/@w:val") == ["center"]
    assert table.cell(0, 0)._tc.xpath("w:tcPr/w:tcBorders/w:top/@w:val") == ["single"]
    assert all("DDEBF7" in c._tc.xml for c in table.rows[0].cells)
    assert not any("DDEBF7" in c._tc.xml for c in table.rows[1].cells)
    tabs.get_by_text("插入", exact=True).click()
    lines.nth(1).click()
    panel.locator("[title=符号]").click()
    menu.get_by_text("§", exact=True).click()
    doc = save()
    assert any("§" in p.text for p in doc.paragraphs)
    # Recreate only the test frame from the saved bytes. Neither host should
    # substitute the original source or its HTML projection on the next open.
    page.evaluate("""()=>{
        const f=document.querySelector("iframe"), host=f.stellaDocument;
        const bytes=Uint8Array.from(window.saved);
        host.read=async()=>({bytes,label:"版本 2",v:"v0002"});
        if(host.article)host.article.package=btoa(Array.from(bytes,x=>String.fromCharCode(x)).join(""));
        f.src="/static/document-editor/index.html?testReopen=1";
    }""")
    ed.wait_for_url("**/*testReopen=1")
    expect(ed.locator("#mount")).to_contain_text("§")
    ed.locator(".wr-pages").get_by_text("页面", exact=True).click()
    expect(ed.get_by_label("左边距（厘米）", exact=True)).to_have_value("2.35")
    ed.locator('[title="纸张大小"]').click()
    expect(ed.locator('.wp-menu [aria-checked="true"]')).to_contain_text("A5")
    page.keyboard.press("Escape")
    with page.expect_download() as copy:
        ed.locator("#download").click()
    reopened = Document(copy.value.path())
    assert (len(reopened.tables[0].columns), len(reopened.tables[0].rows)) == (6, 4)
    assert reopened.sections[0].orientation == WD_ORIENT.LANDSCAPE


def exercise(browser, api, kind, article, wps, source):
    encoded = b64encode(source).decode()
    label = "article" if article else "task"
    page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block")
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    snapshots, layouts = [], []

    def serve(route):
        request = route.request
        path = urlsplit(request.url).path
        if request.url.startswith("blob:" + ORIGIN):
            return route.continue_()
        if not request.url.startswith(ORIGIN + "/"):
            return route.abort()
        if path.startswith("/static/"):
            file = FRONTEND / path[8:]
            if file.is_file() and FRONTEND in file.resolve().parents:
                return route.fulfill(path=file)
            return route.fulfill(status=404)
        if path == "/":
            return route.fulfill(content_type="text/html", body="""<!doctype html><meta charset="utf-8">
              <style>*{margin:0;border:0}iframe{width:100vw;height:100vh}</style><iframe></iframe>
              <script>
              const f=document.querySelector('iframe'),raw='""" + encoded + """';
              const read=()=>Uint8Array.from(atob(raw),x=>x.charCodeAt(0));
              f.stellaDocument={title:'测试',agentKey:'codex',close(){},
                read:async()=>({bytes:read(),label:'版本 1',v:'v0001'}),
                save:async bytes=>{window.saved=bytes;return {v:'v0002',label:'版本 2'}}};
              if(""" + json.dumps(article) + """)f.stellaDocument.article={title:'测试',package:raw,native:true,
                html:'<p>网页文字不应覆盖 Word</p>',notes:async()=>[],
                save:async d=>{window.saved=Uint8Array.from(atob(d.package),x=>x.charCodeAt(0));return d.title}};
              f.src='/static/document-editor/index.html';
              </script>""")
        if path.startswith("/api/document-editor/"):
            assert path.split("/")[-1] not in ("word", "wps")
            if path.endswith("/preview"):
                assert wps
                snapshots.append(request.post_data_buffer)
            response = api.request(request.method, path, content=request.post_data_buffer,
                                   headers={k: v for k, v in request.headers.items()
                                            if k in ("content-type", "x-stella-tasks", "x-preview-ticket", "origin")})
            if not response.is_success:
                print(path, response.status_code, response.text[:240], flush=True)
            if path.endswith("/layout-check") and response.is_success:
                layouts.append(response.json())
            headers = {k: v for k, v in response.headers.items() if k.startswith("x-") or k == "content-type"}
            if not wps:
                headers.pop("x-stella-layout", None)
            return route.fulfill(status=response.status_code, headers=headers, body=response.content)
        return route.fulfill(json={})

    page.route("**/*", serve)
    page.goto(ORIGIN)
    ed = page.frames[1]
    ed.wait_for_selector(".docx-page")
    expect(ed.locator(".wr-pages button")).to_have_count(7)
    expect(ed.locator("#save")).to_be_enabled()
    expect(ed.locator("#mount")).to_contain_text("请核对付款日期")
    def check_layout(stage):
        if not wps:
            return
        expect(ed.locator("#word-layout")).to_have_text(
            re.compile("已核对|差异|待核对$|未完成|尚未"), timeout=30000)
        pages = ed.locator(".docx-page")
        lines = []
        for index in range(pages.count()):
            sheet = pages.nth(index)
            sheet.evaluate("p=>p.scrollIntoView({block:'center'})")
            sheet.locator(".docx-page-content .docx-line").first.wait_for(state="attached")
            lines.append(sheet.locator(".docx-page-content .docx-line").count())
        # Allow the scroll observer to compare the newly mounted pages.
        page.wait_for_timeout(310)
        pages.first.evaluate("p=>p.scrollIntoView({block:'start'})")
        result = ed.locator("#word-layout").inner_text()
        print(kind, label, stage, result, "编辑页行数", lines,
              "WPS 页数", layouts[-1]["total"] if layouts else None, flush=True)
        assert layouts and result.startswith("已核对"), result
        assert str(len(lines)) + "/" + str(len(lines)) + " 页" in result
        fonts = {font for sheet in layouts[-1]["pages"] for row in sheet["rows"] for font in row[5]}
        if fonts and all("PingFang" in font for font in fonts):
            if kind == "matched":
                assert "字体差异" not in result
            else:
                assert "字体差异" in result, result
                assert "仿宋 → 苹方" in ed.locator("#word-layout").get_attribute("title")
        if stage == "open":
            assert snapshots[0] == source
        return result

    check_layout("open")
    with page.expect_download() as copied:
        ed.locator("#download").click()
    assert copied.value.path().read_bytes() == source
    ed.get_by_text("请核对付款日期和金额。", exact=True).first.click()
    page.keyboard.press("Home")
    page.keyboard.insert_text("补充")
    ed.locator(".wr-panel [title=段落]").click()
    ed.locator(".wr-dialog").get_by_text("首行", exact=True).click()
    ed.locator(".wr-dialog").get_by_text("固定值", exact=True).click()
    ed.locator("[name=line]").fill("28")
    ed.locator("dialog .wr-primary").click()
    expect(ed.locator("dialog")).to_have_count(0)
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    out = bytes(page.evaluate("()=>Array.from(window.saved)"))
    with ZipFile(BytesIO(out)) as files:
        xml = files.read("word/document.xml").decode()
        changed = Document(BytesIO(out)).paragraphs[2]
        assert changed.paragraph_format.line_spacing == Pt(28)
        ind = changed._p.pPr.ind
        assert ind.get(qn("w:firstLine")) == "560" and ind.get(qn("w:hanging")) is None
        assert "overflowPunct" not in xml
        assert "补充" in xml and "headerReference" in xml and "footerReference" in xml
        if kind == "B":
            assert "tblHeader" in xml and 'w:orient="landscape"' in xml and xml.count("<w:sectPr") >= 3
        if kind in ("full", "matched"):
            assert "footnoteReference" in xml
            assert "本页脚注" in files.read("word/footnotes.xml").decode()
            assert b"blip" in files.read("word/header1.xml")
            with ZipFile(BytesIO(source)) as original:
                images = [n for n in original.namelist() if n.startswith("word/media/")]
                assert images and all(original.read(n) == files.read(n) for n in images)
    if not wps and kind in ("A", "full"):
        check_home(page, ed)
    if not wps and kind in ("A", "full", "B"):
        check_menus(page, ed, kind)
    if wps:
        ed.locator("#preview").click()
        expect(ed.locator("#sheet")).to_be_visible(timeout=30000)
        ed.locator("#back").click()
        check_layout("edited")
        assert snapshots[-1] == out
        ed.locator(".wr-pages").get_by_text("页面", exact=True).click()
        expect(ed.locator(".wr-panel [title=页边距]")).to_be_visible()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    if os.environ.get("STELLA_RUN_BROWSER_TESTS") != "1":
        raise SystemExit("Use STELLA_RUN_BROWSER_TESTS=1 on this command only")
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    parser.add_argument("--wps", action="store_true")
    parser.add_argument("--samples", nargs="+", choices=("A", "B", "blind", "full", "matched"), default=["full", "B"])
    args = parser.parse_args()
    app = FastAPI()
    app.include_router(document_editor.create_router())
    with sync_playwright() as p, TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50123)) as client:
        executable = os.environ.get("STELLA_TEST_BROWSER_PATH") if args.browser == "webkit" else None
        if executable:
            path = Path(executable).resolve(strict=True)
            assert path.name == "pw_run.sh" and path.parent.name.startswith("webkit-")
            assert path.parent.parent == Path(p.webkit.executable_path).resolve().parent.parent
        browser = getattr(p, args.browser).launch(headless=True, executable_path=executable)
        try:
            for sample in args.samples:
                source = fixture(sample)
                for is_article in (False, True):
                    exercise(browser, client, sample, is_article, args.wps, source)
        finally:
            browser.close()
    print("DOCX package checks passed. Layout comparisons are reported separately.")

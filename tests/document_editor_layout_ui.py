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


def check_drag(page, ed):
    """A lost pointerup must not turn a later hover into a range extension."""
    rows = ed.locator(".docx-page-content .docx-line")
    palette = ed.locator(".doc-quick-format")
    # Repeated drags starting at the same glyph are not double/triple clicks.
    row = rows.nth(2).bounding_box()
    y = row["y"] + row["height"] / 2
    selections = []
    for _ in range(3):
        page.mouse.move(row["x"] + 1, y)
        page.mouse.down()
        page.mouse.move(row["x"] + 71, y, steps=3)
        page.mouse.up()
        selections.append(ed.evaluate("getSelection().toString()"))
    assert len(set(selections)) == 1 and 0 < len(selections[0]) < 8, selections
    page.mouse.click(row["x"] + 35, y, click_count=3)
    assert "请核对付款日期和金额。" in ed.evaluate("getSelection().toString()")
    for cause in ("buttons", "lostpointercapture", "blur", "pointercancel"):
        # Start from a different line to avoid triggering word/paragraph clicks.
        rows.nth(3).click(position={"x": 12, "y": 8})
        first, second = (rows.nth(i).bounding_box() for i in (1, 2))
        ed.evaluate("""() => document.addEventListener('pointerdown', e => {
            window.dragPointer = e.pointerId;
        }, {capture:true, once:true})""")
        y = first["y"] + first["height"] / 2
        page.mouse.move(first["x"] + 1, y)
        page.mouse.down()
        try:
            page.mouse.move(first["x"] + 70, y, steps=4)
            expect(ed.locator(".word-selection i")).to_have_count(1)
            expect(palette).to_be_hidden()
            original = ed.evaluate("getSelection().toString()")
            assert original and "请核对" not in original
            ed.evaluate("""([cause, x, y]) => {
                const paper=document.querySelector('.docx-pages');
                const emit=(type,buttons)=>paper.dispatchEvent(new PointerEvent(type,{
                    pointerId:window.dragPointer,pointerType:'mouse',buttons,
                    clientX:x,clientY:y,bubbles:true,cancelable:true
                }));
                if(cause==='blur')window.dispatchEvent(new Event('blur'));
                else if(cause!=='buttons')emit(cause,1);
                emit('pointermove',cause==='buttons'?0:1);
                delete window.dragPointer;
            }""", [cause, second["x"] + 110, second["y"] + second["height"] / 2])
            expect(palette).to_be_visible()
            assert ed.evaluate("getSelection().toString()") == original, cause
        finally:
            page.mouse.up()
    rows.nth(3).click(position={"x": 12, "y": 8})


def check_ribbon_preview(page, ed):
    tabs = ed.locator(".wr-pages")
    fold = ed.locator(".wr-collapse")
    panel = ed.locator("#word-ribbon > .wr-panel")
    home = ed.locator(".wh-home")
    paper = ed.locator(".docx-page").first
    ed.locator(".docx-page-content .docx-line").first.click()
    fold.click()
    expect(home).to_be_hidden()
    top = paper.bounding_box()["y"]
    tabs.get_by_text("插入", exact=True).hover()
    expect(panel).to_have_attribute("aria-label", "插入功能")
    assert paper.bounding_box()["y"] == top
    panel.locator('[title=表格]').click()
    menu = ed.locator(".wh-menu")
    expect(menu).to_be_visible()
    menu.hover()
    page.wait_for_timeout(230)
    expect(panel).to_be_visible()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    page.mouse.move(300, 550)
    expect(panel).to_be_hidden()
    tabs.get_by_text("开始", exact=True).hover()
    expect(home).to_be_visible()
    assert paper.bounding_box()["y"] == top
    home.locator("[title=段落]").click()
    expect(ed.locator("dialog.wr-dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(ed.locator("dialog.wr-dialog")).to_have_count(0)
    page.mouse.move(300, 550)
    expect(home).to_be_hidden()
    tabs.get_by_text("页面", exact=True).hover()
    expect(panel).to_have_attribute("aria-label", "页面功能")
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    tabs.get_by_text("视图", exact=True).hover()
    expect(fold).to_have_attribute("aria-label", "固定功能区")
    fold.click()
    page.mouse.move(300, 550)
    expect(panel).to_have_attribute("aria-label", "视图功能")
    expect(fold).to_have_attribute("aria-label", "折叠功能区")
    tabs.get_by_text("开始", exact=True).click()


def check_toolbar_hints(page, ed, article):
    hint = ed.locator(".wr-toolbar-hint")
    assert hint.count() == 1 and hint.is_hidden()
    for selector, text in [
        (".wr-print", "打印（"), (".wc-open", "搜索功能（"),
        (".wr-extra [aria-label=查找和替换]", "查找和替换"),
        (".wr-extra [aria-label=显示或隐藏批注]", "显示或隐藏批注"),
        (".wr-extra [aria-label=专注编辑]", "专注编辑"),
        (".wr-collapse", "折叠功能区"), ("#preview", "定稿预览"),
        ("#office", "用 WPS 打开只读核对副本，30 分钟后尝试清理"),
        ("#download", "导出 DOCX"), ("#save", "保存文章" if article else "另存新版"), ("#close", "关闭"),
    ]:
        button = ed.locator(selector)
        assert not button.get_attribute("title")
        box = button.bounding_box()
        page.mouse.move(box["x"] + box["width"]/2, box["y"] + box["height"]/2)
        assert hint.is_visible() and text in hint.text_content(), selector
        bounds = hint.bounding_box()
        assert 0 <= bounds["x"] <= page.viewport_size["width"] - bounds["width"]
    page.mouse.move(500, 300)
    assert hint.is_hidden()
    ed.locator("#office").hover()
    page.keyboard.press("Escape")
    assert hint.is_hidden()
    page.mouse.move(500, 300)
    # Both updates must finish inside the event, even without a paint or timer.
    assert ed.locator("#office").evaluate("""button=>{
      const hint=document.querySelector('.wr-toolbar-hint');
      button.dispatchEvent(new PointerEvent('pointerover',{bubbles:true,pointerType:'mouse'}));
      const shown=!hint.hidden && hint.textContent.includes('WPS');
      button.dispatchEvent(new PointerEvent('pointerleave',{pointerType:'mouse'}));
      return shown && hint.hidden;
    }""")
    # The two ends of the toolbar are in different layers. Even a longer
    # save action must not steal the chevron's hit area or cover its divider.
    for width, label, office in [(1440, "保存到本机", False), (1190, "保存到本机", True),
                                 (1280, "暂存新版", False), (1600, "另存新版", True)]:
        page.set_viewport_size({"width": width, "height": 900})
        ed.evaluate("""([label,office])=>{
          document.querySelector('#save').textContent=label;
          document.querySelector('#office').hidden=!office;
        }""", [label, office])
        ed.wait_for_function("""()=>{
          const box=s=>document.querySelector(s).getBoundingClientRect();
          const gap=box('#preview').left-box('.wr-collapse').right;
          return gap>=12 && gap<=14 && box('.wr-pages').right<=box('.wr-extra').left &&
            box('.wr-quick').right+5<=box('.bar-identity').left;
        }""", timeout=2500)
        for selector in (".wr-collapse", "#preview", "#close"):
            assert ed.locator(selector).evaluate("""button=>{
              const {left,right,top,height}=button.getBoundingClientRect();
              return [left+3,right-3].every(x=>button.contains(document.elementFromPoint(x,top+height/2)));
            }"""), (width, selector)


def check_home(page, ed):
    home = ed.locator(".wh-home")
    tabs = ed.locator(".wr-pages")
    tabs.get_by_text("开始", exact=True).press("ArrowRight")
    expect(tabs.get_by_text("插入", exact=True)).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Home")
    expect(home).to_be_visible()
    panel = ed.locator("#word-ribbon > .wr-panel")
    tabs.get_by_text("视图", exact=True).click()
    expect(panel.get_by_role("group", name="显示", exact=True)).to_be_visible()
    for width in (1536, 1920):
        page.set_viewport_size({"width": width, "height": 900})
        # Center the controls as well as their surface, without an extra row of labels.
        gaps = panel.evaluate("""el=>{
            const rect=e=>e.getBoundingClientRect(), bar=rect(el);
            const [first,second]=el.children;
            const a=rect(first.firstElementChild), b=rect(first.lastElementChild);
            const next=rect(second.firstElementChild), end=rect(el.lastElementChild.lastElementChild);
            return [Math.abs(bar.left+bar.right-innerWidth), a.left-bar.left, bar.right-end.right,
                    b.left-a.right, next.left-b.right, bar.height-a.height];
        }""")
        center, left, right, inside, between, vertical = gaps
        assert center <= 2 and 0 < left <= 20 and 0 < right <= 20, gaps
        assert 0 <= inside <= 8 and inside < between <= 34 and 0 < vertical <= 16, gaps
    quiet = panel.get_by_role("button", name="精简视图", exact=True)
    before = panel.bounding_box()
    expect(quiet).to_have_attribute("aria-pressed", "true")
    expect(ed.locator("#paper-tools")).to_be_visible()
    expect(ed.locator("#rulers")).to_have_attribute("aria-pressed", "false")
    for name in ("preview", "download", "save", "close"):
        expect(ed.locator("#" + name)).to_be_in_viewport()
    marks = ed.locator(".docx-page-content").first.evaluate("""el=>{
        const painted=getComputedStyle(el,'::after');
        return [painted.backgroundImage.split('linear-gradient').length-1, painted.pointerEvents,
                painted.left, painted.right, painted.top, painted.bottom];
    }""")
    assert marks == [8, 'none', '-22px', '-22px', '-22px', '-22px'], marks
    quiet.click()
    expect(quiet).to_have_attribute("aria-pressed", "false")
    assert panel.bounding_box()["width"] == before["width"]
    quiet.click()
    page.set_viewport_size({"width": 520, "height": 640})
    expect(ed.locator(".wr-forward")).to_be_visible()
    panel.locator("[title=显示比例]").press("Tab")
    actual = panel.locator('[title="100%"]')
    expect(actual).to_be_focused()
    assert actual.evaluate("""el=>{
        const r=el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
    }""")
    tabs.get_by_text("开始", exact=True).click()
    page.set_viewport_size({"width": 760, "height": 640})
    compact = ed.locator(".wr-panel")
    expect(compact.locator("[title=编辑]")).to_be_in_viewport()
    compact.locator("[title=排版]").click()
    ed.get_by_role("menuitem", name="段落…", exact=True).click()
    expect(ed.locator("dialog.wr-dialog")).to_be_visible()
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 920, "height": 760})
    tabs.get_by_text("页面", exact=True).click()
    expect(compact.locator(".wr-margins input").first).to_be_in_viewport()
    assert compact.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.set_viewport_size({"width": 520, "height": 640})
    margin = compact.locator(".wr-margins input").first
    original = margin.input_value()
    margin.fill("1.83")
    ed.locator(".wr-forward").click()
    expect(ed.locator(".wr-backward")).to_be_visible()
    expect(margin).to_be_focused()
    ed.locator(".wr-backward").click()
    expect(margin).to_be_in_viewport()
    page.keyboard.press("Escape")
    expect(margin).to_have_value(original)
    tabs.get_by_text("开始", exact=True).click()
    for width in (1030, 1160, 1320, 1410, 1536, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        expect(home).to_be_visible()
        assert home.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), width
        expect(home.locator("[title=行距]")).to_be_in_viewport()
    check_ribbon_preview(page, ed)
    check_drag(page, ed)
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
    selected = ed.evaluate("getSelection().toString()")
    assert "示例公司" in selected
    paper = ed.locator(".docx-page").first.bounding_box()
    assert max(strips.evaluate_all("els=>els.map(el=>el.offsetWidth)")) < paper["width"] * .4
    dialog = ed.locator("dialog.wr-dialog")
    home.locator("[title=段落]").click()
    # WebKit can stall for seconds when its input method scans inert pages.
    # Retain the model highlight and keep outside clicks and focus out.
    expect(dialog).to_be_visible()
    expect(strips).to_have_count(0)
    expect(ed.locator(".docx-retained-selection-rect").first).to_be_attached()
    assert not ed.evaluate("document.querySelector('.docx-pages').contains(getSelection().anchorNode)")
    if page.context.browser.browser_type.name == "webkit" and ed.evaluate("/Mac/.test(navigator.platform)"):
        assert not dialog.evaluate("el=>el.matches(':modal')")
        page.keyboard.press("Tab")
        expect(dialog.locator("[title=对齐方式]")).to_be_focused()
        page.keyboard.press("Shift+Tab")
        expect(dialog.get_by_role("tab", name="缩进和间距")).to_be_focused()
        last = dialog.locator(".wr-primary")
        last.focus()
        page.keyboard.press("Tab")
        expect(dialog.get_by_label("关闭对话框")).to_be_focused()
        page.keyboard.press("Shift+Tab")
        expect(last).to_be_focused()
    assert dialog.evaluate("""el => {
        const pages = document.querySelector('.docx-pages');
        pages.focus({preventScroll:true});
        return el.contains(document.activeElement);
    }""")
    page.mouse.click(paper["x"] + 12, start["y"] + 4)
    expect(dialog).to_be_visible()
    dialog.get_by_role("tab", name="换行和分页").click()
    expect(dialog.get_by_label("与下段同页")).to_be_visible()
    dialog.get_by_role("tab", name="缩进和间距").click()
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    assert ed.evaluate("getSelection().toString()") == selected
    home.locator("[title=段落]").click()
    expect(dialog.locator("[title=特殊格式]")).to_have_text("多种格式")
    expect(dialog.locator("[title=行距]")).to_have_text("多种格式")
    dialog.locator("[title=行距]").click()
    dialog.locator(".wh-menu").get_by_text("固定值", exact=True).click()
    dialog.locator("[name=line]").fill("22")
    dialog.get_by_role("tab", name="换行和分页").click()
    dialog.locator("[name=line]").evaluate("""field => {
        field.observer = new MutationObserver(() => { field.rewritten = true });
        field.observer.observe(field, {attributes: true});
    }""")
    dialog.get_by_text("允许西文在单词中间换行").click()
    dialog.get_by_text("与下段同页").click()
    dialog.get_by_text("自动调整中文与数字的间距").click()
    assert dialog.locator("[name=line]").evaluate("""field => {
        field.observer.disconnect();
        return !field.rewritten && field.value === '22';
    }""")
    dialog.locator(".wr-primary").click()
    expect(dialog).not_to_be_visible()
    assert ed.evaluate("getSelection().toString()") == selected
    page.evaluate("window.saved=null")
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    paragraphs = Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)")))).paragraphs
    for index in (1, 2):
        para = paragraphs[index]
        assert para.paragraph_format.line_spacing == Pt(22)
        assert para.paragraph_format.keep_with_next
        assert para._p.xpath("w:pPr/w:wordWrap/@w:val") == ["0"]
        assert para._p.xpath("w:pPr/w:autoSpaceDN/@w:val") == ["0"]
    assert not paragraphs[1]._p.xpath("w:pPr/w:ind")
    assert paragraphs[2]._p.xpath("w:pPr/w:ind/@w:firstLineChars") == ["200"]
    assert not paragraphs[3]._p.xpath("w:pPr/w:wordWrap")
    ed.locator(".wr-quick [aria-label=撤销]").click()
    home.locator("[title=段落]").click()
    expect(dialog.locator("[title=行距]")).to_have_text("多种格式")
    dialog.get_by_role("tab", name="换行和分页").click()
    expect(dialog.get_by_label("与下段同页")).not_to_be_checked()
    expect(dialog.get_by_label("自动调整中文与数字的间距")).to_be_checked()
    page.keyboard.press("Escape")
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
    assert not changed._p.xpath("w:pPr/w:wordWrap")
    assert changed._p.xpath("./w:pPr/w:shd/@w:fill") == ["DDEBF7"]
    assert changed._p.xpath("./w:pPr/w:pBdr/w:bottom")
    assert not doc.paragraphs[3]._p.xpath("./w:pPr/w:pBdr")
    assert "double" in changed._p.xpath("./w:r/w:rPr/w:u/@w:val")


def check_tracking(page, ed):
    """Real text input, projections, non-destructive reopen and a grouped decision."""
    tabs, panel = ed.locator(".wr-pages"), ed.locator(".wr-panel")
    track = panel.locator("[title=修订]")
    rail = ed.locator(".wr-rail")
    body = ed.locator(".docx-page-content")
    line = body.locator(".docx-line").filter(has_text="核对付款日期")
    balloon = ed.locator(".wr-deletion-balloon")
    leader = ed.locator(".wr-deletion-leader")
    side, inline = "在批注框中显示删除内容", "以嵌入方式显示删除内容"

    def display(option, current=None):
        panel.locator("[title=显示标记]").click()
        menu = ed.locator(".wh-menu")
        if current:
            expect(menu.get_by_role("menuitemradio", name=current, exact=True)).to_be_checked()
        menu.get_by_text(option, exact=True).click()

    def check_balloon():
        expect(line).to_contain_text("务必核对付款日期")
        expect(line).not_to_contain_text("请")
        expect(balloon).to_be_in_viewport()
        expect(balloon).to_contain_text("Stella")
        expect(balloon).to_contain_text("请")
        expect(leader).to_have_count(1)
        content, note = body.first.bounding_box(), balloon.bounding_box()
        assert note["x"] >= content["x"] + content["width"] - 1

    body.get_by_text("请核对付款日期和金额。", exact=True).first.click()
    page.keyboard.press("Home")
    tabs.get_by_text("审阅", exact=True).click()
    track.click()
    expect(track).to_have_attribute("aria-pressed", "true")
    expect(ed.get_by_label("停止修订", exact=True)).to_be_visible()
    page.keyboard.press("Delete")
    panel.locator("[title=修订选项]").click()
    dialog = ed.locator("dialog.wr-dialog")
    dialog.get_by_label("修订人", exact=True).fill("示例审阅人")
    dialog.get_by_label("插入内容标记", exact=True).click()
    dialog.get_by_text("双下划线", exact=True).click()
    dialog.get_by_label("删除内容颜色", exact=True).click()
    dialog.get_by_text("灰色", exact=True).click()
    dialog.get_by_text("格式、移动与表格", exact=True).click()
    dialog.get_by_label("插入单元格底色", exact=True).click()
    dialog.get_by_text("淡绿", exact=True).click()
    dialog.get_by_text("确定", exact=True).click()
    expect(dialog).to_have_count(0)
    page.keyboard.insert_text("务必")
    check_balloon()
    display("简单标记", side)
    expect(balloon).to_have_count(0)
    expect(leader).to_have_count(0)
    expect(body.first).to_contain_text("务必核对付款日期")
    display("原始状态（只读）")
    expect(balloon).to_have_count(0)
    expect(body.first).to_contain_text("请核对付款日期")
    expect(track).to_be_disabled()
    page.keyboard.press("Delete")
    ed.get_by_label("返回编辑", exact=True).click()
    expect(track).to_have_attribute("aria-pressed", "true")
    expect(body.first).to_contain_text("务必核对付款日期")
    display("最终状态（隐藏标记）")
    expect(balloon).to_have_count(0)
    expect(body.first).to_contain_text("务必核对付款日期")
    display("显示所有修订")
    check_balloon()
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    source = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)"))))
    assert source._element.xpath("//w:del//w:delText/text()") == ["请"]
    assert source._element.xpath("//w:ins//w:t/text()") == ["务必"]
    assert source._element.xpath("//w:del/@w:author") == ["Stella"]
    assert source._element.xpath("//w:ins/@w:author") == ["示例审阅人"]
    # Placement is a local viewing preference. It must survive a fresh
    # editor instance without marking the document as changed.
    display(inline, side)
    expect(balloon).to_have_count(0)
    expect(leader).to_have_count(0)
    expect(line).to_contain_text("请")
    expect(line).to_contain_text("务必")
    expect(ed.locator("#dirty")).to_have_text("已保存")
    page.evaluate("""()=>{
        const frame=document.querySelector("iframe"),host=frame.stellaDocument;
        const bytes=Uint8Array.from(window.saved);
        host.read=async()=>({bytes,label:"版本 2",v:"v0002"});
        if(host.article)host.article.package=btoa(Array.from(bytes,x=>String.fromCharCode(x)).join(""));
        frame.src="/static/document-editor/index.html?tracked=1";
    }""")
    ed.wait_for_url("**/*tracked=1")
    expect(line).to_contain_text("请")
    expect(line).to_contain_text("务必")
    expect(balloon).to_have_count(0)
    tabs.get_by_text("审阅", exact=True).click()
    display(side, inline)
    check_balloon()
    expect(ed.locator("#dirty")).to_have_text("已保存")
    panel.locator("[title=修订选项]").click()
    expect(dialog.get_by_label("修订人", exact=True)).to_have_value("Stella")
    expect(dialog.get_by_label("插入内容标记", exact=True)).to_contain_text("双下划线")
    dialog.get_by_text("取消", exact=True).click()
    page.keyboard.press("Control+Shift+e")
    expect(track).to_have_attribute("aria-pressed", "true")
    panel.locator("[title=查看修订]").click()
    expect(rail).to_contain_text("务必")
    rail.get_by_label("筛选修订人", exact=True).click()
    ed.locator(".wh-menu").get_by_text("示例审阅人", exact=True).click()
    expect(rail.locator(".wr-change-card")).to_have_count(1)
    expect(rail.locator(".wr-change-card")).to_contain_text("务必")
    rail.get_by_text("拒绝筛选结果", exact=True).click()
    expect(rail).to_contain_text("无匹配项")
    rail.get_by_text("无匹配项，清除筛选", exact=True).click()
    expect(rail.locator(".wr-change-card")).to_have_count(1)
    expect(rail.locator(".wr-change-card")).to_contain_text("请")
    ed.locator(".wr-quick [aria-label=撤销]").click()
    rail.get_by_text("刷新列表", exact=True).click()
    expect(rail).to_contain_text("务必")
    rail.get_by_text("全部拒绝", exact=True).click()
    expect(rail).to_contain_text("暂无待处理的文字修订")
    expect(balloon).to_have_count(0)
    expect(body.first).to_contain_text("请核对付款日期")
    ed.locator(".wr-quick [aria-label=撤销]").click()
    rail.get_by_text("刷新列表", exact=True).click()
    expect(rail).to_contain_text("务必")
    rail.get_by_text("全部接受", exact=True).click()
    expect(rail).to_contain_text("暂无待处理的文字修订")
    expect(balloon).to_have_count(0)
    ed.get_by_label("停止修订", exact=True).click()
    expect(track).to_have_attribute("aria-pressed", "false")
    page.evaluate("window.saved=null")
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    final = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)"))))
    assert not final._element.xpath("//w:del|//w:ins")
    assert "务必核对付款日期和金额。" in [p.text for p in final.paragraphs]

    # Simulate receiving a DOCX with tracking already requested by its author.
    # Merely entering review mode in Stella must not set this file preference.
    assert not final.settings.element.xpath("w:trackRevisions")
    final.settings.element.append(OxmlElement("w:trackRevisions"))
    flagged = BytesIO()
    final.save(flagged)
    page.evaluate("""encoded=>{
        const frame=document.querySelector("iframe"),host=frame.stellaDocument;
        host.read=async()=>({bytes:Uint8Array.from(atob(encoded),c=>c.charCodeAt(0)),label:"版本 3",v:"v0003"});
        if(host.article)host.article.package=encoded;
        frame.src="/static/document-editor/index.html?tracked=2";
    }""", b64encode(flagged.getvalue()).decode())
    ed.wait_for_url("**/*tracked=2")
    expect(ed.get_by_label("停止修订", exact=True)).to_be_visible()
    expect(body.first).to_contain_text("务必核对付款日期")
    # Two deletions on the same line need distinct, non-overlapping callouts.
    line.click()
    page.keyboard.press("Home")
    page.keyboard.press("Delete")
    page.keyboard.press("End")
    page.keyboard.press("Backspace")
    expect(line).to_have_text("必核对付款日期和金额")
    expect(balloon).to_have_count(2)
    expect(leader).to_have_count(2)
    first, last = (balloon.filter(has_text=t).bounding_box() for t in ("务", "。"))
    assert first["y"] + first["height"] <= last["y"] + 1
    balloon.filter(has_text="。").click()
    current = rail.locator(".wr-change-card[aria-current=true]")
    expect(current.locator("del")).to_have_text("。")
    current.get_by_text("拒绝", exact=True).click()
    expect(line).to_have_text("必核对付款日期和金额。")
    expect(balloon).to_have_count(1)
    expect(balloon).to_contain_text("务")
    ed.locator(".wr-quick [aria-label=撤销]").click()
    expect(balloon).to_have_count(2)


def paper_sample():
    doc = Document(BytesIO(fixture("full")))
    for paragraph in doc.paragraphs[:2]:
        for run in paragraph.runs:
            run.font.name = "黑体"
            run._r.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
            run.bold = True
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def check_editor_pdf(page, ed, kind, started):
    """Exercise the actual offline renderer, including unmounted pages and header pictures."""
    import fitz

    with page.expect_response("**/api/document-editor/preview", timeout=55000) as result:
        ed.locator("#preview").click()
    response = result.value
    assert response.ok and response.headers["x-preview-engine"] == "Stella"
    assert response.headers["x-stella-signature"] == response.request.headers["x-stella-expected"]
    expect(ed.locator("#sheet")).to_be_visible()
    with page.expect_download() as download:
        ed.locator("#pdf").click()
    data = download.value.path().read_bytes()
    assert data == response.body()
    with fitz.open(stream=data, filetype="pdf") as pdf:
        assert len(pdf) == int(response.headers["x-stella-pages"]) >= 2
        assert "民事起诉状" in pdf[0].get_text()
        assert "本页脚注为格式测试" in pdf[0].get_text()
        assert "具状人" in pdf[-1].get_text()
        for sheet in pdf:
            assert sheet.get_images() and "示例律师事务所" in sheet.get_text()
            assert str(sheet.number + 1) in sheet.get_text().splitlines()
        files = {face.path.name.lower() for face in document_editor._font_sources().values()}
        for file, name in (("fangsong.ttf", "FangSong"), ("simhei.ttf", "SimHei")):
            if file in files:
                assert any(font[3].endswith(name) and pdf.extract_font(font[0])[3] for font in pdf[0].get_fonts())
    ed.locator("#back").click()
    ed.locator(".wr-pages").get_by_text("工具", exact=True).click()
    with page.expect_download() as direct:
        ed.locator(".wr-panel").get_by_text("导出 PDF", exact=True).click()
    assert direct.value.path().read_bytes() == data


def check_duplex_numbers(page, ed, kind, started):
    def saved_section():
        page.evaluate("window.saved=null")
        ed.locator("#save").click()
        page.wait_for_function("!!window.saved")
        return Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)")))).sections[0]

    ed.locator(".wr-pages").get_by_text("页面", exact=True).click()
    ed.locator(".wr-panel [title=页码]").click()
    ed.locator(".wh-menu").get_by_text("样式与位置…").click()
    dialog = ed.locator("dialog.wr-dialog")
    dialog.locator("[name=style]").select_option("section")
    dialog.get_by_role("button", name="双面外侧", exact=True).click()
    dialog.locator(".wr-primary").click()
    expect(dialog).to_have_count(0)
    section = saved_section()
    for foot, align in ((section.footer, "right"), (section.even_page_footer, "left")):
        assert foot._element.xpath(".//w:jc/@w:val") == [align]
        assert [s.strip() for s in foot._element.xpath(".//w:instrText/text()")] == ["PAGE", "SECTIONPAGES"]
        assert foot.paragraphs[0].text == " / "
    ed.locator(".wr-quick [aria-label=撤销]").click()
    original = saved_section()
    assert original.footer._element.xpath(".//w:fldSimple/@w:instr") == ["PAGE"]
    assert "SECTIONPAGES" not in original.even_page_footer._element.xml
    assert original.header.paragraphs[0].text == "示例文稿 · 匿名测试"


def duplex_sample():
    doc = Document(BytesIO(fixture("A")))
    doc.settings.odd_and_even_pages_header_footer = True
    doc.sections[0].even_page_footer.paragraphs[0].text = ""
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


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
    lines.nth(2).click(button="right")
    ed.locator('[data-slot="paragraph.dialog"]').click()
    expect(dialog.get_by_role("tab", name="缩进和间距")).to_be_visible()
    expect(dialog.locator("[name=firstLine]")).to_have_value("2")
    dialog.locator('[title="大纲级别"]').click()
    dialog.locator(".wh-menu").get_by_text("3 级", exact=True).click()
    dialog.locator('[title="段前单位"]').click()
    dialog.locator(".wh-menu").get_by_text("行", exact=True).click()
    dialog.locator("[name=before]").fill("0.5")
    dialog.get_by_text("制表位…").click()
    dialog.locator('[aria-label="位置（厘米）"]').fill("4.5")
    dialog.get_by_text("设置", exact=True).click()
    dialog.locator(".wr-primary").click()
    para = save().paragraphs[2]
    assert para._p.xpath("w:pPr/w:outlineLvl/@w:val") == ["2"]
    assert para._p.xpath("w:pPr/w:spacing/@w:beforeLines") == ["50"]
    assert para._p.xpath("w:pPr/w:tabs/w:tab/@w:pos") == ["2551"]
    ed.locator(".wr-quick [aria-label=撤销]").click()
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
                expect(dialog.locator(".pn-sample output")).to_contain_text("VII")
            dialog.locator(".wr-primary").click()
            expect(dialog).to_have_count(0)
        sections = save().sections
        assert [s._sectPr.xpath('w:pgNumType/@w:start') for s in sections] == [["7"], [], []]
        assert all(s._sectPr.xpath('w:pgNumType/@w:fmt') == ["upperRoman"] for s in sections)
        panel.locator("[title=页眉]").click()
        panel.locator("[title=后一节]").click()
        expect(ed.locator('.docx-page[data-page-index="1"] [data-docx-hf-active]')).to_be_in_viewport()
        expect(panel.get_by_label("页眉同前节")).to_be_checked()
        panel.get_by_label("页眉同前节").click()
        expect(panel.get_by_label("页眉同前节")).not_to_be_checked()
        panel.get_by_label("页脚下边距").fill("1.8")
        page.keyboard.press("Enter")
        sections = save().sections
        assert [s.header.is_linked_to_previous for s in sections] == [False, False, True]
        assert [round(s.footer_distance.cm, 2) for s in sections] == [1.27, 1.80, 1.27]
        panel.locator("[title=关闭]").click()
        expect(tabs.get_by_text("页面", exact=True)).to_have_attribute("aria-pressed", "true")
        return

    if kind == "full":
        header = ed.locator('[data-docx-hf="header"]').first
        header.dblclick()
        expect(tabs.get_by_text("页眉页脚", exact=True)).to_have_attribute("aria-pressed", "true")
        expect(ed.locator(".docx-hf-chrome")).to_be_hidden()
        expect(ed.locator(".hf-guide")).to_contain_text("插入页码")
        page.set_viewport_size({"width": 520, "height": 760})
        expect(ed.locator(".wr-forward")).to_be_visible()
        assert panel.locator("[title=关闭]").evaluate("""el=>{
            const r=el.getBoundingClientRect();
            return [r.left+2,r.right-2].every(x=>el.contains(document.elementFromPoint(x,r.y+r.height/2)));
        }""")
        for width in (1030, 1160, 1390, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            assert panel.evaluate("el=>el.scrollWidth<=el.clientWidth+1"), width
        panel.get_by_label("页眉上边距").fill("1.5")
        page.keyboard.press("Enter")
        panel.locator("[title=页眉横线]").click()
        menu.get_by_text("双实线").click()
        panel.locator("[title=页眉页脚切换]").click()
        guide = ed.locator(".hf-guide")
        expect(guide.get_by_text("删除页码")).to_be_in_viewport()
        guide.get_by_text("删除页码").click()
        guide.locator("[title=插入页码]").click()
        assert menu.evaluate("el=>el.getBoundingClientRect().bottom < innerHeight-25")
        menu.get_by_text("第 X 页，共 Y 页").click()
        section = save().sections[0]
        assert round(section.header_distance.cm, 2) == 1.5
        assert section.header.paragraphs[0]._p.xpath("w:pPr/w:pBdr/w:bottom/@w:val") == ["double"]
        assert "blip" in section.header._element.xml
        assert [s.strip() for s in section.footer._element.xpath(".//w:instrText/text()")] == ["PAGE", "NUMPAGES"]
        assert "页，共" in section.footer._element.xml
        guide.locator("[title=页码设置]").click()
        menu.get_by_text("样式与位置…").click()
        dialog.locator("[name=style]").select_option("fraction")
        dialog.get_by_role("button", name="右侧", exact=True).click()
        dialog.locator(".wr-primary").click()
        expect(dialog).to_have_count(0)
        changed = save().sections[0]
        assert changed.footer._element.xpath(".//w:jc/@w:val") == ["right"]
        assert [s.strip() for s in changed.footer._element.xpath(".//w:instrText/text()")] == ["PAGE", "NUMPAGES"]
        assert changed.footer.paragraphs[0].text == " / "
        assert "blip" in changed.header._element.xml
        ed.locator(".wr-quick [aria-label=撤销]").click()
        assert "页，共" in save().sections[0].footer._element.xml
        guide.get_by_text("删除页码").click()
        assert "页，共" not in save().sections[0].footer._element.xml
        ed.locator(".wr-quick [aria-label=撤销]").click()
        expect(guide).to_contain_text("删除页码")
        page.keyboard.press("Escape")
        expect(guide).to_have_count(0)
        expect(tabs.get_by_text("页面", exact=True)).to_have_attribute("aria-pressed", "true")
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
    ed.locator(".wr-quick [aria-label=撤销]").click()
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
    if kind == "full":
        cell = ed.locator(".docx-table-cell").first
        cell.click()
        page.keyboard.insert_text("工程进度")
        cell.click(button="right")
        context = ed.locator(".article-context-menu,.word-context-menu").first
        context.get_by_text("自动调整", exact=True).hover()
        ed.get_by_text("根据内容调整表格", exact=True).last.click()
        fitted = save().tables[0]
        assert fitted.columns[0].width > fitted.columns[1].width
        for choice in ("根据窗口调整表格", "表格智能布局", "平均分布各列", "平均分布各行"):
            panel.locator("[title=自动调整]").click()
            menu.get_by_text(choice, exact=True).click()
        panel.locator("[title=表格属性]").click()
        dialog.get_by_text("居中", exact=True).click()
        dialog.locator("[name=width]").fill("12")
        dialog.locator(".wr-primary").click()
        expect(dialog).to_have_count(0)
        tabs.get_by_text("表格样式", exact=True).click()
        panel.locator("[title=蓝灰表头]").click()
        styled = save().tables[0]
        assert all("DCE8F5" in c._tc.xml for c in styled.rows[0].cells)
        ed.locator(".wr-quick [aria-label=撤销]").click()
        assert all("DDEBF7" in c._tc.xml for c in save().tables[0].rows[0].cells)
        ed.locator(".wr-quick [aria-label=重做]").click()
        for title, choice in (("线型", "双实线"), ("线宽", "1 磅"), ("线条颜色", "深蓝色"), ("边框", "外侧框线")):
            panel.locator(f'[title="{title}"]').click()
            menu.get_by_text(choice, exact=True).click()
        edge = save().tables[0].cell(0, 0)._tc
        for key, value in (("val", "double"), ("sz", "8"), ("color", "254A75")):
            assert edge.xpath(f"w:tcPr/w:tcBorders/w:top/@w:{key}") == [value]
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
    if kind == "full":
        assert "页，共" in reopened.sections[0].footer._element.xml
        assert "blip" in reopened.sections[0].header._element.xml
        saved_table = reopened.tables[0]
        assert saved_table.cell(0, 0).text == "工程进度"
        assert saved_table._tbl.xpath("w:tblPr/w:jc/@w:val") == ["center"]
        assert all(abs(col.width.cm - 2) < .01 for col in saved_table.columns)
        assert saved_table._tbl.xpath("w:tr/w:trPr/w:trHeight/@w:hRule") == ["atLeast"] * 4
        assert all("DCE8F5" in c._tc.xml for c in saved_table.rows[0].cells)
    assert (len(reopened.tables[0].columns), len(reopened.tables[0].rows)) == (6, 4)
    assert reopened.sections[0].orientation == WD_ORIENT.LANDSCAPE


def check_input(page, ed):
    """Check the saved package as well as the search UI in both hosts."""
    ed.locator(".docx-page-content .docx-line").first.click()
    page.keyboard.press("Control+h")
    query = ed.get_by_label("查找内容", exact=True)
    expect(query).to_be_focused()
    query.fill("核对标点")
    query.press("Enter")  # do not wait for the debounced search
    summary = ed.locator(".wf-summary")
    expect(summary).to_contain_text("1 / 28")
    expect(query).to_be_focused()
    expect(ed.locator("#dirty")).to_have_text("已保存")
    value = ed.get_by_label("替换为", exact=True)
    value.fill("重新核对标点")
    page.keyboard.down("Enter")
    page.keyboard.down("Enter")
    page.keyboard.up("Enter")
    expect(summary).to_contain_text("2 / 28")
    expect(value).to_be_focused()
    all_matches = ed.get_by_role("button", name="全部替换", exact=True)
    all_matches.click()
    confirm = ed.get_by_role("button", name="确认替换", exact=True)
    expect(confirm).to_be_visible()
    query.fill("不存在的短语")
    expect(confirm).to_have_count(0)
    expect(summary).to_contain_text("未找到匹配项")
    expect(all_matches).to_be_disabled()
    query.fill("测试")
    expect(summary).to_contain_text("共 30 处")  # includes header and footnote
    ed.locator('.wf-scopes [aria-label="仅正文"]').click()
    expect(summary).to_contain_text("共 28 处")
    query.fill("核对标点")
    value.fill("校对符号")
    all_matches.click()
    expect(ed.locator(".wf-confirm")).to_contain_text("仅正文 · 替换 28 处")
    page.keyboard.press("Escape")
    expect(confirm).to_have_count(0)
    expect(value).to_be_focused()
    all_matches.click()
    confirm.click()
    expect(summary).to_contain_text("已替换 28 处")
    ed.locator(".wr-quick [aria-label=撤销]").click()
    expect(summary).to_contain_text("共 28 处")
    ed.locator(".wr-quick [aria-label=重做]").click()
    expect(summary).to_contain_text("未找到匹配项")
    page.keyboard.press("Escape")
    expect(ed.locator(".wr-found")).to_have_count(0)
    tabs = ed.locator(".wr-pages")
    tabs.get_by_text("页面", exact=True).click()
    ed.locator(".wr-margins input").first.fill("2.89")
    tabs.get_by_text("开始", exact=True).click()
    tabs.get_by_text("页面", exact=True).click()
    bottom = ed.get_by_label("下边距（厘米）", exact=True)
    page.evaluate("window.saved=null")
    original = bottom.input_value()
    bottom.fill("2.123")
    bottom.press("Enter")
    expect(bottom).to_have_value(original)
    expect(ed.locator("#status")).to_contain_text("最多保留两位小数")
    bottom.fill("35")
    bottom.press("Control+s")
    expect(bottom).to_be_focused()
    expect(bottom).to_have_value("35")
    assert not page.evaluate("!!window.saved")
    bottom.fill("2.52")
    bottom.press("Control+s")
    page.wait_for_function("!!window.saved")
    doc = Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)"))))
    assert abs(doc.sections[0].top_margin.cm - 2.89) < .01
    assert abs(doc.sections[0].bottom_margin.cm - 2.52) < .01
    body = "".join(p.text for p in doc.paragraphs)
    assert body.count("校对符号") == 28 and body.count("重新校对符号") == 1
    assert "核对标点" not in body

    # Dragging the stationary ruler must write the chosen margin to the DOCX,
    # including when its scale differs from the paper in a short window.
    page.set_viewport_size({"width": 1190, "height": 520})
    rulers = ed.locator("#rulers")
    if rulers.get_attribute("aria-pressed") != "true":
        rulers.click()
    ed.get_by_label("整页纵标尺", exact=True).click()
    handle = ed.locator(".docx-ruler-marker-bottomMargin")
    expect(handle).to_be_in_viewport()
    rect = handle.bounding_box()
    x, y = rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2
    for interrupt in ("Escape", "blur"):
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x, y - 12, steps=5)
        expect(ed.locator(".wr-ruler-side > span")).to_be_visible()
        if interrupt == "Escape":
            page.keyboard.press("Escape")
        else:
            ed.evaluate("window.dispatchEvent(new Event('blur'))")
        page.mouse.up()
        expect(ed.locator(".wr-ruler-side > span")).to_have_count(0)
        expect(bottom).to_have_value("2.52")
        expect(handle).to_be_in_viewport()
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y - 12, steps=5)
    page.mouse.up()
    expect(bottom).not_to_have_value("2.52")
    changed = float(bottom.input_value())
    assert changed > 2.52
    page.evaluate("window.saved=null")
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    after = Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)"))))
    assert abs(after.sections[0].bottom_margin.cm - changed) < .01
    assert after.sections[0].top_margin == doc.sections[0].top_margin
    ed.locator(".wr-quick [aria-label=撤销]").click()
    expect(bottom).to_have_value("2.52")
    ed.locator("#close").click()
    choices = ed.locator("#shelf button")
    expect(choices.first).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(choices.last).to_be_focused()
    page.keyboard.press("Control+Enter")
    expect(choices.last).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(choices.first).to_be_focused()
    page.keyboard.press("Escape")
    expect(ed.locator("#shelf")).to_be_hidden()
    # Explicitly exit the dirty fixture through the editor so WebKit can
    # release its beforeunload guard before the test context is destroyed.
    ed.locator("#close").click()
    choices.last.click()
    page.wait_for_function("window.fixtureClosed === true")
    expect(ed.locator(".docx-page")).to_have_count(0)


def find_sample():
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "待校 · 页眉"
    doc.add_paragraph("请核对付款日期和金额。")
    doc.add_paragraph("首笔、二笔、三笔")
    doc.add_paragraph("保密").add_run("保密").font.hidden = True
    partial = doc.add_paragraph("保")
    partial.add_run("密").font.hidden = True
    for i in range(32):
        doc.add_paragraph(f"第{i+1}条待校")
    doc.add_page_break()
    for _ in range(40):
        doc.add_paragraph("甲" * 51)
    doc.add_paragraph("末段甲")
    doc.add_paragraph("尾段甲")
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def check_find(page, ed, kind, started):
    """A subset must never expand to all stories, even when the results change."""
    def save():
        page.evaluate("window.saved=null")
        ed.locator("#save").click()
        page.wait_for_function("!!window.saved")
        return Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)"))))

    ed.locator(".docx-page-content .docx-line").first.click()
    page.keyboard.press("Control+h")
    query = ed.get_by_label("查找内容", exact=True)
    value = ed.get_by_label("替换为", exact=True)
    status = ed.locator(".wf-summary")
    pane = ed.locator(".wf-pane")
    query.fill("待校")
    expect(status).to_contain_text("共 33 处")
    value.fill("已核")
    pane.get_by_text("勾选替换", exact=True).click()
    first = pane.get_by_label("选择第 1 处", exact=True)
    first.check()
    expect(pane.locator(".wf-preview")).to_contain_text("已核")
    pane.get_by_text("下一组", exact=True).click()
    pane.get_by_label("选择第 32 处", exact=True).check()
    pane.get_by_text("替换所选（2）", exact=True).click()
    expect(pane.locator(".wf-confirm")).to_contain_text("正文 2 处")
    pane.get_by_text("确认替换", exact=True).click()
    expect(status).to_contain_text("已替换 2 处")
    doc = save()
    assert [p.text for p in doc.paragraphs if "已核" in p.text] == ["第1条已核", "第32条已核"]
    assert doc.sections[0].header.paragraphs[0].text == "待校 · 页眉"
    ed.locator(".wr-quick [aria-label=撤销]").click()
    expect(status).to_contain_text("共 33 处")
    first.check()
    pane.get_by_text("替换所选（1）", exact=True).click()
    query.fill("笔")
    expect(pane.locator(".wf-confirm")).to_have_count(0)
    expect(pane.get_by_text("替换所选（0）", exact=True)).to_be_disabled()
    expect(status).to_contain_text("共 3 处")
    pane.get_by_text("退出勾选", exact=True).click()
    # The confirmed action cannot survive switching between editing and tracking.
    pane.get_by_text("全部替换", exact=True).click()
    ed.locator(".wr-pages").get_by_text("审阅", exact=True).click()
    ed.locator(".wr-panel [title=显示标记]").click()
    ed.locator(".wh-menu").get_by_text("原始状态（只读）", exact=True).click()
    expect(pane.locator(".wf-confirm")).to_have_count(0)
    expect(value).to_have_count(0)
    ed.get_by_label("返回编辑", exact=True).click()
    pane.get_by_text("全部替换", exact=True).click()
    ed.locator(".wr-panel [title=修订]").click()
    expect(pane.locator(".wf-confirm")).to_have_count(0)
    expect(status).to_contain_text("共 3 处")
    pane.get_by_text("勾选替换", exact=True).click()
    first.check()
    pane.get_by_label("选择第 3 处", exact=True).check()
    value.fill("批次")
    pane.get_by_text("替换所选（2）", exact=True).click()
    expect(pane.locator(".wf-confirm")).to_contain_text("修订模式")
    pane.get_by_text("确认替换", exact=True).click()
    expect(status).to_contain_text("已替换 2 处")
    tracked = save().paragraphs[1]._p
    assert tracked.xpath("w:del//w:delText/text()") == ["笔", "笔"]
    assert tracked.xpath("w:ins//w:t/text()") == ["批次", "批次"]
    assert "二笔" in "".join(tracked.xpath("w:r/w:t/text()"))
    ed.locator(".wr-quick [aria-label=撤销]").click()
    pane.get_by_text("退出勾选", exact=True).click()
    value.fill("")
    query.press("Enter")
    for position in (2, 3):
        value.press("Enter")
        expect(status).to_contain_text(f"{position} / 3")
    value.press("Enter")
    expect(status).to_contain_text("已到末尾")
    doc = save()
    assert "".join(doc.paragraphs[1]._p.xpath("w:del//w:delText/text()")) == "笔笔笔"
    assert all("已核" not in p.text for p in doc.paragraphs)
    ed.locator(".wr-panel [title=修订]").click()
    query.fill("保密")
    expect(status).to_contain_text("共 3 处")
    value.fill("可见")
    pane.get_by_text("全部替换", exact=True).click()
    expect(pane.locator(".wf-confirm")).to_contain_text("跳过 2 处")
    pane.get_by_text("确认替换", exact=True).click()
    expect(status).to_contain_text("已替换 1 处，跳过 2 处")
    doc = save()
    assert [p.text for p in doc.paragraphs[2:4]] == ["可见保密", "保密"]
    assert doc.paragraphs[2].runs[-1].font.hidden
    value.press("Escape")
    # Over 2,000 prior hits, but only two in the original multi-paragraph selection.
    ed.locator(".docx-editor__scroll-container").evaluate("el=>el.scrollTop=el.scrollHeight")
    ed.locator(".docx-page-content").get_by_text("末段甲", exact=True).last.click()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+ArrowDown")
    page.keyboard.press("Shift+End")
    page.keyboard.press("Control+h")
    query.fill("甲")
    query.press("Enter")
    expect(status).to_contain_text("1 / 2000+")
    pane.locator('.wf-scopes [aria-label="选区"]').click()
    expect(status).to_contain_text("共 2 处")
    value.fill("乙")
    pane.get_by_text("全部替换", exact=True).click()
    pane.get_by_text("确认替换", exact=True).click()
    expect(status).to_contain_text("已替换 2 处")
    doc = save()
    assert [p.text for p in doc.paragraphs[-3:]] == ["甲" * 51, "末段乙", "尾段乙"]


def review_sample():
    doc = Document()
    section = doc.sections[0]
    doc.settings.odd_and_even_pages_header_footer = True
    section.header.paragraphs[0].text = "常规内容"
    section.even_page_header.paragraphs[0].text = "偶数内容"
    start = OxmlElement("w:pgNumType")
    start.set(qn("w:start"), "2")
    section._sectPr.append(start)
    for i, text in enumerate(["价款500元人民币", "价款", "500元", "人民币", "请核对付款日期和金额。", "甲方签约。乙方付款。"]):
        doc.add_paragraph(text).paragraph_format.space_before = Pt(12 if i == 0 else 24)
    doc.add_paragraph("111")
    # Independent deletion and a non-text revision. A decision on the newly
    # created replacement must preserve both, even after undo.
    p = doc.add_paragraph("另计")
    for kind, child, number in (("del", "delText", "11"), ("ins", "tab", "12")):
        wrapper = OxmlElement("w:" + kind)
        wrapper.set(qn("w:id"), number)
        wrapper.set(qn("w:author"), "审稿人")
        run = OxmlElement("w:r")
        leaf = OxmlElement("w:" + child)
        if kind == "del":
            leaf.text = "原定"
        run.append(leaf)
        wrapper.append(run)
        p._p.append(wrapper)
        p.add_run("费用" if kind == "del" else "待核")
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def sequence_sample(*, duplicate=False, dense=False):
    doc = Document()
    doc.settings.element.append(OxmlElement("w:trackRevisions"))
    doc.add_paragraph("请核对付款日期和金额。")
    line = doc.add_paragraph("第一项")
    for i in range(75 if dense else 2 if duplicate else 4):
        if i and not dense and not duplicate:
            line = doc.add_paragraph(f"第{'一二三四'[i]}项")
        change = OxmlElement("w:del")
        change.set(qn("w:id"), str(1 if duplicate else i + 1))
        change.set(qn("w:author"), "甲" if duplicate else "甲乙"[i % 2])
        change.set(qn("w:date"), "2026-01-05T09:32:00Z")
        run = OxmlElement("w:r")
        value = OxmlElement("w:delText")
        value.text = f"金额{i+1}" if dense else "原价" if i < 3 else "含税原价"
        run.append(value)
        change.append(run)
        line._p.append(change)
        if not duplicate:
            line.add_run("。")
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def check_revision_sequence(page, ed, kind, started):
    ed.locator(".docx-line").filter(has_text="第二项").first.click()
    page.keyboard.press("Home")
    ed.locator(".wr-pages").get_by_text("审阅", exact=True).click()
    panel, rail = ed.locator(".wr-panel"), ed.locator(".wr-rail")
    current = rail.locator(".wr-change-card[aria-current=true]")
    balloon = ed.locator(".wr-deletion-balloon")
    panel.get_by_text("下一处", exact=True).click()
    expect(current).to_contain_text("第 2 处")
    expect(balloon.nth(1)).to_have_attribute("aria-current", "true")
    rail.locator("[title=筛选修订人]").click()
    ed.locator(".wh-menu").get_by_text("乙", exact=True).click()
    expect(rail.locator(".wr-change-card")).to_have_count(2)
    panel.get_by_text("上一处", exact=True).click()
    expect(current).to_contain_text("第 4 处")
    expect(balloon.nth(3)).to_have_attribute("aria-current", "true")
    balloon.first.click()
    expect(rail).to_contain_text("不在筛选结果中")
    expect(current).to_have_count(0)
    expect(panel.get_by_text("接受并继续", exact=True)).to_be_disabled()
    balloon.nth(1).click()
    expect(current).to_contain_text("第 2 处")
    search = rail.get_by_label("搜索修订")
    search.fill("含税")
    expect(current).to_contain_text("第 4 处")
    expect(rail.locator(".wr-change-card")).to_have_count(1)
    expect(ed.locator("#dirty")).to_have_text("已保存")
    page.keyboard.press("Escape")
    expect(search).to_have_value("")
    expect(rail.locator(".wr-change-card")).to_have_count(2)
    search.fill("含税")
    panel.get_by_text("拒绝并继续", exact=True).click()
    expect(rail).to_contain_text("无匹配项")
    expect(panel.get_by_text("接受并继续", exact=True)).to_be_disabled()
    search.fill("")
    expect(current).to_contain_text("第 2 处")
    expect(rail.locator(".wr-change-card")).to_have_count(1)
    panel.get_by_text("接受并继续", exact=True).click()
    expect(rail).to_contain_text("无匹配项")
    rail.get_by_text("无匹配项，清除筛选", exact=True).click()
    expect(rail.locator(".wr-change-card")).to_have_count(2)
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    doc = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)"))))
    assert doc._element.xpath("//w:del/@w:author") == ["甲", "甲"]
    assert doc.paragraphs[2].text == "第二项。"
    assert doc.paragraphs[4].text == "第四项含税原价。"


def check_revision_options(page, ed, kind, started):
    tabs, panel = ed.locator(".wr-pages"), ed.locator(".wr-panel")
    tabs.get_by_text("审阅", exact=True).click()
    dialog = ed.locator("dialog.wr-dialog")
    balloons = ed.locator(".wr-deletion-balloon")
    def settings():
        panel.locator("[title=修订选项]").click()
        dialog.locator(".wr-rev-tabs").get_by_text("页边批注框").click()

    settings()
    for label in ("显示修订人", "显示日期", "显示时间", "显示引线"):
        dialog.get_by_label(label, exact=True).click()
    expect(dialog.locator(".wr-rev-preview time")).to_be_visible()
    dialog.get_by_text("确定", exact=True).click()
    expect(balloons.first.locator("time")).to_have_text(re.compile(r"2026-01-0[45] [0-9]{2}:32"))
    expect(balloons.first).not_to_contain_text("甲")
    expect(ed.locator(".wr-deletion-leader")).to_have_count(0)
    settings()
    dialog.get_by_text("嵌入正文", exact=True).click()
    dialog.get_by_text("取消", exact=True).click()
    expect(balloons).to_have_count(4)
    settings()
    dialog.get_by_text("嵌入正文", exact=True).click()
    dialog.get_by_text("确定", exact=True).click()
    expect(balloons).to_have_count(0)
    panel.locator("[title=显示标记]").click()
    ed.locator(".wh-menu").get_by_text("在批注框中显示删除内容", exact=True).click()
    expect(balloons.first.locator("time")).to_be_visible()
    settings()
    dialog.get_by_text("还原标记样式", exact=True).click()
    dialog.get_by_text("确定", exact=True).click()
    expect(balloons.first).to_contain_text("甲")
    expect(balloons.first.locator("time")).to_have_count(0)
    expect(ed.locator(".wr-deletion-leader")).to_have_count(4)
    expect(ed.locator("#dirty")).to_have_text("已保存")


def check_revision_duplicates(page, ed, kind, started):
    # A DOCX can reuse the same change identity on two adjacent wrappers.
    # The engine can resolve them together, even when only one is selected.
    ed.locator(".wr-pages").get_by_text("审阅", exact=True).click()
    panel, rail = ed.locator(".wr-panel"), ed.locator(".wr-rail")
    panel.locator("[title=查看修订]").click()
    expect(rail.locator(".wr-change-card")).to_have_count(2)
    for tracking in (True, False):
        if not tracking:
            ed.get_by_label("停止修订", exact=True).click()
        rail.locator(".wr-change-card").first.get_by_text("拒绝", exact=True).click()
        expect(rail.get_by_role("alert")).to_contain_text("修订编号有重复")
        expect(rail.locator(".wr-change-card")).to_have_count(2)
        expect(ed.locator("#dirty")).to_have_text("已保存")


def check_dense_balloon(page, ed, kind, started):
    ed.locator(".wr-pages").get_by_text("审阅", exact=True).click()
    panel = ed.locator(".wr-panel")
    panel.get_by_text("上一处", exact=True).click()
    active = ed.locator(".wr-deletion-balloon[aria-current=true]")
    expect(active).to_contain_text("金额75")
    expect(ed.get_by_label("上一组删除修订")).to_be_enabled()
    panel.get_by_text("下一处", exact=True).click()
    expect(active).to_have_text(re.compile("金额1$"))
    expect(ed.get_by_label("上一组删除修订")).to_be_disabled()


def check_deletion_pdf(page, ed, kind, started):
    """The exported deletion belongs in the same margin as the editor balloon."""
    import fitz

    expect(ed.locator(".wr-deletion-balloon")).to_contain_text("原定")
    with page.expect_response("**/api/document-editor/preview", timeout=55000) as answer:
        ed.locator("#preview").click()
    response = answer.value
    assert response.ok and response.headers["x-preview-engine"] == "Stella"
    with fitz.open(stream=response.body(), filetype="pdf") as pdf:
        assert len(pdf) == 1
        sheet = pdf[0]
        removed = sheet.search_for("原定")
        assert len(removed) == 1 and removed[0].x0 > .75 * sheet.rect.width
        assert "审稿人" in sheet.get_text() and "另计费用" in sheet.get_text()


def check_review_targets(page, ed):
    from PIL import Image
    tabs, panel = ed.locator(".wr-pages"), ed.locator(".wr-panel")
    body = ed.locator(".docx-page-content")
    # This file has an existing deletion without w:trackRevisions. Merely
    # showing the deletion must not enable recording new edits.
    balloon = ed.locator(".wr-deletion-balloon")
    expect(balloon).to_contain_text("原定")
    expect(balloon).to_contain_text("审稿人")
    expect(body.first).to_contain_text("另计费用")
    expect(ed.get_by_label("停止修订", exact=True)).to_have_count(0)
    # The first physical page starts with the logical page number 2.
    line = body.get_by_text("请核对付款日期和金额。", exact=True)
    line.click()
    tabs.get_by_text("页面", exact=True).click()
    panel.locator("[title=页眉]").click()
    expect(ed.locator("[data-docx-hf-active]")).to_contain_text("偶数内容")
    panel.locator("[title=关闭]").click()

    # Delay image decoding, then move the selection without editing the body.
    line.click()
    tabs.get_by_text("插入", exact=True).click()
    ed.evaluate("""()=>{
        const decode=HTMLImageElement.prototype.decode;
        HTMLImageElement.prototype.decode=async function(){
            HTMLImageElement.prototype.decode=decode;
            const wait=new Promise(resolve=>window.finishPhoto=resolve);
            await decode.call(this);
            await wait;
        };
    }""")
    image = BytesIO()
    Image.new("RGB", (40, 30), "red").save(image, "PNG")
    ed.locator("#word-ribbon input[type=file]").set_input_files(
        {"name": "sample.png", "mimeType": "image/png", "buffer": image.getvalue()})
    ed.wait_for_function("!!window.finishPhoto")
    page.keyboard.press("Home")
    page.keyboard.press("Shift+ArrowRight")
    ed.evaluate("finishPhoto()")
    expect(ed.locator("#status")).to_contain_text("重新插入图片")
    expect(line).to_be_visible()
    expect(ed.locator("#dirty")).to_have_text("已保存")

    tabs.get_by_text("开始", exact=True).click()
    body.get_by_text("甲方签约。乙方付款。", exact=True).click()
    page.keyboard.press("Home")
    for _ in range(5):
        page.keyboard.press("ArrowRight")
    panel.locator("[title=选择]").click()
    ed.locator(".wh-menu").get_by_text("选择当前句子").click()
    assert ed.evaluate("getSelection().toString()") == "乙方付款。"
    page.keyboard.press("Control+/")
    commands = ed.get_by_role("combobox", name="搜索功能")
    expect(commands).to_be_focused()
    assert not ed.evaluate("document.querySelector('.docx-pages').contains(getSelection().anchorNode)")
    page.keyboard.press("Escape")
    expect(commands).not_to_be_visible()
    assert ed.evaluate("getSelection().toString()") == "乙方付款。"
    page.keyboard.press("Control+/")
    commands.fill("行距")
    commands.press("Enter")
    expect(ed.locator("dialog.wr-dialog[aria-label=段落]")).to_be_visible()
    page.keyboard.press("Escape")
    expect(ed.locator("#wr-count")).to_have_text("已选 5 字")
    ed.locator(".wc-open").click()
    commands.fill("字数统计")
    commands.press("Enter")
    expect(ed.locator(".wc-count")).to_contain_text("所选文字")
    expect(ed.locator(".wc-count tbody tr").first.locator("td").first).to_have_text("5")
    page.keyboard.press("Escape")
    expect(ed.locator("#dirty")).to_have_text("已保存")
    body.get_by_text("价款500元人民币", exact=True).click()
    page.keyboard.press("Control+a")
    panel.locator("[title=缩进和段间距]").click()
    ed.locator(".wh-menu").get_by_text("段前加 6 磅").click()
    expect(ed.locator("#status")).to_contain_text("间距不同")

    # Paragraphs 2–4 concatenate to the same text as paragraph 1. The latter
    # must never win a context match over the user's selected amount.
    body.get_by_text("500元", exact=True).click()
    page.keyboard.press("Home")
    for _ in range(4):
        page.keyboard.press("Shift+ArrowRight")
    tabs.get_by_text("审阅", exact=True).click()
    panel.locator("[title=修订选项]").click()
    dialog = ed.locator("dialog.wr-dialog")
    dialog.get_by_label("修订人", exact=True).fill("示例复核人")
    dialog.get_by_text("确定", exact=True).click()
    panel.locator("[title=修订选段]").click()
    expect(ed.locator(".wr-rail textarea")).to_have_value("500元")
    ed.locator(".wr-rail textarea").fill("600元")
    ed.locator(".wr-rail .wr-primary").click()
    expect(ed.locator(".wr-rail")).to_contain_text("正文中的文字修订 · 2 处")
    expect(ed.locator(".wr-rail")).to_contain_text("含复杂修订")
    current = ed.locator(".wr-change-card[aria-current=true]")
    ed.get_by_label("下一处修订", exact=True).click()
    expect(current).to_contain_text("原定")
    expect(ed.locator("#mount .wr-change-mark").first).to_be_visible()
    ed.get_by_label("上一处修订", exact=True).click()
    expect(current.locator("del")).to_have_text("500元")
    expect(current.locator("ins")).to_have_text("600元")
    expect(ed.locator("#mount .wr-change-mark").first).to_be_visible()
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    doc = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)"))))
    assert doc.paragraphs[0].text == "价款500元人民币"
    assert [p.paragraph_format.space_before.pt for p in doc.paragraphs[:2]] == [12, 24]
    assert doc.paragraphs[2]._p.xpath("w:del//w:delText/text()") == ["500元"]
    assert doc.paragraphs[2]._p.xpath("w:ins//w:t/text()") == ["600元"]
    assert doc.paragraphs[2]._p.xpath("w:ins/@w:author") == ["示例复核人"]
    assert doc.paragraphs[2]._p.xpath("w:del/@w:author") == ["示例复核人"]

    # Native comments must also use their own range after a tracked change.
    ed.locator(".wr-rail .wr-heading button").click()
    body.get_by_text("人民币", exact=True).click()
    page.keyboard.press("Home")
    for _ in range(3):
        page.keyboard.press("Shift+ArrowRight")
    panel.locator("[title=新建批注]").click()
    ed.locator(".wr-rail textarea").fill("核对币种")
    ed.locator(".wr-rail .wr-primary").click()
    expect(ed.locator(".wr-rail")).to_contain_text("核对币种")
    page.evaluate("window.saved=null")
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    doc = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)"))))
    assert not doc.paragraphs[0]._p.xpath("w:commentRangeStart")
    marked = doc.paragraphs[3]._p
    ids = marked.xpath("w:commentRangeStart/@w:id")
    assert len(ids) == 1 and ids == marked.xpath("w:commentRangeEnd/@w:id")
    assert ids == marked.xpath("w:r/w:commentReference/@w:id")
    assert marked.xpath("w:r[preceding-sibling::w:commentRangeStart and following-sibling::w:commentRangeEnd]/w:t/text()") == ["人民币"]

    # Scope the replacement to only the first occurrence. Check the DOCX
    # after save, including the unrelated tracked changes and native comment.
    ed.locator(".wr-rail .wr-heading button").click()
    body.get_by_text("价款500元人民币", exact=True).click()
    page.keyboard.press("Home")
    for _ in range(2):
        page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Control+h")
    ed.get_by_label("查找内容", exact=True).fill("价款")
    summary = ed.locator(".wf-summary")
    expect(summary).to_contain_text("共 2 处")
    ed.locator('.wf-scopes [aria-label="选区"]').click()
    expect(summary).to_contain_text("共 1 处")
    ed.get_by_label("替换为", exact=True).fill("款项")
    ed.get_by_role("button", name="全部替换", exact=True).click()
    ed.get_by_role("button", name="确认替换", exact=True).click()
    expect(summary).to_contain_text("已替换 1 处")
    page.keyboard.press("Escape")
    page.evaluate("window.saved=null")
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    doc = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)"))))
    assert [p.text for p in doc.paragraphs[:2]] == ["款项500元人民币", "价款"]
    assert doc.paragraphs[2]._p.xpath("w:ins//w:t/text()") == ["600元"]
    assert doc.paragraphs[3]._p.xpath("w:commentRangeStart/@w:id") == ids

    def saved_decision():
        page.evaluate("window.saved=null")
        ed.locator("#save").click()
        page.wait_for_function("!!window.saved")
        result = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)"))))
        assert result.paragraphs[-1]._p.xpath("w:ins/w:r/w:tab")
        assert result.paragraphs[3]._p.xpath("w:commentRangeStart/@w:id") == ids
        assert not result.paragraphs[2]._p.xpath("w:ins|w:del")
        return result

    panel.locator("[title=查看修订]").click()
    current.get_by_role("button", name="拒绝", exact=True).click()
    expect(current).to_contain_text("原定")
    rejected = saved_decision()
    assert rejected.paragraphs[2].text == "500元"
    assert rejected.paragraphs[-1]._p.xpath("w:del//w:delText/text()") == ["原定"]
    ed.locator(".wr-quick [aria-label=撤销]").click()
    expect(ed.locator(".wr-rail")).to_contain_text("请刷新列表")
    expect(ed.locator("#status")).not_to_contain_text("已另存为")
    expect(ed.get_by_label("下一处修订", exact=True)).to_be_disabled()
    ed.locator(".wr-rail").get_by_text("刷新列表", exact=True).click()
    # Undo restored a prior change, so the old first index now names another decision.
    expect(current.locator("del")).to_have_text("原定")
    ed.get_by_label("上一处修订", exact=True).click()
    expect(current.locator("ins")).to_have_text("600元")
    ed.locator(".wr-rail").get_by_text("全部接受", exact=True).click()
    expect(ed.locator(".wr-change-card")).to_have_count(0)
    accepted = saved_decision()
    assert accepted.paragraphs[2].text == "600元"
    assert not accepted.paragraphs[-1]._p.xpath("w:del")

    # Non-overlapping matches in the entire body would only find the first
    # two digits. The selected range starts one character later.
    ed.locator(".wr-rail .wr-heading button").click()
    body.get_by_text("111", exact=True).click()
    page.keyboard.press("End")
    for _ in range(2):
        page.keyboard.press("Shift+ArrowLeft")
    page.keyboard.press("Control+h")
    ed.get_by_label("查找内容", exact=True).fill("11")
    ed.locator('.wf-scopes [aria-label="选区"]').click()
    expect(summary).to_contain_text("共 1 处")
    ed.get_by_label("替换为", exact=True).fill("22")
    ed.get_by_role("button", name="全部替换", exact=True).click()
    ed.get_by_role("button", name="确认替换", exact=True).click()
    expect(summary).to_contain_text("已替换 1 处")
    assert saved_decision().paragraphs[-2].text == "122"
    ed.locator(".wr-quick [aria-label=撤销]").click()
    expect(summary).to_contain_text("正文已变化")


def exercise(browser, api, kind, article, wps, source, measure=None):
    encoded = b64encode(source).decode()
    label = "article" if article else "task"
    context = browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
    page = context.new_page()
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    snapshots, layouts = [], []
    background = kind == "background"
    fake_pdf = b"%PDF-1.4\n%\x00\xf0\x81\n%%EOF"
    rendered_pages = []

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
              f.stellaDocument={title:'测试',agentKey:'codex',close(){window.fixtureClosed=true},
                read:async()=>({bytes:read(),label:'版本 1',v:'v0001'}),
                save:async bytes=>{window.saved=bytes;return {v:'v0002',label:'版本 2'}}};
              if(""" + json.dumps(article) + """)f.stellaDocument.article={title:'测试',package:raw,native:true,
                html:'<p>网页文字不应覆盖 Word</p>',notes:async()=>[],
                save:async d=>{window.saved=Uint8Array.from(atob(d.package),x=>x.charCodeAt(0));return d.title}};
              f.src='/static/document-editor/index.html';
              </script>""")
        if path.startswith("/api/document-editor/"):
            assert path.split("/")[-1] not in ("word", "wps")
            if background and path.endswith("/preview"):
                snapshots.append(request.post_data_buffer)
                return route.fulfill(body=fake_pdf, content_type="application/pdf",
                                     headers={"X-Preview-Engine": "WPS", "X-Preview-Ticket": "test-ticket"})
            if background and path.endswith("/layout-check"):
                assert request.post_data_buffer == fake_pdf
                assert request.headers.get("x-preview-ticket") == "test-ticket"
                layouts.append(request.post_data_buffer)
                return route.fulfill(json={"total": 98, "pages": [{"width": 600, "height": 750, "rows": []}]})
            if background and "/page/" in path:
                assert request.post_data_buffer == fake_pdf
                assert request.headers.get("x-preview-ticket") == "test-ticket"
                rendered_pages.append(int(path.rsplit("/", 1)[1]))
                return route.fulfill(json={"pages": 2, "image_jpeg": ""})
            if path.endswith("/preview"):
                assert wps or request.headers.get("x-stella-paper") in ("article", "document")
                snapshots.append(request.post_data_buffer)
            response = api.request(request.method, path, content=request.post_data_buffer,
                                   headers={k: v for k, v in request.headers.items()
                                            if k.startswith("x-stella-") or k in ("content-type", "x-preview-ticket", "origin")})
            if not response.is_success:
                print(path, response.status_code, response.text[:240], flush=True)
            if path.endswith("/layout-check") and response.is_success:
                layouts.append(response.json())
            headers = {k: v for k, v in response.headers.items() if k.startswith("x-") or k == "content-type"}
            if kind == "hints" and path.endswith("/fonts"):
                return route.fulfill(json={**response.json(), "office_apps": ["wps"]})
            if background and path.endswith("/fonts"):
                headers["x-stella-layout"] = "wps"
            elif not wps:
                headers.pop("x-stella-layout", None)
            return route.fulfill(status=response.status_code, headers=headers, body=response.content)
        return route.fulfill(json={})

    def finish():
        if browser.browser_type.name == "webkit":
            # On macOS WebKit, closing a page with intercepted downloads can
            # hang even after the editor has unmounted. Release the fixture
            # here and let browser.close() dispose the isolated contexts.
            page.evaluate("document.querySelector('iframe').remove()")
            page.unroute_all(behavior="wait")
            page.goto("about:blank")
        else:
            context.close()
        assert not errors, errors

    page.route("**/*", serve)
    if measure:
        from time import perf_counter
        started = perf_counter()
    page.goto(ORIGIN)
    ed = page.frames[1]
    ed.wait_for_selector(".docx-page")
    expect(ed.locator(".wr-pages button")).to_have_count(7)
    expect(ed.locator("#save")).to_be_enabled()
    expect(ed.locator("#mount")).to_contain_text("请核对付款日期")
    if measure:
        measure(page, ed, kind, started)
        finish()
        return
    if background:
        status = ed.locator("#word-layout")
        ed.locator(".wr-panel [title=段落]").click()
        ed.get_by_role("tab", name="换行和分页").click()
        expect(status).to_have_text("待核对排版")
        # Keep the actual modal open past the initial automatic check.
        page.wait_for_timeout(1400)
        assert not snapshots
        ed.locator("#mount").dispatch_event("compositionstart")
        page.keyboard.press("Escape")
        expect(ed.locator("dialog.wr-dialog")).to_have_count(0)
        page.wait_for_timeout(260)
        assert not snapshots
        page.locator("iframe").evaluate("frame => frame.hidden=true")
        ed.locator("#mount").dispatch_event("compositionend")
        page.wait_for_timeout(260)
        assert not snapshots
        page.locator("iframe").evaluate("frame => frame.hidden=false")
        expect(status).to_contain_text("分页差异")
        assert snapshots == [source] and layouts == [fake_pdf]
        report = ed.locator("#layout-report")
        expect(report).to_be_hidden()
        status.click()
        expect(report).to_contain_text("WPS 核对样稿 98 页")
        expect(report).to_contain_text("页眉、图片和脚注")
        expect(report).to_contain_text("行未在相同位置匹配")
        report.get_by_role("button", name="定位正文第 1 页").click()
        # A new revision invalidates the cache. Explicit checks still work
        # immediately, and repeated checks reuse this revision only.
        ed.locator(".docx-page-content .docx-line").first.click()
        page.keyboard.insert_text("校对样例")
        expect(status).to_have_text("待核对排版")
        expect(report).to_be_hidden()
        for _ in range(2):
            ed.locator("[title=核对排版]").first.click()
            expect(status).to_contain_text("分页差异")
            expect(report).to_be_visible()
        assert len(snapshots) == len(layouts) == 2
        updated = Document(BytesIO(snapshots[-1]))
        assert any("校对样例" in p.text for p in updated.paragraphs)
        report.get_by_role("button", name="查看外部排版第 1 页").click()
        ed.locator("#next").click()
        expect(ed.locator("#number")).to_have_value("2")
        ed.locator("#prev").click()
        expect(ed.locator("#number")).to_have_value("1")
        with page.expect_download() as pdf:
            ed.locator("#pdf").click()
        assert pdf.value.path().read_bytes() == fake_pdf
        assert rendered_pages == [1, 2] and len(snapshots) == 2
        ed.locator("#back").click()
        finish()
        return
    if kind == "hints":
        check_toolbar_hints(page, ed, article)
        finish()
        return
    if kind == "tracking":
        check_tracking(page, ed)
        finish()
        return
    if kind == "review":
        check_review_targets(page, ed)
        finish()
        return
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
        assert layouts and re.match("已核对|排版差异", result), result
        ed.locator("#word-layout").click()
        report = ed.locator("#layout-report")
        expect(report).to_contain_text(str(len(lines)) + "/" + str(len(lines)) + " 页")
        expect(report).not_to_contain_text("行未在相同位置匹配")
        expect(report).not_to_contain_text("纸张尺寸不同")
        fonts = {font for sheet in layouts[-1]["pages"] for row in sheet["rows"] for font in row[5]}
        if fonts and all("PingFang" in font for font in fonts):
            if kind == "matched":
                assert result.startswith("已核对")
            else:
                expect(report).to_contain_text("仿宋 → 苹方")
                assert "仿宋 → 苹方" in ed.locator("#word-layout").get_attribute("title")
        report.get_by_role("button", name="收起排版核对结果").click()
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
    dialog = ed.locator(".wr-dialog")
    expect(dialog.locator("[title=行距]")).to_have_text("固定值")
    expect(dialog.locator("[name=line]")).to_have_value("28")
    dialog.locator("[title=特殊格式]").click()
    dialog.locator(".wh-menu").get_by_text("首行缩进", exact=True).click()
    expect(dialog.locator("[name=firstLine]")).to_have_value("2")
    ed.locator("[name=line]").fill("24")
    ed.locator("dialog .wr-primary").click()
    expect(ed.locator("dialog")).to_have_count(0)
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    out = bytes(page.evaluate("()=>Array.from(window.saved)"))
    with ZipFile(BytesIO(out)) as files:
        xml = files.read("word/document.xml").decode()
        changed = Document(BytesIO(out)).paragraphs[2]
        assert changed.paragraph_format.line_spacing == Pt(24)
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
    if not wps and kind == "full":
        check_input(page, ed)
    finish()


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
            if "full" in args.samples and not args.wps:
                from tests import document_editor_caret_ui as caret
                exercise(browser, client, "caret", False, False, caret.sample(), caret.check)
                exercise(browser, client, "paper", False, False, paper_sample(), check_editor_pdf)
                exercise(browser, client, "duplex", False, False, duplex_sample(), check_duplex_numbers)
                exercise(browser, client, "background", False, False, fixture("A"))
                exercise(browser, client, "find", False, False, find_sample(), check_find)
                exercise(browser, client, "review", False, False, review_sample())
                exercise(browser, client, "review-pdf", False, False, review_sample(), check_deletion_pdf)
                exercise(browser, client, "sequence", False, False, sequence_sample(), check_revision_sequence)
                exercise(browser, client, "settings", False, False, sequence_sample(), check_revision_options)
                exercise(browser, client, "dense", False, False, sequence_sample(dense=True), check_dense_balloon)
                exercise(browser, client, "duplicates", False, False, sequence_sample(duplicate=True), check_revision_duplicates)
                for article in (False, True):
                    exercise(browser, client, "hints", article, False, fixture("A"))
                    exercise(browser, client, "tracking", article, False, fixture("A"))
            for sample in args.samples:
                source = fixture(sample)
                for is_article in (False, True):
                    exercise(browser, client, sample, is_article, args.wps, source)
        finally:
            browser.close()
    print("DOCX package checks passed. Layout comparisons are reported separately.")

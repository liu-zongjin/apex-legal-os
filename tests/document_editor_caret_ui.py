"""Rendered insertion points in the isolated Word editor, with real keyboard and mouse input."""
from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from playwright.sync_api import expect

HEADING = "被告（案外人）：示例单位"
COMPANY = "第三人：某某示例投资有限公司"
PROSE = "原告因与两第三人建设工程合同纠纷，申请保全。请核对付款日期、金额和收款账户。"
PAIRS = "一）：二，三”。第四项"
MIXED = "合同编号2026年度"


def sample():
    doc = Document()
    page = doc.sections[0]
    page.page_width = Cm(21)
    page.left_margin = page.right_margin = Cm(2.54)

    def line(value, font, bold=False, spacing=None):
        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = Pt(24)
        p.paragraph_format.space_after = Pt(0)
        p.alignment = 3
        r = p.add_run(value)
        r.font.name = font
        r._r.rPr.rFonts.set(qn("w:eastAsia"), font)
        r.font.size, r.bold = Pt(14), bold
        if spacing is not None:
            prop = OxmlElement("w:spacing")
            prop.set(qn("w:val"), str(spacing))
            r._r.rPr.append(prop)
        return p

    line(HEADING, "黑体", True, -8)
    line(PROSE, "仿宋").paragraph_format.first_line_indent = Pt(28)
    line(PAIRS, "苹方-简", True)
    line(MIXED, "仿宋")
    line("核验字距", "宋体", spacing=36)
    line(COMPANY, "黑体", True)
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def check(page, ed, kind, started):
    rows = ed.locator(".docx-page-content .docx-line")
    heading = rows.filter(has_text=HEADING)
    first = rows.filter(has_text="原告因与")
    pair = rows.filter(has_text=PAIRS)
    mixed = rows.filter(has_text=MIXED)
    spaced = rows.filter(has_text="核验字距")
    company = rows.filter(has_text=COMPANY)
    caret = ed.locator("[data-docx-caret]")

    def move(row, keys):
        row.click()
        for key in keys:
            page.keyboard.press(key)

    def measure(row, offset):
        # Compare against actual rendered glyphs, not the same width estimate
        # as the implementation. A soft wrap may have two seats at one offset.
        info = row.evaluate("""row=>{
          const s=getSelection(),node=s.focusNode,run=node?.parentElement?.closest('[data-start]');
          if(!s.isCollapsed||!run||!row.contains(node))return null;
          const r=s.getRangeAt(0).cloneRange();
          if(s.focusOffset===node.length)r.setStart(node,0);
          const edge=r.getBoundingClientRect(),stem=document.querySelector('[data-docx-caret]').getBoundingClientRect();
          const line=row.getBoundingClientRect();
          return {offset:Number(run.dataset.start)+s.focusOffset,diff:stem.left-edge.right,
            center:stem.left+stem.width/2,midY:stem.top+stem.height/2,width:stem.width,
            onLine:stem.top+stem.height/2>=line.top&&stem.top+stem.height/2<=line.bottom,
            spacing:parseFloat(run.style.letterSpacing)||0};
        }""")
        assert info and info["offset"] == offset and info["onLine"] and info["width"] == 1, (info, offset)
        return info

    for zoom in (100, 75, 137):
        if zoom != 100:
            ed.locator("#zoom-options").click()
            ed.locator("#zoom-percent").fill(str(zoom))
            page.keyboard.press("Enter")
            expect(ed.locator("#zoom-value")).to_have_text(f"{zoom}%")
        move(heading, ["End"])
        end = measure(heading, len(HEADING))
        assert 0.25 < end["diff"] + end["spacing"] < 1.5, end
        move(first, ["Home"] + ["ArrowRight"]*8)
        mid = measure(first, 8)
        assert abs(mid["diff"] + .5) < 1, mid
        page.keyboard.press("Shift+ArrowRight")
        expect(caret).to_have_count(0)
        assert ed.evaluate("getSelection().toString()") == PROSE[8]
        move(spaced, ["Home", "ArrowRight"])
        width = measure(spaced, 1)
        assert abs(width["diff"] + .5 + width["spacing"]/2) < 1.1, width
        move(pair, ["Home", "ArrowRight", "ArrowRight"])
        anchor = measure(pair, 2)
        assert abs(anchor["diff"]) <= 1.1, anchor
        page.mouse.click(anchor["center"], anchor["midY"])
        measure(pair, 2)

        # A substituted face or synthesized weight can paint a wider/narrower
        # advance than the layout font. Reproduce this independently of OS fonts.
        for drift in (".02em", "-.05em"):
            move(company, ["End"])
            sheet = ed.add_style_tag(content=(
                ".docx-page-content .layout-run-text {letter-spacing:" + drift + "!important}"
            ))
            try:
                # No keypress or mouse movement when the late face arrives.
                ed.evaluate("document.fonts.dispatchEvent(new Event('loadingdone'))")
                end = measure(company, len(COMPANY))
                assert .2 < end["diff"] < 1.6, (zoom, drift, end)
                page.keyboard.press("ArrowLeft")
                inside = measure(company, len(COMPANY)-1)
                assert abs(inside["diff"] + .5) < 1, (zoom, drift, inside)
                page.mouse.click(inside["center"], inside["midY"])
                measure(company, len(COMPANY)-1)
                if zoom == 100 and drift == ".02em":
                    page.mouse.click(end["center"], end["midY"])
                    measure(company, len(COMPANY))
                    page.keyboard.insert_text("甲")
                    expect(rows.filter(has_text=COMPANY+"甲")).to_be_visible()
                    ed.locator(".wr-quick [aria-label=撤销]").click()
                    expect(rows.filter(has_text=COMPANY+"甲")).to_have_count(0)
            finally:
                sheet.evaluate("el=>el.remove()")

    move(mixed, ["Home"] + ["ArrowRight"]*4)
    measure(mixed, 4)
    page.keyboard.insert_text("甲")
    expect(rows.filter(has_text="合同编号甲2026")).to_be_visible()
    ed.locator(".wr-quick [aria-label=撤销]").click()
    expect(mixed).to_be_visible()
    move(heading, ["End"])
    page.keyboard.insert_text("乙")
    expect(rows.filter(has_text=HEADING+"乙")).to_be_visible()
    move(first, ["Home"] + ["ArrowRight"]*8)
    if page.context.browser.browser_type.name == "chromium":
        client = page.context.new_cdp_session(page)
        try:
            # Simulate an evolving composition. The OS owns the only visible
            # insertion point until the candidate has been committed.
            for text in ("b", "bing"):
                client.send("Input.imeSetComposition", {
                    "text": text, "selectionStart": len(text), "selectionEnd": len(text),
                })
                expect(caret).to_have_count(0)
            client.send("Input.insertText", {"text": "丙"})
        finally:
            client.detach()
    else:
        page.keyboard.insert_text("丙")
    expect(caret).to_have_count(1)
    expect(rows.filter(has_text=PROSE[:8]+"丙"+PROSE[8:12])).to_be_visible()
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    paragraphs = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)")))).paragraphs
    assert [p.text for p in paragraphs] == [HEADING+"乙", PROSE[:8]+"丙"+PROSE[8:], PAIRS, MIXED, "核验字距", COMPANY]
    assert not paragraphs[-1]._p.xpath("./w:r/w:rPr/w:spacing")
    assert paragraphs[0]._p.xpath("./w:r/w:rPr/w:spacing/@w:val")[0] == "-8"
    assert paragraphs[1].paragraph_format.first_line_indent == Pt(28)

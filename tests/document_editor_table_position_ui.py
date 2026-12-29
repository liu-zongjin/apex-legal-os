"""Offline floating table roundtrip in both Stella editor hosts, with synthetic DOCX."""
from io import BytesIO

from docx import Document
from docx.shared import Cm
from playwright.sync_api import expect


def sample():
    doc = Document()
    doc.add_paragraph("请核对付款日期和金额")
    table = doc.add_table(2, 2, "Table Grid")
    for i, col in enumerate(table.columns):
        col.width = Cm(3)
        for j, cell in enumerate(col.cells):
            cell.width = Cm(3)
            cell.text = f"示例 {i}-{j}"
    doc.add_paragraph("核对材料。" * 20)
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def check(page, ed, kind, started):
    cell = ed.locator(".docx-table-cell").first
    dialog = ed.locator("dialog.wr-dialog")

    def properties():
        cell.click()
        ed.locator(".wr-pages").get_by_text("表格工具", exact=True).click()
        ed.locator(".wr-panel [title=表格属性]").click()
        expect(dialog.locator(".wt-properties")).to_be_visible()

    def save():
        page.evaluate("window.saved=null")
        ed.locator("#save").click()
        page.wait_for_function("!!window.saved")
        return Document(BytesIO(bytes(page.evaluate("()=>Array.from(window.saved)")))).tables[0]

    def accept():
        dialog.locator(".wr-primary").click()
        expect(dialog).to_have_count(0)

    def verify_overlay(selector):
        overlay = ed.locator(selector).first
        expect(overlay).to_be_visible()
        assert overlay.evaluate("""el => {
            const bounds = el.getBoundingClientRect();
            const center = [bounds.left + bounds.width / 2, bounds.top + bounds.height / 2];
            const previous = el.style.pointerEvents;
            try {
                el.style.setProperty('pointer-events','auto','important');
                const elements = document.elementsFromPoint(...center);
                const cell = elements.findIndex(n => n.matches('.docx-table-cell'));
                return cell >= 0 && elements.indexOf(el) >= 0 && elements.indexOf(el) < cell;
            } finally {
                el.style.pointerEvents = previous;
            }
        }"""), selector

    cell.click()
    before = cell.evaluate("el => el.getBoundingClientRect().x")
    verify_overlay("[data-docx-caret]")
    page.keyboard.press("Control+a")
    verify_overlay(".docx-cell-selection-rect")
    cell.click()
    properties()
    dialog.locator("[name=width]").fill("7")
    dialog.get_by_text("定位…", exact=True).click()
    dialog.locator("[title=水平定位方式]").click()
    dialog.locator(".wh-menu").get_by_text("右侧", exact=True).click()
    dialog.locator("[title=水平相对于]").click()
    dialog.locator(".wh-menu").get_by_text("页边距", exact=True).click()
    expect(dialog.locator("[title=垂直定位方式]")).to_be_disabled()
    dialog.get_by_text("随文字移动", exact=True).click()
    expect(dialog.locator("[title=垂直定位方式]")).to_be_enabled()
    dialog.locator("[title=垂直定位方式]").click()
    dialog.locator(".wh-menu").get_by_text("底部", exact=True).click()
    expect(dialog.locator("[name=y]")).to_be_disabled()
    dialog.get_by_text("随文字移动", exact=True).click()
    expect(dialog.locator("[name=y]")).to_be_enabled()
    dialog.locator("[name=y]").fill("0.2")
    dialog.locator("[name=leftFromText]").fill("0.5")
    dialog.get_by_text("允许重叠", exact=True).click()
    dialog.get_by_text("替代文字", exact=True).click()
    dialog.locator("[name=caption]").fill("示例表格")
    accept()
    table = save()
    assert table._tbl.xpath("w:tblPr/w:tblpPr/@w:tblpXSpec") == ["right"]
    assert table._tbl.xpath("w:tblPr/w:tblpPr/@w:horzAnchor") == ["margin"]
    assert table._tbl.xpath("w:tblPr/w:tblpPr/@w:tblpY") == ["113"]
    assert not table._tbl.xpath("w:tblPr/w:tblpPr/@w:tblpYSpec")
    assert table._tbl.xpath("w:tblPr/w:tblpPr/@w:leftFromText") == ["283"]
    assert table._tbl.xpath("w:tblPr/w:tblOverlap/@w:val") == ["never"]
    assert table._tbl.xpath("w:tblPr/w:tblCaption/@w:val") == ["示例表格"]
    assert abs(table.columns[0].width.cm - 3.5) < 0.01
    assert cell.evaluate("el => el.getBoundingClientRect().x") > before + 60
    ed.locator(".wr-quick [aria-label=撤销]").click()
    assert not save()._tbl.xpath("w:tblPr/w:tblpPr")
    ed.locator(".wr-quick [aria-label=重做]").click()
    assert save()._tbl.xpath("w:tblPr/w:tblpPr")
    page.evaluate("""()=>{
        const f=document.querySelector('iframe'), host=f.stellaDocument, bytes=Uint8Array.from(window.saved);
        host.read=async()=>({bytes,label:'版本 2',v:'v0002'});
        if(host.article)host.article.package=btoa(Array.from(bytes,x=>String.fromCharCode(x)).join(''));
        f.src='/static/document-editor/index.html?positionReopen=1';
    }""")
    ed.wait_for_url("**/*positionReopen=1")
    expect(cell).to_be_visible()
    cell.click()
    verify_overlay("[data-docx-caret]")
    properties()
    dialog.get_by_text("表格定位", exact=True).click()
    expect(dialog.locator("[name=leftFromText]")).to_have_value("0.5")
    expect(dialog.locator("[title=水平定位方式]")).to_contain_text("右侧")
    dialog.get_by_text("无", exact=True).click()
    dialog.get_by_text("表格", exact=True).click()
    dialog.locator("[name=indent]").fill("1.27")
    accept()
    table = save()
    assert not table._tbl.xpath("w:tblPr/w:tblpPr|w:tblPr/w:tblOverlap")
    assert table._tbl.xpath("w:tblPr/w:tblInd/@w:w") == ["720"]
    assert table.cell(0, 0).text == "示例 0-0"
    properties()
    dialog.get_by_text("行和列", exact=True).click()
    expect(dialog.get_by_role("button", name="当前行列")).to_have_attribute("aria-pressed", "true")
    expect(dialog.get_by_text("第 1 行 · 第 1 列", exact=True)).to_be_visible()
    dialog.locator("[name=columnWidth]").fill("0.529")
    dialog.get_by_text("替代文字", exact=True).click()
    expect(dialog.get_by_role("alert")).to_contain_text("0.53")
    expect(dialog.locator("[name=columnWidth]")).to_be_focused()
    dialog.locator("[name=rowHeight]").fill("1.27")
    dialog.locator("[name=columnWidth]").fill("2.54")
    accept()
    local = save()
    assert local._tbl.xpath("w:tr[1]/w:trPr/w:trHeight/@w:val") == ["720"]
    assert not local._tbl.xpath("w:tr[2]/w:trPr/w:trHeight")
    assert abs(local.columns[0].width.cm - 2.54) < 0.01
    assert abs(local.columns[1].width.cm - table.columns[1].width.cm) < 0.01
    ed.locator(".wr-quick [aria-label=撤销]").click()
    restored = save()
    assert not restored._tbl.xpath("w:tr/w:trPr/w:trHeight")
    assert [c.width for c in restored.columns] == [c.width for c in table.columns]
    properties()
    dialog.get_by_text("居中", exact=True).click()
    dialog.get_by_text("行和列", exact=True).click()
    dialog.get_by_role("button", name="整张表格").click()
    expect(dialog.get_by_text("2 行 · 2 列", exact=True)).to_be_visible()
    dialog.locator("[name=rowHeight]").fill("1.27")
    dialog.locator("[name=columnWidth]").fill("2.54")
    accept()
    table = save()
    assert table._tbl.xpath("w:tblPr/w:jc/@w:val") == ["center"]
    assert table._tbl.xpath("w:tr/w:trPr/w:trHeight/@w:val") == ["720", "720"]
    assert all(abs(c.width.cm - 2.54) < 0.01 for c in table.columns)

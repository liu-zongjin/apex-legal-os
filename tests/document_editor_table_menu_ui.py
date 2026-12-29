"""Check the table flyouts in the isolated, offline DOCX editor harness."""
from io import BytesIO

from docx import Document
from playwright.sync_api import expect


def sample():
    doc = Document()
    doc.add_paragraph("请核对付款日期和金额。")
    table = doc.add_table(rows=2, cols=3, style="Table Grid")
    for row, names in zip(table.rows, (("工程材料与施工费用", "数量", "单价"), ("匿名材料", "5", "10"))):
        for cell, text in zip(row.cells, names):
            cell.text = text
    doc.add_paragraph("此段不在表格中。")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def check_menu(page, ed, kind, started):
    page.set_viewport_size({"width": 760, "height": 550})
    cells = ed.locator(".docx-table-cell")
    menu = ed.locator(".article-context-menu,.word-context-menu")
    flyout = menu.locator(".docx-menubar__submenu-panel")

    def open_menu(cell):
        cell.click()
        cell.click(button="right")
        expect(menu).to_be_visible()
        expect(menu.locator('[data-slot="edit.selectAll"]')).to_have_count(0)
        expect(menu.get_by_text("全选表格", exact=True)).to_have_count(1)

    def expand(label):
        menu.get_by_text(label, exact=True).hover()
        expect(flyout).to_be_visible()
        # A clipped child still has a nonempty rect. Test real hit targets.
        assert flyout.evaluate("""p => {
            const rect = p.getBoundingClientRect();
            const outer = p.closest('.docx-contextmenu').getBoundingClientRect();
            const area = p.closest('.docx-editor__scroll-container').getBoundingClientRect();
            const hit = (x, y) => p.contains(document.elementFromPoint(x,y));
            return rect.left >= 0 && rect.right <= innerWidth &&
                rect.top >= area.top - 1 && rect.bottom <= area.bottom + 1 &&
                (rect.left >= outer.right - 30 || rect.right <= outer.left + 30) &&
                hit(rect.left+16,rect.top+16) && hit(rect.right-16,rect.bottom-16);
        }"""), label

    open_menu(cells.first)
    expand("自动调整")
    flyout.get_by_text("根据内容调整表格", exact=True).click()
    expect(menu).to_have_count(0)
    open_menu(cells.nth(2))
    menu.evaluate("m=>m.scrollTop = 24")
    assert menu.evaluate("m=>m.scrollTop > 0 && m.scrollWidth <= m.clientWidth + 1")
    expand("插入")
    flyout.locator('[data-slot="table.insertRowBelow"]').click()
    expect(cells).to_have_count(9)
    open_menu(cells.first)
    menu.get_by_text("全选表格", exact=True).click()
    expect(menu).to_have_count(0)
    ed.wait_for_function("""() => {
        const selections = Array.from(document.querySelectorAll('.docx-cell-selection-rect'),
            el => el.getBoundingClientRect());
        return [...document.querySelectorAll('.docx-table-cell')].every(cell=>{
            const {x,y,width,height} = cell.getBoundingClientRect();
            return selections.some(r=>x+width/2>=r.left && x+width/2<=r.right &&
                y+height/2>=r.top && y+height/2<=r.bottom);
        });
    }""")
    ed.locator("#save").click()
    page.wait_for_function("!!window.saved")
    doc = Document(BytesIO(bytes(page.evaluate("Array.from(window.saved)"))))
    assert [p.text for p in doc.paragraphs] == ["请核对付款日期和金额。", "此段不在表格中。"]
    table, = doc.tables
    assert table.columns[0].width > table.columns[1].width
    assert len(table.rows) == 3 and table.cell(2, 0).text == "匿名材料"
    line = ed.locator(".docx-page-content .docx-line").first
    line.click()
    line.click(button="right")
    expect(menu.locator('[data-slot="edit.selectAll"]')).to_be_visible()
    expect(menu.get_by_text("全选表格", exact=True)).to_have_count(0)
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)

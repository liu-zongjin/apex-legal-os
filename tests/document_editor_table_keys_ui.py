"""Isolated Ctrl/Command+A checks on paper and in dialog inputs."""
from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement


def sample():
    doc = Document()
    doc.add_paragraph("请核对付款日期")
    for prefix in ("A", "B"):
        table = doc.add_table(2, 2, "Table Grid")
        table.cell(0, 0).merge(table.cell(0, 1)).text = prefix + "1"
        table.cell(1, 0).text = prefix + "2"
        table.cell(1, 1).text = prefix + "3"
        doc.add_paragraph("正文" + prefix)
    long_table = doc.add_table(64, 2, "Table Grid")
    long_table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for i, row in enumerate(long_table.rows):
        row.cells[0].text = "L" + str(i)
        row.cells[1].text = "R" + str(i)
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def check(page, ed, kind, started):
    # Exercise the editor's copy handler without touching the system clipboard.
    ed.evaluate("""() => Object.defineProperty(navigator, 'clipboard', {value:undefined})""")

    def copied():
        return ed.evaluate("""() => {
          const copy = new Event('copy', {bubbles:true, cancelable:true});
          const data = new DataTransfer();
          Object.defineProperty(copy, 'clipboardData', {value:data});
          document.activeElement.dispatchEvent(copy);
          return data.getData('text/plain');
        }""").split()

    first, second = (ed.locator(".docx-table-fragment").nth(i) for i in (0, 1))
    body = ed.locator(".docx-page-content .docx-line").first
    for chord in ("Control+a", "Meta+a"):
        first.locator(".docx-table-cell").last.click()
        body.hover()
        page.keyboard.press(chord)
        assert copied() == ["A1", "A2", "A3"]
        page.keyboard.press(chord)
        assert copied() == ["A1", "A2", "A3"]
        second.locator(".docx-table-cell").last.hover()
        page.keyboard.press(chord)
        selected = copied()
        assert selected == ["B1", "B2", "B3"], selected
        body.click()
        first.locator(".docx-table-cell").last.hover()
        page.keyboard.press(chord)
        assert copied() == ["A1", "A2", "A3"]
        # On a row boundary the engine paints a separate resize handle.
        box = second.locator(".docx-table-row").last.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 3, box["y"])
        page.keyboard.press(chord)
        selected = copied()
        assert selected == ["B1", "B2", "B3"], selected
    body.click()
    page.keyboard.press("Control+a")
    text = "".join(copied())
    assert all(value in text for value in ("请核对付款日期", "A1", "B3", "正文B")), text
    tables = ed.locator(".docx-table-fragment")
    assert tables.count() >= 4
    tables.nth(2).locator(".docx-table-cell").first.click()
    page.keyboard.press("Control+a")
    selected = copied()
    assert selected == [side + str(i) for i in range(64) for side in "LR"], selected
    first.locator(".docx-table-cell").last.click()
    ed.locator(".wc-open").click()
    search = ed.get_by_role("combobox", name="搜索功能")
    search.fill("页面")
    page.keyboard.press("ControlOrMeta+a")
    assert search.evaluate("el => el.selectionStart===0 && el.selectionEnd===el.value.length")

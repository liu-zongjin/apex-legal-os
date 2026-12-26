"""Reusable Word table measurements. Cell content always comes from the new answer."""
from __future__ import annotations

import re
from collections import Counter

from .word_sample import ALIGN, W, _num, _val


# The first ordinary body row and a structurally distinct total supply formats.
# Shape, not a column name or sample value, determines eligibility.
def measure_table(table, measure):
    widths = [_num(n.get(W+"w")) for n in table.findall(f"{W}tblGrid/{W}gridCol")]
    rows = table.findall(W+"tr")
    if not 1 <= len(widths) <= 32 or len(rows)<2 or not all(widths):
        return
    head = rows[0].findall(W+"tc")
    body = rows[1].findall(W+"tc")
    if len(head)!=len(widths) or len(body)!=len(widths):
        return
    props = table.find(W+"tblPr")
    result = dict(widths=widths, indent=_num(_val(props,"tblInd","w"),0),
                  height=_num(_val(rows[1].find(W+"trPr"),"trHeight"),0))
    if _val(props,"tblW","type") == "pct":
        result["pct"] = _num(_val(props,"tblW","w"))
    result["mergeFirst"] = _val(body[0].find(W+"tcPr"),"vMerge")=="restart"
    result["separateUnit"] = len(body[0].findall(W+"p"))>1
    result["noWrap"] = all(cell.find(f"{W}tcPr/{W}noWrap") is not None and
                           _val(cell.find(W+"tcPr"),"noWrap") not in ("0","false","off")
                           for cell in body)
    sections = [("head",head),("cells",body)]
    last = rows[-1].findall(W+"tc")
    if (len(last)==2 and len(widths)>2 and
            _num(_val(last[0].find(W+"tcPr"), "gridSpan")) == len(widths)-1):
        sections.append(("total",last))
    for name,cells in sections:
        formats = [measure(p) for cell in cells if (p:=cell.find(W+"p")) is not None]
        if len(formats)!=len(cells):
            return
        result[name+"Align"] = [f.get("jc","left") for f in formats]
        result[name] = dict(Counter(tuple(sorted(f.items())) for f in formats).most_common(1)[0][0])
        result[name+"Fill"] = _val(cells[0].find(W+"tcPr"), "shd", "fill")
    return result


def validated_table(src, validate_style):
    widths = src.get("widths")
    if not (isinstance(widths, list) and 1 <= len(widths) <= 32
            and all(type(n) is int and 0 < n < 32000 for n in widths) and sum(widths)<32000):
        return
    table = {"widths": widths}
    for key in ("mergeFirst", "separateUnit", "noWrap"):
        table[key] = src.get(key) is True
    for key,low,high in (("indent",-2400,2400), ("height",0,3000), ("pct",1000,6000)):
        value = src.get(key)
        if type(value) is int and low<=value<=high:
            table[key] = value
    for name in ("head","cells","total"):
        if not isinstance(src.get(name),dict):
            if name=="total":
                break
            return
        table[name] = validate_style(src[name])
        align = src.get(name+"Align")
        if isinstance(align,list) and len(align)==(2 if name=="total" else len(widths)) and all(a in ALIGN for a in align):
            table[name+"Align"] = align
        fill = src.get(name+"Fill")
        if isinstance(fill,str) and re.fullmatch(r"[a-fA-F0-9]{6}",fill):
            table[name+"Fill"] = fill
    return table


def _is_total(label):
    return bool(re.search(r"(?:合计|总计|小计|总额|共计)",label))


def collect_totals(shape, rows, lines, index):
    """Only move unambiguous, adjacent label/amount pairs. Keep punctuation and units."""
    if "total" not in shape:
        return index
    while index < len(lines):
        text = lines[index].strip()
        if not text:
            index += 1
            continue
        pair = re.fullmatch(r"([^|：:\n]{1,80}[：:])(\s*[￥¥]?\s*[-+]?\d[\d.,，]*(?:\s*[万亿]?元)?[。；;]?)",text)
        if not pair or not _is_total(pair[1]):
            break
        rows.append([(0,pair[1])] + [(0,"")]*(len(shape["widths"])-2) + [(0,pair[2])])
        index += 1
    return index


def restore_table(table, shape, rows, layout):
    from docx.oxml import OxmlElement
    from docx.shared import Twips
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
    from .word_sample import apply_paragraph

    props = table._tbl.tblPr
    width = props.find(W+"tblW")
    grid = sum(shape["widths"])
    # Some editors clamp >100% tables to the text area, wrapping the
    # last decimal of every amount. Retain the actual column grid when it fits.
    available = round((layout["page_size_cm"][0] - layout["margins_cm"][2]) * 1440/2.54)
    if shape.get("pct",0)>5000 and grid + shape.get("indent",0) < available:
        width.set(W+"type","dxa")
        width.set(W+"w",str(grid))
    elif "pct" in shape:
        width.set(W+"type","pct")
        width.set(W+"w",str(shape["pct"]))
    if shape.get("indent"):
        indent = OxmlElement("w:tblInd")
        indent.set(W+"type","dxa")
        indent.set(W+"w",str(shape["indent"]))
        props.insert_element_before(indent, "w:tblLayout","w:tblLook")
    # Only merge blank continuation cells. Never hide values in a changed row.
    totals = set()
    if "total" in shape and len(shape["widths"])>2:
        for i in range(len(rows)-1,0,-1):
            row = rows[i]
            if not _is_total(row[0][1]) or any(v.strip() for _,v in row[1:-1]) or not row[-1][1].strip():
                break
            totals.add(i)
    if shape.get("mergeFirst") and rows[1][0][1].strip():
        end = 1
        while end+1 < len(rows) and end+1 not in totals and not rows[end+1][0][1].strip():
            end += 1
        if end > 1:
            table.cell(1,0).merge(table.cell(end,0))
    if shape.get("separateUnit"):
        first = table.cell(1,0).paragraphs[0]
        if len(first.runs)==1:
            first.runs[0].text = re.sub(r"^([\d,.，]+)([万亿]?元)$",r"\1\n\2",first.text)
    for i,row in enumerate(table.rows):
        if shape.get("height"):
            row.height = Twips(shape["height"])
            row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
        if i in totals:
            cells = row.cells
            cells = (cells[0].merge(cells[-2]),cells[-1])
        else:
            cells = row.cells
        area = "head" if i==0 else "total" if i in totals else "cells"
        for j,cell in enumerate(cells):
            name = "cells" if area=="total" and j else area
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            if shape.get(area+"Fill"):
                fill = OxmlElement("w:shd")
                fill.set(W+"fill",shape[area+"Fill"])
                cell._tc.tcPr.insert_element_before(fill,"w:vAlign")
            fmt = shape[name].copy()
            if area+"Align" in shape:
                fmt["jc"] = shape[area+"Align"][j]
            if shape.get("noWrap") and cell._tc.tcPr.find(W+"noWrap") is None:
                cell._tc.tcPr.insert_element_before(OxmlElement("w:noWrap"),"w:vAlign")
                if re.fullmatch(r"[￥¥]?[\d,.，]+(?:%|％|[万亿]?元)?",cell.text.strip()):
                    fmt["autoSpaceDN"] = False
                    if area=="total" and cell.text.strip().endswith("元"):
                        # Allow the currency unit supplied outside the Markdown table
                        # to stay with the digits when brought back into the grid.
                        fmt["tracking"] = min(fmt.get("tracking",0),-3)
                    # A full-width unit after an amount needs the cell padding.
                    margin = OxmlElement("w:tcMar")
                    for side in ("left","right"):
                        edge = OxmlElement("w:"+side)
                        edge.set(W+"type","dxa")
                        edge.set(W+"w","32")
                        margin.append(edge)
                    cell._tc.tcPr.insert_element_before(margin,"w:vAlign")
            for p in cell.paragraphs:
                apply_paragraph(p,"cell",layout,fmt=fmt)

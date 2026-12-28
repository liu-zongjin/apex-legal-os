"""Column formats belong to the table design. Only new Markdown supplies data."""
import asyncio
from io import BytesIO
import json

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Pt, Twips

from backend.ask_export_rendering import render_docx
from backend.word_layout_routes import _validated_custom_word_layout
from backend.word_sample import W, _validated_style, recognize
from backend.word_sample_table import collect_totals, restore_table, select_table, validated_table


def _node(tag, **values):
    node = OxmlElement("w:"+tag)
    for key, value in values.items():
        node.set(W+key, str(value))
    return node


def _sample():
    doc = Document()
    doc.add_paragraph("案例检索报告")
    doc.add_paragraph("旧案说明。")
    for _ in range(2):
        table = doc.add_table(rows=6, cols=2)
        widths = [1800, 7200]
        for col, w in zip(table.columns, widths):
            col.width = Twips(w)
        table.autofit = True
        props = table._tbl.tblPr
        props.find(W+"tblW").attrib.update({W+"w":"9000", W+"type":"dxa"})
        borders = _node("tblBorders")
        for name in ("top", "left", "bottom", "right", "insideH", "insideV"):
            borders.append(_node(name, val="single", sz=7, color="3170A3"))
        props.insert_element_before(_node("jc", val="center"), "w:tblLayout")
        props.insert_element_before(_node("tblInd", w=0, type="dxa"), "w:tblLayout")
        props.insert_element_before(borders, "w:tblLayout")
        mar = _node("tblCellMar")
        mar.append(_node("top", w=48, type="dxa"))
        props.insert_element_before(mar, "w:tblLook")
        for i, row in enumerate(table.rows):
            for j, cell in enumerate(row.cells):
                cell.width = Twips(widths[j])
                tc = cell._tc.tcPr
                if j == 0:
                    tc.append(_node("shd", fill="EEF3F6"))
                mar = _node("tcMar")
                mar.append(_node("left", w=75+j*50, type="dxa"))
                tc.append(mar)
                tc.append(_node("vAlign", val="bottom" if j else "center"))
                p = cell.paragraphs[0]
                p.alignment = 0 if j else 1
                r = p.add_run("旧案机密")
                r.font.name = "Arial" if j else "Calibri"
                r.font.size = Pt((12 if i else 14)-j)
                r.bold = not j
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def test_repeated_report_tables_keep_column_fonts_box_and_widths():
    report = asyncio.run(recognize(_sample()))
    layout = _validated_custom_word_layout(json.loads(json.dumps(report["layout"])))
    assert "旧案" not in str(layout)
    markdown = "| 主题 | 新案材料 |\n|---|---|\n" + "\n".join(f"| 新问题{i} | 新意见{i} |" for i in range(5))
    text = "# 案例检索报告\n说明。\n" + markdown + "\n另一组。\n" + markdown
    doc = Document(BytesIO(render_docx({"answer_only":True, "answer":text}, "test", resolve_layout=lambda _:layout)))
    assert len(doc.tables) == 2 and "旧案" not in doc._element.xml
    for table in doc.tables:
        assert table.autofit and len(table.rows) == 6
        assert [c.width.twips for c in table.columns] == [1800, 7200]
        props = table._tbl.tblPr
        assert props.find(W+"tblW").get(W+"w") == "9000"
        assert props.find(W+"tblInd").get(W+"w") == "0"
        assert props.find(W+"jc").get(W+"val") == "center"
        assert props.find(W+"tblBorders/"+W+"insideV").get(W+"sz") == "7"
        assert props.find(W+"tblCellMar/"+W+"top").get(W+"w") == "48"
        for i in (0, 1, 5):
            a, b = table.rows[i].cells
            assert a._tc.tcPr.find(W+"shd").get(W+"fill") == "EEF3F6"
            assert b._tc.tcPr.find(W+"shd") is None
            assert [c._tc.tcPr.find(W+"tcMar/"+W+"left").get(W+"w") for c in (a,b)] == ["75","125"]
            assert [c._tc.tcPr.find(W+"vAlign").get(W+"val") for c in (a,b)] == ["center","bottom"]
            runs = [c.paragraphs[0].runs[0] for c in (a,b)]
            assert [r.font.name for r in runs] == ["Calibri", "Arial"]
            assert [r.font.size.pt for r in runs] == ([12, 11] if i else [14, 13])
            assert [r.bold for r in runs] == [True, False]
        assert table.cell(5,1).text == "新意见4"


def test_distinct_table_grids_row_heights_and_page_flow():
    from tests.test_word_sample_gaps import _layout, _render
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("说明。")
    for widths in ([1450, 2700, 4840, 10], [2010, 6990]):
        table = doc.add_table(rows=3, cols=len(widths))
        for col, width in zip(table.columns,widths):
            col.width=Twips(width)
        if len(widths)==4:
            for row in table.rows:
                row.cells[2].merge(row.cells[3])
        table.rows[2].height=Twips(650 if len(widths)==4 else 810)
        table.rows[1]._tr.get_or_add_trPr().append(_node("cantSplit"))
    layout=_layout(doc)
    out=_render(layout,"# 法律意见书\n说明。\n|甲|乙|丙|\n|---|---|---|\n|一|二|三|\n"
                "|四|五|六|\n其他。\n|前|后|\n|---|---|\n|一|二|\n|三|四|")
    assert [[col.width.twips for col in t.columns] for t in out.tables]==[[1450,2700,4850],[2010,6990]]
    assert [t.rows[2].height.twips for t in out.tables]==[650,810]
    for table in out.tables:
        assert [bool(row._tr.xpath("./w:trPr/w:cantSplit")) for row in table.rows]==[False,True,False]
        assert not table._tbl.xpath(".//w:tblHeader")
    assert out.tables[0].cell(2,2).text=="六"


def test_table_styles_and_row_overrides_survive_layout_roundtrip():
    from docx.enum.style import WD_STYLE_TYPE
    from docx.enum.table import WD_ROW_HEIGHT_RULE
    from tests.test_word_sample_gaps import _layout, _render

    doc = Document()
    doc.add_paragraph("案例检索报告")
    doc.add_paragraph("旧案说明。")
    doc.settings.element.find(W+"compat").insert(0, _node("adjustLineHeightInTable"))
    base = doc.styles.add_style("旧案表式", WD_STYLE_TYPE.TABLE)
    base.base_style = doc.styles["Table Grid"]
    rpr = _node("rPr")
    rpr.extend((_node("rFonts", ascii="Arial", hAnsi="Arial"), _node("sz", val=18)))
    base.element.append(rpr)
    style = doc.styles.add_style("旧案表式二", WD_STYLE_TYPE.TABLE)
    style.base_style = base
    first = _node("tblStylePr", type="firstRow")
    rpr, tcpr = _node("rPr"), _node("tcPr")
    rpr.append(_node("b"))
    tcpr.append(_node("shd", fill="EDF3FF"))
    first.extend((rpr, tcpr))
    style.element.append(first)
    table = doc.add_table(rows=3, cols=2)
    table.style = style
    table._tbl.tblPr.find(W+"tblW").attrib.update({W+"type":"pct", W+"w":"5069"})
    for i,row in enumerate(table.rows):
        for j,cell in enumerate(row.cells):
            cell._tc.tcPr.tcW.attrib.update({W+"type":"pct", W+"w":str((750,4250)[j])})
            p = cell.paragraphs[0]
            p.paragraph_format.line_spacing = Pt(20 if i==2 and j==1 else 23)
            run = p.add_run("旧案数据")
            if i==0 and j==1:
                run.bold = False
    table.cell(2,1).add_paragraph("旧案注释").runs[0].font.size = Pt(8)
    table.rows[2].height = Pt(45)
    table.rows[2].height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
    layout = _layout(doc)
    assert "旧案" not in str(layout)
    assert layout["sample"]["page"]["adjustLineHeightInTable"] is True
    text = "# 案例检索报告\n说明。\n| 甲 | 乙 |\n|---|---|\n| 新案 | 内容 |\n| 备注 | 新值<br>新注 |"
    out = _render(layout,text)
    assert out.settings.element.find(W+"compat/"+W+"adjustLineHeightInTable").get(W+"val") == "1"
    table = out.tables[0]
    props = table._tbl.tblPr
    assert props.find(W+"tblW").get(W+"type") == "pct" and props.find(W+"tblW").get(W+"w") == "5069"
    assert props.find(W+"tblBorders/"+W+"insideH").get(W+"val") == "single"
    assert table.cell(1,1)._tc.tcPr.tcW.get(W+"type") == "pct"
    assert table.cell(1,1)._tc.tcPr.tcW.get(W+"w") == "4250"
    assert table.cell(0,1)._tc.tcPr.find(W+"shd").get(W+"fill") == "EDF3FF"
    assert [c.paragraphs[0].runs[0].bold for c in table.rows[0].cells] == [True, False]
    assert table.cell(1,0).paragraphs[0].runs[0].font.name == "Arial"
    assert table.rows[2].height_rule == WD_ROW_HEIGHT_RULE.EXACTLY
    ps = table.cell(2,1).paragraphs
    assert [p.text for p in ps] == ["新值","新注"]
    assert ps[0].paragraph_format.line_spacing.pt == 20
    assert [p.runs[0].font.size.pt for p in ps] == [9,8]
    # A longer answer must not inherit a fixed height or a note at the old position.
    longer = _render(layout,text+"\n| 新项目 | 其他说明 |").tables[0]
    assert longer.rows[2].height_rule is None
    assert len(longer.cell(2,1).paragraphs)==1
    assert longer.cell(2,1).paragraphs[0].paragraph_format.line_spacing.pt == 23


def test_last_cell_grid_gaps_and_mixed_runs_only_when_structure_matches():
    from tests.test_word_sample_gaps import _layout, _render
    doc = Document()
    doc.styles["Normal"].element.get_or_add_rPr().append(_node("lang",val="en-US",eastAsia="zh-CN"))
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("说明。")
    table = doc.add_table(rows=4, cols=3)
    for col,width in zip(table.columns,(2000,6990,10)):
        col.width = Twips(width)
    for i,row in enumerate(table.rows):
        a, b, end = row.cells
        a.text = "旧案"
        if i==2:
            row._tr.remove(end._tc)
            props = row._tr.get_or_add_trPr()
            props.extend((_node("gridAfter", val=1),_node("wAfter", type="pct", w=6)))
            b.paragraphs[0].add_run("旧案").bold = True
            middle = b.paragraphs[0].add_run("记录")
            middle.font.size = Pt(9)
            middle._r.rPr.append(_node("lang",val="en-US",eastAsia="zh-CN"))
            b.paragraphs[0].add_run("文本").bold = False
        else:
            b.merge(end).text = "旧案资料"
    layout = _layout(doc)
    assert "旧案" not in str(layout)
    text = "# 法律意见书\n说明。\n| 项目 | 摘要 |\n|---|---|\n| 甲 | 说明 |\n| 乙 | 新案文字内容 |\n| 丙 | 备注 |"
    table = _render(layout,text).tables[0]
    assert [c.width.twips for c in table.columns] == [2000,6990,10]
    assert [r._tr.tc_lst[-1].grid_span for r in table.rows] == [2,2,1,2]
    row = table.rows[2]
    assert row._tr.trPr.find(W+"gridAfter").get(W+"val")=="1"
    assert row._tr.trPr.find(W+"wAfter").get(W+"w")=="6"
    runs = row.cells[1].paragraphs[0].runs
    assert [r.text for r in runs] == ["新案","文字","内容"]
    assert runs[0].bold and runs[1].font.size.pt==9 and not runs[2].bold
    assert [r._r.rPr.find(W+"lang") is not None for r in runs] == [False,True,False]
    changed = _render(layout,text+"\n| 丁 | 新增行 |").tables[0]
    assert [c.width.twips for c in changed.columns] == [2000,7000]
    assert len(changed.rows[2].cells[1].paragraphs[0].runs) == 1
    assert not changed._tbl.xpath(".//w:gridAfter")


def test_column_and_table_settings_reject_untrusted_data():
    shape = {"head":{}, "cells":{}, "widths":[1500, 4000], "layout":"bad", "width":True,
             "margins":{"bad":5,"left":-1,"right":110}, "borders":{"top":{"val":"single","raw":"bad"}},
             "cellsColumns":[{"style":{"sz":22,"raw":"bad"},"vertical":"bad","fill":"bad",
                              "borders":{"bad":{}, "left":{"val":"bad"}}, "margins":{"top":False}},
                             {"style":{}, "fill":"13FF21","raw":"bad"}],
             "headColumns":[{"style":{}}],
             "rowRules":[[0,False,False]]*3, "exactRows":[True,20],
             "trailingGrid":{"width":10,"gaps":[[2,"bad",4]]},
             "exceptions":[[2,0,{"style":{"raw":"bad","_inline":{"spans":[[1,0],[1,2]],"palette":[{}]}},
                                  "pct":6001,"following":[{"raw":"bad"}]*8}],
                           [1,0,{"style":{}}],[2,True,{"style":{}}],[3,0,{"style":{}}]]}
    safe = validated_table(shape,_validated_style)
    assert "bad" not in str(safe)
    assert "headColumns" not in safe and "layout" not in safe and "width" not in safe
    assert safe["margins"] == {"right":110}
    assert safe["borders"] == {"top":{"val":"single"}}
    assert safe["cellsColumns"][0] == {"style":{"sz":22},"noWrap":False}
    assert safe["cellsColumns"][1]["fill"] == "13FF21"
    assert "exactRows" not in safe and "trailingGrid" not in safe
    assert safe["exceptions"] == [[2,0,{"style":{},"noWrap":False}]]


def test_legacy_amount_layout_keeps_total_no_wrap_and_gray_row():
    shape = validated_table({"widths":[1300,3000,4000], "head":{}, "headFill":"D9D9D9",
                             "cells":{"sz":22}, "total":{"b":True}, "pct":5250,"noWrap":True}, _validated_style)
    doc = Document()
    rows = [["类别","说明","金额"], ["一","新项目","20.00元"], ["合计：","","20.00元"]]
    table = doc.add_table(rows=3, cols=3)
    for row, values in zip(table.rows,rows):
        for cell, value in zip(row.cells,values):
            cell.text = value
    restore_table(table,shape,rows,{"body_size":11, "body_font":"宋体",
                                    "page_size_cm":[21,29.7], "margins_cm":[2,2,2,2]})
    assert table._tbl.tblPr.find(W+"tblW").get(W+"w") == "8300"
    assert table.cell(0,2)._tc.tcPr.find(W+"shd").get(W+"fill") == "D9D9D9"
    assert table.cell(2,0)._tc.grid_span == 2
    amount = table.cell(2,2)
    assert amount.text == "20.00元" and amount._tc.tcPr.find(W+"noWrap") is not None
    assert amount._tc.tcPr.find(W+"tcMar/"+W+"left").get(W+"w") == "32"
    assert amount.paragraphs[0].runs[0]._r.rPr.find(W+"spacing").get(W+"val") == "-3"


def test_measured_no_wrap_amounts_keep_native_percentages_and_spacing():
    from tests.test_word_sample_gaps import _layout, _render
    doc = Document()
    doc.add_paragraph("仲裁申请书")
    doc.add_paragraph("计算说明。")
    table = doc.add_table(rows=3, cols=3)
    table.autofit = False
    for col,w in zip(table.columns,[1200,3000,4000]):
        col.width = Twips(w)
    table._tbl.tblPr.find(W+"tblW").attrib.update({W+"type":"pct",W+"w":"5200"})
    table.cell(2,0).merge(table.cell(2,1))
    for i,row in enumerate(table.rows):
        widths = [2500,2500] if i==2 else [850,1650,2500]
        for tc,w in zip(row._tr.tc_lst,widths):
            tc.tcPr.tcW.attrib.update({W+"type":"pct",W+"w":str(w)})
            tc.tcPr.append(_node("noWrap"))
            tc.p_lst[0].get_or_add_pPr().append(_node("autoSpaceDN"))
    draft = "# 仲裁申请书\n计算说明。\n|序号|类别|金额|\n|---|---|---|\n|1|本金|220.00元|\n|合计||220.00元|"
    restored = _render(_layout(doc),draft).tables[0]
    assert restored._tbl.tblPr.find(W+"tblW").attrib=={W+"type":"pct",W+"w":"5200"}
    for old,new in zip(table.rows,restored.rows):
        assert [tc.tcPr.tcW.attrib for tc in old._tr.tc_lst]==[tc.tcPr.tcW.attrib for tc in new._tr.tc_lst]
    for amount in (restored.cell(1,2),restored.cell(2,2)):
        assert amount._tc.tcPr.find(W+"noWrap") is not None
        assert amount._tc.tcPr.find(W+"tcMar") is None
        assert amount.paragraphs[0]._p.pPr.find(W+"autoSpaceDN").get(W+"val")=="1"
        assert amount.paragraphs[0].runs[0]._r.rPr.find(W+"spacing") is None


def test_table_and_mixed_inline_runs_inherit_normal_instead_of_the_body_size():
    from tests.test_word_sample_gaps import _layout, _render
    doc = Document()
    # Some producers omit the default size entirely. The body paragraphs
    # then have direct formatting unrelated to the Normal text in cells.
    for node in doc.styles.element.xpath("./w:docDefaults/w:rPrDefault/w:rPr/w:sz"):
        node.getparent().remove(node)
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("原来的说明文字。").runs[0].font.size = Pt(15)
    table = doc.add_table(rows=2,cols=2)
    table.cell(1,0).text = "甲"
    p = table.cell(1,1).paragraphs[0]
    p.add_run("原标签").font.size = Pt(12)
    p.add_run("乙")
    layout = _layout(doc)
    normal = layout["sample"]["page"]["normalSize"]/2
    assert normal != layout["body_size"] == 15
    out = _render(layout,"# 法律意见书\n说明。\n|名称|内容|\n|---|---|\n|丙|新标签丁|")
    assert out.paragraphs[1].runs[0].font.size.pt == 15
    assert out.tables[0].cell(1,0).paragraphs[0].runs[0].font.size.pt == normal
    mixed = out.tables[0].cell(1,1).paragraphs[0].runs
    assert [(r.text,r.font.size.pt) for r in mixed]==[("新标签",12),("丁",normal)]
    assert layout["body_size"] == 15


def test_long_form_cell_recovers_paragraphs_and_does_not_force_breaks_on_new_content():
    from tests.test_word_sample_gaps import _layout, _render
    doc = Document()
    doc.add_paragraph("民事起诉状")
    doc.add_paragraph("原稿。")
    table = doc.add_table(rows=3,cols=2)
    cell = table.cell(2,1)
    for i in range(20):
        p = cell.add_paragraph() if i else cell.paragraphs[0]
        p.paragraph_format.line_spacing = Pt(14+i)
        if i!=5:
            p.add_run("原稿内容").font.size = Pt(10+i%3)
    layout = _layout(doc)
    assert "原稿内容" not in str(layout)
    header = "# 民事起诉状\n说明。\n|项目|内容|\n|---|---|\n|甲|简要|\n|乙|"
    items = ["" if i==5 else f"新段落{i}" for i in range(20)]
    restored = _render(layout,header+"<br>".join(items)+"|").tables[0].cell(2,1)
    assert [p.text for p in restored.paragraphs]==items
    assert [p.paragraph_format.line_spacing.pt for p in restored.paragraphs]==list(range(14,34))
    assert restored.paragraphs[19].runs[0].font.size.pt==11
    assert not restored._tc.xpath(".//w:br")
    shorter = _render(layout,header+"变更<br>内容|").tables[0].cell(2,1)
    assert len(shorter.paragraphs)==1 and shorter.text=="变更\n内容"
    profile = {"head":{},"cells":{},"widths":[6000],"cellsColumns":[{"style":{},"following":[{}]*32}]}
    assert "following" not in validated_table(profile,_validated_style)["cellsColumns"][0]


def test_inserted_table_does_not_lose_later_column_design():
    from tests.test_word_sample_gaps import _layout, _render
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("说明。")
    for widths in ([2000,7000],[1100,3000,4900],[1800,7200]):
        table = doc.add_table(rows=2,cols=len(widths))
        for col,width in zip(table.columns,widths):
            col.width = Twips(width)
    layout = _layout(doc)
    out = _render(layout,"# 法律意见书\n说明。\n|甲|乙|\n|---|---|\n|一|二|\n"
                  "新表。\n|丙|\n|---|\n|三|\n其后。\n|丁|戊|己|\n|---|---|---|\n|四|五|六|")
    assert [len(t.columns) for t in out.tables] == [2,1,3]
    assert [col.width.twips for col in out.tables[2].columns] == [1100,3000,4900]
    assert out.tables[2].cell(1,2).text=="六"
    sample = layout["sample"]
    assert select_table(sample,2,[["",""]])["widths"] == [1800,7200]
    assert select_table(sample,0,[["",""]])["widths"] == [2000,7000]
    assert select_table(sample,1,[["","","",""]]) is None
    assert select_table({"tableVariants":sample["tableVariants"]},0,[["","",""]])["widths"] == [1100,3000,4900]


def test_changed_group_cells_keep_new_values_and_new_run_emphasis():
    from docx.enum.table import WD_ROW_HEIGHT_RULE
    from tests.test_word_sample_gaps import _layout, _render
    doc = Document()
    doc.add_paragraph("法律意见书")
    doc.add_paragraph("说明。")
    table = doc.add_table(rows=5,cols=3)
    for i in (1,3):
        table.cell(i,0).merge(table.cell(i+1,0)).text = "旧案"
    table.cell(1,2).merge(table.cell(2,2)).text = "旧分类"
    p = table.cell(1,1).paragraphs[0]
    p.add_run("旧说明")
    p.paragraph_format.line_spacing = Pt(18)
    table.cell(1,1).add_paragraph("旧注释").paragraph_format.line_spacing = Pt(18)
    table.rows[1].height = Pt(18)
    table.rows[1].height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
    layout = _layout(doc)
    text = ("# 法律意见书\n说明。\n|甲|**乙**|丙|\n|---|---|---|\n"
            "|一|**重要**新案<br>后文|分类|\n||甲项||\n|二|乙项|其他|\n||丙项|附注|")
    table = _render(layout,text).tables[0]
    assert len(table._tbl.xpath(".//w:vMerge")) == 6
    assert [cell.paragraphs[0].runs[0].bold for cell in table.rows[0].cells] == [False,True,False]
    ps = table.cell(1,1).paragraphs
    assert [p.text for p in ps] == ["重要新案","后文"]
    assert [r.bold for r in ps[0].runs] == [True,False]
    assert table.rows[1].height_rule==WD_ROW_HEIGHT_RULE.AT_LEAST
    changed = _render(layout,text.replace("||甲项||","|新值|甲项|新分类|")).tables[0]
    assert len(changed._tbl.xpath(".//w:vMerge")) == 2
    assert [c.text for c in changed.rows[2].cells]==["新值","甲项","新分类"]
    assert changed.cell(4,0).text=="二"
    assert "旧案" not in str(layout) and "旧注释" not in changed._tbl.xml


def test_single_column_cannot_absorb_an_adjacent_amount_or_invalid_merges():
    shape = validated_table({"head":{},"cells":{},"widths":[6400],"total":{},
                             "verticalGroups":[[0,1,True]],"rowRules":[[0,False,False]]*2},_validated_style)
    assert "total" not in shape and "verticalGroups" not in shape
    rows = [[(0,"项目")],[(0,"金额说明")]]
    assert collect_totals(shape,rows,["合计：23元"],0) == 0
    assert len(rows)==2


def test_full_grid_preserves_mixed_rectangles_without_repeating_text_or_hiding_edits():
    from tests.test_word_sample_gaps import _layout, _render
    doc = Document()
    doc.add_paragraph("上诉状")
    doc.add_paragraph("说明。")
    table = doc.add_table(rows=5, cols=4)
    for c,w in zip(table.columns,[1500,1600,1800,2200]):
        c.width = Twips(w)
    table.cell(0,1).merge(table.cell(0,2)).text = "原分类"
    group = table.cell(1,1).merge(table.cell(2,2))
    group.text = "原案"
    group.add_paragraph("旧值")
    group.paragraphs[0].runs[0].font.size = Pt(13)
    group.paragraphs[1].runs[0].font.size = Pt(9)
    group._tc.tcPr.tcW.attrib.update({W+"w":"2394", W+"type":"pct"})
    table.cell(2,0).merge(table.cell(3,0)).text = "原组名"
    table.cell(3,2)._tc.tcPr.append(_node("shd",fill="AABBCC"))
    table.cell(4,0).merge(table.cell(4,2)).text = "\t原汇总"
    table.cell(4,3).text = "原数量  "
    layout = _layout(doc)
    assert "原案" not in str(layout) and "原汇总" not in str(layout)
    answer = ("# 上诉状\n说明。\n|行|分类|分类|摘要|\n|---|---|---|---|\n"
              "|甲|新案<br>金额|新案<br>金额|一|\n|乙|新案<br>金额||二|\n"
              "|乙|单元一|单元二|三|\n|合计|合计|合计|10|")
    out = _render(layout,answer).tables[0]
    assert [len(r._tr.tc_lst) for r in out.rows] == [3,3,3,4,2]
    assert [out._tbl.tr_lst[i].tc_lst[1].vMerge for i in (1,2)] == ["restart","continue"]
    assert out.cell(0,1).width.twips == 3400 and out.cell(4,0).width.twips == 4900
    assert out.cell(1,1)._tc.tcPr.tcW.get(W+"w")=="2394"
    assert out.cell(1,1)._tc.tcPr.tcW.get(W+"type")=="pct"
    assert [p.text for p in out.cell(2,2).paragraphs]==["新案","金额"]
    assert [p.runs[0].font.size.pt for p in out.cell(2,2).paragraphs]==[13,9]
    assert out.cell(3,2)._tc.tcPr.find(W+"shd").get(W+"fill")=="AABBCC"
    assert out.cell(4,0).text=="\t合计" and out.cell(4,3).text=="10  "
    assert out._tbl.xml.count("新案")==1 and out._tbl.xml.count("乙")==1
    revised = _render(layout,answer.replace("新案<br>金额||二","新案<br>金额|补充|二")
                      .replace("分类|分类","分类|**分类**")).tables[0]
    assert [len(r._tr.tc_lst) for r in revised.rows] == [4,4,4,4,2]
    assert revised.cell(2,2).text=="补充" and revised.cell(0,2).paragraphs[0].runs[0].bold
    assert [revised.cell(1,j).width.twips for j in (1,2)]==[1600,1800]
    assert revised.cell(2,0)._tc is revised.cell(3,0)._tc
    longer = _render(layout,answer+"\n|丙|明细|附注|四|").tables[0]
    assert not longer._tbl.xpath(".//w:gridSpan|.//w:vMerge")


def test_floating_table_uses_bounded_position_only_for_matching_row_count():
    from tests.test_word_sample_gaps import _layout, _render
    doc = Document()
    doc.add_paragraph("答辩状")
    doc.add_paragraph("说明。")
    p = doc.add_table(rows=2,cols=2)._tbl.tblPr
    p.insert(0,_node("tblpPr",leftFromText=150,rightFromText=150,vertAnchor="text",
                     horzAnchor="page",tblpX=1280,tblpY=-20))
    p.insert(1,_node("tblOverlap",val="never"))
    layout = _layout(doc)
    answer = "# 答辩状\n说明。\n|甲|乙|\n|---|---|\n|一|二|"
    out = _render(layout,answer).tables[0]._tbl.tblPr
    assert out.find(W+"tblpPr").attrib == p.find(W+"tblpPr").attrib
    assert out.find(W+"tblOverlap").get(W+"val")=="never"
    assert not _render(layout,answer+"\n|三|四|").tables[0]._tbl.xpath(".//w:tblpPr|.//w:tblOverlap")


def test_ambiguous_grid_geometry_and_untrusted_coordinates_are_discarded():
    shape = dict(head={},cells={},widths=[1200,3500,1800],rowRules=[[0,False,False]]*3,
                 compactGrid=[True,2],overlap="bad",position={"tblpX":False,"tblpY":31700,
                 "tblpXSpec":"bad","leftFromText":-1,"horzAnchor":"bad","text":"bad"})
    for groups in ([[0,2,1,2],[2,2,0,2]], [[0,1,True,2]], [[2,2,2,2]], [[0,2,1,0]]):
        safe = validated_table(dict(shape,mergeGroups=groups),_validated_style)
        assert not {"overlap","compactGrid","position","mergeGroups"}.intersection(safe)


def test_generated_evidence_rows_are_independent_even_when_values_repeat():
    # Generated lists contain separate records, not expanded Markdown grid slots.
    doc = Document()
    rows = [["序号","名称","证明事项"],["01","材料甲","同一事项"],["02","材料乙","同一事项"]]
    table = doc.add_table(rows=3,cols=3)
    for row,values in zip(table.rows,rows):
        for cell,value in zip(row.cells,values):
            cell.text = value
    shape = validated_table(dict(widths=[1200,3300,3500],head={},cells={},
                                 rowRules=[[0,False,False]]*3,mergeGroups=[[1,2,2,1]]),_validated_style)
    restore_table(table,shape,rows,{"body_size":11,"body_font":"宋体",
                                    "page_size_cm":[21,29.7],"margins_cm":[2,2,2,2]})
    assert not table._tbl.xpath(".//w:vMerge")
    assert table._tbl.xml.count("同一事项")==2


def test_cell_alignment_inherits_default_paragraph_before_table_justification():
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    doc = Document()
    doc.add_paragraph("民事答辩状")
    doc.styles["Normal"].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    style = doc.styles["Table Grid"].element
    prop = style.find(W+"pPr")
    if prop is None:
        prop = _node("pPr")
        style.append(prop)
    prop.append(_node("jc",val="both"))
    table = doc.add_table(2,2,style="Table Grid")
    for row in table.rows:
        for c in row.cells:
            c.text = "一段说明"
    table.cell(1,1).paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    buf = BytesIO()
    doc.save(buf)
    layout = asyncio.run(recognize(buf.getvalue()))["layout"]
    assert layout["sample"]["table"]["cellsAlign"]==["left","right"]

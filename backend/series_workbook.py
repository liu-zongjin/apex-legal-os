"""Read series spreadsheets, compare rows and render the Excel export."""

from __future__ import annotations

import io
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter, range_boundaries

from .case_manager_values import row_dict as _row
from .series_profile import (
    BUILTIN_COLUMN_KEYS, DEFAULT_SERIES_COLUMNS, DEFAULT_TABLE_SETTINGS, EDITABLE_CASE_FIELDS,
    _custom_key, _header_builtin, _is_amount_header, _profile_columns, _text,
)
from .series_queries import child_summary, parse_table_amount


def parse_series_workbook(data: bytes, *, initial: bool) -> Dict[str, Any]:
    workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    return generic_workbook_payload(workbook) if initial else smart_workbook_payload(workbook)


def workbook_payload(workbook: Any) -> Dict[str, Any]:
    result: Dict[str, Any] = {"series": {}, "children": [], "parties": [], "case_numbers": [], "claims": [], "milestones": []}
    errors: List[Dict[str, Any]] = []
    sheet_map = {"系列信息": "series", "子案件": "children", "当事人": "parties", "案号": "case_numbers", "请求项": "claims", "进度节点": "milestones"}
    headers = {
        "children": ["子案编号", "子案名称", "案件类型", "当前阶段", "案情模式", "案情差异", "合同模式", "合同差异", "其他差异", "侧重点", "备忘"],
        "parties": ["子案编号", "类别", "诉讼地位", "名称", "统一社会信用代码"],
        "case_numbers": ["子案编号", "性质", "案号", "受理机构", "承办人联系方式", "一审立案时间", "一审判决送达时间", "二审立案时间", "二审判决生效时间"],
        "claims": ["子案编号", "共同请求编号", "处理方式", "请求编号", "请求内容", "金额", "币种", "计算口径", "依据", "备注"],
        "milestones": ["子案编号", "节点类型", "标题", "状态", "时间", "备注"],
    }
    if "系列信息" in workbook.sheetnames:
        ws = workbook["系列信息"]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row and row[0]:
                result["series"] = {"title": _text(row[0]), "case_type": _text(row[1] if len(row) > 1 else ""), "common_facts": _text(row[2] if len(row) > 2 else ""), "common_contract_terms": _text(row[3] if len(row) > 3 else ""), "series_memo": _text(row[4] if len(row) > 4 else "")}
                break
    for sheet_name, key in sheet_map.items():
        if key == "series" or sheet_name not in workbook.sheetnames:
            continue
        ws = workbook[sheet_name]
        actual = [_text(cell.value) for cell in ws[1]]
        missing = [name for name in headers[key] if name not in actual]
        if missing:
            errors.append({"sheet": sheet_name, "row": 1, "message": f"缺少列：{'、'.join(missing)}"})
            continue
        positions = {name: actual.index(name) for name in headers[key]}
        for row_number, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            if not any(value not in (None, "") for value in values):
                continue
            record = {name: values[index] if index < len(values) else "" for name, index in positions.items()}
            result[key].append(record)
            if key == "children" and not (_text(record["子案编号"]) and _text(record["子案名称"])):
                errors.append({"sheet": sheet_name, "row": row_number, "message": "子案编号和子案名称不能为空"})
    codes = [_text(item["子案编号"]) for item in result["children"]]
    duplicates = sorted({code for code in codes if code and codes.count(code) > 1})
    if duplicates:
        errors.append({"sheet": "子案件", "row": 0, "message": f"子案编号重复：{'、'.join(duplicates)}"})
    result["errors"] = errors
    return result


def generic_workbook_payload(workbook: Any) -> Dict[str, Any]:
    preferred = next(
        (name for name in ("系列案件总表", "系列子案主表") if name in workbook.sheetnames),
        workbook.sheetnames[0],
    )
    worksheet = workbook[preferred]
    best_row = 1
    best_score = -1
    if preferred == "系列案件总表" and worksheet.auto_filter.ref:
        _, best_row, _, _ = range_boundaries(worksheet.auto_filter.ref)
    else:
        for row_number in range(1, min(15, worksheet.max_row) + 1):
            values = [_text(cell.value) for cell in worksheet[row_number]]
            nonempty = sum(1 for value in values if value)
            semantic = sum(2 for value in values if _header_builtin(value))
            score = nonempty + semantic
            if nonempty >= 2 and score > best_score:
                best_score, best_row = score, row_number
    headers = [_text(cell.value) for cell in worksheet[best_row]]
    columns: List[Dict[str, Any]] = []
    seen: set[str] = set()
    default_by_key = {item["key"]: item for item in DEFAULT_SERIES_COLUMNS}
    for index, label in enumerate(headers):
        if not label:
            continue
        builtin = _header_builtin(label)
        if not builtin:
            compact = label.replace(" ", "")
            if not any(item.get("key") == "display_name" for item in columns) and any(token in compact for token in ("姓名", "名称", "房号", "铺号")):
                builtin = "display_name"
        key = builtin or _custom_key(label)
        if key in seen:
            key = _custom_key(f"{label}-{index}")
            builtin = ""
        seen.add(key)
        base = dict(default_by_key.get(builtin) or {})
        party_like = any(token in label for token in ("原告", "被告", "申请人", "被申请人", "第三人", "执行人", "业主", "购房人", "承租人", "出租人"))
        source = base.get("source") or ("parties" if party_like else "custom")
        semantic_type = "amount" if _is_amount_header(label) and builtin != "claim_totals" else ""
        field_type = "amount" if semantic_type else (base.get("field_type") or ("lookup" if party_like else "text"))
        columns.append({
            "key": key, "label": label, "field_type": field_type, "source": source,
            "width": base.get("width", max(110, min(240, len(label) * 22))), "excel_index": index,
            "recognized_as": builtin or ("金额列（自动汇总）" if semantic_type else "自定义列"),
            "semantic_type": semantic_type, "currency": "CNY",
        })
    if not columns:
        return {"generic": True, "sheet": preferred, "header_row": best_row, "columns": [], "generic_rows": [], "errors": [{"sheet": preferred, "row": best_row, "message": "没有识别到表头"}]}
    keys = {item["key"] for item in columns}
    has_stable_key = "series_code" in keys
    if "series_code" not in keys:
        columns.insert(0, {**DEFAULT_SERIES_COLUMNS[0], "excel_index": -1, "recognized_as": "自动生成"})
    if "display_name" not in keys:
        columns.insert(1, {**DEFAULT_SERIES_COLUMNS[1], "excel_index": -1, "recognized_as": "自动生成"})
    rows: List[Dict[str, Any]] = []
    missing_stable_key_rows: List[int] = []
    for row_number, values in enumerate(worksheet.iter_rows(min_row=best_row + 1, values_only=True), start=best_row + 1):
        if not any(value not in (None, "") for value in values):
            continue
        item: Dict[str, Any] = {"_row": row_number}
        for column in columns:
            index = int(column.get("excel_index", -1))
            if index >= 0:
                item[column["key"]] = _text(values[index] if index < len(values) else "")
        if not _text(item.get("series_code")):
            if has_stable_key:
                missing_stable_key_rows.append(row_number)
            item["series_code"] = f"{len(rows) + 1:03d}"
        if not _text(item.get("display_name")):
            candidate = next((_text(item.get(column["key"])) for column in columns if int(column.get("excel_index", -1)) >= 0 and _text(item.get(column["key"]))), "")
            item["display_name"] = candidate or f"第{row_number}行子案"
        rows.append(item)
    errors: List[Dict[str, Any]] = []
    codes = [item["series_code"] for item in rows]
    duplicates = sorted({code for code in codes if codes.count(code) > 1})
    if duplicates:
        errors.append({"sheet": preferred, "row": 0, "message": f"识别到重复编号：{'、'.join(duplicates)}"})
    return {
        "generic": True, "sheet": preferred, "header_row": best_row, "columns": columns,
        "generic_rows": rows, "errors": errors, "has_stable_key": has_stable_key,
        "missing_stable_key_rows": missing_stable_key_rows,
    }


def generic_row_to_child(row: Dict[str, Any], columns: List[Dict[str, Any]], index: int) -> Dict[str, Any]:
    child: Dict[str, Any] = {}
    for key in EDITABLE_CASE_FIELDS:
        if key in row:
            child[key] = row.get(key)
    child["series_code"] = _text(row.get("series_code")) or f"{index + 1:03d}"
    child["display_name"] = _text(row.get("display_name")) or f"第{index + 1}个子案"
    if "clients" in row or "opponents" in row:
        parties: List[Dict[str, Any]] = []
        for field, group, role in (("clients", "client", "委托人"), ("opponents", "other", "对方当事人")):
            names = _text(row.get(field)).replace("，", "、").replace(",", "、").split("、")
            parties.extend({"party_group": group, "role": role, "name": name.strip()} for name in names if name.strip())
        child["parties"] = parties
    if "case_no" in row or "court" in row:
        child["case_numbers"] = [{"case_no": _text(row.get("case_no")), "court": _text(row.get("court"))}]
    child["custom_values"] = {
        column["key"]: row.get(column["key"], "")
        for column in columns if column["key"] not in BUILTIN_COLUMN_KEYS
    }
    return child


def generic_import_diff(conn: Any, series_id: int, parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Compare an uploaded main sheet with the current non-deleted child rows."""
    columns = parsed.get("columns") or []
    rows = parsed.get("generic_rows") or []
    comparable_columns = [
        column for column in columns
        if column.get("field_type") != "readonly" and column.get("source") != "derived"
    ]
    current_children = [_row(row) for row in conn.execute(
        """SELECT * FROM case_manager_cases
           WHERE parent_series_id=? AND case_kind='series_child' AND source_status<>'deleted'
           ORDER BY series_order,id""",
        (series_id,),
    ).fetchall()]
    current_by_code: Dict[str, Dict[str, Any]] = {}
    for child in current_children:
        current_by_code[_text(child.get("series_code"))] = child_summary(conn, child)

    def value_for(item: Dict[str, Any], column: Dict[str, Any]) -> str:
        key = _text(column.get("key"))
        if key in item:
            return _text(item.get(key))
        return _text((item.get("custom_values") or {}).get(key))

    def field_changes(before: Dict[str, Any], after: Dict[str, Any]) -> List[Dict[str, str]]:
        changes: List[Dict[str, str]] = []
        for column in comparable_columns:
            old_value = value_for(before, column)
            new_value = value_for(after, column)
            if old_value != new_value:
                changes.append({
                    "key": _text(column.get("key")), "label": _text(column.get("label")),
                    "before": old_value, "after": new_value,
                })
        return changes

    incoming_by_code: Dict[str, Dict[str, Any]] = {}
    changes: List[Dict[str, Any]] = []
    for row in rows:
        code = _text(row.get("series_code"))
        incoming_by_code[code] = row
        current = current_by_code.get(code)
        if current is None:
            changes.append({
                "type": "added", "code": code, "name": _text(row.get("display_name")),
                "fields": [
                    {"key": _text(column.get("key")), "label": _text(column.get("label")),
                     "before": "", "after": value_for(row, column)}
                    for column in comparable_columns if value_for(row, column)
                ],
            })
            continue
        fields = field_changes(current, row)
        if fields:
            changes.append({"type": "updated", "code": code, "name": _text(row.get("display_name")) or _text(current.get("display_name")), "fields": fields})

    deleted = []
    if parsed.get("has_stable_key"):
        for code, current in current_by_code.items():
            if code and code not in incoming_by_code:
                deleted.append({
                    "type": "deleted", "code": code,
                    "name": _text(current.get("display_name")), "fields": [],
                })
        changes.extend(deleted)
    summary = {
        "added": sum(1 for item in changes if item["type"] == "added"),
        "updated": sum(1 for item in changes if item["type"] == "updated"),
        "deleted": sum(1 for item in changes if item["type"] == "deleted"),
        "unchanged": max(0, len(current_by_code) - sum(1 for item in changes if item["type"] in {"updated", "deleted"})),
        "before": len(current_by_code),
        "after": len(rows),
    }
    return {
        "summary": summary,
        "changes": changes[:300],
        "truncated": len(changes) > 300,
        "deletions_enabled": bool(parsed.get("has_stable_key")),
    }


def smart_workbook_payload(workbook: Any) -> Dict[str, Any]:
    if "系列案件总表" in workbook.sheetnames or "系列子案主表" in workbook.sheetnames:
        return generic_workbook_payload(workbook)
    if "子案件" in workbook.sheetnames:
        expected = {"子案编号", "子案名称", "案件类型", "当前阶段", "案情模式", "案情差异", "合同模式", "合同差异", "其他差异", "侧重点", "备忘"}
        actual = {_text(cell.value) for cell in workbook["子案件"][1]}
        if expected.issubset(actual):
            return workbook_payload(workbook)
    return generic_workbook_payload(workbook)


def render_series_workbook(data: Dict[str, Any], children: List[Dict[str, Any]]) -> io.BytesIO:
    workbook = openpyxl.Workbook()
    table_columns = _profile_columns(data.get("profile") or {})
    visible_children = [child for child in children if child.get("source_status") != "deleted"]
    main_sheet = workbook.active
    main_sheet.title = "系列案件总表"
    main_sheet.sheet_properties.tabColor = "A63D35"
    main_sheet.sheet_view.showGridLines = False
    main_sheet.sheet_view.zoomScale = 90

    title_fill = PatternFill("solid", fgColor="A63D35")
    section_fill = PatternFill("solid", fgColor="F3E7E5")
    label_fill = PatternFill("solid", fgColor="F7F3F2")
    header_fill = PatternFill("solid", fgColor="273449")
    white_font = Font(name="微软雅黑", color="FFFFFF", bold=True)
    title_font = Font(name="微软雅黑", color="FFFFFF", bold=True, size=16)
    label_font = Font(name="微软雅黑", color="6B3A35", bold=True, size=10)
    body_font = Font(name="微软雅黑", color="172033", size=10)
    light_side = Side(style="thin", color="D9DEE7")
    medium_side = Side(style="medium", color="B8C0CC")
    cell_border = Border(left=light_side, right=light_side, top=light_side, bottom=light_side)
    section_border = Border(left=medium_side, right=medium_side, top=medium_side, bottom=medium_side)
    max_columns = max(len(table_columns), 8)
    last_summary_col = get_column_letter(max_columns)

    def style_merged_row(row: int, fill: PatternFill, border: Border) -> None:
        for column_index in range(1, max_columns + 1):
            cell = main_sheet.cell(row=row, column=column_index)
            cell.fill = fill
            cell.border = border

    main_sheet.merge_cells(f"A1:{last_summary_col}1")
    main_sheet["A1"] = f"{data['title']}｜系列案件总表"
    main_sheet["A1"].fill = title_fill
    main_sheet["A1"].font = title_font
    main_sheet["A1"].alignment = Alignment(horizontal="left", vertical="center")
    style_merged_row(1, title_fill, Border())
    main_sheet.row_dimensions[1].height = 34

    stats = data.get("stats") or {}
    total_texts = []
    for currency, raw_amount in (stats.get("claim_totals") or {}).items():
        try:
            amount_text = format(Decimal(_text(raw_amount)), ",.2f")
        except InvalidOperation:
            amount_text = _text(raw_amount)
        symbol = {"CNY": "¥", "USD": "$", "HKD": "HK$", "EUR": "€"}.get(currency, "")
        total_texts.append(f"{currency} {symbol}{amount_text}".strip())
    request_total = "；".join(total_texts) or "—"
    summary_pairs = [
        ("系列名称", data.get("title", "")),
        ("案由", data.get("case_type", "") or "—"),
        ("子案总数", stats.get("total", 0)),
        ("在办", stats.get("active", 0)),
        ("已归档", stats.get("archived", 0)),
        ("垃圾站", stats.get("deleted", 0)),
        ("逾期事项", stats.get("overdue", 0)),
        ("未来7日", stats.get("next_7_days", 0)),
    ]
    for index, (label, value) in enumerate(summary_pairs):
        row = 3 + index // 4
        column = 1 + (index % 4) * 2
        label_cell = main_sheet.cell(row=row, column=column, value=label)
        value_cell = main_sheet.cell(row=row, column=column + 1, value=value)
        label_cell.fill = label_fill
        label_cell.font = label_font
        value_cell.font = Font(name="微软雅黑", color="172033", bold=True, size=10)
        for cell in (label_cell, value_cell):
            cell.border = cell_border
            cell.alignment = Alignment(vertical="center", wrap_text=True)
    main_sheet.row_dimensions[3].height = 26
    main_sheet.row_dimensions[4].height = 26

    amount_note = "、".join(stats.get("amount_columns") or [])
    amount_note = f"按主表金额列（{amount_note}）汇总" if amount_note else "按有效请求项汇总"
    main_sheet["A6"] = "请求金额"
    main_sheet["A6"].fill = section_fill
    main_sheet["A6"].font = label_font
    main_sheet["A6"].border = section_border
    main_sheet.merge_cells(f"B6:{last_summary_col}6")
    main_sheet["B6"] = f"{request_total}　·　{amount_note}"
    main_sheet["B6"].font = Font(name="微软雅黑", color="A63D35", bold=True, size=11)
    main_sheet["B6"].alignment = Alignment(vertical="center", wrap_text=True)
    for column_index in range(2, max_columns + 1):
        main_sheet.cell(row=6, column=column_index).border = section_border
    main_sheet.row_dimensions[6].height = 30

    narrative_rows = (
        (8, "共同基本案情", data["profile"].get("common_facts", "")),
        (10, "共同合同条款", data["profile"].get("common_contract_terms", "")),
        (12, "系列备忘", data["profile"].get("series_memo", "")),
    )
    for row, label, value in narrative_rows:
        main_sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=max_columns)
        main_sheet.cell(row=row, column=1, value=label).fill = section_fill
        main_sheet.cell(row=row, column=1).font = label_font
        main_sheet.cell(row=row, column=1).alignment = Alignment(vertical="center")
        style_merged_row(row, section_fill, section_border)
        main_sheet.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=max_columns)
        value_cell = main_sheet.cell(row=row + 1, column=1, value=_text(value) or "暂无记录")
        value_cell.font = body_font
        value_cell.alignment = Alignment(vertical="top", wrap_text=True)
        style_merged_row(row + 1, PatternFill(fill_type=None), section_border)
        main_sheet.row_dimensions[row].height = 22
        main_sheet.row_dimensions[row + 1].height = min(72, max(28, 18 * ((len(_text(value)) // 90) + 1)))

    table_header_row = 15
    for column_index, column in enumerate(table_columns, start=1):
        cell = main_sheet.cell(row=table_header_row, column=column_index, value=column["label"])
        cell.fill = header_fill
        cell.font = white_font
        cell.border = cell_border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    main_sheet.row_dimensions[table_header_row].height = 30

    for child in visible_children:
        parties = child.get("parties") or []
        numbers = child.get("case_numbers") or []
        milestones = child.get("milestones") or []
        complete = [item for item in milestones if item.get("milestone_status") == "completed"]
        planned = [item for item in milestones if item.get("milestone_status") == "planned"]
        values = {
            **child,
            "display_name": child.get("display_name") or child.get("series_display_name") or "",
            "clients": "、".join(_text(item.get("name")) for item in parties if item.get("party_group") == "client" and _text(item.get("name"))),
            "opponents": "、".join(_text(item.get("name")) for item in parties if item.get("party_group") != "client" and _text(item.get("name"))),
            "case_no": "\n".join(_text(item.get("case_no")) for item in numbers if _text(item.get("case_no"))),
            "court": "\n".join(_text(item.get("court")) for item in numbers if _text(item.get("court"))),
            "latest_milestone": _text((complete[-1] if complete else {}).get("title")),
            "next_milestone": _text((planned[0] if planned else {}).get("title")),
            "claim_totals": "；".join(f"{currency} {amount}" for currency, amount in (child.get("claim_totals") or {}).items()),
        }
        values.update(child.get("custom_values") or {})
        output_row: List[Any] = []
        for column in table_columns:
            raw_value = values.get(column["key"], "")
            if column.get("semantic_type") == "amount":
                _, parsed_amount = parse_table_amount(raw_value, _text(column.get("currency")) or "CNY")
                raw_value = float(parsed_amount) if parsed_amount is not None else raw_value
            output_row.append(raw_value)
        main_sheet.append(output_row)

    last_data_row = max(table_header_row, main_sheet.max_row)
    for row in main_sheet.iter_rows(min_row=table_header_row + 1, max_row=last_data_row, max_col=len(table_columns)):
        wrapped_lines = 1
        for index, cell in enumerate(row):
            column = table_columns[index]
            cell.font = body_font
            cell.border = cell_border
            cell.alignment = Alignment(
                horizontal="right" if column.get("semantic_type") == "amount" else "left",
                vertical="top",
                wrap_text=True,
            )
            if column.get("semantic_type") == "amount" and isinstance(cell.value, (int, float, Decimal)):
                cell.number_format = '#,##0.00'
            text_length = len(_text(cell.value))
            wrapped_lines = max(wrapped_lines, min(10, (text_length // max(10, int(column.get("width", 150)) // 8)) + 1))
        main_sheet.row_dimensions[row[0].row].height = min(180, max(24, wrapped_lines * 18))

    for column_index, column in enumerate(table_columns, start=1):
        width = max(11, min(48, int(column.get("width") or 150) / 7.2))
        main_sheet.column_dimensions[get_column_letter(column_index)].width = width
    main_sheet.auto_filter.ref = f"A{table_header_row}:{get_column_letter(len(table_columns))}{last_data_row}"
    settings = data.get("profile", {}).get("table_settings") or DEFAULT_TABLE_SETTINGS
    freeze_columns = min(max(int(settings.get("freeze_columns", 2)), 0), len(table_columns))
    freeze_rows = min(max(int(settings.get("freeze_rows", 0)), 0), len(visible_children))
    main_sheet.freeze_panes = main_sheet.cell(row=table_header_row + 1 + freeze_rows, column=freeze_columns + 1)
    main_sheet.print_title_rows = f"{table_header_row}:{table_header_row}"
    main_sheet.print_area = f"A1:{get_column_letter(max(len(table_columns), 8))}{last_data_row}"
    main_sheet.page_setup.orientation = "landscape"
    main_sheet.page_setup.fitToWidth = 1
    main_sheet.page_setup.fitToHeight = 0
    main_sheet.sheet_properties.pageSetUpPr.fitToPage = True
    main_sheet.sheet_properties.outlinePr.summaryBelow = True

    first = workbook.create_sheet("系列信息")
    first.append(["系列名称", "案件类型", "共同基本案情", "共同合同条款", "系列备忘"])
    first.append([data["title"], data.get("case_type", ""), data["profile"].get("common_facts", ""), data["profile"].get("common_contract_terms", ""), data["profile"].get("series_memo", "")])
    specs = {
        "子案件": ["子案编号", "子案名称", "案件类型", "当前阶段", "案情模式", "案情差异", "合同模式", "合同差异", "其他差异", "侧重点", "备忘"],
        "当事人": ["子案编号", "类别", "诉讼地位", "名称", "统一社会信用代码"],
        "案号": ["子案编号", "性质", "案号", "受理机构", "承办人联系方式", "一审立案时间", "一审判决送达时间", "二审立案时间", "二审判决生效时间"],
        "请求项": ["子案编号", "共同请求编号", "处理方式", "请求编号", "请求内容", "金额", "币种", "计算口径", "依据", "备注"],
        "进度节点": ["子案编号", "节点类型", "标题", "状态", "时间", "备注"],
    }
    sheets = {}
    for name, headers in specs.items():
        sheets[name] = workbook.create_sheet(name)
        sheets[name].append(headers)
    common_code_by_id = {int(claim["id"]): claim.get("claim_code", "") for claim in data.get("common_claims") or []}
    for claim in data.get("common_claims") or []:
        sheets["请求项"].append(["", claim.get("claim_code", ""), "common", claim.get("claim_code", ""), claim.get("claim_text", ""), claim.get("amount_text", ""), claim.get("currency", ""), claim.get("calculation_basis", ""), claim.get("legal_basis", ""), claim.get("notes", "")])
    for child in children:
        code = child.get("series_code", "")
        sheets["子案件"].append([code, child.get("display_name", ""), child.get("case_type", ""), child.get("current_stage", ""), child.get("facts_mode", ""), child.get("facts_difference", ""), child.get("contract_mode", ""), child.get("contract_difference", ""), child.get("other_differences", ""), child.get("case_focus", ""), child.get("memo", "")])
        for party in child["parties"]:
            sheets["当事人"].append([code, "委托人" if party.get("party_group") == "client" else "其他当事人", party.get("role", ""), party.get("name", ""), party.get("credit_code", "")])
        for item in child["case_numbers"]:
            sheets["案号"].append([code, item.get("number_type", ""), item.get("case_no", ""), item.get("court", ""), item.get("handler_contact", ""), item.get("first_filing_at", ""), item.get("first_judgment_served_at", ""), item.get("second_filing_at", ""), item.get("second_judgment_effective_at", "")])
        for claim in child["claims"]:
            sheets["请求项"].append([code, common_code_by_id.get(int(claim.get("parent_claim_id") or 0), ""), claim.get("claim_mode", ""), claim.get("claim_code", ""), claim.get("claim_text", ""), claim.get("amount_text", ""), claim.get("currency", ""), claim.get("calculation_basis", ""), claim.get("legal_basis", ""), claim.get("notes", "")])
        for item in child["milestones"]:
            sheets["进度节点"].append([code, item.get("milestone_type", ""), item.get("title", ""), item.get("milestone_status", ""), item.get("happened_at", ""), item.get("notes", "")])
    for sheet in workbook.worksheets[1:]:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_state = "veryHidden"
    workbook.active = 0
    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return output

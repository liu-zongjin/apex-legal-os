"""Fast layout preview derived from the generated engagement contract."""
from __future__ import annotations

import base64
import re
from collections.abc import Iterable
from html import escape
from itertools import zip_longest
from pathlib import Path

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph
from docx.text.run import Run

MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
VML = "{urn:schemas-microsoft-com:vml}"
OFFICE_RELID = "{urn:schemas-microsoft-com:office:office}relid"
WRAPPERS = {qn(f"w:{name}") for name in ("sdt", "sdtContent", "hyperlink", "customXml", "smartTag", "ins", "fldSimple")}
BLOCKS = {qn("w:p"), qn("w:tbl")}
DRAWABLES = {qn("a:blip"), VML + "imagedata", qn("w:txbxContent")}
FONT_FALLBACKS = {"宋体": ("Songti SC", "SimSun"), "仿宋": ("STFangsong", "FangSong", "Songti SC"),
                  "楷体": ("Kaiti SC", "KaiTi"), "黑体": ("Heiti SC", "SimHei")}
NUMBERED_HEADING = re.compile(r"^(?:第[一二三四五六七八九十百〇\d]+条|[（(][一二三四五六七八九十百〇\d]+[）)]|[一二三四五六七八九十百〇\d]+[、.．])")
FEE_HEADING = re.compile(
    r"^(?:律师(?:代理|服务)?费(?:用)?|代理费|收费|费用)"
    r"(?:收款方案(?:[、与及和](?:账号|账户)(?:及发票)?)?|条款|标准|方案|方式|[及与和](?:支付|付款)方式)?(?:$|[：:])"
)
SECTION_LABELS = {
    "cover": ("委托代理合同",), "case": ("甲方：", "甲方(", "甲方（", "委托人："),
    "client-contact": ("送达地址", "联系地址", "电子邮箱", "联系人", "联系电话"),
    "client-id": ("统一社会信用代码", "公民身份号码", "身份证件号码", "证件号码"),
    "client-representative": ("法定代表人",),
    "client-representative-title": ("法定代表人职务",),
    "client-email": ("电子邮箱", "电子邮件", "邮箱"),
    "client-contact-name": ("联系人", "联络人", "甲方指定"),
    "client-phone": ("联系电话", "联系方式", "电话"),
    "case-number": ("案号", "案件编号"),
    "background": ("甲方因", "合同订立背景"),
    "matter": ("委托代理事项", "委托事项", "代理事项"),
    "matter-scope": ("具体委托代理事项", "具体委托事项", "具体代理事项", "代理范围"),
    "matter-court": ("受理机关", "审判／仲裁机构", "审判/仲裁机构", "审理机构"),
    "matter-subject": ("涉及标的", "争议标的", "案件标的"),
    "authority": ("委托代理权限", "代理权限"),
    "lawyer": ("代理律师", "承办律师", "指派律师", "受委托人"),
    "fee": (), "sign": ("代表律师", "签署日期", "签订日期", "甲方（签字", "签约日期"),
}
SECTION_FIELDS = {
    "case": "client.name", "client-contact": "client.address", "client-id": "client.identity_code",
    "client-representative": "client.legal_representative",
    "client-representative-title": "client.legal_representative_title",
    "client-email": "client.email", "client-contact-name": "client.contact_person", "client-phone": "client.phone",
    "case-number": "case.number", "background": "engagement.background_matter",
    "matter-scope": "engagement.scope",
    "matter-court": "case.court", "matter-subject": "case.subject_amount",
    "authority": "engagement.authority_lines", "lawyer": "engagement.lawyers",
    "fee": "engagement.fee_clause", "sign": "engagement.sign_date",
}
INLINE_LABEL_FIELDS = frozenset({
    "case-number", "client-id", "client-representative", "client-representative-title",
    "client-email", "client-contact-name", "client-phone",
})
LAWYER_APPOINTMENT = re.compile(r"^(?:乙方|本所|兹)(?:委派|指派|安排|指定)")


def contract_preview_anchors(rows: Iterable[str], values: dict[str, str]) -> dict[str, int]:
    """Select the first strongest match across the full document, even when text repeats."""
    def compact(text: str) -> str:
        return re.sub(r"\s+", "", text)

    clues = {name: compact(values.get(key, "").split("\n", 1)[0])[:18]
             for name, key in SECTION_FIELDS.items()}
    lawyer_name = re.split(r"[、，,]", clues["lawyer"], maxsplit=1)[0]
    selected_fee = compact(values.get("fee.anchor", "").split("\n", 1)[0])[:18]
    best: dict[str, tuple[int, int]] = {}
    for index, line in enumerate(rows):
        text = compact(line)
        caption = NUMBERED_HEADING.sub("", text, count=1)
        for name, labels in SECTION_LABELS.items():
            clue = clues.get(name, "")
            rank = 1 if len(clue) >= 2 and clue in text else 0
            if name in INLINE_LABEL_FIELDS and any(label + colon in caption for label in labels for colon in "：:"):
                rank = 2
            if caption.startswith(labels):
                rank = 3
            if name == "lawyer" and LAWYER_APPOINTMENT.match(caption):
                rank = 6 if lawyer_name and lawyer_name in caption else 4
            elif name == "lawyer" and lawyer_name and any(
                caption.startswith((label + "：", label + ":")) for label in labels
            ) and lawyer_name in caption:
                rank = 5
            if name == "fee":
                if len(selected_fee) >= 2 and text.startswith(selected_fee):
                    rank = 4
                elif caption.startswith("律师代理费收款方案"):
                    rank = 3
                elif rank:
                    rank = 2
                elif FEE_HEADING.match(caption):
                    rank = 1
            if rank > best.get(name, (0, 0))[0]:
                best[name] = rank, index
    if (best.get("client-representative-title", (0, 0))[0] < 2
            and best.get("client-representative", (0, 0))[0] >= 2):
        best["client-representative-title"] = best["client-representative"]
    return {name: index for name, (_rank, index) in best.items()}


def _visible_children(element, tags, containers=WRAPPERS):
    for child in element:
        if child.tag in tags:
            yield child
        elif child.tag == MC + "AlternateContent":
            for branch in child:
                visible = list(_visible_children(branch, tags, containers))
                if visible:
                    yield from visible
                    break
        elif containers is None or child.tag in containers:
            yield from _visible_children(child, tags, containers)


def _attributes(properties, name: str) -> dict[str, str]:
    """Merge explicitly set Word attributes from defaults through direct formatting."""
    attrs = {}
    tag = qn(f"w:{name}")
    for node in properties:
        child = node.find(tag)
        if child is not None:
            attrs.update((key.rsplit("}", 1)[-1], value) for key, value in child.attrib.items())
    return attrs


def _property(properties, name: str):
    tag = qn(f"w:{name}")
    return next((child for node in reversed(properties) if (child := node.find(tag)) is not None), None)


def _value(properties, name: str) -> str | None:
    item = _property(properties, name)
    return item.get(qn("w:val")) if item is not None else None


def _enabled(properties, name: str) -> bool:
    item = _property(properties, name)
    return item is not None and item.get(qn("w:val")) not in {"0", "false", "off", "none"}


def _number(value: str | None) -> int | None:
    return int(value) if value and re.fullmatch(r"-?\d{1,9}", value) else None


def _color(value: str | None) -> str | None:
    if value and re.fullmatch(r"#?[0-9a-fA-F]{6}", value):
        return f'#{value.lstrip("#")}'
    return None


def _theme_fonts(document) -> dict[str, str]:
    try:
        theme = document.part.part_related_by(RT.THEME)
    except KeyError:
        return {}
    scheme = parse_xml(theme.blob).find(f".//{qn('a:fontScheme')}")
    if scheme is None:
        return {}
    fonts = {}
    for kind in ("major", "minor"):
        group = scheme.find(qn(f"a:{kind}Font"))
        if group is None:
            continue
        latin = group.find(qn("a:latin"))
        east_asia = group.find(qn("a:ea"))
        chinese = group.find(f"{qn('a:font')}[@script='Hans']")
        if latin is not None:
            fonts[kind + "HAnsi"] = fonts[kind + "Ascii"] = latin.get("typeface", "")
        family = east_asia.get("typeface") if east_asia is not None else None
        if family or chinese is not None:
            fonts[kind + "EastAsia"] = family or chinese.get("typeface", "")
    return fonts


def _font_css(properties, theme_fonts) -> dict[str, str]:
    font_layers = [attrs for node in reversed(properties) if (attrs := node.find(qn("w:rFonts"))) is not None]
    fonts = []
    for slot in ("ascii", "eastAsia", "hAnsi"):
        themed, assigned = qn(f"w:{slot}Theme"), qn(f"w:{slot}")
        family = next((name for attrs in font_layers
                       if (name := theme_fonts.get(attrs.get(themed)) or attrs.get(assigned))), None)
        if family and re.fullmatch(r"[\w .()-]{1,80}", family):
            fonts.extend((family, *FONT_FALLBACKS.get(family, ())))
    result = {}
    if fonts:
        result["font-family"] = ",".join(f"'{font}'" for font in dict.fromkeys(fonts)) + ",serif"
    if size := _number(_value(properties, "sz")):
        result["font-size"] = f"{size / 2:g}pt"
    if foreground := _color(_value(properties, "color")):
        result["color"] = foreground
    if background := _color(_attributes(properties, "shd").get("fill")):
        result["background-color"] = background
    if (tracking := _number(_value(properties, "spacing"))) is not None:
        result["letter-spacing"] = f"{tracking / 20:g}pt"
    return result


def _paragraph_css(properties, font_properties) -> dict[str, str]:
    alignment = {"center": "center", "right": "right", "end": "right", "both": "justify",
                 "distribute": "justify"}.get(_value(properties, "jc"), "left")
    result = {"text-align": alignment}
    spacing = _attributes(properties, "spacing")
    line = _number(spacing.get("line"))
    line_rule = spacing.get("lineRule", "auto")
    line_pt = (_number(_value(font_properties, "sz")) or 22) / 2 * 1.2
    if line is not None and line > 0:
        if line_rule == "exact":
            line_pt = line / 20
            result["line-height"] = f"{line_pt:g}pt"
        elif line_rule == "atLeast":
            line_pt = max(line_pt, line / 20)
            result["line-height"] = f"max({line / 20:g}pt,1.2em)"
        else:
            line_pt *= line / 240
            result["line-height"] = f"{line / 240:g}"
    for key in ("before", "after"):
        lines, twips = _number(spacing.get(f"{key}Lines")), _number(spacing.get(key))
        css_key = "margin-top" if key == "before" else "margin-bottom"
        if lines is not None:
            result[css_key] = f"{lines / 100 * line_pt:g}pt"
        elif twips is not None:
            result[css_key] = f"{twips / 20:g}pt"
    indents = _attributes(properties, "ind")
    for names, css in ((("firstLine", "hanging"), "text-indent"),
                       (("start", "left"), "margin-inline-start"),
                       (("end", "right"), "margin-inline-end")):
        for key in names:
            factor = -1 if key == "hanging" else 1
            chars, twips = _number(indents.get(f"{key}Chars")), _number(indents.get(key))
            if chars is not None:
                result[css] = f"{factor * chars / 100:g}em"
                break
            if twips is not None:
                result[css] = f"{factor * twips / 20:g}pt"
                break
    if background := _color(_attributes(properties, "shd").get("fill")):
        result["background-color"] = background
    borders = _property(properties, "pBdr")
    for side in ("top", "right", "bottom", "left"):
        if border := _border(borders, side):
            result[f"border-{side}"] = border
    return result


def _border(borders, side: str) -> str | None:
    item = borders.find(qn(f"w:{side}")) if borders is not None else None
    if item is None:
        return None
    kind = item.get(qn("w:val"))
    if kind in {"none", "nil"}:
        return "none"
    kind = {"double": "double", "dashed": "dashed", "dotted": "dotted", "dashSmallGap": "dashed"}.get(kind, "solid")
    size = (_number(item.get(qn("w:sz"))) or 4) / 8
    return f"{size:g}pt {kind} {_color(item.get(qn('w:color'))) or '#000000'}"


def _style_attribute(styles: dict[str, str]) -> str:
    if not styles:
        return ""
    return f' style="{escape(";".join(f"{name}:{value}" for name, value in styles.items()), quote=True)}"'


def _drawing_box(item):
    for parent in item.iterancestors():
        if parent.tag in {qn("wp:inline"), qn("wp:anchor")}:
            extent = parent.find(qn("wp:extent"))
            if extent is None:
                return {}, parent
            dimensions = {name: f"{length / 12700:g}pt" for name, key in (("width", "cx"), ("height", "cy"))
                          if (length := _number(extent.get(key))) is not None and length > 0}
            return dimensions, parent
        if parent.tag in {VML + "shape", VML + "rect"}:
            dimensions = {name: size for name, size in re.findall(r"\b(width|height)\s*:\s*(\d+(?:\.\d+)?pt)\b",
                                                                  parent.get("style", ""))}
            return dimensions, parent
        if parent.tag == qn("w:r"):
            break
    return {}, None


def render_reading_preview(docx_path: Path, *, anchors: dict[str, str] | None = None) -> Path:
    """Lay out the generated Word document without a PDF conversion on each edit."""
    document = Document(docx_path)
    theme_fonts = _theme_fonts(document)
    styles = document.styles.element
    defaults = styles.find(qn("w:docDefaults"))
    style_ids = {element.get(qn("w:styleId")): element for element in styles.findall(qn("w:style"))}
    normal = next((key for key, element in style_ids.items()
                   if element.get(qn("w:type")) == "paragraph" and element.get(qn("w:default")) == "1"), "")
    style_cache = {}
    image_sources = {}

    def style_properties(style_id, name, *, include_defaults=True):
        key = style_id, name, include_defaults
        if key not in style_cache:
            inherited = []
            visited = set()
            while style_id in style_ids and style_id not in visited:
                visited.add(style_id)
                element = style_ids[style_id]
                inherited.append(element.find(qn(f"w:{name}")))
                style_id = _value([element], "basedOn")
            if include_defaults and defaults is not None:
                default = defaults.find(f"{qn(f'w:{name}Default')}/{qn(f'w:{name}')}")
                inherited.append(default)
            style_cache[key] = [item for item in reversed(inherited) if item is not None]
        return style_cache[key]

    def paragraph_properties(element):
        direct = element.find(qn("w:pPr"))
        style_id = _value([direct], "pStyle") if direct is not None else None
        style_id = style_id or normal
        properties = style_properties(style_id, "pPr")
        if direct is not None:
            properties = [*properties, direct]
        return properties, style_properties(style_id, "rPr")

    body_paragraphs = list(document.element.body.iter(qn("w:p")))
    body_lines = (
        "".join(Run(run, Paragraph(element, document)).text for run in _visible_children(element, {qn("w:r")}))
        for element in body_paragraphs
    )
    section_at = {}
    for name, index in contract_preview_anchors(body_lines, anchors or {}).items():
        section_at.setdefault(body_paragraphs[index], []).append(name)

    def render_textbox(item, paragraph, footer):
        box, drawing = _drawing_box(item)
        if "height" in box:
            box["min-height"] = box.pop("height")
        shape = next((node for node in item.iterancestors()
                      if node.tag.rsplit("}", 1)[-1] in {"wsp", "shape", "rect"}), None)
        if shape is not None and shape.tag.startswith(VML):
            if shape.get("stroked") not in {"f", "false", "0"}:
                box["border"] = f'0.75pt solid {_color(shape.get("strokecolor")) or "#000000"}'
            if shape.get("filled") not in {"f", "false", "0"}:
                box["background-color"] = _color(shape.get("fillcolor")) or "#ffffff"
        elif shape is not None:
            props = shape.find("{*}spPr")
            if props is not None:
                fill = props.find(f"{qn('a:solidFill')}/{qn('a:srgbClr')}")
                if fill is not None and (background := _color(fill.get("val"))):
                    box["background-color"] = background
                outline = props.find(qn("a:ln"))
                if outline is not None and outline.find(qn("a:noFill")) is None:
                    size = (_number(outline.get("w")) or 9525) / 12700
                    fill = outline.find(f"{qn('a:solidFill')}/{qn('a:srgbClr')}")
                    color = _color(fill.get("val")) if fill is not None else None
                    box["border"] = f"{size:g}pt solid {color or '#000000'}"
        # Word's cover box is anchored to the paragraph and does not move the following lines down.
        floating = False
        if drawing is not None and drawing.tag == qn("wp:anchor") and drawing.find(qn("wp:wrapNone")) is not None:
            horizontal, vertical = (drawing.find(qn(f"wp:position{axis}")) for axis in ("H", "V"))
            if (horizontal is not None and horizontal.get("relativeFrom") == "column" and
                    vertical is not None and vertical.get("relativeFrom") in {"paragraph", "line"}):
                offset_tag = qn("wp:posOffset")
                x, y = (_number(position.findtext(offset_tag)) for position in (horizontal, vertical))
                if x is not None and y is not None:
                    box.update(position="absolute", top=f"{y / 12700:g}pt", left=f"{x / 12700:g}pt")
                    floating = True
        contents = render_container(item, paragraph, footer=footer)
        return f'<div class="word-textbox"{_style_attribute(box)}>{contents}</div>', floating

    def render_image(item, paragraph):
        rel_id = item.get(qn("r:embed")) or item.get(qn("r:id")) or item.get(OFFICE_RELID)
        part = paragraph.part.related_parts.get(rel_id)
        if part is None or part.content_type not in {
            "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "image/svg+xml",
        }:
            return ""
        if part.partname not in image_sources:
            encoded = base64.b64encode(part.blob).decode("ascii")
            image_sources[part.partname] = f"data:{part.content_type};base64,{encoded}"
        size, outer = _drawing_box(item)
        description = outer.find(qn("wp:docPr")) if outer is not None else None
        alt = description.get("descr", "") if description is not None else ""
        return f'<img alt="{escape(alt, quote=True)}"{_style_attribute(size)} src="{image_sources[part.partname]}">'

    def render_paragraph(paragraph, *, footer):
        runs = [Run(element, paragraph) for element in _visible_children(paragraph._p, {qn("w:r")})]
        if footer and re.fullmatch(r"\s*(?:\d+|第\s*\d+\s*页(?:\s*共\s*\d+\s*页)?)\s*",
                                   "".join(run.text for run in runs)) and any(
            re.match(r"\s*PAGE\b", field.text or "")
            for run in runs for field in run._r.iter(qn("w:instrText"))
        ):
            return ""
        properties, style_fonts = paragraph_properties(paragraph._p)
        direct = paragraph._p.find(f"{qn('w:pPr')}/{qn('w:rPr')}")
        paragraph_fonts = [*style_fonts, direct] if direct is not None else style_fonts
        font = _font_css(paragraph_fonts, theme_fonts)
        p_css = {**_paragraph_css(properties, paragraph_fonts), **font}
        pieces = []
        textboxes = []
        floating = False
        for run in runs:
            element = run._r
            inner = escape(run.text or "").replace("\n", "<br>")
            if inner:
                direct = element.find(qn("w:rPr"))
                character = (_value([direct], "rStyle") if direct is not None else None)
                fonts = [*style_fonts, *(style_properties(character, "rPr", include_defaults=False) if character else [])]
                if direct is not None:
                    fonts.append(direct)
                for prop, tag in (("b", "b"), ("i", "i"), ("u", "u"), ("strike", "s")):
                    if _enabled(fonts, prop):
                        inner = f"<{tag}>{inner}</{tag}>"
                decorations = _font_css(fonts, theme_fonts)
                delta = {key: value for key, value in decorations.items() if font.get(key) != value}
                if highlight := _value(fonts, "highlight"):
                    if highlight.lower() in {"yellow", "cyan", "magenta", "red", "blue", "green", "gray"}:
                        delta["background-color"] = highlight.lower()
                if delta:
                    inner = f"<span{_style_attribute(delta)}>{inner}</span>"
                pieces.append(inner)
            for item in _visible_children(element, DRAWABLES, None):
                if item.tag == qn("w:txbxContent"):
                    box, is_floating = render_textbox(item, paragraph, footer)
                    textboxes.append(box)
                    floating |= is_floating
                else:
                    pieces.append(render_image(item, paragraph))
        sections = " ".join(section_at.get(paragraph._p, []))
        focus = f' data-contract-section="{sections}"' if sections else ""
        contents = "".join(pieces) or escape(paragraph.text) or "<br>"
        block = f'<p{focus}{_style_attribute(p_css)}>{contents}</p>{"".join(textboxes)}'
        return f'<div class="word-anchor">{block}</div>' if floating else block

    def render_table(table, *, footer):
        layout = table._tbl.find(qn("w:tblPr"))
        style_id = _value([layout], "tblStyle") if layout is not None else None
        properties = [*style_properties(style_id, "tblPr"), *([layout] if layout is not None else [])]
        width = _attributes(properties, "tblW")
        size, unit = _number(width.get("w")), width.get("type")
        table_css = {}
        if size and unit in {"pct", "dxa"}:
            table_css["width"] = f"{size / 50:g}%" if unit == "pct" else f"{size / 20:g}pt"
        alignment = _value(properties, "jc")
        if alignment in {"center", "right"}:
            table_css["margin-inline-start"] = "auto"
            if alignment == "center":
                table_css["margin-inline-end"] = "auto"
        if _value(properties, "tblLayout") == "fixed":
            table_css["table-layout"] = "fixed"
        borders = _property(properties, "tblBorders")
        padding = _property(properties, "tblCellMar")
        grid = table._tbl.find(qn("w:tblGrid"))
        columns = ([_number(col.get(qn("w:w"))) or 0 for col in grid.findall(qn("w:gridCol"))]
                   if grid is not None else [])
        total = sum(columns)
        colgroup = ('<colgroup>' + "".join(f'<col style="width:{column / total * 100:g}%">' for column in columns)
                    + '</colgroup>' if total else "")

        # Visit real cells once. row.cells expands a merged cell into repeated aliases.
        grouped_rows = []
        previous_merges = {}
        for row in table.rows:
            row_pr = row._tr.find(qn("w:trPr"))
            column = (_number(_value([row_pr], "gridBefore")) or 0) if row_pr is not None else 0
            row_cells, current_merges = [], {}
            for xml in row._tr.tc_lst:
                cell_pr = xml.find(qn("w:tcPr"))
                cell_properties = [cell_pr] if cell_pr is not None else []
                span = _number(_value(cell_properties, "gridSpan")) or 1
                merge = _property(cell_properties, "vMerge")
                extends = merge is not None and merge.get(qn("w:val"), "continue") == "continue"
                if extends and column in previous_merges:
                    cell = previous_merges[column]
                    cell["rowspan"] += 1
                else:
                    cell = {"xml": xml, "column": column, "colspan": span, "rowspan": 1, "properties": cell_properties}
                    row_cells.append(cell)
                if merge is not None:
                    current_merges[column] = cell
                column += span
            previous_merges = current_merges
            grouped_rows.append(row_cells)

        rows = []
        for row_index, row_cells in enumerate(grouped_rows):
            cells = []
            for info in row_cells:
                xml = info["xml"]
                grid_column = info["column"]
                cell_properties = info["properties"]
                cell_borders = _property(cell_properties, "tcBorders")
                cell_padding = _property(cell_properties, "tcMar")
                cell_css = {}
                is_edge = (row_index == 0, grid_column + info["colspan"] == len(columns),
                           row_index + info["rowspan"] == len(grouped_rows), grid_column == 0)
                for side, edge in zip(("top", "right", "bottom", "left"), is_edge):
                    border = _border(cell_borders, side) or _border(
                        borders, side if edge else ("insideH" if side in {"top", "bottom"} else "insideV"),
                    )
                    if border:
                        cell_css[f"border-{side}"] = border
                    for margins in (cell_padding, padding):
                        length = _number(_attributes([margins], side).get("w")) if margins is not None else None
                        if length is not None:
                            cell_css[f"padding-{side}"] = f"{length / 20:g}pt"
                            break
                if background := _color(_attributes(cell_properties, "shd").get("fill")):
                    cell_css["background-color"] = background
                if alignment := _value(cell_properties, "vAlign"):
                    if alignment in {"center", "bottom", "top"}:
                        cell_css["vertical-align"] = "middle" if alignment == "center" else alignment
                height = f' rowspan="{info["rowspan"]}"' if info["rowspan"] > 1 else ""
                width = f' colspan="{info["colspan"]}"' if info["colspan"] > 1 else ""
                cell_contents = render_container(xml, _Cell(xml, table), footer=footer)
                cells.append(f'<td{height}{width}{_style_attribute(cell_css)}>{cell_contents}</td>')
            rows.append(f'<tr>{"".join(cells)}</tr>')
        return f'<table{_style_attribute(table_css)}>{colgroup}<tbody>{"".join(rows)}</tbody></table>'

    def render_container(element, parent, *, footer=False):
        return render_blocks(_visible_children(element, BLOCKS), parent, footer=footer)

    def render_blocks(elements, parent, *, footer=False):
        return "".join(
            render_paragraph(Paragraph(block, parent), footer=footer) if block.tag == qn("w:p")
            else render_table(Table(block, parent), footer=footer)
            for block in elements
        )

    sections = list(document.sections)
    groups = [[[]]]
    for block in _visible_children(document.element.body, BLOCKS):
        if block.tag == qn("w:p"):
            options, _ = paragraph_properties(block)
            runs = list(_visible_children(block, {qn("w:r")}))
            page_break = any(item.get(qn("w:type")) == "page" for run in runs for item in run.findall(qn("w:br")))
            break_properties = block.find(f"{qn('w:pPr')}/{qn('w:sectPr')}")
            if page_break and break_properties is None and all(
                not Run(run, Paragraph(block, document)).text.strip()
                and not any(_visible_children(run, DRAWABLES, None)) for run in runs
            ):
                if groups[-1][-1]:
                    groups[-1].append([])
                continue
            if _enabled(options, "pageBreakBefore") and groups[-1][-1]:
                groups[-1].append([])
        groups[-1][-1].append(block)
        if block.tag == qn("w:p") and block.find(f"{qn('w:pPr')}/{qn('w:sectPr')}") is not None:
            groups.append([[]])

    def render_story(section_index, kind, *, first):
        section = sections[section_index]
        prefix = "first_page_" if first and section.different_first_page_header_footer else ""
        for current in range(section_index, -1, -1):
            story = getattr(sections[current], prefix + kind)
            if not story.is_linked_to_previous:
                return render_container(story._element, story, footer=kind == "footer")
        return ""

    def length(section, field, fallback):
        value = getattr(section, field) if section is not None else None
        return fallback if value is None else value.pt

    def render_page(section, index, page, *, first):
        width = length(section, "page_width", 595.3)
        height = length(section, "page_height", 841.9)
        sides = [max(0, length(section, f"{side}_margin", 72)) for side in ("top", "right", "bottom", "left")]
        sides[3] += max(0, length(section, "gutter", 0))
        layout = {"width": f"{width:g}pt", "min-height": f"{height:g}pt",
                  "padding": " ".join(f"{value:g}pt" for value in sides),
                  "--left-margin": f"{sides[3]:g}pt", "--right-margin": f"{sides[1]:g}pt",
                  "--header-distance": f'{length(section, "header_distance", 36):g}pt',
                  "--footer-distance": f'{length(section, "footer_distance", 36):g}pt'}
        header = render_story(index, "header", first=first) if section is not None else ""
        footer = render_story(index, "footer", first=first) if section is not None else ""
        content = render_blocks(page, document)
        header = f'<header class="word-header">{header}</header>' if header else ""
        footer = f'<footer class="word-footer">{footer}</footer>' if footer else ""
        return (f'<article class="word-page" data-width="{width * 4 / 3:g}"{_style_attribute(layout)}>'
                f'{header}{content}{footer}</article>')

    body = "".join(
        render_page(section, index, page, first=(page_index == 0))
        for index, (section, pages) in enumerate(zip_longest(sections, groups))
        for page_index, page in enumerate(pages or [[]])
        if page or (index == 0 and page_index == 0)
    )
    preview = docx_path.with_suffix(".html")
    preview.write_text(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<style>body{margin:0;padding:12px 0 24px;background:#e8ebf0;color:#171717;'
        'font:11pt/1.2 "Times New Roman","Songti SC",serif}'
        '.word-page{display:flow-root;position:relative;box-sizing:border-box;background:#fff;'
        'margin:0 auto 16px;box-shadow:0 3px 18px rgba(15,23,42,.14)}'
        '.word-anchor{position:relative}'
        '.word-header,.word-footer{position:absolute;inset-inline:var(--left-margin) var(--right-margin)}'
        '.word-header{top:var(--header-distance)}.word-footer{bottom:var(--footer-distance)}'
        '.word-textbox{box-sizing:border-box;z-index:1;max-width:100%;padding:3.6pt 7.2pt}'
        'p{margin:0;white-space:pre-wrap;overflow-wrap:break-word}'
        'img{max-width:100%;object-fit:contain;vertical-align:middle}'
        'table{width:100%;max-width:100%;border-collapse:collapse}td{vertical-align:top;padding:0 5.4pt}'
        '.contract-focus{background:#fff2b4;outline:2px solid #bb811f;outline-offset:2px}</style>'
        f'<main>{body}</main>'
        """<script>
        const pages=document.querySelectorAll('.word-page');
        let measuredWidth=0;
        function sizePages(){
            const available=document.documentElement.clientWidth-24;
            if(available<=0||available===measuredWidth)return;
            measuredWidth=available;
            for(const page of pages)page.style.zoom=Math.max(.25,Math.min(1,available/Number(page.dataset.width)));
        }
        addEventListener('resize',sizePages);
        if('ResizeObserver' in window)new ResizeObserver(sizePages).observe(document.documentElement);
        sizePages();
        addEventListener('DOMContentLoaded',()=>parent.postMessage({type:'contract-preview-ready'},'*'));
        addEventListener('message',event=>{
            if(event.source!==parent||event.origin!==location.origin||event.data?.type!=='contract-focus'
                ||typeof event.data.section!=='string'||!/^[a-z-]+$/.test(event.data.section))return;
            const target=document.querySelector(`[data-contract-section~="${event.data.section}"]`);
            if(!target)return;
            document.querySelector('.contract-focus')?.classList.remove('contract-focus');
            target.classList.add('contract-focus');
            target.scrollIntoView({block:'center'});
        });</script></html>""",
        encoding="utf-8",
    )
    return preview

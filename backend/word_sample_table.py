"""Reusable Word table measurements. Cell content always comes from the new answer."""
from __future__ import annotations

import json
import re
from collections import Counter

from .word_sample import ALIGN, W, _apply, _border, _num, _val

_SIDES = ("top", "left", "start", "bottom", "right", "end")
_EDGES = _SIDES + ("insideH", "insideV")
_MAX_CELL_PARAGRAPHS = 32
_ANCHORS = ("margin", "page", "text")
_COORDS = ("tblpX", "tblpY", "leftFromText", "rightFromText", "topFromText", "bottomFromText")


def _position(src):
    """Floating-table coordinates, never a raw XML fragment."""
    if not isinstance(src,dict):
        return {}
    result = {}
    for key in _COORDS:
        n = src.get(key)
        low = -31680 if key in ("tblpX","tblpY") else 0
        if type(n) is int and low<=n<=31680:
            result[key] = n
    for key,allowed in (("horzAnchor",_ANCHORS),("vertAnchor",_ANCHORS),
                        ("tblpXSpec",("center","inside","left","outside","right")),
                        ("tblpYSpec",("bottom","center","inside","outside","top","inline"))):
        if src.get(key) in allowed:
            result[key] = src[key]
    return result


def _box(props, cell=False):
    """Read table defaults and explicit cell overrides separately."""
    if props is None:
        return {}
    margins, borders = {}, {}
    for side in _SIDES:
        edge = props.find(W+("tcMar" if cell else "tblCellMar")+"/"+W+side)
        if edge is not None and edge.get(W+"type","dxa") == "dxa":
            margins[side] = _num(edge.get(W+"w"))
    for side in _EDGES:
        edge = props.find(W+("tcBorders" if cell else "tblBorders")+"/"+W+side)
        if edge is not None:
            borders[side] = dict(val=edge.get(W+"val"),color=edge.get(W+"color"),
                                 sz=_num(edge.get(W+"sz")),space=_num(edge.get(W+"space")))
    return dict(margins=margins, borders=borders)


def _clean_box(src):
    clean = {}
    if isinstance(src.get("margins"),dict):
        margins = {side:n for side in _SIDES if type(n:=src["margins"].get(side)) is int and 0 <= n <= 31680}
        if margins:
            clean["margins"] = margins
    if isinstance(src.get("borders"),dict):
        edges = {side:b for side in _EDGES if (b:=_border(src["borders"].get(side)))}
        if edges:
            clean["borders"] = edges
    return clean


def _layers(by_id, sid, kind):
    layers = []
    while sid and sid in by_id and len(layers)<24:
        node = by_id[sid]
        if node in layers or node.get(W+"type") != kind:
            break
        layers.append(node)
        sid = _val(node,"basedOn")
    return reversed(layers)


def _boxes(nodes, cell=False):
    result = {}
    for node in nodes:
        for key, props in _box(node,cell).items():
            result.setdefault(key,{}).update(props)
    return result


def _cell_format(p, measure, by_id, fonts, defaults):
    from .word_sample_variants import measure_inline
    fragments = []
    fmt = measure(p,fragments) if by_id else measure(p)
    if defaults:
        fmt, fragments = _inherit_cell_style(p,fmt,fragments,by_id,fonts,defaults)
    if 1<=len(fragments)<=24:
        inline = measure_inline(fragments,p)
        # Markdown trims outer padding, including tabs that share a run
        # with a label. Store only the whitespace and its character style.
        for key,run,pattern in (("leading",fragments[0],r"^[ \t]{1,80}(?=\S)"),
                                ("trailing",fragments[-1],r"(?<=\S)[ \t]{1,80}$")):
            pad = re.search(pattern,run[0])
            if pad:
                inline[key] = [[pad[0],run[1]]]
        if inline:
            fmt = dict(fmt,_inline=inline)
    return fmt


def _inherit_cell_style(p,fmt,fragments,by_id,fonts,defaults):
    # Direct paragraph/run formatting and explicit paragraph/character styles
    # take precedence over table settings. Doc defaults, by contrast, do not.
    explicit = {}
    ppr = p.find(W+"pPr")
    for layer in _layers(by_id,_val(ppr,"pStyle"),"paragraph"):
        _apply(explicit,layer.find(W+"pPr"),fonts,paragraph=True)
        _apply(explicit,layer.find(W+"rPr"),fonts,paragraph=False)
    _apply(explicit,ppr,fonts,paragraph=True)
    # The active paragraph style (including Normal when pStyle is omitted)
    # already resolved alignment. A table's default justification is a fallback.
    if "jc" in fmt:
        explicit["jc"] = fmt["jc"]

    def resolve(style, props):
        return {**style, **{k:v for k,v in defaults.items() if k not in props}}

    if not fragments:
        if ppr is not None:
            _apply(explicit,ppr.find(W+"rPr"),fonts,paragraph=False)
        return resolve(fmt,explicit), []
    merged = []
    main = None
    for run in p.iter(W+"r"):
        if not any(el.tag==W+"tab" or el.tag==W+"t" and el.text for el in run):
            continue
        direct = explicit.copy()
        rpr = run.find(W+"rPr")
        for layer in _layers(by_id,_val(rpr,"rStyle"),"character"):
            _apply(direct,layer.find(W+"rPr"),fonts,paragraph=False)
        _apply(direct,rpr,fonts,paragraph=False)
        text,style,lang = fragments[len(merged)]
        resolved = resolve(style,direct)
        if main is None and {k:v for k,v in style.items() if k!="inheritEastAsia"}==fmt:
            main = resolved
        merged.append((text,resolved,lang))
    return main or resolve(fmt,explicit), merged


def _column(cell, measure, by_id, fonts, layers):
    defaults = {}
    for layer in layers:
        _apply(defaults,layer.find(W+"pPr"),fonts,paragraph=True)
        _apply(defaults,layer.find(W+"rPr"),fonts,paragraph=False)
    paragraphs = cell.findall(W+"p")
    if not paragraphs:
        return
    style = _cell_format(paragraphs[0],measure,by_id,fonts,defaults)
    props = cell.find(W+"tcPr")
    nodes = [layer.find(W+"tcPr") for layer in layers]+[props]
    column = dict(_boxes(nodes,True), style=style)
    if 1<len(paragraphs)<=_MAX_CELL_PARAGRAPHS:
        column["following"] = [_cell_format(p,measure,by_id,fonts,defaults) for p in paragraphs[1:]]
    if _val(props,"tcW","type")=="pct":
        column["pct"] = _num(_val(props,"tcW","w"))
        if (span := _num(_val(props,"gridSpan"),1))>1:
            column["pctSpan"] = span
    for node in nodes:
        if node is None:
            continue
        if node.find(W+"shd") is not None:
            column["fill"] = _val(node,"shd","fill")
        if node.find(W+"vAlign") is not None:
            column["vertical"] = _val(node,"vAlign")
        if node.find(W+"noWrap") is not None:
            column["noWrap"] = _val(node,"noWrap") not in ("0","false","off")
    return column


def _clean_column(src, validate_style):
    from .word_sample_variants import _inline
    def cell_style(raw):
        fmt = validate_style(raw)
        if inline := _inline(raw.get("_inline")):
            if len(inline.get("spans",[]))<=24 and len(inline.get("palette",[]))<=24:
                fmt["_inline"] = inline
        return fmt
    column = dict(_clean_box(src),style=cell_style(src["style"]),noWrap=src.get("noWrap") is True)
    if type(src.get("pct")) is int and 0<src["pct"]<=6000:
        column["pct"] = src["pct"]
        if type(src.get("pctSpan")) is int and 1<src["pctSpan"]<=32:
            column["pctSpan"] = src["pctSpan"]
    following = src.get("following")
    if (isinstance(following,list) and 0<len(following)<_MAX_CELL_PARAGRAPHS
            and all(isinstance(p,dict) for p in following)):
        cleaned = [cell_style(p) for p in following]
        # An empty dict is a valid default paragraph. Unknown input alone
        # must not introduce extra paragraph boundaries into a new draft.
        if all(not raw or style for raw,style in zip(following,cleaned)):
            column["following"] = cleaned
    if src.get("vertical") in ("top","bottom","center"):
        column["vertical"] = src["vertical"]
    if isinstance(src.get("fill"),str) and re.fullmatch(r"[a-fA-F0-9]{6}|auto",src["fill"]):
        column["fill"] = src["fill"]
    return column


def _spans(cells):
    return [_num(_val(c.find(W+"tcPr"),"gridSpan"),1) for c in cells]


def _trailing_grid(rows, counts, width):
    """Some last cells end one grid line early. A uniformly merged grid can stay flat."""
    if len(rows)>128 or counts != [1]*(len(counts)-1)+[2]:
        return
    gaps = []
    for i,row in enumerate(rows):
        spans = _spans(row.findall(W+"tc"))
        if spans==counts:
            continue
        props = row.find(W+"trPr")
        if spans != [1]*len(counts) or _val(props,"gridAfter")!="1":
            return
        gaps.append([i,_val(props,"wAfter","type"),_num(_val(props,"wAfter","w"))])
    if gaps:
        return {"width":width,"gaps":gaps}


def _validated_grid(raw, widths, count):
    if not isinstance(raw,dict) or len(widths)>31:
        return
    width, gaps = raw.get("width"),raw.get("gaps")
    if not (type(width) is int and 0<width<widths[-1] and isinstance(gaps,list) and 0<len(gaps)<=count-2):
        return
    seen = set()
    for entry in gaps:
        if not isinstance(entry,list) or len(entry)!=3:
            return
        i,unit,n = entry
        if not (type(i) is int and 2<=i<count and i not in seen and unit in ("pct","dxa")
                and type(n) is int and 0<=n<=(5000 if unit=="pct" else 31680)):
            return
        seen.add(i)
    return {"width":width,"gaps":gaps}


def _merge_groups(rows, columns):
    """Map physical cells to grid rectangles, including mixed horizontal/vertical spans."""
    active, groups = {}, []
    for i,row in enumerate(rows):
        cells = row.findall(W+"tc")
        spans = _spans(cells)
        if min(spans,default=0)<1 or sum(spans)!=columns:
            return []
        j = 0
        for cell,span in zip(cells,spans):
            node = cell.find(f"{W}tcPr/{W}vMerge")
            key = j,span
            group = active.get(key)
            if (node is not None and node.get(W+"val","continue")=="continue"
                    and group and group[1]==i-1):
                group[1] = i
            else:
                group = [i,i,j,span]
                if span>1 or node is not None and node.get(W+"val")=="restart":
                    groups.append(group)
                if node is not None and node.get(W+"val")=="restart":
                    active[key] = group
            j += span
    return [g for g in groups if g[0]!=g[1] or g[3]>1]


def _validated_merges(groups, rows, columns):
    if not isinstance(groups,list) or not 1<=len(groups)<=256:
        return
    used = set()
    for group in groups:
        if not isinstance(group,list) or len(group)!=4 or not all(type(n) is int for n in group):
            return
        a,b,j,span = group
        if not (0<=a<=b<rows and 0<=j<j+span<=columns and (b>a or span>1)):
            return
        for y in range(a,b+1):
            for x in range(j,j+span):
                if (y,x) in used:
                    return
                used.add((y,x))
    return groups


# The first ordinary body row and a structurally distinct total supply formats.
# Shape, not a column name or sample value, determines eligibility.
def measure_table(table, measure, by_id=None, fonts=None):
    widths = [_num(n.get(W+"w")) for n in table.findall(f"{W}tblGrid/{W}gridCol")]
    rows = table.findall(W+"tr")
    if not 1 <= len(widths) <= 32 or len(rows)<2 or not all(widths):
        return
    head = rows[0].findall(W+"tc")
    body = rows[1].findall(W+"tc")
    trailing = compact = None
    counts = _spans(head)
    if not head or not body:
        return
    if len(head)<len(widths) and counts==_spans(body) and min(counts)>0 and sum(counts)==len(widths):
        trailing = _trailing_grid(rows,counts,widths[-1])
        if not trailing and all(_spans(row.findall(W+"tc"))==counts for row in rows):
            compact = counts
    if trailing:
        # Word sometimes adds a narrow final grid column for only some rows.
        widths = [sum(widths[sum(counts[:j]):sum(counts[:j+1])]) for j in range(len(counts))]
    else:
        for cells in (head,body):
            spans = _spans(cells)
            if min(spans)<1 or sum(spans)!=len(widths):
                return
            cells[:] = [cell for cell,n in zip(cells,spans) for _ in range(n)]
    props = table.find(W+"tblPr")
    by_id,fonts = by_id or {}, fonts or {}
    layers = list(_layers(by_id,_val(props,"tblStyle"),"table"))
    boxes = _boxes([layer.find(W+"tblPr") for layer in layers]+[props])
    result = dict(boxes, widths=widths, indent=_num(_val(props,"tblInd","w")),
                  layout=_val(props,"tblLayout","type") or "autofit", align=_val(props,"jc"),
                  unstyled=bool(layers) or not _val(props,"tblStyle"),
                  height=_num(_val(rows[1].find(W+"trPr"),"trHeight"),0))
    if compact:
        result["compactGrid"] = compact
    anchor = props.find(W+"tblpPr") if props is not None else None
    if anchor is not None:
        result["position"] = {k.removeprefix(W):_num(v) if k.removeprefix(W) in _COORDS else v
                              for k,v in anchor.attrib.items() if k.startswith(W)}
        result["overlap"] = _val(props,"tblOverlap")
    if len(rows)<=128:
        groups = _merge_groups(rows,len(widths)) if not trailing else []
        if 0<len(groups)<=256:
            result["mergeGroups"] = groups
        if trailing:
            result["trailingGrid"] = trailing
        result["rowRules"] = []
        for row in rows:
            pr = row.find(W+"trPr")
            def enabled(tag):
                return pr is not None and pr.find(W+tag) is not None and _val(pr,tag) not in ("0","false","off")
            if _val(pr,"trHeight","hRule")=="exact":
                result.setdefault("exactRows",[]).append(len(result["rowRules"]))
            result["rowRules"].append([_num(_val(pr,"trHeight"),0),enabled("cantSplit"),enabled("tblHeader")])
    if _val(props,"tblW","type") == "pct":
        result["pct"] = _num(_val(props,"tblW","w"))
    elif _val(props,"tblW","type") == "dxa":
        result["width"] = _num(_val(props,"tblW","w"))
    result["mergeFirst"] = _val(body[0].find(W+"tcPr"),"vMerge")=="restart"
    result["separateUnit"] = len(body[0].findall(W+"p"))>1
    result["noWrap"] = all(cell.find(f"{W}tcPr/{W}noWrap") is not None and
                           _val(cell.find(W+"tcPr"),"noWrap") not in ("0","false","off")
                           for cell in body)
    look = props.find(W+"tblLook") if props is not None else None
    mask = _val(props,"tblLook","val") or ""
    bits = int(mask,16) if re.fullmatch("[0-9a-fA-F]{1,4}", mask) else 0
    def selected(flag,bit):
        raw = look.get(W+flag) if look is not None else None
        return bool(bits & bit) if raw is None else raw in ("1","true","on")

    def column(cell,i,j):
        options = []
        if j==0 and selected("firstColumn",128):
            options.append("firstCol")
        if j+_num(_val(cell.find(W+"tcPr"),"gridSpan"),1)>=len(widths) and selected("lastColumn",256):
            options.append("lastCol")
        if i==0 and selected("firstRow",32):
            options.append("firstRow")
        if i==len(rows)-1 and selected("lastRow",64):
            options.append("lastRow")
        overrides = [n for opt in options for layer in layers
                     if (n:=layer.find(f'{W}tblStylePr[@{W}type="{opt}"]')) is not None]
        return _column(cell,measure,by_id,fonts,layers+overrides)

    sections = [("head",head,0),("cells",body,1)]
    last = rows[-1].findall(W+"tc")
    if (len(last)==2 and len(widths)>2 and
            _num(_val(last[0].find(W+"tcPr"), "gridSpan")) == len(widths)-1):
        sections.append(("total",last,len(rows)-1))
    for name,cells,i in sections:
        columns = [column(cell,i,len(widths)-1 if name=="total" and j else j)
                   for j,cell in enumerate(cells)]
        if not all(columns):
            return
        result[name+"Columns"] = columns
        formats = [c["style"] for c in columns]
        result[name+"Align"] = [f.get("jc","left") for f in formats]
        result[name] = json.loads(Counter(json.dumps(f,sort_keys=True) for f in formats).most_common(1)[0][0])
        result[name+"Fill"] = columns[0].get("fill")
    # Keep exceptions only when the new table has the same number of rows.
    # A newly inserted row should never shift a whole column's format.
    if "rowRules" in result and len(rows)*len(widths)<=512:
        changes = []
        for i,row in enumerate(rows[2:],2):
            current = row.findall(W+"tc")
            spans = [1]*len(current) if trailing else _spans(current)
            if min(spans,default=0)<1 or sum(spans)!=len(widths):
                continue
            j = 0
            for cell,span in zip(current,spans):
                item = column(cell,i,j)
                if item and item != result["cellsColumns"][j]:
                    changes.append([i,j,item])
                j += span
        if 0<len(changes)<=128:
            result["exceptions"] = changes
    return result


def validated_table(src, validate_style):
    widths = src.get("widths")
    if not (isinstance(widths, list) and 1 <= len(widths) <= 32
            and all(type(n) is int and 0 < n < 32000 for n in widths) and sum(widths)<32000):
        return
    table = dict(_clean_box(src),widths=list(widths))
    if position := _position(src.get("position")):
        table["position"] = position
        if src.get("overlap") in ("overlap","never"):
            table["overlap"] = src["overlap"]
    compact = src.get("compactGrid")
    if (isinstance(compact,list) and 0<len(compact)<len(widths)
            and all(type(n) is int and n>0 for n in compact) and sum(compact)==len(widths)):
        table["compactGrid"] = compact
    rules = src.get("rowRules")
    if (isinstance(rules,list) and 2<=len(rules)<=128 and all(
            isinstance(row,list) and len(row)==3 and type(row[0]) is int and 0<=row[0]<=31680
            and type(row[1]) is bool and type(row[2]) is bool for row in rules)):
        table["rowRules"] = rules
        groups = src.get("verticalGroups")
        if isinstance(groups,list) and 0<len(groups)<=128:
            last = {}
            for group in groups:
                if not isinstance(group,list) or len(group)!=3 or not all(type(n) is int for n in group):
                    break
                a,b,j = group
                if not (0<=j<len(widths) and last.get(j,-1)<a<b<len(rules)):
                    break
                last[j] = b
            else:
                table["verticalGroups"] = groups
        if grid := _validated_grid(src.get("trailingGrid"),widths,len(rules)):
            table["trailingGrid"] = grid
            table.pop("compactGrid",None)
        elif merges := _validated_merges(src.get("mergeGroups"),len(rules),len(widths)):
            table["mergeGroups"] = merges
        exact = src.get("exactRows")
        if isinstance(exact,list) and len(exact)<=len(rules) and all(type(i) is int and 0<=i<len(rules) for i in exact):
            table["exactRows"] = exact
        changes = src.get("exceptions")
        if isinstance(changes,list) and len(changes)<=128:
            for change in changes:
                if not isinstance(change,list) or len(change)!=3:
                    continue
                i,j,item = change
                if (type(i) is int and 2<=i<len(rules) and type(j) is int and 0<=j<len(widths)
                        and isinstance(item,dict) and isinstance(item.get("style"),dict)):
                    table.setdefault("exceptions",[]).append([i,j,_clean_column(item,validate_style)])
    if src.get("layout") in ("fixed","autofit"):
        table["layout"] = src["layout"]
    if src.get("align") in ("left","center","right","start","end"):
        table["align"] = src["align"]
    if src.get("unstyled") is True:
        table["unstyled"] = True
    for key in ("mergeFirst", "separateUnit", "noWrap"):
        table[key] = src.get(key) is True
    for key,low,high in (("indent",-2400,2400), ("height",0,3000), ("pct",1000,6000), ("width",1,31680)):
        value = src.get(key)
        if type(value) is int and low<=value<=high:
            table[key] = value
    for name in ("head","cells","total"):
        if name=="total" and len(widths)<3:
            break
        if not isinstance(src.get(name),dict):
            if name=="total":
                break
            return
        table[name] = validate_style(src[name])
        columns = src.get(name+"Columns")
        if (isinstance(columns,list) and len(columns)==(2 if name=="total" else len(widths)) and
                all(isinstance(c,dict) and isinstance(c.get("style"),dict) for c in columns)):
            table[name+"Columns"] = [_clean_column(c,validate_style) for c in columns]
        align = src.get(name+"Align")
        if isinstance(align,list) and len(align)==(2 if name=="total" else len(widths)) and all(a in ALIGN for a in align):
            table[name+"Align"] = align
        fill = src.get(name+"Fill")
        if isinstance(fill,str) and re.fullmatch(r"[a-fA-F0-9]{6}",fill):
            table[name+"Fill"] = fill
    return table


def _matching_grid(shape, width):
    if not shape or len(shape["widths"])==width:
        return shape
    spans = shape.get("compactGrid")
    if not spans or len(spans)!=width:
        return
    # A writer may supply the visible columns only. Keep physical columns
    # for full-matrix input, but collapse uniformly hidden boundaries here.
    grid = dict(shape)
    starts = [sum(spans[:j]) for j in range(width)]
    indexes = {j:n for n,j in enumerate(starts)}
    grid["widths"] = [sum(shape["widths"][j:j+n]) for j,n in zip(starts,spans)]
    for area in ("head","cells"):
        for suffix in ("Columns","Align"):
            key = area+suffix
            if key in shape:
                grid[key] = [shape[key][j] for j in starts]
    grid["exceptions"] = [[i,indexes[j],item] for i,j,item in shape.get("exceptions",[]) if j in indexes]
    grid["mergeGroups"] = [[a,b,indexes[j],1] for a,b,j,_ in shape.get("mergeGroups",[]) if a<b and j in indexes]
    for key in ("compactGrid","total","totalColumns","totalAlign","totalFill"):
        grid.pop(key,None)
    return grid


def select_table(sample, index, rows):
    """Keep ordinal matches. A moved table must still have the same column count."""
    variants = sample.get("tableVariants",{})
    first = sample.get("table")
    current = variants.get(str(index),first)
    width = len(rows[0].cells) if hasattr(rows[0],"_tr") else len(rows[0])
    if match := _matching_grid(current,width):
        return match
    candidates = []
    for i in range(32):
        shape = first if i==0 else variants.get(str(i))
        if shape := _matching_grid(shape,width):
            rank = (len(shape.get("rowRules",[]))!=len(rows), abs(i-index), i)
            candidates.append((rank,shape))
    return min(candidates)[1] if candidates else None


def _is_total(label):
    return bool(re.search(r"(?:合计|总计|小计|总额|共计)",label))


def collect_totals(shape, rows, lines, index):
    """Only move unambiguous, adjacent label/amount pairs. Keep punctuation and units."""
    if "total" not in shape or len(shape["widths"])<3:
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


def _write_box(props, profile, cell=False):
    from docx.oxml import OxmlElement
    for name, key, before in (
        ("tcBorders" if cell else "tblBorders", "borders",
         ("w:shd","w:noWrap","w:tcMar","w:vAlign") if cell else ("w:shd","w:tblLayout","w:tblCellMar","w:tblLook")),
        ("tcMar" if cell else "tblCellMar", "margins", ("w:vAlign",) if cell else ("w:tblLook",)),
    ):
        if not profile.get(key):
            continue
        old = props.find(W+name)
        if old is not None:
            props.remove(old)
        box = OxmlElement("w:"+name)
        for side, value in profile[key].items():
            edge = OxmlElement("w:"+side)
            attrs = {"type":"dxa","w":value} if key=="margins" else value
            for k,v in attrs.items():
                edge.set(W+k,str(v))
            box.append(edge)
        props.insert_element_before(box,*before)


def _restore_grid(table, widths, trailing):
    from docx.oxml import OxmlElement
    from docx.shared import Twips
    gaps = {i:(unit,n) for i,unit,n in trailing["gaps"]}
    table.columns[-1].width = Twips(widths[-1]-trailing["width"])
    col = OxmlElement("w:gridCol")
    col.set(W+"w",str(trailing["width"]))
    table._tbl.tblGrid.append(col)
    for i,row in enumerate(table.rows):
        if i not in gaps:
            row._tr.tc_lst[-1].grid_span = 2
            continue
        unit,n = gaps[i]
        preferred = row._tr.tc_lst[-1].tcPr.tcW
        if preferred is not None and preferred.get(W+"type")=="dxa":
            preferred.set(W+"w",str(widths[-1]-trailing["width"]))
        pr = row._tr.get_or_add_trPr()
        after = OxmlElement("w:gridAfter")
        after.set(W+"val","1")
        pr.insert(0,after)
        size = OxmlElement("w:wAfter")
        size.set(W+"type",unit)
        size.set(W+"w",str(n))
        pr.insert(1,size)


def _split_paragraphs(cell, following):
    """Split matching hard breaks without flattening the new Markdown runs."""
    paragraphs = cell.paragraphs
    if not following or len(paragraphs)!=1:
        return paragraphs
    first = paragraphs[0]
    if (any(child.tag not in (W+"pPr",W+"r") for child in first._p)
            or any(node.tag not in (W+"rPr",W+"t",W+"br",W+"tab") for run in first.runs for node in run._r)
            or first.text.count("\n")!=len(following)):
        return paragraphs
    for run in first.runs:
        for i,text in enumerate(run.text.split("\n")):
            if i:
                paragraphs.append(cell.add_paragraph())
            if text:
                part = paragraphs[-1].add_run(text)
                if run.bold:
                    part.bold = True
                if run.underline:
                    part.underline = run.underline
                    part.font.color.rgb = run.font.color.rgb
        first._p.remove(run._r)
    return paragraphs


def _restore_groups(table, rows, groups, totals, repeated):
    """Only coalesce a rectangle if every continuation is blank or an exact copy."""
    cells = [row._tr.tc_lst for row in table.rows]
    for a,b,j,span in groups:
        if any(i in totals for i in range(a,b+1)):
            continue
        # Compare raw Markdown, so a different link or emphasis also wins.
        label = rows[a][j].strip()
        values = (rows[i][x].strip() for i in range(a,b+1) for x in range(j,j+span)
                  if (i,x)!=(a,j))
        if any(value and (not repeated or value!=label) for value in values):
            continue
        for i in range(a,b+1):
            origin = cells[i][j]
            if span>1:
                origin.grid_span = span
                for cell in cells[i][j+1:j+span]:
                    cell.getparent().remove(cell)
            if a<b:
                origin.vMerge = "restart" if i==a else "continue"
                if i!=a:
                    origin.clear_content()
                    origin.add_p()


def restore_table(table, shape, rows, layout):
    from docx.oxml import OxmlElement
    from docx.shared import Twips
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
    from docx.table import _Cell
    from .word_sample import apply_paragraph
    from .word_sample_variants import restore_inline

    # Cells and individual runs without a measured size inherit Word Normal,
    # not the dominant body paragraph. Explicit table/character styles win.
    normal_size = layout.get("sample",{}).get("page",{}).get("normalSize")
    if normal_size and shape.get("cellsColumns"):
        layout = dict(layout,body_size=normal_size/2)
    props = table._tbl.tblPr
    if shape.get("unstyled"):
        table.style = None
    rules = shape.get("rowRules",[])
    matches = len(rules)==len(rows)
    if matches and "position" in shape:
        anchor = OxmlElement("w:tblpPr")
        for key,value in shape["position"].items():
            anchor.set(W+key,str(value))
        props.insert_element_before(anchor,"w:tblW","w:jc","w:tblLayout")
        if "overlap" in shape:
            overlap = OxmlElement("w:tblOverlap")
            overlap.set(W+"val",shape["overlap"])
            anchor.addnext(overlap)
    if "layout" in shape:
        table.autofit = shape["layout"]=="autofit"
    if "align" in shape:
        props.get_or_add_jc().set(W+"val",shape["align"])
    _write_box(props,shape)
    for col,n in zip(table.columns,shape["widths"]):
        col.width = Twips(n)
    width = props.find(W+"tblW")
    grid = sum(shape["widths"])
    # Older profiles have no measured cell widths or spacing. Only those
    # need the fallback for amounts wrapping in tables wider than 100%.
    legacy_amounts = not shape.get("cellsColumns")
    available = round((layout["page_size_cm"][0] - layout["margins_cm"][2]) * 1440/2.54)
    fixed_amounts = (legacy_amounts and shape.get("noWrap") and "total" in shape and shape.get("pct",0)>5000
                     and grid + shape.get("indent",0) < available)
    if fixed_amounts:
        width.set(W+"type","dxa")
        width.set(W+"w",str(grid))
    elif "pct" in shape:
        width.set(W+"type","pct")
        width.set(W+"w",str(shape["pct"]))
    elif "width" in shape:
        width.set(W+"type","dxa")
        width.set(W+"w",str(shape["width"]))
    if "indent" in shape:
        indent = OxmlElement("w:tblInd")
        indent.set(W+"type","dxa")
        indent.set(W+"w",str(shape["indent"]))
        props.insert_element_before(indent, "w:tblBorders","w:tblLayout","w:tblCellMar","w:tblLook")
    # Markdown rows carry (position, text), generated evidence lists use strings.
    repeated = not isinstance(rows[0][0],str)
    if "total" in shape or shape.get("mergeFirst") or shape.get("verticalGroups") or shape.get("mergeGroups"):
        rows = [[v if isinstance(v,str) else v[1] for v in row] for row in rows]
    # Inferred totals (unlike measured groups) require blank continuations.
    totals = set()
    if "total" in shape and len(shape["widths"])>2:
        for i in range(len(rows)-1,0,-1):
            row = rows[i]
            if not _is_total(row[0]) or any(v.strip() for v in row[1:-1]) or not row[-1].strip():
                break
            totals.add(i)
    groups = shape.get("mergeGroups",[]) if matches else []
    if matches and not groups:
        groups = [[a,b,j,1] for a,b,j in shape.get("verticalGroups",[])]
    if groups:
        _restore_groups(table,rows,groups,totals,repeated)
    elif shape.get("mergeFirst") and len(rows)>1 and rows[1][0].strip():
        end = 1
        while end+1 < len(rows) and end+1 not in totals and not rows[end+1][0].strip():
            end += 1
        if end > 1:
            table.cell(1,0).merge(table.cell(end,0))
    if shape.get("separateUnit") and len(rows)>1:
        first = table.cell(1,0).paragraphs[0]
        if len(first.runs)==1 and re.fullmatch(r"[\d,.，]+[万亿]?元",first.text):
            first.runs[0].text = re.sub(r"^([\d,.，]+)([万亿]?元)$",r"\1\n\2",first.text)
    changes = {(i,j):item for i,j,item in shape.get("exceptions",[])} if matches else {}
    for i,row in enumerate(table.rows):
        height = shape.get("height")
        if matches:
            height, keep, repeat = rules[i]
            pr = row._tr.get_or_add_trPr()
            for tag,flag in (("cantSplit",keep),("tblHeader",repeat)):
                old = pr.find(W+tag)
                if old is not None:
                    pr.remove(old)
                if flag:
                    pr.append(OxmlElement("w:"+tag))
        if height:
            row.height = Twips(height)
            row.height_rule = (WD_ROW_HEIGHT_RULE.EXACTLY if matches and i in shape.get("exactRows",[])
                               else WD_ROW_HEIGHT_RULE.AT_LEAST)
        if i in totals:
            cells = row.cells
            cells[0].merge(cells[-2])
        area = "head" if i==0 else "total" if i in totals else "cells"
        # row.cells aliases the origin for every covered grid slot. Walk
        # physical cells so each receives its own dimensions and borders once.
        start = 0
        for index,node in enumerate(row._tr.tc_lst):
            cell = _Cell(node,table)
            j = index if area=="total" else start
            n = sum(shape["widths"][start:start+node.grid_span])
            start += node.grid_span
            name = "cells" if area=="total" and j else area
            columns = shape.get(area+"Columns")
            column = columns[j] if columns else {}
            if area=="cells":
                column = changes.get((i,j),column)
            tc = cell._tc.get_or_add_tcPr()
            if columns:
                _write_box(tc, column, True)
                # A percentage from a wide source cell must not be assigned
                # to every individual column if the new text splits its span.
                if "pct" in column and not fixed_amounts and column.get("pctSpan",node.grid_span)==node.grid_span:
                    preferred = tc.get_or_add_tcW()
                    preferred.set(W+"type","pct")
                    preferred.set(W+"w",str(column["pct"]))
                else:
                    cell.width = Twips(n)
                if "vertical" in column:
                    cell.vertical_alignment = getattr(WD_CELL_VERTICAL_ALIGNMENT,column["vertical"].upper())
                color = column.get("fill")
                fmt = column["style"].copy()
            else:
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                color = shape.get(area+"Fill")
                fmt = shape[name].copy()
                if area+"Align" in shape:
                    fmt["jc"] = shape[area+"Align"][j]
            if color and tc.find(W+"shd") is None:
                fill = OxmlElement("w:shd")
                fill.set(W+"fill",color)
                tc.insert_element_before(fill,"w:noWrap","w:tcMar","w:vAlign")
            if column.get("noWrap",shape.get("noWrap")) and tc.find(W+"noWrap") is None:
                tc.insert_element_before(OxmlElement("w:noWrap"),"w:tcMar","w:vAlign")
                if legacy_amounts and re.fullmatch(r"[￥¥]?[\d,.，]+(?:%|％|[万亿]?元)?",cell.text.strip()):
                    fmt.setdefault("autoSpaceDN",False)
                    if area=="total" and cell.text.strip().endswith("元"):
                        # Allow the currency unit supplied outside the Markdown table
                        # to stay with the digits when brought back into the grid.
                        fmt["tracking"] = min(fmt.get("tracking",0),-3)
                    # Tighten only the implicit padding around amounts.
                    if "margins" not in column and "margins" not in shape:
                        _write_box(tc,{"margins":{"left":32,"right":32}},True)
            following = column.get("following")
            paragraphs = _split_paragraphs(cell,following)
            minimum = 0
            for k,p in enumerate(paragraphs):
                style = following[k-1] if k and following and len(following)==len(paragraphs)-1 else fmt
                marked = [(run,run.bold,run.underline,run.font.color.rgb) for run in p.runs if run.bold or run.underline]
                apply_paragraph(p,"cell",layout,fmt=style)
                for run,bold,underline,color in marked:
                    if bold:
                        run.bold = True
                    if underline:
                        run.underline = underline
                        if color:
                            run.font.color.rgb = color
                if "_inline" in style and not marked and not p.hyperlinks:
                    restore_inline(p,style,"cell",layout)
                if height and matches and i in shape.get("exactRows",[]):
                    line = style.get("line",0) if style.get("lineRule")=="exact" else style.get("sz",normal_size or 20)*10
                    minimum += (1+p.text.count("\n"))*line
            if height and minimum>height:
                row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
    # Expand the physical grid last so Python's row.cells never duplicates
    # the merged last cell while applying the visible column formats.
    if matches and "trailingGrid" in shape and not shape.get("mergeFirst") and not totals:
        _restore_grid(table,shape["widths"],shape["trailingGrid"])

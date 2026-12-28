"""Rebuild native heading lists from a bounded set of Word numbering properties."""
from __future__ import annotations

import re
from collections import defaultdict

from docx.oxml import OxmlElement

from .legal_provisions import _int_to_chinese_number
from .word_sample import INDENT, W, _apply, _num, _val, _validated_style


_FORMATS = ("decimal", "decimalZero", "decimalFullWidth", "chineseCounting", "chineseCountingThousand",
            "chineseLegalSimplified", "taiwaneseCountingThousand", "japaneseCounting", "upperLetter", "lowerLetter", "upperRoman", "lowerRoman")
_TOKEN = re.compile(r"%([1-9])")
_PATTERN = re.compile(r"(?:第|部分|[章节篇编条款项、，,.．·:：()（）\[\]【】\-— 　]|%[1-9])+")
_CHINESE = "一二三四五六七八九十百千零〇壹贰叁肆伍陆柒捌玖拾佰仟"
_MARKER = re.compile(
    rf"^(?:第\s*[{_CHINESE}\d]+\s*(?:[篇章节编条款项]|部分)|[①-⑳Ⅰ-Ⅻ]|"
    rf"[（(【\[]?\s*(?:[{_CHINESE}]+|\d+|[A-Za-z]|[IVXLCDMivxlcdm]+)"
    r"\s*(?:[、.．:：·\-—)）\]】]|\s|$))")
_FONT = ("ascii", "hAnsi", "eastAsia", "sz", "b", "i", "color", "tracking")


def _level(src):
    if not isinstance(src, dict):
        return
    for key, low, high in (("group", 1, 9), ("level", 0, 8), ("start", 0, 9999)):
        if type(src.get(key)) is not int or not low <= src[key] <= high:
            return
    pattern = src.get("pattern")
    if not isinstance(pattern, str) or len(pattern) > 48 or not _PATTERN.fullmatch(pattern):
        return
    indexes = [int(n)-1 for n in _TOKEN.findall(pattern)]
    if (not indexes or max(indexes) != src["level"] or src.get("format") not in _FORMATS
            or src.get("suffix") not in ("nothing", "space", "tab")
            or src.get("align") not in ("left", "center", "right", "start", "end")):
        return
    item = {k: src[k] for k in ("group", "level", "format", "pattern", "suffix", "align", "start")}
    for key, limit in (("restart", src["level"]), ("tab", 31680)):
        if type(src.get(key)) is int and 0 <= src[key] <= limit:
            item[key] = src[key]
    if src.get("legal") is True:
        item["legal"] = True
    for key, allowed in (("ind", INDENT), ("font", _FONT)):
        if isinstance(src.get(key), dict):
            props = {k: v for k, v in _validated_style(src[key]).items() if k in allowed}
            if props:
                item[key] = props
    return item


def validated_numbering(src):
    if not isinstance(src, dict):
        return {}
    result = {}
    for i in range(1, 10):
        item = _level(src.get(str(i)))
        if item:
            result[str(i)] = item
    return result


def body_lists(src):
    """Only independent, single-level body lists. Never share a heading counter."""
    if not isinstance(src,list):
        return []
    result, taken = [], set()
    for item in src[:32]:
        if not isinstance(item,dict):
            continue
        positions = item.get("positions")
        level = _level(item.get("level"))
        if (not level or level["level"] or not isinstance(positions,list) or not 1<=len(positions)<=512
                or not all(type(i) is int and 0<=i<2000 for i in positions)
                or sorted(set(positions))!=positions or taken.intersection(positions)):
            continue
        taken.update(positions)
        result.append(dict(level=level,positions=positions))
    return result


def measure_body_lists(tree, refs, warnings, *, include_requests=False):
    result = []
    roles = ("body","request") if include_requests else ("body",)
    for num,entries in list(refs.items())[:32]:
        if not all(role in roles and level in (None,"0") for _,role,level in entries):
            continue
        level = measure_numbering(tree,{1:(num,"0")},warnings).get("1")
        if level:
            result.append(dict(level=level,positions=[i for i,_,_ in entries]))
    return result


def _request_sequence(lines, positions, fmt, previous):
    """Require corroborating manual numbers for a mid-list restart.

    The template can interleave typed and automatic labels, or continue a
    list in the facts section. Check adjacent typed labels against the
    native counter before numbering any paragraph.
    """
    def confirms(i, number):
        if i<0 or i>=len(lines) or lines[i][1]!="request":
            return False
        ordinal = _ordinal(number,fmt["format"])
        if not ordinal:
            return False
        prefix = fmt["pattern"].replace("%1",ordinal)
        text = lines[i][0].text.lstrip()
        return (text.startswith(prefix) and bool(text[len(prefix):].strip())
                and not (prefix.endswith((".","．")) and text[len(prefix)].isdigit()))

    numbered = set(positions)
    for offset,i in enumerate(positions):
        if lines[i][1]!="request":
            continue
        number = fmt["start"]+offset
        if not offset and number!=1 and not confirms(i-1,number-1):
            # Word may change the list definition at the second item,
            # e.g. when switching from a bare label to a label with a tab.
            if previous.get(i-1)!=(fmt["format"],fmt["pattern"],number-1):
                return False
        for j in (i-1,i+1):
            if 0<=j<len(lines) and j not in numbered and lines[j][1]=="request":
                if _MARKER.match(lines[j][0].text.lstrip()) and not confirms(j,number+j-i):
                    return False
    return True


def apply_body_lists(doc,blocks,profile):
    """Require the complete role sequence. Typed numbering wins as a group."""
    mapping = profile.get("paragraphMap")
    if not mapping or not profile.get("bodyLists"):
        return
    lines = [(p,role) for p,role in blocks if role!="table"]
    if [role for _,role in lines] != [mapping["styles"][i][0] for i in mapping["order"]]:
        return
    previous = {}
    for item in sorted(profile["bodyLists"],key=lambda x:x["positions"][0]):
        if item["positions"][-1]>=len(lines):
            continue
        entries = [lines[i] for i in item["positions"]]
        if any(role not in ("body","request") or _MARKER.match(p.text.lstrip()) or
               p._p.find(f"{W}pPr/{W}numPr") is not None for p,role in entries):
            continue
        fmt = item["level"]
        if any(role=="request" for _,role in entries) and (
                profile.get("number") or not _request_sequence(lines,item["positions"],fmt,previous)):
            continue
        number = _create_list(doc,{0:fmt})
        for offset,i in enumerate(item["positions"]):
            if lines[i][1]=="request":
                previous[i] = (fmt["format"],fmt["pattern"],fmt["start"]+offset)
        for p,_ in entries:
            _assign_number(p,number)


def _assign_number(p, number):
    ppr = p._p.get_or_add_pPr()
    props = ppr.get_or_add_numPr()
    props.get_or_add_ilvl().val = 0
    props.get_or_add_numId().val = number
    if p.runs and p.runs[0]._r.rPr is not None and ppr.find(W+"rPr") is None:
        from copy import deepcopy
        ppr.insert_element_before(deepcopy(p.runs[0]._r.rPr),"w:sectPr")


def _cells(body):
    for index,table in enumerate(body.findall(W+"tbl")[:32]):
        rows = table.findall(W+"tr")
        if len(rows)>128:
            continue
        for i,row in enumerate(rows):
            cells = row.findall(W+"tc")
            for j,cell in enumerate(cells[:32]):
                paras = cell.findall(W+"p")
                if 2<=len(paras)<=32 and cell.find(W+"tbl") is None:
                    yield (index,len(rows),i,len(cells),j,len(paras)),paras


def measure_cell_lists(body, numbering):
    """Only lists wholly contained in a single cell can restart independently."""
    from collections import Counter
    counts = Counter(node.get(W+"val") for node in body.iter(W+"numId"))
    result = []
    for address,paras in _cells(body):
        refs = defaultdict(list)
        for i,p in enumerate(paras):
            prop = p.find(W+"pPr/"+W+"numPr")
            num = _val(prop,"numId")
            if num not in (None,"0"):
                refs[num].append((i,"body",_val(prop,"ilvl")))
        eligible = {num:entries for num,entries in refs.items() if len(entries)==counts[num] and len(entries)>=2}
        if eligible and (items := measure_body_lists(numbering,eligible,[])):
            result.append([list(address),items])
            if len(result)>=32:
                break
    return result


def apply_cell_lists(doc, saved):
    from docx.text.paragraph import Paragraph
    saved = {tuple(address):items for address,items in saved}
    for address,paras in _cells(doc._element.body):
        if address not in saved:
            continue
        for item in body_lists(saved[address]):
            if item["positions"][-1]>=len(paras):
                continue
            targets = [Paragraph(paras[i],doc._body) for i in item["positions"]]
            if any(not p.text.strip() or _MARKER.match(p.text.lstrip())
                   or p._p.find(W+"pPr/"+W+"numPr") is not None for p in targets):
                continue
            number = _create_list(doc,{0:item["level"]})
            for p in targets:
                _assign_number(p,number)


def measure_numbering(tree, references, warnings):
    """Resolve style bindings and concrete list overrides without retaining their names or ids."""
    if not references:
        return {}
    nums = {el.get(W+"numId"): el for el in tree.findall(W+"num")}
    abstracts = {el.get(W+"abstractNumId"): el for el in tree.findall(W+"abstractNum")}
    groups, measured = {}, {}
    for heading, (number_id, ilvl, *style) in references.items():
        if number_id in ("0", None):
            continue
        num = nums.get(number_id)
        definition = abstracts.get(_val(num, "abstractNumId"))
        if num is None or definition is None:
            continue
        levels = {_num(el.get(W+"ilvl")): el for el in definition.findall(W+"lvl")}
        if ilvl is None:
            sid = style[0] if style and style[0] else f"Heading{heading}"
            index = next((k for k, el in levels.items() if _val(el, "pStyle") == sid),
                         heading-1 if heading-1 in levels else 0)
        else:
            index = _num(ilvl)
        if index is None or not 0 <= index <= 8:
            continue
        override = num.find(f'{W}lvlOverride[@{W}ilvl="{index}"]')
        node = override.find(W+"lvl") if override is not None else None
        if node is None:
            node = levels.get(index)
        if node is None:
            continue
        ppr = node.find(W+"pPr")
        tab = ppr.find(f'{W}tabs/{W}tab[@{W}val="num"]') if ppr is not None else None
        props = {}
        _apply(props, ppr, {}, paragraph=True)
        _apply(props, node.find(W+"rPr"), {}, paragraph=False)
        measured[str(heading)] = dict(
            group=groups.setdefault(number_id, len(groups)+1), level=index,
            format=_val(node, "numFmt") or "decimal", pattern=_val(node, "lvlText"),
            start=_num(_val(override, "startOverride"), _num(_val(node, "start"), 1)),
            restart=_num(_val(node, "lvlRestart")), align=_val(node, "lvlJc") or "left",
            legal=node.find(W+"isLgl") is not None and _val(node, "isLgl") not in ("0", "false", "off"),
            suffix=_val(node, "suff") or "tab", ind=props, font=props,
            tab=_num(tab.get(W+"pos")) if tab is not None else None)
    result = validated_numbering(measured)
    if len(result) < sum(v[0] not in ("0", None) for v in references.values()):
        warnings.append("部分标题编号含自定义文字或缺少定义，将保留成稿中的文字编号。")
    return result


def _add(parent, tag, **attrs):
    node = OxmlElement("w:"+tag)
    for key, value in attrs.items():
        node.set(W+key, str(value))
    parent.append(node)
    return node


def _create_list(doc, levels):
    root = doc.part.numbering_part.element
    new_id = 1 + max((int(n) for n in root.xpath("w:abstractNum/@w:abstractNumId")), default=-1)
    abstract = OxmlElement("w:abstractNum")
    abstract.set(W+"abstractNumId", str(new_id))
    _add(abstract, "multiLevelType", val="multilevel")
    for index, fmt in sorted(levels.items()):
        node = _add(abstract, "lvl", ilvl=index)
        _add(node, "start", val=fmt["start"])
        _add(node, "numFmt", val=fmt["format"])
        if "restart" in fmt:
            _add(node, "lvlRestart", val=fmt["restart"])
        if fmt.get("legal"):
            _add(node, "isLgl")
        _add(node, "suff", val=fmt["suffix"])
        _add(node, "lvlText", val=fmt["pattern"])
        _add(node, "lvlJc", val=fmt["align"])
        if "tab" in fmt or "ind" in fmt:
            props = _add(node, "pPr")
            if "tab" in fmt:
                _add(_add(props, "tabs"), "tab", val="num", pos=fmt["tab"])
            if "ind" in fmt:
                _add(props, "ind", **fmt["ind"])
        if "font" in fmt:
            props = _add(node, "rPr")
            font = fmt["font"]
            families = {k: font[k] for k in ("ascii", "hAnsi", "eastAsia") if k in font}
            if families:
                _add(props, "rFonts", **families)
            for key in ("b", "i", "color", "tracking", "sz"):
                if key in font:
                    _add(props, "spacing" if key == "tracking" else key,
                         val=int(font[key]) if key in ("b", "i") else font[key])
    root.insert_element_before(abstract, "w:num", "w:numIdMacAtCleanup")
    return root.add_num(new_id).numId


def _ordinal(n, fmt):
    if fmt == "decimal":
        return str(n)
    if fmt == "decimalZero":
        return f"{n:02d}"
    if fmt == "decimalFullWidth":
        return "".join(chr(0xff10+int(d)) for d in str(n))
    if fmt.startswith("chinese") or fmt in ("japaneseCounting", "taiwaneseCountingThousand"):
        text = _int_to_chinese_number(n)
        if fmt == "chineseLegalSimplified":
            text = ("一" if text.startswith("十") else "") + text
            text = text.translate(str.maketrans("一二三四五六七八九十百千", "壹贰叁肆伍陆柒捌玖拾佰仟"))
        return text
    if not n:
        return ""
    if fmt.endswith("Letter"):
        # Word repeats the same character after Z (AA, BB, ...).
        text = chr(65+(n-1) % 26) * (1+(n-1)//26) if n <= 780 else ""
    else:
        if n > 3999:
            return ""
        text = ""
        for step, marker in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                             (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
            count, n = divmod(n, step)
            text += marker*count
    return text.lower() if fmt.startswith("lower") else text


def _plan(items, levels):
    """Check a complete linked sequence before stripping a single typed marker."""
    counters, plan = {}, []
    for paragraph, heading, fmt in items:
        if paragraph._p.find(f"{W}pPr/{W}numPr") is not None:
            return []
        index = fmt["level"]
        for child, props in levels.items():
            if child > index and props.get("restart", child) > index:
                counters.pop(child, None)
        counters[index] = counters.get(index, fmt["start"]-1) + 1
        parts = {}
        for token in _TOKEN.findall(fmt["pattern"]):
            target = int(token)-1
            if target not in counters:
                return []
            parts[token] = _ordinal(counters[target], "decimal" if fmt.get("legal") else levels[target]["format"])
            if not parts[token]:
                return []
        label = _TOKEN.sub(lambda match: parts[match[1]], fmt["pattern"])
        text = paragraph.text
        prefix = 0
        if _MARKER.match(text):
            if not text.startswith(label) or not text[len(label):].strip():
                return []
            # A "1." label cannot consume the first half of a typed "1.2".
            following = text[len(label)]
            if (label[-1] in ".．" and following.isdigit()
                    or re.search(r"%[1-9]$", fmt["pattern"]) and
                    (following.isdigit() or following in ".．、)）%％-—" + _CHINESE)):
                return []
            prefix = len(text) - len(text[len(label):].lstrip())
            # Don't flatten linked text, field instructions or drawings into a string.
            runs = paragraph.runs
            if not "".join(r.text for r in runs).startswith(text[:prefix]):
                return []
            remaining = prefix
            for run in runs:
                if remaining <= 0:
                    break
                if any(n.tag not in (W+"rPr", W+"t", W+"tab") for n in run._r):
                    return []
                remaining -= len(run.text)
        plan.append((paragraph, heading, fmt, prefix, label))
    return plan


def apply_numbering(doc, headings, layout):
    """Number only compatible sequences. Return the displayed prefixes for the new TOC."""
    profile = layout["sample"]
    numbering = validated_numbering(profile.get("headingNumbers"))
    groups = defaultdict(list)
    for paragraph, heading in headings:
        fmt = numbering.get(str(heading))
        if fmt:
            groups[fmt["group"]].append((paragraph, heading, fmt))
    labels = {}
    for items in groups.values():
        levels = {}
        for p, _, fmt in items:
            if fmt["level"] in levels:
                continue
            # The new heading may use direct formatting unlike the built-in Word
            # style. Use those properties unless the list specifies its own.
            props = {}
            run = next((r for r in p.runs if r.text.strip()), None)
            if run is not None:
                _apply(props, run._r.find(W+"rPr"), {}, paragraph=False)
            font = {k: v for k, v in _validated_style(props).items() if k in _FONT}
            font.update(fmt.get("font", {}))
            levels[fmt["level"]] = dict(fmt, font=font) if font else fmt
        plan = _plan(items, levels)
        if not plan:
            continue
        number_id = _create_list(doc, levels)
        for paragraph, heading, fmt, prefix, label in plan:
            for run in paragraph.runs:
                if not prefix:
                    break
                take = min(prefix, len(run.text))
                if take:
                    run.text = run.text[take:]
                    prefix -= take
            ppr = paragraph._p.get_or_add_pPr()
            # Remove the implicit zero emitted for ordinary, unnumbered paragraphs.
            ind = ppr.find(W+"ind")
            if (ind is not None and fmt.get("ind") and ind.get(W+"firstLine") == "0"
                    and "firstLine" not in profile.get("heading"+str(heading), {})):
                ind.attrib.pop(W+"firstLine")
            props = ppr.get_or_add_numPr()
            props.get_or_add_ilvl().val = fmt["level"]
            props.get_or_add_numId().val = number_id
            labels[paragraph._p] = label + ("" if fmt["suffix"] == "nothing" else " ")
    return labels

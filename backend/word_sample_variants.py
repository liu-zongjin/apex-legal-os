"""Keep different formats within one role only where the new structure matches.

Examples include an indented quotation between two body paragraphs, a
multiline cover and separate formatting for different groups of parties.
The map contains role names, numeric indexes, and allowlisted styles only.
"""
from __future__ import annotations

from collections import defaultdict
from itertools import groupby
import re

from .word_sample import LANGUAGES, ROLES, R_FLAGS, W, _validated_style, apply_run

_MAX_SPANS = 256
_SPLITS = {
    "colon": re.compile(r"^[^：:\n。]{1,24}[:：]"),
    "ordinal": re.compile(r"^(?:[一二三四五六七八九十\d]+[、.．]|[（(][一二三四五六七八九十\d]+[）)])"),
    "sentence": re.compile(r"^[^。\n]{1,80}。"),
}
_CHAR = (*R_FLAGS,"ascii","hAnsi","eastAsia","sz","color","tracking","scale","underline",
         "kern","position","locale","eastLocale","bidiLocale","highlight","hint","vertAlign","szCs","cs")


def _char(fmt):
    char = {k:v for k,v in _validated_style(fmt).items() if k in _CHAR}
    if fmt.get("inheritEastAsia") is True:
        char["inheritEastAsia"] = True
    return char


def measure_inline(runs, paragraph=None):
    """Record only formatting and lengths. Whitespace at the edges is restored by gaps."""
    result = {}
    if not 1 <= len(runs) <= _MAX_SPANS:
        return result
    if paragraph is not None:
        # Soft line breaks at the edge of a heading survive changes in
        # wording. Never insert an interior break at an old text offset.
        seen = False
        for node in paragraph.iter(W+"t",W+"br",W+"cr"):
            if node.tag==W+"t":
                if (node.text or "").strip():
                    seen = True
                    result.pop("endBreaks",None)
            elif node.get(W+"type","textWrapping")=="textWrapping":
                key = "endBreaks" if seen else "startBreaks"
                result[key] = result.get(key,0)+1
    portions, spans, palette = [], [], []
    offset = 0
    full = "".join(text for text,_,_ in runs)
    left, right = len(full)-len(full.lstrip()), len(full.rstrip())
    for text,fmt,lang in runs:
        start,end = max(left,offset),min(right,offset+len(text))
        offset += len(text)
        if start>=end:
            if paragraph is not None and re.fullmatch(r"[ \t]{1,80}",text):
                result.setdefault("leading" if offset<=left else "trailing",[]).append([text,_char(fmt)])
            continue
        char = _char(fmt)
        # A signature can end in a plain space in the text run followed
        # by a separate underlined blank. Preserve each edge in order.
        if paragraph is not None:
            for key,part in (("leading",text[:start-offset+len(text)]),
                             ("trailing",text[end-offset+len(text):])):
                if re.fullmatch(r"[ \t]{1,80}",part):
                    result.setdefault(key,[]).append([part,char])
        if char not in palette:
            palette.append(char)
        spans.append([end-start,palette.index(char)])
        if portions and portions[-1][1]==fmt:
            portions[-1][0] += text
        elif len(portions)<3:
            portions.append([text,fmt])
    if len(spans)==1 and "highlight" in palette[0]:
        result["highlight"] = palette[0]["highlight"]
    if len(spans)>1:
        result.update(spans=spans, palette=palette)
        if paragraph is not None:
            # Anonymous boundaries affect glyph positioning in justified
            # lines. Do not retain source bookmark names, ids or targets.
            offset = 0
            boundaries = set()
            prior = None
            # Only add a synthetic boundary where two successive measured
            # styles really would collapse to identical run properties.
            output = [dict({"b":False, "i":False, "color":"000000"}, **char) for char in palette]
            collapsed = set()
            pos = left
            for (length,a),(_,b) in zip(spans,spans[1:]):
                pos += length
                if output[a]==output[b]:
                    collapsed.add(pos)
            for child in paragraph:
                if child.tag in (W+"bookmarkStart",W+"bookmarkEnd",
                                 W+"commentRangeStart",W+"commentRangeEnd") and left<offset<right:
                    boundaries.add(offset-left)
                elif child.tag==W+"r":
                    # Distinct direct properties can resolve to the same
                    # format (e.g. explicit unbold vs inherited regular).
                    # Flattening this boundary changes justified line widths.
                    props = child.find(W+"rPr")
                    direct = tuple((n.tag,sorted(n.attrib.items())) for n in props
                                   if n.tag not in (W+"rPrChange",W+"rStyle")) if props is not None else ()
                    if prior is not None and direct!=prior and offset in collapsed:
                        boundaries.add(offset-left)
                    prior = direct
                    offset += sum(len(n.text or "") if n.tag==W+"t" else int(n.tag==W+"tab") for n in child)
            if boundaries:
                result["boundaries"] = sorted(boundaries)
    if len(portions)==2:
        for name,pattern in _SPLITS.items():
            if pattern.fullmatch(portions[0][0]):
                result.update(split=name,labelLength=len(portions[0][0]),first=_char(portions[0][1]),rest=_char(portions[1][1]))
                break
    return result


def _inline(src):
    if not isinstance(src,dict):
        return {}
    clean = {}
    for key in ("startBreaks","endBreaks"):
        if type(src.get(key)) is int and 1<=src[key]<=8:
            clean[key] = src[key]
    if "highlight" in src:
        clean.update(_char({"highlight":src["highlight"]}))
    if isinstance(src.get("mark"),dict):
        clean["mark"] = _char(src["mark"])
    for key in ("leading","trailing"):
        pads = src.get(key)
        if (isinstance(pads,list) and 1<=len(pads)<=12 and all(
                isinstance(pair,list) and len(pair)==2 and isinstance(pair[0],str) and re.fullmatch(r"[ \t]{1,80}",pair[0])
                and isinstance(pair[1],dict) for pair in pads) and sum(len(s) for s,_ in pads)<=80):
            clean[key] = [[s,_char(props)] for s,props in pads]
    spans,palette = src.get("spans"),src.get("palette")
    if (isinstance(palette,list) and 1<=len(palette)<=96 and all(isinstance(v,dict) for v in palette)
            and isinstance(spans,list) and 2<=len(spans)<=_MAX_SPANS and all(
                isinstance(pair,list) and len(pair)==2 and type(pair[0]) is int and 1<=pair[0]<=32767
                and type(pair[1]) is int and 0<=pair[1]<len(palette) for pair in spans)):
        clean.update(spans=spans,palette=[_char(v) for v in palette])
        edges = src.get("boundaries")
        if isinstance(edges,list) and 1<=len(edges)<=_MAX_SPANS and all(type(n) is int and 1<=n<=32767 for n in edges):
            clean["boundaries"] = sorted(set(edges))
    langs = src.get("locales")
    if (isinstance(langs,list) and 1<=len(langs)<=96 and all(
            isinstance(pair,list) and len(pair)==2 and type(pair[0]) is int and
            1<=pair[0]<=32767 and pair[1] in ("",*LANGUAGES) for pair in langs)):
        clean["locales"] = langs
    if (isinstance(src.get("split"),str) and src["split"] in _SPLITS and
            isinstance(src.get("first"),dict) and isinstance(src.get("rest"),dict)):
        clean.update(split=src["split"],first=_char(src["first"]),rest=_char(src["rest"]))
        if type(src.get("labelLength")) is int and 1<=src["labelLength"]<=128:
            clean["labelLength"] = src["labelLength"]
    return clean


def restore_inline(p, fmt, role, layout):
    """Leave fields, hyperlinks and explicit Markdown emphasis intact."""
    inline = fmt.get("_inline")
    if not inline or len(p.runs)!=1:
        return
    from docx.oxml import OxmlElement
    run = p.runs[0]
    if any(c.tag not in (W+"rPr",W+"t",W+"tab") for c in run._r):
        return
    text = run.text
    if not text.strip():
        return
    if "highlight" in inline:
        highlight = OxmlElement("w:highlight")
        highlight.set(W+"val",inline["highlight"])
        run._r.get_or_add_rPr().append(highlight)
    for key in ("leading","trailing"):
        if (text[0] if key=="leading" else text[-1]) in " \t":
            continue
        for padding,props in inline.get(key,[]):
            part = p.add_run(padding)
            if key=="leading":
                run._r.addprevious(part._r)
            apply_run(part,props,layout,role)
    after = run._r.getnext()
    pattern = _SPLITS.get(inline.get("split"))
    match = pattern.match(text) if pattern else None
    split = match.end() if match and match.end()<len(text) else 0
    spans = inline.get("spans",[])
    delta = len(text) - sum(n for n,_ in spans)
    changed = None
    if spans and delta and "_position" in fmt:
        from .word_sample_resources import resized_span
        changed = resized_span(layout.get("_resources",{}),fmt["_position"],text,spans)
    if spans and (changed is not None or (not delta and (
            "split" not in inline or split and split==inline.get("labelLength",spans[0][0])))):
        # The original run may have a different language, font hint, tracking
        # or vertical position from the paragraph's dominant format.
        start = source_end = 0
        for slot,(length,index) in enumerate(spans):
            source_end += length
            if slot==changed:
                length += delta
            part = run if start==0 else p.add_run()
            part.text = text[start:start+length]
            if start==0 and part._r.rPr is not None:
                part._r.remove(part._r.rPr)
            if start and after is not None:
                after.addprevious(part._r)
            char = inline["palette"][index]
            apply_run(part,char,layout,role)
            if (char.get("inheritEastAsia") and (p._p.style is None or p._p.style.startswith("StellaParagraph")) and
                    layout["sample"].get("page",{}).get("normalFonts",{}).get("eastAsia")==char.get("eastAsia")):
                part._r.rPr.rFonts.attrib.pop(W+"eastAsia",None)
            start += length
            if source_end in inline.get("boundaries",[]) and start<len(text) and "_position" in fmt:
                key = str(1000000+_MAX_SPANS*fmt["_position"]+inline["boundaries"].index(source_end))
                opening, closing = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
                opening.set(W+"name","_StellaRun"+key)
                opening.set(W+"id",key)
                closing.set(W+"id",key)
                part._r.addnext(closing)
                part._r.addnext(opening)
        return
    langs = inline.get("locales",[])
    # A locale affects Chinese punctuation compression and line wrapping.
    # Carry local switches only when the new paragraph fits the same spans.
    if sum(n for n,_ in langs)!=len(text):
        langs = []
    if not split and not langs:
        return
    start = 0
    for length, lang in langs or [(len(text),"")]:
        end = start+length
        for stop in ([split,end] if start<split<end else [end]):
            part = run if start==0 else p.add_run()
            part.text = text[start:stop]
            if start and after is not None:
                after.addprevious(part._r)
            if split:
                if start==0:
                    part.bold = None
                apply_run(part,inline["first" if start<split else "rest"],layout,role)
            elif start:
                apply_run(part,fmt,layout,role)
            if lang:
                rpr = part._r.get_or_add_rPr()
                node = rpr.find(W+"lang")
                if node is None:
                    node = OxmlElement("w:lang")
                    rpr.append(node)
                node.set(W+"eastAsia",lang)
            start = stop


def capture_variants(groups, sequence, extra, inline):
    if not sequence or len(groups) > 256:
        return
    styles = [[g["hint"] or "body", _validated_style(g["format"])] for g in groups]
    roles = [r for r, _ in styles]
    if inline or extra.get("bodyLists") or len(set(roles)) < len(roles) or "title" in roles and roles[0] != "title":
        extra["paragraphMap"] = {"styles": styles, "order": list(sequence), "inline":inline}


def validated_variants(src):
    if not isinstance(src, dict):
        return
    order, styles = src.get("order"), src.get("styles")
    if not (isinstance(styles, list) and 1 <= len(styles) <= 256 and
            isinstance(order, list) and 1 <= len(order) <= 2000 and
            all(type(i) is int and 0 <= i < len(styles) for i in order)):
        return
    clean = []
    for pair in styles:
        if not (isinstance(pair, list) and len(pair) == 2 and pair[0] in ROLES and isinstance(pair[1], dict)):
            return
        clean.append([pair[0], _validated_style(pair[1])])
    inline = {}
    if isinstance(src.get("inline"),dict):
        budget = 4096
        for i in range(len(order)):
            item = _inline(src["inline"].get(str(i)))
            if item:
                budget -= 1 + len(item.get("locales",[])) + len(item.get("spans",[])) + len(item.get("palette",[]))
                if budget<0:
                    break
                inline[str(i)] = item
    result = {"styles": clean, "order": list(order), "inline":inline}
    representatives = src.get("representatives")
    if isinstance(representatives,dict):
        result["representatives"] = {r:i for r,i in representatives.items()
                                     if r in ROLES and type(i) is int and 0<=i<len(clean) and clean[i][0]==r}
    return result


def _runs(roles):
    return [(role, len(list(group))) for role, group in groupby(roles)]


def _edited_variant(style, inline, original, edited):
    """Apply only the controls that changed, including to matching inline spans."""
    if original==edited:
        return style,inline
    result = dict(style)
    changed = {key for key in original.keys() | edited.keys() if original.get(key)!=edited.get(key)}
    for key in changed:
        if key in edited:
            result[key] = edited[key]
        else:
            result.pop(key,None)
    # Point spacing and first-line indents replace any conflicting unit or
    # hanging setting on an individual paragraph.
    for key in ("before","after"):
        if key in changed and key in edited and key+"Lines" not in edited:
            result.pop(key+"Lines",None)
            result[key+"Autospacing"] = False
    if changed.intersection(("firstLine","firstLineChars")) and "hanging" not in edited:
        result.pop("hanging",None)
        result.pop("hangingChars",None)
    overrides = {k:edited[k] for k in ("sz","eastAsia","b") if k in changed and k in edited}
    if not inline or not overrides:
        return result,inline
    updated = dict(inline)
    for key in ("first","rest","mark"):
        if key in inline:
            updated[key] = {**inline[key],**overrides}
    if "palette" in inline:
        updated["palette"] = [{**props,**overrides} for props in inline["palette"]]
    return result,updated


def plan_variants(plan, profile):
    mapping = profile.get("paragraphMap")
    if not mapping or not plan:
        return {}
    styles, order = mapping["styles"], mapping["order"]
    expected = [styles[j][0] for j in order]
    indices = list(plan)
    actual = [plan[i][0] for i in indices]
    # A cover can have several title lines without a Markdown marker. Infer
    # them only if the rest of the structure agrees. Never override a heading.
    cover = 0
    while cover < min(4,len(expected)) and expected[cover]=="title":
        cover += 1
    if cover and len(actual)>=cover and all(r in ("body","title") for r in actual[:cover]):
        # An omitted subtitle must not consume the first ordinary paragraph.
        # Require the complete following run, up to the next structural role.
        following = next((j for j in range(cover,len(expected)) if expected[j]!="body"),len(expected))
        if expected[cover:following+1]==actual[cover:following+1]:
            actual[:cover] = ["title"]*cover
    original, current = _runs(expected), _runs(actual)
    # Keep a matching cover or closing even when the middle of the draft
    # gains a new section. Do not align through inserted or deleted roles.
    matches = {}
    for a in range(min(len(original),len(current))):
        if original[a][0] != current[a][0]:
            break
        matches[a] = a
    prefix = len(matches)
    for a,b in zip(reversed(range(len(original))), reversed(range(len(current)))):
        if min(a,b)<prefix or original[a][0] != current[b][0]:
            break
        matches[a] = b
    # Where two independent edits interrupt the middle, recover a block
    # only if its neighbouring roles identify it uniquely on both sides.
    # Repeated heading/body sequences are ambiguous and use the role style.
    def anchors(runs):
        locations = defaultdict(list)
        for i in range(1,len(runs)-1):
            locations[tuple(role for role,_ in runs[i-1:i+2])].append(i)
        return {triple:at[0] for triple,at in locations.items() if len(at)==1}

    if len(matches)<min(len(original),len(current)):
        source, target = anchors(original), anchors(current)
        pairs = [(a,target[key]) for key,a in source.items() if key in target and a not in matches]
        combined = sorted([*matches.items(),*pairs])
        if all(a[1]<b[1] for a,b in zip(combined,combined[1:])):
            matches.update(pairs)
    if len(matches) < min(2,len(original)):
        return {}

    choices = defaultdict(list)
    for role, fmt in styles:
        choices[role].append(fmt)
    # Older saved layouts lack a representative index. Keep their original
    # fallback when we cannot distinguish an edit from a different variant.
    representatives = mapping.get("representatives",{})
    enabled = {role for role, variants in choices.items() if role in profile and
               (role in representatives or profile[role] in variants)}
    offsets = {}
    start = 0
    starts = []
    pos = 0
    for _, size in current:
        starts.append(pos)
        pos += size
    for k,(role, count) in enumerate(original):
        slot = matches.get(k)
        # A uniform group may grow or shrink without losing its local
        # paragraph style. Never guess inline offsets or list membership.
        aligned = slot is not None and count == current[slot][1]
        uniform = count>1 and len(set(order[start:start+count]))==1
        if slot is not None and role in enabled and (aligned or uniform):
            pos = starts[slot]
            for j in range(current[slot][1]):
                i = indices[pos+j]
                if role != plan[i][0]:
                    plan[i] = (role, plan[i][1])
                style = styles[order[start+j if aligned else start]][1]
                inline = mapping["inline"].get(str(start+j)) if aligned else None
                if role in representatives:
                    style,inline = _edited_variant(style,inline,styles[representatives[role]][1],profile[role])
                offsets[i] = dict(style,_inline=inline,_position=start+j) if inline else style
        start += count
    return offsets

"""Keep blank paragraph marks separate from reusable body and heading styles."""
from __future__ import annotations

from collections import defaultdict
import re

from .word_sample import ROLES, W, _val, _validated_style, apply_paragraph
from .word_sample_sections import _positions, position_resolver, validate_position


_MAX_BLANKS = 512
_MAX_BLOCKS = 2000
_WIDE = "\u3000"
_SPACES = " \t\u00a0" + _WIDE
_OBJECTS = tuple(W+n for n in ("drawing", "pict", "object", "fldChar", "fldSimple", "footnoteReference",
                              "endnoteReference", "instrText", "delText"))


def measure_gaps(body, blocks, skip, measure, extra):
    """Anchor each gap once. Only uniform ideographic spacing is a role-wide rule."""
    positions = dict(_positions(blocks))
    padding = defaultdict(list)
    gaps, pending = [], []
    remaining = _MAX_BLANKS
    boundary = None
    offsets = {}
    for node in body:
        if node.tag == W+"sectPr":
            break
        if node in positions:
            role, index = positions[node]
            if pending:
                gap = dict(role=role, index=index, blank=pending)
                if boundary is not None and boundary < len(pending):
                    gap["boundary"] = boundary
                gaps.append(gap)
            pending, boundary = [], None
            if role not in ("toc", "table"):
                text = "".join("\t" if part.tag == W+"tab" else part.text or ""
                               for part in node.iter(W+"t",W+"tab") if part.getparent().tag==W+"r")
                # Space-based indents are common in older Word files. Keep
                # only whitespace, never a caption, date or signature.
                start = text[:len(text)-len(text.lstrip(_SPACES))]
                end = text[len(text.rstrip(_SPACES)):]
                # Mixed padding is ordered. Treating the fullwidth portion
                # separately would put it on the wrong side of a tab stop.
                left = 0 if start.strip(_WIDE) else len(start)
                right = 0 if end.strip(_WIDE) else len(end)
                padding[role].append((left, right))
                start = "" if left else start
                end = "" if right else end
                if start or end:
                    extra.setdefault("edgeSpaces",[]).append(
                        dict(role=role,index=index,start=start,end=end))
        if node in skip:
            continue
        if node.tag != W+"p":
            pending, boundary = [], None
            continue
        section = node.find(f"{W}pPr/{W}sectPr")
        if section is not None:
            offsets[section] = len(pending)
            boundary = len(pending)
        elif any(br.get(W+"type") == "page" for br in node.iter(W+"br")):
            offsets[node] = len(pending)
            boundary = len(pending)
        elif node not in positions:
            # A drawing, field, excluded commentary or omitted long-document
            # paragraph isn't a reusable blank, even if it has no visible run.
            if any((t.text or "").strip() for t in node.iter(W+"t")):
                pending, boundary = [], None
            elif next(node.iter(*_OBJECTS), None) is not None:
                # An unretained image must not erase the preceding cover space.
                if node.find(".//"+W+"drawing") is not None and remaining:
                    pending.append(measure(node)[1])
                    remaining -= 1
            elif remaining:
                fragments = []
                style = measure(node,fragments)[1]
                # An ostensibly blank signature line can consist entirely
                # of underlined tabs and spaces, each with its own font.
                if any(fmt.get("underline") not in (None,"none") for _,fmt,_ in fragments):
                    from .word_sample_variants import _char
                    style["blankRuns"] = [[text,_char(fmt)] for text,fmt,_ in fragments]
                following = node.getnext()
                if (style.get("contextualSpacing") and following is not None and following.tag==W+"p"
                        and _val(node.find(W+"pPr"),"pStyle")==_val(following.find(W+"pPr"),"pStyle")):
                    style = dict(style,after=0,afterLines=0,afterAutospacing=False)
                pending.append(style)
                remaining -= 1
    if pending:
        gaps.append(dict(role="end", index=1, blank=pending))
    if gaps:
        extra["gaps"] = gaps
    for role, values in padding.items():
        items = [(0, values[0])] if len(set(values)) == 1 else enumerate(values, 1)
        for index, (left, right) in items:
            if left or right:
                extra.setdefault("wideSpaces", []).append(dict(role=role, index=index, left=left, right=right))
    return offsets


def validate_gaps(src, result):
    if isinstance(src.get("edgeSpaces"),list):
        for item in src["edgeSpaces"][:_MAX_BLOCKS]:
            if (isinstance(item,dict) and item.get("role") in ROLES and
                    type(item.get("index")) is int and 1 <= item["index"] <= _MAX_BLOCKS and
                    all(isinstance(item.get(k),str) and re.fullmatch(r"[ \t\u00a0\u3000]{0,80}",item[k])
                        for k in ("start","end"))):
                entry = {k:item[k] for k in ("role","index","start","end")}
                validate_position(item, entry)
                result.setdefault("edgeSpaces",[]).append(entry)
    remaining = _MAX_BLANKS
    for name, limit in (("gaps", _MAX_BLANKS), ("wideSpaces", _MAX_BLOCKS)):
        if not isinstance(src.get(name), list):
            continue
        for item in src[name][:limit]:
            if not isinstance(item, dict):
                continue
            role, index = item.get("role"), item.get("index")
            if type(index) is not int or not 0 <= index <= _MAX_BLOCKS:
                continue
            entry = dict(role=role, index=index)
            validate_position(item, entry)
            if name == "wideSpaces":
                if role not in ROLES or not all(type(item.get(k)) is int and 0 <= item[k] <= 48
                                                for k in ("left", "right")):
                    continue
                entry.update(left=item["left"], right=item["right"])
            else:
                if (not index or role not in (*ROLES, "table", "toc", "end")
                        or not isinstance(item.get("blank"), list) or not remaining):
                    continue
                styles = []
                for blank in item["blank"][:remaining]:
                    if not isinstance(blank,dict):
                        continue
                    style = _validated_style(blank)
                    if "blankRuns" in blank:
                        from .word_sample_variants import _inline
                        runs = _inline({"leading":blank["blankRuns"]}).get("leading")
                        if runs:
                            style["blankRuns"] = runs
                    styles.append(style)
                if not styles:
                    continue
                entry["blank"] = styles
                remaining -= len(styles)
                split = item.get("boundary")
                if type(split) is int and 0 <= split < len(styles):
                    entry["boundary"] = split
            result.setdefault(name, []).append(entry)


def _restore_edges(p, start, end):
    """Complete partial padding without changing any visible text or run styles."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    nodes = [t for run in p.findall(W+"r") for t in run
             if t.tag == W+"tab" or (t.tag == W+"t" and t.text)]
    visible = "".join("\t" if t.tag == W+"tab" else t.text for t in nodes)
    if not visible.strip():
        return
    for leading, edge in ((True, start), (False, end)):
        if not edge:
            continue
        old = visible[:len(visible)-len(visible.lstrip(_SPACES))] if leading else visible[len(visible.rstrip(_SPACES)):]
        if len(old) >= len(edge):
            continue
        if (edge.endswith(old) if leading else edge.startswith(old)):
            extra = edge[:len(edge)-len(old)] if leading else edge[len(old):]
            ref = nodes[0] if leading else nodes[-1]
        elif (edge.startswith(old) if leading else edge.endswith(old)):
            extra = edge[len(old):] if leading else edge[:len(edge)-len(old)]
            ref = next(t for t in (nodes if leading else reversed(nodes)) if t.text and t.text.strip())
            # The old edge can share a text node with the first/last word.
            # Split just its whitespace before inserting a tab in the middle.
            text = ref.text
            trimmed = text.lstrip(_SPACES) if leading else text.rstrip(_SPACES)
            if trimmed != text:
                fragment = OxmlElement("w:t")
                fragment.set(qn("xml:space"), "preserve")
                fragment.text = text[:len(text)-len(trimmed)] if leading else text[len(trimmed):]
                ref.text = trimmed
                if leading:
                    ref.addprevious(fragment)
                else:
                    ref.addnext(fragment)
        else:
            continue
        for part in re.findall(r"\t|[^\t]+", extra):
            child = OxmlElement("w:tab" if part=="\t" else "w:t")
            if part!="\t":
                child.set(qn("xml:space"),"preserve")
                child.text = part
            if not leading:
                ref.addnext(child)
                ref = child
            else:
                ref.addprevious(child)


def _blank(doc, layout, style):
    from .word_sample import apply_run
    p = doc.add_paragraph()
    apply_paragraph(p, "body", layout, fmt=style)
    for space,fmt in style.get("blankRuns",[]):
        apply_run(p.add_run(space),fmt,layout)
    return p


def restore_gaps(doc, blocks, layout):
    """Run after TOC insertion, before the section and page anchors are consumed."""
    profile = layout["sample"]
    resolve = position_resolver(blocks, profile)
    spaces = {resolve(x): x for x in profile.get("wideSpaces", ())}
    edges = {resolve(x): x for x in profile.get("edgeSpaces", ())}
    gaps = {resolve(x): x for x in profile.get("gaps", ())}
    if not spaces and not gaps and not edges:
        return {}
    targets = {}
    for i, (node, key) in enumerate(_positions(blocks)):
        role = key[0]
        padding = spaces.get(key) or spaces.get((role, 0))
        if padding or key in edges:
            edge = edges.get(key, {})
            _restore_edges(node, edge.get("start") or _WIDE*(padding or {}).get("left", 0),
                           edge.get("end") or _WIDE*(padding or {}).get("right", 0))
        gap = gaps.get(key)
        if gap:
            targets[key,len(gap["blank"])] = node
            for j, style in enumerate(gap["blank"]):
                p = _blank(doc, layout, style)
                node.addprevious(p._p)
                targets[key,j] = p._p
                if gap.get("boundary") == j:
                    # The page or section starts with a blank, before its first title.
                    blocks[i] = (p._p, role)
    for i, style in enumerate(gaps.get(("end", 1), {}).get("blank", ())):
        p = _blank(doc, layout, style)
        targets[("end", 1), i] = p._p
    return targets

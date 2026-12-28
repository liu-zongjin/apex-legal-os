"""Rebuild a DOCX contents field from the new document's own headings.

Only style measurements, ranges and layout choices survive recognition. Field
instructions, links, bookmark names, entries and page numbers never do.
"""
from __future__ import annotations

from copy import deepcopy
import re

from .word_sample import HEADINGS, ROLES, W, _val, _validated_style, apply_paragraph, apply_run
from .word_sample_variants import _char

_TITLE = re.compile(r"目[ 　]{0,8}[录錄]|(?:Table of )?Contents", re.I)
_ENTRY = re.compile(r"(?:toc|目录|目錄|contents)([1-9])", re.I)
_FIELD = re.compile(r"^\s*TOC(?=\s|\\|$)", re.I)
_PAGE_SUFFIX = re.compile(r"(?:\t|[.…·]{2,})\s*(?:[0-9]+|[ivxlcdm]+)$", re.I)
_GALLERIES = ("table of contents", "目录", "目錄")


def _fields(children):
    """A complex field may span paragraphs and contain nested page references."""
    stack = []
    for index, child in enumerate(children):
        if child.tag not in (W+"p", W+"sdt"):
            continue
        for item in child.iter(W+"fldSimple", W+"fldChar", W+"instrText"):
            if item.tag == W+"fldSimple":
                code = item.get(W+"instr", "")
                if _FIELD.match(code):
                    yield index, index, code
            elif item.tag == W+"instrText":
                if stack and stack[-1][1] is not None:
                    stack[-1][1].append(item.text or "")
                elif not stack and _FIELD.match(item.text or ""):
                    yield index, index, item.text
            else:
                kind = item.get(W+"fldCharType")
                if kind == "begin":
                    stack.append([index, [], ""])
                elif stack and kind in ("separate", "end"):
                    frame = stack[-1]
                    if frame[1] is not None:
                        frame[2] = "".join(frame[1])
                        frame[1] = None
                    if kind == "end":
                        start, _, code = stack.pop()
                        if _FIELD.match(code):
                            yield start, index, code
    # A broken field must never swallow the remainder of a pleading.
    for start, parts, code in stack:
        code = "".join(parts) if parts else code
        if _FIELD.match(code):
            yield start, start, code


def _page_break(node):
    return any(n.get(W+"type") == "page" for n in node.iter(W+"br"))


def _text(node):
    return "".join((n.text or "") if n.tag == W+"t" else "\t"
                   for run in node.iter(W+"r") for n in run if n.tag in (W+"t", W+"tab")).strip()


def _has_contents(doc):
    """A Word draft may keep its TOC styles or gallery after unlinking the field."""
    body = doc._element.body
    if next(_fields(body), None) is not None:
        return True
    if any(any(n.get(W+"val", "").strip().casefold() in _GALLERIES for n in control.iter(W+"docPartGallery"))
           and _text(control) for control in body.findall(W+"sdt")):
        return True
    entry_ids = {s.get(W+"styleId") for s in doc.styles.element.findall(W+"style")
                 if s.get(W+"type") == "paragraph" and
                 _ENTRY.fullmatch(re.sub(r"\s+", "", _val(s, "name") or s.get(W+"styleId", "")))}
    after_title = False
    for p in body.findall(W+"p"):
        sid = _val(p, "pPr/"+W+"pStyle")
        text = _text(p)
        if not text:
            continue
        if sid and (sid in entry_ids or _ENTRY.fullmatch(sid)):
            return True
        if after_title and _PAGE_SUFFIX.search(text[-80:]):
            return True
        after_title = bool(_TITLE.fullmatch(text))
    return False


def _suffix_styles(p, measure, entry):
    """Resolve the tab and page fonts separately, including inherited run styles."""
    from docx.oxml import OxmlElement

    tab = page = None
    for run in p.iter(W+"r"):
        for child in run:
            if child.tag == W+"tab":
                tab, page = run, None
            elif tab is not None and child.tag == W+"t" and (child.text or "").strip():
                page = run
    if tab is None:
        return {}
    result = {}
    for key, run in (("leader", tab), ("page", page)):
        if run is None:
            continue
        # Reuse the style resolver without retaining any field, text or link.
        probe = OxmlElement("w:p")
        props = p.find(W+"pPr")
        if props is not None:
            probe.append(deepcopy(props))
        r = probe.add_r()
        props = run.find(W+"rPr")
        if props is not None:
            r.append(deepcopy(props))
        r.add_t("1")
        fmt = _char(measure(probe)[1])
        if fmt != entry:
            result[key] = fmt
    return result


def measure_toc(body, measure, warnings, by_id=None):
    children = list(body)
    fields = list(_fields(children))
    rows, titles, found, unstyled = {}, {}, set(), {}
    styles = {sid: re.sub(r"\s+", "", _val(s, "name") or sid) for sid, s in (by_id or {}).items()
              if sid and s.get(W+"type") == "paragraph"}
    through = -1
    for start, end, _ in sorted(fields):
        found.update(range(max(through+1, start), end+1))
        through = max(through, end)
    for i, child in enumerate(children):
        if child.tag not in (W+"p", W+"sdt"):
            continue
        if child.tag == W+"sdt" and any(
                n.get(W+"val", "").strip().casefold() in _GALLERIES
                for n in child.iter(W+"docPartGallery")):
            found.add(i)
        for p in child.iter(W+"p"):
            sid = _val(p, "pPr/"+W+"pStyle") or ""
            if sid and sid not in styles:
                styles[sid] = re.sub(r"\s+", "", measure(p)[2] or sid)
            style = styles.get(sid, "")
            text = _text(p)
            level = _ENTRY.fullmatch(style)
            if level and text:
                found.add(i)
                rows.setdefault(level[1], p)
            elif _TITLE.fullmatch(text) or style.casefold() in ("tocheading", "目录标题", "目錄標題"):
                titles[i] = (text if _TITLE.fullmatch(text) else "目录", p)
            elif text and (i in found or (i-1 in titles or i-1 in found) and
                           _PAGE_SUFFIX.search(text[-80:])):
                # Imported or manually typed entries can have direct formatting
                # instead of TOC styles. Indentation gives their relative depth.
                found.add(i)
                fmt = measure(p)[1]
                indent = fmt.get("leftChars", fmt.get("left", 0)) + fmt.get("firstLine", 0) - fmt.get("hanging", 0)
                unstyled.setdefault(indent, p)
    if not found:
        return {}, set()

    first, last = min(found), max(found)
    title = titles.get(first)
    if first and first-1 in titles:
        first -= 1
        found.add(first)
        title = titles[first]
    code = fields[0][2] if fields else ""
    levels = re.search(r'\\o\s*"?([1-9])\s*-\s*([1-9])', code, re.I)
    low = int(levels[1]) if levels else 1
    for level, indent in enumerate(sorted(unstyled)[:10-low], start=low):
        rows.setdefault(str(level), unstyled[indent])
    high = int(levels[2]) if levels else max(map(int, rows), default=3)
    # Word can store a field without populated results. Measure its native
    # entry styles, including basedOn inheritance, through the same resolver.
    for sid, name in styles.items():
        match = _ENTRY.fullmatch(name)
        if not match or match[1] in rows or not low <= int(match[1]) <= high:
            continue
        from docx.oxml import OxmlElement
        paragraph = OxmlElement("w:p")
        paragraph.get_or_add_pPr().get_or_add_pStyle().val = sid
        rows[match[1]] = paragraph
    toc = {
        "firstLevel": low,
        "levels": high,
        "entries": {k: measure(p)[1] for k, p in rows.items()},
        "afterTitle": any(_text(n) for n in children[:first] if n.tag == W+"p"),
        "breakBefore": False,
        "breakAfter": _page_break(children[last]),
        "noPages": bool(re.search(r"\\n(?=\s*\\|\s*$)", code, re.I)),
    }
    without_pages = re.search(r'\\n\s*"?([1-9])\s*-\s*([1-9])"?(?=\s|\\|$)', code, re.I)
    if without_pages:
        toc["noPageRange"] = [int(n) for n in without_pages.groups()]
    if title:
        toc["title"], toc["heading"] = title[0], measure(title[1])[1]
    for level, row in rows.items():
        if suffix := _suffix_styles(row, measure, _char(toc["entries"][level])):
            toc.setdefault("suffixes", {})[level] = suffix
    if fields:
        start, end, _ = fields[0]
        tail = children[end]
        if end > start and tail.tag == W+"p" and not _text(tail) and not _page_break(tail):
            # Word can put the outer field end on a line of its own. A section
            # break on this line must stay here when the TOC grows or shrinks.
            toc["endMark"] = measure(tail)[1]
            toc["endSection"] = tail.find(f"{W}pPr/{W}sectPr") is not None
    for key, index in (("breakBefore", first-1), ("breakAfter", last+1)):
        if 0 <= index < len(children):
            p = children[index]
            if p.tag == W+"p" and _page_break(p) and not _text(p) and p.find(W+"pPr/"+W+"sectPr") is None:
                found.add(index)
                toc[key] = True
                toc[key+"Style"] = measure(p)[1]
    if len(fields) > 1:
        warnings.append("多个目录合并为一个正文目录。")
    if re.search(r"\\[abctf]\b", code, re.I):
        warnings.append("目录中的自定义筛选改按新文书标题级别生成。")
    warnings.append("目录由新文书标题生成，页码由 Word 更新域后确定。")
    return validated_toc(toc), {children[i] for i in found}


_MAX_COVER = 32
_MAX_LEAD = 8


def _anchor(src):
    if not isinstance(src, dict):
        return
    cover, lead = src.get("cover"), src.get("lead")
    for roles, limit in ((cover, _MAX_COVER), (lead, _MAX_LEAD)):
        if not isinstance(roles, list) or not 1 <= len(roles) <= limit:
            return
        if not all(role in (*ROLES, "table") for role in roles):
            return
    return {"cover":list(cover), "lead":list(lead)}


def capture_anchor(toc, ordered):
    """Store the cover and the beginning of the body as roles only."""
    index = next((i for i, (_, role) in enumerate(ordered) if role == "toc"), 0)
    if not toc or not 1 <= index <= _MAX_COVER or (index == 1 and ordered[0][1] == "title"):
        return
    cover = [role for _, role in ordered[:index]]
    lead = []
    for _, role in ordered[index+1:index+1+_MAX_LEAD]:
        lead.append(role)
        if role in HEADINGS or role == "factsHeading":
            break
    if anchor := _anchor({"cover":cover, "lead":lead}):
        toc["anchor"] = anchor


def toc_anchor(toc, positions):
    """Allow variable-length runs of cover text. Never skip unmatched headings."""
    fallback = int(len(positions) > 1 and toc.get("afterTitle") is True and positions[0][1] == "title")
    anchor = _anchor(toc.get("anchor"))
    if not anchor:
        return fallback
    roles = [role for _, role in positions[:_MAX_COVER+_MAX_LEAD]]
    cover, lead = anchor["cover"], anchor["lead"]
    if roles[:len(cover)+len(lead)] == cover+lead:
        return len(cover)

    def sequence(items):
        # A cover title can be a plain paragraph in the source and a Markdown
        # title in the draft. Keep the rest of the cover's roles in order.
        if len(items) > 1 and items[0] == "body":
            items = ["title", *items[1:]]
        return [role for i, role in enumerate(items)
                if role != "body" or not i or items[i-1] != "body"]

    expected = sequence(cover)
    matches = [i for i in range(1, min(len(roles), _MAX_COVER+1))
               if roles[i:i+len(lead)] == lead and sequence(roles[:i]) == expected]
    return matches[0] if len(matches) == 1 else fallback


def validated_toc(src):
    if not isinstance(src, dict) or type(src.get("levels")) is not int or not 1 <= src["levels"] <= 9:
        return {}
    first = src.get("firstLevel", 1)
    if type(first) is not int or not 1 <= first <= src["levels"]:
        return {}
    result = {"firstLevel": first, "levels": src["levels"], "entries": {}}
    if anchor := _anchor(src.get("anchor")):
        result["anchor"] = anchor
    for key in ("afterTitle", "breakBefore", "breakAfter", "noPages"):
        result[key] = src.get(key) is True
    omit = src.get("noPageRange")
    if (not result["noPages"] and isinstance(omit, list) and len(omit) == 2
            and all(type(n) is int for n in omit) and 1 <= omit[0] <= omit[1] <= 9):
        result["noPageRange"] = list(omit)
    for key in ("breakBeforeStyle", "breakAfterStyle", "endMark"):
        if isinstance(src.get(key), dict):
            result[key] = _validated_style(src[key])
    if "endMark" in result and src.get("endSection") is True:
        result["endSection"] = True
    if isinstance(src.get("title"), str) and _TITLE.fullmatch(src["title"]):
        result["title"] = src["title"]
        if isinstance(src.get("heading"), dict):
            result["heading"] = _validated_style(src["heading"])
    if isinstance(src.get("entries"), dict):
        for n in range(1, 10):
            entry = src["entries"].get(str(n))
            if isinstance(entry, dict):
                result["entries"][str(n)] = _validated_style(entry)
    if isinstance(src.get("suffixes"), dict):
        for level in result["entries"]:
            suffix = src["suffixes"].get(level)
            if isinstance(suffix, dict):
                for key in ("leader", "page"):
                    if isinstance(suffix.get(key), dict):
                        result.setdefault("suffixes", {}).setdefault(level, {})[key] = _char(suffix[key])
    return result


def _marker(p, kind):
    from docx.oxml import OxmlElement
    field = OxmlElement("w:fldChar")
    field.set(W+"fldCharType", kind)
    if kind == "begin":
        field.set(W+"dirty", "true")
    p.add_run()._r.append(field)


def _begin(p, code):
    from docx.oxml import OxmlElement
    _marker(p, "begin")
    field = OxmlElement("w:instrText")
    field.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    field.text = " "+code+" "
    p.add_run()._r.append(field)
    _marker(p, "separate")


def _toc_boundary(runs, *, end_section=False):
    """Offer Word's live TOC and an interoperable linked index.

    Readers without Word 2013 extensions may treat the entire TOC cache as
    static text. Leave PAGEREF outside the optional *outer* field in those
    readers so their own pagination supplies real page numbers.
    """
    from lxml.etree import Element, SubElement
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    block = Element(mc+"AlternateContent", nsmap={
        "w15": "http://schemas.microsoft.com/office/word/2012/wordml"})
    choice = SubElement(block, mc+"Choice", Requires="w15")
    fallback = SubElement(block, mc+"Fallback")
    if end_section:
        # Without the outer field, some readers discard the empty paragraph
        # that carries its section break. Keep the line with an invisible tab.
        marker = SubElement(fallback, W+"r")
        SubElement(SubElement(marker, W+"rPr"), W+"vanish")
        SubElement(marker, W+"tab")
    runs[0]._r.addprevious(block)
    for run in runs:
        choice.append(run._r)


def _entry_style(doc, p, level, run, fmt):
    """Use the generated properties also after Word rebuilds the TOC."""
    from docx.enum.style import WD_STYLE_TYPE
    name = f"TOC {level}"
    style = doc.styles[name] if name in doc.styles else doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH, builtin=True)
    style.base_style = doc.styles.default(WD_STYLE_TYPE.PARAGRAPH)
    for props in (p._p.pPr, run._r.rPr):
        old = style.element.find(props.tag)
        if old is not None:
            style.element.remove(old)
        style.element.append(deepcopy(props))
    if "styleSize" in fmt:
        # Word bases character-based indents on the paragraph style size.
        from docx.shared import Pt
        style.font.size = Pt(fmt["styleSize"]/2)
    return style


def apply_toc(doc, layout, headings, before, prefixes=None, *, refresh=True, heading_label=None, cached_pages=None):
    """Insert a fresh native TOC, with cached new labels and live PAGEREF fields."""
    from docx.oxml import OxmlElement
    toc = validated_toc(layout["sample"].get("toc"))
    if not toc or _has_contents(doc):
        return
    low, high = toc["firstLevel"], toc["levels"]
    rows, seen = [], set()
    for p, n in headings:
        if p._p in seen or not low <= n <= high:
            continue
        label = (heading_label(p.text) if heading_label else p.text).strip()
        if label:
            rows.append((p, n, label))
            seen.add(p._p)
    if not rows:
        return

    bookmarks = list(doc._element.body.iter(W+"bookmarkStart", W+"bookmarkEnd"))
    used = {n.get(W+"id", "").lstrip("+0") for n in bookmarks}
    names = {n.get(W+"name", "").casefold() for n in bookmarks}
    omit = toc.get("noPageRange")
    code = f'TOC \\o "{low}-{high}" \\h \\z \\u'
    if toc["noPages"]:
        code += " \\n"
    elif omit:
        code += f' \\n "{omit[0]}-{omit[1]}"'
    idx = 0
    section = doc.sections[0]
    width = (section.page_width or 0) - (section.left_margin or 0) - (section.right_margin or 0)
    width = max(1, round(width/635))
    first, styles = None, {}
    if toc["breakBefore"] and before.getprevious() is not None:
        first = doc.add_page_break()
        if "breakBeforeStyle" in toc:
            apply_paragraph(first, "body", layout, fmt=toc["breakBeforeStyle"])
        before.addprevious(first._p)
    if toc.get("title"):
        style = None
        if refresh and "TOC Heading" in doc.styles:
            from docx.enum.style import WD_STYLE_TYPE
            style = doc.styles["TOC Heading"]
            style.base_style = doc.styles.default(WD_STYLE_TYPE.PARAGRAPH)
        title = doc.add_paragraph(toc["title"], style=style)
        apply_paragraph(title, "body", layout, fmt=toc.get("heading", {"jc":"center", "b":True}))
        before.addprevious(title._p)
        if first is None:
            first = title

    # With identical source text and structure retain the displayed numbers
    # (including deliberate offsets) until the user updates the index. Never
    # reuse source labels, bookmark names or field instructions.
    cached = (cached_pages and not omit and not toc["noPages"]
              and len(cached_pages) == len(rows))
    for i, (heading, level, label) in enumerate(rows):
        idx += 1
        while str(idx) in used or f"_tocstella{idx}" in names:
            idx += 1
        name = f"_TocStella{idx}"
        start, end = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
        start.set(W+"id", str(idx))
        start.set(W+"name", name)
        end.set(W+"id", str(idx))
        heading._p.insert(int(heading._p.pPr is not None), start)
        heading._p.append(end)

        p = doc.add_paragraph()
        if first is None:
            first = p
        if not i:
            _begin(p, code)
        run = p.add_run((prefixes or {}).get(heading._p, "") + label)
        show_page = not toc["noPages"] and not (omit and omit[0] <= level <= omit[1])
        if show_page:
            leader = p.add_run("\t")
            page_start = len(p.runs)
            _begin(p, "PAGEREF "+name+" \\h")
            if cached:
                field_runs = p.runs[page_start:]
                p.add_run(cached_pages[i])
            _marker(p, "end")
        fmt = dict(toc["entries"].get(str(level), {"left": (level-1)*420}))
        if show_page and not fmt.get("tabs"):
            fmt["tabs"] = [{"val":"right", "pos":width, "leader":"dot"}]
        apply_paragraph(p, "body", layout, fmt=fmt)
        suffix = toc.get("suffixes", {}).get(str(level))
        if suffix and show_page:
            for key, targets in (("leader", [leader]), ("page", p.runs[page_start:])):
                if key in suffix:
                    for target in targets:
                        target._r.remove(target._r.rPr)
                        apply_run(target, suffix[key], layout)
        if level not in styles:
            styles[level] = _entry_style(doc, p, level, run, fmt)
        p.style = styles[level]
        link = OxmlElement("w:hyperlink")
        link.set(W+"anchor", name)
        run._r.addprevious(link)
        link.append(run._r)
        if cached:
            for f in p._p.iter(W+"fldChar"):
                f.attrib.pop(W+"dirty", None)
            # Non-Word readers recalculate PAGEREF on import even when a
            # cached value is present. Expose the value in either branch.
            _toc_boundary(field_runs)
            _toc_boundary(p.runs[-1:])
        if not i:
            _toc_boundary(p.runs[:3])
        before.addprevious(p._p)
    if "endMark" in toc:
        p = doc.add_paragraph()
        apply_paragraph(p, "body", layout, fmt=toc["endMark"])
        before.addprevious(p._p)
    _marker(p, "end")
    _toc_boundary(p.runs[-1:], end_section=toc.get("endSection", False))
    # An isolated page break and pageBreakBefore collapse the following
    # heading's space-before differently in Word-compatible renderers.
    if toc["breakAfter"] and before.tag != W+"sectPr":
        separator = doc.add_page_break()
        if "breakAfterStyle" in toc:
            apply_paragraph(separator, "body", layout, fmt=toc["breakAfterStyle"])
        before.addprevious(separator._p)
    if refresh and not cached:
        settings = doc.settings.element
        update = settings.find(W+"updateFields")
        if update is None:
            update = OxmlElement("w:updateFields")
            settings.insert_element_before(update, "w:compat", "w:rsids")
        update.set(W+"val", "true")
    return first, p

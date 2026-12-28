"""Match page boundaries to structural positions, never sample text or page counts."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy

from .word_sample import GRID, ROLES, W, _geometry, _num, _val, _validated_style, apply_page, apply_paragraph
from .word_sample_furniture import _SLOTS, apply_furniture, detect_printed_pages, measure_furniture, validated_furniture
from .word_sample import COMPAT_FLAGS, LANGUAGES

_MAX_SECTIONS = 24
_STARTS = ("continuous", "nextPage", "oddPage", "evenPage", "nextColumn")


def _page(src):
    page = {}
    if isinstance(src.get("normalFonts"),dict):
        valid = _validated_style(src["normalFonts"])
        page["normalFonts"] = {k:valid[k] for k in ("ascii","hAnsi","eastAsia","cs") if k in valid}
    for key, low, high in (
            ("header",0,31680), ("footer",0,31680), ("gutter",0,31680),
            ("linePitch",0,31680), ("charSpace",-31680,31680), ("columns",1,12),
            ("columnSpace",0,31680), ("tabStop",1,31680), ("normalSize",2,400),
            ("logoOffset",0,720), ("compatibility",11,16), ("logoWidth",100,6804)):
        if type(src.get(key)) is int and low <= src[key] <= high:
            page[key] = src[key]
    for key, allowed in (
            ("grid",GRID), ("orient",("landscape","portrait")), ("start",_STARTS),
            ("eastAsiaLanguage",LANGUAGES),
            ("compression",("compressPunctuation","doNotCompress","compressPunctuationAndJapaneseKana")),
            ("footerNumber",("none","plain")), ("vertical",("top","center","both","bottom"))):
        if src.get(key) in allowed:
            page[key] = src[key]
    for key in ("useLogo","mirror","columnLine","implicitMargins","noPunctuationKerning",*COMPAT_FLAGS):
        if type(src.get(key)) is bool:
            page[key] = src[key]
    furniture = validated_furniture(src.get("furniture"))
    if furniture:
        page["furniture"] = furniture
    return page


def validate_pages(src, result):
    if isinstance(src.get("page"),dict):
        result["page"] = _page(src["page"])
    for key,limit in (("sections",_MAX_SECTIONS-1), ("breaks",100)):
        if not isinstance(src.get(key),list):
            continue
        for item in src[key][:limit]:
            if not isinstance(item,dict) or item.get("role") not in (*ROLES,"toc","table","end"):
                continue
            if type(item.get("index")) is not int or not 1 <= item["index"] <= 2000:
                continue
            entry = dict(role=item["role"], index=item["index"])
            if key == "breaks":
                validate_position(item, entry)
            if isinstance(item.get("separator"),dict):
                entry["separator"] = _validated_style(item["separator"])
            if type(item.get("gapIndex")) is int and 0 <= item["gapIndex"] <= 512:
                entry["gapIndex"] = item["gapIndex"]
            if key == "sections":
                if not isinstance(item.get("page"),dict):
                    continue
                dims, margins = item.get("size"), item.get("margins")
                if not (isinstance(dims,list) and len(dims)==2 and isinstance(margins,list) and len(margins)==4
                        and all(type(n) in (float,int) and 10 <= n <= 50 for n in dims)
                        and all(type(n) in (float,int) and 0 <= n <= 20 for n in margins)):
                    continue
                entry.update(page=_page(item["page"]), size=dims, margins=margins,
                             separate=item.get("separate") is True)
                if item.get("leading") is True:
                    entry["leading"] = True
            result.setdefault(key,[]).append(entry)


def _positions(blocks):
    counts = Counter()
    for node,role in blocks:
        counts[role] += 1
        yield node, (role, counts[role])


def _local_positions(blocks, profile):
    """Keep paragraph-specific spacing and breaks inside their own section."""
    starts = {(s["role"], s["index"]): i for i, s in enumerate(profile.get("sections", ()), 1)}
    if not starts:
        return
    section = 0
    counts = Counter()
    for _, key in _positions(blocks):
        section = max(section, starts.get(key, 0))
        role = key[0]
        counts[section, role] += 1
        yield key, (section, role, counts[section, role])


def validate_position(src, result):
    if (type(src.get("section")) is int and 0 <= src["section"] < _MAX_SECTIONS and
            type(src.get("occurrence")) is int and 1 <= src["occurrence"] <= 2000):
        result.update(section=src["section"], occurrence=src["occurrence"])


def position_resolver(blocks, profile):
    matches = {local: key for key, local in _local_positions(blocks, profile)}
    def resolve(entry):
        if "section" in entry and "occurrence" in entry:
            return matches.get((entry["section"], entry["role"], entry["occurrence"]))
        return entry["role"], entry["index"]
    return resolve


def _page_breaks(paragraph):
    """A leading break belongs to this paragraph even when Word splits the runs."""
    leading = trailing = has_text = False
    for node in paragraph.iter(W+"t", W+"br"):
        if node.tag == W+"t":
            has_text = has_text or bool((node.text or "").strip())
        elif node.get(W+"type") == "page":
            if has_text:
                trailing = True
            else:
                leading = True
    return leading, trailing


def measure_pages(archive, body, rels, settings, measure, warnings, blocks, extra, toc_nodes, offsets):
    """sectPr describes the section *ending* at that paragraph, not the next one."""
    positions = dict(_positions(blocks))
    boundaries = []
    pending, manual = [], []
    seen = False
    for child in body:
        leading = trailing = False
        if child.tag == W+"p" and child not in toc_nodes:
            leading, trailing = _page_breaks(child)
        if child in positions or child.tag == W+"sectPr":
            role, index = positions.get(child, ("end", 1))
            if pending:
                # Even a section made entirely of blank paragraphs can carry a
                # different header, page size or page number restart.
                for section in pending:
                    entry = dict(role=role,index=index)
                    if (len(pending)>1 or role=="end") and section in offsets:
                        entry["gapIndex"] = offsets[section]
                    if not seen:
                        entry["leading"] = True
                    boundaries.append((section,entry))
                pending = []
            elif (manual or leading) and role != "toc":
                for source in manual or [None]:
                    entry = dict(role=role,index=index)
                    if source is not None:
                        entry["separator"] = measure(source)[1]
                        if source in offsets:
                            entry["gapIndex"] = offsets[source]
                    elif role == "end":
                        continue
                    extra.setdefault("breaks",[]).append(entry)
            manual = []
            seen = True
        if child.tag != W+"p":
            continue
        section = child.find(f"{W}pPr/{W}sectPr")
        if section is not None:
            pending.append(section)
        if trailing or (leading and child not in positions):
            if len(manual) < 100:
                manual.append(None if child in positions else child)
    if len(boundaries) >= _MAX_SECTIONS:
        warnings.append("分节过多，仅保留前 24 节的版式。")
    if boundaries:
        warnings.append("分节按目录、标题或正文的出现顺序匹配，成稿结构变化时请核对分页。")
    pages, printed_pages = [], []
    anchor = None
    for section,following in (boundaries+[(body.find(W+"sectPr"),None)])[:_MAX_SECTIONS]:
        page,dims,margins = _geometry(section,warnings)
        if section is not None:
            page.update(start=_val(section,"type"),vertical=_val(section,"vAlign"),
                        charSpace=_num(_val(section,"docGrid","charSpace")),
                        columns=_num(_val(section,"cols","num")),
                        columnSpace=_num(_val(section,"cols","space")),
                        columnLine=_val(section,"cols","sep") in ("true","1","on"))
            if section.find(f"{W}cols/{W}col") is not None:
                warnings.append("不等宽分栏按等宽分栏处理。")
        content = measure_furniture(archive,section,rels,settings,measure,warnings,printed_pages=printed_pages)
        if content:
            page["furniture"] = content
        if anchor:
            extra.setdefault("sections",[]).append(dict(anchor, page=page,size=dims,margins=margins))
        if following:
            mark = section.getparent().getparent()
            following["separate"] = mark not in positions and not (
                mark in toc_nodes and extra.get("toc",{}).get("endSection"))
            if following["separate"]:
                following["separator"] = measure(mark)[1]
        pages.append((page,dims,margins))
        anchor = following

    detect_printed_pages(pages,printed_pages,warnings)
    local = dict(_local_positions(blocks, extra))
    for name in ("breaks", "gaps", "wideSpaces", "edgeSpaces"):
        for entry in extra.get(name, ()):
            key = entry["role"], entry["index"]
            if key in local:
                section, _, occurrence = local[key]
                entry.update(section=section, occurrence=occurrence)
    # Compatibility summary for the previous editor and pleading comparison.
    primary = pages[0][0]
    mirror = settings.find(W+"mirrorMargins")
    if mirror is not None:
        primary["mirror"] = mirror.get(W+"val") not in ("false","0","off")
    primary["useLogo"] = False
    for page,_,_ in pages:
        furniture = page.get("furniture",{})
        for slot,rows in furniture.items():
            if slot.endswith("header"):
                for row in rows:
                    for token in row["runs"]:
                        if "logoWidth" in token:
                            primary["useLogo"] = True
                            primary.setdefault("logoWidth",token["logoWidth"])
    tokens = [token for row in primary.get("furniture",{}).get("footer",[]) for run in row["runs"]
              for token in run.get("inner",{}).get("runs",[run])]
    if not any(t.get("field")=="PAGE" for t in tokens):
        primary["footerNumber"] = "none"
    elif not any(t.get("text","").strip() or t.get("label") for t in tokens):
        primary["footerNumber"] = "plain"
    return pages[0]


def restore_sections(doc, blocks, layout, logo, gap_targets=None):
    """Build all boundaries before assigning header parts, so inheritance is explicit."""
    from docx.oxml import OxmlElement
    from docx.shared import Cm

    profile = layout["sample"]
    body = doc._element.body
    targets = {key:node for node,key in _positions(blocks)}
    targets[("end", 1)] = body.sectPr
    resolve = position_resolver(blocks, profile)

    def target(entry):
        key = resolve(entry)
        return (gap_targets or {}).get((key,entry.get("gapIndex")),targets.get(key))

    for entry in profile.get("breaks",[]):
        node = target(entry)
        if node is not None and "separator" in entry:
            # An authored break occupies its own line, which can move to the
            # next page when a cover already fills the available text area.
            paragraph = doc.add_page_break()
            apply_paragraph(paragraph,"body",layout,fmt=entry["separator"])
            node.addprevious(paragraph._p)
        elif node is not None and node.tag == W+"p":
            node.get_or_add_pPr().get_or_add_pageBreakBefore().val = True
    pages = [profile.get("page",{})]
    order = {p:i for i,p in enumerate(body)}
    last, previous_key = -1, None
    inherited = {}
    for entry in profile.get("sections",[]):
        key = (entry["role"],entry["index"])
        node = target(entry)
        position = order.get(node, -1)
        page = entry["page"]
        furniture = page.get("furniture", {})
        # A dropped chapter may have broken the link to a former header/footer.
        # Carry only its explicit part definitions, including empty overrides.
        if position < last or position < 0 or (position == last and not (
                entry["separate"] and "gapIndex" in entry and previous_key == key)):
            inherited.update((k, furniture[k]) for k in _SLOTS if k in furniture)
            continue
        if inherited:
            page = dict(page, furniture={**inherited, **furniture})
            inherited.clear()
        if position == 0 and last == -1 and not entry.get("leading"):
            # The new text starts directly in this chapter; no empty cover.
            earlier = pages.pop()
            linked = {k: v for k, v in earlier.get("furniture", {}).items() if k in _SLOTS}
            settings = {k: earlier[k] for k in (*COMPAT_FLAGS, "tabStop", "mirror", "compression", "noPunctuationKerning", "compatibility")
                        if k in earlier}
            page = dict({**settings, **page}, furniture={**linked, **page.get("furniture", {})})
        else:
            previous = node.getprevious()
            if entry["separate"] or previous is None or previous.tag != W+"p":
                previous = OxmlElement("w:p")
                node.addprevious(previous)
                if "separator" in entry:
                    from docx.text.paragraph import Paragraph
                    apply_paragraph(Paragraph(previous, doc._body),"body",layout,fmt=entry["separator"])
            previous.get_or_add_pPr().append(deepcopy(body.sectPr))
        last, previous_key = position, key
        section = doc.sections[-1]
        section.page_width,section.page_height = map(Cm,entry["size"])
        for name,value in zip(("top","bottom","left","right"),entry["margins"]):
            setattr(section,name+"_margin",Cm(value))
        pages.append(page)
    for section,page in zip(doc.sections,pages):
        apply_page(doc,section,{"page":page})
        apply_furniture(doc,section,page.get("furniture",{}),layout,logo)
    # Artwork uses the exact surviving slot definitions. The list positions
    # can change when a chapter (including an inheritance boundary) disappears.
    return pages

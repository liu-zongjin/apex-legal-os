"""Rebuild native Word footnotes from explicit, paired Markdown in a new draft."""
from __future__ import annotations

from copy import deepcopy
import re

from .word_sample import W, _validated_style, _xml, apply_paragraph, apply_run
from .word_sample_variants import _char, _inline, measure_inline, restore_inline


_REF = re.compile(r"\[\^([1-9][0-9]{0,3})\]")
_DEFINITION = re.compile(r" {0,3}" + _REF.pattern + r":[ \t]+(\S.*)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_LINK = re.compile(r"\[[^\[\]\n]*\]\([^)\n]*\)")
_SEPARATORS = ("separator", "continuationSeparator")
_BODY = ("body", "basis", "conclusion", "request", "requestNote")


def validate_notes(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("paragraph"), dict):
        return {}
    result = {"paragraph": _validated_style(raw["paragraph"])}
    for key in _SEPARATORS:
        if isinstance(raw.get(key), dict):
            result[key] = _validated_style(raw[key])
    for key in ("reference", "marker"):
        if isinstance(raw.get(key), dict):
            result[key] = _char(raw[key])
    if raw.get("namedMarker") is True and result.get("marker", {}).get("vertAlign") == "superscript":
        result["namedMarker"] = True
    if isinstance(raw.get("prefix"), str) and re.fullmatch(r"[ \t　]{0,8}", raw["prefix"]):
        result["prefix"] = raw["prefix"]
    count = raw.get("count")
    if type(count) is int and 1 <= count <= 128 and isinstance(raw.get("inline"), dict):
        budget = 512
        for index in range(1, count+1):
            item = _inline(raw["inline"].get(str(index)))
            leading = item.get("leading", [])
            if sum(len(text) for text, _ in leading) > 8:
                item.pop("leading")
            if not item.get("spans") and not item.get("leading"):
                continue
            budget -= sum(len(item.get(k, [])) for k in ("spans", "palette", "leading"))
            if budget < 0:
                break
            result["count"] = count
            result.setdefault("inline", {})[str(index)] = {
                k: item[k] for k in ("spans", "palette", "leading") if k in item}
    return result


def _marker_style(p, run, measure):
    """Resolve the marker's own style using a synthetic, visible character."""
    from docx.oxml import OxmlElement

    probe = OxmlElement("w:p")
    props = p.find(W+"pPr")
    if props is not None:
        probe.append(deepcopy(props))
    r = probe.add_r()
    props = run.find(W+"rPr") if run is not None else None
    if props is not None:
        r.append(deepcopy(props))
    r.add_t("1")
    return _char(measure(probe)[1])


def measure_notes(archive, measure):
    """Only formatting and short whitespace survive. Ignore unreferenced notes."""
    if "word/footnotes.xml" not in archive.namelist():
        return {}
    body = _xml(archive, "word/document.xml").find(W+"body")
    if body is None:
        return {}
    refs = {r.get(W+"id"): r for r in body.iter(W+"footnoteReference")
            if r.get(W+"id") and r.get(W+"customMarkFollows") not in ("1", "true", "on")}
    if not refs:
        return {}
    order = {key: str(i) for i, key in enumerate(refs, 1)}
    info = {}
    for note in _xml(archive, "word/footnotes.xml").findall(W+"footnote"):
        kind = note.get(W+"type", "normal")
        p = note.find(W+"p")
        if p is None:
            continue
        if kind in _SEPARATORS:
            info[kind] = measure(p)[1]
            continue
        ref = refs.get(note.get(W+"id"))
        if kind != "normal" or ref is None:
            continue
        if len(order) > 128 and "paragraph" in info:
            continue
        fragments = []
        text, paragraph, *_ = measure(p, fragments)
        inline = measure_inline(fragments, p)
        if len(order) <= 128 and (inline.get("leading") or len(inline.get("palette", [])) > 1):
            info["count"] = len(order)
            info.setdefault("inline", {})[order[note.get(W+"id")]] = inline
        if "paragraph" in info:
            continue
        info["paragraph"] = paragraph
        # The automatic marker is sized against the paragraph style, even
        # when all the note text has its own direct point size.
        if p.find(f"{W}pPr/{W}pStyle") is not None:
            size = _marker_style(p, None, measure).get("sz")
            if size:
                paragraph["styleSize"] = size
        info["prefix"] = text[:len(text)-len(text.lstrip(" \t　"))]
        marker = p.find(f".//{W}footnoteRef")
        if marker is not None:
            info["marker"] = _marker_style(p, marker.getparent(), measure)
            if marker.getparent().find(f"{W}rPr/{W}rStyle") is not None:
                info["namedMarker"] = True
        parent = next(ref.iterancestors(W+"p"), None)
        if parent is not None:
            info["reference"] = _marker_style(parent, ref.getparent(), measure)
    return validate_notes(info)


def fenced_lines(lines):
    """Keep markers in literal examples out of the document's structural plan."""
    fence = ""
    for i,raw in enumerate(lines):
        delimiter = _FENCE.match(raw.rstrip("\r\n"))
        if delimiter:
            token, rest = delimiter.groups()
            if not fence:
                fence = token
            elif token.startswith(fence) and not rest.strip():
                fence = ""
        if fence or delimiter:
            yield i


def split_notes(answer):
    """Accept consecutive one-to-one references and single-line definitions only."""
    if "[^" not in answer:
        return answer, {}
    lines = answer.splitlines(keepends=True)
    refs, definitions, kept = [], {}, []
    literal = set(fenced_lines(lines))
    for i, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
        if "[^" not in line:
            kept.append(raw)
            continue
        # A final table row can begin with a valid-looking definition. Check
        # before extracting definitions so no cells disappear from the table.
        if i in literal or line.startswith(("    ", "\t")) or "|" in line:
            return answer, {}
        definition = _DEFINITION.fullmatch(line)
        if definition:
            key, text = definition.groups()
            if key in definitions or "[^" in text:
                return answer, {}
            # A continuation paragraph would be detached by single-line parsing.
            if i+1 < len(lines) and lines[i+1].strip() and not _DEFINITION.fullmatch(lines[i+1].rstrip("\r\n")):
                return answer, {}
            following = i+1
            while following < len(lines) and not lines[following].strip():
                following += 1
            if following < len(lines) and lines[following].startswith(("    ", "\t")):
                return answer, {}
            definitions[key] = text
            continue
        # Mark valid tokens temporarily to distinguish adjacent footnotes from
        # reference-style links. Only the untouched original line is exported.
        bare = _REF.sub("\x00", line)
        if ("`" in line or re.match(r"^\s*(?:[#>]|[-*+•]\s|目\s*录|\[TOC\])", line, re.I)
                or any("\x00" in link[0] for link in _LINK.finditer(bare))
                or re.search(r"[\\!\]]\x00|\x00\s*[:：(]", bare)
                or "[^" in bare or not bare.replace("\x00", "").strip()):
            return answer, {}
        refs.extend(_REF.findall(line))
        kept.append(raw)
    # Native numbering follows reading order. Never change a sparse, repeated
    # or deliberately out-of-order user label into a different number.
    if (not refs or set(refs) != set(definitions)
            or any(key != str(n) for n, key in enumerate(refs, 1))):
        return answer, {}
    return "".join(kept).rstrip("\r\n"), {key: definitions[key] for key in refs}


def include_note_spans(text, fmt):
    """Extend measured run boundaries just enough to keep each reference whole."""
    inline = fmt.get("_inline")
    matches = list(_REF.finditer(text))
    if not inline or not matches:
        return fmt
    bare_length = len(text) - sum(m.end() - m.start() for m in matches)
    adjusted = dict(inline)
    for key in ("spans", "locales"):
        spans = inline.get(key)
        if not spans or sum(n for n, _ in spans) != bare_length:
            continue
        offsets = []
        end = cursor = 0
        for i, (length, value) in enumerate(spans):
            end += length
            while cursor < len(matches) and (matches[cursor].start() < end or i == len(spans)-1):
                extra = matches[cursor].end() - matches[cursor].start()
                length += extra
                end += extra
                cursor += 1
            offsets.append([length, value])
        adjusted[key] = offsets
    return dict(fmt, _inline=adjusted)


def _targets(blocks):
    """Plan all edits before touching any run. Never rewrite a field or a link."""
    targets = []
    for p, role in blocks:
        if role == "table" or "[^" not in p.text:
            continue
        if role not in _BODY:
            return []
        found = []
        for run in p.runs:
            ids = _REF.findall(run.text)
            if not ids:
                continue
            if any(n.tag not in (W+"rPr", W+"t", W+"tab", W+"br") for n in run._r):
                return []
            if any(n.get(W+"type") for n in run._r.findall(W+"br")):
                return []
            found.extend(ids)
            targets.append((p, run))
        if found != _REF.findall(p.text):
            return []
    return targets


def _insert_references(targets, fmt, layout):
    from docx.oxml import OxmlElement

    for paragraph, old in targets:
        original = old._r
        for index, piece in enumerate(_REF.split(old.text)):
            if not piece:
                continue
            if index % 2:
                run = paragraph.add_run()
                apply_run(run, fmt, layout)
                ref = OxmlElement("w:footnoteReference")
                ref.set(W+"id", piece)
                run._r.append(ref)
            else:
                run = paragraph.add_run(piece)
                if original.rPr is not None:
                    run._r.insert(0, deepcopy(original.rPr))
            original.addprevious(run._r)
        paragraph._p.remove(original)


def _note_style(doc, fmt, layout):
    """Word-compatible readers size the automatic number from the paragraph style."""
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml import OxmlElement
    from docx.text.paragraph import Paragraph

    name = "Footnote Text"
    style = doc.styles[name] if name in doc.styles else doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH, builtin=True)
    style.base_style = doc.styles.default(WD_STYLE_TYPE.PARAGRAPH)
    p = Paragraph(OxmlElement("w:p"), doc._body)
    run = p.add_run()
    apply_paragraph(p, "body", layout, fmt=dict(fmt, sz=fmt.get("styleSize", fmt["sz"])))
    for props in (p._p.pPr, run._r.rPr):
        old = style.element.find(props.tag)
        if old is not None:
            style.element.remove(old)
        style.element.append(props)
    return style


def _marker_style_definition(doc):
    """Readers use this built-in character style for automatic superscripts."""
    from docx.enum.style import WD_STYLE_TYPE

    name = "Footnote Reference"
    if name in doc.styles:
        return doc.styles[name]
    style = doc.styles.add_style(name, WD_STYLE_TYPE.CHARACTER, builtin=True)
    style.base_style = doc.styles.default(WD_STYLE_TYPE.CHARACTER)
    style.font.superscript = True
    return style


def apply_notes(doc, blocks, layout, notes):
    """False requests a complete rerender of the original, unsplit answer."""
    from docx.opc.constants import CONTENT_TYPE, RELATIONSHIP_TYPE
    from docx.opc.packuri import PackURI
    from docx.opc.part import XmlPart
    from docx.oxml import OxmlElement
    from docx.text.paragraph import Paragraph

    if not notes:
        return True
    targets = _targets(blocks)
    refs = [key for _, run in targets for key in _REF.findall(run.text)]
    if refs != list(notes) or any(key != str(i) for i, key in enumerate(refs, 1)):
        return False
    if any(rel.reltype == RELATIONSHIP_TYPE.FOOTNOTES for rel in doc.part.rels.values()):
        return False
    fmt = validate_notes(layout.get("sample", {}).get("notes"))
    text_fmt = {"sz": 21, **fmt.get("paragraph", {})}
    marker = {"vertAlign": "superscript", **fmt.get("marker", {})}
    reference = {"vertAlign": "superscript", **fmt.get("reference", {})}
    root = OxmlElement("w:footnotes")
    props = OxmlElement("w:footnotePr")
    position = OxmlElement("w:pos")
    position.set(W+"val", "pageBottom")
    props.append(position)

    def paragraph(key, kind=None):
        note = OxmlElement("w:footnote")
        note.set(W+"id", key)
        if kind:
            note.set(W+"type", kind)
        root.append(note)
        element = OxmlElement("w:p")
        note.append(element)
        return Paragraph(element, doc._body)

    for key, kind in zip(("-1", "0"), _SEPARATORS):
        setting = OxmlElement("w:footnote")
        setting.set(W+"id", key)
        props.append(setting)
        p = paragraph(key, kind)
        p.add_run()._r.append(OxmlElement("w:"+kind))
        apply_paragraph(p, "body", layout, fmt=fmt.get(kind, {"line": 240, "lineRule": "auto"}))
    style = _note_style(doc, text_fmt, layout)
    number_style = _marker_style_definition(doc) if fmt.get("namedMarker") else None
    for key, text in notes.items():
        p = paragraph(key)
        p.style = style
        first = p.add_run(text)
        apply_paragraph(p, "body", layout, fmt=text_fmt)
        inline = fmt.get("inline", {}).get(key) if fmt.get("count") == len(notes) else None
        if inline:
            # restore_inline checks matching lengths for text spans. The
            # standalone gap after the number has independent font metrics.
            restore_inline(p, {"_inline": inline}, "body", layout)
        if not inline or not inline.get("leading"):
            first.text = fmt.get("prefix", " ") + first.text
        number = p.add_run(style=number_style)
        number._r.append(OxmlElement("w:footnoteRef"))
        apply_run(number, marker, layout)
        p.runs[0]._r.addprevious(number._r)
    part = XmlPart(PackURI("/word/footnotes.xml"), CONTENT_TYPE.WML_FOOTNOTES, root, doc.part.package)
    doc.part.relate_to(part, RELATIONSHIP_TYPE.FOOTNOTES)
    settings = doc.settings.element
    old = settings.find(W+"footnotePr")
    if old is not None:
        settings.remove(old)
    settings.insert_element_before(props, "w:endnotePr", "w:compat", "w:rsids")
    _insert_references(targets, reference, layout)
    return True

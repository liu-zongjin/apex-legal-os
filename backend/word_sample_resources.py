"""Local adjuncts to the anonymous Word style profile.

Only the local renderer can resolve these. Neither raw packages, body text nor
field instructions are persisted. Content-bound items must never follow a
layout into a different draft, even one with identical text lengths.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
import re
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException

from .word_sample import W, _final_view, _xml
from .word_sample_toc import _text

_PREFIX = "word_layout_resources."
_MAX_ITEM = 24 * 1024 * 1024


class PendingResources:
    """Short-lived recognition results, scoped to one local router."""
    def __init__(self):
        self._items = OrderedDict()
        self._lock = Lock()

    def _expire(self):
        while self._items and next(iter(self._items.values()))[0] <= monotonic():
            self._items.popitem(last=False)

    def stage(self, resources):
        data = json.dumps(resources, separators=(",", ":"), ensure_ascii=False).encode()
        if len(data) > _MAX_ITEM:
            raise HTTPException(413, "范本图文过大，请压缩图片后再上传。")
        key = uuid4().hex
        with self._lock:
            self._expire()
            while len(self._items) >= 32 or sum(len(v) for _, _, v in self._items.values()) + len(data) > 2*_MAX_ITEM:
                self._items.popitem(last=False)
            self._items[key] = (monotonic() + 1800, resources["revision"], data)
        return key

    def read(self, token):
        with self._lock:
            self._expire()
            if not isinstance(token, str) or token not in self._items:
                raise HTTPException(409, "范本识别结果已过期，请重新选择原文件。")
            _, revision, data = self._items[token]
            return revision, data.decode()

    def discard(self, revision):
        if not revision:
            return
        with self._lock:
            for key, (_, existing, _) in list(self._items.items()):
                if existing == revision:
                    del self._items[key]


def save_resources(conn, layout_id, data, now):
    key = _PREFIX + layout_id
    if data is None:
        conn.execute("DELETE FROM app_preferences WHERE preference_key=?", (key,))
    else:
        conn.execute("""INSERT OR REPLACE INTO app_preferences (preference_key,value_json,updated_at)
                        VALUES (?,?,?)""", (key, data, now))


def load_resources(get_db, preset):
    if not preset.get("template_revision"):
        return
    with closing(get_db()) as conn:
        row = conn.execute("SELECT value_json FROM app_preferences WHERE preference_key=?",
                           (_PREFIX + preset["id"],)).fetchone()
    if row:
        data = json.loads(row["value_json"])
        # A concurrent re-recognition can replace a card between the two reads.
        if data.get("revision") == preset["template_revision"]:
            preset["_resources"] = data
            return
    raise HTTPException(409, "范本资源已变更或缺失，请刷新版式列表，必要时重新识别。")


def layout_signature(layout):
    # Naming or reassigning the preset does not affect pagination.
    values = {key: value for key, value in layout.items() if key not in (
        "name", "description", "document_type", "id", "_resources", "template_revision")}
    return sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _signature(nodes):
    """Hash effective paragraph and cell text in reading order, before TOC insertion."""
    result = sha256()
    for node in nodes:
        if node.tag == W+"p":
            value = _text(node)
            if not value:
                continue
        elif node.tag == W+"tbl":
            value = [[[_text(p) for p in cell.findall(W+"p") if _text(p)]
                      for cell in row.findall(W+"tc")] for row in node.findall(W+"tr")]
        else:
            continue
        result.update(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())
        result.update(b"\0")
    return result.hexdigest()


def _context_key(revision, text, left, right):
    """Fingerprint the unchanged context, never the replacement or any individual label."""
    value = revision + "\0" + text[:left] + "\0" + text[len(text)-right:]
    return sha256(value.encode()).hexdigest()


def capture_context(resources, position, text, spans):
    """Local only. Bound both the number of candidates and the work per paragraph."""
    if not spans or not 24<=len(text)<=4096 or sum(n for n,_ in spans)!=len(text):
        return
    if len(resources.get("contexts",{}))>=256:
        return
    options = []
    left = 0
    for index,(length,_) in enumerate(spans):
        right = len(text)-left-length
        if length>=8 and left+right>=16:
            options.append((index,left,right))
        left += length
    if options:
        resources.setdefault("contexts",{})[str(position)] = [
            [index,left,right,_context_key(resources["revision"],text,left,right)]
            for index,left,right in sorted(options,key=lambda x:x[1]+x[2])[:16]]


def resized_span(resources, position, text, spans):
    """Preserve a mixed paragraph only when one changed run is identifiable."""
    options = resources.get("contexts",{}).get(str(position))
    if not options or len(text)>4096:
        return
    matches = []
    total = sum(n for n,_ in spans)
    for index,left,right,key in options:
        if index>=len(spans) or left+right>=len(text) or total-spans[index][0]!=left+right:
            continue
        if sum(n for n,_ in spans[:index])!=left:
            continue
        if key==_context_key(resources["revision"],text,left,right):
            matches.append(index)
    if len(matches)==1:
        return matches[0]


def _capture_footnotes(archive, nodes):
    if "word/footnotes.xml" not in archive.namelist():
        return []
    texts = {}
    for note in _xml(archive, "word/footnotes.xml").findall(W+"footnote"):
        if note.get(W+"type", "normal") != "normal" or len(note.findall(W+"p")) != 1:
            continue
        text = _text(note)
        if text and len(text) <= 8192:
            texts[note.get(W+"id")] = text
    result = []
    for index, p in enumerate(n for n in nodes if n.tag == W+"p" and _text(n)):
        if p.find(".//"+W+"footnoteReference") is None:
            continue
        offset = 0
        for run in p.iter(W+"r"):
            for child in run:
                if child.tag == W+"footnoteReference":
                    text = texts.get(child.get(W+"id"))
                    if (not text or child.get(W+"customMarkFollows") in ("1","true","on")
                            or len(result) >= 128):
                        return []
                    result.append([index, offset, text])
                elif child.tag in (W+"t", W+"tab"):
                    part = (child.text or "") if child.tag == W+"t" else "\t"
                    offset += len(part if offset else part.lstrip())
    return result


def capture(archive, body, skip, data):
    from docx import Document
    from .word_sample_artwork import capture as capture_art

    nodes = [n for n in body if n not in skip]
    resources = {"revision": uuid4().hex, "signature": _signature(nodes)}
    if skip:
        pages = []
        for n in body:
            if n not in skip:
                continue
            for p in n.iter(W+"p"):
                match = re.search(r"\t\s*([0-9]{1,6}|[ivxlcdmIVXLCDM]{1,12})$", _text(p))
                if match:
                    pages.append(match[1])
        if pages:
            resources["pages"] = pages
    if next(body.iter(W+"footnoteReference"), None) is not None:
        resources["footnotes"] = _capture_footnotes(archive, nodes)
    # Avoid reading a second OPC graph when there are no parts to import.
    if any(next(body.iter(W+t), None) is not None for t in
           ("headerReference", "footerReference", "drawing", "pict")):
        try:
            source = Document(BytesIO(data))
            _final_view(source._element.body)
            resources["artwork"] = capture_art(source)
        except (KeyError, AttributeError, IndexError, ValueError, RecursionError):
            # Broken optional package relationships should not discard readable
            # paragraphs or make us trust malformed drawing parts.
            resources["artwork_skipped"] = True
    return resources


def _restore_footnotes(doc, layout, blocks, saved):
    """Insert only into exact, plain text positions. Explicit new notes take priority."""
    from .word_sample_notes import apply_notes
    paragraphs = [p for p, role in blocks if role != "table" and p.text.strip()]
    if any("[^" in p.text for p in paragraphs):
        return
    edits = []
    notes = {}
    for index, offset, text in saved:
        if index >= len(paragraphs):
            return
        p = paragraphs[index]
        pos = offset + len(p.text) - len(p.text.lstrip())
        for run in p.runs:
            if pos <= len(run.text) and run.text:
                if any(c.tag not in (W+"rPr", W+"t", W+"tab") for c in run._r):
                    return
                key = str(len(notes)+1)
                notes[key] = text
                edits.append((run, pos, "[^"+key+"]"))
                break
            pos -= len(run.text)
        else:
            return
    for run, pos, mark in reversed(edits):
        run.text = run.text[:pos] + mark + run.text[pos:]
    if not apply_notes(doc, blocks, layout, notes):
        for run, _, mark in edits:
            run.text = run.text.replace(mark, "", 1)


def capture_boxes(body, fonts, resources):
    """Keep font choices only for tables with an unambiguous sequence of boxes."""
    for i,table in enumerate(body.findall(W+"tbl")[:32]):
        marks = [t for t in table.iter(W+"t") if "☐" in (t.text or "") or "☑" in (t.text or "")]
        if marks and all(t in fonts for t in marks):
            resources.setdefault("boxFonts",{})[str(i)] = [fonts[t] for t in marks]


def _render_boxes(doc, hints):
    """Use only the new draft's explicit checkbox values. Leave unmatched Unicode intact."""
    from docx.oxml import OxmlElement
    from .file_text import BOX_FONTS
    for i,table in enumerate(doc.tables[:32]):
        fonts = hints.get(str(i))
        if not fonts or any(font not in BOX_FONTS for font in fonts):
            continue
        texts = [t for t in table._tbl.iter(W+"t") if "☐" in (t.text or "") or "☑" in (t.text or "")]
        if sum(t.text.count("☐")+t.text.count("☑") for t in texts)!=len(fonts):
            continue
        sequence = iter(fonts)
        for t in texts:
            for part in re.split("([☐☑])",t.text):
                if not part:
                    continue
                if part in ("☐","☑"):
                    font = next(sequence)
                    node = OxmlElement("w:sym")
                    node.set(W+"font",font)
                    node.set(W+"char","00"+BOX_FONTS[font][int(part=="☑")])
                else:
                    node = OxmlElement("w:t")
                    node.text = part
                    if part.strip()!=part:
                        node.set("{http://www.w3.org/XML/1998/namespace}space","preserve")
                t.addprevious(node)
            t.getparent().remove(t)


def bind(doc, layout, blocks):
    """Called after all draft content has been written and before adding the index."""
    resources = layout.get("_resources", {})
    same = bool(resources) and _signature(doc._element.body) == resources.get("signature")
    if resources.get("numberedCells"):
        from .word_sample_numbering import apply_cell_lists
        apply_cell_lists(doc,resources["numberedCells"])
    if resources.get("boxFonts"):
        _render_boxes(doc,resources["boxFonts"])
    if same and resources.get("footnotes"):
        _restore_footnotes(doc, layout, blocks, resources["footnotes"])
    return same

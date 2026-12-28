"""Local Word source and independent reader/confirmed projections for articles."""
from __future__ import annotations

import base64
import hashlib
import html
import io
import re
import uuid
from zipfile import ZipFile

from fastapi import HTTPException
from lxml import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
BODY = "word/document.xml"
LIMIT = 32 * 1024 * 1024


def parse_xml(raw):
    root = ET.fromstring(raw, ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    if root.getroottree().docinfo.doctype:
        raise ValueError("不支持带文档类型定义的 XML")
    return root


def checked(data):
    """Check package limits before loading the XML. Never dereference relationships."""
    if not data or len(data) > LIMIT:
        raise ValueError("文档过大或为空")
    with ZipFile(io.BytesIO(data)) as z:
        entries = z.infolist()
        names = {x.filename.lower() for x in entries}
        if (len(entries) > 3000 or len(entries) != len(names)
                or sum(x.file_size for x in entries) > 128 * 1024**2
                or not {BODY, "[content_types].xml"}.issubset(names)):
            raise ValueError("文件结构无效")
        for x in entries:
            path = x.filename.lower().replace("\\", "/")
            if (x.flag_bits & 1 or path.startswith("/") or ".." in path.split("/")
                    or path.endswith("vbaproject.bin") or "/embeddings/" in path or "/activex/" in path
                    or (path.endswith((".xml", ".rels")) and x.file_size > 16 * 1024**2)):
                raise ValueError("不支持此嵌入对象或压缩包")
        if b"macroenabled" in z.read("[Content_Types].xml").lower():
            raise ValueError("不支持宏")
        root = parse_xml(z.read(BODY))
        if root.tag != W+"document" or root.find(W+"body") is None:
            raise ValueError("没有正文")
        return root


def editable_import(data):
    # A format outside the editor's supported subset can still use the legacy reader.
    try:
        root = checked(data)
    except Exception:
        return None
    return data, root


def projections(root):
    """Project tracked changes without mutating the native document or including comments."""
    body = root.find(W+"body")
    pending = False

    def render(latest):
        def inline(n):
            nonlocal pending
            tag = n.tag
            if tag in (W+"ins", W+"moveTo", W+"del", W+"moveFrom"):
                pending = True
                if latest != (tag in (W+"ins", W+"moveTo")):
                    return ""
            if tag in (W+"t", W+"delText"):
                return html.escape(n.text or "")
            if tag in (W+"br", W+"cr"):
                return "<br>"
            if tag == W+"tab":
                return "　"
            if tag in (W+"pPr", W+"rPr", W+"drawing", W+"pict", W+"object"):
                return ""
            text = "".join(inline(child) for child in n)
            if tag == W+"r":
                for prop, name in (("b", "strong"), ("i", "em"), ("u", "u"), ("strike", "s")):
                    style = n.find(W+"rPr/"+W+prop)
                    if style is not None and style.get(W+"val") not in ("false", "0", "none", "off"):
                        text = f"<{name}>{text}</{name}>"
            if tag == W+"p":
                style = n.find(W+"pPr/"+W+"pStyle")
                kind = style.get(W+"val", "") if style is not None else ""
                level = re.fullmatch(r"(?:heading|标题)\s*([1-6])", kind, re.I)
                el = "h"+level[1] if level else "p"
                return f"<{el}>{text or '<br>'}</{el}>"
            for part, el in (("tbl", "table"), ("tr", "tr"), ("tc", "td")):
                if tag == W+part:
                    return f"<{el}>{text}</{el}>"
            return text
        return inline(body) or "<p><br></p>"

    reading = render(True)
    return (render(False) if pending else reading), reading, pending


def signature(content):
    return hashlib.sha256((content or "").encode()).hexdigest()


def current(conn, article_id, content, *, include_package=False):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='article_word_documents'").fetchone():
        return None
    columns = "revision,reading_html,native" + (",docx" if include_package else "")
    return conn.execute(
        f"SELECT {columns} FROM article_word_documents WHERE article_id=? AND content_hash=?",
        (article_id, signature(content))).fetchone()


def store(conn, article_id, data, content, reading, native):
    conn.execute("""CREATE TABLE IF NOT EXISTS article_word_documents(
        article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
        docx BLOB NOT NULL, content_hash TEXT NOT NULL, revision TEXT NOT NULL,
        reading_html TEXT, native INTEGER NOT NULL)""")
    # Keep one immutable source. Materialize a second BLOB only on the
    # first actual edit. Both tables follow the article into the recycle bin.
    conn.execute("""CREATE TABLE IF NOT EXISTS article_word_originals(
        article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
        docx BLOB NOT NULL, revision TEXT NOT NULL)""")
    conn.execute("""INSERT OR IGNORE INTO article_word_originals(article_id,docx,revision)
        SELECT article_id,docx,revision FROM article_word_documents
        WHERE article_id=? AND NOT EXISTS(SELECT 1 FROM article_word_originals WHERE article_id=?)
        AND docx<>?""", (article_id, article_id, data))
    revision = uuid.uuid4().hex
    conn.execute("""INSERT INTO article_word_documents VALUES(?,?,?,?,?,?)
        ON CONFLICT(article_id) DO UPDATE SET docx=excluded.docx,content_hash=excluded.content_hash,
        revision=excluded.revision,reading_html=excluded.reading_html,native=excluded.native""",
        (article_id, data, signature(content), revision, reading if reading != content else None, int(native)))
    return revision


def prepare(body):
    encoded = body.get("word_package")
    if encoded is None:
        return None
    if not isinstance(encoded, str) or len(encoded) > (LIMIT+2)//3*4:
        raise HTTPException(413, "Word 文档不能超过 32 MiB")
    try:
        raw = base64.b64decode(encoded, validate=True)
        root = checked(raw)
        return raw, projections(root)
    except Exception as exc:
        raise HTTPException(422, "Word 文件无效、已加密或含不支持的对象，原稿未改动") from exc


def layout(conn, article_id, content):
    row = current(conn, article_id, content, include_package=True)
    if row is None:
        return {}
    return {"word_package": base64.b64encode(row["docx"]).decode(),
            "word_revision": row["revision"], "word_native": bool(row["native"]),
            "pending_changes": row["reading_html"] is not None}

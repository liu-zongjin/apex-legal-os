"""Read-only preview of a single task-generated Word file. Never run a supplied command."""
from __future__ import annotations

import hashlib
from io import BytesIO
import os
from pathlib import Path
import posixpath
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from fastapi import HTTPException
from lxml import etree as ET
from PIL import Image

from . import codex_modes
from .pleading_files import checked_package, W
from .workbuddy_tasks import _check, _jpeg, _PDF_LOCK, MiB

_QUICK_LOOK = Path("/usr/bin/qlmanage")
_UNSAFE = "文书含外部引用、活动内容或不支持的部件，未启动预览。请用普通 DOCX 复核。"
_RENDER_ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError, Image.DecompressionBombError, HTTPException)


def _inspect(blob):
    """A renderer parses more than the text importer. Only allow self-contained packages."""
    with ZipFile(BytesIO(blob)) as archive:
        names = set(archive.namelist())
        _check(len(archive.infolist()) <= 1024 and sum(p.file_size for p in archive.infolist()) <= 48 * MiB,
               "文书解压后过大，请分开复核。")
        _check(len({n.casefold() for n in names}) == len(names), _UNSAFE)
        for part in archive.infolist():
            name = part.filename
            _check(name == part.orig_filename and not name.startswith("/") and "\\" not in name and ":" not in name
                   and ".." not in name.split("/") and not stat.S_ISLNK(part.external_attr >> 16), _UNSAFE)
            if part.is_dir():
                continue
            if name.lower().endswith((".png", ".jpg", ".jpeg", ".gif")):
                with Image.open(BytesIO(archive.read(name)), formats=["PNG", "JPEG", "GIF"]) as image:
                    _check(image.width * image.height <= 32_000_000, _UNSAFE)
                continue
            _check(name.endswith((".xml", ".rels")) and part.file_size <= 12 * MiB, _UNSAFE)
            tree = ET.fromstring(archive.read(name), ET.XMLParser(resolve_entities=False, no_network=True))
            _check(not tree.getroottree().docinfo.doctype, _UNSAFE)
            if name == "word/document.xml":
                document = tree
            if name.endswith(".rels"):
                base = posixpath.dirname(posixpath.dirname(name))
                for rel in tree:
                    target = rel.get("Target", "")
                    _check(rel.get("TargetMode", "Internal") == "Internal" and target
                           and not re.search(r"[:\\%?#]|^/", target)
                           and posixpath.normpath(posixpath.join(base, target)) in names, _UNSAFE)
            # Also inspect headers, footers and simple fields, which can bypass body-only checks.
            fields = []
            for elem in tree.iter():
                if not isinstance(elem.tag, str):
                    continue
                tag = ET.QName(elem).localname
                _check(tag not in ("altChunk", "object", "OLEObject", "control", "include", "subDoc", "script")
                       and not any(ET.QName(key).localname in ("src", "href", "base") for key in elem.attrib), _UNSAFE)
                if tag in ("instrText", "delInstrText"):
                    fields.append(elem.text or "")
                elif tag == "fldSimple":
                    fields.append(elem.get(W + "instr", ""))
                elif name == "[Content_Types].xml":
                    _check(not re.search(r"macroEnabled|vbaProject|activeX|oleObject", elem.get("ContentType", ""), re.I), _UNSAFE)
            _check(not re.search(r"DDE|INCLUDETEXT|INCLUDEPICTURE|LINK|MACROBUTTON|DATABASE|IMPORT|\bRD\b",
                                 "".join(fields), re.I), _UNSAFE)
        checked_package(blob)
    sections = list(document.iter(W + "sectPr"))
    layout = []
    for section in sections[:8]:
        values = {}
        for tag, keys in (("pgSz", ("w", "h")), ("pgMar", ("top", "bottom", "left", "right"))):
            node = section.find(W + tag)
            if node is not None:
                for key in keys:
                    value = node.get(W + key, "")
                    if re.fullmatch(r"-?[0-9]{1,6}", value):
                        values[key] = int(value)
        layout.append(values)
    return dict(paragraphs=sum(1 for _ in document.iter(W + "p")), tables=sum(1 for _ in document.iter(W + "tbl")),
                sections=len(sections), section_twips=layout,
                page_breaks=sum(b.get(W + "type") == "page" for b in document.iter(W + "br")),
                page_break_before=sum(b.get(W + "val") not in ("0", "false", "off")
                                      for b in document.iter(W + "pageBreakBefore")))


def _office():
    if sys.platform == "darwin":
        binary = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    elif sys.platform == "win32":
        import ctypes
        base = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x26, None, 0, base):
            return None
        binary = Path(base.value) / "LibreOffice/program/soffice.com"
    else:
        return None
    return binary if binary.is_file() and binary.resolve() == binary else None


def _run(root, command, output):
    env = {"HOME": str(root), "TMPDIR": str(root), "PATH": "/usr/bin:/bin"}
    if os.name == "nt":
        env = {"SystemRoot": os.environ["SystemRoot"], "TMP": str(root), "TEMP": str(root),
               "USERPROFILE": str(root), "APPDATA": str(root), "LOCALAPPDATA": str(root)}
    subprocess.run([str(arg) for arg in command], cwd=root, env=env, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    info = output.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or output.resolve() != output
            or not 0 < info.st_size <= 24 * MiB):
        raise ValueError("invalid preview")
    with output.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("preview changed")
        return stream.read(info.st_size)


def _page(pdf, number, renderer):
    import fitz
    try:
        with _PDF_LOCK, fitz.open(stream=pdf, filetype="pdf") as doc:
            if doc.needs_pass or not doc.is_pdf or not 1 <= doc.page_count <= 2000:
                raise ValueError("invalid pages")
            if number > doc.page_count:
                return dict(preview="structure", pages=doc.page_count, note="页码超出本机转换的 PDF 范围。")
            page = doc[number - 1]
            side = max(page.rect.width, page.rect.height)
            if not 1 <= side <= 20000:
                raise ValueError("invalid dimensions")
            scale = 1600 / side
            image = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, colorspace=fitz.csRGB).tobytes("png")
            return dict(preview="page", page=number, pages=doc.page_count, image_jpeg=_jpeg(image),
                        note=renderer + " 生成的 PDF 页图，分页可能与 Word 不同。")
    except fitz.mupdf.FzErrorBase as exc:
        raise ValueError("cannot render page") from exc


def _office_pdf(root, office):
    """Render draft.docx with an isolated LibreOffice profile and no external updates."""
    profile = root / "profile"
    (profile / "user").mkdir(parents=True)
    (profile / "user/registrymodifications.xcu").write_text(
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
        '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
        '<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>'
        '<item oor:path="/org.openoffice.Office.Writer/Content/Update">'
        '<prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item></oor:items>', encoding="utf8")
    return _run(root, [office, "-env:UserInstallation=" + profile.as_uri(), "--headless", "--norestore",
                       "--convert-to", "pdf", "--outdir", root, root / "draft.docx"], root / "draft.pdf")


def _render(root, number):
    source = root / "draft.docx"
    quick = sys.platform == "darwin" and _QUICK_LOOK.is_file()
    if quick:
        try:
            pdf = _run(root, [_QUICK_LOOK, "-p", "-o", root, source], root / "draft.docx.qlpreview/Preview.pdf")
            return _page(pdf, number, "Quick Look")
        except _RENDER_ERRORS:
            pass  # Many macOS versions only write Preview.html. Never open it.
    office = _office()
    if office:
        try:
            pdf = _office_pdf(root, office)
            return _page(pdf, number, "LibreOffice")
        except _RENDER_ERRORS:
            pass
    if quick and number == 1:
        image = _run(root, [_QUICK_LOOK, "-t", "-s", "1600", "-o", root, source], root / "draft.docx.png")
        return dict(preview="thumbnail", image_jpeg=_jpeg(image),
                    note="仅 Quick Look 首页缩略图，不能确认完整分页或后续页面。")
    return {}


def preview(work, filename, page=1):
    _check(type(page) is int and 1 <= page <= 2000, "请指定从 1 开始的文书页码。")
    _check(isinstance(filename, str) and filename.lower().endswith(".docx")
           and not filename.lower().startswith(("input-", "style-only-")), "只可预览当前任务生成的 DOCX。")
    blob = codex_modes.collect(work, [filename], {})[filename]
    codex_modes.verify_workspace(work)
    _check(len(blob) <= 16 * MiB, "预览的 DOCX 请控制在 16 MiB 内。")
    digest = hashlib.sha256(blob).hexdigest()
    key = (digest, page)
    cached = getattr(work, "_document_preview", None)
    if cached and cached[0] == key:
        return dict(cached[1])  # The tool strips image_jpeg from its own response.
    try:
        layout = _inspect(blob)
    except (BadZipFile, CompressionError, ET.XMLSyntaxError, OSError, ValueError, RuntimeError, Image.DecompressionBombError):
        raise HTTPException(422, "无法安全读取 DOCX，请检查文书格式。") from None
    result = dict(docx_sha256=digest, layout=layout, preview="structure",
                  note="仅核对文书结构，未验证实际分页或视觉效果。请注明限制并继续交回。")
    try:
        with TemporaryDirectory(prefix="stella-document-preview-") as directory:
            root = Path(directory).resolve()
            (root / "draft.docx").write_bytes(blob)
            result.update(_render(root, page))
    except _RENDER_ERRORS:
        pass  # The structural checks still apply when a local renderer is unavailable.
    work._document_preview = (key, dict(result))
    return result

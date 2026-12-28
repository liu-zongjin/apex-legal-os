"""Local Word 97–2003 import for task attachments, writing samples and revisions."""
from __future__ import annotations

from io import StringIO
import os
from pathlib import Path
import shutil
from struct import unpack_from
import subprocess
import sys
import tempfile

from fastapi import HTTPException


def is_doc(data: bytes) -> bool:
    # A compound-file signature alone also accepts spreadsheets and Outlook mail.
    if not data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")) or len(data) > 64 * 1024**2:
        return False
    try:
        from xlrd.compdoc import CompDoc
        package = CompDoc(data, logfile=StringIO())
        streams = {item.name.casefold() for item in package.dirlist}
        if streams & {"macros", "_vba_project_cur", "vba", "objectpool", "encryptedpackage"}:
            return False
        word = package.get_named_stream("WordDocument") or b""
        # Reject encrypted/obfuscated files and external fields before opening a converter.
        if len(word) < 32 or not word.startswith(b"\xec\xa5") or int.from_bytes(word[10:12], "little") & 0x8100:
            return False
        text = word.replace(b"\x00", b"").upper()
        return not any(field in text for field in (b"DDEAUTO ", b"\x13 DDE ", b"INCLUDETEXT ", b"INCLUDEPICTURE ", b"\x13 LINK "))
    except Exception:
        # A malformed compound document can raise parser-specific exceptions.
        return False


def doc_typography(data: bytes) -> dict:
    """Recover East Asian spacing lost in DOC conversion, for validated layout samples only."""
    if not data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")) or len(data) > 64 * 1024**2:
        return {}
    try:
        from xlrd.compdoc import CompDoc
        package = CompDoc(data, logfile=StringIO())
        word = package.get_named_stream("WordDocument") or b""
        if len(word) < 154 or not word.startswith(b"\xec\xa5"):
            return {}
        flags = unpack_from("<H", word, 10)[0]
        if flags & 0x8100:
            return {}
        table = package.get_named_stream("1Table" if flags & 0x0200 else "0Table") or b""
    except Exception:
        # Like is_doc, isolate xlrd's varied errors on malformed compound streams.
        return {}
    # [MS-DOC] Fib. All supported versions share the FibRgFcLcb97 prefix.
    if unpack_from("<H", word, 32)[0] != 14 or unpack_from("<H", word, 62)[0] != 22:
        return {}
    count = unpack_from("<H", word, 152)[0]
    # cbRgFcLcb identifies the Word version, including the 2007–2013 extensions.
    sizes = {93: (500,), 108: (544,), 136: (594,), 164: (616,), 183: (674, 690, 694)}
    if count not in sizes or 154 + count * 8 > len(word):
        return {}
    offset, size = unpack_from("<II", word, 154 + 31 * 8)  # fcDop, lcbDop in the selected table
    if size not in sizes[count] or offset + size > len(table):
        return {}
    # Dop97 starts with Dop95 (88 bytes), adt (2 bytes), then DopTypography.
    # Read only fKerningPunct and iJustification, never the custom character lists.
    typography = table[offset + 90]
    compression = (typography >> 1) & 3
    modes = ("doNotCompress", "compressPunctuation", "compressPunctuationAndJapaneseKana")
    if compression >= len(modes):
        return {}
    return {"compression": modes[compression], "noPunctuationKerning": not (typography & 1)}


def _office():
    binary = os.environ.get("LEGAL_KB_SOFFICE") or shutil.which("soffice")
    if binary:
        return binary
    if sys.platform == "darwin":
        candidates = [Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")]
    elif sys.platform == "win32":
        candidates = [Path(os.environ[base]) / "LibreOffice/program" / exe
                      for base in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(base)
                      for exe in ("soffice.com", "soffice.exe")]
    else:
        candidates = []
    return next((str(path) for path in candidates if path.is_file()), None)


def _convert(data, binary, use_textutil):
    with tempfile.TemporaryDirectory(prefix="stella-word-") as temp:
        root = Path(temp).resolve()
        source, output = root / "source.doc", root / "source.docx"
        source.write_bytes(data)
        if use_textutil:
            args = [binary, "-noload", "-nostore", "-format", "doc", "-convert", "docx",
                    "-output", str(output), str(source)]
        else:
            # Never connect to the user's running Office process or its trusted locations.
            profile = root / "profile"
            (profile / "user").mkdir(parents=True)
            (profile / "user/registrymodifications.xcu").write_text(
                '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
                '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
                '<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>'
                '<item oor:path="/org.openoffice.Office.Writer/Content/Update">'
                '<prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item></oor:items>', encoding="utf8")
            args = [binary, "-env:UserInstallation=" + profile.as_uri(), "--headless", "--norestore",
                    "--convert-to", "docx", "--outdir", str(root), str(source)]
        subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=45, check=True)
        if output.is_symlink() or not output.is_file() or not 0 < output.stat().st_size <= 64 * 1024**2:
            raise ValueError("invalid Word output")
        return output.read_bytes()


def convert_doc(data: bytes) -> bytes:
    """Convert a verified copy. Only validated DOCX bytes leave the private temporary directory."""
    from .pleading_files import checked_package
    if not is_doc(data):
        raise HTTPException(422, "无法读取 DOC。请确认是未加密、不含宏或嵌入对象的 Word 97–2003 文档。")
    office = _office()
    textutil = shutil.which("textutil") if sys.platform == "darwin" else None
    if not (office or textutil):
        raise HTTPException(503, "本机未找到 DOC 转换工具。请安装 LibreOffice 或另存为 DOCX 后添加。")
    for binary, use_textutil in ((office, False), (textutil, True)):
        if not binary:
            continue
        try:
            result = _convert(data, binary, use_textutil)
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        checked_package(result)
        return result
    raise HTTPException(422, "本机无法转换此 DOC，请用 Word 或 WPS 另存为 DOCX 后添加。")

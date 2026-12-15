"""Private, read-only attachment previews for mail and electronic deliveries."""
from __future__ import annotations

import asyncio
import secrets
import shutil
import subprocess
from collections import OrderedDict
from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException, Response
from starlette.concurrency import run_in_threadpool

from .file_text import read_docx


MAX_PREVIEW_BYTES = 50 * 1024 * 1024
_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
_PDF_TTL = 600
_pdfs = OrderedDict()
_pdf_lock = Lock()


def _remember_pdf(scope, content):
    """Hold only the source bytes needed to turn pages, never an open document."""
    token = secrets.token_urlsafe(24)
    loop = asyncio.get_running_loop()
    with _pdf_lock:
        while len(_pdfs) >= 4 or sum(len(item[1]) for item in _pdfs.values()) + len(content) > 2 * MAX_PREVIEW_BYTES:
            _, (_, _, timer) = _pdfs.popitem(last=False)
            timer.cancel()
        _pdfs[token] = (scope, content, loop.call_later(_PDF_TTL, _forget_pdf, token))
    return token


def _forget_pdf(token):
    with _pdf_lock:
        _pdfs.pop(token, None)


def _pdf_page(content, page):
    import fitz

    try:
        with fitz.open(stream=content, filetype="pdf") as document:
            if document.needs_pass:
                raise HTTPException(422, "PDF 已加密，请下载后输入密码查看")
            if not document.is_pdf or not len(document):
                raise HTTPException(422, "无法读取 PDF")
            if not 1 <= page <= len(document):
                raise HTTPException(422, "预览页码超出范围")
            sheet = document[page - 1]
            scale = min(3, 2200 / max(sheet.rect.width, sheet.rect.height, 1))
            image = sheet.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            return image.tobytes("png"), len(document)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(422, "无法读取 PDF，请下载后查看原文件") from exc


async def _render_pdf(scope, content, page, token=""):
    image, pages = await run_in_threadpool(_pdf_page, content, page)
    headers = {**_HEADERS, "X-Preview-Pages": str(pages)}
    if pages > 1:
        headers["X-Preview-Id"] = token or _remember_pdf(scope, content)
    return Response(image, media_type="image/png", headers=headers)


async def preview_page(scope, preview_id, page):
    with _pdf_lock:
        item = _pdfs.get(preview_id)
        if not item or item[0] != scope:
            raise HTTPException(410, "预览已失效，请重新打开文件")
        _pdfs.move_to_end(preview_id)
        content = item[1]
    return await _render_pdf(scope, content, page, preview_id)


def _text_preview(suffix, content):
    try:
        if suffix == ".docx":
            with ZipFile(BytesIO(content)) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > MAX_PREVIEW_BYTES:
                    raise HTTPException(413, "文档解压后过大，请下载后查看")
            return read_docx(BytesIO(content))
        if suffix in {".xlsx", ".xls"}:
            from .article_spreadsheets import MAX_BYTES, read_workbook, workbook_text
            if len(content) > MAX_BYTES:
                raise HTTPException(413, "表格超过 20 MB，请下载后查看")
            workbook = read_workbook("attachment" + suffix, content)
            try:
                return workbook_text(workbook)
            finally:
                workbook.close()
        if suffix == ".doc" and shutil.which("textutil"):
            result = subprocess.run(
                ["textutil", "-format", "doc", "-convert", "txt", "-stdin", "-stdout", "-noload", "-nostore"],
                input=content, capture_output=True, timeout=12, check=True,
            )
            return result.stdout.decode("utf-8")
        if suffix in {".txt", ".md", ".csv", ".json", ".xml", ".log"}:
            if content.startswith((b"\xff\xfe", b"\xfe\xff")):
                return content.decode("utf-16")
            if b"\x00" not in content:
                try:
                    return content.decode("utf-8-sig")
                except UnicodeDecodeError:
                    return content.decode("gb18030")
    except (BadZipFile, KeyError, OSError, RuntimeError, ValueError, ParseError, subprocess.SubprocessError) as exc:
        raise HTTPException(422, "无法读取文件内容，请下载后查看") from exc
    raise HTTPException(415, "暂不支持此格式的快速预览，请下载后查看")


async def preview_response(scope, filename, content, page=1):
    if not content:
        raise HTTPException(422, "文件内容为空")
    if len(content) > MAX_PREVIEW_BYTES:
        raise HTTPException(413, "文件超过 50 MB，请下载后查看")
    if content[:1024].lstrip().startswith(b"%PDF-"):
        return await _render_pdf(scope, content, page)
    if page != 1:
        raise HTTPException(422, "预览页码超出范围")
    # Never use a sender-supplied MIME type or serve active content in an iframe.
    for signature, mime in ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"),
                            (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif")):
        if content.startswith(signature):
            return Response(content, media_type=mime, headers=_HEADERS)
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return Response(content, media_type="image/webp", headers=_HEADERS)
    text = await run_in_threadpool(_text_preview, Path(filename).suffix.lower(), content)
    if not text.strip():
        raise HTTPException(422, "未提取到可预览的文字，请下载后查看原文件")
    if len(text) > 500_000:
        text = text[:500_000] + "\n\n— 仅显示前 50 万字，请下载查看全文 —"
    return Response(text, media_type="text/plain", headers=_HEADERS)

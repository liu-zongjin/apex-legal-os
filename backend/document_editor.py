"""Same-machine document editor. Never accept a file path from the page."""
from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
import re
import stat
import sys

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .document_fonts import Font as _Font, SFNT, installed_fonts
from .workbuddy_connector import _local_port


MAX_DOCX = 16 * 1024 ** 2
MAX_PDF = 24 * 1024 ** 2
MAX_FONT = 24 * 1024 ** 2
PRIVATE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_PREVIEW_KEY = os.urandom(32)


def _fixed_font_sources():
    # Keep fixed IDs across requests even if a font becomes unavailable.
    if sys.platform == "win32":
        system = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        user = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Microsoft" / "Windows" / "Fonts"
        return {
            0: _Font("仿宋_GB2312", 400, user / "仿宋_GB2312.ttf", ("FangSong_GB2312",)),
            1: _Font("仿宋", 400, system / "simfang.ttf", ("FangSong", "方正仿宋_GBK")),
            2: _Font("楷体", 400, system / "simkai.ttf", ("KaiTi", "楷体_GB2312")),
            3: _Font("黑体", 400, system / "simhei.ttf", ("SimHei",)),
            4: _Font("华文中宋", 400, system / "STZHONGS.TTF", ("方正公文小标宋", "方正小标宋简体")),
            5: _Font("宋体", 400, system / "simsun.ttc", ("SimSun",)),
            6: _Font("Times New Roman", 400, system / "times.ttf"),
            7: _Font("Times New Roman", 700, system / "timesbd.ttf"),
            8: _Font("Arial", 400, system / "arial.ttf"),
        }
    if sys.platform == "darwin":
        user = Path.home() / "Library" / "Fonts"
        system = Path("/System/Library/Fonts/Supplemental")
        wps = Path("/Applications/wpsoffice.app/Contents/Resources/office6/fonts")
        return {
            0: _Font("仿宋_GB2312", 400, user / "仿宋_GB2312.ttf", ("FangSong_GB2312",)),
            1: _Font("仿宋-简", 400, wps / "FangS-SC.ttf", ("仿宋", "FangSong", "方正仿宋_GBK")),
            2: _Font("汉仪楷体简", 400, wps / "HYKaiTiJ.ttf", ("楷体_GB2312", "楷体", "KaiTi")),
            3: _Font("汉仪中简黑简", 400, wps / "HYZhongJianHeiJ.ttf", ("黑体", "SimHei")),
            4: _Font("华文中宋", 400, user / "华文中宋.ttf", ("方正公文小标宋", "方正小标宋简体")),
            5: _Font("书宋-简", 400, wps / "ShuS-SC.ttf", ("宋体", "SimSun")),
            6: _Font("Times New Roman", 400, system / "Times New Roman.ttf"),
            7: _Font("Times New Roman", 700, system / "Times New Roman Bold.ttf"),
            8: _Font("Arial", 400, system / "Arial.ttf"),
        }
    return {}


def _font_data(path, *, metadata_only=False):
    try:
        attrs = path.lstat()
        if not stat.S_ISREG(attrs.st_mode) or not 12 <= attrs.st_size <= MAX_FONT:
            return None
        with path.open("rb") as source:
            opened = os.fstat(source.fileno())
            if not os.path.samestat(attrs, opened) or opened.st_size != attrs.st_size:
                return None
            signature = source.read(4)
            if signature not in SFNT and signature != b"ttcf":
                return None
            if metadata_only:
                return signature
            data = signature + source.read(attrs.st_size - len(signature) + 1)
            return data if len(data) == attrs.st_size else None
    except OSError:
        return None


def _font_sources():
    fixed = {i: face for i, face in _fixed_font_sources().items() if _font_data(face.path, metadata_only=True)}
    return installed_fonts(sys.platform, fixed, MAX_FONT)


def _font_rows(sources):
    fonts = []
    for i, face in sources.items():
        row = {"i": i, "family": face.family, "weight": face.weight, "alias": face.aliases}
        if face.fallback_aliases:
            row["fallbackAliases"] = face.fallback_aliases
        if face.has_han:
            row["hasHan"] = True
        if face.face_index:
            row["faceIndex"] = face.face_index
        if face.style != "normal":
            row["style"] = face.style
        if face.local_only:
            row["localOnly"] = True
        fonts.append(row)
    return fonts


def _guard(request):
    try:
        _local_port(request, browser=True)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, "请从本机 Stella 打开文书。", headers=PRIVATE) from exc
    origin = str(request.base_url).rstrip("/")
    if (request.headers.get("x-stella-tasks") != "1"
            or request.headers.get("origin", origin) != origin
            or request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none")):
        raise HTTPException(403, "请从本机 Stella 打开文书。", headers=PRIVATE)


async def _read_document(request, limit):
    too_large = f"文书不能超过 {limit // (1024 ** 2)} MiB。"
    size = request.headers.get("content-length")
    if size is not None:
        if not size.isascii() or not size.isdigit() or len(size) > 10:
            raise HTTPException(400, "无效的文书长度。", headers=PRIVATE)
        if int(size) > limit:
            raise HTTPException(413, too_large, headers=PRIVATE)
    data = bytearray()
    try:
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit:
                raise HTTPException(413, too_large, headers=PRIVATE)
            data.extend(chunk)
    except ClientDisconnect as exc:
        raise HTTPException(400, "文书接收中断，请重试。", headers=PRIVATE) from exc
    if not data or (size is not None and int(size) != len(data)):
        raise HTTPException(400, "未收到完整文书，请重新提交。", headers=PRIVATE)
    return bytes(data)


def _ticket(pdf):
    # Bind the exact rendered bytes to this process without retaining the PDF.
    return hmac.digest(_PREVIEW_KEY, pdf, "sha256").hex()


def _render_page(pdf, ticket, number):
    if not hmac.compare_digest(ticket, _ticket(pdf)):
        raise HTTPException(403, "预览凭证无效，请重新生成预览。", headers=PRIVATE)
    from . import task_document_preview

    try:
        result = task_document_preview._page(pdf, number, "本机排版软件")
    except (ValueError, OSError, RuntimeError, HTTPException) as exc:
        raise HTTPException(422, "无法读取此页，请重新生成预览。", headers=PRIVATE) from exc
    if result.get("preview") != "page":
        raise HTTPException(422, "页码超出预览范围。", headers=PRIVATE)
    return JSONResponse(result, headers=PRIVATE)


def _preview_ticket(request):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/pdf":
        raise HTTPException(415, "请提交本次预览生成的 PDF。", headers=PRIVATE)
    ticket = request.headers.get("x-preview-ticket", "")
    if len(ticket) != 64 or not ticket.isascii():
        raise HTTPException(403, "预览凭证无效，请重新生成预览。", headers=PRIVATE)
    return ticket


def _print_preview(pdf, ticket):
    if not hmac.compare_digest(ticket, _ticket(pdf)):
        raise HTTPException(403, "预览凭证无效，请重新生成预览。", headers=PRIVATE)
    from .document_preview_local import print_preview
    try:
        return JSONResponse({"submitted": print_preview(pdf)}, headers=PRIVATE)
    except ValueError as exc:
        raise HTTPException(422, str(exc), headers=PRIVATE) from exc


def _line_layout(pdf, ticket):
    """Only inspect the PDF produced by this process. Do not retain its text."""
    if not hmac.compare_digest(ticket, _ticket(pdf)):
        raise HTTPException(403, "请重新生成预览", headers=PRIVATE)
    import fitz
    from .task_document_preview import _PDF_LOCK
    pages = []
    remaining = 500_000
    with _PDF_LOCK, fitz.open(stream=pdf, filetype="pdf") as doc:
        total = doc.page_count
        for page in doc:
            if len(pages) >= 100 or remaining < 1:
                break
            rows = []
            for block in page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT).get("blocks", []):
                for line in block.get("lines", []):
                    value = "".join(span["text"] for span in line["spans"]).strip()
                    if not value:
                        continue
                    remaining -= len(value)
                    if remaining < 0:
                        break
                    # A PDF can have the same line breaks but a substituted
                    # Chinese face. Return only names used for Han characters.
                    han_fonts = sorted({span["font"][:96] for span in line["spans"]
                                        if span.get("font") and re.search(r"[\u3400-\u9fff]", span["text"])})
                    rows.append([value, *(round(x, 2) for x in line["bbox"]), han_fonts[:8]])
            if remaining >= 0:
                pages.append({"width": page.rect.width, "height": page.rect.height, "rows": rows})
    return JSONResponse({"total": total, "pages": pages}, headers=PRIVATE)


def _process(blob, *, app=None, paper=None):
    # Both helpers run the same strict package checks before invoking local tools.
    from . import document_preview_local

    try:
        if app:
            open_copy = {"wps": document_preview_local.open_wps_copy, "word": document_preview_local.open_word_copy}
            open_copy[app](blob)
            return JSONResponse({"ok": True}, headers=PRIVATE)
        extra = {}
        if paper:
            pdf, result = document_preview_local.render_editor_pdf(blob, **paper)
            engine = "Stella"
            extra = {"X-Stella-Signature": result["signature"], "X-Stella-Pages": str(result["pages"])}
        else:
            pdf, engine = document_preview_local.render_pdf(blob)
        return Response(pdf, media_type="application/pdf",
                        headers={**PRIVATE, **extra, "X-Preview-Engine": engine, "X-Preview-Ticket": _ticket(pdf)})
    except ValueError as exc:
        raise HTTPException(422, str(exc), headers=PRIVATE) from exc
    except OSError as exc:
        raise HTTPException(503, "无法处理本机文书副本，请检查本机排版软件。", headers=PRIVATE) from exc


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/document-editor/fonts")
    def document_editor_fonts(request: Request):
        _guard(request)
        from .document_preview_local import office_apps, background_wps_available

        fonts = _font_rows(_font_sources())
        headers = {**PRIVATE, "X-Stella-Layout": "wps" if background_wps_available() else "manual"}
        return JSONResponse({"fonts": fonts, "office_apps": office_apps()}, headers=headers)

    @router.get("/api/document-editor/fonts/{i}")
    def document_editor_font(i: str, request: Request):
        _guard(request)
        face = next((font for key, font in _font_sources().items() if str(key) == i), None)
        data = _font_data(face.path) if face and not face.local_only else None
        if not data:
            raise HTTPException(404, "本机字体不可用。", headers=PRIVATE)
        mime = {b"ttcf": "font/collection", b"OTTO": "font/otf"}.get(data[:4], "font/ttf")
        return Response(data, media_type=mime, headers=PRIVATE)

    @router.post("/api/document-editor/preview")
    async def document_editor_preview(request: Request):
        _guard(request)
        kind = request.headers.get("x-stella-paper")
        paper = None
        if kind is not None:
            display = request.headers.get("x-stella-display", "proposed")
            raw = request.headers.get("x-stella-markup", "{}")
            expected = request.headers.get("x-stella-expected", "")
            try:
                if (kind not in ("article", "document") or len(raw) > 4096
                        or not re.fullmatch(r"[0-9a-f]{64}", expected)
                        or display not in ("proposed", "all-markup", "simple-markup", "original")):
                    raise ValueError
                markup = json.loads(raw)
                if not isinstance(markup, dict):
                    raise ValueError
                paper = dict(article=kind == "article", display=display, markup=markup, expected=expected)
            except (ValueError, RecursionError) as exc:
                raise HTTPException(422, "无效的打印视图。", headers=PRIVATE) from exc
        return await run_in_threadpool(_process, await _read_document(request, MAX_DOCX), paper=paper)

    @router.post("/api/document-editor/layout-check")
    async def document_editor_layout_check(request: Request):
        _guard(request)
        ticket = _preview_ticket(request)
        return await run_in_threadpool(_line_layout, await _read_document(request, MAX_PDF), ticket)

    @router.post("/api/document-editor/print")
    async def document_editor_print(request: Request):
        _guard(request)
        ticket = _preview_ticket(request)
        return await run_in_threadpool(_print_preview, await _read_document(request, MAX_PDF), ticket)

    @router.post("/api/document-editor/page/{number}")
    async def document_editor_page(number: str, request: Request):
        _guard(request)
        if (len(number) > 4 or not number.isascii() or not number.isdigit()
                or number.startswith("0") or int(number) > 2000):
            raise HTTPException(422, "请指定从 1 到 2000 的页码。", headers=PRIVATE)
        ticket = _preview_ticket(request)
        return await run_in_threadpool(_render_page, await _read_document(request, MAX_PDF), ticket, int(number))

    @router.post("/api/document-editor/wps")
    async def document_editor_open_wps(request: Request):
        _guard(request)
        return await run_in_threadpool(_process, await _read_document(request, MAX_DOCX), app="wps")

    @router.post("/api/document-editor/word")
    async def document_editor_open_word(request: Request):
        _guard(request)
        return await run_in_threadpool(_process, await _read_document(request, MAX_DOCX), app="word")

    return router

"""Local, user-requested previews of the editor's current DOCX snapshot."""
from __future__ import annotations

import atexit
from functools import partial
from io import BytesIO
import logging
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore, Lock, Timer
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as CompressionError

from fastapi import HTTPException
from lxml import etree as ET
from PIL import Image

from . import task_document_preview as renderer
from .platform_files import run as run_desktop

_WPS_APP = Path("/Applications/wpsoffice.app")
_WORD_APP = Path("/Applications/Microsoft Word.app")
_APP_NAMES = {"word": "Microsoft Word", "wps": "WPS"}
_WPS_TMP = Path.home() / "Library/Containers/com.kingsoft.wpsoffice.mac/Data/tmp"
_RENDER = Lock()
_PRINT_PANEL = Lock()
_OPEN_COPIES = BoundedSemaphore(12)
_COPY_SECONDS = 30 * 60
_RETRY_SECONDS = 60
_COPY_RETRIES = 30
_THUMBNAIL = "docProps/thumbnail.emf"
_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_PKG_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"


def _without_emf_thumbnail(archive: ZipFile) -> bytes:
    """Remove only WPS's optional package thumbnail. Never decode it or pass it to Office."""
    parts = archive.infolist()
    if (len(parts) > 1024 or sum(p.file_size for p in parts) > 48 * renderer.MiB
            or len({p.filename.casefold() for p in parts}) != len(parts)
            or any(p.filename != p.orig_filename or stat.S_ISLNK(p.external_attr >> 16)
                   or (p.is_dir() and p.file_size) or p.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                   for p in parts)):
        raise ValueError("ambiguous or oversized package")

    def metadata(name, tag):
        if archive.getinfo(name).file_size > 12 * renderer.MiB:
            raise ValueError("oversized metadata")
        tree = ET.fromstring(archive.read(name), ET.XMLParser(resolve_entities=False, no_network=True))
        if tree.tag != tag or tree.getroottree().docinfo.doctype:
            raise ValueError("invalid package metadata")
        return tree

    rels = metadata("_rels/.rels", f"{{{_PKG_REL}}}Relationships")
    thumbnails = [r for r in rels if r.get("Type") == _PKG_REL + "/metadata/thumbnail"]
    if len(thumbnails) != 1:
        raise ValueError("ambiguous thumbnail relationship")
    rel = thumbnails[0]
    if (rel.tag != f"{{{_PKG_REL}}}Relationship" or len(rel) or not rel.get("Id", "").strip()
            or len({r.get("Id") for r in rels}) != len(rels)
            or rel.get("Target") != _THUMBNAIL or rel.get("TargetMode", "Internal") != "Internal"
            or set(rel.attrib) - {"Id", "Target", "Type", "TargetMode"}):
        raise ValueError("invalid thumbnail relationship")
    rels.remove(rel)

    types = metadata("[Content_Types].xml", f"{{{_PKG_TYPES}}}Types")
    declarations = [node for node in types if node.get("Extension", "").lower() == "emf"
                    or node.get("PartName", "").lower().endswith(".emf")
                    or node.get("ContentType", "").lower() in ("image/x-emf", "image/emf")]
    if (len(declarations) != 1 or declarations[0].tag != f"{{{_PKG_TYPES}}}Default" or len(declarations[0])
            or declarations[0].attrib != {"Extension": "emf", "ContentType": "image/x-emf"}):
        raise ValueError("invalid thumbnail content type")
    types.remove(declarations[0])

    # Rebuild the disposable copy without preserving ZIP extra fields. The complete
    # renderer inspection below also rejects any remaining links to the removed part.
    changed = {"_rels/.rels": rels, "[Content_Types].xml": types}
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as copy:
        for part in parts:
            name = part.filename
            if name == _THUMBNAIL:
                with archive.open(part) as image:
                    while image.read(renderer.MiB):  # Check CRC without loading an image parser.
                        pass
                continue
            data = (ET.tostring(changed[name], encoding="UTF-8", xml_declaration=True)
                    if name in changed else archive.read(part))
            copy.writestr(name, data)
    return stream.getvalue()


def _check_snapshot(blob: bytes) -> bytes:
    if not isinstance(blob, bytes) or not 0 < len(blob) <= 16 * renderer.MiB:
        raise ValueError("本机预览仅支持 16 MiB 以内的 DOCX，请导出文书后核对。")
    try:
        with ZipFile(BytesIO(blob)) as archive:
            if _THUMBNAIL in archive.namelist():
                blob = _without_emf_thumbnail(archive)
                if len(blob) > 16 * renderer.MiB:
                    raise ValueError("oversized snapshot")
        renderer._inspect(blob)
        return blob
    except HTTPException as exc:
        raise ValueError(exc.detail) from None
    except (BadZipFile, CompressionError, ET.XMLSyntaxError, OSError, ValueError, KeyError, EOFError,
            RuntimeError, Image.DecompressionBombError):
        raise ValueError("无法安全读取文书，请核对 DOCX 格式。") from None


def _wps_available() -> bool:
    return sys.platform == "darwin" and _WPS_APP.is_dir() and _WPS_APP.resolve() == _WPS_APP


def background_wps_available() -> bool:
    cli = _WPS_APP / "Contents/MacOS/wpscli"
    return (_wps_available() and cli.is_file() and cli.resolve() == cli
            and _WPS_TMP.is_dir() and _WPS_TMP.resolve() == _WPS_TMP)


def _office_candidates(app):
    if sys.platform == "darwin":
        bundle = _WORD_APP if app == "word" else _WPS_APP
        yield bundle
        yield Path.home() / "Applications" / bundle.name
    elif sys.platform == "win32":
        keys = ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)")
        if app == "wps":
            keys = ("LOCALAPPDATA", *keys)
        for root in dict.fromkeys(Path(os.environ[k]) for k in keys if os.environ.get(k)):
            if not root.is_absolute() or str(root).startswith("\\\\"):
                continue
            if app == "word":
                for subdir in ("root/Office16", "Office16", "root/Office15", "Office15", "Office14"):
                    yield root / "Microsoft Office" / subdir / "WINWORD.EXE"
            else:
                install = root / "Kingsoft/WPS Office"
                yield install / "office6/wps.exe"
                # Multiple versions often coexist after an in-place WPS update.
                versions = [p for p in install.glob("[0-9]*") if all(x.isdecimal() for x in p.name.split("."))]
                for version in sorted(versions, key=lambda p: tuple(map(int, p.name.split("."))), reverse=True):
                    yield version / "office6/wps.exe"


def _office_path(app):
    # Use the same fixed local targets for discovery and launch. Never resolve
    # an executable against PATH, the document association or a client value.
    for path in _office_candidates(app):
        try:
            exists = path.is_dir() if sys.platform == "darwin" else path.is_file()
            if exists and path.resolve(strict=True) == path:
                return path
        except (OSError, RuntimeError):
            continue
    return None


def office_apps() -> list[str]:
    return [app for app in _APP_NAMES if _office_path(app)]


def _check_pdf(data: bytes) -> int:
    import fitz
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError("invalid PDF")
    try:
        with renderer._PDF_LOCK, fitz.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass or not doc.is_pdf or not 1 <= doc.page_count <= 2000:
                raise ValueError("invalid pages")
            return doc.page_count
    except fitz.mupdf.FzErrorBase as exc:
        raise ValueError("invalid PDF") from exc


def render_editor_pdf(blob: bytes, *, article: bool, display: str, markup: dict, expected: str):
    """Keep the external Office proof separate from the editor's print job."""
    from .editor_paper import render_paper

    if not _RENDER.acquire(timeout=20):
        raise ValueError("另一份文书正在排版，请稍后重试。")
    try:
        pdf, result = render_paper(_check_snapshot(blob), article=article, display=display, markup=markup)
        if result.get("signature") != expected:
            raise ValueError("排版结果的字体、换行或分页与编辑稿不一致，已停止导出。请待字体加载完毕后重试。")
        if _check_pdf(pdf) != result["pages"]:
            raise ValueError("生成的 PDF 与编辑稿页数不一致，已停止导出。")
        return pdf, result
    finally:
        _RENDER.release()


def render_pdf(blob: bytes) -> tuple[bytes, str]:
    """Return PDF bytes and the renderer actually used. Never invoke a shell or a cloud service."""
    if not _RENDER.acquire(blocking=False):
        raise ValueError("另一份文书正在生成预览，请稍后重试。")
    try:
        blob = _check_snapshot(blob)
        cli = _WPS_APP / "Contents/MacOS/wpscli"
        attempted = []
        for label in ("WPS", "LibreOffice"):
            try:
                if label == "WPS":
                    if not _wps_available() or not cli.is_file() or cli.resolve() != cli:
                        continue
                    # The sandboxed CLI cannot reliably read the server's ordinary temp directory.
                    if not _WPS_TMP.is_dir() or _WPS_TMP.resolve() != _WPS_TMP:
                        continue
                    parent = _WPS_TMP
                else:
                    office = renderer._office()
                    if not office:
                        continue
                    parent = None
                attempted.append(label)
                with TemporaryDirectory(prefix="stella-word-preview-", dir=parent) as directory:
                    root = Path(directory).resolve()
                    source = root / "draft.docx"
                    source.write_bytes(blob)
                    if label == "WPS":
                        data = renderer._run(root, [cli, "word2pdf", source, "--output", str(root) + "/",
                                                    "--timeout", "12", "--json"], root / "draft.pdf")
                    else:
                        data = renderer._office_pdf(root, office)
                    _check_pdf(data)
                return data, label
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                continue
        if attempted:
            raise ValueError("、".join(attempted) + " 未能生成完整预览，请导出 DOCX 后核对。")
        raise ValueError("本机未找到可用的 PDF 转换工具。请导出 DOCX 后核对，或安装 LibreOffice。")
    finally:
        _RENDER.release()


def preview_pdf(blob: bytes) -> bytes:
    return render_pdf(blob)[0]


# WKWebView does not present the browser's PDF print panel. Give PDFKit
# the verified preview directly on stdin, never a filename or script from JS.
_PRINT_PREVIEW = """
ObjC.import("AppKit");
ObjC.import("PDFKit");
const app = $.NSApplication.sharedApplication;
const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
const pdf = $.PDFDocument.alloc.initWithData(data);
const job = pdf.printOperationForPrintInfoScalingModeAutoRotate(
    $.NSPrintInfo.sharedPrintInfo, $.kPDFPrintPageScaleDownToFit, true);
job.jobTitle = "Stella 文稿";
job.showsPrintPanel = true;
if (!job.showsPrintPanel) throw Error("Print panel unavailable");
app.setActivationPolicy($.NSApplicationActivationPolicyAccessory);
app.activateIgnoringOtherApps(true);
job.runOperation ? "submitted" : "cancelled";
"""


def print_preview(pdf: bytes) -> bool:
    """Show macOS print settings for a ticket-verified PDF. Never silently print."""
    if sys.platform != "darwin":
        raise ValueError("请使用浏览器的打印功能。")
    if not _PRINT_PANEL.acquire(blocking=False):
        raise ValueError("请先关闭已打开的打印窗口。")
    try:
        result = run_desktop(["/usr/bin/osascript", "-l", "JavaScript", "-e", _PRINT_PREVIEW],
                             input=pdf, capture_output=True, timeout=900, check=True)
        return result.stdout.strip() == b"submitted"
    except subprocess.TimeoutExpired:
        raise ValueError("打印窗口已超时，请先检查系统打印队列。") from None
    except (OSError, subprocess.SubprocessError):
        raise ValueError("无法打开系统打印窗口，请导出 PDF 后打印。") from None
    finally:
        _PRINT_PANEL.release()


def _remove_copy(folder: TemporaryDirectory, path: Path) -> None:
    if sys.platform == "win32":
        # TemporaryDirectory clears the read-only attribute on PermissionError.
        # Retire the name first: if Office denies delete sharing, this fails
        # without changing the original's permissions.
        retired = path.with_suffix(".expired")
        try:
            path.rename(retired)
        except FileNotFoundError:
            pass  # Already retired on a previous attempt, or never written.
        path = retired
    try:
        folder.cleanup()
    except OSError:
        # A second lock (e.g. an indexer) can race cleanup after the rename.
        if path.is_file() and not path.is_symlink():
            path.chmod(0o400)
        if sys.platform == "darwin" and path.parent.is_dir():
            path.parent.chmod(0o500)
        raise


def _schedule_expiry(delay, *args):
    timer = Timer(delay, _expire_copy, args=args)
    timer.daemon = True
    timer.start()


def _expire_copy(folder: TemporaryDirectory, path: Path, shutdown, retries=_COPY_RETRIES) -> None:
    deferred = False
    try:
        _remove_copy(folder, path)
    except OSError:
        if retries:
            try:
                _schedule_expiry(_RETRY_SECONDS, folder, path, shutdown, retries - 1)
                deferred = True
                return
            except (OSError, RuntimeError):
                pass  # No new timer during shutdown.
        logging.getLogger(__name__).warning("无法清理本机文书核对副本。")
    finally:
        if not deferred and shutdown is not None:
            atexit.unregister(shutdown)
            _OPEN_COPIES.release()


def _open_copy(blob: bytes, app: str) -> None:
    """On a direct desktop request, open an isolated read-only copy, never a version file."""
    name = _APP_NAMES[app]
    application = _office_path(app)
    if not application:
        raise ValueError(f"本机未找到 {name}，请导出 DOCX 后核对。")
    blob = _check_snapshot(blob)
    if not _OPEN_COPIES.acquire(blocking=False):
        raise ValueError("临时核对副本过多，请稍后重试或导出 DOCX。")
    shutdown = None
    try:
        prefix = f"stella-{app}-check-"
        # Use the same lock-aware cleanup on normal process exit. The default
        # finalizer would otherwise reset file permissions again after a failure.
        folder = TemporaryDirectory(prefix=prefix, delete=False)
        root = Path(folder.name).resolve()
        # Distinguish snapshots in the desktop application's tab strip, without using a case name.
        path = root / f"Stella-核对-{root.name.removeprefix(prefix)}-只读.docx"
        shutdown = atexit.register(partial(_expire_copy, folder, path, shutdown=None, retries=0))
        path.write_bytes(blob)
        path.chmod(0o400)
        if sys.platform == "win32":
            # Launch the selected executable directly without waiting for the user to close it.
            os.startfile(str(application), arguments=subprocess.list2cmdline([str(path)]))
        else:
            # Prevent an editor from replacing the file by renaming a sibling over it.
            root.chmod(0o500)
            run_desktop(["/usr/bin/open", "-a", str(application), str(path)], check=True, timeout=15,
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _schedule_expiry(_COPY_SECONDS, folder, path, shutdown)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        if shutdown is None:
            _OPEN_COPIES.release()
        else:
            _expire_copy(folder, path, shutdown)
        raise ValueError(f"未能打开 {name} 临时核对副本，请导出 DOCX 后核对。") from None


def open_wps_copy(blob: bytes) -> None:
    _open_copy(blob, "wps")


def open_word_copy(blob: bytes) -> None:
    _open_copy(blob, "word")

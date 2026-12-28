"""Read-only case and local originals chosen by the user and navigated by the agent.

Freeze names and versions at send time. No question, ranking, index or model
is involved. Only local callers supply paths. The agent gets task-local IDs.
"""
from __future__ import annotations

import base64
from collections import OrderedDict
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, field, replace
import hashlib
from pathlib import Path
import re
import sys
import tempfile
from threading import Lock
import time
from zipfile import ZipFile

from fastapi import HTTPException

from . import case_files as cf
from .case_automation import get_case_folder_names
from .case_folder_materials import _check_office, _copy, _key, _manifest, selection
from .case_visualization import _stat_version
from .file_vision import render_page
from .workbuddy_tasks import MiB, _PDF_LOCK, _check, _jpeg

ACCESS = "agent_read_v1"
TEXT_SIZE = 12000
CHANGED = "材料目录或原件已变化，请在 Stella 重新选材。"
GUIDE = (
    "原件限本次附件和 case_materials 中的授权文件，可用 stella_read_case_material 按编号调阅。"
    "检索多个词时可用 search 的 queries 一次查 1 至 8 个词，按 next 续查。扫描件需另核原页。"
    "注明实际依据，区分目录、检索命中和已核实内容，不凭文件名推断事实。"
)


@dataclass(frozen=True)
class _PageText:
    text: str
    pages: int
    embedded_images: int


class _TextCache:
    """One scope, native text only. Bound both string storage and page metadata."""
    MAX_BYTES = 4 * MiB
    MAX_PAGES = 2048

    def __init__(self):
        self.pages = OrderedDict()
        self.size = 0
        self.lock = Lock()

    def get(self, item, page):
        key = (item, page)
        with self.lock:
            value = self.pages.get(key)
            if value is not None:
                self.pages.move_to_end(key)
            return value

    def put(self, item, page, value, *, search=False):
        size = sys.getsizeof(value.text)
        if size > self.MAX_BYTES:
            return
        with self.lock:
            key = (item, page)
            if key in self.pages:
                return
            while len(self.pages) >= self.MAX_PAGES or self.size + size > self.MAX_BYTES:
                # A forward scan must not evict the very pages it is about to visit.
                # Interactive reads still use ordinary LRU, even when jumping backwards.
                if search:
                    oldest, index = next(iter(self.pages))
                    if (oldest.number, index) > (item.number, page):
                        return
                _, removed = self.pages.popitem(last=False)
                self.size -= sys.getsizeof(removed.text)
            self.pages[key] = value
            self.size += size


def _identity(case_id, root, identity):
    return hashlib.sha256(repr((ACCESS, case_id, str(root), identity)).encode()).hexdigest()


def binding(db, case_id):
    _check(type(case_id) is int and 0 < case_id < 2**63, "请重新选择关联案件。")
    root = cf._bound_root(db, case_id)
    return _identity(case_id, root, _stat_version(root.stat())[:2])


@dataclass(frozen=True)
class Scope:
    case_id: int
    root: Path
    identity: tuple
    output: str
    entries: dict
    unreadable: int
    unsupported: int
    # Display prefix -> (canonical directory, identity, list offset, file count). Prefixes never
    # overlap a selected case path and are never used as real directory names.
    folders: dict = field(default_factory=dict)

    def __post_init__(self):
        # Not a dataclass field: recovery serializes asdict(scope), never parsed text.
        object.__setattr__(self, "_cache", _TextCache())

    @property
    def binding_id(self):
        return _identity(self.case_id,self.root,self.identity)

    def source(self, item):
        prefix, _, relative = item.relative.partition("/")
        if prefix in self.folders:
            return self.folders[prefix][0], replace(item, relative=relative)
        return self.root, item

    def verify_item(self, item):
        root, source = self.source(item)
        path = root / source.relative
        try:
            _check(path.resolve(strict=True) == path and _stat_version(path.lstat()) == item.version, CHANGED, 409)
        except (OSError, RuntimeError):
            raise HTTPException(409, CHANGED) from None

    def verify(self, db, item=None):
        try:
            roots = [(root, identity) for root, identity, _, _ in self.folders.values()]
            if self.case_id or not roots:
                roots.append((self.root, self.identity))
            for root, identity in roots:
                _check(root.resolve(strict=True) == root and _stat_version(root.stat())[:2] == identity, CHANGED, 409)
            if self.case_id:
                with db() as conn:
                    row = conn.execute(
                        "SELECT b.real_path FROM case_manager_folder_bindings b JOIN case_manager_cases c ON c.id=b.case_id "
                        "WHERE b.case_id=? AND COALESCE(c.source_status,'active') IN ('active','archived')", (self.case_id,)
                    ).fetchone()
                _check(row and row[0] == str(self.root), "案件目录绑定已变化，请在 Stella 重新选材。", 409)
                # Renaming the output folder does not change the frozen inputs. Never
                # expose an entry that now overlaps the reserved output name, though.
                output = get_case_folder_names(db, self.root)["ai_answer"]
                if output != self.output:
                    reserved = _key(output)
                    overlap = any(_key(part) == reserved
                                  for entry in self.entries.values()
                                  if entry.relative.partition("/")[0] not in self.folders
                                  for part in entry.relative.split("/"))
                    _check(not overlap, "工作成果目录与已选材料重名，请在 Stella 重新选材。", 409)
            if item:
                self.verify_item(item)
        except (OSError, RuntimeError):
            raise HTTPException(409, CHANGED) from None

    def listing(self, offset=0):
        _check(offset < len(self.entries), "目录位置超出范围。")
        items, size = [], 0
        for number in range(offset + 1, len(self.entries) + 1):
            item = self.entries[number]
            items.append(dict(file_id=number, filename=item.relative, bytes=item.version[3]))
            size += len(item.relative)
            if size >= 6000 or len(items) >= 80:
                break
        end = offset + len(items)
        result = dict(total=len(self.entries), unreadable=self.unreadable, unsupported=self.unsupported,
                      next_offset=end if end < len(self.entries) else None, items=items)
        if self.folders and not offset:
            # Even a directory beyond the first page is reachable in one list call.
            result["folders"] = [dict(name=name, offset=start, count=count)
                                 for name, (_, _, start, count) in self.folders.items()]
        return result

    def fingerprint(self):
        # Bind the local review to these exact paths and versions, including additions.
        digest = hashlib.sha256(repr((self.case_id, self.root, self.identity, self.output)).encode())
        if self.folders:
            digest.update(repr(self.folders).encode())
        for entry in self.entries.values():
            digest.update(repr((entry.relative, entry.version)).encode())
        return digest.digest()

    @property
    def summary(self):
        note = f"授权调阅 {len(self.entries)} 份原件"
        if self.folders:
            note += f" · 本地文件夹 {len(self.folders)} 个"
        if self.unsupported or self.unreadable:
            note += f"（另有 {self.unsupported} 项格式不支持、{self.unreadable} 项无法访问）"
        return note


def prepare(db, case_id, request):
    paths = request.get("paths")
    _check(request.get("access") == ACCESS, "选材方式已更新，请重新打开任务中心并核对授权范围。", 409)
    _check(isinstance(paths, list) and 1 <= len(paths) <= 200
           and all(isinstance(p, str) and len(p) <= 2048 for p in paths),
           "请重新选择案件文件或子文件夹，最多勾选 200 项。")
    root = cf._bound_root(db, case_id)
    identity = _stat_version(root.stat())[:2]
    _check(request.get("binding") == _identity(case_id, root, identity), CHANGED, 409)
    output = get_case_folder_names(db, root)["ai_answer"]
    from .case_folder_materials import SUPPORTED
    supported = SUPPORTED | {".eml",".msg",".md"} if request.get("pleadings") is True else SUPPORTED
    selected = selection(root, output, paths, supported=supported)
    entries, unreadable, unsupported = _manifest(root, output, selected, supported=supported)
    excluded = request.get("exclude", [])
    if excluded:
        _check(isinstance(excluded,list) and all(isinstance(s,str) and s for s in excluded),
               "请核对排除的材料。")
        names = set(excluded)
        prefixes = tuple(s for s in names if s.endswith("/"))
        keep = (x for x in entries.values() if x.relative not in names and not x.relative.startswith(prefixes))
        entries = {i:replace(x,number=i) for i,x in enumerate(keep,1)}
    scope = Scope(case_id, root, identity, output, entries, unreadable, unsupported)
    _check(scope.entries, "所选范围未找到可用的原始材料，请核对文件格式及目录权限。")
    scope.verify(db)
    return scope


def _media(path):
    folder = "word/media/" if path.suffix.lower() == ".docx" else "xl/media/"
    with ZipFile(path) as archive:
        return [n for n in archive.namelist() if n.startswith(folder)
                and n.lower().endswith((".png", ".jpg", ".jpeg"))]


@contextmanager
def _original(scope, item, *, for_reading=False):
    """One verified, disposable copy per file operation. Never decode the original by path."""
    _check(item.version[3] <= (512 if item.suffix == ".pdf" else 100) * MiB, "该原件过大，请单独拆分。", 413)
    try:
        with tempfile.TemporaryDirectory(prefix="stella-case-read-") as work:
            path = Path(work) / item.name
            root, source = scope.source(item)
            _copy(root, source, path)
            if for_reading and item.suffix == ".doc":
                from .task_legacy_doc import convert_doc
                converted = Path(work) / "converted.docx"
                converted.write_bytes(convert_doc(path.read_bytes()))
                path = converted
            _check_office(path)
            if item.suffix == ".pdf":
                import fitz
                with _PDF_LOCK, fitz.open(path) as pdf:
                    _check(not pdf.needs_pass and len(pdf), "PDF 有密码或缺少有效页面。")
                    yield path, pdf
            else:
                yield path, None
    except HTTPException:
        raise
    except Exception:
        # Independent Office/PDF decoders can expose absolute local paths in exceptions.
        raise HTTPException(422, "原件不可读，请检查文件是否已变更、损坏或加密。") from None


def _text(path, pdf, page, parse_file):
    if pdf is not None:
        return pdf[page - 1].get_text(sort=True) or ""
    if path.suffix.lower() in cf.IMAGE_SUFFIXES:
        return ""
    parsed = parse_file(path, False)
    _check(not parsed.get("truncated") and not parsed.get("needs_ocr"), "未获得完整的原生文字。")
    return parsed.get("content") or ""


def _extract(scope, item, path, pdf, page, parse_file, *, search=False):
    pages = len(pdf) if pdf is not None else 1
    _check(page <= pages, "页码超出范围。")
    embedded = len(_media(path)) if path.suffix.lower() in (".docx", ".xlsx") else 0
    value = _PageText(_text(path, pdf, page, parse_file), pages, embedded)
    scope._cache.put(item, page, value, search=search)
    return value


def _part(item, page, offset, value):
    text = value.text
    _check(offset == 0 or offset < len(text), "正文起点超出范围。")
    data = dict(file_id=item.number, filename=item.relative, source_page=page, page_count=value.pages,
                embedded_images=value.embedded_images, next=None,
                text=text[offset:offset+TEXT_SIZE], offset=offset, total_chars=len(text))
    if offset + TEXT_SIZE < len(text):
        data["next"] = dict(file_id=item.number, page=page, offset=offset + TEXT_SIZE)
    elif page < value.pages:
        data["next"] = dict(file_id=item.number, page=page + 1)
    return data


def _read(scope, item, page, offset, image, parse_file):
    if not image:
        cached = scope._cache.get(item, page)
        if cached and cached.text.strip():
            return _part(item, page, offset, cached)
    with _original(scope, item, for_reading=True) as (path, pdf):
        return _page(scope, item, path, pdf, page, offset, image, parse_file)


def _page(scope, item, path, pdf, page, offset, image, parse_file):
    visual = pdf is not None or item.suffix in cf.IMAGE_SUFFIXES
    if image:
        media = _media(path) if path.suffix.lower() in (".docx", ".xlsx") else []
        pages = len(pdf) if pdf is not None else 1 if visual else len(media)
        _check(page <= pages, "页码或内嵌图片序号超出范围。")
        value = _PageText("", pages, len(media))
    else:
        value = scope._cache.get(item, page) or _extract(scope, item, path, pdf, page, parse_file)
    data = _part(item, page, offset, value)
    text = value.text
    if visual and (image or not text.strip()):
        data["image_jpeg"] = _jpeg(base64.b64decode(render_page(path, page - 1).partition(",")[2]))
    elif image:
        with ZipFile(path) as archive:
            data["image_jpeg"] = _jpeg(archive.read(media[page - 1]))
    elif not text.strip():
        data["notice"] = "未解析到正文，请核对原件或按序号查看可用的内嵌图片。"
    return data


def document(scope, args, db, parse_file):
    """Batch isolated reads without recopying a large original for each page."""
    index, page, offset = args.get("file_id"), args.get("page", 1), args.get("offset", 0)
    _check(type(index) is int and index in scope.entries and type(page) is int and page > 0
           and type(offset) is int and offset >= 0 and not set(args)-{"task_id","action","file_id","page","offset"},
           "请核对文件编号和续读位置。")
    item = scope.entries[index]
    scope.verify(db, item)
    parts, chars, size, images = [], 0, 0, 0
    with _original(scope, item, for_reading=True) as (path, pdf):
        # For Office documents the logical first page is text. Embedded images follow it.
        office = path.suffix.lower() in (".docx", ".xlsx")
        while True:
            embedded = office and page > 1
            piece = _page(scope, item, path, pdf, page-1 if embedded else page, offset, embedded, parse_file)
            if embedded:
                piece["embedded_image"] = page-1
                if piece["next"]:
                    piece["next"]["page"] = page+1
            elif office and not piece["next"] and piece["embedded_images"]:
                piece["next"] = dict(file_id=index, page=2)
            if pdf is not None and not offset and not piece.get("image_jpeg") and pdf[page-1].get_images():
                piece["image_jpeg"] = _jpeg(base64.b64decode(render_page(path, page-1).partition(",")[2]))
            parts.append(piece)
            chars += len(piece["text"])
            images += int(bool(piece.get("image_jpeg")))
            size += len(piece.get("image_jpeg", "")) + len(piece["text"].encode())
            more = piece.pop("next")
            if not more or len(parts)>=160 or images>=32 or size>=5*MiB or chars>=80000:
                break
            page, offset = more["page"], more.get("offset",0)
    scope.verify(db, item)
    first = parts.pop(0)
    return dict(first, next=more, _document_parts=parts)


def _search(scope, start, page, args, parse_file):
    """Literal native-text matches, no snippets or ranking. Every batch is resumable."""
    batch = "queries" in args
    _check(batch != ("query" in args), "请用 query 传一个词，或用 queries 批量检索。")
    words = args["queries"] if batch else [args["query"]]
    _check(isinstance(words, list) and 1 <= len(words) <= 8
           and all(isinstance(word, str) and word.strip() and len(word) <= 160 for word in words)
           and len(set(words)) == len(words), "请提供 1 至 8 个不重复的检索词，每词不超过 160 字。")
    patterns = [(word, re.compile(re.escape(word), re.IGNORECASE)) for word in words]
    matches, gaps = [], []
    result = dict(matches=matches, gaps=gaps, next=None,
                  notice="仅查原生文字，每页返回各词首次命中位置，图片和扫描内容可能漏检。")

    def limit():
        # Never split a page's matches across cursors or exceed the 80-row response limit.
        return len(matches) + len(gaps) + len(patterns) > 80 or time.monotonic() >= deadline

    deadline = time.monotonic() + 3
    for number in range(start, len(scope.entries) + 1):
        item = scope.entries[number]
        scope.verify_item(item)
        try:
            with ExitStack() as stack:
                original = None
                index = page
                while True:
                    value = scope._cache.get(item, index)
                    if value is None:
                        if original is None:
                            original = stack.enter_context(_original(scope, item, for_reading=True))
                        value = _extract(scope, item, *original, index, parse_file, search=True)
                    if not value.text.strip():
                        gaps.append(dict(file_id=number, page=index, reason="无原生文字"))
                    else:
                        for word, pattern in patterns:
                            match = pattern.search(value.text)
                            if match:
                                hit = dict(file_id=number, page=index, match_offset=match.start(), offset=max(0, match.start()-300))
                                if batch:
                                    hit["query"] = word
                                matches.append(hit)
                    if index == value.pages:
                        break
                    if limit():
                        result["next"] = dict(file_id=number, page=index+1)
                        break
                    index += 1
        except HTTPException as exc:
            if exc.status_code == 409:
                raise
            gaps.append(dict(file_id=number, reason="无法检索正文，请单独打开核对"))
        if result["next"]:
            break
        page = 1
        if number < len(scope.entries) and (number-start >= 99 or limit()):
            result["next"] = dict(file_id=number+1, page=1)
            break
    # An early hit may change while a later file is decoded, including on a warm cache.
    for checked in range(start, number + 1):
        scope.verify_item(scope.entries[checked])
    return result


def access(scope, args, db, parse_file):
    action = args.get("action")
    number, page, offset = args.get("file_id", 1), args.get("page", 1), args.get("offset", 0)
    _check(type(number) is int and type(page) is int and page > 0 and type(offset) is int and offset >= 0,
           "请核对原件编号、页码和文字位置。")
    fields = {"list": {"offset"}, "search": {"query", "queries", "file_id", "page"},
              "read": {"file_id", "page", "offset"}, "image": {"file_id", "page"}}
    _check(isinstance(action, str) and action in fields and set(args)-{"task_id","action"} <= fields[action],
           "请核对原件操作和参数。")
    _check(number in scope.entries, "编号不在本次原件清单内。", 403)
    item = scope.entries[number] if action in ("read","image") else None
    scope.verify(db, item)
    if action == "list":
        return scope.listing(offset)
    if action == "search":
        result = _search(scope, number, page, args, parse_file)
    else:
        _check("file_id" in args, "请传入清单中的 file_id。")
        result = _read(scope, item, page, offset, action == "image", parse_file)
    scope.verify(db, item)
    return result

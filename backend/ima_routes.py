"""Local task editor settings and read-only ima knowledge tools. No MCP access."""
import asyncio
from collections import OrderedDict
from datetime import date
import hashlib
import hmac
import json
import re
import secrets
import threading
import time

from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _today():
    return date.today()


def _quota_path():
    from .runtime_paths import resolve_runtime_directories
    return resolve_runtime_directories()[2] / "data" / "ima-subscription-quota.json"


def _preferences_path():
    from .runtime_paths import resolve_runtime_directories
    return resolve_runtime_directories()[2] / "data" / "ima-preferences.json"


_DEFAULTS = dict(semantic=True, scope="all", mode="ask", zoom="fit", cache=True)
_CHOICES = dict(scope=("all", "personal", "shared", "favorites"),
                mode=("ask", "quick", "precise", "study"), zoom=("fit", "actual"))


def _preferences(options):
    if not isinstance(options, dict) or not options or not options.keys() <= _DEFAULTS.keys():
        raise HTTPException(422, "请选择有效的检索偏好。")
    for key, value in options.items():
        if key in _CHOICES:
            if value not in _CHOICES[key]:
                raise HTTPException(422, "请检查检索范围、方式和阅读选项。")
        elif type(value) is not bool:
            raise HTTPException(422, "请检查检索开关。")
    return options


class _Preferences:
    def __init__(self):
        self.lock = threading.RLock()
        self.values = _DEFAULTS.copy()
        self.favorites = []
        self.loaded = False
        self.unreadable = False

    def read(self):
        with self.lock:
            if not self.loaded:
                try:
                    raw = json.loads(_preferences_path().read_bytes())
                    if not isinstance(raw, dict) or not isinstance(raw.get("favorites"), list):
                        raise ValueError
                    self.values.update(_preferences(raw.get("preferences")))
                    self.favorites = [key for key in raw["favorites"][:100]
                                      if isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key)]
                except FileNotFoundError:
                    pass
                except (OSError, ValueError, RecursionError, HTTPException):
                    # Authentication and recovery must remain available independently.
                    self.unreadable = True
                self.loaded = True
            return self.values.copy()

    def save(self, changes=None, favorite=None):
        from .workbuddy_connector import _atomic_write
        with self.lock:
            options = self.read()
            if changes:
                options.update(changes)
            keys = list(self.favorites)
            if favorite:
                if self.unreadable:
                    raise HTTPException(409, "请在 ima 设置中重新保存检索偏好，再设置常用库。")
                key, add = favorite
                if key in keys:
                    keys.remove(key)
                if add:
                    if len(keys) >= 100:
                        raise HTTPException(422, "常用知识库已达 100 个，请先取消部分常用。")
                    keys.append(key)
            path = _preferences_path()
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                _atomic_write(path, json.dumps(dict(preferences=options, favorites=keys)).encode())
            except OSError:
                raise HTTPException(500, "未能保存本机检索偏好。") from None
            self.values, self.favorites = options, keys
            self.unreadable = False
            return options


class _KeywordPages:
    """Share successful search_knowledge pages within a connector grant, never media."""

    def __init__(self):
        self.pages = OrderedDict()
        self.size = 0
        self.lock = threading.Lock()
        self.pending = {}
        self.subscription = threading.Lock()
        self.paused = {}
        self.generation = 0

    def clear(self):
        with self.lock:
            self.pages.clear()
            self.size = 0
            self.generation += 1

    def pause_day(self, fingerprint, mark=False):
        # Only a date and an opaque daily account tag survive a service restart.
        # The local day boundary permits a new attempt, it does not promise a reset.
        today = _today().isoformat()
        tag = hashlib.sha256(f"ima-quota/{today}/{fingerprint}".encode()).hexdigest()
        with self.lock:
            if self.paused.get("day") != today:
                try:
                    raw = json.loads(_quota_path().read_bytes())
                except (OSError, ValueError):
                    raw = {}
                tags = raw.get("accounts") if isinstance(raw, dict) and raw.get("day") == today else None
                valid = [x for x in tags if isinstance(x, str) and re.fullmatch("[a-f0-9]{64}", x)] if isinstance(tags, list) else []
                self.paused = {"day": today, "accounts": valid[-16:]}
            if mark and tag not in self.paused["accounts"]:
                from .workbuddy_connector import _atomic_write
                self.paused["accounts"] = (self.paused["accounts"] + [tag])[-16:]
                try:
                    path = _quota_path()
                    path.parent.mkdir(parents=True, exist_ok=True)
                    _atomic_write(path, json.dumps(self.paused).encode())
                except OSError:
                    pass  # A read-only runtime can still pause until this process exits.
            return today if tag in self.paused["accounts"] else ""

    def _get(self, key):
        now = time.monotonic()
        while self.pages and next(iter(self.pages.values()))[0] <= now:
            self.size -= len(self.pages.popitem(last=False)[1])
        if key in self.pages:
            return dict(json.loads(self.pages[key][1]), cached=True)

    def _store(self, key, page, generation):
        raw = json.dumps(page, ensure_ascii=False).encode()
        if len(raw) > 1024 * 1024:
            return
        with self.lock:
            if generation != self.generation:
                return
            self.pages[key] = (time.monotonic() + 900, raw)
            self.size += len(raw)
            while self.size > 8 * 1024 * 1024 or len(self.pages) > 192:
                self.size -= len(self.pages.popitem(last=False)[1])

    def search(self, owner, lib, term, cursor, stopped, account, cache=True):
        from . import ima_client as client
        from contextlib import nullcontext

        key = (owner, lib["kb"], term, cursor)
        subscription = lib.get("subscription", False)
        generation = None
        # Coalesce concurrent identical requests. Subscription misses are serialized
        # across editors, so no second request can leave after a quota response.
        while not stopped.is_set():
            with self.lock:
                if generation is None:
                    # A request already waiting when the user clears the cache
                    # must not repopulate it after the leading request finishes.
                    generation = self.generation
                cached = cache and self._get(key)
                if cached:
                    return cached
                active = self.pending.get(key)
                if not active:
                    self.pending[key] = threading.Event()
                    break
            active.wait(.2)
        else:
            raise client.ImaError("已停止查找资料。", "cancelled")
        try:
            with self.subscription if subscription else nullcontext():
                if stopped.is_set():
                    raise client.ImaError("已停止查找资料。", "cancelled")
                if account() != owner:
                    raise HTTPException(409, "连接已变化，请重新打开 ima 检索。")
                if subscription and self.pause_day(owner[-1]):
                    raise client.ImaError("订阅库今日检索次数已达上限，明天可再试。个人和共享库仍可查找。", "quota")
                try:
                    page = client.search(lib["kb"], term, cursor) if cursor else client.search(lib["kb"], term)
                except client.ImaError as exc:
                    if exc.code == "quota" and subscription and account() == owner:
                        self.pause_day(owner[-1], mark=True)
                        raise client.ImaError("订阅库今日检索次数已达上限，已暂停新请求。明天可再试。", "quota") from None
                    raise
                if account() != owner:
                    raise HTTPException(409, "账号已变化，结果未带入。")
                if cache:
                    self._store(key, page, generation)
                return page
        finally:
            with self.lock:
                self.pending.pop(key).set()


def _text(value, limit=256, optional=False):
    if (not isinstance(value, str) or len(value) > limit or "\x00" in value
            or (not optional and not value.strip())):
        raise HTTPException(422, "请检查检索条件、书目或问题长度。")
    return value.strip()


def _page(n):
    if type(n) is not int or not 1 <= n <= 100000:
        raise HTTPException(422, "请输入有效的正整数页码。")
    return n


def _page_meta(view):
    meta = {k: view[k] for k in ("page", "total", "printed", "ocr", "matched", "warning")}
    meta["highlights"] = view["highlights"][:32]
    return meta


class _ReaderPages:
    """Short, absolute lifetime for authorized raster pages. No URL, raw PDF, OCR text or query."""
    limit = 24 * 1024 * 1024
    ttl = 300

    def __init__(self):
        self.lock = threading.Lock()
        self.pages = OrderedDict()
        self.generation = 0
        self.timer = None

    @staticmethod
    def key(owner, ref, numbering, page, query):
        return owner, ref, numbering, page, hashlib.sha256(query.encode()).digest() if query else None

    def clear(self, book=None):
        with self.lock:
            self.generation += 1  # a late render must not undo a clear
            for key in list(self.pages):
                if book is None or key[:2] == book:
                    del self.pages[key]
            if not self.pages and self.timer:
                self.timer.cancel()
                self.timer = None

    def _purge(self):
        now = time.monotonic()
        for key, entry in list(self.pages.items()):
            if entry["until"] <= now:
                del self.pages[key]
        if self.pages and self.timer is None:
            delay = min(e["until"] for e in self.pages.values()) - now
            self.timer = threading.Timer(delay, self._expire)
            self.timer.daemon = True
            self.timer.start()

    def _expire(self):
        with self.lock:
            if self.timer is threading.current_thread():
                self.timer = None
                self._purge()

    def get(self, key):
        with self.lock:
            self._purge()
            entry = self.pages.get(key)
            if entry:
                self.pages.move_to_end(key)
            elif key[4] is None:
                # Back/forward may show the identical raster, never another
                # citation's mark or a corrected print-to-PDF mapping.
                for other, hit in reversed(self.pages.items()):
                    v = hit["view"]
                    same_page = (v["page"] == key[3] if key[2] == "pdf"
                                 else other[2:4] == key[2:4] and v["printed"] == str(key[3]))
                    if other[:2] == key[:2] and same_page:
                        entry = dict(hit, view=dict(v, highlights=[], warning="", pending=False,
                                                   ocr=False, matched=False))
                        break
            return self.generation, entry

    def put(self, key, generation, view):
        version = hashlib.sha256(repr(view.get("version")).encode()).digest()
        rows = []
        other = view.get("companion")
        if other:
            rows.append((self.key(*key[:2], "pdf", other["page"], ""), other))
        rows.append((key, view))
        with self.lock:
            if generation != self.generation:
                return None
            for k, entry in list(self.pages.items()):
                if k[:2] == key[:2] and entry["version"] != version:
                    del self.pages[k]
            for k, v in rows:
                if len(v["image"]) > self.limit:
                    continue
                # Keep only fields needed to display the page and finish a pending match.
                clean = dict(_page_meta(v), image=v["image"], pending=bool(v.get("pending")),
                             footer=v.get("footer", ""))
                self.pages[k] = dict(view=clean, version=version, stamp=secrets.token_hex(16),
                                     until=time.monotonic() + self.ttl)
                self.pages.move_to_end(k)
            while len(self.pages) > 16 or sum(len(e["view"]["image"]) for e in self.pages.values()) > self.limit:
                self.pages.popitem(last=False)
            self._purge()
            return self.pages.get(key)

    def complete(self, key, entry, result):
        with self.lock:
            self._purge()
            if self.pages.get(key) is not entry:
                return False
            # Replace, rather than mutate a result under a concurrent page read.
            self.pages[key] = dict(entry, view=dict(_page_meta(result), image=entry["view"]["image"]))
            return True


def _page_response(view, entry=None, cached=False):
    meta = _page_meta(view)
    if cached:
        meta["cached"] = True
    if view.get("pending"):
        if entry:
            meta["pending"] = entry["stamp"]
        else:
            meta["warning"] += "本次未完成 OCR，请核对原页。"
    return Response(view["image"], media_type="image/png", headers={
        **_HEADERS, "X-Stella-Page": json.dumps(meta, separators=(",", ":"))})


class _Shelf:
    """Only previously listed objects can reach file and native operations."""

    def __init__(self):
        self.lock = threading.Lock()
        self.refs = OrderedDict()
        self.receipts = OrderedDict()

    def put(self, owner, record):
        # Reuse a handle while browsing back and forth, even across search pages.
        key = (owner, record["kb"], record["kind"], record["id"], record["title"], record.get("subscription"))
        with self.lock:
            for ref, (expires, known, _) in reversed(self.refs.items()):
                if known == key and expires > time.monotonic():
                    return ref
            if len(self.refs) >= 2048:
                # Browsing a large catalog must not evict live receipt links.
                # At most 64 receipts x 12 refs are protected, never past expiry.
                now = time.monotonic()
                linked = {r for until, _, refs in self.receipts.values() if until > now for r in refs}
                # Keep the library handles used to start subsequent searches
                # in preference to individual results from previous searches.
                oldest = next(r for r in self.refs if r not in linked)
                victim = next((r for r, (until, _, item) in self.refs.items()
                               if until <= now or (r not in linked and item["kind"] != "library")), oldest)
                del self.refs[victim]
            ref = secrets.token_urlsafe(24)
            self.refs[ref] = (time.monotonic() + 7200, key, record)
            return ref

    def _lookup(self, owner, ref, kinds):
        expires, key, record = self.refs.get(_text(ref, 64), (0, (), None))
        if record and key[0] == owner and time.monotonic() < expires and record["kind"] in kinds:
            return record

    def get(self, owner, ref, kinds):
        with self.lock:
            record = self._lookup(owner, ref, kinds)
            if not record:
                raise HTTPException(409, "选材已失效或账号已变化，请清空后重新选择资料。")
            return record

    def receipt_books(self, owner, connection, record, refs=None):
        """Keep only the original handles. Replaying a receipt never renews a grant."""
        from .workbuddy_tasks import LIFETIME

        with self.lock:
            now = time.monotonic()
            while self.receipts and next(iter(self.receipts.values()))[0] <= now:
                self.receipts.popitem(last=False)
            saved = self.receipts.get(record)
            if refs is None:
                if not saved or saved[1] != connection:
                    return []
                refs = saved[2]
            elif saved and saved[1:] != (connection, refs):
                raise HTTPException(409, "这次检索已关联其他选材，请核对原检索记录。")
            books = []
            for ref in refs:
                item = self._lookup(owner, ref, ("file",))
                if not item or not item["pdf"] or not item["media"]:
                    if saved:
                        return []
                    raise HTTPException(409, "原 PDF 已失效或不可用，请重新选择。")
                books.append(dict(ref=ref, title=item["title"], kind="file", pdf=True))
            if not saved:
                self.receipts[record] = (now + LIFETIME, connection, refs)
                if len(self.receipts) > 64:
                    self.receipts.popitem(last=False)
            return books


def register(router, local_port, read_grant):
    shelf = _Shelf()
    keywords = _KeywordPages()
    preferences = _Preferences()
    guard = threading.Lock()
    active = 0
    changing = False
    revision = 0
    verified = None
    session_key = secrets.token_bytes(32)
    pdf_busy = threading.Lock()
    pages = _ReaderPages()
    ocr_busy = threading.BoundedSemaphore(2)
    native_busy = threading.Lock()
    catalog_busy = threading.BoundedSemaphore(2)
    hints_busy = threading.Lock()

    def handle(operation, data, binding, stopped):
        # Credentials are shared. Never let a pending keyword or media request
        # continue with a different account while a change is being committed.
        nonlocal changing, active
        writing = operation == "configure"
        with guard:
            if changing or (writing and active):
                raise HTTPException(409, "ima 正在处理请求，请稍后再试。", headers=_HEADERS)
            changing = writing
            active += 1
        try:
            return execute(operation, data, binding, stopped)
        finally:
            with guard:
                active -= 1
                if writing:
                    changing = False

    def execute(operation, data, binding, stopped):
        nonlocal verified
        from . import ima_client as client, ima_native as native
        from . import ima_pdf as pdf

        def account():
            token = read_grant(*binding)
            if not token:
                raise HTTPException(403, "请先在本机连接当前智能体。")
            return (binding, hashlib.sha256(token.encode()).digest(), revision, client.fingerprint())

        owner = account()

        session = hmac.digest(session_key, repr(owner).encode(), "sha256").hex()
        if operation != "status" and session != data.get("session"):
            raise HTTPException(409, "连接已变更，请重新打开 ima 检索。")

        def before_save():
            if stopped.is_set() or account() != owner:
                raise HTTPException(409, "连接已变化，请重新打开 ima 设置。")

        def connection(details=False):
            state = client.status()
            source = state.get("source", "local" if state["configured"] else "missing")
            result = dict(session=session, configured=state["configured"], source=source,
                          verified=bool(owner[-1] and verified and verified[0] == owner[-1]
                                        and time.monotonic() < verified[1]),
                          preferences=preferences.read(), native=native.available(),
                          subscriptionPaused=keywords.pause_day(owner[-1]) if owner[-1] else "")
            if details:
                from .case_embeddings import model_files_present
                result.update(preferencesUnreadable=preferences.unreadable,
                              workbuddy=bool(read_grant(binding[0], "workbuddy")),
                              semanticAvailable=model_files_present(),
                              nativeState="ready" if result["native"] else native.availability())
            return result

        def configure():
            nonlocal revision, verified, owner, session
            action = data.get("action")
            if action not in ("save", "auto", "disconnect"):
                raise HTTPException(422, "请选择有效的授权操作。")
            fields = {"action", "session"}
            client_id = api_key = ""
            if action == "save":
                fields.update(("client_id", "api_key"))
                client_id, api_key = (_text(data.get(key), 4096) for key in ("client_id", "api_key"))
            if not data.keys() <= fields:
                raise HTTPException(422, "请检查授权信息。")
            before_save()
            client.configure(action, client_id, api_key, before_save=before_save)
            revision += 1
            verified = None
            keywords.clear()
            pages.clear()
            with shelf.lock:
                shelf.refs.clear()
                shelf.receipts.clear()
            previous = owner
            owner = account()
            if owner[:2] != previous[:2]:
                raise HTTPException(409, "当前任务中心连接已变化，请重新打开。")
            session = hmac.digest(session_key, repr(owner).encode(), "sha256").hex()
            if action != "disconnect" and owner[-1]:
                verified = (owner[-1], time.monotonic() + 300)
            return connection(True)

        def favorite_key(kb):
            return hmac.digest(owner[-1].encode(), ("library/" + kb).encode(), "sha256").hex()

        def selected(kinds):
            return shelf.get(owner, data.get("ref"), kinds)

        def receipt_books():
            record = _text(data.get("record"), 32)
            editor = _text(data.get("binding"), 64)
            if not re.fullmatch("[a-f0-9]{32}", record) or not re.fullmatch("[a-f0-9]{64}", editor):
                raise HTTPException(422, "请核对原检索记录。")
            refs = None
            if operation == "remember-books":
                values = data.get("refs")
                if not isinstance(values, list) or not 1 <= len(values) <= 12:
                    raise HTTPException(422, "请选择 1 至 12 份 PDF。")
                refs = tuple(_text(ref, 64) for ref in values)
                if len(set(refs)) != len(refs):
                    raise HTTPException(422, "请勿重复选择同一份 PDF。")
            # The calling editor and WorkBuddy have independent connector grants.
            token = read_grant(binding[0], "workbuddy")
            if not token:
                if refs is None:
                    return {"items": []}
                raise HTTPException(403, "请先连接 WorkBuddy。")
            connection = (owner, hashlib.sha256(token.encode()).digest(), editor)
            items = shelf.receipt_books(owner, connection, record, refs)
            if read_grant(binding[0], "workbuddy") != token:
                raise HTTPException(409, "WorkBuddy 连接已变化，请重新打开检索。")
            return {"items": items}

        def present(item, kb):
            kind = item["kind"]
            record = dict(id=item["id"], kb=kb or item["id"], kind=kind, title=item["title"],
                          subscription="订阅" in item.get("base_type", ""),
                          media=item.get("media_id"), pdf=item.get("media_type") == 1
                          or item["title"].lower().endswith(".pdf"))
            row = dict(ref=shelf.put(owner, record), kind=kind, title=record["title"],
                        pdf=record["pdf"] and kind == "file", label=item.get("base_type", ""),
                        snippet=item.get("snippet", ""))
            if kind == "library":
                row["favorite"] = favorite_key(record["kb"]) in preferences.favorites
            return row

        def title_libraries(limit):
            refs = data.get("libraries")
            if not isinstance(refs, list) or not 1 <= len(refs) <= limit:
                raise HTTPException(422, "请选择有效的知识库批次。")
            return {_text(ref, 64): shelf.get(owner, ref, ("library",)) for ref in refs}

        def titles():
            semantic = data.get("semantic", False)
            if type(semantic) is not bool:
                raise HTTPException(422, "请选择有效的书名检索方式。")
            libraries = title_libraries(client.TITLE_BATCH)
            query = _text(data.get("query"), 120)
            selected_libs = {lib["id"]: lib for lib in libraries.values()}

            def lookup_page(kb, term):
                # ThreadPoolExecutor workers do not inherit the route's context.
                with client.bound_account(owner[-1]):
                    return keywords.search(owner, selected_libs[kb], term, "", stopped, account, preferences.read()["cache"])

            if not catalog_busy.acquire(False):
                raise HTTPException(429, "正在查找其他资料，请稍后继续。")
            try:
                options = {"semantic": True} if semantic else {}
                result = client.find_titles(list(libraries.values()), query, stopped.is_set, lookup_page=lookup_page, **options)
            finally:
                catalog_busy.release()
            by_id = {shelf.get(owner, ref, ("library",))["id"]: ref for ref in libraries}
            rows = []
            for item in result["items"]:
                kb = item["kb_id"]
                if kb in by_id and item["kind"] == "file":
                    row = dict(present(item, kb), library=by_id[kb], score=item["score"], snippet="")
                    if semantic:
                        row["similarity"] = item["similarity"]
                    rows.append(row)
            response = dict(items=rows, failed=result["failed"], truncated=result["truncated"])
            if result.get("cached"):
                response["cached"] = result["cached"]
            if semantic:
                response["semantic"] = result["semantic"]
            return response

        def title_hints():
            query = _text(data.get("query"), 120)
            libraries = title_libraries(100)
            refs = data.get("refs", [])
            if not isinstance(refs, list) or len(refs) > 96:
                raise HTTPException(422, "本页最多匹配 96 份资料。")
            files = {_text(ref, 64): shelf.get(owner, ref, ("file",)) for ref in refs}
            by_id = {lib["id"]: ref for ref, lib in libraries.items()}
            if any(item["kb"] not in by_id for item in files.values()):
                raise HTTPException(422, "请选择本页知识库内的资料。")

            def rank(items):
                if not items:
                    return [], "skipped"
                rows = [dict(ref=ref, title=item["title"]) for ref, item in items.items()]
                return client.rank_titles(query, rows, stopped.is_set)

            if not hints_busy.acquire(False):
                raise HTTPException(429, "正在匹配书名，请稍后继续。")
            try:
                matched, lib_status = rank(libraries)
                hits, file_status = rank(files)
            finally:
                hints_busy.release()
            # Never renew an expired handle or issue a new one from a title match.
            for ref in libraries:
                shelf.get(owner, ref, ("library",))
            rows = []
            for hit in hits:
                ref = hit["ref"]
                item = shelf.get(owner, ref, ("file",))
                rows.append(dict(ref=ref, kind="file", title=item["title"], pdf=item["pdf"],
                                 label="", snippet="", library=by_id[item["kb"]],
                                 score=hit["score"], similarity=hit["similarity"]))
            statuses = (lib_status, file_status)
            status = next(s for s in ("used", "unavailable", "skipped") if s in statuses)
            return dict(libraries=[hit["ref"] for hit in matched], items=rows, semantic=status)

        def listing():
            cursor = _text(data.get("cursor", ""), 2048, True)
            scope = []
            if operation == "libraries":
                batch = client.libraries(_text(data.get("query", ""), 120, True), cursor)
                kb = ""
            else:
                parent = selected(("library", "folder"))
                kb = parent["kb"]
                if operation == "browse":
                    batch = client.browse(kb, parent["id"] if parent["kind"] == "folder" else "", cursor)
                else:
                    refs = data.get("within", [])
                    if not isinstance(refs, list) or len(refs) > 12:
                        raise HTTPException(422, "单次最多选择 12 项资料。")
                    scope = [shelf.get(owner, ref, ("file", "folder")) for ref in refs]
                    if any(item["kb"] != kb for item in scope) or parent["kind"] != "library":
                        raise HTTPException(422, "请在选定的知识库中检索。")
                    batch = keywords.search(owner, parent, _text(data.get("query"), 256), cursor, stopped, account,
                                            preferences.read()["cache"])
                    for ref in refs:
                        shelf.get(owner, ref, ("file", "folder"))
                # A slow lookup may cross expiry. Do not issue fresh handles from it.
                selected(("library", "folder"))
            rows = []
            for item in batch["items"]:
                kind = item["kind"]
                if scope and not any(
                    (s["kind"] == "file" and kind == "file" and s["id"] == item["id"]) or
                    (s["kind"] == "folder" and s["id"] == item.get("parent_folder_id")) for s in scope
                ):
                    continue
                rows.append(present(item, kb))
            result = {"items": rows, "more": batch["more"], "cursor": batch["cursor"]}
            if batch.get("cached"):
                result["cached"] = True
            return result

        def run():
            nonlocal verified
            if operation in ("status", "settings"):
                return connection(operation == "settings")
            if operation == "check":
                client.libraries("", "")
                before_save()
                verified = (owner[-1], time.monotonic() + 300)
                return connection(True)
            if operation == "configure":
                return configure()
            if operation == "preferences":
                changes = _preferences(data.get("preferences"))
                before_save()
                options = preferences.save(changes)
                if not options["cache"]:
                    keywords.clear()
                    pages.clear()
                return {"preferences": options}
            if operation == "favorite":
                library = selected(("library",))
                enabled = data.get("favorite")
                if type(enabled) is not bool:
                    raise HTTPException(422, "请确认是否设为常用。")
                before_save()
                preferences.save(favorite=(favorite_key(library["kb"]), enabled))
                return {"favorite": enabled}
            if operation == "clear-cache":
                before_save()
                keywords.clear()
                pages.clear()
                return {"cleared": True}
            if operation in ("libraries", "browse", "search"):
                return listing()
            if operation == "titles":
                return titles()
            if operation == "title-hints":
                return title_hints()
            if operation in ("remember-books", "recall-books"):
                return receipt_books()
            if operation in ("preview", "read-page", "read-marks", "verify", "prefill", "goto", "capture"):
                item = selected(("file",))
                if not item["pdf"]:
                    raise HTTPException(422, "请先选择一本 PDF。")
            if operation in ("launch", "prefill", "goto", "capture"):
                if not native_busy.acquire(False):
                    raise HTTPException(409, "正在操作 ima 阅读器，请稍后再试。")
                try:
                    if operation == "launch":
                        return native.launch()
                    if operation == "goto":
                        return native.go_to(item["title"], _page(data.get("page")))
                    question = _text(data.get("question"), 4000)
                    proof = hmac.digest(session_key, (session + data["ref"] + question).encode(), "sha256").hex()
                    if operation == "capture":
                        if data.get("proof") != proof:
                            raise HTTPException(409, "请先从当前书目预填同一问题。")
                        return native.capture(item["title"], question)
                    return dict(native.prefill(item["title"], question), proof=proof)
                finally:
                    native_busy.release()
            if operation not in ("verify", "preview", "read-page", "read-marks"):
                raise HTTPException(404, "没有这项 ima 操作。")
            progressive = False
            if operation == "verify":
                start, end = _page(data.get("start")), _page(data.get("end"))
                numbering, match = data.get("numbering"), data.get("match")
                query = _text(data.get("query"), 256)
                if not (0 <= end - start < 10 and numbering in ("print", "pdf") and match in ("any", "all", "phrase", "paragraph", "related")):
                    raise HTTPException(422, "请选择匹配方式和连续的 1 至 10 页。")
            else:
                page = _page(data.get("page"))
                if operation in ("read-page", "read-marks"):
                    numbering = data.get("numbering", "pdf")
                    query = _text(data.get("query", ""), 256, True)
                    if numbering not in ("print", "pdf"):
                        raise HTTPException(422, "请选择 PDF 页序或印刷页。")
                    key = pages.key(owner, data["ref"], numbering, page, query)
                    progressive = data.get("progressive") is True and preferences.read()["cache"]
                    if progressive and operation == "read-page" and data.get("refresh") is True:
                        pages.clear(key[:2])
                    generation, entry = pages.get(key) if progressive else (None, None)
                    if operation == "read-marks":
                        if not entry or entry["stamp"] != data.get("stamp"):
                            raise HTTPException(410, "书页已过期，请重新读取原文。")
                        if not entry["view"].get("pending"):
                            return _page_meta(entry["view"])
                        if not ocr_busy.acquire(False):
                            raise HTTPException(429, "文字识别正在忙，请直接核对原页。")
                        try:
                            result = pdf.finish_marks(entry["view"], query)
                            before_save()
                            selected(("file",))
                            if not pages.complete(key, entry, result):
                                raise HTTPException(410, "书页已更新，请重新读取原文。")
                            return _page_meta(result)
                        finally:
                            ocr_busy.release()
                    if entry:
                        return _page_response(entry["view"], entry, cached=True)
            if not item["media"]:
                raise HTTPException(409, "原件暂不可用。")
            if not pdf_busy.acquire(False):
                raise HTTPException(429 if operation == "read-page" and progressive else 409,
                                    "正在核对其他书页，请稍后再试。")
            try:
                media = client.media(item["media"])
                if stopped.is_set() or account() != owner:
                    raise HTTPException(409, "选材已变化，请重新选择。")
                selected(("file",))
                if operation == "preview":
                    return Response(pdf.preview(media, page, stopped.is_set), media_type="image/png", headers=_HEADERS)
                if operation == "read-page":
                    options = {"defer_ocr": True} if progressive else {}
                    view = pdf.reader_page(media, page, numbering, query, stopped.is_set, **options)
                    if progressive and preferences.read()["cache"]:
                        before_save()
                        selected(("file",))
                        entry = pages.put(key, generation, view)
                    return _page_response(view, entry)
                return pdf.verify(media, start, end, numbering, query, match, stopped.is_set)
            finally:
                pdf_busy.release()

        try:
            with client.bound_account(owner[-1]):
                result = run()
            if account() != owner:
                raise HTTPException(409, "账号已变化，结果未带入。")
            if operation in ("verify", "preview", "read-page", "read-marks"):
                selected(("file",))
            if operation == "libraries":
                verified = (owner[-1], time.monotonic() + 300)
            return result
        except client.ImaError as exc:
            if exc.code in ("auth", "missing") and operation != "configure":
                verified = None
                keywords.clear()
                pages.clear()
            elif exc.code in ("restricted", "changed"):
                pages.clear()
            error = {"detail": str(exc), "code": exc.code}
            if exc.code == "quota":
                error["subscriptionPaused"] = keywords.pause_day(owner[-1])
            return JSONResponse(error, headers=_HEADERS,
                                status_code={"auth": 401, "restricted": 403, "changed": 409, "query": 422,
                                             "rate_limit": 429, "quota": 429}.get(exc.code, 502))
        except (pdf.PdfError, native.NativeError) as exc:
            if operation in ("verify", "preview", "read-page"):
                pages.clear((owner, data.get("ref")))
            raise HTTPException(422, str(exc), headers=_HEADERS) from None

    @router.post("/api/ima/{operation}")
    async def ima_tool(operation: str, request: Request, response: Response):
        port = local_port(request, browser=True)
        headers = request.headers
        agent = headers.get("x-stella-agent")
        if (headers.get("x-stella-tasks") != "1" or request.scope.get("stella.phone")
                or headers.get("sec-fetch-site", "same-origin") != "same-origin"
                or agent not in ("codex", "workbuddy", "kimi", "harness")):
            raise HTTPException(403, "请从本机 AI 扩展任务中心打开 ima。")
        length = headers.get("content-length", "")
        if not length.isdigit() or len(length) > 5 or int(length) > 32768:
            raise HTTPException(413, "本次检索内容过长。")
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, RecursionError):
            raise HTTPException(422, "请重新选择资料。") from None
        response.headers.update(_HEADERS)
        stopped = threading.Event()
        job = asyncio.create_task(run_in_threadpool(handle, operation, data, (port, agent), stopped))
        try:
            while not job.done():
                await asyncio.wait([job], timeout=0.3)
                if not job.done() and await request.is_disconnected():
                    stopped.set()
                    break
            return await job
        finally:
            stopped.set()

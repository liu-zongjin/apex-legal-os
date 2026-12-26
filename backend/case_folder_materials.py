"""Request-scoped, read-only access to a bound case. No model-supplied paths."""
from __future__ import annotations

from contextlib import nullcontext
import hashlib
import os
import secrets
import sqlite3
import stat
import tempfile
import time
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException

from . import ai_context, ai_input, case_files as cf
from .case_automation import case_folder_lock, case_work_product_names, get_case_folder_names
from .case_visualization import _copy_verified_source, _stat_version
from .file_vision import VISUAL_SUFFIXES

SUPPORTED = cf.SUPPORTED_AI_SUFFIXES | {'.csv'}
MiB = 1024 * 1024
INITIAL_IMAGES = 5
FOLLOWUP_IMAGES = 4
MAX_SMART_IMAGES = 12
FOLLOWUP_SECONDS = 60
# Soft stops for automatic expansion, not a quote for the final answer or OCR.
FOLLOWUP_COST = {'CNY': .10, 'USD': .015}
# A short-lived, one-use challenge, scoped to the actual files and pages shown.
# Never accept the explicit-selection route's general OCR flag for a whole folder.
_pending = {}


@dataclass(frozen=True)
class Entry:
    number: int
    relative: str
    version: tuple

    @property
    def name(self):
        return Path(self.relative).name

    @property
    def suffix(self):
        return Path(self.relative).suffix.lower()

    def row(self, text, locator, index=0):
        return dict(relative_path=self.relative, display_name=self.name, chunk_index=index,
                    chunk_text=text, locator=locator)


def _key(name):
    return unicodedata.normalize('NFC', name).casefold()


def selection(root, output, paths, *, supported=SUPPORTED):
    """Validate each explicit selection without enumerating any directory.

    None is reserved for the exact whole-case sentinel. A trailing slash
    declares a directory, so replacing a file by a directory cannot widen it.
    """
    if paths == ['__CASE_ROOT__']:
        return None
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        raise HTTPException(400, '请选择有效的案件文件或文件夹')
    excluded = {_key(name) for name in case_work_product_names(output)}
    selected = {}
    for token in sorted(set(paths)):
        folder = token.endswith('/')
        name = token[:-1] if folder else token
        parts = name.split('/')
        if (name == '__CASE_ROOT__' or '\\' in name or '\x00' in name or name != name.strip()
                or Path(name).anchor or any(not p or p.startswith(('.', '~$')) or _key(p) in excluded
                                            or (os.name == 'nt' and ':' in p) for p in parts)):
            raise HTTPException(400, '所选路径无效，不能混选整案、隐藏项或办案成果')
        path = root
        ancestry = []
        try:
            for part in parts:
                path = path / part
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise HTTPException(400, '不能选择链接或链接下的文件')
                # Case- and normalization-insensitive volumes can expose the
                # same folder under several spellings. Keep genuinely separate
                # A/ and a/ on case-sensitive disks, and preserve the UI path.
                ancestry.append((info.st_dev, info.st_ino, _key(part)) if info.st_ino else path)
            if path.resolve(strict=True) != path:
                raise HTTPException(400, '不能选择链接或案件目录外的文件')
        except (OSError, RuntimeError) as exc:
            raise HTTPException(409, '所选文件或文件夹已变更或不可访问，请重新选择') from exc
        if folder:
            if not stat.S_ISDIR(info.st_mode):
                raise HTTPException(400, '所选文件夹无效，请重新选择')
        elif not stat.S_ISREG(info.st_mode) or path.suffix.lower() not in supported:
            raise HTTPException(400, '所选文件格式不支持或缺少文件夹标记，请重新选择')
        selected.setdefault(ancestry[-1], (token, _stat_version(info), ancestry[:-1]))
    # Check every submitted item before removing redundancies, independent of order.
    return tuple((token, version) for token, version, parents in selected.values()
                 if not any(parent in selected for parent in parents))


def _manifest(root, output, selected=None, *, supported=SUPPORTED):
    # A separately selected local directory has no reserved case output folders.
    excluded = {_key(s) for s in case_work_product_names(output)} if output is not None else set()
    entries, unreadable, unsupported = [], 0, 0
    pending = [root] if selected is None else []
    for token, version in selected or ():
        if token.endswith('/'):
            pending.append(root / token)
        else:
            entries.append((token, version))
    while pending:
        directory = pending.pop()
        try:
            if directory.resolve(strict=True) != directory:
                unreadable += 1
                continue
            with os.scandir(directory) as children:
                for item in children:
                    if item.name.startswith(('.', '~$')) or _key(item.name) in excluded:
                        continue
                    try:
                        if item.is_symlink() or getattr(os.path, 'isjunction', lambda path: False)(item.path):
                            continue
                        if output is None:
                            info = item.stat(follow_symlinks=False)
                            if (getattr(info, 'st_file_attributes', 0) & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_REPARSE_POINT)
                                    or getattr(info, 'st_flags', 0) & stat.UF_HIDDEN):
                                continue
                        if item.is_dir(follow_symlinks=False):
                            pending.append(Path(item.path))
                        elif item.is_file(follow_symlinks=False):
                            path = Path(item.path)
                            if path.suffix.lower() not in supported:
                                unsupported += 1
                                continue
                            relative = path.relative_to(root).as_posix()
                            if '\\' in relative or relative.strip() != relative:
                                unreadable += 1
                                continue
                            entries.append((relative, _stat_version(item.stat(follow_symlinks=False))))
                    except OSError:
                        unreadable += 1
        except (OSError, RuntimeError):
            unreadable += 1
    entries.sort(key=lambda pair: pair[0].casefold())
    return {i: Entry(i, name, version) for i, (name, version) in enumerate(entries, 1)}, unreadable, unsupported


def _copy(root, item, destination):
    path = root / item.relative
    if path.resolve(strict=True) != path or not stat.S_ISREG(path.lstat().st_mode):
        raise HTTPException(409, '案件文件已替换，请重新检索')
    digest = hashlib.sha256()
    _copy_verified_source(path, item.version, destination, digest=digest)
    # Existing index freshness checks use the original size and mtime.
    os.utime(destination, ns=(item.version[2], item.version[2]))
    return digest.hexdigest()


def _check_office(path):
    if path.suffix.lower() in ('.docx', '.xlsx'):
        with zipfile.ZipFile(path) as archive:
            if sum(info.file_size for info in archive.infolist()) > 128 * MiB:
                raise ValueError('文档展开后过大')


def _document_head(path):
    """Use the same Word paragraph and table order as the final extraction."""
    if path.suffix.lower() != '.docx':
        from .case_timeline_discovery import _content_head
        return _content_head(path)
    from xml.etree.ElementTree import ParseError
    from .file_text import read_docx_blocks
    chunks, remaining = [], 5000
    try:
        for block in read_docx_blocks(path):
            chunks.append(block.text[:remaining])
            remaining -= len(chunks[-1]) + 1
            if remaining <= 0:
                break
    except (LookupError, ParseError, RuntimeError) as exc:
        raise ValueError('无法预读 Word 文档') from exc
    return '\n'.join(chunks)


class Materials:
    def __init__(self, db, case_id, question, model, mode, grant, parse_file, call_ai, progress, paths):
        self.db, self.case_id = db, int(case_id)
        self.question, self.model, self.full = question, model, mode == 'full'
        self.parse_file, self.call_ai, self.progress = parse_file, call_ai, progress
        self.root = cf._bound_root(db, self.case_id)
        self.identity = _stat_version(self.root.stat())[:2]
        self.output = get_case_folder_names(db, self.root)['ai_answer']
        self.selected = selection(self.root, self.output, paths)
        self.entries, self.unreadable, self.unsupported = _manifest(self.root, self.output, self.selected)
        if not self.entries:
            if grant and grant != 'declined':
                raise HTTPException(409, '已授权的扫描页不在所选范围内，请重新确认')
            raise HTTPException(422, '所选范围未找到可用的原始材料，请核对文件格式及目录权限')
        self.grant = grant
        self.scope = (self.case_id, self.root, self.identity, self.selected, model, mode,
                      hashlib.sha256(question.encode()).digest())
        self.authorized, self.pending = {}, {}
        self.failures, self.inspected = {}, {}
        self.deferred = {}
        self.started = time.monotonic()
        self.visual_limit = 100 if self.full else INITIAL_IMAGES
        self.followup = False
        self.stop_reason = ''
        self.page_counts, self.warnings, self.trace = {}, [], []
        self.opened, self.cached, self.probed = set(), set(), set()
        self.vision = self.ocr = self.visual_attempts = self.skipped = self.partial = 0
        self.checked_pages = self.copied_bytes = self.indexed = self.grep_count = self.head_count = 0
        self.clues = {}
        self.issue_terms = []
        self.spread_pages = False
        self.date_source = None
        self.date_labels = ''
        self.scan_probes = 0
        self.scan_phrase = ''
        self.shape_pages = 0
        self.shape_target = None
        self.shape_selection = None
        self._text_samples = self._head_samples = None
        self._last_lookup = None
        self.name_refs = set()
        self.digests = {}

    def consume(self):
        if not self.grant or self.grant == 'declined':
            return
        proposal = _pending.pop(self.grant, None)
        if not proposal or proposal[0] < time.monotonic() or proposal[1] != self.scope:
            raise HTTPException(409, '本次扫描页授权已失效，请重新提问')
        lookup = {entry.relative: entry for entry in self.entries.values()}
        for original, pages in proposal[2]:
            current = lookup.get(original.relative)
            if not current or current.version != original.version:
                raise HTTPException(409, '待识读文件已变更，请重新确认扫描页')
            self.authorized[current.number] = pages
        self.shape_pages, self.shape_selection = proposal[3]
        self.visual_limit = max(self.visual_limit, sum(map(len, self.authorized.values())))

    def confirm(self):
        if not self.pending:
            return
        if self.grant:
            self.skipped += sum(len(p) for p in self.pending.values())
            self.warnings.append('未获本次授权的扫描页已跳过，未发送至云端 OCR。')
            return
        now = time.monotonic()
        for key, (until, *_) in list(_pending.items()):
            if until < now:
                del _pending[key]
        if len(_pending) >= 32:
            _pending.pop(next(iter(_pending)))
        key = secrets.token_urlsafe(24)
        plan = [(self.entries[n], sorted(pages)) for n, pages in self.pending.items()]
        _pending[key] = (now + 600, self.scope, plan, (self.shape_pages, self.shape_selection))
        raise HTTPException(409, {'code': 'CASE_OCR_CONSENT_REQUIRED',
                                  'files': [{'name': entry.relative, 'pages': pages} for entry, pages in plan],
                                  'grant': key})

    def check_binding(self):
        with self.db() as conn:
            row = conn.execute('SELECT real_path FROM case_manager_folder_bindings WHERE case_id=?',
                               (self.case_id,)).fetchone()
        if (not row or row[0] != str(self.root) or self.root.is_symlink()
                or not self.root.is_dir() or _stat_version(self.root.stat())[:2] != self.identity
                or get_case_folder_names(self.db, self.root)['ai_answer'] != self.output):
            raise HTTPException(409, '案件文件夹绑定已变化，请重新提问')

    def check_selection(self):
        if self.selected is None:
            return
        try:
            current = selection(self.root, self.output, [name for name, _ in self.selected])
        except HTTPException as exc:
            raise HTTPException(409, '所选文件或文件夹已变更，请重新提问') from exc
        if current != self.selected:
            raise HTTPException(409, '所选文件或文件夹已变更，请重新提问')

    def verify(self, item=None, *, before_upload=False):
        self.check_binding()
        if item is None or before_upload:
            self.check_selection()
        try:
            for n in ([item.number] if item else self.opened | self.name_refs):
                source = self.entries[n]
                path = self.root / source.relative
                if path.resolve(strict=True) != path or _stat_version(path.stat()) != source.version:
                    raise HTTPException(409, '材料在检索期间已变化，请重新提问')
        except (OSError, RuntimeError) as exc:
            raise HTTPException(409, '材料在检索期间已移除或替换，请重新提问') from exc

    def verify_answer(self):
        if not self.full:
            self.verify()
            return
        # Recheck even paths that did not exist at the start. A new amendment
        # in a subfolder invalidates a whole-case coverage claim.
        self.check_binding()
        self.check_selection()
        if _manifest(self.root, self.output, self.selected) != (self.entries, self.unreadable, self.unsupported):
            raise HTTPException(409, '全卷审阅期间案件目录或材料已变更，请重新提问。')

    def snapshot(self, item, folder, *, probe=False):
        self.verify(item)
        if not self.full:
            folder = Path(folder) / str(item.number)
            folder.mkdir(exist_ok=True)
            if item.number in self.opened or item.number in self.probed:
                if not probe:
                    self.opened.add(item.number)
                return folder / item.name
        size = item.version[3]
        if size > (512 if item.suffix == '.pdf' else 100) * MiB:
            raise ValueError('单份材料过大')
        if not self.full and self.copied_bytes + size > 768 * MiB:
            raise ValueError('已达本次按需读取字节额度')
        target = Path(folder) / item.name
        self.digests[item.number] = _copy(self.root, item, target)
        self.copied_bytes += size
        (self.probed if probe else self.opened).add(item.number)
        return target

    def cache_hits(self, terms):
        """Search valid existing extractions, including paths late in the tree."""
        if self._last_lookup and self._last_lookup[0] == tuple(terms):
            return self._last_lookup[1]
        current = {item.relative: item for item in self.entries.values()}
        scores = {}
        query = """SELECT relative_path,size_bytes,mtime_ns,extracted_text
            FROM case_manager_local_file_index WHERE case_id=?
            AND parser_version=CASE WHEN lower(relative_path) LIKE '%.docx' THEN ? ELSE ? END
            AND extraction_status='ready'"""
        # Never fetch cached text from unselected subtrees. Chunk large
        # selections below SQLite's host-parameter limit on older systems.
        names = list(current)
        bounded = self.selected is not None or len(names) <= 400
        with self.db() as conn:
            for start in range(0, len(names), 400) if bounded else (0,):
                subset = names[start:start + 400] if bounded else []
                clause = ' AND relative_path IN (' + ','.join('?' for _ in subset) + ')' if subset else ''
                versions = [cf.DOCX_PARSER_VERSION, cf.PARSER_VERSION]
                for row in conn.execute(query + clause, [self.case_id, *versions, *subset]):
                    item = current.get(row[0])
                    if not item or (row[1], row[2]) != (item.version[3], item.version[2]):
                        continue
                    text = row[3].casefold()
                    scores[item.number] = sum(term in text for term in terms)
        self.indexed = len(scores)
        self._last_lookup = (tuple(terms), scores)
        return scores

    def case_clues(self, terms):
        # Only use case-hub metadata to rank current source paths. Never treat a
        # generated timeline, database entry or party name as original evidence.
        from .case_workflows import CaseWorkflowService
        service = CaseWorkflowService(self.db, None, None)
        timeline, _ = service.brief_records(self.case_id)
        for event in timeline.get('timeline_events', []):
            if event.get('review_status') == 'excluded':
                continue
            text = ' '.join(str(event.get(key) or '') for key in ('topic', 'description', 'date_text', 'actors'))
            if any(t in text.casefold() for t in terms):
                for ref in event.get('evidence', []):
                    self.clues[ref.get('path')] = 3
        names = [str(p['name']) for p in service.parties(self.case_id)
                 if p.get('name') and str(p['name']) in self.question]
        for entry in self.entries.values():
            if any(name in entry.relative for name in names):
                self.clues[entry.relative] = self.clues.get(entry.relative, 0) + 2
        if self.clues:
            self.trace.append('本案当事人及时间轴仅用于定位线索，依据来自调阅的原件。')

    def statement_clues(self, focus, opaque, terms):
        """Check a small number of unlabelled files if named sources fell short."""
        from .case_folder_focus import EVIDENCE_LIST, SECONDARY, addressed_to, issue_strength
        from .case_page_reader import local_scan_head
        speaker, issue = focus or ('', '')

        matches = {}

        def add(n, text):
            name = self.entries[n].name
            if SECONDARY.search(name) or EVIDENCE_LIST.search(name) or addressed_to(speaker, text):
                return False
            if not speaker:
                count = sum(t in text for t in terms)
                if count:
                    matches[n] = max(matches.get(n, 0), count)
                return count >= 3
            strength = issue_strength(issue, text)
            actor = speaker in text
            if strength or (actor and any(t in text for t in self.issue_terms)):
                matches[n] = max(matches.get(n, 0), 5 * strength + 12 * actor)
                return bool(actor and strength)
            return False

        for n in self.grep(self.issue_terms or terms):
            if n not in self.opened and add(n, self._text_samples[n]):
                return [n]
        candidates = []
        remaining = 8 * MiB
        for n, item in self.entries.items():
            if (n not in self.opened and (item.suffix in VISUAL_SUFFIXES or item.suffix == '.docx')
                    and item.version[3] <= remaining and opaque.fullmatch(Path(item.name).stem)):
                candidates.append(n)
                remaining -= item.version[3]
                if len(candidates) == 4:
                    break
        if len(candidates) == 1 and not matches:
            return candidates
        for n in candidates:
            item = self.entries[n]
            try:
                path = self.snapshot(item, self.work, probe=True)
                _check_office(path)
                text = _document_head(path) if item.suffix in {'.pdf', '.docx'} else ''
                if add(n, ''.join(text.casefold().split())):
                    break
                if item.suffix in VISUAL_SUFFIXES and self.scan_probes < 2:
                    self.scan_probes += 1
                    if add(n, ''.join(local_scan_head(path).casefold().split())):
                        break
            except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
                self.warnings.append('部分未标明内容的材料无法预读，须核对原件。')
        return sorted(matches, key=matches.get, reverse=True)[:2]

    def search_heads(self, terms):
        if not terms:
            return []
        self.check_binding()
        if self._head_samples is not None:
            return self._matches(self._head_samples, terms)
        self._head_samples = {}
        with tempfile.TemporaryDirectory(prefix='stella-case-headers-') as folder:
            for item in self.entries.values():
                if self.head_count >= 160 or self.copied_bytes > 64 * MiB:
                    self.warnings.append('仅检查了部分文档开头，其他材料仍须核对。')
                    break
                if item.suffix not in {'.docx', '.pdf'} or item.version[3] > 4 * MiB:
                    continue
                path = Path(folder) / item.name
                try:
                    _copy(self.root, item, path)
                    self.copied_bytes += item.version[3]
                    self.head_count += 1
                    _check_office(path)
                    self._head_samples[item.number] = ''.join(_document_head(path).casefold().split())
                except (OSError, ValueError, zipfile.BadZipFile):
                    self.unreadable += 1
                finally:
                    path.unlink(missing_ok=True)
        return self._matches(self._head_samples, terms)

    @staticmethod
    def _matches(samples, terms, min_hits=1):
        matches = []
        for n, text in samples.items():
            score = sum(term in text for term in terms)
            if score >= min_hits:
                matches.append((-score, n))
        return [n for _, n in sorted(matches)]

    def grep(self, terms, min_hits=1):
        from .case_visualization import _open_regular_read
        if not terms:
            return []
        self.check_binding()
        if self._text_samples is not None:
            return self._matches(self._text_samples, terms, min_hits)
        self._text_samples = {}
        used = 0
        for n, item in self.entries.items():
            if item.suffix not in {'.txt', '.md', '.csv'} or item.version[3] > 256 * 1024:
                continue
            if used + item.version[3] > 16 * MiB or self.grep_count >= 20000:
                self.warnings.append('本轮纯文本检索达到读取额度。')
                break
            path = self.root / item.relative
            try:
                if path.resolve(strict=True) != path:
                    continue
                with _open_regular_read(path) as source:
                    if _stat_version(os.fstat(source.fileno())) != item.version:
                        continue
                    data = source.read(256 * 1024)
            except (OSError, RuntimeError):
                self.unreadable += 1
                continue
            self.grep_count += 1
            used += len(data)
            try:
                text = data.decode('utf-8').casefold()
            except UnicodeDecodeError:
                text = data.decode('gb18030', errors='replace').casefold()
            self._text_samples[n] = text
        return self._matches(self._text_samples, terms, min_hits)

    def store(self, item, path, text, chunks):
        with case_folder_lock:
            self.verify(item)
            cf._store_index(self.db, self.case_id, item.relative, path, text,
                            digest=self.digests[item.number], pieces=chunks)
            self._last_lookup = None

    async def document(self, item, path):
        cached = await cf._run_in_thread(cf._cached_index, self.db, self.case_id, item.relative, path)
        use_cached = cached and cached['sha256'] == self.digests[item.number]
        if use_cached:
            self.cached.add(item.number)
            text = cached['extracted_text']
        else:
            await cf._run_in_thread(_check_office, path)
            try:
                parsed = await cf._parse_ai_file(self.parse_file, path, False)
            except HTTPException:
                raise
            except Exception as error:
                # The Office decoders and legacy document converter raise different
                # exceptions for malformed packages, XML, BIFF and timeouts. Keep
                # this failure local to one file and disclose it in the coverage.
                raise ValueError(f'文档解析失败（{type(error).__name__}）') from error
            text = parsed.get('content') or ''
            if not text.strip() or parsed.get('needs_ocr') or parsed.get('truncated'):
                raise ValueError('未获得完整可读文字')
            if len(text) > 12_000_000:
                raise ValueError('文档正文过长')
        chunks = await cf._run_in_thread(cf._document_chunks, text, item.suffix)
        if not use_cached:
            await cf._run_in_thread(self.store, item, path, text, chunks)
        return [item.row(part, pos, index) for index, (part, pos) in enumerate(chunks)]

    def visual_spent(self):
        return self.visual_attempts + sum(map(len, self.pending.values()))

    def visual_remaining(self):
        return max(0, self.visual_limit - self.visual_spent())

    def followup_allowance(self):
        # A consent retry cannot authorize another upload, even if the
        # planner now sees a new lead in the approved pages.
        if self.grant or self.stop_reason:
            return 0
        return max(0, min(FOLLOWUP_IMAGES, MAX_SMART_IMAGES - self.visual_spent()))

    def allow_followup(self):
        if not self.followup:
            return True
        if self.stop_reason:
            return False
        scope = ai_input.SCOPE.get() or {}
        started = (scope.get('resources') or {}).get('started', self.started)
        if time.monotonic() - started >= FOLLOWUP_SECONDS:
            self.stop_reason = '已达到自动补读的时间限制'
        elif scope.get('meter'):
            amounts = ai_input.task_cost(scope['meter'])['amounts']
            if any(amounts.get(unit, 0) >= limit for unit, limit in FOLLOWUP_COST.items()):
                self.stop_reason = '本轮已估算的模型费用达到自动补读阈值'
        return not self.stop_reason

    async def paged(self, item, path, pages, terms, locate_scan):
        from .case_page_reader import document_date_pages, read_pages, search_pdf, scan_page_leads

        # Rendering and network calls can take long enough for the original
        # file or binding to change between two uploads of the same snapshot.
        async def checked_vision(model, messages):
            await cf._run_in_thread(self.verify, item, before_upload=True)
            return await self.call_ai(model, messages)

        async def checked_ocr(image, consent):
            await cf._run_in_thread(self.verify, item, before_upload=True)
            return await cf._parse_ai_file(self.parse_file, image, consent)

        n = item.number
        done = self.inspected.setdefault(n, set())
        deferred = self.deferred.setdefault(n, set())
        sample = False
        initial_limit = 2
        if not self.full and not pages and item.suffix == '.pdf' and terms:
            hits, count = [], 0
            if self.checked_pages < 300:
                keys = self.issue_terms if locate_scan and self.issue_terms else terms
                hits, count = await cf._run_in_thread(search_pdf, path, keys, min(100, 300 - self.checked_pages),
                                                      date_labels=self.date_labels if n == self.date_source else '')
                self.checked_pages += count
            leads, checked_shapes = [], 0
            if (not hits and count >= 6 and not done and locate_scan and self.scan_phrase
                    and self.visual_remaining() and item.version[3] <= 64 * MiB):
                leads, checked_shapes = await cf._run_in_thread(scan_page_leads, path, self.scan_phrase, count)
                if checked_shapes:
                    self.shape_pages = checked_shapes
                    if leads:
                        self.shape_target = (n, self.scan_phrase)
                    self.scan_phrase = ''
            if n == self.date_source and not done:
                initial_limit = 4
                if self.shape_selection and self.shape_selection[0] == item.relative:
                    pages = self.shape_selection[1]
                else:
                    pages = await cf._run_in_thread(document_date_pages, path, hits)
                    self.shape_selection = item.relative, pages
            elif self.spread_pages or checked_shapes:
                from .file_vision import page_count
                total = await cf._run_in_thread(page_count, path)
                # Native hits first, then the heading and signature. On an
                # image-only brief leave room for another independent source.
                pages = list(dict.fromkeys([*hits[:6], *leads, 1, total]))
                if not self.spread_pages and not leads:
                    pages = list(dict.fromkeys([1, 2, (total + 1) // 2, 3 * total // 4, total]))
                    sample = not self.followup
                if total == 3 and 2 not in pages:
                    pages.append(2)
                    initial_limit = 3
                if checked_shapes:
                    self.shape_selection = item.relative, pages
            elif hits:
                pages = list(dict.fromkeys([*hits[:7], 1]))
            elif not done and not self.followup:
                # No native match or page lead. Start small and let the
                # planner decide from the actual text whether to read on.
                sample = True
        remaining = 64 - sum(map(len, self.inspected.values()))
        limit = 32 if self.full else min(8, remaining)
        if not self.full:
            if n in self.authorized and not done:
                # Keep any native heading or signature pages that accompanied
                # the consent request. Never run the image comparison again.
                if self.shape_selection and self.shape_selection[0] == item.relative:
                    pages = self.shape_selection[1]
                pages = list(dict.fromkeys([*self.authorized[n], *(pages or range(1, limit + 1))]))
            candidates = pages or range(1, 9)
            # Charge the 64-page budget once per physical page. Previously
            # deferred images may be read even when that budget is full.
            pages = []
            for v in dict.fromkeys(candidates):
                if v not in done and remaining > 0:
                    remaining -= 1
                elif v not in deferred:
                    continue
                pages.append(v)
            if not pages and not remaining:
                raise ValueError('已达本轮选页额度')
            if not pages:
                return []
            limit = min(8, len(pages))
        rows = []
        remaining_tokens = getattr(self, 'full_remaining', None)
        while True:
            allowance = self.visual_remaining()
            if self.spread_pages or sample:
                allowance = min(max(initial_limit, len(self.authorized.get(n, ()))), allowance)

            def allow_visual(used):
                return used < allowance and self.allow_followup()

            part = await read_pages(path, item.relative, self.question, self.model,
                                    checked_ocr, checked_vision if self.call_ai else None,
                                    pages=pages, limit=limit, visual_limit=max(0, allowance),
                                    allow_visual=None if self.full else allow_visual,
                                    ocr_pages=self.authorized.get(n, ()), progress=self.progress)
            done.update(part['pages'])
            deferred.difference_update(part['pages'])
            if self.grant and self.followup and part['deferred']:
                # confirm() reports unapproved pages as skipped on a retry.
                self.pending.setdefault(n, set()).update(part['deferred'])
            else:
                deferred.update(part['deferred'])
            self.page_counts[n] = part['page_count']
            if remaining_tokens is not None:
                remaining_tokens -= sum(ai_context.tokens(cf._file_block(99999, row)) + 48 for row in part['rows'])
                if remaining_tokens < 0:
                    raise HTTPException(413, f'全卷原文已超过本轮分批阅读容量（已检查 {len(self.opened)} 份），'
                                            '未完成审阅。请使用智能检索或分批选择。')
            rows.extend(part['rows'])
            self.vision += len(part['vision_pages'])
            self.ocr += len(part['ocr_used'])
            self.visual_attempts += part['attempts']
            self.skipped += len(part['skipped'])
            self.partial += len(set(part['skipped']).intersection(part['vision_pages'] + part['ocr_used']))
            if len(self.warnings) < 20:
                self.warnings.extend(f'材料 {n} {w}' for w in part['warnings'][:2])
            if part['needs_ocr']:
                self.pending.setdefault(n, set()).update(part['needs_ocr'][:max(0, allowance)])
                self.skipped += max(0, len(part['needs_ocr']) - max(0, allowance))
            if not self.full or len(done) >= part['page_count']:
                break
            if not part['pages']:
                raise ValueError('部分页码无法读取')
            pages = list(range(max(done) + 1, min(part['page_count'], max(done) + limit) + 1))
        return rows

    async def read(self, item, *, pages=None, terms=(), table=None, locate_scan=False):
        n = item.number
        if not self.full and len(self.opened) >= 18 and n not in self.opened:
            self.warnings.append('已达到本轮调阅份数上限。')
            return []
        if self.progress:
            self.progress(f'正在调阅 {item.relative}（已调阅 {len(self.opened)}/{len(self.entries)} 份）')
        try:
            # Share one verified snapshot across repeated tools. Full review
            # disposes each file as it goes, regardless of total folder size.
            with (tempfile.TemporaryDirectory(prefix='stella-case-read-') if self.full
                  else nullcontext(self.work)) as folder:
                path = await cf._run_in_thread(self.snapshot, item, folder)
                if table is not None:
                    from .case_local_compute import table_query
                    result = await cf._run_in_thread(table_query, path, table)
                    rows = [item.row(result, '表格本地计算（请核对原表）', -1)]
                elif item.suffix in VISUAL_SUFFIXES:
                    rows = await self.paged(item, path, pages, terms, locate_scan)
                else:
                    rows = await self.document(item, path)
                await cf._run_in_thread(self.verify, item)
                for row in rows:
                    row['sha256'] = self.digests.get(n)
        except HTTPException as exc:
            if exc.status_code in (409, 429, 499) or (self.full and exc.status_code == 413):
                raise
            self.failures[n] = f'材料解析失败（{exc.status_code}）'
            return []
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, sqlite3.Error) as exc:
            self.failures[n] = str(exc)[:80] if isinstance(exc, ValueError) else '文件无法读取'
            return []
        if not rows and n not in self.pending and not self.inspected.get(n):
            self.failures[n] = '未提取到文字'
        return rows

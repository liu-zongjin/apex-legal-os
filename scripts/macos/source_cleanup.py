"""Validate a source update, then remove verified, identifiable update artifacts."""
import hashlib
import itertools
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import sqlite3
import subprocess
import time
import uuid
import urllib.request

from scripts.court_browser_profiles import is_chromium_bookkeeping_link
from scripts.macos import source_check

TABLES = ('case_manager_cases', 'case_manager_parties', 'case_manager_case_numbers')
OPTIONAL_TABLES = ('articles', 'knowledge_nodes', 'knowledge_claims', 'knowledge_issues',
                   'case_manager_court_online_settings', 'case_manager_message_settings',
                   'case_manager_judicial_messages', 'phone_sms_receipts', 'case_manager_calendar_settings')
DATA_PATHS = ('uploads', 'userdata', 'article_images', 'data', 'fada-wang',
              'local_ai_prefs.json', 'local_ai_secrets.py', '.phone-sync')
BACKUP_NAME = re.compile(r'^\d{8}-\d{6}-[0-9a-f]{32}$')
CANDIDATE_NAME = re.compile(r'^candidate-[0-9a-f]{32}$')
OLD_APP_NAME = re.compile(r'^\.Stella-update-[0-9a-f]{32}\.app$')
DATABASE_NAME = re.compile(r'^before-source-start-\d{8}-\d{6}-[0-9a-f]{32}\.db$')


def database_summary(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('数据库不存在或不是普通文件')
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=10) as db:
        db.execute('BEGIN')
        if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('数据库完整性检查失败')
        existing = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(TABLES).issubset(existing):
            raise ValueError('关键数据表缺失')
        return {name: db.execute('SELECT count(*) FROM "' + name + '"').fetchone()[0] for name in TABLES}


def critical_files(root):
    if root.is_symlink():
        raise ValueError('关键资料包含符号链接')
    result = {}
    for name in DATA_PATHS:
        path = root / name
        if not path.exists() and not path.is_symlink():
            continue
        if path.is_symlink():
            raise ValueError('关键资料包含符号链接')
        files = [path] if path.is_file() else []
        if path.is_dir():
            for directory, dirs, names in os.walk(path, followlinks=False):
                parent = Path(directory)
                dirs[:] = [entry for entry in dirs if (parent / entry).relative_to(root) != Path('data/history_backups')]
                for entry in dirs[:]:
                    child = parent / entry
                    if child.is_symlink():
                        if not is_chromium_bookkeeping_link(child.relative_to(root)):
                            raise ValueError('关键资料包含符号链接')
                        dirs.remove(entry)
                for item in names:
                    file = parent / item
                    if file.is_symlink() and is_chromium_bookkeeping_link(file.relative_to(root)):
                        continue
                    files.append(file)
        elif not path.is_file():
            raise ValueError('关键资料包含特殊文件')
        for file in files:
            if file.is_symlink() or not file.is_file():
                raise ValueError('关键资料包含特殊文件')
            digest = hashlib.sha256()
            before = file.stat()
            with file.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
            after = file.stat()
            if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
                raise ValueError('校验期间关键资料发生变化')
            result[str(file.relative_to(root))] = (before.st_size, digest.hexdigest())
    return result


def compare_database_rows(before, after):
    with sqlite3.connect(before.resolve().as_uri() + '?mode=ro', uri=True, timeout=10) as old, \
         sqlite3.connect(after.resolve().as_uri() + '?mode=ro', uri=True, timeout=10) as new:
        old.execute('BEGIN')
        new.execute('BEGIN')
        existing = {row[0] for row in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in (*TABLES, *(item for item in OPTIONAL_TABLES if item in existing)):
            old_cols = [row[1] for row in old.execute('PRAGMA table_info("' + table + '")')]
            new_cols = {row[1] for row in new.execute('PRAGMA table_info("' + table + '")')}
            if not old_cols or not set(old_cols).issubset(new_cols):
                raise ValueError('关键表结构无法逐行核对')
            columns = ', '.join('"' + column.replace('"', '""') + '"' for column in old_cols)
            query = 'SELECT ' + columns + ' FROM "' + table + '" ORDER BY rowid'
            sentinel = object()
            for left, right in itertools.zip_longest(old.execute(query), new.execute(query), fillvalue=sentinel):
                if left != right:
                    raise ValueError('迁移前后关键表内容不一致')


def confirm_migration(runtime, backup, expected):
    if (backup.parent / 'backup-complete').is_symlink() or not (backup.parent / 'backup-complete').is_file():
        raise ValueError('资料备份未完成')
    if (runtime / 'source-ready-revision').read_text(encoding='ascii').strip() != expected:
        raise ValueError('版本就绪标记不匹配')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1:18866/api/case-manager/cases', timeout=10) as response:
        if response.status != 200 or not isinstance(json.load(response).get('items'), list):
            raise ValueError('案件接口检查失败')
    old_counts = database_summary(backup / 'legal_kb.db')
    new_counts = database_summary(runtime / 'legal_kb.db')
    if old_counts != new_counts:
        raise ValueError('迁移前后关键表行数不一致')
    compare_database_rows(backup / 'legal_kb.db', runtime / 'legal_kb.db')
    if critical_files(backup) != critical_files(runtime):
        raise ValueError('迁移前后附件或设置不一致')
    return {'revision': expected, 'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'database_quick_check': 'ok', 'table_counts': new_counts, 'key_rows': 'match',
            'critical_files': 'sha256-match', 'case_api': 'ok'}


def app_root(app):
    if app.is_symlink() or not app.is_dir():
        raise ValueError('应用路径不安全')
    with (app / 'Contents/Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    return Path(info['StellaSourceRoot']).resolve(strict=True)


def app_references(root, app, previous):
    # Spotlight and Dock are discovery aids; if Spotlight is unavailable do not
    # infer that an old source directory is unreferenced.
    result = subprocess.run(['/usr/bin/mdfind', "kMDItemCFBundleIdentifier == 'com.stella.source.native'"],
                            capture_output=True, text=True, timeout=30, check=True)
    indexed = {Path(line) for line in result.stdout.splitlines() if line}
    paths = set(indexed)
    paths.add(app)
    dock = Path.home() / 'Library/Preferences/com.apple.dock.plist'
    if dock.is_file():
        from urllib.parse import unquote, urlparse
        with dock.open('rb') as stream:
            data = plistlib.load(stream)
        for tile in data.get('persistent-apps', []):
            url = tile.get('tile-data', {}).get('file-data', {}).get('_CFURLString', '')
            parsed = urlparse(url)
            if parsed.scheme == 'file':
                paths.add(Path(unquote(parsed.path)))
    for path in paths:
        if path == previous or not path.exists():
            continue
        try:
            with (path / 'Contents/Info.plist').open('rb') as stream:
                info = plistlib.load(stream)
        except (OSError, ValueError, plistlib.InvalidFileException):
            if path in indexed:
                raise ValueError('无法检查已发现的源码客户端引用')
            continue
        for key in ('StellaSourceRoot', 'LegalKBFrontendPath'):
            value = info.get(key)
            if value is None:
                continue
            if not isinstance(value, str) or not Path(value).is_absolute():
                raise ValueError('应用的源码引用无效')
            reference = Path(value).resolve()
            if reference == root or root in reference.parents:
                return True
    return False


def old_source_safe(root, candidate, app, previous, base):
    if root.is_symlink() or not root.is_dir():
        return False
    root, candidate, app = root.resolve(), candidate.resolve(), app.resolve()
    if root == candidate or root in candidate.parents or root == app or root in app.parents:
        return False
    managed = root.parent == (base / 'versions').resolve() and CANDIDATE_NAME.fullmatch(root.name)
    legacy_base = Path.home() / 'Documents/StellaSource'
    legacy = root.parent == legacy_base.resolve() and re.fullmatch(r'apex-legal-os-main-[0-9a-f]{7,40}', root.name)
    # A checkout that needed recovery is never eligible for automatic cleanup.
    marker = root / '.git'
    if not (managed or legacy) or marker.is_symlink():
        return False
    if managed and marker.is_file():
        cache = (base / 'versions/source-cache.git').resolve()
        if not marker.is_file() or cache != root.parent / 'source-cache.git':
            return False
        with marker.open('rb') as stream:
            pointer = stream.readline(4096).rstrip(b'\r\n')
        metadata = Path(os.fsdecode(pointer[8:]))
        if (not pointer.startswith(b'gitdir: ') or metadata.parent != cache / 'worktrees'
                or metadata.resolve() != metadata or (metadata / 'gitdir').is_symlink()
                or (metadata / 'gitdir').read_bytes().rstrip(b'\n') != os.fsencode(marker)
                or (metadata / 'commondir').is_symlink()
                or (metadata / 'commondir').read_bytes().strip() != b'../..'):
            return False
    elif not marker.is_dir():
        return False
    try:
        executable, revision, _ = source_check.checkout(root, recover=False)
    except source_check.CheckoutProblem:
        return False
    if managed and marker.is_dir():
        # Only retire our own independent checkout. Preserve repaired checkouts,
        # local branches, stashes, commits, and any attached worktrees.
        stamp = marker / 'stella-source-candidate'
        if (stamp.is_symlink() or not stamp.is_file() or stamp.read_bytes() != (revision + '\n').encode()
                or os.path.lexists(marker / 'worktrees')):
            return False
        def git(*args):
            return subprocess.check_output([executable, '-C', str(root), '-c', 'core.hooksPath=/dev/null', *args],
                                           env=source_check.git_environment(), timeout=30)
        if (git('for-each-ref', '--format=%(refname)') or
                any(head != revision.encode() for head in git('reflog', 'show', '--format=%H', 'HEAD').splitlines())):
            return False
    status = subprocess.run([executable, '-C', str(root), '-c', 'core.hooksPath=/dev/null',
                             'status', '--porcelain', '--ignored', '--untracked-files=normal'],
                            env=source_check.git_environment(), capture_output=True,
                            text=True, timeout=60, check=True).stdout.splitlines()
    for line in status:
        if not line.startswith('!! '):
            return False
        item = line[3:].rstrip('/')
        if item != '.venv' and not (item == '__pycache__' or item.endswith('/__pycache__')):
            return False
    if (root / '.venv').exists() and ((root / '.venv').is_symlink() or not (root / '.venv/.stella-source-managed').is_file()):
        return False
    return not app_references(root, app, previous)


def clean_after_confirmation(runtime, base, backup, root, candidate, app, previous, expected):
    report = {'confirmed': False, 'removed': [], 'retained': []}
    try:
        checks = confirm_migration(runtime, backup, expected)
        report.update(checks)
        report['confirmed'] = True
    except Exception as exc:
        report['retained'].append('验收未通过：' + str(exc))
        return report

    # Persist the confirmation before deleting anything. A missing or
    # unwritable audit directory must leave all rollback material untouched.
    audit = base / 'logs' / ('cleanup-' + uuid.uuid4().hex + '.json')
    fd = os.open(audit, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    report['audit'] = str(audit)

    def remove(path, check, action):
        try:
            if check():
                action()
                report['removed'].append(str(path))
            else:
                report['retained'].append(str(path) + '：身份或引用不明确')
        except Exception as exc:
            report['retained'].append(str(path) + '：' + str(exc))

    if previous.exists() or previous.is_symlink():
        remove(previous, lambda: OLD_APP_NAME.fullmatch(previous.name) and previous.parent == app.parent
               and app_root(previous) == root.resolve(), lambda: shutil.rmtree(previous))
    sources = [] if root.resolve() == candidate.resolve() else [root]
    sources.extend(path for path in (base / 'versions').iterdir()
                   if CANDIDATE_NAME.fullmatch(path.name) and path != root and path != candidate)
    for source in sources:
        if not source.exists() and not source.is_symlink():
            continue
        def remove_source(path=source):
            if path.parent.resolve() == (base / 'versions').resolve() and (path / '.git').is_file():
                subprocess.run(['/usr/bin/git', '--git-dir', str(base / 'versions/source-cache.git'), 'worktree', 'remove', '--force', str(path)], check=True, timeout=120)
            else:
                shutil.rmtree(path)
        remove(source, lambda p=source: old_source_safe(p, candidate, app, previous, base), remove_source)
    history = runtime / 'data/history_backups'
    if history.is_dir() and not history.is_symlink():
        for path in history.iterdir():
            if DATABASE_NAME.fullmatch(path.name):
                def safe_history(p=path):
                    for suffix in ('-wal', '-shm', '-journal'):
                        sidecar = Path(str(p) + suffix)
                        if sidecar.is_symlink() or (sidecar.exists() and not sidecar.is_file()):
                            return False
                        if suffix != '-shm' and sidecar.exists() and sidecar.stat().st_size:
                            return False
                    return bool(database_summary(p))
                def remove_history(p=path):
                    # SQLite may create empty WAL and shared-memory files while
                    # checking a WAL-mode backup; remove only those sidecars.
                    for suffix in ('-wal', '-shm', '-journal'):
                        sidecar = Path(str(p) + suffix)
                        if sidecar.is_symlink() or (sidecar.exists() and not sidecar.is_file()):
                            raise ValueError('数据库辅助文件身份发生变化')
                        if suffix != '-shm' and sidecar.exists() and sidecar.stat().st_size:
                            raise ValueError('数据库辅助文件仍有数据')
                    p.unlink()
                    for suffix in ('-wal', '-shm', '-journal'):
                        sidecar = Path(str(p) + suffix)
                        sidecar.unlink(missing_ok=True)
                remove(path, safe_history, remove_history)
    # Only completed backups created in our private managed directory. The
    # current backup is deleted last, after all other cleanup attempts.
    backups = base / 'backups'
    paths = sorted((p for p in backups.iterdir() if p != backup.parent), key=str) + [backup.parent]
    for path in paths:
        if not BACKUP_NAME.fullmatch(path.name):
            continue
        def safe_backup(p=path):
            if p.is_symlink() or not p.is_dir() or (p / 'backup-complete').is_symlink() or not (p / 'backup-complete').is_file():
                return False
            database_summary(p / 'profile/legal_kb.db')
            return True
        remove(path, safe_backup, lambda p=path: shutil.rmtree(p))
    with audit.open('w', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    return report

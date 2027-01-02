"""Verify a restarted Windows source update before reclaiming its own artifacts."""
import argparse
from contextlib import closing
import itertools
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.macos.source_cleanup import critical_files
from scripts.source_checkout import OFFICIAL, remove_tree
from scripts.source_routes import GITEE
from scripts.windows.source_profile_backup import tree_path, walk_error
from scripts.windows.source_storage import NAME, clean_source, inventory, ordinary

BACKUP = re.compile(r'\d{8}-\d{6}-[0-9a-f]{32}\Z')
HISTORY = re.compile(r'before-source-start-\d{8}-\d{6}-[0-9a-f]{32}\.db\Z')
SHORTCUT = re.compile(r'(?:shortcut-before-update-|stop-shortcut-before-update-)[0-9a-f]{32}\.lnk\Z')
SWAP = re.compile(r'\.Stella-(?:stop-)?swap-[0-9a-f]{32}\.lnk\Z')
KEY_TABLES = {'case_manager_cases', 'case_manager_parties', 'case_manager_case_numbers',
              'case_manager_files', 'app_preferences', 'articles', 'knowledge_nodes', 'knowledge_issues',
              'knowledge_claims', 'case_manager_judicial_messages', 'phone_sms_receipts'}
COUNT_TABLES = ('case_manager_cases', 'case_manager_parties', 'case_manager_case_numbers')


def repository_url(value):
    value = value.rstrip('/')
    return value[:-4] if value.endswith('.git') else value


def database_summary(path):
    if not path.is_file() or not ordinary(path):
        raise ValueError('数据库不存在或不是普通文件')
    # sqlite3 connection context managers commit/rollback but do not close the
    # handle. Windows cannot remove a verified backup while that handle is open.
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)) as db:
        db.execute('BEGIN')
        if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('数据库完整性检查失败')
        existing = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(COUNT_TABLES).issubset(existing):
            raise ValueError('关键数据表缺失')
        return {name: db.execute('SELECT count(*) FROM "' + name + '"').fetchone()[0] for name in COUNT_TABLES}


def validate_files(root):
    """Reject Windows junctions and other special files before hashing data."""
    for name in ('uploads', 'userdata', 'article_images', 'data', 'fada-wang',
                 'local_ai_prefs.json', 'local_ai_secrets.py', '.phone-sync'):
        path = root / name
        if not path.exists() and not path.is_symlink():
            continue
        if not ordinary(path):
            raise ValueError('关键资料包含链接或重解析点：' + str(path))
        if path.is_dir():
            for parent, dirs, files in os.walk(path, followlinks=False, onerror=walk_error):
                directory = Path(parent)
                dirs[:] = [item for item in dirs if (directory / item).relative_to(root) != Path('data/history_backups')]
                for name in dirs + files:
                    entry = directory / name
                    mode = entry.lstat().st_mode
                    if not ordinary(entry) or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                        raise ValueError('关键资料包含链接或特殊文件：' + str(entry))
        elif not path.is_file():
            raise ValueError('关键资料包含特殊文件：' + str(path))


def compare_rows(before, after):
    with closing(sqlite3.connect(before.resolve().as_uri() + '?mode=ro', uri=True)) as old, \
         closing(sqlite3.connect(after.resolve().as_uri() + '?mode=ro', uri=True)) as new:
        old.execute('BEGIN')
        new.execute('BEGIN')
        tables = {row[0] for row in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        new_tables = {row[0] for row in new.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        chosen = {name for name in tables if name in KEY_TABLES or any(
            word in name.lower() for word in ('settings', 'config', 'preferences', 'attachment'))}
        if not {'case_manager_cases', 'case_manager_parties', 'case_manager_case_numbers'}.issubset(chosen):
            raise ValueError('备份缺少关键案件表')
        for name in sorted(chosen):
            if name not in new_tables:
                raise ValueError('迁移后缺少资料表：' + name)
            quoted = '"' + name.replace('"', '""') + '"'
            columns = [row[1] for row in old.execute('PRAGMA table_info(' + quoted + ')')]
            new_columns = {row[1] for row in new.execute('PRAGMA table_info(' + quoted + ')')}
            if not columns or not set(columns).issubset(new_columns):
                raise ValueError('迁移后表结构无法核对：' + name)
            fields = ', '.join('"' + column.replace('"', '""') + '"' for column in columns)
            query = 'SELECT ' + fields + ' FROM ' + quoted + ' ORDER BY ' + fields
            sentinel = object()
            for left, right in itertools.zip_longest(old.execute(query), new.execute(query), fillvalue=sentinel):
                if left != right:
                    raise ValueError('迁移前后资料或设置不一致：' + name)
        return sorted(chosen)


def confirm(runtime, backup, expected, restarted):
    if not restarted:
        raise ValueError('尚未确认新版正常退出并重新启动')
    if not ordinary(backup.parent) or not (backup.parent / 'backup-complete').is_file() or not ordinary(backup.parent / 'backup-complete'):
        raise ValueError('资料备份未完成')
    if (runtime / 'source-ready-revision').read_text(encoding='ascii').strip() != expected:
        raise ValueError('版本就绪标记不匹配')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1:18865/', timeout=10) as response:
        if response.status != 200 or b'<html' not in response.read().lower():
            raise ValueError('新版首页不可读')
    with opener.open('http://127.0.0.1:18865/api/case-manager/cases', timeout=10) as response:
        if response.status != 200 or not isinstance(json.load(response).get('items'), list):
            raise ValueError('新版案件接口不可读')
    before = backup / 'legal_kb.db'
    after = runtime / 'legal_kb.db'
    old_counts, new_counts = database_summary(before), database_summary(after)
    if old_counts != new_counts:
        raise ValueError('迁移前后关键表记录数不一致')
    tables = compare_rows(before, after)
    backup, runtime = tree_path(backup), tree_path(runtime)
    validate_files(backup)
    validate_files(runtime)
    if critical_files(backup) != critical_files(runtime):
        raise ValueError('迁移前后附件或设置文件不一致')
    return {'revision': expected, 'quick_check': 'ok', 'table_counts': new_counts,
            'compared_tables': tables, 'attachments_and_settings': 'sha256-match', 'restart': 'ok'}


def directory_size(path):
    info = path.lstat()
    if not ordinary(path):
        raise ValueError('包含链接或重解析点')
    if stat.S_ISREG(info.st_mode):
        return info.st_size
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError('包含特殊文件')
    return sum(directory_size(child) for child in path.iterdir())


def shortcut_references(root, desktop, excluded):
    # Search the user's normal launch locations; failure to inspect any shortcut
    # conservatively prevents source removal.
    import pythoncom
    from win32com.shell import shell
    locations = [desktop, Path(os.environ['USERPROFILE']) / 'Desktop',
                 Path(os.environ['PUBLIC']) / 'Desktop',
                 Path(os.environ['APPDATA']) / 'Microsoft/Windows/Start Menu',
                 Path(os.environ['PROGRAMDATA']) / 'Microsoft/Windows/Start Menu',
                 Path(os.environ['APPDATA']) / 'Microsoft/Internet Explorer/Quick Launch/User Pinned']
    target = os.path.normcase(str(root.resolve()))
    for location in locations:
        if not location.exists():
            continue
        if not ordinary(location):
            raise ValueError('快捷方式目录是链接：' + str(location))
        for path in location.rglob('*.lnk'):
            if path in excluded:
                if not ordinary(path) or path.read_bytes() != excluded[path]:
                    raise ValueError('快捷方式备份发生变化：' + str(path))
                continue
            if not ordinary(path):
                raise ValueError('快捷方式是链接：' + str(path))
            link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
            link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
            values = (link.GetWorkingDirectory(), link.GetPath(0)[0], link.GetArguments())
            if any(target in os.path.normcase(value or '') for value in values):
                return str(path)
    return ''


def safe_old_source(root, candidate, versions, runtime, desktop, excluded):
    if root == candidate or root.parent != versions or not NAME.fullmatch(root.name) or not ordinary(root):
        return '不是本流程可确认归属的旧源码目录'
    if not clean_source(root):
        return '源码有修改或无法核对'
    references = subprocess.check_output(['git', '-C', str(root), 'for-each-ref', '--format=%(refname)'],
                                         text=True, timeout=30).splitlines()
    allowed = {'refs/remotes/stella/stable', 'refs/remotes/stella/main'} if (root / '.git').is_file() else set()
    if any(ref not in allowed for ref in references):
        return '旧源码包含额外 Git 分支、标签或暂存记录'
    current = subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--verify', 'HEAD'], text=True, timeout=30).strip()
    reflog = subprocess.check_output(['git', '-C', str(root), 'reflog', 'show', '--format=%H', 'HEAD'],
                                     text=True, timeout=30).splitlines()
    if any(revision != current for revision in reflog):
        return '旧源码包含其他本地版本历史'
    status = subprocess.run(['git', '-C', str(root), 'status', '--porcelain', '--ignored', '--untracked-files=normal'],
                            capture_output=True, text=True, timeout=60, check=True).stdout.splitlines()
    for line in status:
        item = line[3:].rstrip('/')
        if not line.startswith('!! ') or not (item == '.venv' or item == '__pycache__' or item.endswith('/__pycache__')):
            return '源码中有未确认的文件：' + line
        if item != '.venv':
            cache_dir = root / item
            if not cache_dir.is_dir() or not ordinary(cache_dir):
                return '源码缓存目录身份不明：' + item
            for cached in cache_dir.iterdir():
                if not cached.is_file() or not ordinary(cached) or cached.suffix not in ('.pyc', '.pyo'):
                    return '源码缓存中有未确认的文件：' + str(cached)
    manifest = runtime / 'source-environment-inventories' / (root.name + '.json')
    if not manifest.is_file() or not ordinary(manifest):
        return '没有可核对的旧环境记录'
    data = json.loads(manifest.read_text(encoding='utf-8'))
    if data.get('version') != 1 or data.get('candidate') != root.name or inventory(root / '.venv') != data.get('files'):
        return '旧环境与记录不一致'
    reference = shortcut_references(root, desktop, excluded)
    if reference:
        return '仍有快捷方式引用：' + reference
    return ''


def source_in_use(root):
    import psutil
    for process in psutil.process_iter(['pid', 'name', 'exe', 'cmdline']):
        if process.info.get('pid') == os.getpid():
            continue
        name = (process.info.get('name') or '').lower()
        try:
            paths = [process.info.get('exe'), *(process.info.get('cmdline') or [])[:2], process.cwd()]
            for value in paths:
                if value and Path(value).is_absolute():
                    lexical = Path(os.path.abspath(value))
                    resolved = Path(value).resolve()
                    if lexical == root or root in lexical.parents or resolved == root or root in resolved.parents:
                        return '仍有进程使用源码：PID ' + str(process.info.get('pid'))
        except psutil.NoSuchProcess:
            continue
        except (psutil.AccessDenied, OSError):
            if name in ('python', 'python.exe', 'pythonw.exe', 'git', 'git.exe') or name.startswith('git-remote-'):
                return '无法核对其他 Python 或 Git 进程'
    return ''


def safe_adopt_source(root, candidate, versions, runtime, desktop, excluded, previous_revision):
    # This is only available for the exact old root captured in an explicitly
    # authorised manual update, never for an arbitrary post-update path.
    for protected in (candidate, versions, runtime, desktop):
        if root == protected or root in protected.parents or protected in root.parents:
            return '旧源码与现用目录重叠'
    if root == Path.home().resolve() or not ordinary(root) or not (root / '.git').is_dir() or not ordinary(root / '.git'):
        return '旧源码不是可核验的独立 Git 目录'
    busy = source_in_use(root)
    if busy:
        return busy
    if not clean_source(root):
        return '旧源码有修改或无法核对'
    origin = subprocess.check_output(['git', '-C', str(root), 'config', '--local', '--get', 'remote.origin.url'], text=True, timeout=30).strip()
    if repository_url(origin) not in {repository_url(OFFICIAL), repository_url(GITEE)}:
        return '旧源码并非官方仓库'
    current = subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--verify', 'HEAD'], text=True, timeout=30).strip()
    if not re.fullmatch(r'[0-9a-f]{40}', previous_revision or '') or current != previous_revision:
        return '旧源码版本与切换前记录不一致'
    refs = subprocess.check_output(['git', '-C', str(root), 'for-each-ref', '--format=%(refname) %(objectname)'], text=True, timeout=30).splitlines()
    allowed = {'refs/heads/main', 'refs/heads/stella-stable', 'refs/remotes/origin/main',
               'refs/remotes/origin/stella-stable', 'refs/remotes/origin/HEAD'}
    if any(len(row.split()) != 2 or row.split()[0] not in allowed or row.split()[1] != current for row in refs):
        return '旧源码含额外分支、标签、暂存或不同版本'
    reflog = subprocess.check_output(['git', '-C', str(root), 'reflog', 'show', '--format=%H', 'HEAD'], text=True, timeout=30).splitlines()
    if any(revision != current for revision in reflog):
        return '旧源码含其他本地版本历史'
    status = subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain', '--ignored', '--untracked-files=normal'], text=True, timeout=60).splitlines()
    for line in status:
        item = line[3:].rstrip('/')
        if not line.startswith('!! ') or not (item == '.venv' or item == '__pycache__' or item.endswith('/__pycache__')):
            return '旧源码含未确认文件：' + line
        if item != '.venv':
            folder = root / item
            if not ordinary(folder) or not folder.is_dir() or any(not ordinary(p) or not p.is_file() or p.suffix not in ('.pyc', '.pyo') for p in folder.iterdir()):
                return '旧源码缓存中存在未确认文件'
    env = root / '.venv'
    if not env.is_dir() or not ordinary(env) or not (env / '.stella-source-managed').is_file() or not ordinary(env / '.stella-source-managed'):
        return '旧虚拟环境来源不明'
    inventory(env)  # Reject links and special files before deletion.
    reference = shortcut_references(root, desktop, excluded)
    return '仍有快捷方式引用：' + reference if reference else ''


def safe_bootstrap(path, candidate, root, runtime, versions, expected, desktop, excluded):
    temp = Path(tempfile.gettempdir()).resolve()
    protected = (candidate, root, runtime, versions)
    if (path.parent != temp or not re.fullmatch(r'StellaSourceBootstrap-[0-9a-f]{32}', path.name)
            or any(path == item or path in item.parents or item in path.parents for item in protected) or not ordinary(path)):
        return '引导源码不是本次受管临时目录'
    if (path / '.venv').exists() or not clean_source(path):
        return '引导源码包含环境或修改'
    busy = source_in_use(path)
    if busy:
        return busy
    reference = shortcut_references(path, desktop, excluded)
    if reference:
        return '仍有快捷方式引用：' + reference
    actual = subprocess.check_output(['git', '-C', str(path), 'rev-parse', '--verify', 'HEAD'], text=True, timeout=30).strip()
    origin = subprocess.check_output(['git', '-C', str(path), 'config', '--local', '--get', 'remote.origin.url'], text=True, timeout=30).strip()
    if actual != expected or repository_url(origin) not in {repository_url(OFFICIAL), repository_url(GITEE)}:
        return '引导源码版本或来源不匹配'
    refs = subprocess.check_output(['git', '-C', str(path), 'for-each-ref', '--format=%(refname) %(objectname)'], text=True, timeout=30).splitlines()
    allowed = {'refs/heads/main', 'refs/heads/stella-stable', 'refs/remotes/origin/main',
               'refs/remotes/origin/stella-stable', 'refs/remotes/origin/HEAD'}
    if any(len(row.split()) != 2 or row.split()[0] not in allowed or row.split()[1] != expected for row in refs):
        return '引导源码包含额外 Git 引用'
    reflog = subprocess.check_output(['git', '-C', str(path), 'reflog', 'show', '--format=%H', 'HEAD'], text=True, timeout=30).splitlines()
    if any(revision != expected for revision in reflog):
        return '引导源码包含其他本地版本历史'
    status = subprocess.check_output(['git', '-C', str(path), 'status', '--porcelain', '--ignored', '--untracked-files=normal'], text=True, timeout=60).splitlines()
    for line in status:
        item = line[3:].rstrip('/')
        if not line.startswith('!! ') or not (item == '__pycache__' or item.endswith('/__pycache__')):
            return '引导源码包含未确认文件：' + line
        folder = path / item
        if not ordinary(folder) or not folder.is_dir() or any(not ordinary(p) or not p.is_file() or p.suffix not in ('.pyc', '.pyo') for p in folder.iterdir()):
            return '引导源码缓存中存在未确认文件'
    return ''


def remove_source(root, cache):
    if (root / '.git').is_file():
        if not (cache / '.stella-managed').is_file() or not ordinary(cache):
            raise ValueError('旧 worktree 的缓存身份不明')
        common = subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--git-common-dir'], text=True, timeout=30).strip()
        common = (root / common).resolve() if not Path(common).is_absolute() else Path(common).resolve()
        if common != cache.resolve():
            raise ValueError('旧 worktree 不属于此缓存')
        subprocess.run(['git', '--git-dir', str(cache), 'worktree', 'remove', '--force', str(root)], check=True, timeout=300)
    elif (root / '.git').is_dir() and ordinary(root / '.git'):
        remove_tree(root)
    else:
        raise ValueError('旧 Git 仓库身份不明')


def cache_unreferenced(cache):
    if not ordinary(cache) or not (cache / '.stella-managed').is_file() or not ordinary(cache / '.stella-managed'):
        return False
    # A surviving git-remote-https child may still be writing a pack even when
    # no worktree references the cache. Do not race any other Git process.
    import psutil
    for process in psutil.process_iter(['pid', 'name']):
        name = (process.info.get('name') or '').lower()
        if name in ('git', 'git.exe') or name.startswith(('git-remote-', 'git-index-pack')):
            return False
    listing = subprocess.check_output(['git', '--git-dir', str(cache), 'worktree', 'list', '--porcelain'], text=True, timeout=30)
    paths = [Path(line[9:]) for line in listing.splitlines() if line.startswith('worktree ')]
    return all(path.resolve() == cache.resolve() or not path.exists() for path in paths)


def history_sidecars_safe(path):
    for suffix in ('-wal', '-shm', '-journal'):
        sidecar = Path(str(path) + suffix)
        if sidecar.is_symlink() or (sidecar.exists() and (not ordinary(sidecar) or not sidecar.is_file())):
            return False
        if suffix != '-shm' and sidecar.exists() and sidecar.stat().st_size:
            return False
    return True


def remove_history(path):
    if not history_sidecars_safe(path):
        raise ValueError('数据库辅助文件仍有数据或身份不明')
    path.unlink()
    for suffix in ('-wal', '-shm', '-journal'):
        Path(str(path) + suffix).unlink(missing_ok=True)


def historical_backup_reason(path):
    if not BACKUP.fullmatch(path.name) or not path.is_dir() or not ordinary(path):
        return '不是可确认的受管资料备份'
    if {entry.name for entry in path.iterdir()} != {'profile', 'backup-complete'}:
        return '备份容器包含额外文件或缺少完成标记'
    marker, profile = path / 'backup-complete', path / 'profile'
    if not marker.is_file() or not ordinary(marker) or not profile.is_dir() or not ordinary(profile):
        return '备份未完成或包含链接'
    try:
        database_summary(profile / 'legal_kb.db')
    except (ValueError, OSError, sqlite3.Error):
        return '备份数据库未通过完整性检查'
    return ''


def validate_active_shortcuts(candidate, desktop):
    script = ROOT / 'scripts/windows/source_browser_shortcut.py'
    result = subprocess.run([sys.executable, str(script), 'verify', str(desktop / 'Stella.lnk'),
                             '--root', str(candidate)], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ValueError('新版快捷方式校验失败：' + result.stderr[-2000:])


def historical_shortcut_reason(path):
    if not path.is_file() or not ordinary(path):
        return '快捷方式备份不是普通文件'
    script = ROOT / 'scripts/windows/source_browser_shortcut.py'
    try:
        read = subprocess.run([sys.executable, str(script), 'read', str(path)], capture_output=True,
                              text=True, timeout=30, check=True)
        source = json.loads(read.stdout).get('root', '')
        if not Path(source).is_absolute():
            return '快捷方式来源不明'
        stop = path.name.startswith(('stop-shortcut-', '.Stella-stop-swap-'))
        args = [sys.executable, str(script), 'verify', str(path), '--root', source]
        if stop:
            args.append('--stop')
        if subprocess.run(args, capture_output=True, text=True, timeout=30).returncode:
            return '快捷方式不符合 Stella 备份格式'
        return ''
    except (OSError, ValueError, subprocess.SubprocessError):
        return '无法核对快捷方式备份'


def cleanup(transaction, restarted=False):
    raw_paths = [Path(transaction[key]) for key in ('runtime', 'versions', 'candidate', 'root', 'backup')]
    if any(not ordinary(path) for path in raw_paths + [raw_paths[4].parent, raw_paths[4].parent.parent]):
        raise ValueError('更新记录包含链接或重解析点')
    runtime, versions, candidate, root, backup = (path.resolve(strict=True) for path in raw_paths)
    local = Path(os.environ['LOCALAPPDATA']).resolve(strict=True)
    desktop = Path(transaction['desktop']).resolve(strict=True)
    if (runtime != local / 'StellaSource' or versions != local / 'StellaSourceVersions'
            or candidate.parent != versions or not NAME.fullmatch(candidate.name)
            or not (candidate / '.git').is_dir() or not ordinary(candidate / '.git')
            or backup.name != 'profile' or backup.parent.parent != local / 'StellaSourceBackups'
            or not BACKUP.fullmatch(backup.parent.name)):
        raise ValueError('更新记录中的路径不符合受管范围')
    actual = subprocess.check_output(['git', '-C', str(candidate), 'rev-parse', '--verify', 'HEAD'], text=True, timeout=30).strip()
    if actual != transaction['expected'] or not clean_source(candidate):
        raise ValueError('新版源码版本或内容已变化')
    validate_active_shortcuts(candidate, desktop)
    checks = confirm(runtime, backup, transaction['expected'], restarted)
    logs = local / 'StellaSourceUpdateLogs'
    if not logs.is_dir() or not ordinary(logs):
        raise ValueError('无法创建安全的清理记录')
    audit_path = logs / ('cleanup-' + uuid.uuid4().hex + '.jsonl')
    fd = os.open(str(audit_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    removed, retained, cleanup_errors = [], [], []
    totals = {'removed_bytes': 0, 'retained_bytes': 0, 'unknown_sizes': 0}
    with os.fdopen(fd, 'w', encoding='utf-8', buffering=1) as audit:
        def log(action, path='', size=None, reason=''):
            entry = {'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'action': action,
                     'path': str(path), 'bytes': size, 'reason': reason}
            audit.write(json.dumps(entry, ensure_ascii=True) + '\n')
            audit.flush()
            os.fsync(audit.fileno())
            print(json.dumps(entry, ensure_ascii=False), flush=True)
        log('validated', reason=json.dumps(checks, ensure_ascii=True))

        def remove(path, reason, action):
            if not path.exists() and not path.is_symlink():
                return
            size = None
            try:
                size = directory_size(tree_path(path))
                if cleanup_errors:
                    retained.append(str(path))
                    totals['retained_bytes'] += size
                    log('retained', path, size, '其他清理步骤失败，剩余项目已保留')
                    return
                log('planned', path, size)
                why = reason()
                if why:
                    retained.append(str(path))
                    totals['retained_bytes'] += size
                    log('retained', path, size, why)
                    return
                action()
                removed.append(str(path))
                totals['removed_bytes'] += size
                log('removed', path, size)
            except Exception as exc:
                retained.append(str(path))
                cleanup_errors.append(str(path))
                if size is None:
                    totals['unknown_sizes'] += 1
                else:
                    totals['retained_bytes'] += size
                log('retained', path, None, str(exc))

        cache = versions / 'source-cache.git'
        transaction_shortcuts = {Path(value) for value in transaction.get('shortcut_backups', [])}
        historical_shortcuts = [path for directory in (runtime, desktop) for path in directory.iterdir()
                                if path not in transaction_shortcuts and
                                ((directory == runtime and SHORTCUT.fullmatch(path.name)) or
                                 (directory == desktop and SWAP.fullmatch(path.name)))]
        shortcut_checks = {}
        for path in historical_shortcuts:
            try:
                if not path.is_file() or not ordinary(path) or path.stat().st_size > 1024 * 1024:
                    shortcut_checks[path] = ('快捷方式备份不是可核验的普通文件', b'')
                    continue
                content = path.read_bytes()
                reason = historical_shortcut_reason(path)
                if path.read_bytes() != content:
                    reason = '快捷方式备份在核验期间发生变化'
                shortcut_checks[path] = (reason, content)
            except OSError as exc:
                shortcut_checks[path] = ('无法读取快捷方式备份：' + str(exc), b'')

        def shortcut_reason(path):
            reason, content = shortcut_checks[path]
            if reason:
                return reason
            return '' if path.read_bytes() == content else '快捷方式备份在清理前发生变化'

        excluded = {path: path.read_bytes() for path in transaction_shortcuts
                    if path.parent == desktop and SWAP.fullmatch(path.name) and path.is_file() and ordinary(path)}
        excluded.update({path: shortcut_checks[path][1] for path in historical_shortcuts
                         if path.parent == desktop and not shortcut_checks[path][0]})
        def old_source_reason():
            if transaction.get('adopt_previous') is True and root.parent != versions:
                return safe_adopt_source(root, candidate, versions, runtime, desktop, excluded, transaction.get('previous_revision'))
            return safe_old_source(root, candidate, versions, runtime, desktop, excluded)
        remove(root, old_source_reason, lambda: remove_source(root, cache))
        if str(root) in removed and root.parent == versions and NAME.fullmatch(root.name):
            manifest = runtime / 'source-environment-inventories' / (root.name + '.json')
            remove(manifest, lambda: '', manifest.unlink)
        for value in transaction.get('shortcut_backups', []):
            path = Path(value)
            valid = ((path.parent == runtime and SHORTCUT.fullmatch(path.name)) or
                     (path.parent == desktop and SWAP.fullmatch(path.name)))
            remove(path, lambda valid=valid: '' if valid else '快捷方式备份路径不受管', path.unlink)
        for path in historical_shortcuts:
            remove(path, lambda path=path: shortcut_reason(path), path.unlink)
        history = runtime / 'data/history_backups'
        if history.is_dir() and ordinary(history):
            for path in history.iterdir():
                if not HISTORY.fullmatch(path.name):
                    continue
                def history_reason(path=path):
                    if not history_sidecars_safe(path):
                        return '数据库备份仍有辅助文件数据或身份不明'
                    database_summary(path)
                    return '' if history_sidecars_safe(path) else '数据库辅助文件仍有数据或身份不明'
                remove(path, history_reason, lambda path=path: remove_history(path))
        remove(cache, lambda: '' if cache_unreferenced(cache) else '缓存仍被 Git 进程或 worktree 使用，或身份不明', lambda: remove_tree(cache))
        for recovery_cache in versions.glob('source-cache-recovery-*.git'):
            if not re.fullmatch(r'source-cache-recovery-[0-9a-f]{32}\.git', recovery_cache.name):
                continue
            remove(recovery_cache, lambda p=recovery_cache: '' if cache_unreferenced(p) else '独立缓存仍被使用或身份不明',
                   lambda p=recovery_cache: remove_tree(p))
        # Completed backups with the updater's exact layout can be reclaimed
        # after a later successful real-profile verification. Unknown and
        # incomplete containers are reported and left untouched.
        backup_root = backup.parent.parent
        for path in sorted(backup_root.iterdir()):
            if path != backup.parent and BACKUP.fullmatch(path.name):
                remove(path, lambda path=path: historical_backup_reason(path), lambda path=path: remove_tree(tree_path(path)))
        bootstrap_value = transaction.get('bootstrap')
        if bootstrap_value:
            bootstrap = Path(bootstrap_value)
            if (bootstrap.parent == Path(tempfile.gettempdir()).resolve() and
                    re.fullmatch(r'StellaSourceBootstrap-[0-9a-f]{32}', bootstrap.name) and
                    bootstrap not in (root, candidate)):
                remove(bootstrap, lambda: safe_bootstrap(bootstrap, candidate, root, runtime, versions, transaction['expected'], desktop, excluded),
                       lambda: remove_tree(bootstrap))
        # Delete the verified full backup last. An actual cleanup error, unlike
        # an intentionally retained unknown artifact, keeps this recovery copy.
        remove(backup.parent, lambda: '其他清理步骤失败，本次完整资料备份已保留' if cleanup_errors else '',
               lambda: remove_tree(tree_path(backup.parent)))
        log('complete', reason='已删除的副本不能再用于回退；未能确认归属的文件已保留')
        log('summary', reason=json.dumps({'removed': len(removed), 'retained': len(retained), **totals}, ensure_ascii=True))
        print('清理汇总：已删除 {} 项 / {:.2f} MiB；保留 {} 项 / {:.2f} MiB；大小未知 {} 项。'.format(
            len(removed), totals['removed_bytes'] / 1048576, len(retained), totals['retained_bytes'] / 1048576,
            totals['unknown_sizes']), flush=True)
    return {'audit': str(audit_path), 'removed': removed, 'retained': retained, **totals}


def adopt_after_confirmation(transaction_path, audit_path, requested):
    local = Path(os.environ['LOCALAPPDATA']).resolve(strict=True)
    logs = local / 'StellaSourceUpdateLogs'
    transaction_path, audit_path, requested = (Path(path) for path in (transaction_path, audit_path, requested))
    if (not logs.is_dir() or not ordinary(logs) or transaction_path.parent.resolve() != logs.resolve()
            or audit_path.parent.resolve() != logs.resolve()
            or not re.fullmatch(r'transaction-[0-9a-f]{32}\.json', transaction_path.name)
            or not re.fullmatch(r'cleanup-[0-9a-f]{32}\.jsonl', audit_path.name)
            or not transaction_path.is_file() or not audit_path.is_file()
            or not ordinary(transaction_path) or not ordinary(audit_path) or not ordinary(requested)):
        raise ValueError('事务、验收记录或旧源码路径无效')
    transaction = json.loads(transaction_path.read_text(encoding='utf-8-sig'))
    root = requested.resolve(strict=True)
    if root != Path(transaction['root']).resolve(strict=True):
        raise ValueError('只能接管该更新事务记录的旧源码目录')
    paths = [Path(transaction[key]) for key in ('runtime', 'versions', 'candidate', 'desktop')]
    if any(not ordinary(path) or not path.is_dir() for path in paths):
        raise ValueError('事务中的现用目录不是普通目录')
    runtime, versions, candidate, desktop = (path.resolve(strict=True) for path in paths)
    expected = transaction['expected']
    if (runtime != local / 'StellaSource' or versions != local / 'StellaSourceVersions'
            or candidate.parent != versions or not NAME.fullmatch(candidate.name)
            or not re.fullmatch(r'[0-9a-f]{40}', expected or '')):
        raise ValueError('事务中的现用目录或版本无效')
    events = [json.loads(line) for line in audit_path.read_text(encoding='utf-8').splitlines() if line.strip()]
    verified = []
    for event in events:
        if event.get('action') == 'validated':
            try:
                verified.append(json.loads(event.get('reason', '')))
            except (ValueError, TypeError):
                continue
    if not any(item.get('revision') == expected and item.get('quick_check') == 'ok'
               and item.get('restart') == 'ok' and item.get('attachments_and_settings') == 'sha256-match'
               for item in verified):
        raise ValueError('缺少通过真实资料及重启验收的记录')
    if not any(event.get('action') == 'complete' for event in events):
        raise ValueError('清理事务尚未完成')
    if not any(event.get('action') == 'retained' and Path(event.get('path', '')) == root for event in events):
        raise ValueError('验收记录未将该旧目录列为保留项')
    if not any(event.get('action') == 'planned' and Path(event.get('path', '')) == Path(transaction['backup']).parent for event in events):
        raise ValueError('验收记录与资料备份事务不匹配')
    if (runtime / 'source-ready-revision').read_text(encoding='ascii').strip() != expected:
        raise ValueError('当前就绪版本已变化')
    current = subprocess.check_output(['git', '-C', str(candidate), 'rev-parse', '--verify', 'HEAD'], text=True, timeout=30).strip()
    if current != expected or not clean_source(candidate):
        raise ValueError('当前源码发生变化')
    validate_active_shortcuts(candidate, desktop)
    database_summary(runtime / 'legal_kb.db')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1:18865/api/case-manager/cases', timeout=10) as response:
        if response.status != 200 or not isinstance(json.load(response).get('items'), list):
            raise ValueError('当前案件接口不可读')
    old_revision = subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--verify', 'HEAD'], text=True, timeout=30).strip()
    if transaction.get('previous_revision') and transaction['previous_revision'] != old_revision:
        raise ValueError('旧源码与事务中的原始版本不一致')
    ancestor = subprocess.run(['git', '-C', str(candidate), 'merge-base', '--is-ancestor', old_revision, expected],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    if ancestor.returncode:
        raise ValueError('无法确认旧源码位于当前版本之前')
    reason = safe_adopt_source(root, candidate, versions, runtime, desktop, {}, old_revision)
    if reason:
        raise ValueError(reason)
    size = directory_size(root)
    with audit_path.open('a', encoding='utf-8', buffering=1) as audit:
        def record(action, message=''):
            entry = {'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'action': action,
                     'path': str(root), 'bytes': size, 'reason': message}
            audit.write(json.dumps(entry, ensure_ascii=True) + '\n')
            audit.flush()
            os.fsync(audit.fileno())
            print(json.dumps(entry, ensure_ascii=False), flush=True)
        record('adopt-planned', '显式接管，已核对原事务及当前资料')
        try:
            remove_source(root, versions / 'source-cache.git')
        except Exception as exc:
            record('adopt-retained', str(exc))
            raise
        record('adopt-removed', '已删除的副本不能再用于回退')
    return size


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--transaction', type=Path, required=True)
    parser.add_argument('--confirmed-restart', action='store_true')
    parser.add_argument('--adopt', type=Path, help='显式接管事务记录的旧源码目录')
    parser.add_argument('--audit', type=Path, help='该事务的 cleanup JSONL 验收记录')
    args = parser.parse_args()
    try:
        if args.adopt:
            if not args.audit:
                raise ValueError('接管旧源码需要指定原事务及清理验收记录')
            size = adopt_after_confirmation(args.transaction, args.audit, args.adopt)
            print('旧源码已接管清理：{:.2f} MiB；已写入原清理记录。'.format(size / 1048576))
            return 0
        transaction = json.loads(args.transaction.read_text(encoding='utf-8-sig'))
        result = cleanup(transaction, restarted=args.confirmed_restart)
        print('清理记录：' + result['audit'])
        print('清理规则：上一把源码和备份一起删干净。已删除的副本不能再用于回退；未能确认归属或仍被引用的项目已保留。')
        return 0
    except Exception as exc:
        print('真实资料验收或清理未完成；未清理的项目已保留，请查看记录：' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

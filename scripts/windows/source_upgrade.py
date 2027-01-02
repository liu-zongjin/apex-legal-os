"""Switch a verified browser checkout, retaining the current user's source profile.

Run preparation with the bootstrap interpreter and the handoff with the new
venv. Only the short-lived preparation worker belongs to the installer's job.
Never execute any command taken from the old shortcuts or runtime.
"""
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import uuid

PORT = 18865
LINK = 'Stella.lnk'
LEGACY = ('Stella Source (Browser).lnk', '退出 Stella.lnk')
LINKS = (LINK, *LEGACY)
DB = 'legal_kb.db'
PROFILE = 'StellaSource'
RESTORE = 'StellaSource-Restore'
BACKUPS = 'StellaSourceUpgradeBackups'
PROTECTED = ('articles', 'case_manager_cases', 'case_manager_clients', 'case_manager_parties',
             'case_manager_case_numbers', 'case_manager_hearings', 'case_manager_todos',
             'case_manager_judicial_messages', 'case_manager_court_online_records', 'case_manager_files',
             'knowledge_nodes', 'knowledge_issues', 'knowledge_claims', 'phone_sms_receipts')
DATA_PATHS = ('uploads', 'userdata', 'article_images', 'data', 'fada-wang',
              'local_ai_prefs.json', 'local_ai_secrets.py')
BUSY = '原工作台仍在使用资料，暂时无法切换。请稍后重试。'
UNSAFE = '无法核实原资料的位置或完整性。请保留原文件，联系支持人员。'
CONFLICT = '桌面上有无法确认的同名图标，已保留原图标和资料。'
RECOVERY = '恢复尚未完成。请保留原文件和本机备份，联系支持人员。'


class UpgradeError(Exception):
    pass


def require(condition, message=UNSAFE):
    if not condition:
        raise UpgradeError(message)


def notify(message):
    print('升级进度 ' + message, flush=True)


def ordinary(path, directory=False, *, allow_duplicates=False):
    info = path.lstat()
    require(not getattr(info, 'st_file_attributes', 0) & 0x400)
    require(stat.S_ISDIR(info.st_mode) if directory else
            stat.S_ISREG(info.st_mode) and (allow_duplicates or info.st_nlink == 1))


def verify_location(runtime):
    ordinary(runtime, True)
    for name in (DB, DB+'-wal', DB+'-shm', DB+'-journal', 'source.lock', 'stop-request',
                 'source-ready-revision', 'source-ready-revision.tmp', 'browser-server.log'):
        if os.path.lexists(runtime / name):
            ordinary(runtime / name)
    require((runtime / DB).is_file())


def identities(runtime, versions):
    """Use a consistent read transaction, including committed, uncheckpointed WAL rows."""
    verify_location(runtime)
    with closing(sqlite3.connect((runtime/DB).as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        require(db.execute('PRAGMA quick_check').fetchall() == [('ok',)])
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        require({'case_manager_cases', 'case_manager_parties', 'case_manager_case_numbers', 'articles'} <= names)
        if 'schema_migrations' in names:
            require(all(row[0] in versions for row in db.execute('SELECT version FROM schema_migrations')),
                    '这台电脑上的资料版本更新，请使用更新的 Stella 安装程序。')
        result = {}
        for name in PROTECTED:
            if name in names and any(row[1] == 'id' for row in db.execute(f'PRAGMA table_info("{name}")')):
                result[name] = {r[0] for r in db.execute(f'SELECT id FROM "{name}"')}
        require('articles' in result or 'case_manager_cases' in result)
        return result


def profile_hashes(folder):
    """Scandir errors must fail the upgrade, never silently omit a subtree."""
    from scripts.windows.source_profile_backup import tree_path
    folder = tree_path(folder)
    ordinary(folder, True)
    entries = {}

    def visit(directory):
        for item in directory.iterdir():
            if item == folder/'source.lock':
                continue
            relative = item.relative_to(folder)
            if item.is_dir():
                ordinary(item, True)
                entries[relative] = None
                visit(item)
            else:
                # Duplicate immutable document samples may share an inode.
                ordinary(item, allow_duplicates=True)
                with item.open('rb') as stream:
                    entries[relative] = hashlib.file_digest(stream, 'sha256').digest()
    visit(folder)
    return entries


def current(link):
    if not os.path.lexists(link):
        return None
    ordinary(link)
    require(link.stat().st_size <= 1024 * 1024, CONFLICT)
    return link.read_bytes()


def link_root(link, runtime):
    import pythoncom
    from win32com.shell import shell
    from scripts.windows.source_browser_shortcut import matches, read_shortcut
    shortcut = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None,
                                         pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
    shortcut.QueryInterface(pythoncom.IID_IPersistFile).Load(str(link))
    existing = read_shortcut(shortcut)
    root = Path(existing['root'])
    require(root.is_absolute() and len(root.drive) == 2 and '..' not in root.parts, CONFLICT)
    require(matches(existing, root, runtime, link.name == LEGACY[1]), CONFLICT)
    return root


def checked_links(folder, runtime, expected=None, *, previous=None):
    links = {}
    owner = previous
    for name in LINKS:
        link = folder / name
        data = current(link)
        if expected is not None:
            require((data is not None) == (name == LINK), CONFLICT)
        if data is not None:
            root = link_root(link, runtime)
            require(data == current(link) and root == (expected or owner or root), CONFLICT)
            owner = root
        links[name] = data
    return links


def publish_links(desktop, pending, old, new):
    """Publish the verified entry first. Retire only exact links already backed up."""
    require(new[LINK] is not None and all(new[name] is None for name in LEGACY), CONFLICT)
    require(all(current(desktop/k) == v for k, v in old.items()), CONFLICT)
    published = []
    try:
        for name in LINKS:
            target = desktop/name
            staged = pending/name
            require(current(target) == old[name] and current(staged) == new[name], CONFLICT)
            if old[name] == new[name]:
                continue
            if new[name] is None:
                target.rename(staged)
            elif old[name] is None:
                staged.rename(target)
            else:
                os.replace(staged, target)
            published.append(name)
        require(all(current(desktop/k) == v for k, v in new.items()), CONFLICT)
    except Exception:
        for name in reversed(published):
            target = desktop/name
            if current(target) != new[name]:
                continue
            if old[name] is None:
                target.unlink()
            elif new[name] is None:
                (pending/name).rename(target)
            else:
                restore = pending / (uuid.uuid4().hex + '.lnk')
                with restore.open('xb') as stream:
                    stream.write(old[name])
                os.replace(restore, target)
        raise


def install_shortcut(root, desktop, runtime, previous):
    """The PowerShell installer and older managed shortcuts share the same handoff."""
    from scripts.windows import source_quick as quick
    old = checked_links(desktop, runtime, previous=previous)
    if previous == root and old[LINK] and not any(old[k] for k in LEGACY):
        return
    with tempfile.TemporaryDirectory(dir=desktop, prefix='.stella-', ignore_cleanup_errors=True) as temp:
        pending = Path(temp)
        quick.create_links(root, root/'.venv/Scripts/python.exe', pending)
        new = checked_links(pending, runtime, root)
        if any(old.values()):
            home = runtime.parent/'StellaSourceShortcutBackups'
            home.mkdir(exist_ok=True)
            ordinary(home, True)
            folder = home/uuid.uuid4().hex
            folder.mkdir()
            for name, data in old.items():
                if data is not None:
                    with (folder/name).open('xb') as f:
                        f.write(data)
                    require(current(folder/name) == data, CONFLICT)
        publish_links(desktop, pending, old, new)


def listener(runtime):
    import psutil
    for item in psutil.net_connections(kind='tcp4'):
        if item.status != psutil.CONN_LISTEN or item.laddr.port != PORT:
            continue
        require(item.laddr.ip == '127.0.0.1' and item.pid, BUSY)
        process = psutil.Process(item.pid)
        args = process.cmdline()
        require(len(args) >= 4 and Path(args[0]).name.lower() in ('python.exe', 'pythonw.exe')
                and Path(process.exe()).name.lower() in ('python.exe', 'pythonw.exe')
                and args[2] == '--runtime' and Path(args[3]) == runtime, BUSY)
        script = Path(args[1])
        require(script.is_absolute() and script.parts[-3:] == ('scripts', 'windows', 'source_server.py'), BUSY)
        return process, script.parents[2]
    return None


def stop_server(runtime, owner):
    import psutil
    process, root = owner
    require(listener(runtime) == (process, root), BUSY)
    request = runtime/'stop-request'
    try:
        request.touch(exist_ok=False)
    except FileExistsError:
        ordinary(request)
    try:
        process.wait(60)
    except psutil.TimeoutExpired:
        raise UpgradeError(BUSY) from None
    require(listener(runtime) is None, BUSY)


def start_server(root, runtime, revision):
    python = root/'.venv/Scripts/pythonw.exe'
    script = root/'scripts/windows/source_server.py'
    for directory in (root, root/'.venv', python.parent, root/'scripts', script.parent):
        ordinary(directory, True)
    for path in (python, script):
        ordinary(path)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('PYTHON', 'GIT_', 'STELLA_'))}
    env.update(PYTHONUTF8='1', STELLA_FIRST_INSTALL_REVISION=revision)
    return subprocess.Popen([str(python), str(script), '--runtime', str(runtime)], cwd=root,
                            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, close_fds=True)


def wait_ready(root, runtime, revision, child):
    end = time.monotonic() + 240
    while child.poll() is None and time.monotonic() < end:
        time.sleep(.5)
        client = http.client.HTTPConnection('127.0.0.1', PORT, timeout=2)
        try:
            if (runtime/'source-ready-revision').read_text(encoding='ascii').strip() != revision:
                continue
            client.request('GET', '/')
            with client.getresponse() as response:
                if response.status != 200 or b'<html' not in response.read().lower():
                    continue
            if child.poll() is None:
                owner = listener(runtime)
                # The Windows venv redirector may be the parent of the listener.
                if owner and owner[1] == root and child.pid in (owner[0].pid, owner[0].ppid()):
                    client.close()
                    client = http.client.HTTPConnection('127.0.0.1', PORT, timeout=20)
                    client.request('GET', '/api/case-manager/cases')
                    with client.getresponse() as result:
                        if result.status == 200 and isinstance(json.load(result).get('items'), list):
                            return
                        raise UpgradeError(UNSAFE)
        except (OSError, http.client.HTTPException):
            pass
        finally:
            client.close()
    raise UpgradeError('新版未能打开。')


def verify_content(runtime, saved, hashes):
    """Check the old columns even if migrations add columns or new default records."""
    def quote(name):
        return '"' + name.replace('"', '""') + '"'

    with closing(sqlite3.connect((runtime/DB).as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('ATTACH DATABASE ? AS original', ((saved/DB).as_uri()+'?mode=ro',))
        db.execute('BEGIN')
        tables = db.execute("SELECT name FROM original.sqlite_master WHERE type='table'").fetchall()
        for name, in tables:
            if name not in PROTECTED and not any(word in name.lower() for word in
                                                ('settings', 'config', 'preferences', 'attachment')):
                continue
            table = quote(name)
            columns = [r[1] for r in db.execute(f'PRAGMA original.table_info({table})')]
            present = {r[1] for r in db.execute(f'PRAGMA main.table_info({table})')}
            require(columns and set(columns) <= present)
            fields = ','.join(map(quote, columns))
            # The bootstrap kit is independent of the maintenance-only cleanup
            # tools. Compare both snapshots locally without exporting row values.
            query = (f'SELECT {fields} FROM original.{table} EXCEPT '
                     f'SELECT {fields} FROM main.{table} LIMIT 1')
            require(db.execute(query).fetchone() is None)
    from scripts.windows.source_profile_backup import tree_path
    runtime = tree_path(runtime)
    for name, digest in hashes.items():
        if (digest is None or name.parts[0] not in DATA_PATHS
                or name.parts[:2] == ('data', 'history_backups')):
            continue
        for parent in name.parents:
            ordinary(runtime/parent, True)
        ordinary(runtime/name, allow_duplicates=True)
        with (runtime/name).open('rb') as stream:
            require(hashlib.file_digest(stream, 'sha256').digest() == digest)


def restart(root, runtime, child, revision):
    owner = listener(runtime)
    require(owner and owner[1] == root and child.pid in (owner[0].pid, owner[0].ppid()), BUSY)
    stop_server(runtime, owner)
    child.wait(timeout=60)
    return start_server(root, runtime, revision)


def rollback(runtime, saved, child, root, lock):
    """Never swap a live profile. Keep the failed attempt for recovery."""
    if child.poll() is None:
        owner = listener(runtime)
        if owner:
            require(owner[1] == root and child.pid in (owner[0].pid, owner[0].ppid()), RECOVERY)
            stop_server(runtime, owner)
        child.wait(timeout=60)
    require(listener(runtime) is None, RECOVERY)
    pending = runtime.parent/RESTORE
    with lock(runtime/'source.lock'):
        require(not os.path.lexists(pending), RECOVERY)
        saved.rename(pending)
    # A locked file in the tree prevents a directory rename on Windows.
    try:
        runtime.rename(saved.parent/'failed-profile')
    except OSError:
        pending.rename(saved)
        raise
    pending.rename(runtime)


def upgrade(root, runtime, desktop, revision, pending, *, backup, lock, versions):
    verify_location(runtime)
    old = checked_links(desktop, runtime)
    new = checked_links(pending, runtime, root)
    destination = runtime.parent/BACKUPS
    destination.mkdir(exist_ok=True)
    ordinary(destination, True)
    require(not os.path.lexists(runtime.parent/RESTORE), RECOVERY)
    from scripts.windows.source_profile_backup import BackupError, browser_is_running, snapshot
    # Leave the running version alone when backup space or the browser profile
    # is already known to be unavailable. The locked backup checks both again.
    require(not browser_is_running(runtime), BUSY)
    size = snapshot(runtime)[0]
    reserve = (runtime/DB).stat().st_size * 2 + 256 * 1024**2
    require(shutil.disk_usage(destination).free >= size + reserve,
            '空间不够，无法完整备份。已保留原资料，请腾出空间后重试。')
    notify('新版已准备好，正在安全地切换工作台。')
    owner = listener(runtime)
    if owner:
        stop_server(runtime, owner)
    with lock(runtime/'source.lock'):
        notify('正在备份原资料。案件和附件较多时，请耐心等待。')
        before = identities(runtime, versions)
        try:
            saved = backup(runtime, destination)
        except BackupError:
            raise UpgradeError('未能完整备份原资料。请保持电脑开机，稍后重试。') from None
        hashes = profile_hashes(saved)
        require(profile_hashes(runtime) == hashes)
        for name, content in old.items():
            if content is not None:
                with (saved.parent/name).open('xb') as stream:
                    stream.write(content)
                require(current(saved.parent/name) == content, CONFLICT)
        require(checked_links(desktop, runtime) == old, CONFLICT)
    notify('正在核对新版能否打开原来的案件和知识库。')
    child = start_server(root, runtime, revision)
    try:
        wait_ready(root, runtime, revision, child)
        notify('正在验证重开后能否读到原来的案件、附件和设置。')
        child = restart(root, runtime, child, revision)
        wait_ready(root, runtime, revision, child)
        after = identities(runtime, versions)
        require(all(name in after and rows <= after[name] for name, rows in before.items()))
        verify_content(runtime, saved, hashes)
        require(child.poll() is None and checked_links(pending, runtime, root) == new)
        publish_links(desktop, pending, old, new)
    except Exception:
        try:
            rollback(runtime, saved, child, root, lock)
        except Exception:
            raise UpgradeError(RECOVERY) from None
        raise UpgradeError('升级没有完成，已恢复原资料。请稍后重试。') from None


def main():
    root = Path.cwd()
    base = Path(os.environ['LOCALAPPDATA'])
    require(sys.platform == 'win32')
    if len(sys.argv) == 3 and sys.argv[1] == '--shortcut':
        require(root == Path(__file__).resolve().parents[2])
        sys.path.insert(0, str(root))
        from scripts.windows.source_quick import desktop_directory
        install_shortcut(root, desktop_directory(), base/PROFILE, Path(sys.argv[2]).resolve(strict=True))
        return 0
    require(root.parent == base/'StellaSourceVersions')
    sys.path.insert(0, str(root))
    from scripts.windows import source_quick as quick
    if sys.argv[1:] == ['--prepare']:
        # Use exactly the same pinned dependency installer. Do not publish
        # shortcuts or stop the original service while downloads are running.
        with tempfile.TemporaryDirectory(dir=base) as temp:
            quick.desktop_directory = lambda: Path(temp)
            return quick.main()
    require(sys.argv[1:] == ['--switch'])
    from backend.migrations import MIGRATIONS
    from scripts.windows.bootstrap_engine import exclusive_lock
    from scripts.windows.source_profile_backup import backup
    revision = os.environ['STELLA_QUICK_REVISION']
    require(quick.checked_revision(root)[1] == revision)
    desktop = quick.desktop_directory()
    with tempfile.TemporaryDirectory(dir=desktop, prefix='.stella-', ignore_cleanup_errors=True) as temp:
        pending = Path(temp)
        quick.create_links(root, Path(sys.executable), pending)
        upgrade(root, base/PROFILE, desktop, revision, pending, backup=backup, lock=exclusive_lock,
                versions={row[0] for row in MIGRATIONS})
    try:
        os.startfile(f'http://127.0.0.1:{PORT}/')
    except OSError:
        notify('升级完成。以后请双击桌面的 Stella 图标打开。')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except UpgradeError as exc:
        print('安装未完成。' + str(exc), flush=True)
    except (sqlite3.Error, OSError, ValueError, subprocess.SubprocessError) as exc:
        if os.environ.get('GITHUB_ACTIONS') == 'true':
            import traceback
            # Only stage names and numeric error codes, no directories or file contents.
            stages = [frame.name for frame in traceback.extract_tb(exc.__traceback__)]
            print('Windows handoff', stages, type(exc).__name__, getattr(exc, 'winerror', None), flush=True)
        print('安装未完成。未能核实原资料或启动新版。请保留原资料，联系支持人员。', flush=True)
    except Exception:
        print('安装未完成。无法安全切换工作台，已保留原文件和备份。请稍后重试。', flush=True)
    raise SystemExit(1)

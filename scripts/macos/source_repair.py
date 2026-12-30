"""Offline, user-confirmed recovery of a missing .git for an exact Stella source tree."""
import ctypes
import gzip
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys
import tempfile

CATALOG = 'source-repair.json.gz'
OFFICIAL = 'https://github.com/liu-zongjin/apex-legal-os.git'


class RepairError(Exception):
    pass


def commit_record(root, executable, revision, *, env=None):
    def read(*args):
        return subprocess.check_output([executable, '--no-replace-objects', '-C', root, *args, revision],
                                       timeout=30, env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)
                                       ).decode('utf-8')
    return read('cat-file', 'commit'), read('ls-tree', '-rz')


def write_catalog(path, root, executable, revisions, *, env=None):
    """Keep only commit records and tree listings, never a copy of local files."""
    with gzip.open(path, 'wt', encoding='utf-8') as output:
        for revision in revisions:
            commit, index = commit_record(root, executable, revision, env=env)
            output.write(json.dumps([revision, commit, index]) + '\n')


def source_root(app):
    with (app / 'Contents/Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    if (info.get('CFBundleIdentifier') != 'com.stella.source.native'
            or info.get('StellaManagedSourceUpdate') is not True):
        raise RepairError('仅适用于受管的 Stella 源码版。')
    root = Path(info.get('StellaSourceRoot', ''))
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise RepairError('应用记录的源码目录不可用。')
    root = root.resolve(strict=True)
    frontend = info.get('LegalKBFrontendPath')
    if frontend is not None and Path(frontend).resolve() != root / 'frontend':
        raise RepairError('应用前端和源码目录不一致。')
    runtime = Path(os.environ.get('STELLA_SOURCE_RUNTIME',
                                  Path.home() / 'Library/Application Support/StellaSource')).resolve()
    if root == runtime or root in runtime.parents or runtime in root.parents or app in root.parents:
        raise RepairError('源码与应用或资料目录重叠，请先核对安装位置。')
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o002:
        raise RepairError('源码的所有者或权限异常。')
    if (not (root / 'scripts/macos/source_server.py').is_file()
            or not (root / 'scripts/macos/source-update.py').is_file()
            or not os.access(root / '.venv/bin/python', os.X_OK)
            or not os.access(app / 'Contents/MacOS/SourceUpdateHelper', os.X_OK)):
        raise RepairError('当前安装缺少更新组件，请保留原件，在新目录重建客户端。')
    require_missing(root)
    return root, info.get('StellaSourceRevision')


def require_missing(root):
    for directory in (root, *root.parents):
        try:
            (directory / '.git').lstat()
        except FileNotFoundError:
            continue
        if directory == root:
            raise RepairError('源码已存在 Git 记录或链接，不会覆盖。请先点“检查更新”。')
        raise RepairError('源码位于其他 Git 仓库内，请保留原件并核对安装位置。')


def source_blob(root, name):
    # Only read regular, tracked files. Never follow a directory link to a profile.
    parts = name.split('/')
    if (any(part.lower() in ('', '.', '..', '.git', '.venv') for part in parts)
            or any(char in name for char in '\r\n"\\:')):
        raise RepairError('版本清单包含无效路径。')
    path = root
    try:
        for part in parts[:-1]:
            path /= part
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                return None
        path /= parts[-1]
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            return None
        digest = hashlib.sha1(b'blob %d\0' % info.st_size)
        with path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
        return ('100755' if info.st_mode & stat.S_IXUSR else '100644') + ' blob ' + digest.hexdigest()
    except FileNotFoundError:
        return None


def match(root, catalog, expected):
    blobs, found = {}, None
    with gzip.open(catalog, 'rt', encoding='utf-8') as stream:
        for line in stream:
            revision, commit, index = json.loads(line)
            if expected is not None and expected != revision:
                continue
            if not re.fullmatch('[0-9a-f]{40}', revision) or not index.endswith('\0'):
                raise RepairError('版本清单无效。')
            for row in index[:-1].split('\0'):
                identity, name = row.split('\t', 1)
                if name not in blobs:
                    blobs[name] = source_blob(root, name)
                if blobs[name] != identity:
                    break
            else:
                if found:
                    raise RepairError('多个提交的文件完全相同，无法唯一确定旧版本。')
                found = revision, commit.encode('utf-8'), index.encode('utf-8')
    if not found:
        raise RepairError('源码与可核验版本不完全一致。请保留原件，核对本地修改或在新目录恢复。')
    return found


def attach(metadata, root, original):
    if os.name == 'nt':
        if not os.path.samestat(original, root.lstat()):
            raise RepairError('检查期间安装发生变化，请重新检查。')
        # On Windows os.rename refuses any existing destination, even an empty folder.
        os.rename(metadata, root / '.git')
        return
    # Darwin RENAME_EXCL: even an empty directory created concurrently is protected.
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        if not os.path.samestat(original, os.fstat(fd)):
            raise RepairError('检查期间安装发生变化，请重新检查。')
        rename = ctypes.CDLL(None, use_errno=True).renameatx_np
        if rename(fd, os.fsencode(metadata), fd, b'.git', 0x4) != 0:
            raise OSError(ctypes.get_errno(), '无法安全添加 Git 记录')
    finally:
        os.close(fd)


def repair(app, catalog, confirm):
    root, expected = source_root(app)
    def verify():
        if source_root(app) != (root, expected):
            raise RepairError('检查期间安装发生变化，请重新检查。')
        if catalog == app / 'Contents/Resources' / CATALOG:
            info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
            if (catalog.is_symlink() or not catalog.is_file()
                    or hashlib.sha256(catalog.read_bytes()).hexdigest() != info.get('StellaSourceCatalogDigest')):
                raise RepairError('应用内的版本清单校验失败，请保留原安装。')
        return match(root, catalog, expected)
    return rebuild(root, '/usr/bin/git', verify, confirm)


def rebuild(root, executable, verify, confirm, *, autocrlf=None):
    """Shared offline transaction. The Mac copy also ships as a standalone script."""
    original = root.stat()
    revision, commit, index = verify()
    env = dict(PATH='/usr/bin:/bin', HOME='/var/empty', XDG_CONFIG_HOME='/var/empty',
               LC_ALL='C', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='', GIT_NO_LAZY_FETCH='1')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    if os.name == 'nt':
        for key in ('SystemRoot', 'TEMP', 'TMP', 'PATH'):
            if key in os.environ:
                env[key] = os.environ[key]
    with tempfile.TemporaryDirectory(prefix='.stella-repair-', dir=root.parent) as folder:
        # Rebuild a self-contained, shallow checkout outside the installation.
        subprocess.run([executable, 'init', '-q', '--template=', folder], cwd=folder, env=env,
                       timeout=15, capture_output=True, check=True, creationflags=flags)
        metadata = Path(folder) / '.git'
        def git(*args, data=None):
            return subprocess.run([executable, '--git-dir', metadata, '--work-tree', root,
                                   '-c', 'core.hooksPath=/dev/null', *args], cwd=root, env=env,
                                  input=data, timeout=120, capture_output=True, check=True,
                                  creationflags=flags).stdout.strip()

        if autocrlf is not None:
            git('config', 'core.autocrlf', autocrlf)
            git('config', 'core.filemode', 'false')
        if git('hash-object', '-w', '-t', 'commit', '--stdin', data=commit) != revision.encode():
            raise RepairError('版本记录校验失败。')
        entries = [row.split(b'\t', 1) for row in index[:-1].split(b'\0')]
        git('update-index', '-z', '--index-info', data=index)
        if commit.split(b'\n', 1)[0] != b'tree ' + git('write-tree', '--missing-ok'):
            raise RepairError('目录树校验失败。')
        paths = b'\n'.join(name for _, name in entries) + b'\n'
        filters = ['--no-filters'] if autocrlf is None else []
        hashes = git('hash-object', '-w', *filters, '--stdin-paths', data=paths)
        if hashes.splitlines() != [identity.split()[-1] for identity, _ in entries]:
            raise RepairError('核对时源码发生变化，请重新检查。')
        (metadata / 'shallow').write_bytes(revision.encode('ascii') + b'\n')
        git('update-ref', '--no-deref', 'HEAD', revision)
        git('remote', 'add', 'origin', OFFICIAL)
        git('fsck', '--full', '--no-dangling')
        if git('status', '--porcelain', '--untracked-files=normal'):
            raise RepairError('检测到本地修改或额外文件，已保留当前目录。')
        if not confirm(revision):
            raise RepairError('已取消。')
        if (git('status', '--porcelain', '--untracked-files=normal')
                or verify() != (revision, commit, index)):
            raise RepairError('检查期间安装发生变化，请重新检查。')
        attach(metadata, root, original)
    return revision


def running_app():
    output = subprocess.check_output(['/bin/ps', '-axww', '-o', 'comm='], timeout=10, text=True)
    apps = set()
    for line in output.splitlines():
        if line.startswith('/') and line.endswith('.app/Contents/MacOS/Stella'):
            app = Path(line).parents[2]
            with (app / 'Contents/Info.plist').open('rb') as stream:
                if plistlib.load(stream).get('CFBundleIdentifier') == 'com.stella.source.native':
                    apps.add(app)
    if len(apps) != 1:
        raise RepairError('请只打开需要修复的一个 Stella 源码版，再运行本工具。')
    return apps.pop()


def prompt(revision):
    print('已完整匹配源码版本 ' + revision[:10] + '。只会添加缺失的 .git，不更新程序或更改资料。')
    return input('输入 Y 并按回车修复，直接回车取消。').strip().lower() == 'y'


def main():
    here = Path(__file__).resolve().parent
    bundled = sys.argv[1:] == ['--confirmed'] and here.name == 'Resources' and here.parent.name == 'Contents'
    try:
        if bundled:
            app = here.parent.parent
            if not source_root(app)[1]:
                raise RepairError('无法确认应用构建版本。')
        else:
            print('Stella 源码版离线修复。正在核对运行中的应用和源码，请稍候。', flush=True)
            app = running_app()
            marker = source_root(app)[0] / '.venv/.stella-source-managed'
            if marker.is_symlink() or not marker.is_file():
                print('另发现依赖环境缺少受管标记。可先恢复版本检查，正式更新前仍需核实或重建依赖环境。')
        revision = repair(app, here / CATALOG, (lambda _: True) if bundled else prompt)
    except RepairError as exc:
        message = str(exc)
    except (OSError, EOFError, ValueError, TypeError, RuntimeError, subprocess.SubprocessError,
            plistlib.InvalidFileException, KeyboardInterrupt):
        message = '无法完成离线核验，请检查系统 Git、目录权限、可用空间和修复文件。'
    else:
        print(json.dumps(dict(revision=revision)) if bundled else
              '已恢复 ' + revision[:10] + ' 的 Git 版本记录。请回到 Stella，点击左上角“检查更新…”。')
        return 0
    print(json.dumps(dict(error=message)) if bundled else '未修复。' + message)
    return 0 if bundled else 1


if __name__ == '__main__':
    sys.exit(main())

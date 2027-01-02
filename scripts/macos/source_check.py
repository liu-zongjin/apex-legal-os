"""Read a managed Mac checkout without relying on a shell or a parent repository."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

GIT_PATHS = ('/usr/bin/git', '/opt/homebrew/bin/git', '/usr/local/bin/git')
LOCAL_GIT_ENV = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
                 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_SHALLOW_FILE', 'GIT_GRAFT_FILE',
                 'GIT_IMPLICIT_WORK_TREE', 'GIT_PREFIX', 'GIT_NAMESPACE', 'GIT_REPLACE_REF_BASE')


class CheckoutProblem(Exception):
    def __init__(self, title, detail):
        self.title = title
        self.detail = detail
        super().__init__(title + '。' + detail)


class MissingMetadata(CheckoutProblem):
    pass


def git_environment():
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0', LC_ALL='C')
    for key in LOCAL_GIT_ENV:
        env.pop(key, None)
    return env


def components_match(app, root, info, revision):
    resources = app / 'Contents/Resources'
    catalog = resources / 'source-repair.json.gz'
    helper = app / 'Contents/MacOS/SourceUpdateHelper'
    components = ('source_check.py', 'source_repair.py')
    for name in ('source_routes.py', 'source-release.pub'):
        path, bundled = root / 'scripts' / name, resources / name
        if (path.is_symlink() or bundled.is_symlink() or path.exists() != bundled.exists()
                or (path.exists() and (not path.is_file() or not bundled.is_file()
                                       or path.read_bytes() != bundled.read_bytes()))):
            return False
    return (info.get('StellaManagedSourceUpdate') is True and info.get('StellaSourceRevision') == revision
            and not helper.is_symlink() and helper.is_file() and os.access(helper, os.X_OK)
            and not catalog.is_symlink() and catalog.is_file()
            and hashlib.sha256(catalog.read_bytes()).hexdigest() == info.get('StellaSourceCatalogDigest')
            and all(not (resources / name).is_symlink() and (resources / name).is_file()
                    and (resources / name).read_bytes() == (root / 'scripts/macos' / name).read_bytes()
                    for name in components))


def managed_metadata(root):
    """Recover only a lost .git pointer with a unique, private reverse link."""
    versions = root.parent
    base = versions.parent
    cache = versions / 'source-cache.git'
    if (not re.fullmatch(r'candidate-[0-9a-f]{32}', root.name) or versions.name != 'versions'
            or base.name != 'StellaSourceUpdates'):
        return None

    def private(path, directory=False):
        info = path.lstat()
        kind = stat.S_ISDIR if directory else stat.S_ISREG
        return kind(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022

    try:
        if not all(private(path, True) for path in (base, versions, root, cache, cache / 'worktrees')):
            return None
        for path, signature in ((base / '.stella-managed', b'Stella source updates v1\n'),
                                (cache / '.stella-managed', b'Stella source cache v1\n')):
            if not private(path) or path.read_bytes() != signature:
                return None
        matches = [entry for entry in (cache / 'worktrees').iterdir()
                   if private(entry, True) and private(entry / 'gitdir')
                   and (entry / 'gitdir').read_bytes().rstrip(b'\n') == os.fsencode(root / '.git')]
        if len(matches) != 1:
            return None
        entry = matches[0]
        if (all(private(entry / name) for name in ('commondir', 'HEAD', 'index'))
                and (entry / 'commondir').read_bytes().strip() == b'../..'
                and re.fullmatch(rb'[0-9a-f]{40}', (entry / 'HEAD').read_bytes().strip())):
            return entry
    except FileNotFoundError:
        pass
    return None


def checkout(root, *, allow_changes=False, recover=True):
    """Return (Git executable, HEAD, recovered metadata) or a safe diagnostic."""
    try:
        root = Path(root).resolve(strict=True)
        pointer = root / '.git'
        metadata = None
        try:
            mode = pointer.lstat().st_mode
        except FileNotFoundError:
            metadata = managed_metadata(root) if recover else None
            if metadata is None:
                raise MissingMetadata('源码目录缺少 Git 仓库信息',
                                      '未找到 .git。请保留当前源码，使用完整的 Git 克隆重建受管客户端。')
        else:
            if stat.S_ISREG(mode):
                with pointer.open('rb') as stream:
                    line = stream.readline(4096).rstrip(b'\r\n')
                if not line.startswith(b'gitdir: ') or not line[8:] or not (root / os.fsdecode(line[8:])).is_dir():
                    raise CheckoutProblem('Git 工作树连接已失效',
                                          '源码关联的 Git 目录无法访问。请检查原仓库或 source-cache.git 是否已移动或删除。')
            elif not stat.S_ISDIR(mode):
                raise CheckoutProblem('Git 仓库信息异常', '请保留安装并检查 .git 的类型及来源。')
        return read_checkout(root, metadata, allow_changes)
    except PermissionError as exc:
        raise CheckoutProblem('没有权限读取源码', '请检查 Stella 对源码及 Git 目录的访问权限。') from exc
    except (OSError, ValueError, RuntimeError) as exc:
        raise CheckoutProblem('无法访问源码目录', '请检查实际应用连接的目录及 Git 工作树是否完整。') from exc


def read_checkout(root, metadata, allow_changes):
    env = git_environment()
    options = ['-C', str(root), '-c', 'core.hooksPath=/dev/null']
    if metadata:
        options += ['--git-dir', str(metadata), '--work-tree', str(root)]
    problem = CheckoutProblem('无法运行 Git', '请检查 Apple 命令行开发工具或本机的 Homebrew Git。')
    for executable in GIT_PATHS:
        if not os.access(executable, os.X_OK):
            continue

        def run(*args, timeout=10):
            return subprocess.run([executable, *options, *args], env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=timeout, check=True).stdout

        stage = 'Git 工具'
        try:
            run('--version')
            stage = 'Git 仓库'
            top = run('rev-parse', '--show-toplevel').rstrip(b'\n')
            if not top or not root.samefile(os.fsdecode(top)):
                raise CheckoutProblem('源码与 Git 仓库不匹配', '请核对应用所连接的源码根目录。')
            stage = '本地提交号'
            revision = run('rev-parse', '--verify', 'HEAD^{commit}').strip()
            if not re.fullmatch(rb'[0-9a-f]{40}', revision):
                raise CheckoutProblem('本地 Git 提交号无效', '请检查仓库是否完整。')
            if not allow_changes:
                stage = '本地修改'
                if run('status', '--porcelain', '--untracked-files=normal', timeout=30):
                    raise CheckoutProblem('本地源码包含修改', '为保留本地修改，已暂停自动更新。')
            return executable, revision.decode('ascii'), metadata
        except subprocess.TimeoutExpired as exc:
            raise CheckoutProblem('检查' + stage + '超时', '请确认源码目录在本机可用，稍后重试。') from exc
        except subprocess.CalledProcessError as exc:
            error = exc.stderr.lower()
            if b'dubious ownership' in error or b'unsafe repository' in error:
                raise CheckoutProblem('Git 拒绝访问此仓库', '请核实源码目录的所有者，不要关闭 Git 安全检查。') from exc
            if b'permission denied' in error or b'operation not permitted' in error:
                raise PermissionError from exc
            if stage == 'Git 工具':
                continue
            if any(key in error for key in (b'unknown repository extension', b'unsupported repository',
                                            b'expected repo version', b'unknown index entry format')):
                problem = CheckoutProblem('Git 版本不兼容', '请使用支持此仓库格式的 Git 版本。')
                continue
            if b'index file' in error or b'index version' in error:
                raise CheckoutProblem('Git 索引无法读取', '请保留当前源码与索引，检查本地修改后再恢复。') from exc
            raise CheckoutProblem('无法读取' + stage, '请检查 Git 仓库是否完整，保留当前安装和本地修改。') from exc
        except (FileNotFoundError, PermissionError):
            if stage != 'Git 工具':
                raise
    raise problem


if __name__ == '__main__':
    try:
        git, revision, metadata = checkout(sys.argv[1])
        result = dict(git=git, revision=revision, recovered=bool(metadata))
    except CheckoutProblem as error:
        result = dict(title=error.title, detail=error.detail, missing=isinstance(error, MissingMetadata))
    print(json.dumps(result))

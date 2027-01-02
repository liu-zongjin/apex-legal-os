"""Verify Windows source checkouts and reclaim unchanged, retired environments."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import uuid

NAME = re.compile(r'candidate-[0-9a-f]{32}\Z')
REPARSE_POINT = 0x400


def ordinary(path):
    info = path.lstat()
    return not (stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & REPARSE_POINT)


def candidate_path(versions, name):
    if not NAME.fullmatch(name) or not ordinary(versions):
        raise ValueError('invalid versions directory or candidate')
    candidate = versions / name
    if not ordinary(candidate) or not candidate.is_dir():
        raise ValueError('candidate is not an ordinary directory')
    return candidate


def inventory(directory):
    if not ordinary(directory) or not directory.is_dir():
        raise ValueError('environment is not an ordinary directory')
    items = {}
    def visit(folder):
        with os.scandir(folder) as entries:
            paths = [Path(item.path) for item in entries]
        for path in paths:
            info = path.lstat()
            if not ordinary(path):
                raise ValueError('environment contains a link or reparse point')
            relative = path.relative_to(directory).as_posix()
            if stat.S_ISDIR(info.st_mode):
                items[relative] = 'directory'
                visit(path)
            elif stat.S_ISREG(info.st_mode):
                digest = hashlib.sha256()
                with path.open('rb') as source:
                    for block in iter(lambda: source.read(1024 * 1024), b''):
                        digest.update(block)
                items[relative] = digest.hexdigest()
            else:
                raise ValueError('environment contains a special file')
    visit(directory)
    return items


class CheckoutError(Exception):
    pass


class MissingMetadata(CheckoutError):
    pass


def run_git(executable, *args, timeout=15):
    result = subprocess.run(
        [executable, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        encoding='utf-8', errors='replace', timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        env=dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0'))
    return result.stdout.rstrip('\r\n') if result.returncode == 0 else None


def inspect_checkout(root):
    """Do not mistake a ZIP or an incomplete copy for the enclosing repository."""
    if not root.is_dir():
        raise CheckoutError('找不到 Stella 连接的源码目录。请检查目录是否已移动或删除。')
    executable = shutil.which('git')
    if not executable:
        raise CheckoutError('Stella 找不到 Git。请检查 Git for Windows 是否已安装并加入 PATH，重新打开 Stella 后再试。')
    # Subsequent installation steps invoke Git in the same environment.
    if any(name in os.environ for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE',
                                           'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES')):
        raise CheckoutError('当前环境指定了其他 Git 仓库或索引。请在普通终端重新检查。')
    git_error = 'Stella 无法运行 Git。请检查 Git for Windows 是否可用。'
    problem = '无法读取本地源码版本。请检查源码目录权限和 Git 仓库是否完整。'
    try:
        pointer = root / '.git'
        if not os.path.lexists(pointer):
            if not run_git(executable, '--version'):
                raise CheckoutError(git_error)
            raise MissingMetadata('源码目录缺少 Git 仓库信息（.git）。请保留原安装，在新目录完整克隆源码后再恢复入口。')
        if not ordinary(pointer) or not (pointer.is_file() or pointer.is_dir()):
            raise CheckoutError(problem)
        args = (executable, '-C', str(root))
        identity = run_git(*args, 'rev-parse', '--show-toplevel', '--verify', 'HEAD^{commit}')
        if not identity:
            if not run_git(executable, '--version'):
                raise CheckoutError(git_error)
            raise CheckoutError(problem)
        top, _, revision = identity.rpartition('\n')
        if not top or not root.samefile(top):
            raise CheckoutError('源码目录与 Git 仓库根目录不匹配。请检查实际安装位置和 .git。')
        if not re.fullmatch(r'[0-9a-f]{40}', revision):
            raise CheckoutError(problem)
        problem = '无法检查本地源码修改。请保留现有安装并检查 Git 仓库。'
        changes = run_git(*args, 'status', '--porcelain', '--untracked-files=normal', timeout=30)
        if changes is None:
            raise CheckoutError(problem)
        return executable, revision, changes
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise CheckoutError(problem) from exc


def checked_revision(root):
    executable, revision, changes = inspect_checkout(root)
    if changes:
        raise CheckoutError('本地源码包含修改，已暂停安装或更新。请先检查并保留本地修改。')
    return executable, revision


def clean_source(candidate):
    try:
        checked_revision(candidate)
        return True
    except CheckoutError:
        return False


def record(versions, runtime, name):
    env = candidate_path(versions, name) / '.venv'
    files = inventory(env)
    manifests = runtime / 'source-environment-inventories'
    manifests.mkdir(parents=True, exist_ok=True)
    if not ordinary(manifests):
        raise ValueError('inventory directory is a link')
    destination = manifests / (name + '.json')
    if destination.exists() or destination.is_symlink():
        raise ValueError('inventory already exists')
    temporary = manifests / (uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps({'version': 1, 'candidate': name, 'files': files},
                                        ensure_ascii=True, sort_keys=True), encoding='utf-8')
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def prune(versions, runtime, current, previous):
    manifests = runtime / 'source-environment-inventories'
    if not manifests.exists() or not ordinary(manifests):
        return []
    removed = []
    for manifest in manifests.glob('candidate-*.json'):
        name = manifest.stem
        if name in (current, previous) or not NAME.fullmatch(name):
            continue
        try:
            if not ordinary(manifest) or not manifest.is_file():
                continue
            data = json.loads(manifest.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or data.get('version') != 1 or data.get('candidate') != name or not isinstance(data.get('files'), dict):
                continue
            candidate = candidate_path(versions, name)
            if not clean_source(candidate):
                continue
            env = candidate / '.venv'
            if inventory(env) != data['files']:
                continue
            shutil.rmtree(env)
            manifest.unlink()
            removed.append(name)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            # Unknown or modified files always win over reclaiming space.
            continue
    return removed


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('revision').add_argument('root', type=Path)
    for action in ('record', 'prune'):
        options = actions.add_parser(action)
        options.add_argument('--versions', type=Path, required=True)
        options.add_argument('--runtime', type=Path, required=True)
        options.add_argument('--current', required=True)
        options.add_argument('--previous', default='')
    args = parser.parse_args()
    if args.action == 'revision':
        try:
            print(checked_revision(args.root)[1])
        except CheckoutError as exc:
            parser.exit(1, str(exc) + '\n')
    elif args.action == 'record':
        record(args.versions, args.runtime, args.current)
    else:
        print('Retired unchanged environments removed: ' + str(len(prune(
            args.versions, args.runtime, args.current, args.previous))))


if __name__ == '__main__':
    main()

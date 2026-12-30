"""Bind offline Git recovery to the exact managed Windows browser installation."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zlib

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.macos.source_repair import RepairError, commit_record, rebuild, require_missing, source_blob
from scripts.windows.source_storage import CheckoutError, checked_revision, ordinary, run_git

RECORD = '.stella-source-repair-v1.json.gz'
INVALID = '无法核对当前安装的版本清单，请保留原安装。'
FAILURES = (OSError, ValueError, TypeError, EOFError, zlib.error, subprocess.SubprocessError, CheckoutError, RepairError)


def location(root):
    environment = root / '.venv'
    marker = environment / '.stella-source-managed'
    if (not root.is_absolute() or not ordinary(root) or not ordinary(environment)
            or not ordinary(marker) or not marker.is_file()):
        raise RepairError(INVALID)
    return environment / RECORD


def fingerprint(root, index):
    # Git for Windows can check out CRLF for an LF blob. Also require the
    # original on-disk bytes, so a line-ending-only edit cannot pass recovery.
    digest = hashlib.sha256()
    if not index or not index.endswith('\0'):
        raise RepairError(INVALID)
    for entry in index[:-1].split('\0'):
        identity, name = entry.split('\t', 1)
        if not re.fullmatch(r'100(?:644|755) blob [0-9a-f]{40}', identity):
            raise RepairError(INVALID)
        blob = source_blob(root, name)
        if not blob:
            raise RepairError('源码文件缺失或含链接，已保留原安装。')
        digest.update(blob.encode('ascii'))
    return digest.hexdigest()


def read_record(root):
    path = location(root)
    if not ordinary(path) or not path.is_file():
        raise RepairError(INVALID)
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        data = json.load(stream)
    if (not isinstance(data, dict) or data.get('root') != str(root.resolve())
            or not all(isinstance(data.get(key), str) for key in ('revision', 'commit', 'index', 'files'))
            or not re.fullmatch('[0-9a-f]{40}', data['revision'])
            or data.get('autocrlf') not in ('false', 'true', 'input')):
        raise RepairError(INVALID)
    return data


def record(root, expected):
    path = location(root)
    if os.path.lexists(path):
        read_record(root)
    executable, revision = checked_revision(root)
    if revision != expected:
        raise RepairError('安装期间源码版本已变化。')
    commit, index = commit_record(root, executable, revision)
    mode = (run_git(executable, '-C', str(root), 'config', '--get', 'core.autocrlf') or 'false').lower()
    mode = {'yes': 'true', 'on': 'true', '1': 'true', 'no': 'false', 'off': 'false', '0': 'false'}.get(mode, mode)
    if mode not in ('false', 'true', 'input'):
        raise RepairError('无法确认 Git 的换行符设置。')
    data = dict(root=str(root.resolve()), revision=revision, commit=commit, index=index,
                autocrlf=mode, files=fingerprint(root, index))
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        name = Path(temporary.name)
    try:
        with gzip.open(name, 'wt', encoding='utf-8') as stream:
            json.dump(data, stream)
        if checked_revision(root)[1] != expected or location(root) != path:
            raise RepairError('安装期间源码版本已变化。')
        os.replace(name, path)
        if read_record(root) != data:
            raise RepairError(INVALID)
    finally:
        name.unlink(missing_ok=True)


def offer(root):
    """Read only the receipt. Never write or scan the tree on a background check."""
    try:
        require_missing(root)
        if shutil.which('git'):
            return read_record(root)['revision']
    except FAILURES:
        return None


def restore(root, expected, verify_entry):
    executable = shutil.which('git')
    if not executable:
        raise RepairError('请检查 Git for Windows 并重新打开 Stella。')
    require_missing(root)
    data = read_record(root)
    if data['revision'] != expected:
        raise RepairError('安装版本已变化，请重新检查。')

    def verify():
        require_missing(root)
        if read_record(root) != data or fingerprint(root, data['index']) != data['files']:
            raise RepairError('本地源码与安装时不一致，请保留原件并核对修改。')
        return expected, data['commit'].encode(), data['index'].encode()

    def confirm(revision):
        verify_entry(root)
        return revision == expected

    verify_entry(root)
    return rebuild(root, executable, verify, confirm, autocrlf=data['autocrlf'])


if __name__ == '__main__':
    try:
        record(Path(sys.argv[1]), sys.argv[2])
    except FAILURES as exc:
        raise SystemExit(str(exc) if isinstance(exc, (RepairError, CheckoutError)) else INVALID)

"""Prepare an independent stable source worktree using a private Git cache."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

OFFICIAL = 'https://github.com/liu-zongjin/apex-legal-os.git'
STABLE_REF = 'refs/heads/stella-stable'


class CheckoutError(Exception):
    pass


def is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return path.is_symlink() or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def git(*arguments, timeout=60, allow_failure=False, executable=None):
    executable = executable or shutil.which('git')
    if not executable:
        raise CheckoutError('找不到 Git。')
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    try:
        hooks = 'NUL' if os.name == 'nt' else '/dev/null'
        result = subprocess.run([executable, '-c', 'core.hooksPath=' + hooks, *arguments],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, errors='replace',
                                timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CheckoutError('Git 操作未完成，请检查网络或源码目录。') from exc
    if result.returncode and not allow_failure:
        raise CheckoutError('Git 操作未完成，请检查网络或源码目录。')
    return result


def prepare(versions, root, current, expected, *, official=OFFICIAL, executable=None):
    if not all(re.fullmatch(r'[0-9a-f]{40}', revision or '') for revision in (current, expected)):
        raise CheckoutError('源码版本无效。')
    if is_link(versions) or is_link(root):
        raise CheckoutError('源码或版本目录是链接，已停止更新。')
    versions = versions.resolve(strict=True)
    root = root.resolve(strict=True)
    def run(*args, **options):
        return git(*args, executable=executable, **options)
    cache = versions / 'source-cache.git'
    if is_link(cache):
        raise CheckoutError('源码缓存路径无效。')
    if not cache.exists():
        run('init', '--bare', str(cache))
        (cache / '.stella-managed').write_text('Stella source cache v1\n', encoding='ascii')
    elif is_link(cache / '.stella-managed') or not (cache / '.stella-managed').is_file() or not (cache / 'HEAD').is_file():
        raise CheckoutError('源码缓存来源不明，已保留。')
    if run('--git-dir', str(cache), 'cat-file', '-e', current + '^{commit}', allow_failure=True).returncode:
        run('--git-dir', str(cache), 'fetch', '--no-tags', '--depth=1', str(root), 'HEAD', timeout=600)
    refspec = '+' + STABLE_REF + ':refs/remotes/stella/stable'
    run('--git-dir', str(cache), 'fetch', '--no-tags', '--depth=1', official, refspec, timeout=1200)

    def check_remote():
        if run('--git-dir', str(cache), 'rev-parse', '--verify', 'refs/remotes/stella/stable').stdout.strip() != expected:
            raise CheckoutError('稳定版本在检查后发生变化，请重新检查更新。')

    def is_ancestor():
        result = run('--git-dir', str(cache), 'merge-base', '--is-ancestor', current, expected,
                     allow_failure=True)
        if result.returncode not in (0, 1):
            raise CheckoutError('无法验证源码版本的先后关系。')
        return result.returncode == 0

    check_remote()
    verified = is_ancestor()
    for amount in (64, 256, 1024):
        if verified:
            break
        run('--git-dir', str(cache), 'fetch', '--no-tags', '--deepen=' + str(amount), official, refspec, timeout=1200)
        check_remote()
        verified = is_ancestor()
    if not verified:
        raise CheckoutError('无法确认稳定版本位于当前源码之后，已停止以避免降级。')
    candidate = versions / ('candidate-' + uuid.uuid4().hex)
    run('--git-dir', str(cache), 'worktree', 'add', '--detach', str(candidate), expected, timeout=600)
    if run('-C', str(candidate), 'rev-parse', '--verify', 'HEAD').stdout.strip() != expected:
        raise CheckoutError('候选源码版本不一致。')
    return candidate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--versions', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--current', required=True)
    parser.add_argument('--expected', required=True)
    args = parser.parse_args()
    print(json.dumps({'candidate': str(prepare(args.versions, args.root, args.current, args.expected))}, ensure_ascii=True))


if __name__ == '__main__':
    try:
        main()
    except (CheckoutError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

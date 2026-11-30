"""Prepare a verified source checkout using a private Git cache."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import uuid

OFFICIAL = 'https://github.com/liu-zongjin/apex-legal-os.git'
STABLE_REF = 'refs/heads/stella-stable'
CHANNELS = {'stable': STABLE_REF, 'main': 'refs/heads/main'}


class CheckoutError(Exception):
    pass


def is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return path.is_symlink() or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def remove_tree(path):
    """Remove a verified tree, including Git's read-only objects on Windows."""
    def retry(function, name, error):
        if not isinstance(error[1], PermissionError) or is_link(Path(name)):
            raise error[1]
        os.chmod(name, stat.S_IREAD | stat.S_IWRITE)
        function(name)
    shutil.rmtree(path, onerror=retry)


def git(*arguments, timeout=60, allow_failure=False, executable=None):
    executable = executable or shutil.which('git')
    if not executable:
        raise CheckoutError('找不到 Git。')
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    command = [executable, '-c', 'core.hooksPath=' + ('NUL' if os.name == 'nt' else '/dev/null'), *arguments]
    def diagnostic(value):
        # Git credentials must not be written into persistent update logs.
        value = str(value or '')
        return re.sub(r'(https?://)[^/@\s]+@', r'\1[redacted]@', value)[-6000:]
    try:
        result = subprocess.run(command,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, errors='replace',
                                timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CheckoutError('Git 命令执行失败：' + diagnostic(subprocess.list2cmdline(command) if os.name == 'nt' else shlex.join(command))
                            + '\n原因：' + diagnostic(exc)) from exc
    if result.returncode and not allow_failure:
        raise CheckoutError('Git 命令失败：' + diagnostic(subprocess.list2cmdline(command) if os.name == 'nt' else shlex.join(command))
                            + '\n退出码：' + str(result.returncode)
                            + '\n错误输出：' + (diagnostic(result.stderr) or '（无）'))
    return result


def _prepare(versions, root, current, expected, *, official=OFFICIAL, executable=None,
             channel='stable', independent=False):
    if not all(re.fullmatch(r'[0-9a-f]{40}', revision or '') for revision in (current, expected)):
        raise CheckoutError('源码版本无效。')
    if channel not in CHANNELS:
        raise CheckoutError('源码更新通道无效。')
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
    remote_ref = 'refs/remotes/stella/' + channel
    refspec = '+' + CHANNELS[channel] + ':' + remote_ref
    run('--git-dir', str(cache), 'fetch', '--no-tags', '--depth=1', official, refspec, timeout=1200)

    def check_remote():
        actual = run('--git-dir', str(cache), 'rev-parse', '--verify', remote_ref).stdout.strip()
        if actual != expected:
            raise CheckoutError(f'所选 {channel} 通道版本发生变化或与所选通道不符：当前为 {actual}，目标为 {expected}。'
                                '稳定通道不会自动跟随 main；请核对通道并重新检查。')

    def is_ancestor():
        result = run('--git-dir', str(cache), 'merge-base', '--is-ancestor', current, expected,
                     allow_failure=True)
        if result.returncode not in (0, 1):
            raise CheckoutError('无法验证源码版本的先后关系，Git 退出码 '
                                + str(result.returncode) + '：' + result.stderr[-6000:])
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
        raise CheckoutError(f'无法确认 {channel} 通道目标位于当前源码之后，已停止以避免降级。'
                            '如果当前安装来自较新的 main，请继续使用 main 通道或等待稳定通道追上。')
    candidate = versions / ('candidate-' + uuid.uuid4().hex)
    if independent:
        # A worktree depends on the cache's metadata. A self-contained clone can
        # survive cache cleanup and is still staged at the exact verified commit.
        try:
            run('init', str(candidate))
            # The cache itself may be shallow, especially when the installed
            # source was originally cloned with --depth=1. Without this flag
            # Git can exit successfully but silently reject the shallow ref.
            run('-C', str(candidate), 'fetch', '--update-shallow', '--no-tags', str(cache), expected, timeout=600)
            run('-C', str(candidate), 'cat-file', '-e', expected + '^{commit}')
            run('-C', str(candidate), 'checkout', '--detach', expected, timeout=600)
            run('-C', str(candidate), 'remote', 'add', 'origin', official)
        except Exception:
            if candidate.is_dir() and not is_link(candidate):
                try:
                    remove_tree(candidate)
                except OSError as exc:
                    print('未能清理本次候选目录：' + str(candidate) + '；' + str(exc), file=sys.stderr)
            raise
    else:
        run('--git-dir', str(cache), 'worktree', 'add', '--detach', str(candidate), expected, timeout=600)
    if run('-C', str(candidate), 'rev-parse', '--verify', 'HEAD').stdout.strip() != expected:
        raise CheckoutError('候选源码版本不一致。')
    return candidate


def prepare(versions, root, current, expected, *, official=OFFICIAL, executable=None,
            channel='stable', independent=False):
    cache = versions / 'source-cache.git'
    cache_existed = cache.exists() or is_link(cache)
    try:
        return _prepare(versions, root, current, expected, official=official, executable=executable,
                        channel=channel, independent=independent)
    except Exception:
        # Only discard a cache created by this invocation. Existing caches can
        # contain the Git metadata of other installed worktrees.
        if independent and not cache_existed and not is_link(cache) and (cache / '.stella-managed').is_file():
            try:
                remove_tree(cache)
                print('已清理本次失败时新建的源码缓存：' + str(cache), file=sys.stderr)
            except OSError as exc:
                print('未能清理本次新建的源码缓存：' + str(cache) + '；' + str(exc), file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--versions', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--current', required=True)
    parser.add_argument('--expected', required=True)
    parser.add_argument('--channel', choices=tuple(CHANNELS), default='stable')
    parser.add_argument('--independent', action='store_true')
    args = parser.parse_args()
    print(json.dumps({'candidate': str(prepare(args.versions, args.root, args.current, args.expected,
                                               channel=args.channel, independent=args.independent))}, ensure_ascii=True))


if __name__ == '__main__':
    try:
        main()
    except (CheckoutError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

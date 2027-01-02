"""Prepare a verified source checkout using a private Git cache."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import queue
import re
import shlex
import signal
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid

if __package__:
    from . import source_routes
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import source_routes

OFFICIAL = source_routes.GITHUB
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


def _stop_fetch_group(process):
    """Give Git and its helpers the same five-second shutdown window."""
    deadline = time.monotonic() + 5
    try:
        os.killpg(process.pid, signal.SIGTERM)
        while time.monotonic() < deadline:
            if process.poll() is not None:
                # The leader has exited, but git-remote-https may still be closing files.
                os.killpg(process.pid, 0)
            time.sleep(.05)
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except PermissionError:
        # Darwin can report EPERM while the last exited group member is reaped.
        if sys.platform != 'darwin' or process.poll() is None:
            raise


def network_fetch(*arguments, proxy=None, executable=None, timeout=3600, attempts=3, progress=None, http1_fallback=False):
    """Fetch with bounded retries and progress without exposing credentials."""
    executable = executable or shutil.which('git')
    if not executable:
        raise CheckoutError('找不到 Git。')
    command = [executable, '-c', 'core.hooksPath=' + ('NUL' if os.name == 'nt' else '/dev/null'),
               *arguments]
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_HTTP_LOW_SPEED_LIMIT='65536' if source_routes.GITEE in arguments else '1024',
               GIT_HTTP_LOW_SPEED_TIME='15' if source_routes.GITEE in arguments or OFFICIAL in arguments else '180')
    if proxy is not None:
        # Pass through a repository-specific proxy to the staging cache
        # without exposing it in argv, progress or persistent Git config.
        value = ('http.proxy=' + proxy).replace("'", "'\\''")
        env['GIT_CONFIG_PARAMETERS'] = (env.get('GIT_CONFIG_PARAMETERS', '') + " '" + value + "'").strip()
    transient = re.compile(r'early eof|unexpected (?:disconnect|eof)|timed? out|connection (?:was )?(?:reset|refused)|'
                           r'failed to connect|could not resolve host|operation too slow|http (?:429|5\d\d)|'
                           r'http/?2|curl 92|network|unable to access', re.I)
    def emit(message):
        if progress:
            try:
                progress(message)
            except OSError as exc:
                print('进度日志写入失败：' + str(exc), file=sys.stderr)
    last = ''
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        # A per-command HTTP/1.1 retry addresses common HTTP/2 proxy failures
        # without changing the user's Git or proxy configuration.
        attempt_command = ([command[0], '-c', 'http.version=HTTP/1.1', *command[1:]]
                           if http1_fallback and attempt > 1 else command)
        emit(f'获取官方源码：第 {attempt}/{attempts} 次，最多等待 {timeout} 秒；弱网时请保持窗口打开。')
        output = queue.Queue()
        try:
            process = subprocess.Popen(attempt_command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.PIPE, env=env, start_new_session=os.name != 'nt')
        except OSError as exc:
            raise CheckoutError('无法启动 Git：' + str(exc)) from exc
        def read_error(stream=process.stderr, destination=output):
            while True:
                chunk = os.read(stream.fileno(), 1024)
                if not chunk:
                    break
                destination.put(chunk)
        thread = threading.Thread(target=read_error, daemon=True)
        thread.start()
        chunks, last_heartbeat, timed_out = deque(maxlen=64), started, False
        while process.poll() is None:
            try:
                chunks.append(output.get(timeout=1))
            except queue.Empty:
                pass
            now = time.monotonic()
            if now - last_heartbeat >= 30:
                tail = b''.join(chunks)[-2048:].decode('utf-8', 'replace').replace('\r', '\n').strip().splitlines()
                latest = next((line.strip() for line in reversed(tail) if 'receiving objects' in line.lower()), '')
                latest = re.sub(r'(https?://)[^/@\s]+@', r'\1[redacted]@', latest)
                emit(f'源码下载仍在进行，已用时 {int(now-started)} 秒。' + ((' Git 进度：' + latest) if latest else '等待 Git 返回数据。'))
                last_heartbeat = now
            if now - started >= timeout:
                timed_out = True
                if os.name == 'nt':
                    try:
                        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, timeout=10)
                    except (OSError, subprocess.SubprocessError):
                        pass
                elif process.poll() is None:
                    _stop_fetch_group(process)
                if process.poll() is None:
                    process.kill()
                break
        process.wait()
        thread.join(timeout=5)
        if not thread.is_alive():
            process.stderr.close()
        while not output.empty():
            chunks.append(output.get_nowait())
        last = re.sub(r'(https?://)[^/@\s]+@', r'\1[redacted]@', b''.join(chunks).decode('utf-8', 'replace'))[-6000:]
        elapsed = int(time.monotonic() - started)
        if process.returncode == 0 and not timed_out:
            emit(f'源码获取完成，用时 {elapsed} 秒。')
            return
        reason = f'Git 退出码 {process.returncode}，用时 {elapsed} 秒。' + ('达到等待上限。' if timed_out else '')
        if attempt == attempts or not (timed_out or transient.search(last)):
            raise CheckoutError('Git 获取失败：' + reason + '\n命令：' +
                                re.sub(r'(https?://)[^/@\s]+@', r'\1[redacted]@', subprocess.list2cmdline(attempt_command)) +
                                '\n错误输出：' + (last or '（无）'))
        emit(reason + '将重试；已完成的 Git 对象可复用，未完成的下载可能需要重新传输。')
        time.sleep(min(2 ** attempt, 8))


def _prepare(versions, root, current, expected, *, official=OFFICIAL, executable=None,
             channel='stable', independent=False, cache_override=None, progress=None):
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
    cache = cache_override or versions / 'source-cache.git'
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
    progress_path = os.environ.get('STELLA_SOURCE_PROGRESS_FILE') if independent else None
    def report(message):
        if progress_path:
            with open(progress_path, 'a', encoding='utf-8', buffering=1) as stream:
                stream.write(message + '\n')
        if progress:
            progress(message)
    managed = channel == 'stable' and official == source_routes.GITHUB
    try:
        urls, manifest = (source_routes.transports(root, executable or shutil.which('git'), expected)
                          if managed else ((official,), None))
    except source_routes.Unavailable as exc:
        raise CheckoutError(str(exc)) from exc

    def fetch_from(url, options):
        if progress_path or progress or managed:
            try:
                timeout = int(os.environ.get('STELLA_SOURCE_FETCH_TIMEOUT', '3600'))
            except ValueError as exc:
                raise CheckoutError('下载等待时间必须是秒数。') from exc
            if not 60 <= timeout <= 14400:
                raise CheckoutError('下载等待时间必须在 60 到 14400 秒之间。')
            proxy = None
            if managed:
                local = run('-C', str(root), 'config', '--local', '--get-urlmatch', 'http.proxy', url, allow_failure=True)
                if local.returncode == 0:
                    proxy = local.stdout.rstrip('\r\n')
            network_fetch('-c', 'fetch.fsckObjects=true', '-c', 'credential.helper=',
                          '--git-dir', str(cache), 'fetch', '--progress', '--no-tags', *options,
                          url, refspec, executable=executable, timeout=timeout, progress=report, proxy=proxy,
                          attempts=1 if url == source_routes.GITEE else 3, http1_fallback=os.name != 'nt')
        else:
            run('--git-dir', str(cache), 'fetch', '--no-tags', *options, url, refspec, timeout=1200)

    def fetch(*options):
        nonlocal urls
        for url in urls:
            try:
                fetch_from(url, options)
                urls = urls[urls.index(url):]
                return
            except CheckoutError:
                if url == urls[-1]:
                    raise
                report('当前线路未能取回源码，正在切换可信线路，目标版本不变。')
    fetch('--depth=1')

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
        fetch('--deepen=' + str(amount))
        check_remote()
        verified = is_ancestor()
    if not verified:
        raise CheckoutError(f'无法确认 {channel} 通道目标位于当前源码之后，已停止以避免降级。'
                            '如果当前安装来自较新的 main，请继续使用 main 通道或等待稳定通道追上。')
    if manifest:
        try:
            source_routes.verify_tree(executable or shutil.which('git'), cache, expected, manifest)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise CheckoutError('发布清单与安装依赖不一致，已停止更新。') from exc
        if time.time() >= manifest['expires']:
            raise CheckoutError('签名清单已过期，请重新检查更新。')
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
            run('-C', str(candidate), 'remote', 'add', 'origin', urls[0])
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
            channel='stable', independent=False, progress=None):
    cache = versions / 'source-cache.git'
    alternate = None
    if (independent and not is_link(cache) and (cache / 'shallow.lock').exists()
            and not is_link(cache / '.stella-managed') and (cache / '.stella-managed').is_file()):
        # Never delete a lock that might belong to a surviving Git process.
        # Use a private cache for this invocation and leave the old one for
        # the post-verification cleanup once no Git process is active.
        alternate = versions / ('source-cache-recovery-' + uuid.uuid4().hex + '.git')
        progress_path = os.environ.get('STELLA_SOURCE_PROGRESS_FILE')
        if progress_path:
            with open(progress_path, 'a', encoding='utf-8') as stream:
                stream.write('发现源码缓存锁，已保留原缓存并使用本次独立缓存继续。\n')
        cache = alternate
    cache_existed = cache.exists() or is_link(cache)
    try:
        result = _prepare(versions, root, current, expected, official=official, executable=executable,
                          channel=channel, independent=independent, cache_override=alternate, progress=progress)
        if alternate and cache.exists():
            try:
                remove_tree(cache)
            except OSError as exc:
                print('独立源码缓存未能清理：' + str(cache) + '；' + str(exc), file=sys.stderr)
        return result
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

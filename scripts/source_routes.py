"""Stable source discovery for both clients. No user Git remotes are changed.

The pinned public key is part of the independently verified bootstrap or
installed client. Never trust a key from a candidate to authorize itself.
"""
import argparse
import base64
import hashlib
import json
import shutil
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

# A GUI parent does not supply a console for Git or OpenSSL to inherit.
NO_CONSOLE = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

GITEE = 'https://gitee.com/liuzongjin/apex-legal-os.git'
GITHUB = 'https://github.com/liu-zongjin/apex-legal-os.git'
# A distribution account with write access here must have no source repository rights.
METADATA = 'https://gitee.com/liuzongjin/stella-releases.git'
STABLE = 'refs/heads/stella-stable'
MAIN = 'refs/heads/main'
RELEASES = 'refs/heads/stella-releases'
DOCUMENT = 'stella-stable.json'
KEY = Path(__file__).resolve().with_name('source-release.pub')
REVISION = re.compile(r'[0-9a-f]{40}')
INPUTS = ('requirements/locks/macos-arm64.txt', 'requirements/locks/macos-x64.txt',
          'requirements/locks/windows-x64.txt', 'scripts/source-pip-bootstrap.txt',
          'scripts/source-browser-files.json', 'scripts/source-python-files.json', 'scripts/windows/requirements-ocr.txt',
          'scripts/windows/source-tools.ps1', 'scripts/source-release.pub')


def locked_inputs(root):
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in INPUTS}


class Unavailable(Exception):
    pass


def read_git(executable, *args, timeout):
    result = subprocess.run([executable, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            creationflags=NO_CONSOLE,
                            stderr=subprocess.DEVNULL, text=True, errors='replace', timeout=timeout,
                            env=dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0'))
    return result.stdout if result.returncode == 0 else ''


def install_transfer(action, progress=None, *, budget=100):
    """Only retry the remote Git read. Never replay checkout, verification or installation."""
    deadline = time.monotonic() + budget
    for delay in (2, 5, 10, 0):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise Unavailable('网络等待超时，请检查连接后重试。')
        try:
            return action(remaining)
        except subprocess.CalledProcessError as exc:
            error = (exc.stderr or b'').lower()
            # A bad ref, certificate, access denial, object or local disk error is final.
            if (any(word in error for word in (b'certificate', b'authentication', b'permission denied',
                    b'no space left', b'corrupt', b'fsck', b'not found', b'error: 401', b'error: 403'))
                    or not any(word in error for word in (b'timed out', b'timeout', b'could not resolve',
                    b'failed to connect', b'could not connect', b'connection reset', b'connection refused',
                    b'network is unreachable', b'early eof', b'unexpected disconnect', b'empty reply',
                    b'connection was aborted', b'http/2 stream', b'framing layer', b'curl 18 ',
                    b'curl 56 ', b'error: 408', b'error: 429', b'error: 500', b'error: 502', b'error: 503', b'error: 504'))):
                raise
        except subprocess.TimeoutExpired:
            pass
        if not delay or deadline - time.monotonic() <= delay:
            raise Unavailable('多次连接仍未完成，请检查网络后重试。')
        if progress:
            progress(f'连接中断，{delay} 秒后自动重试，请保留安装窗口。')
        time.sleep(delay)


def install_git(executable, root, *args, progress=None, transfer=False, env=None):
    env = dict(os.environ if env is None else env, LC_ALL='C')
    return install_transfer(lambda remaining: git_bytes(
        executable, root, '-c', 'http.lowSpeedLimit=' + ('16384' if transfer else '64'), '-c', 'http.lowSpeedTime=18',
        *args, env=env, timeout=remaining if transfer else min(20, remaining)),
        progress, budget=600 if transfer else 100)


def probe(root, executable, url, run=read_git):
    try:
        raw = run(executable, '-C', str(root), '-c', 'credential.helper=', '-c', 'http.lowSpeedLimit=64',
                  '-c', 'http.lowSpeedTime=5', 'ls-remote', '--refs', url, STABLE, MAIN, timeout=7)
    except (OSError, subprocess.SubprocessError):
        return {}
    refs = {}
    for line in (raw or '').splitlines():
        sha, sep, ref = line.partition('\t')
        if sep and ref in (STABLE, MAIN) and REVISION.fullmatch(sha):
            if ref in refs:
                return {}
            refs[ref] = sha
    return refs if STABLE in refs else {}


DAY = 86400


def verified_payload(envelope, key, openssl):
    if not isinstance(envelope, dict) or set(envelope) != {'payload', 'signature'}:
        raise ValueError('发布清单格式无效')
    payload = base64.b64decode(envelope['payload'], validate=True)
    signature = base64.b64decode(envelope['signature'], validate=True)
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / 'signature'
        path.write_bytes(signature)
        subprocess.run([str(openssl), 'dgst', '-sha256', '-verify', str(key), '-signature', str(path)],
                       creationflags=NO_CONSOLE,
                       input=payload, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=5)
    return payload


def valid_period(item, max_days):
    return (type(item['issued']) is int and type(item['expires']) is int
            and item['issued'] < item['expires'] <= item['issued'] + max_days * DAY
            and type(item['sequence']) is int and item['sequence'] >= 1)


def authenticated_record(data, key, openssl):
    """Only the release authority selects code. A delegated key can sign timestamps only."""
    if len(data) > 16384 or key.is_symlink() or not key.is_file():
        raise ValueError('发布清单或公钥无效')
    envelope = json.loads(data)
    delegated = isinstance(envelope, dict) and set(envelope) == {'approval', 'timestamp'}
    payload = verified_payload(envelope['approval'] if delegated else envelope, key, openssl)
    release = json.loads(payload)
    if (not isinstance(release, dict) or not isinstance(release.get('inputs'), dict)
            or type(release.get('schema')) is not int or release['schema'] != (2 if delegated else 1)
            or set(release['inputs']) != set(INPUTS)
            or not all(re.fullmatch('[0-9a-f]{64}', value) for value in release['inputs'].values())
            or release['repository'] != GITHUB or release['ref'] != STABLE
            or not REVISION.fullmatch(release['revision'])
            or not valid_period(release, 365 if delegated else 31)):
        raise ValueError('发布清单或通道不符')
    if delegated:
        if release['role'] != 'stella-stable-approval' or not isinstance(release['renewal_key'], str):
            raise ValueError('此授权不能用于稳定版')
        with tempfile.TemporaryDirectory() as work:
            public = Path(work) / 'renewal.pub'
            public.write_bytes(release['renewal_key'].encode('ascii'))
            stamp = json.loads(verified_payload(envelope['timestamp'], public, openssl))
        if (not isinstance(stamp, dict) or set(stamp) != {'approval_sha256', 'issued', 'expires', 'sequence'}
                or stamp['approval_sha256'] != hashlib.sha256(payload).hexdigest()
                or not valid_period(stamp, 30) or stamp['sequence'] < release['sequence']
                or stamp['issued'] < release['issued'] or stamp['expires'] > release['expires']):
            raise ValueError('续签与授权版本不符或超出授权范围')
        for name in ('issued', 'expires', 'sequence'):
            release[name] = stamp[name]
    return release


def signed_target(data, key, openssl):
    """A valid signature alone does not make an archived record installable."""
    release = authenticated_record(data, key, openssl)
    if not release['issued'] <= time.time() < release['expires']:
        raise ValueError('发布清单尚未生效或已过期')
    return release


def verifier(executable):
    if os.name != 'nt':
        return '/usr/bin/openssl'
    # Git for Windows exposes git.exe under cmd, bin or mingw64/bin.
    location = Path(shutil.which(executable) or executable).resolve()
    for folder in (location.parent.parent, location.parent):
        for name in ('mingw64/bin', 'usr/bin', 'bin'):
            tool = folder/name/'openssl.exe'
            if tool.is_file():
                return tool
    raise FileNotFoundError('找不到 Git for Windows 的 OpenSSL。')


def git_bytes(executable, root, *args, timeout=8, env=None):
    return subprocess.run([str(executable), '-C', str(root), '-c', 'credential.helper=',
                           '-c', 'core.hooksPath=' + ('NUL' if os.name == 'nt' else '/dev/null'),
                           '-c', 'fetch.fsckObjects=true', '-c', 'transfer.fsckObjects=true', *args],
                          creationflags=NO_CONSOLE,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=dict(env if env is not None else os.environ, GIT_TERMINAL_PROMPT='0',
                                   GIT_NO_REPLACE_OBJECTS='1', GIT_OPTIONAL_LOCKS='0'),
                          timeout=timeout, check=True).stdout


def read_document(executable, root, *, installing=False, progress=None):
    """Read only a small Git blob, without checking out or executing release-branch files."""
    env = dict(os.environ)
    try:
        proxy = git_bytes(executable, root, 'config', '--local', '--get-urlmatch', 'http.proxy', METADATA)
    except subprocess.CalledProcessError:
        pass
    else:
        value = ('http.proxy=' + proxy.decode().rstrip('\r\n')).replace("'", "'\\''")
        env['GIT_CONFIG_PARAMETERS'] = (env.get('GIT_CONFIG_PARAMETERS', '') + " '" + value + "'").strip()
    with tempfile.TemporaryDirectory(prefix='stella-release-') as directory:
        def run(*args):
            return git_bytes(executable, directory, *args, env=env)
        run('init', '--bare', '-q')
        args = ('fetch', '--no-tags', '--depth=1', METADATA, RELEASES)
        if installing:
            install_git(executable, directory, *args, env=env, progress=progress)
        else:
            run(*args)
        tip = run('rev-parse', '--verify', 'FETCH_HEAD^{commit}').decode().strip()
        if not REVISION.fullmatch(tip):
            raise ValueError('清单提交无效')
        blob = tip + ':' + DOCUMENT
        if int(run('cat-file', '-s', blob)) > 16384:
            raise ValueError('发布清单过大')
        return run('cat-file', 'blob', blob)


def mirror_authority(executable, root):
    if not KEY.is_file() or KEY.is_symlink():
        return None
    try:
        return signed_target(read_document(executable, root), KEY, verifier(executable))
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, RecursionError):
        return None


def approve(root, executable, run=read_git, *, domestic_only=False, progress=None):
    if domestic_only:
        output = install_git(executable, root, 'ls-remote', '--refs', GITEE, STABLE, progress=progress)
        revision, sep, ref = output.decode('ascii').rstrip('\r\n').partition('\t')
        if not sep or ref != STABLE or not REVISION.fullmatch(revision):
            raise Unavailable('没有可核实的稳定版本。')
        mirror = {STABLE: revision}
        document = read_document(executable, root, installing=True, progress=progress)
        signed = signed_target(document, KEY, verifier(executable))
    else:
        mirror = probe(root, executable, GITEE, run)
        signed = mirror_authority(executable, root) if mirror else None
    if signed and signed['revision'] == mirror[STABLE]:
        return {STABLE: mirror[STABLE]}, ((GITEE,) if domestic_only else (GITEE, GITHUB)), signed
    if not domestic_only:
        official = probe(root, executable, GITHUB, run)
        if official:
            routes = (GITEE, GITHUB) if mirror.get(STABLE) == official[STABLE] else (GITHUB,)
            return official, routes, None
    raise Unavailable('暂时无法确认最新稳定版本。请检查网络、系统时间或稍后重试。当前版本和资料已保留。')


def discover(root, executable, run=read_git):
    return approve(root, executable, run)[0]


def transports(root, executable, expected):
    refs, urls, signed = approve(root, executable)
    if refs[STABLE] != expected:
        raise Unavailable('稳定版本已变化，请重新检查更新。')
    return urls, signed


def verify_tree(executable, repository, revision, signed):
    """Hash raw Git blobs, independent of autocrlf, language and the working directory."""
    if signed['revision'] != revision:
        raise ValueError('签名与目标提交不一致。')
    for name, expected in signed['inputs'].items():
        raw = git_bytes(executable, repository, 'cat-file', 'blob', revision + ':' + name)
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError('发布清单与安装依赖不一致。')
        if name == 'scripts/source-release.pub' and raw.splitlines() != KEY.read_bytes().splitlines():
            raise ValueError('候选公钥与受信公钥不一致。')


def bootstrap(destination, executable, *, resume_revision=None, progress=None):
    """Acquire a new tree or recheck a failed first install without overwriting it."""
    destination = Path(destination)
    if resume_revision is not None:
        if (not REVISION.fullmatch(resume_revision) or
                any(not item.is_dir() or item.is_symlink() or getattr(item,'is_junction',lambda:False)()
                    for item in (destination, destination/'.git'))):
            raise Unavailable('原下载目录无法核实，已保留现场。')
    elif os.path.lexists(destination) or not destination.parent.is_dir():
        raise Unavailable('请选择已有父目录下的全新源码目录，不覆盖现有安装。')
    if any(os.environ.get(item) for item in ('GIT_DIR', 'GIT_INDEX_FILE', 'GIT_WORK_TREE',
                                              'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY',
                                              'GIT_ALTERNATE_OBJECT_DIRECTORIES')):
        raise Unavailable('当前终端指定了其他 Git 目录，请改用普通终端。')
    refs, _, signed = approve(destination.parent, executable, domestic_only=True, progress=progress)
    expected = refs[STABLE]
    def run(*args, timeout=30):
        return git_bytes(executable, destination, *args, timeout=timeout)
    if resume_revision is None:
        destination.mkdir(mode=0o700)
        run('init', '-q')
        run('remote', 'add', 'origin', GITEE)
        install_git(executable, destination, 'fetch', '--no-tags', '--depth=1', GITEE, STABLE,
                    progress=progress, transfer=True)
        if run('rev-parse', 'FETCH_HEAD').decode().strip() != expected:
            raise Unavailable('下载期间目标版本发生变化。请重新核验，未检出代码。')
    elif (resume_revision != expected or
          not destination.samefile(run('rev-parse', '--show-toplevel').decode().strip()) or
          run('config', '--local', '--get', 'remote.origin.url').decode().strip() != GITEE):
        raise Unavailable('版本或来源发生变化，未使用上一次下载。')
    verify_tree(executable, destination, expected, signed)
    if time.time() >= signed['expires']:
        raise Unavailable('签名已过期，请重新核验。')
    if resume_revision is None:
        run('checkout', '--detach', expected, timeout=180)
    if (run('rev-parse', 'HEAD').decode().strip() != expected
            or run('status', '--porcelain', '--untracked-files=normal')):
        raise Unavailable('源码目录不完整或已有改动，请保留现场并停止安装。')
    return expected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--bootstrap', type=Path, help='国内首次安装或一次过渡使用的全新源码目录')
    parser.add_argument('--resume-revision', help='本次首装已验证过的提交，只读复核后重试')
    parser.add_argument('root', nargs='?')
    parser.add_argument('git', nargs='?')
    args = parser.parse_args()
    try:
        if args.bootstrap is not None:
            executable = shutil.which('git')
            if not executable or args.root or args.git:
                raise Unavailable('请检查 Git 和目标目录。')
            print(bootstrap(args.bootstrap, executable, resume_revision=args.resume_revision,
                            progress=lambda text: print(text, file=sys.stderr, flush=True)))
        elif args.resume_revision is not None:
            parser.error('续传需要指定启动目录。')
        elif args.root and args.git:
            print(discover(Path(args.root), args.git)[STABLE])
        else:
            parser.error('需要提供源码目录及本机 Git 路径。')
    except Unavailable as exc:
        raise SystemExit(str(exc)) from exc
    except (ValueError, subprocess.SubprocessError, OSError) as exc:
        raise SystemExit('未完成源码下载和版本核验，请保留原安装并检查网络或签名。') from exc


if __name__ == '__main__':
    main()

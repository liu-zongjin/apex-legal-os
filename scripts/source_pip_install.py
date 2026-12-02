"""Install source dependencies using pip's cache and bounded network retries."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time


BOOTSTRAP = Path(__file__).with_name('source-pip-bootstrap.txt')
NETWORK_ERROR = re.compile(
    r'ReadTimeoutError|Read timed out|ConnectTimeout|ConnectionError|'
    r'connection (?:reset|aborted|refused)|IncompleteRead|RemoteDisconnected|'
    r'ChunkedEncodingError|Temporary failure|SSLEOFError|incomplete-download',
    re.IGNORECASE,
)
PERMANENT_ERROR = re.compile(
    r'ResolutionImpossible|conflicting dependencies|No matching distribution found|'
    r'DO NOT MATCH THE HASHES|HashMismatch|CERTIFICATE_VERIFY_FAILED|'
    r'\b(?:401|403) Client Error',
    re.IGNORECASE,
)


def environment():
    env = dict(os.environ)
    if cache := env.get('STELLA_SOURCE_PIP_CACHE'):
        env['PIP_CACHE_DIR'] = cache
    if 'PIP_TIMEOUT' not in env:
        env.setdefault('PIP_DEFAULT_TIMEOUT', '120')
    env.setdefault('PIP_RESUME_RETRIES', '5')
    env['PYTHONIOENCODING'] = 'utf-8'
    return env


def run_attempt(command, env):
    network_failure = permanent_failure = False
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding='utf-8', errors='replace', env=env) as process:
        for line in process.stdout:
            print(line, end='', flush=True)
            network_failure |= bool(NETWORK_ERROR.search(line))
            permanent_failure |= bool(PERMANENT_ERROR.search(line))
        return process.wait(), network_failure and not permanent_failure


def run_with_retries(command, env):
    for attempt in range(1, 4):
        status, retryable = run_attempt(command, env)
        if status == 0 or not retryable or attempt == 3:
            return status
        print(f'依赖下载中断，正在重试（{attempt + 1}/3）。', flush=True)
        time.sleep(2)


def prepare_resumable_pip(python, env):
    help_result = subprocess.run([python, '-m', 'pip', 'install', '--help'],
                                 capture_output=True, encoding='utf-8', errors='replace', env=env)
    if '--resume-retries' in help_result.stdout:
        return
    print('正在为新环境准备支持断点续传的 pip。', flush=True)
    status, _ = run_attempt(
        [python, '-m', 'pip', 'install', '--only-binary=:all:', '--require-hashes', '-r', str(BOOTSTRAP)],
        env,
    )
    if status:
        print('未能准备支持断点续传的 pip，继续使用现有 pip 安装。', file=sys.stderr, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--prepare-resume', action='store_true')
    parser.add_argument('pip_args', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    pip_args = args.pip_args
    if pip_args[:1] == ['--']:
        pip_args = pip_args[1:]
    if not pip_args:
        parser.error('expected pip install arguments after --')
    env = environment()
    if args.prepare_resume:
        prepare_resumable_pip(args.python, env)
    return run_with_retries([args.python, '-m', 'pip', 'install', *pip_args], env)


if __name__ == '__main__':
    raise SystemExit(main())

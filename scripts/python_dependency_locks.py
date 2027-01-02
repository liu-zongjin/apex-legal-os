"""Maintain and select the hash-checked locks for new Python 3.12 environments."""

import argparse
import hashlib
import os
import platform
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LOCKS = ROOT / 'requirements' / 'locks'
BASE = 'requirements-private.txt'
CONSTRAINTS = 'scripts/windows/constraints.txt'
MACOS = 'scripts/macos/requirements-source.txt'
WINDOWS = 'scripts/windows/requirements-runtime.txt'
TARGETS = {
    'linux-x64': ('x86_64-manylinux_2_28', BASE),
    'macos-arm64': ('aarch64-apple-darwin', MACOS),
    'macos-x64': ('x86_64-apple-darwin', MACOS),
    'windows-x64': ('x86_64-pc-windows-msvc', WINDOWS),
}
HEADER = '# Stella Python 3.12 dependency input SHA-256: '
MACOS_DEPLOYMENT_TARGET = '12.0'
PYTHON_VERSION = (3, 12)


def lock_header(name):
    target, manifest = TARGETS[name]
    digest = hashlib.sha256(f'{target}\0{MACOS_DEPLOYMENT_TARGET}\0'.encode('utf-8'))
    for path in dict.fromkeys((BASE, CONSTRAINTS, manifest)):
        digest.update(path.encode('utf-8') + b'\0')
        digest.update((ROOT / path).read_bytes().replace(b'\r\n', b'\n') + b'\0')
    return HEADER + digest.hexdigest()


def verify_lock(name):
    path = LOCKS / f'{name}.txt'
    with path.open(encoding='utf-8') as lock:
        if lock.readline().rstrip() != lock_header(name):
            raise ValueError(f'{path.name} 与 Python 依赖清单不一致，请重新生成依赖锁。')
        if not any('--hash=sha256:' in line for line in lock):
            raise ValueError(f'{path.name} 没有可验证的 Python 依赖。')
    return path


def check_python(*, venv=False, root=ROOT):
    """Check the interpreter actually executing the install or running the service."""
    if (sys.version_info[:2] != PYTHON_VERSION or sys.implementation.name != 'cpython'
            or sys.maxsize <= 2**32):
        raise ValueError(f'Stella 需要 64 位 CPython 3.12，当前为 {platform.python_implementation()} '
                         f'{sys.version_info[0]}.{sys.version_info[1]}（{64 if sys.maxsize > 2**32 else 32} 位）。')
    if venv:
        # The executable itself can be a symlink to the base Python on macOS.
        prefix = Path(sys.prefix).resolve()
        expected = root / '.venv'
        if prefix == Path(sys.base_prefix).resolve() or prefix != expected or not (expected / 'pyvenv.cfg').is_file():
            raise ValueError('Stella 未使用本次安装的 Python 虚拟环境，已停止启动。')


def current_target():
    check_python()
    if sys.platform == 'win32':
        # Windows on Arm can report ARM64 to an emulated AMD64 interpreter.
        # The wheel ABI follows the running Python, not the host processor.
        if sysconfig.get_platform().lower() == 'win-amd64':
            return 'windows-x64'
        raise ValueError('当前运行工具无法使用 Windows x64 组件。请使用 64 位 x64 版 Python 3.12。')
    operating_system = {'darwin': 'macos', 'linux': 'linux'}.get(sys.platform)
    machine = {'arm64': 'arm64', 'aarch64': 'arm64', 'x86_64': 'x64', 'amd64': 'x64'}.get(
        platform.machine().lower()
    )
    name = f'{operating_system}-{machine}'
    if name not in TARGETS:
        raise ValueError(f'暂无 {sys.platform} {platform.machine()} 对应的 Python 依赖锁。')
    return name


def compile_locks(upgrade):
    environment = dict(os.environ, MACOSX_DEPLOYMENT_TARGET=MACOS_DEPLOYMENT_TARGET)
    LOCKS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=LOCKS, prefix='.compile-') as directory:
        staged = Path(directory)
        for name, (target, manifest) in TARGETS.items():
            path = staged / f'{name}.txt'
            existing = LOCKS / path.name
            if existing.is_file():
                path.write_bytes(existing.read_bytes())
            command = [
                'uv', '--no-config', 'pip', 'compile', '--default-index', 'https://pypi.org/simple',
                '--python-version', '3.12', '--python-platform', target,
                '--only-binary', ':all:', '--no-binary', 'jieba',
                '--generate-hashes', '--no-annotate', '--no-header', '-c', CONSTRAINTS,
                '-o', str(path), manifest,
            ]
            if upgrade:
                command.append('--upgrade')
            subprocess.run(command, cwd=ROOT, env=environment, check=True, stdout=subprocess.DEVNULL)
            contents = lock_header(name) + '\n' + path.read_text(encoding='utf-8')
            if name in ('windows-x64', 'macos-arm64', 'macos-x64'):
                if __package__:
                    from . import source_captcha, source_jieba
                else:
                    import source_captcha, source_jieba
                for package in (source_captcha, source_jieba):
                    original = '    --hash=sha256:' + package.UPSTREAM
                    if package.COMPACT not in contents:
                        contents = contents.replace(original, '    --hash=sha256:' +
                                                    package.COMPACT + ' \\\n' + original)
            path.write_text(contents, encoding='utf-8', newline='\n')

        for path in staged.glob('*.txt'):
            path.replace(LOCKS / path.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--check', action='store_true', help='check all lock input fingerprints')
    actions.add_argument('--check-python', action='store_true', help='validate a base interpreter')
    actions.add_argument('--check-venv', action='store_true', help='validate this checkout’s runtime')
    actions.add_argument('--compile', action='store_true', help='regenerate all locks with uv')
    parser.add_argument('--upgrade', action='store_true', help='reevaluate versions when compiling locks')
    args = parser.parse_args()
    if args.upgrade and not args.compile:
        parser.error('--upgrade requires --compile')
    try:
        if args.check_python or args.check_venv:
            check_python(venv=args.check_venv)
            print(sys.executable)
        elif args.compile:
            compile_locks(args.upgrade)
        elif args.check:
            check_python()
            if (ROOT / '.python-version').read_text(encoding='utf-8').strip() != '.'.join(map(str, PYTHON_VERSION)):
                raise ValueError('.python-version 与 Stella 的运行环境要求不一致。')
            for name in TARGETS:
                verify_lock(name)
            print(f'Python 3.12 依赖锁：{len(TARGETS)} 个目标与输入清单一致。')
        else:
            print(verify_lock(current_target()))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()

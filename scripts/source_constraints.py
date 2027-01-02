"""Preserve a managed environment's exact packages during source updates."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

DESCRIPTORS = {
    'macos': ('requirements-private.txt', 'scripts/macos/requirements-source.txt'),
    'windows': ('requirements-private.txt', 'scripts/windows/requirements-runtime.txt',
                'scripts/windows/constraints.txt'),
}
PIN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*==[A-Za-z0-9][A-Za-z0-9_.+!\-]*$')


class ConstraintError(Exception):
    pass


def create(current, candidate, python, platform, output):
    try:
        descriptors = DESCRIPTORS[platform]
        if any(not (current / name).is_file() for name in descriptors):
            return False
        if any(not (candidate / name).is_file() for name in descriptors):
            raise ConstraintError('新版依赖清单不完整，已暂停更新。')
        marker = current / '.venv/.stella-source-managed'
        if marker.is_symlink() or not marker.is_file():
            # A pre-updater Windows checkout cannot have this marker. Its
            # AI-assisted transition creates a fresh, managed environment.
            if platform == 'windows' and not (current / 'scripts/source_constraints.py').is_file():
                return False
            raise ConstraintError('当前依赖环境来源不明，请先让 AI 检查。')
        environment = dict(os.environ)
        for key in ('PYTHONHOME', 'PYTHONPATH', '__PYVENV_LAUNCHER__', 'VIRTUAL_ENV'):
            environment.pop(key, None)
        result = subprocess.run([str(python), '-m', 'pip', 'freeze', '--all'],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding='utf-8',
                                errors='strict', timeout=120, check=True, env=environment)
        packages = result.stdout.splitlines()
        if not packages or any(not PIN.fullmatch(line) for line in packages):
            raise ConstraintError('当前环境包含非常规依赖，已暂停更新，请让 AI 协助检查。')
        # A managed fresh environment can use the new hash-locked path if
        # doing so preserves every installed runtime version.
        if marker.read_text(encoding='utf-8').strip() == 'fresh-lock-v1' and (candidate/'scripts/source-python-files.json').is_file():
            import platform as host
            target = 'windows-x64' if platform=='windows' else ('macos-arm64' if host.machine()=='arm64' else 'macos-x64')
            source_lock = candidate / 'requirements/locks' / (target+'.txt')
            if source_lock.is_file():
                def normalized(row):
                    return re.sub('[-_.]+', '-', row.split('==')[0].lower()) + '==' + row.split('==')[1]
                pins={normalized(line.split()[0]) for line in source_lock.read_text(encoding='utf-8').splitlines()
                      if '==' in line and not line.startswith('#')}
                runtime={normalized(line) for line in packages if not line.lower().startswith(('pip==','tesserocr=='))}
                if runtime == pins:
                    return False
        descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write('\n'.join(packages) + '\n')
        return True
    except (OSError, UnicodeError, subprocess.SubprocessError, KeyError) as exc:
        raise ConstraintError('无法核对当前依赖版本，已暂停更新。') from exc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--current', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--python', type=Path, required=True)
    parser.add_argument('--platform', choices=tuple(DESCRIPTORS), required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print('locked' if create(args.current, args.candidate, args.python, args.platform, args.output) else 'changed')


if __name__ == '__main__':
    try:
        main()
    except ConstraintError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

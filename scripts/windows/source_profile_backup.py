"""Back up a stopped source profile before switching the Windows shortcut."""
import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.court_browser_profiles import is_court_browser_profile


class BackupError(Exception):
    pass


def browser_is_running(runtime):
    import psutil
    runtime = runtime.resolve()
    for process in psutil.process_iter(['pid', 'name']):
        if (process.info.get('name') or '').lower() not in ('chrome.exe', 'msedge.exe', 'chromium.exe'):
            continue
        try:
            args = process.cmdline()
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied as exc:
            raise BackupError('无法确认浏览器是否仍在使用资料，请关闭浏览器后重试。') from exc
        for index, arg in enumerate(args):
            if arg.lower().startswith('--user-data-dir='):
                path = arg.split('=', 1)[1]
            elif arg.lower() == '--user-data-dir' and index + 1 < len(args):
                path = args[index + 1]
            else:
                continue
            target = Path(path).resolve()
            if target.is_relative_to(runtime) and is_court_browser_profile(target.relative_to(runtime)):
                return True
    return False


def tree_path(path):
    """Allow deep attachments and browser profiles even when the backup prefix grows."""
    if os.name != 'nt':
        return path
    value = str(path)
    if value.startswith('\\\\?\\'):
        return path
    if not path.is_absolute() or '..' in path.parts or value.startswith('\\\\.\\'):
        raise BackupError('资料目录或备份位置无效。')
    if value.startswith('\\\\'):
        return Path('\\\\?\\UNC\\' + value[2:])
    return Path('\\\\?\\' + value)


def walk_error(error):
    # os.walk otherwise silently drops inaccessible folders from both totals.
    raise error


def snapshot(runtime, include_inode=True):
    total, entries = 0, {}
    runtime = tree_path(runtime)
    for parent, dirs, files in os.walk(runtime, followlinks=False, onerror=walk_error):
        for name in dirs + files:
            path = Path(parent) / name
            relative = path.relative_to(runtime)
            # The lock is a transient process coordination file. It is held by
            # the updater and is not part of the recipient's data.
            if relative == Path('source.lock'):
                continue
            entry = path.lstat()
            if (stat.S_ISLNK(entry.st_mode) or getattr(entry, 'st_file_attributes', 0) & 0x400
                    or not (stat.S_ISREG(entry.st_mode) or stat.S_ISDIR(entry.st_mode))):
                raise BackupError('资料目录包含链接或特殊文件，请让 AI 协助检查。')
            if stat.S_ISREG(entry.st_mode):
                total += entry.st_size
                entries[str(relative)] = ('file', entry.st_size, entry.st_mtime_ns,
                                          entry.st_ino if include_inode else None)
            else:
                entries[str(relative)] = ('dir',)
    return total, entries


def backup(runtime, destination):
    if runtime.is_symlink() or not runtime.is_dir() or destination.is_symlink():
        raise BackupError('资料目录或备份位置无效。')
    runtime = runtime.resolve(strict=True)
    destination.mkdir(parents=True, exist_ok=True)
    destination = destination.resolve(strict=True)
    if destination == runtime or runtime in destination.parents or destination in runtime.parents:
        raise BackupError('备份位置与资料目录重叠。')
    if browser_is_running(runtime):
        raise BackupError('法院服务浏览器仍在使用资料，请关闭后重试。')
    size, before = snapshot(runtime)
    if shutil.disk_usage(destination).free < size + 256 * 1024 * 1024:
        raise BackupError('磁盘空间不足，无法完整备份资料。')
    container = destination / (time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex)
    container.mkdir()
    target = container / 'profile'

    source = tree_path(runtime)

    def ignore(directory, names):
        return {'source.lock'} if Path(directory) == source and 'source.lock' in names else set()

    shutil.copytree(source, tree_path(target), symlinks=True, copy_function=shutil.copy2, ignore=ignore)
    if browser_is_running(runtime):
        raise BackupError('备份期间法院服务浏览器开始使用资料，已停止更新。')
    after_size, after = snapshot(runtime)
    copied_size, copied = snapshot(target, include_inode=False)
    comparable = {key: (value[:3] + (None,) if value[0] == 'file' else value)
                  for key, value in before.items()}
    if size != after_size or before != after or size != copied_size or comparable != copied:
        raise BackupError('资料备份期间文件发生变化；未切换应用。')
    (container / 'backup-complete').write_text('complete\n', encoding='ascii')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--json', action='store_true')
    arguments = parser.parse_args()
    try:
        path = backup(arguments.runtime, arguments.destination)
        print(json.dumps({'backup': str(path)}, ensure_ascii=True) if arguments.json else '资料备份：' + str(path))
    except (BackupError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

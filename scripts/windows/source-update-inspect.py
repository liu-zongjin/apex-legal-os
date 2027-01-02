"""Read-only inventory for a Windows browser source installation."""
import ctypes
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.windows.source_storage import CheckoutError, inspect_checkout


def directory_size(path):
    total = 0
    for parent, dirs, files in os.walk(path, followlinks=False):
        dirs[:] = [name for name in dirs if not (Path(parent) / name).is_symlink()
                   and not (getattr((Path(parent) / name).lstat(), 'st_file_attributes', 0) & 0x400)]
        for name in files:
            item = Path(parent) / name
            info = item.lstat()
            if not item.is_symlink() and not (getattr(info, 'st_file_attributes', 0) & 0x400):
                total += info.st_size
    return total


def inventory(path):
    if not path.is_dir() or path.is_symlink():
        return []
    entries = []
    for item in sorted(path.iterdir()):
        try:
            size = directory_size(item) if item.is_dir() and not item.is_symlink() else item.lstat().st_size
            entries.append({'path': str(item), 'bytes': size})
        except OSError as exc:
            entries.append({'path': str(item), 'error': str(exc)})
    return entries


def matching_files(directory, pattern):
    return [{'path': str(path), 'bytes': path.lstat().st_size} for path in directory.glob(pattern)]


def main():
    import psutil
    import pythoncom
    from win32com.shell import shell
    local = Path(os.environ['LOCALAPPDATA'])
    runtime = local / 'StellaSource'
    buffer = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buffer) != 0:
        raise RuntimeError('无法读取桌面目录')
    desktop = Path(buffer.value)
    entries = []
    for name in ('Stella.lnk', 'Stella Source (Browser).lnk', '退出 Stella.lnk'):
        path = desktop / name
        if not path.exists():
            entries.append({'path': str(path), 'missing': True})
            continue
        try:
            link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
            link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
            root = link.GetWorkingDirectory()
            details = {'path': str(path), 'target': link.GetPath(0)[0], 'arguments': link.GetArguments(), 'root': root}
            try:
                if not root or not Path(root).is_absolute():
                    raise CheckoutError('快捷方式缺少有效的源码路径。')
                _, details['revision'], details['changes'] = inspect_checkout(Path(root))
            except CheckoutError as exc:
                details['error'] = str(exc)
            entries.append(details)
        except Exception as exc:
            entries.append({'path': str(path), 'error': str(exc)})
    listeners = []
    for connection in psutil.net_connections(kind='tcp'):
        if connection.status == psutil.CONN_LISTEN and connection.laddr and connection.laddr.port == 18865:
            details = {'pid': connection.pid, 'address': str(connection.laddr)}
            try:
                details['command'] = psutil.Process(connection.pid).cmdline()
            except (psutil.Error, TypeError) as exc:
                details['error'] = str(exc)
            listeners.append(details)
    markers = {}
    for name in ('source-ready-revision', 'source-ready-channel.json'):
        try:
            markers[name] = (runtime / name).read_text(encoding='utf-8-sig').strip()
        except OSError:
            markers[name] = None
    result = {'runtime': str(runtime), 'shortcuts': entries, 'markers': markers, 'listeners': listeners,
              'versions': inventory(local / 'StellaSourceVersions'),
              'profile_backups': inventory(local / 'StellaSourceBackups'),
              'shortcut_backups': inventory(local / 'StellaSourceShortcutBackups'),
              'startup_database_backups': inventory(runtime / 'data/history_backups'),
              'runtime_shortcut_backups': matching_files(runtime, '*shortcut-before-update-*.lnk'),
              'desktop_swap_backups': matching_files(desktop, '.Stella-*swap-*.lnk'),
              'update_logs': str(local / 'StellaSourceUpdateLogs')}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print('以上可能包含私人路径与命令行；分享前请脱敏。')


if __name__ == '__main__':
    main()

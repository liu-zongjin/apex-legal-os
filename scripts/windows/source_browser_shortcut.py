"""Read and write the browser shortcut through the Unicode Windows Shell API."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import uuid

import pythoncom
from win32com.shell import shell


def read_shortcut(shortcut):
    # IShellLink.GetPath also returns a WIN32_FIND_DATA tuple.
    target, _ = shortcut.GetPath(0)
    return {
        'target': target,
        'arguments': shortcut.GetArguments(),
        'root': shortcut.GetWorkingDirectory(),
    }


def matches(existing, root, runtime, stop):
    target = root / '.venv' / 'Scripts' / 'pythonw.exe'
    arguments = subprocess.list2cmdline([
        str(root / 'scripts' / 'windows' / 'source_server.py'),
        '--runtime', str(runtime), '--stop' if stop else '--open-browser',
    ])
    return (Path(existing['target']) in (target, target.with_name('python.exe'))
            and Path(existing['root']) == root and existing['arguments'] == arguments)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('create', 'verify', 'read'))
    parser.add_argument('link', type=Path)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--stop', action='store_true')
    parser.add_argument('--takeover-from', type=Path, help='仅接管已核实属于该旧源码目录的入口')
    args = parser.parse_args()
    root = args.root.resolve()
    runtime = Path(os.environ['LOCALAPPDATA']) / 'StellaSource'
    target = root / '.venv' / 'Scripts' / 'pythonw.exe'
    arguments = subprocess.list2cmdline([
        str(root / 'scripts' / 'windows' / 'source_server.py'),
        '--runtime', str(runtime), '--stop' if args.stop else '--open-browser',
    ])
    shortcut = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink,
    )
    persist = shortcut.QueryInterface(pythoncom.IID_IPersistFile)
    if args.takeover_from and args.action != 'create':
        parser.error('--takeover-from 仅用于 create')
    if not args.link.exists() and args.action != 'create':
        parser.exit(1, '快捷方式不存在：' + str(args.link) + '\n')
    takeover = False
    if args.link.exists():
        persist.Load(str(args.link))
        existing = read_shortcut(shortcut)
        if args.action == 'read':
            print(json.dumps(existing))
        elif not matches(existing, root, runtime, args.stop):
            old_root = args.takeover_from.resolve() if args.takeover_from else None
            if args.action != 'create' or not old_root or not matches(existing, old_root, runtime, args.stop):
                parser.exit(1, '快捷方式与指定安装不匹配；实际源码目录：' + (existing['root'] or '未知')
                            + '。核对旧入口后，可在 create 时使用 --takeover-from "旧源码目录" 备份并接管。\n')
            takeover = True
        if args.action != 'create':
            return
    shortcut.SetPath(str(target))
    shortcut.SetArguments(arguments)
    shortcut.SetWorkingDirectory(str(root))
    shortcut.SetIconLocation(str(root / 'windows-installer' / 'src-tauri' / 'icons' / 'icon.ico'), 0)
    shortcut.SetDescription('退出 Stella 后台服务' if args.stop else 'Stella 源码工作空间（浏览器）')
    if takeover:
        backup_dir = Path(os.environ['LOCALAPPDATA']) / 'StellaSourceShortcutBackups'
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / (uuid.uuid4().hex + '.lnk')
        temporary = args.link.with_name('.Stella-takeover-' + uuid.uuid4().hex + '.lnk')
        try:
            original = args.link.read_bytes()
            shutil.copy2(args.link, backup)
            if backup.read_bytes() != original or args.link.read_bytes() != original:
                raise RuntimeError('快捷方式在备份期间发生变化，未接管')
            persist.Save(str(temporary), True)
            if args.link.read_bytes() != original:
                raise RuntimeError('快捷方式在切换前发生变化，未接管')
            os.replace(temporary, args.link)
            print('旧快捷方式已备份：' + str(backup))
        finally:
            temporary.unlink(missing_ok=True)
    else:
        persist.Save(str(args.link), True)


if __name__ == '__main__':
    main()

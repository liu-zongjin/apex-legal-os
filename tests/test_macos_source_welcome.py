"""Exercise the Finder entry with fake OS dialogs and no user applications."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if sys.platform == 'darwin':
    from scripts.macos import source_welcome as welcome

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'darwin', 'Mac Finder source entry')
class FinderTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name) / '测试 用户'
        self.home.mkdir()
        self.storage = self.home/'Library/Application Support/StellaSourceCode'
        self.storage.mkdir(parents=True)
        self.app = self.home/'Applications/Stella Source.app'
        system = patch.object(welcome,'SYSTEM_APP',self.home/'system.app')
        system.start()
        self.addCleanup(system.stop)
        self.out = io.StringIO()
        capture = redirect_stdout(self.out)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)

    def finder(self, *, complete=True):
        entry = self.home/'安装 Stella.command'
        text = (ROOT/entry.name).read_text().replace('export PATH=', 'export PATH="$HOME/bin":')
        text = text.replace('"/Applications/Stella Source.app"', '"$HOME/system.app"')
        for folder in ('/opt/homebrew/bin', '/usr/local/bin', '/Library/Frameworks/Python.framework/Versions/3.12/bin'):
            text = text.replace(folder+'/python3.12', '"$HOME/missing"')
        entry.write_text(text)
        tools = self.home/'bin'
        tools.mkdir()
        for name, script in {
            'sysctl': 'echo 0',
            'uname': 'echo "$ARCH"',
            'sw_vers': 'cat "$HOME/version"',
            'osascript': '''cat >/dev/null
echo "buttons $3|$4|$5" >> "$HOME/events"
IFS= read -r action < "$HOME/answers" || exit 1
sed '1d' "$HOME/answers" > "$HOME/rest"
mv "$HOME/rest" "$HOME/answers"
[[ "$action" == "$3" || "$action" == "$4" ]] || exit 1
if [[ "$action" == 重新检查 ]]; then
  echo check >> "$HOME/events"
  if [[ -n "$UPGRADED" ]]; then echo "$UPGRADED" > "$HOME/version"; fi
  if [[ -n "$READY_AFTER" && $(grep -c ^check "$HOME/events") == "$READY_AFTER" ]]; then
    touch "$HOME/tools"
  fi
fi
echo "$action"''',
            'open': 'echo "open $1" >> "$HOME/events"; exit "${OPEN_STATUS:-0}"',
            'curl': '''echo "fetch ${!#}" >> "$HOME/events"
if [[ -n "$PUBLISHED" ]]; then
  echo 'version 2' > "${!#}"
else
  printf "001e# service=git-upload-pack\\n0000%040d capabilities^{}" 0 > "${!#}"
fi''',
            'xcode-select': '''echo "tools $1" >> "$HOME/events"
if [[ "$1" == --install ]]; then exit "${INSTALL_STATUS:-0}"; fi
[[ -f "$HOME/tools" ]]''',
            'xcrun': 'echo "check-tool $2" >> "$HOME/events"; [[ -f "$HOME/tools" ]]',
            'shasum': '''if [[ -n "$CHANGED" ]] && grep -q "^open " "$HOME/events"; then exit 1; fi
echo 8373e58da4ea146b3eb1c1f9834f19a319440b6b679b06050b1f9ee3237aa8e4''',
            'pkgutil': 'echo "Developer ID Installer: Python Software Foundation (BMM5U3QVKW)"',
            'spctl': 'echo assess >> "$HOME/events"; exit "${ASSESS_STATUS:-0}"',
        }.items():
            script_path = tools/name
            script_path.write_text('#!/bin/bash\n'+script+'\n')
            script_path.chmod(0o700)
        if complete:
            self.helpers()

    def helpers(self):
        for path in ('scripts/macos/source_welcome.py','scripts/source_routes.py',
                     'scripts/source-release.pub','scripts/python_dependency_locks.py'):
            file = self.home/path
            file.parent.mkdir(parents=True,exist_ok=True)
            file.touch()

    def launch(self, *answers, version='14.1', **env):
        events = self.home/'events'
        events.write_text('')
        (self.home/'answers').write_text(''.join(action+'\n' for action in answers))
        (self.home/'version').write_text(version+'\n')
        cmd = subprocess.run(['/bin/bash', self.home/'安装 Stella.command'], text=True,
                             capture_output=True, timeout=8,
                             env={'HOME':str(self.home),'TMPDIR':str(self.home),'ARCH':'arm64',**env})
        self.assertEqual(cmd.stderr, '')
        return cmd.stdout, events.read_text()

    def test_incomplete_folder_empty_channel_and_existing_install_precede_tool_setup(self):
        self.finder(complete=False)
        self.assertIn('不完整', self.launch()[0])
        self.helpers()
        out, events = self.launch('开始安装')
        self.assertIn('还没有提供', out)
        self.assertNotIn('tools ', events)
        self.app.mkdir(parents=True)
        _, events = self.launch('在访达中显示', version='12.7')
        self.assertIn('open -R', events)
        self.assertNotIn('软件更新', events)
        self.assertNotIn('fetch ', events)

    def test_old_system_updates_or_rechecks_before_any_download(self):
        self.finder()
        for version, pane in [('12.7', 'com.apple.preferences.softwareupdate'),
                              ('13.7.1', 'com.apple.Software-Update-Settings.extension')]:
            out, events = self.launch('打开软件更新', version=version)
            self.assertIn('macOS 14', out)
            self.assertIn('open x-apple.systempreferences:'+pane, events)
            self.assertNotIn('fetch ', events)
            self.assertNotIn('tools ', events)
        out, events = self.launch('打开软件更新', version='13.1', OPEN_STATUS='1')
        self.assertIn('苹果菜单', out)
        self.assertNotIn('fetch ', events)
        _, events = self.launch('重新检查',version='13.7')
        self.assertNotIn('fetch ', events)
        self.assertNotIn('open ', events)
        _, events = self.launch('重新检查','开始安装',version='13.7',UPGRADED='14.1')
        self.assertLess(events.index('check\n'), events.index('fetch '))

    def test_old_system_only_offers_matching_pair_and_never_runs_cache_in_preflight(self):
        self.finder()
        cache = self.home/'浏览器 缓存'
        for cpu, arch in (('arm64','arm64'),('x86_64','x64')):
            options = dict(ARCH=cpu,PLAYWRIGHT_BROWSERS_PATH=str(cache))
            pair = (cache/f'chromium-1248/chrome-mac-{arch}/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing',
                    cache/f'chromium_headless_shell-1248/chrome-headless-shell-mac-{arch}/chrome-headless-shell')
            for binary in pair:
                self.assertNotIn('尝试已有组件', self.launch(version='13.6', **options)[1])
                binary.parent.mkdir(parents=True)
                binary.write_text('#!/bin/bash\ntouch "$HOME/ran-cache"\n')
                binary.chmod(0o700)
            self.assertNotIn('尝试已有组件', self.launch(version='12.7', **options)[1])
            if cpu == 'arm64':
                self.assertNotIn('尝试已有组件', self.launch(version='13.4', **options)[1])
            _, events = self.launch('尝试已有组件','开始安装',version='13.6',**options)
            self.assertIn('尝试已有组件', events)
            self.assertIn('fetch ', events)
            self.assertFalse((self.home/'ran-cache').exists())

    def test_apple_rechecks_do_not_request_install_again(self):
        self.finder()
        out, events = self.launch('开始安装','安装工具','打开软件更新',PUBLISHED='1',INSTALL_STATUS='1')
        self.assertIn('系统没有新开安装窗口', out)
        self.assertIn('open x-apple.systempreferences:', events)
        self.assertEqual(events.count('tools --install'), 1)
        _, events = self.launch('开始安装','安装工具','重新检查','重新检查',PUBLISHED='1',READY_AFTER='2')
        self.assertIn('buttons 重新检查|打开软件更新|waiting', events)
        self.assertEqual(events.count('tools --install'), 1)
        self.assertIn('check-tool swiftc', events)
        self.assertIn('check-tool git', events)
        self.assertIn('下载运行工具', events)

    def test_python_reopen_reuses_verified_pkg_and_rejected_files_stay_closed(self):
        self.finder()
        (self.home/'tools').touch()
        _, events = self.launch('开始安装','下载运行工具','重新检查','打开安装器',PUBLISHED='1')
        self.assertEqual(events.count('fetch '), 2)  # channel and one installer
        self.assertEqual(events.count('open '), 2)
        self.assertIn('buttons 重新检查|打开安装器|waiting', events)
        self.assertLess(events.index('assess'), events.index('open '))
        out, events = self.launch('开始安装','下载运行工具','打开安装器',PUBLISHED='1',CHANGED='1')
        self.assertIn('已被移动或更改', out)
        self.assertEqual(events.count('open '), 1)
        _, events = self.launch('开始安装','下载运行工具',PUBLISHED='1',ASSESS_STATUS='1')
        self.assertNotIn('open ', events)
        self.assertIn('重新下载', events)
        self.assertFalse(list(self.home.glob('stella-entry.*')))

    def test_first_install_revalidates_after_interruption_and_opens_only_after_success(self):
        routes = self.home/'source_routes.py'
        # Only the fake bootstrap can return a revision and create a candidate.
        routes.write_text("""from pathlib import Path
import sys
root = Path(sys.argv[2])
if '--resume-revision' in sys.argv:
    assert sys.argv[-1] == 'a'*40
    (root/'approved').touch()
else:
    (root/'scripts/macos').mkdir(parents=True)
    (root/'scripts/macos/source-install.sh').write_text('''
set -e
cd "$(dirname "$0")/../.."
test "$1" = quick
test "$STELLA_DOWNLOAD_REGION" = cn
test -z "$STELLA_SOURCE_PIP_LOCK"
echo 正在执行 install
echo "private-path-must-not-be-shown"
if ! test -f approved; then
  mkdir .venv
  echo fresh-lock-v1 > .venv/.stella-source-managed
  exit 1
fi
mkdir -p "$HOME/Applications/Stella Source.app"
''')
print('a'*40)
""")
        with patch.object(welcome,'ROUTES', routes), \
                patch.dict(os.environ,HOME=str(self.home),STELLA_SOURCE_PIP_LOCK='unrelated'), \
                patch.object(welcome,'prompt',return_value=True) as dialog, \
                patch.object(welcome.subprocess,'run',return_value=subprocess.CompletedProcess([],0)) as launch:
            self.assertEqual(welcome.install(self.home,self.storage),0)
            self.assertEqual([c.args[1] for c in dialog.call_args_list],['重试','打开 Stella'])
            launch.assert_called_once_with(['/usr/bin/open',str(self.app)])
        self.assertEqual(len(list(self.storage.glob('first-*'))),1)
        self.assertNotIn('private-path', self.out.getvalue())

    def test_no_install_on_invalid_revision_existing_data_or_busy_lock(self):
        with patch.object(welcome, 'run_stage', return_value=(b'not-a-revision','')) as run, \
                patch.object(welcome, 'prompt',return_value=False), patch.dict(os.environ, HOME=str(self.home)):
            self.assertEqual(welcome.main(),1)
            self.assertEqual(run.call_count,1)
            self.assertIn('--bootstrap', run.call_args.args[0])
            with (self.storage/'.install.lock').open('rb') as lock:
                welcome.fcntl.flock(lock,welcome.fcntl.LOCK_EX|welcome.fcntl.LOCK_NB)
                self.assertEqual(welcome.main(),1)
            profile = self.home/'Library/Application Support/StellaSource'
            profile.mkdir()
            (profile/'untouched').write_bytes(b'original')
            self.assertEqual(welcome.main(),1)
            self.assertEqual((profile/'untouched').read_bytes(),b'original')
            self.assertEqual(run.call_count,1)

    def test_timeout_stops_our_own_child_and_shows_a_next_step(self):
        result, text = welcome.run_stage(['/bin/sleep','60'],os.environ,'准备中',0)
        self.assertIsNone(result)
        self.assertIn('超时',text)

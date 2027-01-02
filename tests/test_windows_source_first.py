"""Exercise the Windows wizard state machine with isolated folders and no system installers."""
import io
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import source_routes as routes
from scripts.windows import source_first as wizard, source_first_tools as tools


class WizardTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.desktop = self.base / '用户 桌面'
        self.desktop.mkdir()
        self.enterContext(patch.object(wizard, 'desktop_path', return_value=self.desktop))
        self.enterContext(patch.object(wizard, 'free_port'))
        self.channel = self.enterContext(patch.object(wizard, 'channel_ready', return_value=True))
        self.enterContext(patch.dict(sys.modules, source_first_tools=tools, source_routes=routes))
        self.ensure = self.enterContext(patch.object(tools, 'ensure_git', return_value='git.exe'))
        self.revision = 'a' * 40
        self.checkout = self.enterContext(patch.object(routes, 'bootstrap', return_value=self.revision))
        self.task = wizard.Installation(self.base)
        self.progress = Mock()

    def run_install(self):
        return self.task.run(self.progress)[0]

    def test_existing_files_and_profile_do_not_start_or_run_unknown_links(self):
        self.task.runtime.mkdir()
        db = self.task.runtime / 'legal_kb.db'
        db.write_bytes(b'old case')
        self.assertEqual(self.run_install(), 'stop')
        (self.desktop / wizard.LINK).write_bytes(b'not a link')
        self.assertEqual(self.run_install(), 'stop')
        self.channel.assert_not_called()
        self.ensure.assert_not_called()
        self.assertEqual(db.read_bytes(), b'old case')

    def test_low_space_empty_channel_and_bad_signature(self):
        with patch.object(wizard.shutil, 'disk_usage', return_value=Mock(free=1)):
            self.assertEqual(self.run_install(), 'space')
        self.task.space_confirmed = True
        self.channel.return_value = False
        self.assertEqual(self.run_install(), 'stop')
        self.ensure.assert_not_called()
        self.channel.return_value = True
        self.checkout.side_effect = routes.Unavailable('invalid')
        with patch.object(wizard, 'quick') as worker:
            self.assertEqual(self.run_install(), 'retry')
            worker.assert_not_called()

    def test_existing_profile_prepares_and_switches_without_running_old_shortcut(self):
        self.task.runtime.mkdir()
        db = sqlite3.connect(self.task.runtime/'legal_kb.db')
        db.execute('CREATE TABLE articles(id INTEGER PRIMARY KEY)')
        db.close()
        (self.desktop/'退出 Stella.lnk').write_bytes(b'placeholder')
        with patch.object(wizard, 'quick') as worker, patch.object(wizard, 'open_installed') as fresh:
            self.assertEqual(self.run_install(), 'ready')
            self.assertTrue(self.task.upgrading)
            self.assertEqual([call.args[-1] for call in worker.call_args_list], ['prepare', 'switch'])
            fresh.assert_not_called()

    def test_upgrade_checks_components_and_never_times_out_mid_restore(self):
        p = self.base/'scripts/windows/source_quick.py'
        p.parent.mkdir(parents=True)
        p.touch()
        for mode in ('prepare', 'switch'):
            child = Mock(stdout=io.StringIO('升级进度 正在核对资料。\n'))
            child.wait.return_value = 0
            with patch.object(subprocess, 'Popen', return_value=child) as popen:
                wizard.quick(self.base, self.revision, self.progress, mode)
                self.assertEqual(popen.call_args.args[0][-1], '--'+mode)
                self.assertEqual(popen.call_args.kwargs['env']['STELLA_QUICK_DEFER_COMPONENTS'], '0')
                child.wait.assert_called_once_with(timeout=None if mode == 'switch' else 2700)
        self.progress.assert_called_with('正在核对资料。')

    def test_retry_reauthenticates_same_checkout_before_launch(self):
        def first(root, revision, progress):
            (root / '.venv').mkdir(parents=True)
            (root / '.venv/.stella-source-managed').write_bytes(b'fresh-lock-v1')
            raise RuntimeError('下载未完成')
        self.task.space_confirmed = True
        with patch.object(wizard, 'quick', side_effect=first) as worker, \
                patch.object(wizard, 'open_installed', return_value=True) as launch:
            self.assertEqual(self.run_install(), 'retry')
            launch.assert_not_called()
            worker.side_effect = lambda *_: (self.desktop / wizard.LINK).touch()
            self.assertEqual(self.run_install(), 'ready')
            self.assertEqual(self.checkout.call_count, 2)
            self.assertEqual(worker.call_args_list[0].args[:2], worker.call_args_list[1].args[:2])
            self.assertEqual(self.checkout.call_args.kwargs['resume_revision'], self.revision)
            self.assertEqual([c.args[0] for c in self.progress.call_args_list][-5:], [1,2,3,4,5])
            launch.assert_called_once()

    def test_worker_progress_and_isolation(self):
        p = self.base/'scripts/windows/source_quick.py'
        p.parent.mkdir(parents=True)
        p.touch()
        child = Mock(stdout=io.StringIO('阶段 1/3 准备\nsecret path\n安装未完成。请重试。\n'))
        child.wait.return_value = 1
        with patch.object(subprocess, 'Popen', return_value=child) as popen:
            with self.assertRaisesRegex(RuntimeError, '请重试'):
                wizard.quick(self.base, self.revision, self.progress)
            self.progress.assert_called_once_with('阶段 1/3 准备')
            env = popen.call_args.kwargs['env']
            self.assertEqual(env['STELLA_QUICK_REVISION'], self.revision)
            self.assertEqual(env['STELLA_QUICK_DEFER_COMPONENTS'], '1')
            child.wait.assert_called_once_with(timeout=2700)

    def test_first_launch_uses_utf8_without_leaking_installer_git_settings(self):
        stop = Mock()
        stop.wait.return_value = True
        with patch.dict(os.environ, PYTHONUTF8='0', GIT_ALLOW_PROTOCOL='https'), \
                patch.object(subprocess, 'Popen') as popen:
            self.assertFalse(wizard.open_installed(self.base, self.task.runtime, self.revision, stop))
            env = popen.call_args.kwargs['env']
            self.assertEqual(env['PYTHONUTF8'], '1')
            self.assertEqual(env['STELLA_FIRST_INSTALL_REVISION'], self.revision)
            self.assertNotIn('GIT_ALLOW_PROTOCOL', env)
            self.assertEqual(os.environ['PYTHONUTF8'], '0')

    def test_no_uploaded_powershell_or_execution_policy_override(self):
        cmd = (wizard.SCRIPTS/'windows/click-python.cmd').read_text()
        self.assertEqual(cmd.count("sysconfig.get_platform()=='win-amd64'"), 2)
        self.assertIn('"%PROCESSOR_ARCHITECTURE%"=="ARM64"', cmd)
        for token in ('-ExecutionPolicy', 'Unblock-File', '.ps1', 'Bypass', 'Invoke-Expression'):
            self.assertNotIn(token.lower(), cmd.lower())
        for token in ('Get-AuthenticodeSignature', 'Get-FileHash', 'Python Software Foundation',
                      '26964224', '-I -B -S', 'WaitForExit(600000)', '[void]$p.Handle'):
            self.assertIn(token, cmd)
        pin = cmd.split('set "hash=')[1].split('"')[0]
        self.assertEqual(len(pin), 64)
        self.assertIn(pin, (wizard.SCRIPTS/'windows/source-tools.ps1').read_text())

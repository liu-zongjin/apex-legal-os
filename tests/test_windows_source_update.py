import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import venv

from scripts.windows.source_worker import check_source_update


class WindowsSourceUpdateCheckTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'requires Windows PowerShell')
    def test_install_and_diagnose_reject_missing_or_wrong_venv_before_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / '源码 目录'
            tools = root / 'scripts/windows'
            tools.mkdir(parents=True)
            (root / '.git').mkdir()
            installer = tools / 'source-install.ps1'
            installer.write_bytes((Path(__file__).resolve().parents[1] / 'scripts/windows' / installer.name).read_bytes())
            # Probing a broken installation must never provision software or reach pip.
            (tools / 'source-prerequisites.ps1').write_text("throw 'unexpected-provision'", encoding='ascii')
            (tools.parent / 'python_dependency_locks.py').write_text(
                "import sys\n"
                "if sys.argv[1:] == ['--check-venv'] and sys.flags.isolated and sys.flags.dont_write_bytecode:\n"
                "    sys.exit('wrong-runtime')\n"
                "sys.exit('unexpected-probe')\n", encoding='ascii')
            environment = root / '.venv'
            environment.mkdir()
            for missing in (True, False):
                if not missing:
                    venv.EnvBuilder(with_pip=False).create(environment)
                for action in ('diagnose', 'quick', 'install'):
                    with self.subTest(missing=missing, action=action):
                        result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                                                 '-File', str(installer), '-Action', action, '-NoLaunch'],
                                                env=dict(os.environ, PYTHONOPTIMIZE='1'), capture_output=True, timeout=30)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(b'.venv' if missing else b'wrong-runtime', result.stderr)
                        self.assertNotIn(b'unexpected-provision', result.stderr)
                        self.assertFalse((environment / '.stella-source-managed').exists())

    def test_missing_directory_git_and_checkout_have_distinct_messages(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            self.assertIn('源码目录', check_source_update(root / 'missing')['message'])
            with patch('shutil.which', return_value=None):
                self.assertIn('找不到 Git', check_source_update(root)['message'])
            git_version = subprocess.CompletedProcess([], 0, 'git version 2.50.0', '')
            with patch('shutil.which', return_value='git.exe'), patch('subprocess.run', return_value=git_version):
                self.assertIn('缺少 Git 仓库信息', check_source_update(root)['message'])

    def test_remote_failure_and_success_keep_distinct_results(self):
        current = 'a' * 40
        remote = 'b' * 40
        success = lambda output: subprocess.CompletedProcess([], 0, output, '')
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / '.git').mkdir()
            with patch('shutil.which', return_value='git.exe'), patch('subprocess.run') as run:
                local = [success(f'{root}\n{current}'), success('')]
                run.side_effect = [*local, subprocess.TimeoutExpired('git', 7), subprocess.TimeoutExpired('git', 7)]
                self.assertIn('暂时无法确认最新稳定版本', check_source_update(root)['message'])
                for revision in (current, remote):
                    results = [*local, success(''), success(revision + '\trefs/heads/stella-stable')]
                    if revision != current:
                        results.append(subprocess.CompletedProcess([], 1, '', ''))
                    run.side_effect = results
                    result = check_source_update(root)
                    self.assertEqual(result['available'], revision != current)
                    self.assertEqual(result['build'], revision)

    def test_main_ahead_of_known_stable_is_not_offered_as_update(self):
        success = lambda output: subprocess.CompletedProcess([], 0, output, '')
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / '.git').mkdir()
            with patch('shutil.which', return_value='git.exe'), patch('subprocess.run') as run:
                run.side_effect = [success(f'{root}\n' + 'b' * 40), success(''),
                                   success(''), success('a' * 40 + '\trefs/heads/stella-stable'), success('')]
                self.assertIn('领先于稳定通道', check_source_update(root)['message'])

    def test_shallow_current_main_is_not_misreported_as_a_stable_upgrade(self):
        success = lambda output: subprocess.CompletedProcess([], 0, output, '')
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / '.git').mkdir()
            with patch('shutil.which', return_value='git.exe'), patch('subprocess.run') as run:
                run.side_effect = [success(f'{root}\n' + 'b' * 40), success(''),
                                   success(''), success('a' * 40 + '\trefs/heads/stella-stable\n' + 'b' * 40 + '\trefs/heads/main')]
                self.assertIn('已是 main 的最新提交', check_source_update(root)['message'])

    def test_dirty_or_unreadable_checkout_never_offers_update(self):
        success = lambda output: subprocess.CompletedProcess([], 0, output, '')
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / '.git').mkdir()
            with patch('shutil.which', return_value='git.exe'), patch('subprocess.run') as run:
                run.side_effect = [success(f'{root}\n' + 'a' * 40), success(' M case.py')]
                self.assertIn('本地源码包含修改', check_source_update(root)['message'])
                self.assertEqual(run.call_count, 2)
                for malformed in (str(root), 'a' * 40, f'{root}\ninvalid', f'{root.parent}\n' + 'a' * 40):
                    with self.subTest(identity=malformed):
                        run.side_effect = [success(malformed)]
                        self.assertEqual(check_source_update(root)['event'], 'error')

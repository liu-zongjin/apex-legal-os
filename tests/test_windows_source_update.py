from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.windows.source_worker import check_source_update


class WindowsSourceUpdateCheckTests(unittest.TestCase):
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
                run.side_effect = [success('git version 2.50.0'), success(current), success(''), subprocess.TimeoutExpired('git', 30)]
                self.assertIn('无法从 GitHub', check_source_update(root)['message'])
                for revision in (current, remote):
                    run.side_effect = [success('git version 2.50.0'), success(current), success(''), success(revision + '\trefs/heads/stella-stable')]
                    if revision != current:
                        run.side_effect = [success('git version 2.50.0'), success(current), success(''),
                                           success(revision + '\trefs/heads/stella-stable'),
                                           subprocess.CompletedProcess([], 1, '', '')]
                    result = check_source_update(root)
                    self.assertEqual(result['available'], revision != current)
                    self.assertEqual(result['build'], revision)

    def test_main_ahead_of_known_stable_is_not_offered_as_update(self):
        success = lambda output: subprocess.CompletedProcess([], 0, output, '')
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / '.git').mkdir()
            with patch('shutil.which', return_value='git.exe'), patch('subprocess.run') as run:
                run.side_effect = [success('git version 2.50.0'), success('b' * 40), success(''),
                                   success('a' * 40 + '\trefs/heads/stella-stable'), success('')]
                self.assertIn('领先于稳定通道', check_source_update(root)['message'])

    def test_shallow_current_main_is_not_misreported_as_a_stable_upgrade(self):
        success = lambda output: subprocess.CompletedProcess([], 0, output, '')
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / '.git').mkdir()
            with patch('shutil.which', return_value='git.exe'), patch('subprocess.run') as run:
                run.side_effect = [success('git version 2.50.0'), success('b' * 40), success(''),
                                   success('a' * 40 + '\trefs/heads/stella-stable\n' + 'b' * 40 + '\trefs/heads/main')]
                self.assertIn('已是 main 的最新提交', check_source_update(root)['message'])

    def test_dirty_or_unreadable_checkout_never_offers_update(self):
        success = lambda output: subprocess.CompletedProcess([], 0, output, '')
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / '.git').mkdir()
            with patch('shutil.which', return_value='git.exe'), patch('subprocess.run') as run:
                run.side_effect = [success('git version 2.50.0'), success('a' * 40), success(' M case.py')]
                self.assertIn('本地源码包含修改', check_source_update(root)['message'])
                self.assertEqual(run.call_count, 3)

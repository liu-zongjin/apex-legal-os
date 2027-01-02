import os
import json
import sqlite3
import shutil
import subprocess
import sys
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.windows.source_server import mark_source_ready, prepare_runtime, source_revision
from scripts.windows.source_storage import CheckoutError, checked_revision, clean_source, prune, record
from scripts.windows.source_worker import check_source_update
from scripts.windows.proactor_shutdown import _close_with_reset_recovery


class SourceBackupTests(unittest.TestCase):
    def test_long_browser_cache_path_is_copied_but_root_lock_is_not(self):
        from scripts.windows import source_profile_backup as profile
        base = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, profile.tree_path(base), ignore_errors=True)
        runtime = base / 'StellaSource'
        relative = Path('fada-wang') / ('d' * 64) / ('c' * 64) / ('v' * 64) / 'cache.bin'
        file = profile.tree_path(runtime) / relative
        file.parent.mkdir(parents=True)
        file.write_bytes(b'fixture')
        (runtime / 'source.lock').touch()
        with patch.object(profile, 'browser_is_running', return_value=False):
            backup = profile.backup(runtime, base / 'StellaSourceBackups')
        self.assertGreater(len(str(backup / relative)), 260)
        self.assertEqual((profile.tree_path(backup) / relative).read_bytes(), b'fixture')
        self.assertFalse((backup / 'source.lock').exists())
        self.assertTrue((backup.parent / 'backup-complete').is_file())
        self.assertTrue((runtime / 'source.lock').is_file())

    def test_channel_marker_does_not_describe_a_later_manual_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            channel = runtime / 'source-ready-channel.json'
            channel.write_text(json.dumps({'revision': 'a' * 40, 'channel': 'main'}))
            mark_source_ready(runtime, 'a' * 40)
            self.assertTrue(channel.exists())
            mark_source_ready(runtime, 'b' * 40)
            self.assertFalse(channel.exists())

    def test_ci_and_disposable_profiles_do_not_enable_live_statistics(self):
        for settings, expected in [({}, '1'), ({'GITHUB_ACTIONS': 'true'}, '0'),
                                   ({'STELLA_SOURCE_TEST_AUTO_QUIT': '120'}, '0'),
                                   ({'STELLA_SOURCE_TEST_DISABLE_STATISTICS': '1'}, '0')]:
            with self.subTest(settings=settings), tempfile.TemporaryDirectory() as directory, \
                    patch.dict(os.environ, settings, clear=True):
                prepare_runtime(Path(directory), 18865, 'a' * 40)
                self.assertEqual(os.environ['STELLA_SOURCE_STATISTICS'], expected)

    def test_backup_on_version_change_and_after_failed_start(self):
        with tempfile.TemporaryDirectory(prefix='stella-#-') as directory:
            runtime = Path(directory)
            with closing(sqlite3.connect(runtime / 'legal_kb.db')) as db:
                db.execute('create table cases (title text)')
                db.execute("insert into cases values ('anonymous')")
                db.commit()
            first, second = 'a' * 40, 'b' * 40
            def backups():
                return list((runtime / 'data' / 'history_backups').glob('*.db'))
            with patch.dict('os.environ', {}, clear=True):
                prepare_runtime(runtime, 18865, first)
                self.assertEqual(len(backups()), 1)
                with closing(sqlite3.connect(backups()[0])) as db:
                    self.assertEqual(db.execute('select title from cases').fetchone()[0], 'anonymous')
                mark_source_ready(runtime, first)
                prepare_runtime(runtime, 18865, first)
                self.assertEqual(len(backups()), 1)
                prepare_runtime(runtime, 18865, second)
                prepare_runtime(runtime, 18865, second)  # unsuccessful startup never advances marker
                self.assertEqual(len(backups()), 3)
                mark_source_ready(runtime, second)
                prepare_runtime(runtime, 18865, second)
                self.assertEqual(len(backups()), 3)
                prepare_runtime(runtime, 18865, None)  # unknown or modified source remains conservative
                self.assertEqual(len(backups()), 4)

    def test_backup_failure_does_not_publish_or_advance_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            with closing(sqlite3.connect(runtime / 'legal_kb.db')) as db:
                db.execute('create table cases (title text)')
                db.commit()
            marker = runtime / 'source-ready-revision'
            marker.write_text('a' * 40)
            with patch.dict('os.environ', {}, clear=True), patch(
                'scripts.windows.source_server.os.replace', side_effect=OSError('disk I/O error')
            ):
                with self.assertRaisesRegex(RuntimeError, '数据库备份失败'):
                    prepare_runtime(runtime, 18865, 'b' * 40)
            self.assertEqual(marker.read_text(), 'a' * 40)
            self.assertEqual(list((runtime / 'data/history_backups').iterdir()), [])
            with patch.dict('os.environ', {}, clear=True):
                prepare_runtime(runtime, 18865, 'b' * 40)
            self.assertEqual(len(list((runtime / 'data/history_backups').glob('*.db'))), 1)
            self.assertEqual(marker.read_text(), 'a' * 40)

    def test_backup_io_error_cleans_partial_and_keeps_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            (runtime / 'legal_kb.db').touch()
            marker = runtime / 'source-ready-revision'
            marker.write_text('a' * 40)
            real_connect = sqlite3.connect
            class FailingSource:
                def backup(self, target):
                    target.execute('create table partial (id integer)')
                    raise sqlite3.OperationalError('disk I/O error')
                def close(self):
                    pass
            def connect(path, **kwargs):
                if kwargs.get('uri'):
                    return FailingSource()
                return real_connect(path, **kwargs)
            with patch.dict('os.environ', {}, clear=True), patch(
                'scripts.windows.source_server.sqlite3.connect', side_effect=connect
            ):
                with self.assertRaisesRegex(RuntimeError, '数据库备份失败'):
                    prepare_runtime(runtime, 18865, 'b' * 40)
            self.assertEqual(marker.read_text(), 'a' * 40)
            self.assertEqual(list((runtime / 'data/history_backups').iterdir()), [])

    def test_backup_contains_uncheckpointed_wal_data(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            with closing(sqlite3.connect(runtime / 'legal_kb.db')) as db:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('create table cases (title text)')
                db.execute("insert into cases values ('wal data')")
                db.commit()
                with patch.dict('os.environ', {}, clear=True):
                    prepare_runtime(runtime, 18865, 'a' * 40)
                backup = next((runtime / 'data/history_backups').glob('*.db'))
                with closing(sqlite3.connect(backup)) as saved:
                    self.assertEqual(saved.execute('select title from cases').fetchone()[0], 'wal data')
                    self.assertEqual(saved.execute('pragma quick_check').fetchone()[0], 'ok')


class SourceEnvironmentCleanupTests(unittest.TestCase):
    @staticmethod
    def make_repo(path):
        subprocess.run(['git', 'init', '-q', str(path)], check=True)
        (path / '.gitignore').write_text('.venv/\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(path), 'add', '.gitignore'], check=True)
        subprocess.run(['git', '-C', str(path), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'test'], check=True)

    @staticmethod
    def revision_cli(root):
        tool = Path(__file__).resolve().parents[1] / 'scripts/windows/source_storage.py'
        return subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(tool), 'revision', str(root)],
                              capture_output=True, encoding='utf-8', timeout=30)

    def test_revision_uses_old_git_compatible_status_and_rejects_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / '源码 目录'
            self.make_repo(root)
            revision = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
            with patch('scripts.windows.source_server.ROOT', root), patch('subprocess.run', wraps=subprocess.run) as git:
                self.assertEqual(source_revision(), revision)
                self.assertEqual(git.call_count, 2)
                self.assertIn('--porcelain', git.call_args_list[-1].args[0])
                (root / 'local.txt').write_text('local')
                self.assertIsNone(source_revision())
            self.assertIn('本地源码包含修改', self.revision_cli(root).stderr)
            self.assertEqual((root / 'local.txt').read_text(), 'local')

    def test_incomplete_copy_cannot_use_a_clean_parent_for_any_entry_point(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            self.make_repo(parent)
            root = parent / '.venv' / '旧源码'
            root.mkdir(parents=True)
            # Even status and HEAD look valid to a plain git -C here.
            self.assertEqual(subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain']), b'')
            for missing in (True, False):
                if not missing:
                    (root / '.git').mkdir()
                with self.subTest(missing=missing), patch('scripts.windows.source_server.ROOT', root), \
                        patch('scripts.windows.source_worker.run_git') as remote:
                    self.assertIsNone(source_revision())
                    self.assertFalse(clean_source(root))
                    self.assertEqual(check_source_update(root)['event'], 'error')
                    remote.assert_not_called()
                    self.assertNotEqual(self.revision_cli(root).returncode, 0)

    @unittest.skipUnless(os.name == 'nt', 'requires Windows PowerShell')
    def test_quick_and_install_stop_before_creating_an_environment_for_an_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            self.make_repo(parent)
            root = parent / '.venv' / '源码 ZIP'
            tools = root / 'scripts/windows'
            tools.mkdir(parents=True)
            for name in ('source-install.ps1', 'source_storage.py'):
                (tools / name).write_bytes((Path(__file__).resolve().parents[1] / 'scripts/windows' / name).read_bytes())
            # Never install tools or access the network in this negative test.
            (tools / 'source-prerequisites.ps1').write_text("throw 'unexpected-provision'", encoding='ascii')
            for action in ('quick', 'install'):
                result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                                         str(tools / 'source-install.ps1'), '-Action', action, '-NoLaunch'],
                                        capture_output=True, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b'.git', result.stderr)
                self.assertNotIn(b'unexpected-provision', result.stderr)
                self.assertFalse((root / '.venv').exists())

    def test_managed_revision_supports_git_files_and_rejects_broken_or_redirected_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'Stella Source'
            self.make_repo(root)
            revision = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
            pointer = root / '.git'
            pointer.rename(root.parent / 'metadata')
            pointer.write_text('gitdir: ../metadata\n', encoding='utf-8')
            result = self.revision_cli(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), revision)
            with patch.dict(os.environ, {'GIT_DIR': str(root.parent / 'metadata')}), self.assertRaises(CheckoutError):
                checked_revision(root)
            pointer.write_text('gitdir: ../missing\n', encoding='utf-8')
            self.assertNotEqual(self.revision_cli(root).returncode, 0)
            self.assertEqual(pointer.read_text(), 'gitdir: ../missing\n')

    def test_only_unchanged_old_managed_environments_are_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            versions, runtime = root / 'versions', root / 'runtime'
            versions.mkdir()
            runtime.mkdir()
            names = ['candidate-' + character * 32 for character in 'abcdefg']
            for name in names:
                env = versions / name / '.venv'
                (env / 'Lib').mkdir(parents=True)
                (env / 'Lib' / 'package.py').write_text('original', encoding='utf-8')
                self.make_repo(versions / name)
            for name in names[:-1]:
                record(versions, runtime, name)
            (versions / names[1] / '.venv' / 'Lib' / 'package.py').write_text('user change', encoding='utf-8')
            (versions / names[2] / '.venv' / 'personal.txt').write_text('keep', encoding='utf-8')
            (versions / names[5] / 'user-source.txt').write_text('keep source', encoding='utf-8')
            removed = prune(versions, runtime, names[3], names[4])
            self.assertEqual(removed, [names[0]])
            self.assertFalse((versions / names[0] / '.venv').exists())
            self.assertTrue((versions / names[5] / 'user-source.txt').exists())
            for name in names[1:]:
                self.assertTrue((versions / name / '.venv').exists())
            self.assertEqual(prune(versions, runtime, names[3], names[4]), [])

    def test_links_and_untrusted_names_are_never_cleaned(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            versions, runtime = root / 'versions', root / 'runtime'
            versions.mkdir()
            runtime.mkdir()
            name = 'candidate-' + 'a' * 32
            env = versions / name / '.venv'
            env.mkdir(parents=True)
            (env / 'file').write_text('content', encoding='utf-8')
            self.make_repo(versions / name)
            record(versions, runtime, name)
            outside = root / 'outside'
            outside.write_text('keep', encoding='utf-8')
            try:
                (env / 'link').symlink_to(outside)
            except OSError:
                self.skipTest('creating links is unavailable')
            self.assertEqual(prune(versions, runtime, '', ''), [])
            self.assertEqual(outside.read_text(encoding='utf-8'), 'keep')
            with self.assertRaises(ValueError):
                record(versions, runtime, '../outside')


class WindowsShutdownRecoveryTests(unittest.TestCase):
    def test_reset_during_transport_shutdown_detaches_server(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        sock, server = Mock(), Mock()
        transport = SimpleNamespace(_sock=sock, _server=server, _called_connection_lost=False)
        error = OSError('connection reset')
        error.winerror = 10054
        def original(_transport, _exc):
            raise error
        _close_with_reset_recovery(original, transport, None)
        sock.close.assert_called_once()
        server._detach.assert_called_once()
        self.assertIsNone(transport._sock)
        self.assertIsNone(transport._server)
        self.assertTrue(transport._called_connection_lost)

    def test_other_errors_are_not_suppressed(self):
        from types import SimpleNamespace
        transport = SimpleNamespace(_sock=object())
        def original(_transport, _exc):
            raise OSError('different error')
        with self.assertRaises(OSError):
            _close_with_reset_recovery(original, transport, None)


if __name__ == '__main__':
    unittest.main()

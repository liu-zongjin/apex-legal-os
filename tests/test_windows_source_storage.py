import os
import json
import sqlite3
import subprocess
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.windows.source_server import mark_source_ready, prepare_runtime, source_revision
from scripts.windows.source_storage import prune, record
from scripts.windows.proactor_shutdown import _close_with_reset_recovery


class SourceBackupTests(unittest.TestCase):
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

    def test_revision_uses_old_git_compatible_status_and_rejects_changes(self):
        revision = b'a' * 40
        with patch('scripts.windows.source_server.subprocess.check_output', side_effect=[b'', revision + b'\n']) as git:
            self.assertEqual(source_revision(), revision.decode())
            self.assertIn('--porcelain', git.call_args_list[0].args[0])
        with patch('scripts.windows.source_server.subprocess.check_output', return_value=b' M file\n') as git:
            self.assertIsNone(source_revision())
            self.assertEqual(git.call_count, 1)


class SourceEnvironmentCleanupTests(unittest.TestCase):
    @staticmethod
    def make_repo(path):
        subprocess.run(['git', 'init', '-q', str(path)], check=True)
        (path / '.gitignore').write_text('.venv/\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(path), 'add', '.gitignore'], check=True)
        subprocess.run(['git', '-C', str(path), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'test'], check=True)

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

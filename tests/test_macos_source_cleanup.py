import importlib.util
import io
import json
from pathlib import Path
import plistlib
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('source_cleanup', ROOT / 'scripts/macos/source_cleanup.py')
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


class Response(io.BytesIO):
    status = 200


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runtime = self.root / 'runtime'
        self.runtime.mkdir()
        self.base = self.root / 'managed'
        for name in ('backups', 'versions', 'logs'):
            (self.base / name).mkdir(parents=True)
        self.backup = self.base / 'backups' / ('20261130-000000-' + '1' * 32) / 'profile'
        self.backup.mkdir(parents=True)
        (self.backup.parent / 'backup-complete').write_text('complete')
        self.candidate = self.base / 'versions' / ('candidate-' + '2' * 32)
        self.candidate.mkdir()
        self.source = self.root / 'old-source'
        self.source.mkdir()
        self.app = self.root / 'Stella.app'
        self.app.mkdir()
        self.previous = self.root / ('.Stella-update-' + '3' * 32 + '.app')
        (self.previous / 'Contents').mkdir(parents=True)
        (self.previous / 'Contents/Info.plist').write_bytes(plistlib.dumps({'StellaSourceRoot': str(self.source)}))
        self.revision = 'a' * 40
        (self.runtime / 'source-ready-revision').write_text(self.revision)
        for directory in (self.runtime, self.backup):
            with sqlite3.connect(directory / 'legal_kb.db') as db:
                for table in cleanup.TABLES:
                    db.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY)')
                    db.execute(f'INSERT INTO {table} VALUES (1)')
            (directory / 'uploads').mkdir()
            (directory / 'uploads/fixture').write_bytes(b'anonymous attachment')
        self.opener = patch.object(cleanup.urllib.request, 'build_opener')
        self.opener.start().return_value.open.side_effect = lambda *a, **k: Response(b'{"items": []}')
        self.addCleanup(self.opener.stop)

    def run_cleanup(self):
        return cleanup.clean_after_confirmation(self.runtime, self.base, self.backup, self.source,
                                                self.candidate, self.app, self.previous, self.revision)

    def test_confirmation_removes_only_verified_update_artifacts(self):
        history = self.runtime / 'data/history_backups'
        history.mkdir(parents=True)
        dbbackup = history / ('before-source-start-20261130-000000-' + '4' * 32 + '.db')
        dbbackup.write_bytes((self.backup / 'legal_kb.db').read_bytes())
        Path(str(dbbackup) + '-wal').touch()
        Path(str(dbbackup) + '-shm').write_bytes(b'shared memory')
        unknown = history / 'my-own-backup.db'
        unknown.write_bytes(b'leave alone')
        with patch.object(cleanup, 'old_source_safe', return_value=True):
            report = self.run_cleanup()
        self.assertTrue(report['confirmed'])
        self.assertFalse(report['retained'])
        self.assertFalse(self.backup.parent.exists())
        self.assertFalse(self.previous.exists())
        self.assertFalse(self.source.exists())
        self.assertFalse(dbbackup.exists())
        self.assertFalse(Path(str(dbbackup) + '-wal').exists())
        self.assertFalse(Path(str(dbbackup) + '-shm').exists())
        self.assertTrue(unknown.exists())
        self.assertTrue(self.candidate.exists())
        self.assertEqual((self.runtime / 'uploads/fixture').read_bytes(), b'anonymous attachment')
        self.assertTrue(Path(report['audit']).is_file())

    def test_changed_attachment_preserves_everything(self):
        (self.runtime / 'uploads/fixture').write_bytes(b'changed')
        report = self.run_cleanup()
        self.assertFalse(report['confirmed'])
        self.assertTrue(self.backup.exists())
        self.assertTrue(self.previous.exists())
        self.assertTrue(self.source.exists())

    def test_count_mismatch_preserves_everything(self):
        with sqlite3.connect(self.runtime / 'legal_kb.db') as db:
            db.execute('DELETE FROM case_manager_cases')
        report = self.run_cleanup()
        self.assertFalse(report['confirmed'])
        self.assertTrue(self.backup.exists())
        self.assertTrue(self.previous.exists())
        self.assertTrue(self.source.exists())

    def test_changed_row_with_same_count_preserves_everything(self):
        with sqlite3.connect(self.runtime / 'legal_kb.db') as db:
            db.execute('UPDATE case_manager_cases SET id=2')
        report = self.run_cleanup()
        self.assertFalse(report['confirmed'])
        self.assertTrue(self.backup.exists())
        self.assertTrue(self.previous.exists())

    def test_data_files_are_checked_and_history_is_excluded(self):
        for directory in (self.runtime, self.backup):
            (directory / 'data/contract_templates').mkdir(parents=True)
            (directory / 'data/contract_templates/template').write_text('same')
        (self.runtime / 'data/contract_templates/template').write_text('different')
        self.assertFalse(self.run_cleanup()['confirmed'])
        self.assertTrue(self.backup.exists())

    def test_unverified_old_source_is_preserved_and_reported(self):
        with patch.object(cleanup, 'old_source_safe', return_value=False):
            report = self.run_cleanup()
        self.assertTrue(report['confirmed'])
        self.assertTrue(self.source.exists())
        self.assertTrue(any(str(self.source) in item for item in report['retained']))

    def test_nonempty_history_wal_is_preserved_and_reported(self):
        history = self.runtime / 'data/history_backups'
        history.mkdir(parents=True)
        dbbackup = history / ('before-source-start-20261130-000000-' + '4' * 32 + '.db')
        dbbackup.write_bytes((self.backup / 'legal_kb.db').read_bytes())
        wal = Path(str(dbbackup) + '-wal')
        wal.write_bytes(b'pending')
        with patch.object(cleanup, 'old_source_safe', return_value=False):
            report = self.run_cleanup()
        self.assertTrue(dbbackup.exists())
        self.assertEqual(wal.read_bytes(), b'pending')
        self.assertTrue(any(str(dbbackup) in item for item in report['retained']))

    def test_current_source_is_never_offered_for_cleanup(self):
        (self.previous / 'Contents/Info.plist').write_bytes(plistlib.dumps({'StellaSourceRoot': str(self.candidate)}))
        report = cleanup.clean_after_confirmation(self.runtime, self.base, self.backup, self.candidate,
                                                  self.candidate, self.app, self.previous, self.revision)
        self.assertTrue(report['confirmed'])
        self.assertFalse(report['retained'])
        self.assertTrue(self.candidate.exists())

    def test_managed_git_worktree_is_removed_after_verification(self):
        author = self.root / 'author'
        author.mkdir()
        def git(*args):
            subprocess.run(['/usr/bin/git', *map(str, args)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        git('init', '-q', author)
        git('-C', author, 'config', 'user.name', 'Fixture')
        git('-C', author, 'config', 'user.email', 'fixture@example.invalid')
        (author / 'source.txt').write_text('anonymous')
        git('-C', author, 'add', 'source.txt')
        git('-C', author, 'commit', '-qm', 'fixture')
        cache = self.base / 'versions/source-cache.git'
        git('clone', '--bare', author, cache)
        managed = self.base / 'versions' / ('candidate-' + '5' * 32)
        git('--git-dir', cache, 'worktree', 'add', '--detach', managed, 'HEAD')
        self.source = managed
        (self.previous / 'Contents/Info.plist').write_bytes(plistlib.dumps({'StellaSourceRoot': str(managed)}))
        with patch.object(cleanup, 'app_references', return_value=False):
            report = self.run_cleanup()
        self.assertTrue(report['confirmed'])
        self.assertFalse(report['retained'])
        self.assertFalse(managed.exists())
        self.assertTrue(cache.exists())

    def test_frontend_reference_protects_old_source(self):
        other = self.root / 'Other.app'
        (other / 'Contents').mkdir(parents=True)
        (other / 'Contents/Info.plist').write_bytes(plistlib.dumps({
            'CFBundleIdentifier': 'com.stella.source.native',
            'LegalKBFrontendPath': str(self.source / 'frontend'),
        }))
        with patch.object(cleanup.subprocess, 'run') as run, patch.object(Path, 'home', return_value=self.root):
            run.return_value.stdout = str(other) + '\n'
            self.assertTrue(cleanup.app_references(self.source.resolve(), self.app, self.previous))

    def test_invalid_marker_preserves_backup(self):
        (self.runtime / 'source-ready-revision').write_text('wrong')
        report = self.run_cleanup()
        self.assertFalse(report['confirmed'])
        self.assertTrue(self.backup.exists())

    def test_corrupt_backup_preserves_everything(self):
        (self.backup / 'legal_kb.db').write_bytes(b'not a sqlite database')
        report = self.run_cleanup()
        self.assertFalse(report['confirmed'])
        self.assertTrue(self.backup.exists())
        self.assertTrue(self.previous.exists())

    def test_linked_critical_data_stops_cleanup(self):
        (self.runtime / 'uploads/link').symlink_to(self.root)
        report = self.run_cleanup()
        self.assertFalse(report['confirmed'])
        self.assertTrue(self.backup.exists())

    def test_unwritable_audit_prevents_cleanup(self):
        with patch.object(cleanup.os, 'open', side_effect=PermissionError('denied')):
            with self.assertRaises(PermissionError):
                self.run_cleanup()
        self.assertTrue(self.backup.exists())
        self.assertTrue(self.previous.exists())
        self.assertTrue(self.source.exists())


if __name__ == '__main__':
    unittest.main()

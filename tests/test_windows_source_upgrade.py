"""Temporary profiles only. Exercise real backups, SQLite, and filesystem handoff."""
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from backend.migrations import MIGRATIONS, migrate_database
from scripts.windows import source_first as wizard, source_profile_backup as profile, source_upgrade as up
from scripts.windows.bootstrap_engine import exclusive_lock


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.desktop = self.base/'同步 桌面'
        self.root = self.base/'新程序'
        self.runtime = self.base/up.PROFILE
        self.pending = self.desktop/'.待切换'
        self.db = self.runtime/up.DB
        for folder in (self.pending, self.runtime/'uploads', self.runtime/'data', self.root):
            folder.mkdir(parents=True)
        (self.runtime/'uploads/附件.pdf').write_bytes(b'test')
        (self.runtime/'data/setting.json').write_bytes(b'{}')
        self.execute('CREATE TABLE articles(id INTEGER PRIMARY KEY); INSERT INTO articles VALUES (4);'
                     'CREATE TABLE case_manager_parties(id INTEGER PRIMARY KEY);'
                     'CREATE TABLE case_manager_case_numbers(id INTEGER PRIMARY KEY);'
                     'CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY); INSERT INTO case_manager_cases VALUES (21);')
        (self.pending/up.LINK).write_bytes(b'new')
        self.versions = {m[0] for m in MIGRATIONS}
        self.enterContext(patch.object(up, 'notify'))
        self.enterContext(patch.object(profile, 'browser_is_running', return_value=False))
        self.enterContext(patch.object(up, 'link_root', side_effect=self.resolve))
        self.listener = self.enterContext(patch.object(up, 'listener', return_value=None))
        self.start = self.enterContext(patch.object(up, 'start_server'))
        self.start.return_value.poll.return_value = None
        self.restart = self.enterContext(patch.object(up, 'restart', return_value=self.start.return_value))
        self.ready = self.enterContext(patch.object(up, 'wait_ready'))

    def resolve(self, link, _runtime):
        if link.read_bytes() == b'old':
            return self.base/'old'
        if link.read_bytes() == b'new':
            return self.root
        raise up.UpgradeError(up.CONFLICT)

    def execute(self, sql):
        db = sqlite3.connect(self.db)
        try:
            db.executescript(sql)
        finally:
            db.close()

    def upgrade(self, backup=profile.backup):
        up.upgrade(self.root, self.runtime, self.desktop, 'a'*40, self.pending,
                   backup=backup, lock=exclusive_lock, versions=self.versions)

    def test_existing_database_exit_only_or_no_links_and_repeat(self):
        for existing in (up.LEGACY[1:], (), up.LEGACY, (up.LINK,)):
            for name in up.LINKS:
                (self.desktop/name).unlink(missing_ok=True)
                (self.pending/name).unlink(missing_ok=True)
            (self.pending/up.LINK).write_bytes(b'new')
            for name in existing:
                (self.desktop/name).write_bytes(b'old')
            before = up.profile_hashes(self.runtime)
            self.assertTrue(wizard.existing_profile(self.base, self.desktop))
            self.ready.side_effect = lambda *_: migrate_database(self.db)
            self.upgrade()
            saved = list((self.base/up.BACKUPS).glob('*/profile'))
            self.assertTrue(any(up.profile_hashes(path) == before for path in saved))
            self.assertEqual((self.desktop/up.LINK).read_bytes(), b'new')
            self.assertEqual([f.name for f in self.desktop.glob('*.lnk')], ['Stella.lnk'])
            for name in existing:
                self.assertTrue(any((p.parent/name).is_file() for p in saved))
            self.assertEqual((self.runtime/'uploads/附件.pdf').read_bytes(), b'test')
            self.assertEqual((self.runtime/'data/setting.json').read_bytes(), b'{}')
            self.assertEqual(up.identities(self.runtime, self.versions)['case_manager_cases'], {21})

    def test_long_paths_survive_backup_and_content_verification(self):
        # The real profile can fit under MAX_PATH while the longer backup does not.
        relative = Path('uploads') / ('a' * 62) / ('b' * 62) / ('c' * 56) / '原附件.txt'
        source = profile.tree_path(self.runtime)/relative
        self.addCleanup(shutil.rmtree, profile.tree_path(self.base), ignore_errors=True)
        source.parent.mkdir(parents=True)
        source.write_bytes(b'private test')
        self.upgrade()
        saved, = (self.base/up.BACKUPS).glob('*/profile')
        self.assertGreater(len(str(saved/relative)), 260)
        self.assertEqual((profile.tree_path(saved)/relative).read_bytes(), b'private test')
        before = up.profile_hashes(saved)
        self.assertIn(relative, before)
        source.write_bytes(b'changed test')
        with self.assertRaises(up.UpgradeError):
            up.verify_content(self.runtime, saved, before)

    def test_directory_read_errors_are_not_counted_as_empty(self):
        with patch.object(os, 'scandir', side_effect=PermissionError('unreadable')):
            with self.assertRaises(PermissionError):
                profile.snapshot(self.runtime)

    def test_lost_record_or_failed_start_restores_all_and_retains_old_entry(self):
        (self.desktop/up.LINKS[1]).write_bytes(b'old')
        before = up.profile_hashes(self.runtime)

        def lose(*_):
            self.execute('DELETE FROM articles; INSERT INTO articles VALUES (5)')
            (self.runtime/'uploads/附件.pdf').unlink()
            self.start.return_value.poll.return_value = 1
        self.ready.side_effect = lose
        with self.assertRaisesRegex(up.UpgradeError, '已恢复'):
            self.upgrade()
        self.assertEqual(up.profile_hashes(self.runtime), before)
        self.assertEqual((self.desktop/up.LINKS[1]).read_bytes(), b'old')
        self.assertFalse((self.desktop/up.LINKS[0]).exists())

    def test_attachment_or_setting_difference_after_restart_aborts_switch(self):
        for name in ('uploads/附件.pdf', 'data/setting.json'):
            before = up.profile_hashes(self.runtime)
            self.start.return_value.poll.return_value = 1
            self.ready.side_effect = [None, None]
            def change(*_):
                (self.runtime/name).write_bytes(b'wrong')
                return self.start.return_value
            self.restart.side_effect = change
            with self.assertRaisesRegex(up.UpgradeError, '已恢复'):
                self.upgrade()
            self.assertEqual(up.profile_hashes(self.runtime), before)

    def test_repeated_samples_can_share_storage(self):
        os.link(self.runtime/'uploads/附件.pdf', self.runtime/'uploads/copy.pdf')
        self.upgrade()
        self.assertEqual((self.runtime/'uploads/copy.pdf').read_bytes(), b'test')

    def test_unknown_shortcut_and_newer_schema_remain_untouched(self):
        file = self.desktop/up.LINKS[0]
        file.write_bytes(b'foreign')
        with self.assertRaisesRegex(up.UpgradeError, '图标'):
            self.upgrade()
        self.assertEqual(file.read_bytes(), b'foreign')
        file.unlink()
        self.execute('CREATE TABLE schema_migrations(version INTEGER);INSERT INTO schema_migrations VALUES(99999)')
        with self.assertRaisesRegex(up.UpgradeError, '版本更新'):
            self.upgrade()
        self.start.assert_not_called()

    def test_malformed_data_unsupported_and_disk_full(self):
        with patch.object(profile.shutil, 'disk_usage', return_value=Mock(free=1)):
            with self.assertRaisesRegex(up.UpgradeError, '空间'):
                self.upgrade()
        self.db.write_bytes(b'bad')
        self.assertFalse(wizard.upgrade_profile(self.base))
        with self.assertRaises(sqlite3.DatabaseError):
            self.upgrade()
        self.start.assert_not_called()

    def test_damaged_copy_same_size_is_refused(self):
        def corrupt(*args):
            path = profile.backup(*args)
            (path/'uploads/附件.pdf').write_bytes(b'lost')
            return path
        with self.assertRaises(up.UpgradeError):
            self.upgrade(corrupt)
        self.start.assert_not_called()

    def test_desktop_changed_mid_switch(self):
        for name in up.LINKS:
            (self.desktop/name).write_bytes(b'old')
        old = up.checked_links(self.desktop, self.runtime)
        new = up.checked_links(self.pending, self.runtime)
        (self.desktop/up.LINKS[0]).write_bytes(b'mine')
        with self.assertRaises(up.UpgradeError):
            up.publish_links(self.desktop, self.pending, old, new)
        self.assertEqual((self.desktop/up.LINKS[0]).read_bytes(), b'mine')
        self.assertEqual((self.desktop/up.LINKS[1]).read_bytes(), b'old')

    def test_symlink_is_not_followed(self):
        try:
            (self.runtime/'link').symlink_to(self.desktop, target_is_directory=True)
        except OSError:
            self.skipTest('symlink privilege unavailable')
        with self.assertRaises(profile.BackupError):
            self.upgrade()
        self.start.assert_not_called()

    def test_interrupted_rollback(self):
        self.runtime.rename(self.base/up.RESTORE)
        self.assertTrue(wizard.existing_profile(self.base, self.desktop))
        self.assertTrue(wizard.upgrade_profile(self.base))
        self.assertTrue(self.db.is_file())

    def test_running_service_must_match_before_stop(self):
        import psutil
        other = Mock(status=psutil.CONN_LISTEN, laddr=Mock(ip='127.0.0.1', port=up.PORT), pid=23)
        with patch.object(psutil, 'net_connections', return_value=[other]), patch.object(psutil, 'Process') as process:
            self.listener.side_effect = self.original_listener
            process.return_value.cmdline.return_value = ['other.exe', 'unrelated']
            with self.assertRaisesRegex(up.UpgradeError, '仍在使用'):
                self.upgrade()
            self.assertFalse((self.runtime/'stop-request').exists())
            process.return_value.kill.assert_not_called()

    def test_no_forced_shutdown_when_runtime_busy_or_space_insufficient(self):
        with patch.object(profile, 'browser_is_running', return_value=True):
            with self.assertRaisesRegex(up.UpgradeError, '仍在使用'):
                self.upgrade()
        self.listener.assert_not_called()
        self.start.assert_not_called()

    def test_live_wal_rows_and_same_id_content_changes(self):
        db = sqlite3.connect(self.db)
        try:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('ALTER TABLE articles ADD COLUMN title TEXT')
            db.execute("INSERT INTO articles VALUES (14, '原稿')")
            db.commit()
            self.assertIn(14, up.identities(self.runtime, self.versions)['articles'])
        finally:
            db.close()

        def changed(*_):
            self.execute("UPDATE articles SET title='另一篇' WHERE id=14")
            self.start.return_value.poll.return_value = 1
            return self.start.return_value
        self.restart.side_effect = changed
        with self.assertRaisesRegex(up.UpgradeError, '已恢复'):
            self.upgrade()
        db = sqlite3.connect(self.db)
        try:
            self.assertEqual(db.execute('SELECT title FROM articles WHERE id=14').fetchone(), ('原稿',))
        finally:
            db.close()

    original_listener = staticmethod(up.listener)

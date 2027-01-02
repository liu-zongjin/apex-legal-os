import io
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.windows import source_update_cleanup as cleanup
from scripts.source_checkout import OFFICIAL
from scripts.windows.source_storage import record


class Response(io.BytesIO):
    status = 200


class Opener:
    def open(self, url, timeout):
        return Response(b'{"items":[]}' if url.endswith('/cases') else b'<html></html>')


class WindowsUpdateCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='stella-cleanup-')
        self.addCleanup(self.temp.cleanup)
        self.local = Path(self.temp.name).resolve()
        self.runtime = self.local / 'StellaSource'
        self.versions = self.local / 'StellaSourceVersions'
        self.desktop = self.local / 'Desktop'
        self.logs = self.local / 'StellaSourceUpdateLogs'
        self.old = self.versions / ('candidate-' + 'a' * 32)
        self.candidate = self.versions / ('candidate-' + 'b' * 32)
        self.backup = self.local / 'StellaSourceBackups' / ('20261130-120000-' + 'c' * 32) / 'profile'
        for path in (self.runtime, self.old, self.candidate, self.desktop, self.logs, self.backup):
            path.mkdir(parents=True)
        self.git(self.old, 'init')
        (self.old / '.gitignore').write_text('.venv/\n__pycache__/\n', encoding='utf-8')
        self.git(self.old, 'add', '.gitignore')
        self.git(self.old, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-m', 'fixture')
        branch = subprocess.check_output(['git', '-C', str(self.old), 'symbolic-ref', 'HEAD'], text=True).strip()
        self.git(self.old, 'checkout', '--detach')
        self.git(self.old, 'update-ref', '-d', branch)
        previous_revision = subprocess.check_output(['git', '-C', str(self.old), 'rev-parse', 'HEAD'], text=True).strip()
        (self.old / '.venv').mkdir()
        (self.old / '.venv' / '.stella-source-managed').write_text('managed', encoding='utf-8')
        self.git(self.candidate, 'init')
        (self.candidate / '.gitignore').write_text('.venv/\n', encoding='utf-8')
        self.git(self.candidate, 'add', '.gitignore')
        self.git(self.candidate, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-m', 'fixture')
        record(self.versions, self.runtime, self.old.name)
        self.expected = subprocess.check_output(['git', '-C', str(self.candidate), 'rev-parse', 'HEAD'], text=True).strip()
        (self.runtime / 'source-ready-revision').write_text(self.expected, encoding='ascii')
        with closing(sqlite3.connect(self.runtime / 'legal_kb.db')) as db:
            for table in ('case_manager_cases', 'case_manager_parties', 'case_manager_case_numbers', 'app_preferences'):
                db.execute('CREATE TABLE "' + table + '" (id INTEGER, value TEXT)')
                db.execute('INSERT INTO "' + table + '" VALUES (1, ?)', ('anonymous',))
            db.commit()
        (self.runtime / 'uploads').mkdir()
        (self.runtime / 'uploads' / 'attachment.txt').write_text('fixture', encoding='utf-8')
        shutil.copy2(self.runtime / 'legal_kb.db', self.backup / 'legal_kb.db')
        shutil.copytree(self.runtime / 'uploads', self.backup / 'uploads')
        (self.backup.parent / 'backup-complete').write_text('complete', encoding='ascii')
        self.shortcut = self.runtime / ('shortcut-before-update-' + 'e' * 32 + '.lnk')
        self.shortcut.write_text('old entry', encoding='utf-8')
        self.transaction = {'runtime': str(self.runtime), 'versions': str(self.versions),
                            'candidate': str(self.candidate), 'root': str(self.old),
                            'desktop': str(self.desktop), 'backup': str(self.backup),
                            'expected': self.expected, 'previous_revision': previous_revision, 'shortcut_backups': [str(self.shortcut)]}
        self.env = patch.dict(os.environ, {'LOCALAPPDATA': str(self.local)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.http = patch('urllib.request.build_opener', return_value=Opener())
        self.http.start()
        self.addCleanup(self.http.stop)
        self.references = patch.object(cleanup, 'shortcut_references', return_value='')
        self.references.start()
        self.addCleanup(self.references.stop)
        self.shortcuts = patch.object(cleanup, 'validate_active_shortcuts')
        self.shortcuts.start()
        self.addCleanup(self.shortcuts.stop)

    @staticmethod
    def git(path, *args):
        subprocess.run(['git', '-C', str(path), *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_verified_restart_cleans_only_recorded_artifacts_and_audits(self):
        report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertFalse(self.old.exists())
        self.assertFalse(self.backup.parent.exists())
        self.assertFalse(self.shortcut.exists())
        self.assertFalse((self.runtime / 'source-environment-inventories' / (self.old.name + '.json')).exists())
        self.assertTrue(self.candidate.exists())
        self.assertEqual((self.runtime / 'uploads/attachment.txt').read_text(), 'fixture')
        audit = Path(report['audit']).read_text(encoding='utf-8')
        self.assertIn('"action": "planned"', audit)
        self.assertIn('"action": "removed"', audit)
        self.assertIn('"bytes":', audit)

    def test_restart_and_real_settings_and_attachments_are_required(self):
        for failure in ('restart', 'settings', 'attachment'):
            with self.subTest(failure=failure):
                if failure == 'settings':
                    with closing(sqlite3.connect(self.runtime / 'legal_kb.db')) as db:
                        db.execute("UPDATE app_preferences SET value='different'")
                        db.commit()
                if failure == 'attachment':
                    with closing(sqlite3.connect(self.runtime / 'legal_kb.db')) as db:
                        db.execute("UPDATE app_preferences SET value='anonymous'")
                        db.commit()
                    (self.runtime / 'uploads/attachment.txt').write_text('different', encoding='utf-8')
                with self.assertRaises(ValueError):
                    cleanup.cleanup(self.transaction, restarted=failure != 'restart')
                self.assertTrue(self.old.exists())
                self.assertTrue(self.backup.exists())
                self.assertTrue(self.shortcut.exists())
                self.assertEqual(list(self.logs.iterdir()), [])

    def test_untracked_or_referenced_old_source_is_retained(self):
        (self.old / 'personal.txt').write_text('keep', encoding='utf-8')
        report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertTrue((self.old / 'personal.txt').is_file())
        self.assertIn(str(self.old), report['retained'])

    def test_changed_candidate_prevents_any_cleanup(self):
        (self.candidate / 'new-untracked.txt').write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '新版源码'):
            cleanup.cleanup(self.transaction, restarted=True)
        self.assertTrue(self.old.exists())
        self.assertTrue(self.backup.exists())
        self.assertTrue(self.shortcut.exists())

    def test_cleanup_failure_keeps_the_full_profile_backup(self):
        with patch.object(cleanup, 'remove_source', side_effect=OSError('locked file')):
            report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertTrue(self.backup.exists())
        self.assertTrue(self.shortcut.exists())
        self.assertIn(str(self.backup.parent), report['retained'])
        entries = [json.loads(line) for line in Path(report['audit']).read_text(encoding='utf-8').splitlines()]
        self.assertTrue(any('其他清理步骤失败' in entry['reason'] for entry in entries))

    def test_git_process_prevents_cache_cleanup(self):
        cache = self.versions / 'source-cache.git'
        cache.mkdir()
        (cache / '.stella-managed').write_text('managed', encoding='ascii')
        stub = SimpleNamespace(process_iter=lambda _fields: [SimpleNamespace(info={'name': 'git-remote-https.exe'})])
        with patch.dict(sys.modules, {'psutil': stub}):
            self.assertFalse(cleanup.cache_unreferenced(cache))

    def test_explicit_adoption_cleans_only_verified_manual_checkout(self):
        manual = self.local / 'manual-old-source'
        self.old.rename(manual)
        self.git(manual, 'remote', 'add', 'origin', OFFICIAL)
        self.transaction['root'] = str(manual)
        self.transaction['adopt_previous'] = True
        report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertFalse(manual.exists())
        self.assertIn(str(manual), report['removed'])

    def test_gitee_adoption_also_requires_the_exact_previous_revision(self):
        from scripts.source_routes import GITEE
        manual = self.local / 'manual-gitee'
        self.old.rename(manual)
        self.git(manual, 'remote', 'add', 'origin', GITEE)
        self.transaction['root'] = str(manual)
        self.transaction['adopt_previous'] = True
        report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertIn(str(manual), report['removed'])

    def test_adoption_keeps_manual_checkout_with_extra_files(self):
        manual = self.local / 'manual-old-source'
        self.old.rename(manual)
        self.git(manual, 'remote', 'add', 'origin', OFFICIAL)
        (manual / 'personal.txt').write_text('keep', encoding='utf-8')
        self.transaction['root'] = str(manual)
        self.transaction['adopt_previous'] = True
        report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertTrue((manual / 'personal.txt').exists())
        self.assertIn(str(manual), report['retained'])

    def test_adoption_keeps_checkout_if_process_still_uses_it(self):
        manual = self.local / 'manual-old-source'
        self.old.rename(manual)
        self.git(manual, 'remote', 'add', 'origin', OFFICIAL)
        self.transaction['root'] = str(manual)
        self.transaction['adopt_previous'] = True
        with patch.object(cleanup, 'source_in_use', return_value='仍有进程使用源码：PID 123'):
            report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertTrue(manual.exists())
        self.assertIn(str(manual), report['retained'])

    def test_adoption_requires_recorded_old_revision(self):
        manual = self.local / 'manual-old-source'
        self.old.rename(manual)
        self.git(manual, 'remote', 'add', 'origin', OFFICIAL)
        self.transaction['root'] = str(manual)
        self.transaction['adopt_previous'] = True
        self.transaction['previous_revision'] = '0' * 40
        report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertTrue(manual.exists())
        self.assertIn(str(manual), report['retained'])

    def test_post_update_adoption_requires_matching_completed_audit(self):
        manual = self.local / 'manual-old-source'
        self.old.rename(manual)
        self.git(manual, 'remote', 'add', 'origin', OFFICIAL)
        self.git(self.candidate, 'fetch', str(manual), 'HEAD')
        self.git(self.candidate, 'checkout', '--detach', 'FETCH_HEAD')
        self.git(self.candidate, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty', '-m', 'new version')
        self.expected = subprocess.check_output(['git', '-C', str(self.candidate), 'rev-parse', 'HEAD'], text=True).strip()
        (self.runtime / 'source-ready-revision').write_text(self.expected, encoding='ascii')
        self.transaction.update(root=str(manual), expected=self.expected)
        transaction_file = self.logs / ('transaction-' + 'f' * 32 + '.json')
        transaction_file.write_text(json.dumps(self.transaction), encoding='utf-8')
        report = cleanup.cleanup(self.transaction, restarted=True)
        audit = Path(report['audit'])
        self.assertTrue(manual.exists())
        with self.assertRaises(ValueError):
            cleanup.adopt_after_confirmation(transaction_file, audit, self.candidate)
        self.assertTrue(manual.exists())
        with patch.object(cleanup, 'source_in_use', return_value='busy'):
            with self.assertRaisesRegex(ValueError, 'busy'):
                cleanup.adopt_after_confirmation(transaction_file, audit, manual)
        self.assertTrue(manual.exists())
        with patch.object(cleanup, 'source_in_use', return_value=''):
            cleanup.adopt_after_confirmation(transaction_file, audit, manual)
        self.assertFalse(manual.exists())
        events = [json.loads(line)['action'] for line in audit.read_text(encoding='utf-8').splitlines()]
        self.assertEqual(events[-2:], ['adopt-planned', 'adopt-removed'])

    def test_verified_temporary_bootstrap_is_cleaned(self):
        bootstrap = self.local / ('StellaSourceBootstrap-' + 'f' * 32)
        self.git(self.candidate, 'branch', '-m', 'main')
        subprocess.run(['git', 'clone', '--no-hardlinks', str(self.candidate), str(bootstrap)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.git(bootstrap, 'remote', 'set-url', 'origin', OFFICIAL)
        self.transaction['bootstrap'] = str(bootstrap)
        with patch('tempfile.gettempdir', return_value=str(self.local)):
            report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertFalse(bootstrap.exists())
        self.assertIn(str(bootstrap), report['removed'])

    def test_completed_old_backups_are_cleaned_but_incomplete_ones_are_retained(self):
        old_backup = self.backup.parent.parent / ('20261129-120000-' + 'f' * 32)
        shutil.copytree(self.backup.parent, old_backup)
        incomplete = self.backup.parent.parent / ('20261129-130000-' + '1' * 32)
        incomplete.mkdir()
        (incomplete / 'unfinished.txt').write_text('keep', encoding='utf-8')
        history = self.runtime / 'data/history_backups'
        history.mkdir(parents=True)
        old_db = history / ('before-source-start-20261129-120000-' + '2' * 32 + '.db')
        shutil.copy2(self.runtime / 'legal_kb.db', old_db)
        report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertFalse(old_backup.exists())
        self.assertFalse(old_db.exists())
        self.assertTrue((incomplete / 'unfinished.txt').is_file())
        self.assertIn(str(incomplete), report['retained'])

    def test_old_identified_shortcut_backups_are_cleaned(self):
        previous = self.runtime / ('shortcut-before-update-' + '3' * 32 + '.lnk')
        unknown = self.desktop / ('.Stella-swap-' + '4' * 32 + '.lnk')
        previous.write_text('verified fixture', encoding='utf-8')
        unknown.write_text('unknown fixture', encoding='utf-8')
        with patch.object(cleanup, 'historical_shortcut_reason', side_effect=lambda path: '' if path == previous else '来源不明'):
            report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertFalse(previous.exists())
        self.assertTrue(unknown.exists())
        self.assertIn(str(unknown), report['retained'])

    def test_shortcut_changed_after_validation_is_retained(self):
        previous = self.runtime / ('shortcut-before-update-' + '5' * 32 + '.lnk')
        previous.write_text('original', encoding='utf-8')
        original_remove = cleanup.remove_source
        def change_then_remove(root, cache):
            previous.write_text('changed by user', encoding='utf-8')
            original_remove(root, cache)
        with patch.object(cleanup, 'historical_shortcut_reason', return_value=''), \
             patch.object(cleanup, 'remove_source', side_effect=change_then_remove):
            report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertEqual(previous.read_text(encoding='utf-8'), 'changed by user')
        self.assertIn(str(previous), report['retained'])

    def test_old_source_with_extra_git_ref_is_retained(self):
        self.git(self.old, 'branch', 'private-work')
        report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertTrue(self.old.exists())
        self.assertIn(str(self.old), report['retained'])

    def test_ignored_personal_file_in_cache_is_retained(self):
        folder = self.old / '__pycache__'
        folder.mkdir()
        (folder / 'personal.txt').write_text('keep', encoding='utf-8')
        report = cleanup.cleanup(self.transaction, restarted=True)
        self.assertTrue((folder / 'personal.txt').exists())
        self.assertIn(str(self.old), report['retained'])


if __name__ == '__main__':
    unittest.main()

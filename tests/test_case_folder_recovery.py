import asyncio
import concurrent.futures
import sqlite3
import sys
import json
import shutil
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from backend.case_automation import (bind_case_folder, ensure_case_automation_schema,
                                     get_folder_binding, register_case_automation_routes,
                                     store_case_file)
from backend.case_folder_recovery import consume_notice
from backend.case_folder_migration import recover_mac_home
from backend.case_files import _ensure_schema as ensure_file_index_schema
from tests import test_case_automation as fixture_helpers


class CaseFolderRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.parent = self.root / '案件目录'
        self.parent.mkdir()
        self.old = self.parent / '示例案件原名称'
        self.old.mkdir()
        self.database = self.root / 'test.db'

        @contextmanager
        def get_db():
            # SQLite's transaction context alone leaves test.db open on Windows.
            with closing(sqlite3.connect(self.database, timeout=10)) as conn, conn:
                conn.row_factory = sqlite3.Row
                conn.execute('PRAGMA foreign_keys=ON')
                yield conn
        self.get_db = get_db
        with self.get_db() as conn:
            conn.execute('CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT)')
            conn.execute("INSERT INTO case_manager_cases VALUES(1,'匿名案件')")
        ensure_case_automation_schema(get_db)
        bind_case_folder(get_db, 1, str(self.old), self.old, self.old.stat())

    def tearDown(self):
        self.tmp.cleanup()

    def routes(self):
        app = fixture_helpers.CaseAutomationTests._route_app()
        with patch('backend.case_automation.TEMPLATE_DIR', self.root / 'templates'), patch('backend.case_automation.PREVIEW_DIR', self.root / 'previews'):
            register_case_automation_routes(app, self.get_db)
        return app.routes

    def test_renamed_folder_recovers_and_rebases_only_owned_archives_once(self):
        archived = store_case_file(self.get_db, 1, 'court_document', '通知.pdf', b'test')
        outside = self.root / 'outside.pdf'
        outside.write_bytes(b'other')
        with self.get_db() as conn:
            conn.execute('''INSERT INTO case_manager_files(case_id,category,relative_path,absolute_path,sha256,created_at)
                            VALUES(1,'contract','outside.pdf',?,'x','2026-01-01')''', (str(outside),))
        new = self.parent / '完全不同的新名称'
        self.old.rename(new)
        binding = get_folder_binding(self.get_db, 1, required=True)
        self.assertTrue(binding['available'])
        self.assertEqual(binding['real_path'], str(new))
        notice = binding['recovery_notice']
        self.assertEqual((notice['old_path'], notice['new_path']), (str(self.old), str(new)))
        self.assertEqual(get_folder_binding(self.get_db, 1)['recovery_notice']['token'], notice['token'])
        with self.get_db() as conn:
            rows = conn.execute('SELECT absolute_path FROM case_manager_files ORDER BY id').fetchall()
        self.assertEqual(rows[0][0], str(new / Path(archived['absolute_path']).relative_to(self.old)))
        self.assertEqual(rows[1][0], str(outside))
        self.assertIsNotNone(consume_notice(self.get_db, 1, notice['token']))
        self.assertIsNone(consume_notice(self.get_db, 1, notice['token']))
        self.assertIsNone(get_folder_binding(self.get_db, 1)['recovery_notice'])

    def test_simultaneous_access_does_not_corrupt_identity_or_duplicate_notice(self):
        new = self.parent / '示例案件新名称'
        self.old.rename(new)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: get_folder_binding(self.get_db, 1), range(6)))
        self.assertTrue(all(result['available'] and result['real_path'] == str(new) for result in results))
        with self.get_db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM case_manager_folder_recovery_notices').fetchone()[0], 1)
        self.assertEqual(get_folder_binding(self.get_db, 1)['inode'], new.stat().st_ino)

    def test_changed_device_suggests_but_requires_confirmation_and_rechecks_identity(self):
        ensure_file_index_schema(self.get_db)
        with self.get_db() as conn:
            conn.execute("INSERT INTO case_manager_local_file_index(case_id,relative_path,display_name,size_bytes,mtime_ns,parser_version,extracted_text,updated_at) VALUES(1,'旧材料.txt','旧材料.txt',1,1,'v1','旧内容','2026-01-01')")
        new = self.parent / '示例案件新名称'
        self.old.rename(new)
        with self.get_db() as conn:
            conn.execute('UPDATE case_manager_folder_bindings SET device_id=? WHERE case_id=1', (new.stat().st_dev + 1,))
        binding = get_folder_binding(self.get_db, 1)
        self.assertFalse(binding['available'])
        candidate = binding['recovery']['candidates'][0]
        self.assertEqual(candidate['path'], str(new))
        routes = self.routes()
        confirm = routes[('POST', '/api/case-manager/cases/{case_id}/folder-binding/recover')]
        request = {'old_path': str(self.old), **candidate}
        bad = dict(request, inode='0')
        with self.assertRaises(HTTPException):
            asyncio.run(confirm(1, fixture_helpers.CaseAutomationTests._json_request(bad)))
        result = asyncio.run(confirm(1, fixture_helpers.CaseAutomationTests._json_request(request)))
        self.assertTrue(result['available'])
        self.assertEqual(result['real_path'], str(new))
        self.assertIsNone(result['recovery_notice'])
        with self.get_db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM case_manager_local_file_index WHERE case_id=1').fetchone()[0], 0)

    def test_replaced_original_stays_unavailable_even_if_original_is_a_sibling(self):
        new = self.parent / '示例案件新名称'
        self.old.rename(new)
        self.old.mkdir()
        result = get_folder_binding(self.get_db, 1)
        self.assertFalse(result['available'])
        self.assertEqual(result['status'], 'replaced')
        self.assertEqual(result['recovery']['candidates'][0]['path'], str(new))

    def test_unavailable_parent_and_symlinks_are_not_automatic_candidates(self):
        # A legacy binding with no native reference cannot follow a symlink.
        with self.get_db() as conn:
            conn.execute('UPDATE case_manager_folder_bindings SET native_locator=NULL')
        elsewhere = self.root / '别处'
        self.old.rename(elsewhere)
        (self.parent / '示例案件快捷方式').symlink_to(elsewhere, target_is_directory=True)
        result = get_folder_binding(self.get_db, 1)
        self.assertFalse(result['available'])
        self.assertEqual(result['recovery']['candidates'], [])
        self.parent.rename(self.root / '移动后的父目录')
        result = get_folder_binding(self.get_db, 1)
        self.assertFalse(result['recovery']['parent_available'])

    def test_truncated_parent_never_auto_recovers(self):
        self.old.rename(self.parent / '示例案件新名称')
        (self.parent / '另一个文件夹').mkdir()
        with patch('backend.case_folder_recovery.MAX_SIBLINGS', 1):
            result = get_folder_binding(self.get_db, 1)
        self.assertFalse(result['available'])
        self.assertTrue(result['recovery']['truncated'])

    def test_newer_directory_with_recycled_identity_is_only_a_suggestion(self):
        new = self.parent / '示例案件新名称'
        self.old.rename(new)
        with patch('backend.case_folder_recovery._created_after_binding', return_value=True):
            result = get_folder_binding(self.get_db, 1)
        self.assertFalse(result['available'])
        self.assertEqual(result['recovery']['candidates'][0]['path'], str(new))

    def test_creation_time_uses_the_latest_binding_not_the_original_binding(self):
        with self.get_db() as conn:
            conn.execute("UPDATE case_manager_folder_bindings SET created_at='2001-01-01 00:00:00', updated_at='2026-01-01 00:00:00' WHERE case_id=1")
        new = self.parent / '示例案件新名称'
        self.old.rename(new)
        with patch('backend.case_folder_recovery._created_after_binding', side_effect=lambda stat, stamp: stamp.startswith('2001')):
            result = get_folder_binding(self.get_db, 1)
        self.assertTrue(result['available'])
        self.assertEqual(result['real_path'], str(new))

    def test_parent_replaced_by_symlink_is_not_scanned(self):
        self.old.rename(self.parent / '示例案件新名称')
        moved = self.root / '移动后的父目录'
        self.parent.rename(moved)
        self.parent.symlink_to(moved, target_is_directory=True)
        result = get_folder_binding(self.get_db, 1)
        self.assertFalse(result['available'])
        self.assertFalse(result['recovery']['parent_available'])

    def test_candidate_replaced_after_display_cannot_be_confirmed(self):
        new = self.parent / '示例案件新名称'
        self.old.rename(new)
        with self.get_db() as conn:
            conn.execute('UPDATE case_manager_folder_bindings SET device_id=? WHERE case_id=1', (new.stat().st_dev + 1,))
        candidate = get_folder_binding(self.get_db, 1)['recovery']['candidates'][0]
        new.rename(self.root / '其他位置')
        new.mkdir()
        confirm = self.routes()[('POST', '/api/case-manager/cases/{case_id}/folder-binding/recover')]
        with self.assertRaises(HTTPException):
            asyncio.run(confirm(1, fixture_helpers.CaseAutomationTests._json_request({'old_path': str(self.old), **candidate})))
        self.assertFalse(get_folder_binding(self.get_db, 1)['available'])

    def test_late_manual_confirmation_cannot_override_reappeared_original(self):
        renamed = self.parent / '示例案件新名称'
        self.old.rename(renamed)
        with self.get_db() as conn:
            conn.execute('UPDATE case_manager_folder_bindings SET device_id=? WHERE case_id=1', (renamed.stat().st_dev + 1,))
        candidate = get_folder_binding(self.get_db, 1)['recovery']['candidates'][0]
        renamed.rename(self.old)
        routes = self.routes()
        confirm = routes[('POST', '/api/case-manager/cases/{case_id}/folder-binding/recover')]
        with self.assertRaises(HTTPException):
            asyncio.run(confirm(1, fixture_helpers.CaseAutomationTests._json_request({'old_path': str(self.old), **candidate})))
        self.assertEqual(get_folder_binding(self.get_db, 1)['real_path'], str(self.old))


@unittest.skipUnless(sys.platform in ('darwin', 'win32'), 'Requires local OS directory tracking')
class NativeFolderTrackingTests(unittest.TestCase):
    setUp = CaseFolderRecoveryTests.setUp
    tearDown = CaseFolderRecoveryTests.tearDown

    def _old_mac(self, case_id=1, path=None, *, birth=None, volume='old-volume'):
        if path is not None:
            with self.get_db() as conn:
                conn.execute("INSERT INTO case_manager_cases VALUES(?,'匿名案件')", (case_id,))
            bind_case_folder(self.get_db, case_id, str(path), path, path.stat())
        with self.get_db() as conn:
            data = json.loads(conn.execute("SELECT native_locator FROM case_manager_folder_bindings WHERE case_id=?",
                                           (case_id,)).fetchone()[0])
            data[1] = volume
            if birth is not None:
                data[3] = birth
            conn.execute("UPDATE case_manager_folder_bindings SET device_id=device_id+1,inode=inode+900000,"
                         "native_locator=?,status='replaced' WHERE case_id=?", (json.dumps(data), case_id))
            return dict(conn.execute("SELECT * FROM case_manager_folder_bindings WHERE case_id=?", (case_id,)).fetchone())

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS bookmarks')
    def test_migrated_home_restores_verified_originals_and_reissues_bookmarks(self):
        archived = store_case_file(self.get_db, 1, 'court_document', '文件.pdf', b'original')
        peer = self.parent / '另一案件'
        peer.mkdir()
        self._old_mac()
        second = self._old_mac(2, peer)
        other = self.parent / '不同来源'
        other.mkdir()
        self._old_mac(3, other, volume='unrelated')
        with patch.object(Path, 'home', return_value=self.root), patch(
                'backend.case_automation.find_candidates', side_effect=AssertionError('unexpected suggestions')):
            result = get_folder_binding(self.get_db, 2, required=True)
        self.assertEqual(result['real_path'], str(peer))
        self.assertEqual(result['updated_at'], second['updated_at'])
        self.assertIsNone(result['recovery'])
        self.assertNotIn('native_locator', result)
        self.assertEqual(list(peer.iterdir()), [])
        self.assertEqual(Path(archived['absolute_path']).read_bytes(), b'original')
        with self.get_db() as conn:
            self.assertEqual(list(map(tuple, conn.execute(
                'SELECT case_id,status FROM case_manager_folder_bindings ORDER BY case_id'))),
                [(1,'active'),(2,'active'),(3,'replaced')])
            self.assertEqual(conn.execute('SELECT count(*) FROM case_manager_folder_migrations').fetchone()[0], 2)
        new = peer.rename(self.root / '移到别处')
        self.assertEqual(get_folder_binding(self.get_db, 2, required=True)['real_path'], str(new))
        with self.get_db() as conn:
            self.assertEqual(conn.execute('SELECT case_id FROM case_manager_folder_migrations').fetchall()[0][0], 1)

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS bookmarks')
    def test_single_migrated_folder_needs_its_archive_and_rechecks_native_identity(self):
        archived = store_case_file(self.get_db, 1, 'court_document', '通知.pdf', b'content')
        file = Path(archived['absolute_path'])
        before = self._old_mac()
        with patch.object(Path, 'home', return_value=self.root):
            file.write_bytes(b'changed')
            self.assertFalse(get_folder_binding(self.get_db, 1)['available'])
            file.write_bytes(b'content')
            with patch('backend.case_folder_native.locate', return_value=self.parent):
                self.assertFalse(get_folder_binding(self.get_db, 1)['available'])
            with patch('backend.case_folder_native.matches', return_value=False):
                self.assertFalse(get_folder_binding(self.get_db, 1)['available'])
            result = get_folder_binding(self.get_db, 1, required=True)
        self.assertEqual(result['inode'], self.old.stat().st_ino)
        self.assertNotEqual(result['inode'], before['inode'])
        self.assertEqual(result['device_id'], self.old.stat().st_dev)
        self.assertEqual(result['real_path'], before['real_path'])
        self.assertEqual(result['updated_at'], before['updated_at'])
        self.assertTrue(get_folder_binding(self.get_db, 1)['available'])
        bind_case_folder(self.get_db, 1, str(self.old), self.old, self.old.stat())
        with self.get_db() as conn:
            self.assertFalse(conn.execute('SELECT 1 FROM case_manager_folder_migrations').fetchone())

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS bookmarks')
    def test_migration_declines_shared_root_wrong_birth_and_name_only_suggestions(self):
        (self.parent / '示例案件其他名称').mkdir()
        other = self.parent / '示例案件第二个名称'
        other.mkdir()
        self._old_mac()
        self._old_mac(2, self.old)
        self._old_mac(3, other, birth=1)
        with patch.object(Path, 'home', return_value=self.root):
            result = get_folder_binding(self.get_db, 1)
            self.assertFalse(result['available'])
            self.assertEqual(result['recovery']['candidates'], [])
            self.assertFalse(get_folder_binding(self.get_db, 3)['available'])

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS bookmarks')
    def test_migration_cannot_adopt_an_unrelated_volume_or_a_redirected_parent(self):
        store_case_file(self.get_db, 1, 'court_document', '通知.pdf', b'content')
        first = self._old_mac()
        self.assertFalse(recover_mac_home(self.get_db, first))  # temporary directory is outside home
        with patch.object(Path, 'home', return_value=self.root):
            # A bad UUID alone does not establish that this Mac changed.
            same = dict(first, device_id=self.old.stat().st_dev, inode=self.old.stat().st_ino)
            with self.get_db() as conn:
                conn.execute('UPDATE case_manager_folder_bindings SET device_id=?,inode=?',
                             (same['device_id'], same['inode']))
            self.assertFalse(get_folder_binding(self.get_db, 1)['available'])
            with self.get_db() as conn:
                conn.execute('UPDATE case_manager_folder_bindings SET device_id=?,inode=?',
                             (first['device_id'], first['inode']))
            target = self.parent.rename(self.root / '已改名')
            self.parent.symlink_to(target, target_is_directory=True)
            with patch('backend.case_folder_native.locate', return_value=self.old):
                self.assertFalse(get_folder_binding(self.get_db, 1)['available'])

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS bookmarks')
    def test_migration_rolls_back_group_if_another_binding_changed(self):
        peer = self.parent / '另一案件'
        peer.mkdir()
        first = self._old_mac()
        self._old_mac(2, peer)
        from backend import case_folder_migration as migration
        original = migration._archive_evidence
        def rebind(conn, candidate):
            if candidate.row['case_id'] == 2:
                with self.get_db() as other:
                    other.execute("UPDATE case_manager_folder_bindings SET native_locator=NULL WHERE case_id=2")
            return original(conn, candidate)
        with patch.object(Path, 'home', return_value=self.root), patch.object(
                migration, '_archive_evidence', side_effect=rebind):
            self.assertFalse(recover_mac_home(self.get_db, first))
        with self.get_db() as conn:
            self.assertEqual(dict(conn.execute('SELECT * FROM case_manager_folder_bindings WHERE case_id=1').fetchone()), first)
            self.assertFalse(conn.execute('SELECT 1 FROM case_manager_folder_migrations').fetchone())

    def test_upgrade_move_then_rename_parent_without_marker_or_sibling_scan(self):
        with self.get_db() as conn:
            conn.execute('UPDATE case_manager_folder_bindings SET native_locator=NULL')
        self.assertNotIn('native_locator', get_folder_binding(self.get_db, 1, required=True))
        self.assertEqual(list(self.old.iterdir()), [])
        archived = store_case_file(self.get_db, 1, 'court_document', '材料.pdf', b'original')
        relative = Path(archived['absolute_path']).relative_to(self.old)
        files = {p.relative_to(self.old) for p in self.old.rglob('*')}
        copy = self.parent / '示例案件原名称副本'
        shutil.copytree(self.old, copy)
        new = self.root / '另一位置' / '子目录' / '新名称'
        new.parent.mkdir(parents=True)
        self.old.rename(new)
        for target in (new, self.root / '第二次改名' / '子目录' / new.name):
            if target != new:
                new.parent.parent.rename(target.parent.parent)
            with patch('backend.case_automation.find_candidates', side_effect=AssertionError('unexpected scan')):
                result = get_folder_binding(self.get_db, 1, required=True)
            self.assertEqual(Path(result['real_path']), target)
            self.assertEqual(Path(result['recovery_notice']['new_path']), target)
            self.assertNotIn('native_locator', result)
            self.assertEqual({p.relative_to(target) for p in target.rglob('*')}, files)
            with self.get_db() as conn:
                actual = conn.execute('SELECT absolute_path FROM case_manager_files').fetchone()[0]
            self.assertEqual(Path(actual), target / relative)
            self.assertEqual(Path(actual).read_bytes(), b'original')

    def test_wrong_volume_birth_or_resolved_copy_cannot_redirect_binding(self):
        with self.get_db() as conn:
            locator = conn.execute('SELECT native_locator FROM case_manager_folder_bindings').fetchone()[0]
        self.assertTrue(locator)
        new = self.root / '移走'
        self.old.rename(new)
        copy = self.root / '副本'
        shutil.copytree(new, copy)
        with patch('backend.case_folder_native.locate', return_value=copy):
            self.assertFalse(get_folder_binding(self.get_db, 1)['available'])
        for index, wrong in ((1, 'other-volume'), (3, 1)):
            data = json.loads(locator)
            data[index] = wrong
            with self.get_db() as conn:
                conn.execute('UPDATE case_manager_folder_bindings SET native_locator=?', (json.dumps(data),))
            with patch('backend.case_folder_native.locate', return_value=new):
                result = get_folder_binding(self.get_db, 1)
            self.assertFalse(result['available'])
            self.assertEqual(result['real_path'], str(self.old))
            self.assertIsNone(result['recovery_notice'])

    def test_trash_and_occupied_original_do_not_rebind(self):
        for name in ('.Trash', '$Recycle.Bin'):
            trash = self.root / name
            trash.mkdir()
            target = self.old.rename(trash / self.old.name)
            self.assertFalse(get_folder_binding(self.get_db, 1)['available'])
            target.rename(self.old)
        self.old.rename(self.root / '原目录')
        self.old.mkdir()
        result = get_folder_binding(self.get_db, 1)
        self.assertEqual(result['status'], 'replaced')
        self.assertIsNone(result['recovery_notice'])

    def test_original_reappearing_during_native_lookup_cancels_recovery(self):
        new = self.old.rename(self.root / '已移动')
        def redirect(locator):
            self.old.mkdir()
            return new
        with patch('backend.case_folder_native.locate', side_effect=redirect):
            result = get_folder_binding(self.get_db, 1)
        self.assertFalse(result['available'])
        self.assertEqual(result['real_path'], str(self.old))
        self.assertIsNone(result['recovery_notice'])

    def test_manual_rebind_replaces_old_reference(self):
        second = self.root / '新选择'
        second.mkdir()
        bind_case_folder(self.get_db, 1, str(second), second, second.stat())
        self.old.rename(self.root / '旧绑定已移动')
        target = second.rename(self.parent / '新绑定已移动')
        self.assertEqual(Path(get_folder_binding(self.get_db, 1, required=True)['real_path']), target)


class JudicialPreservationRecoveryTests(unittest.TestCase):
    def test_automatic_recovery_updates_only_owned_judicial_references_before_renewal(self):
        from backend.matter_local_links import add_renewal_notices
        from tests.test_preservation_renewals import PreservationRenewalTests

        fixture = PreservationRenewalTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        old = fixture.folder
        new = old.with_name('已改名案件')
        archived = fixture.archive('查封裁定.txt', '示例市示例区人民法院\n查封裁定书'.encode())
        moved = new / archived.relative_to(old)
        first = fixture.add()
        second = fixture.add(asset_content='测试公司另一账户')
        manual = fixture.add(asset_content='手动绑定的财产', renewal_materials={'preservation_notice': str(archived)})
        other = fixture.add(asset_content='另案财产')
        with fixture.db() as conn:
            conn.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES (2,'另一案件','now','now')")
            conn.execute('UPDATE case_manager_preservations SET case_id=2 WHERE id=?', (other,))
            for item in (first, second, other):
                add_renewal_notices(conn, item, [archived])
        old.rename(new)
        # The first task to see a rename can be the scheduled renewal itself.
        asyncio.run(fixture.worker.scan())
        self.assertEqual(get_folder_binding(fixture.db, 1, required=True)['real_path'], str(new))
        with fixture.db() as conn:
            paths = dict(conn.execute('SELECT preservation_id,path FROM case_manager_matter_local_links'))
        self.assertEqual(paths, {first: str(moved), second: str(moved), manual: str(archived), other: str(archived)})
        self.assertEqual(fixture.worker.status(first)['renewal_status'], 'generated')
        self.assertEqual(fixture.worker.status(second)['renewal_status'], 'generated')
        self.assertEqual(len(list(new.glob('*.docx'))), 2)


if __name__ == '__main__':
    unittest.main()

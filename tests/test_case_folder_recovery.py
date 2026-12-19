import asyncio
import concurrent.futures
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from backend.case_automation import (bind_case_folder, ensure_case_automation_schema,
                                     get_folder_binding, register_case_automation_routes,
                                     store_case_file)
from backend.case_folder_recovery import consume_notice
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

        def get_db():
            conn = sqlite3.connect(self.database, timeout=10)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys=ON')
            return conn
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

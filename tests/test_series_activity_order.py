"""Series edits must affect top-level order before LIMIT and offline export."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.case_manager_fixture import case_manager_client
from tests import test_series_manager as series_fixture


class SeriesActivityOrderTests(unittest.TestCase):
    create_series = series_fixture.SeriesManagerTests.create_series

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.client, self.get_db = case_manager_client(Path(temporary.name) / 'series.db')
        self.addCleanup(self.client.close)
        with self.get_db() as db:
            db.execute("INSERT INTO case_manager_cases(title,created_at,updated_at) VALUES ('既有普通案件','2026-01-01','2026-01-01')")

    def old_records(self):
        series = self.create_series()
        with self.get_db() as db:
            db.execute('DELETE FROM case_manager_audit_logs')
            db.execute("UPDATE case_manager_cases SET updated_at='2026-01-01T09:00:00'")
            db.execute("UPDATE case_manager_cases SET updated_at='2026-02-01T09:00:00',pinned=1 WHERE id=1")
            db.execute("UPDATE case_manager_cases SET pinned=1 WHERE id=?",(series['id'],))
            db.commit()
        return series

    def test_each_edit_updates_child_and_parent_and_orders_within_pinned_group(self):
        series = self.old_records()
        child = series['children'][0]
        base = f"/api/case-manager/series/{series['id']}/children/{child['id']}"
        for path, body in [('/cell',{'field':'case_no','value':'示例案号'}),
                           ('/cell-format',{'field':'memo','format':{'align':'right'}}),
                           ('/cell',{'field':'memo','value':'新的匿名备忘'})]:
            with self.subTest(path=path, body=body):
                with patch('backend.series_manager._now',return_value='2026-03-01T10:30:00'):
                    result = self.client.patch(base+path,json=body)
                self.assertEqual(result.status_code,200,result.text)
                with self.get_db() as db:
                    stamps = [r[0] for r in db.execute('SELECT updated_at FROM case_manager_cases WHERE id IN (?,?)',(series['id'],child['id']))]
                self.assertEqual(stamps,['2026-03-01T10:30:00']*2)
                items = self.client.get('/api/case-manager/cases?limit=1').json()['items']
                self.assertEqual(items[0]['id'],series['id'])
                self.assertEqual(items[0]['updated_at'],'2026-03-01T10:30:00')
        with self.get_db() as db:
            db.execute('UPDATE case_manager_cases SET pinned=0 WHERE id=?',(series['id'],));db.commit()
        self.assertEqual(self.client.get('/api/case-manager/cases?limit=1').json()['items'][0]['id'],1)

    def test_historical_child_edits_and_audits_are_read_without_rewriting_records(self):
        series=self.old_records(); child=series['children'][0]
        with self.get_db() as db:
            db.execute("UPDATE case_manager_cases SET updated_at='2026-03-01T08:00:00' WHERE id=?",(child['id'],))
            db.commit()
        self.assertEqual(self.client.get('/api/case-manager/cases?limit=1').json()['items'][0]['updated_at'],'2026-03-01T08:00:00')
        with self.get_db() as db:
            db.execute("INSERT INTO case_manager_audit_logs(case_id,entity_type,action,created_at) VALUES (?,'series','updated','2026-03-02T08:00:00')",(child['id'],));db.commit()
        snapshot = self.client.get('/api/case-manager/offline-snapshot').json()
        self.assertEqual(snapshot['cases']['active'][0]['id'],series['id'])
        self.assertEqual(snapshot['cases']['active'][0]['updated_at'],'2026-03-02T08:00:00')
        self.assertEqual(self.client.get('/api/case-manager/cases?limit=1').json()['items'][0]['updated_at'],'2026-03-02T08:00:00')
        with self.get_db() as db:
            self.assertEqual(db.execute('SELECT updated_at FROM case_manager_cases WHERE id=?',(series['id'],)).fetchone()[0],'2026-01-01T09:00:00')

    def test_failed_edit_does_not_touch_case_or_parent(self):
        series=self.old_records();child=series['children'][0]
        result=self.client.patch(f"/api/case-manager/series/{series['id']}/children/{child['id']}/cell",json={'field':'nonexistent','value':'invalid'})
        self.assertEqual(result.status_code,400)
        with self.get_db() as db:
            self.assertEqual([r[0] for r in db.execute('SELECT updated_at FROM case_manager_cases WHERE id IN (?,?)',(series['id'],child['id']))],['2026-01-01T09:00:00']*2)

if __name__=='__main__':unittest.main()

"""Series edits must affect top-level order before LIMIT and offline export."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.database import connect_database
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

    def test_page_reminder_counts_include_parent_and_all_child_statuses(self):
        series = self.old_records()
        parent = series['id']
        first, second = [child['id'] for child in series['children']]
        with self.get_db() as db:
            db.execute("UPDATE case_manager_cases SET source_status='archived' WHERE id=?", (first,))
            db.execute("UPDATE case_manager_cases SET source_status='deleted' WHERE id=?", (second,))
            # A single series can span more than one SQL parameter batch.
            db.executemany(
                """INSERT INTO case_manager_cases(title,case_kind,parent_series_id,series_order,created_at,updated_at)
                   VALUES (?,'series_child',?,?,'2026-03-01','2026-03-01')""",
                [(f'匿名子案{i}', parent, i) for i in range(10, 510)],
            )
            last = db.execute("SELECT max(id) FROM case_manager_cases").fetchone()[0]
            for table, ids in [('hearings', [parent, first, first, last]), ('preservations', [second]), ('appeals', [1, 1])]:
                db.executemany(
                    f"""INSERT INTO case_manager_{table}(case_id,title,created_at,updated_at)
                        VALUES (?,'示例提醒','2026-03-01','2026-03-01')""", [(i,) for i in ids],
                )
        items = self.client.get('/api/case-manager/cases?limit=2').json()['items']
        self.assertEqual([(r['id'], r['hearing_count'], r['preservation_count'], r['appeal_count']) for r in items],
                         [(parent, 4, 1, 0), (1, 0, 0, 2)])
        self.assertEqual(self.client.get('/api/case-manager/cases?limit=1').json()['items'], items[:1])

    def test_ordinary_page_bounded_query_count(self):
        with self.get_db() as db:
            db.executemany("INSERT INTO case_manager_cases(title,created_at,updated_at) VALUES (?,'2026-01-01','2026-01-01')",
                           [(f'匿名案件{i}',) for i in range(60)])
        statements = []

        def traced_connect(*args, **kwargs):
            conn = connect_database(*args, **kwargs)
            conn.set_trace_callback(statements.append)
            return conn

        with patch('tests.case_manager_fixture.connect_database', side_effect=traced_connect):
            items = self.client.get('/api/case-manager/cases').json()['items']
        self.assertEqual(len(items), 61)
        self.assertTrue(all(item['hearing_count'] == item['preservation_count'] == item['appeal_count'] == 0 for item in items))
        self.assertLessEqual(sum(sql.lstrip().upper().startswith(('SELECT', 'WITH')) for sql in statements), 4)

    def test_all_field_search_matches_child_records_without_changing_parent_filters(self):
        series = self.old_records()
        parent = series['id']
        first, second = [child['id'] for child in series['children']]
        with self.get_db() as db:
            db.execute("UPDATE case_manager_cases SET source_status='archived',case_focus='节点争议' WHERE id=?", (first,))
            db.execute("UPDATE case_manager_cases SET source_status='deleted' WHERE id=?", (second,))
            db.executemany(
                """INSERT INTO case_manager_case_numbers(case_id,case_no,number_type,created_at,updated_at)
                   VALUES (?,?,?,'2026-01-01','2026-01-01')""",
                [(1, '（2026）示 甲1号', '普通案号类型'), (first, '(2026)示　乙2号', '子案号类型')],
            )
            db.executemany(
                """INSERT INTO case_manager_parties(case_id,name,created_at,updated_at)
                   VALUES (?,?,'2026-01-01','2026-01-01')""", [(1, '普通客户'), (second, '子案客户')],
            )
            db.execute("""INSERT INTO case_manager_claims(case_id,claim_text,created_at,updated_at)
                          VALUES (?,'补偿示例费用','2026-01-01','2026-01-01')""", (second,))

        def matches(query, field='all', status='active'):
            response = self.client.get('/api/case-manager/cases', params={'q': query, 'search_field': field, 'status': status})
            self.assertEqual(response.status_code, 200, response.text)
            return [item['id'] for item in response.json()['items']]

        for query in ('节点争', '子案客户', '补偿示例', '2026示乙2号', '(2026)示　乙2号'):
            with self.subTest(query=query):
                self.assertEqual(matches(query), [parent])
        self.assertEqual(matches('2026示甲1号'), [1])
        self.assertEqual(matches('普通案号类型'), [1])
        self.assertEqual(matches('子案号类型'), [])
        self.assertEqual(matches('客户', 'client'), [1])
        self.assertEqual(matches('子案客户', 'title'), [])
        with self.get_db() as db:
            db.execute("UPDATE case_manager_cases SET source_status='archived' WHERE id=?", (parent,))
            db.execute("UPDATE case_manager_cases SET case_kind='ordinary' WHERE id=?", (first,))
        # Legacy links without a child kind still expose related records, not child-specific fields.
        self.assertEqual(matches('2026示乙2号'), [])
        self.assertEqual(matches('2026示乙2号', status='archived'), [first, parent])
        self.assertEqual(matches('节点争', status='archived'), [])

if __name__=='__main__':unittest.main()

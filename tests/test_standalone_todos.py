"""Real reminder API/SQLite operations on an anonymous database, no desktop sync."""
import datetime
import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import case_calendar, platform_capabilities
from backend.migrations import _allow_standalone_todos
from tests.case_manager_fixture import case_manager_client
from tests.test_series_manager import BASE_SCHEMA


class TodoFixture:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='stella-ordinary-todos-')
        self.path = Path(self.tmp.name) / 'fixture.db'
        self.client, self.get_db = case_manager_client(self.path)
        with self.get_db() as db:
            db.execute("""INSERT INTO case_manager_cases(id,title,source_status,created_at,updated_at)
                          VALUES(1,'匿名案件','active','old','old')""")

    def close(self):
        self.client.close()
        self.tmp.cleanup()


class StandaloneTodoTests(unittest.TestCase):
    def setUp(self):
        self.fx = TodoFixture()
        self.client = self.fx.client
        self.body = {'case_id':'','title':'','todo_title':'提交匿名会议材料','remind_at':'2026-10-26T10:00','notes':'请核对签字页','recurrence':'weekly'}
    def tearDown(self):
        self.fx.close()
    def create(self, patch=None):
        r = self.client.post('/api/case-manager/todos', json={**self.body, **(patch or {})})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()['id']
    def test_unlinked_save_list_search_calendar_and_no_phantom_case(self):
        item_id = self.create()
        item = self.client.get('/api/case-manager/todos?q=会议').json()['items'][0]
        self.assertEqual(item['id'], item_id)
        self.assertIsNone(item['case_id'])
        self.assertEqual(item['title'], '')
        self.assertEqual(item['recurrence'], 'weekly')
        events = self.client.get('/api/case-manager/events?types=todo&start=2026-10-26&end=2026-11-03').json()['items']
        self.assertEqual([event['id'] for event in events], [item_id, item_id])

        bridge_path = self.fx.path.with_name('anonymous-calendar-bridge')
        payloads = []

        def calendar_bridge(args, **_):
            self.assertEqual(args[:2], [str(bridge_path), 'upsert'])
            payloads.append(json.loads(Path(args[2]).read_text(encoding='utf-8')))
            return subprocess.CompletedProcess(args, 0, stdout='{"ok":true,"identifier":"anonymous-event"}', stderr='')

        # The suite disables real calendar access. Only the fake bridge below
        # sees an enabled flag, without changing the process-wide environment.
        with patch.object(platform_capabilities, 'enabled', return_value=True), \
             patch.object(case_calendar, 'macos_helper', return_value=bridge_path), \
             patch.object(case_calendar, 'subprocess', SimpleNamespace(
                 run=calendar_bridge, TimeoutExpired=subprocess.TimeoutExpired)), \
             patch.object(case_calendar, 'os', SimpleNamespace(environ={'STELLA_DISABLE_CALENDAR_BRIDGE': '0'})):
            synced = self.client.post('/api/case-manager/calendar/sync')
        self.assertEqual(synced.status_code, 200, synced.text)
        self.assertEqual(synced.json()['synced'], 1)
        self.assertEqual(synced.json()['failed'], 0)
        self.assertEqual(len(payloads), 1)
        self.assertEqual(synced.json()['details'][0]['item_id'], item_id)
        self.assertEqual(payloads[0]['recurrence'], 'weekly')
        self.assertIn(self.body['todo_title'], payloads[0]['title'])
        with self.fx.get_db() as db:
            self.assertEqual(tuple(db.execute('SELECT item_type,item_id,calendar_uid FROM case_manager_calendar_sync').fetchone()),
                             ('todo', item_id, 'anonymous-event'))
            self.assertEqual(db.execute('SELECT count(*) FROM case_manager_cases').fetchone()[0], 1)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
    def test_associate_detach_edit_and_complete_without_case_ledger(self):
        item_id = self.create({'case_id':1, 'title':'任意显示文字'})
        self.assertEqual(self.client.get('/api/case-manager/todos').json()['items'][0]['title'], '匿名案件')
        r = self.client.put(f'/api/case-manager/todos/{item_id}', json={**self.body, 'notes':'修改后的备注'})
        self.assertEqual(r.status_code,200,r.text)
        new_id = r.json()['id']
        self.assertIsNone(self.client.get('/api/case-manager/todos').json()['items'][0]['case_id'])
        for _ in range(2):
            r = self.client.post(f'/api/case-manager/todos/{new_id}/complete', json={'completed_at':'2026-10-26'})
            self.assertEqual(r.status_code,200,r.text)
            self.assertIsNone(r.json()['ledger_id'])
        self.assertEqual(self.client.get('/api/case-manager/todos').json()['items'], [])
        events = self.client.get('/api/case-manager/events?types=todo&start=2026-10-26&end=2026-11-03')
        self.assertEqual(events.json()['items'], [])
        with patch.object(case_calendar.subprocess, 'run', side_effect=AssertionError('unexpected desktop sync')) as bridge:
            synced = self.client.post('/api/case-manager/calendar/sync')
        self.assertEqual(synced.status_code, 200, synced.text)
        self.assertEqual(synced.json()['details'], [])
        bridge.assert_not_called()
    def test_invalid_case_and_empty_task_are_rejected_without_new_case(self):
        for patch in ({'case_id':999}, {'todo_title':''}, {'case_id':'invalid'}):
            r = self.client.post('/api/case-manager/todos', json={**self.body, **patch})
            self.assertEqual(r.status_code,400,r.text)
        self.create({'title':'AI提取的文字不应创建案件'})
        with self.fx.get_db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM case_manager_cases').fetchone()[0], 1)
    def test_record_todo_edit_keeps_identity_and_does_not_merge(self):
        with self.fx.get_db() as db:
            db.execute("""INSERT INTO case_manager_todos(case_id,title,todo_title,remind_at,recurrence,notes,status,created_at,updated_at,source_key)
                VALUES(1,'匿名案件','相同标题','','','原文','pending','old','old','case-record-todo:ledger:1')""")
            record_id = db.execute('SELECT last_insert_rowid()').fetchone()[0]
            db.commit()
        ordinary_id = self.create({'case_id':1,'todo_title':'相同标题','remind_at':'','recurrence':''})
        self.assertNotEqual(record_id, ordinary_id)
        response = self.client.put(f'/api/case-manager/todos/{record_id}', json={**self.body,'case_id':1,'todo_title':'相同标题','remind_at':'','recurrence':'','notes':'修改备注'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['id'], record_id)
        with self.fx.get_db() as db:
            item = db.execute('SELECT source_key,notes FROM case_manager_todos WHERE id=?',(record_id,)).fetchone()
            self.assertEqual(tuple(item), ('case-record-todo:ledger:1','修改备注'))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM case_manager_todos').fetchone()[0],2)
    def test_case_linked_completion_keeps_ledger_behavior(self):
        item_id = self.create({'case_id':1})
        for _ in range(2):
            r = self.client.post(f'/api/case-manager/todos/{item_id}/complete',json={'completed_at':'2026-10-26'})
            self.assertEqual(r.status_code,200,r.text)
            self.assertIsNotNone(r.json()['ledger_id'])
        with self.fx.get_db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM research_case_ledgers').fetchone()[0],1)

    def test_home_reminder_cache_includes_ordinary_todos(self):
        from backend import main

        with patch.object(main, 'get_db', self.fx.get_db):
            before = main._home_reminder_local_signature()
            today = datetime.date.today().isoformat()
            item_id = self.create({'remind_at': today+'T10:00'})
            self.assertNotEqual(before, main._home_reminder_local_signature())
            with self.fx.get_db() as db:
                row = db.execute('SELECT id,title,todo_title AS reminder_type,remind_at,notes FROM case_manager_todos WHERE id=?',(item_id,)).fetchone()
                self.assertEqual(main._home_reminder_item(row,'todos','remind_at','待办','notes')['title'], self.body['todo_title'])

    def test_empty_migration_retains_deleted_id_high_water(self):
        db = sqlite3.connect(':memory:')
        db.executescript(BASE_SCHEMA)
        db.execute("INSERT INTO case_manager_todos(id,case_id,title,created_at,updated_at) VALUES(99,1,'匿名','old','old')")
        db.execute('DELETE FROM case_manager_todos')
        _allow_standalone_todos(db)
        new = db.execute("INSERT INTO case_manager_todos(case_id,title,created_at,updated_at) VALUES(NULL,'','now','now')").lastrowid
        self.assertGreater(new,99)
        db.close()

    def test_migration_preserves_existing_rows_shortcuts_indexes_and_sequence(self):
        from backend.matter_local_links import add_schema
        db = sqlite3.connect(':memory:')
        db.executescript(BASE_SCHEMA)
        db.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES(1,'匿名案件','old','old')")
        db.execute("INSERT INTO case_manager_todos(id,case_id,title,todo_title,created_at,updated_at) VALUES(41,1,'匿名案件','旧待办','old','old')")
        db.execute("INSERT INTO case_manager_todos(id,case_id,title,created_at,updated_at) VALUES(99,1,'匿名案件','old','old')")
        db.execute('DELETE FROM case_manager_todos WHERE id=99')
        add_schema(db)
        db.execute("INSERT INTO case_manager_matter_local_links(todo_id,path,name,kind) VALUES(41,'/anonymous/file.txt','file.txt','file')")
        db.execute('CREATE INDEX custom_todo_index ON case_manager_todos(todo_title)')
        before = db.execute('SELECT * FROM case_manager_todos').fetchall()
        _allow_standalone_todos(db)
        self.assertEqual(db.execute('SELECT * FROM case_manager_todos').fetchall(), before)
        self.assertEqual(db.execute('SELECT todo_id FROM case_manager_matter_local_links').fetchone()[0],41)
        self.assertIsNotNone(db.execute("SELECT name FROM sqlite_master WHERE name='custom_todo_index'").fetchone())
        self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
        new = db.execute("INSERT INTO case_manager_todos(case_id,title,created_at,updated_at) VALUES(NULL,'','now','now')").lastrowid
        self.assertGreater(new,99)
        _allow_standalone_todos(db)
        db.commit()
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('DELETE FROM case_manager_cases WHERE id=1')
        self.assertEqual(db.execute('SELECT id FROM case_manager_todos').fetchall(),[(new,)])
        self.assertEqual(db.execute('SELECT * FROM case_manager_matter_local_links').fetchall(),[])
        db.close()

    def test_unlinked_delete_and_repeated_save(self):
        item_id = self.create()
        self.assertEqual(self.create(),item_id)
        r = self.client.delete(f'/api/case-manager/todos/{item_id}')
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.get('/api/case-manager/todos').json()['items'],[])


if __name__ == '__main__':
    unittest.main()

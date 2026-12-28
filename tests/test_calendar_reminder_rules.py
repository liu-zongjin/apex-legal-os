"""Exercise calendar routes with anonymous SQLite and a fake native process."""
import datetime as dt
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import case_calendar, platform_capabilities
from backend.migrations import _add_todo_calendar_rules, migrate_database
from tests.case_manager_fixture import case_manager_client

ROOT = Path(__file__).resolve().parents[1]


class CalendarReminderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'calendar.db'
        # Start with the legacy schema to exercise migration compatibility.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('''CREATE TABLE case_manager_calendar_settings (
                id INTEGER PRIMARY KEY, enabled INTEGER, calendar_name TEXT,
                hearing_reminder_days TEXT, hearing_reminder_time TEXT,
                preservation_reminder_days TEXT, preservation_reminder_time TEXT,
                appeal_reminder_days TEXT, appeal_reminder_time TEXT, updated_at TEXT)''')
            db.execute("INSERT INTO case_manager_calendar_settings VALUES(1,0,'匿名-iCloud','[5]','08:00','[15]','10:00','[10]','11:00','old')")
            db.commit()
        migrate_database(self.path, Path(self.tmp.name) / 'backups')
        self.client, self.get_db = case_manager_client(self.path)
        self.addCleanup(self.client.close)

        self.bridge_path = self.path.with_name('anonymous-calendar-bridge')
        self.bridge_payloads = []
        self.commands = []
        self.fail_eventkit = False
        for override in (
            patch.dict(os.environ, STELLA_DISABLE_CALENDAR_BRIDGE="0"),
            patch.object(platform_capabilities, 'enabled', return_value=True),
            patch.object(case_calendar, 'macos_helper', return_value=self.bridge_path),
            patch.object(case_calendar, 'subprocess', SimpleNamespace(
                run=self.calendar_process, TimeoutExpired=subprocess.TimeoutExpired,
            )),
        ):
            override.start()
            self.addCleanup(override.stop)

        self.start = (dt.datetime.now() + dt.timedelta(days=40)).replace(hour=14, minute=25, second=0, microsecond=0)
        self.create('todos', todo_title='匿名待办', remind_at=self.start.isoformat(), recurrence='weekly')

    def calendar_process(self, args, **_):
        self.commands.append(args[1])
        self.assertEqual(args[0], str(self.bridge_path))
        if self.fail_eventkit:
            return subprocess.CompletedProcess(args, 1, '{"ok":false,"error":"anonymous denial"}', '')
        if args[1] == 'list':
            return subprocess.CompletedProcess(args, 0, json.dumps({
                'ok': True, 'calendars': [{'title': '匿名-iCloud', 'sourceTitle': 'iCloud', 'sourceType': 'calDAV'}],
            }), '')
        if args[1] == 'delete':
            return subprocess.CompletedProcess(args, 0, '{"ok":true}', '')
        self.assertEqual(args[1], 'upsert')
        self.bridge_payloads.append(json.loads(Path(args[2]).read_text(encoding='utf-8')))
        return subprocess.CompletedProcess(args, 0, '{"ok":true,"identifier":"anonymous-event"}', '')

    def create(self, plural, **body):
        response = self.client.post(f'/api/case-manager/{plural}', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['id']

    def calendar_settings(self):
        response = self.client.get('/api/case-manager/calendar/calendars')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['settings']

    def sync(self):
        self.bridge_payloads.clear()
        response = self.client.post('/api/case-manager/calendar/sync')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['failed'], 0, response.text)
        return response.json()['details']

    def test_upgrade_preserves_old_rules_and_has_backup(self):
        settings = self.calendar_settings()
        self.assertEqual(settings['todo_reminder_days'], '[0]')
        self.assertEqual(settings['todo_reminder_time'], '')
        self.assertEqual(settings['hearing_reminder_time'], '08:00')
        self.assertEqual(settings['preservation_reminder_days'], '[15]')
        self.assertEqual(len(list((Path(self.tmp.name) / 'backups').glob('*.db'))), 1)
        with self.get_db() as db:
            _add_todo_calendar_rules(db)
        self.assertEqual(migrate_database(self.path), [])

    def save(self, **patch):
        settings = self.calendar_settings()
        result = self.client.post('/api/case-manager/calendar/settings', json={**settings, **patch})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()['settings']

    def test_defaults_preserve_original_time_and_recurrence(self):
        self.sync()
        spec = self.bridge_payloads[0]
        self.assertEqual(spec['alarms'], [self.start.isoformat()])
        self.assertEqual(spec['start'], self.start.isoformat())
        self.assertEqual(spec['recurrence'], 'weekly')
        with self.get_db() as db:
            db.execute('DELETE FROM case_manager_calendar_settings')
        self.assertEqual(self.calendar_settings()['todo_reminder_time'], '')
        self.sync()
        self.assertEqual(self.bridge_payloads[0]['alarms'], [self.start.isoformat()])

    def test_save_reload_custom_rules_and_calendar_alarm_output(self):
        saved = self.save(todo_reminder_days='7，3,0,3,-1,400', todo_reminder_time='08:45')
        self.assertEqual(json.loads(saved['todo_reminder_days']), [7, 3, 0])
        self.assertEqual(saved['todo_reminder_time'], '08:45')
        self.sync()
        spec = self.bridge_payloads[0]
        expected = [(self.start - dt.timedelta(days=d)).replace(hour=8, minute=45).isoformat() for d in [7, 3, 0]]
        self.assertEqual(spec['alarms'], expected)
        self.assertEqual(spec['start'], self.start.isoformat())

    def test_background_list_update_delete_and_denial(self):
        self.commands.clear()
        data = self.client.get('/api/case-manager/calendar/calendars').json()
        self.assertEqual(data['calendars'], ['匿名-iCloud'])
        self.assertEqual(data['calendar_details'][0]['sourceTitle'], 'iCloud')
        self.assertTrue(data['icloud_verified'])
        self.assertEqual(self.sync()[0]['method'], 'EventKit')
        self.assertEqual(self.bridge_payloads[0]['existingIdentifier'], 'anonymous-event')
        self.assertEqual(self.commands, ['list', 'upsert'])
        self.fail_eventkit = True
        self.assertIn('anonymous denial', self.client.get('/api/case-manager/calendar/calendars').json()['error'])
        self.assertEqual(self.client.post('/api/case-manager/calendar/sync').json()['failed'], 1)
        calendar = case_calendar.CaseCalendar(self.get_db)
        calendar.delete_calendar_sync_record('todo', 1)
        with self.get_db() as db:
            row = db.execute('SELECT status,calendar_uid FROM case_manager_calendar_sync').fetchone()
            self.assertEqual(tuple(row), ('failed', 'anonymous-event'))
        self.fail_eventkit = False
        calendar.delete_calendar_sync_record('todo', 1)
        self.assertEqual(self.commands, ['list', 'upsert', 'list', 'upsert', 'delete', 'delete'])
        with self.get_db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM case_manager_calendar_sync').fetchone()[0], 0)

    def test_disabled_bridge_never_starts_a_process(self):
        self.commands.clear()
        with patch.dict(os.environ, STELLA_DISABLE_CALENDAR_BRIDGE='1'):
            self.assertIn('error', self.client.get('/api/case-manager/calendar/calendars').json())
            self.assertEqual(self.client.post('/api/case-manager/calendar/sync').json()['failed'], 1)
        self.assertEqual(self.commands, [])

    def test_empty_time_reset_and_old_clients_preserve_todo_rule(self):
        saved = self.save(todo_reminder_days='3,0', todo_reminder_time='08:45')
        old_body = {k: v for k, v in saved.items() if not k.startswith('todo_')}
        self.assertEqual(self.client.post('/api/case-manager/calendar/settings', json=old_body).json()['settings']['todo_reminder_time'], '08:45')
        self.save(todo_reminder_time='')
        self.sync()
        self.assertEqual(self.bridge_payloads[0]['alarms'], [(self.start - dt.timedelta(days=3)).isoformat(), self.start.isoformat()])

    def test_expired_alarms_filtered_and_other_types_unchanged(self):
        self.save(todo_reminder_days='365,0', todo_reminder_time='')
        undated_id = self.create('todos', todo_title='无日期待办')
        with self.get_db() as db:
            db.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES(1,'匿名案件','old','old')")
        self.create('hearings', case_id=1, title='匿名案件', reminder_type='开庭', hearing_at=self.start.isoformat())
        details = self.sync()
        self.assertEqual([detail['item_type'] for detail in details], ['todo', 'hearing'])
        self.assertNotEqual(details[0]['item_id'], undated_id)
        todo, hearing = self.bridge_payloads
        self.assertEqual(todo['alarms'], [self.start.isoformat()])
        self.assertEqual(hearing['alarms'], [(self.start - dt.timedelta(days=5)).replace(hour=8, minute=0).isoformat()])

    def test_single_day_setting_is_not_replaced_by_default(self):
        saved = self.save(todo_reminder_days='3')
        self.assertEqual(json.loads(saved['todo_reminder_days']), [3])
        self.sync()
        self.assertEqual(self.bridge_payloads[0]['alarms'], [(self.start - dt.timedelta(days=3)).isoformat()])

    def test_pending_judgment_calendar_event_has_only_same_day_alarm(self):
        from backend.judicial_messages import judgment_deadline_fields

        with self.get_db() as db:
            db.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES(1,'匿名案件','old','old')")
        fields = judgment_deadline_fields('first', recorded_start=None, received_at=self.start.date())
        self.create('appeals', case_id=1, title='匿名案件', appeal_type='上诉', **fields)
        self.sync()
        pending = next(row for row in self.bridge_payloads if row['title'] == '待核送达日：匿名案件')
        review_at = self.start.replace(hour=11, minute=0).isoformat()
        self.assertEqual((pending['start'], pending['alarms']), (review_at, [review_at]))

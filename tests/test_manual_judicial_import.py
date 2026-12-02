import asyncio
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from backend import judicial_messages as jm
from tests import test_judicial_messages as existing_tests


class Request:
    def __init__(self, data):
        self.data = data
        self.headers = {'content-type': 'application/json'}
        self.query_params = {}
    async def json(self): return self.data
    async def form(self): return self.data


class Upload:
    def __init__(self, name, data): self.filename, self.data = name, data
    async def read(self, size): return self.data[:size]
    async def close(self): pass


class ManualImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        path = Path(self.temp.name) / 'anonymous.db'
        connections=[]
        self.addCleanup(lambda: [conn.close() for conn in connections])
        def db():
            conn = sqlite3.connect(path)
            connections.append(conn)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys=ON')
            return conn
        self.db = db
        with db() as conn:
            conn.executescript('''
              CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT,case_type TEXT,current_stage TEXT,source_status TEXT);
              CREATE TABLE case_manager_case_numbers(case_id INTEGER,case_no TEXT,court TEXT);
              CREATE TABLE case_manager_parties(case_id INTEGER,name TEXT);
              CREATE TABLE case_manager_files(id INTEGER PRIMARY KEY,relative_path TEXT,absolute_path TEXT);
              CREATE TABLE case_manager_hearings(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,case_id INTEGER,title TEXT,reminder_type TEXT,hearing_at TEXT,
                  location TEXT,case_no TEXT,court TEXT,court_contact TEXT,party_contact TEXT,notes TEXT,
                  created_at TEXT,updated_at TEXT,source_key TEXT UNIQUE
              );
              INSERT INTO case_manager_cases VALUES(1,'示例合同纠纷','民事','一审','active');
              INSERT INTO case_manager_case_numbers VALUES(1,'（2026）粤0101民初123号','示例法院');
            ''')
        jm._ensure_schema(db)
        with db() as conn:
            conn.execute('UPDATE case_manager_message_settings SET ai_enabled=0')
        app = existing_tests.JudicialMessageStorageTests._route_app()
        self.sync_hearing = Mock()
        self.sync_calendar = Mock()
        with patch.object(jm, 'JUDICIAL_STAGING_DIR', Path(self.temp.name) / 'downloads'):
            jm.register_judicial_message_routes(app, db, {
                'sync_hearing_to_case_ledger': self.sync_hearing,
                'auto_sync_if_enabled': self.sync_calendar,
                'add_audit_log': Mock(),
            })
        self.preview = app.routes[('POST','/api/case-manager/judicial-messages/import-preview')]
        self.commit = app.routes[('POST','/api/case-manager/judicial-messages/import')]
        self.detail = app.routes[('GET', '/api/case-manager/judicial-messages/{message_id}')]
        self.confirm = app.routes[('POST', '/api/case-manager/judicial-messages/{message_id}/confirm')]

    def count(self):
        with self.db() as conn:
            return conn.execute('SELECT count(*) FROM case_manager_judicial_messages').fetchone()[0]

    def test_preview_never_writes_and_utf8_text_is_editable(self):
        result = asyncio.run(self.preview(Request({'file':Upload('短信.txt','请核对送达材料'.encode())})))
        self.assertEqual(result['text'],'请核对送达材料')
        self.assertTrue(result['requires_confirmation'])
        self.assertEqual(self.count(),0)

    def test_import_keeps_case_suggestion_but_does_not_automatically_write_outputs(self):
        body = {'confirmed':True,'text':'【示例法院】（2026）粤0101民初123号定于2026年11月2日9时开庭。'}
        result = asyncio.run(self.commit(Request(body)))
        with self.db() as conn:
            row = conn.execute('SELECT * FROM case_manager_judicial_messages').fetchone()
            self.assertEqual(row['suggested_case_id'],1)
            self.assertEqual(row['workflow_status'],'suggested')
            self.assertIsNone(row['matched_case_id'])
            self.assertEqual(row['received_at'],'')
            self.assertEqual(conn.execute('SELECT count(*) FROM case_manager_message_links').fetchone()[0],0)
        duplicate = asyncio.run(self.commit(Request(body)))
        self.assertTrue(duplicate['duplicate'])
        self.assertEqual(result['id'], duplicate['id'])
        self.assertEqual(self.count(),1)

    def test_confirmation_and_received_time_are_required_to_be_valid(self):
        for data in ({'text':'通知'}, {'text':'通知','confirmed':True,'received_at':'昨天'}):
            with self.assertRaises(jm.HTTPException):
                asyncio.run(self.commit(Request(data)))
        self.assertEqual(self.count(),0)

    def test_unknown_received_date_does_not_invent_an_event_year(self):
        asyncio.run(self.commit(Request({'confirmed':True,'text':'【示例法院】11月2日9时开庭。'})))
        with self.db() as conn:
            row=conn.execute('SELECT extracted_json FROM case_manager_judicial_messages').fetchone()
        self.assertEqual(json.loads(row[0])['event_at'],'')

    def test_legacy_confirmed_reschedule_can_create_and_correct_a_hearing(self):
        raw_body = (
            '【示例仲裁委员会】本案原定于2026年12月2日09时30分开庭，'
            '现因故变更为2026年12月15日 14时30分在第六仲裁庭开庭。'
        )
        old_fields = json.dumps({'category': '变更/取消', 'event_type': '开庭', 'event_at': '2026-12-02 09:30'})
        with self.db() as conn:
            conn.execute(
                '''INSERT INTO case_manager_judicial_messages (
                   id,fingerprint,received_at,raw_body,category,extracted_json,matched_case_id,
                   workflow_status,decision_mode,created_at,updated_at
                   ) VALUES (1,'legacy-reschedule','2026-11-24',?,'变更/取消',?,1,'confirmed','manual','old','old')''',
                (raw_body, old_fields),
            )
            conn.execute(
                '''INSERT INTO case_manager_message_links
                   (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                   VALUES (1,1,'ledger',1,'manual','old','old')'''
            )

        detail = self.detail(1)
        self.assertEqual(detail['workflow_status'], 'confirmed')
        self.assertEqual(detail['extracted']['event_at'], '2026-12-15 14:30')
        self.assertIn('hearing', detail['default_destinations'])
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM case_manager_hearings').fetchone()[0], 0)

        payload = {
            'case_id': 1, 'category': detail['category'], 'destinations': detail['default_destinations'],
            'fields': {'event_at': '2026-12-15T14:45'},
        }
        result = asyncio.run(self.confirm(1, Request(payload)))['message']
        hearing_id = next(link['target_id'] for link in result['links'] if link['target_type'] == 'hearing')
        self.assertEqual(result['extracted']['event_at'], '2026-12-15 14:45')
        payload['fields']['event_at'] = '2026-12-15T15:20'
        for _ in range(2):
            asyncio.run(self.confirm(1, Request(payload)))

        with self.db() as conn:
            reminders = conn.execute('SELECT id,hearing_at FROM case_manager_hearings').fetchall()
            self.assertEqual([tuple(row) for row in reminders], [(hearing_id, '2026-12-15 15:20')])
            self.assertEqual(conn.execute('SELECT count(*) FROM case_manager_message_links').fetchone()[0], 2)
        self.assertEqual(self.sync_hearing.call_count, 2)
        self.sync_calendar.assert_called_with('hearing', hearing_id, force=False)

        payload['fields']['event_at'] = '2026-12-02T09:30'
        asyncio.run(self.confirm(1, Request(payload)))
        self.assertEqual(self.detail(1)['extracted']['event_at'], '2026-12-02 09:30')
        with self.db() as conn:
            conn.execute('DELETE FROM case_manager_hearings WHERE id=?', (hearing_id,))
        self.assertEqual(self.detail(1)['extracted']['event_at'], '2026-12-15 14:30')
        payload['fields']['event_at'] = '2026-12-15T15:20'
        result = asyncio.run(self.confirm(1, Request(payload)))['message']
        replacement = next(link['target_id'] for link in result['links'] if link['target_type'] == 'hearing')
        self.assertNotEqual(replacement, hearing_id)

    def test_unscheduled_cancellation_does_not_default_to_a_hearing(self):
        body = {'confirmed': True, 'text': '【示例法院】原定2026年12月2日09时30分开庭取消，另行通知。'}
        imported = asyncio.run(self.commit(Request(body)))
        detail = self.detail(imported['id'])
        self.assertEqual(detail['extracted']['event_at'], '')
        self.assertEqual(detail['default_destinations'], ['ledger'])

    def test_screenshot_ocr_stays_a_preview(self):
        from PIL import Image
        image = BytesIO()
        Image.new('RGB',(50,50),'white').save(image, format='PNG')
        with patch('backend.court_directory.ocr_image_bytes',return_value='请核对 OCR 文字'):
            result = asyncio.run(self.preview(Request({'file':Upload('短信.png',image.getvalue())})))
        self.assertEqual(result['source'],'manual-image')
        self.assertEqual(self.count(),0)

    def test_unrecognized_and_oversized_uploads_are_rejected_without_writes(self):
        for file in (Upload('短信.exe',b'not text'),Upload('短信.txt',b'a'*(8*1024*1024+1))):
            with self.assertRaises(jm.HTTPException):
                asyncio.run(self.preview(Request({'file':file})))
        self.assertEqual(self.count(),0)


if __name__ == '__main__': unittest.main()

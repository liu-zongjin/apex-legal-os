"""Exercise reminder saves against anonymous SQLite records through real routes."""
import asyncio
import datetime as dt
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

import httpx

from backend import case_calendar
from backend.case_manager_values import norm
from tests.case_manager_fixture import case_manager_client


KINDS = {
    'todo': ('todos', {'todo_title': '核对材料', 'remind_at': '2026-11-20T09:00', 'recurrence': 'weekly'}, 'remind_at'),
    'hearing': ('hearings', {'reminder_type': '开庭', 'hearing_at': '2026-11-20T09:00', 'location': '第一法庭'}, 'hearing_at'),
    'preservation': ('preservations', {'preservation_type': '冻结', 'asset_content': '匿名资产', 'start_at': '2026-11-01', 'deadline_at': '2026-11-20', 'period_years': 1}, 'deadline_at'),
    'appeal': ('appeals', {'appeal_type': '上诉', 'start_at': '2026-11-01', 'deadline_at': '2026-11-20', 'period_days': 15}, 'deadline_at'),
}


class ReminderEditIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='stella-reminder-edits-')
        self.addCleanup(temporary.cleanup)
        self.client, self.get_db = case_manager_client(Path(temporary.name) / 'fixture.db')
        self.addCleanup(self.client.close)
        with self.get_db() as db:
            db.execute("""INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES
                          (1,'匿名案件','old','old'), (2,'另一匿名案件','old','old')""")

    def body(self, kind):
        return {'case_id': 1, 'title': '匿名案件', 'notes': '原始备注', **KINDS[kind][1]}

    def create(self, kind, body):
        response = self.client.post(f'/api/case-manager/{KINDS[kind][0]}', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['id']

    def rows(self, kind):
        with self.get_db() as db:
            return [dict(row) for row in db.execute(f'SELECT * FROM case_manager_{KINDS[kind][0]} ORDER BY id')]

    def test_date_edits_keep_identity_source_and_hearing_ledger(self):
        for kind, (plural, _, date_field) in KINDS.items():
            with self.subTest(kind=kind):
                body = self.body(kind)
                item_id = self.create(kind, body)
                before = self.rows(kind)[0]
                response = self.client.put(f'/api/case-manager/{plural}/{item_id}', json={**body, date_field: '2026-11-25T10:00'})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['id'], item_id)
                after = self.rows(kind)[0]
                self.assertEqual((after['source_key'], after['created_at']), (before['source_key'], before['created_at']))
                if kind == 'hearing':
                    with self.get_db() as db:
                        ledgers = db.execute('SELECT source_id,happened_at FROM research_case_ledgers').fetchall()
                        self.assertEqual(len(ledgers), 1)
                        self.assertEqual(ledgers[0]['source_id'], item_id)
                        self.assertIn('2026-11-25', ledgers[0]['happened_at'])

    def test_clear_notes_and_contacts_replaces_old_text(self):
        for kind, (plural, _, _) in KINDS.items():
            with self.subTest(kind=kind):
                body = {**self.body(kind), 'court_contact': '原联系人', 'party_contact': '原当事人联系人'}
                item_id = self.create(kind, body)
                response = self.client.put(f'/api/case-manager/{plural}/{item_id}', json={**body, 'notes': '', 'court_contact': '', 'party_contact': ''})
                self.assertEqual(response.status_code, 200, response.text)
                row = self.rows(kind)[0]
                self.assertEqual(row['notes'], '')
                if kind in ('hearing', 'appeal'):
                    self.assertEqual(row['court_contact'], '')
                    self.assertEqual(row['party_contact'], '')

    def test_preservation_batch_rolls_back_records_and_audit_then_retries(self):
        first = self.body('preservation')
        item_id = self.create('preservation', first)
        original_rows = self.rows('preservation')

        def audit_count():
            with self.get_db() as db:
                return db.execute("SELECT count(*) FROM case_manager_audit_logs WHERE entity_type='preservation'").fetchone()[0]

        original_audit_count = audit_count()
        edited = {**first, 'notes': '修改现有保全'}
        added = {**first, 'asset_content': '另一匿名资产'}
        path = '/api/case-manager/preservations/batch'
        with patch.object(case_calendar.CaseCalendar, 'auto_sync_if_enabled') as sync:
            response = self.client.post(path, json={'item_id': item_id, 'items': [
                edited, {**added, 'renewal_court': '法院\n分行'},
            ]})
            self.assertEqual(response.status_code, 400, response.text)
            self.assertIn('第2组', response.json()['detail'])
            self.assertEqual(self.rows('preservation'), original_rows)
            self.assertEqual(audit_count(), original_audit_count)
            sync.assert_not_called()

            request = {'item_id': item_id, 'items': [edited, added]}
            response = self.client.post(path, json=request)
            self.assertEqual(response.status_code, 200, response.text)
            kept, created = response.json()['ids']
            self.assertEqual(kept, item_id)
            self.assertNotEqual(created, item_id)
            self.assertEqual(self.rows('preservation')[0]['notes'], edited['notes'])
            self.assertEqual(audit_count(), original_audit_count + 2)
            self.assertEqual([call.args[1] for call in sync.call_args_list], [kept, created])

            replay = self.client.post(path, json=request)
            self.assertEqual(replay.json()['ids'], [kept, created])
            self.assertEqual(len(self.rows('preservation')), 2)
            self.assertEqual(audit_count(), original_audit_count + 2)

    def test_preservation_batch_audits_final_merged_record_once(self):
        first = self.body('preservation')
        item_id = self.create('preservation', first)
        moved = {**first, 'case_id': 2, 'title': '另一匿名案件'}
        request = {'item_id': item_id, 'items': [
            {**moved, 'notes': '第一组备注'}, {**moved, 'notes': '第二组备注'},
        ]}
        path = '/api/case-manager/preservations/batch'

        def audit():
            with self.get_db() as db:
                return [dict(row) for row in db.execute("""SELECT case_id,action,changes_json
                    FROM case_manager_audit_logs WHERE entity_type='preservation' AND entity_id=? ORDER BY id""", (item_id,))]

        with patch.object(case_calendar.CaseCalendar, 'auto_sync_if_enabled'):
            response = self.client.post(path, json=request)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['ids'], [item_id, item_id])
            row, = self.rows('preservation')
            self.assertEqual(row['notes'], '第一组备注\n第二组备注')

            saved_audit = audit()
            self.assertEqual([(entry['case_id'], entry['action']) for entry in saved_audit], [
                (1, 'created'), (1, 'deleted'), (2, 'created'),
            ])
            changes = json.loads(saved_audit[-1]['changes_json'])
            notes = next(change for change in changes if change['field'] == 'notes')
            self.assertEqual(notes['after'], row['notes'])

            replay = self.client.post(path, json=request)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json()['ids'], [item_id, item_id])
            self.assertEqual(self.rows('preservation')[0]['notes'], row['notes'])
            self.assertEqual(audit(), saved_audit)

    def test_preservation_batch_leaves_other_requests_responsive_and_orders_calendar_syncs(self):
        deadline = (dt.date.today() + dt.timedelta(days=60)).isoformat()
        original = {**self.body('preservation'), 'deadline_at': deadline}
        item_id = self.create('preservation', original)
        with self.get_db() as db:
            db.execute('UPDATE case_manager_calendar_settings SET enabled=1 WHERE id=1')

        async def request_during_calendar_sync():
            loop = asyncio.get_running_loop()
            first_bridge = asyncio.Event()
            second_bridge = asyncio.Event()
            manual_sync_started = asyncio.Event()
            release_bridge = Event()
            previous_identifiers = []
            calendar_sync = case_calendar.CaseCalendar.sync_calendar_item

            def observe_calendar_sync(calendar, item_type, current_id, calendar_name=None):
                if first_bridge.is_set():
                    loop.call_soon_threadsafe(manual_sync_started.set)
                return calendar_sync(calendar, item_type, current_id, calendar_name)

            def mock_bridge(command, *, payload):
                previous_identifiers.append(payload['existingIdentifier'])
                number = len(previous_identifiers)
                if number == 1:
                    loop.call_soon_threadsafe(first_bridge.set)
                    release_bridge.wait(timeout=5)
                else:
                    loop.call_soon_threadsafe(second_bridge.set)
                return {'identifier': f'anonymous-calendar-{number}'}

            transport = httpx.ASGITransport(app=self.client.app)
            async with httpx.AsyncClient(transport=transport, base_url='http://localhost') as client:
                with patch('backend.platform_capabilities.enabled', return_value=True), \
                        patch.object(case_calendar, 'run_calendar_bridge', side_effect=mock_bridge), \
                        patch.object(case_calendar, 'delete_calendar_event'), \
                        patch.object(case_calendar.CaseCalendar, 'sync_calendar_item', observe_calendar_sync):
                    batch = asyncio.create_task(client.post('/api/case-manager/preservations/batch', json={
                        'item_id': item_id, 'items': [{**original, 'notes': '已提交的备注'}],
                    }))
                    manual = None
                    try:
                        await asyncio.wait_for(first_bridge.wait(), timeout=3)
                        listed = await asyncio.wait_for(client.get('/api/case-manager/preservations'), timeout=3)
                        self.assertEqual(listed.json()['items'][0]['notes'], '已提交的备注')
                        self.assertFalse(batch.done())
                        manual = asyncio.create_task(client.post('/api/case-manager/calendar/sync'))
                        await asyncio.wait_for(manual_sync_started.wait(), timeout=3)
                        with self.assertRaises(asyncio.TimeoutError):
                            await asyncio.wait_for(second_bridge.wait(), timeout=.2)
                    finally:
                        release_bridge.set()
                        batch_response = await asyncio.wait_for(batch, timeout=5)
                        if manual is not None:
                            manual_response = await asyncio.wait_for(manual, timeout=5)
                    self.assertEqual(batch_response.json(), {'ok': True, 'ids': [item_id]})
                    self.assertEqual(manual_response.json()['synced'], 1)
                    self.assertEqual(previous_identifiers, [None, 'anonymous-calendar-1'])

        asyncio.run(request_during_calendar_sync())

    def test_manual_judgment_service_date_rolls_deadline_and_syncs_calendar_view(self):
        number = {'case_no': '（2026）测试民初101号', 'first_judgment_served_at': '2026-02-02'}
        path = '/api/case-manager/cases/1'
        payload = {'title': '匿名案件', 'case_numbers': [number]}
        response = self.client.put(path, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        appeal, = response.json()['appeals']
        self.assertEqual((appeal['period_days'], appeal['deadline_at']), (15, '2026-02-24'))
        days = self.client.get('/api/case-manager/events', params={'start': '2026-02-17', 'end': '2026-02-24'}).json()['items']
        self.assertEqual([(item['id'], item['date']) for item in days], [(appeal['id'], '2026-02-24')])

        number['first_judgment_served_at'] = '2027-12-31'
        response = self.client.put(path, json=payload)
        pending, = response.json()['appeals']
        self.assertEqual((pending['id'], pending['deadline_at'], pending['reminder_status']),
                         (appeal['id'], '', '待核休假安排'))
        events = self.client.get('/api/case-manager/events', params={'start': '2027-12-31', 'end': '2027-12-31'}).json()['items']
        self.assertEqual([(item['date'], item['days_left'], item['event_type']) for item in events],
                         [('2027-12-31', None, '待核休假安排')])

    def test_recreating_pre_edit_values_cannot_overwrite_the_edited_record(self):
        for kind, (plural, _, date_field) in KINDS.items():
            with self.subTest(kind=kind):
                body = self.body(kind)
                item_id = self.create(kind, body)
                # Simulate an older installation's content-derived source key.
                before = self.rows(kind)[0]
                fields = {
                    'todo': ['case_id', 'title', 'todo_title', 'remind_at', 'recurrence'],
                    'hearing': ['case_id', 'title', 'reminder_type', 'hearing_at', 'location'],
                    'preservation': ['case_id', 'title', 'preservation_type', 'asset_content', 'start_at', 'deadline_at', 'period_years'],
                    'appeal': ['case_id', 'title', 'appeal_type', 'start_at', 'period_days', 'deadline_at'],
                }[kind]
                legacy_values = '|'.join([kind, *(norm(before[field]) for field in fields)])
                legacy_key = hashlib.sha256(legacy_values.encode('utf-8')).hexdigest()
                with self.get_db() as db:
                    db.execute(f"UPDATE case_manager_{plural} SET source_key=? WHERE id=?", (legacy_key, item_id))
                    db.commit()
                response = self.client.put(f'/api/case-manager/{plural}/{item_id}', json={**body, date_field: '2026-12-01'})
                self.assertEqual(response.status_code, 200, response.text)
                second_id = self.create(kind, body)
                self.assertNotEqual(item_id, second_id)
                rows = self.rows(kind)
                self.assertIn('2026-12-01', rows[0][date_field])
                self.assertEqual(rows[0]['source_key'], legacy_key)

    def test_edit_matching_another_record_does_not_merge_or_delete(self):
        for kind, (plural, _, date_field) in KINDS.items():
            with self.subTest(kind=kind):
                body = self.body(kind)
                first_id = self.create(kind, body)
                second_id = self.create(kind, {**body, date_field: '2026-12-01', 'notes': '第二条'})
                first = self.rows(kind)[0]
                response = self.client.put(f'/api/case-manager/{plural}/{second_id}', json={**body, 'notes': '修改第二条'})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['id'], second_id)
                rows = self.rows(kind)
                self.assertEqual([r['id'] for r in rows], [first_id, second_id])
                self.assertEqual(rows[0], first)

    def test_missing_update_is_rejected_without_inserting(self):
        with self.get_db() as db:
            db.execute("INSERT OR REPLACE INTO case_manager_calendar_settings(id,enabled,updated_at) VALUES(1,1,'old')")
        with patch.object(case_calendar.subprocess, 'run', side_effect=AssertionError('unexpected desktop sync')) as bridge:
            for kind, (plural, _, _) in KINDS.items():
                with self.subTest(kind=kind):
                    response = self.client.put(f'/api/case-manager/{plural}/999', json=self.body(kind))
                    self.assertEqual(response.status_code, 404, response.text)
                    self.assertEqual(self.rows(kind), [])
        bridge.assert_not_called()
        with self.get_db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM case_manager_calendar_sync').fetchone()[0], 0)

    def test_case_reassignment_preserves_incoming_links_and_hearing_ledger_id(self):
        for kind, (plural, _, _) in KINDS.items():
            with self.subTest(kind=kind):
                body = self.body(kind)
                item_id = self.create(kind, body)
                with self.get_db() as db:
                    db.execute(f'CREATE TABLE fixture_{plural}_links(item_id REFERENCES case_manager_{plural}(id) ON DELETE CASCADE)')
                    db.execute(f'INSERT INTO fixture_{plural}_links VALUES(?)', (item_id,))
                    link_path = '/anonymous/attachment.txt'
                    link_id = db.execute(
                        f'INSERT INTO case_manager_matter_local_links({kind}_id,path,name,kind) VALUES(?,?,?,?)',
                        (item_id, link_path, 'attachment.txt', 'file'),
                    ).lastrowid
                    ledger = db.execute('SELECT id FROM research_case_ledgers WHERE source_id=?', (item_id,)).fetchone() if kind == 'hearing' else None
                    db.commit()
                response = self.client.put(f'/api/case-manager/{plural}/{item_id}', json={**body, 'case_id': 2})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['id'], item_id)
                row = self.rows(kind)[0]
                self.assertEqual((row['case_id'], row['title']), (2, '另一匿名案件'))
                with self.get_db() as db:
                    self.assertEqual(db.execute(f'SELECT item_id FROM fixture_{plural}_links').fetchone()[0], item_id)
                    link = db.execute(f'SELECT {kind}_id,path FROM case_manager_matter_local_links WHERE id=?', (link_id,)).fetchone()
                    self.assertEqual(tuple(link), (item_id, link_path))
                    self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
                    if kind == 'hearing':
                        moved = db.execute('SELECT l.id,p.case_id FROM research_case_ledgers l JOIN research_projects p ON p.id=l.project_id').fetchone()
                        self.assertEqual(tuple(moved), (ledger['id'], 2))

    def test_explicit_case_id_is_validated_and_owns_display_title(self):
        for kind, (plural, _, _) in KINDS.items():
            with self.subTest(kind=kind):
                for case_id in (999, 'invalid'):
                    response = self.client.post(f'/api/case-manager/{plural}', json={**self.body(kind), 'case_id': case_id})
                    self.assertEqual(response.status_code, 400, response.text)
                self.create(kind, {**self.body(kind), 'title': '过时的案件名'})
                self.assertEqual(self.rows(kind)[0]['title'], '匿名案件')

    def test_different_todo_recurrences_remain_separate(self):
        first = self.create('todo', self.body('todo'))
        second = self.create('todo', {**self.body('todo'), 'recurrence': 'monthly'})
        self.assertNotEqual(first, second)
        self.assertEqual([r['recurrence'] for r in self.rows('todo')], ['weekly', 'monthly'])

    def test_edit_preserves_completion_fields(self):
        body = self.body('todo')
        item_id = self.create('todo', body)
        with self.get_db() as db:
            db.execute("UPDATE case_manager_todos SET status='completed',completed_at='2026-11-16',completed_ledger_id=7 WHERE id=?", (item_id,))
            db.commit()
        response = self.client.put(f'/api/case-manager/todos/{item_id}', json={**body, 'remind_at': '2026-12-01'})
        self.assertEqual(response.status_code, 200, response.text)
        row = self.rows('todo')[0]
        self.assertEqual((row['id'], row['status'], row['completed_at'], row['completed_ledger_id']), (item_id, 'completed', '2026-11-16', 7))


if __name__ == '__main__':
    unittest.main()

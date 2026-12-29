import datetime as dt
import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.reminder_recognition import register_reminder_recognition_routes, normalize_draft, local_draft


class ReminderRecognitionTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.model_fails = False
        self.payload = {'todo_title': '提交材料', 'remind_at': '2026-10-29 09:30', 'recurrence': 'weekly',
                        'appeal_type': '上诉', 'start_at': '2026-10-25', 'period_days': 15,
                        'deadline_at': '', 'case_id': 999, 'case_no': '幻觉案号'}
        async def ai(*args, **kwargs):
            import json
            self.calls.append(args)
            if self.model_fails:
                raise RuntimeError('测试服务不可用')
            return {'choices': [{'message': {'content': json.dumps(self.payload)}}]}, 'fixture-model'
        async def upload(file):
            text = (await file.read()).decode()
            return {'filename': file.filename, 'text': text, 'error': ''}
        def match(numbers):
            return {'case_id': 1, 'title': '匿名案件'} if '原文案号' in numbers else None
        def merge(item, matched):
            return {**item, **(matched or {})}
        app = FastAPI()
        register_reminder_recognition_routes(app, extract_upload=upload, clean_text=lambda text: text.strip(),
            parse_datetime=lambda text: '', parse_date=lambda text: text[:10],
            extract_numbers=lambda text: ['原文案号'] if '原文案号' in text else [], match_case=match,
            merge_case=merge, call_ai=ai, requested_model=lambda: 'fixture-model')
        self.client = TestClient(app)

    def test_todo_matches_literal_case_and_filters_injected_id(self):
        result = self.client.post('/api/case-manager/todos/recognize', data={'text': '原文案号 会议通知'}).json()
        self.assertTrue(result['ai']['used'])
        self.assertEqual(result['item']['case_id'], 1)
        self.assertEqual(result['item']['todo_title'], '提交材料')
        self.assertEqual(result['item']['remind_at'], '2026-10-29 09:30')

    def test_short_reminder_uses_configured_model_before_local_rules(self):
        text = '明天早晨十点提醒我：待确认原文案号的申请书是否还需邮寄'
        self.payload.update(todo_title='确认申请书是否仍需邮寄', recurrence='',
                            remind_at=f'{dt.date.today() + dt.timedelta(days=1)} 10:00')
        result = self.client.post('/api/case-manager/todos/recognize', data={'text': text}).json()
        self.assertEqual([call[0] for call in self.calls], ['fixture-model'])
        self.assertTrue(result['ai']['used'])
        self.assertEqual(result['item']['todo_title'], self.payload['todo_title'])
        self.assertEqual(result['item']['remind_at'], self.payload['remind_at'])
        self.assertEqual(result['item']['case_id'], 1)

    def test_ai_unspecified_time_is_not_filled_from_an_unrelated_date(self):
        self.payload.update(todo_title='确认寄送安排', remind_at='', recurrence='')
        text = '2026-10-25收到材料，寄送时间等对方确认后再定'
        result = self.client.post('/api/case-manager/todos/recognize', data={'text': text}).json()
        self.assertTrue(result['ai']['used'])
        self.assertEqual(result['item']['remind_at'], '')
        self.assertFalse(result['default_time'])

    def test_failed_model_allows_explicit_short_reminders(self):
        self.model_fails = True
        for label, days, clock in [('明天早晨十点', 1, '10:00'), ('今天上午九点', 0, '09:00'),
                                   ('后天下午两点半', 2, '14:30'), ('明日 16:45', 1, '16:45')]:
            with self.subTest(label=label):
                title = '待确认原文案号的申请书是否还需邮寄'
                text = f'{label}提醒我：{title}'
                result = self.client.post('/api/case-manager/todos/recognize', data={'text': text}).json()
                self.assertFalse(result['ai']['used'])
                self.assertIn('测试服务不可用', result['ai']['error'])
                self.assertFalse(result['default_time'])
                self.assertEqual(result['item']['case_id'], 1)
                self.assertEqual(result['item']['todo_title'], title)
                day = dt.date.today() + dt.timedelta(days=days)
                self.assertEqual(result['item']['remind_at'], f'{day} {clock}')

    def test_failed_model_leaves_conflicting_or_unclear_reminder_times_blank(self):
        self.model_fails = True
        for text in ('明天早晨十点提醒我开会，改到下午三点', '明天下午三点或五点提醒我开会',
                     '明天25:00提醒我开会', '明天10:00提醒我每周提交', '明天上午十点提醒我：'):
            with self.subTest(text=text):
                result = self.client.post('/api/case-manager/todos/recognize', data={'text': text}).json()
                self.assertFalse(result['ai']['used'])
                self.assertEqual(result['item']['remind_at'], '')

    def test_short_reminder_attachment_uses_the_configured_model(self):
        result = self.client.post('/api/case-manager/todos/recognize',
                                  files={'files': ('notice.txt', '明天早晨十点提醒我开会'.encode(), 'text/plain')}).json()
        self.assertTrue(result['ai']['used'])
        self.assertEqual(len(self.calls), 1)

    def test_appeal_does_not_calculate_deadline_or_match_hallucinated_case(self):
        result = self.client.post('/api/case-manager/appeals/recognize', data={'text': '收到判决，请在十五日内上诉'}).json()
        self.assertFalse(result['matched_case'])
        self.assertNotIn('case_id', result['item'])
        self.assertEqual(result['item']['case_no'], '')
        self.assertEqual(result['item']['deadline_at'], '')
        self.assertEqual(result['item']['period_days'], 15)

    def test_unique_source_reference_is_associated(self):
        from backend.case_text_matching import match_case_text
        rows = [{'case_id': 7, 'title': '当代星河置业有限公司合同纠纷'}]
        # Exercise the same matcher independently of AI-extracted names.
        self.assertEqual(match_case_text('当代星河（湖畔）11月19日前提交', rows)['case_id'], 7)

    def test_date_only_fallback_uses_default_time(self):
        import re
        parse_date = lambda value: '2026-11-19' if re.search(r'2026年11月19日', value) else ''
        draft = local_draft('todos', '2026年11月19日之前提交', lambda _: '', parse_date)
        self.assertEqual(draft['remind_at'], '2026-11-19 09:00')
        draft = local_draft('todos', '2026年11月19日收到，2026年12月1日之前提交', lambda _: '', parse_date)
        self.assertEqual(draft['remind_at'], '')

    def test_uploads_use_shared_extractor(self):
        result = self.client.post('/api/case-manager/todos/recognize', files={'files': ('notice.txt', b'notice', 'text/plain')}).json()
        self.assertEqual(result['files'], [{'filename': 'notice.txt', 'error': ''}])
        self.assertEqual(result['raw_text'], 'notice')

    def test_spaced_preservation_table_keeps_separate_assets_and_numbers(self):
        from unittest.mock import patch
        from backend.case_notice_recognition import ocr_image_bytes, parse_preservation_notice_text
        rows = [
            ('序 号', '保 全 财 产', '保 全 情 况'),
            ('1', '冻 结 银 行 账 户 00001234 123.45 元', '期限至2027年1月17日'),
            ('2', '查 封 示 例 路 1 号 房 屋', '期限至2028年12月31日'),
        ]
        cells = [dict(x=x, y=y, text=text) for y, row in zip((0.1, 0.3, 0.5), rows)
                 for x, text in zip((0.05, 0.25, 0.7), row)]
        with patch('backend.case_notice_recognition._vision_ocr_cells', return_value=cells):
            notice = ocr_image_bytes(b'fixture')
        first, second = parse_preservation_notice_text(notice)['items']
        self.assertIn('00001234 123.45', first['asset_content'])
        self.assertEqual([first['deadline_at'], second['deadline_at']], ['2027-01-17', '2028-12-31'])
        self.assertEqual(second['preservation_type'], '查封')

    def test_empty_and_oversized_input_never_calls_ai(self):
        for text in ('', '字' * 24001):
            self.assertEqual(self.client.post('/api/case-manager/todos/recognize', data={'text': text}).status_code, 400)
        self.assertEqual(self.calls, [])

    def test_failure_keeps_local_draft_and_reports_ai_unavailable(self):
        self.model_fails = True
        result = self.client.post('/api/case-manager/appeals/recognize', data={'text': '上诉\n送达日期：2026-10-25\n期限：15日\n落款2026-10-20'}).json()
        self.assertFalse(result['ai']['used'])
        self.assertEqual(result['item']['start_at'], '2026-10-25')
        self.assertEqual(result['item']['deadline_at'], '')
        self.assertEqual(result['item']['period_days'], 15)

    def test_invalid_dates_period_and_recurrence_stay_empty(self):
        self.assertEqual(normalize_draft('todos', {'remind_at': '2026-10-25'})['remind_at'], '')
        self.assertEqual(normalize_draft('todos', {'recurrence': 'daily'})['recurrence'], '')
        draft = normalize_draft('appeals', {'start_at': '2026-02-30', 'period_days': -2})
        self.assertEqual(draft['start_at'], '')
        self.assertEqual(draft['period_days'], '')
        fallback = local_draft('appeals', '2026年10月25日判决，十五日内上诉', lambda _: '', lambda _: '')
        self.assertEqual(fallback['start_at'], '')
        self.assertEqual(fallback['period_days'], '')


class ReminderCaseAssociationTests(unittest.TestCase):
    def test_abbreviated_case_requires_unique_local_match_and_source_evidence(self):
        import json
        import tempfile
        from pathlib import Path
        from tests.case_manager_fixture import case_manager_client

        sent = []

        async def ai(model, messages, **kwargs):
            sent.append(messages)
            draft = {'title': '云岫破产案', 'case_id': 999, 'todo_title': '确认申请书是否仍需邮寄'}
            return {'choices': [{'message': {'content': json.dumps(draft)}}]}, 'fixture-model'

        with tempfile.TemporaryDirectory() as directory:
            client, get_db = case_manager_client(Path(directory) / 'fixture.db', ai_call=ai)
            self.addCleanup(client.close)
            insert = "INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES (?,?,'old','old')"
            with get_db() as db:
                db.executemany(insert, [(7, '云岫公司破产清算案'), (999, '匿名档案买卖合同纠纷')])

            def recognize(reference):
                text = f'明天早晨十点提醒我：待确认{reference}申请书是否还需邮寄'
                response = client.post('/api/case-manager/todos/recognize', data={'text': text})
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertTrue(result['ai']['used'])
                return result

            matched = recognize('云岫破产案')
            self.assertEqual(matched['matched_case']['case_id'], 7)
            self.assertEqual(matched['item']['case_id'], 7)
            self.assertEqual(matched['item']['title'], '云岫公司破产清算案')
            ungrounded = recognize('')
            self.assertFalse(ungrounded['matched_case'])
            self.assertFalse(ungrounded['item'].get('case_id'))
            self.assertEqual(ungrounded['item']['title'], '')

            with get_db() as db:
                db.execute(insert, (8, '云岫公司破产重整案'))
            ambiguous = recognize('云岫破产案')
            self.assertFalse(ambiguous['matched_case'])
            self.assertFalse(ambiguous['item'].get('case_id'))
            self.assertEqual(len(sent), 3)
            for title in ('云岫公司破产清算案', '云岫公司破产重整案', '匿名档案买卖合同纠纷'):
                self.assertNotIn(title, str(sent))

            with get_db() as db:
                db.executemany("INSERT INTO case_manager_case_numbers(case_id,case_no,created_at,updated_at) "
                               "VALUES (?,?,'old','old')", [(7, '（2099）测试破1号'), (8, '（2099）测试破2号')])
            self.assertEqual(recognize('云岫破产案（2099）测试破2号')['item']['case_id'], 8)
            self.assertIsNone(recognize('（2099）测试破1号和（2099）测试破2号')['matched_case'])


class DraftRecognitionTimeoutTests(unittest.TestCase):
    def test_slow_default_model_is_cancelled_and_local_fields_survive(self):
        import asyncio
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from tests.case_manager_fixture import case_manager_client

        cancelled = 0

        async def slow_model(*args, **kwargs):
            nonlocal cancelled
            try:
                await asyncio.sleep(1)
            except asyncio.CancelledError:
                cancelled += 1
                raise
            raise AssertionError('model was not cancelled')

        with tempfile.TemporaryDirectory() as directory, \
                patch('backend.case_recognition_agents.DRAFT_AI_TIMEOUT_SECONDS', 0.02), \
                patch('backend.case_notice_recognition.call_ai_with_fallback', slow_model):
            client, _ = case_manager_client(Path(directory) / 'fixture.db', ai_call=slow_model)
            with client:
                for kind, text, expected in (
                    ('todos', '核对材料\n时间：2099年2月3日 10:15', {'todo_title': '核对材料', 'remind_at': '2099-02-03 10:15'}),
                    ('appeals', '上诉\n送达日期：2099-02-03\n期限：15日', {'start_at': '2099-02-03', 'period_days': 15, 'deadline_at': ''}),
                    ('hearings', '2099年2月3日 10:15开庭\n开庭地点：测试法庭', {'hearing_at': '2099-02-03 10:15:00', 'location': '测试法庭'}),
                    ('preservations', '冻结财产：测试账户\n截止时间：2099-02-03', {'asset_content': '测试账户', 'deadline_at': '2099-02-03'}),
                    ('opponents', '企业名称：测试有限责任公司', {'name': '测试有限责任公司'}),
                ):
                    with self.subTest(kind=kind):
                        response = client.post(f'/api/case-manager/{kind}/recognize', data={'text': text})
                        self.assertEqual(response.status_code, 200, response.text)
                        data = response.json()
                        self.assertFalse(data['ai']['used'])
                        self.assertIn('超时', data['ai']['error'])
                        for key, value in expected.items():
                            self.assertEqual(data['item'][key], value)

                response = client.post('/api/case-manager/contacts/ai-split', json={'text': '示例法官 020-12345678'})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn('超时', response.json()['warning'])
                self.assertEqual(response.json()['contacts'][0]['phone'], '020-12345678')
                self.assertEqual(cancelled, 6)


if __name__ == '__main__':
    unittest.main()

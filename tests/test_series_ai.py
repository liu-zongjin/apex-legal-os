import json
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from backend.series_ai import MAX_CHILDREN, register_series_ai_routes
from tests.case_manager_fixture import case_manager_client


class SeriesAiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.client, self.get_db = case_manager_client(Path(temp.name) / 'series-ai.db')
        self.addCleanup(self.client.close)
        self.calls = []
        self.authorizations = []
        self.answer = {'findings': []}

        async def call_ai(messages):
            self.calls.append(json.loads(messages[1]['content']))
            return json.dumps(self.answer, ensure_ascii=False), '匿名模型'

        def require_remote(request):
            self.authorizations.append(request.url.path)
            if request.headers.get('X-Fixture-Deny'):
                raise HTTPException(403, '仅允许本地访问')

        register_series_ai_routes(self.client.app, self.get_db, call_ai=call_ai, require_remote=require_remote)

    def make_series(self, title, count):
        response = self.client.post('/api/case-manager/series', json={
            'title': title,
            'profile': {'common_facts': '系列共用书面合同', 'table_columns': [
                {'key': 'custom_hearing', 'label': '开庭时间'}, {'key': 'custom_contacts', 'label': '联系人'},
            ]},
            'common_claims': [{'claim_text': '请求退还匿名款项', 'amount_text': '124.95'}],
            'children': [{'display_name': f'新子案 {idx}', 'series_code': f'{idx:03d}',
                          'facts_difference': f'匿名子案有第{idx}份补充材料',
                          'custom_values': {'custom_hearing': f'2026-12-{idx:02d}', 'custom_contacts': '未授权的联系信息'}}
                         for idx in range(1, count + 1)],
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_scope_pages_and_local_party_search_do_not_call_the_model(self):
        series = self.make_series('匿名大组', MAX_CHILDREN + 2)
        path = f"/api/case-manager/series/{series['id']}/ai-scope"
        first, second = [child['id'] for child in series['children'][:2]]
        with self.get_db() as db:
            db.execute("UPDATE case_manager_cases SET source_status='deleted' WHERE id=?", (second,))
            db.execute("""INSERT INTO case_manager_parties(case_id,party_group,role,name,created_at,updated_at)
                           VALUES (?,'other','申请人','匿名申请人','x','x')""", (first,))
            db.execute("""INSERT INTO case_manager_case_numbers(case_id,case_no,created_at,updated_at)
                           VALUES (?,'模拟案号 9','x','x')""", (first,))
        page1 = self.client.get(path).json()
        page2 = self.client.get(path, params={'page': 2}).json()
        self.assertTrue(page1['has_more'])
        self.assertEqual(len(page1['items']), page1['max_selected'])
        self.assertFalse(page2['has_more'])
        self.assertEqual(len(page2['items']), 1)
        self.assertNotIn(second, [item['id'] for item in page1['items'] + page2['items']])
        for query in ('匿名申请人', '模拟案号 9'):
            result = self.client.get(path, params={'q': query}).json()['items']
            self.assertEqual([(item['id'], item['participant'], item['case_no']) for item in result],
                             [(first, '匿名申请人', '模拟案号 9')])
        self.assertEqual(self.client.get(path, headers={'X-Fixture-Deny': '1'}).status_code, 403)
        self.assertEqual(self.calls, [])

    def test_review_reads_only_selected_rows_and_returns_supported_quotes_without_writes(self):
        series = self.make_series('匿名比对组', 3)
        path = f"/api/case-manager/series/{series['id']}/ai-review"
        first, second, skipped = [child['id'] for child in series['children']]

        def finding(text, *citations, kind='difference'):
            return {'kind': kind, 'text': text,
                    'citations': [{'source_id': source, 'quote': quote} for source, quote in citations]}

        first_ref = (f'child-{first}', '第1份补充材料')
        second_ref = (f'child-{second}', '第2份补充材料')
        self.answer = {'findings': [
            finding('所选子案的补充材料分别记录，应对照原件。', first_ref, second_ref),
            finding('核对合同对第一案的适用情况。', ('public', '系列共用书面合同'), first_ref, kind='common'),
            finding('开庭日期见表，应核对原件。', (f'child-{first}', '2026-12-01'), kind='check'),
            finding('不应出现的未选子案。', (f'child-{skipped}', '第3份补充材料'), first_ref),
            finding('不应出现的无来源内容。', first_ref, (f'child-{second}', '不存在于原文')),
            finding('不应出现的单源差异。', first_ref),
            finding('虚构金额 999 元。', first_ref, second_ref),
        ]}
        with self.get_db() as db:
            before = [tuple(row) for row in db.execute('SELECT * FROM case_manager_cases ORDER BY id')]
        response = self.client.post(path, json={'child_ids': [first, second], 'question': '核对补充材料'})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual([item['kind'] for item in result['findings']], ['difference', 'common', 'check'])
        self.assertEqual(result['findings'][2]['citations'][0]['field'], '子案主表 · 开庭时间')
        self.assertEqual(result['sourced_child_count'], 2)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]['question'], '核对补充材料')
        self.assertEqual([source['source_id'] for source in self.calls[0]['records']],
                         ['public', f'child-{first}', f'child-{second}'])
        self.assertNotIn('未授权的联系信息', str(self.calls[0]))
        with self.get_db() as db:
            after = [tuple(row) for row in db.execute('SELECT * FROM case_manager_cases ORDER BY id')]
        self.assertEqual(before, after)

    def test_invalid_selection_or_guard_do_not_call_model(self):
        series = self.make_series('匿名选择组', 2)
        first, deleted = [child['id'] for child in series['children']]
        foreign = self.make_series('匿名其他组', 1)['children'][0]['id']
        with self.get_db() as db:
            db.execute("UPDATE case_manager_cases SET source_status='deleted' WHERE id=?", (deleted,))
        path = f"/api/case-manager/series/{series['id']}/ai-review"
        for selection in ([], [True], [first, first], [first, foreign], [deleted], list(range(1, 22))):
            with self.subTest(selection=selection):
                self.assertEqual(self.client.post(path, json={'child_ids': selection}).status_code, 422)
        response = self.client.post(path, json={'child_ids': [first]}, headers={'X-Fixture-Deny': '1'})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.calls, [])

    def test_malformed_model_output_fails_without_retry(self):
        series = self.make_series('匿名错误组', 1)
        self.answer = {'findings': '格式错误'}
        path = f"/api/case-manager/series/{series['id']}/ai-review"
        response = self.client.post(path, json={'child_ids': [series['children'][0]['id']]})
        self.assertEqual(response.status_code, 502)
        self.assertEqual(len(self.calls), 1)

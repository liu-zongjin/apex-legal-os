"""Case-scoped manuscript routes with anonymous folders and a deterministic model."""
import asyncio
import copy
import io
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from backend.case_automation import bind_case_folder, ensure_case_automation_schema
from backend.case_workflows import register_case_workflow_routes


class CaseVisualizationTests(unittest.TestCase):
    def test_network_keeps_the_transfer_readable_and_preserves_distinct_sources(self):
        from backend.case_visualization import _ai_document, _manual_document

        transfer = '甲某向乙某转让债权，见《债权转让协议》。'
        notice = '乙某向丙某寄出通知，邮件遭拒收退回。'
        chunks = [
            {'id': 'contract', 'path': '协议.pdf', 'locator': '第 1 页', 'text': transfer},
            {'id': 'application', 'path': '仲裁申请书.pdf', 'locator': '第 2 页', 'text': notice},
        ]
        raw = {'title': '债权转让与通知', 'layout': 'network', 'nodes': [
            {'id': 'a', 'label': '甲某', 'type': 'subject', 'detail': '转让人'},
            {'id': 'b', 'label': '乙某', 'type': 'subject', 'detail': '受让人'},
            {'id': 'c', 'label': '丙某', 'type': 'subject', 'detail': '债务人'},
            {'id': 'agreement', 'label': '《债权转让协议》', 'type': 'contract', 'status': 'supported', 'source_ids': ['s1']},
            {'id': 'unverified', 'label': '退回日期待核', 'type': 'document', 'status': 'uncertain', 'source_ids': ['s2']},
        ], 'edges': [
            {'id': 'assign', 'from': 'a', 'to': 'b', 'label': '转让债权', 'direction': 'forward',
             'status': 'supported', 'source_ids': ['s1']},
            {'id': 'notice', 'from': 'b', 'to': 'c', 'label': '寄出通知；拒收退回', 'direction': 'forward',
             'status': 'claimed', 'source_ids': ['s2']},
        ], 'sources': [
            {'id': 's1', 'chunk_id': 'contract', 'quote': transfer},
            {'id': 's2', 'chunk_id': 'application', 'quote': notice},
        ]}

        result = _ai_document(copy.deepcopy(raw), 'network', chunks, {}, template_id='debt-assignment')
        self.assertEqual([node['id'] for node in result['nodes']], ['a', 'b', 'c', 'unverified'])
        self.assertEqual([(edge['label'], edge['status'], edge['source_ids']) for edge in result['edges']], [
            ('转让债权', 'supported', ['s1']), ('寄出通知；拒收退回', 'claimed', ['s2']),
        ])
        self.assertEqual([source['quote'] for source in result['sources']], [transfer, notice])

        edited = copy.deepcopy(result)
        edited['nodes'].append(raw['nodes'][3])
        saved = _manual_document(edited, result)
        self.assertEqual(saved['nodes'][-1]['label'], '《债权转让协议》')
        self.assertEqual(saved['nodes'][-1]['status'], 'manual')

    def test_party_network_places_contract_between_parties_and_requests_with_speakers(self):
        from backend.case_visualization import _ai_document

        chunks = [
            {'id': 'p1', 'path': '起诉状.pdf', 'locator': '第 1 页',
             'text': '甲公司作为出卖人签订商品房买卖合同。甲公司请求继续查封涉案房屋。'},
            {'id': 'p2', 'path': '答辩状.pdf', 'locator': '第 1 页',
             'text': '乙某主张作为买受人签订商品房买卖合同。乙某请求驳回原告诉讼请求。'},
        ]
        document = {'title': '当事人及法律关系', 'layout': 'network', 'nodes': [
            {'id': 'a', 'type': 'subject', 'label': '甲公司', 'detail': '原告'},
            {'id': 'b', 'type': 'subject', 'label': '乙某', 'detail': '被告'},
            {'id': 'sale', 'type': 'contract', 'label': '商品房买卖合同关系', 'status': 'disputed',
             'source_ids': ['s1', 's2']},
            {'id': 'claim', 'type': 'issue', 'label': '请求继续查封涉案房屋', 'status': 'claimed',
             'source_ids': ['s1'], 'emphasis': True, 'emphasis_style': 'fill'},
            {'id': 'defense', 'type': 'issue', 'label': '请求驳回原告诉讼请求', 'status': 'claimed',
             'source_ids': ['s2']},
            {'id': 'issue', 'type': 'issue', 'label': '是否足以排除执行'},
        ], 'edges': [
            {'id': 'a-sale', 'from': 'a', 'to': 'sale', 'label': '作为出卖人签约', 'status': 'claimed', 'source_ids': ['s1']},
            {'id': 'b-sale', 'from': 'b', 'to': 'sale', 'label': '主张作为买受人签约', 'status': 'claimed', 'source_ids': ['s2']},
            {'id': 'a-request', 'from': 'a', 'to': 'claim', 'label': '起诉请求', 'source_ids': ['s1']},
            {'id': 'b-request', 'from': 'b', 'to': 'defense', 'label': '答辩请求', 'source_ids': ['s2']},
        ], 'sources': [{'id': f's{index}', 'chunk_id': chunk['id'], 'quote': chunk['text']}
                       for index, chunk in enumerate(chunks, start=1)]}

        for template in ('party-relationships', 'case-overview'):
            with self.subTest(template=template):
                result = _ai_document(copy.deepcopy(document), 'network', chunks, {}, template_id=template)
                a, b, issue = result['nodes']
                self.assertEqual([a['id'], b['id'], issue['id']], ['a', 'b', 'issue'])
                self.assertIn('诉讼请求 · 请求继续查封涉案房屋', a['detail'])
                self.assertIn('答辩意见 · 请求驳回原告诉讼请求', b['detail'])
                self.assertEqual((a['source_ids'], a['emphasis_style'], b['source_ids']), (['s1'], 'fill', ['s2']))
                relation, = result['edges']
                self.assertEqual((relation['from'], relation['to'], relation['direction']), ('a', 'b', 'none'))
                self.assertEqual((relation['status'], relation['source_ids']), ('disputed', ['s1', 's2']))
                self.assertTrue(relation['label'].startswith('商品房买卖合同关系'))
                self.assertIn('乙某 · 主张作为买受人签约', relation['label'])
        self.assertEqual(len(_ai_document(copy.deepcopy(document), 'network', chunks, {},
                                          template_id='contract-chain')['nodes']), 6)

    def test_generated_source_cells_use_verified_row_references(self):
        from backend.case_visualization import _ai_document

        chunks = [
            {'id': 'p1', 'path': '合同.pdf', 'locator': '第 7 页', 'text': '合同约定付款。'},
            {'id': 'p4', 'path': '答辩状.pdf', 'locator': '提取文本片段 2（未取得原件页码或段落位置）',
             'text': '被告否认付款。'},
        ]
        document = {'title': '争点对照', 'layout': 'comparison',
                    'columns': [{'id': 'issue', 'label': '争点'}, {'id': 'source', 'label': '出处'}],
                    'rows': [
                        {'id': 'a', 'cells': ['合同约定付款', 'p1、p4'], 'status': 'supported', 'source_ids': ['ref']},
                        {'id': 'b', 'cells': ['尚待核对', 'p1'], 'status': 'uncertain', 'source_ids': ['missing']},
                    ],
                    'sources': [{'id': 'ref', 'chunk_id': 'p4', 'quote': '被告否认付款。'}]}
        result = _ai_document(document, 'comparison', chunks, {})
        self.assertEqual([row['cells'][1] for row in result['rows']], ['见本行关联出处', '未关联出处'])
        self.assertEqual(result['rows'][0]['source_ids'], ['ref'])
        self.assertEqual(result['rows'][1]['source_ids'], [])
        self.assertEqual(result['sources'][0]['path'], '答辩状.pdf')
        self.assertEqual(result['sources'][0]['locator'], '提取文本片段 2（未取得原件页码或段落位置）')

    def test_pilot_amounts_use_only_their_cells_references(self):
        from backend.case_visualization import _ai_document, _apply_revision, _manual_document, cell_grounding, reviewable_columns

        chunks = [{'id': 'p1', 'path': '甲方付款记录.pdf', 'locator': '第 1 页', 'text': '甲方支付100元。'},
                  {'id': 'p2', 'path': '乙方付款记录.pdf', 'locator': '第 2 页', 'text': '乙方支付200元。'}]
        raw = {'title': '两列付款对照', 'layout': 'comparison',
               'columns': [{'id': 'item', 'label': '事项'}, {'id': 'left', 'label': '甲方'},
                           {'id': 'right', 'label': '乙方'}],
               'rows': [{'id': 'payment', 'cells': ['付款', '100元', '200元'], 'status': 'supported',
                         'source_ids': ['a', 'b'], 'cell_source_ids': {'left': ['a'], 'right': ['b']}}],
               'sources': [{'id': 'a', 'chunk_id': 'p1', 'quote': chunks[0]['text']},
                           {'id': 'b', 'chunk_id': 'p2', 'quote': chunks[1]['text']}]}
        valid = _ai_document(copy.deepcopy(raw), 'comparison', chunks, {}, cell_pilot=True)
        self.assertEqual(valid['rows'][0]['status'], 'supported')

        swapped = copy.deepcopy(raw)
        swapped['rows'][0]['cells'][1:] = ['200元', '100元']
        invalid = _ai_document(swapped, 'comparison', chunks, {}, cell_pilot=True)
        self.assertEqual(invalid['rows'][0]['status'], 'uncertain')
        self.assertTrue(invalid['warnings'])
        self.assertEqual([cell_grounding(invalid, invalid['rows'][0], side) for side in ('left', 'right')],
                         ['uncertain', 'uncertain'])

        edited = copy.deepcopy(valid)
        edited['columns'][1:] = reversed(edited['columns'][1:])
        edited['rows'][0]['cells'][1:] = reversed(edited['rows'][0]['cells'][1:])
        reordered = _manual_document(edited, valid, cell_pilot=True)
        self.assertEqual(cell_grounding(reordered, reordered['rows'][0], 'right'), 'supported')
        edited['columns'].pop()
        edited['rows'][0]['cells'].pop()
        self.assertEqual(_manual_document(edited, valid, cell_pilot=True)['rows'][0]['cell_source_ids'],
                         {'right': ['b']})

        edited = copy.deepcopy(valid)
        edited['columns'].insert(0, edited['columns'].pop(2))
        edited['rows'][0]['cells'].insert(0, edited['rows'][0]['cells'].pop(2))
        substantive_first = _manual_document(edited, valid, cell_pilot=True)
        self.assertEqual([column['id'] for column in reviewable_columns(substantive_first)], ['right', 'left'])
        self.assertEqual(substantive_first['rows'][0]['cell_source_ids'], {'left': ['a'], 'right': ['b']})
        self.assertEqual(substantive_first['rows'][0]['status'], 'supported')
        edited['columns'].pop(1)
        edited['rows'][0]['cells'].pop(1)
        no_descriptor = _manual_document(edited, valid, cell_pilot=True)
        self.assertIsNone(no_descriptor['cell_descriptor_id'])
        self.assertEqual([column['id'] for column in reviewable_columns(no_descriptor)], ['right', 'left'])

        patch = {'operations': [{'op': 'update', 'kind': 'row', 'id': 'payment',
                                'fields': {'cell_source_ids': {'left': ['b']}}}]}
        revised = _apply_revision(valid, patch, ('row', 'payment'), {}, [], '', {}, cell_pilot=True)
        self.assertEqual(revised['rows'][0]['cell_source_ids'], {'left': ['b'], 'right': ['b']})
        self.assertEqual(cell_grounding(revised, revised['rows'][0], 'left'), 'uncertain')
        self.assertEqual(cell_grounding(revised, revised['rows'][0], 'right'), 'supported')

        linked = copy.deepcopy(valid)
        linked['rows'][0]['cell_source_ids']['left'] = ['b']
        reassigned = _manual_document(linked, valid, cell_pilot=True)
        self.assertEqual(reassigned['rows'][0]['status'], 'uncertain')
        self.assertEqual(reassigned['rows'][0]['cell_source_ids'], {'left': ['b'], 'right': ['b']})

        legacy = copy.deepcopy(valid)
        legacy['rows'][0].pop('cell_source_ids')
        self.assertEqual(cell_grounding(legacy, legacy['rows'][0], 'left'), 'unmapped')
        self.assertNotIn('cell_source_ids', _manual_document(legacy, legacy, cell_pilot=True)['rows'][0])

        (self.root / '付款记录.txt').write_text('甲方支付100元。乙方支付200元。', encoding='utf-8')

        async def model(model, messages):
            payload = json.loads(messages[-1]['content'])
            self.assertIn('cell_source_ids', messages[0]['content'])
            document = copy.deepcopy(raw)
            for ref in document['sources']:
                ref['chunk_id'] = payload['excerpts'][0]['id']
            return json.dumps({'document': document}), '', 'fixture'

        self.workflow.call_ai = model
        diagrams = self.generate(template_ids=['issues-positions', 'claim-amounts'], paths=['付款记录.txt'])
        for diagram in diagrams:
            self.assertEqual(diagram['document']['rows'][0]['cell_source_ids'], {'left': ['a'], 'right': ['b']})

    def test_neutral_filename_does_not_promote_reported_opinion_to_fact(self):
        from backend.case_visualization import _ai_document

        quote = '被告称合同已解除。鉴定意见：设备存在故障。法院认定付款单据真实。'
        chunks = [{'id': 'p1', 'path': '匿名判决书.pdf', 'locator': '第 1 页', 'text': quote}]
        raw = {'layout': 'network', 'title': '争议经过', 'nodes': [
            {'id': 'contract', 'label': '合同已解除', 'status': 'supported', 'source_ids': ['ref']},
            {'id': 'fault', 'label': '设备存在故障', 'status': 'supported', 'source_ids': ['ref']},
            {'id': 'payment', 'label': '付款单据真实', 'status': 'supported', 'source_ids': ['ref']},
            {'id': 'trimmed', 'label': '合同已解除', 'status': 'supported', 'source_ids': ['short']},
        ], 'sources': [{'id': 'ref', 'chunk_id': 'p1', 'quote': quote},
                       {'id': 'short', 'chunk_id': 'p1', 'quote': '合同已解除'}]}
        output = _ai_document(raw, 'network', chunks, {})
        self.assertEqual([node['status'] for node in output['nodes']],
                         ['uncertain', 'uncertain', 'supported', 'uncertain'])
        self.assertEqual([node['source_ids'] for node in output['nodes']], [['ref']] * 3 + [['short']])
        self.assertTrue(output['sources'][1]['attributed'])

    def test_quoted_qualifiers_and_reported_account_survive_literal_matching(self):
        from backend.case_visualization import _ai_document

        claim = '合同已解除'
        cases = [
            ('被告称，就合同履行一事，合同已解除。', None, 'uncertain', None),
            ('裁判文书中的被告答辩意见为：合同已解除。', claim, 'uncertain', 'attributed'),
            ('被告称：\n合同已解除。', claim, 'uncertain', 'attributed'),
            ('“合同已解除”系被告的主张。', None, 'uncertain', None),
            ('“合同已解除”系被告的主张。', claim, 'uncertain', 'attributed'),
            ('鉴定结论为合同已解除。', None, 'uncertain', None),
            ('法院未认定合同已解除。', claim, 'uncertain', 'qualified'),
            ('被告称合同已解除，但本院认定合同已解除。', None, 'supported', None),
        ]
        for original, excerpt, expected, flag in cases:
            with self.subTest(original=original, excerpt=excerpt):
                chunks = [{'id': 'p', 'path': '匿名裁判文书.pdf', 'locator': '第 1 页', 'text': original}]
                document = {'title': '合同解除争议', 'layout': 'network',
                            'nodes': [{'id': 'contract', 'label': claim, 'status': 'supported', 'source_ids': ['ref']}],
                            'sources': [{'id': 'ref', 'chunk_id': 'p', 'quote': excerpt or original}]}
                result = _ai_document(document, 'network', chunks, {})
                self.assertEqual(result['nodes'][0]['status'], expected)
                if flag:
                    self.assertTrue(result['sources'][0][flag])
                    self.assertEqual(result['sources'][0]['quote'], excerpt)

        for original, expected in (
            ('被告称，就涉案付款一事，甲方支付乙方100元。', 'uncertain'),
            ('本院查明，甲方未向乙方支付100元。', 'uncertain'),
            ('甲方拒绝向乙方支付100元。', 'uncertain'),
            ('甲方应当向乙方支付100元。', 'uncertain'),
            ('甲方承诺向乙方支付100元。', 'uncertain'),
            ('如对方交付合格货物，甲方向乙方支付100元。', 'uncertain'),
            ('本院查明，甲方已向乙方支付100元。', 'supported'),
        ):
            with self.subTest(original=original):
                chunks = [{'id': 'p', 'path': '匿名裁判文书.pdf', 'locator': '第 1 页', 'text': original}]
                graph = {'title': '付款方向', 'layout': 'network',
                         'nodes': [{'id': 'a', 'label': '甲方'}, {'id': 'b', 'label': '乙方'}],
                         'edges': [{'id': 'payment', 'from': 'a', 'to': 'b', 'label': '支付100元',
                                    'status': 'supported', 'source_ids': ['ref']}],
                         'sources': [{'id': 'ref', 'chunk_id': 'p', 'quote': original}]}
                result = _ai_document(graph, 'network', chunks, {})
                self.assertEqual(result['edges'][0]['status'], expected)

    def test_pilot_confirmation_distinguishes_currency_scale_and_sign(self):
        from backend.case_visualization import _cell_numbers_supported

        for value, quote, expected in (
            ('人民币100', 'USD 100', False),
            ('100元', '金额 USD 100', False),
            ('100元', '金额100万', False),
            ('100', '-100', False),
            ('USD 100', '已支付100美元', True),
            ('USD 100', '金额为HK$100', False),
            ('100 元', '金额为￥100', True),
            ('-100', '负100', True),
            ('100元', '表格第2列记录100', True),
            ('2025年5月', '2025年5月6日', True),
        ):
            with self.subTest(value=value, quote=quote):
                self.assertEqual(_cell_numbers_supported(value, quote), expected)

    def test_pilot_amount_cannot_be_supported_by_a_clipped_number(self):
        from backend.case_visualization import _ai_document, cell_grounding

        original = '甲方主张已支付2100元。乙方支付100元。'
        chunks = [{'id': 'p', 'path': '付款记录.pdf', 'locator': '第 1 页', 'text': original}]
        document = {'title': '付款金额', 'layout': 'comparison',
                    'columns': [{'id': 'item', 'label': '事项'}, {'id': 'a', 'label': '甲方'}, {'id': 'b', 'label': '乙方'}],
                    'rows': [{'id': 'payment', 'cells': ['付款', '100元', '100元'], 'status': 'supported',
                              'cell_source_ids': {'a': ['cut'], 'b': ['exact']}}],
                    'sources': [{'id': 'cut', 'chunk_id': 'p', 'quote': '100元'},
                                {'id': 'exact', 'chunk_id': 'p', 'quote': '乙方支付100元'}]}
        result = _ai_document(document, 'comparison', chunks, {}, cell_pilot=True)
        self.assertEqual(result['rows'][0]['status'], 'uncertain')
        self.assertTrue(result['sources'][0]['attributed'])
        self.assertTrue(result['sources'][0]['number_fragment'])
        self.assertEqual(cell_grounding(result, result['rows'][0], 'a'), 'uncertain')
        self.assertEqual(cell_grounding(result, result['rows'][0], 'b'), 'supported')

    def setUp(self):
        self.vision = AsyncMock(return_value=False)
        capability = patch('backend.ai_capabilities.resolve_image_input', new=self.vision)
        capability.start()
        self.addCleanup(capability.stop)
        self.tmp = tempfile.TemporaryDirectory(prefix='stella-visualization-tests-')
        self.addCleanup(self.tmp.cleanup)
        path = Path(self.tmp.name).resolve()
        self.root = path / 'bound'
        self.root.mkdir()
        (self.root / '交易材料.txt').write_text('甲公司持有乙公司60%股权。甲公司向乙公司支付人民币100元。', encoding='utf-8')
        (self.root / '#Stella办案成果').mkdir()
        (self.root / '#Stella办案成果' / '内部草稿.txt').write_text('不应读取', encoding='utf-8')
        database = path / 'case-test.sqlite3'

        @contextmanager
        def get_db():
            connection = sqlite3.connect(database)
            connection.row_factory = sqlite3.Row
            try:
                yield connection
            finally:
                connection.close()

        self.get_db = get_db
        with get_db() as connection:
            connection.execute('CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY, title TEXT, case_type TEXT)')
            connection.executemany('INSERT INTO case_manager_cases VALUES (?, ?, ?)', [
                (1, '匿名案一', '民事'), (2, '匿名案二', '民事'), (3, '待绑定匿名案', '仲裁'),
            ])
            connection.commit()
        ensure_case_automation_schema(get_db)
        for case_id in (1, 2):
            bind_case_folder(get_db, case_id, str(self.root), self.root, self.root.stat())
        self.calls = []
        self.app = FastAPI()
        self.workflow = register_case_workflow_routes(
            self.app, get_db, path, parse_file=lambda file, _: {'content': file.read_text(encoding='utf-8')},
            call_ai=self.ai, require_action=lambda request: None,
        )
        self.client = self.enter_client()
        self.base = '/api/case-workflows/cases/1/visualizations'

    def enter_client(self):
        client = TestClient(self.app)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    async def ai(self, model, messages):
        request = json.loads(messages[-1]['content'])
        self.calls.append(request)
        if 'templates' in request:
            excerpt = request['excerpts'][0]
            answer = {'recommendations': [
                {'template_id': template, 'reason': '案卷载明股权及付款关系',
                 'chunk_id': excerpt['id'], 'quote': '甲公司持有乙公司60%股权。'}
                for template in ('equity-control', 'fund-flow')
            ]}
        elif 'template' in request:
            excerpt = request['excerpts'][0]
            answer = {'document': {
                'title': request['template']['name'], 'layout': request['template']['layout'],
                'nodes': [{'id': 'company-a', 'label': '甲公司', 'status': 'supported', 'source_ids': ['s1']},
                          {'id': 'company-b', 'label': '乙公司', 'status': 'supported', 'source_ids': ['s1']}],
                'edges': [{'id': 'relation', 'from': 'company-a', 'to': 'company-b',
                           'label': '持股90%', 'status': 'supported', 'source_ids': ['s1']}],
                'sources': [{'id': 's1', 'chunk_id': excerpt['id'], 'quote': '甲公司持有乙公司60%股权。'}],
            }}
        else:
            answer = {'operations': [{'op': 'update', 'kind': 'node', 'id': 'company-a',
                                      'fields': {'label': '甲公司（委托人）', 'status': 'manual'}}]}
        return json.dumps(answer, ensure_ascii=False), '', 'fixture-model'

    def generate(self, **fields):
        response = self.client.post(self.base + '/generate', json=fields)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['diagrams']

    def test_bound_material_recommendations_instruction_batch_and_case_scoped_storage(self):
        catalog = self.client.get(self.base).json()
        self.assertTrue(catalog['has_folder'])
        self.assertEqual([file['path'] for file in catalog['files']], ['交易材料.txt'])
        self.assertGreater(len(catalog['templates']), 40)
        self.assertFalse(self.client.get(self.base.replace('/1/', '/3/')).json()['has_folder'])
        suggested = self.client.post(self.base + '/recommend', json={}).json()
        self.assertEqual(suggested['mode'], 'materials')
        self.assertEqual(suggested['recommendations'][0]['evidence']['path'], '交易材料.txt')
        diagrams = self.generate(instruction='请生成股权和资金流两张图')
        self.assertEqual([item['template_id'] for item in diagrams], ['equity-control', 'fund-flow'])
        self.assertEqual(diagrams[0]['document']['edges'][0]['status'], 'uncertain')
        self.assertEqual(diagrams[0]['document']['sources'][0]['quote'], '甲公司持有乙公司60%股权。')
        self.assertEqual(diagrams[0]['document']['sources'][0]['version']['size'],
                         (self.root / '交易材料.txt').stat().st_size)
        self.assertTrue(diagrams[0]['document']['sources'][0]['version']['modified_at'])
        self.assertNotIn('version', self.calls[-1]['excerpts'][0])
        self.assertEqual(self.enter_client().get(self.base).json()['diagrams'], diagrams)
        other_case = self.base.replace('/1/', '/2/')
        self.assertEqual(self.client.get(other_case).json()['diagrams'], [])
        self.assertEqual(self.client.delete(other_case + '/' + diagrams[0]['id'] + '?revision=1').status_code, 404)

    def test_regeneration_reuses_saved_settings_and_preserves_the_original(self):
        (self.root / '另存材料.txt').write_text('无关案卷文字', encoding='utf-8')
        instruction = '只突出股权关系'
        original, = self.generate(template_ids=['equity-control'], paths=['交易材料.txt'], instruction=instruction)
        self.assertNotIn('generation', original)
        endpoint = self.base + '/' + original['id']
        original['document']['subtitle'] = '人工修改内容'
        saved = self.client.put(endpoint, json={'revision': 1, 'document': original['document']})
        self.assertEqual(saved.status_code, 200, saved.text)
        original = saved.json()['diagram']
        catalog = self.client.get(self.base).json()
        options = {'revision': original['revision'], 'binding_id': catalog['binding_id']}

        response = self.client.post(endpoint + '/regenerate', json=options)
        self.assertEqual(response.status_code, 200, response.text)
        regenerated, = response.json()['diagrams']
        self.assertNotEqual(regenerated['id'], original['id'])
        self.assertNotIn('generation', regenerated)
        self.assertEqual(regenerated['revision'], 1)
        self.assertEqual(self.calls[-1]['template']['id'], 'equity-control')
        self.assertEqual(self.calls[-1]['instruction'], instruction)
        self.assertEqual({item['path'] for item in self.calls[-1]['excerpts']}, {'交易材料.txt'})
        self.assertEqual(self.client.get(self.base).json()['diagrams'], [regenerated, original])
        self.assertNotIn('review', regenerated)
        calls = len(self.calls)
        stale = self.client.post(endpoint + '/regenerate', json={**options, 'revision': 1})
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.headers['X-Stella-Visualization-Conflict'], 'revision')
        self.assertEqual(len(self.calls), calls)

    def test_regeneration_does_not_expand_automatic_scope_after_new_uploads(self):
        original, = self.generate(template_ids=['equity-control'])
        (self.root / '新增材料.txt').write_text('案卷后来加入的材料', encoding='utf-8')
        token = self.client.get(self.base).json()['binding_id']
        response = self.client.post(self.base + '/' + original['id'] + '/regenerate',
                                    json={'revision': 1, 'binding_id': token})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual({item['path'] for item in self.calls[-1]['excerpts']}, {'交易材料.txt'})

    def test_legacy_regeneration_uses_only_cited_files_and_reports_fallback(self):
        original, = self.generate(template_ids=['equity-control'])
        (self.root / '新增材料.txt').write_text('案卷后来加入的材料', encoding='utf-8')
        store = next(self.root.glob('*/过程文件/visualizations-1.json'))
        store.write_text(json.dumps({'case_id': 1, 'diagrams': [original]}, ensure_ascii=False), encoding='utf-8')
        token = self.client.get(self.base).json()['binding_id']

        response = self.client.post(self.base + '/' + original['id'] + '/regenerate',
                                    json={'revision': 1, 'binding_id': token})
        self.assertEqual(response.status_code, 200, response.text)
        regenerated, = response.json()['diagrams']
        self.assertIn('原图生成设置未记录', regenerated['document']['warnings'][0])
        self.assertEqual({item['path'] for item in self.calls[-1]['excerpts']}, {'交易材料.txt'})
        self.assertEqual(self.client.get(self.base).json()['diagrams'], [regenerated, original])

    def test_ai_patch_keeps_unsaved_manual_position_text_and_rejects_stale_changes(self):
        diagram, = self.generate(template_ids=['equity-control'])
        url = self.base + '/' + diagram['id']
        document = diagram['document']
        document['nodes'][1].update(label='乙公司（人工复核）', x=412, y=233)
        response = self.client.post(url + '/revise', json={
            'revision': 1, 'document': document, 'instruction': '把选中的节点改成甲公司（委托人）',
            'target': {'kind': 'node', 'id': 'company-a'},
        })
        self.assertEqual(response.status_code, 200, response.text)
        amended = response.json()['diagram']
        self.assertEqual(amended['revision'], 2)
        self.assertEqual(amended['document']['nodes'][0]['label'], '甲公司（委托人）')
        self.assertEqual(amended['document']['nodes'][1]['label'], '乙公司（人工复核）')
        self.assertEqual(amended['document']['nodes'][1]['status'], 'manual')
        self.assertEqual([amended['document']['nodes'][1][field] for field in ('x', 'y')], [412, 233])
        stale = self.client.put(url, json={'revision': 1, 'document': document})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.headers['X-Stella-Visualization-Conflict'], 'revision')
        self.assertNotIn('version', self.calls[-1]['document']['sources'][0])
        self.assertEqual(self.client.delete(url + '?revision=1').status_code, 409)
        self.assertEqual(self.client.delete(url + '?revision=2').status_code, 200)
        self.assertEqual(self.client.get(self.base).json()['diagrams'], [])

    def test_semantic_node_types_survive_edits_without_changing_fact_grounding(self):
        async def model(model, messages):
            payload = json.loads(messages[-1]['content'])
            if 'template' not in payload:
                return json.dumps({'operations': [{'op': 'update', 'kind': 'node', 'id': 'a',
                                                   'fields': {'type': 'generic'}}]}), '', 'fixture'
            chunk = payload['excerpts'][0]
            return json.dumps({'document': {
                'title': '关系图', 'layout': 'network',
                'nodes': [{'id': 'a', 'label': '甲公司', 'type': 'subject', 'status': 'supported', 'source_ids': ['r']},
                          {'id': 'b', 'label': '乙公司', 'status': 'supported', 'source_ids': ['r']}],
                'edges': [{'id': 'ab', 'from': 'a', 'to': 'b', 'label': '持有60%股权', 'direction': 'both',
                           'status': 'supported', 'source_ids': ['r']}],
                'sources': [{'id': 'r', 'chunk_id': chunk['id'], 'quote': '甲公司持有乙公司60%股权。'}],
            }}), '', 'fixture'

        self.workflow.call_ai = model
        diagram, = self.generate(template_ids=['party-relationships'])
        document = diagram['document']
        url = self.base + '/' + diagram['id']
        self.assertEqual(document['nodes'][0]['type'], 'subject')
        self.assertNotIn('type', document['nodes'][1])
        self.assertEqual(document['edges'][0]['direction'], 'both')
        self.assertEqual(document['edges'][0]['status'], 'uncertain')

        document['nodes'][1]['type'] = 'subject'
        document['edges'][0]['direction'] = 'forward'
        saved = self.client.put(url, json={'revision': 1, 'document': document})
        self.assertEqual(saved.status_code, 200, saved.text)
        document = saved.json()['diagram']['document']
        self.assertEqual(document['nodes'][1]['type'], 'subject')
        self.assertEqual(document['nodes'][1]['status'], 'supported')
        self.assertEqual(document['edges'][0]['status'], 'manual')
        self.assertEqual(document['edges'][0]['source_ids'], ['r'])
        revised = self.client.post(url + '/revise', json={'revision': 2, 'document': document,
            'instruction': '将选中节点显示为其他类型', 'target': {'kind': 'node', 'id': 'a'}})
        self.assertEqual(revised.status_code, 200, revised.text)
        node = self.client.get(self.base).json()['diagrams'][0]['document']['nodes'][0]
        self.assertEqual((node['type'], node['status'], node['source_ids']), ('generic', 'supported', ['r']))

    def test_overview_accepts_ai_type_aliases_and_refinement_can_highlight_three_parties(self):
        async def model(model, messages):
            payload = json.loads(messages[-1]['content'])
            if 'template' not in payload:
                return json.dumps({'operations': [
                    {'op': 'update', 'kind': 'node', 'id': node_id,
                     'fields': {'emphasis_style': '加粗边框', 'type': '当事人'}}
                    for node_id in ('a', 'b', 'c')
                ]}), '', 'fixture'
            chunk = payload['excerpts'][0]
            return json.dumps({'document': {
                'title': '三方交易概况', 'layout': 'network',
                'nodes': [{'id': 'a', 'label': '甲公司', 'type': 'Party', 'status': 'supported', 'source_ids': ['r']},
                          {'id': 'b', 'label': '乙公司', 'type': '主体', 'status': 'supported', 'source_ids': ['r']},
                          {'id': 'c', 'label': '丙公司', 'type': 'other-model-specific-type'}],
                'edges': [{'id': 'ab', 'from': 'a', 'to': 'b', 'label': '持有60%股权',
                           'status': 'supported', 'source_ids': ['r']}],
                'sources': [{'id': 'r', 'chunk_id': chunk['id'], 'quote': '甲公司持有乙公司60%股权。'}],
            }}), '', 'fixture'

        self.workflow.call_ai = model
        diagram, = self.generate(template_ids=['case-overview'])
        document = diagram['document']
        nodes = {node['id']: node for node in document['nodes']}
        self.assertEqual([nodes[key]['type'] for key in ('a', 'b')], ['subject', 'subject'])
        self.assertNotIn('type', nodes['c'])
        url = self.base + '/' + diagram['id']
        revised = self.client.post(url + '/revise', json={
            'revision': diagram['revision'], 'document': document,
            'instruction': '用加粗边框突出甲、乙、丙三方',
        })
        self.assertEqual(revised.status_code, 200, revised.text)
        updated = self.client.get(self.base).json()['diagrams'][0]['document']
        self.assertEqual(len(updated['nodes']), 3)
        for node in updated['nodes']:
            self.assertTrue(node['emphasis'])
            self.assertEqual(node['emphasis_style'], 'outline')
            self.assertEqual(node['type'], 'subject')
            self.assertEqual((node['status'], node['source_ids']),
                             (nodes[node['id']]['status'], nodes[node['id']]['source_ids']))
        self.assertEqual(updated['edges'], document['edges'])
        self.assertEqual(updated['sources'], document['sources'])

    def test_ai_completion_cannot_overwrite_a_faster_human_edit(self):
        diagram, = self.generate(template_ids=['equity-control'])
        url = self.base + '/' + diagram['id']
        started, proceed = threading.Event(), threading.Event()

        async def delay(*args):
            started.set()
            while not proceed.is_set():
                await asyncio.sleep(0.01)
            return await self.ai(*args)

        self.workflow.call_ai = delay
        outcome = []
        operation = threading.Thread(target=lambda: outcome.append(self.client.post(url + '/revise', json={
            'revision': 1, 'document': diagram['document'], 'instruction': '修改甲公司',
            'target': {'kind': 'node', 'id': 'company-a'},
        })))
        operation.start()
        try:
            self.assertTrue(started.wait(5))
            diagram['document']['subtitle'] = '第二个编辑窗口已保存'
            saved = self.client.put(url, json={'revision': 1, 'document': diagram['document']})
            self.assertEqual(saved.status_code, 200, saved.text)
        finally:
            proceed.set()
            operation.join(5)
        self.assertEqual(outcome[0].status_code, 409)
        self.assertEqual(self.client.get(self.base).json()['diagrams'][0], saved.json()['diagram'])

    def test_regeneration_rechecks_revision_before_adding_a_new_diagram(self):
        original, = self.generate(template_ids=['equity-control'])
        endpoint = self.base + '/' + original['id']
        token = self.client.get(self.base).json()['binding_id']
        responses = []

        async def edit_during_generation(*args):
            edited = dict(original['document'], subtitle='另一窗口的修改')
            fields = {'revision': 1, 'binding_id': token, 'document': edited}
            saved = await asyncio.get_running_loop().run_in_executor(None, lambda: self.client.put(endpoint, json=fields))
            responses.append(saved)
            return await self.ai(*args)

        self.workflow.call_ai = edit_during_generation
        regenerated = self.client.post(endpoint + '/regenerate', json={'revision': 1, 'binding_id': token})
        self.assertEqual(responses[0].status_code, 200, responses[0].text)
        self.assertEqual(regenerated.status_code, 409, regenerated.text)
        self.assertEqual(regenerated.headers['X-Stella-Visualization-Conflict'], 'revision')
        self.assertEqual(self.client.get(self.base).json()['diagrams'], [responses[0].json()['diagram']])

    def test_model_cannot_modify_a_different_target_or_publish_after_rebinding(self):
        diagram, = self.generate(template_ids=['equity-control'])
        url = self.base + '/' + diagram['id']
        result = self.client.post(url + '/revise', json={'revision': 1, 'document': diagram['document'],
            'instruction': '更名', 'target': {'kind': 'node', 'id': 'company-b'}})
        self.assertEqual(result.status_code, 422)
        self.assertEqual(self.client.get(self.base).json()['diagrams'], [diagram])
        new_folder = self.root.parent / 'new-binding'
        new_folder.mkdir()

        async def rebind(*args):
            bind_case_folder(self.get_db, 1, str(new_folder), new_folder, new_folder.stat())
            return await self.ai(*args)

        self.workflow.call_ai = rebind
        changed = self.client.post(self.base + '/generate', json={'template_ids': ['equity-control']})
        self.assertEqual(changed.status_code, 409, changed.text)
        self.assertEqual(self.client.get(self.base).json()['diagrams'], [])

    def test_partial_batch_saves_valid_outputs_and_persists_coverage_warnings(self):
        (self.root / '扫描件.png').write_bytes(b'fixture image contents')
        original_parse = self.workflow.parse_file
        self.workflow.parse_file = lambda file, consent: (
            {'needs_ocr': True} if file.suffix == '.png' else original_parse(file, consent)
        )

        async def incomplete(model, messages):
            payload = json.loads(messages[-1]['content'])
            if payload.get('template', {}).get('id') == 'fund-flow':
                return '{"document":null}', '', 'fixture-model'
            return await self.ai(model, messages)

        self.workflow.call_ai = incomplete
        result = self.client.post(self.base + '/generate', json={'template_ids': ['equity-control', 'fund-flow']})
        self.assertEqual(result.status_code, 200, result.text)
        batch = result.json()
        self.assertEqual([diagram['template_id'] for diagram in batch['diagrams']], ['equity-control'])
        self.assertTrue(any('资金流向图未能生成' in warning for warning in batch['warnings']))
        persisted, = self.client.get(self.base).json()['diagrams']
        self.assertTrue(any('扫描件.png' in warning for warning in persisted['document']['warnings']))

    def test_time_layouts_save_events_when_model_also_returns_connections(self):
        from docx import Document

        filename = '起诉状（测试）.docx'
        quotes = ['2024年3月1日双方签订合同。', '2024年4月1日甲方向乙方发出催告。']
        pleading = Document()
        for quote in quotes:
            pleading.add_paragraph(quote)
        pleading.save(self.root / filename)
        edge = {'id': 'link', 'from': 'signed', 'to': 'notice', 'label': '随后'}

        async def model_with_connection(model, messages):
            payload = json.loads(messages[-1]['content'])
            excerpts = payload['excerpts']
            document = {
                'title': payload['template']['name'], 'layout': payload['template']['layout'],
                'nodes': [
                    {'id': 'signed', 'date': '2024年3月1日', 'label': '双方签订合同',
                     'status': 'supported', 'source_ids': ['s1']},
                    {'id': 'notice', 'date': '2024年4月1日', 'label': '甲方向乙方发出催告',
                     'status': 'supported', 'source_ids': ['s2']},
                ],
                'edges': [edge],
                'sources': [{'id': f's{index}', 'quote': quote,
                             'chunk_id': next(item['id'] for item in excerpts if quote in item['text'])}
                            for index, quote in enumerate(quotes, 1)],
            }
            return json.dumps({'document': document}, ensure_ascii=False), '', 'fixture-model'

        self.workflow.call_ai = model_with_connection
        drafts = self.generate(template_ids=['fact-chronology', 'limitation-periods'], paths=[filename])
        stored = self.client.get(self.base).json()
        self.assertEqual({draft['id']: draft for draft in stored['diagrams']},
                         {draft['id']: draft for draft in drafts})
        for draft in drafts:
            with self.subTest(template=draft['template_id']):
                document = draft['document']
                self.assertEqual(document['edges'], [])
                self.assertEqual([(node['id'], node['date'], node['status'], node['source_ids'])
                                  for node in document['nodes']],
                                 [('signed', '2024年3月1日', 'claimed', ['s1']),
                                  ('notice', '2024年4月1日', 'claimed', ['s2'])])
                self.assertEqual([(source['path'], source['quote']) for source in document['sources']],
                                 [(filename, quote) for quote in quotes])
                self.assertTrue(any('连接线' in warning for warning in document['warnings']))
                edited = {**document, 'edges': [edge]}
                rejected = self.client.put(f"{self.base}/{draft['id']}", json={
                    'document': edited, 'revision': draft['revision'], 'binding_id': stored['binding_id'],
                })
                self.assertEqual(rejected.status_code, 422, rejected.text)
                self.assertIn('不使用连接线', rejected.json()['detail'])

    def test_source_changed_after_model_input_prevents_publish(self):
        async def edited(*args):
            (self.root / '交易材料.txt').write_text('新案卷版本', encoding='utf-8')
            return await self.ai(*args)

        self.workflow.call_ai = edited
        result = self.client.post(self.base + '/generate', json={'template_ids': ['equity-control']})
        self.assertEqual(result.status_code, 409, result.text)
        self.assertEqual(self.client.get(self.base).json()['diagrams'], [])

    def test_material_support_checks_text_negation_relationship_direction_and_party_submission(self):
        signed = '甲公司持有乙公司60%股权。未能认定丙公司参加合同。被告辩称，丙公司在场。丙公司出资的主张并不属实。'
        (self.root / '归档摘录.txt').write_text(signed, encoding='utf-8')
        (self.root / '起诉状.txt').write_text(signed, encoding='utf-8')

        async def model(model, messages):
            payload = json.loads(messages[-1]['content'])
            chunk = payload['excerpts'][0]
            nodes = [
                {'id': 'a', 'label': '甲公司', 'status': 'supported', 'source_ids': ['r']},
                {'id': 'b', 'label': '乙公司', 'status': 'supported', 'source_ids': ['r']},
                {'id': 'c', 'label': '丙公司参加合同', 'status': 'supported', 'source_ids': ['r']},
                {'id': 'd', 'label': '丁公司', 'status': 'supported', 'source_ids': ['r']},
                {'id': 'there', 'label': '丙公司在场', 'status': 'supported', 'source_ids': ['r']},
                {'id': 'invested', 'label': '丙公司出资', 'status': 'supported', 'source_ids': ['r']},
            ]
            edges = [{'id': identity, 'from': source, 'to': destination, 'label': '持有60%股权',
                      'status': 'supported', 'source_ids': ['r']}
                     for identity, source, destination in [('forward', 'a', 'b'), ('reverse', 'b', 'a')]]
            return json.dumps({'document': {'title': '结构图', 'layout': 'tree', 'nodes': nodes, 'edges': edges,
                                             'sources': [{'id': 'r', 'chunk_id': chunk['id'], 'quote': signed}]}}), '', 'fixture'

        self.workflow.call_ai = model
        diagram, = self.generate(template_ids=['equity-control'], paths=['归档摘录.txt'])
        self.assertEqual([node['status'] for node in diagram['document']['nodes']],
                         ['supported', 'supported', 'uncertain', 'uncertain', 'uncertain', 'uncertain'])
        self.assertEqual([edge['status'] for edge in diagram['document']['edges']], ['supported', 'uncertain'])
        diagram['document']['nodes'][0]['label'] = '戊公司'
        changed = self.client.put(self.base + '/' + diagram['id'], json={'revision': 1, 'document': diagram['document']})
        self.assertEqual(changed.status_code, 200, changed.text)
        forward = changed.json()['diagram']['document']['edges'][0]
        self.assertEqual(forward['status'], 'uncertain')
        self.assertEqual(forward['source_ids'], ['r'])
        submission, = self.generate(template_ids=['equity-control'], paths=['起诉状.txt'])
        self.assertEqual(submission['document']['edges'][0]['status'], 'claimed')

    def test_manual_reference_changes_recheck_associated_graph_elements_and_ordinary_table_rows(self):
        from backend.case_visualization import _ai_document, _manual_document

        excerpts = [
            {'id': 'payment', 'path': '匿名付款记录.txt', 'locator': '第 1 段', 'text': '甲公司向乙公司支付100元。'},
            {'id': 'delivery', 'path': '匿名寄送记录.txt', 'locator': '第 1 段', 'text': '甲公司寄出通知。'},
            {'id': 'receipt', 'path': '匿名凭证.txt', 'locator': '第 1 段', 'text': '凭证记载甲公司向乙公司支付100元。'},
        ]
        refs = [{'id': item['id'], 'chunk_id': item['id'], 'quote': item['text']} for item in excerpts]
        graph = _ai_document({
            'title': '匿名往来', 'layout': 'network', 'sources': refs,
            'nodes': [{'id': 'a', 'label': '甲公司', 'status': 'supported', 'source_ids': ['payment']},
                      {'id': 'b', 'label': '乙公司', 'status': 'supported', 'source_ids': ['payment']},
                      {'id': 'c', 'label': '乙公司', 'status': 'claimed', 'source_ids': ['payment']},
                      {'id': 'd', 'label': '乙公司', 'status': 'supported', 'source_ids': ['payment']}],
            'edges': [{'id': 'pay', 'from': 'a', 'to': 'b', 'label': '支付100元',
                       'status': 'supported', 'source_ids': ['payment']}],
        }, 'network', excerpts, {})
        changed = copy.deepcopy(graph)
        for element in (changed['nodes'][1], changed['nodes'][2], changed['edges'][0]):
            element['source_ids'] = ['delivery']
        changed['nodes'][3]['source_ids'] = []
        self.assertEqual(graph['edges'][0]['status'], 'supported')
        saved = _manual_document(changed, graph)
        self.assertEqual([item['status'] for item in saved['nodes']], ['supported', 'uncertain', 'claimed', 'manual'])
        self.assertEqual(saved['edges'][0]['status'], 'uncertain')
        self.assertEqual(saved['edges'][0]['source_ids'], ['delivery'])

        table = _ai_document({
            'title': '匿名往来明细', 'layout': 'table', 'sources': refs,
            'columns': [{'id': 'fact', 'label': '事项'}, {'id': 'source', 'label': '出处'}],
            'rows': [{'id': side, 'cells': ['支付100元', ''], 'status': 'supported', 'source_ids': ['payment']}
                     for side in ('correct', 'wrong')],
        }, 'table', excerpts, {})
        self.assertEqual([item['status'] for item in table['rows']], ['supported', 'supported'])
        changed = copy.deepcopy(table)
        changed['rows'][0]['source_ids'] = ['receipt']
        changed['rows'][1]['source_ids'] = ['delivery']
        saved = _manual_document(changed, table)
        self.assertEqual([item['status'] for item in saved['rows']], ['supported', 'uncertain'])
        self.assertEqual([item['cells'][1] for item in saved['rows']], ['见本行关联出处', '见本行关联出处'])

    def test_ai_cannot_attribute_an_unsupplied_fact_to_the_user(self):
        diagram, = self.generate(template_ids=['equity-control'])
        result = self.client.post(self.base + '/' + diagram['id'] + '/revise', json={
            'revision': 1, 'document': diagram['document'], 'instruction': '调整文字排版',
            'target': {'kind': 'node', 'id': 'company-a'},
        })
        self.assertEqual(result.status_code, 200, result.text)
        node = result.json()['diagram']['document']['nodes'][0]
        self.assertEqual(node['status'], 'uncertain')
        self.assertEqual(node['source_ids'], ['s1'])

    def test_parsing_reads_a_verified_snapshot_and_leaves_no_work_copy(self):
        parsed = []
        original = self.root / '交易材料.txt'

        def parse(snapshot, consent):
            parsed.append(snapshot)
            original.write_text('案卷原件的后续修改', encoding='utf-8')
            self.assertEqual(snapshot.read_text(encoding='utf-8'), '甲公司持有乙公司60%股权。甲公司向乙公司支付人民币100元。')
            return {'content': snapshot.read_text(encoding='utf-8')}

        self.workflow.parse_file = parse
        result = self.client.post(self.base + '/generate', json={'template_ids': ['equity-control']})
        self.assertEqual(result.status_code, 422, result.text)
        self.assertEqual(self.calls, [])
        self.assertEqual(len(parsed), 1)
        self.assertNotEqual(parsed[0], original)
        self.assertFalse(parsed[0].exists())

    def test_stale_binding_selection_is_rejected_before_material_read(self):
        token = self.client.get(self.base).json()['binding_id']
        destination = self.root.parent / 'redirected'
        destination.mkdir()
        (destination / '交易材料.txt').write_text('另一份同名原件', encoding='utf-8')
        bind_case_folder(self.get_db, 1, str(destination), destination, destination.stat())
        self.assertNotEqual(token, self.client.get(self.base).json()['binding_id'])
        result = self.client.post(self.base + '/recommend', json={'paths': ['交易材料.txt'], 'binding_id': token})
        self.assertEqual(result.status_code, 409, result.text)
        self.assertNotIn('X-Stella-Visualization-Conflict', result.headers)
        self.assertEqual(self.calls, [])

    def test_corrupt_store_is_preserved_and_reported(self):
        self.generate(template_ids=['equity-control'])
        store = next(self.root.glob('*/过程文件/visualizations-1.json'))
        contents = '{"case_id":1,"diagrams":[null]}'
        store.write_text(contents, encoding='utf-8')
        result = self.client.get(self.base)
        self.assertEqual(result.status_code, 409, result.text)
        self.assertEqual(store.read_text(encoding='utf-8'), contents)

    def test_legacy_diagram_reopens_and_svg_png_exports_save_in_case(self):
        from backend.download_center import DownloadStore

        diagram, = self.generate(template_ids=['equity-control'])
        process = self.root / 'stella办案工作成果' / '过程文件'
        record = process / 'visualizations-1.json'
        legacy = process.parent / record.name
        record.rename(legacy)
        process.rmdir()
        process.write_text('同名匿名文件')
        blocked = self.client.get(self.base)
        self.assertEqual(blocked.status_code, 200, blocked.text)
        self.assertEqual(blocked.json()['diagrams'], [diagram])
        self.assertTrue(legacy.is_file())
        process.unlink()
        catalog = self.client.get(self.base)
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertEqual(catalog.json()['diagrams'], [diagram])
        self.assertTrue(record.is_file())
        self.assertFalse(legacy.exists())
        endpoint = self.base + '/' + diagram['id'] + '/export'
        params = {'revision': diagram['revision'], 'binding_id': catalog.json()['binding_id']}
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><text xml:space="preserve">Case</text></svg>'
        png = io.BytesIO()
        Image.new('RGB', (20, 20), 'white').save(png, format='PNG')
        store = DownloadStore(self.root.parent / 'exports')
        with patch('backend.download_center.get_store', return_value=store):
            self.assertEqual(self.client.post(endpoint, params={**params, 'format': 'svg', 'revision': 2},
                content=svg, headers={'Content-Type': 'image/svg+xml'}).status_code, 409)
            self.assertEqual(self.client.post(endpoint, params={**params, 'format': 'svg'},
                content=b'not SVG', headers={'Content-Type': 'image/svg+xml'}).status_code, 422)
            for format, value in (('svg', svg), ('png', png.getvalue())):
                content_type = 'image/svg+xml' if format == 'svg' else 'image/png'
                result = self.client.post(endpoint, params={**params, 'format': format, 'citations': 'true'},
                    content=value, headers={'Content-Type': content_type})
                self.assertEqual(result.status_code, 200, result.text)
                path = self.root / result.json()['path']
                self.assertEqual(path.parent, process.parent / '诉讼可视化')
                self.assertEqual(path.name, result.json()['name'])
                self.assertTrue(path.name.endswith('（含出处）.' + format))
                self.assertEqual(path.read_bytes(), value)
                self.assertTrue(store.get(result.json()['id'])['case_saved'])

    def test_binding_id_survives_service_restart_and_rejects_copied_diagram_writes(self):
        diagram, = self.generate(template_ids=['equity-control'])
        token = self.client.get(self.base).json()['binding_id']
        restarted = FastAPI()
        register_case_workflow_routes(restarted, self.get_db, self.root.parent,
            parse_file=self.workflow.parse_file, call_ai=self.ai, require_action=lambda request: None)
        with TestClient(restarted) as restarted_client:
            self.assertEqual(restarted_client.get(self.base).json()['binding_id'], token)
        copied = self.root.parent / 'copied-records'
        shutil.copytree(self.root, copied)
        bind_case_folder(self.get_db, 1, str(copied), copied, copied.stat())
        url = self.base + '/' + diagram['id']
        diagram['document']['subtitle'] = '修改说明'
        body = {'revision': 1, 'document': diagram['document'], 'binding_id': token}
        self.assertEqual(self.client.put(url, json=body).status_code, 409)
        self.assertEqual(self.client.delete(url, params={'revision': 1, 'binding_id': token}).status_code, 409)
        fresh = self.client.get(self.base).json()['binding_id']
        saved = self.client.put(url, json={**body, 'binding_id': fresh})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()['diagram']['document']['subtitle'], '修改说明')

    def test_visual_model_reads_original_image_and_keeps_unverified_provenance(self):
        self.vision.return_value = True
        Image.new('RGB', (20, 20), 'white').save(self.root / '扫描附件.png')
        model_calls = []

        def unexpected_ocr(path, consent):
            self.fail(f'Vision model must not use the text/OCR parser for {path.suffix}')

        async def model(model_id, messages):
            content = messages[-1]['content']
            model_calls.append((model_id, content))
            if isinstance(content, list):
                self.assertEqual(content[1]['type'], 'image_url')
                self.assertTrue(content[1]['image_url']['url'].startswith('data:image/jpeg;base64,'))
                return '甲公司持有乙公司60%股权。', '', model_id
            return await self.ai(model_id, messages)

        self.workflow.parse_file = unexpected_ocr
        self.workflow.call_ai = model
        self.assertTrue(self.client.get(self.base).json()['vision_capable'])
        options = {'paths': ['扫描附件.png'], 'allow_cloud_ocr': True}
        recommended = self.client.post(self.base + '/recommend', json=options)
        self.assertEqual(recommended.status_code, 200, recommended.text)
        self.assertTrue(recommended.json()['recommendations'][0]['evidence']['vision'])
        diagram, = self.generate(template_ids=['equity-control'], **options)
        source, = diagram['document']['sources']
        self.assertTrue(source['vision'])
        self.assertNotIn('ocr', source)
        self.assertIn('第 1 页（模型视觉识读，待核对）', source['locator'])
        self.assertEqual(diagram['document']['nodes'][0]['status'], 'uncertain')
        self.assertTrue(any('视觉识读' in warning for warning in diagram['document']['warnings']))
        revised = self.client.post(self.base + '/' + diagram['id'] + '/revise', json={
            **options, 'revision': 1, 'document': diagram['document'], 'instruction': '把节点改为甲公司（委托人）',
            'target': {'kind': 'node', 'id': 'company-a'},
        })
        self.assertEqual(revised.status_code, 200, revised.text)
        self.assertEqual(len(set(model_id for model_id, _ in model_calls)), 1)
        self.assertEqual(sum(isinstance(content, list) for _, content in model_calls), 3)

    def test_visual_failure_retains_only_native_pdf_pages_without_switching_to_ocr(self):
        import fitz

        self.vision.return_value = True
        image = self.root.parent / 'fixture-original.png'
        Image.new('RGB', (20, 20), 'white').save(image)
        with fitz.open() as document:
            document.new_page().insert_text((30, 40), 'Text in a native PDF page. Original contract evidence.')
            page = document.new_page()
            page.insert_image(page.rect, filename=str(image))
            document.save(self.root / '混合原件.pdf')
        calls = []

        def unexpected_ocr(path, consent):
            self.fail(f'Vision failure must not switch to OCR for {path.suffix}')

        async def model(model_id, messages):
            content = messages[-1]['content']
            calls.append(content)
            if isinstance(content, list):
                self.assertIn('第 2 页', content[0]['text'])
                raise RuntimeError('fixture visual request failed')
            return await self.ai(model_id, messages)

        self.workflow.parse_file = unexpected_ocr
        self.workflow.call_ai = model
        diagram, = self.generate(paths=['混合原件.pdf'], template_ids=['equity-control'], allow_cloud_ocr=True)
        self.assertEqual(len(calls), 2)
        self.assertEqual([(item['locator'], item['ocr'], item['vision']) for item in self.calls[-1]['excerpts']],
                         [('第 1 页', False, False)])
        self.assertTrue(any('仅保留可提取的正文' in warning for warning in diagram['document']['warnings']))

    def test_text_only_model_uses_cloud_ocr_only_after_explicit_opt_in(self):
        Image.new('RGB', (20, 20), 'white').save(self.root / '扫描原件.png')
        consents = []

        def parser(path, consent):
            consents.append(consent)
            if not consent:
                return {'needs_ocr': True}
            return {'content': '甲公司持有乙公司60%股权。', 'ocr_used': True}

        self.workflow.parse_file = parser
        self.assertFalse(self.client.get(self.base).json()['vision_capable'])
        scope = {'paths': ['扫描原件.png'], 'template_ids': ['equity-control']}
        rejected = self.client.post(self.base + '/generate', json=scope)
        self.assertEqual(rejected.status_code, 422)
        self.assertIn('需授权云端 OCR', rejected.json()['detail'])
        self.assertEqual(self.calls, [])
        diagram, = self.generate(**scope, allow_cloud_ocr=True)
        self.assertEqual(consents, [False, True])
        self.assertTrue(diagram['document']['sources'][0]['ocr'])
        self.assertNotIn('vision', diagram['document']['sources'][0])
        token = self.client.get(self.base).json()['binding_id']
        regenerated = self.client.post(self.base + '/' + diagram['id'] + '/regenerate',
                                       json={'revision': 1, 'binding_id': token})
        self.assertEqual(regenerated.status_code, 200, regenerated.text)
        self.assertEqual(consents, [False, True, True])

    def test_review_only_confirms_saved_version_and_rechecks_file_and_semantic_changes(self):
        diagram, = self.generate(template_ids=['equity-control'])
        binding = self.client.get(self.base).json()['binding_id']
        url = self.base + '/' + diagram['id']
        request = {'binding_id': binding, 'revision': diagram['revision']}
        calls = len(self.calls)

        initial = self.client.post(url + '/review', json=request)
        self.assertEqual(initial.status_code, 200, initial.text)
        self.assertEqual(initial.json()['items'][0]['state'], 'pending')
        self.assertEqual(initial.json()['sources'][0]['version_state'], 'current')
        self.assertNotIn('path', initial.json()['sources'][0])
        self.assertNotIn('quote', initial.json()['sources'][0])

        fact_title = {'target': {'kind': 'title'}, 'heading_type': 'fact'}
        pending_title = self.client.put(url + '/review', json={**request, **fact_title})
        self.assertEqual(pending_title.status_code, 200, pending_title.text)
        self.assertIn('事实陈述型标题缺少独立出处', pending_title.json()['items'][0]['warnings'])
        request['revision'] = pending_title.json()['diagram']['revision']
        self.assertEqual(self.client.put(url + '/review', json={**request, **fact_title, 'confirmed': True}).status_code, 422)

        a = {'kind': 'node', 'id': 'company-a'}
        confirmed = self.client.put(url + '/review', json={**request, 'target': a, 'confirmed': True})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        node_review = next(item for item in confirmed.json()['items'] if item['target'] == a)
        self.assertEqual(node_review['state'], 'confirmed')
        self.assertEqual(confirmed.json()['diagram']['document']['nodes'][0]['status'],
                         diagram['document']['nodes'][0]['status'])
        self.assertEqual(self.client.post(url + '/review', json=request).status_code, 409)
        request['revision'] = confirmed.json()['diagram']['revision']
        moved = confirmed.json()['diagram']['document']
        moved['nodes'][0].update(x=123, y=456)
        saved = self.client.put(url, json={**request, 'document': moved})
        self.assertEqual(saved.status_code, 200, saved.text)
        request['revision'] = saved.json()['diagram']['revision']
        latest = self.client.post(url + '/review', json=request).json()
        self.assertEqual(next(item['state'] for item in latest['items'] if item['target'] == a), 'confirmed')

        material = self.root / '交易材料.txt'
        material.write_text('替换后的匿名材料。', encoding='utf-8')
        changed = self.client.post(url + '/review', json=request).json()
        self.assertEqual(changed['sources'][0]['version_state'], 'changed')
        self.assertEqual(next(item['state'] for item in changed['items'] if item['target'] == a), 'stale')
        self.assertNotEqual(changed['version_token'], latest['version_token'])
        self.assertEqual(self.client.put(url + '/review', json={**request, 'target': a, 'confirmed': True}).status_code, 409)
        material.unlink()
        missing = self.client.post(url + '/review', json=request).json()
        self.assertEqual(missing['sources'][0]['version_state'], 'missing')
        self.assertEqual(self.client.post(url + '/review', json={**request, 'binding_id': 'a' * 32}).status_code, 409)
        self.assertEqual(self.client.post(url.replace('/cases/1/', '/cases/2/') + '/review', json=request).status_code, 409)
        self.assertEqual(len(self.calls), calls)

    def test_batch_review_records_one_revision_and_leaves_ineligible_items_pending(self):
        diagram, = self.generate(template_ids=['equity-control'], paths=['交易材料.txt'])
        payload = {'binding_id': self.client.get(self.base).json()['binding_id'], 'revision': diagram['revision']}
        endpoint = self.base + '/' + diagram['id'] + '/review'
        snapshot = self.client.post(endpoint, json=payload).json()
        expected = [item['target'] for item in snapshot['items'] if item['batch_eligible']]
        self.assertGreater(len(expected), 1)
        self.assertNotIn({'kind': 'title'}, expected)
        batch = {**payload, 'confirm_all': True, 'version_token': snapshot['version_token']}
        response = self.client.put(endpoint, json=batch)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result['confirmed_count'], len(expected))
        self.assertEqual([item['target'] for item in result['items'] if item['state'] == 'confirmed'], expected)
        self.assertEqual(result['diagram']['revision'], diagram['revision'] + 1)
        self.assertEqual(result['diagram']['document'], diagram['document'])
        self.assertEqual(self.client.put(endpoint, json=batch).status_code, 409)
        batch['revision'] = result['diagram']['revision']
        retried = self.client.put(endpoint, json=batch).json()
        self.assertEqual(retried['confirmed_count'], 0)
        self.assertEqual(retried['diagram']['revision'], batch['revision'])
        (self.root / '交易材料.txt').write_text('复核后发生变化的匿名原件', encoding='utf-8')
        self.assertEqual(self.client.put(endpoint, json=batch).status_code, 409)
        latest = self.client.post(endpoint, json=batch).json()
        self.assertTrue(all(not item['batch_eligible'] for item in latest['items']))

    def test_review_detects_replaced_file_with_preserved_size_and_modified_time(self):
        diagram, = self.generate(template_ids=['equity-control'])
        request = {'binding_id': self.client.get(self.base).json()['binding_id'], 'revision': diagram['revision']}
        target = {'kind': 'node', 'id': 'company-a'}
        url = self.base + '/' + diagram['id'] + '/review'
        initial = self.client.post(url, json=request).json()
        self.assertTrue(initial['sources'][0]['version_recorded'])
        self.assertEqual(initial['sources'][0]['version_state'], 'current')

        material = self.root / '交易材料.txt'
        previous = material.stat()
        replacement = self.root / '待替换.txt'
        replacement.write_bytes(material.read_bytes().replace(b'100', b'200'))
        os.utime(replacement, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        replacement.replace(material)
        self.assertEqual((material.stat().st_size, material.stat().st_mtime_ns),
                         (previous.st_size, previous.st_mtime_ns))
        refreshed = self.client.post(url, json=request).json()
        self.assertEqual(refreshed['sources'][0]['version_state'], 'changed')
        self.assertNotEqual(refreshed['version_token'], initial['version_token'])
        rejected = self.client.put(url, json={**request, 'target': target, 'confirmed': True})
        self.assertEqual(rejected.status_code, 409, rejected.text)

    def test_review_rechecks_title_when_text_moves_between_heading_fields(self):
        diagram, = self.generate(template_ids=['equity-control'])
        binding = self.client.get(self.base).json()['binding_id']
        url = self.base + '/' + diagram['id']
        document = {**diagram['document'], 'title': '交易关系', 'subtitle': '股权情况\n甲公司持有乙公司60%股权。'}
        initial = self.client.put(url, json={
            'binding_id': binding, 'revision': diagram['revision'], 'document': document,
        })
        self.assertEqual(initial.status_code, 200, initial.text)
        request = {'binding_id': binding, 'revision': initial.json()['diagram']['revision']}
        title = self.client.put(url + '/review', json={**request, 'target': {'kind': 'title'},
                                'heading_type': 'fact', 'source_ids': ['s1'], 'confirmed': True})
        self.assertEqual(title.status_code, 200, title.text)
        request['revision'] = title.json()['diagram']['revision']
        node = {'kind': 'node', 'id': 'company-a'}
        other = self.client.put(url + '/review', json={**request, 'target': node, 'confirmed': True})
        self.assertEqual(other.status_code, 200, other.text)
        self.assertEqual(other.json()['items'][0]['state'], 'confirmed')
        request['revision'] = other.json()['diagram']['revision']

        document.update(title='交易关系\n股权情况', subtitle='甲公司持有乙公司60%股权。')
        saved = self.client.put(url, json={**request, 'document': document})
        self.assertEqual(saved.status_code, 200, saved.text)
        request['revision'] = saved.json()['diagram']['revision']
        reopened = self.client.post(url + '/review', json=request)
        self.assertEqual(reopened.status_code, 200, reopened.text)
        self.assertEqual(reopened.json()['items'][0]['text'], title.json()['items'][0]['text'])
        self.assertEqual(reopened.json()['items'][0]['state'], 'stale')
        self.assertEqual(next(item['state'] for item in reopened.json()['items'] if item['target'] == node), 'confirmed')

    def test_review_resolves_original_preview_after_tracked_folder_rename(self):
        from backend.case_automation import _move_managed_folder
        from backend.case_files import register_case_file_routes

        register_case_file_routes(self.app, self.get_db, self.root, parse_file=None, call_ai=None,
                                  require_management=lambda request: None)
        old_folder = self.root / '材料旧目录'
        old_folder.mkdir()
        original = old_folder / '交易材料.txt'
        (self.root / original.name).rename(original)
        old_path = original.relative_to(self.root).as_posix()
        diagram, = self.generate(template_ids=['equity-control'], paths=[old_path])
        request = {'binding_id': self.client.get(self.base).json()['binding_id'], 'revision': diagram['revision']}
        url = self.base + '/' + diagram['id'] + '/review'
        initial = self.client.post(url, json=request)
        self.assertEqual(initial.status_code, 200, initial.text)
        self.assertNotIn('preview_path', initial.json()['sources'][0])
        target = {'kind': 'node', 'id': 'company-a'}
        confirmed = self.client.put(url, json={**request, 'target': target, 'confirmed': True})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        request['revision'] = confirmed.json()['diagram']['revision']

        new_folder = self.root / '材料新目录'
        _move_managed_folder(self.get_db, self.root, old_folder, new_folder, [(1, str(self.root))])
        refreshed = self.client.post(url, json=request)
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        source = refreshed.json()['sources'][0]
        self.assertEqual(source['version_state'], 'current')
        self.assertEqual(source['check_token'], initial.json()['sources'][0]['check_token'])
        item = next(item for item in refreshed.json()['items'] if item['target'] == target)
        self.assertEqual(item['state'], 'confirmed')
        self.assertEqual(source['preview_path'], (new_folder / original.name).relative_to(self.root).as_posix())
        preview_url = '/api/case-manager/cases/1/local-files/preview'
        preview = self.client.post(preview_url, json={'path': source['preview_path']})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertIn('甲公司持有乙公司60%股权。', preview.json()['content'])
        saved = self.client.get(self.base).json()['diagrams'][0]
        self.assertEqual(saved['document']['sources'][0]['path'], old_path)

    def test_review_can_compare_current_original_for_legacy_source_without_claiming_version_match(self):
        diagram, = self.generate(template_ids=['equity-control'])
        stored_path = next(self.root.glob('*/过程文件/visualizations-1.json'))
        store = json.loads(stored_path.read_text(encoding='utf-8'))
        store['diagrams'][0]['document']['sources'][0].pop('version')
        stored_path.write_text(json.dumps(store, ensure_ascii=False), encoding='utf-8')
        request = {'binding_id': self.client.get(self.base).json()['binding_id'], 'revision': diagram['revision']}
        target = {'kind': 'node', 'id': 'company-a'}
        url = self.base + '/' + diagram['id'] + '/review'
        approval = {**request, 'target': target, 'confirmed': True}
        initial = self.client.post(url, json=request).json()['sources'][0]
        self.assertFalse(initial['version_recorded'])
        unchecked = self.client.put(url, json=approval)
        self.assertEqual(unchecked.status_code, 409, unchecked.text)
        material = self.root / '交易材料.txt'
        original = material.read_text(encoding='utf-8')
        material.write_text(original + '\n新收到的匿名材料。', encoding='utf-8')
        stale_check = self.client.put(url, json={**approval, 'source_checks': {initial['id']: initial['check_token']}})
        self.assertEqual(stale_check.status_code, 409, stale_check.text)
        self.assertIn('复核期间关联原件发生变化', stale_check.json()['detail'])
        material.write_text(original, encoding='utf-8')
        current = self.client.post(url, json=request).json()['sources'][0]
        confirmed = self.client.put(url, json={**approval, 'source_checks': {current['id']: current['check_token']}})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        reviewed = confirmed.json()
        self.assertEqual(reviewed['sources'][0]['version_state'], 'unknown')
        item = next(item for item in reviewed['items'] if item['target'] == target)
        self.assertEqual(item['state'], 'confirmed')
        self.assertIn('历史引句未记录可比对的文件版本', item['warnings'])
        (self.root / '交易材料.txt').write_text('发生变化的匿名原件。', encoding='utf-8')
        refreshed = self.client.post(url, json={**request, 'revision': reviewed['diagram']['revision']}).json()
        self.assertEqual(refreshed['sources'][0]['version_state'], 'unknown')
        self.assertEqual(next(item['state'] for item in refreshed['items'] if item['target'] == target), 'stale')

    def test_ai_revision_can_reuse_source_id_from_older_metadata(self):
        diagram, = self.generate(template_ids=['equity-control'])
        stored_path = next(self.root.glob('*/过程文件/visualizations-1.json'))
        store = json.loads(stored_path.read_text(encoding='utf-8'))
        document = store['diagrams'][0]['document']
        source = document['sources'][0]
        source['version'].pop('file_fingerprint')
        stored_path.write_text(json.dumps(store, ensure_ascii=False), encoding='utf-8')

        async def ai(model, messages):
            excerpt = json.loads(messages[-1]['content'])['excerpts'][0]
            return json.dumps({'operations': [{'op': 'update', 'kind': 'node', 'id': 'company-a',
                                                'fields': {'emphasis': True}}],
                               'sources': [{'id': source['id'], 'chunk_id': excerpt['id'],
                                            'quote': source['quote']}]}), '', 'fixture'

        self.workflow.call_ai = ai
        revised = self.client.post(self.base + '/' + diagram['id'] + '/revise', json={
            'revision': diagram['revision'], 'document': document, 'instruction': '突出甲公司',
            'target': {'kind': 'node', 'id': 'company-a'}, 'paths': [source['path']],
        })
        self.assertEqual(revised.status_code, 200, revised.text)
        self.assertEqual(revised.json()['diagram']['document']['sources'], [source])

    def test_review_binds_legacy_rows_to_cells_and_limits_semantic_invalidation(self):
        async def ai(model, messages):
            prompt = json.loads(messages[-1]['content'])
            chunk = prompt['excerpts'][0]['id']
            doc = {'title': '匿名金额对照', 'layout': 'comparison',
                   'columns': [{'id': 'topic', 'label': '事项'}, {'id': 'a', 'label': '甲方'},
                               {'id': 'b', 'label': '乙方'}],
                   'rows': [{'id': 'r', 'cells': ['款项', '100元', '60%'], 'source_ids': ['payment', 'shares']}],
                   'sources': [{'id': 'payment', 'chunk_id': chunk, 'quote': '甲公司向乙公司支付人民币100元。'},
                               {'id': 'shares', 'chunk_id': chunk, 'quote': '甲公司持有乙公司60%股权。'}]}
            return json.dumps({'document': doc}, ensure_ascii=False), '', 'fixture'

        self.workflow.call_ai = ai
        diagram, = self.generate(template_ids=['claim-amounts'])
        binding = self.client.get(self.base).json()['binding_id']
        url = self.base + '/' + diagram['id']
        request = {'binding_id': binding, 'revision': diagram['revision']}
        left = {'kind': 'cell', 'id': 'r', 'column_id': 'a'}
        right = {'kind': 'cell', 'id': 'r', 'column_id': 'b'}
        initial = self.client.post(url + '/review', json=request).json()
        self.assertEqual(len({source['material_key'] for source in initial['sources']}), 1)
        left_item = next(item for item in initial['items'] if item['target'] == left)
        self.assertEqual(left_item['source_ids'], [])
        self.assertIn('仅关联本行', left_item['warnings'][0])
        rejected = self.client.put(url + '/review', json={**request, 'target': left,
                                                         'source_ids': ['shares'], 'confirmed': True})
        self.assertEqual(rejected.status_code, 422, rejected.text)
        for target, ref in ((left, 'payment'), (right, 'shares')):
            accepted = self.client.put(url + '/review', json={**request, 'target': target,
                                                             'source_ids': [ref], 'confirmed': True})
            self.assertEqual(accepted.status_code, 200, accepted.text)
            result = accepted.json()
            request['revision'] = result['diagram']['revision']
        self.assertEqual(result['diagram']['document']['rows'][0]['cell_source_ids'], {'a': ['payment'], 'b': ['shares']})
        document = result['diagram']['document']
        order = (2, 0, 1)
        document['columns'] = [document['columns'][index] for index in order]
        document['rows'][0]['cells'] = [document['rows'][0]['cells'][index] for index in order]
        moved = self.client.put(url, json={**request, 'document': document})
        self.assertEqual(moved.status_code, 200, moved.text)
        request['revision'] = moved.json()['diagram']['revision']
        rearranged = self.client.post(url + '/review', json=request).json()['items']
        self.assertTrue(all(item['state'] == 'confirmed' for item in rearranged if item['target'] in (left, right)))
        self.assertEqual({item['target']['column_id'] for item in rearranged if item['target']['kind'] == 'cell'}, {'a', 'b'})
        document = moved.json()['diagram']['document']
        document['columns'][0]['label'] = '乙方新表头'
        saved = self.client.put(url, json={**request, 'document': document})
        self.assertEqual(saved.status_code, 200, saved.text)
        request['revision'] = saved.json()['diagram']['revision']
        items = self.client.post(url + '/review', json=request).json()['items']
        self.assertEqual(next(item['state'] for item in items if item['target'] == left), 'confirmed')
        self.assertEqual(next(item['state'] for item in items if item['target'] == right), 'stale')

    def test_review_rechecks_row_support_when_cell_source_changes(self):
        alternate_path = '其他金额.txt'
        (self.root / alternate_path).write_text('另有付款2100元。某项目金额100万。另一项目金额USD 100。余额为-100。',
                                               encoding='utf-8')

        async def ai(model, messages):
            excerpts = {chunk['path']: chunk['id'] for chunk in json.loads(messages[-1]['content'])['excerpts']}
            excerpt = excerpts['交易材料.txt']
            return json.dumps({'document': {
                'title': '匿名金额对照', 'layout': 'comparison',
                'columns': [{'id': 'topic', 'label': '事项'}, {'id': 'a', 'label': '付款'},
                            {'id': 'b', 'label': '持股'}],
                'rows': [{'id': 'r', 'cells': ['交易', '100元', '60%'], 'status': 'supported',
                          'cell_source_ids': {'a': ['payment'], 'b': ['shares']}}],
                'sources': [{'id': 'payment', 'chunk_id': excerpt, 'quote': '甲公司向乙公司支付人民币100元。'},
                            {'id': 'shares', 'chunk_id': excerpt, 'quote': '甲公司持有乙公司60%股权。'},
                            {'id': 'clipped', 'chunk_id': excerpts[alternate_path], 'quote': '100元'},
                            {'id': 'wrong-unit', 'chunk_id': excerpts[alternate_path], 'quote': '某项目金额100万。'},
                            {'id': 'wrong-currency', 'chunk_id': excerpts[alternate_path], 'quote': '另一项目金额USD 100。'},
                            {'id': 'wrong-sign', 'chunk_id': excerpts[alternate_path], 'quote': '余额为-100。'}],
            }}, ensure_ascii=False), '', 'fixture'

        self.workflow.call_ai = ai
        diagram, = self.generate(template_ids=['claim-amounts'])
        self.assertEqual(diagram['document']['rows'][0]['status'], 'supported')
        self.assertTrue(diagram['document']['sources'][2]['number_fragment'])
        binding = self.client.get(self.base).json()['binding_id']
        url = self.base + '/' + diagram['id'] + '/review'
        request = {'binding_id': binding, 'revision': diagram['revision']}
        right = {'kind': 'cell', 'id': 'r', 'column_id': 'b'}
        confirmed = self.client.put(url, json={**request, 'target': right, 'confirmed': True})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        request['revision'] = confirmed.json()['diagram']['revision']
        left = {'kind': 'cell', 'id': 'r', 'column_id': 'a'}
        for wrong_source in ('clipped', 'wrong-unit', 'wrong-currency', 'wrong-sign'):
            rejected = self.client.put(url, json={**request, 'target': left,
                                                   'source_ids': [wrong_source], 'confirmed': True})
            self.assertEqual(rejected.status_code, 422, rejected.text)
        saved = self.client.put(url, json={**request, 'target': left, 'source_ids': ['shares']})
        self.assertEqual(saved.status_code, 200, saved.text)
        result = saved.json()
        self.assertEqual(result['diagram']['document']['rows'][0]['status'], 'uncertain')
        left_item = next(item for item in result['items'] if item['target'] == left)
        self.assertEqual(left_item['fact_status'], 'uncertain')
        self.assertTrue(left_item['warnings'])
        self.assertEqual(next(item['state'] for item in result['items'] if item['target'] == right), 'confirmed')

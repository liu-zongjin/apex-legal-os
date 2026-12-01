"""Case-scoped manuscript routes with anonymous folders and a deterministic model."""
import asyncio
import json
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
        store = next(self.root.glob('*/visualizations-1.json'))
        contents = '{"case_id":1,"diagrams":[null]}'
        store.write_text(contents, encoding='utf-8')
        result = self.client.get(self.base)
        self.assertEqual(result.status_code, 409, result.text)
        self.assertEqual(store.read_text(encoding='utf-8'), contents)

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

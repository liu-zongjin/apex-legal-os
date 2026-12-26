import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import case_intake


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / 'contract.txt').write_text('甲公司与乙公司签署合同。', encoding='utf-8')
        (self.root / 'nested').mkdir()
        (self.root / 'nested' / 'notice.txt').write_text('案号为（2026）某1号。', encoding='utf-8')
        self.calls = []
        self.models = []
        async def model(model, messages):
            self.models.append(model)
            self.calls.append(messages)
            return json.dumps({'parties': [{'name':'甲公司', 'role':'原告', 'type':'单位', 'file':'contract.txt', 'source':'甲公司与乙公司签署合同'}],
                               'questions':[{'field':'case_type','question':'案由是？','value':'合同纠纷','file':'contract.txt','source':'甲公司与乙公司签署合同'},
                                            {'field':'memo','question':'无来源','value':'不应采用','source':''},
                                            {'field':'unknown','value':'不应采用','source':'notice.txt'},
                                            {'field':'case_no','question':'案号是？','value':'伪造案号','file':'contract.txt','source':'甲公司与乙公司签署合同'},
                                            {'field':'current_stage','value':'一审','file':'notice.txt','source':'案号为（2026）某1号'}]}, ensure_ascii=False), '', model
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda path, consent: {'content':path.read_text()},
                                                call_ai=model, require_management=lambda request: None)
        self.client = TestClient(app)
        self.token = 'a' * 32
        case_intake._SESSIONS[self.token] = (self.root, __import__('time').monotonic())

    def tearDown(self):
        case_intake._SESSIONS.clear()
        self.tmp.cleanup()

    def test_only_selected_material_reaches_model_and_missing_evidence_is_filtered(self):
        response = self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('甲公司与乙公司签署合同', self.calls[0][1]['content'])
        self.assertNotIn('某1号', self.calls[0][1]['content'])
        self.assertEqual([x['field'] for x in response.json()['questions']], ['case_type'])
        self.assertEqual(response.json()['case_numbers'], [])
        self.assertEqual(response.json()['parties'][0]['name'], '甲公司')
        self.assertEqual(response.json()['parties'][0]['role'], '')

    def test_contract_labels_and_numbers_stay_out_of_procedure(self):
        text = '工程款确认书（编号：DEMO-01）甲方一：甲公司。乙方：乙公司。双方签订建设工程施工合同，乙公司完成施工，甲公司确认尚欠工程款。'
        (self.root / 'contract.txt').write_text(text, encoding='utf-8')
        proof = dict(file='contract.txt', source=text)
        reply = dict(parties=[dict(proof, name='甲公司', role='甲方一（甲方）'),
                              dict(proof, name='乙公司', material_role='乙方', role='原告')],
                     case_numbers=[dict(proof, case_no='DEMO-01')])
        with patch.object(case_intake, '_answer_complete_files', new_callable=AsyncMock) as ai:
            ai.return_value = json.dumps(reply, ensure_ascii=False), None, 'fixture', None, None
            result = self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']}).json()
            self.assertIn('主要义务', ai.call_args.args[0])
        self.assertEqual([(p['role'],p['material_role']) for p in result['parties']], [('', '甲方一（甲方）'), ('', '乙方')])
        self.assertEqual(result['case_numbers'], [])
        self.assertEqual([q['value'] for q in result['questions']], ['建设工程施工合同纠纷'])
        self.assertIn('文字层核对', result['questions'][0]['source'])

    def test_contract_hint_requires_unambiguous_content(self):
        for text in ('工程款确认书', '房屋租赁合同和买卖合同', '起诉状：前案涉及建设工程施工合同。',
                     '施工单位采购建材，供应商催收材料款，按工程款结算。'):
            with self.subTest(text=text):
                self.assertIsNone(case_intake.contract_cause_hint(text))
        self.assertEqual(case_intake.contract_cause_hint('双方签订房屋租赁合同。')[0], '房屋租赁合同纠纷')
        self.assertIsNone(case_intake.contract_cause_hint('建设工程施工合同', '建设工程分包合同纠纷'))
        for role, expected in [('原告（甲方）','原告'),('承包人（被告一）','被告一'),('原告（保全申请人）','原告（保全申请人）'),
                               ('案外人','案外人'),('仲裁被申请人','仲裁被申请人'),('出借人',''),('拟被告','')]:
            party = dict(role=role)
            case_intake.separate_intake_role(party)
            self.assertEqual(party['role'], expected)

    def test_multiple_recognized_case_numbers_are_returned_as_separate_entries(self):
        quote = '甲公司与乙公司签署合同。广州仲裁委员会、广州市越秀区人民法院处理：（2026）穗仲案字第7213号、（2026）粤0104民初14215号、（2026）粤0106民初28118号'
        (self.root / 'contract.txt').write_text(quote, encoding='utf-8')
        async def model(_model, _messages):
            return json.dumps({'parties': [], 'case_numbers': [
                {'case_no':'（2026）穗仲案字第7213号','court':'广州仲裁委员会','number_type':'仲裁','file':'contract.txt','source':quote},
                {'case_no':'（2026）粤0104民初14215号','court':'广州市越秀区人民法院','number_type':'一审','file':'contract.txt','source':quote},
                {'case_no':'（2026）粤0106民初28118号','file':'contract.txt','source':quote}],
                'questions':[{'field':'case_no','question':'案号是？','value':'（2026）穗仲案字第7213号、（2026）粤0104民初14215号、伪造案号','file':'contract.txt','source':quote},
                             {'field':'court','question':'受理机构？','value':'广州市天河区人民法院','file':'contract.txt','source':quote}]}, ensure_ascii=False), '', _model
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda path, consent:{'content':path.read_text()},
                                                call_ai=model, require_management=lambda _:None)
        response = TestClient(app).post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']})
        self.assertEqual(response.status_code, 200, response.text)
        numbers = response.json()['case_numbers']
        self.assertEqual([x['case_no'] for x in numbers], ['（2026）穗仲案字第7213号', '（2026）粤0104民初14215号', '（2026）粤0106民初28118号'])
        self.assertEqual([x['court'] for x in numbers], ['广州仲裁委员会', '广州市越秀区人民法院', ''])
        self.assertEqual([x['number_type'] for x in numbers], ['仲裁', '一审', ''])
        self.assertEqual(response.json()['questions'], [])

    def test_cause_stage_and_institution_use_material_and_catalog(self):
        content = ('原告（保全申请人）：甲公司\n被告（案外人）：乙公司\n'
                   '现依法提起执行异议之诉，请求准许继续保全查封。荔湾区法院作出（2026）粤0103执异79号裁定。\n'
                   '此致广州市荔湾区人民法院')
        (self.root / 'contract.txt').write_text(content, encoding='utf-8')
        async def model(name, messages):
            return json.dumps({'parties': [], 'case_numbers': [
                {'case_no':'（2026）粤0103执异79号','court':'荔湾区法院','number_type':'执行异议（历史案件）',
                 'file':'contract.txt','source':'荔湾区法院作出（2026）粤0103执异79号裁定'}],
                'questions': [
                    {'field':'case_type','value':'执行异议之诉（要求继续保全）','file':'contract.txt','source':'现依法提起执行异议之诉'},
                    {'field':'current_stage','value':'一审起诉（民事起诉状）','file':'contract.txt','source':'现依法提起执行异议之诉'}]}, ensure_ascii=False), '', name
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda path, consent:{'content':path.read_text()},
                                                call_ai=model, require_management=lambda _:None)
        response = TestClient(app).post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result['case_numbers'][0]['court'], '广州市荔湾区人民法院')
        self.assertEqual(result['case_numbers'][0]['number_type'], '执行异议')
        self.assertEqual({q['field']:q['value'] for q in result['questions']},
                         {'case_type':'申请执行人执行异议之诉','current_stage':'一审'})

    def test_prior_contract_cause_does_not_replace_current_objection_suit(self):
        content = ('民事起诉状\n原告（保全申请人）：甲公司\n被告（案外人）：乙\n'
                   '第三人（被保全人）：丙公司\n诉讼请求：\n'
                   '一、判决准许对案涉财产继续保全查封；\n二、诉讼费由被告负担。\n'
                   '事实与理由：\n原告与第三人建设工程合同纠纷一案，法院此前作出保全裁定。\n'
                   '被告申请排除执行，法院作出执行异议裁定，中止执行。原告认为原裁定错误，现依法提起本案诉讼。')
        (self.root / 'contract.txt').write_text(content, encoding='utf-8')
        messages_seen = []
        async def model(name, messages):
            messages_seen.append(messages)
            return json.dumps({'parties': [], 'questions': [{
                'field':'case_type', 'value':'建设工程合同纠纷', 'file':'contract.txt',
                'source':'原告与第三人建设工程合同纠纷一案'}]}, ensure_ascii=False), '', name
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda path, consent:{'content':path.read_text()},
                                                call_ai=model, require_management=lambda _:None)
        response = TestClient(app).post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']})
        self.assertEqual(response.status_code, 200, response.text)
        question = response.json()['questions'][0]
        self.assertEqual(question['value'], '申请执行人执行异议之诉')
        self.assertEqual(question['source_mode'], 'text')
        for excerpt in ('原告（保全申请人）', '被告（案外人）', '继续保全查封', '执行异议', '现依法提起本案诉讼'):
            self.assertIn(excerpt, question['source'])
        self.assertIn('多处原文', question['source'])
        self.assertNotIn('建设工程合同纠纷一案', question['source'])
        self.assertIn('不要把事实中提及的基础合同案件', json.dumps(messages_seen, ensure_ascii=False))

    def test_current_execution_objection_requires_capacities_relief_and_linked_suit(self):
        applicant = ('民事起诉状\n原告（保全申请人）：甲\n被告（案外人）：乙\n'
                     '诉讼请求：判决继续保全查封。\n'
                     '事实与理由：法院作出执行异议裁定，现依法提起本案诉讼。')
        outsider = ('民事起诉状\n原告（案外人）：甲\n被告（申请执行人）：乙\n'
                    '诉讼请求：判决停止对案涉财产的执行。\n'
                    '事实与理由：法院作出执行异议裁定，现依法提起本案诉讼。')
        for text, expected in ((applicant, '申请执行人执行异议之诉'), (outsider, '案外人执行异议之诉')):
            with self.subTest(expected=expected):
                cause, excerpts = case_intake._current_execution_objection(text)
                self.assertEqual(cause, expected)
                self.assertTrue(all(excerpt in text for excerpt in excerpts))
        self.assertIsNotNone(case_intake._current_execution_objection(
            applicant.replace('继续保全查封', '对不动产继续保全查封')))
        ambiguous = [
            applicant.replace('民事起诉状', '民事判决书'),
            applicant.replace('保全申请人', '当事人'),
            applicant.replace('被告（案外人）', '被告（申请执行人）'),
            applicant.replace('判决继续保全查封', '判决支付合同工程款'),
            applicant.replace('判决继续保全查封', '判决不得继续保全查封'),
            applicant.replace('判决继续保全查封', '判决不支持继续保全查封'),
            applicant.replace('判决继续保全查封', '判决继续保全查封的裁定不予执行'),
            applicant.replace('法院作出执行异议裁定，现依法提起本案诉讼', '此前提起执行异议之诉，本次就合同纠纷提起诉讼'),
            outsider.replace('判决停止对案涉财产的执行', '判决不得排除对案涉财产的执行'),
        ]
        for text in ambiguous:
            with self.subTest(text=text):
                self.assertIsNone(case_intake._current_execution_objection(text))

    def test_ocr_derived_cause_keeps_original_review_warning(self):
        (self.root / 'scan.png').write_bytes(b'fake')
        content = ('民事起诉状\n原告（保全申请人）：甲\n被告（案外人）：乙\n'
                   '诉讼请求：判决继续执行。\n事实与理由：\n'
                   '原告与第三人建设工程合同纠纷一案。执行异议裁定错误，现依法提起本案诉讼。')
        async def model(name, messages):
            return json.dumps({'questions':[{'field':'case_type','value':'建设工程合同纠纷',
                'file':'scan.png','source':'原告与第三人建设工程合同纠纷一案'}]}, ensure_ascii=False), '', name
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda *_:{'content':content,'ocr_used':True},
                                                call_ai=model, require_management=lambda _:None)
        with patch.object(case_intake, 'resolve_image_input', AsyncMock(return_value=False)):
            response = TestClient(app).post('/api/case-manager/intake/recognize',
                                            json={'session':self.token,'paths':['scan.png'],'allow_cloud_ocr':True})
        self.assertEqual(response.status_code, 200, response.text)
        question = response.json()['questions'][0]
        self.assertEqual(question['value'], '申请执行人执行异议之诉')
        self.assertEqual(question['source_mode'], 'ocr')
        self.assertIn('OCR识别文字，请核对原件，多处原文', question['source'])

    def test_ambiguous_or_unverified_values_remain_for_manual_review(self):
        self.assertEqual(case_intake._full_institution('朝阳区法院',
            '北京市朝阳区人民法院和长春市朝阳区人民法院',
            {'北京市朝阳区人民法院','长春市朝阳区人民法院'}), '')
        self.assertEqual(case_intake._full_institution('荔湾区法院', '荔湾区法院', {'广州市荔湾区人民法院'}), '')
        self.assertEqual(case_intake._full_institution('荔湾区法院', '荔湾区法院，广州市荔湾区人民法院',
            {'荔湾区法院','广州市荔湾区人民法院'}), '广州市荔湾区人民法院')
        self.assertEqual(case_intake._full_institution('荔湾区人民法院', '荔湾区人民法院', {'荔湾区人民法院'}), '')
        content = '甲公司与乙公司签署合同。某法院处理（2026）某1号。'
        (self.root / 'contract.txt').write_text(content, encoding='utf-8')
        async def model(name, messages):
            return json.dumps({'parties': [], 'case_numbers': [
                {'case_no':'（2026）某1号','court':'某法院','number_type':'不明程序','file':'contract.txt','source':'某法院处理（2026）某1号'}],
                'questions':[{'field':'case_type','value':'未知案件类型（说明）','file':'contract.txt','source':'甲公司与乙公司签署合同'}]}, ensure_ascii=False), '', name
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda path, consent:{'content':path.read_text()},
                                                call_ai=model, require_management=lambda _:None)
        result = TestClient(app).post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']}).json()
        self.assertEqual(result['case_numbers'][0]['court'], '')
        self.assertEqual(result['case_numbers'][0]['court_hint'], '某法院')
        self.assertEqual(result['case_numbers'][0]['number_type'], '')
        self.assertEqual(result['questions'][0]['value'], '')
        self.assertEqual(result['questions'][0]['unmatched_value'], '未知案件类型（说明）')

    def test_legacy_combined_case_number_value_is_split_into_separate_entries(self):
        (self.root / 'contract.txt').write_text('甲公司与乙公司签署合同。（2026）穗仲案字第7213号、（2026）粤0104民初14215号。', encoding='utf-8')
        async def model(_model, _messages):
            return json.dumps({'parties': [], 'questions': [
                {'field':'case_no','question':'案号是？','value':'（2026）穗仲案字第7213号、（2026）粤0104民初14215号','file':'contract.txt','source':'（2026）穗仲案字第7213号、（2026）粤0104民初14215号'},
                {'field':'court','question':'受理机构？','value':'广州市越秀区人民法院','file':'contract.txt','source':'（2026）穗仲案字第7213号、（2026）粤0104民初14215号'}]}, ensure_ascii=False), '', _model
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda path, consent:{'content':path.read_text()},
                                                call_ai=model, require_management=lambda _:None)
        response = TestClient(app).post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']})
        self.assertEqual(response.status_code, 200, response.text)
        numbers = response.json()['case_numbers']
        self.assertEqual([x['case_no'] for x in numbers], ['（2026）穗仲案字第7213号', '（2026）粤0104民初14215号'])
        self.assertEqual([x['court'] for x in numbers], ['', ''])
        self.assertEqual(response.json()['questions'], [])

    def test_recognition_uses_purpose_model_and_follows_default_when_unset(self):
        from backend import ai_config
        with patch.object(ai_config, 'AI_PREFS_PATH', self.root / 'preferences.json'):
            ai_config.save_ai_prefs({'default_model':'deepseek-v4-pro', 'purpose_models':{'case_intake':'deepseek-flash'}})
            response = self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.models[-1], 'deepseek-flash')
            ai_config.save_ai_prefs({'default_model':'deepseek-v4-pro', 'purpose_models':{}})
            response = self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.models[-1], 'deepseek-v4-pro')

    def test_outside_and_unselected_paths_are_rejected(self):
        (self.root / 'link.txt').symlink_to(self.root / 'contract.txt')
        for path in ('../outside.txt', 'link.txt', '/etc/passwd'):
            response = self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':[path]})
            self.assertEqual(response.status_code, 400, path)
        self.assertFalse(self.calls)

    def test_ocr_requires_consent_and_no_model_call_before_consent(self):
        (self.root / 'scan.png').write_bytes(b'image')
        with patch.object(case_intake, 'resolve_image_input', AsyncMock(return_value=False)), \
             patch.object(case_intake, '_parse_ai_file', return_value={'needs_ocr':True, 'content':''}):
            response = self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['scan.png']})
        self.assertEqual(response.json()['consent_required'], ['scan.png'])
        self.assertFalse(self.calls)

    def test_text_pdf_uses_no_vision_probe_and_sends_complete_native_text(self):
        import fitz
        pdf = fitz.open()
        for text in ('FIRST_PAGE_NATIVE_TEXT', 'SECOND_PAGE_NATIVE_TEXT'):
            pdf.new_page().insert_text((50, 60), text)
        pdf.save(self.root / 'text.pdf'); pdf.close()
        with patch.object(case_intake, 'resolve_image_input', AsyncMock(side_effect=AssertionError('unneeded capability probe'))):
            response = self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['text.pdf']})
        self.assertEqual(response.status_code, 200, response.text)
        payload = json.dumps(self.calls, ensure_ascii=False)
        self.assertIn('FIRST_PAGE_NATIVE_TEXT', payload)
        self.assertIn('SECOND_PAGE_NATIVE_TEXT', payload)
        self.assertNotIn('image_url', payload)

    def test_mixed_pdf_uses_native_text_and_only_scanned_page_as_image(self):
        import fitz, io
        from PIL import Image
        buf = io.BytesIO(); Image.new('RGB', (400, 400), 'white').save(buf, format='PNG')
        pdf = fitz.open()
        pdf.new_page().insert_text((50, 60), 'NATIVE_CONTRACT_DETAILS')
        pdf.new_page().insert_image(fitz.Rect(0, 0, 400, 400), stream=buf.getvalue())
        pdf.save(self.root / 'mixed.pdf'); pdf.close()
        calls = []
        async def vision(model, messages):
            calls.append(messages)
            return json.dumps({'parties':[{'name':'甲公司','role':'原告','type':'单位','file':'mixed.pdf','page':2,'source':'原告甲公司'}],
                'questions':[{'field':'case_no','question':'案号是？','value':'（2026）某1号','file':'mixed.pdf','page':2,'source':'案号（2026）某1号'},
                             {'field':'current_stage','value':'一审','file':'mixed.pdf','page':5,'source':'一审案件'}]},ensure_ascii=False), '', model
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda *_: self.fail('OCR must not run'), call_ai=vision, require_management=lambda _:None)
        with patch.object(case_intake, 'resolve_image_input', AsyncMock(return_value=True)):
            response = TestClient(app).post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['mixed.pdf']})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['parties'][0]['source_mode'], 'vision')
        self.assertIn('第 2 页，模型视觉识别，请核对原件', response.json()['parties'][0]['source'])
        self.assertEqual([x['field'] for x in response.json()['questions']], [])
        numbers = response.json()['case_numbers']
        self.assertEqual([x['case_no'] for x in numbers], ['（2026）某1号'])
        self.assertEqual(numbers[0]['source_mode'], 'vision')
        self.assertIn('NATIVE_CONTRACT_DETAILS', json.dumps(calls, ensure_ascii=False))
        images = [block for message in calls[0] if isinstance(message['content'],list) for block in message['content'] if block['type']=='image_url']
        self.assertEqual(len(images), 1)
        self.assertNotIn('base64', response.text)

    def test_unavailable_vision_falls_back_to_ocr_only_after_explicit_consent(self):
        (self.root / 'scan.png').write_bytes(b'fake')
        calls = []
        async def parse(_parser, path, consent):
            calls.append(consent)
            return {'content':'甲公司与乙公司签署合同。'} if consent else {'needs_ocr':True}
        with patch.object(case_intake, 'resolve_image_input', AsyncMock(return_value=False)), \
             patch.object(case_intake, '_parse_ai_file', side_effect=parse):
            pending = self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['scan.png'],'allow_cloud_ocr':'false'})
            self.assertEqual(pending.json()['consent_required'], ['scan.png'])
            result = self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['scan.png'],'allow_cloud_ocr':True})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(calls, [False, True])

    def test_material_changed_during_reading_discards_the_result(self):
        async def change_file(model, messages):
            (self.root / 'contract.txt').write_text('材料已经更改', encoding='utf-8')
            return '{"parties":[],"questions":[]}', '', model
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda path, consent:{'content':path.read_text()},
                                                call_ai=change_file, require_management=lambda _:None)
        response = TestClient(app).post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']})
        self.assertEqual(response.status_code, 409)
        self.assertIn('发生变化', response.json()['detail'])

    def test_ocr_text_is_labeled_for_original_review(self):
        (self.root / 'scan.png').write_bytes(b'fake')
        async def model(name, messages):
            return json.dumps({'parties':[{'name':'甲公司','file':'scan.png','source':'原告甲公司'}]}, ensure_ascii=False), '', name
        app = FastAPI()
        case_intake.register_case_intake_routes(app, parse_file=lambda *_:{'content':'原告甲公司','ocr_used':True},
                                                call_ai=model, require_management=lambda _:None)
        with patch.object(case_intake, 'resolve_image_input', AsyncMock(return_value=False)):
            response = TestClient(app).post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['scan.png'],'allow_cloud_ocr':True})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['parties'][0]['source_mode'], 'ocr')
        self.assertIn('OCR识别文字，请核对原件', response.json()['parties'][0]['source'])

    def test_invalid_model_json_fails_instead_of_writing_a_case(self):
        with self.assertRaises(Exception):
            case_intake._parse_result('无法识别')

    def test_duplicate_case_title_does_not_reach_case_creation(self):
        from tests.case_manager_fixture import case_manager_client

        with tempfile.TemporaryDirectory() as directory:
            client, get_db = case_manager_client(Path(directory) / 'duplicate.db')
            self.addCleanup(client.close)
            with get_db() as conn:
                conn.execute("""INSERT INTO case_manager_cases(title,memo,created_at,updated_at)
                                VALUES ('已有案件','原始备忘','2026-01-01','2026-01-01')""")
            response = client.post('/api/case-manager/cases', json={
                'title': '已有案件', 'memo': '不同备忘', 'require_new_case': True,
            })
            self.assertEqual(response.status_code, 409)
            self.assertIn('同名案件', response.json()['detail'])
            with get_db() as conn:
                rows = conn.execute('SELECT memo FROM case_manager_cases').fetchall()
            self.assertEqual([row['memo'] for row in rows], ['原始备忘'])

    def test_invalid_session_and_too_many_files(self):
        self.assertEqual(self.client.post('/api/case-manager/intake/recognize', json={'session':'missing','paths':['contract.txt']}).status_code, 404)
        self.assertEqual(self.client.post('/api/case-manager/intake/recognize', json={'session':self.token,'paths':['contract.txt']*101}).status_code, 400)

if __name__ == '__main__':
    unittest.main()

class IntakeVisionBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_multiple_visual_batches_do_not_repeat_text_material(self):
        from backend import file_vision, ai_context, ai_input
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = []
            for index in range(3):
                path = root / f'{index}.png'; path.write_bytes(b'fixture')
                files.append({'name':path.name, 'path':path, 'relative_path':path.name, 'visual_pages':[0]})
            rows = [{'relative_path':'native.txt','display_name':'native.txt','chunk_index':0,
                     'chunk_text':'UNIQUE_NATIVE_SOURCE_CONTENT', 'locator':'第 1 页'}]
            async def run(repeat):
                captured = []
                async def model(name, messages):
                    captured.append(messages)
                    return '本批结果', '', name
                with patch.object(ai_context, 'model_budget', return_value=20000), \
                     patch.object(file_vision, 'render_page', return_value='data:image/jpeg;base64,YQ=='):
                    await file_vision.answer('提取案件信息', rows, files, 'fixture', '', model, repeat_text=repeat)
                visual = [batch for batch in captured if any(isinstance(message['content'], list) for message in batch)]
                return visual
            normal = await run(True)
            economical = await run(False)
            self.assertGreater(len(economical), 1)
            self.assertLessEqual(len(economical), len(normal))
            def occurrences(batches):
                return sum(json.dumps(batch, ensure_ascii=False).count('UNIQUE_NATIVE_SOURCE_CONTENT') for batch in batches)
            self.assertEqual(occurrences(economical), 1)
            self.assertGreater(occurrences(normal), 1)
            self.assertLess(sum(ai_input.size(batch) for batch in economical), sum(ai_input.size(batch) for batch in normal))

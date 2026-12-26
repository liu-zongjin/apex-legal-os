import asyncio
import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from fastapi import HTTPException

from backend.appearance import KEY as APPEARANCE_KEY
from backend.automated_filing import _execution_agent_address_default
from backend.execution_court import (
    EXECUTION_CASE_TYPE, _write_execution_service_address, build_execution_basis_updates, build_execution_target_update,
    _write_execution_payment_account,
    _execution_payment_bank,
    execution_case_name, execution_document_matches,
    _execution_material_destination, execution_official_check, execution_party_matches, execution_party_payload,
    execution_property_matches, execution_property_owner_evidence, resolve_basis_category, run_execution_draft,
)


class ExecutionCourtPreparationTests(unittest.TestCase):
    def setUp(self):
        self.draft = {'id': 'draft-1', 'fyid': 'court-1', 'ajlx': EXECUTION_CASE_TYPE}
        self.case = {'cah': '（2025）示01民初1号', 'cajbh': 'case-1', 'nfydm': 'court-2',
                     'cfydmTranslateText': '示例市人民法院', 'cajbs': 'case-code'}
        self.options = [{'text': '民商', 'value': '1501_11400101-1'}]
        self.facts = {'basis_type': '民商', 'basis_number': self.case['cah']}

    def test_execution_agent_address_uses_current_appearance_profile(self):
        with sqlite3.connect(':memory:') as conn:
            self.assertEqual(_execution_agent_address_default(conn), '')
            conn.execute('CREATE TABLE app_preferences (preference_key TEXT, value_json TEXT)')
            conn.execute('INSERT INTO app_preferences VALUES (?, ?)',
                         (APPEARANCE_KEY, json.dumps({'firm_address': ' 示例律所地址 '})))
            self.assertEqual(_execution_agent_address_default(conn), '示例律所地址')

    def test_execution_case_name_follows_portal_party_order(self):
        facts = {'applicants': [{'name': '示例申请人'}], 'respondents': [' 示例乙 ', '示例甲', '示例丙']}
        self.assertEqual(execution_case_name(facts), '示例申请人与示例乙、示例甲等首次执行一案')
        self.assertEqual(execution_case_name({**facts, 'respondents': []}), '')
        self.assertEqual(execution_case_name({**facts, 'respondents': [{'name': ''}]}), '')

    def test_unique_official_category_and_linked_case(self):
        original, basis = build_execution_basis_updates(self.facts, self.draft, self.options, self.case)
        self.assertEqual(original['ysajbh'], 'case-1')
        self.assertEqual(original['ysajah'], self.case['cah'])
        self.assertEqual(basis['zxyjlb'], '1501_11400101-1')
        self.assertEqual(basis['jbjg'], 'court-2')
        self.assertEqual(basis['zxyjAh'], self.case['cah'])

    def test_unmatched_case_or_ambiguous_category_is_rejected(self):
        with self.assertRaises(HTTPException):
            build_execution_basis_updates({**self.facts, 'basis_number': '其他案号'}, self.draft, self.options, self.case)
        with self.assertRaises(HTTPException):
            resolve_basis_category('民商', self.options + [{'text': '民商', 'value': '1501_11400101-2'}])
        with self.assertRaises(HTTPException):
            build_execution_basis_updates({**self.facts, 'basis_document_number': '另一文号'}, self.draft, self.options, self.case)
        with self.assertRaises(HTTPException):
            build_execution_basis_updates(self.facts, {**self.draft, 'ajlx': '民事一审'}, self.options, self.case)

    def test_reviewed_targets_preserve_decimal_amount_and_existing_basis(self):
        facts = {'execution_reason': '示例理由', 'request': '示例请求', 'target_types': '金钱给付、行为',
                 'monetary_amount': '120.50', 'target_behavior': '交付材料'}
        payload = build_execution_target_update(facts, {'id': 'basis-1', 'zxyjlb': '1501_11400101-1'})
        self.assertEqual(payload['id'], 'basis-1')
        self.assertEqual(payload['sqzxbdzl'], '1501_100279-1,1501_100279-3')
        self.assertEqual(payload['sqzxbdje'], '120.50')
        self.assertEqual(payload['sqzxbdxw'], '交付材料')
        self.assertEqual(payload['zxyjzw'], '示例理由')
        self.assertEqual(payload['zxqq'], '示例请求')

    def test_execution_materials_map_to_unique_real_template_labels(self):
        property_clue = {'name': '续封裁定及清单.pdf', 'category': 'property_clues'}
        notice = {'name': '扫描_001.pdf', 'category': 'other'}
        slots = ['执行依据文书', '被执行人财产线索（如有）', '其它材料']
        self.assertEqual(_execution_material_destination(property_clue, slots), '被执行人财产线索（如有）')
        self.assertEqual(_execution_material_destination(notice, slots), '其它材料')
        self.assertEqual(_execution_material_destination(notice, ['其他资料（如有）']), '其他资料（如有）')
        override = {**property_clue, 'official_slot': '其它材料'}
        self.assertEqual(_execution_material_destination(override, slots), '其它材料')
        self.assertEqual(_execution_material_destination(notice, slots + ['其他材料']), '')
        self.assertEqual(_execution_material_destination(property_clue, ['执行依据文书', '其他材料']), '')

    def test_only_full_property_owner_names_produce_verbatim_evidence(self):
        parties = ["示例乙公司", {"name": "示例丙公司"}]
        text = ("案情提到示例乙公司及其法定代表人。\n"
                "所有权人：示例丙公司第一分公司\n"
                "继续查封被申请人示例乙公司、示例\n丙公司名下财产。")
        self.assertEqual(execution_property_owner_evidence(text, parties),
                         ["继续查封被申请人示例乙公司、示例\n丙公司名下"])

    def test_ambiguous_target_and_unselected_amount_stop_preparation(self):
        facts = {'execution_reason': '示例理由', 'request': '示例请求'}
        for extra in ({'target_types': '未知类型'}, {'monetary_amount': '120.50'},
                      {'target_types': '金钱给付', 'monetary_amount': '12.345'},
                      {'target_types': '行为', 'target_behavior': ''}):
            with self.subTest(extra=extra), self.assertRaises(HTTPException):
                build_execution_target_update({**facts, **extra}, {})

    def test_execution_roles_do_not_use_civil_litigation_codes(self):
        party = {'name': '示例公司', 'identity_type': 'legal_entity', 'document_number': 'TEST001'}
        applicant = execution_party_payload(party, 'applicants', self.draft)
        respondent = execution_party_payload(party, 'respondents', self.draft)
        self.assertEqual(applicant['ssdw'], '1501_100225-1')
        self.assertEqual(respondent['ssdw'], '1501_100225-2')
        with self.assertRaises(HTTPException):
            execution_party_payload(party, 'applicants', {**self.draft, 'ajlx': '1501_000001-0301'})

    def test_execution_document_types_use_official_person_codes(self):
        organisation = {'name': '示例公司', 'identity_type': 'legal_entity', 'document_number': 'TEST001',
                        'legal_representative': {'name': '示例负责人', 'document_type': '港澳居民来往内地通行证', 'document_number': 'H00000000'}}
        payload = execution_party_payload(organisation, 'applicants', self.draft)
        self.assertEqual(payload['fddbrzjlx'], '1501_000015-4')
        self.assertEqual(payload['cfddbrzjlx'], '港澳居民来往内地通行证')
        self.assertEqual(payload['fddbrzjhm'], 'H00000000')
        person = {'name': '示例个人', 'identity_type': 'natural_person', 'document_type': '公民身份号码',
                  'document_number': 'TEST002', 'gender': '男'}
        payload = execution_party_payload(person, 'respondents', self.draft)
        self.assertEqual(payload['zjlx'], '1501_000015-1')
        self.assertEqual(payload['czjlx'], '居民身份证')

    def test_unrecognised_representative_document_is_not_relabelled(self):
        party = {'name': '示例公司', 'identity_type': 'legal_entity', 'document_number': 'TEST001',
                 'legal_representative': {'document_type': '未知道类型', 'document_number': 'TEST002'}}
        with self.assertRaises(HTTPException):
            execution_party_payload(party, 'applicants', self.draft)


    def test_company_registration_and_contact_are_separate_official_fields(self):
        party = {'name': '示例公司', 'identity_type': 'legal_entity', 'document_number': 'TEST001',
                 'nationality': '中国', 'mobile': '01012345678',
                 'legal_representative': {'mobile': '13800000000'}}
        payload = execution_party_payload(party, 'applicants', self.draft)
        self.assertEqual((payload['zcdq'], payload['czcdq']), ('1501_GB0006-156', '中国'))
        self.assertEqual(payload['fddbrgddh'], '01012345678')
        self.assertNotIn('sjhm', payload)
        self.assertEqual(payload['fddbrsjhm'], '13800000000')
        self.assertTrue(execution_party_matches(payload, payload))
        self.assertFalse(execution_party_matches({**payload, 'zcdq': ''}, payload))
        self.assertFalse(execution_party_matches({**payload, 'fddbrgddh': ''}, payload))
        self.assertNotIn('fddbrgddh', execution_party_payload({**party, 'mobile': ''}, 'applicants', self.draft))


class ExecutionDraftWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='execution-draft-')
        self.addCleanup(self.temp.cleanup)
        self.application = Path(self.temp.name) / '执行申请书.pdf'
        self.basis_file = Path(self.temp.name) / '判决书.pdf'
        self.application.write_bytes(b'application')
        self.basis_file.write_bytes(b'basis')
        self.materials = [
            {'name': p.name, 'path': str(p), 'selected': True, 'readable': True, 'category': category}
            for p, category in ((self.application, 'execution_application'), (self.basis_file, 'enforcement_basis'))
        ]
        self.facts = {
            'court_name': '示例人民法院', 'basis_type': '民商', 'basis_number': '（2025）示01民初1号',
            'representation_mode': 'lawyer_agent', 'execution_reason': '示例理由', 'request': '示例请求',
            'target_types': '金钱给付', 'monetary_amount': '120.50',
            'applicants': [{'name': '示例甲公司', 'identity_type': 'legal_entity', 'document_number': 'TEST001', 'address': '示例地址', 'nationality': '中国'}],
            'respondents': [{'name': '示例乙公司', 'identity_type': 'legal_entity', 'document_number': 'TEST002', 'address': '示例地址', 'nationality': '中国'}],
            'agents': [{'name': '示例律师', 'document_number': 'ID001', 'practice_number': 'LAW001',
                        'law_firm': '示例律所', 'mobile': '13800000001', 'address': '示例代理人地址'}],
        }
        self.case = {'cah': self.facts['basis_number'], 'cajbh': 'case-1', 'nfydm': 'court-1', 'cfydmTranslateText': '示例人民法院', 'cajbs': 'case-code'}
        self.cases = [self.case]
        self.basis_options = [{'text': '民商', 'value': '1501_11400101-1'}]
        self.issuers = [{'text': '广东省示例市中级人民法院', 'value': 'court-2'}]
        self.official_case = None
        self.official_case_number = '（2026）粤01民终2号'
        self.detail = None
        self.creates = 0
        self.party_posts = 0
        self.saved = {}
        self.checkpoints = []
        self.fail_after_party = False
        self.ignore_company_phone = False
        self.fail_after_create = False
        self.fail_after_material = False
        self.generate_portal_reason = False
        self.ignore_full_reason = False
        self.fail_during_upload = None
        self.calls = []
        self.uploads = []
        self.agent_types = [{'text': '委托代理', 'value': 'fixture-delegation'},
                            {'text': '法定代理', 'value': 'fixture-statutory'}]
        self.document_types = [{'text': '居民身份证', 'value': '1501_000015-1'},
                               {'text': '港澳居民来往内地通行证', 'value': '1501_000015-4'}]

    async def checkpoint(self, state):
        self.saved = copy.deepcopy(state)
        self.checkpoints.append(self.saved)

    async def upload(self, path, court, kind):
        self.uploads.append(path)
        if path == self.fail_during_upload:
            raise TimeoutError("模拟上传过程中服务中断")
        return 'temporary-object-' + path.name

    async def api(self, method, path, payload=None):
        self.calls.append((method, path))
        payload = copy.deepcopy(payload or {})
        if path.endswith('/pz/court/tree/all'):
            return [{'text': '示例人民法院', 'value': 'court-1'}]
        if '/pz/fyinfo/' in path:
            return {'id': 'court-1', 'sfId': 'province-1', 'cs': '示例市'}
        if '/pz/fy/ajlx/' in path:
            return [{'value': EXECUTION_CASE_TYPE}]
        if path.endswith('/layy/listMz'):
            return self.basis_options
        if path.endswith('/layy/code'):
            self.assertEqual(method, 'GET')
            return {'dllx': self.agent_types, 'sfzjlx': self.document_types,
                    'sf': [{'text': '是', 'value': 'fixture-yes'}, {'text': '否', 'value': 'fixture-no'}]}
        if path.endswith('/ysajlist'):
            return self.cases
        if path.endswith('/pz/fy/court-1'):
            self.assertEqual(method, 'GET')
            return self.issuers
        if '/api/v1/ajxx/' in path:
            self.assertEqual(method, 'GET')
            self.assertEqual(path, '/yzw-zxfw-ajfw/api/v1/ajxx/' + quote(self.official_case_number, safe=''))
            return self.official_case
        if '/pz/layymb/' in path:
            fields = [{'cFieldName': 'fddbrsjhm', 'cFieldLabel': '法定代表人联系电话'},
                      {'cFieldName': 'fddbrgddh', 'cFieldLabel': '联系电话'}]
            return {'sscl': [{'name': '执行申请书'}, {'name': '执行依据文书'}],
                    'yg': {'fr': fields}, 'bg': {'fr': fields},
                    'dlr': {'ls': [{'cFieldName': 'fixtureContactAddress', 'cFieldLabel': '联系地址'},
                                   {'cFieldName': 'fixtureAddress', 'cFieldLabel': '现住址'}]}}
        if path.endswith('/user/info'):
            return {'cId': 'account-1', 'cJs': '1', 'cDsrlx': '1501_000011-1'}
        if path.endswith('/grxx/skzh/list'):
            return {'total': 0, 'data': []}
        if path.endswith('/layy') and method == 'POST':
            self.creates += 1
            self.detail = {
                'layy': {'id': 'draft-001', 'fyid': 'court-1', 'ajlx': EXECUTION_CASE_TYPE}, 'zxyjs': None,
                'dsrs': [], 'dlrs': [{'id': 'agent-1', 'xm': '示例律师', 'zjhm': 'ID001', 'zyzh': 'LAW001', 'bdlrid': ''}],
                'sscls': [{'id': str(i), 'clmc': name, 'cllx': str(i), 'wjs': []} for i, name in enumerate(('执行申请书', '执行依据文书'), 1)],
            }
            if self.fail_after_create:
                self.fail_after_create = False
                raise TimeoutError('模拟创建响应丢失')
            return 'draft-001'
        if path.endswith('/layy') and method == 'PATCH':
            self.assertEqual(set(payload), {'id', 'ajmc'})
            self.assertEqual(payload['id'], self.detail['layy']['id'])
            self.detail['layy']['ajmc'] = payload['ajmc']
            return {}
        if '/layyxq/' in path:
            return copy.deepcopy(self.detail)
        if path.endswith('/layy/ysxx'):
            self.detail['layy'].update(payload)
            return {}
        if path.endswith('/zxyj'):
            if self.ignore_full_reason:
                payload.pop('zxyjzw', None)
            if not self.detail['zxyjs']:
                payload['id'] = 'basis-1'
                self.detail['zxyjs'] = [payload]
            else:
                self.detail['zxyjs'][0].update(payload)
            return {}
        if path.endswith('/layy/dsr'):
            if 'dwmc' in payload:
                payload.pop('sjhm', None)
                if self.ignore_company_phone:
                    payload.pop('fddbrgddh', None)
            if method == 'POST':
                self.party_posts += 1
                payload['id'] = 'party-' + str(self.party_posts)
                self.detail['dsrs'].append(payload)
                if self.fail_after_party:
                    self.fail_after_party = False
                    raise TimeoutError('模拟当事人响应丢失')
            else:
                next(x for x in self.detail['dsrs'] if x['id'] == payload['id']).update(payload)
            return {}
        if path.endswith('/layy/dlr'):
            if method == 'POST':
                payload['id'] = 'agent-' + str(len(self.detail['dlrs']) + 1)
                self.detail['dlrs'].append(payload)
            else:
                next(x for x in self.detail['dlrs'] if x['id'] == payload['id']).update(payload)
            return {}
        if path.endswith('/layy/ssclfj'):
            next(x for x in self.detail['sscls'] if x['id'] == payload['ssclid'])['wjs'].append(payload)
            if self.generate_portal_reason:
                self.detail['zxyjs'][0]['zxyjzw'] = '官网自动生成的简略理由'
            if self.fail_after_material:
                self.fail_after_material = False
                raise TimeoutError('模拟材料登记响应丢失')
            return {}
        if path.endswith('/layy/zxxs'):
            self.assertEqual(method, 'POST')
            clues = self.detail.setdefault('zxxses', [])
            payload['id'] = f'clue-{len(clues) + 1}'
            clues.append(payload)
            if self.fail_after_material:
                self.fail_after_material = False
                raise TimeoutError('模拟线索登记响应丢失')
            return payload['id']
        if '/layy/ssclfj/list/' in path:
            self.assertEqual(method, 'GET')
            return next(x['wjs'] for x in self.detail['zxxses'] if path.endswith('/' + x['id']))
        raise AssertionError((method, path))

    def run_writer(self, state=None, *, classify_document=None):
        return asyncio.run(run_execution_draft(self.facts, self.materials, state or {}, self.api, self.upload,
                                               self.checkpoint, classify_document=classify_document))

    def test_full_reviewed_draft_and_repeat_do_not_duplicate_rows(self):
        result = self.run_writer()
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(self.creates, 1)
        self.assertEqual(len(self.detail['dsrs']), 2)
        self.assertEqual(self.detail['dlrs'][0]['bdlrid'], self.detail['dsrs'][0]['id'])
        self.assertEqual([len(s['wjs']) for s in self.detail['sscls']], [1, 1])
        self.run_writer(result)
        self.assertEqual((self.creates, self.party_posts), (1, 2))
        self.assertEqual([len(s['wjs']) for s in self.detail['sscls']], [1, 1])

    def test_creates_civil_draft_when_basis_category_was_left_blank(self):
        number = '（2025）粤0101民初1234号'
        self.facts.update(basis_type='', basis_number=number)
        self.case['cah'] = number

        result = self.run_writer()

        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(self.creates, 1)
        basis, = self.detail['zxyjs']
        self.assertEqual((basis['zxyjAh'], basis['zxyjmc']), (number, '民商'))
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertNotIn('执行依据类别与本地不一致', review['field_warnings'])
        self.assertEqual(self.facts['basis_type'], '')

    def test_writes_complete_reason_after_materials_and_repairs_existing_draft(self):
        self.generate_portal_reason = True
        reason = '申请执行书事实部分。\n\n申请执行书理由部分。'
        self.facts['execution_reason'] = reason
        self.ignore_full_reason = True
        with self.assertRaises(HTTPException) as captured:
            self.run_writer()
        self.assertIn('官网未回读完整执行理由', captured.exception.detail)
        self.ignore_full_reason = False
        result = self.run_writer(self.saved)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(self.detail['zxyjs'][0]['zxyjzw'], reason)
        self.assertEqual(self.creates, 1)
        self.assertEqual(self.uploads, [self.application, self.basis_file])
        self.calls.clear()
        self.run_writer(result)
        self.assertFalse(any(method == 'PATCH' and path.endswith('/zxyj') for method, path in self.calls))

    def test_late_template_is_repaired_once_without_reupload_or_changing_manual_edits(self):
        reason = '事实第一段。\n\n给付依据、履行经过及申请理由。'
        self.facts['execution_reason'] = reason
        template = ('因申请执行人甲与被执行人乙一案，由示例法院作出的法律文书已发生法律效力。'
                    '被执行人未履行/未全部履行生效法律文书确定的给付义务，特向你院申请强制执行。')
        original = self.api
        overwritten = []
        writes = []

        async def delayed_response(method, path, payload=None):
            if method == 'PATCH' and path.endswith('/zxyj') and (payload or {}).get('zxyjzw') == reason:
                writes.append(payload)
            result = await original(method, path, payload)
            if '/layyxq/' in path and overwritten and writes and self.detail['zxyjs'][0].get('zxyjzw') == reason:
                # The first GET still returns the complete text. The portal changes it immediately afterwards.
                self.detail['layy']['zt'] = '11800007-100'
                self.detail['zxyjs'][0].update(zxyjzw=overwritten.pop(0), extra='保留新增字段')
            return result

        self.api = delayed_response
        overwritten.append(template)
        state = self.run_writer()
        self.assertEqual(state['phase'], 'complete')
        self.assertEqual(self.detail['zxyjs'][0]['zxyjzw'], reason)
        self.assertEqual(len(writes), 2)
        self.assertEqual(writes[-1]['extra'], '保留新增字段')
        for change in (['人工修改后的执行理由'], [template, template]):
            with self.subTest(change=change):
                self.detail['zxyjs'][0]['zxyjzw'] = template
                writes.clear()
                overwritten.extend(change)
                with self.assertRaisesRegex(HTTPException, '执行理由'):
                    self.run_writer(state)
                self.assertEqual(self.detail['zxyjs'][0]['zxyjzw'], change[-1])
                self.assertEqual(len(writes), len(change))
        self.assertEqual(self.creates, 1)
        self.assertEqual(self.uploads, [self.application, self.basis_file])

    def test_overlength_reason_stays_complete_and_is_never_written_as_summary(self):
        reason = '甲' * 999 + '𠮷'
        self.facts['execution_reason'] = reason
        with self.assertRaises(HTTPException) as captured:
            self.run_writer()
        issue = next(issue for issue in captured.exception.detail['issues'] if issue['field'] == 'execution_reason')
        self.assertIn('全文已保留', issue['message'])
        self.assertEqual(self.facts['execution_reason'], reason)
        self.assertEqual(self.calls, [])

    def test_preflight_reports_exact_fields_before_contacting_the_court(self):
        self.facts.update(court_name='', basis_type='', basis_number='', basis_document_number='')
        with self.assertRaises(HTTPException) as captured:
            self.run_writer()

        self.assertEqual(captured.exception.status_code, 422)
        issues = captured.exception.detail['issues']
        self.assertTrue({'court_name', 'basis_type', 'basis_number'} <= {issue['field'] for issue in issues})
        self.assertEqual(self.calls, [])
        self.assertEqual(self.saved, {})

    def test_formats_explicit_currency_amount_without_calculating_a_new_amount(self):
        self.facts.update(target_types='金钱给付', monetary_amount='1,000元及利息')
        with self.assertRaises(HTTPException) as captured:
            self.run_writer()
        self.assertEqual(captured.exception.detail['issues'][0]['field'], 'monetary_amount')
        self.assertEqual(self.calls, [])
        self.facts.update(target_types='', monetary_amount='人民币 1,234.50 元')
        self.run_writer()
        self.assertEqual(self.detail['zxyjs'][0]['sqzxbdje'], '1234.50')
        self.assertEqual(self.detail['zxyjs'][0]['sqzxbdzl'], '1501_100279-1')

    def test_domestic_arbitration_writes_only_arbitration_fields_and_verifies_issuer(self):
        number = '（2025）穗仲案字第0017号'
        issuer = '广州仲裁委员会'
        self.facts.update(basis_type='仲裁', basis_type_inferred=True, basis_number='',
                          basis_document_number=number, basis_issuer=issuer)
        self.basis_options.append({'text': '国内仲裁', 'value': '1501_11400101-77'})
        result = self.run_writer()
        self.assertEqual(result['phase'], 'complete')
        self.assertFalse(any(p.endswith(('/ysajlist', '/layy/ysxx')) or '/ajxx/' in p for _, p in self.calls))
        self.assertFalse(self.detail['layy'].get('ysajah'))
        basis, = self.detail['zxyjs']
        self.assertEqual((basis['zxyjmc'], basis['zxyjlb'], basis['jbjgMc'], basis['jbjg'], basis['zxyjAh']),
                         ('国内仲裁', '1501_11400101-77', issuer, '', number))
        self.assertEqual(basis['zxyjzw'], self.facts['execution_reason'])
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertFalse(any('执行依据' in warning or '执行理由' in warning for warning in review['field_warnings']))
        self.run_writer(result)
        self.assertEqual(self.creates, 1)
        self.detail['zxyjs'][0]['jbjgMc'] = '北京仲裁委员会'
        with self.assertRaisesRegex(HTTPException, '官网执行依据与本地信息不一致'):
            self.run_writer(result)

    def test_domestic_arbitration_stops_before_creation_on_missing_or_inconsistent_fields(self):
        self.facts.update(basis_type='国内仲裁', basis_number='')
        for issuer, number in (('', '（2025）穗仲案字第0017号'), ('广州仲裁委员会', ''),
                               ('广州仲裁委员会', '（2025）粤01民初1号'),
                               ('香港国际仲裁中心', '（2025）仲字第12号'),
                               ('示例市劳动人事争议仲裁委员会', '（2025）劳人仲字第12号')):
            with self.subTest(issuer=issuer, number=number):
                self.facts.update(basis_issuer=issuer, basis_document_number=number)
                with self.assertRaises(HTTPException):
                    self.run_writer()
                self.assertFalse(self.calls)
        self.facts.update(basis_issuer='广州仲裁委员会', basis_document_number='（2025）穗仲案字第0017号')
        with self.assertRaisesRegex(HTTPException, '国内仲裁.*未能唯一匹配'):
            self.run_writer()
        self.assertEqual(self.creates, 0)

    def test_preflight_does_not_infer_civil_basis_from_unrelated_original_case(self):
        self.facts['basis_number'] = '（2025）粤0101民初1234号'
        for number, category in (
            ('（2026）粤01行终4321号', ''),
            ('（2026）粤01执异4321号', ''),
            ('（2026）粤01刑终4321号', ''),
            ('（2026）粤01民终4321号', '仲裁'),
        ):
            with self.subTest(number=number, category=category):
                self.facts.update(basis_type=category, basis_document_number=number)
                with self.assertRaises(HTTPException) as captured:
                    self.run_writer()
                self.assertEqual(captured.exception.status_code, 422)
                self.assertTrue(any(issue['field'] == 'basis_type' for issue in captured.exception.detail['issues']))
                self.assertEqual(self.calls, [])
                self.assertEqual(self.facts['basis_type'], category)

    def test_agent_readback_delays_and_response_loss_do_not_duplicate_cards(self):
        state = self.run_writer()
        self.detail["dlrs"].clear()
        original = self.api
        self.calls.clear()
        delayed = False

        async def api(method, path, payload=None):
            nonlocal delayed
            result = await original(method, path, payload)
            if path.endswith("/layy/dlr"):
                delayed = True
                raise TimeoutError("写入成功但回包丢失")
            if delayed and "/layyxq/" in path:
                delayed = False
                result["dlrs"] = []
            return result

        self.api = api
        state = self.run_writer(state)
        self.assertEqual(state["phase"], "complete")
        self.assertFalse(state.get("pending"))
        self.assertEqual([m for m, p in self.calls if p.endswith("/layy/dlr")], ["POST"])
        self.assertEqual(len(self.detail["dlrs"]), 1)

    def test_review_and_reuse_agent_card_with_alternate_principal_id_key(self):
        state = self.run_writer()
        row = self.detail["dlrs"][0]
        row["bdlrId"] = row.pop("bdlrid")
        self.calls.clear()
        state = self.run_writer(state)
        self.assertFalse(any(p.endswith("/layy/dlr") for _, p in self.calls))
        review = execution_official_check(self.facts, self.materials, state, self.detail)
        self.assertFalse([w for w in review["field_warnings"] if "代理关系" in w])
        row["bdlrID"] = "different"
        review = execution_official_check(self.facts, self.materials, state, self.detail)
        self.assertTrue([w for w in review["field_warnings"] if "委托人" in w])
        with self.assertRaisesRegex(HTTPException, "委托人"):
            self.run_writer(state)
        self.assertFalse(any(p.endswith("/layy/dlr") for _, p in self.calls))

    def test_resuming_an_incomplete_card_waits_for_id_and_repairs_its_binding(self):
        state = self.run_writer()
        state["pending"] = {"kind": "agent", "document_number": "ID001"}
        self.detail["dlrs"][0]["bdlrid"] = ""
        self.calls.clear()
        original = self.api
        count = 0

        async def api(method, path, payload=None):
            nonlocal count
            result = await original(method, path, payload)
            if "/layyxq/" in path and count < 2:
                count += 1
                result["dlrs"][0].pop("id")
            return result

        self.api = api
        finished = self.run_writer(state)
        self.assertEqual(finished["phase"], "complete")
        self.assertIsNone(finished["pending"])
        self.assertEqual(self.detail["dlrs"][0]["bdlrid"], self.detail["dsrs"][0]["id"])
        self.assertEqual([method for method, path in self.calls if path.endswith("/layy/dlr")], ["PATCH"])

    def test_preserves_a_card_bound_to_another_applicant(self):
        state = self.run_writer()
        agent = self.detail["dlrs"][0]
        agent["bdlrid"] = "unrelated"
        self.calls.clear()
        with self.assertRaisesRegex(HTTPException, "委托人"):
            self.run_writer(state)
        self.assertFalse(any(p.endswith("/layy/dlr") for _, p in self.calls))
        self.assertEqual(agent["bdlrid"], "unrelated")

    def test_execution_defaults_agent_type_and_repairs_legacy_draft_without_duplicate_rows(self):
        self.facts['agents'].append({'name': '示例另一律师', 'document_number': 'ID002',
                                    'practice_number': 'LAW002', 'law_firm': '示例律所', 'mobile': '13800000002',
                                    'address': '手动地址', 'legal_aid': '是'})
        self.facts['agents'][0].pop('address')
        self.facts['_execution_agent_address_default'] = '设置中的示例律所地址'
        result = self.run_writer()
        first, second = self.detail['dlrs']
        self.assertEqual((first['dllx'], first['cdllx'], first['gj'], first['cgj']),
                         ('fixture-delegation', '委托代理', '1501_GB0006-156', '中国'))
        self.assertEqual((first['fixtureAddress'], first['flyz'], first['cflyz']),
                         ('设置中的示例律所地址', 'fixture-no', '否'))
        self.assertEqual((second['fixtureAddress'], second['flyz'], second['cflyz']), ('手动地址', 'fixture-yes', '是'))
        self.assertEqual([(row['sfdzsd'], row['csfdzsd']) for row in (first, second)], [('fixture-yes', '是')] * 2)
        self.assertNotIn('address', self.facts['agents'][0])
        result['court_resolution'].pop('agent_type')
        result['court_resolution'].pop('agent_address_field')
        result['court_resolution'].pop('agent_yes_no')
        for row in self.detail['dlrs']:
            for key in ('dllx', 'cdllx', 'fixtureAddress', 'gj', 'cgj', 'flyz', 'cflyz'):
                row.pop(key)
        warnings = execution_official_check(self.facts, self.materials, result, self.detail,
                                            agent_address_default=self.facts['_execution_agent_address_default'])['field_warnings']
        self.assertEqual(sum('代理类型未回读为委托代理' in warning for warning in warnings), 2)
        self.calls.clear()
        result = self.run_writer(result)
        self.assertEqual(len(self.detail['dlrs']), 2)
        self.assertEqual([(row['dllx'], row['cdllx']) for row in self.detail['dlrs']],
                         [('fixture-delegation', '委托代理')] * 2)
        self.assertEqual([row['fixtureAddress'] for row in self.detail['dlrs']], ['设置中的示例律所地址', '手动地址'])
        self.assertEqual(self.detail['dlrs'][0]['sfdzsd'], 'fixture-yes')
        self.assertEqual([method for method, path in self.calls if path.endswith('/layy/dlr')], ['PATCH', 'PATCH'])
        self.calls.clear()
        self.run_writer(result)
        self.assertFalse(any(path.endswith(('/layy/dlr', '/layy/code')) for _, path in self.calls))

    def test_official_review_targets_missing_default_delivery_without_account_flag(self):
        result = self.run_writer()
        record = self.detail['dlrs'][0]
        record.pop('sfdzsd')
        record.pop('csfdzsd')
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertTrue(any(issue['kind'] == 'agent_field' and issue.get('field') == 'electronic_delivery'
                            and issue.get('index') == 0 for issue in review['review_issues']))
        self.facts['agents'][0]['electronic_delivery'] = '否'
        result = self.run_writer(result)
        self.assertEqual((record['sfdzsd'], record['csfdzsd']), ('fixture-no', '否'))
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertFalse(any(issue['kind'] == 'agent_field' for issue in review['review_issues']))

    def test_default_delivery_repairs_legacy_record_without_overriding_explicit_no(self):
        self.facts['agents'][0]['electronic_delivery'] = '否'
        self.facts['agents'].append({**self.facts['agents'][0], 'name': '示例代理人 2', 'document_number': 'ID002',
                                     'practice_number': 'LAW002', 'electronic_delivery': ''})
        state = self.run_writer()
        first, second = self.detail['dlrs']
        self.assertEqual((first['sfdzsd'], first['csfdzsd']), ('fixture-no', '否'))
        self.assertEqual((second['sfdzsd'], second['csfdzsd']), ('fixture-yes', '是'))
        second.update(sfdzsd='fixture-no', csfdzsd='否')
        review = execution_official_check(self.facts, self.materials, state, self.detail)
        self.assertEqual([issue['index'] for issue in review['review_issues'] if issue.get('field') == 'electronic_delivery'], [1])
        self.calls.clear()
        state = self.run_writer(state)
        self.assertEqual((first['sfdzsd'], first['csfdzsd']), ('fixture-no', '否'))
        self.assertEqual((second['sfdzsd'], second['csfdzsd']), ('fixture-yes', '是'))
        self.assertEqual([method for method, path in self.calls if path.endswith('/layy/dlr')], ['PATCH'])
        review = execution_official_check(self.facts, self.materials, state, self.detail)
        self.assertFalse(any(issue.get('field') == 'electronic_delivery' for issue in review['review_issues']))

    def test_missing_agent_address_or_phone_is_reported_before_mutating_draft(self):
        self.facts['agents'][0].update(address='', mobile='')
        with self.assertRaises(HTTPException) as captured:
            self.run_writer()
        self.assertEqual({(issue['role'], issue['index'], issue['field']) for issue in captured.exception.detail['issues']},
                         {('agents', 0, 'address'), ('agents', 0, 'mobile')})
        self.assertEqual(self.calls, [])

    def test_ambiguous_official_agent_type_stops_before_draft_mutation(self):
        self.agent_types.append({'text': '委托代理', 'value': 'fixture-other'})
        with self.assertRaisesRegex(HTTPException, '唯一的委托代理选项'):
            self.run_writer()
        self.assertEqual(self.creates, 0)

    def test_representative_uses_primary_agent_mobile_without_replacing_known_contacts(self):
        self.facts["applicants"][0]["mobile"] = "01012345678"
        self.facts["respondents"][0]["legal_representative"] = {"mobile": "13800000002"}
        result = self.run_writer()
        applicant, respondent = self.detail["dsrs"]
        self.assertEqual(applicant["fddbrsjhm"], "13800000001")
        self.assertEqual(applicant["fddbrgddh"], "01012345678")
        self.assertEqual(respondent["fddbrsjhm"], "13800000002")
        applicant["fddbrsjhm"] = "13800000003"
        self.facts["applicants"][0]["address"] = "变更住所"
        self.run_writer(result)
        self.assertEqual(self.detail["dsrs"][0]["fddbrsjhm"], "13800000003")

    def test_company_phone_preset_only_fills_missing_execution_applicant_phone(self):
        self.facts["_execution_company_phone_preset"] = "13800000001"
        result = self.run_writer()
        applicant, respondent = self.detail['dsrs']
        self.assertEqual(applicant['fddbrgddh'], "13800000001")
        self.assertNotIn("sjhm", applicant)
        self.assertNotIn("fddbrgddh", respondent)
        self.assertFalse(respondent["fddbrsjhm"])
        self.assertFalse(self.facts["applicants"][0].get("mobile"))
        self.facts["_execution_company_phone_preset"] = "13800000002"
        result = self.run_writer(result)
        self.assertEqual(self.detail['dsrs'][0]['fddbrgddh'], "13800000001")
        self.facts["applicants"][0]["mobile"] = "13800000003"
        self.run_writer(result)
        self.assertEqual(self.detail['dsrs'][0]['fddbrgddh'], "13800000003")

    def test_legacy_partial_draft_refreshes_only_template_and_corrects_existing_party(self):
        result = self.run_writer()
        result['court_resolution'].pop('company_phone_fields')
        applicant, respondent = self.detail['dsrs']
        result['pending'] = {'kind': 'party', 'role': 'applicants', 'document_number': applicant['zzhm']}
        self.facts['_execution_company_phone_preset'] = '13800000001'
        self.calls.clear()
        finished = self.run_writer(result)
        self.assertEqual((self.creates, self.party_posts), (1, 2))
        self.assertEqual(applicant['fddbrgddh'], '13800000001')
        self.assertNotIn('fddbrgddh', respondent)
        self.assertIsNone(finished['pending'])
        self.assertEqual(finished['court_resolution']['company_phone_fields']['applicants'], 'fddbrgddh')
        self.assertEqual(sum('/pz/layymb/' in path for _, path in self.calls), 1)
        self.assertFalse(any(path.endswith('/court/tree/all') or path.endswith('/ysajlist') for _, path in self.calls))
        review = execution_official_check(self.facts, self.materials, finished, self.detail)
        self.assertFalse(any(issue['kind'] == 'applicant_phone' for issue in review['review_issues']))

    def test_failed_phone_readback_reports_only_field_name_and_retries_existing_party(self):
        self.facts['_execution_company_phone_preset'] = '13800000001'
        self.ignore_company_phone = True
        with self.assertRaises(HTTPException) as stopped:
            self.run_writer()
        self.assertIn('申请执行人 1的以下字段未回读一致：联系电话', stopped.exception.detail)
        self.assertNotIn('13800000001', stopped.exception.detail)
        self.ignore_company_phone = False
        self.run_writer(self.saved)
        self.assertEqual((self.creates, self.party_posts), (1, 2))

    def test_account_sources_never_upload_and_review_requires_applicant_link(self):
        result = self.run_writer()
        for name, category, marked in (("无标题.png", "other", True), ("收款账户确认书.pdf", "payment_account_confirmation", False)):
            path = Path(self.temp.name) / name
            path.write_bytes(b"account data")
            self.materials.append({"name": name, "path": str(path), "category": category,
                                   "selected": True, "readable": True, "payment_account_source": marked})
        slot = {"id": "payment-slot", "clmc": "收款账户确认书", "cllx": "11800016-36", "wjs": []}
        self.detail['sscls'].extend([slot, {"id": "other-slot", "clmc": "其他材料", "cllx": "other", "wjs": []}])
        result['court_resolution']['slots'].extend(["收款账户确认书", "其他材料"])
        result = self.run_writer(result)
        self.assertEqual(self.uploads, [self.application, self.basis_file])
        slot['wjs'].append({"id": "proof-1"})
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertEqual(review['expected_material_count'], 4)
        self.assertFalse(review['payment_account_generated'])
        self.assertTrue(any(issue["kind"] == "payment_account" for issue in review["review_issues"]))
        slot['wjs'][0]['ssryId'] = self.detail['dsrs'][0]['id']
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertTrue(review['payment_account_generated'])
        self.assertFalse(review['payment_account_verified'])

    def test_readback_prefers_current_account_source_over_stale_writer_message(self):
        result = self.run_writer()
        self.detail['sscls'].append({"id": "payment-slot", "clmc": "收款账户确认书", "cllx": "11800016-36", "wjs": []})
        result['payment_account'] = {'status': 'needs_review', 'warning': '旧的识别冲突提示', 'account_key': ''}
        self.facts.update(payment_account_source_conflict=True, payment_account_source_issue={
            'reason': 'unreadable_source', 'message': '「示例收款资料.pdf」扫描页未读出账号', 'field': 'account_number',
        })

        def payment_issue():
            review = execution_official_check(self.facts, self.materials, result, self.detail)
            return next(issue for issue in review['review_issues'] if issue['kind'] == 'payment_account')

        self.assertEqual(payment_issue(), {'kind': 'payment_account', 'message': '「示例收款资料.pdf」扫描页未读出账号',
                                           'field': 'account_number', 'action': 'recognize'})
        self.facts.pop('payment_account_source_conflict')
        self.facts.pop('payment_account_source_issue')
        self.facts['payment_account'] = {'holder': self.facts['applicants'][0]['name'],
                                         'account_number': '000012345678', 'bank_name': '示例银行支行'}
        self.assertEqual(payment_issue()['message'], '官网尚未回读到收款账户确认书，请更新官网草稿')

    def test_official_review_detects_screenshot_fields_and_missing_material(self):
        result = self.run_writer()
        detail = copy.deepcopy(self.detail)
        detail['dsrs'][0].pop('zcdq')
        detail['sscls'][1]['wjs'].clear()
        review = execution_official_check(self.facts, self.materials, result, detail)
        self.assertEqual(review['basis_document_number'], self.facts['basis_number'])
        self.assertEqual(review['party_count'], review['expected_party_count'])
        self.assertEqual(review['material_count'], 1)
        self.assertFalse(review['service_address_generated'])
        self.assertTrue(any('注册登记地国别或地区' in warning for warning in review['field_warnings']))
        self.assertTrue(any(issue['kind']=='applicant_phone' and issue['index']==0 for issue in review['review_issues']))
        self.assertTrue(any(self.basis_file.name in warning for warning in review['field_warnings']))

    def test_absent_other_slot_skips_optional_material_without_review(self):
        notice = Path(self.temp.name) / "示例通知函.pdf"
        notice.write_bytes(b"notice")
        self.materials.append({"name": notice.name, "path": str(notice), "selected": True, "readable": True, "category": "other"})
        result = self.run_writer()
        self.assertEqual(result["phase"], "complete")
        self.assertEqual(self.uploads, [self.application, self.basis_file])
        self.assertNotIn(notice.name, result['message'])
        self.assertEqual(notice.read_bytes(), b"notice")
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertFalse(any(notice.name in warning for warning in review["field_warnings"]))
        self.assertEqual(review['skipped_material_count'], 1)
        self.assertEqual(review['manual_material_count'], 0)
        self.assertEqual(review['expected_material_count'], 3)  # Two attachments and the service confirmation.
        self.assertEqual(len(self.detail['sscls'][1]['wjs']), 1)
        notice.unlink()
        resumed = self.run_writer(result)
        self.assertEqual(resumed['phase'], 'complete')
        self.assertEqual(resumed['draft_id'], result['draft_id'])
        self.assertEqual(self.uploads, [self.application, self.basis_file])

    def test_real_other_documents_slot_uploads_unclassified_material_automatically(self):
        result = self.run_writer()
        notice = Path(self.temp.name) / "示例无分类资料.pdf"
        notice.write_bytes(b"notice")
        self.materials.append({"name": notice.name, "path": str(notice), "selected": True, "readable": True, "category": "other"})
        slot_name = '其他资料（如有）'
        self.detail['sscls'].append({'id': 'slot-other', 'clmc': slot_name, 'cllx': 'type-other', 'wjs': []})
        resumed = self.run_writer(result)
        self.assertEqual(resumed['phase'], 'complete')
        self.assertEqual(self.uploads, [self.application, self.basis_file, notice])
        self.assertEqual(self.detail['sscls'][-1]['wjs'][0]['wjmc'], f'{slot_name}-{notice.name}')
        review = execution_official_check(self.facts, self.materials, resumed, self.detail)
        self.assertEqual(review['skipped_material_count'], 0)
        self.assertEqual(review['manual_material_count'], 0)
        self.assertFalse(any(notice.name in warning for warning in review['field_warnings']))

    def test_missing_slot_for_recognized_document_remains_actionable(self):
        authority = Path(self.temp.name) / "示例授权委托书.pdf"
        authority.write_bytes(b"authority")
        self.materials.append({"name": authority.name, "path": str(authority), "selected": True, "readable": True,
                               "category": "authority"})
        result = self.run_writer()
        self.assertEqual(self.uploads, [self.application, self.basis_file])
        self.assertIn(authority.name, result['message'])
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertEqual(review['skipped_material_count'], 0)
        self.assertEqual(review['manual_material_count'], 1)
        self.assertTrue(any(issue['kind'] == 'unavailable_slot' and authority.name in issue['message']
                            for issue in review['review_issues']))

    clue_a = {"document_number": "TEST002", "content": "示例一银行甲支行，账号00000001，应冻结100元，已冻结23元。", "pages": "2、5"}
    clue_b = {"document_number": "TEST003", "content": "示例二银行乙支行，账号00000002，应冻结100元，已冻结45元。", "pages": "2、4"}

    def test_property_clue_requires_content_before_writing_and_rejects_filename_readback(self):
        clue = Path(self.temp.name) / "模拟续封裁定.pdf"
        clue.write_bytes(b"scan")
        item = {"name": clue.name, "path": str(clue), "selected": True, "readable": True,
                "category": "property_clues", "property_respondents": ["TEST002"]}
        self.materials.append(item)
        for content in ("", clue.name, clue.stem, "详见附件。", f"详见附件《{clue.name}》第2页"):
            item["property_clues"] = [dict(self.clue_a, content=content)]
            with self.assertRaises(HTTPException) as missing:
                self.run_writer()
            self.assertEqual(missing.exception.status_code, 422)
            self.assertIn("具体财产线索", str(missing.exception.detail))
        self.assertFalse(self.calls)
        item["property_clues"] = [self.clue_a]
        state = self.run_writer()
        self.detail["zxxses"][0]["xsnr"] = clue.name
        review = execution_official_check(self.facts, self.materials, state, self.detail)
        self.assertTrue(any("线索内容" in issue["message"] for issue in review["review_issues"]))
        with self.assertRaises(HTTPException) as changed:
            self.run_writer(state)
        self.assertEqual(changed.exception.status_code, 409)
        self.assertEqual(len(self.detail["zxxses"]), 1)

    def test_property_clue_is_linked_to_the_respondent_and_resumes_without_duplicates(self):
        existing = self.run_writer()
        clue = Path(self.temp.name) / "示例续封清单.pdf"
        clue.write_bytes(b"clue")
        self.materials.append({"name": clue.name, "path": str(clue), "selected": True, "readable": True,
                               "category": "property_clues", "property_respondent": "TEST002", "property_clues": [self.clue_a]})
        self.fail_after_material = True
        with self.assertRaises(TimeoutError):
            self.run_writer(existing)
        self.assertEqual(self.saved['pending']['kind'], 'property_clue')
        self.detail['zxxses'][0]['xsnr'] = clue.name
        with self.assertRaises(HTTPException) as changed:
            self.run_writer(self.saved)
        self.assertEqual(changed.exception.status_code, 409)
        self.detail['zxxses'][0]['xsnr'] = self.clue_a['content']
        result = self.run_writer(self.saved)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(self.uploads, [self.application, self.basis_file, clue])
        [official_clue] = self.detail['zxxses']
        self.assertEqual(official_clue['bzxrId'], self.detail['dsrs'][1]['id'])
        self.assertEqual(official_clue['wjs'][0]['name'], clue.name)
        self.assertEqual(official_clue['xsnr'], self.clue_a['content'])
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertEqual(review['material_count'], 3)
        self.assertFalse(any(clue.name in warning for warning in review['field_warnings']))

    def test_property_clue_reads_local_text_to_choose_between_respondents(self):
        other = {**self.facts['respondents'][0], 'name': '示例丙公司', 'document_number': 'TEST003'}
        self.facts['respondents'].append(other)
        clue = Path(self.temp.name) / "示例续封清单.pdf"
        clue.write_bytes(b"clue")
        self.materials.append({"name": clue.name, "path": str(clue), "selected": True,
                               "readable": True, "category": "property_clues", "property_clues": [self.clue_b]})
        with patch('backend.automated_filing._read_text',
                   return_value='案件当事人包括示例乙公司、示例丙公司。继续查封示例丙公司名下财产'):
            result = self.run_writer()
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(self.detail['zxxses'][0]['bzxrId'], self.detail['dsrs'][2]['id'])

    def test_property_clue_records_the_named_target_of_an_affirmative_continuation_order(self):
        other = {**self.facts['respondents'][0], 'name': '示例丙公司', 'document_number': 'TEST003'}
        self.facts['respondents'].append(other)
        clue = Path(self.temp.name) / "示例续封裁定及清单.pdf"
        clue.write_bytes(b"clue")
        self.materials.append({"name": clue.name, "path": str(clue), "selected": True,
                               "readable": True, "category": "property_clues", "property_clues": [self.clue_b]})
        text = ('被执行人：示例乙公司、示例丙公司。裁定如下：\n'
                '一、对被执行人示例乙公司的房产不予继续查封。\n'
                '二、对被执行人示例丙公司持有的下列不动产继续予以查封。')
        self.assertEqual(execution_property_owner_evidence(text, self.facts['respondents']),
                         ['二、对被执行人示例丙公司持有的下列不动产继续予以查封'])
        with patch('backend.automated_filing._read_text', return_value=text):
            result = self.run_writer()
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual([row['bzxrId'] for row in self.detail['zxxses']], [self.detail['dsrs'][2]['id']])

    def test_preservation_target_evidence_is_projected_and_verified_for_the_same_file(self):
        self.facts['respondents'].append({**self.facts['respondents'][0], 'name': '示例丙公司', 'document_number': 'TEST003'})
        clue = Path(self.temp.name) / "示例继续保全裁定.pdf"
        clue.write_bytes(b"scan")
        stat = clue.stat()
        text = ('被保全人：示例乙公司、示例丙公司。\n原保全对象包括两家公司。\n'
                '裁定如下：对被保全人示例丙公司继续 冻结。')
        evidence = execution_property_owner_evidence(text, self.facts['respondents'])
        self.assertEqual(evidence, ['对被保全人示例丙公司继续 冻结'])
        item = {"name": clue.name, "path": str(clue), "selected": True, "readable": True,
                "category": "property_clues", "size_bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                "property_owner_evidence": evidence, "property_clues": [self.clue_b]}
        self.materials.append(item)
        matched = [{'name': '示例丙公司', 'document_number': 'TEST003'}]
        self.assertEqual(execution_property_matches(self.facts, self.materials), {
            '2': {'respondents': matched, 'verified': False},
        })
        state = self.run_writer()
        self.assertEqual([row['bzxrId'] for row in self.detail['zxxses']], [self.detail['dsrs'][2]['id']])
        view = {**self.facts, 'execution_run': state}
        self.assertEqual(execution_property_matches(view, self.materials), {
            '2': {'respondents': matched, 'verified': True},
        })
        item['property_respondents'] = ['TEST002']
        self.assertFalse(execution_property_matches(view, self.materials))
        item.pop('property_respondents')
        clue.write_bytes(b"replacement")
        self.assertFalse(execution_property_matches(view, self.materials))

    def test_property_clue_resumes_second_reviewed_respondent_without_repeating_first(self):
        other = {**self.facts['respondents'][0], 'name': '示例丙公司', 'document_number': 'TEST003'}
        self.facts['respondents'].append(other)
        clue = Path(self.temp.name) / "示例多方续封裁定.pdf"
        clue.write_bytes(b"clue")
        item = {"name": clue.name, "path": str(clue), "selected": True, "readable": True,
                "category": "property_clues", "property_respondent": "TEST002", "property_clues": [self.clue_a]}
        self.materials.append(item)
        first = self.run_writer()
        item["property_respondents"] = ["TEST002", "TEST003", " TEST003 "]
        item["property_clues"] = [self.clue_b, self.clue_a]
        self.fail_after_material = True
        with self.assertRaises(TimeoutError):
            self.run_writer(first)
        second_id = self.detail['dsrs'][2]['id']
        first_id = self.detail['dsrs'][1]['id']
        self.assertEqual(self.saved['pending']['respondent_id'], second_id)
        finished = self.run_writer(self.saved)
        self.assertEqual([row['bzxrId'] for row in self.detail['zxxses']], [first_id, second_id])
        self.assertEqual([row['xsnr'] for row in self.detail['zxxses']], [self.clue_a['content'], self.clue_b['content']])
        swapped = copy.deepcopy(self.detail)
        swapped['zxxses'][1]['xsnr'] = self.clue_a['content']
        check = execution_official_check(self.facts, self.materials, finished, swapped)
        self.assertTrue(any('线索内容' in issue['message'] for issue in check['review_issues']))
        self.assertEqual([entry['respondent_id'] for entry in finished['uploaded'] if entry.get('clue_id')],
                         [first_id, second_id])
        self.assertEqual(self.uploads, [self.application, self.basis_file, clue, clue])
        self.assertEqual(self.creates, 1)
        review = execution_official_check(self.facts, self.materials, finished, self.detail)
        self.assertEqual(review['material_count'], 4)
        self.assertEqual(review['expected_material_count'], 5)
        self.assertFalse(any(issue['kind'] == 'property_clue' for issue in review['review_issues']))
        partial = copy.deepcopy(self.detail)
        partial['zxxses'].pop()
        review = execution_official_check(self.facts, self.materials, finished, partial)
        self.assertEqual(review['pending_material_count'], 2)
        self.assertTrue(any('还有 1 名' in issue['message'] for issue in review['review_issues']))
        item["property_respondents"] = ["TEST003"]
        with self.assertRaises(HTTPException) as changed:
            self.run_writer(finished)
        self.assertEqual(changed.exception.status_code, 409)

    def test_scanned_multi_owner_clue_registers_and_reports_individual_missing_links(self):
        other = {**self.facts['respondents'][0], 'name': '示例丙公司', 'document_number': 'TEST003'}
        self.facts['respondents'].append(other)
        clue = Path(self.temp.name) / "示例扫描清单.pdf"
        clue.write_bytes(b"scan")
        stat = clue.stat()
        self.materials.append({"name": clue.name, "path": str(clue), "selected": True, "readable": True,
                               "category": "property_clues", "size_bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                               "property_owner_evidence": ["继续查封示例乙公司、示例丙公司名下"],
                               "property_clues": [self.clue_a, self.clue_b]})
        result = self.run_writer()
        self.assertEqual([row['bzxrId'] for row in self.detail['zxxses']],
                         [self.detail['dsrs'][1]['id'], self.detail['dsrs'][2]['id']])
        self.run_writer(result)
        self.assertEqual(self.uploads, [self.application, self.basis_file, clue, clue])
        partial = copy.deepcopy(self.detail)
        partial['zxxses'].pop()
        review = execution_official_check(self.facts, self.materials, result, partial)
        self.assertEqual(review['expected_material_count'], 5)
        self.assertTrue(any('还有 1 名' in issue['message'] for issue in review['review_issues']))

    def test_property_clue_without_current_ownership_evidence_does_not_hold_other_clues(self):
        other = {**self.facts['respondents'][0], 'name': '示例丙公司', 'document_number': 'TEST003'}
        self.facts['respondents'].append(other)
        clue = Path(self.temp.name) / "示例多方续封裁定.pdf"
        clue.write_bytes(b"replaced")
        self.materials.append({"name": clue.name, "path": str(clue), "selected": True, "readable": True,
                               "category": "property_clues", "property_respondent": "TEST002",
                               "property_respondents": [], "size_bytes": 1, "mtime_ns": 1,
                               "property_owner_evidence": ["继续查封示例乙公司名下"]})
        verified = Path(self.temp.name) / "示例清单.pdf"
        verified.write_bytes(b"verified")
        self.materials.append({"name": verified.name, "path": str(verified), "selected": True, "readable": True,
                               "category": "property_clues", "property_respondents": ["TEST003"], "property_clues": [self.clue_b]})
        with patch('backend.automated_filing._read_text', return_value='案情提到示例乙公司和示例丙公司。'):
            result = self.run_writer()
        self.assertEqual(result['phase'], 'complete')
        self.assertIn(clue.name, result['message'])
        self.assertEqual([row['xsnr'] for row in self.detail['zxxses']], [self.clue_b['content']])

    def test_resumes_existing_draft_and_links_the_effective_appellate_case(self):
        draft_id = asyncio.run(self.api('POST', '/layy'))
        self.cases.append({'cah': '（2026）粤01民终2号', 'cajbh': 'case-2', 'nfydm': 'court-2',
                           'cfydmTranslateText': '广东省示例市中级人民法院', 'cajbs': 'appellate-code'})
        self.facts.update({
            'basis_type': '',
            'basis_number': '(2025)示01民初1号',
            'basis_document_number': '(2026)粤01民终2号',
            'basis_issuer': '示例市中级人民法院',
        })
        state = {'phase': 'failed', 'draft_id': draft_id, 'court_id': 'court-1'}
        result = self.run_writer(state)

        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['draft_id'], draft_id)
        self.assertEqual(self.facts['basis_number'], '(2025)示01民初1号')
        self.assertEqual(self.detail['layy']['ysajah'], '（2026）粤01民终2号')
        self.assertEqual(self.detail['layy']['ysajbh'], 'case-2')
        self.assertEqual(self.detail['layy']['ysfyid'], 'court-2')
        basis, = self.detail['zxyjs']
        self.assertEqual(basis['zxyjAh'], self.detail['layy']['ysajah'])
        self.assertEqual(basis['zxyjmc'], '民商')
        self.assertEqual(basis['jbjg'], 'court-2')
        self.assertEqual(basis['jbjgMc'], '广东省示例市中级人民法院')
        detail_before_retry = copy.deepcopy(self.detail)
        self.calls.clear()
        self.uploads.clear()
        self.run_writer(result)
        self.assertEqual(self.creates, 1)
        self.assertEqual(self.detail, detail_before_retry)
        self.assertTrue(self.calls)
        self.assertTrue(all(method == 'GET' for method, _ in self.calls))
        self.assertEqual(self.uploads, [])

        basis = self.detail['zxyjs'][0]
        basis['jbjg'] = 'court-1'
        with self.assertRaisesRegex(HTTPException, '官网执行依据与本地信息不一致'):
            self.run_writer(result)
        self.assertEqual(self.detail['zxyjs'][0]['jbjg'], 'court-1')

    def test_missing_appellate_case_uses_official_manual_entry(self):
        self.facts.update({'basis_document_number': '(2026)粤01民终2号', 'basis_issuer': '示例市中级人民法院'})
        draft_id = asyncio.run(self.api('POST', '/layy'))
        state = {'phase': 'failed', 'draft_id': draft_id, 'court_id': 'court-1'}
        result = self.run_writer(state)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['draft_id'], draft_id)
        self.assertEqual(self.creates, 1)
        self.assertEqual(self.detail['layy']['ysajbh'], '')
        self.assertEqual(self.detail['layy']['ysfyid'], '')
        self.assertEqual(self.detail['layy']['ysajah'], '（2026）粤01民终2号')
        basis, = self.detail['zxyjs']
        self.assertEqual(basis['zxyjAh'], self.detail['layy']['ysajah'])
        self.assertEqual(basis['jbjg'], 'court-2')

    def test_missing_first_instance_case_uses_manual_entry_only_after_official_confirmation(self):
        number = '（2025）粤0101民初1234号'
        self.facts.update(basis_type='', basis_number=number, basis_issuer='示例人民法院')
        self.issuers = [{'text': '示例人民法院', 'value': 'court-1'}]
        self.cases = []
        self.official_case_number = number

        with self.assertRaises(HTTPException):
            self.run_writer()
        self.assertEqual(self.creates, 0)
        self.official_case = {'cah': '（2025）粤0101民初1235号', 'cajjzjd': '1501_000004-10', 'dsxrq': '2025-12-01',
                              'cfydmTranslateText': '示例人民法院', 'nfydm': 'court-1'}
        with self.assertRaisesRegex(HTTPException, '官网回读的执行依据案号'):
            self.run_writer()
        self.assertEqual(self.creates, 0)
        self.official_case['cah'] = number

        result = self.run_writer()

        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(self.creates, 1)
        self.assertEqual(self.detail['layy']['ysajbh'], '')
        self.assertEqual(self.detail['layy']['ysajah'], number)
        basis, = self.detail['zxyjs']
        self.assertEqual((basis['zxyjAh'], basis['zxyjmc'], basis['jbjg']), (number, '民商', 'court-1'))

    def test_manual_entry_stops_before_write_for_ambiguous_issuer_or_ineffective_case(self):
        self.facts.update({'basis_document_number': '(2026)粤01民终2号', 'basis_issuer': '示例市中级人民法院'})
        self.issuers.append({'text': '广东省示例市中级人民法院', 'value': 'another-court'})
        with self.assertRaisesRegex(HTTPException, '官网选项唯一匹配'):
            self.run_writer()
        self.issuers.pop()
        self.official_case = {'cajjzjd': '1501_000004-10'}
        with self.assertRaisesRegex(HTTPException, '尚未确认执行依据案号生效'):
            self.run_writer()
        self.assertEqual(self.creates, 0)

    def test_lost_party_response_recovers_by_readback(self):
        self.fail_after_party = True
        with self.assertRaises(TimeoutError):
            self.run_writer()
        self.assertEqual(self.saved['pending']['kind'], 'party')
        self.run_writer(self.saved)
        self.assertEqual(self.party_posts, 2)
        self.assertEqual(len(self.detail['dsrs']), 2)

    def test_lost_create_response_never_creates_a_second_draft(self):
        self.fail_after_create = True
        with self.assertRaises(TimeoutError):
            self.run_writer()
        with self.assertRaises(HTTPException):
            self.run_writer(self.saved)
        self.assertEqual(self.creates, 1)

    def test_changed_local_material_is_not_mistaken_for_uploaded_file(self):
        result = self.run_writer()
        self.application.write_bytes(b'changed application contents')
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        issues = [item for item in review["review_issues"] if item["kind"] == "material"]
        self.assertEqual(len(issues), 1)
        self.assertIn("附件引用无法核实", issues[0]["message"])
        with self.assertRaises(HTTPException):
            self.run_writer(result)
        self.assertEqual([len(s['wjs']) for s in self.detail['sscls']], [1, 1])

    def test_same_named_attachments_have_distinct_stable_references_and_readback(self):
        alternate = self.basis_file.parent / "二审" / self.basis_file.name
        alternate.parent.mkdir()
        alternate.write_bytes(b"second basis")
        self.materials.append({**self.materials[1], "path": str(alternate), "relative_path": "二审/" + alternate.name})
        state = self.run_writer()
        files = self.detail["sscls"][1]["wjs"]
        self.assertEqual(len({row["wjmc"] for row in files}), 2)
        self.uploads.clear()
        state = self.run_writer(state)
        self.assertEqual(self.uploads, [])
        review = execution_official_check(self.facts, self.materials, state, self.detail)
        self.assertFalse([i for i in review["review_issues"] if i["kind"] == "material"])
        alternate.write_bytes(b"edited second basis")
        review = execution_official_check(self.facts, self.materials, state, self.detail)
        self.assertEqual([i["index"] for i in review["review_issues"] if i["kind"] == "material"], [2])

    def test_lost_material_response_recovers_by_readback(self):
        self.fail_after_material = True
        result = self.run_writer()
        self.assertEqual(result["phase"], "complete")
        self.assertFalse(result.get("pending"))
        self.assertEqual([len(s['wjs']) for s in self.detail['sscls']], [1, 1])
        self.assertEqual([m for m, p in self.calls if p.endswith("/layy/ssclfj")], ["POST", "POST"])

    def test_uncertain_material_registration_rejects_an_unrelated_object(self):
        self.fail_after_material = True
        original = self.api

        async def api(method, path, payload=None):
            try:
                return await original(method, path, payload)
            except TimeoutError:
                self.detail["sscls"][0]["wjs"][0]["wjbh"] = "unrelated"
                raise

        self.api = api
        with self.assertRaisesRegex(HTTPException, "与本次上传不一致"):
            self.run_writer()
        self.assertEqual(self.saved["pending"]["kind"], "material")
        with self.assertRaisesRegex(HTTPException, "材料已发生变化"):
            self.run_writer(self.saved)
        self.assertEqual(len(self.uploads), 1)

    def test_resumed_upload_reads_original_draft_without_repeating_verified_steps(self):
        self.fail_during_upload = self.basis_file
        with self.assertRaises(TimeoutError):
            self.run_writer()
        self.assertEqual(len(self.saved["uploaded"]), 1)
        self.assertEqual(self.saved["draft_id"], "draft-001")
        interrupted = copy.deepcopy(self.saved)

        self.fail_during_upload = None
        self.calls.clear()
        self.uploads.clear()
        result = self.run_writer(interrupted)
        self.assertEqual(result["phase"], "complete")
        self.assertEqual(self.uploads, [self.basis_file])
        self.assertEqual(self.creates, 1)
        self.assertEqual([len(s["wjs"]) for s in self.detail["sscls"]], [1, 1])
        self.assertTrue(any("/layyxq/" in path for _, path in self.calls))
        self.assertEqual([(method, path) for method, path in self.calls if method != "GET"], [
            ("POST", "/yzw-zxfw-lafw/api/v3/layy/ssclfj"),
            ("PATCH", "/yzw-zxfw-lafw/api/v3/zxyj"),
        ])
        self.assertFalse(any("/pz/" in path or path.endswith("/layy/listMz") for _, path in self.calls))

    def test_resumed_draft_saves_only_modified_execution_target_and_party(self):
        result = self.run_writer()
        applicant = self.detail["dsrs"][0]
        applicant["fddbrgddh"] = "13000000000"
        self.facts["request"] = "更新后的示例请求"
        self.facts["applicants"][0]["address"] = "更新后的示例地址"
        self.calls.clear()
        self.uploads.clear()
        self.run_writer(result)
        self.assertEqual(self.detail["zxyjs"][0]["zxqq"], "更新后的示例请求")
        self.assertEqual(applicant["dwzsd"], "更新后的示例地址")
        self.assertEqual(applicant["fddbrgddh"], "13000000000")
        self.assertEqual(self.uploads, [])
        self.assertEqual([(method, path) for method, path in self.calls if method != "GET"], [
            ("PATCH", "/yzw-zxfw-lafw/api/v3/layy/dsr"), ("PATCH", "/yzw-zxfw-lafw/api/v3/zxyj"),
        ])

    def test_case_name_fills_legacy_draft_and_preserves_existing_portal_name(self):
        result = self.run_writer()
        expected = execution_case_name(self.facts)
        self.assertEqual(self.detail["layy"]["ajmc"], expected)

        self.detail["layy"]["ajmc"] = None  # A draft written by an earlier version.
        self.calls.clear()
        result = self.run_writer(result)
        self.assertEqual(self.detail["layy"]["ajmc"], expected)
        self.assertEqual(self.creates, 1)
        self.assertEqual([(method, path) for method, path in self.calls if method != "GET"], [
            ("PATCH", "/yzw-zxfw-lafw/api/v3/layy"),
        ])

        self.detail["layy"]["ajmc"] = "已在官网编辑的案件名称"
        self.calls.clear()
        result = self.run_writer(result)
        self.assertEqual(self.detail["layy"]["ajmc"], "已在官网编辑的案件名称")
        self.assertTrue(all(method == "GET" for method, _ in self.calls))

        self.facts["case_name"] = "律师核对的示例案件名称"
        result = self.run_writer(result)
        report = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertEqual(report["case_name"], self.facts["case_name"])
        self.assertFalse(any(issue["kind"] == "case_name" for issue in report["review_issues"]))

    def test_same_name_replacement_on_official_draft_needs_review(self):
        result = self.run_writer()
        self.detail["sscls"][0]["wjs"][0]["wjbh"] = "different-portal-file"
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        issues = [item for item in review["review_issues"] if item["kind"] == "material"]
        self.assertEqual(len(issues), 1)
        self.assertIn("附件引用无法核实", issues[0]["message"])
        self.uploads.clear()
        with self.assertRaisesRegex(HTTPException, "官网存在同名材料"):
            self.run_writer(result)
        self.assertEqual(self.uploads, [])

    def test_lawyer_practice_number_is_not_sent_as_identity_number(self):
        self.facts['agents'][0].update({'document_type': '律师执业证', 'document_number': 'LAW001'})
        with self.assertRaises(HTTPException) as error:
            self.run_writer()
        self.assertIn('不能混用', str(error.exception.detail))
        self.assertEqual(self.creates, 0)

    def test_live_document_choices_preserve_candidate_pairs_and_resume_same_draft(self):
        self.document_types = [{'text': '居民身份证', 'value': '1501_000015-31'},
                               {'text': '香港永久性居民身份证', 'value': '1501_000015-32'},
                               {'text': '港澳居民來往內地通行證（回鄉證）', 'value': '1501_000015-34'}]
        self.facts['applicants'][0]['legal_representative'] = {
            'name': '示例负责人', 'document_type': '香港永久性居民身份证', 'document_number': '0000 0000 0021',
            'document_candidates': [{'document_type': '港澳居民来往内地通行证', 'document_number': 'H00000000'}],
        }
        self.facts['respondents'][0] = {'name': '示例个人', 'identity_type': 'natural_person',
                                        'document_type': '公民身份证', 'document_number': '990000199001010050',
                                        'gender': '男', 'address': '示例地址', 'nationality': '中国'}
        state = self.run_writer()
        applicant, respondent = self.detail['dsrs']
        self.assertEqual((applicant['fddbrzjlx'], applicant['cfddbrzjlx'], applicant['fddbrzjhm']),
                         ('1501_000015-34', '港澳居民來往內地通行證（回鄉證）', 'H00000000'))
        self.assertEqual((respondent['zjlx'], respondent['czjlx']), ('1501_000015-31', '居民身份证'))
        states = [snapshot.get('identity_documents', {}).get('applicants', {}).get('0')
                  for snapshot in self.checkpoints]
        first_choice = next(choice for choice in states if choice)
        final_choice = state['identity_documents']['applicants']['0']
        self.assertEqual((first_choice['source'], first_choice['source_type']), ('alternate', '港澳居民来往内地通行证'))
        self.assertEqual(final_choice['label'], '港澳居民來往內地通行證（回鄉證）')
        self.assertFalse(first_choice['verified'])
        self.assertTrue(final_choice['verified'])
        visible_facts = {**self.facts, 'execution_run': state}
        self.assertEqual(execution_document_matches(visible_facts)['applicants']['0'], {
            'label': '港澳居民來往內地通行證（回鄉證）', 'verified': True, 'source': 'alternate',
        })
        changed = copy.deepcopy(visible_facts)
        changed['applicants'][0]['legal_representative']['name'] = '另一位负责人'
        self.assertNotIn('applicants', execution_document_matches(changed))
        changed = copy.deepcopy(visible_facts)
        changed['applicants'][0]['legal_representative']['document_candidates'] = []
        self.assertNotIn('applicants', execution_document_matches(changed))
        self.assertLess(self.calls.index(('GET', '/yzw-zxfw-lafw/api/v3/layy/code')),
                        self.calls.index(('POST', '/yzw-zxfw-lafw/api/v3/layy')))
        check = execution_official_check(self.facts, self.materials, state, self.detail)
        self.assertFalse(any('证件类型' in warning or '证件号码' in warning for warning in check['field_warnings']))
        self.assertEqual(self.facts['applicants'][0]['legal_representative']['document_number'], '0000 0000 0021')
        self.calls.clear()
        self.run_writer(state)
        self.assertIn(('GET', '/yzw-zxfw-lafw/api/v3/layy/code'), self.calls)
        self.assertFalse(any(path.endswith('/layy/dsr') for _, path in self.calls))

    def test_existing_natural_party_keeps_its_number_when_a_new_candidate_is_available(self):
        self.facts['respondents'][0] = {'name': '示例个人', 'identity_type': 'natural_person',
                                        'document_type': '公民身份证', 'document_number': '990000199001010050',
                                        'gender': '男', 'address': '示例地址', 'nationality': '中国'}
        state = self.run_writer()
        self.facts['respondents'][0].update(document_type='港澳居民来往内地通行证', document_number='H00000000',
                                            document_candidates=[{'document_type': '公民身份证',
                                                                  'document_number': '990000199001010050'}])
        self.calls.clear()
        self.run_writer(state)
        self.assertEqual(self.detail['dsrs'][1]['zjhm'], '990000199001010050')
        self.assertFalse(any(path.endswith('/layy/dsr') for _, path in self.calls))

    def test_ai_maps_only_an_available_option_and_a_supplied_pair(self):
        self.facts['applicants'][0]['legal_representative'] = {
            'name': '示例负责人', 'document_type': '港人回内地证', 'document_number': 'H00000000',
        }
        calls = []

        async def classify(candidates, options):
            calls.append((candidates, options))
            return 0, 1

        state = self.run_writer(classify_document=classify)
        self.assertEqual(calls, [(['港人回内地证'], ['居民身份证', '港澳居民来往内地通行证'])])
        self.assertEqual(self.detail['dsrs'][0]['fddbrzjhm'], 'H00000000')
        self.assertEqual(self.detail['dsrs'][0]['fddbrzjlx'], '1501_000015-4')
        self.run_writer(state, classify_document=classify)
        self.assertEqual(len(calls), 1)

    def test_invalid_ai_choice_stops_before_draft_writes(self):
        self.facts['applicants'][0]['legal_representative'] = {
            'name': '示例负责人', 'document_type': '港人回内地证', 'document_number': 'H00000000',
        }

        async def classify(candidates, options):
            return 0, len(options)

        with self.assertRaises(HTTPException) as captured:
            self.run_writer(classify_document=classify)
        self.assertEqual(captured.exception.detail['issues'][0]['field'], 'legal_representative')
        self.assertEqual(captured.exception.detail['issues'][0]['reason'], 'document_option_uncertain')
        self.assertEqual(self.creates, 0)

    def test_single_malformed_representative_id_reports_missing_alternate_details(self):
        self.facts['applicants'][0]['legal_representative'] = {
            'name': '示例负责人', 'document_type': '香港永久性居民身份证', 'document_number': '0000 0000 0021',
        }
        with self.assertRaises(HTTPException) as captured:
            self.run_writer()
        issue = captured.exception.detail['issues'][0]
        self.assertEqual(issue['reason'], 'document_number_format')
        self.assertEqual(issue['candidate_count'], 1)
        self.assertIn('当前只有一组「香港永久性居民身份证」信息', issue['message'])
        self.assertIn('另一份证件', issue['message'])
        self.assertNotIn('0000 0000 0021', issue['message'])
        self.assertEqual(self.creates, 0)

    def test_representative_label_without_number_reports_an_incomplete_pair(self):
        self.facts['applicants'][0]['legal_representative'] = {
            'name': '示例负责人', 'document_type': '香港永久性居民身份证',
        }
        with self.assertRaises(HTTPException) as captured:
            self.run_writer()
        issue = captured.exception.detail['issues'][0]
        self.assertEqual(issue['reason'], 'document_pair_missing')
        self.assertEqual(issue['candidate_count'], 0)
        self.assertEqual(self.creates, 0)

    def test_unavailable_or_ambiguous_document_type_does_not_create_a_draft(self):
        self.facts['applicants'][0]['legal_representative'] = {
            'name': '示例负责人', 'document_type': '香港永久性居民身份证', 'document_number': 'Z000001(2)',
        }
        for reason, candidates in (('document_option_unavailable', []), ('document_number_conflict', [
                {'document_type': '港澳居民来往内地通行证', 'document_number': 'H00000000'},
                {'document_type': '港澳居民来往内地通行证', 'document_number': 'H00000011'}])):
            self.facts['applicants'][0]['legal_representative']['document_candidates'] = candidates
            with self.subTest(candidates=candidates), self.assertRaises(HTTPException) as captured:
                self.run_writer()
            issue = captured.exception.detail['issues'][0]
            self.assertEqual((issue['field'], issue['role'], issue['index']), ('legal_representative', 'applicants', 0))
            self.assertEqual(issue['reason'], reason)
            self.assertEqual(self.creates, 0)
        self.assertTrue(all(method == 'GET' or path.endswith('/ysajlist') for method, path in self.calls))


class ExecutionServiceAddressTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.slot = {'id': 'slot-1', 'clmc': '送达地址确认书', 'wjs': []}
        self.detail = {'sscls': [self.slot]}
        self.draft = {'id': 'draft-1', 'fyid': 'court-1', 'ajlx': EXECUTION_CASE_TYPE}
        self.facts = {'service_contact': {'mobile': '13800000000', 'address': '示例路1号'}}
        self.state = {}
        self.addresses = [{'bh': 'address-1', 'xxdz': '示例路1号'}]
        self.signatures = [{'osspath': 'saved-signature', 'version': 'version-1', 'qssj': 'signature-time'}]
        self.requests = []
        self.generation_payload = None
        self.lose_response = False

    async def api(self, method, path, payload=None):
        self.assertEqual(method, 'POST')
        self.requests.append(path)
        if path.endswith('/yjsd/list'):
            return {'data': {'records': self.addresses}}
        if path.endswith('/dzqmList'):
            return {'records': self.signatures}
        if path.endswith('/ssclfj/upload'):
            self.assertEqual(self.state['pending']['kind'], 'service_address')
            self.generation_payload = copy.deepcopy(payload)
            self.slot['wjs'].append({'id': 'attachment-1'})
            if self.lose_response:
                raise TimeoutError('模拟生成响应丢失')
            return {}
        raise AssertionError(path)

    async def read(self):
        return copy.deepcopy(self.detail), self.draft

    async def mark(self, stage, message, **changes):
        self.state.update(changes)

    async def generate(self):
        await _write_execution_service_address(self.facts, self.state, self.api, self.read, self.mark)

    async def test_reads_back_generated_confirmation_and_reuses_attachment(self):
        await self.generate()
        generated = copy.deepcopy(self.state['service_address'])
        self.assertEqual(generated['status'], 'generated')
        self.assertEqual(generated['file_key'], 'attachment-1')
        self.assertEqual(generated['signature_version'], 'version-1')
        await self.generate()
        self.assertEqual(self.state['service_address'], generated)
        self.assertEqual(len(self.requests), 3)

    async def test_official_review_flags_replaced_or_stale_confirmation(self):
        await self.generate()
        self.state.update({'draft_id': 'draft-1', 'court_id': 'court-1'})
        self.detail['layy'] = self.draft
        result = execution_official_check(self.facts, [], self.state, self.detail)
        self.assertTrue(result['service_address_verified'])

        self.facts['service_contact']['mobile'] = '13800000001'
        result = execution_official_check(self.facts, [], self.state, self.detail)
        self.assertTrue(result['service_address_generated'])
        self.assertFalse(result['service_address_verified'])
        self.assertIn('官网已附送达地址确认书，请核对签名和送达信息', result['field_warnings'])

        self.facts['service_contact']['mobile'] = '13800000000'
        self.slot['wjs'][0]['id'] = 'replacement'
        result = execution_official_check(self.facts, [], self.state, self.detail)
        self.assertTrue(result['service_address_generated'])
        self.assertFalse(result['service_address_verified'])

    async def test_generates_on_current_draft_and_recovers_lost_response(self):
        self.lose_response = True
        with self.assertRaises(TimeoutError):
            await self.generate()
        payload = self.generation_payload
        self.assertEqual((payload['layyid'], payload['fyId'], payload['ssclid']), ('draft-1', 'court-1', 'slot-1'))
        self.assertEqual((payload['sddzxxId'], payload['qmPath'], payload['sjhm']), ('address-1', 'saved-signature', '13800000000'))

        await self.generate()
        self.assertIsNone(self.state['pending'])
        self.assertEqual(self.state['service_address']['status'], 'generated')
        self.assertEqual(self.state['service_address']['file_count'], 1)
        self.assertEqual(self.requests.count('/yzw-zxfw-lafw/api/v3/layy/ssclfj/upload'), 1)

        self.facts['service_contact']['mobile'] = '13800000001'
        await self.generate()
        self.assertEqual(self.state['service_address']['status'], 'attached')
        self.assertIn('请核对', self.state['service_address']['warning'])
        self.assertEqual(len(self.slot['wjs']), 1)

    async def test_missing_slot_contact_and_unmatched_address_keep_draft_for_review(self):
        self.detail['sscls'] = []
        await self.generate()
        self.assertIn('栏位', self.state['service_address']['warning'])
        self.detail['sscls'] = [self.slot]
        self.facts['service_contact']['mobile'] = ''
        await self.generate()
        self.assertIn('送达手机号码', self.state['service_address']['warning'])
        self.assertEqual(self.state['service_address']['missing_fields'], ['mobile'])
        self.assertFalse(self.requests)

        self.facts['service_contact']['address'] = ''
        await self.generate()
        self.assertIn('送达手机号码和送达地址', self.state['service_address']['warning'])
        self.assertEqual(self.state['service_address']['missing_fields'], ['mobile', 'address'])
        self.assertFalse(self.requests)

        self.facts['service_contact'].update(mobile='13800000000', address='示例路1号')
        self.addresses[0]['xxdz'] = '示例路2号'
        await self.generate()
        self.assertEqual(self.state['service_address']['status'], 'needs_review')
        self.assertIn('不一致', self.state['service_address']['warning'])
        self.assertIsNone(self.generation_payload)

    async def test_uncertain_generation_with_no_attachment_is_not_reissued(self):
        self.state['pending'] = {'kind': 'service_address', 'slot_id': 'slot-1'}
        with self.assertRaisesRegex(HTTPException, '上次生成送达地址确认书结果未确认'):
            await self.generate()
        self.assertFalse(self.requests)


class ExecutionPaymentAccountTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.slot = {'id': 'payment-slot', 'cllx': '11800016-36', 'clmc': '收款账户确认书', 'wjs': []}
        self.draft = {'id': 'draft-1', 'fyid': 'court-1', 'ajlx': EXECUTION_CASE_TYPE}
        applicant = {'name': '示例有限责任公司', 'document_number': 'CREDIT-TEST', 'identity_type': 'legal_entity'}
        self.detail = {'sscls': [self.slot], 'dsrs': [{'id': 'applicant-1', 'ssdw': '1501_100225-1',
                                                     'dwmc': applicant['name'], 'zzhm': applicant['document_number']}]}
        self.facts = {'applicants': [applicant], 'payment_account': {
            'holder': applicant['name'], 'account_number': '001234567890', 'bank_name': '示例银行股份有限公司城区支行',
            'contact_phone': '13800000000', 'confirmed': True,
        }}
        self.state = {}
        self.profile = None
        self.writes = []
        self.lose_response = ''
        self.fail_attachment_readback = False
        self.signature_count = 1

    async def api(self, method, path, payload=None):
        endpoint = path.rsplit('/', 1)[-1]
        if endpoint == 'list':
            return {'total': int(self.profile is not None), 'data': [self.profile] if self.profile else []}
        if endpoint == 'detail':
            return self.profile
        if endpoint == 'khhList':
            if payload['pcCode'] == '0':
                return [{'text': '示例银行', 'value': 'category-1'}]
            self.assertEqual(payload['name'], '城区支行')
            return [{'text': '示例银行城区支行', 'value': 'branch-1'}]
        if endpoint == 'dzqmList':
            self.assertEqual(payload, {'pageNum': 1, 'limit': 1000})
            return {'total': self.signature_count, 'data': [{'osspath': 'saved-signature'}]}
        if endpoint == 'add':
            self.assertEqual(self.state['pending']['kind'], 'payment_account_profile')
            self.writes.append((method, endpoint, payload))
            self.profile = {**payload, 'bh': payload.get('bh', 'profile-1'), 'wjmc': '收款账户确认书.pdf',
                            'wjyl': 'https://example.test/court/payment.pdf?preview=123'}
            if self.lose_response == endpoint:
                raise TimeoutError('模拟生成响应丢失')
            return {}
        if endpoint == 'skzhxx':
            self.assertEqual(self.state['pending']['kind'], 'payment_account_attachment')
            self.writes.append((method, endpoint, payload))
            attachment = {'id': 'attachment-1', 'ssryId': payload['dsrId'], 'wjbh': 'court/payment.pdf'}
            self.slot['wjs'].append(attachment)
            if self.lose_response == endpoint:
                raise TimeoutError('模拟关联响应丢失')
            return attachment
        self.fail('unexpected court API: ' + path)

    async def read(self):
        if self.fail_attachment_readback and (self.state.get('pending') or {}).get('attachment_ref'):
            self.fail_attachment_readback = False
            raise TimeoutError('模拟关联后回读失败')
        return copy.deepcopy(self.detail), self.draft

    async def mark(self, stage, message, **changes):
        self.state.update(changes)

    async def generate(self, materials=()):
        await _write_execution_payment_account(self.facts, self.state, self.api, self.read, self.mark, materials=materials)

    async def test_signs_reviewed_account_and_links_to_verified_applicant_once(self):
        await self.generate()
        self.assertEqual(self.writes, [
            ('POST', 'add', {'skrxm': '示例有限责任公司', 'zjhm': 'CREDIT-TEST', 'skrzh': '001234567890',
                              'skrkhh': '示例银行城区支行', 'khhlb': 'category-1', 'khhlbMc': '示例银行',
                              'lhh': 'branch-1', 'lxfs': '13800000000', 'sfbrzh': '3', 'qmPath': 'saved-signature'}),
            ('POST', 'skzhxx', {'dsrId': 'applicant-1', 'layyId': 'draft-1', 'fyid': 'court-1',
                                'dsrmc': '示例有限责任公司', 'skzhxxId': 'profile-1', 'ssclid': 'payment-slot',
                                'clmc': '收款账户确认书'}),
        ])
        result = self.state['payment_account'].copy()
        self.assertEqual((result['status'], result['file_key']), ('generated', 'attachment-1'))
        await self.generate()
        self.assertEqual(self.state['payment_account'], result)
        self.assertEqual(len(self.writes), 2)

    async def test_requires_review_before_using_signature_or_contact(self):
        self.facts['payment_account']['confirmed'] = False
        await self.generate()
        self.assertIn('请核对户名', self.state['payment_account']['warning'])
        self.assertEqual(self.state['payment_account']['action'], 'confirm')
        self.facts['payment_account'].update(confirmed=True, contact_phone='')
        self.facts['_execution_company_phone_preset'] = '13800000000'
        await self.generate()
        self.assertIn('收款联系方式', self.state['payment_account']['warning'])
        self.assertNotIn('action', self.state['payment_account'])
        self.assertFalse(self.writes)

    async def test_blank_contact_uses_primary_agent_and_bank_uses_official_directory(self):
        self.facts['_execution_payment_phone_default'] = '13800000012'
        self.facts['applicants'][0]['mobile'] = '13800000011'
        self.facts['payment_account'].update(contact_phone='', bank_name='广东省省（自治区） 示例银行股份有限公司城区支行')
        await self.generate()
        self.assertEqual([endpoint for _, endpoint, _ in self.writes], ['add', 'skzhxx'])
        self.assertEqual(self.writes[0][2]['lxfs'], '13800000012')
        self.assertEqual(self.writes[0][2]['skrkhh'], '示例银行城区支行')
        self.assertEqual(self.state['payment_account']['bank_name'], '示例银行城区支行')
        self.assertEqual(self.facts['payment_account']['contact_phone'], '')

    async def test_court_bank_directory_abbreviates_category_but_returns_full_branch_name(self):
        async def api(method, path, payload):
            self.assertEqual(method, 'GET')
            self.assertTrue(path.endswith('/khhList'))
            if payload['pcCode'] == '0':
                return [{'text': '建设银行', 'value': '105'}, {'text': '其他银行', 'value': '999'}]
            self.assertEqual((payload['pcCode'], payload['name']), ('105', '东莞大朗支行'))
            return [{'text': '中国建设银行东莞另一支行', 'value': 'another'},
                    {'text': '中国建设银行股份有限公司东莞大朗支行', 'value': 'target'}]

        result = await _execution_payment_bank(api, '广东省省(自治区)中国建设银行股份有限公司东莞大朗支行')
        self.assertEqual(result, {'khhlb': '105', 'khhlbMc': '建设银行',
                                  'skrkhh': '中国建设银行股份有限公司东莞大朗支行', 'lhh': 'target'})

    async def test_default_does_not_disqualify_existing_signed_profile(self):
        self.facts['_execution_payment_phone_default'] = '13800000012'
        self.facts['payment_account'].update(contact_phone='', bank_name='广东省省(自治区)示例银行股份有限公司城区支行')
        self.profile = {'bh': 'existing-signed', 'skrxm': self.facts['applicants'][0]['name'], 'zjhm': 'CREDIT-TEST',
                        'skrzh': '001234567890', 'skrkhh': '示例银行城区支行', 'sfbrzh': '3', 'lxfs': '13800000000',
                        'wjmc': '已签名确认书.pdf', 'wjyl': 'https://example.test/court/payment.pdf'}
        await self.generate()
        self.assertEqual([endpoint for _, endpoint, _ in self.writes], ['skzhxx'])
        self.assertEqual(self.state['payment_account']['bank_name'], '示例银行城区支行')

    async def test_explicit_contact_is_not_replaced_by_agent_default(self):
        self.facts['_execution_payment_phone_default'] = '13800000012'
        await self.generate()
        self.assertEqual(self.writes[0][2]['lxfs'], '13800000000')

    async def test_without_existing_profile_automatically_signs_case_account_from_selected_material(self):
        with tempfile.TemporaryDirectory(prefix='execution-account-') as folder:
            source = Path(folder) / '执行收款账户资料.txt'
            source.write_text('示例账户资料', encoding='utf-8')
            stat = source.stat()
            self.facts['payment_account'].update(
                confirmed=False, source_verified=True, source_path=str(source), source_size_bytes=stat.st_size,
                source_mtime_ns=stat.st_mtime_ns, source_applicant_document_number='CREDIT-TEST',
            )
            materials = [{'path': str(source), 'selected': True, 'readable': True}]
            self.assertIsNone(self.profile)
            await self.generate(materials)
            await self.generate(materials)
        self.assertEqual([endpoint for _, endpoint, _ in self.writes], ['add', 'skzhxx'])
        self.assertEqual(self.writes[0][2]['qmPath'], 'saved-signature')
        self.assertEqual(self.writes[0][2]['skrzh'], '001234567890')
        self.assertEqual(self.slot['wjs'][0]['ssryId'], 'applicant-1')
        self.assertEqual(self.state['payment_account']['status'], 'generated')

    async def test_changed_account_source_is_not_signed(self):
        self.facts['payment_account'].update(confirmed=False, source_verified=True, source_path='/unavailable.txt')
        await self.generate()
        self.assertIn('重新识别', self.state['payment_account']['warning'])
        self.assertFalse(self.writes)

    async def test_new_individual_applicant_confirmation_uses_lawyer_signature(self):
        self.facts['applicants'][0].update(name='示例个人', identity_type='natural_person', document_number='990000199001010050')
        self.detail['dsrs'][0] = {'id': 'applicant-1', 'ssdw': '1501_100225-1',
                                 'xm': '示例个人', 'zjhm': '990000199001010050'}
        self.facts['payment_account']['holder'] = '示例个人'
        await self.generate()
        self.assertEqual([endpoint for _, endpoint, _ in self.writes], ['add', 'skzhxx'])
        self.assertEqual(self.writes[0][2]['sfbrzh'], '2')
        self.assertEqual(self.writes[0][2]['zjhm'], '990000199001010050')
        self.assertEqual(self.writes[0][2]['qmPath'], 'saved-signature')
        self.assertEqual(self.slot['wjs'][0]['ssryId'], 'applicant-1')

    async def test_exact_unsigned_company_profile_is_signed_in_place(self):
        self.profile = {'bh': 'existing-unsigned', 'skrxm': self.facts['applicants'][0]['name'], 'zjhm': 'CREDIT-TEST',
                        'skrzh': '001234567890', 'skrkhh': '示例银行城区支行', 'sfbrzh': '3', 'lxfs': '13800000000'}
        await self.generate()
        self.assertEqual([endpoint for _, endpoint, _ in self.writes], ['add', 'skzhxx'])
        self.assertEqual(self.writes[0][2]['bh'], 'existing-unsigned')
        self.assertEqual(self.writes[0][2]['qmPath'], 'saved-signature')
        self.assertEqual(self.writes[1][2]['skzhxxId'], 'existing-unsigned')

    async def test_reuses_unique_signed_account_without_requiring_reentry(self):
        self.profile = {'bh': 'saved-profile', 'skrxm': self.facts['applicants'][0]['name'], 'zjhm': 'CREDIT-TEST',
                        'skrzh': '001234567890', 'skrkhh': '示例银行城区支行',
                        'wjmc': '已签名确认书.pdf', 'wjyl': 'https://example.test/court/payment.pdf'}
        self.facts.pop('payment_account')
        await self.generate()
        self.assertEqual([endpoint for _, endpoint, _ in self.writes], ['skzhxx'])
        self.assertEqual(self.writes[0][2]['skzhxxId'], 'saved-profile')
        self.assertEqual(self.state['payment_account']['status'], 'generated')

    async def test_conflicting_materials_prevent_reusing_a_plausible_profile(self):
        self.facts['payment_account']['confirmed'] = False
        self.facts['payment_account_source_conflict'] = True
        self.facts['payment_account_source_issue'] = {'reason': 'multiple_accounts', 'field': 'account_number',
                                                      'message': '识别到多组收款账户，请核对本案使用的账号'}
        await self.generate()
        self.assertEqual(self.state['payment_account']['warning'], '识别到多组收款账户，请核对本案使用的账号')
        self.assertEqual(self.state['payment_account']['field'], 'account_number')
        self.assertEqual(self.state['payment_account']['action'], 'edit')
        self.assertFalse(self.writes)

    async def test_unread_account_source_requests_local_recognition_without_writing(self):
        self.facts.pop('payment_account')
        self.facts.update(payment_account_source_conflict=True, payment_account_source_issue={
            'reason': 'unreadable_source', 'message': '「示例收款资料.pdf」未能识别，请重新识别',
        })
        await self.generate()
        self.assertEqual(self.state['payment_account']['warning'], '「示例收款资料.pdf」未能识别，请重新识别')
        self.assertEqual(self.state['payment_account']['action'], 'recognize')
        self.assertFalse(self.writes)

    async def test_incomplete_account_without_profile_identifies_missing_field(self):
        self.facts['payment_account'].update(bank_name='', confirmed=False)
        await self.generate()
        self.assertEqual(self.state['payment_account']['field'], 'bank_name')
        self.assertIn('补充收款账户开户行', self.state['payment_account']['warning'])
        self.assertFalse(self.writes)

    async def test_lost_profile_response_is_resumed_as_existing_profile(self):
        self.lose_response = 'add'
        with self.assertRaises(TimeoutError):
            await self.generate()
        await self.generate()
        self.assertIsNone(self.state['pending'])
        self.assertEqual(self.state['payment_account']['status'], 'generated')
        self.assertEqual([endpoint for _, endpoint, _ in self.writes], ['add', 'skzhxx'])

    async def test_incomplete_signature_list_does_not_sign(self):
        self.signature_count = 2
        await self.generate()
        self.assertIn('签名列表未完整回读', self.state['payment_account']['warning'])
        self.assertFalse(self.writes)

    async def test_lost_attachment_response_needs_same_applicant_and_source_file(self):
        self.lose_response = 'skzhxx'
        with self.assertRaises(TimeoutError):
            await self.generate()
        attachment = self.slot['wjs'][0]
        attachment['ssryId'] = 'other-party'
        with self.assertRaisesRegex(HTTPException, '未能唯一回读'):
            await self.generate()
        attachment['ssryId'] = 'applicant-1'
        attachment['wjbh'] = 'court/different.pdf'
        with self.assertRaisesRegex(HTTPException, '未能唯一回读'):
            await self.generate()
        attachment['wjbh'] = 'court/payment.pdf'
        await self.generate()
        self.assertIsNone(self.state['pending'])
        self.assertEqual(self.state['payment_account']['status'], 'generated')
        self.assertEqual([endpoint for _, endpoint, _ in self.writes], ['add', 'skzhxx'])

    async def test_acknowledged_attachment_is_recovered_by_reference_after_read_failure(self):
        self.fail_attachment_readback = True
        with self.assertRaises(TimeoutError):
            await self.generate()
        self.assertEqual(self.state['pending']['attachment_ref'], 'attachment-1')
        self.slot['wjs'][0]['wjbh'] = 'draft/payment.pdf'
        await self.generate()
        self.assertIsNone(self.state['pending'])
        self.assertEqual(self.state['payment_account']['status'], 'generated')
        self.assertEqual([endpoint for _, endpoint, _ in self.writes], ['add', 'skzhxx'])


if __name__ == '__main__':
    unittest.main()

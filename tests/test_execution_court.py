import asyncio
import copy
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from backend.execution_court import (
    EXECUTION_CASE_TYPE, build_execution_basis_updates, build_execution_target_update,
    execution_party_payload, resolve_basis_category, run_execution_draft,
)


class ExecutionCourtPreparationTests(unittest.TestCase):
    def setUp(self):
        self.draft = {'id': 'draft-1', 'fyid': 'court-1', 'ajlx': EXECUTION_CASE_TYPE}
        self.case = {'cah': '（2025）示01民初1号', 'cajbh': 'case-1', 'nfydm': 'court-2',
                     'cfydmTranslateText': '示例市人民法院', 'cajbs': 'case-code'}
        self.options = [{'text': '民商', 'value': '1501_11400101-1'}]
        self.facts = {'basis_type': '民商', 'basis_number': self.case['cah']}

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
            'agents': [{'name': '示例律师', 'document_number': 'ID001', 'practice_number': 'LAW001', 'law_firm': '示例律所'}],
        }
        self.case = {'cah': self.facts['basis_number'], 'cajbh': 'case-1', 'nfydm': 'court-1', 'cfydmTranslateText': '示例人民法院', 'cajbs': 'case-code'}
        self.cases = [self.case]
        self.issuers = [{'text': '广东省示例市中级人民法院', 'value': 'court-2'}]
        self.official_case = None
        self.detail = None
        self.creates = 0
        self.party_posts = 0
        self.saved = {}
        self.fail_after_party = False
        self.fail_after_create = False
        self.fail_after_material = False

    async def checkpoint(self, state):
        self.saved = copy.deepcopy(state)

    async def upload(self, path, court, kind):
        return 'temporary-object-' + path.name

    async def api(self, method, path, payload=None):
        payload = copy.deepcopy(payload or {})
        if path.endswith('/pz/court/tree/all'):
            return [{'text': '示例人民法院', 'value': 'court-1'}]
        if '/pz/fyinfo/' in path:
            return {'id': 'court-1', 'sfId': 'province-1', 'cs': '示例市'}
        if '/pz/fy/ajlx/' in path:
            return [{'value': EXECUTION_CASE_TYPE}]
        if path.endswith('/layy/listMz'):
            return [{'text': '民商', 'value': '1501_11400101-1'}]
        if path.endswith('/ysajlist'):
            return self.cases
        if path.endswith('/pz/fy/court-1'):
            self.assertEqual(method, 'GET')
            return self.issuers
        if '/api/v1/ajxx/' in path:
            self.assertEqual(method, 'GET')
            self.assertEqual(path, '/yzw-zxfw-ajfw/api/v1/ajxx/%EF%BC%882026%EF%BC%89%E7%B2%A401%E6%B0%91%E7%BB%882%E5%8F%B7')
            return self.official_case
        if '/pz/layymb/' in path:
            return {'sscl': [{'name': '执行申请书'}, {'name': '执行依据文书'}]}
        if path.endswith('/user/info'):
            return {'cId': 'account-1', 'cJs': '1', 'cDsrlx': '1501_000011-1'}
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
        if '/layyxq/' in path:
            return copy.deepcopy(self.detail)
        if path.endswith('/layy/ysxx'):
            self.detail['layy'].update(payload)
            return {}
        if path.endswith('/zxyj'):
            if not self.detail['zxyjs']:
                payload['id'] = 'basis-1'
                self.detail['zxyjs'] = [payload]
            else:
                self.detail['zxyjs'][0].update(payload)
            return {}
        if path.endswith('/layy/dsr'):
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
            next(x for x in self.detail['dlrs'] if x['id'] == payload['id']).update(payload)
            return {}
        if path.endswith('/layy/ssclfj'):
            next(x for x in self.detail['sscls'] if x['id'] == payload['ssclid'])['wjs'].append(payload)
            if self.fail_after_material:
                self.fail_after_material = False
                raise TimeoutError('模拟材料登记响应丢失')
            return {}
        raise AssertionError((method, path))

    def run_writer(self, state=None):
        return asyncio.run(run_execution_draft(self.facts, self.materials, state or {}, self.api, self.upload, self.checkpoint))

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

    def test_resumes_existing_draft_and_links_the_effective_appellate_case(self):
        draft_id = asyncio.run(self.api('POST', '/layy'))
        self.cases.append({'cah': '（2026）粤01民终2号', 'cajbh': 'case-2', 'nfydm': 'court-2',
                           'cfydmTranslateText': '广东省示例市中级人民法院', 'cajbs': 'appellate-code'})
        self.facts.update({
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
        self.assertEqual(basis['jbjg'], 'court-2')
        self.assertEqual(basis['jbjgMc'], '广东省示例市中级人民法院')
        self.run_writer(result)
        self.assertEqual(self.creates, 1)
        self.assertEqual(len(self.detail['zxyjs']), 1)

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
        with self.assertRaises(HTTPException):
            self.run_writer(result)
        self.assertEqual([len(s['wjs']) for s in self.detail['sscls']], [1, 1])

    def test_lost_material_response_recovers_by_readback(self):
        self.fail_after_material = True
        with self.assertRaises(TimeoutError):
            self.run_writer()
        self.assertEqual(self.saved['pending']['kind'], 'material')
        self.run_writer(self.saved)
        self.assertEqual([len(s['wjs']) for s in self.detail['sscls']], [1, 1])

    def test_lawyer_practice_number_is_not_sent_as_identity_number(self):
        self.facts['agents'][0].update({'document_type': '律师执业证', 'document_number': 'LAW001'})
        with self.assertRaises(HTTPException) as error:
            self.run_writer()
        self.assertIn('不能混用', str(error.exception.detail))
        self.assertEqual(self.creates, 0)

    def test_reviewed_hk_representative_and_citizen_id_reach_official_draft(self):
        self.facts['applicants'][0]['legal_representative'] = {
            'name': '示例负责人', 'document_type': '港澳居民来往内地通行证', 'document_number': 'H00000000'}
        self.facts['respondents'][0] = {'name': '示例个人', 'identity_type': 'natural_person',
                                        'document_type': '公民身份号码', 'document_number': '990000199001010050',
                                        'gender': '男', 'address': '示例地址', 'nationality': '中国'}
        self.run_writer()
        self.assertEqual(self.detail['dsrs'][0]['fddbrzjlx'], '1501_000015-4')
        self.assertEqual(self.detail['dsrs'][1]['zjlx'], '1501_000015-1')


if __name__ == '__main__':
    unittest.main()

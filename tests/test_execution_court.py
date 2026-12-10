import asyncio
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend.execution_court import (
    EXECUTION_CASE_TYPE, _write_execution_service_address, build_execution_basis_updates, build_execution_target_update,
    _write_execution_payment_account,
    execution_case_name,
    defer_unavailable_execution_other_materials, execution_official_check, execution_party_matches, execution_party_payload,
    plan_execution_materials, resolve_basis_category, run_execution_draft,
)


class ExecutionCourtPreparationTests(unittest.TestCase):
    def setUp(self):
        self.draft = {'id': 'draft-1', 'fyid': 'court-1', 'ajlx': EXECUTION_CASE_TYPE}
        self.case = {'cah': '（2025）示01民初1号', 'cajbh': 'case-1', 'nfydm': 'court-2',
                     'cfydmTranslateText': '示例市人民法院', 'cajbs': 'case-code'}
        self.options = [{'text': '民商', 'value': '1501_11400101-1'}]
        self.facts = {'basis_type': '民商', 'basis_number': self.case['cah']}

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
        self.assertEqual(plan_execution_materials([property_clue, notice], slots), [
            (property_clue, '被执行人财产线索（如有）'), (notice, '其它材料'),
        ])
        override = {**property_clue, 'official_slot': '其它材料'}
        self.assertEqual(plan_execution_materials([override], slots), [(override, '其它材料')])
        with self.assertRaises(HTTPException):
            plan_execution_materials([notice], slots + ['其他材料'])
        with self.assertRaises(HTTPException):
            plan_execution_materials([property_clue], ['执行依据文书', '其他材料'])

    def test_absent_other_slot_defers_only_other_material_destinations(self):
        notice = {"name": "示例通知函.pdf", "category": "other"}
        explicit = {**notice, "official_slot": "其他材料"}
        basis = {"name": "示例判决.pdf", "category": "enforcement_basis"}
        slots = ["执行申请书", "执行依据文书"]
        uploadable, deferred = defer_unavailable_execution_other_materials([basis, notice, explicit], slots)
        self.assertEqual(uploadable, [basis])
        self.assertEqual(deferred, [notice, explicit])
        self.assertEqual(defer_unavailable_execution_other_materials([notice], slots + ["其它材料"]), ([notice], []))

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
        self.assertEqual(payload['sjhm'], '01012345678')
        self.assertEqual(payload['fddbrsjhm'], '13800000000')
        self.assertTrue(execution_party_matches(payload, payload))
        self.assertFalse(execution_party_matches({**payload, 'zcdq': ''}, payload))
        self.assertFalse(execution_party_matches({**payload, 'sjhm': ''}, payload))
        self.assertNotIn('sjhm', execution_party_payload({**party, 'mobile': ''}, 'applicants', self.draft))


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
        self.fail_during_upload = None
        self.calls = []
        self.uploads = []

    async def checkpoint(self, state):
        self.saved = copy.deepcopy(state)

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

    def test_company_phone_preset_only_fills_missing_execution_applicant_phone(self):
        self.facts["_execution_company_phone_preset"] = "13800000001"
        result = self.run_writer()
        applicant, respondent = self.detail['dsrs']
        self.assertEqual(applicant['sjhm'], "13800000001")
        self.assertNotIn("sjhm", respondent)
        self.assertFalse(self.facts["applicants"][0].get("mobile"))
        self.facts["_execution_company_phone_preset"] = "13800000002"
        result = self.run_writer(result)
        self.assertEqual(self.detail['dsrs'][0]['sjhm'], "13800000001")
        self.facts["applicants"][0]["mobile"] = "13800000003"
        self.run_writer(result)
        self.assertEqual(self.detail['dsrs'][0]['sjhm'], "13800000003")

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

    def test_absent_other_slot_does_not_block_supported_materials_and_is_reported(self):
        notice = Path(self.temp.name) / "示例通知函.pdf"
        notice.write_bytes(b"notice")
        self.materials.append({"name": notice.name, "path": str(notice), "selected": True, "readable": True, "category": "other"})
        result = self.run_writer()
        self.assertEqual(result["phase"], "complete")
        self.assertEqual(self.uploads, [self.application, self.basis_file])
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertTrue(any(notice.name in warning and "无此栏位" in warning for warning in review["field_warnings"]))
        self.assertEqual(len(self.detail['sscls'][1]['wjs']), 1)

    def test_property_clue_is_linked_to_the_respondent_and_resumes_without_duplicates(self):
        existing = self.run_writer()
        clue = Path(self.temp.name) / "示例续封清单.pdf"
        clue.write_bytes(b"clue")
        self.materials.append({"name": clue.name, "path": str(clue), "selected": True, "readable": True,
                               "category": "property_clues", "property_respondent": "TEST002"})
        self.fail_after_material = True
        with self.assertRaises(TimeoutError):
            self.run_writer(existing)
        self.assertEqual(self.saved['pending']['kind'], 'property_clue')
        result = self.run_writer(self.saved)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(self.uploads, [self.application, self.basis_file, clue])
        [official_clue] = self.detail['zxxses']
        self.assertEqual(official_clue['bzxrId'], self.detail['dsrs'][1]['id'])
        self.assertEqual(official_clue['wjs'][0]['name'], clue.name)
        review = execution_official_check(self.facts, self.materials, result, self.detail)
        self.assertEqual(review['material_count'], 3)
        self.assertFalse(any(clue.name in warning for warning in review['field_warnings']))

    def test_property_clue_reads_local_text_to_choose_between_respondents(self):
        other = {**self.facts['respondents'][0], 'name': '示例丙公司', 'document_number': 'TEST003'}
        self.facts['respondents'].append(other)
        clue = Path(self.temp.name) / "示例续封清单.pdf"
        clue.write_bytes(b"clue")
        self.materials.append({"name": clue.name, "path": str(clue), "selected": True,
                               "readable": True, "category": "property_clues"})
        with patch('backend.automated_filing._read_text', return_value='继续查封示例丙公司名下财产'):
            result = self.run_writer()
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(self.detail['zxxses'][0]['bzxrId'], self.detail['dsrs'][2]['id'])

    def test_property_clue_resumes_second_reviewed_respondent_without_repeating_first(self):
        other = {**self.facts['respondents'][0], 'name': '示例丙公司', 'document_number': 'TEST003'}
        self.facts['respondents'].append(other)
        clue = Path(self.temp.name) / "示例多方续封裁定.pdf"
        clue.write_bytes(b"clue")
        item = {"name": clue.name, "path": str(clue), "selected": True, "readable": True,
                "category": "property_clues", "property_respondent": "TEST002"}
        self.materials.append(item)
        first = self.run_writer()
        item["property_respondents"] = ["TEST002", "TEST003", " TEST003 "]
        self.fail_after_material = True
        with self.assertRaises(TimeoutError):
            self.run_writer(first)
        second_id = self.detail['dsrs'][2]['id']
        first_id = self.detail['dsrs'][1]['id']
        self.assertEqual(self.saved['pending']['respondent_id'], second_id)
        finished = self.run_writer(self.saved)
        self.assertEqual([row['bzxrId'] for row in self.detail['zxxses']], [first_id, second_id])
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

    def test_property_clue_with_several_owners_requires_reviewed_selection(self):
        other = {**self.facts['respondents'][0], 'name': '示例丙公司', 'document_number': 'TEST003'}
        self.facts['respondents'].append(other)
        clue = Path(self.temp.name) / "示例多方续封裁定.pdf"
        clue.write_bytes(b"clue")
        self.materials.append({"name": clue.name, "path": str(clue), "selected": True, "readable": True,
                               "category": "property_clues", "property_respondent": "TEST002",
                               "property_respondents": []})
        with patch('backend.automated_filing._read_text',
                   return_value='继续查封示例乙公司名下财产。继续查封示例丙公司名下财产。'):
            result = self.run_writer()
        self.assertEqual(result['phase'], 'complete')
        self.assertIn(clue.name, result['message'])
        self.assertNotIn('zxxses', self.detail)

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
        ])
        self.assertFalse(any("/pz/" in path or path.endswith("/layy/listMz") for _, path in self.calls))

    def test_resumed_draft_saves_only_modified_execution_target_and_party(self):
        result = self.run_writer()
        applicant = self.detail["dsrs"][0]
        applicant["sjhm"] = "13000000000"
        self.facts["request"] = "更新后的示例请求"
        self.facts["applicants"][0]["address"] = "更新后的示例地址"
        self.calls.clear()
        self.uploads.clear()
        self.run_writer(result)
        self.assertEqual(self.detail["zxyjs"][0]["zxqq"], "更新后的示例请求")
        self.assertEqual(applicant["dwzsd"], "更新后的示例地址")
        self.assertEqual(applicant["sjhm"], "13000000000")
        self.assertEqual(self.uploads, [])
        self.assertEqual([(method, path) for method, path in self.calls if method != "GET"], [
            ("PATCH", "/yzw-zxfw-lafw/api/v3/zxyj"), ("PATCH", "/yzw-zxfw-lafw/api/v3/layy/dsr"),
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

    def test_reviewed_hk_representative_and_citizen_id_reach_official_draft(self):
        self.facts['applicants'][0]['legal_representative'] = {
            'name': '示例负责人', 'document_type': '港澳居民来往内地通行证', 'document_number': 'H00000000'}
        self.facts['respondents'][0] = {'name': '示例个人', 'identity_type': 'natural_person',
                                        'document_type': '公民身份号码', 'document_number': '990000199001010050',
                                        'gender': '男', 'address': '示例地址', 'nationality': '中国'}
        self.run_writer()
        self.assertEqual(self.detail['dsrs'][0]['fddbrzjlx'], '1501_000015-4')
        self.assertEqual(self.detail['dsrs'][1]['zjlx'], '1501_000015-1')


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
            self.profile = {**payload, 'bh': 'profile-1', 'wjmc': '收款账户确认书.pdf',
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

    async def generate(self):
        await _write_execution_payment_account(self.facts, self.state, self.api, self.read, self.mark)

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
        self.facts['payment_account'].update(confirmed=True, contact_phone='')
        self.facts['_execution_company_phone_preset'] = '13800000000'
        await self.generate()
        self.assertIn('收款联系方式', self.state['payment_account']['warning'])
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

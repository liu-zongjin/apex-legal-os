import unittest
from backend.preservation_renewals import _check_group_deadline, _clean_spaced_chinese, _verified_groups, RenewalInputError

class PreservationRenewalGroupingTests(unittest.TestCase):
    def test_unequal_or_missing_deadline_is_not_assumed(self):
        _check_group_deadline('冻结期限至2026年12月21日', '2026-12-21')
        with self.assertRaisesRegex(RenewalInputError, '截止日期不一致'):
            _check_group_deadline('冻结期限至2027年1月21日', '2026-12-21')
        with self.assertRaisesRegex(RenewalInputError, '无法从各案材料确认'):
            _check_group_deadline('冻结银行账户', '2026-12-21')
    def test_ocr_spacing_keeps_account_digits(self):
        self.assertEqual(_clean_spaced_chinese('冻 结 化 州 市 账户 4400 1234 的存款'),
                         '冻结化州市账户 4400 1234 的存款')

    def test_group_evidence_cannot_bridge_two_judicial_files(self):
        snapshot = {'parties': [{'party_group': 'client', 'name': '甲公司'}]}
        first = '甲公司 （2025）粤0111财保1号'
        second = '冻结账户金额100元'
        joined = first + '\n【司法送达文书 2】\n' + second
        groups = [{'applicant': '甲公司', 'case_numbers': ['（2025）粤0111财保1号'],
                   'asset': second, 'evidence': joined}]
        with self.assertRaisesRegex(RenewalInputError, '同一份材料'):
            _verified_groups({'groups': groups}, snapshot, '【司法送达文书 1】\n' + joined)

    def test_separate_groups_require_shared_original_evidence(self):
        snapshot = {'parties': [{'party_group':'client','name':'甲公司'}, {'party_group':'client','name':'乙公司'}]}
        first = '甲公司 （2025）粤0111财保1号 冻结账户金额100元'
        second = '乙公司 （2025）粤0111财保2号 冻结账户金额200元'
        notice = first + '\n' + second
        groups = [{'applicant':'甲公司', 'case_numbers':['（2025）粤0111财保1号'], 'asset':'冻结账户金额100元','evidence':first},
                  {'applicant':'乙公司', 'case_numbers':['（2025）粤0111财保2号'], 'asset':'冻结账户金额200元','evidence':second}]
        self.assertEqual(len(_verified_groups({'groups':groups}, snapshot, notice)),2)
        groups[1]['asset'] = '冻结账户金额100元'
        with self.assertRaises(RenewalInputError):
            _verified_groups({'groups':groups}, snapshot, notice)

if __name__ == '__main__':
    unittest.main()

class RenewalBatchIntegrationTests(unittest.TestCase):
    def test_two_cases_produce_two_separate_documents_and_regenerate(self):
        import asyncio
        import json
        from docx import Document
        from tests.test_preservation_renewals import PreservationRenewalTests
        fixture = PreservationRenewalTests('test_exact_threshold_concurrent_scans_and_local_open')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        first = '示例公司 （2025）粤0111财保1号 冻结账户金额100元，期限至2027年1月17日'
        second = '测试公司 （2025）粤0111财保2号 冻结账户金额200元，期限至2027年1月17日'
        notice = fixture.root / 'notice.txt'
        notice.write_text(first + '\n' + second, encoding='utf-8')
        with fixture.db() as conn:
            conn.execute("UPDATE case_manager_parties SET party_group='client',role='申请人' WHERE name='测试公司'")
        item = fixture.add(renewal_materials={'preservation_notice':str(notice)})
        groups = [
            {'applicant':'示例公司', 'case_numbers':['（2025）粤0111财保1号'], 'asset':'冻结账户金额100元','evidence':first},
            {'applicant':'测试公司', 'case_numbers':['（2025）粤0111财保2号'], 'asset':'冻结账户金额200元','evidence':second},
        ]
        async def model(name,messages,**kwargs):
            if 'groups' in messages[0]['content']:
                data={'groups':groups}
            else:
                brief=json.loads(messages[1]['content'])
                data={'facts':[brief['续封申请人']+'申请财产保全。']}
            return {'choices':[{'message':{'content':json.dumps(data)}}]},name
        fixture.worker.call_ai=model
        import os
        from unittest.mock import patch
        real_link = os.link
        published = []
        def interrupt_once(source, target):
            published.append(target)
            if len(published) == 2:
                raise OSError('simulated interruption')
            real_link(source, target)
        with patch('backend.preservation_renewals.os.link', side_effect=interrupt_once):
            asyncio.run(fixture.worker.scan())
        self.assertEqual(fixture.worker.status(item)['renewal_status'], 'failed')
        async def resume():
            await fixture.worker.request_manual(item)
            await asyncio.gather(*fixture.worker.manual_tasks)
        asyncio.run(resume())
        files = fixture.worker.status(item)['renewal_files']
        self.assertEqual(len(files), 2)
        texts = ['\n'.join(p.text for p in Document(fixture.folder / f).paragraphs) for f in files]
        self.assertIn('100元',texts[0]); self.assertNotIn('200元',texts[0])
        self.assertIn('200元',texts[1]); self.assertNotIn('100元',texts[1])
        self.assertIn('示例公司',texts[0]); self.assertNotIn('测试公司',texts[0])
        async def again():
            await fixture.worker.request_manual(item,regenerate=True)
            await asyncio.gather(*fixture.worker.manual_tasks)
        asyncio.run(again())
        replacement = fixture.worker.status(item)['renewal_files']
        self.assertEqual(len(replacement), 2)
        self.assertFalse(set(files) & set(replacement))
        self.assertTrue(all((fixture.folder/f).exists() for f in files+replacement))

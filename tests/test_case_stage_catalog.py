"""Case stage entry uses a shared fixed catalog and preserves custom stages."""
from pathlib import Path
import tempfile
import unittest

from backend.case_stages import normalize_stage, stage_catalog, stage_options
from tests.case_manager_fixture import case_manager_client


class CaseStageCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.client, self.get_db = case_manager_client(Path(temporary.name) / 'stages.db')
        self.addCleanup(self.client.close)

    def test_fixed_catalog_covers_distinct_procedures_and_is_not_removable(self):
        required = {'一审','二审','再审审查','再审','申请执行','执行','执行异议','执行复议',
                    '执行异议之诉','申请检察监督','抗诉','仲裁','仲裁司法审查',
                    '申请确认仲裁协议效力','申请确认仲裁协议无效'}
        self.assertTrue(required <= set(stage_options()))
        self.assertEqual(len(stage_options()), len(set(stage_options())))
        self.assertEqual(normalize_stage('一审起诉（含说明）'), '一审')
        self.assertEqual(normalize_stage('一审起诉（民事起诉状（含说明））'), '一审')
        self.assertEqual(normalize_stage('未知程序（说明）'), '')
        self.assertTrue(stage_catalog()['sources'])
        with self.get_db() as db:
            db.execute("INSERT INTO case_manager_managed_options VALUES ('current_stage','一审',1,'','')")
            db.commit()
        self.assertIn('一审', self.client.get('/api/case-manager/case-stages').json()['items'])
        self.assertEqual(self.client.request('DELETE','/api/case-manager/managed-options/current_stage',json={'value':'一审'}).status_code,400)
        self.assertEqual(self.client.put('/api/case-manager/managed-options/current_stage',json={'old_value':'一审','new_value':'别名'}).status_code,400)

    def test_offline_options_match_live_pickers_after_custom_stage_rename(self):
        api = '/api/case-manager'
        case = self.client.post(f'{api}/cases', json={
            'title': '匿名案件', 'current_stage': '自定义阶段', 'case_type': '示例案由',
            'case_numbers': [{'number_type': '示例程序', 'case_no': '匿名1号', 'court': '示例法院'}],
            'parties': [{'party_group': 'client', 'name': '匿名委托人', 'role': '示例身份'}],
        })
        self.assertEqual(case.status_code, 200, case.text)
        renamed = self.client.put(f'{api}/managed-options/current_stage', json={
            'old_value': '自定义阶段', 'new_value': '重命名阶段',
        })
        self.assertEqual(renamed.json()['updated'], 1)
        options = self.client.get(f'{api}/offline-snapshot').json()['options']
        self.assertIn('重命名阶段', options['case_stages'])
        self.assertNotIn('自定义阶段', options['case_stages'])
        self.assertIn('示例法院', options['courts'])
        for key in ('case_types', 'case_stages', 'party_roles', 'case_number_types', 'preservation_types', 'courts'):
            path = 'court-options' if key == 'courts' else key.replace('_', '-')
            live = self.client.get(f'{api}/{path}', params={'limit': 500 if key == 'courts' else 300})
            self.assertEqual(options[key], live.json()['items'], key)

    def test_custom_stage_survives_case_save_and_blank_does_not_inherit_a_historical_number(self):
        path = '/api/case-manager/cases'
        custom = self.client.post(path, json={'title':'匿名案例一','current_stage':'自定义特殊阶段','stage_selection_explicit':True})
        self.assertEqual(custom.status_code,200,custom.text)
        self.assertEqual(custom.json()['current_stage'],'自定义特殊阶段')
        self.assertIn('自定义特殊阶段', self.client.get('/api/case-manager/case-stages').json()['items'])
        blank = self.client.post(path, json={'title':'匿名案例二','current_stage':'','stage_selection_explicit':True,
                                             'case_numbers':[{'number_type':'执行异议'}]})
        self.assertEqual(blank.json()['current_stage'],'')
        legacy = self.client.post(path, json={'title':'匿名案例三','case_numbers':[{'number_type':'执行异议'}]})
        self.assertEqual(legacy.json()['current_stage'],'执行异议')


if __name__ == '__main__':
    unittest.main()

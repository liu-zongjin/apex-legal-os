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

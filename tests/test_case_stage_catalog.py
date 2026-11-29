"""Case stage entry uses a shared fixed catalog and preserves custom stages."""
import ast
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import tempfile
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend import case_manager
from backend.case_stages import normalize_stage, stage_catalog, stage_options


class CaseStageCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'stages.db'
        with sqlite3.connect(self.path) as db:
            db.executescript('''
                CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY, title TEXT, current_stage TEXT DEFAULT '', updated_at TEXT DEFAULT '');
                CREATE TABLE case_manager_managed_options(option_kind TEXT, option_value TEXT, is_hidden INTEGER,
                    created_at TEXT, updated_at TEXT, PRIMARY KEY(option_kind, option_value));
            ''')

        @contextmanager
        def get_db():
            db = sqlite3.connect(self.path)
            db.row_factory = sqlite3.Row
            try:
                yield db
            finally:
                db.close()
        self.get_db = get_db
        app = FastAPI()
        tree = ast.parse(Path(case_manager.__file__).read_text())
        register = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'register_case_manager_routes')
        names = {'hidden_managed_options', 'set_managed_option_hidden', 'activate_case_managed_options',
                 'get_case_stages', 'managed_option_rows', 'rename_managed_option', 'delete_managed_option', 'create_case'}
        functions = [node for node in register.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names]
        def ensure_case(db, title, _case_type, _court_contact, _party_contact, _memo, current_stage=''):
            cursor = db.execute('INSERT INTO case_manager_cases(title,current_stage) VALUES (?,?)', (title,current_stage))
            return cursor.lastrowid
        def get_case_detail(case_id):
            with get_db() as db:
                return dict(db.execute('SELECT * FROM case_manager_cases WHERE id=?', (case_id,)).fetchone())
        scope = {**vars(case_manager), 'app':app, 'get_db':get_db,
                 'norm':lambda value: str(value or '').strip(), 'option_matches':lambda query, value: query in value,
                 'now_iso':lambda:'2026-11-29', 'to_iso':lambda value: str(value or ''), 'MANAGED_OPTION_LABELS':{'current_stage':'当前阶段'},
                 'db_get_case':lambda *_:None, 'case_audit_state':lambda *_:{}, 'ensure_case':ensure_case,
                 'upsert_case_no':lambda *args:None, 'upsert_party':lambda *args:None,
                 'add_audit_log':lambda *args:None, 'CASE_AUDIT_LABELS':{},
                 'sync_first_judgment_appeals':lambda *args:None, 'get_case_detail':get_case_detail}
        future = ast.parse('from __future__ import annotations').body
        exec(compile(ast.Module(body=future + functions, type_ignores=[]), '<case-stage-routes>', 'exec'), scope)
        self.client = TestClient(app)

    def tearDown(self):
        self.temp.cleanup()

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

import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.ask_presets import register_ask_presets


class AskPresetsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        path = str(Path(self.temp.name) / 'test.sqlite')
        def db():
            c=sqlite3.connect(path); c.row_factory=sqlite3.Row; return c
        conn=db(); conn.execute('CREATE TABLE app_preferences (preference_key TEXT PRIMARY KEY, value_json TEXT, updated_at TEXT)'); conn.commit(); conn.close()
        app=FastAPI(); register_ask_presets(app,db,{'deepseek-flash','fixture-model','qianwen:qwen3.7-plus','scnet:Qwen3-235B-A22B'})
        self.client=TestClient(app)
        self.payload={'name':'案例研究','source_mode':'mcp:aluris,national_law','model':'deepseek-flash','skill_id':'personal---test','reasoning_effort':'max','case_source':'both'}
    def tearDown(self): self.temp.cleanup()
    def test_round_trip_persist_distinct_options_and_delete(self):
        created=self.client.post('/api/ai-ask/presets',json=self.payload)
        self.assertEqual(created.status_code,200)
        first=created.json()['preset']; self.assertEqual({k:first[k] for k in self.payload},self.payload)
        empty={**self.payload,'name':'不使用 Skill','skill_id':'','reasoning_effort':'fast','case_source':'mcp','source_mode':'local_only'}
        self.assertEqual(self.client.post('/api/ai-ask/presets',json=empty).status_code,200)
        self.assertEqual(len(self.client.get('/api/ai-ask/presets').json()['presets']),2)
        self.assertEqual(self.client.post('/api/ai-ask/presets',json=self.payload).status_code,409)
        self.assertEqual(self.client.delete('/api/ai-ask/presets/'+first['id']).status_code,200)
        self.assertEqual(self.client.get('/api/ai-ask/presets').json()['presets'][0]['skill_id'],'')
    def test_source_combinations_round_trip_without_document_scope(self):
        payload = {**self.payload, 'source_mode': 'public_web_cases',
                   'sources': ['web', 'knowledge', 'fada', 'publicweb', 'web'],
                   'case_mcp_sources': ['yuandian_case']}
        response = self.client.post('/api/ai-ask/presets', json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        item = self.client.get('/api/ai-ask/presets').json()['presets'][0]
        self.assertEqual(item['sources'], ['knowledge', 'fada', 'publicweb', 'web'])
        self.assertEqual(item['case_mcp_sources'], ['yuandian_case'])

    def test_source_combinations_reject_scope_or_conflicting_modes(self):
        for options in [
            {'sources': ['knowledge']},
            {'source_mode': 'local_only', 'sources': ['publicweb']},
            {'source_mode': 'local_only', 'sources': ['files']},
            {'source_mode': 'local_only', 'sources': ['knowledge'], 'case_mcp_sources': ['qq_mail']},
            {'source_mode': 'local_only', 'case_mcp_sources': ['aluris']},
        ]:
            with self.subTest(options=options):
                response = self.client.post('/api/ai-ask/presets', json={**self.payload, **options})
                self.assertEqual(response.status_code, 400, response.text)

    def test_model_specific_efforts_and_unset_mode(self):
        for i, (model, effort, status) in enumerate([
            ('qianwen:qwen3.7-plus', 'max', 200), ('qianwen:qwen3.7-plus', '', 200),
            ('scnet:Qwen3-235B-A22B', 'high', 200), ('scnet:Qwen3-235B-A22B', 'max', 400),
            ('fixture-model', 'high', 400),
        ]):
            response = self.client.post('/api/ai-ask/presets', json={
                **self.payload, 'name':str(i), 'model':model, 'reasoning_effort':effort})
            self.assertEqual(response.status_code, status, response.text)
            if status == 200:
                self.assertEqual(response.json()['preset']['reasoning_effort'], effort)

    def test_invalid_options_cannot_be_saved(self):
        for key,value in [('name',''),('model','missing'),('model',[]),('source_mode','mcp:a;bad'),('reasoning_effort','wrong'),('case_source','unknown')]:
            with self.subTest(key=key,value=value): self.assertEqual(self.client.post('/api/ai-ask/presets',json={**self.payload,key:value}).status_code,400)
        self.assertEqual(self.client.get('/api/ai-ask/presets').json()['presets'],[])

"""Isolated anonymous fixtures; never import the live application's database."""
import asyncio
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import fitz
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from docx import Document

from backend.case_automation import bind_case_folder, ensure_case_automation_schema, save_case_folder_names
from backend.case_workflows import register_case_workflow_routes, validate_classification, claims_from_draft


def pdf(path, pages=1, rotation=0):
    with fitz.open() as doc:
        for i in range(pages):
            page = doc.new_page()
            page.insert_text((60,80), f'Anonymous evidence page {i+1}')
            if rotation:
                page.set_rotation(rotation)
        doc.save(path)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='stella-workflow-tests-')
        self.folder = Path(self.temp.name)
        self.root = (self.folder / 'case').resolve()
        self.root.mkdir()
        db = self.folder / 'test.db'
        conn = sqlite3.connect(db)
        conn.execute('CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT,case_type TEXT,source_status TEXT)')
        conn.executemany('INSERT INTO case_manager_cases VALUES(?,?,?,?)', [(1,'匿名案件','民事','active'),(2,'另案','民事','active')])
        conn.commit();conn.close()
        @contextmanager
        def get_db():
            conn = sqlite3.connect(db);conn.row_factory=sqlite3.Row
            try:yield conn
            finally:conn.close()
        ensure_case_automation_schema(get_db)
        for case_id in (1, 2):
            bind_case_folder(get_db, case_id, str(self.root), self.root, self.root.stat())
        def parse(path, consent):
            return {'content':path.read_text()}
        async def ai(model, messages):
            data=json.loads(messages[-1]['content'])
            if 'claims' not in data and 'document_items' not in data:
                return json.dumps({'events':[{'source_id':source['id'],'date_text':'','actors':'','description':'材料记载事件','topic':'事项','quote':source['text'].strip()[:800]} for source in data['sources']]}), '', 'fixture-model'
            if 'document_items' in data:
                source=data['sources'][0]
                return json.dumps({'title':'匿名证据','summary':'材料摘要','purpose':'证明合同事实','quotes':[{'source_id':source['id'],'quote':source['text'].strip()}]}), '', 'fixture-model'
            results=[]
            for claim in data['claims']:
                quote=data['sources'][0]['text'].strip()
                results.append({'id':claim['id'],'status':'supported','reason':'匿名测试结果','evidence':[{'source_id':data['sources'][0]['id'],'quote':quote}]})
            return json.dumps({'results':results}), '', 'fixture-model'
        self.app=FastAPI()
        self.service=register_case_workflow_routes(self.app,get_db,Path(__file__).resolve().parents[1]/'frontend',parse_file=parse,call_ai=ai,require_action=lambda request:None)
        self.client=TestClient(self.app).__enter__()
        (self.root/'合同.txt').write_text('合同约定价款10000元。付款日为2026年1月1日。')

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.temp.cleanup()

    def create(self,body):
        return self.client.post('/api/case-workflows/cases/1/tasks',json=body)

    def done(self,job):
        for _ in range(200):
            result=self.client.get(f'/api/case-workflows/cases/1/tasks/{job["id"]}').json()
            if result['status'] not in {'queued','running'}:return result
            time.sleep(.01)
        self.fail('task did not finish')

    def fact(self):
        response=self.create({'kind':'fact_check','paths':['合同.txt'],'draft':'价款10000元。付款日为2026年1月1日。'})
        self.assertEqual(response.status_code,200,response.text)
        return self.done(response.json())

    def test_delivered_records_use_native_review_and_save(self):
        from backend.task_case_output import checked_output, native_record
        from tests.test_task_case_output import examples
        for index, (kind, payload) in enumerate(examples().items()):
            task = dict(id='task-'+str(index), case=dict(case_id=1),state='done',created_at='2026-12-23T14:00:00',
                        workflow=kind,case_output=checked_output(kind,json.dumps(payload)))
            preview = native_record(task,'WorkBuddy',self.service)
            self.assertNotIn(preview['id'],self.service.task_records(self.root))
            job = native_record(task,'WorkBuddy',self.service,True)
            self.assertEqual(job['id'],preview['id'])
            self.assertTrue(job['artifacts'])
            if kind!='evidence_book':
                self.assertEqual([a['name'] for a in preview['artifacts']], [a['name'] for a in job['artifacts']])
            self.assertNotIn('delivery',job)
            self.assertEqual(job['generated_by'],'WorkBuddy')
            endpoint = '/api/case-workflows/cases/1/tasks/'+job['id']
            if kind=='timeline':
                result=self.client.put(endpoint+'/timeline',json=dict(revision=1,events=[
                    dict(id=r['id'],status='confirmed',note='已人工核对') for r in job['timeline_events']]))
                self.assertTrue(self.client.post(endpoint+'/timeline-export-files',json=dict(
                    revision=2,formats=['docx','xlsx','pdf'],style='axis')).is_success)
            elif kind=='fact_check':
                result=self.client.put(endpoint+'/review',json=dict(revision=1,reviews=[
                    dict(id=r['id'],status='amended',note='核对意见') for r in job['results']]))
            elif kind=='evidence_book':
                result=self.client.put(endpoint+'/plan',json=dict(revision=1,entries=job['plan_entries']))
            else:
                continue
            self.assertEqual(result.status_code,200,result.text[:120])
            self.assertEqual(native_record(task,'WorkBuddy',self.service,True)['revision'],2)

    def test_delivery_binds_only_selected_unchanged_sources(self):
        from types import SimpleNamespace
        from backend.task_case_output import checked_output, native_record, source_bindings, material_preview
        from backend.case_visualization import _stat_version, CaseVisualizationService
        from backend.task_visualization import checked_result
        from tests.test_task_case_output import examples
        path=self.root/'授权'/'合同.pdf'
        path.parent.mkdir()
        pdf(path)
        entry=SimpleNamespace(relative='授权/合同.pdf',version=_stat_version(path.stat()))
        task=dict(id='source-test',case=dict(case_id=1),state='done',created_at='2026-12-23T14:00:00',
                  workflow='timeline',case_output=checked_output('timeline',json.dumps(examples()['timeline'])),
                  materials=SimpleNamespace(entries={1:entry,2:entry}))
        source_bindings(task)
        self.assertFalse(native_record(task,'WorkBuddy',self.service)['sources'])
        del task['materials'].entries[2]
        source_bindings(task)
        ready=native_record(task,'WorkBuddy',self.service)
        self.assertEqual(ready['sources'][0]['path'],'授权/合同.pdf')
        self.assertFalse(ready['timeline_events'][0]['evidence'][0]['verified'])
        request=dict(material='授权/合同.pdf')
        self.assertEqual(material_preview(self.service,ready,request)['pages'],1)
        image=material_preview(self.service,ready,dict(request,page=1))
        self.assertTrue(image.body.startswith(b'\x89PNG'))
        self.assertFalse(self.service.directory(self.root,ready['id']).exists())
        saved=native_record(task,'WorkBuddy',self.service,True)
        ref=saved['timeline_events'][0]['evidence'][0]
        self.assertEqual(self.service.reference_source(self.root,ref),path)
        path.write_bytes(b'changed')
        self.assertFalse(native_record(task,'WorkBuddy',self.service)['sources'])
        with self.assertRaises(HTTPException):
            material_preview(self.service,ready,request)
        graph=dict(template_id='party-relationships',document=dict(title='租赁关系',layout='network',
            nodes=[dict(id='a',label='甲'),dict(id='b',label='乙')],
            edges=[dict(id='e',label='租赁',source_ids=['s'],**{'from':'a','to':'b'})],
            sources=[dict(id='s',path='合同.pdf',locator='第一页',quote='甲出租房屋给乙')]))
        task.update(id='chart-test',workflow='case_visualization',
                    result=checked_result(json.dumps(dict(diagrams=[graph])),['party-relationships']))
        doc=native_record(task,'Codex',self.service)['diagrams'][0]
        for _ in range(2):
            native_record(task,'Codex',self.service,True,doc['id'])
        diagrams=CaseVisualizationService(self.service).catalog(1)['diagrams']
        self.assertEqual([row['generated_by'] for row in diagrams],['Codex'])

    def test_delivery_article_requires_unique_title_and_exact_quote(self):
        from backend.task_case_output import checked_output, native_record
        from tests.test_task_case_output import examples
        payload=examples()['knowledge_match']
        task=dict(id='knowledge-test',case=dict(case_id=1),state='done',created_at='2026-12-23T14:00:00',
                  workflow='knowledge_match',case_output=checked_output('knowledge_match',json.dumps(payload)))
        def candidate():
            return native_record(task,'Codex',self.service)['knowledge_recommendations'][0]['article_id']
        with self.service.get_db() as conn:
            conn.execute('CREATE TABLE articles(id INTEGER PRIMARY KEY,title TEXT,content TEXT)')
            conn.execute("INSERT INTO articles VALUES(42,'交付争议','签收可作为交付凭证。')")
            conn.commit()
            self.assertLess(candidate(),0)
            task['can_match_articles']=True
            self.assertEqual(candidate(),42)
            conn.execute("INSERT INTO articles VALUES(43,'交付争议','另一份文章')")
            conn.commit()
            self.assertLess(candidate(),0)
            conn.execute('DELETE FROM articles WHERE id=42')
            conn.commit()
            self.assertLess(candidate(),0)

    def test_fact_candidates_share_agent_ranking_without_expanding_scope(self):
        claim = '甲方已支付货款100万元。'
        repeating = '原告主张' + claim * 5
        (self.root/'主张.txt').write_text('\n'.join(f'【第 {i} 页】\n{repeating}' for i in range(1, 9)))
        receipt = '银行流水载明甲方已向乙方支付货款100万元。'
        (self.root/'流水.txt').write_text(receipt)
        (self.root/'未选回单.txt').write_text(claim)
        (self.root/'其他.txt').write_text('收件地址变更记录。')
        observed = []

        async def model(model, messages):
            data = json.loads(messages[-1]['content'])
            observed.append(data['sources'])
            found = next((item for item in data['sources'] if item['text'] == receipt), None)
            refs = [{'source_id':found['id'], 'quote':receipt}] if found else []
            return json.dumps({'results':[{'id':'1','status':'supported','evidence':refs}]}), '', model

        with patch.object(self.service, 'call_ai', side_effect=model):
            job = self.done(self.create({'kind':'fact_check','paths':['主张.txt','流水.txt','其他.txt'],
                                         'draft':claim}).json())
        self.assertEqual(job['status'], 'completed', job.get('error'))
        self.assertEqual(len(observed), 1)
        self.assertEqual(len(observed[0]), 6)
        self.assertEqual({item['path'] for item in observed[0]}, {'主张.txt', '流水.txt'})
        self.assertEqual(job['results'][0]['status'], 'supported')
        self.assertEqual(job['results'][0]['evidence'][0]['quote'], receipt)
        self.assertEqual(job['results'][0]['evidence'][0]['path'], '流水.txt')

    def test_fact_check_reuses_verified_native_timeline_material_and_detects_changes(self):
        path = self.root / '匿名证据.pdf'
        pdf(path)
        with patch('backend.ai_capabilities.resolve_image_input', new_callable=AsyncMock, return_value=False):
            response = self.create({'kind': 'timeline', 'paths': [path.name]})
            self.assertEqual(response.status_code, 200, response.text)
            timeline = self.done(response.json())
            self.assertEqual(timeline['status'], 'completed', timeline)
            request = {'kind': 'fact_check', 'paths': [path.name], 'draft': 'Anonymous evidence page 1'}
            baseline = self.done(self.create(request).json())
            request['timeline_materials'] = {'id': timeline['id'], 'revision': timeline['revision'], 'paths': [path.name]}
            with patch.object(self.service, 'parse', wraps=self.service.parse) as parse:
                result = self.done(self.create(request).json())
                parse.assert_not_awaited()
            self.assertEqual(result['status'], 'completed', result)
            self.assertEqual(result['results'], baseline['results'])
            self.assertEqual(result['coverage']['reused_native_files'], 1)

            pdf(path, pages=2)
            changed = self.create(request)
            self.assertEqual(changed.status_code, 409, changed.text)

    def test_existing_workflow_artifacts_are_readable_after_output_folder_rename(self):
        job = self.fact()
        endpoint = f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        original = self.client.get(endpoint + '/artifacts/0')
        self.assertEqual(original.status_code, 200)

        save_case_folder_names(self.service.get_db, {'ai_answer': '匿名成果目录'})

        self.assertFalse((self.root / 'stella办案工作成果').exists())
        self.assertTrue((self.root / '匿名成果目录' / '过程文件' / job['id'] / 'task.json').is_file())
        response = self.client.get(endpoint + '/artifacts/0')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, original.content)

    def test_previous_default_migrates_task_and_explicit_export_keeps_its_original(self):
        from backend.download_center import DownloadStore

        job = self.fact()
        output = self.root / 'stella办案工作成果'
        legacy = self.root / '#Stella办案成果'
        (output / '过程文件' / job['id']).rename(output / job['id'])
        output.rename(legacy)
        (legacy / '保留成果.txt').write_text('匿名手工成果')
        with self.service.get_db() as connection:
            connection.execute("UPDATE case_manager_folder_bindings SET subdirs_json=?",
                               (json.dumps({'ai_answer': legacy.name}),))
            connection.commit()
        response = self.client.get('/api/case-workflows/cases/1/tasks')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(legacy.exists())
        self.assertTrue((output / '过程文件' / job['id'] / 'task.json').is_file())
        self.assertTrue((output / '保留成果.txt').is_file())
        index = next(index for index, row in enumerate(job['artifacts']) if row['name'].endswith('.docx'))
        endpoint = f"/api/case-workflows/cases/1/tasks/{job['id']}/artifacts/{index}"
        original = self.client.get(endpoint)
        store = DownloadStore(self.folder / 'exports')
        with patch('backend.download_center.get_store', return_value=store):
            first = self.client.post(endpoint + '/export', params={'revision': job['revision']})
            second = self.client.post(endpoint + '/export', params={'revision': job['revision']})
            with patch.object(store, 'create', side_effect=OSError('unavailable')):
                unregistered = self.client.post(endpoint + '/export', params={'revision': job['revision']})
        for result in (first, second):
            self.assertEqual(result.status_code, 200, result.text)
            artifact = self.root / result.json()['path']
            self.assertEqual(artifact.parent, output / '事实核对')
            self.assertEqual(artifact.read_bytes(), original.content)
            self.assertTrue(store.get(result.json()['id'])['case_saved'])
        self.assertNotEqual(first.json()['name'], second.json()['name'])
        self.assertEqual(unregistered.status_code, 200, unregistered.text)
        self.assertIsNone(unregistered.json()['id'])
        self.assertTrue(unregistered.json()['warning'])
        self.assertEqual((self.root / unregistered.json()['path']).read_bytes(), original.content)

    def test_running_workflow_finishes_before_its_output_folder_is_moved(self):
        started, resume = threading.Event(), threading.Event()
        call_ai = self.service.call_ai

        async def paused_ai(*args):
            started.set()
            while not resume.is_set():
                await asyncio.sleep(.01)
            return await call_ai(*args)

        self.service.call_ai = paused_ai
        try:
            created = self.create({'kind':'fact_check','paths':['合同.txt'],'draft':'价款10000元。'})
            self.assertEqual(created.status_code, 200, created.text)
            self.assertTrue(started.wait(5))
            save_case_folder_names(self.service.get_db, {'ai_answer': '匿名成果目录'})
            self.assertTrue((self.root / 'stella办案工作成果').is_dir())
        finally:
            resume.set()

        job = self.done(created.json())
        self.assertEqual(job['status'], 'completed', job)
        self.assertFalse((self.root / 'stella办案工作成果').exists())
        self.assertTrue((self.root / '匿名成果目录' / '过程文件' / job['id'] / 'task.json').is_file())

    def plan(self):
        pdf(self.root/'证据A.pdf',3)
        pdf(self.root/'证据B.pdf',2)
        response=self.create({'kind':'evidence_plan','paths':['证据A.pdf','证据B.pdf'],'draft':'合同约定价款。\n请求返还价款。'})
        self.assertEqual(response.status_code,200,response.text)
        job=self.done(response.json())
        self.assertEqual(job['status'],'completed',job)
        return job

    def test_document_plan_save_group_select_pages_compile_and_reference(self):
        job=self.plan()
        self.assertEqual(len(job['plan_entries']),2)
        self.assertTrue(job['plan_entries'][0]['summary_refs'])
        self.assertEqual(job['claims'][1]['document_locator'],'第2段 · 事项2')
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        self.assertEqual(self.client.get(prefix+'/material-info',params={'path':'证据A.pdf'}).json()['pages'],3)
        self.assertEqual(self.client.get(prefix+'/material-preview',params={'path':'证据A.pdf'}).status_code,200)
        pixels=self.client.get(prefix+'/material-page',params={'path':'证据A.pdf','page':3})
        self.assertEqual(pixels.status_code,200);self.assertTrue(pixels.content.startswith(b'\x89PNG'))
        self.assertEqual(self.client.get(prefix+'/material-page',params={'path':'证据A.pdf','page':4}).status_code,422)
        self.assertEqual(self.client.get(prefix+'/material-info',params={'path':'合同.txt'}).status_code,404)
        self.assertEqual(self.client.get(prefix.replace('/cases/1/','/cases/2/')+'/material-info',params={'path':'证据A.pdf'}).status_code,404)
        entry={'title':'合同及付款','purpose':'证明履行情况','summary':'各材料的客观摘要','origin':'当事人提供','group':'履行情况',
            'claim_ids':['1'], 'materials':[{'path':'证据A.pdf','pages':'1,3'},{'path':'证据B.pdf','pages':'2'}]}
        saved=self.client.put(prefix+'/plan',json={'revision':1,'entries':[entry]})
        self.assertEqual(saved.status_code,200,saved.text)
        self.assertEqual(saved.json()['revision'],2)
        self.assertEqual(self.client.put(prefix+'/plan',json={'revision':1,'entries':[entry]}).status_code,409)
        body={'kind':'evidence_book','plan_id':job['id'],'plan_revision':2,'paths':['证据A.pdf','证据B.pdf'],'entries':[entry],'confirmed':True}
        self.assertEqual(self.create(body).status_code,422)  # Unassociated matter must be acknowledged.
        body['gaps_acknowledged']=True
        response=self.create(body);self.assertEqual(response.status_code,200,response.text)
        book=self.done(response.json());self.assertEqual(book['status'],'completed',book)
        mapping=book['mapping'][0]
        self.assertEqual((mapping['start'],mapping['end']),(1,3))
        self.assertEqual(mapping['source_mappings'][0]['selected_pages'],[1,3])
        self.assertEqual(mapping['source_mappings'][1]['start'],3)
        directory=self.root/'stella办案工作成果'/'过程文件'/book['id']
        with fitz.open(directory/next(a['path'] for a in book['artifacts'] if a['name']=='证据册.pdf')) as compiled:
            self.assertIn('page 1',compiled[0].get_text());self.assertIn('page 3',compiled[1].get_text());self.assertIn('page 2',compiled[2].get_text())
        workbook=load_workbook(directory/next(a['path'] for a in book['artifacts'] if a['name']=='证据目录.xlsx'))
        self.assertEqual(workbook['证据目录'].cell(2,9).value,'各材料的客观摘要')
        self.assertEqual(workbook['证据目录'].cell(2,10).value,'当事人提供')
        self.assertEqual(workbook['文书对应（内部）'].cell(2,6).value,'1-3')
        workbook.close()
        self.assertEqual(book['plan_revision'],2)

    def test_evidence_book_uses_the_word_pages_reviewed_in_the_plan(self):
        original = self.root/'匿名原件.docx'
        Document().save(original)
        conversions = []

        def convert(path, folder):
            conversions.append(path)
            output = folder/'converted.pdf'
            # Simulate a pagination change after the first conversion.
            pdf(output, 3 if len(conversions) == 1 else 1)
            return output

        with patch('backend.case_workflows._convert_word', side_effect=convert):
            created = self.create({'kind':'evidence_plan','paths':[original.name],'draft':'合同事实。'})
            self.assertEqual(created.status_code,200,created.text)
            plan = self.done(created.json())
            self.assertEqual(plan['status'],'completed',plan)
            prefix = f'/api/case-workflows/cases/1/tasks/{plan["id"]}'
            self.assertEqual(self.client.get(prefix+'/material-info',params={'path':original.name}).json()['pages'],3)
            self.assertEqual(self.client.get(prefix+'/material-page',params={'path':original.name,'page':3}).status_code,200)
            entry = {**plan['plan_entries'][0], 'purpose':'证明原件内容','materials':[{'path':original.name,'pages':'3'}]}
            saved = self.client.put(prefix+'/plan',json={'revision':1,'entries':[entry]})
            self.assertEqual(saved.status_code,200,saved.text)
            created = self.create({'kind':'evidence_book','plan_id':plan['id'],'plan_revision':2,'paths':[original.name],
                'entries':[entry],'confirmed':True,'gaps_acknowledged':True})
            self.assertEqual(created.status_code,200,created.text)
            book = self.done(created.json())
            self.assertEqual(book['status'],'completed',book)
            artifact = next(row for row in book['artifacts'] if row['name']=='证据册.pdf')
            with fitz.open(self.service.directory(self.root,book['id'])/artifact['path']) as compiled:
                self.assertEqual(len(compiled),1)
                self.assertIn('Anonymous evidence page 3',compiled[0].get_text())
        self.assertEqual(len(conversions),1)

    def test_evidence_plan_rejects_a_stale_fact_review_revision(self):
        pdf(self.root/'合同凭证.pdf')
        paths, draft = ['合同凭证.pdf'], '合同事实。'
        created = self.create({'kind':'fact_check','paths':paths,'draft':draft})
        self.assertEqual(created.status_code,200,created.text)
        fact = self.done(created.json())
        self.assertEqual(fact['status'],'completed',fact)
        prefix = f'/api/case-workflows/cases/1/tasks/{fact["id"]}'
        review = self.client.put(prefix+'/review',json={'revision':fact['revision'],'reviews':[
            {'id':fact['results'][0]['id'],'status':'confirmed','note':'已核对匿名原文。'}]})
        self.assertEqual(review.status_code,200,review.text)
        details = {'kind':'evidence_plan','paths':paths,'draft':draft,'reference_task_id':fact['id']}
        stale = self.create({**details,'reference_revision':fact['revision']})
        self.assertEqual(stale.status_code,409,stale.text)
        current = self.create({**details,'reference_revision':review.json()['revision']})
        self.assertEqual(current.status_code,200,current.text)
        plan = self.done(current.json())
        self.assertEqual(plan['reference_revision'],review.json()['revision'])
        self.assertEqual(plan['results'][0]['review_status'],'confirmed')

    def test_invalid_page_ranges_can_be_saved_as_a_draft_but_cannot_compile(self):
        plan = self.plan()
        claim = plan['results'][0]
        original = claim['evidence'][0]['path']
        paths = [item['path'] for item in plan['sources']]
        entry = {'title':'匿名原件','purpose':'证明材料内容','claim_ids':[claim['id']],
            'materials':[{'path':original,'pages':'2,1'}]}
        endpoint = f'/api/case-workflows/cases/1/tasks/{plan["id"]}'
        saved = self.client.put(endpoint+'/plan',json={'revision':1,'entries':[entry]})
        self.assertEqual(saved.status_code,200,saved.text)
        self.assertEqual(saved.json()['plan_entries'][0]['materials'][0]['pages'],'2,1')
        created = self.create({'kind':'evidence_book','plan_id':plan['id'],'plan_revision':2,'paths':paths,
            'entries':[entry],'confirmed':True,'gaps_acknowledged':True})
        self.assertEqual(created.status_code,200,created.text)
        failed = self.done(created.json())
        self.assertEqual(failed['status'],'failed',failed)
        self.assertIn('选页',failed['message'])
        self.assertFalse(failed['artifacts'])

    def test_pages_invalid_fail_without_publishing_partial_book(self):
        from backend.evidence_planning import page_selection
        for value in ['0','3-1','1,1','2,1','4','1-2,2','abc']:
            with self.assertRaises(HTTPException):page_selection(value,3)
        job=self.plan()
        entry=job['plan_entries'][0]
        entry['materials'][0]['pages']='99'
        entry['purpose']='证明事实'
        response=self.create({'kind':'evidence_book','plan_id':job['id'],'plan_revision':1,'paths':['证据A.pdf','证据B.pdf'],
            'entries':[entry],'confirmed':True,'gaps_acknowledged':True})
        self.assertEqual(response.status_code,200,response.text)
        failed=self.done(response.json());self.assertEqual(failed['status'],'failed');self.assertFalse(failed['artifacts'])
        self.assertIn('选页',failed['error'])

    def test_legal_claim_cannot_be_certified_as_fact_and_omitted_page_is_gap(self):
        from backend.evidence_planning import gaps
        source={'id':'1','text':'合同约定价款10000元。','path':'a.pdf','sha256':'h','locator':'第 3 页','chunk_index':0}
        row=validate_classification({'id':'1','claim':'应返还价款。'},{'status':'supported','statement_type':'legal','evidence':[{'source_id':'1','quote':source['text']}]},[source])
        self.assertEqual(row['status'],'inference');self.assertEqual(gaps([row],[]),[])
        row['statement_type']='fact';row['status']='supported'
        entry={'claim_ids':['1'],'materials':[{'path':'a.pdf','pages':'1-2'}]}
        self.assertIn('选页',gaps([row],[entry])[0]['gap'])
        entry['materials'][0]['pages']='1,3';self.assertEqual(gaps([row],[entry]),[])

    def test_fact_review_carries_into_plan_without_another_classification(self):
        pdf(self.root/'证据A.pdf')
        fact=self.done(self.create({'kind':'fact_check','paths':['证据A.pdf'],'draft':'合同事实。'}).json())
        prefix=f'/api/case-workflows/cases/1/tasks/{fact["id"]}'
        self.client.put(prefix+'/review',json={'revision':1,'reviews':[{'id':'1','status':'rejected','note':'证明范围不足'}]})
        plan=self.done(self.create({'kind':'evidence_plan','paths':['证据A.pdf'],'draft':'合同事实。','reference_task_id':fact['id']}).json())
        self.assertEqual(plan['status'],'completed',plan)
        self.assertEqual(plan['results'][0]['review_status'],'rejected')
        self.assertEqual(plan['results'][0]['review_note'],'证明范围不足')
        self.assertEqual(plan['reference_revision'],2)
        response=self.create({'kind':'evidence_plan','paths':['证据A.pdf'],'draft':'新事实。','reference_task_id':fact['id']})
        self.assertEqual(response.status_code,409)

    def test_plan_summary_failure_resumes_without_reclassifying_or_duplicating_entries(self):
        pdf(self.root/'a.pdf');pdf(self.root/'b.pdf')
        original=self.service.call_ai
        calls={'summary':0,'classification':0}
        async def provider(model,messages):
            data=json.loads(messages[-1]['content'])
            if 'claims' not in data and 'document_items' not in data:
                return json.dumps({'events':[{'source_id':source['id'],'date_text':'','actors':'','description':'材料记载事件','topic':'事项','quote':source['text'].strip()[:800]} for source in data['sources']]}), '', 'fixture-model'
            if 'document_items' in data:
                calls['summary']+=1
                if calls['summary']==2:return 'invalid-json','','fixture'
            else:calls['classification']+=1
            return await original(model,messages)
        self.service.call_ai=provider
        job=self.done(self.create({'kind':'evidence_plan','paths':['a.pdf','b.pdf'],'draft':'合同事实。'}).json())
        self.assertEqual(job['status'],'failed');self.assertEqual(len(job['plan_entries']),1);self.assertFalse(job['artifacts'])
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        resumed=self.client.post(prefix+'/resume')
        self.assertEqual(resumed.status_code,200)
        finished=self.done(resumed.json());self.assertEqual(finished['status'],'completed',finished)
        self.assertEqual(len(finished['plan_entries']),2)
        self.assertEqual(calls,{'summary':3,'classification':1})

    def test_plan_rejects_forged_associations_and_changed_document(self):
        job=self.plan();prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        entries=job['plan_entries'];entries[0]['claim_ids']=['999']
        self.assertEqual(self.client.put(prefix+'/plan',json={'revision':1,'entries':entries}).status_code,422)
        entries[0]['claim_ids']=['1'];entries[0]['materials'][0]['path']='../outside.pdf'
        self.assertEqual(self.client.put(prefix+'/plan',json={'revision':1,'entries':entries}).status_code,422)
        # An actual document file remains a provenance input even after its text is parsed.
        (self.root/'定稿.txt').write_text('合同事实。')
        response=self.create({'kind':'evidence_plan','paths':['证据A.pdf'],'draft_path':'定稿.txt'})
        plan=self.done(response.json());self.assertEqual(plan['status'],'completed',plan)
        (self.root/'定稿.txt').write_text('改动后的定稿。')
        body={'kind':'evidence_book','plan_id':plan['id'],'plan_revision':1,'paths':['证据A.pdf'],
            'entries':[{'title':'证据','purpose':'证明合同事实','claim_ids':['1'],'materials':[{'path':'证据A.pdf','pages':''}]}],
            'confirmed':True,'gaps_acknowledged':True}
        self.assertEqual(self.create(body).status_code,409)

    def test_document_paragraph_numbers_do_not_shift_between_sentences(self):
        rows=claims_from_draft('第一句。第二句。\n\n第三句。')
        self.assertEqual([row['document_locator'] for row in rows],['第1段 · 事项1','第1段 · 事项2','第2段 · 事项3'])

    def test_legacy_stopped_book_resumes_after_document_plan_upgrade(self):
        pdf(self.root/'a.pdf')
        root,job=self.service.create(1,{'kind':'evidence_book','paths':['a.pdf'],'confirmed':True,
            'entries':[{'path':'a.pdf','title':'旧证据','purpose':'证明事实'}]})
        job['entries']=[{'path':'a.pdf','title':'旧证据','purpose':'证明事实'}]
        job['status']='cancelled'
        self.service.save(root,job)
        response=self.client.post(f'/api/case-workflows/cases/1/tasks/{job["id"]}/resume')
        self.assertEqual(response.status_code,200,response.text)
        finished=self.done(response.json())
        self.assertEqual(finished['status'],'completed',finished)
        self.assertEqual(finished['mapping'][0]['source_mappings'][0]['selected_pages'],[1])

    def test_converted_preview_tamper_is_rejected(self):
        from PIL import Image
        Image.new('RGB',(120,160),'white').save(self.root/'scan.png')
        root,job=self.service.create(1,{'kind':'evidence_book','paths':['scan.png'],'confirmed':True,
            'entries':[{'path':'scan.png','title':'图片','purpose':'证明事实'}]})
        job['status']='cancelled';self.service.save(root,job)
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        self.assertEqual(self.client.get(prefix+'/material-info',params={'path':'scan.png'}).status_code,200)
        preview=root/'stella办案工作成果'/'过程文件'/job['id']/('preview-'+job['sources'][0]['sha256'][:20])/'material.pdf'
        preview.write_bytes(b'not the original preview')
        self.assertEqual(self.client.get(prefix+'/material-info',params={'path':'scan.png'}).status_code,409)

    def test_new_task_is_not_marked_interrupted_before_launch(self):
        root,job=self.service.create(1,{'kind':'fact_check','paths':['合同.txt'],'draft':'合同事实。'})
        self.assertEqual(self.service.load(1,job['id'])[1]['status'],'queued')
        self.service.pending[job['id']]=0  # An abandoned creation can still recover.
        self.assertEqual(self.service.load(1,job['id'])[1]['status'],'interrupted')

    def test_partial_reference_coverage_requires_review(self):
        from backend.evidence_planning import gaps
        row={'id':'1','claim':'合同与履行事实','statement_type':'fact','status':'supported','review_status':'pending',
            'evidence':[{'path':'a.pdf','locator':'第1页'},{'path':'b.pdf','locator':'第2页'}]}
        entry={'claim_ids':['1'],'materials':[{'path':'a.pdf','pages':'1'}]}
        self.assertTrue(gaps([row],[entry]))
        entry['materials'].append({'path':'b.pdf','pages':'2'})
        self.assertEqual(gaps([row],[entry]),[])

    def test_timeline_native_endnotes_styles_and_hidden_evidence(self):
        import zipfile
        from lxml import etree
        from backend.case_timeline import grounded_event,artifacts
        from docx import Document
        source={'id':'1','path':'匿名材料.docx','sha256':'h','locator':'第 1 段','chunk_index':0,'text':'甲于2026年1月1日签约，同日付款。'}
        proposal={'source_id':'1','quote':source['text'],'date_text':'2026年1月1日','actors':'甲','description':'签约','topic':'合同'}
        first=grounded_event(proposal,[source]);second=grounded_event({**proposal,'description':'付款'},[source])
        excluded={**first,'id':'excluded','description':'不应交付的事件','review_status':'excluded'}
        namespace={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        for style in ['axis','table','cards']:
            for include in [True,False]:
                with self.subTest(style=style,include=include):
                    folder=self.folder/(style+str(include));folder.mkdir()
                    job={'timeline_events':[first,second,excluded],'export_options':{'style':style,'include_evidence':include}}
                    artifacts(job,folder)
                    with zipfile.ZipFile(folder/'事实经过表.docx') as package:
                        main=package.read('word/document.xml').decode()
                        self.assertNotIn('复核状态',main);self.assertNotIn('不应交付的事件',main)
                        self.assertIn('签约',main);self.assertIn('付款',main)
                        if include:
                            self.assertIn('endnotes.xml',str(package.namelist()))
                            notes=etree.fromstring(package.read('word/endnotes.xml'))
                            actual=notes.xpath('./w:endnote[not(@w:type)]',namespaces=namespace)
                            self.assertEqual(len(actual),1)
                            text=''.join(notes.itertext());self.assertIn(source['text'],text)
                            self.assertNotIn('未取得',text);self.assertNotIn('第 1 段',text)
                            self.assertIn('endnoteReference',main);self.assertIn('NOTEREF',main)
                        else:
                            self.assertNotIn('word/endnotes.xml',package.namelist());self.assertNotIn('endnoteReference',main)
                    doc=Document(folder/'事实经过表.docx')
                    if style=='table':self.assertEqual(len(doc.tables[0].columns),3)
                    if style=='cards':self.assertEqual(len(doc.tables),2)
                    svg=(folder/'事实时间轴.svg').read_text()
                    self.assertEqual(source['text'] in svg,include)
                    with fitz.open(folder/'事实时间轴.pdf') as output:
                        text=''.join(page.get_text() for page in output).replace(' ','').replace('\n','')
                        self.assertIn('签约',text);self.assertIn('付款',text)
                        self.assertEqual('匿名材料.docx' in text,include)
                    audit=json.loads((folder/'时间轴核验底稿.json').read_text())
                    self.assertEqual(len(audit['timeline_events']),3)

    def test_timeline_styles_preserve_long_events_and_escape_preview_content(self):
        from backend.timeline_presentation import pdf,svg
        event={'description':'甲'*1190+'终点事项','date_text':'2026年1月1日','actors':'乙'*300,'review_status':'pending','evidence':[{'path':'匿名<script>.txt','locator':'第 1 段','quote':'甲于2026年1月1日签约。'}]}
        for style in ['axis','table','cards']:
            with self.subTest(style=style):
                target=self.folder/(style+'-long.pdf');pdf([event],{'style':style,'include_evidence':True},target)
                with fitz.open(target) as document:
                    text=''.join(page.get_text() for page in document).replace(' ','').replace('\n','')
                    self.assertIn('终点事项',text)
                    self.assertEqual(text.count('乙'),300)
                preview=svg([event],{'style':style,'include_evidence':True},preview=True)
                self.assertIn('&lt;script&gt;',preview);self.assertNotIn('<script>',preview)

    def test_timeline_export_options_preview_versions_and_boundaries(self):
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt']}).json())
        self.assertEqual(job['status'],'completed')
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        for style in ['axis','table','cards']:
            response=self.client.get(prefix+'/timeline-preview',params={'revision':1,'style':style,'include_evidence':False})
            self.assertEqual(response.status_code,200);self.assertIn('image/svg+xml',response.headers['content-type'])
            self.assertNotIn('合同.txt',response.text)
        self.assertEqual(self.client.get(prefix+'/timeline-preview?revision=0').status_code,409)
        self.assertEqual(self.client.get(prefix+'/timeline-preview?revision=1&style=bad').status_code,422)
        self.assertEqual(self.client.get(prefix.replace('/cases/1/','/cases/2/')+'/timeline-preview?revision=1').status_code,404)
        updates=[{'id':row['id'],'status':'confirmed','note':''} for row in job['timeline_events']]
        self.assertEqual(self.client.put(prefix+'/timeline',json={'revision':1,'events':updates,'export_options':{'style':'bad'}}).status_code,422)
        result=self.client.put(prefix+'/timeline',json={'revision':1,'events':updates,'export_options':{'style':'cards','include_evidence':False}})
        self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()['export_options'],{'style':'cards','include_evidence':False})
        self.assertEqual(result.json()['revision'],2)
        self.assertEqual(self.client.get(prefix+'/artifacts/0?revision=1').status_code,200)
        self.assertEqual(self.client.get(prefix+'/timeline-preview?revision=1').status_code,409)
        (self.root/'合同.txt').write_text('已改变')
        self.assertEqual(self.client.get(prefix+'/timeline-preview?revision=2').status_code,409)

    def test_word_material_positions_use_converted_pdf_or_explicit_unknown(self):
        from unittest.mock import patch
        source=self.root/'legacy.doc';source.write_text('匿名旧版文书')
        def converted(source,destination):
            target=destination/'pages.pdf';pdf(target,pages=2);return target
        with patch('backend.case_workflows._convert_word',side_effect=converted):
            job=self.done(self.create({'kind':'timeline','paths':['legacy.doc']}).json())
        self.assertEqual(job['status'],'completed')
        locators={ref['locator'] for event in job['timeline_events'] for ref in event['evidence']}
        self.assertEqual(locators,{'转换后PDF 第 1 页','转换后PDF 第 2 页'})
        for error in (RuntimeError('unavailable'), HTTPException(503, '未找到 LibreOffice')):
            with patch('backend.case_workflows._convert_word',side_effect=error):
                fallback=self.done(self.create({'kind':'timeline','paths':['legacy.doc']}).json())
            self.assertEqual(fallback['status'],'completed')
            self.assertIn('未取得原件页码',fallback['timeline_events'][0]['evidence'][0]['locator'])
        from backend.case_timeline_document import display_locator
        self.assertIn('未取得原件页码',display_locator('legacy.doc','第 1 段'))

    def test_missing_converter_resume_real_word_and_preserve_preview_conflicts(self):
        source = self.root / '起诉状.docx'
        document = Document()
        document.add_paragraph('2026年1月1日甲公司付款。')
        document.save(source)
        self.service.parse_file = lambda path, consent: {'content': '\n'.join(p.text for p in Document(path).paragraphs)}
        with patch('backend.case_workflows._convert_word', side_effect=HTTPException(409, '材料已变化')):
            failed = self.done(self.create({'kind': 'timeline', 'paths': [source.name]}).json())
        self.assertEqual(failed['status'], 'failed')
        self.assertIn('材料已变化', failed['error'])

        mac_converter = Path('/Applications/LibreOffice.app/Contents/MacOS/soffice')
        is_file = Path.is_file
        with patch.dict('os.environ', {'LEGAL_KB_SOFFICE': ''}), \
             patch('backend.case_archive.shutil.which', return_value=None), \
             patch.object(Path, 'is_file', lambda path: path != mac_converter and is_file(path)):
            response = self.client.post(f'/api/case-workflows/cases/1/tasks/{failed["id"]}/resume')
            self.assertEqual(response.status_code, 200, response.text)
            resumed = self.done(response.json())
        self.assertEqual(resumed['status'], 'completed', resumed)
        self.assertIn('未取得原件页码', resumed['timeline_events'][0]['evidence'][0]['locator'])

    def test_fishbone_pdf_matches_sides_and_retains_long_source(self):
        from backend.timeline_presentation import fishbone_pdf
        common={'review_status':'pending','date_text':'2025年8月19日','date_precision':'day','actors':'甲','topic':'签约','sort_start':'2025-08-19','sort_end':'2025-08-19','requires_review':False}
        left={**common,'id':'a','party':'原告方','description':'LEFT-EVENT','evidence':[{'path':'原告.docx','locator':'Word 第3段','quote':'LEFT-SOURCE','party':'原告方','document_type':'起诉状'}]}
        right={**common,'id':'b','party':'被告方','description':'RIGHT-EVENT','evidence':[{'path':'被告.docx','locator':'Word 第8段','quote':'右方原文'*300+'END-SOURCE','party':'被告方','document_type':'答辩状'}]}
        target=self.folder/'双侧.pdf';fishbone_pdf([left,right],{'原告方':'client','被告方':'other'},target)
        with fitz.open(target) as document:
            a=document[0].search_for('LEFT-EVENT')[0];b=document[0].search_for('RIGHT-EVENT')[0]
            self.assertLess(a.x0,421);self.assertGreater(b.x0,421);self.assertAlmostEqual(a.y0,b.y0,delta=1)
            self.assertGreater(len(document),1)
            self.assertIn('END-SOURCE',''.join(page.get_text() for page in document))

    def test_timeline_explicit_sides_and_unassigned_pdf_position(self):
        from backend.case_workflows import timeline_selected_events
        from backend.timeline_presentation import fishbone_pdf
        rows = [{'id':name,'party':party,'description':name,'review_status':'pending','evidence':[],
                 'actors':'','date_text':'2026年1月1日','date_precision':'day','sort_start':'2026-01-01',
                 'sort_end':'2026-01-01','topic':'事项'}
                for party,name in [('我方','OWN'),('对方','OTHER'),('待确认','PENDING'),('原告方','ROLE')]]
        sides = {'原告方':'client'}
        selected = timeline_selected_events(rows,'all','我方','',sides)
        self.assertEqual({item['id'] for item in selected},{'OWN','ROLE'})
        target = self.folder/'双侧归属.pdf'
        fishbone_pdf(rows, sides, target, include_evidence=False)
        with fitz.open(target) as doc:
            page = doc[0]
            left, middle, right = [page.search_for(name)[0].x0 for name in ('OWN','PENDING','OTHER')]
            self.assertAlmostEqual(middle, (left + right)/2, delta=1)
            self.assertLess(left,right)
            self.assertIn('来源待确认',page.get_text())

    def test_timeline_pdf_export_registers_readable_case_output(self):
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt']}).json())
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        from backend import download_center as dc
        store=dc.DownloadStore(self.folder/'downloads')
        with patch.object(dc,'_store',store):
            dc.register_download_center_routes(self.app,self.service.get_db)
            response=self.client.post(prefix+'/timeline-export-pdf',json={'revision':job['revision']})
            self.assertEqual(response.status_code,200,response.text)
            identity=response.json()['id'];fields=store.get(identity)
            target=Path(fields['path']);self.assertEqual(target.parent.name,'时间轴成果')
            self.assertTrue(target.name.startswith('案件事实时间轴 '));self.assertEqual(fields['case_id'],1)
            self.assertTrue(fields['case_saved']);self.assertEqual(fields['status'],'completed')
            with fitz.open(target) as document:self.assertIn('案件事实时间轴',document[0].get_text())
            listing=self.client.get('/api/download-center/records').json()
            self.assertTrue(any(item['id']==identity and item['file_available'] for item in listing['items']))
            self.assertEqual(self.client.get('/api/download-center/records/'+identity+'/file').status_code,200)
            with patch.object(dc,'run_desktop') as opener:
                self.assertEqual(self.client.post('/api/download-center/records/'+identity+'/open').status_code,200)
                self.assertEqual(Path(opener.call_args.args[0][-1]),target.resolve())
            self.assertEqual(self.client.post(prefix+'/timeline-export-pdf',json={'revision':job['revision']+1}).status_code,409)
            self.assertEqual(self.client.post(prefix+'/timeline-export-pdf',json={'revision':job['revision'],'filter':'excluded'}).status_code,422)
            self.assertEqual(len(list(target.parent.iterdir())),1)
            original=target.read_bytes()
            second=self.client.post(prefix+'/timeline-export-pdf',json={'revision':job['revision']})
            self.assertEqual(second.status_code,200,second.text)
            self.assertNotEqual(second.json()['name'],target.name)
            self.assertEqual(target.read_bytes(),original)
            self.assertEqual(len(list(target.parent.iterdir())),2)

    def test_selected_timeline_files_and_actual_dual_preview(self):
        from backend import download_center as dc
        job = self.done(self.create({'kind':'timeline','paths':['合同.txt']}).json())
        prefix = f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        store = dc.DownloadStore(self.folder/'selected-downloads')
        with patch.object(dc, '_store', store):
            body = {'revision':job['revision'], 'style':'table', 'formats':['pdf','docx'], 'include_evidence':False}
            result = self.client.post(prefix+'/timeline-export-files', json=body)
            self.assertEqual(result.status_code, 200, result.text)
            records = result.json()['records']
            self.assertEqual({Path(item['name']).suffix for item in records}, {'.pdf','.docx'})
            files = [Path(store.get(item['id'])['path']) for item in records]
            self.assertTrue(all(file.is_file() and file.parent.name == '时间轴成果' for file in files))
            self.assertEqual({file.name for file in files}, {file.name for file in files[0].parent.iterdir()})
            all_formats = self.client.post(prefix+'/timeline-export-files', json={**body,'formats':['pdf','svg','docx','xlsx','md']})
            self.assertEqual(all_formats.status_code, 200, all_formats.text)
            self.assertEqual({Path(item['name']).suffix for item in all_formats.json()['records']}, {'.pdf','.svg','.docx','.xlsx','.md'})
            # An unselected renderer must not run or prevent the selected export.
            with patch('backend.timeline_presentation.pdf', side_effect=RuntimeError('unselected PDF')):
                only_markdown = self.client.post(prefix+'/timeline-export-files',json={**body,'formats':['md']})
            self.assertEqual(only_markdown.status_code,200,only_markdown.text)
            self.assertEqual([Path(item['name']).suffix for item in only_markdown.json()['records']], ['.md'])
            for orientation in ('landscape', 'portrait'):
                dual = {'revision':job['revision'],'style':'dual','formats':['pdf'],'include_evidence':True,'orientation':orientation}
                preview = self.client.get(prefix+'/timeline-preview', params={k:v for k,v in dual.items() if k != 'formats'})
                self.assertEqual(preview.status_code,200,preview.text)
                self.assertGreaterEqual(int(preview.headers['X-Timeline-Pages']), 1)
                self.assertEqual(self.client.get(prefix+'/timeline-preview', params={**{k:v for k,v in dual.items() if k != 'formats'}, 'page':999}).status_code,404)
                response = self.client.post(prefix+'/timeline-export-files',json=dual)
                self.assertEqual(response.status_code,200,response.text)
                path = Path(store.get(response.json()['records'][0]['id'])['path'])
                with fitz.open(path) as document:
                    page = document[0]
                    self.assertEqual(page.rect.width > page.rect.height, orientation == 'landscape')
                    self.assertEqual(preview.content, page.get_pixmap(matrix=fitz.Matrix(1.5,1.5),alpha=False).tobytes('png'))
            self.assertEqual(self.client.post(prefix+'/timeline-export-files',json={**body,'formats':[]}).status_code,422)
            self.assertEqual(self.client.post(prefix+'/timeline-export-files',json={**body,'style':'dual'}).status_code,422)
            self.assertEqual(self.client.post(prefix+'/timeline-export-files',json={**body,'revision':0}).status_code,409)
            self.assertEqual(self.client.post(prefix+'/timeline-export-files',json={'revision':job['revision'],'style':'dual','formats':['pdf'],'filter':'excluded'}).status_code,422)

    def test_timeline_pdf_export_rejects_symlink_output_directory(self):
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt']}).json())
        outside=self.folder/'outside';outside.mkdir()
        (self.root/'stella办案工作成果'/'时间轴成果').symlink_to(outside,target_is_directory=True)
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        with patch('backend.download_center.get_store') as store:
            response=self.client.post(prefix+'/timeline-export-pdf',json={'revision':job['revision']})
            self.assertEqual(response.status_code,409,response.text)
            response=self.client.post(prefix+'/timeline-export-files',json={'revision':job['revision'],'style':'axis','formats':['md']})
            self.assertEqual(response.status_code,409,response.text)
            store.assert_not_called()
        self.assertEqual(list(outside.iterdir()),[])

    def test_timeline_dates_keep_precision_and_reject_guessing(self):
        from backend.case_timeline import date_bounds,grounded_event,issues
        self.assertEqual(date_bounds('2024年2月')['sort_end'],'2024-02-29')
        self.assertEqual(date_bounds('2026年')['date_precision'],'year')
        self.assertEqual(date_bounds('2026年1月1日至2026年2月1日')['date_precision'],'range')
        for text in ['次日','2026年1月初','2026年2月30日','2月1日','不明']:
            self.assertEqual(date_bounds(text)['sort_start'],'')
        source={'id':'1','path':'a.txt','sha256':'h','locator':'第1段','chunk_index':0,'text':'甲于2026年1月1日签约，同日付款。'}
        row=grounded_event({'source_id':'1','quote':source['text'],'date_text':'2026年1月2日','actors':'甲','description':'签约','topic':'签约'},[source])
        self.assertEqual(row['date_text'],'');self.assertIn('未采用',row['date_warning'])
        proposal={'source_id':'1','quote':source['text'],'date_text':'2026年1月1日','actors':'甲','description':'签约','topic':'签约'}
        first=grounded_event(proposal,[source]);second=grounded_event({**proposal,'description':'付款'},[source])
        self.assertNotEqual(first['id'],second['id'])  # Distinct actions in the same quote cannot be lost.
        self.assertIsNone(grounded_event({**proposal,'quote':'原文没有这一句'},[source]))
        amount_source={**source,'text':'甲于2026年9月1日签约，支付10000元。'}
        amount={**proposal,'quote':amount_source['text'],'date_text':'2026年9月1日','description':'甲支付10元'}
        self.assertIsNone(grounded_event(amount,[amount_source]))
        self.assertIsNotNone(grounded_event({**amount,'description':'甲支付10000元','requires_review':False},[amount_source]))
        self.assertFalse(grounded_event({**amount,'description':'甲支付10000元','requires_review':False},[amount_source])['requires_review'])

    def test_timeline_material_only_review_manual_add_versions_and_source_changes(self):
        (self.root/'事件.txt').write_text('甲于2026年1月1日签订合同。\n甲于2026年2月支付价款。')
        job=self.done(self.create({'kind':'timeline','paths':['事件.txt']}).json())
        self.assertEqual(job['status'],'completed',job)
        self.assertTrue(job['timeline_events']);self.assertEqual(job['claims'],[])
        self.assertTrue(any(row['name']=='事实时间轴.pdf' for row in job['artifacts']))
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        event=job['timeline_events'][0]
        self.assertEqual(self.client.get(prefix+'/timeline-source',params={'event_id':event['id']}).status_code,200)
        from unittest.mock import patch
        with patch('backend.platform_files.has_opener',return_value=True), patch('backend.platform_files.run') as opener:
            self.assertEqual(self.client.post(prefix+'/timeline-open',json={'event_id':event['id']}).status_code,200)
            self.assertEqual(opener.call_args.args[0],['open',str((self.root/'事件.txt').resolve())])
        self.assertEqual(self.client.get(prefix.replace('/cases/1/','/cases/2/')+'/timeline-fragments').status_code,404)
        update={'id':event['id'],'date_text':'2026年1月1日','actors':'甲','description':event['description'],'status':'confirmed','note':''}
        self.assertEqual(self.client.put(prefix+'/timeline',json={'revision':1,'events':[update]}).status_code,422)
        update['status']='amended';update['note']='人工核对合同日期'
        fragments=self.client.get(prefix+'/timeline-fragments').json()['items']
        manual={'source_id':fragments[0]['id'],'quote':'甲于2026年2月支付价款。','date_text':'2026年2月','actors':'甲','description':'支付价款','topic':'付款'}
        response=self.client.put(prefix+'/timeline',json={'revision':1,'events':[update],'manual_events':[manual]})
        self.assertEqual(response.status_code,200,response.text)
        reviewed=response.json();self.assertEqual(reviewed['revision'],2);self.assertEqual(len(reviewed['timeline_events']),2)
        self.assertEqual(reviewed['timeline_events'][1]['date_precision'],'month')
        self.assertEqual(self.client.get(prefix+'/artifacts/0?revision=1').status_code,200)
        self.assertEqual(self.client.put(prefix+'/timeline',json={'revision':1,'events':[update]}).status_code,409)
        (self.root/'事件.txt').write_text('改动后的材料')
        self.assertEqual(self.client.get(prefix+'/timeline-source',params={'event_id':event['id']}).status_code,409)

    def test_manual_timeline_event_links_unanalysed_case_file(self):
        (self.root/'补充.txt').write_text('这是尚未分析的材料。',encoding='utf-8')
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt']}).json())
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        updates=[{'id':row['id'],'status':row['review_status'],'note':row['review_note']} for row in job['timeline_events']]
        manual={'path':'补充.txt','date_text':'2026年9月1日','actors':'甲','description':'支付10元','party':'原告方'}
        result=self.client.put(prefix+'/timeline',json={'revision':job['revision'],'events':updates,'manual_events':[manual]})
        self.assertEqual(result.status_code,200,result.text)
        saved=result.json();row=next(row for row in saved['timeline_events'] if row.get('manual_unverified'))
        self.assertEqual(row['evidence'][0]['path'],'补充.txt')
        self.assertEqual(row['evidence'][0]['quote'],'')
        self.assertEqual(self.client.get(prefix+'/timeline-source',params={'event_id':row['id']}).status_code,200)
        self.assertNotIn('补充.txt',[source['path'] for source in saved['sources']])
        (self.root/'补充.txt').write_text('材料已变更',encoding='utf-8')
        self.assertEqual(self.client.get(prefix+'/timeline-source',params={'event_id':row['id']}).status_code,409)
        updates=[{'id':item['id'],'status':item['review_status'],'note':item['review_note']} for item in saved['timeline_events']]
        self.assertEqual(self.client.put(prefix+'/timeline',json={'revision':saved['revision'],'events':updates}).status_code,409)

    def test_manual_event_case_folder_and_optional_verified_quote(self):
        folder = self.root/'子文件夹'
        folder.mkdir()
        (folder/'资料.txt').write_text('甲于2026年1月1日支付100元。',encoding='utf-8')
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt']}).json())
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        def updates(rows):
            return [{'id':row['id'],'status':row['review_status'],'note':row['review_note']} for row in rows]
        proposal={'path':'子文件夹','date_text':'2026年1月1日','description':'关联文件夹','party':'原告方'}
        self.assertEqual(self.client.put(prefix+'/timeline',json={'revision':job['revision'],'events':updates(job['timeline_events']),'manual_events':[{**proposal,'quote':'不存在的引句'}]}).status_code,422)
        result=self.client.put(prefix+'/timeline',json={'revision':job['revision'],'events':updates(job['timeline_events']),'manual_events':[proposal]})
        self.assertEqual(result.status_code,200,result.text)
        saved=result.json(); row=next(row for row in saved['timeline_events'] if row['description']=='关联文件夹')
        self.assertEqual(row['evidence'][0]['source_kind'],'case_folder')
        with patch('backend.matter_local_links.local'), patch('backend.platform_files.has_opener',return_value=True), patch('backend.platform_files.run') as opener:
            self.assertEqual(self.client.post(prefix+'/timeline-open',json={'event_id':row['id']}).status_code,200)
            self.assertEqual(opener.call_args.args[0],['open',str(folder.resolve())])
        (folder/'另一个文件.txt').write_text('新增内容',encoding='utf-8')
        proposal={'path':'子文件夹/资料.txt','date_text':'2026年1月1日','description':'支付100元','party':'被告方','quote':'甲于2026年1月1日支付100元。'}
        result=self.client.put(prefix+'/timeline',json={'revision':saved['revision'],'events':updates(saved['timeline_events']),'manual_events':[proposal]})
        self.assertEqual(result.status_code,200,result.text)
        saved=result.json();row=next(row for row in saved['timeline_events'] if row['description']=='支付100元')
        self.assertEqual(row['evidence'][0]['quote'],proposal['quote'])
        self.assertEqual(row['evidence'][0]['source_kind'],'case_file')
        self.assertEqual(self.client.get(prefix+'/timeline-source',params={'event_id':row['id']}).status_code,200)
        bad={**proposal,'quote':'材料中不存在这个句子'}
        self.assertEqual(self.client.put(prefix+'/timeline',json={'revision':saved['revision'],'events':updates(saved['timeline_events']),'manual_events':[bad]}).status_code,422)
        self.assertEqual(self.client.get(prefix).json()['revision'],saved['revision'])
        outside=self.folder/'outside';outside.mkdir()
        (self.root/'链接').symlink_to(outside,target_is_directory=True)
        self.assertNotEqual(self.client.put(prefix+'/timeline',json={'revision':saved['revision'],'events':updates(saved['timeline_events']),'manual_events':[{**proposal,'path':'链接','quote':''}]}).status_code,200)

    def test_manual_event_native_picker_is_scoped_and_external_path_hidden(self):
        from subprocess import CompletedProcess
        external=self.folder/'外部材料.txt'
        external.write_text('2026年2月1日支付50元。',encoding='utf-8')
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt']}).json())
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        updates=[{'id':row['id'],'status':row['review_status'],'note':row['review_note']} for row in job['timeline_events']]
        proposal={'native_token':'0'*32,'date_text':'2026年2月1日','description':'支付50元','quote':'2026年2月1日支付50元。'}
        with patch('backend.platform_files.has_picker',return_value=True), patch('backend.platform_files.run',return_value=CompletedProcess([],0,str(external)+'\n','')):
            self.assertEqual(self.client.post(prefix+'/timeline-select-file').status_code,403)
            with patch('backend.matter_local_links.local'):
                picked=self.client.post(prefix+'/timeline-select-file')
                self.assertEqual(picked.status_code,200,picked.text)
                proposal['native_token']=picked.json()['token']
                wrong=prefix.replace('/cases/1/','/cases/2/')
                self.assertNotEqual(self.client.put(wrong+'/timeline',json={'revision':job['revision'],'events':updates,'manual_events':[proposal]}).status_code,200)
                response=self.client.put(prefix+'/timeline',json={'revision':job['revision'],'events':updates,'manual_events':[proposal]})
                self.assertEqual(response.status_code,200,response.text)
                saved=response.json();row=next(row for row in saved['timeline_events'] if row['description']=='支付50元')
                ref=row['evidence'][0]
                self.assertEqual(ref['source_kind'],'external_file');self.assertEqual(ref['quote'],proposal['quote'])
                self.assertNotIn('external_path',ref)
                self.assertNotIn(str(external),json.dumps(self.client.get(prefix).json(),ensure_ascii=False))
                self.assertNotIn(str(external),json.dumps(self.client.get('/api/case-workflows/cases/1/tasks').json(),ensure_ascii=False))
                audit=next(item for item in saved['artifacts'] if item['name']=='时间轴核验底稿.json')
                self.assertNotIn(str(external),(self.service.directory(self.root,job['id'])/audit['path']).read_text(encoding='utf-8'))
                self.assertEqual(self.client.get(prefix+'/timeline-source',params={'event_id':row['id']}).content,external.read_bytes())
                with patch('backend.platform_files.has_opener',return_value=True), patch('backend.platform_files.run') as opener:
                    self.assertEqual(self.client.post(prefix+'/timeline-open',json={'event_id':row['id']}).status_code,200)
                    self.assertEqual(opener.call_args.args[0],['open',str(external.resolve())])
            self.assertEqual(self.client.get(prefix+'/timeline-source',params={'event_id':row['id']}).status_code,403)
            external.write_text('文件已变化',encoding='utf-8')
            with patch('backend.matter_local_links.local'):
                self.assertEqual(self.client.get(prefix+'/timeline-source',params={'event_id':row['id']}).status_code,409)
                updates=[{'id':item['id'],'status':'excluded' if item['id']==row['id'] else item['review_status'],'note':'移除已变化的材料' if item['id']==row['id'] else item['review_note']} for item in saved['timeline_events']]
                removed=self.client.put(prefix+'/timeline',json={'revision':saved['revision'],'events':updates})
                self.assertEqual(removed.status_code,200,removed.text)

    def test_external_pdf_preview_is_bound_to_event_and_local(self):
        from subprocess import CompletedProcess
        external=self.folder/'外部证据.pdf';pdf(external)
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt']}).json())
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        updates=[{'id':row['id'],'status':row['review_status'],'note':row['review_note']} for row in job['timeline_events']]
        with patch('backend.platform_files.has_picker',return_value=True), patch('backend.platform_files.run',return_value=CompletedProcess([],0,str(external)+'\n','')), patch('backend.matter_local_links.local'):
            token=self.client.post(prefix+'/timeline-select-file').json()['token']
            response=self.client.put(prefix+'/timeline',json={'revision':job['revision'],'events':updates,'manual_events':[{'native_token':token,'description':'用户添加的事件','quote':'Anonymous evidence page 1'}]})
            self.assertEqual(response.status_code,200,response.text)
            row=next(row for row in response.json()['timeline_events'] if row['description']=='用户添加的事件')
            query={'path':row['evidence'][0]['path'],'event_id':row['id']}
            preview=self.client.get(prefix+'/material-preview',params=query)
            self.assertEqual(preview.status_code,200,preview.text)
            page=self.client.get(prefix+'/material-page',params=query)
            self.assertEqual(page.status_code,200,page.text)
            self.assertEqual(page.headers['content-type'],'image/png')
            self.assertEqual(self.client.get(prefix+'/material-page',params={**query,'page':2}).status_code,422)
            with patch('backend.case_source_preview.render_pdf_citation',side_effect=fitz.FileDataError('broken PDF')):
                broken=self.client.get(prefix+'/material-page',params=query)
                self.assertEqual(broken.status_code,422)
                self.assertIn('无法定位引用原页',broken.json()['detail'])
            external.write_bytes(b'changed')
            self.assertEqual(self.client.get(prefix+'/material-page',params=query).status_code,409)
        self.assertEqual(self.client.get(prefix+'/material-page',params=query).status_code,403)

    def test_timeline_purge_removes_excluded_events_and_preserves_other_records(self):
        (self.root/'另外.txt').write_text('乙于2026年3月支付款项。',encoding='utf-8')
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt','另外.txt']}).json())
        self.assertEqual(job['status'],'completed',job)
        self.assertEqual(len(job['timeline_events']),2)
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        first,second=job['timeline_events']
        # A permanent delete must never silently remove active or unknown events.
        self.assertEqual(self.client.post(prefix+'/timeline-purge',json={'revision':1,'event_ids':[first['id']]}).status_code,409)
        self.assertEqual(self.client.post(prefix+'/timeline-purge',json={'revision':1,'event_ids':['missing']}).status_code,404)
        self.assertEqual(self.client.post(prefix+'/timeline-purge',json={'revision':1,'event_ids':[first['id'],first['id']]}).status_code,422)
        updates=[{'id':row['id'],'status':'excluded' if row['id']==first['id'] else 'confirmed','note':'手动移出' if row['id']==first['id'] else ''} for row in job['timeline_events']]
        deleted=self.client.put(prefix+'/timeline',json={'revision':1,'events':updates})
        self.assertEqual(deleted.status_code,200,deleted.text)
        saved=deleted.json();self.assertEqual(saved['revision'],2)
        removed=next(row for row in saved['timeline_events'] if row['id']==first['id'])
        self.assertEqual(removed['before_delete_status'],first['review_status'])
        self.assertEqual(self.client.post(prefix+'/timeline-purge',json={'revision':1,'event_ids':[first['id']]}).status_code,409)
        # Purging remains possible when the original file has since moved or changed.
        (self.root/'合同.txt').write_text('原件已有变化',encoding='utf-8')
        result=self.client.post(prefix+'/timeline-purge',json={'revision':2,'event_ids':[first['id']]})
        self.assertEqual(result.status_code,200,result.text)
        purged=result.json();self.assertEqual(purged['revision'],3)
        self.assertEqual([row['id'] for row in purged['timeline_events']],[second['id']])
        self.assertIn(first['id'],purged['timeline_purged_ids'])
        self.assertNotIn(first['id'],[event_id for issue in purged['timeline_issues'] for event_id in issue.get('event_ids',[])])
        self.assertEqual(self.client.get(prefix+'/timeline-source',params={'event_id':first['id']}).status_code,404)
        audit=next(item for item in purged['artifacts'] if item['name']=='时间轴核验底稿.json')
        path=self.service.directory(self.root,job['id'])/audit['path']
        self.assertNotIn(first['id'],path.read_text(encoding='utf-8'))
        self.assertEqual(self.client.get(prefix+'/artifacts/0?revision=1').status_code,200)  # prior exports remain immutable
        self.assertEqual(self.client.post(prefix+'/timeline-purge',json={'revision':3,'event_ids':[first['id']]}).status_code,404)
        # New material added later inherits the permanent-deletion IDs.
        (self.root/'合同.txt').write_text('合同约定价款10000元。付款日为2026年1月1日。',encoding='utf-8')
        (self.root/'新增.txt').write_text('丙于2026年4月提交材料。',encoding='utf-8')
        child=self.create({'kind':'timeline','paths':['新增.txt'],'parent_timeline_id':job['id'],'parent_revision':purged['revision']})
        self.assertEqual(child.status_code,200,child.text)
        child=self.done(child.json())
        self.assertEqual(child['status'],'completed',child)
        self.assertIn(first['id'],child['timeline_purged_ids'])
        self.assertNotIn(first['id'],[row['id'] for row in child['timeline_events']])

    def test_timeline_purge_last_event_and_restore_metadata(self):
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt']}).json())
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        row=job['timeline_events'][0]
        confirmed=self.client.put(prefix+'/timeline',json={'revision':1,'events':[{'id':row['id'],'status':'confirmed','note':'已查看原文'}]}).json()
        deleted=self.client.put(prefix+'/timeline',json={'revision':2,'events':[{'id':row['id'],'status':'excluded','note':'用户移除'}]}).json()
        self.assertEqual(deleted['timeline_events'][0]['before_delete_status'],'confirmed')
        self.assertEqual(deleted['timeline_events'][0]['before_delete_note'],'已查看原文')
        restored=self.client.put(prefix+'/timeline',json={'revision':3,'events':[{'id':row['id'],'status':'confirmed','note':'已查看原文'}]})
        self.assertEqual(restored.status_code,200,restored.text)
        self.assertNotIn('before_delete_status',restored.json()['timeline_events'][0])
        deleted=self.client.put(prefix+'/timeline',json={'revision':4,'events':[{'id':row['id'],'status':'excluded','note':'用户移除'}]}).json()
        purged=self.client.post(prefix+'/timeline-purge',json={'revision':5,'event_ids':[row['id']]})
        self.assertEqual(purged.status_code,200,purged.text)
        self.assertEqual(purged.json()['timeline_events'],[])
        self.assertEqual(len(purged.json()['artifacts']),6)

    def test_timeline_reference_document_and_changed_source_during_export(self):
        from unittest.mock import patch
        from backend.case_timeline import artifacts
        job=self.done(self.create({'kind':'timeline','paths':['合同.txt'],'draft':'价款10000元。'}).json())
        self.assertEqual(job['status'],'completed')
        self.assertTrue(job['results'])
        self.assertTrue(any(row['name']=='事实核对报告.docx' for row in job['artifacts']))
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        updates=[{'id':row['id'],'status':'confirmed','note':''} for row in job['timeline_events']]
        def altered(job,folder):
            artifacts(job,folder)
            (self.root/'合同.txt').write_text('导出中发生变化')
        with patch('backend.case_timeline.artifacts',side_effect=altered):
            response=self.client.put(prefix+'/timeline',json={'revision':1,'events':updates})
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.client.get(prefix).json()['revision'],1)

    def test_timeline_duplicates_date_differences_and_exclusion(self):
        from backend.case_timeline import grounded_event,issues,review_events
        sources=[{'id':str(i),'path':f'{i}.txt','sha256':'h','locator':'第1段','chunk_index':0,'text':f'甲于2026年1月{i}日签约。'} for i in [1,2]]
        events=[grounded_event({'source_id':source['id'],'quote':source['text'],'date_text':f'2026年1月{source["id"]}日','actors':'甲','description':'签约','topic':'签约'},sources) for source in sources]
        self.assertEqual(issues(events),[])  # Same actor and broad topic on different days do not prove a contradiction.
        updates=[{'id':row['id'],'status':'confirmed','note':''} for row in events]
        updates[1].update(status='excluded',note='同名事项实际为另案，复核后排除')
        reviewed=review_events(events,updates);self.assertEqual(issues(reviewed),[])
        with self.assertRaises(HTTPException):review_events(events,[{'id':'forged','status':'confirmed'}]*2)

    def test_timeline_comparison_uses_full_documents_and_excludes_unverified_amounts(self):
        from backend.case_timeline import grounded_event
        sources=[{'id':'1','path':'a.txt','sha256':'h','locator':'第1段','chunk_index':0,'text':'甲于2025年8月19日支付20000元。'},
                 {'id':'2','path':'a.txt','sha256':'h','locator':'第2段','chunk_index':1,'text':'甲于2025年8月20日支付30000元。'},
                 {'id':'3','path':'b.txt','sha256':'h','locator':'第1段','chunk_index':0,'text':'乙称甲于2025年8月19日支付20000元。'}]
        def event(source,description,date):
            return grounded_event({'source_id':source['id'],'quote':source['text'],'date_text':date,'actors':'甲','description':description,'topic':'付款'},sources)
        rows=[event(sources[0],'甲支付20000元','2025年8月19日'),event(sources[1],'甲支付30000元','2025年8月20日'),event(sources[2],'甲支付20000元','2025年8月19日')]
        fabricated={**rows[0],'id':'fabricated','description':'甲支付10元'}
        external={**rows[0],'id':'external-manual','origin':'manual','evidence':[{**rows[0]['evidence'][0],'path':'本机文件/补充.txt'}]}
        unquoted={**rows[0],'id':'unquoted-manual','origin':'manual','description':'手工记录','evidence':[{**rows[0]['evidence'][0],'path':'补充目录','quote':''}]}
        job={'timeline_events':rows+[fabricated,external,unquoted],'timeline_coverage':{},'model':'fixture'}
        requests=[]
        async def compare(model,messages):
            requests.append(json.loads(messages[-1]['content']))
            return json.dumps({'conflicts':[]}), '', model
        with patch.object(self.service,'event'),patch.object(self.service,'call_ai',side_effect=compare):
            asyncio.run(self.service.compare_timeline_sources(self.root,job,sources))
        self.assertTrue({'fabricated','external-manual','unquoted-manual'}.isdisjoint({row['id'] for row in requests[0]['events']}))
        document=next(item for item in requests[0]['documents'] if item['path']=='a.txt')
        self.assertIn('支付20000元',document['text'])
        self.assertIn('支付30000元',document['text'])
        self.assertEqual(job['timeline_conflicts'],[])

    def test_appending_evidence_compares_paraphrases_and_rejects_unrelated_model_matches(self):
        day = '2025年6月1日'
        materials = {
            '起诉状.txt': '甲公司向乙公司支付采购货款30000元。',
            '证据清单.txt': '甲公司向乙公司汇款30000元用于支付货款。',
            '另笔.txt': '甲公司向丙公司汇款30000元用于支付货款。',
            '不同金额.txt': '甲公司向乙公司汇款50000元用于支付货款。',
        }
        for path, text in materials.items():
            (self.root / path).write_text(day + '，' + text)
        requests = []

        async def compare(model, messages):
            data = json.loads(messages[-1]['content'])
            if 'events' in data:
                requests.append(data)
                ids = [row['id'] for row in data['events']]
                return json.dumps({'conflicts': [], 'duplicates': [
                    {'event_ids': ids}, {'event_ids': ['unknown', ids[0]]}, None,
                ]}), '', model
            return json.dumps({'events': [
                {'source_id': row['id'], 'date_text': day, 'actors': '甲公司',
                 'description': materials[row['path']], 'quote': row['text'].strip()}
                for row in data['sources']
            ]}), '', model

        with patch.object(self.service, 'call_ai', side_effect=compare):
            parent = self.done(self.create({'kind': 'timeline', 'paths': ['起诉状.txt']}).json())
            child = self.done(self.create({'kind': 'timeline', 'paths': list(materials)[1:],
                                           'parent_timeline_id': parent['id'], 'parent_revision': parent['revision']}).json())
        self.assertEqual(child['status'], 'completed', child.get('message'))
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(child['timeline_events']), 4)
        group, = child['timeline_duplicate_groups']
        self.assertEqual({row['evidence'][0]['path'] for row in child['timeline_events'] if row['id'] in group},
                         {'起诉状.txt', '证据清单.txt'})
        prefix = f'/api/case-workflows/cases/1/tasks/{child["id"]}'
        self.assertEqual(self.client.get(prefix).json()['timeline_duplicate_groups'], [group])
        updates = [{'id': row['id'], 'status': 'confirmed'} for row in child['timeline_events']]
        amended = next(row for row in updates if row['id'] == group[0])
        amended.update(status='amended', description='人工核实为另一笔付款', note='流水编号不同')
        saved = self.client.put(prefix+'/timeline', json={'revision': 1, 'events': updates})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertFalse(saved.json()['timeline_duplicate_groups'])

    def test_timeline_budget_keeps_the_batch_once_and_prefers_nearby_context(self):
        from backend import ai_input
        from backend.case_workflows import _timeline_batch_messages
        sources = [{'id':str(i), 'chunk_index':i, 'text':str(i) + '材料' * 1100,
                    'path':'起诉状.txt'} for i in range(9)]
        with patch('backend.ai_context.model_budget', return_value=18000):
            messages, partial = _timeline_batch_messages('fixture', sources[1:5], sources)
        data = json.loads(messages[1]['content'])
        self.assertTrue(partial)
        self.assertEqual(data['sources'], sources[1:5])
        self.assertEqual([part['chunk_index'] for part in data['documents']], [0])
        self.assertLessEqual(ai_input.size(messages) + 5000, 18000)
        messages, partial = _timeline_batch_messages('fixture', sources[:4], sources[:4])
        self.assertFalse(partial)
        self.assertEqual(json.loads(messages[1]['content'])['documents'], [])

    def test_large_timeline_preserves_whole_citations_from_both_sources_without_guessing_conflicts(self):
        from backend import ai_input
        from backend.case_timeline import grounded_event
        from backend.case_workflows import public_job
        date = '2025年4月8日'
        facts = ['甲公司向乙公司支付货款10000元。', '甲公司向乙公司汇款10000元用于支付货款。']
        sources = []
        events = []
        for index, fact in enumerate(facts):
            quote = date + '，' + fact
            source = {'id':str(index), 'path':['起诉状.txt', '证据清单.txt'][index],
                      'text':quote + '正文' * 25000, 'locator':'第1段', 'sha256':'hash', 'chunk_index':0}
            sources.append(source)
            events.append(grounded_event({'source_id':source['id'], 'date_text':date, 'quote':quote,
                                          'description':fact}, [source]))
        # A long ledger fills the model window if it is sent before the second file.
        events[0]['id'], events[1]['id'] = 'a', 'z'
        ledger = [{**events[0], 'id':'b' + str(i), 'topic':'付款' + str(i),
                   'evidence':[{**events[0]['evidence'][0], 'locator':f'第{i+2}行',
                                'quote':date + '，' + facts[0] + '备注' * 300}]}
                  for i in range(101)]
        sources[0]['text'] += ledger[0]['evidence'][0]['quote']
        job = {'kind':'timeline', 'timeline_events':ledger + events, 'timeline_coverage':{}, 'model':'fixture'}
        messages = []

        async def compare(model, prompt):
            messages.append(prompt)
            ids = [event['id'] for event in events]
            result = {'conflicts':[{'event_ids':ids, 'reason':'仅有片段，不应采纳'}], 'duplicates':[{'event_ids':ids}]}
            return '说明\n```JSON\n' + json.dumps(result) + '\n```', '', model

        with patch.object(self.service,'event'), patch.object(self.service,'call_ai', side_effect=compare):
            asyncio.run(self.service.compare_timeline_sources(self.root, job, sources))
        self.assertEqual(len(messages), 1)
        data = json.loads(messages[0][1]['content'])
        self.assertEqual(data['documents'], [])
        self.assertLessEqual(ai_input.size(messages[0]) + 5000, 24000)
        self.assertEqual({row['path'] for row in data['events']}, {row['path'] for row in sources})
        self.assertIn(ledger[0]['evidence'][0]['quote'], [row['quote'] for row in data['events']])
        self.assertFalse(job['timeline_conflicts'])
        self.assertIn('未作智能冲突判断', job['timeline_coverage']['conflict_warning'])
        group, = public_job(job)['timeline_duplicate_groups']
        self.assertEqual(set(group), {row['id'] for row in events})

    def test_timeline_failure_resumes_exact_extraction_checkpoints(self):
        original=self.service.call_ai;calls={'n':0}
        (self.root/'长材料.txt').write_text(('甲于2026年1月1日签约。'+'说明文字'*300+'\n')*9)
        async def provider(model,messages):
            calls['n']+=1
            if calls['n']==2:return 'broken','','fixture'
            return await original(model,messages)
        self.service.call_ai=provider
        job=self.done(self.create({'kind':'timeline','paths':['长材料.txt']}).json())
        self.assertEqual(job['status'],'failed');self.assertFalse(job['artifacts']);self.assertEqual(job['timeline_batches'],[0])
        self.client.post(f'/api/case-workflows/cases/1/tasks/{job["id"]}/resume')
        finished=self.done(job);self.assertEqual(finished['status'],'completed',finished)
        self.assertEqual(len(finished['timeline_batches']),len(set(finished['timeline_batches'])))

    def test_input_snapshot_is_independent_and_tampering_fails(self):
        root, job = self.service.create(1, {'kind':'fact_check','paths':['合同.txt'],'draft':'价款10000元。'})
        item = job['sources'][0]
        original = (root / item['path']).read_bytes()
        (root / item['path']).write_text('原件后来变化')
        copied = self.service.input_path(root, job, item)
        self.assertEqual(copied.read_bytes(), original)
        copied.write_text('篡改副本')
        with self.assertRaises(HTTPException) as failure:
            self.service.input_path(root, job, item)
        self.assertEqual(failure.exception.status_code, 409)

    def test_pdf_visible_annotations_and_widgets_survive_without_mutating_source(self):
        from backend.pdf_assembly import numbered_copy, append_document
        with fitz.open() as source:
            page = source.new_page(width=300, height=300)
            page.insert_text((20,40), 'Evidence')
            annotation = page.add_rect_annot(fitz.Rect(30,70,210,130))
            annotation.set_colors(stroke=(1,0,0), fill=(1,1,0))
            annotation.update()
            widget = fitz.Widget()
            widget.field_name = 'amount'
            widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
            widget.rect = fitz.Rect(30,170,200,210)
            widget.field_value = '10000'
            page.add_widget(widget)
            before = page.get_pixmap(alpha=False).samples
            with fitz.open() as merged:
                append_document(merged, source, Path('source.pdf'))
                output = numbered_copy(merged)
            with output:
                actual = output[0].get_pixmap(clip=fitz.Rect(0,0,300,300),alpha=False).samples
                self.assertEqual(actual, before)
                self.assertEqual(output[0].rect.height, 324)
            self.assertIsNotNone(source[0].first_annot)
            self.assertIsNotNone(source[0].first_widget)

    def test_fact_delivers_quotes_review_versions_and_cross_case_denial(self):
        job=self.fact();self.assertEqual(job['status'],'completed',job)
        self.assertEqual(len(job['results']),2)
        self.assertTrue(all(row['review_status']=='pending' for row in job['results']))
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        self.assertEqual(self.client.get(prefix+'/source?source_id=1').status_code,200)
        self.assertEqual(self.client.get(f'/api/case-workflows/cases/2/tasks/{job["id"]}').status_code,404)
        response=self.client.put(prefix+'/review',json={'revision':1,'reviews':[{'id':row['id'],'status':'confirmed','note':'已核'} for row in job['results']]})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['revision'],2)
        self.assertEqual(self.client.get(prefix+'/artifacts/0?revision=1').status_code,200)
        self.assertEqual(self.client.get(prefix+'/artifacts/0?revision=99').status_code,404)
        self.assertEqual(self.client.put(prefix+'/review',json={'revision':1,'reviews':[]}).status_code,409)
        for artifact in response.json()['artifacts']:
            path=self.root/'stella办案工作成果'/'过程文件'/job['id']/artifact['path']
            if path.suffix=='.xlsx':
                wb=load_workbook(path);self.assertEqual(wb.active.max_row,3);wb.close()
            if path.suffix=='.docx':self.assertIn('事实核对',Document(path).paragraphs[0].text)

    def review_first(self, job, **changes):
        rows = [dict(id=row['id'], status=row['review_status'], note=row['review_note']) for row in job['results']]
        rows[0].update(changes)
        return self.client.put(f"/api/case-workflows/cases/1/tasks/{job['id']}/review",
                               json={'revision': job['revision'], 'reviews': rows})

    def test_fact_reminder_needs_consent_and_never_becomes_evidence_or_a_model_input(self):
        old = self.fact()
        note = '请核对发票，不可仅凭价款推断实付。'
        old = self.review_first(old, status='rejected', note=note).json()
        self.assertNotIn('review_reminders', old)
        with patch.object(self.service, 'call_ai', wraps=self.service.call_ai) as model:
            current = self.done(self.create({'kind':'fact_check','paths':['合同.txt'],
                                             'draft':'新增前言。价款10000元。'}).json())
            self.assertEqual(model.await_count, 1)
            self.assertNotIn(note, str(model.call_args))
        base = f"/api/case-workflows/cases/1/tasks/{current['id']}"
        url = base + '/review-reminder/2?revision=1'
        self.assertNotIn('correction', self.client.get(url).json())
        old = self.review_first(old, remind=True).json()
        self.assertEqual(old['versions'][-1]['reminder_changes'], {'1':True})
        with patch.object(self.service, 'source', wraps=self.service.source) as read:
            response = self.client.get(url)
            self.assertEqual(read.call_count, 1)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        hint = response.json()['correction']
        self.assertEqual((hint['note'], hint['status'], hint['task_id'], hint['item_id'], hint['revision']),
                         (note, 'rejected', old['id'], '1', 3))
        self.assertEqual(self.client.get(url.replace('/cases/1/', '/cases/2/')).status_code, 404)
        self.assertEqual(self.client.get(url.replace('revision=1','revision=0')).status_code, 409)
        self.assertNotIn('correction', self.client.get(url.replace('reminder/2', 'reminder/1')).json())
        self.assertEqual(self.client.get(base).json(), current)
        self.assertEqual(current['results'][1]['review_status'], 'pending')
        self.assertNotIn(note, str(current))
        report = next(item for item in current['artifacts'] if item['name'].endswith('.md'))
        self.assertNotIn(note, (self.service.directory(self.root, current['id']) / report['path']).read_text())
        with patch.object(self.service, 'call_ai', wraps=self.service.call_ai) as model:
            later = self.fact()
            self.assertEqual(model.await_count, 1)
            self.assertNotIn(note, str(model.call_args))
            self.assertNotIn(note, str(later))

    def test_fact_reminder_withdrawal_and_newer_review_block_earlier_corrections(self):
        first = self.review_first(self.fact(), status='rejected', note='更早的纠正', remind=True).json()
        old = self.review_first(self.fact(), status='amended', note='新意见', remind=True).json()
        job = self.fact()
        url = f"/api/case-workflows/cases/1/tasks/{job['id']}/review-reminder/1?revision=1"
        self.assertEqual(self.client.get(url).json()['correction']['task_id'], old['id'])
        # A legacy client saving a different item may not revoke this choice.
        old = self.review_first(old).json()
        self.assertEqual(self.client.get(url).json()['correction']['revision'], 2)
        off = self.review_first(old, remind=False).json()
        self.assertEqual(off['versions'][-1]['reminder_changes'], {'1':False})
        self.assertFalse(off['review_reminders']['1']['enabled'])
        self.assertNotIn('correction', self.client.get(url).json())
        self.assertEqual(self.review_first(old, remind=True).status_code, 409)
        active = self.review_first(off, remind=True).json()
        self.assertIn('correction', self.client.get(url).json())
        changed = self.review_first(active, note='旧客户端修改内容').json()
        self.assertFalse(changed['review_reminders']['1']['enabled'])
        self.assertNotIn('correction', self.client.get(url).json())
        self.assertEqual(first['results'][0]['review_note'], '更早的纠正')

    def test_fact_reminder_rechecks_versions_and_rejects_changed_context(self):
        job = self.fact()
        for changes in ({'status':'confirmed','note':'初核无误','remind':True},
                        {'status':'amended','note':'改写','remind':'true'},
                        {'status':'rejected','note':'','remind':True}):
            self.assertEqual(self.review_first(job, **changes).status_code, 422)
        old = self.review_first(job, status='amended', note='活动提醒', remind=True).json()
        current = self.fact()
        from backend.case_review import previous_correction
        import copy
        for change in ('quote','locator','statement_type','status','case_id','sources','duplicate','evidence'):
            with self.subTest(change=change):
                newer = copy.deepcopy(current)
                row = newer['results'][0]
                if change in ('quote','locator'):
                    row['evidence'][0][change] = '另一段原文'
                elif change == 'case_id':
                    newer['case_id'] = 2
                elif change == 'sources':
                    newer['sources'].append({'path':'新材料.txt','sha256':'other'})
                elif change == 'duplicate':
                    newer['results'].append(row)
                elif change == 'evidence':
                    row['evidence'] = []
                else:
                    row[change] = 'legal' if change == 'statement_type' else 'contradicted'
                self.assertNotIn('correction', previous_correction(newer, row, [old]))
        url = f"/api/case-workflows/cases/1/tasks/{current['id']}/review-reminder/1?revision=1"
        (self.root / '合同.txt').write_text('合同约定价款10000元。新增变更条款。')
        self.assertEqual(self.client.get(url).status_code, 409)
        newer = self.fact()
        result = self.client.get(url.replace(current['id'], newer['id'])).json()
        self.assertIn('材料', result['reason'])
        self.assertNotIn('活动提醒', str(result))

    def test_hallucinated_quote_is_never_support(self):
        row=validate_classification({'id':'1','claim':'主张'}, {'status':'supported','evidence':[{'source_id':'1','quote':'原文中没有这一句'}]}, [{'id':'1','text':'合同价款10000元。','path':'a','sha256':'h','locator':'第1页','chunk_index':0}])
        self.assertEqual(row['status'],'not_found');self.assertEqual(row['evidence'],[])

    def test_same_receipt_across_native_and_agent_fact_check_and_timeline(self):
        from backend.task_case_output import check_claim, checked_output, mark_page_read
        from backend.task_case_scope import ACCESS, access, binding, prepare
        from backend.workbuddy_tasks import Tasks
        original = self.root / '收款回执.txt'
        from tests.test_task_case_output import receipt_findings
        receipt, examples = receipt_findings()
        original.write_text(receipt, encoding='utf8')

        async def proposals(model, messages):
            request = json.loads(messages[-1]['content'])
            source, = request['sources']
            self.assertEqual(source['text'], receipt)
            if 'claims' in request:
                rows = [dict(id=c['id'], status='supported', reason='回执显示已收款。',
                             evidence=[dict(source_id=source['id'], quote=examples[int(c['id'])-1][1])])
                        for c in request['claims']]
                return json.dumps(dict(results=rows)), '', 'fixture'
            events = [dict(source_id=source['id'], description=claim, quote=quote, requires_review=False)
                      for claim, quote, _ in examples]
            return json.dumps(dict(events=events)), '', 'fixture'

        self.service.call_ai = proposals
        native = self.done(self.create(dict(kind='timeline', paths=[original.name],
                                            draft='\n'.join(claim for claim, _, _ in examples))).json())
        self.assertEqual(native['status'], 'completed', native)
        self.assertEqual(len(native['results']), len(examples))
        self.assertEqual(native['timeline_coverage']['rejected_unverifiable'], 2)
        native_events = {event['description']: event for event in native['timeline_events']}

        db = self.service.get_db
        scope = prepare(db, 1, dict(paths=[original.name], access=ACCESS, binding=binding(db, 1)))
        task = dict(scopes=[], names=[])
        Tasks.attach_materials(task, scope, 0)
        read = access(scope, dict(action='read', file_id=1, page=1), db, self.service.parse_file)
        self.assertEqual(read['text'], receipt)
        task['opened'][1] = read['filename']
        mark_page_read(task, 'read', read)
        facts = [dict(claim=claim, status='supported', reason='回执显示已收款。',
                      evidence=[dict(file_id=1, page=1, quote=quote, verified=True)]) for claim, quote, _ in examples]
        events = [dict(description=r['claim'], evidence=r['evidence'], requires_review=False) for r in facts]
        def deliver(kind, **data):
            return checked_output(kind, json.dumps(data), task=task, get_db=db)
        checked = deliver('fact_check', results=facts)['results']
        submitted = deliver('timeline', timeline_events=events)
        timeline = submitted['timeline_events']
        plan = deliver('evidence_book', results=facts, plan_entries=[
            dict(title='回执', claim_ids=list(range(1, len(facts)+1)), materials=[dict(path=original.name)])])
        self.assertEqual([r['id'] for r in plan['gaps']], [str(i) for i in range(2, len(facts)+1)])
        for i, (claim, quote, expected) in enumerate(examples):
            with self.subTest(claim=claim, quote=quote):
                supported, literal = expected == 'supported', quote == receipt
                native_fact = native['results'][i]
                self.assertEqual(native_fact['status'], expected)
                self.assertEqual(bool(native_fact['evidence']), literal)
                preflight = check_claim(task, db, claim, facts[i]['evidence'])
                for result in (preflight, checked[i], plan['results'][i]):
                    self.assertEqual(result['status'], 'supported' if supported else 'inference')
                    self.assertEqual(result['evidence'][0]['verified'], literal)
                # Native extraction drops fabricated quotes / wrong numbers;
                # a submitted proposal remains inspectable, marked for review.
                event = timeline[i]
                self.assertEqual(event['description'], claim)
                self.assertEqual(event['evidence'][0]['verified'], literal)
                self.assertEqual(bool(event.get('verification_note')), not supported)
                self.assertEqual(event['review_status'], 'pending')
                self.assertEqual(event['numeric_supported'], not (literal and ('100万元' in claim or '10元' in claim)))
                if '100万元' in claim:
                    self.assertNotIn(claim, native_events)
                else:
                    counterpart = native_events[claim]
                    self.assertEqual(counterpart.get('verification_note'), event.get('verification_note'))
                    self.assertEqual(counterpart['requires_review'], not supported)
                    self.assertEqual(counterpart['numeric_supported'], event['numeric_supported'])
        from backend.case_timeline import artifacts, grounded_event
        from backend.timeline_presentation import fishbone_pdf
        converted = grounded_event(dict(source_id='1', quote=receipt, description='甲公司已收到工程款100000元。',
                                        requires_review=False),
                                   [dict(id='1', text=receipt, path=original.name, sha256='hash', locator='正文', chunk_index=0)])
        self.assertFalse(converted['requires_review'])
        artifacts(submitted, self.folder, formats={'json','md','xlsx','svg'})
        audit = json.loads((self.folder/'时间轴核验底稿.json').read_text())['timeline_events']
        self.assertEqual(audit[-1]['description'], examples[-1][0])
        self.assertFalse(audit[-1]['numeric_supported'])
        for suffix, stem in (('md','事实经过'), ('svg','事实时间轴')):
            self.assertIn('数值与引文不一致', (self.folder/f'{stem}.{suffix}').read_text())
        table = load_workbook(self.folder/'事实经过表.xlsx')['事实经过']
        self.assertNotIn('待核', table['D2'].value)
        self.assertIn('数值与引文不一致', table['D8'].value)
        fishbone_pdf(timeline, {}, self.folder/'双侧.pdf')
        with fitz.open(self.folder/'双侧.pdf') as pdf:
            self.assertIn('数值与引文不一致', ''.join(page.get_text() for page in pdf))

    def test_receipt_must_match_amount_unit_and_payment_direction(self):
        claim = '甲公司已收到工程款100万元。'
        def check(quote, **flags):
            source = dict(id='1', text=quote, path='回执.pdf', locator='第 1 页', chunk_index=0, sha256='hash', **flags)
            proposed = dict(status='supported', reason='回执显示已收款。', evidence=[dict(source_id='1', quote=quote)])
            return validate_classification({'id':'1', 'claim':claim}, proposed, [source])
        for quote in ('甲公司已收到工程款10万元。', '甲公司已收到工程款100元。', '甲公司已支付工程款100万元。',
                      '乙公司已收到工程款100万元。', '甲公司未收到工程款100万元。', '甲公司已收到工程款-100万元。'):
            with self.subTest(quote=quote):
                row = check(quote)
                self.assertEqual(row['status'], 'inference')
                self.assertNotIn('回执显示已收款', row['reason'])
                self.assertEqual(row['evidence'][0]['quote'], quote)
        self.assertEqual(check('甲公司已收到工程款1,000,000元。')['status'], 'supported')
        self.assertEqual(check('乙公司已向甲公司支付工程款100万元。')['status'], 'supported')
        from backend.evidence_semantics import support_gap
        for fact, source in (('甲公司未收到工程款100万元。', claim),
                             ('星河公司收到工程款100万元。', '回执显示星海公司已收到工程款100万元。'),
                             ('甲方已经签收通知。', '乙方已经签收通知。')):
            self.assertTrue(support_gap(fact, [(source, source)]))
        self.assertFalse(support_gap('星河公司收到工程款100万元。', [('星河公司已收到工程款100万元。', '回执显示星河公司已收到工程款100万元。')]))
        for flag in ('vision', 'ocr'):
            scan = check(claim, **{flag:True})
            self.assertEqual(scan['status'], 'inference')
            self.assertFalse(scan['evidence'][0]['verified'])

    def test_agent_citation_is_bound_to_read_page_and_frozen_version(self):
        from backend.task_case_output import check_claim, checked_output, mark_page_read, native_record, source_bindings
        from backend.task_case_scope import ACCESS, access, binding, prepare
        from backend.workbuddy_tasks import Tasks
        db = self.service.get_db
        original = self.root / '回执.txt'
        correct = '甲公司已收到工程款10万元。'
        wrong = '甲公司已收到工程款100万元。'
        original.write_text(correct)
        def select(*names):
            scope = prepare(db, 1, {'paths': list(names), 'access': ACCESS, 'binding': binding(db, 1)})
            task = dict(id='source-check', case=dict(case_id=1), created_at='2026-01-01', scopes=[],
                        workflow='fact_check', state='reading', names=[], pages=[], writing=False, originals={})
            Tasks.attach_materials(task, scope, 0)
            return task
        def read(task, page=1):
            data = access(task['materials'], dict(action='read', file_id=1, page=page), db, self.service.parse_file)
            task['opened'][1] = data['filename']
            mark_page_read(task, 'read', data)
        def check(task, claim=correct, quote=correct, **fields):
            ref = dict(file_id=1, page=1, quote=quote, verified=True, **fields)
            return check_claim(task, db, claim, [ref])
        task = select(original.name)
        self.assertEqual(check(task)['status'], 'inference')
        read(task)
        self.assertEqual(check(task, wrong, wrong)['status'], 'inference')
        self.assertEqual(check(task, wrong)['status'], 'inference')
        for quote in (wrong, correct):
            with self.subTest(quote=quote):
                proposal = dict(claim=wrong, status='supported', reason='回执显示已收款。',
                                evidence=[dict(file_id=1, page=1, quote=quote, verified=True)])
                result = checked_output('fact_check', json.dumps(dict(results=[proposal])), task=task, get_db=db)
                row = result['results'][0]
                self.assertEqual(row['status'], 'inference')
                self.assertEqual(row['evidence'][0]['verified'], quote == correct)
                self.assertIn('金额' if quote == correct else '逐字', row['verification_note'])
                self.assertEqual(row['agent_reason'], proposal['reason'])
        # A matching number in a party's allegation is not confirmation.
        original.write_text('原告诉称，' + wrong + '\n' + correct)
        task = select(original.name)
        read(task)
        self.assertEqual(check(task, wrong, wrong)['status'], 'inference')
        self.assertEqual(check(task, version='0'*64)['status'], 'inference')
        self.assertEqual(check(task, path='错引的回执.txt')['status'], 'inference')
        self.assertEqual(check(task, quote='凭空编造的收款记录')['status'], 'inference')
        row = check(task)
        self.assertEqual(row['status'], 'supported')
        self.assertNotIn(str(self.root), repr(row))
        self.assertNotIn('原告诉称', repr(row))
        ref = row['evidence'][0]
        self.assertTrue(ref['verified'])
        self.assertEqual(ref['path'], original.name)
        payload = json.dumps(dict(results=[dict(claim=correct, **row)]))
        output = checked_output('fact_check', payload, task=task, get_db=db)
        task.update(case_output=output)
        source_bindings(task)
        for agent in ('WorkBuddy', 'Codex', 'Kimi'):
            saved = native_record(task, agent, self.service)['results'][0]
            self.assertEqual(saved['status'], 'supported')
            self.assertEqual(saved['review_status'], 'pending')
            self.assertTrue(saved['evidence'][0]['bound'])
        duplicate = self.root / '另一份' / original.name
        duplicate.parent.mkdir()
        duplicate.write_text(correct)
        same = select(original.name, '另一份/' + original.name)
        read(same)
        self.assertIn('同名', check(same)['reason'])
        original.write_text('新版已替换。')
        self.assertEqual(check(task)['status'], 'inference')
        changed = native_record(task, 'Codex', self.service)['results'][0]
        self.assertEqual(changed['status'], 'inference')
        self.assertFalse(changed['evidence'][0]['verified'])
        self.assertTrue(output['results'][0]['evidence'][0]['verified'])
        # A document's logical page one is not authority for unread text.
        from backend.task_case_scope import TEXT_SIZE
        original.write_text('附' * (TEXT_SIZE - 2) + correct)
        task = select(original.name)
        read(task)
        self.assertEqual(check(task)['status'], 'inference')
        continuation = access(task['materials'], dict(action='read', file_id=1, offset=TEXT_SIZE), db, self.service.parse_file)
        mark_page_read(task, 'read', continuation)
        self.assertEqual(check(task)['status'], 'supported')

    def test_read_receipts_exclude_other_pages_scans_and_unverified_evidence(self):
        from backend.task_case_output import check_claim, checked_output, mark_page_read
        from backend.task_case_scope import ACCESS, access, binding, prepare
        from backend.workbuddy_tasks import Tasks
        db = self.service.get_db
        path = self.root / '签收单.pdf'
        with fitz.open() as doc:
            doc.new_page().insert_text((60, 80), 'Payment received 1')
            doc.new_page().insert_text((60, 80), 'Payment received 2')
            scan = doc.new_page()
            pix = fitz.Pixmap(fitz.csRGB, (0, 0, 200, 320), False)
            pix.clear_with(255)
            scan.insert_image(scan.rect, pixmap=pix)
            scan.insert_text((60, 80), 'Payment received 3', render_mode=3)
            doc.save(path)
        scope = prepare(db, 1, dict(paths=[path.name], access=ACCESS, binding=binding(db, 1)))
        task = dict(scopes=[], names=[])
        Tasks.attach_materials(task, scope, 0)
        def read(page):
            data = access(scope, dict(action='read', file_id=1, page=page), db, self.service.parse_file)
            task['opened'][1] = data['filename']
            mark_page_read(task, 'read', data)
        def check(page, n):
            claim = f'Payment received {n}'
            return check_claim(task, db, claim, [dict(file_id=1, page=page, quote=claim)])
        read(1)
        self.assertEqual(check(1, 1)['status'], 'supported')
        self.assertIn('未调阅', check(2, 2)['reason'])
        self.assertIn('未逐字', check(1, 2)['reason'])
        read(3)
        self.assertIn('扫描', check(3, 3)['reason'])
        bad = dict(file_id=1, page=1, quote='Payment received 1', path=path.name)
        claim = dict(claim='Payment received 100', status='supported', reason='已足额收到。', evidence=[bad])
        entry = dict(title='回执', materials=[dict(path=path.name, pages='1')], claim_ids=['1'])
        result = checked_output('evidence_book', json.dumps(dict(results=[claim], plan_entries=[entry])), task=task, get_db=db)
        self.assertEqual(result['results'][0]['status'], 'inference')
        self.assertTrue(result['gaps'])
        event = dict(description=claim['claim'], evidence=[bad], requires_review=False)
        result = checked_output('timeline', json.dumps(dict(timeline_events=[event])), task=task, get_db=db)
        self.assertTrue(result['timeline_events'][0]['requires_review'])
        self.assertFalse(result['timeline_events'][0]['numeric_supported'])
        self.assertIn('数字', result['timeline_events'][0]['verification_note'])

    def test_fact_support_respects_qualified_sources_and_independent_evidence(self):
        def check(claim, passages, status='supported'):
            sources = [{'id': str(i), 'text': text, 'path': f'{i}.pdf', 'sha256': 'h',
                        'locator': '第 1 页', 'chunk_index': 0} for i, (text, _) in enumerate(passages)]
            evidence = [{'source_id': str(i), 'quote': quote} for i, (_, quote) in enumerate(passages)]
            return validate_classification({'id': '1', 'claim': claim}, {
                'status': status, 'statement_type': 'fact', 'reason': '模型原判断', 'evidence': evidence,
            }, sources)

        allegation = ('原告诉称，甲已支付货款。', '甲已支付货款')
        finding = ('本院查明，甲已支付货款。', '本院查明，甲已支付货款')
        claim = '法院查明甲已支付货款。'
        signature = '通知书落款日期为2024年3月1日。'
        for assertion, quote in ((claim, allegation), ('通知书已于2024年3月1日送达。', (signature, signature))):
            with self.subTest(assertion=assertion):
                row = check(assertion, [quote])
                self.assertEqual(row['status'], 'inference')
                self.assertTrue(row['reason'])
                self.assertNotIn('模型原判断', row['reason'])
                self.assertEqual(row['evidence'][0]['quote'], quote[1])
        self.assertEqual(check(claim, [allegation, finding])['status'], 'supported')
        self.assertEqual(check('原告诉称甲已支付货款。', [allegation])['status'], 'supported')
        self.assertEqual(check(signature, [(signature, signature)])['status'], 'supported')
        self.assertEqual(check('甲未支付货款。', [finding], 'contradicted')['status'], 'contradicted')

    def test_fact_review_preserves_quote_when_evidence_only_shows_a_promise(self):
        source = '合同约定甲应支付货款。'
        (self.root / '合同.txt').write_text(source)
        job = self.done(self.create({'kind': 'fact_check', 'paths': ['合同.txt'],
                                     'draft': '甲已支付货款。合同约定甲应支付货款。'}).json())
        self.assertEqual(job['status'], 'completed', job)
        row, agreement = job['results']
        self.assertEqual(agreement['status'], 'supported')
        self.assertEqual(row['status'], 'inference')
        self.assertEqual(row['review_status'], 'pending')
        self.assertEqual(row['evidence'][0]['quote'], source)
        self.assertNotIn('匿名测试结果', row['reason'])
        prefix = f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        saved = self.client.put(prefix + '/review', json={'revision': job['revision'], 'reviews': [
            {'id': row['id'], 'status': 'amended', 'note': '待补付款凭证'},
            {'id': agreement['id'], 'status': 'confirmed', 'note': ''},
        ]})
        self.assertEqual(saved.status_code, 200, saved.text)
        reviewed = saved.json()
        self.assertEqual(reviewed['results'][0]['status'], 'inference')
        report = next(item for item in reviewed['artifacts'] if item['name'] == '事实核对报告.md')
        content = (self.service.directory(self.root, job['id']) / report['path']).read_text()
        for expected in ('推断／待核', source, row['reason'], '待补付款凭证'):
            self.assertIn(expected, content)

    def test_review_export_does_not_block_async_service_requests(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch
        @self.app.get('/audit-ping')
        async def ping():return {'ok':True}
        job=self.fact()
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        entered,released,responded=Event(),Event(),Event()
        original=self.service.fact_artifacts
        def slow(job,folder):
            entered.set();released.wait(3);original(job,folder)
        def request_ping():
            response=self.client.get('/audit-ping');responded.set();return response
        with patch.object(self.service,'fact_artifacts',side_effect=slow),ThreadPoolExecutor(max_workers=2) as workers:
            saving=workers.submit(self.client.put,prefix+'/review',json={'revision':1,'reviews':[{'id':row['id'],'status':'confirmed','note':''} for row in job['results']]})
            try:
                self.assertTrue(entered.wait(2))
                health=workers.submit(request_ping)
                self.assertTrue(responded.wait(1),'导出阻塞了事件循环')
            finally:released.set()
            self.assertEqual(saving.result(timeout=3).status_code,200)
            self.assertEqual(health.result(timeout=3).status_code,200)

    def test_review_rejects_structured_status_without_publishing(self):
        job=self.done(self.create({'kind':'fact_check','paths':['合同.txt'],'draft':'价款10000元。'}).json())
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        response=self.client.put(prefix+'/review',json={'revision':1,'reviews':[{'id':row['id'],'status':{},'note':''} for row in job['results']]})
        self.assertEqual(response.status_code,422)
        self.assertEqual(self.client.get(prefix).json()['revision'],1)

    def test_fact_and_plan_export_rechecks_originals_before_publication(self):
        from unittest.mock import patch
        for kind,route,writer in [('fact_check','review','fact_artifacts'),('evidence_plan','plan','plan_artifacts')]:
            with self.subTest(kind=kind):
                pdf(self.root/'审查.pdf')
                job=self.done(self.create({'kind':kind,'paths':['审查.pdf'],'draft':'价款10000元。'}).json())
                self.assertEqual(job['status'],'completed')
                prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
                body={'revision':1}
                if kind=='fact_check':body['reviews']=[{'id':row['id'],'status':'confirmed','note':''} for row in job['results']]
                else:body['entries']=job['plan_entries']
                original=getattr(self.service,writer)
                def changed(job,folder):
                    original(job,folder)
                    (self.root/'审查.pdf').write_text('导出中原件改变')
                with patch.object(self.service,writer,side_effect=changed):
                    response=self.client.put(prefix+'/'+route,json=body)
                self.assertEqual(response.status_code,409,response.text)
                saved=self.client.get(prefix).json()
                self.assertEqual(saved['revision'],1)
                self.assertEqual(len(saved['versions']),1)
                self.assertFalse(any(p.name.startswith('v2-') for p in self.service.directory(self.root,job['id']).iterdir()))

    def test_material_change_blocks_reference_review_and_resume(self):
        job=self.fact();(self.root/'合同.txt').write_text('新的材料')
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        self.assertEqual(self.client.get(prefix+'/source?source_id=1').status_code,409)
        response=self.client.put(prefix+'/review',json={'revision':1,'reviews':[{'id':row['id'],'status':'confirmed','note':''} for row in job['results']]})
        self.assertEqual(response.status_code,409)

    def test_evidence_order_page_mapping_sources_and_unique_outputs(self):
        pdf(self.root/'a.pdf',2);pdf(self.root/'b.pdf',1,90)
        before={name:(self.root/name).read_bytes() for name in ['a.pdf','b.pdf']}
        body={'kind':'evidence_book','paths':['b.pdf','a.pdf'],'confirmed':True,'entries':[{'path':'b.pdf','title':'第二份先编','purpose':'证明事实B'},{'path':'a.pdf','title':'第一份后编','purpose':'证明事实A'}]}
        jobs=[]
        for _ in range(2):
            response=self.create(body);self.assertEqual(response.status_code,200,response.text);jobs.append(self.done(response.json()))
        for job in jobs:
            self.assertEqual(job['status'],'completed',job)
            self.assertEqual([(m['start'],m['end']) for m in job['mapping']],[(1,1),(2,3)])
            directory=self.root/'stella办案工作成果'/'过程文件'/job['id']
            artifact=next(a for a in job['artifacts'] if a['name']=='证据册.pdf')
            with fitz.open(directory/artifact['path']) as doc:
                self.assertEqual(len(doc),3);self.assertEqual(len(doc.get_toc()),2)
                self.assertIn('Stella',doc[0].get_text());self.assertIn('Anonymous',doc[0].get_text())
            workbook=load_workbook(directory/next(a for a in job['artifacts'] if a['name']=='证据目录.xlsx')['path'])
            self.assertEqual(workbook.active.cell(2,5).value,1);self.assertEqual(workbook.active.cell(3,6).value,3);workbook.close()
        self.assertNotEqual(jobs[0]['id'],jobs[1]['id'])
        for name,value in before.items():self.assertEqual((self.root/name).read_bytes(),value)

    def test_validation_traversal_symlinks_empty_and_unconfirmed(self):
        for path in ['../outside.txt','/tmp/file','#Stella办案成果/a']:
            self.assertGreaterEqual(self.create({'kind':'fact_check','paths':[path],'draft':'事实。'}).status_code,400)
        (self.root/'alias.txt').symlink_to(self.root/'合同.txt')
        self.assertEqual(self.create({'kind':'fact_check','paths':['alias.txt'],'draft':'事实。'}).status_code,409)
        pdf(self.root/'a.pdf')
        self.assertEqual(self.create({'kind':'evidence_book','paths':['a.pdf'],'entries':[]}).status_code,422)
        self.assertEqual(self.create({'kind':'fact_check','paths':['合同.txt'],'draft':''}).status_code,422)

    def test_model_missing_claim_fails_without_publishing(self):
        async def broken(*args):return '{"results":[]}', '', 'fixture'
        self.service.call_ai=broken
        job=self.fact();self.assertEqual(job['status'],'failed');self.assertFalse(job['artifacts'])

    def test_stop_and_resume_checkpoint_and_restart(self):
        started=thread_event=__import__('threading').Event()
        async def slow(model,messages):
            started.set();await asyncio.sleep(100)
        self.service.call_ai=slow
        response=self.create({'kind':'fact_check','paths':['合同.txt'],'draft':'价款10000元。'})
        job=response.json();self.assertTrue(started.wait(2))
        prefix=f'/api/case-workflows/cases/1/tasks/{job["id"]}'
        result=self.client.post(prefix+'/cancel');self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['status'],'cancelled')
        async def good(model,messages):
            data=json.loads(messages[-1]['content']);return json.dumps({'results':[{'id':c['id'],'status':'not_found','reason':'未找到','evidence':[]} for c in data['claims']]}),'','fixture'
        self.service.call_ai=good
        self.assertEqual(self.client.post(prefix+'/resume').status_code,200)
        self.assertEqual(self.done(job)['status'],'completed')
        root,record=self.service.load(1,job['id']);record['status']='running';self.service.save(root,record)
        self.assertEqual(self.client.get(prefix).json()['status'],'interrupted')

    def test_formula_text_is_not_executable_in_workbook(self):
        job=self.done(self.create({'kind':'fact_check','paths':['合同.txt'],'draft':'=HYPERLINK("bad","x")'}).json())
        artifact=next(a for a in job['artifacts'] if a['name'].endswith('.xlsx'))
        wb=load_workbook(self.root/'stella办案工作成果'/'过程文件'/job['id']/artifact['path']);self.assertEqual(wb.active.cell(2,2).data_type,'s');wb.close()

    def test_pdf_analysis_body_excludes_mastheads_and_keeps_original_pages(self):
        path = self.root / 'anonymous-letter.pdf'
        with fitz.open() as document:
            for number in (1, 2, 3):
                page = document.new_page()
                page.insert_text((60, 36), '示 例 律 师 事 务 所', fontname='china-s')
                page.insert_text((60, 62), 'EXAMPLE LAW OFFICES')
                page.insert_text((60, 160), '价款为10000元，尚未支付。', fontname='china-s')
                page.insert_text((60, 200), '双方应依约履行合同。', fontname='china-s')
                page.insert_text((290, 815), str(number))
            document.save(path)
        original = path.read_bytes()
        parsed = asyncio.run(self.service.parse(path, False))
        self.assertNotIn('LAW OFFICES', parsed['content'])
        self.assertNotIn('律 师', parsed['content'])
        self.assertEqual(parsed['content'].count('尚未支付'), 3)
        self.assertEqual(parsed['content'].count('双方应依约履行合同'), 3)
        self.assertIn('【第 3 页】', parsed['content'])
        self.assertEqual(len(parsed['layout_exclusions']), 9)
        self.assertEqual(path.read_bytes(), original)

    def test_old_pinned_parse_cache_is_not_rewritten_by_body_filter(self):
        from backend.case_workflows import digest
        job = self.fact()
        directory = self.service.directory(self.root, job['id'])
        cache = directory / 'parsed-sources.json'
        old = json.loads(cache.read_text())
        old.pop('layout_exclusions', None)
        old['sources'][0]['text'] = '示例旧页眉\n' + old['sources'][0]['text']
        cache.write_text(json.dumps(old, ensure_ascii=False))
        job['parsed_sha256'] = digest(cache)
        pinned = cache.read_bytes()
        with patch.object(self.service, 'parse', side_effect=AssertionError('must use pinned cache')):
            sources = asyncio.run(self.service.read_sources(self.root, job))
        self.assertTrue(sources[0]['text'].startswith('示例旧页眉'))
        self.assertEqual(cache.read_bytes(), pinned)

    def test_fact_draft_cannot_be_its_own_source(self):
        (self.root / '文书').mkdir()
        (self.root / '文书' / '合同.txt').write_bytes((self.root / '合同.txt').read_bytes())
        draft = '文书/合同.txt'
        for paths in ([draft], ['合同.txt', r'文书\合同.txt']):
            with self.subTest(paths=paths):
                response = self.create(dict(kind='fact_check', paths=paths, draft_path=draft))
                self.assertEqual(response.status_code, 422)
                self.assertIn('待核对文书不能同时作为对照材料', response.json()['detail'])
                self.assertEqual(self.service.task_records(self.root), [])
        # Same name and contents in a different folder are not a path collision.
        response = self.create(dict(kind='fact_check', paths=['合同.txt'], draft_path=draft))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.done(response.json())['status'], 'completed')

    def test_draft_file_is_parsed(self):
        (self.root/'草稿.txt').write_text('价款10000元。')
        response=self.create({'kind':'fact_check','paths':['合同.txt'],'draft_path':'草稿.txt'})
        self.assertEqual(response.status_code,200,response.text)
        job=self.done(response.json());self.assertEqual(job['status'],'completed');self.assertEqual(len(job['claims']),1)

    def test_evidence_conversion_failure_never_publishes(self):
        (self.root/'invalid.docx').write_bytes(b'not-a-word-file')
        body={'kind':'evidence_book','paths':['invalid.docx'],'confirmed':True,'entries':[{'path':'invalid.docx','title':'匿名文书','purpose':'核验转换失败'}]}
        with patch('backend.case_workflows._convert_word',side_effect=RuntimeError('failed')):
            job=self.done(self.create(body).json())
        self.assertEqual(job['status'],'failed');self.assertEqual(job['artifacts'],[])
        self.assertEqual((self.root/'invalid.docx').read_bytes(),b'not-a-word-file')

    def test_entry_cannot_override_source_identity_and_review_requires_note(self):
        pdf(self.root/'a.pdf')
        body={'kind':'evidence_book','paths':['a.pdf'],'confirmed':True,'entries':[{'path':'a.pdf','title':'=Danger','purpose':'目的','sha256':'forged','start':999}]}
        job=self.done(self.create(body).json())
        self.assertNotEqual(job['mapping'][0]['sha256'],'forged');self.assertEqual(job['mapping'][0]['start'],1)
        fact=self.fact();prefix=f'/api/case-workflows/cases/1/tasks/{fact["id"]}'
        response=self.client.put(prefix+'/review',json={'revision':1,'reviews':[{'id':r['id'],'status':'rejected','note':''} for r in fact['results']]})
        self.assertEqual(response.status_code,422)

    def test_rotation_and_crop_preserve_visible_source_pixels(self):
        from PIL import Image, ImageChops
        from backend.pdf_assembly import numbered_copy
        for rotation in [0,90,180,270]:
            for cropped in [False,True]:
                with fitz.open() as source:
                    page=source.new_page();page.insert_text((60,80),'Anonymous orientation')
                    if cropped:page.set_cropbox(fitz.Rect(20,20,550,780))
                    page.set_rotation(rotation)
                    result=numbered_copy(source)
                    try:
                        a=page.get_pixmap();b=result[0].get_pixmap()
                        before=Image.frombytes('RGB',[a.width,a.height],a.samples)
                        after=Image.frombytes('RGB',[b.width,b.height],b.samples).crop((0,0,a.width,a.height))
                        self.assertIsNone(ImageChops.difference(before,after).getbbox())
                        self.assertEqual(page.rotation,rotation)
                    finally:result.close()

    def test_spreadsheet_coordinates_and_missing_formula_cache(self):
        from openpyxl import Workbook
        path=self.root/'表.xlsx';wb=Workbook();ws=wb.active
        ws['A1']='价款';ws['C1']=10000;ws['D1']='=C1*2';wb.save(path)
        parsed=asyncio.run(self.service.parse(path,False))
        self.assertIn('C1: 10000',parsed['content']);self.assertIn('无缓存，未验算',parsed['content'])
        self.assertNotIn('B1:',parsed['content'])

    def test_mixed_pdf_requires_explicit_ocr(self):
        with fitz.open() as document:
            page=document.new_page();page.insert_text((50,80),'Enough readable material in the first page of this anonymous document.')
            document.new_page();document.save(self.root/'mixed.pdf')
        with patch('backend.ai_capabilities.resolve_image_input', new_callable=AsyncMock, return_value=False):
            job=self.done(self.create({'kind':'fact_check','paths':['mixed.pdf'],'draft':'事实。'}).json())
        self.assertEqual(job['status'],'failed');self.assertIn('OCR',job['error']);self.assertFalse(job['artifacts'])

    def test_vision_keeps_native_text_and_blank_pages_without_cloud_ocr(self):
        path = self.root / 'mixed.pdf'
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((50, 80), 'Enough readable native material in this anonymous document.')
            document.new_page()
            document.save(path)
        with patch('backend.ai_capabilities.resolve_image_input', new_callable=AsyncMock, return_value=True), \
                patch.object(self.service, 'parse_file', side_effect=AssertionError('cloud OCR must not run')):
            result = asyncio.run(self.service.parse(path, True, 'deepseek-flash'))
        self.assertFalse(result.get('needs_ocr'))
        self.assertIn('Enough readable native material', result['content'])
        self.assertIn('【第 2 页】', result['content'])

if __name__=='__main__':unittest.main()

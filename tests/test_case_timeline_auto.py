import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from docx import Document

from backend.case_automation import bind_case_folder, ensure_case_automation_schema, save_case_folder_names
from backend.case_timeline_discovery import arbitration_party, discover, side_for
from backend.case_workflows import register_case_workflow_routes
from backend import ask_combined


class AutoTimelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='timeline-auto-fixture-')
        self.root = (Path(self.tmp.name) / 'case').resolve(); self.root.mkdir()
        db = str(Path(self.tmp.name) / 'case.sqlite')
        conn = sqlite3.connect(db)
        conn.execute('CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT)')
        conn.execute("INSERT INTO case_manager_cases VALUES(1,'匿名案件')")
        conn.execute('CREATE TABLE case_manager_parties(case_id INTEGER,name TEXT,role TEXT,party_group TEXT,sort_order INTEGER,id INTEGER)')
        conn.executemany('INSERT INTO case_manager_parties VALUES(?,?,?,?,?,?)',[(1,'甲公司','原告','client',0,1),(1,'乙公司','被告','other',1,2)])
        conn.commit(); conn.close()
        @contextmanager
        def get_db():
            conn=sqlite3.connect(db);conn.row_factory=sqlite3.Row
            try: yield conn
            finally: conn.close()
        ensure_case_automation_schema(get_db)
        bind_case_folder(get_db, 1, str(self.root), self.root, self.root.stat())
        async def ai(model, messages):
            data=json.loads(messages[-1]['content'])
            if 'events' in data:
                return json.dumps({'conflicts':[]}), '', model
            return json.dumps({'events':[{'source_id':row['id'],'date_text':'2026年1月1日','actors':'甲公司','description':'双方发生事项','topic':'付款','category':'履行付款','quote':row['text'].strip()} for row in data['sources']]}), '', model
        self.app=FastAPI()
        self.service=register_case_workflow_routes(self.app,get_db,Path(__file__).resolve().parents[1]/'frontend',parse_file=lambda path,consent:{'content':path.read_text()},call_ai=ai,require_action=lambda request:None)
        async def fake_parse(path, consent, model='', *, prewarm_citations=False):
            return {'content':'【第 1 页】\n2026年1月1日甲公司付款。'}
        self.service.parse = fake_parse
        self.client=TestClient(self.app).__enter__()
    def tearDown(self):
        self.client.__exit__(None,None,None);self.tmp.cleanup()
    def done(self, job):
        for _ in range(300):
            row=self.client.get(f'/api/case-workflows/cases/1/tasks/{job["id"]}').json()
            if row['status'] not in ('queued','running'): return row
            time.sleep(.02)
        self.fail('task did not finish')
    def test_discovery_and_idempotent_auto_creation(self):
        (self.root/'原告方材料').mkdir();(self.root/'被告方材料').mkdir()
        for folder,name in [('原告方材料','民事起诉状.docx'),('被告方材料','民事答辩状.docx')]:
            document=Document();document.add_paragraph('2026年1月1日甲公司付款。');document.save(self.root/folder/name)
        (self.root/'被告方材料'/'证据清单.docx').write_bytes(b'fixture')
        (self.root/'#Stella办案成果').mkdir();(self.root/'#Stella办案成果'/'起诉状.docx').write_bytes(b'not input')
        scan=discover(self.root,[{'name':'甲公司','role':'原告'},{'name':'乙公司','role':'被告'}])
        self.assertEqual({x['party'] for x in scan['candidates']},{'原告方','被告方'})
        self.assertEqual(len(scan['candidates']),2)
        response=self.client.post('/api/case-workflows/cases/1/timeline-auto',json={})
        self.assertEqual(response.status_code,200,response.text); self.assertTrue(response.json()['created'])
        self.assertEqual(response.json()['party_sides'], {'原告方':'client','被告方':'other'})
        job=self.done(response.json()['job']);self.assertEqual(job['status'],'completed',job)
        self.assertEqual({row['party'] for row in job['timeline_events']},{'原告方','被告方'})
        second=self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}).json()
        self.assertFalse(second['created']);self.assertEqual(second['job']['id'],job['id'])
        self.assertEqual(len(self.service.list(1)['items']),1)
    def test_rename_timeline_changes_only_name_and_rejects_stale_edits(self):
        case = '/api/case-workflows/cases/1'
        (self.root/'原告起诉状.pdf').write_bytes(b'fixture')
        job = self.done(self.client.post(case+'/timeline-auto', json={}).json()['job'])
        self.assertEqual(job['status'], 'completed')
        record = self.service.directory(self.root,job['id'])/'task.json'
        original = json.loads(record.read_text())
        endpoint = case+'/tasks/'+job['id']+'/timeline-name'
        for name in (' ', 'x'*81, '甲\n乙', 1):
            self.assertEqual(self.client.put(endpoint, json={'name':name}).status_code, 422)
        self.assertEqual(self.client.put(endpoint.replace('/cases/1/', '/cases/2/'), json={'name':'其他'}).status_code, 404)
        self.assertEqual(self.client.put(endpoint, json={'name':'  第一版  '}).status_code, 200)
        self.assertEqual(self.client.put(endpoint, json={'name':'冲突'}).status_code, 409)
        self.assertEqual(self.client.put(endpoint, json={'name':'庭审版','previous_name':'第一版'}).status_code, 200)
        self.assertEqual(json.loads(record.read_text()),dict(original,timeline_name='庭审版'))
        self.assertEqual(self.client.get(case+'/tasks').json()['items'][0]['timeline_name'],'庭审版')
        self.assertEqual(self.client.get(case+'/timeline-context').json()['job']['timeline_name'],'庭审版')

    def test_simultaneous_auto_requests_start_only_one_task(self):
        from concurrent.futures import ThreadPoolExecutor
        (self.root/'原告起诉状.docx').write_text('fixture')
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(lambda _:self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}), range(2)))
        self.assertTrue(all(response.status_code==200 for response in responses))
        self.assertEqual(len({response.json()['job']['id'] for response in responses}),1)
        self.assertEqual(sum(bool(response.json()['created']) for response in responses),1)

    def test_initial_pdf_selection_waits_for_confirmation_and_preserves_exclusions(self):
        names=['原告起诉状.pdf','被告答辩状.docx','二审上诉状.docx','二审答辩状.docx']
        for name in names:
            (self.root/name).write_text('匿名材料')
        (self.root/'合同.txt').write_text('补充证据')
        endpoint='/api/case-workflows/cases/1/timeline-auto'
        first=self.client.post(endpoint,json={}).json()
        self.assertTrue(first['confirmation_required'])
        self.assertFalse(first['created']);self.assertIsNone(first['job'])
        self.assertEqual({row['path'] for row in first['scan']['candidates']},set(names))
        self.assertIn('合同.txt',{row['path'] for row in first['scan']['evidence']})
        self.assertFalse((self.root/'#Stella办案成果').exists())
        again=self.client.post(endpoint,json={}).json()
        self.assertTrue(again['confirmation_required']);self.assertIsNone(again['job'])
        selected=[name for name in names if name!='二审答辩状.docx']+['合同.txt']
        response=self.client.post(endpoint,json={'confirm_selection':True,'confirmation_token':first['confirmation_token'],'paths':selected})
        self.assertEqual(response.status_code,200,response.text)
        first_job=self.done(response.json()['job'])
        self.assertEqual(first_job['status'],'completed',first_job)
        self.assertEqual({row['path'] for row in first_job['sources']},set(selected))
        self.assertEqual(first_job['auto_discovery']['excluded_paths'],['二审答辩状.docx'])
        self.assertFalse(self.client.post(endpoint,json={}).json()['created'])
        (self.root/'新增答辩状.docx').write_text('新文书')
        child=self.done(self.client.post(endpoint,json={}).json()['job'])
        self.assertEqual(child['status'],'completed',child)
        self.assertEqual(child['auto_discovery']['excluded_paths'],['二审答辩状.docx'])
        self.assertNotIn('二审答辩状.docx',{row['path'] for row in child['sources']})
        self.assertFalse(self.client.post(endpoint,json={}).json()['created'])
        manual=self.client.post('/api/case-workflows/cases/1/tasks',json={
            'kind':'timeline','paths':['二审答辩状.docx'],
            'parent_timeline_id':child['id'],'parent_revision':child['revision']})
        self.assertEqual(manual.status_code,200,manual.text)
        manual_job=self.done(manual.json())
        self.assertIn('二审答辩状.docx',{row['path'] for row in manual_job['sources']})
        self.assertFalse(self.client.post(endpoint,json={}).json()['created'])
        regenerated=self.client.post('/api/case-workflows/cases/1/tasks',json={
            'kind':'timeline','paths':['原告起诉状.pdf','合同.txt'],
            'regenerate_from_timeline_id':manual_job['id']})
        self.assertEqual(regenerated.status_code,200,regenerated.text)
        new_job=self.done(regenerated.json())
        self.assertEqual({row['path'] for row in new_job['sources']},{'原告起诉状.pdf','合同.txt'})
        self.assertFalse(self.client.post(endpoint,json={}).json()['created'])

    def test_failed_timeline_cancel_and_reselect_preserve_history_and_exclusions(self):
        case = '/api/case-workflows/cases/1'
        tasks = case + '/tasks'
        good, bad = '起诉状.docx', '答辩状.docx'
        for name in (good, bad):
            (self.root / name).write_text('匿名材料')
        with patch.object(self.service, 'parse', side_effect=HTTPException(422, 'Word包含未确认修订')):
            failed = self.done(self.client.post(case + '/timeline-auto', json={}).json()['job'])
        self.assertEqual(failed['status'], 'failed')
        prefix = tasks + '/' + failed['id']
        stopped = self.client.post(prefix + '/cancel').json()
        self.assertEqual(stopped['status'], 'cancelled')
        self.assertEqual(stopped['error'], failed['error'])
        self.assertEqual(self.client.post(prefix + '/cancel').json()['steps'], stopped['steps'])
        self.assertFalse(self.client.post(case + '/timeline-auto', json={}).json()['created'])
        body = {'kind':'timeline', 'paths':[good], 'reselect_timeline_id':failed['id']}
        recovered = self.done(self.client.post(tasks, json=body).json())
        self.assertEqual(recovered['status'], 'completed')
        self.assertNotEqual(recovered['id'], failed['id'])
        self.assertEqual(recovered['auto_discovery']['excluded_paths'], [bad])
        self.assertFalse(self.client.post(case + '/timeline-auto', json={}).json()['created'])
        self.assertEqual(self.client.get(prefix).json(), stopped)
        self.assertEqual(self.client.post(tasks + '/' + recovered['id'] + '/cancel').json()['status'], 'completed')
        body['reselect_timeline_id'] = recovered['id']
        self.assertEqual(self.client.post(tasks, json=body).status_code, 409)

    def test_failed_append_reselect_keeps_parent_review_and_skips_removed_input(self):
        case = '/api/case-workflows/cases/1'
        (self.root/'起诉状.docx').write_text('匿名原件')
        parent = self.done(self.client.post(case+'/timeline-auto', json={}).json()['job'])
        event_id = parent['timeline_events'][0]['id']
        review = {'id':event_id, 'status':'excluded', 'note':'已核对并移出'}
        saved = self.client.put(case+'/tasks/'+parent['id']+'/timeline',
                                json={'revision':1, 'events':[review]}).json()
        (self.root/'答辩状.docx').write_text('匿名修订稿')
        with patch.object(self.service, 'parse', side_effect=HTTPException(422, 'Word包含未确认修订')):
            failed = self.done(self.client.post(case+'/timeline-auto', json={}).json()['job'])
        self.assertEqual(failed['status'], 'failed')
        (self.root/'清洁稿.txt').write_text('匿名清洁稿')
        body = {'kind':'timeline', 'paths':['清洁稿.txt'], 'reselect_timeline_id':failed['id']}
        result = self.done(self.client.post(case+'/tasks', json=body).json())
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['parent_revision'], saved['revision'])
        self.assertEqual(result['inherited_paths'], ['起诉状.docx'])
        self.assertEqual(next(e for e in result['timeline_events'] if e['id']==event_id)['review_status'], 'excluded')
        self.assertEqual(result['auto_discovery']['excluded_paths'], ['答辩状.docx'])
        self.assertFalse(self.client.post(case+'/timeline-auto', json={}).json()['created'])

    def test_three_pleadings_including_pdf_start_automatically(self):
        endpoint='/api/case-workflows/cases/1/timeline-auto'
        for name in ['起诉状.pdf','答辩状.docx','上诉状.docx']:
            (self.root/name).write_text('匿名材料')
        result=self.client.post(endpoint,json={}).json()
        self.assertTrue(result['created']);self.assertFalse(result['confirmation_required'])
        self.done(result['job'])

    def test_more_than_three_non_pdf_pleadings_still_start_automatically(self):
        for name in ['起诉状.docx','答辩状.docx','上诉状.docx','反诉状.docx']:
            (self.root/name).write_text('匿名材料')
        result=self.client.post('/api/case-workflows/cases/1/timeline-auto').json()
        self.assertTrue(result['created']);self.assertFalse(result['confirmation_required'])
        self.done(result['job'])

    def test_over_forty_candidates_can_be_narrowed_before_starting(self):
        for index in range(41):
            (self.root/f'{index:02d}起诉状.{"pdf" if index == 0 else "docx"}').write_text('匿名材料')
        endpoint='/api/case-workflows/cases/1/timeline-auto'
        pending=self.client.post(endpoint,json={}).json()
        self.assertTrue(pending['confirmation_required'])
        self.assertEqual(len(pending['scan']['candidates']),41)
        all_paths=[item['path'] for item in pending['scan']['candidates']]
        payload={'confirm_selection':True,'confirmation_token':pending['confirmation_token'],'paths':all_paths}
        self.assertEqual(self.client.post(endpoint,json=payload).status_code,422)
        payload['paths']=all_paths[:2]
        response=self.client.post(endpoint,json=payload)
        self.assertEqual(response.status_code,200,response.text)
        job=self.done(response.json()['job'])
        self.assertEqual({row['path'] for row in job['sources']},set(payload['paths']))
        self.assertFalse(self.client.post(endpoint,json={}).json()['created'])

    def test_confirmation_rejects_changed_inputs_and_invalid_selections(self):
        for name in ['起诉状.pdf','答辩状.docx','上诉状.docx','反诉状.docx']:
            (self.root/name).write_text('匿名材料')
        endpoint='/api/case-workflows/cases/1/timeline-auto'
        pending=self.client.post(endpoint,json={}).json()
        payload={'confirm_selection':True,'confirmation_token':pending['confirmation_token'],'paths':['起诉状.pdf']}
        for paths in ([],['起诉状.pdf','起诉状.pdf'],['../outside.pdf'],['#Stella办案成果/old.pdf']):
            response=self.client.post(endpoint,json={**payload,'paths':paths})
            self.assertIn(response.status_code,(400,404,409,422),response.text)
        (self.root/'答辩状.docx').write_text('已变化的文书')
        response=self.client.post(endpoint,json=payload)
        self.assertEqual(response.status_code,409,response.text)
        self.assertEqual(self.service.list(1)['items'],[])

    def test_confirmation_rejects_rebinding_even_with_identical_names(self):
        names=['起诉状.pdf','答辩状.docx','上诉状.docx','反诉状.docx']
        for name in names:(self.root/name).write_text('匿名材料')
        endpoint='/api/case-workflows/cases/1/timeline-auto'
        pending=self.client.post(endpoint,json={}).json()
        replacement=Path(self.tmp.name)/'replacement';replacement.mkdir()
        for name in names:(replacement/name).write_text('匿名材料')
        with self.service.get_db() as conn:
            conn.execute('UPDATE case_manager_folder_bindings SET real_path=?,inode=?,device_id=? WHERE case_id=1',
                         (str(replacement),replacement.stat().st_ino,replacement.stat().st_dev));conn.commit()
        response=self.client.post(endpoint,json={'confirm_selection':True,'confirmation_token':pending['confirmation_token'],'paths':names})
        self.assertEqual(response.status_code,409,response.text)
        self.assertFalse((replacement/'stella办案工作成果').exists())

    def test_simultaneous_confirmations_create_one_task(self):
        from concurrent.futures import ThreadPoolExecutor
        names=['起诉状.pdf','答辩状.docx','上诉状.docx','反诉状.docx']
        for name in names:(self.root/name).write_text('匿名材料')
        endpoint='/api/case-workflows/cases/1/timeline-auto'
        pending=self.client.post(endpoint,json={}).json()
        body={'confirm_selection':True,'confirmation_token':pending['confirmation_token'],'paths':names[:3]}
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(lambda _:self.client.post(endpoint,json=body),range(2)))
        self.assertTrue(all(response.status_code==200 for response in responses),[r.text for r in responses])
        self.assertEqual(len({response.json()['job']['id'] for response in responses}),1)
        self.assertEqual(sum(bool(response.json()['created']) for response in responses),1)
        self.done(responses[0].json()['job'])
    def test_existing_timeline_automatically_appends_new_pleading(self):
        (self.root/'原告起诉状.docx').write_text('original')
        first=self.done(self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}).json()['job'])
        event=first['timeline_events'][0]
        prefix=f'/api/case-workflows/cases/1/tasks/{first["id"]}'
        reviewed=self.client.put(prefix+'/timeline',json={'revision':first['revision'],'events':[{'id':event['id'],'status':'excluded','note':'用户移出'}]}).json()
        (self.root/'被告答辩状.docx').write_text('new')
        response=self.client.post('/api/case-workflows/cases/1/timeline-auto',json={})
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(response.json()['created'])
        job=self.done(response.json()['job'])
        self.assertEqual(job['status'],'completed',job)
        self.assertEqual(job['parent_revision'],reviewed['revision'])
        self.assertEqual(len(job['timeline_events']),2)
        self.assertEqual(next(row for row in job['timeline_events'] if row['id']==event['id'])['review_status'],'excluded')
        self.assertEqual(len(job['timeline_batches']),1)
        self.assertFalse(self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}).json()['created'])

    def test_auto_timeline_ignores_generated_pleadings_across_output_folder_names(self):
        endpoint = '/api/case-workflows/cases/1/timeline-auto'
        legacy = 'Stella办案成果'
        custom = '匿名成果目录'
        original = self.root / '原告起诉状.docx'
        original.write_text('匿名文书')
        first = self.done(self.client.post(endpoint, json={}).json()['job'])
        self.assertEqual(first['status'], 'completed', first)

        for applied in ('stella办案工作成果', custom):
            with self.subTest(applied=applied):
                save_case_folder_names(self.service.get_db, {'ai_answer': applied})
                self.assertEqual(self.service.output_name(self.root), applied)
                for name in {legacy, '#Stella办案成果', applied}:
                    nested = self.root / name / '生成结果' / '工作副本'
                    nested.mkdir(parents=True, exist_ok=True)
                    (nested / original.name).write_bytes(original.read_bytes())

                with patch.object(self.service, 'call_ai', new_callable=AsyncMock) as ai:
                    response = self.client.post(endpoint, json={})
                    self.assertEqual(response.status_code, 200, response.text)
                    result = response.json()
                    self.assertFalse(result['created'])
                    self.assertEqual(result['job']['id'], first['id'])
                    self.assertEqual([row['path'] for row in result['scan']['candidates']], [original.name])
                    self.assertEqual([row['id'] for row in self.service.list(1)['items']], [first['id']])
                    ai.assert_not_awaited()

    def test_passive_timeline_context_does_not_discover_or_start_work(self):
        case_url = '/api/case-workflows/cases/1'
        original = Document()
        original.add_paragraph('2026年1月1日甲公司付款。')
        original.save(self.root / '原告起诉状.docx')
        with patch('backend.case_timeline_discovery.discover') as discover_cases:
            with patch.object(self.service, 'call_ai', new_callable=AsyncMock) as ai:
                empty = self.client.get(case_url + '/timeline-context')
                self.assertEqual(empty.status_code, 200, empty.text)
                self.assertIsNone(empty.json()['job'])
                self.assertEqual(self.service.list(1)['items'], [])
                discover_cases.assert_not_called()
                ai.assert_not_awaited()

        first = self.done(self.client.post(case_url + '/timeline-auto', json={}).json()['job'])
        self.assertEqual(first['status'], 'completed', first)
        (self.root / '被告答辩状.docx').write_text('新文书')
        with patch('backend.case_timeline_discovery.discover') as discover_cases:
            with patch.object(self.service, 'call_ai', new_callable=AsyncMock) as ai:
                for _ in range(2):
                    response = self.client.get(case_url + '/timeline-context')
                    self.assertEqual(response.status_code, 200, response.text)
                    context = response.json()
                    self.assertEqual(context['job'], first)
                    self.assertEqual(context['party_sides'], {'原告方':'client', '被告方':'other'})
                    self.assertEqual(context['party_subjects']['原告方'], '甲公司')
                    self.assertEqual(context['word_locations'], {first['timeline_events'][0]['id']: 'Word 第1段'})
                self.assertEqual([job['id'] for job in self.service.list(1)['items']], [first['id']])
                discover_cases.assert_not_called()
                ai.assert_not_awaited()

    def test_timeline_context_can_open_specific_history_for_its_case_only(self):
        case_url = '/api/case-workflows/cases/1'
        (self.root / '原告起诉状.docx').write_text('原文书')
        first = self.done(self.client.post(case_url + '/timeline-auto', json={}).json()['job'])
        (self.root / '被告答辩状.docx').write_text('新文书')
        latest = self.done(self.client.post(case_url + '/timeline-auto', json={}).json()['job'])
        self.assertEqual(latest['status'], 'completed', latest)
        self.assertNotEqual(latest['id'], first['id'])

        context_url = case_url + '/timeline-context'
        self.assertEqual(self.client.get(context_url).json()['job']['id'], latest['id'])
        history = self.client.get(context_url, params={'job_id': first['id']})
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()['job'], first)
        self.assertEqual(self.client.get(context_url, params={'job_id': '0' * 32}).status_code, 404)

        other_root = self.root.parent / 'other-case'
        other_root.mkdir()
        with self.service.get_db() as conn:
            conn.execute("INSERT INTO case_manager_cases VALUES(2,'另一个匿名案件')")
            conn.commit()
        bind_case_folder(self.service.get_db, 2, str(other_root), other_root, other_root.stat())
        wrong_case = self.client.get('/api/case-workflows/cases/2/timeline-context', params={'job_id': first['id']})
        self.assertEqual(wrong_case.status_code, 404, wrong_case.text)

    def test_no_pleadings_offers_evidence_without_starting_ai(self):
        (self.root/'合同.txt').write_text('证据材料')
        result=self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}).json()
        self.assertIsNone(result['job']);self.assertEqual(result['scan']['evidence'][0]['path'],'合同.txt')
        self.assertEqual(self.service.list(1)['items'],[])
    def test_client_side_comes_from_party_group_and_ambiguous_roles_stay_unknown(self):
        with self.service.get_db() as conn:
            conn.execute("UPDATE case_manager_parties SET party_group=CASE WHEN role='被告' THEN 'client' ELSE 'other' END")
            conn.commit()
        result=self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}).json()
        self.assertEqual(result['party_sides'], {'原告方':'other','被告方':'client'})
        with self.service.get_db() as conn:
            conn.execute("INSERT INTO case_manager_parties VALUES(1,'丙','原告','client',2,3)")
            conn.commit()
        result=self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}).json()
        self.assertNotIn('原告方', result['party_sides'])
    def test_discovery_checks_headings_and_skips_large_pdf(self):
        generic=Document();generic.add_paragraph('民 事 起 诉 状');generic.save(self.root/'文书一.docx')
        exhibit=Document();exhibit.add_paragraph('这是一份证据材料，收到民事起诉状之后对方通知我。');exhibit.save(self.root/'材料.docx')
        with (self.root/'很大的起诉状.pdf').open('wb') as large: large.truncate(13*1024*1024)
        scan=discover(self.root)
        self.assertEqual([row['path'] for row in scan['candidates']],['文书一.docx'])
        self.assertEqual(scan['skipped_large'],1)
        self.assertIn('材料.docx',[item['path'] for item in scan['evidence']])
    def test_whole_case_selection_avoids_reingesting_generated_outputs(self):
        from backend.case_files import _expand_ai_paths
        (self.root/'原件.txt').write_text('原件')
        (self.root/'#Stella办案成果').mkdir();(self.root/'#Stella办案成果'/'生成.docx').write_text('生成结果')
        self.assertEqual(_expand_ai_paths(self.root,['__CASE_ROOT__']),['原件.txt'])
    def test_incremental_job_preserves_user_exclusions_and_only_extracts_new_material(self):
        (self.root/'原告起诉状.docx').write_text('old')
        first=self.done(self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}).json()['job'])
        old=first['timeline_events'][0]
        prefix=f'/api/case-workflows/cases/1/tasks/{first["id"]}'
        update={'id':old['id'],'status':'excluded','note':'用户移出'}
        reviewed=self.client.put(prefix+'/timeline',json={'revision':1,'events':[update]}).json()
        (self.root/'新增证据.txt').write_text('new')
        created=self.client.post('/api/case-workflows/cases/1/tasks',json={'kind':'timeline','paths':['新增证据.txt'],'parent_timeline_id':first['id'],'parent_revision':reviewed['revision']})
        self.assertEqual(created.status_code,200,created.text)
        job=self.done(created.json());self.assertEqual(job['status'],'completed',job)
        self.assertEqual(len(job['timeline_events']),2)
        self.assertEqual(next(row for row in job['timeline_events'] if row['id']==old['id'])['review_status'],'excluded')
        self.assertEqual(job['timeline_coverage']['processed_chunks'],2)
        self.assertEqual(len(job['timeline_batches']),1)
        self.assertEqual(self.client.post('/api/case-workflows/cases/1/tasks',json={'kind':'timeline','paths':['新增证据.txt'],'parent_timeline_id':first['id'],'parent_revision':1}).status_code,409)
    def test_arbitration_identity_requires_a_matching_filing_party(self):
        parties = self.service.parties(1)
        text = '申请人：甲公司，地址略。被申请人：乙公司。'
        self.assertEqual(arbitration_party('仲裁申请书', text, parties), '我方')
        self.assertEqual(arbitration_party('仲裁答辩', text, parties), '对方')
        for ambiguous in ('被申请人：甲公司', '被 申请人：甲公司', '申请人：甲公司分公司',
                          '申请人：甲公司，申请人：乙公司', '乙公司提出申请'):
            self.assertIsNone(arbitration_party('仲裁申请书', ambiguous, parties))
        parties.append({'name':'甲公司', 'party_group':'other'})
        self.assertIsNone(arbitration_party('仲裁申请书', text, parties))
        self.assertEqual(side_for('被申请人材料/仲裁答辩.pdf'), '被申请人')

    def test_scanned_arbitration_and_file_level_correction(self):
        path = '仲裁申请书_仲裁委.pdf'
        (self.root/path).write_text('scan')
        self.service.parse = AsyncMock(return_value={
            'content':'【第 1 页】\n申请人：甲公司\n日期：2026年1月1日。被申请人：乙公司。\n【第 2 页】\n2026年1月1日开庭。',
            'visual_pages':[1,2]})
        prefix = '/api/case-workflows/cases/1'
        job = self.done(self.client.post(prefix+'/timeline-auto',json={}).json()['job'])
        self.assertEqual(job['status'], 'completed', job)
        self.assertEqual(len(job['timeline_events']), 2)
        self.assertEqual(job['sources'][0]['party'], '我方')
        self.assertTrue(all(row['party']=='我方' and row['requires_review'] for row in job['timeline_events']))
        # A legacy task stored only the unclassified source and literal quotes.
        record = self.service.directory(self.root, job['id'])/'task.json'
        old = json.loads(record.read_text())
        old['sources'][0].pop('party_basis')
        old['sources'][0]['party'] = '待确认'
        for row in old['timeline_events']:
            row['party'] = row['evidence'][0]['party'] = '待确认'
        record.write_text(json.dumps(old))
        endpoint = prefix+'/tasks/'+job['id']
        self.assertEqual(self.client.get(prefix+'/timeline-context').json()['job']['sources'][0]['party'], '我方')
        self.assertEqual(json.loads(record.read_text()),old)
        def update(revision, changes):
            return self.client.put(endpoint+'/timeline',json={'revision':revision, 'source_parties':changes})
        for invalid in ({'未选材料':'对方'}, {path:'无效'}, {path:[]}, {}):
            self.assertEqual(update(1,invalid).status_code,422)
        for revision, party in enumerate(('对方','待确认','我方'),1):
            response = update(revision,{path:party})
            self.assertEqual(response.status_code,200,response.text)
            saved = self.client.get(endpoint).json()
            self.assertEqual(saved['sources'][0]['party'], party)
            fragments = self.client.get(endpoint+'/timeline-fragments').json()['items']
            self.assertEqual({fragment['party'] for fragment in fragments}, {party})
            self.assertEqual(saved['revision'], revision+1)
            for row, prior in zip(saved['timeline_events'],job['timeline_events']):
                self.assertEqual(row['party'],party)
                self.assertEqual(row['evidence'][0]['party'],party)
                for field in ('id','actors','description','review_status','requires_review','original'):
                    self.assertEqual(row[field],prior[field])
        self.assertEqual(update(1,{path:'对方'}).status_code,409)
        self.service.parse.assert_awaited_once()

    def test_material_party_can_be_corrected_when_adding_to_timeline(self):
        (self.root/'原告起诉状.docx').write_text('old')
        first=self.done(self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}).json()['job'])
        (self.root/'被告方材料').mkdir()
        (self.root/'被告方材料'/'新增证据.txt').write_text('new')
        path='被告方材料/新增证据.txt'
        classification=self.client.post('/api/case-workflows/cases/1/timeline-classify',json={'paths':[path]})
        self.assertEqual(classification.json()['items'][0]['party'],'被告方')
        folder=self.client.post('/api/case-workflows/cases/1/timeline-classify',json={'paths':['被告方材料']})
        self.assertEqual([row['path'] for row in folder.json()['items']],[path])
        unnamed=self.root/'补充材料.docx';document=Document();document.add_paragraph('甲公司提交的补充材料');document.save(unnamed)
        identified=self.client.post('/api/case-workflows/cases/1/timeline-classify',json={'paths':[unnamed.name]})
        self.assertEqual(identified.json()['items'][0]['party'],'原告方')
        created=self.client.post('/api/case-workflows/cases/1/tasks',json={'kind':'timeline','paths':[path],'parent_timeline_id':first['id'],'parent_revision':first['revision'],'source_parties':{path:'原告方'}})
        self.assertEqual(created.status_code,200,created.text)
        job=self.done(created.json()); self.assertEqual(job['status'],'completed',job)
        self.assertEqual(next(row for row in job['timeline_events'] if row['evidence'][0]['path']==path)['party'],'原告方')
        self.assertEqual(next(row for row in job['sources'] if row['path']==path)['party'],'原告方')

    def test_remove_event_and_regenerate_same_material_with_corrected_party(self):
        path = '材料.txt'
        (self.root/path).write_text('fixture')
        endpoint = '/api/case-workflows/cases/1/tasks'
        first = self.done(self.client.post(endpoint, json={'kind':'timeline','paths':[path],
                                                           'source_parties':{path:'被告方'}}).json())
        event = first['timeline_events'][0]
        removed = self.client.put(f'{endpoint}/{first["id"]}/timeline', json={
            'revision':first['revision'], 'events':[{'id':event['id'],'status':'excluded','note':'用户从时间轴移出'}]})
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertEqual(removed.json()['timeline_events'][0]['review_status'], 'excluded')
        created = self.client.post(endpoint, json={'kind':'timeline','paths':[path],
                                                    'source_parties':{path:'原告方'}})
        self.assertEqual(created.status_code, 200, created.text)
        regenerated = self.done(created.json())
        self.assertEqual(regenerated['status'], 'completed', regenerated)
        self.assertEqual(regenerated['timeline_events'][0]['party'], '原告方')
        self.assertEqual(regenerated['timeline_events'][0]['review_status'], 'pending')
        self.assertEqual(self.client.get(f'{endpoint}/{first["id"]}').json()['timeline_events'][0]['review_status'], 'excluded')

        # Editing the historical timeline must not make it the active one again.
        old = self.client.get(f'{endpoint}/{first["id"]}').json()
        restored = self.client.put(f'{endpoint}/{first["id"]}/timeline', json={
            'revision':old['revision'], 'events':[{'id':event['id'],'status':'pending','note':''}]})
        self.assertEqual(restored.status_code,200,restored.text)
        active = self.client.post('/api/case-workflows/cases/1/timeline-auto',json={})
        self.assertEqual(active.status_code,200,active.text)
        self.assertEqual(active.json()['job']['id'],regenerated['id'])
    def test_vision_model_reads_pages_without_cloud_ocr(self):
        import asyncio
        import fitz
        path=self.root/'scan.pdf';pdf=fitz.open();pdf.new_page();pdf.save(path);pdf.close()
        original_service=register_case_workflow_routes(FastAPI(),self.service.get_db,Path(__file__).resolve().parents[1]/'frontend',parse_file=AsyncMock(),call_ai=AsyncMock(),require_action=lambda request:None)
        with patch('backend.ai_capabilities.resolve_image_input',AsyncMock(return_value=True)), \
             patch('backend.file_vision.profile',return_value={'text':'','visual_pages':[0]}), \
             patch('backend.file_vision.read_visual_pages',AsyncMock(return_value=[{'chunk_index':0,'chunk_text':'原页识读'}])):
            parsed=asyncio.run(original_service.parse(path,False,'visual-model'))
        self.assertIn('原页识读',parsed['content']);self.assertEqual(parsed['visual_pages'],[1])
        original_service.parse_file.assert_not_called()

    def test_word_preview_falls_back_to_numbered_paragraphs_without_converter(self):
        path=self.root/'原告起诉状.docx'
        document=Document();document.add_paragraph('2026年1月1日甲公司付款。');document.save(path)
        job=self.done(self.client.post('/api/case-workflows/cases/1/timeline-auto',json={}).json()['job'])
        with patch('backend.case_workflows._convert_word',side_effect=RuntimeError('未安装转换程序')):
            response=self.client.get(f'/api/case-workflows/cases/1/tasks/{job["id"]}/material-preview',params={'path':path.name,'event_id':job['timeline_events'][0]['id']})
        self.assertEqual(response.status_code,200,response.text)
        self.assertIn('第1段',response.text)
        self.assertIn('<mark>2026年1月1日甲公司付款。</mark>',response.text)

    def test_word_preview_locates_a_citation_across_table_cells(self):
        from bs4 import BeautifulSoup
        from backend.file_text import read_docx

        path = self.root/'被告答辩状.docx'
        document = Document()
        document.add_paragraph('匿名答辩材料')
        table = document.add_table(rows=3, cols=3)
        for row, values in zip(table.rows, [
            ('日期', '金额', '用途'),
            ('2026年1月1日', '112550', '购房款 & 尾款'),
            ('2026年1月1日', '１２，５５０', '购房款 & 尾款'),
        ]):
            for cell, value in zip(row.cells, values):
                cell.text = value
        document.add_paragraph('凭证附后')
        document.save(path)
        self.assertEqual(read_docx(path),
                         '匿名答辩材料\n\n日期\t金额\t用途\n\n2026年1月1日\t112550\t购房款 & 尾款'
                         '\n\n2026年1月1日\t１２，５５０\t购房款 & 尾款\n\n凭证附后')
        self.service.parse = AsyncMock(return_value={'content':'2026年1月1日\t12550\t购房款 & 尾款'})
        endpoint = '/api/case-workflows/cases/1'
        job = self.done(self.client.post(endpoint+'/timeline-auto',json={}).json()['job'])
        event = job['timeline_events'][0]
        context = self.client.post(endpoint+'/timeline-auto',json={}).json()
        self.assertEqual(context['word_locations'], {event['id']:'Word 第1表第3行'})
        response = self.client.get(f'{endpoint}/tasks/{job["id"]}/material-preview',
                                   params={'path':path.name,'event_id':event['id']})
        self.assertEqual(response.status_code,200,response.text)
        soup = BeautifulSoup(response.text, 'html.parser')
        self.assertEqual(soup.select_one('#textSummary')['data-location'], 'Word 第1表第3行')
        self.assertEqual([node.text for node in soup.select('tr.match mark')],
                         ['2026年1月1日', '１２，５５０', '购房款 & 尾款'])
        self.assertEqual([node.text for node in soup.select('.text-paper section p')],
                         ['匿名答辩材料', '凭证附后'])
        self.assertEqual(len(soup.select('mark')), 3)

    def test_pdf_citation_highlight_preserves_the_original(self):
        import fitz

        path = self.root/'被告答辩状.pdf'
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((60, 550), 'Receipt 12,550', fontsize=16)
            document.save(path)
        original = path.read_bytes()
        self.service.parse = AsyncMock(return_value={'content':'【第 1 页】\nReceipt 12550'})
        prefix = '/api/case-workflows/cases/1'
        job = self.done(self.client.post(prefix+'/timeline-auto',json={}).json()['job'])
        url = f'{prefix}/tasks/{job["id"]}/material-page'
        plain = self.client.get(url, params={'path':path.name})
        marked = self.client.get(url, params={'path':path.name,'event_id':job['timeline_events'][0]['id']})
        self.assertEqual(marked.status_code,200,marked.text if marked.status_code != 200 else '')
        self.assertGreater(float(marked.headers['x-stella-citation-y']), .5)
        self.assertNotEqual(marked.content, plain.content)
        self.assertEqual(path.read_bytes(), original)

    def test_party_subject_is_saved_through_review_and_can_be_cleared(self):
        path = self.root/'被告答辩状.docx'
        document = Document()
        document.add_paragraph('2026年1月1日收到款项。')
        document.save(path)
        self.service.parse = AsyncMock(return_value={'content':'2026年1月1日收到款项。'})
        prefix = '/api/case-workflows/cases/1'
        result = self.client.post(prefix+'/timeline-auto',json={}).json()
        self.assertEqual(result['party_subjects']['被告方'],'乙公司')
        job = self.done(result['job'])
        event, = job['timeline_events']
        self.assertEqual(event['actors'], '')
        url = f'{prefix}/tasks/{job["id"]}/timeline'

        def review(revision, **changes):
            return self.client.put(url,json={'revision':revision,'events':[{'id':event['id'],'status':'confirmed',**changes}]})

        self.assertEqual(review(job['revision'],actors='甲公司',use_source_actor=True).status_code,409)
        response = review(job['revision'],actors='乙公司',use_source_actor=True)
        self.assertEqual(response.status_code,200,response.text)
        saved = response.json()
        self.assertEqual(saved['timeline_events'][0]['original']['actors'],'')
        self.assertEqual(saved['timeline_events'][0]['actors'],'乙公司')
        unchanged = review(saved['revision']).json()
        self.assertEqual(unchanged['timeline_events'][0]['actors'],'乙公司')
        self.assertEqual(review(unchanged['revision'],actors='',actors_edited=True).status_code,422)
        response = review(unchanged['revision'],actors='',actors_edited=True,status='amended',note='复核后清空主体')
        self.assertEqual(response.status_code,200,response.text)
        cleared = response.json()
        self.assertEqual(cleared['timeline_events'][0]['actors'],'')
        self.assertTrue(cleared['timeline_events'][0]['actors_edited'])
        self.assertEqual(review(cleared['revision'],actors='乙公司',use_source_actor=True).status_code,409)


class CombinedVisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_combined_uses_visual_pages_instead_of_silently_dropping_them(self):
        image={'path':Path('/fixture/scan.pdf'),'name':'scan.pdf','relative_path':'scan.pdf','visual_pages':[0]}
        transcript={'relative_path':'scan.pdf','display_name':'scan.pdf','chunk_index':0,'chunk_text':'2026年1月1日支付价款','locator':'第 1 页（模型视觉识读，待核对）','vision':True}
        with patch('backend.case_files.collect_ai_file_rows',AsyncMock(return_value=([],[image],[]))), \
             patch('backend.file_vision.read_visual_pages',AsyncMock(return_value=[transcript])) as visual:
            found, warnings=await ask_combined.file_evidence('付款', 'visual-model', {'case_id':1}, 12000, lambda:None, None, call_ai=AsyncMock())
        self.assertEqual(len(found),1);self.assertTrue(found[0]['vision'])
        self.assertIn('视觉识读',found[0]['locator']);self.assertTrue(any('核对' in note for note in warnings))
        visual.assert_awaited_once()

    async def test_vision_reader_sends_every_page_to_model_without_ocr(self):
        from backend.file_vision import read_visual_pages
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'scan.pdf';path.write_bytes(b'fixture')
            call=AsyncMock(return_value=('原页识读文字','', 'visual-model'))
            with patch('backend.file_vision.render_page',return_value='data:image/jpeg;base64,fixture'):
                result=await read_visual_pages([{'path':path,'name':'scan.pdf','relative_path':'scan.pdf','visual_pages':[0,2]}], 'visual-model', call)
            self.assertEqual(call.await_count,2)
            self.assertEqual([row['locator'] for row in result],['第 1 页（模型视觉识读，待核对）','第 3 页（模型视觉识读，待核对）'])
            self.assertTrue(all(any(block.get('type')=='image_url' for block in invocation.args[1][-1]['content']) for invocation in call.await_args_list))


if __name__=='__main__': unittest.main()

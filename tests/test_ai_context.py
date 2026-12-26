"""Anonymous, temporary DB coverage for context boundaries and asynchronous races."""
import asyncio
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from backend import ai_context as ctx, user_memory as memory


class ContextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from backend import main
        self.main = main
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'context.db'
        self.patch = patch.object(main,'DB_PATH',self.path);self.patch.start()
        main.init_db()
        self.worker = patch.object(ctx,'CALL_AI',None);self.worker.start()
        self.records = {}
        self.clock = int(time.time()*1000)+1000
        with self.db() as c:
            c.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES(901,'匿名甲案','2026-10-15','2026-10-15'),(902,'匿名乙案','2026-10-15','2026-10-15')")
        app = FastAPI(); app.include_router(ctx.create_router(self.db));app.include_router(memory.create_router(self.db))
        self.client = TestClient(app)
    async def asyncTearDown(self):
        self.worker.stop();self.patch.stop();self.temp.cleanup()
    def db(self):
        c=sqlite3.connect(self.path);c.row_factory=sqlite3.Row;return c
    async def save(self,key,text,cid=0,no=False,legacy=False,answer=False):
        self.clock+=10
        records=self.records.setdefault(key,[])
        mid=f'{key}-{len(records)}'
        records.append({'id':mid,'role':'ai' if answer else 'user','content':text,'model':'fixture-model' if answer else '',
                        'ts':self.clock,'contextEligible':not legacy,'noMemory':no})
        scope={'type':'case_database','caseId':cid} if cid else None
        self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key,context=scope,records=records))
        return mid
    def prepare(self,key,mid,question,enabled=True,cid=None):
        return ctx.prepare(self.db,key,mid,question,'fixture-model',enabled,cid)

    async def test_task_cost_roundtrip_is_separate_from_context_and_private_memory(self):
        key = 'ask_history_cost'
        cost = {'amounts': {'CNY': .00123}, 'requests': 2}
        records = [
            {'id': 'cost-q', 'role': 'user', 'content': '测试问题', 'ts': self.clock, 'taskCost': cost},
            {'id': 'cost-a', 'role': 'ai', 'content': '回答', 'ts': self.clock + 1,
             'taskCost': cost, 'requestId': 'recover-answered'},
            {'id': 'cost-b', 'role': 'ai', 'content': '补充', 'ts': self.clock + 2, 'taskCost': cost,
             'contextUsage': {'private_context': True}},
        ]
        self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key, records=records))
        question, answer, private = self.main.get_ai_ask_history()['conversations'][0]['records']
        self.assertNotIn('taskCost', question)
        self.assertEqual(answer['taskCost'], cost)
        self.assertEqual(answer['requestId'], 'recover-answered')
        self.assertNotIn('requestId', question)
        self.assertIsNone(answer['contextUsage'])
        self.assertEqual(answer['content'], '回答')
        self.assertEqual(private['contextUsage'], {'private_context': True})
        self.assertEqual(private['taskCost'], cost)
        self.assertTrue(private['noMemory'])

    async def test_combined_case_folder_is_saved_and_checked_as_case_scope(self):
        key = 'ask_history_combined_case'
        context = {'type':'combined', 'caseHub':True, 'kinds':['knowledge','files'],
                   'files':{'type':'case_files', 'caseId':901, 'paths':['__CASE_ROOT__']}}
        record = {'id':'combined-question', 'role':'user', 'content':'工程争议', 'ts':self.clock}
        self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key, context=context, records=[record]))
        self.assertEqual(self.prepare(key, record['id'], record['content'], cid=901)['case_id'], 901)
        with self.assertRaises(HTTPException) as mismatch:
            self.prepare(key, record['id'], record['content'], cid=902)
        self.assertEqual(mismatch.exception.status_code, 409)
        self.assertEqual(ctx.case_scope({**context, 'kinds':['knowledge']}), 0)
        self.assertEqual(ctx.case_scope(context, [{'caseLink':{'caseId':902}}]), -1)

    async def test_filing_conversation_preserves_scope_history_and_message_links(self):
        for key, scope in [
            ('ask_history_filing_enhance', None),
            ('ask_history_case_database__chat_filing', {'type': 'case_database'}),
        ]:
            await self.save(key, '匿名问题')
            payload = self.main.AIAskHistoryPayload(history_key=key, context=scope, records=self.records[key])
            saved = self.main.save_ai_ask_history(payload)
            assignment = self.main.AIAskHistoryCasePayload(history_key=key, case_id=901)
            filed = self.main.file_ai_ask_history_case(assignment)
            self.assertEqual(filed, {'filed_case': {'caseId': 901, 'caseTitle': '匿名甲案'}})
            self.assertEqual(self.main.file_ai_ask_history_case(assignment), filed)
            payload.version = saved['version']
            payload.records.append({'id': key + '-answer', 'role': 'ai', 'content': '匿名回答'})
            self.main.save_ai_ask_history(payload)
            history = next(item for item in self.main.get_ai_ask_history()['conversations']
                           if item['history_key'] == key)
            self.assertEqual(history['filed_case'], filed['filed_case'])
            self.assertEqual(history['context'], scope)
            self.assertEqual(len(history['records']), 2)
            self.assertTrue(all('caseLink' not in record for record in history['records']))
            with self.assertRaises(HTTPException) as changed:
                self.main.file_ai_ask_history_case(self.main.AIAskHistoryCasePayload(history_key=key, case_id=902))
            self.assertEqual(changed.exception.status_code, 409)
            with self.assertRaises(HTTPException) as missing:
                self.main.file_ai_ask_history_case(self.main.AIAskHistoryCasePayload(history_key=key, case_id=999))
            self.assertEqual(missing.exception.status_code, 422)

    async def test_conversation_can_be_filed_again_after_case_is_purged(self):
        key = 'ask_history_purged_case'
        await self.save(key, '匿名问题')
        self.main.file_ai_ask_history_case(self.main.AIAskHistoryCasePayload(history_key=key, case_id=901))
        with self.db() as conn:
            conn.execute("DELETE FROM case_manager_cases WHERE id=901")
        self.assertIsNone(self.main.get_ai_ask_history()['conversations'][0]['filed_case'])
        result = self.main.file_ai_ask_history_case(self.main.AIAskHistoryCasePayload(history_key=key, case_id=902))
        self.assertEqual(result['filed_case']['caseId'], 902)

    async def test_legacy_excluded_but_new_messages_in_old_conversation_work(self):
        key='ask_history_legacy'
        await self.save(key,'旧聊天独有标记',legacy=True)
        await self.save(key,'升级后新约定：先给结论')
        mid=await self.save(key,'继续新约定')
        state=self.prepare(key,mid,'继续新约定')
        text=ctx.instruction(state)
        self.assertNotIn('旧聊天独有标记',text)
        self.assertIn('升级后新约定',text)
        with self.db() as c:
            c.execute('UPDATE ai_context_messages SET eligible=0 WHERE message_id=?',(self.records[key][0]['id'],))
        self.records[key][0]['contextEligible']=True
        await self.save(key,'不能升级旧消息资格')
        with self.db() as c:self.assertEqual(c.execute('SELECT eligible FROM ai_context_messages WHERE message_id=?',(self.records[key][0]['id'],)).fetchone()[0],0)

    async def test_large_memory_is_complete_when_relevant_but_skipped_for_unrelated_tasks(self):
        content = '建设工程优先受偿权研究与证据核验。' * 130 + '最终偏好：保留全部例外条件。'
        memory.save(self.db,content)
        key='ask_history_long_memory'
        mid=await self.save(key,'讲一个与天气有关的冷笑话')
        irrelevant=self.prepare(key,mid,'讲一个与天气有关的冷笑话')
        self.assertFalse(any(i['type']=='memory' and i['content']==content for i in irrelevant['items']))
        key='ask_history_long_memory_related'
        mid=await self.save(key,'建设工程优先受偿权研究怎么做')
        relevant=self.prepare(key,mid,'建设工程优先受偿权研究怎么做')
        self.assertTrue(any(i['type']=='memory' and i['content']==content for i in relevant['items']))

    async def test_short_memories_require_relevance_and_are_not_repeated(self):
        memory.save(self.db,'我叫匿名小甲')
        content = '争议焦点为建设工程优先受偿权'
        personal = memory.save(self.db, content)
        case = memory.save(self.db, content, kind='case', case_id=901)
        mid = await self.save('ask_history_short_memory', '今天天气如何', 901)
        state = self.prepare('ask_history_short_memory', mid, '今天天气如何')
        self.assertFalse(any(i['type']=='memory' for i in state['items']))
        question = '建设工程优先受偿权怎么认定'
        mid = await self.save('ask_history_short_memory', question, 901)
        state = self.prepare('ask_history_short_memory', mid, question)
        used = [i for i in state['items'] if i['type']=='memory']
        self.assertEqual([i['content'] for i in used], [content])
        self.assertIn(used[0]['id'], (personal, case))
        mid = await self.save('ask_history_short_memory', '我的姓名是什么', 901)
        used = [i for i in self.prepare('ask_history_short_memory', mid, '我的姓名是什么')['items'] if i['type']=='memory']
        self.assertEqual([i['content'] for i in used], ['我叫匿名小甲'])

    async def test_changed_scope_keeps_old_messages_out_of_recall_and_capture(self):
        key = 'ask_history_scope_transition'
        marker = '旧案独有的工程价款留置条件'
        old = await self.save(key, marker, 901)
        new = await self.save(key, '工程价款留置条件如何判断', 902)
        self.assertNotIn(marker, ctx.instruction(self.prepare(key,new,'工程价款留置条件如何判断',cid=902)))
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT case_id FROM ai_context_messages WHERE message_id=?',(old,)).fetchone()[0],901)
        mid = await self.save('ask_history_scope_transition_second', '旧案工程价款留置条件', 902)
        self.assertNotIn(marker, ctx.instruction(self.prepare('ask_history_scope_transition_second',mid,'旧案工程价款留置条件',cid=902)))

    async def test_memory_derived_answer_stays_in_its_own_conversation(self):
        key = 'ask_history_memory_derived'
        marker = '匿名偏好仅包含木兰式合同结算审查'
        await self.save(key, '说明合同结算审查术语')
        answer = await self.save(key, marker, answer=True)
        self.records[key][-1]['contextUsage'] = {'items':[{'type':'memory','id':1,'content':marker}]}
        mid = await self.save(key, '继续合同结算审查')
        usage = self.prepare(key,mid,'继续合同结算审查')
        self.assertIn(answer, [i.get('id') for i in usage['items']])
        self.assertTrue(usage['memory_derived'])
        forwarded = '继续采用木兰式合同结算审查'
        await self.save(key, forwarded, answer=True)
        self.records[key][-1]['contextUsage'] = usage
        await self.save(key, '继续合同结算审查')
        other = 'ask_history_memory_derived_other'
        mid = await self.save(other, '木兰式合同结算审查')
        prompt = ctx.instruction(self.prepare(other,mid,'木兰式合同结算审查'))
        self.assertNotIn(marker, prompt)
        self.assertNotIn(forwarded, prompt)

    async def test_deleted_case_is_unavailable_and_can_restore_memories(self):
        mid = memory.save(self.db, '匿名工程价款', kind='case', case_id=901)
        with self.db() as conn:
            conn.execute("UPDATE case_manager_cases SET source_status='deleted' WHERE id=901")
        url = '/api/user-memory?kind=case&case_id=901'
        data = self.client.get(url).json()
        self.assertFalse(data['scope']['case_available'])
        self.assertEqual(data['items'], [])
        with self.assertRaises(HTTPException):
            memory.request_state(self.db,case_id=901)
        with self.db() as conn:
            conn.execute("UPDATE case_manager_cases SET source_status='archived' WHERE id=901")
        self.assertEqual(self.client.get(url).json()['items'][0]['id'], mid)

    async def test_background_capture_advances_list_revision_without_losing_queued_capture(self):
        for key, text in (('ask_history_queue_a','我偏好用中文回复'), ('ask_history_queue_b','我希望你用简洁语言回答')):
            await self.save(key, text)
            await self.save(key, '好的', answer=True)
        revision = memory.snapshot(self.db)['revision']
        async def extract(model, messages):
            original = json.loads(messages[-1]['content'])['current_user']['content']
            return json.dumps({'memories':[{'content':original,'kind':'personal'}],'summary':''})
        with patch.object(ctx,'CALL_AI',extract):
            await ctx.process_jobs(self.db)
        data = memory.snapshot(self.db)
        self.assertEqual(len(data['items']), 2)
        self.assertEqual(data['revision'], revision+2)
        self.assertEqual(self.client.delete('/api/user-memory',params={'revision':revision}).status_code,409)

    async def test_case_recall_isolation_and_noncase_default(self):
        await self.save('ask_history_a','合同本金80万元，争议是逾期利息',901)
        await self.save('ask_history_b','合同本金90万元，争议是逾期利息',902)
        await self.save('ask_history_global','合同本金100万元，争议是逾期利息')
        mid=await self.save('ask_history_a2','合同本金与利息是多少',901)
        state=self.prepare('ask_history_a2',mid,'合同本金利息',cid=901)
        recalled=[i['content'] for i in state['items'] if i['type']=='recall']
        self.assertTrue(any('80万元' in x for x in recalled));self.assertFalse(any('90万元' in x or '100万元' in x for x in recalled))
        with self.assertRaises(HTTPException):self.prepare('ask_history_a2',mid,'合同本金',cid=902)
        mid=await self.save('ask_history_global2','合同本金利息')
        self.assertFalse(any('80万元' in i['content'] or '90万元' in i['content'] for i in self.prepare('ask_history_global2',mid,'合同本金利息')['items']))

    async def test_no_memory_keeps_current_context_but_never_cross_recall_or_jobs(self):
        key='ask_history_private'
        await self.save(key,'保密合同金额12345万元',no=True)
        await self.save(key,'收到',no=True,answer=True)
        mid=await self.save(key,'保密合同金额是多少',no=True)
        state=self.prepare(key,mid,'保密合同金额',enabled=False)
        self.assertIn('12345',ctx.instruction(state));self.assertFalse(state['enabled'])
        other=await self.save('ask_history_other','保密合同金额是多少')
        self.assertNotIn('12345',ctx.instruction(self.prepare('ask_history_other',other,'保密合同金额')))
        with self.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM ai_context_jobs WHERE history_key=?',(key,)).fetchone()[0],0)

    async def test_quark_context_stays_in_one_chat_and_one_selection(self):
        key = 'ask_history_drive'
        item = dict(fid='~private|RecordA', name='合同资料', is_folder=True)
        question = '合同本金是多少？'
        def save(items, text, role='user', mode='mcp:quark_drive'):
            self.clock += 10
            records = self.records.setdefault(key, [])
            mid = f'drive-{len(records)}'
            records.append(dict(id=mid, role=role, content=text, contextEligible=True, ts=self.clock,
                                model='fixture-model' if role == 'ai' else ''))
            context = {'quarkScope': {'sourceMode':mode, 'items':items}}
            self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key, context=context, records=records))
            return mid

        save([item], '核对合同本金')
        save([item], '合同本金为87万元', 'ai')
        other = await self.save('ask_history_other', question)
        self.assertNotIn('87万元', ctx.instruction(self.prepare('ask_history_other', other, question)))
        rotated = dict(item, fid='~next|RecordA')
        mid = save([rotated], question)
        state = ctx.prepare(self.db, key, mid, question, 'fixture-model', quark_items=json.dumps([item]))
        self.assertIn('87万元', ctx.instruction(state))
        self.assertFalse(any(i['type'] == 'recall' for i in state['items']))
        self.assertNotIn('RecordA', json.dumps(state))
        self.assertNotIn('RecordA', self.client.get('/api/ai-context', params={'history_key':key}).text)
        with self.assertRaises(HTTPException) as stale:
            ctx.prepare(self.db, key, mid, question, 'fixture-model', quark_items='[]')
        self.assertEqual(stale.exception.status_code, 409)
        for items in ([dict(item, fid='~private|recordA')], [dict(item, is_folder=False)], []):
            mid = save(items, question, mode='mcp:qq_mail,quark_drive')
            self.assertNotIn('87万元', ctx.instruction(self.prepare(key, mid, question)))
        mid = save([item], question, mode='')
        state = self.prepare(key, mid, question)
        self.assertTrue(state['enabled'])
        self.assertNotIn('87万元', ctx.instruction(state))
        self.assertNotIn('RecordA', json.dumps(state))
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM ai_context_jobs WHERE history_key=?', (key,)).fetchone()[0], 0)
        history = next(row for row in self.main.get_ai_ask_history()['conversations'] if row['history_key'] == key)
        self.assertEqual(history['context']['quarkScope']['items'], [item])
        self.assertNotIn('RecordA', json.dumps(history['records']))

    async def test_memory_scoping_conflict_and_confirmation(self):
        memory.save(self.db,'我希望你先给结论')
        memory.save(self.db,'甲案用户提供事实',kind='case',case_id=901)
        memory.save(self.db,'乙案用户提供事实',kind='case',case_id=902)
        mid=await self.save('ask_history_mem','分析甲案事实',901)
        text=ctx.instruction(self.prepare('ask_history_mem',mid,'分析甲案事实'))
        self.assertIn('甲案用户提供事实',text);self.assertNotIn('乙案用户提供事实',text)
        with self.db() as c:
            ctx.put_candidate(c,'我叫小甲','personal',0,'ask_history_mem',mid,'称呼',0)
            ctx.put_candidate(c,'我叫小乙','personal',0,'ask_history_mem',mid,'称呼',0)
        items=memory.snapshot(self.db)['items']
        names=[i for i in items if i['subject']=='称呼']
        self.assertEqual({i['status'] for i in names},{'pending','conflict'})
        chosen=next(i for i in names if i['status']=='pending')
        result=self.client.put(f"/api/user-memory/{chosen['id']}/status",json={'status':'active','version':chosen['version']})
        self.assertEqual(result.status_code,200)
        self.assertEqual(sum(i['status']=='active' for i in memory.snapshot(self.db)['items'] if i['subject']=='称呼'),1)

    async def test_summary_and_relevant_original_survive_thirty_rounds(self):
        key='ask_history_long'
        first=await self.save(key,'合同本金为80万元；签订日2026年10月1日。')
        for i in range(62):await self.save(key,'后续无关讨论'+str(i)+'。'*50,answer=bool(i%2))
        async def summarize(model,messages):
            payload=json.loads(messages[-1]['content'])
            return json.dumps({'memories':[],'summary':payload['previous_summary'] or '用户目标：追索本金80万元，签订日2026年10月1日；来源'+first},ensure_ascii=False)
        with self.db() as c:
            c.execute("UPDATE ai_context_jobs SET state='complete' WHERE id<>(SELECT MIN(id) FROM ai_context_jobs)")
        with patch.object(ctx,'CALL_AI',summarize):await ctx.process_jobs(self.db)
        mid=await self.save(key,'最早约定的合同本金与签订日？')
        state=self.prepare(key,mid,'最早合同本金签订日')
        self.assertTrue(any(i['type']=='summary' for i in state['items']))
        self.assertIn('80万元',ctx.instruction(state));self.assertIn('2026年10月1日',ctx.instruction(state))
        self.assertTrue(any(i.get('id')==first for i in state['items']))

    async def test_version_conflict_delete_and_stable_message_ownership(self):
        key='ask_history_version';mid=await self.save(key,'版本检查')
        with self.db() as c:version=ctx.require_conversation(c,key)['version']
        payload=self.main.AIAskHistoryPayload(history_key=key,records=self.records[key],version=version-1)
        with self.assertRaises(HTTPException):self.main.save_ai_ask_history(payload)
        self.main.delete_ai_ask_history(key)
        with self.assertRaises(HTTPException):self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key,records=self.records[key]))
        with self.db() as c:self.assertFalse(c.execute('SELECT 1 FROM ai_context_messages WHERE message_id=?',(mid,)).fetchone())

    async def test_async_extraction_summary_failure_retry_and_delete_race(self):
        key='ask_history_job';mid=await self.save(key,'我希望你先给结论')
        await self.save(key,'收到',answer=True)
        async def fake(model,messages):
            self.assertEqual(model,'fixture-model')
            return json.dumps({'memories':[{'content':'我希望你先给结论','kind':'personal','subject':'回答方式'}],'summary':''},ensure_ascii=False)
        with patch.object(ctx,'CALL_AI',fake):await ctx.process_jobs(self.db)
        self.assertTrue(any(i['content']=='我希望你先给结论' for i in memory.snapshot(self.db)['items']))
        saved=memory.snapshot(self.db)['items'][0];memory.remove(self.db,saved['id'])
        with self.db() as c:c.execute("UPDATE ai_context_jobs SET state='pending',memory_revision=(SELECT revision FROM user_memory_settings WHERE id=1)")
        with patch.object(ctx,'CALL_AI',fake):await ctx.process_jobs(self.db)
        self.assertEqual(memory.snapshot(self.db)['items'],[])
        mid=await self.save('ask_history_race','我希望你用中文回复');await self.save('ask_history_race','收到',answer=True)
        async def racing(model,messages):
            memory.remove(self.db)
            return json.dumps({'memories':[{'content':'我希望你用中文回复','kind':'personal','subject':'语言'}]})
        with patch.object(ctx,'CALL_AI',racing):await ctx.process_jobs(self.db)
        self.assertEqual(memory.snapshot(self.db)['items'],[])
        with self.db() as c:c.execute("UPDATE ai_context_jobs SET state='pending',memory_revision=(SELECT revision FROM user_memory_settings WHERE id=1) WHERE history_key='ask_history_race'")
        with patch.object(ctx,'CALL_AI',AsyncMock(side_effect=RuntimeError('匿名失败'))):await ctx.process_jobs(self.db)
        with self.db() as c:self.assertEqual(c.execute("SELECT state FROM ai_context_jobs WHERE history_key='ask_history_race'").fetchone()[0],'failed')

    async def test_managed_ask_uses_backend_history_and_budget_guard(self):
        key='ask_history_direct';await self.save(key,'我正在分析80万元的合同')
        mid=await self.save(key,'继续分析')
        call=AsyncMock(return_value=({'choices':[{'message':{'content':'回答'}}]},'fixture-model'))
        with patch.object(self.main,'_call_ai_with_fallback',call):
            result=await self.main.ask_question(question='继续分析',model='fixture-model',source_mode='direct_ai',
                history_key=key,current_message_id=mid,skill_id=None,request_id=None)
        self.assertIn('context_usage',result)
        self.assertTrue(any('80万元' in m['content'] for m in call.call_args.args[1]))
        self.assertIsNone(ctx.CURRENT.get())
        with self.assertRaises(HTTPException):self.prepare(key,mid,'问'*100000)

    async def test_web_evidence_fits_real_guard_with_answer_reserve(self):
        from backend.public_web_search import pack_web_context
        question='逐项对比匿名相机的售价、重量和保修'
        key='ask_history_web_budget';mid=await self.save(key,question)
        async def web_context(question, *, plan, max_bytes):
            pages=[('匿名参数'+str(i),'https://example.org/'+str(i),
                    '匿名相机售价1999元。匿名相机重量500克。匿名相机保修2年。'+'无关正文。'*20000) for i in range(5)]
            text,sources=pack_web_context(pages,plan['required_terms'],'2026-10-17',max_bytes)
            self.assertLessEqual(ctx.tokens(text),max_bytes)
            return text,sources,''
        async def provider(model,messages,**kwargs):
            ctx.guard_messages(messages,kwargs['max_tokens'],model=model)
            joined=''.join(m['content'] for m in messages)
            self.assertIn('1999元',joined);self.assertIn('500克',joined);self.assertIn('2年',joined)
            return {'choices':[{'message':{'content':'完整匿名回答'}}]},model
        with patch.object(self.main,'_plan_direct_web_search',AsyncMock(return_value={
                'search_needed':True,'queries':['匿名相机'],'required_terms':['匿名相机','售价|重量|保修']})), \
                patch('backend.case_files._general_web_context',web_context), \
                patch.object(self.main,'_call_ai_with_fallback',provider):
            result=await self.main.ask_question(question=question,model='fixture-model',source_mode='direct_ai_web',
                history_key=key,current_message_id=mid,skill_id=None,request_id=None)
        self.assertEqual(result['answer'],'完整匿名回答')
        self.assertTrue(result['web_search_used'])

    async def test_oversized_skill_reports_actionable_error_before_provider(self):
        key='ask_history_skill_budget';mid=await self.save(key,'你是什么模型')
        with patch.object(self.main,'_ask_skill_instruction',return_value='规则'*20000), \
                patch.object(self.main,'_call_ai_with_fallback',side_effect=AssertionError('provider must not run')):
            with self.assertRaises(HTTPException) as caught:
                await self.main.ask_question(question='你是什么模型',model='fixture-model',source_mode='direct_ai',
                    history_key=key,current_message_id=mid,skill_id='fixture-skill',request_id=None)
        self.assertEqual(caught.exception.status_code,413)
        self.assertIn('Skill',caught.exception.detail)

    async def test_mixed_cases_never_enter_noncase_recall(self):
        key='ask_history_mixed'
        await self.save(key,'合同金额80万元')
        self.records[key][0]['caseLink']={'caseId':901}
        await self.save(key,'另一合同金额90万元')
        self.records[key][1]['caseLink']={'caseId':902}
        await self.save(key,'区分案件')
        with self.db() as c:self.assertEqual(ctx.require_conversation(c,key)['case_id'],-1)
        mid=await self.save('ask_history_unbound','合同金额是多少')
        text=ctx.instruction(self.prepare('ask_history_unbound',mid,'合同金额'))
        self.assertNotIn('80万元',text);self.assertNotIn('90万元',text)

    async def test_context_exclusions_and_model_switch_recompute_budget(self):
        key='ask_history_controls';mid=await self.save(key,'合同金额80万元')
        ident=memory.save(self.db,'回答时先给结论')
        with self.db() as c:version=ctx.require_conversation(c,key)['version']
        result=self.client.put('/api/ai-context',params={'history_key':key},json={'version':version,'excluded':[f'memory:{ident}','summary'],'recall_enabled':False,'summary':'用户修正的摘要'})
        self.assertEqual(result.status_code,200)
        state=self.prepare(key,mid,'继续')
        self.assertFalse(any(i['type'] in ('memory','summary','recall') for i in state['items']))
        with patch.dict('os.environ',{'STELLA_AI_INPUT_BUDGETS':'{"small-model":12000}'},clear=False):
            small=ctx.prepare(self.db,key,mid,'继续','small-model')
            self.assertEqual(small['budget'],12000)
            token=ctx.CURRENT.set(small)
            try:
                with self.assertRaises(HTTPException):ctx.guard_messages([{'content':'大'*5000}],8000)
            finally:ctx.CURRENT.reset(token)
        self.assertEqual(self.client.put('/api/ai-context',params={'history_key':key},json={'version':version,'excluded':[]}).status_code,409)

    async def test_inactive_preference_does_not_return_via_receipt_or_summary(self):
        first = 'ask_history_receipt'
        preference = '我希望案例报告的标题统一用蓝色'
        original = await self.save(first, '记住：' + preference)
        ident = memory.save(self.db, preference, 'chat', provenance=(first, original))
        reply = await self.save(first, '已保存到长期记忆：' + preference, answer=True)
        self.records[first][-1]['contextUsage'] = {'message_id': original, 'history_key': first}
        question = '案例报告的标题怎么排版？'
        here = await self.save(first, question)
        with self.db() as c:
            c.execute("UPDATE ai_context_conversations SET summary=?,summary_ids=? WHERE history_key=?",
                      (preference, json.dumps([reply]), first))
        other = 'ask_history_receipt_next'
        mid = await self.save(other, question)
        self.assertIn(preference, ctx.instruction(self.prepare(other, mid, question)))
        result = self.client.put(f'/api/user-memory/{ident}/status', json={'version':1, 'status':'inactive'})
        self.assertEqual(result.status_code, 200)
        for key, current in [(first, here), (other, mid)]:
            self.assertNotIn(preference, ctx.instruction(self.prepare(key, current, question)))
        with self.db() as c:
            self.assertIn(preference, c.execute('SELECT content FROM ai_ask_messages WHERE id=?', (reply,)).fetchone()[0])
        memory.remove(self.db, ident)
        self.assertNotIn(preference, ctx.instruction(self.prepare(other, mid, question)))

    async def test_file_comparison_distinguishes_current_materials_from_prior_questions(self):
        files = dict(type='case_files', caseId=901, paths=['核对单.txt'])
        for scope in (files, dict(type='combined', files=files, kinds=['files','knowledge']),
                      dict(type='case_database', caseId=901)):
            with self.subTest(scope=scope):
                text = ctx.instruction(dict(scope=scope, enabled=False, items=[]))
                self.assertEqual('本轮所选文件' in text, scope['type'] != 'case_database')
                self.assertTrue(text.endswith('[]\n'))

    async def test_excluding_old_answer_does_not_echo_identical_file_question_as_background(self):
        key = 'ask_history_duplicate_compare'
        question = '此前记录与本次材料一致吗？'
        scope = dict(type='case_files', caseId=901, paths=['核对单.txt'])
        records = [
            dict(id='known', role='user', content='比较时请保留日期。'),
            dict(id='prior', role='user', content=question),
            dict(id='old', role='ai', content='依据此前背景作答。', contextUsage={'message_id':'prior'}),
            dict(id='now', role='user', content=question)]
        for i, record in enumerate(records):
            record.update(ts=self.clock+i, contextEligible=True)
        self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key, context=scope, records=records))
        self.assertIn(question, ctx.instruction(self.prepare(key,'now',question)))
        with self.db() as c:
            c.execute("UPDATE ai_context_conversations SET excluded_json=? WHERE history_key=?",
                      (json.dumps(['message:old']), key))
        state = self.prepare(key, 'now', question)
        self.assertEqual([m['id'] for m in state['items']], ['known'])
        self.assertIn('prior', [m['id'] for m in self.prepare(key,'now','上次问了什么？')['items']])

    async def test_same_case_explicit_selection_never_borrows_other_contract(self):
        previous = 'ask_history_first_contract'
        scope = lambda path: {'type':'case_files','caseId':901,'paths':[path]}
        q = '仅依据所选文件核对乙合同付款日期'
        def save(key, text, path):
            self.clock += 10
            records = self.records.setdefault(key, [])
            mid = key + str(len(records))
            records.append(dict(id=mid, role='user', content=text, contextEligible=True, ts=self.clock))
            self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key, context=scope(path), records=records))
            return mid
        for i, text in enumerate(['甲合同付款日期为3月1日', '甲合同付款日期更正为3月8日']):
            mid = save(previous, text, '甲.txt')
            with self.db() as c:
                self.assertTrue(ctx.put_candidate(c,text,'case',901,previous,mid,'甲合同付款日期',0,correction=bool(i)))
        memory.save(self.db, '我希望回答付款日期用年月日格式')
        key = 'ask_history_second_contract'
        mid = save(key, q, '甲.txt')
        checked = ctx.prepare(self.db, key, mid, q, 'fixture-model', True, 901, paths='["乙.txt"]')
        self.assertNotIn('甲合同', ctx.instruction(checked))
        self.assertIn('年月日格式', ctx.instruction(checked))
        q2 = '结合我的更正，甲合同付款日期是哪天？'
        mid = save(key, q2, '甲.txt')
        current = ctx.instruction(self.prepare(key, mid, q2))
        self.assertIn('3月8日', current)
        self.assertNotIn('3月1日', current)
        save(previous, '另一个问题', '乙.txt')
        mid = save(key, '请核对付款日期', '乙.txt')
        self.assertNotIn('甲合同', ctx.instruction(self.prepare(key, mid, '请核对付款日期')))

    async def test_excluding_a_memory_also_excludes_its_source_and_paired_reply(self):
        key = 'ask_history_exclude_orig'
        text = '合同价款按月分期支付'
        source = await self.save(key, text, 901)
        ident = memory.save(self.db, text, 'chat', kind='case', case_id=901, provenance=(key, source))
        await self.save(key, '已保存到长期记忆：' + text, 901, answer=True)
        self.records[key][-1]['contextUsage'] = {'message_id':source}
        await self.save(key,'其他信息',901)
        second = 'ask_history_exclude_mem'
        mid = await self.save(second,'合同价款如何支付',901)
        with self.db() as c:
            c.execute('UPDATE ai_context_conversations SET excluded_json=? WHERE history_key=?',
                      (json.dumps(['memory:'+str(ident)]), second))
        self.assertNotIn(text,ctx.instruction(self.prepare(second,mid,'合同价款如何支付')))

    async def test_same_subject_is_independent_across_contracts_and_instalments(self):
        key = 'ask_history_installments'
        values = ['甲合同第一期付款日期为3月1日','甲合同第二期付款日期为4月1日',
                  '乙合同第一期付款日期为3月9日','甲合同第一期付款日期更正为3月8日']
        for i, text in enumerate(values):
            mid = await self.save(key, text, 901)
            with self.db() as conn:
                ctx.put_candidate(conn,text,'case',901,key,mid,'付款日期',0,correction=i==3)
        active = {m['content'] for m in memory.snapshot(self.db)['items'] if m['status']=='active'}
        self.assertEqual(active, set(values[1:]))
        q = '甲合同第一期的付款日期呢？'
        mid = await self.save(key,q,901)
        prompt = ctx.instruction(self.prepare(key,mid,q))
        self.assertIn('3月8日',prompt)
        for text in values[:3]:
            self.assertNotIn(text,prompt)

    async def test_only_originals_also_constrain_legacy_case_requests(self):
        memory.save(self.db,'甲合同付款日期为3月1日',kind='case',case_id=901)
        memory.save(self.db,'我希望回答付款日期时使用年月日格式')
        state = memory.request_state(self.db,question='仅看乙合同付款日期',case_id=901)
        self.assertNotIn('甲合同',memory.instruction(state))
        self.assertIn('年月日格式',memory.instruction(state))

    async def test_deleted_memory_source_cannot_return_with_shorter_excerpt(self):
        with self.db() as c:ctx.put_candidate(c,'我希望你先给结论再列依据','personal',0,'ask_history_source','u1','回答方式',0)
        item=memory.snapshot(self.db)['items'][0];memory.remove(self.db,item['id'])
        with self.db() as c:ctx.put_candidate(c,'先给结论再列依据','personal',0,'ask_history_source','u1','回答方式',0)
        self.assertEqual(memory.snapshot(self.db)['items'],[])

    async def test_context_changes_cannot_hide_stale_history_save(self):
        key='ask_history_revision_audit';await self.save(key,'窗口甲保存的内容')
        with self.db() as c:original=ctx.require_conversation(c,key)
        stale=list(self.records[key])
        await self.save(key,'窗口乙新增内容')
        inspected=self.client.get('/api/ai-context',params={'history_key':key}).json()
        response=self.client.put('/api/ai-context',params={'history_key':key},json={'version':inspected['version'],'recall_enabled':False,'excluded':[]})
        self.assertEqual(response.status_code,200)
        with self.assertRaises(HTTPException):
            self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key,records=stale,version=original['history_version']))
        with self.db() as c:current=ctx.require_conversation(c,key)
        self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key,records=self.records[key],version=current['history_version']))
        self.assertEqual(len(self.main.get_ai_ask_history()['conversations'][0]['records']),2)

    async def test_private_context_taints_derived_answer_and_never_cross_recalls(self):
        key='ask_history_taint';await self.save(key,'保密金额777777元',no=True)
        mid=await self.save(key,'重复上一条金额')
        usage=self.prepare(key,mid,'重复上一条金额')
        self.assertTrue(usage['private_context'])
        aid=await self.save(key,'上一条金额为777777元',answer=True)
        self.records[key][-1]['contextUsage']=usage
        self.main.save_ai_ask_history(self.main.AIAskHistoryPayload(history_key=key,records=self.records[key]))
        with self.db() as c:self.assertEqual(c.execute('SELECT no_memory FROM ai_context_messages WHERE message_id=?',(aid,)).fetchone()[0],1)
        other=await self.save('ask_history_taint_other','保密金额是多少')
        self.assertNotIn('777777',ctx.instruction(self.prepare('ask_history_taint_other',other,'保密金额')))

    async def test_memory_changes_preserve_other_conversations_manual_summary(self):
        key='ask_history_manual_summary';await self.save(key,'案件目标')
        with self.db() as c:
            c.execute("UPDATE ai_context_conversations SET summary='用户修正：需核验合同',summary_manual=1,summary_version=3 WHERE history_key=?",(key,))
        ident=memory.save(self.db,'我希望你用简洁语言回答')
        memory.remove(self.db,ident)
        with self.db() as c:
            row=ctx.require_conversation(c,key)
            self.assertEqual(row['summary'],'用户修正：需核验合同');self.assertEqual(row['summary_version'],3)

    async def test_auto_save_disabled_still_summarizes_without_capturing_memory(self):
        key='ask_history_summary_only'
        with self.db() as c:c.execute('UPDATE user_memory_settings SET auto_save=0')
        for i in range(10):await self.save(key,('用户事实' if i%2==0 else '回答')+str(i),answer=bool(i%2))
        async def summarizer(model,messages):
            payload=json.loads(messages[-1]['content'])
            self.assertFalse(payload['capture_memories'])
            return json.dumps({'memories':[{'content':'用户事实0','kind':'case','subject':'事实'}],'summary':'用户事实0，来源已保留'})
        with patch.object(ctx,'CALL_AI',summarizer):await ctx.process_jobs(self.db)
        self.assertEqual(memory.snapshot(self.db)['items'],[])
        with self.db() as c:self.assertIn('用户事实0',ctx.require_conversation(c,key)['summary'])

    async def test_malformed_background_response_is_failed_not_fake_success(self):
        key='ask_history_invalid_json';await self.save(key,'我希望你用中文回答');await self.save(key,'收到',answer=True)
        with patch.object(ctx,'CALL_AI',AsyncMock(return_value='{"memories":[],"summary":123}')):await ctx.process_jobs(self.db)
        with self.db() as c:self.assertEqual(c.execute('SELECT state FROM ai_context_jobs WHERE history_key=?',(key,)).fetchone()[0],'failed')

    async def test_recent_originals_remain_chronological_after_relevance_selection(self):
        key='ask_history_order'
        for i in range(12):await self.save(key,('早期合同本金80万元' if i==0 else '后续内容'+str(i)),answer=bool(i%2))
        mid=await self.save(key,'合同本金')
        selected=[m['id'] for m in self.prepare(key,mid,'合同本金')['items'] if m['type']=='recent']
        expected=[r['id'] for r in self.records[key][:-1] if r['id'] in selected]
        self.assertEqual(selected,expected)

    async def test_rebuild_retries_failed_and_latest_job_without_remining_all_completed_turns(self):
        key='ask_history_retry_scope'
        for i in range(8):await self.save(key,('用户' if i%2==0 else '回答')+str(i),answer=bool(i%2))
        with self.db() as c:c.execute("UPDATE ai_context_jobs SET state='complete' WHERE history_key=?",(key,))
        response=self.client.post('/api/ai-context/rebuild',params={'history_key':key})
        self.assertEqual(response.status_code,200)
        with self.db() as c:self.assertEqual(c.execute("SELECT count(*) FROM ai_context_jobs WHERE state='pending' AND history_key=?",(key,)).fetchone()[0],1)

    async def test_upgrade_repairs_old_derived_privacy_and_preserves_history_revision(self):
        path=Path(self.temp.name)/'legacy-context.db'
        with sqlite3.connect(path) as c:
            c.executescript('''CREATE TABLE ai_context_conversations(history_key TEXT PRIMARY KEY,version INTEGER,summary TEXT,summary_ids TEXT,summary_version INTEGER,summary_manual INTEGER);
                CREATE TABLE ai_context_messages(message_id TEXT PRIMARY KEY,no_memory INTEGER,usage_json TEXT);
                CREATE TABLE ai_context_jobs(id INTEGER PRIMARY KEY,message_id TEXT,state TEXT);
                INSERT INTO ai_context_conversations VALUES('legacy',7,'不应保留的衍生摘要','["a2"]',3,0);
                INSERT INTO ai_context_messages VALUES('private',1,'null');
                INSERT INTO ai_context_jobs VALUES(1,'a2','pending');''')
            c.execute('INSERT INTO ai_context_messages VALUES(?,?,?)',('a1',0,json.dumps({'items':[{'type':'recent','id':'private'}]})))
            c.execute('INSERT INTO ai_context_messages VALUES(?,?,?)',('a2',0,json.dumps({'items':[{'type':'recent','id':'a1'}]})))
            ctx.upgrade_audit_schema(c)
            self.assertEqual(c.execute('SELECT history_version,summary FROM ai_context_conversations').fetchone(),(7,''))
            self.assertEqual(c.execute("SELECT no_memory FROM ai_context_messages WHERE message_id='a2'").fetchone()[0],1)
            self.assertEqual(c.execute('SELECT state,capture_allowed FROM ai_context_jobs').fetchone(),('cancelled',0))
            ctx.upgrade_audit_schema(c)
            self.assertEqual(c.execute('SELECT history_version FROM ai_context_conversations').fetchone()[0],7)

    async def test_rebuild_while_worker_running_keeps_replacement_job(self):
        key='ask_history_running_rebuild';await self.save(key,'我希望你用中文回答');await self.save(key,'收到',answer=True)
        started=asyncio.Event();release=asyncio.Event();calls=[]
        async def model_call(model,messages):
            calls.append(1)
            if len(calls)==1:
                started.set();await release.wait()
            return json.dumps({'memories':[],'summary':''})
        with patch.object(ctx,'CALL_AI',model_call):
            worker=asyncio.create_task(ctx.process_jobs(self.db))
            await started.wait()
            response=self.client.post('/api/ai-context/rebuild',params={'history_key':key})
            self.assertEqual(response.status_code,200)
            release.set();await worker
        self.assertEqual(len(calls),2)
        with self.db() as c:self.assertEqual(c.execute('SELECT state FROM ai_context_jobs WHERE history_key=?',(key,)).fetchone()[0],'complete')

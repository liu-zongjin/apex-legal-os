"""Only a verified, currently authorized file span can activate a citation review."""
import json
import os
import time
import unittest
from unittest.mock import AsyncMock, patch

from backend import ai_context, main, user_memory
from tests import test_case_folder_agent


class CitationReviews(unittest.TestCase):
    def setUp(self):
        self.case = t = test_case_folder_agent.FolderAsk()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.client.app.include_router(ai_context.create_router(main.get_db))
        t.client.app.include_router(user_memory.create_router(main.get_db))
        self.path = t.root / '甲合同.txt'
        self.path.write_text('合同约定，乙方应于3月1日支付货款100元。')
        self.secret = '匿名律师意见不可传给模型'
        self.clock = int(time.time()*1000)+10
        self.endpoint = '/api/ai-context/citation-review'
        self.body = self.ask('first')
        card = self.body['cited_sources'][0]
        self.assertIn('合同约定', card.get('evidence_roles',[]))
        self.review = dict(history_key='ask_history_first',message_id='first-a',
                           review_key=card['review_key'],note=self.secret,reason='obligation',repeat=True)

    def ask(self, name, *, route='file', on=True, path=None, full=False):
        t = self.case
        paths = ['__CASE_ROOT__'] if full else [path or self.path.name]
        files = {'type':'case_files','caseId':701,'paths':paths}
        key = 'ask_history_' + name
        context = files if route == 'file' else {'type':'combined','caseHub':route=='hub',
                                               'files':files,'kinds':['files','knowledge']}
        q = '甲合同货款是否实际支付？'
        self.clock += 10
        records = [dict(id=name+'-q',role='user',content=q,contextEligible=True,ts=self.clock)]
        def save():
            main.save_ai_ask_history(main.AIAskHistoryPayload(history_key=key,context=context,records=records))
        save()
        data = dict(question=q,paths=json.dumps(paths),current_message_id=name+'-q',
                    history_key=key,memory_enabled=str(on).lower(),case_read_mode='full' if full else 'smart')
        t.call.reset_mock()
        t.call.return_value=('合同约定了付款义务。'+('[FILE:1]' if route=='file' else '【依据1】'),'','deepseek-flash')
        if route=='file':
            result=t.ask(**data)
        else:
            with patch.object(main,'_call_ai_with_fallback',AsyncMock(return_value=({'choices':[{'message':{'content':'{}'}}]},'deepseek-flash'))):
                resp=t.combined_request(**data,case_hub=str(route=='hub').lower())
                self.assertEqual(resp.status_code,200,resp.text[:200])
                result=resp.json()
        t.call.assert_awaited_once()
        self.prompt = str(t.call.await_args)
        self.assertNotIn(self.secret,self.prompt)
        self.assertNotIn(self.secret,json.dumps(result,ensure_ascii=False))
        records.append(dict(id=name+'-a',role='ai',content=result['answer'],contextEligible=True,ts=self.clock+1,
                            contextUsage=result['context_usage'], citedSources=result['cited_sources']))
        save()
        return result

    def post(self, expected=200, **changes):
        r=self.case.client.post(self.endpoint,json={**self.review,**changes})
        self.assertEqual(r.status_code,expected,r.text)
        return r.json()

    def test_same_original_rechecked_across_routes_with_only_predefined_hint(self):
        saved = self.post()
        self.assertEqual(self.post(),saved)
        for route in ('file','combined','hub'):
            result = self.ask(route,route=route)
            hint = result['cited_sources'][0]['review_check']
            self.assertIn('实际履行',hint)
            self.assertIn(hint,self.prompt)
        original = self.ask('whole',full=True)
        self.assertIn('review_check',original['cited_sources'][0])
        self.assertNotIn('review_key', self.ask('off',on=False)['cited_sources'][0])
        self.assertNotIn('本案引文复核',self.prompt)
        other = self.case.root / '乙合同.txt'
        other.write_bytes(self.path.read_bytes())
        self.assertNotIn('review_check',self.ask('different',path=other.name)['cited_sources'][0])
        result = self.case.client.put('/api/user-memory/%s/status'%saved['id'],json={'version':saved['version'],'status':'inactive'})
        self.assertEqual(result.status_code,200)
        self.assertNotIn('review_check',self.ask('withdrawn')['cited_sources'][0])
        self.assertNotIn('本案引文复核',self.prompt)

    def test_repeat_cannot_be_duplicated_or_follow_a_replaced_citation(self):
        self.post()
        again = self.ask('again')['cited_sources'][0]
        self.post(409,history_key='ask_history_again',message_id='again-a',review_key=again['review_key'],note='重复')
        with main.get_db() as c:
            redacted = [{**self.body['cited_sources'][0], 'citation_status':'candidate'}]
            c.execute("UPDATE ai_ask_messages SET cited_sources_json=? WHERE id='first-a'",(json.dumps(redacted),))
        self.post(409)
        self.assertNotIn('review_check', self.ask('redacted')['cited_sources'][0])
        self.assertNotIn('本案引文复核',self.prompt)

    def test_visual_and_cached_ocr_spans_cannot_authorize_repeat(self):
        from backend import case_files
        from backend.ai_citation_reviews import decorate
        image = self.case.root / '扫描件.pdf'
        image.write_bytes(b'anonymous sample')
        text = '合同约定，乙方应于3月1日支付货款100元。'
        for flag in (True, None):
            case_files._store_index(main.get_db,701,image.name,image,text,ocr_used=flag)
            with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=False)):
                card=self.ask('scan'+str(flag),path=image.name)['cited_sources'][0]
            self.assertNotIn('review_key',card)
            self.assertNotIn('evidence_roles',card)
        card={'quote':'甲已支付货款100元'}
        decorate(card, {}, '原告诉称，甲已支付货款100元。')
        self.assertEqual(card['evidence_roles'],['当事人陈述'])

    def test_version_change_and_deleted_source_do_not_reactivate(self):
        self.post()
        last = self.path.stat()
        original = self.path.read_bytes()
        self.path.write_bytes(original.replace(b'100',b'600'))
        os.utime(self.path,ns=(last.st_atime_ns,last.st_mtime_ns))
        card=self.ask('changed')['cited_sources'][0]
        self.assertNotIn('review_check',card)
        self.assertIn('600元',card['quote'])
        self.path.write_bytes(original)
        main.save_ai_ask_history(main.AIAskHistoryPayload(history_key='ask_history_first',records=[]))
        self.assertNotIn('review_check',self.ask('missing')['cited_sources'][0])

    def test_notes_require_a_saved_authorized_citation_and_explicit_repeat(self):
        self.post(409,review_key='f'*64)
        self.post(409,message_id='first-q')
        self.post(422,note=' ')
        self.post(422,reason='bad')
        self.post(422,repeat='false')
        saved=self.post(repeat=False)
        self.assertNotIn('review_check',self.ask('once')['cited_sources'][0])
        self.assertNotIn(self.secret,str(user_memory.request_state(main.get_db,case_id=701,question=self.secret)))
        self.assertEqual(self.case.client.put('/api/user-memory/%s'%saved['id'],
            json={'content':'不允许变成普通记忆','version':1}).status_code,409)
        with main.get_db() as c:
            c.execute("UPDATE user_memory_settings SET enabled=0")
        self.post(409)

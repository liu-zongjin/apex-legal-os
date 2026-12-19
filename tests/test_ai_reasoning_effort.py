import inspect
import json
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

import httpx
from fastapi import FastAPI, HTTPException

from backend import ai_config, ai_custom, ai_input, ai_reasoning, main
from backend.ai_transport import DELTA, FINAL
from backend.ask_stream import register_ask_stream


class ReasoningTests(unittest.IsolatedAsyncioTestCase):
    async def test_payload_budget_timeout_and_nonfinal_isolation(self):
        calls = []
        timeouts = []
        class Client:
            async def post(self, url, json, headers):
                calls.append(json.copy())
                return httpx.Response(200, json={'choices':[{'message':{'content':'完整回答'}, 'finish_reason':'stop'}]})
        @asynccontextmanager
        async def client(timeout):
            timeouts.append(timeout.read)
            yield Client()
        scope = ai_input.SCOPE.set(ai_input.new_scope('问题'))
        try:
            for level in ('fast', 'low', 'high', 'max'):
                ai_input.SCOPE.get()['reasoning_effort'] = level
                final = FINAL.set(True)
                try:
                    with patch.object(main, '_get_api_config', return_value=('https://example.test', 'key', 'deepseek-flash')), patch.object(main, 'ai_http_client', client):
                        await main._call_ai_with_fallback('deepseek-flash', [{'role':'user','content':'证据' * 20000}], max_tokens=8000)
                finally:
                    FINAL.reset(final)
                payload = calls[-1]
                self.assertEqual(payload['thinking']['type'], 'disabled' if level == 'fast' else 'enabled')
                self.assertEqual(payload.get('reasoning_effort'), None if level == 'fast' else level)
                self.assertEqual(payload['max_tokens'], max(8000, ai_reasoning.BUDGETS.get(level, 0)))
                self.assertEqual(timeouts[-1], ai_reasoning.TIMEOUTS.get(level, 180.0))
            with patch.object(main, '_get_api_config', return_value=('https://example.test', 'key', 'deepseek-flash')), patch.object(main, 'ai_http_client', client):
                await main._call_ai_with_fallback('deepseek-flash', [{'role':'user','content':'规划'}], max_tokens=500)
            self.assertEqual(calls[-1]['thinking']['type'], 'disabled')
            self.assertEqual(calls[-1]['max_tokens'], 500)
            for selected in ('', 'fast', 'high'):
                ai_input.SCOPE.get()['reasoning_effort'] = selected
                with patch.object(main, '_get_api_config', return_value=('https://example.test', 'key', 'deepseek-flash')), patch.object(main, 'ai_http_client', client), patch.object(main, '_ai_fallback_models') as alternatives:
                    await main._call_ai_with_fallback('deepseek-flash', [{'role':'user','content':'复核'}],
                                                      max_tokens=450, quote_review=True)
                alternatives.assert_not_called()
                self.assertEqual(calls[-1].get('reasoning_effort'), None if selected == 'fast' else 'low')
                self.assertEqual(calls[-1]['max_tokens'], 450 if selected == 'fast' else 4546)
                self.assertEqual(ai_input.SCOPE.get()['reasoning_effort'], selected)
            ai_input.SCOPE.get()['reasoning_effort'] = 'fast'
            for model in ('deepseek-v4-pro', 'deepseek-v4.1-flash-1214'):
                with patch.object(main, '_get_api_config', return_value=('https://example.test', 'key', model)), patch.object(main, 'ai_http_client', client):
                    await main._call_ai_with_fallback(model, [{'role':'user','content':'快速复核'}],
                                                      max_tokens=450, quote_review=True)
                self.assertEqual(calls[-1]['thinking']['type'], 'disabled')
                self.assertNotIn('reasoning_effort', calls[-1])
        finally:
            ai_input.SCOPE.reset(scope)

    async def test_truncated_thinking_recovers_with_larger_budget(self):
        calls = []
        class Client:
            async def post(self, url, json, headers):
                calls.append(json)
                message = {'content': None, 'reasoning_content': '草稿'} if len(calls) == 1 else {'content': '完整回答。'}
                return httpx.Response(200, json={'choices':[{'message':message,'finish_reason':'length' if len(calls) == 1 else 'stop'}]})
        @asynccontextmanager
        async def client(timeout):
            yield Client()
        scope = ai_input.SCOPE.set(ai_input.new_scope('问题'))
        ai_input.SCOPE.get()['reasoning_effort'] = 'high'
        try:
            with patch.object(main, '_get_api_config', return_value=('https://example.test','key','deepseek-flash')), patch.object(main, 'ai_http_client', client):
                answer, _, model = await main._call_ai_answer_with_continuation('deepseek-flash',[{'role':'user','content':'资料' * 3000}], max_tokens=8000)
            self.assertEqual((answer, model), ('完整回答。','deepseek-flash'))
            self.assertEqual([c['max_tokens'] for c in calls], [32000, 48000])
            self.assertIn('完整性修复', calls[1]['messages'][-1]['content'])
        finally:
            ai_input.SCOPE.reset(scope)

    async def test_fallback_does_not_silently_change_provider(self):
        models = []
        class Client:
            async def post(self, url, json, headers):
                models.append(json['model'])
                raise httpx.ReadTimeout('timeout')
        @asynccontextmanager
        async def client(timeout):
            yield Client()
        scope = ai_input.SCOPE.set(ai_input.new_scope('问题'))
        ai_input.SCOPE.get()['reasoning_effort'] = 'max'
        final = FINAL.set(True)
        try:
            with patch.object(main, '_get_api_config', side_effect=lambda model: ('https://example.test','key',model)), patch.object(main, 'ai_http_client', client), patch.object(main, '_ai_fallback_models', return_value=['deepseek-v4-pro','opencode:deepseek-flash']):
                with self.assertRaises(HTTPException):
                    await main._call_ai_with_fallback('deepseek-flash',[{'role':'user','content':'问题'}])
            self.assertEqual(models, ['deepseek-flash','deepseek-v4-pro'])
        finally:
            FINAL.reset(final)
            ai_input.SCOPE.reset(scope)

    async def test_truncated_answer_continues_and_unrecoverable_empty_fails(self):
        from unittest.mock import AsyncMock
        messages = [{'role':'user','content':'长材料' * 5000}]
        scope = ai_input.SCOPE.set(ai_input.new_scope('问题'))
        ai_input.SCOPE.get()['reasoning_effort'] = 'low'
        try:
            response = lambda content, finish: ({'choices':[{'message':{'content':content},'finish_reason':finish}]}, 'deepseek-flash')
            mock = AsyncMock(side_effect=[response('第一部分', 'length'), response('第二部分。', 'stop')])
            with patch.object(main, '_call_ai_with_fallback', mock):
                answer, _, _ = await main._call_ai_answer_with_continuation('deepseek-flash',messages,max_tokens=8000)
            self.assertEqual(answer, '第一部分第二部分。')
            self.assertIn('第一部分', str(mock.await_args_list[1].args[1]))
            mock = AsyncMock(side_effect=[response('', 'length'), response('', 'stop')])
            with patch.object(main, '_call_ai_with_fallback', mock):
                with self.assertRaises(HTTPException):
                    await main._call_ai_answer_with_continuation('deepseek-flash',messages,max_tokens=8000)
            self.assertEqual(mock.await_count, 2)
        finally:
            ai_input.SCOPE.reset(scope)

    async def test_stream_forwards_reasoning(self):
        seen = {}
        async def answer(**kwargs):
            seen.update(kwargs)
            return {'answer':'完成'}
        app = FastAPI()
        register_ask_stream(app, answer)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
            response = await client.post('/api/ask-stream',data={'question':'问题','model':'deepseek-flash','source_mode':'direct_ai','reasoning_effort':'max'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(seen['reasoning_effort'], 'max')

    def test_validation_and_all_standard_routes_accept_effort(self):
        self.assertEqual(ai_reasoning.validate('deepseek-flash', 'max'), 'max')
        for model, value in [('opencode:unknown','max'), ('deepseek-flash','wrong'), ('Qwen/Qwen2.5-72B-Instruct','low'), ('scnet:Qwen3-235B-A22B','max')]:
            with self.assertRaises(HTTPException): ai_reasoning.validate(model, value)
        for name in ('ask_question','ask_tag_question','ask_category_question','ask_article_question','ask_domain_question','ask_author_question'):
            self.assertIn('reasoning_effort', inspect.signature(getattr(main, name)).parameters)

    def test_capability_projection_is_provider_specific_and_refreshable(self):
        option = ai_config.ask_model_option
        self.assertEqual(option('deepseek','deepseek-flash','Flash')['reasoning_default'], 'fast')
        self.assertEqual(option('deepseek','deepseek-v4-pro','Pro')['reasoning_default'], 'high')
        self.assertNotIn('reasoning_levels', option('scnet','scnet:Qwen3-Coder','Coder'))
        self.assertNotIn('reasoning_default', option('qianwen','qianwen:qwen3.7-plus','Qwen'))
        self.assertEqual(ai_reasoning.levels('deepseek-v4.1-flash-1214'), ai_reasoning.FULL)
        self.assertEqual(ai_reasoning.levels('scnet:Qwen3-235B-A22B'), ('fast', 'high'))
        self.assertNotIn('fast', ai_reasoning.levels('qianwen:qwen3.7-max-2026-05-17'))
        with self.assertRaises(HTTPException):
            ai_reasoning.validate('deepseek-flash','high', requested_model='unknown')
        with patch.object(ai_config, 'catalog_cache', {'opencode': {'reasoning': {
            'deepseek-flash': {'levels': [], 'protocol':'chat', 'toggle':False},
            'new-model': {'levels':['none','high'], 'protocol':'chat', 'toggle':False},
        }}}):
            self.assertEqual(ai_reasoning.levels('opencode:deepseek-flash'), ())
            self.assertTrue(ai_reasoning.supports('deepseek-flash', 'max'))
            self.assertEqual(ai_reasoning.levels('opencode:new-model'), ('fast','high'))
            payload = {}
            ai_reasoning.apply_effort(payload, 'opencode:new-model', 'fast')
            self.assertEqual(payload, {'reasoning_effort':'none'})

    async def test_selected_effort_reaches_the_correct_wire_format(self):
        cases = [
            ('qianwen:qwen3.7-max-2026-05-17', '', {}),
            ('qianwen:qwen3.7-max-2026-05-17', 'max', {'thinking_budget':32768}),
            ('qianwen:qwen3.7-plus', '', {'enable_thinking':False}),
            ('qianwen:qwen3.7-plus', 'low', {'enable_thinking':True, 'thinking_budget':4096}),
            ('qianwen:qwen3.8-flash', 'medium', {'enable_thinking':True, 'reasoning_effort':'medium'}),
            ('qianwen:qwen4-max', 'xhigh', {'enable_thinking':True, 'reasoning_effort':'xhigh'}),
            ('qianwen:qwen4-max', 'fast', {'enable_thinking':False}),
            ('doubao:Doubao-Seed-2.0-pro', 'fast', {'reasoning_effort':'minimal'}),
            ('doubao:doubao-seed-2-1-lite-260915', 'medium', {'reasoning_effort':'medium'}),
            ('deepseek-ai/DeepSeek-V3.2', 'max', {'enable_thinking':True, 'thinking_budget':32768}),
            ('scnet:Qwen3-235B-A22B', 'high', {'enable_thinking':True}),
            ('opencode:glm-5.1', 'fast', {'thinking':{'type':'disabled'}}),
            ('opencode:deepseek-flash', 'max', {'thinking':{'type':'enabled'}, 'reasoning_effort':'max'}),
            ('opencode:gemini-4-argon', 'medium', {'thinkingConfig':{'thinkingLevel':'MEDIUM'}}),
            ('opencode:qwen3.7-plus', 'max', {'thinking':{'type':'enabled','budget_tokens':32768}}),
            ('opencode:qwen3.8-max', 'medium', {'thinking':{'type':'enabled'}, 'output_config':{'effort':'medium'}}),
            ('opencode:minimax-m3', 'fast', {'thinking':{'type':'disabled'}}),
            ('opencode:gpt-5.6-luna', 'max', {'reasoning':{'effort':'max'}}),
            ('opencode:grok-4.7', 'xhigh', {'reasoning':{'effort':'xhigh'}}),
            ('custom_deep:deepseek-flash', 'high', {'reasoning':{'effort':'high'}}),
            ('custom_qwen:qwen3.8-max', 'xhigh', {'reasoning':{'effort':'xhigh'}}),
            ('custom_example:gpt-5.4', 'fast', {'reasoning':{'effort':'none'}}),
            ('custom_private:private/v2', 'medium', {'reasoning_effort':'medium'}),
        ]
        providers = {
            'custom_deep': {'api_url':'https://api.deepseek.com/v1/responses', 'protocol':'responses',
                            'models':['deepseek-flash']},
            'custom_qwen': {'api_url':'https://maas.qianwenaiapi.com/compatible-mode/v1/responses',
                            'protocol':'responses', 'models':['qwen3.8-max']},
            'custom_example': {'api_url':'https://api.openai.com/v1/responses', 'protocol':'responses',
                               'models':['gpt-5.4']},
            'custom_private': {'api_url':'https://example.test/v1/chat/completions', 'protocol':'chat',
                               'models':['private/v2'], 'reasoning_models':{'private/v2':['low','medium']}},
        }
        requests = []
        def handle(request):
            wire = json.loads(request.content)
            requests.append(wire)
            if request.url.path.endswith(':generateContent'):
                self.assertEqual(str(request.url), 'https://opencode.ai/inference/go/google/v1beta/models/gemini-4-argon:generateContent')
                return httpx.Response(200, json={'candidates':[{'content':{'role':'model','parts':[{'text':'答复'}]},
                    'finishReason':'STOP'}]})
            if request.url.path.endswith('/messages'):
                return httpx.Response(200, json={'type':'message', 'stop_reason':'end_turn',
                    'content':[{'type':'text','text':'答复'}]})
            if wire['model'] == 'gpt-5.6-luna':
                self.assertEqual(str(request.url),'https://opencode.ai/inference/go/openai/v1/responses')
            if 'input' in wire:
                return httpx.Response(200, json={'status':'completed', 'output':[
                    {'type':'message','role':'assistant','content':[{'type':'output_text','text':'答复'}]}]})
            return httpx.Response(200, json={'choices':[{'message':{'content':'答复'}, 'finish_reason':'stop'}]})
        @asynccontextmanager
        async def pool(**kwargs):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                yield client
        async def emit(*args):
            pass
        def config(model):
            url = ai_config.opencode_model_url(model, ai_config.OPENCODE_API_URL) if model.startswith('opencode:') else 'https://example.test'
            return url, 'test-key', model.split(':')[-1]
        self.enterContext(patch.object(ai_config, 'OPENCODE_API_URL','https://opencode.ai/zen/go/v1/chat/completions'))
        scope = ai_input.SCOPE.set(None)
        final = FINAL.set(True)
        try:
            with patch.object(ai_custom,'find',side_effect=providers.get), patch.object(ai_config,'catalog_cache',{}), \
                 patch.object(main,'_get_api_config',side_effect=config), patch.object(main,'ai_http_client',pool):
                for model, effort, expected in cases:
                    with self.subTest(model=model, effort=effort):
                        # Each row represents a separate question with its own call budget.
                        ai_input.SCOPE.set(None)
                        ai_input.SCOPE.set(ai_input.new_scope('问题'))
                        ai_input.SCOPE.get()['reasoning_effort'] = ai_reasoning.validate(model, effort)
                        stream = model == 'qianwen:qwen3.8-flash'
                        token = DELTA.set(emit if stream else None)
                        try:
                            await main._call_ai_with_fallback(model,[{'role':'user','content':'问题'}],max_tokens=8000)
                        finally:
                            DELTA.reset(token)
                        wire = requests[-1]
                        if 'generationConfig' in wire:
                            self.assertEqual(wire['generationConfig']['thinkingConfig'], expected['thinkingConfig'])
                            self.assertNotIn('reasoning_effort', wire)
                            self.assertNotIn('temperature', wire['generationConfig'])
                            continue
                        self.assertEqual(wire['stream'], stream)
                        self.assertEqual({k:wire[k] for k in ('enable_thinking','thinking_budget','thinking',
                            'reasoning_effort','reasoning','output_config') if k in wire}, expected)
                        if 'input' in wire:
                            self.assertFalse(wire['store'])
                        self.assertLessEqual(wire.get('max_output_tokens',wire.get('max_tokens')), 8000)
                self.assertEqual(len(requests), len(cases))
        finally:
            FINAL.reset(final)
            ai_input.SCOPE.reset(scope)

"""Production-path regressions: real assembly/guard, anonymous data, no paid APIs."""
import asyncio
import gzip
import json
import sqlite3
import tempfile
import unittest
from contextlib import asynccontextmanager, ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend import ai_client, ai_context, ai_input, ai_transport, case_ai, case_files, main, ask_cancel


def response(content, finish='stop'):
    return {'choices': [{'message': {'content': content}, 'finish_reason': finish}]}


class ReliabilityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(main, 'DB_PATH', self.root / 'anonymous.db'))
        self.stack.enter_context(patch.object(ai_context, 'CALL_AI', None))
        main.init_db()
        self.sent = []

    async def asyncTearDown(self):
        self.stack.close()
        self.temp.cleanup()

    def mock_http(self, handler):
        async def inspect_request(request):
            payload = json.loads(request.content)
            self.sent.append(payload)
            self.assertLessEqual(ai_input.size(payload['messages']) + payload['max_tokens'],
                                 ai_context.model_budget(payload['model']))
            return handler(payload)
        @asynccontextmanager
        async def client(**kwargs):
            async with httpx.AsyncClient(transport=httpx.MockTransport(inspect_request)) as value:
                yield value
        self.stack.enter_context(patch.object(main, 'ai_http_client', client))
        self.stack.enter_context(patch.object(main, '_get_api_config',
            side_effect=lambda model: ('https://anonymous.invalid/chat', 'fixture-key', model)))

    async def test_full_multi_document_sized_input_uses_verified_model_capacity(self):
        # 90,000 Chinese characters used to fail the 64KB guard even with no history.
        content = '\n'.join(f'材料{i}：' + '合同履行后不得忽略例外与否定条件。' * 2000 for i in range(3))
        self.mock_http(lambda payload: httpx.Response(200, json=response('完整回答。')))
        token = ai_input.SCOPE.set({'sections': [], 'audit': []})
        try:
            answer, used = await main._call_ai_with_fallback('deepseek-flash',
                [{'role': 'system', 'content': '完整阅读，不裁切。'}, {'role': 'user', 'content': content}], max_tokens=8000)
        finally:
            ai_input.SCOPE.reset(token)
        self.assertEqual(self.sent[0]['messages'][-1]['content'], content)
        self.assertEqual(used, 'deepseek-flash')

    async def test_multi_source_retrieval_fits_small_fallback_without_mutating_evidence(self):
        self.mock_http(lambda payload: httpx.Response(503) if payload['model'] == 'deepseek-flash'
                       else httpx.Response(200, json=response('完整回答。')))
        self.stack.enter_context(patch.object(main, '_ai_fallback_models', return_value=['fixture-small']))
        sections = [(name, f'【{name}】\n' + ('原文条件不得省略。\n' * 12000)) for name in ('甲来源', '乙来源', '丙来源')]
        messages = [{'role': 'system', 'content': 'MANDATORY_RULE\n' + ''.join(text for _, text in sections)},
                    {'role': 'user', 'content': '比较各来源的合同条件。'}]
        original = json.dumps(messages, ensure_ascii=False)
        token = ai_input.SCOPE.set({'sections': [], 'audit': []})
        try:
            ai_input.register('合同条件', sections)
            _, used = await main._call_ai_with_fallback('deepseek-flash', messages, max_tokens=8000)
            self.assertEqual(len(ai_input.SCOPE.get()['audit']), 3)
        finally:
            ai_input.SCOPE.reset(token)
        self.assertEqual(used, 'fixture-small')
        self.assertEqual(json.dumps(messages, ensure_ascii=False), original)
        self.assertTrue(all(name in self.sent[-1]['messages'][0]['content'] for name, _ in sections))
        self.assertIn('MANDATORY_RULE', self.sent[-1]['messages'][0]['content'])

    async def test_small_incompatible_fallback_does_not_abort_larger_candidate(self):
        self.mock_http(lambda payload: httpx.Response(503) if payload['model'] == 'deepseek-flash'
                       else httpx.Response(200, json=response('完成。')))
        self.stack.enter_context(patch.object(main, '_ai_fallback_models', return_value=['fixture-small', 'deepseek-v4-pro']))
        token = ai_input.SCOPE.set({'sections': [], 'audit': []})
        try:
            _, used = await main._call_ai_with_fallback('deepseek-flash',
                [{'role': 'user', 'content': '完整材料。' * 7000}], max_tokens=8000)
        finally:
            ai_input.SCOPE.reset(token)
        self.assertEqual(used, 'deepseek-v4-pro')
        self.assertEqual([item['model'] for item in self.sent], ['deepseek-flash', 'deepseek-v4-pro'])

    async def test_empty_or_wrong_content_envelope_enters_fallback(self):
        for invalid in ('', None, [{'text': 'un-normalized'}]):
            with self.subTest(invalid=invalid):
                self.mock_http(lambda payload: httpx.Response(200, json=response(invalid if payload['model'] == 'deepseek-flash' else '有效回答。')))
                self.stack.enter_context(patch.object(main, '_ai_fallback_models', return_value=['deepseek-v4-pro']))
                _, used = await main._call_ai_with_fallback('deepseek-flash', [{'role': 'user', 'content': '问题'}])
                self.assertEqual(used, 'deepseek-v4-pro')

    async def test_combined_resource_usage_keeps_provider_reports_and_unknown_attempts(self):
        def handler(payload):
            if payload['model'] == 'deepseek-flash':
                return httpx.Response(503)
            if payload['model'] == 'fixture-invalid':
                return httpx.Response(200, json={**response(''), 'usage': {
                    'prompt_tokens': 8, 'completion_tokens': 0,
                }})
            return httpx.Response(200, json={**response('完整回答。【依据1】'), 'usage': {
                'prompt_tokens': 400, 'completion_tokens': 16, 'prompt_cache_hit_tokens': 100,
                'prompt_tokens_details': {'cached_tokens': 100},
            }})

        self.mock_http(handler)
        article = {'id': 1, 'title': '匿名文章', 'content': '匿名知识库原文。'}
        request_id = 'ask_combined_resource_fixture_1'
        with patch.object(main, '_ai_fallback_models', return_value=['fixture-invalid', 'deepseek-v4-pro']), \
             patch.object(main, '_search_ask_articles', return_value=([article], [])):
            result = await main.ask_combined_sources(question='违约金如何计算？', model='deepseek-flash',
                                                    sources='knowledge', memory_enabled=False, request_id=request_id)
            other = await main.ask_question(question='你好', model='deepseek-flash', source_mode='direct_ai',
                                            memory_enabled=False)

        usage = result['request_usage']
        self.assertEqual(usage['model_requests'], 3)
        self.assertEqual(usage['timed_model_attempts'], 3)
        self.assertGreaterEqual(usage['elapsed_ms'], usage['model_wait_ms'])
        self.assertEqual(usage['usage_reported_attempts'], 2)
        self.assertEqual(usage['usage_missing_attempts'], 1)
        self.assertEqual(usage['prompt_tokens'], 408)
        self.assertEqual(usage['completion_tokens'], 16)
        self.assertEqual(usage['cache_reported_attempts'], 1)
        self.assertEqual(usage['cached_prompt_tokens'], 100)
        trace = result['research_trace'][-1]
        self.assertIn('1 次缺少完整用量回报', trace)
        self.assertIn('输入 408 token、输出 16 token', trace)
        self.assertNotIn('fixture-', trace)
        self.assertEqual(main.get_ask_progress(request_id)['result']['request_usage'], usage)
        cost = result['task_cost']
        self.assertEqual(main.get_ask_progress(request_id)['task_cost'], cost)
        self.assertEqual(cost['requests'], 3)
        self.assertEqual(cost['failed'], 1)
        self.assertEqual(cost['unpriced'], 1)
        self.assertEqual(cost['prompt_tokens'], 408)
        self.assertEqual(cost['cached_prompt_tokens'], 100)
        export = main._safe_research_trace_text(f'（第 3 步）{trace}')
        self.assertIn(trace, export)
        self.assertEqual(set(other['request_usage']), {'model_requests', 'limit'})

    async def test_live_stream_cost_is_replaced_by_final_usage_without_leaking_text(self):
        key = 'fixture_cost_live_stream'
        self.addCleanup(main._AI_ASK_PROGRESS.pop, key, None)
        snapshots = []

        async def emit(kind, text):
            status = main.get_ask_progress(key)
            self.assertNotIn('_meter', status)
            self.assertNotIn('内部草稿', str(status) + text)
            snapshots.append(status['task_cost'])

        def handler(payload):
            self.assertTrue(payload['stream_options']['include_usage'])
            frames = [
                {'choices': [{'delta': {'reasoning_content': '内部草稿'}}]},
                {'choices': [{'delta': {'content': '第一句。'}}]},
                {'choices': [{'delta': {'content': '第二句。'}, 'finish_reason': 'stop'}]},
                {'choices': [], 'usage': {'prompt_tokens': 321, 'completion_tokens': 7, 'cost': 0,
                    'prompt_tokens_details': {'cached_tokens': 44},
                    'opencode': {'list_cost': .001, 'billing_source': 'go'}}},
            ]
            body = ''.join('data: ' + json.dumps(r) + '\n\n' for r in frames) + 'data: [DONE]\n\n'
            return httpx.Response(200, text=body, headers={'content-type': 'text/event-stream'})

        self.mock_http(handler)
        self.stack.enter_context(patch.object(main, '_get_api_config',
            return_value=('https://opencode.ai/inference/go/openai/v1/chat/completions', 'fixture-key', 'deepseek-flash')))
        token = ai_transport.DELTA.set(emit)
        try:
            result = await main.ask_question(question='你好', source_mode='direct_ai',
                model='opencode:deepseek-flash', request_id=key, memory_enabled=False)
        finally:
            ai_transport.DELTA.reset(token)
        self.assertEqual(len(snapshots), 3)
        self.assertEqual(snapshots[0]['running'], 1)
        self.assertGreater(snapshots[0]['prompt_tokens'], 0)
        self.assertGreater(snapshots[-1]['completion_tokens'], snapshots[1]['completion_tokens'])
        self.assertGreater(snapshots[1]['completion_tokens'], ai_context.tokens('第一句。'))
        cost = result['task_cost']
        self.assertEqual((cost['requests'], cost['running'], cost['estimated']), (1, 0, 0))
        self.assertEqual((cost['prompt_tokens'], cost['completion_tokens'], cost['cached_prompt_tokens']), (321, 7, 44))
        self.assertEqual(cost['amounts'], {'USD': 0})
        self.assertEqual((cost['subscription'], cost['list_usd']), (1, .001))
        self.assertEqual(cost, main.get_ask_progress(key)['task_cost'])

    async def test_stream_request_accepts_compressed_json_and_rate_limit_fallback(self):
        def handler(payload):
            self.assertTrue(payload['stream'])
            limited = payload['model'] == 'deepseek-flash'
            data = {'error': 'rate limit'} if limited else {
                **response('有效回答。'), 'usage': {'prompt_tokens': 32, 'completion_tokens': 5}}
            return httpx.Response(429 if limited else 200, content=gzip.compress(json.dumps(data).encode()),
                                  headers={'content-type': 'application/json', 'content-encoding': 'gzip'})

        self.mock_http(handler)
        scope = ai_input.new_scope('匿名', track_cost=True)
        token, final = ai_input.SCOPE.set(scope), ai_transport.FINAL.set(True)
        try:
            with patch.object(main, '_get_api_config', side_effect=lambda model: (
                    'https://api.deepseek.com/chat/completions', 'fixture-key', model)), \
                    patch.object(main, '_ai_fallback_models', return_value=['deepseek-v4-pro']):
                data, used = await main._call_ai_with_fallback(
                    'deepseek-flash', [{'role': 'user', 'content': '匿名'}])
        finally:
            ai_transport.FINAL.reset(final)
            ai_input.SCOPE.reset(token)
        self.assertEqual(used, 'deepseek-v4-pro')
        self.assertEqual(data['choices'][0]['message']['content'], '有效回答。')
        cost = ai_input.task_cost(scope['meter'])
        self.assertEqual((cost['requests'], cost['failed'], cost['estimated']), (2, 1, 0))
        self.assertEqual((cost['prompt_tokens'], cost['completion_tokens']), (32, 5))

    async def test_combined_answer_reports_live_counts_before_returning_verified_text(self):
        key = 'fixture_meter_combined_stream'
        snapshots = []
        self.addCleanup(main._AI_ASK_PROGRESS.pop, key, None)

        class Body(httpx.AsyncByteStream):
            async def __aiter__(inner):
                for text in ('匿名原文', '内容。【依据1】'):
                    frame = {'choices': [{'delta': {'content': text}}]}
                    yield ('data: ' + json.dumps(frame) + '\n\n').encode()
                    status = main.get_ask_progress(key)
                    self.assertNotIn('匿名原文', str(status))
                    snapshots.append(status['task_cost'])
                yield b'data: {"choices": [], "usage": {"prompt_tokens": 510, "completion_tokens": 8, "prompt_cache_hit_tokens": 30}}\n\ndata: [DONE]\n\n'

        def handler(payload):
            self.assertTrue(payload['stream'])
            self.assertTrue(payload['stream_options']['include_usage'])
            return httpx.Response(200, stream=Body(), headers={'content-type': 'Text/Event-Stream; charset=UTF-8'})

        self.mock_http(handler)
        article = {'id': 1, 'title': '测试文章', 'content': '匿名原文内容。'}
        with patch.object(main, '_get_api_config', return_value=('https://api.deepseek.com/chat/completions',
                                                               'fixture-key', 'deepseek-flash')), \
             patch.object(main, '_search_ask_articles', return_value=([article], [])):
            result = await main.ask_combined_sources(question='违约金如何计算？', model='deepseek-flash',
                                                    sources='knowledge', memory_enabled=False, request_id=key)
        self.assertEqual(len(self.sent), 1)
        self.assertGreater(snapshots[1]['amounts']['CNY'], snapshots[0]['amounts']['CNY'])
        self.assertEqual(result['task_cost']['completion_tokens'], 8)
        self.assertEqual(result['task_cost']['cached_prompt_tokens'], 30)
        self.assertIn('匿名原文', result['answer'])

    async def test_meter_includes_planner_fallback_but_excludes_background_work(self):
        self.mock_http(lambda payload: httpx.Response(429) if payload['model'] == 'deepseek-flash'
                       else httpx.Response(200, json=response('计划完成。')))
        token = ai_input.SCOPE.set(ai_input.new_scope('匿名', track_cost=True))
        try:
            with patch.object(ai_client, 'ai_http_client', main.ai_http_client), \
                 patch.object(ai_client, 'api_config', main._get_api_config), \
                 patch.object(ai_client, 'fallback_model', return_value='deepseek-v4-pro'):
                await ai_client.call_ai_with_fallback('deepseek-flash', [{'role': 'user', 'content': '规划'}])
                async with ai_transport.background_ai():
                    await ai_client.call_ai_with_fallback('deepseek-v4-pro', [{'role': 'user', 'content': '摘要'}])
            meter = ai_input.SCOPE.get()['meter']
            self.assertEqual(len(self.sent), 3)
            self.assertEqual([(a['model'], a['status']) for a in meter['attempts']],
                             [('deepseek-flash', 'failed'), ('deepseek-v4-pro', 'estimated')])
            self.assertEqual(ai_input.task_cost(meter)['completion_tokens'], ai_context.tokens('计划完成。'))
        finally:
            ai_input.SCOPE.reset(token)

    def test_partial_reports_preserve_known_counts_and_exclude_image_bytes(self):
        token = ai_input.SCOPE.set(ai_input.new_scope('匿名', track_cost=True))
        try:
            messages = [{'role': 'user', 'content': [
                {'type': 'text', 'text': '这张图'}, {'type': 'image_url', 'image_url': {'url': 'X' * 90000}}]}]
            with ai_input.measure_model_attempt('opencode:deepseek-flash', messages) as attempt:
                self.assertLess(attempt['prompt_tokens'], 40)
                self.assertTrue(attempt['images'])
                ai_input.record_response({**response('文字'), 'usage': {'prompt_tokens': 1400, 'cost': 12}},
                                         attempt, 'https://opencode.ai.example.test/')
            self.assertEqual(attempt['prompt_tokens'], 1400)
            self.assertEqual(attempt['completion_tokens'], ai_context.tokens('文字'))
            self.assertEqual(attempt['status'], 'estimated')
            self.assertFalse(attempt['images'])
            self.assertNotIn('provider_cost_usd', attempt)
            with ai_input.measure_model_attempt('deepseek-flash', messages) as attempt:
                ai_input.record_response({**response('文字'), 'usage': {'completion_tokens': 11, 'cost': 12}},
                                         attempt, 'https://api.deepseek.com/chat/completions')
            self.assertEqual(attempt['completion_tokens'], 11)
            self.assertTrue(attempt['images'])
            self.assertNotIn('provider_cost_usd', attempt)
        finally:
            ai_input.SCOPE.reset(token)

    async def test_ocr_retry_carries_forward_only_previous_http_leg(self):
        key = 'fixture_meter_ocr_retry'
        self.addCleanup(main._AI_ASK_PROGRESS.pop, key, None)
        self.mock_http(lambda payload: httpx.Response(200, json={**response('完成。'),
            'usage': {'prompt_tokens': 51, 'completion_tokens': 12}}))

        @main._cancellable_ask_endpoint
        async def ask(question, request_id, model='deepseek-flash', case_ocr_grant='', memory_enabled=False):
            await main._call_ai_with_fallback(model, [{'role': 'user', 'content': question}])
            if not case_ocr_grant:
                raise HTTPException(409, {'code': 'CASE_OCR_CONSENT_REQUIRED', 'grant': 'unused-secret'})
            return {'answer': '完成。'}

        with self.assertRaises(HTTPException):
            await ask('你好', key)
        first = main.get_ask_progress(key)
        self.assertNotIn('unused-secret', str(first))
        self.assertEqual(first['task_cost']['requests'], 1)
        resumed = await ask('你好', key, case_ocr_grant='declined')
        self.assertEqual(resumed['task_cost']['prompt_tokens'], 102)
        self.assertEqual(resumed['task_cost']['requests'], len(self.sent))
        self.assertEqual(resumed['request_usage']['model_requests'], 1)
        with self.assertRaises(HTTPException):
            await ask('你好', key)
        independent = await ask('别的问题', key, case_ocr_grant='declined')
        self.assertEqual(independent['task_cost']['requests'], 1)

    async def test_parallel_cancel_does_not_cross_contaminate_meter(self):
        key = 'fixture_cost_cancelled'
        self.addCleanup(main._AI_ASK_PROGRESS.pop, key, None)
        ready = asyncio.Event()

        @main._cancellable_ask_endpoint
        async def ask(question, request_id, model='deepseek-flash', memory_enabled=False):
            with ai_input.measure_model_attempt(model, [{'role': 'user', 'content': question}]):
                ready.set()
                await asyncio.sleep(60)

        self.mock_http(lambda payload: httpx.Response(200, json=response('完整回答。')))
        first = asyncio.create_task(ask('你好', key))
        await asyncio.wait_for(ready.wait(), 2)
        second = await main.ask_question(question='你好', source_mode='direct_ai',
                                         model='deepseek-flash', memory_enabled=False)
        stopped = await main.cancel_ask_question(key)
        with self.assertRaises(HTTPException) as exc:
            await first
        self.assertEqual(exc.exception.status_code, 499)
        self.assertEqual(stopped['task_cost']['failed'], 1)
        self.assertEqual(stopped['task_cost']['amounts'], {})
        self.assertEqual(stopped['task_cost'], main.get_ask_progress(key)['task_cost'])
        self.assertEqual((second['task_cost']['requests'], second['task_cost']['failed']), (1, 0))

    def test_resource_values_distinguish_explicit_zero_from_missing_or_invalid(self):
        token = ai_input.SCOPE.set(ai_input.new_scope('匿名问题', track_resources=True))
        try:
            ai_input.before_request()
            ai_input.record_reported_usage({'prompt_tokens': 7, 'completion_tokens': True})
            missing = ai_input.request_usage()
            self.assertEqual(missing['usage_missing_attempts'], 1)
            self.assertNotIn('prompt_tokens', missing)

            ai_input.before_request()
            ai_input.record_reported_usage({'prompt_tokens': 0, 'completion_tokens': 0,
                                           'prompt_tokens_details': {'cached_tokens': 0}})
            ai_input.before_request()
            ai_input.record_reported_usage({'prompt_tokens': 10, 'completion_tokens': 3,
                                           'prompt_tokens_details': {'cached_tokens': 4},
                                           'prompt_cache_hit_tokens': 5})
            mixed = ai_input.request_usage()
            self.assertEqual(mixed['usage_reported_attempts'], 2)
            self.assertEqual(mixed['usage_missing_attempts'], 1)
            self.assertEqual(mixed['cache_reported_attempts'], 1)
            self.assertEqual(mixed['cached_prompt_tokens'], 0)
        finally:
            ai_input.SCOPE.reset(token)

    async def test_semantic_task_switch_does_not_retrieve_legal_materials(self):
        for question in ('给我讲一个法律相关的冷笑话', '把“合同已经履行”翻译成英文', '润色这句话：感谢配合'):
            with self.subTest(question=question):
                calls = 0
                def handler(payload):
                    nonlocal calls
                    calls += 1
                    return httpx.Response(200, json=response(json.dumps({'task': 'answer', 'sources': []}) if calls == 1 else '已按当前任务回答。'))
                self.mock_http(handler)
                with patch.object(main, 'search_articles_for_qa', side_effect=AssertionError('unnecessary KB retrieval')):
                    result = await main.ask_question(question=question, model='deepseek-flash', source_mode='hybrid')
                self.assertEqual(result['task_route'], 'answer')
                self.assertEqual(calls, 2)

    async def test_internal_default_model_has_same_budget_as_http_and_positional_calls(self):
        with main.get_db() as conn:
            conn.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES(901,'匿名案件','2026-10-28','2026-10-28')")
        def handler(payload):
            if len(self.sent) == 1:
                return httpx.Response(200, json=response(json.dumps({'queries': [{'sql': 'SELECT count(*) AS n FROM case_manager_cases'}]})))
            return httpx.Response(200, json=response(json.dumps({'answer': '共1件。【依据1】'}, ensure_ascii=False)))
        self.mock_http(handler)
        result = await main.ask_question('有多少案件', source_mode='case_database')
        self.assertIn('1', result['answer'])
        self.assertTrue(all(payload['model'] == main.DEFAULT_AI_MODEL for payload in self.sent))
        self.assertLess(max(ai_input.size(payload['messages']) for payload in self.sent), 24000)

    async def test_all_case_identity_prefetch_reaches_model_not_only_source_cards(self):
        with main.get_db() as conn:
            conn.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES(901,'匿名甲公司合同案','2026-10-28','2026-10-28')")
            conn.execute("INSERT INTO case_manager_case_numbers(case_id,case_no,court,created_at,updated_at) VALUES(901,'匿名案号','湛江市霞山区人民法院','2026-10-28','2026-10-28')")
        def handler(payload):
            sent = json.dumps(payload['messages'],ensure_ascii=False)
            self.assertIn('湛江市霞山区人民法院',sent)
            self.assertIn('匿名案号',sent)
            self.assertIn('匿名甲公司合同案',sent)
            return httpx.Response(200,json=response(json.dumps({'answer':'霞山法院在已登记资料中为湛江市霞山区人民法院，关联匿名甲公司合同案，匿名案号。【依据1】'},ensure_ascii=False)))
        self.mock_http(handler)
        result = await main.ask_question(question='霞山法院是什么',model='deepseek-flash',source_mode='case_database',memory_enabled=False)
        self.assertIn('匿名案号',result['answer'])
        self.assertEqual(len(self.sent),2)

    async def test_real_schema_and_long_six_turn_results_remain_bounded(self):
        with main.get_db() as conn:
            for index in range(12):
                conn.execute('INSERT INTO case_manager_cases(title,memo,created_at,updated_at) VALUES(?,?,?,?)',
                             (f'匿名案件{index}', '金额有条件，不得提前退款。' * 1500, '2026-10-28', '2026-10-28'))
        calls = 0
        async def call(model, messages, **options):
            nonlocal calls
            calls += 1
            ai_context.guard_messages(messages, options['max_tokens'], model=model)
            self.assertLessEqual(ai_input.size(messages) + options['max_tokens'], 24000)
            if calls < 7:
                return response(json.dumps({'queries': [{'sql': 'SELECT id AS case_id,title AS case_title,memo FROM case_manager_cases'}]})), model
            text = json.dumps(messages, ensure_ascii=False)
            self.assertIn('不能据此断言不存在', text)
            return response(json.dumps({'answer': '已核对现有记录，长正文需继续分页。【依据1】'}, ensure_ascii=False)), model
        token = ai_input.SCOPE.set({'sections': [], 'audit': []})
        try:
            result = await case_ai.answer_case_database(main.get_db, call, '核对全部案件备注', 'fixture-small')
        finally:
            ai_input.SCOPE.reset(token)
        self.assertEqual(calls, 7)
        self.assertIn('轮次上限', result['answer'])

    async def test_short_answers_do_not_trigger_paid_rewrites_and_length_does_continue(self):
        mock = AsyncMock(side_effect=[(response('42'), 'deepseek-flash'),
                                     (response('第一部分', 'length'), 'deepseek-flash'),
                                     (response('第二部分。'), 'deepseek-v4-pro')])
        with patch.object(main, '_call_ai_with_fallback', mock):
            first = await main._call_ai_answer_with_continuation('deepseek-flash', [{'role': 'user', 'content': '数字'}])
            second = await main._call_ai_answer_with_continuation('deepseek-flash', [{'role': 'user', 'content': '分析'}])
        self.assertEqual(first[0], '42')
        self.assertEqual(second[0], '第一部分第二部分。')
        self.assertEqual(second[2], 'deepseek-v4-pro')
        self.assertEqual(mock.await_count, 3)

    async def test_registered_stream_survives_disconnect_and_can_still_be_stopped(self):
        from types import SimpleNamespace
        from backend.ask_stream import register_ask_stream

        app = FastAPI()
        register_ask_stream(app, main.ask_question)
        endpoint = next(route.endpoint for route in app.routes if route.path == '/api/ask-stream')
        for stop in (False, True):
            key = f'fixture_detached_{stop}'
            self.addCleanup(main._AI_ASK_PROGRESS.pop, key, None)
            filled, release = asyncio.Event(), asyncio.Event()
            producer = None

            async def generate(model, messages, **kwargs):
                nonlocal producer
                producer = asyncio.current_task()
                for i in range(48):
                    if i == 33:
                        filled.set()
                    await ai_transport.DELTA.get()('delta', '片段')
                await release.wait()
                return '完整回答。', '', model

            request = SimpleNamespace(form=AsyncMock(return_value=dict(
                request_id=key, question='请整理要点', model='deepseek-flash',
                source_mode='direct_ai', memory_enabled='false')))
            with patch.object(main, '_call_ai_answer_with_continuation', side_effect=generate) as call:
                stream = (await endpoint(request)).body_iterator
                self.assertIn('delta', await asyncio.wait_for(anext(stream), 2))
                await asyncio.wait_for(filled.wait(), 2)
                await asyncio.wait_for(stream.aclose(), 2)
                self.assertEqual(main.get_ask_progress(key)['status'], 'running')
                if stop:
                    self.assertTrue((await main.cancel_ask_question(key))['success'])
                release.set()
                await asyncio.wait_for(producer, 2)
                state = main.get_ask_progress(key)
                call.assert_awaited_once()
                self.assertFalse(ask_cancel.cancel_task(key))
                if stop:
                    self.assertEqual(state['status'], 'cancelled')
                    self.assertNotIn('result', state)
                else:
                    self.assertEqual(state['status'], 'complete')
                    self.assertEqual(state['result']['answer'], '完整回答。')

    async def test_follow_up_resolution_stays_on_selected_model(self):
        with patch.object(main, 'DEFAULT_AI_MODEL', 'deepseek-v4-pro'), \
             patch.object(main, '_call_ai_with_fallback', new=AsyncMock(
                 return_value=(response('材料交付日期是哪天？'), 'deepseek-flash'))) as call:
            await main.ask_question(question='那是哪天？', model='deepseek-flash', source_mode='local_only',
                                    conversation_context=json.dumps([dict(role='user', content='材料交付了吗？')]),
                                    memory_enabled=False)
        self.assertGreaterEqual(call.await_count, 2)
        self.assertEqual({item.args[0] for item in call.await_args_list}, {'deepseek-flash'})

    async def test_only_unqualified_catalog_count_bypasses_generation(self):
        with main.get_db() as db:
            db.execute("INSERT INTO articles(id, title, content, source_type, created_at) VALUES (72, '匿名文章', '材料', 'file', '2026-01-01')")
            db.commit()
        generate = AsyncMock(return_value=('仅限当前材料。', '', 'deepseek-flash'))
        with patch.object(main, '_call_ai_answer_with_continuation', generate):
            question = '我的知识库有几篇文章？'
            result = await main.ask_question(question=question, source_mode='local_only', memory_enabled=False)
            self.assertEqual(result['answer'], '1 篇')
            self.assertEqual(result['task_cost']['requests'], 0)
            for text, scope in [(question, '99'), (question + '请列举标题。', None), ('我库里有几篇文章谈到履行？', None)]:
                await main.ask_question(question=text, source_mode='local_only', memory_enabled=False, article_ids=scope)
            self.assertEqual(generate.await_count, 3)

    async def test_completed_result_survives_late_cancel(self):
        key = 'fixture_late_cancel'
        main._ask_store_result(key, {'answer': '已经完成。'})
        result = await main.cancel_ask_question(key)
        self.assertFalse(result['success'])
        self.assertEqual(main.get_ask_progress(key)['status'], 'complete')
        main._AI_ASK_PROGRESS.pop(key, None)

    async def test_old_done_callback_cannot_erase_new_cancellation_handle(self):
        key = 'fixture_reused_id'
        ready = asyncio.Event()
        async def job():
            ask_cancel.register_current_task(key)
            ready.set()
            await asyncio.sleep(60)
        task = asyncio.create_task(job())
        await ready.wait()
        with self.assertRaises(HTTPException):
            ask_cancel.register_current_task(key)
        self.assertTrue(ask_cancel.cancel_task(key))
        with self.assertRaises(asyncio.CancelledError):
            await task


class MaterialExtractionTests(unittest.TestCase):
    def test_word_body_tables_nested_tables_and_hyperlinks_keep_source_order(self):
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'anonymous.docx'
            document = Document()
            document.add_paragraph('开头原文。')
            table = document.add_table(rows=1, cols=2)
            table.cell(0, 0).text = '第一类：已履行。'
            table.cell(0, 1).text = '第二类：期间届满，不得遗漏。'
            table.cell(0, 1).add_table(rows=1, cols=1).cell(0, 0).text = '嵌套表格：金额983.25元。'
            paragraph = document.add_paragraph('【本院认为】')
            link = OxmlElement('w:hyperlink'); run = OxmlElement('w:r'); text = OxmlElement('w:t')
            text.text = '链接中的裁判原文。'; run.append(text); link.append(run); paragraph._p.append(link)
            document.add_paragraph('文末例外：只有尚未履行才适用。')
            document.save(path)
            parsed = main._parse_case_local_file(path)
        text = parsed['content']
        markers = ['开头原文', '第一类', '第二类', '嵌套表格', '链接中的裁判原文', '文末例外']
        self.assertEqual([text.index(marker) for marker in markers], sorted(text.index(marker) for marker in markers))
        chunks = case_files._located_chunks(text)
        self.assertIn('【本院认为】', ''.join(row[0] for row in chunks))
        self.assertTrue(all('工作表' not in row[1] for row in chunks))
        self.assertEqual(case_files._plain_text('条件：金额 < 500 且余额 > 0。'), '条件：金额 < 500 且余额 > 0。')

    def test_mixed_pdf_requires_consent_only_for_scanned_pages_and_does_not_lose_native_text(self):
        import fitz
        from PIL import Image
        import io
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'mixed.pdf'
            doc = fitz.open()
            page = doc.new_page(); page.insert_text((50, 50), 'NATIVE_TEXT ' * 12)
            image = io.BytesIO(); Image.new('RGB', (100, 100), 'white').save(image, format='PNG')
            page = doc.new_page(); page.insert_image(fitz.Rect(20, 20, 120, 120), stream=image.getvalue())
            doc.save(path); doc.close()
            parsed = main._parse_case_local_file(path)
            self.assertTrue(parsed['needs_ocr']); self.assertEqual(parsed['ocr_pages'], [2])
            with patch.object(main, '_ocr_page_image', return_value='SCANNED_TEXT') as ocr:
                parsed = main._parse_case_local_file(path, True)
            self.assertIn('NATIVE_TEXT', parsed['content']); self.assertIn('SCANNED_TEXT', parsed['content'])
            self.assertEqual(ocr.call_count, 1)
            with patch.object(main, '_ocr_page_image', return_value=''):
                with self.assertRaises(HTTPException):
                    main._parse_case_local_file(path, True)

    def test_entity_abbreviations_resolve_registered_court_and_company_names(self):
        conn = sqlite3.connect(':memory:')
        conn.executescript("CREATE TABLE case_manager_cases(id INTEGER,title TEXT,court TEXT,source_status TEXT);"
                           "INSERT INTO case_manager_cases VALUES(1,'匿名星河置业有限公司合同案','湛江市霞山区人民法院','active');")
        try:
            schema = case_ai.database_schema(conn)
            for question in ('霞山法院是什么', '星河公司是什么'):
                self.assertEqual(case_ai.entity_lookup(conn, schema, question)['returned_rows'], 1)
        finally:
            conn.close()

    def test_long_material_batches_cover_every_span_and_keep_global_citation_ids(self):
        rows = [{'relative_path': 'a', 'display_name': '匿名材料.txt', 'chunk_index': index,
                 'locator': f'原文段{index}', 'chunk_text': f'UNIQUE_{index:03d}：' + '合同条件与金额不得删除。' * 160}
                for index in range(35)]
        captured = []
        async def call(model, messages):
            ai_context.guard_messages(messages, 5000, model=model)
            self.assertLessEqual(ai_input.size(messages) + 8000, 24000)
            captured.append(json.dumps(messages, ensure_ascii=False))
            return '已核对本批原文。[FILE:1]', '', model
        async def execute():
            token = ai_input.SCOPE.set({'sections': [], 'audit': []})
            try:
                return await case_files._answer_complete_files('完整分析全部条款', rows, 'fixture-small', '', call)
            finally:
                ai_input.SCOPE.reset(token)
        answer, _, _, selected, count = asyncio.run(execute())
        self.assertGreater(count, 1)
        all_sent = '\n'.join(captured)
        self.assertTrue(all(f'UNIQUE_{index:03d}' in all_sent for index in range(35)))
        self.assertIn(f'[FILE:{len(selected)}]', all_sent)
        self.assertTrue(answer)

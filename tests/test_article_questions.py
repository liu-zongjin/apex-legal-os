import asyncio
import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException

from backend import ai_context, ai_input, article_questions as qa


DEEPSEEK = 'https://api.deepseek.com/chat/completions'
QWEN = 'https://maas.qianwenaiapi.com/compatible-mode/v1/chat/completions'
SOURCE = {'title': '资料一', 'url': 'https://example.org/reference'}


def response(**message):
    return {'choices': [{'message': {'content': '回答', **message}, 'finish_reason': 'stop'}]}


class ArticleQuestionsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.args = dict(title='阅读材料', before='上段', after='下段', quote='选文',
                         question='怎样理解？', history=[], model='deepseek-flash')
        self.search = self.enterContext(patch.object(qa.public_web_search, 'general_web_context'))
        self.api = self.enterContext(patch.object(qa.ai_client, 'api_config',
                                                  return_value=(DEEPSEEK, 'test', 'deepseek-flash')))

    async def ask(self, data=None, **changes):
        model = changes.get('model', self.args['model'])
        self.call = AsyncMock(return_value=(data or response(), model))
        return await qa.answer_article_question(**{**self.args, **changes}, call_ai=self.call)

    async def test_quick_payload_on_real_transport_is_opt_in(self):
        from backend import main

        calls = []

        class Client:
            async def post(self, url, json, headers):
                calls.append(json)
                return httpx.Response(200, json=response())

        @asynccontextmanager
        async def client(timeout):
            yield Client()

        with patch.object(main, 'ai_http_client', client), patch.object(main, '_get_api_config', self.api):
            await qa.answer_article_question(**self.args, call_ai=main._call_ai_with_fallback)
            self.assertEqual(calls[-1]['tools'], [{'type': 'deepseek_web_search'}])
            self.assertEqual(calls[-1]['thinking'], {'type': 'disabled'})
            self.assertFalse(calls[-1]['stream'])
            await main._call_ai_with_fallback('deepseek-flash', [{'role': 'user', 'content': '普通请求'}])
            self.assertNotIn('tools', calls[-1])
            self.api.return_value = QWEN, 'test', 'qwen3.8-flash'
            self.args['model'] = 'qianwen:qwen3.8-flash'
            await qa.answer_article_question(**self.args, call_ai=main._call_ai_with_fallback)
            self.assertTrue(calls[-1]['enable_search'])
            self.assertTrue(calls[-1]['include_tool_usage'])
            self.assertFalse(calls[-1]['enable_thinking'])
            self.assertNotIn('tools', calls[-1])
        self.search.assert_not_called()

    async def test_preserves_selected_passage_and_isolates_context_and_history(self):
        scope = ai_input.new_scope('全局问题')
        token = ai_input.SCOPE.set(scope)
        context = {'other': '其他文章'}
        other = ai_context.CURRENT.set(context)
        final = qa.FINAL.set(True)
        try:
            history = [{'question': f'第{i}次问', 'answer': f'第{i}次答', 'unused': '额外字段'} for i in range(6)]
            result = await self.ask(before='远处上文' + '前' * 1300 + '邻近上文',
                                    after='邻近下文' + '后' * 1300 + '远处下文', history=history, web=False)
            self.assertIs(ai_input.SCOPE.get(), scope)
            self.assertIs(ai_context.CURRENT.get(), context)
            self.assertTrue(qa.FINAL.get())
            self.assertEqual(result['reasoning_effort'], 'fast')
            self.assertEqual(result['web_status'], 'off')
            self.assertFalse(self.call.call_args.kwargs['native_web'])
            self.assertTrue(self.call.call_args.kwargs['single_attempt'])
            messages = self.call.call_args.args[1]
            self.assertEqual([row['role'] for row in messages], ['system', 'user'])
            for value in ('阅读材料', '邻近上文', '选文', '邻近下文', '第3次问', '第5次答', '怎样理解？'):
                self.assertIn(value, messages[-1]['content'])
            for value in ('其他文章', '全局问题', '第2次答', '远处上文', '远处下文', '额外字段'):
                self.assertNotIn(value, str(messages))
            self.search.assert_not_called()
        finally:
            qa.FINAL.reset(final)
            ai_context.CURRENT.reset(other)
            ai_input.SCOPE.reset(token)

    async def test_only_structured_sources_count_as_native(self):
        citation = {'type': 'url_citation', 'url_citation': {**SOURCE, 'start_index': 0}}
        call = {'type': 'deepseek_web_search', 'status': 'completed', 'sources': [
            {'url': 'javascript:alert(1)'}, {'url': 'https://user@host.test'}, {'url': 'http://127.0.0.1'},
            {**SOURCE, 'snippet': '检索词'}]}
        for data in (response(annotations=[citation, citation]), response(server_tool_calls=[{'calls': [call]}])):
            result = await self.ask(data)
            self.assertEqual(result['web_status'], 'native')
            self.assertEqual(result['external_sources'], [SOURCE])
        failed = {**call, 'status': 'failed'}
        result = await self.ask(response(content='参考 https://example.org', server_tool_calls=[{'calls': [failed]}]))
        self.assertEqual(result['web_status'], 'unavailable')
        self.assertEqual(result['external_sources'], [])
        self.search.assert_not_called()

    async def test_qwen_intent_does_not_guarantee_search_results(self):
        self.api.return_value = QWEN, 'test', 'qwen4-max'
        result = await self.ask({**response(), 'usage': {'x_tools': {'search': {'count': 1}}}},
                                model='qianwen:qwen4-max')
        self.assertEqual(result['web_status'], 'unavailable')
        self.assertIn('已请求联网', result['web_search_warning'])
        self.assertEqual(result['external_sources'], [])
        self.call.assert_awaited_once()
        self.search.assert_not_called()

    async def test_gateway_gets_only_bounded_public_terms_and_no_native_tools(self):
        self.api.return_value = DEEPSEEK.replace('.com/', '.com.example.org/'), 'test', 'deepseek-flash'
        self.search.return_value = '[WEB:1] 检索内容', [{**SOURCE, 'source_type': 'public_web'}], ''
        result = await self.ask(quote='代号甲的债权人撤销权诉讼，见《中华人民共和国民法典》第157条。',
                                question='编号 1234567 的到期债权如何处理？')
        query = self.search.call_args.args[0]
        self.assertEqual(set(query.split()), {'到期债权', '债权人撤销权', '民法典第157条'})
        self.assertEqual(self.search.call_args.kwargs['plan']['queries'], [query])
        self.assertFalse(self.call.call_args.kwargs['native_web'])
        self.assertIn('[WEB:1] 检索内容', self.call.call_args.args[1][-1]['content'])
        self.assertEqual(result['web_status'], 'searched')
        self.assertEqual(result['external_sources'], [SOURCE])

    async def test_missing_model_key_prevents_public_search(self):
        self.api.return_value = 'https://gateway.test/chat/completions', '', 'other'
        with self.assertRaises(HTTPException) as failure:
            await self.ask(quote='债权人撤销权')
        self.assertEqual(failure.exception.status_code, 500)
        self.search.assert_not_called()
        self.call.assert_not_called()

    async def test_no_keywords_or_timeout_still_answers_without_external_evidence(self):
        self.api.return_value = 'https://gateway.test/chat/completions', 'test', 'other'
        result = await self.ask(quote='编号 1234567')
        self.search.assert_not_called()
        self.assertEqual(result['web_status'], 'unavailable')
        self.search.side_effect = asyncio.TimeoutError
        result = await self.ask(quote='强制执行')
        self.assertEqual(result['answer'], '回答')
        self.assertIn('超时', result['web_search_warning'])
        self.assertEqual(result['external_sources'], [])
        self.call.assert_awaited_once()

    async def test_tool_rejection_retries_same_model_without_search_and_missing_config_does_not(self):
        for failure in (HTTPException(502, 'HTTP 400'), ({'error': {'message': 'error'}}, 'deepseek-flash')):
            call = AsyncMock(side_effect=[failure, (response(), 'deepseek-flash')])
            result = await qa.answer_article_question(**self.args, call_ai=call)
            self.assertEqual(result['web_status'], 'unavailable')
            self.assertEqual([row.kwargs['native_web'] for row in call.call_args_list], [True, False])
            self.assertEqual([row.args[0] for row in call.call_args_list], ['deepseek-flash'] * 2)
        self.search.assert_not_called()

    async def test_provider_errors_never_echo_prompt_but_local_validation_is_preserved(self):
        for status in (413, 500, 502, 504):
            detail = '选文超长' if status == 413 else 'HTTP 401 供应商回显的选文'
            call = AsyncMock(side_effect=HTTPException(status, detail))
            with self.assertRaises(HTTPException) as error:
                await qa.answer_article_question(**self.args, call_ai=call)
            self.assertEqual(error.exception.status_code, status)
            if status == 413:
                self.assertEqual(error.exception.detail, detail)
            else:
                self.assertNotIn('回显', error.exception.detail)
                self.assertEqual(error.exception.headers['Cache-Control'], 'no-store')
            call.assert_awaited_once()

    async def test_cancelled_search_does_not_trigger_model_call_or_keep_its_context(self):
        original = ai_input.SCOPE.get()
        self.api.return_value = 'https://gateway.test/chat/completions', 'test', 'other'
        self.search.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.ask(quote='执行回转')
        self.assertIs(ai_input.SCOPE.get(), original)
        self.call.assert_not_called()

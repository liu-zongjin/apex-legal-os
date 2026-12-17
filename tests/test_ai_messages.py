"""Anonymous OpenCode Go Messages fixtures for both Stella request paths."""
import json
import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import httpx

from backend import ai_client, ai_config, ai_input, ai_messages, main
from backend.ai_transport import DELTA, FINAL

URL = 'https://opencode.ai/inference/go/anthropic/v1/messages'
HISTORY = [
    {'role': 'system', 'content': 'First'},
    {'role': 'system', 'content': 'Second'},
    {'role': 'user', 'content': 'First question'},
    {'role': 'assistant', 'content': 'First answer'},
    {'role': 'user', 'content': [
        {'type': 'text', 'text': 'Read this page'},
        {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,YQ==', 'detail': 'high'}}]},
]


def stream(*events):
    return httpx.Response(200, headers={'content-type': 'text/event-stream'},
                          text=''.join('data: ' + json.dumps(event) + '\n\n' for event in events))


class MessagesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        chat = 'https://opencode.ai/zen/go/v1/chat/completions'
        self.enterContext(patch.object(ai_config, 'catalog_cache', {}))
        self.enterContext(patch.object(ai_config, 'OPENCODE_API_URL', chat))
        self.enterContext(patch.object(ai_client, 'OPENCODE_API_URL', chat))
        self.enterContext(patch.object(ai_client, 'OPENCODE_API_KEY', 'fixture'))

    async def test_manual_history_image_and_reasoning_controls(self):
        requests = []

        def handle(request):
            requests.append(request)
            return httpx.Response(200, json={'type': 'message', 'stop_reason': 'end_turn',
                'content': [{'type': 'thinking', 'thinking': 'private'}, {'type': 'text', 'text': 'OK'}]})

        @asynccontextmanager
        async def pool(**kwargs):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                yield client

        with patch.object(ai_client, 'ai_http_client', pool), patch.object(main, 'ai_http_client', pool):
            answer, _ = await ai_client.call_ai_with_fallback('opencode:minimax-m3', HISTORY, max_tokens=300)
            self.assertEqual(answer['choices'][0]['message']['content'], 'OK')
            self.assertEqual(answer['usage'], {})
            self.assertNotIn('private', str(answer))
            scope = ai_input.SCOPE.set(ai_input.new_scope('Question'))
            final = FINAL.set(True)
            try:
                for model, level in [('qwen3.7-plus', 'high'), ('minimax-m3', 'fast'), ('qwen4-max', 'xhigh')]:
                    ai_input.SCOPE.get()['reasoning_effort'] = level
                    await main._call_ai_with_fallback('opencode:' + model, HISTORY, single_attempt=True)
            finally:
                FINAL.reset(final)
                ai_input.SCOPE.reset(scope)
        for request in requests:
            self.assertEqual(str(request.url), URL)
            self.assertEqual(request.headers['authorization'], 'Bearer fixture')
            self.assertIn('x-opencode-session', request.headers)
            body = json.loads(request.content)
            self.assertEqual(body['system'], 'First\n\nSecond')
            self.assertEqual(body['messages'][:2], HISTORY[2:4])
            self.assertEqual(body['messages'][2]['content'][1], {'type': 'image', 'source': {
                'type': 'base64', 'media_type': 'image/jpeg', 'data': 'YQ=='}})
            self.assertFalse(body['stream'])
            self.assertNotIn('reasoning_effort', body)
            self.assertNotIn('previous_response_id', body)
        background, budget, off, effort = [json.loads(req.content) for req in requests]
        self.assertNotIn('thinking', background)
        self.assertEqual(background['max_tokens'], 300)
        self.assertEqual(budget['thinking'], {'type': 'enabled', 'budget_tokens': 16384})
        self.assertEqual(off['thinking'], {'type': 'disabled'})
        self.assertNotIn('temperature', off)
        self.assertEqual(effort['output_config'], {'effort': 'xhigh'})
        self.assertEqual(effort['thinking']['type'], 'enabled')

    async def test_stream_keeps_answer_only_and_accounts_for_cached_input(self):
        def handle(request):
            body = json.loads(request.content)
            self.assertTrue(body['stream'])
            self.assertEqual(body['output_config'], {'effort': 'medium'})
            return stream(
                {'type': 'message_start', 'message': {'usage': {'input_tokens': 12, 'output_tokens': 1}}},
                {'type': 'content_block_delta', 'delta': {'type': 'thinking_delta', 'thinking': 'private'}},
                {'type': 'content_block_delta', 'delta': {'type': 'signature_delta', 'signature': 'private'}},
                {'type': 'content_block_start', 'content_block': {'type': 'text', 'text': ''}},
                {'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': '答案'}},
                {'type': 'message_delta', 'delta': {'stop_reason': 'max_tokens'}, 'usage': {
                    'output_tokens': 9, 'cache_read_input_tokens': 7, 'cache_creation_input_tokens': 3,
                    'cost': 0, 'opencode': {'list_cost': 0.5, 'billing_source': 'go', 'extra': 'private'}}},
                {'type': 'message_stop'})

        @asynccontextmanager
        async def pool(**kwargs):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                yield client

        callback = AsyncMock()
        state = ai_input.new_scope('Question', track_cost=True)
        state['reasoning_effort'] = 'medium'
        scope, final, delta = ai_input.SCOPE.set(state), FINAL.set(True), DELTA.set(callback)
        try:
            with patch.object(main, 'ai_http_client', pool):
                result, _ = await main._call_ai_with_fallback('opencode:qwen3.8-max', HISTORY)
            self.assertEqual([c.args for c in callback.await_args_list], [('reset', ''), ('delta', '答案')])
            self.assertEqual(result['choices'][0]['finish_reason'], 'length')
            self.assertEqual(result['usage']['total_tokens'], 31)
            self.assertNotIn('private', str(result))
            cost = ai_input.task_cost(state['meter'])
            self.assertEqual((cost['prompt_tokens'], cost['cached_prompt_tokens'], cost['completion_tokens']), (22, 7, 9))
            self.assertEqual(cost['list_usd'], .5)
        finally:
            DELTA.reset(delta)
            FINAL.reset(final)
            ai_input.SCOPE.reset(scope)

    async def test_failure_and_missing_terminal_event(self):
        payload = {'model': 'qwen4-max', 'messages': HISTORY, 'max_tokens': 100}
        for response in [stream({'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}}),
                         stream({'type': 'message_stop'}), stream({'type': 'error'}),
                         httpx.Response(200, json={'error': {'message': 'bad request'}})]:
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response)) as client:
                with self.assertRaises(httpx.RemoteProtocolError):
                    await ai_messages.call_messages(client, URL, payload, {}, AsyncMock())
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(429))) as client:
            self.assertEqual((await ai_messages.call_messages(client, URL, payload, {})).status_code, 429)

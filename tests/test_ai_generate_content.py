"""Anonymous Gemini GenerateContent request/response fixtures."""
import json
import unittest
from unittest.mock import AsyncMock

import httpx

from backend.ai_generate_content import call_generate_content

URL = 'https://opencode.ai/inference/go/google/v1beta/models/gemini-4-argon:generateContent'
PAYLOAD = {'max_tokens': 8000, 'temperature': .1, 'messages': [
    {'role': 'system', 'content': 'First'}, {'role': 'system', 'content': 'Second'},
    {'role': 'user', 'content': 'A'}, {'role': 'assistant', 'content': 'B'},
    {'role': 'user', 'content': [{'type': 'text', 'text': 'C'},
                                 {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,YQ=='}}]}]}


def sse(*events):
    return httpx.Response(200, headers={'content-type': 'text/event-stream'},
                          text=''.join('data: ' + json.dumps(event) + '\n\n' for event in events))


class GenerateContentTests(unittest.IsolatedAsyncioTestCase):
    async def test_history_images_and_thinking_level(self):
        requests = []

        def send(request):
            self.assertEqual(str(request.url), URL)
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={'candidates': [{'finishReason': 'STOP', 'content': {'parts': [
                {'text': 'private', 'thought': True}, {'text': '答案', 'thoughtSignature': 'private'}]}}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
            for effort in ('', 'low', 'medium', 'high'):
                response = await call_generate_content(client, URL, dict(PAYLOAD, reasoning_effort=effort), {})
                self.assertEqual(response.json()['choices'][0]['message']['content'], '答案')
                self.assertNotIn('private', response.text)
                self.assertEqual(response.json()['usage'], {})
        self.assertEqual(requests[0]['generationConfig'], {'maxOutputTokens': 8000})
        self.assertEqual([r['generationConfig']['thinkingConfig']['thinkingLevel'] for r in requests[1:]],
                         ['LOW', 'MEDIUM', 'HIGH'])
        self.assertEqual(requests[0]['systemInstruction']['parts'], [{'text': 'First'}, {'text': 'Second'}])
        contents = requests[0]['contents']
        self.assertEqual([row['role'] for row in contents], ['user', 'model', 'user'])
        self.assertEqual(contents[2]['parts'][1], {'inlineData': {'mimeType': 'image/jpeg', 'data': 'YQ=='}})

    async def test_stream_excludes_thoughts_and_counts_usage_once(self):
        def send(request):
            self.assertEqual(str(request.url), URL.replace(':generateContent', ':streamGenerateContent?alt=sse'))
            return sse(
                {'candidates': [{'content': {'parts': [{'thought': True, 'text': 'private'}, {'text': 'A'}]}}],
                 'usageMetadata': {'promptTokenCount': 20, 'candidatesTokenCount': 1}},
                {'candidates': [{'finishReason': 'MAX_TOKENS', 'content': {'parts': [{'text': 'B'}]}}]},
                {'usageMetadata': {'promptTokenCount': 20, 'cachedContentTokenCount': 3, 'candidatesTokenCount': 2,
                                   'thoughtsTokenCount': 5, 'totalTokenCount': 27, 'cost': 0,
                                   'opencode': {'billing_source': 'go', 'list_cost': 0.1, 'extra': 'private'}}})

        callback = AsyncMock()
        async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
            response = await call_generate_content(client, URL, PAYLOAD, {}, callback)
        self.assertEqual([call.args for call in callback.await_args_list], [('reset', ''), ('delta', 'A'), ('delta', 'B')])
        self.assertNotIn('private', response.text)
        self.assertEqual(response.json()['choices'][0]['finish_reason'], 'length')
        self.assertEqual(response.json()['usage'], {
            'prompt_tokens': 20, 'prompt_tokens_details': {'cached_tokens': 3}, 'completion_tokens': 7,
            'total_tokens': 27, 'cost': 0, 'opencode': {'billing_source': 'go', 'list_cost': 0.1}})

    async def test_errors_and_truncation(self):
        for response in (sse({'candidates': [{'content': {'parts': [{'text': 'partial'}]}}]}),
                         sse({'error': {'message': 'error'}}), httpx.Response(200, text='malformed')):
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response)) as client:
                with self.assertRaises(httpx.RemoteProtocolError):
                    await call_generate_content(client, URL, PAYLOAD, {}, AsyncMock())
        for status, response in [(429, httpx.Response(429)), (400, sse({'promptFeedback': {'blockReason': 'SAFETY'}}))]:
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response)) as client:
                result = await call_generate_content(client, URL, PAYLOAD, {}, AsyncMock())
                self.assertEqual(result.status_code, status)

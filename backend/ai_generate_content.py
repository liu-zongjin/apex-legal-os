"""OpenCode Go's Google GenerateContent route, normalized to Stella chat choices."""
import json

import httpx

from .ai_input import count_delta
from .ai_transport import FINAL, supports_stream_usage


def _parts(content):
    if isinstance(content, str):
        return [{'text': content}]
    parts = []
    for block in content:
        if block['type'] == 'text':
            parts.append({'text': block['text']})
        elif block['type'] == 'image_url':
            header, _, data = block['image_url']['url'].partition(';base64,')
            if header not in {'data:image/jpeg', 'data:image/png', 'data:image/webp'} or not data:
                raise ValueError('Gemini 需要本地图片数据')
            parts.append({'inlineData': {'mimeType': header[5:], 'data': data}})
        else:
            raise ValueError('Gemini 不支持此输入内容')
    return parts


def _request(payload):
    config = {'maxOutputTokens': payload['max_tokens']}
    if payload.get('reasoning_effort'):
        config['thinkingConfig'] = {'thinkingLevel': payload['reasoning_effort'].upper()}
    body = {'contents': [], 'generationConfig': config}
    for message in payload['messages']:
        parts = _parts(message['content'])
        if message['role'] == 'system':
            body.setdefault('systemInstruction', {'parts': []})['parts'].extend(parts)
        else:
            role = {'user': 'user', 'assistant': 'model'}[message['role']]
            body['contents'].append({'role': role, 'parts': parts})
    return body


def _usage(metadata):
    # Cached tokens are part of the prompt. Thinking tokens are reported
    # separately from candidate text and count toward billable output.
    usage = {}
    if 'promptTokenCount' in metadata:
        usage['prompt_tokens'] = metadata['promptTokenCount']
    if 'cachedContentTokenCount' in metadata:
        usage['prompt_tokens_details'] = {'cached_tokens': metadata['cachedContentTokenCount']}
    if 'candidatesTokenCount' in metadata or 'thoughtsTokenCount' in metadata:
        usage['completion_tokens'] = metadata.get('candidatesTokenCount', 0) + metadata.get('thoughtsTokenCount', 0)
    if 'totalTokenCount' in metadata:
        usage['total_tokens'] = metadata['totalTokenCount']
    if 'cost' in metadata:
        usage['cost'] = metadata['cost']
    if isinstance(metadata.get('opencode'), dict):
        usage['opencode'] = {key: metadata['opencode'][key] for key in
                             ('list_cost', 'estimated', 'billing_source') if key in metadata['opencode']}
    return usage


async def _read(response, callback=None, attempt_cost=None):
    if response.status_code != 200:
        await response.aread()
        return response

    async def chunks():
        if 'text/event-stream' not in response.headers.get('content-type', '').lower():
            await response.aread()
            yield response.json()
            return
        async for line in response.aiter_lines():
            if line.startswith('data:'):
                yield json.loads(line[5:])

    content, size, metadata, finish = [], 0, {}, None
    try:
        async for chunk in chunks():
            if chunk.get('error'):
                raise httpx.RemoteProtocolError('Gemini 在生成过程中返回错误')
            if (chunk.get('promptFeedback') or {}).get('blockReason'):
                return httpx.Response(400, text='Gemini 拒绝了本次请求')
            metadata.update(chunk.get('usageMetadata') or {})
            for candidate in chunk.get('candidates') or []:
                if candidate.get('index', 0) != 0:
                    continue
                finish = candidate.get('finishReason') or finish
                if finish and finish not in {'STOP', 'MAX_TOKENS'}:
                    return httpx.Response(400, text='Gemini 未能提供完整回答')
                for part in (candidate.get('content') or {}).get('parts') or []:
                    if part.get('thought') or 'text' not in part:
                        continue
                    text = part['text']
                    if not isinstance(text, str):
                        raise ValueError('invalid text')
                    size += len(text)
                    if size > 1_000_000:
                        raise httpx.RemoteProtocolError('Gemini 回答超过显示上限')
                    content.append(text)
                    count_delta(attempt_cost, text)
                    if callback is not None and text:
                        await callback('delta', text)
        if not finish:
            raise httpx.RemoteProtocolError('Gemini 连接中断，回答尚未完成')
        return httpx.Response(200, json={
            'choices': [{'message': {'role': 'assistant', 'content': ''.join(content), 'reasoning_content': ''},
                         'finish_reason': 'length' if finish == 'MAX_TOKENS' else 'stop'}],
            'usage': _usage(metadata),
        })
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        raise httpx.RemoteProtocolError('Gemini 接口返回了无效数据') from exc


async def call_generate_content(client, url, payload, headers, callback=None, attempt_cost=None):
    body = _request(payload)
    if callback is None and not (FINAL.get() and supports_stream_usage(url, attempt_cost)):
        return await _read(await client.post(url, json=body, headers=headers))
    if callback is not None:
        await callback('reset', '')
    endpoint = url.removesuffix(':generateContent') + ':streamGenerateContent?alt=sse'
    async with client.stream('POST', endpoint, json=body, headers=headers) as response:
        return await _read(response, callback, attempt_cost)

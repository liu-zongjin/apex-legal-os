"""OpenCode Go Messages transport. Replay local history and return ordinary choices."""
from __future__ import annotations

import json

import httpx

from .ai_input import count_delta
from .ai_transport import FINAL, supports_stream_usage


def _content(value):
    if isinstance(value, str):
        return value
    blocks = []
    for part in value:
        if part['type'] == 'text':
            blocks.append({'type': 'text', 'text': part['text']})
        elif part['type'] == 'image_url':
            # Stella's document renderer supplies local images as data URLs.
            header, _, encoded = part['image_url']['url'].partition(';base64,')
            if header not in {'data:image/jpeg', 'data:image/png', 'data:image/gif', 'data:image/webp'} or not encoded:
                raise ValueError('Messages 接口需要本地图片数据')
            blocks.append({'type': 'image', 'source': {
                'type': 'base64', 'media_type': header[5:], 'data': encoded}})
        else:
            raise ValueError('Messages 接口不支持此内容类型')
    return blocks


def _request(payload, stream):
    body = {key: payload[key] for key in ('model', 'max_tokens', 'thinking', 'output_config') if key in payload}
    if body['model'].startswith('qwen') and 'temperature' in payload:
        body['temperature'] = payload['temperature']
    body.update(messages=[], stream=stream)
    system = []
    for message in payload['messages']:
        role = message['role']
        if role == 'system':
            system.append(message['content'])
        elif role in {'user', 'assistant'}:
            body['messages'].append({'role': role, 'content': _content(message['content'])})
        else:
            raise ValueError('Messages 接口不支持此消息角色')
    if system:
        body['system'] = '\n\n'.join(system)
    return body


def _result(text, stop, usage):
    if stop not in {'end_turn', 'stop_sequence', 'max_tokens', 'refusal'} or len(text) > 1_000_000:
        raise httpx.RemoteProtocolError('Messages 接口未返回有效的回答结束标记或回答超长')
    # Messages input_tokens excludes cache hits and writes. Missing counters
    # must remain missing, so the existing cost meter can mark estimates.
    counts = {}
    inputs = (usage.get('input_tokens'), usage.get('cache_read_input_tokens', 0),
              usage.get('cache_creation_input_tokens', 0))
    if all(type(value) is int and value >= 0 for value in inputs):
        counts['prompt_tokens'] = sum(inputs)
        if 'cache_read_input_tokens' in usage:
            counts['prompt_tokens_details'] = {'cached_tokens': inputs[1]}
    if type(usage.get('output_tokens')) is int and usage['output_tokens'] >= 0:
        counts['completion_tokens'] = usage['output_tokens']
        if 'prompt_tokens' in counts:
            counts['total_tokens'] = counts['prompt_tokens'] + counts['completion_tokens']
    if 'cost' in usage:
        counts['cost'] = usage['cost']
    if isinstance(usage.get('opencode'), dict):
        counts['opencode'] = {key: usage['opencode'][key] for key in
                              ('list_cost', 'estimated', 'billing_source') if key in usage['opencode']}
    return httpx.Response(200, json={
        'choices': [{'message': {'role': 'assistant', 'content': text, 'reasoning_content': ''},
                     'finish_reason': 'length' if stop == 'max_tokens' else 'stop'}],
        'usage': counts,
    })


def _nonstream(response):
    if response.status_code != 200:
        return response
    try:
        data = response.json()
        if data.get('error') or not isinstance(data['content'], list):
            raise ValueError('invalid message')
        text = ''.join(block['text'] for block in data['content'] if block['type'] == 'text')
        return _result(text, data['stop_reason'], data.get('usage') or {})
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise httpx.RemoteProtocolError('Messages 接口返回了无效数据') from exc


async def call_messages(client, url, payload, headers, callback=None, attempt_cost=None):
    """Only final answer text reaches the UI. Thought and signature blocks stay private."""
    streaming = callback is not None or (FINAL.get() and supports_stream_usage(url, attempt_cost))
    body = _request(payload, streaming)
    if not streaming:
        return _nonstream(await client.post(url, json=body, headers=headers))
    if callback is not None:
        await callback('reset', '')
    async with client.stream('POST', url, json=body, headers=headers) as response:
        if response.status_code != 200 or 'text/event-stream' not in response.headers.get('content-type', '').lower():
            await response.aread()
            return _nonstream(response)
        parts, size, usage, stop = [], 0, {}, None
        async for line in response.aiter_lines():
            if not line.startswith('data:'):
                continue
            try:
                event = json.loads(line[5:])
                kind = event['type']
                text = ''
                if kind == 'error':
                    raise httpx.RemoteProtocolError('Messages 服务在生成过程中返回错误')
                if kind == 'message_start':
                    usage.update(event['message'].get('usage') or {})
                    # The initial output count is provisional. Only the final
                    # message_delta reports cumulative output and gateway cost.
                    usage.pop('output_tokens', None)
                elif kind == 'content_block_start':
                    block = event['content_block']
                    if block['type'] == 'text':
                        text = block['text']
                elif kind == 'content_block_delta':
                    delta = event['delta']
                    if delta['type'] == 'text_delta':
                        text = delta['text']
                    elif delta['type'] == 'thinking_delta':
                        count_delta(attempt_cost, delta['thinking'])
                elif kind == 'message_delta':
                    stop = event['delta'].get('stop_reason') or stop
                    usage.update(event.get('usage') or {})
                elif kind == 'message_stop':
                    return _result(''.join(parts), stop, usage)
                if not isinstance(text, str):
                    raise ValueError('invalid text delta')
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise httpx.RemoteProtocolError('Messages 接口返回了无效的流式数据') from exc
            if text:
                size += len(text)
                if size > 1_000_000:
                    raise httpx.RemoteProtocolError('Messages 回答超过显示上限')
                parts.append(text)
                count_delta(attempt_cost, text)
                if callback is not None:
                    await callback('delta', text)
        raise httpx.RemoteProtocolError('Messages 连接中断，回答尚未完成')

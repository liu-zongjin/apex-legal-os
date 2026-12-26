from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Tuple

import httpx

from .ai_capabilities import has_image_input
from .ai_transport import ai_http_client, provider_client
from .ai_responses import call_responses

from .ai_config import (
    ARK_API_KEY,
    ARK_API_URL,
    DEEPSEEK_API_KEY,
    DEEPSEEK_API_URL,
    QIANWEN_API_KEY,
    QIANWEN_API_URL,
    OPENCODE_API_KEY,
    OPENCODE_API_URL,
    SCNET_API_KEY,
    SCNET_API_URL,
    SILICONFLOW_API_KEY,
    SILICONFLOW_API_URL,
    ai_catalog,
    request_model_id,
    effective_temperature,
    opencode_request_headers,
    opencode_model_url,
    opencode_protocol,
    uses_responses,
)

FALLBACK_STATUS_CODES = {402, 429}


def native_go_transport(model):
    """Go models which require a different request and response format."""
    protocol = opencode_protocol(model)
    if protocol == 'messages':
        from .ai_messages import call_messages
        return call_messages
    if protocol == 'generate-content':
        from .ai_generate_content import call_generate_content
        return call_generate_content
    return None


def fallback_model() -> str:
    """降级备用模型（可在 AI API 管理页修改）。"""
    from .ai_config import effective_purpose_model
    return effective_purpose_model("fallback")


def api_config(model: str) -> Tuple[str, str, str]:
    model = request_model_id(model)
    from .ai_custom import resolve
    if model.startswith('custom_'):return resolve(model)
    if model.startswith("qianwen:"):
        return QIANWEN_API_URL, QIANWEN_API_KEY, model.partition(":")[2]
    if model.startswith("doubao:"):
        mapping = {
            "Doubao-Seed-2.0-pro": "ep-20260505135746-4798d",
            "Doubao-Seed-2.0-lite": "ep-20260505155909-kzbtw",
            "Doubao-Seed-2.0-mini": "doubao-seed-2-0-mini-260428",
        }
        name = model[len("doubao:"):]
        return ARK_API_URL, ARK_API_KEY, mapping.get(name, name)
    if model.startswith("scnet:"):
        return SCNET_API_URL, SCNET_API_KEY, model[len("scnet:"):]
    if model.startswith("opencode:"):
        return opencode_model_url(model, OPENCODE_API_URL), OPENCODE_API_KEY, model[len("opencode:"):]
    if "/" in model:
        return SILICONFLOW_API_URL, SILICONFLOW_API_KEY, model
    return DEEPSEEK_API_URL, DEEPSEEK_API_KEY, model


def model_available(model: str) -> bool:
    return not ai_catalog.is_retired_model(model) and bool(api_config(model)[1])


async def call_ai_with_fallback(
    model: str,
    messages: List[Dict[str, str]],
    temperature: float = 0.1,
    max_tokens: int = 1200,
    *,
    single_attempt: bool = False,
    quote_review: bool = False,
) -> Tuple[Dict[str, Any], str]:
    single_attempt = single_attempt or quote_review
    async def request(selected: str):
        url, key, real_model = api_config(selected)
        if not key:
            raise RuntimeError(f"AI 服务未配置密钥：{selected}")
        timeout = 120.0 if uses_responses(selected) or selected in {"deepseek-reasoner", "deepseek-ai/DeepSeek-R1"} else 60.0
        payload = {
            "model": real_model,
            "messages": messages,
            "temperature": effective_temperature(real_model, temperature),
            "max_tokens": max_tokens,
            "stream": False,
        }
        if selected.startswith('qianwen:'):
            from .ai_reasoning import qianwen_default
            payload.update(qianwen_default(selected))
        if selected.startswith('custom_'):
            from .ai_custom import chat_options
            payload.pop('temperature',None);payload.pop('max_tokens',None)
            payload.update(chat_options(selected,max_tokens,temperature))
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if selected.startswith("opencode:"):
            headers = opencode_request_headers(key)
        # 工具规划只需很短的 JSON。网关在响应前断开时重试一次即可；
        # 不把超时重试留给这里，避免占满问答总时长。
        for attempt, delay in enumerate((0.0,) if single_attempt else (0.0, 0.8)):
            if delay:
                await asyncio.sleep(delay)
            try:
                timeout_config = httpx.Timeout(
                    timeout,
                    connect=min(15.0, timeout),
                    write=min(30.0, timeout),
                    pool=15.0,
                )
                async with provider_client(url, timeout=timeout_config, pool=ai_http_client) as client:
                    from . import ai_input
                    ai_input.before_request()
                    with ai_input.measure_model_attempt(request_model_id(selected), messages) as attempt_cost:
                        if uses_responses(selected):
                            response = await call_responses(client, url, real_model, messages, max_tokens, headers)
                        elif native := native_go_transport(selected):
                            response = await native(client, url, payload, headers)
                        else:
                            response = await client.post(url, headers=headers, json=payload)
                        data = response.json() if response.status_code == 200 else None
                        ai_input.record_response(data, attempt_cost, url)
                        return response, data
            except (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError):
                if single_attempt or attempt == 1:
                    raise
        raise RuntimeError("AI 请求未返回结果")

    response, data = await request(model)
    actual_model = model
    fallback = model if single_attempt else fallback_model()
    if response.status_code in FALLBACK_STATUS_CODES and model != fallback and not has_image_input(messages):
        response, data = await request(fallback)
        actual_model = fallback
    if response.status_code != 200:
        raise RuntimeError(f"AI 服务错误（{response.status_code}）：{response.text[:500]}")
    return data, actual_model

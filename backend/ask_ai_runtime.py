"""Foreground AI requests, per-provider fallback and completion of truncated answers.

The shared AI client supplies provider configuration and protocol adapters. Interactive
answers additionally fit each candidate's own context, stream final output and retain
the successful candidate's evidence audit across continuation requests.
"""

from __future__ import annotations

import asyncio
import copy
import re
import socket
from typing import Callable, NamedTuple, Optional

import httpx
from fastapi import HTTPException

from . import ai_client, ai_config, ai_context, ai_input, ai_reasoning
from .ai_transport import DELTA, FINAL, final_answer


class AskProviders(NamedTuple):
    """Application provider hooks resolved at the start of a model request."""

    api_config: Callable
    timeout_for: Callable
    fallback_models: Callable
    opencode_headers: Callable
    provider_client: Callable
    pool: Callable
    supports_stream_usage: Callable
    streamed_response: Callable


def _get_timeout(model: str) -> float:
    """根据模型返回超时时间（推理模型更长）。"""
    # 配置页中的供应商前缀只是路由标识。超时策略必须按真实模型名判断，
    # 否则 ``opencode:deepseek-flash`` 会错误落到 60 秒默认值。
    real_model = str(model or "").split(":", 1)[-1]
    if ai_config.uses_responses(model):
        return 180.0
    if real_model == "deepseek-v4-pro" and str(model).startswith("opencode:"):
        # OpenCode Go 的非流式 Pro 请求超过约两分钟时更容易被网关中断。
        # 给它足够的推理窗口，但在此后尽快交给稳定的备用模型完成回答。
        return 120.0
    if real_model in (
        "deepseek-v4-pro",
        "deepseek-flash",
        "deepseek-reasoner",
        "deepseek-ai/DeepSeek-R1",
    ):
        # 案例检索报告通常携带 1—2 万字证据包，并要求输出数千字正文；
        # 60 秒会在模型仍正常生成时误判超时。
        return 180.0
    return 60.0


# 遇到限流、上游故障或超时时的备用模型（可在 AI API 管理页修改）
def _effective_fallback_model() -> str:
    return ai_config.effective_purpose_model("fallback")


def fallback_models(model: str, fallback_model: str) -> list:
    """官方 DeepSeek V4 优先尝试同账号的另一模型。其他供应商仅使用指定备用模型。"""
    if model == fallback_model:
        return []
    # Use the full model ID so prefixed gateway aliases stay on the configured route.
    alternate = {
        "deepseek-v4-pro": "deepseek-flash",
        "deepseek-flash": "deepseek-v4-pro",
    }.get(model)
    return list(dict.fromkeys(item for item in (alternate, fallback_model) if item))


def _readable_exception_message(exc: Exception) -> str:
    """为字符串为空的网络/超时异常生成可显示、可排障的信息。"""
    message = str(exc).strip()
    # httpx 对网关在尚未发送任何响应头时主动断开连接的报错文案是英文。
    # 这类情况通常是上游短暂抖动，不应把底层传输细节直接展示给办案人员。
    if "Server disconnected without sending a response" in message:
        return "AI 服务连接被上游意外断开"
    if message:
        return message
    if isinstance(exc, httpx.TimeoutException):
        return "AI 模型响应超时"
    if isinstance(exc, httpx.NetworkError):
        return "无法连接 AI 模型服务"
    return exc.__class__.__name__ or "未知错误"


def _is_transient_dns_error(exc: Exception) -> bool:
    """判断是否为瞬时 DNS 解析失败（[Errno 8] nodename nor servname provided, or not known）。

    路由器/Wi-Fi 抖动时 macOS 解析器会短暂对所有域名解析失败；
    这类故障通常几秒内自行恢复，值得原地重试而不是立即切换备用供应商
    （整机 DNS 故障时切换供应商同样无法解析）。
    """
    if "nodename nor servname" in str(exc):
        return True
    current: Optional[BaseException] = exc
    while current is not None:
        if isinstance(current, (socket.gaierror, OSError)) and getattr(current, "errno", None) == 8:
            return True
        cause = getattr(current, "__cause__", None) or getattr(current, "__context__", None)
        current = cause if isinstance(cause, BaseException) else None
    return False


async def _call_ai_with_fallback(
    model: str,
    messages: list,
    temperature: float = 0.3,
    max_tokens: int = 1500,
    *,
    single_attempt: bool = False,
    quote_review: bool = False,
    native_web: bool = False,
    providers: AskProviders,
):
    """
    调用 AI 接口，并对可恢复的上游故障自动降级。
    DeepSeek V4 优先切换同账户的其他 DeepSeek 模型，最后才跨供应商。
    返回 (response_json, actual_model_used)
    """
    model = ai_config.canonical_model_id(model)
    original_context = ai_context.CURRENT.get()
    baseline_context = copy.deepcopy(original_context)
    baseline_input = copy.deepcopy(ai_input.SCOPE.get())
    base_messages = copy.deepcopy(messages)
    fitted_states = {}
    is_research = ai_reasoning.RESEARCH_STAGE.get()
    requested_effort = (baseline_input or {}).get('reasoning_effort', '')
    selected_effort = requested_effort if FINAL.get() or is_research else ''
    single_attempt = single_attempt or quote_review
    if single_attempt and requested_effort == 'fast' and ai_reasoning.supports(model, 'fast'):
        selected_effort = 'fast'
    elif quote_review and {'low', 'fast'}.issubset(ai_reasoning.levels(model)):
        selected_effort = 'low'

    async def _do_call(m: str):
        from . import agent_policy
        agent_policy.check_model(m)
        effective_tokens = ai_reasoning.output_tokens(m, max_tokens, selected_effort, is_research)
        if quote_review:
            effective_tokens = min(effective_tokens, ai_reasoning.THINKING_BUDGETS['low'] + max_tokens)
        request_messages = copy.deepcopy(base_messages)
        context_token = ai_context.CURRENT.set(copy.deepcopy(baseline_context))
        input_token = ai_input.SCOPE.set(copy.deepcopy(baseline_input))
        try:
            ai_context.guard_messages(request_messages, effective_tokens, model=m)
            fitted_states[m] = (ai_context.CURRENT.get(), ai_input.SCOPE.get())
        finally:
            ai_context.CURRENT.reset(context_token)
            ai_input.SCOPE.reset(input_token)
        # Only the bounded copy goes to this provider. Failed fallbacks cannot
        # progressively destroy the original evidence or conversation background.
        api_url, api_key, real_model = providers.api_config(m)
        if not api_key:
            raise HTTPException(status_code=500, detail=f"AI 服务未配置密钥：{m}")
        timeout = providers.timeout_for(m)
        timeouts = ai_reasoning.RESEARCH_STAGE_TIMEOUTS if is_research else ai_reasoning.TIMEOUTS
        if selected_effort in timeouts:
            timeout = max(timeout, timeouts[selected_effort])
        payload = {
            "model": real_model,
            "messages": request_messages,
            "temperature": ai_config.effective_temperature(real_model, temperature),
            "max_tokens": effective_tokens,
            "stream": False,
        }
        if m.startswith('custom_'):
            from .ai_custom import chat_options
            payload.pop('temperature',None);payload.pop('max_tokens',None)
            payload.update(chat_options(m, effective_tokens, temperature))
        if selected_effort:
            ai_reasoning.apply_effort(payload, m, selected_effort)
        elif m.startswith("qianwen:"):
            payload.update(ai_reasoning.qianwen_default(m))
        elif real_model in {"deepseek-flash", "deepseek-v4-pro"}:
            # V4 默认开启思考模式。Flash 作为问答默认模型时关闭思考模式，避免
            # 长证据包把输出额度消耗在 reasoning_content 中而没有最终正文；
            # Pro 保留思考模式用于高精度任务。
            payload["thinking"] = {
                "type": "disabled" if real_model == "deepseek-flash" else "enabled"
            }
            if real_model == "deepseek-v4-pro":
                payload["reasoning_effort"] = "high"
        if native_web:
            from .article_questions import native_options
            payload.update(native_options(api_url, real_model))
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if m.startswith("opencode:"):
            headers = providers.opencode_headers(api_key)
        # OpenCode Go 等聚合网关偶尔会在请求刚建立、但尚未返回响应时主动断开。
        # 对此立即切换模型会丢掉一次本可成功的请求；在同一模型上轻量重试一次，
        # 再走既有降级链，既缩小故障窗口也避免无限等待。
        retry_delays = (0.0,) if single_attempt else (0.0, 1.2)
        last_error = None
        for attempt, delay in enumerate(retry_delays):
            if delay:
                await asyncio.sleep(delay)
            started_at = asyncio.get_running_loop().time()
            try:
                timeout_config = httpx.Timeout(
                    timeout,
                    connect=min(15.0, timeout),
                    write=min(60.0, timeout),
                    pool=15.0,
                )
                async with providers.provider_client(api_url, timeout=timeout_config, pool=providers.pool) as client:
                    agent_policy.before_request(m)
                    ai_input.before_request()
                    callback = DELTA.get() if FINAL.get() else None
                    with ai_input.measure_model_attempt(m, request_messages) as attempt_cost:
                        if ai_config.uses_responses(m):
                            response = await ai_client.call_responses(
                                client, api_url, real_model, request_messages, effective_tokens, headers, callback,
                                attempt_cost, reasoning_effort=payload.get('reasoning_effort') if selected_effort else None)
                        elif native := ai_client.native_go_transport(m):
                            response = await native(client, api_url, payload, headers, callback, attempt_cost)
                        elif (payload['stream'] or callback is not None
                              or (FINAL.get() and providers.supports_stream_usage(api_url, attempt_cost))):
                            response = await providers.streamed_response(client, api_url, payload, headers, callback, attempt_cost)
                        else:
                            response = await client.post(api_url, json=payload, headers=headers)
                        try:
                            data = response.json() if response.status_code == 200 else None
                        except (ValueError, TypeError):
                            data = None  # Invalid JSON follows the existing fallback path.
                        ai_input.record_response(data, attempt_cost, api_url)
                        return response, data
            except httpx.RemoteProtocolError as exc:
                last_error = exc
                # 只有刚建立连接便被断开的情况才原地重试。若已等待较久，
                # 再完整重试会让用户无谓地多等一轮，应立即交给备用模型。
                if attempt == len(retry_delays) - 1 or (
                    asyncio.get_running_loop().time() - started_at > 20.0
                ):
                    raise
            except (httpx.ReadError, httpx.WriteError) as exc:
                # 只为明确的连接读写中断重试；超时仍交给备用模型，避免把
                # 用户已经等待很久的长请求再完整等待一轮。
                last_error = exc
                if attempt == len(retry_delays) - 1 or (
                    asyncio.get_running_loop().time() - started_at > 20.0
                ):
                    raise
        raise last_error or RuntimeError("AI 请求未返回结果")

    has_images = any(isinstance(message.get('content'), list) and any(
        part.get('type') in {'image_url', 'input_image'} for part in message['content']) for message in messages)
    # Never send scanned pages to an unselected text-only fallback provider.
    # A vision request stays on the selected model and retains its page inputs.
    candidates = [model] if has_images or single_attempt else [model] + providers.fallback_models(model)
    if selected_effort:
        ai_reasoning.validate(model, selected_effort)
        # Keep the request on the selected provider, even when another account
        # exposes the same model name or the same effort label.
        def provider_id(candidate):
            prefix, separator, _ = candidate.partition(':')
            return prefix if separator else ('siliconflow' if '/' in candidate else 'deepseek')

        candidates = [candidate for candidate in candidates
                      if provider_id(candidate) == provider_id(model) and ai_reasoning.supports(candidate, selected_effort)]
    failures = []
    saw_timeout = False
    dns_retried = False

    for candidate in candidates:
        try:
            resp, data = await _do_call(candidate)
        except HTTPException as exc:
            if candidate != model and exc.status_code in {413, 500}:
                failures.append(f"{candidate}：备用模型输入容量不足或未配置")
                continue
            raise
        except httpx.TimeoutException as exc:
            saw_timeout = True
            failures.append(f"{candidate}：{_readable_exception_message(exc)}")
            continue
        except (httpx.NetworkError, httpx.RemoteProtocolError) as exc:
            if not single_attempt and _is_transient_dns_error(exc) and not dns_retried:
                # 整机瞬时 DNS 失败时备用供应商同样解析不了；
                # 稍等几秒重试同一候选模型，即可度过路由器/Wi-Fi 抖动。
                dns_retried = True
                await asyncio.sleep(2.5)
                try:
                    resp, data = await _do_call(candidate)
                except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as retry_exc:
                    saw_timeout = saw_timeout or isinstance(retry_exc, httpx.TimeoutException)
                    failures.append(f"{candidate}：{_readable_exception_message(retry_exc)}")
                    continue
            else:
                failures.append(f"{candidate}：{_readable_exception_message(exc)}")
                continue

        if resp.status_code == 200:
            try:
                choices = data.get('choices') if isinstance(data, dict) else None
                if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict) or not isinstance(choices[0].get('message'), dict):
                    raise ValueError('invalid choices')
                content = choices[0]['message'].get('content')
                empty_thinking = selected_effort in ai_reasoning.BUDGETS and FINAL.get()
                if content is None and empty_thinking:
                    content = ''
                    choices[0]['message']['content'] = ''
                if not isinstance(content, str) or (not content.strip() and not empty_thinking):
                    raise ValueError('empty or invalid answer')
            except (ValueError, TypeError):
                failures.append(f"{candidate}：模型服务返回了无效的回答数据")
                continue
            fitted_context, fitted_input = fitted_states.get(candidate, (None, None))
            if original_context is not None and fitted_context is not None:
                original_context.clear()
                original_context.update(fitted_context)
            if ai_input.SCOPE.get() is not None and fitted_input is not None:
                input_state = ai_input.SCOPE.get()
                input_state['audit'] = fitted_input.get('audit', [])
                input_state['selected_sections'] = fitted_input.get('selected_sections', {})
                seen = input_state.setdefault('seen_sections', {})
                for label, text in input_state['selected_sections'].items():
                    variants = seen.setdefault(label, [])
                    if text and text not in variants:
                        variants.append(text)
            return data, candidate

        if resp.status_code == 402:
            # 402 也可能来自备用供应商、套餐权限或网关计费策略，不能一律归因于
            # 用户所选的 DeepSeek 账户余额。
            failures.append(f"{candidate}：服务返回 402（计费或模型授权状态异常）")
        elif resp.status_code == 429:
            failures.append(f"{candidate}：请求过于频繁")
        elif resp.status_code in {500, 502, 503, 504}:
            failures.append(f"{candidate}：上游服务暂时异常（HTTP {resp.status_code}）")
        else:
            error_text = str(resp.text or "").strip().replace("\n", " ")[:240]
            raise HTTPException(
                status_code=502,
                detail=f"模型 {candidate} 调用失败（HTTP {resp.status_code}）：{error_text or '无错误详情'}",
            )

    detail = "；".join(failures) or "所有可用模型均未返回结果"
    raise HTTPException(
        status_code=504 if saw_timeout else 502,
        detail=f"AI 模型调用未完成：{detail}",
    )


def _looks_incomplete_ai_answer(answer: str, finish_reason: str = "") -> bool:
    text = str(answer or "").strip()
    if not text:
        return True
    if finish_reason in {"length", "max_tokens"}:
        return True
    if re.match(r"^[（(]?(?:接前文|续前文|继续上文|从中断处继续)", text):
        return True
    # Short factual answers, JSON, code and translations need not end in a
    # Chinese full stop. Only explicit truncation/structural damage warrants a
    # paid rewrite; punctuation is not evidence that generation failed.
    if text.count("```") % 2 or text.count("[REF:") != text.count("[/REF]"):
        return True
    return False


@final_answer
async def _call_ai_answer_with_continuation(
    model: str,
    messages: list,
    temperature: float = 0.3,
    max_tokens: int = 1500,
    continuation_tokens: int = 2500,
    max_continuations: int = 2,
    recover_blank: bool = True,
    *,
    foreground_final: bool = True,
    call_ai: Callable,
    extract_choice: Callable,
):
    """调用 AI 并在回答因长度上限中断时自动续写。"""
    result, actual_model = await call_ai(
        model, messages, temperature=temperature, max_tokens=max_tokens
    )
    answer, reasoning, finish_reason = extract_choice(result)
    answer_parts = [answer]
    reasoning_parts = [reasoning] if reasoning else []

    continuation_model = actual_model
    for _ in range(max_continuations):
        selected_effort = (ai_input.SCOPE.get() or {}).get('reasoning_effort', '') if foreground_final else ''
        if finish_reason not in {"length", "max_tokens"} or (selected_effort in ai_reasoning.BUDGETS and not ''.join(answer_parts).strip()):
            break
        continuation_messages = messages + [
            {"role": "assistant", "content": "".join(answer_parts)},
            {
                "role": "user",
                "content": (
                    "你的上一条回答因为长度限制被截断了。"
                    "请从中断处继续，不要重复已经写过的内容；"
                    "继续保持原有结构、编号和 [REF:...] 引用格式。"
                ),
            },
        ]
        result, continuation_model = await call_ai(
            continuation_model,
            continuation_messages,
            temperature=temperature,
            max_tokens=continuation_tokens,
        )
        next_answer, next_reasoning, finish_reason = extract_choice(result)
        if not next_answer:
            break
        answer_parts.append(next_answer)
        if next_reasoning:
            reasoning_parts.append(next_reasoning)

    final_answer = "".join(answer_parts)
    final_reasoning = "\n\n".join(reasoning_parts)

    # 部分推理模型会把大部分额度耗在 reasoning_content，最终正文可能为空、只剩
    # “接前文”片段，或在最后一次续写后仍被截断。此时必须从同一证据包重新生成
    # 一份独立、完整的答案，不能把内部推理草稿拼进正文。
    if _looks_incomplete_ai_answer(final_answer, finish_reason) and recover_blank:
        repair_messages = [dict(message) for message in messages]
        repair_instruction = (
            "\n\n【完整性修复】上一次生成未产生一份可独立阅读的完整正文。"
            "请从头重新输出完整最终答案，不得写‘接前文’、‘续’或假设用户看过其他内容；"
            "不要输出分析过程、思维链、工作草稿或元说明。"
            "必须严格依据以上已经提供的检索资料作答；先给出结论，再完整列出依据，"
            "每一项写完后再进入下一项。控制在 5000 个汉字以内，案例宁缺毋滥，"
            "优先保留最直接且已核验的 4—6 件，必须以完整句号结束。"
        )
        if repair_messages and repair_messages[-1].get("role") == "user" and isinstance(repair_messages[-1].get('content'), str):
            repair_messages[-1] = {
                **repair_messages[-1],
                "content": str(repair_messages[-1].get("content") or "") + repair_instruction,
            }
        else:
            repair_messages.append({"role": "user", "content": repair_instruction.strip()})

        selected_effort = (ai_input.SCOPE.get() or {}).get('reasoning_effort', '') if foreground_final else ''
        repair_budget = max(max_tokens, 6500)
        if selected_effort in ai_reasoning.BUDGETS:
            repair_budget = max(repair_budget, min(60000, ai_reasoning.BUDGETS[selected_effort] * 3 // 2))
        repaired_answer, _, repaired_model = await _call_ai_answer_with_continuation(
            actual_model,
            repair_messages,
            temperature=0.2,
            max_tokens=repair_budget,
            continuation_tokens=max(continuation_tokens, 2500),
            max_continuations=0,
            recover_blank=False,
            foreground_final=foreground_final,
            call_ai=call_ai,
            extract_choice=extract_choice,
        )
        if not _looks_incomplete_ai_answer(repaired_answer):
            return repaired_answer, final_reasoning, repaired_model
        raise HTTPException(
            status_code=502,
            detail="检索已经完成，但模型两次生成均未形成完整答案，请重新生成或切换模型。",
        )

    if not final_answer.strip():
        raise HTTPException(
            status_code=502,
            detail="检索已经完成，但 AI 未生成可显示的最终答案，请重新生成。",
        )
    if finish_reason in {'length', 'max_tokens'} and not recover_blank:
        raise HTTPException(502, '模型输出仍因长度限制中断，未将不完整正文视为完成，请缩小回答范围或切换模型')

    return final_answer, final_reasoning, continuation_model

"""Request-scoped planning, progress, cancellation and completed answer recovery."""

from __future__ import annotations

import asyncio
import contextvars
import datetime
import functools
import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from . import ai_context, ai_reasoning, ask_intent, user_memory
from .ask_cancel import cancel_task, register_current_task, unregister_task, normalize_request_id as _ask_progress_id
from .ask_context import DEFER_COMPLETION as _ASK_DEFER_COMPLETION, progress_error as _ask_progress_error
from .ask_context import normalise_conversation_context as _normalise_ask_conversation_context
from .ask_intent import needs_intent_plan as _ask_needs_intent_plan


_AI_ASK_PROGRESS: Dict[str, Dict[str, Any]] = {}
_AI_STRATEGY_REQUEST_SNAPSHOT: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar(
    "ai_strategy_request_snapshot", default=None
)


def cancellable_endpoint(
    func, *, get_db, resolve_model, plan_intent, review_coverage, strategy_snapshot,
):
    """使 AI 增强接口支持随时停止：

    - 请求开始时把当前 asyncio 任务登记到取消注册表；
    - 收到 /api/ask-cancel/{request_id} 时该任务被 task.cancel()，
      httpx/MCP 等所有未完成的 await 立即中断；
    - 捕获 CancelledError 后以 499 返回“任务已取消”，并写入进度记录。
    """
    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        import inspect
        from pydantic.fields import FieldInfo
        from . import ai_input
        # FastAPI supplies defaults over HTTP; internal calls and debug runs do
        # not. Never feed Form objects (or an unresolved model alias) into the
        # context builder, and treat positional calls exactly like HTTP calls.
        bound = inspect.signature(func).bind_partial(*args, **kwargs)
        bound.apply_defaults()
        kwargs = {name: value.default if isinstance(value, FieldInfo) else value
                  for name, value in bound.arguments.items()}
        requested_model = kwargs.get('model') or ''
        kwargs['model'] = resolve_model(requested_model)
        reasoning_effort = ai_reasoning.validate(kwargs['model'], kwargs.get('reasoning_effort'),
                                                 requested_model=requested_model)
        if 'reasoning_effort' in kwargs:
            kwargs['reasoning_effort'] = reasoning_effort
        key = register_current_task(kwargs.get("request_id"))
        pinned_strategy = ({"id": None, "version_label": "直接问 AI"}
                           if kwargs.get("source_mode") in {"direct_ai", "direct_ai_web", "case_database", "public_web_cases"}
                           else strategy_snapshot(get_db))
        strategy_token = _AI_STRATEGY_REQUEST_SNAPSHOT.set(pinned_strategy)
        memory_token = user_memory.CURRENT.set(None)
        context_token = ai_context.CURRENT.set(None)
        combined = func.__name__ == 'ask_combined_sources'
        input_token = ai_input.SCOPE.set(ai_input.new_scope(kwargs.get('question', ''), track_resources=combined,
            track_cost=True, ocr_retry=kwargs.get('case_ocr_grant')))
        ai_input.SCOPE.get()['reasoning_effort'] = reasoning_effort
        ai_input.SCOPE.get()['model'] = kwargs['model']
        completion_token = _ASK_DEFER_COMPLETION.set(True)
        try:
            _ask_progress_event(kwargs.get('request_id'), 'received', '已接收问题，正在准备任务')
            ask_mode = kwargs.get('source_mode') or ''
            if kwargs.get("national_lookup_only") and ask_mode not in {"mcp:national_law", "national_law_only"}:
                raise HTTPException(400, "法规原文查询仅支持单选国家法规库。")
            # FastAPI maps an explicitly submitted empty Form value to None.
            # Only an omitted field is a legacy request with no per-chat scope.
            request = kwargs.get("request")
            if func.__name__ == "ask_question" and request is not None:
                values = (await request.form()).getlist("quark_items")
                if values and (len(values) != 1 or kwargs.get("quark_items") is None):
                    raise HTTPException(400, "夸克网盘材料范围无效，请重新选择")
            if kwargs.get('quark_items') is not None and (
                not ask_mode.startswith("mcp:") or "quark_drive" not in {x.strip() for x in ask_mode[4:].split(",")}
            ):
                raise HTTPException(400, "当前来源未选择夸克网盘，请核对材料范围")
            # Case-scoped memory covers the case routes and a combined question
            # that names one case folder.
            memory_case = ((kwargs.get('focus_case_id') or -1) if ask_mode == 'case_database'
                           or (ask_mode == 'combined' and kwargs.get('focus_case_id')) else None)
            managed = ai_context.prepare(get_db,kwargs.get('history_key'),kwargs.get('current_message_id'),
                kwargs.get('question',''),kwargs.get('model',''),kwargs.get('memory_enabled',True),
                memory_case, paths=kwargs.get('paths'), session_id=kwargs.get('session_id'), file_ids=kwargs.get('file_ids'),
                quark_items=kwargs.get('quark_items'))
            ai_context.CURRENT.set(managed)
            memory_state = user_memory.request_state(get_db, kwargs.get("memory_enabled", True),
                                                     question=kwargs.get('question', ''), case_id=memory_case or 0,
                                                     paths=kwargs.get('paths'))
            user_memory.CURRENT.set(memory_state)
            question = kwargs.get("question", "")
            if not isinstance(question, str):
                question = ""
            memory_reply = user_memory.command(get_db, question, memory_state)
            if memory_reply is not None:
                result = {"answer": memory_reply, "reasoning": "", "sources": [], "cited_sources": [],
                          "external_sources": [], "source_mode": kwargs.get("source_mode", "hybrid"),
                          "model_used": "", "warnings": []}
            else:
                # The main KB route performs its own source-aware planning after
                # validating source mode. Other ask routes share the same bounded
                # advisory analysis, without granting additional data sources.
                source_mode = kwargs.get('source_mode', '')
                combined_material_plan = False
                if combined:
                    from .ask_combined import skip_network
                    kinds = set((kwargs.get('sources') or '').split(',')) - {''}
                    combined_material_plan = bool(
                        kwargs.get('case_hub') and (kinds - {'files'} or kwargs.get('case_mcp_sources'))
                        or {'files', 'publicweb'} <= kinds and not skip_network(question))
                shared_plan = ask_intent.numbered_task_plan(question) if combined else None
                needs_shared_plan = (not shared_plan and not combined_material_plan and (func.__name__ != 'ask_question' or
                                     source_mode in {'direct_ai', 'direct_ai_web', 'case_database'}))
                if needs_shared_plan:
                    history = _normalise_ask_conversation_context(kwargs.get('conversation_context'))
                    if _ask_needs_intent_plan(question):
                        _ask_progress_event(kwargs.get('request_id'), 'intent_start', '正在分析用户原话和当前任务范围')
                    shared_plan = await plan_intent(question, history, kwargs.get('model', ''), set())
                if shared_plan:
                    ai_input.SCOPE.get()['intent_plan'] = shared_plan
                    if shared_plan['status'] != 'skipped':
                        _ask_progress_event(kwargs.get('request_id'), 'intent_plan',
                            '已提取原话中的任务要点' if shared_plan['status'] == 'ready' else '任务分析暂不可用，将保留原话继续处理', data={'tasks': shared_plan.get('tasks', []), 'uncertainties': shared_plan.get('uncertainties', [])})
                result = await func(**kwargs)
                if isinstance(result, dict):
                    await ask_intent.finalize_answer(
                        result, result.get('task_understanding') or shared_plan, question, kwargs.get('model', ''),
                        review_coverage, _ask_progress_event, kwargs.get('request_id'))
                    user_memory.capture_result(get_db, question, memory_state, result)
            if isinstance(result, dict):
                result['request_usage'] = ai_input.request_usage()
                result['task_cost'] = ai_input.task_cost(ai_input.SCOPE.get()['meter'])
                if combined:
                    resource_note = ai_input.resource_trace(result['request_usage'])
                    if resource_note:
                        result['research_trace'] = [*(result.get('research_trace') or []), resource_note]
                audit = ai_input.SCOPE.get().get('audit', [])
                if audit:
                    result['input_coverage'] = audit
                    result.setdefault('warnings', []).append('检索资料较多，已按所选模型容量分配本次原文；未提供的部分不代表原资料不存在。')
                if managed is not None:
                    result['context_usage'] = managed
                result.setdefault("strategy_version_id", pinned_strategy["id"])
                result.setdefault("strategy_version", pinned_strategy["version_label"])
            _ask_store_result(kwargs.get("request_id"), result)
            return result
        except asyncio.CancelledError:
            if not _AI_ASK_PROGRESS.get(key, {}).get('cancel_requested'):
                _ask_progress_event(key, "cancelled", "问答任务已中断", status="cancelled")
            raise HTTPException(status_code=499, detail="任务已取消") from None
        except HTTPException as exc:
            ai_input.mark_cost_retry(exc.detail, kwargs.get('question', ''))
            _ask_progress_event(kwargs.get("request_id"), "error", _ask_progress_error(exc.detail), status="error")
            raise
        except Exception as exc:
            _ask_progress_event(kwargs.get("request_id"), "error", f"问答失败：{str(exc)[:160]}", status="error")
            raise
        finally:
            _ASK_DEFER_COMPLETION.reset(completion_token)
            ai_input.SCOPE.reset(input_token)
            user_memory.CURRENT.reset(memory_token)
            ai_context.CURRENT.reset(context_token)
            _AI_STRATEGY_REQUEST_SNAPSHOT.reset(strategy_token)
            unregister_task(key)
    return wrapper


def _ask_progress_event(
    request_id: Optional[str],
    stage: str,
    message: str,
    *,
    status: str = "running",
    data: Optional[dict] = None,
) -> None:
    key = _ask_progress_id(request_id)
    if not key:
        return
    if status == 'complete' and _ASK_DEFER_COMPLETION.get():
        status, stage, message = 'running', 'answer_ready', '回答已生成，正在完成后续检查'
    # 长期运行时只保留最近的任务；优先清理已经结束的记录，避免进度缓存无界增长。
    if key not in _AI_ASK_PROGRESS and len(_AI_ASK_PROGRESS) >= 200:
        finished = sorted(
            (
                (item_key, item_state.get("updated_at", ""))
                for item_key, item_state in _AI_ASK_PROGRESS.items()
                if item_state.get("status") in {"complete", "error", "cancelled"}
            ),
            key=lambda item: item[1],
        )
        for stale_key, _ in finished[: max(1, len(_AI_ASK_PROGRESS) - 179)]:
            _AI_ASK_PROGRESS.pop(stale_key, None)
    # Bind this question's meter to the existing progress lifetime. The first
    # HTTP leg may already have run paid planning before an OCR challenge.
    if stage == 'received':
        from . import ai_input
        meter = (ai_input.SCOPE.get() or {}).get('meter')
        previous_meter = _AI_ASK_PROGRESS.get(key, {}).get('_meter')
        if meter is not None and meter is not previous_meter:
            if (meter.get('ocr_retry') and previous_meter
                    and previous_meter.get('awaiting_ocr') == meter['ocr_retry']):
                meter['attempts'].extend(previous_meter['attempts'])
            _AI_ASK_PROGRESS[key] = {'request_id': key, 'status': 'running', 'events': [], '_meter': meter}
    state = _AI_ASK_PROGRESS.setdefault(key, {
        "request_id": key, "status": "running", "events": [],
        "updated_at": datetime.datetime.now().isoformat(),
    })
    previous = state["events"][-1] if state["events"] else None
    event = {
        "sequence": previous["sequence"] + 1 if previous else 1,
        "stage": stage,
        "message": str(message or "").strip(),
        "status": status,
        "at": datetime.datetime.now().isoformat(),
    }
    if data:
        # 仅允许可审计元数据；API 密钥、Authorization、隐藏系统提示词永不写入。
        event["data"] = data
    page_progress = r"正在用所选模型阅读原页 \d+/\d+"
    if (previous and status == "running" and previous["status"] == "running"
            and previous["stage"] == stage and re.fullmatch(page_progress, event["message"])
            and re.fullmatch(page_progress, previous["message"])):
        event["sequence"] = previous["sequence"]
        state["events"] = state["events"][:-1] + [event]
    else:
        # Keep the last 60 events without mutating an earlier poll's snapshot.
        state["events"] = state["events"][-59:] + [event]
    state["status"] = status if status in {"complete", "error", "cancelled"} else "running"
    state["updated_at"] = event["at"]


def _ask_store_result(request_id: Optional[str], result: Any) -> None:
    """Keep the response available when its original browser page is reloaded."""
    key = _ask_progress_id(request_id)
    if not key or not isinstance(result, dict):
        return
    state = _AI_ASK_PROGRESS.setdefault(key, {
        "request_id": key, "status": "running", "events": [],
        "updated_at": datetime.datetime.now().isoformat(),
    })
    state["result"] = result
    if 'task_cost' in result:
        state['task_cost'] = result['task_cost']
        state.pop('_meter', None)
    if state.get("status") not in {"error", "cancelled"}:
        state["status"] = "complete"
    state["updated_at"] = datetime.datetime.now().isoformat()
    if state.get('status') == 'complete':
        completion_token = _ASK_DEFER_COMPLETION.set(False)
        try:
            _ask_progress_event(key, 'complete', '问答完成', status='complete')
        finally:
            _ASK_DEFER_COMPLETION.reset(completion_token)


router = APIRouter()


@router.get("/api/ask-progress/{request_id}")
def get_ask_progress(request_id: str):
    key = _ask_progress_id(request_id)
    state = _AI_ASK_PROGRESS.get(key)
    if not key or not state:
        return {"request_id": key, "status": "pending", "events": []}
    snapshot = state.copy()
    meter = snapshot.pop('_meter', None)
    if meter is not None:
        from . import ai_input
        snapshot['task_cost'] = ai_input.task_cost(meter, cancelled=state['status'] == 'cancelled')
    return snapshot


@router.post("/api/ask-cancel/{request_id}")
async def cancel_ask_question(request_id: str):
    """停止正在进行的 AI 增强任务。

    标记进度状态为 cancelled，并 task.cancel() 中断后端正在执行的任务
    （检索、MCP 调用与大模型生成都会立即停止）。
    """
    key = _ask_progress_id(request_id)
    state = _AI_ASK_PROGRESS.get(key)
    task_cancelled = cancel_task(request_id)
    if state is not None and state.get('status') in {'complete', 'error'} and not task_cancelled:
        return {"success": False, "request_id": key, "reason": "任务已结束，请读取原结果"}
    if state is not None:
        state["cancel_requested"] = True
        _ask_progress_event(request_id, "cancelled", "任务已被用户停止", status="cancelled")
        return {"success": True, "request_id": key, "task_cost": get_ask_progress(key).get('task_cost')}
    if task_cancelled:
        return {"success": True, "request_id": key}
    return {"success": False, "reason": "任务不存在或已结束"}

"""Additive direct-answer transport; final result remains authoritative."""
import asyncio
import json
from anyio import CancelScope
from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from .ai_transport import DELTA
from .ask_cancel import owns_task


class _AskStreamingResponse(StreamingResponse):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            # A failed send can leave the generator suspended at a yielded event.
            with CancelScope(shield=True):
                await self.body_iterator.aclose()


def register_ask_stream(app, answer):
    @app.post('/api/ask-stream')
    async def ask_stream(request: Request):
        form = await request.form()
        if not str(form.get('question') or '').strip():
            raise HTTPException(422, '问题不能为空')
        if 'quark_items' in form:
            raise HTTPException(400, '夸克网盘材料请通过夸克网盘来源提问')
        if form.get('source_mode') != 'direct_ai':
            raise HTTPException(400, '当前流式入口只支持直接 AI 问答')
        values = {k:form.get(k) for k in ('question','focus_case_id','model','article_ids','source_mode',
            'request_id','skill_id','conversation_context','history_key','current_message_id','reasoning_effort')}
        values['model'] = values['model'] or ''
        values['case_search'] = False
        values['memory_enabled'] = str(form.get('memory_enabled','true')).lower() in {'1','true','yes','on'}
        if values['focus_case_id']:
            try: values['focus_case_id'] = int(values['focus_case_id'])
            except ValueError: raise HTTPException(422, '无效的案件编号')
        else:
            values['focus_case_id'] = None
        queue = asyncio.Queue(maxsize=32)
        consumer_closed = False
        async def publish(event, payload):
            if not consumer_closed:
                await queue.put((event, payload))
        async def emit(event, text):
            await publish(event, {'text':text})
        async def produce():
            token = DELTA.set(emit)
            try:
                result = await answer(**values)
                if hasattr(result, 'body'):
                    result = json.loads(result.body)
                await publish('result', result)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                detail = exc.detail if isinstance(exc, HTTPException) else '生成中断，可检查原任务状态后重试'
                await publish('error', {'message':detail, 'status':exc.status_code if isinstance(exc, HTTPException) else 500})
            finally:
                DELTA.reset(token)
        async def events():
            nonlocal consumer_closed
            task = asyncio.create_task(produce())
            try:
                while True:
                    try:
                        event, payload = await asyncio.wait_for(queue.get(), 10)
                    except asyncio.TimeoutError:
                        yield ': heartbeat\n\n'
                        continue
                    yield 'event: ' + event + '\ndata: ' + json.dumps(payload,ensure_ascii=False) + '\n\n'
                    if event in {'result','error'}: break
            finally:
                consumer_closed = True
                if owns_task(values['request_id'], task):
                    # The registered producer stores the final result for polling.
                    # Unblock a pending put as well as discarding future deltas.
                    while not queue.empty():
                        queue.get_nowait()
                else:
                    if not task.done(): task.cancel()
                    try: await task
                    except asyncio.CancelledError: pass
        return _AskStreamingResponse(events(), media_type='text/event-stream',
            headers={'Cache-Control':'no-store','X-Accel-Buffering':'no','Content-Encoding':'identity'})

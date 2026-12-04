"""Behavioral checks for shared question context and task planning."""

import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import ai_context, ask_context, ask_intent
from backend.ai_transport import DELTA, FINAL


class AskContextTests(unittest.TestCase):
    def test_client_history_is_bounded_and_filters_roles(self):
        token = ai_context.CURRENT.set(None)
        try:
            history = [{'role': 'system', 'content': '不应作为对话'},
                       {'role': 'user', 'content': '甲' * 5000},
                       {'role': 'ai', 'content': '乙' * 5000},
                       {'role': 'user', 'content': '丙' * 5000},
                       {'role': 'user', 'content': '超出总量'}]
            result = ask_context.normalise_conversation_context(json.dumps(history, ensure_ascii=False))
            self.assertEqual([entry['role'] for entry in result], ['user', 'ai', 'user'])
            self.assertEqual([len(entry['content']) for entry in result], [4000, 4000, 4000])
            self.assertEqual(ask_context.normalise_conversation_context('{invalid'), [])
            self.assertEqual(ask_context.normalise_conversation_context(json.dumps({'role': 'user'})), [])
        finally:
            ai_context.CURRENT.reset(token)

    def test_managed_history_takes_precedence_even_when_empty(self):
        token = ai_context.CURRENT.set({'items': [{'type': 'recent', 'role': 'user', 'content': '可信历史'},
                                                   {'type': 'summary', 'role': 'ai', 'content': '摘要'}]})
        try:
            self.assertEqual(ask_context.normalise_conversation_context('[{"role":"user","content":"客户端历史"}]'),
                             [{'role': 'user', 'content': '可信历史'}])
            ai_context.CURRENT.set({'items': []})
            self.assertEqual(ask_context.normalise_conversation_context('[{"role":"user","content":"客户端历史"}]'), [])
        finally:
            ai_context.CURRENT.reset(token)


class AskConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_evidence_connections_close_before_model_request(self):
        from backend import main

        connections = []
        read_catalog = main._get_kb_meta
        read_approved = main.approved_knowledge_context

        def catalog(connection):
            connections.append(connection)
            return read_catalog(connection)

        def approved(connection, *args, **kwargs):
            connections.append(connection)
            return read_approved(connection, *args, **kwargs)

        async def generate(model, messages, **kwargs):
            self.assertEqual(len(connections), 2)
            for connection in connections:
                with self.assertRaises(sqlite3.ProgrammingError):
                    connection.execute('SELECT 1')
            return '现有材料不足。', None, model

        with tempfile.TemporaryDirectory(prefix='stella-ask-reads-') as directory, \
             patch.object(main, 'DB_PATH', Path(directory) / 'anonymous.db'), \
             patch.object(ai_context, 'CALL_AI', None), \
             patch.object(main, '_get_kb_meta', side_effect=catalog), \
             patch.object(main, 'approved_knowledge_context', side_effect=approved), \
             patch.object(main, '_plan_ask_intent', new=AsyncMock(return_value={'status': 'skipped'})), \
             patch.object(main, '_call_ai_answer_with_continuation', side_effect=generate):
            main.init_db()
            result = await main.ask_question(
                question='根据本地资料说明合同交付有哪些约定', model='deepseek-flash',
                source_mode='local_only', memory_enabled=False,
            )
        self.assertEqual(result['answer'], '现有材料不足。')

    async def test_concurrent_requests_keep_completion_and_history_isolated(self):
        started = [asyncio.Event(), asyncio.Event()]

        async def request(index, deferred):
            context_token = ai_context.CURRENT.set({'items': [{'type': 'recent', 'role': 'user', 'content': str(index)}]})
            completion_token = ask_context.DEFER_COMPLETION.set(deferred)
            try:
                started[index].set()
                await started[1 - index].wait()
                await asyncio.sleep(0)
                return ask_context.normalise_conversation_context(None), ask_context.DEFER_COMPLETION.get()
            finally:
                ask_context.DEFER_COMPLETION.reset(completion_token)
                ai_context.CURRENT.reset(context_token)

        parent_context = ai_context.CURRENT.get()
        parent_completion = ask_context.DEFER_COMPLETION.get()
        results = await asyncio.gather(request(0, True), request(1, False))
        self.assertEqual(results, [([{'role': 'user', 'content': '0'}], True),
                                   ([{'role': 'user', 'content': '1'}], False)])
        self.assertIs(ai_context.CURRENT.get(), parent_context)
        self.assertEqual(ask_context.DEFER_COMPLETION.get(), parent_completion)

    async def test_cancelled_coverage_check_restores_streaming_context(self):
        entered = asyncio.Event()
        never_finishes = asyncio.Event()
        callback = lambda value: None

        async def provider(*args, **kwargs):
            self.assertFalse(FINAL.get())
            self.assertIsNone(DELTA.get())
            entered.set()
            await never_finishes.wait()

        async def request():
            final_token = FINAL.set(True)
            delta_token = DELTA.set(callback)
            try:
                try:
                    await ask_intent.review_task_coverage('比较甲乙', {'tasks': ['甲', '乙']}, '回答', 'fixture', call_ai=provider)
                except asyncio.CancelledError:
                    self.assertTrue(FINAL.get())
                    self.assertIs(DELTA.get(), callback)
                    raise
            finally:
                DELTA.reset(delta_token)
                FINAL.reset(final_token)

        task = asyncio.create_task(request())
        await asyncio.wait_for(entered.wait(), timeout=1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

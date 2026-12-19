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

    async def test_numbered_plan_uses_substrings_without_model_or_decimal_splits(self):
        call = AsyncMock(side_effect=AssertionError('unexpected planner call'))
        for text in ('分项处理：（一）核对合同；（二）说明差额', '1. 核对合同\n2. 说明差额', '1、核对合同；2、说明差额'):
            plan = await ask_intent.plan_ask_intent(text, [], 'fixture', set(), call_ai=call)
            self.assertEqual(plan['tasks'], ['核对合同', '说明差额'])
        call.assert_not_awaited()
        for data in ('1.25 元\n2.36 元', '核对 1、2、3 三笔', '（1）第一节\n（1）附表'):
            self.assertIsNone(ask_intent.numbered_task_plan(data))

    async def test_numbered_review_reports_limit_and_validates_consistency(self):
        question = '\n'.join(f'{i}. 核对订单{i}' for i in range(1, 8))
        plan = ask_intent.numbered_task_plan(question)
        self.assertEqual(len(plan['tasks']), 6)
        payload = {'consistency': 'conflict', 'explanation': '自由文本不得展示',
                   'items': [{'index': i, 'status': 'addressed'} for i in range(1, 7)]}

        async def provider(model, messages, **options):
            self.assertTrue(options['single_attempt'])
            self.assertIn('核对订单7', messages[-1]['content'])
            return {'choices': [{'message': {'content': json.dumps(payload)}, 'finish_reason': 'stop'}]}, model

        async def review(*args):
            return await ask_intent.review_task_coverage(*args, call_ai=provider)

        result = {'answer': '首尾矛盾的测试回答'}
        await ask_intent.finish_task_review(result, plan, question, 'fixture', review, None, '')
        self.assertIn('前 6 项', str(result['warnings']))
        self.assertIn('前后矛盾', str(result['warnings']))
        self.assertNotIn(payload['explanation'], str(result))
        payload['consistency'] = 'bad'
        self.assertEqual((await review(question, plan, '测试', 'fixture'))['status'], 'unavailable')

    async def test_long_document_review_before_wrapping_and_explicit_skip(self):
        question = '生成 Word 文档。\n1. 核对日期\n2. 列出依据'
        plan = ask_intent.numbered_task_plan(question)
        answer = '匿名材料。' * 1400
        review = AsyncMock(return_value={'status': 'reviewed', 'items': [], 'consistency': 'conflict'})
        result = {'answer': answer}
        await ask_intent.finalize_answer(result, plan, question, 'fixture', review, None, '')
        review.assert_awaited_once_with(question, plan, answer, 'fixture')
        self.assertEqual(result['artifacts'][0]['content'].strip(), answer)
        self.assertIn('前后矛盾', str(result['warnings']))
        oversized = {'answer': answer * 2}
        await ask_intent.finalize_answer(oversized, plan, question, 'fixture', review, None, '')
        review.assert_awaited_once()
        self.assertIn('未执行逐项检查', str(oversized['warnings']))

    async def test_cited_report_includes_review_notice_without_changing_the_original(self):
        question = '请生成 Word 文档。'
        review = AsyncMock(return_value={'status':'reviewed', 'items':[], 'consistency':'conflict'})
        original = '表格与摘要的日期不同。[FILE:1]'
        result = {'answer': '~~~md\n' + original + '\n~~~', 'cited_sources':[{'id':'file-1'}]}
        plan = {'status':'ready', 'tasks':['核对表格', '核对摘要']}
        await ask_intent.finalize_answer(result, plan, question, 'fixture', review, None, '')
        text = result['artifacts'][0]['content']
        self.assertIn('待核对', text)
        self.assertEqual(text.count(original), 1)

    async def test_source_warning_survives_model_review_and_export(self):
        from backend.case_files import _audit_folder_answer

        day = '2029年8月31日'
        source = {'chunk_text': f'供应方须在{day}前交付。'}
        plan = {'status': 'ready', 'tasks': ['确定期限', '说明依据']}
        for model, expected in [('consistent', 'uncertain'), ('conflict', 'conflict')]:
            answer, notes = _audit_folder_answer(f'约定交付日为{day}[FILE:1]', [source])
            result = {'answer': answer, 'warnings': ['其他提示', *notes], 'cited_sources': [{'id': 'file-1'}]}
            review = AsyncMock(return_value={'status': 'reviewed', 'items': [], 'consistency': model})
            await ask_intent.finalize_answer(result, plan, '请生成 Word 文档。', 'fixture', review, None, '')
            review.assert_awaited_once()
            self.assertEqual(result['task_coverage_review']['consistency'], expected)
            document = result['artifacts'][0]['content']
            self.assertIn(day + '前', document)
            self.assertNotIn('其他提示', document)
            self.assertEqual(document.count(answer), 1)
            self.assertEqual(json.loads(json.dumps(result))['warnings'], result['warnings'])

    async def test_summary_order_preserves_citations_for_review_chat_and_download(self):
        from backend import ai_artifacts
        title = '# 分账单'
        body = '## 分项\n\n36 - 16 = 20元 [FILE:2]'
        summary = '## 核算结论\n\n丁应收20元 [FILE:1]。'
        text = '\n\n'.join((title, body, summary))
        ordered = '\n\n'.join((title, summary, body))
        request = '制作 Word，首段写应收金额。'
        for wrap in ('{}', '~~~md filename="分账单.md"\n{}\n~~~'):
            result = {'answer': wrap.format(text), 'artifacts': [{'content': '旧版'}]}
            review = AsyncMock(return_value={'status': 'reviewed', 'consistency': 'consistent', 'items': []})
            await ask_intent.finalize_answer(result, {'status':'ready', 'tasks':['核算','说明']},
                                             request, 'fixture', review, None, '')
            self.assertEqual(review.await_args.args[2], wrap.format(ordered))
            self.assertIn(ordered, result['answer'])
            self.assertEqual(result['artifacts'][0]['content'].strip(), ordered)
        for q in ('制作 Word，开头写编号。', '生成 Word，不要在首段列结果', '先给结论'):
            self.assertEqual(ai_artifacts.order_calculation_summary(q, text), text)
        for original in (text+'\n\n## 附注', text+'\n'+summary, '~~~txt\n'+text+'\n~~~',
                         text+'\n\n# 另一份', text+'\n\n|资料|金额|', ordered):
            self.assertEqual(ai_artifacts.order_calculation_summary(request, original), original)

    async def test_calculation_trace_precedes_export_and_keeps_originals_local(self):
        request = '请做可下载的 Word《设备核算表》，开头先说应付金额。'
        body = ('# 设备核算表\n\n|序号|主体与事项|时点与条件|取数依据|算式与结果|\n'
                '|---|---|---|---|---|---|\n|1|商户|交付时|[FILE:1]|700-100=600元|\n\n'
                '## 核算结论\n\n商户应付600元。')
        result = {'answer': body, 'cited_sources': [dict(id='file-1', source_type='local_attachment',
                                                        quote='原始报价单写明交付时应收900元，减免100元。')]}
        review = AsyncMock(return_value={'status':'reviewed', 'consistency':'consistent', 'items':[]})
        await ask_intent.finalize_answer(result, {'status':'ready', 'tasks':['核算','说明']},
                                         request, 'fixture', review, None, '')
        review.assert_awaited_once()
        self.assertNotIn('原始报价单', str(review.await_args))
        self.assertEqual(result['task_coverage_review']['consistency'], 'uncertain')
        self.assertIn('1/1', result['research_trace'][-1])
        for content in (result['answer'], result['artifacts'][0]['content']):
            self.assertIn('700元在该行', content)
            self.assertIn('|---|---|---|---|---|\n|1|', content)
            self.assertIn('700-100=600元', content)
            self.assertLess(content.index('商户应付600元'), content.index('取数依据'))

    async def test_untraced_performance_is_advisory_and_local(self):
        from backend.ask_calculation_review import performance_gap
        cards = [{'source_type': 'local_attachment', 'quote': '场地完成装修。'}]
        answer = '验收情况见附件。[FILE:1]\n\n施工方已经全额付款。'
        result = {'answer': answer, 'cited_sources': cards}
        review = AsyncMock()
        await ask_intent.finalize_answer(result, None, '生成 Word 文件', 'fixture', review, None, '')
        review.assert_not_awaited()
        self.assertIn('付款', result['warnings'][0])
        self.assertIn(result['warnings'][0], result['artifacts'][0]['content'])
        self.assertIn(answer, result['answer'])
        self.assertTrue(performance_gap('通知已送达。', cards))
        for text in ('非已交货。', '买方称已付款。', '如果已经交付。', '是否已签收？', '应当全部交付。',
                     '无法确认已交房。', '若已付清，则返还。', '> 卖方已交房。', '~~~python\n已经交房。\n~~~'):
            self.assertFalse(performance_gap(text, cards), text)
        for other in ([], [{'source_type':'article', 'quote':'验收完成'}], cards+[{}],
                      cards+[{'source_type':'local_attachment', 'quote':'工程款已转账。'}]):
            self.assertFalse(performance_gap(answer, other))

    async def test_cross_source_consistency_never_adds_excerpts_or_a_second_review(self):
        review = AsyncMock(return_value={'status': 'reviewed', 'items': [], 'consistency': 'conflict'})
        result = {'answer': '双方均认定。乙只记载事实。', 'cited_sources': [{'quote':'甲'}, {'quote':'乙'}]}
        for question in ('简答', '对照两份意见'):
            await ask_intent.finish_task_review(result, None, question, 'fixture', review, None, '')
        review.assert_awaited_once_with('对照两份意见', {'tasks': [], 'check_consistency': True},
                                        result['answer'], 'fixture')
        self.assertIn('前后矛盾', str(result['warnings']))
        for payload, status in [({'consistency':'conflict'}, 'reviewed'), ({}, 'unavailable')]:
            call = AsyncMock(return_value=({'choices': [{'message': {'content': json.dumps(payload)},
                                                          'finish_reason': 'stop'}]}, 'fixture'))
            checked = await ask_intent.review_task_coverage(*review.await_args.args, call_ai=call)
            self.assertEqual(checked['status'], status)
            self.assertNotIn('index', call.await_args.args[1][0]['content'])

    async def test_multisource_calculations_review_only_the_answer_and_expose_fixed_labels(self):
        question = '核算两次交接后的剩余数量，生成 Word 文档。'
        answer = '逐笔交接记录，按本期清单核算。' * 20
        cards = [{'quote': '不应复传的原件甲'}, {'quote': '不应复传的原件乙'}]
        payload = {'consistency': 'conflict', 'issue': 'direction', 'finding': '模型自由意见'}
        async def call(model, messages, **options):
            self.assertTrue(options['single_attempt'])
            self.assertEqual(json.loads(messages[1]['content']),
                             {'用户原话': question, '任务原文': [], '回答': answer})
            return {'choices': [{'message': {'content': json.dumps(payload)}, 'finish_reason': 'stop'}]}, model

        async def review(*args):
            return await ask_intent.review_task_coverage(*args, call_ai=call)

        review_once = AsyncMock(side_effect=review)
        for body, sources in [('本月剩余三件。', cards), (answer, cards[:1])]:
            result = {'answer': body, 'cited_sources': sources}
            await ask_intent.finalize_answer(result, None, question, 'fixture', review_once, None, '')
        review_once.assert_not_awaited()
        result = {'answer': answer, 'cited_sources': cards}
        await ask_intent.finalize_answer(result, None, question, 'fixture', review_once, None, '')
        review_once.assert_awaited_once()
        self.assertIn('给付方', result['artifacts'][0]['content'])
        self.assertNotIn('模型自由意见', str(result))
        payload['issue'] = '模型自拟标签'
        self.assertNotIn('issue', await review(*review_once.await_args.args))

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

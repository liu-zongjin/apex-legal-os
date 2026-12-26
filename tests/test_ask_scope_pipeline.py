"""Exercise AI Enhancement forms with isolated originals and no paid calls."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from backend import ask_company_evidence, ai_context, ai_input, ask_combined, main


class AskScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        def replace(obj, name, value):
            change = patch.object(obj, name, value)
            self.addCleanup(change.stop)
            return change.start()

        replace(main, 'DB_PATH', Path(directory.name) / 'test.db')
        replace(ai_context, 'CALL_AI', None)
        replace(main, '_call_ai_with_fallback', AsyncMock(side_effect=AssertionError('unexpected AI call')))
        self.auto = replace(main, '_plan_auto_mcp_sources', AsyncMock(return_value=set()))
        self.plan = replace(main, '_plan_ask_intent', AsyncMock(return_value={'status': 'skipped'}))
        self.resolve = replace(main, '_resolve_follow_up_question', AsyncMock(side_effect=lambda q, h: q))
        self.review = replace(main, '_review_ask_task_coverage', AsyncMock(return_value={'status': 'skipped'}))
        self.answer = replace(main, '_call_ai_answer_with_continuation',
                              AsyncMock(return_value=('根据材料回答。', None, 'deepseek-flash')))
        main.init_db()
        with closing(main.get_db()) as db:
            db.execute("INSERT INTO tag_categories(id,name,created_at) VALUES(710,'测试目录','2026-01-01')")
            db.execute("INSERT INTO tag_groups(name,category_id,created_at) VALUES('原始材料',710,'2026-01-01')")
            for n in range(1, 16):
                body = ('记录' * 3600 + '\n\n' if n == 1 else '') + f'凭证编号为甲{n}号。'
                db.execute("""INSERT INTO articles(id,title,content,source_type,created_at,tags,domains)
                              VALUES(?,?,?,'file','2026-01-01',?,?)""",
                           (n, f'资料{n}' if n < 15 else '范围外标题', body,
                            '["原始材料","作者:测试人"]' if n < 15 else '[]',
                            '["业务甲"]' if n < 15 else '[]'))
                main.rebuild_article_paragraphs(db, n, body)
            db.commit()
        # ASGITransport skips startup. Sample the real source revision before
        # the first request, as the runtime health monitor does at startup.
        main._SOURCE_MONITOR.refresh()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://testserver')
        self.addAsyncCleanup(self.client.aclose)

    async def ask(self, route, question='逐篇归纳全部文章，比较各份凭证编号', **data):
        response = await self.client.post('/api/' + route, data=dict(
            question=question, model='deepseek-flash', memory_enabled='false', **data))
        self.assertEqual(response.status_code, 200, response.text[:200])
        return response.json()

    def sent(self):
        return '\n'.join(msg['content'] for msg in self.answer.await_args.args[1])

    async def test_collection_forms_share_planning_evidence_and_review(self):
        self.plan.return_value = dict(status='ready', tasks=['逐篇归纳全部文章', '比较各份凭证编号'],
                                      uncertainties=[])
        self.resolve.side_effect = lambda q, h: '凭证编号'
        self.answer.return_value = ('核对结果。' + ''.join(
            f'[REF:{n}:1]凭证编号为甲{n}号。[/REF]' for n in range(2, 7)), None, 'deepseek-flash')
        ids = ','.join(map(str, range(1, 15)))
        for route, scope in [('ask-tag', dict(tag='原始材料')), ('ask-domain', dict(domain='业务甲')),
                             ('ask-author', dict(author='测试人')), ('ask-category', dict(category_id=710)),
                             ('ask', dict(article_ids=ids, source_mode='hybrid')),
                             ('ask', dict(article_ids=ids, source_mode='local_only'))]:
            with self.subTest(route=route, scope=scope):
                for mock in self.plan, self.resolve, self.answer, self.review:
                    mock.reset_mock()
                result = await self.ask(route, **scope)
                for mock in self.plan, self.resolve, self.answer, self.review:
                    mock.assert_awaited_once()
                self.auto.assert_not_awaited()
                text = self.sent()
                self.assertIn('逐篇归纳全部文章，比较各份凭证编号', text)
                self.assertNotIn('只选 1—3 篇', text)
                self.assertNotIn('范围外标题', text)
                self.assertNotIn('甲15号', text)
                self.assertEqual(sum(f'甲{n}号' in text for n in range(1, 15)), 14)
                self.assertEqual(len(result['sources']), 14)
                self.assertEqual(len(result['cited_sources']), 5)
                self.assertIn('仅标明 5 篇文章', ''.join(result['warnings']))

    async def test_one_result_and_tag_reuse_article_original_and_empty_stays_empty(self):
        body = '<p>二、具备下列情形之一的，可以办理补领：</p><p>（一）已经失效；</p><p>（二）已经遗失。</p>'
        with closing(main.get_db()) as db:
            db.execute("""UPDATE articles SET content=?,tags='["唯一"]' WHERE id=15""", (body,))
            main.rebuild_article_paragraphs(db, 15, body)
            db.commit()
        for route, scope in [('ask-tag', dict(tag='唯一')), ('ask', dict(article_ids='15', source_mode='local_only'))]:
            result = await self.ask(route, '哪些情况可以办理补领？', **scope)
            self.assertEqual(len(result['cited_sources']), 3)
            self.assertIn('（二）已经遗失。', result['answer'])
        self.assertEqual((await self.ask('ask-tag', tag='未选中'))['articles_count'], 0)
        self.answer.assert_not_awaited()

    async def test_selected_fada_and_mixed_scope_skip_neither_tail_nor_source(self):
        records = [dict(idx=n, id=f'fada-{n:08d}', question=f'测试问题{n}', batch='测试',
                        topic='测试专题', procedure='测试程序', answer=f'答复代号乙{n}号。', legal_basis=[])
                   for n in range(1, 42)]
        ids = ','.join(r['id'] for r in records[:-1])
        with patch.object(main, '_load_fada_structured_items', return_value=records):
            result = await self.ask('fada-ask', '逐条整理全部答问', scope_ids=ids)
            self.assertEqual(result['retrieved_count'], 40)
            self.assertIn('乙40号', self.sent())
            self.assertNotIn('乙41号', self.sent())
            result = await self.ask('ask-combined', '逐篇归纳文章并逐条整理全部答问',
                                    sources='knowledge,fada', fada_ids=ids,
                                    kb_scope='{"type":"tag","tag":"原始材料"}')
            self.assertEqual(result['source_breakdown']['fada'], 40)
            self.assertIn('仅标明 0 条答问', ''.join(result['warnings']))
            self.assertIn('乙40号', self.sent())
            self.assertNotIn('乙41号', self.sent())
            self.assertIn('甲1号', self.sent())
            self.assertIn('甲14号', self.sent())
            self.assertNotIn('甲15号', self.sent())

    async def test_fada_citation_must_come_from_the_visible_record(self):
        records = [dict(idx=n, id=f'fada-{n:08d}', question='测试问题', batch='测试',
                        topic='测试专题', procedure='测试程序', answer='重复文字。', legal_basis=[])
                   for n in (1, 2)]

        async def answer(model, messages, **options):
            visible = messages[-1]['content'].split('[#2]【')[0]
            ai_input.SCOPE.get()['seen_sections'] = {'fada': [visible]}
            return ('说明。[REF:#2:测试问题]重复文字。[/REF]', None, model)

        self.answer.side_effect = answer
        with patch.object(main, '_load_fada_structured_items', return_value=records):
            result = await self.ask('fada-ask', '逐条归纳全部答问', scope_topic='测试专题')
        self.assertEqual(result['retrieved_count'], 1)
        self.assertFalse(result['cited_sources'])
        self.assertTrue(result['warnings'])

    async def test_inventory_shortcut_keeps_compound_questions_in_combined_flow(self):
        with closing(main.get_db()) as db:
            db.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES(1,'测试','2026-01-01','2026-01-01')")
            db.commit()
        with patch('backend.case_folder_agent.inventory_answer', new=AsyncMock(return_value=None)) as count, \
                patch.object(ask_combined, 'answer_combined', new=AsyncMock(return_value={'answer': '组合'})) as combine:
            args = dict(paths='["__CASE_ROOT__"]', focus_case_id=1)
            result = await self.ask('ask-combined', '本案共有几个文件？并对照知识库核对缺失材料。', sources='files,knowledge', **args)
            self.assertEqual(result['answer'], '组合')
            self.assertEqual(combine.await_args.args[2], {'files', 'knowledge'})
            count.assert_awaited_once()
            count.return_value = {'answer': '清单'}
            result = await self.ask('ask-combined', '本案共有几个文件？', sources='files,knowledge', **args)
            self.assertEqual(result['answer'], '清单')
            self.assertIn('未读取', result['research_trace'][0])
            combine.assert_awaited_once()

    async def test_provider_tail_uses_shared_budget_and_blank_headers_are_not_sources(self):
        args = dict(source_mode='mcp:qcc_company,qcc_history', question='查询甲有限公司登记情况和变更记录')
        with patch.object(main, '_plan_enterprise_mcp_query', new=AsyncMock(return_value={'company_name': '甲有限公司'})), \
                patch.object(ask_company_evidence, 'search_qcc_mcp_company', new=AsyncMock(return_value='资料' * 9500 + '末尾字段')) as company, \
                patch.object(ask_company_evidence, 'search_qcc_mcp_history', new=AsyncMock(return_value=' ')):
            result = await self.ask('ask', **args)
            self.assertIn('末尾字段', self.sent())
            self.assertEqual([s['status'] for s in result['source_coverage']], ['返回资料', '未返回可用资料'])
            self.assertNotIn('甲1号', self.sent())
            company.side_effect = main.QccMCPError('测试失败')
            result = await self.ask('ask', **args)
            self.assertEqual([s['status'] for s in result['source_coverage']], ['查询失败', '未返回可用资料'])
            self.assertEqual(result['external_sources'], [])
            self.answer.assert_awaited_once()

    async def test_library_wide_summary_and_topic_filter_are_distinct(self):
        for route, args in [('ask', dict(source_mode='local_only')), ('ask-combined', dict(sources='knowledge'))]:
            await self.ask(route, '逐篇归纳知识库全部文章', **args)
            self.assertIn('甲1号', self.sent())
            self.assertIn('甲15号', self.sent())
        await self.ask('ask', '逐篇归纳知识库中涉及海运的文章', source_mode='local_only')
        self.assertNotIn('甲15号', self.sent())

    async def test_partial_scope_reports_limits_in_both_prompt_and_answer(self):
        with closing(main.get_db()) as db:
            db.execute("UPDATE articles SET content=? WHERE id=1", ('凭证编号' * 18000,))
            db.commit()
        result = await self.ask('ask-domain', domain='业务甲')
        self.assertIn('所选 14 篇文章中', self.sent())
        self.assertIn('所选 14 篇文章中', ''.join(result['warnings']))
        self.assertIn('部分为节选', ''.join(result['warnings']))
        self.assertNotIn('甲15号', self.sent())

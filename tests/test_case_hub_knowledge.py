import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException
from backend import ask_combined, case_files, pkulaw_mcp, qcc_mcp


class CaseFolderScopeTests(unittest.TestCase):
    def test_whole_root_recurses_without_following_links_and_rejects_overflow(self):
        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryDirectory() as outside:
            root = Path(temporary)
            (root / 'sub').mkdir()
            (root / 'a.txt').write_text('a')
            (root / 'sub' / 'b.txt').write_text('b')
            (Path(outside) / 'secret.txt').write_text('secret')
            (root / 'link').symlink_to(outside, target_is_directory=True)
            self.assertEqual(set(case_files._expand_ai_paths(root, ['__CASE_ROOT__'], limit=2)), {'a.txt', 'sub/b.txt'})
            with self.assertRaises(HTTPException) as error:
                case_files._expand_ai_paths(root, ['__CASE_ROOT__'], limit=1)
            self.assertEqual(error.exception.status_code, 413)


class CombinedCaseHubTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_grounded_issue_terms_reach_existing_case_search(self):
        facts = '材料载明债权人实际占有标的物，双方争议是否成立留置权。'
        file_item = {'kind': 'files', 'title': '匿名附件', 'block': facts, 'excerpt': facts, 'case_id': 1}
        document = {'title': '匿名裁判', 'source_url': 'https://example.com/judgment', 'holding': '留置权以占有为条件。'}
        outline = AsyncMock(return_value=(json.dumps({
            'query': '合同履行',
            'issues': [
                {'quote': facts, 'terms': ['实际占有', '留置权', '不存在的词']},
                {'quote': '未出现的运输途中风险', 'terms': ['运输途中', '风险']},
            ],
        }, ensure_ascii=False), '', 'model'))
        search = AsyncMock(return_value={'cases': [document], 'errors': []})
        answer = AsyncMock(return_value=('结论【依据2】', '', 'model'))
        with patch.object(ask_combined, 'file_evidence', AsyncMock(return_value=([file_item], []))), \
             patch('backend.case_research.search_cases_structured', search), \
             patch.object(ask_combined, 'case_evidence', wraps=ask_combined.case_evidence) as pack:
            await ask_combined.answer_combined(
                '检索本案类案', 'model', {'files', 'publicweb'}, get_db=lambda: None, call_ai=answer,
                parse_file=None, search_articles=None, load_fada_items=None, national_law_context=None,
                case_hub=True, file_scope={'case_id': 1, 'paths': ['匿名附件.txt']}, prepare_research=outline,
            )
        search.assert_awaited_once()
        self.assertEqual(search.call_args.args[0], '合同履行')
        self.assertEqual(search.call_args.kwargs['rank_issue_groups'], [('实际占有', '留置权')])
        self.assertEqual(pack.call_args.kwargs['issue_terms'], ['实际占有', '留置权'])
        outline.assert_awaited_once()
        answer.assert_awaited_once()

    async def test_issue_shortlist_does_not_change_public_fetch_plan(self):
        from backend import case_research

        def judgment(index, title, holding):
            return {'title': title, 'case_number': f'（2025）粤民终{index}号', 'court': '匿名法院',
                    'holding': holding, 'body_fetched': True, 'source_kind': 'public_web',
                    'source_url': f'https://example.com/case/{index}', 'remote_score': .8 - index / 10}

        candidates = [judgment(1, '合同履行', '合同履行争议。'),
                      judgment(2, '合同履行争议', '另一合同履行争议。'),
                      judgment(3, '留置权争议', '留置权以实际占有为必要条件。')]
        async def fetch(plan, *, limit):
            return {'cases': deepcopy(candidates), 'retrieval_runs': [], 'errors': []}

        with patch('backend.public_case_web.search_public_cases', AsyncMock(side_effect=fetch)) as public_fetch, \
             patch('backend.case_hybrid.hybrid_rank', side_effect=lambda query, eligible, **_: (eligible, {'vector_available': False})):
            common = {'top_k': 2, 'sources': case_research.CASE_SOURCE_PUBLIC, 'verify_sources': False}
            baseline = await case_research.search_cases_structured('合同履行', **common)
            revised = await case_research.search_cases_structured('合同履行', **common, rank_issue_groups=[('留置权', '实际占有')])
        self.assertEqual(public_fetch.await_args_list[0], public_fetch.await_args_list[1])
        self.assertEqual([row['case_number'] for row in baseline['cases']], ['（2025）粤民终1号', '（2025）粤民终2号'])
        self.assertEqual([row['case_number'] for row in revised['cases']], ['（2025）粤民终1号', '（2025）粤民终3号'])

    async def test_case_material_drives_all_retrieval_and_citations(self):
        file_item = {'kind':'files','title':'材料','source':'a.txt','case_id':1,'locator':'第1段','block':'案件材料','excerpt':'案件材料'}
        article = {'kind':'knowledge','article_id':7,'title':'文章','block':'文章正文','excerpt':'正文'}
        fada = {'kind':'fada','id':'fada-12345678','title':'答问','block':'答问正文','excerpt':'正文'}
        async def ai(model, messages, **kwargs):
            if len(messages) == 2 and '提取具体争议焦点' in messages[0]['content']:
                return ('工程款支付争议', '', model)
            return ('结论【依据1】【依据2】【依据3】【依据4】', '', model)
        class Connection:
            def close(self): pass
        search = AsyncMock(return_value={'cases':[{'title':'公开案例','source_url':'https://example.com/judgment','holding':'法院原文'}], 'errors':[]})
        with patch.object(ask_combined, 'file_evidence', AsyncMock(return_value=([file_item], []))), \
             patch.object(ask_combined, 'knowledge_evidence', return_value=([article], [])) as knowledge, \
             patch.object(ask_combined, 'fada_evidence', return_value=([fada], [])) as fada_search, \
             patch('backend.case_research.search_cases_structured', search):
            result = await ask_combined.answer_combined(
                '生成报告', 'model', {'knowledge', 'fada', 'files', 'publicweb'},
                get_db=Connection, call_ai=ai, parse_file=None, search_articles=None,
                load_fada_items=None, national_law_context=None,
                file_scope={'case_id': 1, 'paths': ['__CASE_ROOT__']}, case_hub=True,
                original_question='检索支持被告观点的类案并生成报告',
            )
        self.assertEqual(knowledge.call_args.args[0], '工程款支付争议')
        self.assertEqual(fada_search.call_args.args[0], '工程款支付争议')
        self.assertEqual(search.call_args.args[0], '工程款支付争议\n检索目标：支持被告观点')
        self.assertEqual({item['source_type'] for item in result['cited_sources']}, {'local_file','article','fada','public_web'})
        self.assertEqual(next(item['url'] for item in result['cited_sources'] if item['source_type']=='public_web'), 'https://example.com/judgment')

    async def test_unreadable_case_material_fails_before_search(self):
        with patch.object(ask_combined, 'file_evidence', AsyncMock(return_value=([], ['没有文字']))), \
             patch.object(ask_combined, 'knowledge_evidence') as knowledge:
            with self.assertRaises(HTTPException) as error:
                await ask_combined.answer_combined(
                    '问题', 'model', {'files', 'knowledge'}, get_db=lambda: None, call_ai=AsyncMock(),
                    parse_file=None, search_articles=None, load_fada_items=None, national_law_context=None,
                    case_hub=True, file_scope={'case_id': 1, 'paths': ['__CASE_ROOT__']},
                )
        self.assertEqual(error.exception.status_code, 422)
        knowledge.assert_not_called()

    async def test_case_files_only_skips_the_search_outline(self):
        file_item = {'kind': 'files', 'title': '材料', 'block': '案件原文', 'excerpt': '原文', 'case_id': 1}
        prepare = AsyncMock(side_effect=AssertionError('no retrieval uses an outline'))
        answer = AsyncMock(return_value=('结论【依据1】', '', 'model'))
        with patch.object(ask_combined, 'file_evidence', AsyncMock(return_value=([file_item], []))):
            await ask_combined.answer_combined(
                '补全的检索对象', 'model', {'files'}, get_db=lambda: None, call_ai=answer,
                parse_file=None, search_articles=None, load_fada_items=None, national_law_context=None,
                case_hub=True, file_scope={'case_id': 1, 'paths': ['材料.txt']},
                original_question='本案有哪些材料？', case_preset_id='issue-evidence', prepare_research=prepare,
            )
        prepare.assert_not_called()
        answer.assert_awaited_once()
        prompt = answer.await_args.args[1][-1]['content']
        self.assertIn('本案有哪些材料？', prompt)
        self.assertIn('补全的检索对象', prompt)

    async def test_case_outline_preserves_original_tasks_for_combined_retrieval_and_answer(self):
        from backend import main

        original = '比较甲的法律依据，并且核对乙的例外。'
        file_item = {'kind': 'files', 'title': '材料', 'block': '案件原文', 'excerpt': '原文', 'case_id': 1}
        plan = {'query': '匿名检索争点', 'tasks': ['甲的法律依据', '乙的例外', '杜撰任务']}
        def response(text):
            return {'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}]}, 'deepseek-flash'

        combined = AsyncMock(side_effect=[response(json.dumps(plan, ensure_ascii=False)), response(
            '{"items":[{"index":1,"status":"addressed"},{"index":2,"status":"addressed"}]}')])
        answer = AsyncMock(return_value=('分项说明【依据1】', '', 'deepseek-flash'))
        search = Mock(return_value=([{'id': 1, 'title': '匿名文章', 'content': '原文'}], []))
        scope = {'id': None, 'version_label': ''}
        with patch.object(main, 'ai_strategy_snapshot', return_value=scope), \
             patch.object(main, 'get_db', return_value=Mock()), \
             patch.object(main.user_memory, 'request_state', return_value={'enabled': False}), \
             patch.object(main, '_plan_ask_intent', AsyncMock(side_effect=AssertionError('duplicate planner'))), \
             patch.object(main, '_call_ai_with_fallback', combined), \
             patch.object(main, '_call_ai_answer_with_continuation', answer), \
             patch.object(main, '_search_ask_articles', search), \
             patch.object(ask_combined, 'file_evidence', AsyncMock(return_value=([file_item], []))):
            result = await main.ask_combined_sources(
                question=original, model='deepseek-flash', sources='knowledge,files', case_hub=True,
                focus_case_id=1, paths='["材料.txt"]', memory_enabled=False,
            )
        self.assertEqual(result['task_understanding']['tasks'], ['甲的法律依据', '乙的例外'])
        self.assertEqual(result['task_coverage_review']['status'], 'reviewed')
        self.assertEqual([call.kwargs['max_tokens'] for call in combined.await_args_list], [1200, 360])
        self.assertTrue(combined.await_args_list[1].kwargs['single_attempt'])
        self.assertNotIn('quote_review', combined.await_args_list[1].kwargs)
        self.assertEqual(search.call_args.kwargs['original_question'], original)
        self.assertEqual(search.call_args.kwargs['plan_tasks'], ['甲的法律依据', '乙的例外'])
        self.assertIn('乙的例外', answer.await_args.args[1][-1]['content'])

    async def test_numbered_tasks_skip_planner_and_reach_one_knowledge_search(self):
        from backend import main

        tasks = ['核对留置权', '检索违约金', '研究抵销抗辩', '列出举证责任']
        question = '\n'.join(f'{i}. {task}' for i, task in enumerate(tasks, 1))
        search = Mock(return_value=[{'id': 1, 'title': '匿名文章', 'content': '原文'}])
        answer = AsyncMock(return_value=('结论【依据1】', '', 'deepseek-flash'))
        review = AsyncMock(return_value={'status': 'skipped', 'items': []})
        with patch.object(main, 'ai_strategy_snapshot', return_value={'id': None, 'version_label': ''}), \
             patch.object(main, 'get_db', return_value=Mock()), \
             patch.object(main.user_memory, 'request_state', return_value={'enabled': False}), \
             patch.object(main, '_plan_ask_intent', AsyncMock(side_effect=AssertionError('numbered tasks already known'))), \
             patch.object(main, '_review_ask_task_coverage', review), \
             patch.object(main, '_call_ai_answer_with_continuation', answer), \
             patch.object(main, 'search_articles_for_qa', search):
            result = await main.ask_combined_sources(
                question=question, model='deepseek-flash', sources='knowledge', memory_enabled=False,
            )
        search.assert_called_once()
        self.assertEqual(search.call_args.kwargs['task_queries'], tasks)
        self.assertEqual(result['task_understanding']['tasks'], tasks)
        answer.assert_awaited_once()

    async def test_explicit_no_network_prevents_selected_external_sources(self):
        file_item = {'kind': 'files', 'title': '材料', 'block': '案件原文', 'excerpt': '原文', 'case_id': 1}
        never = AsyncMock(side_effect=AssertionError('excluded external source called'))
        answer = AsyncMock(return_value=('结论【依据1】', '', 'model'))
        with patch.object(ask_combined, 'file_evidence', AsyncMock(return_value=([file_item], []))), \
             patch('backend.public_web_search.general_web_context', never), \
             patch('backend.case_research.search_cases_structured', never), \
             patch.object(qcc_mcp, 'search_cases', never):
            result = await ask_combined.answer_combined(
                '梳理附件中载明的争点，本轮不联网。', 'model', {'files', 'web', 'publicweb'},
                get_db=lambda: None, call_ai=answer, parse_file=None, search_articles=None, load_fada_items=None,
                national_law_context=None, case_hub=True, case_mcp_sources={'qcc_case'},
                file_scope={'case_id': 1, 'paths': ['材料.txt']}, prepare_research=never,
            )
        self.assertEqual(result['combined_sources'], ['files'])
        self.assertIn('跳过已勾选来源', result['warnings'][0])
        never.assert_not_awaited()

    async def test_unstructured_case_provider_stays_a_lead_under_explicit_scope(self):
        file_item = {'kind': 'files', 'title': '匿名附件', 'block': '文件原文', 'excerpt': '原文', 'case_id': 1}
        answer = AsyncMock(return_value=('本案材料【依据1】', '', 'model'))
        prep = AsyncMock(return_value=('留置权候选', '', 'model'))
        search = AsyncMock(return_value='提供方列出的匿名裁判')
        with patch.object(ask_combined, 'file_evidence', AsyncMock(return_value=([file_item], []))), \
             patch.object(qcc_mcp, 'search_cases', search):
            result = await ask_combined.answer_combined(
                '检索类案，裁判日期为2025-05-03。', 'model', {'files'}, get_db=lambda: None, call_ai=answer,
                parse_file=None, search_articles=None, load_fada_items=None, national_law_context=None,
                file_scope={'case_id': 1, 'paths': ['匿名附件.txt']}, case_hub=True,
                case_mcp_sources={'qcc_case'}, prepare_research=prep,
            )
        search.assert_awaited_once()
        self.assertTrue(any('未逐案核实' in warning for warning in result['warnings']))
        self.assertIn('只能作为检索线索', answer.await_args.args[1][1]['content'])

    def test_fada_retrieval_balances_task_candidates_without_more_term_checks(self):
        from backend import fada_catalog

        primary = ('留置', '交付', '合同', '违约', '付款', '催告', '利息', '收据')
        article_tasks = {'留置争点': ['留置', '交付'], '抵销争点': ['抵销', '到期']}
        items = [
            {'id': str(i), 'idx': i, 'question': '留置问答', 'answer': '交付合同'} for i in range(14)
        ] + [{'id': 'second', 'idx': 14, 'question': '抵销问答', 'answer': '到期'}]
        def tokenize(query):
            return article_tasks.get(query, list(primary))

        with patch('backend.fada_catalog._fada_query_tokens', side_effect=tokenize), \
             patch('backend.fada_catalog._fada_score_item', wraps=fada_catalog._fada_score_item) as score:
            baseline, _ = ask_combined.fada_evidence('改写检索描述', None, 16000, load_fada_items=lambda **_: items)
            score.reset_mock()
            result, _ = ask_combined.fada_evidence(
                '改写检索描述', None, 16000, load_fada_items=lambda **_: items, plan_tasks=list(article_tasks),
            )
        self.assertNotIn('second', [item['id'] for item in baseline])
        self.assertIn('second', [item['id'] for item in result])
        self.assertEqual(len(result), len(baseline))
        self.assertEqual(score.call_count, len(items))
        self.assertTrue(all(len(call.args[1]) == len(primary) for call in score.call_args_list))

    async def test_legal_mcp_is_explicit_and_failure_does_not_invent_evidence(self):
        file_item = {'kind':'files','title':'材料','source':'a.txt','case_id':1,'block':'案件原文','excerpt':'原文'}
        async def ai(model, messages, **kwargs):
            return ('合同争议' if '提取具体争议焦点' in messages[0]['content'] else '结论【依据1】【依据2】', '', model)
        national = AsyncMock(return_value=('实际法规原文', []))
        case_search = AsyncMock(return_value='实际案例原文')
        failed = AsyncMock(side_effect=RuntimeError('offline'))
        unselected = AsyncMock(side_effect=AssertionError('unselected source called'))
        with patch.object(ask_combined, 'file_evidence', AsyncMock(return_value=([file_item], []))), \
             patch.object(qcc_mcp, 'search_cases', case_search), \
             patch.object(qcc_mcp, 'search_laws', failed), \
             patch.object(pkulaw_mcp, 'search_cases', unselected):
            result = await ask_combined.answer_combined(
                '问题', 'model', {'files'}, get_db=lambda: None, call_ai=ai, parse_file=None,
                search_articles=None, load_fada_items=None, national_law_context=national,
                case_hub=True, case_mcp_sources={'national_law', 'qcc_case', 'qcc_law'},
                file_scope={'case_id': 1, 'paths': ['__CASE_ROOT__']},
                original_question='检索支持被告观点的类案',
            )
        national.assert_awaited_once_with('合同争议')
        case_search.assert_awaited_once_with('合同争议\n检索目标：支持被告观点', top_k=8)
        failed.assert_awaited_once_with('合同争议', top_k=6)
        unselected.assert_not_awaited()
        self.assertEqual(result['source_breakdown']['case_mcp'], 2)
        self.assertTrue(any('企查查法律法规检索失败' in warning for warning in result['warnings']))

    async def test_case_hub_rejects_missing_or_non_case_material_before_retrieval(self):
        for sources, scope in [({'knowledge'}, None), ({'knowledge','files'}, {'session_id':'local','file_ids':['1']}),
                               ({'files'}, {'case_id':1,'paths':[]})]:
            with self.subTest(sources=sources, scope=scope), self.assertRaises(HTTPException) as error:
                await ask_combined.answer_combined(
                    '问题', 'model', sources, get_db=lambda: None, call_ai=AsyncMock(),
                    parse_file=None, search_articles=None, load_fada_items=None, national_law_context=None,
                    case_hub=True, file_scope=scope,
                )
            self.assertEqual(error.exception.status_code, 422)

class KnowledgePackTests(unittest.IsolatedAsyncioTestCase):
    async def test_export_contains_separate_complete_originals(self):
        import io
        import sqlite3
        import zipfile
        from docx import Document
        from backend import main
        with tempfile.TemporaryDirectory() as directory:
            database = str(Path(directory) / 'test.sqlite')
            conn = sqlite3.connect(database)
            conn.execute('CREATE TABLE articles (id INTEGER PRIMARY KEY, title TEXT, content TEXT, summary TEXT, source_url TEXT, source_filename TEXT, created_at TEXT)')
            conn.execute('INSERT INTO articles VALUES (1, ?, ?, ?, ?, ?, ?)', ('知识文章', '文章开头\n文章结尾', '', '', '', ''))
            conn.commit(); conn.close()
            def get_db():
                conn = sqlite3.connect(database)
                conn.row_factory = sqlite3.Row
                return conn
            file_item = {'block':'案件材料', 'kind':'files'}
            fada = {'question':'如何处理争议？','answer':'答问开头\n答问结尾'}
            with patch('backend.ask_combined.file_evidence', AsyncMock(return_value=([file_item], []))), \
                 patch.object(main, 'get_db', get_db), \
                 patch.object(main, '_call_ai_answer_with_continuation', AsyncMock(return_value=('合同争议', '', 'model'))), \
                 patch.object(main, 'search_articles_for_qa', return_value=[{'id':1}]), \
                 patch.object(main, '_load_fada_structured_items', return_value=[fada]), \
                 patch.object(main, '_fada_query_tokens', return_value=['合同']), \
                 patch.object(main, '_fada_score_item', return_value=(10, [])):
                response = await main.export_case_hub_knowledge_pack('生成知识包', 1, 'model', False, '["__CASE_ROOT__"]', 'knowledge,fada')
                data = b''.join([chunk async for chunk in response.body_iterator])
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                docs = [name for name in archive.namelist() if name.endswith('.docx')]
                self.assertEqual(len(docs), 2)
                texts = ['\n'.join(p.text for p in Document(io.BytesIO(archive.read(name))).paragraphs) for name in docs]
                self.assertTrue(any('文章开头' in text and '文章结尾' in text for text in texts))
                self.assertTrue(any('答问开头' in text and '答问结尾' in text for text in texts))
                self.assertIn('检索说明.txt', archive.namelist())

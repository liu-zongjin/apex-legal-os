import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi import FastAPI

from backend import ask_combined


class _Connection:
    def close(self):
        pass


class ArticleScopeTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.execute('CREATE TABLE articles (id INTEGER, title TEXT, tags TEXT, domains TEXT, created_at TEXT)')
        self.conn.execute('CREATE TABLE tag_groups (id INTEGER, name TEXT, category_id INTEGER)')
        self.conn.executemany('INSERT INTO articles VALUES (?,?,?,?,?)', [
            (1, 'a', '["合同","作者:张三"]', '["建设工程"]', '2026-01-01'),
            (2, 'b', '["破产"]', '["公司"]', '2026-01-02'),
            (3, 'c', '["合同"]', '["建设工程"]', '2026-01-03'),
        ])
        self.conn.execute("INSERT INTO tag_groups VALUES (1,'合同',7)")

    def test_each_scope_matches_its_ask_route(self):
        cases = {
            'article': ({'type': 'article', 'id': 2}, [2]),
            'results': ({'type': 'results', 'ids': [1, '3', 'x']}, [1, 3]),
            'tag': ({'type': 'tag', 'tag': '合同'}, [1, 3]),
            'author': ({'type': 'author', 'author': '张三'}, [1]),
            'domain': ({'type': 'domain', 'domain': '建设工程'}, [1, 3]),
            'category': ({'type': 'category', 'catId': 7}, [1, 3]),
        }
        for name, (scope, expected) in cases.items():
            with self.subTest(scope=name):
                self.assertEqual(sorted(ask_combined.article_ids_for_scope(self.conn, scope) or []), expected)

    def test_invalid_explicit_scope_never_searches_the_whole_library(self):
        scopes = [
            {'type': 'unknown'}, {'type': 'results', 'ids': '123'}, {'type': 'article', 'id': 'abc'},
            *({'type': value} for value in (None, '', False, 0)),
        ]
        search = Mock(side_effect=AssertionError('invalid selection expanded to the whole library'))
        for scope in scopes:
            with self.subTest(scope=scope):
                evidence, notes = ask_combined.knowledge_evidence(
                    '查找匿名材料', self.conn, scope, 5000, search_articles=search,
                )
                self.assertEqual(evidence, [])
                self.assertTrue(notes)
        search.assert_not_called()

    def test_whole_library_returns_none(self):
        for scope in (None, {}, {'type': 'section'}):
            self.assertIsNone(ask_combined.article_ids_for_scope(self.conn, scope))

    def test_case_article_scope_reads_live_links_and_handles_broad_questions(self):
        self.conn.executescript("""
            ALTER TABLE articles ADD COLUMN content TEXT;
            ALTER TABLE articles ADD COLUMN summary TEXT;
            ALTER TABLE articles ADD COLUMN source_url TEXT;
            ALTER TABLE articles ADD COLUMN source_filename TEXT;
            UPDATE articles SET content = '本案原文' WHERE id=1;
            UPDATE articles SET content = '另案原文' WHERE id=2;
            CREATE TABLE case_manager_cases (id INTEGER PRIMARY KEY, source_status TEXT);
            CREATE TABLE research_projects (id INTEGER PRIMARY KEY, case_id INTEGER, updated_at TEXT);
            CREATE TABLE research_project_articles (project_id INTEGER, article_id INTEGER, created_at TEXT);
            INSERT INTO case_manager_cases VALUES (61,'active'), (62,'active');
            INSERT INTO research_projects VALUES (10,61,'2026-01-01'), (20,62,'2026-01-01');
            INSERT INTO research_project_articles VALUES
                (10,1,'2026-01-01'),(10,99,'2026-01-01'),(20,2,'2026-01-01');
        """)
        scope = {'type': 'case_articles', 'caseId': 61}
        self.assertEqual(ask_combined.article_ids_for_scope(self.conn, scope), [1])
        search = Mock(return_value=([], []))
        evidence, notes = ask_combined.knowledge_evidence(
            '概括这些文章', self.conn, scope, 6000, search_articles=search,
        )
        self.assertEqual([entry['article_id'] for entry in evidence], [1])
        self.assertIn('本案原文', evidence[0]['block'])
        self.assertTrue(notes)
        self.assertEqual(search.call_args.kwargs['article_ids'], [1])
        self.conn.execute('DELETE FROM research_project_articles WHERE project_id=10')
        self.assertEqual(ask_combined.knowledge_evidence(
            '概括这些文章', self.conn, scope, 6000, search_articles=search,
        ), ([], ['本案没有可用的已绑定文章。']))
        search.assert_called_once()


class CitationTests(unittest.TestCase):
    items = [
        {'kind': 'knowledge', 'article_id': 11, 'title': '文章甲', 'source': '最高法', 'excerpt': '摘要甲',
         'block': '正文甲'},
        {'kind': 'fada', 'id': 'fada-12345678', 'idx': 5, 'batch': '第1批', 'topic': '合同',
         'question': '违约金如何调整', 'title': '违约金如何调整', 'excerpt': '答问原文', 'block': '答问原文'},
        {'kind': 'files', 'file_index': 1, 'title': '起诉状.pdf', 'source': '材料/起诉状.pdf', 'locator': '第 2 页',
         'case_id': 9, 'session_id': '', 'excerpt': '诉讼请求', 'block': '诉讼请求'},
    ]

    def test_only_cited_evidence_is_renumbered(self):
        answer = '第一点【依据2】；第二点【依据3】；重复【依据2】；越界【依据9】'
        clean, cited, matched = ask_combined.map_citations(answer, self.items)
        self.assertTrue(matched)
        self.assertEqual(clean, '第一点【依据1】；第二点【依据2】；重复【依据1】；越界')
        self.assertEqual([item['kind'] for item in cited], ['fada', 'files'])

    def test_unsupported_citation_markers_are_removed_even_when_none_match(self):
        self.assertEqual(ask_combined.map_citations('结论【依据99】', self.items), ('结论', [], False))

    def test_case_number_audit_accepts_user_quoted_and_supplied_numbers(self):
        supplied = {**self.items[0], 'block': '记载（2025）甲民终12号。'}
        warnings = ask_combined.citation_warnings(
            '未查到（2026）甲民初9号。另有(2025)甲民终12号【依据1】。',
            [supplied], '查询(2026)甲民初9号。',
        )
        self.assertEqual(warnings, [])

    def test_citation_audit_checks_specific_case_and_skips_ambiguous_attributions(self):
        first = '（2025）甲民终12号'
        second = '（2025）乙民终34号'
        items = [
            {'block': f'案号：{first}', 'case_metadata': {'case_number': first}},
            {'block': f'案号：{second}', 'case_metadata': {'case_number': second}},
        ]
        for text in (f'{first}判决确认合同有效【依据2】。', f'{first}判决确认合同有效。【依据2】'):
            with self.subTest(text=text):
                warnings = ask_combined.citation_warnings(text, items, '请检索合同类案')
                self.assertEqual(len(warnings), 1)
                self.assertIn(f'正文案号 {first}，所引材料案号 {second}', warnings[0])

        accepted = (
            (f'{first}判决确认合同有效【依据1】。', items, '请检索合同类案'),
            (f'{first}判决确认合同有效【依据2】。', items, f'请研究{first}'),
            (f'{first}判决与其他案例不同【依据2】。', items, '请检索合同类案'),
            (f'{first}判决确认合同有效【依据1】【依据2】。', items, '请检索合同类案'),
            (f'{first}判决确认合同有效【依据2】。', [items[0], {'block': '一段非结构化资料。'}], '请检索合同类案'),
            (f'{first}判决确认合同有效【依据2】。', [items[0], {**items[1], 'block': f'案号：{second}\n裁判理由援引{first}'}], '请检索合同类案'),
        )
        for text, evidence, question in accepted:
            with self.subTest(text=text, question=question):
                self.assertEqual(ask_combined.citation_warnings(text, evidence, question), [])

    def test_citation_audit_compares_only_unambiguous_literal_amount_and_date_fields(self):
        item = {'block': '合同总价：100万元\n签订日期：2025-05-03'}
        conflicting = (
            ('合同载明合同总价为120万元【依据1】。', '合同总价正文写为 120万元，所引材料写为 100万元'),
            ('材料记载签订日期为2025年5月4日。【依据1】', '签订日期正文写为 2025年5月4日，所引材料写为 2025-05-03'),
        )
        for text, detail in conflicting:
            with self.subTest(text=text):
                warnings = ask_combined.citation_warnings(text, [item], '请归纳')
                self.assertEqual(len(warnings), 1)
                self.assertIn(detail, warnings[0])

        accepted = (
            ('合同载明合同总价为1,000,000元【依据1】。', [item], '请归纳'),
            ('材料记载签订日期为2025年5月3日【依据1】。', [item], '请归纳'),
            ('合同载明合同总价为120万元【依据1】。', [item], '用户给出的金额是1,200,000元'),
            ('结合税费计算后，合同总价为120万元【依据1】。', [item], '请归纳'),
            ('合同载明合同总价为120万元至150万元【依据1】。', [item], '请归纳'),
            ('合同载明合同总价为120万元【依据1】。', [{**item, 'vision': True}], '请归纳'),
            ('合同载明合同总价为120万元【依据1】。', [{'block': '合同总价：100万元。补充合同总价：130万元。'}], '请归纳'),
            ('合同载明合同总价为120万元【依据1】。', [{'block': '合同总价：100万元、120万元两档。'}], '请归纳'),
            ('合同载明合同总价为120万元【依据1】。', [{'block': '逾期金额：100万元。'}], '请归纳'),
            ('合同载明合同总价为120万元【依据1】。', [{'block': '合同总价：100美元。'}], '请归纳'),
        )
        for text, evidence, question in accepted:
            with self.subTest(text=text, question=question):
                self.assertEqual(ask_combined.citation_warnings(text, evidence, question), [])

    def test_case_evidence_distinguishes_sources_and_keeps_identifiers(self):
        case = {
            'title': '匿名建设工程裁判',
            'court': '匿名高级人民法院',
            'case_number': '（2025）甲民终12号',
            'judgment_date': '2025-05-03',
            'source_url': 'https://example.invalid/case',
            'adjudicated_facts': '法院认定甲与乙订立合同。',
            'factual_summary': '来源概括为合同纠纷。',
            'holding_original': '本院认为，合同有效。其他文字。',
            'holding': '本院认为，合同有效。',
            'verification': {'status': 'archived', 'authority_status': 'public_archive'},
        }
        item = ask_combined.case_evidence(case, 'publicweb', 500)
        self.assertIn('案号：' + case['case_number'], item['block'])
        self.assertIn('法院：' + case['court'], item['block'])
        self.assertIn('裁判日期：' + case['judgment_date'], item['block'])
        self.assertIn('裁判理由节选：\n本院认为，合同有效。', item['block'])
        self.assertIn('裁判查明段节选：\n法院认定', item['block'])
        self.assertIn('来源摘要（可能含当事人陈述）：\n来源概括', item['block'])
        self.assertIn('公开存档，非法院官方发布', item['block'])
        card = ask_combined.citation_payload(item, 1)
        self.assertEqual(card['case_number'], case['case_number'])
        self.assertEqual(card['court'], case['court'])
        self.assertEqual(card['judgment_date'], case['judgment_date'])
        self.assertEqual(card['verification_status'], 'archived')
        self.assertNotIn('verified', card)

    def test_case_evidence_keeps_relevant_rule_and_exception_with_disposition(self):
        rule = '交付后可以依约抵扣工程款。'
        exception = '但是，只有抵债房屋已实际交付时才发生上述抵扣。'
        case = {
            'title': '匿名裁判',
            'case_number': '（2025）甲民终12号',
            'source_url': 'https://zh.wikisource.org/wiki/' + '%E5%90%8D' * 70,
            'holding': '来源整理称可以抵扣。',
            'holding_original': ''.join(f'对此项程序费用法院另计{index}元。' for index in range(85)) + rule + exception,
            'adjudicated_facts': '本院查明：原告诉称另一笔工程款已清偿。被告辩称未清偿。本院另查明案涉房屋未实际交付。',
            'disposition': '一、驳回上诉；二、维持原判。\n如不服本判决，另行办理手续。\n审判长匿名。',
        }
        item = ask_combined.case_evidence(case, 'publicweb', 500, issue_terms=('实际交付|交房', '抵扣工程款'))
        block = item['block']
        self.assertLessEqual(ask_combined._tokens(block), 500)
        self.assertIn(rule + exception, block)
        self.assertIn('裁判结果节选：\n一、驳回上诉', block)
        self.assertNotIn('如不服本判决', block)
        self.assertNotIn('来源整理称可以抵扣', block)
        self.assertIn('裁判查明段节选：\n本院另查明案涉房屋未实际交付。', block)
        self.assertIn('当事人陈述节选：\n本院查明：原告诉称', block)
        self.assertIn('原文链接见引用卡片', block)
        self.assertNotIn(case['source_url'], block)
        self.assertEqual(item['url'], case['source_url'])
        self.assertIn(rule + exception, item['excerpt'])

    def test_oversized_qualified_rule_is_never_returned_without_its_limitation(self):
        rule = '交付后可以依约抵扣工程款。'
        long_exception = '但是，' + '这些情况须依原文分别处理，' * 90 + '本案并未实际交付。'
        case = {
            'title': '匿名裁判',
            'source_url': 'https://example.invalid/case',
            'holding_original': rule + long_exception,
            'disposition': '驳回上诉，维持原判。',
        }
        item = ask_combined.case_evidence(case, 'publicweb', 500, issue_terms=('抵扣工程款',))
        self.assertIn('裁判结果节选：\n驳回上诉，维持原判。', item['block'])
        self.assertNotIn(rule, item['block'])
        self.assertNotIn(rule, item['excerpt'])

    def test_case_evidence_marks_omitted_fragments_without_merging_two_quotations(self):
        first = '本案讨论工程结算。'
        last = '法院另行讨论优先受偿。'
        case = {
            'title': '匿名裁判',
            'source_url': 'https://example.invalid/case',
            'holding_original': first + '无关背景' * 250 + '。' + last,
        }
        item = ask_combined.case_evidence(case, 'publicweb', 500, issue_terms=('工程结算', '优先受偿'))
        self.assertIn(f'{first}{ask_combined._CASE_OMISSION}{last}', item['block'])
        self.assertEqual(item['excerpt'], first)

    def test_payload_keeps_the_shape_each_source_already_renders(self):
        knowledge = ask_combined.citation_payload(self.items[0], 1)
        fada = ask_combined.citation_payload(self.items[1], 2)
        files = ask_combined.citation_payload(self.items[2], 3)
        self.assertEqual(knowledge['source_type'], 'article')
        self.assertEqual(knowledge['article_id'], 11)
        self.assertEqual(fada['source_type'], 'fada')
        self.assertEqual(fada['id'], 'fada-12345678')
        self.assertEqual(files['source_type'], 'local_file')
        self.assertEqual(files['case_id'], 9)
        self.assertEqual(files['id'], 'file-3')

    def test_materials_carry_one_numbering(self):
        messages = ask_combined.build_messages('违约金能否调整？', self.items, '')
        self.assertEqual(len(messages), 2)
        self.assertIn('【依据1｜知识库文章】', messages[1]['content'])
        self.assertIn('【依据2｜法答网答问】', messages[1]['content'])
        self.assertIn('【依据3｜所选文件】', messages[1]['content'])
        self.assertIn('违约金能否调整？', messages[1]['content'])
        self.assertIn('不得补写', messages[0]['content'])

    def test_noncontiguous_retrieval_passages_never_share_a_citation(self):
        text = '第一处原文。' + '\n\n…（相关段落分隔）…\n\n' + '第二处原文。'
        self.assertEqual(list(ask_combined._evidence_spans(text)), ['第一处原文。', '第二处原文。'])
        search = Mock(return_value=([{'id': 1, 'title': '匿名文章', 'content': text}], []))
        items, _ = ask_combined.knowledge_evidence(
            '问题', None, {'type': 'section'}, 5000, search_articles=search,
        )
        self.assertEqual([item['excerpt'] for item in items], ['第一处原文。', '第二处原文。'])
        self.assertEqual(ask_combined.citation_payload(items[1], 2)['quote'], '第二处原文。')


class AnswerFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_route_passes_scoped_adapters_and_keeps_citations(self):
        from backend import main

        article = {'id': 11, 'title': '匿名文章', 'source': '本地知识库', 'content': '匿名文章原文。'}
        selected_fada = {**CitationTests.items[1], 'answer': '已选答问原文。'}
        other_fada = {**selected_fada, 'id': 'fada-00000001', 'answer': '未选答问原文。'}
        search = Mock(return_value=([article], []))
        load_fada_items = Mock(return_value=[selected_fada, other_fada])
        model_call = AsyncMock(return_value=('结论【依据1】【依据2】', '', 'deepseek-chat'))
        request_id = 'fixture_combined_adapters'
        app = FastAPI()
        app.post('/api/ask-combined')(main.ask_combined_sources)
        with tempfile.TemporaryDirectory(prefix='stella-combined-ask-') as directory, \
             patch.object(main, 'DB_PATH', Path(directory) / 'anonymous.db'), \
             patch.object(main, '_plan_ask_intent', AsyncMock(return_value={'status': 'skipped'})), \
             patch.object(main, '_resolve_follow_up_question', AsyncMock(return_value='检索问题')), \
             patch.object(main, '_search_ask_articles', search), \
             patch.object(main, '_load_fada_structured_items', load_fada_items), \
             patch.object(main, '_call_ai_answer_with_continuation', model_call):
            main.init_db()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://fixture') as client:
                response = await client.post('/api/ask-combined', data={
                    'question': '匿名问题', 'model': 'deepseek-chat', 'sources': 'knowledge,fada',
                    'kb_scope': json.dumps({'type': 'results', 'ids': [11]}), 'fada_ids': selected_fada['id'],
                    'memory_enabled': 'false', 'request_id': request_id,
                })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(search.call_args.args[0], '检索问题')
        self.assertEqual(search.call_args.kwargs['article_ids'], [11])
        load_fada_items.assert_called_once_with(include_notes=True)
        evidence = model_call.await_args.args[1][1]['content']
        self.assertIn('已选答问原文。', evidence)
        self.assertNotIn('未选答问原文。', evidence)
        result = response.json()
        self.assertEqual([item['source_type'] for item in result['cited_sources']], ['article', 'fada'])
        progress = main.get_ask_progress(request_id)
        self.assertIn('combined_search', [event['stage'] for event in progress['events']])
        self.assertEqual(progress['status'], 'complete')

    async def run_answer(self, reply, sources=('knowledge', 'fada'), file_scope=None):
        calls = []
        article = {'id': 11, 'title': '文章甲', 'source': '最高法', 'content': '正文甲'}
        fada = {**CitationTests.items[1], 'answer': '答问原文'}
        search_articles = Mock(return_value=([article], []))
        load_fada_items = Mock(return_value=[fada])

        async def call_ai(model, messages, **options):
            calls.append(messages)
            return reply, '', model

        with patch.dict(sys.modules, {'backend.main': None}), patch('backend.main', None, create=True), \
             patch.object(ask_combined, 'file_evidence', return_value=([CitationTests.items[2]], [])):
            result = await ask_combined.answer_combined(
                '违约金能否调整？', 'deepseek-chat', set(sources), get_db=_Connection,
                call_ai=call_ai, parse_file=None, search_articles=search_articles,
                load_fada_items=load_fada_items, national_law_context=None,
                kb_scope={'type': 'section'}, fada_scope={'ids': [fada['id']]}, file_scope=file_scope)
        self.assertEqual(search_articles.call_count, int('knowledge' in sources))
        self.assertEqual(load_fada_items.call_count, int('fada' in sources))
        if 'fada' in sources:
            load_fada_items.assert_called_once_with(include_notes=True)
        return result, calls

    async def test_two_sources_answer_once_with_unified_citations(self):
        result, calls = await self.run_answer('结论【依据1】与【依据2】')
        self.assertEqual(len(calls), 1)
        self.assertEqual(result['source_mode'], 'combined')
        self.assertEqual([item['source_type'] for item in result['cited_sources']], ['article', 'fada'])
        self.assertEqual(result['source_breakdown'], {'knowledge': 1, 'fada': 1})
        self.assertEqual(result['warnings'], [])
        self.assertEqual(result['answer'], '结论【依据1】与【依据2】')

    async def test_missing_markers_keep_every_material_and_warn(self):
        result, _calls = await self.run_answer('没有任何引用的结论【依据99】')
        self.assertEqual(len(result['cited_sources']), 2)
        self.assertTrue(all(item['citation_status'] == 'candidate' for item in result['cited_sources']))
        self.assertEqual(result['answer'], '没有任何引用的结论')
        self.assertTrue(any('没有可定位的引用' in warning for warning in result['warnings']))
        self.assertFalse(any('回答引用了多个来源' in step for step in result['research_trace']))

    async def test_unknown_case_number_remains_visible_with_warning(self):
        answer = '这里只引用了不存在于材料中的（2025）甲民终123号【依据1】'
        result, _calls = await self.run_answer(answer)
        self.assertEqual(result['answer'], answer)
        self.assertEqual(result['cited_sources'][0]['citation_status'], 'cited')
        self.assertTrue(any('（2025）甲民终123号' in warning for warning in result['warnings']))

    async def test_file_span_markers_are_removed_from_the_shared_numbering(self):
        result, _calls = await self.run_answer('结论[FILE:3]【依据1】')
        self.assertNotIn('[FILE:', result['answer'])

    async def test_no_material_is_a_clear_failure(self):
        async def call_ai(model, messages, **options):
            return '不应调用', '', model

        with self.assertRaises(Exception) as context:
            await ask_combined.answer_combined(
                '问题', 'deepseek-chat', {'knowledge', 'fada'}, get_db=_Connection,
                call_ai=call_ai, parse_file=None, search_articles=Mock(return_value=([], [])),
                load_fada_items=Mock(return_value=[]), national_law_context=None)
        self.assertIn('没有取得可用材料', str(getattr(context.exception, 'detail', context.exception)))

    async def test_files_only_uses_its_own_evidence(self):
        result, calls = await self.run_answer('结论【依据1】', sources=('files',),
                                              file_scope={'case_id': 9, 'paths': ['材料/起诉状.pdf']})
        self.assertEqual(len(calls), 1)
        self.assertEqual(result['combined_sources'], ['files'])
        self.assertEqual(result['cited_sources'][0]['source_type'], 'local_file')

    async def test_input_budget_omissions_are_reported(self):
        from backend.ai_input import size
        large = [{**CitationTests.items[0], 'article_id': i, 'block': '法' * 4000} for i in range(3)]
        async def ai(model, messages, **options):
            self.assertLessEqual(size(messages) + ask_combined.ANSWER_TOKENS, 12000)
            return '结论【依据1】', '', model
        with patch('backend.ai_context.model_budget', return_value=12000), \
             patch.object(ask_combined, 'knowledge_evidence', return_value=(large, [])):
            result = await ask_combined.answer_combined(
                '问题', 'model', {'knowledge'}, get_db=_Connection, call_ai=ai, parse_file=None,
                search_articles=None, load_fada_items=None, national_law_context=None)
        self.assertLess(result['source_breakdown']['knowledge'], 3)
        self.assertTrue(any('未纳入回答' in warning for warning in result['warnings']))


if __name__ == '__main__':
    unittest.main()

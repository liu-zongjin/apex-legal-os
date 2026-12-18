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

    def test_table_amount_is_checked_against_its_own_field_not_a_filename_or_another_row(self):
        span = '标的总额\t85,600元\n\n已支付购房款\t86,500元'
        item = {'block': '《标的总额：86,500元。docx》\n' + span, 'file_span': span}
        claim = '起诉状“标的总额”栏：**86,500元**【依据1】。'
        warnings = ask_combined.citation_warnings(claim, [item], '合计多少？')
        self.assertEqual(len(warnings), 1)
        self.assertIn('标的总额正文写为 86,500元，所引材料写为 85,600元', warnings[0])
        for text, source in [
            (claim.replace('86,500元', '8.56万元'), item),
            (claim, {**item, 'file_span': span + '\n标的总额\t87,500元'}),
            (claim, {**item, 'file_span': '标的总额\t85,600元、86,500元两档。'}),
            (claim, {**item, 'vision': True}),
            (claim, {**item, 'file_span': '另行确定。'}),
        ]:
            with self.subTest(text=text, source=source):
                self.assertEqual(ask_combined.citation_warnings(text, [source], '合计多少？'), [])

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


class StatementFocusTests(unittest.TestCase):
    def test_only_direct_single_statement_questions(self):
        from backend.case_folder_focus import statement_focus
        for question, expected in (
            ('对方关于交付时间的问题是怎么说的？', ('对方', '交付时间')),
            ('甲公司对于押金有何答复', ('甲公司', '押金')),
            ('请问，关于交付时间，甲公司的说法是什么？', ('甲公司', '交付时间')),
            ('乙单位针对设备维护一事如何回应？', ('乙单位', '设备维护')),
            ('某单位承诺何时退费？', ('某单位', '退费')),
            ('乙公司的代理人对样本如何表态？', ('乙公司的代理人', '样本')),
            ('甲方当庭对交货时间作何陈述？', ('甲方', '交货时间')),
            ('甲方对交货时间作了什么书面承诺？', ('甲方', '交货时间')),
            ('关于折抵租金，甲方在调解时是否同意？', ('甲方', '折抵租金')),
            ('被告对证据三提出了哪些质证意见？', ('被告', '证据三')),
            ('甲公司在调解时就押金给过什么答复？', ('甲公司', '押金')),
            ('乙公司是否书面承诺退还押金？', ('乙公司', '退还押金')),
            ('乙公司是如何回应延期交付的？', ('乙公司', '延期交付')),
            ('乙公司同意延期交付了吗？', ('乙公司', '延期交付')),
            ('乙方承诺的交货期限是什么？', ('乙方', '交货期限')),
            ('请整理甲公司在庭审笔录中关于尾款的陈述。', ('甲公司', '尾款')),
            ('甲公司应当如何答复？', ('', '')),
            ('甲公司是否应当承诺退款？', ('', '')),
            ('你对押金有什么意见？', ('', '')),
            ('甲公司对押金的答复是什么，是否合法？', ('', '')),
            ('甲公司对押金怎么说？请结合知识库分析。', ('', '')),
            ('民法典对于租赁押金是怎么说的？', ('', '')),
            ('甲公司对押金怎么说，与其他类案比较如何？', ('', '')),
            ('请核对付款金额及期限。', ('', '')),
        ):
            with self.subTest(question=question):
                self.assertEqual(statement_focus(question), expected)

    def test_multiple_tasks_only_supply_retrieval_hints(self):
        from backend.case_folder_focus import statement_focus, retrieval_statement_focus
        question = '甲方就押金有何答复？并分析适用法规。'
        self.assertEqual(statement_focus(question), ('', ''))
        self.assertEqual(retrieval_statement_focus(question), ('甲方', '押金'))

    def test_related_terms_are_leads_and_a_shared_activity_is_not_a_match(self):
        from backend.case_folder_focus import issue_strength
        for text, score in (
            ('甲公司缴纳装修保证金。', 3), ('请退还保证金。', 2), ('装修押金暂不收取。', 1),
            ('另行缴纳装修管理费。', 1), ('装修管理费无需另缴。', 1),
            ('装修项目由甲负责。', 0), ('装修税已缴纳。', 0),
        ):
            with self.subTest(text=text):
                self.assertEqual(issue_strength('装修保证金', text), score)


class StatementFlowTests(unittest.IsolatedAsyncioTestCase):
    question = '甲公司关于交付时间的问题是怎么说的？'

    async def run_statement(self, *, hub=True, scope=None, question=None, reply='见原件【依据1】',
                            budget=32000, rows=None):
        rows = rows or [
            ('原告证据清单.pdf', '甲公司情况说明，证明目的：甲公司同意本月交付。'),
            ('甲公司情况说明一.pdf', '对于仓储费用，我司尚在核实。'),
            ('甲公司情况说明二.pdf', '关于交付时间，我司尚未确认具体日期。' + '交接需另行通知。' * 70),
        ] + [(f'其他单位答复{i}.pdf', '关于交付时间，我方提交过申请。') for i in range(12)]
        evidence = [dict(kind='files', title=name, source='来函/' + name, case_id=7, locator='第 2 页',
                         block=f'《{name}》\n{body}', excerpt=body[:400]) for name, body in rows]
        self.search = Mock(return_value=([{'id': 17, 'title': '合同规则', 'content': '交付时间的一般法规。'}], []))
        self.prepare = AsyncMock(return_value=('合同规则', '', 'model'))
        self.answer = AsyncMock(return_value=(reply, '', 'model'))
        files = {'case_id': 7, 'paths': ['__CASE_ROOT__'], 'file_reading': {'mode': 'smart'}, 'instructions': ''}
        with patch('backend.ai_context.model_budget', return_value=budget), \
             patch.object(ask_combined, 'file_evidence', return_value=(evidence, [])):
            return await ask_combined.answer_combined(
                question or self.question, 'model', {'knowledge', 'files'}, get_db=_Connection,
                call_ai=self.answer, parse_file=None, search_articles=self.search, prepare_research=self.prepare,
                load_fada_items=None, national_law_context=None, case_hub=hub,
                kb_scope=scope or {'type': 'section'}, file_scope=files)

    async def test_topic_original_first_and_full_library_still_searched(self):
        for hub in (True, False):
            with self.subTest(case_hub=hub):
                result = await self.run_statement(hub=hub)
                self.search.assert_called_once()
                self.prepare.assert_not_awaited()
                self.answer.assert_awaited_once()
                self.assertEqual(result['combined_sources'], ['knowledge', 'files'])
                self.assertEqual(result['source_breakdown']['knowledge'], 0)
                self.assertEqual(result['cited_sources'][0]['source'], '来函/甲公司情况说明二.pdf')
                messages = self.answer.await_args.args[1]
                self.assertNotIn('一般法规', messages[1]['content'])
                self.assertIn('证明目的', messages[0]['content'])
                self.assertTrue(any('知识库' in t and '筛选' in t for t in result['research_trace']))

    async def test_selected_article_retained_and_tight_budget_protects_target_span(self):
        result = await self.run_statement(scope={'type': 'article', 'id': 17}, budget=9000)
        self.assertEqual(self.search.call_args.kwargs['article_ids'], [17])
        self.assertEqual(result['source_breakdown']['knowledge'], 1)
        self.assertEqual(result['cited_sources'][0]['source'], '来函/甲公司情况说明二.pdf')
        self.assertTrue(any('未纳入' in note for note in result['warnings']))

    async def test_index_alone_cannot_substantiate_the_speakers_position(self):
        result = await self.run_statement(rows=[('原告证据清单.pdf', '证明目的：甲公司同意本月交付。')])
        self.assertTrue(any('证据清单' in w and '原文' in w for w in result['warnings']))
        self.assertIn('证明目的', result['cited_sources'][0]['source_note'])

    async def test_uncited_original_is_a_separate_location_hint_not_a_fabricated_citation(self):
        result = await self.run_statement(rows=[('答辩状.pdf', '甲公司确认收到材料。'),
                                                ('情况说明.pdf', '交付时间为周一。')],
                                          reply='只看到收件表述【依据2】。')
        self.assertEqual([r['title'] for r in result['cited_sources']], ['答辩状.pdf'])
        self.assertTrue(any('情况说明.pdf' in n and '第 2 页' in n and '未被回答引用' in n
                            for n in result['warnings']))

    async def test_original_denial_preserved_and_indirect_rebuttal_not_treated_as_self_statement(self):
        rows = [('乙公司质证意见.pdf', '不同意甲公司关于装修保证金的主张。'),
                ('甲公司答复.pdf', '甲公司负责装修项目。' * 45),
                ('情况说明.pdf', '有关装修管理费无需另缴。')]
        question = '甲公司就装修保证金怎么说的？'
        result = await self.run_statement(question=question, rows=rows)
        self.assertEqual(result['cited_sources'][0]['title'], '情况说明.pdf')
        self.assertTrue(any('不能混同' in note for note in result['warnings']))
        denial = '甲公司明确不同意另缴装修保证金。'
        rows.append(('复函.pdf', '前文' * 300 + denial))
        result = await self.run_statement(question=question, rows=rows)
        self.assertIn(denial, result['cited_sources'][0]['quote'])
        self.assertNotIn('不能混同', ''.join(result['warnings']))

    async def test_false_attribution_is_withdrawn_in_both_routes_without_another_model_call(self):
        from backend.case_files import _audit_folder_answer
        question = '甲公司就装修保证金怎么说的？'
        for title, text, reason in (
            ('甲公司复函.pdf', '乙公司陈述：装修保证金于下月退还。', '发言人'),
            ('对方质证意见.pdf', '乙公司不同意甲公司关于装修保证金的主张。', '反驳'),
            ('来函.pdf', '致甲公司：装修保证金经核实后另行答复。', '收函'),
            ('答辩状.pdf', '据甲公司答复，装修保证金已退还。', '转述'),
            ('庭审笔录.pdf', '甲公司明确不同意退还装修保证金。', '不同意'),
            ('询问笔录.pdf', '甲公司：我方不同意退还装修保证金。', '不同意'),
            ('谈话记录.pdf', '甲公司：我这里只说明已收到书面通知。\n乙公司：同意退还装修保证金。', '多名发言人'),
            ('情况说明.pdf', '有关装修保证金事宜，我司另行通知。\n落款：乙公司', '出具人'),
            ('证据清单.pdf', '证明目的：甲公司承诺退还装修保证金。', '证明目的'),
        ):
            with self.subTest(title=title):
                claim = '甲公司承诺退还装修保证金'
                result = await self.run_statement(question=question, rows=[(title, text)], reply=claim+'【依据1】。')
                self.answer.assert_awaited_once()
                self.prepare.assert_not_awaited()
                self.assertNotIn(claim, result['answer'])
                self.assertIn(reason, result['answer'])
                self.assertIn('【依据1】', result['answer'])
                self.assertEqual(result['cited_sources'][0]['quote'], text)
                self.assertTrue(any('已撤回' in warning for warning in result['warnings']))
                row = dict(chunk_text=text, display_name=title, relative_path=title,
                           chunk_index=0, locator='第 2 页', vision=True)
                clean, warnings = _audit_folder_answer(claim+'。 [FILE:1]', [row], question)
                self.assertNotIn(claim, clean)
                self.assertIn(reason, clean)
                self.assertIn('[FILE:1]', clean)
                self.assertTrue(any('已撤回' in warning for warning in warnings))

    async def test_procedural_roles_are_not_aliases_of_the_opposing_party(self):
        for speaker, other in [('申请人', '被申请人'), ('被上诉人', '上诉人'), ('甲研究所', '乙事务所')]:
            with self.subTest(speaker=speaker):
                claim = speaker + '同意延期交付'
                result = await self.run_statement(question=speaker + '关于交付时间怎么说的？',
                                                  rows=[('笔录.pdf', other + '：同意延期交付。')],
                                                  reply=claim + '【依据1】。')
                self.assertNotIn(claim, result['answer'])
                self.assertIn('发言人', result['answer'])

    async def test_mixed_sources_keep_original_numbering_until_audit_and_do_not_assign_other_turns(self):
        rows = [('答复.pdf', '甲公司确认交付时间为周一。'), ('异议.pdf', '不同意甲公司关于交付时间的主张。')]
        wrong = '甲公司明确表示交付时间为周二'
        reply = '- **' + wrong + '**【依据2】。\n\n另见周一的安排【依据1】。'
        result = await self.run_statement(rows=rows, reply=reply)
        self.assertNotIn(wrong, result['answer'])
        self.assertIn('【依据1】。\n\n另见周一的安排【依据2】。', result['answer'])
        self.assertEqual([i['title'] for i in result['cited_sources']], ['异议.pdf', '答复.pdf'])
        law = await self.run_statement(rows=rows[:1], scope={'type': 'article', 'id':17}, reply=wrong+'【依据2】。')
        self.assertNotIn(wrong, law['answer'])
        self.assertEqual(law['cited_sources'][0]['source_type'], 'article')
        no_cite = await self.run_statement(rows=rows[1:], reply=wrong+'。')
        self.assertNotIn(wrong, no_cite['answer'])
        self.assertNotIn('【依据', no_cite['answer'])
        self.assertEqual(no_cite['cited_sources'][0]['citation_status'], 'candidate')

    async def test_verified_or_qualified_statement_and_ambiguous_evidence_survive(self):
        question = '甲公司就装修保证金怎么说的？'
        for source, reply in (
            ('甲公司明确不同意退还装修保证金。', '甲公司明确不同意退还装修保证金【依据1】。'),
            ('甲公司不同意退还装修保证金，但后来改为同意。', '甲公司同意退还装修保证金【依据1】。'),
            ('乙公司称甲公司同意退款。', '据乙公司转述，甲公司曾表示同意退款【依据1】。'),
            ('乙公司：我方同意退还装修保证金。', '不能认定甲公司同意退还装修保证金【依据1】。'),
            ('乙公司：尚待核实。甲公司：我方同意退还装修保证金。', '甲公司同意退还装修保证金【依据1】。'),
            ('甲公司不同意支付装修保证金。', '甲公司确认退还装修保证金【依据1】。'),
        ):
            with self.subTest(reply=reply, source=source):
                result = await self.run_statement(question=question, rows=[('笔录.pdf', source)], reply=reply)
                self.assertEqual(result['answer'], reply)
        reply = '甲公司承诺周一交付【依据1】【依据2】。'
        result = await self.run_statement(rows=[('答复.pdf', '甲公司承诺周一交付。'),
                                                ('证据清单.pdf', '证明目的：承诺交付。')], reply=reply)
        self.assertEqual(result['answer'], reply)

    def test_direct_route_withdrawal_preserves_citation_and_drops_unverified_reasoning(self):
        from tests.test_case_folder_agent import FolderAsk
        fixture = FolderAsk()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        name = '庭审笔录.txt'
        (fixture.root / name).write_text('乙公司：我方同意退还装修保证金。', encoding='utf-8')
        fixture.call.return_value = ('甲公司同意退还装修保证金[FILE:1]。', '归属错误的推断', 'deepseek-flash')
        for paths in (['__CASE_ROOT__'], [name]):
            with self.subTest(paths=paths):
                fixture.call.reset_mock()
                result = fixture.ask(question='甲公司就装修保证金怎么说的？', paths=json.dumps(paths))
                fixture.call.assert_awaited_once()
                self.assertNotIn('甲公司同意', result['answer'])
                self.assertIn('[FILE:1]', result['answer'])
                self.assertEqual(result['cited_sources'][0]['source'], name)
                self.assertFalse(result['reasoning'])

    async def test_explicit_rule_research_keeps_existing_outline_and_evidence(self):
        result = await self.run_statement(question=self.question + '并结合知识库分析相关法律依据。')
        self.prepare.assert_awaited_once()
        self.assertEqual(result['source_breakdown']['knowledge'], 1)
        self.assertIn('一般法规', self.answer.await_args.args[1][1]['content'])


class AnswerFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_cited_original_controls_each_fact_before_renumbering(self):
        from backend import case_files
        clerk = '通知书落款日期为2024年3月1日。'
        contract = '合同约定甲应支付货款。'
        rows = [dict(display_name=name, relative_path=name, chunk_index=0, locator='原文', chunk_text=body)
                for name, body in [('A.txt', contract), ('B-已送达.txt', clerk), ('C.txt', '甲已支付货款。')]]
        reply = ('- **通知书已于2024年3月1日送达**。【依据2】\r\n'
                 '甲已支付货款【依据1】。甲已支付货款【依据3】。合同约定甲应支付货款【依据1】。')
        call = AsyncMock(return_value=(reply, '含错误推断', 'fixture'))
        with patch.object(case_files, 'collect_ai_file_rows', AsyncMock(return_value=(rows, [], []))):
            result = await ask_combined.answer_combined(
                '核对通知书送达和付款情况', 'fixture', {'files'}, get_db=_Connection, call_ai=call,
                parse_file=None, file_scope={'case_id': 9, 'paths': [r['relative_path'] for r in rows]},
                search_articles=Mock(), load_fada_items=Mock(), national_law_context=None)
        call.assert_awaited_once()
        self.assertFalse(result['reasoning'])
        self.assertEqual(result['answer'].count('待核实'), 2)
        self.assertTrue(result['answer'].startswith('- 待核实'))
        self.assertIn('【依据1】\r\n待核实', result['answer'])
        self.assertIn('【依据2】。甲已支付货款【依据3】。合同约定甲应支付货款【依据2】。', result['answer'])
        self.assertEqual([s['quote'] for s in result['cited_sources']], [clerk, contract, rows[2]['chunk_text']])

    def test_one_passage_can_contain_both_promised_and_paid_amounts(self):
        from backend.case_files import _audit_folder_answer
        body = '合同约定甲方应支付货款100万元。银行流水显示甲方已支付货款10万元。'
        answer = '甲方已支付货款100万元【依据1】。甲方实际支付货款10万元【依据1】。'
        warnings = []
        checked = ask_combined.guard_file_answer(answer, [dict(kind='files', file_span=body)], warnings)
        self.assertTrue(warnings)
        self.assertTrue(checked.startswith('待核实'))
        self.assertTrue(checked.endswith('【依据1】。甲方实际支付货款10万元【依据1】。'))
        local = dict(chunk_index=0, locator='原文', chunk_text=body)
        self.assertEqual(_audit_folder_answer(answer.replace('【依据1】', '[FILE:1]'), [local]),
                         (checked.replace('【依据1】', '[FILE:1]'), warnings))

    def test_no_file_fact_withdrawal_for_mixed_ambiguous_or_nonliteral_material(self):
        from backend.case_files import _audit_folder_answer
        item = dict(kind='files', file_span='合同约定甲应支付货款。')
        claim = '甲已支付货款【依据1】'
        for message, source in (
            (claim + '【依据2】。', item), (claim + '，另有相反证据。', item),
            (claim + '？', item), ('无法确认' + claim, item),
            ('~~~\n' + claim + '\n~~~', item), ('| 付款 | ' + claim + ' |', item),
            (claim, dict(item, vision=True)), (claim, dict(item, ocr=True)),
            (claim, dict(item, derived=True)), (claim, dict(item, kind='knowledge')),
            (claim, dict(item, file_span=item['file_span'] + '甲已支付货款。')),
        ):
            with self.subTest(message=message, source=source):
                warnings = []
                clean = ask_combined.guard_file_answer(message, [source, {'kind': 'publicweb'}], warnings)
                self.assertEqual((clean, warnings), (message, []))
        row = dict(chunk_index=0, locator='原文', chunk_text=item['file_span'])
        mixed = '甲已支付货款。[FILE:1][WEB:2]'
        self.assertEqual(_audit_folder_answer(mixed, [row]), (mixed, []))

    async def test_word_citations_focus_on_the_claim_even_beyond_the_saved_prefix(self):
        from backend import case_files
        field = '11. 标的总额\t85,600元'
        fees = '9. 是否主张诉讼费用\t是\n否□'
        price = '1. 成交价款\t85,600元'
        text = '\n\n'.join([price, '其他选项□ ' * 75, fees, field])
        self.assertTrue(400 < text.index(field) < 800)
        row = dict(display_name='要素式文书.docx', relative_path='材料/要素式文书.docx',
                   chunk_index=0, locator='提取文本片段 1', chunk_text=text)
        claim = '标的总额为85600元【依据2】【依据1】。\n“是否主张诉讼费用”栏勾选是【依据2】。'
        call = AsyncMock(return_value=(claim, '', 'fixture'))
        other = dict(row, display_name='另件.docx', relative_path='另件.docx',
                     chunk_text='其他材料中的标的总额为999元。')
        with patch.object(case_files, 'collect_ai_file_rows', AsyncMock(return_value=([other, row], [], []))):
            result = await ask_combined.answer_combined(
                '共主张多少金额？', 'fixture', {'files'}, get_db=_Connection, call_ai=call,
                parse_file=None, file_scope={'case_id': 9, 'paths': ['另件.docx', '材料/要素式文书.docx']},
                search_articles=Mock(), load_fada_items=Mock(), national_law_context=None)
        self.assertEqual(call.await_count, 1)
        self.assertIn(field, call.await_args.args[1][1]['content'])
        first, second = result['cited_sources']
        self.assertEqual(first['quote'], field)
        self.assertEqual(first['word_quotes'], [fees])
        self.assertEqual(first['citation_span_version'], 2)
        self.assertNotIn('file_span', first)
        self.assertNotIn('85600', second['quote'])
        self.assertEqual(second['citation_span_version'], 1)
        self.assertIn('【依据1】【依据2】', result['answer'])
        standalone = case_files._file_citation_cards('标的总额为85600元[FILE:2]', [other, row],
                                                     source_type='local_file', case_id=9)
        self.assertEqual([(c['id'], c['quote']) for c in standalone], [('file-2', field)])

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

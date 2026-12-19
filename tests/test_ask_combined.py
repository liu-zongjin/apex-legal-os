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
    ledger = '|序号|主体与事项|时点与条件|取数依据|算式与结果|\n|---|---|---|---|---|\n'

    def audit_ledger(self, rows, quote, question=''):
        from backend.ask_calculation_review import trace_calculations
        card = dict(id='file-1', source_type='local_attachment', quote=quote)
        return trace_calculations(self.ledger + rows, [card], question)

    def test_linked_balances_check_shared_payer_once(self):
        quote = '甲社欠乙社货款900元，乙社欠丙社运输款180元。丙社每收到一笔，同时冲减两项债务。'
        balances = '|1|货款余额|六月末|[FILE:1]|900元|\n|2|运输款余额|六月末|[FILE:1]|180元|\n'
        first = '甲社→丙社|拟付|第2行|180元|'
        rest = '甲社→乙社|其余款项|第1行|900元|'
        for a, b in ((first, rest), (rest, first)):
            gap = self.audit_ledger(balances + f'|3|{a}\n|4|{b}', quote)[1]
            self.assertIn('合计拟付1080元', gap)
            self.assertIn('180元是否也应冲减', gap)
        rows = balances + f'|3|{first}\n|4|{rest}'
        for source in (quote.split('。')[0], quote + '抵扣额度已满。', quote + '甲社欠丙社另一债务。',
                       quote.replace('同时', '不同时'), quote.replace('丙社每', '丙社主张每')):
            self.assertFalse(self.audit_ledger(rows, source)[1], source)
        for example in (rows.replace('第1行|900元', '第1、3行|900-180=720元'),
                        rows.replace('拟付', '第一期').replace('其余款项', '第二期其余款项'),
                        rows.replace('甲社→乙社', '丁社→乙社'), rows.replace('拟付', '假设')):
            self.assertFalse(self.audit_ledger(example, quote)[1], example)

    def test_unverified_literals_are_not_reusable_results(self):
        rows = '|1|入账|期初|[FILE:1]|{}|\n|2|结余|期末|第1行|900-0=900元|'
        for unsupported in ('900元', '900元；900-0=900元'):
            trace, gap = self.audit_ledger(rows.format(unsupported), '入账100元。')
            self.assertIn('900元', gap)
            self.assertIn('2行仍有金额未能独立核实', trace)
        trace, gap = self.audit_ledger(rows.format('900元；900-0=900元'), '入账900元。')
        self.assertNotIn('未能独立核实', trace)
        self.assertFalse(gap)
        row = '|1|假设收入|第二期|[FILE:1]|900-0=900元|'
        for question in ('主张收入900元。', '假设第一期收入900元。'):
            self.assertIn('900元', self.audit_ledger(row, '已知收入100元。', question)[1])
        self.assertFalse(self.audit_ledger(row, '已知收入100元。', '假设第二期收入900元。')[1])
        for value in ('900元', '第1行900元'):
            pair = '|1|支出|早班|[FILE:1]|100元|\n|2|复核|早班|第1行|' + value + '|'
            self.assertIn('900元', self.audit_ledger(pair, '早班支出100元。')[1])
        for value in ('2万元', '20000元', '20千元'):
            pair = '|1|支出|早班|[FILE:1]|2万元|\n|2|复核|早班|第1行|第1行' + value + '|'
            self.assertFalse(self.audit_ledger(pair, '早班支出2万元。')[1])
        trace, gap = self.audit_ledger(rows.format('100×9=900元'), '单价100元。')
        self.assertIn('2行仍有金额未能独立核实', trace)
        self.assertFalse(gap)

    def test_missing_receipts_are_not_proof_of_zero(self):
        row = '|1|收款|未见银行流水|[FILE:1]|应收100元，实收0元|'
        self.assertIn('已证实未收付', self.audit_ledger(row, '应收100元。')[1])
        self.assertFalse(self.audit_ledger(row, '双方确认实收0元。')[1])
        for result in ('实收不明', '假设实收0元', '暂按实收0元', '实收100元'):
            self.assertFalse(self.audit_ledger(row.replace('实收0元', result), '应收100元。')[1])

    def test_unverified_files_cannot_become_native_when_converted_to_cards(self):
        from backend.ask_calculation_review import performance_gap, trace_calculations
        from backend.case_files import _file_citation_cards
        for flag in (dict(ocr=True), dict(vision=True), dict(chunk_index=-1), dict(unverified_text=True),
                     dict(derived=True), dict(locator='文件名：报价100元')):
            row = dict(display_name='价目表', relative_path='价目表.txt', locator='第一段', chunk_text='100元。')
            row.update(flag)
            single, = _file_citation_cards('[FILE:1]', [row], source_type='local_attachment')
            combined = ask_combined.citation_payload(dict(row, kind='files', excerpt=row['chunk_text']), 1)
            for card, marker in ((single, '[FILE:1]'), (combined, '【依据1】')):
                self.assertEqual(card['quote'], '100元。')
                self.assertTrue(card['unverified_text'])
                table = self.ledger + f'|1|费用|交付日|{marker}|100元|'
                self.assertEqual(trace_calculations(table, [card], ''), ('', ''))
                self.assertFalse(performance_gap('工程已交付', [card]))

    def test_ledger_coverage_includes_malformed_tail_and_skips_code(self):
        from backend.ask_calculation_review import align_calculation_tables
        row = '|1|支出|期初|[FILE:1]|10元|\n'
        for index in (1, 2):
            rows = row + row.replace('|1|', '|2|') + row.replace('|1|', '|3|')
            trace, gap = self.audit_ledger(rows.replace(f'|{index}|支出|', f'|{index}|'), '支出10元。')
            self.assertIn(f'{index-1}/3', trace)
            self.assertIn(f'第{index}行起', gap)
        bad = self.ledger.replace('---|---|---|---|---', '---|---|---') + row
        mixed = '~~~\n' + bad + '~~~\n'
        self.assertEqual(align_calculation_tables(mixed + bad), mixed + self.ledger + row)

    def test_whole_formulas_respect_lists_comments_and_number_grouping(self):
        from backend.ask_calculation_review import sum_mismatch
        for text in ('12，500+250=12750元', 'A1+B2+30=90元', '2×单价50+10=110元', '3××2+1=0元'):
            self.assertFalse(sum_mismatch(text), text)
        for text, expected in (('- 500+200=790元', '700'), ('20+30=40元（含税）', '50'),
                               ('12，500+250=12500元', '12750')):
            self.assertIn(expected, sum_mismatch(text))

    def test_total_requires_a_complete_column_without_subtotals(self):
        from backend.ask_calculation_review import table_mismatch
        table = ('|门店|应付金额|\n|---|---|\n|南区|甲方70元；乙方80元|\n'
                 '|北区|甲方100元；乙方60元|\n|合计|300元|')
        self.assertIn('310元', table_mismatch(table))
        for example in (table.replace('300元', '310元'), table.replace('北区', '小计'),
                        table.replace('甲方100元', '待核100元'), table.replace('乙方80元', '—'),
                        table.replace('应付金额', '累计应付金额'), table.replace('甲方70元', '甲方-70元')):
            self.assertFalse(table_mismatch(example), example)

    def test_trace_is_scoped_to_the_cited_inputs_and_prior_results(self):
        from backend.ask_calculation_review import trace_calculations
        cards = [dict(id='file-1', source_type='local_attachment', quote='合同编号XY-38。第一期应收0.6万元，扣减400元。'),
                 dict(citation_index=2, source_type='article', quote='合同编号XY-38。第一期到账1,300、300元。'),
                 dict(id='file-3', source_type='local_attachment', quote='合同编号XY-39。第二期应收6000元，扣减400元。')]
        head = '|序号|主体与事项|时点与条件|取数依据|算式与结果|\n|---|---|---|---|---|\n'
        rows = ('|1|合同编号XY-38|第一期|[FILE:1]|6000-400=5600元|\n'
                '|2|收款人|第一期|【依据2】|1300+300=1600元|\n'
                '|3|尾款|本月|第1、2行|5600-1600=4000元|\n')
        def check(body, sources=cards):
            return trace_calculations(head + body, sources, '')
        trace, gap = check(rows)
        self.assertIn('3/3', trace)
        self.assertIn('3个加减式', trace)
        self.assertFalse(gap)
        self.assertIn('期次', check(rows.replace('FILE:1', 'FILE:3'))[1])
        second = '|2|合同编号XY-39|第二期|第1行|5600-0=5600元|'
        self.assertIn('期次', check(rows.splitlines()[0] + '\n' + second)[1])
        self.assertFalse(check(rows.replace('【依据2】', '依据2'))[1])
        named = rows.replace('[FILE:1]', '《附件明细.txt》[FILE:1]')
        files = [dict(cards[0], title='合同.txt'), dict(cards[2], title='附件明细.txt')]
        for text in (named, named.replace('《附件明细.txt》', '附件明细，'),
                     named.replace('《附件明细.txt》', '附件明细，“首笔扣减金额已确认。”')):
            self.assertIn('文件名对应[FILE:3]', trace_calculations(head + text, cards, '', files)[1])
        duplicate = dict(files[1], id='file-4')
        self.assertFalse(trace_calculations(head + named, cards, '', [*files, duplicate])[1])
        self.assertFalse(check(named, [dict(cards[0], title='附件明细.txt'), *cards[1:]])[1])
        partial, warning = check(rows.replace('第1、2行', '【依据2】').replace('5600-1600=4000', '5600-300=5300'))
        self.assertIn('同额见序号1', partial)
        self.assertFalse(warning)
        self.assertIn('300元', check(rows.replace('【依据2】', '[FILE:1]'))[1])
        self.assertIn('1600元', check(rows.replace('1、2', '1'))[1])
        linked = rows.replace('5600-1600', '第1行5600-第2行1600')
        self.assertFalse(check(linked)[1])
        swapped = rows.replace('5600-1600=4000', '第1行1600+第2行5600=7200')
        trace, warning = check(swapped + '|4|尾款|期末|第3行|7200-0=7200元|')
        self.assertIn('核对归属', warning)
        self.assertIn('2行仍有金额未能独立核实', trace)
        from backend.ask_calculation_review import sum_mismatch
        self.assertIn('4000', sum_mismatch(head + linked.replace('4000元', '4100元')))
        self.assertFalse(sum_mismatch(head + linked))
        for bad in ('第3行', '第1至4行', '第2至1行', '【依据5】', '—'):
            self.assertIn('前序行', check(rows.replace('第1、2行', bad))[1])
        self.assertIn('前序行', check(rows, [dict(cards[0], ocr=True), *cards[1:]])[1])
        self.assertFalse(check(rows + '\n' + head + '|1|另一方案|本月|上表第3行|4000+0=4000元|')[1])
        self.assertIn('前序行', check(rows + '\n' + head + '|1|另一方案|本月|第3行|4000+0=4000元|')[1])
        self.assertEqual(check(rows, [dict(cards[0], vision=True)]), ('', ''))
        self.assertEqual(check(rows + 'a'*12000), ('', ''))
        self.assertEqual(trace_calculations('~~~python\n' + head + rows + '~~~', cards, ''), ('', ''))

    def test_trace_checks_substitutions_and_table_equations_without_guessing_units(self):
        from backend.ask_calculation_review import trace_calculations, table_mismatch
        card = dict(id='file-1', source_type='local_attachment', quote='收款610元，扣减80元，再退200元。')
        table = ('|序号|主体与事项|时点与条件|取数依据|算式与结果|\n|---|---|---|---|---|\n'
                 '|1|承租方|期末|[FILE:1]|610−80＝530元；530-200=330元|\n'
                 '|2|核定|上限|第1行|{}|')
        for case in ('（530−200）×2＝330×2＝660元', '330≤660', '1/0=4', '3万+4=7', '330=330', '330元<290件'):
            self.assertFalse(trace_calculations(table.format(case), [card], '')[1])
        for case in ('（530−200）×2＝300×2＝600元', '330＜290，不适用', '330>=400', '330元＜290元', '(110-12+15)×3=344件'):
            self.assertIn('不成立', trace_calculations(table.format(case), [card], '')[1])
        short = '|项目|算式|金额（元）|\n|---|---|---|\n|计费|530＋20|580|'
        self.assertIn('550', table_mismatch(short))
        self.assertFalse(table_mismatch(short.replace('元', '万元')))
        self.assertFalse(table_mismatch(short.replace('算式', '批次编号')))
        pending = table.format('330+100=430元（实收）').replace('上限', '银行未到账')
        self.assertIn('计入条件', trace_calculations(pending, [card], '')[1])
        self.assertNotIn('计入条件', trace_calculations(pending.replace('未到账', '已到账'), [card], '')[1])

    def test_decimal_sums_are_bounded_and_do_not_evaluate_partial_expressions(self):
        from backend.ask_calculation_review import sum_mismatch
        self.assertIn('1930.3', sum_mismatch('合计：2,018.5 − 100 ＋ 11.80 ＝ **1,903元**，尚待核对。'))
        for text in ('0.1＋0.2＝0.30', '2**3-1=7', '2×4+3=11', '10,00-2=8', '5+5=0.001万元',
                     '5+5=1e1', '8元 - 5万元 = 3元', '~~~python\n4-2=3\n~~~', 'a'*12000 + '1+1=3'):
            self.assertFalse(sum_mismatch(text))

    def test_calculations_use_whole_expressions_and_explicit_units(self):
        from backend.ask_calculation_review import sum_mismatch
        self.assertIn('213.75', sum_mismatch('减收金额：1,900 × 11.25% ＝ **231.75元**'))
        self.assertIn('840', sum_mismatch('合计：500元 + 370元 - 30元 = 860元'))
        self.assertIn('130', sum_mismatch('合计：70＋3×20=120元。'))
        self.assertIn('324', sum_mismatch('净支出 ＝ 500 − 100 − 76 ＝ **400 元**。'))
        for value in ('3÷2×4=8', '2×3%=0.06','90×3.333%=3.00元', '折价：6万+3元=9元',
                      '甲组3×60＋乙组4×30＝300元',
                      '12 × 4 = 48万元', '1+3=4%', '合计：5-3=2', '2**3-1=7',
                      '总价 = 18 + 40 = 58 元', '15 = 4 + 8 = 16', '比例 >= 8 + 4 = 11'):
            self.assertFalse(sum_mismatch(value), value)

    def test_partial_performance_between_alternative_due_dates_is_advisory(self):
        from backend.ask_calculation_review import timing_gap
        question = '付款时间是否符合约定？'
        text = '6月18日到账700元。若完成备案，截止日为6月15日，否则付款期限为6月21日。余额100元另核。'
        self.assertIn('到账的款项', timing_gap(question, text))
        for other in (text+'后一情形中已收部分提前三日。', text.replace('18日','28日'),
                      text.replace('18日','17日出具，18日'), text+'6月19日入账80元。'):
            self.assertFalse(timing_gap(question, other))
        self.assertFalse(timing_gap('还有多少尾款？', text))

    def test_table_directions_require_counterparties_and_matching_units(self):
        from backend.ask_calculation_review import table_mismatch
        table = ('| 当事人 | 项目 | 金额 |\n| --- | --- | --- |\n'
                 '| 月影社（买方） | 应付价款 | 3,920元 |\n'
                 '| 远帆商行（卖方） | 应付价款 | 3920.00元 |')
        self.assertIn('应付', table_mismatch(table))
        for text in (table.replace('卖方','买方'),table.replace('3920.00元','3920.00万元'),
                     table.replace('应付','应收',1),table.replace('价款','押金',1),
                     '~~~python\n'+table+'\n~~~'):
            self.assertFalse(table_mismatch(text))

    def test_balance_tables_keep_period_and_scenario_separate(self):
        from backend.ask_calculation_review import table_mismatch
        first = '| 项目 | 3月末结余 |\n| --- | --- |\n| 检测费 | 360元 |\n'
        second = first.replace('360','340')
        self.assertIn('结余', table_mismatch(first+'\n'+second))
        for other in (first, second.replace('3月末','4月末'), second.replace('检测费','维修费'),
                      '## 如果另扣滞纳金\n'+second):
            self.assertFalse(table_mismatch(first+'\n'+other))
        distinct = ('| 主体 | 合同号 | 期末余额 |\n|---|---|---|\n'
                    '| 青衫社 | C11 | 520元 |\n| 青衫社 | C12 | 280元 |')
        self.assertFalse(table_mismatch(distinct))
        self.assertTrue(table_mismatch(distinct.replace('C12', 'C11')))
        scenarios = ('| 主体 | 假设 | 项目 | 金额 |\n|---|---|---|---|\n'
                     '| 买方 | 一 | 应付违约金 | 590元 |\n| 卖方 | 二 | 应付违约金 | 590元 |')
        self.assertFalse(table_mismatch(scenarios))

    def test_calculation_guidance_follows_question_not_document_contents(self):
        from backend import ai_citation_reviews, case_files
        multi = '按照上传的本季度交易记录逐月核算实收余额和预计收款，分析金额差异并说明各项理由和依据。'
        self.assertIn('取数依据', ai_citation_reviews.calculation_instruction(multi))
        self.assertIn('取数依据', ai_citation_reviews.calculation_instruction('只写本期，用表格列明。'+multi))
        for text in ('账上余额多少？', multi+'只给结论。', multi+'不要表格。', multi+'无需使用表格。'):
            self.assertNotIn('取数依据', ai_citation_reviews.calculation_instruction(text))
        early = ai_citation_reviews.calculation_instruction('制作 Word，先给结论，核算各人余额。')
        self.assertIn('## 核算结论', early)
        self.assertNotIn('## 核算结论', ai_citation_reviews.calculation_instruction('核算各人余额'))
        row = dict(relative_path='凭据.txt', display_name='凭据', locator='正文', chunk_text='货物数量待核，登记期限见附件。')
        item = dict(kind='files', block=row['chunk_text'])
        for question in ('核算货物损耗的金额', '到货相差几天？', '谁负责登记？'):
            guidance = ai_citation_reviews.calculation_instruction(question)
            self.assertEqual(bool(guidance), '登记' not in question)
            for messages in (case_files._file_question_messages(question, [row], [row], False, ''),
                             ask_combined.build_messages(question, [item])):
                text = messages[1]['content']
                self.assertEqual(text.count(question), 1)
                self.assertEqual(text.count(row['chunk_text']), 1)
                if guidance:
                    self.assertEqual(text.count(guidance), 1)
                    self.assertGreater(text.index(guidance), text.index(question))
                else:
                    self.assertNotIn(ai_citation_reviews.calculation_instruction(row['chunk_text']), text)

    def test_ruling_comparison_requests_separate_attribution_outside_evidence(self):
        from backend.case_files import _file_question_messages
        items = [dict(kind='files', block='一审判决第二项为给付新增工程款。'),
                 dict(kind='files', block='本院判决撤销原判第二项。')]
        system, user = ask_combined.build_messages('终审撤销了哪一项？', items)
        self.assertIn('同时标注', system['content'])
        self.assertNotIn('同时标注', user['content'])
        for n, item in enumerate(items, 1):
            self.assertIn(f"【依据{n}｜所选文件】\n{item['block']}", user['content'])
        row = dict(relative_path='文书.txt', display_name='文书', locator='原文', chunk_text=items[0]['block'])
        direct, evidence = _file_question_messages('本审采纳该意见了吗？', [row], [row], False, '')
        self.assertIn('同时标注', direct['content'])
        self.assertNotIn('同时标注', evidence['content'])
        self.assertIn(row['chunk_text'], evidence['content'])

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

    def test_prose_references_follow_explicit_citations_without_cascading(self):
        answer = ('合同条款【依据1】。依据3记载实收金额【依据3】。\n'
                  '依据2为初稿【依据2】。依据3的金额与依据2所载数额不同【依据2】【依据3】。')
        clean, cited, matched = ask_combined.map_citations(answer, self.items)
        self.assertTrue(matched)
        self.assertEqual(cited, self.items)
        self.assertEqual(clean, answer)

    def test_prose_reference_preserves_unrelated_numbers_literals_and_uncited_sources(self):
        untouched = ('依据2载明的说法未核实。依据3条、依据3月的通知、依据3.5万元、依据2026年协议。\n'
                     '原文“依据3记载”或「依据3的金额」，示例 `依据3显示`。\n'
                     '> 依据3记载旧值。\n```python\nprint("依据3的数额")\n```\n')
        self.assertEqual(ask_combined.map_citations(untouched, self.items), (untouched, [], False))
        answer = untouched + '依据3确认到账【依据3】。'
        self.assertEqual(ask_combined.map_citations(answer, self.items),
                         (untouched + '依据1确认到账【依据1】。', [self.items[2]], True))

    def test_reference_ranges_preserve_source_order(self):
        answer = '材料【依据1】至【依据3】，其中【依据2】记录签收时间。'
        self.assertEqual(ask_combined.map_citations(answer, self.items), (answer, self.items, True))
        text = '依据3《公告》【依据3】。依据1要求核对【依据1】（依据1、依据3）。'
        clean, cited, _ = ask_combined.map_citations(text, self.items)
        self.assertEqual(clean, '依据2《公告》【依据2】。依据1要求核对【依据1】（依据1、依据2）。')
        self.assertEqual(cited, [self.items[0], self.items[2]])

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


class RulingCitationsTests(unittest.IsolatedAsyncioTestCase):
    trial = ('一审民事判决书\n一审判决第二项为松杉公司向青禾公司支付乙合同第三期工程款余额26万元，'
             '第三项为支付设备费6万元。')
    appeal = ('二审民事判决书\n上诉人松杉公司请求撤销原判。被上诉人青禾公司请求维持原判。'
              '本院判决，维持原判第二项即给付乙合同第三期工程款余额26万元，撤销原判第三项。')
    claim = '二审维持原判第二项，即松杉公司向青禾公司支付乙合同第三期工程款余额26万元'

    def row(self, path, text, **kwargs):
        return dict(display_name=path, relative_path=path, chunk_index=0, locator='片段', chunk_text=text, **kwargs)

    async def test_payment_direction_is_supported_at_the_clause_before_renumbering(self):
        from backend import case_files
        rows = [self.row('01.txt', self.trial), self.row('02.txt', '仅为其他资料。'),
                self.row('03.txt', self.appeal)]
        summary = '终审保留的工程款余额为26万元，给付方为松杉公司，受领方为青禾公司'
        answer = (self.claim + '；撤销原判第三项【依据3】。\n' + summary + '。【依据3】\n'
                  '一审第三项为支付设备费6万元【依据1】。')
        call = AsyncMock(return_value=(answer, '原推理', 'fixture'))
        with patch.object(case_files, 'collect_ai_file_rows', AsyncMock(return_value=(rows, [], []))):
            result = await ask_combined.answer_combined(
                '比较一二审付给谁', 'fixture', {'files'}, get_db=_Connection, call_ai=call,
                parse_file=None, file_scope={'case_id': 9, 'paths': [r['relative_path'] for r in rows]},
                search_articles=Mock(), load_fada_items=Mock(), national_law_context=None)
        call.assert_awaited_once()
        self.assertEqual(result['answer'], self.claim + '【依据1】【依据2】；撤销原判第三项【依据1】。\n'
                         + summary + '。【依据1】【依据2】\n一审第三项为支付设备费6万元【依据2】。')
        self.assertEqual([c['quote'] for c in result['cited_sources']], [self.appeal, self.trial])
        self.assertFalse(result['reasoning'])

    def test_direct_sparse_numbers_and_late_original_remain_locatable(self):
        from backend.case_files import _audit_folder_answer, _file_citation_cards
        rows = [self.row('上级.txt', self.appeal), self.row('清单.txt', '材料目录'),
                self.row('原审.txt', '其他事实。'*160 + '一审判决第一项为松杉公司向青禾公司支付违约金126万元。'
                         + '一审判决第四项为松杉公司向青禾公司支付违约金26万元。' + self.trial)]
        question = '二审维持哪一项？'
        checked, warnings = _audit_folder_answer(self.claim + '。[FILE:1]', rows, question)
        self.assertEqual(checked, self.claim + '。[FILE:1][FILE:3]')
        self.assertTrue(any('补引' in w for w in warnings))
        self.assertEqual(_audit_folder_answer(checked, rows, question), (checked, []))
        cards = _file_citation_cards(checked, rows, source_type='local_file', case_id=9)
        self.assertEqual([c['id'] for c in cards], ['file-1', 'file-3'])
        self.assertIn('松杉公司向青禾公司支付', cards[1]['quote'])
        self.assertIn('第三期工程款余额26万元', cards[1]['quote'])
        self.assertIn(cards[1]['quote'], rows[2]['chunk_text'])
        rows[0]['chunk_text'] = '其他事实。'*160 + self.appeal.replace('本院判决，', '本院判决如下：\n一、')
        quote = _file_citation_cards(checked, rows, source_type='local_file', case_id=9)[0]['quote']
        self.assertIn('本院判决如下：\n一、维持原判第二项', quote)
        self.assertIn(quote, rows[0]['chunk_text'])

    def test_never_guess_direction_from_a_pleading_amount_or_other_case(self):
        from backend.case_files import _audit_folder_answer
        lower = self.row('原判.txt', self.trial)
        upper = self.row('终审.txt', self.appeal)
        for other in ([], [dict(lower, vision=True)], [dict(lower, ocr=True)], [dict(lower, derived=True)],
                      [dict(lower, unverified_text=True)], [dict(lower, chunk_index=-1)],
                      [dict(lower, locator='文件名命中')], [dict(lower, chunk_text='起诉状请求' + self.trial.splitlines()[1])],
                      [dict(lower, chunk_text=self.trial.replace('第三期','第一期'))],
                      [dict(lower, chunk_text=self.trial.replace('第二项','第一项'))],
                      [dict(lower, chunk_text=self.trial.replace('26万元','36万元'))],
                      [lower, self.row('另一判决.txt', self.trial.replace('松杉公司向青禾公司','青禾公司向松杉公司'))]):
            with self.subTest(other=other):
                answer, warnings = _audit_folder_answer(self.claim + '[FILE:1]', [upper, *other])
                self.assertNotIn('[FILE:2]', answer)
                self.assertIn('[FILE:1]', answer)
                self.assertTrue(any('给付方向' in w for w in warnings))
        reversed_claim = self.claim.replace('松杉公司向青禾公司', '青禾公司向松杉公司')
        answer, warnings = _audit_folder_answer(reversed_claim + '[FILE:1]', [upper, lower])
        self.assertNotIn('青禾公司向松杉公司支付', answer)
        self.assertIn('待核实', answer)
        self.assertIn('26万元', answer)
        self.assertNotIn('[FILE:2]', answer)

    def test_direction_is_not_inferred_from_similar_amounts_or_another_docket(self):
        from backend.case_files import _audit_folder_answer
        rows = [self.row('甲.txt', self.trial), self.row('乙.txt', self.appeal)]
        for original in ('代理意见\n一审判决第二项为松杉公司向青禾公司支付乙合同第三期工程款余额26万元。',
                         '（2025）粤0101民初11号\n' + self.trial):
            with self.subTest(original=original):
                upper = '原审案号（2025）粤0101民初12号\n' + self.appeal
                checked, notes = _audit_folder_answer(self.claim+'[FILE:2]', [
                    dict(rows[0], chunk_text=original), dict(rows[1], chunk_text=upper)])
                self.assertNotIn('[FILE:1]', checked)
                self.assertTrue(notes)
        for lower in ('民初17号', '（2025）粤0101民初17号'):
            with self.subTest(lower=lower):
                short = [dict(rows[0], chunk_text=lower+'\n'+self.trial),
                         dict(rows[1], chunk_text='原审案号民初12号\n'+self.appeal)]
                self.assertEqual(_audit_folder_answer(self.claim+'[FILE:2]', short)[0], self.claim+'[FILE:2]')
        full = [rows[0], dict(rows[1], chunk_text='（2026）粤01民终83号\n'+self.appeal)]
        for docket, extra in (('（2025）粤01民终83号', ''), ('（2026）沪01民终83号', ''),
                              ('(2026)粤01民终83号', '[FILE:1]')):
            with self.subTest(docket=docket):
                answer = docket + self.claim + '[FILE:2]'
                self.assertEqual(_audit_folder_answer(answer, full)[0], answer + extra)
        reverse = self.claim.replace('松杉公司向青禾公司', '青禾公司向松杉公司')
        checked, _ = _audit_folder_answer(reverse + '[FILE:2][FILE:1]', rows)
        self.assertIn('待核实', checked)
        self.assertNotIn('青禾公司向松杉公司', checked)
        for text in ('终审保留的违约金为26万元，给付方为松杉公司，受领方为青禾公司',
                     '终审保留甲合同第一期工程款余额26万元，给付方为松杉公司，受领方为青禾公司',
                     reverse.replace('乙合同第三期工程款余额', '违约金')):
            with self.subTest(text=text):
                checked, warnings = _audit_folder_answer(text+'[FILE:2]', rows)
                self.assertEqual(checked, text+'[FILE:2]')
                self.assertTrue(warnings)

    def test_multiple_sources_equivalent_amounts_and_conventional_order(self):
        from backend.case_files import _audit_folder_answer
        lower = '民事判决书（2025）粤0101民初17号\n判决如下：\n一、被告松杉公司向原告青禾公司支付乙合同第三期工程款余额260,000元。'
        rows = [self.row('甲.txt', lower), self.row('乙.txt', self.appeal.replace('第二项', '第一项')),
                self.row('丙.txt','原告请求支付工程款。')]
        clause = self.claim.replace('第二项', '第1项')
        result, _ = _audit_folder_answer('涉及的判项如下。[FILE:3]' + clause+'；与诉请一致。[FILE:2][FILE:3]', rows)
        self.assertEqual(result, '涉及的判项如下。[FILE:3]' + clause+'[FILE:2][FILE:1]；与诉请一致。[FILE:2][FILE:3]')
        caption = '。《二审判决节选》二审判决“本院判决”部分[FILE:2]'
        self.assertEqual(_audit_folder_answer(clause + caption, rows)[0], clause + caption + '[FILE:1]')
        listed = dict(rows[1], chunk_text=rows[1]['chunk_text'].replace('本院判决，', '本院判决如下：\n一、'))
        for upper, claim in ((listed, clause), (rows[1], clause.replace('，即', '即'))):
            with self.subTest(upper=upper['chunk_text'], claim=claim):
                source = [rows[0], upper]
                checked, _ = _audit_folder_answer(claim+'[FILE:2]', source)
                self.assertEqual(checked, claim+'[FILE:2][FILE:1]')
                reverse = claim.replace('松杉公司向青禾公司', '青禾公司向松杉公司')
                self.assertIn('待核实', _audit_folder_answer(reverse+'[FILE:2]', source)[0])

    def test_appeal_docket_links_short_recaps_and_adjacent_bullets_only(self):
        from backend.case_files import _audit_folder_answer
        lower = '（2025）粤0101民初17号\n' + self.trial
        upper = '（2026）粤01民终83号\n原审案号（2025）粤0101民初17号。\n' + self.appeal
        rows = [self.row('一审.txt', lower), self.row('二审.txt', upper)]
        title = '民终83号维持的第二项'
        payer = '松杉公司向青禾公司支付'
        body = f'## {title}\n\n- 给付双方：{payer}。[FILE:2]\n- 金额：260,000元（26万元）。[FILE:2]'
        recap = f'{title}为{payer}260,000元。[FILE:2]'
        checked, notes = _audit_folder_answer(body + '\n' + recap, rows)
        self.assertEqual(checked, body.replace('[FILE:2]', '[FILE:2][FILE:1]', 1) + '\n' + recap + '[FILE:1]')
        self.assertTrue(any('补引' in w for w in notes))
        self.assertEqual(_audit_folder_answer(checked, rows), (checked, []))
        labelled = f'因此，{title}的给付双方及金额为：{payer}260,000元（26万元）[FILE:1][FILE:2]。'
        self.assertEqual(_audit_folder_answer(labelled, rows), (labelled, []))
        for text in (body.replace('83号','93号'), body.replace('第二项','第三项'),
                     body.replace('26万元','28万元'), body.replace('金额：','违约金：'),
                     body.replace('- 金额','另案\n- 金额'),
                     body.replace('。[FILE:2]', '。[FILE:1]', 1),
                     recap.replace('支付', '支付违约金'), recap.replace('83号', '83号请求')):
            with self.subTest(text=text):
                self.assertEqual(_audit_folder_answer(text, rows)[0], text)

    def test_other_case_comparison_is_not_a_reversed_order(self):
        from backend.case_files import _audit_folder_answer
        rows = [self.row('一审.txt', self.trial), self.row('二审.txt', self.appeal)]
        answer = ('另一案号的判项，即青禾公司向松杉公司支付乙合同第三期工程款余额26万元，'
                  '给付方向与本案相反，不属于二审维持的原判第二项[FILE:1][FILE:2]。')
        self.assertEqual(_audit_folder_answer(answer, rows), (answer, []))
        reverse = self.claim.replace('松杉公司向青禾公司', '青禾公司向松杉公司')
        for claim in (self.claim, reverse):
            for text in ('上诉人称'+claim, '被告（松杉公司）：称'+claim, '原告认为'+claim,
                         claim.replace('维持', '并不维持'), claim+'的说法不成立'):
                with self.subTest(text=text):
                    self.assertEqual(_audit_folder_answer(text+'[FILE:2]', rows), (text+'[FILE:2]', []))

    def test_one_sided_order_is_not_described_as_naming_both_parties(self):
        from backend.case_files import _audit_folder_answer
        excerpt = '另判松杉公司退回保证金5万元'
        answer = f'本判决中明确写明给付双方的是另一项：“{excerpt}”[FILE:1]。'
        rows = [self.row('二审.txt', self.appeal + excerpt + '。')]
        checked, warnings = _audit_folder_answer(answer, rows)
        self.assertEqual(checked, answer.replace('给付双方','给付义务人'))
        self.assertTrue(any('受领人' in w for w in warnings))
        self.assertEqual(_audit_folder_answer(checked, rows), (checked, []))
        for text in (answer.replace('松杉公司', '松杉公司向青禾公司'), answer.replace('5万元','15万元'),
                     answer.replace('明确','并未明确')):
            with self.subTest(text=text):
                self.assertEqual(_audit_folder_answer(text, rows)[0], text)

    def test_direction_comparison_needs_a_previously_linked_ruling(self):
        from backend.case_files import _audit_folder_answer
        rows = [self.row('一审.txt', self.trial), self.row('二审.txt','（2026）粤01民终83号\n'+self.appeal),
                self.row('其他.txt','整理意见，仅供参考。')]
        first = self.claim + '[FILE:1][FILE:2]。\n'
        other = '整理意见与民终83号所维持第二项的给付方向相反[FILE:2][FILE:3]'
        self.assertEqual(_audit_folder_answer(first+other, rows)[0], first+other+'[FILE:1]')
        for text in (other, first+other.replace('83号','38号'), first+other.replace('第二项','第一项'),
                     first+other.replace('[FILE:2]',''), first+other+'[FILE:1]'):
            with self.subTest(text=text):
                self.assertEqual(_audit_folder_answer(text, rows)[0], text)

    def test_paraphrase_between_quotes_gets_notice_without_rewriting_answer(self):
        from backend.case_files import _audit_folder_answer
        rows = [self.row('原件.txt', '货物到场且验收合格后付款。'), self.row('清单.txt','清单')]
        text = '协议改为“货物到场后付款”[FILE:1][FILE:2]'
        checked, notes = _audit_folder_answer(text, rows)
        self.assertEqual(checked, text)
        self.assertTrue(any('连续原文' in note for note in notes))
        for other in ('此前记忆称'+text, text.replace('到场后','到场且验收合格后'), text.replace('到场后','到场……后')):
            self.assertEqual(_audit_folder_answer(other, rows), (other, []))

    def test_deadline_qualifier_is_checked_against_cited_body_only(self):
        from backend.case_files import _audit_folder_answer
        day = '2031年11月28日'
        source = f'承揽人须于{day}之前完成交付。'
        row = self.row('协议.txt', source)
        text = f'约定交付日为 **{day}**[FILE:1]'
        checked, notes = _audit_folder_answer(text, [row])
        self.assertEqual(text, checked)
        self.assertIn(day+'之前', notes[0])
        for safe in (text.replace(day, day+'之前'), text.replace('约定交付日为', '日历日期差从'),
                     text.replace('约定交付日为', '记录日期为'), text.replace(day, '2031年11月29日')):
            self.assertEqual(_audit_folder_answer(safe, [row]), (safe, []))
        for alt in (dict(row, ocr=True), dict(row, chunk_index=-1), dict(row, chunk_text=source+day+'另有约定。')):
            self.assertEqual(_audit_folder_answer(text, [alt]), (text, []))
        for body, expected in ((source, True), ('没有相应记载。', False)):
            notes = []
            items = [dict(kind='knowledge', block=f'《{source}》\n{body}'), dict(kind='files', file_span='已签收。')]
            answer = text.replace('[FILE:1]', '【依据1】【依据2】')
            self.assertEqual(ask_combined.guard_file_answer(answer, items, notes), answer)
            self.assertEqual(bool(notes), expected)

    def test_distinguish_attributed_events_from_a_supported_or_conditional_link(self):
        from backend.case_files import _audit_folder_answer
        claim = '收货人所称验讫，指的是本次签收'
        row = self.row('送达记录.txt', '货运单载明当日仓库签收，未注明验收结果。')
        answer = claim+'[FILE:1]。'
        text, notes = _audit_folder_answer(answer, [row])
        self.assertEqual(text, answer)
        self.assertIn('关联依据', notes[0])
        for source, statement in ((dict(row, chunk_text=claim), answer), (row, '无法确定'+answer),
                                  (row, answer.replace('指的是', '可能指的是')), (dict(row, ocr=True), answer)):
            self.assertEqual(_audit_folder_answer(statement, [source]), (statement, []))

    def test_quotation_with_multiple_sentences_in_table(self):
        from backend.case_files import _audit_folder_answer
        rows = [self.row('记录.txt', '设备已拆封。外观完好，性能未检。')]
        table = '| 项目 | 摘录 |\n|---|---|\n| 验机 | “设备已拆封。外观完好，性能未检。”[FILE:1] |'
        self.assertEqual(_audit_folder_answer(table, rows), (table, []))
        changed = table.replace('性能未检', '性能正常')
        self.assertIn('连续原文', _audit_folder_answer(changed, rows)[1][0])

    def test_inline_receipt_citation_warns_without_losing_later_text(self):
        from backend.case_files import _audit_folder_answer
        row = self.row('收据.txt', '3月14日收到设备款。')
        text = '收据于3月14日出具[FILE:1]，经办人还需核对。'
        checked, notes = _audit_folder_answer(text, [row])
        self.assertEqual(checked, text)
        self.assertIn('凭证出具日期待核实', notes[0])
        self.assertFalse(_audit_folder_answer(text, [dict(row, chunk_text='3月14日出具收据。')])[1])

    def test_leave_complete_citations_and_unrelated_text_alone(self):
        from backend.case_files import _audit_folder_answer
        rows = [self.row('原判.txt', self.trial), self.row('终审.txt', self.appeal)]
        for text in (self.claim + '[FILE:1][FILE:2]', '原告请求' + self.claim + '[FILE:2]',
                     '维持原判第二项即给付乙合同第三期工程款余额26万元[FILE:2]',
                     self.claim.replace('维持','撤销') + '[FILE:2]', '是否' + self.claim + '？[FILE:2]',
                     self.claim.replace('维持','没有维持') + '[FILE:2]', '若' + self.claim + '[FILE:2]',
                     '~~~\n' + self.claim + '[FILE:2]\n~~~', '| ' + self.claim + '[FILE:2] |'):
            with self.subTest(text=text):
                self.assertEqual(_audit_folder_answer(text, rows), (text, []))
        for original in (self.appeal.replace('本院判决，', '原告请求'),
                         self.appeal.replace('即给付', '即松杉公司向青禾公司支付')):
            text = self.claim + '[FILE:2]'
            self.assertEqual(_audit_folder_answer(text, [rows[0], dict(rows[1], chunk_text=original)]), (text, []))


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

    def test_document_and_table_claims_are_checked_inside_each_cell_only(self):
        from backend.case_files import _audit_folder_answer
        from backend.ai_artifacts import extract_artifacts
        def local(text):
            return text.replace('【依据1】', '[FILE:1]').replace('【依据2】', '[FILE:2]')

        original = '原告诉称，甲方已支付货款100元。'
        bad = '法院查明甲方已支付货款100元。'
        row = dict(chunk_index=0, locator='原文', chunk_text=original)
        item = dict(kind='files', file_span=original)
        date_item = dict(kind='files', file_span='出租人出具收据，5月5日收到租金。')
        dated = '**租金另计。** 收据由出租人于 5 月 5 日出具；【依据1】'
        fixed = ask_combined.guard_file_answer(dated, [date_item], [])
        self.assertTrue(fixed.startswith('**租金另计。**'))
        self.assertIn('凭证出具日期待核实', fixed)
        for fmt in ('markdown', 'md', 'txt', 'text'):
            message = (f'```{fmt} filename="清单.{fmt}"\r\n{bad}【依据1】\r\n'
                       '| 事项 | 陈述 |\r\n| --- | --- |\r\n'
                       f'| 甲\\|乙 | {bad}【依据1】 |\r\n'
                       f'| {original}【依据1】 | {bad}【依据1】 |\r\n'
                       f'| {bad} | 【依据1】 |\r\n'
                       f'| 多处 | {bad}【依据1】【依据2】 |\r\n```')
            with self.subTest(format=fmt):
                warnings = []
                checked = ask_combined.guard_file_answer(message, [item, item], warnings)
                self.assertTrue(warnings)
                self.assertEqual(checked.count('待核实'), 3)
                self.assertIn(f'| {original}【依据1】 | 待核实', checked)
                self.assertIn(f'| {bad} | 【依据1】 |', checked)
                self.assertIn(f'| 多处 | {bad}【依据1】【依据2】 |', checked)
                self.assertIn('甲\\|乙 | 待核实', extract_artifacts(checked)[0]['content'])
                self.assertEqual(_audit_folder_answer(local(message), [row, row]), (local(checked), warnings))
        check = ask_combined.ai_citation_reviews.CHECKS['speaker']
        table = f'| 事项 | 原文 | 备注 |\n| --- | --- | --- |\n| 诉称 | 文件载明“{check}”【依据1】 | 待查 |'
        checked = ask_combined.guard_file_answer(table, [dict(item, review_check=check)], [])
        self.assertNotIn(check, checked)
        self.assertRegex(checked, r'\| 诉称 \| 待核实[^|]*【依据1】\s*\| 待查 \|$')
        self.assertEqual(_audit_folder_answer(local(table), [dict(row, review_check=check)])[0], local(checked))
        example = f'```python\n{bad}[FILE:1]\n```\n````md\n```\n{bad}[FILE:1]\n```\n````'
        self.assertEqual(_audit_folder_answer(example, [row]), (example, []))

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

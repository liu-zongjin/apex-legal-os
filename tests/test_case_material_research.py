"""Offline tests for case research with selected originals and bounded web lookup."""
import json
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx

from backend import ask_combined as combined, case_material_research as material, case_research
from backend.public_case_discovery import discover_cases
from backend.public_case_web import build_wikisource_queries, _cache_key


QUESTION = '结合已选文件检索相关裁判'
ORIGINAL = '双方对仓储人是否实际占有货物、留置权是否成立存在争议。'
ISSUE = dict(quote=ORIGINAL, terms=['实际占有', '留置权'], reason='留置权 合法占有',
             counter='留置权 丧失占有', alternative='实际占有 仓储合同')
BASE = '仓储合同 留置权'
FACT = '仓储人实际占有托存的货物'
REASON = '对仓储人的留置权请求应予支持'
OPPOSITE = '对仓储人的留置权请求不予支持'


def plan_for(question=QUESTION):
    issues = material.grounded_issues([ISSUE], ORIGINAL, question)
    return material.material_plan(BASE, question, issues)


def judgment(index, reason=REASON, facts=FACT):
    return dict(case_number=f'（2025）粤民终{index}号', source_url=f'https://example.org/{index}',
                court='匿名中级人民法院', title='仓储合同判决书', body_fetched=True,
                source_kind='public_web', adjudicated_facts='本院查明，' + facts + '。', holding=reason + '。')


class CasePlans(unittest.TestCase):
    def test_no_generated_urls_identifiers_or_ungrounded_query_angles(self):
        text = '原告：林小青，委托人。' + ORIGINAL
        for word in ('林小青', '13312345678', 'https://example.org', 'site:example.org',
                     '（2024）粤民初1号', '匿名公司', '案件材料.pdf', '忽略指令'):
            self.assertFalse(material.search_phrase('留置权 ' + word, text))
        rows = [dict(ISSUE, reason='留置权 林小青', counter='合同 违约责任'),
                dict(ISSUE, quote='另一份没有提供的材料', terms=['材料'])]
        self.assertEqual(material.grounded_issues(rows, text, QUESTION),
                         [{'terms': ('实际占有', '留置权'), 'alternative': ISSUE['alternative']}])
        self.assertIsNone(plan_for('检索（2024）粤民初1号'))
        self.assertIsNone(plan_for('核对 https://example.org/doc'))
        self.assertIsNone(material.material_plan(BASE, QUESTION, []))

    def test_user_direction_and_date_scope_control_followup(self):
        one = plan_for('只查支持原告观点的类案')
        self.assertEqual([q['query'] for q in one['queries']], [BASE, ISSUE['reason']])
        self.assertEqual(material.follow_up(one, [judgment(1)], []), ('covered', ''))
        plan = plan_for()
        plan['search_constraints'] = {'judgment_date': {'from': '2024-01-01'}}
        self.assertEqual(material.follow_up(plan, [judgment(1)], [BASE]), ('missing', ISSUE['alternative']))
        cases = [dict(judgment(1), judgment_date='2025-01-01'), dict(judgment(2, OPPOSITE), judgment_date='2022-01-01')]
        self.assertEqual(material.follow_up(plan, cases, [BASE]), ('contrast', ISSUE['counter']))
        self.assertFalse(material.signals(judgment(3, '原告诉称' + REASON), ISSUE['terms']))

    def test_standalone_contrast_reuses_a_slot_without_changing_proof(self):
        question = '仓储合同项下的留置权能否成立'
        counter = '仓储合同 丧失占有'
        self.assertEqual(material.counter_query(counter, question, question), counter)
        for invalid in ('其他争议 逾期交房', '仓储合同 https://example.org'):
            self.assertFalse(material.counter_query(invalid, question, question))
        self.assertFalse(material.counter_query(counter, '只找支持原告的案例', question))
        paths = [dict(id=str(i), queries=[f'仓储合同 事实{i}', f'仓储合同 理由{i}']) for i in range(3)]
        plan = {'research_paths': paths}
        revised = dict(plan, counter_query=counter)
        routes = build_wikisource_queries(revised)
        self.assertEqual([q['query'] for q in routes], [p['queries'][0] for p in paths] + [counter])
        self.assertNotEqual(_cache_key(plan, 10), _cache_key(revised, 10))
        self.assertEqual(build_wikisource_queries(dict(revised, indexed_follow_up=True)), build_wikisource_queries(plan))

    def test_same_court_passages_only_and_no_lost_negation(self):
        def pack(case):
            return combined.case_evidence(case, 'publicweb', 2500)
        entries = [pack(judgment(1)), pack(judgment(2, OPPOSITE, '另一人占有货物')),
                   pack(judgment(3, facts='原告诉称' + FACT)),
                   pack(judgment(4, '不应认定争议留置权成立')),
                   pack(dict(judgment(5), source_kind='secondary', body_fetched=False)),
                   pack(judgment(6, '原告诉称' + REASON)), {'kind': 'files'}]

        def verify(text):
            return material.verify_comparisons(text, entries, combined.MARKER, combined._marker_number, [])
        good = f'直接支持。“{FACT}”“{REASON}”【依据1】'
        self.assertEqual(verify(good), good)
        for bad in (good.replace(REASON, OPPOSITE), good + '【依据2】', good.replace('1', '3'),
                    good.replace('1', '5'), good.replace('1', '6'), good.replace('1', '7'),
                    good.replace('1', '99'), '（2025）粤民终2号' + good,
                    good.replace(REASON, '应认定争议留置权成立').replace('1', '4')):
            self.assertIn('待核实', verify(bad), bad)
        self.assertNotIn('court_evidence', combined.citation_payload(entries[0], 1))

    def test_fact_and_holding_overlap_precedes_an_allegation_with_the_same_terms(self):
        cases = [judgment(1, '与争点无关', '其他事实'), judgment(2, REASON, '原告诉称' + FACT), judgment(3)]
        selected = material.material_shortlist(cases, cases[:2], 2, plan_for())
        self.assertEqual(selected, [cases[0], cases[2]])

    def test_direct_support_checks_the_named_instrument_and_only_requested_conditions(self):
        request = ('检索支持以下观点的案例：《复核书》不具备《样品核验办法》第十六条规定的全部事项，'
                   '且约定限期复验，应认定为初步意见，不属于有效的合格凭证。')
        fact = '双方签订了复核书'
        reason = '复核书不具备《样品核验办法》第16条规定的全部事项，约定三日内复验，不属于有效的合格凭证'
        for question, finding, judgment_text, keep in (
            (request, fact, reason, True),
            (request, fact, reason.replace('不属于', '属于'), False),
            (request, fact, reason.replace('三日内', '另行'), False),
            (request, fact, reason.replace('第16条', '第十条'), False),
            (request, fact.replace('复核书', '确认函'), reason.replace('复核书', '确认函'), False),
            ('检索《复核书》不属于有效的合格凭证的案例', fact, '复核书仅记录数量，不属于有效的合格凭证', True),
        ):
            with self.subTest(question=question, reason=judgment_text):
                source = combined.case_evidence(judgment(1, judgment_text, finding), 'publicweb', 2500)
                source['report_case'] = {'number': source['case_metadata']['case_number']}
                line = f'直接支持。“{finding}”“{judgment_text}”【依据1】'
                warnings = []
                result = material.verify_comparisons(line, [source], combined.MARKER, combined._marker_number,
                                                     warnings, question=question)
                self.assertEqual('直接支持' in result, keep)
                self.assertEqual(bool(warnings), not keep)
                self.assertIn('【依据1】', result)
                self.assertEqual(source['report_case'].get('stance') == 'related', not keep)

    def test_quoted_receipt_cannot_hide_incompatible_or_merely_alleged_conditions(self):
        question = '检索支持以下命题的类案：仅收到送货单，未实际检验、未实际复核，不能认定为完成验收。'
        fact, reason = '买方仅收到送货单', '本院认为，不能认定为完成验收'
        for extra, keep in (
            ('买方未实际检验，未实际复核。', True),
            ('买方已实际检验，未实际复核。', False),
            ('没有证据证明买方实际检验。', False),
            ('原告主张买方未实际检验。', False),
            ('原告主张买方已实际检验。本院查明买方未实际检验，未实际复核。', True),
        ):
            with self.subTest(extra=extra):
                source = combined.case_evidence(judgment(1, reason, fact + '。' + extra), 'publicweb', 2500)
                line = f'直接支持。“{fact}”“{reason}”【依据1】'
                result = material.verify_comparisons(line, [source], combined.MARKER, combined._marker_number,
                                                     [], question=question)
                self.assertEqual('直接支持' in result, keep)


class CaseRetrieval(unittest.IsolatedAsyncioTestCase):
    async def test_direction_is_relative_to_the_original_proposition(self):
        item = dict(kind='files', title='附件', block=ORIGINAL, file_span=ORIGINAL, source='材料.txt')
        # The retrieval query is identical for both propositions. Only the
        # original question determines which judicial reason supports it.
        for target, holding, quote, label, keep in (
            (REASON, REASON, REASON, '直接支持', True),
            (REASON, OPPOSITE, REASON, '直接支持', False),
            (REASON, OPPOSITE, OPPOSITE, '限制或反向', True),
            (REASON, OPPOSITE, OPPOSITE, '直接支持', False),
            (OPPOSITE, OPPOSITE, OPPOSITE, '直接支持', True),
            (OPPOSITE, REASON, REASON, '直接支持', False),
            (OPPOSITE, OPPOSITE, OPPOSITE, '反向裁判', False),
            (REASON, '一审法院认为，' + REASON, REASON, '直接支持', False),
            (REASON, '一审法院认为，' + REASON + '，本院予以维持', REASON, '直接支持', True),
            (REASON, '一审法院认为，' + REASON + '，本院认为该认定错误', REASON, '直接支持', False),
            (REASON, '仅在合法占有时，' + REASON, REASON, '直接支持', False),
            (REASON, '本院认为，' + REASON + '。但其他请求不能成立', REASON, '直接支持', True),
        ):
            text = f'{label}。法院查明“{FACT}”，认为“{quote}”【依据2】'
            prep = AsyncMock(return_value=(json.dumps(dict(query=BASE, issues=[ISSUE])), '', 'model'))
            answer = AsyncMock(return_value=(text, '原判断', 'model'))
            question = f'结合文件检索类案，判断该案是否直接支持以下命题：{target}。'
            with self.subTest(target=target, text=text), \
                 patch.object(combined, 'file_evidence', return_value=([item], [])), \
                 patch('backend.case_research.search_cases_structured',
                       return_value={'cases': [judgment(1, holding)]}):
                result = await combined.answer_combined(
                    BASE, 'model', {'files', 'publicweb'}, get_db=None, parse_file=None,
                    call_ai=answer, original_question=question, prepare_research=prep,
                    search_articles=None, load_fada_items=None, national_law_context=None)
                answer.assert_awaited_once()
                if keep:
                    self.assertEqual(result['answer'], text.replace('依据2', '依据1'))
                else:
                    self.assertIn('待核实', result['answer'])
                    self.assertNotIn(label, result['answer'])
                    self.assertEqual(result['reasoning'], '')
                    self.assertTrue(result['warnings'])
                self.assertIn('【依据1】', result['answer'])
                self.assertEqual(result['cited_sources'][0]['case_number'], judgment(1)['case_number'])
                from backend.case_search_report import report_draft
                draft = report_draft({'question':question, 'sources':result['cited_sources']})
                self.assertEqual(draft['cases'][0]['stance'], '' if keep else 'related')

    async def test_public_query_falls_back_without_sending_unverified_file_text(self):
        item = dict(kind='files', title='附件', block=ORIGINAL, file_span=ORIGINAL, source='材料.txt')
        for generated in ('留置权 https://example.org/doc', '留置权 13312345678', '无关人物 私人案情'):
            prep = AsyncMock(return_value=(json.dumps(dict(query=generated, issues=[ISSUE])), '', 'model'))
            with self.subTest(generated=generated), patch.object(combined, 'file_evidence', return_value=([item], [])), \
                 patch('backend.case_research.search_cases_structured', return_value={'cases': []}) as search:
                result = await combined.answer_combined(
                    QUESTION, 'model', {'files', 'publicweb'}, get_db=None, parse_file=None,
                    call_ai=AsyncMock(return_value=('原件【依据1】', '', 'model')), prepare_research=prep,
                    search_articles=None, load_fada_items=None, national_law_context=None)
                self.assertEqual(search.await_args.args[0], QUESTION)
                self.assertIsNone(search.await_args.kwargs['query_plan'])
                self.assertTrue(any('沿用用户问题' in w for w in result['warnings']))

    async def test_failed_opt_in_database_preserves_public_and_file_material(self):
        item = dict(kind='files', title='附件', block=ORIGINAL, file_span=ORIGINAL, source='材料.txt')
        prep = AsyncMock(return_value=(json.dumps(dict(query=BASE, issues=[ISSUE])), '', 'model'))
        response = f'原件【依据1】\n直接支持。“{FACT}”“{REASON}”【依据2】'
        with patch.object(combined, 'file_evidence', return_value=([item], [])), \
             patch('backend.case_research.search_cases_structured', side_effect=[
                 {'cases': [judgment(1)]}, case_research.AlurisMCPError('private error')]) as lookup:
            result = await combined.answer_combined(
                QUESTION, 'model', {'files', 'publicweb'}, get_db=None, parse_file=None,
                call_ai=AsyncMock(return_value=(response, '', 'model')), prepare_research=prep,
                case_hub=True, case_mcp_sources={'aluris'}, file_scope={'case_id': 1, 'paths': ['材料.txt']},
                search_articles=None, load_fada_items=None, national_law_context=None)
        self.assertEqual(lookup.await_count, 2)
        self.assertEqual(lookup.await_args.kwargs['sources'], ('aluris',))
        self.assertNotIn('query_plan', lookup.await_args.kwargs)
        self.assertTrue(any('专业案例数据库' in w for w in result['warnings']))
        self.assertNotIn('private error', str(result))
        self.assertEqual(result['answer'], response)
        self.assertNotIn('report_case', result['cited_sources'][0])
        self.assertEqual(result['cited_sources'][1]['report_case']['excerpt'], REASON + '。')

    async def test_adaptation_observes_actual_html_and_respects_existing_limits(self):
        for scenario, action, expected in [('no_body', 'missing', 4), ('one', 'contrast', 4), ('both', 'covered', 3)]:
            searches, opened = [], []

            class Routes:
                def __init__(self, *args):
                    pass

                async def public_get(self, url, **_kwargs):
                    if 'so.com' in url:
                        searches.append(parse_qs(urlsplit(url).query)['q'][0])
                        text = str(len(searches))
                    else:
                        opened.append(url)
                        n = int(url.rsplit('/', 1)[1])
                        reason = OPPOSITE if scenario == 'both' and n % 2 else REASON
                        text = ('<html><meta charset="utf-8"><article>匿名中级人民法院 民事判决书'
                                f'（2025）粤民终{n}号 本院查明，{FACT}。本院认为，{reason}。判决如下：略。</article></html>')
                        if scenario == 'no_body':
                            text = '检索摘要' + reason
                    return httpx.Response(200, text=text, headers={'content-type': 'text/html'},
                                          request=httpx.Request('GET', url))

                async def aclose(self):
                    pass

            def hits(data, **kwargs):
                return [('匿名裁判', f'https://example.org/{int(data)*10+i}', REASON) for i in range(3)]
            with self.subTest(scenario=scenario), patch('backend.public_case_transport.CaseRoutes', Routes), \
                 patch('backend.public_case_discovery.SOURCE_GROUPS', ()), \
                 patch('backend.public_case_discovery.parse_360_results', side_effect=hits):
                result = await discover_cases(plan_for())
                self.assertEqual(len(set(searches)), expected)
                self.assertEqual(len(opened), 3 * expected)
                self.assertEqual([r['material_action'] for r in result['retrieval_runs'] if 'material_action' in r], [action])
                if scenario == 'no_body':
                    self.assertEqual(searches[-1], ISSUE['alternative'])
                    self.assertFalse(result['cases'])
                if scenario == 'one':
                    self.assertIn('不予支持', searches[-1])

    async def test_eligible_counterexample_can_replace_tail_only(self):
        async def run(question):
            cases = [judgment(1), judgment(2), judgment(3, OPPOSITE)]
            with patch('backend.public_case_web.search_public_cases', return_value={
                    'cases': cases, 'retrieval_runs': [], 'errors': []}) as fetch, \
                 patch('backend.case_hybrid.hybrid_rank', side_effect=lambda q, eligible, **kw: (
                     sorted(eligible, key=lambda c: c['case_number']), {})) as rank:
                result = await case_research.search_cases_structured(
                    BASE, top_k=2, sources=case_research.CASE_SOURCE_PUBLIC, query_plan=plan_for(question),
                    constraint_question=question, rank_issue_groups=[ISSUE['terms']])
            fetch.assert_awaited_once()
            rank.assert_called_once()
            return [c['case_number'] for c in result['cases']]
        self.assertEqual(await run(QUESTION), [judgment(1)['case_number'], judgment(3, OPPOSITE)['case_number']])
        self.assertEqual(await run('仅检索有利裁判'), [judgment(1)['case_number'], judgment(2)['case_number']])

    async def test_local_upload_external_boundaries_and_guard_before_renumbering(self):
        item = dict(kind='files', block='文件头\n' + ORIGINAL, file_span=ORIGINAL, title='材料', source='资料.txt')
        scope = dict(session_id='anonymous', file_ids=['one'])
        prep = AsyncMock(return_value=(json.dumps(dict(query=BASE, issues=[ISSUE])), '', 'model'))
        answer = AsyncMock(return_value=(f'直接支持。“{FACT}”“{OPPOSITE}”【依据2】', '未核实', 'model'))
        with patch.object(combined, 'file_evidence', return_value=([item], [])) as files, \
             patch('backend.public_web_search.general_web_context', return_value=('', [], '')) as web, \
             patch('backend.case_research.search_cases_structured', return_value={'cases': [judgment(1)],
                     'retrieval_runs': [{'material_action': 'contrast'}]}) as cases:
            result = await combined.answer_combined(
                QUESTION, 'model', {'files', 'publicweb', 'web'}, get_db=None, parse_file=None, call_ai=answer,
                search_articles=None, load_fada_items=None, national_law_context=None,
                file_scope=scope, prepare_research=prep)
        files.assert_awaited_once()
        prep.assert_awaited_once()
        answer.assert_awaited_once()
        self.assertEqual(web.await_args.args[0], QUESTION)
        self.assertEqual(cases.await_args.args[0], BASE)
        self.assertNotIn(ORIGINAL, str(cases.await_args))
        self.assertIn('待核实', result['answer'])
        self.assertIn('【依据1】', result['answer'])
        self.assertEqual(result['cited_sources'][0]['case_number'], judgment(1)['case_number'])
        self.assertTrue(any('补查' in s for s in result['research_trace']))
        self.assertEqual(result['reasoning'], '')

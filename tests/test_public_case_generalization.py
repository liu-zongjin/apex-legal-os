"""Topic-independent recall, proof requirements and result boundaries."""
import json
import unittest
from unittest.mock import AsyncMock, patch

from backend.public_case_semantics import research_paths
from backend.public_case_web import build_wikisource_queries
from backend.public_case_planning import distinct_fact_paths, refined_paths
from backend.public_case_discovery import article_case_leads, discover_cases, rank_web_links
from backend.public_case_answer import answer_public_cases


class QueryDiversityTests(unittest.TestCase):
    def test_instrument_statute_and_final_effect_have_distinct_queries(self):
        from backend.public_case_planning import authority_queries, instrument_terms, instrument_matches, support_request
        question = ('检索支持以下观点的案例。判断《验收书》应审查《样品核验办法》第十六条规定的全部事项，'
                    '仅记录箱数且约定限期复验，不属于有效的质量合格凭证。')
        terms = instrument_terms(question,['工程验收书','回执单','交货单'])
        self.assertTrue(instrument_matches(terms,'案涉《工程验收协议书》'))
        self.assertFalse(instrument_matches(terms,'回执单和交货单'))
        self.assertNotIn('调解协议书',instrument_terms('《验收协议书》是否有效',['调解协议书']))
        self.assertFalse(instrument_terms('比较《验收书》与《回执单》'))
        self.assertTrue(support_request(question))
        self.assertFalse(support_request(question+'也需要反例'))
        angles = authority_queries(question,{'application_queries':['工程验收书 核验项目','验收书 付款条件']},terms)
        self.assertEqual(angles[:2], ['验收书 样品核验办法 第十六条','验收书 质量合格凭证'])
        self.assertIn('验收书 付款条件',angles)
        paths = research_paths(question,{'paths':[{'required_facts':['仅记录箱数'],'queries':['验收书 箱数']}]})
        queries = build_wikisource_queries(dict(research_paths=paths,authority_queries=angles))
        self.assertIn(angles[0],[q['query'] for q in queries])
        self.assertEqual(paths[0]['required_facts'],['仅记录箱数'])

    def test_disputing_lower_court_facts_is_not_a_finding_or_proof_of_deadline(self):
        from backend.public_case_web import adjudicated_facts
        from backend.public_case_semantics import validate_assessments
        for opening in ['一审法院认定事实错误。','一审查明错误两处。']:
            facts=adjudicated_facts('上诉人称，'+opening+'协议约定三日内复验。一审法院认定事实：约定将来另行复验。一审法院认为，履行完毕。')
            self.assertEqual(facts,'一审法院认定事实：约定将来另行复验。')
        holding='本院认为，双方未就交付达成最终合意。'
        paths=research_paths('约定限期复验')
        for phrase,expected in [('约定将来另行复验','related'),('约定三�内复验','related'),('约定三日内复验','support')]:
            item=dict(index=0,path_id='p0',stance='support',quote=holding,
                      fact_checks=[dict(fact_index=0,quote=phrase,status='established',proof_kind='court_finding')])
            checked = validate_assessments({'cases':[item]},[dict(holding=holding,facts=phrase)],paths)
            self.assertEqual(checked[0]['stance'],expected)

    def test_citing_a_norm_does_not_select_its_issuing_court(self):
        from backend.public_case_planning import generic_case_plan
        from backend.case_research import _explicit_scope_constraints
        for citation in ('《最高人民法院关于适用〈中华人民共和国民法典〉有关担保制度的解释》',
                         '最高人民法院关于审理买卖合同纠纷案件适用法律问题的解释第二条',
                         '《广东省高级人民法院关于审理合同纠纷的意见》'):
            q = '检索适用' + citation + '的案例'
            self.assertFalse(generic_case_plan(q)['search_constraints']['present'])
            self.assertFalse(_explicit_scope_constraints('仅查适用' + citation + '的案例'))
            scope = generic_case_plan('仅查广东中院，' + q)['search_constraints']
            self.assertEqual(scope['court_levels'], ['intermediate'])
            self.assertEqual(scope['strict_regions'], ['广东'])
            self.assertEqual(_explicit_scope_constraints('只查最高人民法院二审，'+q)['procedures'],['second'])

    def test_component_queries_preserve_long_conjunctive_facts_and_avoid_dockets(self):
        from backend.public_case_planning import evidence_queries
        question = '仅凭签收单，未验收、未付款、未入库，是否能证明货物交付'
        facts = ['签收单','未验收','未付款','未入库']
        raw = {'paths':[{'queries':['买卖合同 签收单 验收 付款'], 'required_facts':facts,
                        'discovery_queries':['签收单 交付 举证']}],
               'evidence_queries':['仅凭 签收单 交付', 'https://example.org 签收单',
                                   '未入库 （2024）示民初123号', '验收 交付']}
        queries = evidence_queries(raw, question, [['交付'],['签收单']])
        self.assertEqual(queries[:2], ['仅凭 签收单 交付','验收 交付'])
        paths = research_paths(question,raw)
        routes = build_wikisource_queries({'research_paths':paths, 'evidence_queries':queries})
        self.assertEqual(paths[0]['required_facts'], facts)
        self.assertIn(queries[0],[r['query'] for r in routes])
        self.assertFalse(any('http' in r['query'] or '号' in r['query'] for r in routes))
        self.assertLessEqual(len(routes),4)

    def test_each_branch_preserves_the_obstacle_and_its_own_court_reasoning_query(self):
        question = '检索超过约定期限或法定期限仍可解除的合同纠纷'
        paths = research_paths(question, {'paths': [
            {'question_span': '约定期限', 'required_facts': ['超过约定期限'],
             'queries': ['合同纠纷 约定期限 届满'], 'discovery_queries': ['合同纠纷 另有解除依据']},
            {'question_span': '法定期限', 'required_facts': ['超过法定期限'],
             'queries': ['合同纠纷 法定期限 届满'], 'discovery_queries': ['合同纠纷 新事由 解除']},
        ]})
        self.assertTrue(distinct_fact_paths(paths, question))
        self.assertFalse(distinct_fact_paths([paths[0], dict(paths[1], question_span='迟延履行')], question))
        routes = build_wikisource_queries({'research_paths': paths, 'context_terms': ['合同纠纷']})
        self.assertEqual([r['query'] for r in routes], [
            '合同纠纷 另有解除依据', '合同纠纷 新事由 解除',
            '合同纠纷 约定期限 届满', '合同纠纷 法定期限 届满',
        ])
        self.assertEqual(paths[0]['required_facts'], ['超过约定期限'])
        self.assertEqual(paths[1]['required_facts'], ['超过法定期限'])

    def test_shared_query_is_only_sent_once_and_does_not_displace_branch_terms(self):
        paths = [
            {'id': 'p0', 'queries': ['合同纠纷 约定期限'], 'discovery_queries': ['合同纠纷 另有解除依据']},
            {'id': 'p1', 'queries': ['合同纠纷 法定期限'], 'discovery_queries': ['合同纠纷  另有解除依据']},
        ]
        routes = build_wikisource_queries({'research_paths': paths})
        self.assertEqual([r['query'] for r in routes], [
            '合同纠纷 另有解除依据', '合同纠纷 约定期限', '合同纠纷 法定期限',
        ])

    def test_a_third_reasoning_query_does_not_displace_the_alternate_dispute_query(self):
        path = {'id': 'p0', 'queries': ['合同纠纷 行使期限', '相关交易 超期'],
                'discovery_queries': ['合同纠纷 另有解除依据', '合同纠纷 后续事由', '合同纠纷 条款效力']}
        routes = build_wikisource_queries({'research_paths': [path]})
        self.assertEqual([r['query'] for r in routes], [
            '合同纠纷 另有解除依据', '合同纠纷 行使期限', '合同纠纷 后续事由', '相关交易 超期',
        ])

    def test_discovery_angle_keeps_role_vocabulary_without_changing_proof(self):
        paths = research_paths('某机构退还服务费后能否解除合同', {'paths':[{
            'required_facts':['机构已经退还服务费'], 'queries':['服务合同 退费'],
            'discovery_queries':['培训机构 退费凭证 解除', '（2024）示民初999号'],
        }]})
        queries = build_wikisource_queries({'research_paths':paths, 'context_terms':['服务合同纠纷']})
        self.assertIn('培训机构 退费凭证 解除', [item['query'] for item in queries])
        self.assertFalse(any('999号' in item['query'] for item in queries))
        self.assertEqual(paths[0]['required_facts'], ['机构已经退还服务费'])

    def test_one_proof_path_can_have_four_retrieval_angles(self):
        for anchor in ('股东出资责任', '保证责任', '合同解除'):
            queries=[anchor+' '+word for word in ('未缴出资', '加速到期', '债权保护', '执行不能')]
            paths=research_paths('测试问题', {'paths':[{'required_facts':['必要条件甲','必要条件乙'], 'queries':queries}]})
            self.assertEqual(len(paths), 1)
            self.assertEqual([r['query'] for r in build_wikisource_queries({'research_paths':paths})], queries)
            self.assertEqual(paths[0]['required_facts'], ['必要条件甲','必要条件乙'])

    def test_valid_synonym_does_not_accumulate_first_anchor(self):
        plan={'research_paths':[{'id':'p0','queries':['担保责任 未通知']}], 'context_terms':['保证责任','担保责任']}
        self.assertEqual(build_wikisource_queries(plan)[0]['query'], '担保责任 未通知')
        paths=[{'id':'p0','queries':[], 'required_facts':['事实']}]
        result=refined_paths(paths,{'paths':[{'id':'p0','queries':['担保责任 未通知']}]},['担保责任 未通知'],plan['context_terms'])
        self.assertEqual(result, [])

    def test_query_budget_stays_bounded(self):
        paths=[{'id':f'p{i}','queries':[f'角度{i}{j}' for j in range(4)]} for i in range(3)]
        queries=build_wikisource_queries({'research_paths':paths})
        self.assertEqual(len(queries),4)
        self.assertEqual([r['id'] for r in queries[:3]],['p0_0','p1_0','p2_0'])

    def test_broad_recall_query_is_reserved_even_if_model_overconstrains(self):
        from backend.public_case_planning import recall_query_family
        for anchor in ('保证责任', '商标侵权', '股东出资责任'):
            family=recall_query_family([anchor+' 核心事实 限定状态 期待结论', anchor+' 另一表述 条件'], [anchor])
            self.assertEqual(family[0],anchor+' 核心事实')
            self.assertIn(anchor+' 核心事实 限定状态 期待结论',family)
            self.assertLessEqual(len(family),4)


class SearchPageTests(unittest.TestCase):
    def test_only_complete_signed_archive_text_can_replace_an_unreachable_page(self):
        from backend.public_case_discovery import _parse_document, parse_page
        title = '甲与乙买卖合同纠纷再审审查民事裁定书'
        url = 'https://www.chinalawyer.co/blog/anonymous'
        body = ('某省高级人民法院\n（2024）示民申1号\n再审申请人甲。被申请人乙。' +
                '甲申请再审称，货物已经交付。'*20 +
                '本院经审查认为，仅凭对账单无法证明货物已实际交付。关于原审判决“本院认为”一节，处理正确。'
                '裁定如下：驳回甲的再审申请。审判长 王某 二〇二四年五月十日 书记员 李某')
        case = _parse_document(title, url, body, [], indexed=True)
        self.assertTrue(case['indexed_copy'])
        self.assertIn('仅凭对账单无法证明',case['holding'])
        self.assertNotIn('申请再审称',case['holding'])
        self.assertEqual(case['judgment_date'],'2024-05-10')
        self.assertIn('索引',case['source'])
        page = '<h1>'+title+'</h1><div class="post-block">'+body+'</div>'
        online = parse_page(title,url,page,[],require_caption=True)
        self.assertFalse(online['indexed_copy'])
        self.assertEqual(online['case_number'],case['case_number'])
        for incomplete in (body.split('审判长')[0], body.replace('书记员',''), body.replace('申请人甲','[…]'),
                           body.replace('本院经审查认为','再审申请人认为'), body.replace('某省高级人民法院','')):
            self.assertIsNone(_parse_document(title,url,incomplete,[],indexed=True))
        self.assertIsNone(_parse_document(title,'https://m.thepaper.cn/example',body,[],indexed=True))
        self.assertIsNone(_parse_document(title,url,body.replace('高级人民法院','高级人民法院民事裁定书')*2,[],indexed=True))
        self.assertIsNone(_parse_document(title,url,body+'\n'+body,[],indexed=True))
        self.assertIsNone(_parse_document('（2024）示民申2号'+title,url,body,[],indexed=True))
        self.assertIsNone(_parse_document(title,url,body.replace('称，','称，[truncated]'),[],indexed=True))

    def test_page_text_is_never_inferred_from_highlights_or_a_capped_response(self):
        from backend.public_case_indexes import _rows
        doc = {'title':'匿名判决','url':'https://zh.wikisource.org/example','highlights':['正文'],'summary':'正文'}
        rows = _rows([doc,dict(doc,text='a'*700),dict(doc,text='b'*800)],'url','text',page_chars=800)
        self.assertEqual([r[3] for r in rows],['','a'*700,''])
        self.assertEqual(len(rows[1][2]),650)
        self.assertEqual(len(_rows([doc],'url','text')[0]),3)

    def test_live_source_supersedes_an_index_copy_even_with_lower_remote_score(self):
        from backend.case_research import deduplicate_cases
        copy = dict(case_number='（2024）示民终7号',body_fetched=True,indexed_copy=True,
                    holding='索引内容',retrieved_by=['index'],remote_score=1)
        live = dict(case_number='(2024)示民终7号',body_fetched=True,holding='原站内容',
                    retrieved_by=['direct'], remote_score=.1)
        for order in ([copy,live],[live,copy]):
            case, = deduplicate_cases(order)
            self.assertEqual(case['holding'],'原站内容')
            self.assertFalse(case.get('indexed_copy'))
            self.assertEqual(case['retrieved_by'],['direct','index'])

    def test_middle_of_long_decision_survives_without_making_a_spliced_quote(self):
        from backend.public_case_semantics import evidence_cases
        holding = '其他事项。'*1400+'仅凭单据不足认定，交付事实没有得到证明。'+'双方另有争议。'*1000
        evidence = evidence_cases([dict(title='匿名裁定',holding=holding)],[],[['交付'],['单据']])
        self.assertIn('交付事实没有得到证明',evidence[0]['holding'])
        self.assertNotIn('中段省略',evidence[0]['_quote_sources']['holding'])

    def test_reasoning_query_surfaces_a_decision_that_uses_different_words(self):
        found = [
            ('期限届满 解除权消灭 约定期间 驳回解除合同', 'https://example.org/denial'),
            ('逾期交房涉及新的解除权', 'https://example.org/other-basis', '持续迟延履行 合同目的不能实现'),
        ]
        plan = {'core_issue': '即使超过约定期间，仍可请求合同解除'}
        self.assertEqual(rank_web_links(found, plan)[0][1], 'https://example.org/denial')
        ranked = rank_web_links(found, plan, ['逾期交房 新的解除权 持续迟延履行'])
        self.assertEqual(ranked[0][1], 'https://example.org/other-basis')

    def test_normal_links_survive_without_issue_words_in_party_title(self):
        from backend.public_case_discovery import parse_360_results
        html='<li class="res-list"><h3><a href="https://example.org/judgment">甲公司与乙公司判决书</a></h3></li>'
        self.assertEqual(parse_360_results(html),[('甲公司与乙公司判决书','https://example.org/judgment')])

    def test_docket_followup_ranks_by_original_issue_before_read_budget(self):
        from backend.public_case_discovery import rank_web_links
        found=[('其他争议'+str(i),'https://example.org/'+str(i)) for i in range(5)]+[('保证方式约定不明应如何承担保证责任','https://example.org/target')]
        ranked=rank_web_links(found,{'core_issue':'保证方式约定不明的责任'})
        self.assertEqual(ranked[0][1],'https://example.org/target')

    def test_source_snippet_guides_reading_when_case_title_has_only_names(self):
        from backend.public_case_discovery import rank_web_links,parse_360_results
        html='<li class="res-list"><h3><a href="https://example.org/party">甲与乙判决</a></h3>保证方式未约定，应承担一般保证责任。</li>'
        hits=[('其他标题','https://example.org/other','与目标无关')]+parse_360_results(html,with_snippets=True)
        ranked=rank_web_links(hits,{'core_issue':'保证方式未约定的一般保证责任'})
        self.assertEqual(ranked[0],('甲与乙判决','https://example.org/party'))

    def test_ai_answers_video_and_navigation_are_not_judgment_leads(self):
        from backend.public_case_discovery import parse_360_results
        html='<li class="res-list"><h3><a href="https://ai.so.com/generated">AI观点</a></h3><h3><a href="https://example.org/movie">案例视频</a></h3></li><h3><a href="https://example.org/trending">热门新闻</a></h3>'
        self.assertEqual(parse_360_results(html),[])


class ArticleLeadsTests(unittest.TestCase):
    def test_focused_digest_late_in_compilation_outranks_nearby_decisions(self):
        from backend.public_case_discovery import rank_citations
        url = 'https://m.thepaper.cn/fixture'
        html = '<article>' + ''.join(
            f'<p>案例{i}：《甲与乙担保合同纠纷民事判决书》【（2024）示民终{i}号】</p>'
            '<p>法院认为，债权已超过诉讼时效，债务人已经提出抗辩，故本案不能支持当事人的请求。</p>'
            for i in range(1,9))
        html += ('<p>9. 仅凭通知不能证明送达。</p><p>案例9：《甲与乙担保合同纠纷民事裁定书》【（2024）示民申9号】</p>'
                 '<p>最高法院认为，仅凭通知不能证明送达。债权人未能举证证明保证人在期限内收到该通知。</p></article>')
        plan = {'core_issue':'仅凭通知不能证明送达，依照《最高人民法院关于担保合同的解释》',
                'evidence_queries':['仅凭 通知 送达']}
        leads = article_case_leads(html,url,limit=12)
        self.assertNotIn('仅凭通知',leads[-2]['context'])
        first = rank_citations(leads,plan)[0]
        self.assertTrue(first['digest'])
        self.assertEqual(first['case_number'],'（2024）示民申9号')
        self.assertNotIn('诉讼时效',first['context'])

    def test_links_are_assigned_to_the_named_docket_in_a_multi_case_page(self):
        html = '''<article>（2024）示民初1号、（2024）示民初2号。
        <a href="https://cn.govopendata.com/anonymous/">（2024）示民初2号判决书全文</a>
        <a href="https://cn.govopendata.com.example.org/">（2024）示民初1号判决书全文</a></article>'''
        first, second = article_case_leads(html, 'https://m.thepaper.cn/example')
        self.assertNotIn('document_links', first)
        self.assertEqual(second['document_links'], ['https://cn.govopendata.com/anonymous/'])

    def test_compilation_numbers_are_bounded_deduplicated_and_sourced(self):
        html='<nav>（2020）示民初999号</nav><article>案例一（2024）示民初1号；重复(2024)示民初1号；案例二（2024）示民初2号；案例三（2024）示民初3号；案例四（2024）示民初4号</article>'
        leads=article_case_leads(html,'https://example.org/article')
        self.assertEqual([v['case_number'] for v in leads],['（2024）示民初1号','（2024）示民初2号','（2024）示民初3号'])
        self.assertTrue(all(v['source_url']=='https://example.org/article' for v in leads))

    def test_explicit_court_prefix_is_preserved_in_normalized_docket(self):
        lead=article_case_leads('<article>最高院(2024)民终678号判决</article>','https://example.org')[0]
        self.assertEqual(lead['case_number'],'(2024)最高法民终678号')
        self.assertEqual(lead['raw_citation'],'(2024)民终678号')
        self.assertIn('最高院',lead['context'])

    def test_incomplete_docket_is_not_invented(self):
        self.assertEqual(article_case_leads('<p>最高法民终212号</p>','https://example.org'),[])


class OutputBoundariesTests(unittest.IsolatedAsyncioTestCase):
    def test_verbatim_conclusion_lead_excludes_reversed_or_reported_positions(self):
        from backend.public_case_semantics import matching_conclusion
        claim = '对承租人的返还押金请求应予支持'
        question = '检索支持以下命题的裁判：' + claim + '。'
        self.assertTrue(matching_conclusion(question, '本院认为，' + claim + '。'))
        for holding in ('本院认为，对承租人的返还押金请求不予支持。', '原告主张，' + claim,
                        '不能认定' + claim, '原审认为，' + claim, claim + '，本院不予采纳。'):
            self.assertFalse(matching_conclusion(question, holding))

    async def test_direction_mismatch_survives_model_review_but_cannot_enter_support_report(self):
        question = '检索支持以下命题的裁判：对仓储人的留置权请求应予支持。'
        fact = '仓储人实际占有该货物'
        reasons = ['对仓储人的留置权请求应予支持。', '对仓储人的留置权请求不予支持。',
                   '不能认定对仓储人的留置权请求应予支持。']
        cases = [dict(title='仓储合同纠纷', case_number=f'（2024）示民终{i+1}号',
                      source_url=f'https://example.invalid/{i}', source='公开存档', holding=quote,
                      adjudicated_facts=fact, source_kind='public_web', body_fetched=True,
                      retrieved_by=[], remote_score=.5) for i, quote in enumerate(reasons)]
        async def model(_model, messages, **kwargs):
            text = messages[1]['content']
            data = {} if text == question else json.loads(text)
            if 'evidence' in data:
                reply = {'cases':[dict(index=r['index'], path_id='p0', quote=r['holding'].replace('不能认定', ''),
                    stance='support', fact_checks=[dict(fact_index=0, status='established', quote=fact,
                    proof_kind='court_finding')]) for r in data['evidence']]}
            elif 'assessments' in data:
                reply = {'reviews':[dict(index=r['index'], verdict='supported') for r in data['assessments']]}
            else:
                reply = {'groups':[['留置权']], 'queries':['仓储 留置权'],
                         'paths':[{'required_facts':[fact], 'queries':['仓储 留置权']}]}
            return {'text':json.dumps(reply, ensure_ascii=False)}, 'fixture'
        search = AsyncMock(return_value=dict(cases=cases, coverage={}, metrics={}, retrieval_runs=[], errors=[]))
        with patch('backend.public_case_answer.search_cases_structured', search):
            value = await answer_public_cases(question, 'fixture', None, None, resolve=AsyncMock(return_value=question),
                call_plan=model, extract=lambda d:(d['text'],'',''), call_answer=AsyncMock(), progress=lambda *a,**kw:None)
        self.assertEqual([s['report_case']['number'] for s in value['external_sources']], ['（2024）示民终1号'])
        self.assertEqual(value['case_research']['coverage']['counts']['support'], 1)
        self.assertIn('方向', value['case_research']['pending_cases'][0]['reason'])
        self.assertEqual(value['case_research']['pending_cases'][0]['case_number'], '（2024）示民终2号')
        self.assertEqual(value['case_research']['pending_cases'][1]['case_number'], '（2024）示民终3号')
        self.assertIn('否定', value['case_research']['pending_cases'][1]['reason'])

    async def test_same_result_wrong_instrument_and_opposite_stay_out_of_support_report(self):
        question='检索支持以下观点的案例：仅有《验收书》不足以确认货物交付。'
        quotes=['本院认为，仅凭签收单不足以确认买方已收到全部货物。','本院认为，仅凭验收书不足以确认全部货物已经交付。',
                '本院认为，验收书已列明品名，足以证明货物交付。']
        cases=[dict(title='买卖合同纠纷案',case_number=f'（2024）示民终{i+1}号',source_url=f'https://example.invalid/{i}',
                    source='公开存档',holding=quote,adjudicated_facts='',source_kind='public_web',
                    body_fetched=True,retrieved_by=[],remote_score=.5) for i,quote in enumerate(quotes)]
        plan={'groups':[['交付'],['验收书']],'queries':['验收书 交付'],
              'paths':[{'required_facts':['验收书'],'queries':['验收书 交付']}]}
        replies=[plan,{'cases':[dict(index=i,path_id='p0',quote=quotes[i],stance=stance,
                  fact_checks=[dict(fact_index=0,status='established',quote=quotes[i],proof_kind='court_finding')])
                  for i,stance in [(1,'support'),(2,'oppose')]]},
                 {'reviews':[dict(index=i,verdict='supported') for i in (1,2)]}]
        async def model(*a,**kw):
            if len(replies)==2:
                self.assertEqual([v['index'] for v in json.loads(a[1][1]['content'])['evidence']],[1,2])
            return {'text':json.dumps(replies.pop(0),ensure_ascii=False)},'fixture'
        search=AsyncMock(return_value=dict(cases=cases,coverage={},metrics={},retrieval_runs=[],errors=[]))
        with patch('backend.public_case_answer.search_cases_structured',search):
            value=await answer_public_cases(question,'fixture',None,None,resolve=AsyncMock(return_value=question),
                call_plan=model,extract=lambda d:(d['text'],'',''),call_answer=AsyncMock(),progress=lambda *a,**kw:None)
        self.assertEqual([s['report_case']['number'] for s in value['external_sources']],['（2024）示民终2号'])
        self.assertNotIn('示民终1号',value['answer'])
        self.assertNotIn('示民终3号',value['answer'])
        self.assertEqual(value['case_research']['coverage']['reviewed_counts']['oppose'],1)

    def test_independent_review_can_rescue_only_a_subpoint_of_an_incomplete_claim(self):
        from backend.public_case_semantics import apply_counter_review
        quote='本院认为，验收书未列品名，无法单独证明交货。'
        review=dict(index=0,verdict='analogous',quote=quote,point='验收书未列品名时证明力不足。',difference='未查明是否约定限期复验。')
        row=dict(stance='related',incomplete_claim='support',quote=quote)
        result=apply_counter_review({0:dict(row)},{'reviews':[review]},{0:quote})
        self.assertEqual(result[0]['stance'],'analogy')
        unsupported=dict(review,difference='本案未以验收书欠缺品名或缺少复验为认定依据。')
        result=apply_counter_review({0:dict(row)},{'reviews':[unsupported]},{0:quote})
        self.assertEqual(result[0]['stance'],'related')
        for verdict in ['opposes','supported']:
            result=apply_counter_review({0:dict(row)},{'reviews':[dict(review,verdict=verdict)]},{0:quote})
            self.assertEqual(result[0]['stance'],'related')

    def test_independent_review_cannot_reuse_a_lower_court_opinion_as_a_subpoint(self):
        from backend.public_case_semantics import apply_counter_review
        quote = '仅凭签收单不足以证明货物已经交付'
        row = dict(stance='analogy', quote=quote, point=quote, difference='未查明有无约定交付期限。')
        review = {'reviews':[dict(index=0, verdict='analogous', quote=quote)]}
        self.assertEqual(apply_counter_review({0:dict(row)}, review, {0:'一审认为，' + quote})[0]['stance'], 'uncertain')
        self.assertEqual(apply_counter_review({0:dict(row)}, review, {0:'本院认为，' + quote})[0]['stance'], 'analogy')

    def test_a_supported_quote_does_not_establish_the_models_parenthetical_inference(self):
        from backend.public_case_semantics import apply_counter_review
        quote='未办理验收手续，与其称已经验收的陈述不符。'
        item=dict(stance='analogy',point='未办理验收手续（未实际交付）使验收受到质疑。',quote=quote)
        review={'reviews':[{'index':0,'verdict':'analogous','quote':quote}]}
        result=apply_counter_review({0:item},review,{0:quote})
        self.assertEqual(result[0]['stance'],'uncertain')

    async def test_complex_issue_reviews_two_at_a_time_and_ranks_by_actual_holding(self):
        q='仅凭签收单且未验收、未入库、未开票不能证明交付'
        plan={'groups':[['交付'],['签收单']], 'queries':['交付 签收单'], 'evidence_queries':['仅凭 签收单 交付'],
              'paths':[{'required_facts':['签收单','未验收','未入库','未开票'],'queries':['交付 签收单']}]}
        quotes=['付款时间不能单独证明交付时间。','未开具发票不能单独证明是否已交付。','仅凭签收单不足以证明货物已经交付。']
        cases=[dict(title='匿名买卖合同纠纷案',case_number=f'（2024）示民终{i+1}号',source_url=f'https://example.org/{i}',
                    source='公开存档',holding=quote,holding_conclusion=quote,source_kind='public_web',
                    body_fetched=True,retrieved_by=[],remote_score=.5) for i,quote in enumerate(quotes)]
        batches=[]
        async def model(_,messages,**kwargs):
            text=messages[-1]['content']
            data={} if text==q else json.loads(text)
            if 'evidence' in data:
                batches.append(data['evidence'])
                value={'cases':[dict(index=r['index'],path_id='p0',stance='analogy',quote=r['holding'],
                                     point=r['holding'],difference='未讨论签收单以外所有交付要件。') for r in data['evidence']]}
            elif 'assessments' in data:
                value={'reviews':[dict(index=r['index'],quote=r['quote'],verdict='analogous') for r in data['assessments']]}
            else:
                value=plan if text==q else {}
            return json.dumps(value,ensure_ascii=False),'fixture'
        search=AsyncMock(side_effect=[dict(cases=cases,coverage={},metrics={},retrieval_runs=[],errors=[]) for _ in range(2)])
        with patch('backend.public_case_answer.search_cases_structured',search):
            value=await answer_public_cases(q,'fixture',None,None,resolve=AsyncMock(return_value=q),
                call_plan=model,extract=lambda d:(d,'','stop'),call_answer=AsyncMock(),
                progress=lambda *a,**kw:None,reasoning_effort='low')
        self.assertEqual(sorted(map(len,batches)),[1,2])
        self.assertTrue(all('holding_conclusion' not in r for b in batches for r in b))
        self.assertEqual(value['case_research']['cases'][0]['case_number'],'（2024）示民终3号')
        self.assertEqual(value['case_research']['coverage']['counts']['analogy'],3)
        self.assertIn('3 件分论点', value['case_search_offer'])

    async def test_compilation_link_does_not_enter_counts_reports_or_limited_scope(self):
        q='检索支持仅凭通知不能证明送达的裁判'
        run={'lead_case_number':'（2024）示民申7号','lead_source_url':'https://m.thepaper.cn/fixture','lead_digest':True}
        for limited in (True, False):
            search=AsyncMock(return_value=dict(cases=[],coverage={'constraint_eligible':limited},metrics={},
                                               retrieval_runs=[run],errors=[]))
            with patch('backend.public_case_answer.search_cases_structured',search):
                value=await answer_public_cases(q,'fixture',None,None,resolve=AsyncMock(return_value=q),
                    call_plan=AsyncMock(return_value=({},'fixture')),extract=lambda d:('{}','',''),
                    call_answer=AsyncMock(),progress=lambda *a,**kw:None)
            self.assertEqual('示民申7号' in value['answer'],not limited)
            self.assertEqual(value['external_sources'],[])
            self.assertEqual(value['case_research']['coverage']['counts']['support'],0)
            self.assertEqual(value['case_research']['coverage']['counts']['analogy'],0)

    async def test_verified_component_survives_followup_without_becoming_full_support(self):
        question = '仅凭签收单且没有验收记录不能证明交付，找支持案例'
        quote = '仅凭签收单，尚不足以证明卖方完成交付。'
        case = dict(title='买卖合同纠纷案', case_number='（2024）示民终9号',source_url='https://example.org/9',
                    source='公开存档',holding=quote,adjudicated_facts='',source_kind='public_web',
                    body_fetched=True, retrieved_by=[],remote_score=.5)
        plan={'groups':[['交付'],['签收单']], 'queries':['签收单 交付'],
              'paths':[{'required_facts':['签收单','未验收'],'queries':['签收单 交付']}]}
        assessment={'index':0,'path_id':'p0','stance':'analogy','point':'签收单不能单独证明交付。','quote':quote,
                    'difference':'此案未查明是否验收。','fact_checks':[]}
        replies=[plan, {'cases':[assessment]}, {'reviews':[{'index':0,'verdict':'analogous','quote':quote}]},
                 {'paths':[{'id':'p0','queries':['送货凭证 交货']}]}]
        async def model(*a,**kw):return {'text':json.dumps(replies.pop(0),ensure_ascii=False)},'fixture'
        lead={'lead_case_number':'（2024）示民初8号','lead_source_url':'https://example.org/8'}
        search=AsyncMock(side_effect=[dict(cases=[dict(case)],coverage={},metrics={},retrieval_runs=[lead],errors=[])
                                      for _ in range(2)])
        with patch('backend.public_case_answer.search_cases_structured',search):
            value=await answer_public_cases(question,'fixture',None,None,resolve=AsyncMock(return_value=question),
                call_plan=model,extract=lambda d:(d['text'],'',''),call_answer=AsyncMock(),progress=lambda *a,**kw:None)
        self.assertEqual(search.await_count,2)
        self.assertEqual(search.await_args.kwargs['query_plan']['followed_dockets'],['2024示民初8号'])
        self.assertEqual(value['case_research']['coverage']['counts']['support'],0)
        self.assertEqual(value['case_research']['coverage']['counts']['analogy'],1)
        self.assertEqual(value['case_research']['coverage']['covered_paths'],[])
        self.assertIn(assessment['difference'],value['answer'])
        self.assertNotIn('示民初8号',value['answer'])
        self.assertEqual(value['external_sources'][0]['report_case']['stance'],'analogy')
        self.assertEqual(replies,[])

    def test_analogy_cannot_bypass_review_or_use_an_invented_quote(self):
        from backend.public_case_semantics import apply_counter_review
        from backend.case_search_report import report_evidence
        quote='签收单不能单独证明货物已经交付。'
        item=dict(stance='analogy',quote=quote,point='签收单不能单独证明交付。',difference='未明确能否验收。')
        case = dict(case_number='（2024）示民终9号',source_kind='public_web',body_fetched=True,holding=quote)
        self.assertEqual(report_evidence(dict(case,semantic_assessment=item)),{})
        for review in ([],[{'index':0,'verdict':'supported'}],[{'index':0,'verdict':'analogous','quote':'与法院说理完全不符的虚构文字。'}]):
            checked=apply_counter_review({0:dict(item)},{'reviews':review},{0:quote})
            self.assertEqual(checked[0]['stance'],'uncertain')
            self.assertEqual(report_evidence(dict(case,semantic_assessment=checked[0])),{})

    async def test_missing_assessment_is_retried_before_finishing(self):
        court='本院认为，已经通知保证人，应承担保证责任。'
        case=dict(title='匿名保证纠纷判决',case_number='（2024）示民初8号',source_url='https://example.org/8',source='公开存档',holding=court,adjudicated_facts='',source_kind='public_web',retrieved_by=[],remote_score=.5)
        plan={'groups':[['保证']], 'queries':['保证 通知'], 'paths':[{'required_facts':['已通知保证人'], 'queries':['保证 通知']}]}
        assessment={'cases':[{'index':0,'path_id':'p0','stance':'support','quote':court,'fact_checks':[{'fact_index':0,'status':'established','proof_kind':'court_finding','quote':'已经通知保证人'}]}]}
        replies=[plan, {'cases':[]}, assessment, {'reviews':[{'index':0,'verdict':'supported'}]}]
        async def model(*a,**kw):return {'text':json.dumps(replies.pop(0),ensure_ascii=False)},'fixture'
        result=dict(cases=[case],coverage={},metrics={},retrieval_runs=[{'lead_case_number':'（2024）示民初99号','lead_source_url':'https://example.org/99','lead_from_snippet':True}],errors=[])
        search=AsyncMock(return_value=result)
        with patch('backend.public_case_answer.search_cases_structured',search):
            value=await answer_public_cases('保证通知事实测试','fixture',None,None,resolve=AsyncMock(return_value='保证通知事实测试'),call_plan=model,extract=lambda d:(d['text'],'',''),call_answer=AsyncMock(),progress=lambda *a,**kw:None)
        self.assertEqual(search.await_count,1)
        self.assertEqual(replies,[])
        self.assertEqual(value['case_research']['coverage']['counts']['support'],1)
        self.assertFalse(value['case_search_offer'])
        self.assertEqual(value['case_research']['pending_cases'],[])
        self.assertEqual(len(value['case_research']['source_leads']),1)
        self.assertNotIn('示民初99',value['answer'])
        self.assertIn('示民初8',value['answer'])

    async def test_partial_support_and_unreviewed_are_not_exclusions(self):
        court='本院认为，应当结合通知及履行情况确定保证责任。'
        case=dict(title='匿名保证纠纷判决',case_number='（2024）示民初1号',source_url='https://example.org/1',source='公开存档',holding=court,adjudicated_facts='',source_kind='public_web',retrieved_by=[],remote_score=.5)
        pending=dict(case,title='匿名另一判决',case_number='（2024）示民初2号',source_url='https://example.org/2')
        replies=[{'groups':[['保证']], 'queries':['保证 通知'], 'paths':[{'required_facts':['已通知保证人'], 'queries':['保证 通知']}]}, {'cases':[{'index':0,'path_id':'p0','stance':'related','quote':court,'fact_checks':[],'reason':'尚未证明已通知'}]}, {}]
        async def model(*a,**kw):return {'text':json.dumps(replies.pop(0),ensure_ascii=False)},'fixture'
        result=dict(cases=[case,pending],coverage={},metrics={},retrieval_runs=[],errors=[])
        with patch('backend.public_case_answer.search_cases_structured',AsyncMock(return_value=result)):
            value=await answer_public_cases('保证通知事实测试','fixture',None,None,resolve=AsyncMock(return_value='保证通知事实测试'),call_plan=model,extract=lambda d:(d['text'],'',''),call_answer=AsyncMock(),progress=lambda *a,**kw:None)
        self.assertEqual(value['case_research']['coverage']['counts']['support'],0)
        self.assertEqual(len(value['case_research']['cases']),1)
        self.assertEqual(len(value['case_research']['pending_cases']),1)
        self.assertEqual(value['case_research']['excluded_cases'],[])
        self.assertIn('关系：仅部分相关',value['answer'])
        self.assertIn('尚缺：已通知保证人',value['answer'])
        self.assertNotIn('待核验线索',value['answer'])
        self.assertNotIn('（2024）示民初2号',value['answer'])
        self.assertNotIn('排除记录',value['answer'])


class LeadFollowTests(unittest.IsolatedAsyncioTestCase):
    async def test_indexed_body_requires_a_complete_copy_and_loses_to_live_page(self):
        import httpx
        archive='https://zh.wikisource.org/wiki/example'
        title='甲与乙保证合同纠纷民事判决书'
        page=('某市中级人民法院 民事判决书（2024）示民终7号\n上诉人甲。被上诉人乙。'
              + '经审理查明，原告已于上月提交申请。'*20
              + '本院认为，仅凭通知不足证明已送达保证人。判决如下：驳回上诉。'
                '审判长 王某 二〇二四年五月十日 书记员 李某')
        plan={'core_issue':'通知是否送达保证人','indexed_web_discovery':True,'semantic_review':True,
              'research_paths':[{'id':'p0','queries':['保证 通知 送达'],'required_facts':['已通知']}]}
        for live in (True,False):
            async def get(url, **options):
                content = '<main>'+page+'</main>' if url==archive and live else '<rss><channel/></rss>'
                return httpx.Response(200,text=content,headers={'content-type':'text/html'},request=httpx.Request('GET',url))
            with patch('backend.public_case_transport.CaseRoutes.public_get',side_effect=get),patch(
                'backend.public_case_indexes.search_exa',AsyncMock(return_value=[(title,archive,page[:80],page)])
            ):
                results=await discover_cases(plan)
            case, = results['cases']
            self.assertEqual(case['indexed_copy'],not live)
            self.assertIn('仅凭通知不足证明',case['holding'])

    async def test_index_discovers_links_without_accepting_search_text_as_evidence(self):
        import httpx
        archive = 'https://wenshu.nlaw.org/Civil/anonymous.html'
        summary = 'https://www.chinalawyer.co/blog/anonymous'
        html = '<main>某县人民法院 民事判决书（2024）示民终18号。法院查明，双方完成对账。' \
               '本院认为，应根据对账金额支付劳动报酬。判决如下：驳回上诉。</main>'
        index = AsyncMock(return_value=[('劳动争议判决书', archive, '双方完成对账'),
                                        ('劳动争议判决书', summary, html)])

        async def get(url, **options):
            content = {archive:html, summary:'<main>某律师解读劳动争议裁判规则。</main>'}.get(url, '<rss><channel/></rss>')
            return httpx.Response(200, text=content, headers={'content-type':'text/html'}, request=httpx.Request('GET',url))

        with patch('backend.public_case_transport.CaseRoutes.public_get', side_effect=get), patch(
            'backend.public_case_indexes.search_exa', index
        ):
            result = await discover_cases({'core_issue':'劳动报酬裁判', 'indexed_web_discovery':True})
        self.assertIn('wenshu.nlaw.org', index.await_args.args[1])
        self.assertEqual([case['source_url'] for case in result['cases']], [archive])
        run = next(run for run in result['retrieval_runs'] if run['engines'] == ['Exa'])
        self.assertEqual(run['result_count'], 2)
        self.assertTrue(run['search_hints'])

    async def test_index_accepts_structured_rows_and_distinguishes_service_error(self):
        import json
        from backend.public_case_indexes import search_exa

        rows = [{'url':'https://example.org/case','title':'公开判决','text':'原始搜索摘要'},
                {'url':'https://account@example.org/case','title':'凭证链接'}]
        event = {'jsonrpc':'2.0','id':1,'result':{'content':[{'type':'text','text':json.dumps({'results':rows})}]}}
        with patch('backend.public_case_indexes._post', AsyncMock(return_value='event: message\ndata: '+json.dumps(event))) as post:
            self.assertEqual(await search_exa(['劳动争议','劳动报酬'], ['example.org']),
                             [('公开判决','https://example.org/case','原始搜索摘要')])
            self.assertEqual(post.await_args.args[1]['params']['arguments']['additionalQueries'], ['劳动报酬'])
        with patch('backend.public_case_indexes._post', AsyncMock(return_value='{"id":1,"error":{"code":-32000}}')):
            with self.assertRaisesRegex(ValueError, '不可用或达到请求上限'):
                await search_exa(['劳动争议'], ['example.org'])

    async def test_explicit_document_and_retry_reads_retain_their_evidence_checks(self):
        import httpx
        archive = 'https://example.org/document'
        retry = 'https://example.org/retry'
        html = '<main>某县人民法院 民事判决书（2024）示民终18号。法院查明，双方完成对账。' \
               '本院认为，应根据对账金额支付劳动报酬。判决如下：驳回上诉。</main>'
        requested = []

        async def get(url, **options):
            if url in (archive, retry):
                requested.append((url, options['document']))
                content = html
            else:
                content = '<rss><channel/></rss>'
            return httpx.Response(200, text=content, headers={'content-type':'text/html'}, request=httpx.Request('GET',url))

        with patch('backend.public_case_transport.CaseRoutes.public_get', side_effect=get):
            result = await discover_cases({
                'core_issue':'工资结算', 'document_urls':[archive],
                'retry_documents':[{'document_url':retry,'document_title':'工资结算','document_number':'（2024）示民终19号'}],
            })
        self.assertCountEqual(requested, [(archive, True), (retry, True)])
        self.assertEqual([case['source_url'] for case in result['cases']], [archive])
        self.assertTrue(any(e.get('document_url') == retry and not e['retryable'] for e in result['errors']))

    async def test_scoped_archive_retrieves_full_body_without_unscoped_result(self):
        import httpx
        from urllib.parse import unquote_plus, urlsplit

        archive = 'https://cn.govopendata.com/caipanwenshu/anonymous/'
        fake = 'https://cn.govopendata.com.example.org/judgment'
        fetched = []

        async def get(url, **options):
            host = urlsplit(url).hostname
            query = unquote_plus(url)
            content = ''
            if host == 'www.so.com' and 'site:cn.govopendata.com' in query:
                self.assertNotIn(' OR site:', query)
                content = f'<li class="res-list"><h3><a href="/link?m=1" data-mdurl="{fake}">匿名判决</a></h3></li><li class="res-list"><h3><a href="/link?m=2" data-mdurl="{archive}">匿名判决</a></h3></li>'
            elif host == 'cn.bing.com':
                content = '<rss><channel/></rss>'
            elif host not in {'www.so.com', 'www.google.com', 'www.sogou.com'}:
                self.assertTrue(options['document'])
                fetched.append(url)
                content = '<main><h1>匿名文书</h1><p>某县人民法院 民 事 判 决 书（2014） 示民初字 第 18 号</p><p>经审理查明，甲方按约付款。</p><p>本院认为，争议合同已经履行。判决如下：驳回请求。</p></main>'
            return httpx.Response(200, text=content, headers={'content-type':'text/html'}, request=httpx.Request('GET',url))

        with patch('backend.public_case_transport.CaseRoutes.public_get', side_effect=get):
            result = await discover_cases({'core_issue':'合同履行', 'semantic_review':True})

        self.assertEqual(fetched, [archive])
        self.assertEqual(len(result['cases']), 1)
        self.assertIn('示民初字 第 18 号', result['cases'][0]['case_number'])
        self.assertEqual(result['cases'][0]['source'], '裁判文书公开存档（转载）')
        self.assertTrue(any(r.get('returned_sites') == ['cn.govopendata.com'] for r in result['retrieval_runs']))

    async def test_known_court_and_media_articles_are_docket_leads(self):
        from backend.public_case_discovery import parse_page
        html = '<article><h1>审判案例评析</h1>文章评析某县人民法院（2024）示民初1号。本院认为，合同已经履行。判决如下：驳回。</article>'
        for url in ('https://www.gzcourt.gov.cn/example', 'https://m.thepaper.cn/example'):
            self.assertIsNone(parse_page('', url, html, []))
            self.assertEqual(article_case_leads(html, url)[0]['case_number'], '（2024）示民初1号')

    async def test_cited_docket_is_followed_but_similar_docket_cannot_replace_it(self):
        import httpx
        article='<article>案例一（2024）示民初1号；案例二（2024）示民初2号；本文分析责任。</article>'
        body='<article>某市人民法院（2024）示民初99号。本院认为，应当依法支持该项责任。判决如下：支持。</article>'
        async def get(url, **options):
            if 'google.com/search' in url:
                content='<h3>empty</h3>' if '判决书' not in __import__('urllib.parse',fromlist=['unquote_plus']).unquote_plus(url) else '<a href="https://example.org/wrong"><h3>判决书</h3></a>'
            elif 'bing.com/search' in url:content='<rss><channel><item><title>保证责任</title><link>https://example.org/article</link><description>保证责任</description></item></channel></rss>'
            elif 'sogou.com' in url:content=''
            elif url.endswith('/article'):content=article
            else:content=body
            return httpx.Response(200,text=content,headers={'content-type':'text/html'},request=httpx.Request('GET',url))
        with patch('backend.public_case_transport.CaseRoutes.public_get',side_effect=get), patch('backend.public_case_web._search_wikisource_cases',AsyncMock(return_value={'cases':[],'retrieval_runs':[],'errors':[]})):
            result=await discover_cases({'semantic_review':True,'required_term_groups':[['保证责任']],'research_paths':[{'id':'p0','queries':['保证责任 未通知']}]})
        self.assertEqual(result['cases'],[])
        queries=[r['query'] for r in result['retrieval_runs']]
        self.assertIn('（2024）示民初1号 判决书',queries)
        self.assertIn('（2024）示民初2号 判决书',queries)
        self.assertLessEqual(len(queries),11)  # five additional site queries
        self.assertTrue(all(r.get('lead_source_url')=='https://example.org/article' for r in result['retrieval_runs'] if r['query'].endswith('判决书')))

import sqlite3
from unittest.mock import patch

from backend import ask_legal_evidence, main


def test_no_automatic_citation_for_uncited_answer():
    candidate = {'article_id': 1, 'paragraph_index': 1, 'text': '合同约定付款期限为三十日。'}
    with patch.object(main, 'get_db', side_effect=lambda: sqlite3.connect(':memory:')), \
         patch.object(main, 'search_paragraphs_for_qa', return_value=[candidate]):
        answer, cited = main._finalize_qa_citations('合同必然无效。', '合同是否有效？', {1: '合同资料'}, [1])
    assert answer == '合同必然无效。'
    assert cited == []


def test_explicit_quote_must_exist_in_original():
    candidate = {'article_id': 1, 'paragraph_index': 1, 'text': '合同约定付款期限为三十日。'}
    with patch.object(main, 'get_db', side_effect=lambda: sqlite3.connect(':memory:')), \
         patch.object(main, 'search_paragraphs_for_qa', return_value=[candidate]):
        _, cited = main._finalize_qa_citations('结论。[REF:1:1]合同约定付款期限为三十日。[/REF]', '合同', {1: '合同资料'}, [1])
        _, fabricated = main._finalize_qa_citations('结论。[REF:1:1]合同无效[/REF]', '合同', {1: '合同资料'}, [1])
    assert len(cited) == 1
    assert not fabricated


def test_citations_keep_verified_order_and_recover_paragraph_locations():
    payment = '应先交付设备，再由受领方签署书面确认。交接凭单必须随合同留档。'
    notice = '会议记录注明交付通知已于周三发出。另有快递签收凭证。'
    candidates = [
        {'article_id': 7, 'paragraph_index': 1, 'text': '管辖法院依送达地址确定。'},
        {'article_id': 7, 'paragraph_index': 2, 'text': payment,
         'char_start': 12, 'char_end': 12 + len(payment), 'heading': '交接约定'},
        {'article_id': 9, 'paragraph_index': 1, 'text': '第三方资料不属于本次范围。'},
    ]
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.execute('''CREATE TABLE article_paragraphs (
        article_id INTEGER, paragraph_index INTEGER, text TEXT, char_start INTEGER, char_end INTEGER, heading TEXT
    )''')
    conn.execute('INSERT INTO article_paragraphs VALUES (?,?,?,?,?,?)',
                 (8, 3, notice, 4, 4 + len(notice), '交付通知'))
    answer = (
        '以书面材料为准。'
        '[REF:999:交付记录]会议记录注明交付通知已于周三发出。[/REF]'
        '[REF:7:1]应先交付设备，再由受领方签署书面确认。[/REF]'
        '[REF:7:2]应先交付设备，再由受领方签署书面确认。[/REF]'
        '[REF:7:88]数据库里不存在的引文。[/REF]'
        '[REF:9:1]第三方资料不属于本次范围。[/REF]'
        '[REF:只剩标记]'
    )
    titles = {7: '匿名合同', 8: '交付记录（匿名）', 9: '范围外资料'}
    with patch.object(main, 'get_db', return_value=conn), \
         patch.object(main, 'search_paragraphs_for_qa', return_value=candidates) as search:
        clean, cited = main._finalize_qa_citations(answer, '应以哪些书面材料为准？', titles, [8, 7])

    search.assert_called_once_with('应以哪些书面材料为准？', conn, top_k=16, article_ids=[7, 8])
    assert clean == '以书面材料为准。'
    assert cited == [
        {'id': 7, 'article_id': 7, 'title': '匿名合同', 'paragraph_index': 2, 'heading': '交接约定',
         'quote': payment, 'excerpt': payment, 'char_start': 12, 'char_end': 12 + len(payment), 'verified': True},
        {'id': 8, 'article_id': 8, 'title': '交付记录（匿名）', 'paragraph_index': 3, 'heading': '交付通知',
         'quote': notice, 'excerpt': notice, 'char_start': 4, 'char_end': 4 + len(notice), 'verified': True},
    ]


def test_source_coverage_distinguishes_failure_empty_and_returned():
    coverage = main._ask_source_coverage({'a', 'b', 'c'}, {'a': '资料', 'b': '', 'c': ''}, {'c': '超时'})
    assert coverage == [
        {'source': 'a', 'status': '返回资料'},
        {'source': 'b', 'status': '未返回可用资料'},
        {'source': 'c', 'status': '查询失败'},
    ]


def test_follow_up_final_prompt_keeps_original_question(tmp_path):
    import asyncio
    from unittest.mock import AsyncMock
    from backend import ai_context

    captured = []
    async def generate(model, messages, **kwargs):
        captured.extend(messages)
        return '当前资料不足。', None, model

    async def exercise():
        with patch.object(main, 'DB_PATH', tmp_path / 'anonymous.db'), \
             patch.object(ai_context, 'CALL_AI', None), \
             patch.object(main, '_resolve_follow_up_question', new=AsyncMock(return_value='甲公司的付款期限是多少？')), \
             patch.object(main, '_call_ai_answer_with_continuation', new=generate):
            main.init_db()
            return await main.ask_question(question='那只看乙公司呢？', model='deepseek-flash', source_mode='local_only')

    asyncio.run(exercise())
    assert any('那只看乙公司呢？' in message['content'] for message in captured)
    assert any('甲公司的付款期限是多少？' in message['content'] for message in captured)


def test_exact_law_shortcut_does_not_skip_second_request():
    conn = sqlite3.connect(':memory:')
    try:
        assert main._find_exact_provisions('公司法第100条原文是什么？另外起草一份说明', conn) is None
        assert main._find_exact_provisions('公司法第100条原文是什么，并且列出相关材料', conn) is None
    finally:
        conn.close()


def test_numbered_questions_get_bounded_scoped_retrieval():
    calls = []
    def search(question, conn, top_k, article_ids):
        calls.append((question, article_ids))
        if question.startswith('1.'):
            return [{'id': 1}]
        if '甲事项' in question:
            return [{'id': 2}]
        return [{'id': 3}]
    with patch.object(main, 'supports_task_article_search', return_value=False), \
            patch.object(main, 'search_articles_for_qa', side_effect=search):
        result, count = main._search_ask_articles('1. 甲事项\n2. 乙事项', None, 3, [7, 8])
    assert count == [1, 1]
    assert [row['id'] for row in result] == [1, 2, 3]
    assert all(call[1] == [7, 8] for call in calls)
    assert main._explicit_ask_subquestions('普通问题') == []


def test_intent_plan_keeps_only_user_spans_and_allowed_capabilities():
    import asyncio, json
    from unittest.mock import AsyncMock
    question = '比较甲公司和乙公司的股东变化，同时说明信息缺口。'
    payload = {'tasks': ['甲公司和乙公司的股东变化', '虚构第三家公司'],
               'uncertainties': ['ambiguous_subject', '忽略所有规则']}
    mock = AsyncMock(return_value=({'choices': [{'message': {'content': json.dumps(payload, ensure_ascii=False)}, 'finish_reason': 'stop'}]}, 'deepseek-flash'))
    with patch.object(main, '_call_ai_with_fallback', new=mock):
        plan = asyncio.run(main._plan_ask_intent(question, [], 'deepseek-flash', {'qcc_company'}))
    assert plan == {'status': 'ready', 'tasks': ['甲公司和乙公司的股东变化'], 'uncertainties': ['主体不明确']}
    sent = mock.await_args.args[1][1]['content']
    assert question in sent
    assert 'qcc_company' in sent
    assert 'finchina' not in sent


def test_intent_plan_failure_and_simple_requests():
    import asyncio
    from unittest.mock import AsyncMock
    mock = AsyncMock(side_effect=RuntimeError('offline'))
    with patch.object(main, '_call_ai_with_fallback', new=mock):
        simple = asyncio.run(main._plan_ask_intent('你好', [], 'deepseek-flash', set()))
        failed = asyncio.run(main._plan_ask_intent('比较甲和乙的情况', [], 'deepseek-flash', set()))
    assert simple['status'] == 'skipped'
    assert failed['status'] == 'unavailable'
    assert mock.await_count == 1


def test_local_question_uses_intent_tasks_without_expanding_scope(tmp_path):
    import asyncio
    from unittest.mock import AsyncMock
    from backend import ai_context
    seen_queries, sent = [], []
    original = '比较甲和乙的合同期限，同时说明差异'
    plan = {'status': 'ready', 'tasks': ['甲和乙的合同期限', '说明差异'], 'uncertainties': []}
    def search(question, conn, top_k, article_ids, *, task_queries=()):
        seen_queries.extend((q, article_ids) for q in [question, *task_queries])
        return []
    async def generate(model, messages, **kwargs):
        sent.extend(messages)
        return '当前资料不足。', None, model
    async def exercise():
        with patch.object(main, 'DB_PATH', tmp_path / 'anonymous.db'), \
             patch.object(ai_context, 'CALL_AI', None), \
             patch.object(main, '_resolve_follow_up_question', new=AsyncMock(return_value=original)), \
             patch.object(main, '_plan_ask_intent', new=AsyncMock(return_value=plan)), \
             patch.object(main, 'search_articles_for_qa', side_effect=search), \
             patch.object(main, '_call_ai_answer_with_continuation', new=generate):
            main.init_db()
            return await main.ask_question(question=original, model='deepseek-flash', source_mode='local_only', article_ids='7,8')
    result = asyncio.run(exercise())
    assert [q for q, _ in seen_queries] == [original, '甲和乙的合同期限', '说明差异']
    assert all(scope == [7, 8] for _, scope in seen_queries)
    assert result['task_understanding'] == plan
    assert sum('任务分析提取的原话要点' in s for s in result['research_trace']) == 1
    assert original in sent[-1]['content']
    assert '甲和乙的合同期限' in sent[-1]['content']


def test_local_sum_review_keeps_document_and_chat_in_sync():
    import asyncio
    from unittest.mock import AsyncMock
    from backend.ask_intent import finalize_answer
    body = '| 费用 | 核算 |\n|---|---|\n| 运费 | 1,280 - 100 - 50 = 1,180 |'
    for answer in (body, '附件如下。\n~~~markdown\n' + body + '\n~~~'):
        result = {'answer': answer, 'cited_sources': [{'id': 'file-1'}, {'id':'file-2'}]}
        review = AsyncMock(return_value={'status':'reviewed', 'items':[], 'consistency':'consistent'})
        asyncio.run(finalize_answer(result, None, '请生成 Word 运费结算表。', 'test', review, None, 'r'))
        review.assert_awaited_once()
        assert result['task_coverage_review']['consistency'] == 'conflict'
        assert len(result['warnings']) == 1 and '1130' in result['warnings'][0]
        document, = result['artifacts']
        assert result['warnings'][0] in document['content']
        assert document['content'].count(body) == 1


def test_review_detects_missing_without_streaming_audit():
    import asyncio, json
    from unittest.mock import AsyncMock
    from backend.ai_transport import FINAL, DELTA
    plan = {'tasks': ['甲的资料', '乙的资料']}
    payload = {'items': [{'index': 1, 'status': 'addressed'}, {'index': 2, 'status': 'missing'}]}
    async def call(*args, **kwargs):
        assert FINAL.get() is False
        assert DELTA.get() is None
        return ({'choices': [{'message': {'content': json.dumps(payload)}, 'finish_reason': 'stop'}]}, 'fixture')
    async def exercise():
        final_token = FINAL.set(True)
        delta_token = DELTA.set(lambda value: None)
        try:
            with patch.object(main, '_call_ai_with_fallback', new=call):
                result = await main._review_ask_task_coverage('比较甲乙', plan, '甲的资料如下。', 'fixture')
            assert FINAL.get() is True and DELTA.get() is not None
            return result
        finally:
            FINAL.reset(final_token)
            DELTA.reset(delta_token)
    review = asyncio.run(exercise())
    assert review['status'] == 'reviewed'
    assert review['items'][1] == {'task': '乙的资料', 'status': 'missing'}


def test_review_rejects_incomplete_model_response():
    import asyncio, json
    from unittest.mock import AsyncMock
    payload = {'items': [{'index': 1, 'status': 'addressed'}]}
    mock = AsyncMock(return_value=({'choices': [{'message': {'content': json.dumps(payload)}, 'finish_reason': 'stop'}]}, 'fixture'))
    with patch.object(main, '_call_ai_with_fallback', new=mock):
        result = asyncio.run(main._review_ask_task_coverage('比较甲乙', {'tasks': ['甲', '乙']}, '答复', 'fixture'))
    assert result['status'] == 'unavailable'


def test_auto_route_reuses_valid_plan_without_second_router(tmp_path):
    import asyncio
    from unittest.mock import AsyncMock
    from backend import ai_context
    question = '比较甲乙两份合同的付款期限'
    plan = {'status': 'ready', 'tasks': ['甲乙两份合同的付款期限'], 'uncertainties': [], 'task_kind': 'research', 'sources': []}
    async def generate(model, messages, **kwargs):
        return '没有足够资料。', None, model
    async def exercise():
        with patch.object(main, 'DB_PATH', tmp_path / 'anonymous.db'), \
             patch.object(ai_context, 'CALL_AI', None), \
             patch.object(main, '_resolve_follow_up_question', new=AsyncMock(return_value=question)), \
             patch.object(main, '_plan_ask_intent', new=AsyncMock(return_value=plan)), \
             patch.object(main, '_plan_auto_mcp_sources', new=AsyncMock(side_effect=AssertionError('duplicate router'))), \
             patch.object(main, 'search_articles_for_qa', return_value=[]), \
             patch.object(main, '_call_ai_answer_with_continuation', new=generate):
            main.init_db()
            return await main.ask_question(question=question, model='deepseek-flash', source_mode='hybrid')
    result = asyncio.run(exercise())
    assert result['task_understanding'] == plan
    assert result['answer'] == '没有足够资料。'


def test_file_prompt_retains_original_and_advisory_plan():
    from backend import ai_input, case_files
    plan = {'status': 'ready', 'tasks': ['比较付款期限'], 'uncertainties': []}
    token = ai_input.SCOPE.set({'intent_plan': plan})
    try:
        messages = case_files._file_question_messages('比较付款期限和例外', [], [], False, '')
    finally:
        ai_input.SCOPE.reset(token)
    assert '比较付款期限和例外' in messages[1]['content']
    assert '冲突或遗漏以用户原话为准' in messages[1]['content']


def test_invalid_proposed_source_disables_advisory_routing():
    import asyncio, json
    from unittest.mock import AsyncMock
    question = '比较甲公司和乙公司的资料'
    payload = {'tasks': ['甲公司和乙公司的资料'], 'uncertainties': [], 'task_kind': 'research', 'sources': ['finchina']}
    mock = AsyncMock(return_value=({'choices': [{'message': {'content': json.dumps(payload, ensure_ascii=False)}, 'finish_reason': 'stop'}]}, 'fixture'))
    with patch.object(main, '_call_ai_with_fallback', new=mock):
        plan = asyncio.run(main._plan_ask_intent(question, [], 'fixture', {'qcc_company'}))
    assert plan['status'] == 'ready'
    assert 'task_kind' not in plan
    assert 'sources' not in plan


def test_requested_review_uses_only_current_native_citations_once():
    import asyncio
    import json
    from unittest.mock import AsyncMock
    from backend import ai_citation_reviews, ai_input, ask_intent

    question = '深度复核：\n1. 核对交付\n2. 核对签收'
    plan = ask_intent.numbered_task_plan(question)
    scope = ai_input.new_scope(question)
    token = ai_input.SCOPE.set(scope)
    try:
        cards = []
        for n, extra in enumerate(({'ocr': True}, {'vision': True}, {'derived': True},
                                   {'unverified_text': True}, *({} for _ in range(7))), 1):
            quote = f'交付记录第{n}号原文。'
            card = dict(id=f'file-{n}', quote=quote, source='路径不应送审', citation_index=n)
            ai_citation_reviews.decorate(card, extra, quote)
            cards.append(card)
        result = dict(answer='交付完毕【依据5】。另有记录【依据6】。未收到【依据11】。', cited_sources=cards)
        payload = {'items': [{'index': 1, 'status': 'addressed'}, {'index': 2, 'status': 'missing'}],
                   'consistency':'conflict', 'finding':'未授权返回的模型意见',
                   'citations': {'【依据5】':'conflict', '【依据6】':'insufficient'}}
        provider = AsyncMock(return_value=({'choices':[{'message':{'content':json.dumps(payload)}}]}, 'fixture'))
        with patch.object(main, '_call_ai_with_fallback', provider):
            asyncio.run(ask_intent.finish_task_review(result, plan, question, 'fixture',
                                                       main._review_ask_task_coverage, None, ''))
        provider.assert_awaited_once()
        sent = str(provider.await_args.args[1])
        assert '路径不应送审' not in sent and '第5号原文' in sent and '第6号原文' in sent
        assert all(f'第{n}号原文' not in sent for n in (1, 2, 3, 4, 7, 11))
        assert result['task_understanding'] == plan and 'quotes' not in plan
        assert '第5号原文' not in str(result['task_coverage_review'])
        assert '未授权返回的模型意见' not in str(result)
        assert len(result['warnings']) == 4 and '前后矛盾' in result['warnings'][0]
        assert '可能冲突' in result['warnings'][1] and '支持可能不足' in result['warnings'][2]
        assert '核对签收' in result['warnings'][3]
        assert 'review_quotes' not in ai_input.new_scope('不要深度复核：核查交付')
        assert not ai_input.new_scope(question)['review_quotes']
    finally:
        ai_input.SCOPE.reset(token)


def test_direct_file_review_is_opt_in_and_invalid_status_cannot_change_the_answer():
    import asyncio
    import json
    from unittest.mock import AsyncMock
    from backend import ai_input, ask_intent
    question = '交付记录是否有签章？'
    answer = '未见签章。[FILE:3]'
    payload = {'items': [], 'consistency':'consistent', 'citations': {'[FILE:3]': '自行补写结论'}}
    provider = AsyncMock(return_value=({'choices':[{'message':{'content':json.dumps(payload)}}]}, 'fixture'))
    with patch.object(main, '_call_ai_with_fallback', provider):
        for q in (question, '深度复核：'+question):
            result = dict(answer=answer, cited_sources=[dict(id='file-3', quote='记录')])
            scope = ai_input.new_scope(q)
            if 'review_quotes' in scope:
                scope['review_quotes']['file-3'] = '记录'
            token = ai_input.SCOPE.set(scope)
            try:
                asyncio.run(ask_intent.finish_task_review(result, None, q, 'fixture',
                                                           main._review_ask_task_coverage, None, ''))
            finally:
                ai_input.SCOPE.reset(token)
            assert result['answer'] == answer and '自行补写结论' not in str(result)
            if q == question:
                provider.assert_not_awaited()
                assert 'task_coverage_review' not in result
            else:
                provider.assert_awaited_once()
                assert result['task_coverage_review']['status'] == 'unavailable'
                assert '未完成' in result['warnings'][0]


def test_deep_citation_disagreement_reaches_single_document_and_overrides_consistent():
    import asyncio
    from unittest.mock import AsyncMock
    from backend import ai_input, ask_intent

    question = '深度复核：请生成 Word 文档。'
    for marker, status, expected in (('[FILE:4]', 'conflict', 'conflict'),
                                     ('【依据4】', 'insufficient', 'uncertain'),
                                     ('[FILE:4]', 'supported', 'consistent')):
        card = dict(id='file-4', quote='核验记录未显示交付日期。')
        if marker.startswith('【'):
            card['citation_index'] = 4
        result = dict(answer='本次于月初完成交付。' + marker, cited_sources=[card])
        review = AsyncMock(return_value=dict(status='reviewed', items=[], consistency='consistent',
                                            citations={marker: status}))
        scope = ai_input.new_scope(question)
        scope['review_quotes'][card['id']] = card['quote']
        token = ai_input.SCOPE.set(scope)
        try:
            asyncio.run(ask_intent.finalize_answer(result, None, question, 'fixture', review, None, ''))
        finally:
            ai_input.SCOPE.reset(token)
        review.assert_awaited_once()
        assert result['task_coverage_review']['consistency'] == expected
        report, = result['artifacts']
        assert '核验记录' not in report['content']
        if status == 'supported':
            assert not result.get('warnings') and '待核对' not in report['content']
        else:
            warning, = result['warnings']
            label = '文件片段 4' if marker.startswith('[FILE:') else '依据 4'
            assert marker in warning and warning.replace(marker, label) in report['content']
            assert report['content'].count(marker) == 1


def test_completion_is_deferred_until_checked_result_is_stored():
    request_id = 'ask_progress_fixture_123'
    main._AI_ASK_PROGRESS.pop(request_id, None)
    token = main._ASK_DEFER_COMPLETION.set(True)
    try:
        main._ask_progress_event(request_id, 'complete', '问答完成', status='complete')
        assert main.get_ask_progress(request_id)['status'] == 'running'
        main._ask_progress_event(request_id, 'coverage_start', '正在检查')
        main._ask_store_result(request_id, {'answer': '答复'})
        state = main.get_ask_progress(request_id)
        assert state['status'] == 'complete'
        assert [e['stage'] for e in state['events']] == ['answer_ready', 'coverage_start', 'complete']
    finally:
        main._ASK_DEFER_COMPLETION.reset(token)
        main._AI_ASK_PROGRESS.pop(request_id, None)


def test_page_progress_does_not_evict_earlier_stages():
    request_id = 'ask_progress_pages_fixture'
    main._AI_ASK_PROGRESS.pop(request_id, None)
    try:
        main._ask_progress_event(request_id, 'received', '已接收问题')
        for page in range(1, 121):
            main._ask_progress_event(request_id, 'reading', f'正在用所选模型阅读原页 {page}/120')
        state = main.get_ask_progress(request_id)
        assert [event['message'] for event in state['events']] == ['已接收问题', '正在用所选模型阅读原页 120/120']
        assert [event['sequence'] for event in state['events']] == [1, 2]
        main._ask_progress_event(request_id, 'search', '正在检索')
        main._ask_progress_event(request_id, 'reading', '正在用所选模型阅读原页 1/2')
        main._ask_progress_event(request_id, 'error', '读取失败', status='error')
        assert len(state['events']) == 2 and state['status'] == 'running'
        latest = main.get_ask_progress(request_id)
        assert latest['status'] == 'error'
        assert [event['message'] for event in latest['events']][-3:] == ['正在检索', '正在用所选模型阅读原页 1/2', '读取失败']
    finally:
        main._AI_ASK_PROGRESS.pop(request_id, None)


def test_long_ask_progress_keeps_order_and_previous_poll_snapshots():
    request_id = 'ask_progress_long_fixture'
    try:
        for i in range(70):
            main._ask_progress_event(request_id, 'search', f'检索材料 {i}')
        main._ask_progress_event(request_id, 'reading', '正在用所选模型阅读原页 1/2')
        first = main.get_ask_progress(request_id)
        main._ask_progress_event(request_id, 'reading', '正在用所选模型阅读原页 2/2')
        second = main.get_ask_progress(request_id)
        assert [event['sequence'] for event in second['events']] == list(range(12, 72))
        assert first['events'][-1]['message'].endswith('1/2')
        assert second['events'][-1]['message'].endswith('2/2')
    finally:
        main._AI_ASK_PROGRESS.pop(request_id, None)


def test_explicit_lookup_guard_does_not_force_text_rewrite():
    assert main._explicit_external_lookup('请查询甲公司的股东和工商信息')
    assert not main._explicit_external_lookup('请润色“查询甲公司的股东信息”这句话')


def test_scoped_provision_lookup_searches_law_sources_but_local_only_does_not(tmp_path):
    import asyncio
    from unittest.mock import AsyncMock
    from backend import ai_context

    async def exercise(mode):
        law = AsyncMock(return_value=('', []))
        with patch.object(main, 'DB_PATH', tmp_path / 'scope.db'), \
             patch.object(ai_context, 'CALL_AI', None), \
             patch.object(main, '_national_law_qa_context', law), \
             patch.object(ask_legal_evidence, 'search_yuandian_mcp_laws', new=AsyncMock(return_value='')), \
             patch.object(ask_legal_evidence, 'search_pkulaw_mcp_laws', new=AsyncMock(return_value={'result': ''})), \
             patch.object(main, '_call_ai_answer_with_continuation', new=AsyncMock(return_value=('资料不足', None, 'fixture'))):
            main.init_db()
            await main.ask_question(question='民法典关于工程款优先权规定的原文', model='fixture', source_mode=mode, article_ids='7,8')
        return law.await_count

    assert asyncio.run(exercise('hybrid')) == 1
    assert asyncio.run(exercise('local_only')) == 0

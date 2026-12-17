"""Anonymous regression cases for chronology dates, duplicate display and evidence."""
import copy
import json

from openpyxl import load_workbook
from docx import Document

from backend.case_timeline import (
    artifacts, collapse_events, date_bounds, duplicate_groups, grounded_event,
    numeric_claims_supported, ordered,
)
from backend.case_workflows import public_job
from backend.timeline_presentation import fishbone_pdf, presentation


def event(index, quote, date, description, actors='甲公司', **fields):
    source = {'id': str(index), 'path': f'匿名材料{index}.txt', 'sha256': 'hash',
              'locator': '第1段', 'chunk_index': 0, 'text': quote,
              'party': '原告方' if index == 1 else '被告方'}
    proposal = {'source_id': str(index), 'quote': quote, 'date_text': date,
                'description': description, 'actors': actors, 'topic': '事项'}
    row = grounded_event(proposal, [source])
    assert row is not None
    return {**row, **fields}


def duplicated_accounts():
    one = '2025年3月6日，甲公司向乙公司支付合同价款10000元。'
    two = '2025 年 03 月 06 日，甲公司向乙公司支付合同价款10000元。'
    first = event(1, one, '2025年3月6日', '起诉状记载，' + one)
    second = event(2, two, '2025 年 03 月 06 日', '民事起诉状记载，' + two)
    return first, second


def test_date_normalization_keeps_source_precision_and_rejects_inference():
    for text in ('2025年3月6日', '2025 年 03 月 06 日', '2 0 2 5 年 0 3 月 0 6 日', '２０２５年３月６日',
                 '2025-03-06', '2025/3/6', '2025/3/6日', '2025年3/6',
                 '2025/3月6日', '2025.3.6', '二〇二五年三月六日'):
        assert date_bounds(text)['sort_start'] == '2025-03-06'
        assert date_bounds(text)['date_precision'] == 'day'
    assert date_bounds('2024 年 2 月')['sort_end'] == '2024-02-29'
    assert date_bounds('2025年')['date_precision'] == 'year'
    assert date_bounds('2025年3月6日至2025年3月8日')['date_precision'] == 'range'
    for text in ('2025年2月30日', '次日', '2025年3月初', '2025年3月6日后', '3月6日'):
        assert date_bounds(text)['date_precision'] == 'unknown'

    quote = '甲公司于２０２５ 年 ０３ 月 ０６ 日向乙公司支付合同价款10000元。'
    aligned = event(1, quote, '2025年3月6日', '甲公司于2025年3月6日支付合同价款10000元')
    assert aligned['date_text'] == '２０２５ 年 ０３ 月 ０６ 日'
    assert aligned['evidence'][0]['quote'] == quote
    separated = '甲公司于2 0 2 5 年 0 3 月 0 6 日支付合同价款10000元。'
    assert event(3, separated, '2025年3月6日', '甲公司支付合同价款10000元')['date_text'] == '2 0 2 5 年 0 3 月 0 6 日'
    separated = '甲公司于２０２５／０３／０６支付合同价款10000元。'
    assert event(4, separated, '2025年3月6日', '甲公司支付合同价款10000元')['date_text'] == '２０２５／０３／０６'
    separated = '甲公司于2025年3/6日支付合同价款10000元。'
    assert event(5, separated, '2025年3月6日', '甲公司支付合同价款10000元')['date_text'] == '2025年3/6日'
    assert numeric_claims_supported('2025年3月6日支付10000元', quote)
    assert not numeric_claims_supported('2025年3月6日支付100元', quote)
    assert not numeric_claims_supported('支付2025.3元', '于2025年3月付款。')
    assert numeric_claims_supported('2025年3月付款', '2025年3月6日付款。')
    assert not numeric_claims_supported('2025年2月1日签约', '2025年2月签约。')
    assert not numeric_claims_supported('支付28元', '2025年2月签约。')
    assert not numeric_claims_supported('支付1元', '2025年2月1日签约。')
    assert not numeric_claims_supported('支付30元', '2025年2月30日签约。')
    assert numeric_claims_supported('2025年2月30日签约', '原文写明2025年2月30日签约。')
    wrong = event(2, quote, '2025年3月7日', '甲公司向乙公司支付合同价款10000元')
    assert not wrong['date_text']
    assert '未采用' in wrong['date_warning']


def test_duplicate_projection_retains_records_sources_and_review_identity():
    first, second = duplicated_accounts()
    original = copy.deepcopy([first, second])
    # Historical dates are recalculated at read time without rewriting the record.
    second.update(sort_start='', sort_end='', date_precision='unknown',
                  date_warning='日期不确定，保留原始表述；不补写具体日期。')
    job = {'kind': 'timeline', 'timeline_events': [first, second], 'timeline_issues': []}
    public = public_job(job)
    assert len(public['timeline_events']) == 2
    assert len(public['timeline_duplicate_groups']) == 1
    assert all(row['sort_start'] == '2025-03-06' for row in public['timeline_events'])
    assert second['sort_start'] == ''
    projection = collapse_events([first, second])
    assert len(projection) == 1
    assert {ref['path'] for ref in projection[0]['evidence']} == {'匿名材料1.txt', '匿名材料2.txt'}
    assert set(projection[0]['duplicate_event_ids']) == {first['id'], second['id']}
    assert [first['description'], second['description']] == [row['description'] for row in original]


def test_context_qualifier_requires_identical_quote_and_keeps_more_specific_description():
    quote = '2024年5月8日，甲公司与乙公司负责人就案涉合同进行了结算并确认欠款5000元。'
    shorter = event(1, quote, '2024年5月8日', '2024年5月8日甲公司与乙公司负责人进行了结算并确认欠款5000元')
    longer = event(2, quote, '2024年5月8日', '2024年5月8日甲公司与乙公司负责人就案涉合同进行了结算并确认欠款5000元')
    rows = collapse_events([shorter, longer])
    assert len(rows) == 1
    assert rows[0]['description'] == longer['description']
    assert len(rows[0]['evidence']) == 2
    # A similar summary backed by different text is not enough to identify one occurrence.
    different = event(3, quote.replace('案涉合同', '案涉借款'), '2024年5月8日', longer['description'])
    assert len(collapse_events([shorter, different])) == 2


def test_same_document_delivery_across_pleadings_and_evidence_list(tmp_path):
    date = '2025年4月8日'
    action = '被告工作人员向原告提供'
    title = '《房屋测量成果报告》'
    fact = action + '甲测量技术有限公司出具的' + title
    full = fact + '，载明房屋的实测面积为85.72㎡；原告据此主张存在面积误差。'
    brief = action + '测量公司出具的' + title + '，载明房屋实测面积及误差比。'
    quote = date + '，' + fact + '，载明房屋的实测面积为85.72㎡。'
    spaced = '2025 年 04 月 08 日'
    rows = [
        event(1, quote, date, full, actors='', topic='提供测量报告'),
        event(2, quote.replace(date, spaced).replace('技术', '技\n术'), spaced, brief,
              actors='', topic='提供测量报告', sort_start='', date_precision='unknown'),
        event(3, '证明目的：' + date + '，' + action + '了' + title + '。', date,
              '证据清单显示，' + action + title, actors='被告工作人员', topic='报告交接'),
    ]
    for row, name in zip(rows, ['要素式起诉状.docx', '民事起诉状.pdf', '证据清单.xlsx']):
        row['party'] = row['evidence'][0]['party'] = '原告方'
        row['evidence'][0]['path'] = name
    original = copy.deepcopy(rows)
    job = {'kind': 'timeline', 'timeline_events': rows}
    group, = public_job(job)['timeline_duplicate_groups']
    assert group[0] == rows[0]['id'] and set(group) == {row['id'] for row in rows}
    displayed, = collapse_events(list(reversed(rows)))
    assert displayed['description'] == full
    assert len(displayed['evidence']) == 3
    artifacts(job, tmp_path, formats={'md', 'json'})
    output = (tmp_path / '事实经过.md').read_text()
    assert '共 1 项事件' in output and full in output
    assert all(row['evidence'][0]['path'] in output for row in rows)
    assert len(json.loads((tmp_path / '时间轴核验底稿.json').read_text())['timeline_events']) == 3
    assert rows == original


def test_pleading_and_list_match_the_specific_transaction_not_other_same_day_actions():
    date = '2025年4月8日'
    first = event(1, '甲公司于' + date + '向乙公司支付货款5000元。', date, '甲公司向乙公司支付货款5000元')
    proof = '证明目的：' + date + '，甲公司向乙公司转账支付了5000元货款。'
    second = event(2, proof, date, '证据目录载明，甲公司向乙公司支付5000元货款', actors='', party='待确认')
    assert len(collapse_events([first, second])) == 1
    for old, new in [('乙公司', '丙公司'), ('货款', '定金'), ('5000', '5001'),
                     ('转账', '再次转账'), ('转账', '拟转账'), ('转账', '未转账')]:
        other = event(3, proof.replace(old, new), date, second['description'].replace(old, new),
                      actors='', party='待确认')
        assert not duplicate_groups([first, other]), new


def test_pleading_form_prose_and_pdf_layout_recover_three_facts_with_seven_citations(tmp_path):
    signed, measured = '2024年6月8日', '2025年7月9日'
    pay = '原告向被告分期交齐全部购房款480,000元，被告向原告出具了相应金额的收款收据'
    delivery = '同时将房屋交付原告使用，并登记为不动产所有权人'
    purchase = '原告以480,000元的总价向被告购买坐落于示例路甲苑2栋'
    units = '401（约定建筑面积30.5㎡）、402（约定建筑面积29.5㎡）'
    terms = '的商品房，双方约定房屋总建筑面积为60.0㎡。'
    form = ('合同订立时间：' + signed + '\n房屋位置：示例路甲苑2栋401-402号\n'
            '房屋面积：约定总建筑面积60.0㎡\n房屋单价：8000元/㎡\n总价：480000元。')
    report = '被告工作人员向原告提供某公司出具的《测绘成果报告》，载明实测面积'
    detail = '分别为30.0㎡、29.0㎡，实测总建筑面积为59.0㎡。'

    def record(index, kind, quote, summary, date=signed):
        row = event(index, quote, date, summary, actors='', party='原告方', category=kind)
        row['evidence'][0].update(path='诉状.docx' if index % 2 else '要素表.docx',
                                  locator=f'第{index}段', party='原告方')
        return row

    rows = [
        record(1, '履行付款', signed + '，' + pay + '，' + delivery + '。',
               '原告主张其向被告分期交齐全部购房款480000元，被告出具收据，' + delivery),
        record(2, '履行付款', signed + '，' + pay + '。', pay.replace('出具了', '出具')),
        record(4, '合同订立', signed + '，' + purchase + units + terms, purchase + '401、402' + terms),
        record(6, '合同订立', form, '材料记载' + form.replace('\n', '，')),
        record(3, '合同订立', signed + '，' + purchase + units.replace('㎡）', '）\n㎡') + terms,
               '原告以480000元总价向被告购买案涉两套商品房，约定总建筑面积60.0㎡。'),
        record(5, '沟通通知', measured + '，' + report + detail.replace('㎡、', '\n、\n㎡\n').replace('㎡。', '。'),
               '原告主张' + report + '及实测总建筑面积59.0㎡。', measured),
        record(8, '沟通通知', measured + '，' + report + detail,
               report + '及实测总建筑面积59.0㎡。', measured),
    ]
    expected = {frozenset(r['id'] for r in group) for group in (rows[:2], rows[2:5], rows[5:])}
    assert set(map(frozenset, duplicate_groups(rows))) == expected
    for row in rows:
        # The model can include the other act on this day or omit same-file edges.
        row['duplicate_candidates'] = [r['id'] for r in rows if r['evidence'][0]['path'] != row['evidence'][0]['path']]
    original = copy.deepcopy(rows)
    job = {'kind': 'timeline', 'timeline_events': rows}
    assert set(map(frozenset, public_job(job)['timeline_duplicate_groups'])) == expected
    cards = {r['category']: r for r in collapse_events(rows[::-1])}
    assert len(cards) == 3
    assert delivery in cards['履行付款']['description']
    assert cards['沟通通知']['description'].startswith('原告主张')
    assert sorted(len(row['evidence']) for row in cards.values()) == [2, 2, 3]
    artifacts(job, tmp_path, formats={'xlsx', 'json'})
    book = load_workbook(tmp_path / '事实经过表.xlsx')
    assert book['事实经过'].max_row == 4 and book['原文依据'].max_row == 8
    audit = json.loads((tmp_path / '时间轴核验底稿.json').read_text())
    assert len(audit['timeline_events']) == 7
    assert rows == original


def test_contract_with_same_total_must_still_identify_the_same_property_and_parties():
    date = '2024年6月8日'
    text = '原告以480000元的总价向被告购买坐落于示例路甲苑2栋401、402的商品房，约定总建筑面积60.0㎡。'
    form = ('合同订立时间：' + date + '；买受人：原告；出卖人：被告；房屋位置：示例路甲苑2栋401-402号；'
            '约定总建筑面积60.0㎡；总价：480000元。')
    first = event(1, date + text, date, text, actors='', category='合同订立')
    for old, new in [('', ''), ('402', '403'), ('甲苑', '乙苑'), ('480000', '490000'),
                     ('60.0', '61.0'), ('买受人：原告', '买受人：丙公司'), ('订立', '未订立')]:
        body = form.replace(old, new)
        other = event(2, body, date, body, actors='', category='合同订立', party='原告方')
        first['duplicate_candidates'] = [other['id']]
        other['duplicate_candidates'] = [first['id']]
        assert bool(duplicate_groups([first, other])) == (not old), new


def test_identical_report_titles_and_amounts_do_not_override_identifiers_or_objects():
    day = '2024年6月8日'
    for detail, different in [('报告编号A001', '报告编号B001'), ('甲楼面积100平方米', '乙楼面积100平方米')]:
        fact = '甲公司向乙公司提供《检测报告》，载明' + detail + '。'
        other = fact.replace(detail, different)
        left = event(1, day + fact, day, fact)
        right = event(2, day + other, day, other, party='原告方')
        left['duplicate_candidates'] = [right['id']]
        right['duplicate_candidates'] = [left['id']]
        assert not duplicate_groups([left, right])


def test_layout_alignment_is_unique_bounded_and_never_rewrites_the_quote():
    text = '前文。\n２０２５ 年 ４ 月 ８ 日，甲公司向乙公司支\n付货款１２，０００元。后文。'
    source = {'id':'1', 'path':'证据清单.docx', 'sha256':'hash',
              'locator':'表格第一行', 'chunk_index':0, 'text':text}
    proposal = {'source_id':'1', 'description':'甲公司向乙公司支付货款12000元',
                'quote':'2025年4月8日，甲公司向乙公司支付货款12000元。', 'date_text':'2025年4月8日'}
    assert grounded_event(proposal, [source]) is None  # manual entry still requires exact text
    row = grounded_event(proposal, [source], align_layout=True)
    assert row['evidence'][0]['quote'] == text[4:-3]
    assert row['date_text'] == '２０２５ 年 ４ 月 ８ 日'
    one = event(1, '甲公司于2025年4月8日，向乙公司支付货款1.2万元。', '2025年4月8日',
                '甲公司向乙公司支付货款1.2万元', party='待确认')
    assert len(collapse_events([row, one])) == 1
    for body in [text + text, text.replace('支', '未支'), text.replace('１２', '２'), text.replace('１２', '１\t２')]:
        assert grounded_event(proposal, [{**source,'text':body}], align_layout=True) is None


def test_legacy_rejected_date_can_only_join_an_explicitly_dated_identical_sentence():
    date = '2024年8月9日'
    fact = '甲公司向乙公司提供《房屋测绘报告》，载明房屋面积85.72㎡。'
    quote = date + '，' + fact
    first = event(1, quote, date, fact)
    longer = '起诉状记载甲公司向乙公司提供《房屋测绘报告》，载明房屋实测面积及误差比。'
    legacy = event(2, quote.replace('年', ' 年 ') + '面积误差比为5%。',
                   '2024年8月10日', longer, party='原告方')
    assert legacy['date_text'] == '' and '未采用' in legacy['date_warning']
    row, = collapse_events([first, legacy])
    assert row['id'] == first['id'] and len(row['evidence']) == 2
    assert not legacy['date_text'] and not collapse_events([legacy])[0]['date_text']
    for other in [event(3, quote + '次日退款。', '次日', longer, party='原告方'),
                  event(4, quote, '', longer, party='原告方'),
                  event(5, quote + '2024年8月11日复测。', '2024年8月10日', longer, party='原告方'),
                  event(6, quote.replace('85.72', '86.72'), '2024年8月10日', longer, party='原告方')]:
        assert not duplicate_groups([first, other])


def test_document_name_alone_cannot_merge_distinct_occurrences():
    date = '2025年4月8日'
    fact = '甲公司向乙公司提供丙公司出具的《验收报告》，载明工程面积500平方米。'
    first = event(1, date + fact, date, fact)
    second = event(2, date + fact, date, '甲公司向乙公司提供《验收报告》。', party='原告方')
    assert len(collapse_events([first, second])) == 1
    for old, new in [('乙公司', '丁公司'), ('提供', '寄送'), ('提供', '另行提供'), ('提供', '未提供'),
                     ('丙公司', '丁公司'), ('500', '600'), ('验收报告', '结算报告'),
                     ('，载明', '，并支付工程款，载明')]:
        different = fact.replace(old, new)
        other = event(3, date + different, date, different, party='原告方')
        assert not duplicate_groups([first, other]), new
    assert not duplicate_groups([first, {**second, 'party': '被告方'}])
    assert not duplicate_groups([first, {**second, 'origin': 'manual'}])
    assert not duplicate_groups([first, {**second, 'review_status': 'amended'}])
    assert not duplicate_groups([first, second], {second['id']})
    apples = '甲公司与乙公司签订《采购合同》，约定采购苹果。'
    oranges = apples.replace('苹果', '橙子')
    assert not duplicate_groups([event(1, date + apples, date, apples),
                                 event(2, date + oranges, date, oranges, party='原告方')])


def test_payment_table_source_attribution_does_not_duplicate_the_same_statement():
    date = '2025年9月1日'
    quote = f'{date}，甲公司向乙公司支付10元，购买配件。'
    spaced_date = '2025 年 09 月 01 日'
    spaced_quote = quote.replace(date, spaced_date)
    rows = [
        event(1, quote, date, '付款情况表中记载，' + quote),
        event(2, spaced_quote, spaced_date, '答辩人付款情况表显示：' + spaced_quote),
        event(3, quote, date, '被告的付款情况表载明' + quote),
        event(4, quote, date, '甲公司答辩状付款表中记载' + quote),
        event(5, quote, date, quote.replace('，购买', '，说明为购买')),
    ]
    original = copy.deepcopy(rows)

    timeline = public_job({'kind': 'timeline', 'timeline_events': rows})
    assert len(timeline['timeline_duplicate_groups']) == 1
    assert set(timeline['timeline_duplicate_groups'][0]) == {row['id'] for row in rows}
    assert len(timeline['timeline_events']) == len(rows)
    projection, = collapse_events(rows)
    assert {ref['path'] for ref in projection['evidence']} == {row['evidence'][0]['path'] for row in rows}
    assert {ref['quote'] for ref in projection['evidence']} == {quote, spaced_quote}
    assert rows == original


def test_same_day_payment_table_remains_separate_for_different_transactions():
    date = '2025年9月1日'
    first_payment = f'{date}，甲公司向乙公司付款10元。'
    second_payee = f'{date}，甲公司向丙公司付款10元。'
    second_payment = f'{date}，甲公司另向乙公司付款10元。'
    quote = first_payment + second_payee + second_payment
    rows = [
        event(1, quote, date, '付款情况表记载，' + first_payment),
        event(2, quote, date, '答辩人付款情况表记载，' + second_payee),
        event(3, quote, date, '被告付款情况表记载，' + second_payment),
        # A summary that omits “另” still cites a different payment row.
        event(4, second_payment, date, '被告付款情况表记载，' + first_payment),
    ]
    assert not duplicate_groups(rows)
    assert len(collapse_events(rows)) == len(rows)
    # A statement can contain two word-for-word identical transfers.
    repeated = copy.deepcopy(rows[0])
    repeated['id'] = 'another-payment'
    repeated['evidence'][0]['locator'] = '第2行'
    assert not duplicate_groups([rows[0], repeated])


def test_distinct_or_uncertain_occurrences_and_user_reviews_are_not_collapsed():
    first, second = duplicated_accounts()
    assert len(collapse_events([first, second])) == 1
    cases = []
    cases.append(event(3, '2025年3月7日，甲公司向乙公司支付合同价款10000元。',
                       '2025年3月7日', '2025年3月7日，甲公司向乙公司支付合同价款10000元。'))
    cases.append(event(4, first['evidence'][0]['quote'], '2025年3月6日',
                       '2025年3月6日，甲公司未向乙公司支付合同价款10000元。'))
    cases.append(event(5, '2025年3月6日，甲公司向乙公司支付合同价款20000元。',
                       '2025年3月6日', '2025年3月6日，甲公司向乙公司支付合同价款20000元。'))
    cases.append(event(6, first['evidence'][0]['quote'], '2025年3月6日', first['description'], actors='乙公司'))
    cases.append({**second, 'date_text': '次日', 'original': {**second['original'], 'date_text': '次日'}})
    cases.append({**second, 'origin': 'manual'})
    cases.append({**second, 'review_status': 'amended', 'review_note': '人工修改'})
    cases.append({**second, 'review_status': 'excluded'})
    cases.append({**second, 'description': second['description'] + '（人工补充）'})
    for candidate in cases:
        assert not duplicate_groups([first, candidate])
    assert not duplicate_groups([first, second], {first['id']})

    # One passage can describe two separate actions even on the same day.
    quote = '2025年3月6日，甲公司签订采购合同，并向乙公司支付合同价款10000元。'
    contract = event(7, quote, '2025年3月6日', '甲公司于2025年3月6日签订采购合同')
    payment = event(8, quote, '2025年3月6日', '甲公司于2025年3月6日支付合同价款10000元')
    assert not duplicate_groups([contract, payment])
    assert len(ordered([payment, contract])) == 2


def test_word_and_pdf_copies_of_a_dated_period_keep_both_citations():
    for date, spaced in [('2024年', '2024 年'), ('2024年8月', '2024 年 8 月')]:
        fact = '项目通过联合验收，主管部门审核通过。'
        quote = date + fact
        first = event(1, '前期材料已提交；' + quote + '后续交付日期待定。', date, fact, actors='')
        second = event(2, spaced + fact, spaced, fact, actors='')
        for row, name in ((first, '卷一/验收情况.docx'), (second, '卷一/验收情况.pdf')):
            row['party'] = row['evidence'][0]['party'] = '待确认'
            row['evidence'][0]['path'] = name
        projection, = collapse_events([first, second])
        assert len(projection['evidence']) == 2
        assert projection['date_precision'] in ('year', 'month')
        assert not duplicate_groups([first, second], [second['id']])
        overlapping = copy.deepcopy(second)
        overlapping['evidence'][0]['quote'] += '后续事项见附件。'
        assert len(duplicate_groups([first, overlapping])) == 1
        for path, passage in [('卷二/验收情况.pdf', spaced + fact),
                              ('卷一/其他报告.pdf', spaced + fact),
                              ('卷一/验收情况.pdf', spaced + '另一标段通过联合验收。')]:
            other = copy.deepcopy(second)
            other['evidence'][0].update(path=path, quote=passage)
            assert not duplicate_groups([first, other])


def test_different_case_types_and_page_markers_use_the_same_rule():
    examples = [
        ('2023年4月2日，甲公司与乙公司签订买卖合同。', '签订买卖合同'),
        ('2023年4月2日，甲公司解除与乙公司的劳动合同。', '解除劳动合同'),
        ('2023年4月2日，甲公司车辆与乙公司车辆发生碰撞。', '车辆发生碰撞'),
    ]
    for quote, action in examples:
        first = event(1, '【第1页】' + quote, '2023年4月2日', '甲公司' + action)
        second = event(2, '【第5页】' + quote, '2023年4月2日', '甲公司' + action)
        assert len(collapse_events([first, second])) == 1
        different_quote = quote.replace('乙公司', '丙公司')
        other = event(3, different_quote, '2023年4月2日', '甲公司' + action)
        assert not duplicate_groups([first, other])


def test_exports_and_preview_collapse_duplicates_but_audit_keeps_both(tmp_path):
    first, second = duplicated_accounts()
    job = {'kind': 'timeline', 'timeline_events': [first, second], 'timeline_issues': [],
           'export_options': {'style': 'table', 'include_evidence': True}}
    rows, refs, _ = presentation(job['timeline_events'], job['export_options'])
    assert len(rows) == 1 and len(refs) == 2
    artifacts(job, tmp_path, formats={'md', 'json', 'docx', 'xlsx', 'svg'})
    assert '共 1 项事件' in (tmp_path / '事实经过.md').read_text()
    audit = json.loads((tmp_path / '时间轴核验底稿.json').read_text())
    assert len(audit['timeline_events']) == 2
    assert len(audit['timeline_duplicate_groups']) == 1
    sheet = load_workbook(tmp_path / '事实经过表.xlsx')
    assert sheet['事实经过'].max_row == 2
    assert sheet['原文依据'].max_row == 3
    assert len(Document(tmp_path / '事实经过表.docx').tables[0].rows) == 2
    fishbone_pdf(job['timeline_events'], {'原告方': 'client', '被告方': 'other'}, tmp_path / '双侧.pdf')
    import fitz
    with fitz.open(tmp_path / '双侧.pdf') as doc:
        text = ''.join(page.get_text() for page in doc).replace(' ', '')
        assert '共1项事件' in text
        assert '匿名材料1.txt' in text and '匿名材料2.txt' in text

    conflicted = [{**row, '_timeline_no_group': True} for row in job['timeline_events']]
    assert len(presentation(conflicted)[0]) == 2

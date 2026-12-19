import sqlite3
from contextlib import closing

import pytest

from backend.ask_local_search import search_articles_for_qa


class RecordingConnection(sqlite3.Connection):
    def execute(self, statement, parameters=()):
        self.statements.append((statement, parameters))
        return super().execute(statement, parameters)


@pytest.fixture
def article_db():
    with closing(sqlite3.connect(':memory:', factory=RecordingConnection)) as conn:
        conn.row_factory = sqlite3.Row
        conn.statements = []
        conn.executescript('''
            CREATE TABLE articles (
                id INTEGER PRIMARY KEY, title TEXT, summary TEXT, content TEXT,
                source_url TEXT, source_filename TEXT, created_at TEXT
            );
        ''')
        yield conn


def add_articles(conn, articles):
    conn.executemany('''
        INSERT INTO articles VALUES (?, ?, ?, ?, '', '', '2026-01-01')
    ''', articles)


def test_task_retrieval_allocates_existing_slots_across_distinct_topics(article_db):
    question = ('结合已有合同关系说明违约责任适用、合同履行和违约损害赔偿事实，'
                '同时分析留置权及实际施工人对发包人索款。')
    lien = '分析留置权是否成立'
    builder = '实际施工人对发包人索款'
    add_articles(article_db, [
        (i, '合同履行和违约损害赔偿', '说明法律依据', '合同履行和违约损害赔偿事实，合同关系。')
        for i in range(1, 18)
    ] + [
        (18, '留置权', '', '留置权与标的物，占有。'),
        (19, '实际施工人', '', '实际施工人能否向发包人索款。'),
        (20, '匿名裁判', '留置权', '法院裁判理由和证据材料。'),
    ])

    before = search_articles_for_qa(question, article_db, top_k=3)
    assert {row['id'] for row in before}.isdisjoint({18, 19})
    article_db.statements.clear()
    after = search_articles_for_qa(question, article_db, top_k=3, task_queries=[lien, builder, '说明法律依据'])

    assert len(after) == 3
    assert {row.get('task_query') for row in after} == {lien, builder, None}
    assert {row['id'] for row in after} >= {18, 19}
    assert len(article_db.statements) == 1
    sql, parameters = article_db.statements[0]
    assert len(parameters) <= 20 * 3 + 1
    plan = sqlite3.Connection.execute(article_db, 'EXPLAIN QUERY PLAN ' + sql, parameters)
    assert [row['detail'] for row in plan].count('SCAN articles') == 1


def test_task_retrieval_preserves_scope_and_exact_provisions(article_db):
    question = '给出公司法第100条原文，并检索留置权的规则。'
    target_provision = '第一百条 匿名目标条文。\n（一）子项。'
    add_articles(article_db, [
        (1, '公司法', '', '前序条文。\n' * 1500 + target_provision + '\n第一百零一条 下一条。'),
        (2, '留置权', '', '第一百条 同号无关条文。\n第一百零一条 下一条。\n'
         + '匿名排版填充。\n' * 1500 + '留置权担保请求的证据。'),
        (3, '留置权司法解释', '', '范围外留置权原文。'),
    ])
    result = search_articles_for_qa(question, article_db, top_k=2, article_ids=[1, 2],
                                    task_queries=['公司法第100条原文', '留置权的规则'])

    assert {row['id'] for row in result} == {1, 2}
    assert next(row['content'] for row in result if row['id'] == 1) == target_provision
    assert '留置权担保请求的证据' in next(row['content'] for row in result if row['id'] == 2)
    assert search_articles_for_qa(question, article_db, article_ids=[], task_queries=['留置权']) == []


def test_summary_only_hit_does_not_get_task_attribution(article_db):
    add_articles(article_db, [(1, '一般资料', '留置权', '与该法律命题无关的正文。')])

    result = search_articles_for_qa('补查留置权的材料', article_db, task_queries=['留置权'])

    assert result[0]['id'] == 1
    assert 'task_query' not in result[0]


def test_older_sqlite_uses_the_legacy_search_once(article_db, monkeypatch):
    add_articles(article_db, [(1, '留置权', '', '留置权与标的物。')])
    question = '补查留置权的材料'
    expected = search_articles_for_qa(question, article_db)
    article_db.statements.clear()
    monkeypatch.setattr(sqlite3, 'sqlite_version_info', (3, 34, 1))

    assert search_articles_for_qa(question, article_db, task_queries=['留置权']) == expected
    assert len(article_db.statements) == 1
    assert 'MATERIALIZED' not in article_db.statements[0][0]


def test_exact_provisions_preserve_title_version_selection_and_each_location(article_db):
    from backend import main
    from backend.legal_provisions import _legal_provision_numbers, exact_provision_requests

    assert exact_provision_requests('《示例法》第四百七十九条、第四百八十条、第五百四十三条之规定原文') == [
        ('示例法', 479), ('示例法', 480), ('示例法', 543)]

    article_db.execute('''CREATE TABLE article_paragraphs (
        article_id INTEGER, paragraph_index INTEGER, char_start INTEGER, char_end INTEGER)''')
    text = '第一条 甲。\n\n第二条 乙。\n（一）补充。\n\n第三条 丙。\n\n第三条之一 附加条。'
    nested = '第2条 解释文字。'
    add_articles(article_db, [
        (1, '中华人民共和国示例法（2024修正）', '', text),
        (2, '关于适用〈示例法〉的解释', '', nested),
        (3, '示例法实务解读', '', '第一条 解读中的转述。'),
        (4, '示例法（2020修正）', '', '第一条 旧版。'),
    ])
    for i, paragraph in enumerate(text.split('\n\n'), 1):
        offset = text.index(paragraph)
        article_db.execute('INSERT INTO article_paragraphs VALUES (1,?,?,?)',
                           (i, offset, offset + len(paragraph)))

    question = '《示例法》第一条、2条至第3条及《关于适用《示例法》的解释》第二条原文'
    assert _legal_provision_numbers(question) == [1, 2, 3]
    for scope in (None, [], [1, 3], [2, 3]):
        assert main._find_exact_provisions(question, article_db, scope) is None
    for bad in ('第1条、4条', '第3条至第1条', '第1条至99999条', '第1条第一款', '第1条并分析'):
        assert main._find_exact_provisions(f'《示例法》{bad}原文', article_db, [1]) is None
    assert main._find_exact_provisions('《示例法（2020修正）》第一条原文', article_db)['id'] == 4
    assert main._find_exact_provisions('《示例法》第一条原文', article_db, [3]) is None
    match = main._find_exact_provisions(question, article_db, [1, 2, 3])
    result = main._exact_provision_response(match, 'fixture', 'local_only')
    cards = result['cited_sources']
    assert [c['article_id'] for c in cards] == [1, 1, 1, 2]
    assert [c['paragraph_index'] for c in cards[:3]] == [1, 2, 3]
    assert [c['quote'] for c in cards] == text.split('\n\n')[:3] + [nested]
    for card in cards:
        original = text if card['id'] == 1 else nested
        assert card['quote'] == original[card['char_start']:card['char_end']]
    assert '附加条' not in result['answer'] and '旧版' not in result['answer']


def test_empty_article_selection_does_not_expand_to_all_articles(article_db):
    from backend.ask_local_search import search_paragraphs_for_qa

    add_articles(article_db, [(1, '试验文书', '', '约定条款。')])
    assert search_articles_for_qa('试验文书', article_db, article_ids=[]) == []
    assert search_paragraphs_for_qa('试验文书', article_db, article_ids=[]) == []
    assert not article_db.statements


def test_visible_quotes_exclude_catalog_summary_cut_text_and_other_records():
    from backend.ask_citations import visible_article_text

    first = '【相关文章1】[22]《试验文书》\n摘要：文末尾款。\n正文节选：先付首期。\n文末尾款。'
    second = '【相关文章2】[23]《试验文书》\n正文：\n文末尾款。'
    shown = {'local_articles': [first.rsplit('\n', 1)[0] + '\n'],
             'kb_catalog': [second], 'approved_knowledge': ['核验依据：[REF:24:3]另一原文。[/REF]']}
    visible = visible_article_text({'seen_sections': shown}, articles=[{'id': 22}, {'id': 23}],
                                   parts=[first, second], approved=[
                                       dict(article_id=24, paragraph_index=3, quote='另一原文。'),
                                       dict(article_id=24, paragraph_index=4, quote='另一原文。'),
                                   ])
    assert dict(visible) == {22: [(None, '先付首期。\n')], 24: [(3, '另一原文。')]}
    paragraphs = {(22, n): {'text': '同一句话。'} for n in (1, 2)}
    shown = {'article_paragraphs': ['[REF:22:1]《试验文书》\n同一句话。\n[REF:22:2]《试验文书》\n']}
    visible = visible_article_text({'seen_sections': shown}, article_id=22, paragraphs=paragraphs)
    assert dict(visible) == {22: [(1, '同一句话。')]}


def test_repeated_words_in_an_unnumbered_excerpt_cannot_prove_a_paragraph(article_db):
    from backend.ask_citations import _locate

    article_db.executescript("""
        CREATE TABLE article_paragraphs (article_id, paragraph_index, text, char_start, char_end, heading);
        INSERT INTO article_paragraphs VALUES (22, 1, '记录一。同一句话。', 0, 9, ''),
                                              (22, 2, '记录二。同一句话。', 10, 19, '');
    """)
    candidate = dict(article_id=22, paragraph_index=2, text='记录二。同一句话。')
    citation = dict(article_id=22, paragraph_index=2, excerpt='同一句话。')
    assert not _locate(article_db, [candidate], citation, {22: [(None, '记录一。同一句话。')]})
    assert not _locate(article_db, [], citation, {22: [(1, '记录一。同一句话。')]})
    assert _locate(article_db, [], citation, {22: [(2, candidate['text'])]})['paragraph_index'] == 2


def test_unmarked_lines_must_be_whole_unique_visible_and_in_one_paragraph(article_db):
    from backend.article_paragraphs import rebuild_article_paragraphs
    from backend.ask_citations import _locate_joined_lines

    article_db.execute("""CREATE TABLE article_paragraphs (
        article_id, paragraph_index, text, char_start, char_end, heading, created_at)""")
    first, second, third = '甲乙签收文件。', '收到货物 90 箱。', '另外十箱尚未送达。'
    body = '\n'.join((first, second, third))
    quote = second + '\n' + third
    joined = second + third

    def check(claim, shown=None, source=body, offsets=None, **attrs):
        article_db.execute("INSERT OR REPLACE INTO articles (id, content) VALUES (22, ?)", (source,))
        rebuild_article_paragraphs(article_db, 22, source)
        if offsets is not None:
            article_db.execute("UPDATE article_paragraphs SET char_start=?, char_end=?", offsets)
        return _locate_joined_lines(article_db, dict(article_id=22, excerpt=claim, **attrs),
                                    {22: [(None, body)] if shown is None else shown})

    for claim in (quote, joined):
        result = check(claim)
        assert result['paragraph_index'] == 1 and result['text'] == quote
    for wrong in (joined[1:], joined[:-1], joined.replace(' ', ''), first + third, joined[:3] + '\n' + joined[3:]):
        assert not check(wrong)
    assert not check(joined, paragraph_index=1)
    for offsets in [(None, len(body)), (0, None), (1, len(body))]:
        assert not check(joined, offsets=offsets)
    assert not check(joined, [(1, body)])
    assert not check(joined, [(None, second), (None, third)])
    assert not check(joined, [(None, body[:-1])])
    assert not check(joined, source=body + '末句。')
    assert not check(joined, source=body + '\n' + quote)
    assert not check(joined, source=body + '\n' + '尾' * 32768)
    split = second + '\n\n' + third
    assert not check(joined, [(None, split)], source=split)


def test_kb_checks_visible_original_and_flags_citation_mismatches(tmp_path, monkeypatch):
    import asyncio
    from backend import ai_context, main

    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'anonymous.db')
    monkeypatch.setattr(ai_context, 'CALL_AI', None)
    main.init_db()
    terms = '资料2记载，甲合同约定应支付货款100元。'
    other = '会议在周末举行。'
    with closing(main.get_db()) as db:
        for n, body in [(1, other), (2, terms + '\n\n' + '文字' * 180 + '尾款协议。')]:
            db.execute("""INSERT INTO articles(id,title,content,source_type,created_at)
                          VALUES (?, ?, ?, 'file', '2026-01-01')""", (n, f'资料{n}', body))
            main.rebuild_article_paragraphs(db, n, body)
        db.commit()

    async def ask(reply, *, single=False):
        async def generate(model, messages, **options):
            assert terms in messages[-1]['content'] and other not in messages[-1]['content']
            return reply, None, model
        monkeypatch.setattr(main, '_call_ai_answer_with_continuation', generate)
        args = dict(question='甲合同约定金额？', model='deepseek-flash', memory_enabled=False)
        if single:
            return await main.ask_article_question(article_id=2, **args)
        return await main.ask_question(source_mode='local_only', article_ids='1,2', **args)

    annotated = terms.replace('资料2', '《资料2》')
    result = asyncio.run(ask(f'约定付款100元。[REF:2:1]{annotated}[/REF]', single=True))
    assert result['cited_sources'][0]['quote'] == terms
    for wrong in (annotated.replace('100', '200'), annotated.replace('资料2', '资料1')):
        result = asyncio.run(ask(f'约定付款。[REF:2:1]{wrong}[/REF]', single=True))
        assert not result['cited_sources'] and result['warnings']
    for single in (False, True):
        good = asyncio.run(ask(f'约定付款100元。[REF:2:1]{terms}[/REF]', single=single))
        assert not good['warnings'] and good['cited_sources'][0]['quote'] == terms
        claim = asyncio.run(ask(f'甲方已支付货款100元。[REF:2:1]{terms}[/REF]', single=single))
        assert claim['cited_sources'][0]['verified'] and '待核实' in ''.join(claim['warnings'])
        for wrong in [f'[REF:1:1]{other}[/REF]', '[REF:2:1]已经支付款项。[/REF]',
                      '[REF:2:2]' + '文字' * 180 + '捏造的尾句。[/REF]']:
            result = asyncio.run(ask('已付款。' + wrong, single=single))
            assert not result['cited_sources'] and result['warnings']

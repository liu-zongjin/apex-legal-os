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

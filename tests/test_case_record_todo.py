"""Record-to-todo integration uses a disposable database and anonymous records."""
from unittest.mock import AsyncMock

from tests.case_manager_fixture import case_manager_client


def test_record_sync_is_distinct_idempotent_and_preserves_text(tmp_path):
    ai = AsyncMock(return_value=({'choices':[{'message':{'content':'核对案件材料'}}]}, 'fixture'))
    client, get_db = case_manager_client(tmp_path / 'test.db', ai_call=ai)
    with get_db() as db:
        db.executescript("""
            INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES
                (1,'匿名案件','2026-01-01','2026-01-01'),(2,'另一案件','2026-01-01','2026-01-01');
            INSERT INTO research_projects(id,case_id,name,created_at,updated_at)
            VALUES(1,1,'匿名研究','2026-01-01','2026-01-01');
            INSERT INTO research_case_ledgers(id,project_id,title,content,created_at,updated_at)
            VALUES(1,1,'相同标题','<p>第一段</p><p>第二段 &amp; 原文</p>','2026-01-01','2026-01-01');
            INSERT INTO research_case_memo_entries(id,project_id,title,content,created_at,updated_at)
            VALUES(1,1,'相同标题','备忘录原文','2026-01-01','2026-01-01');
        """)
    url = '/api/case-manager/cases/1/records/ledger/1/todo'
    first = client.post(url).json()
    assert first['existing'] is False and first['title'] == '核对案件材料'
    with get_db() as db:
        row = db.execute('SELECT notes,remind_at FROM case_manager_todos').fetchone()
        assert tuple(row) == ('第一段\n第二段 & 原文','')
        db.execute("UPDATE case_manager_todos SET notes='用户修改' WHERE id=?",(first['id'],))
    second = client.post(url).json()
    assert second['existing'] and second['id'] == first['id']
    other = client.post('/api/case-manager/cases/1/records/memo/1/todo').json()
    assert other['id'] != first['id']
    assert client.post('/api/case-manager/cases/2/records/ledger/1/todo').status_code == 404
    with get_db() as db:
        assert db.execute('SELECT notes FROM case_manager_todos WHERE id=?',(first['id'],)).fetchone()[0] == '用户修改'
        assert db.execute('SELECT COUNT(*) FROM case_manager_todos').fetchone()[0] == 2
    ai.side_effect = RuntimeError('unavailable')
    with get_db() as db:
        db.execute("""INSERT INTO research_case_ledgers(id,project_id,title,content,created_at,updated_at)
                      VALUES(2,1,'备用标题','完整内容','2026-01-01','2026-01-01')""")
    fallback = client.post('/api/case-manager/cases/1/records/ledger/2/todo').json()
    assert fallback['fallback'] and fallback['title'] == '备用标题'

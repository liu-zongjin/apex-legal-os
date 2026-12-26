"""Offline transfer formats for the paired phone. No file paths, profiles or audit history."""
import asyncio
import hashlib
import re

from starlette.exceptions import HTTPException


def case_index():
    from .main import get_db
    from .database import read_snapshot
    with read_snapshot(get_db), get_db() as conn:
        return read_cases(conn)


def read_cases(conn):
    from .case_manager import case_record_plain_text

    # Read a consistent projection for search. A child of a deleted series
    # must not remain visible merely because its own status is still active.
    rows = conn.execute("""
        SELECT c.id,c.title,c.memo,c.source_status,p.source_status AS parent_status
        FROM case_manager_cases c LEFT JOIN case_manager_cases p ON c.parent_series_id=p.id
        WHERE COALESCE(c.source_status, 'active') IN ('active','archived')
          AND (COALESCE(c.case_kind,'ordinary')<>'series_child' OR p.source_status IN ('active','archived'))
        ORDER BY c.pinned DESC,c.updated_at DESC,c.id DESC""")
    cases = {
        r['id']: dict(id=r['id'], title=r['title'], archived='archived' in (r['source_status'], r['parent_status']),
                      notes=case_record_plain_text(r['memo'] or ''), todos=[], client=[], opponent=[],
                      case_number=[], court=[]) for r in rows
    }
    for cid, group, name in conn.execute(
            'SELECT case_id,party_group,name FROM case_manager_parties ORDER BY case_id,sort_order,id'):
        if cid in cases and name:
            cases[cid]['client' if group == 'client' else 'opponent'].append(name)
    for cid, number, court in conn.execute(
            'SELECT case_id,case_no,court FROM case_manager_case_numbers ORDER BY case_id,sort_order,id'):
        if cid in cases:
            if number:
                cases[cid]['case_number'].append(number)
            if court:
                cases[cid]['court'].append(court)
    for cid, title, date in conn.execute("""
            SELECT case_id,todo_title,remind_at FROM case_manager_todos
            WHERE COALESCE(status,'pending')!='completed' ORDER BY remind_at,id"""):
        if cid in cases:
            cases[cid]['todos'].append(' '.join(filter(None, [(date or '')[:10], title])))
    for cid, title, content in conn.execute("""
            WITH projects AS (
              SELECT id,case_id,ROW_NUMBER() OVER (PARTITION BY case_id ORDER BY updated_at DESC,id DESC) AS n
              FROM research_projects WHERE case_id IS NOT NULL
            ), entries AS (
              SELECT p.case_id,e.title,e.content,ROW_NUMBER() OVER (PARTITION BY p.case_id
                ORDER BY COALESCE(NULLIF(e.happened_at,''),e.created_at) DESC,e.id DESC) AS pos
              FROM projects p JOIN research_case_memo_entries e ON e.project_id=p.id WHERE p.n=1
            ) SELECT case_id,title,content FROM entries WHERE pos<=5 ORDER BY case_id,pos"""):
        if cid in cases:
            text = case_record_plain_text(content or '')
            note = ' · '.join(filter(None, [title, text]))
            cases[cid]['notes'] = '\n\n'.join(filter(None, [cases[cid]['notes'], note]))
    for case in cases.values():
        for field in ('case_number', 'court', 'client', 'opponent'):
            case[field] = '、'.join(dict.fromkeys(case[field]))
    return sorted(cases.values(), key=lambda case: case['archived'])


async def accept(workspace, item):
    identity = item.get('id')
    kind, data = item.get('kind'), item.get('data')
    if not isinstance(identity, str) or not re.fullmatch('[a-f0-9]{32}', identity) or not isinstance(data, dict):
        raise HTTPException(422, '手机记录格式无效。')
    # A re-pair can recover the same pending receipt, even if the earlier
    # acknowledgement was lost. A different computer cannot consume it.
    key = hashlib.sha256(f'{workspace}:{identity}'.encode('ascii')).hexdigest()
    if kind in ('case', 'case_note', 'todo'):
        from .phone_case_inbox import apply_case_item
        return await asyncio.to_thread(apply_case_item, key, kind, data), ('cases', 'reminders')
    if kind in ('link', 'article'):
        from .phone_article_inbox import apply_article_item
        return await apply_article_item(key, kind, data), ('articles',)
    raise HTTPException(422, '此类记录暂不支持离线同步。')

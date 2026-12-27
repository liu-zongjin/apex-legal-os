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


# Only these columns travel to the disconnected browser. The desktop snapshot
# also hydrates client profiles, audit changes, court integrations and file links.
_DETAIL_ROWS = {
    'parties': ('party_group,role,name', 'sort_order,id'),
    'case_numbers': ('number_type,case_no,court,handler_contact,first_filing_at,'
                     'first_judgment_served_at,second_filing_at,second_judgment_effective_at', 'sort_order,id'),
    'todos': ('todo_title,remind_at,notes,status,completed_at,recurrence', "status='completed',remind_at,id"),
    'hearings': ('reminder_type,hearing_at,location,case_no,court,court_contact,party_contact,notes',
                 'hearing_at DESC,id DESC'),
    'preservations': ('preservation_type,asset_content,start_at,deadline_at,period_years,renewal_court,notes',
                      'deadline_at DESC,id DESC'),
    'appeals': ('appeal_type,start_at,deadline_at,period_days,case_no,court,court_contact,party_contact,notes',
                'deadline_at DESC,id DESC'),
    'milestones': ('title,milestone_type,milestone_status,happened_at,notes', 'happened_at DESC,sort_order,id'),
}
_CLAIM_FIELDS = ('claim_text', 'amount_text', 'currency', 'calculation_basis', 'legal_basis', 'notes')


def _plain(value):
    if not isinstance(value, str) or '<' not in value:
        return value
    from .case_manager import case_record_plain_text
    # An inline image or attachment link may be the only tag. Force the
    # editor's text reader to drop its attributes even without a paragraph.
    if re.search(r'<(?:a|img|audio|embed|iframe|source|video|object|svg|picture)(?=[\s/>])', value, re.I):
        value = f'<div>{value}</div>'
    return case_record_plain_text(value)


def _fields(row):
    result = {}
    for key, value in row.items():
        if value is None or value == '':
            continue
        value = _plain(value)
        if key.endswith('_contact') and '【联系人组】' in value:
            # Preserve source labels and grouping, including shared phone numbers.
            value = '\n'.join(line for line in value.splitlines()
                              if line != '【联系人组】' and not line.startswith(('组ID：', '排序：'))
                              and line not in ('姓名：', '电话：', '邮箱：', '备注：'))
        if value != '':
            result[key] = value
    return result


def _add_claims(conn, cases):
    from .series_queries import merge_claims

    claims = {}
    for row in conn.execute("""
            SELECT id,case_id,parent_claim_id,claim_mode,claim_text,amount_text,currency,
                   calculation_basis,legal_basis,notes
            FROM case_manager_claims ORDER BY case_id,sort_order,id"""):
        if row['case_id'] in cases:
            claims.setdefault(row['case_id'], []).append(dict(row))
    for cid, case in cases.items():
        details = case['details']
        items = claims.get(cid, [])
        if details.get('case_kind') == 'series_child':
            items = merge_claims(claims.get(details['parent_series_id'], []), items)
        details['claims'] = [_fields({key: item[key] for key in _CLAIM_FIELDS}) for item in items]


def _add_records(conn, cases):
    # Select the same project as the editor without creating a new one on read.
    # Only the old list preview is limited to five memos. Do not copy original
    # judicial SMS bodies (which can include credentials) into offline ledgers.
    for key, table, content in (
        ('records', 'research_case_memo_entries', 'e.content'),
        ('ledgers', 'research_case_ledgers', "CASE WHEN e.source_type='case_manager_sms' THEN '' ELSE e.content END"),
    ):
        rows = conn.execute(f"""
            WITH projects AS (
              SELECT id,case_id,ROW_NUMBER() OVER (PARTITION BY case_id ORDER BY updated_at DESC,id DESC) AS n
              FROM research_projects WHERE case_id IS NOT NULL
            )
            SELECT p.case_id,e.title,{content} AS content,COALESCE(NULLIF(e.happened_at,''),e.created_at) AS happened_at
            FROM projects p JOIN {table} e ON e.project_id=p.id WHERE p.n=1
            ORDER BY p.case_id,happened_at DESC,e.id DESC""")
        for cid, title, body, date in rows:
            if cid in cases:
                cases[cid]['details'][key].append(_fields(dict(title=title, content=body, happened_at=date)))


def _summary(case):
    details = case['details']

    def names(rows, field):
        return '、'.join(dict.fromkeys(row[field] for row in rows if row.get(field)))

    parties = details['parties']
    case['client'] = names((p for p in parties if p.get('party_group') == 'client'), 'name')
    case['opponent'] = names((p for p in parties if p.get('party_group') != 'client'), 'name')
    case['case_number'] = names(details['case_numbers'], 'case_no')
    case['court'] = names(details['case_numbers'], 'court')
    case['todos'] = [' '.join(filter(None, [item.get('remind_at', '')[:10], item.get('todo_title')]))
                     for item in details['todos'] if item.get('status') != 'completed']
    notes = [details.get('memo')]
    for entry in details['records'][:5]:
        notes.append(' · '.join(filter(None, [entry.get('title'), entry.get('content')])))
    case['notes'] = '\n\n'.join(filter(None, notes))


def read_cases(conn):
    from .case_reminder_records import annotate_appeal_status

    # A child of a deleted series must not remain visible merely because its
    # own status is still active. Hydrate only visible IDs, in set queries.
    rows = conn.execute("""
        SELECT c.id,c.title,c.source_status,p.source_status AS parent_status,
               c.case_kind,c.parent_series_id,c.series_display_name,c.case_type,c.current_stage,
               c.created_at,c.updated_at,c.case_focus,c.court_contact,c.party_contact,c.memo,
               c.facts_mode,c.facts_difference,c.contract_mode,c.contract_difference,c.other_differences,
               s.common_facts,s.common_contract_terms,s.series_memo
        FROM case_manager_cases c LEFT JOIN case_manager_cases p ON c.parent_series_id=p.id
        LEFT JOIN case_manager_series_profiles s ON c.case_kind='series' AND s.series_case_id=c.id
        WHERE COALESCE(c.source_status, 'active') IN ('active','archived')
          AND (COALESCE(c.case_kind,'ordinary')<>'series_child' OR p.source_status IN ('active','archived'))
        ORDER BY c.pinned DESC,c.updated_at DESC,c.id DESC""")
    cases = {}
    for row in rows:
        fields = dict(row)
        cid, title = fields.pop('id'), fields.pop('title')
        archived = 'archived' in (fields.pop('source_status'), fields.pop('parent_status'))
        for prefix in ('facts', 'contract'):
            if fields[prefix + '_mode'] not in ('replace', 'supplement'):
                fields.pop(prefix + '_difference')
                if fields[prefix + '_mode'] == 'inherit':
                    fields.pop(prefix + '_mode')
        details = _fields(fields)
        details.update({key: [] for key in (*_DETAIL_ROWS, 'records', 'ledgers')})
        cases[cid] = dict(id=cid, title=title, archived=archived, details=details)

    for name, (columns, order) in _DETAIL_ROWS.items():
        rows = conn.execute(f'SELECT case_id,{columns} FROM case_manager_{name} ORDER BY case_id,{order}')
        for row in rows:
            if row['case_id'] not in cases:
                continue
            item = dict(row)
            cid = item.pop('case_id')
            if name == 'appeals':
                item = annotate_appeal_status(item)
                if item.get('reminder_status') == '待核送达日':
                    item.pop('start_at')
            cases[cid]['details'][name].append(_fields(item))
    _add_claims(conn, cases)
    _add_records(conn, cases)
    for case in cases.values():
        _summary(case)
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

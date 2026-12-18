"""Local citation reviews. Only a predefined check can reach a future answer."""
from __future__ import annotations

import hashlib
import json
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, StrictBool

from . import ai_context
from .evidence_semantics import evidence_roles, quote_context


CHECKS = {
    'obligation': '区分合同约定和实际履行，核对同一笔付款的独立凭证。',
    'speaker': '核对陈述主体，区分当事人主张和本审法院认定。',
    'date': '分别核对落款、寄出、签收和送达日期。',
    'event': '核对合同编号、期次、金额及付款双方是否属于同一事项。',
    'other': '重新核对引文的上下文和限定条件，缺少依据时说明待核事项。',
}


class CitationReview(BaseModel):
    history_key: str = Field(min_length=1, max_length=300)
    message_id: str = Field(min_length=1, max_length=120)
    review_key: str = Field(pattern='^[0-9a-f]{64}$')
    reason: Literal['obligation','speaker','date','event','other']
    note: str = Field(min_length=1, max_length=300)
    repeat: StrictBool = False


def _hash(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _eligible(state, cid):
    return (isinstance(state,dict) and state.get('enabled') and not state.get('private_context')
            and cid and state.get('case_id') == cid)


def _anchor(cid, path, locator, digest):
    return _hash(cid, path, locator, digest)


def decorate(card, item, text):
    """Expose an opaque identity only for a directly locatable native span."""
    if (not text or item.get('vision') or item.get('ocr') or item.get('derived')
            or item.get('chunk_index', 0) < 0 or str(item.get('locator','')).startswith('文件名')):
        return
    quote = card.get('quote')
    if not quote or text.count(quote) != 1 or item.get('unverified_text'):
        return
    roles = evidence_roles(quote_context(quote, text))
    if roles:
        card['evidence_roles'] = roles
    cid = card.get('case_id')
    if not _eligible(ai_context.CURRENT.get(), cid) or not item.get('sha256') or not card.get('locator'):
        return
    anchor = _anchor(cid, card['source'], card['locator'], item['sha256'])
    card['review_anchor'] = anchor
    card['review_key'] = _hash(anchor, quote)
    if item.get('review_check') and item.get('_review_quote','') in text:
        card['review_check'] = item['review_check']


def _valid_card(card, cid, key):
    return (isinstance(card,dict) and card.get('case_id') == cid and card.get('source_type') == 'local_file'
            and card.get('citation_status') != 'candidate' and card.get('review_anchor')
            and isinstance(card.get('quote'),str) and card['quote'] and card.get('review_key') == key
            and _hash(card['review_anchor'],card['quote']) == key)


def _original(conn, payload):
    # Resolve against the saved answer, never a path, quote or case supplied by the form.
    record = ai_context.one(conn, """SELECT x.case_id, x.usage_json, m.cited_sources_json
        FROM ai_context_messages x JOIN ai_ask_messages m ON m.id=x.message_id
        JOIN ai_context_conversations c ON c.history_key=x.history_key AND c.deleted=0 AND c.case_id=x.case_id
        WHERE x.history_key=? AND x.message_id=? AND x.case_id>0 AND x.eligible=1 AND x.no_memory=0
        AND m.role='ai'""", (payload.history_key, payload.message_id))
    if record:
        cid = record['case_id']
        ai_context.validate_case(conn, cid)
        state = json.loads(record['usage_json'])
        cards = json.loads(record['cited_sources_json'] or 'null') or []
        if _eligible(state,cid) and state.get('history_key') == payload.history_key:
            for card in cards:
                if _valid_card(card,cid,payload.review_key):
                    return cid, card
    raise HTTPException(409, '原回答、案件或引文已变化，请重新打开回答核对')


def save(get_db, payload):
    if not payload.note.strip():
        raise HTTPException(422, '请填写纠正意见')
    conn = get_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        if not conn.execute('SELECT enabled FROM user_memory_settings WHERE id=1').fetchone()[0]:
            raise HTTPException(409, '长期记忆已暂停，未保存纠正')
        cid, card = _original(conn, payload)
        mode = '同文再核' if payload.repeat else '仅标注本条'
        content = f"【{mode}】{CHECKS[payload.reason]}\n{payload.note.strip()}\n{card['source']} · {card['locator']}\n{card['quote'][:160]}"
        data = json.dumps(dict(anchor=card['review_anchor'],key=payload.review_key,
                               location=_hash(card['source'],card['locator']),path=_hash(card['source']),
                               reason=payload.reason,repeat=payload.repeat))
        previous = ai_context.one(conn, """SELECT * FROM user_memories WHERE kind='case' AND case_id=?
            AND (content=? OR CASE WHEN source='citation' THEN json_extract(attribution,'$.key')=? END)""",
            (cid,content,payload.review_key))
        if previous:
            if (previous['status']=='active' and previous['attribution']==data and previous['content']==content
                    and previous['source_message_id']==payload.message_id):
                return {'id':previous['id'],'version':previous['version']}
            raise HTTPException(409, '已有标注，请在长期记忆的案件背景中查看或删除后重填')
        if conn.execute("SELECT count(*) FROM user_memories WHERE kind='case' AND case_id=?",(cid,)).fetchone()[0]>=1000:
            raise HTTPException(409, '案件背景已达上限，请先整理')
        cursor = conn.execute("""INSERT INTO user_memories
            (content,source,kind,case_id,source_key,source_message_id,attribution)
            VALUES(?,'citation','case',?,?,?,?)""",(content,cid,payload.history_key,payload.message_id,data))
        conn.execute('UPDATE user_memory_settings SET revision=revision+1 WHERE id=1')
        conn.commit()
        return {'id':cursor.lastrowid,'version':1}
    finally:
        conn.close()


def needs_verification(conn, cid, path):
    return conn.execute("""SELECT 1 FROM user_memories WHERE case_id=? AND status='active'
        AND CASE WHEN source='citation' THEN json_extract(attribution,'$.repeat')=1
        AND json_extract(attribution,'$.path')=? END LIMIT 1""", (cid,_hash(path))).fetchone() is not None


def attach_checks(get_db, cid, rows):
    """Match only the already selected text. No file access or additional model request."""
    state = ai_context.CURRENT.get()
    if not _eligible(state, cid):
        return
    by_anchor = {}
    for row in rows:
        if (row.get('sha256') and not row.get('vision') and not row.get('ocr') and not row.get('derived')
                and not row.get('unverified_text')
                and row.get('chunk_index',0) >= 0):
            path = row.get('relative_path') or row.get('source')
            by_anchor.setdefault(_anchor(cid,path,row['locator'],row['sha256']),[]).append(row)
    if not by_anchor:
        return
    with get_db() as conn:
        scope = ai_context.require_conversation(conn,state['history_key'])
        if scope['case_id'] != cid or not conn.execute('SELECT enabled FROM user_memory_settings WHERE id=1').fetchone()[0]:
            return
        excluded = set(json.loads(scope['excluded_json']))
        # Requiring the original answer also invalidates removed or redacted citations.
        for ident, mid, data, cards in conn.execute("""SELECT u.id, x.message_id, u.attribution, m.cited_sources_json
            FROM user_memories u JOIN ai_context_messages x ON x.message_id=u.source_message_id
            AND x.history_key=u.source_key AND x.case_id=u.case_id AND x.no_memory=0
            JOIN ai_ask_messages m ON m.id=x.message_id AND m.role='ai'
            JOIN ai_context_conversations c ON c.history_key=x.history_key AND c.case_id=x.case_id AND c.deleted=0
            WHERE u.case_id=? AND u.source='citation' AND u.status='active' AND x.eligible=1
            AND json_extract(x.usage_json,'$.enabled')=1 AND NOT coalesce(json_extract(x.usage_json,'$.private_context'),0)
            AND CASE WHEN u.source='citation' THEN json_extract(u.attribution,'$.anchor')
                IN (SELECT value FROM json_each(?)) END
            ORDER BY u.id DESC""",(cid,json.dumps(list(by_anchor)))):
            meta = json.loads(data)
            if (not meta['repeat'] or meta['anchor'] not in by_anchor or f'memory:{ident}' in excluded
                    or f'message:{mid}' in excluded):
                continue
            for card in json.loads(cards or 'null') or []:
                if (not _valid_card(card,cid,meta['key']) or card['review_anchor'] != meta['anchor']
                        or _hash(card.get('source'),card.get('locator')) != meta['location']):
                    continue
                quote = card['quote']
                for row in by_anchor[meta['anchor']]:
                    text = row.get('file_span') or row.get('chunk_text') or ''
                    if text.count(quote) == 1:
                        row.setdefault('review_check', CHECKS[meta['reason']])
                        row.setdefault('_review_quote', quote)
                        state['memory_derived'] = True

"""Local citation reviews. Only a predefined check can reach a future answer."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, StrictBool

from . import ai_artifacts, ai_context, ai_input
from .evidence_semantics import evidence_roles, quote_context


CLAIM_RULES = (
    '只答所问，事实就近引直接依据。转述一律不用引号。引号内须逐字照录连续原文，不能改词序或省略中间字句。'
    '跨文件按主体、标的、批次和方向核对。单据编号与标的编号分开，重复记录只计一次，明确异项分开。'
    '区分约定、陈述和实际履行，冲突逐项指出。本轮未见不等于未提交或未发生。不得将分析意见写成当事人原话。'
    '把主张拆为可分别验证的事实逐项评价。仅日期或金额相同不能认定两事件对应。区分出具、发起和到账。'
    '每次写期限须保留完整起止限定，勿改成确定日。')


CALCULATION_COLUMNS = ('序号', '主体与事项', '时点与条件', '取数依据', '算式与结果')


def calculation_instruction(question: str) -> str:
    """Give short, conditional guidance. Never require a fact the source may lack."""
    parts = []
    if re.search(r'数量|件数|多少|金额|核算|结算|计算|推算|差额|余额|结余|剩余|余量|收支|合计|总计|净额|分摊|计费', question):
        parts.append('先按原凭据确认主体、标的、时点和计入条件，再逐笔计算。本轮欠缺的凭证不证明事实未发生。只按记录区分应收付与实收付。')
        if (len(question) >= 40 and re.search(r'核算|计算|结算|推算|算清|结账|对账|分摊|计费|差额|合计|总计|余额|各|分别|逐', question)
                and not re.search(r'(?:不要|不用|无需|禁止)(?:使用|用|列|做)?表|不制表|只(?:给|写|报|答)(?:出)?(?:结论|结果|数字|答案|总数)|一句话|不列过程', question)):
            parts.append('文稿保留指定标题。直接从明细表开始，不预报结果。先列决定取舍的原始记录和规则，再算分项，最后求总数。'
                         '一笔一行，用表头|' + '|'.join(CALCULATION_COLUMNS) + '|，分隔行|---|---|---|---|---|。'
                         '每行用短语，取数依据列写凭证号、原数及完整引用标记，中间数引用前面第几行。代入数字写等式，单位放结果后。'
                         '按事件发生顺序逐个判断条件和例外，排除项不进本期总数。归属未定保留变量，分别代回所有限制验证。'
                         '假设只改变指定条件，从变化处重算。每种情形反算总数减各分项应归零，按收付两端交叉核对。用户指定格式优先。')
        else:
            parts.append('只核对原文能证明的事项。日期或金额相同不能确定是同一行为或解释当事人本意。未证实的履行单列待核，不能据此推算迟延。')
    if re.search(r'天数|几天|逾期|期限|早晚|迟延|迟交|按时|时间是否|付款时间|截止|送达日', question):
        parts.append('照录完整期限。是否含当日不明时只报参照日期差。涉及分期或部分履行，每种情形分别算已履行部分早晚几天、'
                     '余额截至核算日距到期几天。按时与足额分开判断。')
    if re.search(r'重叠|时长|工时|时段|分钟|小时', question):
        parts.append('对时间区间按全部端点分段，再逐段判断计入、重叠和扣除。')
    if not parts:
        return ''
    if ai_artifacts.wants_summary_first(question):
        parts.append('由系统把结论移至文首。只输出一份 Markdown，按以下顺序生成：# 标题、核算过程、最后才写独立标题「## 核算结论」，'
                     '标题下单段写经核平的主体、数额和依据，不再续写。不要提前报数。')
    elif not re.search(r'开头|首段|结论先行|先(?:写|给|说明|交代|列)', question):
        parts.append('直接从依据和计算开始，最后给结论，不写开头摘要。')
    return '\n【只答所问】' + ''.join(parts) + '表外只答争点和结论，不重列明细，不保留错误试算。'


CHECKS = {
    'obligation': '区分合同约定和实际履行，核对同一笔付款的独立凭证。',
    'speaker': '核对陈述主体，区分当事人主张和本审法院认定。',
    'date': '分别核对落款、寄出、签收和送达日期。',
    'event': '核对合同编号、期次、金额及付款双方是否属于同一事项。',
    'other': '重新核对引文的上下文和限定条件，缺少依据时说明待核事项。',
}


def instruction(items, *, combined=False):
    """Bind only predefined rules to the final numbers of this request or batch."""
    groups = {}
    for index, item in enumerate(items, 1):
        check = item.get('review_check')
        if check in CHECKS.values():
            ref = f'【依据{index}】' if combined else f"[FILE:{item.get('_file_index', index)}]"
            groups.setdefault(check, []).append(ref)
    if not groups:
        return ''
    return ('\n【本案引文复核，非证据】以下仅供内部核对。不要复述这些提示或归入文件内容。'
            '引述时逐字核对用户消息中的原文。\n'
            + '\n'.join(''.join(refs) + ' ' + check for check, refs in groups.items()))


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
    # Only an explicit request gets a bounded second look at existing native excerpts.
    excerpts = (ai_input.SCOPE.get() or {}).get('review_quotes')
    if excerpts is not None and len(excerpts) < 6 and card.get('citation_status') != 'candidate':
        excerpts[card['id']] = quote[:600]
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

"""Conservative checks on what a cited passage can establish.

Only negative checks. A passage that passes still needs substantive review.
No role is inferred from a path, a document title or an earlier answer.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable


_BOUNDARY = re.compile(r'[。！？；;!?]|\n[ \t]*\n')


def quote_context(quote: str, source: str) -> str:
    """Recover nearby qualifications, without changing the stored quotation."""
    if not quote:
        return ''
    if quote not in source:
        # Public judgment quotations permit layout whitespace differences.
        source, quote = ''.join(source.split()), ''.join(quote.split())
        if not quote:
            return ''
    contexts = {}
    for occurrence in re.finditer(re.escape(quote), source):
        start, end = occurrence.span()
        before = _BOUNDARY.split(source[max(0, start - 160):start])[-1]
        after = '' if _BOUNDARY.search(quote[-1]) else _BOUNDARY.split(source[end:end + 120], 1)[0]
        contexts[before + quote + after] = None
        if len(contexts) == 8:
            # Too many different uses to attribute the fragment reliably.
            return quote
    return '。'.join(contexts) if contexts else quote


_FINDING = re.compile(r'(?:本院|法院|本庭|仲裁庭|二审|一审|原审|再审)(?:经审理|另|对此)?(?:予以)?'
                      r'(?:查明|认定|确认|采信|认为|判令)|经审理查明')
_REPORT = re.compile(r'诉称|辩称|申请称|声称|自称|据称|'
                     r'(?:原告|被告|第三人|被?上诉人|被?申请人|当事人|[甲乙丙丁]方?)'
                     r'(?:亦|另|曾|还|均|一致)?(?:称|主张|认为|陈述|表示)|'
                     r'(?:起诉状|答辩状|上诉状)(?:中)?(?:称|主张|载明)')
_REQUEST = re.compile(r'(?:诉讼请求|诉请|请求|申请)[：:]?(?:人民法院|法院|本院)?(?:依法)?判令')
_PURPOSE = re.compile(r'证明目的|拟证明|拟证实')
_LOWER = re.compile(r'(?:一审|原审)(?:法院|判决|裁判)?(?:查明|认定|确认|认为|判令)')
_CURRENT = re.compile(r'(?:本院|本审|二审|再审)(?:法院|判决|裁判)?(?:予以)?(?:查明|认定|确认|认为|判令|维持)')
_RULING = re.compile(r'(?:本院|法院|本庭|仲裁庭)(?:认为|对此)?[^。；]{0,100}?(?:予以|不予)(?:支持|采纳|采信|认可)')
_RESERVATION = re.compile(r'是否|假设|若已|如果|可能|尚待|待核|待查|无法|不能|不可|不足以|不予采信|未获采信|'
                          r'未能证明|不代表|未查明|未认定|并非|尚无|未见|未予|不确定|并无')
_SERVICE = re.compile(r'送达(?!通知书|地址确认书)|签收|收悉|收到(?:该|本|上述)?(?:通知|函|文书|判决|裁定|传票)')
_SIGNED = re.compile(r'落款|签发日期|作出日期|成文日期|出具日期|制发日期')
_PROMISE = re.compile(r'约定|承诺|应当|应于|应在|应向|应由|须于|须在|将于|拟于|有义务|有权选择|判令|'
                      r'应(?=支付|付款|给付|交付|履行|偿还|交货|送达)')
_COMPLETED = re.compile(r'已(?!经?(?:约定|承诺))|实际|完成|履行了|付清|支付了|交付了|收讫|到账|签收了|送达了')
_NEGATIVE = re.compile(r'(?:没有|未曾|未能|未|并非|不曾|拒绝)(?:实际|按期|如期|按约|依约|足额|全部)?$')
_DEEMED = re.compile(r'视为|视同|拟制')
_PAYMENT = re.compile(r'支付|付款|给付|付清|偿还|还款|缴纳|缴付|转账|汇款|汇入|汇出|收款(?!账户|账号|方式)|收讫|到账|'
                      r'收[到取](?=货款|价款|款项|保证金|(?:人民币)?[\d.,，]{1,22}[亿万千]?元)')
_PARTY = r'(?:[甲乙丙丁]方?|原告|被告)'
_PAYMENT_ROLE = re.compile(rf'(?<![向给代及和与、])({_PARTY})(?:已经?|实际)?(?:向{_PARTY})?'
                           r'(支付|付款|给付|汇款|转账|收款|收讫|收到|收取)')
_ACTIONS = (
    _PAYMENT,
    re.compile(r'交付|交货|交房|收房|收货|接收房屋'),
    re.compile(r'履行'),
    _SERVICE,
)


def _only_obligation(text, actions):
    """An obligation may be followed by evidence of actual performance."""
    promise = _PROMISE.search(text)
    if not promise or not actions:
        return False
    if any(action.search(text, 0, promise.start()) for action in actions):
        return False
    if re.search(r'(?:按|按照|依|依照|依据|根据)(?:合同|协议|双方)?$', text[:promise.start()]):
        return False
    later = text[promise.end():]
    return not (re.search(r'已(?!经?(?:约定|承诺))|支付了|交付了|履行了|收讫', later)
                or any('实际' in clause and not _PROMISE.search(clause)
                       for clause in re.split(r'[，,]', later)[1:]))


def _attribution_gap(text, *, current_court):
    report = _REPORT.search(text)
    if report and not _FINDING.search(text, report.end()):
        return '引文为当事人陈述，尚需核对认定该事实的独立依据。'
    request = _REQUEST.search(text)
    if request and not _FINDING.search(text, request.end()):
        return '引文记载诉讼请求，请另核对裁判结果或实际履行依据。'
    if _PURPOSE.search(text) and not _FINDING.search(text):
        return '引文只列证明目的，请核对证据内容和采信情况。'
    if current_court and _LOWER.search(text) and not _CURRENT.search(text):
        return '引文只反映原审意见，需核对本审是否采纳。'
    return ''


def court_reason_gap(quote, holding):
    """Retain the reporting party or earlier court just outside a quotation."""
    context = ''.join(quote_context(quote, holding).split())
    if _RULING.search(context) and not _LOWER.search(context):
        # The court can restate a request as part of deciding it. The
        # decision is a reason, not evidence of the alleged conduct.
        return ''
    return _attribution_gap(context, current_court=True)


def _event_parts(text, action):
    """Keep qualifications attached unless a second event is clearly introduced."""
    if not action:
        return (text,)
    parts = re.split(r'[，,](?!\d{3}(?!\d))', text, maxsplit=2)
    if len(parts) != 2:
        return (text,)
    left, right = parts
    if not action.search(right):
        if action.search(left) and re.match(rf'对{_PARTY}主张的', right):
            return (left,)
        return (text,)
    if not action.search(left) and not (action is _SERVICE and _SIGNED.search(left)):
        return (text,)
    if _REPORT.search(left):
        return parts if _FINDING.search(right) else (text,)
    if (_PROMISE.search(left) or _SIGNED.search(left)) and (
            _COMPLETED.search(right) or _FINDING.search(right) or re.search('回证|回执', right)):
        return parts
    return (text,)


def _event_details(text, action):
    """Only compare unambiguous details. Use the same exact units as citation checks."""
    from .ask_combined import _EXACT_VALUE, _literal_key
    normalized = unicodedata.normalize('NFKC', text)
    values = [_literal_key(m.group()) for m in _EXACT_VALUE.finditer(normalized)
              if not m.start() or normalized[m.start()-1] not in '千万元亿']
    details = {}
    for kind in ('date', 'amount') if action is _PAYMENT else ('date',):
        matches = [v for v in values if v and v[0] == kind]
        if len(matches) == 1:
            details[kind] = matches[0]
    if action is _PAYMENT and not re.search(r'代|委托|共同|分别|[、与和及]', text):
        roles = _PAYMENT_ROLE.findall(text)
        if len(roles) == 1:
            party, verb = roles[0]
            details['role'] = (party.rstrip('方'), verb.startswith('收'))
    return details


def _different_event(target, other):
    for key in ('date', 'amount'):
        if key in target and key in other and target[key] != other[key]:
            return key
    if 'role' in target and 'role' in other:
        party, received = target['role']
        actor, incoming = other['role']
        # Do not guess how named contract parties map to litigation roles.
        # A payment by one party can be evidenced by the other's receipt.
        if party.endswith('告') == actor.endswith('告'):
            if (party == actor and received != incoming) or (party != actor and received == incoming):
                return 'role'
    return ''


def _passage_gap(claim, text, actions):
    gap = _attribution_gap(text, current_court=_CURRENT.search(claim))
    if gap:
        return gap
    # When a finding follows an allegation, check the finding's own wording.
    finding = _FINDING.search(text)
    if finding and _REPORT.search(text, 0, finding.start()):
        finding_text = text[finding.end():]
        if any(action.search(finding_text) for action in actions):
            if re.search(r'(?:不足以|不能|无法|未能)证明', finding_text):
                return '引文明示证明不足，该事实仍需核对。'
            text = finding_text
    if _SERVICE in actions and _SIGNED.search(text) and not _SERVICE.search(text):
        return '引文只见文书日期，送达或签收时间待核。'
    if _DEEMED.search(text) and re.search(r'实际|签收|收到|收悉', claim) and '实际' not in text:
        return '引文涉及拟制效果，实际行为是否发生待核。'
    if len(actions) == 1:
        match = actions[0].search(text)
        if match and not actions[0].search(text, match.end()):
            before, after = text[:match.start()], text[match.end():]
            insufficient = re.search(r'(?<!并非)(?:不足以|不能|无法|未能)证明[^，,]{0,32}$', before)
            rejected = re.match(r'[^，,]{0,32}的(?:主张|陈述)[，,]?(?:本院)?不予采信', after)
            if rejected or (insufficient and not re.search(r'系|属于|性质|用途|目的|以外|之外|但|另', after)):
                return '引文明示证明不足或未获采信，该事实仍需核对。'
    if actions and all(_NEGATIVE.search(text[max(0, m.start()-8):m.start()])
                       for action in actions for m in action.finditer(text)):
        return '引文对该行为有明确否定，是否实际发生待核。'
    if _only_obligation(text, actions):
        return '引文只见约定或义务，实际履行情况待核。'
    return ''


def evidence_gap(claim: str, quotes: Iterable[str]) -> str:
    """Flag a definite role mismatch only when every cited passage has one."""
    claim = ''.join(claim.split())
    if (not claim or _REPORT.search(claim) or _REQUEST.search(claim) or _PURPOSE.search(claim)
            or _RESERVATION.search(claim) or _DEEMED.search(claim)
            or re.search(r'尚未|并未|没有|未实际|未支付|未履行|未交付|未送达|未签收', claim)):
        return ''
    actual = _COMPLETED.search(claim)
    actions = [action for action in _ACTIONS if action.search(claim)
               and (actual or (action is _SERVICE and not _PROMISE.search(claim)))]
    if _only_obligation(claim, actions):
        actions = []
    if not (_FINDING.search(claim) or actions or _CURRENT.search(claim)):
        return ''
    focus = actions[0] if len(actions) == 1 and actions[0] in (_PAYMENT, _SERVICE) else None
    if focus and (len(focus.findall(claim)) != 1 or re.search(r'合计|共计|累计|总计|分期|分笔|多笔', claim)):
        focus = None
    target = _event_details(claim, focus) if focus else {}
    gaps, differences = set(), []
    sentences = (''.join(s.split()) for quote in quotes for s in _BOUNDARY.split(quote))
    for sentence in sentences:
        for text in _event_parts(sentence, focus):
            if not text:
                continue
            if actions and not any(action.search(text) for action in actions):
                if _SERVICE not in actions or not _SIGNED.search(text):
                    continue
            reason = _passage_gap(claim, text, actions)
            if reason:
                gaps.add(reason)
                continue
            different = _different_event(target, _event_details(text, focus)) if target else ''
            if not different:
                return ''
            differences.append(different)
    if gaps and differences:
        if differences.count('amount') > 1:
            return ''  # Could involve several instalments. Do not infer their total.
        field = {'date': '日期', 'amount': '金额', 'role': '收付款主体或方向'}[differences[0]]
        return f'另见{field}不同的记录，仍需核对该项事实的独立依据。'
    if len(gaps) > 1:
        return '所引材料的陈述来源或履行条件不足以确认该事实，请核对原文。'
    return next(iter(gaps), '')

"""Identify targeted document and statement requests in case-folder Q&A."""
from __future__ import annotations

import re
import unicodedata


def document_date_question(question):
    """Return likely date labels for the requested act, or '' for other tasks."""
    text = ''.join(question.split())
    when = r'(?:什么时候|何时|哪天|哪一天|哪日|几月几[日号]|几号|日期|时间)'
    action = r'(?:出具|出(?:的|了)|签订|签署|签发|签约|签的|作出|做出|形成|落款|成文|盖章)'
    if not (re.search(rf'{when}(?:才|就|正式|由双方|双方)?{action}|{action}(?:的|是|于|日是|具体|的具体)?{when}', text)
            or re.search(r'(?:报告|意见书|意见稿|判决书|裁定书|合同|协议|通知书|函)的?(?:落款)?日期', text)):
        return ''
    if re.search(r'签订|签署|签约|签的|盖章|(?:合同|协议)的?日期', text):
        return '签订|签署|签约|盖章|落款'
    return '出具|签发|落款|成文|作出|形成'


def document_date_hit(text, labels):
    """Rank and offset of an actual day, favouring the requested label."""
    from .case_timeline import _DATE_OCCURRENCE, date_bounds
    best = (0, 0)
    for match in _DATE_OCCURRENCE.finditer(text):
        if date_bounds(match[0])['date_precision'] != 'day':
            continue
        prefix = ''.join(text[max(0, match.start() - 24):match.start()].split())
        if re.search(rf'(?:{labels})(?:日期|时间|日|于)?[：:]?$', prefix):
            rank = 3
        elif len(text) - match.end() <= 20 and not re.search(r'收到|收件|送达|截止|交付|付款', prefix):
            rank = 2
        else:
            rank = 1
        best = max(best, (rank, match.start()))
    return best


def date_excerpt(text, size, labels):
    """A contiguous excerpt including the date, even on a long signature page."""
    if not labels or len(text) <= size:
        return text[:size]
    _, offset = document_date_hit(text, labels)
    start = max(0, min(len(text) - size, offset - size // 2))
    return text[start:start + size]


EVIDENCE_LIST = re.compile(r'证据(?:目录|清单|一览表|明细表|汇总表)|举证(?:目录|清单)')
STATEMENT_FORM = re.compile(r'说明|答复|回复|回函|复函|答辩|笔录|代理词|代理意见|质证意见|承诺|陈述|异议|申辩|意见书'
                            r'|发言|纪要|会议记录|确认单|确认书|谈话记录|沟通记录|访谈|询证函|联系函')
SECONDARY = re.compile(r'摘录|研究报告|类案|法规|整理稿|草稿|模板|范本|参考资料|工作底稿|拟稿|初稿')
STATEMENT_RULES = ('本轮有当事人表述问题。优先核对出具人、签章或发言人，引用原件中的对应原话和位置。'
                   '保留不同意、尚未确认等否定和限定。反驳某方主张的是反驳人，不能视为该方自述。'
                   '仅同一主体或相近词不足以认定直接回应。原文用词与提问概念有别时，分别写明原词、'
                   '关联和未能确认之处，不得偷换概念。区分本人的原话、对方转述和证据清单中的证明目的。')

# These groups are retrieval hints only. They do not establish legal equivalence.
_RELATED_TERMS = (
    ('保证金', '押金', '担保金'), ('租金', '房租', '租赁费'), ('预付款', '预付金'),
    ('交付时间', '交付日期', '交货时间', '交货日期'), ('付款时间', '付款日期', '付款期限'),
    ('签收时间', '签收日期'), ('质保金', '质量保证金', '保修金'),
)


def related_terms(issue):
    return [term for group in _RELATED_TERMS if any(word in issue for word in group)
            for term in group if term not in issue]


def addressed_to(speaker, text):
    return bool(speaker and re.search(r'(?:不同意|不认可|不认同|否认|反驳|驳斥|针对|发给|致)' +
                                      re.escape(speaker), text))


# Source roles are taken from the passage, not the sender suggested by a filename.
_POSITION = r'同意|认可|承诺|确认|接受|答应'
_SAYS = r'表示|答复|回复|回应|主张|称|陈述|说明|解释|辩称|认为|表明|明确指出|指出|说|答辩称'
_ROLE = r'原告|被告|申请人|被申请人|甲方|乙方|丙方|上诉人|被上诉人'
_SPEAKER = re.compile(
    rf'(?:^|[。！？；\n]|出具人[：:]|落款[：:]|发言人[：:]|答复人[：:])'
    rf'(?P<who>{_ROLE}|[\w·]{{1,32}}?(?:公司|集团|银行|中心|工厂|厂|学校|医院|单位|所|委员会))'
    rf'(?=[：:（(]|盖章|签章|签字|$|(?:明确|已)?(?:{_SAYS}|{_POSITION}))')
_NEGATIVE = re.compile(rf'(?:(?:尚未|并未|并不|不曾|没有|未曾|不予|未|不)(?:明确)?(?:{_POSITION})|拒绝)')
_ASSERTION = re.compile(
    rf'(?:在《[^》]{{1,60}}》中)?(?:(?:就|关于|对于|对)[^，,。]{{1,24}}?[，,]?)?'
    rf'(?:曾经|曾|已经|已|明确|书面|当庭|当时|正式|直接){{0,5}}'
    rf'(?:{_SAYS}|{_POSITION}|不同意|不认可|拒绝|否认|的(?:说法|答复|意见|主张)是|[：:])')


def statement_gap(speaker, issue, body):
    """Return only explicit reasons this passage cannot establish a first-hand account."""
    text = re.sub(r'[^\S\n]+', '', body)
    name = re.escape(speaker)
    turns = list(_SPEAKER.finditer(text))
    voices = {turn['who'] for turn in turns} - {'本公司', '我公司', '本单位', '我单位', '本所', '我所'}
    if speaker in voices and len(voices) > 1:
        # An explicit turn on a different subject must not give another speaker's
        # response a high rank. A terse reply may refer back to a preceding question.
        own, other = [], []
        for i, turn in enumerate(turns):
            end = turns[i+1].start() if i+1 < len(turns) else len(text)
            (own if turn['who'] == speaker else other).append(text[turn.end():end])
        if (all(len(t) > 8 and not issue_strength(issue, t) for t in own)
                and any(issue_strength(issue, t) >= 2 for t in other)):
            return '片段内有多名发言人，所问事项出现在他人发言中，须逐句核对'
        return ''
    # A separate turn by the speaker can coexist with a rebuttal in a transcript.
    if re.search(rf'(?:^|[。！？；\n]){name}(?:[：:]|(?:明确)?(?:{_SAYS}|{_POSITION}))', text):
        return ''
    if re.search(rf'(?:转述|据称|听说|听闻|据|引述|声称|称[：:]?){name}', text):
        return '所引片段含他人转述，无法据此确认所问一方的原话'
    if addressed_to(speaker, text):
        return '所问一方在此处是收函人或被反驳的一方，无法据此确认其本人表述'
    if re.search(r'(?:^|[，,。；\n])(?:拟)?证明目的[：:为]', text):
        return '所引内容是举证方的证明目的，无法据此确认所问一方的原话'
    # Roles can be substrings of their opposing party's role.
    role = bool(re.fullmatch(_ROLE, speaker))
    if not voices or speaker in voices or (not role and any(speaker in who or who in speaker for who in voices)):
        return ''
    # A procedural role and a proper name may refer to the same party.
    if speaker in ('我方', '对方') or any(
            role != bool(re.fullmatch(_ROLE, who)) for who in voices):
        return ''
    if not re.search(rf'{name}(?:盖章|签章|签字)|(?:落款|出具人|答复人)[：:]{name}', text):
        return '所引片段的发言人或出具人与提问对象未能对应，无法据此确认其本人表述'
    return ''


def speaker_claim(speaker, claim):
    """Recognize an unqualified assertion, leaving qualified reports and questions alone."""
    text = re.sub(r'[\s*_]', '', claim)
    text = re.sub(r'^(?:根据《[^》]{1,60}》|关于[^，,]{1,40}|综上所述|综上|可见|据此|因此|结论)[，,：:]', '', text)
    if not text.startswith(speaker) or re.search(
            r'是否|能否|有无|[？?]|吗$|无法|不能|待核|可能|转述|据称|尚未|未见|未能|并非|证据不足|不代表|假设|如果', text):
        return ''
    rest = text[len(speaker):]
    return rest if _ASSERTION.match(rest) else ''


def contrary_statement(speaker, issue, text, claim):
    """Detect lost negation only for a single, literal action of this speaker."""
    if _NEGATIVE.search(claim) or re.search(r'否认|无需|不必|不应|未|无须', claim):
        return ''
    if len(text) > 1600 or re.search(r'但|不过|改为|后来|随后|除非|并非|不是|如果|若', text):
        return ''
    # Do not infer polarity from a title, two different parties, or a second event.
    passages = [part for part in re.split(r'[。；！？\n]', re.sub(r'[^\S\n]+', '', text))
                if issue_strength(issue, part) >= 2]
    if len(passages) != 1:
        return ''
    match = re.fullmatch(rf'{re.escape(speaker)}(?:[：:]|表示|回复|答复|明确|已|我方|我司|本公司|本单位){{0,5}}'
                         rf'(?P<denial>{_NEGATIVE.pattern})(?P<action>[^，,;]{{2,80}})', passages[0])
    if not match or match['action'] not in claim or match['action'].startswith(('不', '未', '免')):
        return ''
    return '所引片段中有明确否定或保留用语，请核对原文中的“' + match['denial'] + '”'


def issue_strength(issue: str, text: str) -> int:
    """Order literal issue, key term, nearby terminology, then unmatched text."""
    if not issue:
        return 0
    text = ''.join(unicodedata.normalize('NFKC', text).casefold().split())
    issue = issue.casefold()
    if issue in text:
        return 3
    matches = [group for group in _RELATED_TERMS if any(term in issue for term in group)]
    if any(term in text and term in issue for group in matches for term in group):
        return 2
    if any(term in text for group in matches for term in group):
        return 1
    # A shared activity alone ("装修项目") does not connect two fee names.
    # Require the qualifier, an amount-type noun and a payment action together.
    charge = re.search(r'([\u4e00-\u9fff]{2})[\u4e00-\u9fff]{0,5}?(?:费|款|金|税)', issue)
    if charge:
        # Deposits and similar secured sums are not taxes.
        suffix = r'[费款金]' if matches else r'[费款金税]'
        for nearby in re.finditer(charge[1] + r'[\u4e00-\u9fff]{0,5}?' + suffix, text):
            window = text[max(0, nearby.start() - 10):nearby.end() + 10]
            if re.search(r'缴|退|收|付|扣|赔|交纳', window):
                return 1
    if not matches and len(issue) > 4 and issue[-4:] in text:
        return 2
    return 0


_ABOUT = re.compile(r'([^,]{1,55}?)(?:对于|关于|针对|就|对)([^,]{2,100})')
_VERB = r'答复|回复|回应|解释|说明|陈述|表述|表态|承诺|答辩|质证|辩称|主张|表示|说|讲'
_NOUN = r'说法|意见|看法|态度|表态|答复|回复|回应|解释|陈述|说明|主张|答辩|承诺|异议'
_SPEECH = re.compile(
    rf'(?:具体|到底|究竟|当时)?(?:是)?(?:书面)?(?:怎么|如何|怎样)(?:{_VERB})(?:的|了)?$'
    rf'|(?:是|有|作出?了?|提出了?|给过|给出|发表了?|有没有|是否有)?(?:什么|何种|怎样的|哪些|何)?'
    rf'(?:书面|质证|答辩)?(?:{_NOUN})(?:具体)?(?:是什么|如何|了什么|了哪些内容)?$'
)
_DOCUMENT = re.compile(r'(?:在|的)(?:[^,]{0,10})(?:情况说明|答复函|回复函|回函|复函|答辩状|笔录|代理词|质证意见|承诺书)(?:中|里|上)$')
_RESEARCH = re.compile(
    r'法律|法规|法条|司法解释|民法典|裁判规则|判例|类案|法答网|知识库|数据库|联网|法理|'
    r'是否合法|是否有效|是否成立|是否有理|是否合理|如何认定|如何处理|应当|应该|建议|'
    r'分析|评价|判断|依据什么|有何依据|能否|应否|效力|同时|分别|以及|[;!\n?。！；]'
)


def _focus(speaker, issue):
    speaker = _DOCUMENT.sub('', speaker.rstrip('是的,'))
    issue = re.sub(r'(?:这一|这个|的)?(?:问题|一事|事项|事情)$', '', issue.rstrip('的,')).rstrip('的')
    issue = issue.strip('“”《》「」"')
    if (not speaker or speaker in {'你', '您', '谁', '大家'} or ',' in speaker
            or speaker.endswith(('合同', '条例', '办法', '规定', '解释', '最高法'))
            or len(issue) < 2 or ',' in issue or issue in {'此事', '这件事', '本案', '该事'}):
        return '', ''
    return speaker, issue


def statement_focus(question: str) -> tuple[str, str]:
    """Return literal speaker and issue hints. Never infer authorship from them."""
    text = unicodedata.normalize('NFKC', question).strip().rstrip('。!? ')
    yes_no = text.endswith('吗')
    text = text.rstrip('呢吗 ')
    if not text or len(text) > 180 or _RESEARCH.search(text):
        return '', ''
    text = re.sub(r'\s+', '', text)
    text = re.sub(r'当庭|在(?:调解|庭审|开庭|质证|仲裁|谈判)(?:时|中|期间),?', '', text)
    text = re.sub(r'^(?:请问|请|帮我|查一下|核对一下|梳理|整理|摘录|本案中|本案里|案卷中|,)+', '', text)
    # “关于交付时间，乙公司有何答复” and “乙公司对交付时间有何答复”.
    reverse = re.fullmatch(r'(?:对于|关于|针对|就|对)([^,]+),(.+)', text)
    topic = ''
    if reverse:
        topic, text = reverse.groups()
    # “是否同意/承诺” asks about actual conduct, not whether to consent.
    consent = re.fullmatch(r'(.+?)(?:是否|有没有|有无|可曾)(?:曾经|曾|已经|明确|书面|出具过|作出过)*'
                           r'(?:表示同意|同意|认可|确认|答应|承诺|否认)(?:过|了)?(.*)', text)
    if not consent and yes_no:
        consent = re.fullmatch(r'(.+?)(?:书面)?(?:同意|认可|确认|答应|承诺|否认)(.+?)了?', text)
    if consent:
        speaker, action = consent.groups()
        about = _ABOUT.fullmatch(speaker)
        if about:
            speaker, topic = about.groups()
        return _focus(speaker, topic + action)
    speech = _SPEECH.search(text)
    if speech:
        opening = text[:speech.start()].rstrip('的,')
        if topic:
            return _focus(opening, topic)
        match = _ABOUT.fullmatch(opening)
        if match:
            return _focus(*match.groups())
    # “甲公司是如何回应延期交付的” or “乙方承诺的交货期限是什么”.
    match = re.fullmatch(rf'(.+?)(?:是)?(?:怎么|如何|怎样)(?:{_VERB})(.+)', text)
    if not match:
        match = re.fullmatch(r'(.+?)(?:书面)?(?:承诺|答应|同意)(?:于)?(?:何时|什么时候|多久后)(.+)', text)
    if not match:
        match = re.fullmatch(r'(.+?)(?:书面)?(?:承诺|陈述|回复|确认|说明)的(.+?)(?:是什么|为多少|是多久)', text)
    return _focus(*match.groups()) if match else ('', '')


def retrieval_statement_focus(question: str) -> tuple[str, str]:
    """Find a statement subquestion for retrieval only, preserving other tasks."""
    for clause in re.split(r'[。！？!?；;\n]|[，,](?=并|另|再|同时|请|结合|分析)', question):
        focus = statement_focus(clause)
        if focus[0]:
            return focus
    return '', ''

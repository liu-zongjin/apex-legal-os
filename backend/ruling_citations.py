"""Link a confirmed payment direction to the operative clause of the earlier judgment."""
from __future__ import annotations

import re
import unicodedata

from .ask_combined import MARKER, _AMOUNT_LITERAL, _literal_key, _marker_number, derived_file_row
from .case_folder_focus import SECONDARY
from .evidence_semantics import _reported_assertion, event_scope, event_scope_conflict
from .judicial_sms_parsing import extract_case_numbers
from .legal_provisions import _chinese_number_to_int


_NUMBER = r'[一二三四五六七八九十百零〇\d]{1,5}'
_ITEM = rf'第(?P<num>{_NUMBER})项'
_VALUE = rf'(?P<subject>[^,。;:!?、\n]{{2,80}}?)(?P<amount>{_AMOUNT_LITERAL})(?=[,。;)！!?、\n]|$)'
_NAME = r'[\w()·]{1,64}?'
_DIRECTION = rf'(?P<payer>{_NAME})向(?P<recipient>{_NAME})(?:支付|给付)'
_TRIAL = re.compile(rf'(?:^|[。;\n])(?:(?:一审|原审)(?:法院)?判决(?:如下)?[:,]?{_ITEM}(?:为|即|:)?'
                    rf'|(?:本院)?判决如下:\n?(?P<listed>{_NUMBER})、){_DIRECTION}{_VALUE}')
_UPHELD = re.compile(rf'(?:^|[。;\n])(?:本院|二审(?:法院)?)判决(?:如下)?[:,]?\n?(?:{_NUMBER}、\n?)?'
                      rf'维持(?:原判|原审判决|一审判决){_ITEM}[,:(]?(?:即|为)?(?:给付|支付){_VALUE}')
_DECLARED = re.compile(rf'(?:给付|支付|付款)(?:方|人)(?:为|是|:)(?P<payer>{_NAME}),'
                       rf'(?:受领|收款|收取)(?:方|人)(?:为|是|:)(?P<recipient>{_NAME})(?=[,。;]|$)')
_DIRECT = re.compile(rf'(?:^|[,:(]|即|判令|由)(?:即|由|判令)?{_DIRECTION}')
_AMOUNT = re.compile(_AMOUNT_LITERAL)
_ORDINAL = re.compile(rf'(?:原判|(?:原审|一审)(?:判决)?|维持的?){_ITEM}')
_DOCKET_ORDER = re.compile(rf'(?:(?:因此|综上|故),)?民终\d+号维持的?(?:原判)?{_ITEM}')
_ROLE_LABEL = re.compile(r'^,?(?:的?(?:给付|支付)双方(?:及金额)?)?(?:为|即|是)?:?')
_EXCLUDE = re.compile(r'请求|诉请|主张|辩称|假设|是否|如果|若|没有|并非|未|否认|待核|[?？]|撤销|改判|另案|另一案|'
                      r'不(?:予|能|属于|是|成立|属实|再?维持)|方向.{0,12}相反')
_NON_JUDGMENT = re.compile(r'起诉状|答辩状|上诉状|代理意见|代理词|案件梳理|我方主张')
_STAGE = re.compile(r'维持|(?:终审|二审)[^。；;\n]{0,20}(?:保留|判付|判决|给付)')
_ONLY_PAYER = re.compile(
    r'(?:判决|主文|裁判)中(?:明确)?(?:写明|载明|列明)(?P<role>给付双方|付款双方)的(?:是|为)[^，。；：“]{0,12}：'
    rf'“(?P<quote>(?:另判|判令|另行判令)[\w()（）·]{{2,64}}?(?:退还|退回|返还|支付|给付)'
    rf'(?:押金|保证金|定金|租金|工程款|货款|借款|价款){_AMOUNT_LITERAL})”')
_COMPARE = re.compile(rf'与(?P<docket>民终\d+号)所?维持的?(?:原判)?{_ITEM}的?(?:给付|付款)方向相反')


def ruling_instruction(question):
    if not re.search(r'判决|判项|判付|原判|一审|二审|本审|原审|终审|改判|再审|民终|裁判主文', question):
        return ''
    return ('\n核对裁判时先按案号区分不同案件。原判判项的内容和给付双方引原判，维持或撤销引本审。'
            '同句涉及两份裁判就同时标注，紧跟该分句。区分上诉身份与付款角色，不能用前者推断后者。'
            '分别核对主文和理由，只有结果时不得声称材料提供了理由。缺失说明仅限问题所需，勿否定已提供的信息。'
            '概括用自己的话，不加引号。只有逐字摘录才用引号，逐字核对所引片段，保留原文标点。')


def _compact(text):
    return re.sub(r'[^\S\n]+|\*\*', '', unicodedata.normalize('NFKC', text))


def _number(match):
    value = match['num'] or match['listed']
    return int(value) if value.isdecimal() else _chinese_number_to_int(value)


def _native(row, direct):
    if (row.get('derived') or derived_file_row(row) or row.get('unverified_text')
            or row.get('vision') or row.get('ocr')):
        return ''
    if not direct and row.get('kind') != 'files':
        return ''
    path = row.get('relative_path') or row.get('source') or ''
    if not path or SECONDARY.search(path) or _NON_JUDGMENT.search(path):
        return ''
    return row.get('chunk_text' if direct else 'file_span') or ''


def _trials(items, direct, cited):
    for n, row in enumerate(items, 1):
        # Complete reading can filter references during batch synthesis.
        if direct and '_file_index' in row and n not in cited:
            continue
        text = _native(row, direct)
        if '判决' not in text or '向' not in text:
            continue
        text = _compact(text)
        if not re.search(r'(?:一审|原审)(?:民事)?判决书|民初\d+号', text):
            continue
        if _NON_JUDGMENT.search(text) or re.search(r'上诉人|二审判决|终审判决|原审法院认为', text):
            continue
        for match in _TRIAL.finditer(text):
            yield n, match


def _same_matter(lower, upper):
    return (lower.get('case_id') == upper.get('case_id')
            and lower.get('session_id') == upper.get('session_id')
            and (lower.get('source') or lower.get('relative_path')) !=
                (upper.get('source') or upper.get('relative_path')))


def _parties(match):
    return (re.sub('^被告', '', match['payer']) or match['payer'],
            re.sub('^原告', '', match['recipient']) or match['recipient'])


def _docket(text, stage):
    """Prefer a full number, distinguishing absent ('') from ambiguous (None)."""
    if stage not in text:
        return ''
    short = set(re.findall(rf'{stage}\d+号', text))
    full = [d for d in extract_case_numbers(text) if stage in d] if '(' in text else []
    if len(short) > 1 or len(full) > 1:
        return None
    return next(iter(full or short), '')


def _matches_docket(expected, source, stage):
    # Only an abbreviated reference can match by suffix.
    return expected is not None and (not expected or (_docket(source, stage) or '').endswith(expected))


def _matching_trials(trials, items, upper, order):
    text = order.string
    docket = _docket(text, '民初')
    ordinal = _number(order)
    for n, finding in trials:
        if not _same_matter(items[n-1], upper) or _number(finding) != ordinal:
            continue
        if finding['subject'] != order['subject'] or not _matches_docket(docket, finding.string, '民初'):
            continue
        parties = _parties(finding)
        if parties[0] != parties[1] and all(len(p) >= 2 and p in text for p in parties):
            yield n, finding


def _same_subject(text, direction, order):
    subject = order['subject']
    if event_scope_conflict(event_scope(text), event_scope(subject)):
        return False
    if direction.re is _DIRECT:
        return text[direction.end():].startswith(subject)
    # A summary may omit the contract prefix, but must still identify the award.
    short = re.sub(rf'^.{{1,32}}?合同(?:第{_NUMBER}期)?', '', subject)
    return subject in text or (len(short) >= 3 and short in text)


def focus_ruling_quote(card, span, claims):
    """Keep the literal operative passage visible even past the default card prefix."""
    claims = [_compact(c) for c in claims]
    amounts = {_literal_key(a) for claim in claims for a in _AMOUNT.findall(claim)}
    if not amounts:
        return
    for match in re.finditer(rf'[^。\n]+(?:\n[ \t]*(?:{_NUMBER}、|维持)[^。\n]*){{0,2}}。?', span):
        sentence = match[0]
        if '判决' not in sentence:
            continue
        compact = _compact(sentence)
        order = _TRIAL.search(compact) or _UPHELD.search(compact)
        if (order and _literal_key(order['amount']) in amounts
                and any(order['subject'] in c and
                        (not (ordinal := _ORDINAL.search(c)) or _number(ordinal) == _number(order)) for c in claims)):
            if sentence not in card['quote'] and len(sentence) <= 600:
                card['quote'] = sentence
            break


def _affirmed_order(numbers, appeal_text, text, ordinal, amount):
    docket = _docket(text, '民终')
    upheld = None
    for n in numbers:
        appeal = appeal_text(n)
        if not _matches_docket(docket, appeal, '民终'):
            continue
        if _NON_JUDGMENT.search(appeal) or not re.search(r'二审(?:民事)?判决书|终审判决|民终\d+号', appeal):
            continue
        for order in _UPHELD.finditer(appeal):
            if ordinal is not None and ordinal != _number(order):
                continue
            if _literal_key(order['amount']) == amount:
                if upheld:
                    return None
                upheld = n, order
    return upheld


def _listed_order(previous, text, following, refs, source):
    """Only join adjacent role/amount bullets under an explicit docket and order."""
    title = _compact(previous).lstrip('#')
    if not _DOCKET_ORDER.fullmatch(title) or not re.fullmatch(rf'[-*]?(?:给付|支付)双方:{_DIRECTION}', text):
        return ''
    value = _compact(following)
    citation = refs.search(value)
    if not citation or citation[0] != _compact(source) or value[citation.end():].strip('。'):
        return ''
    amounts = value[:citation.start()].rstrip('。')
    if not re.fullmatch(rf'[-*]?金额:{_AMOUNT_LITERAL}(?:\({_AMOUNT_LITERAL}\))?', amounts):
        return ''
    return title + '为' + text.split(':', 1)[1] + amounts.split(':', 1)[1]


def complete_ruling_citations(answer, items, warnings, *, file_marker=None):
    """Use only a uniquely linked, already supplied original. Never infer roles from appeal status."""
    if not re.search(r'向|(?:给付|支付|付款)(?:[方人]|双方)', answer):
        return answer
    if not _STAGE.search(answer) and not _ONLY_PAYER.search(answer):
        return answer
    direct = file_marker is not None
    marker = file_marker or MARKER
    refs = re.compile(rf'{marker.pattern}(?:[ \t]*{marker.pattern})*')
    cited = {_marker_number(m) for m in marker.finditer(answer)}
    trials = None
    appeals = {}
    verified = {}
    changes = []
    offset, fence = 0, ''

    def warn(message):
        if message not in warnings:
            warnings.append(message)

    def appeal_text(n):
        if n not in appeals:
            appeals[n] = _compact(_native(items[n-1], direct))
        return appeals[n]

    lines = answer.splitlines(keepends=True)
    heading = ''
    for index, line in enumerate(lines):
        base, offset = offset, offset + len(line)
        content = line.lstrip()
        previous = heading
        if content:
            heading = content.strip() if content.startswith('#') and not fence else ''
        if content.startswith(('~~~', '```')):
            fence = '' if fence and content.startswith(fence) else fence or content[:3]
            continue
        if fence or content.startswith(('|', '>', '#')) or '`' in line:
            continue
        start = 0
        for group in refs.finditer(line):
            before = line[start:group.start()]
            origin = base + start
            start = group.end()
            numbers = [_marker_number(m) for m in marker.finditer(group[0])]
            if any(not 1 <= n <= len(items) for n in numbers):
                continue
            # A single terminal reference may follow both the affirmed and vacated clauses.
            raw = re.sub(r'《[^》\n]+》[^。；\n]{0,30}$', '', before).rstrip(' \t。')
            clause = re.split(r'[。！？]', raw)[-1].split('；', 1)[0]
            text = _compact(clause)
            if _reported_assertion(text, is_claim=True) or line[group.end():].lstrip().startswith(('？', '?')):
                continue
            # Distinguish a one-sided operative quote from the parties named elsewhere.
            single = _ONLY_PAYER.search(clause)
            if (single and not _EXCLUDE.search(text) and not re.search(r'向|给了|支付给|退给|返还给|及|双方|分别|与', single['quote'])
                    and any(single['quote'] in _native(items[n-1], direct) for n in numbers)):
                at = origin + before.rfind(clause)
                changes.append((at + single.start('role'), at + single.end('role'), '给付义务人'))
                warn('该判项引句仅写明给付义务人，未列受领人。已收窄对引句的说明。')
                continue
            # A later contrast can refer back to an order already verified in this answer.
            contrast = _COMPARE.search(text)
            if contrast and not re.search(r'否认|是否|并非|不是|未必|假设|[?？]', text):
                linked = {n for (app, ordinal), n in verified.items()
                          if app in numbers and ordinal == _number(contrast)
                          and _matches_docket(contrast['docket'], appeal_text(app), '民终')}
                if len(linked) == 1 and not linked.intersection(numbers):
                    n = linked.pop()
                    pos = base + group.end()
                    changes.append((pos, pos, f'[FILE:{n}]' if direct else f'【依据{n}】'))
                    warn('比较给付方向时已补引前文核对过的同案原判。')
                continue
            if previous and index + 1 < len(lines) and '双方:' in text:
                text = _listed_order(previous, text, lines[index + 1].strip(), refs, group[0]) or text
            if _EXCLUDE.search(text) or not _STAGE.search(text):
                continue
            title = _DOCKET_ORDER.match(text)
            ordinal = title or _ORDINAL.search(text)
            detail = _ROLE_LABEL.sub('', text[title.end():]) if title else text
            # A missing comma in “原判第二项即…” must not make the order part of the name.
            start_at = 0
            if ordinal and not title and text.startswith(('即', '由', '判令'), ordinal.end()):
                start_at = ordinal.end()
            direction = _DECLARED.search(detail) or _DIRECT.search(detail, start_at)
            if not direction:
                continue
            amounts = _AMOUNT.findall(text)
            keys = {_literal_key(a) for a in amounts}
            if len(keys) != 1:
                continue
            amount = keys.pop()
            upheld = _affirmed_order(numbers, appeal_text, text, _number(ordinal) if ordinal else None, amount)
            if not upheld:
                continue
            appeal_index, order = upheld
            # A short recap may identify the award by docket, ordinal and amount alone.
            brief = title and re.fullmatch(rf'{_AMOUNT_LITERAL}(?:\({_AMOUNT_LITERAL}\))?', detail[direction.end():])
            if brief and not re.search(r'民初\d+号', order.string):
                warn('原判案号不明，请核实给付方向。')
                continue
            if not brief and not _same_subject(detail, direction, order):
                warn('所述给付项目与原判主文未能核对，请核实给付方向。')
                continue
            if trials is None:
                trials = list(_trials(items, direct, cited))
            matches = list(_matching_trials(trials, items, items[appeal_index-1], order))
            if len(matches) != 1 or _literal_key(matches[0][1]['amount']) != amount:
                warn('未能以唯一对应的原判主文核对给付方向，请核实给付双方。')
                continue
            n, trial = matches[0]
            stated, actual = _parties(direction), _parties(trial)
            if stated != actual:
                warn('所述给付方向与原判主文不一致，请核实给付双方。')
                if stated == actual[::-1]:
                    left = origin + before.rfind(clause)
                    prefix = re.match(r'\s*(?:[-+*] )?', clause)[0]
                    changes.append((left, left + len(clause), prefix + '给付方向与原判相反，待核实（' + amounts[0] + '）'))
                continue
            verified[appeal_index, _number(order)] = n
            if n in numbers:
                continue
            extra = f'[FILE:{n}]' if direct else f'【依据{n}】'
            pos = base + group.end()
            if '；' in raw[raw.rfind(clause):]:
                pos = origin + before.rfind(clause) + len(clause)
                extra = (f'[FILE:{appeal_index}]' if direct else f'【依据{appeal_index}】') + extra
            changes.append((pos, pos, extra))
            warn('已按两审主文核对给付方向，在对应分句补引原判。')
    for left, right, replacement in reversed(changes):
        answer = answer[:left] + replacement + answer[right:]
    return answer

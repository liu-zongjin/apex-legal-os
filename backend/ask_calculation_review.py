"""Bounded local checks on a cited answer. Never infer a legal obligation from arithmetic."""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal
from operator import eq, ge, gt, le, lt
from typing import NamedTuple

from .ai_citation_reviews import CALCULATION_COLUMNS
from .ask_combined import _AMOUNT_LITERAL, _QUOTE, _SOURCE_MARKER, _literal_key, _prose_lines, unverified_file_text

_NUMBER = r'(?:[0-9]{1,3}(?:,[0-9]{3}){1,5}|[0-9]{1,18})(?:\.[0-9]{1,6})?'
_SUM = re.compile(rf'({_NUMBER}%?(?: *[+×*-] *{_NUMBER}%?){{1,16}}) *= *(-?{_NUMBER})(?: *元)?')
_YUAN_SUM = re.compile(rf'({_NUMBER} *元(?: *[+-] *{_NUMBER} *元){{1,16}}) *= *(-?{_NUMBER}) *元')
_ROWS = re.compile(r'(现状|前表|上表|原表|原台账)?第([0-9]{1,3}(?:[、,，至到–—-][0-9]{1,3}){0,30})行')
_ROW_VALUE = re.compile(rf'(?<![\d.])第(\d{{1,3}})行\s*({_NUMBER})(?![\d.])')
_MONEY = re.compile(rf'(?<![\d.,]){_AMOUNT_LITERAL}')
_RELATIONS = {'=': eq, '<': lt, '>': gt, '≤': le, '≥': ge, '<=': le, '>=': ge}


def _normalize_math(text):
    text = unicodedata.normalize('NFKC', text.replace('−', '-'))
    # Never split a digit group into a valid-looking suffix of an equation.
    text = re.sub(r'(?<!\d),|,(?!\d)|(?<=元)\((?=[\u4e00-\u9fff])', '。', text)
    return re.sub(r'(?<!\d)\*\*([^*]+)\*\*(?!\d)', r'\1', text)


def _equations(line):
    """Yield only whole sums with an independently computed left-hand side."""
    from .case_local_compute import calculate
    for chunk in re.finditer(r'[\d,. 元+*/%×÷()=-]+', line):
        expression = chunk[0].strip()
        if '=' not in expression:
            continue
        before = line[max(0, chunk.start() - 32):chunk.start()]
        if expression.startswith('=') and before[-1:].isalpha():
            expression = expression[1:].lstrip()
        elif re.search(r'(?:[A-Za-z_]|[+*/×÷-]\s*[\u4e00-\u9fff]{1,16})$', before):
            continue
        match = _SUM.fullmatch(expression) or _YUAN_SUM.fullmatch(expression)
        if not match or line.startswith(('万', '亿', '千', 'e', 'E'), chunk.end()):
            continue
        try:
            value = calculate(match[1].replace(',', '').replace('元', '').replace('×', '*').replace('%', '/100'))
        except ValueError:
            continue
        amount = Decimal(match[2].replace(',', ''))
        expected = Decimal(value)
        rounded = expected.as_tuple().exponent < -2 and abs(expected - amount) <= Decimal('0.005')
        yield match, amount, '' if rounded or expected == amount else value


def _relation_gap(text):
    """Check whole numerical comparisons and chained substitutions in a calculation cell."""
    from .case_local_compute import calculate
    for part in re.split(r'[;。\n]|,(?!\d)', text):
        expr = part
        if re.fullmatch(r'[\d.,]+元(?:[<>]=?|[≤≥])[\d.,]+元', expr):
            expr = expr.replace('元', '')
        else:
            expr = re.sub(r'(?<=\d)(?:元|度|件|份|次|小时|分钟|天|日|分|点|人|箱)$', '', expr)
        if not re.fullmatch(r'[\d.,+*/×÷()-]{1,96}(?:(?:[<>]=?|[=≤≥])[\d.,+*/×÷()-]{1,96}){1,6}', expr):
            continue
        sides = re.split(r'([<>]=?|[=≤≥])', expr)
        if _SUM.fullmatch(expr):
            continue  # ordinary equations are checked by sum_mismatch
        if re.search(r'[×*÷/]{2}', expr) or any(not re.fullmatch(_NUMBER, n) for n in re.findall(r'[\d.,]+', expr)):
            continue
        try:
            values = [Decimal(calculate(s.replace(',', '').replace('×', '*').replace('÷', '/'))) for s in sides[::2]]
        except ValueError:
            continue
        for op, a, b in zip(sides[1::2], values, values[1:]):
            if not _RELATIONS[op](a, b) and not (op == '=' and abs(a-b) <= Decimal('0.005')):
                return f'算式中的“{a:.16g}{op}{b:.16g}”不成立，请核对代入值和适用条件。'
    return ''


def _references(text):
    previous, upstream = set(), set()
    for earlier, group in _ROWS.findall(text):
        target = upstream if earlier else previous
        for part in re.split('[、,，]', group):
            ends = [int(n) for n in re.split('[至到–—-]', part)]
            if 1 <= ends[0] <= ends[-1] <= 200 and len(ends) <= 2:
                target.update(range(ends[0], ends[-1] + 1))
            else:
                target.add(0)
    return previous, upstream


def _amounts(text):
    text = _normalize_math(text)
    text = re.sub(rf'(?<=\d)、(?=(?:{_NUMBER}、){{0,20}}{_NUMBER}元)', '元、', text)
    values = {_literal_key(m[0])[1] for m in _MONEY.finditer(text)}
    # A source table can declare yuan only once in its last column heading.
    if re.search(r'[（(]元[）)][。:：]?[ \t]*\n', text):
        values.update(Decimal(n.replace(',', '')) for n in re.findall(rf'(?m)[ \t]({_NUMBER})[ \t]*$', text))
    return values


def _ledger_headers(answer):
    """Find headings outside code, even when the first data row has a missing cell."""
    for index, line in _prose_lines(answer, numbered_lines=True):
        if '取数依据' in line and tuple(v.strip(' *') for v in line.strip().strip('|').split('|')) == CALCULATION_COLUMNS:
            yield index


def align_calculation_tables(answer):
    """Repair only a misplaced delimiter count, never shift or rewrite data cells."""
    if '取数依据' not in answer or len(answer) > 12000:
        return answer
    from .ai_artifacts import markdown_table
    lines = answer.splitlines(keepends=True)
    for i in _ledger_headers(answer):
        if i + 2 >= len(lines):
            continue
        sep = lines[i + 1].strip()
        if re.fullmatch(r'\|(?:\s*-{3,}\s*\|)+', sep) and sep.count('|') != len(CALCULATION_COLUMNS) + 1:
            fixed = '|' + '---|' * len(CALCULATION_COLUMNS) + '\n'
            if markdown_table([lines[i], fixed, lines[i + 2]], 0):
                lines[i + 1] = fixed
    return ''.join(lines)


def _file_numbers(sources):
    """Metadata can disambiguate an explicit file name, never substantiate a number."""
    names = {}
    for source in sources[:200]:
        match = re.fullmatch(r'file-(\d+)', str(source.get('id')))
        if not match or source.get('citation_index') or source.get('source_type') not in ('local_attachment', 'local_file'):
            continue
        title = ''.join((source.get('title') or '').split())
        for name in (title, re.sub(r'\.\w{1,6}$', '', title)):
            if name:
                names.setdefault(name, set()).add(f'[FILE:{match[1]}]')
    return names


class _Entry(NamedTuple):
    amounts: set
    scope: dict
    quote: str = ''
    unverified: frozenset = frozenset()
    balance: Decimal = Decimal(0)
    refs: frozenset = frozenset()


_TRANSFER = re.compile(r'(?:[^:：]{1,16}[:：])?([\w-]{1,36}?)(?:→|向|直付|支付|付|汇给)'
                       r'([\w-]{1,36}?)(?:支付|直付|付款|汇款)?(?:（[^）]{1,48}）)?')


def _linked_settlement(payer, creditor, beneficiary, text):
    """Require an explicit debt chain and affirmative joint credit in the same source."""
    from .evidence_semantics import evidence_roles
    text = re.sub(r'[ \t]', '', text)
    def owes(a, b):
        return re.search(re.escape(a) + r'(?:尚欠|欠付?|应付给?|应向|须向)' + re.escape(b), text)
    if (not owes(payer, creditor) or not owes(creditor, beneficiary) or owes(payer, beneficiary)
            or re.search(r'额度已满|用尽|失效|各自独立|不再(?:抵|冲)|取消(?:抵|冲)', text)):
        return False
    for clause in re.split('[。！？；\n]', text):
        if (beneficiary in clause and re.search(r'收|到账|入账', clause)
                and re.search(r'(?:同步|同时|同额|一并).{0,4}(?:冲|减|抵)', clause)
                and not re.search(r'不|未|否认|争议|已满|用尽|失效|取消|主张|认为|称|拟议', clause)
                and '当事人陈述' not in evidence_roles(clause)):
            return True
    return False


def _payment_gap(number, subject, context, origin, scope, payments, outputs, excerpts):
    """Check disbursements against a common obligation, without rewriting legal conclusions."""
    from .evidence_semantics import event_scope_conflict
    if re.search('若|假设|情形|方案|或者|任选|主张|不计|待核|争议', context):
        return ''
    transfer = _TRANSFER.fullmatch(subject)
    if not transfer:
        return ''
    payer, creditor = transfer.groups()
    residual = bool(re.search(r'其余|余下|剩余|余款', context))
    current = (number, creditor, origin, scope)
    payments.setdefault((payer, residual), []).append(current)
    for other in payments.get((payer, not residual), ()):
        if creditor == other[1] or origin == other[2]:
            continue
        first, second = (other, current) if residual else (current, other)
        n, beneficiary, source, direct_scope = first
        m, recipient, balance_row, rest_scope = second
        direct, rest = outputs[source], outputs[balance_row]
        if event_scope_conflict(direct_scope, rest_scope) or event_scope_conflict(direct.scope, rest.scope):
            continue
        if any(_linked_settlement(payer, recipient, beneficiary, excerpts[r].quote)
               for r in direct.refs & rest.refs):
            return (f'序号{n}、{m}同一付款人合计拟付{direct.balance + rest.balance}元。'
                    f'序号{m}已列足序号{balance_row}的余额{rest.balance}元，'
                    f'请核对序号{n}的{direct.balance}元是否也应冲减该余额，以及剩余可抵额度。')
    return ''


def _row_amounts(original, basis, entries, previous, outputs, scope, label, problems, hints):
    """Pass on cited values and checked results. A model's assertion cannot verify itself."""
    from .evidence_semantics import event_scope_conflict
    checked = 0
    inputs = set().union(*(entry.amounts for entry in entries))
    pending = set().union(*(entry.unverified for entry in entries))
    stated = _amounts(original)
    values = (_amounts(basis) & inputs) - stated
    # A table may put the subtraction in the source column and only the result in the last cell.
    if re.fullmatch(_AMOUNT_LITERAL, original):
        formula = re.split('[：:；;]', _normalize_math(basis))[-1]
        if _SUM.fullmatch(formula + '=' + original):
            original = formula + '=' + original
    for statement in re.split(r'[;。\n]', original):
        part = _ROW_VALUE.sub(r'\2', statement)
        bound = True
        if part != statement:
            literal = re.fullmatch(_AMOUNT_LITERAL, part)
            equation = _SUM.fullmatch(part) or _YUAN_SUM.fullmatch(part)
            for n, raw in _ROW_VALUE.findall(statement.partition('=')[0]):
                if int(n) not in previous or not (literal or equation):
                    continue
                operand = _literal_key(part)[1] if literal else Decimal(raw.replace(',', ''))
                source = outputs[int(n)]
                if operand in source.amounts and not event_scope_conflict(scope, source.scope):
                    continue
                bound = False
                if not source.unverified or event_scope_conflict(scope, source.scope):
                    money = part if literal else raw + '元'
                    problems.setdefault('row', f'{label}代入的{money}与所指第{n}行的金额或期次未对应，请核对归属。')
        if not bound:
            continue  # A matching amount elsewhere cannot validate an explicit row substitution.
        for match, amount, error in _equations(part):
            if not match[0].endswith('元'):
                continue
            if re.search(r'[×*%]', match[1]):
                # The arithmetic alone does not establish the rate or count.
                # Keep the result pending for downstream rows.
                continue
            checked += 1
            terms = {Decimal(x.replace(',', '')) for x in re.findall(_NUMBER, match[1])} - {0}
            missing = terms - inputs
            for value in sorted(missing - pending):
                candidates = [i for i, entry in outputs.items() if (value in entry.amounts or value in entry.unverified)
                              and not event_scope_conflict(scope, entry.scope)]
                if candidates and not previous:
                    if len(hints) < 3:
                        rows = '、'.join(map(str, candidates[:3]))
                        hints.append(f'{label}未注明{value}元的来源，同额见序号{rows}，归属待核。')
                elif part == match[0]:
                    problems.setdefault('input', f'{label}的{value}元在该行所引片段或前序结果中未定位，请核对取数。')
            if not missing and not error:
                values.add(amount)
                if part == original and '元' in match[1]:
                    stated = {amount}
        if '=' not in part:
            values.update(_amounts(part) & inputs)
        else:
            pending.update(_amounts(part) - values)
        inputs.update(values)
    unresolved = stated - values
    plain_link = len(previous) == 1 and re.fullmatch(r'第\d{1,3}行', basis)
    if (unresolved - pending and inputs and (not previous or plain_link) and re.fullmatch(_AMOUNT_LITERAL, original)
            and not any(unresolved & entry.amounts and not event_scope_conflict(scope, entry.scope)
                        for entry in outputs.values()) and _literal_key(original)[1]):
        problems.setdefault('input', f'{label}直接列出的{original}在所引片段或前序结果中未定位，请核对取数。')
    return values, checked, frozenset(unresolved)


def trace_calculations(answer, cards, question, sources=()):
    """Resolve explicit backward links. A new numbering sequence starts a new scope."""
    if '取数依据' not in answer or len(answer) > 12000:
        return '', ''
    from .evidence_semantics import event_scope, event_scope_conflict, evidence_gap
    excerpts = {}
    names = _file_numbers(sources or cards)
    for card in cards:
        if (card.get('source_type') not in ('local_attachment', 'local_file', 'article')
                or unverified_file_text(card) or card.get('citation_status') == 'candidate'):
            continue
        marker = (f"【依据{card['citation_index']}】" if card.get('citation_index')
                  else re.sub(r'^file-(\d+)$', r'[FILE:\1]', str(card.get('id'))))
        if card.get('quote') and _SOURCE_MARKER.fullmatch(marker):
            text = card['quote'][:1200]
            excerpts[marker] = _Entry(_amounts(text), event_scope(text), text, refs=frozenset([marker]))
    if not excerpts:
        return '', ''
    count = linked = checked = pending_rows = 0
    problems, hints = {}, []
    outputs, prior, payments = {}, {}, {}
    last = 0
    from .ai_artifacts import markdown_table
    lines = answer.splitlines(keepends=True)
    for t, start in enumerate(_ledger_headers(answer), 1):
        table = markdown_table(lines, start)
        # Markdown stops at the first malformed row. Never report its valid prefix as 100%.
        end = start + (len(table) + 1 if table else 1)
        if not table and end < len(lines) and re.fullmatch(r'[\s|:-]+', lines[end]):
            end += 1
        while end < len(lines) and re.match(r'^\s*\|?\s*\d{1,3}\s*\|', lines[end]):
            problems.setdefault('table', f'第{t}张表从第{max(len(table), 1)}行起格式不完整，后续明细未自动核验。')
            count += 1
            end += 1
        if not table:
            continue
        for pos, row in enumerate(table[1:], 1):
            count += 1
            number, subject, when, basis, result = [''.join(v.strip(' *').split()) for _, v in row]
            label = f'第{t}张表的第{pos}行'
            if pos == 1 and number == '1':
                prior, outputs = outputs, {}
                payments.clear()
                last = 0
            last += 1
            original = _normalize_math(_SOURCE_MARKER.sub('', result))
            expr = _ROW_VALUE.sub(r'\2', original)
            if gap := _relation_gap(expr):
                problems.setdefault('formula', f'{label}{gap}')
            context = '；'.join((subject, when, basis, result))
            refs = set(_SOURCE_MARKER.findall(context))
            refs.update(f'【依据{n}】' for n in re.findall(r'(?<!【)依据(\d{1,3})(?!\d)', basis))
            # Only an explicit file name can identify the source. An intervening
            # quotation belongs to the claim and is checked separately.
            attribution = _QUOTE.sub('', basis)
            for name, ref in re.findall(r'(?:^|[；;、]|《)([^《》；;、，,：:\[\]]{1,160})》?[，,：:]?(\[FILE:\d+\])', attribution):
                matches = names.get(name, ())
                if len(matches) == 1 and ref not in matches:
                    problems.setdefault('name', f'{label}所写文件名对应{next(iter(matches))}，与标注的{ref}不同，请核对凭据。')
            previous, upstream = _references('；'.join((subject, when, basis)))
            # The result may describe the current row or point ahead to a later decision.
            # It can only contribute earlier dependencies, never justify itself.
            earlier, prior_refs = _references(result)
            previous.update(n for n in earlier if n < last)
            previous.update(int(n) for n, _ in _ROW_VALUE.findall(result) if int(n) not in prior_refs)
            upstream.update(prior_refs)
            if (number != str(last) or any(v in ('', '—', '-') for v in (subject, when, result))
                    or not (refs or previous or upstream) or not refs <= excerpts.keys()
                    or not previous <= outputs.keys() or not upstream <= prior.keys()):
                problems.setdefault('link', f'{label}的主体、条件、凭据或前序行未能完整对应。')
                continue
            scope = event_scope(subject + '，' + when)
            linked_entries = [excerpts[r] for r in refs]
            linked_entries.extend(outputs[n] for n in previous)
            linked_entries.extend(prior[n] for n in upstream)
            applicable = [entry for entry in linked_entries if not event_scope_conflict(scope, entry.scope)]
            if not applicable:
                problems.setdefault('scope', f'{label}列明的合同或期次与所引片段或前序行不符。')
                continue
            if len(refs) == 1 and re.search(r'已付|已收|已支付|已到账|实际支付|实际收到', subject + when):
                if gap := evidence_gap(subject + '，' + when, [linked_entries[0].quote]):
                    problems.setdefault('event', f'{label}需核对履行依据。{gap}')
            if '假设' in when or '假设' in subject:
                for clause in re.split(r'[。！？；\n]', question):
                    if re.search('假设|如果|假如|若', clause) and not event_scope_conflict(scope, event_scope(clause)):
                        applicable.append(_Entry(_amounts(clause), scope))
            if (re.search(r'(?:未见|缺少|未提供|无)[^。；]{0,12}(?:凭证|流水|回单|收据)', context)
                    and re.search(r'(?:实收|实付|实际收到|实际支付|已收|已付)(?:金额)?[为是:=]?0(?:\.0+)?元',
                                  _normalize_math(subject + '；' + result))
                    and not re.search(r'假设|若|如果|暂按|暂计|可证实|确认未|对账确认|仅统计', context)
                    and not any(0 in entry.amounts for entry in applicable)):
                problems.setdefault('event', f'{label}因缺少凭证列出实收或实付为零，请区分尚无证据和已证实未收付。')
            if ('+' in expr and re.search(r'未(?:到账|入账|收到|收讫|计入)|应([付收拨退])未\1', subject + when)
                    and re.search(r'实收|已收|可用|可分配', result) and not re.search(r'假设|若|如果|预计|届时', context)):
                problems.setdefault('event', f'{label}同时列有未收款项与可用金额，请核对是否已满足计入条件。')
            values, formulas, pending = _row_amounts(original, basis, applicable, previous, outputs, scope, label, problems, hints)
            checked += formulas
            pending_rows += bool(pending - {0})
            linked += 1
            balance = Decimal(0)
            result_amount = expr.rsplit('=', 1)[-1]
            if re.fullmatch(_AMOUNT_LITERAL, result_amount):
                amount = _literal_key(result_amount)[1]
                if amount in values and re.search('余额|结余|余款|冲减', subject):
                    balance = amount
                if amount and len(previous) == 1 and not upstream:
                    origin, = previous
                    if 'payment' not in problems and amount == outputs[origin].balance and (gap := _payment_gap(
                            last, subject, context, origin, scope, payments, outputs, excerpts)):
                        problems.setdefault('payment', gap)
            lineage = frozenset().union(*(entry.refs for entry in applicable))
            outputs[last] = _Entry(values, scope or (applicable[0].scope if len(applicable) == 1 else {}),
                                   unverified=pending, balance=balance, refs=lineage)
    if not count:
        return '', ''
    trace = f'核算明细中有{linked}/{count}行可沿编号查到引文。已查找{checked}个加减式的金额。'
    if pending_rows:
        trace += f'其中{pending_rows}行仍有金额未能独立核实。'
    trace += '数值匹配不能证明归属或条件成立。'
    return trace + ''.join(hints), ''.join(problems.values())


def sum_mismatch(text):
    """Check complete decimal expressions. Do not infer units, operands or allocations."""
    if len(text) > 12000 or not ('=' in text or '＝' in text):
        return ''
    for _, line in _prose_lines(text):
        if '`' in line or line.lstrip().startswith('>'):
            continue
        line = _normalize_math(re.sub(r'^\s*(?:[-*]|\d+[.)、])\s+', '', line))
        if '取数依据' in text:
            line = _ROW_VALUE.sub(r'\2', line)
        for match, _, value in _equations(line):
            if value:
                return f'算式“{match[0]}”的等号两侧不一致。按左侧数字复算为 {value}，请核对取数和相关结论。'
    return ''


def performance_gap(answer, cards):
    """Local files only. Missing wording in a snippet cannot disprove performance."""
    if (len(answer) > 12000 or not cards or len(cards) > 16
            or not any(c.get('source_type') == 'local_attachment' for c in cards)
            or any(c.get('source_type') not in ('local_attachment', 'article')
                   or unverified_file_text(c) or c.get('citation_status') == 'candidate'
                   or len(c.get('quote') or '') > 1200 for c in cards)):
        return ''
    from .evidence_semantics import untraced_performance
    lines = (line for _, line in _prose_lines(answer)
             if not line.lstrip().startswith(('>', '#')) and '`' not in line)
    return untraced_performance(lines, (c.get('quote') or '' for c in cards))


def timing_gap(question, answer):
    """Flag an unanswered timing comparison, not a finding of default."""
    if len(answer) > 12000 or not re.search(r'付款时间|履行时间|早晚|是否按时|逾期', question):
        return ''
    text = '。'.join(''.join(line.split()).replace('**', '') for _, line in _prose_lines(answer)
                    if not line.lstrip().startswith('>') and '`' not in line)
    if (not re.search(r'余款|余额|尚欠|剩余|未付', text) or not re.search(r'如果|情形|若|假设', text)
            or re.search(r'提前|早于|按时|按期|早\d|如期|在期限内', text)
            or len(set(re.findall(r'\d{4}年', text))) > 1):
        return ''
    day = r'(?:\d{4}年)?(0?[1-9]|1[0-2])月(0?[1-9]|[12]\d|3[01])日'
    paid = set(re.findall(day + r'(?:到账|入账|收讫)', text))
    if len(paid) != 1:
        return ''
    month, date = paid.pop()
    limits = [int(d) for m, d in re.findall(r'(?:到期日|截止日|履行期限|付款期限)[为是：]?' + day, text)
              if int(m) == int(month)]
    if limits and min(limits) < int(date) < max(limits):
        return f'回答列出不同期限。请分别核对{month}月{date}日到账的款项是否按期，以及未付余额是否已到期。'
    return ''


_COUNTERPARTS = {'买方': '卖方', '付款方': '收款方', '交货方': '收货方', '出借方': '借款方'}
_COUNTERPARTS.update({v: k for k, v in _COUNTERPARTS.items()})
_PERIOD_BALANCE = re.compile(r'(?:\d{1,2}月(?:底|末|\d{1,2}日)|期末|年末)(?:余额|结余)(?:[（(]元[）)])?')
_SCOPE = re.compile(r'合同|订单|编号|单号|批次|期次|期间|时点|日期|币种|版本|情形|场景|假设|方案|口径|标的')


def _total_gap(headers, rows):
    """Compare a final total only with a complete column of additive amounts."""
    from .case_local_compute import _SUMMARY
    if (len(rows) < 3 or rows[-1][0] not in ('合计', '总计')
            or any(_SUMMARY.fullmatch(r[0]) for r in rows[:-1])):
        return ''
    for i, title in enumerate(headers):
        total = rows[-1][i]
        if not re.fullmatch(_AMOUNT_LITERAL, total) or not re.search('金额|应收|应付|应退|应补|费用|支出|收入', title):
            continue
        if re.search('累计|单价|差额|余额|比例|净额|平均|上限', title):
            continue
        parts = [p for row in rows[:-1] for p in re.split('[;；、]', row[i])]
        # No nested totals, negative/qualified amounts, or inferred missing cells.
        matched = [re.fullmatch(rf'([\u4e00-\u9fff]{{0,12}})({_AMOUNT_LITERAL})', p) for p in parts]
        if not all(matched) or any(re.search('不|未|含|扣|减|待|另|共|合计|预计|其中|或|约|暂', m[1]) for m in matched):
            continue
        subtotal = sum(_literal_key(m[2])[1] for m in matched)
        if subtotal != _literal_key(total)[1]:
            return f'“{title[:36]}”列的分项相加为{subtotal}元，合计行列为{total}，请核对分项归属及扣减。'
    return ''


def table_mismatch(answer):
    """Advisory only. Compare explicit monetary fields, never infer who owes a debt."""
    if len(answer) > 12000 or '|' not in answer:
        return ''
    balances, last = {}, 0
    for offset, table in _prose_lines(answer, tables_only=True):
        if re.search(r'(?m)^\s*#|假如|假设|如果|情形|方案|口径|若', answer[last:offset]):
            balances.clear()
        last = offset
        headers = [v.strip().strip('*') for _, v in table[0]]
        formulas = [i for i, h in enumerate(headers) if h in ('算式', '计算式', '计算公式')]
        money = [i for i, h in enumerate(headers) if re.fullmatch(r'(?:.*金额|.*合计|结果|总额|余额|差额)(?:（元）|\(元\))', h)]
        balances_at = [(i, h) for i, h in enumerate(headers) if _PERIOD_BALANCE.fullmatch(h)]
        scope_columns = [(i, h) for i, h in enumerate(headers) if i and _SCOPE.search(h)]
        directions = {}
        rows = [[''.join(v.split()).strip('*') for _, v in row] for row in table[1:]]
        if not scope_columns and (gap := _total_gap(headers, rows)):
            return gap
        for cells in rows:
            name = cells[0]
            if len(formulas) == len(money) == 1:
                formula, total = cells[formulas[0]], cells[money[0]]
                if re.fullmatch(_NUMBER, total) and re.fullmatch(r'[\d,.+−×*＋－%-]+', formula):
                    if warning := sum_mismatch(f'{formula}={total}元'):
                        return warning
            if not name or len(name) > 60 or any('假设' in v or '如果' in v for v in cells):
                continue
            scope = tuple((h, cells[i]) for i, h in scope_columns)
            for index, header in balances_at:
                value = cells[index]
                if '元' in header and re.fullmatch(_NUMBER, value):
                    value += '元'
                if re.fullmatch(_AMOUNT_LITERAL, value):
                    key = (scope, headers[0], name, header)
                    amount = _literal_key(value)
                    if balances.setdefault(key, amount) != amount:
                        return f'同一项目的“{header}”在表格中有不同数额，请核对时点与计入范围。'
            if headers[0] not in ('主体', '当事人', '单位', '交易方'):
                continue
            amounts = [v for v in cells if re.fullmatch(_AMOUNT_LITERAL, v)]
            claims = [v for v in cells if v.startswith(('应付', '应收'))]
            if len(amounts) != 1 or len(claims) != 1:
                continue
            role = re.split('[（(]', name)[-1].rstrip('）)')
            if role not in _COUNTERPARTS:
                continue
            ids = re.findall(r'[A-Z]+-\d+', claims[0])
            key = (scope, re.sub(r'[A-Z]+-\d+', '', claims[0]), _literal_key(amounts[0]))
            other = _COUNTERPARTS[role]
            previous = directions.get((other, key))
            if previous is not None and (not previous or not ids or previous == ids):
                return f'表格中{other}与{role}均列为“{claims[0][:2]}”同一金额，请核对收付方向。'
            directions[role, key] = ids
    return ''

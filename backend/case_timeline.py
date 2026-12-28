"""Grounded case event chronology. Dates are parsed, never completed by inference."""
import calendar
import datetime as dt
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import PurePosixPath
from typing import NamedTuple, Optional
from fastapi import HTTPException
from .ask_combined import _AMOUNT_LITERAL, _literal_key
from .citation_locations import display_locator

MAX_EVENTS=300
REVIEW={'pending':'待复核','confirmed':'已确认','amended':'人工修改','excluded':'不纳入时间轴'}
CATEGORIES={'诉讼程序','合同订立','履行付款','交付验收','沟通通知','财产处置','其他'}
_REJECTED_DATE = 'AI日期未出现在引句中，未采用；请回看原件。'

_CN_DIGITS = {'零':0, '〇':0, '一':1, '二':2, '三':3, '四':4, '五':5, '六':6, '七':7, '八':8, '九':9}
_DATE_PART = r'(?:(?:\d\s*){1,2}|[零〇一二三四五六七八九十](?:\s*[零〇一二三四五六七八九十]){0,2})'
_YEAR_PART = r'(?:(?:\d\s*){4}|(?:[零〇一二三四五六七八九]\s*){4})'
_NUMBER_PART = r'(?:\d\s*){1,2}'
_DATE_OCCURRENCE = re.compile(
    r'(?<![\d零〇一二三四五六七八九])' + _YEAR_PART +
    r'(?:年\s*' + _DATE_PART + r'\s*月(?:\s*' + _DATE_PART + r'\s*[日号])?'
    r'|年\s*' + _NUMBER_PART + r'[./\-．／－]\s*' + _NUMBER_PART + r'[日号]?'
    r'|年'
    r'|[./\-．／－]\s*' + _NUMBER_PART + r'(?:月|[./\-．／－])\s*' + _NUMBER_PART + r'[日号]?'
    r'|[/\-／－]\s*' + _NUMBER_PART + r')(?![\d元])')
_SOURCE_PREFIX = re.compile(
    r'^(?:(?:民事|行政|刑事|一审|二审|再审)?(?:起诉状|答辩状|上诉状|申请书|判决书|裁定书|调解书|证据清单|合同|协议|文书|材料))'
    r'(?:中)?(?:记载|载明|显示|写明)[,:：，]')
_PAYMENT_TABLE_PREFIX = re.compile(
    r'^(?:(?:原告|被告|答辩人|申请人|被申请人)的?)?'
    r'(?:付款情况表|(?:答辩状)?付款表)(?:中)?(?:记载|载明|显示|写明)[,:：，]?')
_PAYMENT_NOTE_PREFIX = re.compile(r'(支付\d+(?:\.\d+)?元,)说明为')


def _chinese_number(value):
    if value.isdigit():
        return int(value)
    if all(char in _CN_DIGITS for char in value):
        return int(''.join(str(_CN_DIGITS[char]) for char in value))
    match = re.fullmatch(r'([一二三]?)十([一二三四五六七八九]?)', value)
    if match:
        return (_CN_DIGITS.get(match[1], 1) * 10 + _CN_DIGITS.get(match[2], 0))
    raise ValueError('invalid date number')


def _date_key_text(text):
    """Normalize complete date expressions inside text without changing other facts."""
    text = unicodedata.normalize('NFKC', str(text or ''))
    def replace(match):
        bounds = date_bounds(match.group())
        if not bounds['sort_start']:
            return match.group()
        return '[' + bounds['date_precision'] + ':' + bounds['sort_start'] + ':' + bounds['sort_end'] + ']'
    return _DATE_OCCURRENCE.sub(replace, text)

def numeric_claims_supported(description, quote, *, check_amounts=False):
    """Match date precision separately from amounts and other literal numbers."""
    def extract(text):
        dates=[]
        text=unicodedata.normalize('NFKC', str(text or ''))
        def take_date(match):
            bounds=date_bounds(match.group())
            if not bounds['sort_start']:
                dates.append((None,re.sub(r'\s+', '', match.group())))
                return ' '
            dates.append((bounds['sort_start'],bounds['sort_end']))
            return ' '
        text=_DATE_OCCURRENCE.sub(take_date,text)
        text=re.sub(r'(?<=\d)[,，](?=\d{3}(?:\D|$))','',text)
        # Tables may supply their units in a separate heading. A standalone
        # fact, however, needs the amount and unit in the quoted passage.
        amounts = set()
        if check_amounts:
            amounts = {(_literal_key(m.group()), text[max(0, m.start()-8):m.start()].rstrip().endswith(('-', '−', '负')))
                       for m in _AMOUNT.finditer(text)}
            text = _AMOUNT.sub(' ', text)
        return dates, amounts | set(re.findall(r'(?<![\d.])\d+(?:\.\d+)?(?![\d.])',text))
    claimed_dates,claimed_numbers=extract(description)
    source_dates,source_numbers=extract(quote)
    # A quoted day can support the same month/year, but not the reverse.
    return (claimed_numbers <= source_numbers and
            all(any((source_start is None and source_end == end) if start is None
                    else (source_start is not None and start <= source_start and source_end <= end)
                    for source_start,source_end in source_dates)
                for start,end in claimed_dates))


def event_numbers_supported(row):
    """Check the whole event against one original passage, including currency units."""
    quote = (row.get('evidence') or [{}])[0].get('quote', '')
    if row.get('manual_unverified') and not quote:
        return True
    return numeric_claims_supported(row.get('description', ''), quote, check_amounts=True)


def date_bounds(value):
    """Bounds only support sorting; displayed text retains source precision."""
    value=re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(value or '')))
    def one(text):
        year=r'(\d{4}|[零〇一二三四五六七八九]{4})'
        part=r'(\d{1,2}|[零〇一二三四五六七八九十]{1,3})'
        patterns=[(year+r'年'+part+r'月'+part+r'[日号]?', 'day'),
                  (r'(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})[日号]?', 'day'),
                  (year+r'年'+part+r'月','month'),
                  (r'(\d{4})[./-](\d{1,2})','month'),(year+r'年?','year')]
        for pattern,precision in patterns:
            match=re.fullmatch(pattern,text.strip())
            if not match:continue
            try:
                parts=[_chinese_number(p) for p in match.groups()]
                if precision=='day':start=end=dt.date(*parts)
                elif precision=='month':
                    year,month=parts;start=dt.date(year,month,1);end=dt.date(year,month,calendar.monthrange(year,month)[1])
                else:start=dt.date(parts[0],1,1);end=dt.date(parts[0],12,31)
                return start.isoformat(),end.isoformat(),precision
            except ValueError:return None
        return None
    result=one(value)
    if result:return {'sort_start':result[0],'sort_end':result[1],'date_precision':result[2],'date_warning':''}
    ranges=re.split(r'\s*(?:至|到|～|~|—)\s*',value)
    if len(ranges)==2:
        first,last=one(ranges[0]),one(ranges[1])
        if first and last and first[0]<=last[1]:return {'sort_start':first[0],'sort_end':last[1],'date_precision':'range','date_warning':''}
    return {'sort_start':'','sort_end':'','date_precision':'unknown','date_warning':'日期不确定，保留原始表述；不补写具体日期。'}


def _date_in_quote(date_text, quote):
    if not date_text or date_text in quote:
        return date_text
    target = date_bounds(date_text)
    if not target['sort_start'] or target['date_precision'] == 'range':
        return ''
    matches = [match.group() for match in _DATE_OCCURRENCE.finditer(quote)
               if all(date_bounds(match.group())[key] == target[key]
                      for key in ('sort_start', 'sort_end', 'date_precision'))]
    return matches[0] if len(set(matches)) == 1 else ''


def grounded_event(proposal,sources,*,align_layout=False):
    from .case_workflows import plain
    if not isinstance(proposal,dict):raise HTTPException(422,'事件格式无效')
    source=next((row for row in sources if row['id']==str(proposal.get('source_id',''))),None)
    quote=plain(proposal.get('quote',''),1200)
    if not source or len(quote)<4:
        return None
    if quote not in source['text']:
        if not align_layout:
            return None
        # Match only inside the proposed fragment, and always save the source's
        # exact characters. Never pick a look-alike row or a partial number.
        from .case_source_preview import CitationIndex
        hits = CitationIndex([source['text']]).find(quote, literal=True, limit=2)
        if len(hits) != 1:
            return None
        _, start, end = hits[0][0]
        quote = source['text'][start:end]
        if len(quote) > 1200:
            return None
    description=plain(proposal.get('description',''),1200)
    if not description:raise HTTPException(422,'AI未填写事件内容')
    # Keep existing proposals with the same digits but conflicting units
    # available for correction. Also accept exact conversions (10万元 = 100000元).
    if not (numeric_claims_supported(description, quote)
            or numeric_claims_supported(description, quote, check_amounts=True)):
        return None
    date_text=plain(proposal.get('date_text',''),100)
    warning=''
    if date_text and date_text not in quote:
        date_text=_date_in_quote(date_text, quote)
        if not date_text:warning=_REJECTED_DATE
    actors=plain(proposal.get('actors',''),300)
    if actors and actors not in source['text']:
        actors=''
    ref={key:source[key] for key in ('id','path','sha256','locator','chunk_index')}
    ref['party']=source.get('party','待确认')
    ref['document_type']=source.get('document_type','案件材料')
    ref['vision']=bool(source.get('vision'))
    if source.get('ocr'):
        ref['ocr'] = True
    ref['quote']=quote
    ref['verified'] = not (ref['vision'] or ref.get('ocr') or source.get('scan'))
    from .evidence_semantics import quote_context, support_gap
    context = quote_context(quote, source['text'])
    gap = ('扫描或视觉识读结果，请对照原件复核。' if not ref['verified']
           else support_gap(description, [(quote, context)]))
    identifier=hashlib.sha256(json.dumps([source['path'],source['locator'],quote,date_text,description,actors,proposal.get('topic','')],ensure_ascii=False).encode()).hexdigest()[:24]
    return {'id':identifier,'description':description,'actors':actors,'date_text':date_text,
            'topic':plain(proposal.get('topic',''),200), 'category':proposal.get('category') if isinstance(proposal.get('category'),str) and proposal.get('category') in CATEGORIES else '其他', 'party':ref['party'], 'document_type':ref['document_type'], **date_bounds(date_text),
            'date_warning':warning or date_bounds(date_text)['date_warning'],
            'evidence':[ref],'review_status':'pending','review_note':'', 'requires_review':proposal.get('requires_review') is not False or bool(gap),
            **({'verification_note': gap} if gap else {}),
            'original':{'date_text':date_text,'description':description,'actors':actors}}


def ordered(events):
    rows=[]
    for event in events:
        bounds=date_bounds(event.get('date_text', ''))
        row={**event, **{key:bounds[key] for key in ('sort_start','sort_end','date_precision')}}
        if bounds['sort_start'] and row.get('date_warning') == '日期不确定，保留原始表述；不补写具体日期。':
            row['date_warning']=''
        rows.append(row)
    return sorted(rows,key=lambda row:(not bool(row['sort_start']),row['sort_start'],row['sort_end'],row.get('id', '')))


def conflict_event_ids(job):
    return {identity for issue in job.get('timeline_issues', []) + job.get('timeline_conflicts', [])
            if issue.get('type') == 'possible_conflict' for identity in issue.get('event_ids', [])}


_ACTION = re.compile(
    r'签订|订立|提供|交付|提交|移交|送达|出具|发出|发送|寄送|收到|签收|'
    r'支付|付款|转账|汇款|退还|归还|偿还|交纳|缴纳|交齐|付清|购买|开具|交接|验收|解除|办理|提起|申请(?!人)|受理')
_DISTINCT_OCCURRENCE = re.compile(
    r'另|再次|又向|第[一二三四五六七八九十\d]+(?:次|笔|期|批)|分[次笔批]|多次|'
    r'未|否认|并非|不(?!动产)|没有|无效|拒绝|拟|计划|应当|将于|尚待|请求|要求')
_FACT_PREFIX = re.compile(r'^(?:(?:民事起诉状|起诉状|证据清单|证据目录|付款凭证|转账凭证)(?:中)?(?:记载|载明|显示|证明)|证明目的|证明内容|证明)[,:]?')
_AMOUNT = re.compile(_AMOUNT_LITERAL)


def _yuan(match):
    # Use the same exact Decimal units as AI Enhance. The saved statement and
    # its independent numeric grounding check keep the literal source units.
    return format(_literal_key(match.group())[1].normalize(), 'f') + '元'


class _Statement(NamedTuple):
    parties: str  # Keep the direction, e.g. 甲向乙 and 乙向甲.
    action: str
    target: str
    issuer: str
    numbers: tuple
    detail: str


def _fact_text(text, date):
    """Comparison only. Keep the claim, speaker and literal layout on the source row."""
    text = re.sub(r'于?' + re.escape(date) + ',?', '', text).strip(',:。;')
    text = _FACT_PREFIX.sub('', _SOURCE_PREFIX.sub('', text)).lstrip(',:')
    # “原告主张其向…” retains 原告 as actor. “原告主张被告…” retains 被告.
    text = re.sub(r'^(原告|被告|答辩人|申请人)(?:主张|诉称|陈述|称)[,:]?其(?=向|与|于|已)', r'\1', text)
    text = re.sub(r'^(?:原告|被告|答辩人|申请人)(?:主张|诉称|陈述|称)[,:]?(?=原告|被告|双方|申请人|被申请人)', '', text)
    text = re.sub(r'(?<=\d),(?=\d{3}(?:\D|$))', '', text)
    text = _AMOUNT.sub(_yuan, text.replace('平方米', '㎡').replace('m2', '㎡'))
    # A converted PDF may place the square metre glyph after the punctuation.
    text = re.sub(r'(?<=\d)([)、,。;]+)㎡', r'㎡\1', text)
    return text.replace('转账支付', '支付').replace('签署', '签订').rstrip('。;')


def _statement(text):
    """Read one dated act, separating a named document from its explanatory detail."""
    match = _ACTION.search(text)
    if not match or not match.start() or _DISTINCT_OCCURRENCE.search(text):
        return None
    parties, action = text[:match.start()], match.group()
    target = text[match.end():].lstrip('了')
    issuer = detail = ''
    if '《' in target:
        document = re.fullmatch(r'(?:([^,;。<>《》]{1,80})出具的)?(《[^《》]+》)(.*)', target)
        if not document:
            return None
        issuer, target, detail = document.groups()
        if issuer in {'测绘公司', '测量公司', '评估公司', '鉴定机构', '第三方机构'}:
            issuer = ''
        if detail:
            if action in ('签订', '订立'):
                target += detail  # Same title, different contract terms.
            elif not re.match(r'[,;。](?:其?载明|记载|显示|其中|内容|注明|证明)', detail) or _ACTION.search(detail):
                return None
            else:
                # A shared title does not establish that two numbered reports
                # or reports about different objects describe one delivery.
                detail = re.split('[。;]', detail.lstrip(',;。'), 1)[0]
    elif action in ('支付', '转账', '汇款', '付款'):
        # The amount can precede or follow the purpose. Keep both in the key.
        amounts = _AMOUNT.findall(target)
        if len(amounts) != 1:
            return None
        target = re.sub(r'^用于(?:支付)?', '', _AMOUNT.sub('', target)) + amounts[0]
    if not target or len(parties + action + target) < 8:
        return None
    numbers = tuple(re.findall(r'\d+(?:\.\d+)?(?:元|㎡|%)?', text))
    return _Statement(parties, action, target, issuer or '', numbers, detail)


def _compatible_paraphrase(first, second):
    """Model suggestions still require a matching object or a specific transaction."""
    if first.parties != second.parties:
        return False
    verbs = {first.action, second.action}
    if verbs <= {'付款', '汇款', '转账', '支付'}:
        if not first.numbers or first.numbers != second.numbers:
            return False
        # Preserve an explicit payment purpose and both counterparties.
        purposes = [_AMOUNT.sub('', item.target) for item in (first, second)]
        short, long = sorted(purposes, key=len)
        return (('向' in first.parties or '给' in first.parties)
                and len(short) >= 2 and long.endswith(short)
                and not re.search(r'尾|首|定金|预付|余款|分期|利息|本金', long[:-len(short)]))
    return (first.target == second.target and len(first.target) >= 4
            and (verbs <= {'签订', '订立'} or verbs <= {'交付', '移交'}))


class _Contract(NamedTuple):
    address: str
    price: str
    area: str
    title: str
    unit_price: str
    unit_areas: tuple
    parties: tuple
    is_form: bool


def _contract_terms(summary, passage):
    """Match a dated contract form to prose using fields in the actual citation."""
    for value in (summary, passage):
        action = _ACTION.search(value)
        if not action or action.group() not in ('购买', '签订', '订立'):
            return None
    prices = re.findall(r'(?<![\d.])\d+(?:\.\d+)?元(?!/|每)', passage)
    if len(prices) != 1 or prices[0] not in _AMOUNT.findall(summary):
        return None
    # The same set of units can be enumerated with an area after each number
    # or written as a bounded range in a form. Preserve every room number.
    unit = re.compile(r'\((?:约定)?(?:建筑)?面积[:为]?(\d+(?:\.\d+)?)㎡?\)')
    unit_areas = tuple(unit.findall(passage))
    text = unit.sub('', passage)
    address = re.search(r'(?:房屋位置|房屋坐落|坐落于|位于|购买)[:为]?([^,;。:]{4,120}?)'
                        r'(?=的[^,;。]{0,12}(?:房|住宅|商铺)|房屋面积|[,;。]|$)', text)
    if not address or not re.search(r'\d[号室]?$', address[1]):
        return None
    location = re.sub(r'^坐落于|^位于|[号室]$', '', address[1])
    span = re.search(r'(?<!\d)(\d{1,6})[-至~](\d{1,6})$', location)
    if span and 0 < int(span[2]) - int(span[1]) <= 100:
        units = range(int(span[1]), int(span[2]) + 1)
        location = location[:span.start()] + '、'.join(str(i).zfill(len(span[1])) for i in units)

    def field(pattern):
        match = re.search(pattern, text)
        return match[1] if match else ''

    area = field(r'(?:总建筑|建筑|房屋)面积[:为]?㎡?(\d+(?:\.\d+)?)㎡')
    title = field(r'《([^《》]+(?:合同|协议))》')
    if not area and not title:
        return None
    parties = re.search(r'^([^,;:以与向]{1,40})(?:以[^,;]{1,24})?(?:向|与)([^,;:]{1,40}?)(?:购买|签订|订立)', text)
    sides = parties.groups() if parties else (field(r'买受人:([^;,]+)'), field(r'出卖人:([^;,]+)'))
    return _Contract(location, prices[0], area, title, field(r'单价[:为]?(\d+(?:\.\d+)?)元'), unit_areas, sides,
                     bool(re.search(r'(?:合同订立时间|签订日期|合同名称|房屋位置|房屋坐落):', text)))


def _same_contract(first, second, same_file):
    if not first or not second or (same_file and first.is_form == second.is_form):
        return False
    if first.address != second.address or first.price != second.price:
        return False
    if not ((first.area and second.area) or (first.title and second.title)):
        return False
    for name in ('area', 'title', 'unit_price', 'unit_areas'):
        a, b = getattr(first, name), getattr(second, name)
        if a and b and a != b:
            return False
    return all(not a or not b or a == b for a, b in zip(first.parties, second.parties))


class _DuplicateKey(NamedTuple):
    actors: str
    description: str
    quote: str
    statement: Optional[_Statement]
    summary: str
    passage: str
    contract: Optional[_Contract]
    identifiers: tuple


def _duplicate_key(row):
    """Only compare unedited, cited statements with a known date or period."""
    if (not row.get('id') or row.get('_timeline_no_group') or row.get('origin') == 'manual' or row.get('manual_unverified')
            or row.get('verification_note') and row.get('review_status') == 'pending'
            or row.get('review_status') not in ('pending', 'confirmed') or row.get('date_precision') not in ('day', 'month', 'year')):
        return None
    original = row.get('original') or {}
    if any(row.get(key, '') != original.get(key, '') for key in ('date_text', 'description', 'actors')):
        return None
    refs = row.get('evidence') or []
    if not refs or not refs[0].get('quote') or not event_numbers_supported(row):
        return None
    description = re.sub(r'\s+', '', _date_key_text(row.get('description', '')))
    description = _SOURCE_PREFIX.sub('', description).rstrip('。.;；')
    actors = re.sub(r'\s+', '', unicodedata.normalize('NFKC', row.get('actors') or ''))
    # Ignore fixed attribution wording for matching; keep the attributed text
    # and every original citation on the individual event records.
    payment_text = description[len(actors):] if description.startswith(actors + '答辩状付款表') else description
    payment_source = _PAYMENT_TABLE_PREFIX.match(payment_text)
    if payment_source:
        description = payment_text[payment_source.end():]
    description = _PAYMENT_NOTE_PREFIX.sub(r'\1', description)
    substantive = re.sub(r'\[[^\]]+\]|[^\w\u3400-\u9fff]', '', description)
    if len(substantive) < 4:
        return None
    quote = re.sub(r'\s+', '', _date_key_text(refs[0]['quote']))
    quote = re.sub(r'^(?:【第\d+页】)+', '', quote)
    statement = None
    summary_text = passage = ''
    contract = None
    identifiers = ()
    if row['date_precision'] == 'day':
        date = f"[day:{row['sort_start']}:{row['sort_end']}]"
        if date in quote and not re.search(r'\[(?:day|month|year):', (quote + description).replace(date, '')):
            summary_text = _fact_text(description, date)
            passage = _fact_text(quote, date)
            identifiers = tuple(re.findall(r'(?:编号|流水号|合同号|凭证号|单号)[:为]?([A-Za-z0-9-]+)', passage))
            if row.get('category') == '合同订立' and not _DISTINCT_OCCURRENCE.search(summary_text + passage):
                contract = _contract_terms(summary_text, passage)
            summary = _statement(summary_text)
            source = _statement(passage)
            # A summary cannot erase a different recipient, a second payment
            # or a change of action in the cited text.
            if (summary and source and (summary[:3] == source[:3] or _compatible_paraphrase(summary, source))
                    and not (summary.issuer and source.issuer and summary.issuer != source.issuer)):
                statement = source
    return _DuplicateKey(actors, description, quote, statement, summary_text, passage, contract, identifiers)


def _matching_document_copies(left, right, left_key, right_key):
    """A Word/PDF pair can quote different-sized excerpts of the same dated passage."""
    if left_key.description != right_key.description:
        return False
    first, second = left['evidence'][0], right['evidence'][0]
    if (left.get('party') or first.get('party')) != (right.get('party') or second.get('party')):
        return False
    paths = [PurePosixPath(ref.get('path', '').replace('\\', '/')) for ref in (first, second)]
    formats = {path.suffix.lower() for path in paths}
    if formats not in ({'.doc', '.pdf'}, {'.docx', '.pdf'}) or paths[0].with_suffix('') != paths[1].with_suffix(''):
        return False
    # Match the whole shorter passage at a sentence/clause boundary. Two entries
    # with the same amount or a common phrase can still be separate transactions.
    short, long = sorted((key.quote.strip('。;；') for key in (left_key, right_key)), key=len)
    if not short:
        return False
    if short == long:
        return True
    date = f"[{left['date_precision']}:{left['sort_start']}:{left['sort_end']}]"
    if date not in short or date not in long:
        return False
    if (len(re.sub(r'\[[^\]]+\]|\W', '', short)) >= 4
            and re.search(r'(?:^|[。;；])' + re.escape(short) + r'(?=$|[。;；])', long)):
        return True
    # Excerpts can also overlap without either containing the other. Require
    # the full stated fact in the shared dated clause, not merely a shared date.
    clauses = set(re.split('[。;；]', short)).intersection(re.split('[。;；]', long))
    return any(date in clause and left_key.description in clause for clause in clauses)


def _same_dated_passage(first, second):
    """A longer account can continue after a complete common act (e.g. receipt and delivery)."""
    if not first.passage or not second.passage:
        return False
    short, long = sorted((first.passage, second.passage), key=len)
    if len(short) < 12 or not long.startswith(short):
        return False
    if _DISTINCT_OCCURRENCE.search(long + first.summary + second.summary):
        return False
    if first.summary == second.summary and (short == long or (
            long == short + '㎡' and '面积' in short and '㎡' in first.summary)):
        return True
    if len(long) > len(short) and long[len(short)] not in ',;。':
        return False
    # One citation can support multiple entries. Match the whole leading
    # clause in *both* summaries to that in the common part of the evidence.
    lead = re.split('[,;。]', short, 1)[0]
    if len(lead) < 8 or not _ACTION.search(lead) or not (_AMOUNT.search(lead) or '《' in lead):
        return False
    if _AMOUNT.search(long[len(lead):]):
        return False  # A continuation that introduces another sum needs separate review.
    return all(re.split('[,;。]', key.summary, 1)[0] == lead for key in (first, second))


def _same_cross_file_fact(left, right, left_key, right_key):
    first, second = left_key.statement, right_key.statement
    if not first or not second or first.parties != second.parties:
        return False
    if left_key.actors and right_key.actors and left_key.actors != right_key.actors:
        short, long = sorted((left_key.actors, right_key.actors), key=len)
        if long not in first.parties or long != short + '工作人员':
            return False
    if first.issuer and second.issuer and first.issuer != second.issuer:
        return False
    if not left.get('date_text'):
        # A rejected AI date stays blank. Only attach the record to an existing
        # dated account of the very same complete sentence, never a related day.
        return (bool(right.get('date_text')) and first.target.startswith('《')
                and first.action == second.action and first.target == second.target
                and right_key.quote.endswith('。') and left_key.quote.startswith(right_key.quote))
    if first.numbers and second.numbers and first.numbers != second.numbers:
        return False
    if first.detail and second.detail and first.detail != second.detail:
        return False
    if first.action == second.action and first.target == second.target:
        return True
    return (right['id'] in left.get('duplicate_candidates', ())
            and _compatible_paraphrase(first, second))


def _same_dated_statement(left, right, left_key, right_key):
    first, second = left['evidence'][0], right['evidence'][0]
    same_file = first.get('path') == second.get('path')
    parties = {row.get('party') or row['evidence'][0].get('party') for row in (left, right)}
    if len(parties - {None, '', '待确认'}) <= 1 and left_key.identifiers == right_key.identifiers:
        if left.get('date_text') and (not left_key.actors or not right_key.actors or left_key.actors == right_key.actors):
            if _same_contract(left_key.contract, right_key.contract, same_file):
                return True
            if not same_file and _same_dated_passage(left_key, right_key):
                return True
        if not same_file and _same_cross_file_fact(left, right, left_key, right_key):
            return True
    if same_file and first.get('locator') != second.get('locator'):
        return False  # Identical payment rows at different positions may be separate transfers.
    if not left.get('date_text') or left_key.actors != right_key.actors:
        return False
    if _matching_document_copies(left, right, left_key, right_key):
        return True
    if left['date_precision'] != 'day' or left_key.quote != right_key.quote:
        return False
    if left_key.description == right_key.description:
        return True
    # When the quoted passage itself is identical, allow only an omitted
    # case-context qualifier. Never discard numbers, negation or changed verbs.
    left_text, right_text = left_key.description, right_key.description
    start=0
    while start < min(len(left_text),len(right_text)) and left_text[start] == right_text[start]:
        start += 1
    end=0
    while (end < min(len(left_text)-start,len(right_text)-start)
           and left_text[-1-end] == right_text[-1-end]):
        end += 1
    left_change=left_text[start:len(left_text)-end if end else len(left_text)]
    right_change=right_text[start:len(right_text)-end if end else len(right_text)]
    change=left_change or right_change
    return bool(change and not (left_change and right_change)
                and re.fullmatch(r'就(?:案涉|涉案|本案)[\u3400-\u9fff]{1,12}', change)
                and not re.search(r'[未不无非否]', change))


def duplicate_groups(events, blocked_ids=()):
    blocked=set(blocked_ids)
    groups=[];buckets=defaultdict(list)
    for row in ordered(events):
        if row.get('id') in blocked:
            continue
        if not row.get('date_text') and row.get('date_warning') == _REJECTED_DATE:
            # Older readers rejected literal PDF dates containing spaces.
            # Use a sole leading day as a lookup key only, after dated rows.
            quote = (row.get('evidence') or [{}])[0].get('quote', '')
            dates = list(_DATE_OCCURRENCE.finditer(quote))
            if len(dates) != 1 or dates[0].start() != 0:
                continue
            bounds = date_bounds(dates[0].group())
            if bounds['date_precision'] != 'day':
                continue
            row = {**row, **bounds}
        key=_duplicate_key(row)
        if not key:
            continue
        bucket=(row['date_precision'],row['sort_start'],row['sort_end'])
        group=next((items for items in buckets[bucket] if all(_same_dated_statement(row, other, key, other_key)
                                                               for other, other_key in items)), None)
        if group is None:
            group=[(row,key)];groups.append(group);buckets[bucket].append(group)
        else:
            group.append((row,key))
    def primary_order(item):
        row, key = item
        detail = re.sub(r'\[day:[^\]]+\]', '', key.description)
        return not row.get('date_text'), -len(detail), row['id']

    return [[row['id'] for row, key in sorted(items, key=primary_order)]
            for items in groups if len(items) > 1]


def collapse_events(events, blocked_ids=()):
    """Return a reversible display projection; the original records remain untouched."""
    rows=ordered(events)
    groups=duplicate_groups(rows, blocked_ids)
    by_id={row['id']:row for row in rows if row.get('id')}
    members={item:ids for ids in groups for item in ids}
    seen=set();result=[]
    for row in rows:
        if not row.get('id'):
            result.append(row);continue
        if row['id'] in seen:
            continue
        ids=members.get(row['id'], [row['id']]);seen.update(ids)
        if len(ids) == 1:
            result.append(row);continue
        row=by_id[ids[0]]
        refs=[];ref_keys=set()
        for identity in ids:
            for ref in by_id[identity].get('evidence', []):
                key=(ref.get('path'),ref.get('locator'),ref.get('quote'),ref.get('source_kind'))
                if key not in ref_keys:
                    ref_keys.add(key);refs.append(ref)
        pending=any(by_id[identity].get('review_status') == 'pending' for identity in ids)
        result.append({**row,'evidence':refs,'duplicate_event_ids':ids,
                       'review_status':'pending' if pending else row['review_status'],
                       'requires_review':any(by_id[identity].get('requires_review') for identity in ids)})
    return result


def issues(events):
    groups=defaultdict(list)
    for row in events:
        if row['review_status']=='excluded':continue
        key=re.sub(r'\W+','',row['topic']).lower()
        if key:groups[(key,row['actors'])].append(row)
    result=[]
    for rows in groups.values():
        if len(rows)<2:continue
        bounds={(row['sort_start'],row['sort_end']) for row in rows if row['sort_start']}
        if len(bounds)>1:continue  # A broad topic and actor cannot identify a single occurrence.
        result.append({'type':'possible_duplicate',
            'label':'可能重复的事件，保留各份材料的记录',
            'event_ids':[row['id'] for row in rows]})
    return result


def review_events(events,updates,party_subjects=None):
    from .case_workflows import plain
    if not isinstance(updates,list) or len(updates)!=len(events):raise HTTPException(422,'请保存全部事件，不纳入的事件请标记排除')
    by_id={row.get('id'):row for row in updates if isinstance(row,dict) and isinstance(row.get('id'),str)}
    if len(by_id)!=len(updates) or set(by_id)!={row['id'] for row in events}:raise HTTPException(422,'事件编号不一致')
    output=[]
    for original in events:
        update=by_id[original['id']]
        status=update.get('status')
        if not isinstance(status,str) or status not in REVIEW:raise HTTPException(422,'事件复核状态无效')
        description=plain(update.get('description',original['description']),1200)
        date_text=plain(update.get('date_text',original['date_text']),100)
        actors=plain(update.get('actors',original['actors']),300)
        note=plain(update.get('note',''),2000)
        extracted = original['original']
        source_actor = original.get('actors_default') or ''
        if update.get('use_source_actor') is True:
            ref = next(iter(original.get('evidence', ())), {})
            candidate = (party_subjects or {}).get(ref.get('party') or original.get('party'))
            if (not candidate or actors != candidate or original.get('actors') or extracted.get('actors')
                    or original.get('actors_edited') or source_actor or not ref or ref.get('source_kind') == 'case_folder'):
                raise HTTPException(409, '文书来源方或事件主体已变化，请重新载入复核')
            source_actor = candidate
        changed = (description != extracted['description'] or date_text != extracted['date_text']
                   or actors != (source_actor or extracted['actors']))
        if not description or ((changed or status in {'amended','excluded'}) and not note):raise HTTPException(422,'修改或排除事件时请填写复核意见')
        if changed and status not in {'amended','excluded'}:raise HTTPException(422,'修改了事件内容，请标记人工修改并填写意见')
        row={**original,**date_bounds(date_text),'date_text':date_text,'description':description,'actors':actors,'review_status':status,'review_note':note}
        if source_actor:
            row['actors_default'] = source_actor
        if update.get('actors_edited') is True:
            row['actors_edited'] = True
        if status == 'excluded' and original['review_status'] != 'excluded':
            row['before_delete_status'] = original['review_status']
            row['before_delete_note'] = original.get('review_note', '')
        elif status != 'excluded' and original['review_status'] == 'excluded':
            row.pop('before_delete_status', None)
            row.pop('before_delete_note', None)
        if date_text and not row.get('manual_unverified') and not any(date_text in ref['quote'] for ref in row['evidence']):row['date_warning']='人工日期与原始引句不同，请结合复核意见核对。'
        output.append(row)
    return ordered(output)


def artifacts(job,folder,formats=None):
    from .timeline_presentation import DATE_NOTE, TITLE, presentation, svg, pdf, confirmed_position
    requested = {'pdf','svg','docx','xlsx','md','json'} if formats is None else set(formats)
    blocked=conflict_event_ids(job)
    events=[{**row,'_timeline_no_group':True} if row['id'] in blocked else row for row in ordered(job['timeline_events'])]
    active={row['id'] for row in events if row['review_status']!='excluded' and row.get('evidence') and event_numbers_supported(row)}
    conflicts=[{**item,'event_ids':[event_id for event_id in item.get('event_ids',[]) if event_id in active]}
               for item in job.get('timeline_conflicts',[])]
    job['timeline_issues']=issues(events)+[item for item in conflicts if len(item['event_ids']) >= 2]
    rows,refs,settings=presentation(events,job.get('export_options'));job['export_options']=settings
    wb = ws = None
    if 'xlsx' in requested:
        from openpyxl import Workbook
        wb=Workbook();ws=wb.active;ws.title='事实经过';ws.append(['序号','日期','主体','事实经过']+(['尾注'] if settings['include_evidence'] else []))
    lines=[f'# {TITLE}', f'共 {len(rows)} 项事件。{DATE_NOTE}']
    for index,row in enumerate(rows,1):
        markers='、'.join(str(n) for n in row['note_numbers'])
        if ws: ws.append([index,row['date_text'] or '日期不明',row['actors'],row['description']]+([markers] if settings['include_evidence'] else []))
        lines.append(f'## {index}. {row["date_text"] or "日期不明"}')
        if row['actors']:lines.append('**主体**  '+row['actors'])
        lines.append(row['description']+''.join(f'[^{n}]' for n in row['note_numbers']))
    if ws: _style_timeline_sheet(ws, [9, 24, 24, 92] + ([12] if settings['include_evidence'] else []), {1, 2, 5})
    if refs:
        notes=wb.create_sheet('原文依据') if wb else None
        if notes: notes.append(['尾注编号','来源文件','引文位置（待核）' if job.get('agent_preview') else '已核实位置','原文引句'])
        for number,ref in enumerate(refs,1):
            if notes: notes.append([number,ref['path'],confirmed_position(ref),ref['quote']])
            lines.append(f'[^{number}]: '+ref['path']+(' · '+confirmed_position(ref) if confirmed_position(ref) else '')+'\n    '+ref['quote'].replace('\n','\n    '))
        if notes: _style_timeline_sheet(notes, [12, 44, 24, 92], {1})
    if wb: wb.save(folder/'事实经过表.xlsx')
    if 'docx' in requested:
        from .case_timeline_document import write_document
        write_document(events,folder/'事实经过表.docx',REVIEW,settings)
    if 'md' in requested: (folder/'事实经过.md').write_text('\n\n'.join(lines),encoding='utf-8')
    if 'json' in requested:
        from .case_workflows import public_job
        audit = public_job(job)
        (folder/'时间轴核验底稿.json').write_text(json.dumps({key:audit.get(key) for key in ('case_id','revision','sources','timeline_events','timeline_duplicate_groups','timeline_issues','timeline_coverage','claims','results','export_options')},ensure_ascii=False,indent=2),encoding='utf-8')
    if 'svg' in requested: (folder/'事实时间轴.svg').write_text(svg(events,settings),encoding='utf-8')
    if 'pdf' in requested: pdf(events,settings,folder/'事实时间轴.pdf')


def _style_timeline_sheet(sheet, widths, centered_columns):
    from math import ceil
    from unicodedata import east_asian_width
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from .timeline_presentation import ACCENT, INK, MUTED, PAPER, RULE, WHITE

    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.print_title_rows = '1:1'
    sheet.oddFooter.right.text = '第 &P 页'
    sheet.row_dimensions[1].height = 27
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    edge = Border(bottom=Side(style='hair', color=RULE))
    header_font = Font(name='Calibri', size=11, bold=True, color=WHITE)
    cell_font = Font(name='Calibri', size=11, color=INK)
    meta_font = Font(name='Calibri', size=10, color=MUTED)
    header_fill = PatternFill('solid', fgColor=ACCENT)
    alternate_fill = PatternFill('solid', fgColor=PAPER)
    for index, cells in enumerate(sheet.iter_rows(), 1):
        max_lines = 1
        for cell, width in zip(cells, widths):
            centered = cell.column in centered_columns
            if index == 1:
                cell.font = header_font
                cell.fill = header_fill
                continue
            cell.font = meta_font if centered else cell_font
            cell.border = edge
            if index % 2 == 1:
                cell.fill = alternate_fill
            if isinstance(cell.value, str):
                cell.data_type = 's'
                chars_per_line = max(1, int(width * .93) - (1 if centered else 3))
                lines = sum(max(1, ceil(sum(2 if east_asian_width(char) in 'WF' else 1 for char in line)
                                        / chars_per_line)) for line in cell.value.split('\n'))
                max_lines = max(max_lines, lines)
        vertical = 'center' if max_lines <= 2 else 'top'
        for cell in cells:
            centered = cell.column in centered_columns
            cell.alignment = Alignment(wrap_text=True, vertical=vertical, horizontal='center' if centered else 'left',
                                       indent=0 if centered else 1)
        if index > 1:
            sheet.row_dimensions[index].height = min(409, max(27, max_lines * 15 + 9))

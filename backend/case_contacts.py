"""Source-preserving contact splitting and validation for case records."""
from __future__ import annotations

import json
import re
from typing import Dict

from fastapi import HTTPException, Request

from . import ai_config
from .ai_client import call_ai_with_fallback
from .case_recognition_agents import wait_for_draft_ai, recognition_agent


# Extract telephone spans before Chinese text: area codes must never become departments.
CONTACT_PHONE_RE = re.compile(
    r"(?<![\d.])(?!(?:19|20)\d{2}[ -]?(?:0[1-9]|1[0-2])[ -]?(?:0[1-9]|[12]\d|3[01])(?!\d))(?:\+86[- ]?)?(?:1[3-9]\d[ -]?\d{4}[ -]?\d{4}|"
    r"(?:[（(]0\d{2,3}[）)]|0\d{2,3}[- ]?)\s*\d{3,4}[ -]?\d{4}|"
    r"\d{4}[ -]?\d{4}|\d{7})(?:\s*(?:转|分机|ext\.?|-)\s*\d{1,6})?(?![\d.]|号)", re.I)
CONTACT_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
CONTACT_ROLE = r"(?:法官助理|书记员|法官|助理|律师|经理|主任|调解员|经办人)"
CONTACT_DEPT_SUFFIX = r"[庭处科部组室局]"
CONTACT_DEPT_RE = re.compile(r"(?:[\u4e00-\u9fff]{1,10}" + CONTACT_DEPT_SUFFIX + "|" + CONTACT_ROLE + ")")
CONTACT_LABELS = {"姓名": "name", "联系人": "name", "部门": "department", "职务": "department",
                  "单位": "organization", "电话": "phone", "邮箱": "email", "备注": "notes"}


def split_contact_text_fallback(text: str) -> Dict[str, str]:
    """Conservative, lossless local extraction; ambiguous residue stays in notes."""
    result = dict.fromkeys(("name", "department", "organization", "phone", "email", "notes"), "")
    working = str(text or "").strip()
    if not working:
        return result
    # Row requests keep field boundaries. Reparse misfiled values but preserve explicit notes.
    labels = list(re.finditer(r"(?:^|\n)(姓名|联系人|部门|职务|单位|电话|邮箱|备注)：", working))
    if labels:
        parts = []
        for index, match in enumerate(labels):
            value = working[match.end():labels[index + 1].start() if index + 1 < len(labels) else len(working)].strip()
            field = CONTACT_LABELS[match.group(1)]
            if field == "notes":
                result["notes"] = value
            else:
                parts.append(value)
        if not any(parts):
            return split_contact_text_fallback(result["notes"])
        parsed = split_contact_text_fallback(" ".join(parts))
        parsed["notes"] = "；".join(v for v in (result["notes"], parsed["notes"]) if v)
        return parsed
    working = re.sub(r"\s+", " ", working)
    emails = CONTACT_EMAIL_RE.findall(working)
    result["email"] = "、".join(dict.fromkeys(emails))
    working = CONTACT_EMAIL_RE.sub(" ", working)
    phones = [re.sub(r"\s+", "", m.group()) for m in CONTACT_PHONE_RE.finditer(working)]
    result["phone"] = "、".join(dict.fromkeys(phones))
    working = re.sub(r"(" + CONTACT_DEPT_RE.pattern + r")(?:联系电话|电话|手机|座机)(?=[：:\s]*" + CONTACT_PHONE_RE.pattern + r")", r"\1 ", working)
    working = CONTACT_PHONE_RE.sub(" ", working)
    org = re.search(r"[\u4e00-\u9fff]{2,35}?(?:人民法院|法院|仲裁委员会|仲裁院|人民检察院|公安局|派出所|司法所|司法局|有限公司|公司|事务所|银行|医院|学校|中心|委员会)", working)
    if org:
        result["organization"] = org.group()
        working = working[:org.start()] + " " + working[org.end():]
    name = re.search(r"(?<![\u4e00-\u9fff])([\u4e00-\u9fff]{1,4}?(?:法官|书记员|律师|检察官|警官|仲裁员|主任|经理|助理|老师|调解员))", working)
    if name and name.group(1) == "法官助理":
        name = None
    if not name:
        # A plain name must be a separate short Chinese token, never an arbitrary sentence.
        candidates = re.finditer(r"(?:^|[\s，,；;：:])([\u4e00-\u9fff]{2,4})(?=$|[\s，,；;])", working)
        surnames = "黄梁林赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦马苗凤花方俞任袁柳唐罗薛伍余米贝姚孟顾尹江钟徐邱骆高夏蔡田樊胡凌霍虞万支柯管卢莫房裘缪解应宗丁宣邓郁单杭洪包左石崔吉龚程邢裴陆荣翁荀惠甄曲封储靳焦侯傅宁武刘景詹叶司黎薄印白蒲鄂赖卓谭劳申冉雍桑桂牛温庄晏柴瞿阎连艾习容向古易廖庾曾关聂晁勾敖融冷辛简饶阚巢文阙查盖游权商佘佟燕鞠满安杜阮汪戴宋欧阳司马上官诸葛"
        name = next((match for match in candidates if match.group(1)[0] in surnames
                     and not CONTACT_DEPT_RE.fullmatch(match.group(1))), None)
    if name:
        result["name"] = name.group(1)
        working = working[:name.start(1)] + " " + working[name.end(1):]
    departments = []
    residue = []
    for token in re.split(r"[\s，,。;；、|：:]+", working):
        if not token or token in ("电话", "联系电话", "联系方式", "姓名", "联系人", "承办人", "邮箱"):
            continue
        if CONTACT_DEPT_RE.fullmatch(token):
            departments.append(token)
        else:
            residue.append(token)
    result["department"] = " / ".join(departments)
    result["notes"] = " ".join(residue)
    return result


def validate_contact_split(text: str, data: dict, local: Dict[str, str]) -> Dict[str, str]:
    """Accept only source-backed scalar suggestions; preserve every unused source span."""
    result = dict(local)
    compact = lambda value: re.sub(r"\s+", "", value)
    source = compact(text)
    for field in ("name", "department", "organization"):
        value = data.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > 160:
            continue
        value = value.strip()
        if compact(value) not in source or re.search(r"[\d@]", value):
            continue
        if field == "name" and (len(value) > 16 or CONTACT_DEPT_RE.fullmatch(value)):
            continue
        if field == "department" and not all(CONTACT_DEPT_RE.fullmatch(v) for v in re.split(r"[ /、]+", value)):
            continue
        if not local[field]:
            result[field] = value
    # Numbers/emails are deterministic; AI may neither invent nor drop a second number.
    # Preserve local residue verbatim, including names repeated inside a meaningful note.
    return result


# Stage is contact context, not a name and never an inferred court classification.
CONTACT_STAGE_RE = re.compile(r"(?:诉前财产保全|诉前保全|诉前调解|诉前联调|执行异议|执行复议|执行查控|财产保全|首次执行|恢复执行|再审审查|申请再审|一审|二审|再审|重审|终审|仲裁|执行|立案|调解(?!员)|保全|复议)(?!" + CONTACT_DEPT_SUFFIX + ")")
CONTACT_ORG_RE = re.compile(r"[\u4e00-\u9fff]{2,35}?(?:人民法院|法院|仲裁委员会|仲裁院|人民检察院|公安局|派出所|司法所|司法局|有限公司|公司|事务所|银行|医院|学校|中心|委员会)")
CONTACT_DEPT_PHONE_RE = re.compile(
    r"[ \t　，,：:]*(" + CONTACT_DEPT_RE.pattern + r")"
    r"\s*(?:联系电话|电话|手机|座机)?[：: \t　]*(?=" + CONTACT_PHONE_RE.pattern + r")", re.I)
CONTACT_SURNAMES = "黄梁林赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦马苗凤花方俞任袁柳唐罗薛伍余米贝姚孟顾尹江钟徐邱骆高夏蔡田樊胡凌霍虞万支柯管卢莫房裘缪解应宗丁宣邓郁单杭洪包左石崔吉龚程邢裴陆荣翁荀惠甄曲封储靳焦侯傅宁武刘景詹叶司黎薄印白蒲鄂赖卓谭劳申冉雍桑桂牛温庄晏柴瞿阎连艾习容向古易廖庾曾关聂晁勾敖融冷辛简饶阚巢文阙查盖游权商佘佟燕鞠满安杜阮汪戴宋欧阳司马上官诸葛"


def contact_person_spans(text: str) -> list:
    """Find literal people while masking organizations, stages, phone and email spans."""
    masked = list(text)
    for regex in (CONTACT_ORG_RE, CONTACT_PHONE_RE, CONTACT_EMAIL_RE, CONTACT_STAGE_RE):
        for match in regex.finditer(text):
            masked[match.start():match.end()] = ' ' * (match.end() - match.start())
    # A literal organization + department or role immediately introducing a number is a
    # contact label. Mask it before surname matching (官 in 法官助理).
    contact_labels = []
    spans = []
    for org in CONTACT_ORG_RE.finditer(text):
        role = CONTACT_DEPT_PHONE_RE.match(text, org.end())
        if role:
            contact_labels.append((org.start(), role.end(1), org.group() + role.group(1)))
            masked[role.start(1):role.end(1)] = ' ' * len(role.group(1))
    working = ''.join(masked)
    title = r"(?:法官|书记员|律师|检察官|警官|仲裁员|主任|经理|助理|老师|调解员)"
    titled = re.compile(r"[" + CONTACT_SURNAMES + r"][\u4e00-\u9fff]{0,3}?" + title)
    spans.extend((m.start(), m.end(), m.group()) for m in titled.finditer(working))
    explicit = re.compile(r"(?:联系人|承办人|经办人|书记员)[：:\s]*([" + CONTACT_SURNAMES + r"][\u4e00-\u9fff]{1,3})(?![\u4e00-\u9fff])")
    for match in explicit.finditer(working):
        if not any(start < match.end(1) and match.start(1) < end for start, end, _ in spans):
            spans.append((match.start(1), match.end(1), match.group(1)))
    for start, end, _ in spans:
        masked[start:end] = ' ' * (end - start)
    working = ''.join(masked)
    plain = re.compile(r"(?<![\u4e00-\u9fff])([" + CONTACT_SURNAMES + r"][\u4e00-\u9fff]{1,3})(?=的(?:联系电话|电话|手机)|[^\u4e00-\u9fff]|$)")
    for match in plain.finditer(working):
        name = match.group(1)
        if CONTACT_DEPT_RE.fullmatch(name) or name in ('电话', '手机', '座机', '姓名', '单位', '备注', '原文', '联系', '岗位', '职务'):
            continue
        spans.append((match.start(1), match.end(1), name))
    english = re.compile(r"(?<![A-Za-z])([A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){0,2})(?![A-Za-z])")
    for match in english.finditer(working):
        if match.group(1).lower() not in ('ext', 'tel', 'phone', 'email'):
            spans.append((match.start(1), match.end(1), match.group(1)))
    for label in contact_labels:
        # A name preceding the organization already identifies this contact.
        if not any(end <= label[0] and not text[end:label[0]].strip(' \t\n，,：:')
                   for _, end, _ in spans):
            spans.append(label)
    return sorted(spans)


def split_contact_rows(text: str) -> tuple:
    """One literal phone per row, using explicit person boundaries; never zip two lists."""
    raw = str(text or '').strip()
    labels = list(re.finditer(r"(?:^|\n)(姓名|联系人|部门|职务|单位|电话|邮箱|备注)：", raw))
    explicit_notes = ''
    if labels:
        values = {}
        for index, match in enumerate(labels):
            values[CONTACT_LABELS[match.group(1)]] = raw[match.end():labels[index + 1].start() if index + 1 < len(labels) else len(raw)].strip()
        explicit_notes = values.get('notes', '')
        # A pasted paragraph in notes must still participate in multi-person extraction.
        raw = '\n'.join(v for v in values.values() if v)
        if CONTACT_PHONE_RE.search(explicit_notes):
            explicit_notes = ''
    # Separate independently identified lines, including people without a phone.
    # Lines without a clear person stay together as shared context or notes.
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if len(lines) > 1 and all(len(contact_person_spans(line)) == 1 for line in lines):
        rows, uncertain = [], False
        for line in lines:
            line_rows, line_uncertain = split_contact_rows(line)
            rows.extend(line_rows)
            uncertain = uncertain or line_uncertain
        return rows, uncertain
    phones = list(CONTACT_PHONE_RE.finditer(raw))
    if not phones:
        row = split_contact_text_fallback(raw)
        stages = list(dict.fromkeys(m.group() for m in CONTACT_STAGE_RE.finditer(raw)))
        row['department'] = ' / '.join(v for v in (row['department'], *stages) if v)
        return ([row] if any(row.values()) else []), False
    if len(phones) > 200:
        raise HTTPException(status_code=400, detail='单次最多分列 200 个电话，请分段整理')
    people = contact_person_spans(raw)
    stages = list(CONTACT_STAGE_RE.finditer(raw))
    orgs = list(CONTACT_ORG_RE.finditer(raw))
    rows = []
    active = None
    uncertain = False
    previous_end = 0
    for index, phone in enumerate(phones):
        before = [person for person in people if previous_end <= person[0] and person[1] <= phone.start()]
        owner = None
        ambiguous = len(before) > 1
        clause_start = max([m.end() for m in re.finditer(r'[；;。\n]', raw[:phone.start()])] or [0])
        clause_end_match = re.search(r'[；;。\n]', raw[phone.end():])
        clause_end = phone.end() + clause_end_match.start() if clause_end_match else len(raw)
        clause_people = [person for person in people if clause_start <= person[0] < clause_end]
        clause_phones = [item for item in phones if clause_start <= item.start() < clause_end]
        respective = (len(clause_people) > 1 and len(clause_people) == len(clause_phones)
                      and '分别' in raw[clause_start:clause_phones[0].start()]
                      and all(person[1] <= clause_phones[0].start() for person in clause_people))
        if len(before) == 1:
            owner = before[0]
        # Also support a literal postfix: "020-81234567 张三；...".
        next_start = phones[index + 1].start() if index + 1 < len(phones) else len(raw)
        after = [person for person in people if phone.end() <= person[0] < next_start]
        suffix = next((person for person in after
                       if not raw[phone.end():person[0]].strip(' \t，,:：')
                       and (not raw[person[1]:].strip() or re.match(r'[ \t]*[；;。\n]', raw[person[1]:]))), None)
        if not before and suffix:
            owner = suffix
        elif not before and active:
            gap = CONTACT_EMAIL_RE.sub('', raw[previous_end:phone.start()])
            gap = re.sub(r'备用电话|联系电话|联系方式|电话号码|另一个号码|另一个电话|邮箱|邮件|手机|座机|电话|备用|办公|移动|同上|以及|或者|号码|另|或|和|及', '', gap)
            if not re.sub(r'[\s，,。；;、：:()（）/|+—-]', '', gap):
                owner = active
        if respective:
            owner = clause_people[next(i for i, item in enumerate(clause_phones) if item.start() == phone.start())]
            ambiguous = False
        if ambiguous:
            owner = None
        if owner:
            active = owner
        else:
            active = None
            uncertain = True
        # Do not carry a person across a newly introduced procedure or court header.
        boundary = max([m.start() for m in stages + orgs if previous_end <= m.start() < phone.start()] or [-1])
        if not before and not suffix and boundary >= 0:
            owner = active = None
            uncertain = True
        if owner:
            next_person = next((person[0] for person in people if person[0] > owner[0]), len(raw))
            prior_person = max([person[1] for person in people if person[1] <= owner[0]] or [0])
            start = owner[0]
            # Include context before the first person's name, or since the last phone.
            context_start = max(prior_person, max([m.end() for m in phones if m.end() <= owner[0]] or [0]))
            evidence_end = min([m.start() for m in stages if phone.end() <= m.start() < next_person] or [next_person])
            if owner[0] >= phone.end():
                context_start = phone.start()
                evidence_end = min(evidence_end, next_start)
            evidence = raw[context_start:evidence_end]
        else:
            start = phone.start()
            evidence = raw[previous_end:next_start]
        row = split_contact_text_fallback(evidence)
        row['name'] = owner[2] if owner else ''
        row['phone'] = re.sub(r'\s+', '', phone.group())
        prior_stages = [m for m in stages if m.start() <= (owner[0] if respective and owner else phone.start())]
        primary = next((m for m in reversed(prior_stages) if re.fullmatch(r'一审|二审|再审|重审|终审|再审审查|申请再审', m.group())), None)
        current_stage = prior_stages[-1].group() if prior_stages else ''
        if primary and prior_stages[-1].start() > primary.end() and any(primary.end() <= person[0] < prior_stages[-1].start() for person in people):
            primary = None
        stage = ' / '.join(dict.fromkeys(v for v in (primary.group() if primary else '', current_stage) if v))
        primary_list = [m for m in prior_stages if re.fullmatch(r'一审|二审|再审|重审|终审', m.group())]
        stage_uncertain = (len(primary_list) > 1 and bool(re.fullmatch(r'[\s、，,/及和]+', raw[primary_list[-2].end():primary_list[-1].start()])))
        if stage_uncertain:
            stage = primary_list[-2].group() + ' / ' + primary_list[-1].group()
            row['notes'] = '审级对应关系待核对；' + row['notes']
            uncertain = True
        if stage and stage not in row['department']:
            row['department'] = ' / '.join(v for v in (stage, row['department']) if v)
        org = next((m.group() for m in reversed(orgs) if m.start() <= phone.start()), '')
        if org:
            row['organization'] = org
        if not owner:
            # A single literal department or service label can identify a shared number.
            label_text = CONTACT_ORG_RE.sub(' ', evidence)
            label_text = CONTACT_PHONE_RE.sub(' ', label_text)
            label_text = CONTACT_EMAIL_RE.sub(' ', label_text)
            label_text = CONTACT_STAGE_RE.sub(' ', label_text)
            labels = [v for v in re.split(r'[\s，,。;；、|：:]+', label_text) if v and v not in ('电话', '联系电话', '联系方式', '手机', '座机')]
            if len(labels) == 1 and len(labels[0]) > 1 and re.fullmatch(r'[\u4e00-\u9fff]{0,10}(?:庭|处|科|部|组|室|局|咨询|查询|受理|服务|热线|窗口)', labels[0]):
                row['name'] = labels[0]
            row['notes'] = '号码归属待核对，原文：' + evidence.strip()
            if stage and stage not in row['department']:
                row['department'] = ' / '.join(filter(None, (stage, row['department'])))
        elif explicit_notes and explicit_notes not in row['notes']:
            row['notes'] = '；'.join(v for v in (row['notes'], explicit_notes) if v)
        row['_source'] = evidence
        rows.append(row)
        previous_end = max(phone.end(), suffix[1] if suffix and owner == suffix else 0)
    # A name mentioned without its own number (e.g. the person who supplied the
    # information) must not truncate the tail of the original note.
    assigned = {row['name'] for row in rows}
    for person in people:
        if person[2] in assigned or any(person[2] in row['notes'] for row in rows):
            continue
        target = next((row for row in reversed(rows) if row['name']), rows[-1])
        target['notes'] = '；'.join(v for v in (target['notes'], '原文补充：' + raw[person[0]:].strip()) if v)
    # Address and addressee often form a shared mailing block after the last
    # number; retain it intact even when a name was already assigned above.
    tail = raw[phones[-1].end():].strip()
    mailing = re.search(r'(?:^|\n)\s*(?:地址|收件人|邮寄地址|邮寄信息)\s*[：:]', tail)
    if mailing:
        rows[-1]['notes'] = '；'.join(filter(None, (rows[-1]['notes'], '原文补充：' + tail[mailing.start():].strip())))
    # A parenthesized role immediately after a phone identifies that number.
    for row, phone in zip(rows, phones):
        suffix = re.match(r'\s*[（(]\s*([\u4e00-\u9fff]{1,10}(?:法官团队|法官|书记员|助理)|助理|书记员)\s*[）)]', raw[phone.end():])
        if suffix:
            previous_name = row['name']
            row['name'] = suffix.group(1)
            if previous_name and previous_name != row['name']:
                row['notes'] = '；'.join(filter(None, (row['notes'], '原文关联：' + previous_name)))
    # A slash and four digits after a landline can abbreviate its last four
    # digits. Only expand an explicitly labelled person/role; never expand an
    # extension, mobile number, unlabelled digits, or a missing base number.
    suffix_pattern = re.compile(r'\s*[/／、]\s*(\d{4})\s*[（(]\s*([\u4e00-\u9fff]{1,12})\s*[）)]')
    base_rows = list(zip(rows, phones))
    for target, phone in base_rows:
        full = re.sub(r'\s+', '', phone.group())
        digits = re.sub(r'\D', '', full)
        if re.search(r'转|分机|ext', full, re.I) or re.fullmatch(r'(?:\+86-?)?1[3-9]\d{9}', full) or len(digits) < 7:
            continue
        position = phone.end()
        label = re.match(r'\s*[（(][^（）()\n]{1,16}[）)]', raw[position:])
        if label:
            position += label.end()
        insert_after = target
        while (match := suffix_pattern.match(raw, position)):
            suffix, person = match.groups()
            expanded = re.sub(r'\d{4}$', suffix, full)
            if expanded == full and not full.endswith(suffix):
                break
            extra = dict(target)
            extra.update(name=person, phone=expanded,
                         notes=f'按前一完整电话 {full} 的后四位替换为 {suffix}；请核对原文。',
                         _source=raw[phone.start():match.end()])
            rows.insert(rows.index(insert_after) + 1, extra)
            insert_after = extra
            position = match.end()
            uncertain = True
    return rows, uncertain


def validate_contact_rows(text: str, data: dict, rows: list) -> list:
    """AI may enrich a row only within that row's original evidence and known owner."""
    candidates = data.get('contacts') if isinstance(data, dict) else None
    if not isinstance(candidates, list):
        candidates = [data] if isinstance(data, dict) else []
    result = []
    for row in rows:
        current = {key: row.get(key, '') for key in ('name', 'department', 'organization', 'phone', 'email', 'notes')}
        for candidate in candidates[:100]:
            if not isinstance(candidate, dict):
                continue
            name = candidate.get('name')
            phone = candidate.get('phone')
            if name != row['name'] or not isinstance(phone, str):
                continue
            if re.sub(r'\s+', '', phone) != row['phone']:
                continue
            source = row.get('_source', text)
            checked = validate_contact_split(source, candidate, current)
            # Unassigned numbers stay explicitly unassigned; model hints cannot guess ownership.
            checked['name'] = current['name']
            result.append(checked)
            break
        else:
            result.append(current)
    return result



def register_contact_routes(app, norm, ai_call=None):
    @app.post("/api/case-manager/contacts/ai-split")
    async def ai_split_contact(request: Request):
        agent = recognition_agent(request, "contacts")
        body = await request.json()
        text = norm(body.get("text"))
        if not text:
            raise HTTPException(status_code=400, detail="请先输入需要分列的联系人信息")
        if len(text) > 12000:
            raise HTTPException(status_code=400, detail="联系人信息过长，请分段整理（每次最多 12000 字）")
        local_rows, uncertain = split_contact_rows(text)
        warning = "部分号码或审级程序的对应关系不明确，已逐号列出并标记待核对，请核对原文后保存" if uncertain else ""
        try:
            call_model = agent or ai_call or call_ai_with_fallback
            call = call_model(
                ai_config.DEFAULT_AI_MODEL,
                [
                    {
                        "role": "system",
                        "content": (
                            "你是中国律师事务所的联系人信息整理助手。请把用户给出的一段联系人信息拆分为结构化字段，"
                            "只返回JSON对象 {\"contacts\": [...]}，不要Markdown。每项字段为name、department、organization、phone、email、notes、source。"
                            "name为联系人姓名并保留称谓（如“黄法官”）；没有具体人名时，单位和部门或岗位直接标注号码的，合并填写原文单位和部门或岗位，并分别保留各字段；也可填写原文中的用途或部门名称（如缴费咨询、立案庭）；department包含原文的审级、程序和部门/岗位（如一审、二审、执行、再审）；organization为法院、仲裁委、"
                            "公司等单位，必须保留原文名称，禁止扩写简称；每行phone只能有一个电话，保留区号和分机。同一人多号码重复姓名逐号分行；不同人必须根据原文关联号码，禁止把人名列表与号码列表猜配。source提供该人及该电话的原文片段；"
                            "email为邮箱；notes放无法归入以上字段的补充信息。原文没有的信息必须返回空字符串，"
                            "不得猜测、联网补充或编造。姓名及电话号码（含区号）绝不能放入department。无法确定的内容放notes。所有字段值必须有原文依据。"
                        ),
                    },
                    {"role": "user", "content": json.dumps({"text": text}, ensure_ascii=False)},
                ],
                temperature=0,
                max_tokens=3000,
            )
            result, _actual_model = await wait_for_draft_ai(call, text, agent)
            content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
            value = re.sub(r"^```(?:json)?\s*|\s*```$", "", norm(content), flags=re.I)
            try:
                data = json.loads(value)
            except json.JSONDecodeError:
                start, end = value.find("{"), value.rfind("}")
                if start < 0 or end <= start:
                    raise ValueError("AI 未返回可解析的分列结果")
                data = json.loads(value[start:end + 1])
            if not isinstance(data, dict):
                raise ValueError("AI 分列结果格式不正确")
            contacts = validate_contact_rows(text, data, local_rows)
        except Exception as exc:
            if agent:
                raise
            contacts = validate_contact_rows(text, {}, local_rows)
            reason = "AI 识别超时" if isinstance(exc, TimeoutError) else "AI 暂不可用"
            warning = "；".join(v for v in (warning, reason + "，已用本地规则分行分列，请核对后保存") if v)
        return {"ok": True, "contact": contacts[0] if contacts else {}, "contacts": contacts, "warning": warning}

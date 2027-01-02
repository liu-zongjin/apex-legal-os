"""Parse judicial notice text without accessing messages, files, or accounts."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Sequence, Tuple


INSTITUTION_TERMS = (
    "人民法院", "法院", "仲裁委员会", "仲裁院", "人民法庭", "12368",
    "人民法院在线服务", "中国审判流程信息公开网", "电子送达平台", "案件管理平台",
)


EVENT_TERMS = (
    "开庭", "庭询", "听证", "询问", "谈话", "送达", "传票", "立案", "受理",
    "举证", "答辩", "补正", "判决书", "裁定书", "调解书", "上诉", "异议",
    "复议", "缴费", "诉讼费", "仲裁费", "保全", "执行", "案件", "案号",
    "债权人会议",
)

# The iPhone workflow compiles these same features into on-device predicates.
# Order in the distributed shortcut. These hints can wake it, never authorize delivery.
IPHONE_MESSAGE_WORDS = ("法", "仲裁", "债", "平台", "审判流程", "12368", "号")
CASE_NUMBER_PATTERN = r"[（(]\s*\d{4}\s*[）)]\s*[\u4e00-\u9fffA-Za-z0-9第#\-\s]{1,70}?号"
BANKRUPTCY_TERMS = ("管理人", "投票表决", "破产", "重整")

# A trigger without a sender filter can also see personal conversations.
# Veto obvious location/parcel coincidences before forwarding. Keep this
# narrower than the relevance score and preserve independent judicial cues.
# The iPhone and its receiver both apply this at the start of the original
# message, with DOTALL. The original text is never rewritten.
PHONE_CONTEXT_COLLISION = (
    r"(?!.*?(?:" + CASE_NUMBER_PATTERN +
    r"|【[^】\n]{0,48}(?:法院|法庭|仲裁委员会|仲裁院|电子送达平台|12368)】"
    r"|开庭|传票|庭询|听证|案号|立案|裁定书|判决书|举证|仲裁费|诉讼费|电子送达|债权人会议))"
    r"(?=.*?(?:(?:法院|法庭|仲裁院|仲裁委员会)\s*(?:的)?(?:[东南西北正侧大后]?门口?|附近|对面|旁边|楼下|停车场|公交站|地铁站)"
    r"|(?:快递|包裹|外卖|取件|取货|提货|驿站|订单|骑手).{0,36}12368"
    r"|12368.{0,36}(?:快递|包裹|外卖|取件|取货|提货|驿站|订单|骑手)))"
)


CATEGORY_RULES: Sequence[Tuple[str, Sequence[str]]] = (
    ("变更/取消", ("取消开庭", "开庭取消", "取消", "延期", "改期", "变更", "撤销通知")),
    ("开庭/庭询/听证", ("开庭", "庭询", "听证", "传唤")),
    ("上诉/异议/复议期限", ("上诉期", "上诉期限", "异议期限", "复议期限", "申请复议")),
    ("举证/答辩/补正期限", ("举证期限", "答辩期限", "补正", "提交材料", "举证", "答辩")),
    ("裁判文书送达", ("判决书", "裁定书", "调解书", "决定书", "法律文书")),
    ("材料或电子送达", ("电子送达", "送达平台", "送达", "传票", "查收文书")),
    ("立案/受理/平台状态", ("立案", "受理", "分案", "案件状态", "审判流程")),
    ("调解/谈话/询问", ("调解", "谈话", "询问")),
    ("缴费/退费", ("缴费", "诉讼费", "仲裁费", "退费")),
    ("保全/执行", ("财产保全", "保全", "执行", "查封", "冻结", "扣押")),
)


def extract_document_urls(text: str) -> List[str]:
    """Extract and normalize HTTP(S) links without accepting local/file URLs."""
    found = re.findall(r"https?://[^\s<>\]）】\"'，。；：！？]+", text or "", flags=re.I)
    result: List[str] = []
    for raw in found:
        url = raw.rstrip("。；;，,!！?？)")
        if url not in result:
            result.append(url)
    return result


def _norm(value: Any) -> str:
    return "" if value is None else str(value).strip()


def normalize_case_no(value: Any) -> str:
    text = _norm(value).translate(str.maketrans({"(": "（", ")": "）", "﹙": "（", "﹚": "）"}))
    return re.sub(r"[\s|｜]+", "", text)


def extract_case_numbers(text: str) -> List[str]:
    found: List[str] = []
    patterns = (
        r"(?:案\s*号|编号|原审案号)\s*[：:]?\s*(" + CASE_NUMBER_PATTERN + ")",
        "(" + CASE_NUMBER_PATTERN + ")",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, text or ""):
            value = normalize_case_no(match.group(1).replace("#", "粤"))
            if value and value not in found:
                found.append(value)
    return found


def classify_text(text: str) -> str:
    compact = re.sub(r"\s+", "", text or "")
    if is_bankruptcy_meeting_notice(compact):
        return "其他重要通知"
    for category, words in CATEGORY_RULES:
        if any(word in compact for word in words):
            return category
    return "其他重要通知" if any(word in compact for word in EVENT_TERMS) else ""


def is_bankruptcy_meeting_notice(text: str) -> bool:
    compact = re.sub(r"\s+", "", text or "")
    return "债权人会议" in compact and any(term in compact for term in BANKRUPTCY_TERMS)


def is_verification_code_text(text: str) -> bool:
    """Verification codes are authentication traffic, not case reminders."""
    compact = re.sub(r"\s+", "", text or "")
    if "验证码" not in compact or extract_case_numbers(compact):
        return False
    return bool(re.search(r"验证码(?:是|为)?[:：]?([A-Za-z0-9]{4,8})(?![A-Za-z0-9])", compact))


def judicial_text_score(text: str) -> int:
    """Score judicial content without applying channel-specific sender trust."""
    score = 45 if any(term in text for term in INSTITUTION_TERMS) else 0
    if any(term in text for term in EVENT_TERMS):
        score += 30
    if is_bankruptcy_meeting_notice(text):
        score += 45
    if extract_case_numbers(text):
        score += 25
    return score


def judicial_mail_hint(subject: str, sender: str) -> Dict[str, Any]:
    """Use only the headers already loaded for the unread-mail reminder."""
    text = f"{sender} {subject}"
    if "验证码" in subject or judicial_text_score(text) < 45:
        return {}
    category = classify_text(subject)
    numbers = extract_case_numbers(subject)
    if not category and not numbers:
        return {}
    return {"judicial": {"category": category, "case_numbers": numbers}}


def extract_institution(text: str) -> str:
    candidates = re.findall(r"([\u4e00-\u9fff]{2,35}(?:人民法院|法院|仲裁委员会|仲裁院|人民法庭))", text or "")
    if candidates:
        return min(candidates, key=len)
    # Bankruptcy notices often end with the debtor group's administrator's signature.
    for line in reversed((text or "").splitlines()):
        match = re.search(r"([\u4e00-\u9fff\d]{2,60}(?:公司|企业)(?:等\d+家关联企业)?管理人)", line.strip())
        if match:
            return match.group(1)
    for term in ("人民法院在线服务", "中国审判流程信息公开网", "电子送达平台", "12368"):
        if term in (text or ""):
            return term
    return ""


def _datetime_candidates(
    text: str, received_at: str = "", *, allow_inferred_year: bool = True, at_start: bool = False,
) -> List[str]:
    base = dt.datetime.now()
    try:
        base = dt.datetime.fromisoformat((received_at or "").replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        pass
    values: List[str] = []
    clock = r"(?:星期[一二三四五六日天])?[，,\s]*(上午|下午|晚上|中午)?\s*(\d{1,2})(?!\d)(?:\s*[:：时点]\s*(\d{1,2}|半))?"
    patterns = (
        r"(20\d{2})\s*[年\-/]\s*(\d{1,2})\s*[月\-/]\s*(\d{1,2})(?!\d)\s*日?" + clock,
        r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日" + clock,
    )
    # A delayed notice may be processed in a different year. The shorter
    # month/day pattern must not infer another date inside an explicit one.
    year_qualified_months = set()
    for index, pattern in enumerate(patterns):
        if index == 1 and not allow_inferred_year:
            continue
        matches = re.finditer((r"\A" if at_start else "") + pattern, text or "")
        for match in matches:
            groups = match.groups()
            if index == 0:
                year_qualified_months.add(match.start(2))
                year, month, day = map(int, groups[:3])
            else:
                if match.start(1) in year_qualified_months:
                    continue
                year = base.year
                month, day = map(int, groups[:2])
            meridiem, hour_text, minute_text = groups[-3:]
            hour = int(hour_text)
            minute = 30 if minute_text == "半" else int(minute_text or 0)
            if meridiem in {"下午", "晚上"} and hour < 12:
                hour += 12
            if meridiem == "中午" and hour < 11:
                hour += 12
            try:
                parsed = dt.datetime(year, month, day, hour, minute)
                if index == 1 and parsed < base - dt.timedelta(days=180):
                    parsed = parsed.replace(year=year + 1)
                value = parsed.isoformat(sep=" ", timespec="minutes")
                if value not in values:
                    values.append(value)
            except ValueError:
                continue
    return values


_HEARING_TERM = r"(?:开庭|庭询|听证)"


_HEARING_BEFORE_CHANGE = (
    rf"{_HEARING_TERM}(?:审理)?(?:时间|日期|安排)?(?:由[^，,。；;\n]{{1,48}})?"
    r"\s*[，,]?\s*(?:现|随后|后)?\s*(?:又|已|将|暂)?\s*(?:因故)?\s*"
)


_HEARING_RESCHEDULE = re.compile(r"(?:变更|调整|改期|改定|延期|推迟|改)\s*(?:至|为|到)|(?:另行|重新)\s*定于")


def has_original_hearing_time(text: str, received_at: str, expected: str) -> bool:
    """Only label a time as the old hearing on the homepage when the notice says so."""
    before = _HEARING_RESCHEDULE.split(text or "", maxsplit=1)[0]
    # Constrain the wording around the time, then reuse the SMS date parser.
    # A filing deadline in the preceding clause is not the original hearing.
    when = r"[\d年月日时点分半星期一二三四五六天上下午晚中:：/\s-]{6,48}"
    original = re.search(
        rf"原定于?{when}(?:在[^，,。；;\n]{{1,24}}庭)?{_HEARING_TERM}(?!前|后)|"
        rf"{_HEARING_TERM}(?:时间|日期|安排)?(?:由|从|原定于?|原为){when}[，,]?\s*$",
        before,
    )
    return bool(original and expected in _datetime_candidates(original[0], received_at))


_HEARING_UNSCHEDULE = re.compile(
    rf"(?P<original_before>原(?:定的?)?)?{_HEARING_BEFORE_CHANGE}"
    r"(?:(?:取消|延期|改期|推迟)(?!\s*[至为到])|(?:变更|调整)(?=\s*[，,]?\s*(?:另行|择日|待定)))|"
    rf"(?:取消|延期|推迟)\s*(?:(?P<original_after>原(?:定的?)?)|本次|此次)?\s*{_HEARING_TERM}"
)


def _hearing_schedule_change(
    text: str, received_at: str, *, allow_inferred_year: bool,
) -> Tuple[str, str]:
    if not re.search(_HEARING_TERM, text):
        return "", ""
    cancellations = [
        match for match in _HEARING_UNSCHEDULE.finditer(text)
        if not re.search(r"(?:申请|如需|需要|可以|可|拟)\s*$", text[:match.start()])
    ]
    for marker in reversed(list(_HEARING_RESCHEDULE.finditer(text))):
        before = text[:marker.start()]
        after = re.sub(r"^[\s：:于]+", "", text[marker.end():])
        if not (
            re.search(rf"{_HEARING_BEFORE_CHANGE}$", before)
            or re.match(rf"[^，,。；;！？\n]{{0,80}}?{_HEARING_TERM}(?!前|之前|以前)", after)
        ):
            continue
        times = _datetime_candidates(after, received_at, allow_inferred_year=allow_inferred_year, at_start=True)
        if times:
            if any(
                cancel.start() > marker.start() and not (cancel["original_before"] or cancel["original_after"])
                for cancel in cancellations
            ):
                return "unscheduled", ""
            return "rescheduled", times[0]
        if re.match(r"\d|明日|明天|后天|次日|下周|下星期|另行通知|待定|择日", after):
            return "unscheduled", ""
    if cancellations:
        return "unscheduled", ""
    return "", ""


def extract_fields(text: str, received_at: str = "", *, allow_inferred_year: bool = True) -> Dict[str, Any]:
    category = classify_text(text)
    datetimes = _datetime_candidates(text, received_at, allow_inferred_year=allow_inferred_year)
    schedule_change, changed_at = _hearing_schedule_change(
        text or "", received_at, allow_inferred_year=allow_inferred_year,
    )
    location = ""
    match = re.search(
        r"(?:开庭地点|应到处所|庭室地址|地点|地址)\s*(?:为\s*)?[：:]?\s*([^。；;\n]{2,120})",
        text or "",
    )
    if match:
        location = re.split(r"[，,]\s*(?=请|敬请|如有|案号|联系电话)|\s*https?://", match.group(1), maxsplit=1)[0].strip()
    event_type = ""
    for token in ("二审庭询", "二审开庭", "再审开庭", "执行异议听证", "开庭", "庭询", "听证", "询问", "谈话", "调解"):
        if token in (text or ""):
            event_type = token
            break
    fields = {
        "category": "变更/取消" if schedule_change else category,
        "institution": extract_institution(text),
        "case_numbers": extract_case_numbers(text),
        "event_at": changed_at if schedule_change else (datetimes[0] if datetimes else ""),
        "datetimes": datetimes,
        "location": location,
        "event_type": event_type,
        "summary": re.sub(r"\s+", " ", text or "").strip()[:180],
    }
    if schedule_change:
        fields["hearing_schedule_change"] = schedule_change
    return fields

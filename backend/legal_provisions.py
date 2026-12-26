"""Recognize specific legal provision numbers in natural-language queries."""

from __future__ import annotations

import re
from typing import Optional


_CHINESE_NUMBER_DIGITS = {
    '零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4,
    '五': 5, '六': 6, '七': 7, '八': 8, '九': 9,
}
_CHINESE_NUMBER_UNITS = {'十': 10, '百': 100, '千': 1000, '万': 10000}


def _int_to_chinese_number(value: int) -> str:
    """Convert a non-negative integer used in a provision number to Chinese numerals."""
    if value == 0:
        return '零'
    if value < 0 or value > 99999:
        return str(value)

    def under_ten_thousand(number: int) -> str:
        digits = '零一二三四五六七八九'
        units = ('', '十', '百', '千')
        result = []
        pending_zero = False
        for position in range(3, -1, -1):
            unit_value = 10 ** position
            digit = number // unit_value
            number %= unit_value
            if digit:
                if pending_zero and result:
                    result.append('零')
                result.append(digits[digit])
                result.append(units[position])
                pending_zero = False
            elif result and number:
                pending_zero = True
        text = ''.join(result)
        return text[1:] if text.startswith('一十') else text

    if value < 10000:
        return under_ten_thousand(value)
    high, low = divmod(value, 10000)
    result = under_ten_thousand(high) + '万'
    if low:
        if low < 1000:
            result += '零'
        result += under_ten_thousand(low)
    return result


def _chinese_number_to_int(text: str) -> Optional[int]:
    """Parse the conventional Chinese numerals used in Chinese legal provisions."""
    if not text or any(ch not in _CHINESE_NUMBER_DIGITS and ch not in _CHINESE_NUMBER_UNITS for ch in text):
        return None
    if all(ch in _CHINESE_NUMBER_DIGITS for ch in text):
        try:
            return int(''.join(str(_CHINESE_NUMBER_DIGITS[ch]) for ch in text))
        except ValueError:
            return None
    total = section = number = 0
    for ch in text:
        if ch in _CHINESE_NUMBER_DIGITS:
            number = _CHINESE_NUMBER_DIGITS[ch]
            continue
        unit = _CHINESE_NUMBER_UNITS[ch]
        if unit == 10000:
            section += number
            total += section * unit
            section = number = 0
        else:
            if number == 0:
                number = 1
            section += number * unit
            number = 0
    return total + section + number


def _find_title_spans(text: str) -> list[tuple[int, int]]:
    """按配对的《》扫描法规名称区间，支持名称内嵌套书名号（如《关于适用《民诉法》的解释》）。"""
    spans: list[tuple[int, int]] = []
    depth, start = 0, -1
    for index, ch in enumerate(text):
        if ch == "《":
            if depth == 0:
                start = index
            depth += 1
        elif ch == "》" and depth:
            depth -= 1
            if depth == 0 and start != -1:
                spans.append((start, index + 1))
                start = -1
    return spans


_NUMBER = r'(?:\d{1,5}|[零〇一二两三四五六七八九十百千万]{1,10})'
_PROVISION = re.compile(rf'第?({_NUMBER})条')
_LIST = r'(?:以及|[、，,和及与])'
_RANGE = r'[至到—–-]'
_MAX_DIRECT_PROVISIONS = 16


def _number(raw):
    value = int(raw) if raw.isdigit() else _chinese_number_to_int(raw)
    if not value or value > 99999:
        return None
    if any(c in _CHINESE_NUMBER_UNITS for c in raw) and raw.replace('两', '二').replace('〇', '零') != _int_to_chinese_number(value):
        return None
    return value


def _provision_list(expression):
    """Parse an entire list. A bad range must not silently reduce to its endpoints."""
    numbers = []
    for part in re.split(_LIST, expression):
        sequence = re.split(_RANGE, part)
        if len(sequence) > 2:
            return []
        endpoints = []
        for token in sequence:
            match = _PROVISION.fullmatch(token)
            if not match or not (value := _number(match[1])):
                return []
            endpoints.append(value)
        start, end = endpoints[0], endpoints[-1]
        if not start <= end < start + _MAX_DIRECT_PROVISIONS:
            return []
        numbers.extend(range(start, end + 1))
        if len(numbers) > _MAX_DIRECT_PROVISIONS:
            return []
    return numbers


def exact_provision_requests(question: str) -> list[tuple[str, int]]:
    """Bind each provision to its own title. Only shortcut complete lookup requests."""
    text = re.sub(r'\s+', '', question or '').rstrip('？?。！!')
    suffix = re.search(r'(?:的|之)?(?:(?:(?:规定)?原文|条文|内容|具体规定)(?:是什么)?|是什么|怎么规定|如何规定|是如何规定的)$', text)
    if not suffix:
        return []
    text = text[:suffix.start()]
    text = re.sub(r'^(?:请问|请查询|查询|帮我查(?:一下)?|我国|请提供|请列出|请给出)', '', text)
    spans = _find_title_spans(text)
    if spans:
        if spans[0][0]:
            return []
        groups = [(text[start + 1:end - 1], text[end:next_start])
                  for (start, end), (next_start, _) in zip(spans, spans[1:] + [(len(text), 0)])]
    else:
        # Retain plain names such as 公司法第100条. Avoid treating a question or
        # a reference to the previous turn as the name of a missing document.
        match = re.fullmatch(r'([\w（）()]+?(?:法典|法|条例|规定|办法|规则|解释|决定))(第.+)', text)
        if not match:
            return []
        groups = [(match[1], match[2])]
    requests = []
    for i, (title, expression) in enumerate(groups):
        if i + 1 < len(groups):
            expression = re.sub(_LIST + '$', '', expression)
        numbers = _provision_list(expression)
        if not title or not numbers:
            return []
        requests.extend((title, n) for n in numbers)
        if len(requests) > _MAX_DIRECT_PROVISIONS:
            return []
    return list(dict.fromkeys(requests))


def law_title_key(title: str) -> str:
    """Permit the national short title and typography differences, retain the version."""
    key = re.sub(r'[\s《》〈〉<>“”"\']', '', title).replace('（', '(').replace('）', ')')
    key = re.sub(r'\.(?:docx?|pdf|txt|html?)$', '', key, flags=re.I)
    return re.sub(r'^中华人民共和国', '', key)


def matches_law_title(title: str, requested_key: str) -> bool:
    key = law_title_key(title)
    return key == requested_key or re.sub(
        r'\((?:19|20)\d{2}年?(?:修订|修正|公布|施行)?(?:文本|版)?\)$', '', key) == requested_key


def _legal_provision_numbers(question: str) -> list[int]:
    """Include mixed shorthand and bounded ranges in ordinary retrieval too."""
    text = re.sub(r'\s+', '', question or '')
    pattern = rf'(?:第{_NUMBER}|(?<!\d)\d{{1,5}})条(?:(?:{_LIST}|{_RANGE})第?{_NUMBER}条)*'
    numbers = []
    for match in re.finditer(pattern, text):
        numbers.extend(_provision_list(match[0]))
    return list(dict.fromkeys(numbers))


def _legal_provision_locators(question: str) -> list[str]:
    """Generate storage-compatible locator variants for provision references."""
    locators = []
    for number in _legal_provision_numbers(question):
        for locator in (f'第{number}条', f'第{_int_to_chinese_number(number)}条'):
            if locator not in locators:
                locators.append(locator)
    return locators

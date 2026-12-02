"""Normalize shared case-manager fields and timestamps."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, Optional


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def row_dict(row) -> Dict[str, Any]:
    return dict(row) if row else {}


def norm(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (dt.datetime, dt.date)):
        return to_iso(value)
    return str(value).strip()


def to_iso(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, dt.datetime):
        return value.replace(microsecond=0).isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return ""
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
    ):
        try:
            parsed = dt.datetime.strptime(text, fmt)
            if "%H" in fmt:
                return parsed.isoformat(sep=" ")
            return parsed.date().isoformat()
        except ValueError:
            pass
    return text


def parse_date(value: Any) -> Optional[dt.date]:
    text = to_iso(value)
    if not text:
        return None
    try:
        return dt.datetime.fromisoformat(text.replace(" ", "T")).date()
    except ValueError:
        try:
            return dt.date.fromisoformat(text[:10])
        except ValueError:
            return None


def parse_datetime(value: Any) -> Optional[dt.datetime]:
    text = to_iso(value)
    if not text:
        return None
    try:
        if len(text) <= 10:
            return dt.datetime.combine(dt.date.fromisoformat(text), dt.time(9, 0))
        return dt.datetime.fromisoformat(text.replace(" ", "T"))
    except ValueError:
        return None


def normalize_case_no(value: Any) -> str:
    text = norm(value)
    text = text.translate(str.maketrans({"(": "（", ")": "）"}))
    return re.sub(r"\s+", "", text)

"""Shared value normalization and storage formats for civil and execution filings."""
from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from typing import Any


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(value: Any, fallback: Any) -> Any:
    try:
        return json.loads(value or "")
    except (TypeError, ValueError):
        return fallback


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _identity_key(value: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", _norm(value))).upper()

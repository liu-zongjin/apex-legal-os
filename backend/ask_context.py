"""Request-local state and conversation history shared by ask workflows."""

from __future__ import annotations

import contextvars
import json
from typing import Dict, List, Optional

from . import ai_context


DEFER_COMPLETION = contextvars.ContextVar('ask_defer_completion', default=False)


def progress_error(detail):
    """Keep one-time OCR challenges out of persistent task progress."""
    if isinstance(detail, dict) and detail.get('code') == 'CASE_OCR_CONSENT_REQUIRED':
        return '等待确认本次需要识读的扫描页'
    return str(detail)[:180]


def normalise_conversation_context(raw_context: Optional[str]) -> List[Dict[str, str]]:
    """Validate client history, unless the request has managed history already."""
    managed_history = ai_context.current_history()
    if managed_history is not None:
        return managed_history
    if not raw_context:
        return []
    try:
        items = json.loads(raw_context)
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(items, list):
        return []
    result: List[Dict[str, str]] = []
    remaining = 12000
    for item in items[-8:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip()
        content = str(item.get("content") or "").strip()
        if role not in {"user", "ai"} or not content or remaining <= 0:
            continue
        content = content[:min(4000, remaining)]
        remaining -= len(content)
        result.append({"role": role, "content": content})
    return result

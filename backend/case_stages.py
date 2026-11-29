"""Shared, conservative stage vocabulary for intake and case entry."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def stage_catalog():
    path = Path(__file__).resolve().parent.parent / 'frontend' / 'apex-case-stage-catalog.json'
    return json.loads(path.read_text(encoding='utf-8'))


def stage_options():
    return [item['label'] for group in stage_catalog()['groups'] for item in group['items']]


def normalize_stage(value):
    """Resolve only an exact catalog name or explicit alias, with optional notes."""
    text = str(value or '').strip()
    candidates = [text]
    if text.endswith(('）', ')')):
        pairs, depth = {'）':'（', ')':'('}, []
        for index in range(len(text) - 1, -1, -1):
            char = text[index]
            if char in pairs:
                depth.append(pairs[char])
            elif char in ('（', '('):
                if not depth or depth.pop() != char:
                    break
                if not depth:
                    candidates.append(text[:index].strip())
                    break
    for candidate in candidates:
        for group in stage_catalog()['groups']:
            for item in group['items']:
                if candidate == item['label'] or candidate in item.get('aliases', []):
                    return item['label']
    return ''

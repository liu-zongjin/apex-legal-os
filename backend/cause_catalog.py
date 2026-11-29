"""Document wording backed by the same cause catalog as the form picker."""
from __future__ import annotations

from functools import lru_cache

import json
import re
from pathlib import Path


@lru_cache(maxsize=1)
def _catalog_nodes(frontend_dir: Path):
    return json.loads((frontend_dir / "apex-cause-catalog.json").read_text(encoding="utf-8"))["nodes"]


@lru_cache(maxsize=1)
def _catalog_names(frontend_dir: Path) -> frozenset:
    return frozenset(
        node["label"] for node in _catalog_nodes(frontend_dir)
        if node["category"] != "criminal" or node.get("entry")
    )


def document_cause_label(value: str, frontend_dir: Path) -> str:
    label = (value or "").strip()
    if not label or label.endswith(("纠纷", "争议", "罪")):
        return label
    if label in _catalog_names(frontend_dir):
        return label
    return f"{label}纠纷"


def material_cause_label(value: str, frontend_dir: Path, evidence: str = "", complaint: str = "") -> str:
    """Match a suggestion to the shared catalog without inventing a new cause."""
    text = str(value or "").strip()
    names = _catalog_names(frontend_dir)
    # Exact catalog labels can themselves contain parentheses; preserve those.
    if text in names:
        label = text
    else:
        matches = [name for name in names if text.startswith(name) and
                   re.match(r"^\s*[（(].*[）)]\s*$", text[len(name):])]
        label = max(matches, key=len) if matches else ""
    if label == "执行异议之诉" and complaint:
        specific, _ = _cause_from_document_roles(complaint)
        compact = re.sub(r'\s+', '', complaint)
        continuing = re.search(r'(?:继续|准许|许可).{0,8}(?:执行|保全|查封)', compact)
        excluding = re.search(r'(?:排除|停止|不得).{0,8}(?:执行|查封)', compact)
        supported = (specific == '申请执行人执行异议之诉' and continuing) or (specific == '案外人执行异议之诉' and excluding)
        if specific in names and supported:
            return specific
    if not label:
        return ""
    # A more specific catalog descendant is useful only when the cited words
    # themselves identify one unambiguous descendant of the model's label.
    entries = _catalog_nodes(frontend_dir)
    nodes = {node['id']: node for node in entries}
    base_ids = {node['id'] for node in entries if node['label'] == label}
    matches = set()
    for node in entries:
        if node['label'] not in names or node['label'] == label or node['label'] not in evidence:
            continue
        parent = node.get('parent')
        while parent and parent in nodes:
            if parent in base_ids:
                matches.add(node['label'])
                break
            parent = nodes[parent].get('parent')
    longest = {name for name in matches if not any(name != other and name in other for other in matches)}
    return next(iter(longest)) if len(longest) == 1 else label


def _cause_from_document_roles(complaint_text: str) -> tuple[str, str]:
    """Resolve only an unambiguous cause subtype stated by party capacities.

    A pleading will often use the court's *party capacities* instead of
    printing an exact cause name.  This is especially important where the
    court presents sibling causes with nearly identical words.  The rule below
    does not inspect names, courts, or file paths: it uses the litigation
    relationship printed in the pleading and applies only where that
    relationship determines a court taxonomy label without legal guesswork.
    Other causes stay open for AI extraction and lawyer confirmation.
    """
    text = str(complaint_text or "")
    if "执行异议" not in text:
        return "", ""
    roles: dict[str, list[str]] = {"原告": [], "被告": []}
    for role, capacity in re.findall(r"(?m)^\s*(原告|被告)\s*(?:[（(]([^）)]{1,32})[）)])?\s*[：:]", text):
        if capacity:
            roles[role].append(re.sub(r"\s+", "", capacity))
    plaintiffs = " ".join(roles["原告"])
    defendants = " ".join(roles["被告"])
    applicant_terms = ("申请执行人", "执行申请人", "保全申请人")
    plaintiff_applicant = any(term in plaintiffs for term in applicant_terms)
    defendant_applicant = any(term in defendants for term in applicant_terms)
    plaintiff_outsider = "案外人" in plaintiffs
    defendant_outsider = "案外人" in defendants
    if plaintiff_applicant and defendant_outsider and not plaintiff_outsider and not defendant_applicant:
        return "申请执行人执行异议之诉", "起诉状载明原告为申请人、被告为案外人，并围绕排除执行/继续保全提出请求"
    if plaintiff_outsider and defendant_applicant and not plaintiff_applicant and not defendant_outsider:
        return "案外人执行异议之诉", "起诉状载明原告为案外人、被告为申请人"
    return "", ""

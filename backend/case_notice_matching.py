"""Match parsed hearing and preservation notices to active cases."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Callable, Dict, List, Optional

from .case_manager_values import norm, normalize_case_no, row_dict
from .case_notice_recognition import extract_notice_case_numbers, normalize_notice_case_no


def normalize_party_name(value: Any) -> str:
    text = norm(value)
    text = re.sub(r"[\s\u3000·•,，。；;、:：()（）【】\[\]]+", "", text)
    text = text.lower().replace("有限责任公司", "有限公司")
    return text


def party_name_similarity(left: str, right: str) -> int:
    if not left or not right:
        return 0
    if left == right:
        return 100
    if len(left) >= 4 and (left in right or right in left):
        return 92
    if len(left) < 4 or len(right) < 4:
        return 0
    ratio = SequenceMatcher(None, left, right).ratio()
    return round(ratio * 100) if ratio >= 0.78 else 0


class NoticeCaseMatcher:
    def __init__(self, get_db: Callable[[], Any]):
        self.get_db = get_db

    def by_case_numbers(
        self,
        case_numbers: List[str], *, require_unique: bool = False,
    ) -> Optional[Dict[str, Any]]:
        normalized = [normalize_case_no(x) for x in case_numbers if normalize_case_no(x)]
        if not normalized:
            return None
        with self.get_db() as conn:
            rows = conn.execute(
                """SELECT cn.case_id, cn.case_no, cn.court, c.title, c.case_type, c.court_contact, c.party_contact
                   FROM case_manager_case_numbers cn JOIN case_manager_cases c ON c.id=cn.case_id
                   WHERE COALESCE(c.source_status, 'active')='active'"""
            ).fetchall()
            if require_unique:
                matches = {}
                for row in rows:
                    stored = extract_notice_case_numbers(row["case_no"]) or [normalize_notice_case_no(row["case_no"])]
                    rank = min((normalized.index(number) for number in stored if number in normalized), default=len(normalized))
                    if rank < len(normalized):
                        previous = matches.get(row["case_id"])
                        if previous is None or rank < previous[0]:
                            matches[row["case_id"]] = (rank, row)
                return row_dict(next(iter(matches.values()))[1]) if len(matches) == 1 else None
            for row in rows:
                if normalize_case_no(row["case_no"]) in normalized:
                    return row_dict(row)
        return None

    def by_parties(
        self,
        party_names: Optional[List[str]] = None,
        applicant: str = "",
        respondent: str = "",
        *, source_text: str,
    ) -> Optional[Dict[str, Any]]:
        raw_names = list(party_names or []) + [applicant, respondent]
        source = normalize_party_name(source_text)
        names: List[str] = []
        for value in raw_names:
            normalized = normalize_party_name(value)
            if normalized and normalized in source and normalized not in names:
                names.append(normalized)
        if not names:
            return None
        with self.get_db() as conn:
            rows = conn.execute(
                """SELECT c.id AS case_id, c.title, c.case_type, c.court_contact, c.party_contact,
                          p.name AS party_name, p.role AS party_role, p.party_group,
                          cn.case_no, cn.court
                   FROM case_manager_cases c
                   LEFT JOIN case_manager_parties p ON p.case_id=c.id
                   LEFT JOIN case_manager_case_numbers cn ON cn.case_id=c.id
                   WHERE COALESCE(c.source_status, 'active')='active'"""
            ).fetchall()
        candidates: Dict[int, Dict[str, Any]] = {}
        for row in rows:
            item = row_dict(row)
            case_id = int(item.get("case_id") or 0)
            party = normalize_party_name(item.get("party_name"))
            title = normalize_party_name(item.get("title"))
            if not case_id:
                continue
            candidate = candidates.setdefault(case_id, {
                key: item.get(key) for key in ("case_id", "title", "case_type", "court_contact", "party_contact", "case_no", "court")
            })
            scores = candidate.setdefault("_party_scores", {})
            matched_sources = candidate.setdefault("matched_parties", {})
            if party:
                for index, name in enumerate(names):
                    similarity = party_name_similarity(name, party)
                    if similarity and similarity > scores.get(index, 0):
                        scores[index] = similarity
                        matched_sources[index] = item.get("party_name") or name
            # 有些旧案件只在案件名称中保留对方名称，兼容从 title 兜底匹配。
            if title:
                for index, name in enumerate(names):
                    similarity = party_name_similarity(name, title)
                    if similarity >= 92 and similarity > scores.get(index, 0):
                        scores[index] = similarity - 3
                        matched_sources[index] = item.get("title") or name
            if not candidate.get("case_no") and item.get("case_no"):
                candidate["case_no"] = item.get("case_no")
            if not candidate.get("court") and item.get("court"):
                candidate["court"] = item.get("court")
        viable = []
        for candidate in candidates.values():
            scores = candidate.pop("_party_scores", {})
            matched_sources = candidate.pop("matched_parties", {})
            if not scores:
                continue
            # 被保全人通常是最稳定的主体；双主体同时命中时显著提高优先级。
            exact_count = sum(1 for value in scores.values() if value >= 100)
            score = sum(scores.values()) + len(scores) * 20 + exact_count * 15
            candidate["_match_score"] = score
            candidate["matched_parties"] = sorted(set(matched_sources.values()))
            viable.append(candidate)
        if not viable:
            return None
        winner = max(viable, key=lambda item: item["_match_score"])
        if sum(item["_match_score"] == winner["_match_score"] for item in viable) > 1:
            return None
        winner.pop("_match_score", None)
        return winner

    def by_source_text(self, text: str, *, reference: str = "") -> Optional[Dict[str, Any]]:
        from .case_text_matching import match_case_text
        with self.get_db() as conn:
            rows = conn.execute("""SELECT c.id AS case_id, c.title, c.case_type,
                c.court_contact, c.party_contact, p.name AS party_name
                FROM case_manager_cases c LEFT JOIN case_manager_parties p ON p.case_id=c.id
                WHERE COALESCE(c.source_status, 'active')='active'""").fetchall()
        matched = match_case_text(text, [row_dict(row) for row in rows], reference=reference)
        return {key: matched.get(key) for key in
                ('case_id', 'title', 'case_type', 'court_contact', 'party_contact')} if matched else None


def merge_matched_case_into_hearing(
    parsed: Dict[str, Any], matched: Optional[Dict[str, Any]], *, use_matched_number: bool = True,
) -> Dict[str, Any]:
    item = dict(parsed)
    if matched:
        item["case_id"] = matched.get("case_id")
        item["title"] = matched.get("title") or item.get("title") or ""
        if not item.get("court"):
            item["court"] = matched.get("court") or ""
        if use_matched_number and not item.get("case_no"):
            item["case_no"] = matched.get("case_no") or ""
        item["court_contact"] = "\n".join([x for x in [item.get("court_contact"), matched.get("court_contact")] if x])
        if not item.get("party_contact"):
            item["party_contact"] = matched.get("party_contact") or ""
    return item


def merge_matched_case_into_preservation(parsed: Dict[str, Any], matched: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    item = dict(parsed)
    if matched:
        item["case_id"] = matched.get("case_id")
        item["title"] = matched.get("title") or item.get("title") or ""
        if not item.get("case_no"):
            item["case_no"] = matched.get("case_no") or ""
        item["items"] = [
            {**group, "case_id": matched.get("case_id"), "title": matched.get("title") or group.get("title") or ""}
            for group in (item.get("items") or [item])
        ]
    return item

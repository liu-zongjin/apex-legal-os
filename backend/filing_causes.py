"""Civil case terminology, court names and verified cause dictionary entries."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from .filing_values import _loads, _norm, _now


# The court's taxonomy is not always phrased like the cause stated in a
# complaint.  Keep these aliases explicit and conservative: they are used to
# select a previously verified court code, never to invent a new cause.
CAUSE_ALIASES = {
    "股权转让合同纠纷": "股权转让纠纷",
}


def _normalise_cause(value: Any) -> str:
    """Return the court taxonomy label for a known, unambiguous alias.

    The official cause listing sometimes carries invisible characters (for
    example a zero-width space inside “建设工程施工合同纠纷”).  Strip any such
    characters so a complaint's plain wording matches the official label while
    the readable Chinese text is preserved.
    """
    cause = re.sub(r"[\u200b\u200c\u200d\ufeff\u00a0\u3000]", "", _norm(value))
    compact = re.sub(r"\s+", "", cause)
    for source, target in CAUSE_ALIASES.items():
        if compact == re.sub(r"\s+", "", source):
            return target
    return cause


def _normalise_court_name(name: Any) -> str:
    """Normalise a court name so 全称/俗称 match only for lookup purposes.

    The online service returns the full name (“广东省广州市中级人民法院”)
    while a pleading often writes the short form (“广州市中级人民法院”).
    Stripping the leading province-level region lets a previously verified
    template be reused without inventing court data.
    """
    value = re.sub(r"\s+", "", _norm(name))
    return re.sub(
        r"^(?:北京市|上海市|天津市|重庆市|河北省|山西省|辽宁省|吉林省|黑龙江省|"
        r"江苏省|浙江省|安徽省|福建省|江西省|山东省|河南省|湖北省|湖南省|广东省|"
        r"海南省|四川省|贵州省|云南省|陕西省|甘肃省|青海省|台湾省|"
        r"内蒙古自治区|广西壮族自治区|西藏自治区|宁夏回族自治区|新疆维吾尔自治区|"
        r"香港特别行政区|澳门特别行政区)",
        "",
        value,
    )


APPLICATION_CAUSE_KEYWORDS = ("申请确认仲裁协议效力", "确认仲裁协议效力", "仲裁协议效力异议", "仲裁协议效力")
# 官网将“确认仲裁协议效力”列为独立案由；其文书是《仲裁协议效力异议
# 申请书》或《申请书》，发起人为“申请人”，对方为“被申请人”。识别环节
# 按案由切换术语，避免把申请书当成民事起诉状、把申请人误判为原告。
CASE_TERMS_LITIGATION = {
    "case_kind": "litigation",
    "document_label": "民事起诉状",
    "request_label": "诉讼请求",
    "plaintiff_label": "原告",
    "defendant_label": "被告",
    "third_label": "第三人",
    "parties_label": "原、被告",
    "facts_label": "事实与理由",
}
CASE_TERMS_APPLICATION = {
    "case_kind": "application",
    "document_label": "申请书",
    "request_label": "请求事项",
    "plaintiff_label": "申请人",
    "defendant_label": "被申请人",
    "third_label": "第三人",
    "parties_label": "申请人、被申请人",
    "facts_label": "事实与理由",
}


def _case_terms(cause: Any) -> dict[str, str]:
    """Return the document and party terms a cause uses when filing.

    普通民事诉讼使用“民事起诉状 / 原告 / 被告 / 诉讼请求”；申请确认仲裁
    协议效力等申请类案件使用“申请书 / 申请人 / 被申请人 / 请求事项”。
    术语仅服务于识别、确认页与校验文案，不影响官网角色码与 Token API。
    """
    raw = _norm(cause)
    compact = re.sub(r"\s+", "", raw)
    if any(keyword in compact or keyword in raw for keyword in APPLICATION_CAUSE_KEYWORDS):
        return dict(CASE_TERMS_APPLICATION)
    return dict(CASE_TERMS_LITIGATION)


def _role_label(role: str, terms: dict[str, str]) -> str:
    """Return the party term for a role under the case's terms."""
    mapping = {
        "plaintiffs": terms.get("plaintiff_label", "原告"),
        "defendants": terms.get("defendant_label", "被告"),
        "third_parties": terms.get("third_label", "第三人"),
    }
    return mapping.get(role, role)


CAUSE_DICT_TABLE = "automated_filing_cause_dict"
CAUSE_DICT_TTL_SECONDS = 7 * 24 * 3600
OFFICIAL_CAUSE_GROUP_CIVIL_FIRST_INSTANCE = "1501_000001-0301"


def _cause_dict_fresh(conn: Any) -> bool:
    """Return whether the local official cause dictionary was refreshed recently."""
    try:
        row = conn.execute(
            """SELECT MAX(datetime(updated_at)) FROM automated_filing_cause_dict"""
        ).fetchone()
    except Exception:
        return False
    latest = row[0] if row else None
    if not latest:
        return False
    try:
        age = (dt.datetime.now() - dt.datetime.fromisoformat(latest)).total_seconds()
    except (TypeError, ValueError):
        return False
    return 0 <= age < CAUSE_DICT_TTL_SECONDS


def _store_cause_dict(conn: Any, groups: dict[str, Any]) -> int:
    """Persist a refreshed official cause dictionary (label + laayMz code)."""
    count = 0
    for group_code, items in (groups or {}).items():
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            cause = _normalise_cause(item.get("text") or item.get("label"))
            code = _norm(item.get("value"))
            if not cause or not code or not re.fullmatch(r"[0-9A-Za-z_-]+", code):
                continue
            try:
                conn.execute(
                    """INSERT INTO automated_filing_cause_dict(cause,cause_code,group_code,source,updated_at)
                       VALUES(?,?,?,?,?)
                       ON CONFLICT(cause,cause_code) DO UPDATE SET
                         group_code=excluded.group_code, updated_at=excluded.updated_at""",
                    (cause, code, str(group_code), "official", _now()),
                )
            except Exception:
                continue
            count += 1
    conn.commit()
    return count


def _all_cause_candidates(conn: Any, court_name: str = "") -> list[dict[str, str]]:
    """Return the cached official cause dictionary as exact label/code pairs."""
    try:
        rows = conn.execute(
            """SELECT cause,cause_code,group_code FROM automated_filing_cause_dict
               ORDER BY CASE WHEN group_code=? THEN 0 ELSE 1 END, datetime(updated_at) DESC, cause""",
            (OFFICIAL_CAUSE_GROUP_CIVIL_FIRST_INSTANCE,),
        ).fetchall()
    except Exception:
        return []
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        label = _norm(row["cause"])
        code = _norm(row["cause_code"])
        if not label or not code or label in seen:
            continue
        seen.add(label)
        candidates.append({"label": label, "code": code, "verified_for_current_court": "false"})
    return candidates


def _verified_cause_candidates(conn: Any, court_name: str = "") -> list[dict[str, str]]:
    """Return exact labels/codes previously read back from the official site.

    This is intentionally a cache of verified court data, not a static cause
    dictionary.  It gives the model and reviewer exact wording when available
    while leaving the input open for every other official cause.
    """
    try:
        rows = conn.execute(
            """SELECT court_name,cause,cause_code,detail_json FROM case_manager_court_online_layy
               WHERE COALESCE(cause,'')<>'' OR COALESCE(detail_json,'') NOT IN ('','{}')
               ORDER BY CASE WHEN court_name=? THEN 0 ELSE 1 END, datetime(updated_at) DESC,id DESC
               LIMIT 500""",
            (_norm(court_name),),
        ).fetchall()
    except Exception:
        return []
    candidates: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        payload = _loads(row["detail_json"], {})
        details = payload.get("layyxq") if isinstance(payload, dict) else {}
        layy = details.get("layy") if isinstance(details, dict) else {}
        label = _norm(layy.get("laay")) if isinstance(layy, dict) else ""
        code = _norm(layy.get("laayMz")) if isinstance(layy, dict) else ""
        label = label or _norm(row["cause"])
        code = code or _norm(row["cause_code"])
        key = (re.sub(r"\s+", "", label), code)
        # Older imported rows can contain the display label in the code field.
        # It is not a verified taxonomy code and must never become a candidate.
        if not label or not code or re.sub(r"\s+", "", label) == re.sub(r"\s+", "", code) or key in seen:
            continue
        seen.add(key)
        candidates.append({
            "label": label,
            "code": code,
            "verified_for_current_court": str(_norm(row["court_name"]) == _norm(court_name)
                                               or _normalise_court_name(row["court_name"]) == _normalise_court_name(court_name)).lower(),
        })
    # Merge the cached official cause dictionary.  It is a national taxonomy so
    # a code observed in one court is valid for every court; such entries are
    # exact and may model/referee need them even before a draft has been read
    # back.  Verified read-back candidates always sort first.
    for extra in _all_cause_candidates(conn, court_name):
        extra_key = (re.sub(r"\s+", "", extra["label"]), extra["code"])
        if not extra["label"] or not extra["code"] or re.sub(r"\s+", "", extra["label"]) == re.sub(r"\s+", "", extra["code"]) or extra_key in seen:
            continue
        seen.add(extra_key)
        candidates.append(extra)
    return candidates

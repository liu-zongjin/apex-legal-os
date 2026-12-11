"""Prepare and match series intake drafts without changing case records."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterable, List

from fastapi import HTTPException

from .case_notice_recognition import (
    clean_notice_text, extract_labeled_value, extract_notice_case_numbers,
    extract_pdf_notice_text, ocr_image_bytes, parse_notice_court,
)
from .hearing_case_numbers import extract_numbers, number_type
from .judicial_sms_parsing import normalize_case_no


INTAKE_TEXT_LIMIT = 24_000
INTAKE_FILE_LIMIT = 12 * 1024 * 1024
INTAKE_NUMBER_LIMIT = 20
INTAKE_FIELDS = {"case_type": "案由", "current_stage": "阶段", "court": "受理机构"}
_PARTY_LINE = re.compile(
    r"^\s*(申请保全人|申请执行人|被申请人|被执行人|被传唤人|申请人|被保全人|原告|被告|第三人|当事人姓名)\s*[：:｜|]\s*([^；;。]{2,100})"
)
_NUMBER = re.compile(r"（[0-9]{4}）[\u4e00-\u9fffA-Za-z0-9第\-]{1,69}[0-9]号")


def intake_value(value: Any, limit: int = 200) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def intake_case_no(value: Any) -> str:
    normalized = normalize_case_no(intake_value(value))
    return normalized if _NUMBER.fullmatch(normalized) else ""


def _has_intake_number(text: str) -> bool:
    return any(intake_case_no(value) for value in extract_notice_case_numbers(text))


def extract_series_intake_upload(data: bytes, filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return extract_pdf_notice_text(data, accept_text=_has_intake_number)
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}:
        return clean_notice_text(ocr_image_bytes(data, accept_text=_has_intake_number))
    if suffix in {".txt", ".text"}:
        try:
            return clean_notice_text(data.decode("utf-8-sig"))
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="TXT 需使用 UTF-8 编码。可直接粘贴正文。") from exc
    raise HTTPException(status_code=400, detail="请选择 PDF、图片或 TXT。")


def parse_series_intake(text: str, source: str) -> List[Dict[str, Any]]:
    text = clean_notice_text(text)
    numbers = list(dict.fromkeys(key for value in extract_notice_case_numbers(text) if (key := intake_case_no(value))))
    if len(numbers) > INTAKE_NUMBER_LIMIT:
        raise HTTPException(status_code=400, detail="一次最多核对 20 个案号。请缩小材料范围。")
    lines = text.splitlines()
    draft = []
    for key in numbers:
        line = next((line for line in lines if key in normalize_case_no(line.replace("#", "粤"))), "")
        # A derived phase describes this number, even in a document that mentions several cases.
        phase = number_type(key)
        evidence = {"case_no": f"{source} · {line[:240]}" if line else source}
        if phase:
            evidence["current_stage"] = "根据案号识别的程序，请核对当前阶段"
        draft.append({"case_no": key, "number_type": phase, "current_stage": phase, "evidence": evidence})
    if len(draft) != 1:
        return draft
    item = draft[0]
    court = parse_notice_court(text) or extract_labeled_value(text, ("受理机构", "审理机构", "法院", "仲裁委"))
    if court and not re.search(r"(?:法院|仲裁委员会|仲裁院|人民法庭)$", court):
        court = ""
    case_type = extract_labeled_value(text, ("案由",), 80)
    for key, value in {"court": court, "case_type": case_type}.items():
        if value and normalize_case_no(value) in normalize_case_no(text):
            item[key] = value
            item["evidence"][key] = f"{source} · {value}"
    parties = {}
    for line in lines:
        if match := _PARTY_LINE.match(line):
            role, names = match.groups()
            for name in re.split(r"[、，,｜|]", names):
                name = name.strip()
                if 2 <= len(name) <= 80 and name not in parties:
                    parties[name] = {"name": name, "role": role, "source": f"{source} · {line[:180]}"}
    item["parties"] = list(parties.values())[:20]
    return draft


def intake_matches(conn: Any, numbers: Iterable[str]) -> Dict[str, List[Dict[str, Any]]]:
    result = {number: [] for number in numbers}
    if not result:
        return result
    # The SQL prefilter ignores spaces inside the year and serial. It returns
    # candidates only, including legacy rows that cover several case numbers.
    patterns = []
    for number in result:
        serial = re.search(r"[0-9]+(?=号$)", number).group()
        patterns.append("%" + "%".join(number[1:5] + serial) + "%号%")
    rows = conn.execute(
        """SELECT n.id AS number_id,n.case_no,n.court,n.number_type,c.id,c.case_kind,c.source_status,
                  c.parent_series_id,c.series_code,c.series_display_name,c.case_type,c.current_stage
           FROM case_manager_case_numbers n JOIN case_manager_cases c ON c.id=n.case_id
           WHERE """ + " OR ".join("n.case_no LIKE ?" for _ in patterns), patterns,
    )
    for row in rows:
        parts = extract_numbers(normalize_case_no(row["case_no"]))
        for number in result.keys() & set(parts):
            result[number].append({**dict(row), "single_number": len(parts) == 1})
    return result


def intake_target(matches: List[Dict[str, Any]], series_id: int) -> Dict[str, Any]:
    if not matches:
        return {"status": "new"}
    ids = {row["id"] for row in matches}
    if len(ids) != 1:
        return {"status": "blocked", "reason": "该案号有多条案件记录，请先核对归属。"}
    row = matches[0]
    if row["case_kind"] != "series_child" or row["parent_series_id"] != series_id:
        return {"status": "blocked", "reason": "该案号已登记在本系列之外，请先核对归属。"}
    if row["source_status"] == "deleted":
        return {"status": "blocked", "reason": "该案号位于本系列的回收站，请先核对是否恢复。"}
    number_id = row["number_id"] if len(matches) == 1 and row["single_number"] else None
    missing = []
    if row["source_status"] != "archived":
        missing = [key for key in ("case_type", "current_stage") if not intake_value(row[key])]
        if number_id and not intake_value(row["court"]):
            missing.append("court")
    return {"status": "existing", "id": row["id"], "number_id": number_id, "missing": missing,
            "series_code": row["series_code"], "display_name": row["series_display_name"]}

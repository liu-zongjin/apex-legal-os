"""Draft preservation rows from one judicial SMS and its own local deliveries."""
from __future__ import annotations

import re
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException

from .case_notice_recognition import (
    clean_notice_text, compact_notice_text, extract_notice_case_numbers,
    ocr_image_bytes, parse_preservation_date, parse_preservation_group_fields,
    preservation_type_from_text,
)
from .file_text import read_docx_blocks
from .file_vision import profile_page
from .preservation_renewals import COURT, _clean_spaced_chinese


PRESERVATION_DOCUMENT_TERMS = (
    "查封财产清单", "查封清单", "查封物品清单", "扣押财产清单", "冻结财产清单",
    "查封扣押冻结清单", "保全财产清单", "财产保全清单", "保全情况告知书",
    "保全告知书", "保全结果告知书", "保全结果通知书", "保全措施告知书",
    "查封裁定", "保全裁定", "冻结裁定", "扣押裁定", "续封裁定", "续冻裁定",
)
PRESERVATION_EXCLUDE_TERMS = (
    "解除", "解封", "解冻", "解押", "驳回", "不予", "撤销", "退回", "未采取", "未查封", "未冻结",
    "行为保全", "证据保全", "保全申请书", "保全费缴纳", "保全费通知",
)
_ACTION = r"(?:查封|冻结|扣押|续封|续冻)"
_ASSET = re.compile(r"房产|房屋|房地|不动产|土地|住宅|商铺|产权|车辆|汽车|车牌|机动车|股权|股份|"
                    r"银行|账户|账号|卡号|存款|余额|证券|理财|支付宝|微信|债权|款项|应收|机器|设备|"
                    r"厂房|仓库|货物|名下|位于|坐落|财产[：:]|标的物[：:]")
_DATE = r"(?<!\d)\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?(?!\d)"
_RANGE = re.compile(rf"({_DATE})(?:起|开始)?(?:至|到|[-—~～－]+|\|)({_DATE})")
_ORDER = re.compile(r"裁定如下[：:]?|决定如下[：:]?")
_MEASURE = re.compile(rf"{_ACTION}(?!申请|裁定|清单|期限|时限|日期|时间|起始|开始|截止|到期|情况|结果|措施)")
_ROW = re.compile(r"^(?:[（(][一二三四五六七八九十百\d]{1,3}[）)]|[一二三四五六七八九十百\d]{1,3}\s*[、.．）)|])\s*")
_FOOTER = re.compile(r"如不服|如需|注意事项|申请续行|审判[员长]|特此告知|逾期(?:未|不)|期限届满前")


def _excluded(text):
    return any(word in text for word in PRESERVATION_EXCLUDE_TERMS)


def _named(text):
    compact = text.replace("、", "")
    return any(word in compact for word in PRESERVATION_DOCUMENT_TERMS)


def is_preservation_delivery(text: str, filename: str = "") -> bool:
    """Shared by the SMS list and detail. A generic ruling alone is insufficient."""
    body = compact_notice_text(text)
    order = _ORDER.split(body, maxsplit=1)
    operative = _FOOTER.split(order[-1], maxsplit=1)[0]
    first = operative[:180]
    if _excluded(compact_notice_text(filename)) or re.search(
        r"(?:解除|解封|解冻|驳回|不予|撤销|退回).{0,12}(?:保全|查封|冻结|扣押)", first
    ):
        return False
    if _excluded(first):
        # A negative result for one row does not invalidate the other measures.
        return bool((_named(body[:240]) or _named(filename)) and
                    any(_MEASURE.search(row) and _ASSET.search(row) for row in _groups(text)))
    if len(order) == 2:
        return bool(_MEASURE.search(first) and (_ASSET.search(operative) or "财产" in first))
    if _named(compact_notice_text(filename)) or _named(body[:240]):
        return True
    if re.search(rf"(?:请求|申请|拟){_ACTION}", first):
        return False
    return bool(_MEASURE.search(first) and _ASSET.search(operative)
                and re.search(rf"(?:已|予以|裁定){_ACTION}|{_ACTION}(?:期限|时限|日期)|{_RANGE.pattern}", operative))


def _read_delivery(path: Path, scan: bool) -> tuple[str, bool]:
    """Bound local reads. No URL resolution, receipts, external AI or cloud OCR."""
    suffix = path.suffix.lower()
    if path.stat().st_size > 30 * 1024 * 1024:
        raise ValueError("文书过大")
    if suffix == ".pdf":
        import fitz
        parts = []
        needs_scan = False
        with fitz.open(path) as doc:
            if len(doc) > 12:
                raise ValueError("文书超过识别页数")
            for page in doc:
                text, visual = profile_page(page)
                if visual:
                    needs_scan = True
                    if scan:
                        scale = min(3.5, 2400 / max(page.rect.width, page.rect.height))
                        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                        text = ocr_image_bytes(pix.tobytes("png")) or text
                parts.append(text)
        return "\n".join(parts), needs_scan
    if suffix == ".docx":
        with ZipFile(path) as archive:
            if sum(entry.file_size for entry in archive.infolist() if entry.filename.endswith(".xml")) > 16 * 1024 * 1024:
                raise ValueError("文书过大")
        return "\n".join(
            " | ".join(cell.replace("\n", " ") for cell in block.cells) if block.cells else block.text
            for block in read_docx_blocks(path) if block.location.startswith("第")
        ), False
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}:
        return ocr_image_bytes(path.read_bytes()) if scan else "", True
    if suffix in {".txt", ".text"}:
        return path.read_text(encoding="utf-8-sig"), False
    return "", False


def _groups(text):
    """Keep each numbered row and its own continuation lines together."""
    source = _ORDER.split(text, maxsplit=1)[-1]
    source = _FOOTER.split(source, maxsplit=1)[0]
    source = re.sub(r"([；;。])\s*", r"\1\n", source)
    current = ""
    table = False
    new_row = False
    for line in source.splitlines():
        line = line.strip(" ;；。")
        if _named(line):
            line = re.split(r"(?:清单|告知书|通知书|裁定书?)[》】]?[：:，,]?", line, maxsplit=1)[-1].strip()
        if "序号" in line or ("财产名称" in line and "|" in line and not re.search(r"\d", line)):
            table = True
            continue
        if not line:
            continue
        numbered = _ROW.match(line)
        if table and not numbered:
            numbered = re.match(r"^\d{1,3}(?:\s+|$)", line)
        if numbered:
            new_row = True
            line = line[numbered.end():].strip()
        if not line:
            continue
        if new_row or (table and "|" in line and _ASSET.search(line)) or (_MEASURE.search(line) and _ASSET.search(line)) or re.match(
            r"(?:被保全财产|保全财产|财产内容|财产名称|财产信息|标的物|查封财产|冻结财产)[：:]", line
        ):
            if current:
                yield current
            current = "" if _excluded(line) else line
            new_row = False
        elif current:
            current += " " + line
    if current:
        yield current


def _record(group, name, court):
    # Preserve boundaries between adjacent account/date or start/end columns.
    group = re.sub(rf"(?<=[\d日])\s+(?={_DATE})", "|", group)
    source = compact_notice_text(group).replace("／", "/").replace("．", ".")
    if not (_ASSET.search(source) or _MEASURE.search(source)) or _excluded(source):
        return None
    fields = re.split(rf"(?:{_ACTION}|保全)?(?:期限|时限|(?:起算|开始|起始|截止|到期|届满)(?:时间|日期|日))"
                      rf"|(?:自|从|至)?{_DATE}", group, maxsplit=1)
    asset = re.sub(r"\s*\|\s*", "，", fields[0].strip(" |，,：:"))
    if len(fields) == 2:
        for detail in re.findall(r"(?:实际(?:冻结|查封|扣押)|冻结金额|账户|账号|户名|卡号|车牌号)[^,，。；;|]{1,100}", fields[1]):
            asset += "，" + detail.strip()
    if not asset or asset in {"查封", "冻结", "扣押", "续封", "续冻"}:
        return None
    if re.search(r"查封[、，,]扣押[、，,]冻结", asset) and not re.search(
        r"账号|账户|车牌|房屋|房产|不动产|股权|银行", asset
    ):
        # A general order capping the amount is a reference, not an inventory row.
        return None
    row = parse_preservation_group_fields(asset, source.replace("时限", "期限"), {})
    # This adapter drafts only explicit dates. The shared editor may back-calculate
    # an anniversary where the delivered source states only a length and one date.
    dates = _RANGE.search(source)
    if dates:
        start, end = map(parse_preservation_date, dates.groups())
    else:
        start_label = re.search(rf"(?:自|从|起算|开始|起始|{_ACTION}|保全)(?:时间|日期|日)?[：:]?({_DATE})", source)
        end_label = re.search(rf"(?:至|截至|截止|终止|到期|届满)(?:时间|日期|日)?[：:]?({_DATE})", source)
        start = parse_preservation_date(start_label[1]) if start_label else ""
        end = parse_preservation_date(end_label[1]) if end_label else ""
    kind = row["preservation_type"]
    if kind == "财产保全" and len(set(re.findall(_ACTION, name))) == 1:
        kind = preservation_type_from_text(name)
    years = row["period_years"]
    return dict(preservation_type=kind, asset_content=asset[:3000], renewal_court=court,
                start_at=start, deadline_at=end if end >= start else "", period_years=years if years and years > 0 else None)


def _records(text, filename):
    clean = clean_notice_text(re.sub(r"https?://\S+", "", text).replace("｜", "|"))
    clean = "\n".join(_clean_spaced_chinese(line) for line in clean.splitlines())
    # Some PDFs place every digit as an independent glyph. Never join two
    # full numbers such as a bank account followed by the frozen amount.
    clean = re.sub(r"(?<!\d)(?:\d ){2,}\d(?!\d)", lambda m: m[0].replace(" ", ""), clean)
    clean = re.sub(r"(?<=\d) +(?=[年月日号元，。])", "", clean)
    clean = re.sub(r"(?<=[路街巷道弄])(\d) +(\d)(?=号)", r"\1\2", clean)
    clean = re.sub(r"^【[^】]{1,80}】", "", clean)
    original = re.search(rf"^(?:原保全法院[：:])?({COURT})(?=$|财产保全|查封|民事裁定)", clean[:300], re.M)
    court = original[1] if original else ""
    title = next((line for line in clean.splitlines()[:4] if _named(line)), "")
    return [row for group in _groups(clean) if (row := _record(group, title or filename, court))]


def _combine(candidates, warnings):
    """Pair orders with inventories by a unique shared docket, never by position."""
    records = []
    known = {}
    conflicts = set()
    for doc_id, (rows, numbers) in candidates.items():
        companions = [other for other, (items, refs) in candidates.items()
                      if not items and len(numbers) == 1 and numbers == refs]
        for row in rows:
            asset = re.sub(r"^(?:本院)?(?:已|予以)?", "", compact_notice_text(row["asset_content"]))
            key = (doc_id if len(numbers) != 1 else next(iter(numbers)), row["preservation_type"], asset)
            previous = known.get(key)
            if previous and doc_id not in previous["document_ids"]:
                previous["document_ids"].append(doc_id)
                for field in ("start_at", "deadline_at", "renewal_court", "period_years"):
                    if (key, field) in conflicts:
                        continue
                    if previous[field] and row[field] and previous[field] != row[field]:
                        previous[field] = ""
                        conflicts.add((key, field))
                        warnings.append("同一财产的文书记载不一致，请核对原件。")
                    elif not previous[field]:
                        previous[field] = row[field]
                continue
            row["document_ids"] = [doc_id, *companions]
            known[key] = row
            records.append(row)
    return records


def _docket_conflict(expected, actual):
    # A preservation execution number may differ from the civil case number.
    # Different numbers at the same stage require an explicit manual selection.
    for number in actual - expected:
        stage = re.search(r"(执保|财保|民初|民终|执恢|执|仲案字第)\d+号$", number)
        if stage and any(re.search(stage[1] + r"\d+号$", original) for original in expected):
            return True
    return False


def preservation_suggestion(message: dict, documents: list[dict], *, resolve_path=None, scan=False) -> dict:
    """Return reviewable, document-scoped drafts. Paths always come from the server."""
    sms = message.get("raw_body") or ""
    expected = set(extract_notice_case_numbers("\n".join([sms, *(message.get("case_numbers") or [])])))
    sms_detected = is_preservation_delivery(sms)
    detected = sms_detected
    candidates = {}
    warnings = []
    can_scan = False
    for index, doc in enumerate(documents):
        name = doc.get("original_filename") or doc.get("final_filename") or ""
        text = ""
        path = None
        if resolve_path and index < 8:
            try:
                path = resolve_path(doc)
                if path:
                    text, visual = _read_delivery(Path(path), scan)
                    can_scan |= visual
            except (HTTPException, OSError, ValueError, ImportError, RuntimeError, BadZipFile, ParseError, KeyError):
                warnings.append("部分文书未能读取，请打开原件核对。")
                path = None
        elif resolve_path and index == 8:
            warnings.append("仅识别前 8 份文书，请核对其余原件。")
        text = text[:64000]
        if is_preservation_delivery(text, name):
            detected = True
            numbers = set(extract_notice_case_numbers(text)) or set(extract_notice_case_numbers(name))
            if "案号与短信不一致" in (doc.get("last_error") or "") or _docket_conflict(expected, numbers):
                warnings.append("文书与短信案号不一致，已取消预选，请核对案件和原件。")
            elif path:
                candidates[int(doc["id"])] = (_records(text, name), numbers)
            else:
                warnings.append("保全文书尚不可用，请先下载或核对归档位置。")
    if not (detected or can_scan or (scan and warnings)):
        return {}
    records = _combine(candidates, warnings)
    if not records and sms_detected:
        for row in _records(sms, ""):
            row["document_ids"] = list(candidates) if len(candidates) == 1 else []
            records.append(row)
    if can_scan:
        warnings.append("扫描件识别结果请与原件核对。" if scan else "含扫描件，可在本机识别。")
    if detected:
        if not records or any(not record["deadline_at"] for record in records):
            warnings.append("请对照文书补全保全财产及截止日期。")
        if len(records) > 100:
            warnings.append("仅列出前 100 项，请核对其余财产。")
    return {"detected": detected, "can_scan": can_scan, "records": records[:100],
            "document_ids": list(candidates), "warning": "".join(dict.fromkeys(warnings))}

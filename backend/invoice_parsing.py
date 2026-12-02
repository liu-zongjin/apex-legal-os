"""Read invoice identifiers and amounts from local attachment data."""

from __future__ import annotations

import datetime as _datetime
import re
from pathlib import Path
from typing import Any, Dict
from urllib.parse import unquote


_XML_NS_PATTERN = re.compile(r"\{[^}]+\}(.+)")


def _xml_local(tag: str) -> str:
    match = _XML_NS_PATTERN.match(str(tag or ""))
    return match.group(1) if match else str(tag or "")


def _xml_text(root: Any, name: str) -> str:
    wanted = str(name or "").lower()
    for element in root.iter():
        if _xml_local(element.tag).lower() == wanted:
            return str(element.text or "").strip()
    return ""


def _clean_amount(value: str) -> str:
    from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
    if value is None or str(value).strip() == "":
        return ""
    text = str(value).replace("−", "-").replace("－", "-")
    cleaned = re.sub(r"[¥￥,\s]", "", text)
    match = re.search(r"[-+]?\d+(?:\.\d+)?", cleaned)
    if not match:
        return ""
    try:
        amount = Decimal(match.group(0))
        if cleaned.startswith("(") and cleaned.endswith(")"):
            amount = -abs(amount)
        return str(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return ""


def _capital_invoice_amount(value):
    """Decode the labelled RMB capital total when OCR loses the numeric total."""
    from decimal import Decimal
    match = re.fullmatch(r"(负?)([零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+)[元圆]([零壹贰叁肆伍陆柒捌玖角分整正]*)", value)
    if not match:
        return ""
    digits = {character: index for index, character in enumerate("零壹贰叁肆伍陆柒捌玖")}
    small = {"拾": 10, "佰": 100, "仟": 1000}
    total = section = number = 0
    for character in match.group(2):
        if character in digits:
            number = digits[character]
        elif character in small:
            section += (number or 1) * small[character]
            number = 0
        else:
            section += number
            if character == "万":
                total += section * 10000
            else:
                total = (total + section) * 100000000
            section = number = 0
    amount = Decimal(total + section + number)
    fraction = match.group(3)
    for unit, divisor in (("角", 10), ("分", 100)):
        part = re.search(r"([零壹贰叁肆伍陆柒捌玖])" + unit, fraction)
        if part:
            amount += Decimal(digits[part.group(1)]) / divisor
    if match.group(1):
        amount = -amount
    return f"{amount:.2f}"


def _clean_issue_time(value: str) -> str:
    if not value:
        return ""
    text = str(value).strip()
    match = re.search(r"(\d{4})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})(?:\s*日)?", text)
    if not match:
        match = re.search(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)", text)
    if not match:
        return ""
    try:
        date = _datetime.date(*(int(part) for part in match.groups()))
        return f"{date.year:04d}年{date.month:02d}月{date.day:02d}日"
    except ValueError:
        return ""


def _parse_xml_invoice_root(root: Any) -> Dict[str, str]:
    seller = (
        _xml_text(root, "SellerName")
        or _xml_text(root, "Seller")
        or _xml_text(root, "SellerEnterpriseName")
    )
    issue_time = (
        _xml_text(root, "IssueTime")
        or _xml_text(root, "InvoiceDate")
        or _xml_text(root, "IssueDate")
        or _xml_text(root, "RequestTime")
    )
    amount = (
        _xml_text(root, "TotalTax-includedAmount")
        or _xml_text(root, "TaxIncludedAmount")
        or _xml_text(root, "TotaltaxIncludedAmount")
        or _xml_text(root, "TotalTaxIncludedAmount")
        or _xml_text(root, "TotalAmount")
        or _xml_text(root, "TotalTaxAndFee")
        or _xml_text(root, "AmountInFiguers")
    )
    if not amount and _xml_text(root, "TotalAmWithoutTax"):
        from decimal import Decimal
        subtotal = _clean_amount(_xml_text(root, "TotalAmWithoutTax"))
        tax = _clean_amount(_xml_text(root, "TotalTaxAmount") or _xml_text(root, "TotalTaxAm") or "0")
        if subtotal and tax:
            amount = str(Decimal(subtotal) + Decimal(tax))
    amount = amount or _xml_text(root, "Amount")
    return {
        "issuer": seller[:120],
        "amount": _clean_amount(amount),
        "issue_time": _clean_issue_time(issue_time),
        "invoice_number": (_xml_text(root, "InvoiceNumber") or _xml_text(root, "InvoiceNo") or _xml_text(root, "Fphm")),
        "invoice_code": _xml_text(root, "InvoiceCode") or _xml_text(root, "Fpdm"),
    }


_PDF_SELLER_PATTERNS = (
    re.compile(r"销售方名称[:：]?\s*([^\n\r]{2,80})"),
    re.compile(r"名称[:：]\s*([^\n\r]{2,80})"),
)


_PDF_AMOUNT_PATTERNS = (
    re.compile(r"(?:价税合计|小写)[\s\S]{0,100}?((?:[-−－]\s*)?[¥￥]\s*[-−－]?[0-9,]+\.\d{2})"),
    re.compile(r"[（(]小写[)）]\s*((?:[-−－]\s*)?[¥￥]?\s*[-−－]?[0-9,]+\.\d{2})"),
    re.compile(r"((?:[-−－]\s*)?[¥￥]\s*[-−－]?[0-9,]+\.\d{2})"),
)


_PDF_DATE_PATTERNS = (
    re.compile(r"开票日期[:：]\s*(\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)"),
    re.compile(r"(\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)"),
)


_PDF_COMPANY_PATTERN = re.compile(
    r"([\u4e00-\u9fa5（）()·]{3,60}(?:公司|集团|店|工作室|事务所|中心|服务部|商行|经营部|餐厅|酒店|饭店|食府|学院|学校|医院|银行|支行|分公司|分店))"
)


_INVOICE_FILENAME_MARKERS = ("发票", "invoice", "receipt", "收据", "dzfp", "fp_")


def _invoice_number_from_text(text):
    match = re.search(r"(?:发\s*票\s*号\s*码|发\s*票\s*编\s*号|invoice\s*(?:number|no\.?))[\s:：#]*([0-9]{8,24})(?![0-9])", text, re.I)
    return match.group(1) if match else invoice_number_from_values(text)


def _invoice_code_from_text(text):
    match = re.search(r"发\s*票\s*代\s*码[\s:：]*([0-9]{10,12})(?![0-9])", text)
    return match.group(1) if match else ""


def invoice_number_from_values(*values: Any) -> str:
    for value in values:
        text = unquote(str(value or ""))
        match = re.search(r"(?<!\d)\d{20}(?!\d)", text)
        if match:
            return match.group(0)
    return ""


def _is_invoice_attachment_name(filename: str) -> bool:
    lowered = str(filename or "").lower()
    if any(marker.lower() in lowered for marker in _INVOICE_FILENAME_MARKERS):
        return True
    # 一些税务平台把附件直接命名为 20 位发票号码或“号码_日期”，
    # 文件名没有“发票/dzfp”字样，也应进入实际文件解析阶段。
    return bool(re.search(r"(?<!\d)\d{16,24}(?!\d)", lowered))


def _parse_pdf_invoice(path: Path) -> Dict[str, str]:
    try:
        import fitz
        document = fitz.open(str(path))
    except Exception:
        return {}
    text = ""
    try:
        for page in document:
            text += page.get_text("text") + "\n"
    finally:
        document.close()
    meta = _parse_invoice_text(text)
    # Scanned invoice PDFs have no usable text layer. OCR only likely invoices,
    # with a page bound so ordinary case bundles never trigger unbounded work.
    if not meta.get("amount") and _is_invoice_attachment_name(path.name):
        try:
            from .court_directory import _vision_ocr_image
            with fitz.open(str(path)) as document:
                if len(document) == 1:
                    ocr_text = "\n".join(_vision_ocr_image(page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")) for page in document)
                    recovered = _parse_invoice_text(ocr_text)
                    for key, value in recovered.items():
                        if value and not meta.get(key):
                            meta[key] = value
        except Exception:
            pass
    return meta


def _parse_invoice_text(text):
    text = text.replace("\u3000", " ")
    header = re.sub(r"\s+", "", text)[:160]
    if not re.search(r"发\s*票\s*(?:号\s*码|代\s*码)|价\s*税\s*合\s*计|tax\s+invoice|receipt", text, re.I) and not ("收据" in header and "合同" not in header):
        return {}
    issuer = ""
    # 数电票的 PDF 文本层经常把“名称：”标签和值分离到不同列，
    # 不能用跨行的 `\s*` 贪婪匹配，否则会把“下载次数：1”误当成开票人。
    companies = list(_PDF_COMPANY_PATTERN.finditer(text))
    if companies:
        # 文本层通常按购买方 → 销售方排列，最后一个企业名是销售方；
        # 对“销售方名称：xxx”仍优先取标签附近的值。
        seller_block = text.find("销售方信息")
        candidates = [
            match for match in companies
            if (seller_block < 0 or match.start() >= seller_block)
            and not re.search(r"开户银行|银行|支行", match.group(1))
        ]
        if candidates:
            issuer = candidates[-1].group(1)[:120]
        else:
            issuer = companies[-1].group(1)[:120]
    for pattern in _PDF_SELLER_PATTERNS:
        if issuer:
            break
        match = pattern.search(text)
        if match:
            candidate = re.sub(r"[\s:：]", "", match.group(1))
            if (
                candidate and candidate not in ("名称", "开票人", "下载次数1")
                and not re.fullmatch(r"下载次数\d+", candidate)
            ):
                issuer = candidate[:120]
                break
    amount = ""
    total_match = re.search(r"价税合计[\s\S]{0,260}", text)
    # PDF streams frequently place the printed total before subtotal/tax values.
    # A labelled capital total is independent of that drawing order.
    capital = re.search(r"负?[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+[元圆][零壹贰叁肆伍陆柒捌玖角分整正]*", text)
    if total_match and capital:
        amount = _capital_invoice_amount(capital.group(0))
    if not amount and total_match:
        # 文本层常按列顺序输出“金额、税额、价税合计”，所以“价税合计”
        # 后的最后一个货币值才是含税总额，不能取遇到的第一个金额。
        total_values = re.findall(r"((?:[-−－]\s*)?[¥￥]\s*[-−－]?[0-9,]+\.\d{2})", total_match.group(0))
        if total_values:
            amount = _clean_amount(total_values[-1])
    if not amount and total_match:
        values = re.findall(r"(?<![\d.])[-−－]?[0-9,]{1,16}\.\d{2}(?![\d.])", total_match.group(0))
        if values:
            amount = _clean_amount(values[-1])
    if not amount and total_match:
        capital = re.search(r"负?[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+[元圆][零壹贰叁肆伍陆柒捌玖角分整正]*", total_match.group(0))
        if capital:
            amount = _capital_invoice_amount(capital.group(0))
    for pattern in _PDF_AMOUNT_PATTERNS:
        if amount:
            break
        match = pattern.search(text)
        if match:
            amount = _clean_amount(match.group(1))
            if amount:
                break
    # 如果 PDF 文本层没有“年/月/日”分隔符，也接受税务平台常见的
    # YYYYMMDD 开票日期。
    issue_time = ""
    for pattern in _PDF_DATE_PATTERNS:
        match = pattern.search(text)
        if match:
            raw = re.sub(r"\s", "", match.group(1))
            issue_time = _clean_issue_time(raw)
            if issue_time:
                break
    return {"issuer": issuer, "amount": amount, "issue_time": issue_time, "invoice_number": _invoice_number_from_text(text), "invoice_code": _invoice_code_from_text(text)}


def _parse_csv_invoice(path: Path) -> Dict[str, str]:
    try:
        raw = path.read_bytes()
    except OSError:
        return {}
    text = ""
    for encoding in ("utf-8-sig", "gb18030", "utf-8"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return {}
    import csv
    import io
    try:
        table = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        table = []
    table = [row for row in table if any(cell.strip() for cell in row)]
    if len(table) >= 2 and len(table[0]) >= 3:
        headers = [re.sub(r"[\s（）()]", "", cell).lower() for cell in table[0]]
        def column(*aliases):
            return next((i for alias in aliases for i, name in enumerate(headers) if name.startswith(alias.lower())), None)
        amount_column = column("发票金额", "价税合计", "含税金额", "totalamount")
        issuer_column = column("销售方名称", "销方名称", "销售方", "开票人", "收款方", "sellername")
        date_column = column("开票时间", "开票日期", "发票日期", "invoicedate")
        number_column = column("发票号码", "invoicenumber")
        code_column = column("发票代码", "invoicecode")
        if amount_column is not None and number_column is not None:
            def cell(row, index):
                value = row[index].strip() if index is not None and index < len(row) else ""
                return value[2:-1].replace('""', '"') if value.startswith('="') and value.endswith('"') else value
            entries = [{"issuer": cell(row, issuer_column)[:120], "amount": _clean_amount(cell(row, amount_column)),
                        "issue_time": _clean_issue_time(cell(row, date_column)),
                        "invoice_number": cell(row, number_column), "invoice_code": cell(row, code_column)} for row in table[1:]]
            # This metadata contract describes one invoice per file, not a ledger total.
            unique = {(entry["invoice_code"], entry["invoice_number"], entry["amount"]): entry for entry in entries}
            return next(iter(unique.values())) if len(unique) == 1 else {}
    compact = re.sub(r"[ \t\u3000]+", "", text)
    issuer = ""
    issuer_match = re.search(
        r"(?:销售方|开票方|开票人|商户|供应商)[：:,，]?([^,，;；\r\n]{2,100})",
        compact,
        flags=re.IGNORECASE,
    )
    if issuer_match:
        issuer = issuer_match.group(1).strip(" \t\"'")[:120]
    amount = ""
    amount_matches = re.findall(
        r"(?:价税合计|含税金额|发票金额|总金额|合计金额|金额)[：:,，]?¥?\s*([-−－]?[0-9,]+(?:\.\d{1,2})?)",
        compact,
        flags=re.IGNORECASE,
    )
    if amount_matches:
        amount = _clean_amount(amount_matches[-1])
    issue_time = ""
    date_match = re.search(
        r"(?:开票日期|开票时间|发票日期|日期)[：:,，]?([^,，;；\r\n]{6,30})",
        compact,
        flags=re.IGNORECASE,
    )
    if date_match:
        issue_time = _clean_issue_time(date_match.group(1))
    if not issue_time:
        issue_match = re.search(r"\b\d{4}(?:[-/.]\d{1,2}){2}\b|\b\d{8}\b", compact)
        if issue_match:
            issue_time = _clean_issue_time(issue_match.group(0))
    return {"issuer": issuer, "amount": amount, "issue_time": issue_time, "invoice_number": _invoice_number_from_text(text), "invoice_code": _invoice_code_from_text(text)}

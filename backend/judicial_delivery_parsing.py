"""Parse delivery links and pages and identify downloaded judicial documents."""
from __future__ import annotations

import re
import urllib.parse
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Dict, List

from .judicial_sms_parsing import _norm, extract_case_numbers, extract_document_urls, normalize_case_no


GZAC_SEARCH_HOSTS = {"new.gzac.org", "new.gziac.cn"}


GZAC_API_ORIGIN = "https://new.gzac.org"


def _court_delivery_params(url: str) -> Dict[str, str]:
    """Return the public SMS-delivery parameters embedded in the SPA hash URL."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.hostname != "zxfw.court.gov.cn":
            return {}
        fragment_path, _, fragment_query = parsed.fragment.partition("?")
        if "/pagesAjkj/app/wssd/index" not in f"/{fragment_path.lstrip('/')}":
            return {}
        values = urllib.parse.parse_qs(fragment_query, keep_blank_values=True)
        result = {
            key: str((values.get(key) or [""])[0])
            for key in ("qdbh", "sdbh", "sdsin", "mm")
        }
        return result if result["qdbh"] and result["sdbh"] else {}
    except (TypeError, ValueError):
        return {}


def _is_court_platform_homepage(url: str) -> bool:
    """The optional login/homepage URL in court SMS messages is not a document."""
    try:
        parsed = urllib.parse.urlparse(url)
        return (
            parsed.hostname == "zxfw.court.gov.cn"
            and parsed.path.rstrip("/") in {"", "/zxfw"}
            and not _court_delivery_params(url)
        )
    except (TypeError, ValueError):
        return False


def _is_court_payment_page(url: str) -> bool:
    """Court fee payment pages are actionable links, not delivery documents."""
    try:
        parsed = urllib.parse.urlparse(url)
        return parsed.hostname == "my.e-court.gov.cn" and parsed.path.rstrip("/").lower() == "/pay/paydetail"
    except (TypeError, ValueError):
        return False


def _is_gzac_search_url(url: str) -> bool:
    """Whether ``url`` is Guangzhou Arbitration Commission's SMS lookup page."""
    try:
        parsed = urllib.parse.urlparse(url)
        return (
            parsed.scheme in {"http", "https"}
            and (parsed.hostname or "").lower().rstrip(".") in GZAC_SEARCH_HOSTS
            and parsed.path.rstrip("/") == "/search"
        )
    except (TypeError, ValueError):
        return False


def _gzac_delivery_params(text: str) -> Dict[str, str]:
    """Extract the three public lookup credentials from a GZAC SMS.

    GZAC SMS messages do not contain a document URL.  Their public ``/search``
    page verifies the case year, serial number and six-character lookup code,
    then exposes the delivery attachments.  Keep this intentionally strict so
    unrelated messages containing a short alphanumeric token never become a
    download task.
    """
    message = text or ""
    urls = extract_document_urls(message)
    search_url = next((url for url in urls if _is_gzac_search_url(url)), "")
    if "广州仲裁委员会" not in message and not search_url:
        return {}
    case_match = re.search(
        r"[（(]\s*(20\d{2})\s*[）)]\s*穗仲案字第?\s*(\d{1,6})\s*号",
        message,
        flags=re.I,
    )
    code_match = re.search(
        r"(?:联系方式\s*(?:查询)?码|联系(?:方式)?查询码|查询码)\s*(?:为|是|[:：])?\s*([A-Za-z0-9]{4,6})(?![A-Za-z0-9])",
        message,
        flags=re.I,
    )
    if not case_match or not code_match:
        return {}
    return {
        "case_year": case_match.group(1),
        "case_no": case_match.group(2),
        "query_code": code_match.group(1).lower(),
        "source_url": search_url or f"{GZAC_API_ORIGIN}/search/",
    }


def _gzac_sms_ref_id(url: str) -> str:
    """Return the optional delivery reference embedded in a GZAC SMS link."""
    try:
        values = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        return _norm((values.get("mc") or [""])[0])[:160]
    except (TypeError, ValueError):
        return ""


def _gzac_sms_search_id(url: str) -> str:
    """Return the ``s`` delivery id embedded in a GZAC SMS link.

    The portal's own result page passes this value as ``deliveryId`` when it
    loads the delivery materials, so the backend must use the same value.
    """
    try:
        values = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        return _norm((values.get("s") or [""])[0])[:80]
    except (TypeError, ValueError):
        return ""


def _gdems_delivery_id(url: str) -> str:
    """Return the opaque id from a Guangdong EMS electronic-delivery URL."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.netloc.lower() != "sd.gdems.com":
            return ""
        match = re.fullmatch(r"/v3/dzsd/([A-Za-z0-9_-]{4,80})/?", parsed.path)
        return match.group(1) if match else ""
    except (TypeError, ValueError):
        return ""


def _is_gdems_identity_page(html: str) -> bool:
    return "/v3/static/wssd/verify.js" in html


def _html_download_candidates(html: str, base_url: str) -> List[str]:
    """Extract likely document/download URLs from an authenticated delivery page."""
    values: List[str] = []
    patterns = (
        r"(?:href|src|data-url|data-href|action)\s*=\s*['\"]([^'\"]+)['\"]",
        r"['\"]((?:https?:)?//[^'\"\s<>]+)['\"]",
        r"['\"](/[^'\"\s<>]+)['\"]",
    )
    for pattern in patterns:
        values.extend(re.findall(pattern, html or "", flags=re.I))
    blocked_suffixes = (".js", ".css", ".woff", ".woff2", ".ttf", ".svg", ".ico")
    candidates: List[tuple[int, str]] = []
    for raw in values:
        value = raw.replace("&amp;", "&").strip()
        if not value or value.startswith(("javascript:", "data:", "#")):
            continue
        url = urllib.parse.urljoin(base_url, value)
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            continue
        lowered = f"{parsed.path}?{parsed.query}".lower()
        if lowered.endswith(blocked_suffixes) or any(
            marker in lowered for marker in ("validatecodeservlet", "/static/", "getcode", "validatecode")
        ):
            continue
        score = 0
        if re.search(r"\.(?:pdf|docx?|jpe?g|png|tiff?)(?:$|[?#])", lowered):
            score += 5
        if any(marker in lowered for marker in ("download", "file", "wj", "cl", "preview", "view")):
            score += 3
        if score and url not in {item[1] for item in candidates}:
            candidates.append((score, url))
    return [url for _, url in sorted(candidates, key=lambda item: -item[0])[:100]]


def _gdems_document_manifest(html: str, base_url: str) -> List[Dict[str, str]]:
    """Parse document ids and names from the verified Guangdong EMS page.

    The page does not expose ordinary links. Its ``downloadWs`` JavaScript
    combines the SMS link id, a per-delivery token, and each document id.
    """
    function_match = re.search(
        r"function\s+downloadWs\s*\([^)]*\)\s*\{(.*?)\n\s*\}",
        html or "",
        flags=re.I | re.S,
    )
    if not function_match:
        return []
    string_parts = re.findall(r"['\"]([^'\"]+)['\"]", function_match.group(1))
    prefix_text = "".join(string_parts)
    prefix_match = re.search(r"(/v3/dzsd/d/[^\s]+/)", prefix_text)
    if not prefix_match:
        return []
    prefix = urllib.parse.urljoin(base_url, prefix_match.group(1))
    entries = re.findall(
        r"onclick\s*=\s*['\"]downloadWs\(['\"]([^'\"]+)['\"]\)['\"][^>]*>"
        r"(.*?)</div>",
        html or "",
        flags=re.I | re.S,
    )
    result: List[Dict[str, str]] = []
    for index, (document_id, block) in enumerate(entries[:100]):
        label_match = re.search(r"<label[^>]*>(.*?)</label>", block, flags=re.I | re.S)
        label = re.sub(r"<[^>]+>", " ", label_match.group(1) if label_match else "")
        label = re.sub(r"\s+", " ", label).strip()
        label = re.sub(r"\s+\.(pdf|docx?|jpe?g|png|tiff?)$", r".\1", label, flags=re.I)
        filename = re.sub(r'[<>:"/\\|?*]', "_", label).strip(" ._")
        if not filename:
            filename = f"法院文书-{index + 1}.pdf"
        result.append({
            "key": document_id,
            "url": urllib.parse.urljoin(prefix, document_id),
            "filename": filename,
        })
    return result


def _valid_document(content: bytes, filename: str, content_type: str = "") -> tuple[bool, str]:
    suffix = Path(filename).suffix.lower()
    if content.startswith(b"%PDF-"):
        return True, ".pdf"
    if content.startswith(b"PK"):
        try:
            from io import BytesIO
            with zipfile.ZipFile(BytesIO(content)) as archive:
                if "word/document.xml" in archive.namelist():
                    return True, ".docx"
        except zipfile.BadZipFile:
            pass
    if "text/html" in (content_type or "").lower() or content.lstrip().lower().startswith(
        (b"<!doctype html", b"<html")
    ):
        # HTML is not itself a document. Distinguish an SMS recipient check
        # from an account login so public electronic-delivery links are not
        # incorrectly reported as requiring a court-platform account.
        html = content[:512_000].decode("utf-8", errors="ignore").lower()
        if (
            "validatecode" in html
            and ("getcode" in html or "短信验证码" in html)
            and ("手机号" in html or "手机号码" in html)
        ):
            return False, "verification"
        if any(marker in html for marker in ("登录", "login", "sign in", "账号", "密码")):
            return False, "login"
        return False, "interaction"
    if suffix in {".jpg", ".jpeg", ".png", ".tif", ".tiff"}:
        return True, suffix
    return False, ""


def _document_case_numbers(content: bytes, suffix: str) -> List[str]:
    """Best-effort text extraction used only to stop conflicting auto-archives."""
    try:
        from io import BytesIO
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                from PyPDF2 import PdfReader
            text = "\n".join((page.extract_text() or "") for page in PdfReader(BytesIO(content)).pages[:8])
        elif suffix == ".docx":
            from docx import Document
            document = Document(BytesIO(content))
            text = "\n".join(
                [paragraph.text for paragraph in document.paragraphs]
                + [cell.text for table in document.tables for row in table.rows for cell in row.cells]
            )
        else:
            return []
        return extract_case_numbers(text)
    except Exception:
        return []


def _infer_document_type(content: bytes, suffix: str, original: str = "") -> str:
    candidates = (
        "民事判决书", "刑事判决书", "行政判决书", "判决书", "民事裁定书", "刑事裁定书",
        "行政裁定书", "裁定书", "民事调解书", "调解书", "开庭传票", "传票",
        "应诉通知书", "举证通知书", "受理案件通知书", "执行通知书", "送达回证", "通知书",
    )
    original_stem = Path(original).stem
    for name in candidates:
        if name in original_stem:
            return name
    try:
        from io import BytesIO
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                from PyPDF2 import PdfReader
            text = "\n".join((page.extract_text() or "") for page in PdfReader(BytesIO(content)).pages[:3])
        elif suffix == ".docx":
            from docx import Document
            document = Document(BytesIO(content))
            text = "\n".join(paragraph.text for paragraph in document.paragraphs[:80])
        else:
            text = ""
        for name in candidates:
            if name in text:
                return name
    except Exception:
        pass
    return ""


def document_opening_text(content: bytes, suffix: str) -> str:
    """Read the first text page when the delivered document has one."""
    try:
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                from PyPDF2 import PdfReader
            return (PdfReader(BytesIO(content)).pages[0].extract_text() or "")[:3500]
        if suffix == ".docx":
            from docx import Document
            return "\n".join(p.text for p in Document(BytesIO(content)).paragraphs[:25])[:3500]
    except Exception:
        # Scanned and damaged inputs may have no readable text or trigger reader-specific exceptions.
        pass
    return ""


def dismissal_appeal_number(opening_text: str, content: bytes, suffix: str) -> str:
    """Require the ruling's own docket, operative dismissal and ten-day appeal notice."""
    heading = re.search(r"民事裁定书([（(]\d{4}[）)][\u4e00-\u9fff]{1,3}\d*民初\d+号)",
                        re.sub(r"\s+", "", opening_text)[:300])
    if not heading:
        return ""
    try:
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                from PyPDF2 import PdfReader
            pages = PdfReader(BytesIO(content)).pages
            text = "".join(page.extract_text() or "" for page in pages[-3:])
        elif suffix == ".docx":
            from docx import Document
            text = "".join(p.text for p in Document(BytesIO(content)).paragraphs[-60:])
        else:
            return ""
    except Exception:
        # A damaged text layer must not prevent archival or imply an appeal right.
        return ""
    _, marker, order = re.sub(r"\s+", "", text).rpartition("裁定如下")
    if not marker or not re.match(r"[：:]?(?:一、)?驳回[^。；]{0,500}起诉", order):
        return ""
    if not re.search(r"如不服本裁定[^。；]{0,60}送达之日起(?:十|10)日内[^。；]{0,160}上诉", order):
        return ""
    return normalize_case_no(heading[1])


def judgment_stage(opening_text: str, filename: str, notice_numbers: List[str]) -> tuple[str, str]:
    """Recognize a civil or administrative judgment and its own case number."""
    number_pattern = re.compile(r"^（\d{4}）[\u4e00-\u9fff]{1,3}\d*(民初|行初|民终|行终)\d+号$")
    title_pattern = r"(?P<kind>民事|行政)?判决书"
    heading_and_number = re.search(
        rf"(民事|行政)判决书([（(]\d{{4}}[）)][\u4e00-\u9fff]{{1,3}}\d*(?:民初|行初|民终|行终)\d+号)",
        re.sub(r"\s+", "", opening_text)[:300],
    )
    if heading_and_number:
        numbers = [normalize_case_no(heading_and_number[2])]
        kind = heading_and_number[1]
    else:
        stem = re.sub(r"\s+", "", Path(filename).stem)
        filename_title = re.search(title_pattern, stem)
        if not filename_title or re.search(r"裁定书|通知书|上诉状|送达回证|质证|证据|法律意见|判决书的|判决书说明|刑事|仲裁", stem):
            return "", ""
        kind = filename_title["kind"] or ""
        numbers = extract_case_numbers(stem) or notice_numbers
    stages = {
        (match[1], number) for value in numbers
        if (number := normalize_case_no(value)) and (match := number_pattern.fullmatch(number))
        and (not kind or match[1][0] == kind[0])
    }
    if len(stages) != 1:
        return "", ""
    case_stage, case_no = stages.pop()
    return ("first" if case_stage.endswith("初") else "second"), case_no

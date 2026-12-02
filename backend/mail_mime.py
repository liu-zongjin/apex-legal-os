"""Decode MIME headers, bodies and attachment metadata for the mailbox."""
from __future__ import annotations

import datetime as _datetime
import email.message
import re
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional


def _decode_text(value: Optional[str]) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return str(value)


def _raw_header(raw: bytes, name: str) -> bytes:
    """读取原始头部，修复部分企业邮箱把 UTF-8 直接写进头部造成的替换乱码。"""
    if not raw:
        return b""
    header_block = raw.split(b"\r\n\r\n", 1)[0].split(b"\n\n", 1)[0]
    pattern = re.compile(rb"(?:^|\n)" + re.escape(name.encode("ascii")) + rb"[ \t]*:[ \t]*(.*(?:\n[ \t].*)*)", re.I)
    match = pattern.search(header_block)
    return match.group(1).replace(b"\r\n", b" ").replace(b"\n", b" ").strip() if match else b""


def _decode_header(raw_value: bytes, fallback: Optional[str] = None) -> str:
    """先使用 RFC 2047，再兼容未编码的 UTF-8/GBK 邮件头。"""
    if raw_value:
        try:
            ascii_value = raw_value.decode("ascii")
            decoded = _decode_text(ascii_value)
            if decoded and "�" not in decoded:
                return decoded
        except UnicodeDecodeError:
            pass
        for charset in ("utf-8", "gb18030", "gbk", "big5", "latin-1"):
            try:
                return raw_value.decode(charset)
            except UnicodeDecodeError:
                continue
    return _decode_text(fallback)


def _message_header(message: email.message.Message, raw: bytes, name: str) -> str:
    return _decode_header(_raw_header(raw, name), message.get(name))


def _parse_date(value: Optional[str]) -> str:
    if not value:
        return ""
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(_datetime.datetime.now().astimezone().tzinfo)
        return parsed.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(value)


def _message_date(message: email.message.Message) -> str:
    """优先取 Date 头，缺失时回退到 Received 头中的时间（QQ 邮箱不发 Date 头）。"""
    date = _parse_date(message.get("Date"))
    if date:
        return date
    received = message.get_all("Received") or []
    for item in received:
        match = re.search(
            r"\b\w{3}, \d{1,2} \w{3} \d{4} \d{2}:\d{2}:\d{2} [+-]\d{4}",
            str(item),
        )
        if match:
            date = _parse_date(match.group(0))
            if date:
                return date
    return ""


def _body_text(message: email.message.Message) -> str:
    plain_parts: List[str] = []
    html_parts: List[str] = []
    for part in message.walk():
        content_type = part.get_content_type()
        disposition = str(part.get("Content-Disposition") or "")
        if "attachment" in disposition:
            continue
        if content_type == "text/plain":
            payload = part.get_payload(decode=True)
            if payload:
                plain_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
        elif content_type == "text/html":
            payload = part.get_payload(decode=True)
            if payload:
                html_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
    if plain_parts:
        return "\n".join(plain_parts)
    if html_parts:
        html = "\n".join(html_parts)
        # 去除样式与脚本块，避免 CSS/JS 源码混入正文。
        html = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.IGNORECASE | re.DOTALL)
        html = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.IGNORECASE | re.DOTALL)
        html = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)
        html = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
        html = re.sub(r"</p>", "\n", html, flags=re.IGNORECASE)
        html = re.sub(r"<div[^>]*>", "\n", html, flags=re.IGNORECASE)
        html = re.sub(r"</tr>", "\n", html, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", "", html)
        text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<") \
            .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'")
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()
    return ""


def _body_html(message: email.message.Message) -> str:
    """返回可在隔离 iframe 中显示的邮件 HTML。

    邮件正文不能直接插入 APEX 页面：邮件自带的 CSS 会污染界面，且 HTML
    邮件可能含有脚本或伪装链接。这里保留排版所需的表格、样式和图片，同时
    清除可执行/可导航的危险内容；前端再以无脚本的 sandbox iframe 呈现。
    """
    html_parts: List[str] = []
    for part in message.walk():
        if part.get_content_type() != "text/html":
            continue
        if "attachment" in str(part.get("Content-Disposition") or "").lower():
            continue
        payload = part.get_payload(decode=True)
        if payload:
            html_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
    if not html_parts:
        return ""

    from bs4 import BeautifulSoup

    soup = BeautifulSoup("\n".join(html_parts), "html.parser")
    # 邮件中的脚本、嵌入页、表单和 base 标签都不属于正文视觉呈现，且会带来
    # 执行、跳转或相对链接劫持风险。
    for tag in soup.find_all(["script", "iframe", "object", "embed", "form", "base"]):
        tag.decompose()
    for tag in soup.find_all("meta"):
        if tag.get("http-equiv"):
            tag.decompose()
    for tag in soup.find_all(True):
        for attr, value in list(tag.attrs.items()):
            name = str(attr).lower()
            text = " ".join(value) if isinstance(value, list) else str(value)
            scheme = text.strip().lower()
            if name.startswith("on") or name in {"srcdoc", "formaction"}:
                del tag.attrs[attr]
            elif name in {"href", "src", "xlink:href"} and scheme.startswith(
                ("javascript:", "vbscript:", "data:text/html")
            ):
                del tag.attrs[attr]
        if tag.name == "a" and tag.get("href"):
            tag["target"] = "_blank"
            tag["rel"] = "noopener noreferrer"
    return str(soup)


def _attachments(message: email.message.Message) -> List[Dict[str, Any]]:
    result = []
    for part_index, part in enumerate(message.walk()):
        if part.get_content_maintype() == "multipart":
            continue
        filename = part.get_filename()
        if not filename:
            continue
        filename = _decode_text(filename).strip()
        if not filename:
            continue
        result.append({
            "id": str(part_index),
            "filename": filename,
            "size": len(part.get_payload(decode=True) or b""),
            "content_type": part.get_content_type(),
        })
    return result


def _summary_from_message(uid: str, message: email.message.Message, read: bool, raw: bytes = b"") -> Dict[str, Any]:
    attachments = _attachments(message)
    return {
        "uid": uid,
        "date": _message_date(message),
        "from": _message_header(message, raw, "From"),
        "to": _message_header(message, raw, "To"),
        "subject": _message_header(message, raw, "Subject") or "（无主题）",
        "attachments": [item["filename"] for item in attachments],
        "attachment_count": len(attachments),
        "read": read,
    }


def _invoice_part_filename(part, index):
    filename = _decode_text(part.get_filename()).strip()
    if filename:
        return filename
    extension = {"application/pdf": ".pdf", "application/ofd": ".ofd", "application/xml": ".xml",
                 "text/xml": ".xml", "image/jpeg": ".jpeg", "image/png": ".png"}.get(part.get_content_type())
    if extension and (part.get_content_disposition() == "attachment" or extension in {".pdf", ".ofd", ".xml"}):
        return f"附件_{index}{extension}"
    return ""

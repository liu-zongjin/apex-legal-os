"""Decode MIME headers, bodies and attachment metadata for the mailbox."""
from __future__ import annotations

import base64
import codecs
import datetime as _datetime
import email.message
import html as _html
import re
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlsplit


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


def _decode_body_part(part: email.message.Message) -> str:
    payload = part.get_payload(decode=True)
    if not payload:
        return ""
    for signatures, encoding in (
        ((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE), "utf-32"),
        ((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE), "utf-16"),
        ((codecs.BOM_UTF8,), "utf-8-sig"),
    ):
        if payload.startswith(signatures):
            return payload.decode(encoding, errors="replace")
    declared = part.get_content_charset()
    if declared:
        try:
            return payload.decode(declared)
        except (LookupError, UnicodeError):
            pass
    if part.get_content_type() == "text/html":
        from bs4.dammit import EncodingDetector

        declared = EncodingDetector.find_declared_encoding(payload, is_html=True)
        if declared:
            try:
                return payload.decode(declared)
            except (LookupError, UnicodeError):
                pass
    for encoding in ("utf-8", "gb18030", "windows-1252"):
        try:
            return payload.decode(encoding)
        except UnicodeError:
            continue
    return payload.decode("utf-8", errors="replace")


def _content_id(value: Optional[str]) -> str:
    return str(value or "").strip().strip("<>")


_BodyPart = Tuple[str, str, Optional[email.message.Message]]


def _body_parts(
    message: email.message.Message, preferred_type: str,
    resource_group: Optional[email.message.Message] = None,
) -> List[_BodyPart]:
    if message.get_content_disposition() == "attachment":
        return []
    kind = message.get_content_type()
    if kind in {"text/plain", "text/html"}:
        text = _decode_body_part(message)
        return [(kind, text, resource_group)] if text.strip() else []
    if message.get_content_maintype() != "multipart" or not message.is_multipart():
        return []
    children = message.get_payload()
    if not children:
        return []
    if kind == "multipart/related":
        start = _content_id(message.get_param("start"))
        root = next(
            (child for child in children if start and _content_id(child.get("Content-ID")) == start),
            children[0],
        )
        return _body_parts(root, preferred_type, message)
    if kind == "multipart/alternative":
        fallback = []
        for child in reversed(children):
            matches = _body_parts(child, preferred_type, resource_group)
            if any(kind == preferred_type for kind, _, _ in matches):
                return matches
            if not fallback:
                fallback = matches
        return fallback
    return [match for child in children if not child.get_filename()
            for match in _body_parts(child, preferred_type, resource_group or message)]


def _html_text(html: str) -> str:
    html = re.sub(r"<(style|script)\b[^>]*>.*?</\1>", "", html, flags=re.IGNORECASE | re.DOTALL)
    html = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)
    html = re.sub(r"<br\s*/?>|</(?:p|tr)>|<div[^>]*>", "\n", html, flags=re.IGNORECASE)
    text = _html.unescape(re.sub(r"<[^>]+>", "", html)).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _body_text(message: email.message.Message) -> str:
    return "\n".join(
        text if kind == "text/plain" else _html_text(text)
        for kind, text, _ in _body_parts(message, "text/plain")
    )


_INLINE_IMAGE_TYPES = {"image/avif", "image/bmp", "image/gif", "image/jpeg", "image/png", "image/webp"}
_INLINE_IMAGE_HTML_LIMIT = 2 * 1024 * 1024


def _inline_image_parts(message: email.message.Message):
    if message.get_content_maintype() == "multipart" and message.is_multipart():
        for child in message.get_payload():
            if child.get_content_disposition() != "attachment" or child.get_content_type() in _INLINE_IMAGE_TYPES:
                yield from _inline_image_parts(child)
    elif message.get_content_type() in _INLINE_IMAGE_TYPES:
        cid = _content_id(message.get("Content-ID"))
        if cid:
            yield cid, message


def _embed_inline_images(soup, resource_group, budget: int) -> int:
    images = [img for img in soup.find_all("img", src=True) if img["src"].strip().lower().startswith("cid:")]
    parts = dict(_inline_image_parts(resource_group)) if images and resource_group is not None else {}
    sources = {}
    for img in images:
        cid = _content_id(unquote(img["src"].strip()[4:]))
        if cid not in sources:
            part = parts.get(cid)
            payload = part.get_payload(decode=True) if part is not None else None
            # Base64 grows to four characters for every three bytes of image data.
            sources[cid] = (f"data:{part.get_content_type()};base64," + base64.b64encode(payload).decode("ascii")
                            if payload and 4 * ((len(payload) + 2) // 3) < budget else "")
        source = sources[cid]
        if source and len(source) <= budget:
            img["src"] = source
            img.attrs.pop("srcset", None)
            budget -= len(source)
        else:
            alt = img.get("alt", "").strip()
            if alt:
                img.replace_with(alt)
            else:
                img.decompose()
    return budget


def _replace_netease_cloud_icons(soup) -> None:
    for image in soup.select(".netease-cloudattach img[src]"):
        try:
            source = urlsplit(image["src"])
        except ValueError:
            continue
        if source.scheme not in {"http", "https"} or source.netloc.lower() != "mimg.127.net":
            continue
        if not source.path.startswith("/hxm/dashi/client/pc/icon/"):
            continue
        anchor = image.find_parent("a", href=True)
        if anchor is not None and not anchor.get_text(strip=True) and not anchor.get("aria-label"):
            anchor["aria-label"] = "下载云附件"
        image.replace_with(soup.new_tag("span", attrs={"class": "stella-mail-file-icon", "aria-hidden": "true"}))


def _body_html(message: email.message.Message) -> str:
    """返回可在隔离 iframe 中显示的邮件 HTML。

    邮件正文不能直接插入 APEX 页面：邮件自带的 CSS 会污染界面，且 HTML
    邮件可能含有脚本或伪装链接。这里保留排版所需的表格、样式和图片，同时
    清除可执行/可导航的危险内容；前端再以无脚本的 sandbox iframe 呈现。
    """
    parts = _body_parts(message, "text/html")
    if not any(kind == "text/html" for kind, _, _ in parts):
        return ""

    from bs4 import BeautifulSoup

    has_html = False
    fragments = []
    image_budget = _INLINE_IMAGE_HTML_LIMIT
    for kind, html, resource_group in parts:
        if kind == "text/plain":
            fragments.append(f'<div style="white-space:pre-wrap">{_html.escape(html)}</div>')
            continue
        soup = BeautifulSoup(html, "html.parser")
        # 清除可能执行、跳转或劫持相对链接的内容，再补回 MIME 内嵌图片。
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
        image_budget = _embed_inline_images(soup, resource_group, image_budget)
        _replace_netease_cloud_icons(soup)
        body = soup.body if soup.body is not None else soup
        media = body.find(["img", "table", "svg", "hr"]) or body.find(class_="stella-mail-file-icon")
        if body.get_text(strip=True) or media:
            fragments.append(str(soup))
            has_html = True
    return "\n".join(fragments) if has_html else ""


def _attachment_parts(message: email.message.Message):
    """Use the original MIME walk index even for nested or identically named files."""
    for part_index, part in enumerate(message.walk()):
        if part.get_content_maintype() == "multipart":
            continue
        filename = _decode_text(part.get_filename()).strip()
        if filename:
            yield str(part_index), filename, part


def _attachments(message: email.message.Message, *, on_attachment=None) -> List[Dict[str, Any]]:
    result = []
    for part_id, filename, part in _attachment_parts(message):
        payload = part.get_payload(decode=True) or b""
        if on_attachment is not None:
            on_attachment(part_id, filename, payload)
        result.append({
            "id": part_id,
            "filename": filename,
            "size": len(payload),
            "content_type": part.get_content_type(),
        })
        del payload  # Release uncached bytes before decoding another large attachment.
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

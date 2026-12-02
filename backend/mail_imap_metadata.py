"""Read lightweight IMAP header and BODYSTRUCTURE metadata."""
from __future__ import annotations

import email
import imaplib
import json
import re
import time as _time
from pathlib import Path
from typing import Dict, List
from urllib.parse import unquote

from .mail_mime import _decode_text, _message_date


def _extract_attachment_names_text(text: str) -> List[str]:
    candidates = []
    # RFC2231 连续编码：filename* {N} utf-8''名字.pdf
    candidates += re.findall(r'"filename\*"\s*\{\d+\}\s*([^\s"()]+)', text, flags=re.IGNORECASE)
    # 普通编码：("name"|"filename") {N} =?charset?B/Q?...?= （QQ 邮箱跨元素 RFC2047 编码）
    candidates += re.findall(
        r'"(?:name|filename)"\s*\{\d+\}\s*((?:=\?[^?\s]+\?[BQbq]\?[^?]*\?=\s*)+)',
        text,
        flags=re.IGNORECASE,
    )
    # 普通引号包裹：("name"|"filename") "名字.pdf"
    candidates += re.findall(r'"(?:name|filename)\*?"\s+"([^"]+)"', text, flags=re.IGNORECASE)
    # RFC2231 may split percent-encoded names across numbered parameters.
    segments = re.findall(r'"(?:name|filename)\*(\d+)\*?"\s+(?:"([^"\r\n]*)"|\{\d+\}\s*([^\s()]+))', text, re.I)
    joined = ""
    for index, quoted, literal in segments:
        if index == "0" and joined:
            candidates.append(joined)
            joined = ""
        joined += quoted or literal
    if joined:
        candidates.append(joined)
    names = []
    for value in candidates:
        charset = "utf-8"
        if "''" in value:
            prefix, value = value.split("''", 1)
            charset = prefix or charset
        try:
            decoded = _decode_text(unquote(value, encoding=charset))
        except LookupError:
            decoded = _decode_text(unquote(value))
        if decoded and decoded not in names:
            names.append(decoded)
    return names


def _mail_attachment_names(client: imaplib.IMAP4_SSL, uid: str) -> List[str]:
    """用 BODYSTRUCTURE 轻量获取单封邮件附件文件名。"""
    try:
        status, data = client.uid("fetch", uid, "(BODYSTRUCTURE)")
    except imaplib.IMAP4.error:
        return []
    if status != "OK" or not data:
        return []
    text = ""
    for item in data:
        if isinstance(item, tuple):
            for sub in item:
                if isinstance(sub, bytes):
                    text += sub.decode("utf-8", errors="replace")
        elif isinstance(item, bytes):
            text += item.decode("utf-8", errors="replace")
    return _extract_attachment_names_text(text)


def _bodystructure_records(data):
    """Reassemble imaplib's split literal tuples and trailing response fragments."""
    records, current = [], ""
    for item in data or []:
        if isinstance(item, tuple):
            head = item[0].decode("utf-8", errors="replace") if item[0] else ""
            literal = item[1].decode("utf-8", errors="replace") if item[1] else ""
            # Replace the literal size marker with a quoted value so all parameter
            # variants go through the same filename decoder.
            fragment = re.sub(r"\{\d+\}$", lambda _: '"' + literal.replace('"', '') + '"', head)
        elif isinstance(item, bytes):
            fragment = item.decode("utf-8", errors="replace")
        else:
            continue
        if re.match(r"^\d+\s+\(", fragment) and current:
            records.append(current)
            current = ""
        current += fragment
    if current:
        records.append(current)
    return records


def _invoice_bodystructure_parts(text):
    """Read MIME section paths and encoded byte counts from IMAP BODYSTRUCTURE."""
    match = re.search(r"\bBODYSTRUCTURE\s+(\()", text, re.I)
    if not match:
        return []
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()]+', text[match.start(1):])
    position = 0

    def read(depth=0):
        nonlocal position
        if depth > 30 or position >= len(tokens):
            raise ValueError("invalid MIME tree")
        token = tokens[position]; position += 1
        if token == "(":
            items = []
            while position < len(tokens) and tokens[position] != ")":
                items.append(read(depth + 1))
            if position >= len(tokens):
                raise ValueError("unterminated MIME tree")
            position += 1
            return items
        if token.startswith('"'):
            return re.sub(r'\\(.)', r'\1', token[1:-1])
        return None if token.upper() == "NIL" else token

    def render(value):
        if isinstance(value, list):
            return "(" + " ".join(render(item) for item in value) + ")"
        return json.dumps(value, ensure_ascii=False) if value is not None else "NIL"

    parts = []
    def walk(node, section=""):
        if not isinstance(node, list) or not node:
            raise ValueError("invalid MIME node")
        if isinstance(node[0], list):
            for index, child in enumerate(node):
                if not isinstance(child, list):
                    break
                walk(child, (section + "." if section else "") + str(index + 1))
            return
        if len(node) < 7 or str(node[0]).lower() == "message":
            raise ValueError("unsupported MIME node")
        names = _extract_attachment_names_text(render(node))
        mime = str(node[0]).lower() + "/" + str(node[1]).lower()
        inferred = {"application/pdf": ".pdf", "application/ofd": ".ofd", "application/xml": ".xml", "text/xml": ".xml"}.get(mime)
        if not inferred and re.search(r'\("attachment"', render(node), re.I):
            inferred = {"image/jpeg": ".jpeg", "image/png": ".png"}.get(mime)
        filename = names[0] if names else ("附件_" + (section or "1") + inferred if inferred else "")
        parts.append({"section": section or "1", "filename": filename,
                      "mime": mime, "encoding": str(node[5] or "7bit"), "size": int(node[6]),
                      "params": node[2] if isinstance(node[2], list) else []})
    try:
        walk(read())
        return parts
    except (ValueError, TypeError, IndexError, RecursionError):
        return []


def _mail_attachment_names_map(client: imaplib.IMAP4_SSL, uids: List[str], deadline=None, infer_unnamed=False, manifests=None) -> Dict[str, List[str]]:
    """批量获取多封邮件的 BODYSTRUCTURE 附件名（一次往返）。"""
    result: Dict[str, List[str]] = {}
    if not uids:
        return result
    # 大时间段可能包含上千封邮件；分块防止命令行和单次响应过大。
    for offset in range(0, len(uids), 20):
        if deadline is not None and _time.monotonic() >= deadline:
            break
        uid_list = ",".join(uids[offset:offset + 20])
        try:
            status, data = client.uid("fetch", uid_list, "(UID BODYSTRUCTURE)")
        except imaplib.IMAP4.error:
            continue
        if status != "OK" or not data:
            continue
        for text in _bodystructure_records(data):
            match = re.search(r"UID (\d+)", text)
            if not match:
                continue
            uid = match.group(1)
            if manifests is not None:
                parts = _invoice_bodystructure_parts(text)
                manifests[uid] = parts
            names = _extract_attachment_names_text(text)
            for mime, extension in (("PDF", ".pdf"), ("OFD", ".ofd"), ("XML", ".xml")):
                if infer_unnamed and re.search(r'"(?:APPLICATION|TEXT)"\s+"' + mime + '"', text, re.I) and not any(Path(name).suffix.lower() == extension for name in names):
                    names.append("__unnamed_attachment" + extension)
            result[uid] = names
    return result


def _mail_subjects_map(client: imaplib.IMAP4_SSL, uids: List[str], summaries=None, deadline=None) -> Dict[str, str]:
    """批量获取邮件主题（轻量 HEADER 请求）。"""
    result: Dict[str, str] = {}
    if not uids:
        return result
    for offset in range(0, len(uids), 20):
        if deadline is not None and _time.monotonic() >= deadline:
            break
        uid_list = ",".join(uids[offset:offset + 20])
        try:
            status, data = client.uid("fetch", uid_list, "(UID BODY.PEEK[HEADER.FIELDS (SUBJECT DATE FROM)])")
        except imaplib.IMAP4.error:
            continue
        if status != "OK" or not data:
            continue
        for item in data:
            if not isinstance(item, tuple):
                continue
            head = item[0].decode("utf-8", errors="replace") if item[0] else ""
            match = re.search(r"UID (\d+)", head)
            if not match:
                continue
            raw_header = item[1] if isinstance(item[1], bytes) else b""
            message = email.message_from_bytes(raw_header)
            uid = match.group(1)
            result[uid] = _decode_text(message.get("Subject"))
            if summaries is not None:
                summary = summaries.setdefault(uid, {"uid": uid})
                summary.update(subject=result[uid], **{"from": _decode_text(message.get("From")), "date": _message_date(message)})
    return result

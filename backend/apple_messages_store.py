"""Read Apple's local Messages database without writing to the source store."""
from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from .judicial_sms_parsing import _norm


def full_disk_access_target() -> str:
    """Return the exact executable macOS TCC attributes as responsible."""
    return os.environ.get("LEGAL_KB_FDA_TARGET", os.path.realpath(sys.executable))


def _apple_date(value: Any) -> str:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return ""
    if not number:
        return ""
    if number > 1e15:
        number /= 1e9
    elif number > 1e12:
        number /= 1e6
    elif number > 1e10:
        number /= 1e3
    moment = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=number)
    return moment.astimezone().replace(tzinfo=None, microsecond=0).isoformat(sep=" ")


def _attributed_text(value: Any) -> str:
    if not value:
        return ""
    data = bytes(value) if not isinstance(value, bytes) else value
    decoded = data.decode("utf-8", errors="ignore")
    # streamtyped attributed strings put the visible NSString between binary
    # control bytes. Keep all printable Unicode punctuation (including “”,
    # ASCII commas and currency symbols) instead of an allow-list that can
    # truncate legitimate court or arbitration content.
    chunks = re.findall(r"[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]{4,}", decoded)
    chunks = [re.sub(r"\s+", " ", item).strip() for item in chunks]
    chunks = [item for item in chunks if item and not any(marker in item for marker in ("NSString", "NSObject", "NSKeyedArchiver", "DDScannerResult"))]
    if not chunks:
        return ""
    def score(item: str) -> Tuple[int, int, int]:
        cjk = len(re.findall(r"[\u3400-\u9fff]", item))
        return (1 if "【" in item or cjk >= 4 else 0, cjk, min(len(item), 5000))
    return max(chunks, key=score)[:5000]


def _best_message_body(text: Any, attributed_body: Any) -> str:
    plain = _norm(text)
    rich = _attributed_text(attributed_body)
    if not plain:
        return rich
    if rich and len(rich) > len(plain) and plain in rich:
        return rich
    return plain


def _message_attachments_by_rowid(path: Path, source_rowids: Sequence[int]) -> Dict[int, List[Dict[str, str]]]:
    if not source_rowids:
        return {}
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"attachment", "message_attachment_join"}.issubset(tables):
            return {}
        placeholders = ",".join("?" for _ in source_rowids)
        rows = conn.execute(
            f"""SELECT j.message_id,a.filename,a.transfer_name,a.mime_type
                FROM message_attachment_join j JOIN attachment a ON a.ROWID=j.attachment_id
                WHERE j.message_id IN ({placeholders})""",
            [int(item) for item in source_rowids],
        ).fetchall()
        result: Dict[int, List[Dict[str, str]]] = {}
        for row in rows:
            filename = str(row["filename"] or "")
            if not filename:
                continue
            result.setdefault(int(row["message_id"]), []).append({
                "path": filename,
                "name": str(row["transfer_name"] or Path(filename).name),
                "mime_type": str(row["mime_type"] or ""),
            })
        return result
    finally:
        conn.close()


def _message_bodies_by_rowid(path: Path, source_rowids: Sequence[int]) -> Dict[int, str]:
    ids = sorted({int(value) for value in source_rowids if int(value) > 0})
    if not ids:
        return {}
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(message)").fetchall()}
        text_expr = "text" if "text" in columns else "NULL AS text"
        attributed_expr = "attributedBody" if "attributedBody" in columns else "NULL AS attributedBody"
        result: Dict[int, str] = {}
        for start in range(0, len(ids), 500):
            batch = ids[start:start + 500]
            placeholders = ",".join("?" for _ in batch)
            rows = conn.execute(
                f"SELECT ROWID AS source_rowid,{text_expr},{attributed_expr} FROM message WHERE ROWID IN ({placeholders})",
                batch,
            ).fetchall()
            for row in rows:
                result[int(row["source_rowid"])] = _best_message_body(row["text"], row["attributedBody"])
        return result
    finally:
        conn.close()


def _message_rows(path: Path, last_rowid: int, initial: bool, backfill_days: int, replay_rowids: Sequence[int] = ()) -> Tuple[List[Dict[str, Any]], int]:
    uri = f"file:{path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(message)").fetchall()}
        if not {"date", "is_from_me"}.issubset(columns):
            raise RuntimeError("无法识别当前 macOS 的信息数据库结构")
        selected = ["m.ROWID AS source_rowid"]
        for column in ("guid", "text", "attributedBody", "service", "date"):
            selected.append(f"m.{column}" if column in columns else f"NULL AS {column}")
        join = "LEFT JOIN handle h ON h.ROWID=m.handle_id" if "handle_id" in columns else ""
        selected.append("h.id AS sender" if join else "'' AS sender")
        if initial:
            query = f"SELECT {','.join(selected)} FROM message m {join} WHERE COALESCE(m.is_from_me,0)=0 ORDER BY m.ROWID DESC LIMIT 50000"
            raw = list(reversed(conn.execute(query).fetchall()))
        else:
            replay_ids = sorted({int(value) for value in replay_rowids if int(value) > 0})
            query = f"SELECT {','.join(selected)} FROM message m {join} WHERE COALESCE(m.is_from_me,0)=0 AND m.ROWID>? ORDER BY m.ROWID LIMIT 10000"
            raw = conn.execute(query, (last_rowid,)).fetchall()
            for start in range(0, len(replay_ids), 500):
                batch = replay_ids[start:start + 500]
                placeholders = ",".join("?" for _ in batch)
                replay_query = f"SELECT {','.join(selected)} FROM message m {join} WHERE COALESCE(m.is_from_me,0)=0 AND m.ROWID IN ({placeholders})"
                raw += conn.execute(replay_query, batch).fetchall()
            raw = sorted({int(row["source_rowid"]): row for row in raw}.values(), key=lambda row: row["source_rowid"])
        cutoff = dt.datetime.now() - dt.timedelta(days=max(1, backfill_days))
        rows: List[Dict[str, Any]] = []
        highwater = last_rowid
        for row in raw:
            item = dict(row)
            highwater = max(highwater, int(item.get("source_rowid") or 0))
            received_at = _apple_date(item.get("date"))
            try:
                received_dt = dt.datetime.fromisoformat(received_at)
            except ValueError:
                received_dt = dt.datetime.now()
            if received_dt < cutoff:
                continue
            body = _best_message_body(item.get("text"), item.get("attributedBody"))
            if not body:
                continue
            rows.append({
                "source_rowid": int(item.get("source_rowid") or 0),
                "source_guid": _norm(item.get("guid")),
                "sender": _norm(item.get("sender")),
                "service": _norm(item.get("service")),
                "received_at": received_at,
                "body": body[:10000],
            })
        attachments = _message_attachments_by_rowid(
            path, [int(item["source_rowid"]) for item in rows]
        )
        for item in rows:
            item["attachments"] = attachments.get(int(item["source_rowid"]), [])
        return rows, highwater
    finally:
        conn.close()

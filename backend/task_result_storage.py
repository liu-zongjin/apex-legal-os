"""Local, account-scoped conversation storage. Never traverse attachments or case folders."""
from contextlib import closing
from datetime import date
import hashlib
import hmac
import json
import re
import sqlite3

from .task_results import IMA_TITLE
from .workbuddy_tasks import _check


def _conditions(owner, filters):
    _check(isinstance(filters, dict) and filters.keys() <= {"from", "to", "case_id", "type", "ids"},
           "请核对清理条件。")
    where, args = ["owner=?"], [owner]
    for key, op in (("from", ">="), ("to", "<=")):
        if key in filters:
            value = filters[key]
            try:
                valid = date.fromisoformat(value).isoformat() == value
            except (ValueError, TypeError):
                valid = False
            _check(valid, "请按 YYYY-MM-DD 输入日期。")
            where.append(f"substr(created,1,10){op}?")
            args.append(value)
    if "from" in filters and "to" in filters:
        _check(filters["from"] <= filters["to"], "截止日期不能早于起始日期。")
    if "case_id" in filters:
        case_id = filters["case_id"]
        _check(type(case_id) is int and 0 <= case_id < 2**63, "请重新选择案件。")
        where.append("COALESCE(json_extract(document,'$.case.case_id'),0)=?")
        args.append(case_id)
    if "type" in filters:
        # Different workflows and drafting all use the same custom transport.
        title = filters["type"]
        _check(isinstance(title, str) and 0 < len(title) <= 160, "请重新选择任务类型。")
        where.append("title=?")
        args.append(title)
    if "ids" in filters:
        ids = filters["ids"]
        _check(filters.get("type") == IMA_TITLE and isinstance(ids, list) and 1 <= len(ids) <= 100
               and all(isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key) for key in ids),
               "请选择 1 至 100 条 ima 检索记录。")
        where.append("id IN (" + ",".join("?" for _ in ids) + ")")
        args.extend(ids)
    return " AND ".join(where), args


def manage(store, owner, token, body, active):
    """Called under the connector lock. Recheck both filters and exact revisions on confirmation."""
    op = body.get("op")
    _check(op in ("summary", "preview", "clear"), "请重新选择操作。")
    filters = body.get("filters", {}) if op == "summary" else body.get("filters")
    if op == "summary":
        _check(filters in ({}, {"type": IMA_TITLE}), "请核对统计范围。")
    where, args = _conditions(owner, filters)
    if not store.path.exists():
        _check(op != "clear", "记录已变化，请重新预览。", 409)
        if op == "summary" and filters:
            return dict(count=0, bytes=0, stars=0), set()
        return dict(count=0, bytes=0, stars=0, busy=0, cases=[], types=[]), set()
    with store.db() as db:
        if op == "summary":
            row = db.execute(f"""SELECT COUNT(*),COALESCE(SUM(length(CAST(document AS BLOB))),0),
                                 COALESCE(SUM(star),0) FROM results WHERE {where}""", args).fetchone()
            if filters:
                return dict(count=row[0], bytes=row[1], stars=row[2]), set()
            cases = db.execute("""SELECT COALESCE(json_extract(document,'$.case.case_id'),0) AS cid,
                                  MAX(json_extract(document,'$.case.title')) AS label
                                  FROM results WHERE owner=? GROUP BY cid ORDER BY MAX(created) DESC""", (owner,))
            types = db.execute("SELECT DISTINCT title FROM results WHERE owner=? ORDER BY title", (owner,))
            return dict(count=row[0], bytes=row[1], stars=row[2],
                        cases=[dict(id=c[0], name=(c[1] or f"案件 {c[0]}") if c[0] else "未关联案件") for c in cases],
                        types=[r[0] for r in types]), set()

        signature = hmac.new(token.encode(), json.dumps([owner, filters], sort_keys=True).encode(), hashlib.sha256)
        keys = set()
        size = stars = busy = 0
        for row in db.execute(f"""SELECT id,star,CAST(document AS BLOB),expires,interrupted,shared
                                 FROM results WHERE {where} ORDER BY id""", args):
            if row[1]:
                stars += 1
            elif row[0] in active:
                busy += 1
            else:
                keys.add(row[0])
                size += len(row[2])
                signature.update(row[0].encode())
                signature.update(hashlib.sha256(row[2]).digest())
                signature.update(json.dumps(row[3:]).encode())
        if op == "preview":
            return dict(count=len(keys), bytes=size, stars=stars, busy=busy, confirmation=signature.hexdigest()), set()
        proof = body.get("confirmation")
        _check(keys and isinstance(proof, str) and proof.isascii() and hmac.compare_digest(proof, signature.hexdigest()),
               "记录已变化，请重新预览。", 409)
        db.executemany("DELETE FROM results WHERE owner=? AND id=? AND star=0", ((owner, k) for k in keys))
    # Deletion is committed. Release unused database pages when possible, without retrying a delete.
    try:
        with closing(sqlite3.connect(store.path.resolve().as_uri() + "?mode=rw", uri=True, timeout=1)) as compact:
            if compact.execute("PRAGMA freelist_count").fetchone()[0]:
                compact.execute("VACUUM")
    except sqlite3.Error:
        return dict(count=len(keys), compacted=False), keys
    return dict(count=len(keys), compacted=True), keys

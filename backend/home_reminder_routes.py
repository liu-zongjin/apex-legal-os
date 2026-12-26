"""Home deadlines and delivery notices, shared mail refresh and streamed results."""

from __future__ import annotations

import asyncio
import datetime
import functools
import hashlib
import json
import re
import sqlite3
from typing import Any, Callable, Dict, List, NamedTuple

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from . import qq_mail_mcp
from .judicial_automation import home_notices as home_judicial_automation_notices
from .judicial_sms_parsing import judicial_mail_hint
from .preservation_renewals import home_renewals


def _home_reminder_date(value: str) -> datetime.date | None:
    """Parse the date portion stored by case-management reminder records."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return datetime.datetime.strptime(text[:10], "%Y-%m-%d").date()
        except ValueError:
            return None


def _home_reminder_item(row: sqlite3.Row, item_type: str, due_field: str, label: str, detail_field: str = "") -> Dict[str, Any]:
    due_at = str(row[due_field] or "")
    return {
        "id": int(row["id"]),
        "type": item_type,
        "label": label,
        "title": str(row["title"] or (row["reminder_type"] if item_type == "todos" else "未命名案件")),
        "summary": str(row["reminder_type"] or row[detail_field] or label) if detail_field else str(row["reminder_type"] or label),
        "due_at": due_at,
        "target": {"kind": "case", "view": item_type, "item_id": int(row["id"])},
    }


def _build_home_local_reminders(get_db, today=None):
    """Read case deadlines and judicial notices without accessing mail."""
    today = today or datetime.date.today()
    end_date = today + datetime.timedelta(days=14)
    start_text, end_text = today.isoformat(), end_date.isoformat()
    items: List[Dict[str, Any]] = []
    counts = {key: 0 for key in ("todos", "hearings", "preservations", "appeals", "judicial_messages", "mails", "preservation_renewals")}

    with get_db() as conn:
        renewals = home_renewals(conn, today)
        renewal_ids = {item["id"] for item in renewals}
        counts["preservation_renewals"] = len(renewals)
        items.extend(renewals)
        reminder_queries = (
            ("todos", "待办", "remind_at", "notes", """
                SELECT t.id,t.title,t.todo_title AS reminder_type,t.remind_at,t.notes
                FROM case_manager_todos t LEFT JOIN case_manager_cases c ON c.id=t.case_id
                WHERE (t.case_id IS NULL OR c.id IS NOT NULL) AND COALESCE(t.status,'pending')<>'completed' AND COALESCE(c.source_status,'active')='active'
                  AND date(t.remind_at) BETWEEN date(?) AND date(?)
            """),
            ("hearings", "开庭", "hearing_at", "location", """
                SELECT h.id,h.title,h.reminder_type,h.hearing_at,h.location
                FROM case_manager_hearings h JOIN case_manager_cases c ON c.id=h.case_id
                WHERE COALESCE(c.source_status,'active')='active'
                  AND date(h.hearing_at) BETWEEN date(?) AND date(?)
            """),
            ("preservations", "保全到期", "deadline_at", "asset_content", """
                SELECT p.id,p.title,p.preservation_type AS reminder_type,p.deadline_at,p.asset_content
                FROM case_manager_preservations p JOIN case_manager_cases c ON c.id=p.case_id
                WHERE COALESCE(c.source_status,'active')='active'
                  AND date(p.deadline_at) BETWEEN date(?) AND date(?)
            """),
            ("appeals", "上诉/异议期", "deadline_at", "case_no", """
                SELECT a.id,a.title,a.appeal_type AS reminder_type,a.deadline_at,a.case_no
                FROM case_manager_appeals a JOIN case_manager_cases c ON c.id=a.case_id
                WHERE COALESCE(c.source_status,'active')='active'
                  AND date(a.deadline_at) BETWEEN date(?) AND date(?)
            """),
        )
        for item_type, label, due_field, detail_field, query in reminder_queries:
            rows = conn.execute(query, (start_text, end_text)).fetchall()
            if item_type == "preservations":
                rows = [row for row in rows if row["id"] not in renewal_ids]
            counts[item_type] = len(rows)
            items.extend(_home_reminder_item(row, item_type, due_field, label, detail_field) for row in rows)

        auto_notices = home_judicial_automation_notices(conn)
        for notice_type in ("autoHearings", "autoDeliveries"):
            counts[notice_type] = sum(item["type"] == notice_type for item in auto_notices)
        items.extend(auto_notices)

        # `is_new` is the explicit unread marker maintained by the judicial-SMS inbox.
        try:
            sms_rows = conn.execute("""
                SELECT id,institution,category,received_at,raw_body
                FROM case_manager_judicial_messages
                WHERE COALESCE(is_deleted,0)=0 AND COALESCE(is_new,0)=1
                ORDER BY datetime(received_at) DESC,id DESC
            """).fetchall()
        except sqlite3.OperationalError:
            sms_rows = []
        counts["judicial_messages"] = len(sms_rows)
        for row in sms_rows:
            items.append({
                "id": int(row["id"]), "type": "judicialMessages", "label": "司法短信",
                "title": str(row["institution"] or row["category"] or "新收司法短信"),
                "summary": str(row["category"] or row["raw_body"] or "待查看"),
                "due_at": str(row["received_at"] or ""),
                "target": {"kind": "case", "view": "judicialMessages", "item_id": int(row["id"])},
            })

    return {
        "window": {"from": start_text, "to": end_text},
        "counts": counts,
        "items": items,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }


async def _read_home_reminder_mail(accounts):
    # Mail is queried outside SQLite and failure of one account must not hide case deadlines.
    mail_errors: List[str] = []
    items = []
    chinese_text = re.compile(r"[\u3400-\u9fff]")
    for account, scope in zip(qq_mail_mcp.MAILBOX_CONFIGS, accounts):
        if qq_mail_mcp.configured_mailbox_account_scope(account) != scope:
            continue
        try:
            mail_page = await run_in_threadpool(
                functools.partial(qq_mail_mcp.list_mail_page, limit=50, unread_only=True, account=account, folder="inbox")
            )
        except qq_mail_mcp.QQMailMCPError as exc:
            mail_errors.append(str(exc))
            continue
        if (not mail_page["cache_scope"]
                or mail_page["account_scope"] != scope):
            continue
        for mail in mail_page["mails"]:
            # The subject is available without downloading the body, so this deliberately
            # excludes messages whose subject is entirely English from the dashboard.
            subject = str(mail.get("subject") or "（无主题）")
            if not chinese_text.search(subject):
                continue
            items.append({
                "id": str(mail.get("uid") or ""), "type": "mail", "label": "未读邮件",
                "title": subject,
                **judicial_mail_hint(subject, str(mail.get("from") or "")),
                "summary": str(mail.get("from") or {
                    "qq_mail": "QQ邮箱",
                    "qq_exmail": "腾讯企业邮箱",
                    "netease_exmail": "网易企业邮箱",
                }.get(account, "邮箱")),
                "due_at": str(mail.get("date") or ""),
                "target": {
                    "kind": "mail", "account": account, "uid": str(mail.get("uid") or ""),
                    "cache_scope": mail_page["cache_scope"],
                },
            })

    return {"items": items, "errors": mail_errors}


def _order_home_reminders(items, end_date):
    def sort_key(item):
        date = _home_reminder_date(item.get("due_at") or "")
        if item["type"] == "preservationRenewals":
            return (-1, date or end_date, item["id"])
        if item["type"] in {"autoHearings", "autoDeliveries"}:
            return (-2, datetime.date.min, 0)
        if item.get("target", {}).get("kind") == "case" and item.get("type") != "judicialMessages":
            return (0, date or end_date, 0)
        # Inbox UIDs are scoped to one account. SMS imports can arrive out of order.
        try:
            received = datetime.datetime.fromisoformat(item.get("due_at") or "")
        except ValueError:
            return (1, 0, 0)
        return (1, -received.toordinal(), -(received.hour * 3600 + received.minute * 60 + received.second))

    return sorted(items, key=sort_key)


_HOME_REMINDER_CACHE: Dict[str, Any] = {}
_HOME_REMINDER_MAIL_CHECK_SECONDS = 180


def _home_reminder_mail_accounts():
    return tuple(qq_mail_mcp.configured_mailbox_account_scope(account) for account in qq_mail_mcp.MAILBOX_CONFIGS)


def _home_reminder_local_signature(get_db, today=None) -> str:
    """Cheaply detect changes in local reminders without rebuilding the dashboard."""
    today = today or datetime.date.today()
    end_date = today + datetime.timedelta(days=14)
    start_text, end_text = today.isoformat(), end_date.isoformat()
    snapshots: List[tuple] = [(start_text, end_text)]
    queries = (
        """SELECT COUNT(*),COALESCE(MAX(t.updated_at),'') FROM case_manager_todos t
             LEFT JOIN case_manager_cases c ON c.id=t.case_id
             WHERE (t.case_id IS NULL OR c.id IS NOT NULL) AND COALESCE(t.status,'pending')<>'completed' AND COALESCE(c.source_status,'active')='active'
               AND date(t.remind_at) BETWEEN date(?) AND date(?)""",
        """SELECT COUNT(*),COALESCE(MAX(h.updated_at),'') FROM case_manager_hearings h
             JOIN case_manager_cases c ON c.id=h.case_id
             WHERE COALESCE(c.source_status,'active')='active'
               AND date(h.hearing_at) BETWEEN date(?) AND date(?)""",
        """SELECT COUNT(*),COALESCE(MAX(p.updated_at),'') FROM case_manager_preservations p
             JOIN case_manager_cases c ON c.id=p.case_id
             WHERE COALESCE(c.source_status,'active')='active'
               AND date(p.deadline_at) BETWEEN date(?) AND date(?)""",
        """SELECT COUNT(*),COALESCE(MAX(a.updated_at),'') FROM case_manager_appeals a
             JOIN case_manager_cases c ON c.id=a.case_id
             WHERE COALESCE(c.source_status,'active')='active'
               AND date(a.deadline_at) BETWEEN date(?) AND date(?)""",
    )
    with get_db() as conn:
        for query in queries:
            row = conn.execute(query, (start_text, end_text)).fetchone()
            snapshots.append((int(row[0] or 0), str(row[1] or "")))
        snapshots.extend((item["id"], item["due_at"], item["renewal_status"], item["title"],
                          item["summary"], item["renewal_file"], item.get("renewal_files", []))
                         for item in home_renewals(conn, today))
        snapshots.extend(home_judicial_automation_notices(conn))
        try:
            row = conn.execute("""
                SELECT COUNT(*),COALESCE(MAX(updated_at),'') FROM case_manager_judicial_messages
                WHERE COALESCE(is_deleted,0)=0 AND COALESCE(is_new,0)=1
            """).fetchone()
            snapshots.append((int(row[0] or 0), str(row[1] or "")))
        except sqlite3.OperationalError:
            snapshots.append((0, ""))
    return hashlib.sha1(json.dumps(snapshots, ensure_ascii=False).encode("utf-8")).hexdigest()


def _home_reminder_local(get_db):
    today = datetime.date.today()
    signature = _home_reminder_local_signature(get_db, today)
    cache = _HOME_REMINDER_CACHE
    if signature != cache.get("local_signature"):
        cache["local"] = _build_home_local_reminders(get_db, today)
        cache["local_signature"] = signature
    return cache["local"]


async def _refresh_home_reminder_mail(accounts):
    started = asyncio.get_running_loop().time()
    mail = await _read_home_reminder_mail(accounts)
    if accounts == _home_reminder_mail_accounts():
        cache = _HOME_REMINDER_CACHE
        cache["mail"] = mail
        cache["mail_accounts"] = accounts
        cache["mail_check_after"] = started + _HOME_REMINDER_MAIL_CHECK_SECONDS


def _queue_home_reminder_mail(accounts):
    cache = _HOME_REMINDER_CACHE
    refresh = cache.get("mail_refresh")
    if refresh is None or refresh.done():
        refresh = cache["mail_refresh"] = asyncio.create_task(_refresh_home_reminder_mail(accounts))
        cache["refresh_accounts"] = accounts
    return refresh, cache["refresh_accounts"]


def _home_reminder_response(local, mail):
    cache = _HOME_REMINDER_CACHE
    if local is cache.get("response_local") and mail is cache.get("response_mail"):
        return {**cache["response"], "changed": False}

    counts = {**local["counts"], "mails": len(mail["items"]) if mail else 0}
    items = _order_home_reminders(
        local["items"] + (mail["items"] if mail else []),
        datetime.date.fromisoformat(local["window"]["to"]),
    )
    version = hashlib.sha1(
        json.dumps({"counts": counts, "items": items}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    previous = cache.get("response", {}).get("version")
    response = {**local, "counts": counts, "items": items, "mail_errors": mail["errors"] if mail else [], "version": version}
    cache.update(response=response, response_local=local, response_mail=mail)
    return {**response, "changed": version != previous}


def _home_reminder_stream(request, updates):
    import zlib
    from fastapi.responses import StreamingResponse

    headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no", "Vary": "Accept, Accept-Encoding"}
    compressor = None
    if "gzip" in request.headers.get("accept-encoding", ""):
        compressor = zlib.compressobj(level=5, wbits=31)
        headers["Content-Encoding"] = "gzip"

    async def body():
        async for event in updates:
            data = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
            # Flush the local reminders immediately even when the client accepts gzip.
            yield compressor.compress(data) + compressor.flush(zlib.Z_SYNC_FLUSH) if compressor else data
        if compressor:
            yield compressor.flush()

    return StreamingResponse(body(), media_type="application/x-ndjson", headers=headers)


async def _stop_home_reminder_mail():
    refresh = _HOME_REMINDER_CACHE.pop("mail_refresh", None)
    if refresh is not None and not refresh.done():
        refresh.cancel()
        await asyncio.gather(refresh, return_exceptions=True)


class HomeRoutes(NamedTuple):
    router: APIRouter
    home_reminder_center: Callable


def create_router(get_db) -> HomeRoutes:
    router = APIRouter()

    @router.get("/api/home/reminder-center")
    async def home_reminder_center(request: Request):
        """The legacy JSON response waits for mail. Streaming clients receive local reminders first."""
        cache = _HOME_REMINDER_CACHE
        local = _home_reminder_local(get_db)
        accounts = _home_reminder_mail_accounts()
        mail = cache.get("mail") if cache.get("mail_accounts") == accounts else None
        if mail is not None and asyncio.get_running_loop().time() < cache["mail_check_after"]:
            return _home_reminder_response(local, mail)

        refresh, refreshing_accounts = _queue_home_reminder_mail(accounts)

        async def finish():
            await asyncio.shield(refresh)
            if _home_reminder_mail_accounts() != accounts:
                return None
            if refreshing_accounts != accounts and cache.get("mail_accounts") != accounts:
                next_refresh, _ = _queue_home_reminder_mail(accounts)
                await asyncio.shield(next_refresh)
            if cache.get("mail_accounts") == accounts == _home_reminder_mail_accounts():
                return cache["mail"]
            return None

        if "application/x-ndjson" not in request.headers.get("accept", ""):
            return _home_reminder_response(local, await finish())

        async def updates():
            preview_mail = mail if accounts == _home_reminder_mail_accounts() else None
            yield {"local": _home_reminder_response(local, preview_mail)}
            fresh_mail = await finish()
            result = _home_reminder_response(local, fresh_mail)
            yield {"mail": [item for item in result["items"] if item["type"] == "mail"],
                   "mail_errors": result["mail_errors"], "mail_pending": fresh_mail is None,
                   "version": result["version"]}

        return _home_reminder_stream(request, updates())

    return HomeRoutes(
        router,
        home_reminder_center,
    )

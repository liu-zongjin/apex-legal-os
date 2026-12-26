"""Opt-in task outputs. Live inputs, approvals and connector credentials are not part of saved results."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import date
from threading import Lock, Timer
import json
import logging
import sqlite3
import time

from fastapi import HTTPException

from .workbuddy_activity import _digest, _search_text
from .workbuddy_tasks import _check


RETENTION = {"7": 7, "30": 30, "always": 0}
LOG = logging.getLogger(__name__)


def snapshot(task):
    """Use an allowlist, including for nested objects. No pages, paths, tool arguments or raw receipts."""
    data = {k: task[k] for k in ("kind", "title", "created_at", "request", "names", "result", "case")}
    if task.get("workflow"):
        data["workflow"] = task["workflow"]
        data["workbench_version"] = task.get("workbench_version")
        if task.get("case_output"):
            data["case_output"] = task["case_output"]
        if task.get("case_links"):
            data["case_versions"] = {name:item["version"] for name,item in task["case_links"].items()}
    chat = []
    for line in task.get("chat", ()):
        if line.get("result_ready"):
            # Tool events are transient. Store only the insertion point in the saved conversation.
            data["result_position"] = len(chat)
        if line["who"] in ("user", "codex"):
            message = {"who":line["who"], "text":line["text"]}
            if line.get("phase") in ("commentary", "partial_answer", "final_answer"):
                message["phase"] = line["phase"]
            chat.append(message)
    data.update(subject=task.get("subject") or (task["case"] or {}).get("title") or "", chat=chat,
                layout=task.get("layout", "legal_standard"), codex=bool(task.get("codex")))
    if task.get("codex"):
        data["mode"] = task.get("mode", "isolated")
        data["modelChoice"] = {k:task.get(k, "") for k in ("model","effort")}
    if task.get("study"):
        data["sources"] = list(task["study"]["sources"])
        data["settings"] = {k:task["study"][k] for k in ("format","side","filters")}
    if task.get("receipts") and not data["result"]:
        data["result"] = ("已回填本地立案草稿，请在 Stella 核对。" if task["kind"] == "filing"
                          else "已保存 %d 项，具体内容见操作明细。" % len(task["receipts"]))
    return data


def page_number(value):
    _check(type(value) is int and 0 <= value <= 100000, "请检查分页位置。")
    return value


def search_fields(task):
    """Use the same user-facing fields in a live turn and its saved copy."""
    subject = task.get("subject") or (task.get("case") or {}).get("title") or ""
    messages = (line["text"] for line in task.get("chat", ()) if line["who"] in ("user", "codex"))
    return (task["title"], subject, task["created_at"], *task["names"], task["request"], task["result"], *messages)


def matches_terms(fields, terms):
    missing = terms
    for text in fields:
        normalized = _search_text(text)
        missing = {term for term in missing if term not in normalized}
        if not missing:
            return True
    return False


class Results:
    def __init__(self, activity):
        self.path = activity.path.with_name("results.sqlite3")
        self.guard = Lock()
        self.timer = None
        self.deadline = None
        self.closed = False

    @contextmanager
    def db(self):
        self.path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        with closing(sqlite3.connect(str(self.path), timeout=4)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("""CREATE TABLE IF NOT EXISTS results (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, created TEXT NOT NULL, kind TEXT NOT NULL,
                title TEXT NOT NULL, subject TEXT NOT NULL, document TEXT NOT NULL, expires INTEGER,
                star INTEGER NOT NULL DEFAULT 0, shared TEXT NOT NULL DEFAULT '')""")
            # Local folder bindings never enter the searchable or shareable result document.
            db.execute("""CREATE TABLE IF NOT EXISTS split_folders (
                id TEXT PRIMARY KEY REFERENCES results(id) ON DELETE CASCADE, binding TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS recent_results ON results(owner,created DESC)")
            db.execute("DELETE FROM results WHERE expires IS NOT NULL AND expires<=?", (time.time(),))
            yield db

    def schedule(self, until):
        if until is None:
            return
        with self.guard:
            if self.closed or (self.deadline and self.deadline <= until):
                return
            if self.timer:
                self.timer.cancel()
            self.deadline = until
            self.timer = Timer(max(1, until-time.time()), self.cleanup)
            self.timer.daemon = True
            self.timer.start()

    def close(self):
        with self.guard:
            self.closed = True
            if self.timer:
                self.timer.cancel()

    def cleanup(self):
        with self.guard:
            self.deadline = None
            if self.closed:
                return
        if self.path.exists():
            try:
                with self.db() as db:
                    until = db.execute("SELECT MIN(expires) FROM results").fetchone()[0]
                self.schedule(until)
            except (OSError, sqlite3.Error):
                LOG.warning("清理过期任务结果失败，稍后重试。")
                self.schedule(time.time()+600)

    def save(self, task, retention, star=False):
        _check(isinstance(retention, str) and retention in RETENTION, "请选择保存期限。")
        _check(task["state"] == "done", "请在任务完成后保存。", 409)
        data = snapshot(task)
        key = _digest(task["id"])
        days = RETENTION[retention]
        until = int(time.time()) + days * 86400 if days else None
        with self.db() as db:
            # A changed answer always needs fresh approval before it can be read from a desktop chat.
            db.execute("""INSERT INTO results(id,owner,created,kind,title,subject,document,expires,star)
                       VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                       document=excluded.document, expires=excluded.expires, subject=excluded.subject,
                       star=MAX(results.star,excluded.star),
                       shared=CASE WHEN results.document=excluded.document THEN results.shared ELSE '' END""",
                       (key, task.get("account", ""), data["created_at"], data["kind"], data["title"],
                        data["subject"], json.dumps(data, ensure_ascii=False), until, int(star)))
            if task.get("split_folder"):
                db.execute("INSERT OR REPLACE INTO split_folders VALUES (?,?)", (key, json.dumps(task["split_folder"])))
        self.schedule(until)
        task.update(keep=retention, saved_id=key, saved_until=until, save_error=False)
        return {"id": key, "expires": until}

    def split_folder(self, owner, key):
        _check(isinstance(key, str) and len(key) == 64, "请重新选择保存的任务。")
        with self.db() as db:
            row = db.execute("""SELECT binding FROM split_folders JOIN results USING(id)
                              WHERE owner=? AND id=? AND kind='pdf_split'""", (owner, key)).fetchone()
        return json.loads(row[0]) if row else None

    def completed(self, task):
        if task.get("keep") and task["state"] == "done":
            try:
                self.save(task, task["keep"])
            except (OSError, sqlite3.Error):
                # A failed local copy must never cause an already executed business action to retry.
                task["save_error"] = True
                LOG.warning("任务结果未能保存，请在任务到期前重试。")

    def recent(self, owner, limit):
        """Read only row metadata during polling, never the saved document."""
        if not self.path.exists():
            return []
        try:
            with self.db() as db:
                return db.execute("""SELECT id,created AS created_at,kind,title,expires FROM results
                    WHERE owner=? ORDER BY created DESC,rowid DESC LIMIT ?""", (owner, limit)).fetchall()
        except (OSError, sqlite3.Error):
            LOG.warning("暂时无法读取最近保存的任务", exc_info=True)
            return []

    def search(self, owner, params, *, grant="", history=False, omit_ids=()):
        query = params.get("query", "")
        kind = params.get("kind", "")
        _check(isinstance(query, str) and len(query) <= 160 and isinstance(kind, str), "请检查检索条件。")
        where = ["owner=?"]
        args = [owner]
        if grant:
            where.append("shared=?")
            args.append(grant)
        # These bindings come from the authorized task pool, never from search parameters.
        # Exclude them before LIMIT/OFFSET to keep pages full and offsets consistent.
        if omit_ids:
            where.append("id NOT IN (" + ",".join("?" for _ in omit_ids) + ")")
            args.extend(omit_ids)
        if params.get("case_id") is not None:
            case_id = params["case_id"]
            _check(type(case_id) is int and 0 < case_id < 2**63, "请重新选择案件。")
            where.append("json_extract(document,'$.case.case_id')=?")
            args.append(case_id)
        if "workflow" in params:
            workflow = params["workflow"]
            _check(isinstance(workflow, str) and len(workflow) <= 40, "请检查案件任务类型。")
            where.append("json_extract(document,'$.workflow')=?")
            where.append("json_extract(document,'$.workbench_version')=1")
            args.append(workflow)
        if params.get("star"):
            where.append("star=1")
        if kind:
            where.append("kind=?")
            args.append(kind)
        # Several actions share the custom transport. Filter on the fixed catalog
        # title, never on the user's request, the case name or the answer.
        if kind == "custom" and params.get("task_title"):
            title = params["task_title"]
            _check(isinstance(title, str) and len(title) <= 160, "请检查任务类型。")
            where.append("title=?")
            args.append(title)
        for key, op in (("from", ">="), ("to", "<=")):
            if params.get(key):
                try:
                    stamp = date.fromisoformat(params[key])
                except (ValueError, TypeError):
                    raise HTTPException(422, "请检查日期。") from None
                where.append("substr(created,1,10)" + op + "?")
                args.append(stamp.isoformat())
        if params.get("from") and params.get("to"):
            _check(params["from"] <= params["to"], "截止日期应当不早于起始日期。")
        # Match every word in the task center, retaining the desktop search limit.
        words = query.split()
        terms = set(map(_search_text, words if history else words[:12]))
        terms.discard("")

        def matches(text):
            # JSON keys and model settings are not words in the conversation.
            fields = search_fields(json.loads(text)) if history else (text,)
            return matches_terms(fields, terms)

        if terms:
            where.append("matches_terms(document)" if history else "matches_terms(created || ' ' || document)")
        offset = page_number(params.get("offset", 0))
        if not self.path.exists():
            return {"items": [], "next_offset": None}
        extra = "" if not history else """,
            json_array_length(document,'$.chat') AS has_chat,
            json_extract(document,'$.workflow') AS workflow"""
        with self.db() as db:
            if terms:
                db.create_function("matches_terms", 1, matches)
            records = db.execute("""SELECT id,created AS created_at,kind,title,subject,star,expires,
                                 substr(json_extract(document,'$.request'),1,72) AS brief""" + extra +
                                 " FROM results WHERE " + " AND ".join(where) +
                                 " ORDER BY created DESC,rowid DESC LIMIT 21 OFFSET ?", [*args, offset]).fetchall()
            items = [dict(r) for r in records[:20]]
            if history:
                for item in items:
                    item["has_chat"] = bool(item["has_chat"])
                    if not item["workflow"]:
                        del item["workflow"]
            return {"items": items, "next_offset": offset+20 if len(records) > 20 else None}

    def owned_key(self, owner, key):
        """Authorize a trace without loading its potentially large saved conversation."""
        _check(isinstance(key, str) and len(key) == 64, "请重新选择保存的任务。")
        with self.db() as db:
            row = db.execute("SELECT id FROM results WHERE id=? AND owner=?", (key, owner)).fetchone()
        _check(row, "未找到或无权读取该记录。", 404)
        return row["id"]

    def get(self, owner, key, *, grant="", require_shared=False):
        _check(isinstance(key, str) and len(key) == 64, "请重新选择保存的任务。")
        with self.db() as db:
            row = db.execute("SELECT * FROM results WHERE id=? AND owner=?", (key, owner)).fetchone()
        _check(row and (not require_shared or (grant and row["shared"] == grant)), "未找到或无权读取该记录。", 404)
        return dict(json.loads(row["document"]), id=key, archived=True, state="done",
                    revision=_digest(row["document"]), expires=row["expires"],
                    star=bool(row["star"]), shared=bool(grant and row["shared"] == grant))

    def update(self, owner, body, grant=""):
        key = body.get("id")
        current = self.get(owner, key)
        op = body.get("op")
        if op == "share" and body.get("value") is True:
            _check(body.get("revision") == current["revision"], "成果已更新，请重新预览并确认授权。", 409)
        with self.db() as db:
            if op == "delete":
                db.execute("DELETE FROM results WHERE owner=? AND id=?", (owner, key))
            elif op == "star" and type(body.get("value")) is bool:
                db.execute("UPDATE results SET star=? WHERE owner=? AND id=?", (body["value"], owner, key))
            elif op == "share" and type(body.get("value")) is bool and grant:
                db.execute("UPDATE results SET shared=? WHERE owner=? AND id=?",
                           (grant if body["value"] else "", owner, key))
            else:
                raise HTTPException(422, "请检查操作或先开启客户端连接。")
        return {"ok": True}

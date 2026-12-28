"""Local task history. Live inputs, approvals and connector credentials are not part of saved results."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import date
from threading import Lock, Timer
import json
import logging
import sqlite3
import time

from fastapi import HTTPException

from .codex_modes import COMMAND_ACTIONS, STATUS as NATIVE_TOOLS
from .workbuddy_activity import _digest, _search_text
from .workbuddy_tasks import _check, embedded_agent


RETENTION = {"7": 7, "30": 30, "always": 0}
LOG = logging.getLogger(__name__)


def snapshot(task):
    """Use an allowlist, including for nested objects. No pages, paths, tool arguments or raw receipts."""
    data = {k: task[k] for k in ("kind", "title", "created_at", "request", "names", "result", "case")}
    if task.get("drafting"):
        data["drafting"] = True
        draft = task.get("draft_result") or {}
        if draft.get("saved"):
            # Resolve through the owner-checked version store only when the user opens it.
            data["draft_version"] = {"case_id": draft["case_id"], "version_id": draft["id"]}
        elif draft.get("plan"):
            data["draft_result"] = {"plan": draft["plan"], "question": bool(draft.get("question"))}
            if task.get("agent") == "harness" and draft.get("review_key"):
                data["draft_result"]["review_key"] = draft["review_key"]
        elif task.get("local_drafts"):
            versions = list(reversed(task["local_drafts"].values()))
            data["draft_version"] = {"case_id": 0, "version_id": versions[0]}
            if len(versions) > 1:
                data["draft_version"]["others"] = versions[1:]
            data["result"] = "手动保存的文稿可从本机文稿打开。"
        elif draft:
            data["draft_temporary"] = True
            data["result"] = "本次文书仅临时保存。会话结束后，无法从这条记录下载文书。"
    if task.get("workflow"):
        data["workflow"] = task["workflow"]
        data["workbench_version"] = task.get("workbench_version")
        if task.get("case_output"):
            data["case_output"] = task["case_output"]
        if task.get("case_links"):
            data["case_versions"] = {name:item["version"] for name,item in task["case_links"].items()}
    agent = embedded_agent(task)
    chat, process = [], []
    for line in task.get("chat", ()):
        if line.get("history_result"):
            continue  # Already represented by the original structured deliverable.
        if line.get("result_ready"):
            # Positions and export indexes count messages only.
            data["result_position"] = len(chat)
        if line["who"] in ("user", "codex", "kimi", "harness"):
            message = {"who":line["who"], "text":line["text"]}
            if line.get("phase") in ("commentary", "partial_answer", "final_answer"):
                message["phase"] = line["phase"]
            chat.append(message)
        elif agent in ("codex", "harness") and line["who"] == "status" and line.get("kind") in NATIVE_TOOLS:
            # Keep only native metadata, never commands, arguments, outputs or live labels.
            step = {"position": len(chat), "kind": line["kind"]}
            if line["kind"] == "commandExecution" and line.get("action") in COMMAND_ACTIONS:
                step["action"] = line["action"]
            if "result_position" in data:
                step["after_result"] = True
            if line.get("outcome") in ("completed", "failed", "declined", "interrupted"):
                step["outcome"] = line["outcome"]
            duration = line.get("duration_ms")
            if type(duration) is int and 0 <= duration <= 7_200_000:
                step["duration_ms"] = duration
            process.append(step)
    if process:
        data["process"] = process[-64:]
    data.update(subject=task.get("subject") or (task["case"] or {}).get("title") or "", chat=chat,
                layout=task.get("layout", "legal_standard"), codex=agent == "codex")
    if agent:
        data["agent"] = agent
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
    messages = (line["text"] for line in task.get("chat", ()) if line["who"] in ("user", "codex", "kimi", "harness"))
    plan = (task.get("draft_result") or {}).get("plan", "")
    return (task["title"], subject, task["created_at"], *task["names"], task["request"], task["result"], plan, *messages)


def matches_terms(fields, terms):
    missing = terms
    for text in fields:
        normalized = _search_text(text)
        missing = {term for term in missing if term not in normalized}
        if not missing:
            return True
    return False


def _index_text(document):
    # Spaces make even a single Chinese character a trigram. No extra copy of the
    # conversation is stored. Exact multi-word matching still uses matches_terms.
    text = " ".join(_search_text(field) for field in search_fields(json.loads(document)))
    return " " + " ".join(text.replace("\x00", "\ufffd")) + " "


def _ensure_index(db):
    db.create_function("history_text", 1, _index_text)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='history_fts'").fetchone():
        return True
    try:
        db.execute("""CREATE VIRTUAL TABLE history_fts USING fts5(
                     terms,content='',detail=none,columnsize=0,tokenize='trigram case_sensitive 1')""")
    except sqlite3.OperationalError as exc:
        if "no such module" in str(exc) or "tokenizer" in str(exc):
            return False
        raise
    if sqlite3.sqlite_version_info >= (3, 42, 0):
        db.execute("INSERT INTO history_fts(history_fts,rank) VALUES('secure-delete',1)")
    db.execute("INSERT INTO history_fts(rowid,terms) SELECT rowid,history_text(document) FROM results")
    add = "INSERT INTO history_fts(rowid,terms) VALUES(new.rowid,history_text(new.document));"
    remove = """INSERT INTO history_fts(history_fts,rowid,terms)
                VALUES('delete',old.rowid,history_text(old.document));"""
    db.execute(f"CREATE TRIGGER history_insert AFTER INSERT ON results BEGIN {add} END")
    db.execute(f"CREATE TRIGGER history_delete AFTER DELETE ON results BEGIN {remove} END")
    db.execute(f"""CREATE TRIGGER history_change AFTER UPDATE OF document ON results
                    WHEN old.document<>new.document BEGIN {remove} {add} END""")
    return True


def _index_query(terms):
    anchors = set()
    for word in terms:
        if len(word) == 1:
            anchors.add(" " + word + " ")
        else:
            anchors.update((" ".join(word[:2]), " ".join(word[-2:])))
    return " AND ".join('"' + s.replace('"', '""').replace("\x00", "\ufffd") + '"' for s in sorted(anchors)[:16])


class Results:
    def __init__(self, activity):
        self.path = getattr(activity, "results_path", activity.path.with_name("results.sqlite3"))
        self.guard = Lock()
        self.timer = None
        self.deadline = None
        self.closed = False
        self.indexed = None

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
                star INTEGER NOT NULL DEFAULT 0, shared TEXT NOT NULL DEFAULT '',
                interrupted INTEGER NOT NULL DEFAULT 0)""")
            # Local folder bindings never enter the searchable or shareable result document.
            db.execute("""CREATE TABLE IF NOT EXISTS split_folders (
                id TEXT PRIMARY KEY REFERENCES results(id) ON DELETE CASCADE, binding TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS recent_results ON results(owner,created DESC)")
            # Most rows have no expiry. Keep polling and timers independent of long-term history size.
            db.execute("""CREATE INDEX IF NOT EXISTS expiring_results ON results(expires)
                          WHERE star=0 AND expires IS NOT NULL""")
            db.execute("BEGIN IMMEDIATE")
            # Already in a write transaction. Older copies are all completed results.
            if not any(row[1] == "interrupted" for row in db.execute("PRAGMA table_info(results)")):
                db.execute("ALTER TABLE results ADD COLUMN interrupted INTEGER NOT NULL DEFAULT 0")
            if self.indexed is not False:
                self.indexed = _ensure_index(db)
            db.execute("DELETE FROM results WHERE star=0 AND expires IS NOT NULL AND expires<=?", (time.time(),))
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
                    until = db.execute("SELECT MIN(expires) FROM results WHERE star=0 AND expires IS NOT NULL").fetchone()[0]
                self.schedule(until)
            except (OSError, sqlite3.Error):
                LOG.warning("清理过期任务结果失败，稍后重试。")
                self.schedule(time.time()+600)

    def save(self, task, retention, star=False):
        _check(isinstance(retention, str) and retention in RETENTION, "请选择保存期限。")
        _check(task["state"] == "done", "请在任务完成后保存。", 409)
        return self._store(task, retention, star, manual=True)

    def _store(self, task, retention, star=False, *, manual=False):
        data = snapshot(task)
        interrupted = task["state"] != "done"
        key = task.get("history_key") or _digest(task["id"])
        days = RETENTION[retention]
        until = int(time.time()) + days * 86400 if days else None
        with self.db() as db:
            if task.get("history_key"):
                old = db.execute("SELECT document,expires,interrupted FROM results WHERE id=? AND owner=?",
                                 (key, task["account"])).fetchone()
                if not old:
                    task.update(keep="", saved_id=None, snapshot_id=None)
                    return {}
                # Keep the original, possibly structured deliverable, version, and expiry intact.
                prior = json.loads(old["document"])
                prior["chat"] = data["chat"]
                data = prior
                # An interrupted follow-up cannot turn a completed deliverable into a failure.
                interrupted = bool(old["interrupted"]) and interrupted
                if not manual:
                    until = old["expires"]
            # A changed answer always needs fresh approval before it can be read from a desktop chat.
            db.execute("""INSERT INTO results(id,owner,created,kind,title,subject,document,expires,star,interrupted)
                       VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                       document=excluded.document, expires=excluded.expires, subject=excluded.subject,
                       interrupted=excluded.interrupted,
                       star=MAX(results.star,excluded.star),
                       shared=CASE WHEN NOT excluded.interrupted AND results.document=excluded.document
                                   THEN results.shared ELSE '' END""",
                       (key, task.get("account", task.get("_owner", "")), data["created_at"], data["kind"], data["title"],
                        data["subject"], json.dumps(data, ensure_ascii=False), until, int(star), int(interrupted)))
            if task.get("split_folder"):
                db.execute("INSERT OR REPLACE INTO split_folders VALUES (?,?)", (key, json.dumps(task["split_folder"])))
        self.schedule(until)
        task.update(keep=retention, saved_until=until, save_error=False)
        if interrupted:
            task["snapshot_id"] = key
        else:
            task.pop("snapshot_id", None)
            task["saved_id"] = key
        return {"id": key, "expires": until}

    def split_folder(self, owner, key):
        _check(isinstance(key, str) and len(key) == 64, "请重新选择保存的任务。")
        with self.db() as db:
            row = db.execute("""SELECT binding FROM split_folders JOIN results USING(id)
                              WHERE owner=? AND id=? AND kind='pdf_split'""", (owner, key)).fetchone()
        return json.loads(row[0]) if row else None

    def completed(self, task):
        if task["state"] == "done":
            self.checkpoint(task)

    def checkpoint(self, task):
        """One local copy per task. A checkpoint never restores a live grant or a pending action."""
        if task.get("keep") in RETENTION and task["state"] != "cancelled":
            try:
                self._store(task, task["keep"])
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
                return db.execute("""SELECT id,created AS created_at,kind,title,subject,
                    CASE WHEN star=0 THEN expires END AS expires,interrupted FROM results
                    WHERE owner=? ORDER BY created DESC,rowid DESC LIMIT ?""", (owner, limit)).fetchall()
        except (OSError, sqlite3.Error):
            LOG.warning("暂时无法读取最近保存的任务", exc_info=True)
            raise HTTPException(503, "暂时无法读取已保存的任务，请稍后刷新。") from None

    def search(self, owner, params, *, grant="", history=False, omit_ids=()):
        query = params.get("query", "")
        kind = params.get("kind", "")
        _check(isinstance(query, str) and len(query) <= 160 and isinstance(kind, str), "请检查检索条件。")
        where = ["owner=?"]
        args = [owner]
        if not history or params.get("state") in ("done", "failed"):
            where.append("interrupted=?")
            args.append(int(history and params.get("state") == "failed"))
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

        offset = page_number(params.get("offset", 0))
        if not self.path.exists():
            return {"items": [], "next_offset": None}
        extra = "" if not history else """,
            interrupted,
            json_array_length(document,'$.chat') AS has_chat,
            json_extract(document,'$.workflow') AS workflow"""
        with self.db() as db:
            if terms:
                db.create_function("matches_terms", 1, matches)
                if history and self.indexed:
                    where.append("rowid IN (SELECT rowid FROM history_fts WHERE history_fts MATCH ?)")
                    args.append(_index_query(terms))
                # Desktop search scans the serialized result. Exclude local activity from its matches.
                where.append("matches_terms(document)" if history else
                             "matches_terms(created || ' ' || json_remove(document, '$.process'))")
            records = db.execute("""SELECT id,created AS created_at,kind,title,subject,star,
                                 CASE WHEN star=0 THEN expires END AS expires,
                                 substr(json_extract(document,'$.request'),1,72) AS brief""" + extra +
                                 " FROM results WHERE " + " AND ".join(where) +
                                 " ORDER BY created DESC,rowid DESC LIMIT 21 OFFSET ?", [*args, offset]).fetchall()
            items = [dict(r) for r in records[:20]]
            if history:
                for item in items:
                    item["record_id"] = item["id"][:32]
                    item["interrupted"] = bool(item["interrupted"])
                    item["state"] = "failed" if item["interrupted"] else "done"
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

    def get(self, owner, key, *, grant="", require_shared=False, include_process=False):
        _check(isinstance(key, str) and len(key) == 64, "请重新选择保存的任务。")
        with self.db() as db:
            row = db.execute("SELECT * FROM results WHERE id=? AND owner=?", (key, owner)).fetchone()
        _check(row and (not require_shared or (grant and row["shared"] == grant)), "未找到或无权读取该记录。", 404)
        data = json.loads(row["document"])
        process = data.pop("process", None)
        if process and include_process and not require_shared:
            data["process"] = [dict(step, text=COMMAND_ACTIONS.get(step.get("action"), NATIVE_TOOLS[step["kind"]])) for step in process
                               if step["kind"] in NATIVE_TOOLS]
        return dict(data, id=key, archived=True, record_id=key[:32],
                    interrupted=bool(row["interrupted"]), state="failed" if row["interrupted"] else "done",
                    revision=_digest(row["document"]), expires=row["expires"],
                    star=bool(row["star"]), shared=bool(grant and row["shared"] == grant))

    def update(self, owner, body, grant=""):
        key = body.get("id")
        current = self.get(owner, key)
        op = body.get("op")
        if op == "share" and body.get("value") is True:
            _check(not current["interrupted"], "未完成的任务仅供本机查看。", 409)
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
        if op == "star" and not body["value"]:
            self.schedule(current["expires"])
        return {"ok": True}

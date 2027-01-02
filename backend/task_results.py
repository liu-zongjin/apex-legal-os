"""Local task history. Live inputs, approvals and connector credentials are not part of saved results."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import date
from threading import Lock, Timer
import json
import logging
import re
import sqlite3
import time

from fastapi import HTTPException

from .codex_modes import COMMAND_ACTIONS, STATUS as NATIVE_TOOLS
from .workbuddy_activity import _digest, _search_text
from .workbuddy_tasks import _check, embedded_agent


RETENTION = {"7": 7, "30": 30, "always": 0}
IMA_TITLE = "ima 知识检索"
IMA_PREFIX = "仅在腾讯 ima 检索。"
LOG = logging.getLogger(__name__)


def _conversation(saved, speaker):
    history = [dict(line) for line in saved.get("chat", ()) if line["who"] in ("user", speaker)]
    prior = (saved.get("draft_result") or {}).get("plan")
    if not prior and not saved.get("interrupted") and not saved.get("drafting"):
        prior = saved.get("result")
    position = saved.get("result_position", 0)
    # A later reply may deliberately repeat the original answer.
    end = next((i for i, line in enumerate(history) if i >= position and line["who"] == "user"), len(history))
    if prior and not any(line["who"] == speaker and line["text"] == prior for line in history[:end]):
        history.insert(position, dict(who=speaker, text=prior, history_result=True))
    opening = saved.get("opening_request", saved["request"])
    visible = [dict(who="user", text=opening)] if opening else []
    visible.extend(dict(who=line["who"], text=line["text"]) for line in history
                   if line["text"] and line.get("phase") != "commentary")
    return history, visible


def can_followup(saved):
    if saved.get("organizer_id"):
        return False
    if saved.get("request"):
        return True
    _, visible = _conversation(saved, embedded_agent(saved) or "workbuddy")
    return bool(visible)


def _has_followup(document, interrupted):
    saved = json.loads(document)
    saved["interrupted"] = interrupted
    return can_followup(saved)


def continuation(saved, speaker, text):
    """Keep the local transcript intact, but only send visible questions and answers."""
    history, visible = _conversation(saved, speaker)
    _check(visible, "没有可接续的问答。", 409)
    context = json.dumps(visible, ensure_ascii=False)
    clipped = len(context) > 60000
    prompt = ("以下是之前的问答，仅作参考。只回答本轮问题，不重做历史操作。旧附件和案卷原件未带入，"
              "如需核对这些原件请用户重新选择，不得声称已复核。\n"
              + ("仅最近 60000 字符：\n" if clipped else "") + context[-60000:] + "\n当前要求：" + text)
    history.append(dict(who="user", text=text))
    return history, prompt, clipped


def draft_reference(task):
    """Only published versions belonging to this conversation can be cited again."""
    draft = task.get("draft_result") or {}
    if draft.get("saved"):
        return {"case_id": draft["case_id"], "version_id": draft["id"]}
    if task.get("local_drafts"):
        versions = list(reversed(task["local_drafts"].values()))
        ref = {"case_id": 0, "version_id": versions[0]}
        if len(versions) > 1:
            ref["others"] = versions[1:]
        return ref
    return task.get("draft_version")


def snapshot(task):
    """Use an allowlist, including for nested objects. No pages, paths, tool arguments or raw receipts."""
    data = {k: task[k] for k in ("kind", "title", "created_at", "request", "names", "result", "case")}
    if "opening_request" in task:
        data["opening_request"] = task["opening_request"]
    if task.get("temporary_origin"):
        data.update(kind=task["temporary_origin"]["kind"], names=task["temporary_origin"]["names"])
    if task.get("organizer_id"):
        data["organizer_id"] = task["organizer_id"]
    reference = draft_reference(task)
    if reference:
        data["draft_version"] = reference
    elif task.get("draft_temporary"):
        data["draft_temporary"] = True
    if "draft_turn" in task and (reference or task.get("draft_result") or task.get("draft_temporary")):
        data["draft_turn"] = task["draft_turn"]
    if task.get("drafting"):
        data["drafting"] = True
        draft = task.get("draft_result") or {}
        if draft.get("plan"):
            data["draft_result"] = {"plan": draft["plan"], "question": bool(draft.get("question"))}
            if task.get("agent") == "harness" and draft.get("review_key"):
                data["draft_result"]["review_key"] = draft["review_key"]
        elif task.get("local_drafts") and not draft.get("saved"):
            data["result"] = "手动保存的文稿可从本机文稿打开。"
        elif draft and not draft.get("saved"):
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
        if line.get("history_result") and task.get("history_key") and task.get("keep"):
            continue  # Already represented by the original structured deliverable.
        if line.get("result_ready"):
            # Positions and export indexes count messages only.
            data["result_position"] = len(chat)
        if line["who"] in ("user", "codex", "kimi", "harness", "workbuddy"):
            message = {"who":line["who"], "text":line["text"]}
            # A question may cite a different revision from the one delivered.
            # Keep only Stella's display label, never the Word body or a grant.
            if line["who"] == "user" and line.get("draft_label"):
                message["draft_label"] = line["draft_label"]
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
    if not agent and chat and chat[-1]["who"] == "workbuddy" and chat[-1]["text"] == data["result"]:
        data["result_position"] = len(chat) - 1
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


def search_fields(task, *, include_case=True):
    """Use the same user-facing fields in a live turn and its saved copy."""
    case_title = (task.get("case") or {}).get("title") or ""
    subject = task.get("subject") or case_title
    messages = (line["text"] for line in task.get("chat", ()) if line["who"] in ("user", "codex", "kimi", "harness", "workbuddy"))
    plan = (task.get("draft_result") or {}).get("plan", "")
    opening = task.get("opening_request", task["request"])
    fields = (task["title"], subject, task["created_at"], *task["names"], opening, task["result"], plan, *messages)
    return (*fields, case_title) if include_case and case_title and case_title != subject else fields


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
    # Contentless FTS deletes require exactly the original terms, including for old copies.
    text = " ".join(_search_text(field) for field in search_fields(json.loads(document), include_case=False))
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

    def save(self, task, retention, star=False, *, split_folder=None):
        _check(isinstance(retention, str) and retention in RETENTION, "请选择保存期限。")
        _check(task["state"] == "done", "请在任务完成后保存。", 409)
        return self._store(task, retention, star, manual=True, split_folder=split_folder)

    def _store(self, task, retention, star=False, *, manual=False, split_folder=None):
        data = snapshot(task)
        interrupted = task["state"] != "done"
        key = task.get("history_key") or _digest(task["id"])
        days = RETENTION[retention]
        until = int(time.time()) + days * 86400 if days else None
        with self.db() as db:
            # A temporary WorkBuddy continuation shares the conversation key,
            # but its first explicit save has no previous copy to merge.
            if task.get("history_key") and task.get("keep"):
                old = db.execute("SELECT document,expires,interrupted,star FROM results WHERE id=? AND owner=?",
                                 (key, task["account"])).fetchone()
                if not old:
                    task.update(keep="", saved_id=None, snapshot_id=None)
                    return {}
                # Keep the original, possibly structured deliverable, version, and expiry intact.
                prior = json.loads(old["document"])
                if old["interrupted"] and not interrupted and not prior.get("drafting"):
                    # A failure message is not an answer to the original request.
                    prior["result"] = ""
                if prior.get("result") and "result_position" not in prior:
                    prior["result_position"] = 0
                prior["chat"] = data["chat"]
                if task.get("temporary_origin") and data.get("draft_version"):
                    prior["draft_version"] = data["draft_version"]
                    prior.pop("draft_temporary", None)
                    prior["draft_turn"] = data.get("draft_turn", 0)
                data = prior
                # An interrupted follow-up cannot turn a completed deliverable into a failure.
                interrupted = bool(old["interrupted"]) and interrupted
                star = star or old["star"]
                if not manual:
                    until = old["expires"]
            elif task.get("drafting") and task.get("saved_id") and not embedded_agent(task):
                # Saving a WorkBuddy draft happens on its original handoff.
                # Keep any later questions and answers from the same conversation.
                old = db.execute("SELECT document,expires FROM results WHERE id=? AND owner=?",
                                 (key, task.get("_owner", ""))).fetchone()
                if old:
                    data["chat"] = json.loads(old["document"]).get("chat", [])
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
            folder = split_folder or task.get("split_folder")
            if folder:
                db.execute("INSERT OR REPLACE INTO split_folders VALUES (?,?)", (key, json.dumps(folder)))
        self.schedule(until)
        # A favorite keeps its original deadline in SQLite, but the live view must
        # not lose its link to that saved copy while the favorite is protected.
        task.update(keep=retention, saved_until=None if star else until, save_error=False)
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

    def journal_metadata(self, owner, keys, *, names=False):
        """Look up the live pool's exact bindings in one batch. Never restore file access."""
        if not keys or not self.path.exists():
            return {}
        columns = """id,star,kind,expires,
                     EXISTS(SELECT 1 FROM split_folders WHERE id=results.id) AS has_split"""
        if names:
            columns += ",json_extract(document,'$.names') AS names"
        with self.db() as db:
            rows = db.execute(f"SELECT {columns} FROM results WHERE owner=? AND id IN ({','.join('?' for _ in keys)})",
                              [owner, *keys])
            return {row["id"]: row for row in rows}

    def search(self, owner, params, *, grant="", history=False, omit_ids=(), ima_fields=None):
        query = params.get("query", "")
        kind = params.get("kind", "")
        _check(isinstance(query, str) and len(query) <= 160 and isinstance(kind, str), "请检查检索条件。")
        where = ["owner=?"]
        args = [owner]
        # A normal WorkBuddy reply can complete the conversation after a
        # cancelled search. Only its original result answers the ima question.
        interrupted = "(interrupted OR json_extract(document,'$.result')='')" if ima_fields else "interrupted"
        if not history or params.get("state") in ("done", "failed"):
            where.append(interrupted + "=?")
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
            # A rewrite references its case through the selected document alone.
            where.append("COALESCE(json_extract(document,'$.case.case_id'),json_extract(document,'$.draft_version.case_id'))=?"
                         if history else "json_extract(document,'$.case.case_id')=?")
            args.append(case_id)
        if "workflow" in params:
            workflow = params["workflow"]
            _check(isinstance(workflow, str) and len(workflow) <= 40, "请检查案件任务类型。")
            where.append("json_extract(document,'$.workflow')=?")
            where.append("json_extract(document,'$.workbench_version')=1")
            args.append(workflow)
        if params.get("star"):
            where.append("star=1")
        has_draft = "json_extract(document,'$.draft_version.version_id') IS NOT NULL"
        if history and params.get("has_draft") is True:
            where.append(has_draft)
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
        if ima_fields:
            # Bind the original request, never a later continuation or an answer
            # which happens to mention ima. Apply the restriction before paging.
            where.append("""substr(json_extract(document,'$.request'),1,?)=?
                         AND json_extract(document,'$.case') IS NULL AND json_array_length(document,'$.names')=0""")
            args.extend((len(IMA_PREFIX), IMA_PREFIX))
            if "record_id" in params:
                record = params["record_id"]
                _check(isinstance(record, str) and re.fullmatch("[a-f0-9]{32}", record), "请核对原检索记录。")
                where.append("id GLOB ?")
                args.append(record + "*")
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
            if ima_fields:
                data = ima_fields(text)
                return matches_terms((data["ima_question"], *data["ima_paths"]), terms)
            fields = search_fields(json.loads(text)) if history else (text,)
            return matches_terms(fields, terms)

        offset = page_number(params.get("offset", 0))
        if not self.path.exists():
            return {"items": [], "next_offset": None}
        extra = "" if not history else f""",
            interrupted,
            json_array_length(document,'$.chat') AS has_chat,
            {has_draft} AS has_draft,
            EXISTS(SELECT 1 FROM split_folders WHERE id=results.id) AS has_split,
            CASE WHEN json_extract(document,'$.organizer_id') IS NOT NULL THEN 0
                 WHEN json_extract(document,'$.request')<>'' THEN 1
                 ELSE has_followup(document,interrupted) END AS can_followup,
            json_extract(document,'$.workflow') AS workflow"""
        if ima_fields:
            extra = f""", {interrupted} AS interrupted, json_array_length(document,'$.chat') AS has_chat,
                         length(CAST(document AS BLOB)) AS bytes,
                         substr(json_extract(document,'$.request'),1,8192) AS ima_request"""
        with self.db() as db:
            if history:
                db.create_function("has_followup", 2, _has_followup)
            if terms:
                db.create_function("matches_terms", 1, matches)
                if history and self.indexed:
                    if ima_fields:
                        # Escaped quotes, tabs or line breaks in a JSON title can
                        # split a word. Also check those candidates after decoding.
                        where.append("rowid IN (SELECT rowid FROM history_fts WHERE history_fts MATCH ?)")
                        args.append("(" + _index_query(terms) + ") OR " + _index_query(("\\",)))
                    else:
                        # A filename or filing title may obscure the case title in the original FTS terms.
                        # Include only those additional row IDs, then check every term across visible fields.
                        other_title = "json_extract(document,'$.case.title') <> subject"
                        db.execute(f"CREATE INDEX IF NOT EXISTS history_other_case ON results(owner) WHERE {other_title}")
                        where.append(f"""rowid IN (SELECT rowid FROM history_fts WHERE history_fts MATCH ?
                                         UNION ALL SELECT rowid FROM results WHERE owner=? AND {other_title})""")
                        args.extend((_index_query(terms), owner))
                # Desktop search scans the serialized result. Exclude local activity from its matches.
                if ima_fields:
                    where.append("matches_terms(json_extract(document,'$.request'))")
                else:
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
                    if ima_fields:
                        item.update(ima_fields(item.pop("ima_request")), archived=True)
                        continue
                    item["has_draft"] = bool(item["has_draft"])
                    item["has_split"] = bool(item["has_split"])
                    item["can_followup"] = bool(item["can_followup"])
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
        if require_shared:
            data.pop("organizer_id", None)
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

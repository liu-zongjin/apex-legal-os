"""Local WorkBuddy operation receipts. Never store calls, credentials or file bodies."""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import json
import logging
from pathlib import Path
import re
import sqlite3
import unicodedata

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from .biometric_bridge import is_direct_local_request
from .workbuddy_articles import ArticleSources
from .workbuddy_data import ACTIVE, CASE_LINK, FILE_LINK, RESEARCH_LINK
from .workbuddy_quick import CASE_WORKFLOWS, CENTER_TASKS, SHORTCUTS
from .workbuddy_stdio import RECORD_KINDS
from .workbuddy_tasks import LIFETIME

LOG = logging.getLogger(__name__)
MCP = "WorkBuddy · MCP"
DESKTOP = "Stella"
SKILL = "WorkBuddy · 技能"
READ_LABELS = {
    "stella_search_knowledge": "检索知识库", "stella_find_cases": "查找案件",
    "stella_get_case": "查看案件", "stella_list_schedule": "查询日程",
    "stella_list_readable_data": "查询授权范围",
}
WRITE_LABELS = {
    "stella_create_case": "新建案件", "stella_create_article": "新增知识库文章",
    "stella_create_todo": "新增待办", "stella_add_material": "保存案件材料",
}
SKILL_ROUTES = {
    "/api/stats": "查询知识库概况", "/api/kb-stats": "查看知识库统计",
    "/api/articles": "查询文章列表", "/api/articles/{article_id}": "查看文章",
    "/api/articles/{article_id}/export.docx": "导出文章", "/api/notes/{article_id}": "查询笔记",
    "/api/domains": "查看领域", "/api/case-manager/cases": "查询案件",
    "/api/case-manager/case-lookup": "查找案件", "/api/case-stats": "查看案件统计",
    "/api/national-laws/search": "检索法规", "/api/case-library/search": "检索案例",
    "/api/fada-items": "检索法答网", "/api/fada-ask": "法答网问答",
    "/api/interest-calculator/recognize": "提取利息参数",
    "/api/qq-mail/invoices/history": "查询发票历史",
}
ERRORS = {
    403: "未获授权或无权访问目标", 404: "未找到目标记录", 409: "目标冲突或操作已处理",
    413: "提交内容超过大小限制", 422: "请求参数不符合要求", 503: "服务暂不可用",
}


# Historical rows store the fixed operation label, never the user's prompt.
CATEGORIES = {"all": "全部业务", "analysis": "案件分析", "drafting": "文书与证据", "materials": "案件材料",
              "create_case": "建案", "filing": "一张网立案", "cases": "案件查询", "schedule": "日程待办",
              "research": "知识与检索", "article": "文章收录", "recognition": "案管识别",
              "access": "连接与权限", "other": "其他"}
_LABEL_GROUPS = {
    "analysis": tuple(CASE_WORKFLOWS[key] for key in ("timeline", "case_visualization", "material_analysis", "case_research")),
    "drafting": ("起草文书", CASE_WORKFLOWS["fact_check"], CASE_WORKFLOWS["evidence_book"]),
    "article": ("新增知识库文章", "收录文章", "沉淀讨论要点", "读取待收录原文"),
    "create_case": ("新建案件", "从材料建案", "交回建案草稿"),
    "filing": ("一张网自动化立案", "回填立案材料"),
    "materials": ("保存案件材料", "归档材料", "清点材料", "智能拆分 PDF"),
    "cases": ("查找案件", "查看案件", "查案件", "查询案件", "查看案件统计"),
    "schedule": ("查询日程", "新增待办", "记一条待办", "今日安排", "核对近期期限", "工作日晨报"),
    "research": ("检索知识库", "最近收录", "每周阅读回顾", "法律研究", "查看最近收录的文章", CASE_WORKFLOWS["knowledge_match"],
                 "查询知识库概况", "查看知识库统计", "查询文章列表", "查看文章", "导出文章", "查询笔记",
                 "查看领域", "检索法规", "检索案例", "检索法答网", "法答网问答"),
    "access": ("连接 WorkBuddy", "保存连接权限", "撤销连接授权", "查询授权范围", "打开 WorkBuddy", "Stella 随手记"),
}
_CATEGORIES = {label: group for group, labels in _LABEL_GROUPS.items() for label in labels}
_FILE_LISTS = {
    "查看案件材料目录": "case_manager_files",
    "查看已索引的案件文件": "case_manager_local_file_index",
    "检索 · 关联案件的索引正文": "case_manager_local_file_index",
}
for scope, description in RECORD_KINDS.values():
    _CATEGORIES["查看" + description] = {"article_details": "research", "contacts": "cases",
        "case_records": "cases", "case_materials": "materials", "deadlines": "schedule"}.get(scope, "other")


def _category(label):
    if label == "案管识别" or label.startswith("案管识别 · "):
        return "recognition"
    if label.startswith("检索 · "):
        return "research"
    if label.startswith(("预填 · ", "领取 · ", "调阅 · ", "交回 · ", "取消 · ")):
        label = label.split(" · ", 1)[1]
    return _CATEGORIES.get(label, "other")


def _read_lines(result, kind, task=None):
    """Keep only bounded display fields. Never copy the tool response or its arguments."""
    lines = []
    rows = result.get("items", result.get("by_type", []))
    for row in rows[:150]:
        if not isinstance(row, dict):
            continue
        def field(key):
            value = row.get(key)
            return " ".join(value.split())[:180] if isinstance(value, str) else ""

        if "by_type" in result:
            lines.append({"text": " · ".join(filter(None, (
                field("month"), field("label"), f"{row['count']} 条")))})
            continue
        title = field("title") or field("question") or field("doc_type") or field("project_name")
        if not title and kind in ("case_files", "indexed_case_files", "case_archive", "files", "invoice_exports"):
            title = re.split(r"[/\\]", field("name") or field("filename"))[-1]
        if not title and kind == "research_projects":
            title = field("name")
        if not title:
            title = field("claim_code") or field("entrust_type") or field("category") or field("role")
        number = row.get("id")
        if not title and type(number) is int:
            title = f"记录 #{number}"
        date = field("record_date") or field("recorded_at")
        prefix = {"completed_todos": "完成", "appeal_deadlines": "到期", "preservation_deadlines": "到期"}.get(kind, "")
        when = (prefix + " " + date.replace("T", " ")[:19]).strip() if date else ""
        parts = [title, field("appeal_type") or field("preservation_type"), field("case_no"),
                 field("court"), when]
        line = {"text": " · ".join(dict.fromkeys(part for part in parts if part))}
        # Keep local numeric references only, never a tool-supplied URL or path.
        case_id = ((task or {}).get("case") or {}).get("case_id") if kind == "files" else row.get("case_id")
        if type(case_id) is int and case_id > 0:
            line["case_id"] = case_id
            if kind in ("case_files", "indexed_case_files", "files") and type(number) is int and number > 0:
                line["file_id"] = number
        if type(row.get("article_id")) is int and row["article_id"] > 0:
            line["article_id"] = row["article_id"]
        if row.get("type") == "knowledge_card":
            match = re.search(r"/legal-knowledge\?claim_id=([1-9][0-9]{0,17})$", field("open_in_stella"))
            if match:
                line["claim_id"] = int(match[1])
        if line["text"] or "case_id" in line:
            lines.append(line)
    return lines


def _describe(row):
    # The established summary already contains verified counts. Only use the
    # numeric receipt ID to separate the title (which can itself contain " · ").
    raw = row.pop("receipt")
    row["category"] = _category(row["label"])
    row["details"] = {}
    if not raw:
        return
    try:
        saved = json.loads(raw)
    except (ValueError, RecursionError):
        return
    if row["kind"] == "read" and isinstance(saved, dict) and isinstance(saved.get("lines"), list):
        row["_lines"] = [line for line in saved["lines"] if isinstance(line, dict)
                         and isinstance(line.get("text"), str)]
        return
    if not isinstance(saved, dict) or type(saved.get("id")) is not int:
        return
    title, marker, result = row["summary"].rpartition(" · #" + str(saved["id"]))
    if not marker:
        return
    row["subject"] = title
    field = {"article": "文章", "create_case": "案件", "schedule": "待办", "materials": "材料"}.get(row["category"], "记录")
    row["details"][field + "编号"] = "#" + str(saved["id"])
    if result.startswith(" · "):
        row["details"]["保存内容"] = result[3:]
    if row["category"] == "schedule" and type(saved.get("case_id")) is int:
        row["_case_id"] = saved["case_id"]
    if (row["label"] == "保存案件材料" and row["status"] == "success" and saved["id"] > 0
            and type(saved.get("case_id")) is int and saved["case_id"] == _linked_case(row["open_in_stella"])):
        row["_file_id"] = saved["id"]


def _linked_case(link):
    match = re.fullmatch(r"/(?:case-manager|case-files)\?case_id=([1-9][0-9]{0,17})", link)
    return int(match[1]) if match else None


def _line_link(label, line):
    if type(line.get("article_id")) is int and line["article_id"] > 0:
        return f"/?open_article={line['article_id']}"
    if type(line.get("claim_id")) is int and line["claim_id"] > 0:
        return f"/legal-knowledge?claim_id={line['claim_id']}"
    if "case" not in line:
        return ""
    case_id = line["case_id"]
    if label == "查看案件材料归档清单":
        return f"/?open_case_archive={case_id}"
    if label in ("查看办案台账", "查看案件备忘录"):
        return RESEARCH_LINK.format(case_id=case_id, section="ledger" if label == "查看办案台账" else "memo")
    target = FILE_LINK if label in _FILE_LISTS else CASE_LINK
    return target.format(case_id=case_id)


def _resolve_titles(db, items):
    # Only resolve exact local links on this page. Never fetch document bodies,
    # private paths, party profiles or the contents of a search request.
    cases, articles, files = {}, {}, {}
    material_events = {item["id"] for item in items if item.pop("_file_id", None)}
    line_cases = {}
    for item in items:
        for line in item.get("_lines", ()):
            if type(line.get("case_id")) is int:
                line_cases.setdefault(line["case_id"], []).append(line)
    ids = list(line_cases)
    for start in range(0, len(ids), 400):
        batch = ids[start:start + 400]
        for case in db.execute(f"""SELECT c.id,c.title FROM case_manager_cases c
                WHERE {ACTIVE} AND c.id IN ({','.join('?' * len(batch))})""", batch):
            for line in line_cases[case["id"]]:
                line["case"] = case["title"]
    for item in items:
        lines = item.pop("_lines", [])
        if not lines:
            continue
        if item["label"] == "查找案件":
            # The returned title can be a series alias. Don't repeat the current name.
            item["lines"] = [line["text"] for line in lines]
        else:
            item["lines"] = [" · ".join(filter(None, (line["text"], line.get("case") or
                             (f"案件 #{line['case_id']}" if line.get("case_id") else ""))))
                             for line in lines]
        links = [_line_link(item["label"], line) for line in lines]
        if any(links):
            item["line_links"] = links
        if any("file_id" in line for line in lines):
            item["line_file_events"] = [item["id"] if "case" in line and "file_id" in line else None for line in lines]
    for item in items:
        linked = item.pop("_case_id", None)
        link = item["open_in_stella"]
        case_id = _linked_case(link)
        if case_id:
            cases.setdefault(case_id, []).append(item)
            match = re.fullmatch(r"记录 #([1-9][0-9]{0,17})", item["summary"])
            if match and item["label"] == "查看已索引的案件文件正文":
                files.setdefault((int(match[1]), case_id), []).append(item)
        elif linked:
            cases.setdefault(linked, []).append(item)
        elif not item.get("subject") and re.fullmatch(r"/\?open_article=[1-9][0-9]{0,17}", link):
            articles.setdefault(int(link.split("=")[1]), []).append(item)
    if files:
        ids = [key[0] for key in files]
        for doc in db.execute(f"""SELECT r.id,r.case_id,r.display_name FROM case_manager_local_file_index r
                JOIN case_manager_cases c ON c.id=r.case_id WHERE {ACTIVE} AND r.id IN ({','.join('?' * len(ids))})""", ids):
            for item in files.get((doc["id"], doc["case_id"]), []):
                item["subject"] = re.split(r"[/\\]", doc["display_name"] or "")[-1]
                item["file_event"] = item["id"]
    if articles:
        for record in db.execute(f"SELECT id,title FROM articles WHERE id IN ({','.join('?' * len(articles))})", list(articles)):
            for item in articles[record["id"]]:
                item["subject"] = record["title"]
    if not cases:
        return
    params = ','.join('?' * len(cases))
    numbers = {}
    for number in db.execute(f"""SELECT case_id,case_no,court FROM case_manager_case_numbers
                                 WHERE case_id IN ({params}) ORDER BY case_id,sort_order,id""", list(cases)):
        line = " · ".join(value for value in (number["case_no"], number["court"]) if value)
        if line:
            numbers.setdefault(number["case_id"], []).append(line)
    for case in db.execute(f"""SELECT c.id,c.title,c.case_type,c.current_stage FROM case_manager_cases c
                               WHERE {ACTIVE} AND c.id IN ({params})""", list(cases)):
        for item in cases[case["id"]]:
            if not item["open_in_stella"]:
                target = FILE_LINK if item["category"] == "materials" or item["label"].startswith("调阅 · ") else CASE_LINK
                item["open_in_stella"] = target.format(case_id=case["id"])
                if "task_event" in item:
                    item["_bound_link"] = item["open_in_stella"]
            if item["id"] in material_events:
                item["file_event"] = item["id"]
            if item["category"] not in ("create_case", "cases"):
                item["details"]["关联案件"] = case["title"]
            elif not item.get("subject"):
                item["subject"] = case["title"]
            if item["category"] == "create_case" and item["subject"] != case["title"]:
                continue  # Preserve the original receipt after a rename.
            current = " · ".join(value for value in (case["case_type"], case["current_stage"]) if value)
            if current:
                item["details"]["当前案件信息"] = current
            if case["id"] in numbers:
                item["details"]["当前案号与法院"] = "、".join(numbers[case["id"]])


def _filing_item(job, source):
    # Current local review fields, not an indication of court submission.
    job_id = job["id"]
    try:
        facts = json.loads(job["facts_json"] or "{}")
    except (ValueError, RecursionError):
        facts = {}

    def field(key):
        value = facts.get(key) if isinstance(facts, dict) else None
        return value.strip()[:240] if isinstance(value, str) else ""

    details = {"立案类型": "申请执行" if job["enforcement"] else "一审民商事诉讼", "立案任务": f"#{job_id}"}
    number = field("basis_document_number") or field("basis_number")
    if number:
        details["执行依据文号"] = number
    for key, label in (("court_name", "法院"), ("cause", "案由")):
        if field(key):
            details[label] = field(key)
    return dict(id=f"filing-{job_id}", created_at=job["created_at"], source=source, kind="write", category="filing",
                label="回填立案材料", status="success", details=details,
                subject=field("case_name") or number or field("cause") or f"立案任务 #{job_id}",
                summary="已回填本地表单。以下为当前立案信息，提交和受理进度请到一张网核对。",
                open_in_stella=f"/automation-filing?job_id={job_id}")


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def _search_text(value):
    # Match typographic variants of case numbers such as （2026） and (2026).
    return re.sub(r"[\s()【】\[\]]+", "", unicodedata.normalize("NFKC", value).casefold())


_SHORTCUT = "已请求打开新任务，未自动发送"
_LEGACY_RESULTS = {
    "从材料建案": "新建案件", "收录文章": "新增知识库文章", "沉淀讨论要点": "新增知识库文章",
    "归档材料": "保存案件材料", "记一条待办": "新增待办", "一张网自动化立案": "回填立案材料",
}


def _legacy_groups(db, join, filings):
    """Read-only fallback for receipts predating activity_task. Never use user text."""
    unlinked = "t.activity_id IS NULL AND" if join else ""
    sql = f"""SELECT a.id AS event, a.created_at, a.source, a.kind, a.label, a.status,
                     CASE a.summary WHEN ? THEN 'shortcut' WHEN '请在 WorkBuddy 点击发送' THEN 'start'
                          WHEN '已读取本次任务' THEN 'claim' END AS marker
              FROM history.activity a{join} WHERE {unlinked}
              (a.label GLOB '预填 · *' OR a.label GLOB '领取 · *' OR a.label GLOB '取消 · *'
               OR a.label GLOB '交回 · *' OR a.kind='write')"""
    if filings:
        # A filing job already linked to a modern handoff must never be borrowed.
        exclude = " WHERE bucket NOT IN (SELECT task_key FROM history.activity_task)" if join else ""
        sql += f""" UNION ALL SELECT event,created_at,'WorkBuddy · MCP',kind,label,'success',NULL
                    FROM ({filings}){exclude}"""
    groups, shortcuts, pending = {}, {}, {}
    for row in db.execute(f"SELECT * FROM ({sql}) ORDER BY created_at,event<0,abs(event)", (_SHORTCUT,)):
        event, label = row["event"], row["label"]
        try:
            now = datetime.fromisoformat(row["created_at"])
        except (ValueError, TypeError):
            continue
        if now.tzinfo is not None:
            # Historical handoffs use local wall time without a UTC offset.
            continue
        action, _, title = label.partition(" · ")
        ok = row["status"] == "success"
        if row["source"] == DESKTOP and row["kind"] == "connection" and ok:
            if action == "预填" and row["marker"] == "shortcut":
                # These are separate launches, displayed as a daily count, never a task.
                groups[event] = shortcuts.setdefault((now.date(), label), event)
            elif action == "预填" and row["marker"] == "start":
                # Overlapping starts for the same workflow cannot be disambiguated.
                key = _LEGACY_RESULTS.get(title, title)
                previous = pending.get(key)
                ambiguous = previous and (now - previous[0]).total_seconds() <= LIFETIME
                pending[key] = (now, None if ambiguous else event, title, False)
            elif action == "取消":
                pending.pop(_LEGACY_RESULTS.get(title, title), None)
            continue
        if row["source"] != MCP:
            continue
        key = label if row["kind"] == "write" else _LEGACY_RESULTS.get(title, title)
        if key not in pending:
            continue
        started, first, name, claimed = pending[key]
        if not first or not 0 <= (now - started).total_seconds() <= LIFETIME:
            continue
        if row["kind"] == "read" and action == "领取":
            if claimed or not ok or name != title or row["marker"] != "claim":
                pending.pop(key)
                continue
            groups[first] = groups[event] = first
            pending[key] = (started, first, name, True)
        elif claimed and ((row["kind"] == "write" and _LEGACY_RESULTS.get(name) == label)
                          or (row["kind"] == "read" and action == "交回" and name == title)):
            groups[event] = first
            if row["status"] != "failed":
                pending.pop(key)
    return groups


def _group(events, query):
    # Keep the entire chronological trace, even when the hit is an earlier step.
    if query:
        fields = [_search_text(text) for event in events for text in (
            event.get("subject"), event["label"], event["summary"], event["created_at"].replace("T", " "),
            *event["details"].values(), *event.get("lines", ())) if text]
        if not all(any(term in field for field in fields) for term in query):
            return None
    item = events[-1]
    if not item["open_in_stella"]:
        bound_links = {event["_bound_link"] for event in events if "_bound_link" in event}
        if len(bound_links) == 1:
            item["open_in_stella"] = bound_links.pop()
        elif len(item.get("line_links", ())) == 1:
            item["open_in_stella"] = item["line_links"][0]
    item.pop("_bound_link", None)
    if len(events) > 1:
        item["steps"] = [{k: event[k] for k in ("created_at", "source", "kind", "label", "summary", "status",
                          "lines", "subject", "open_in_stella", "line_links", "line_file_events", "file_event")
                          if k in event}
                         for event in events]
        # A filing job can be the final step. Only a bound receipt can retrieve task content.
        if "task_event" not in item:
            for event in reversed(events):
                if "task_event" in event:
                    item["task_event"] = event["task_event"]
                    break
        # A newly created case may differ from the case originally linked to a custom task.
        if item["category"] != "create_case":
            for event in events:
                for key in ("关联案件", "当前案件信息", "当前案号与法院"):
                    if key in event["details"]:
                        item["details"].setdefault(key, event["details"][key])
        if item["label"] == "保存案件材料" and item["status"] == "success":
            saved = [event["subject"] for event in events if event["label"] == item["label"] and event.get("subject")]
            if len(saved) > 1:
                item["subject"] = "、".join(saved)
                item["details"].pop("材料编号", None)
                item.pop("file_event", None)
    if not item.get("subject") and item["kind"] != "write" and item["details"].get("关联案件"):
        item["subject"] = item["details"].pop("关联案件")
    return item


def _bind_task(db, row_id, task, operation_key=None):
    # Standalone writes can be linked only across corrections of the same
    # per-grant, per-tool request. A handoff may itself contain several writes.
    if task or operation_key:
        key = (task.get("history_key") or _digest(task["id"])) if task else "write:" + operation_key
        linked = (task.get("case") or {}).get("case_id") if task else None
        db.execute("INSERT INTO activity_task(activity_id,task_key,case_id) VALUES (?,?,?)", (row_id, key, linked))


class Activity:
    def __init__(self, runtime, agent="WorkBuddy"):
        self.agent = agent
        self.source = MCP if agent == "WorkBuddy" else agent
        self.article_sources = ArticleSources()
        self.path = runtime / "data" / (agent.lower() + "-connector") / "activity.sqlite3"

    @contextmanager
    def db(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(self.path), timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("""CREATE TABLE IF NOT EXISTS activity (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, source TEXT NOT NULL,
                kind TEXT NOT NULL, label TEXT NOT NULL, status TEXT NOT NULL, summary TEXT NOT NULL,
                open_in_stella TEXT NOT NULL DEFAULT '', request_key TEXT UNIQUE, payload_digest TEXT,
                receipt TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS activity_task (
                activity_id INTEGER PRIMARY KEY REFERENCES activity(id) ON DELETE CASCADE,
                task_key TEXT NOT NULL, case_id INTEGER)""")
            db.execute("CREATE INDEX IF NOT EXISTS task_steps ON activity_task(task_key,activity_id)")
            db.execute("""CREATE TABLE IF NOT EXISTS recent_handoffs (
                task_key TEXT PRIMARY KEY, owner TEXT NOT NULL, created_at TEXT NOT NULL,
                kind TEXT NOT NULL, title TEXT NOT NULL)""")
            yield db

    def remember_handoff(self, view, owner):
        """Keep eight entries plus one for the history link, even before first pickup.

        Only the fixed shortcut label is retained. Never store the launch ID,
        subject, input text, material names or answer here.
        """
        try:
            with self.db() as db:
                db.execute("INSERT OR IGNORE INTO recent_handoffs VALUES (?,?,?,?,?)",
                           (_digest(view["id"]), owner, view["created_at"], view["kind"], view["title"]))
                db.execute("""DELETE FROM recent_handoffs WHERE owner=? AND rowid IN (
                    SELECT rowid FROM recent_handoffs WHERE owner=?
                    ORDER BY created_at DESC,rowid DESC LIMIT -1 OFFSET 9)""", (owner, owner))
        except (OSError, sqlite3.Error):
            LOG.warning("暂时无法记录最近任务", exc_info=True)

    def handoffs(self, live, owner):
        """Merge only verified task bindings. Never infer by title or elapsed time."""
        if not self.path.exists():
            return {}
        previous = {}
        try:
            with self.db() as db:
                if self.agent == "WorkBuddy":
                    for key, item in live.items():
                        if item["state"] == "reading":
                            step = db.execute("""SELECT activity_id,status FROM activity_task JOIN activity
                                ON activity.id=activity_id WHERE task_key=? ORDER BY activity_id DESC LIMIT 1""",
                                (key,)).fetchone()
                            if step:
                                item["step_version"] = f"{step[0]}:{step[1]}"
                records = db.execute("""SELECT task_key AS id,created_at,kind,title FROM recent_handoffs
                    WHERE owner=? ORDER BY created_at DESC,rowid DESC LIMIT 9""", (owner,)).fetchall()
                for record in records:
                    if record["id"] not in live:
                        previous[record["id"]] = dict(record, past=True, state="expired")
                # Old WorkBuddy receipts have exact bindings. Legacy Codex
                # receipts have no account binding, so leave those in history.
                if self.agent == "WorkBuddy" and len(records) < 9:
                    kinds = {v["title"]: k for k, v in {**SHORTCUTS, **CENTER_TASKS}.items()}
                    for row in db.execute("""SELECT task_key, created_at, label FROM activity_task
                        JOIN activity ON activity.id=activity_id WHERE length(task_key)=64 AND activity_id IN
                        (SELECT MIN(activity_id) FROM activity_task GROUP BY task_key)
                        ORDER BY activity_id DESC LIMIT ?""", (len(live)+9,)):
                        key = row["task_key"]
                        if key in live or key in previous:
                            continue
                        title = row["label"].partition(" · ")[2] or row["label"]
                        previous[key] = dict(id=key, title=title, kind=kinds.get(title,"custom"),
                                             created_at=row["created_at"], past=True, state="expired")
        except (OSError, sqlite3.Error):
            LOG.warning("暂时无法读取最近任务", exc_info=True)
        return previous

    def handoff_steps(self, key):
        if not self.path.exists():
            return []
        try:
            with self.db() as db:
                rows = db.execute("""SELECT created_at,label,status,summary FROM activity_task JOIN activity
                    ON activity.id=activity_id WHERE task_key=? ORDER BY activity_id DESC LIMIT 48""", (key,)).fetchall()
                steps = []
                for row in reversed(rows):
                    # Counts are safe to display. Other summaries may contain case or document titles.
                    count = re.fullmatch(r"(?:本次返回|本批命中|已调阅原件|已交回|共) \d+ [条项份页字]", row["summary"])
                    steps.append(dict(at=row["created_at"], label=row["label"], status=row["status"],
                                      count=count[0] if count else ""))
                return steps
        except (OSError, sqlite3.Error):
            LOG.warning("暂时无法读取 WorkBuddy 处理步骤", exc_info=True)
            return []

    def page(self, db, offset, limit, kind, status, category, query="", case_id=None, *, task_key=None):
        if category not in CATEGORIES:
            raise HTTPException(422, "请选择有效的业务分类。")
        if task_key is not None and (not isinstance(task_key, str) or not re.fullmatch("[a-f0-9]{64}", task_key)):
            raise HTTPException(422, "请选择有效的任务。")
        # Positive IDs identify receipts, negative IDs identify filing jobs.
        sources = []
        join = ""
        legacy = {}
        # Harness journals are per account. Do not merge unowned global filing rows into them.
        if self.agent != "Harness" and db.execute("SELECT 1 FROM main.sqlite_master WHERE name='automated_filing_jobs'").fetchone():
            prefix = self.agent.lower() + ":"
            db.create_function("wb_task", 1, lambda path: _digest(path.partition(prefix)[2]))
            sources.append(f"""SELECT -id AS event,created_at,wb_task(real_path) AS bucket,
                                     'write' AS kind,'回填立案材料' AS label
                              FROM main.automated_filing_jobs
                              WHERE real_path GLOB '{prefix}*' OR real_path GLOB 'execution:{prefix}*'""")
        if self.path.is_file():
            db.execute("ATTACH DATABASE ? AS history", (str(self.path),))
            if db.execute("SELECT 1 FROM history.sqlite_master WHERE name='activity_task'").fetchone():
                join = " LEFT JOIN history.activity_task t ON t.activity_id=a.id"
            if self.agent == "WorkBuddy" and task_key is None:
                legacy = _legacy_groups(db, join, sources[0] if sources else None)
            bucket = "COALESCE(t.task_key,a.id)" if join else "a.id"
            sources.append(f"""SELECT a.id AS event,a.created_at,{bucket} AS bucket,a.kind,a.label
                                FROM history.activity a{join}""")
        start = offset
        items = []
        if sources:
            db.create_function("wb_category", 1, _category)
            clauses, params = [], []
            where = ""
            if task_key is not None:
                where = " WHERE typeof(bucket)='text' AND bucket=?"
                params.append(task_key)
            for key, value in (("kind", kind), ("wb_category(label)", category)):
                if value != "all":
                    clauses.append(key + "=?")
                    params.append(value)
            having = " HAVING max(" + " AND ".join(clauses) + ")" if clauses else ""
            grouping = "bucket"
            if legacy:
                db.create_function("wb_group", 2, lambda event, bucket: legacy.get(event, bucket))
                grouping = "wb_group(event,bucket)"
            groups = db.execute("SELECT group_concat(event) FROM (" + " UNION ALL ".join(sources)
                                + ")" + where + " GROUP BY " + grouping + having
                                + " ORDER BY max(created_at) DESC, max(event<0) DESC, max(abs(event)) DESC, bucket", params)
            query = [term for term in map(_search_text, query.split()) if term]
            # Resolve search fields in bounded batches, only until the page is full.
            inspect = bool(query) or status != "all" or case_id is not None
            while len(items) <= limit:
                batch = groups.fetchmany(128 if inspect else limit + 1)
                if not batch:
                    break
                if not inspect and offset >= len(batch):
                    offset -= len(batch)
                    continue
                keys = [list(map(int, row[0].split(","))) for row in batch]
                keys, events = self._events(db, keys, join, case_id)
                for ids in keys:
                    ids.sort(key=lambda i: (events[i]["created_at"], i < 0, abs(i)))
                    # An earlier successful pickup does not make a failed task successful.
                    if status != "all" and events[ids[-1]]["status"] != status:
                        continue
                    item = _group([events[i] for i in ids], query)
                    if item is None:
                        continue
                    if ids[0] in legacy:
                        item["grouping"] = "prefills" if events[ids[0]]["summary"] == _SHORTCUT else "legacy"
                    if offset:
                        offset -= 1
                    else:
                        items.append(item)
                    if len(items) > limit:
                        break
        return {"items": items[:limit], "categories": CATEGORIES,
                "next_offset": start + limit if len(items) > limit else None}

    def _events(self, db, keys, join, case_id):
        records = {}
        matches = set()
        ids = [i for group in keys for i in group if i > 0]
        binding = "t.case_id AS _case_id, t.task_key" if join else "NULL AS _case_id, NULL AS task_key"
        for start in range(0, len(ids), 400):
            batch = ids[start:start + 400]
            rows = db.execute(f"""SELECT a.id,created_at,source,kind,label,status,summary,open_in_stella,receipt,
                                  {binding} FROM history.activity a{join}
                                  WHERE a.id IN ({','.join('?' * len(batch))})""", batch)
            for row in rows:
                entry = dict(row)
                bound = entry["_case_id"]
                key = entry.pop("task_key")
                if isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key):
                    entry["task_event"] = entry["id"]
                _describe(entry)
                if case_id is not None and (
                    case_id in (bound, entry["_case_id"], _linked_case(entry["open_in_stella"]))
                    or any(line.get("case_id") == case_id for line in entry.get("_lines", ()))
                ):
                    matches.add(entry["id"])
                records[entry["id"]] = entry
        # Match an exact ID on any step, then project the whole trace, including filing jobs.
        if case_id is not None:
            keys = [group for group in keys if matches.intersection(group)]
            ids = [i for group in keys for i in group if i > 0]
        for start in range(0, len(ids), 400):
            _resolve_titles(db, [records[i] for i in ids[start:start + 400]])
        jobs = [-i for group in keys for i in group if i < 0]
        if jobs:
            for job in db.execute(f"""SELECT id,created_at,real_path GLOB 'execution:*' AS enforcement,facts_json
                                      FROM main.automated_filing_jobs WHERE id IN ({','.join('?' * len(jobs))})""", jobs):
                records[-job["id"]] = _filing_item(job, self.source)
        return keys, records

    def task_key(self, event):
        # Match only an exact binding in this agent's database, never a title or timestamp.
        if type(event) is not int or not 0 < event < 2**63:
            raise HTTPException(422, "请选择有效的操作记录。")
        with self.db() as db:
            row = db.execute("SELECT task_key FROM activity_task WHERE activity_id=?", (event,)).fetchone()
        return row[0] if row else None

    def file_target(self, db, event, line=None, *, permissions):
        """Resolve only the receipt's exact file on demand. Never accept a caller-supplied path or file ID."""
        from . import case_folder_native
        from .case_automation import _folder_identity_from_db
        from .case_files import _file_sha256, _resolve_inside

        if (type(event) is not int or not 0 < event < 2**63
                or line is not None and (type(line) is not int or not 0 <= line < 150)):
            raise HTTPException(422, "请选择有效的文件记录。")
        missing = HTTPException(404, "未找到原文件，请到案件文件页核对。")
        if not self.path.is_file():
            raise missing
        db.execute("ATTACH DATABASE ? AS history", (str(self.path),))
        row = db.execute("""SELECT created_at,kind,label,status,summary,open_in_stella,receipt
                            FROM history.activity WHERE id=? AND status='success'""", (event,)).fetchone()
        if not row:
            raise missing
        record = dict(row)
        _describe(record)
        case_id = _linked_case(record["open_in_stella"])
        scope = "case_materials"
        if line is not None:
            table = _FILE_LISTS.get(record["label"])
            lines = record.get("_lines", ())
            if not table or line >= len(lines):
                raise missing
            case_id, file_id = lines[line].get("case_id"), lines[line].get("file_id")
        elif record["kind"] == "write" and "_file_id" in record:
            scope = "add_material"
            table, file_id = "case_manager_files", record["_file_id"]
        elif record["kind"] == "read" and record["label"] == "查看已索引的案件文件正文":
            match = re.fullmatch(r"记录 #([1-9][0-9]{0,17})", record["summary"])
            table, file_id = "case_manager_local_file_index", int(match[1]) if match else None
        else:
            raise missing
        if permissions.get(scope) is not True:
            raise HTTPException(403, "当前连接没有对应的案件材料权限。")
        if any(type(key) is not int or not 0 < key < 2**63 for key in (file_id, case_id)):
            raise missing
        if db.execute("""SELECT count(*) FROM main.sqlite_master WHERE type='table'
                         AND name IN ('case_manager_folder_bindings', ?)""", (table,)).fetchone()[0] != 2:
            raise missing
        # Index IDs can survive re-indexing. A newer index may describe a different file.
        stamp = "updated_at" if table == "case_manager_local_file_index" else "created_at"
        target = db.execute(f"""SELECT f.relative_path,f.sha256,b.real_path,b.device_id,b.inode,b.native_locator FROM {table} f
                JOIN case_manager_cases c ON c.id=f.case_id
                JOIN case_manager_folder_bindings b ON b.case_id=f.case_id
                WHERE f.id=? AND f.case_id=? AND {ACTIVE} AND datetime(f.{stamp})<=datetime(?)""",
                (file_id, case_id, record["created_at"])).fetchone()
        if not target or not target["sha256"]:
            raise missing
        root = Path(target["real_path"])
        try:
            if not root.is_absolute() or root.is_symlink():
                raise missing
            root = root.resolve(strict=True)
            # Match the folder binding without attempting recovery or writes in a read snapshot.
            stat = root.stat()
            inode = _folder_identity_from_db(target["inode"])
            device = _folder_identity_from_db(target["device_id"])
            if (inode and inode != stat.st_ino or not inode and device and device != stat.st_dev
                    or target["native_locator"] and not case_folder_native.matches(target["native_locator"], root, stat)):
                raise missing
            path = _resolve_inside(root, target["relative_path"], allow_root=False)
            if (path != root / target["relative_path"] or not path.is_file()
                    or _file_sha256(path) != target["sha256"]):
                raise missing
        except (HTTPException, OSError, RuntimeError, ValueError):
            raise missing from None
        return {"case_id": case_id, "path": path.relative_to(root).as_posix()}

    def log(self, source, kind, label, summary, status="success", link="", task=None, result=None, record_kind=None):
        # Monitoring a read or a completed settings action must not change its outcome.
        try:
            lines = _read_lines(result, record_kind, task) if result else []
            receipt = json.dumps({"lines": lines}, ensure_ascii=False) if lines else None
            with self.db() as db:
                row = db.execute(
                    """INSERT INTO activity(created_at,source,kind,label,status,summary,open_in_stella,receipt)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (datetime.now().isoformat(timespec="seconds"), source, kind, label, status, summary[:240], link, receipt),
                )
                _bind_task(db, row.lastrowid, task)
                if row.lastrowid % 100 == 0:
                    db.execute("""DELETE FROM activity WHERE request_key IS NULL AND id < (
                        SELECT id FROM activity WHERE request_key IS NULL ORDER BY id DESC LIMIT 1 OFFSET 4999
                    )""")
        except (OSError, sqlite3.Error):
            LOG.warning("WorkBuddy 操作摘要保存失败", exc_info=True)

    def write(self, token, name, arguments, action, task=None):
        label = WRITE_LABELS[name]
        request_id = arguments.get("request_id")
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,100}", request_id):
            self.log(self.source, "write", label, "缺少有效的操作编号", "failed")
            raise HTTPException(422, "请提供本次操作的 request_id，重试时沿用原值。")
        payload = {key: value for key, value in arguments.items() if key != "request_id"}
        key, digest = _digest([token, name, request_id]), _digest(payload)
        # Reserve before touching business data. An interrupted call is never blindly replayed.
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT * FROM activity WHERE request_key=?", (key,)).fetchone()
            if previous:
                if previous["payload_digest"] != digest:
                    raise HTTPException(409, "同一操作编号的内容发生变化，请为新指令使用新编号。")
                if previous["status"] == "success":
                    return {**json.loads(previous["receipt"]), "replayed": True}
                raise HTTPException(409, "该操作已提交，请在任务联系中心查看原记录，避免重复新增。")
            row_id = db.execute(
                """INSERT INTO activity(created_at,source,kind,label,status,summary,request_key,payload_digest)
                   VALUES (?,?,'write',?,'running','正在执行，若连接中断请核对实际记录',?,?)""",
                (datetime.now().isoformat(timespec="seconds"), self.source, label, key, digest),
            ).lastrowid
            _bind_task(db, row_id, task, key)
        try:
            if name == "stella_create_article":
                result = self.article_sources.run(key, payload, action)
                if result.get("analysis_required"):
                    # A preview is a read. Release the write reservation without
                    # persisting source text, its URL or the analysis request.
                    with self.db() as db:
                        db.execute("""UPDATE activity SET kind='read',label='读取待收录原文',status='success',
                                      summary='已提取原文，等待分析',request_key=NULL,payload_digest=NULL
                                      WHERE id=? AND status='running'""", (row_id,))
                    return result
                self.article_sources.discard(key)
            else:
                result = action(name, payload)
        except Exception as exc:
            # The business operation may have committed before raising. Keep the reservation.
            code = exc.status_code if isinstance(exc, HTTPException) else 500
            with self.db() as db:
                # Only pre-write validation may release an operation ID for correction.
                retryable = name in ("stella_create_case", "stella_create_article") and code == 422
                db.execute("""UPDATE activity SET status='failed',summary=?,
                              request_key=CASE WHEN ? THEN NULL ELSE request_key END WHERE id=?""",
                           (ERRORS.get(code, "执行异常，请核对实际记录") + f"（{code}）", retryable, row_id))
            raise
        receipt = {field: result[field] for field in ("id", "case_id", "open_in_stella") if field in result}
        if name in ("stella_create_case", "stella_create_article") and result.get("saved_fields"):
            receipt["saved_fields"] = result["saved_fields"]
        receipt["activity_id"] = row_id
        title = " ".join(str(result.get("title") or "").split())[:240]
        summary = f"{title} · #{result['id']}"
        if name == "stella_create_article" and receipt.get("saved_fields"):
            fields = receipt["saved_fields"]
            if "智能目录" in fields:
                body = "网页原格式" if fields.get("网页原格式") else "纯文本"
                summary += f" · {body} · {self.agent} 目录 {fields['智能目录']} 项"
            summary += f" · {self.agent} 摘要 · 关联知识 {fields['关联知识']} 条 · 核验引文 {fields['原文依据']} 处"
        elif receipt.get("saved_fields"):
            details = "、".join(f"{k} {n}" if n > 1 else k
                               for k, n in receipt["saved_fields"].items() if n and k != "案件名称")
            summary += " · " + (details or "仅保存案件名称")
        with self.db() as db:
            db.execute("""UPDATE activity SET status='success',summary=?,open_in_stella=?,receipt=? WHERE id=?""",
                       (summary, result["open_in_stella"], json.dumps(receipt), row_id))
        return receipt


async def log_skill_request(request, call_next, activity):
    # A legacy Skill identifies itself via its HTTP client. This label conveys no permissions.
    if (not request.url.path.startswith("/api/") or request.url.path.startswith("/api/workbuddy/")
            or not request.headers.get("authorization", "").startswith("Basic ")
            or "origin" in request.headers or "sec-fetch-site" in request.headers
            or not is_direct_local_request(request)):
        return await call_next(request)
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        path = getattr(request.scope.get("route"), "path", "")
        method = request.method
        read = method in {"GET", "HEAD"} or path in {
            "/api/national-laws/search", "/api/fada-ask", "/api/interest-calculator/recognize",
            "/api/articles/{article_id}/export.docx",
        }
        label = SKILL_ROUTES.get(path) if read or path == "/api/case-library/search" else None
        if path == "/api/articles" and request.query_params.get("pin_scope") == "workbuddy:recent":
            label = "查看最近收录的文章"
        link = ""
        if path == "/api/articles/{article_id}" and read and status == 200:
            article_id = request.path_params.get("article_id")
            if str(article_id).isdecimal():
                link = f"/?open_article={article_id}"
        await run_in_threadpool(activity.log, SKILL, "read" if read else "write",
                                label or ("技能查询" if read else "技能操作"),
                                f"本机接口响应 HTTP {status}", "success" if status < 400 else "failed", link)

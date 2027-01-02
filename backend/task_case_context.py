"""Reuse only the lawyer's selected reviews, backed by this task's current case originals."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json

from fastapi import HTTPException

from .case_workflows import CaseWorkflowService, case_folder_lock
from .evidence_semantics import support_gap
from .workbuddy_tasks import _check

LIMIT = 60
TOOL_LABELS = {
    "search_laws": "检索本地法规", "check_claim": "核对事实和引文", "reviewed": "调阅已确认记录",
    "verify_article": "核对知识库引文", "preview_draft": "检查文书结构",
}


def _key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _creation(job):
    # Native records carry UTC. Existing desktop deliveries use local wall time.
    try:
        stamp = datetime.fromisoformat(job.get("timeline_created_at") or job["created_at"])
        return stamp.timestamp()
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        return None


def _candidates(service, scope, by_path):
    """Resolve replacements before filtering confirmations. Never fall back to a rejected row."""
    facts, timelines, versions, candidates = {}, {}, {}, []

    def cover(index, subject, stamp, identity):
        old = index.get(subject)
        if old is None or stamp is None or old[0] is not None and stamp > old[0]:
            index[subject] = (stamp, identity if stamp is not None else None)
        elif stamp == old[0]:
            # Two records written within the same second or repeated claims are ambiguous.
            index[subject] = (stamp, None)

    with service.lock, case_folder_lock:
        for key in service.task_records(scope.root):
            try:
                job = service._read_task(scope.root, scope.case_id, key, resolve_parties=False)
            except HTTPException as exc:
                if exc.status_code not in (404, 409):
                    raise
                continue
            # Evidence plans copy another task's results and cannot authorize their reuse.
            kind = job.get("kind")
            if (kind not in ("timeline", "fact_check") or job.get("owner_task")
                    or job.get("status") != "completed" or job.get("id") != key):
                continue
            timeline = kind == "timeline"
            stamp = _creation(job)
            revision = job.get("revision")
            if timeline:
                versions[key] = (revision, job.get("parent_timeline_id"), job.get("parent_revision"))
                # Keep coverage even after the last event has been permanently removed.
                paths = {s["path"] for s in job.get("sources", [])
                         if isinstance(s, dict) and isinstance(s.get("path"), str)}
                paths.update(p for p in job.get("inherited_paths", []) if isinstance(p, str))
            for row in job.get("timeline_events" if timeline else "results", []):
                if not isinstance(row, dict):
                    continue
                claim = row.get("description" if timeline else "claim")
                refs = row.get("evidence") or []
                if not isinstance(refs, list) or not all(isinstance(r, dict) for r in refs):
                    refs = []
                if timeline:
                    paths.update(r.get("path") for r in refs if isinstance(r.get("path"), str))
                if not isinstance(claim, str) or not claim.strip():
                    continue
                if not timeline:
                    cover(facts, _key(claim.strip()), stamp, key)
                if (stamp is None or type(revision) is not int or not refs or len(refs) > 12
                        or row.get("review_status") != "confirmed" or row.get("manual_unverified")
                        or row.get("verification_note") or row.get("date_warning") and row.get("date_text")
                        or not timeline and (row.get("statement_type") != "fact" or
                                             row.get("status") not in ("supported", "contradicted"))
                        or any(not isinstance(r.get("path"), str) or r["path"] not in by_path for r in refs)):
                    continue
                candidates.append((stamp, key, revision, timeline, claim, row))
            if timeline:
                for path in paths.intersection(by_path):
                    cover(timelines, path, stamp, key)

    def current_lineage(key):
        seen = set()
        while key:
            if key in seen or key not in versions:
                return False
            seen.add(key)
            _, key, expected = versions[key]
            if key and (key not in versions or versions[key][0] != expected):
                return False
        return True

    for stamp, key, revision, timeline, claim, row in sorted(candidates, key=lambda v: v[0], reverse=True):
        if timeline:
            # If the very same statement was checked, use its explicit decision (including withdrawal).
            if (_key(claim.strip()) in facts or not current_lineage(key)
                    or any(timelines[r["path"]][1] != key for r in row["evidence"])):
                continue
        elif facts[_key(claim.strip())][1] != key:
            continue
        yield key, revision, timeline, claim, row


def reviewed_rows(scope, get_db):
    """Read existing case records on explicit request. Never search agent histories."""
    _check(scope and scope.case_id, "请先选择本案原件。", 403)
    scope.verify(get_db)
    service = CaseWorkflowService(get_db, None, None)
    by_path = {entry.relative: entry for entry in scope.entries.values()
               if entry.relative.partition("/")[0] not in scope.folders}
    rows, hashes, seen = [], {}, set()
    for job_id, revision, timeline, claim, row in _candidates(service, scope, by_path):
        refs = row["evidence"]
        sources = []
        for ref in refs:
            path = ref.get("path")
            item = by_path.get(path)
            if (not item or ref.get("source_kind") == "external_file" or ref.get("verified") is False
                    or ref.get("vision") or ref.get("ocr") or ref.get("scan")
                    or not ref.get("sha256") or not isinstance(ref.get("quote"), str) or not ref["quote"].strip()):
                break
            if path not in hashes:
                scope.verify(get_db, item)
                try:
                    hashes[path] = service.source(scope.root, path)[1]["sha256"]
                except HTTPException as exc:
                    if exc.status_code not in (404, 409, 413, 422):
                        raise
                    hashes[path] = None
                scope.verify(get_db, item)
            if hashes[path] != ref["sha256"]:
                break
            sources.append(dict(file_id=item.number, locator=str(ref.get("locator") or "")[:150]))
        else:
            # Old confirmations predate currency, party and performance checks.
            if (timeline or row["status"] == "supported") and support_gap(
                    claim, [(ref["quote"], ref["quote"]) for ref in refs]):
                continue
            decision = "已确认事件" if timeline else ("确认存在反证" if row["status"] == "contradicted" else "确认初核支持")
            data = dict(decision=decision, statement=claim, sources=sources,
                        date=row.get("date_text", "") if timeline else "", note=row.get("review_note") or "")
            if len(json.dumps(data, ensure_ascii=False)) > 5400 or _key(data) in seen:
                continue
            seen.add(_key(data))
            identity = _key([scope.case_id, job_id, revision, row.get("id"), refs, data])
            rows.append(dict(key=identity, **data))
            if len(rows) == LIMIT:
                break
    scope.verify(get_db)
    return rows


def selected_reviews(scope, get_db, keys):
    _check(isinstance(keys, list) and 1 <= len(keys) <= LIMIT and all(isinstance(k, str) for k in keys)
           and len(set(keys)) == len(keys), "请重新勾选本案复核记录。")
    rows = {row["key"]: row for row in reviewed_rows(scope, get_db)}
    _check(all(key in rows for key in keys), "复核记录或引用原件已变化，请重新选择。", 409)
    return [{k: v for k, v in rows[key].items() if k != "key"} for key in keys]


def allow_laws(task, permissions):
    if task.get("case_only") or not permissions.get("knowledge"):
        return False
    if task.get("kind") == "research":
        return True
    if task.get("kind") == "study":
        return "knowledge" in task["study"]["sources"]
    return task.get("kind") == "custom" and not task.get("selected_articles")


def actions(task, permissions):
    if task.get("organizer_id") or task["kind"] not in ("custom", "study", "research"):
        return []
    available = ["preview_draft"]
    if task.get("materials"):
        available.append("check_claim")
    if task.get("review_keys"):
        available.append("reviewed")
    if allow_laws(task, permissions):
        available.append("search_laws")
        if permissions.get("article_details"):
            available.append("verify_article")
    return available


def use_tool(task, args, get_db, plain_text, render_study, permissions):
    action = args["action"]
    _check(action in actions(task, permissions), "本次未授权该项工具。", 403)
    fields = {"search_laws": {"query", "page"}, "reviewed": {"offset"}, "check_claim": {"claim", "evidence"},
              "verify_article": {"article_id", "quote", "case_number"}, "preview_draft": {"text", "page"}}
    _check(not set(args) - {"task_id", "action"} - fields[action], "请仅提供本次操作所需的参数。")
    scope = task.get("materials")
    if scope:
        scope.verify(get_db)
    if action == "reviewed":
        keys = task["review_keys"]
        offset = args.get("offset", 0)
        _check(type(offset) is int and 0 <= offset < len(keys), "复核记录位置无效。")
        rows = selected_reviews(scope, get_db, keys)
        return dict(items=rows[offset:offset+8], total=len(rows),
                    next_offset=offset+8 if offset+8 < len(rows) else None,
                    note="律师复核记录仅供参考，反证指向争议事实，勿当作已证实的陈述。原件另按 file_id 调阅。")
    if action == "check_claim":
        from .task_case_output import check_claim
        claim, refs = args.get("claim"), args.get("evidence")
        _check(isinstance(claim, str) and 0 < len(claim.strip()) <= 4000 and isinstance(refs, list)
               and 1 <= len(refs) <= 12 and all(isinstance(r, dict) and set(r) == {"file_id", "page", "quote"}
               and type(r["file_id"]) is int and type(r["page"]) is int and r["page"] > 0
               and isinstance(r["quote"], str) and 0 < len(r["quote"]) <= 1200 for r in refs),
               "请填写事实及材料编号、页码和逐字引句。")
        _check(all(r["file_id"] in task["opened"] for r in refs), "请先调阅本次引用的原件。", 403)
        return check_claim(task, get_db, claim, refs)
    if action == "search_laws":
        from .task_legal_tools import search_laws
        return search_laws(get_db, args.get("query"), args.get("page", 1))
    if action == "verify_article":
        from .task_legal_tools import verify_article
        aid = args.get("article_id")
        _check(type(aid) is int and ("article_text", aid) in task.get("matches", ()),
               "仅能核对本次检索命中的知识库文章。", 403)
        return verify_article(get_db, plain_text, aid, args.get("quote"), args.get("case_number", ""))
    from .task_legal_tools import preview_draft
    return preview_draft(task, render_study, args.get("text"), args.get("page", 1))

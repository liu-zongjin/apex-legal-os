"""Write hearings, todos and case notes from manually confirmed or automatic SMS."""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from typing import Any, Callable, Dict, Iterable, List, Optional

from fastapi import HTTPException

from .judicial_automation import automation_enabled, record_hearing_notice
from .judicial_inbox import _json, _loads, _now
from .judicial_sms_parsing import _norm, extract_fields, normalize_case_no


def refresh_saved_schedule(message: Dict[str, Any], extracted: Dict[str, Any]) -> bool:
    if (
        not extracted.get("hearing_schedule_change")
        and (extracted.get("category") or message.get("category")) in {"变更/取消", "开庭/庭询/听证"}
        and message.get("raw_body")
    ):
        # Older confirmed messages cannot be reanalyzed in the drawer.
        # Refresh their schedule suggestion from the saved text without writing case records.
        received_at = message.get("received_at") or ""
        refreshed = extract_fields(
            message["raw_body"], received_at,
            allow_inferred_year=not str(message.get("service") or "").startswith("manual-") or bool(received_at),
        )
        if refreshed.get("hearing_schedule_change"):
            extracted.update({key: refreshed[key] for key in (
                "hearing_schedule_change", "event_at", "datetimes", "event_type",
            )})
            return True
    return False


def default_destinations(category: str, extracted: Dict[str, Any]) -> List[str]:
    schedule_change = extracted.get("hearing_schedule_change")
    if schedule_change == "unscheduled":
        return ["ledger"]
    if extracted.get("event_at") and (schedule_change == "rescheduled" or category == "开庭/庭询/听证"
            or (category == "调解/谈话/询问" and extracted.get("event_type") == "询问")):
        return ["hearing", "ledger"]
    if extracted.get("event_at") and category in {"举证/答辩/补正期限", "上诉/异议/复议期限"}:
        return ["todo"]
    return ["ledger"]


def future_event(value: str) -> bool:
    try:
        return dt.datetime.fromisoformat(value).replace(tzinfo=None) > dt.datetime.now()
    except ValueError:
        return False


def is_future_arbitration_hearing(fields: Dict[str, Any]) -> bool:
    return bool(
        re.search(r"仲裁(?:委员会|院|委)$", fields.get("institution") or "")
        and fields.get("category") == "开庭/庭询/听证" and fields.get("event_type") == "开庭"
        and not fields.get("hearing_schedule_change") and len(fields.get("datetimes") or []) == 1
        and future_event(fields.get("event_at") or "")
    )


class JudicialMessageOutputs:
    def __init__(self, get_db: Callable[[], Any], callbacks: Dict[str, Callable[..., Any]]):
        self.get_db = get_db
        self.callbacks = callbacks

    def add_archived_arbitration_hearing(self, conn, document, case_id, text):
        message = conn.execute(
            "SELECT * FROM case_manager_judicial_messages WHERE id=? AND matched_case_id=? AND is_deleted=0",
            (document["message_id"], case_id),
        ).fetchone()
        if not message or not automation_enabled(conn, "sms_write"):
            return []
        fields = extract_fields(text, document.get("received_at") or "", allow_inferred_year=False)
        fields["institution"] = fields.get("institution") or document.get("institution") or ""
        if not is_future_arbitration_hearing(fields):
            return []
        numbers = set(fields.get("case_numbers") or [])
        saved_numbers = conn.execute("SELECT case_no FROM case_manager_case_numbers WHERE case_id=?", (case_id,)).fetchall()
        matched = numbers & {normalize_case_no(row["case_no"]) for row in saved_numbers}
        if len(matched) != 1:
            return []
        fields["case_no"] = matched.pop()
        if conn.execute("SELECT 1 FROM case_manager_message_links WHERE message_id=? AND target_type='hearing'", (document["message_id"],)).fetchone():
            return []
        return self.create_outputs(conn, dict(message), case_id, "开庭/庭询/听证", ["hearing", "ledger"], fields, "auto")

    def sync_output_calendar(self, kind: str, item_id: int) -> None:
        callback = self.callbacks.get("auto_sync_if_enabled")
        if callback:
            try:
                callback(kind, item_id, force=kind == "todo")
            except Exception as exc:
                print(f"[judicial-messages] calendar sync failed for {kind} {item_id}: {exc}")

    def trusted_sender(self, sender: str, institution: str) -> bool:
        with self.get_db() as conn:
            row = conn.execute("SELECT * FROM case_manager_trusted_senders WHERE sender=? AND verified=1", (sender,)).fetchone()
        if not row:
            return False
        expected = _norm(row["institution"])
        return not expected or bool(institution and (expected in institution or institution in expected))

    def create_outputs(self, conn: Any, message: Dict[str, Any], case_id: int, category: str, destinations: Iterable[str], fields: Dict[str, Any], creation_mode: str) -> List[Dict[str, Any]]:
        case = conn.execute("SELECT * FROM case_manager_cases WHERE id=? AND COALESCE(source_status,'active')='active'", (case_id,)).fetchone()
        if not case:
            raise HTTPException(status_code=404, detail="关联案件不存在或已结案")
        stamp = _now(); links: List[Dict[str, Any]] = []
        extracted = _loads(message.get("extracted_json"), {})
        if refresh_saved_schedule(message, extracted) and creation_mode == "manual":
            conn.execute("UPDATE case_manager_judicial_messages SET extracted_json=? WHERE id=?", (_json(extracted), message["id"]))
        title = _norm(fields.get("title")) or _norm(case["title"])
        summary = _norm(fields.get("summary")) or extracted.get("summary") or _norm(message.get("raw_body"))[:180]
        submitted_event_at = _norm(fields.get("event_at"))
        event_at = submitted_event_at or extracted.get("event_at") or ""
        location = _norm(fields.get("location")) or extracted.get("location") or ""
        event_type = _norm(fields.get("event_type")) or extracted.get("event_type") or category
        case_no = _norm(fields.get("case_no")) or next(iter(_loads(message.get("case_numbers_json"), [])), "")
        institution = _norm(fields.get("institution")) or message.get("institution") or ""
        source_key = hashlib.sha256(f"judicial-message|{message['id']}".encode()).hexdigest()
        for target_type in dict.fromkeys(destinations):
            if target_type not in {"hearing", "todo", "ledger", "memo"}:
                continue
            existing = conn.execute("SELECT target_id,creation_mode FROM case_manager_message_links WHERE message_id=? AND target_type=?", (message["id"], target_type)).fetchone()
            if existing and target_type != "hearing":
                links.append({"target_type": target_type, "target_id": int(existing["target_id"])})
                continue
            if target_type == "hearing":
                hearing_at = event_at.replace("T", " ", 1)
                if existing:
                    target_id = int(existing["target_id"])
                    hearing = conn.execute("SELECT case_id,hearing_at FROM case_manager_hearings WHERE id=?", (target_id,)).fetchone()
                    if hearing:
                        if hearing["case_id"] != case_id:
                            raise HTTPException(status_code=409, detail="这条短信已在其他案件写入开庭提醒，请核对关联案件")
                        previous_at = _norm(hearing["hearing_at"]).replace("T", " ", 1)[:16]
                        if creation_mode == "manual" and existing["creation_mode"] != "existing" and submitted_event_at and hearing_at[:16] != previous_at:
                            conn.execute("UPDATE case_manager_hearings SET hearing_at=?,updated_at=? WHERE id=?", (hearing_at, stamp, target_id))
                            self.callbacks["sync_hearing_to_case_ledger"](conn, target_id)
                        links.append({"target_type": target_type, "target_id": target_id})
                        continue
                    # A reminder deleted from its own list can be recreated from the SMS.
                    conn.execute("DELETE FROM case_manager_message_links WHERE message_id=? AND target_type='hearing'", (message["id"],))
                if not hearing_at:
                    raise HTTPException(status_code=400, detail="创建开庭记录需要明确时间")
                same_time = conn.execute(
                    """SELECT id,case_no,created_at FROM case_manager_hearings WHERE case_id=?
                       AND SUBSTR(REPLACE(REPLACE(hearing_at,'T',' '),'/','-'),1,16)=? ORDER BY id""",
                    (case_id, hearing_at.replace("/", "-")[:16]),
                ).fetchall()
                matching_number = normalize_case_no(case_no)
                duplicate = next((item for item in same_time if normalize_case_no(item["case_no"]) == matching_number), None)
                if not duplicate and len(same_time) == 1 and (not matching_number or not normalize_case_no(same_time[0]["case_no"])):
                    duplicate = same_time[0]
                if duplicate:
                    # Preserve reminders created from another SMS, a court scan or the manual form.
                    conn.execute(
                        """INSERT INTO case_manager_message_links
                           (message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                           VALUES (?,?,'hearing',?,'existing',?,?)""",
                        (message["id"], case_id, int(duplicate["id"]), duplicate["created_at"], stamp),
                    )
                    links.append({"target_type": target_type, "target_id": int(duplicate["id"])})
                    continue
                cur = conn.execute(
                    """INSERT INTO case_manager_hearings(case_id,title,reminder_type,hearing_at,location,case_no,court,court_contact,party_contact,notes,created_at,updated_at,source_key)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (case_id,title,event_type or "开庭",hearing_at,location,case_no,institution,"","",f"来源：司法短信\n{summary}",stamp,stamp,source_key),
                ); target_id = int(cur.lastrowid)
                self.callbacks["sync_hearing_to_case_ledger"](conn, target_id)
                if creation_mode == "auto":
                    record_hearing_notice(conn, source="judicial_sms", hearing_id=target_id)
            elif target_type == "todo":
                if not event_at: raise HTTPException(status_code=400, detail="创建待办需要明确提醒或截止时间")
                cur = conn.execute(
                    """INSERT INTO case_manager_todos(case_id,title,todo_title,remind_at,notes,status,created_at,updated_at,source_key)
                       VALUES (?,?,?,?,?,'pending',?,?,?)""",
                    (case_id,title,event_type or category,event_at,f"来源：司法短信\n{summary}",stamp,stamp,source_key),
                ); target_id = int(cur.lastrowid)
            elif target_type == "ledger":
                project_id = self.callbacks["ensure_case_research_project"](conn, case_id)
                cur = conn.execute(
                    """INSERT INTO research_case_ledgers(project_id,title,content,happened_at,source_type,source_id,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (project_id,f"司法短信：{category}",f"机构：{institution}\n案号：{case_no}\n事项：{summary}\n\n原短信：\n{message.get('raw_body') or ''}",message.get("received_at") or stamp,"case_manager_sms",message["id"],stamp,stamp),
                ); target_id = int(cur.lastrowid)
            else:
                project_id = self.callbacks["ensure_case_research_project"](conn, case_id)
                markdown = f"## 事项摘要\n\n{summary}\n\n## 原短信\n\n{message.get('raw_body') or ''}\n\n- 来源机构：{institution}\n- 接收时间：{message.get('received_at') or ''}\n- 案号：{case_no}"
                cur = conn.execute(
                    """INSERT INTO research_memos(project_id,title,question,markdown,sources_json,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?)""",
                    (project_id,f"司法短信备忘：{category}",summary,markdown,_json([{"type":"judicial_message","id":message["id"]}]),stamp,stamp),
                ); target_id = int(cur.lastrowid)
            conn.execute(
                """INSERT INTO case_manager_message_links(message_id,case_id,target_type,target_id,creation_mode,target_created_at,created_at)
                   VALUES (?,?,?,?,?,?,?)""", (message["id"],case_id,target_type,target_id,creation_mode,stamp,stamp),
            )
            links.append({"target_type": target_type, "target_id": target_id})
        self.callbacks["add_audit_log"](conn,case_id,"judicial_message",int(message["id"]),"created",f"{('短信自动创建' if creation_mode == 'auto' else '确认司法短信')}：{category}",{}, {"短信": summary}, {"短信":"事项"})
        return links

    def strict_auto_allowed(self, message: Dict[str, Any], extracted: Dict[str, Any], local_case_id: Optional[int], match_mode: str, ai: Dict[str, Any]) -> bool:
        category = extracted.get("category") or ""
        event_type = extracted.get("event_type") or ""
        time_sensitive = category in {"开庭/庭询/听证", "举证/答辩/补正期限", "上诉/异议/复议期限"} or (category == "调解/谈话/询问" and event_type == "询问")
        event_at = extracted.get("event_at") or ""
        future = future_event(event_at)
        return bool(
            time_sensitive and future and local_case_id and match_mode == "exact_unique"
            and self.trusted_sender(message.get("sender") or "", extracted.get("institution") or "")
            and ai and not (ai.get("conflicts") or [])
            and ai.get("category") == category and int(ai.get("case_id") or 0) == int(local_case_id)
            and _norm(ai.get("event_at")).replace("T", " ")[:16] == _norm(event_at).replace("T", " ")[:16]
            and int(ai.get("category_confidence") or 0) == 100 and int(ai.get("case_confidence") or 0) == 100
        )

    def promote_suggested_message(self, message: Dict[str, Any]) -> bool:
        message_id = int(message["id"])
        case_id = int(message.get("suggested_case_id") or 0)
        category = message.get("category") or ""
        if not case_id or not category or message.get("decision_mode") == "manual" or str(message.get("service") or "").startswith("manual-"):
            return False
        candidates = _loads(message.get("candidate_cases_json"), [])
        ai = _loads(message.get("analysis_json"), {})
        exact = len(candidates) == 1 and candidates[0].get("reasons") == ["案号唯一精确匹配"]
        if not exact and (ai.get("conflicts") or any("案号对应多个在办案件" in item.get("reasons", []) for item in candidates)):
            return False
        extracted = _loads(message.get("extracted_json"), {})
        local = extract_fields(message.get("raw_body") or "", message.get("received_at") or "")
        hearing = is_future_arbitration_hearing(local)
        strict = self.strict_auto_allowed(message, extracted, case_id, "exact_unique" if exact else "", ai)
        destinations = []
        if hearing:
            destinations = ["hearing", "ledger"]
            extracted.update({key: local[key] for key in ("event_at", "location", "event_type")})
        elif strict:
            destinations = ["hearing" if category in {"开庭/庭询/听证", "调解/谈话/询问"} else "todo"]
        stamp = _now()
        with self.get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not automation_enabled(conn, "sms_write"):
                return False
            latest = conn.execute("SELECT * FROM case_manager_judicial_messages WHERE id=? AND is_deleted=0", (message_id,)).fetchone()
            if not latest or latest["workflow_status"] != "suggested" or latest["decision_mode"] == "manual" or latest["suggested_case_id"] != case_id:
                return False
            kind = conn.execute("SELECT case_kind FROM case_manager_cases WHERE id=? AND COALESCE(source_status,'active')='active'", (case_id,)).fetchone()
            if not kind:
                return False
            if strict and kind["case_kind"] == "series_child" and "ledger" not in destinations:
                destinations.append("ledger")
            links = self.create_outputs(conn, dict(latest), case_id, category, destinations, extracted, "auto") if destinations else []
            conn.execute(
                """UPDATE case_manager_judicial_messages SET matched_case_id=?,workflow_status='auto_written',
                   decision_mode='auto',confirmed_at=?,updated_at=? WHERE id=?""",
                (case_id, stamp, stamp, message_id),
            )
            conn.commit()
        for link in links:
            if link["target_type"] in {"hearing", "todo"}:
                self.sync_output_calendar(link["target_type"], link["target_id"])
        return True

    def process_saved_suggestions(self) -> int:
        with self.get_db() as conn:
            if not automation_enabled(conn, "sms_write"):
                return 0
            suggestions = conn.execute(
                """SELECT m.* FROM case_manager_judicial_messages m
                   JOIN case_manager_cases c ON c.id=m.suggested_case_id
                   WHERE m.workflow_status='suggested' AND m.decision_mode<>'manual' AND m.is_deleted=0
                     AND m.source_rowid>0 AND m.service NOT LIKE 'manual-%' AND m.category<>''
                     AND COALESCE(c.source_status,'active')='active'
                     AND m.candidate_cases_json NOT LIKE '%案号对应多个在办案件%'
                     AND COALESCE(json_array_length(m.analysis_json,'$.conflicts'),0)=0
                   ORDER BY m.received_at DESC,m.id DESC LIMIT 40""",
            ).fetchall()
        return sum(self.promote_suggested_message(dict(message)) for message in suggestions)

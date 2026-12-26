"""Conversation history, case linkage and reconstruction of exportable messages."""

from __future__ import annotations

import datetime
import json
from typing import Any, Callable, NamedTuple, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

from . import ai_context


class AIAskMessagePayload(BaseModel):
    id: str
    role: str
    content: str
    sources: Any = None
    citedSources: Any = None
    reasoning: str = ""
    isReasoningModel: bool = False
    model: str = ""
    askContext: Any = None
    caseLink: Any = None
    researchQuestionId: Optional[int] = None
    strategyVersionId: Optional[int] = None
    strategyVersion: str = ""
    strategyDecision: Any = None
    ts: int = 0


class AIAskHistoryPayload(BaseModel):
    history_key: str
    context: Any = None
    records: list = []
    version: Optional[int] = None


class AIAskHistoryCasePayload(BaseModel):
    history_key: str
    case_id: int


def _validate_ai_ask_history_key(value: str) -> str:
    key = (value or "").strip()
    if not key.startswith("ask_history_") or len(key) > 500:
        raise HTTPException(status_code=400, detail="问答历史标识无效")
    return key


class HistoryRoutes(NamedTuple):
    router: APIRouter
    get_ai_ask_history: Callable
    save_ai_ask_history: Callable
    file_ai_ask_history_case: Callable
    delete_ai_ask_history: Callable
    load_ai_ask_export: Callable


def create_router(get_db) -> HistoryRoutes:
    router = APIRouter()

    @router.get("/api/ai-ask/history")
    def get_ai_ask_history():
        """统一数据库中的 AI增强历史；浏览器仅保留当前页面的内存缓存。"""
        conn = get_db()
        # 空会话没有可恢复内容，清理旧版本遗留的空记录，避免历史接口持续返回无效条目。
        conn.execute(
            """
        DELETE FROM ai_ask_conversations
        WHERE NOT EXISTS (
            SELECT 1 FROM ai_ask_messages m
            WHERE m.conversation_id = ai_ask_conversations.id
        )
        """
        )
        conn.commit()
        conversations = conn.execute(
            """SELECT h.*, c.id AS existing_case_id, c.title AS filed_case_title
           FROM ai_ask_conversations h LEFT JOIN case_manager_cases c ON c.id=h.filed_case_id
           ORDER BY h.updated_at DESC, h.id DESC"""
        ).fetchall()
        result = []
        for conversation in conversations:
            try:
                context = json.loads(conversation["context_json"] or "null")
            except (TypeError, ValueError):
                context = None
            rows = conn.execute(
                """
            SELECT m.*, c.title AS case_title, rp.id AS linked_project_id
            FROM ai_ask_messages m
            LEFT JOIN case_manager_cases c ON c.id=m.case_id
            LEFT JOIN research_project_questions rq ON rq.id=m.research_question_id
            LEFT JOIN research_projects rp ON rp.id=rq.project_id
            WHERE m.conversation_id=?
            ORDER BY m.created_at_ms, m.id
            """,
                (conversation["id"],),
            ).fetchall()
            # The drive selection belongs to the conversation, never to the model's message history.
            message_context = context
            if isinstance(context, dict) and "quarkScope" in context:
                message_context = {k: v for k, v in context.items() if k != "quarkScope"} or None
            records = []
            for row in rows:
                item = {
                    "id": row["id"],
                    "role": row["role"],
                    "content": row["content"],
                    "sources": json.loads(row["sources_json"] or "null"),
                    "citedSources": json.loads(row["cited_sources_json"] or "null"),
                    "reasoning": row["reasoning"] or None,
                    "isReasoningModel": bool(row["is_reasoning_model"]),
                    "model": row["model"] or "",
                    "askContext": message_context,
                    "researchQuestionId": row["research_question_id"],
                    "strategyVersionId": row["strategy_version_id"],
                    "strategyVersion": row["strategy_version"] or "",
                    "strategyDecision": json.loads(row["strategy_decision_json"] or "null"),
                    "ts": int(row["created_at_ms"] or 0),
                }
                if row["role"] == "ai":
                    from .ai_artifacts import extract_artifacts
                    item["artifacts"] = extract_artifacts(row["content"])
                if row["case_id"]:
                    item["caseLink"] = {
                        "caseId": int(row["case_id"]),
                        "caseTitle": row["case_title"] or "未命名案件",
                        "projectId": row["linked_project_id"],
                    }
                meta = ai_context.one(conn,'SELECT * FROM ai_context_messages WHERE message_id=?',(row['id'],))
                if meta and meta['request_id']:
                    item['requestId'] = meta['request_id']
                item['contextEligible'] = bool(meta and meta['eligible'])
                item['noMemory'] = bool(meta and meta['no_memory'])
                item['contextUsage'] = json.loads(meta['usage_json']) if meta else None
                if isinstance(item['contextUsage'], dict):
                    item['contextUsage'].pop('_origin_scope', None)
                    item['contextUsage'] = item['contextUsage'] or None
                if isinstance(item['contextUsage'], dict) and 'task_cost' in item['contextUsage']:
                    item['taskCost'] = item['contextUsage'].pop('task_cost')
                    item['contextUsage'] = item['contextUsage'] or None
                records.append(item)
            result.append({
                "history_key": conversation["history_key"],
                "context": context,
                "records": records,
                "filed_case": ({
                    "caseId": conversation["existing_case_id"],
                    "caseTitle": conversation["filed_case_title"] or "未命名案件",
                } if conversation["existing_case_id"] else None),
                "updated_at": conversation["updated_at"],
                "version": (conn.execute('SELECT history_version FROM ai_context_conversations WHERE history_key=?',(conversation['history_key'],)).fetchone() or [0])[0],
            })
        conn.close()
        return {"conversations": result}


    @router.post("/api/ai-ask/history/save")
    def save_ai_ask_history(payload: AIAskHistoryPayload, background_tasks: BackgroundTasks = None):
        key = _validate_ai_ask_history_key(payload.history_key)
        if len(payload.records or []) > 1000:
            raise HTTPException(status_code=400, detail="单个问答会话记录过多")
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        try:
            conn.execute('BEGIN IMMEDIATE')
            context_case_id = ai_context.start_save(conn,key,payload.context,payload.records,payload.version)
            if not payload.records:
                ai_context.delete_conversation(conn,key)
                conn.execute("DELETE FROM ai_ask_conversations WHERE history_key=?", (key,))
                conn.commit()
                return {"success": True, "history_key": key, "deleted": True}
            row = conn.execute(
                "SELECT id FROM ai_ask_conversations WHERE history_key=?", (key,)
            ).fetchone()
            if row:
                conversation_id = int(row["id"])
                conn.execute(
                    "UPDATE ai_ask_conversations SET context_json=?, updated_at=? WHERE id=?",
                    (json.dumps(payload.context, ensure_ascii=False), now, conversation_id),
                )

            else:
                cur = conn.execute(
                    """INSERT INTO ai_ask_conversations
                   (history_key, context_json, created_at, updated_at) VALUES (?, ?, ?, ?)""",
                    (key, json.dumps(payload.context, ensure_ascii=False), now, now),
                )
                conversation_id = int(cur.lastrowid)
            retained_message_ids = []
            for raw in payload.records or []:
                record = raw if isinstance(raw, dict) else raw.dict()
                role = str(record.get("role") or "")
                if role not in {"user", "ai"}:
                    continue
                message_id = str(record.get("id") or "").strip()[:120]
                if not message_id:
                    continue
                existing_message = conn.execute('SELECT conversation_id FROM ai_ask_messages WHERE id=?',(message_id,)).fetchone()
                if existing_message and existing_message[0] != conversation_id:
                    raise HTTPException(409,'消息标识已被其他对话使用')
                ai_context.sync_message(conn,key,{**record,'id':message_id},context_case_id,bool(existing_message))
                retained_message_ids.append(message_id)
                case_link = record.get("caseLink") or {}
                case_id = int(case_link.get("caseId") or 0) or None
                research_question_id = int(record.get("researchQuestionId") or 0) or None
                conn.execute(
                    """
                INSERT INTO ai_ask_messages
                (id, conversation_id, role, content, sources_json, cited_sources_json,
                 reasoning, is_reasoning_model, model, case_id, research_question_id,
                 strategy_version_id, strategy_version, strategy_decision_json, created_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET content=excluded.content,sources_json=excluded.sources_json,
                  cited_sources_json=excluded.cited_sources_json,reasoning=excluded.reasoning,
                  is_reasoning_model=excluded.is_reasoning_model,model=excluded.model,case_id=excluded.case_id,
                  research_question_id=excluded.research_question_id,strategy_version_id=excluded.strategy_version_id,
                  strategy_version=excluded.strategy_version,strategy_decision_json=excluded.strategy_decision_json
                """,
                    (
                        message_id, conversation_id, role, str(record.get("content") or "")[:2_000_000],
                        json.dumps(record.get("sources"), ensure_ascii=False),
                        json.dumps(record.get("citedSources"), ensure_ascii=False),
                        str(record.get("reasoning") or "")[:2_000_000],
                        int(bool(record.get("isReasoningModel"))), str(record.get("model") or "")[:100],
                        case_id, research_question_id, int(record.get("strategyVersionId") or 0) or None,
                        str(record.get("strategyVersion") or "")[:100],
                        json.dumps(record.get("strategyDecision"), ensure_ascii=False),
                        int(record.get("ts") or 0),
                    ),
                )
            for old_id, in conn.execute('SELECT id FROM ai_ask_messages WHERE conversation_id=?',(conversation_id,)).fetchall():
                if old_id not in set(retained_message_ids):
                    conn.execute('DELETE FROM ai_ask_messages WHERE id=?',(old_id,))
            version = ai_context.finish_save(conn,key,retained_message_ids)
            conn.commit()
            if background_tasks is not None:
                background_tasks.add_task(ai_context.process_jobs,get_db)
            return {"success": True, "history_key": key, "conversation_id": conversation_id, "version":version}
        finally:
            conn.close()


    @router.put("/api/ai-ask/history/case")
    def file_ai_ask_history_case(payload: AIAskHistoryCasePayload):
        key = _validate_ai_ask_history_key(payload.history_key)
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conversation = conn.execute(
                """SELECT h.id, c.id AS filed_case_id
               FROM ai_ask_conversations h LEFT JOIN case_manager_cases c ON c.id=h.filed_case_id
               WHERE h.history_key=?""",
                (key,),
            ).fetchone()
            if not conversation:
                raise HTTPException(404, "对话尚未保存或已经删除")
            case = conn.execute(
                "SELECT id, title FROM case_manager_cases WHERE id=? AND source_status='active'",
                (payload.case_id,),
            ).fetchone()
            if not case:
                raise HTTPException(422, "请选择有效的在办案件")
            if conversation["filed_case_id"] not in (None, case["id"]):
                raise HTTPException(409, "此对话已归入其他案件，请刷新历史")
            conn.execute(
                "UPDATE ai_ask_conversations SET filed_case_id=? WHERE id=?",
                (case["id"], conversation["id"]),
            )
            conn.commit()
            return {"filed_case": {"caseId": case["id"], "caseTitle": case["title"] or "未命名案件"}}
        finally:
            conn.close()


    @router.delete("/api/ai-ask/history")
    def delete_ai_ask_history(history_key: str):
        key = _validate_ai_ask_history_key(history_key)
        conn = get_db()
        ai_context.delete_conversation(conn,key)
        conn.execute("DELETE FROM ai_ask_conversations WHERE history_key=?", (key,))
        conn.commit()
        conn.close()
        return {"success": True}


    def _load_ai_ask_export(message_id: str) -> dict:
        """读取一条 AI 回答及其对应问题，作为本地导出的唯一数据源。"""
        clean_id = (message_id or "").strip()
        if not clean_id or len(clean_id) > 120:
            raise HTTPException(status_code=400, detail="问答记录标识无效")
        conn = get_db()
        answer = conn.execute(
            """
        SELECT m.*, c.context_json, cc.title AS case_title
        FROM ai_ask_messages m
        JOIN ai_ask_conversations c ON c.id=m.conversation_id
        LEFT JOIN case_manager_cases cc ON cc.id=m.case_id
        WHERE m.id=? AND m.role='ai'
        """,
            (clean_id,),
        ).fetchone()
        if not answer:
            conn.close()
            raise HTTPException(status_code=404, detail="未找到对应的 AI 回答")
        question = conn.execute(
            """
        SELECT content FROM ai_ask_messages
        WHERE conversation_id=? AND role='user' AND created_at_ms<=?
        ORDER BY created_at_ms DESC, id DESC LIMIT 1
        """,
            (answer["conversation_id"], answer["created_at_ms"]),
        ).fetchone()
        conn.close()
        if not (answer["content"] or "").strip():
            raise HTTPException(status_code=409, detail="该记录没有可导出的回答正文，请先重新生成")
        try:
            context = json.loads(answer["context_json"] or "null")
        except (TypeError, ValueError):
            context = None
        try:
            sources = json.loads(answer["sources_json"] or "null") or []
        except (TypeError, ValueError):
            sources = []
        try:
            cited_sources = json.loads(answer["cited_sources_json"] or "null") or []
        except (TypeError, ValueError):
            cited_sources = []
        return {
            "question": (question["content"] if question else "") or "未记录问题",
            "answer": answer["content"] or "",
            "reasoning": answer["reasoning"] or "",
            "model": answer["model"] or "",
            "context": context,
            "sources": cited_sources or sources,
            "case_title": answer["case_title"] or "",
            "created_at_ms": int(answer["created_at_ms"] or 0),
        }

    return HistoryRoutes(
        router,
        get_ai_ask_history,
        save_ai_ask_history,
        file_ai_ask_history_case,
        delete_ai_ask_history,
        _load_ai_ask_export,
    )

"""Shared views, tool layout and search defaults."""

from __future__ import annotations

import datetime
import json
import sqlite3
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request

from .case_research import CASE_SOURCE_MCP, CASE_SOURCE_PUBLIC


LEGAL_ASSISTANT_TOOL_IDS = {
    "case_manager", "court_directory", "court_online_service", "automated_filing", "team_expenses", "case_research", "fada", "suohan",
    "rep_identity", "power_attorney", "document_bundle", "business_approval", "quick_approval", "ai_ask", "case_ai", "interest", "qq_mail",
    "qq_exmail", "netease_exmail", "invoice_center", "mingsi_meeting", "scanner_inbox", "personal_center", "case_archive", "case_workflows",
}
LEGAL_ASSISTANT_TOOL_ORDER_PREFERENCE_KEY = "legal_assistant_tool_order"
LEGAL_ASSISTANT_TOOL_CUSTOMIZATION_PREFERENCE_KEY = "legal_assistant_tool_customization"
LEGAL_ASSISTANT_GROUP_IDS = {"case", "document", "ai", "tool", "mail"}


def _legal_assistant_tool_customization(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute(
        "SELECT value_json FROM app_preferences WHERE preference_key=?",
        (LEGAL_ASSISTANT_TOOL_CUSTOMIZATION_PREFERENCE_KEY,),
    ).fetchone()
    try:
        value = json.loads(row["value_json"]) if row else {}
    except (TypeError, json.JSONDecodeError):
        value = {}
    if not isinstance(value, dict):
        value = {}
    groups = value.get("groups") if isinstance(value.get("groups"), dict) else {}
    subtitles = value.get("subtitles") if isinstance(value.get("subtitles"), dict) else {}
    return {
        "groups": {tool_id: group for tool_id, group in groups.items()
                   if tool_id in LEGAL_ASSISTANT_TOOL_IDS and isinstance(group, str) and group in LEGAL_ASSISTANT_GROUP_IDS},
        "subtitles": {tool_id: subtitle for tool_id, subtitle in subtitles.items()
                      if tool_id in LEGAL_ASSISTANT_TOOL_IDS and isinstance(subtitle, str) and len(subtitle) <= 80},
        "hidden": _normalized_legal_assistant_tool_order(value.get("hidden")),
    }


def _normalized_legal_assistant_tool_order(value: Any) -> list[str]:
    """Keep only known IDs and remove duplicates before saving or returning an order."""
    if not isinstance(value, list):
        return []
    order: list[str] = []
    for tool_id in value:
        if isinstance(tool_id, str) and tool_id in LEGAL_ASSISTANT_TOOL_IDS and tool_id not in order:
            order.append(tool_id)
    return order


SEARCH_SCOPE_VALUES = {"all", "title", "summary", "content", "tags", "notes", "author"}


CASE_SEARCH_SOURCE_VALUES = ("mcp", "public_web", "both")
CASE_SEARCH_SOURCE_SOURCES = {
    "mcp": list(CASE_SOURCE_MCP),
    "public_web": list(CASE_SOURCE_PUBLIC),
    "both": ["aluris", "wikisource"],
}


def case_search_source_preference(get_db: Callable[[], sqlite3.Connection]) -> str:
    """读取案例检索默认来源；缺省仍走 MCP，保持既有行为。"""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT value_json FROM app_preferences WHERE preference_key=?",
            ("case_search_source",),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return "mcp"
    try:
        value = json.loads(row["value_json"] or '""')
    except (TypeError, json.JSONDecodeError):
        return "mcp"
    return value if isinstance(value, str) and value in CASE_SEARCH_SOURCE_VALUES else "mcp"


def create_router(get_db: Callable[[], sqlite3.Connection]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/preferences/saved-views")
    def get_saved_views():
        """Return the shared saved-view list used by desktop and mobile clients."""
        conn = get_db()
        row = conn.execute(
            "SELECT value_json, updated_at FROM app_preferences WHERE preference_key=?",
            ("saved_views",),
        ).fetchone()
        conn.close()
        if not row:
            return {"views": [], "updated_at": None}
        try:
            views = json.loads(row["value_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            views = []
        return {"views": views if isinstance(views, list) else [], "updated_at": row["updated_at"]}


    @router.put("/api/preferences/saved-views")
    async def put_saved_views(request: Request):
        """Persist saved views centrally so all clients see the same list."""
        body = await request.json()
        views = body.get("views") if isinstance(body, dict) else None
        if not isinstance(views, list):
            raise HTTPException(status_code=400, detail="views 必须是数组")
        if len(views) > 200:
            raise HTTPException(status_code=400, detail="保存视图不能超过 200 个")
        if any(not isinstance(view, dict) for view in views):
            raise HTTPException(status_code=400, detail="保存视图格式不正确")
        value_json = json.dumps(views, ensure_ascii=False)
        if len(value_json.encode("utf-8")) > 512 * 1024:
            raise HTTPException(status_code=413, detail="保存视图数据过大")
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        conn.execute(
            """INSERT INTO app_preferences (preference_key, value_json, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(preference_key) DO UPDATE SET
             value_json=excluded.value_json,
             updated_at=excluded.updated_at""",
            ("saved_views", value_json, now),
        )
        conn.commit()
        conn.close()
        return {"success": True, "views": views, "updated_at": now}


    @router.get("/api/preferences/legal-assistant-tool-order")
    def get_legal_assistant_tool_order():
        """Return the locally persisted Efficiency Center entry order."""
        conn = get_db()
        row = conn.execute(
            "SELECT value_json, updated_at FROM app_preferences WHERE preference_key=?",
            (LEGAL_ASSISTANT_TOOL_ORDER_PREFERENCE_KEY,),
        ).fetchone()
        customization = _legal_assistant_tool_customization(conn)
        conn.close()
        if not row:
            return {"order": [], **customization, "updated_at": None}
        try:
            value = json.loads(row["value_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            value = []
        return {"order": _normalized_legal_assistant_tool_order(value), **customization, "updated_at": row["updated_at"]}


    @router.put("/api/preferences/legal-assistant-tool-order")
    async def put_legal_assistant_tool_order(request: Request):
        """Persist Efficiency Center ordering in the local SQLite preference store."""
        body = await request.json()
        order = body.get("order") if isinstance(body, dict) else None
        if not isinstance(order, list):
            raise HTTPException(status_code=400, detail="order 必须是数组")
        if len(order) > len(LEGAL_ASSISTANT_TOOL_IDS):
            raise HTTPException(status_code=400, detail="效率中心入口数量不正确")
        normalized = _normalized_legal_assistant_tool_order(order)
        if len(normalized) != len(order):
            raise HTTPException(status_code=400, detail="效率中心入口顺序包含无效或重复项目")
        changes = {key: body[key] for key in ("groups", "subtitles", "hidden") if key in body}
        if changes:
            groups = body.get("groups", {})
            subtitles = body.get("subtitles", {})
            if not isinstance(groups, dict) or any(key not in LEGAL_ASSISTANT_TOOL_IDS or not isinstance(value, str) or value not in LEGAL_ASSISTANT_GROUP_IDS for key, value in groups.items()):
                raise HTTPException(status_code=400, detail="效率中心分类包含无效项目")
            if not isinstance(subtitles, dict) or any(key not in LEGAL_ASSISTANT_TOOL_IDS or not isinstance(value, str) or len(value) > 80 for key, value in subtitles.items()):
                raise HTTPException(status_code=400, detail="效率中心副标题无效或超过 80 字")
            hidden = body.get("hidden", [])
            if not isinstance(hidden, list) or len(hidden) > len(LEGAL_ASSISTANT_TOOL_IDS) or hidden != _normalized_legal_assistant_tool_order(hidden):
                raise HTTPException(status_code=400, detail="隐藏的效率中心入口包含无效或重复项目")
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        conn.execute(
            """INSERT INTO app_preferences (preference_key, value_json, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(preference_key) DO UPDATE SET
             value_json=excluded.value_json,
             updated_at=excluded.updated_at""",
            (LEGAL_ASSISTANT_TOOL_ORDER_PREFERENCE_KEY, json.dumps(normalized, ensure_ascii=False), now),
        )
        if changes:
            # Older clients update order, groups and subtitles without sending visibility.
            customization = {**_legal_assistant_tool_customization(conn), **changes}
            conn.execute(
                """INSERT INTO app_preferences (preference_key, value_json, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(preference_key) DO UPDATE SET
                 value_json=excluded.value_json,
                 updated_at=excluded.updated_at""",
                (LEGAL_ASSISTANT_TOOL_CUSTOMIZATION_PREFERENCE_KEY, json.dumps(customization, ensure_ascii=False), now),
            )
        conn.commit()
        conn.close()
        return {"success": True, "order": normalized, **(customization if changes else {}), "updated_at": now}


    @router.get("/api/preferences/default-search-scope")
    def get_default_search_scope():
        """Return the shared default homepage search scope for all clients."""
        conn = get_db()
        row = conn.execute(
            "SELECT value_json, updated_at FROM app_preferences WHERE preference_key=?",
            ("default_search_scope",),
        ).fetchone()
        conn.close()
        if not row:
            return {"scope": "all", "updated_at": None}
        try:
            scope = json.loads(row["value_json"] or '""')
        except (TypeError, json.JSONDecodeError):
            scope = "all"
        if not isinstance(scope, str) or scope not in SEARCH_SCOPE_VALUES:
            scope = "all"
        return {"scope": scope, "updated_at": row["updated_at"]}


    @router.put("/api/preferences/default-search-scope")
    async def put_default_search_scope(request: Request):
        """Persist the default homepage search scope centrally so it survives cache clears and restarts."""
        body = await request.json()
        scope = body.get("scope") if isinstance(body, dict) else None
        if not isinstance(scope, str) or scope not in SEARCH_SCOPE_VALUES:
            raise HTTPException(status_code=400, detail="scope 必须是 all/title/summary/content/tags/notes/author 之一")
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        conn.execute(
            """INSERT INTO app_preferences (preference_key, value_json, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(preference_key) DO UPDATE SET
             value_json=excluded.value_json,
             updated_at=excluded.updated_at""",
            ("default_search_scope", json.dumps(scope, ensure_ascii=False), now),
        )
        conn.commit()
        conn.close()
        return {"success": True, "scope": scope, "updated_at": now}


    @router.get("/api/preferences/case-search-source")
    def get_case_search_source_preference():
        """返回案例检索默认召回层（mcp / public_web / both）。"""
        value = case_search_source_preference(get_db)
        conn = get_db()
        try:
            row = conn.execute(
                "SELECT updated_at FROM app_preferences WHERE preference_key=?",
                ("case_search_source",),
            ).fetchone()
        finally:
            conn.close()
        return {"value": value, "updated_at": row["updated_at"] if row else None}


    @router.put("/api/preferences/case-search-source")
    async def put_case_search_source_preference(request: Request):
        """保存案例检索默认召回层，供所有客户端共享。"""
        body = await request.json()
        value = body.get("value") if isinstance(body, dict) else None
        if not isinstance(value, str) or value not in CASE_SEARCH_SOURCE_VALUES:
            raise HTTPException(status_code=400, detail="value 必须是 mcp/public_web/both 之一")
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        conn.execute(
            """INSERT INTO app_preferences (preference_key, value_json, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(preference_key) DO UPDATE SET
             value_json=excluded.value_json,
             updated_at=excluded.updated_at""",
            ("case_search_source", json.dumps(value, ensure_ascii=False), now),
        )
        conn.commit()
        conn.close()
        return {"success": True, "value": value, "updated_at": now}

    return router

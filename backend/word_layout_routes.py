"""Saved Word layout presets, validation and optional model-assisted sample recognition."""

from __future__ import annotations

import datetime
import json
from typing import Callable, NamedTuple
import uuid

from fastapi import APIRouter, HTTPException, Request

from .ai_responses import extract_choice as _extract_ai_choice
from .ask_export_rendering import WORD_LAYOUTS as _AI_ASK_WORD_LAYOUTS


_WORD_EXPORT_LAYOUTS_PREFERENCE_KEY = "ai_word_export_layouts"
_WORD_EXPORT_BUILTIN_NAMES_PREFERENCE_KEY = "ai_word_export_builtin_names"
_WORD_EXPORT_NUMERIC_RULES = {
    "body_size": (8.0, 36.0), "heading1_size": (8.0, 48.0),
    "heading2_size": (8.0, 42.0), "title_size": (8.0, 54.0),
    "line_spacing": (10.0, 72.0), "body_before": (0.0, 72.0), "body_after": (0.0, 72.0),
    "heading1_before": (0.0, 72.0), "heading1_after": (0.0, 72.0),
    "heading2_before": (0.0, 72.0), "heading2_after": (0.0, 72.0),
    "first_line_chars": (0.0, 10.0),
}


def _validated_custom_word_layout(value: dict, *, layout_id: str = "") -> dict:
    if not isinstance(value, dict):
        raise HTTPException(status_code=400, detail="Word 格式参数不正确")
    name = str(value.get("name") or "").strip()
    if not name or len(name) > 40:
        raise HTTPException(status_code=400, detail="格式名称应为 1—40 个字符")
    result = {
        "id": layout_id or f"custom_{uuid.uuid4().hex[:12]}",
        "name": name,
        "description": str(value.get("description") or "自定义 Word 排版格式").strip()[:100],
    }
    if value.get("document_type"):
        kind = str(value["document_type"]).strip()
        if not 2 <= len(kind) <= 40 or any(ord(ch)<32 for ch in kind):
            raise HTTPException(400, "同类文书匹配词应为 2 至 40 个字符")
        result["document_type"] = kind
    if value.get("sample") is not None:
        from .word_sample import validated
        result["sample"] = validated(value["sample"])
    for key in ("body_font", "heading1_font", "heading2_font", "title_font"):
        font = str(value.get(key) or "").strip()
        if not font or len(font) > 80:
            raise HTTPException(status_code=400, detail=f"{key} 字体名称不正确")
        result[key] = font
    for key, (minimum, maximum) in _WORD_EXPORT_NUMERIC_RULES.items():
        try:
            number = float(value.get(key))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{key} 必须是数字")
        if "sample" in result:
            minimum, maximum = (1, 100) if key.endswith("_size") else (0, 1584)
        if not minimum <= number <= maximum:
            raise HTTPException(status_code=400, detail=f"{key} 超出允许范围")
        result[key] = number
    margins = value.get("margins_cm")
    page_size = value.get("page_size_cm")
    if not isinstance(margins, (list, tuple)) or len(margins) != 4:
        raise HTTPException(status_code=400, detail="页边距必须包含上、下、左、右四项")
    if not isinstance(page_size, (list, tuple)) or len(page_size) != 2:
        raise HTTPException(status_code=400, detail="页面尺寸必须包含宽度和高度")
    try:
        if "sample" in result and (any(not 0 <= float(v) <= 20 for v in margins)
                or any(not 10 <= float(v) <= 50 for v in page_size)):
            raise HTTPException(400, "页面尺寸或页边距超出范本支持范围。")
        result["margins_cm"] = (tuple(float(v) for v in margins) if "sample" in result else
                                tuple(max(0.5, min(8.0, float(item))) for item in margins))
        result["page_size_cm"] = tuple(max(10.0, min(50.0, float(item))) for item in page_size)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="页面尺寸或页边距必须是数字")
    result["heading1_bold"] = bool(value.get("heading1_bold", True))
    result["heading2_bold"] = bool(value.get("heading2_bold", True))
    accent = value.get("accent", [0, 0, 0])
    if not isinstance(accent, (list, tuple)) or len(accent) != 3:
        accent = [0, 0, 0]
    result["accent"] = tuple(max(0, min(255, int(item))) for item in accent)
    return result


def _set_word_type_default(layouts, layout):
    # A type has just one default. Older designs remain available for manual use.
    if layout.get("document_type"):
        for item in layouts:
            if item is not layout and item.get("document_type") == layout["document_type"]:
                item.pop("document_type", None)


def _resolve_word_export_layout(layout_id: str, load_layouts) -> dict:
    if layout_id in _AI_ASK_WORD_LAYOUTS:
        return dict(_AI_ASK_WORD_LAYOUTS[layout_id])
    for item in load_layouts():
        if item.get("id") == layout_id:
            return _validated_custom_word_layout(item, layout_id=layout_id)
    raise HTTPException(status_code=400, detail="未找到所选 Word 排版格式")


class LayoutRoutes(NamedTuple):
    router: APIRouter
    get_word_export_layouts: Callable
    create_word_export_layout: Callable
    update_word_export_layout: Callable
    recognize_word_export_layout: Callable
    load_custom_word_layouts: Callable


def create_router(get_db, *, resolve_model, call_ai) -> LayoutRoutes:
    router = APIRouter()

    def _load_custom_word_layouts() -> list[dict]:
        conn = get_db()
        row = conn.execute(
            "SELECT value_json FROM app_preferences WHERE preference_key=?",
            (_WORD_EXPORT_LAYOUTS_PREFERENCE_KEY,),
        ).fetchone()
        conn.close()
        if not row:
            return []
        try:
            layouts = json.loads(row["value_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            return []
        return layouts if isinstance(layouts, list) else []


    def _save_custom_word_layouts(layouts: list[dict]) -> None:
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        conn.execute(
            """INSERT INTO app_preferences (preference_key, value_json, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(preference_key) DO UPDATE SET
             value_json=excluded.value_json, updated_at=excluded.updated_at""",
            (_WORD_EXPORT_LAYOUTS_PREFERENCE_KEY, json.dumps(layouts, ensure_ascii=False), now),
        )
        conn.commit()
        conn.close()


    def _load_builtin_word_layout_names() -> dict[str, str]:
        conn = get_db()
        row = conn.execute(
            "SELECT value_json FROM app_preferences WHERE preference_key=?",
            (_WORD_EXPORT_BUILTIN_NAMES_PREFERENCE_KEY,),
        ).fetchone()
        conn.close()
        if not row:
            return {}
        try:
            names = json.loads(row["value_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            return {}
        return {
            key: str(value).strip()[:40]
            for key, value in names.items()
            if key in _AI_ASK_WORD_LAYOUTS and str(value).strip()
        } if isinstance(names, dict) else {}


    def _save_builtin_word_layout_names(names: dict[str, str]) -> None:
        now = datetime.datetime.now().isoformat()
        conn = get_db()
        conn.execute(
            """INSERT INTO app_preferences (preference_key, value_json, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(preference_key) DO UPDATE SET
             value_json=excluded.value_json, updated_at=excluded.updated_at""",
            (_WORD_EXPORT_BUILTIN_NAMES_PREFERENCE_KEY, json.dumps(names, ensure_ascii=False), now),
        )
        conn.commit()
        conn.close()


    @router.get("/api/preferences/word-export-layouts")
    def get_word_export_layouts():
        return {
            "layouts": _load_custom_word_layouts(),
            "builtin_names": _load_builtin_word_layout_names(),
        }


    @router.put("/api/preferences/word-export-layouts/builtin/{layout_id}/name")
    async def rename_builtin_word_export_layout(layout_id: str, request: Request):
        if layout_id not in _AI_ASK_WORD_LAYOUTS:
            raise HTTPException(status_code=404, detail="系统预置格式不存在")
        body = await request.json()
        name = str(body.get("name") or "").strip() if isinstance(body, dict) else ""
        if not name or len(name) > 40:
            raise HTTPException(status_code=400, detail="格式名称应为 1—40 个字符")
        names = _load_builtin_word_layout_names()
        names[layout_id] = name
        _save_builtin_word_layout_names(names)
        return {"success": True, "layout_id": layout_id, "name": name}


    @router.post("/api/preferences/word-export-layouts/recognize")
    async def recognize_word_export_layout(request: Request):
        from starlette.concurrency import run_in_threadpool
        from .task_legacy_doc import convert_doc, is_doc
        from .word_sample import MAX_FILE, recognize
        length = request.headers.get("content-length", "")
        mode = request.headers.get("x-stella-word-sample")
        if mode not in ("local", "ai") or request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "请从 Stella 的文书版式上传范本。")
        if not length.isdigit() or len(length)>9 or not 0 < int(length) <= MAX_FILE:
            raise HTTPException(413, "请选择 16 MiB 以内的非空 DOC 或 DOCX 范本。")

        async def classify(messages):
            model = resolve_model("")
            if model == "workbuddy":
                raise ValueError("No configured text model")
            response, _ = await call_ai(model, messages, temperature=0, max_tokens=320, single_attempt=True)
            return _extract_ai_choice(response)[0]

        data = await request.body()
        legacy = await run_in_threadpool(is_doc, data)
        if legacy:
            data = await run_in_threadpool(convert_doc, data)
        result = await recognize(data, classify if mode=="ai" else None)
        if legacy:
            result["warnings"].insert(0, "旧版 DOC 已在本机转换为 DOCX。复杂版式可能有变化，请对照原件核对表格、页眉和段落间距。")
        _validated_custom_word_layout(result["layout"])
        return result


    @router.post("/api/preferences/word-export-layouts")
    async def create_word_export_layout(request: Request):
        body = await request.json()
        layouts = _load_custom_word_layouts()
        if len(layouts) >= 50:
            raise HTTPException(status_code=400, detail="最多可保存 50 个自定义格式")
        layout = _validated_custom_word_layout(body)
        _set_word_type_default(layouts, layout)
        layouts.append(layout)
        _save_custom_word_layouts(layouts)
        return {"success": True, "layout": layout}


    @router.put("/api/preferences/word-export-layouts/{layout_id}")
    async def update_word_export_layout(layout_id: str, request: Request):
        if not layout_id.startswith("custom_"):
            raise HTTPException(status_code=400, detail="系统内置格式不可修改")
        body = await request.json()
        layouts = _load_custom_word_layouts()
        index = next((i for i, item in enumerate(layouts) if item.get("id") == layout_id), -1)
        if index < 0:
            raise HTTPException(status_code=404, detail="自定义格式不存在")
        layout = _validated_custom_word_layout(body, layout_id=layout_id)
        _set_word_type_default(layouts, layout)
        layouts[index] = layout
        _save_custom_word_layouts(layouts)
        return {"success": True, "layout": layout}


    @router.delete("/api/preferences/word-export-layouts/{layout_id}")
    def delete_word_export_layout(layout_id: str):
        layouts = _load_custom_word_layouts()
        retained = [item for item in layouts if item.get("id") != layout_id]
        if len(retained) == len(layouts):
            raise HTTPException(status_code=404, detail="自定义格式不存在")
        _save_custom_word_layouts(retained)
        return {"success": True}

    return LayoutRoutes(
        router,
        get_word_export_layouts,
        create_word_export_layout,
        update_word_export_layout,
        recognize_word_export_layout,
        _load_custom_word_layouts,
    )

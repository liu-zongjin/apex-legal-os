"""Question downloads, case reports and source previews."""

from __future__ import annotations

from io import BytesIO
import re
from typing import Callable, NamedTuple, Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Query, Response

from . import ai_config as ai_config_module
from .ai_responses import extract_choice as _extract_ai_choice
from .ask_export_rendering import (
    build_markdown as _build_ai_ask_export_markdown, render_docx as render_ask_export_docx,
    utf8_bom_markdown_bytes as _utf8_bom_markdown_bytes,
)
from .word_layout_routes import _resolve_word_export_layout


class ExportRoutes(NamedTuple):
    router: APIRouter
    generate_ai_ask_export_docx: Callable
    preview_public_case_source: Callable
    prepare_case_report: Callable
    export_case_report: Callable
    export_ai_ask_message: Callable


def create_router(get_db, *, load_message, load_layouts, call_ai) -> ExportRoutes:
    router = APIRouter()

    def _generate_ai_ask_export_docx(data: dict, layout: str = "legal_standard", *, logo=None) -> bytes:
        if layout == "auto":
            from .word_sample import match_layout
            layout = match_layout(load_layouts(), data.get("draft_request") or data.get("question") or "",
                                  data.get("answer") or "")
        preset = _resolve_word_export_layout(layout, load_layouts)
        if data.get("answer_only") and preset.get("template_revision"):
            from .word_sample_resources import load_resources
            load_resources(get_db, preset)
        if (logo is None and data.get("answer_only") and preset.get("sample",{}).get("page",{}).get("useLogo")
                and (preset.get("use_stella_logo") or not preset.get("_resources", {}).get("artwork"))):
            from .appearance import get_appearance, logo_stream
            stream = logo_stream(get_appearance(get_db))
            logo = stream.getvalue() if stream else None
        return render_ask_export_docx(data, layout, resolve_layout=lambda _: preset, logo=logo)


    @router.post("/api/ai-ask/messages/{message_id}/case-source/{position}")
    async def preview_public_case_source(message_id: str, position: int):
        from .public_case_sources import preview_source
        try:
            return await preview_source(load_message(message_id), position)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


    @router.get("/api/ai-ask/messages/{message_id}/case-report")
    def prepare_case_report(message_id: str):
        from .case_search_report import report_draft
        try:
            return report_draft(load_message(message_id))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


    @router.post("/api/ai-ask/messages/{message_id}/case-report/summarize")
    async def summarize_case_report(message_id: str, payload: dict = Body(...)):
        from .case_search_report import summarize_report
        data = load_message(message_id)
        model = ai_config_module.request_model_id(data["model"])
        if not model or model not in ai_config_module.ALLOWED_MODELS:
            raise HTTPException(status_code=422, detail="原回答的模型已不可用，仍可编辑和导出报告。")
        try:
            return await summarize_report(data, payload, model=model, call=call_ai, extract=_extract_ai_choice)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


    @router.post("/api/ai-ask/messages/{message_id}/case-report")
    def export_case_report(message_id: str, payload: dict = Body(...)):
        from .appearance import get_appearance, logo_stream
        from .case_search_report import render_report

        data = load_message(message_id)
        stream = logo_stream(get_appearance(get_db))
        try:
            content = render_report(data, payload, stream.getvalue() if stream else None)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        issue = re.sub(r'[\x00-\x1f\\/:*?"<>|]+', "_", payload["issue"]).strip(" ._")[:48]
        filename = f"案例检索报告（{issue}·核对稿）.docx"
        return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
                                 "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


    @router.get("/api/ai-ask/messages/{message_id}/export")
    def export_ai_ask_message(
        message_id: str,
        file_format: str = Query("md", alias="format"),
        layout: str = Query("legal_standard"),
        artifact_index: Optional[int] = Query(None, ge=0, le=7),
    ):
        """将单条问答直接下载为 Markdown 或 Word 文档。"""
        from fastapi.responses import StreamingResponse
        data = load_message(message_id)
        fmt = (file_format or "md").strip().lower()
        logo = None
        if fmt == 'docx':
            from .appearance import get_appearance, logo_stream
            stream = logo_stream(get_appearance(get_db))
            logo = stream.getvalue() if stream else None
        if isinstance(artifact_index, int):
            from .ai_artifacts import extract_artifacts, FORMATS
            artifacts = extract_artifacts(data["answer"])
            if artifact_index >= len(artifacts):
                raise HTTPException(status_code=404, detail="未找到对应的生成文件，请重新生成")
            artifact = artifacts[artifact_index]
            if fmt != artifact["format"] and not (fmt == "docx" and artifact["format"] in {"md", "txt"}):
                raise HTTPException(status_code=400, detail="文件格式与生成内容不匹配")
            filename = artifact["filename"]
            if fmt == "docx":
                from .word_review_comments import source_notice
                filename = filename.rsplit(".", 1)[0] + ".docx"
                content = _generate_ai_ask_export_docx({
                    **data, "answer": artifact["content"], "question": "", "answer_heading": "",
                    "draft_request": data.get("question") or filename,
                    "reasoning": "", "artifact_only": True, "answer_only": True,
                    "multiple_artifacts": len(artifacts) > 1,
                    "_warning_context": source_notice(data["answer"]),
                }, layout=layout, logo=logo)
                media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            else:
                content = artifact["content"].encode("utf-8")
                media_type = FORMATS[fmt]
            return Response(content=content, media_type=media_type, headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
                "X-Content-Type-Options": "nosniff",
            })
        if fmt not in {"md", "docx"}:
            raise HTTPException(status_code=400, detail="仅支持 md 和 docx 格式")
        stem = re.sub(r'[\\/:*?"<>|\r\n]+', "_", data["question"]).strip(" ._")[:48] or "AI法律问答"
        filename = f"{stem}.{fmt}"
        headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
        if fmt == "md":
            return Response(
                content=_utf8_bom_markdown_bytes(_build_ai_ask_export_markdown(data)),
                media_type="text/markdown",
                headers=headers,
            )
        return StreamingResponse(
            BytesIO(_generate_ai_ask_export_docx({**data, 'answer_only': True}, layout=layout, logo=logo)),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers=headers,
        )

    return ExportRoutes(
        router,
        _generate_ai_ask_export_docx,
        preview_public_case_source,
        prepare_case_report,
        export_case_report,
        export_ai_ask_message,
    )

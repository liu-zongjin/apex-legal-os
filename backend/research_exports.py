"""Render research questions and article packages, including paragraph-grounded answers."""

from __future__ import annotations

import datetime
from io import BytesIO
import re

from .article_paragraphs import _plain_article_text
from .ask_citations import parse_cited_sources as _parse_cited_sources
from .ask_export_rendering import (
    format_source_lines as _ai_ask_source_lines, safe_research_trace_text as _safe_research_trace_text,
    source_reviews,
)
from .word_review_comments import separate_review_notices
from .ask_local_search import build_paragraph_context, search_paragraphs_for_qa


def _build_research_questions_export_markdown(project: dict, records: list, *, notices=None) -> str:
    case_title = project.get("case_title") or project.get("name") or "未命名案件"
    lines = [
        "# 案件资料问答",
        "",
        f"- 案件：{case_title}",
        f"- 研究项目：{project.get('name') or '未命名项目'}",
        f"- 导出时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"- 记录数量：{len(records)}",
    ]
    for index, record in enumerate(records, 1):
        answer, reviews = separate_review_notices(str(record.get("answer") or "暂无回答内容"))
        if notices is not None:
            reviews.extend(source_reviews(record.get("sources")))
            notices.extend(f"第 {index} 条问答 · {note}" for note in reviews)
        lines.extend([
            "", "---", "",
            f"## {index}. {str(record.get('question') or '未命名问题').strip()}",
            "",
            f"- 生成时间：{record.get('created_at') or '未记录'}",
            f"- AI 模型：{record.get('model') or '未记录'}",
            "", "### 回答", "",
            answer.strip(),
        ])
        source_lines = _ai_ask_source_lines(record.get("sources") or [])
        if source_lines:
            lines.extend(["", "### 回答来源", ""])
            lines.extend(f"- {line}" for line in source_lines)
        safe_trace = _safe_research_trace_text(record.get("reasoning"))
        if safe_trace:
            lines.extend([
                "", "### 检索与核验记录", "",
                safe_trace,
            ])
    return "\n".join(lines).strip() + "\n"


def _research_questions_docx(project: dict, records: list, layout: str = "legal_standard", *, render_docx) -> bytes:
    notices = []
    markdown = _build_research_questions_export_markdown(project, records, notices=notices)
    # 主标题和元数据由 Word 模板负责，正文从首条问答开始，避免重复标题。
    body = re.sub(r"^# 案件资料问答\s+.*?(?=\n---\n)", "", markdown, count=1, flags=re.DOTALL).strip()
    return render_docx({
        "document_title": "案件资料问答",
        "header_title": "法律操作系统 · 案件研究",
        "question": "",
        "answer_heading": "",
        "answer": body,
        "reasoning": "",
        "model": f"共 {len(records)} 条记录",
        "context": {"type": "case_research"},
        "case_title": project.get("case_title") or project.get("name") or "",
        "sources": [],
        "_review_notices": notices,
    }, layout=layout)


async def _answer_with_paragraphs(question: str, model: str, conn, article_ids: list = None, project: dict = None, *, fallback_model, call_answer):
    paragraphs = search_paragraphs_for_qa(question, conn, top_k=14, article_ids=article_ids)
    context_text, sources, paragraph_map = build_paragraph_context(paragraphs)
    if not context_text:
        return {
            "answer": "未在当前范围内检索到足够相关的段落。建议先向项目添加更多资料，或扩大检索范围。",
            "sources": [],
            "cited_sources": [],
            "model_used": model,
        }
    id_title_map = {s["id"]: s["title"] for s in sources}
    project_text = ""
    if project:
        project_text = f"【研究项目】{project.get('name','')}\n客户/案件：{project.get('client','')} {project.get('case_info','')}\n争议焦点：{project.get('issues','')}\n\n"
    messages = [
        {
            "role": "system",
            "content": (
                "你是一名严谨的法律研究助手。必须只基于给定段落回答。"
                "每个关键结论后使用 [REF:文章ID:段落号]原文依据[/REF] 标记引用；"
                "引用内容应逐字摘录给定段落中的关键句，不要编造来源。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"{project_text}【可引用段落】\n{context_text}\n\n"
                f"【问题】{question}\n\n"
                "请按“结论、依据、风险提示、后续检索建议”的结构回答。"
            ),
        },
    ]
    actual_model_req = fallback_model() if model == "workbuddy" else model
    answer, _reasoning, actual_model = await call_answer(
        actual_model_req, messages, temperature=0.25, max_tokens=4500, continuation_tokens=3000
    )
    clean_answer, cited_sources = _parse_cited_sources(answer, id_title_map, paragraph_map)
    for cs in cited_sources:
        src = next((s for s in sources if s["id"] == cs["id"]), None)
        cs["source"] = src["source"] if src else ""
    return {
        "answer": clean_answer,
        "sources": sources,
        "cited_sources": cited_sources,
        "model_used": "workbuddy" if model == "workbuddy" else actual_model,
    }


def _safe_export_filename(name: str, fallback: str = "未命名") -> str:
    text = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (name or fallback).strip()).strip(" ._")
    return (text or fallback)[:120]


def _add_article_to_docx(doc, article: dict, case_title: str = "") -> None:
    from docx.shared import Pt
    from docx.oxml.ns import qn

    style = doc.styles["Normal"]
    style.font.name = "宋体"
    style._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    style.font.size = Pt(11)
    doc.add_heading(article.get("title") or "未命名文章", level=1)
    meta = []
    if case_title:
        meta.append(f"关联案件：{case_title}")
    if article.get("created_at"):
        meta.append(f"入库时间：{article.get('created_at')}")
    if article.get("source_url"):
        meta.append(f"来源链接：{article.get('source_url')}")
    elif article.get("source_filename"):
        meta.append(f"来源文件：{article.get('source_filename')}")
    elif article.get("source_localpath"):
        meta.append(f"本地路径：{article.get('source_localpath')}")
    if meta:
        p = doc.add_paragraph("\n".join(meta))
        p.style = doc.styles["Normal"]
    summary = (article.get("summary") or "").strip()
    if summary:
        doc.add_heading("摘要", level=2)
        doc.add_paragraph(summary)
    doc.add_heading("正文", level=2)
    text = _plain_article_text(article.get("content") or "")
    for para in re.split(r"\n{1,}", text):
        para = para.strip()
        if para:
            doc.add_paragraph(para)


def _article_docx_bytes(article: dict, case_title: str = "") -> bytes:
    from docx import Document

    doc = Document()
    _add_article_to_docx(doc, article, case_title)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()

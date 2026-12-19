"""Reader-only Q&A. Each row is one completed turn belonging to one article."""
from __future__ import annotations

import datetime as dt
import json
import re
from contextlib import closing
from dataclasses import dataclass
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Path, Query
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from typing_extensions import Annotated

from . import ai_config, article_questions
from .legal_knowledge import article_processing_text, content_hash


_PRIVATE = {"Cache-Control": "no-store"}
_SPACE = re.compile(r"[\s\u200b-\u200d\ufeff]+")
_THREAD_PAGE = 15
_TURN_PAGE = 8
_CURSOR = Query(None, gt=0, le=2**63 - 1)
ArticleId = Annotated[int, Path(gt=0, le=2**63 - 1)]


class _QuestionRoute(APIRoute):
    """Prevent caching even on errors, and never echo rejected passages."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def private_response(request):
            try:
                response = await handle(request)
            except RequestValidationError:
                raise HTTPException(422, "参数有误。选文限 8000 字，问题限 4000 字。", headers=_PRIVATE) from None
            except HTTPException as exc:
                exc.headers = {**(exc.headers or {}), **_PRIVATE}
                raise
            response.headers.update(_PRIVATE)
            return response

        return private_response


class SelectionAnchor(BaseModel):
    version: int = 1
    start: Optional[int] = Field(None, ge=0)
    end: Optional[int] = Field(None, ge=0)
    quote: str = Field("", max_length=8000)
    block_index: Optional[int] = None
    block_start: Optional[int] = None
    block_end: Optional[int] = None
    prefix: str = Field("", max_length=128)
    suffix: str = Field("", max_length=128)


class ArticleQuestion(BaseModel):
    question: str = Field(max_length=4000)
    model: Optional[str] = Field(None, max_length=256)
    web: bool = True
    thread_id: Optional[str] = Field(None, min_length=1, max_length=64)
    selected_text: str = Field("", max_length=8000)
    selection_anchor: Optional[SelectionAnchor] = None


def _reader_text(content):
    """Mirror the reader's text, excluding image data, PDF index and Markdown URLs."""
    if re.match(r"\s*<[a-zA-Z!]", content):
        # PDF imports store a hidden index and a separate OCR/text transcription.
        if "pdf-source-text" in content:
            content = re.sub(r'<p class="pdf-page-toc-entry"[^>]*>.*?</p>', "", content, flags=re.S)
        return article_processing_text(content)

    # Preserve underscores and other literal punctuation in plain-text imports.
    if not re.search(r"(?m)^ {0,3}(?:#{1,6}\s|>|[-*+]\s|\d+[.)]\s|-{3,})|\]\(|\*\*|__|~~|\x60|\|", content):
        return article_processing_text(content)
    text = re.sub(r'(!?)\[([^\]\n]*)\]\([^\n)]*\)', lambda m: "" if m[1] else m[2], content)
    text = re.sub(r"(?m)^[ \t]*(?:\x60{3}|~~~).*?$|^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*$", "", text)
    text = re.sub(r"(?m)^[ \t]*(?:>[ \t]*)?(?:#{1,6}|[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?", "", text)
    text = re.sub(r"(?m)^[ \t]*>[ \t]?", "", text)
    text = re.sub(r"(\*\*|__|~~|\x60|\*|_)([^\n]+?)\1", r"\2", text)
    if "|" in text:
        lines = text.splitlines()
        table = False
        for i, line in enumerate(lines):
            if i and "|" in lines[i - 1] and "|" in line and "---" in line and not line.strip(" \t|:-"):
                lines[i - 1] = lines[i - 1].replace("|", " ")
                lines[i] = ""
                table = True
            elif table and "|" in line:
                lines[i] = line.replace("|", " ")
            else:
                table = False
        text = "\n".join(lines)
    return article_processing_text(text)


def _repeated_position(body, needle, anchor):
    left, right = (_SPACE.sub("", anchor.get(key) or "") for key in ("prefix", "suffix"))
    fragment = left + needle + right
    found = body.find(fragment)
    if found >= 0 and body.find(fragment, found + 1) < 0:
        return found + len(left)

    # DOM offsets count UTF-16 code units, including surrogate pairs.
    start, end = anchor.get("start"), anchor.get("end")
    if found >= 0 and start is not None and end == start + len(needle.encode("utf-16-le")) // 2:
        encoded = body.encode("utf-16-le")
        offset = start * 2 - len(left.encode("utf-16-le"))
        if offset >= 0 and encoded.startswith(fragment.encode("utf-16-le"), offset):
            return len(encoded[:start * 2].decode("utf-16-le"))
    raise HTTPException(409, "本文有多处相同文字，请扩大选区后重新提问。")


def _resolve_selection(content, quote, anchor):
    # Same whitespace normalization as captureNoteSelectionAnchor. Never fall back
    # to the first occurrence of a repeated phrase or accept client-sent context.
    source = _reader_text(content)
    body = _SPACE.sub("", source)
    needle = _SPACE.sub("", quote)
    if not needle:
        raise HTTPException(400, "请先选中一段正文。")
    start = body.find(needle)
    if start < 0 or (anchor.get("quote") and _SPACE.sub("", anchor["quote"]) != needle):
        raise HTTPException(409, "无法在本文中定位选文，请刷新文章后重新选择。")
    if body.find(needle, start + 1) >= 0:
        start = _repeated_position(body, needle, anchor)

    # Map the normalized range back to the original text to retain paragraph
    # breaks and word spacing, without building a per-character offset table.
    end = start + len(needle)
    lo, hi = start, end
    for space in _SPACE.finditer(source):
        if space.start() >= hi:
            break
        if space.start() <= lo:
            lo += len(space[0])
        hi += len(space[0])
    return source[max(0, lo - 1200):lo], source[hi:hi + 1200]


def _turn(row):
    result = dict(row)
    result["external_sources"] = json.loads(result["external_sources"])
    result["model_label"] = ai_config.ask_model_label(result["model_used"])
    return result


@dataclass
class _Passage:
    article_id: int
    title: str
    body_hash: str
    thread_id: str
    last_id: Optional[int]
    quote: str
    anchor: dict
    before: str
    after: str
    history: list


def _prepare(get_db, article_id, request):
    with closing(get_db()) as conn:
        article = conn.execute("SELECT title, content FROM articles WHERE id=?", (article_id,)).fetchone()
        if not article:
            raise HTTPException(404, "文章不存在或已删除。")
        rows = []
        if request.thread_id:
            rows = conn.execute("""
                SELECT id, selected_text, selection_anchor, question, answer FROM article_questions
                WHERE article_id=? AND thread_id=? ORDER BY id DESC LIMIT 3
            """, (article_id, request.thread_id)).fetchall()
            if not rows:
                raise HTTPException(404, "本文没有这条问答记录。")
            quote = rows[0]["selected_text"]
            anchor = json.loads(rows[0]["selection_anchor"])
        else:
            quote = request.selected_text.strip()
            anchor = request.selection_anchor.model_dump(exclude_unset=True) if request.selection_anchor else {}
    before, after = _resolve_selection(article["content"], quote, anchor)
    history = [{"question": row["question"], "answer": row["answer"]} for row in reversed(rows)]
    return _Passage(article_id, article["title"], content_hash(article["content"]),
                    request.thread_id or uuid4().hex, rows[0]["id"] if rows else None,
                    quote, anchor, before, after, history)


def _save(get_db, passage, question, answer):
    # No connection or transaction remains open during inference. Verify the
    # article and thread under the same write lock as the final insert.
    pair = (passage.article_id, passage.thread_id)
    with closing(get_db()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        article = conn.execute("SELECT title, content FROM articles WHERE id=?", (passage.article_id,)).fetchone()
        if not article or article["title"] != passage.title or content_hash(article["content"]) != passage.body_hash:
            raise HTTPException(409, "文章已修改或删除，本次回答未保存。请重新打开文章。")
        last_id = conn.execute("""
            SELECT MAX(id) FROM article_questions WHERE article_id=? AND thread_id=?
        """, pair).fetchone()[0]
        if last_id != passage.last_id:
            raise HTTPException(409, "问答记录已更新或删除，本次回答未保存。请重新打开记录。")
        row = conn.execute("""
            INSERT INTO article_questions (
                article_id, thread_id, selected_text, selection_anchor, question, answer,
                model_used, web_status, web_search_warning, external_sources, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id, thread_id, question, answer, model_used, web_status,
                      web_search_warning, external_sources, created_at
        """, (*pair, passage.quote, json.dumps(passage.anchor, ensure_ascii=False), question, answer["answer"],
              answer["model_used"], answer["web_status"], answer["web_search_warning"],
              json.dumps(answer["external_sources"], ensure_ascii=False),
              dt.datetime.now().astimezone().isoformat(timespec="seconds"))).fetchone()
        conn.commit()
    return _turn(row)


def create_router(get_db, *, call_ai):
    router = APIRouter(route_class=_QuestionRoute)

    @router.get("/api/articles/{article_id}/questions")
    def list_questions(article_id: ArticleId, before: Optional[int] = _CURSOR):
        with closing(get_db()) as conn:
            if not conn.execute("SELECT 1 FROM articles WHERE id=?", (article_id,)).fetchone():
                raise HTTPException(404, "文章不存在或已删除。")
            # Apply the cursor after grouping, so earlier turns cannot make a
            # thread on the preceding page reappear as a separate conversation.
            rows = conn.execute("""
                WITH threads AS (
                    SELECT thread_id, MIN(id) first_id, MAX(id) id, COUNT(*) turn_count
                    FROM article_questions WHERE article_id=? GROUP BY thread_id
                )
                SELECT t.id, t.thread_id, substr(f.selected_text, 1, 120) selected_text,
                       f.question, l.created_at, t.turn_count
                FROM threads t JOIN article_questions f ON f.id=t.first_id
                JOIN article_questions l ON l.id=t.id
                WHERE (? IS NULL OR t.id < ?) ORDER BY t.id DESC LIMIT ?
            """, (article_id, before, before, _THREAD_PAGE + 1)).fetchall()
        return {"items": [dict(row) for row in rows[:_THREAD_PAGE]], "has_more": len(rows) > _THREAD_PAGE}

    @router.get("/api/articles/{article_id}/questions/{thread_id}")
    def read_questions(article_id: ArticleId, thread_id: str, before: Optional[int] = _CURSOR):
        with closing(get_db()) as conn:
            pair = (article_id, thread_id)
            first = conn.execute("""
                SELECT selected_text, selection_anchor FROM article_questions
                WHERE article_id=? AND thread_id=? ORDER BY id LIMIT 1
            """, pair).fetchone()
            if not first:
                raise HTTPException(404, "本文没有这条问答记录。")
            rows = conn.execute("""
                SELECT id, thread_id, question, answer, model_used, web_status,
                       web_search_warning, external_sources, created_at
                FROM article_questions WHERE article_id=? AND thread_id=? AND (? IS NULL OR id < ?)
                ORDER BY id DESC LIMIT ?
            """, (*pair, before, before, _TURN_PAGE + 1)).fetchall()
        return {"thread_id": thread_id, "selected_text": first["selected_text"],
                "selection_anchor": json.loads(first["selection_anchor"]),
                "items": [_turn(row) for row in reversed(rows[:_TURN_PAGE])],
                "has_more": len(rows) > _TURN_PAGE}

    @router.post("/api/articles/{article_id}/questions")
    async def ask_question(article_id: ArticleId, request: ArticleQuestion):
        question = request.question.strip()
        if not question:
            raise HTTPException(400, "请输入问题。")
        model = ai_config.request_model_id((request.model or "").strip() or ai_config.effective_default_model())
        if model not in ai_config.ALLOWED_MODELS:
            raise HTTPException(400, "请选择已配置的 AI 模型。")
        passage = await run_in_threadpool(_prepare, get_db, article_id, request)
        answer = await article_questions.answer_article_question(
            title=passage.title, quote=passage.quote, before=passage.before, after=passage.after,
            question=question, history=passage.history, model=model, web=request.web, call_ai=call_ai,
        )
        return await run_in_threadpool(_save, get_db, passage, question, answer)

    @router.delete("/api/articles/{article_id}/questions/{thread_id}")
    def delete_questions(article_id: ArticleId, thread_id: str):
        with closing(get_db()) as conn:
            deleted = conn.execute("DELETE FROM article_questions WHERE article_id=? AND thread_id=?",
                                   (article_id, thread_id))
            if not deleted.rowcount:
                raise HTTPException(404, "本文没有这条问答记录。")
            conn.commit()
        return {"success": True}

    return router

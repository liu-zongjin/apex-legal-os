"""Local checks after the task dispatcher has authorized the source and operation."""
from __future__ import annotations

import re
import sqlite3
from zipfile import BadZipFile
from zlib import error as CompressionError

from fastapi import HTTPException
from lxml import etree as ET
from PIL import Image

from .case_manager_values import normalize_case_no
from .case_source_preview import CitationIndex
from .task_document_preview import _inspect
from .workbuddy_study import export


_LIMIT = 4 * 1024 * 1024
_LAW_FIELDS = ("status_code", "status_label", "published_at", "effective_at", "last_checked_at")
_NOTICE = "只核对本地正文。案号和引文同篇出现不能证明裁判观点或文书真实性。法规状态为本地记录，现行效力及适用版本待核。"
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def search_laws(get_db, query, page=1):
    """Search bound law metadata only. A local match is not a determination of validity."""
    if (not isinstance(query, str) or not query.strip() or len(query) > 160 or _INVALID.search(query)
            or type(page) is not int or not 1 <= page <= 2147483647):
        raise HTTPException(422, "请提供 160 字以内的法规标题或发文机关，并检查页码。")
    term = query.strip()
    if term.startswith("《") and term.endswith("》") and term[1:-1].strip():
        term = term[1:-1].strip()
    result = dict(source="national_law_articles", snapshot="local", items=[], next_page=None,
                  note="仅检索本地法规快照的标题和发文机关。未联网核验，未命中不代表不存在。"
                       "请按最近核对日期复查现行效力，并结合事实发生时间核对适用版本。")
    try:
        with get_db() as conn:
            columns = {r[1] for r in conn.execute("PRAGMA table_info(national_law_articles)")}
            if not {"article_id", "official_title"} <= columns:
                result["note"] = "本机暂无可查询的法规元数据。" + result["note"]
                return result
            fields = ("article_id", "official_title", "issuer", *_LAW_FIELDS)
            select = ",".join(key if key in columns else "NULL" for key in fields)
            where = "instr(official_title, :term)"
            if "issuer" in columns:
                where += " OR instr(issuer, :term)"
            rows = conn.execute(
                f"SELECT {select} FROM national_law_articles WHERE {where} "
                "ORDER BY (official_title=:term) DESC, instr(official_title,:term)>0 DESC, "
                "official_title, article_id LIMIT 9 OFFSET :start",
                {"term": term, "start": (page - 1) * 8}).fetchall()
    except sqlite3.Error:
        raise HTTPException(503, "本地法规快照暂时无法读取，请稍后重试。") from None
    keys = ("article_id", "title", "issuer", *_LAW_FIELDS)
    result.update(items=[dict(zip(keys, row)) for row in rows[:8]], next_page=page+1 if len(rows) > 8 else None)
    return result


def verify_article(get_db, plain_text, article_id, quote, case_number=""):
    """Return a bounded source excerpt. No fuzzy search or inference from titles."""
    if type(article_id) is not int or not 0 < article_id < 2**63:
        raise HTTPException(422, "请指定有效的文章编号。")
    result = dict(article_id=article_id, matched=False, quote_matched=False,
                  case_number_matched=False if case_number else None, law=None)

    def finish(note):
        return dict(result, note=note + _NOTICE)

    if (not isinstance(quote, str) or not 4 <= len(quote.strip()) <= 1200 or len(quote) > 1200
            or _INVALID.search(quote)):
        return finish("请提供 4 至 1200 字的连续原文，当前引文待核。")
    if not isinstance(case_number, str) or len(case_number) > 100 or _INVALID.search(case_number):
        return finish("案号格式或长度无效，待核。")
    number = normalize_case_no(case_number)
    if case_number and not re.fullmatch(r"（[0-9]{4}）[\u3400-\u9fffA-Za-z][\u3400-\u9fffA-Za-z0-9\-—]*[0-9]号", number):
        return finish("请提供含年份、法院代字、案件类型和序号的完整案号，当前案号待核。")
    try:
        with get_db() as conn:
            # The two fields come from the same article version. Never truncate a large
            # article and then assert that something is absent from it.
            columns = {r[1] for r in conn.execute("PRAGMA table_info(national_law_articles)")}
            fields = [f"n.{key}" if key in columns else "NULL" for key in _LAW_FIELDS]
            join = " LEFT JOIN national_law_articles n ON n.article_id=a.id" if "article_id" in columns else ""
            extra = ",n.article_id," + ",".join(fields) if join else ""
            row = conn.execute(
                "SELECT substr(a.title,1,500),CASE WHEN length(CAST(a.content AS BLOB))<=? THEN a.content END"
                + extra + " FROM articles a" + join + " WHERE a.id=?", (_LIMIT, article_id)).fetchone()
    except sqlite3.Error:
        return finish("本地资料暂时无法读取，待核。")
    if row is None:
        return finish("指定文章已不存在，待核。")
    result["title"] = row[0] or "未命名文章"
    if join and row[2] is not None:
        result["law"] = dict(zip(_LAW_FIELDS, row[3:]))
    if not isinstance(row[1], str) or not row[1].strip():
        return finish("正文为空、不可读或超过 4 MiB，请打开原文核对。")
    source = plain_text(row[1])
    if not source or len(source) > 500000:
        return finish("正文为空或超过 50 万字，待核。")
    if number:
        result["case_number_matched"] = number in normalize_case_no(source)
    # Match a single continuous passage and retain its real characters and offsets.
    # CitationIndex guards against matching part of a longer number.
    hits = CitationIndex([source]).find(quote.strip(), verbatim=True, limit=2)
    if not hits:
        return finish("未逐字定位到连续引文，请核对标点、空格及原文。")
    _, start, end = hits[0][0]
    result.update(quote_matched=True, quote=source[start:end], context=source[max(0, start-120):end+120],
                  offset=start, multiple_matches=len(hits) > 1)
    if number and not result["case_number_matched"]:
        return finish("引文已定位，指定案号在同一正文未命中，待核。")
    result["matched"] = True
    return finish("正文有多处匹配，仅展示首处，请核对上下文。" if len(hits) > 1 else "已定位正文，按原文展示。")


def preview_draft(task, render_study, text, page=1):
    """Inspect an in-memory DOCX using the task's export preset, without rendering pages."""
    if not isinstance(text, str) or not text.strip() or len(text) > 16000 or _INVALID.search(text):
        raise HTTPException(422, "请提供不超过 16000 字的有效文书正文。")
    if type(page) is not int or page != 1:
        raise HTTPException(422, "仅支持整份文书的结构检查，请省略页码。")
    if not render_study:
        raise HTTPException(503, "当前无法使用 Word 排版。")
    # Do not export a workflow record, prior answer or knowledge package.
    draft = dict(state="done", result=text, request=task.get("request", ""), agent=task.get("agent", ""))
    try:
        response = export(draft, None, None, None, render_study, fmt="docx",
                          layout=task.get("layout", "legal_standard"))
        layout = _inspect(response.body)
    except (HTTPException, BadZipFile, CompressionError, ET.XMLSyntaxError, Image.DecompressionBombError,
            OSError, ValueError, RuntimeError, KeyError, TypeError):
        raise HTTPException(422, "无法检查文书结构，请核对正文和所选版式。") from None
    warnings = []
    if re.search(r"【(?:待填|待补|待核|待定)[^】]*】|\{\{[^}]+\}\}|\[\[E\d+\]\]", text):
        warnings.append("正文可能含未替换的占位符或证据编号，请核对。")
    if any(len(line) > 800 for line in text.splitlines()):
        warnings.append("存在超过 800 字的单行正文，请核对分段。")
    if layout["page_breaks"] or layout["page_break_before"]:
        warnings.append("存在手动分页设置，请在 Word 中核对分页位置。")
    return dict(preview="structure", layout=layout, warnings=warnings,
                note="只检查内存中的 Word 文档结构，未检查实际分页、视觉效果或事实依据，未保存文件。")

"""HTTP endpoints for the Fada knowledge catalog."""

from __future__ import annotations

import datetime
import html
import json
import re
import sqlite3
from typing import List, Optional

import aiofiles
from bs4 import BeautifulSoup
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import ai_config as ai_config_module
from . import knowledge_search
from .article_paragraphs import rebuild_article_paragraphs
from .fada_catalog import FadaCatalog, _fada_facets, _filter_fada_items
from .fada_resources import is_fada_batch_27, render_page


class FadaQaWordRequest(BaseModel):
    item_id: str = ""
    batch: str = ""
    url: str = ""
    date: str = ""
    source_label: str = ""
    source_summary: bool = False
    question: str
    answer: str


class FadaAiSummaryRequest(BaseModel):
    item_id: str


class FadaCaseLinksPayload(BaseModel):
    case_ids: List[int] = []
    summary: str = ""


def _generate_fada_qa_docx(data: FadaQaWordRequest) -> bytes:
    """生成单条法答网答问 Word 文档"""
    from io import BytesIO
    from docx import Document
    from docx.shared import Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn

    def set_font(run, size=12, bold=False, font="宋体"):
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.name = font
        run._element.rPr.rFonts.set(qn("w:eastAsia"), font)

    def add_body_paragraph(text: str, bold: bool = False):
        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = Pt(24)
        p.paragraph_format.space_after = Pt(6)
        run = p.add_run(text)
        set_font(run, 12, bold=bold)
        return p

    doc = Document()
    for section in doc.sections:
        section.page_width = Cm(21)
        section.page_height = Cm(29.7)
        section.top_margin = Cm(2.54)
        section.bottom_margin = Cm(2.54)
        section.left_margin = Cm(3.17)
        section.right_margin = Cm(3.17)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(12)
    title_run = title.add_run("法答网精选答问")
    set_font(title_run, 18, bold=True, font="宋体")

    if data.batch:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(10)
        run = p.add_run(data.batch)
        set_font(run, 11, font="宋体")

    meta_parts = []
    if data.date:
        meta_parts.append(f"发布时间：{data.date}")
    if data.url:
        meta_parts.append(f"来源链接：{data.url}")
    if data.source_label:
        meta_parts.append(f"刊载来源：{data.source_label}")
    if meta_parts:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(12)
        run = p.add_run(" | ".join(meta_parts))
        set_font(run, 10, font="宋体")

    add_body_paragraph("问题", bold=True)
    add_body_paragraph(data.question.strip())

    add_body_paragraph("答疑整理" if data.source_summary else "答复", bold=True)
    for para in re.split(r"\n\s*\n", data.answer.strip()):
        if para.strip():
            add_body_paragraph(para.strip())

    output = BytesIO()
    doc.save(output)
    output.seek(0)
    return output.getvalue()


def _fada_clean_batch_title(text: str) -> str:
    """清洗官网搜索结果中可能夹带的 HTML 标记。"""
    if not text:
        return ""
    text = html.unescape(str(text))
    text = BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", "", text).strip()


def _fada_batch_key(text: str) -> str:
    return _fada_clean_batch_title(text)


def _fada_sort_batches(data: list[dict]) -> list[dict]:
    def sort_key(item: dict) -> tuple[str, str]:
        return (item.get("publish_date") or "", item.get("crawl_time") or "")

    return sorted(data, key=sort_key, reverse=True)


def _fada_has_batch(data: list[dict], title: str, url: str) -> bool:
    title_key = _fada_batch_key(title)
    url = (url or "").strip()
    for item in data:
        if title_key and _fada_batch_key(item.get("title", "")) == title_key:
            return True
        if url and (item.get("url") or "").strip() == url:
            return True
    return False


def _fada_data_summary(data: list[dict], latest_title: str = "", latest_url: str = "") -> dict:
    total_qa = sum(len(item.get("qa_pairs", [])) for item in data)
    latest_item = data[0] if data else {}
    return {
        "total": total_qa,
        "totalBatches": len(data),
        "latestLocalBatch": latest_item.get("title") or latest_title,
        "latestLocalUrl": latest_item.get("url") or latest_url,
        "latestPublishDate": latest_item.get("publish_date", ""),
    }


def _fada_js_data_from_batches(data: list[dict]) -> list[dict]:
    js_data = []
    for item in data:
        for qa in item.get("qa_pairs", []):
            js_data.append({
                "batch": item.get("title", ""),
                "url": item.get("url", ""),
                "date": item.get("publish_date", "未知日期"),
                "question": qa.get("question", ""),
                "answer": qa.get("answer", ""),
            })
    return js_data


def _refresh_fada_html_data(data: list[dict]) -> None:
    """Compatibility adapter: pages merge current data without mutating shipped HTML."""
    return None


def _run_fada_crawler(catalog: FadaCatalog, latest_title: str, latest_url: str) -> dict:
    import importlib.util

    crawler_path = catalog.resource_dir / "crawl_fada.py"
    if not crawler_path.exists():
        raise RuntimeError("未找到法答网爬虫脚本")

    spec = importlib.util.spec_from_file_location("crawl_fada", str(crawler_path))
    if not spec or not spec.loader:
        raise RuntimeError("无法加载法答网爬虫脚本")
    crawl_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(crawl_module)
    crawl_module._DATA_DIR = str(catalog.data_path.parent)
    if not catalog.data_path.exists():
        catalog.save_raw_batches(catalog.load_raw_batches())

    latest_title = _fada_clean_batch_title(latest_title)
    latest_url = (latest_url or "").strip()
    if latest_title and latest_url:
        existing_links = getattr(crawl_module, "links", [])
        title_key = _fada_batch_key(latest_title)
        has_link = any(
            _fada_batch_key(title) == title_key or (url and url == latest_url)
            for title, url in existing_links
        )
        if not has_link:
            crawl_module.links = [(latest_title, latest_url)] + existing_links

    data = crawl_module.crawl_all_links(incremental=True)
    order = {
        _fada_batch_key(title): idx
        for idx, (title, _url) in enumerate(getattr(crawl_module, "links", []))
    }
    data.sort(key=lambda item: order.get(_fada_batch_key(item.get("title", "")), 9999))
    crawl_module.save_data(data)
    _refresh_fada_html_data(data)
    return _fada_data_summary(data, latest_title, latest_url)


def _fetch_fada_update():
    """同步函数：访问 court.gov.cn 搜索页，提取最新批次信息"""
    import urllib.request
    import urllib.error
    import urllib.parse
    import re as _re

    search_url = 'https://www.court.gov.cn/search.html?content=' + urllib.parse.quote('法答网精选答问')
    req_headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
        'Referer': 'https://www.court.gov.cn/'
    }
    req = urllib.request.Request(search_url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        html = resp.read().decode('utf-8')

    # 先在 <li> 中查找包含法答网精选答问的链接（更精准）
    li_pattern = r'<a[^>]*href="([^"]*)"[^>]*title="([^"]*法答网精选答问[^"]*)"[^>]*>|<a[^>]*title="([^"]*法答网精选答问[^"]*)"[^>]*href="([^"]*)"[^>]*>'
    matches = _re.findall(li_pattern, html, _re.IGNORECASE)
    if matches:
        batch_text = None
        href = None
        for m in matches:
            if m[1]:  # 模式1: href在前, title在后
                href = m[0]
                batch_text = m[1]
            elif m[3]:  # 模式2: title在前, href在后
                href = m[3]
                batch_text = m[2]
            if href and batch_text:
                break
        if href and batch_text:
            if href.startswith('/'):
                href = 'https://www.court.gov.cn' + href
            elif not href.startswith('http'):
                href = 'https://www.court.gov.cn/' + href
            return {"success": True, "batch": _fada_clean_batch_title(batch_text), "url": href}
        return {"success": False, "error": "解析搜索结果失败"}

    # 回退到原模式
    pattern = r'<a[^>]*href="([^"]*)"[^>]*>([^<]*法答网精选答问[^<]*第[^<]*批[^<]*)</a>'
    matches = _re.findall(pattern, html, _re.IGNORECASE)
    if matches:
        href, text = matches[0]
        if href.startswith('/'):
            href = 'https://www.court.gov.cn' + href
        elif not href.startswith('http'):
            href = 'https://www.court.gov.cn/' + href
        return {"success": True, "batch": _fada_clean_batch_title(text), "url": href}
    return {"success": False, "error": "未找到最新批次信息，请检查网络连接或稍后重试"}


def _fada_case_article(conn: sqlite3.Connection, item: dict, display_summary: str, compute_hash) -> int:
    """将一条法答网答问稳定映射为知识库文章，供案件研究复用。"""
    item_id = str(item.get("id") or "").strip()
    source_hash = compute_hash(f"fada-wang:{item_id}")
    row = conn.execute("SELECT id FROM articles WHERE source_hash=?", (source_hash,)).fetchone()
    holding = (display_summary or item.get("holding") or item.get("summary") or "").strip()[:1200]
    legal_basis = item.get("legal_basis") or []
    source_location = " · ".join(
        str(value) for value in [item.get("batch"), item.get("topic"), item.get("procedure")] if value
    )
    content = "\n".join([
        "<h2>问题</h2>",
        f"<p>{html.escape(item.get('question') or '')}</p>",
        "<h2>核心结论</h2>",
        f"<p>{html.escape(holding)}</p>",
        "<h2>权威答疑原文</h2>",
        f"<p>{html.escape(item.get('answer') or '').replace(chr(10), '<br>')}</p>",
        "<h2>法律依据</h2>",
        f"<p>{html.escape('；'.join(legal_basis) or '未抽取到明确法律依据')}</p>",
        "<h2>来源定位</h2>",
        f"<p>{html.escape(source_location)} · 第 {int(item.get('idx') or 0)} 条</p>",
    ])
    title = f"法答网｜{item.get('question') or '精选答问'}"
    domains = [value for value in [item.get("topic"), item.get("procedure")] if value]
    tags = list(dict.fromkeys(["法答网精选答问", *domains, *(item.get("keywords") or [])[:5]]))
    now = datetime.datetime.now().isoformat()
    if row:
        article_id = int(row["id"])
        conn.execute(
            """
            UPDATE articles
            SET title=?, content=?, summary=?, domains=?, source_type='fada',
                source_url=?, source_filename=?, tags=?
            WHERE id=?
            """,
            (
                title, content, holding, json.dumps(domains, ensure_ascii=False),
                item.get("url") or "", item_id, json.dumps(tags, ensure_ascii=False), article_id,
            ),
        )
    else:
        cur = conn.execute(
            """
            INSERT INTO articles
            (title, content, summary, domains, source_type, source_url, source_filename,
             source_hash, created_at, tags)
            VALUES (?, ?, ?, ?, 'fada', ?, ?, ?, ?, ?)
            """,
            (
                title, content, holding, json.dumps(domains, ensure_ascii=False),
                item.get("url") or "", item_id, source_hash, now, json.dumps(tags, ensure_ascii=False),
            ),
        )
        article_id = int(cur.lastrowid)
    rebuild_article_paragraphs(conn, article_id, content)
    return article_id


def create_router(catalog: FadaCatalog, *, get_db, compute_hash, call_ai, ensure_case_research_project):
    router = APIRouter()

    @router.get("/fada-wang")
    async def fada_wang_page():
        """返回法答网页面，每次从源文件读取，添加防缓存头确保获取最新版本"""
        if catalog.source_path.exists():
            async with aiofiles.open(str(catalog.source_path), mode='r', encoding='utf-8') as f:
                content = await f.read()
            content = render_page(content, catalog.load_public_batches())
            headers = {
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
            return HTMLResponse(content=content, headers=headers)
        else:
            raise HTTPException(status_code=404, detail="法答网页面不存在")


    @router.post("/api/fada-word")
    async def generate_fada_word(request: FadaQaWordRequest):
        """生成单条法答网答问 Word 文档"""
        if request.item_id or is_fada_batch_27(_fada_clean_batch_title(request.batch)):
            item = next(
                (entry for entry in catalog.load_structured_items()
                 if (entry["id"] == request.item_id if request.item_id else
                     entry["batch"] == request.batch and entry["question"] == request.question)),
                None,
            )
            if not item:
                raise HTTPException(status_code=404, detail="未找到对应答问，请重新打开法答网页面。")
            request = FadaQaWordRequest(
                batch=item["batch"], url=item["url"], date=item["date"],
                question=item["question"], answer=item["answer"],
                source_label=item.get("source_label", ""), source_summary=item.get("source_summary", False),
            )
        try:
            content = _generate_fada_qa_docx(request)
            from fastapi.responses import StreamingResponse
            from io import BytesIO
            from urllib.parse import quote

            safe_question = re.sub(r'[\\/:*?"<>|\s]+', "_", request.question.strip())[:40].strip("_")
            filename = f"法答网精选答问_{safe_question or '答问'}_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}.docx"
            filename_encoded = quote(filename)

            return StreamingResponse(
                BytesIO(content),
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename_encoded}"}
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"生成文档失败: {str(e)}")


    @router.get("/api/fada-items")
    async def get_fada_items(
        q: str = "",
        topic: str = "",
        batch: str = "",
        legal_basis: str = "",
        procedure: str = "",
        expert: str = "",
        ids: str = "",
        search_field: str = "all",
        limit: int = 80,
        offset: int = 0,
    ):
        """返回结构化法答网问答，支持关键词与多维筛选。"""
        try:
            items = catalog.load_structured_items(include_notes=True)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"读取法答网数据失败: {e}")
        filtered = _filter_fada_items(
            items,
            q=q,
            topic=topic,
            batch=batch,
            legal_basis=legal_basis,
            procedure=procedure,
            expert=expert,
            ids=ids,
            search_field=search_field,
        )
        safe_limit = max(1, min(limit, 300))
        safe_offset = max(0, offset)
        return {
            "total": len(filtered),
            "items": filtered[safe_offset:safe_offset + safe_limit],
            "facets": _fada_facets(filtered if q else items),
        }


    @router.get("/api/fada-facets")
    async def get_fada_facets():
        """返回法答网专题、依据、批次、专家等聚合计数。"""
        try:
            items = catalog.load_structured_items()
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"读取法答网数据失败: {e}")
        return {"total": len(items), **_fada_facets(items)}


    @router.get("/api/fada-notes")
    async def get_fada_notes(id: Optional[str] = None):
        """获取法答网笔记（全部或指定ID）"""
        notes = catalog.load_notes()
        if id:
            return {"id": id, "content": notes.get(id, "")}
        return notes


    @router.post("/api/fada-notes")
    async def save_fada_note(request: Request):
        """保存法答网笔记"""
        data = await request.json()
        note_id = data.get("id")
        content = data.get("content", "")
        if not note_id:
            raise HTTPException(status_code=400, detail="Missing note id")
        notes = catalog.load_notes()
        if content:
            notes[note_id] = content
        else:
            notes.pop(note_id, None)
        catalog.save_notes(notes)
        return {"success": True}


    @router.delete("/api/fada-notes")
    async def delete_fada_note(id: Optional[str] = None):
        """删除法答网笔记"""
        if not id:
            raise HTTPException(status_code=400, detail="Missing note id")
        notes = catalog.load_notes()
        notes.pop(id, None)
        catalog.save_notes(notes)
        return {"success": True}


    @router.get("/api/fada-check-update")
    async def fada_check_update():
        """检测法答网是否有新批次发布；发现更新时自动爬取并刷新本地数据。"""
        import asyncio
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, _fetch_fada_update)
            if not result.get("success"):
                return result

            latest_title = _fada_clean_batch_title(result.get("batch", ""))
            latest_url = result.get("url", "")
            result["batch"] = latest_title
            existing_data = catalog.load_raw_batches()
            if _fada_has_batch(existing_data, latest_title, latest_url):
                sorted_data = _fada_sort_batches(existing_data)
                refreshed = sorted_data != existing_data
                if refreshed:
                    catalog.save_raw_batches(sorted_data)
                    _refresh_fada_html_data(sorted_data)
                return {
                    **result,
                    "hasUpdate": False,
                    "updated": False,
                    "refreshed": refreshed,
                    **_fada_data_summary(sorted_data, latest_title, latest_url),
                }

            update_summary = await loop.run_in_executor(None, _run_fada_crawler, catalog, latest_title, latest_url)
            return {
                **result,
                "hasUpdate": True,
                "updated": True,
                **update_summary,
            }
        except RuntimeError as e:
            return {"success": False, "hasUpdate": True, "updated": False, "error": str(e)}
        except Exception as e:
            err_msg = str(e)
            if 'timed out' in err_msg.lower() or 'timeout' in err_msg.lower():
                return {"success": False, "error": "连接最高人民法院网站超时，请检查网络后重试"}
            if 'HTTPError' in type(e).__name__:
                return {"success": False, "error": f"服务器返回错误，请稍后重试"}
            return {"success": False, "error": f"请求失败: {e}"}


    # ── 法答网 AI增强 API ─────────────────────────

    @router.post("/api/fada-summary")
    async def summarize_fada_holding(request: FadaAiSummaryRequest):
        """仅依据单条法答网原文，用 DeepSeek V4.1 Flash 提炼可读的核心结论。"""
        item_id = (request.item_id or "").strip()
        if not item_id:
            raise HTTPException(status_code=400, detail="缺少答问标识")

        try:
            item = next(
                (entry for entry in catalog.load_structured_items(include_notes=False) if entry.get("id") == item_id),
                None,
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"读取法答网数据失败: {e}")
        if not item:
            raise HTTPException(status_code=404, detail="未找到对应答问")

        legal_basis = "；".join(item.get("legal_basis", [])[:6]) or "未抽取到明确法律依据"
        source_answer = (item.get("answer") or "").strip()[:18000]
        source_heading = "答疑整理" if item.get("source_summary") else "权威答疑原文"
        messages = [
            {
                "role": "system",
                "content": (
                    "你是法律专业编辑。请仅依据给出的单条法答网材料提炼“核心结论”。\n"
                    "要求：\n"
                    "1. 只输出 1—3 句完整中文，不要标题、序号、引号或免责声明；\n"
                    "2. 优先写明裁判规则、适用条件及必要的例外/限制；\n"
                    "3. 材料为答疑整理时应注明。不得补充材料没有的法律规则、事实或结论；材料不足时应如实保守表述；\n"
                    "4. 用词准确、简洁，适合直接作为办案速览。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"【问题】\n{item.get('question', '')}\n\n"
                    f"【法律依据线索】\n{legal_basis}\n\n"
                    f"【{source_heading}】\n{source_answer}\n\n"
                    "请据此提炼核心结论。"
                ),
            },
        ]

        try:
            answer, _reasoning, actual_model = await call_ai(
                ai_config_module.effective_purpose_model("fada_conclusion"), messages, temperature=0.1, max_tokens=420, continuation_tokens=180, max_continuations=0
            )
            summary = re.sub(r"\s+", " ", (answer or "").strip())
            if not summary:
                raise HTTPException(status_code=502, detail="AI 未返回有效的核心结论")
            return {
                "item_id": item_id,
                "summary": summary[:900],
                "model_used": actual_model,
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"AI 总结失败: {str(e)}")


    @router.get("/api/fada-case-links/{item_id}")
    def get_fada_case_links(item_id: str):
        item = next(
            (entry for entry in catalog.load_structured_items(include_history=True) if entry.get("id") == item_id),
            None,
        )
        if not item:
            raise HTTPException(status_code=404, detail="未找到对应答问")
        source_hash = compute_hash(f"fada-wang:{item_id}")
        conn = get_db()
        rows = conn.execute(
            """
            SELECT DISTINCT rp.case_id
            FROM articles a
            JOIN research_project_articles rpa ON rpa.article_id=a.id
            JOIN research_projects rp ON rp.id=rpa.project_id
            WHERE a.source_hash=? AND rp.case_id IS NOT NULL
            """,
            (source_hash,),
        ).fetchall()
        conn.close()
        return {"item_id": item_id, "case_ids": [int(row["case_id"]) for row in rows]}


    @router.post("/api/fada-case-links/{item_id}")
    def save_fada_case_links(item_id: str, payload: FadaCaseLinksPayload):
        item = next(
            (entry for entry in catalog.load_structured_items(include_notes=False) if entry.get("id") == item_id),
            None,
        )
        if not item:
            raise HTTPException(status_code=404, detail="未找到对应答问")
        case_ids = list(dict.fromkeys(int(value) for value in payload.case_ids if int(value) > 0))
        if not case_ids:
            raise HTTPException(status_code=400, detail="请至少选择一个案件")
        conn = get_db()
        placeholders = ",".join("?" for _ in case_ids)
        valid_rows = conn.execute(
            f"""
            SELECT id FROM case_manager_cases
            WHERE id IN ({placeholders}) AND COALESCE(source_status, 'active')='active'
            """,
            case_ids,
        ).fetchall()
        valid_ids = [int(row["id"]) for row in valid_rows]
        if not valid_ids:
            conn.close()
            raise HTTPException(status_code=404, detail="未找到可关联的案件")
        article_id = _fada_case_article(conn, item, (payload.summary or "").strip(), compute_hash)
        now = datetime.datetime.now().isoformat()
        for case_id in valid_ids:
            project_id = ensure_case_research_project(conn, case_id)
            conn.execute(
                """
                INSERT OR IGNORE INTO research_project_articles
                (project_id, article_id, added_from, created_at)
                VALUES (?, ?, 'fada', ?)
                """,
                (project_id, article_id, now),
            )
            conn.execute("UPDATE research_projects SET updated_at=? WHERE id=?", (now, project_id))
        conn.commit()
        knowledge_search.after_article_commit(conn, [article_id])
        conn.close()
        return {
            "success": True,
            "item_id": item_id,
            "article_id": article_id,
            "case_ids": valid_ids,
            "linked_count": len(valid_ids),
        }

    return router

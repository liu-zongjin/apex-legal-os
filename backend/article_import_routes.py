"""Article submissions, Feishu ingestion and local source file actions."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import re
import sqlite3
import subprocess
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, NamedTuple

import aiofiles
from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from . import article_authors
from .article_document_import import parse_docx, parse_txt, parse_xlsx
from .article_paragraphs import _plain_article_text
from .article_text import (
    _find_explore_article,
    _valid_explore_original,
    ensure_meaningful_weixin_content,
    extract_summary,
    extract_title_from_text,
    html_to_processing_text,
    is_meaningful_article_text,
    normalize_content,
)
from .article_web_import import fetch_toutiao_article_async
from .authoritative_legal_search import is_authoritative_url
from .domain_classification import classify_domains


logger = logging.getLogger(__name__)


class ArticleImportRoutes(NamedTuple):
    submissions: APIRouter
    local_files: APIRouter
    submit_url: Callable
    import_feishu_article_url: Callable


class _FeishuArticleSubmitRequest:
    """Minimal request adapter so Feishu imports follow the normal URL workflow."""
    headers = {"content-type": "application/json"}

    def __init__(self, url: str):
        self._body = {"url": url}

    async def json(self):
        return self._body


def create_routers(
    get_db,
    *,
    get_upload_dir,
    save_article,
    get_summary_task,
    fetch_webpage,
    fetch_weixin_article_async,
    parse_pdf,
    parse_pdf_as_pages,
    require_remote_management_enabled,
) -> ArticleImportRoutes:
    # The catalog sits between these two groups in the application route order.
    router = APIRouter()

    @router.post("/api/submit/url")
    async def submit_url(request: Request, background_tasks: BackgroundTasks):
        if "application/x-ndjson" not in request.headers.get("accept", ""):
            return await _submit_url(request, background_tasks)

        from fastapi.responses import StreamingResponse

        # Cache the request data before StreamingResponse starts monitoring disconnects.
        if "application/json" in request.headers.get("content-type", ""):
            await request.body()
        else:
            await request.form()

        async def events():
            queue = asyncio.Queue()

            async def run():
                try:
                    result = await _submit_url(request, background_tasks, lambda phase: queue.put_nowait({"phase": phase}))
                    queue.put_nowait({"result": result})
                except HTTPException as exc:
                    queue.put_nowait({"error": exc.detail})

            task = asyncio.create_task(run())
            try:
                while True:
                    event = await queue.get()
                    yield json.dumps(event, ensure_ascii=False) + "\n"
                    if "phase" not in event:
                        break
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

        return StreamingResponse(events(), media_type="application/x-ndjson", background=background_tasks,
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


    async def _submit_url(request, background_tasks, report=lambda _phase: None):
        """提交网页链接（支持 JSON 和 Form 格式）

        支持从探索传入预抓取的正文内容（content），跳过重复抓取，
        保证排版与手动添加链接完全一致。
        """
        try:
            explore_result = False
            data = {}
            # 尝试解析 JSON 格式
            content_type = request.headers.get("content-type", "")
            if "application/json" in content_type:
                body = await request.json()
                url = body.get("url", "")
                fetch_url = body.get("fetch_url", "") or url
                title_override = body.get("title", "")
                source_override = body.get("source", "")
                domain_override = body.get("domain", "")
                # 探索预抓取的正文（保留段落结构）
                pre_content = body.get("content", "")
                pre_author = body.get("author", "") or ""
                explore_result = body.get("explore_result") is True
            else:
                data_form = await request.form()
                url = data_form.get("url", "")
                fetch_url = url
                title_override = ""
                source_override = ""
                domain_override = ""
                pre_content = ""
                pre_author = ""

            if not url:
                raise HTTPException(status_code=400, detail="URL不能为空")
            if explore_result:
                if not _valid_explore_original(url):
                    raise HTTPException(status_code=400, detail="探索结果的原文链接无效")
                with get_db() as conn:
                    existing = _find_explore_article(conn, url)
                if existing:
                    return {"success": False, "duplicate": True, "id": existing, "title": title_override}
            if fetch_url != url and not (is_authoritative_url(url) and is_authoritative_url(fetch_url)):
                raise HTTPException(status_code=400, detail="仅权威官网结果可使用独立文档提取地址")

            # ── 核心修复：探索预抓内容直接使用，跳过重复 fetch_webpage ──
            # 这样保证了排版与手动添加链接完全一致（extract_text_with_structure + normalize_content）
            if pre_content:
                report("provided_content")
                # 预抓内容已包含正确的段落结构，再过一次 normalize_content 确保排版一致
                content = normalize_content(pre_content)
                # 从预抓内容中提取标题
                title = title_override if title_override else extract_title_from_text(pre_content, "")
                author = pre_author
            elif 'mp.weixin.qq.com' in fetch_url:
                report("wechat")
                # 微信公众号：优先用浏览器动态加载，静态 requests 容易只拿到装饰图或残缺正文。
                try:
                    data = await fetch_weixin_article_async(fetch_url)
                    # 动态请求成功不等于正文提取成功。质量不足时立即转静态抓取；
                    # 部分微信文章在浏览器执行脚本后 DOM 反而会丢失原始正文。
                    ensure_meaningful_weixin_content(data.get("content", ""), fetch_url)
                except Exception as weixin_e:
                    logger.debug("Weixin dynamic import failed, trying static HTML (%s)",
                                 type(weixin_e.__cause__ or weixin_e).__name__)
                    report("wechat_fallback")
                    try:
                        data = await run_in_threadpool(fetch_webpage, fetch_url)
                    except Exception as static_e:
                        raise HTTPException(
                            status_code=400,
                            detail=f"微信公众号正文抓取失败：动态抓取失败：{weixin_e}；静态抓取失败：{static_e}"
                        )
                content = data["content"]
                ensure_meaningful_weixin_content(content, fetch_url)
                title = data["title"]
                if title_override:
                    title = title_override
                else:
                    title_override = title
                author = data.get("author", "")
            elif 'toutiao.com' in fetch_url:
                report("web")
                # 今日头条：异步抓取
                data = await fetch_toutiao_article_async(fetch_url)
                content = data["content"]
                title = data["title"]
                if title_override:
                    title = title_override
                else:
                    title_override = title
                author = data.get("author", "")
            else:
                # 普通链接：抓取 + 排版（与手动添加链接完全相同）
                report("web")
                data = await run_in_threadpool(fetch_webpage, fetch_url)
                content = data["content"]
                title = data["title"]
                if title_override:
                    title = title_override
                else:
                    title_override = title
                author = data.get("author", "")
            report("check_content")
            processing_text = await run_in_threadpool(html_to_processing_text, content)
            if not is_meaningful_article_text(processing_text, min_len=50):
                if 'mp.weixin.qq.com' in url and '<img' in content:
                    raise HTTPException(
                        status_code=400,
                        detail="该微信文章正文主要以图片或动态内容呈现，系统未能识别出足够的可检索文字；请尝试复制正文粘贴导入，或上传原始文档。"
                    )
                if explore_result or len(content) < 50:
                    raise HTTPException(status_code=400, detail="无法提取有效正文，请检查链接是否可访问")
            # 先用规则摘要完成入库；AI 摘要在响应返回后于后台更新。
            summary_source = processing_text if processing_text else content
            report("prepare")
            summary = await run_in_threadpool(extract_summary, summary_source)
            domains = await run_in_threadpool(classify_domains, summary_source, title=title, summary=summary)

            auto_author = article_authors.identify_author(
                title, processing_text, url, byline=author, account=data.get("account", "")
            )
            tags = [f"来源:{source_override}"] if source_override else []

            try:
                report("save")
                await asyncio.sleep(0)  # Let the stream emit the save stage before the database write.
                article_id = save_article(
                    title=title, content=content, summary=summary,
                    domains=domains, source_type="url", source_url=url,
                    tags=tags, check_duplicate=True, auto_author=auto_author,
                )
                ai_summary_pending = is_meaningful_article_text(summary_source, min_len=80)
                if ai_summary_pending:
                    background_tasks.add_task(
                        get_summary_task(),
                        article_id,
                        title,
                        summary_source,
                        summary,
                    )
                return {
                    "success": True,
                    "id": article_id,
                    "title": title,
                    "domains": domains,
                    "summary": summary,
                    "ai_summary": False,
                    "ai_summary_pending": ai_summary_pending,
                    "ocr_used": data.get("ocr_used", False),
                    "vision_used": data.get("vision_used", False),
                }
            except (ValueError, sqlite3.IntegrityError) as e:
                if explore_result:
                    with get_db() as conn:
                        existing = _find_explore_article(conn, url, content)
                    if not existing:
                        raise HTTPException(status_code=409, detail="无法定位相同正文，请先核对知识库中的相似文章")
                    return {"success": False, "duplicate": True, "id": existing, "title": title}
                if isinstance(e, sqlite3.IntegrityError):
                    raise
                # 重复文章
                # 返回既有文章 id，供飞书在此前摘要生成失败时继续重试；普通前端
                # 仍可按 duplicate 字段维持原有交互。
                conn = get_db()
                try:
                    existing = conn.execute(
                        "SELECT id,title,content,summary FROM articles WHERE source_url=? ORDER BY id DESC LIMIT 1",
                        (url,),
                    ).fetchone()
                finally:
                    conn.close()
                existing_text = html_to_processing_text(existing["content"] or "") if existing else ""
                return {
                    "success": False,
                    "duplicate": True,
                    "message": str(e),
                    "id": existing["id"] if existing else None,
                    "title": existing["title"] if existing else title,
                    "summary": existing["summary"] if existing else "",
                    "ai_summary": False,
                    "ai_summary_pending": bool(existing and is_meaningful_article_text(existing_text, min_len=80)),
                }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"抓取失败：{str(e)}")


    @router.post("/api/submit/file")
    async def submit_file(
        background_tasks: BackgroundTasks,
        file: UploadFile = File(...),
        pdf_image_mode: int = Form(0),
    ):
        """上传文档文件。

        pdf_image_mode=1 且文件为 PDF 时走「PDF 不解析为文本」模式：
        逐页渲染为图片平铺进正文，文字层仅供阅读时选中文字作笔记。
        """
        suffix = Path(file.filename).suffix.lower()
        if suffix not in ['.pdf', '.docx', '.doc', '.txt', '.xlsx', '.xls']:
            raise HTTPException(status_code=400, detail="仅支持 PDF、Word (.docx)、Excel (.xlsx)、TXT 格式")
        spreadsheet = suffix in ('.xlsx', '.xls')
        stored_filename = f"{uuid.uuid4().hex}--{Path(file.filename).name}" if spreadsheet else file.filename
        save_path = get_upload_dir() / stored_filename
        payload = await file.read(20 * 1024 * 1024 + 1) if spreadsheet else await file.read()
        if spreadsheet and len(payload) > 20 * 1024 * 1024:
            raise HTTPException(413, "表格超过 20MB，请拆分后导入")
        async with aiofiles.open(str(save_path), 'wb') as f:
            await f.write(payload)
        try:
            # 解析放入线程池执行：扫描件 OCR 内含同步网络请求与 sleep，
            # 直接在事件循环中运行会阻塞整个服务长达数分钟
            if suffix == '.pdf' and pdf_image_mode:
                data = await run_in_threadpool(parse_pdf_as_pages, str(save_path))
                content = data["content"]
                title = data["title"]
                ocr_used = data.get("ocr_used", False)
                page_count = data.get("page_count", 0)
                plain_text = data.get("text", "")
                if len(re.sub(r'\s+', '', plain_text or '')) < 20:
                    raise HTTPException(
                        status_code=400,
                        detail="PDF 无法生成可选中文字层：页面既无文字层，本机 OCR 也未识别到内容，"
                               "请确认图像质量或关闭「PDF 不解析为文本」",
                    )
                # 摘要与领域打标使用页面提取文本，正文存按页平铺的图片 HTML
                summary = extract_summary(plain_text)
                domains = classify_domains(plain_text, title=title, summary=summary)
            else:
                if suffix == '.docx' or suffix == '.doc':
                    data = await run_in_threadpool(parse_docx, str(save_path))
                elif suffix == '.pdf':
                    data = await run_in_threadpool(parse_pdf, str(save_path))
                elif suffix in ('.xlsx', '.xls'):
                    data = await run_in_threadpool(parse_xlsx, str(save_path))
                    data["title"] = Path(file.filename).stem
                else:
                    data = await run_in_threadpool(parse_txt, str(save_path))
                content = data["content"]
                title = data["title"]
                ocr_used = data.get("ocr_used", False)
                page_count = data.get("page_count", 0)
                if len(content) < 20 and not spreadsheet:
                    if data.get("vision_used"):
                        raise HTTPException(status_code=400, detail="所选模型从 PDF 原页读取的文字过少，请检查扫描图像质量")
                    elif ocr_used:
                        raise HTTPException(status_code=400, detail="扫描件 OCR 识别结果为空，请检查 PDF 图像质量是否清晰")
                    elif suffix == '.pdf' and page_count > 0:
                        raise HTTPException(status_code=400, detail="PDF 文档没有可用正文，请检查文字层或扫描图像质量")
                    else:
                        raise HTTPException(status_code=400, detail="文档内容为空或无法解析")
                # 规则摘要随正文立即入库，AI 摘要改由后台生成。
                summary = extract_summary(content)
                plain_text = _plain_article_text(content)
                domains = classify_domains(plain_text, title=title, summary=summary)

            try:
                article_id = save_article(
                    title=title, content=content, summary=summary,
                    domains=domains, source_type="file", source_filename=stored_filename,
                    **({"word_source": data["word_source"]} if data.get("word_source") else {}),
                    auto_author=article_authors.identify_author(title, plain_text),
                )
                background_tasks.add_task(
                    get_summary_task(),
                    article_id,
                    title,
                    plain_text,
                    summary,
                )
                return {
                    "success": True,
                    "id": article_id,
                    "title": title,
                    "domains": domains,
                    "summary": summary,
                    "ai_summary": False,
                    "ai_summary_pending": True,
                    "ocr_used": ocr_used,
                    "vision_used": data.get("vision_used", False),
                    "pdf_pages": bool(pdf_image_mode and suffix == '.pdf'),
                }
            except ValueError as e:
                # 重复文章
                if spreadsheet:
                    save_path.unlink(missing_ok=True)
                return {"success": False, "duplicate": True, "message": str(e)}
        except HTTPException:
            if spreadsheet:
                save_path.unlink(missing_ok=True)
            raise
        except Exception as e:
            if spreadsheet:
                save_path.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail=f"解析失败：{str(e)}\n{traceback.format_exc()}")

    async def _import_feishu_article_url(url: str) -> Dict[str, Any]:
        # Reuse the same fetch, validation, de-duplication and article-list insertion
        # path as a link submitted from the local user interface.
        result = await submit_url(_FeishuArticleSubmitRequest(url), BackgroundTasks())
        # submit_url 把 AI 摘要任务加在入参 background_tasks 上，只有在通过
        # FastAPI 请求生命周期调用时才会被执行。飞书同步是直接函数调用，这里
        # 必须显式调度，否则新收录文章永远停留在规则摘要（正文片段）。
        if (
            result.get("ai_summary_pending")
            and result.get("id")
        ):
            article_id = int(result["id"])
            conn = get_db()
            try:
                row = conn.execute(
                    "SELECT title, content, summary FROM articles WHERE id=?", (article_id,)
                ).fetchone()
            finally:
                conn.close()
            if row:
                processing_text = html_to_processing_text(row["content"] or "")
                # 飞书同步不再派发一个无人跟踪的临时任务。等待摘要实际写入后再
                # 将表单记录标记为已同步，避免进程重启或调用失败后永久保留规则摘要。
                generate_summary = get_summary_task()
                ai_summary_saved = await generate_summary(
                    article_id,
                    row["title"] or "",
                    processing_text,
                    row["summary"] or "",
                )
                if ai_summary_saved:
                    result["ai_summary"] = True
                    result["ai_summary_pending"] = False
                    with get_db() as refreshed_conn:
                        refreshed = refreshed_conn.execute(
                            "SELECT summary FROM articles WHERE id=?", (article_id,)
                        ).fetchone()
                    if refreshed:
                        result["summary"] = refreshed["summary"] or result.get("summary", "")
                else:
                    # 交给飞书同步器保留“摘要待重试”状态，下一轮继续调用最新模型。
                    result["ai_summary_pending"] = True
        return result

    local_files = _create_local_file_router(
        get_upload_dir=get_upload_dir, save_article=save_article, get_summary_task=get_summary_task,
        parse_pdf=parse_pdf, require_remote_management_enabled=require_remote_management_enabled,
    )
    return ArticleImportRoutes(router, local_files, _submit_url, _import_feishu_article_url)


def _open_article_file(path: Path) -> None:
    try:
        system = platform.system()
        if system == "Darwin":
            subprocess.run(["open", str(path)], check=True)
        elif system == "Linux":
            subprocess.run(["xdg-open", str(path)], check=True)
        elif system == "Windows":
            os.startfile(str(path))
        else:
            raise HTTPException(status_code=500, detail=f"不支持的操作系统：{system}")
    except (OSError, subprocess.CalledProcessError) as exc:
        raise HTTPException(status_code=500, detail=f"打开文件失败：{exc}") from exc


_ARTICLE_EXTENSIONS = (".pdf", ".docx", ".doc", ".txt", ".xlsx", ".xls")


def _article_filename_key(name: str) -> str:
    stem, suffix = os.path.splitext(name.replace(" ", ""))
    return stem + (suffix.lower() if suffix.lower() in _ARTICLE_EXTENSIONS else suffix)


def _unique_local_match(candidates: Iterable[Path]) -> Path | None:
    matches = iter(candidates)
    match = next(matches, None)
    if next(matches, None) is not None:
        raise HTTPException(status_code=409, detail="找到多个匹配的文件或文件夹，请核对完整路径和扩展名")
    return match


def _resolve_import_path(path: Path) -> Path | None:
    if path.exists():
        return path
    # Only repair spacing and an omitted extension. A partial folder name
    # can point at a different case even if it has an identically named file.
    directory = next((parent for parent in path.parents if parent.exists()), None)
    if directory is None or not directory.is_dir():
        return None
    for part in path.relative_to(directory).parts[:-1]:
        exact = directory / part
        if exact.is_dir():
            directory = exact
            continue
        target = part.replace(" ", "")
        directory = _unique_local_match(
            item for item in directory.iterdir() if item.name.replace(" ", "") == target and item.is_dir()
        )
        if directory is None:
            return None

    exact = directory / path.name
    if exact.is_file():
        return exact
    name = _article_filename_key(path.name)
    names = {name}
    if not name.endswith(_ARTICLE_EXTENSIONS):
        names.update(name + extension for extension in _ARTICLE_EXTENSIONS)
    return _unique_local_match(
        item for item in directory.iterdir()
        if _article_filename_key(item.name) in names and item.is_file()
    )


def _create_local_file_router(
    *, get_upload_dir, save_article, get_summary_task, parse_pdf, require_remote_management_enabled,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/files/open")
    def open_file(filename: str, request: Request):
        """打开本地文件"""
        require_remote_management_enabled(request)
        file_path = get_upload_dir() / filename
        if not file_path.exists():
            raise HTTPException(status_code=404, detail=f"文件不存在：{filename}")

        _open_article_file(file_path)
        return {"success": True, "message": f"已打开：{filename}"}

    @router.post("/api/submit/localpath")
    async def submit_localpath(request: Request, background_tasks: BackgroundTasks, path: str = Form(...)):
        """通过本地文件路径导入文件（支持 PDF、Word、TXT 及无后缀文本文件）"""
        require_remote_management_enabled(request)
        local_path = _resolve_import_path(Path(path.strip()))
        if local_path is None:
            raise HTTPException(status_code=404, detail=f"文件不存在，请检查路径是否正确：{path}")
        if local_path.is_dir():
            raise HTTPException(status_code=400, detail=f"该路径是一个目录，请提供文件路径：{path}")

        suffix = local_path.suffix.lower()
        if suffix and suffix not in _ARTICLE_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"暂不支持该文件格式「{suffix or '无后缀'}」，支持：PDF、Word (.docx)、Excel (.xlsx)、TXT 及无后缀文本文件")

        try:
            # 解析放入线程池执行：扫描件 OCR 内含同步网络请求与 sleep，
            # 直接在事件循环中运行会阻塞整个服务长达数分钟
            if suffix == '.docx' or suffix == '.doc':
                data = await run_in_threadpool(parse_docx, str(local_path))
            elif suffix == '.pdf':
                data = await run_in_threadpool(parse_pdf, str(local_path))
            elif suffix in ('.xlsx', '.xls'):
                data = await run_in_threadpool(parse_xlsx, str(local_path))
            else:
                # .txt 或无后缀，尝试文本解析
                data = await run_in_threadpool(parse_txt, str(local_path))

            content = data["content"]
            # 若解析标题为空，用文件名（不含后缀）作为标题
            title = data.get("title") or local_path.stem or local_path.name
            ocr_used = data.get("ocr_used", False)
            page_count = data.get("page_count", 0)

            if len(content) < 20 and suffix not in ('.xlsx', '.xls'):
                if data.get("vision_used"):
                    raise HTTPException(status_code=400, detail="所选模型从 PDF 原页读取的文字过少，请检查扫描图像质量")
                elif ocr_used:
                    raise HTTPException(status_code=400, detail="扫描件 OCR 识别结果为空，请检查 PDF 图像质量是否清晰")
                elif suffix == '.pdf' and page_count > 0:
                    raise HTTPException(status_code=400, detail="PDF 文档没有可用正文，请检查文字层或扫描图像质量")
                else:
                    raise HTTPException(status_code=400, detail="文件内容为空或无法解析，请检查文件是否正常")

            # 规则摘要随正文立即入库，AI 摘要改由后台生成。
            summary = extract_summary(content)
            plain_text = _plain_article_text(content)
            domains = classify_domains(plain_text, title=title, summary=summary)

            try:
                article_id = save_article(
                    title=title,
                    content=content,
                    summary=summary,
                    domains=domains,
                    source_type="file",
                    source_localpath=str(local_path),
                    **({"word_source": data["word_source"]} if data.get("word_source") else {}),
                    auto_author=article_authors.identify_author(title, plain_text),
                )
                background_tasks.add_task(
                    get_summary_task(),
                    article_id,
                    title,
                    plain_text,
                    summary,
                )
                return {
                    "success": True,
                    "id": article_id,
                    "title": title,
                    "domains": domains,
                    "summary": summary,
                    "ai_summary": False,
                    "ai_summary_pending": True,
                    "ocr_used": ocr_used,
                    "vision_used": data.get("vision_used", False),
                    "source_localpath": str(local_path)
                }
            except ValueError as e:
                # 重复文章
                return {
                    "success": False,
                    "duplicate": True,
                    "message": str(e)
                }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"解析失败：{str(e)}\n{traceback.format_exc()}")


    @router.get("/api/files/open_localpath")
    def open_localpath(path: str, request: Request):
        """按本地绝对路径打开文件"""
        require_remote_management_enabled(request)
        found = _resolve_import_path(Path(path))
        if not found:
            raise HTTPException(status_code=404, detail=f"文件不存在：{path}")

        _open_article_file(found)
        return {"success": True, "message": f"已打开：{found.name}"}

    return router

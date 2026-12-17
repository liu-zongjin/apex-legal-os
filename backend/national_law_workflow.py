"""Review, import, and roll back official laws in the local library."""
from __future__ import annotations

import asyncio
import datetime
import json
import os
import re
import sqlite3
from typing import Any, Callable, Dict, Optional

from fastapi import HTTPException

from . import knowledge_search, national_law_documents
from .article_authors import missing_author, sanitize_author_name
from .article_paragraphs import rebuild_article_paragraphs
from .article_text import extract_summary, html_to_processing_text, is_meaningful_article_text
from .domain_classification import classify_domains
from .legal_knowledge import is_knowledge_article, mark_article_claims_needs_review
from .library_law_review import (
    law_candidate, law_document_kind, law_text_evidence, meeting_minutes_evidence, meeting_minutes_source,
)
from .national_law_mcp import (
    NationalLawError,
    check_national_law_update,
    detail_url as national_law_detail_url,
    get_national_law_detail,
    normalize_title as normalize_national_law_title,
    search_national_laws,
)


_NATIONAL_LAW_SYSTEM_TAGS = {
    "国家法律法规数据库", "有效", "尚未生效", "已修改", "已废止", "效力未知",
    "宪法", "法律", "行政法规", "监察法规", "司法解释", "地方性法规",
}


def _national_law_tags(existing: Any, detail: dict) -> list:
    try:
        tags = json.loads(existing or "[]") if isinstance(existing, str) else list(existing or [])
    except Exception:
        tags = []
    tags = [str(tag) for tag in tags if str(tag) not in _NATIONAL_LAW_SYSTEM_TAGS]
    for tag in ("国家法律法规数据库", detail.get("category"), detail.get("status_label")):
        if tag and tag not in tags:
            tags.append(tag)
    if not any(tag.startswith("作者:") and not missing_author(tag[3:]) for tag in tags):
        tags = [tag for tag in tags if not tag.startswith("作者:")]
        tags.append("作者:" + (sanitize_author_name(detail.get("issuer")) or "未知"))
    return tags


def _national_law_metadata_dict(row: Optional[sqlite3.Row]) -> dict:
    return dict(row) if row else {}


def _upsert_national_law_metadata(conn, article_id: int, detail: dict, content_hash: str = ""):
    now = datetime.datetime.now().isoformat()
    conn.execute(
        """INSERT INTO national_law_articles
           (article_id,bbbs,official_title,normalized_title,status_code,status_label,category,issuer,
            published_at,effective_at,official_content_hash,last_checked_at,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(article_id) DO UPDATE SET
             bbbs=excluded.bbbs, official_title=excluded.official_title,
             normalized_title=excluded.normalized_title, status_code=excluded.status_code,
             status_label=excluded.status_label, category=excluded.category, issuer=excluded.issuer,
             published_at=excluded.published_at, effective_at=excluded.effective_at,
             official_content_hash=CASE WHEN excluded.official_content_hash<>'' THEN excluded.official_content_hash ELSE national_law_articles.official_content_hash END,
             last_checked_at=excluded.last_checked_at, updated_at=excluded.updated_at""",
        (
            article_id, detail.get("bbbs"), detail.get("title") or detail.get("official_title") or "",
            detail.get("normalized_title") or normalize_national_law_title(detail.get("title")),
            detail.get("status_code"), detail.get("status_label") or "", detail.get("category") or "",
            detail.get("issuer") or "", detail.get("published_at") or "", detail.get("effective_at") or "",
            content_hash or "", now, now, now,
        ),
    )


def _snapshot_national_law_article(conn, article_id: int, update_item_id: Optional[int] = None) -> int:
    article = conn.execute("SELECT * FROM articles WHERE id=?", (article_id,)).fetchone()
    if not article:
        raise HTTPException(status_code=404, detail="待更新文章不存在")
    metadata = conn.execute("SELECT * FROM national_law_articles WHERE article_id=?", (article_id,)).fetchone()
    now = datetime.datetime.now().isoformat()
    cur = conn.execute(
        """INSERT INTO national_law_update_snapshots
           (update_item_id,article_id,title,content,summary,domains,tags,source_type,source_url,
            source_filename,source_localpath,source_hash,metadata_json,created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            update_item_id, article_id, article["title"], article["content"], article["summary"],
            article["domains"], article["tags"], article["source_type"], article["source_url"],
            article["source_filename"], article["source_localpath"], article["source_hash"],
            json.dumps(_national_law_metadata_dict(metadata), ensure_ascii=False), now,
        ),
    )
    return cur.lastrowid


def _scan_item_to_dict(row: sqlite3.Row) -> dict:
    item = dict(row)
    for key, default in (("candidates_json", []), ("detail_json", {})):
        public_key = key[:-5] if key.endswith("_json") else key
        try:
            item[public_key] = json.loads(item.pop(key) or json.dumps(default))
        except Exception:
            item[public_key] = default
    item["confirmed"] = bool(item.get("confirmed"))
    if re.sub(r'[《》\s]', '', item.get('local_title') or '') == '广州市中级人民法院民事诉讼审判程序中财产保全反担保工作指引':
        item['reference'] = {'title': '最高人民法院网站：广州中院印发财产保全反担保工作指引',
                             'url': 'https://www.court.gov.cn/zixun/xiangqing/510381.html', 'kind': '报道，非文件全文'}
    return item


def _refresh_scan_counts(conn, scan_id: int):
    counts = {row["status"]: row["n"] for row in conn.execute(
        "SELECT status,COUNT(*) n FROM national_law_update_items WHERE scan_id=? GROUP BY status", (scan_id,)
    ).fetchall()}
    conn.execute(
        """UPDATE national_law_update_scans SET
           pending_matches=?,updates_found=?,current_count=?,failed_count=? WHERE id=?""",
        (
            counts.get("pending_match", 0), counts.get("update_available", 0),
            counts.get("current", 0), counts.get("failed", 0) + counts.get("unmatched", 0), scan_id,
        ),
    )


class NationalLawWorkflow:
    def __init__(
        self,
        get_db: Callable[[], sqlite3.Connection],
        save_article: Callable[..., int],
        compute_hash: Callable[[str], str],
        enqueue_knowledge_job: Callable[..., Any],
        generate_and_store_ai_summary: Callable[..., Any],
    ):
        self.get_db = get_db
        self.save_article = save_article
        self.compute_hash = compute_hash
        self.enqueue_knowledge_job = enqueue_knowledge_job
        self.generate_and_store_ai_summary = generate_and_store_ai_summary
        self._scan_tasks: Dict[int, asyncio.Task] = {}

    async def load_official_law_document(self, bbbs: str, official_detail: Optional[dict] = None) -> tuple[dict, str, str]:
        return await national_law_documents.load_official_law_document(bbbs, official_detail, compute_hash=self.compute_hash)

    async def load_court_minutes_document(self, source: dict) -> tuple[str, str]:
        return await national_law_documents.load_court_minutes_document(source, compute_hash=self.compute_hash)

    async def write_article(
        self,
        bbbs: str,
        *,
        existing_article_id: Optional[int] = None,
        action: str = "new_version",
        update_item_id: Optional[int] = None,
        official_detail: Optional[dict] = None,
        expected_local_hash: Optional[str] = None,
        expected_official_hash: Optional[str] = None,
    ) -> dict:
        detail, content, content_hash = await self.load_official_law_document(bbbs, official_detail)
        if expected_official_hash and content_hash != expected_official_hash:
            raise ValueError('官方正文已变化，请重新检测后再更新')
        article_source_hash = self.compute_hash(content[:2000])
        title = detail.get("title") or "未命名法规"
        processing_text = html_to_processing_text(content)
        summary = extract_summary(processing_text)
        domains = classify_domains(processing_text, title=title, summary=summary)
        source_url = detail.get("source_url") or national_law_detail_url(bbbs)
        filename = f"{title}_{detail.get('published_at') or '官方文本'}.docx"
        conn = self.get_db()
        try:
            already = conn.execute("SELECT article_id FROM national_law_articles WHERE bbbs=?", (bbbs,)).fetchone()
            if already and (not existing_article_id or already["article_id"] != existing_article_id):
                if existing_article_id and action == 'replace':
                    raise ValueError('该官方法规已关联其他文章，请先核对后再更新')
                return {"success": True, "duplicate": True, "article_id": already["article_id"], "title": title}
            same_hash = conn.execute("SELECT id,title FROM articles WHERE source_hash=?", (article_source_hash,)).fetchone()
            if same_hash and (not existing_article_id or same_hash["id"] != existing_article_id):
                if existing_article_id and action == 'replace':
                    raise ValueError('知识库中已有相同正文的其他文章，请先核对后再更新')
                _upsert_national_law_metadata(conn, same_hash["id"], detail, content_hash)
                conn.commit()
                return {"success": True, "duplicate": True, "article_id": same_hash["id"], "title": same_hash["title"]}

            if existing_article_id and action == "replace":
                article = conn.execute("SELECT * FROM articles WHERE id=?", (existing_article_id,)).fetchone()
                if not article:
                    raise HTTPException(status_code=404, detail="待更新文章不存在")
                if expected_local_hash and self.compute_hash(article['content'] or '') != expected_local_hash:
                    raise ValueError('知识库正文已变化，请重新检测后再更新')
                snapshot_id = _snapshot_national_law_article(conn, existing_article_id, update_item_id)
                invalidated_claims = mark_article_claims_needs_review(
                    conn, existing_article_id, "国家法律法规数据库版本已更新，需重新核验"
                )
                tags = _national_law_tags(article["tags"], detail)
                conn.execute(
                    """UPDATE articles SET title=?,content=?,summary=?,domains=?,source_type='national_law',
                   source_url=?,source_filename=?,source_hash=?,tags=? WHERE id=?""",
                    (
                        title, content, summary, json.dumps(domains, ensure_ascii=False), source_url, filename,
                        article_source_hash, json.dumps(tags, ensure_ascii=False), existing_article_id,
                    ),
                )
                conn.execute("DELETE FROM national_law_articles WHERE bbbs=? AND article_id<>?", (bbbs, existing_article_id))
                _upsert_national_law_metadata(conn, existing_article_id, detail, content_hash)
                rebuild_article_paragraphs(conn, existing_article_id, content)
                conn.commit()
                knowledge_search.after_article_commit(conn, [existing_article_id])
                knowledge_job_id = None
                if invalidated_claims or is_knowledge_article(
                    {"title": title, "summary": summary, "domains": domains, "content": content}
                ):
                    knowledge_job_id, _ = self.enqueue_knowledge_job(existing_article_id, "national_law_update", force=True)
                return {
                    "success": True, "article_id": existing_article_id, "title": title,
                    "snapshot_id": snapshot_id, "knowledge_job_id": knowledge_job_id,
                    "knowledge_claims_invalidated": invalidated_claims,
                }

            tags = _national_law_tags([], detail)
            article_id = self.save_article(
                title, content, summary, domains, "national_law", source_url=source_url,
                source_filename=filename, tags=tags, check_duplicate=True,
            )
            conn.close()
            conn = self.get_db()
            _upsert_national_law_metadata(conn, article_id, detail, content_hash)
            conn.commit()
            if is_meaningful_article_text(processing_text, min_len=80):
                asyncio.create_task(
                    self.generate_and_store_ai_summary(article_id, title, processing_text, summary)
                )
            return {"success": True, "article_id": article_id, "title": title}
        finally:
            conn.close()

    async def import_law(self, bbbs: str, conflict_action: str, article_id: Optional[int]):
        action = conflict_action if conflict_action in {"replace", "new_version"} else "confirm"
        try:
            detail = await get_national_law_detail(bbbs)
        except NationalLawError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        conn = self.get_db()
        try:
            bound = conn.execute("SELECT article_id FROM national_law_articles WHERE bbbs=?", (bbbs,)).fetchone()
            if bound:
                return {"success": True, "duplicate": True, "article_id": bound["article_id"], "title": detail["title"]}
            normalized = detail.get("normalized_title") or normalize_national_law_title(detail.get("title"))
            rows = conn.execute("SELECT id,title FROM articles ORDER BY created_at DESC").fetchall()
            conflicts = [dict(row) for row in rows if normalize_national_law_title(row["title"]) == normalized]
        finally:
            conn.close()
        if action == "confirm" and conflicts:
            return {"success": False, "requires_confirmation": True, "law": detail, "conflicts": conflicts}
        existing_id = article_id if action == "replace" else None
        if action == "replace" and not existing_id:
            raise HTTPException(status_code=400, detail="覆盖更新时必须指定文章")
        try:
            return await self.write_article(
                bbbs, existing_article_id=existing_id, action=action,
                official_detail=detail,
            )
        except NationalLawError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _finish_scan_task(self, scan_id: int, task: asyncio.Task):
        """Persist unexpected task failures so a refresh never leaves a scan stuck forever."""
        self._scan_tasks.pop(scan_id, None)
        if task.cancelled():
            error = "检测任务已中断"
        else:
            try:
                error = str(task.exception() or "")
            except asyncio.CancelledError:
                error = "检测任务已中断"
        if not error:
            return
        try:
            with self.get_db() as conn:
                conn.execute(
                    """UPDATE national_law_update_scans
                   SET status='failed',error=?,completed_at=?
                   WHERE id=? AND status IN ('queued','running')""",
                    (error[:1000], datetime.datetime.now().isoformat(), scan_id),
                )
                conn.commit()
        except Exception:
            pass

    async def _evaluate_court_minutes(self, article: dict, source: dict) -> tuple[str, dict]:
        (content, official_hash), status = await asyncio.gather(
            self.load_court_minutes_document(source), national_law_documents.court_minutes_status(source)
        )
        local_text = html_to_processing_text(article.get('content') or '')
        official_text = html_to_processing_text(content)
        if not local_text or not official_text:
            raise ValueError('正文为空，无法自动对照')
        excerpts = await asyncio.get_running_loop().run_in_executor(None, meeting_minutes_evidence, local_text, official_text)
        return ('review' if excerpts else 'current'), {
            'court_source': source, 'court_status': status, 'comparison_version': 2,
            'content_changed': bool(excerpts), 'excerpts': excerpts,
            'local_content_hash': self.compute_hash(article.get('content') or ''),
            'official_content_hash': official_hash,
        }

    async def evaluate_bound_law(self, article: dict, metadata: dict) -> tuple[str, dict]:
        check = await check_national_law_update(
            metadata["bbbs"], metadata.get("official_title") or article["title"],
            known_status=metadata.get("status_code"),
        )
        target = check.get("preferred") if check.get("new_version_available") else check.get("current")
        target_bbbs = (target or {}).get("bbbs") or metadata["bbbs"]
        detail, official_content, official_hash = await self.load_official_law_document(target_bbbs)
        # HTML serialization and editor formatting can change without changing the
        # law. Compare the visible text while retaining every non-space character.
        local_text = html_to_processing_text(article.get("content") or "")
        official_text = html_to_processing_text(official_content)
        if not local_text or not official_text:
            raise NationalLawError("无法提取完整正文进行比较，请人工核对")
        excerpts = await asyncio.get_running_loop().run_in_executor(
            None, law_text_evidence, local_text, official_text
        )
        content_changed = bool(excerpts)
        known_hash = metadata.get("official_content_hash")
        same_official_copy = bool(known_hash and known_hash == official_hash)
        # Local edits and unknown baselines are evidence for review, not proof of revision.
        changed = bool(check.get("new_version_available"))
        result = {
            "current": check.get("current"), "preferred": check.get("preferred"),
            "target": detail, "target_bbbs": target_bbbs,
            "status_changed": bool(check.get("status_changed")),
            "new_version_available": bool(check.get("new_version_available")),
            "content_changed": content_changed,
            "comparison_version": 2,
            "local_content_hash": self.compute_hash(article.get("content") or ""),
            "excerpts": excerpts,
            "same_official_copy": same_official_copy,
            "previous_status": metadata.get("status_label"),
            "official_content_hash": official_hash,
        }
        return ("update_available" if changed else "review" if content_changed or check.get("status_changed") else "current"), result

    async def run_scan(self, scan_id: int):
        with self.get_db() as conn:
            scan = conn.execute("SELECT * FROM national_law_update_scans WHERE id=?", (scan_id,)).fetchone()
            if not scan or scan['status'] != 'queued':
                return
            mode = scan["mode"]
            conn.execute(
                "UPDATE national_law_update_scans SET status='running',started_at=?,error='' WHERE id=?",
                (datetime.datetime.now().isoformat(), scan_id),
            )
            if mode == "automatic":
                rows = conn.execute(
                    """SELECT a.*,n.* FROM national_law_articles n JOIN articles a ON a.id=n.article_id
                   ORDER BY a.id"""
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT a.*,n.bbbs,n.official_title,n.status_code,n.status_label,n.category,n.issuer,
                          n.published_at,n.effective_at,n.official_content_hash,n.last_checked_at
                   FROM articles a LEFT JOIN national_law_articles n ON n.article_id=a.id
                   ORDER BY a.id"""
                ).fetchall()
                if mode.startswith('manual:'):
                    selected = {int(value) for value in mode[7:].split(',') if value.isdigit()}
                    rows = [row for row in rows if row['id'] in selected and law_candidate(dict(row))]
                else:
                    rows = [row for row in rows if law_candidate(dict(row))]
            conn.execute("UPDATE national_law_update_scans SET total=? WHERE id=?", (len(rows), scan_id))
            conn.commit()

        for row in rows:
            article = dict(row)
            now = datetime.datetime.now().isoformat()
            item_status, candidates, detail_data, error, confirmed, matched_bbbs = "pending_match", [], {}, "", 0, ""
            try:
                if article.get("bbbs"):
                    metadata = {key: article.get(key) for key in (
                        "bbbs", "official_title", "status_code", "status_label", "category", "issuer",
                        "published_at", "effective_at", "official_content_hash", "last_checked_at",
                    )}
                    item_status, detail_data = await asyncio.wait_for(self.evaluate_bound_law(article, metadata), timeout=90)
                    confirmed, matched_bbbs = 1, metadata["bbbs"]
                    with self.get_db() as conn:
                        current = detail_data.get("current") or {}
                        _upsert_national_law_metadata(conn, article["id"], current, metadata.get("official_content_hash") or "")
                        conn.commit()
                else:
                    official_source = meeting_minutes_source(article['title'])
                    if official_source:
                        detail_data = {'court_source': official_source}
                        item_status, detail_data = await asyncio.wait_for(self._evaluate_court_minutes(article, official_source), timeout=45)
                        confirmed = 1
                    else:
                        found = await asyncio.wait_for(search_national_laws(article["title"], search_scope="title", exact=True, statuses=[1, 2, 3, 4], limit=8), timeout=90)
                        candidates = [candidate for candidate in found.get("results", [])
                                      if candidate["normalized_title"] == normalize_national_law_title(article["title"])]
                        item_status = "pending_match" if candidates else "unmatched"
            except asyncio.TimeoutError:
                item_status, error = "failed", "官方查询超时，请稍后重新检测"
            except Exception as exc:
                item_status, error = "failed", str(exc)[:500]
            with self.get_db() as conn:
                conn.execute(
                    """INSERT OR REPLACE INTO national_law_update_items
                   (id,scan_id,article_id,status,local_title,matched_bbbs,candidates_json,detail_json,error,
                    confirmed,action,created_at,updated_at)
                   VALUES ((SELECT id FROM national_law_update_items WHERE scan_id=? AND article_id=?),?,?,?,?,?,?,?,?,?,?,
                           COALESCE((SELECT created_at FROM national_law_update_items WHERE scan_id=? AND article_id=?),?),?)""",
                    (
                        scan_id, article["id"], scan_id, article["id"], item_status, article["title"], matched_bbbs,
                        json.dumps(candidates, ensure_ascii=False), json.dumps(detail_data, ensure_ascii=False), error,
                        confirmed, "replace", scan_id, article["id"], now, now,
                    ),
                )
                conn.execute("UPDATE national_law_update_scans SET processed=processed+1 WHERE id=?", (scan_id,))
                _refresh_scan_counts(conn, scan_id)
                conn.commit()
        with self.get_db() as conn:
            _refresh_scan_counts(conn, scan_id)
            conn.execute(
                "UPDATE national_law_update_scans SET status='completed',completed_at=? WHERE id=?",
                (datetime.datetime.now().isoformat(), scan_id),
            )
            conn.commit()

    async def create_scan(self, payload: Optional[dict]):
        ids = (payload or {}).get('article_ids')
        if ids is not None:
            if not isinstance(ids, list) or not ids or len(ids) > 500 or any(type(i) is not int or i < 1 for i in ids):
                raise HTTPException(422, '请选择要检测的知识库法规')
            ids = sorted(set(ids))
        with self.get_db() as conn:
            for active in conn.execute("SELECT id FROM national_law_update_scans WHERE status IN ('queued','running')").fetchall():
                task = self._scan_tasks.get(active['id'])
                if task is None or task.done():
                    conn.execute("UPDATE national_law_update_scans SET status='interrupted',error='上次检测中断，请重新检测',completed_at=? WHERE id=?", (datetime.datetime.now().isoformat(), active['id']))
            running = conn.execute(
                "SELECT id FROM national_law_update_scans WHERE status IN ('queued','running') ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if running:
                if ids is not None:
                    raise HTTPException(409, '已有法规检测正在进行，请等待完成后再检测所选法规')
                return {"scan_id": running["id"], "status": "running", "reused": True}
            if ids is not None:
                marks = ','.join('?' for _ in ids)
                rows = conn.execute(f'SELECT a.id,a.title,a.source_filename,n.bbbs FROM articles a LEFT JOIN national_law_articles n ON n.article_id=a.id WHERE a.id IN ({marks})', ids).fetchall()
                if len(rows) != len(ids) or not all(law_candidate(dict(row)) for row in rows):
                    raise HTTPException(422, '请选择知识库中已识别的法规候选')
            now = datetime.datetime.now().isoformat()
            cur = conn.execute(
                "INSERT INTO national_law_update_scans(mode,status,created_at) VALUES (?,'queued',?)",
                ('manual:' + ','.join(map(str, ids)) if ids is not None else 'manual', now),
            )
            conn.commit()
            scan_id = cur.lastrowid
        task = asyncio.create_task(self.run_scan(scan_id))
        self._scan_tasks[scan_id] = task
        task.add_done_callback(lambda done: self._finish_scan_task(scan_id, done))
        return {"scan_id": scan_id, "status": "queued"}

    async def stop_scan(self, scan_id: int):
        with self.get_db() as conn:
            row = conn.execute('SELECT status FROM national_law_update_scans WHERE id=?', (scan_id,)).fetchone()
            if not row:
                raise HTTPException(404, '检测任务不存在')
            if row['status'] in ('queued', 'running'):
                conn.execute("UPDATE national_law_update_scans SET status='stopped',error='',completed_at=? WHERE id=?", (datetime.datetime.now().isoformat(), scan_id))
                conn.commit()
        task = self._scan_tasks.get(scan_id)
        if task and not task.done():
            task.cancel()
        return {'status': 'stopped' if row['status'] in ('queued', 'running') else row['status']}

    _library_query = """SELECT a.id,a.title,a.source_filename,n.bbbs,n.category,n.status_label,
                        n.effective_at,n.last_checked_at,n.issuer,n.official_title
                        FROM articles a LEFT JOIN national_law_articles n ON n.article_id=a.id"""

    @staticmethod
    def _library_entry(conn, row):
        item = dict(row)
        item['is_candidate'] = law_candidate(item)
        kind = law_document_kind(item)
        if not kind and item['is_candidate']:
            # Fetch only a short introduction for ambiguous titles, never send it to the client.
            prefix = conn.execute('SELECT substr(content,1,4000) FROM articles WHERE id=?', (item['id'],)).fetchone()[0]
            kind = law_document_kind(item, html_to_processing_text(prefix or ''))
        item['document_kind'] = kind
        return item

    def library(self):
        with self.get_db() as conn:
            rows = conn.execute(self._library_query + ' ORDER BY a.title').fetchall()
            return {'items': [self._library_entry(conn, row) for row in rows if law_candidate(dict(row))]}

    def library_article(self, article_id: int):
        with self.get_db() as conn:
            row = conn.execute(self._library_query + ' WHERE a.id=?', (article_id,)).fetchone()
            if not row:
                raise HTTPException(404, '知识不存在')
            return self._library_entry(conn, row)

    def latest_scan(self):
        with self.get_db() as conn:
            scan = conn.execute(
                "SELECT * FROM national_law_update_scans ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not scan:
                return {"scan": None, "items": []}
            if scan['status'] in ('queued', 'running') and (scan['id'] not in self._scan_tasks or self._scan_tasks[scan['id']].done()):
                conn.execute("UPDATE national_law_update_scans SET status='interrupted',error='上次检测中断，请重新检测',completed_at=? WHERE id=?", (datetime.datetime.now().isoformat(), scan['id']))
                conn.commit()
                scan = conn.execute('SELECT * FROM national_law_update_scans WHERE id=?', (scan['id'],)).fetchone()
            items = conn.execute(
                "SELECT * FROM national_law_update_items WHERE scan_id=? ORDER BY id", (scan["id"],)
            ).fetchall()
        return {"scan": dict(scan), "items": [_scan_item_to_dict(row) for row in items]}

    def get_scan(self, scan_id: int):
        with self.get_db() as conn:
            scan = conn.execute("SELECT * FROM national_law_update_scans WHERE id=?", (scan_id,)).fetchone()
            if not scan:
                raise HTTPException(status_code=404, detail="检测任务不存在")
            if scan['status'] in ('queued', 'running') and (scan_id not in self._scan_tasks or self._scan_tasks[scan_id].done()):
                conn.execute("UPDATE national_law_update_scans SET status='interrupted',error='上次检测中断，请重新检测',completed_at=? WHERE id=?", (datetime.datetime.now().isoformat(), scan_id))
                conn.commit()
                scan = conn.execute('SELECT * FROM national_law_update_scans WHERE id=?', (scan_id,)).fetchone()
            items = conn.execute(
                "SELECT * FROM national_law_update_items WHERE scan_id=? ORDER BY id", (scan_id,)
            ).fetchall()
        return {"scan": dict(scan), "items": [_scan_item_to_dict(row) for row in items]}

    async def search_item_candidates(self, scan_id: int, item_id: int, query: str):
        query = query.strip()
        if not 2 <= len(query) <= 100:
            raise HTTPException(422, '请输入 2 至 100 字的法规名称或关键词')
        with self.get_db() as conn:
            item = conn.execute('SELECT status FROM national_law_update_items WHERE id=? AND scan_id=?', (item_id, scan_id)).fetchone()
        if not item or item['status'] not in ('unmatched', 'pending_match', 'failed'):
            raise HTTPException(409, '该结果已变化，请刷新后重试')
        try:
            found = await asyncio.wait_for(search_national_laws(query, search_scope='title', exact=False, statuses=[1, 2, 3, 4], limit=12), timeout=45)
        except (NationalLawError, asyncio.TimeoutError) as exc:
            raise HTTPException(502, '国家法规库检索暂不可用，请稍后重试') from exc
        candidates = [{**candidate, 'manual_search': True} for candidate in found.get('results', []) if candidate.get('bbbs') and candidate.get('title')]
        with self.get_db() as conn:
            changed = conn.execute("UPDATE national_law_update_items SET status=?,candidates_json=?,error='',updated_at=? WHERE id=? AND scan_id=? AND status IN ('unmatched','pending_match','failed')",
                ('pending_match' if candidates else 'unmatched', json.dumps(candidates, ensure_ascii=False), datetime.datetime.now().isoformat(), item_id, scan_id))
            if not changed.rowcount:
                raise HTTPException(409, '该结果已变化，请刷新后重试')
            _refresh_scan_counts(conn, scan_id)
            conn.commit()
        return {'results': candidates}

    async def confirm_matches(self, scan_id: int, choices: list[dict]):
        results = []
        for choice in choices:
            item_id, bbbs = int(choice.get("item_id") or 0), str(choice.get("bbbs") or "").strip()
            if not item_id or not bbbs:
                continue
            with self.get_db() as conn:
                item = conn.execute(
                    "SELECT * FROM national_law_update_items WHERE id=? AND scan_id=?", (item_id, scan_id)
                ).fetchone()
                article = conn.execute("SELECT * FROM articles WHERE id=?", (item["article_id"],)).fetchone() if item else None
            if not item or not article:
                results.append({"item_id": item_id, "success": False, "error": "检测项目不存在"})
                continue
            try:
                candidates = json.loads(item["candidates_json"] or "[]")
                selected = next((candidate for candidate in candidates if candidate.get('bbbs') == bbbs), None)
                if item["status"] != "pending_match" or not law_candidate(dict(article)) or not selected:
                    raise ValueError("请重新检测并选择列出的官方法规")
                detail = await get_national_law_detail(bbbs)
                if normalize_national_law_title(detail['title']) != normalize_national_law_title(selected['title']):
                    raise ValueError('官方题名已变化，请重新检索')
                if normalize_national_law_title(detail["title"]) != normalize_national_law_title(article["title"]):
                    if not selected.get('manual_search') or choice.get('allow_title_mismatch') is not True:
                        raise ValueError("题名不同，请先核对并确认是同一文件")
                with self.get_db() as conn:
                    conflict = conn.execute("SELECT article_id FROM national_law_articles WHERE bbbs=?", (bbbs,)).fetchone()
                    if conflict and conflict["article_id"] != article["id"]:
                        raise ValueError(f"该官方法规已绑定文章 #{conflict['article_id']}")
                status, detail_data = await self.evaluate_bound_law(dict(article), {
                    **detail, "official_title": detail.get("title"), "official_content_hash": "",
                })
                with self.get_db() as conn:
                    _upsert_national_law_metadata(conn, article["id"], detail, "")
                    conn.execute(
                        """UPDATE national_law_update_items SET status=?,matched_bbbs=?,detail_json=?,error='',
                       confirmed=1,updated_at=? WHERE id=?""",
                        (status, bbbs, json.dumps(detail_data, ensure_ascii=False), datetime.datetime.now().isoformat(), item_id),
                    )
                    _refresh_scan_counts(conn, scan_id)
                    conn.commit()
                results.append({"item_id": item_id, "success": True, "status": status})
            except Exception as exc:
                results.append({"item_id": item_id, "success": False, "error": str(exc)})
        return {"results": results}

    async def _replace_court_minutes_article(self, item, detail_data: dict) -> dict:
        source = detail_data['court_source']
        content, official_hash = await self.load_court_minutes_document(source)
        if official_hash != detail_data['official_content_hash']:
            raise ValueError('法院原文已变化，请重新检测后再更新')
        article_id = item['article_id']
        with self.get_db() as conn:
            article = conn.execute('SELECT * FROM articles WHERE id=?', (article_id,)).fetchone()
            if not article or meeting_minutes_source(article['title']) != source:
                raise ValueError('本地文章或来源已变化，请重新检测')
            if self.compute_hash(article['content'] or '') != detail_data['local_content_hash']:
                raise ValueError('知识库正文已变化，请重新检测后再更新')
            source_hash = self.compute_hash(content[:2000])
            other = conn.execute('SELECT id FROM articles WHERE source_hash=? AND id<>?', (source_hash, article_id)).fetchone()
            if other:
                raise ValueError('知识库中已有相同正文的其他文章，请先核对后再更新')
            snapshot_id = _snapshot_national_law_article(conn, article_id, item['id'])
            invalidated = mark_article_claims_needs_review(conn, article_id, '法院公开原文已替换，需重新核验')
            conn.execute('UPDATE articles SET content=?,source_hash=? WHERE id=?', (content, source_hash, article_id))
            rebuild_article_paragraphs(conn, article_id, content)
            conn.commit()
            knowledge_search.after_article_commit(conn, [article_id])
        return {'success': True, 'article_id': article_id, 'snapshot_id': snapshot_id,
                'knowledge_claims_invalidated': invalidated}

    async def apply_updates(self, scan_id: int, choices: list[dict]):
        results = []
        for choice in choices:
            item_id = int(choice.get("item_id") or 0)
            action = "new_version" if choice.get("action") == "new_version" else "replace"
            with self.get_db() as conn:
                item = conn.execute(
                    "SELECT * FROM national_law_update_items WHERE id=? AND scan_id=?", (item_id, scan_id)
                ).fetchone()
            if not item or not item["confirmed"]:
                results.append({"item_id": item_id, "success": False, "error": "请先确认官方对应关系"})
                continue
            try:
                detail_data = json.loads(item["detail_json"] or "{}")
                if (item["status"] not in ("update_available", "review") or detail_data.get("comparison_version") != 2
                        or not detail_data.get("local_content_hash") or not detail_data.get("official_content_hash")):
                    raise ValueError("请重新检测并核对正文后再更新")
                if item["status"] == "review" and (not detail_data.get("content_changed") or action != "replace"):
                    raise ValueError("正文差异仅支持替换原文章")
                if detail_data.get('court_source'):
                    if action != 'replace':
                        raise ValueError('法院原文仅支持替换原文章')
                    result = await self._replace_court_minutes_article(item, detail_data)
                else:
                    target_bbbs = detail_data.get("target_bbbs") or item["matched_bbbs"]
                    result = await self.write_article(
                        target_bbbs, existing_article_id=item["article_id"] if action == "replace" else None,
                        action=action, update_item_id=item_id,
                        expected_local_hash=detail_data["local_content_hash"] if action == "replace" else None,
                        expected_official_hash=detail_data["official_content_hash"],
                    )
                with self.get_db() as conn:
                    conn.execute(
                        """UPDATE national_law_update_items SET status='applied',action=?,applied_article_id=?,
                       updated_at=? WHERE id=?""",
                        (action, result.get("article_id"), datetime.datetime.now().isoformat(), item_id),
                    )
                    _refresh_scan_counts(conn, scan_id)
                    conn.commit()
                results.append({"item_id": item_id, **result})
            except Exception as exc:
                results.append({"item_id": item_id, "success": False, "error": str(exc)})
        return {"results": results}

    async def rollback_update(self, update_id: int):
        with self.get_db() as conn:
            snapshot = conn.execute(
                'SELECT * FROM national_law_update_snapshots WHERE update_item_id=? ORDER BY id DESC LIMIT 1',
                (update_id,),
            ).fetchone()
            if not snapshot:
                snapshot = conn.execute('SELECT * FROM national_law_update_snapshots WHERE id=?', (update_id,)).fetchone()
            if not snapshot:
                raise HTTPException(status_code=404, detail="未找到可撤销的法规更新")
            if snapshot['restored_at']:
                raise HTTPException(status_code=409, detail='该更新已撤销')
            item = conn.execute('SELECT detail_json FROM national_law_update_items WHERE id=?', (snapshot['update_item_id'],)).fetchone()
            comparison = json.loads(item['detail_json'] or '{}') if item else {}
            current = conn.execute('SELECT content FROM articles WHERE id=?', (snapshot['article_id'],)).fetchone()
            if current and comparison.get('official_content_hash') and self.compute_hash(current['content'] or '') != comparison['official_content_hash']:
                raise HTTPException(status_code=409, detail='更新后的正文已被修改，请先保存当前内容再撤销')
            invalidated_claims = mark_article_claims_needs_review(
                conn, snapshot["article_id"], "法规更新已回滚，需按恢复版本重新核验"
            )
            conn.execute(
                """UPDATE articles SET title=?,content=?,summary=?,domains=?,tags=?,source_type=?,source_url=?,
               source_filename=?,source_localpath=?,source_hash=? WHERE id=?""",
                (
                    snapshot["title"], snapshot["content"], snapshot["summary"], snapshot["domains"], snapshot["tags"],
                    snapshot["source_type"], snapshot["source_url"], snapshot["source_filename"],
                    snapshot["source_localpath"], snapshot["source_hash"], snapshot["article_id"],
                ),
            )
            metadata = json.loads(snapshot["metadata_json"] or "{}")
            conn.execute("DELETE FROM national_law_articles WHERE article_id=?", (snapshot["article_id"],))
            if metadata.get("bbbs"):
                _upsert_national_law_metadata(conn, snapshot["article_id"], {
                    "bbbs": metadata["bbbs"], "title": metadata.get("official_title"),
                    "normalized_title": metadata.get("normalized_title"), "status_code": metadata.get("status_code"),
                    "status_label": metadata.get("status_label"), "category": metadata.get("category"),
                    "issuer": metadata.get("issuer"), "published_at": metadata.get("published_at"),
                    "effective_at": metadata.get("effective_at"),
                }, metadata.get("official_content_hash") or "")
            rebuild_article_paragraphs(conn, snapshot["article_id"], snapshot["content"])
            conn.execute(
                "UPDATE national_law_update_snapshots SET restored_at=? WHERE id=?",
                (datetime.datetime.now().isoformat(), snapshot["id"]),
            )
            if snapshot['update_item_id']:
                conn.execute("UPDATE national_law_update_items SET status='rolled_back' WHERE id=?", (snapshot['update_item_id'],))
            conn.commit()
            knowledge_search.after_article_commit(conn, [snapshot['article_id']])
        knowledge_job_id, _ = self.enqueue_knowledge_job(snapshot["article_id"], "national_law_rollback", force=True)
        return {
            "success": True, "article_id": snapshot["article_id"], "snapshot_id": snapshot["id"],
            "knowledge_job_id": knowledge_job_id, "knowledge_claims_invalidated": invalidated_claims,
        }

    async def maybe_run_daily_scan(self):
        if os.environ.get("NATIONAL_LAW_SCHEDULER_DISABLED") == "1":
            return
        now = datetime.datetime.now()
        cutoff = (now - datetime.timedelta(hours=24)).isoformat()
        with self.get_db() as conn:
            bound_count = conn.execute("SELECT COUNT(*) FROM national_law_articles").fetchone()[0]
            recent = conn.execute(
                """SELECT id FROM national_law_update_scans
               WHERE mode='automatic' AND created_at>=? ORDER BY id DESC LIMIT 1""", (cutoff,)
            ).fetchone()
            active = conn.execute(
                "SELECT id FROM national_law_update_scans WHERE status IN ('queued','running') LIMIT 1"
            ).fetchone()
            if not bound_count or recent or active:
                return
            cur = conn.execute(
                "INSERT INTO national_law_update_scans(mode,status,created_at) VALUES ('automatic','queued',?)",
                (now.isoformat(),),
            )
            conn.commit()
            scan_id = cur.lastrowid
        try:
            task = asyncio.create_task(self.run_scan(scan_id))
            self._scan_tasks[scan_id] = task
            task.add_done_callback(lambda done: self._finish_scan_task(scan_id, done))
            try:
                await task
            except asyncio.CancelledError:
                if not task.cancelled():
                    raise
        except Exception as exc:
            with self.get_db() as conn:
                conn.execute(
                    """UPDATE national_law_update_scans
                   SET status='failed',error=?,completed_at=? WHERE id=?""",
                    (str(exc)[:1000], datetime.datetime.now().isoformat(), scan_id),
                )
                conn.commit()
            raise

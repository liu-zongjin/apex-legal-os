"""Apply one paired phone's offline article operation to the desktop library."""
from __future__ import annotations

import asyncio
from contextlib import closing
import hashlib
import json
import re
import sqlite3

import httpx
from fastapi import HTTPException

from . import ai_config, article_authors
from .article_text import _find_explore_article, extract_summary, extract_title_from_text
from .domain_classification import classify_domains
from .legal_knowledge import create_extraction_job, is_knowledge_article, now_iso
from .workbuddy_articles import NewArticle, _body
from .workbuddy_share import IncompletePage, _web_url, shared_article


def _runtime():
    # The same dependencies as the desktop article importer. No separate
    # database path, user-provided file path or phone-side AI settings.
    from . import main
    return main.get_db, main.save_article, main._knowledge_jobs.notify


def _validate(kind, data):
    fields = {'article': {'title', 'content'}, 'link': {'url'}}
    if not isinstance(kind, str) or kind not in fields or not isinstance(data, dict) or data.keys() - fields[kind]:
        raise HTTPException(422, '手机仅支持提交标题和纯文本正文，或一条公开网页链接。')
    try:
        if any(not isinstance(v, str) or '\x00' in v for v in data.values()):
            raise ValueError
        title = data.get('title', '').strip() or None
        item = NewArticle(title=title, content=data.get('content'), url=data.get('url'), intent='explicit')
        if kind == 'article' and not (item.content or '').strip():
            raise ValueError
        if kind == 'link' and not (item.url and _web_url(item.url)):
            raise HTTPException(422, '仅支持公开网页，不能读取本地、内网或带凭据的链接。')
        payload = json.dumps([kind, item.title, item.content, item.url], ensure_ascii=False).encode()
    except ValueError:
        raise HTTPException(422, '请检查文章内容。标题最多 200 字，正文 1 至 20 万字，链接最多 4096 字。') from None
    return item, hashlib.sha256(payload).hexdigest()


def _source(item):
    if not item.url:
        text = item.content
        title = item.title or extract_title_from_text(text)
        return title, text, '\n'.join(_body(text)), article_authors.identify_author(title, text)

    # The public-share transport validates every HTTP and HTML redirect,
    # connects to the verified address and never opens a browser/user session.
    try:
        title, text, source = shared_article(item)
    except IncompletePage as exc:
        cause = exc.__cause__
        if isinstance(cause, (OSError, httpx.TransportError)) or (
            isinstance(cause, httpx.HTTPStatusError) and (
                cause.response.status_code in (408, 429) or cause.response.status_code >= 500
            )
        ):
            raise HTTPException(503, '电脑暂时无法读取该网页，请稍后重试。') from None
        raise HTTPException(422, '未取得完整网页正文。请核对链接，或将原文以纯文本收录。') from None
    return title, text, source['web_html'], source['auto_author']


def _apply(key, kind, data):
    if not isinstance(key, str) or not re.fullmatch('[0-9a-fA-F]{64}', key):
        raise HTTPException(422, '文章同步标识无效。')
    item, digest = _validate(kind, data)
    get_db, save_article, notify = _runtime()
    receipt = 'phone_article:' + key.lower()

    def remember(conn, article_id):
        record = json.dumps({'id': article_id, 'digest': digest})
        conn.execute('INSERT INTO app_preferences(preference_key,value_json,updated_at) VALUES(?,?,?)',
                     (receipt, record, now_iso()))

    def existing(content=''):
        # Serialize receipt insertion for old articles as well as simultaneous
        # retries. Never keep a write transaction open while fetching a link.
        with closing(get_db()) as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT value_json FROM app_preferences WHERE preference_key=?', (receipt,)).fetchone()
            if row:
                record = json.loads(row[0])
                if record['digest'] != digest:
                    raise HTTPException(409, '该同步标识已用于其他内容，请核对原记录。')
                return {'id': record['id'], 'duplicate': True}
            if item.url or content:
                found = _find_explore_article(conn, item.url, content)
                if found:
                    remember(conn, found)
                    conn.commit()
                    return {'id': found, 'duplicate': True}

    if saved := existing():
        return saved
    title, text, content, author = _source(item)
    summary = extract_summary(text)
    domains = classify_domains(text, title=title, summary=summary)
    queue = is_knowledge_article({'content': content})

    def complete(conn, article_id):
        # Detect concurrent submissions whose public page changed between
        # fetches. SQLite's source_hash uniqueness only compares the body prefix.
        if item.url and conn.execute('SELECT 1 FROM articles WHERE source_url=? AND id<>? LIMIT 1',
                                     (item.url, article_id)).fetchone():
            raise ValueError('duplicate URL')
        remember(conn, article_id)
        if queue:
            create_extraction_job(conn, article_id, trigger_type='import', model=ai_config.DEFAULT_AI_MODEL)

    try:
        # This store hook commits the article, searchable paragraphs, receipt
        # and extraction job together. Startup resumes jobs even after a crash.
        article_id = save_article(title=title, content=content, summary=summary, domains=domains,
                                  source_type='url' if item.url else 'manual', source_url=item.url,
                                  auto_author=author, import_knowledge=complete)
    except (ValueError, sqlite3.IntegrityError):
        if saved := existing(content):
            return saved
        raise HTTPException(409, '正文与已有文章相似但不完全相同，请在电脑端核对。') from None
    if queue:
        notify()
    return {'id': article_id, 'duplicate': False}


async def apply_article_item(key: str, kind: str, data: dict) -> dict:
    """Acknowledge only committed articles. Failed items remain in the phone outbox."""
    try:
        return await asyncio.to_thread(_apply, key, kind, data)
    except sqlite3.Error:
        raise HTTPException(503, '电脑知识库暂时无法保存，请稍后重试。') from None

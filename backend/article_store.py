"""Article insertion, duplicate detection, indexing and internal filtered listing."""

from __future__ import annotations

from contextlib import closing
import datetime
import json
import sqlite3

from . import ai_config, article_authors, knowledge_search
from .article_text import compute_hash
from .legal_knowledge import create_extraction_job, is_knowledge_article


def save_article(title, content, summary, domains, source_type, source_url=None, source_filename=None,
                 source_localpath=None, tags=None, check_duplicate=True, auto_author=None,
                 import_knowledge=None, connector_index=False, *, word_source=None, get_db, notify, rebuild_article_paragraphs) -> int:
    """
    保存文章到数据库。

    Args:
        title: 文章标题
        content: 文章正文
        summary: 文章摘要
        domains: 领域分类
        source_type: 来源类型 (url|file|localpath)
        source_url: 来源URL (url类型)
        source_filename: 文件名 (file类型)
        source_localpath: 本地路径 (localpath类型)
        tags: 标签列表
        check_duplicate: 是否检查重复 (默认True)
        auto_author: 导入时从原文和页面署名识别的作者
        import_knowledge: 与正文同一事务保存已有的提取结果，不再提交后台 AI 任务
        connector_index: WorkBuddy 连接器负责本次向量化，避免重复排队

    Returns:
        文章ID

    Raises:
        ValueError: 如果检测到重复文章
    """
    # 清理标题：去除首尾空白和异常空格
    title = ' '.join(title.strip().split())
    source_hash = compute_hash(content[:2000])
    with closing(get_db()) as conn:
        # 检查重复
        if check_duplicate:
            existing = conn.execute("SELECT id, title FROM articles WHERE source_hash=?", (source_hash,)).fetchone()
            if existing:
                raise ValueError(f"文章已存在！\n已存在的文章标题：{existing['title']}")

        now = datetime.datetime.now().isoformat()
        if auto_author is not None:
            tags = [f"作者:{auto_author.name or '未知'}"] + [t for t in tags or [] if not t.startswith("作者:")]
        tags_json = json.dumps(tags if tags else [], ensure_ascii=False)
        cur = conn.execute(
            """INSERT INTO articles (title, content, summary, domains, source_type, source_url, source_filename, source_localpath, source_hash, created_at, tags)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (title, content, summary, json.dumps(domains, ensure_ascii=False),
             source_type, source_url, source_filename, source_localpath, source_hash, now, tags_json)
        )
        article_id = cur.lastrowid
        if word_source:
            from . import article_word
            data, reading = word_source
            article_word.store(conn, article_id, data, content, reading, True)
        if auto_author:
            article_authors.remember_fallback(conn, article_id, auto_author)
        if import_knowledge is not None:
            # Publish only a complete revision. A rejected citation must leave
            # neither a duplicate article nor a queued provider job behind.
            rebuild_article_paragraphs(conn, article_id, content)
            import_knowledge(conn, article_id)
        conn.commit()
        if import_knowledge is not None:
            if connector_index:
                return article_id
            try:
                knowledge_search.after_article_commit(conn, [article_id], start=True)
            except (OSError, sqlite3.Error, RuntimeError):
                # The article is durable. The startup sweep can rebuild its local index.
                print(f"[knowledge-search] 本机向量化暂未启动，文章 #{article_id} 已保存")
            return article_id
        knowledge_search.after_article_commit(conn, [article_id])
        try:
            rebuild_article_paragraphs(conn, article_id, content)
            conn.commit()
        except Exception as e:
            print(f"[paragraphs] build failed for article {article_id}: {e}")
        knowledge_job_created = False
        try:
            article_meta = {"title": title, "summary": summary, "domains": domains, "content": content}
            if is_knowledge_article(article_meta):
                _job_id, knowledge_job_created = create_extraction_job(
                    conn, article_id, trigger_type="import", model=ai_config.DEFAULT_AI_MODEL
                )
                conn.commit()
        except Exception as e:
            # 知识层提取不能阻断原始资料入库。
            print(f"[legal-knowledge] enqueue failed for article {article_id}: {e}")
    if knowledge_job_created:
        notify()
    return article_id


def get_articles_list_internal(params: dict, *, get_db):
    """获取文章列表的内部函数，支持多种筛选条件"""
    conn = get_db()
    page = params.get("page", 1)
    page_size = params.get("page_size", 20)
    fuzzy = params.get("fuzzy", True)
    q = params.get("q", "")
    source_type = params.get("source_type")
    domain = params.get("domain")
    author = params.get("author")

    # 构建查询条件
    where_clauses = []
    where_params = []

    if q:
        if fuzzy:
            # 简单的模糊搜索（LIKE）
            where_clauses.append("(title LIKE ? OR summary LIKE ? OR content LIKE ?)")
            search_pattern = f"%{q}%"
            where_params.extend([search_pattern, search_pattern, search_pattern])
        else:
            # 精确搜索
            where_clauses.append("(title LIKE ? OR summary LIKE ? OR content LIKE ?)")
            search_pattern = f"%{q}%"
            where_params.extend([search_pattern, search_pattern, search_pattern])

    if source_type:
        where_clauses.append("source_type = ?")
        where_params.append(source_type)

    if domain:
        # domains字段是JSON数组
        where_clauses.append("domains LIKE ?")
        where_params.append(f'%"{domain}"%')

    if author:
        where_clauses.append("EXISTS (SELECT 1 FROM json_each(articles.tags) WHERE value=?)")
        where_params.append(f"作者:{author}")

    where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"

    # 计算总数
    count_sql = f"SELECT COUNT(*) FROM articles WHERE {where_sql}"
    total = conn.execute(count_sql, where_params).fetchone()[0]

    # 分页查询
    offset = (page - 1) * page_size
    order_by = params.get("order_by", "created_at DESC")
    query_sql = f"SELECT * FROM articles WHERE {where_sql} ORDER BY {order_by} LIMIT ? OFFSET ?"
    where_params.extend([page_size, offset])

    rows = conn.execute(query_sql, where_params).fetchall()
    conn.close()

    articles = []
    for row in rows:
        a = dict(row)
        a["domains"] = json.loads(a["domains"] or "[]")
        a["tags"] = json.loads(a["tags"] or "[]")
        a.pop("starred", None)
        a["pinned"] = bool(a.get("pinned", 0))
        articles.append(a)

    return {
        "articles": articles,
        "total": total,
        "page": page,
        "page_size": page_size,
    }

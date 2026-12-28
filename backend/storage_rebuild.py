"""Explicit cleanup for verified local search resources, never business data."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from contextlib import ExitStack, closing
from pathlib import Path

from . import case_embeddings, knowledge_reranker, knowledge_search
from .storage_exports import file_revision
from .storage_inventory import _storage_format_size

_WARNINGS = {
    "search_index": "将清空并压缩当前知识库的检索索引，保留文章、笔记和索引库结构。下次搜索或启动时会在后台重建，期间部分内容仅支持关键词搜索。重建后会重新占用空间。",
    "search_models": "本机多个工作区共用这些模型。清理后知识库和案件检索的语义匹配及相关性排序会受影响，仍可使用关键词搜索。恢复模型需要联网重新安装，系统不会自动下载。保留运行依赖。",
}
_BUSY = "检索资源正在使用或更新，请稍后刷新重试。"
_CHANGED = "检索资源已变化，请刷新后重新确认。"


class _Blocked(Exception):
    pass


def _revision(inventory, path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or path.resolve(strict=True) != path.absolute()
            or path == inventory.db_path.resolve() or path in inventory._sidecars):
        raise _Blocked("链接、非普通文件或当前数据库无法清理。")
    return file_revision(path)


def _models(inventory):
    if any(os.environ.get(key) for key in (
        "STELLA_CASE_EMBEDDING_DIR", "STELLA_KNOWLEDGE_RERANKER_DIR", "STELLA_SEARCH_CACHE_DIR"
    )):
        raise _Blocked("模型位置由外部配置指定，请在原安装位置管理。")
    sources = {
        case_embeddings.model_directory(): {
            "model_quantized.onnx": case_embeddings.MODEL_SHA256, "vocab.txt": case_embeddings.VOCAB_SHA256,
        },
        knowledge_reranker.directory(): knowledge_reranker.FILES,
    }
    files = {}
    for folder, hashes in sources.items():
        if folder not in inventory._model_folders.values():
            continue
        for name, expected in hashes.items():
            path = folder / Path(name).name
            if not os.path.lexists(path):
                continue
            stamp = _revision(inventory, path)
            if path.stat().st_size > 300_000_000:
                raise _Blocked("模型大小异常，无法确认来源。")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise _Blocked("模型文件与安装版本不符，已保留全部模型。")
            files[path] = stamp
    return files


def _check_schema(db):
    # Reject unrelated databases, additional tables, views and triggers.
    objects = set(db.execute("SELECT type,name FROM sqlite_master WHERE type != 'index'"))
    tables = {"documents", "chunks", "chunk_fts", "chunk_fts_content", "chunk_fts_data",
              "chunk_fts_idx", "chunk_fts_docsize", "chunk_fts_config"}
    fts = db.execute("SELECT sql FROM sqlite_master WHERE name='chunk_fts'").fetchone()
    if (objects != {("table", name) for name in tables}
            or fts != ("CREATE VIRTUAL TABLE chunk_fts USING fts5(tokens)",)):
        raise _Blocked("索引库结构与当前版本不符，已保留原文件。")
    # Selecting only known columns would also accept a database carrying
    # additional content that cannot be rebuilt from the source articles.
    for table, expected in (
        ("documents", ("kind", "id", "digest", "vector_ready")),
        ("chunks", ("id", "kind", "doc_id", "field", "start", "text", "vector")),
    ):
        if tuple(row[1] for row in db.execute(f"PRAGMA table_xinfo({table})")) != expected:
            raise _Blocked("索引库字段与当前版本不符，已保留原文件。")
    db.execute("SELECT tokens FROM chunk_fts LIMIT 0")
    if (not db.execute("SELECT 1 FROM documents LIMIT 1").fetchone()
            and not db.execute("PRAGMA freelist_count").fetchone()[0]):
        raise _Blocked("当前索引已为空。")


def _idle_index_stamp(inventory, path):
    if any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")):
        raise _Blocked(_BUSY)
    return _revision(inventory, path)


def _index(inventory):
    if os.environ.get("STELLA_SEARCH_CACHE_DIR"):
        raise _Blocked("检索索引使用自定义目录，请在原位置管理。")
    path = knowledge_search.CorpusIndex(inventory.db_path).path.absolute()
    if not path.exists():
        return {}
    stamp = _idle_index_stamp(inventory, path)
    # Immutable read avoids creating SQLite sidecars during a preview.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        _check_schema(db)
    return {path: stamp}


def _plan(inventory, category):
    files = _models(inventory) if category == "search_models" else _index(inventory)
    if not files:
        raise _Blocked("当前没有可清理的检索资源。")
    digest = hashlib.sha256(category.encode())
    for path, stamp in files.items():
        if _revision(inventory, path) != stamp:
            raise _Blocked(_CHANGED)
        digest.update(os.fsencode(path) + b"\0" + stamp.encode())
    return files, digest.hexdigest()


def rebuild_preview(inventory, category):
    result = {"revision": "", "count": 0, "size": 0, "files": [],
              "warning": _WARNINGS.get(category, ""), "blocked_reason": ""}
    if category not in _WARNINGS:
        return {**result, "blocked_reason": "不支持该分类。"}
    try:
        files, revision = _plan(inventory, category)
        rows = [{"name": inventory.display_path(path), "size": path.stat().st_size} for path in files]
        return {**result, "revision": revision, "count": len(rows), "files": rows,
                "size": sum(row["size"] for row in rows)}
    except _Blocked as exc:
        return {**result, "blocked_reason": str(exc)}
    except (OSError, RuntimeError, sqlite3.Error):
        return {**result, "blocked_reason": "无法核验检索资源，请稍后刷新重试。"}


def _clear_index(inventory, path, stamp, manager):
    # Other processes can refresh this WAL database. Let SQLite obtain
    # exclusive ownership and reclaim pages; never unlink the file or its WAL.
    if _idle_index_stamp(inventory, path) != stamp:
        raise _Blocked(_CHANGED)
    before = path.stat().st_size
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        db.execute("PRAGMA locking_mode=EXCLUSIVE")
        db.execute("BEGIN EXCLUSIVE")
        if _revision(inventory, path) != stamp:
            raise _Blocked(_CHANGED)
        _check_schema(db)
        db.execute("DELETE FROM chunk_fts")
        db.execute("DELETE FROM chunks")
        db.execute("DELETE FROM documents")
        db.commit()
        if manager:
            manager.dirty = True
        try:
            db.execute("VACUUM")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error as exc:
            raise _Blocked("索引已清空，压缩未完成。请刷新统计后重试。") from exc
    return max(0, before - path.stat().st_size)


def clean_rebuildable(inventory, body):
    failed = {"ok": False, "count": 0, "bytes": 0}
    if (not isinstance(body, dict) or set(body) != {"type", "category", "revision"}
            or body["type"] != "rebuildable" or not isinstance(body["category"], str)
            or body["category"] not in _WARNINGS or not isinstance(body["revision"], str)
            or len(body["revision"]) != 64):
        return {**failed, "message": "请先预览并确认清理范围。"}
    category = body["category"]
    try:
        files, revision = _plan(inventory, category)
        if revision != body["revision"]:
            raise _Blocked(_CHANGED)
        with ExitStack() as stack:
            def hold(lock):
                if not lock.acquire(blocking=False):
                    raise _Blocked(_BUSY)
                stack.callback(lock.release)

            hold(knowledge_search._LOCK)
            manager = knowledge_search._MANAGERS.get(str(inventory.db_path.resolve()))
            if manager:
                hold(manager.lock)
                if manager.thread:
                    raise _Blocked(_BUSY)
            if category == "search_index":
                path, stamp = next(iter(files.items()))
                freed = _clear_index(inventory, path, stamp, manager)
                return {"ok": True, "count": 1, "bytes": freed,
                        "message": f"已清空索引并缩减 {_storage_format_size(freed)}，下次搜索或启动时重建。"}

            hold(case_embeddings._INSTALL_LOCK)
            hold(case_embeddings._LOCK)
            hold(knowledge_reranker._LOCK)
            if any(_revision(inventory, path) != stamp for path, stamp in files.items()):
                raise _Blocked(_CHANGED)
            case_embeddings._ENCODER = None
            knowledge_reranker._MODEL = None
            for path, stamp in files.items():
                if _revision(inventory, path) != stamp:
                    raise _Blocked(_CHANGED)
                size = path.stat().st_size
                path.unlink()
                failed["bytes"] += size
                failed["count"] += 1
            return {**failed, "ok": True, "message": f"已清理本地模型 {_storage_format_size(failed['bytes'])}，恢复需联网重新安装。"}
    except _Blocked as exc:
        message = str(exc)
    except sqlite3.Error:
        message = "检索索引被占用或无法核验，请稍后刷新重试。"
    except (OSError, RuntimeError):
        message = "检索资源无法访问，请刷新并核对文件权限。"
    if failed["count"]:
        message = f"已清理 {failed['count']} 个文件，其余已保留。" + message
    return {**failed, "message": message}

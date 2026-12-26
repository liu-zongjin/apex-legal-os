"""Author directory and transactional author tag edits."""

from __future__ import annotations

import json
import sqlite3
from typing import Callable

from fastapi import APIRouter, Body, HTTPException

from . import article_authors


def create_router(get_db: Callable[[], sqlite3.Connection]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/authors")
    def get_authors():
        """获取所有作者及文章数量"""
        conn = get_db()
        rows = conn.execute("SELECT tags FROM articles").fetchall()
        conn.close()
        author_count = {}
        for row in rows:
            tags = json.loads(row["tags"] or "[]")
            for tag in set(tags):
                if tag.startswith("作者:"):
                    author = tag.replace("作者:", "")
                    author_count[author] = author_count.get(author, 0) + 1
        result = [{"author": k, "count": v} for k, v in sorted(author_count.items(), key=lambda x: -x[1])]
        return result


    @router.put("/api/authors/rename")
    def rename_author(payload: dict = Body(...)):
        """重命名作者：同步更新所有文章的「作者:」标签。"""
        old = str(payload.get("old") or "").strip()
        new = str(payload.get("new") or "").strip()
        if not old or not new:
            raise HTTPException(status_code=400, detail="缺少旧名称或新名称")
        if old == new:
            return {"ok": True, "updated": 0}
        old_tag, new_tag = f"作者:{old}", f"作者:{new}"
        conn = get_db()
        updated = 0
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("SELECT id, tags FROM articles").fetchall()
            if any(new_tag in set(json.loads(row["tags"] or "[]")) for row in rows):
                raise HTTPException(status_code=409, detail="同名作者已存在")
            for row in rows:
                tags = json.loads(row["tags"] or "[]")
                if old_tag not in tags:
                    continue
                merged = []
                for item in tags:
                    value = new_tag if item == old_tag else item
                    if value not in merged:
                        merged.append(value)
                conn.execute(
                    "UPDATE articles SET tags=? WHERE id=?",
                    (json.dumps(merged, ensure_ascii=False), row["id"]),
                )
                article_authors.clear_fallback(conn, row["id"])
                updated += 1
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "updated": updated}


    @router.delete("/api/authors/{name}")
    def delete_author(name: str):
        """从所有文章中移除某个作者的「作者:」标签。"""
        target = str(name or "").strip()
        if not target:
            raise HTTPException(status_code=400, detail="缺少名称")
        target_tag = f"作者:{target}"
        conn = get_db()
        updated = 0
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("SELECT id, tags FROM articles").fetchall()
            for row in rows:
                tags = json.loads(row["tags"] or "[]")
                if target_tag not in tags:
                    continue
                remaining = [item for item in tags if item != target_tag]
                conn.execute(
                    "UPDATE articles SET tags=? WHERE id=?",
                    (json.dumps(remaining, ensure_ascii=False), row["id"]),
                )
                article_authors.clear_fallback(conn, row["id"])
                updated += 1
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "updated": updated}

    return router

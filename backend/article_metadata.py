"""Article tag and subcategory edits using the shared taxonomy and tag preferences."""

from __future__ import annotations

import datetime
import json
import sqlite3
from typing import Callable, List

from fastapi import APIRouter, Body, Form, HTTPException
from pydantic import BaseModel

from . import domain_taxonomy as domain_taxonomy_module


class BulkArticleTagsUpdate(BaseModel):
    article_ids: List[int]
    tags: List[str]


PURGED_TAG_NAMES_PREFERENCE_KEY = "tag_group_purged_names_v1"


def _get_purged_tag_names(conn) -> set[str]:
    row = conn.execute(
        "SELECT value_json FROM app_preferences WHERE preference_key = ?",
        (PURGED_TAG_NAMES_PREFERENCE_KEY,),
    ).fetchone()
    if not row:
        return set()
    try:
        value = json.loads(row["value_json"] or "[]")
    except (TypeError, json.JSONDecodeError):
        return set()
    return {item for item in value if isinstance(item, str) and item}


def _set_purged_tag_names(conn, names: set[str]) -> None:
    conn.execute(
        """INSERT INTO app_preferences (preference_key, value_json, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(preference_key) DO UPDATE SET
             value_json=excluded.value_json,
             updated_at=excluded.updated_at""",
        (
            PURGED_TAG_NAMES_PREFERENCE_KEY,
            json.dumps(sorted(names), ensure_ascii=False),
            datetime.datetime.now().isoformat(),
        ),
    )


def _names(raw: str) -> list[str]:
    values = json.loads(raw)
    if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
        raise HTTPException(status_code=400, detail="请输入有效的标签或领域名称")
    return domain_taxonomy_module._items(values)


def _child_ids(values) -> list[int]:
    if not isinstance(values, list) or any(type(value) is not int or value <= 0 for value in values):
        raise HTTPException(status_code=400, detail="子分类 ID 格式不正确")
    return list(dict.fromkeys(values))


def _active_children(conn, article_id):
    return dict(conn.execute(
        "SELECT child.id,parent.name " + domain_taxonomy_module.visible_article_subcategories(conn)
        + " AND choice.article_id=? ORDER BY parent.sort_order,parent.id,child.sort_order,child.id", (article_id,)
    ))


def _save_choices(conn, article_id, *, domains=None, children=None, original_domains=None, original_children=None):
    """Only explicit changes alter manual selections or exclusions, even during reclassification."""
    article = conn.execute("""SELECT domains,manual_domains,excluded_auto_domains FROM articles
                              WHERE id=?""", (article_id,)).fetchone()
    if not article:
        raise HTTPException(status_code=404, detail="文章不存在")
    current = domain_taxonomy_module.visible_domains(article)
    active = _active_children(conn, article_id)
    if ((original_domains is not None and set(original_domains) != set(current)) or
            (original_children is not None and set(original_children) != set(active))):
        raise HTTPException(status_code=409, detail="文章分类已变化，请重新打开标签编辑后核对")
    if domains is None and children is None:
        return current, list(active)

    roots = current.copy() if domains is None else domains.copy()
    selected = [cid for cid, parent in active.items() if parent in roots] if children is None else children
    catalog = domain_taxonomy_module.taxonomy(conn)
    parents = {child["id"]: root["name"] for root in catalog for child in root["children"]}
    for cid in selected:
        if cid not in parents:
            raise HTTPException(status_code=400, detail="子分类不存在")
        if parents[cid] not in roots:
            if domains is not None:
                raise HTTPException(status_code=400, detail="请选择子分类所属的专业领域")
            # The standalone subcategory endpoint also selects its parent.
            roots.append(parents[cid])

    added = [name for name in roots if name not in current]
    removed = [name for name in current if name not in roots]
    if added or removed:
        known = {root["name"] for root in catalog}
        for name in added:
            if not domain_taxonomy_module.is_visible_domain(name):
                raise HTTPException(status_code=400, detail="请输入有效的专业领域名称")
            if name in known:
                continue
            if not 2 <= len(name) <= 40:
                raise HTTPException(status_code=400, detail="请输入有效的专业领域名称")
            conflict = domain_taxonomy_module.topic_conflict(catalog, name, None)
            if conflict:
                raise HTTPException(status_code=409, detail=conflict)
            if conn.execute("SELECT 1 FROM domain_taxonomy_suppressed_roots WHERE name=?", (name,)).fetchone():
                raise HTTPException(status_code=409, detail="该领域已删除或重命名，请先在目录管理中确认")
            created = conn.execute("INSERT INTO domain_taxonomy(name,parent_id,created_at) VALUES (?,NULL,?)",
                                   (name, datetime.datetime.now().isoformat()))
            catalog.append({"id": created.lastrowid, "name": name, "children": []})
        manual = domain_taxonomy_module._items(article["manual_domains"])
        excluded = domain_taxonomy_module._items(article["excluded_auto_domains"])
        manual = [name for name in manual if name not in removed] + [name for name in added if name not in manual]
        excluded = [name for name in excluded if name not in roots] + [name for name in removed if name not in excluded]
        conn.execute("UPDATE articles SET domains=?,manual_domains=?,excluded_auto_domains=? WHERE id=?",
                     (json.dumps(roots, ensure_ascii=False), json.dumps(manual, ensure_ascii=False),
                      json.dumps(excluded, ensure_ascii=False), article_id))
    else:
        roots = current

    changes = [(article_id, cid, "manual") for cid in selected if cid not in active]
    changes.extend((article_id, cid, "excluded") for cid in active if cid not in selected)
    conn.executemany("""INSERT INTO article_subcategory_choices(article_id,subcategory_id,mode)
                        VALUES (?,?,?) ON CONFLICT(article_id,subcategory_id) DO UPDATE SET mode=excluded.mode""",
                     changes)
    # Re-enabling a parent can also reveal manual choices hidden by a legacy parent exclusion.
    return roots, list(_active_children(conn, article_id))


def create_router(get_db: Callable[[], sqlite3.Connection]) -> APIRouter:
    router = APIRouter()

    @router.put("/api/articles/{article_id}/tags")
    async def update_article_tags(
        article_id: int,
        tags: str = Form(...),
        domains: str = Form(None),
        subcategory_ids: str = Form(None),
        original_domains: str = Form(None),
        original_subcategory_ids: str = Form(None),
        original_tags: str = Form(None),
        new_tags: str = Form(None),   # 前端传来的"本次新增"标签列表，用于同步到自定义库
    ):
        """更新文章标签和领域"""
        conn = get_db()

        try:
            tags_list = [tag for tag in _names(tags) if not tag.startswith("作者:")]
            conn.execute("BEGIN IMMEDIATE")
            domains_list, selected = _save_choices(
                conn, article_id, domains=_names(domains) if domains is not None else None,
                children=_child_ids(json.loads(subcategory_ids)) if subcategory_ids is not None else None,
                original_domains=_names(original_domains) if original_domains is not None else None,
                original_children=_child_ids(json.loads(original_subcategory_ids)) if original_subcategory_ids is not None else None,
            )

            # 保留作者标签（如果已存在）
            existing_row = conn.execute("SELECT tags FROM articles WHERE id=?", (article_id,)).fetchone()
            existing_tags = json.loads(existing_row["tags"] or "[]")
            author_tags = [t for t in existing_tags if t.startswith('作者:')]

            final_tags = author_tags + tags_list
            if original_tags is not None:
                before = {tag for tag in _names(original_tags) if not tag.startswith("作者:")}
                current = {tag for tag in existing_tags if not tag.startswith("作者:")}
                requested = set(tags_list)
                if requested == before:
                    # An edit to classifications alone must keep a concurrent tag update.
                    final_tags = existing_tags
                elif current != before and current != requested:
                    raise HTTPException(status_code=409, detail="文章标签已变化，请刷新文章后重新核对")
            if final_tags != existing_tags:
                conn.execute("UPDATE articles SET tags=? WHERE id=?", (json.dumps(final_tags, ensure_ascii=False), article_id))

            # ── 将用户本次新输入的标签同步到自定义库（tag_groups 表）──
            # new_tags 仅包含用户在编辑标签弹窗中手动输入的新标签，不含系统自动标签
            if new_tags:
                new_tags_list = [t for t in _names(new_tags) if not t.startswith('作者:')]
                if new_tags_list:
                    # 获取第一个二级目录（sort_order 最小）
                    default_cat = conn.execute(
                        "SELECT id FROM tag_categories ORDER BY sort_order ASC, id ASC LIMIT 1"
                    ).fetchone()
                    if default_cat:
                        default_cat_id = default_cat["id"]
                        now_ts = datetime.datetime.now().isoformat()
                        purged_tag_names = _get_purged_tag_names(conn)
                        for tag_name in new_tags_list:
                            # 该标签名在 tag_groups 任意目录下均不存在时才插入
                            exists = conn.execute(
                                "SELECT id FROM tag_groups WHERE name = ?", (tag_name,)
                            ).fetchone()
                            if not exists:
                                purged_tag_names.discard(tag_name)
                                max_order = conn.execute(
                                    "SELECT MAX(sort_order) FROM tag_groups WHERE category_id = ?",
                                    (default_cat_id,)
                                ).fetchone()[0]
                                conn.execute(
                                    "INSERT INTO tag_groups (name, category_id, sort_order, created_at) VALUES (?, ?, ?, ?)",
                                    (tag_name, default_cat_id, (max_order or 0) + 1, now_ts)
                                )
                        _set_purged_tag_names(conn, purged_tag_names)

            conn.commit()
            return {"success": True, "tags": final_tags, "domains": domains_list, "subcategory_ids": selected}
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="标签或领域格式错误")
        finally:
            conn.close()


    @router.post("/api/articles/bulk/tags")
    def bulk_add_article_tags(body: BulkArticleTagsUpdate):
        """为多篇文章追加自定义标签，保留各文章已有标签。"""
        article_ids = list(dict.fromkeys(article_id for article_id in body.article_ids if article_id > 0))
        tags = list(dict.fromkeys(tag.strip() for tag in body.tags if tag.strip()))

        if not article_ids:
            raise HTTPException(status_code=400, detail="请至少选择一篇文章")
        if not tags:
            raise HTTPException(status_code=400, detail="请至少添加一个标签")
        if any(tag.startswith("作者:") for tag in tags):
            raise HTTPException(status_code=400, detail="作者标签由系统自动生成，不能手动添加")
        if len(tags) > 50 or any(len(tag) > 100 for tag in tags):
            raise HTTPException(status_code=400, detail="单次最多添加50个标签，且每个标签不超过100个字符")

        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            updated = 0
            unchanged = 0
            missing_ids = []
            for article_id in article_ids:
                article = conn.execute("SELECT tags FROM articles WHERE id = ?", (article_id,)).fetchone()
                if not article:
                    missing_ids.append(article_id)
                    continue
                existing_tags = json.loads(article["tags"] or "[]")
                final_tags = existing_tags + [tag for tag in tags if tag not in existing_tags]
                if final_tags == existing_tags:
                    unchanged += 1
                    continue
                conn.execute(
                    "UPDATE articles SET tags = ? WHERE id = ?",
                    (json.dumps(final_tags, ensure_ascii=False), article_id),
                )
                updated += 1

            # 新输入的标签同时登记到自定义标签库，方便后续筛选和复用。
            default_cat = conn.execute(
                "SELECT id FROM tag_categories ORDER BY sort_order ASC, id ASC LIMIT 1"
            ).fetchone()
            if default_cat:
                default_cat_id = default_cat["id"]
                max_order = conn.execute(
                    "SELECT MAX(sort_order) FROM tag_groups WHERE category_id = ?", (default_cat_id,)
                ).fetchone()[0] or 0
                now_ts = datetime.datetime.now().isoformat()
                next_order = max_order + 1
                purged_tag_names = _get_purged_tag_names(conn)
                for tag in tags:
                    exists = conn.execute("SELECT id FROM tag_groups WHERE name = ?", (tag,)).fetchone()
                    if not exists:
                        purged_tag_names.discard(tag)
                        conn.execute(
                            "INSERT INTO tag_groups (name, category_id, sort_order, created_at) VALUES (?, ?, ?, ?)",
                            (tag, default_cat_id, next_order, now_ts),
                        )
                        next_order += 1
                _set_purged_tag_names(conn, purged_tag_names)

            conn.commit()
            return {
                "success": True,
                "updated_articles": updated,
                "unchanged_articles": unchanged,
                "missing_article_ids": missing_ids,
                "tags": tags,
            }
        except (json.JSONDecodeError, TypeError):
            conn.rollback()
            raise HTTPException(status_code=500, detail="部分文章的标签数据格式错误")
        except HTTPException:
            conn.rollback()
            raise
        except Exception as e:
            conn.rollback()
            raise HTTPException(status_code=500, detail=f"批量添加标签失败: {str(e)}")
        finally:
            conn.close()


    @router.put("/api/articles/{article_id}/subcategories")
    def update_article_subcategories(article_id: int, payload: dict = Body(...)):
        selected = _child_ids(payload.get("ids"))
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            domains, selected = _save_choices(conn, article_id, children=selected)
            conn.commit()
            return {"ids": selected, "domains": domains}
        finally:
            conn.close()

    return router

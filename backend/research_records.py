"""Link cases to research projects and save timeline records with their attachments."""

from __future__ import annotations

import datetime

from fastapi import HTTPException
from pydantic import BaseModel


class CaseTimelineEntryPayload(BaseModel):
    title: str = ""
    content: str = ""
    happened_at: str = ""


def _case_client_names(conn, case_id: int) -> str:
    rows = conn.execute(
        """
        SELECT role, name FROM case_manager_parties
        WHERE case_id=? AND party_group='client' AND name<>''
        ORDER BY sort_order, id
        """,
        (case_id,),
    ).fetchall()
    return "、".join([f"{r['role']}：{r['name']}" if r["role"] else r["name"] for r in rows])


def _ensure_case_research_project(conn, case_id: int) -> int:
    case = conn.execute("SELECT * FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()
    if not case:
        raise HTTPException(status_code=404, detail="案件不存在")
    project = conn.execute(
        "SELECT id FROM research_projects WHERE case_id=? ORDER BY updated_at DESC, id DESC LIMIT 1",
        (case_id,),
    ).fetchone()
    if project:
        return project["id"]
    now = datetime.datetime.now().isoformat()
    client = _case_client_names(conn, case_id)
    case_info = "\n".join([part for part in [case["case_type"] or "", case["memo"] or ""] if part])
    cur = conn.execute(
        """
        INSERT INTO research_projects (case_id, name, client, case_info, issues, status, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (case_id, case["title"], client, case_info, "", case["source_status"] or "active", "", now, now),
    )
    return cur.lastrowid


def _timeline_public_entry(row):
    item = dict(row)
    # Local filesystem paths belong to the desktop-scoped resource API only.
    item.pop('resources_json', None)
    return item


def _require_project(conn, project_id: int):
    row = conn.execute("SELECT * FROM research_projects WHERE id=?", (project_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="案件研究不存在")
    return row


def _save_timeline_entry(table: str, project_id: int, payload: CaseTimelineEntryPayload, entry_id: int = 0, resource_edit=None, *, get_db) -> dict:
    title = (payload.title or "").strip()
    content = (payload.content or "").strip()
    happened_at = (payload.happened_at or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="内容不能为空")
    if table not in {"research_case_ledgers", "research_case_memo_entries"}:
        raise HTTPException(status_code=400, detail="时间轴类型不正确")
    now = datetime.datetime.now().isoformat()
    from contextlib import closing
    with closing(get_db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_project(conn, project_id)
        if entry_id:
            row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (entry_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="记录不存在")
            if resource_edit is not None and row['updated_at'] != resource_edit[1]:
                raise HTTPException(status_code=409, detail="记录已变化，请重新打开后编辑")
            conn.execute(
                f"UPDATE {table} SET title=?, content=?, happened_at=?, updated_at=? WHERE id=?",
                (title, content, happened_at, now, entry_id),
            )
            result_id = entry_id
            created_at = row["created_at"]
        else:
            cur = conn.execute(
                f"""
                INSERT INTO {table} (project_id, title, content, happened_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (project_id, title, content, happened_at, now, now),
            )
            result_id = cur.lastrowid
            created_at = now
        if resource_edit is not None:
            conn.execute(f"UPDATE {table} SET resources_json=? WHERE id=?", (resource_edit[0], result_id))
        conn.execute("UPDATE research_projects SET updated_at=? WHERE id=?", (now, project_id))
    return {
        "success": True,
        "id": result_id,
        "project_id": project_id,
        "title": title,
        "content": content,
        "happened_at": happened_at,
        "created_at": created_at,
        "updated_at": now,
    }


def _delete_timeline_entry(table: str, entry_id: int, *, get_db) -> dict:
    if table not in {"research_case_ledgers", "research_case_memo_entries"}:
        raise HTTPException(status_code=400, detail="时间轴类型不正确")
    conn = get_db()
    conn.execute(f"DELETE FROM {table} WHERE id=?", (entry_id,))
    conn.commit()
    conn.close()
    return {"success": True}

"""Keep case research ledgers and case numbers in sync with hearing records."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import HTTPException

from .case_manager_values import norm, now_iso, row_dict
from .hearing_case_numbers import sync_hearing_case_numbers


def ensure_case_research_project(conn, case_id: int) -> int:
    project = conn.execute(
        "SELECT id FROM research_projects WHERE case_id=? ORDER BY updated_at DESC,id DESC LIMIT 1",
        (case_id,),
    ).fetchone()
    if project:
        return int(project["id"])
    case = conn.execute("SELECT * FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()
    if not case:
        raise HTTPException(status_code=404, detail="对应案件不存在")
    clients = conn.execute(
        """SELECT name FROM case_manager_parties
           WHERE case_id=? AND party_group='client' AND COALESCE(name, '')<>''
           ORDER BY sort_order,id""",
        (case_id,),
    ).fetchall()
    client_names = "、".join(dict.fromkeys(norm(row["name"]) for row in clients if norm(row["name"])))
    case_info = "\n".join(part for part in [norm(case["case_type"]), norm(case["memo"])] if part)
    stamp = now_iso()
    cur = conn.execute(
        """INSERT INTO research_projects
           (case_id,name,client,case_info,issues,status,notes,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (case_id, case["title"], client_names, case_info, "", case["source_status"] or "active", "", stamp, stamp),
    )
    return int(cur.lastrowid)


def sync_hearing_to_case_ledger(conn, hearing_id: int) -> int:
    hearing = conn.execute("SELECT * FROM case_manager_hearings WHERE id=?", (hearing_id,)).fetchone()
    if not hearing:
        raise HTTPException(status_code=404, detail="开庭提醒不存在")
    item = row_dict(hearing)
    sync_hearing_case_numbers(conn, item)
    project_id = ensure_case_research_project(conn, int(item["case_id"]))
    reminder_type = norm(item.get("reminder_type")) or "开庭"
    ledger_title = f"开庭提醒：{reminder_type}"
    details = [
        ("开庭时间", norm(item.get("hearing_at"))),
        ("开庭地点", norm(item.get("location"))),
        ("案号", norm(item.get("case_no"))),
    ]
    content = "\n".join(f"{label}：{value}" for label, value in details if value)
    if not content:
        content = f"已登记{reminder_type}提醒"
    stamp = now_iso()
    happened_at = norm(item.get("hearing_at"))
    existing = conn.execute(
        """SELECT id,project_id,title,content,happened_at,created_at FROM research_case_ledgers
           WHERE source_type='case_manager_hearing' AND source_id=? LIMIT 1""",
        (hearing_id,),
    ).fetchone()
    if existing:
        ledger_id = int(existing["id"])
        changed = (
            int(existing["project_id"]) != project_id
            or norm(existing["title"]) != ledger_title
            or norm(existing["content"]) != content
            or norm(existing["happened_at"]) != happened_at
        )
        if changed:
            conn.execute(
                """UPDATE research_case_ledgers
                   SET project_id=?,title=?,content=?,happened_at=?,updated_at=?
                   WHERE id=?""",
                (project_id, ledger_title, content, happened_at, stamp, ledger_id),
            )
    else:
        changed = True
        cur = conn.execute(
            """INSERT INTO research_case_ledgers
               (project_id,title,content,happened_at,source_type,source_id,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                project_id, ledger_title, content, happened_at,
                "case_manager_hearing", hearing_id, stamp, stamp,
            ),
        )
        ledger_id = int(cur.lastrowid)
    if changed:
        conn.execute("UPDATE research_projects SET updated_at=? WHERE id=?", (stamp, project_id))
    return ledger_id


def delete_hearing_case_ledger(conn, hearing_id: int) -> None:
    conn.execute(
        "DELETE FROM research_case_ledgers WHERE source_type='case_manager_hearing' AND source_id=?",
        (hearing_id,),
    )


def backfill_hearing_case_ledgers(get_db: Callable[[], Any]) -> None:
    with get_db() as conn:
        from .health_maintenance import ensure_health_schema
        ensure_health_schema(conn)
        backfill_done = conn.execute("SELECT 1 FROM case_manager_maintenance WHERE key='hearing-ledgers-v1'").fetchone()
    if not backfill_done:
        with get_db() as conn:
            rows = conn.execute("SELECT id FROM case_manager_hearings ORDER BY id").fetchall()
            for row in rows:
                sync_hearing_to_case_ledger(conn, int(row["id"]))
            conn.commit()
        with get_db() as conn:
            conn.execute("INSERT OR IGNORE INTO case_manager_maintenance VALUES('hearing-ledgers-v1')")
            conn.commit()

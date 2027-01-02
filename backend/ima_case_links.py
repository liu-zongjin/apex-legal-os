"""Local case bookmarks for saved ima answers. Never add a case to a task or its shared snapshot."""
import json
import re

from fastapi import HTTPException

from .task_results import IMA_PREFIX, IMA_TITLE


def manage(results, owner, cases, active, body, fields):
    op, record, case_id = (body.get(k) for k in ("op", "record_id", "case_id"))
    if op not in ("list", "cases", "open", "link", "unlink"):
        raise HTTPException(422, "请选择案件关联操作。")
    if op != "list" and (not isinstance(record, str) or not re.fullmatch("[a-f0-9]{32}", record)):
        raise HTTPException(422, "请重新选择 ima 提问。")
    active = f"{active} AND COALESCE(c.deleted_at,'')='' AND COALESCE(c.case_kind,'ordinary')<>'series'"
    if op != "cases":
        if type(case_id) is not int or not 0 < case_id <= 9223372036854775807:
            raise HTTPException(422, "请重新选择案件。")
        case = cases.execute(f"SELECT c.created_at FROM case_manager_cases c WHERE c.id=? AND {active}",
                             (case_id,)).fetchone()
        if not case:
            raise HTTPException(404, "案件已移除或不可用。")
        identity = (case_id, case["created_at"])
    if op == "list" and not results.path.exists():
        return {"items": []}

    # Scope both directions by the current owner and the original, independent ima request.
    condition = """r.owner=? AND r.kind='custom' AND r.title=? AND r.interrupted=0
        AND json_extract(r.document,'$.case') IS NULL AND json_array_length(r.document,'$.names')=0
        AND substr(json_extract(r.document,'$.request'),1,?)=?
        AND length(json_extract(r.document,'$.result'))>0"""
    params = (owner, IMA_TITLE, len(IMA_PREFIX), IMA_PREFIX)
    with results.db() as db:
        # The case creation stamp prevents reattaching notes to a reused ID after a database restore.
        db.execute("""CREATE TABLE IF NOT EXISTS ima_case_links (
            result_id TEXT NOT NULL REFERENCES results(id) ON DELETE CASCADE,
            case_id INTEGER NOT NULL, case_created TEXT NOT NULL,
            PRIMARY KEY (case_id,case_created,result_id))""")
        db.execute("CREATE INDEX IF NOT EXISTS ima_links_by_result ON ima_case_links(result_id)")
        if op == "list":
            rows = db.execute(f"""SELECT r.id,r.created,json_extract(r.document,'$.request') AS request
                FROM ima_case_links l JOIN results r ON r.id=l.result_id
                WHERE l.case_id=? AND l.case_created=? AND {condition}
                ORDER BY l.rowid DESC""", (*identity, *params))
            return {"items": [dict(record_id=row["id"][:32], created_at=row["created"],
                                   **fields(row["request"])) for row in rows]}

        rows = db.execute(f"SELECT r.id FROM results r WHERE r.id GLOB ? AND {condition} LIMIT 2",
                          (record + "*", *params)).fetchall()
        if len(rows) != 1:
            raise HTTPException(404, "找不到已保存的 ima 回答，请检查当前连接和最近提问。")
        key = rows[0]["id"]
        if op == "open":
            row = db.execute("""SELECT json_extract(r.document,'$.request') AS request,
                        json_extract(r.document,'$.result') AS answer
                    FROM ima_case_links l JOIN results r ON r.id=l.result_id
                    WHERE l.case_id=? AND l.case_created=? AND l.result_id=?""", (*identity, key)).fetchone()
            if not row:
                raise HTTPException(404, "这条问答已从当前案件解除关联。")
            return dict(record_id=record, result=row["answer"], **fields(row["request"]))
        if op == "unlink":
            db.execute("DELETE FROM ima_case_links WHERE case_id=? AND case_created=? AND result_id=?",
                       (*identity, key))
            return {"ok": True}
        if op == "link":
            db.execute("INSERT INTO ima_case_links(case_id,case_created,result_id) VALUES(?,?,?) ON CONFLICT DO NOTHING",
                       (*identity, key))
        linked = dict(db.execute("SELECT case_id,case_created FROM ima_case_links WHERE result_id=?", (key,)))
        rows = cases.execute(f"""SELECT c.id, COALESCE(NULLIF(c.series_display_name,''),c.title) AS title
            FROM json_each(?) link JOIN case_manager_cases c
              ON c.id=CAST(link.key AS INTEGER) AND c.created_at=link.value
            WHERE {active} ORDER BY c.id""", (json.dumps(linked),))
        return {"items": [dict(row) for row in rows]}

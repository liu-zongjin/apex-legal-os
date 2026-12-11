"""Persist case-number display preferences alongside the case save."""

import json

from fastapi import HTTPException

from .case_manager_values import norm, now_iso


CASE_NUMBER_DISPLAY_SELECTION = "case_number_display_selection"


def case_number_display_key(case_id):
    return f"{CASE_NUMBER_DISPLAY_SELECTION}:{case_id}"


def read_case_number_display_selection(conn, case_id):
    row = conn.execute(
        "SELECT value_json FROM app_preferences WHERE preference_key=?",
        (case_number_display_key(case_id),),
    ).fetchone()
    return json.loads(row[0]) if row else None


def save_case_number_display_selection(conn, case_id, body):
    if CASE_NUMBER_DISPLAY_SELECTION not in body:
        return
    selection = body[CASE_NUMBER_DISPLAY_SELECTION]
    if not isinstance(selection, list) or any(
        not isinstance(entry, list) or len(entry) != 3
        or any(not isinstance(value, str) for value in entry)
        for entry in selection
    ):
        raise HTTPException(status_code=400, detail="案号展示设置格式不正确")
    selection = list(dict.fromkeys(tuple(norm(value) for value in entry) for entry in selection))
    conn.execute(
        """INSERT INTO app_preferences(preference_key, value_json, updated_at) VALUES (?, ?, ?)
           ON CONFLICT(preference_key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at""",
        (case_number_display_key(case_id), json.dumps(selection, ensure_ascii=False), now_iso()),
    )


def delete_case_number_display_selections(conn, case_ids):
    conn.executemany(
        "DELETE FROM app_preferences WHERE preference_key=?",
        ((case_number_display_key(case_id),) for case_id in case_ids),
    )

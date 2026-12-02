"""Read-only case-manager queries for lists and association pickers."""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Callable, Dict, List, Tuple

from fastapi import HTTPException

from .case_manager_values import norm, row_dict


def case_list_updated_at_sql(alias: str = "case_manager_cases") -> str:
    """Include existing child edits without rewriting historical business records."""
    return f"""CASE WHEN {alias}.case_kind='series' THEN COALESCE(
        (SELECT replace(MAX(datetime(activity_at)), ' ', 'T') FROM (
            SELECT {alias}.updated_at AS activity_at
            UNION ALL SELECT child.updated_at FROM case_manager_cases child
                WHERE child.parent_series_id={alias}.id AND child.case_kind='series_child'
            UNION ALL SELECT log.created_at FROM case_manager_audit_logs log
                WHERE log.entity_type='series' AND log.case_id IN (
                    SELECT member.id FROM case_manager_cases member
                    WHERE member.id={alias}.id OR
                        (member.parent_series_id={alias}.id AND member.case_kind='series_child')
                )
        )), {alias}.updated_at) ELSE {alias}.updated_at END"""


def case_status_where(status: str = "active", alias: str = "case_manager_cases") -> Tuple[str, List[Any]]:
    if status == "archived":
        return f"{alias}.source_status='archived'", []
    if status == "trash":
        return f"{alias}.source_status='deleted'", []
    if status == "all":
        return "1=1", []
    return f"COALESCE({alias}.source_status, 'active')='active'", []


def list_table(
    get_db: Callable[[], Any],
    table: str,
    q: str = "",
    due: str = "",
    limit: int = 300,
    search_field: str = "all",
    status: str = "active",
) -> List[Dict[str, Any]]:
    allowed = {
        "cases": "case_manager_cases",
        "todos": "case_manager_todos",
        "hearings": "case_manager_hearings",
        "preservations": "case_manager_preservations",
        "appeals": "case_manager_appeals",
    }
    if table not in allowed:
        raise HTTPException(status_code=400, detail="无效的数据类型")
    sql_table = allowed[table]
    where = []
    args: List[Any] = []
    if table == "cases":
        status_sql, status_args = case_status_where(status, sql_table)
        where.append(status_sql)
        args.extend(status_args)
        # Series children are full cases internally, but the top-level case
        # list must contain only ordinary cases and one row per series.
        where.append("COALESCE(case_manager_cases.case_kind, 'ordinary')<>'series_child'")
    else:
        status_sql, status_args = case_status_where(status, "c")
        linked = f"EXISTS (SELECT 1 FROM case_manager_cases c WHERE c.id={sql_table}.case_id AND {status_sql})"
        where.append(f"({sql_table}.case_id IS NULL OR {linked})" if table == "todos" and status in {"active", "all"} else linked)
        args.extend(status_args)
        if table == "todos":
            where.append("COALESCE(case_manager_todos.status, 'pending')<>'completed'")
    if q:
        pattern = f"%{q}%"
        field = search_field if search_field in {"all", "client", "title", "opponent", "case_type", "current_stage"} else "all"
        case_ref = f"{sql_table}.id" if table == "cases" else f"{sql_table}.case_id"
        filters: List[str] = []
        if field in {"all", "title"}:
            filters.append(f"{sql_table}.title LIKE ?")
            args.append(pattern)
        if field in {"all", "case_type"}:
            filters.append(
                f"EXISTS (SELECT 1 FROM case_manager_cases c WHERE c.id={case_ref} AND c.case_type LIKE ?)"
                if table != "cases"
                else f"{sql_table}.case_type LIKE ?"
            )
            args.append(pattern)
        if field in {"all", "current_stage"}:
            filters.append(
                f"EXISTS (SELECT 1 FROM case_manager_cases c WHERE c.id={case_ref} AND c.current_stage LIKE ?)"
                if table != "cases"
                else f"{sql_table}.current_stage LIKE ?"
            )
            args.append(pattern)
        if field in {"all", "client"}:
            filters.append(
                f"EXISTS (SELECT 1 FROM case_manager_parties p WHERE p.case_id={case_ref} AND p.party_group='client' AND p.name LIKE ?)"
            )
            args.append(pattern)
        if field in {"all", "opponent"}:
            filters.append(
                f"EXISTS (SELECT 1 FROM case_manager_parties p WHERE p.case_id={case_ref} AND p.party_group<>'client' AND p.name LIKE ?)"
            )
            args.append(pattern)
        if field == "all":
            extra_cols = {
                "cases": ["court_contact", "party_contact", "memo"],
                "todos": ["todo_title", "notes", "status"],
                "hearings": ["reminder_type", "case_no", "court", "location", "court_contact", "party_contact"],
                "preservations": ["preservation_type", "asset_content", "notes"],
                "appeals": ["appeal_type", "case_no", "court", "court_contact", "party_contact"],
            }[table]
            filters.extend(f"{sql_table}.{col} LIKE ?" for col in extra_cols)
            args.extend([pattern] * len(extra_cols))
            if table == "cases":
                filters.append(
                    f"""EXISTS (
                            SELECT 1 FROM case_manager_parties p
                            WHERE p.case_id={case_ref}
                              AND (p.role LIKE ? OR p.name LIKE ? OR p.credit_code LIKE ?)
                        )"""
                )
                args.extend([pattern, pattern, pattern])
                filters.append(
                    f"""EXISTS (
                            SELECT 1 FROM case_manager_case_numbers n
                            WHERE n.case_id={case_ref}
                              AND (n.number_type LIKE ? OR n.case_no LIKE ? OR n.court LIKE ? OR n.handler_contact LIKE ?)
                        )"""
                )
                args.extend([pattern, pattern, pattern, pattern])
                # Case numbers frequently differ only by full-width versus
                # half-width parentheses or inserted spaces. Let lookup
                # users paste the compact number found in a judicial SMS.
                compact_case_no = re.sub(r"[\s（）()]", "", q)
                if compact_case_no and re.search(r"\d", compact_case_no):
                    compact_sql = "REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(n.case_no,' ',''),'　',''),'（',''),'）',''),'(',''),')','')"
                    filters.append(
                        f"""EXISTS (
                                SELECT 1 FROM case_manager_case_numbers n
                                WHERE n.case_id={case_ref} AND {compact_sql} LIKE ?
                            )"""
                    )
                    args.append(f"%{compact_case_no}%")
                # A series row is searchable through all descendant data.
                filters.append(
                    """EXISTS (
                            SELECT 1 FROM case_manager_cases sc
                            WHERE sc.parent_series_id=case_manager_cases.id
                              AND sc.case_kind='series_child'
                              AND (sc.series_code LIKE ? OR sc.series_display_name LIKE ?
                                   OR sc.case_focus LIKE ? OR sc.other_differences LIKE ?
                                   OR sc.facts_difference LIKE ? OR sc.contract_difference LIKE ?)
                        )"""
                )
                args.extend([pattern] * 6)
                filters.append(
                    """EXISTS (
                            SELECT 1 FROM case_manager_cases sc
                            JOIN case_manager_parties sp ON sp.case_id=sc.id
                            WHERE sc.parent_series_id=case_manager_cases.id
                              AND (sp.name LIKE ? OR sp.role LIKE ? OR sp.credit_code LIKE ?)
                        )"""
                )
                args.extend([pattern] * 3)
                if compact_case_no and re.search(r"\d", compact_case_no):
                    compact_child_sql = "REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(sn.case_no,' ',''),'　',''),'（',''),'）',''),'(',''),')','')"
                    filters.append(
                        f"""EXISTS (
                                SELECT 1 FROM case_manager_cases sc
                                JOIN case_manager_case_numbers sn ON sn.case_id=sc.id
                                WHERE sc.parent_series_id=case_manager_cases.id
                                  AND {compact_child_sql} LIKE ?
                            )"""
                    )
                    args.append(f"%{compact_case_no}%")
                filters.append(
                    """EXISTS (
                            SELECT 1 FROM case_manager_cases sc
                            JOIN case_manager_case_numbers sn ON sn.case_id=sc.id
                            WHERE sc.parent_series_id=case_manager_cases.id
                              AND (sn.case_no LIKE ? OR sn.court LIKE ? OR sn.handler_contact LIKE ?)
                        )"""
                )
                args.extend([pattern] * 3)
                filters.append(
                    """EXISTS (
                            SELECT 1 FROM case_manager_cases sc
                            JOIN case_manager_claims scl ON scl.case_id=sc.id
                            WHERE sc.parent_series_id=case_manager_cases.id
                              AND (scl.claim_text LIKE ? OR scl.calculation_basis LIKE ? OR scl.legal_basis LIKE ?)
                        )"""
                )
                args.extend([pattern] * 3)
        where.append("(" + " OR ".join(filters) + ")")
    if due and table != "cases":
        date_col = "hearing_at" if table == "hearings" else "remind_at" if table == "todos" else "deadline_at"
        today = dt.date.today()
        if due == "overdue":
            where.append(f"date({date_col}) < date(?)")
            args.append(today.isoformat())
        elif due.endswith("d"):
            days = int(due[:-1])
            where.append(f"date({date_col}) BETWEEN date(?) AND date(?)")
            args.extend([today.isoformat(), (today + dt.timedelta(days=days)).isoformat()])
    if table == "cases":
        if status == "active":
            order = "COALESCE(pinned, 0) DESC, datetime(list_updated_at) DESC, id DESC"
        else:
            order = "datetime(list_updated_at) DESC, id DESC"
    else:
        date_col = "hearing_at" if table == "hearings" else "remind_at" if table == "todos" else "deadline_at"
        today = dt.date.today()
        old_cutoff = today - dt.timedelta(days=15)
        # 默认排序：
        # 1. 近 15 天内已过期的提醒，最近过期的排前；
        # 2. 今天及未来提醒，按即将到期/开庭的时间升序；
        # 3. 超过 15 天以前的过期提醒；
        # 4. 没有日期的记录。
        order = (
            f"CASE "
            f"WHEN {date_col} IS NULL OR {date_col}='' THEN 3 "
            f"WHEN date({date_col}) < date('{old_cutoff.isoformat()}') THEN 2 "
            f"WHEN date({date_col}) < date('{today.isoformat()}') THEN 0 "
            f"ELSE 1 END ASC, "
            f"CASE WHEN date({date_col}) < date('{today.isoformat()}') THEN date({date_col}) END DESC, "
            f"CASE WHEN date({date_col}) >= date('{today.isoformat()}') THEN datetime({date_col}) END ASC, "
            "id DESC"
        )
    projection = f"*, {case_list_updated_at_sql(sql_table)} AS list_updated_at" if table == "cases" else "*"
    sql = f"SELECT {projection} FROM {sql_table}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY {order} LIMIT ?"
    args.append(max(1, min(int(limit or 300), 1000)))
    with get_db() as conn:
        items = [row_dict(r) for r in conn.execute(sql, args).fetchall()]
        if table == "cases":
            for item in items:
                item["updated_at"] = item.pop("list_updated_at")
        return items


def _parse_lookup_dims(query: str) -> Dict[str, str]:
    """解析高级检索前缀：案号:xxx 法院:xxx 当事人:xxx，其余文本作通用检索。"""
    dims: Dict[str, str] = {"case_no": "", "court": "", "party": "", "text": ""}
    rest = query.strip()
    while rest:
        match = re.match(r"^(案号|法院|当事人)[：:]\s*([^ \t]+)", rest)
        if not match:
            dims["text"] = rest
            break
        key = {"案号": "case_no", "法院": "court", "当事人": "party"}[match.group(1)]
        dims[key] = (dims[key] + " " + match.group(2)).strip()
        rest = rest[match.end():].lstrip()
    return dims


def _select_lookup_cases(conn: Any, dims: Dict[str, str], max_items: int, offset: int = 0) -> List[Dict[str, Any]]:
    """Find ordinary cases and series containers for the association picker.

        Series children deliberately stay out of the top-level result set, but
        all of their searchable fields participate in finding their parent.
        The client then exposes the matching child as a selectable row.
        """
    where = ["c.source_status='active'", "COALESCE(c.case_kind,'ordinary')<>'series_child'"]
    args: List[Any] = []
    if dims["case_no"]:
        compact = re.sub(r"[\s（）()《》〈〉·.]", "", dims["case_no"])
        pattern = f"%{compact}%"
        where.append(
            """(EXISTS (
                    SELECT 1 FROM case_manager_case_numbers n
                    WHERE n.case_id=c.id
                      AND REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(n.case_no,' ',''),'　',''),'（',''),'）',''),'(',''),')','') LIKE ?
                ) OR EXISTS (
                    SELECT 1 FROM case_manager_cases sc
                    JOIN case_manager_case_numbers sn ON sn.case_id=sc.id
                    WHERE sc.parent_series_id=c.id AND sc.case_kind='series_child' AND sc.source_status='active'
                      AND REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(sn.case_no,' ',''),'　',''),'（',''),'）',''),'(',''),')','') LIKE ?
                ))"""
        )
        args.extend([pattern, pattern])
    if dims["court"]:
        pattern = f"%{dims['court']}%"
        where.append(
            """(EXISTS (SELECT 1 FROM case_manager_case_numbers n WHERE n.case_id=c.id AND n.court LIKE ?)
                   OR c.court_contact LIKE ?
                   OR EXISTS (SELECT 1 FROM case_manager_hearings h WHERE h.case_id=c.id AND h.court LIKE ?)
                   OR EXISTS (
                       SELECT 1 FROM case_manager_cases sc
                       LEFT JOIN case_manager_case_numbers sn ON sn.case_id=sc.id
                       LEFT JOIN case_manager_hearings sh ON sh.case_id=sc.id
                       WHERE sc.parent_series_id=c.id AND sc.case_kind='series_child' AND sc.source_status='active'
                         AND (sn.court LIKE ? OR sc.court_contact LIKE ? OR sh.court LIKE ?)
                   ))"""
        )
        args.extend([pattern] * 6)
    if dims["party"]:
        pattern = f"%{dims['party']}%"
        where.append(
            """(EXISTS (
                    SELECT 1 FROM case_manager_parties p
                    WHERE p.case_id=c.id AND (p.name LIKE ? OR p.role LIKE ?)
                ) OR EXISTS (
                    SELECT 1 FROM case_manager_cases sc
                    JOIN case_manager_parties sp ON sp.case_id=sc.id
                    WHERE sc.parent_series_id=c.id AND sc.case_kind='series_child' AND sc.source_status='active'
                      AND (sp.name LIKE ? OR sp.role LIKE ?)
                ))"""
        )
        args.extend([pattern] * 4)
    text = dims["text"]
    if text:
        pattern = f"%{text}%"
        compact = re.sub(r"[\s（）()]", "", text)
        compact_pattern = f"%{compact}%"
        where.append(
            """(c.title LIKE ?
                    OR c.case_type LIKE ?
                    OR c.current_stage LIKE ?
                    OR c.memo LIKE ?
                    OR EXISTS (
                        SELECT 1 FROM case_manager_parties p
                        WHERE p.case_id=c.id AND (p.name LIKE ? OR p.role LIKE ? OR p.credit_code LIKE ?)
                    )
                    OR EXISTS (
                        SELECT 1 FROM case_manager_case_numbers n
                        WHERE n.case_id=c.id AND (n.case_no LIKE ? OR n.court LIKE ?)
                    )
                    OR EXISTS (
                        SELECT 1 FROM case_manager_cases sc
                        WHERE sc.parent_series_id=c.id AND sc.case_kind='series_child' AND sc.source_status='active'
                          AND (sc.title LIKE ? OR sc.series_code LIKE ? OR sc.series_display_name LIKE ?
                               OR sc.case_type LIKE ? OR sc.current_stage LIKE ? OR sc.memo LIKE ?
                               OR EXISTS (SELECT 1 FROM case_manager_parties sp WHERE sp.case_id=sc.id AND (sp.name LIKE ? OR sp.role LIKE ? OR sp.credit_code LIKE ?))
                               OR EXISTS (SELECT 1 FROM case_manager_case_numbers sn WHERE sn.case_id=sc.id AND (sn.case_no LIKE ? OR sn.court LIKE ?)))
                    )
                    OR EXISTS (
                        SELECT 1 FROM case_manager_case_numbers n
                        WHERE n.case_id=c.id
                          AND REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(n.case_no,' ',''),'　',''),'（',''),'）',''),'(',''),')','') LIKE ?
                    )
                    OR EXISTS (
                        SELECT 1 FROM case_manager_cases sc
                        JOIN case_manager_case_numbers sn ON sn.case_id=sc.id
                        WHERE sc.parent_series_id=c.id AND sc.case_kind='series_child' AND sc.source_status='active'
                          AND REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(sn.case_no,' ',''),'　',''),'（',''),'）',''),'(',''),')','') LIKE ?
                    ))"""
        )
        args.extend([pattern] * 20 + [compact_pattern, compact_pattern])
    rows = conn.execute(
        f"SELECT * FROM case_manager_cases c WHERE {' AND '.join(where)} ORDER BY c.updated_at DESC, c.id DESC LIMIT ? OFFSET ?",
        [*args, max_items, offset],
    ).fetchall()
    return [row_dict(row) for row in rows]


def lookup_cases(get_db: Callable[[], Any], q: str = "", limit: int = 20, offset: int = 0) -> Dict[str, Any]:
    query = norm(q)
    max_items = max(1, min(int(limit or 20), 200))
    offset = max(0, int(offset))
    with get_db() as conn:
        items = _select_lookup_cases(conn, _parse_lookup_dims(query), max_items + 1, offset)
        has_more = len(items) > max_items
        items = items[:max_items]
        # Supply enough context for a lawyer to identify a case from the
        # menu without opening each record.  This is deliberately batched
        # because the picker loads candidates in bounded pages.
        item_ids = [int(item["id"]) for item in items]
        root_parties: Dict[int, Dict[str, List[Dict[str, str]]]] = {}
        root_numbers: Dict[int, List[Dict[str, str]]] = {}
        if item_ids:
            marks = ",".join("?" for _ in item_ids)
            party_rows = conn.execute(
                f"""SELECT case_id,party_group,role,name FROM case_manager_parties
                        WHERE case_id IN ({marks}) ORDER BY case_id,sort_order,id""",
                item_ids,
            ).fetchall()
            for party in party_rows:
                groups = root_parties.setdefault(int(party["case_id"]), {"clients": [], "opponents": []})
                key = "clients" if norm(party["party_group"]) == "client" else "opponents"
                groups[key].append({"name": norm(party["name"]), "role": norm(party["role"])})
            number_rows = conn.execute(
                f"""SELECT case_id,number_type,case_no,court FROM case_manager_case_numbers
                        WHERE case_id IN ({marks}) ORDER BY case_id,sort_order,id""",
                item_ids,
            ).fetchall()
            for number in number_rows:
                root_numbers.setdefault(int(number["case_id"]), []).append({
                    "number_type": norm(number["number_type"]),
                    "case_no": norm(number["case_no"]),
                    "court": norm(number["court"]),
                })
        for item in items:
            item["children"] = []
            groups = root_parties.get(int(item["id"]), {"clients": [], "opponents": []})
            item["clients"] = groups["clients"]
            item["opponents"] = groups["opponents"]
            item["case_numbers"] = root_numbers.get(int(item["id"]), [])
            if item.get("case_kind") != "series":
                continue
            child_rows = conn.execute(
                """SELECT c.id,c.title,c.case_type,c.updated_at,c.series_code,c.series_display_name,c.current_stage
                       FROM case_manager_cases c
                       WHERE c.parent_series_id=? AND c.case_kind='series_child' AND c.source_status='active'
                       ORDER BY c.series_order,c.id""",
                (item["id"],),
            ).fetchall()
            children = [row_dict(row) for row in child_rows]
            parties_by_case: Dict[int, Dict[str, List[Dict[str, str]]]] = {}
            party_rows = conn.execute(
                """SELECT p.case_id,p.party_group,p.role,p.name
                       FROM case_manager_parties p
                       JOIN case_manager_cases c ON c.id=p.case_id
                       WHERE c.parent_series_id=? AND c.case_kind='series_child' AND c.source_status='active'
                       ORDER BY p.case_id,p.sort_order,p.id""",
                (item["id"],),
            ).fetchall()
            for party in party_rows:
                case_id = int(party["case_id"])
                groups = parties_by_case.setdefault(case_id, {"clients": [], "opponents": []})
                key = "clients" if norm(party["party_group"]) == "client" else "opponents"
                groups[key].append({"name": norm(party["name"]), "role": norm(party["role"])})
            numbers_by_case: Dict[int, List[Dict[str, str]]] = {}
            number_rows = conn.execute(
                """SELECT n.case_id,n.number_type,n.case_no,n.court
                       FROM case_manager_case_numbers n
                       JOIN case_manager_cases c ON c.id=n.case_id
                       WHERE c.parent_series_id=? AND c.case_kind='series_child' AND c.source_status='active'
                       ORDER BY n.case_id,n.sort_order,n.id""",
                (item["id"],),
            ).fetchall()
            for number in number_rows:
                numbers_by_case.setdefault(int(number["case_id"]), []).append({
                    "number_type": norm(number["number_type"]),
                    "case_no": norm(number["case_no"]),
                    "court": norm(number["court"]),
                })
            party_fields_by_case: Dict[int, List[Dict[str, str]]] = {}
            profile_row = conn.execute(
                "SELECT table_columns_json FROM case_manager_series_profiles WHERE series_case_id=?",
                (item["id"],),
            ).fetchone()
            try:
                table_columns = json.loads(profile_row["table_columns_json"] or "[]") if profile_row else []
            except (TypeError, ValueError, json.JSONDecodeError):
                table_columns = []
            party_tokens = ("当事人", "申请人", "被申请人", "原告", "被告", "上诉人", "被上诉人", "债权人", "债务人", "业主", "购房人", "承租人", "出租人", "委托人", "对方")
            party_columns = {
                norm(column.get("key")): norm(column.get("label"))
                for column in table_columns
                if norm(column.get("key")).startswith("custom_")
                and (norm(column.get("source")) in {"parties", "clients", "opponents"}
                     or any(token in norm(column.get("label")) for token in party_tokens))
            }
            if party_columns:
                cell_rows = conn.execute(
                    """SELECT child_case_id,column_key,value_text
                           FROM case_manager_series_cell_values
                           WHERE series_case_id=? AND COALESCE(value_text,'')<>''
                           ORDER BY child_case_id,id""",
                    (item["id"],),
                ).fetchall()
                for cell in cell_rows:
                    key = norm(cell["column_key"])
                    if key not in party_columns:
                        continue
                    party_fields_by_case.setdefault(int(cell["child_case_id"]), []).append({
                        "label": party_columns[key], "value": norm(cell["value_text"]),
                    })
            for child in children:
                groups = parties_by_case.get(int(child["id"]), {"clients": [], "opponents": []})
                child["clients"] = groups["clients"]
                child["opponents"] = groups["opponents"]
                child["case_numbers"] = numbers_by_case.get(int(child["id"]), [])
                child["party_fields"] = party_fields_by_case.get(int(child["id"]), [])
            item["children"] = children
        # Only a presence flag is exposed; folder paths stay in the binding API.
        bound_ids = set()
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_manager_folder_bindings'").fetchone():
            candidate_ids = [int(row["id"]) for item in items for row in [item, *item["children"]]]
            for start in range(0, len(candidate_ids), 200):
                batch = candidate_ids[start:start + 200]
                marks = ",".join("?" for _ in batch)
                bound_ids.update(int(row[0]) for row in conn.execute(
                    f"SELECT case_id FROM case_manager_folder_bindings WHERE case_id IN ({marks})", batch
                ).fetchall())
    return {
        "has_more": has_more,
        "next_offset": offset + len(items),
        "items": [
            {
                "id": item["id"],
                "folder_bound": int(item["id"]) in bound_ids,
                "title": item.get("title") or "",
                "case_type": item.get("case_type") or "",
                "current_stage": item.get("current_stage") or "",
                "clients": item.get("clients") or [],
                "opponents": item.get("opponents") or [],
                "case_numbers": item.get("case_numbers") or [],
                "updated_at": item.get("updated_at") or "",
                "case_kind": item.get("case_kind") or "ordinary",
                "children": [
                    {
                        "id": child.get("id"),
                        "folder_bound": int(child["id"]) in bound_ids,
                        "title": child.get("title") or "",
                        "display_name": child.get("series_display_name") or child.get("title") or "",
                        "series_code": child.get("series_code") or "",
                        "case_type": child.get("case_type") or "",
                        "current_stage": child.get("current_stage") or "",
                        "updated_at": child.get("updated_at") or "",
                        "clients": child.get("clients") or [],
                        "opponents": child.get("opponents") or [],
                        "case_numbers": child.get("case_numbers") or [],
                        "party_fields": child.get("party_fields") or [],
                    }
                    for child in item.get("children") or []
                ],
            }
            for item in items
        ]
    }


def lookup_parties(get_db: Callable[[], Any], q: str = "", party_group: str = "", limit: int = 20) -> Dict[str, Any]:
    query = norm(q)
    group = norm(party_group)
    max_items = max(1, min(int(limit or 20), 50))
    with get_db() as conn:
        if group == "client":
            where = ["COALESCE(c.name, '')<>''"]
            args: List[Any] = []
            if query:
                where.append("c.name LIKE ?")
                args.append(f"%{query}%")
            rows = conn.execute(
                f"""SELECT c.name, 'client' AS party_group, c.updated_at,
                               count(DISTINCT p.case_id) AS use_count
                        FROM case_manager_clients c
                        LEFT JOIN case_manager_parties p
                          ON p.party_group='client'
                         AND (p.client_id=c.id OR (p.client_id IS NULL AND p.name=c.name))
                        WHERE {' AND '.join(where)}
                        GROUP BY c.id, c.name, c.updated_at
                        ORDER BY use_count DESC, c.updated_at DESC, c.name
                        LIMIT ?""",
                [*args, max_items],
            ).fetchall()
        else:
            where = ["COALESCE(o.name, '')<>''"]
            args = []
            if query:
                where.append("o.name LIKE ?")
                args.append(f"%{query}%")
            rows = conn.execute(
                f"""SELECT o.name, 'other' AS party_group, o.updated_at,
                               count(DISTINCT p.case_id) AS use_count
                        FROM case_manager_opponents o
                        LEFT JOIN case_manager_parties p
                          ON p.party_group<>'client'
                         AND (p.opponent_id=o.id OR (p.opponent_id IS NULL AND p.name=o.name))
                        WHERE {' AND '.join(where)}
                        GROUP BY o.id, o.name, o.updated_at
                        ORDER BY use_count DESC, o.updated_at DESC, o.name
                        LIMIT ?""",
                [*args, max_items],
            ).fetchall()
    return {"items": [row_dict(r) for r in rows]}

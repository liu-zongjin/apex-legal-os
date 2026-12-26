"""Series parties, case numbers, claims and milestones within the caller's transaction."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException

from .case_manager_values import now_iso as _now, row_dict as _row
from .series_profile import _text


CLAIM_MODES = {"common", "inherit", "replace", "supplement", "exclude", "add"}
MILESTONE_STATUSES = {"planned", "completed", "cancelled"}
PUBLIC_CLAIM_FIELDS = ("claim_code", "claim_text", "amount_text", "currency", "calculation_basis", "legal_basis", "notes")


def public_claim_value(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": row["id"], **{key: _text(row.get(key)) for key in PUBLIC_CLAIM_FIELDS}}


def public_party_value(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row["id"], "party_group": "client" if row.get("party_group") == "client" else "other",
        **{key: _text(row.get(key)) for key in ("role", "name", "credit_code")},
    }


def public_editor_rows(raw: Any, current: List[Dict[str, Any]], field: str) -> List[Dict[str, Any]]:
    fields = PUBLIC_CLAIM_FIELDS if field == "common_claims" else ("party_group", "role", "name", "credit_code")
    if not isinstance(raw, list):
        raise HTTPException(400, "请提交完整的公共记录行")
    allowed_ids = {row["id"] for row in current}
    used_ids = set()
    result = []
    for row in raw:
        if not isinstance(row, dict) or any(not isinstance(row.get(key, ""), str) for key in fields):
            raise HTTPException(400, "公共记录行包含无效字段")
        record_id = row.get("id")
        if record_id is not None and (
            type(record_id) is not int or record_id not in allowed_ids or record_id in used_ids
        ):
            raise HTTPException(409, "公共记录行已变化，请重新打开该系列核对")
        if record_id is not None:
            used_ids.add(record_id)
        values = {key: _text(row.get(key)) for key in fields}
        if field == "parties":
            if values["party_group"] not in {"client", "other"} or not (values["name"] or values["role"] or record_id):
                raise HTTPException(400, "请填写公共当事人的名称或诉讼地位")
        elif not (record_id or values["claim_text"] or values["amount_text"]):
            raise HTTPException(400, "请填写共同请求的内容或金额")
        result.append({"id": record_id, **values})
    if field == "common_claims":
        codes = {row["claim_code"] for row in result if row["claim_code"]}
        sequence = 1
        for row in result:
            if row["id"] is None and not row["claim_code"]:
                while f"R{sequence:03d}" in codes:
                    sequence += 1
                row["claim_code"] = f"R{sequence:03d}"
                codes.add(row["claim_code"])
    return result


def save_public_parties(conn: Any, series_id: int, rows, before, stamp: str) -> None:
    existing = {row["id"]: row for row in before}
    retained = set()
    for index, row in enumerate(rows):
        record_id = row["id"]
        group, role, name, credit = (row[key] for key in ("party_group", "role", "name", "credit_code"))
        old = existing.get(record_id)
        if old:
            retained.add(record_id)
            old_values = public_party_value(old)
            if old_values == row and old["sort_order"] == index:
                continue
            if old_values["party_group"] == group and old_values["name"] == name:
                group = old["party_group"]
                client_id, opponent_id = old["client_id"], old["opponent_id"]
            else:
                client_id, opponent_id = party_directory_ids(conn, group, name, credit, stamp)
            conn.execute(
                """UPDATE case_manager_parties
                   SET party_group=?,role=?,name=?,credit_code=?,client_id=?,opponent_id=?,sort_order=?,updated_at=?
                   WHERE id=?""",
                (group, role, name, credit, client_id, opponent_id, index, stamp, record_id),
            )
        else:
            client_id, opponent_id = party_directory_ids(conn, group, name, credit, stamp)
            conn.execute(
                """INSERT INTO case_manager_parties
                   (case_id,party_group,role,name,credit_code,client_id,opponent_id,sort_order,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (series_id, group, role, name, credit, client_id, opponent_id, index, stamp, stamp),
            )
    conn.executemany("DELETE FROM case_manager_parties WHERE id=?",
                     [(record_id,) for record_id in existing.keys() - retained])


def public_claim_removal_impact(conn: Any, before, after) -> List[Dict[str, Any]]:
    ids = sorted({row["id"] for row in before} - {row["id"] for row in after})
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    return [_row(row) for row in conn.execute(
        f"""SELECT o.parent_claim_id AS claim_id,o.id AS override_id,c.id AS case_id,
                   c.series_code,c.series_display_name AS display_name
            FROM case_manager_claims o JOIN case_manager_cases c ON c.id=o.case_id
            WHERE o.parent_claim_id IN ({marks}) ORDER BY o.parent_claim_id,c.series_order,c.id,o.id""", ids
    )]


def party_directory_ids(conn: Any, group: str, name: str, credit_code: str, stamp: str) -> Tuple[Optional[int], Optional[int]]:
    if not name:
        return None, None
    if group == "client":
        conn.execute(
            """INSERT OR IGNORE INTO case_manager_clients
               (client_type,name,identity_code,address,contact_person,phone,invoice_info,created_at,updated_at)
               VALUES ('单位',?,?, '', '', '', '', ?,?)""",
            (name, credit_code, stamp, stamp),
        )
        row = conn.execute("SELECT id FROM case_manager_clients WHERE name=?", (name,)).fetchone()
        return row[0] if row else None, None
    conn.execute(
        """INSERT OR IGNORE INTO case_manager_opponents
           (opponent_type,name,identity_code,address,contact_person,phone,notes,created_at,updated_at)
           VALUES ('单位',?,?, '', '', '', '', ?,?)""",
        (name, credit_code, stamp, stamp),
    )
    row = conn.execute("SELECT id FROM case_manager_opponents WHERE name=?", (name,)).fetchone()
    return None, row[0] if row else None


def replace_parties(conn: Any, case_id: int, parties: Iterable[Dict[str, Any]]) -> None:
    stamp = _now()
    conn.execute("DELETE FROM case_manager_parties WHERE case_id=?", (case_id,))
    for index, party in enumerate(parties or []):
        group = "client" if _text(party.get("party_group")) == "client" else "other"
        name = _text(party.get("name"))
        role = _text(party.get("role"))
        credit_code = _text(party.get("credit_code"))
        if not (name or role):
            continue
        client_id, opponent_id = party_directory_ids(conn, group, name, credit_code, stamp)
        conn.execute(
            """INSERT INTO case_manager_parties
               (case_id,party_group,role,name,credit_code,client_id,opponent_id,sort_order,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (case_id, group, role, name, credit_code, client_id, opponent_id, index, stamp, stamp),
        )


def replace_case_numbers(conn: Any, case_id: int, numbers: Iterable[Dict[str, Any]]) -> None:
    stamp = _now()
    conn.execute("DELETE FROM case_manager_case_numbers WHERE case_id=?", (case_id,))
    for index, item in enumerate(numbers or []):
        values = {
            "number_type": _text(item.get("number_type")),
            "case_no": _text(item.get("case_no")),
            "court": _text(item.get("court")),
            "handler_contact": _text(item.get("handler_contact")),
            "first_filing_at": _text(item.get("first_filing_at"))[:10],
            "first_judgment_served_at": _text(item.get("first_judgment_served_at"))[:10],
            "second_filing_at": _text(item.get("second_filing_at"))[:10],
            "second_judgment_effective_at": _text(item.get("second_judgment_effective_at"))[:10],
        }
        if not any(values.values()):
            continue
        conn.execute(
            """INSERT INTO case_manager_case_numbers
               (case_id,number_type,case_no,court,handler_contact,sort_order,first_filing_at,
                first_judgment_served_at,second_filing_at,second_judgment_effective_at,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (case_id, values["number_type"], values["case_no"], values["court"], values["handler_contact"], index,
             values["first_filing_at"], values["first_judgment_served_at"], values["second_filing_at"],
             values["second_judgment_effective_at"], stamp, stamp),
        )


def replace_claims(
    conn: Any, case_id: int, claims: Iterable[Dict[str, Any]], parent_kind: bool = False, *, stable_ids: bool = False,
) -> None:
    stamp = _now()
    claims = list(claims or [])
    if parent_kind:
        # Preserve stable common-claim ids so child inherit/replace/exclude
        # links survive edits to the common template.
        existing = [_row(r) for r in conn.execute(
            "SELECT * FROM case_manager_claims WHERE case_id=? ORDER BY sort_order,id", (case_id,)
        ).fetchall()]
        by_code = {_text(item.get("claim_code")): item for item in existing if _text(item.get("claim_code"))}
        by_id = {item["id"]: item for item in existing}
        retained: set[int] = set()
        for index, claim in enumerate(claims):
            code = _text(claim.get("claim_code"))
            if not stable_ids and not code:
                code = f"R{index + 1:03d}"
            current = by_id.get(claim.get("id")) if stable_ids else by_code.get(code)
            if current:
                retained.add(int(current["id"]))
                if stable_ids and public_claim_value(current) == claim and current["sort_order"] == index:
                    continue
            values = (
                code, _text(claim.get("claim_text")), _text(claim.get("amount_text")),
                _text(claim.get("currency")) or "CNY", _text(claim.get("calculation_basis")),
                _text(claim.get("legal_basis")), _text(claim.get("notes")), index, stamp,
            )
            if current:
                conn.execute(
                    """UPDATE case_manager_claims SET claim_mode='common',claim_code=?,claim_text=?,amount_text=?,currency=?,
                       calculation_basis=?,legal_basis=?,notes=?,sort_order=?,updated_at=? WHERE id=?""",
                    (*values, current["id"]),
                )
            else:
                cur = conn.execute(
                    """INSERT INTO case_manager_claims
                       (case_id,parent_claim_id,claim_mode,claim_code,claim_text,amount_text,currency,
                        calculation_basis,legal_basis,notes,sort_order,created_at,updated_at)
                       VALUES (?,NULL,'common',?,?,?,?,?,?,?,?,?,?)""",
                    (case_id, *values[:-1], stamp, stamp),
                )
                retained.add(int(cur.lastrowid))
        for item in existing:
            if int(item["id"]) not in retained:
                conn.execute("DELETE FROM case_manager_claims WHERE id=?", (item["id"],))
        return
    conn.execute("DELETE FROM case_manager_claims WHERE case_id=?", (case_id,))
    for index, claim in enumerate(claims):
        mode = _text(claim.get("claim_mode")) or ("common" if parent_kind else "add")
        if parent_kind:
            mode = "common"
        elif mode not in CLAIM_MODES - {"common"}:
            mode = "add"
        parent_claim_id = claim.get("parent_claim_id") or None
        conn.execute(
            """INSERT INTO case_manager_claims
               (case_id,parent_claim_id,claim_mode,claim_code,claim_text,amount_text,currency,
                calculation_basis,legal_basis,notes,sort_order,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (case_id, parent_claim_id, mode, _text(claim.get("claim_code")), _text(claim.get("claim_text")),
             _text(claim.get("amount_text")), _text(claim.get("currency")) or "CNY",
             _text(claim.get("calculation_basis")), _text(claim.get("legal_basis")), _text(claim.get("notes")),
             index, stamp, stamp),
        )


def replace_milestones(conn: Any, case_id: int, milestones: Iterable[Dict[str, Any]]) -> None:
    stamp = _now()
    conn.execute("DELETE FROM case_manager_milestones WHERE case_id=?", (case_id,))
    for index, item in enumerate(milestones or []):
        mtype = _text(item.get("milestone_type")) or "自定义"
        status = _text(item.get("milestone_status")) or "completed"
        if status not in MILESTONE_STATUSES:
            status = "completed"
        conn.execute(
            """INSERT INTO case_manager_milestones
               (case_id,milestone_type,title,milestone_status,happened_at,notes,sort_order,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (case_id, mtype, _text(item.get("title")) or mtype, status, _text(item.get("happened_at")),
             _text(item.get("notes")), index, stamp, stamp),
        )

"""Client and opponent profiles and their links to ordinary and imported cases."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional

from fastapi import File, Form, HTTPException, Request, UploadFile

from . import ai_config
from .case_manager_options import set_managed_option_hidden
from .case_manager_values import norm, now_iso, row_dict
from .case_recognition_agents import wait_for_draft_ai
from .case_notice_recognition import (
    clean_notice_text,
    enhance_opponent_profile_with_ai,
    extract_notice_upload_text,
    parse_opponent_profile_text,
)
from .finchina_mcp import FinChinaError, lookup_company_profile, search_company_candidates
from .qcc_mcp import (
    QccMCPError,
    lookup_company_profile as qcc_lookup_company_profile,
    resolve_company_candidates as qcc_search_company_candidates,
)


def normalized_client_body(body: Dict[str, Any]) -> Dict[str, Any]:
    contacts = [
        {"name": norm(item.get("name")), "phone": norm(item.get("phone"))}
        for item in (body.get("contacts") or [])
        if isinstance(item, dict) and (norm(item.get("name")) or norm(item.get("phone")))
    ]
    first_contact = contacts[0] if contacts else {"name": "", "phone": ""}
    client_type = norm(body.get("client_type")) or "单位"
    return {
        "client_type": client_type,
        "name": norm(body.get("name")),
        "document_type": norm(body.get("document_type")),
        "nationality": norm(body.get("nationality")) or "中国",
        "gender": norm(body.get("gender")),
        "identity_code": norm(body.get("identity_code")),
        "address": norm(body.get("address")),
        "legal_representative": norm(body.get("legal_representative")) if client_type == "单位" else "",
        "legal_representative_title": norm(body.get("legal_representative_title")) if client_type == "单位" else "",
        "legal_representative_document_type": norm(body.get("legal_representative_document_type")) if client_type == "单位" else "",
        "legal_representative_document_number": norm(body.get("legal_representative_document_number")) if client_type == "单位" else "",
        "legal_representative_mobile": norm(body.get("legal_representative_mobile")) if client_type == "单位" else "",
        "registered_capital": norm(body.get("registered_capital")) if client_type == "单位" else "",
        "establishment_date": norm(body.get("establishment_date")) if client_type == "单位" else "",
        "registration_status": norm(body.get("registration_status")) if client_type == "单位" else "",
        "business_scope": norm(body.get("business_scope")) if client_type == "单位" else "",
        "enterprise_nature": norm(body.get("enterprise_nature")) if client_type == "单位" else "",
        "industry": norm(body.get("industry")) if client_type == "单位" else "",
        "region": norm(body.get("region")) if client_type == "单位" else "",
        "data_source": norm(body.get("data_source")) if client_type == "单位" else "",
        "source_checked_at": norm(body.get("source_checked_at")) if client_type == "单位" else "",
        "contact_person": first_contact["name"],
        "phone": first_contact["phone"],
        "contacts": contacts,
        "contacts_json": json.dumps(contacts, ensure_ascii=False),
        "invoice_info": norm(body.get("invoice_info")),
    }


def insert_client_record(conn, body, stamp: str) -> int:
    cur = conn.execute(
        """INSERT INTO case_manager_clients
           (client_type,name,document_type,nationality,gender,identity_code,address,legal_representative,legal_representative_title,legal_representative_document_type,legal_representative_document_number,legal_representative_mobile,registered_capital,establishment_date,
            registration_status,business_scope,enterprise_nature,industry,region,data_source,source_checked_at,
            contact_person,phone,invoice_info,contacts_json,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            body["client_type"], body["name"], body["document_type"], body["nationality"], body["gender"], body["identity_code"], body["address"],
            body["legal_representative"], body["legal_representative_title"], body["legal_representative_document_type"], body["legal_representative_document_number"], body["legal_representative_mobile"], body["registered_capital"], body["establishment_date"],
            body["registration_status"], body["business_scope"], body["enterprise_nature"],
            body["industry"], body["region"], body["data_source"], body["source_checked_at"],
            body["contact_person"], body["phone"], body["invoice_info"], body["contacts_json"], stamp, stamp,
        ),
    )
    return int(cur.lastrowid)


def normalized_opponent_body(body: Dict[str, Any]) -> Dict[str, Any]:
    contacts = [
        {"name": norm(item.get("name")), "phone": norm(item.get("phone"))}
        for item in (body.get("contacts") or [])
        if isinstance(item, dict) and (norm(item.get("name")) or norm(item.get("phone")))
    ]
    first_contact = contacts[0] if contacts else {"name": "", "phone": ""}
    opponent_type = norm(body.get("opponent_type")) or "单位"
    is_company = opponent_type == "单位"
    return {
        "opponent_type": opponent_type,
        "name": norm(body.get("name")),
        "document_type": norm(body.get("document_type")),
        "nationality": norm(body.get("nationality")) or "中国",
        "gender": norm(body.get("gender")),
        "identity_code": norm(body.get("identity_code")),
        "address": norm(body.get("address")),
        "legal_representative": norm(body.get("legal_representative")) if is_company else "",
        "legal_representative_document_type": norm(body.get("legal_representative_document_type")) if is_company else "",
        "legal_representative_document_number": norm(body.get("legal_representative_document_number")) if is_company else "",
        "legal_representative_mobile": norm(body.get("legal_representative_mobile")) if is_company else "",
        "registered_capital": norm(body.get("registered_capital")) if is_company else "",
        "establishment_date": norm(body.get("establishment_date")) if is_company else "",
        "registration_status": norm(body.get("registration_status")) if is_company else "",
        "business_scope": norm(body.get("business_scope")) if is_company else "",
        "enterprise_nature": norm(body.get("enterprise_nature")) if is_company else "",
        "industry": norm(body.get("industry")) if is_company else "",
        "region": norm(body.get("region")) if is_company else "",
        "data_source": norm(body.get("data_source")) if is_company else "",
        "source_checked_at": norm(body.get("source_checked_at")) if is_company else "",
        "contact_person": first_contact["name"],
        "phone": first_contact["phone"],
        "contacts": contacts,
        "contacts_json": json.dumps(contacts, ensure_ascii=False),
        "notes": norm(body.get("notes")),
    }


def insert_opponent_record(conn, body, stamp: str) -> int:
    cur = conn.execute(
        """INSERT INTO case_manager_opponents
           (opponent_type,name,document_type,nationality,gender,identity_code,address,legal_representative,legal_representative_document_type,legal_representative_document_number,legal_representative_mobile,registered_capital,establishment_date,
            registration_status,business_scope,enterprise_nature,industry,region,data_source,source_checked_at,
            contact_person,phone,notes,contacts_json,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            body["opponent_type"], body["name"], body["document_type"], body["nationality"], body["gender"], body["identity_code"], body["address"],
            body["legal_representative"], body["legal_representative_document_type"], body["legal_representative_document_number"], body["legal_representative_mobile"], body["registered_capital"], body["establishment_date"],
            body["registration_status"], body["business_scope"], body["enterprise_nature"],
            body["industry"], body["region"], body["data_source"], body["source_checked_at"],
            body["contact_person"], body["phone"], body["notes"], body["contacts_json"], stamp, stamp,
        ),
    )
    opponent_id = int(cur.lastrowid)
    set_managed_option_hidden(conn, "opponent", body["name"], False)
    return opponent_id


def upsert_party(conn, case_id: int, group: str, role: str, name: str, credit_code: str = "", sort_order: int = 0,
                 *, archive_id: Optional[int] = None) -> None:
    if not (role or name or credit_code):
        return
    stamp = now_iso()
    client_id = None
    opponent_id = None
    if archive_id is not None:
        # An add-only import must not copy or update an existing profile's fields.
        if group == "client":
            client_id = archive_id
        else:
            opponent_id = archive_id
    elif group == "client" and name:
        existing_client = conn.execute(
            "SELECT id, identity_code FROM case_manager_clients WHERE name=?",
            (name,),
        ).fetchone()
        if existing_client:
            client_id = int(existing_client["id"])
            client_credit_code = norm(existing_client["identity_code"])
            if client_credit_code:
                credit_code = client_credit_code
            elif credit_code:
                conn.execute(
                    "UPDATE case_manager_clients SET identity_code=?, updated_at=? WHERE id=?",
                    (credit_code, stamp, client_id),
                )
        else:
            cur = conn.execute(
                """INSERT INTO case_manager_clients
                   (client_type, name, identity_code, address, contact_person, phone, invoice_info, created_at, updated_at)
                   VALUES ('单位', ?, ?, '', '', '', '', ?, ?)""",
                (name, credit_code, stamp, stamp),
            )
            client_id = int(cur.lastrowid)
    elif name:
        existing_opponent = conn.execute(
            "SELECT id, identity_code FROM case_manager_opponents WHERE name=?",
            (name,),
        ).fetchone()
        if existing_opponent:
            opponent_id = int(existing_opponent["id"])
            if credit_code and not norm(existing_opponent["identity_code"]):
                conn.execute(
                    "UPDATE case_manager_opponents SET identity_code=?, updated_at=? WHERE id=?",
                    (credit_code, stamp, opponent_id),
                )
        else:
            cur = conn.execute(
                """INSERT INTO case_manager_opponents
                   (opponent_type, name, identity_code, address, contact_person, phone, notes, created_at, updated_at)
                   VALUES ('单位', ?, ?, '', '', '', '', ?, ?)""",
                (name, credit_code, stamp, stamp),
            )
            opponent_id = int(cur.lastrowid)
    conn.execute(
        """INSERT INTO case_manager_parties
           (case_id, party_group, role, name, credit_code, client_id, opponent_id, sort_order, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(case_id, party_group, role, name)
           DO UPDATE SET credit_code=excluded.credit_code, client_id=excluded.client_id, opponent_id=excluded.opponent_id,
                         sort_order=excluded.sort_order, updated_at=excluded.updated_at""",
        (case_id, group, role, name, credit_code, client_id, opponent_id, sort_order, stamp, stamp),
    )


def add_imported_party(conn, case_id, party, index):
    """Only used inside an explicitly new case's transaction. Never merge archive fields."""
    client = party["party_group"] == "client"
    table = "case_manager_clients" if client else "case_manager_opponents"
    identity = party["identity_code"]
    profile = conn.execute(
        f"""SELECT id, (TRIM(COALESCE(identity_code,''))<>'' AND ?<>''
                   AND UPPER(TRIM(identity_code))<>UPPER(?)) AS conflict
            FROM {table} WHERE name=?""", (identity, identity, party["name"]),
    ).fetchone()
    if profile:
        if profile["conflict"]:
            raise HTTPException(409, "当事人身份信息有冲突，未建案。请在 Stella 核实档案，勿省略证件重试。")
        archive_id = profile["id"]
    else:
        key = "client_type" if client else "opponent_type"
        normalize = normalized_client_body if client else normalized_opponent_body
        insert = insert_client_record if client else insert_opponent_record
        body = normalize({**party, key: party["party_type"], "contacts": [
            {"name": party["contact_person"], "phone": party["phone"]},
        ]})
        body["nationality"] = ""  # The source did not supply nationality.
        archive_id = insert(conn, body, now_iso())
    upsert_party(conn, case_id, party["party_group"], party["role"], party["name"], identity, index,
                 archive_id=archive_id)
    return archive_id, bool(profile)


def client_case_summary(conn, case: Dict[str, Any]) -> str:
    case_id = int(case["id"])
    numbers = [
        norm(r[0])
        for r in conn.execute(
            "SELECT case_no FROM case_manager_case_numbers WHERE case_id=? AND COALESCE(case_no, '')<>'' ORDER BY sort_order,id LIMIT 3",
            (case_id,),
        ).fetchall()
        if norm(r[0])
    ]
    counts = {
        "待办": conn.execute("SELECT count(*) FROM case_manager_todos WHERE case_id=?", (case_id,)).fetchone()[0],
        "开庭": conn.execute("SELECT count(*) FROM case_manager_hearings WHERE case_id=?", (case_id,)).fetchone()[0],
        "保全": conn.execute("SELECT count(*) FROM case_manager_preservations WHERE case_id=?", (case_id,)).fetchone()[0],
        "期限": conn.execute("SELECT count(*) FROM case_manager_appeals WHERE case_id=?", (case_id,)).fetchone()[0],
    }
    parts = []
    if case.get("case_type"):
        parts.append(f"案由：{case['case_type']}")
    if numbers:
        parts.append(f"案号：{'；'.join(numbers)}")
    count_text = "、".join(f"{label}{count}" for label, count in counts.items() if count)
    if count_text:
        parts.append(count_text)
    status = case.get("source_status") or "active"
    if status == "archived":
        parts.append("已归档")
    return "；".join(parts) or "暂无案件综述"


async def _ai_lookup_company(action: str, company_name: str) -> Dict[str, Any]:
    """万得财汇查询失败时自动降级到企查查·企业信息，保证导入可用。"""
    try:
        if action == "profile":
            return await lookup_company_profile(company_name)
        return await search_company_candidates(company_name)
    except FinChinaError as finchina_exc:
        try:
            if action == "profile":
                return await qcc_lookup_company_profile(company_name)
            return await qcc_search_company_candidates(company_name)
        except QccMCPError as qcc_exc:
            if action == "profile":
                detail = f"万得财汇（{finchina_exc}）与企查查（{qcc_exc}）均未能提供企业信息"
            else:
                detail = f"万得财汇（{finchina_exc}）与企查查（{qcc_exc}）均未能找到匹配企业"
            raise HTTPException(status_code=502, detail=detail) from qcc_exc


def register_party_directory_routes(app, get_db: Callable[[], Any]) -> None:
    def get_client_detail(client_id: int) -> Dict[str, Any]:
        with get_db() as conn:
            client = row_dict(conn.execute(
                "SELECT * FROM case_manager_clients WHERE id=?",
                (client_id,),
            ).fetchone())
            if not client:
                raise HTTPException(status_code=404, detail="委托人不存在")
            try:
                contacts = json.loads(client.pop("contacts_json", "[]") or "[]")
            except (TypeError, ValueError, json.JSONDecodeError):
                contacts = []
            client["contacts"] = [
                {"name": norm(item.get("name")), "phone": norm(item.get("phone"))}
                for item in contacts if isinstance(item, dict) and (norm(item.get("name")) or norm(item.get("phone")))
            ]
            rows = conn.execute(
                """SELECT DISTINCT c.id,c.title,c.case_type,c.source_status,c.updated_at
                   FROM case_manager_cases c
                   JOIN case_manager_parties p ON p.case_id=c.id
                   WHERE p.client_id=? AND COALESCE(c.source_status, 'active')<>'trash'
                   ORDER BY CASE WHEN COALESCE(c.source_status, 'active')='active' THEN 0 ELSE 1 END,
                            datetime(c.updated_at) DESC,c.id DESC""",
                (client_id,),
            ).fetchall()
            client["cases"] = []
            for row in rows:
                case = row_dict(row)
                case["summary"] = client_case_summary(conn, case)
                client["cases"].append(case)
            client["case_count"] = len(client["cases"])
            return client

    @app.get("/api/case-manager/clients")
    def list_clients(q: str = "", limit: int = 500):
        query = norm(q)
        args: List[Any] = []
        where = ""
        if query:
            pattern = f"%{query}%"
            where = """WHERE c.name LIKE ? OR c.identity_code LIKE ? OR c.legal_representative LIKE ?
                       OR c.contact_person LIKE ? OR c.phone LIKE ? OR c.contacts_json LIKE ? OR c.address LIKE ?
                       OR c.registered_capital LIKE ? OR c.registration_status LIKE ? OR c.business_scope LIKE ?
                       OR c.enterprise_nature LIKE ? OR c.industry LIKE ? OR c.region LIKE ?"""
            args.extend([pattern] * 13)
        args.append(max(1, min(int(limit or 500), 2000)))
        with get_db() as conn:
            rows = conn.execute(
                f"""SELECT c.*,
                           (SELECT count(DISTINCT p.case_id)
                            FROM case_manager_parties p
                            JOIN case_manager_cases k ON k.id=p.case_id
                            WHERE p.client_id=c.id AND COALESCE(k.source_status, 'active')<>'trash') AS case_count
                           ,(SELECT count(DISTINCT p.case_id)
                             FROM case_manager_parties p
                             JOIN case_manager_cases k ON k.id=p.case_id
                             WHERE p.client_id=c.id AND COALESCE(k.source_status, 'active')='active') AS active_case_count
                           ,(SELECT count(DISTINCT p.case_id)
                             FROM case_manager_parties p
                             JOIN case_manager_cases k ON k.id=p.case_id
                             WHERE p.client_id=c.id AND k.source_status='archived') AS archived_case_count
                    FROM case_manager_clients c
                    {where}
                    ORDER BY active_case_count DESC, case_count DESC, datetime(c.updated_at) DESC, c.name
                    LIMIT ?""",
                args,
            ).fetchall()
        return {"items": [row_dict(r) for r in rows]}

    @app.post("/api/case-manager/clients/ai-lookup")
    async def ai_lookup_client(request: Request):
        body = await request.json()
        company_name = norm(body.get("name"))
        if not company_name:
            raise HTTPException(status_code=400, detail="请先输入法人客户名称")
        return await _ai_lookup_company(norm(body.get("action")), company_name)

    @app.get("/api/case-manager/client-case-numbers")
    def client_case_numbers(name: str = ""):
        name = norm(name)
        if not name:
            return {"items": []}
        with get_db() as conn:
            rows = conn.execute(
                """SELECT n.case_no, n.number_type, n.court, c.updated_at
                   FROM case_manager_cases c
                   JOIN case_manager_parties p ON p.case_id=c.id AND p.party_group='client'
                   LEFT JOIN case_manager_clients cl ON cl.id=p.client_id
                   JOIN case_manager_case_numbers n ON n.case_id=c.id
                   WHERE (cl.name=? OR (p.client_id IS NULL AND p.name=?))
                     AND COALESCE(c.source_status,'active')<>'deleted'
                     AND COALESCE(n.case_no,'')<>''
                   ORDER BY datetime(c.updated_at) DESC, c.id DESC, n.sort_order, n.id""",
                (name, name),
            ).fetchall()
            seen = set()
            items = []
            for row in rows:
                item = row_dict(row)
                if item["case_no"] not in seen:
                    seen.add(item["case_no"])
                    items.append(item)
            return {"items": items}

    @app.get("/api/case-manager/clients/{client_id}")
    def client_detail(client_id: int):
        return get_client_detail(client_id)

    @app.post("/api/case-manager/clients")
    async def create_client(request: Request):
        body = normalized_client_body(await request.json())
        if not body["name"]:
            raise HTTPException(status_code=400, detail="请填写委托人名称或姓名")
        stamp = now_iso()
        with get_db() as conn:
            if conn.execute("SELECT id FROM case_manager_clients WHERE name=?", (body["name"],)).fetchone():
                raise HTTPException(status_code=409, detail="该委托人已存在")
            client_id = insert_client_record(conn, body, stamp)
            conn.commit()
        return get_client_detail(client_id)

    @app.put("/api/case-manager/clients/{client_id}")
    async def update_client(client_id: int, request: Request):
        body = normalized_client_body(await request.json())
        if not body["name"]:
            raise HTTPException(status_code=400, detail="请填写委托人名称或姓名")
        stamp = now_iso()
        with get_db() as conn:
            existing = row_dict(conn.execute(
                "SELECT * FROM case_manager_clients WHERE id=?",
                (client_id,),
            ).fetchone())
            if not existing:
                raise HTTPException(status_code=404, detail="委托人不存在")
            duplicate = conn.execute(
                "SELECT id FROM case_manager_clients WHERE name=? AND id<>?",
                (body["name"], client_id),
            ).fetchone()
            if duplicate:
                raise HTTPException(status_code=409, detail="同名委托人已存在")
            conn.execute(
                """UPDATE case_manager_clients
                   SET client_type=?,name=?,document_type=?,nationality=?,gender=?,identity_code=?,address=?,legal_representative=?,legal_representative_title=?,legal_representative_document_type=?,legal_representative_document_number=?,legal_representative_mobile=?,contact_person=?,phone=?,
                       invoice_info=?,contacts_json=?,registered_capital=?,establishment_date=?,registration_status=?,
                       business_scope=?,enterprise_nature=?,industry=?,region=?,data_source=?,source_checked_at=?,
                       updated_at=? WHERE id=?""",
                (
                    body["client_type"], body["name"], body["document_type"], body["nationality"], body["gender"], body["identity_code"], body["address"],
                    body["legal_representative"], body["legal_representative_title"], body["legal_representative_document_type"], body["legal_representative_document_number"], body["legal_representative_mobile"], body["contact_person"], body["phone"], body["invoice_info"],
                    body["contacts_json"], body["registered_capital"], body["establishment_date"],
                    body["registration_status"], body["business_scope"], body["enterprise_nature"],
                    body["industry"], body["region"], body["data_source"], body["source_checked_at"],
                    stamp, client_id,
                ),
            )
            conn.execute(
                """UPDATE case_manager_parties
                   SET name=?,credit_code=?,updated_at=? WHERE client_id=?""",
                (body["name"], body["identity_code"], stamp, client_id),
            )
            conn.commit()
        return get_client_detail(client_id)

    @app.delete("/api/case-manager/clients/{client_id}")
    def delete_client(client_id: int):
        with get_db() as conn:
            client = conn.execute("SELECT id FROM case_manager_clients WHERE id=?", (client_id,)).fetchone()
            if not client:
                raise HTTPException(status_code=404, detail="委托人不存在")
            linked_cases = conn.execute(
                "SELECT count(DISTINCT case_id) FROM case_manager_parties WHERE client_id=?",
                (client_id,),
            ).fetchone()[0]
            conn.execute("DELETE FROM case_manager_parties WHERE client_id=?", (client_id,))
            conn.execute("DELETE FROM case_manager_clients WHERE id=?", (client_id,))
            conn.commit()
        return {"ok": True, "linked_cases": linked_cases}

    def get_opponent_detail(opponent_id: int) -> Dict[str, Any]:
        with get_db() as conn:
            opponent = row_dict(conn.execute(
                "SELECT * FROM case_manager_opponents WHERE id=?",
                (opponent_id,),
            ).fetchone())
            if not opponent:
                raise HTTPException(status_code=404, detail="对方不存在")
            try:
                contacts = json.loads(opponent.pop("contacts_json", "[]") or "[]")
            except (TypeError, ValueError, json.JSONDecodeError):
                contacts = []
            opponent["contacts"] = [
                {"name": norm(item.get("name")), "phone": norm(item.get("phone"))}
                for item in contacts if isinstance(item, dict) and (norm(item.get("name")) or norm(item.get("phone")))
            ]
            rows = conn.execute(
                """SELECT DISTINCT c.id,c.title,c.case_type,c.source_status,c.updated_at
                   FROM case_manager_cases c
                   JOIN case_manager_parties p ON p.case_id=c.id
                   WHERE p.opponent_id=? AND COALESCE(c.source_status, 'active')<>'trash'
                   ORDER BY CASE WHEN COALESCE(c.source_status, 'active')='active' THEN 0 ELSE 1 END,
                            datetime(c.updated_at) DESC,c.id DESC""",
                (opponent_id,),
            ).fetchall()
            opponent["cases"] = []
            for row in rows:
                case = row_dict(row)
                case["summary"] = client_case_summary(conn, case)
                opponent["cases"].append(case)
            opponent["case_count"] = len(opponent["cases"])
            return opponent

    @app.get("/api/case-manager/opponents")
    def list_opponents(q: str = "", limit: int = 500):
        query = norm(q)
        args: List[Any] = []
        where = ""
        if query:
            pattern = f"%{query}%"
            where = """WHERE o.name LIKE ? OR o.identity_code LIKE ? OR o.legal_representative LIKE ?
                       OR o.contact_person LIKE ? OR o.phone LIKE ? OR o.contacts_json LIKE ? OR o.address LIKE ?
                       OR o.registered_capital LIKE ? OR o.registration_status LIKE ? OR o.business_scope LIKE ?
                       OR o.enterprise_nature LIKE ? OR o.industry LIKE ? OR o.region LIKE ? OR o.notes LIKE ?"""
            args.extend([pattern] * 14)
        args.append(max(1, min(int(limit or 500), 2000)))
        with get_db() as conn:
            rows = conn.execute(
                f"""SELECT o.*,
                           (SELECT count(DISTINCT p.case_id)
                            FROM case_manager_parties p
                            JOIN case_manager_cases k ON k.id=p.case_id
                            WHERE p.opponent_id=o.id AND COALESCE(k.source_status, 'active')<>'trash') AS case_count,
                           (SELECT count(DISTINCT p.case_id)
                            FROM case_manager_parties p
                            JOIN case_manager_cases k ON k.id=p.case_id
                            WHERE p.opponent_id=o.id AND COALESCE(k.source_status, 'active')='active') AS active_case_count,
                           (SELECT count(DISTINCT p.case_id)
                            FROM case_manager_parties p
                            JOIN case_manager_cases k ON k.id=p.case_id
                            WHERE p.opponent_id=o.id AND k.source_status='archived') AS archived_case_count
                    FROM case_manager_opponents o
                    {where}
                    ORDER BY active_case_count DESC, case_count DESC, datetime(o.updated_at) DESC, o.name
                    LIMIT ?""",
                args,
            ).fetchall()
        return {"items": [row_dict(r) for r in rows]}

    @app.post("/api/case-manager/opponents/ai-lookup")
    async def ai_lookup_opponent(request: Request):
        body = await request.json()
        company_name = norm(body.get("name"))
        if not company_name:
            raise HTTPException(status_code=400, detail="请先输入对方单位名称")
        return await _ai_lookup_company(norm(body.get("action")), company_name)

    @app.post("/api/case-manager/opponents/recognize")
    async def recognize_opponent_profile(
        text: str = Form(""),
        files: Optional[List[UploadFile]] = File(None),
    ):
        uploads = list(files or [])
        if len(uploads) > 8:
            raise HTTPException(status_code=400, detail="单次最多识别 8 张截图或文件")
        parts: List[str] = [norm(text)]
        file_results: List[Dict[str, Any]] = []
        for file in uploads:
            result = await extract_notice_upload_text(file)
            file_results.append({k: result.get(k) for k in ("filename", "error")})
            if result.get("text"):
                parts.append(result["text"])
        combined = clean_notice_text("\n\n".join(part for part in parts if part))
        if not combined:
            upload_errors = [
                f"{item.get('filename') or '上传文件'}：{item.get('error')}"
                for item in file_results if item.get("error")
            ]
            detail = "；".join(upload_errors) or "请粘贴用户信息截图，或选择图片、PDF、TXT 文件"
            raise HTTPException(status_code=400, detail=detail)
        local_parsed = parse_opponent_profile_text(combined)
        parsed = local_parsed
        ai_model = ""
        ai_confidence = 0
        ai_error = ""
        try:
            parsed, ai_model, ai_confidence = await wait_for_draft_ai(
                enhance_opponent_profile_with_ai(combined, local_parsed), combined,
            )
        except Exception as exc:
            ai_error = str(exc)
        populated = sum(bool(parsed.get(field)) for field in (
            "opponent_type", "name", "identity_code", "address", "legal_representative",
            "registered_capital", "establishment_date", "registration_status",
        ))
        confidence = min(max(ai_confidence, populated * 11), 100)
        return {
            "ok": True,
            "item": {key: parsed.get(key, [] if key == "contacts" else "") for key in (
                "opponent_type", "name", "identity_code", "address", "legal_representative",
                "registered_capital", "establishment_date", "registration_status",
                "business_scope", "enterprise_nature", "industry", "region", "contacts", "notes",
            )},
            "confidence": confidence,
            "files": file_results,
            "ai": {
                "used": bool(ai_model),
                "requested_model": ai_config.DEFAULT_AI_MODEL,
                "model": ai_model,
                "confidence": ai_confidence,
                "error": ai_error,
            },
        }

    @app.get("/api/case-manager/opponents/{opponent_id}")
    def opponent_detail(opponent_id: int):
        return get_opponent_detail(opponent_id)

    @app.post("/api/case-manager/opponents")
    async def create_opponent(request: Request):
        body = normalized_opponent_body(await request.json())
        if not body["name"]:
            raise HTTPException(status_code=400, detail="请填写对方名称或姓名")
        stamp = now_iso()
        with get_db() as conn:
            if conn.execute("SELECT id FROM case_manager_opponents WHERE name=?", (body["name"],)).fetchone():
                raise HTTPException(status_code=409, detail="该对方已存在")
            opponent_id = insert_opponent_record(conn, body, stamp)
            conn.commit()
        return get_opponent_detail(opponent_id)

    @app.put("/api/case-manager/opponents/{opponent_id}")
    async def update_opponent(opponent_id: int, request: Request):
        body = normalized_opponent_body(await request.json())
        if not body["name"]:
            raise HTTPException(status_code=400, detail="请填写对方名称或姓名")
        stamp = now_iso()
        with get_db() as conn:
            existing = row_dict(conn.execute("SELECT * FROM case_manager_opponents WHERE id=?", (opponent_id,)).fetchone())
            if not existing:
                raise HTTPException(status_code=404, detail="对方不存在")
            if conn.execute("SELECT id FROM case_manager_opponents WHERE name=? AND id<>?", (body["name"], opponent_id)).fetchone():
                raise HTTPException(status_code=409, detail="同名对方已存在")
            conn.execute(
                """UPDATE case_manager_opponents
                   SET opponent_type=?,name=?,document_type=?,nationality=?,gender=?,identity_code=?,address=?,legal_representative=?,legal_representative_document_type=?,legal_representative_document_number=?,legal_representative_mobile=?,contact_person=?,phone=?,
                       notes=?,contacts_json=?,registered_capital=?,establishment_date=?,registration_status=?,
                       business_scope=?,enterprise_nature=?,industry=?,region=?,data_source=?,source_checked_at=?,
                       updated_at=? WHERE id=?""",
                (
                    body["opponent_type"], body["name"], body["document_type"], body["nationality"], body["gender"], body["identity_code"], body["address"],
                    body["legal_representative"], body["legal_representative_document_type"], body["legal_representative_document_number"], body["legal_representative_mobile"], body["contact_person"], body["phone"], body["notes"],
                    body["contacts_json"], body["registered_capital"], body["establishment_date"],
                    body["registration_status"], body["business_scope"], body["enterprise_nature"],
                    body["industry"], body["region"], body["data_source"], body["source_checked_at"], stamp, opponent_id,
                ),
            )
            conn.execute(
                "UPDATE case_manager_parties SET name=?,credit_code=?,updated_at=? WHERE opponent_id=?",
                (body["name"], body["identity_code"], stamp, opponent_id),
            )
            set_managed_option_hidden(conn, "opponent", existing.get("name", ""), True)
            set_managed_option_hidden(conn, "opponent", body["name"], False)
            conn.commit()
        return get_opponent_detail(opponent_id)

    @app.delete("/api/case-manager/opponents/{opponent_id}")
    def delete_opponent(opponent_id: int):
        with get_db() as conn:
            opponent = row_dict(conn.execute("SELECT id,name FROM case_manager_opponents WHERE id=?", (opponent_id,)).fetchone())
            if not opponent:
                raise HTTPException(status_code=404, detail="对方不存在")
            linked_cases = conn.execute(
                "SELECT count(DISTINCT case_id) FROM case_manager_parties WHERE opponent_id=?",
                (opponent_id,),
            ).fetchone()[0]
            conn.execute("DELETE FROM case_manager_parties WHERE opponent_id=?", (opponent_id,))
            conn.execute("DELETE FROM case_manager_opponents WHERE id=?", (opponent_id,))
            set_managed_option_hidden(conn, "opponent", opponent.get("name", ""), True)
            conn.commit()
        return {"ok": True, "linked_cases": linked_cases}

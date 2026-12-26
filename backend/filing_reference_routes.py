"""Local filing reference data, folder selection and stored lawyer certificates."""

from __future__ import annotations

import datetime as dt
import os
import shutil
from pathlib import Path
from typing import Any, Callable

from fastapi import File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from .filing_parties import _dedupe_agents, _identity_conflict
from .filing_profiles import _execution_default_service_contact, _filing_phones, _party_from_library
from .filing_values import _identity_key, _json, _loads, _norm, _now
from .platform_files import has_picker, run as run_desktop


def register_filing_reference_routes(
    app: Any, get_db: Callable[[], Any], *, phone_presets: Callable[[Any], Any],
) -> None:
    @app.get("/api/automated-filing/reference-data")
    def reference_data():
        """Reusable data from the authorization generator and delivery book."""
        with get_db() as conn:
            clients, opponents = [], []
            try:
                rows = conn.execute(
                    """SELECT c.id,c.name,c.client_type AS party_type,c.identity_code,c.document_type,c.nationality,c.gender,c.address,c.legal_representative,
                              c.legal_representative_title,c.legal_representative_document_type,c.legal_representative_document_number,c.legal_representative_mobile,c.phone,COALESCE(c.filing_profile_json,'{}') AS filing_profile_json
                       FROM case_manager_clients c
                       ORDER BY c.name"""
                ).fetchall()
                clients = [_party_from_library(row, role="plaintiffs") for row in rows]
            except Exception:
                clients = []
            try:
                rows = conn.execute(
                    """SELECT id,name,opponent_type AS party_type,identity_code,document_type,nationality,gender,address,legal_representative,
                              '' AS legal_representative_title,legal_representative_document_type,legal_representative_document_number,legal_representative_mobile,phone,COALESCE(filing_profile_json,'{}') AS filing_profile_json
                       FROM case_manager_opponents ORDER BY name"""
                ).fetchall()
                opponents = [_party_from_library(row, role="defendants") for row in rows]
            except Exception:
                opponents = []
            profiles = conn.execute("""SELECT name,document_type,document_number,practice_number,law_firm,mobile
                                       FROM automated_filing_agent_profiles ORDER BY name""").fetchall()
            agents = [dict(row) for row in profiles]
            profile_names = {_identity_key(agent["name"]) for agent in agents}
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='suohan_lawyers'").fetchone():
                phones = {}
                for row in conn.execute("SELECT name,phone FROM suohan_lawyers ORDER BY name"):
                    name = _norm(row["name"])
                    if name and _identity_key(name) not in profile_names:
                        phones.setdefault(name, set()).add(_norm(row["phone"]))
                for name, values in phones.items():
                    values.discard("")
                    agents.append({"name": name, "mobile": values.pop() if len(values) == 1 else "",
                                   "document_type": "居民身份证", "document_number": "", "practice_number": "", "law_firm": ""})
            agents.sort(key=lambda agent: agent["name"])
            # A previously reviewed filing task is also a lawyer-confirmed
            # source.  It fills gaps in the shared recipient menu without
            # inventing an ID or practice certificate number.
            task_agents: dict[str, dict[str, Any]] = {}
            try:
                for row in conn.execute("SELECT facts_json FROM automated_filing_jobs WHERE confirmed_at<>'' ORDER BY datetime(updated_at) DESC,id DESC LIMIT 100").fetchall():
                    saved_facts = _loads(row["facts_json"], {})
                    saved_agents = saved_facts.get("agents") if isinstance(saved_facts.get("agents"), list) else [saved_facts.get("agent")]
                    for agent in _dedupe_agents(saved_agents):
                        task_agents.setdefault(_norm(agent["name"]), agent)
            except Exception:
                task_agents = {}
            for agent in agents:
                saved = task_agents.get(agent["name"], {})
                if _identity_conflict(agent, saved) or not any(
                        agent.get(key) and _identity_key(agent[key]) == _identity_key(saved.get(key))
                        for key in ("practice_number", "document_number")):
                    continue
                for source, target in (("document_type", "document_type"), ("document_number", "document_number"),
                                       ("practice_number", "practice_number"), ("law_firm", "law_firm"), ("mobile", "mobile")):
                    if not agent.get(target) and _norm(saved.get(source)):
                        agent[target] = _norm(saved[source])
            deliveries = [{"mobile": _norm(row["mobile"]), "address": _norm(row["address"])} for row in conn.execute(
                "SELECT mobile,address FROM automated_filing_service_contacts ORDER BY datetime(updated_at) DESC,mobile LIMIT 50"
            ).fetchall()]
            execution_default_service_contact = _execution_default_service_contact(conn)
            legal_rep_phone_rows = phone_presets(conn)
            legal_rep_phones = [_norm(row["mobile"]) for row in legal_rep_phone_rows]
            default_legal_rep_phone = next((_norm(row["mobile"]) for row in legal_rep_phone_rows if row["note"] == "默认"), "")
        _filing_phones({"applicants": clients, "agents": agents})
        return {"clients": clients, "opponents": opponents, "agents": agents,
                "service_contacts": deliveries, "legal_rep_phones": legal_rep_phones,
                "execution_default_service_contact": execution_default_service_contact,
                "default_service_contact": execution_default_service_contact,
                "default_legal_rep_phone": default_legal_rep_phone}

    @app.post("/api/automated-filing/reference-data/parties/{library}")
    async def save_party_to_library(library: str, request: Request):
        if library not in {"clients", "opponents"}:
            raise HTTPException(status_code=422, detail="未知的信息库")
        party = await request.json()
        name = _norm(party.get("name"))
        if not name:
            raise HTTPException(status_code=422, detail="请先填写名称或姓名")
        legal_entity = _norm(party.get("identity_type")) == "legal_entity"
        rep = party.get("legal_representative") if isinstance(party.get("legal_representative"), dict) else {}
        mobile = _norm(party.get("mobile"))
        stamp = _now()
        with get_db() as conn:
            if library == "clients":
                row = conn.execute("SELECT id FROM case_manager_clients WHERE name=?", (name,)).fetchone()
                values = ("单位" if legal_entity else "个人", _norm(party.get("document_number")), _norm(party.get("address")), _norm(rep.get("name")), _norm(rep.get("title")), mobile, stamp)
                if row:
                    conn.execute("""UPDATE case_manager_clients SET client_type=?,document_type=?,nationality=?,gender=?,identity_code=?,address=?,legal_representative=?,legal_representative_title=?,legal_representative_document_type=?,legal_representative_document_number=?,legal_representative_mobile=?,phone=?,filing_profile_json=?,updated_at=? WHERE id=?""", ("单位" if legal_entity else "个人", _norm(party.get("document_type")), _norm(party.get("nationality")) or "中国", _norm(party.get("gender")), _norm(party.get("document_number")), _norm(party.get("address")), _norm(rep.get("name")), _norm(rep.get("title")), _norm(rep.get("document_type")), _norm(rep.get("document_number")), _norm(rep.get("mobile")), mobile, _json(party), stamp, row["id"]))
                else:
                    conn.execute("""INSERT INTO case_manager_clients(client_type,name,document_type,nationality,gender,identity_code,address,legal_representative,legal_representative_title,legal_representative_document_type,legal_representative_document_number,legal_representative_mobile,phone,contacts_json,filing_profile_json,created_at,updated_at)
                                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'[]',?,?,?)""", ("单位" if legal_entity else "个人", name, _norm(party.get("document_type")), _norm(party.get("nationality")) or "中国", _norm(party.get("gender")), _norm(party.get("document_number")), _norm(party.get("address")), _norm(rep.get("name")), _norm(rep.get("title")), _norm(rep.get("document_type")), _norm(rep.get("document_number")), _norm(rep.get("mobile")), mobile, _json(party), stamp, stamp))
            else:
                row = conn.execute("SELECT id FROM case_manager_opponents WHERE name=?", (name,)).fetchone()
                values = ("单位" if legal_entity else "个人", _norm(party.get("document_number")), _norm(party.get("address")), _norm(rep.get("name")), mobile, stamp)
                if row:
                    conn.execute("UPDATE case_manager_opponents SET opponent_type=?,document_type=?,nationality=?,gender=?,identity_code=?,address=?,legal_representative=?,legal_representative_document_type=?,legal_representative_document_number=?,legal_representative_mobile=?,phone=?,filing_profile_json=?,updated_at=? WHERE id=?", ("单位" if legal_entity else "个人", _norm(party.get("document_type")), _norm(party.get("nationality")) or "中国", _norm(party.get("gender")), _norm(party.get("document_number")), _norm(party.get("address")), _norm(rep.get("name")), _norm(rep.get("document_type")), _norm(rep.get("document_number")), _norm(rep.get("mobile")), mobile, _json(party), stamp, row["id"]))
                else:
                    conn.execute("""INSERT INTO case_manager_opponents(opponent_type,name,document_type,nationality,gender,identity_code,address,legal_representative,legal_representative_document_type,legal_representative_document_number,legal_representative_mobile,phone,contacts_json,filing_profile_json,created_at,updated_at)
                                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'[]',?,?,?)""", ("单位" if legal_entity else "个人", name, _norm(party.get("document_type")), _norm(party.get("nationality")) or "中国", _norm(party.get("gender")), _norm(party.get("document_number")), _norm(party.get("address")), _norm(rep.get("name")), _norm(rep.get("document_type")), _norm(rep.get("document_number")), _norm(rep.get("mobile")), mobile, _json(party), stamp, stamp))
            conn.commit()
        return {"ok": True, "library": library, "name": name}

    @app.post("/api/automated-filing/reference-data/service-contacts")
    async def save_service_contact(request: Request):
        body = await request.json()
        mobile, address = _norm(body.get("mobile")), _norm(body.get("address"))
        if not mobile or not address:
            raise HTTPException(status_code=422, detail="请填写送达手机号码和送达地址后再保存")
        with get_db() as conn:
            conn.execute("INSERT OR REPLACE INTO automated_filing_service_contacts(mobile,address,updated_at) VALUES(?,?,?)", (mobile, address, _now()))
            conn.commit()
        return {"ok": True}

    @app.post("/api/automated-filing/reference-data/legal-rep-phones")
    async def save_legal_rep_phone(request: Request):
        """Save an additional preset phone for legal representatives."""
        body = await request.json()
        mobile, note = _norm(body.get("mobile")), _norm(body.get("note"))
        if not mobile:
            raise HTTPException(status_code=422, detail="请填写联系电话后再保存")
        with get_db() as conn:
            existing = conn.execute("SELECT note FROM automated_filing_legal_rep_phones WHERE mobile=?", (mobile,)).fetchone()
            if note == "默认":
                conn.execute("UPDATE automated_filing_legal_rep_phones SET note='' WHERE note='默认'")
            elif not note and existing:
                note = _norm(existing["note"])
            conn.execute("INSERT OR REPLACE INTO automated_filing_legal_rep_phones(mobile,note,updated_at) VALUES(?,?,?)",
                         (mobile, note or "", _now()))
            conn.commit()
        return {"ok": True, "mobile": mobile}

    @app.post("/api/automated-filing/folder/select")
    def select_folder():
        if not has_picker():
            raise HTTPException(status_code=501, detail="当前系统不支持文件夹选择器")
        result = run_desktop(["osascript", "-e", 'POSIX path of (choose folder with prompt "选择“网上立案”文件夹")'],
                                text=True, capture_output=True, timeout=120)
        if result.returncode != 0:
            if "-128" in result.stderr:
                return {"ok": False, "cancelled": True}
            raise HTTPException(status_code=500, detail=result.stderr.strip() or "选择文件夹失败")
        path = Path(result.stdout.strip().rstrip("/")).resolve()
        return {"ok": True, "folder_path": str(path), "folder_name": path.name,
                "name_matches": path.name == "网上立案"}

    @app.post("/api/automated-filing/folders")
    async def list_folders(request: Request):
        body = await request.json()
        root = Path(_norm(body.get("folder_path"))).expanduser().resolve()
        if not root.is_dir():
            raise HTTPException(status_code=422, detail="案件文件夹不可读取")
        items = []
        for path in root.rglob("*"):
            if not any(part.startswith(".") for part in path.relative_to(root).parts) and path.is_dir() and root in path.resolve().parents:
                items.append({"path": str(path.resolve()), "name": str(path.relative_to(root))})
                if len(items) > 2000:
                    raise HTTPException(status_code=422, detail="子文件夹超过 2000 个，请先整理案件文件夹后重试")
        items.sort(key=lambda item: item["name"].lower())
        return {"items": items}

    @app.get("/api/automated-filing/lawyer-certificates")
    def list_lawyer_certificates():
        with get_db() as conn:
            rows = conn.execute("SELECT id,agent_name,file_path,file_name,updated_at FROM automated_filing_lawyer_certificates ORDER BY agent_name,file_name").fetchall()
        return {"items": [dict(row) for row in rows]}

    @app.post("/api/automated-filing/lawyer-certificates/select")
    async def select_lawyer_certificate():
        # 保留旧地址，避免旧页面再触发 macOS 原生输入框。
        raise HTTPException(status_code=410, detail="请使用页面内的上传控件添加律师执业证")

    @app.post("/api/automated-filing/lawyer-certificates")
    async def upload_lawyer_certificate(agent_name: str = Form(...), file: UploadFile = File(...)):
        agent_name = _norm(agent_name)
        filename = Path(file.filename or "").name
        suffix = Path(filename).suffix.lower()
        if not agent_name:
            raise HTTPException(status_code=422, detail="请先选择对应代理人")
        if not filename or suffix not in {".pdf", ".jpg", ".jpeg", ".png"}:
            raise HTTPException(status_code=422, detail="请上传 PDF、JPG 或 PNG 格式的律师执业证扫描件")
        storage = Path(os.environ.get('LEGAL_KB_RUNTIME_DIR', str(Path(__file__).resolve().parent.parent))) / "uploads" / "filing_lawyer_certificates"
        storage.mkdir(parents=True, exist_ok=True)
        path = storage / f"{dt.datetime.now().strftime('%Y%m%d%H%M%S%f')}_{filename}"
        try:
            with path.open("wb") as target:
                shutil.copyfileobj(file.file, target)
        finally:
            await file.close()
        with get_db() as conn:
            conn.execute("INSERT OR REPLACE INTO automated_filing_lawyer_certificates(agent_name,file_path,file_name,updated_at) VALUES(?,?,?,?)", (agent_name, str(path), path.name, _now()))
            conn.commit()
        return {"ok": True, "item": {"agent_name": agent_name, "file_path": str(path), "file_name": path.name}}

    @app.get("/api/automated-filing/lawyer-certificates/{certificate_id}/file")
    def view_lawyer_certificate(certificate_id: int):
        with get_db() as conn:
            row = conn.execute("SELECT file_path,file_name FROM automated_filing_lawyer_certificates WHERE id=?", (certificate_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="未找到该律师执业证")
        path = Path(row["file_path"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="该律师执业证原件已不存在")
        return FileResponse(path, filename=row["file_name"], content_disposition_type="inline")

    @app.delete("/api/automated-filing/lawyer-certificates/{certificate_id}")
    def delete_lawyer_certificate(certificate_id: int):
        with get_db() as conn:
            row = conn.execute("SELECT file_path FROM automated_filing_lawyer_certificates WHERE id=?", (certificate_id,)).fetchone()
            conn.execute("DELETE FROM automated_filing_lawyer_certificates WHERE id=?", (certificate_id,))
            conn.commit()
        if row:
            path = Path(row["file_path"])
            storage = (Path(os.environ.get('LEGAL_KB_RUNTIME_DIR', str(Path(__file__).resolve().parent.parent))) / "uploads" / "filing_lawyer_certificates").resolve()
            try:
                if storage in path.resolve().parents:
                    path.unlink(missing_ok=True)
            except OSError:
                pass
        return {"ok": True}

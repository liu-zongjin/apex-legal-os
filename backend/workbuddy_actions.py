"""Add-only Stella operations behind the scoped WorkBuddy transport."""

from __future__ import annotations

import base64
import binascii
from collections import Counter
from datetime import datetime
from io import BytesIO
from pathlib import Path
import re
import sqlite3
from typing import List, Literal, Optional
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError, conint, constr

from .case_automation import case_folder_lock, safe_filename, store_case_file
from .case_contacts import CONTACT_EMAIL_RE, CONTACT_PHONE_RE, split_contact_text_fallback
from .case_manager_queries import case_status_where
from .case_manager_values import now_iso, to_iso
from .workbuddy_articles import NewArticle, create_article
from .workbuddy_data import CASE_LINK, FILE_LINK
from .workbuddy_stdio import CLIENT_CHOICE


MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_ENCODED = 4 * ((MAX_FILE_BYTES + 2) // 3)
TEXT_TYPES = {".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv"}
FILE_TYPES = {
    **TEXT_TYPES, ".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
CaseId = conint(strict=True, ge=1, le=9223372036854775807)
Title = constr(strict=True, strip_whitespace=True, min_length=1, max_length=200)
Notes = constr(strict=True, max_length=10000)


class CaseNumber(BaseModel, extra="forbid", str_strip_whitespace=True):
    case_no: constr(strict=True, max_length=120) = ""
    court: constr(strict=True, max_length=200) = ""
    number_type: constr(strict=True, max_length=100) = ""
    handler_contact: constr(strict=True, max_length=500) = ""


class CaseParty(BaseModel, extra="forbid", str_strip_whitespace=True):
    name: Title
    party_group: Literal["client", "other"]
    role: constr(strict=True, max_length=100) = ""
    party_type: Literal["单位", "个人", "境外主体", "其他"] = "其他"
    document_type: constr(strict=True, max_length=100) = ""
    identity_code: constr(strict=True, max_length=120) = ""
    address: constr(strict=True, max_length=500) = ""
    legal_representative: constr(strict=True, max_length=200) = ""
    contact_person: constr(strict=True, max_length=200) = ""
    phone: constr(strict=True, max_length=100) = ""


class CaseContact(BaseModel, extra="forbid", str_strip_whitespace=True):
    category: Literal["client", "opponent", "litigation", "enforcement", "retrial", "investigation"]
    role_type: Literal["联系人", "承办人"] = "联系人"
    name: constr(strict=True, max_length=200) = ""
    phone: constr(strict=True, max_length=100) = ""
    department: constr(strict=True, max_length=200) = ""
    organization: constr(strict=True, max_length=200) = ""
    email: constr(strict=True, max_length=320) = ""
    notes: constr(strict=True, max_length=1000) = ""


class CaseClaim(BaseModel, extra="forbid", str_strip_whitespace=True):
    claim_text: constr(strict=True, min_length=1, max_length=10000)
    claim_code: constr(strict=True, max_length=100) = ""
    amount_text: constr(strict=True, max_length=500) = ""
    currency: constr(strict=True, max_length=30) = ""
    calculation_basis: Notes = ""
    legal_basis: Notes = ""
    notes: Notes = ""


class NewCase(BaseModel, extra="forbid", str_strip_whitespace=True):
    title: Title
    case_type: constr(strict=True, max_length=100) = ""
    current_stage: constr(strict=True, max_length=100) = ""
    case_no: constr(strict=True, max_length=120) = ""
    court: constr(strict=True, max_length=200) = ""
    court_contact: constr(strict=True, max_length=1000) = ""
    party_contact: constr(strict=True, max_length=1000) = ""
    client_selection: Optional[Literal["specified", "unassigned"]] = None
    case_numbers: List[CaseNumber] = Field(default_factory=list, max_length=100)
    parties: List[CaseParty] = Field(default_factory=list, max_length=100)
    contacts: List[CaseContact] = Field(default_factory=list, max_length=100)
    claims: List[CaseClaim] = Field(default_factory=list, max_length=100)
    memo: Notes = ""


class NewTodo(BaseModel, extra="forbid"):
    title: Title
    case_id: Optional[CaseId] = None
    remind_at: Optional[constr(strict=True, min_length=1, max_length=16)] = None
    notes: Notes = ""


class NewMaterial(BaseModel, extra="forbid"):
    case_id: CaseId
    filename: constr(strict=True, min_length=1, max_length=180)
    content: Optional[constr(strict=True)] = None
    content_base64: Optional[constr(strict=True)] = None


_INPUTS = {
    "stella_create_case": NewCase,
    "stella_create_article": NewArticle,
    "stella_create_todo": NewTodo,
    "stella_add_material": NewMaterial,
}


def _require_active(conn, case_id):
    clause, params = case_status_where("active")
    if not conn.execute(f"SELECT 1 FROM case_manager_cases WHERE id=? AND {clause}", [case_id, *params]).fetchone():
        raise HTTPException(409, "请指定一个在办案件。")


_SELECT_CLIENT = CLIENT_CHOICE + (
    "委托人的 party_group 填 client，其他人填 other。仅用户选择暂不指定时全部填 other 并传 client_selection=unassigned。"
)
_CASE_FIELDS = {"title": "案件名称", "case_type": "案由", "current_stage": "当前阶段", "memo": "备忘录",
                "court_contact": "法院联系方式", "party_contact": "当事人联系方式"}
_NUMBER_FIELDS = {"case_no": "案号", "court": "法院", "number_type": "案号性质", "handler_contact": "经办人联系方式"}
_CLAIM_FIELDS = {"claim_text": "诉讼请求", "claim_code": "请求编号", "amount_text": "请求金额", "currency": "币种",
                 "calculation_basis": "计算依据", "legal_basis": "法律依据", "notes": "请求备注"}
_PROFILE_FIELDS = {"document_type": "证件类型", "address": "地址", "legal_representative": "法定代表人",
                   "contact_person": "联系人", "phone": "电话"}


# Same headings and field names as case-manager/contacts.js. A loose paragraph
# is interpreted as a single unnamed contact's notes by the ordinary editor.
_CONTACT_LABELS = {
    "litigation": "联调/诉讼/仲裁阶段", "enforcement": "执行及执异阶段",
    "retrial": "再审审查及再审阶段", "investigation": "调查取证及其他",
    "client": "委托方", "opponent": "对方及其他方当事人",
}
_CONTACT_BOUNDARY = re.compile(r"[\x00\ud800-\udfff]|【(?:联系人组|执行执异阶段|执行异议阶段|" + "|".join(_CONTACT_LABELS.values()) + r")】")
_CONTACT_COLUMNS = {"name": "姓名", "department": "部门职务", "organization": "单位",
                    "phone": "电话", "email": "邮箱", "notes": "备注"}
_CONTACT_ERROR = ("请按原材料逐人填写 contacts，每条单列 category、name、phone、organization、department、email。"
                  "委托方填 client，其他当事人填 opponent，法院按阶段填写。不要将多人或联系方式拼在备注里。")


def _party_category(party):
    return "client" if party.party_group == "client" else "opponent"


def _legacy_contacts(item):
    """Older launchers sent e.g. 原告：姓名 电话；被告：姓名 电话."""
    for field in ("party_contact", "court_contact"):
        for text in re.split(r"[；;\n]+", getattr(item, field)):
            text = text.strip()
            if not text:
                continue
            label, sep, value = text.replace(":", "：", 1).partition("：")
            party = None
            if field == "party_contact":
                matches = [p for p in item.parties if sep and label.strip() in (p.name, p.role)]
                if len(matches) == 1:
                    party = matches[0]
                    category = _party_category(party)
                elif sep and label.strip() in ("委托方", "我方", "对方", "对方当事人"):
                    category = "client" if label.strip() in ("委托方", "我方") else "opponent"
                else:
                    raise HTTPException(422, _CONTACT_ERROR)
                text = value.strip()
            else:
                category = "investigation"  # 调查取证及其他，未明确审级
            parsed = split_contact_text_fallback(text)
            if parsed["notes"] or not parsed["name"] or "、" in parsed["phone"]:
                raise HTTPException(422, _CONTACT_ERROR)
            if party and party.party_type == "单位" and not parsed["organization"]:
                parsed["organization"] = party.name
            try:
                yield CaseContact(category=category, **parsed)
            except ValidationError:
                raise HTTPException(422, _CONTACT_ERROR) from None


def _case_contacts(item):
    if item.contacts and (item.party_contact or item.court_contact):
        raise HTTPException(422, "contacts 与旧版 party_contact、court_contact 不能同时填写。" + _CONTACT_ERROR)
    if re.search(r"(?:原告|被告|委托方|对方|联系人|联系电话|联系方式)[一二三四五六七八九十0-9]*[：:】]", item.memo) and CONTACT_PHONE_RE.search(item.memo):
        raise HTTPException(422, _CONTACT_ERROR)
    rows = list(item.contacts or _legacy_contacts(item))
    for party in item.parties:
        if not (party.contact_person or party.phone):
            continue
        name = party.contact_person or (party.name if party.party_type == "个人" else "")
        category = _party_category(party)
        if any(row.category == category and (not name or row.name == name)
               and (not party.phone or row.phone == party.phone)
               and (not row.organization or party.party_type != "单位" or row.organization == party.name)
               for row in rows):
            continue
        rows.append(CaseContact(category=category, name=name, phone=party.phone,
                                organization=party.name if party.party_type == "单位" else ""))

    groups = {key: [] for key in _CONTACT_LABELS}
    for index, row in enumerate(rows):
        values = row.model_dump(exclude={"category", "role_type"})
        if not (row.name or row.phone or row.email or row.organization):
            raise HTTPException(422, _CONTACT_ERROR)
        if any(_CONTACT_BOUNDARY.search(v) or len(v.splitlines()) > 1 for v in values.values()):
            raise HTTPException(422, _CONTACT_ERROR)
        if (CONTACT_PHONE_RE.search(row.notes) or CONTACT_EMAIL_RE.search(row.notes)
                or CONTACT_PHONE_RE.search(row.name) or len(CONTACT_PHONE_RE.findall(row.phone)) > 1):
            raise HTTPException(422, _CONTACT_ERROR)
        if row.category in ("client", "opponent"):
            for party in item.parties:
                if party.name in (row.organization, row.name) and row.category != _party_category(party):
                    raise HTTPException(422, "联系人分类与当事人的委托关系冲突。" + _CONTACT_ERROR)
        lines = ["【联系人组】", f"组ID：contact_{uuid4().hex}", f"身份：{row.role_type}"]
        lines.extend(f"{label}：{values[key]}" for key, label in _CONTACT_COLUMNS.items()
                     if values[key] or key not in ("department", "organization"))
        lines.append(f"排序：{index}")
        groups[row.category].append("\n".join(lines))

    def serialize(keys):
        return "\n\n".join(f"【{_CONTACT_LABELS[key]}】\n" + "\n\n".join(groups[key])
                             for key in keys if groups[key])

    party_keys = ("client", "opponent")
    return {"party_contact": serialize(party_keys),
            "court_contact": serialize(k for k in groups if k not in party_keys)}


def _case_rows(item):
    from .case_intake import _split_case_numbers

    if not item.parties and re.search(
            r"(?:【\s*|(?:^|[\s；;，,])\**)(?:原告|被告|第三人|申请人|被申请人|委托人|当事人)[一二三四五六七八九十\d]*\s*(?:】|[：:])",
            item.memo):
        raise HTTPException(422, "请把备忘录中的当事人逐项填入 parties。" + _SELECT_CLIENT)
    if not item.claims and re.search(r"(?:诉讼请求|仲裁请求|请求事项|反诉请求)\s*(?:】|[：:])", item.memo):
        raise HTTPException(422, "请将备忘录中的请求逐项填入 claims，每条保留 claim_text 原文。")
    has_client = any(p.party_group == "client" for p in item.parties)
    if ((item.parties and not has_client and item.client_selection != "unassigned")
            or (item.client_selection == "specified" and not has_client)
            or (item.client_selection == "unassigned" and has_client)):
        raise HTTPException(422, _SELECT_CLIENT)
    if len({p.name for p in item.parties}) != len(item.parties):
        raise HTTPException(422, "当事人存在重名，请先核实身份和委托关系。")
    for party in item.parties:
        if party.legal_representative and "party_type" not in party.model_fields_set:
            party.party_type = "单位"
        if party.legal_representative and party.party_type != "单位":
            raise HTTPException(422, "请核对当事人类别与法定代表人。")
    if item.case_numbers and (item.case_no or item.court):
        raise HTTPException(422, "多案号请逐项填写 case_numbers，不要再传顶层案号或法院。")
    numbers = [row.model_dump() for row in item.case_numbers]
    if item.case_no or item.court:
        numbers = [CaseNumber(case_no=item.case_no, court=item.court).model_dump()]
    for row in numbers:
        if not (row["case_no"] or row["court"]) or len(_split_case_numbers(row["case_no"])) > 1:
            raise HTTPException(422, "请按案号逐项填写 case_numbers，每行一个案号和对应法院，暂无案号可只填法院。")
    if len({(r["number_type"], r["case_no"], r["court"]) for r in numbers}) != len(numbers):
        raise HTTPException(422, "案号条目重复，请核对后提交。")
    parties = [row.model_dump() for row in item.parties]
    claims = [row.model_dump() for row in item.claims]
    for claim in claims:
        if re.fullmatch(r"[第（(【\s]*[0-9０-９一二三四五六七八九十百]+[项）)】、.,．。\s]*", claim["claim_text"]):
            raise HTTPException(422, "请将序号放入 claim_code，claim_text 必须填写请求正文。")
    for row in numbers + parties + claims:
        for key, value in row.items():
            if re.search(r"[\x00\ud800-\udfff]", value):
                raise HTTPException(422, "请检查当事人、案号或诉讼请求中的无效字符。")
            if key not in ("claim_text", "notes", "legal_basis", "calculation_basis") and len(value.splitlines()) > 1:
                raise HTTPException(422, "当事人、案号及金额等字段请逐项填写为单行文字。")
    return numbers, parties, claims


def _verified_fields(saved, actual, expected, labels):
    if actual is None or any(actual[key] != value for key, value in expected.items()):
        raise HTTPException(409, "建案字段写入核对未通过，本次新增已撤销。")
    saved.update(label for key, label in labels.items() if actual[key])


def _create_case(item, services):
    numbers, parties, claims = _case_rows(item)
    basic = {key: getattr(item, key) for key in _CASE_FIELDS}
    basic.update(_case_contacts(item))
    saved = Counter()

    def finish(conn, case_id, add_party):
        # The native service owns BEGIN IMMEDIATE, case numbering, audit and commit.
        # A read-back failure must roll back every new row, including new profiles.
        row = conn.execute("SELECT * FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()
        _verified_fields(saved, row, basic, _CASE_FIELDS)
        for key in ("court_contact", "party_contact"):
            if basic[key]:
                saved[_CASE_FIELDS[key]] = row[key].count("【联系人组】")
        for index, number in enumerate(numbers):
            row = conn.execute("SELECT * FROM case_manager_case_numbers WHERE case_id=? AND sort_order=?",
                               (case_id, index)).fetchone()
            _verified_fields(saved, row, number, _NUMBER_FIELDS)
        for index, party in enumerate(parties):
            archive_id, reused = add_party(conn, case_id, party, index)
            client = party["party_group"] == "client"
            expected = {"name": party["name"], "role": party["role"], "party_group": party["party_group"],
                        "credit_code": party["identity_code"], "client_id" if client else "opponent_id": archive_id}
            row = conn.execute("SELECT * FROM case_manager_parties WHERE case_id=? AND sort_order=?",
                               (case_id, index)).fetchone()
            _verified_fields(saved, row, expected, {"name": "委托人" if client else "其他当事人",
                                                     "role": "诉讼地位", "credit_code": "证件号码"})
            if reused:
                saved["沿用已有档案"] += 1
                continue
            table = "case_manager_clients" if client else "case_manager_opponents"
            profile = conn.execute(f"SELECT * FROM {table} WHERE id=?", (archive_id,)).fetchone()
            expected = {key: party[key] for key in ("name", "identity_code", *_PROFILE_FIELDS)}
            expected["client_type" if client else "opponent_type"] = party["party_type"]
            _verified_fields(saved, profile, expected, _PROFILE_FIELDS)
        stamp = now_iso()
        for index, claim in enumerate(claims):
            cursor = conn.execute(
                """INSERT INTO case_manager_claims
                   (case_id,claim_mode,claim_text,claim_code,amount_text,currency,calculation_basis,legal_basis,
                    notes,sort_order,created_at,updated_at) VALUES (?,'add',?,?,?,?,?,?,?,?,?,?)""",
                (case_id, *(claim[key] for key in _CLAIM_FIELDS), index, stamp, stamp),
            )
            row = conn.execute("SELECT * FROM case_manager_claims WHERE id=? AND case_id=?",
                               (cursor.lastrowid, case_id)).fetchone()
            _verified_fields(saved, row, claim, _CLAIM_FIELDS)

    case_id = services["save_case_record"]({
        **basic, "case_numbers": numbers, "require_new_case": True, "stage_selection_explicit": True,
    }, on_new_case=finish)
    return {"id": case_id, "title": item.title, "open_in_stella": CASE_LINK.format(case_id=case_id),
            "saved_fields": dict(saved)}


def _create_todo(item, get_db, services):
    if item.remind_at:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}( [0-9]{2}:[0-9]{2})?", item.remind_at):
            raise HTTPException(422, "提醒时间请使用本机时间 YYYY-MM-DD 或 YYYY-MM-DD HH:MM。")
        try:
            datetime.fromisoformat(item.remind_at)
        except ValueError:
            raise HTTPException(422, "提醒日期或时间无效。") from None
    when = to_iso(item.remind_at)
    with get_db() as conn:
        # The ordinary editor may merge by natural key, including reopening a
        # completed todo. Serialize discovery and insert to prevent this here.
        conn.execute("BEGIN IMMEDIATE")
        if item.case_id:
            _require_active(conn, item.case_id)
        if conn.execute(
            """SELECT 1 FROM case_manager_todos WHERE case_id IS ?
               AND TRIM(COALESCE(NULLIF(todo_title,''),title))=?
               AND (COALESCE(remind_at,'')=? OR datetime(remind_at)=datetime(?)) LIMIT 1""",
            (item.case_id, item.title, when, when),
        ).fetchone():
            raise HTTPException(409, "该时间已有同名待办，未重复创建。")
        todo_id = services["save_imported_todo"](conn, {
            "case_id": item.case_id, "todo_title": item.title, "remind_at": when, "notes": item.notes,
        })
        conn.commit()
    return {"id": todo_id, "title": item.title, "open_in_stella": "/case-manager?tab=todos",
            **({"case_id": item.case_id} if item.case_id else {})}


def _matches_type(payload, suffix):
    if suffix in TEXT_TYPES:
        try:
            return b"\0" not in payload and bool(payload.decode("utf-8-sig").strip())
        except UnicodeDecodeError:
            return False
    if suffix == ".doc":
        from .task_legacy_doc import is_doc
        return is_doc(payload)
    if suffix in (".docx", ".xlsx"):
        document = "word/document.xml" if suffix == ".docx" else "xl/workbook.xml"
        try:
            with ZipFile(BytesIO(payload)) as archive:
                names = archive.namelist()
                return (document in names and "[Content_Types].xml" in names
                        and not any(name.lower().endswith("vbaproject.bin") for name in names))
        except (BadZipFile, ValueError):
            return False
    if suffix == ".pdf":
        return payload.startswith(b"%PDF-")
    if suffix == ".png":
        return payload.startswith(b"\x89PNG\r\n\x1a\n")
    return payload.startswith(b"\xff\xd8\xff")


def _material_bytes(item, suffix):
    if (item.content is None) == (item.content_base64 is None):
        raise HTTPException(422, "请提供 content 或 content_base64 中的一项。")
    if item.content is not None:
        if suffix not in TEXT_TYPES:
            raise HTTPException(422, "非文本材料请通过 content_base64 提交。")
        payload = item.content.encode("utf-8")
    else:
        if len(item.content_base64) > MAX_ENCODED:
            raise HTTPException(413, "单份材料不能超过 4 MiB。")
        try:
            payload = base64.b64decode(item.content_base64, validate=True)
        except (ValueError, binascii.Error):
            raise HTTPException(422, "材料的 Base64 编码无效。") from None
    if len(payload) > MAX_FILE_BYTES:
        raise HTTPException(413, "单份材料不能超过 4 MiB。")
    if not payload or not _matches_type(payload, suffix):
        raise HTTPException(422, "材料为空或与扩展名不符，文本须使用 UTF-8 编码。")
    return payload


def _add_material(item, get_db, services, agent):
    name = item.filename
    suffix = Path(name).suffix.lower()
    if (suffix not in FILE_TYPES or safe_filename(name) != name or len(name.encode()) > 240
            or re.search(r"[\u202a-\u202e\u2066-\u2069]", name)
            or re.match(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *\.", name)):
        raise HTTPException(422, "请提供受支持的单个文件名，不能包含路径或保留字符。")
    payload = _material_bytes(item, suffix)
    with services["case_status_lock"](), case_folder_lock:
        with get_db() as conn:
            _require_active(conn, item.case_id)
            row = conn.execute("SELECT real_path FROM case_manager_folder_bindings WHERE case_id=?",
                               (item.case_id,)).fetchone()
        # A missing original may otherwise trigger automatic folder relocation.
        if not row or not row[0] or not Path(row[0]).is_absolute() or not Path(row[0]).is_dir():
            raise HTTPException(409, "请先在 Stella 中核对并绑定可用的案件文件夹。")
        try:
            result = store_case_file(
                get_db, item.case_id, "download_material", name, payload, mime_type=FILE_TYPES[suffix],
                original_filename=name, source_type=agent.lower(),
            )
        except (HTTPException, OSError):
            raise HTTPException(409, "未能保存材料，请在 Stella 中核对文件夹绑定及写入权限。") from None
    return {"id": result["id"], "title": Path(result["relative_path"]).name, "case_id": item.case_id,
            "open_in_stella": FILE_LINK.format(case_id=item.case_id)}


def perform_action(name, arguments, *, get_db, case_services, save_article,
                   article_source=None, connector_index=False, agent="WorkBuddy") -> dict:
    """Run one authorized create operation. Only return new IDs and user-supplied labels."""
    if not isinstance(name, str) or name not in _INPUTS or not isinstance(arguments, dict):
        raise HTTPException(422, "无法识别新增操作。")
    try:
        item = _INPUTS[name](**arguments)
    except ValidationError as error:
        if name == "stella_create_article":
            loc = error.errors(include_input=False)[0]["loc"]
            if loc[:1] == ("toc",):
                raise HTTPException(422, "未收录。toc 应为最多300项的数组，每项含独立标题原文 text（最多180字）"
                                          "和层级 level（整数1至4）。沿用原编号修正。") from None
            if loc[:1] == ("claims",):
                which = f"第{loc[1] + 1}条" if len(loc) > 1 and isinstance(loc[1], int) else ""
                raise HTTPException(422, f"未收录。请检查 claims {which}的争点、结论和 evidence 数组，"
                                          "每条需连续原文引文 quote 至少8字，勿传审核字段。沿用原 request_id 修正。") from None
        if name == "stella_create_case" and any(e["loc"][:1] == ("contacts",) for e in error.errors()):
            raise HTTPException(422, _CONTACT_ERROR) from None
        if name == "stella_create_case" and any(e["loc"][-1:] in (("party_group",), ("client_selection",))
                                                for e in error.errors()):
            raise HTTPException(422, _SELECT_CLIENT) from None
        raise HTTPException(422, "请检查新增操作的必填项、参数类型和长度。") from None
    for key, value in arguments.items():
        if value is None or (isinstance(value, str) and re.search(r"[\x00\ud800-\udfff]", value)):
            raise HTTPException(422, "请检查空值或无效字符。")
        if key in ("title", "case_type", "current_stage", "case_no", "court") and len(value.splitlines()) > 1:
            raise HTTPException(422, "标题、案号、法院、案由和阶段须为单行文字。")
    if isinstance(item, NewCase):
        return _create_case(item, case_services)
    if isinstance(item, NewArticle):
        return create_article(item, save_article, article_source=article_source, connector_index=connector_index, agent=agent)
    if isinstance(item, NewTodo):
        return _create_todo(item, get_db, case_services)
    return _add_material(item, get_db, case_services, agent)

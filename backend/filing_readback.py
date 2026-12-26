"""Reconcile uncertain agent and material writes against the same court draft."""
from __future__ import annotations

import asyncio

import httpx
from fastapi import HTTPException

from .filing_materials import _material_version
from .filing_parties import PARTY_ROLE_CODES
from .filing_values import _identity_key, _norm


class _IncompleteAgentSnapshot(HTTPException):
    """Only missing portal data may settle on another read, never a contradiction."""


def _agent_principal_id(row: dict) -> str:
    ids = {_norm(row.get(key)) for key in ("bdlrid", "bdlrId", "bdlrID") if _norm(row.get(key))}
    if len(ids) > 1:
        raise HTTPException(409, "官网代理人的委托人编号不一致，请核对草稿")
    return next(iter(ids), "")


def _existing_agent_payload(payload: dict, row: dict) -> dict:
    """An empty relation is repairable. A different declared principal is not."""
    row_id = _norm(row.get("id"))
    if not row_id:
        raise _IncompleteAgentSnapshot(409, "官网代理人卡缺少编号，已保留原卡，未重复新增")
    principal = _agent_principal_id(row)
    names = {_identity_key(row.get(k)) for k in ("bdlrMc", "bdlrmc") if _norm(row.get(k))}
    role = _norm(row.get("ssdw"))
    if ((principal and principal != payload["bdlrid"])
            or (names and names != {_identity_key(payload["bdlrMc"])})
            or (role in PARTY_ROLE_CODES.values() and role != payload["ssdw"])):
        raise HTTPException(409, f"官网“{payload['xm']}”已关联其他委托人或诉讼地位。已保留原卡，请在官网代理人页核实被代理人")
    # Nationality dictionary IDs, account flags and optional profile fields
    # belong to the portal. Filling the relation must not blank them.
    update = dict(payload, id=row_id, sfsqr=_norm(row.get("sfsqr")), noDelete=True, edit=True)
    for key in ("gj", "cgj", "csrq", "nl", "xb", "cxb", "sjhm"):
        if not _norm(update.get(key)) and _norm(row.get(key)):
            update[key] = row[key]
    return update


_DRAFT_READ_DELAYS = (0, .3, .8, 1.6)


async def _agent_snapshots(read):
    """Read a bounded sequence, tolerating a partial party or card until it has an ID."""
    for index, delay in enumerate(_DRAFT_READ_DELAYS):
        if delay:
            await asyncio.sleep(delay)
        try:
            snapshot = await read()
        except _IncompleteAgentSnapshot:
            if index == len(_DRAFT_READ_DELAYS) - 1:
                raise
        else:
            yield snapshot


def _uncertain_draft_write(exc: HTTPException) -> bool:
    # The HTTP adapter wraps most non-2xx replies as 502. Explicit rejections
    # (including authentication failures) must still reach the operator.
    cause = exc.__cause__
    status = cause.response.status_code if isinstance(cause, httpx.HTTPStatusError) else exc.status_code
    return status in (408, 500, 502, 503, 504) or (
        status in (409, 422) and any(word in str(exc.detail) for word in ("已存在", "重复添加", "重复登记"))
    )


async def _write_agent_with_readback(api, payload: dict, read_match, fields_match, *, rejected) -> dict:
    """Reconcile a lost reply with the original draft before any further write.

    Both workflows supply a reader enforcing their own party/identity checks.
    A missing card never authorizes another POST. A uniquely identified card
    with a missing binding or blank profile field can be completed once by ID.
    """
    path = "/yzw-zxfw-lafw/api/v3/layy/dlr"
    for attempt in range(2):
        try:
            await api("PATCH" if payload.get("id") else "POST", path, payload)
        except HTTPException as exc:
            if not _uncertain_draft_write(exc):
                if not payload.get("id"):
                    await rejected()
                raise
        except (asyncio.TimeoutError, TimeoutError, httpx.TransportError):
            pass  # The server may already have applied the change. Read only.
        async for row in _agent_snapshots(read_match):
            if not row:
                continue
            if payload.get("id") and _norm(row.get("id")) != payload["id"]:
                raise HTTPException(409, "官网代理人卡编号已变化，已保留最新记录，请核对官网草稿")
            if _agent_principal_id(row) == payload["bdlrid"] and fields_match(row):
                return row
        if not row:
            raise HTTPException(502, "官网暂未返回代理人卡，已保留进度，未重复新增。继续写入时会先自动回读原草稿")
        incomplete = any(_norm(payload.get(k)) and not _norm(row.get(k))
                         for k in ("xm", "zjhm", "zyzh", "zyjg", "sjhm"))
        if _agent_principal_id(row) == payload["bdlrid"] and (attempt or not incomplete):
            # Preserve nonempty differences for the workflow's review UI.
            return row
        if not attempt:
            payload = _existing_agent_payload(payload, row)
    raise HTTPException(409, f"官网未保存“{payload['xm']}”与“{payload['bdlrMc']}”的关联。请在官网代理人页查看被代理人，原草稿已保留")


async def _register_material_with_readback(api, payload: dict, read_files, material: dict, version: dict) -> dict:
    """Register once. A lost reply requires the exact uploaded object, not just its filename."""
    from .execution_court import _material_reference

    acknowledged = False
    try:
        await api("POST", "/yzw-zxfw-lafw/api/v3/layy/ssclfj", payload)
        acknowledged = True
    except HTTPException as exc:
        if not _uncertain_draft_write(exc):
            raise
    except (asyncio.TimeoutError, TimeoutError, httpx.TransportError):
        pass  # Only a read of the same draft and slot may confirm the upload.
    name = payload["wjmc"]
    for delay in _DRAFT_READ_DELAYS:
        if delay:
            await asyncio.sleep(delay)
        files = await read_files()
        if not files:
            continue
        if len(files) > 1:
            raise HTTPException(409, f"官网同一栏位存在多份「{name}」，已保留原附件")
        file = files[0]
        remote = _norm(file.get("wjbh") or file.get("path"))
        if remote and remote != payload["wjbh"]:
            raise HTTPException(409, f"官网回读附件与本次上传不一致：{name}")
        if _material_reference(file) and (acknowledged or remote):
            if _material_version(material) != version:
                raise HTTPException(409, f"登记期间材料发生变化：{name}")
            return file
    raise HTTPException(409, f"官网尚未返回可核实的「{name}」，已保留上传记录，未重复上传")

"""Court delivery lists, recipient verification and acknowledgment tracking."""

from __future__ import annotations

import asyncio
import hashlib
import re
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List

import httpx
from fastapi import HTTPException

from .judicial_delivery_parsing import _court_delivery_params
from .judicial_documents import JudicialDocuments
from .judicial_inbox import _loads, _now
from .judicial_sms_parsing import _norm


async def _verify_court_phones(client, endpoint, params, phones):
    suffixes = list(dict.fromkeys(p[-4:] for p in phones[:3] if re.fullmatch(r'1\d{10}', p)))
    if not suffixes:
        raise HTTPException(status_code=400, detail='请先在司法短信设置中填写收件手机号')
    for index, suffix in enumerate(suffixes):
        if index:
            await asyncio.sleep(3)
        response = await client.post(endpoint, json={**params, 'jylx': 'sjhm', 'jyz': suffix})
        response.raise_for_status()
        result = response.json()
        if result.get('code') == 200:
            return
        message = _norm(result.get('msg') or result.get('message'))
        if any(s in message for s in ('频繁', '次数', '限制', '稍后', '锁定')) or not any(s in message for s in ('核验失败', '信息错误', '验证失败')):
            raise HTTPException(status_code=502, detail='法院核验服务暂不可用，请稍后重试')
    raise HTTPException(status_code=400, detail='所有预置收件手机号均未通过核验，请检查司法短信设置')


async def court_delivery_manifest(delivery: JudicialDocuments, url: str) -> List[Dict[str, str]]:
    """Resolve every file in a public court SMS delivery link without login."""
    params = _court_delivery_params(url)
    if not params:
        return []
    parsed = urllib.parse.urlparse(url)
    endpoint = urllib.parse.urlunparse((
        parsed.scheme,
        parsed.netloc,
        "/yzw/yzw-zxfw-sdfw/api/v1/sdfw/getWsListBySdbhNew",
        "",
        "",
        "",
    ))
    delivery.validate_url(endpoint)
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(45.0, connect=15.0),
            follow_redirects=False,
            headers={
                "User-Agent": "Mozilla/5.0 LegalKnowledgeBase/1.0",
                "Origin": f"{parsed.scheme}://{parsed.netloc}",
                "Referer": f"{parsed.scheme}://{parsed.netloc}/zxfw/",
            },
        ) as client:
            link_hash = hashlib.sha256(url.encode()).hexdigest()
            with delivery.get_db() as conn:
                verified = conn.execute("SELECT 1 FROM judicial_court_verified WHERE link_hash=?", (link_hash,)).fetchone()
                row = conn.execute("SELECT recipient_phones_json FROM case_manager_message_settings WHERE id=1").fetchone()
                phones = _loads(row[0] or '[]', []) if row else []
            if not verified:
                check_url = endpoint.replace('getWsListBySdbhNew', 'getSfhyKg')
                state = await client.post(check_url, json=params)
                state.raise_for_status()
                status = state.json()
                if status.get('code') != 200:
                    raise HTTPException(status_code=502, detail='法院身份核验状态读取失败')
                if status.get('data') is True or status.get('data') == 'true':
                    await _verify_court_phones(client, endpoint.replace('getWsListBySdbhNew', 'checkSdryxx'), params, phones)
                    with delivery.get_db() as conn:
                        conn.execute('INSERT OR IGNORE INTO judicial_court_verified(link_hash) VALUES (?)', (link_hash,))
                        conn.commit()
            response = await client.post(endpoint, json=params)
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict) and payload.get('code') == 200 and isinstance(payload.get('data'), list) and payload['data']:
                # The court's SMS page submits this after loading the list.
                # Record uncertainty before sending: a timeout may still have
                # changed the court's state.
                with delivery.get_db() as conn:
                    previous = conn.execute('SELECT status FROM judicial_court_receipts WHERE link_hash=?', (link_hash,)).fetchone()
                    if not previous or previous['status'] != 'confirmed':
                        conn.execute('INSERT OR REPLACE INTO judicial_court_receipts VALUES (?,?,?)', (link_hash, 'unconfirmed', _now()))
                        conn.commit()
                if not previous or previous['status'] != 'confirmed':
                    try:
                        receipt = await client.post(endpoint.replace('getWsListBySdbhNew', 'updateSdxxBySdzt'), json=params)
                        receipt.raise_for_status()
                        receipt_payload = receipt.json()
                        if isinstance(receipt_payload, dict) and receipt_payload.get('code') == 200:
                            with delivery.get_db() as conn:
                                conn.execute('INSERT OR REPLACE INTO judicial_court_receipts VALUES (?,?,?)', (link_hash, 'confirmed', _now()))
                                conn.commit()
                    except (httpx.HTTPError, ValueError):
                        pass
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="法院送达页文件清单读取失败") from exc
    if response.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"法院送达页文件清单读取失败（HTTP {response.status_code}）",
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="法院送达页未返回有效文件清单") from exc
    if not isinstance(payload, dict) or payload.get("code") != 200 or not isinstance(payload.get("data"), list):
        raise HTTPException(
            status_code=502,
            detail=(_norm(payload.get("msg") or payload.get("message")) if isinstance(payload, dict) else "") or "法院送达页未返回文件清单",
        )
    items: List[Dict[str, str]] = []
    seen: set[str] = set()
    for index, raw in enumerate(payload["data"][:100]):
        if not isinstance(raw, dict):
            continue
        file_url = _norm(raw.get("wjlj"))
        if not file_url:
            continue
        delivery.validate_url(file_url)
        extension = _norm(raw.get("c_wjgs")).lower().lstrip(".")
        stem = re.sub(r'[<>:"/\\|?*]', "_", _norm(raw.get("c_wsmc"))).strip(" ._")
        url_name = urllib.parse.unquote(Path(urllib.parse.urlparse(file_url).path).name)
        filename = f"{stem}.{extension}" if stem and extension else url_name or f"法院文书-{index + 1}"
        key = _norm(raw.get("c_wsbh")) or hashlib.sha256(
            urllib.parse.urlunsplit((*urllib.parse.urlsplit(file_url)[:3], "", "")).encode()
        ).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        items.append({"key": key, "url": file_url, "filename": filename})
    if not items:
        raise HTTPException(status_code=404, detail="法院送达链接中没有可下载文书")
    return items


async def process_court_delivery(
    delivery: JudicialDocuments,
    document: Dict[str, Any],
    case_id: int = 0,
    automatic: bool = False,
) -> Dict[str, Any]:
    """Download, validate, and stage/archive every item in one delivery link."""
    manifest = await court_delivery_manifest(delivery, document["source_url"])
    target_key = _norm(document.get("source_path")) if document.get("source_kind") == "delivery_item" else ""
    if target_key:
        manifest = [item for item in manifest if item["key"] == target_key]
        if not manifest:
            raise HTTPException(status_code=404, detail="法院送达链接中已找不到该文书")

    return await delivery.process_delivery_manifest(
        document, manifest, lambda item: delivery.fetch_url_document(item["url"]), case_id, automatic,
    )

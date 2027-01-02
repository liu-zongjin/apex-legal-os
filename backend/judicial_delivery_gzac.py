"""Guangzhou Arbitration Commission delivery lists and file transfers."""

from __future__ import annotations

import os
import re
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List

import httpx
from fastapi import HTTPException

from .judicial_delivery_parsing import GZAC_API_ORIGIN, _gzac_sms_ref_id, _gzac_sms_search_id
from .judicial_documents import MAX_DOCUMENT_MB, JudicialDocuments
from .judicial_inbox import _json, _loads
from .judicial_sms_parsing import _norm


def _gzac_document_params(document: Dict[str, Any]) -> Dict[str, str]:
    """Read the normalized GZAC credentials stored on a document task."""
    values = _loads(document.get("source_path"), {})
    if not isinstance(values, dict):
        return {}
    year = _norm(values.get("case_year"))
    case_no = _norm(values.get("case_no"))
    code = _norm(values.get("query_code")).lower()
    if not re.fullmatch(r"20\d{2}", year) or not re.fullmatch(r"\d{1,6}", case_no):
        return {}
    if not re.fullmatch(r"[a-z0-9]{4,6}", code):
        return {}
    return {"case_year": year, "case_no": case_no, "query_code": code}


def _gzac_delivery_item_key(document: Dict[str, Any]) -> str:
    values = _loads(document.get("source_path"), {})
    return _norm(values.get("key"))[:500] if isinstance(values, dict) else ""


async def gzac_delivery_manifest(
    delivery: JudicialDocuments,
    document: Dict[str, Any], client: httpx.AsyncClient
) -> List[Dict[str, str]]:
    """Verify one GZAC SMS lookup and return its official attachment list.

    The first request establishes the website session.  The second request
    must use that same session; it returns the temporary file codes which
    the public delivery page normally renders after a user presses 查询.
    """
    params = _gzac_document_params(document)
    if not params:
        raise HTTPException(status_code=400, detail="广州仲裁委短信缺少可用的案件年份、编号或查询码")
    lookup_url = f"{GZAC_API_ORIGIN}/mod-openinterface/caseInfo/getSecretaryInfo"
    materials_url = f"{GZAC_API_ORIGIN}/mod-case/mod/delivery/getSmsAndEmailUrlData"
    delivery.validate_url(lookup_url)
    delivery.validate_url(materials_url)
    try:
        lookup_response = await client.post(
            lookup_url,
            json={
                "collectNo": "",
                "caseYear": params["case_year"],
                "caseNo": params["case_no"],
                "code": params["query_code"],
            },
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="广州仲裁委查询服务暂时无法访问") from exc
    if lookup_response.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"广州仲裁委查询验证失败（HTTP {lookup_response.status_code}）",
        )
    try:
        lookup_payload = lookup_response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="广州仲裁委查询服务未返回有效数据") from exc
    lookup_data = lookup_payload.get("data") if isinstance(lookup_payload, dict) else None
    delivery_cid = _norm(lookup_data.get("deliveryCid")) if isinstance(lookup_data, dict) else ""
    if not delivery_cid:
        detail = _norm(lookup_payload.get("message")) if isinstance(lookup_payload, dict) else ""
        raise HTTPException(status_code=404, detail=detail or "未查询到可下载的广州仲裁委送达材料")

    # The portal's own page posts the SMS link's ``s`` value as ``cid``
    # (and ``mc`` as ``refId``); without that matching call the materials
    # endpoint refuses to return the attachment list.  Fall back to the
    # verified lookup id for SMS variants that lack the ``s`` parameter.
    search_id = _gzac_sms_search_id(_norm(document.get("source_url")))
    cid_candidates: List[str] = []
    for candidate in (search_id, delivery_cid):
        if candidate and candidate not in cid_candidates:
            cid_candidates.append(candidate)
    ref_id = _gzac_sms_ref_id(_norm(document.get("source_url")))
    cid_for_urls = ""
    materials_error = ""
    for cid in cid_candidates:
        request_data: Dict[str, str] = {"cid": cid}
        if ref_id:
            request_data["refId"] = ref_id
        try:
            materials_response = await client.post(materials_url, json=request_data)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="广州仲裁委送达材料清单读取失败") from exc
        if materials_response.status_code != 200:
            materials_error = f"广州仲裁委送达材料清单读取失败（HTTP {materials_response.status_code}）"
            continue
        try:
            materials_payload = materials_response.json()
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="广州仲裁委送达材料页未返回有效清单") from exc
        data = materials_payload.get("data") if isinstance(materials_payload, dict) else None
        result_file = data.get("resultFile") if isinstance(data, dict) else None
        raw_items = result_file.get("materialContent") if isinstance(result_file, dict) else None
        if isinstance(raw_items, str):
            raw_items = _loads(raw_items, [])
        if isinstance(raw_items, list) and raw_items:
            cid_for_urls = cid
            break
        materials_error = _norm(materials_payload.get("message")) or "广州仲裁委查询结果中没有可下载材料"
    if not cid_for_urls:
        raise HTTPException(status_code=404, detail=materials_error)
    delivery_id = cid_for_urls

    result: List[Dict[str, str]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_items[:100]):
        if not isinstance(raw, dict):
            continue
        # The portal passes the entry's file code (or, on current data
        # exports, its file name) as ``fileCode`` when downloading.
        file_code = _norm(
            raw.get("fileCode") or raw.get("storageCode") or _norm(raw.get("name"))
        )[:500]
        if not file_code or file_code in seen:
            continue
        seen.add(file_code)
        name = re.sub(r'[<>:"/\\|?*]', "_", _norm(raw.get("name"))).strip(" ._")
        filename = name or f"广州仲裁委文书-{index + 1}"
        download_query = {"fileCode": file_code, "deliveryId": delivery_id}
        preflight_query = dict(download_query)
        if ref_id:
            download_query["deliveryMainCid"] = ref_id
            preflight_query["deliveryMainCid"] = ref_id
        result.append({
            "key": file_code,
            "filename": filename,
            "url": f"{GZAC_API_ORIGIN}/mod-case/mod/manageFile/downloadDeliveryAttr?{urllib.parse.urlencode(download_query)}",
            "preflight_url": f"{GZAC_API_ORIGIN}/mod-case/mod/manageFile/downloadDeliveryAttrBefore?{urllib.parse.urlencode(preflight_query)}",
        })
    if not result:
        raise HTTPException(status_code=404, detail="广州仲裁委查询结果中没有可下载材料")
    return result


async def fetch_gzac_document(
    delivery: JudicialDocuments,
    client: httpx.AsyncClient, preflight_url: str, download_url: str
) -> tuple[bytes, str, str]:
    """Pass the portal's public download-limit check, then stream one file."""
    delivery.validate_url(preflight_url)
    try:
        preflight = await client.get(preflight_url)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="广州仲裁委文书下载校验失败") from exc
    if preflight.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"广州仲裁委文书下载校验失败（HTTP {preflight.status_code}）")
    try:
        allowed = preflight.json().get("data")
    except (ValueError, AttributeError) as exc:
        raise HTTPException(status_code=502, detail="广州仲裁委文书下载校验未返回有效结果") from exc
    if not allowed:
        raise HTTPException(status_code=429, detail="广州仲裁委提示该文书下载次数过多，请稍后重试")

    current = download_url
    for _ in range(6):
        delivery.validate_url(current)
        try:
            async with client.stream("GET", current) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise HTTPException(status_code=502, detail="广州仲裁委文书下载重定向不完整")
                    current = urllib.parse.urljoin(current, location)
                    continue
                if response.status_code >= 400:
                    raise HTTPException(status_code=502, detail=f"广州仲裁委文书下载失败（HTTP {response.status_code}）")
                declared = int(response.headers.get("content-length") or 0)
                if response.headers.get("content-encoding"):
                    declared = 0  # aiter_bytes reports decoded, not wire bytes.
                if declared > delivery.byte_limit():
                    raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
                delivery.progress.report(total_bytes=declared, received_bytes=0)
                chunks: List[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > delivery.byte_limit():
                        raise HTTPException(status_code=413, detail=f"文书超过 {MAX_DOCUMENT_MB}MB 限制")
                    chunks.append(chunk)
                    delivery.progress.report(received_bytes=total)
                disposition = response.headers.get("content-disposition") or ""
                match = re.search(r"filename\\*?=(?:UTF-8''|[\"']?)([^\"';]+)", disposition, re.I)
                filename = urllib.parse.unquote(match.group(1)) if match else Path(urllib.parse.urlparse(current).path).name
                return b"".join(chunks), filename or "广州仲裁委文书", response.headers.get("content-type") or ""
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="广州仲裁委文书下载失败") from exc
    raise HTTPException(status_code=502, detail="广州仲裁委文书下载重定向次数过多")


async def gzac_browser_materials(
    delivery: JudicialDocuments,
    document: Dict[str, Any], only_name: str = ""
) -> List[Dict[str, Any]]:
    """Load the GZAC delivery page in a browser and collect the attachments.

    The official page encrypts its lookup body (SM4 ``{"v": ...}``) and
    encrypts every query parameter, so a plain httpx call can neither
    request the material list nor download a file.  Driving the real page
    replicates the site's own flow: the SPA requests the list itself and
    each attachment download is triggered with the page's own handler.
    """
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    from playwright.async_api import async_playwright

    params = _gzac_document_params(document)
    if not params:
        raise HTTPException(status_code=400, detail="广州仲裁委短信缺少可用的案件年份、编号或查询码")
    source_url = _norm(document.get("source_url"))
    search_id = _gzac_sms_search_id(source_url)
    ref_id = _gzac_sms_ref_id(source_url)
    if not search_id:
        lookup_url = f"{GZAC_API_ORIGIN}/mod-openinterface/caseInfo/getSecretaryInfo"
        delivery.validate_url(lookup_url)
        lookup_json = {
            "collectNo": "",
            "caseYear": params["case_year"],
            "caseNo": params["case_no"],
            "code": params["query_code"],
        }
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(45.0, connect=15.0)
            ) as client:
                response = await client.post(lookup_url, json=lookup_json)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502, detail="广州仲裁委查询服务暂时无法访问"
            ) from exc
        payload = response.json() if response.status_code == 200 else {}
        data = payload.get("data") if isinstance(payload, dict) else None
        search_id = _norm(data.get("deliveryCid")) if isinstance(data, dict) else ""
        if not search_id:
            detail = _norm(payload.get("message")) if isinstance(payload, dict) else ""
            raise HTTPException(
                status_code=404,
                detail=detail or "未查询到可下载的广州仲裁委送达材料",
            )
    params_pairs = [("deliveryId", search_id)]
    if ref_id:
        params_pairs += [("src", "sms"), ("mc", ref_id)]
    page_url = (
        f"{GZAC_API_ORIGIN}/secretary/showEmailAndSms?"
        + urllib.parse.urlencode(params_pairs)
    )
    holder: Dict[str, Any] = {}

    async with async_playwright() as playwright:
        launch_options: Dict[str, Any] = {
            "args": ["--no-first-run", "--no-default-browser-check"],
        }
        from .windows_components import headless_options
        launch_options.update(headless_options())
        executable = delivery.browser_executable()
        if executable:
            launch_options["executable_path"] = executable
        try:
            browser = await playwright.chromium.launch(**launch_options)
        except Exception:
            launch_options.pop("executable_path", None)
            browser = await playwright.chromium.launch(**launch_options)
        try:
            context = await browser.new_context(accept_downloads=True)
            page = await context.new_page()

            async def on_response(response):
                url = response.url or ""
                if "getSmsAndEmailUrlData" in url and "data" not in holder:
                    try:
                        body_json = await response.json()
                    except Exception:
                        return
                    holder["data"] = (
                        body_json.get("data") if isinstance(body_json, dict) else None
                    )

            page.on("response", on_response)
            try:
                await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
            except PlaywrightTimeoutError:
                pass
            await page.wait_for_timeout(4000)
            payload = holder.get("data")
            if not isinstance(payload, dict):
                raise HTTPException(
                    status_code=404,
                    detail="未查询到可下载的广州仲裁委送达材料（页面会话未返回清单）",
                )
            result_file = payload.get("resultFile") or {}
            raw_items = result_file.get("materialContent")
            if isinstance(raw_items, str):
                raw_items = _loads(raw_items, [])
            result: List[Dict[str, Any]] = []
            for index, raw in enumerate(raw_items[:100] if isinstance(raw_items, list) else []):
                if not isinstance(raw, dict):
                    continue
                original_name = _norm(raw.get("name"))
                key = _norm(
                    raw.get("fileCode") or raw.get("storageCode") or original_name
                )[:500]
                if not key:
                    continue
                display_name = re.sub(
                    r'[<>:"/\\|?*]', "_", original_name
                ).strip(" ._") or f"广州仲裁委文书-{index + 1}"
                if only_name and original_name != only_name:
                    continue
                result.append(
                    {"key": key, "filename": display_name, "original_name": original_name}
                )
            if not result:
                raise HTTPException(
                    status_code=404, detail="广州仲裁委查询结果中没有可下载材料"
                )
            for item in result:
                original_name = item["original_name"]
                target = page.get_by_text(original_name or item["filename"], exact=True)
                try:
                    async with page.expect_download(timeout=60000) as download_info:
                        await target.wait_for(state="visible", timeout=20000)
                        await target.nth(0).click()
                    download = await download_info.value
                    item["content_type"] = (
                        "application/pdf"
                        if item["filename"].lower().endswith(".pdf")
                        else "application/octet-stream"
                    )
                except Exception as exc:
                    raise HTTPException(
                        status_code=502,
                        detail=f"广州仲裁委文书下载失败（{item['filename']}：{exc}）",
                    ) from exc
                try:
                    download_path = await download.path()
                    if download_path and os.path.exists(download_path):
                        with open(download_path, "rb") as fetched:
                            item["content"] = fetched.read()
                except Exception as exc:
                    raise HTTPException(
                        status_code=502,
                        detail=f"广州仲裁委文书读取失败（{item['filename']}：{exc}）",
                    ) from exc
                if not item.get("content"):
                    raise HTTPException(
                        status_code=502,
                        detail=f"广州仲裁委文书下载失败（{item['filename']}：内容为空）",
                    )

            return result
        finally:
            if browser.is_connected():
                await browser.close()


async def process_gzac_delivery(
    delivery: JudicialDocuments,
    document: Dict[str, Any],
    case_id: int = 0,
    automatic: bool = False,
) -> Dict[str, Any]:
    """Download every attachment from a verified GZAC SMS delivery.

    The official page encrypts both the lookup body and the per-file query
    parameters, so a plain httpx call frequently fails; whenever it does,
    fall back to driving the real page inside a browser.
    """
    target_key = (
        _gzac_delivery_item_key(document)
        if document.get("source_kind") == "gzac_delivery_item"
        else ""
    )
    httpx_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        ),
        "Origin": GZAC_API_ORIGIN,
        "Referer": f"{GZAC_API_ORIGIN}/search/",
        "Accept": "application/json, text/plain, */*",
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(45.0, connect=15.0),
            follow_redirects=False,
            headers=httpx_headers,
        ) as client:
            manifest = await gzac_delivery_manifest(delivery, document, client)
            if target_key:
                manifest = [item for item in manifest if item["key"] == target_key]
                if not manifest:
                    raise HTTPException(
                        status_code=404, detail="广州仲裁委送达清单中已找不到该文书"
                    )
    except HTTPException as httpx_exc:
        # The site rejects plain requests; drive the official page and
        # download with its own handler instead.
        only_name = _norm(document.get("original_filename")) if target_key else ""
        manifest = await gzac_browser_materials(delivery, document, only_name=only_name)
        if not manifest:
            raise HTTPException(
                status_code=404,
                detail=_norm(httpx_exc.detail) or "未查询到可下载的广州仲裁委送达材料",
            )

    async def fetch_item(item: dict) -> tuple[bytes, str, str]:
        if "content" in item:
            return item["content"], "", item.get("content_type") or "application/octet-stream"
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(45.0, connect=15.0),
            follow_redirects=False,
            headers=httpx_headers,
        ) as client:
            return await fetch_gzac_document(delivery, client, item["preflight_url"], item["url"])

    # Child tasks retain the lookup parameters and the portal's own key so a
    # later single-file retry can resolve the same entry.
    params = _gzac_document_params(document)
    for item in manifest:
        item["key"] = _json({**params, "key": item["key"]})
    return await delivery.process_delivery_manifest(
        document, manifest, fetch_item, case_id, automatic, gzac=True,
    )

"""Guangdong electronic delivery, including the short-lived verification sessions."""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import hashlib
import re
import traceback
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List

import httpx
from fastapi import HTTPException, Request

from .judicial_delivery_parsing import (
    _gdems_delivery_id, _gdems_document_manifest, _html_download_candidates,
    _is_gdems_identity_page, _valid_document,
)
from .judicial_documents import JudicialDocuments
from .judicial_inbox import _json, _now
from .judicial_sms_parsing import _norm


def gdems_client(source_url: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(45.0, connect=15.0),
        follow_redirects=True,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
            "Referer": source_url,
        },
    )


async def gdems_request(
    delivery: JudicialDocuments,
    session: Dict[str, Any], method: str, url: str, **kwargs: Any
) -> httpx.Response:
    delivery.validate_url(url)
    client: httpx.AsyncClient = session["client"]
    try:
        response = await client.request(method, url, **kwargs)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="电子送达平台暂时无法访问") from exc
    return response


async def collect_gdems_browser_downloads(delivery: JudicialDocuments, session: Dict[str, Any]) -> List[tuple[bytes, str, str, str]]:
    """Use the verified cookies in a headless browser and collect files from UI actions/XHR."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return []
    collected: List[tuple[bytes, str, str, str]] = []
    seen: set[str] = set()
    diagnostics: List[str] = []

    def add(content: bytes, filename: str, content_type: str, url: str) -> None:
        if len(content) > delivery.byte_limit():
            return
        valid, detected = _valid_document(content, filename, content_type)
        if not valid:
            return
        digest = hashlib.sha256(content).hexdigest()
        if digest in seen:
            return
        seen.add(digest)
        if Path(filename).suffix.lower() != detected:
            filename = f"{Path(filename).stem or '法院文书'}{detected}"
        collected.append((content, filename, content_type, url))

    try:
        async with async_playwright() as playwright:
            options: Dict[str, Any] = {"headless": True}
            from .windows_components import headless_options
            options.update(headless_options())
            executable = delivery.browser_executable()
            if executable:
                options["executable_path"] = executable
            diagnostics.append(f"browser executable={executable or 'bundled'}")
            browser = await playwright.chromium.launch(**options)
            try:
                context = await browser.new_context(accept_downloads=True)
                cookies = []
                for cookie in session["client"].cookies.jar:
                    cookies.append({
                        "name": cookie.name,
                        "value": cookie.value,
                        "domain": cookie.domain or "sd.gdems.com",
                        "path": cookie.path or "/",
                        "secure": bool(cookie.secure),
                    })
                diagnostics.append(f"cookies {[(item['name'], item['domain'], item['path']) for item in cookies]}")
                if cookies:
                    await context.add_cookies(cookies)
                pending: List[asyncio.Task[Any]] = []

                async def proxy_gdems(route: Any, request: Any) -> None:
                    """Run delivery-page traffic through the verified HTTP session.

                    The gateway closes connections from headless Chrome, but
                    accepts the same requests from httpx. Keeping the DOM in
                    Chromium while proxying its network calls preserves the
                    site's JavaScript-generated download requests.
                    """
                    try:
                        method = request.method.upper()
                        request_headers = {
                            key: value for key, value in request.headers.items()
                            if key.lower() not in {
                                "host", "content-length", "cookie", "accept-encoding",
                                "connection", "sec-fetch-dest", "sec-fetch-mode",
                                "sec-fetch-site", "sec-ch-ua", "sec-ch-ua-mobile",
                                "sec-ch-ua-platform",
                            }
                        }
                        body = request.post_data_buffer if method not in {"GET", "HEAD"} else None
                        response = await gdems_request(
                            delivery, session,
                            method,
                            request.url,
                            headers=request_headers,
                            content=body,
                        )
                        response_headers = {
                            key: value for key, value in response.headers.items()
                            if key.lower() not in {
                                "content-encoding", "content-length", "transfer-encoding",
                                "connection", "set-cookie",
                            }
                        }
                        diagnostics.append(
                            f"proxy {method} {response.status_code} "
                            f"{response.headers.get('content-type','')[:50]} "
                            f"{len(response.content)} {request.url[:300]}"
                        )
                        await route.fulfill(
                            status=response.status_code,
                            headers=response_headers,
                            body=response.content,
                        )
                    except Exception as exc:
                        diagnostics.append(f"proxy-error {request.method} {request.url[:250]} {exc}")
                        await route.abort("failed")

                await context.route("https://sd.gdems.com/**", proxy_gdems)

                async def capture_response(response: Any) -> None:
                    try:
                        parsed_url = urllib.parse.urlparse(response.url)
                        if parsed_url.hostname != "sd.gdems.com":
                            return
                        content_type = response.headers.get("content-type", "")
                        disposition = response.headers.get("content-disposition", "")
                        resource_type = response.request.resource_type
                        interesting = (
                            resource_type in {"document", "xhr", "fetch"}
                            or bool(disposition)
                            or any(value in content_type.lower() for value in ("pdf", "word", "image/", "octet-stream", "zip"))
                        )
                        if not interesting:
                            return
                        content = await response.body()
                        diagnostics.append(
                            f"{response.status} {response.request.method} {resource_type} "
                            f"{content_type[:50]} {len(content)} {response.url[:300]}"
                        )
                        match = re.search(r"filename\\*?=(?:UTF-8''|[\"']?)([^\"';]+)", disposition, re.I)
                        filename = urllib.parse.unquote(match.group(1)) if match else Path(parsed_url.path).name
                        add(content, filename or "法院文书", content_type, response.url)
                    except Exception as exc:
                        diagnostics.append(f"response-error {response.url[:200]} {exc}")

                async def capture_download(download: Any) -> None:
                    try:
                        path = await download.path()
                        if path:
                            add(Path(path).read_bytes(), download.suggested_filename or "法院文书", "", download.url)
                    except Exception as exc:
                        diagnostics.append(f"download-error {exc}")

                def on_response(response: Any) -> None:
                    pending.append(asyncio.create_task(capture_response(response)))

                def on_download(download: Any) -> None:
                    pending.append(asyncio.create_task(capture_download(download)))

                def attach_download_listener(target_page: Any) -> None:
                    target_page.on("download", on_download)

                context.on("response", on_response)
                context.on("page", attach_download_listener)
                page = await context.new_page()
                attach_download_listener(page)
                try:
                    await page.goto(session["source_url"], wait_until="domcontentloaded", timeout=45_000)
                except Exception as exc:
                    # Delivery pages commonly keep polling and may never
                    # reach a quiet lifecycle state. The DOM is still usable.
                    diagnostics.append(f"goto-warning {type(exc).__name__}: {exc}")
                await page.wait_for_timeout(1_500)
                diagnostics.append(f"page {page.url} title={await page.title()} frames={len(page.frames)}")
                try:
                    diagnostics.append("body " + re.sub(r"\s+", " ", (await page.locator("body").inner_text())[:2000]))
                    elements = await page.locator("a,button,input,[onclick],[role=button]").evaluate_all(
                        "els => els.slice(0,200).map(e => ({tag:e.tagName,text:(e.innerText||e.value||e.title||e.alt||'').trim(),href:e.href||'',onclick:e.getAttribute('onclick')||''}))"
                    )
                    diagnostics.append("elements " + _json(elements)[:12000])
                except Exception as exc:
                    diagnostics.append(f"dom-error {exc}")
                # The authenticated site uses JavaScript handlers rather than
                # ordinary hrefs. Click only document-oriented controls.
                selectors = (
                    "a:has-text('下载')", "button:has-text('下载')", "input[value*='下载']",
                    "a:has-text('查看文书')", "button:has-text('查看文书')",
                    "a:has-text('预览')", "button:has-text('预览')",
                    "a:has-text('查看材料')", "button:has-text('查看材料')",
                    "[title*='下载']", "[aria-label*='下载']", "[onclick*='download' i]", "[onclick*='wj' i]",
                )
                for frame in page.frames:
                    for selector in selectors:
                        try:
                            locator = frame.locator(selector)
                            count = min(await locator.count(), 30)
                        except Exception as exc:
                            diagnostics.append(f"selector-error {selector} {exc}")
                            continue
                        for index in range(count):
                            try:
                                diagnostics.append(f"click {selector} #{index}")
                                await locator.nth(index).click(timeout=4_000)
                                await page.wait_for_timeout(700)
                            except Exception as exc:
                                diagnostics.append(f"click-error {selector} #{index} {exc}")
                                continue
                await page.wait_for_timeout(2_000)
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
            finally:
                await browser.close()
    except Exception as exc:
        diagnostics.append(f"collector-error {type(exc).__name__}: {exc}")
        diagnostics.append(traceback.format_exc()[-8000:])
    finally:
        session["download_diagnostics"] = diagnostics[-300:]
    return collected


async def gdems_page_downloads(
    delivery: JudicialDocuments,
    session: Dict[str, Any], page: httpx.Response,
) -> List[tuple[bytes, str, str, str]]:
    gdems_manifest = _gdems_document_manifest(page.text, str(page.url))
    candidates = [item["url"] for item in gdems_manifest]
    candidate_names = {item["url"]: item["filename"] for item in gdems_manifest}
    if not candidates:
        candidates = _html_download_candidates(page.text, str(page.url))
        candidate_names = {}
    downloads: List[tuple[bytes, str, str, str]] = []
    for url in candidates:
        try:
            response = await gdems_request(delivery, session, "GET", url)
            if response.status_code >= 400 or len(response.content) > delivery.byte_limit():
                continue
            disposition = response.headers.get("content-disposition") or ""
            match = re.search(r"filename\\*?=(?:UTF-8''|[\"']?)([^\"';]+)", disposition, re.I)
            filename = (
                urllib.parse.unquote(match.group(1))
                if match else candidate_names.get(url) or Path(urllib.parse.urlparse(str(response.url)).path).name
            )
            valid, detected = _valid_document(response.content, filename, response.headers.get("content-type") or "")
            if not valid:
                continue
            if Path(filename).suffix.lower() != detected:
                filename = f"{Path(filename).stem or '法院文书'}{detected}"
            digest = hashlib.sha256(response.content).hexdigest()
            if digest not in {hashlib.sha256(item[0]).hexdigest() for item in downloads}:
                downloads.append((response.content, filename, response.headers.get("content-type") or "", url))
        except HTTPException:
            continue
    if not downloads:
        downloads = await collect_gdems_browser_downloads(delivery, session)
    return downloads


async def process_gdems_delivery(
    delivery: JudicialDocuments,
    document: Dict[str, Any], case_id: int, automatic: bool, settings: Callable[[], dict],
) -> Dict[str, Any]:
    document_id = int(document["id"])
    message_id = int(document["message_id"])
    source_url = document["source_url"]
    delivery_id = _gdems_delivery_id(source_url)

    def needs_action(hint: str) -> Dict[str, Any]:
        with delivery.get_db() as conn:
            conn.execute(
                "UPDATE case_manager_message_documents SET status='needs_login',last_error=?,updated_at=? WHERE id=?",
                (hint, _now(), document_id),
            )
            conn.commit()
        return next(item for item in delivery.document_rows(message_id) if item["id"] == document_id)

    async with gdems_client(source_url) as client:
        session = {"client": client, "source_url": source_url, "delivery_id": delivery_id}
        page = await gdems_request(delivery, session, "GET", source_url)
        if page.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"送达页打开失败（HTTP {page.status_code}）")
        identity_page = (
            _gdems_delivery_id(str(page.url)) == delivery_id
            and _is_gdems_identity_page(page.text)
        )
        manifest = _gdems_document_manifest(page.text, str(page.url))
        if identity_page:
            if automatic:
                return needs_action("送达页需要核验收件手机号后四位，请点击“验证并下载”")
            suffixes = list(dict.fromkeys(str(phone)[-4:] for phone in settings()["recipient_phones"][:3]))
            if not suffixes:
                return needs_action("请先在司法短信设置中填写预置收件手机号，或打开原链接手动核验")
            endpoint = "https://sd.gdems.com/v3/dzsd/verifyIdentity"
            for suffix in suffixes:
                response = await gdems_request(
                    delivery, session, "POST", endpoint, follow_redirects=False,
                    headers={"Origin": "https://sd.gdems.com"},
                    data={"id": delivery_id, "mode": "phone", "code": suffix},
                )
                if response.status_code == 429:
                    return needs_action("送达平台限制核验频率，请稍后重试")
                if not response.is_success:
                    raise HTTPException(status_code=502, detail="送达平台暂时无法核验，请稍后重试")
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise HTTPException(status_code=502, detail="送达平台未返回有效的核验结果") from exc
                if not isinstance(payload, dict):
                    raise HTTPException(status_code=502, detail="送达平台未返回有效的核验结果")
                if str(payload.get("result")) == "1":
                    break
                error = _norm(payload.get("errorDetail"))
                if any(word in error for word in ("频繁", "次数", "限制", "锁定", "稍后")):
                    return needs_action("送达平台限制核验，请稍后重试")
                if not any(word in error for word in ("核验失败", "验证失败", "不匹配", "不一致", "不正确", "信息错误")):
                    return needs_action("送达平台暂时无法核验，请稍后重试或打开原链接核实")
            else:
                return needs_action("预置收件手机号未通过核验，请检查司法短信设置或打开原链接手动核验")

            page = await gdems_request(delivery, session, "GET", source_url)
            if page.status_code >= 400 or _is_gdems_identity_page(page.text):
                raise HTTPException(status_code=502, detail="手机号核验已通过，但送达文书页面未能打开")
            manifest = _gdems_document_manifest(page.text, str(page.url))
        elif not manifest:
            if _valid_document(page.content, "", page.headers.get("content-type") or "")[1] == "verification":
                return needs_action("送达页需要图形验证码和短信验证码，请点击“在此验证并归档”")
            return needs_action("请打开原送达链接核实，或下载文书后手动导入")

        if manifest:
            async def fetch_document(item: dict) -> tuple[bytes, str, str]:
                try:
                    return await delivery.stream_url_document(client, item["url"])
                except httpx.HTTPError as exc:
                    raise HTTPException(status_code=502, detail="电子送达文书暂时无法下载") from exc
        else:
            downloads = await gdems_page_downloads(delivery, session, page)
            if not downloads:
                raise HTTPException(status_code=502, detail="手机号核验已通过，但未取得送达文书，请重试或打开原链接核实")
            downloaded = {url: (content, name, mime) for content, name, mime, url in downloads}
            manifest = [{"url": url, "filename": name} for url, (_, name, _) in downloaded.items()]

            async def fetch_document(item: dict) -> tuple[bytes, str, str]:
                return downloaded[item["url"]]

        for item in manifest:
            # Keep keys compatible with items created by the earlier SMS-code flow.
            item["key"] = hashlib.sha256(item["url"].encode()).hexdigest()
        if document["source_kind"] == "delivery_item":
            manifest = [item for item in manifest if item["key"] == document["source_path"]]
            if not manifest:
                raise HTTPException(status_code=404, detail="送达链接中已找不到该文书")
        return await delivery.process_delivery_manifest(document, manifest, fetch_document, case_id, automatic)


def register_verification_routes(app, delivery: JudicialDocuments) -> None:
    # Short-lived in-memory sessions for recipient verification. Phone
    # numbers, captcha answers, and SMS codes are never written to disk.
    delivery_verifications: Dict[int, Dict[str, Any]] = {}

    def verification_session(document_id: int) -> Dict[str, Any]:
        session = delivery_verifications.get(document_id)
        if not session or session.get("expires_at", 0) < dt.datetime.now().timestamp():
            delivery_verifications.pop(document_id, None)
            raise HTTPException(status_code=410, detail="验证会话已过期，请重新获取图形验证码")
        return session

    def verification_document(message_id: int, document_id: int) -> Dict[str, Any]:
        with delivery.get_db() as conn:
            row = conn.execute(
                """SELECT d.*,m.matched_case_id,m.suggested_case_id,m.case_numbers_json
                   FROM case_manager_message_documents d
                   JOIN case_manager_judicial_messages m ON m.id=d.message_id
                   WHERE d.id=? AND d.message_id=?""",
                (document_id, message_id),
            ).fetchone()
        if not row or not _gdems_delivery_id(row["source_url"] or ""):
            raise HTTPException(status_code=404, detail="这不是可内嵌验证的电子送达链接")
        return dict(row)

    async def close_verification(document_id: int) -> None:
        session = delivery_verifications.pop(document_id, None)
        if session:
            await session["client"].aclose()

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/verification/start")
    async def start_document_verification(message_id: int, document_id: int):
        document = verification_document(message_id, document_id)
        await close_verification(document_id)
        client = gdems_client(document["source_url"])
        session = {
            "client": client,
            "source_url": document["source_url"],
            "delivery_id": _gdems_delivery_id(document["source_url"]),
            "expires_at": dt.datetime.now().timestamp() + 10 * 60,
        }
        delivery_verifications[document_id] = session
        try:
            page = await gdems_request(delivery, session, "GET", document["source_url"])
            if page.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"送达页打开失败（HTTP {page.status_code}）")
            if (
                _gdems_delivery_id(str(page.url)) == session["delivery_id"]
                and _is_gdems_identity_page(page.text)
            ):
                await close_verification(document_id)
                return {"ok": True, "mode": "phone_suffix"}
            captcha_url = urllib.parse.urljoin(str(page.url), "/servlet/validateCodeServlet")
            captcha = await gdems_request(delivery, session, "GET", captcha_url)
            if captcha.status_code != 200 or not captcha.content:
                raise HTTPException(status_code=502, detail="图形验证码获取失败")
        except BaseException:
            await close_verification(document_id)
            raise
        media_type = (captcha.headers.get("content-type") or "image/jpeg").split(";", 1)[0]
        return {
            "ok": True,
            "captcha": f"data:{media_type};base64,{base64.b64encode(captcha.content).decode('ascii')}",
            "expires_in": 600,
        }

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/verification/send-code")
    async def send_document_verification_code(message_id: int, document_id: int, request: Request):
        verification_document(message_id, document_id)
        session = verification_session(document_id)
        body = await request.json()
        phone = re.sub(r"\D", "", _norm(body.get("phone")))
        captcha = _norm(body.get("captcha"))
        if not re.fullmatch(r"1\d{10}", phone):
            raise HTTPException(status_code=400, detail="请输入正确的 11 位收件手机号")
        if not captcha:
            raise HTTPException(status_code=400, detail="请输入图形验证码")
        endpoint = urllib.parse.urljoin(session["source_url"], "/v3/dzsd/getCode")
        response = await gdems_request(
            delivery, session,
            "POST",
            endpoint,
            data={"id": session["delivery_id"], "photoCode": captcha, "number": phone},
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="送达平台未返回有效的验证码结果") from exc
        if str(payload.get("result")) != "1":
            raise HTTPException(status_code=400, detail=_norm(payload.get("errorDetail")) or "验证码发送失败")
        session["expires_at"] = dt.datetime.now().timestamp() + 10 * 60
        return {"ok": True, "message": "短信验证码已发送", "retry_after": 120}

    @app.post("/api/case-manager/judicial-messages/{message_id}/documents/{document_id}/verification/complete")
    async def complete_document_verification(message_id: int, document_id: int, request: Request):
        document = verification_document(message_id, document_id)
        session = verification_session(document_id)
        body = await request.json()
        code = _norm(body.get("code"))
        case_id = int(body.get("case_id") or document.get("matched_case_id") or document.get("suggested_case_id") or 0)
        if not code and not session.get("verified"):
            raise HTTPException(status_code=400, detail="请输入短信验证码")
        if not session.get("verified"):
            endpoint = urllib.parse.urljoin(session["source_url"], "/v3/dzsd/validateCode")
            response = await gdems_request(
                delivery, session,
                "POST",
                endpoint,
                data={"id": session["delivery_id"], "code": code},
            )
            try:
                payload = response.json()
            except ValueError as exc:
                raise HTTPException(status_code=502, detail="送达平台未返回有效的验证结果") from exc
            if str(payload.get("result")) != "1":
                raise HTTPException(status_code=400, detail=_norm(payload.get("errorDetail")) or "短信验证码不正确")
            session["verified"] = True
            session["expires_at"] = dt.datetime.now().timestamp() + 10 * 60

        page = await gdems_request(delivery, session, "GET", session["source_url"])
        if page.status_code >= 400:
            raise HTTPException(status_code=502, detail="验证成功，但文书页面打开失败")
        try:
            (delivery.staging_dir() / f"gdems-page-{document_id}.html").write_text(
                page.text, encoding="utf-8"
            )
        except OSError:
            pass
        downloads = await gdems_page_downloads(delivery, session, page)
        if not downloads:
            diagnostic_path = delivery.staging_dir() / f"gdems-diagnostic-{document_id}.log"
            try:
                diagnostic_path.write_text(
                    "\n".join(session.get("download_diagnostics") or []), encoding="utf-8"
                )
            except OSError:
                pass
            raise HTTPException(
                status_code=502,
                detail="收件验证已通过，自动下载仍未取得文书；可直接点击“重试自动下载”，无需再次获取验证码",
            )
        result_ids: List[int] = []
        stamp = _now()
        for index, (content, filename, content_type, source_url) in enumerate(downloads):
            item_id = document_id
            if index:
                key = hashlib.sha256(source_url.encode()).hexdigest()
                with delivery.get_db() as conn:
                    conn.execute(
                        """INSERT OR IGNORE INTO case_manager_message_documents
                           (message_id,source_kind,source_url,source_path,original_filename,status,created_at,updated_at)
                           VALUES (?,'delivery_item',?,?,?,'discovered',?,?)""",
                        (message_id, document["source_url"], key, filename[:240], stamp, stamp),
                    )
                    row = conn.execute(
                        """SELECT id FROM case_manager_message_documents
                           WHERE message_id=? AND source_kind='delivery_item' AND source_url=? AND source_path=?""",
                        (message_id, document["source_url"], key),
                    ).fetchone()
                    conn.commit()
                    item_id = int(row["id"])
            staging_path = delivery.stage_document(item_id, content, filename)
            with delivery.get_db() as conn:
                conn.execute(
                    """UPDATE case_manager_message_documents
                       SET status='waiting_confirmation',staging_path=?,original_filename=?,mime_type=?,
                           sha256=?,last_error='',updated_at=? WHERE id=?""",
                    (staging_path, filename[:240], content_type[:120], hashlib.sha256(content).hexdigest(), stamp, item_id),
                )
                conn.commit()
            if case_id:
                delivery.archive_document(item_id, case_id)
            result_ids.append(item_id)
        await close_verification(document_id)
        return {
            "ok": True,
            "archived": bool(case_id),
            "downloaded_count": len(result_ids),
            "documents": delivery.document_rows(message_id),
        }

"""Protect managed civil and execution drafts in the Stella court browser.

The official file-upload component calls GET /layy/ocr on *every* Next click,
then reads layyxq. GET is a write here. A check in APEX before that click cannot
prevent the later duplicate. Hold the OCR response until reconciliation and
read-back finish, including popups/new tabs in the same browser context.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from urllib.parse import parse_qs, urlsplit

from .execution_court import EXECUTION_CASE_TYPE, EXECUTION_REASON_TEMPLATE

OCR_PATH = "/yzw/yzw-zxfw-lafw/api/v3/layy/ocr"
OCR_ROUTE = re.compile(r"^https://zxfw\.court\.gov\.cn" + OCR_PATH + r"(?:\?.*)?$")
DETAIL_PATH = re.compile(r"^/yzw/yzw-zxfw-lafw/api/v3/layy/layyxq/([^/]+)/0$")
FILING_ROUTE = re.compile(r"^https://zxfw\.court\.gov\.cn/yzw/yzw-zxfw-lafw/api/v3/layy/(?:ocr|layyxq/[^/]+/0)(?:\?.*)?$")


def _execution_page_check(url, get_db, active_account):
    """Provide only a fingerprint. The text must come from this tab's official draft."""
    page = urlsplit(url)
    route, _, query = page.fragment.partition("?")
    if (page.scheme != "https" or page.netloc != "zxfw.court.gov.cn"
            or page.path not in ("/zxfw/", "/zxfw/index.html")
            or route != "/pagesWsla/common/wsla/index"):
        return None
    params = parse_qs(query, keep_blank_values=True)
    if (params.get("ajlx") != [EXECUTION_CASE_TYPE] or
            any(len(params.get(key, [])) != 1 or not params[key][0] for key in ("layyid", "fyid"))):
        return None
    draft, court = params["layyid"][0], params["fyid"][0]
    with get_db() as conn:
        rows = conn.execute(
            "SELECT facts_json FROM automated_filing_jobs WHERE status='execution_complete' "
            "AND json_extract(facts_json,'$.execution_run.draft_id')=? LIMIT 2", (draft,)
        ).fetchall()
    if len(rows) != 1:
        return None
    facts = json.loads(rows[0][0])
    run = facts["execution_run"]
    if (facts.get("execution_local_changes") or run.get("phase") != "complete"
            or str(run.get("court_id")) != court or not run.get("account_id")
            or run["account_id"] != active_account()):
        return None
    texts = [str(facts.get(key) or "").strip().replace("\r\n", "\n").replace("\r", "\n")
             for key in ("execution_reason", "request")]
    if not all(texts):
        return None
    return {"url": url, "draft": draft, "court": court, "type": EXECUTION_CASE_TYPE,
            "digest": hashlib.sha256("\0".join(texts).encode()).hexdigest(),
            "template": EXECUTION_REASON_TEMPLATE}


# The official wizard reads zxyjzw into the reason field, then its party-list
# watcher can replace just that view value. Restore only the exact template
# from the same already-saved session snapshot. Never click Next or save here.
_WATCH_EXECUTION_REASON = r"""expected => {
  if (location.href !== expected.url || window.top !== window) return;
  const key = Symbol.for('stella.executionReason');
  if (window[key]?.url === expected.url) return;
  window[key]?.stop();
  const template = new RegExp(expected.template);
  const clean = value => String(value || '').trim().replace(/\r\n?/g, '\n');
  const visible = input => input.getClientRects().length && !input.disabled && !input.readOnly;
  const isReason = input => input.matches('textarea') &&
    input.closest('.fd-com-one-row,.uni-forms-item')?.querySelector('.fd-zxyj-tip')?.textContent.includes('执行理由');
  let frame = 0, stopped = false, updating = false, mounted, timers = [];
  const observer = new MutationObserver(schedule);
  function stop() {
    stopped = true;
    cancelAnimationFrame(frame);
    timers.forEach(clearTimeout);
    observer.disconnect();
    if (location.href !== expected.url) delete window[key];
    document.removeEventListener('input', edited, true);
    document.removeEventListener('visibilitychange', schedule);
    window.removeEventListener('hashchange', schedule);
    window.removeEventListener('pagehide', stop);
  }
  function edited(event) {
    if (!updating && isReason(event.target)) stop();
  }
  function schedule() {
    if (location.href !== expected.url) return stop();
    if (!frame && !stopped && !document.hidden) frame = requestAnimationFrame(check);
  }
  async function check() {
    frame = 0;
    if (stopped || document.hidden || location.href !== expected.url) return;
    const fields = [...document.querySelectorAll('textarea')].filter(visible);
    const reasons = fields.filter(isReason);
    if (reasons.length !== 1) return;
    const field = reasons[0], prior = field.value;
    if (field !== mounted) {
      // A delayed property assignment need not mutate any DOM nodes. Check
      // briefly after mount, then rely on actual changes to the party list.
      mounted = field;
      timers.forEach(clearTimeout);
      timers = [200, 800, 2400].map(ms => setTimeout(schedule, ms));
    }
    if (!template.test(prior.replace(/\s+/g, ''))) return;
    const raw = sessionStorage.getItem('layyInfo');
    let detail;
    try { detail = JSON.parse(raw); } catch { return; }
    const draft = detail?.layy, bases = detail?.zxyjs;
    if (draft?.id !== expected.draft || String(draft.fyid) !== expected.court ||
        draft.ajlx !== expected.type || draft.ajlb !== 'zx' || draft.zt !== '11800007-100' ||
        !Array.isArray(bases) || bases.length !== 1) return;
    const reason = clean(bases[0]?.zxyjzw), request = clean(bases[0]?.zxqq);
    if (!reason || reason === clean(prior) || reason.length > 1000 ||
        (field.maxLength >= 0 && reason.length > field.maxLength) ||
        !fields.some(other => other !== field && clean(other.value) === request)) return;
    const bytes = new TextEncoder().encode(reason + '\0' + request);
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
    if ([...digest].map(n => n.toString(16).padStart(2,'0')).join('') !== expected.digest ||
        stopped || document.hidden || !field.isConnected || !visible(field) || field.value !== prior ||
        location.href !== expected.url || sessionStorage.getItem('layyInfo') !== raw) return;
    updating = true;
    try {
      field.value = reason;
      field.dispatchEvent(new Event('input', {bubbles:true}));
    } finally { updating = false; }
  }
  window[key] = {url:expected.url, stop};
  document.addEventListener('input', edited, true);
  document.addEventListener('visibilitychange', schedule);
  window.addEventListener('hashchange', schedule);
  window.addEventListener('pagehide', stop);
  observer.observe(document.body, {childList:true, subtree:true, characterData:true});
  schedule();
}"""


async def watch_execution_pages(context, get_db, active_account, log):
    """Cover both new wizard tabs and same-tab navigation in the controlled browser."""
    async def attach(page):
        async def navigated(frame):
            if frame != page.main_frame:
                return
            try:
                check = _execution_page_check(frame.url, get_db, active_account)
                if check:
                    await page.wait_for_load_state("domcontentloaded", timeout=15000)
                    if page.url == check["url"]:
                        await page.evaluate(_WATCH_EXECUTION_REASON, check)
            except Exception:
                if not page.is_closed():
                    log("warning", "未能检查官网执行理由的显示，请在提交前核对")

        page.on("framenavigated", navigated)
        await navigated(page.main_frame)

    context.on("page", attach)
    for page in context.pages:
        await attach(page)


def _clean(value):
    return re.sub(r"\s+", "", str(value or "")).upper()


def _single_character_change(a, b):
    if len(a) == len(b):
        changes = [(x, y) for x, y in zip(a, b) if x != y]
        return changes[0] if len(changes) == 1 else None
    if len(a) == len(b) + 1:
        return next(((a[i], "") for i in range(len(a)) if a[:i] + a[i + 1:] == b), None)
    if len(b) == len(a) + 1:
        return next((("", b[i]) for i in range(len(b)) if b[:i] + b[i + 1:] == a), None)
    return None


def _proven_organisation_ocr_variant(old, row):
    # OCR may omit one uncommon character (e.g. 菉). Require an organisation,
    # the same representative and full address (or the identical one-character
    # OCR error in that address). Different house numbers never qualify.
    # Never fuzzy-match people or use a similar name alone as deletion proof.
    a, b = _clean(old.get("dwmc")), _clean(row.get("dwmc"))
    address = _clean(old.get("dwzsd"))
    representative = _clean(old.get("fddbrxm"))
    changed = _single_character_change(a, b)
    other_address = _clean(row.get("dwzsd"))
    if (min(len(a), len(b)) < 8 or not address or not representative or not changed
            or not other_address
            or (address != other_address and _single_character_change(address, other_address) != changed)
            or representative != _clean(row.get("fddbrxm"))):
        return False
    return True


def _identity(row):
    def clean(value):
        return re.sub(r"\s+", "", str(value or "")).upper()
    return (clean(row.get("ssdw")), clean(row.get("xm") or row.get("dwmc")),
            clean(row.get("zjhm") or row.get("zzhm")))


def duplicate_ids(before, after, agents):
    """Keep pre-OCR, documented IDs; never guess by array order or party type.

    Names alone across roles are not identity evidence. Conflicting document
    numbers and ambiguous same-name parties must remain for human review.
    Protect IDs referenced by agents or another party as well.
    """
    protected = set()
    for row in agents:
        protected.update(str(row.get("bdlrid") or "").split(","))
    protected.update(str(row.get("pcGlbgId") or "") for row in after)
    originals = {str(row.get("id")): row for row in before if row.get("id") and _identity(row)[2]}
    result = []
    for row in after:
        row_id = str(row.get("id") or "")
        role, name, document = _identity(row)
        if not row_id or row_id in originals or row_id in protected or not role or not name:
            continue
        matches = [old for old in originals.values()
                   if _identity(old)[0] == role
                   and (_identity(old)[1] == name
                        or (not document and _proven_organisation_ocr_variant(old, row)))
                   and (not document or _identity(old)[2] == document)]
        if len(matches) != 1:
            continue
        old = matches[0]
        # With no document, conflicting addresses are evidence of ambiguity.
        address = re.sub(r"\s+", "", str(row.get("dz") or row.get("dwzsd") or ""))
        old_address = re.sub(r"\s+", "", str(old.get("dz") or old.get("dwzsd") or ""))
        if (not document and address and old_address and address != old_address
                and not _proven_organisation_ocr_variant(old, row)):
            continue
        result.append(row_id)
    return result


async def reconcile_after_ocr(draft_id, before, call, *, include_detail=False):
    path = f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0"
    detail = await call("GET", path)
    if not isinstance(detail, dict) or not isinstance(detail.get("dsrs"), list):
        raise RuntimeError("无法回读识别后的官网当事人")
    layy = detail.get("layy") or {}
    if layy.get("id") != draft_id or layy.get("zt") != "11800007-100":
        raise RuntimeError("仅允许校正当前待提交草稿")
    rows = detail["dsrs"]
    original_ids = {str(row["id"]) for row in before if row.get("id") and _identity(row)[2]}
    if not original_ids.issubset({str(row.get("id")) for row in rows}):
        raise RuntimeError("识别后原有当事人标识发生变化，请核对草稿")
    removed = duplicate_ids(before, rows, detail.get("dlrs") or [])
    for row_id in removed:
        await call("DELETE", f"/yzw-zxfw-lafw/api/v3/layy/dsr/{draft_id}/{row_id}")
    if removed:
        detail = await call("GET", path)
        if not isinstance(detail, dict) or not isinstance(detail.get("dsrs"), list):
            raise RuntimeError("无法核验官网去重结果")
        ids = {str(row.get("id")) for row in detail["dsrs"]}
        if ids.intersection(removed) or not original_ids.issubset(ids):
            raise RuntimeError("官网尚未确认当事人去重结果")
    if duplicate_ids(before, detail["dsrs"], []):
        raise RuntimeError("重复卡存在关联关系，需核对后再继续")
    return (len(removed), detail) if include_detail else len(removed)


def make_ocr_handler(get_db, call, log):
    locks = {}

    async def handle(route):
        request = route.request
        parsed = urlsplit(request.url)
        detail_match = DETAIL_PATH.fullmatch(parsed.path)
        if request.method != "GET" or parsed.hostname != "zxfw.court.gov.cn" or (parsed.path != OCR_PATH and not detail_match):
            await route.continue_()
            return
        draft_ids = [detail_match[1]] if detail_match else parse_qs(parsed.query).get("layyId", [])
        if len(draft_ids) != 1:
            await route.continue_()
            return
        draft_id = draft_ids[0]
        with get_db() as conn:
            job = conn.execute(
                "SELECT id,status FROM automated_filing_jobs WHERE json_extract(facts_json,'$.api_draft_id')=?",
                (draft_id,),
            ).fetchone()
        if not job:
            await route.continue_()
            return
        async with locks.setdefault(draft_id, asyncio.Lock()):
            try:
                # Do not race an unfinished Token API workflow or silently
                # replay a timed-out OCR request through route.continue_().
                with get_db() as conn:
                    status = conn.execute("SELECT status FROM automated_filing_jobs WHERE id=?", (job["id"],)).fetchone()[0]
                if status != "api_service_address_generated":
                    if detail_match:
                        await route.continue_()
                        return
                    raise RuntimeError("请等待 Stella 当事人写入完成后再进入下一步")
                if detail_match:
                    response = await route.fetch(timeout=90000, max_retries=0, max_redirects=0)
                    body = await response.json()
                    if response.status != 200 or not isinstance(body, dict) or body.get("code") != 200:
                        await route.fulfill(response=response)
                        return
                    page_detail = body.get("data")
                    if not isinstance(page_detail, dict) or not isinstance(page_detail.get("dsrs"), list):
                        raise RuntimeError("无法核验官网页面当事人数据")
                    removed, verified = await reconcile_after_ocr(draft_id, page_detail["dsrs"], call, include_detail=True)
                    # A prior cleanup can have removed a row while this page
                    # response still contains it. Only discard proven copies;
                    # never silently hide an unknown/manual card from the UI.
                    obsolete = set(duplicate_ids(verified["dsrs"], page_detail["dsrs"], page_detail.get("dlrs") or []))
                    verified_ids = {row.get("id") for row in verified["dsrs"]}
                    if any(row.get("id") not in verified_ids and row.get("id") not in obsolete
                           for row in page_detail["dsrs"]):
                        raise RuntimeError("官网页面与回读数据尚未一致，请重新打开草稿")
                    page_detail["dsrs"] = verified["dsrs"]
                    log("info", f"官网页面当事人数据已核验：{len(verified['dsrs'])} 张，清理 {removed} 张，过期重复卡 {len(obsolete)} 张（Stella 任务 {job['id']}）")
                    # Deliver the actual verified rows to the wizard's
                    # sessionStorage, not just a successful OCR response.
                    headers = {key: value for key, value in response.headers.items()
                               if key.lower() not in {"content-length", "content-encoding", "etag"}}
                    headers["cache-control"] = "no-store"
                    await route.fulfill(response=response, headers=headers, json=body)
                    return
                before = await call("GET", f"/yzw-zxfw-lafw/api/v3/layy/layyxq/{draft_id}/0")
                if (not isinstance(before, dict) or not isinstance(before.get("dsrs"), list)
                        or (before.get("layy") or {}).get("id") != draft_id
                        or (before.get("layy") or {}).get("zt") != "11800007-100"):
                    raise RuntimeError("无法确认当前官网待提交草稿")
                response = await route.fetch(timeout=90000, max_retries=0, max_redirects=0)
                body = await response.json()
                if response.status != 200 or not isinstance(body, dict) or body.get("code") != 200:
                    await route.fulfill(response=response)
                    return
                removed = await reconcile_after_ocr(draft_id, before["dsrs"], call)
                if removed and not body.get("data"):
                    # The site's null branch reuses stale sessionStorage
                    # instead of reading layyxq. Do not advance with stale cards.
                    raise RuntimeError("已清理重复当事人，请重新打开草稿后继续")
                log("info", f"官网下一步识别已核验，清理重复当事人 {removed} 张（Stella 任务 {job['id']}）")
                await route.fulfill(response=response)
            except Exception as exc:
                log("warning", f"官网识别后当事人核验未完成，已停止进入下一页（Stella 任务 {job['id']}）")
                # A failed guard must neither release a success nor retry the
                # write. The court's normal API error handling displays this.
                await route.fulfill(status=409, content_type="application/json", body=json.dumps({
                    "code": 409, "message": (str(exc) if isinstance(exc, RuntimeError) else
                        "Stella 未完成当事人防重复核验，请在 Stella 复核草稿后重新打开；本次未进入下一页。"),
                }, ensure_ascii=False))

    return handle

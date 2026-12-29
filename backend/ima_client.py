"""Read-only ima OpenAPI. Only the server-side PDF reader may consume media()."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import html
import http.client
import json
import re
import threading
import unicodedata
from urllib.parse import urlsplit

from . import ima_credentials


_MAX_RESPONSE = 2 * 1024 * 1024
_EXPECTED_ACCOUNT = ContextVar("ima_expected_account", default=None)
MEDIA_HEADERS = frozenset({
    "authorization", "referer", "user-agent", "x-ima-create-url-time", "x-ima-platform",
    "x-ima-resource-category", "x-ima-sign", "x-ima-trace-id", "x-ima-uid-sha256",
})


class ImaError(Exception):
    def __init__(self, message: str, code: str = "service"):
        super().__init__(message)
        self.code = code
        self.message = message


def _credentials() -> tuple[str, str]:
    return ima_credentials.resolve()[1]


def status() -> dict:
    """Report only local availability. Verification requires an explicit request."""
    source, values = ima_credentials.resolve()
    return {"configured": bool(values[0]), "source": source}


def configure(action, client_id="", api_key="", *, before_save=None) -> dict:
    """Verify a candidate against the read-only directory without activating it."""
    if action not in ("save", "auto", "disconnect") or (action != "save" and (client_id or api_key)):
        raise ImaError("请选择有效的 ima 连接方式。", "query")
    if action == "save":
        mode, values = "stella", ima_credentials.pair(client_id, api_key)
        if not values[0]:
            raise ImaError("请填写完整且有效的 Client ID 和 API Key。", "query")
    elif action == "auto":
        mode = "auto"
        source, values = ima_credentials.resolve(automatic=True)
        if not values[0]:
            raise ImaError("本机未检测到完整的 ima 凭证。", "missing")
    else:
        mode, values = "disabled", ("", "")
    if values[0]:
        libraries(credentials=values)
    if before_save:
        before_save()
    if action == "auto" and ima_credentials.resolve(automatic=True) != (source, values):
        raise ImaError("验证期间本机 ima 配置已变化，请重新检查。", "auth")
    try:
        ima_credentials.store(mode, values)
    except (OSError, ValueError, RuntimeError, AttributeError):
        raise ImaError("无法更新 ima 配置，请检查系统凭据存储和本机文件权限。", "storage") from None
    return status()


def _fingerprint(client, key):
    return hashlib.sha256(f"{client}\0{key}".encode()).hexdigest() if client else ""


def fingerprint() -> str:
    """Local binding for ephemeral selections, never returned to the browser."""
    return _fingerprint(*_credentials())


@contextmanager
def bound_account(expected):
    """Bind each request to the credentials selected before network dispatch."""
    token = _EXPECTED_ACCOUNT.set(expected)
    try:
        yield
    finally:
        _EXPECTED_ACCOUNT.reset(token)


def _malformed() -> ImaError:
    return ImaError("ima 返回的数据不完整，请刷新后重试。", "protocol")


def _post(method: str, *, credentials=None, **body) -> dict:
    client, key = credentials if credentials is not None else _credentials()
    # An external config can change between a route check and this read.
    # Explicit candidate pairs are used only to verify new settings.
    expected = _EXPECTED_ACCOUNT.get()
    if credentials is None and expected is not None and _fingerprint(client, key) != expected:
        raise ImaError("ima 授权已变化，请重新打开检索。", "changed")
    if not client:
        raise ImaError("本机未配置完整的 ima 读取凭证。", "missing")
    # Use direct HTTPS without redirects, ambient proxies, cookies or request logs.
    conn = http.client.HTTPSConnection("ima.qq.com", timeout=12)
    try:
        conn.request("POST", "/openapi/wiki/v1/" + method, json.dumps(body).encode(), {
            "Content-Type": "application/json",
            "ima-openapi-clientid": client, "ima-openapi-apikey": key,
            "ima-openapi-ctx": "skill_version=1.1.11",
        })
        reply = conn.getresponse()
        if reply.status == 401:
            raise ImaError("ima 授权验证失败，请检查凭证是否配对或需要续期。", "auth")
        if reply.status == 403:
            raise ImaError("ima 拒绝了本次访问，请核对资料权限。", "restricted")
        if reply.status == 429:
            raise ImaError("ima 请求过于频繁，请稍后重试。", "rate_limit")
        if reply.status != 200:
            raise ImaError("ima 服务暂不可用，请稍后重试。")
        raw = reply.read(_MAX_RESPONSE + 1)
        if len(raw) > _MAX_RESPONSE:
            raise _malformed()
        result = json.loads(raw)
    except (OSError, http.client.HTTPException):
        raise ImaError("无法连接 ima，请检查网络后重试。", "network") from None
    except (ValueError, RecursionError):
        raise _malformed() from None
    finally:
        conn.close()
    # Never forward provider errors, which can include request and media details.
    if not isinstance(result, dict) or "code" not in result:
        raise _malformed()
    code = str(result["code"])
    if code == "200002":
        raise ImaError("ima 授权验证失败，请检查凭证是否配对或需要续期。", "auth")
    if code == "220021":
        raise ImaError("ima 获取次数已达上限，已保留之前的结果。请在额度恢复后重试。", "quota")
    if code == "220030":
        raise ImaError("该订阅资料不允许通过接口读取原件，请在 ima 客户端查看。", "restricted")
    if code == "110030":
        raise ImaError("当前 ima 账号没有此项资料的访问权限。", "restricted")
    if code == "110021":
        raise ImaError("ima 请求过于频繁，请稍后重试。", "rate_limit")
    if code != "0":
        raise ImaError("ima 请求未成功，请确认选择及账号权限后重试。")
    if not isinstance(result.get("data"), dict):
        raise _malformed()
    return result["data"]


def _text(value, size=512) -> str:
    if not isinstance(value, str):
        return ""
    # Search highlights can include HTML and entities. Render only as text.
    plain = html.unescape(re.sub(r"</?[A-Za-z][^<>\n]*>", "", value))
    return " ".join(plain.split())[:size]


def _identifier(value) -> str:
    if type(value) not in (int, str) or not re.fullmatch(r"[!-~]{1,2048}", str(value)):
        raise _malformed()
    return str(value)


def _library(row: dict) -> dict:
    return {
        "id": _identifier(row.get("kb_id") or row.get("id")),
        "title": _text(row.get("kb_name") or row.get("name")) or "未命名知识库",
        "kind": "library",
        "base_type": _text(row.get("base_type"), 32),
    }


def _entry(row: dict) -> dict:
    # The live service uses media_type 99. The SDK also describes FolderInfo.
    kind = str(row.get("media_type", ""))
    media_type = int(kind) if re.fullmatch(r"[0-9]{1,4}", kind) else 0
    folder = media_type == 99 or bool(row.get("folder_id") and not row.get("media_id"))
    identifier = _identifier(row.get("media_id") or (row.get("folder_id") if folder else None))
    return {
        "id": identifier, "media_id": identifier, "media_type": 99 if folder else media_type,
        "title": _text(row.get("title") or row.get("name")) or ("未命名文件夹" if folder else "未命名资料"),
        "kind": "folder" if folder else "file",
        "parent_folder_id": _identifier(row["parent_folder_id"]) if row.get("parent_folder_id") else "",
        "snippet": _text(row.get("highlight_content"), 2000),
    }


def _page(data: dict, field: str, convert, cursor: str) -> dict:
    rows = data.get(field)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise _malformed()
    # Search can omit both pagination fields even when it returns matches.
    token = data.get("next_cursor")
    next_cursor = "" if token in (None, "") or data.get("is_end") is True else _identifier(token)
    if (data.get("is_end") is False and not next_cursor) or (next_cursor and next_cursor == cursor):
        raise _malformed()
    return {"items": [convert(row) for row in rows], "cursor": next_cursor, "more": bool(next_cursor)}


def libraries(query: str = "", cursor: str = "", *, credentials=None) -> dict:
    data = _post("search_knowledge_base", query=query, cursor=cursor, limit=20, credentials=credentials)
    return _page(data, "info_list", _library, cursor)


def browse(kb_id: str, folder_id: str = "", cursor: str = "") -> dict:
    scope = {"folder_id": folder_id} if folder_id else {}
    data = _post("get_knowledge_list", knowledge_base_id=kb_id, cursor=cursor, limit=50, **scope)
    return _page(data, "knowledge_list", _entry, cursor)


def search(kb_id: str, query: str, cursor: str = "") -> dict:
    """The API searches a whole library. Callers must filter smaller selections."""
    data = _post("search_knowledge", knowledge_base_id=kb_id, query=query, cursor=cursor)
    return _page(data, "info_list", _entry, cursor)


TITLE_BATCH = 8
_TITLE_WORKERS = 4  # At most two waves for a full batch, with no speculative retries.
_VOLUMES = "〇一二三四五六七八九"
_VECTOR_TITLES = 100
_VECTOR_HITS = 8


def _title_aliases(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"(?<!公)司解(?!释)", "司法解释", value)
    value = re.sub(r"建工(?=$|[\s(]|司法|解释|合同|施工|纠纷|理解)", "建设工程", value)
    return re.sub(r"最高院|最高法院?", "最高人民法院", value)


def _title_words(value: str) -> list[str]:
    value = unicodedata.normalize("NFKC", value).casefold()
    # A lone volume number may be Arabic or Chinese. Never turn a date like
    # 202104 into a match for volume 2.
    value = re.sub(r"(?<!\d)[1-9](?!\d)", lambda m: _VOLUMES[int(m[0])], value)
    return re.findall(r"[^\W_]+", value)


def _title_query(query: str) -> tuple[str, list[str]]:
    # ima treats a space-separated query as a single literal. Ask for one
    # useful contiguous fragment per library, then check the title locally.
    value = _title_aliases(query)
    value = re.sub(r"(最高人民法院|建设工程(?:施工合同)?|司法解释|解释|理解与适用|民法典|纠纷)", r" \1 ", value)
    parts = re.findall(r"[^\W_]+", value)
    if not parts:
        raise ImaError("请输入资料名中的文字或数字。", "query")
    fragments = [part for part in parts if len(part) >= 2 and not part.isdecimal()
                 and part.casefold() not in ("最高人民法院", "司法解释", "理解与适用", "纠纷", "pdf", "docx", "doc")]
    anchor = max(fragments or parts, key=len)
    words = _title_words(value)
    # Keep a separately typed volume tied to the interpretation even when
    # query words are reordered. “解释（一）第二版” is not “解释（二）”.
    volumes = [w for w in words if len(w) == 1 and w in _VOLUMES]
    interpretations = [i for i, w in enumerate(words) if w in ("司法解释", "解释")]
    if len(volumes) == len(interpretations) == 1:
        words[interpretations[0]] += volumes[0]
        words.remove(volumes[0])
    return anchor, words


def _title_score(title: str, words: list[str]) -> int:
    name = "".join(_title_words(_title_aliases(title)))
    full = "".join(words)
    if full == name:
        return 4
    if name.startswith(full):
        return 3
    if full in name:
        return 2
    # A case type may say “建设工程施工合同纠纷” where the corresponding
    # interpretation's book title just says “建设工程施工合同”. Never drop
    # 纠纷 from a bare “合同纠纷” search or from a request for cases.
    if "纠纷" in words and "合同" in full and "解释" in full:
        subject = re.sub(r"最高人民法院|司法解释|理解与适用|解释|合同|纠纷|pdf|docx?", "", full)
        if len(subject) >= 2:
            words = [w for w in words if w != "纠纷"]
    return int(all(word in name for word in words))


def _literal_title(query: str) -> bool:
    # A reference or quoted title must match contiguously, even if it has
    # spaces or punctuation. Do not confuse 第十条 with 第十一条.
    return bool(re.search(
        r'[《“"「]|\.\w{2,5}$|第[一二三四五六七八九十百千万零〇\d]+条|\d+号', query.strip()
    ))


def _can_expand(query: str, words: list[str]) -> bool:
    from .knowledge_search import supports_semantics

    if not supports_semantics(query) or _literal_title(query):
        return False
    # Keep the normal keyword rules for specified years, volumes and editions.
    return not (re.search(r"\d|第[一二三四五六七八九十]+[卷册编版]|[上中下][册卷]", query)
                or any(re.fullmatch(r"(?:司法解释|解释)?[一二三四五六七八九十]+", w) for w in words))


def _semantic_anchor(query: str, anchor: str) -> str:
    # A whole question is rarely present verbatim in ima. Prefer its subject
    # to a question ending, without issuing a second query or sending metadata.
    if "工程款" in query:
        # “建设工程” may have consumed part of “建设工程款” in _title_query.
        return "工程款"
    chunks = re.split(r"怎么办|如何|怎么|能不能|能否|可以|是否|可否|为什么|什么|哪些|请问|有关的", anchor)
    subject = next((part for part in chunks if len(part) >= 2), anchor)
    if len(subject) < 6 or subject == "建设工程施工合同":
        return subject
    from .case_hybrid import terms

    try:
        tokens = [t for t in terms(subject) if not t.startswith("c2:") and t not in ("对方", "关于", "相关")]
    except (ImportError, OSError):
        return subject
    return max(tokens, key=len, default=subject)


def _title_similarities(texts):
    from .case_embeddings import local_embeddings
    import numpy as np

    # Both sides are short titles. No body-search prefix, corpus or sidecar.
    vectors = np.asarray(local_embeddings(texts), dtype=np.float32)
    if vectors.ndim != 2 or len(vectors) != len(texts) or not np.isfinite(vectors).all():
        raise ValueError("无效的题名向量")
    norms = np.linalg.norm(vectors, axis=1)
    if (norms == 0).any():
        raise ValueError("空题名向量")
    vectors = vectors / norms[:, None]
    return np.clip(vectors[1:] @ vectors[0], 0, 1).tolist()


def rank_titles(query: str, rows, cancelled=None) -> tuple[list[dict], str]:
    """Rank already-authorized title rows in memory. Never embed snippets or IDs."""
    if cancelled and cancelled():
        raise ImaError("已停止查找资料。", "cancelled")
    _, words = _title_query(query)
    value = _title_aliases(query).strip()
    literal = _literal_title(value)
    expand = _can_expand(value, words)
    full = "".join(words)
    pairs = {full[i:i + 2] for i in range(len(full) - 1)} - {"合同", "纠纷", "司法", "解释", "实务", "案例"}
    lexical, candidates = [], []
    for row in rows:
        title = row["title"]
        score = _title_score(title, words)
        if literal and score < 2:
            continue
        hit = dict(row, score=score, similarity=0.0)
        if score:
            lexical.append(hit)
        if not expand:
            continue
        text = re.sub(r"\.(?:pdf|docx?|xlsx?|pptx?|txt)$", "", _title_aliases(title), flags=re.I)
        # Shared legal boilerplate can dominate the cosine for a different
        # interpretation. Preserve the requested subject as well as the type.
        if not score and "解释" in full and any(
                w not in text for w in words if w not in ("纠纷", "最高人民法院", "理解与适用")):
            continue
        overlap = sum(pair in text for pair in pairs)
        candidates.append((overlap, text[:128], hit))
    status = "skipped"
    related = []
    if candidates:
        candidates.sort(key=lambda c: -c[0])
        batch = candidates[:_VECTOR_TITLES]
        if cancelled and cancelled():
            raise ImaError("已停止查找资料。", "cancelled")
        try:
            similarities = _title_similarities([value] + [text for _, text, _ in batch])
        except Exception:
            # Missing optional dependencies, model verification or ONNX errors
            # must not discard keyword hits or trigger an automatic download.
            status = "unavailable"
        else:
            status = "used"
            for (overlap, _, hit), similarity in zip(batch, similarities):
                hit["similarity"] = similarity
                threshold = .62 if overlap >= 2 else .70 if overlap else .78
                if not hit["score"] and similarity >= threshold:
                    related.append(hit)
    if cancelled and cancelled():
        raise ImaError("已停止查找资料。", "cancelled")
    lexical.sort(key=lambda hit: (-hit["score"], -hit["similarity"], len(hit["title"])))
    related.sort(key=lambda hit: -hit["similarity"])
    return lexical + related[:_VECTOR_HITS], status


def find_titles(libraries, query: str, cancelled=None, *, semantic=False, lookup_page=None) -> dict:
    """One bounded page per selected library. No document fetch or local index."""
    anchor, words = _title_query(query)
    literal = _literal_title(_title_aliases(query))
    ids = list(dict.fromkeys(lib["id"] for lib in libraries))
    if len(ids) > TITLE_BATCH:
        raise ImaError("请分批查找资料。", "query")
    if semantic and _can_expand(_title_aliases(query), words):
        anchor = _semantic_anchor(query, anchor)
    stop = threading.Event()

    def lookup(kb):
        if stop.is_set() or (cancelled and cancelled()):
            return None
        try:
            return (lookup_page or search)(kb, anchor)
        except ImaError as exc:
            if exc.code in ("missing", "changed", "auth", "restricted", "rate_limit", "quota"):
                stop.set()
                raise
            return exc

    matches = {}
    failed = cached = 0
    truncated = False
    with ThreadPoolExecutor(max_workers=_TITLE_WORKERS) as pool:
        for kb, batch in zip(ids, pool.map(lookup, ids)):
            if cancelled and cancelled():
                raise ImaError("已停止查找资料。", "cancelled")
            if batch is None:  # Another request in the batch raised a terminal error.
                continue
            if isinstance(batch, ImaError):
                failed += 1
                if failed == len(ids):
                    raise batch
                continue
            cached += int(batch.get("cached", False))
            truncated |= batch["more"]
            for item in batch["items"]:
                if item["kind"] != "file":
                    continue
                if semantic:
                    matches[kb, item["id"]] = dict(item, kb_id=kb, snippet="")
                else:
                    score = _title_score(item["title"], words)
                    if score and (not literal or score >= 2):
                        matches[kb, item["id"]] = dict(item, kb_id=kb, snippet="", score=score)
    if semantic:
        items, status = rank_titles(query, matches.values(), cancelled)
    else:
        items = sorted(matches.values(), key=lambda x: (-x["score"], len(x["title"])))
    result = {"items": items[:100], "failed": failed, "truncated": truncated or len(items) > 100}
    if cached:
        result["cached"] = cached
    if semantic:
        result["semantic"] = status
    return result


def media(media_id: str) -> dict:
    """Short-lived PDF download grant. Do not log, cache or serialize to a client."""
    data = _post("get_media_info", media_id=media_id)
    if str(data.get("media_type")) != "1":
        raise ImaError("按页核对仅支持 PDF，请在 ima 客户端查看该资料。", "unsupported")
    info = data.get("url_info")
    if not isinstance(info, dict) or not info.get("url"):
        raise ImaError("当前资料未提供原件访问权限，请在 ima 客户端查看。", "restricted")
    url = info["url"]
    if not isinstance(url, str) or not re.fullmatch(r"[!-~]+", url) or "\\" in url:
        raise _malformed()
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.port not in (None, 443) or parts.username is not None
                or not (parts.hostname or "").endswith((".ima.myqcloud.com", ".ima.qq.com"))):
            raise _malformed()
    except ValueError:
        raise _malformed() from None
    headers = info.get("headers") or {}
    if not isinstance(headers, dict):
        raise _malformed()
    # Some PDFs carry an empty X-IMA-Resource-Category.
    allowed = {k: v for k, v in headers.items() if k.lower() in MEDIA_HEADERS and v != ""}
    if not all(isinstance(v, str) and re.fullmatch(r"[ -~]{1,8192}", v) for v in allowed.values()):
        raise _malformed()
    return {"url": url, "headers": allowed}

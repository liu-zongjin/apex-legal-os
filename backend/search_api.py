"""Optional web-search providers and their private local configuration.

Only fixed, documented HTTPS endpoints are supported.  Search responses are
kept in memory for the current request; credentials never enter API payloads.
"""
from __future__ import annotations

import json
import hashlib
import math
import os
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import ai_config


PROVIDERS = {
    'yuanbao': {
        'name': '元宝搜索', 'caption': '腾讯云 · 中文网页与权威信源',
        'url': 'https://api.wsa.cloud.tencent.com/SearchPro',
        'env': 'TENCENTCLOUD_WSA_APIKEY',
    },
    'bocha': {
        'name': '博查搜索', 'caption': '博查开放平台 · 中文网页搜索',
        'url': 'https://api.bochaai.com/v1/web-search',
        'env': 'BOCHA_API_KEY',
    },
    'tavily': {
        'name': 'Tavily', 'caption': 'Tavily · 国际网页搜索',
        'url': 'https://api.tavily.com/search',
        'env': 'TAVILY_API_KEY',
    },
}
LOCK = threading.RLock()
TEST_RESULTS = {}
USAGE_CACHE = {}
USAGE_CACHE_SECONDS = 300


class SearchServiceError(Exception):
    """A deliberately sanitized message safe to show in the interface."""


def _path() -> Path:
    return ai_config.configuration_directory() / 'local_search_engine_config.json'


def _read() -> dict:
    path = _path()
    if not path.exists():
        return {'selected': 'builtin', 'keys': {}, 'visibility': {}}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValueError('搜索引擎配置无法读取，请检查本机配置文件') from exc
    if not isinstance(data, dict) or not isinstance(data.get('keys', {}), dict):
        raise ValueError('搜索引擎配置格式不正确')
    selected = data.get('selected', 'builtin')
    return {'selected': selected if selected in PROVIDERS or selected == 'builtin' else 'builtin',
            'keys': {k: v for k, v in data.get('keys', {}).items()
                     if k in PROVIDERS and isinstance(v, str)},
            'visibility': {k: v for k, v in (data.get('visibility') or {}).items()
                           if k in PROVIDERS and isinstance(v, bool)} if isinstance(data.get('visibility', {}), dict) else {}}


def _write(data: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix='.local_search_engine.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write('\n')
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary_name, 0o600)
        os.replace(temporary_name, path)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)


def _key(data: dict, provider_id: str) -> str:
    return str(os.environ.get(PROVIDERS[provider_id]['env']) or data['keys'].get(provider_id) or '').strip()


def _masked(key: str) -> str:
    if not key:
        return ''
    return '••••••••' if len(key) <= 8 else key[:3] + '••••••••' + key[-4:]


def public_config() -> dict:
    with LOCK:
        data = _read()
        return {'selected': data['selected'], 'providers': [
            {'id': identifier, 'name': item['name'], 'caption': item['caption'],
             'configured': bool(_key(data, identifier)), 'key_masked': _masked(_key(data, identifier)),
             'show_in_ai': data['visibility'].get(identifier, True),
             'managed_key': bool(os.environ.get(item['env'])), 'test': TEST_RESULTS.get(identifier)}
            for identifier, item in PROVIDERS.items()]}


def save_provider(provider_id: str, *, api_key: str | None = None,
                  clear_key: bool = False, enable: bool = False, show_in_ai: bool | None = None) -> dict:
    if provider_id not in PROVIDERS:
        raise ValueError('未找到该搜索服务')
    if api_key is not None and (not isinstance(api_key, str) or len(api_key) > 4096 or
                                any(ord(char) < 33 for char in api_key.strip())):
        raise ValueError('密钥格式不正确，请复制完整密钥且不要包含空格')
    with LOCK:
        data = _read()
        if os.environ.get(PROVIDERS[provider_id]['env']) and (clear_key or (api_key or '').strip()):
            raise ValueError('此密钥由系统环境变量管理，不能在页面中修改')
        if clear_key:
            data['keys'].pop(provider_id, None)
            if data['selected'] == provider_id:
                data['selected'] = 'builtin'
        elif api_key and api_key.strip():
            data['keys'][provider_id] = api_key.strip()
        if show_in_ai is not None:
            data['visibility'][provider_id] = show_in_ai
            if not show_in_ai and data['selected'] == provider_id:
                data['selected'] = 'builtin'
        if enable:
            if not _key(data, provider_id):
                raise ValueError('请先填写并保存 API 密钥')
            data['selected'] = provider_id
            data['visibility'][provider_id] = True
        _write(data)
        if clear_key or (api_key or '').strip():
            TEST_RESULTS.pop(provider_id, None)
            USAGE_CACHE.pop(provider_id, None)
        return public_config()


def select(provider_id: str) -> dict:
    with LOCK:
        data = _read()
        if provider_id != 'builtin' and provider_id not in PROVIDERS:
            raise ValueError('未找到该搜索服务')
        if provider_id != 'builtin' and not _key(data, provider_id):
            raise ValueError('请先配置此搜索服务的密钥')
        if provider_id != 'builtin' and not data['visibility'].get(provider_id, True):
            raise ValueError('请先在搜索引擎 API 设置中显示此服务')
        data['selected'] = provider_id
        _write(data)
        return public_config()


def selected_provider(override: str | None = None):
    with LOCK:
        data = _read()
        identifier = override if override is not None else data['selected']
        if identifier == 'builtin':
            return None
        if identifier not in PROVIDERS:
            raise ValueError('未找到该搜索服务')
        key = _key(data, identifier)
        if not key or not data['visibility'].get(identifier, True):
            raise ValueError(f"{PROVIDERS[identifier]['name']}当前不可用")
        return identifier, key


def provider_key(provider_id: str) -> str:
    if provider_id not in PROVIDERS:
        raise ValueError('未找到该搜索服务')
    with LOCK:
        return _key(_read(), provider_id)


async def provider_usage(client: httpx.AsyncClient, provider_id: str) -> dict:
    """Read supported provider quotas without exposing credentials or guessing counts."""
    if provider_id not in PROVIDERS:
        raise ValueError('未找到该搜索服务')
    key = provider_key(provider_id)
    if not key:
        return {'status': 'not_configured'}
    if provider_id == 'yuanbao':
        return {'status': 'console', 'message': '免费额度请在腾讯云控制台查看'}
    signature = hashlib.sha256(key.encode('utf-8')).hexdigest()
    now = time.monotonic()
    with LOCK:
        cached = USAGE_CACHE.get(provider_id)
        if cached and cached['signature'] == signature and now < cached['expires']:
            return dict(cached['value'])
    endpoint = ('https://api.tavily.com/usage' if provider_id == 'tavily'
                else 'https://api.bochaai.com/v1/fund/remaining')
    try:
        response = await client.get(endpoint, headers={'Authorization': 'Bearer ' + key}, timeout=8)
        response.raise_for_status()
        if len(response.content) > 100_000:
            raise ValueError('响应过大')
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError('响应格式不正确')
        if provider_id == 'tavily':
            account = data.get('account')
            if not isinstance(account, dict):
                raise ValueError('响应缺少账户用量')
            limit, used = account.get('plan_limit'), account.get('plan_usage')
            if any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in (limit, used)):
                raise ValueError('响应缺少套餐额度')
            value = {'status': 'ok', 'kind': 'credits', 'remaining': max(0, limit - used)}
            key_data = data.get('key')
            if isinstance(key_data, dict):
                key_limit, key_used = key_data.get('limit'), key_data.get('usage')
                if all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in (key_limit, key_used)):
                    value['key_remaining'] = max(0, key_limit - key_used)
        else:
            payload = data.get('data')
            amount = payload.get('remaining') if isinstance(payload, dict) else None
            if data.get('success') is False or isinstance(amount, bool):
                raise ValueError('余额不可用')
            amount = float(amount)
            if not math.isfinite(amount) or abs(amount) > 1_000_000_000:
                raise ValueError('余额格式不正确')
            value = {'status': 'ok', 'kind': 'balance_cny', 'remaining': round(amount, 2)}
        value['checked_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
        cache_seconds = USAGE_CACHE_SECONDS
    except (httpx.HTTPError, ValueError, TypeError, OverflowError):
        value = {'status': 'unavailable', 'message': '暂时无法读取，请到服务商控制台查看'}
        cache_seconds = 60
    with LOCK:
        USAGE_CACHE[provider_id] = {'signature': signature, 'expires': now + cache_seconds, 'value': dict(value)}
    return value


def _safe_url(value) -> str:
    if not isinstance(value, str) or len(value) > 4096:
        return ''
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            return ''
        return value
    except ValueError:
        return ''


def _yuanbao_pages(data):
    response = data.get('Response')
    if not isinstance(response, dict):
        raise SearchServiceError('服务响应格式不正确')
    if response.get('Error'):
        error = response.get('Error')
        code = str(error.get('Code') or '') if isinstance(error, dict) else ''
        message = {'UnauthorizedOperation': '密钥无效或无权限', 'ResourceNotFound': '搜索服务尚未开通',
                   'ResourceUnavailable': '服务不可用，请检查账户状态',
                   'RequestLimitExceeded': '请求过于频繁，请稍后重试'}.get(code, '服务返回错误，请检查账户和服务状态')
        raise SearchServiceError(message)
    pages = response.get('Pages')
    if not isinstance(pages, list):
        raise SearchServiceError('服务响应格式不正确')
    result = []
    for raw in pages[:50]:
        try:
            item = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            continue
        if isinstance(item, dict):
            result.append((item.get('title'), item.get('url'), item.get('content') or item.get('passage')))
    return result


def _bocha_pages(data):
    if data.get('code') not in (None, 0, 200):
        raise SearchServiceError('服务返回错误，请检查密钥、余额和服务状态')
    payload = data.get('data', data)
    pages = payload.get('webPages') if isinstance(payload, dict) else None
    items = pages.get('value') if isinstance(pages, dict) else None
    if not isinstance(items, list):
        raise SearchServiceError('服务响应格式不正确')
    return [(x.get('name'), x.get('url'), x.get('summary') or x.get('snippet'))
            for x in items[:50] if isinstance(x, dict)]


def _tavily_pages(data):
    items = data.get('results')
    if not isinstance(items, list):
        raise SearchServiceError('服务响应格式不正确')
    return [(x.get('title'), x.get('url'), x.get('content'))
            for x in items[:50] if isinstance(x, dict)]


async def search(client: httpx.AsyncClient, provider_id: str, api_key: str, query: str):
    """Return bounded title/URL/snippet tuples, never the raw provider response."""
    if provider_id not in PROVIDERS or not api_key:
        raise SearchServiceError('请先配置搜索服务密钥')
    query = str(query or '').strip()[:240]
    if not query:
        raise SearchServiceError('搜索词为空')
    payload = ({'Query': query} if provider_id == 'yuanbao' else
               {'query': query, 'count': 8, 'summary': False} if provider_id == 'bocha' else
               {'query': query, 'search_depth': 'basic', 'max_results': 8,
                'include_answer': False, 'include_raw_content': False})
    try:
        response = await client.post(PROVIDERS[provider_id]['url'],
                                     headers={'Authorization': 'Bearer ' + api_key, 'Content-Type': 'application/json'},
                                     json=payload, timeout=12)
        if response.status_code in (401, 403):
            raise SearchServiceError('密钥无效或无权限，请检查密钥和服务开通状态')
        if response.status_code == 429:
            raise SearchServiceError('请求过于频繁，请稍后重试')
        if response.status_code >= 400:
            raise SearchServiceError(f'服务返回 {response.status_code}，请检查账户和额度')
        if len(response.content) > 2_000_000:
            raise SearchServiceError('服务返回的数据过大')
        data = response.json()
        if not isinstance(data, dict):
            raise SearchServiceError('服务响应格式不正确')
        items = {'yuanbao': _yuanbao_pages, 'bocha': _bocha_pages, 'tavily': _tavily_pages}[provider_id](data)
    except SearchServiceError:
        raise
    except (httpx.HTTPError, ValueError, TypeError):
        raise SearchServiceError('连接失败或响应无法读取，请检查网络和服务状态') from None
    result = []
    for title, url, snippet in items:
        url = _safe_url(url)
        if url and isinstance(title, str) and title.strip():
            result.append((title.strip()[:500], url, str(snippet or '')[:4000]))
    return result

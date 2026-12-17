"""Model + transport capabilities, with explicit custom and provider metadata."""
import hashlib
import re
import time
from urllib.parse import urlsplit, urlunsplit

from . import ai_catalog, ai_config, ai_custom

_DISCOVERED = {}
_GO_ROUTES = {
    **dict.fromkeys(ai_config.GO_CHAT_ENDPOINTS, 'chat-completions'),
    'https://opencode.ai/zen/go/v1/responses': 'responses',
    'https://opencode.ai/inference/go/openai/v1/responses': 'responses',
    'https://opencode.ai/inference/go/anthropic/v1/messages': 'messages',
}


def document_model(model=''):
    """Resolve the provider that can actually receive document pages."""
    selected = ai_config.request_model_id(model)
    if selected not in ai_config.ALLOWED_MODELS:
        selected = ai_config.effective_default_model()
    if selected == 'workbuddy':
        from .ai_client import fallback_model
        return fallback_model()
    return selected


def has_image_input(messages):
    return any(isinstance(message.get('content'), list) and any(
        isinstance(part, dict) and part.get('type') in {'image_url', 'input_image'}
        for part in message['content']) for message in messages)


def image_input(model):
    model = ai_config.canonical_model_id(model)
    provider, _, name = model.partition(':')
    if provider.startswith('custom_'):
        item = ai_custom.find(provider)
        if item and name in item.get('vision_models', []):
            return True
    name = (name or model).lower()
    # Verified provider/model interfaces, not a blanket “all new models” guess.
    if model == 'deepseek-flash':
        return True
    if provider == 'qianwen':
        base = re.sub(r'-(?:\d{4}-\d{2}-\d{2}|\d{4})$', '', name)
        return base in {'qwen4-max', 'qwen4-35b-a3b', 'qwen3.8-flash', 'qwen3.8-max', 'qwen3.7-plus',
                        'qwen3.7-max', 'qwen3.7-flash', 'qwen3.6-plus', 'qwen3.6-flash',
                        'qwen3.5-plus', 'qwen3.5-flash'}
    if provider == 'doubao' and re.match(r'doubao-seed-2[.-][01]', name):
        return True
    if re.search(r'(?:^|/)(?:pro/)?(?:kimi-k2\.[56]|qwen[^/]*-vl|glm-4\.[15]v)', name, re.I):
        return True
    if provider.startswith('custom_'):
        item = ai_custom.find(provider)
        host = urlsplit(item['api_url']).hostname if item else ''
        if host == 'api.openai.com' and re.match(r'gpt-(?:4o|4\.1|5(?:[.-]|$)|6(?:[.-]|$))', name):
            return True
        if host in {'api.moonshot.cn', 'api.moonshot.ai', 'api.kimi.ai'} and name in {'kimi-k2.5', 'kimi-k2.6'}:
            return True
    return False


async def resolve_image_input(model):
    model = document_model(model)
    if image_input(model):
        return True
    # Compatible gateways can advertise a capability even for unknown/new model
    # IDs. Probe metadata only, never send a paid image or business material.
    from .ai_client import api_config
    from .ai_transport import ai_http_client
    import httpx
    cached = None
    try:
        url, key, real = api_config(model)
        if not key or model.startswith('qianwen:'):
            return False
        revision = hashlib.sha256(('\0'.join((model, url, key, real))).encode()).hexdigest()
        cached = _DISCOVERED.get(revision)
        if cached and time.monotonic() - cached[0] < 900:
            return cached[1]
        # Go publishes one anonymous model list across its protocol-specific APIs.
        # A user-defined endpoint must stay on its own origin.
        go_route = _GO_ROUTES.get(url.rstrip('/')) if model.startswith('opencode:') else None
        if model.startswith('opencode:') and url == ai_config.GO_GENERATE_BASE + real + ':generateContent':
            go_route = 'generate-content'
        if go_route:
            models_url, headers = ai_catalog.OPENCODE_MODELS, {}
        else:
            parsed = urlsplit(url)
            path = re.sub(r'/(?:chat/completions|responses)$', '', parsed.path.rstrip('/')) + '/models'
            models_url = urlunsplit((parsed.scheme, parsed.netloc, path, '', ''))
            headers = {'Authorization': 'Bearer ' + key}
        async with ai_http_client(timeout=httpx.Timeout(4.0)) as client:
            response = await client.get(models_url, headers=headers)
        if response.status_code != 200:
            return bool(cached and cached[1])
        data = response.json()
        entry = next((item for item in data.get('data', []) if isinstance(item, dict) and item.get('id') == real), None)
        if entry is None:
            return bool(cached and cached[1])
        routes = entry.get('api')
        if go_route and routes and (not isinstance(routes, dict) or go_route not in routes):
            return False
        architecture = entry.get('architecture') or {}
        inputs = entry.get('input_modalities') or architecture.get('input_modalities') or []
        modalities = entry.get('modalities') or {}
        if isinstance(modalities, dict):
            inputs = modalities.get('input') or inputs
        if go_route:
            formats = ('image', 'image/jpeg', 'image/png', 'image/webp', 'image/gif')
            supported = isinstance(inputs, list) and any(mime in inputs for mime in formats)
        else:
            supported = 'image' in inputs
        supported = supported or (entry.get('capabilities') or {}).get('vision') is True
        if len(_DISCOVERED) >= 128:
            _DISCOVERED.clear()
        _DISCOVERED[revision] = (time.monotonic(), supported)
        return supported
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return bool(cached and cached[1])

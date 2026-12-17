"""Discover chat models from built-in providers. Never send credentials to documentation sites."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import tempfile
import time

import httpx

from .ai_custom import REASONING_LEVELS

TTL = 30 * 60
RETRY = 5 * 60
CACHE_NAME = 'local_ai_catalog.json'
DEEPSEEK_TABLE = 'https://api-docs.deepseek.com/zh-cn/quick_start/pricing.md'
OPENCODE_MODELS = 'https://opencode.ai/inference/go/v1/models'
QIANWEN_TABLE = 'https://platform.qianwenai.com/docs/developer-guides/getting-started/text-generation-models.md'
PREFIX = {'deepseek': '', 'siliconflow': '', 'ark': 'doubao:', 'opencode': 'opencode:',
          'scnet': 'scnet:', 'qianwen': 'qianwen:'}
MAX_MODELS = 200
_pending = None

# All rates are per million tokens. OpenCode quotes USD, the Chinese
# DeepSeek table quotes CNY. Only the known weekday split is supported.
_PRICE_FIELDS = {'input', 'output', 'cache'}
_PEAK_RULE = {'when': {
    'utc_days': {'in': ['mon', 'tue', 'wed', 'thu', 'fri']},
    'any': [{'all': [{'utc_hours': {'gte': start}}, {'utc_hours': {'lt': end}}]}
            for start, end in [('01:00', '04:00'), ('06:00', '10:00')]],
}, 'factor': 2}


def is_retired_model(model):
    """Exclude the old connector alias and retired gateway models."""
    if not isinstance(model, str) or model.startswith('custom_'):
        return False
    if model.strip().lower() == 'workbuddy':
        return True
    return bool(re.search(r'^cc2api:|(?:^|[:/.])claude(?:[-./:]|$)', model.strip(), re.I))


def _valid_id(provider, name):
    if provider not in PREFIX or is_retired_model(name):
        return False
    if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._/-]{0,119}', name):
        return False
    # Bare IDs and slash IDs route to different accounts. Never let metadata
    # claim another provider's namespace or reintroduce retired aliases.
    if provider == 'deepseek':
        return name.startswith('deepseek-') and '/' not in name and name != 'deepseek-v4-flash'
    if provider == 'siliconflow':
        return '/' in name and not name.startswith('custom_')
    if provider == 'qianwen':
        return bool(re.fullmatch(r'qwen[0-9]+(?:\.[0-9]+)?-(?:max|plus|flash|turbo|[0-9.]+[bt](?:-a[0-9.]+b)?)(?:-[0-9-]+)?', name))
    return not (provider == 'opencode' and name == 'deepseek-v4-flash')


def _label(value):
    if isinstance(value, str) and 0 < len(value) <= 120 and value.isprintable() and '<' not in value and '>' not in value:
        return value.strip()
    return ''


def _valid_rates(row):
    return all(type(row.get(k)) in (int, float) and 0 <= row[k] <= 1_000_000 for k in _PRICE_FIELDS)


def _valid_price(source, price):
    """Keep only numeric rates with a known unit and a supported pricing rule."""
    if not isinstance(price, dict) or not _valid_rates(price):
        return False
    if 'peak' in price:
        peak = price['peak']
        return (set(price) == _PRICE_FIELDS | {'peak'} and isinstance(peak, dict)
                and set(peak) == _PRICE_FIELDS and _valid_rates(peak))
    if source != 'opencode':
        return False
    if 'tiers' not in price:
        return set(price) == _PRICE_FIELDS
    tiers = price['tiers']
    if set(price) != _PRICE_FIELDS | {'tiers'} or not isinstance(tiers, list) or not 1 <= len(tiers) <= 8:
        return False
    previous = 0
    for tier in tiers:
        if (not isinstance(tier, dict) or set(tier) != _PRICE_FIELDS | {'above'} or not _valid_rates(tier)
                or type(tier['above']) is not int or not previous < tier['above'] <= 2**53 - 1):
            return False
        previous = tier['above']
    return True


def _deepseek_prices(rows, columns):
    if len(rows) != 6:
        return {}
    result = {}
    for name, index in columns.items():
        price = {'peak': {}}
        for (period, field), cells in rows.items():
            match = re.fullmatch(r'(\d{1,7}(?:\.\d{1,12})?)\s*元', cells[index])
            if match:
                (price['peak'] if period == '高峰时段' else price)[field] = float(match[1])
        if _valid_price('versions', price):
            result[name] = price
    return result


def deepseek_versions(text, prices=None):
    """Pair cells by column, not by position or the first date in a release note."""
    header = []
    versions, columns, rows = {}, {}, {}
    fields = {'百万tokens输入/（缓存命中）': 'cache', '百万tokens输入/（缓存未命中）': 'input',
              '百万tokens输出': 'output'}
    for line in text.splitlines():
        cells = [cell.strip(' `*') for cell in line.strip().strip('|').split('|')]
        if cells[0] == '模型':
            if versions:
                break
            rows.clear()
            header = [re.sub(r'\(\d+\)$', '', cell).strip(' `*') for cell in cells]
        if cells[0] == '模型版本' and len(cells) == len(header):
            for index, (name, version) in enumerate(zip(header, cells)):
                if _valid_id('deepseek', name) and re.fullmatch(r'DeepSeek-[A-Za-z0-9.-]{1,80}', version):
                    versions[name] = version.replace('-', ' ')
                    columns[name] = index
        if (len(cells) == len(header) and len(cells) > 3 and cells[0].startswith('价格')
                and cells[2] in ('空闲时段', '高峰时段')):
            field = fields.get(''.join(cells[1].split()))
            if field:
                rows[cells[2], field] = cells
    if prices is not None:
        prices.update(_deepseek_prices(rows, columns))
    return versions


def _opencode_price(cost):
    """Extract plain text rates, paired context overrides or the weekday multiplier."""
    def rates(input_row, output_row):
        if 'unit' in input_row or 'unit' in output_row:
            raise ValueError('nonstandard text pricing units')
        return {'input': input_row['price'], 'cache': input_row['cache']['read'], 'output': output_row['price']}

    try:
        prompt, completion = cost['text']['input'], cost['text']['output']
        price = rates(prompt, completion)
        inputs, outputs = prompt.get('overrides', []), completion.get('overrides', [])
        if (not isinstance(inputs, list) or not isinstance(outputs, list)
                or len(inputs) != len(outputs) or len(inputs) > 8):
            return None
        if inputs:
            price['tiers'] = []
            for left, right in zip(inputs, outputs):
                threshold = left['when']['context']['gt']
                if left['when'] != right['when'] or left['when'] != {'context': {'gt': threshold}}:
                    return None
                price['tiers'].append(dict(rates(left, right), above=threshold))
        if cost.get('multipliers'):
            if inputs or cost['multipliers'] != [_PEAK_RULE] or not _valid_rates(price):
                return None
            price['peak'] = {key: value * 2 for key, value in price.items()}
        return price if _valid_price('opencode', price) else None
    except (KeyError, TypeError, ValueError):
        # Missing or unfamiliar billing metadata cannot disable model discovery.
        return None


def qianwen_models(text):
    # Only general Qwen text/chat models. The same document also lists models
    # using audio, translation, specialty or third-party protocols.
    names = re.findall(r'^\s*\|\s*\[?`(qwen[\w.-]+)`', text, re.M)
    return {name: name.replace('qwen', 'Qwen', 1).replace('-', ' ', 1)
            .replace(' flash', ' Flash').replace(' plus', ' Plus').replace(' max', ' Max')
            for name in names if _valid_id('qianwen', name)}


def _valid_budget(value):
    return type(value) is int and 0 < value <= 262144


def _opencode_reasoning(name, item):
    """Select from known API families without reading URLs or SDKs from the catalog."""
    routes = item.get('api', {})
    if not isinstance(routes, dict):
        return None
    if name == 'grok-4.7':
        protocol = 'responses'
        if routes and protocol not in routes:
            return {'protocol': protocol, 'levels': [], 'toggle': False}
    elif not routes or 'chat-completions' in routes:
        protocol = 'chat'
    elif 'responses' in routes:
        protocol = 'responses'
    elif 'messages' in routes:
        protocol = 'messages'
    elif 'generate-content' in routes and '/' not in name:
        protocol = 'generate-content'
    else:
        return {'protocol': 'chat', 'levels': [], 'toggle': False}
    options = {'protocol': protocol, 'levels': [], 'toggle': False}
    capabilities = item.get('capabilities')
    info = capabilities.get('reasoning') if isinstance(capabilities, dict) else None
    if isinstance(info, dict) and info.get('supported') is False:
        return options
    if isinstance(info, dict) and info.get('supported') is True:
        effort = info.get('effort')
        if isinstance(effort, list):
            options['levels'] = [level for level in REASONING_LEVELS if level in effort]
        options['toggle'] = info.get('toggle') is True
        budget = info.get('budget')
        if protocol == 'messages' and isinstance(budget, dict) and _valid_budget(budget.get('max')):
            options['budget'] = budget['max']
    # Non-Chat protocols determine routing even when effort is not configurable.
    if protocol != 'chat' or options['levels'] or options['toggle']:
        return options
    return None


def _valid_reasoning(name, value):
    if not isinstance(value, dict) or set(value) - {'budget'} != {'protocol', 'levels', 'toggle'}:
        return False
    protocol = value['protocol']
    if protocol not in ('chat', 'responses', 'messages', 'generate-content') or (name == 'grok-4.7' and protocol != 'responses'):
        return False
    if 'budget' in value and (protocol != 'messages' or not _valid_budget(value['budget'])):
        return False
    if protocol == 'generate-content' and '/' in name:
        return False  # Unlike other Go APIs this model is one path component.
    levels = value['levels']
    return (type(value['toggle']) is bool and isinstance(levels, list)
            and levels == [level for level in REASONING_LEVELS if level in levels])


def reasoning_options(model):
    """None means no declaration. An explicit empty declaration disables local defaults."""
    from . import ai_config
    if not isinstance(model, str) or not model.startswith('opencode:'):
        return None
    name = model.partition(':')[2]
    return ai_config.catalog_cache.get('opencode', {}).get('reasoning', {}).get(name)


def api_models(provider, payload, key, prices=None, reasoning=None):
    result = {}
    data = payload.get('data') if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return result
    for item in data:
        if not isinstance(item, dict):
            continue
        name = item.get('id')
        if not _valid_id(provider, name) or (key and key in name):
            continue
        if provider == 'opencode' and item.get('type', 'chat') != 'chat':
            continue
        if item.get('domain') and item['domain'] not in ('LLM', 'VLM'):
            continue
        outputs = item.get('output_modalities')
        if outputs and (not isinstance(outputs, list) or 'text' not in outputs):
            continue
        if re.search(r'embed|rerank|(?:^|[-_/])(tts|asr|ocr|image|video|audio|whisper|speech|moderation)(?:[-_/]|$)', name, re.I):
            continue
        label = _label(item.get('display_name')) or _label(item.get('name'))
        if (key and key in label) or label == name:
            label = ''
        if provider == 'deepseek':
            label = label.replace('-', ' ')
        result[name] = label
        if provider == 'opencode' and prices is not None:
            price = _opencode_price(item.get('cost'))
            if price:
                prices[name] = price
        if provider == 'opencode' and reasoning is not None:
            options = _opencode_reasoning(name, item)
            if options:
                reasoning[name] = options
        if len(result) >= MAX_MODELS:
            break
    return result


def _scope(source):
    from . import ai_config as config
    provider = 'deepseek' if source == 'versions' else source
    url = getattr(config, provider.upper() + '_API_URL')
    key = '' if source in ('versions', 'qianwen') else getattr(config, provider.upper() + '_API_KEY')
    return hashlib.sha256((url + '\0' + key).encode()).hexdigest()


def load_cache(directory):
    try:
        saved = json.loads((directory / CACHE_NAME).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logging.warning('模型目录缓存无法读取，将使用内置模型')
        return {}
    result = {}
    for source in [*PREFIX, 'versions']:
        entry = saved.get(source) if isinstance(saved, dict) else None
        if not isinstance(entry, dict) or entry.get('scope') != _scope(source):
            continue
        models = entry.get('models')
        if not isinstance(models, dict) or not 0 < len(models) <= MAX_MODELS:
            continue
        # A mixed gateway cache can still contain other usable models while offline.
        models = {name: label for name, label in models.items() if not is_retired_model(name)}
        if not models or not isinstance(entry.get('at'), int) or entry['at'] > time.time():
            continue
        provider = 'deepseek' if source == 'versions' else source
        if all(_valid_id(provider, name) and (label == '' or _label(label)) for name, label in models.items()):
            result[source] = {'models': models, 'at': entry['at'], 'scope': entry['scope']}
            prices = entry.get('prices')
            if source in ('versions', 'opencode') and isinstance(prices, dict):
                result[source]['prices'] = {name: prices[name] for name in models
                                            if _valid_price(source, prices.get(name))}
            reasoning = entry.get('reasoning')
            if source == 'opencode' and isinstance(reasoning, dict):
                result[source]['reasoning'] = {name: reasoning[name] for name in models
                                               if _valid_reasoning(name, reasoning.get(name))}
    return result


def _save(directory, cache):
    directory.mkdir(parents=True, exist_ok=True)
    records = {s: {k: entry[k] for k in ('models', 'scope', 'at', 'prices', 'reasoning') if k in entry}
               for s, entry in cache.items() if entry.get('models')}
    fd, path = tempfile.mkstemp(dir=str(directory), prefix='.local_ai_catalog.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(records, stream, ensure_ascii=False)
        os.replace(path, directory / CACHE_NAME)
    finally:
        if os.path.exists(path):
            os.unlink(path)


def apply_cache():
    from . import ai_config as config
    prefs = config.load_ai_prefs()
    # An explicit choice must survive an offline restart, a rotated key, and
    # even a missing cache. Never fall across accounts merely due to discovery.
    pinned = {prefs['default_model'], *prefs['purpose_models'].values()}
    for group in config.ASK_MODEL_CATALOG:
        provider = group['id']
        if provider not in PREFIX:
            continue
        models = config.BUILTIN_MODELS[provider].copy()
        entry = config.catalog_cache.get(provider, {})
        discovered = entry.get('models', {}).copy()
        if provider == 'deepseek':
            # Prefer the current official snapshot table. An older cached
            # table can only fill in the date of a matching rolling name.
            versions = config.catalog_cache.get('versions', {})
            for name, version in versions.get('models', {}).items():
                api_name = discovered.get(name, '')
                if (not api_name or version.startswith(api_name + ' ') or
                        (not versions.get('error') and versions.get('at', 0) >= entry.get('at', 0))):
                    discovered[name] = version
        prefix = PREFIX[provider]
        for model in sorted(pinned - config.BUILTIN_IDS):
            if model.startswith(prefix) and _valid_id(provider, model[len(prefix):]):
                discovered.setdefault(model[len(prefix):], '')
        for name, label in discovered.items():
            model = PREFIX[provider] + name
            if not label and model in models:
                continue
            display = label or name
            if provider not in ('deepseek', 'qianwen'):
                display = group['name'] + '·' + display
            models[model] = display
        group['models'] = list(models.items())
    active = {model for group in config.ASK_MODEL_CATALOG for model, _ in group['models']}
    config.ALLOWED_MODELS.update(active)
    config.ALLOWED_MODELS.intersection_update(active)


def status(provider):
    from . import ai_config as config
    entries = [config.catalog_cache.get(provider)]
    if provider == 'deepseek':
        entries.append(config.catalog_cache.get('versions'))
    entries = [e for e in entries if e]
    if not entries:
        return None
    source = '官方公开目录（以账户权限为准）' if provider == 'opencode' else '模型列表 API'
    if provider == 'qianwen' or (provider == 'deepseek' and provider not in config.catalog_cache):
        source = '官方模型表'
    elif provider == 'deepseek' and len(entries) > 1:
        source = '官方 API 与模型表'
    return {'source': source,
            'updated_at': max(e.get('at', 0) for e in entries),
            'message': '，'.join(dict.fromkeys(e['error'] for e in entries if e.get('error')))}


async def _fetch(source, url, headers, key):
    async with httpx.AsyncClient(timeout=8, follow_redirects=False, trust_env=False) as client:
        async with client.stream('GET', url, headers=headers) as response:
            response.raise_for_status()
            content = bytearray()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > 2_000_000:
                    raise ValueError('model list too large')
    prices, reasoning = {}, {}
    if source == 'versions':
        models = deepseek_versions(content.decode('utf-8'), prices)
    elif source == 'qianwen':
        models = qianwen_models(content.decode('utf-8'))
    else:
        models = api_models(source, json.loads(content), key, prices, reasoning)
    return (models, prices, reasoning) if prices or reasoning else models


async def _refresh(definitions, force, cache):
    from . import ai_config as config
    now = int(time.time())

    async def update(source, url, key=''):
        entry = cache.get(source, {})
        if not force and (now - entry.get('retry_from', 0) < RETRY or
                          (not entry.get('error') and now - entry.get('at', 0) < TTL)):
            return
        headers = {}
        if key:
            headers = {'Authorization': 'Bearer ' + key}
        try:
            fetched = await asyncio.wait_for(_fetch(source, url, headers, key), timeout=10)
            models, prices, reasoning = fetched if isinstance(fetched, tuple) else (fetched, {}, {})
            if not models:
                raise ValueError('no chat models')
        except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
            target = '版本表' if source == 'versions' else '模型目录'
            error = target + '未更新，' + ('保留上次结果' if entry.get('models') else '沿用本地列表')
            return source, dict(entry, error=error, retry_from=now)
        record = {'models': models, 'at': now, 'scope': _scope(source)}
        if prices:
            record['prices'] = prices
        if reasoning:
            record['reasoning'] = reasoning
        return source, record

    jobs = []
    for provider in PREFIX:
        definition = definitions[provider]
        url = getattr(config, definition['url_name']).rstrip('/')
        official = {definition['default_url']}
        if provider == 'deepseek':
            official.add('https://api.deepseek.com/v1/chat/completions')
        if provider == 'opencode':
            official.update(config.GO_CHAT_ENDPOINTS)
        if url not in official:
            continue  # Never probe user-overridden gateways with an official credential.
        if provider == 'qianwen':
            jobs.append(update(provider, QIANWEN_TABLE))
            continue
        if provider == 'deepseek':
            jobs.append(update('versions', DEEPSEEK_TABLE))
        key = getattr(config, definition['key_name'])
        if provider == 'opencode' and key:
            # Go now publishes typed metadata separately from its chat URLs.
            jobs.append(update(provider, OPENCODE_MODELS))
        elif key:
            models_url = re.sub(r'/chat/completions$', '/models', url)
            if provider == 'siliconflow':
                models_url += '?type=text&sub_type=chat'
            jobs.append(update(provider, models_url, key))

    changes = [item for item in await asyncio.gather(*jobs) if item]
    if not changes or cache is not config.catalog_cache:
        return  # Settings changed while the network requests were in flight.
    cache.update(changes)
    apply_cache()
    if any('error' not in entry for _, entry in changes):
        try:
            _save(config.configuration_directory(), cache)
        except OSError:
            logging.warning('无法写入模型目录缓存，更新仅在本次运行有效')
            for _, entry in changes:
                entry['error'] = '缓存未保存，更新仅本次运行有效'


async def sync(definitions, force=False):
    global _pending
    from . import ai_config as config
    cache = config.catalog_cache
    if _pending and _pending[0] is cache and not _pending[2].done():
        _, forced, task = _pending
        await asyncio.shield(task)
        if not force or forced or cache is not config.catalog_cache:
            return
    if not _pending or _pending[0] is not cache or _pending[2].done():
        _pending = (cache, force, asyncio.create_task(_refresh(definitions, force, cache)))
    await asyncio.shield(_pending[2])

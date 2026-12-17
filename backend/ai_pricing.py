"""Estimate one foreground question from its individual provider requests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import ai_config
from .legal_deadlines import _HOLIDAY_SCHEDULES

_BEIJING = timezone(timedelta(hours=8))


def _rates(input_price, cached, output, *, double_peak=False):
    result = dict(input=input_price, cache=cached, output=output)
    if double_peak:
        result['peak'] = {key: value * 2 for key, value in result.items()}
    return result


# Offline prices per million tokens, verified 2026-12-17. Use the existing
# catalog refresh when available. Gateway and direct accounts have distinct rates.
# https://api-docs.deepseek.com/zh-cn/quick_start/pricing.md
# https://opencode.ai/inference/go/v1/models
# https://platform.qianwenai.com/docs/developer-guides/getting-started/pricing
# https://www.siliconflow.cn/pricing
# https://docs.volcengine.com/docs/ark/model-pricing?lang=zh
_OFFLINE = {
    'deepseek-flash': _rates(1, .02, 4, double_peak=True),
    'deepseek-v4-pro': _rates(4.5, .15, 13.5, double_peak=True),
    'opencode:deepseek-v4.1-flash': _rates(.15, .003, .6, double_peak=True),
    'opencode:deepseek-v4-pro': _rates(.66, .022, 1.98, double_peak=True),
    'opencode:kimi-k3': _rates(3, .3, 15),
    'opencode:qwen3.8-max': _rates(2, .25, 6),
    'opencode:qwen3.8-flash': _rates(.15, .016, .47),
    'qianwen:qwen3.8-flash': _rates(.8, .1, 2.7),
    'qianwen:qwen3.7-plus': {**_rates(2, .4, 8), 'tiers': [
        dict(above=256000, **_rates(6, 1.2, 24))]},
    'qianwen:qwen3.8-max': _rates(12, 1.5, 36),
    'qianwen:qwen4-max': _rates(10, .5, 30),
    'qianwen:qwen4-max-preview': _rates(10, .5, 30),
    'doubao:doubao-seed-2-1-pro-260915': _rates(6, 1.2, 30),
    'doubao:doubao-seed-2-1-lite-260915': _rates(.8, .16, 2.7),
    'deepseek-ai/DeepSeek-V3.2': _rates(4, .4, 6),
    'Pro/deepseek-ai/DeepSeek-V3.2': _rates(4, .4, 6),
    'deepseek-ai/DeepSeek-V4-Pro': _rates(12, 1, 24),
    'deepseek-ai/DeepSeek-V4.1-Flash': _rates(1, .02, 4, double_peak=True),
}


def _price(model, prompt, started):
    model = ai_config.canonical_model_id(model)
    if model == 'deepseek-v4-flash-vision-exp':
        model = 'deepseek-flash'
    provider, _, name = model.partition(':')
    if provider == 'opencode':
        endpoint, host, source = ai_config.OPENCODE_API_URL, 'opencode.ai', 'opencode'
    elif model.startswith('deepseek-') and '/' not in model:
        endpoint, host, source = ai_config.DEEPSEEK_API_URL, 'api.deepseek.com', 'versions'
        name = model
    elif provider == 'qianwen':
        endpoint, host, source = ai_config.QIANWEN_API_URL, 'maas.qianwenaiapi.com', ''
    elif provider == 'doubao':
        endpoint, host, source = ai_config.ARK_API_URL, 'ark.cn-beijing.volces.com', ''
    elif '/' in model and ':' not in model:
        endpoint, host, source = ai_config.SILICONFLOW_API_URL, 'api.siliconflow.cn', ''
    else:
        return None
    if not endpoint.startswith('https://' + host + '/'):
        return None  # An alternate gateway may use a different price for the same ID.
    catalog = ai_config.catalog_cache.get(source, {}).get('prices', {}) if source else {}
    rate = catalog.get(name)
    if not rate and model == 'opencode:deepseek-flash':
        model = 'opencode:deepseek-v4.1-flash'
        rate = catalog.get('deepseek-v4.1-flash')
    rate = rate or _OFFLINE.get(model)
    if not rate:
        return None
    for tier in rate.get('tiers', ()):
        if prompt > tier['above']:
            rate = tier
    if 'peak' in rate:
        when = datetime.fromtimestamp(started, _BEIJING) if started else datetime.now(_BEIJING)
        peak = when.weekday() < 5 and (9 <= when.hour < 12 or 14 <= when.hour < 18)
        if source == 'versions':
            holidays, _ = _HOLIDAY_SCHEDULES.get(when.year, ((), ()))
            peak = peak and not any(start <= when.strftime('%m-%d') <= end for start, end in holidays)
        elif host == 'api.siliconflow.cn':
            peak = not 2 <= when.hour < 8
        if peak:
            rate = rate['peak']
    return rate


def estimate(attempts):
    """Only numbers and fixed currency codes leave the meter. Never add unlike currencies."""
    amounts = {}
    result = dict(requests=len(attempts), amounts=amounts, prompt_tokens=0, completion_tokens=0,
                  cached_prompt_tokens=0, running=0, estimated=0, unpriced=0, failed=0,
                  images=0, cache_unknown=0, subscription=0, list_usd=0, reported_costs=0,
                  list_pricing=0)
    for item in attempts:
        status = item['status']
        if status == 'failed':
            result['failed'] += 1
            continue
        prompt, output = item['prompt_tokens'], item['completion_tokens']
        cached = item.get('cached_prompt_tokens', 0)
        result['prompt_tokens'] += prompt
        result['completion_tokens'] += output
        result['cached_prompt_tokens'] += cached
        result['running'] += status == 'running'
        result['estimated'] += status != 'reported'
        model = item['model']
        gateway = model.startswith('opencode:')
        currency = 'USD' if gateway else 'CNY'
        if gateway and 'provider_cost_usd' in item:
            amount = item['provider_cost_usd']
            result['reported_costs'] += not item.get('provider_estimated')
            if item.get('billing_source') in ('go', 'go-plus'):
                result['subscription'] += 1
                result['list_usd'] += item.get('list_cost_usd', 0)
        elif gateway and 'list_cost_usd' in item:
            result['list_pricing'] += 1
            amount = item['list_cost_usd']
        else:
            rate = _price(model, prompt, item.get('started_at'))
            if not rate:
                result['unpriced'] += 1
                continue
            result['list_pricing'] += gateway
            result['images'] += bool(item.get('images'))
            cached_price = rate.get('cache', rate['input'])
            if prompt and cached_price != rate['input'] and 'cached_prompt_tokens' not in item:
                result['cache_unknown'] += 1
            amount = ((prompt - cached) * rate['input'] + cached * cached_price
                      + output * rate['output']) / 1_000_000
        amounts[currency] = amounts.get(currency, 0) + amount
    return result

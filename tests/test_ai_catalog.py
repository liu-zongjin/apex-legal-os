"""Official text prices share the existing anonymous model-list requests."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend import ai_catalog, ai_config


_TABLE = """| 模型 | 模型 | 模型 | deepseek-v4-pro | deepseek-flash(1) |
| 模型版本 | 模型版本 | 模型版本 | DeepSeek-V4-Pro-0813 | DeepSeek-V4.1-Flash-1214 |
| 价格(2) | 百万tokens输入 / （缓存命中） | 空闲时段 | 0.15元 | 0.02元 |
| 价格(2) | 百万tokens输入 / （缓存命中） | 高峰时段 | 0.30元 | 0.04元 |
| 价格(2) | 百万tokens输入 / （缓存未命中） | 空闲时段 | 4.5元 | 1元 |
| 价格(2) | 百万tokens输入 / （缓存未命中） | 高峰时段 | 9元 | 2元 |
| 价格(2) | 百万tokens输出 | 空闲时段 | 13.5元 | 4元 |
| 价格(2) | 百万tokens输出 | 高峰时段 | 27元 | 8元 |
"""


def _gateway(**kwargs):
    return {'text': {'input': {'price': .15, 'cache': {'read': .003, 'write': .25}},
                     'output': {'price': .6}}, **kwargs}


class CatalogPricingTests(unittest.IsolatedAsyncioTestCase):
    def test_reordered_columns_and_unknown_units_do_not_corrupt_sibling_prices(self):
        prices = {}
        versions = ai_catalog.deepseek_versions(_TABLE.replace('27元', '$27'), prices)
        self.assertEqual(set(versions), {'deepseek-flash', 'deepseek-v4-pro'})
        self.assertEqual(prices, {'deepseek-flash': {'input': 1, 'cache': .02, 'output': 4,
                                                      'peak': {'input': 2, 'cache': .04, 'output': 8}}})

    def test_context_thresholds_must_match_and_other_metadata_is_not_persisted(self):
        tiered = _gateway()
        tiered['text']['input']['overrides'] = [
            {'when': {'context': {'gt': 256000}}, 'price': .45, 'cache': {'read': .009}}]
        tiered['text']['output']['overrides'] = [{'when': {'context': {'gt': 256000}}, 'price': 1.8}]
        self.assertEqual(ai_catalog._opencode_price(tiered),
                         {'input': .15, 'cache': .003, 'output': .6,
                          'tiers': [{'above': 256000, 'input': .45, 'cache': .009, 'output': 1.8}]})
        tiered['text']['output']['overrides'][0]['when']['context']['gt'] = 128000
        self.assertIsNone(ai_catalog._opencode_price(tiered))

    def test_bad_or_unsupported_pricing_never_disables_the_model(self):
        for value in (True, float('nan'), -1, float('inf'), '4.2', {'secret': 'example'}):
            cost = _gateway()
            cost['text']['input']['price'] = value
            prices = {}
            models = ai_catalog.api_models('opencode', {'data': [{'id': 'test', 'cost': cost}]}, '', prices)
            self.assertIn('test', models)
            self.assertFalse(prices)
        self.assertIsNone(ai_catalog._opencode_price(_gateway(multipliers=[{'factor': 2}])))
        cost = _gateway()
        cost['text']['input']['unit'] = 'character'
        self.assertIsNone(ai_catalog._opencode_price(cost))

    async def test_refresh_reuses_public_calls_and_validates_offline_cache(self):
        rules = [{'when': {'utc_days': {'in': ['mon', 'tue', 'wed', 'thu', 'fri']}, 'any': [
            {'all': [{'utc_hours': {'gte': '01:00'}}, {'utc_hours': {'lt': '04:00'}}]},
            {'all': [{'utc_hours': {'gte': '06:00'}}, {'utc_hours': {'lt': '10:00'}}]},
        ]}, 'factor': 2}]
        seen = []

        def handler(request):
            seen.append(str(request.url))
            self.assertNotIn('Authorization', request.headers)
            if seen[-1] == ai_catalog.DEEPSEEK_TABLE:
                return httpx.Response(200, text=_TABLE)
            self.assertEqual(seen[-1], ai_catalog.OPENCODE_MODELS)
            return httpx.Response(200, json={'data': [
                {'id': 'deepseek-v4.1-flash', 'cost': _gateway(multipliers=rules, ignored='ignored-value')},
                {'id': 'other', 'cost': _gateway()},
                {'id': 'unsupported', 'type': 'audio', 'cost': _gateway()}]})

        client = httpx.AsyncClient
        definitions = {p: {'default_url': getattr(ai_config, p.upper() + '_API_URL'),
                           'url_name': p.upper() + '_API_URL', 'key_name': p.upper() + '_API_KEY'}
                       for p in ('deepseek', 'opencode')}
        cache = {}
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(ai_config, 'configuration_directory', return_value=Path(tmp)), \
             patch.object(ai_config, 'catalog_cache', cache), \
             patch.object(ai_config, 'OPENCODE_API_KEY', 'fixture-oc-key'), \
             patch.object(ai_config, 'DEEPSEEK_API_KEY', ''), \
             patch.object(ai_catalog, 'PREFIX', {'opencode': 'opencode:', 'deepseek': ''}), \
             patch.object(ai_catalog, 'apply_cache'), \
             patch.object(httpx, 'AsyncClient', lambda **kw: client(transport=httpx.MockTransport(handler))):
            await ai_catalog._refresh(definitions, False, cache)
            await ai_catalog._refresh(definitions, False, cache)
            self.assertCountEqual(seen, [ai_catalog.DEEPSEEK_TABLE, ai_catalog.OPENCODE_MODELS])
            offline = ai_catalog.load_cache(Path(tmp))
            self.assertEqual(offline, cache)
            self.assertEqual(offline['versions']['prices']['deepseek-v4-pro']['peak']['output'], 27)
            self.assertEqual(offline['opencode']['prices']['deepseek-v4.1-flash']['peak'],
                             {'input': .3, 'cache': .006, 'output': 1.2})
            path = Path(tmp) / ai_catalog.CACHE_NAME
            raw = path.read_text(encoding='utf-8')
            for forbidden in ('unsupported', 'ignored-value', 'fixture-oc-key'):
                self.assertNotIn(forbidden, raw)
            offline['opencode']['prices']['other']['extra'] = 'unexpected'
            offline['opencode']['prices']['absent'] = offline['opencode']['prices']['deepseek-v4.1-flash']
            path.write_text(json.dumps(offline), encoding='utf-8')
            validated = ai_catalog.load_cache(Path(tmp))['opencode']
            self.assertEqual(set(validated['prices']), {'deepseek-v4.1-flash'})
            self.assertIn('other', validated['models'])

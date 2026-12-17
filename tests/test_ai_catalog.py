"""Text pricing and reasoning metadata share the existing anonymous catalog requests."""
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
    def test_reasoning_controls_respect_transport_and_explicit_opt_out(self):
        options = {}
        advertised = {'reasoning': {'supported': True, 'effort': ['none', 'high']}}
        routes = {'responses': {}, 'chat-completions': {}, 'messages': {}}
        items = [
            {'id': 'grok-4.7', 'api': routes, 'capabilities': advertised},
            {'id': 'multi', 'api': routes, 'capabilities': advertised},
            {'id': 'other-responses', 'api': {'responses': {}}, 'capabilities': advertised},
            {'id': 'messages-only', 'api': {'messages': {}}, 'capabilities': advertised},
            {'id': 'messages-unknown', 'api': {'messages': {}}},
            {'id': 'gemini-example', 'api': {'generate-content': {}, 'interactions': {}}, 'capabilities': advertised},
            {'id': 'bad/path', 'api': {'generate-content': {}}, 'capabilities': advertised},
            {'id': 'unusable', 'api': {'unknown': {}}, 'capabilities': advertised},
            {'id': 'toggle', 'capabilities': {'reasoning': {'supported': True, 'toggle': True}}},
            {'id': 'off', 'capabilities': {'reasoning': {'supported': False, 'toggle': True}}},
            {'id': 'unknown', 'capabilities': {'reasoning': {'supported': True}}},
            {'id': 'malformed', 'capabilities': {'reasoning': {'supported': True, 'effort': 'high', 'toggle': 1}}},
            {'id': 'missing'},
        ]
        models = ai_catalog.api_models('opencode', {'data': items}, '', reasoning=options)
        self.assertEqual(len(models), len(items))
        blocked = {'protocol': 'chat', 'levels': [], 'toggle': False}
        self.assertEqual(options, {
            'grok-4.7': {'protocol': 'responses', 'levels': ['none', 'high'], 'toggle': False},
            'multi': {'protocol': 'chat', 'levels': ['none', 'high'], 'toggle': False},
            'other-responses': {'protocol': 'responses', 'levels': ['none', 'high'], 'toggle': False},
            'messages-only': {'protocol': 'messages', 'levels': ['none', 'high'], 'toggle': False},
            'messages-unknown': {'protocol': 'messages', 'levels': [], 'toggle': False},
            'gemini-example': {'protocol':'generate-content','levels':['none','high'],'toggle':False},
            'bad/path': blocked, 'unusable': blocked, 'off': blocked,
            'toggle': {'protocol': 'chat', 'levels': [], 'toggle': True},
        })

    def test_only_messages_accepts_a_bounded_integer_budget(self):
        for api, value in [('messages', 0), ('messages', '4096'), ('messages', 262145),
                           ('messages', True), ('responses', 4096), ('chat-completions', 4096)]:
            with self.subTest(api=api, value=value):
                item = {'id': 'chat-model', 'api': {api: {}},
                        'capabilities': {'reasoning': {'supported': True, 'toggle': True, 'budget': {'max': value}}}}
                options = {}
                ai_catalog.api_models('opencode', {'data': [item]}, '', reasoning=options)
                self.assertNotIn('budget', options['chat-model'])
                self.assertTrue(options['chat-model']['toggle'])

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
                {'id': 'deepseek-v4.1-flash', 'cost': _gateway(multipliers=rules, ignored='ignored-value'),
                 'api': {'chat-completions': {'base_url': 'https://ignored-value.invalid'}},
                 'capabilities': {'reasoning': {'supported': True, 'toggle': True,
                                                'effort': ['max', 'ignored-value', 'low', 'low', 'high']}}},
                {'id': 'other', 'cost': _gateway(), 'capabilities': {'reasoning': {'supported': False}}},
                {'id': 'alternate', 'api': {'responses': {'base_url': 'https://ignored-value.invalid'}},
                 'capabilities': {'reasoning': {'supported': True, 'effort': ['low', 'high']}}},
                {'id': 'budget-model', 'api': {'messages': {'base_url': 'https://ignored-value.invalid'}},
                 'capabilities': {'reasoning': {'supported': True, 'toggle': True, 'budget': {'max': 262144}}}},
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
            self.assertEqual(ai_catalog.reasoning_options('opencode:deepseek-v4.1-flash'),
                             {'protocol': 'chat', 'levels': ['low', 'high', 'max'], 'toggle': True})
            self.assertEqual(ai_catalog.reasoning_options('opencode:alternate'),
                             {'protocol': 'responses', 'levels': ['low', 'high'], 'toggle': False})
            self.assertEqual(ai_catalog.reasoning_options('opencode:budget-model'),
                             {'protocol': 'messages', 'levels': [], 'toggle': True, 'budget': 262144})
            self.assertIsNone(ai_catalog.reasoning_options('deepseek-v4.1-flash'))
            self.assertIsNone(ai_catalog.reasoning_options('opencode:absent'))
            with patch.object(ai_config, 'OPENCODE_API_KEY', 'rotated-key'):
                self.assertNotIn('opencode', ai_catalog.load_cache(Path(tmp)))
            path = Path(tmp) / ai_catalog.CACHE_NAME
            raw = path.read_text(encoding='utf-8')
            for forbidden in ('unsupported', 'ignored-value', 'fixture-oc-key'):
                self.assertNotIn(forbidden, raw)
            offline['opencode']['prices']['other']['extra'] = 'unexpected'
            offline['opencode']['prices']['absent'] = offline['opencode']['prices']['deepseek-v4.1-flash']
            reasoning = offline['opencode']['reasoning']
            reasoning['other']['levels'] = ['invalid']
            reasoning['alternate']['protocol'] = 'https://ignored-value.invalid'
            reasoning['budget-model']['budget'] = 262145
            reasoning['absent'] = reasoning['deepseek-v4.1-flash']
            path.write_text(json.dumps(offline), encoding='utf-8')
            validated = ai_catalog.load_cache(Path(tmp))['opencode']
            self.assertEqual(set(validated['prices']), {'deepseek-v4.1-flash'})
            self.assertEqual(set(validated['reasoning']), {'deepseek-v4.1-flash'})
            self.assertIn('other', validated['models'])

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from starlette.requests import Request

from backend import ai_config, ask_combined, main, public_web_search, search_api


class SearchConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = patch.object(ai_config, 'configuration_directory', return_value=Path(self.temp.name))
        self.path.start()
        self.env = patch.dict(os.environ, {item['env']: '' for item in search_api.PROVIDERS.values()})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.path.stop()
        self.temp.cleanup()

    def test_private_keys_selection_and_clear(self):
        key = 'fixture-search-key-123456'
        self.assertEqual(search_api.public_config()['selected'], 'builtin')
        with self.assertRaises(ValueError):
            search_api.select('yuanbao')
        with self.assertRaises(ValueError):
            search_api.selected_provider('yuanbao')
        public = search_api.save_provider('yuanbao', api_key=key, enable=True)
        self.assertEqual(public['selected'], 'yuanbao')
        self.assertNotIn(key, json.dumps(public))
        self.assertEqual(search_api.selected_provider(), ('yuanbao', key))
        self.assertEqual(os.stat(search_api._path()).st_mode & 0o777, 0o600)
        search_api.save_provider('bocha', api_key='fixture-bocha-key', enable=True)
        self.assertEqual(search_api.provider_key('yuanbao'), key)
        search_api.save_provider('bocha', clear_key=True)
        self.assertEqual(search_api.public_config()['selected'], 'builtin')
        self.assertEqual(search_api.provider_key('yuanbao'), key)

    def test_invalid_key_and_environment_managed_key(self):
        with self.assertRaises(ValueError):
            search_api.save_provider('yuanbao', api_key='bad key')
        with patch.dict(os.environ, {'TENCENTCLOUD_WSA_APIKEY': 'fixture-env-key'}):
            self.assertTrue(search_api.public_config()['providers'][0]['managed_key'])
            with self.assertRaises(ValueError):
                search_api.save_provider('yuanbao', clear_key=True)
            search_api.select('yuanbao')
            self.assertEqual(search_api.selected_provider(), ('yuanbao', 'fixture-env-key'))

    def test_explicit_provider_does_not_change_the_shared_default(self):
        search_api.save_provider('yuanbao', api_key='fixture-yuanbao', enable=True)
        search_api.save_provider('tavily', api_key='fixture-tavily')
        self.assertEqual(search_api.selected_provider('tavily'), ('tavily', 'fixture-tavily'))
        self.assertIsNone(search_api.selected_provider('builtin'))
        self.assertEqual(search_api.selected_provider()[0], 'yuanbao')

    def test_visibility_persists_and_hiding_selected_restores_builtin(self):
        self.assertTrue(search_api.public_config()['providers'][0]['show_in_ai'])
        search_api.save_provider('yuanbao', api_key='fixture-yuanbao', enable=True)
        result = search_api.save_provider('yuanbao', show_in_ai=False)
        self.assertEqual(result['selected'], 'builtin')
        self.assertFalse(result['providers'][0]['show_in_ai'])
        search_api.save_provider('yuanbao', api_key='fixture-replacement')
        self.assertFalse(search_api.public_config()['providers'][0]['show_in_ai'])
        with self.assertRaises(ValueError):
            search_api.select('yuanbao')
        result = search_api.save_provider('yuanbao', enable=True)
        self.assertTrue(result['providers'][0]['show_in_ai'])
        self.assertEqual(result['selected'], 'yuanbao')
        search_api.save_provider('yuanbao', clear_key=True)
        self.assertEqual(search_api.public_config()['selected'], 'builtin')
        with self.assertRaises(ValueError):
            search_api.selected_provider('yuanbao')


class SearchUsageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = patch.object(ai_config, 'configuration_directory', return_value=Path(self.temp.name))
        self.path.start()
        self.env = patch.dict(os.environ, {item['env']: '' for item in search_api.PROVIDERS.values()})
        self.env.start()
        search_api.USAGE_CACHE.clear()

    def tearDown(self):
        self.env.stop()
        self.path.stop()
        self.temp.cleanup()
        search_api.USAGE_CACHE.clear()

    async def test_tavily_reports_plan_and_key_credits_and_caches(self):
        search_api.save_provider('tavily', api_key='fixture-tavily-key')
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(200, json={'account':{'plan_limit':1000,'plan_usage':271},
                                              'key':{'limit':800,'usage':100}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            usage = await search_api.provider_usage(client, 'tavily')
            again = await search_api.provider_usage(client, 'tavily')
        self.assertEqual((usage['kind'], usage['remaining'], usage['key_remaining']), ('credits',729,700))
        self.assertEqual(usage, again)
        self.assertEqual(len(calls), 1)
        self.assertEqual(str(calls[0].url), 'https://api.tavily.com/usage')
        self.assertNotIn('fixture-tavily-key', json.dumps(usage))

    async def test_bocha_balance_and_yuanbao_unknown_quota_are_not_counts(self):
        search_api.save_provider('bocha', api_key='fixture-bocha-key')
        search_api.save_provider('yuanbao', api_key='fixture-yuanbao-key')
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(200, json={'success':True,'data':{'remaining':2.35}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            balance = await search_api.provider_usage(client, 'bocha')
            quota = await search_api.provider_usage(client, 'yuanbao')
        self.assertEqual((balance['kind'], balance['remaining']), ('balance_cny',2.35))
        self.assertEqual(quota['status'], 'console')
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].headers['Authorization'], 'Bearer fixture-bocha-key')

    async def test_usage_failure_never_discloses_key_and_key_change_invalidates_cache(self):
        search_api.save_provider('tavily', api_key='fixture-old-key')
        seen = []
        def handler(request):
            seen.append(request)
            return httpx.Response(401, json={'detail':'fixture-old-key'})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            failed = await search_api.provider_usage(client, 'tavily')
            await search_api.provider_usage(client, 'tavily')
            search_api.save_provider('tavily', api_key='fixture-new-key')
            await search_api.provider_usage(client, 'tavily')
        self.assertEqual(failed['status'], 'unavailable')
        self.assertNotIn('fixture-old-key', json.dumps(failed))
        self.assertEqual(len(seen), 2)

    async def test_quota_is_clamped_and_missing_data_is_not_fabricated(self):
        search_api.save_provider('tavily', api_key='fixture-tavily-key')
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
            'account':{'plan_limit':1000,'plan_usage':1005}, 'key':{'limit':None,'usage':5}}))) as client:
            result = await search_api.provider_usage(client, 'tavily')
        self.assertEqual(result['remaining'], 0)
        self.assertNotIn('key_remaining', result)
        search_api.USAGE_CACHE.clear()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
            'account':{'plan_limit':None,'plan_usage':20}}))) as client:
            self.assertEqual((await search_api.provider_usage(client, 'tavily'))['status'], 'unavailable')


class SearchTransportTests(unittest.IsolatedAsyncioTestCase):
    async def call(self, identifier, data, status=200):
        seen = []
        def handle(request):
            seen.append(request)
            return httpx.Response(status, json=data)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            result = await search_api.search(client, identifier, 'fixture-key', '匿名合同')
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].headers['Authorization'], 'Bearer fixture-key')
        self.assertNotIn('fixture-key', str(seen[0].url))
        return result

    async def test_each_provider_normalizes_documented_response(self):
        inputs = {
            'yuanbao': {'Response': {'Pages': [json.dumps({'title':'匿名合同规定','url':'https://example.org/a','passage':'匿名合同内容'}, ensure_ascii=False)]}},
            'bocha': {'code':200,'data':{'webPages':{'value':[{'name':'匿名合同规定','url':'https://example.org/a','snippet':'匿名合同内容'}]}}},
            'tavily': {'results':[{'title':'匿名合同规定','url':'https://example.org/a','content':'匿名合同内容'}]},
        }
        for identifier, payload in inputs.items():
            with self.subTest(provider=identifier):
                result = await self.call(identifier, payload)
                self.assertEqual(result, [('匿名合同规定', 'https://example.org/a', '匿名合同内容')])

    async def test_yuanbao_http_200_error_is_not_success(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={
            'Response': {'Error': {'Code':'UnauthorizedOperation','Message':'fixture-key'}}}))) as client:
            with self.assertRaises(search_api.SearchServiceError) as error:
                await search_api.search(client, 'yuanbao', 'fixture-key', '匿名合同')
        self.assertNotIn('fixture-key', str(error.exception))
        self.assertIn('密钥', str(error.exception))

    async def test_unsafe_urls_are_not_returned(self):
        result = await self.call('tavily', {'results':[
            {'title':'匿名合同','url':'javascript:alert(1)','content':'x'},
            {'title':'匿名合同','url':'https://user:pass@example.org/','content':'x'}]})
        self.assertEqual(result, [])

    async def test_selected_api_is_used_and_failure_falls_back_visibly(self):
        calls = []
        def handle(request):
            calls.append(request.url.host)
            if request.url.host == 'api.wsa.cloud.tencent.com':
                page = json.dumps({'title':'匿名合同公告','url':'https://example.org/a','passage':'匿名合同的规定'}, ensure_ascii=False)
                return httpx.Response(200, json={'Response':{'Pages':[page]}})
            return httpx.Response(200, headers={'Content-Type':'text/html'}, text='<main>匿名合同的规定和适用条件。</main>')
        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        with patch.object(public_web_search.httpx, 'AsyncClient', return_value=client), \
             patch.object(public_web_search, 'public_host', return_value=True), \
             patch.object(search_api, 'selected_provider', return_value=('yuanbao','fixture-key')):
            text, sources, warning = await public_web_search.general_web_context('匿名合同', plan={'queries':['匿名合同'],'required_terms':['匿名合同']})
        self.assertEqual(calls.count('api.wsa.cloud.tencent.com'), 1)
        self.assertNotIn('cn.bing.com', calls)
        self.assertEqual(sources[0]['search_provider'], '元宝搜索')
        self.assertIn('匿名合同', text)
        self.assertFalse(warning)

        def fallback(request):
            if request.url.host == 'api.wsa.cloud.tencent.com':
                return httpx.Response(200, json={'Response':{'Error':{'Code':'UnauthorizedOperation'}}})
            if request.url.host == 'cn.bing.com':
                return httpx.Response(200, text='<rss><channel><item><title>匿名合同公告</title><link>https://example.org/a</link><description>匿名合同</description></item></channel></rss>')
            return httpx.Response(200, headers={'Content-Type':'text/html'}, text='<main>匿名合同的适用条件。</main>')
        client = httpx.AsyncClient(transport=httpx.MockTransport(fallback))
        with patch.object(public_web_search.httpx, 'AsyncClient', return_value=client), \
             patch.object(public_web_search, 'public_host', return_value=True), \
             patch.object(search_api, 'selected_provider', return_value=('yuanbao','fixture-key')):
            _, sources, warning = await public_web_search.general_web_context('匿名合同', plan={'queries':['匿名合同'],'required_terms':['匿名合同']})
        self.assertTrue(sources)
        self.assertIn('已使用备用搜索', warning)
        self.assertNotIn('fixture-key', warning)

    async def test_explicit_provider_is_used_for_this_request(self):
        calls = []
        def handle(request):
            calls.append(request.url.host)
            if request.url.host == 'api.tavily.com':
                return httpx.Response(200, json={'results':[{'title':'匿名合同公告','url':'https://example.org/a','content':'匿名合同规定'}]})
            return httpx.Response(200, headers={'Content-Type':'text/html'}, text='<main>匿名合同的规定和适用条件。</main>')
        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        with patch.object(public_web_search.httpx, 'AsyncClient', return_value=client), \
             patch.object(public_web_search, 'public_host', return_value=True), \
             patch.object(search_api, 'selected_provider', return_value=('tavily','fixture-key')) as selected:
            _, sources, _ = await public_web_search.general_web_context('匿名合同',
                plan={'queries':['匿名合同'],'required_terms':['匿名合同']}, provider_override='tavily')
        selected.assert_called_once_with('tavily')
        self.assertEqual(sources[0]['search_provider'], 'Tavily')
        self.assertEqual(calls.count('api.tavily.com'), 1)

    async def test_combined_web_evidence_and_sources(self):
        text = '[WEB:1] 匿名公告\n网址：https://example.org/a\n公开内容节选：匿名合同内容。'
        sources = [{'title':'匿名公告','url':'https://example.org/a','search_provider':'元宝搜索'}]
        call = AsyncMock(return_value=('结论【依据1】', '', 'fixture-model'))
        with patch.object(public_web_search, 'general_web_context', AsyncMock(return_value=(text, sources, ''))):
            result = await ask_combined.answer_combined('匿名合同', 'fixture-model', {'web'},
                get_db=lambda: None, call_ai=call, parse_file=None,
                search_articles=None, load_fada_items=None, national_law_context=None)
        self.assertEqual(result['cited_sources'][0]['url'], 'https://example.org/a')
        self.assertEqual(result['external_sources'][0]['search_provider'], '元宝搜索')
        self.assertIn('匿名合同内容', call.call_args.args[1][1]['content'])

    async def test_combined_question_keeps_the_selected_engine(self):
        text = '[WEB:1] 匿名公告\n网址：https://example.org/a\n公开内容节选：匿名合同内容。'
        sources = [{'title':'匿名公告','url':'https://example.org/a','search_provider':'Tavily'}]
        retrieval = AsyncMock(return_value=(text, sources, ''))
        call = AsyncMock(return_value=('结论【依据1】', '', 'fixture-model'))
        with patch.object(public_web_search, 'general_web_context', retrieval):
            await ask_combined.answer_combined('匿名合同', 'fixture-model', {'web'},
                get_db=lambda: None, call_ai=call, parse_file=None, search_provider='tavily',
                search_articles=None, load_fada_items=None, national_law_context=None)
        self.assertEqual(retrieval.call_args.kwargs['provider_override'], 'tavily')

    async def test_routes_do_not_return_secret_and_reject_cross_origin(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(ai_config, 'configuration_directory', return_value=Path(directory)), \
             patch.dict(os.environ, {'TENCENTCLOUD_WSA_APIKEY':''}):
            def request(origin=None):
                headers = [(b'origin', origin.encode())] if origin else []
                return Request({'type':'http','method':'PUT','path':'/','headers':headers,
                                'client':('127.0.0.1',1234),'scheme':'http','server':('test',80)})
            payload = main.SearchProviderUpdate(api_key='fixture-secret-value', enable=True)
            result = await main.save_search_provider('yuanbao', payload, request())
            self.assertEqual(result['selected'], 'yuanbao')
            self.assertNotIn('fixture-secret-value', json.dumps(result))
            with self.assertRaises(HTTPException) as error:
                await main.save_search_provider('yuanbao', payload, request('https://foreign.example'))
            self.assertEqual(error.exception.status_code, 403)


if __name__ == '__main__':
    unittest.main()

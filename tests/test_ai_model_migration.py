import asyncio
import json
import os
import httpx
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from starlette.requests import Request
from backend import ai_config, ai_catalog, ai_client, ai_capabilities, main


class AiModelMigrationTests(unittest.TestCase):
    def test_v4_flash_preferences_migrate_to_v4_1_flash(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            preferences_path = Path(temporary_directory) / "local_ai_prefs.json"
            preferences_path.write_text(json.dumps({
                "default_model": "opencode:deepseek-v4-flash",
                "hidden_models": ["deepseek-v4-flash"],
                "purpose_models": {"summary": "opencode:deepseek-v4-flash"},
            }), encoding="utf-8")
            with patch.object(ai_config, "AI_PREFS_PATH", preferences_path):
                preferences = ai_config.load_ai_prefs()

        self.assertEqual(preferences["default_model"], "opencode:deepseek-flash")
        self.assertEqual(preferences["hidden_models"], ["deepseek-flash"])
        self.assertEqual(preferences["purpose_models"]["summary"], "opencode:deepseek-flash")

    def test_catalog_uses_the_v4_1_flash_gateway_model(self):
        official_models = dict(ai_config.ask_models("deepseek"))
        self.assertEqual(official_models["deepseek-flash"], "DeepSeek V4.1 Flash")
        models = dict(ai_config.ask_models("opencode"))
        self.assertEqual(models["opencode:deepseek-flash"], "OpenCode Go·DeepSeek V4.1 Flash")
        self.assertNotIn("opencode:deepseek-v4-flash", models)


class CatalogSyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(main._reload_ai_runtime)
        env = patch.dict(os.environ, {'LEGAL_KB_CONFIG_DIR': tmp.name})
        env.start()
        self.addCleanup(env.stop)
        for definition in main.AI_PROVIDER_DEFINITIONS.values():
            for field in ('key_name', 'url_name'):
                os.environ.pop(definition[field], None)
        os.environ['DEEPSEEK_API_KEY'] = 'fixture-deepseek-account'
        main._reload_ai_runtime()
        self.request = Request({'type': 'http', 'method': 'POST', 'path': '/', 'headers': [],
                                'client': ('127.0.0.1', 1), 'scheme': 'http', 'server': ('test', 80)})
        self.calls = []
        self.api = [{'id': 'deepseek-flash', 'name': 'DeepSeek-V4.1-Flash'},
                    {'id': 'deepseek-new', 'display_name': 'DeepSeek New'},
                    {'id': 'deepseek-v4-flash'}, {'id': 'opencode:hijack'}, {'id': 'deepseek-x/other'},
                    {'id': 'deepseek-image-v1'}, {'id': 'deepseek-embedding'}, {'id':'deepseek-tts'},
                    {'id': 'deepseek-alt', 'output_modalities':['audio']}]
        self.version = '1214'
        self.offline = False
        client = httpx.AsyncClient
        def handler(req):
            self.calls.append(req)
            if self.offline:
                raise httpx.ReadTimeout('offline', request=req)
            if str(req.url) == ai_catalog.DEEPSEEK_TABLE:
                return httpx.Response(200, text=(
                    '| 模型 | 模型 | deepseek-v4-pro | deepseek-flash(1) |\n'
                    f'| 模型版本 | 模型版本 | DeepSeek-V4-Pro-0813 | DeepSeek-V4.1-Flash-{self.version} |'))
            if str(req.url) == ai_catalog.QIANWEN_TABLE:
                return httpx.Response(200, text='| `qwen4-max` | 1M |\n| [`qwen4-35b-a3b`](/models/qwen4-35b-a3b) | 1M |\n| `qwen-tts` | 1M |')
            if str(req.url) == 'https://api.deepseek.com/models':
                return httpx.Response(200, json={'data':self.api})
            if str(req.url) == ai_catalog.OPENCODE_MODELS:
                self.assertNotIn('Authorization', req.headers)
                return httpx.Response(200,json={'data':[
                    {'id':'deepseek-v4.1-flash','name':'DeepSeek V4.1 Flash 1214','type':'chat'},
                    {'id':'jev-1.14','type':'decision'}]})
            if str(req.url) == ai_config.QIANWEN_CHAT_URL:
                return httpx.Response(200, json={'choices':[{'message':{'content':'OK'},'finish_reason':'stop'}]})
            self.fail(f'unexpected request {req.url}')
        def factory(**kwargs):
            return client(transport=httpx.MockTransport(handler), timeout=5)
        transport = patch.object(httpx, 'AsyncClient', factory)
        transport.start()
        self.addCleanup(transport.stop)

    async def refresh(self, force=False):
        return await main.sync_ai_provider_models(self.request, force)

    async def test_workbuddy_connector_is_not_an_ai_provider_or_an_alias_for_scnet(self):
        os.environ['SCNET_API_KEY'] = 'fixture-scnet-account'
        main._reload_ai_runtime()
        ai_config.AI_PREFS_PATH.write_text(json.dumps({
            'default_provider': 'workbuddy', 'default_model': 'workbuddy',
            'hidden_models': ['workbuddy', 'deepseek-chat'],
            'purpose_models': {'fallback': 'deepseek-flash', 'summary': 'workbuddy'},
        }), encoding='utf-8')
        original = ai_config.AI_PREFS_PATH.read_bytes()
        providers = await main.list_ai_providers()
        ask = await main.list_ai_ask_models()
        self.assertEqual([p['id'] for p in providers['providers'] if p['configured']], ['deepseek', 'scnet'])
        self.assertEqual(providers['configured_count'], 2)
        self.assertNotIn('workbuddy', main.ALLOWED_MODELS)
        self.assertNotIn('workbuddy', [p['id'] for p in providers['providers']])
        self.assertNotIn('workbuddy', [g['provider'] for g in ask['groups']])
        self.assertEqual(ask['default_provider'], 'deepseek')
        self.assertEqual(ask['default_model'], 'deepseek-flash')
        self.assertEqual(ai_config.load_ai_prefs()['hidden_models'], ['deepseek-chat'])
        self.assertNotIn('summary', ai_config.load_ai_prefs()['purpose_models'])
        with self.assertRaises(main.HTTPException) as rejected:
            await main.test_ai_provider('workbuddy', self.request)
        self.assertEqual(rejected.exception.status_code, 404)
        with self.assertRaises(main.HTTPException) as invalid:
            ai_config.request_model_id('workbuddy')
        self.assertEqual(invalid.exception.status_code, 400)
        self.assertFalse(self.calls)
        self.assertEqual(ai_config.AI_PREFS_PATH.read_bytes(), original)
        paths = {route.path for route in main.app.routes}
        self.assertTrue({'/workbuddy-manager', '/api/workbuddy/settings', '/api/workbuddy/call'} <= paths)

    async def test_retired_gateway_cannot_be_reactivated_by_preferences_cache_or_sync(self):
        legacy = 'cc2api:claude-sonnet-4-6'
        indirect = 'opencode:claude-haiku-5-5'
        secrets = self.root / 'local_ai_secrets.py'
        secrets.write_text('CC2API_API_KEY = "fixture-retired"\nCC2API_API_URL = "https://old.invalid"\n'
                           'OTHER_SETTING = "preserved"\n')
        prefs = {'default_provider': 'cc2api', 'default_model': legacy,
                 'hidden_models': [legacy, indirect, 'deepseek-chat'],
                 'purpose_models': {'summary': legacy, 'fallback': 'deepseek-flash'}}
        ai_config.AI_PREFS_PATH.write_text(json.dumps(prefs))
        (self.root / ai_catalog.CACHE_NAME).write_text(json.dumps({
            'cc2api': {'models': {'claude-old': 'Old'}},
            'opencode': {'scope': ai_catalog._scope('opencode'), 'at': 1,
                         'models': {'claude-haiku-5-5': 'Old', 'other-chat': 'Other'}},
        }))
        main._reload_ai_runtime()
        self.assertIn('opencode:other-chat', main.ALLOWED_MODELS)
        self.assertNotIn(indirect, main.ALLOWED_MODELS)
        self.assertNotIn(legacy, main.ALLOWED_MODELS)
        self.assertEqual(ai_config.load_ai_prefs()['hidden_models'], ['deepseek-chat'])
        self.assertEqual(ai_config.load_ai_prefs()['purpose_models'], {'fallback': 'deepseek-flash'})
        self.assertEqual(ai_config.effective_purpose_model('summary'), ai_config.effective_default_model())
        for response in (await self.refresh(True), await main.list_ai_ask_models(),
                         await main.list_ai_purpose_models()):
            self.assertNotRegex(json.dumps(response).lower(), 'cc2api|claude|fixture-retired')
        self.assertEqual(ai_catalog.api_models('opencode', {'data': [
            {'id': 'claude-haiku-5-5'}, {'id': 'anthropic/Claude-Next'}, {'id': 'other-chat'}
        ]}, ''), {'other-chat': ''})
        self.assertEqual(ai_catalog.api_models('cc2api', {'data': [{'id': 'old'}]}, ''), {})
        self.assertFalse(any(req.url.host == 'old.invalid' for req in self.calls))
        main._write_local_ai_settings({})
        self.assertNotIn('CC2API', secrets.read_text())
        self.assertIn('preserved', secrets.read_text())
        ai_config.save_ai_prefs(prefs)
        self.assertNotRegex(ai_config.AI_PREFS_PATH.read_text(), 'cc2api|claude')

    async def test_retired_requests_do_not_fall_through_to_a_different_ai_account(self):
        from backend import case_files
        with self.assertRaises(main.HTTPException) as removed:
            await main.test_ai_provider('cc2api', self.request)
        self.assertEqual(removed.exception.status_code, 404)
        for model in ('cc2api:claude-sonnet-4-6', 'cc2api:other', 'opencode:claude-haiku-5-5'):
            self.assertFalse(ai_client.model_available(model))
            self.assertFalse(ai_capabilities.image_input(model))
            for resolve in (ai_client.api_config, main._get_api_config, case_files._selected_model,
                            ai_capabilities.document_model):
                with self.assertRaises(main.HTTPException) as invalid:
                    resolve(model)
                self.assertEqual(invalid.exception.status_code, 400)
            with self.assertRaises(main.HTTPException) as invalid:
                await main.ask_question(question='匿名问题', model=model, source_mode='direct_ai')
            self.assertEqual(invalid.exception.status_code, 400)
        self.assertFalse(self.calls)

    async def test_sync_rolling_snapshot_auto_visible_and_no_secrets_or_route_changes(self):
        ai_config.save_ai_prefs({'default_provider':'deepseek','default_model':'deepseek-flash',
                                 'hidden_models':['deepseek-v4-pro'], 'purpose_models':{'summary':'deepseek-v4-pro'}})
        before = ai_config.AI_PREFS_PATH.read_bytes()
        listing, _ = await asyncio.gather(self.refresh(), self.refresh())
        self.assertEqual(len(self.calls), 3)
        for req in self.calls:
            if req.url.host == 'api.deepseek.com':
                self.assertEqual(req.headers['Authorization'], 'Bearer fixture-deepseek-account')
            else:
                self.assertNotIn('Authorization', req.headers)
        self.assertEqual(listing['default_label'], 'DeepSeek V4.1 Flash 1214')
        self.assertEqual(listing['default_model'], 'deepseek-flash')
        self.assertEqual(ai_config.ask_model_label('opencode:deepseek-flash'), 'OpenCode Go·DeepSeek V4.1 Flash')
        self.assertEqual(ai_config.ask_model_label('deepseek-v4-pro'), 'DeepSeek V4 Pro 0813')
        self.assertEqual(ai_config.effective_purpose_model('summary'), 'deepseek-v4-pro')
        self.assertEqual(ai_config.AI_PREFS_PATH.read_bytes(), before)
        self.assertEqual(main.ALLOWED_MODELS - ai_config.BUILTIN_IDS, {'deepseek-new','qianwen:qwen4-35b-a3b'})
        self.assertEqual(main._get_api_config('deepseek-new')[1:],('fixture-deepseek-account','deepseek-new'))
        groups = (await main.list_ai_ask_models())['groups']
        options = {opt['value']:opt for opt in groups[0]['models']}
        self.assertNotIn('deepseek-v4-pro',options)
        self.assertEqual(options['deepseek-flash']['confirmation_version'], 'DeepSeek V4.1 Flash 1214')
        self.assertEqual(options['deepseek-new']['confirmation_version'], 'DeepSeek New')
        self.assertNotIn('qianwen',[group['provider'] for group in groups])
        cache = self.root / ai_catalog.CACHE_NAME
        self.assertNotIn('fixture-deepseek-account',cache.read_text() + json.dumps(listing))
        self.assertEqual(cache.stat().st_mode & 0o777, 0o600)
        await self.refresh()
        self.assertEqual(len(self.calls),3)
        self.version = '1220'
        self.api = []
        listing = await self.refresh(True)
        self.assertEqual(listing['default_label'], 'DeepSeek V4.1 Flash 1220')
        self.assertIn('deepseek-new', main.ALLOWED_MODELS)
        self.assertTrue(listing['providers'][0]['model_sync']['message'])
        self.offline = True
        main._reload_ai_runtime()
        listing = await self.refresh(True)
        self.assertEqual(listing['default_label'], 'DeepSeek V4.1 Flash 1220')
        self.assertTrue(listing['providers'][0]['model_sync']['message'])
        self.assertEqual(ai_config.AI_PREFS_PATH.read_bytes(), before)

    async def test_qianwen_settings_test_and_both_chat_transports(self):
        key = 'fixture-qianwen-account'
        with patch.dict(main._AI_PROVIDER_TEST_RESULTS, {}, clear=True):
            saved = await main.update_ai_provider('qianwen',main.AIProviderUpdate(api_key=key),self.request)
            self.assertNotIn(key, json.dumps(saved))
            listing = await self.refresh()
            self.assertEqual([row['id'] for row in listing['providers'][:2]], ['deepseek','qianwen'])
            self.assertEqual(listing['providers'][1]['portal_url'],'https://platform.qianwenai.com/home/api-keys')
            self.assertTrue((await main.test_ai_provider('qianwen',self.request))['ok'])
            self.assertEqual(json.loads(self.calls[-1].content)['model'], 'qwen3.8-flash')
        model = 'qianwen:qwen4-35b-a3b'
        await main.update_ai_provider_model_visibility('deepseek', main.AIModelVisibility(model='deepseek-flash',hidden=False), self.request)
        await main.update_ai_provider_preferences(main.AIProviderPreferences(default_provider='qianwen',default_model=model),self.request)
        await main.update_ai_purpose_models(main.AIPurposeModelsUpdate(purpose_models={'summary':model}),self.request)
        groups = (await main.list_ai_ask_models())['groups']
        self.assertEqual([g['provider'] for g in groups[:2]],['deepseek','qianwen'])
        self.assertIn(model,[opt['value'] for opt in groups[1]['models']])
        self.assertTrue(ai_capabilities.image_input(model))
        self.assertTrue(ai_capabilities.image_input('qianwen:qwen3.8-max-0902'))
        self.assertIs(main.ALLOWED_MODELS, ai_config.ALLOWED_MODELS)
        self.assertEqual(ai_client.api_config(model),main._get_api_config(model))
        for call in [main._call_ai_with_fallback, ai_client.call_ai_with_fallback]:
            _, actual = await call(model,[{'role':'user','content':'匿名测试'}])
            self.assertEqual(actual,model)
            req = self.calls[-1]
            self.assertEqual(req.headers['Authorization'], 'Bearer ' + key)
            self.assertEqual(str(req.url),'https://maas.qianwenaiapi.com/compatible-mode/v1/chat/completions')
            self.assertEqual(json.loads(req.content)['model'], 'qwen4-35b-a3b')
            self.assertFalse(json.loads(req.content)['enable_thinking'])
        (self.root / ai_catalog.CACHE_NAME).write_text('{}')
        main._reload_ai_runtime()
        self.assertEqual(ai_config.effective_default_model(),model)
        self.assertEqual(ai_config.effective_purpose_model('summary'),model)

    async def test_gateway_uses_its_own_public_snapshot_and_filters_non_chat_models(self):
        os.environ['OPENCODE_API_KEY'] = 'fixture-oc-account'
        main._reload_ai_runtime()
        self.version = '1225'
        await self.refresh()
        models = dict(ai_config.ask_models('opencode'))
        self.assertEqual(models['opencode:deepseek-v4.1-flash'], 'OpenCode Go·DeepSeek V4.1 Flash 1214')
        self.assertEqual(ai_config.ask_model_label('deepseek-flash'), 'DeepSeek V4.1 Flash 1225')
        self.assertNotIn('opencode:jev-1.14', models)

    async def test_overridden_url_is_not_probed_and_stale_requests_cannot_win(self):
        os.environ['DEEPSEEK_API_URL'] = 'https://private.example.test/chat/completions'
        main._reload_ai_runtime()
        await self.refresh()
        self.assertEqual([str(r.url) for r in self.calls],[ai_catalog.QIANWEN_TABLE])
        first = asyncio.Event()
        release = asyncio.Event()
        async def hold(source, url, headers, key):
            if not first.is_set():
                first.set()
                await release.wait()
                return {'qwen5-max':'stale'}
            return {'qwen6-max':'current'}
        with patch.object(ai_catalog,'_fetch',hold):
            old = asyncio.create_task(self.refresh(True))
            await first.wait()
            main._reload_ai_runtime()
            await asyncio.wait_for(self.refresh(True), 2)
            release.set()
            await old
        self.assertIn('qianwen:qwen6-max', main.ALLOWED_MODELS)
        self.assertNotIn('qianwen:qwen5-max', main.ALLOWED_MODELS)

    async def test_provider_boundaries_and_hidden_model_choices(self):
        for name, raw in [('siliconflow','vendor/chat'), ('scnet','NewModel'), ('ark','doubao-seed-new'),
                          ('opencode','deepseek-flash')]:
            data = {'data':[{'id':raw},{'id':'other:unsafe'},{'id':'speech-tts'},{'id':'ignored','domain':'Embedding'}]}
            self.assertEqual(list(ai_catalog.api_models(name,data,'fixture-key')), [raw])
        await self.refresh()
        await main.update_ai_provider_model_visibility('deepseek',main.AIModelVisibility(model='deepseek-new',hidden=True),self.request)
        await self.refresh(True)
        self.assertNotIn('deepseek-new',[m['value'] for group in (await main.list_ai_ask_models())['groups'] for m in group['models']])
        with self.assertRaises(main.HTTPException) as error:
            await main.update_ai_provider('qianwen', main.AIProviderUpdate(api_key='sk-sp-fixture'),self.request)
        self.assertEqual(error.exception.status_code,400)


if __name__ == "__main__":
    unittest.main()

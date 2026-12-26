import base64
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from starlette.requests import Request
from PIL import Image
from backend import appearance, ai_custom, ai_config, ai_client, main
from tests.case_manager_fixture import case_manager_client


class AppearanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.path=Path(self.directory.name)/'fixture.db'
        def get_db():
            conn=sqlite3.connect(self.path);conn.row_factory=sqlite3.Row;return conn
        self.get_db=get_db
        with get_db() as conn:conn.execute('CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT)')
        self.app=FastAPI();appearance.register_appearance_routes(self.app,get_db)

    def tearDown(self):self.directory.cleanup()

    async def test_profile_defaults_partial_updates_logo_and_validation(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://test') as client:
            self.assertEqual((await client.get('/api/appearance')).json(),appearance.DEFAULTS)
            self.assertEqual((await client.get('/api/appearance/logo')).status_code,404)
            image=io.BytesIO();Image.new('RGBA',(80,30),(100,0,0,255)).save(image,format='PNG')
            logo='data:image/png;base64,'+base64.b64encode(image.getvalue()).decode()
            result=await client.put('/api/appearance',json={'user_name':'测试律师','firm_name':'测试律师事务所','firm_logo':logo})
            self.assertEqual(result.status_code,200)
            result=await client.put('/api/appearance',json={'user_name':'另一名称'})
            self.assertEqual(result.json()['firm_name'],'测试律师事务所')
            self.assertEqual((await client.put('/api/appearance',json={'firm_code':'测试函字第'})).json()['firm_code'],'测试')
            self.assertEqual((await client.put('/api/appearance',headers={'Origin':'https://wrong.test'},json={'user_name':'bad'})).status_code,403)
            self.assertEqual((await client.get('/api/appearance/logo')).headers['Content-Type'],'image/png')
            for value in [{'user_name':'x\nscript'},{'firm_logo':'data:image/svg+xml;base64,PHN2Zz4='},{'firm_name':23},{'unknown':'x'}]:
                self.assertEqual((await client.put('/api/appearance',json=value)).status_code,400)
            self.assertEqual((await client.put('/api/appearance',json={'firm_logo':'','user_name':''})).json()['user_name'],'新用户')
            self.assertEqual((await client.get('/api/appearance/logo')).status_code,404)

    def test_document_generator_openapi_resolves_request_models(self):
        openapi = main.app.openapi()
        body = openapi["paths"]["/api/power-attorney/authority-templates/{entrust_type}"]["put"]
        self.assertEqual(
            body["requestBody"]["content"]["application/json"]["schema"]["$ref"],
            "#/components/schemas/AuthorityTemplateRequest",
        )
        properties = openapi["components"]["schemas"]["AuthorityTemplateRequest"]["properties"]
        self.assertEqual(properties["authorities"]["items"]["type"], "string")

    def test_document_exports_reuse_profile_and_preserve_page_table_formatting(self):
        from docx import Document
        profile={**appearance.DEFAULTS,'firm_name':'测试律所','firm_code':'测试','firm_address':'测试地址','firm_phone':'12345'}
        with self.get_db() as conn:conn.execute('INSERT INTO app_preferences VALUES(?,?,?)',(appearance.KEY,json.dumps(profile),'fixture'))
        args=main.SuohanRequest(court='测试法院',clients=['示丆某'],lawyers=['测试律师'],parties=['示一某'],caseType='合同纠纷',caseNo='案号',stages=['一审'],date='2026-10-20',lawyerContacts=[])
        with patch.object(main,'get_db',self.get_db):
            document=Document(io.BytesIO(main._generate_suohan_docx(args)))
            text='\n'.join(p.text for p in document.paragraphs)
            self.assertIn('测试律所函',text);self.assertIn('测试地址',text);self.assertNotIn('明思',text)
            approval=Document(io.BytesIO(main._generate_business_approval_docx(main.BusinessApprovalRequest(clientName='示丆某'))))
            self.assertEqual(len(approval.tables[0].rows),9);self.assertIn('测试律所',''.join(p.text for p in approval.paragraphs))
            initial_page_width=approval.sections[0].page_width
            with self.get_db() as conn:conn.execute('DELETE FROM app_preferences')
            empty=Document(io.BytesIO(main._generate_business_approval_docx(main.BusinessApprovalRequest(clientName='示丆某'))))
            self.assertEqual(empty.sections[0].page_width,initial_page_width)
            self.assertEqual(len(empty.tables[0].rows),9);self.assertNotIn('明思',''.join(p.text for p in empty.paragraphs))


class CustomAIProviderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.patches=[patch.object(ai_custom,'PATH',Path(self.directory.name)/'private.json'),patch.object(ai_config,'AI_PREFS_PATH',Path(self.directory.name)/'prefs.json'),patch.object(main,'_reload_ai_runtime',lambda:None)]
        for p in self.patches:p.start()
        self.request=Request({'type':'http','method':'POST','path':'/','headers':[],'client':('127.0.0.1',1),'scheme':'http','server':('test',80)})
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        ai_config.refresh_custom_models();self.directory.cleanup()

    async def test_openai_discovery_only_uses_official_credentials(self):
        base = dict(name='fixture', protocol='responses', api_key='fixture', models=['gpt-test'])
        other = ai_custom.save(dict(base, api_url='https://example.test/v1'))
        official = ai_custom.save(dict(base, api_url='https://api.openai.com/v1'))
        with patch.object(httpx.AsyncClient, 'get') as get:
            with self.assertRaises(main.HTTPException):
                await main.openai_models(main.OpenAIModelQuery(provider_id=other['id']), self.request)
            get.assert_not_called()
            get.return_value = httpx.Response(200, json={'data': [{'id': m} for m in (
                'gpt-6.3-astra', 'gpt-6.2-sol', 'gpt-6.2-astra', 'gpt-6.1-terra', 'gpt-6-luna',
                'gpt-5.4-mini-2026-01-01', 'gpt-5.4-mini', 'gpt-5.4-mini', 'gpt-audio', 'gpt-image-1')]})
            result = await main.openai_models(main.OpenAIModelQuery(provider_id=official['id']), self.request)
            self.assertEqual(result['models'], ['gpt-6.3-astra', 'gpt-6.2-sol', 'gpt-6.2-astra',
                                                 'gpt-6.1-terra', 'gpt-6-luna', 'gpt-5.4-mini', 'gpt-5.4-mini-2026-01-01'])
            get.assert_awaited_once_with('https://api.openai.com/v1/models', headers={'Authorization':'Bearer fixture'})
        self.assertEqual(ai_custom.find(official['id']), official)

    async def test_openai_model_id_balance_and_safe_errors(self):
        base = dict(name='OpenAI', api_url='https://api.openai.com/v1', protocol='responses', api_key='fixture')
        for invalid in ['key_example', 'sk-example']:
            with self.assertRaisesRegex(ValueError, '密钥'):
                ai_custom.save(dict(base, models=[invalid]))
        item = ai_custom.save(dict(base, models=['gpt-test']))
        identifier = item['id']
        self.assertTrue((await main._fetch_ai_provider_balance(identifier))['unsupported'])
        self.assertIn('platform.openai.com', main._provider_payload(identifier)['portal_url'])
        for status, code, hint in [(404,'model_not_found','模型'),(429,'insufficient_quota','额度'),(401,None,'密钥')]:
            response = httpx.Response(status, json={'error':{'code':code,'message':'private-detail'}})
            detail = ai_custom.test_http_error(response)
            self.assertIn(hint, detail)
            self.assertNotIn('private-detail', detail)

    async def test_purposes_follow_global_unless_explicitly_configured(self):
        ai_config.save_ai_prefs({'default_provider':'deepseek','default_model':'deepseek-flash',
                                 'purpose_models':{'summary':'opencode:deepseek-flash'}})
        for key in ai_config.AI_PURPOSE_LABELS:
            self.assertEqual(ai_config.effective_purpose_model(key),
                             'opencode:deepseek-flash' if key == 'summary' else 'deepseek-flash')
        listing = await main.list_ai_purpose_models()
        self.assertTrue(next(p for p in listing['purposes'] if p['key'] == 'summary')['overridden'])
        await main.update_ai_purpose_models(main.AIPurposeModelsUpdate(purpose_models={'summary':''}),self.request)
        self.assertEqual(ai_config.effective_purpose_model('summary'),'deepseek-flash')
        ai_config.save_ai_prefs({'default_provider':'opencode','default_model':'opencode:deepseek-flash','purpose_models':{}})
        self.assertTrue(all(ai_config.effective_purpose_model(key)=='opencode:deepseek-flash' for key in ai_config.AI_PURPOSE_LABELS))

    async def test_custom_api_private_storage_catalog_routing_purposes_and_deletion(self):
        args=main.AIProviderUpdate(name='OpenAI 测试',api_url='https://api.example.test/v1/responses',api_key='fixture-credential-only',protocol='responses',models=['gpt-test','vendor/model'])
        result=await main.add_custom_ai_provider(args,self.request)
        public=result['provider'];identifier=public['id'];model=identifier+':gpt-test'
        self.assertNotIn('api_key',public);self.assertNotIn('fixture-credential-only',json.dumps(public))
        self.assertEqual(os.stat(ai_custom.PATH).st_mode&0o777,0o600)
        self.assertIn(model,ai_config.ALLOWED_MODELS);self.assertIn(model,main.ALLOWED_MODELS)
        self.assertTrue(ai_config.uses_responses(model));self.assertEqual(main._get_api_config(model),ai_client.api_config(model))
        await main.update_ai_purpose_models(main.AIPurposeModelsUpdate(purpose_models={'judicial_messages':model,'hearing_notice':model,'case_intake':model}),self.request)
        self.assertEqual(ai_config.effective_purpose_model('hearing_notice'),model)
        self.assertEqual(ai_config.effective_purpose_model('case_intake'),model)
        listing=await main.list_ai_purpose_models()
        self.assertTrue(next(p for p in listing['purposes'] if p['key']=='case_intake')['overridden'])
        await main.update_ai_provider(identifier,main.AIProviderUpdate(api_key='',name='改名测试'),self.request)
        self.assertEqual(ai_custom.resolve(model)[1],'fixture-credential-only')
        await main.update_ai_provider(identifier,main.AIProviderUpdate(clear_key=True),self.request)
        self.assertFalse(ai_client.model_available(model))
        await main.delete_custom_ai_provider(identifier,self.request)
        self.assertNotIn(model,main.ALLOWED_MODELS);self.assertNotEqual(ai_config.effective_purpose_model('hearing_notice'),model)
        with self.assertRaises(ValueError):ai_client.api_config(model)

    async def test_hearing_recognition_uses_selected_purpose_and_reports_it(self):
        item=ai_custom.save({'name':'fixture','api_url':'https://example.test/v1','api_key':'fixture','protocol':'chat','models':['wire']})
        ai_config.refresh_custom_models();model=item['id']+':wire'
        ai_config.save_ai_prefs({'purpose_models':{'hearing_notice':model}})
        calls=[]
        async def call(selected,messages,**options):
            calls.append(selected);return {'choices':[{'message':{'content':'{"title":"匿名通知","confidence":90}'}}]},selected
        client, _ = case_manager_client(Path(self.directory.name) / 'hearing.db', ai_call=call)
        self.addCleanup(client.close)
        response = client.post('/api/case-manager/hearings/recognize', data={'text': '匿名开庭通知'})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(calls,[model]);self.assertEqual(result['ai']['requested_model'],model);self.assertEqual(result['ai']['model'],model)

    def test_sms_settings_filter_private_catalog_and_preserve_purpose_selection(self):
        provider = ai_custom.save({
            'name': '示例服务', 'api_url': 'https://example.test/v1', 'api_key': 'fixture-credential-only',
            'models': ['general', 'notice', 'hidden'],
        })
        unconfigured = ai_custom.save({
            'name': '未配置服务', 'api_url': 'https://other.example.test/v1', 'models': ['no-key'],
        })
        ai_config.refresh_custom_models()
        default, notice, hidden = [provider['id'] + ':' + name for name in provider['models']]
        no_key = unconfigured['id'] + ':no-key'
        other = {'summary': default, 'hearing_notice': notice}
        ai_config.save_ai_prefs({'default_provider': provider['id'], 'default_model': default,
                                 'hidden_models': [hidden], 'purpose_models': other})
        client, _ = case_manager_client(Path(self.directory.name) / 'sms-settings.db')
        self.addCleanup(client.close)
        url = '/api/case-manager/judicial-messages/settings'

        def read():
            response = client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('fixture-credential-only', response.text)
            self.assertNotIn('api_key', response.text)
            self.assertNotIn('hmac_secret', response.text)
            return response.json()

        data = read()
        policy = data['ai_model_policy']
        self.assertEqual(policy['selected'], '')
        self.assertEqual(data['ai_model'], policy['default_model'])
        self.assertEqual(policy['default_model'], default)
        self.assertEqual(policy['default_label'], ai_config.ask_model_label(default))
        self.assertEqual(policy['current_label'], policy['default_label'])
        self.assertTrue(policy['configured'])
        self.assertFalse(policy['hidden'])
        groups = {group['provider']: group for group in policy['groups']}
        self.assertNotIn(unconfigured['id'], groups)
        group = groups[provider['id']]
        self.assertEqual(group['name'], provider['name'])
        self.assertTrue(group['label'])
        self.assertCountEqual(group['models'], [
            {'value': model, 'label': ai_config.ask_model_label(model)} for model in (default, notice)
        ])
        self.assertCountEqual(data['available_models'], [
            model['value'] for item in policy['groups'] for model in item['models']
        ])
        self.assertNotIn(hidden, data['available_models'])
        self.assertNotIn(no_key, data['available_models'])

        # Editing a read interval must not turn a following model into a fixed choice.
        self.assertEqual(client.put(url, json={'poll_interval_seconds': 600}).status_code, 200)
        self.assertEqual(ai_config.load_ai_prefs()['purpose_models'], other)
        for invalid in (hidden, no_key):
            with self.subTest(model=invalid):
                rejected = client.put(url, json={'ai_model': invalid, 'poll_interval_seconds': 900})
                self.assertEqual(rejected.status_code, 400)
                self.assertEqual(read()['poll_interval_seconds'], 600)
                self.assertEqual(ai_config.load_ai_prefs()['purpose_models'], other)

        selected = client.put(url, json={'ai_model': notice})
        self.assertEqual(selected.status_code, 200)
        self.assertNotIn('fixture-credential-only', selected.text)
        self.assertEqual(read()['ai_model_policy']['selected'], notice)
        self.assertEqual(ai_config.effective_purpose_model('judicial_messages'), notice)
        prefs = ai_config.load_ai_prefs()
        self.assertEqual(prefs['purpose_models'], {**other, 'judicial_messages': notice})
        ai_config.save_ai_prefs({**prefs, 'hidden_models': [hidden, notice]})
        self.assertEqual(client.put(url, json={'ai_enabled': False}).status_code, 200)
        # Older clients submit the selected ID on every save, even when unchanged.
        self.assertEqual(client.put(url, json={'ai_model': notice}).status_code, 200)
        saved = read()
        self.assertTrue(saved['ai_model_policy']['hidden'])
        self.assertEqual(saved['ai_model_policy']['selected'], notice)
        self.assertNotIn(notice, saved['available_models'])
        self.assertEqual(saved['ai_model'], notice)

        # Pinning the current default and following it must remain distinguishable.
        self.assertEqual(client.put(url, json={'ai_model': default}).status_code, 200)
        self.assertEqual(read()['ai_model_policy']['selected'], default)
        self.assertEqual(client.put(url, json={'ai_model': ''}).status_code, 200)
        following = read()
        self.assertEqual(following['ai_model_policy']['selected'], '')
        self.assertEqual(following['ai_model'], default)
        self.assertEqual(ai_config.load_ai_prefs()['purpose_models'], other)

    async def test_sms_analysis_uses_central_purpose_instead_of_legacy_db_model(self):
        from backend import judicial_messages as jm

        item=ai_custom.save({'name':'fixture','api_url':'https://example.test/v1','api_key':'fixture','protocol':'chat','models':['wire']})
        ai_config.refresh_custom_models();model=item['id']+':wire'
        ai_config.save_ai_prefs({'purpose_models':{'judicial_messages':model}})
        client, get_db = case_manager_client(Path(self.directory.name) / 'sms-fixture.db')
        self.addCleanup(client.close)
        with get_db() as conn:
            conn.execute("UPDATE case_manager_message_settings SET ai_model='deepseek-chat',ai_enabled=1 WHERE id=1")
            conn.execute("""INSERT INTO case_manager_judicial_messages(id,fingerprint,service,received_at,raw_body,created_at,updated_at)
                          VALUES(1,'fixture','manual-text','2026-10-20','匿名通知','2026-10-20','2026-10-20')""")
        calls=[]
        async def call(selected,messages,**options):
            calls.append(selected)
            return {'choices':[{'message':{'content':'{}'}}]}, selected
        with patch.object(jm, 'call_ai_with_fallback', new=call):
            response = client.post('/api/case-manager/judicial-messages/1/reanalyze')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(calls,[model]);self.assertEqual(response.json()['ai_model'],model)

    def test_custom_validation_rejects_bad_urls_models_and_protocols(self):
        base={'name':'测试','api_url':'https://example.test/v1','api_key':'fixture-credential','protocol':'chat','models':['model']}
        for change in [{'api_url':'http://example.test/v1'},{'api_url':'https://user:pass@example.test/v1'},{'api_url':'https://example.test/v1?key=secret'},{'models':['<script>']},{'models':[]},{'protocol':'unknown'}]:
            with self.assertRaises(ValueError):ai_custom.save({**base,**change})
        provider=ai_custom.save(base);self.assertEqual(provider['api_url'],'https://example.test/v1/chat/completions')
        changed=ai_custom.save({'protocol':'responses'},provider['id'])
        self.assertEqual(changed['api_url'],'https://example.test/v1/responses')
        self.assertEqual(ai_custom.chat_options(provider['id']+':kimi-k3',1024,0)['temperature'],1.0)

    async def test_custom_chat_and_responses_send_the_configured_wire_model(self):
        from contextlib import asynccontextmanager
        sent=[]
        class Client:
            async def post(self,url,headers,json):
                sent.append((url,headers,json))
                if url.endswith('/responses'):
                    return httpx.Response(200,json={'status':'completed','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':'OK'}]}]})
                return httpx.Response(200,json={'choices':[{'message':{'content':'OK'}}]})
        @asynccontextmanager
        async def factory(**kwargs):yield Client()
        for protocol in ['chat','responses']:
            item=ai_custom.save({'name':protocol,'api_url':'https://example.test/v1','api_key':'fixture','protocol':protocol,'models':['wire-model']})
            ai_config.refresh_custom_models();model=item['id']+':wire-model'
            with patch.object(ai_client,'ai_http_client',factory):
                result,actual=await ai_client.call_ai_with_fallback(model,[{'role':'user','content':'测试'}])
            self.assertEqual(actual,model);self.assertEqual(result['choices'][0]['message']['content'],'OK')
            self.assertEqual(sent[-1][2]['model'],'wire-model')
            self.assertEqual(sent[-1][1]['Authorization'],'Bearer fixture')
            if protocol=='responses':self.assertFalse(sent[-1][2]['store']);self.assertNotIn('messages',sent[-1][2])

    async def test_custom_reasoning_declarations_preserve_private_model_and_partial_updates(self):
        args = main.AIProviderUpdate(
            name='测试服务', api_url='https://example.test/v1', api_key='fixture-credential-only',
            models=['private/a:v2', 'private/b'], vision_models=['private/b'],
            reasoning_models={'private/a:v2': ['high', 'none', 'medium', 'low']})
        public = (await main.add_custom_ai_provider(args, self.request))['provider']
        identifier = public['id']
        expected = {'private/a:v2': ['none', 'low', 'medium', 'high']}
        self.assertEqual(public['reasoning_models'], expected)
        self.assertNotIn('fixture-credential-only', json.dumps(public))
        listing = await main.list_ai_ask_models()
        models = next(group['models'] for group in listing['groups'] if group['provider'] == identifier)
        self.assertEqual(models[0]['reasoning_levels'], ['fast', 'low', 'medium', 'high'])
        self.assertNotIn('reasoning_default', models[0])
        self.assertNotIn('reasoning_levels', models[1])
        updated = await main.update_ai_provider(identifier, main.AIProviderUpdate(protocol='responses'), self.request)
        self.assertEqual(updated['provider']['reasoning_models'], expected)
        self.assertEqual(ai_custom.find(identifier)['reasoning_models'], expected)
        for invalid in ([], {'other': ['low', 'high']}, {'private/b': 'low'}, {'private/b': ['low']},
                        {'private/b': ['low', 'low']}, {'private/b': ['unknown', 'low']}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                ai_custom.save({'reasoning_models': invalid}, identifier)
        self.assertEqual(ai_custom.find(identifier)['reasoning_models'], expected)
        cleared = await main.update_ai_provider(identifier, main.AIProviderUpdate(reasoning_models={}), self.request)
        self.assertEqual(cleared['provider']['reasoning_models'], {})
        self.assertEqual(cleared['provider']['vision_models'], ['private/b'])
        listing = await main.list_ai_ask_models()
        models = next(group['models'] for group in listing['groups'] if group['provider'] == identifier)
        self.assertNotIn('reasoning_levels', models[0])
        self.assertEqual(ai_custom.resolve(identifier + ':private/a:v2')[1], 'fixture-credential-only')

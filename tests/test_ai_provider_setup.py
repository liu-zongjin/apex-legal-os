"""Anonymous setup requests with isolated settings and a mock provider transport."""
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI, HTTPException

from backend import ai_config, main


class AIProviderSetupTests(unittest.IsolatedAsyncioTestCase):
    key = "fixture-only-secret"
    first = "deepseek-flash"
    second = "qianwen:qwen3.8-flash"
    reply = {"choices": [{"message": {"role": "assistant", "content": "OK"}}]}

    async def asyncSetUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.callback(main._reload_ai_runtime)
        stack.enter_context(patch.dict(os.environ, {"LEGAL_KB_CONFIG_DIR": str(self.root)}))
        for definition in main.AI_PROVIDER_DEFINITIONS.values():
            for item in ("key_name", "url_name"):
                os.environ.pop(definition[item], None)
        stack.enter_context(patch.dict(main._AI_PROVIDER_TEST_RESULTS, {}, clear=True))
        stack.enter_context(patch.dict(main._AI_PROVIDER_BALANCES, {}, clear=True))
        main._reload_ai_runtime()
        self.secrets = self.root / "local_ai_secrets.py"
        self.prefs = self.root / "local_ai_prefs.json"
        self.calls = []
        self.respond = lambda req: httpx.Response(200, json=self.reply)
        self.app = app = FastAPI()
        app.post("/api/ai-providers/{provider_id}/setup")(main.setup_ai_provider)
        app.get("/api/ai-providers/{provider_id}/balance")(main.get_ai_provider_balance)
        app.get("/api/ai-providers")(main.list_ai_providers)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000")
        self.addAsyncCleanup(self.client.aclose)
        factory = httpx.AsyncClient

        def transport(request):
            self.calls.append(request)
            return self.respond(request)

        def mock_client(**kwargs):
            self.assertIs(kwargs["follow_redirects"], False)
            return factory(transport=httpx.MockTransport(transport), **kwargs)

        stack.enter_context(patch.object(httpx, "AsyncClient", side_effect=mock_client))

    def payload(self, **fields):
        data = dict(api_key=self.key, model=self.first, make_default=True, enable_model=True,
                    expected_default_provider=ai_config.load_ai_prefs()["default_provider"],
                    expected_default_model=ai_config.effective_default_model())
        data.update(fields)
        return data

    async def submit(self, data, provider="deepseek", status=200, origin="http://localhost:8000"):
        response = await self.client.post("/api/ai-providers/" + provider + "/setup",
                                          json=data, headers={"origin": origin})
        self.assertEqual(response.status_code, status, response.text)
        self.assertNotIn(self.key, response.text)
        self.assertNotIn(self.key, str(main._AI_PROVIDER_TEST_RESULTS))
        return response.json()

    async def test_balance_route_updates_the_catalog_and_clears_failed_refreshes(self):
        path = "/api/ai-providers/deepseek/balance"
        balance = {"ok": True, "balance": 8.5, "currency": "CNY"}
        failure = {"ok": False, "message": "余额服务不可用"}
        with patch.object(main, "_fetch_ai_provider_balance", side_effect=[balance, failure]) as fetch:
            with patch.object(main, "require_remote_management_enabled", side_effect=HTTPException(403)):
                self.assertEqual((await self.client.get(path)).status_code, 403)
            fetch.assert_not_awaited()
            for result in (balance, failure):
                self.assertEqual((await self.client.get(path)).json(), result)
                providers = (await self.client.get("/api/ai-providers")).json()["providers"]
                deepseek = next(provider for provider in providers if provider["id"] == "deepseek")
                self.assertEqual(deepseek["balance"], result if result["ok"] else None)

    async def test_case_recognition_and_contacts_use_the_current_default_after_provider_switch(self):
        from backend import case_contacts, case_notice_recognition, case_party_directory
        from backend.case_manager_values import norm

        sent_models = []

        async def answer(model, messages, **options):
            sent_models.append(model)
            return {"choices": [{"message": {"content": "{}"}}]}, model

        case_contacts.register_contact_routes(self.app, norm, ai_call=answer)
        case_party_directory.register_party_directory_routes(self.app, main.get_db)
        with patch.object(case_notice_recognition, "call_ai_with_fallback", answer):
            for provider, model in (("deepseek", self.first), ("qianwen", self.second)):
                with self.subTest(provider=provider):
                    await self.submit(self.payload(model=model), provider)
                    sent_models.clear()
                    opponent = await self.client.post("/api/case-manager/opponents/recognize", data={"text": "匿名资料"})
                    self.assertEqual(opponent.status_code, 200, opponent.text)
                    self.assertEqual(opponent.json()["ai"]["requested_model"], model)
                    await case_notice_recognition.enhance_preservation_notice_with_ai("示例保全通知", {})
                    contacts = await self.client.post("/api/case-manager/contacts/ai-split", json={"text": "示例部门"})
                    self.assertEqual(contacts.status_code, 200, contacts.text)
                    self.assertEqual(sent_models, [model, model, model])

    async def test_new_judicial_inbox_uses_the_selected_default(self):
        from backend import judicial_inbox

        await self.submit(self.payload())
        with patch.object(main, "DB_PATH", self.root / "anonymous.db"):
            main.init_db()
            judicial_inbox._ensure_schema(main.get_db)
            with main.get_db() as conn:
                row = conn.execute("SELECT ai_model FROM case_manager_message_settings WHERE id=1").fetchone()
            self.assertEqual(row["ai_model"], self.first)

    async def test_new_install_enables_only_selected_deepseek_model_after_verified_response(self):
        before = ai_config.load_ai_prefs()
        self.assertIn(self.first, before["hidden_models"])
        self.assertTrue(main._provider_payload("deepseek")["setup_supported"])
        self.assertTrue(main._provider_payload("qianwen")["setup_supported"])
        self.assertFalse(main._provider_payload("opencode")["setup_supported"])
        self.assertEqual(main._provider_payload("opencode")["portal_url"], "https://opencode.ai/console")
        no_consent = self.payload()
        del no_consent["enable_model"]
        await self.submit(no_consent, status=409)
        await self.submit(self.payload(model="deepseek-v4-pro"), status=409)
        self.assertFalse(self.calls)
        main._AI_PROVIDER_BALANCES.update(deepseek={"old": 1}, qianwen={"old": 2})
        result = await self.submit(self.payload())
        self.assertTrue(result["ok"])
        self.assertIsInstance(result["latency_ms"], int)
        self.assertEqual(result["default_model"], self.first)
        self.assertEqual(result["default_provider"], "deepseek")
        self.assertEqual(ai_config.DEEPSEEK_API_KEY, self.key)
        self.assertEqual(main.DEFAULT_AI_MODEL, self.first)
        self.assertEqual(main._AI_PROVIDER_BALANCES, {"qianwen": {"old": 2}})
        self.assertTrue(main._provider_payload("deepseek")["test"]["ok"])
        self.assertEqual(ai_config.load_ai_prefs()["hidden_models"],
                         [model for model in before["hidden_models"] if model != self.first])
        self.assertEqual(len(self.calls), 1)
        request = self.calls[0]
        self.assertEqual(str(request.url), main.AI_PROVIDER_DEFINITIONS["deepseek"]["default_url"])
        self.assertEqual(request.headers["Authorization"], "Bearer " + self.key)
        body = json.loads(request.content)
        self.assertEqual(body["messages"], [{"role": "user", "content": "回复 OK"}])
        self.assertEqual(body["model"], self.first)
        self.assertEqual(body["thinking"]["type"], "disabled")
        self.assertLessEqual(body["max_tokens"], 16)

    async def test_qianwen_wire_and_preservation_of_existing_preferences_and_other_secrets(self):
        main._write_local_ai_settings({"OTHER_SETTING": "fixture-other", "DEEPSEEK_API_KEY": "other-service-fixture"})
        prefs = ai_config.load_ai_prefs()
        prefs.update(default_provider="opencode", purpose_models={"summary": "opencode:deepseek-flash"})
        ai_config.save_ai_prefs(prefs)
        main._reload_ai_runtime()
        prefs_before = self.prefs.read_bytes()
        await self.submit(self.payload(model=self.second, make_default=False, enable_model=False), "qianwen")
        self.assertEqual(self.prefs.read_bytes(), prefs_before)
        self.assertEqual(ai_config.QIANWEN_API_KEY, self.key)
        self.assertEqual(ai_config.DEEPSEEK_API_KEY, "other-service-fixture")
        self.assertEqual(ai_config._local_ai_secrets.OTHER_SETTING, "fixture-other")
        self.assertEqual(str(self.calls[0].url), ai_config.QIANWEN_CHAT_URL)
        body = json.loads(self.calls[0].content)
        self.assertEqual(body["model"], "qwen3.8-flash")
        self.assertFalse(body["enable_thinking"])
        self.assertFalse(body["stream"])
        before = self.secrets.read_bytes()
        await self.submit(self.payload(model=self.second), "qianwen", status=409)
        next_request = self.payload(model=self.second)
        del next_request["api_key"]
        await self.submit(next_request, "qianwen")
        self.assertEqual(self.secrets.read_bytes(), before)
        updated = ai_config.load_ai_prefs()
        self.assertEqual(updated["default_provider"], "qianwen")
        self.assertEqual(updated["default_model"], self.second)
        self.assertEqual(updated["purpose_models"], prefs["purpose_models"])
        self.assertEqual(updated["hidden_models"], prefs["hidden_models"])

    async def test_managed_key_reusable_but_never_written_or_overwritten(self):
        os.environ["QIANWEN_API_KEY"] = self.key
        main._reload_ai_runtime()
        await self.submit(self.payload(model=self.second), "qianwen", status=409)
        result = await self.submit(self.payload(model=self.second, api_key="", make_default=False), "qianwen")
        self.assertTrue(result["ok"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0].headers["Authorization"], "Bearer " + self.key)
        self.assertFalse(self.secrets.exists())
        self.assertFalse(self.prefs.exists())

    async def test_enabling_hidden_qianwen_does_not_move_other_defaults(self):
        prefs = ai_config.load_ai_prefs()
        prefs["hidden_models"] = [self.first, self.second, "qianwen:qwen4-max"]
        prefs["purpose_models"] = {"summary": "opencode:deepseek-flash"}
        ai_config.save_ai_prefs(prefs)
        await self.submit(self.payload(model=self.second, make_default=False, enable_model=False), "qianwen", status=409)
        self.assertFalse(self.calls)
        await self.submit(self.payload(model=self.second, make_default=False), "qianwen")
        self.assertEqual(ai_config.load_ai_prefs(), dict(prefs, hidden_models=[self.first, "qianwen:qwen4-max"]))

    async def test_rejects_cross_origin_untrusted_and_invalid_requests_before_contact(self):
        await self.submit(self.payload(), origin="https://untrusted.example", status=403)
        with patch.object(main, "require_remote_management_enabled", side_effect=HTTPException(403, "管理受限")):
            await self.submit(self.payload(), status=403)
        for fields in (
            {"api_key": ""}, {"api_key": "https://example.invalid"}, {"api_key": "Bearer " + self.key},
            {"api_key": "sk-***"}, {"api_key": {"private": self.key}},
            {"make_default": "false"}, {"enable_model": "true"}, {"api_url": "https://other.example"},
            {"model": self.second}, {"model": "deepseek-invented"},
        ):
            with self.subTest(field=list(fields)):
                await self.submit(self.payload(**fields), status=400)
        await self.submit(self.payload(model=self.second, api_key="sk-sp-fixture"), "qianwen", status=400)
        for provider in ("custom_fixture", "opencode", "siliconflow"):
            await self.submit(self.payload(), provider, status=400)
        malformed = await self.client.post("/api/ai-providers/deepseek/setup", content='{"api_key":"' + self.key,
                                           headers={"content-type": "application/json"})
        self.assertEqual(malformed.status_code, 400)
        self.assertNotIn(self.key, malformed.text)
        await self.submit(self.payload(expected_default_provider="changed"), status=409)
        await self.submit(self.payload(expected_default_model="changed"), status=409)
        os.environ["DEEPSEEK_API_URL"] = "https://other.example/chat/completions"
        main._reload_ai_runtime()
        self.assertFalse(main._provider_payload("deepseek")["setup_supported"])
        await self.submit(self.payload(), status=400)
        self.assertFalse(self.calls)
        self.assertFalse(self.secrets.exists())
        self.assertFalse(self.prefs.exists())

    async def test_failed_probes_never_disclose_details_or_save_any_settings(self):
        def timeout(request):
            raise httpx.ReadTimeout(self.key)

        for name, response, hint in (
            ("redirect", httpx.Response(302, headers={"location": "https://other.example"}), "跳转"),
            ("denied", httpx.Response(401, text=self.key), "密钥"),
            ("balance", httpx.Response(402, text=self.key), "余额不足"),
            ("arrears", httpx.Response(403, json={"code": "Arrearage", "message": self.key}), "余额不足"),
            ("slow", timeout, "超时"),
            ("html", httpx.Response(200, text=self.key), "有效"),
            ("blank", httpx.Response(200, json={"choices": [{"message": {"content": " "}}]}), "有效"),
            ("wrong", httpx.Response(200, json={"choices": [{"message": {"role": "user", "content": self.key}}]}), "有效"),
        ):
            with self.subTest(case=name):
                self.respond = response if callable(response) else lambda req: response
                before = len(self.calls)
                result = await self.submit(self.payload(), status=502)
                self.assertEqual(len(self.calls), before + 1)
                self.assertIn(hint, result["detail"])
                self.assertFalse(main._AI_PROVIDER_TEST_RESULTS["deepseek"]["ok"])
                self.assertFalse(self.secrets.exists())
                self.assertFalse(self.prefs.exists())
                self.assertIn(self.first, ai_config.load_ai_prefs()["hidden_models"])

    async def test_concurrent_settings_change_wins_without_overwrite(self):
        def change_prefs(request):
            prefs = ai_config.load_ai_prefs()
            prefs["purpose_models"] = {"summary": self.second}
            ai_config.save_ai_prefs(prefs)
            return httpx.Response(200, json=self.reply)

        self.respond = change_prefs
        await self.submit(self.payload(), status=409)
        self.assertEqual(ai_config.load_ai_prefs()["purpose_models"], {"summary": self.second})
        self.assertFalse(self.secrets.exists())

        def change_key(request):
            main._write_local_ai_settings({"DEEPSEEK_API_KEY": "newer-fixture-key"})
            main._reload_ai_runtime()
            return httpx.Response(200, json=self.reply)

        self.respond = change_key
        await self.submit(self.payload(), status=409)
        self.assertEqual(ai_config.DEEPSEEK_API_KEY, "newer-fixture-key")
        self.assertNotIn(self.key, self.secrets.read_text())
        self.assertNotIn("deepseek", main._AI_PROVIDER_TEST_RESULTS)

    async def test_failed_second_write_rolls_back_first_without_cache_or_runtime_changes(self):
        main._write_local_ai_settings({"OTHER_SETTING": "preserve"})
        main._reload_ai_runtime()
        before = self.secrets.read_bytes()
        with patch.object(ai_config, "save_ai_prefs", side_effect=OSError(self.key)):
            await self.submit(self.payload(), status=500)
        self.assertEqual(self.secrets.read_bytes(), before)
        self.assertFalse(ai_config.DEEPSEEK_API_KEY)
        self.assertFalse(self.prefs.exists())
        self.assertNotIn("deepseek", main._AI_PROVIDER_TEST_RESULTS)
        with patch.object(main, "_write_local_ai_settings", side_effect=OSError(self.key)):
            await self.submit(self.payload(), status=500)
        self.assertEqual(self.secrets.read_bytes(), before)
        self.assertFalse(self.prefs.exists())

    async def test_reload_failure_restores_fresh_install_with_no_files(self):
        with patch.object(main, "_reload_ai_runtime", side_effect=[RuntimeError(self.key), None]):
            await self.submit(self.payload(), status=500)
        self.assertFalse(self.secrets.exists())
        self.assertFalse(self.prefs.exists())
        self.assertNotIn("deepseek", main._AI_PROVIDER_TEST_RESULTS)

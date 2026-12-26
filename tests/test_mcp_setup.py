"""MCP onboarding against anonymous in-process services and temporary settings."""
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI, HTTPException

from backend import ai_config, finchina_mcp, pkulaw_mcp, qcc_mcp, yuandian_mcp
from backend import mcp_manager as manager


INITIALIZED = {
    "jsonrpc": "2.0", "id": 1,
    "result": {"protocolVersion": "2025-03-26", "capabilities": {},
               "serverInfo": {"name": "fixture", "version": "1"}},
}


class MCPSetupTests(unittest.IsolatedAsyncioTestCase):
    key = "anonymous-fixture-key"
    prefix = "/api/mcp-servers"

    async def asyncSetUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.path = root / "local_ai_secrets.py"
        stack.enter_context(patch.dict(os.environ, {"LEGAL_KB_CONFIG_DIR": str(root)}))
        names = set(manager._CONFIG_NAMES) | {f"PKULAW_{k.upper()}_URL" for k in pkulaw_mcp._DEFAULT_URLS}
        for name in names:
            os.environ.pop(name, None)
        stack.enter_context(patch.object(manager, "_LOCAL_SECRETS_PATH", self.path))
        stack.enter_context(patch.object(manager, "_ORIGINAL_ENV", {}))
        stack.enter_context(patch.object(manager, "_TEST_RESULTS", {}))
        stack.enter_context(patch.object(manager, "platform_enabled", return_value=False))
        stack.enter_context(patch.object(manager.quark_drive_mcp, "usage_status", return_value={}))
        stack.enter_context(patch.object(ai_config, "_local_ai_secrets", SimpleNamespace()))
        for name in names:
            stack.enter_context(patch.object(ai_config, name, "", create=True))
        for module, name in [(pkulaw_mcp, "PKULAW_MCP_AUTHORIZATION"), (qcc_mcp, "QCC_MCP_AUTHORIZATION"),
                             (finchina_mcp, "FINCHINA_API_KEY"), (finchina_mcp, "FINCHINA_MCP_URL")]:
            stack.enter_context(patch.object(module, name, ""))
        stack.enter_context(patch.object(yuandian_mcp, "_codex_server_config",
                                         return_value=("https://fixture.invalid", "")))
        self.authorize = Mock()
        app = FastAPI()
        manager.register_mcp_manager_routes(app, self.authorize)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost")
        self.addAsyncCleanup(self.client.aclose)
        self.calls = []
        self.respond = lambda: httpx.Response(200, json=INITIALIZED)
        factory = httpx.AsyncClient

        def transport(request):
            self.calls.append(request)
            return self.respond()

        def provider(**kwargs):
            self.assertIs(kwargs["follow_redirects"], False)
            return factory(transport=httpx.MockTransport(transport), **kwargs)

        stack.enter_context(patch.object(httpx, "AsyncClient", side_effect=provider))

    async def submit(self, service="yuandian_case", key=None, status=200, **options):
        if "json" not in options and "content" not in options:
            options["json"] = {} if key is None else {"api_key": key}
        response = await self.client.post(f"{self.prefix}/{service}/setup", **options)
        self.assertEqual(response.status_code, status, response.text)
        self.assertNotIn(self.key, response.text)
        self.assertNotIn(self.key, str(manager._TEST_RESULTS))
        return response.json()

    async def cards(self):
        response = await self.client.get(self.prefix)
        self.assertNotIn(self.key, response.text)
        return {item["id"]: item for item in response.json()["servers"]}

    async def test_one_initialize_per_group_persists_only_key_and_synchronizes_adapters(self):
        ai_config._local_ai_secrets.OTHER = "preserved"
        manager._TEST_RESULTS["yuandian_law"] = {"ok": False}
        bearer = "Bearer " + self.key
        for service, group, count, value in [
            ("yuandian_case", "yuandian", 2, self.key),
            ("pkulaw_law", "pkulaw", 2, "Authorization: " + bearer),
            ("qcc_company", "qcc", 10, bearer),
            ("finchina", "finchina", 1, "x-api-key: " + self.key),
        ]:
            with self.subTest(service=service):
                before = (await self.cards())[service]
                self.assertTrue(before["setup_supported"])
                self.assertFalse(before["configured"])
                result = await self.submit(service, value)
                self.assertTrue(result["ok"])
                self.assertEqual(result["shared_count"], count)
                self.assertIsInstance(result["latency_ms"], int)
                self.assertEqual(len(self.calls), 1)
                call = self.calls.pop()
                self.assertEqual(str(call.url), before["url"])
                self.assertEqual(json.loads(call.content)["method"], "initialize")
                if group == "finchina":
                    self.assertEqual(call.headers["x-api-key"], self.key)
                    self.assertNotIn("Authorization", call.headers)
                else:
                    self.assertEqual(call.headers["Authorization"], bearer)
                    self.assertNotIn("x-api-key", call.headers)
                peers = [card for card in (await self.cards()).values() if card["setup_group"] == group]
                self.assertEqual(len(peers), count)
                self.assertTrue(all(card["configured"] and card["has_key"] for card in peers))
                self.assertEqual([card["id"] for card in peers if card["test"]], [service])
        self.assertEqual(yuandian_mcp.server_config("law"), ((await self.cards())["yuandian_law"]["url"], bearer))
        self.assertEqual(pkulaw_mcp.server_config("case_semantic")[1], bearer)
        self.assertEqual(qcc_mcp.server_config("risk")[1], bearer)
        self.assertEqual(finchina_mcp.FINCHINA_API_KEY, self.key)
        saved = ai_config._load_local_secrets()
        self.assertEqual({k: v for k, v in vars(saved).items() if k.isupper()}, {
            "OTHER": "preserved", "YUANDIAN_MCP_AUTHORIZATION": bearer,
            "QCC_MCP_AUTHORIZATION": bearer, "PKULAW_MCP_AUTHORIZATION": bearer, "FINCHINA_API_KEY": self.key,
        })
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    async def test_existing_and_managed_keys_can_be_checked_but_not_replaced(self):
        await self.submit(key=self.key)
        before = self.path.read_bytes()
        await self.submit("yuandian_law", "replacement", status=409)
        await self.submit("yuandian_law")
        manager._ORIGINAL_ENV["FINCHINA_API_KEY"] = self.key
        await self.submit("finchina", "replacement", status=409)
        await self.submit("finchina")
        manager._ORIGINAL_ENV["FINCHINA_API_KEY"] = ""
        await self.submit("finchina", self.key, status=409)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.calls[1].headers["Authorization"], "Bearer " + self.key)
        self.assertEqual(self.calls[2].headers["x-api-key"], self.key)
        self.assertEqual(self.path.read_bytes(), before)

    async def test_group_checks_all_addresses_before_transmitting_a_new_key(self):
        for service, name in [("yuandian_case", "YUANDIAN_LAW_MCP_URL"),
                              ("pkulaw_law", "PKULAW_CITATION_VALIDATOR_URL"),
                              ("qcc_company", "QCC_DOCUMENT_MCP_URL"), ("finchina", "FINCHINA_MCP_URL")]:
            with patch.dict(os.environ, {name: "https://fixture.invalid"}):
                self.assertFalse((await self.cards())[service]["setup_supported"])
                await self.submit(service, self.key, status=409)
        self.assertFalse(self.calls)
        self.assertFalse(self.path.exists())

    async def test_rejects_foreign_origin_disabled_management_and_unexpected_input(self):
        self.authorize.side_effect = HTTPException(403, "disabled")
        await self.submit(key=self.key, status=403)
        self.authorize.side_effect = None
        await self.submit(key=self.key, status=403, headers={"Origin": "https://fixture.invalid"})
        await self.submit("unknown", self.key, status=404)
        for service in ["national_law", "aluris", "qcc_document_mcp", "quark_drive", "qq_mail"]:
            await self.submit(service, self.key, status=400)
        for key in ("", "Bearer", "https://fixture.invalid", "masked...key", "sk-••••",
                    self.key + "\r\nX-Extra: value", "x-api-key: " + self.key, "a" * 9000, [self.key]):
            await self.submit(key=key, status=400)
        await self.submit(status=400, json={"url": "https://fixture.invalid", "api_key": self.key})
        await self.submit(status=400, content=self.key, headers={"Content-Type": "text/plain"})
        self.assertFalse(self.calls)
        self.assertFalse(self.path.exists())

    async def test_refused_redirect_malformed_and_rpc_failures_never_save_or_reflect_credentials(self):
        for response in [
            httpx.Response(307, headers={"Location": "https://fixture.invalid"}),
            httpx.Response(401, text=self.key), httpx.Response(200, text="<html>login</html>"),
            httpx.Response(200, json={**INITIALIZED, "id": 2}),
            httpx.Response(200, json={**INITIALIZED, "error": {"message": self.key}}),
            httpx.Response(200, json={**INITIALIZED, "result": {}}),
            httpx.Response(200, text="data: " + json.dumps({**INITIALIZED, "id": True}) + "\n\n"),
        ]:
            self.respond = lambda: response
            await self.submit(key=self.key, status=502)
            self.assertEqual(len(self.calls), 1)
            self.calls.clear()
            self.assertFalse(self.path.exists())
            self.assertFalse((await self.cards())["yuandian_case"]["configured"])

    async def test_stream_stops_after_matching_event_without_waiting_for_close(self):
        class Events(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b": ping\n\nevent: message\ndata: {\"jsonrpc\":\"2.0\",\"method\":\"progress\"}\n\n"
                yield b"data: " + json.dumps(INITIALIZED).encode() + b"\n\n"
                raise AssertionError("expected the handshake to finish without reading another event")

        self.respond = lambda: httpx.Response(200, stream=Events(), headers={"Content-Type": "text/event-stream"})
        await self.submit(key=self.key)

    async def test_concurrent_update_stops_save_and_does_not_claim_success(self):
        def changed():
            self.path.write_text("OTHER = 'changed'\n", encoding="utf-8")
            return httpx.Response(200, json=INITIALIZED)

        self.respond = changed
        await self.submit(key=self.key, status=409)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "OTHER = 'changed'\n")
        self.assertNotIn("yuandian_case", manager._TEST_RESULTS)
        self.respond = lambda: httpx.Response(200, json=INITIALIZED)
        await self.submit(key=self.key, status=409)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "OTHER = 'changed'\n")

    async def test_clearing_saved_key_does_not_activate_an_unrelated_legacy_account(self):
        await self.submit(key=self.key)
        with patch.object(yuandian_mcp, "_codex_server_config", return_value=("", "foreign-key")):
            result = await self.client.put(self.prefix + "/yuandian_case", json={"clear_key": True})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(yuandian_mcp.server_config("law")[1], "")
            self.assertFalse((await self.cards())["yuandian_case"]["has_key"])

    async def test_failed_replace_preserves_existing_settings(self):
        ai_config._local_ai_secrets.OTHER = "preserved"
        manager._write_local_settings({})
        before = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=PermissionError()):
            await self.submit(key=self.key, status=500)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse((await self.cards())["yuandian_case"]["configured"])
        self.assertFalse(list(self.path.parent.glob("*.tmp")))

    async def test_local_qcc_command_never_overwrites_the_online_document_url_or_authorization(self):
        command = "npx -y qcc-document-mcp@1"
        ai_config._local_ai_secrets.QCC_DOCUMENT_MCP_URL = command
        self.assertEqual((await self.cards())["qcc_document_mcp"]["url"], command)
        await self.submit("qcc_company", self.key)
        response = await self.client.put(self.prefix + "/qcc_document_mcp",
                                         json={"url": command, "api_key": "local-only"})
        self.assertEqual(response.status_code, 200)
        cards = await self.cards()
        remote, local = cards["qcc_document"], cards["qcc_document_mcp"]
        self.assertTrue(remote["url"].startswith("https://agent.qcc.com/"))
        self.assertEqual(qcc_mcp.server_config("document"), (remote["url"], "Bearer " + self.key))
        self.assertEqual(local["url"], command)
        self.assertFalse(local["setup_supported"])
        self.assertFalse(local["setup_group"])
        self.assertTrue(local["has_key"])
        response = await self.client.put(self.prefix + "/qcc_document", json={"clear_key": True})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(qcc_mcp.server_config("company")[1])
        self.assertTrue((await self.cards())["qcc_document_mcp"]["has_key"])

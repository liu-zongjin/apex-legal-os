"""Anonymous setup journeys. No browser, live account, installer or network calls."""
import asyncio
import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI

from backend import mcp_manager, quark_setup
from backend import quark_drive_mcp as drive


def package(extra=()):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in ("scripts/install.sh", "scripts/quark-drive.cjs", "SKILL.md", "references/auth.md",
                     "codex/config.json", *extra):
            archive.writestr("official/" + name, "fixture")
    return buffer.getvalue()


class SetupTests(unittest.IsolatedAsyncioTestCase):
    prefix = "/api/quark-drive/setup/"

    async def asyncSetUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(drive, "_DEPLOYED_SKILL_DIR", ""))
        stack.enter_context(patch.object(drive, "DEFAULT_SKILL_DIR", self.root / "codex"))
        stack.enter_context(patch.object(drive, "PRIVATE_SKILL_DIR", self.root / "private" / "quarkclouddrive"))
        stack.enter_context(patch.object(drive, "_node_binary", return_value="/fixture/node"))
        stack.enter_context(patch.object(drive, "_CLI_LOCK", None))
        stack.enter_context(patch.object(quark_setup, "platform_enabled", return_value=True))
        stack.enter_context(patch.object(mcp_manager, "platform_enabled", return_value=True))
        self.setup = stack.enter_context(patch.object(quark_setup, "setup", quark_setup.QuarkSetup()))
        self.cli = stack.enter_context(patch.object(drive, "_run_process", new=AsyncMock(side_effect=self.process)))
        self.download = stack.enter_context(patch.object(quark_setup, "_download_package", new=AsyncMock(return_value=package())))
        self.node = "v20.0.0"
        self.code = 0
        self.delay = asyncio.Event()
        self.delay.set()
        app = FastAPI()
        mcp_manager.register_mcp_manager_routes(app, lambda request: None)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1080)), base_url="http://localhost:8000",
        )
        self.addAsyncCleanup(self.client.aclose)

    async def process(self, node, *args, **options):
        self.assertEqual(node, "/fixture/node")
        if args == ("--version",):
            return 0, self.node, ""
        if args[-1] == "--version":
            self.assertTrue(Path(args[0]).is_file())
            return 0, "2.0.0", ""
        self.assertIn(args[1], ("login", "get-user-info"))
        self.assertNotIn("--token", args)
        await self.delay.wait()
        return 0, json.dumps({"type": "result", "code": self.code, "msg": "private",
                              "data": {"secret": "never-expose"}}), ""

    async def action(self, name):
        response = await self.client.post(self.prefix + name, json={}, headers={"origin": "http://localhost:8000"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("never-expose", response.text)
        return response.json()

    async def status(self):
        response = await self.client.get(self.prefix + "status")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    async def card(self):
        response = await self.client.get("/api/mcp-servers")
        return next(item for item in response.json()["servers"] if item["id"] == "quark_drive")

    async def test_missing_or_old_node_does_not_run_installer(self):
        for version in ("", "v15.3.0"):
            self.node = version
            state = await self.status()
            self.assertFalse(state["node_ready"])
            self.assertIsNone(state["authenticated"])
            self.assertFalse((await self.card())["configured"])
            for command in ("install", "login", "check"):
                response = await self.client.post(self.prefix + command, json={})
                self.assertEqual(response.status_code, 400)
                self.assertIn("Node.js", response.json()["detail"])
        self.download.assert_not_awaited()
        self.assertTrue(all(call.args == ("/fixture/node", "--version") for call in self.cli.await_args_list))

    async def test_fresh_install_browser_authorization_and_recheck(self):
        self.assertFalse((await self.status())["installed"])
        self.download.assert_not_awaited()
        installed = await self.action("install")
        self.assertTrue(installed["installed"])
        self.assertIsNone(installed["authenticated"])
        self.assertFalse(installed["ready"])
        self.assertEqual(drive.skill_dir(), drive.PRIVATE_SKILL_DIR)
        self.assertFalse((drive.skill_dir() / "codex/config.json").exists())
        self.assertTrue((drive.skill_dir() / "references/auth.md").exists())
        self.assertFalse(drive.DEFAULT_SKILL_DIR.exists())
        self.assertFalse((await self.card())["usable"])
        self.code = -1408
        self.assertIs((await self.action("check"))["authenticated"], False)
        self.code = 0
        self.delay.clear()
        self.assertTrue((await self.action("login"))["login_pending"])
        first = self.setup.login_task
        self.assertTrue((await self.action("login"))["login_pending"])
        self.assertIs(first, self.setup.login_task)
        self.assertTrue((await self.status())["login_pending"])
        self.delay.set()
        await asyncio.wait_for(first, timeout=2)
        self.assertTrue((await self.status())["ready"])
        self.assertTrue((await self.action("check"))["authenticated"])
        card = await self.card()
        self.assertTrue(card["usable"])
        self.assertTrue(card["quark_setup"]["ready"])
        self.download.assert_awaited_once()
        self.assertEqual(sum("login" in call.args for call in self.cli.await_args_list), 1)

    async def test_reuses_installed_skill_and_distinguishes_unknown_from_expired(self):
        quark_setup._unpack_package(package(), drive.DEFAULT_SKILL_DIR)
        self.assertTrue((await self.action("install"))["installed"])
        self.download.assert_not_awaited()
        self.assertEqual(drive.skill_dir(), drive.DEFAULT_SKILL_DIR)
        self.code = -118
        await self.action("login")
        await self.setup.login_task
        self.assertTrue((await self.status())["authenticated"])
        self.code = -1
        failed = await self.action("check")
        self.assertIsNone(failed["authenticated"])
        self.assertFalse(failed["ready"])
        self.assertIn("无法核验", failed["detail"])
        self.code = -1408
        self.assertFalse((await self.action("check"))["authenticated"])

    async def test_rejected_paths_and_requests_cannot_start_a_command(self):
        for url, kwargs in (
            ("login", {"json": {"command": "other"}}), ("install", {"json": {"path": "/fixture"}}),
            ("login?path=/fixture", {"json": {}}), ("unsupported", {"json": {}}),
            ("install", {"json": {}, "headers": {"origin": "https://other.example"}}),
            ("login", {"json": {}, "headers": {"host": "other.example"}}),
        ):
            response = await self.client.post(self.prefix + url, **kwargs)
            self.assertIn(response.status_code, (400, 403, 404))
        response = await self.client.put("/api/mcp-servers/quark_drive", json={"url": "/fixture"})
        self.assertEqual(response.status_code, 400)
        self.cli.assert_not_awaited()
        self.download.assert_not_awaited()

    async def test_bad_archive_never_activates_or_overwrites(self):
        for malformed in (b"not an archive", package(("../outside",))):
            self.download.return_value = malformed
            response = await self.client.post(self.prefix + "install", json={})
            self.assertEqual(response.status_code, 400)
            self.assertFalse(drive.PRIVATE_SKILL_DIR.exists())
        drive.PRIVATE_SKILL_DIR.mkdir()
        existing = drive.PRIVATE_SKILL_DIR / "account"
        existing.write_text("keep", encoding="utf-8")
        response = await self.client.post(self.prefix + "install", json={})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(existing.read_text(encoding="utf-8"), "keep")


class PackageSourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_redirects_to_official_cdn_only(self):
        factory = httpx.AsyncClient
        start = "https://pdds.quark.cn/fixture.zip"
        cdn = "https://pdds-c1-cdn.quark.cn/fixture.zip"
        for location in (cdn, "https://pdds-c2-cdn.quark.cn.example/bad", "http://pdds.quark.cn/bad", start):
            calls = []

            def handler(request):
                calls.append(str(request.url))
                if len(calls) == 1:
                    return httpx.Response(200, json={"qkPan": start})
                if str(request.url) == start:
                    return httpx.Response(302, headers={"Location": location})
                self.assertEqual(str(request.url), cdn)
                return httpx.Response(200, content=b"redirected")

            def fixture_client(**kwargs):
                return factory(transport=httpx.MockTransport(handler), **kwargs)

            with patch.object(httpx, "AsyncClient", side_effect=fixture_client):
                if location == cdn:
                    self.assertEqual(await quark_setup._download_package(), b"redirected")
                else:
                    with self.assertRaises(drive.QuarkDriveMCPError):
                        await quark_setup._download_package()
                    self.assertEqual(len(calls), 5 if location == start else 2)

    async def test_official_config_and_https_package_only(self):
        allowed_url = "https://pdds.quark.cn/fixture.zip"
        factory = httpx.AsyncClient
        for url in (allowed_url, "http://pdds.quark.cn/fixture.zip", "https://other.example/fixture.zip"):
            requests = []

            def handler(request):
                requests.append(request.url)
                if len(requests) == 1:
                    self.assertEqual(str(request.url).split("?")[0], quark_setup._CONFIG_URL)
                    return httpx.Response(200, json={"data": {"config": {"qkPan": url}}})
                self.assertEqual(str(request.url), allowed_url)
                return httpx.Response(200, content=b"fixture")

            def fixture_client(**kwargs):
                return factory(transport=httpx.MockTransport(handler), **kwargs)

            with patch.object(httpx, "AsyncClient", side_effect=fixture_client):
                if url == allowed_url:
                    self.assertEqual(await quark_setup._download_package(), b"fixture")
                else:
                    with self.assertRaises(drive.QuarkDriveMCPError):
                        await quark_setup._download_package()
                    self.assertEqual(len(requests), 1)

    def test_cli_environment_excludes_provider_keys_and_global_selections(self):
        with patch.dict(os.environ, {"OTHER_KEY": "sensitive", "HOME": "/fixture", drive.FOLDER_SCOPES_ENV: "private"}):
            env = drive._runtime_env()
            self.assertNotIn("OTHER_KEY", env)
            self.assertNotIn(drive.FOLDER_SCOPES_ENV, env)
            self.assertIn("HOME", env)


@unittest.skipUnless(os.name == "posix", "夸克平台")
class AnonymousProcessTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_offline_cli_installer_search_browse_and_scoped_qa(self):
        """Run real local Node and Bash with throwaway scripts and synthetic metadata."""
        if not drive.node_ready(await drive.node_version()):
            self.skipTest("本机没有可运行的 Node")
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder).resolve()
            scripts = root / "scripts"
            scripts.mkdir()
            stack.enter_context(patch.object(drive, "_DEPLOYED_SKILL_DIR", str(root)))
            stack.enter_context(patch.object(drive, "_USAGE_PATH", root / "usage.json"))
            stack.enter_context(patch.object(drive, "_CLI_LOCK", None))
            stack.enter_context(patch.dict(os.environ, {"HOME": str(root)}))
            (scripts / "install.sh").write_text(
                'test "$PWD" = "$HOME" || exit 3\nnode --version\n'
                "echo '{\"type\":\"install_result\",\"success\":true,\"updated\":false}'\n",
                encoding="utf-8",
            )
            (scripts / "quark-drive.cjs").write_text(r"""
const fs = require("fs");
const path = require("path");
const args = process.argv.slice(2);
if (fs.realpathSync(process.cwd()) !== fs.realpathSync(process.env.HOME)) process.exit(3);
function value(name) { return args[args.indexOf(name) + 1]; }
function row(data, type="result") { console.log(JSON.stringify({code:0, type, data})); }
switch (args[0]) {
  case "search":
    if (value("--search-type") !== "dir") process.exit(4);
    fs.writeFileSync("search.jsonl", JSON.stringify({fid:"~live|F", filename:"匿名资料", category:0}));
    row({total:1});
    row({file_path:path.resolve("search.jsonl")}, "artifact");
    break;
  case "browse":
    if (value("--parent-fid") !== "~live|F" || !args.includes("--all")) process.exit(5);
    const file_path = path.join(value("--task-dir"), "browse.jsonl");
    fs.writeFileSync(file_path, JSON.stringify({fid:"~live|D", filename:"测试.pdf", category:4}));
    row({count:1, file_path, hasMore:false});
    break;
  case "qa":
    if (value("--fid-list") !== "~live|F,~live|D") process.exit(6);
    row({text_block:{text:"匿名问答已完成"}});
    break;
  default: process.exit(7);
}
""", encoding="utf-8")
            choices = (await drive.search_items("匿名资料", 0))["folders"]
            listing = await drive.browse_folder(choices[0]["fid"], choices[0]["name"])
            selected = drive.parse_ask_items(json.dumps(choices + listing["items"]))
            answer = await drive.answer_from_drive("测试金额是多少？", items=selected)
            self.assertEqual(answer["answer"], "匿名问答已完成")
            self.assertEqual(answer["scope_names"], ["匿名资料", "测试.pdf"])
            self.assertEqual(drive.usage_status()["assistant_success_count"], 1)

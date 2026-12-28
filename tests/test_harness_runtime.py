"""No network or user profile needed for the installation and credential tests."""
from contextlib import contextmanager
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import HTTPException
import httpx

from backend import harness_runtime as runtime, harness_setup as setup, harness_transport as transport
from backend.codex_client import CodexError


class Scratch(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.local = self.scratch / "component"
        self.enterContext(patch.object(setup, "local_dir", return_value=self.local))
        self.enterContext(patch.object(setup, "_STATE", dict(installing=False, progress=0, stage="")))


class Installation(Scratch):
    def wheel(self, platform="macos-arm64", corrupt=False, cancel=False):
        payload = io.BytesIO()
        with ZipFile(payload, "w") as archive:
            for name in setup._members(platform):
                archive.writestr("deepseek_harness_runtime/runtime/" + name, b"runtime")
            for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
                archive.writestr(f"deepseek_harness_runtime_bin-{setup.VERSION}.dist-info/licenses/" + name, b"license")
            archive.writestr("../../../../malformed", b"never unpack")
        data = payload.getvalue()
        artifact = platform, "tag", len(data), "dir", sha256(data).hexdigest()

        @contextmanager
        def download(*args, **kwargs):
            if cancel:
                self.assertTrue(setup.cancel()["installing"])
            response = httpx.Response(200, content=b"invalid" if corrupt else data,
                                      request=httpx.Request("GET", "https://unused.invalid"))
            yield response

        self.enterContext(patch.object(setup, "_artifact", return_value=artifact))
        self.enterContext(patch.object(setup.httpx, "stream", side_effect=download))
        probe = self.enterContext(patch.object(setup.subprocess, "run"))
        probe.return_value.returncode = 0
        probe.return_value.stdout = setup.CLI_VERSION.encode()
        return probe

    def test_explicit_install_and_repair_for_every_platform(self):
        for tag, *_ in setup._FILES.values():
            with self.subTest(platform=tag):
                probe = self.wheel(tag)
                self.assertFalse(setup.status()["installed"])
                self.assertFalse(self.local.exists())
                probe.assert_not_called()
                state = setup.install()
                self.assertTrue(state["installed"])
                self.assertTrue(state["managed"])
                self.assertEqual([p.name for p in self.local.iterdir()], ["runtime"])
                self.assertEqual(Path(setup.command()[0]).name, next(setup._members(tag)))
                self.assertFalse((self.scratch / "malformed").exists())
                self.assertEqual(probe.call_args.args[0][-1], "--version")
                self.assertEqual(probe.call_args.kwargs["env"]["DSH_PRIMARY_RUNTIME"], "")
                setup.install()
                probe.assert_called_once()
                Path(setup.command()[0]).unlink()
                self.assertFalse(setup.status()["installed"])
                self.assertTrue(setup.status()["managed"])
                keep = self.local / "history"
                keep.write_text("keep")
                self.assertFalse(setup.uninstall()["managed"])
                self.assertTrue(keep.exists())
                keep.unlink()
                self.local.rmdir()

    def test_cancel_bad_checksum_and_failed_probe_are_discarded(self):
        for option in ("cancel", "corrupt", "failed"):
            with self.subTest(option=option):
                probe = self.wheel(cancel=option == "cancel", corrupt=option == "corrupt")
                if option == "failed":
                    probe.return_value.returncode = 2
                with self.assertRaises(HTTPException):
                    setup.install()
                self.assertEqual(list(self.local.iterdir()), [])
                self.assertFalse(setup.status()["installing"])
                if option != "failed":
                    probe.assert_not_called()

    def test_ownership_boundary_and_stale_installation(self):
        existing = self.local / "runtime"
        stale = self.local / ".install-abcd1234"
        unknown = self.local / ".install-unmarked"
        for path in (existing, stale, unknown):
            path.mkdir(parents=True)
        (stale / setup._MARKER).write_text(json.dumps(dict(owner=setup._OWNER, pid=os.getpid())))
        self.assertFalse(setup.status()["managed"])
        self.assertFalse(stale.exists())
        self.assertTrue(unknown.exists())
        with self.assertRaises(HTTPException):
            setup.uninstall()
        self.assertTrue(existing.exists())

    @unittest.skipIf(os.name == "nt", "Windows symlink creation can require privileges")
    def test_symbolic_link_cannot_mark_or_remove_another_runtime(self):
        outside = self.scratch / "external"
        outside.mkdir()
        marker = outside / setup._MARKER
        marker.write_text(json.dumps(dict(owner=setup._OWNER)))
        self.local.mkdir()
        (self.local / "runtime").symlink_to(outside, target_is_directory=True)
        self.assertFalse(setup.status()["managed"])
        with self.assertRaises(HTTPException):
            setup.uninstall()
        self.assertTrue(marker.exists())


class CredentialBoundary(Scratch):
    def test_login_state_scope_one_use_and_logout(self):
        account = runtime.Account(self.scratch / "account")
        self.addCleanup(account.stop)
        init = dict(authorize_url=runtime.PLATFORM + "/dsh/authorize?state=anonymous",
                    expires_in=180, authorize_id="id")
        exchange = dict(authorized_url=runtime.PLATFORM + "/dsh/authorized", token="anon", user={"id": "one"})
        with patch.object(runtime, "_request", side_effect=[init, exchange, {}]) as api:
            url = account.start()["url"]
            self.assertEqual(url, init["authorize_url"])
            self.assertTrue(account.pending())
            attempt = account.attempt
            payload = api.call_args.args[1]
            self.assertEqual(payload["code_challenge_method"], "S256")
            self.assertEqual(payload["redirect_uri"], attempt.uri)
            invalid = attempt.uri + "?code=opaque&state=bad"
            with httpx.Client(trust_env=False, follow_redirects=False) as client:
                self.assertEqual(client.get(invalid).status_code, 400)
                self.assertEqual(client.get(invalid + "&state=" + attempt.state).status_code, 400)
                self.assertFalse(account.identity())
                valid = attempt.uri + "?code=opaque&state=" + attempt.state
                response = client.get(valid)
                self.assertEqual(response.status_code, 303)
                self.assertNotIn("anon", str(response.headers))
            with self.assertRaises(ValueError):
                attempt.exchange("replay")
            identity = account.identity()
            self.assertFalse(account.pending())
            self.assertEqual(len(identity), 64)
            original = transport.Credential(account.profile, "", lambda: True)
            self.assertEqual(original.headers()["x-dsh-auth-token"], "anon")
            account.save("replacement", "one")
            self.assertEqual(account.identity(), identity)
            with self.assertRaises(CodexError):
                original.headers()
            account.logout()
            self.assertFalse(account.identity())
            self.assertFalse(account.path.exists())
            self.assertFalse(self.local.exists())
            api.assert_called_with("users/logout", token="replacement")

    def test_login_rejects_foreign_browser_and_stale_callback(self):
        account = runtime.Account(self.scratch / "account")
        init = dict(authorize_url=runtime.PLATFORM + ".invalid/dsh/authorize", expires_in=180)
        with patch.object(runtime, "_request", return_value=init):
            with self.assertRaises(CodexError):
                account.start()
            self.assertFalse(account.pending())
            init.update(authorize_url=runtime.PLATFORM + "/dsh/authorize")
            account.start()
            attempt = account.attempt
            account.stop()
            with self.assertRaises(ValueError):
                attempt.exchange("stale")
            self.assertFalse(account.identity())

    def test_official_catalog_is_filtered_and_has_no_prompt(self):
        credential = transport.Credential(self.scratch, "anonymous", None)
        data = [dict(id="deepseek-flash", name="Flash", effort=dict(supported_levels=["low", "future"],
                                                                  default_level="low")),
                dict(id="deepseek-new", client_requirements={"deepseek-harness": dict(min_version="0.3.0")}),
                dict(id="deepseek-legacy"), dict(id="third-party"), dict(id="deepseek-v4-pro")]
        with patch.object(httpx, "get", return_value=httpx.Response(200, json={"data": data})) as get:
            result = credential.models()
            self.assertEqual(list(result), ["deepseek-flash", "deepseek-v4-pro"])
            self.assertEqual(result["deepseek-flash"], dict(model="deepseek-flash", name="Flash",
                                                            efforts=["off", "low"], default="low"))
            self.assertEqual(get.call_args.args[0], "https://api.deepseek.com/models")
            self.assertFalse(get.call_args.kwargs["follow_redirects"])
            self.assertEqual(get.call_args.kwargs["headers"]["x-api-key"], "anonymous")
            self.assertNotIn("content", get.call_args.kwargs)

    def test_home_environment_and_isolation_allowlist(self):
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "private", "DSH_HOME": "/personal",
                                    "NODE_OPTIONS": "--require /personal/private",
                                    "CUSTOM_PROVIDER_API_KEY": "private"}):
            env = runtime.environment(self.scratch)
        self.assertNotIn("private", env.values())
        self.assertNotIn("/personal", str(env))
        self.assertEqual(env["DSH_PERMISSION_MODE"], "read-only")
        self.assertEqual(env["DSH_TELEMETRY_MODE"], "DISABLED")
        session = type("Session", (), dict(specs={}, model="deepseek-flash", mode="isolated", rounds=0,
                                           instructions="reply", cwd=self.scratch))()
        disabled = {item["id"] for item in transport.overlay(session) if item.get("disabled")}
        self.assertTrue({"mcp-manager", "tool-ask-user", "tool-bash", "tool-pwsh", "tool-fs", "tool-web",
                         "agent-instructions", "tool-plugin-manager", "session-log-deepseek",
                         "session-telemetry-otel", "command-feedback"} <= disabled)
        validate = transport._Relay.validate
        payload = dict(model="deepseek-flash", tools=[dict(name="ask_user_question")])
        self.assertFalse(validate(session, payload))
        session.specs = {"stella_read_task": {}}
        payload["tools"].append(dict(name="mcp__stella__stella_read_task"))
        self.assertTrue(validate(session, payload))
        for tool in ("read", "bash", "web_fetch", "mcp__stella__stella_submit_task"):
            self.assertFalse(validate(session, dict(payload, tools=[dict(name=tool)])))

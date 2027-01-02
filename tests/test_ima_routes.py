"""Local task-center ima routes. Real connector grants, synthetic external services."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import ANY, patch

from backend import ima_client, ima_native, ima_pdf, ima_routes
from backend.codex_tasks import CodexTasks
from backend.harness_tasks import HarnessTasks
from backend.kimi_tasks import KimiTasks
from tests import test_workbuddy_tasks


def batch(*items):
    return {"items": items, "more": False, "cursor": ""}


def book(key, parent, title="同名.pdf", media_type=1):
    return dict(kind="file", id=key, media_id=key, title=title, media_type=media_type,
                parent_folder_id=parent, snippet="引文" + key[-1], private="secret-extra")


class ImaRouteTests(unittest.TestCase):
    def setUp(self):
        self.quota_path = Path(self.enterContext(TemporaryDirectory())) / "quota.json"
        self.preferences_path = self.quota_path.with_name("preferences.json")
        self.enterContext(patch.object(ima_routes, "_preferences_path", return_value=self.preferences_path, create=True))
        self.enterContext(patch.object(ima_routes, "_quota_path", return_value=self.quota_path))
        self.today = self.enterContext(patch.object(ima_routes, "_today", return_value=date(2032, 4, 30)))
        fixture = test_workbuddy_tasks.HandoffTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.app = fixture.app
        self.client = fixture.client
        self.headers = {**fixture.headers, "X-Stella-Agent": "workbuddy"}

        def mock(module, name, result):
            return self.enterContext(patch.object(module, name, return_value=result))

        self.fingerprint = mock(ima_client, "fingerprint", "secret-account")
        self.status = mock(ima_client, "status", {"configured": True, "source": "local"})
        self.configure = self.enterContext(patch.object(ima_client, "configure", create=True))
        self.enterContext(patch("backend.case_embeddings.model_files_present", return_value=True))
        self.libraries = mock(ima_client, "libraries", batch(
            dict(id="secret-k1", title="甲库", kind="library", base_type="共享知识库"),
            dict(id="secret-k2", title="乙库", kind="library")))
        self.one = book("secret-file1", "secret-folder")
        self.two = book("secret-file2", "secret-subfolder")
        self.browse = mock(ima_client, "browse", batch(
            dict(id="secret-folder", title="资料夹", kind="folder"), self.one, self.two,
            book("secret-notpdf", "secret-k1", "附件.docx", 3)))
        self.search = mock(ima_client, "search", batch(self.one, self.two))
        self.grant = {"url": "https://example.invalid/?secret-url", "headers": {"Authorization": "secret-sign"}}
        self.media = mock(ima_client, "media", self.grant)
        self.preview = mock(ima_pdf, "preview", b"test-image")
        self.reader = mock(ima_pdf, "reader_page", dict(
            image=b"test-page", page=18, total=80, printed="12", ocr=True, matched=True,
            warning="请核对扫描页。", highlights=[[0.1, 0.2, 0.5, 0.05]], private="secret-value"))
        self.verify = mock(ima_pdf, "verify", {"pages": [{"page": 1}]})
        mock(ima_native, "available", True)
        self.launch = mock(ima_native, "launch", {"opened": True})
        self.goto = mock(ima_native, "go_to", {"page": 5})
        self.prefill = mock(ima_native, "prefill", {"prefilled": True})
        self.capture = mock(ima_native, "capture", {"answer": "本书的答复", "page": 5})
        self.session = self.post("status").json()["session"]

    def post(self, op, expected=200, headers=None, **body):
        payload = {"session": getattr(self, "session", ""), **body}
        response = self.client.post("/api/ima/" + op, headers=headers or self.headers, json=payload)
        self.assertEqual(response.status_code, expected, response.text[:200])
        self.assertNotIn(b"secret-", response.content)
        if expected == 200:
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        return response

    def select(self):
        a, b = self.post("libraries").json()["items"]
        refs = [item["ref"] for item in self.post("browse", ref=a["ref"]).json()["items"]]
        self.kb, self.other_kb = a["ref"], b["ref"]
        self.folder, self.first, self.second, self.word = refs

    def select_subscription(self):
        self.libraries.return_value["items"][1]["base_type"] = "我加入的订阅知识库"
        self.select()
        return self.other_kb

    def test_browser_origin_headers_and_live_local_grant_required(self):
        self.fingerprint.reset_mock()
        for changes in ({"Origin": "https://example.invalid"}, {"Origin": ""},
                        {"Sec-Fetch-Site": "cross-site"}, {"X-Forwarded-For": "127.0.0.1"},
                        {"X-Stella-Tasks": "0"}, {"X-Stella-Agent": "invalid"}, {"X-Stella-Agent": "codex"}):
            with self.subTest(changes=changes):
                self.post("status", 403, headers={**self.headers, **changes})
        self.post("libraries", 413, query="A" * 33000)
        self.fingerprint.assert_not_called()
        self.post("libraries", 409, session="")
        self.post("unknown", 404)
        self.libraries.assert_not_called()
        self.assertEqual(self.client.delete("/api/workbuddy/settings", headers=self.headers).status_code, 200)
        self.post("status", 403)
        self.app.enable()
        self.post("libraries", 409)
        self.assertNotEqual(self.post("status").json()["session"], self.session)

    def test_separate_agent_sessions_even_with_identical_assumed_grant(self):
        self.select()
        sessions = {self.session}
        for context in self.other_agents():
            headers, session = context["headers"], context["session"]
            with self.subTest(agent=headers["X-Stella-Agent"]):
                self.assertNotIn(session, sessions)
                sessions.add(session)
                self.post("libraries", 409, headers=headers)
                self.post("preview", 409, headers=headers, session=session, ref=self.first, page=1)
        self.media.assert_not_called()

    def other_agents(self):
        contexts = []
        self.enterContext(patch.object(CodexTasks, "configured", return_value=True))
        for key, cls in (("codex", CodexTasks), ("kimi", KimiTasks), ("harness", HarnessTasks)):
            self.enterContext(patch.object(cls, "current", return_value={"token": "test", "port": 17650}))
            headers = {**self.headers, "X-Stella-Agent": key}
            contexts.append(dict(headers=headers, session=self.post("status", headers=headers).json()["session"]))
        return contexts

    def test_settings_and_check_distinguish_configured_from_verified(self):
        settings = self.post("settings").json()
        self.assertTrue(settings["configured"])
        self.assertEqual(settings["source"], "local")
        self.assertIs(settings["verified"], False)
        self.assertTrue(settings["native"] and settings["workbuddy"])
        self.assertIs(settings["semanticAvailable"], True)
        self.assertFalse(settings["subscriptionPaused"])
        self.libraries.assert_not_called()
        result = self.post("check").json()
        self.assertIs(result["verified"], True)
        self.assertNotIn("甲库", str(result))
        self.assertNotIn("items", result)
        self.assertIs(self.post("settings").json()["verified"], True)
        self.libraries.assert_called_once_with("", "")
        self.libraries.side_effect = ima_client.ImaError("凭证已失效。", "auth")
        self.assertEqual(self.post("check", 401).json()["code"], "auth")
        self.assertIs(self.post("settings").json()["verified"], False)
        self.search.assert_not_called()
        self.media.assert_not_called()
        self.launch.assert_not_called()
        self.configure.assert_not_called()

    def test_preferences_are_shared_across_all_four_agents_but_sessions_are_not(self):
        agents = self.other_agents()
        prefs = dict(semantic=False, scope="shared", mode="quick", zoom="actual", cache=False)
        self.post("preferences", 409, headers=agents[0]["headers"], preferences=prefs)
        saved = self.post("preferences", preferences=prefs, **agents[0]).json()["preferences"]
        for key, value in prefs.items():
            self.assertEqual(saved[key], value)
        for context in [{}, *agents]:
            with self.subTest(agent=context.get("headers", self.headers)["X-Stella-Agent"]):
                self.assertEqual(self.post("settings", **context).json()["preferences"], saved)
        self.assertTrue(self.preferences_path.exists())
        self.assertNotIn("secret-", self.preferences_path.read_text())
        self.assertEqual(ima_routes._Preferences().read(), saved)
        self.libraries.assert_not_called()
        self.search.assert_not_called()
        self.configure.assert_not_called()

    def test_favorites_share_only_library_identity_on_the_same_ima_account(self):
        self.libraries.return_value["items"][1]["title"] = "甲库"
        self.select()
        self.post("favorite", 409, ref=self.first, favorite=True)
        self.post("favorite", 422, ref=self.kb, favorite="true")
        self.assertEqual(self.post("favorite", ref=self.kb, favorite=True).json(), {"favorite": True})
        saved = self.preferences_path.read_text()
        self.assertNotIn("secret-", saved)
        self.assertNotIn("甲库", str(json.loads(saved)))
        codex = self.other_agents()[0]
        self.post("favorite", 409, ref=self.kb, favorite=False, **codex)
        copies = self.post("libraries", **codex).json()["items"]
        self.assertEqual([b["favorite"] for b in copies], [True, False])
        self.fingerprint.return_value = "secret-different"
        other = self.post("status").json()["session"]
        rows = self.post("libraries", session=other).json()["items"]
        self.assertFalse(any(b["favorite"] for b in rows))
        self.fingerprint.return_value = "secret-account"
        self.post("favorite", ref=copies[0]["ref"], favorite=False, **codex)
        self.assertFalse(self.post("libraries").json()["items"][0]["favorite"])

    def test_settings_mutations_require_same_origin_and_current_grant(self):
        for op, body in (("settings", {}), ("check", {}), ("configure", {"action": "disconnect"}),
                         ("preferences", {"preferences": {}}), ("favorite", {}), ("clear-cache", {})):
            with self.subTest(operation=op):
                self.post(op, 403, headers={**self.headers, "Origin": "https://example.invalid"}, **body)
                self.post(op, 403, headers={**self.headers, "X-Stella-Agent": "codex"}, **body)
                self.post(op, 409, session="old-session", **body)
        self.libraries.assert_not_called()
        self.configure.assert_not_called()
        self.assertFalse(self.preferences_path.exists())

    def test_damaged_preferences_can_be_repaired_without_losing_connection(self):
        self.preferences_path.write_bytes(b"{")
        prefs = ima_routes._Preferences()
        self.assertEqual(prefs.read(), ima_routes._DEFAULTS)
        self.assertTrue(prefs.unreadable)
        with self.assertRaises(ima_routes.HTTPException):
            prefs.save(favorite=("a"*64, True))
        self.assertEqual(self.preferences_path.read_bytes(), b"{")
        prefs.save({"scope": "shared"})
        self.assertFalse(prefs.unreadable)
        self.assertEqual(ima_routes._Preferences().read()["scope"], "shared")

    def test_invalid_preferences_cannot_overwrite_an_existing_choice(self):
        prefs = dict(semantic=True, scope="personal", mode="study", zoom="fit", cache=True)
        self.post("preferences", preferences=prefs)
        original = self.preferences_path.read_bytes()
        for bad in (dict(semantic=1), dict(scope="subscriptions"), dict(mode="random"),
                    dict(zoom=150), dict(cache="yes"), dict(api_key="secret-extra")):
            with self.subTest(changes=bad):
                self.post("preferences", 422, preferences={**prefs, **bad})
                self.assertEqual(self.preferences_path.read_bytes(), original)
        self.configure.assert_not_called()

    def test_configure_rotates_all_sessions_and_invalidates_handles_on_disconnect(self):
        self.select()
        contexts = [{}, *self.other_agents()]
        actions = []

        def configure(action, client_id="", api_key="", *, before_save):
            before_save()
            actions.append((action, client_id, api_key))
            self.status.return_value = dict(configured=action != "disconnect",
                                            source=dict(save="stella", auto="local", disconnect="disabled")[action])
            self.fingerprint.return_value = dict(save="secret-saved", auto="secret-account", disconnect="")[action]

        self.configure.side_effect = configure
        for action in ("save", "disconnect", "auto"):
            fields = dict(client_id="secret-client", api_key="secret-key") if action == "save" else {}
            updated = self.post("configure", action=action, **fields).json()
            self.assertNotEqual(updated["session"], self.session)
            for context in contexts:
                self.post("settings", 409, **context)
                headers = context.get("headers", self.headers)
                context["session"] = self.post("status", headers=headers).json()["session"]
                settings = self.post("settings", **context).json()
                self.assertEqual(settings["source"], self.status.return_value["source"])
                self.assertIs(settings["configured"], action != "disconnect")
            self.session = contexts[0]["session"]
            self.assertEqual(updated["session"], self.session)
        self.assertEqual(actions, [("save", "secret-client", "secret-key"), ("disconnect", "", ""), ("auto", "", "")])
        # Reusing the same local credential pair must not revive an old PDF grant.
        self.post("read-page", 409, ref=self.first, page=1)
        self.media.assert_not_called()

    def test_configure_rechecks_the_connection_just_before_writing(self):
        def changed_account(action, client_id="", api_key="", *, before_save):
            self.fingerprint.return_value = "secret-other"
            before_save()
            self.fail("The superseded request must not reach credential storage")

        self.configure.side_effect = changed_account
        self.post("configure", 409, action="save", client_id="secret-client", api_key="secret-key")
        self.configure.assert_called_once()

    def test_configure_rejects_unexpected_inputs_and_preserves_verified_account_on_failed_save(self):
        self.select()
        for bad in (dict(action="invalid"), dict(action="save", api_key="secret-key"),
                    dict(action="disconnect", client_id="secret-client"), dict(action="auto", path="/secret-file")):
            self.post("configure", 422, **bad)
        self.configure.assert_not_called()
        self.configure.side_effect = ima_client.ImaError("无法验证此凭证。", "auth")
        self.post("configure", 401, action="save", client_id="secret-client", api_key="secret-key")
        self.assertIs(self.post("settings").json()["verified"], True)
        self.post("read-page", ref=self.first, page=1)
        self.media.assert_called_once_with(self.one["media_id"])

    def test_cache_controls_apply_to_titles_and_snippets(self):
        self.select()
        titles = dict(libraries=[self.kb], query="同名")
        snippets = dict(ref=self.kb, query="同名")
        self.post("titles", **titles)
        self.assertIs(self.post("search", **snippets).json()["cached"], True)
        self.post("clear-cache")
        self.assertFalse(self.post("titles", **titles).json().get("cached"))
        self.assertEqual(self.search.call_count, 2)
        prefs = dict(semantic=True, scope="all", mode="ask", zoom="fit", cache=False)
        self.post("preferences", preferences=prefs)
        self.post("search", **snippets)
        self.post("titles", **titles)
        self.assertEqual(self.search.call_count, 4)
        self.post("preferences", preferences=dict(prefs, cache=True))
        self.assertFalse(self.post("search", **snippets).json().get("cached"))
        self.assertEqual(self.post("titles", **titles).json()["cached"], 1)
        self.assertEqual(self.search.call_count, 5)

    def test_missing_stale_or_expired_selection_cannot_request_unlisted_media(self):
        clock = SimpleNamespace(monotonic=lambda: 0)
        with patch.object(ima_routes, "time", clock):
            self.select()
            self.post("preview", 409, ref=self.one["media_id"], page=1)
            self.post("browse", 409, ref=self.first)
            self.post("verify", 409, ref=self.folder)
            self.post("preview", 422, ref=self.word, page=1)
            self.post("goto", 422, ref=self.word, page=1)
            self.fingerprint.return_value = "secret-other"
            self.post("libraries", 409)
            other = self.post("status").json()["session"]
            self.post("preview", 409, session=other, ref=self.first, page=1)
            self.fingerprint.return_value = "secret-account"
            clock.monotonic = lambda: 7201
            self.post("preview", 409, ref=self.first, page=1)
        self.media.assert_not_called()
        self.goto.assert_not_called()

    def test_browse_and_search_scope_by_library_parent_and_media_id_not_title(self):
        self.select()
        self.post("browse", ref=self.folder, cursor="next")
        self.browse.assert_called_with("secret-k1", "secret-folder", "next")
        self.post("search", 422, ref=self.other_kb, within=[self.first], query="词")
        self.post("search", 422, ref=self.kb, within=[self.first] * 13, query="词")
        self.post("search", 409, ref=self.kb, within=[self.kb], query="词")
        self.post("search", 422, ref=self.folder, query="词")
        self.search.assert_not_called()
        for scope, expected, cached in (([self.folder], [self.first], False), ([self.second], [self.second], True),
                                        ([], [self.first, self.second], True)):
            data = self.post("search", ref=self.kb, within=scope, query="词").json()
            self.assertIs(data.get("cached", False), cached)
            rows = data["items"]
            self.assertEqual([r["ref"] for r in rows], expected)
        self.search.assert_called_once_with("secret-k1", "词")
        self.assertTrue(rows[0]["pdf"])
        self.assertEqual(rows[1]["snippet"], "引文2")
        self.search.return_value = batch(self.two)
        page = self.post("search", ref=self.kb, query="词", cursor="next").json()
        self.search.assert_called_with("secret-k1", "词", "next")
        self.assertEqual([r["ref"] for r in page["items"]], [self.second])

    def test_cached_titles_count_only_requested_libraries_and_never_cross_accounts(self):
        self.select()
        args = dict(libraries=[self.kb], query="同名")
        first = self.post("titles", **args).json()
        self.assertFalse(first.get("cached"))
        again = self.post("titles", **args).json()
        self.assertEqual(again["cached"], 1)
        self.assertEqual(again["items"], first["items"])
        self.search.assert_called_once_with("secret-k1", "同名")
        mixed = self.post("titles", libraries=[self.kb, self.other_kb], query="同名").json()
        self.assertEqual(mixed["cached"], 1)
        self.assertEqual({r["library"] for r in mixed["items"]}, {self.kb, self.other_kb})
        both = self.post("titles", libraries=[self.other_kb, self.kb], query="同名").json()
        self.assertEqual(both["cached"], 2)
        self.assertEqual(self.search.call_count, 2)

        self.post("search", ref=self.kb, query="片段")
        self.fingerprint.return_value = "secret-new-account"
        self.session = self.post("status").json()["session"]
        self.select()
        self.search.reset_mock()
        self.search.return_value = batch(book("secret-new", "secret-folder", "同名新版本.pdf"))
        for request in (self.post("titles", libraries=[self.kb], query="同名"),
                        self.post("search", ref=self.kb, query="片段")):
            data = request.json()
            self.assertFalse(data.get("cached"))
            self.assertEqual([r["title"] for r in data["items"]], ["同名新版本.pdf"])
        self.assertEqual(self.search.call_count, 2)

    def test_auth_failure_drops_cached_snippets_without_retrying(self):
        self.select()
        args = dict(ref=self.kb, query="同名")
        self.post("search", **args)
        self.assertTrue(self.post("search", **args).json()["cached"])
        self.libraries.side_effect = ima_client.ImaError("凭证已失效。", "auth")
        self.post("check", 401)
        self.search.assert_called_once()
        self.search.side_effect = ima_client.ImaError("凭证已失效。", "auth")
        self.post("search", 401, **args)
        self.assertEqual(self.search.call_count, 2)

    def test_clear_cache_also_fences_queued_duplicate_requests(self):
        pages = ima_routes._KeywordPages()
        started, waiting, release = Event(), Event(), Event()

        def lookup(*_):
            started.set()
            self.assertTrue(release.wait(3))
            return batch(self.one)

        self.search.side_effect = lookup
        args = ("owner", {"kb": "kb"}, "问题", "", Event(), lambda: "owner")
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(pages.search, *args)
            self.assertTrue(started.wait(3))
            active = next(iter(pages.pending.values()))
            original_wait = active.wait

            def observe_wait(timeout):
                waiting.set()
                return original_wait(timeout)

            with patch.object(active, "wait", side_effect=observe_wait):
                second = pool.submit(pages.search, *args)
                self.assertTrue(waiting.wait(3))
                pages.clear()
                release.set()
                first.result()
                second.result()
        self.assertFalse(pages.search(*args).get("cached"))
        self.assertTrue(pages.search(*args)["cached"])

    def test_external_credential_swap_cannot_send_query_or_media_with_another_pair(self):
        self.select()
        # Simulate a config file replacement after the route's last identity
        # check, before the network layer resolves the actual request headers.
        with patch.object(ima_client, "_credentials", return_value=("new-client", "new-key")), \
             patch.object(ima_client.http.client, "HTTPSConnection") as connect:
            connect.return_value.getresponse.return_value.status = 403
            self.search.side_effect = lambda *args: ima_client._post("search_knowledge", query=args[1])
            self.media.side_effect = lambda key: ima_client._post("get_media_info", media_id=key)
            self.post("titles", 409, libraries=[self.kb], query="限定书名")
            self.post("read-page", 409, ref=self.first, page=1)
            connect.assert_not_called()

    def test_cached_keyword_pages_expire_without_renewal_and_do_not_survive_reconnection(self):
        clock = SimpleNamespace(monotonic=lambda: 0)
        with patch.object(ima_routes, "time", clock):
            self.select()
            titles = self.post("titles", libraries=[self.kb], query="同名").json()
            self.assertTrue(all(not item["snippet"] for item in titles["items"]))
            clock.monotonic = lambda: 899
            hit = self.post("search", ref=self.kb, query="同名", within=[self.second]).json()
            self.assertIs(hit["cached"], True)
            self.assertEqual([item["snippet"] for item in hit["items"]], ["引文2"])
            self.search.assert_called_once()
            clock.monotonic = lambda: 900
            self.search.return_value = batch(self.one)
            fresh = self.post("search", ref=self.kb, query="同名").json()
            self.assertEqual([item["ref"] for item in fresh["items"]], [self.first])
            self.assertEqual(self.search.call_count, 2)

            self.assertEqual(self.client.delete("/api/workbuddy/settings", headers=self.headers).status_code, 200)
            self.app.enable()
            self.session = self.post("status").json()["session"]
            self.select()
            self.search.return_value = batch(self.two)
            fresh = self.post("titles", libraries=[self.kb], query="同名").json()
            self.assertEqual([item["ref"] for item in fresh["items"]], [self.second])
            self.assertEqual(self.search.call_count, 3)

    def test_subscription_title_quota_keeps_cached_hits_and_shared_search_until_next_day(self):
        sub = self.select_subscription()
        titles = dict(libraries=[sub], query="同名")
        snippets = dict(ref=sub, query="早先片段")
        old_titles = self.post("titles", **titles).json()["items"]
        old_snippets = self.post("search", **snippets).json()["items"]
        self.search.reset_mock()
        self.search.side_effect = ima_client.ImaError("当日次数已用完", "quota")
        error = self.post("titles", 429, libraries=[sub], query="待查新书").json()
        self.assertEqual(error["code"], "quota")
        self.search.assert_called_once_with("secret-k2", "待查新书")
        self.search.reset_mock(side_effect=True)
        today = self.today.return_value.isoformat()
        self.assertEqual(self.post("status").json()["subscriptionPaused"], today)
        restart = ima_routes._KeywordPages()
        self.assertEqual(restart.pause_day(self.fingerprint.return_value), today)
        self.assertFalse(restart.pause_day("secret-other"))
        persisted = json.loads(self.quota_path.read_bytes())
        self.assertEqual(set(persisted), {"day", "accounts"})
        self.assertRegex(persisted["accounts"][0], r"^[a-f0-9]{64}$")

        self.assertEqual(self.post("titles", 429, libraries=[sub], query="另一书名").json()["code"], "quota")
        self.assertEqual(self.post("search", 429, ref=sub, query="其他片段").json()["code"], "quota")
        kept = self.post("titles", **titles).json()
        self.assertEqual((kept["cached"], kept["items"]), (1, old_titles))
        kept = self.post("search", **snippets).json()
        self.assertIs(kept["cached"], True)
        self.assertEqual(kept["items"], old_snippets)
        self.search.assert_not_called()

        self.post("search", ref=self.kb, query="其他片段")
        self.post("titles", libraries=[self.kb], query="待查新书")
        self.assertEqual(self.search.call_count, 2)
        self.today.return_value += timedelta(days=1)
        self.assertFalse(self.post("status").json()["subscriptionPaused"])
        self.assertFalse(restart.pause_day(self.fingerprint.return_value))
        self.post("titles", libraries=[sub], query="待查新书")
        self.search.assert_called_with("secret-k2", "待查新书")
        self.post("search", ref=sub, query="其他片段")
        self.search.assert_called_with("secret-k2", "其他片段")
        self.assertEqual(self.search.call_count, 4)

    def test_subscription_search_quota_blocks_other_subscriptions_only_for_that_account(self):
        sub = self.select_subscription()
        self.search.side_effect = ima_client.ImaError("当日次数已用完", "quota")
        self.assertEqual(self.post("search", 429, ref=sub, query="已超额").json()["code"], "quota")
        self.search.assert_called_once_with("secret-k2", "已超额")
        self.search.reset_mock(side_effect=True)
        self.libraries.return_value = batch(dict(
            id="secret-k3", title="丙库", kind="library", base_type="订阅知识库"))
        third = self.post("libraries").json()["items"][0]["ref"]
        self.assertEqual(self.post("titles", 429, libraries=[third], query="同名").json()["code"], "quota")
        self.assertEqual(self.post("search", 429, ref=third, query="另一片段").json()["code"], "quota")
        self.search.assert_not_called()

        self.fingerprint.return_value = "secret-other"
        status = self.post("status").json()
        self.assertFalse(status["subscriptionPaused"])
        self.session = status["session"]
        third = self.post("libraries").json()["items"][0]["ref"]
        self.post("titles", libraries=[third], query="同名")
        self.search.assert_called_once_with("secret-k3", "同名")

    def test_subscription_batch_stops_at_first_quota_even_with_parallel_workers(self):
        self.libraries.return_value = batch(*(
            dict(id=str(i), title="订阅库" + str(i), kind="library", base_type="订阅知识库")
            for i in range(ima_client.TITLE_BATCH)
        ))
        refs = [row["ref"] for row in self.post("libraries").json()["items"]]
        self.search.side_effect = ima_client.ImaError("已达上限", "quota")
        self.post("titles", 429, libraries=refs, query="同名")
        self.search.assert_called_once()

    def test_shared_quota_and_subscription_rate_limit_do_not_block_subscription_retries(self):
        sub = self.select_subscription()
        self.search.side_effect = [
            ima_client.ImaError("共享库获取次数已用完", "quota"),
            ima_client.ImaError("请稍后再试。", "rate_limit"),
            batch(self.one),
        ]
        self.assertEqual(self.post("titles", 429, libraries=[self.kb], query="同名").json()["code"], "quota")
        self.assertEqual(self.post("search", 429, ref=sub, query="同名").json()["code"], "rate_limit")
        self.assertFalse(self.post("status").json()["subscriptionPaused"])
        hits = self.post("search", ref=sub, query="同名").json()["items"]
        self.assertEqual([r["title"] for r in hits], ["同名.pdf"])
        self.assertEqual(self.search.call_count, 3)

    def test_related_requires_the_selected_pdf_and_a_bounded_question(self):
        self.select()
        args = dict(ref=self.first, start=1, end=10, query="如何分配费用？", numbering="pdf", match="related")
        for changes in ({"end": 11}, {"query": "字" * 257}, {"ref": self.word}):
            self.post("verify", 422, **{**args, **changes})
        self.media.assert_not_called()
        self.post("verify", **args)
        self.media.assert_called_once_with(self.one["media_id"])
        self.verify.assert_called_once_with(self.grant, 1, 10, "pdf", args["query"], "related", ANY)

    def test_limits_checked_before_requesting_media_and_preview_is_private_png(self):
        self.select()
        args = dict(ref=self.first, start=1, end=10, query="甲 乙", numbering="print", match="all")
        for changes in ({"end": 11}, {"start": 12}, {"start": False}, {"start": 0},
                        {"numbering": "other"}, {"query": " "}, {"match": "unknown"}):
            self.post("verify", 422, **{**args, **changes})
        for page in (True, 1.5, "2", 100001):
            self.post("preview", 422, ref=self.first, page=page)
        self.media.assert_not_called()
        self.post("verify", **args)
        self.verify.assert_called_once_with(self.grant, 1, 10, "print", "甲 乙", "all", ANY)
        self.post("verify", **{**args, "match": "paragraph", "numbering": "pdf"})
        self.verify.assert_called_with(self.grant, 1, 10, "pdf", "甲 乙", "paragraph", ANY)
        response = self.post("preview", ref=self.second, page=4, media_id="forged")
        self.media.assert_called_with(self.two["media_id"])
        self.preview.assert_called_once_with(self.grant, 4, ANY)
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertEqual(response.content, b"test-image")

    def test_titles_preserve_source_and_bind_the_selected_copy_of_a_duplicate(self):
        self.select()
        self.search.side_effect = lambda kb, query: batch(self.one if kb == "secret-k1" else self.two)
        data = self.post("titles", libraries=[self.kb, self.other_kb], query="同名").json()
        self.assertEqual((data["failed"], data["truncated"]), (0, False))
        self.assertEqual(len(data["items"]), 2)
        hits = {row["library"]: row for row in data["items"]}
        self.assertEqual(hits[self.kb]["ref"], self.first)
        other = hits[self.other_kb]
        self.assertNotIn(other["ref"], (self.first, self.second))
        self.assertTrue(other["pdf"] and other["score"] > 0)
        self.assertEqual(other["snippet"], "")
        self.media.assert_not_called()
        self.post("search", 422, ref=self.kb, query="词", within=[other["ref"]])
        self.post("read-page", ref=other["ref"], page=2, media_id=self.one["media_id"])
        self.media.assert_called_once_with(self.two["media_id"])
        self.reader.assert_called_once_with(self.grant, 2, "pdf", "", ANY)

    def test_titles_require_a_bounded_batch_of_current_library_handles(self):
        self.select()
        for refs in (None, [], self.kb, [self.kb] * (ima_client.TITLE_BATCH + 1)):
            self.post("titles", 422, libraries=refs, query="同名")
        for ref in (self.first, self.folder, "secret-k1"):
            self.post("titles", 409, libraries=[self.kb, ref], query="同名")
        for query in ("", " ", "词" * 121):
            self.post("titles", 422, libraries=[self.kb], query=query)
        self.search.assert_not_called()
        self.search.side_effect = ima_client.ImaError("请稍后再试。", "rate_limit")
        self.assertEqual(self.post("titles", 429, libraries=[self.kb], query="同名").json()["code"], "rate_limit")

    def test_titles_only_expose_semantic_fields_when_requested(self):
        self.select()
        result = dict(items=[dict(self.one, kb_id="secret-k1", score=0, similarity=0.84),
                             dict(self.one, kb_id="secret-k2", score=2, similarity=0.91)],
                      failed=0, truncated=False, semantic="used")
        args = dict(libraries=[self.kb], query="  书名  ")
        with patch.object(ima_client, "find_titles", return_value=result) as find:
            for value in (None, 1, "true", []):
                self.post("titles", 422, semantic=value, **args)
            find.assert_not_called()
            data = self.post("titles", semantic=True, **args).json()
            find.assert_called_once_with(ANY, "书名", ANY, semantic=True, lookup_page=ANY)
            self.assertEqual(data["semantic"], "used")
            self.assertEqual([(r["ref"], r["score"], r["similarity"]) for r in data["items"]],
                             [(self.first, 0, 0.84)])
            for options in ({}, {"semantic": False}):
                plain = self.post("titles", **args, **options).json()
                self.assertNotIn("semantic", plain)
                self.assertNotIn("similarity", plain["items"][0])

    def test_title_hints_rank_only_listed_names_preserve_same_title_and_never_fetch(self):
        self.select()
        other = self.post("browse", ref=self.other_kb).json()["items"][1]["ref"]
        args = dict(libraries=[self.kb, self.other_kb], refs=[self.first, other], query="  书名  ",
                    title="伪造标题", text="伪造内容", items=[{"title": "伪造书名"}])

        def order(query, rows, cancelled):
            self.assertEqual(query, "书名")
            self.assertFalse(cancelled())
            selected = rows[1:] if rows[0]["ref"] == self.kb else rows[::-1]
            return [dict(item, score=0, similarity=0.87) for item in selected], "used"

        with patch.object(ima_client, "rank_titles", side_effect=order) as rank:
            data = self.post("title-hints", **args).json()
        self.assertEqual([call.args[1] for call in rank.call_args_list], [
            [dict(ref=self.kb, title="甲库"), dict(ref=self.other_kb, title="乙库")],
            [dict(ref=self.first, title="同名.pdf"), dict(ref=other, title="同名.pdf")]])
        self.assertEqual(data["libraries"], [self.other_kb])
        self.assertEqual(data["semantic"], "used")
        self.assertEqual(data["items"], [
            dict(ref=ref, library=kb, kind="file", title="同名.pdf", pdf=True, label="", snippet="",
                 score=0, similarity=0.87) for ref, kb in ((other, self.other_kb), (self.first, self.kb))])
        self.search.assert_not_called()
        self.media.assert_not_called()
        self.libraries.assert_called_once()
        self.assertEqual(self.browse.call_count, 2)

    def test_title_hints_reject_out_of_scope_or_malformed_lists_before_ranking(self):
        self.select()
        args = dict(libraries=[self.kb], refs=[self.first], query="书名")
        with patch.object(ima_client, "rank_titles", return_value=([], "unavailable")) as rank:
            for changes in (dict(libraries=[]), dict(libraries=[self.kb] * 101), dict(libraries=[self.other_kb]),
                            dict(refs=[self.first] * 97), dict(refs=None), dict(refs=[{"ref": self.first}]),
                            dict(query=" "), dict(query="字" * 121)):
                self.post("title-hints", 422, **dict(args, **changes))
            for ref in (self.kb, self.folder, self.one["id"]):
                self.post("title-hints", 409, **dict(args, refs=[ref]))
            rank.assert_not_called()
            self.assertEqual(self.post("title-hints", libraries=[self.kb], query="书").json(),
                             {"libraries": [], "items": [], "semantic": "unavailable"})
            rank.assert_called_once()
        self.search.assert_not_called()

    def test_title_hints_cannot_refresh_expired_handles_or_cross_accounts(self):
        clock = SimpleNamespace(monotonic=lambda: 0)
        with patch.object(ima_routes, "time", clock), patch.object(ima_client, "rank_titles") as rank:
            self.select()
            args = dict(libraries=[self.kb], refs=[self.first], query="书名")
            self.fingerprint.return_value = "secret-other"
            self.post("title-hints", 409, session=self.post("status").json()["session"], **args)
            rank.assert_not_called()
            self.fingerprint.return_value = "secret-account"

            def expire(query, rows, cancelled):
                clock.monotonic = lambda: 7200
                return [dict(row, score=1, similarity=0.5) for row in rows], "used"

            rank.side_effect = expire
            self.post("title-hints", 409, **args)
            rank.reset_mock()
            self.post("title-hints", 409, **args)
            self.post("read-page", 409, ref=self.first, page=1)
            rank.assert_not_called()
            self.media.assert_not_called()

    def test_title_hints_leave_both_catalog_slots_available(self):
        self.select()
        args = dict(libraries=[self.kb], query="同名")

        def lookup(*a, **kwargs):
            # Run the next request while the previous one still holds its slot.
            if find.call_count == 1:
                self.post("titles", **args)
            elif find.call_count == 2:
                self.post("titles", 429, **args)
                self.post("title-hints", **args)
            return dict(items=[], failed=0, truncated=False)

        with patch.object(ima_client, "find_titles", side_effect=lookup) as find, patch.object(
                ima_client, "rank_titles", return_value=([], "skipped")) as rank:
            self.post("titles", **args)
            self.assertEqual(find.call_count, 2)
            rank.assert_called_once()

    def test_read_page_checks_input_and_only_returns_display_metadata(self):
        self.select()
        for ref in (self.folder, self.kb, self.one["id"]):
            self.post("read-page", 409, ref=ref, page=1)
        self.post("read-page", 422, ref=self.word, page=1)
        for changes in ({"page": True}, {"page": 0}, {"page": 100001}, {"page": "2"},
                        {"numbering": "guess"}, {"query": "引" * 257}, {"query": ["原文"]}):
            self.post("read-page", 422, **{"ref": self.first, "page": 1, **changes})
        self.media.assert_not_called()
        response = self.post("read-page", ref=self.first, page=12, numbering="print", query="  短引  ")
        self.reader.assert_called_once_with(self.grant, 12, "print", "短引", ANY)
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertEqual(response.content, b"test-page")
        self.assertEqual(json.loads(response.headers["X-Stella-Page"]),
                         {k: v for k, v in self.reader.return_value.items() if k not in ("image", "private")})
        self.reader.side_effect = ima_pdf.PdfError("印刷页无法定位")
        error = self.post("read-page", 422, ref=self.first, page=9, numbering="print")
        self.assertNotIn("X-Stella-Page", error.headers)
        self.assertEqual(self.reader.call_count, 2)

    def test_raster_cache_is_scoped_bounded_and_expires_without_renewal(self):
        clock = SimpleNamespace(monotonic=lambda: 0)
        with patch.object(ima_routes, "time", clock):
            self.select()
            request = dict(ref=self.first, page=12, numbering="print", query="短引", progressive=True)

            def read(**changes):
                response = self.post("read-page", **{**request, **changes})
                self.assertEqual(response.content, b"test-page")
                header = response.headers["X-Stella-Page"]
                self.assertNotIn("secret-", header)
                return json.loads(header)

            self.assertNotIn("cached", read())
            clock.monotonic = lambda: 299
            self.assertTrue(read()["cached"])
            self.assertTrue(read(query="")["cached"])
            plain = read(page=18, numbering="pdf", query="")
            self.assertTrue(plain["cached"])
            self.assertFalse(plain["matched"] or plain["highlights"] or plain["warning"])
            self.media.assert_called_once()
            clock.monotonic = lambda: 300
            self.assertNotIn("cached", read())
            self.assertNotIn("cached", read(ref=self.second))  # same title, different file
            self.assertNotIn("cached", read(query="另一段"))
            self.assertNotIn("cached", read(refresh=True))
            self.assertNotIn("cached", read(query="另一段"))
            self.post("clear-cache")
            self.assertNotIn("cached", read())
            self.post("preferences", preferences={"cache": False})
            self.assertNotIn("cached", read())
            self.assertNotIn("cached", read())
            self.assertEqual(self.media.call_count, 9)
            self.fingerprint.return_value = "another"
            self.post("read-page", 409, **request)

    def test_deferred_marks_need_exact_page_stamp_and_never_download_again(self):
        self.select()
        args = dict(ref=self.first, page=12, numbering="print", query="短引", progressive=True)
        view = self.reader.return_value
        view.update(pending=True, matched=False, ocr=False, footer="页脚")
        original = self.post("read-page", **args)
        stamp = json.loads(original.headers["X-Stella-Page"])["pending"]
        with patch.object(ima_pdf, "finish_marks", return_value=dict(view, matched=True, ocr=True)) as finish:
            for changes in (dict(ref=self.second), dict(page=18), dict(query="伪造"), dict(stamp="other")):
                self.post("read-marks", 410, **{**args, "stamp": stamp, **changes})
            finish.assert_not_called()
            marked = self.post("read-marks", **args, stamp=stamp, image="ignored").json()
            self.assertTrue(marked["matched"] and marked["ocr"])
            self.assertNotIn("image", marked)
            stored, query = finish.call_args.args
            self.assertEqual((stored["image"], query), (b"test-page", "短引"))
            self.assertFalse({"private", "url", "headers", "query"} & stored.keys())
            repeat = self.post("read-page", **args)
            hit = json.loads(repeat.headers["X-Stella-Page"])
            self.assertTrue(hit["matched"] and hit["cached"])
            self.assertNotIn("pending", hit)
            self.assertEqual(self.post("read-marks", **args, stamp=stamp).json(), marked)
            self.post("clear-cache")
            self.post("read-marks", 410, **args, stamp=stamp)
            finish.assert_called_once()
            self.media.assert_called_once()

    def test_cached_page_never_renews_or_replaces_selected_file_access(self):
        clock = SimpleNamespace(monotonic=lambda: 0)
        with patch.object(ima_routes, "time", clock):
            self.select()
            clock.monotonic = lambda: 7199
            args = dict(ref=self.first, page=18, progressive=True)
            self.post("read-page", **args)
            clock.monotonic = lambda: 7200
            self.post("read-page", 409, **args)
            self.media.assert_called_once()

    def test_reader_eviction_version_and_clear_fence(self):
        cache = ima_routes._ReaderPages()
        self.addCleanup(cache.clear)
        key = cache.key("agent", "ref", "print", 12, "text")
        other = cache.key("agent", "ref", "pdf", 19, "")
        neighbor = dict(self.reader.return_value, page=19, image=b"neighbor")
        view = dict(self.reader.return_value, version="v1", companion=neighbor)
        generation, _ = cache.get(key)
        entry = cache.put(key, generation, view)
        self.assertEqual(cache.get(other)[1]["view"]["image"], b"neighbor")
        self.assertIsNone(cache.get(cache.key("other", "ref", "pdf", 19, ""))[1])
        cache.put(other, generation, dict(neighbor, version="v2"))
        self.assertIsNone(cache.get(key)[1])
        self.assertFalse(cache.complete(key, entry, view))
        cache.clear()
        self.assertIsNone(cache.put(key, generation, view))
        cache.limit = 10
        cache.put(key, cache.generation, view)
        self.assertIsNone(cache.get(other)[1])
        self.assertIsNotNone(cache.get(key)[1])
        cache.clear()
        self.assertEqual(len(cache.pages), 0)

    def test_titles_and_page_discard_results_when_account_changes(self):
        self.select()

        def rotate(result):
            self.fingerprint.return_value = "secret-new"
            return result

        self.search.side_effect = lambda *_: rotate(batch(self.one))
        self.post("titles", 409, libraries=[self.kb], query="同名")
        other = self.post("status").json()["session"]
        self.post("titles", 409, libraries=[self.kb], query="同名", session=other)
        self.post("read-page", 409, ref=self.first, page=1, session=other)
        self.media.assert_not_called()
        self.fingerprint.return_value = "secret-account"
        self.reader.side_effect = lambda *_: rotate(self.reader.return_value)
        response = self.post("read-page", 409, ref=self.first, page=1)
        self.reader.assert_called_once()
        self.assertNotIn("X-Stella-Page", response.headers)
        self.assertNotIn(b"test-page", response.content)

    def test_receipt_books_restore_exact_copies_without_title_lookup_or_replacement(self):
        self.select()
        link = dict(record="a" * 32, binding="b" * 64)
        refs = [self.second, self.first]
        expected = {"items": [dict(ref=ref, title="同名.pdf", kind="file", pdf=True) for ref in refs]}
        self.assertEqual(self.post("recall-books", **link).json(), {"items": []})
        self.assertEqual(self.post("remember-books", refs=refs, **link).json(), expected)
        self.post("remember-books", 409, refs=refs[::-1], **link)
        other_editor = dict(link, binding="c" * 64)
        self.post("remember-books", 409, refs=[self.first], **other_editor)
        self.assertEqual(self.post("recall-books", **other_editor).json(), {"items": []})
        self.assertEqual(self.post("recall-books", **dict(link, record="d" * 32)).json(), {"items": []})
        self.assertEqual(self.post("recall-books", **link).json(), expected)
        self.search.assert_not_called()
        self.media.assert_not_called()
        self.browse.assert_called_once()

    def test_receipt_books_reject_unlisted_or_non_pdf_handles_and_invalid_metadata(self):
        self.select()
        link = dict(record="a" * 32, binding="b" * 64)
        for bad in (dict(record="WB" + "a" * 16), dict(binding="x" * 64), dict(record=1)):
            self.post("recall-books", 422, **dict(link, **bad))
        for values in (None, [], [self.first] * 13, [self.first] * 2, [1], self.first):
            self.post("remember-books", 422, refs=values, **link)
        for ref in (self.word, self.folder, self.kb, self.one["media_id"]):
            self.post("remember-books", 409, refs=[self.first, ref], **link)
        self.assertEqual(self.post("recall-books", **link).json(), {"items": []})
        self.media.assert_not_called()

    def test_receipt_books_expire_without_extending_original_handles(self):
        from backend.workbuddy_tasks import LIFETIME

        link = dict(record="a" * 32, binding="b" * 64)
        now = 0
        with patch.object(ima_routes, "time", SimpleNamespace(monotonic=lambda: now)):
            self.select()
            self.post("remember-books", refs=[self.first], **link)
            now = LIFETIME - 1
            self.post("remember-books", refs=[self.first], **link)
            self.assertTrue(self.post("recall-books", **link).json()["items"])
            now = LIFETIME
            self.assertEqual(self.post("recall-books", **link).json(), {"items": []})
            now = 7199
            link["record"] = "c" * 32
            self.post("remember-books", refs=[self.first], **link)
            now = 7200
            self.assertEqual(self.post("recall-books", **link).json(), {"items": []})
            self.post("read-page", 409, ref=self.first, page=1)
        self.media.assert_not_called()

    def test_receipt_books_limit_keeps_newer_links_and_does_not_evict_the_book(self):
        shelf = ima_routes._Shelf()
        ref = shelf.put("owner", dict(kb="kb", kind="file", id="file", title="书.pdf", pdf=True, media="file"))
        for index in range(65):
            shelf.receipt_books("owner", "connection", f"{index:032x}", (ref,))
        self.assertEqual(shelf.receipt_books("owner", "connection", "0" * 32), [])
        for index in (1, 64):
            self.assertEqual(shelf.receipt_books("owner", "connection", f"{index:032x}")[0]["ref"], ref)

    def test_catalog_churn_keeps_unexpired_receipt_books_within_shelf_limit(self):
        shelf = ima_routes._Shelf()
        library = shelf.put("owner", dict(kb="kb", kind="library", id="kb", title="甲库"))
        record = dict(kb="kb", kind="file", id="file", title="书.pdf", pdf=True, media="file")
        ref = shelf.put("owner", record)
        expected = shelf.receipt_books("owner", "connection", "a" * 32, (ref,))
        for n in range(2050):
            shelf.put("owner", dict(record, id=str(n), media=str(n)))
        self.assertLessEqual(len(shelf.refs), 2048)
        self.assertEqual(shelf.receipt_books("owner", "connection", "a" * 32), expected)
        self.assertEqual(shelf.get("owner", library, ("library",))["id"], "kb")

    def test_expiry_during_lookup_or_page_render_does_not_renew_selection(self):
        clock = SimpleNamespace(monotonic=lambda: 0)

        def expire(value):
            clock.monotonic = lambda: 7201
            return value

        with patch.object(ima_routes, "time", clock):
            self.select()
            self.search.side_effect = lambda *_: expire(batch(self.one))
            self.post("search", 409, ref=self.kb, within=[self.first], query="同名")
            clock.monotonic = lambda: 0
            self.media.side_effect = lambda *_: expire(self.grant)
            self.post("read-page", 409, ref=self.first, page=1)
            self.reader.assert_not_called()
            clock.monotonic = lambda: 0
            self.media.side_effect = None
            self.reader.side_effect = lambda *_: expire(self.reader.return_value)
            result = self.post("read-page", 409, ref=self.first, page=1)
            self.assertNotIn("X-Stella-Page", result.headers)
            self.assertNotIn(b"test-page", result.content)

    def test_receipt_books_require_both_original_connectors_and_ima_account(self):
        self.select()
        link = dict(record="a" * 32, binding="b" * 64)
        self.post("remember-books", refs=[self.first], **link)
        self.fingerprint.return_value = "secret-new"
        other = self.post("status").json()["session"]
        self.assertEqual(self.post("recall-books", **link, session=other).json(), {"items": []})
        self.fingerprint.return_value = "secret-account"
        headers = {**self.headers, "X-Stella-Agent": "codex"}
        with patch.object(CodexTasks, "configured", return_value=True), patch.object(
                CodexTasks, "current", return_value={"token": "test", "port": 17650}):
            session = self.post("status", headers=headers).json()["session"]
            context = dict(headers=headers, session=session)
            self.assertEqual(self.post("recall-books", **link, **context).json(), {"items": []})
            link["record"] = "d" * 32
            ref = self.post("libraries", **context).json()["items"][0]["ref"]
            pdf = self.post("browse", ref=ref, **context).json()["items"][1]["ref"]
            self.post("remember-books", refs=[pdf], **link, **context)
            self.assertTrue(self.post("recall-books", **link, **context).json()["items"])
            self.assertEqual(self.client.delete("/api/workbuddy/settings", headers=self.headers).status_code, 200)
            self.assertEqual(self.post("recall-books", **link, **context).json(), {"items": []})
            self.app.enable()
            self.assertEqual(self.post("recall-books", **link, **context).json(), {"items": []})

    def test_capture_proof_is_bound_to_question_and_book(self):
        self.select()
        args = dict(ref=self.first, question="争点为何？")
        self.post("capture", 409, **args)
        self.post("launch")
        self.launch.assert_called_once_with()
        proof = self.post("prefill", **args).json()["proof"]
        self.prefill.assert_called_once_with(self.one["title"], args["question"])
        self.post("capture", 409, ref=self.second, question=args["question"], proof=proof)
        self.post("capture", 409, ref=self.first, question="另一个问题", proof=proof)
        self.capture.assert_not_called()
        answer = self.post("capture", proof=proof, **args).json()
        self.assertEqual(answer["answer"], "本书的答复")
        self.capture.assert_called_once_with(self.one["title"], args["question"])
        self.post("goto", ref=self.first, page=5)
        self.goto.assert_called_once_with(self.one["title"], 5)
        self.media.assert_not_called()

    def test_restricted_media_is_not_an_expired_account_and_never_opens_native(self):
        self.select()
        for code, status in (("auth", 401), ("restricted", 403), ("network", 502)):
            self.media.side_effect = ima_client.ImaError("示例错误", code)
            response = self.post("preview", status, ref=self.first, page=1)
            self.assertEqual(response.json()["code"], code)
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.preview.assert_not_called()
        self.launch.assert_not_called()
        self.media.side_effect = None
        self.preview.side_effect = ima_pdf.PdfError("需在客户端查看")
        self.post("preview", 422, ref=self.first, page=1)
        self.prefill.side_effect = ima_native.NativeError("窗口变化")
        self.post("prefill", 422, ref=self.first, question="问题")

    def test_recheck_account_before_using_grant_and_after_results_arrive(self):
        self.select()

        def rotate(result):
            self.fingerprint.return_value = "secret-new"
            return result

        self.media.side_effect = lambda _: rotate(self.grant)
        self.post("preview", 409, ref=self.first, page=5)
        self.preview.assert_not_called()
        self.fingerprint.return_value = "secret-account"
        self.media.side_effect = None
        self.preview.side_effect = lambda *_: rotate(b"secret-page")
        self.post("preview", 409, ref=self.first, page=5)
        self.preview.assert_called_once()

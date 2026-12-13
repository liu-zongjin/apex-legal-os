"""Isolated regressions for UID reuse across mailbox logins and generations."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import qq_mail_mcp as mail
from backend.qq_mail_routes import create_router


def scoped_imap(login, generation):
    client = Mock()
    client._stella_account_scope = mail.mailbox_account_scope("qq_mail", login)
    client.select.return_value = ("OK", [b"1"])
    client.response.return_value = ("UIDVALIDITY", [generation])
    client.uid.side_effect = lambda command, _, query: (
        ("OK", [b"42" if query == b"ALL" else b""]) if command == "search"
        else ("OK", [b""])
    )
    return client


class MailboxScopeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        base = patch.object(mail, "_BASE_DIR", self.root)
        base.start()
        self.addCleanup(base.stop)
        self.first = scoped_imap("first@example.test", b"12")
        self.second = scoped_imap("second@example.test", b"12")
        self.recreated = scoped_imap("second@example.test", b"13")

    def test_summary_cache_reuse_and_invalidation(self):
        mail._save_summary_cache("qq_mail", {"mails": {
            "42": {"uid": "42", "date": "2026-05-01", "subject": "legacy without identity"},
        }})
        summaries = [{"42": {"uid": "42", "date": "2026-11-01", "subject": f"message-{index}"}}
                     for index in range(1, 4)]
        with patch.object(mail, "_connect", side_effect=[self.first, self.first, self.second, self.recreated]), \
                patch.object(mail, "_fetch_summaries", side_effect=summaries) as fetch:
            first, repeated, second, recreated = (mail.list_mail_page() for _ in range(4))

        self.assertEqual(fetch.call_count, 3)
        self.assertEqual([page["mails"][0]["subject"] for page in (first, repeated, second, recreated)],
                         ["message-1", "message-1", "message-2", "message-3"])
        self.assertEqual(first["cache_scope"], repeated["cache_scope"])
        self.assertNotEqual(first["account_scope"], second["account_scope"])
        self.assertEqual(second["account_scope"], recreated["account_scope"])
        self.assertNotEqual(second["cache_scope"], recreated["cache_scope"])

    def test_history_pages_use_exclusive_uid_cursor_and_verify_scope(self):
        scope = mail._select_mailbox_scope(self.first, "INBOX")
        self.first.uid.side_effect = lambda command, _, query: (
            ("OK", [b"10 11 12 13 14"] if query == b"ALL" else [b""])
        )
        def summaries(client, uids, unread):
            return {uid: {"uid": uid, "date": "2026-11-01", "subject": "message " + uid} for uid in uids}
        with patch.object(mail, "_connect", return_value=self.first), \
                patch.object(mail, "_fetch_summaries", side_effect=summaries):
            first = mail.list_mail_page(limit=2)
            second = mail.list_mail_page(limit=2, before_uid=int(first["next_before_uid"]), expected_scope=scope)
            last = mail.list_mail_page(limit=2, before_uid=int(second["next_before_uid"]), expected_scope=scope)
            with self.assertRaises(mail.MailboxScopeChanged):
                mail.list_mail_page(limit=2, before_uid=12, expected_scope="stale")
        self.assertEqual([[m["uid"] for m in page["mails"]] for page in (first, second, last)],
                         [["14", "13"], ["12", "11"], ["10"]])
        self.assertIsNone(last["next_before_uid"])

    def test_unverified_generation_reads_fresh_without_persisting(self):
        self.first.response.return_value = ("UIDVALIDITY", [None])
        with patch.object(mail, "_connect", return_value=self.first), \
                patch.object(mail, "_fetch_summaries", return_value={"42": {"uid": "42", "subject": "live"}}) as fetch:
            page = mail.list_mail_page()
            mail.list_mail_page()
        self.assertIsNone(page["cache_scope"])
        self.assertEqual(page["mails"][0]["subject"], "live")
        self.assertEqual(fetch.call_count, 2)
        self.assertFalse(mail._summary_cache_path("qq_mail").exists())

    def test_http_rejects_a_stale_uid_before_imap_fetch_or_store(self):
        old_scope = mail._select_mailbox_scope(self.first, "INBOX")
        app = FastAPI()
        app.include_router(create_router(self.root, frontend_dir=self.root).router)
        with patch.object(mail, "_connect", return_value=self.recreated), TestClient(app) as client:
            calls = [
                client.get("/api/qq-mail/mails/42", params={"cache_scope": old_scope}),
                client.get("/api/qq-mail/mails/42", params={"cache_scope": old_scope, "verify_cached": True}),
                client.post("/api/qq-mail/mails/42/read-state", json={"cache_scope": old_scope}),
                client.request("DELETE", "/api/qq-mail/mails/42", json={"cache_scope": old_scope}),
                client.post("/api/qq-mail/mails/classify-english", json={"cache_scope": old_scope, "uids": ["42"]}),
                client.post("/api/qq-mail/mails/42/collect", data={"cache_scope": old_scope}),
            ]
        self.assertEqual([result.status_code for result in calls], [409] * len(calls))
        self.recreated.uid.assert_not_called()

    def test_cached_body_revalidated_without_fetching_message(self):
        scope = mail._select_mailbox_scope(self.first, "INBOX")
        self.first.uid.side_effect = [
            ("OK", [b"5 (UID 42)"]), ("OK", [None]), ("OK", [b"6 (UID 420)"]),
        ]
        with patch.object(mail, "_connect", return_value=self.first), patch.object(mail, "_fetch_message") as fetch:
            result = mail.read_mail("42", expected_scope=scope, verify_cached=True)
            self.assertTrue(result["cached_body_valid"])
            with self.assertRaisesRegex(mail.QQMailMCPError, "已移动或删除"):
                mail.read_mail("42", expected_scope=scope, verify_cached=True)
        self.assertEqual([action.args[:3] for action in self.first.uid.call_args_list], [
            ("fetch", "42", "(UID)"), ("store", "42", "+FLAGS.SILENT"), ("fetch", "42", "(UID)"),
        ])
        fetch.assert_not_called()

    def test_compose_and_contacts_distinguish_configured_login(self):
        previous = self.first._stella_account_scope
        mail._record_contacts("qq_mail", "previous@example.test", account_scope=previous)
        mail._record_contacts("qq_mail", "current@example.test", account_scope=self.second._stella_account_scope)
        with patch.object(mail, "_credentials", return_value=("second@example.test", "mock-code")), \
                patch.object(mail, "_login_credentials", return_value=("second@example.test", "mock-code")), \
                patch.object(mail, "_login_address", return_value="second@example.test"), \
                patch.object(mail, "_send_smtp_message") as send, patch.object(mail, "_append_message") as append:
            self.assertEqual([entry["email"] for entry in mail.list_contacts()], ["current@example.test"])
            with self.assertRaises(mail.MailboxScopeChanged):
                mail.list_contacts(expected_account_scope=previous)
            with self.assertRaises(mail.MailboxScopeChanged):
                mail.send_mail("qq_mail", "target@example.test", "", "", expected_account_scope=previous)
            with self.assertRaises(mail.MailboxScopeChanged):
                mail.save_draft("qq_mail", "target@example.test", "", "", expected_account_scope=previous)
        send.assert_not_called()
        append.assert_not_called()

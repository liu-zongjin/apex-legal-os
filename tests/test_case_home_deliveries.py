"""Exercise case-home feeds and navigation with anonymous fixtures."""
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch


class CaseHomeDeliveryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js required")
    def test_case_home_delivery_and_court_panels(self):
        result = subprocess.run(
            ["node", "tests/case_home_deliveries.js"],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class CaseHomeMailTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_visible_unread_headers_from_current_account_are_marked(self):
        from backend import main

        mail = {"subject": "补正通知", "from": "示例人民法院", "uid": "7"}
        page = {"account_scope": "a", "cache_scope": "box-a", "mails": [
            mail, {**mail, "subject": "验证码 123456", "uid": "8"},
            {**mail, "subject": "Newsletter", "uid": "9"},
        ]}
        with (patch.object(main.qq_mail_mcp, "MAILBOX_CONFIGS", ["qq_mail"]),
              patch.object(main.qq_mail_mcp, "configured_mailbox_account_scope", return_value="a"),
              patch.object(main.qq_mail_mcp, "list_mail_page", return_value=page) as listing):
            items = (await main._read_home_reminder_mail(("a",)))["items"]
            self.assertEqual([item["id"] for item in items], ["7", "8"])
            self.assertEqual([item["id"] for item in items if item.get("judicial")], ["7"])
            self.assertEqual(items[0]["target"]["cache_scope"], "box-a")
            listing.assert_called_once_with(limit=50, unread_only=True, account="qq_mail", folder="inbox")
            listing.return_value = {**page, "account_scope": "b"}
            self.assertEqual((await main._read_home_reminder_mail(("a",)))["items"], [])

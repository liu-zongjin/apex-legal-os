import io
import os
import runpy
import tempfile
import unittest
import zipfile
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import requests

import feishu_bot
from scripts.apex_guard import ROOT, private_research_check, secret_check, GuardFailure


def example_hook(name):
    return "https://open.feishu.cn" + "/open-apis/bot/v2/hook/" + name


class PublicSourceBoundaryTests(unittest.TestCase):
    def test_internal_reports_are_rejected_even_if_force_added(self):
        for path in ['docs/verification/session.md','docs/reviews/internal.md','docs/validation/run.md','CASE_REFERENCE_STUDY.md','.private/audit/notes.md']:
            with self.subTest(path=path),self.assertRaises(GuardFailure):
                private_research_check(['backend/main.py',path])

    def test_runtime_integrations_and_public_docs_remain_allowed(self):
        private_research_check(['backend/ai_config.py','frontend/ai-api-manager.html','docs/architecture/SYSTEM_MAP.md','README.md'])

    def test_empty_snapshot_is_allowed(self):
        private_research_check([])

    def test_private_settings_and_literals_are_blocked_without_printing_values(self):
        files = {
            "feishu_config.py": "",
            ".env.private": "",
            "local_feishu_article_config.json": "",
            "feishu_config_template.py": "\n" + example_hook("example-secret"),
            "notes.txt": example_hook("example-secret").replace("feishu.cn", "larksuite.com"),
            "launch.plist": "/Users/" + "example-user/project",
            "setup.ps1": "C:\\Users\\" + "example-user\\project",
        }
        with tempfile.TemporaryDirectory() as directory, patch("scripts.apex_guard.repo_files", return_value=list(files)):
            for name, body in files.items():
                (Path(directory) / name).write_text(body, encoding="utf-8")
            with self.assertRaises(GuardFailure) as raised:
                secret_check(Path(directory))
        report = str(raised.exception)
        for name in files:
            self.assertIn(name, report)
        self.assertIn("feishu_config_template.py:2", report)
        self.assertNotIn("example-secret", report)
        self.assertNotIn("example-user", report)

    def test_word_template_check_reports_fields_without_identities(self):
        with tempfile.TemporaryDirectory() as directory, patch("scripts.apex_guard.repo_files", return_value=["template.docx"]):
            with zipfile.ZipFile(Path(directory) / "template.docx", "w") as document:
                document.writestr("docProps/core.xml", '<props xmlns:d="urn:test"><d:creator>private-name</d:creator></props>')
                document.writestr("docProps/app.xml", "<props><Company>private-company</Company></props>")
            with self.assertRaises(GuardFailure) as raised:
                secret_check(Path(directory))
        report = str(raised.exception)
        self.assertIn("creator", report)
        self.assertIn("Company", report)
        self.assertNotIn("private-", report)


class FeishuNotificationTests(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(redirect_stdout(self.output))
        stack.enter_context(patch.dict(os.environ, {}, clear=True))
        self.post = stack.enter_context(patch("requests.post"))
        self.notify = runpy.run_path(str(ROOT / "fada-wang/check_update.py"))["send_feishu_notification"]

    def test_no_implicit_recipient_or_cross_use(self):
        os.environ["FEISHU_WEBHOOK_URL"] = example_hook("knowledge")
        os.environ["FADA_FEISHU_WEBHOOK"] = "  "
        self.assertFalse(self.notify("title", "private content"))
        self.assertFalse(feishu_bot.send_access_link())
        os.environ["KB_ACCESS_URL"] = example_hook("mistaken-paste")
        self.assertFalse(feishu_bot.send_access_link())
        self.post.assert_not_called()
        self.assertNotIn("private content", self.output.getvalue())

    def test_configured_recipients_and_success_response(self):
        os.environ.update(FADA_FEISHU_WEBHOOK=example_hook("updates"),
                          FEISHU_WEBHOOK_URL=example_hook("knowledge"), KB_ACCESS_URL="https://example.invalid")
        self.post.return_value.status_code = 200
        self.post.return_value.json.side_effect = [{"code": 0}, {"StatusCode": 0}]
        self.assertTrue(self.notify("title", "summary", is_update=True))
        self.assertTrue(feishu_bot.send_access_link())
        self.assertEqual([call.args[0] for call in self.post.call_args_list],
                         [example_hook("updates"), example_hook("knowledge")])
        for call in self.post.call_args_list:
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertNotIn("/hook/", str(call.kwargs["json"]))

    def test_failures_do_not_log_secrets_or_claim_delivery(self):
        hook = example_hook("example-secret")
        os.environ["FADA_FEISHU_WEBHOOK"] = hook
        response = self.post.return_value
        response.status_code = 403
        response.text = hook
        self.assertFalse(self.notify("title", "content"))
        response.status_code = 200
        response.json.return_value = {"code": 1, "msg": hook}
        self.assertFalse(self.notify("title", "content"))
        response.json.side_effect = ValueError(hook)
        self.assertFalse(self.notify("title", "content"))
        self.post.side_effect = requests.ConnectionError(hook)
        self.assertFalse(self.notify("title", "content"))
        self.assertNotIn("example-secret", self.output.getvalue())
        self.assertNotIn("已发送", self.output.getvalue())

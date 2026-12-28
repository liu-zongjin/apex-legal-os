"""No network or Stella profile. All message fixtures are deliberately synthetic."""
import io
from contextlib import redirect_stderr, redirect_stdout
from unittest import TestCase
from unittest.mock import patch

from scripts import workbuddy_localassistant_probe as probe


def packet(**data):
    return {"code": 0, "data": data}


class WorkBuddyProbeTests(TestCase):
    def setUp(self):
        transport = patch.object(probe.http.client, "HTTPSConnection")
        self.connect = transport.start()
        self.addCleanup(transport.stop)
        self.client = self.connect.return_value
        self.response = self.client.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = b'{"code":0,"data":{"online":true}}'

    def test_offline_default_and_rejected_arguments_do_not_request_a_token(self):
        with patch.object(probe.getpass, "getpass") as prompt, patch.object(probe.sys, "stdin") as stdin, \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            stdin.isatty.return_value = False
            self.assertEqual(probe.main([]), 0)
            self.assertIn("离线模拟", out.getvalue())
            self.assertEqual(probe.main(["--check-pc"]), 2)
            stdin.isatty.return_value = True
            for arg in ["--send", "--history", "--check", "secret-placeholder"]:
                self.assertEqual(probe.main([arg]), 2)
            self.assertNotIn("secret-placeholder", err.getvalue())
            prompt.assert_not_called()
        self.connect.assert_not_called()

    def test_cancel_or_invalid_input_stays_offline(self):
        with patch.object(probe.sys, "stdin"), redirect_stderr(io.StringIO()):
            with patch.object(probe.getpass, "getpass", return_value=""):
                self.assertEqual(probe.main(["--check-pc"]), 2)
            with patch.object(probe.getpass, "getpass", side_effect=probe.getpass.GetPassWarning):
                self.assertEqual(probe.main(["--check-pc"]), 2)
            with self.assertRaises(probe.ProbeError):
                probe.pc_online("invalid\r\nheader")
        self.connect.assert_not_called()

    def test_live_option_only_issues_one_read_only_request_and_prints_the_boolean(self):
        with patch.object(probe.sys, "stdin"), patch.object(probe.getpass, "getpass", return_value="demo"), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(probe.main(["--check-pc"]), 0)
        self.assertEqual(out.getvalue().strip(), "本人账号的 PC 助理在线")
        self.connect.assert_called_once_with("www.workbuddy.cn", timeout=8)
        self.client.request.assert_called_once_with("GET", "/openapi/v2/localassistant",
                                                    headers={"Authorization": "Bearer demo", "Accept": "application/json"})
        self.client.close.assert_called_once()

    def test_offline_is_distinct_from_error_or_unexpected_payload(self):
        self.response.read.return_value = b'{"code":0,"data":{"online":false}}'
        self.assertIs(probe.pc_online("demo"), False)
        for raw in (b'{"code":0,"data":{"online":"false"}}', b'{"code":0,"data":{"online":1}}',
                    b'{"code":false,"data":{"online":true}}', b'{"code":123,"msg":"sensitive"}',
                    b'{"data":{"online":true}}', b"[]", b"<html>", b"0" * 16385):
            with self.subTest(raw=raw[:80]), self.assertRaises(probe.ProbeError):
                self.response.read.return_value = raw
                probe.pc_online("demo")

    def test_redirect_denial_throttling_and_network_error_never_retry_or_print_response(self):
        for status in (302, 401, 403, 429, 502, 503, None):
            with self.subTest(status=status), patch.object(probe.sys, "stdin"), \
                    patch.object(probe.getpass, "getpass", return_value="private"), \
                    redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()) as out:
                self.connect.reset_mock()
                self.response.status = status
                self.response.read.return_value = b'{"msg":"private"}'
                self.client.getresponse.side_effect = None if status else TimeoutError("private")
                self.assertEqual(probe.main(["--check-pc"]), 1)
                self.client.request.assert_called_once()
                self.response.read.assert_not_called()
                self.client.close.assert_called_once()
                self.assertNotIn("private", err.getvalue() + out.getvalue())

    def test_delivery_ack_is_not_completion_and_ambiguous_send_is_not_replayed(self):
        ack = packet(message_id="demo-a")
        self.assertEqual(probe.simulate_delivery(ack, None), "需用户发送")
        self.assertEqual(probe.simulate_delivery(ack, None, approved=True), "已收消息，等待本机领取")
        self.assertEqual(probe.simulate_delivery(None, None, approved=True), "投递未知，停止重发")
        for invalid in (packet(), packet(message_id=" "), packet(message_id=5), {"code": 1}):
            with self.assertRaises(probe.ProbeError):
                probe.simulate_delivery(invalid, None, approved=True)
        self.connect.assert_not_called()

    def test_incremental_cursor_cannot_identify_a_case_or_authorize_a_tool(self):
        def assess(*messages):
            return probe.simulate_delivery(packet(message_id="a"), packet(messages=list(messages)), approved=True)

        reply = {"message_id": "b", "role": "assistant", "msg_type": "text", "content": ["DEMO-A"],
                 "attachments": [{"file": "demo"}], "metadata": {"task_id": "DEMO-A"}}
        self.assertEqual(assess(), "等待本机回执")
        self.assertEqual(assess(dict(reply, message_id="a")), "等待本机回执")
        self.assertEqual(assess(reply, reply), "缺少任务关联，禁止归案")
        self.assertEqual(assess(dict(reply, role="user", message_id="c"), reply), "可能混入其他对话，禁止归案")
        self.assertEqual(assess(dict(reply, msg_type="permission")), "留在客户端处理，不自动审批")
        with self.assertRaises(probe.ProbeError):
            assess({"role": "assistant"})
        self.connect.assert_not_called()

import datetime as dt
import json
import smtplib
import ssl
import sys
import tempfile
import unittest
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from PyPDF2 import PdfWriter
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

from backend import qq_mail_mcp
from backend.qq_mail_routes import create_router


class QQMailCacheTests(unittest.TestCase):
    def test_netease_enterprise_mailbox_is_registered_with_private_credentials(self):
        config = qq_mail_mcp.MAILBOX_CONFIGS["netease_exmail"]

        self.assertEqual(config["label"], "网易企业邮箱")
        self.assertEqual(config["host"], "imap.qiye.163.com")
        self.assertEqual(config["address_env"], "NETEASE_EXMAIL_ADDRESS")
        self.assertEqual(config["code_env"], "NETEASE_EXMAIL_AUTH_CODE")
        self.assertIn("mail.qiye.163.com/static/sirius-web", config["portal_url"])

    def test_netease_enterprise_mailbox_uses_ssl_smtp(self):
        self.assertEqual(qq_mail_mcp.SMTP_HOSTS["netease_exmail"], ("smtp.qiye.163.com", 465))
        self.assertTrue(qq_mail_mcp.MAILBOX_CONFIGS["netease_exmail"]["smtp_server_saves_sent"])

    def test_netease_enterprise_mailbox_uses_its_chinese_imap_folders(self):
        self.assertEqual(qq_mail_mcp._folder_name("sent", "netease_exmail"), "&XfJT0ZAB-")
        self.assertEqual(qq_mail_mcp._folder_name("drafts", "netease_exmail"), "&g0l6P3ux-")
        self.assertEqual(qq_mail_mcp._folder_name("sent", "qq_mail"), '"Sent Messages"')

    def test_all_mailbox_connections_require_valid_server_certificates_and_hostnames(self):
        with patch.object(qq_mail_mcp, "_login_credentials", return_value=("login@example.test", "auth-code")):
            for account, config in qq_mail_mcp.MAILBOX_CONFIGS.items():
                with self.subTest(account=account), ExitStack() as stack:
                    imap = stack.enter_context(patch.object(qq_mail_mcp.imaplib, "IMAP4_SSL", autospec=True))
                    smtp = stack.enter_context(patch.object(smtplib, "SMTP_SSL", autospec=True))
                    imap.return_value.sock = Mock()
                    imap.return_value.login.return_value = ("OK", [])
                    smtp.return_value.sendmail.return_value = {}
                    qq_mail_mcp._connect(account)
                    qq_mail_mcp._send_smtp_message(account, "sender@example.test", "login@example.test",
                                                   "auth-code", ["recipient@example.test"], b"anonymous message")
                    self.assertEqual(imap.call_args.args, (config["host"], qq_mail_mcp.IMAP_PORT))
                    self.assertEqual(smtp.call_args.args, qq_mail_mcp.SMTP_HOSTS[account])
                    for context in (imap.call_args.kwargs["ssl_context"], smtp.call_args.kwargs["context"]):
                        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
                        self.assertTrue(context.check_hostname)

    def test_certificate_failure_stops_connection_without_retrying(self):
        failure = ssl.SSLCertVerificationError("hostname mismatch")
        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_login_credentials", return_value=("login@example.test", "auth-code")))
            imap = stack.enter_context(patch.object(qq_mail_mcp.imaplib, "IMAP4_SSL", side_effect=failure))
            smtp = stack.enter_context(patch.object(smtplib, "SMTP_SSL", side_effect=failure))
            with self.assertRaisesRegex(qq_mail_mcp.QQMailMCPError, "服务器证书验证失败"):
                qq_mail_mcp._connect("qq_mail")
            with self.assertRaisesRegex(qq_mail_mcp.QQMailMCPError, "服务器证书验证失败"):
                qq_mail_mcp._send_smtp_message("qq_mail", "sender@example.test", "login@example.test",
                                               "auth-code", ["recipient@example.test"], b"anonymous message")
        imap.assert_called_once()
        smtp.assert_called_once()

    def test_mail_tls_uses_installed_ca_bundle_if_default_trust_is_missing(self):
        blank_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with patch.dict("os.environ", {"SSL_CERT_FILE": "", "SSL_CERT_DIR": ""}):
            with patch.object(ssl, "create_default_context", return_value=blank_context):
                context = qq_mail_mcp._mail_tls_context()

        self.assertGreater(context.cert_store_stats()["x509_ca"], 0)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_mail_tls_honors_explicit_ca_file_on_all_runtimes(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict("os.environ", {"SSL_CERT_FILE": str(Path(temp) / "missing.pem"), "SSL_CERT_DIR": ""}):
                with self.assertRaises(OSError):
                    qq_mail_mcp._mail_tls_context()

    def test_enterprise_mail_can_use_separate_internal_login_address(self):
        with patch.object(qq_mail_mcp.ai_config, "EXMAIL_ADDRESS", "alias@example.com"), \
                patch.object(qq_mail_mcp.ai_config, "EXMAIL_LOGIN", "member@tenant.wecom.work"), \
                patch.object(qq_mail_mcp.ai_config, "EXMAIL_AUTH_CODE", "client-password"):
            self.assertEqual(qq_mail_mcp._address("qq_exmail"), "alias@example.com")
            self.assertEqual(qq_mail_mcp._login_address("qq_exmail"), "member@tenant.wecom.work")
            self.assertEqual(qq_mail_mcp._login_credentials("qq_exmail"), ("member@tenant.wecom.work", "client-password"))

    def test_netease_send_does_not_append_a_second_sent_copy(self):
        client = Mock()
        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_credentials", return_value=("sender@example.com", "auth-code")))
            stack.enter_context(patch.object(qq_mail_mcp, "_login_address", return_value="sender@example.com"))
            stack.enter_context(patch.object(smtplib, "SMTP_SSL", return_value=client))
            append = stack.enter_context(patch.object(qq_mail_mcp, "_append_message"))
            stack.enter_context(patch.object(qq_mail_mcp, "_record_contacts"))

            result = qq_mail_mcp.send_mail(
                "netease_exmail", "recipient@example.com", "测试邮件", "正文",
                bcc="blind@example.test",
            )

        self.assertTrue(result["success"])
        self.assertTrue(result["submitted_to_smtp"])
        self.assertTrue(result["saved_to_sent"])
        append.assert_not_called()
        client.sendmail.assert_called_once()
        self.assertEqual(client.sendmail.call_args.args[1], ["recipient@example.com", "blind@example.test"])
        self.assertNotIn(b"\nBcc:", client.sendmail.call_args.args[2])
        client.quit.assert_called_once()

    def test_netease_cloud_attachment_is_uploaded_before_smtp(self):
        client = Mock()
        client.sendmail.return_value = {}
        calls = []
        progress = Mock()

        def cloud_request(request, **kwargs):
            url = urlsplit(request.full_url)
            calls.append(request)
            if url.path == qq_mail_mcp.NETEASE_CLOUD_TOKEN_PATH:
                self.assertEqual(request.get_method(), "GET")
                self.assertEqual(parse_qs(url.query)["fileName"], ["report.pdf"])
                return {"code": 0, "data": {
                    "bucketName": "bucket", "nosKey": "folder/report.pdf",
                    "fileId": 17, "token": "upload-token", "uploadHost": "http://nosup-hz1.127.net",
                }}
            if url.path == qq_mail_mcp.NETEASE_CLOUD_CONTEXT_PATH:
                self.assertEqual(parse_qs(request.data.decode())["context"], ["nos-context"])
                return {"code": 0, "data": True}
            if url.path == qq_mail_mcp.NETEASE_CLOUD_FINISH_PATH:
                self.assertEqual(parse_qs(request.data.decode())["fileId"], ["17"])
                return {"code": 0, "data": {
                    "identity": "cloud-17",
                    "downloadUrl": "https://mail.qiye.163.com/cloud/report.pdf",
                    "expireTime": 1790000000000,
                }}
            self.assertEqual(url.netloc, "nosup-hz1.127.net")
            self.assertEqual(url.scheme, "https")
            self.assertEqual(url.path, "/bucket/folder/report.pdf")
            self.assertEqual(request.get_method(), "POST")
            self.assertIsNone(request.get_header("Cookie"))
            self.assertEqual(request.get_header("X-nos-token"), "upload-token")
            params = parse_qs(url.query)
            return {"offset": int(params["offset"][0]) + len(request.data), "context": "nos-context"}

        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_credentials", return_value=("sender@example.com", "auth-code")))
            stack.enter_context(patch.object(qq_mail_mcp, "_login_address", return_value="sender@example.com"))
            stack.enter_context(patch.object(qq_mail_mcp, "_netease_web_cookie", return_value="sid=web-session"))
            stack.enter_context(patch.object(qq_mail_mcp, "_netease_json_request", side_effect=cloud_request))
            stack.enter_context(patch.object(qq_mail_mcp, "NETEASE_NOS_CHUNK_BYTES", 3))
            stack.enter_context(patch.object(smtplib, "SMTP_SSL", return_value=client))
            stack.enter_context(patch.object(qq_mail_mcp, "_record_contacts"))

            result = qq_mail_mcp.send_mail(
                "netease_exmail", "recipient@example.com", "云附件测试", "正文",
                attachments=[{"filename": "empty.txt", "content": b""},
                             {"filename": "report.pdf", "content": b"pdf-bytes"}],
                use_cloud_attachments=True, report_progress=progress,
            )

        self.assertEqual(result["cloud_attachment_count"], 1)
        self.assertEqual(result["cloud_attachment_mode"], "netease_cloud_link")
        storage_requests = [req for req in calls if urlsplit(req.full_url).hostname == "nosup-hz1.127.net"]
        self.assertEqual([bytes(req.data) for req in storage_requests], [b"pdf", b"-by", b"tes"])
        stages = [parse_qs(urlsplit(req.full_url).query, keep_blank_values=True) for req in storage_requests]
        self.assertEqual([stage["offset"][0] for stage in stages], ["0", "3", "6"])
        self.assertEqual([stage["complete"][0] for stage in stages], ["false", "false", "true"])
        self.assertEqual([stage["context"][0] for stage in stages], ["", "nos-context", "nos-context"])
        self.assertEqual(calls[-1].get_header("Cookie"), "sid=web-session")
        self.assertEqual(calls[-1].get_header("Content-type"), "application/x-www-form-urlencoded;charset=UTF-8")
        self.assertEqual(
            [entry.kwargs for entry in progress.call_args_list if entry.args[0] == "cloud_upload"],
            [{"index": 1, "loaded": size, "total": 9} for size in (0, 3, 6, 9)],
        )
        phases = [entry.args[0] for entry in progress.call_args_list]
        self.assertLess(phases.index("cloud_finalize"), phases.index("cloud_ready"))
        self.assertLess(phases.index("cloud_ready"), phases.index("smtp_start"))
        sent = client.sendmail.call_args.args[2]
        self.assertNotIn(b"pdf-bytes", sent)
        self.assertIn(b"Content-Type: text/plain", sent)
        parsed = BytesParser(policy=policy.default).parsebytes(sent)
        self.assertEqual([(part.get_filename(), part.get_payload(decode=True)) for part in parsed.iter_attachments()],
                         [("empty.txt", b"")])
        plain = next(part for part in parsed.walk() if part.get_content_type() == "text/plain").get_content()
        self.assertIn("企业邮箱云附件：", plain)
        self.assertNotIn("网易云附件（文件已上传", plain)
        self.assertIn("0.00M", plain)
        self.assertIn("过期时间：2026-09-21 22:13:20", plain)
        self.assertIn("https://mail.qiye.163.com/cloud/report.pdf", plain)
        html = next(part for part in parsed.walk() if part.get_content_type() == "text/html").get_content()
        self.assertIn("网易企业邮箱云附件", html)
        self.assertIn('data-cloud-expire-at="1790000000000"', html)
        self.assertIn("过期时间：2026-09-21 22:13:20", html)
        self.assertIn(">下载</a>", html)

    def test_netease_single_part_proceeds_directly_to_finish(self):
        with patch.object(qq_mail_mcp, "_netease_cloud_token", return_value={
            "fileId": 8, "bucketName": "bucket", "nosKey": "report.pdf", "token": "test-token",
        }), patch.object(qq_mail_mcp, "_netease_nos_request", return_value={"offset": 4, "context": "test-context"}), \
                patch.object(qq_mail_mcp, "_netease_cloud_request", return_value={
                    "code": 0, "data": {"downloadUrl": "https://mail.qiye.163.com/cloud/report.pdf"},
                }) as cloud_request:
            attachment = qq_mail_mcp._upload_netease_cloud_attachment("report.pdf", b"test", "mock-cookie", Mock())

        cloud_request.assert_called_once_with(
            "POST", qq_mail_mcp.NETEASE_CLOUD_FINISH_PATH, cookie="mock-cookie",
            body={"fileId": 8, "nosKey": "report.pdf", "fileSize": 4},
        )
        self.assertEqual(attachment["download_url"], "https://mail.qiye.163.com/cloud/report.pdf")

    def test_explicit_netease_cloud_failure_does_not_send_normal_attachment(self):
        progress = Mock()
        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_credentials", return_value=("sender@example.test", "auth-code")))
            stack.enter_context(patch.object(qq_mail_mcp, "_login_address", return_value="sender@example.test"))
            stack.enter_context(patch.object(qq_mail_mcp, "_netease_web_cookie", return_value="sid=expired"))
            opener = stack.enter_context(patch.object(qq_mail_mcp, "build_opener"))
            opener.return_value.open.side_effect = HTTPError(
                qq_mail_mcp.NETEASE_CLOUD_API_HOST, 401, "Unauthorized", {}, BytesIO(),
            )
            smtp = stack.enter_context(patch.object(smtplib, "SMTP_SSL"))
            with self.assertRaisesRegex(qq_mail_mcp.NeteaseCloudSessionError, "重新登录"):
                qq_mail_mcp.send_mail(
                    "netease_exmail", "recipient@example.test", "附件", "正文",
                    attachments=[{"filename": "report.txt", "content": b"anonymous"}],
                    use_cloud_attachments=True, report_progress=progress,
                )
        smtp.assert_not_called()
        progress.assert_called_with("cloud_failed", index=0)

    def test_smtp_progress_counts_only_bytes_written_during_data(self):
        client = smtplib.SMTP_SSL()
        client.ehlo_resp = b"hello"
        client.login = Mock()
        client.sock = Mock()
        socket_send = client.sock.sendall
        client.getreply = Mock(side_effect=[
            (250, b"sender ok"), (250, b"recipient ok"), (354, b"send data"), (250, b"ok"), (221, b"bye"),
        ])
        body = b".line\r\n" + b"a" * (1024 * 1024)
        progress = Mock()
        with patch.object(smtplib, "SMTP_SSL", return_value=client):
            qq_mail_mcp._send_smtp_message(
                "netease_exmail", "sender@example.test", "sender@example.test",
                "auth-code", ["recipient@example.test"], body, progress=progress,
            )
        chunks = [bytes(entry.args[0]) for entry in socket_send.call_args_list if isinstance(entry.args[0], memoryview)]
        self.assertEqual(b"".join(chunks), b"." + body + b"\r\n.\r\n")
        self.assertEqual(progress.call_args_list, [call(len(chunks[0]), len(body) + 6), call(len(body) + 6, len(body) + 6)])

    def test_netease_cloud_session_check_does_not_upload_a_file(self):
        calls = []

        def cloud_request(method, path, **kwargs):
            calls.append((method, path, kwargs))
            return {"code": 0, "data": {
                "bucketName": "bucket", "nosKey": "session-check", "token": "upload-token",
            }}

        with patch.object(qq_mail_mcp, "_netease_cloud_request", side_effect=cloud_request):
            result = qq_mail_mcp.check_netease_cloud_session()

        self.assertTrue(result["ok"])
        self.assertEqual(result["message"], "网易云附件网页会话有效")
        self.assertEqual([item[0] for item in calls], ["GET"])
        self.assertEqual(calls[0][2]["query"]["fileName"], "apex-cloud-session-check.txt")

    def test_qq_large_attachment_uses_qq_transfer_station_before_smtp(self):
        client = Mock()
        client.sendmail.return_value = {}
        calls = []
        content = b"qq-large-file"

        def qq_request(method, path, **kwargs):
            calls.append((method, path, kwargs))
            if path == qq_mail_mcp.QQ_FTN_CREATE_PATH:
                return {"errcode": 0, "sUploadUrl": "https://gzc-dfsup.mail.ftn.qq.com/upload/abc"}
            return {"errcode": 0, "oFiles": [{
                "sName": "large.pdf", "nSize": len(content), "sFileId": "fid-1",
                "sFetchCode": "fetch-1", "sKey": "key-1", "nExpireTime": 3600,
            }]}

        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_credentials", return_value=("sender@qq.com", "auth-code")))
            stack.enter_context(patch.object(qq_mail_mcp, "_login_address", return_value="sender@qq.com"))
            stack.enter_context(patch.object(qq_mail_mcp, "_qq_web_cookie", return_value="sid=web-session"))
            stack.enter_context(patch.object(qq_mail_mcp, "_qq_sid", return_value="sid-1"))
            stack.enter_context(patch.object(qq_mail_mcp, "_qq_web_request", side_effect=qq_request))
            upload = stack.enter_context(patch.object(qq_mail_mcp, "_qq_upload_bytes", return_value={}))
            stack.enter_context(patch.object(smtplib, "SMTP_SSL", return_value=client))
            stack.enter_context(patch.object(qq_mail_mcp, "_record_contacts"))

            result = qq_mail_mcp.send_mail(
                "qq_mail", "recipient@example.com", "QQ超大附件测试", "正文",
                attachments=[{"filename": "large.pdf", "content": content}],
                use_large_attachments=True,
            )

        self.assertEqual(result["large_attachment_count"], 1)
        self.assertEqual(result["large_attachment_mode"], "qq_ftn_link")
        self.assertEqual([item[1] for item in calls], [qq_mail_mcp.QQ_FTN_CREATE_PATH, qq_mail_mcp.QQ_FTN_LIST_PATH])
        upload.assert_called_once()
        sent = client.sendmail.call_args.args[2]
        self.assertNotIn(b"Content-Disposition: attachment", sent)
        self.assertNotIn(content, sent)
        parsed = BytesParser(policy=policy.default).parsebytes(sent)
        plain = next(part for part in parsed.walk() if part.get_content_type() == "text/plain").get_content()
        self.assertIn("QQ邮箱超大附件：", plain)
        self.assertIn("https://mail.qq.com/cgi-bin/ftnDownload302", plain)
        self.assertIn("剩余有效期：", plain)

    def test_qq_large_attachment_session_check(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_qq_sid", return_value="sid-1"))
            request = stack.enter_context(patch.object(
                qq_mail_mcp,
                "_qq_current_web_request",
                return_value={"head": {"ret": 0, "msg": ""}, "body": {"space_limited": 1024}},
            ))
            result = qq_mail_mcp.check_qq_large_attachment_session()

        self.assertTrue(result["ok"])
        self.assertEqual(result["message"], "QQ邮箱超大附件网页会话有效")
        request.assert_called_once()
        self.assertEqual(request.call_args.args[0], qq_mail_mcp.QQ_FTN_CURRENT_USERINFO_PATH)
        self.assertEqual(request.call_args.kwargs["params"], {"bizid": 2})

    def test_send_rejects_oversized_mime_message_before_smtp(self):
        client = Mock()
        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_credentials", return_value=("sender@example.com", "auth-code")))
            stack.enter_context(patch.object(qq_mail_mcp, "_login_address", return_value="sender@example.com"))
            stack.enter_context(patch.object(smtplib, "SMTP_SSL", return_value=client))
            stack.enter_context(patch.object(qq_mail_mcp, "MAX_SMTP_MESSAGE_BYTES", 64))

            with self.assertRaisesRegex(qq_mail_mcp.QQMailMCPError, "超过普通 SMTP 安全上限"):
                qq_mail_mcp.send_mail(
                    "qq_mail", "recipient@example.com", "大附件测试", "正文",
                )

        client.assert_not_called()

    def test_send_reports_smtp_refused_recipients(self):
        client = Mock()
        client.sendmail.return_value = {"recipient@example.com": (552, b"message size limit")}
        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_credentials", return_value=("sender@example.com", "auth-code")))
            stack.enter_context(patch.object(qq_mail_mcp, "_login_address", return_value="sender@example.com"))
            stack.enter_context(patch.object(smtplib, "SMTP_SSL", return_value=client))
            stack.enter_context(patch.object(qq_mail_mcp, "_record_contacts"))

            with self.assertRaisesRegex(qq_mail_mcp.QQMailMCPError, "已接受部分收件人.*recipient@example.com.*552.*message size limit"):
                qq_mail_mcp.send_mail(
                    "netease_exmail", "accepted@example.com, recipient@example.com", "拒收测试", "正文",
                )

        client.quit.assert_called_once()

    def test_draft_round_trips_bcc_without_exposing_it_in_sent_detail(self):
        body = "测试正文" * 1700
        with patch.object(qq_mail_mcp, "_credentials", return_value=("sender@example.test", "auth-code")), \
                patch.object(qq_mail_mcp, "_append_message", return_value=True) as append:
            qq_mail_mcp.save_draft("qq_mail", "to@example.test", "Draft", body, bcc="blind@example.test")

        account, folder, raw, flag = append.call_args.args
        self.assertEqual((account, folder, flag), ("qq_mail", "drafts", r"(\Draft)"))
        message = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(str(message["Bcc"]), "blind@example.test")
        client = Mock()
        client.select.return_value = ("OK", [b"1"])
        with patch.object(qq_mail_mcp, "_connect", return_value=client), \
                patch.object(qq_mail_mcp, "_fetch_message", return_value=(message, raw)), \
                patch.object(qq_mail_mcp, "_set_mail_read_on_client"), \
                patch.object(qq_mail_mcp, "_update_cached_read_state"):
            draft = qq_mail_mcp.read_mail("42", account, "drafts")
            sent = qq_mail_mcp.read_mail("42", account, "sent")
            inbox = qq_mail_mcp.read_mail("42", account, "inbox")
        self.assertEqual(draft["bcc"], "blind@example.test")
        self.assertNotIn("bcc", sent)
        for detail in (draft, sent, inbox):
            self.assertTrue(detail["body_complete"])
            self.assertEqual(detail["body"], body)

    def test_read_mail_uses_selected_mime_body_and_related_images(self):
        message = EmailMessage()
        message.set_content("纯文本正文")
        message.add_alternative("<p>旧版正文</p>", subtype="html")
        message.add_alternative(
            '<p>最新版正文<img src="cid:file%40example.test" onerror="alert(1)">'
            '<img src="cid:missing" alt="缺失的示意图"></p>'
            '<a href="https://example.test/cloud?part=1&amp;file=2">下载</a>',
            subtype="html",
        )
        related = message.get_payload()[-1]
        related.add_related(b"GIF89a", maintype="image", subtype="gif", cid="<file@example.test>")
        root, image = related.get_payload()
        root["Content-ID"] = "<body@example.test>"
        related.set_param("start", "<body@example.test>")
        related.set_payload([image, root])
        forward = EmailMessage()
        forward.set_content("被作为附件转发的纯文本")
        forward.add_alternative("<p>被作为附件转发的 HTML</p>", subtype="html")
        message.add_attachment(forward, filename="attached.eml")
        message.add_attachment("<p>附带的 HTML 文档</p>", subtype="html", filename="report.html")

        raw = message.as_bytes()
        parsed = BytesParser().parsebytes(raw)
        with patch.object(qq_mail_mcp, "_connect"), \
                patch.object(qq_mail_mcp, "_select_mailbox_scope"), \
                patch.object(qq_mail_mcp, "_fetch_message", return_value=(parsed, raw)):
            detail = qq_mail_mcp.read_mail("42", "netease_exmail", "sent")

        self.assertEqual(detail["body"].strip(), "纯文本正文")
        self.assertEqual(detail["body_render_version"], 3)
        html = detail["body_html"]
        self.assertIn("最新版正文", html)
        self.assertIn("data:image/gif;base64,R0lGODlh", html)
        self.assertIn("缺失的示意图", html)
        self.assertIn('href="https://example.test/cloud?part=1&amp;file=2"', html)
        for excluded in ("旧版正文", "被作为附件转发的 HTML", "附带的 HTML 文档", "onerror", "cid:missing"):
            self.assertNotIn(excluded, html)

    def test_read_mail_recovers_mislabeled_chinese_bodies(self):
        for content_type, charset, payload in (
            ("text/plain", "bad-charset", "编码恢复".encode("gb18030")),
            ("text/html", "us-ascii", '<meta charset="gb18030"><p>编码恢复&#x3002;</p>'.encode("gb18030")),
        ):
            with self.subTest(content_type=content_type):
                raw = f"Content-Type: {content_type}; charset={charset}\r\n\r\n".encode("ascii") + payload
                parsed = BytesParser().parsebytes(raw)
                with patch.object(qq_mail_mcp, "_connect"), \
                        patch.object(qq_mail_mcp, "_select_mailbox_scope"), \
                        patch.object(qq_mail_mcp, "_fetch_message", return_value=(parsed, raw)):
                    detail = qq_mail_mcp.read_mail("42", "netease_exmail", "sent")
                self.assertIn("编码恢复", detail["body"])
                if content_type == "text/html":
                    self.assertEqual(detail["body"], "编码恢复。")
                    self.assertIn("编码恢复。", detail["body_html"])

    def test_read_mail_keeps_text_and_cloud_links_while_replacing_netease_icons(self):
        message = EmailMessage()
        message.set_content("第一段：请见 <附件>\n第二段：谢谢")
        cloud_card = EmailMessage()
        cloud_card.set_content(
            '<table class="netease-cloudattach"><tr><td>'
            '<a href="https://example.test/file"><img width="24" height="24" '
            'src="http://mimg.127.net/hxm/dashi/client/pc/icon/icon_pdf.png"></a>'
            '<span>测试文件.pdf</span><a href="https://example.test/file">下载</a>'
            '<img src="https://example.test/hxm/dashi/client/pc/icon/icon_pdf.png" alt="测试预览">'
            '</td></tr></table>',
            subtype="html",
        )
        message.make_mixed()
        message.attach(cloud_card)

        raw = message.as_bytes()
        parsed = BytesParser().parsebytes(raw)
        with patch.object(qq_mail_mcp, "_connect"), \
                patch.object(qq_mail_mcp, "_select_mailbox_scope"), \
                patch.object(qq_mail_mcp, "_fetch_message", return_value=(parsed, raw)):
            detail = qq_mail_mcp.read_mail("42", "netease_exmail", "sent")

        self.assertIn("第一段：请见 <附件>", detail["body"])
        self.assertIn("测试文件.pdf", detail["body"])
        html = detail["body_html"]
        self.assertIn("第一段：请见 &lt;附件&gt;\n第二段：谢谢", html)
        self.assertIn('class="stella-mail-file-icon"', html)
        self.assertIn('aria-label="下载云附件"', html)
        self.assertEqual(html.count('href="https://example.test/file"'), 2)
        self.assertIn('src="https://example.test/hxm/dashi/client/pc/icon/icon_pdf.png"', html)
        self.assertNotIn("mimg.127.net", html)

    def test_send_route_rejects_unreadable_and_excess_uploads_and_preserves_empty_files(self):
        with tempfile.TemporaryDirectory() as root, patch.object(qq_mail_mcp, "send_mail", return_value={"success": True}) as send:
            app = FastAPI()
            app.include_router(create_router(Path(root), frontend_dir=Path(root)).router)
            with TestClient(app) as client:
                file = ("attachments", ("empty.txt", b"", "text/plain"))
                response = client.post("/api/qq-mail/send", files=[file] * (qq_mail_mcp.MAX_ATTACHMENTS + 1))
                self.assertEqual(response.status_code, 400)
                with patch.object(UploadFile, "read", side_effect=OSError("test failure")):
                    response = client.post("/api/qq-mail/send", files=[file])
                self.assertEqual(response.status_code, 400)
                send.assert_not_called()

                response = client.post("/api/qq-mail/send", files=[file])
                self.assertEqual(response.status_code, 200)
                self.assertEqual(send.call_args.kwargs["attachments"], [{"filename": "empty.txt", "content": b""}])

    def test_send_route_streams_progress_and_terminal_error_with_gzip_middleware(self):
        from starlette.middleware.gzip import GZipMiddleware

        def fail_after_progress(*, report_progress, **kwargs):
            report_progress("cloud_upload", index=0, loaded=3, total=9)
            raise qq_mail_mcp.NeteaseCloudSessionError("请更新网页版会话")

        with tempfile.TemporaryDirectory() as root, patch.object(qq_mail_mcp, "send_mail", side_effect=fail_after_progress):
            app = FastAPI()
            app.add_middleware(GZipMiddleware, minimum_size=1)
            app.include_router(create_router(Path(root), frontend_dir=Path(root)).router)
            with TestClient(app) as client:
                response = client.post(
                    "/api/qq-mail/send", headers={"Accept": "application/x-ndjson"},
                    files=[("attachments", ("file.txt", b"test", "text/plain"))],
                )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("application/x-ndjson"))
        self.assertEqual(response.headers["content-encoding"], "identity")
        self.assertEqual([json.loads(line) for line in response.text.splitlines()], [
            {"phase": "cloud_upload", "index": 0, "loaded": 3, "total": 9},
            {"status": 502, "error": "请更新网页版会话", "code": "netease_session_required"},
        ])

    def test_oversized_pdf_is_split_into_deliverable_messages(self):
        pdf = BytesIO()
        writer = PdfWriter()
        for _ in range(5):
            writer.add_blank_page(width=72, height=72)
        writer.write(pdf)
        client = Mock()
        client.sendmail.return_value = {}
        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_credentials", return_value=("sender@example.com", "auth-code")))
            stack.enter_context(patch.object(qq_mail_mcp, "_login_address", return_value="sender@example.com"))
            stack.enter_context(patch.object(smtplib, "SMTP_SSL", return_value=client))
            stack.enter_context(patch.object(qq_mail_mcp, "_record_contacts"))
            stack.enter_context(patch.object(qq_mail_mcp, "_netease_web_cookie", return_value=""))
            stack.enter_context(patch.object(qq_mail_mcp, "MAX_SMTP_MESSAGE_BYTES", 1500))

            result = qq_mail_mcp.send_mail(
                "netease_exmail", "recipient@example.com", "分卷测试", "正文",
                attachments=[{"filename": "large.pdf", "content": pdf.getvalue()}],
            )
            self.assertTrue(result["split_into_parts"])
            self.assertTrue(result["cloud_attempted"])
            self.assertIn("网页版会话", result["cloud_fallback_reason"])
            self.assertGreater(result["submitted_messages"], 1)
            self.assertEqual(client.sendmail.call_count, result["submitted_messages"])
            self.assertTrue(all(len(call.args[2]) <= 1500 for call in client.sendmail.call_args_list))

            client.sendmail.reset_mock()
            client.sendmail.side_effect = [{}, smtplib.SMTPDataError(451, b"temporary failure")]
            with self.assertRaisesRegex(qq_mail_mcp.QQMailMCPError, "已确认提交前 1 封.*451 temporary failure"):
                qq_mail_mcp.send_mail(
                    "netease_exmail", "recipient@example.com", "分卷测试", "正文",
                    attachments=[{"filename": "large.pdf", "content": pdf.getvalue()}],
                )
            self.assertEqual(client.sendmail.call_count, 2)

    def test_inbox_summary_cache_keeps_legacy_per_account_path(self):
        self.assertEqual(qq_mail_mcp._summary_cache_path("qq_mail").name, "mail_summary_qq_mail.json")
        self.assertEqual(qq_mail_mcp._summary_cache_path("qq_mail", "sent").name, "mail_summary_qq_mail_sent.json")

    def test_mostly_english_requires_substantial_english_visible_text(self):
        self.assertTrue(qq_mail_mcp._mostly_english("This is an English email body with enough words to be classified as English."))
        self.assertTrue(qq_mail_mcp._mostly_english("Your authentication code 482913"))
        self.assertFalse(qq_mail_mcp._mostly_english("您好，this is a short English note，正文仍以中文为主。"))

    def test_issue_date_discards_appended_timestamp(self):
        self.assertEqual(qq_mail_mcp._clean_issue_time("2026-08-11 23:20:45"), "2026年08月11日")
        self.assertEqual(qq_mail_mcp._clean_issue_time("2026-03-0814:49:"), "2026年03月08日")
        self.assertEqual(qq_mail_mcp._clean_issue_time("2026年8月12日"), "2026年08月12日")

    def test_invoice_xml_parser_accepts_zip_wrapped_tax_xml(self):
        import zipfile

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "链接发票.xml"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(
                    "invoice.xml",
                    """<?xml version='1.0'?><EInvoice><EInvoiceData>
                    <SellerInformation><SellerName>测试销售方有限公司</SellerName></SellerInformation>
                    <TotalTax-includedAmount>335.00</TotalTax-includedAmount>
                    <IssueTime>20260912</IssueTime></EInvoiceData></EInvoice>""",
                )

            result = qq_mail_mcp.parse_invoice_metadata(path)

        self.assertEqual(result["issuer"], "测试销售方有限公司")
        self.assertEqual(result["amount"], "335.00")
        self.assertEqual(result["issue_time"], "2026年09月12日")
        self.assertTrue(result["parsed"])

    def test_pdf_parser_prefers_seller_and_tax_included_total(self):
        class FakeDocument:
            def __iter__(self):
                return iter([SimpleNamespace(get_text=lambda mode: """价税合计（大写）
（小写）
¥331.68
¥3.32
¥335.00
示例律师事务所（虚构）
东莞市大朗沃平早餐店
销方开户银行:工行广州挹翠支行
开票日期：2026年09月12日""")])

            def close(self):
                pass

        fake_fitz = SimpleNamespace(open=lambda path: FakeDocument())
        with tempfile.NamedTemporaryFile(suffix=".pdf") as file, patch.dict(sys.modules, {"fitz": fake_fitz}):
            result = qq_mail_mcp.parse_invoice_metadata(Path(file.name))

        self.assertEqual(result["issuer"], "东莞市大朗沃平早餐店")
        self.assertEqual(result["amount"], "335.00")
        self.assertEqual(result["issue_time"], "2026年09月12日")

    def test_invoice_hint_accepts_body_link_mail_without_attachment_name(self):
        self.assertTrue(qq_mail_mcp._is_invoice_mail_hint(
            "您收到一张电子发票", "billing@example.com", [],
        ))
        self.assertTrue(qq_mail_mcp._is_invoice_mail_hint(
            "通知", "invoice@info.nuonuo.com", [],
        ))

    def test_set_mail_read_updates_imap_seen_flag_and_summary_cache(self):
        client = Mock()
        client.select.return_value = ("OK", [b"1"])
        client.uid.return_value = ("OK", [b""])
        client._stella_account_scope = "anonymous-account"
        client.response.return_value = ("UIDVALIDITY", [b"100"])
        scope = qq_mail_mcp._select_mailbox_scope(client, "INBOX")
        cache = {"cache_scope": scope, "mails": {"42": {"uid": "42", "read": False}}}
        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_connect", return_value=client))
            stack.enter_context(patch.object(qq_mail_mcp, "_load_summary_cache", return_value=cache))
            save = stack.enter_context(patch.object(qq_mail_mcp, "_save_summary_cache"))
            result = qq_mail_mcp.set_mail_read("42", True, "qq_mail")

        self.assertTrue(result["read"])
        self.assertTrue(cache["mails"]["42"]["read"])
        client.uid.assert_called_once_with("store", "42", "+FLAGS.SILENT", r"(\Seen)")
        save.assert_called_once_with("qq_mail", cache, "inbox")

    def test_raw_utf8_headers_are_not_replaced_with_garbled_text(self):
        raw = (
            b"From: \xe7\xa4\xba\xe4\xb8\x8a\xe6\x9f\x90 <message@gzac.org>\r\n"
            b"Subject: \xe5\x85\xb3\xe4\xba\x8e\xe6\x82\xa8\xe5\x8a\x9e\xe7\x90\x86\xe7\x9a\x84\xe7\x94\xb3\xe8\xaf\xb7\r\n\r\nbody"
        )
        message = __import__("email").message_from_bytes(raw)

        self.assertEqual(qq_mail_mcp._message_header(message, raw, "From"), "示上某 <message@gzac.org>")
        self.assertEqual(qq_mail_mcp._message_header(message, raw, "Subject"), "关于您办理的申请")

    def test_extracts_invoice_download_link_from_html_body(self):
        message = EmailMessage()
        message.set_content("点击链接查看发票：https://nnfp.jss.com.cn/example-token")
        message.add_alternative(
            '<p>您的发票已开具</p><a href="https://nnfp.jss.com.cn/example-token">下载发票</a>'
            '<a href="https://example.com/unsubscribe">退订</a>'
            '<img src="https://nnfp.jss.com.cn/nnwzfblogo.png" />',
            subtype="html",
        )

        links = qq_mail_mcp._extract_invoice_links(message)

        self.assertEqual(links, ["https://nnfp.jss.com.cn/example-token"])

    def test_extracts_tax_platform_invoice_links_with_format_query(self):
        message = EmailMessage()
        message.add_alternative(
            '<a href="https://dppt.guangdong.chinatax.gov.cn:8443/kpfw/fpjfzz/v1/'
            'exportDzfpwjEwm?Wjgs=PDF&amp;Fphm=26442000010498484296&amp;Kprq=20260912" '
            'title="点击下载电子发票PDF文件">点击下载PDF</a>',
            subtype="html",
        )

        links = qq_mail_mcp._extract_invoice_links(message)

        self.assertEqual(len(links), 1)
        self.assertIn("Wjgs=PDF", links[0])
        self.assertIn("Fphm=26442000010498484296", links[0])

    def test_linked_file_extension_uses_tax_platform_format_query(self):
        url = "https://dppt.guangdong.chinatax.gov.cn:8443/exportDzfpwjEwm?Wjgs=OFD&Fphm=123"

        self.assertEqual(
            qq_mail_mcp._linked_file_extension(
                url, {"content-type": "application/octet-stream"}, b"PK\x03\x04test"
            ),
            ".ofd",
        )

    def test_download_invoice_link_forwards_timeout_budget(self):
        url = "https://example.com/invoice.pdf"
        with patch.object(
            qq_mail_mcp,
            "_safe_http_request",
            return_value=(url, {"content-type": "application/pdf"}, b"%PDF-test"),
        ) as request:
            result = qq_mail_mcp._download_invoice_link(
                url, [".pdf"], timeout=(1.0, 2.0), deadline=123.0
            )

        self.assertIsNotNone(result)
        self.assertTrue(result["filename"].endswith(".pdf"))
        request.assert_called_once_with(url, timeout=(1.0, 2.0), deadline=123.0)

    def test_tax_platform_8443_is_allowed_but_other_alt_ports_are_not(self):
        with patch.object(qq_mail_mcp.socket, "getaddrinfo", return_value=[(None, None, None, None, ("8.8.8.8", 0))]):
            qq_mail_mcp._validate_public_http_url(
                "https://dppt.guangdong.chinatax.gov.cn:8443/exportDzfpwjEwm?Wjgs=PDF"
            )
            with self.assertRaises(qq_mail_mcp.QQMailMCPError):
                qq_mail_mcp._validate_public_http_url("https://example.com:8443/invoice.pdf")

    def test_resolves_nuonuowang_page_to_real_pdf(self):
        page_url = (
            "https://nnfp.jss.com.cn/scan-invoice/printQrcode?"
            "paramList=tax!!!invoice!false&aliView=true&shortLinkSource=1"
        )
        api_payload = {
            "status": "0000",
            "data": {"invoiceSimpleVo": {
                "fphm": "12345678", "saleName": "测试销售方", "orderTotal": 88.5,
                "invoiceDate": "2026-08-12 10:00:00",
                "url": "https://inv.jss.com.cn/fp2/invoice.pdf",
            }},
        }
        responses = [
            (page_url, {"content-type": "text/html"}, b"<html></html>"),
            ("https://nnfp.jss.com.cn/sapi/scan2/getIvcDetailShow.do",
             {"content-type": "application/json"}, json.dumps(api_payload).encode()),
            ("https://inv.jss.com.cn/fp2/invoice.pdf",
             {"content-type": "application/pdf"}, b"%PDF-test"),
        ]
        with patch.object(qq_mail_mcp, "_safe_http_request", side_effect=responses):
            result = qq_mail_mcp._download_invoice_link(
                "https://nnfp.jss.com.cn/example-token", [".pdf"]
            )

        self.assertEqual(result["content"], b"%PDF-test")
        self.assertIn("12345678", result["filename"])
        self.assertEqual(result["meta_hint"]["amount"], "88.50")

    def test_list_mails_reuses_summary_cache_for_filtered_views(self):
        client = Mock()
        client.logout = Mock()
        client.list.return_value = ("OK", [b'(\\Inbox) "/" "INBOX"'])
        client.select.return_value = ("OK", [b"1"])
        client._stella_account_scope = "anonymous-account"
        client.response.return_value = ("UIDVALIDITY", [b"100"])
        scope = qq_mail_mcp._select_mailbox_scope(client, "INBOX")
        cached = {"cache_scope": scope, "mails": {"42": {
            "uid": "42", "date": "2026-08-20 10:00", "from": "sender@example.com",
            "subject": "电子发票", "attachments": ["发票.pdf"],
            "attachment_count": 1, "read": True,
        }}}
        forbidden = Mock(side_effect=AssertionError("cached filtered mail must not be downloaded"))
        with ExitStack() as stack:
            stack.enter_context(patch.object(qq_mail_mcp, "_connect", return_value=client))
            stack.enter_context(patch.object(qq_mail_mcp, "_uid_set", return_value=["42"]))
            stack.enter_context(patch.object(qq_mail_mcp, "_all_unread_uids", return_value={"42"}))
            stack.enter_context(patch.object(qq_mail_mcp, "_load_summary_cache", return_value=cached))
            stack.enter_context(patch.object(qq_mail_mcp, "_fetch_message", forbidden))
            stack.enter_context(patch.object(qq_mail_mcp, "_fetch_summaries", forbidden))
            rows = qq_mail_mcp.list_mails(
                limit=30, unread_only=True, keyword="发票", account="qq_mail"
            )

        self.assertEqual([row["uid"] for row in rows], ["42"])
        self.assertFalse(rows[0]["read"])
        forbidden.assert_not_called()
        client.logout.assert_called_once()

    def test_uid_set_between_uses_server_side_complete_date_range(self):
        client = Mock()
        client.select.return_value = ("OK", [b"10"])
        client.uid.return_value = ("OK", [b"10 11 12"])

        result = qq_mail_mcp._uid_set_between(
            client, dt.date(2026, 7, 1), dt.date(2026, 7, 31), limit=2000
        )

        self.assertEqual(result, ["12", "11", "10"])
        client.uid.assert_called_once_with(
            "search", None, "SINCE 01-Jul-2026 BEFORE 01-Aug-2026"
        )

    def test_scan_invoices_reuses_downloaded_file_and_metadata(self):
        client = Mock()
        client.logout = Mock()
        client.list.return_value = ("OK", [b'(\\Inbox) "/" "INBOX"'])
        summary = {
            "uid": "88", "date": "2026-08-12 09:00", "from": "billing@example.com",
            "subject": "电子发票", "attachments": ["电子发票.pdf"],
            "attachment_count": 1, "read": True,
        }
        scan_cache = {
            "version": qq_mail_mcp._SCAN_CACHE_VERSION,
            "by_uid": {"88": ["电子发票.pdf"]},
            "linked_uids": {"88": {"links": [], "files": [], "checked_at": dt.datetime.now().isoformat()}},
        }
        metadata = {
            "issuer": "测试公司", "amount": "100.00", "issue_time": "2026年08月12日",
            "parsed": True, "method": "pdf",
        }
        forbidden = Mock(side_effect=AssertionError("downloaded invoice must not be fetched again"))
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "invoices"
            folder.mkdir()
            target = folder / qq_mail_mcp._safe_filename("88", "电子发票.pdf")
            target.write_bytes(b"already downloaded")
            with ExitStack() as stack:
                stack.enter_context(patch.object(qq_mail_mcp, "_connect", return_value=client))
                stack.enter_context(patch.object(qq_mail_mcp, "_uid_set_between", return_value=["88"]))
                stack.enter_context(patch.object(qq_mail_mcp, "_collect_month_dir", return_value=folder))
                stack.enter_context(patch.object(qq_mail_mcp, "_load_summary_cache", return_value={"mails": {"88": summary}}))
                stack.enter_context(patch.object(qq_mail_mcp, "_load_scan_cache", return_value=scan_cache))
                stack.enter_context(patch.object(qq_mail_mcp, "_save_scan_cache"))
                stack.enter_context(patch.object(qq_mail_mcp, "_save_summary_cache"))
                stack.enter_context(patch.object(qq_mail_mcp, "_meta_for_file", return_value=metadata))
                stack.enter_context(patch.object(qq_mail_mcp, "_fetch_message", forbidden))
                result = qq_mail_mcp.scan_invoices(
                    "qq_mail", start_date="2026-08-01", end_date="2026-08-20"
                )

            self.assertEqual(result["total"], 1)
            self.assertEqual(result["invoices"][0]["path"], str(target))
        forbidden.assert_not_called()
        client.logout.assert_called_once()

    def test_scan_invoices_downloads_inline_tax_invoice_link(self):
        client = Mock()
        client.logout = Mock()
        client.list.return_value = ("OK", [b'(\\Inbox) "/" "INBOX"'])
        message = EmailMessage()
        message["Subject"] = "您收到一张发票"
        message["From"] = "billing@example.com"
        message.set_content("请点击下载发票")
        source_url = "https://dppt.guangdong.chinatax.gov.cn:8443/exportDzfpwjEwm?Wjgs=PDF&Fphm=123"
        metadata = {
            "issuer": "测试销售方", "amount": "335.00", "issue_time": "2026年09月12日",
            "parsed": True, "method": "pdf",
        }
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "invoices"
            folder.mkdir()
            with ExitStack() as stack:
                stack.enter_context(patch.object(qq_mail_mcp, "_connect", return_value=client))
                stack.enter_context(patch.object(qq_mail_mcp, "_uid_set_between", return_value=["5710", "5711"]))
                stack.enter_context(patch.object(qq_mail_mcp, "_collect_month_dir", return_value=folder))
                stack.enter_context(patch.object(qq_mail_mcp, "_load_summary_cache", return_value={"mails": {}}))
                stack.enter_context(patch.object(qq_mail_mcp, "_load_scan_cache", return_value={
                    "version": qq_mail_mcp._SCAN_CACHE_VERSION, "by_uid": {}, "linked_uids": {},
                }))
                stack.enter_context(patch.object(qq_mail_mcp, "_save_scan_cache"))
                stack.enter_context(patch.object(qq_mail_mcp, "_save_summary_cache"))
                stack.enter_context(patch.object(qq_mail_mcp, "_mail_attachment_names_map", return_value={"5710": [], "5711": []}))
                stack.enter_context(patch.object(qq_mail_mcp, "_mail_subjects_map", return_value={"5710": "您收到一张发票", "5711": "转发：您收到一张发票"}))
                stack.enter_context(patch.object(qq_mail_mcp, "_fetch_message", return_value=(message, b"")))
                stack.enter_context(patch.object(qq_mail_mcp, "_extract_invoice_links", return_value=[source_url]))
                download = stack.enter_context(patch.object(qq_mail_mcp, "_download_invoice_link", return_value={
                    "filename": "电子发票_123.pdf", "content": b"%PDF-test",
                    "source_url": source_url, "meta_hint": {},
                }))
                stack.enter_context(patch.object(qq_mail_mcp, "_meta_for_file", return_value=metadata))

                result = qq_mail_mcp.scan_invoices(
                    "qq_mail", start_date="2026-09-01", end_date="2026-09-13"
                )

            self.assertEqual(result["total"], 1)
            self.assertEqual(result["invoices"][0]["source_type"], "link")
            self.assertTrue(result["invoices"][0]["parsed"])
            self.assertTrue(result["invoices"][0]["filename"].endswith("_电子发票_123.pdf"))
            self.assertEqual(download.call_count, 1)
        client.logout.assert_called_once()


class QQMailDeleteTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(capabilities=("IMAP4REV1", "UIDPLUS"))
        self.client._stella_account_scope = "anonymous-account"
        self.client.select.return_value = ("OK", [b"2"])
        self.client.response.return_value = ("UIDVALIDITY", [b"103"])
        self.scope = qq_mail_mcp._select_mailbox_scope(self.client, "INBOX")
        connect = patch.object(qq_mail_mcp, "_connect", return_value=self.client)
        cache = patch.object(qq_mail_mcp, "_patch_summary_cache")
        self.connect = connect.start()
        self.cache = cache.start()
        self.addCleanup(connect.stop)
        self.addCleanup(cache.stop)

    def test_expunge_is_scoped_to_uid_even_with_unrelated_deleted_messages(self):
        self.client.capabilities = ("IMAP4REV1",)
        self.client.capability.return_value = ("OK", [b"IMAP4rev2"])
        self.client.uid.side_effect = [
            ("OK", [b"2 (UID 142 FLAGS (\\Deleted))", b"1 (FLAGS (\\Seen) UID 42)"]),
            ("OK", [None]),
            ("OK", [b"1"]),
        ]

        self.assertEqual(qq_mail_mcp.delete_mail("42", expected_scope=self.scope),
                         {"success": True, "uid": "42", "folder": "inbox"})

        self.assertEqual(self.client.uid.call_args_list, [
            call("fetch", "42", "(UID FLAGS)"),
            call("store", "42", "+FLAGS.SILENT", "(\\Deleted)"),
            call("expunge", "42"),
        ])
        self.client.expunge.assert_not_called()
        self.client.close.assert_not_called()
        self.cache.assert_called_once_with("qq_mail", "inbox", self.scope, {"42": None})

    def test_unsupported_provider_and_changed_generation_do_not_mutate_flags(self):
        self.client.capabilities = ("IMAP4REV1",)
        self.client.capability.return_value = ("OK", [b"IMAP4rev1"])
        with self.assertRaisesRegex(qq_mail_mcp.QQMailMCPError, "不支持安全的单封删除"):
            qq_mail_mcp.delete_mail("42", expected_scope=self.scope)
        self.client.response.return_value = ("UIDVALIDITY", [b"104"])
        with self.assertRaises(qq_mail_mcp.MailboxScopeChanged):
            qq_mail_mcp.delete_mail("42", expected_scope=self.scope)
        self.client.uid.assert_not_called()
        self.client.expunge.assert_not_called()
        self.client.close.assert_not_called()
        self.cache.assert_not_called()

    def test_expunge_rejection_undoes_only_the_flag_added_by_this_request(self):
        for already_deleted in (False, True):
            with self.subTest(already_deleted=already_deleted):
                self.client.uid.reset_mock()
                flags = b"\\Deleted" if already_deleted else b"\\Seen"
                replies = [("OK", [b"1 (UID 42 FLAGS (" + flags + b"))"])]
                calls = [call("fetch", "42", "(UID FLAGS)")]
                if not already_deleted:
                    replies.append(("OK", [None]))
                    calls.append(call("store", "42", "+FLAGS.SILENT", "(\\Deleted)"))
                replies.append(("NO", [b"UID EXPUNGE was rejected"]))
                calls.append(call("expunge", "42"))
                if not already_deleted:
                    replies.append(("OK", [None]))
                    calls.append(call("store", "42", "-FLAGS.SILENT", "(\\Deleted)"))
                self.client.uid.side_effect = replies
                with self.assertRaisesRegex(qq_mail_mcp.QQMailMCPError, "拒绝单封删除"):
                    qq_mail_mcp.delete_mail("42", expected_scope=self.scope)
                self.assertEqual(self.client.uid.call_args_list, calls)
        self.client.expunge.assert_not_called()
        self.client.close.assert_not_called()
        self.cache.assert_not_called()

    def test_repeating_delete_after_message_has_gone_is_safe(self):
        self.client.uid.return_value = ("OK", [None])
        self.assertTrue(qq_mail_mcp.delete_mail("42", expected_scope=self.scope)["success"])
        self.client.uid.assert_called_once_with("fetch", "42", "(UID FLAGS)")
        self.cache.assert_called_once_with("qq_mail", "inbox", self.scope, {"42": None})

    def test_invalid_uid_is_rejected_before_connecting(self):
        for value in ("0", "*", "1:3", "2,4", "4294967296"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(qq_mail_mcp.QQMailMCPError, "有效的单封邮件编号"):
                    qq_mail_mcp.delete_mail(value)
        self.connect.assert_not_called()


class MailAttachmentPreviewTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(qq_mail_mcp, "_BASE_DIR", self.root))
        self.login = stack.enter_context(patch.object(
            qq_mail_mcp, "_login_credentials", return_value=("preview@example.test", "mock-code"),
        ))
        self.imap = stack.enter_context(patch.object(qq_mail_mcp, "_connect")).return_value
        self.imap._stella_account_scope = qq_mail_mcp.configured_mailbox_account_scope("netease_exmail")
        self.imap.select.return_value = ("OK", [b"1"])
        self.imap.response.return_value = ("UIDVALIDITY", [b"100"])
        self.params = {"account": "netease_exmail", "cache_scope": qq_mail_mcp._select_mailbox_scope(self.imap, "INBOX")}
        self.route = "/api/qq-mail/mails/42/attachments/0/preview"
        app = FastAPI()
        app.include_router(create_router(self.root, frontend_dir=self.root).router)
        self.client = stack.enter_context(TestClient(app))

    def test_recent_detail_reuses_exact_part_after_readonly_uid_and_generation_check(self):
        message = EmailMessage()
        message.set_content("body")
        message.add_alternative("<p>body</p>", subtype="html")
        for payload in (b"first", b"second"):
            message.add_attachment(payload, maintype="text", subtype="plain", filename="同名.txt")
        self.imap.uid.side_effect = [
            ("OK", [(b"1 (UID 42 BODY[]", message.as_bytes())]),
            ("OK", [b"1 (UID 42)"]),
            ("OK", [b"1 (UID 420)"]),
        ]
        self.params.update(folder="sent", cache_scope=qq_mail_mcp._select_mailbox_scope(self.imap, "&XfJT0ZAB-"))
        detail = self.client.get("/api/qq-mail/mails/42", params=self.params).json()
        self.assertEqual([item["id"] for item in detail["attachments"]], ["4", "5"])
        route = "/api/qq-mail/mails/42/attachments/5/preview"
        response = self.client.get(route, params=self.params)
        self.assertEqual(response.text, "second")
        self.assertIn("no-store", response.headers["cache-control"])
        self.imap.select.assert_called_with("&XfJT0ZAB-", readonly=True)
        self.assertEqual(self.client.get(route, params=self.params).status_code, 502)
        self.imap.response.return_value = ("UIDVALIDITY", [b"101"])
        self.assertEqual(self.client.get(route, params=self.params).status_code, 409)
        self.assertEqual(self.imap.uid.call_args_list, [
            call("fetch", "42", "(BODY.PEEK[])"), call("fetch", "42", "(UID)"), call("fetch", "42", "(UID)"),
        ])

    def test_named_root_pdf_pages_reuse_scoped_preview_without_saving_or_marking_read(self):
        writer, pdf = PdfWriter(), BytesIO()
        for _ in range(2):
            writer.add_blank_page(width=72, height=72)
        writer.write(pdf)
        message = EmailMessage()
        message.set_content(pdf.getvalue(), maintype="application", subtype="pdf", filename="材料.pdf")
        self.imap.uid.return_value = ("OK", [(b"1 (UID 42 BODY[]", message.as_bytes())])
        first = self.client.get(self.route, params=self.params)
        self.assertEqual(first.headers["x-preview-pages"], "2")
        params = dict(self.params, preview_id=first.headers["x-preview-id"], page=2)
        second = self.client.get(self.route, params=params)
        self.assertTrue(second.content.startswith(b"\x89PNG"))
        self.assertEqual(self.client.get(self.route.replace("/0/", "/1/"), params=params).status_code, 410)
        self.assertEqual(self.client.get(self.route, params=dict(params, folder="sent")).status_code, 410)
        self.login.return_value = ("other@example.test", "mock-code")
        self.assertEqual(self.client.get(self.route, params=params).status_code, 410)
        self.imap.uid.assert_called_once_with("fetch", "42", "(BODY.PEEK[])")
        self.imap.select.assert_called_with("INBOX", readonly=True)
        self.assertFalse((self.root / "uploads").exists())

    def test_requires_single_uid_scope_and_named_part(self):
        self.assertEqual(self.client.get(self.route).status_code, 422)
        for route in (self.route.replace("/42/", "/1:3/"), self.route.replace("/0/", "/-1/")):
            self.assertEqual(self.client.get(route, params=self.params).status_code, 400)
        self.assertEqual(self.client.get(self.route, params=dict(self.params, folder="sent")).status_code, 409)
        self.imap.uid.assert_not_called()
        self.imap.uid.return_value = ("OK", [(b"1 (UID 42 BODY[]", b"Subject: test\r\n\r\nmail body")])
        self.assertEqual(self.client.get(self.route, params=self.params).status_code, 404)

    def test_download_original_saves_only_selected_text_attachment(self):
        message = EmailMessage()
        message.set_content("body")
        for data in (b"first", b"second"):
            message.add_attachment(data, maintype="text", subtype="plain", filename="摘录.txt")
        self.imap.uid.return_value = ("OK", [(b"1 (UID 42 BODY[]", message.as_bytes())])
        result = qq_mail_mcp.collect_attachments(
            "42", account="netease_exmail", expected_scope=self.params["cache_scope"],
            attachment_ids=["3"], destination_dir=self.root,
        )
        self.assertEqual([Path(item["path"]).read_bytes() for item in result["saved"]], [b"second"])


if __name__ == "__main__":
    unittest.main()

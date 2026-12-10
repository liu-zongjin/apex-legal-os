"""Anonymous browser regression for retained mailbox sessions and attachment isolation."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

FRONTEND = Path(__file__).resolve().parents[1] / 'frontend'
old_request = threading.Event()
release_old = threading.Event()
hold_old = False
sent = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        account = query.get('account', ['qq_mail'])[0]
        folder = query.get('folder', ['inbox'])[0]
        scope = 'folder-' + account + '-' + folder
        if parsed.path == '/qq-mail':
            data = (FRONTEND / 'qq-mail.html').read_bytes()
            content_type = 'text/html'
        elif parsed.path.startswith('/static/'):
            path = FRONTEND / Path(parsed.path).name
            if not path.exists():
                self.send_error(404)
                return
            data = path.read_bytes()
            content_type = 'text/javascript' if path.suffix == '.js' else 'text/css'
        else:
            if parsed.path == '/api/qq-mail/mails':
                if account == 'netease_exmail' and hold_old:
                    old_request.set()
                    release_old.wait(10)
                body = {'mails': [{'uid': '42', 'date': '2026-12-01', 'from': 'sender@example.test', 'subject': account + ' ' + folder, 'read': True}],
                        'account_scope': 'account-' + account, 'cache_scope': scope}
            elif parsed.path == '/api/qq-mail/mails/42':
                body = {'uid': '42', 'date': '2026-12-01', 'from': 'sender@example.test', 'subject': account + ' ' + folder + ' detail',
                        'body': account + ' ' + folder + ' body', 'body_render_version': 2, 'body_complete': True, 'attachments': [],
                        'account_scope': 'account-' + account, 'cache_scope': scope}
            elif parsed.path == '/api/qq-mail/status':
                body = {'ok': True, 'total': 1, 'latency_ms': 1, 'account_scope': 'account-' + account}
            elif parsed.path == '/api/qq-mail/team-labels':
                body = {'members': [], 'assignments': {}}
            elif parsed.path == '/api/mcp-servers':
                body = {'servers': [{'id': 'qq_mail', 'usable': False}, {'id': 'netease_exmail', 'usable': True}, {'id': 'qq_exmail', 'usable': False}]}
            else:
                body = {}
            data = json.dumps(body).encode()
            content_type = 'application/json'
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        sent.append(self.rfile.read(int(self.headers['Content-Length'])))
        data = b'{"success":true}'
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(data)


def main():
    global hold_old
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d/qq-mail' % server.server_port
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH'))
            context = browser.new_context(viewport={'width': 1440, 'height': 900})
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(url)
            root = page.main_frame
            root.locator('.mail-item').filter(has_text='netease_exmail inbox').wait_for()

            def switch(frame, account):
                frame.locator('#mailbox-switch-trigger').hover()
                frame.locator('[data-mail-account="%s"]' % account).click()
                if account == 'netease_exmail':
                    page.wait_for_function("!document.querySelector('iframe.mail-session-frame:not([hidden])')")
                    return root
                loc = page.locator('iframe.mail-session-frame[data-mail-session="%s"]' % account)
                loc.wait_for(state='visible')
                return loc.element_handle().content_frame()

            root.locator('[data-folder="sent"]').click()
            root.locator('.mail-item').filter(has_text='netease_exmail sent').wait_for()
            root.locator('.mail-open').first.click()
            root.locator('#detail-subject').filter(has_text='netease_exmail sent detail').wait_for()
            hold_old = True
            root.locator('#refresh-btn').click()
            assert old_request.wait(5), 'old mailbox request was not held'
            qq = switch(root, 'qq_mail')
            qq.locator('.mail-item').filter(has_text='qq_mail inbox').wait_for()
            release_old.set()
            qq.locator('#mailbox-switch-trigger').hover()
            qq.locator('[data-mail-default="qq_mail"]').click()
            root = switch(qq, 'netease_exmail')
            root.locator('#mailbox-switch-trigger').hover()
            root.locator('[data-mail-account="qq_mail"] .mailbox-switch-meta').filter(has_text='默认邮箱').wait_for()
            qq = switch(root, 'qq_mail')
            qq.locator('#compose-btn').click()
            qq.locator('#compose-to').fill('recipient@example.test')
            qq.locator('#compose-subject').fill('未发送的主题')
            qq.locator('#compose-body').fill('未发送的正文')
            qq.locator('#compose-file-input').set_input_files({'name': '匿名附件.txt', 'mimeType': 'text/plain', 'buffer': b'attachment-content-42'})
            qq.locator('#compose-attach-list').get_by_text('匿名附件.txt').wait_for()
            if os.environ.get('MAIL_SCREENSHOT'):
                qq.locator('#mailbox-switch-trigger').hover()
                page.screenshot(path=os.environ['MAIL_SCREENSHOT'])
            root = switch(qq, 'netease_exmail')
            assert root.locator('[data-folder="sent"]').get_attribute('aria-pressed') == 'true'
            assert root.locator('#detail-subject').inner_text() == 'netease_exmail sent detail'
            assert 'qq_mail' not in root.locator('#mail-list').inner_text()
            qq.wait_for_function('!window.ApexLifecycle.active')
            qq = switch(root, 'qq_mail')
            assert qq.locator('#compose-overlay').is_visible()
            assert qq.locator('#compose-to').input_value() == 'recipient@example.test'
            assert qq.locator('#compose-subject').input_value() == '未发送的主题'
            assert qq.locator('#compose-body').inner_text() == '未发送的正文'
            assert qq.locator('#compose-attach-list').get_by_text('匿名附件.txt').is_visible()
            enterprise = switch(qq, 'qq_exmail')
            enterprise.locator('.mail-item').filter(has_text='qq_exmail inbox').wait_for()
            assert 'qq_mail' not in enterprise.locator('#mail-list').inner_text()
            qq = switch(enterprise, 'qq_mail')
            assert qq.locator('#compose-overlay').is_visible()
            assert qq.locator('#compose-attach-list').get_by_text('匿名附件.txt').is_visible()
            root.wait_for_function('!window.ApexLifecycle.active')
            root.evaluate("window.postMessage({type:'apex:page-visibility',version:1,active:false}, location.origin)")
            qq.wait_for_function('!window.ApexLifecycle.active')
            root.evaluate("window.postMessage({type:'apex:page-visibility',version:1,active:true}, location.origin)")
            qq.wait_for_function('window.ApexLifecycle.active')
            assert root.evaluate('window.ApexLifecycle.active') is False
            qq.locator('#compose-send').click()
            qq.locator('#compose-overlay').wait_for(state='hidden')
            assert sent and b'attachment-content-42' in sent[-1] and b'qq_mail' in sent[-1], 'restored attachment must be sent using its own account'
            fresh = page.context.new_page()
            fresh.goto(url)
            fresh.locator('.mail-item').filter(has_text='qq_mail inbox').wait_for()
            fresh.goto(url + '?account=netease_exmail')
            fresh.locator('.mail-item').filter(has_text='netease_exmail inbox').wait_for()
            fresh.locator('#mailbox-switch-trigger').hover()
            assert fresh.locator('[data-mail-account]').count() == 2
            assert fresh.locator('[data-mail-account="netease_exmail"]').count() == 0
            fresh.locator('.mailbox-auto').click()
            fresh.goto(url)
            fresh.locator('.mail-item').filter(has_text='netease_exmail inbox').wait_for()
            fresh.close()
            assert not errors, errors
            browser.close()
        print('Mailbox sessions retain folder, detail, compose and attachment while keeping accounts isolated')
    finally:
        release_old.set()
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    main()

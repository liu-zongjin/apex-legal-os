"""Synthetic iPhone triggers and Files, real loopback SSH, SQLite and desktop inbox."""
import asyncio
from contextlib import closing, contextmanager
import ipaddress
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi import FastAPI
import httpx

from backend import judicial_inbox, phone_apple, phone_sms, phone_sync
from tests import test_phone_sync
from tests.test_apple_notices import ShortcutsFixture


INBOX = '/api/case-manager/judicial-messages'
LOOPBACK = '127.0.0.1'
# The unmodified shortcut requires a private LAN address in the QR and LINK.
# It is only a string inside the workflow. Both socket ends use loopback.
DISPLAY_HOST = '192.168.23.8'
NOTICES = (
    ('12368', '【模拟人民法院】开庭通知。请核对传票，测试一。'),
    ('10086', '【模拟法院】开庭通知'),
    ('10690000000001', '【模拟仲裁委员会】受理通知。'),
    ('13800000000', '破产管理人将召开债权人会议。'),
    ('+8613800000000', '（2026）粤01民初123号开庭通知。'),
)


@unittest.skipUnless(os.environ.get('STELLA_RUN_PHONE_TLS_TESTS') == '1', 'isolated local sockets')
class AppleDeliveryTests(unittest.IsolatedAsyncioTestCase):
    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.root / 'inbox.sqlite')) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    async def asyncSetUp(self):
        import asyncssh

        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with self.db() as db:
            db.execute('CREATE TABLE case_manager_cases (id INTEGER PRIMARY KEY, title TEXT)')
        judicial_inbox._ensure_schema(self.db)
        app = FastAPI()
        judicial_inbox.register_inbox_routes(app, self.db)
        app.state.save_phone_sms = lambda *args: phone_sms.save(self.db, *args)
        self.manager = phone_sync.install_phone_sync(app, self.root, 19865)
        self.manager.folder.mkdir(mode=0o700)
        self.manager.ip = DISPLAY_HOST
        self.manager.networks = {DISPLAY_HOST: ipaddress.ip_network('127.0.0.0/8')}
        self.manager.enabled = True
        self.enterContext(patch.object(phone_sync.PhoneSync, 'running', property(lambda m: m.enabled)))
        create_server = asyncssh.create_server

        def local_server(factory, address, port, **options):
            self.assertEqual(address, DISPLAY_HOST)
            return create_server(factory, LOOPBACK, 0, **options)

        self.enterContext(patch.object(asyncssh, 'create_server', local_server))
        self.addCleanup(self.manager.apple.stop)
        self.desktop = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=(LOOPBACK, 54321)),
            base_url=test_phone_sync.DESKTOP, headers={'X-Stella-Desktop': '1'}))
        invite = self.manager.sms.invite = await self.manager.apple.invite(DISPLAY_HOST)
        code = test_phone_sync.PhoneSyncTests.read_iphone_code(self, invite['qr'], 'S27|')
        self.host_key = phone_apple.host_key(self.manager.folder).convert_to_public()
        self.assertEqual(invite['fingerprint'], self.host_key.get_fingerprint('sha256'))
        self.phone = ShortcutsFixture(self.send, code)
        self.port = self.manager.apple.listener.get_port()
        self.lost_receipt = None
        self.lose_next_receipt = False
        self.replies = []
        self.offline_attempts = 0
        await self.phone.run(source='STELLA-OPEN-SCANNER')
        self.assertEqual(self.phone.scans, 1)
        self.assertEqual(len(self.manager.sms.devices), 1)
        device, = self.manager.sms.status()['devices']
        self.assertTrue(device['test'])
        self.assertFalse(device['received'])

    async def send(self, password, packet):
        import asyncssh

        try:
            async with asyncssh.connect(LOOPBACK, self.port, username='stella', password=password,
                                        client_keys=None, config=None, agent_path=None, encoding=None,
                                        known_hosts=([self.host_key], [], []), connect_timeout=4,
                                        login_timeout=4) as connection:
                result = await connection.run(phone_apple.COMMAND, input=packet.encode(),
                                              check=True, timeout=4)
        except ConnectionRefusedError:
            self.assertIsNone(self.manager.apple.listener)
            self.offline_attempts += 1
            return None
        reply = result.stdout.decode()
        if reply.startswith('SAVED|'):
            self.replies.append(reply)
            if self.lose_next_receipt:
                # Discard only the commit acknowledgement, never the preceding CHECK.
                self.lose_next_receipt = False
                self.lost_receipt = reply
                return None
        return reply

    def pending(self):
        return {name for name in self.phone.files if '/Pending/' in name}

    async def inbox(self, **params):
        response = await self.desktop.get(INBOX, params=params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    async def test_direct_inbox_receipts_distinguish_retry_from_replay_and_check(self):
        def status():
            return self.manager.sms.status()['devices'][0]

        await self.phone.run()
        self.assertTrue(status()['notice_ready'])
        self.assertFalse(status()['delivered_at'] or status()['retried_at'])
        self.lose_next_receipt = True
        self.assertEqual((await self.inbox())['total'], 0)
        await self.phone.run(dict(Sender=NOTICES[2][0], Content=NOTICES[2][1]))
        first = status()['delivered_at']
        self.assertTrue(first)
        self.assertEqual(len(self.pending()), 1)
        self.assertEqual((await self.inbox())['total'], 1)
        await self.phone.run()
        self.assertFalse(self.pending() or status()['retried_at'])
        self.assertEqual(self.replies[0], self.replies[1])
        self.phone.offline = True
        await self.phone.run(dict(Sender=NOTICES[3][0], Content=NOTICES[3][1]))
        self.assertEqual((await self.inbox())['total'], 1)
        self.phone.offline = False
        await self.phone.run()
        self.assertEqual((await self.inbox())['total'], 2)
        rows = (await self.inbox())['items']
        self.assertEqual([r['service'] for r in rows], ['manual-iphone-shortcut-retry', 'manual-iphone-shortcut'])
        # Even with a candidate match, a phone delivery must stay on
        # the existing manual-review path without evaluating auto writes.
        from backend.judicial_message_outputs import JudicialMessageOutputs
        outputs = JudicialMessageOutputs(self.db, {})
        with patch.object(outputs, 'strict_auto_allowed', side_effect=AssertionError('automatic case write')):
            for row in rows:
                self.assertFalse(outputs.promote_suggested_message(dict(
                    row, category='开庭/听证', suggested_case_id=1, decision_mode='')))
        self.assertTrue(status()['retried_at'])
        self.assertEqual(status()['delivered_at'], first)
        self.assertNotIn(NOTICES[3][1], str(status()))
        self.assertFalse(self.pending())
        self.assertEqual(self.phone.scans, 1)

    async def test_unbound_reinstall_and_new_delivery_do_not_move_old_messages(self):
        listener = self.manager.apple.listener
        device, = self.manager.sms.devices
        self.manager.sms.revoke(device)
        await self.manager.apple.reconcile()
        await listener.wait_closed()
        self.assertIsNone(self.manager.apple.listener)
        # A deleted/reinstalled shortcut still sees the profile in On My iPhone.
        original = self.phone
        await original.run({'Sender': NOTICES[0][0], 'Content': NOTICES[0][1]})
        old_queue = {p: original.files[p] for p in self.pending()}
        self.assertEqual(len(old_queue), 1)
        attempts = self.offline_attempts
        kept = []
        for _ in range(6):
            invite = self.manager.sms.invite = await self.manager.apple.invite(DISPLAY_HOST)
            self.port = self.manager.apple.listener.get_port()
            code = test_phone_sync.PhoneSyncTests.read_iphone_code(self, invite['qr'], 'S27|')
            phone = self.phone = ShortcutsFixture(self.send, code)
            phone.files, phone.directories = original.files, original.directories
            await phone.run(source='STELLA-OPEN-SCANNER')
            self.assertEqual((phone.scans, phone.calls), (1, ['PAIR','CHECK-CONTENT-3']))
            self.assertEqual(self.offline_attempts, attempts)
            self.assertNotIn(device, self.manager.sms.devices)
            fresh, = self.manager.sms.status()['devices']
            self.assertEqual(fresh['confirmed'], invite['attempt'])
            self.assertTrue(fresh['test'])
            if len(kept) == 5:
                break
            kept.append(phone)
            device = fresh['id']
            self.manager.sms.revoke(device)
            await self.manager.apple.reconcile()
        self.assertEqual((await self.inbox())['total'], 0)
        await phone.run({'Sender': NOTICES[2][0], 'Content': NOTICES[2][1]})
        row, = (await self.inbox())['items']
        self.assertEqual((row['sender'], row['raw_body']), NOTICES[2])
        self.assertEqual({p: phone.files[p] for p in self.pending()}, old_queue)

    async def test_offline_retry_survives_lost_ack_and_service_restart(self):
        offline = [(sender, body + '（离线测试）') for sender, body in NOTICES]
        expected = [*NOTICES, *offline]
        self.assertEqual((await self.inbox())['total'], 0)
        revision = f'{self.manager.epoch}:{self.manager.sequence}'
        for sender, body in NOTICES:
            await self.phone.run({'Sender': sender, 'Content': body})
            self.assertFalse(self.pending(), sender)
        self.assertTrue(self.manager.sms.status()['devices'][0]['received'])
        changes = await self.desktop.get(phone_sync.PREFIX + 'changes',
                                         params={'since': revision, 'immediate': 1})
        self.assertEqual(changes.json()['areas'], ['judicial'])
        for _, body in NOTICES:
            self.assertNotIn(body, changes.text)
        rows = (await self.inbox())['items']
        self.assertCountEqual([(row['sender'], row['raw_body']) for row in rows], NOTICES)
        row, = (await self.inbox(q='核对传票'))['items']
        self.assertEqual(row['raw_body'], NOTICES[0][1])
        self.assertEqual(row['received_at'], '')
        self.assertEqual(row['workflow_status'], 'pending')
        self.assertIsNone(row['matched_case_id'])

        listener = self.manager.apple.listener
        self.manager.apple.stop()
        await listener.wait_closed()
        for sender, body in offline:
            await self.phone.run({'Sender': sender, 'Content': body})
        self.assertGreaterEqual(self.offline_attempts, len(offline))
        queued = self.pending()
        self.assertEqual(len(queued), len(offline))
        self.assertEqual((await self.inbox())['total'], len(NOTICES))

        await self.manager.apple.reconcile()
        self.port = self.manager.apple.listener.get_port()
        self.lose_next_receipt = True
        await self.phone.run()
        self.assertIsNotNone(self.lost_receipt)
        self.assertEqual(self.pending(), queued)
        self.assertEqual((await self.inbox())['total'], len(NOTICES) + 1)

        # Re-read all grants from disk and re-open the pinned host key.
        self.manager.apple.stop()
        self.manager.sms.devices.clear()
        with patch.object(self.manager, 'follow_network'), patch.object(self.manager, 'start_watching'):
            await self.manager.restore()
        await self.manager.apple.reconcile()
        self.port = self.manager.apple.listener.get_port()
        await self.phone.run()
        self.assertEqual(self.replies.count(self.lost_receipt), 2)
        self.assertFalse(self.pending())
        await self.phone.run()
        self.assertEqual(self.phone.scans, 1)
        self.assertEqual((await self.inbox())['total'], len(expected))
        pending = await self.inbox(new_only=1, status='pending')
        self.assertCountEqual([(row['sender'], row['raw_body']) for row in pending['items']], expected)
        with self.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM phone_sms_receipts').fetchone()[0], len(expected))

    async def test_unrelated_and_code_messages_never_enter_the_outbox(self):
        before = dict(self.phone.files)
        calls = list(self.phone.calls)
        for sender, _ in NOTICES:
            for body in (
                '【模拟法院】登录验\u200b证 码 000000，案件查询',
                '【模拟法院】案件查询 Ｏ T Ｐ 000000',
                '【模拟法院】案件查询 Ｖerification Ｃode 000000',
                '【模拟仲裁委员会】受理通知，请勿转发',
                '今天下午取快递', '取件码12368', '您的案件进度',
                '下午在法院门口等我', '快递编号12368已送达，请取件', '外卖订单尾号12368已送达',
            ):
                with self.subTest(sender=sender, body=body):
                    await self.phone.run({'Sender': sender, 'Content': body})
                    self.assertEqual(self.phone.calls, calls)
                    self.assertEqual(self.phone.files, before)
        self.assertEqual((await self.inbox())['total'], 0)
        self.assertFalse(self.manager.sms.status()['devices'][0]['received'])

    @unittest.skipUnless(os.environ.get('STELLA_RUN_BROWSER_TESTS') == '1', 'isolated bundled Chromium')
    async def test_open_desktop_lives_through_offline_delivery_without_a_reload(self):
        """Exercise real refresh + list APIs. All other browser requests stay inside this fixture."""
        from playwright.async_api import async_playwright, expect

        frontend = Path(__file__).resolve().parents[1] / 'frontend'
        watching = asyncio.Event()
        failures = []
        documents = []

        async def serve(route):
            req = route.request
            url = urlsplit(req.url)
            if url.netloc != 'localhost:9876':
                return await route.abort()
            if url.path in (INBOX, phone_sync.PREFIX + 'changes'):
                self.assertEqual(req.method, 'GET')
                if url.path.endswith('/changes') and 'since=' in url.query:
                    watching.set()
                res = await self.desktop.get(url.path + '?' + url.query)
                self.assertEqual(res.status_code, 200)
                return await route.fulfill(json=res.json())
            if url.path == '/api/platform-capabilities':
                return await route.fulfill(json=dict(platform='windows', judicial_message_input='manual'))
            if url.path.startswith('/api/'):
                return await route.fulfill(json=dict(items=[], total=0, authenticated=True, server_reachable=True))
            if url.path == '/case-manager':
                documents.append(url.path)
                return await route.fulfill(path=frontend / 'case-manager.html')
            if url.path.startswith('/static/'):
                file = (frontend / url.path.removeprefix('/static/')).resolve()
                if file.is_relative_to(frontend) and file.is_file():
                    return await route.fulfill(path=file)
            return await route.fulfill(status=404, body='')

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page(locale='zh-CN', service_workers='block', reduced_motion='reduce')
                page.set_default_timeout(7000)
                page.on('pageerror', lambda error: failures.append(str(error)))
                await page.route('**/*', serve)
                await page.goto('http://localhost:9876/case-manager?tab=judicialMessages')
                await page.get_by_role('button', name='连接手机收司法短信', exact=True).wait_for()
                await page.add_script_tag(path=frontend / 'phone-sync-refresh.js')
                await asyncio.wait_for(watching.wait(), 5)
                cards = page.locator('.jm-card.is-new')
                online = dict(Sender='10690000000001', Content='【模拟法院】在线开庭通知')
                await self.phone.run(online)
                online_card = cards.filter(has_text=online['Content'])
                await expect(online_card).to_have_count(1)
                await expect(online_card.locator('.jm-card-head strong')).to_have_text(online['Sender'])
                await expect(online_card.locator('.jm-card-head .tag')).to_have_text('iPhone 直送')
                await expect(online_card.locator('.jm-card-meta')).to_contain_text('原时间未知')
                listener = self.manager.apple.listener
                self.manager.apple.stop()
                await listener.wait_closed()
                later = dict(Sender='+8613800000000', Content='【模拟法院】断网时收到的送达通知')
                await self.phone.run(later)
                self.assertEqual(len(self.pending()), 1)
                await expect(cards).to_have_count(1)
                await self.manager.apple.reconcile()
                self.port = self.manager.apple.listener.get_port()
                self.lose_next_receipt = True
                await self.phone.run()
                later_card = cards.filter(has_text=later['Content'])
                await expect(later_card).to_have_count(1)
                await expect(later_card.locator('.jm-card-head strong')).to_have_text(later['Sender'])
                await expect(later_card.locator('.jm-card-head .tag')).to_have_text('iPhone 补发')
                self.assertTrue(self.pending())
                await self.phone.run()
                self.assertFalse(self.pending())
                await expect(cards).to_have_count(2)
                self.assertEqual((await self.inbox())['total'], 2)
                self.assertEqual(documents, ['/case-manager'])
                self.assertFalse(failures)
            finally:
                self.manager.signal()
                await browser.close()

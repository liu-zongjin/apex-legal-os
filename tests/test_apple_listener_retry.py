"""Use the existing phone network tick, a virtual clock and disposable listeners."""
import errno
import ipaddress
import os
import socket
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from backend import phone_apple, phone_sync


class AppleListenerRetryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        m = self.manager = phone_sync.PhoneSync(SimpleNamespace(), root, 19865)
        m.folder.mkdir(mode=0o700)
        m.ip = '127.0.0.1'
        m.networks = m.interfaces = {m.ip: ipaddress.ip_network('127.0.0.0/8')}
        m.enabled = True
        m.server = SimpleNamespace(started=True, should_exit=False)
        m.task = SimpleNamespace(done=lambda: False)
        self.enterContext(patch.object(phone_sync, 'lan_addresses', return_value=m.networks))
        self.addCleanup(m.apple.stop)
        self.now = 1000
        clock = SimpleNamespace(time=lambda: 2_000_000_000 + self.now, monotonic=lambda: self.now)
        self.enterContext(patch.object(phone_apple, 'time', clock))
        m.sms.devices['example'] = dict(id='example', apple_digest='fixture', created_at=clock.time(),
                                        attempt='paired', confirmed='paired', test=clock.time())

    def listener(self, *results):
        self.enterContext(patch.object(phone_apple, 'host_key', return_value=Mock()))
        return self.enterContext(patch('asyncssh.create_server', new_callable=AsyncMock, side_effect=results))

    async def test_same_interface_recovers_with_bounded_backoff_without_repairing(self):
        m = self.manager
        original = m.sms.devices['example'].copy()
        listener = Mock()
        # POSIX errno and Winsock codes, with no fresh network or pairing event.
        start = self.listener(*(OSError(n, 'busy') for n in (
            errno.EADDRINUSE, errno.EADDRNOTAVAIL, 10048, 10049, errno.EADDRINUSE,
            errno.EADDRINUSE, errno.EADDRINUSE)), listener)
        await m.follow_network()
        for count, wait in enumerate((3, 6, 12, 24, 48, 60, 60), 1):
            self.now += wait - 1
            await m.follow_network()
            self.assertTrue(m.apple.failed)
            self.assertEqual(start.await_count, count)
            self.now += 1
            await m.follow_network()
        self.assertIs(m.apple.listener, listener)
        self.assertFalse(m.apple.failed)
        self.assertTrue(m.running)
        self.assertEqual(m.sms.devices, {'example': original})
        self.assertIsNone(m.sms.invite)
        self.assertIsNone(m.pairing)
        await m.follow_network()
        self.assertEqual(start.await_count, 8)
        m.sms.devices.clear()
        await m.follow_network()
        listener.close.assert_called_once()

    async def test_manual_retry_can_preempt_wait_but_permanent_errors_do_not_loop(self):
        m = self.manager
        start = self.listener(OSError(errno.EADDRINUSE, 'busy'), PermissionError(errno.EACCES, 'denied'),
                              RuntimeError('missing dependency'), ValueError('configuration'), OSError('unknown'))
        await m.follow_network()
        for count in range(2, 6):
            m.apple.failed = False  # Existing desktop sms-apple-retry action.
            await m.apple.reconcile()
            self.assertTrue(m.apple.failed)
            self.now += 600
            await m.follow_network()
            self.assertEqual(start.await_count, count)
            self.assertTrue(m.running)

    async def test_retry_keeps_original_invite_only_for_its_address_and_lifetime(self):
        m = self.manager
        m.sms.devices.clear()
        deadline = phone_apple.time.time() + 120
        ticket = m.sms.invite = dict(apple=True, address=m.ip, expires_at=deadline, attempt='original')
        listener = Mock()
        start = self.listener(OSError(errno.EADDRINUSE, 'busy'), listener)
        await m.follow_network()
        self.assertFalse(m.apple.fingerprint)
        self.now += 3
        await m.follow_network()
        self.assertIs(m.apple.listener, listener)
        self.assertIs(m.sms.invite, ticket)
        self.assertEqual(ticket['expires_at'], deadline)
        self.assertFalse(m.sms.devices)
        self.now += 117
        await m.follow_network()
        listener.close.assert_called_once()
        self.assertIsNone(m.apple.listener)
        m.sms.invite = dict(ticket, address='127.0.0.2', expires_at=deadline + 1)
        await m.follow_network()
        self.assertEqual(start.await_count, 2)

    async def test_retry_rechecks_grants_pause_expiry_and_invitation(self):
        m = self.manager
        device = m.sms.devices.pop('example')
        m.grant_days = 90
        for reason in ('revoked', 'paused', 'offline', 'expired', 'ticket-expired', 'ticket-cancelled'):
            with self.subTest(reason=reason):
                m.enabled = True
                m.server.should_exit = False
                m.sms.devices.clear()
                m.sms.invite = None
                if reason.startswith('ticket-'):
                    m.sms.invite = dict(apple=True, address=m.ip, expires_at=phone_apple.time.time()+3)
                else:
                    m.sms.devices['example'] = device.copy()
                with patch('asyncssh.create_server', new_callable=AsyncMock,
                           side_effect=OSError(errno.EADDRINUSE, 'busy')) as start:
                    await m.apple.reconcile()
                    self.assertTrue(m.apple.failed)
                    self.now += 3
                    if reason == 'revoked':
                        m.sms.devices.clear()
                    elif reason == 'paused':
                        m.enabled = False
                    elif reason == 'offline':
                        m.server.should_exit = True
                    elif reason == 'expired':
                        m.sms.devices['example']['created_at'] -= 90*86400
                    elif reason == 'ticket-cancelled':
                        m.sms.invite = None
                    await m.apple.reconcile()
                    self.assertFalse(m.apple.failed)
                    self.assertIsNone(m.apple.listener)
                    start.assert_awaited_once()

    @unittest.skipUnless(os.environ.get('STELLA_RUN_PHONE_TLS_TESTS') == '1', 'isolated loopback test')
    async def test_temporary_loopback_port_conflict_recovers_with_same_grant(self):
        m = self.manager
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
            occupied.bind((m.ip, 0))
            occupied.listen()
            port = occupied.getsockname()[1]
            self.enterContext(patch.object(phone_apple, 'PORT', port))
            await m.follow_network()
            self.assertTrue(m.apple.failed)
            self.assertIsNone(m.apple.listener)
        self.now += 3
        await m.follow_network()
        self.assertFalse(m.apple.failed)
        self.assertEqual(m.apple.listener.get_port(), port)
        self.assertIn('example', m.sms.devices)
        self.assertIsNone(m.sms.invite)
        listener = m.apple.listener
        m.apple.stop()
        await listener.wait_closed()

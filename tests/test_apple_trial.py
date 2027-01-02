"""Synthetic, local-only iPhone lock tests. No SMS, model or case database."""
import ipaddress
import os
import secrets
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
import httpx

from backend import phone_apple, phone_sms_gateway, phone_sync


LOCAL = '127.0.0.1'
DESKTOP = 'http://127.0.0.1:19865'
ACTION = phone_sync.PREFIX + 'sms-apple-trial'
EVENT = 'aB' * 32


class AppleTrialTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = 1_900_000_000
        clock = SimpleNamespace(time=lambda: self.now)
        for module in (phone_apple, phone_sms_gateway, phone_sync):
            self.enterContext(patch.object(module, 'time', clock))
        app = FastAPI()
        app.state.save_phone_sms = Mock(side_effect=AssertionError('trial reached real SMS path'))
        self.addCleanup(app.state.save_phone_sms.assert_not_called)
        m = self.m = phone_sync.install_phone_sync(app, self.enterContext(tempfile.TemporaryDirectory()), 19865)
        m.folder.mkdir(mode=0o700)
        m.enabled = True
        m.ip = m.apple.address = LOCAL
        m.networks = m.interfaces = {LOCAL: ipaddress.ip_network('127.0.0.0/8')}
        m.apple.listener = Mock()
        self.addCleanup(m.apple.stop)
        self.enterContext(patch.object(phone_sync.PhoneSync, 'running', property(lambda s: s.enabled)))
        self.enterContext(patch.object(phone_sync, 'lan_addresses', return_value=m.networks))
        self.desktop = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=(LOCAL, 54321)), base_url=DESKTOP,
            headers={'Origin': DESKTOP, 'X-Stella-Desktop': '1'}))
        self.device, self.secret = await self.pair()

    async def pair(self):
        ticket = secrets.token_urlsafe(24)
        self.m.sms.invite = dict(apple=True, address=LOCAL, digest=phone_sms_gateway.digest(ticket),
                                 expires_at=self.now + 120, attempt=secrets.token_hex(8))
        reply = await self.send('PAIR', ticket)
        _, _, device, secret = reply.split('|')
        return device, secret

    async def send(self, frame, secret=None):
        return await self.m.apple.accept(LOCAL, phone_sms_gateway.digest(secret or self.secret), frame.encode())

    async def confirm(self):
        self.assertEqual(await self.send('CHECK-CONTENT-2|' + self.device), 'READY|' + self.device)

    async def action(self, phase, *, status=200, **fields):
        response = await self.desktop.post(ACTION, json=dict({'id': self.device, 'phase': phase}, **fields))
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        if status == 200:
            return next(item for item in response.json()['sms']['devices']
                        if item['id'] == fields.get('id', self.device))

    async def status(self):
        response = await self.desktop.get(phone_sync.PREFIX + 'status')
        self.assertEqual(response.status_code, 200)
        return {item['id']: item for item in response.json()['sms']['devices']}

    async def test_durable_confirmation_is_required_even_after_a_legacy_content_check(self):
        device = self.device
        await self.action('start', status=409)
        before = self.m.path.read_bytes()
        with patch.object(self.m, 'save', side_effect=OSError('disk full')):
            self.assertIsNone(await self.send('CHECK-CONTENT-2|' + device))
        self.assertEqual(self.m.path.read_bytes(), before)
        self.assertFalse((await self.status())[device]['test'])
        for check in ('CHECK', 'CHECK-CONTENT'):
            self.assertEqual(await self.send(check + '|' + device), 'READY|' + device)
            await self.action('start', status=409)
            self.assertIsNone(await self.send(f'TRIAL|{device}|0001|{EVENT}|FIRST'))
        with patch.dict(self.m.sms.devices[device], automatic=False):
            self.assertIsNone(await self.send('CHECK-CONTENT-2|' + device))
        with patch.object(self.m, 'save', side_effect=OSError('disk full')):
            self.assertIsNone(await self.send('CHECK-CONTENT-2|' + device))
        self.assertNotIn('trial_ready', (await self.status())[device])
        await self.confirm()
        self.m.sms.devices.clear()
        with patch.object(self.m, 'follow_network'), patch.object(self.m, 'start_watching'):
            await self.m.restore()
        self.assertEqual(await self.send('CHECK|' + device), 'READY|' + device)
        item = (await self.status())[device]
        self.assertTrue(item['content_ready'] and item['trial_ready'])
        self.assertNotIn('trial', item)

    async def test_trial_controls_are_desktop_only_and_require_a_live_receiver(self):
        await self.confirm()
        params = dict(id=self.device, phase='start')
        self.assertEqual((await self.desktop.get(ACTION)).status_code, 404)
        for headers in ({'X-Stella-Desktop': ''}, {'Origin': 'https://elsewhere.invalid'}):
            self.assertEqual((await self.desktop.post(ACTION, json=params, headers=headers)).status_code, 403)
        # A paired mobile browser cannot access the desktop action or see the test code.
        token = secrets.token_urlsafe(24)
        self.m.devices['browser'] = dict(id='browser', created_at=self.now, digest=phone_sms_gateway.digest(token))
        origin = f'https://{LOCAL}:{phone_sync.PORT}'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.m.gateway), base_url=origin,
                                     headers={'Origin': origin, 'X-Stella-Desktop': '1'},
                                     cookies={phone_sync.DEVICE: token}) as mobile:
            await self.action('start')
            self.assertEqual((await mobile.post(ACTION, json=params)).status_code, 403)
            self.assertEqual((await mobile.get(phone_sync.PREFIX + 'status')).status_code, 403)
        for field, value in (('listener', None), ('failed', True), ('address', '')):
            code = (await self.action('start'))['trial']['code']
            with patch.object(self.m.apple, field, value):
                await self.action('start', status=409)
                await self.action('unlock', code=code, status=409)
                self.assertNotIn('trial', await self.action('stop', code=code))
        for field, value in (('automatic', False), ('confirmed', ''), ('apple_content', False)):
            with patch.dict(self.m.sms.devices[self.device], {field: value}):
                await self.action('start', status=409)
        await self.action('start', id=[], status=409)
        await self.action('start', code='0000', status=409)
        await self.action('start', id='browser', status=409)

    async def test_first_arrival_is_stable_and_does_not_change_receipts_counts_or_last_seen(self):
        await self.confirm()
        device = self.device
        saved = self.m.path.read_bytes()
        baseline = (await self.status())[device]
        revision = self.m.sequence
        with patch.object(self.m, 'save', side_effect=AssertionError('test must not write grants')):
            with patch.object(phone_apple.secrets, 'randbelow', return_value=7):
                trial = (await self.action('start'))['trial']
            self.assertEqual(trial, dict(code='0007', expires_at=self.now + 600, unlocked=False,
                                         arrived=0, delivery='', before_unlock=False))
            self.now += 3
            prefix = f'TRIAL|{device}|0007|{EVENT}|'
            receipt = f'TESTED|{device}|{EVENT}|0007'
            self.assertEqual(await self.send(prefix + 'FIRST\r\n'), receipt)
            first = dict(trial, arrived=self.now, delivery='first', before_unlock=True)
            self.assertEqual((await self.status())[device], dict(baseline, trial=first))
            self.now += 4
            await self.action('unlock', code='0007')
            self.assertEqual(await self.send(prefix + 'RETRY'), receipt)
            self.assertEqual((await self.status())[device]['trial'], dict(first, unlocked=True))
            self.assertEqual(self.m.sequence, revision)
        self.m.save()
        self.assertEqual(self.m.path.read_bytes(), saved)
        self.assertEqual(await self.action('stop', code='0007'), baseline)
        self.assertEqual(await self.send(prefix + 'FIRST'), receipt)
        self.assertEqual((await self.status())[device], baseline)

    async def test_invalid_packets_and_another_device_cannot_set_a_result(self):
        await self.confirm()
        other, key = await self.pair()
        await self.send('CHECK-CONTENT-2|' + other, key)
        first = await self.action('start')
        code = first['trial']['code']
        self.assertNotIn('trial', (await self.status())[other])
        second = await self.action('start', id=other)
        frame = f'TRIAL|{self.device}|{code}|{EVENT}|FIRST'
        self.assertIsNone(await self.send(frame, key))
        for bad in (frame + '|content', frame + '\n' + frame, frame.replace('FIRST', 'first'),
                    frame.replace(EVENT, 'G' * 64), frame.replace(EVENT, EVENT[:-1]),
                    frame.replace(f'|{code}|', '|123|'), frame.replace(f'|{code}|', '|１２３４|')):
            self.assertIsNone(await self.send(bad))
        self.assertEqual(await self.status(), {self.device: first, other: second})
        self.assertTrue(await self.send(frame))
        self.assertEqual((await self.status())[other], second)

    async def test_stale_codes_and_delayed_retries_cannot_overwrite_a_new_round(self):
        await self.confirm()
        device = self.device
        old = (await self.action('start'))['trial']['code']
        trial = (await self.action('start'))['trial']
        code = trial['code']
        self.assertNotEqual(old, code)
        for phase in ('unlock', 'stop'):
            await self.action(phase, status=409)
            for wrong in (old, int(code), None, []):
                await self.action(phase, code=wrong, status=409)
        self.assertEqual(await self.send(f'TRIAL|{device}|{old}|{EVENT}|RETRY'), f'TESTED|{device}|{EVENT}|{old}')
        self.assertEqual((await self.status())[device]['trial'], trial)
        await self.action('unlock', code=code)
        self.now += 599
        frame = f'TRIAL|{device}|{code}|{EVENT}|RETRY'
        reply = f'TESTED|{device}|{EVENT}|{code}'
        self.assertEqual(await self.send(frame), reply)
        self.assertEqual((await self.status())[device]['trial'],
                         dict(trial, unlocked=True, arrived=self.now, delivery='retry', before_unlock=False))
        self.now += 1
        self.assertEqual(await self.send(frame), reply)
        self.assertNotIn('trial', (await self.status())[device])
        await self.action('unlock', code=code, status=409)

    async def test_pause_revoke_and_grant_expiry_remove_observations(self):
        await self.confirm()
        await self.action('start')
        self.assertEqual((await self.desktop.post(phone_sync.PREFIX + 'disable', json={})).status_code, 200)
        await self.action('start', status=409)
        self.assertFalse(self.m.apple.trials)
        self.m.enabled = True
        self.m.apple.address = LOCAL
        self.m.apple.listener = Mock()
        await self.action('start')
        other, key = await self.pair()
        await self.send('CHECK-CONTENT-2|' + other, key)
        await self.action('start', id=other)
        self.m.sms.revoke(other)
        self.assertEqual(set(self.m.apple.trials), {self.device})
        self.m.grant_days = 90
        self.m.sms.devices[self.device]['created_at'] -= 90 * 86400
        self.assertFalse(await self.status())
        self.assertFalse(self.m.apple.trials)

    @unittest.skipUnless(os.environ.get('STELLA_RUN_PHONE_TLS_TESTS') == '1', 'loopback only')
    async def test_retry_after_a_receiver_reconnect_on_real_loopback(self):
        import asyncssh

        inbox = self.m.apple
        inbox.stop()
        self.enterContext(patch.object(phone_apple, 'PORT', 0))
        await inbox.start(LOCAL)
        host_key = phone_apple.host_key(self.m.folder).convert_to_public()

        async def send(frame):
            async with asyncssh.connect(LOCAL, inbox.listener.get_port(), username='stella', password=self.secret,
                                        client_keys=None, config=None, agent_path=None, encoding=None,
                                        known_hosts=([host_key], [], []), connect_timeout=4, login_timeout=4) as conn:
                result = await conn.run(phone_apple.COMMAND, input=frame.encode(), check=True, timeout=4)
                return result.stdout.decode()

        self.assertEqual(await send('CHECK-CONTENT-2|' + self.device), 'READY|' + self.device)
        trial = (await self.action('start'))['trial']
        listener = inbox.listener
        inbox.stop()
        await listener.wait_closed()
        self.now += 10
        await inbox.reconcile()
        code = trial['code']
        self.assertEqual(await send(f'TRIAL|{self.device}|{code}|{EVENT}|RETRY\n'),
                         f'TESTED|{self.device}|{EVENT}|{code}')
        self.assertEqual((await self.status())[self.device]['trial'],
                         dict(trial, arrived=self.now, delivery='retry', before_unlock=True))

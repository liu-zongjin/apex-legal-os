"""Exercise the ASGI controller. The optional TLS test binds only ephemeral loopback."""
import asyncio
import ipaddress
import json
import os
import ssl
from pathlib import Path
import socket
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
import httpx

from backend import phone_sync as sync
from backend.phone_sync_routes import allowed_request


DESKTOP = 'http://127.0.0.1:19865'
IP = '192.168.23.10'
PHONE = f'https://{IP}:{sync.PORT}'
CASES = '/api/case-manager/cases'
CHANGES = sync.PREFIX + 'changes'
CONFIRM = '/phone-pair/confirm'
HOME = '/phone-pair/home'


class PhoneNetworkTests(unittest.TestCase):
    def test_only_the_connected_peer_is_used_from_the_neighbor_cache(self):
        with patch.object(sync.sys, 'platform', 'darwin'), patch.object(sync.subprocess, 'check_output') as arp:
            for row in (b'? (192.168.23.22) at 2:0:11:22:33:44 on en0 ifscope [ethernet]',
                        b'  192.168.23.22   02-00-11-22-33-44    dynamic'):
                arp.return_value = row
                self.assertEqual(sync._phone_neighbor('192.168.23.22'), '020011223344')
                self.assertEqual(arp.call_args.args[0], ['/usr/sbin/arp', '-n', '192.168.23.22'])
                self.assertIsNone(sync._phone_neighbor('192.168.23.23'))
            for invalid in (b'? (192.168.23.22) at (incomplete)', b'192.168.23.22 ff-ff-ff-ff-ff-ff'):
                arp.return_value = invalid
                self.assertIsNone(sync._phone_neighbor('192.168.23.22'))
            arp.side_effect = OSError()
            self.assertIsNone(sync._phone_neighbor('192.168.23.22'))

    def test_only_use_os_local_name_or_resolved_windows_name(self):
        with patch.object(sync.sys, 'platform', 'darwin'), patch.object(sync.subprocess, 'check_output') as name:
            name.return_value = b'Work-Mac\n'
            self.assertEqual(sync._local_name(IP), 'work-mac.local')
            name.return_value = b'other.example'
            self.assertEqual(sync._local_name(IP), '')
            name.side_effect = OSError()
            self.assertEqual(sync._local_name(IP), '')
        with patch.object(sync.sys, 'platform', 'win32'), patch.object(sync.os, 'name', 'nt'), \
                patch.object(socket, 'gethostname', return_value='Work-PC'), patch.object(socket, 'getaddrinfo') as resolve:
            resolve.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('10.2.3.1', 0))]
            self.assertEqual(sync._local_name(IP), '')
            resolve.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (IP, 0))]
            self.assertEqual(sync._local_name(IP), 'work-pc.local')

    def test_case_entries_refresh_cached_details_without_granting_project_access(self):
        for kind in ('memo-entries', 'ledgers'):
            for path in (f'/api/case-research/projects/1/{kind}', f'/api/case-research/{kind}/1'):
                self.assertEqual(sync.change_areas(path), ('cases',))
                for method in ('GET', 'POST', 'PUT', 'DELETE'):
                    self.assertFalse(allowed_request(method, path))

    def test_only_up_private_lan_interfaces_with_a_local_subnet(self):
        def address(value, mask='255.255.255.0'):
            return [SimpleNamespace(family=socket.AF_INET, address=value, netmask=mask)]
        rows = {
            'Ethernet': address('10.20.0.3'), 'Wi-Fi': address(IP),
            'lo0': address('127.0.0.1'), 'Tailscale': address('10.0.1.12'),
            'utun8': address('10.0.2.3'), 'docker0': address('172.17.0.1'),
            'disconnected': address('192.168.56.2'), 'invalid': address('10.0.3.4', None),
            'wide': address('172.16.0.1', '255.0.0.0'), 'public': address('203.0.113.12'),
            'linklocal': address('169.254.1.2'), 'peer': address('10.1.1.2', '255.255.255.254'),
        }
        stats = {name: SimpleNamespace(isup=name != 'disconnected') for name in rows}
        with patch.object(sync.psutil, 'net_if_stats', return_value=stats), \
                patch.object(sync.psutil, 'net_if_addrs', return_value=rows):
            result = sync.lan_addresses()
        self.assertEqual(list(result), [IP, '10.20.0.3'])
        self.assertEqual(result[IP], ipaddress.ip_network('192.168.23.0/24'))

    def test_phone_permissions_depend_on_path_and_verb(self):
        for method, path in [('GET', '/static/case-manager.js'), ('GET', CASES + '/2'),
                             ('PUT', CASES + '/2'), ('POST', '/api/case-manager/todos'),
                             ('POST', '/api/notes'), ('DELETE', '/api/notes/42')]:
            self.assertTrue(allowed_request(method, path), (method, path))
        for method, path in [('GET', '/static/../devices.json'), ('GET', '/static//app.js'),
                             ('DELETE', CASES + '/2'), ('GET', CASES + '/2/local-files/list'),
                             ('POST', '/api/workbuddy/call'), ('GET', '/api/ai-providers'),
                             ('POST', '/api/restart-server'), ('GET', sync.PREFIX + 'status'),
                             ('GET', '/api/unregistered'), ('GET', '/static/phone-key.pem')]:
            self.assertFalse(allowed_request(method, path), (method, path))


class PhoneSyncLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_restore_and_shutdown_without_app_add_event_handler(self):
        app = FastAPI()
        # Upgrades can retain Starlette 1.x, which removed the app shortcut.
        with tempfile.TemporaryDirectory() as folder, patch.object(app, 'add_event_handler', None, create=True):
            manager = sync.install_phone_sync(app, folder, 19865)
            manager.folder.mkdir()
            manager.workspace = 'a' * 32
            manager.save()
            manager.workspace = ''
            async with app.router.lifespan_context(app):
                self.assertEqual(manager.workspace, 'a' * 32)
                self.assertFalse(manager.running)
                manager.pairing = object()
            self.assertIsNone(manager.pairing)


class PhoneSyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Path(temp.name)
        self.app = FastAPI()
        self.calls = []

        @self.app.api_route(CASES, methods=['GET', 'POST'])
        async def cases(request: Request):
            self.calls.append(request.scope.get('stella.phone'))
            if request.query_params.get('fail'):
                raise HTTPException(409)
            return {'items': []}

        @self.app.post('/api/notes')
        async def note():
            return {'id': 1}

        self.manager = sync.install_phone_sync(self.app, self.runtime, 19865)
        self.real_listen = self.manager.listen
        self.now = int(time.time())
        self.enterContext(patch.object(sync, 'time', SimpleNamespace(time=lambda: self.now)))
        self.networks = {IP: ipaddress.ip_network('192.168.23.0/24')}
        self.enterContext(patch.object(sync, 'lan_addresses', return_value=self.networks))
        self.name = ''
        # Replace only network I/O and encoding. The invitation, cookie exchange,
        # authorization checks and change notifications run in their real order.
        async def listen(instance, address):
            self.assertIn(address, self.networks)
            if instance.running and instance.interfaces == self.networks:
                return
            await instance.stop()
            instance.folder.mkdir(exist_ok=True)
            instance.ip = address
            instance.networks = instance.interfaces = self.networks.copy()
            instance.hostname = self.name
            instance.ip_fingerprint = 'ip-cert'
            instance.fingerprint = 'name-cert' if self.name else 'ip-cert'
            instance.server = SimpleNamespace(should_exit=False)
        self.enterContext(patch.object(sync.PhoneSync, 'listen', listen))
        self.enterContext(patch.object(sync.PhoneSync, 'running', property(lambda instance: bool(instance.server))))
        self.enterContext(patch.object(sync, 'qr_data_uri', lambda value: value))
        self.desktop = self.client(self.app, DESKTOP, '127.0.0.1', **{'X-Stella-Desktop': '1'})
        self.phone = self.client(self.manager.gateway, PHONE, '192.168.23.22', **{'User-Agent': 'iPhone'})

    def client(self, app, origin, peer, *, local_ip=None, **headers):
        async def with_socket_address(scope, receive, send):
            if scope['server'][0].endswith('.local'):
                scope['server'] = (local_ip or self.manager.ip, sync.PORT)
            await app(scope, receive, send)
        transport = httpx.ASGITransport(app=with_socket_address, client=(peer, 12345))
        client = httpx.AsyncClient(transport=transport, base_url=origin, headers={'Origin': origin, **headers})
        self.addAsyncCleanup(client.aclose)
        return client

    async def action(self, action, **data):
        response = await self.desktop.post(sync.PREFIX + action, json=data)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn('digest', response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        return response.json()

    async def invite(self):
        status = await self.action('pair' if self.manager.running else 'enable', ip=IP)
        url = status['pairing']['qr']
        self.assertEqual(url.split('#')[0], PHONE + '/phone-pair')
        self.assertTrue(urlsplit(url).fragment)
        return {'token': urlsplit(url).fragment}

    async def pair(self, client):
        known = set(self.manager.devices)
        qr = await self.invite()
        result = await client.post(CONFIRM, json=qr)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json(), {'ready': True})
        self.assertEqual(result.headers['cache-control'], 'no-store')
        cookie = next(c for c in result.headers.get_list('set-cookie') if c.startswith(sync.DEVICE + '='))
        for attribute in ('httponly', 'secure', 'samesite=strict', 'path=/'):
            self.assertIn(attribute, cookie.lower())
        self.assertNotIn('domain=', cookie.lower())
        stored = self.manager.path.read_text()
        for secret in (qr['token'], client.cookies[sync.DEVICE]):
            self.assertNotIn(secret, stored)
        added, = set(self.manager.devices) - known
        return added

    async def test_invalid_network_cannot_reach_the_certificate_or_socket_setup(self):
        with patch.object(sync, 'ensure_tls', side_effect=AssertionError('unexpected key generation')):
            for address in ('0.0.0.0', '192.168.23.99', '10.0.0.5'):
                with self.assertRaises(RuntimeError):
                    await self.real_listen(address)

    async def test_restore_with_stale_ip_keeps_devices_and_does_not_invite_anyone(self):
        device = await self.pair(self.phone)
        await self.manager.shutdown()
        self.networks.clear()
        self.networks['10.0.1.3'] = ipaddress.ip_network('10.0.1.0/24')
        restored = sync.PhoneSync(self.app, self.runtime, 19865)
        self.addAsyncCleanup(restored.shutdown)
        await restored.restore()
        self.assertTrue(restored.running)
        self.assertEqual(restored.ip, '10.0.1.3')
        self.assertEqual(restored.error, '')
        self.assertIsNone(restored.pairing)
        self.assertEqual(restored.workspace, self.manager.workspace)
        self.assertEqual(list(restored.devices), [device])
        self.assertEqual((await self.client(restored.gateway, restored.url, '10.0.1.6').get(CASES)).status_code, 401)

    async def test_named_phone_reconnects_after_offline_without_settings_or_new_grant(self):
        self.name = 'work-mac.local'
        self.enterContext(patch.object(sync, 'NETWORK_INTERVAL', .01))
        invitation = await self.action('enable')
        origin = f'https://{self.name}:{sync.PORT}'
        self.assertEqual(invitation['url'], origin)
        self.assertEqual(invitation['fingerprint'], 'name-cert')
        phone = self.client(self.manager.gateway, origin, '192.168.23.22')
        ticket = {'token': urlsplit(invitation['pairing']['qr']).fragment}
        self.assertEqual((await self.phone.post(CONFIRM, json=ticket)).status_code, 401)
        self.assertEqual((await phone.post(CONFIRM, json=ticket)).status_code, 200)
        device, = self.manager.devices
        initial = (await phone.get(CHANGES)).json()
        await self.action('pair')
        async with asyncio.timeout(2):
            self.networks.clear()
            while self.manager.running:
                await asyncio.sleep(.01)
            self.assertIsNone(self.manager.pairing)
            self.assertTrue((await self.desktop.get(CHANGES)).json()['enabled'])
            pending = asyncio.create_task(self.desktop.get(CHANGES, params={'since': initial['revision']}))
            await asyncio.sleep(.03)
            self.assertFalse(pending.done())
            self.networks['10.0.1.5'] = ipaddress.ip_network('10.0.1.0/24')
            change = (await pending).json()
        self.assertTrue(change['enabled'])
        self.assertIn('cases', change['areas'])
        self.assertTrue(self.manager.running)
        self.assertEqual(self.manager.url, origin)
        self.assertIsNone(self.manager.pairing)
        self.assertEqual((await phone.get(CASES)).status_code, 403)
        current = self.client(self.manager.gateway, origin, '10.0.1.6')
        self.assertEqual((await current.get(CASES)).status_code, 401)
        current.cookies.update(phone.cookies)
        self.assertEqual((await current.get(CHANGES)).json()['workspace'], initial['workspace'])
        self.assertEqual((await current.get(CASES)).status_code, 200)
        self.assertEqual(self.calls, [device])
        for headers in ({'Host': 'other.local:18867'}, {'Origin': 'https://10.0.1.5:18867'}):
            self.assertEqual((await current.get(CASES, headers=headers)).status_code, 403)
        await self.action('disable')
        self.assertIsNone(self.manager.watcher)
        self.assertFalse((await self.desktop.get(sync.PREFIX + 'status')).json()['running'])

    async def test_ip_bookmark_stays_authorized_and_fallback_invite_matches_certificate(self):
        device = await self.pair(self.phone)
        self.name = 'work-mac.local'
        await self.manager.stop()
        status = (await self.desktop.get(sync.PREFIX + 'status')).json()
        self.assertEqual(status['hostname'], self.name)
        self.assertEqual((await self.phone.get(CASES)).status_code, 200)
        self.assertEqual(self.calls, [device])
        alternate = await self.action('pair', use_ip=True)
        self.assertEqual(alternate['url'], PHONE)
        self.assertEqual(alternate['fingerprint'], 'ip-cert')
        ticket = {'token': urlsplit(alternate['pairing']['qr']).fragment}
        named = self.client(self.manager.gateway, self.manager.url, '192.168.23.22')
        self.assertEqual((await named.post(CONFIRM, json=ticket)).status_code, 401)
        self.assertEqual((await self.phone.post(CONFIRM, json=ticket)).status_code, 200)

    async def test_hotspot_owner_syncs_while_wired_lan_stays_connected(self):
        self.name = 'work-mac.local'
        status = await self.action('enable')
        phone = self.client(self.manager.gateway, status['url'], '192.168.23.22')
        ticket = {'token': urlsplit(status['pairing']['qr']).fragment}
        self.assertEqual((await phone.post(CONFIRM, json=ticket)).status_code, 200)
        device, = self.manager.devices
        self.networks['172.20.10.2'] = ipaddress.ip_network('172.20.10.0/28')
        await self.manager.follow_network()
        self.assertIsNone(self.manager.pairing)
        self.assertEqual((await phone.get(CASES)).status_code, 200)
        hotspot = self.client(self.manager.gateway, status['url'], '172.20.10.1', local_ip='172.20.10.2')
        self.assertEqual((await hotspot.get(CASES)).status_code, 401)
        hotspot.cookies.update(phone.cookies)
        self.assertEqual((await hotspot.get(CASES)).status_code, 200)
        self.assertEqual(self.calls, [device, device])
        wrong_link = self.client(self.manager.gateway, status['url'], '172.20.10.1', local_ip=IP)
        wrong_link.cookies.update(phone.cookies)
        self.assertEqual((await wrong_link.get(CASES)).status_code, 403)
        async with asyncio.timeout(2):
            cursor = (await hotspot.get(CHANGES)).json()['revision']
            probe = await hotspot.get(CHANGES, params={'since': cursor, 'immediate': 1})
            self.assertEqual(probe.json()['revision'], cursor)
            wait_phone = asyncio.create_task(hotspot.get(CHANGES, params={'since': cursor}))
            await asyncio.sleep(0)
            self.assertFalse(wait_phone.done())
            await self.desktop.post(CASES)
            change = (await wait_phone).json()
            self.assertIn('cases', change['areas'])
            wait_desktop = asyncio.create_task(self.desktop.get(CHANGES, params={'since': change['revision']}))
            await asyncio.sleep(0)
            self.assertFalse(wait_desktop.done())
            await hotspot.post('/api/notes')
            self.assertIn('notes', (await wait_desktop).json()['areas'])
        await self.action('disable')
        resumed = await self.action('enable')
        self.assertIsNone(resumed['pairing'])
        self.assertEqual((await hotspot.get(CASES)).status_code, 200)
        await self.action('revoke', id=device)
        self.assertEqual((await hotspot.get(CASES)).status_code, 401)

    async def test_resuming_an_existing_phone_invalidates_changes_missed_while_paused(self):
        await self.pair(self.phone)
        cursor = (await self.phone.get(CHANGES)).json()['revision']
        await self.action('disable')
        await self.desktop.post(CASES)
        await self.action('enable')
        resume = (await self.phone.get(CHANGES, params={'since': cursor, 'immediate': 1})).json()
        self.assertIn('cases', resume['areas'])
        self.assertNotEqual(cursor, resume['revision'])
        # Creating another QR on a live listener is not a disconnect.
        await self.action('pair')
        self.assertEqual((await self.phone.get(CHANGES)).json()['revision'], resume['revision'])

    async def test_failed_save_on_disable_cannot_reopen_service_during_status_check(self):
        await self.pair(self.phone)
        with patch.object(self.manager, 'save', side_effect=OSError):
            result = await self.desktop.post(sync.PREFIX + 'disable', json={})
        self.assertEqual(result.status_code, 503)
        self.assertFalse((await self.desktop.get(sync.PREFIX + 'status')).json()['running'])
        self.assertIsNone(self.manager.watcher)

    async def test_desktop_management_requires_local_peer_host_origin_and_explicit_header(self):
        for client, headers in [
            (self.client(self.app, DESKTOP, '192.168.23.22', **{'X-Stella-Desktop': '1'}), {}),
            (self.client(self.app, DESKTOP, '127.0.0.1'), {}),
            (self.desktop, {'Host': 'untrusted.invalid:19865'}),
            (self.desktop, {'Origin': 'http://untrusted.invalid'}),
            (self.desktop, {'Sec-Fetch-Site': 'cross-site'}),
        ]:
            response = await client.post(sync.PREFIX + 'enable', json={}, headers=headers)
            self.assertEqual(response.status_code, 403)
        self.assertFalse(self.manager.running)
        self.assertFalse(self.manager.path.exists())

    async def test_one_scan_authorizes_only_the_scanning_browser_and_cannot_be_replayed(self):
        qr = await self.invite()
        other = self.client(self.manager.gateway, PHONE, '192.168.23.12')
        self.assertEqual((await self.phone.get('/')).status_code, 303)
        self.assertEqual((await self.phone.get(CASES)).status_code, 401)
        forged = await self.phone.post(CONFIRM, json=qr, headers={'Origin': 'https://other.invalid'})
        self.assertEqual(forged.status_code, 403)
        self.assertEqual((await self.phone.post(CONFIRM, json=qr)).json(), {'ready': True})
        self.assertEqual((await other.post(CONFIRM, json=qr)).status_code, 401)
        self.assertEqual((await other.get(CASES)).status_code, 401)
        status = (await self.desktop.get(sync.PREFIX + 'status')).json()
        self.assertIsNone(status.get('pairing'))
        self.assertNotIn('pending', status)
        device, = status['devices']
        self.assertNotIn('digest', device)
        response = await self.phone.get(CASES)
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response.headers['cache-control'])
        self.assertEqual(self.calls, [device['id']])

    async def test_camera_preview_does_not_pair_and_two_simultaneous_scans_have_one_winner(self):
        qr = await self.invite()
        preview = await self.phone.get('/phone-pair')
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.headers['referrer-policy'], 'no-referrer')
        self.assertNotIn('set-cookie', preview.headers)
        self.assertNotIn(qr['token'], preview.text)
        self.assertFalse(self.manager.devices)
        other = self.client(self.manager.gateway, PHONE, '192.168.23.12')
        results = await asyncio.gather(*(browser.post(CONFIRM, json=qr) for browser in (self.phone, other)))
        self.assertEqual(sorted(r.status_code for r in results), [200, 401])
        self.assertEqual(len(self.manager.devices), 1)

    async def test_pairing_storage_failure_preserves_the_previous_device(self):
        before = await self.pair(self.phone)
        qr = await self.invite()
        with patch.object(self.manager, 'save', side_effect=OSError('write failed')):
            result = await self.phone.post(CONFIRM, json=qr)
        self.assertEqual(result.status_code, 503)
        self.assertNotIn('set-cookie', result.headers)
        self.assertEqual((await self.phone.get(CASES)).status_code, 200)
        self.assertEqual(self.calls, [before])

    async def test_expired_superseded_and_invalid_invitations_do_not_authorize(self):
        old = await self.invite()
        current = await self.invite()
        self.assertEqual((await self.phone.post(CONFIRM, json=old)).status_code, 401)
        self.now += 121
        self.assertEqual((await self.phone.post(CONFIRM, json=current)).status_code, 401)
        await self.invite()
        self.assertEqual((await self.phone.post(CONFIRM, json={'token': 'invalid'})).status_code, 401)
        self.assertFalse(self.manager.devices)
        self.assertEqual((await self.phone.get(CASES)).status_code, 401)

    async def test_authorized_device_cannot_manage_desktop_or_leave_selected_network(self):
        await self.pair(self.phone)
        for method, path, headers in [
            ('POST', sync.PREFIX + 'disable', {'X-Stella-Desktop': '1'}),
            ('DELETE', CASES + '/1', {}), ('GET', '/api/ai-providers', {}),
            ('POST', CASES, {'Origin': 'https://other.invalid'}),
            ('POST', CASES, {'Sec-Fetch-Site': 'cross-site'}),
            ('GET', CASES, {'Host': 'localhost:19865'}),
        ]:
            self.assertEqual((await self.phone.request(method, path, headers=headers)).status_code, 403)
        for peer, origin in [('192.168.42.5', PHONE), ('192.168.23.10', PHONE.replace('https:', 'http:'))]:
            copy = self.client(self.manager.gateway, origin, peer)
            copy.cookies.update(self.phone.cookies)
            self.assertEqual((await copy.get(CASES)).status_code, 403)
        self.assertEqual(self.calls, [])
        await self.action('disable')
        self.assertEqual((await self.phone.get(CASES)).status_code, 403)

    async def test_permanent_default_and_duration_changes_do_not_revive_expired_devices(self):
        identity = await self.pair(self.phone)
        self.now += 1000 * 86400
        status = (await self.desktop.get(sync.PREFIX + 'status')).json()
        self.assertEqual(status['grant_days'], 0)
        self.assertEqual(status['devices'][0]['expires_at'], 0)
        response = await self.phone.get(CHANGES)
        self.assertEqual(response.json()['until'], 0)
        self.assertIn(f'Max-Age={sync.COOKIE_WINDOW}', response.headers['set-cookie'])
        async with asyncio.timeout(2):
            pending = asyncio.create_task(self.phone.get(CHANGES, params={'since':response.json()['revision']}))
            await asyncio.sleep(0)
            self.assertFalse(pending.done())
            status = await self.action('duration', days=360)
            deadline = self.now + 360 * 86400
            self.assertEqual(status['devices'][0]['expires_at'], deadline)
            result = await pending
            self.assertEqual(result.json()['until'], deadline)
            self.assertIn(f'Max-Age={360 * 86400}', result.headers['set-cookie'])
        self.now += 30 * 86400
        status = await self.action('duration', days=360)
        self.assertEqual(status['devices'][0]['expires_at'], deadline)
        restored = sync.PhoneSync(self.app, self.runtime, 19865)
        await restored.restore()
        self.assertEqual(restored.grant_days, 360)
        self.assertEqual(restored.deadline(restored.devices[identity]), deadline)
        other = self.client(self.manager.gateway, PHONE, '192.168.23.12')
        second = await self.pair(other)
        self.assertEqual((await other.get(CHANGES)).json()['until'], self.now + 360 * 86400)
        self.now = deadline
        self.assertEqual((await self.phone.get(CASES)).status_code, 401)
        status = await self.action('duration', days=0)
        self.assertEqual([item['id'] for item in status['devices']], [second])
        self.assertEqual((await self.phone.get(CASES)).status_code, 401)
        self.assertEqual((await other.get(CHANGES)).json()['until'], 0)

    async def test_legacy_migration_is_persistent_and_ignores_expired_grants(self):
        identity = await self.pair(self.phone)
        state = json.loads(self.manager.path.read_text())
        state.pop('grant_days')
        state.pop('grant_since')
        state['devices']['expired'] = dict(state['devices'][identity], id='expired',
                                           created_at=self.now - 90 * 86400)
        self.manager.path.write_text(json.dumps(state))
        for _ in range(2):
            manager = sync.PhoneSync(self.app, self.runtime, 19865)
            await manager.restore()
            self.assertEqual(list(manager.devices), [identity])
            self.assertEqual(manager.deadline(manager.devices[identity]), 0)
            self.now += 400 * 86400

    async def test_duration_can_be_set_before_enabling_and_rolls_back_on_save_failure(self):
        result = await self.action('duration', days=90)
        self.assertFalse(result['enabled'])
        self.assertFalse(self.manager.running)
        for invalid in (False, None, 365, '90', -1, 0.0):
            response = await self.desktop.post(sync.PREFIX + 'duration', json={'days':invalid})
            self.assertEqual(response.status_code, 400)
        with patch.object(self.manager, 'save', side_effect=OSError()):
            result = await self.desktop.post(sync.PREFIX + 'duration', json={'days':0})
        self.assertEqual(result.status_code, 503)
        self.assertEqual(self.manager.grant_days, 90)
        self.now += 86400
        await self.pair(self.phone)
        self.assertEqual((await self.phone.get(CHANGES)).json()['until'], self.now + 90 * 86400)
        self.assertEqual((await self.phone.post(sync.PREFIX + 'duration', json={'days':0})).status_code, 403)

    async def test_revocation_persists_without_affecting_a_second_device(self):
        await self.action('duration', days=90)
        first = await self.pair(self.phone)
        other = self.client(self.manager.gateway, PHONE, '192.168.23.12')
        second = await self.pair(other)
        remaining = await self.action('revoke', id=first)
        self.assertEqual([d['id'] for d in remaining['devices']], [second])
        restored = sync.PhoneSync(self.app, self.runtime, 19865)
        await restored.restore()
        self.assertIsNone(restored.pairing)
        self.assertEqual(list(restored.devices), [second])
        self.assertEqual((await self.phone.get(CASES)).status_code, 401)
        self.assertEqual((await other.get(CASES)).status_code, 200)
        self.now += 90 * 86400 + 1
        self.assertEqual((await other.get(CASES)).status_code, 401)

    async def test_revocation_wakes_an_open_poll_and_withholds_the_next_change(self):
        device = await self.pair(self.phone)
        revision = (await self.phone.get(CHANGES)).json()['revision']
        async with asyncio.timeout(2):
            waiting = asyncio.create_task(self.phone.get(CHANGES, params={'since': revision}))
            await asyncio.sleep(0)
            self.assertFalse(waiting.done())
            await self.action('revoke', id=device)
            result = await waiting
        self.assertEqual(result.status_code, 401)
        self.assertNotIn('areas', result.json())

    async def test_missing_neighbor_requires_matching_registered_primary_on_current_listener(self):
        ua = {'User-Agent': 'Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile Safari/604.1'}
        self.phone.headers.update(ua)
        identity = await self.pair(self.phone)
        self.enterContext(patch.object(sync, '_phone_neighbor', return_value=None))
        app = self.client(self.manager.gateway, PHONE, '192.168.23.22', **ua)
        other = self.client(self.manager.gateway, PHONE, '192.168.23.23', **ua)
        prepare = dict(action='prepare', screen='393x852@3')
        install = dict(action='install', screen=prepare['screen'])
        self.assertEqual((await app.post(HOME, json=prepare)).status_code, 401)
        self.assertFalse((await app.post(HOME, json=install)).json()['ready'])
        self.assertTrue((await self.phone.post(HOME, json=prepare)).json()['ready'])
        self.assertFalse((await other.post(HOME, json=install)).json()['ready'])
        self.assertFalse((await app.post(HOME, json=dict(install, screen='320x568@2'))).json()['ready'])
        self.assertFalse((await app.post(HOME, headers={'Via':'proxy'}, json=install)).json()['ready'])
        self.assertEqual((await app.get(CASES)).status_code, 401)
        await self.action('disable')
        self.assertFalse(self.manager.browser_sessions)
        await self.action('enable')
        self.assertFalse((await app.post(HOME, json=install)).json()['ready'])
        self.assertTrue((await self.phone.post(HOME, json=prepare)).json()['ready'])
        second = self.client(self.manager.gateway, PHONE, '192.168.23.22', **ua)
        second_id = await self.pair(second)
        self.assertTrue((await second.post(HOME, json=prepare)).json()['ready'])
        self.assertFalse((await app.post(HOME, json=install)).json()['ready'])
        await self.action('revoke', id=second_id)
        self.assertTrue((await app.post(HOME, json=install)).json()['ready'])
        self.assertEqual(list(self.manager.devices), [identity])
        self.assertNotIn('iphone_digest', self.manager.path.read_text())
        self.assertEqual((await app.get(CASES)).status_code, 200)
        self.assertEqual((await app.post(HOME, json=prepare)).status_code, 401)
        app.cookies.clear()
        self.now += 86400
        self.assertTrue((await app.post(HOME, json=install)).json()['ready'])
        await self.action('revoke', id=identity)
        self.assertFalse((await app.post(HOME, json=install)).json()['ready'])
        self.assertEqual((await app.get(CASES)).status_code, 401)
        self.assertFalse(self.manager.browser_sessions)

    async def test_missing_neighbor_qr_registers_before_safari_can_be_suspended(self):
        ua = {'User-Agent': 'Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile Safari/604.1'}
        self.phone.headers.update(ua)
        app = self.client(self.manager.gateway, PHONE, '192.168.23.22', **ua)
        self.enterContext(patch.object(sync, '_phone_neighbor', return_value=None))
        data = dict(await self.invite(), screen='393x852@3', reuse=True)
        self.assertTrue((await self.phone.post(CONFIRM, json=data)).json()['ready'])
        install = dict(action='install', screen=data['screen'])
        self.assertTrue((await app.post(HOME, json=install)).json()['ready'])
        self.assertEqual(len(self.manager.devices), 1)
        self.assertNotIn('393x852', self.manager.path.read_text())
        self.assertNotIn('192.168.23.22', self.manager.path.read_text())

    async def test_iphone_captures_identity_at_qr_confirmation_before_homepage_scripts(self):
        ua = {'User-Agent': 'Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile Safari/604.1'}
        self.phone.headers.update(ua)
        app = self.client(self.manager.gateway, PHONE, '192.168.23.22', **ua)
        with patch.object(sync, '_phone_neighbor', return_value='020011223344'):
            data = dict(await self.invite(), screen='393x852@3', reuse=True)
            self.assertTrue((await self.phone.post(CONFIRM, json=data)).json()['ready'])
            link = await app.post(HOME, json=dict(action='install', screen=data['screen']))
            self.assertTrue(link.json()['ready'])
            self.assertEqual(len(self.manager.devices), 1)
            original = self.phone.cookies[sync.DEVICE]
            next(iter(self.manager.devices.values())).pop('iphone_digest')
            repeat = dict(await self.invite(), screen=data['screen'], reuse=True)
            self.assertTrue((await self.phone.post(CONFIRM, json=repeat)).json()['ready'])
            self.assertIn('iphone_digest', next(iter(self.manager.devices.values())))
            self.assertEqual(self.phone.cookies[sync.DEVICE], original)
            self.assertEqual((await app.get(CASES)).status_code, 200)

    async def test_iphone_auto_install_can_reopen_without_install_deadline_or_use_count(self):
        ua = {'User-Agent': 'Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile'}
        self.phone.headers.update(ua)
        identity = await self.pair(self.phone)
        app = self.client(self.manager.gateway, PHONE, '192.168.23.22', **ua)
        other = self.client(self.manager.gateway, PHONE, '192.168.23.23', **ua)
        prepare = dict(action='prepare', screen='390x844@3')
        install = dict(prepare, action='install')
        neighbor = self.enterContext(patch.object(sync, '_phone_neighbor', return_value='020011223344'))
        self.assertEqual((await app.post(HOME, json=prepare)).status_code, 401)
        self.assertFalse((await app.post(HOME, json=install)).json()['ready'])
        self.assertEqual((await self.phone.post(HOME, headers={'Origin':'null'}, json=prepare)).status_code, 403)
        self.assertTrue((await self.phone.post(HOME, json=prepare)).json()['ready'])
        self.assertFalse((await app.post(HOME, json=dict(install, screen='320x568@2'))).json()['ready'])
        self.assertFalse((await other.post(HOME, json=install)).json()['ready'])
        self.assertFalse((await app.post(HOME, headers={'Via':'proxy'}, json=install)).json()['ready'])
        self.manager.hostname = 'fixture.local'
        alt = self.client(self.manager.gateway, f'https://fixture.local:{sync.PORT}', '192.168.23.22', **ua)
        self.assertFalse((await alt.post(HOME, json=install)).json()['ready'])
        for missing in (None, '020011223355'):
            neighbor.return_value = missing
            self.assertFalse((await app.post(HOME, json=install)).json()['ready'])
            self.assertEqual((await app.get(CASES)).status_code, 401)
        neighbor.return_value = '020011223344'
        self.assertNotIn('home_request', (await self.phone.get(CHANGES)).json())
        self.assertNotIn('iphone_digest', (await self.desktop.get(sync.PREFIX + 'status')).text)
        for day in (1, 2, 30):
            elapsed = day * 86400
            self.now = self.manager.devices[identity]['created_at'] + elapsed
            app.cookies.clear()
            result = await app.post(HOME, json=install)
            self.assertTrue(result.json()['ready'])
            self.assertIn(f'Max-Age={sync.COOKIE_WINDOW}', result.headers['set-cookie'])
            self.assertEqual(list(self.manager.devices), [identity])
            self.assertNotEqual(self.phone.cookies[sync.DEVICE], app.cookies[sync.DEVICE])
            self.assertEqual((await app.post(HOME, json=prepare)).status_code, 401)
            for client in (app, self.phone):
                self.assertEqual((await client.get(CASES)).status_code, 200)
        for raw in ('390x844', '020011223344', '192.168.23.22'):
            self.assertNotIn(raw, self.manager.path.read_text())
        await self.action('revoke', id=identity)
        self.assertFalse((await app.post(HOME, json=install)).json()['ready'])
        for client in (app, self.phone):
            self.assertEqual((await client.get(CASES)).status_code, 401)

    async def test_iphone_install_rejects_ambiguous_or_expired_browser(self):
        await self.action('duration', days=90)
        ua = {'User-Agent': 'Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile'}
        self.phone.headers.update(ua)
        await self.pair(self.phone)
        app = self.client(self.manager.gateway, PHONE, '192.168.23.22', **ua)
        second = self.client(self.manager.gateway, PHONE, '192.168.23.22', **ua)
        identity = await self.pair(second)
        prepare = dict(action='prepare', screen='390x844@3')
        with patch.object(sync, '_phone_neighbor', return_value='020011223344'):
            for client in (self.phone, second):
                self.assertTrue((await client.post(HOME, json=prepare)).json()['ready'])
            self.assertFalse((await app.post(HOME, json=dict(prepare, action='install'))).json()['ready'])
            await self.action('revoke', id=identity)
            self.now += 90 * 86400
            self.assertFalse((await app.post(HOME, json=dict(prepare, action='install'))).json()['ready'])
            self.assertEqual((await app.get(CASES)).status_code, 401)

    async def test_home_screen_shares_one_revocable_binding_only_after_matching_browser_approval(self):
        await self.action('duration', days=360)
        identity = await self.pair(self.phone)
        installed = self.client(self.manager.gateway, PHONE, '192.168.23.22')
        other = self.client(self.manager.gateway, PHONE, '192.168.23.23')
        other.cookies.update(self.phone.cookies)
        self.now += 45
        request = (await installed.post(HOME, json={'action': 'start'})).json()
        claim = {'action': 'claim', 'claim': request['claim']}
        self.assertEqual((await installed.get(CASES)).status_code, 401)
        self.assertFalse((await installed.post(HOME, json=claim)).json()['ready'])
        self.assertNotIn('home_request', (await other.get(CHANGES)).json())
        info = (await self.phone.get(CHANGES)).json()['home_request']
        self.assertEqual(info['code'], request['code'])
        self.assertNotIn('claim', info)
        approve = {'action': 'approve', 'id': info['id']}
        self.assertEqual((await installed.post(HOME, json=approve)).status_code, 401)
        self.assertEqual((await other.post(HOME, json=approve)).status_code, 410)
        self.assertEqual((await self.phone.post(HOME, json=dict(approve, id='wrong'))).status_code, 409)
        self.assertEqual((await self.phone.post(HOME, json=approve)).status_code, 200)
        self.assertEqual((await installed.post(HOME, json=dict(claim, claim=info['code']))).status_code, 403)
        with patch.object(self.manager, 'save', side_effect=OSError):
            self.assertEqual((await installed.post(HOME, json=claim)).status_code, 503)
        self.assertEqual((await self.phone.get(CASES)).status_code, 200)
        result = await installed.post(HOME, json=claim)
        self.assertTrue(result.json()['ready'])
        self.assertIn(f'Max-Age={360 * 86400 - 45}', result.headers['set-cookie'])
        self.assertNotEqual(self.phone.cookies[sync.DEVICE], installed.cookies[sync.DEVICE])
        self.assertNotIn(installed.cookies[sync.DEVICE], self.manager.path.read_text())
        self.assertNotIn(request['claim'], self.manager.path.read_text())
        self.assertNotIn('digest', (await self.desktop.get(sync.PREFIX + 'status')).text)
        self.assertEqual((await installed.post(HOME, json=claim)).status_code, 410)
        self.assertEqual(list(self.manager.devices), [identity])
        # Rescanning in Safari should leave both the copied and linked grants usable.
        result = await self.phone.post(CONFIRM, json=dict(await self.invite(), reuse=True))
        self.assertTrue(result.json()['ready'])
        self.assertNotIn('set-cookie', result.headers)
        for client in (self.phone, installed, other):
            self.assertEqual((await client.get(CASES)).status_code, 200)
        await self.action('revoke', id=identity)
        for client in (self.phone, installed, other):
            self.assertEqual((await client.get(CASES)).status_code, 401)

    async def test_home_screen_cannot_claim_after_denial_expiry_network_change_or_revocation(self):
        identity = await self.pair(self.phone)
        installed = self.client(self.manager.gateway, PHONE, '192.168.23.22')
        self.assertEqual((await installed.post(HOME, json={'action':'start'},
                         headers={'Origin':'https://other.invalid'})).status_code, 403)
        for reason in ('deny', 'expiry', 'network', 'revoke'):
            request = (await installed.post(HOME, json={'action': 'start'})).json()
            info = (await self.phone.get(CHANGES)).json()['home_request']
            action = 'deny' if reason == 'deny' else 'approve'
            self.assertEqual((await self.phone.post(HOME, json={'action':action, 'id':info['id']})).status_code, 200)
            if reason == 'expiry':
                self.now += 121
            elif reason == 'network':
                await self.action('disable')
                await self.action('enable')
            elif reason == 'revoke':
                await self.action('revoke', id=identity)
            result = await installed.post(HOME, json={'action':'claim', 'claim':request['claim']})
            self.assertIn(result.status_code, (401, 410))
            self.assertNotIn('set-cookie', result.headers)
            self.assertEqual((await installed.get(CASES)).status_code, 401)

    async def test_late_poll_cannot_clear_the_new_grant_after_pairing_again(self):
        old = await self.pair(self.phone)
        other_tab = self.client(self.manager.gateway, PHONE, '192.168.23.22')
        other_tab.cookies.update(self.phone.cookies)
        bound = self.manager.devices[old]['created_at']
        self.now += 10
        qr = await self.invite()
        revision = (await self.phone.get(CHANGES)).json()['revision']
        async with asyncio.timeout(2):
            waiting = asyncio.create_task(self.phone.get(CHANGES, params={'since': revision}))
            await asyncio.sleep(0)
            self.assertFalse(waiting.done())
            self.assertEqual((await self.phone.post(CONFIRM, json=qr)).status_code, 200)
            result = await waiting
        self.assertEqual(list(self.manager.devices), [old])
        self.assertEqual(self.manager.devices[old]['bound_at'], bound)
        self.assertEqual(result.status_code, 503)
        self.assertNotIn('areas', result.json())
        self.assertEqual((await other_tab.get(CHANGES)).status_code, 401)
        self.assertNotIn('set-cookie', result.headers)
        self.assertEqual((await self.phone.get(CHANGES)).status_code, 200)

    async def test_browser_marker_requires_a_fresh_ticket_and_cannot_merge_other_origins(self):
        marker = 'a' * 32
        first = await self.invite()
        self.assertEqual((await self.phone.post(CONFIRM, json=dict(first, browser=marker))).status_code, 200)
        identity, = self.manager.devices
        fresh = self.client(self.manager.gateway, PHONE, '192.168.23.23')
        self.assertEqual((await fresh.post(CONFIRM, json=dict(first, browser=marker))).status_code, 401)
        self.assertEqual((await fresh.get(CHANGES)).status_code, 401)
        self.assertEqual((await self.phone.get(CHANGES)).status_code, 200)
        self.assertEqual((await fresh.post(CONFIRM, json=dict(await self.invite(), browser=marker))).status_code, 200)
        self.assertEqual(list(self.manager.devices), [identity])
        self.assertEqual((await self.phone.get(CHANGES)).status_code, 401)
        self.assertEqual((await fresh.get(CHANGES)).status_code, 200)
        status = await self.desktop.get(sync.PREFIX + 'status')
        self.assertNotIn('digest', status.text)
        self.assertNotIn(marker, self.manager.path.read_text())
        self.assertEqual(status.json()['devices'][0]['host'], IP)
        self.name = 'work-mac.local'
        await self.manager.stop()
        invitation = await self.action('pair')
        named = self.client(self.manager.gateway, invitation['url'], '192.168.23.23')
        result = await named.post(CONFIRM, json={'token': urlsplit(invitation['pairing']['qr']).fragment,
                                                 'browser': marker})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(self.manager.devices), 2)
        self.assertEqual((await fresh.get(CHANGES)).status_code, 200)

    async def test_bidirectional_notifications_only_follow_success_without_sender_echo(self):
        await self.pair(self.phone)
        initial = (await self.phone.get(CHANGES)).json()['revision']
        self.assertEqual((await self.desktop.post(CASES + '?fail=1')).status_code, 409)
        self.assertEqual((await self.phone.get(CHANGES)).json()['revision'], initial)
        async with asyncio.timeout(2):
            waiting = asyncio.create_task(self.phone.get(CHANGES, params={'since': initial}))
            await asyncio.sleep(0)
            self.assertEqual((await self.desktop.post(CASES)).status_code, 200)
            change = (await waiting).json()
        self.assertEqual(set(change['areas']), {'cases', 'reminders'})
        self.assertEqual((await self.desktop.get(CHANGES, params={'since': initial})).json()['areas'], [])
        self.assertEqual((await self.phone.post('/api/notes')).status_code, 200)
        cursor = {'since': change['revision']}
        self.assertEqual(set((await self.desktop.get(CHANGES, params=cursor)).json()['areas']), {'articles', 'notes'})
        self.assertEqual((await self.phone.get(CHANGES, params=cursor)).json()['areas'], [])
        missed = (await self.phone.get(CHANGES, params={'since': 'old-epoch:0'})).json()
        self.assertTrue({'articles', 'cases', 'notes', 'reminders'} <= set(missed['areas']))

    async def test_local_case_write_refreshes_only_the_next_phone_index(self):
        await self.pair(self.phone)
        start = (await self.phone.get(CHANGES)).json()['revision']
        await self.phone.post(CASES)
        result = (await self.phone.get(CHANGES, params={'since': start})).json()
        self.assertTrue(result['update_index'])
        self.assertEqual(result['areas'], [])
        await self.phone.post('/api/notes')
        result = (await self.phone.get(CHANGES, params={'since': result['revision']})).json()
        self.assertFalse(result['update_index'])

    async def test_revoke_can_be_retried_if_local_storage_is_unavailable(self):
        device = await self.pair(self.phone)
        with patch.object(self.manager, 'save', side_effect=OSError):
            result = await self.desktop.post(sync.PREFIX + 'revoke', json={'id': device})
        self.assertEqual(result.status_code, 503)
        self.assertIn(device, self.manager.devices)
        await self.action('revoke', id=device)
        self.assertEqual((await self.phone.get(CHANGES)).status_code, 401)

    async def test_offline_queue_checks_original_computer_and_auth_before_acceptance(self):
        from backend import phone_offline
        await self.invite()
        queue, index = sync.PREFIX + 'inbox', sync.PREFIX + 'index'
        item = {'id': 'a' * 32, 'kind': 'article', 'data': {'content': '离线正文' * 900}}
        self.assertEqual((await self.phone.post(queue, json=item)).status_code, 401)
        identity = await self.pair(self.phone)
        response = (await self.phone.get(CHANGES)).json()
        headers = {'X-Stella-Workspace': response['workspace']}
        self.assertEqual((await self.phone.get(index)).status_code, 409)
        with patch.object(phone_offline, 'accept', return_value=({'id': 23}, ('articles',))) as write:
            bad = await self.phone.post(queue, json=item, headers={'X-Stella-Workspace': 'different'})
            self.assertEqual(bad.status_code, 409)
            write.assert_not_called()
            ok = await self.phone.post(queue, json=item, headers=headers)
            self.assertEqual(ok.json(), {'id': 23})
            write.assert_awaited_once_with(self.manager.workspace, item)
            changed = await self.desktop.get(CHANGES, params={'since': response['revision']})
            self.assertEqual(changed.json()['areas'], ['articles'])
            large = {**item, 'data': {'content': 'x' * 1048576}}
            self.assertEqual((await self.phone.post(queue, json=large, headers=headers)).status_code, 422)
            await self.action('revoke', id=identity)
            self.assertEqual((await self.phone.post(queue, json=item, headers=headers)).status_code, 401)
            self.assertEqual(write.await_count, 1)
        restored = sync.PhoneSync(self.app, self.runtime, 19865)
        await restored.restore()
        self.assertEqual(restored.workspace, response['workspace'])

    async def test_offline_entry_contains_no_session_or_business_data(self):
        await self.invite()
        for path in ('/phone-offline', '/phone-offline-sw.js'):
            self.assertEqual((await self.phone.get(path)).status_code, 401)
        await self.pair(self.phone)
        for path in ('/phone-offline', '/phone-offline-sw.js'):
            resp = await self.phone.get(path)
            self.assertEqual(resp.status_code, 200)
            self.assertNotIn(self.manager.workspace, resp.text)
            self.assertNotIn(self.phone.cookies[sync.DEVICE], resp.text)

    async def test_invalid_inbox_operations_do_not_publish_changes(self):
        await self.pair(self.phone)
        before = self.manager.sequence
        for kind in ('delete', 'case', 'article', 'link'):
            result = await self.phone.post(sync.PREFIX + 'inbox',
                headers={'X-Stella-Workspace': self.manager.workspace},
                json={'id': 'f' * 32, 'kind': kind, 'data': {'path': 'invalid'}})
            self.assertEqual(result.status_code, 422)
        self.assertEqual(self.manager.sequence, before)


@unittest.skipUnless(os.environ.get('STELLA_RUN_PHONE_TLS_TESTS') == '1', 'isolated LAN TLS test')
class PhoneTLSListenerTests(unittest.IsolatedAsyncioTestCase):
    async def test_desktop_listener_serves_asgi3_on_its_own_tls_socket(self):
        address = '127.0.0.1'
        networks = {address: ipaddress.ip_network('127.0.0.0/8')}
        with tempfile.TemporaryDirectory() as directory, patch.object(sync, 'PORT', 0), \
                patch.object(sync, 'lan_addresses', return_value=networks), \
                patch.object(sync, '_local_name', return_value='work-mac.local'):
            manager = sync.install_phone_sync(FastAPI(), Path(directory), 19865)
            try:
                await manager.listen(address)
                sync.PORT = manager.server.servers[0].sockets[0].getsockname()[1]
                ctx = ssl.create_default_context(cafile=str(manager.folder / 'phone-cert.pem'))
                async with httpx.AsyncClient(base_url=f'https://{address}:{sync.PORT}', verify=ctx, trust_env=False) as client:
                    self.assertEqual((await client.get('/phone-pair')).status_code, 200)
                    self.assertEqual((await client.get('/api/articles')).status_code, 401)
                    self.assertEqual((await client.get(sync.PREFIX + 'index')).status_code, 401)
                named = ssl.create_default_context(cafile=str(manager.folder / 'local' / 'phone-cert.pem'))
                reader, writer = await asyncio.open_connection(address, sync.PORT, ssl=named, server_hostname=manager.hostname)
                try:
                    writer.write(f'GET /phone-pair HTTP/1.1\r\nHost: {manager.hostname}:{sync.PORT}\r\nConnection: close\r\n\r\n'.encode())
                    await writer.drain()
                    self.assertIn(b'200 OK', await reader.readline())
                    await reader.read()
                finally:
                    writer.close()
                    await writer.wait_closed()
            finally:
                await manager.stop()

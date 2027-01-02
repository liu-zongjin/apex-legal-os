"""Exercise the ASGI controller. The optional TLS test binds only ephemeral loopback."""
import asyncio
import base64
import hashlib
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
from zipfile import ZipFile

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


def judicial_content_samples():
    from backend.judicial_sms_parsing import INSTITUTION_TERMS, EVENT_TERMS
    corpus = [f'【{agency}】{event}通知' for agency in INSTITUTION_TERMS for event in EVENT_TERMS]
    corpus += [f'（2026）粤01民初1号{event}通知' for event in EVENT_TERMS]
    corpus += [f'【{agency}】来信通知' for agency in INSTITUTION_TERMS]
    corpus += [f'【{agency}】开庭验 \n\u200b证码 123456' for agency in INSTITUTION_TERMS]
    corpus += ['您的取件号为12368', '【模拟仲裁院】ＯＴＰ 123456', '（2026）粤01民初123号',
               '管理人通知召开债权人会议', '重整债 权 人 会 议', '投票表决债权人会议',
               '您的订单已送达', '（2026）粤01民初12368号送达', '【法院】开庭通知',
               '【12368】诉讼费缴费通知', '【电子送达平台】文书已发出', '转账12368元',
               '【模拟仲裁院】一次性密码 112233', '【模拟法院】请勿转发本消息']
    return corpus


class AndroidNoticeRules(unittest.TestCase):
    def test_content_vocabulary_matches_judicial_inbox(self):
        from backend.judicial_sms_parsing import INSTITUTION_TERMS, EVENT_TERMS
        policy = (Path(__file__).resolve().parents[1] /
                  'phone-companion/android/app/src/main/java/org/stella/notices/Policy.java').read_text(encoding='utf-8')
        for terms in (INSTITUTION_TERMS, EVENT_TERMS):
            self.assertIn('"' + '|'.join(terms) + '"', policy)

    @unittest.skipUnless(os.environ.get('STELLA_RUN_ANDROID_TESTS') == '1', 'requires JDK 17')
    def test_content_android_and_desktop_agree(self):
        import subprocess
        from backend import phone_sms
        root = Path(__file__).resolve().parents[1]
        corpus = judicial_content_samples()
        self.assertEqual(len(corpus), 320)
        expected = []
        for body in corpus:
            try:
                phone_sms.normalize(dict(sender='1060000', mode='auto_content', received_at='',
                                         body=body, id='content_sample_001'))
                expected.append('keep')
            except phone_sms.HTTPException as exc:
                self.assertEqual(exc.status_code, 422)
                expected.append('skip')
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(['javac','-encoding','UTF-8','-d',tmp,
                            str(root/'phone-companion/android/app/src/main/java/org/stella/notices/Policy.java'),
                            str(root/'tests/phone_sms_adapters/PolicyTest.java')], check=True)
            java = ['java','-cp',tmp,'org.stella.notices.PolicyTest']
            subprocess.run(java, check=True)
            result = subprocess.run([*java,'--corpus'], check=True, stdout=subprocess.PIPE,
                                    input=b''.join(base64.b64encode(v.encode())+b'\n' for v in corpus))
        self.assertEqual(result.stdout.decode().splitlines(), expected)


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
            instance.ip_fingerprint = ':'.join(['AB'] * 32)
            instance.fingerprint = 'name-cert' if self.name else instance.ip_fingerprint
            instance.server = SimpleNamespace(should_exit=False)
        self.enterContext(patch.object(sync.PhoneSync, 'listen', listen))
        self.enterContext(patch.object(sync.PhoneSync, 'running', property(lambda instance: bool(instance.server))))
        self.enterContext(patch.object(sync, 'qr_data_uri', lambda value: value))
        def shortcut_url(origin, probe=False, page=False):
            path = sync.phone_shortcut._path(probe, page)
            return path, origin + path
        self.enterContext(patch.object(sync.phone_shortcut, '_make_qr', shortcut_url))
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

    async def test_rejected_local_certificate_probe_is_not_offered_by_default(self):
        self.assertFalse((await self.desktop.get(sync.PREFIX+'status')).json()['sms'].get('probe_available'))
        self.assertEqual((await self.desktop.get(sync.PREFIX+'sms-probe-file')).status_code, 404)
        result = await self.desktop.post(sync.PREFIX+'sms-shortcut', json={'probe':True, 'apple':True})
        self.assertEqual(result.status_code, 409)
        self.assertFalse(self.manager.running or self.manager.shortcut.ticket or self.manager.enabled)

    async def test_script_free_check_is_scoped_to_live_test_ticket_and_never_authorizes(self):
        self.manager.shortcut_probe = True
        from backend import phone_shortcut as files
        local = await self.desktop.get(sync.PREFIX+'sms-probe-file')
        self.assertEqual(local.content, files.PROBE_FILE.read_bytes())
        with patch.object(files, 'PROBE_FILE', files.APPLE_FILE):
            self.assertEqual((await self.desktop.get(sync.PREFIX+'sms-probe-file')).status_code, 503)
        ticket = (await self.action('sms-shortcut', probe=True))['sms']['shortcut']
        self.assertFalse(ticket['checked'] or ticket['apple'] or ticket['inbox'])
        path = urlsplit(ticket['qr']).path
        self.assertTrue(path.startswith(files.PREFIX + 'test-'))
        body = files.PROBE_BODY
        self.assertEqual((await self.phone.post(path, content=body)).status_code, 403)
        self.phone.headers.pop('Origin')
        self.assertEqual((await self.phone.head(path)).status_code, 200)
        self.assertEqual((await self.phone.get(path)).content, local.content)
        for url, data, headers in [(path, b'', {}), (path, body + b'1', {}), (path, b'X', {}),
                                   (path + '?other', body, {}), (path, body, {'Sec-Fetch-Site':'cross-site'}),
                                   (path, body, {'Host':'invalid.local:18867'})]:
            self.assertGreaterEqual((await self.phone.post(url, content=data, headers=headers)).status_code, 400)
        outside = self.client(self.manager.gateway, PHONE, '192.168.4.15')
        outside.headers.pop('Origin')
        self.assertEqual((await outside.post(path, content=body)).status_code, 403)
        self.assertFalse(self.manager.shortcut.ticket['checked'])
        async def chunks():
            yield body[:3]
            yield body[3:]
        reply = await self.phone.post(path, content=chunks())
        self.assertEqual(reply.text, 'STELLA-OK-' + path[len(files.PREFIX + 'test-'):-len('.shortcut')])
        self.assertEqual(reply.headers['cache-control'], 'no-store')
        self.assertNotIn('set-cookie', reply.headers)
        state = (await self.desktop.get(sync.PREFIX+'status')).json()
        self.assertTrue(state['sms']['shortcut']['checked'])
        self.assertFalse(state['enabled'] or state['running'] or state['devices'] or state['sms']['devices'])
        self.assertFalse(self.manager.sms.invite or self.manager.apple.listener or self.manager.path.exists())
        other = (await self.action('sms-shortcut', apple=True))['sms']['shortcut']
        for url in (path, other['qr']):
            self.assertGreaterEqual((await self.phone.post(url, content=body)).status_code, 400)
        fresh = (await self.action('sms-shortcut', probe=True))['sms']['shortcut']
        self.assertFalse(fresh['checked'])
        self.now += 121
        self.assertEqual((await self.phone.post(fresh['qr'], content=body)).status_code, 404)
        await self.action('sms-shortcut-close')
        self.assertFalse(self.manager.running)

    async def test_apple_27_ticket_serves_only_verified_workflow_and_cannot_grant_sms(self):
        from backend import phone_shortcut
        file = await self.desktop.get(sync.PREFIX+'sms-apple-file')
        self.assertEqual(file.content, phone_shortcut.APPLE_FILE.read_bytes())
        sms = (await self.action('sms-shortcut',apple=True))['sms']
        self.assertTrue(sms['apple_scanner'])
        ticket = sms['shortcut']
        self.assertTrue(ticket['apple'])
        self.assertFalse(ticket['inbox'])
        self.phone.headers.pop('Origin')
        path = urlsplit(ticket['qr']).path
        self.assertNotIn('.shortcut', path)
        self.assertFalse(ticket['can_switch'])
        self.assertFalse(ticket['opened'] or ticket['downloaded'])
        page = await self.phone.get(path)
        self.assertIn('下载「Stella 司法收件」', page.text)
        self.assertIn('打开扫码', page.text)
        self.assertIn(f'href="{path}.shortcut"', page.text)
        self.assertEqual((await self.phone.get(path + '.shortcut')).content, file.content)
        self.assertFalse(self.manager.enabled or self.manager.sms.devices or self.manager.sms.invite)
        self.assertIsNone(self.manager.apple.listener)
        await self.action('sms-shortcut-close')
        self.assertIsNone(self.manager.shortcut.ticket)
        with patch.object(phone_shortcut,'APPLE_FILE',phone_shortcut.INBOX_FILE):
            self.assertEqual((await self.desktop.get(sync.PREFIX+'sms-apple-file')).status_code,503)

    async def test_apple_repair_file_download_is_not_a_grant_or_a_connection(self):
        from backend import phone_shortcut
        file = await self.desktop.get(sync.PREFIX+'sms-repair-file')
        self.assertEqual(file.content, phone_shortcut.REPAIR_FILE.read_bytes())
        self.assertIn('StellaRepair.shortcut', file.headers['content-disposition'])
        for data in ({'repair': True}, {'apple': True, 'repair': 'true'}, {'use_ip':True},
                     {'apple':True,'use_ip':'true'}, {'apple':True,'use_ip':True,'host':'other.local'},
                     {'apple':True,'use_ip':True,'inbox':True},
                     {'apple': True, 'repair': True, 'probe': True}):
            res = await self.desktop.post(sync.PREFIX+'sms-shortcut', json=data)
            self.assertEqual(res.status_code, 400)
        ticket = (await self.action('sms-shortcut', apple=True, repair=True))['sms']['shortcut']
        self.assertTrue(ticket['apple'] and ticket['repair'])
        self.phone.headers.pop('Origin')
        path = urlsplit(ticket['qr']).path
        head = await self.phone.head(path)
        self.assertEqual(head.status_code, 200)
        self.assertFalse(head.content or self.manager.shortcut.ticket['opened'])
        page = await self.phone.get(path)
        self.assertIn('text/html', page.headers['content-type'])
        self.assertIn('no-store', page.headers['cache-control'])
        self.assertEqual(page.headers['referrer-policy'], 'no-referrer')
        self.assertIn("default-src 'none'", page.headers['content-security-policy'])
        self.assertNotIn('set-cookie', page.headers)
        self.assertNotIn('<script', page.text)
        self.assertIn('下载「Stella 重新连接」', page.text)
        self.assertIn(f'href="{path}.shortcut"', page.text)
        path += '.shortcut'
        self.assertEqual((await self.phone.head(path)).status_code, 200)
        status = (await self.desktop.get(sync.PREFIX+'status')).json()['sms']['shortcut']
        self.assertTrue(status['opened'])
        self.assertFalse(status['downloaded'])
        self.assertEqual((await self.phone.get(path)).content, file.content)
        self.assertTrue(self.manager.shortcut.ticket['downloaded'])
        self.assertEqual((await self.phone.post(path, content=b'PAIR')).status_code, 403)
        self.assertFalse(self.manager.enabled or self.manager.sms.devices or self.manager.sms.invite)
        self.assertIsNone(self.manager.apple.listener)
        with patch.object(phone_shortcut, 'REPAIR_FILE', phone_shortcut.APPLE_FILE):
            self.assertEqual((await self.desktop.get(sync.PREFIX+'sms-repair-file')).status_code, 503)
            self.assertEqual((await self.phone.get(path)).status_code, 503)
        await self.action('sms-shortcut-close')
        self.assertFalse(self.manager.running)

    async def test_apple_qr_preserves_name_and_switches_only_to_current_lan_without_grants(self):
        self.name = 'test-laptop-01.local'
        origin = f'https://{self.name}:{sync.PORT}'
        self.assertGreater(len(origin + sync.phone_shortcut._path()), 84)
        named = self.client(self.manager.gateway, origin, '192.168.23.22')
        named.headers.pop('Origin')
        self.phone.headers.pop('Origin')
        first = (await self.action('sms-shortcut', apple=True, repair=True))['sms']['shortcut']
        self.assertTrue(first['can_switch'] and not first['using_ip'])
        self.assertEqual(urlsplit(first['qr']).hostname, self.name)
        page = urlsplit(first['qr']).path
        for path in (page, page + '.shortcut'):
            self.assertEqual((await named.get(path+'?q=1')).status_code, 404)
            self.assertEqual((await named.get(path.replace('/shortcut/', '/%73hortcut/'))).status_code, 404)
            self.assertEqual((await named.get(path, headers={'Origin':'https://other.local'})).status_code, 403)
            self.assertEqual((await self.phone.get(path)).status_code, 404)
        self.assertFalse(self.manager.shortcut.ticket['opened'] or self.manager.shortcut.ticket['downloaded'])
        self.assertIn('Stella 重新连接', (await named.get(page)).text)
        other = (await self.action('sms-shortcut', apple=True, repair=True, use_ip=True))['sms']['shortcut']
        self.assertTrue(other['repair'] and other['can_switch'] and other['using_ip'])
        self.assertEqual(urlsplit(other['qr']).hostname, IP)
        for path in (page, page + '.shortcut'):
            expired = await named.get(path, headers={'Accept': 'text/html'})
            self.assertEqual(expired.status_code, 404)
            self.assertIn('这个码已失效', expired.text)
            self.assertNotIn('href=', expired.text)
        self.assertIn('Stella 重新连接', (await self.phone.get(other['qr'])).text)
        self.assertEqual((await self.phone.get(other['qr']+'.shortcut')).content,
                         sync.phone_shortcut.REPAIR_FILE.read_bytes())
        again = (await self.action('sms-shortcut', apple=True, repair=True, use_ip=False))['sms']['shortcut']
        self.assertEqual(urlsplit(again['qr']).hostname, self.name)
        self.assertNotEqual(again['qr'], first['qr'])
        self.assertFalse(again['opened'] or again['downloaded'])
        self.now += sync.phone_shortcut.TTL
        for suffix in ('', '.shortcut'):
            self.assertEqual((await named.get(again['qr'] + suffix)).status_code, 404)
        self.assertFalse(self.manager.enabled or self.manager.sms.devices or self.manager.sms.invite)
        await self.action('sms-shortcut-close')

    async def test_apple_temporary_download_stops_on_wifi_change_and_can_reopen(self):
        self.name = 'test-laptop-01.local'
        old = (await self.action('sms-shortcut', apple=True))['sms']['shortcut']
        self.assertTrue(self.manager.watcher and self.manager.running)
        self.networks = {'192.168.24.11': ipaddress.ip_network('192.168.24.0/24')}
        with patch.object(sync, 'lan_addresses', return_value=self.networks):
            await self.manager.follow_network()
            self.assertFalse(self.manager.running or self.manager.shortcut.ticket or self.manager.enabled)
            fresh = (await self.action('sms-shortcut', apple=True))['sms']['shortcut']
            self.assertNotEqual(fresh['qr'], old['qr'])
            self.assertEqual(urlsplit(fresh['qr']).hostname, self.name)
            self.assertEqual(self.manager.ip, '192.168.24.11')
        await self.action('sms-shortcut-close')
        self.assertFalse(self.manager.running or self.manager.sms.devices)

    async def test_script_free_probe_refresh_during_delivery_does_not_resume_a_paused_device(self):
        self.manager.shortcut_probe = True
        identity = await self.pair(self.phone)
        await self.action('disable')
        before = self.manager.path.read_bytes()
        old = (await self.action('sms-shortcut', probe=True))['sms']['shortcut']
        self.phone.headers.pop('Origin')
        body = sync.phone_shortcut.PROBE_BODY

        async def refresh_between_chunks():
            yield body[:5]
            await self.action('sms-shortcut', probe=True)
            yield body[5:]

        old_reply = await self.phone.post(old['qr'], content=refresh_between_chunks())
        self.assertEqual(old_reply.status_code, 404)
        self.assertFalse(self.manager.shortcut.ticket['checked'])
        self.assertEqual((await self.phone.post(self.manager.shortcut.ticket['path'], content=body)).status_code, 200)
        self.assertEqual((await self.phone.get(CASES)).status_code, 403)
        self.assertFalse(self.manager.enabled or self.manager.apple.listener)
        self.assertIn(identity, self.manager.devices)
        await self.action('sms-shortcut-close')
        self.assertFalse(self.manager.running)
        self.assertEqual(before, self.manager.path.read_bytes())

    def android_package(self):
        apk = sync.phone_android
        body = b'PK\x03\x04synthetic package'
        path = self.runtime / apk.RELATIVE
        path.parent.mkdir(parents=True)
        path.write_bytes(body)
        self.enterContext(patch.multiple(apk, ROOT=self.runtime, LENGTH=len(body), SHA256=hashlib.sha256(body).hexdigest()))

        def encode(make_path, origin, width):
            path = make_path()
            return path, origin + path
        self.enterContext(patch.object(sync.phone_shortcut, 'verified_qr', encode))
        return path, body

    async def test_android_bluetooth_chooser_offline_has_only_one_pinned_file_and_no_grant(self):
        apk = sync.phone_android
        _, body = self.android_package()
        self.networks.clear()
        route = sync.PREFIX+'sms-android-bluetooth'
        with patch.object(apk, 'sys', SimpleNamespace(platform='darwin')), \
                patch.object(apk.subprocess, 'run') as launch:
            for header in ({'Origin':'https://example.invalid'}, {'X-Stella-Desktop':'0'}):
                self.assertEqual((await self.desktop.post(route, json={}, headers=header)).status_code, 403)
            for args in ({'file':'other.apk'}, {'device':'other'}, {'ip':IP}):
                self.assertEqual((await self.desktop.post(route, json=args)).status_code, 400)
            self.assertNotEqual((await self.desktop.get(route)).status_code, 200)
            launch.assert_not_called()
            result = await self.action('sms-android-bluetooth')
            self.assertTrue(result['sms']['bluetooth_install'])
            self.assertFalse(result['enabled'] or self.manager.running or self.manager.path.exists())
            self.assertFalse(result['pairing'] or result['sms']['pairing'] or self.manager.shortcut.ticket)
            args, = launch.call_args.args
            self.assertEqual(args[:3], ['/usr/bin/open','-a',apk.MAC_EXCHANGE])
            staged = Path(args[3])
            self.assertEqual(staged.name, apk.ARCHIVE)
            self.assertNotIn(str(staged.parent), json.dumps(result))
            with ZipFile(staged) as archive:
                self.assertEqual(archive.namelist(), [apk.NAME])
                self.assertEqual(archive.read(apk.NAME), body)
            await self.manager.shutdown()
            self.assertFalse(staged.exists())

    async def test_android_system_picker_fails_closed_and_does_not_change_other_grants(self):
        apk = sync.phone_android
        package, body = self.android_package()
        identity = await self.pair(self.phone)
        route = sync.PREFIX+'sms-android-bluetooth'
        before = self.manager.path.read_bytes()
        old = (await self.action('sms-android'))['sms']['android']
        with patch.object(apk, '_picker', return_value=None) as picker:
            self.assertEqual((await self.phone.post(route,json={})).status_code, 403)
            picker.assert_not_called()
            await self.action('sms-android-bluetooth')
            self.assertTrue(self.manager.enabled and self.manager.running)
            self.assertEqual((await self.phone.get(old['qr'])).status_code, 404)
            picker.side_effect = OSError('unavailable')
            self.assertEqual((await self.desktop.post(route, json={})).status_code, 503)
            self.assertIsNone(self.manager.android_installer.folder)
            package.write_bytes(body[:-1]+b'X')
            picker.reset_mock()
            self.assertEqual((await self.desktop.post(route, json={})).status_code, 503)
            picker.assert_not_called()
        self.assertIn(identity,self.manager.devices)
        self.assertEqual(self.manager.path.read_bytes(),before)
        self.assertFalse(self.manager.sms.invite or self.manager.sms.devices)

    async def test_android_windows_chooser_uses_fixed_system_executable_and_staged_archive(self):
        import ctypes
        apk = sync.phone_android
        self.android_package()
        def system_folder(buffer, length):
            buffer.value = r'C:\Windows\System32'
            return len(buffer.value)
        libs = SimpleNamespace(kernel32=SimpleNamespace(GetSystemDirectoryW=system_folder))
        with patch.object(apk,'sys',SimpleNamespace(platform='win32')), \
                patch.object(ctypes,'windll',libs,create=True), patch.object(apk.subprocess,'Popen') as launch:
            launch.return_value.poll.return_value = None
            await self.action('sms-android-bluetooth')
            command, = launch.call_args.args
            self.assertEqual(command[0], str(Path(r'C:\Windows\System32')/'fsquirt.exe'))
            self.assertEqual(len(command),2)
            self.assertEqual(Path(command[1]).name,apk.ARCHIVE)
            self.assertFalse(launch.call_args.kwargs.get('shell'))
            self.assertEqual((await self.desktop.post(sync.PREFIX+'sms-android-bluetooth', json={})).status_code,503)
            launch.assert_called_once()
        self.manager.android_installer.close()

    async def test_android_download_never_creates_a_grant_and_swaps_to_a_native_invitation(self):
        _, body = self.android_package()
        route = sync.PREFIX + 'sms-android-file'
        local = await self.desktop.get(route)
        self.assertEqual(local.content, body)
        self.assertFalse(self.manager.running)
        self.assertEqual((await self.desktop.get(route, headers={'X-Stella-Desktop': '0'})).status_code, 403)
        self.assertEqual((await self.desktop.post(sync.PREFIX+'sms-android', json={'path':'other'})).status_code, 400)
        old = (await self.action('sms-android'))['sms']['android']
        state = await self.action('sms-android')
        ticket = state['sms']['android']
        self.assertFalse(state['enabled'] or state['running'] or self.manager.path.exists())
        self.assertFalse(state['pairing'] or state['sms']['pairing'] or state['sms']['shortcut'])
        self.assertEqual(set(ticket), {'qr', 'expires_at', 'attempt', 'downloaded'})
        self.assertEqual(ticket['expires_at'], self.now+120)
        self.assertTrue(ticket['qr'].startswith(PHONE + sync.phone_android.PREFIX))
        path = urlsplit(ticket['qr']).path
        self.assertRegex(path, r'^/phone-sms/android/[a-zA-Z0-9_-]{24}\.apk$')
        self.assertEqual(ticket['qr'], PHONE+path)
        self.phone.headers.pop('Origin')
        await self.action('sms-shortcut-close')
        await self.action('sms-android-close', attempt=old['attempt'])
        for blocked in (old['qr'], path+'?file=other', path[:-4], route, '/phone-pair', '/phone-sms', CASES):
            self.assertNotEqual((await self.phone.get(blocked)).status_code, 200)
        self.assertNotEqual((await self.phone.post(path, json={})).status_code, 200)
        other = self.client(self.manager.gateway, PHONE, '192.168.10.34')
        self.assertEqual((await other.get(path)).status_code, 403)
        self.assertEqual((await self.phone.get(path, headers={'Origin':'https://example.invalid'})).status_code, 403)
        head = await self.phone.head(path)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.content, b'')
        self.assertEqual(int(head.headers['content-length']), len(body))
        self.assertFalse(self.manager.shortcut.ticket['downloaded'])
        file = await self.phone.get(path)
        self.assertEqual(file.content, body)
        self.assertEqual(file.headers['content-type'], sync.phone_android.MIME)
        self.assertIn('no-store', file.headers['cache-control'])
        self.assertIn(sync.phone_android.NAME, file.headers['content-disposition'])
        self.assertTrue(self.manager.shortcut.ticket['downloaded'])
        self.assertFalse(self.phone.cookies or self.manager.devices or self.manager.sms.devices or self.manager.enabled)
        self.assertFalse(self.manager.path.exists() or self.manager.sms.invite)
        state = await self.action('sms-pair', automatic=True)
        self.assertTrue(state['sms']['pairing']['qr'].startswith('STELLA-SMS-1|'))
        self.assertNotIn('android', state['sms'])
        self.assertIsNone(state['pairing'])
        self.assertEqual((await self.phone.get(path)).status_code, 404)
        self.assertIsNone(self.manager.shortcut.timer)

    async def test_android_back_to_install_only_invalidates_that_invitation(self):
        identity = await self.pair(self.phone)
        self.manager.ip_fingerprint = ':'.join(['AB'] * 32)
        first = (await self.action('sms-pair', ip=IP, automatic=True))['sms']['pairing']
        new = (await self.action('sms-pair', ip=IP, automatic=True))['sms']['pairing']
        close = 'sms-android-pair-close'
        for args in ({}, {'attempt': first['attempt']}):
            self.assertEqual((await self.action(close, **args))['sms']['pairing'], new)
        self.assertIsNone((await self.action(close, attempt=new['attempt']))['sms']['pairing'])
        self.assertIsNone(self.manager.sms.invite)
        manual = (await self.action('sms-pair'))['sms']['pairing']
        self.assertEqual((await self.action(close, attempt=new['attempt']))['sms']['pairing'], manual)
        self.assertIn(identity, self.manager.devices)
        self.assertFalse(self.manager.sms.devices)

    async def test_android_installer_rechecks_on_read_and_rejects_missing_or_linked_files(self):
        path, body = self.android_package()
        ticket = (await self.action('sms-android'))['sms']['android']
        path.write_bytes(body[:-1]+b'X')
        self.assertEqual((await self.phone.get(ticket['qr'])).status_code, 503)
        self.assertFalse(self.manager.shortcut.ticket['downloaded'])
        self.assertEqual((await self.desktop.get(sync.PREFIX+'sms-android-file')).status_code, 503)
        for state in ('changed', 'absent', 'link'):
            if state == 'absent':
                path.unlink()
            if state == 'link':
                if os.name == 'nt':
                    break
                substitute = self.runtime/'other.apk'
                substitute.write_bytes(body)
                path.symlink_to(substitute)
            failed = await self.desktop.post(sync.PREFIX+'sms-android', json={})
            self.assertEqual(failed.status_code, 503)
            self.assertFalse(self.manager.running or self.manager.shortcut.ticket)
        self.assertTrue((await self.action('sms-pair', automatic=True))['enabled'])

    async def test_android_download_does_not_resume_old_grants_or_survive_network_change(self):
        self.android_package()
        device = await self.pair(self.phone)
        await self.action('disable')
        before = self.manager.path.read_bytes()
        ticket = (await self.action('sms-android'))['sms']['android']
        self.assertEqual((await self.phone.get(ticket['qr'])).status_code, 200)
        self.assertEqual((await self.phone.get(CASES)).status_code, 403)
        self.assertEqual((await self.desktop.post(sync.PREFIX+'sms-pair',json={'automatic':True})).status_code, 409)
        self.now += 120
        self.assertEqual((await self.phone.get(ticket['qr'])).status_code, 404)
        await self.manager.shortcut._timeout(self.manager, self.manager.shortcut.ticket)
        self.assertFalse(self.manager.running)
        ticket = (await self.action('sms-android'))['sms']['android']
        await self.action('sms-android-close', attempt=ticket['attempt'])
        self.assertFalse(self.manager.running)
        await self.action('sms-android')
        self.networks.clear()
        status = (await self.desktop.get(sync.PREFIX+'status')).json()
        self.assertFalse(self.manager.running or status['enabled'] or status['addresses'])
        self.assertNotIn('android',status['sms'])
        self.assertEqual((await self.desktop.get(sync.PREFIX+'sms-android-file')).status_code, 200)
        self.assertIn(device, self.manager.devices)
        self.assertEqual(self.manager.path.read_bytes(), before)

    async def test_shortcut_download_is_temporary_read_only_and_grants_nothing(self):
        local = await self.desktop.get(sync.PREFIX+'sms-shortcut-file')
        self.assertEqual(local.status_code, 200)
        self.assertTrue(local.content.startswith(b'AEA1'))
        self.assertFalse(self.manager.running)
        state = await self.action('sms-shortcut')
        self.assertFalse(state['enabled'] or state['running'])
        self.assertFalse(self.manager.path.exists())
        self.assertIsNone(state['pairing'])
        self.assertIsNone(state['sms']['pairing'])
        trial = state['sms']['shortcut']
        self.assertEqual(trial['expires_at'], self.now+120)
        self.assertLessEqual(len(trial['qr']), 106)
        url = urlsplit(trial['qr'])
        self.assertEqual('https://' + url.netloc, PHONE)
        self.assertTrue(url.path.endswith('.shortcut'))
        self.assertFalse(url.query or url.fragment)
        self.phone.headers.pop('Origin')
        self.assertEqual((await self.phone.head(url.path)).status_code, 200)
        self.assertFalse((await self.action('sms-shortcut'))['sms']['shortcut']['downloaded'])
        self.assertNotEqual((await self.phone.get(url.path)).status_code, 200)
        trial = (await self.desktop.get(sync.PREFIX+'status')).json()['sms']['shortcut']
        path = urlsplit(trial['qr']).path
        for blocked in ('/phone-pair', '/phone-sms', '/phone-sms/status', CASES, sync.PREFIX+'status',
                        path.replace('.shortcut', '.txt'), path+'?file=other'):
            self.assertNotEqual((await self.phone.get(blocked)).status_code, 200, blocked)
        self.assertNotEqual((await self.phone.post(path, json={})).status_code, 200)
        for peer in ('192.168.4.15', '127.0.0.1'):
            other = self.client(self.manager.gateway, PHONE, peer)
            self.assertEqual((await other.get(path)).status_code, 403)
        self.assertEqual((await self.phone.get(path,headers={'Origin':'https://example.invalid'})).status_code, 403)
        download = await self.phone.get(path)
        self.assertEqual(download.content, local.content)
        self.assertIn('attachment', download.headers['content-disposition'])
        self.assertEqual(download.headers['cache-control'], 'no-store')
        self.assertNotIn('set-cookie', download.headers)
        status = (await self.desktop.get(sync.PREFIX+'status')).json()
        self.assertTrue(status['sms']['shortcut']['downloaded'])
        self.assertFalse(status['devices'] or status['sms']['devices'])
        self.now += 121
        self.assertNotEqual((await self.phone.get(path)).status_code, 200)
        self.assertIsNone((await self.desktop.get(sync.PREFIX+'status')).json()['sms']['shortcut'])
        await self.manager.shutdown()

    async def test_shortcut_invalid_file_and_timer_do_not_authorize_or_leak(self):
        from backend import phone_shortcut
        damaged = self.runtime / 'damaged.shortcut'
        with patch.object(phone_shortcut, 'FILE', damaged):
            self.assertEqual((await self.desktop.get(sync.PREFIX+'sms-shortcut-file')).status_code, 503)
            damaged.write_bytes(b'AEA1invalid')
            bad = await self.desktop.post(sync.PREFIX+'sms-shortcut', json={})
            self.assertEqual(bad.status_code, 503)
            self.assertFalse(self.manager.running)
        await self.action('sms-shortcut')
        link = self.manager.shortcut
        old = link.ticket
        await self.action('sms-shortcut')
        await link._timeout(self.manager, old)
        self.assertTrue(self.manager.running)
        self.assertIsNot(link.ticket, old)
        with patch.object(phone_shortcut, 'FILE', damaged):
            self.assertEqual((await self.phone.get(link.ticket['path'])).status_code, 503)
            self.assertFalse(link.ticket['downloaded'])
        self.assertEqual((await self.phone.get(link.ticket['path'])).status_code, 200)
        timer = link.timer
        await link._timeout(self.manager, link.ticket)
        self.assertTrue(timer.cancelled())
        self.assertFalse(self.manager.running or self.manager.enabled or link.ticket)
        self.assertFalse(self.manager.path.exists())
        for action, method in [('sms-shortcut-file', 'GET'), ('sms-shortcut', 'POST')]:
            with self.subTest(action=action):
                outsider = self.client(self.app, DESKTOP, '192.168.23.12', **{'X-Stella-Desktop': '1'})
                self.assertEqual((await outsider.request(method, sync.PREFIX+action)).status_code, 403)
                local = self.client(self.app, DESKTOP, '127.0.0.1')
                self.assertEqual((await local.request(method, sync.PREFIX+action)).status_code, 403)

    async def test_shortcut_host_binding_short_names_and_qr_failure(self):
        self.name = 'work-mac.local'
        state = await self.action('sms-shortcut')
        url = urlsplit(state['sms']['shortcut']['qr'])
        self.assertEqual(url.hostname, self.name)
        self.assertEqual((await self.phone.get(url.path)).status_code, 404)
        named = self.client(self.manager.gateway, 'https://'+url.netloc, '192.168.23.22')
        self.assertEqual((await named.get(url.path)).status_code, 200)
        await self.action('sms-shortcut-close')
        self.name = 'a' * 50 + '.local'
        state = await self.action('sms-shortcut')
        qr = state['sms']['shortcut']['qr']
        self.assertLessEqual(len(qr), 84)
        self.assertEqual(urlsplit(qr).hostname, IP)
        with patch.object(sync.phone_shortcut, '_make_qr', side_effect=RuntimeError('无法生成添加码')):
            result = await self.desktop.post(sync.PREFIX+'sms-shortcut', json={})
        self.assertEqual(result.status_code, 503)
        self.assertFalse(self.manager.running or self.manager.shortcut.ticket)
        self.assertIsNone(self.manager.shortcut.timer)
        self.assertFalse(self.manager.enabled)

    async def test_shortcut_encoder_unavailable_or_cancelled_closes_temporary_socket(self):
        # A partial OpenCV installation may import but lack an encoder.
        with patch.object(sync.phone_shortcut, '_make_qr', side_effect=AttributeError('QRCodeEncoder')):
            response = await self.desktop.post(sync.PREFIX+'sms-shortcut', json={})
        self.assertEqual(response.status_code, 503)
        self.assertIn('保存到电脑', response.json()['detail'])
        self.assertFalse(self.manager.running or self.manager.shortcut.timer)
        with patch.object(sync.phone_shortcut, '_make_qr', side_effect=asyncio.CancelledError()):
            with self.assertRaises(asyncio.CancelledError):
                await self.manager.shortcut.issue(self.manager)
        self.assertFalse(self.manager.running or self.manager.shortcut.ticket)
        await self.action('enable', ip=IP)
        with patch.object(sync.phone_shortcut, '_make_qr', side_effect=AttributeError('QRCodeEncoder')):
            response = await self.desktop.post(sync.PREFIX+'sms-shortcut', json={})
        self.assertEqual(response.status_code, 503)
        self.assertTrue(self.manager.running and self.manager.enabled)
        self.assertIsNotNone(self.manager.pairing)
        await self.manager.shutdown()

    async def test_shortcut_does_not_resume_paused_or_replace_active_grants(self):
        identity = await self.pair(self.phone)
        other = await self.action('sms-pair', ip=IP, automatic=True)
        issued = await self.action('sms-shortcut')
        self.assertEqual(issued['sms']['pairing'], other['sms']['pairing'])
        path = urlsplit(issued['sms']['shortcut']['qr']).path
        self.assertEqual((await self.phone.get(path)).status_code, 200)
        self.assertEqual((await self.phone.get(CASES)).status_code, 200)
        await self.action('disable')
        paused = await self.action('sms-shortcut')
        self.assertFalse(paused['enabled'])
        self.assertNotEqual((await self.phone.get(path)).status_code, 200)
        self.assertEqual((await self.phone.get(CASES)).status_code, 403)
        self.assertIn(identity, self.manager.devices)
        await self.action('sms-shortcut-close')
        self.assertFalse(self.manager.running)
        await self.action('enable', ip=IP)
        self.assertEqual((await self.phone.get(CASES)).status_code, 200)
        await self.action('sms-shortcut')
        await self.action('sms-shortcut-close')
        self.assertTrue(self.manager.running)
        self.assertEqual((await self.phone.get(CASES)).status_code, 200)
        await self.manager.shutdown()

    def read_iphone_code(self, image, prefix='SIP1|'):
        import cv2
        import numpy
        png = base64.b64decode(image.split(',',1)[1],validate=True)
        raw = cv2.imdecode(numpy.frombuffer(png,numpy.uint8),cv2.IMREAD_GRAYSCALE)
        shown = cv2.resize(raw,(240,240),interpolation=cv2.INTER_NEAREST)
        code = cv2.QRCodeDetector().detectAndDecode(shown)[0]
        self.assertTrue(code.startswith(prefix))
        self.assertLessEqual(len(code),98)
        return code

    async def test_iphone_inline_outbox_through_real_gateway(self):
        import runpy
        import sqlite3
        from backend import phone_sms, judicial_inbox

        def db():
            return sqlite3.connect(self.runtime / 'queue.sqlite')

        def messages():
            with db() as conn:
                return conn.execute('SELECT raw_body FROM case_manager_judicial_messages ORDER BY id').fetchall()

        judicial_inbox._ensure_schema(db)
        self.app.state.save_phone_sms = lambda *args: phone_sms.save(db, *args)
        native = self.client(self.manager.gateway, PHONE, '192.168.23.24')
        native.headers.pop('Origin')
        root = Path(__file__).resolve().parents[1]
        source = runpy.run_path(str(root / 'phone-companion/shortcuts/build_inbox.py'))['source']()
        proc = await asyncio.create_subprocess_exec('node',str(root / 'tests/phone_sms_adapters/iphone.cjs'),
                                                    stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
                                                    limit=150000)
        async def finish():
            proc.stdin.close()
            if proc.returncode is None:
                proc.terminate()
            await proc.wait()
        self.addAsyncCleanup(finish)

        def write(value):
            proc.stdin.write(json.dumps(value).encode() + b'\n')
        write(dict(source=source))
        captured = []

        async def run(value, *, offline=False, lose=False, stale=False):
            write(dict(input=value))
            while True:
                line = await asyncio.wait_for(proc.stdout.readline(),5)
                self.assertTrue(line)
                obj = json.loads(line)
                if 'wire' not in obj:
                    for raw in obj['files']:
                        self.assertEqual(set(json.loads(raw)), {'box','peer'})
                        self.assertNotIn('模拟',raw)
                    return obj
                wire = obj['wire']
                self.assertEqual(set(wire), {'box','peer'})
                if offline:
                    write(None)
                    continue
                resp = await native.post('/phone-sms/iphone',headers={'X-Stella-SMS':'send-v1'},json=wire)
                out = dict(code=resp.status_code,body=resp.json())
                captured.append(out)
                write(None if lose else captured[0] if stale else out)

        def sms(text, sender='12368'):
            return 'sms|'+'|'.join(base64.b64encode(x.encode()).decode() for x in (sender,text))
        self.assertEqual((await run('retry'))['result'],'scan')
        invite = (await self.action('sms-pair', automatic=True, iphone=True))['sms']['pairing']
        self.assertIn('已确认连接',(await run('pair|'+self.read_iphone_code(invite['qr'])))['result'])
        first = '【模拟法院】开庭通知\n请准时到庭'
        second = '【模拟法院】送达通知，案号（模拟）2026-23'
        for invalid in (sms(first, '10086'),sms(first, ''),sms(first+'验\u200b证码001'),sms('个人信息')):
            rejected = await run(invalid)
            self.assertEqual(rejected['files'],[])
            self.assertEqual(rejected['attempts'],2)
        one = await run(sms(first),offline=True)
        self.assertEqual(len(one['files']),1)
        self.assertEqual(messages(),[])
        self.assertEqual((await run('retry',offline=True))['files'],one['files'])
        two = await run(sms(second),lose=True)
        self.assertEqual(len(two['files']),2)
        self.assertEqual(messages(),[(first,)])
        self.assertEqual((await run('retry',stale=True))['files'],two['files'])
        self.assertEqual((await run('retry'))['files'],[])
        self.assertEqual(messages(),[(first,),(second,)])
        self.assertEqual((await run(sms(first+'（另案）')))['files'],[])
        self.assertEqual(len(messages()),3)
        await self.action('disable')
        self.assertEqual(len((await run(sms(second+'（另案）')))['files']),1)
        await self.action('enable')
        self.assertEqual((await run('retry'))['files'],[])
        self.assertEqual(len(messages()),4)
        bundle = ['【模拟法院】开庭通知，模拟案号 %02d' % n for n in range(20)]
        for i, body in enumerate(bundle):
            queued = await run(sms(body),offline=True)
            self.assertEqual(len(queued['files']),i+1)
            unrelated = sms(body+'，请保密，验证码 1234') if i%2 else sms('个人购物信息%d' % i)
            self.assertEqual((await run(unrelated,offline=True))['files'],queued['files'])
        self.assertEqual(len(messages()),4)
        self.assertEqual(len((await run('retry',lose=True))['files']),20)
        self.assertEqual((await run('retry'))['files'],[])
        self.assertCountEqual([x[0] for x in messages()[4:]],bundle)
        key = next(iter(self.manager.sms.devices))
        await self.action('sms-revoke',id=key)
        self.assertEqual(len((await run(sms(first)))['files']),1)
        self.assertEqual(len(messages()),24)

    async def test_iphone_qr_long_lan_ip_cancel_and_expiry(self):
        address = '192.168.123.250'
        self.networks[address] = ipaddress.ip_network('192.168.123.0/24')
        status = await self.action('sms-pair', ip=address, automatic=True, iphone=True)
        first = self.read_iphone_code(status['sms']['pairing']['qr'])
        self.assertEqual(first.split('|')[1],address)
        self.assertIsNone((await self.action('sms-iphone-close'))['sms']['pairing'])
        status = await self.action('sms-pair', ip=address, automatic=True, iphone=True)
        second = self.read_iphone_code(status['sms']['pairing']['qr'])
        self.assertNotEqual(first,second)
        self.assertEqual(first.split('|')[2],second.split('|')[2])
        self.now += 121
        self.assertIsNone((await self.desktop.get(sync.PREFIX+'status')).json()['sms']['pairing'])
        self.assertFalse(self.manager.sms.devices)
        self.assertFalse(self.manager.devices)

    async def test_iphone_close_scopes_attempt_and_type_and_accepts_legacy_empty_body(self):
        with patch.object(self.manager.apple, 'start'):
            for apple in (True, False):
                action = 'sms-apple-pair' if apple else 'sms-pair'
                args = {} if apple else dict(ip=IP, automatic=True, iphone=True)
                old = (await self.action(action, **args))['sms']['pairing']
                new = (await self.action(action, **args))['sms']['pairing']
                attempt = new['attempt']
                for wrong in (dict(attempt=old['attempt'], apple=apple),
                              dict(attempt=attempt, apple=not apple),
                              dict(attempt=attempt, apple=int(apple)), dict(attempt=attempt),
                              dict(attempt=None, apple=apple), dict(apple=apple)):
                    result = await self.action('sms-iphone-close', **wrong)
                    self.assertEqual(result['sms']['pairing'], new)
                closed = await self.action('sms-iphone-close', attempt=attempt, apple=apple)
                self.assertIsNone(closed['sms']['pairing'])
            await self.action('sms-apple-pair')
            self.assertIsNone((await self.action('sms-iphone-close'))['sms']['pairing'])
        self.assertFalse(self.manager.sms.devices or self.manager.devices)

    async def test_apple_pending_status_and_listener_retry_are_desktop_only(self):
        await self.pair(self.phone)
        m = self.manager
        device = dict(id='pending', apple_digest=sync._digest('fixture'), attempt='pending-try',
                      automatic=True, native=True, created_at=self.now)
        m.sms.devices[device['id']] = device.copy()
        m.apple.failed = True
        path = sync.PREFIX + 'sms-apple-retry'
        with patch.object(m.apple, 'start', side_effect=[OSError('busy'), None]) as start:
            self.phone.headers['X-Stella-Desktop'] = '1'
            browser = self.client(self.app, DESKTOP, '127.0.0.1')
            remote = self.client(self.app, DESKTOP, '192.168.23.22', **{'X-Stella-Desktop': '1'})
            for client in (self.phone, browser, remote):
                status = await client.get(sync.PREFIX + 'status')
                self.assertEqual(status.status_code, 403)
                self.assertNotIn('pending_attempt', status.text)
                self.assertEqual((await client.post(path, json={})).status_code, 403)
            self.assertEqual((await self.desktop.get(path)).status_code, 404)
            # Polling alone must not retry, nor should a click when paused or offline.
            status = (await self.desktop.get(sync.PREFIX + 'status')).json()['sms']
            self.assertEqual(status['devices'][0]['pending_attempt'], device['attempt'])
            self.assertFalse(status['devices'][0]['fingerprint'])
            with patch.object(m, 'enabled', False):
                self.assertFalse((await self.action('sms-apple-retry'))['enabled'])
            with patch.object(m, 'server', None):
                self.assertFalse((await self.action('sms-apple-retry'))['running'])
            start.assert_not_awaited()
            self.assertTrue((await self.action('sms-apple-retry'))['sms']['apple_error'])
            self.assertNotIn('apple_error', (await self.action('sms-apple-retry'))['sms'])
            await self.action('sms-apple-retry')
            self.assertEqual(start.await_count, 2)
            self.assertEqual(start.await_args.args, (IP,))
        self.assertEqual(m.sms.devices, {device['id']:device})
        self.assertIsNone(m.sms.invite)
        self.assertIsNone(m.pairing)

    async def test_iphone_delivery_bound_to_invite_and_authenticated_receipt(self):
        import sqlite3
        from nacl.public import PrivateKey, PublicKey, Box
        from backend import phone_sms, judicial_inbox

        def db():
            return sqlite3.connect(self.runtime / 'iphone.sqlite')
        judicial_inbox._ensure_schema(db)
        self.app.state.save_phone_sms = lambda *args: phone_sms.save(db, *args)
        invite = (await self.action('sms-pair', automatic=True, iphone=True))['sms']['pairing']
        self.assertTrue(invite['iphone'])
        kind, ip, public, token = self.read_iphone_code(invite['qr']).split('|')
        self.assertEqual((kind, ip), ('SIP1', IP))
        self.assertNotIn(token, self.manager.path.read_text())
        native = self.client(self.manager.gateway, PHONE, '192.168.23.24')
        native.headers.pop('Origin')
        headers = {'X-Stella-SMS':'send-v1'}
        url = '/phone-sms/iphone'
        key = PrivateKey.generate()
        box = Box(key, PublicKey(base64.b64decode(public)))

        def pack(**msg):
            wire = box.encrypt(json.dumps(dict(v=1, **msg)).encode())
            return {'peer':base64.b64encode(bytes(key.public_key)).decode(),
                    'box':base64.b64encode(wire).decode()}

        async def post(data, code=200):
            resp = await native.post(url, headers=headers, json=data)
            self.assertEqual(resp.status_code, code, resp.text)
            if code != 200:
                return
            self.assertEqual(set(resp.json()), {'box'})
            reply = json.loads(box.decrypt(base64.b64decode(resp.json()['box'])))
            self.assertEqual(reply.pop('reply'), data['box'][:32])
            self.assertEqual(reply.pop('v'), 1)
            return reply

        request = pack(action='pair', token=token)
        self.assertEqual((await self.phone.post(url, headers=headers, json=request)).status_code, 403)
        self.assertEqual((await native.post('/phone-sms/pair', headers=headers, json={'token':token})).status_code, 401)
        auth = await post(request)
        await post(request, 401)
        self.assertNotIn('token', auth)
        self.assertEqual(auth['workspace'], self.manager.workspace)
        self.assertFalse(self.manager.devices)
        check = await post(pack(action='check', **auth))
        self.assertTrue(check['test'])
        cursor = (await self.desktop.get(CHANGES)).json()['revision']
        notice = dict(id='notice_00000000000001', sender='12368', received_at='', mode='auto',
                      body='【模拟法院】开庭通知，请携带材料')
        event = pack(action='send', **auth, notice=notice)
        await post(dict(event, box=event['box'][:-8]+'AAAAAAAA'), 401)
        await post(pack(action='send', **dict(auth, workspace='a'*32), notice=notice), 409)
        for changes in (dict(body='【模拟法院】开庭通知验 证 码 7890'), dict(sender='10086'), dict(mode='reviewed')):
            await post(pack(action='send', **auth, notice=dict(notice, **changes)), 422)
        ack = await post(event)
        self.assertEqual(ack['id'], notice['id'])
        self.assertTrue(ack['receipt'])
        self.assertEqual((await self.desktop.get(CHANGES, params={'since':cursor,'immediate':'1'})).json()['areas'], ['judicial'])
        self.assertEqual(await post(event), ack)
        await post(pack(action='send', **auth, notice=dict(notice, body=notice['body']+'异文')), 409)
        with db() as conn:
            self.assertEqual(conn.execute('SELECT sender,raw_body FROM case_manager_judicial_messages').fetchall(),
                             [('12368', notice['body'])])
        await self.action('sms-revoke', id=auth['device'])
        await post(event, 401)

    async def test_automatic_sms_invite_pin_and_desktop_refresh(self):
        from backend import phone_sms, judicial_inbox
        import sqlite3
        def db():
            return sqlite3.connect(self.runtime / 'automatic.sqlite')

        judicial_inbox._ensure_schema(db)
        self.app.state.save_phone_sms = lambda *args: phone_sms.save(db, *args)
        await self.pair(self.phone)
        self.manager.hostname = 'example.local'
        self.manager.fingerprint = 'name-cert'
        self.manager.ip_fingerprint = ':'.join(['AB'] * 32)
        state = await self.action('sms-pair', ip=IP, automatic=True)
        invite = state['sms']['pairing']
        prefix, packed, token = invite['qr'].split('|')
        raw = base64.urlsafe_b64decode(packed)
        host, pin = str(ipaddress.IPv4Address(raw[:4])), raw[4:].hex()
        self.assertLessEqual(len(invite['qr']),106)
        self.assertEqual((prefix, host, pin), ('STELLA-SMS-1', IP, 'ab' * 32))
        self.assertEqual(invite['pin_hint'], pin[:12])
        headers = {'X-Stella-SMS': 'send-v1'}
        pair = '/phone-sms/pair'
        self.assertEqual((await self.phone.post(pair, headers=headers, json={'token':token})).status_code, 401)
        native = self.client(self.manager.gateway, PHONE, '192.168.23.24')
        native.headers.pop('Origin')
        auth = (await native.post(pair, headers=headers, json={'token':token})).json()
        self.assertEqual((await native.post(pair, headers=headers, json={'token':token})).status_code, 401)
        headers.update({'X-Stella-SMS-Token':auth['token'], 'X-Stella-Device':auth['device'],
                        'X-Stella-Workspace':auth['workspace']})
        async def send(**kwargs):
            event = dict(id='automatic_notice_0001', sender='12368', received_at='', mode='auto',
                         body='【模拟法院】开庭通知，仅供测试')
            event.update(kwargs)
            return await native.post('/phone-sms/send', headers=headers, json=event)
        cursor = (await self.desktop.get(CHANGES)).json()['revision']
        self.assertEqual((await send(mode='reviewed')).status_code, 422)
        self.assertEqual((await send(sender='other')).status_code, 422)
        self.assertEqual((await send(body='【模拟法院】开庭通知验证码 000000')).status_code, 422)
        self.assertEqual((await self.desktop.get(CHANGES)).json()['revision'], cursor)
        waiting = asyncio.create_task(self.desktop.get(CHANGES, params={'since':cursor}))
        await asyncio.sleep(0)
        receipt = (await send()).json()
        change = (await asyncio.wait_for(waiting, 2)).json()
        self.assertEqual(change['areas'], ['judicial'])
        self.assertNotIn('通知', str(change))
        self.assertEqual((await self.phone.get(CHANGES, params={'since':cursor})).json()['areas'], [])
        self.assertEqual((await send()).json(), receipt)
        self.assertEqual((await self.desktop.get(CHANGES)).json()['revision'], change['revision'])
        samples = [
            ('10600000', '【模拟仲裁委员会】受理通知。'),
            ('+8613800000000', '（2026）粤01民初123号开庭通知。'),
            ('Office', '破产管理人将召开债权人会议。'),
            ('12368', '【模拟人民法院】送达通知。'),
        ]
        for i, (sender, body) in enumerate(samples):
            event = dict(mode='auto_content', sender=sender, body=body, id=f'android_content_{i:04d}',
                         received_at='2026-10-09T06:00:00Z')
            response = await send(**event)
            self.assertEqual(response.status_code, 200)
            self.assertEqual((await send(**event)).json(), response.json())
            self.assertEqual((await send(**dict(event, body=body+'变更'))).status_code, 409)
        for sender in ('12368', '10600000', 'Office'):
            for body in ('取件码12368', '个人消费通知', '您的案件进度', '【模拟法院】送达验\u200b证码 123456',
                         '【模拟仲裁院】ＯＴＰ 111111', '【模拟仲裁委员会】请勿转发'):
                self.assertEqual((await send(mode='auto_content', sender=sender, body=body)).status_code, 422)
        with db() as conn:
            rows = conn.execute("SELECT sender,raw_body,received_at FROM case_manager_judicial_messages ORDER BY id").fetchall()
            self.assertEqual([tuple(row) for row in rows[1:]], [(s,b,'2026-10-09 14:00:00') for s,b in samples])
        self.manager.sms.devices[auth['device']].pop('automatic')
        self.assertEqual((await send(mode='auto_content')).status_code, 422)
        await self.action('sms-revoke', id=auth['device'])
        self.assertEqual((await send()).status_code, 401)
        self.assertEqual((await send(mode='auto_content')).status_code, 401)

    async def test_native_sms_notice_batch_after_lost_receipts(self):
        from backend import phone_sms, judicial_inbox
        import sqlite3

        def db():
            return sqlite3.connect(self.runtime / 'batch.sqlite')

        judicial_inbox._ensure_schema(db)
        self.app.state.save_phone_sms = lambda *args: phone_sms.save(db, *args)
        state = await self.action('sms-pair', ip=IP, automatic=True)
        self.phone.headers.pop('Origin')
        headers = {'X-Stella-SMS': 'send-v1'}
        invitation = state['sms']['pairing']['qr'].split('|')[2]
        pair = await self.phone.post('/phone-sms/pair', headers=headers, json={'token': invitation})
        self.assertEqual(pair.status_code, 200)
        auth = pair.json()
        headers.update({'X-Stella-SMS-Token': auth['token'], 'X-Stella-Device': auth['device'],
                        'X-Stella-Workspace': auth['workspace']})

        async def deliver(event):
            return await self.phone.post('/phone-sms/send', headers=headers, json=event)

        for text in ('验\u200b证码', 'ＯＴＰ', 'Ｏ \u2060Ｔ Ｐ', 'Ｖerification\u200d Code'):
            notice = dict(id='blocked_notice_0001', sender='12368', mode='auto', received_at='',
                          body=f'【模拟法院】案件查询{text}123456')
            self.assertEqual((await deliver(notice)).status_code, 422)
        accepted = {}
        for i in range(40):
            if i < 20:
                text = f'【模拟人民法院】开庭通知，测试编号 {i}。'
            elif i < 30:
                text = f'个人购物记录，测试编号 {i}。'
            else:
                text = f'【模拟法院】案件查询验 证 码 {i}。'
            notice = dict(id=f'notification_batch_{i:03d}', sender='12368', body=text, received_at='', mode='auto')
            reply = await deliver(notice)
            if i < 20:
                self.assertEqual(reply.status_code, 200)
                accepted[text] = reply.json()['receipt']
                self.assertEqual((await deliver(notice)).json(), reply.json())
            else:
                self.assertEqual(reply.status_code, 422)
        self.assertEqual(len(set(accepted.values())), 20)
        with db() as conn:
            self.assertCountEqual([r[0] for r in conn.execute(
                "SELECT raw_body FROM case_manager_judicial_messages WHERE workflow_status='pending'")], accepted)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM case_manager_judicial_messages').fetchone()[0], 20)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM phone_sms_receipts').fetchone()[0], 20)

    async def test_sms_only_and_native_are_distinct_replayable_and_revocable(self):
        from backend import phone_sms, judicial_inbox
        import sqlite3
        def db():
            conn = sqlite3.connect(self.runtime / 'simulated.sqlite')
            conn.row_factory = sqlite3.Row
            return conn
        judicial_inbox._ensure_schema(db)
        self.app.state.save_phone_sms = lambda *args: phone_sms.save(db, *args)
        state = await self.action('sms-pair', ip=IP)
        self.assertFalse(state['devices'])
        self.assertTrue(state['running'])
        self.assertIsNone(state['pairing'])
        token = state['sms']['pairing']['qr'].split('#')[1]
        url = '/phone-sms/'
        headers = {'X-Stella-SMS': 'send-v1'}
        async def post(kind, data=None):
            return await self.phone.post(url + kind, headers=headers, json=data or {})
        page = await self.phone.get('/phone-sms')
        self.assertEqual(page.status_code, 200)
        self.assertIn("style-src 'self'", page.headers['content-security-policy'])
        for shared in ('color-theme.js', 'apex-design-tokens.css'):
            self.assertEqual((await self.phone.get('/static/' + shared)).status_code, 200)
        self.assertNotEqual((await self.phone.get('/static/case-manager.js')).status_code, 200)
        self.assertEqual((await self.phone.post(CONFIRM, json={'token':token})).status_code, 401)
        result = (await post('pair', {'token':token})).json()
        self.assertNotIn('token', result)
        self.assertNotIn(token, self.manager.path.read_text())
        self.assertEqual((await post('pair', {'token':token})).status_code, 401)
        self.assertNotEqual((await self.phone.get(CASES)).status_code, 200)
        self.assertEqual((await post('test')).status_code, 409)
        headers.update({'X-Stella-Device': result['device'], 'X-Stella-Workspace': result['workspace']})
        self.assertTrue((await post('test')).json()['test'])
        item = dict(id='test_notification_001', sender='12368', body='【模拟法院】您有开庭通知，请及时查看。', received_at='', mode='reviewed')
        self.assertEqual((await post('send', dict(item, body='个人购物记录'))).status_code, 422)
        self.assertEqual((await post('send', dict(item, body=item['body'] + '验 证 码'))).status_code, 422)
        self.assertEqual((await post('send', dict(item, mode='auto'))).status_code, 422)
        self.assertEqual((await post('send', dict(item, mode='auto_content'))).status_code, 422)
        self.assertEqual((await post('send', dict(item, received_at='invalid'))).status_code, 422)
        with patch.object(phone_sms, 'save', side_effect=OSError):
            self.assertEqual((await post('send', item)).status_code, 503)
        ack = (await post('send', item)).json()
        self.assertEqual(ack['id'], item['id'])
        self.assertEqual((await post('send', item)).json(), ack)
        self.assertEqual((await post('send', dict(item, body=item['body'] + '改期'))).status_code, 409)
        with db() as conn:
            rows = conn.execute('SELECT * FROM case_manager_judicial_messages').fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['workflow_status'], 'pending')
            self.assertEqual(rows[0]['received_at'], '')
            self.assertFalse(rows[0]['analyzed_at'])
            self.assertIsNone(rows[0]['matched_case_id'])
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM phone_sms_receipts').fetchone()[0], 1)
        await self.action('sms-revoke', id=result['device'])
        self.assertEqual((await post('send', item)).status_code, 401)
        token = (await self.action('sms-pair'))['sms']['pairing']['qr'].split('#')[1]
        self.phone.headers.pop('Origin')
        result = (await post('pair', {'token':token})).json()
        self.assertNotIn(result['token'], self.manager.path.read_text())
        headers.update({'X-Stella-SMS-Token': result['token'], 'X-Stella-Device': result['device']})
        item.update(mode='auto', received_at='2026-10-09T06:00:00Z')
        self.assertEqual((await post('send', item)).status_code, 422)
        self.assertEqual((await post('send', dict(item, mode='auto_content'))).status_code, 422)
        token = (await self.action('sms-pair', automatic=True))['sms']['pairing']['qr'].split('|')[2]
        result = (await post('pair', {'token':token})).json()
        headers.update({'X-Stella-SMS-Token': result['token'], 'X-Stella-Device': result['device']})
        self.assertEqual((await post('send', dict(item, sender='untrusted'))).status_code, 422)
        self.assertEqual((await post('send', item)).status_code, 200)
        with db() as conn:
            second = conn.execute('SELECT * FROM case_manager_judicial_messages ORDER BY id DESC LIMIT 1').fetchone()
            self.assertEqual(second['received_at'], '2026-10-09 14:00:00')
            self.assertIn('可能重复', second['extracted_json'])
        self.phone.headers['Origin'] = 'https://elsewhere.invalid'
        self.assertEqual((await post('send', item)).status_code, 403)
        self.phone.headers.pop('Origin')
        await self.action('duration', days=90)
        self.now += 91 * 86400
        self.manager.expire()
        self.assertEqual((await post('send', item)).status_code, 401)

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
        self.assertEqual(alternate['fingerprint'], self.manager.ip_fingerprint)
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
    async def test_native_shortcut_download_to_direct_pair_on_local_sockets(self):
        import asyncssh
        import sqlite3
        from backend import phone_apple, phone_sms, judicial_inbox
        from tests.test_apple_notices import frame

        address = '127.0.0.1'
        networks = {address: ipaddress.ip_network('127.0.0.0/8')}
        with tempfile.TemporaryDirectory() as directory, patch.object(sync, 'PORT', 0), \
                patch.object(phone_apple, 'PORT', 0), patch.object(sync, '_local_name', return_value=''), \
                patch.object(sync, 'lan_addresses', return_value=networks):
            def db():
                return sqlite3.connect(Path(directory) / 'inbox.sqlite')
            judicial_inbox._ensure_schema(db)
            app = FastAPI()
            app.state.save_phone_sms = lambda *args: phone_sms.save(db, *args)
            manager = sync.install_phone_sync(app, Path(directory), 19865)
            try:
                transport = httpx.ASGITransport(app=app, client=(address,54321))
                async with httpx.AsyncClient(transport=transport, base_url=DESKTOP,
                        headers={'X-Stella-Desktop':'1','Origin':DESKTOP}) as desktop:
                    before = await desktop.post(sync.PREFIX+'sms-shortcut',json={'apple':True})
                    self.assertEqual(before.status_code,200)
                    self.assertTrue(before.json()['sms']['shortcut']['apple'])
                    self.assertFalse(manager.enabled)
                    self.assertIsNone(manager.apple.listener)
                    issued = await desktop.post(sync.PREFIX+'sms-apple-pair',json={})
                    self.assertEqual(issued.status_code,200)
                    self.assertIsNone(issued.json()['sms']['shortcut'])
                    invite = issued.json()['sms']['pairing']
                    code = PhoneSyncTests.read_iphone_code(self,invite['qr'],'S27|')
                    _, host, ticket = code.split('|')
                    self.assertEqual(host,address)
                    public = phone_apple.host_key(manager.folder).convert_to_public()
                    self.assertEqual(invite['fingerprint'],public.get_fingerprint('sha256'))

                    async def send(password,line):
                        async with asyncssh.connect(host,manager.apple.listener.get_port(),
                                username='stella',password=password,client_keys=None,config=None,
                                agent_path=None,known_hosts=([public],[],[]),encoding=None,
                                connect_timeout=4,login_timeout=4) as conn:
                            result = await conn.run(phone_apple.COMMAND,input=(line+'\n').encode(),
                                                    timeout=4,check=True)
                            return result.stdout.decode()

                    # iOS can stop before SSH authentication. After the user
                    # returns from Settings, a refreshed QR must supersede the
                    # unconsumed one without creating another device or download.
                    refreshed = await desktop.post(sync.PREFIX+'sms-apple-pair',json={})
                    sms = refreshed.json()['sms']
                    self.assertFalse(sms['devices'] or sms['shortcut'])
                    self.assertNotEqual(invite['attempt'],sms['pairing']['attempt'])
                    invite = sms['pairing']
                    self.assertEqual(invite['fingerprint'],public.get_fingerprint('sha256'))
                    with self.assertRaises(asyncssh.PermissionDenied):
                        await send(ticket,'PAIR')
                    _, same_host, fresh_ticket = PhoneSyncTests.read_iphone_code(self,invite['qr'],'S27|').split('|')
                    self.assertEqual(same_host,host)
                    _, _, device, secret = (await send(fresh_ticket,'PAIR')).split('|')
                    async def status():
                        return (await desktop.get(sync.PREFIX+'status')).json()['sms']['devices'][0]
                    pending = await status()
                    self.assertIsNone(pending['confirmed'])
                    self.assertEqual(pending['pending_attempt'], invite['attempt'])
                    self.assertEqual(pending['fingerprint'], public.get_fingerprint('sha256'))
                    self.assertEqual(await send(secret,'CHECK|'+device),'READY|'+device)
                    linked = await status()
                    self.assertEqual(linked['confirmed'],invite['attempt'])
                    self.assertNotIn('pending_attempt', linked)
                    self.assertNotIn('fingerprint', linked)
                    self.assertFalse(linked['received'])
                    self.assertTrue((await send(secret,frame(device))).startswith('SAVED|'+device+'|'))
                    self.assertTrue((await status())['received'])
                    with db() as conn:
                        self.assertEqual(conn.execute('SELECT count(*) FROM case_manager_judicial_messages').fetchone()[0],1)
                    removed = await desktop.post(sync.PREFIX+'sms-revoke',json={'id':device})
                    self.assertEqual(removed.json()['sms']['devices'],[])
                    self.assertIsNone(manager.apple.listener)
            finally:
                await manager.shutdown()

    async def test_iphone_enrollment_notice_and_receipt_on_real_tls_and_restart(self):
        import sqlite3
        from nacl.public import Box, PrivateKey, PublicKey
        from backend import phone_sms, judicial_inbox
        address = '127.0.0.1'
        networks = {address: ipaddress.ip_network('127.0.0.0/8')}
        with tempfile.TemporaryDirectory() as directory, patch.object(sync, 'PORT', 0), \
                patch.object(sync, 'lan_addresses', return_value=networks), \
                patch.object(sync, '_local_name', return_value=''):
            def db():
                return sqlite3.connect(Path(directory) / 'inbox.sqlite')
            judicial_inbox._ensure_schema(db)
            app = FastAPI()
            app.state.save_phone_sms = lambda *args: phone_sms.save(db, *args)
            manager = sync.install_phone_sync(app, Path(directory), 19865)
            try:
                await manager.listen(address)
                sync.PORT = manager.server.servers[0].sockets[0].getsockname()[1]
                transport = httpx.ASGITransport(app=app,client=(address,54321))
                sslctx = ssl.create_default_context(cafile=str(manager.folder / 'phone-cert.pem'))
                async with httpx.AsyncClient(transport=transport,base_url=DESKTOP,
                        headers={'X-Stella-Desktop':'1','Origin':DESKTOP}) as desktop, \
                        httpx.AsyncClient(verify=sslctx,trust_env=False) as phone:
                    state = await desktop.post(sync.PREFIX+'sms-pair',json=dict(automatic=True,iphone=True))
                    invite = state.json()['sms']['pairing']
                    code = PhoneSyncTests.read_iphone_code(self,invite['qr'])
                    _, host, public, token = code.split('|')
                    self.assertEqual(host,address)
                    key = PrivateKey.generate()
                    box = Box(key,PublicKey(base64.b64decode(public)))
                    async def send(**fields):
                        wire = box.encrypt(json.dumps(dict(v=1,**fields)).encode())
                        response = await phone.post(manager.url+'/phone-sms/iphone',
                            headers={'X-Stella-SMS':'send-v1'},
                            json=dict(peer=base64.b64encode(bytes(key.public_key)).decode(),
                                      box=base64.b64encode(wire).decode()))
                        self.assertEqual(response.status_code,200,response.text)
                        self.assertFalse(phone.cookies)
                        reply = json.loads(box.decrypt(base64.b64decode(response.json()['box'])))
                        self.assertEqual(reply.pop('reply'),base64.b64encode(wire.nonce).decode())
                        self.assertEqual(reply.pop('v'),1)
                        return reply
                    auth = await send(action='pair',token=token)
                    self.assertTrue((await send(action='check',**auth))['test'])
                    item = dict(id='notice_tls_10000001',mode='auto',sender='12368',received_at='',
                                body='【模拟法院】开庭通知，仅供回环测试')
                    receipt = await send(action='send',notice=item,**auth)
                    self.assertEqual(receipt['id'],item['id'])
                    await manager.shutdown()
                    app = FastAPI()
                    app.state.save_phone_sms = lambda *args: phone_sms.save(db,*args)
                    manager = sync.install_phone_sync(app,Path(directory),19865)
                    await manager.restore()
                    self.assertEqual(await send(action='send',notice=item,**auth),receipt)
                    with db() as conn:
                        self.assertEqual(conn.execute('SELECT count(*) FROM case_manager_judicial_messages').fetchone()[0],1)
            finally:
                await manager.shutdown()

    async def test_shortcut_qr_decodes_and_downloads_on_real_tls_listener(self):
        import cv2
        import numpy
        from backend.phone_shortcut import INBOX_FILE
        address = '127.0.0.1'
        networks = {address: ipaddress.ip_network('127.0.0.0/8')}
        with tempfile.TemporaryDirectory() as directory, patch.object(sync, 'PORT', 0), \
                patch.object(sync, 'lan_addresses', return_value=networks), \
                patch.object(sync, '_local_name', return_value=''):
            app = FastAPI()
            manager = sync.install_phone_sync(app, Path(directory), 19865)
            try:
                await manager.listen(address)
                sync.PORT = manager.server.servers[0].sockets[0].getsockname()[1]
                transport = httpx.ASGITransport(app=app, client=(address, 54321))
                headers = {'X-Stella-Desktop': '1', 'Origin': DESKTOP}
                async with httpx.AsyncClient(transport=transport, base_url=DESKTOP, headers=headers) as desktop:
                    issued = await desktop.post(sync.PREFIX+'sms-shortcut', json={'inbox':True})
                    self.assertEqual(issued.status_code, 200)
                    data = issued.json()['sms']['shortcut']['qr']
                    png = base64.b64decode(data.split(',', 1)[1], validate=True)
                    image = cv2.imdecode(numpy.frombuffer(png, numpy.uint8), cv2.IMREAD_GRAYSCALE)
                    url, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
                    self.assertEqual(url, manager.url + manager.shortcut.ticket['path'])
                    shown = cv2.resize(image, (225, 225), interpolation=cv2.INTER_NEAREST)
                    self.assertEqual(cv2.QRCodeDetector().detectAndDecode(shown)[0], url)
                    context = ssl.create_default_context(cafile=str(manager.folder / 'phone-cert.pem'))
                    async with httpx.AsyncClient(verify=context, trust_env=False) as phone:
                        response = await phone.get(url)
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.content, INBOX_FILE.read_bytes())
                        self.assertFalse(phone.cookies)
                        self.assertEqual((await phone.get(manager.url + '/phone-pair')).status_code, 403)
                    status = (await desktop.get(sync.PREFIX+'status')).json()
                    self.assertTrue(status['sms']['shortcut']['downloaded'])
                    self.assertFalse(status['enabled'] or status['running'])
                    with self.subTest('Manual repair QR serves only the signed repair helper'):
                        issued = await desktop.post(sync.PREFIX+'sms-shortcut', json={'apple':True, 'repair':True})
                        ticket = issued.json()['sms']['shortcut']
                        self.assertTrue(ticket['repair'])
                        png = base64.b64decode(ticket['qr'].split(',', 1)[1], validate=True)
                        image = cv2.imdecode(numpy.frombuffer(png, numpy.uint8), cv2.IMREAD_GRAYSCALE)
                        shown = cv2.resize(image, (225,225), interpolation=cv2.INTER_NEAREST)
                        repair_url = cv2.QRCodeDetector().detectAndDecode(shown)[0]
                        self.assertEqual(repair_url, manager.url + manager.shortcut.ticket['path'])
                        async with httpx.AsyncClient(verify=context, trust_env=False) as phone:
                            self.assertEqual((await phone.get(url)).status_code, 404)
                            response = await phone.get(repair_url)
                            self.assertEqual(response.status_code, 200)
                            self.assertIn('下载「Stella 重新连接」', response.text)
                            self.assertIn(f'href="{urlsplit(repair_url).path}.shortcut"', response.text)
                            self.assertFalse(manager.shortcut.ticket['downloaded'])
                            response = await phone.get(repair_url + '.shortcut')
                            self.assertEqual(response.content, sync.phone_shortcut.REPAIR_FILE.read_bytes())
                            self.assertFalse(phone.cookies)
                        self.assertFalse(manager.enabled or manager.sms.devices or manager.sms.invite)
                        self.assertIsNone(manager.apple.listener)
                    with self.subTest('Separate APK download with no automatic authorization'):
                        apk = sync.phone_android
                        body = b'PK\x03\x04synthetic package'
                        path = Path(directory) / apk.RELATIVE
                        path.parent.mkdir(parents=True)
                        path.write_bytes(body)
                        with patch.multiple(apk, ROOT=Path(directory), LENGTH=len(body),
                                            SHA256=hashlib.sha256(body).hexdigest()):
                            issued = await desktop.post(sync.PREFIX+'sms-android', json={})
                            self.assertEqual(issued.status_code, 200)
                            data = issued.json()['sms']['android']['qr']
                            png = base64.b64decode(data.split(',', 1)[1], validate=True)
                            image = cv2.imdecode(numpy.frombuffer(png, numpy.uint8), cv2.IMREAD_GRAYSCALE)
                            shown = cv2.resize(image, (225, 225), interpolation=cv2.INTER_NEAREST)
                            install = cv2.QRCodeDetector().detectAndDecode(shown)[0]
                            self.assertTrue(install.startswith(manager.url + apk.PREFIX))
                            async with httpx.AsyncClient(trust_env=False) as ordinary:
                                with self.assertRaisesRegex(httpx.ConnectError, '(?i)certificate'):
                                    await ordinary.get(install)
                            async with httpx.AsyncClient(verify=context, trust_env=False) as phone:
                                self.assertEqual((await phone.get(url)).status_code, 404)
                                self.assertEqual((await phone.head(install)).status_code, 200)
                                self.assertFalse(manager.shortcut.ticket['downloaded'])
                                response = await phone.get(install, headers={'Sec-Fetch-Site':'none'})
                                self.assertEqual(response.content, body)
                                self.assertEqual(response.headers['content-type'], apk.MIME)
                                self.assertFalse(phone.cookies)
                                self.assertTrue(manager.shortcut.ticket['downloaded'])
                                self.assertFalse(manager.enabled or manager.sms.invite)
                    manager.shortcut_probe = True
                    issued = await desktop.post(sync.PREFIX+'sms-shortcut', json={'probe':True})
                    data = issued.json()['sms']['shortcut']['qr']
                    png = base64.b64decode(data.split(',', 1)[1], validate=True)
                    image = cv2.imdecode(numpy.frombuffer(png, numpy.uint8), cv2.IMREAD_GRAYSCALE)
                    shown = cv2.resize(image, (225, 225), interpolation=cv2.INTER_NEAREST)
                    url = cv2.QRCodeDetector().detectAndDecode(shown)[0]
                    self.assertEqual(url, manager.url + manager.shortcut.ticket['path'])
                    # No manual trust exception: a normal client should fail on this local leaf.
                    async with httpx.AsyncClient(trust_env=False) as ordinary:
                        with self.assertRaisesRegex(httpx.ConnectError, '(?i)certificate'):
                            await ordinary.post(url, content=sync.phone_shortcut.PROBE_BODY)
                    async with httpx.AsyncClient(verify=context, trust_env=False) as phone:
                        self.assertEqual((await phone.get(url)).content, sync.phone_shortcut.PROBE_FILE.read_bytes())
                        self.assertFalse(manager.shortcut.ticket['checked'])
                        reply = await phone.post(url, content=sync.phone_shortcut.PROBE_BODY)
                        self.assertTrue(reply.text.startswith('STELLA-OK-'))
                        self.assertTrue(manager.shortcut.ticket['checked'])
                        self.assertFalse(phone.cookies or manager.enabled)
                    await desktop.post(sync.PREFIX+'sms-shortcut-close', json={})
                    self.assertFalse(manager.running)
            finally:
                await manager.shutdown()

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

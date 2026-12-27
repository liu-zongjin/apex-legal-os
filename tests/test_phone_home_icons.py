"""A system installer must be able to fetch Stella's icon without a device cookie."""
import base64
import io
import ipaddress
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from bs4 import BeautifulSoup
from PIL import Image
from starlette.datastructures import State

from backend import mobile_brand, phone_sync


class PhoneHomeIconsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.desktop = AsyncMock()
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        self.sync = phone_sync.PhoneSync(self.desktop, runtime, 8000)
        self.sync.ip = '192.168.23.10'
        self.sync.networks = {self.sync.ip: ipaddress.ip_network('192.168.23.0/24')}
        self.sync.task = SimpleNamespace(done=lambda: False)
        self.sync.server = SimpleNamespace(started=True, should_exit=False)
        self.client = self.browser()
        self.enterContext(patch.object(mobile_brand, 'read_brand', side_effect=AssertionError('private branding')))

    def browser(self, peer='192.168.23.22'):
        transport = httpx.ASGITransport(app=self.sync.gateway, client=(peer, 4567))
        client = httpx.AsyncClient(base_url=self.sync.url, transport=transport)
        self.addAsyncCleanup(client.aclose)
        return client

    async def icon(self, path, size):
        response = await self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        self.assertNotIn('set-cookie', response.headers)
        self.assertEqual(response.headers['content-type'], 'image/png')
        image = Image.open(io.BytesIO(response.content))
        self.assertEqual(image.size, (size, size))
        self.assertEqual(image.mode, 'RGB')
        self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
        return image

    async def test_standalone_launch_and_maskable_stella_artwork_without_cookie(self):
        response = await self.client.get('/manifest.webmanifest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['content-type'], 'application/manifest+json')
        self.assertNotIn('set-cookie', response.headers)
        manifest = response.json()
        self.assertEqual(manifest['short_name'], 'Stella')
        self.assertEqual(manifest['start_url'], '/')
        self.assertEqual(manifest['scope'], '/')
        self.assertEqual(manifest['display'], 'standalone')
        icons = {icon['sizes']: icon for icon in manifest['icons']}
        for size in (192, 512):
            icon = icons[f'{size}x{size}']
            self.assertIn('maskable', icon['purpose'].split())
            image = await self.icon(icon['src'], size)
            pixels = image.load()
            ink = [(x, y) for x in range(size) for y in range(size) if min(pixels[x, y]) < 240]
            self.assertTrue(any(max(pixels[p]) < 80 for p in ink))
            self.assertTrue(any(pixels[p][0] > 110 and max(pixels[p][1:]) < 90 for p in ink))
            self.assertTrue(all((x + .5 - size / 2)**2 + (y + .5 - size / 2)**2 <= (.4 * size)**2
                                for x, y in ink))
        self.desktop.assert_not_awaited()

    async def test_apple_install_icons_are_available_even_with_an_expired_cookie(self):
        self.client.cookies.set(phone_sync.DEVICE, 'expired')
        await self.icon('/favicon.ico', 192)
        for suffix in ('', '-precomposed'):
            await self.icon(f'/apple-touch-icon{suffix}.png', 180)
            for size in (120, 152, 167, 180):
                await self.icon(f'/apple-touch-icon-{size}x{size}{suffix}.png', size)
        self.desktop.assert_not_awaited()

    async def test_only_fixed_resources_on_the_selected_lan_are_available(self):
        for path in ('/api/brand', '/brand-logo.png', '/api/phone-sync/index',
                     '/apple-touch-icon-9999x9999.png', '/static/phone-offline.js'):
            self.assertEqual((await self.client.get(path)).status_code, 401)
        for path in ('/manifest.webmanifest', '/apple-touch-icon.png'):
            self.assertEqual((await self.client.post(path, headers={'Origin': self.sync.url})).status_code, 401)
            self.assertEqual((await self.browser('192.168.24.10').get(path)).status_code, 403)
            self.assertEqual((await self.client.get(path, headers={'Host': 'wrong.invalid'})).status_code, 403)
        self.desktop.assert_not_awaited()

    async def test_installer_probes_without_origin_or_with_opaque_origin_are_limited_to_artwork(self):
        outside = self.browser('192.168.24.10')
        for path in ('/manifest.webmanifest', '/apple-touch-icon.png', '/app-icon-512.png', '/favicon.ico'):
            with self.subTest(path=path):
                asset = await self.client.get(path)
                head = await self.client.head(path)
                self.assertEqual(head.status_code, 200)
                self.assertEqual(head.content, b'')
                self.assertEqual(head.headers['content-type'], asset.headers['content-type'])
                self.assertEqual(int(head.headers['content-length']), len(asset.content))
                opaque = await self.client.get(path, headers={'Origin': 'null'})
                self.assertEqual(opaque.status_code, 200)
                self.assertEqual(opaque.content, asset.content)
                for response in (head, opaque):
                    self.assertNotIn('set-cookie', response.headers)
                for method in ('GET', 'HEAD'):
                    self.assertEqual((await outside.request(method, path)).status_code, 403)
                    for headers in ({'Host': 'wrong.invalid'}, {'Origin': 'https://other.invalid'}):
                        self.assertEqual((await self.client.request(method, path, headers=headers)).status_code, 403)
        for path in ('/api/brand', '/api/phone-sync/index', '/brand-logo.png', '/phone-pair'):
            self.assertEqual((await self.client.head(path)).status_code, 403)
            self.assertEqual((await self.client.get(path, headers={'Origin': 'null'})).status_code, 403)
        self.desktop.assert_not_awaited()

    async def test_pairing_page_has_install_artwork_after_cookie_free_redirect(self):
        response = await self.client.get('/', follow_redirects=True)
        self.assertEqual(response.url.path, '/phone-pair')
        await self.check_install_head(response)
        directives = response.headers['content-security-policy'].strip('; ').split(';')
        policy = {key: set(values) for key, *values in map(str.split, directives)}
        self.assertEqual(policy['img-src'], {"'self'", 'data:'})
        self.assertEqual(policy['manifest-src'], {"'self'"})
        self.assertEqual(policy['default-src'], {"'none'"})
        self.desktop.assert_not_awaited()

    async def test_paired_workspace_cases_and_offline_entry_include_artwork_before_js_runs(self):
        from backend import main

        self.sync.app = main.app
        self.enterContext(patch.object(main.app, 'state', State({'phone_sync': self.sync})))
        self.enterContext(patch.object(main, 'runtime_source_status', return_value={'restart_required': False}))
        self.sync.folder.mkdir()
        self.sync.pairing = {'digest': phone_sync._digest('fixture'), 'expires_at': time.time() + 60}
        paired = await self.client.post('/phone-pair/confirm', headers={'Origin': self.sync.url},
                                        json={'token': 'fixture'})
        self.assertEqual(paired.status_code, 200)
        for path in ('/', '/case-manager', '/phone-offline'):
            with self.subTest(path=path):
                await self.check_install_head(await self.client.get(path))

    async def check_install_head(self, response):
        self.assertEqual(response.status_code, 200)
        head = BeautifulSoup(response.text.split('</head>', 1)[0], 'html.parser').head
        manifest = head.find('link', rel='manifest')
        self.assertIsNotNone(manifest)
        installer = self.browser()
        self.assertEqual((await installer.get(manifest['href'])).json()['start_url'], '/')
        icons = [link for link in head.find_all('link', rel='apple-touch-icon')
                 if '180x180' in link.get('sizes', '').split()]
        self.assertEqual(len(icons), 2)
        remote, inline = [link['href'] for link in icons]
        remote = response.url.join(remote)
        self.assertEqual(remote.netloc, response.url.netloc)
        self.assertEqual(remote.scheme, 'https')
        self.assertTrue(inline.startswith('data:image/png;base64,'))
        artwork = await installer.get('/apple-touch-icon.png')
        self.assertEqual(artwork.status_code, 200)
        self.assertEqual((await installer.get(remote)).content, artwork.content)
        self.assertEqual(base64.b64decode(inline.split(',', 1)[1], validate=True), artwork.content)
        for link in head.find_all('link', rel='apple-touch-icon-precomposed'):
            self.assertNotIn('180x180', link.get('sizes', '180x180').split())

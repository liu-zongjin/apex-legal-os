"""Opt-in source edition companion. One TLS service on eligible LAN addresses.

The desktop server stays on loopback. The phone endpoint is a separate ASGI
application and never proxies arbitrary desktop URLs, ports or credentials.
"""
from __future__ import annotations

import asyncio
import base64
from collections import deque
from contextlib import nullcontext
from functools import lru_cache
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
import sys
import time

import psutil
import uvicorn
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import brand_routes, mobile_brand
from .biometric_bridge import is_direct_local_request
from .phone_sync_material import ensure_named_tls, ensure_tls, is_local_hostname, qr_data_uri
from .phone_sms_gateway import SMSChannel
from .phone_apple import AppleInbox
from . import phone_android, phone_shortcut
from .phone_sync_routes import allowed_request, change_areas

PORT = 18867
PREFIX = '/api/phone-sync/'
DEVICE = '__Host-stella-phone'
GRANT_DAYS = (0, 360, 90)  # Zero is a revocable grant with no deadline.
_PHONE_LOG = logging.getLogger(__name__)
COOKIE_WINDOW = 400 * 86400
NETWORK_INTERVAL = 3
HOME_ICON_VERSION = 'stella-phone-2'
PRIVATE = tuple(ipaddress.ip_network(r) for r in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
HOME_ICONS = {
    '/favicon.ico': 192, '/app-icon-192.png': 192, '/app-icon-512.png': 512,
    '/apple-touch-icon.png': 180, '/apple-touch-icon-precomposed.png': 180,
    **{f'/apple-touch-icon-{label}{suffix}.png': size
       for label, size in brand_routes.APPLE_TOUCH_SIZES.items() for suffix in ('', '-precomposed')},
}


@lru_cache(maxsize=len(set(HOME_ICONS.values())))
def _home_icon(size):
    return mobile_brand.icon_bytes(Path(__file__).parent.parent, size, bundled=True)


@lru_cache(maxsize=1)
def _phone_icon_links():
    # WebKit prefers the last of two equal-size touch icons. Supply the pixels
    # in the document so the preview needs no second TLS connection. Older
    # clients can still use a conventional, unversioned PNG path.
    png = base64.b64encode(_home_icon(180)).decode('ascii')
    return (
        '<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon-180x180.png">\n'
        f'  <link rel="apple-touch-icon" sizes="180x180" type="image/png" href="data:image/png;base64,{png}">\n'
        f'  <link rel="icon" type="image/png" sizes="192x192" href="/app-icon-192.png?v={HOME_ICON_VERSION}">\n'
        f'  <link rel="manifest" href="/manifest.webmanifest?v={HOME_ICON_VERSION}">'
    )


def _with_phone_icons(html):
    # The signed-out landing page and the offline entry use the same metadata.
    head, separator, body = html.partition('</head>')
    head = re.sub(r'<link\s+rel="(?:apple-touch-icon(?:-precomposed)?|icon|manifest)"[^>]*>\s*', '', head)
    # Put installation metadata before the large workspace stylesheets.
    head = re.sub(r'<meta name="apple-mobile-web-app-title"[^>]*>',
                  lambda match: match[0] + '\n  ' + _phone_icon_links(), head, count=1)
    return head + separator + body


def lan_addresses():
    """Never bind the wildcard, public addresses, loopback or a tunnel."""
    interfaces = psutil.net_if_stats()
    addresses = []
    for name, items in psutil.net_if_addrs().items():
        if name not in interfaces or not interfaces[name].isup:
            continue
        if re.search(r'^(utun|tun|tap|ppp|wg\d|docker|veth|tailscale|virbr|br-|podman|awdl|llw|vmnet)|vpn|virtualbox|vmware|zerotier', name, re.I):
            continue
        for item in items:
            if item.family != socket.AF_INET or not item.netmask:
                continue
            try:
                iface = ipaddress.IPv4Interface(f'{item.address}/{item.netmask}')
            except ValueError:
                continue
            if iface.network.prefixlen > 30 or not any(iface.network.subnet_of(net) for net in PRIVATE):
                continue
            priority = 0 if re.match(r'^(en0$|wi-?fi|无线|wlan)', name, re.I) else 1
            addresses.append((priority, item.address, iface.network))
    return {ip: net for _, ip, net in sorted(addresses)}


def _local_name(ip):
    """Use the system's local name, never a caller-supplied Host or DNS suffix."""
    try:
        if sys.platform == 'darwin':
            # Bonjour's name is independent of a DHCP-provided hostname.
            label = subprocess.check_output(['/usr/sbin/scutil', '--get', 'LocalHostName'],
                                            stderr=subprocess.DEVNULL, timeout=2).decode('ascii').strip()
        elif os.name == 'nt':
            label = socket.gethostname().split('.')[0]
        else:
            return ''
        name = label.lower() + '.local'
        if not is_local_hostname(name):
            return ''
        if os.name == 'nt':
            records = socket.getaddrinfo(name, None, socket.AF_INET, socket.SOCK_STREAM)
            if not any(address[0] == ip for *_, address in records):
                return ''
        return name
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return ''


def _named_context(folder, name):
    cert, key, fingerprint = ensure_named_tls(folder, name)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key, password='')
    return context, fingerprint


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _phone_neighbor(address):
    """Read only this connected peer's existing IPv4 neighbor cache entry."""
    try:
        ip = str(ipaddress.IPv4Address(address))
        if sys.platform == 'darwin':
            command = ['/usr/sbin/arp', '-n', ip]
        elif os.name == 'nt':
            command = [str(Path(os.environ['SystemRoot']) / 'System32' / 'arp.exe'), '-a', ip]
        else:
            return None
        text = subprocess.check_output(command, timeout=1, stderr=subprocess.DEVNULL).decode('ascii', 'replace')
        matches = re.findall(r'(?m)^\s*(?:\S+\s+\()?' + re.escape(ip) +
                             r'(?:\) at)?\s+((?:[a-fA-F0-9]{1,2}[:-]){5}[a-fA-F0-9]{1,2})(?=\s|$)', text)
        if len(matches) == 1:
            octets = bytes(int(part, 16) for part in re.split('[:-]', matches[0]))
            if any(octets) and not octets[0] & 1:
                return octets.hex()
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _json(data, status=200):
    return JSONResponse(data, status, headers={'Cache-Control': 'no-store'})


def _error(text, status=400):
    return _json({'detail': text}, status)


async def _body(request, limit=2048):
    if request.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
        return None
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > limit:
            return None
        data.extend(part)
    try:
        result = json.loads(data)
    except (ValueError, RecursionError):
        return None
    return result if isinstance(result, dict) else None


def _same_site(request, hosts, scheme, *, public_icon=False):
    host = request.headers.get('host', '').lower()
    if host not in hosts:
        return False
    origin = request.headers.get('origin')
    if public_icon:
        return origin in (None, 'null', f'{scheme}://{host}')
    if request.headers.get('sec-fetch-site') == 'cross-site' and request.method != 'GET':
        return False
    if request.method != 'GET' or origin:
        return origin == f'{scheme}://{host}'
    return True


class _Listener(uvicorn.Server):
    # The main desktop server owns all process signals and the ASGI lifespan.
    def capture_signals(self):
        return nullcontext()


class PhoneSync:
    def __init__(self, app, runtime, desktop_port):
        self.app = app
        self.folder = Path(runtime) / '.phone-sync'
        self.path = self.folder / 'devices.json'
        self.desktop_hosts = {f'{name}:{desktop_port}' for name in ('127.0.0.1', 'localhost')}
        self.enabled = False
        self.ip = self.fingerprint = self.error = ''
        self.hostname = self.ip_fingerprint = ''
        self.networks = {}
        self.interfaces = {}
        self.devices = {}
        self.sms = SMSChannel(self)
        self.apple = AppleInbox(self)
        self.shortcut = phone_shortcut.ShortcutDownload()
        self.android_installer = phone_android.BluetoothInstaller()
        # The shipped self-signed listener is rejected by iOS Shortcuts. Only
        # an isolated test run should serve this no-data diagnostic workflow.
        self.shortcut_probe = os.environ.get('STELLA_RUN_IPHONE_PROBE') == '1'
        self.grant_days = self.grant_since = 0
        self.pairing = None
        self.home_requests = {}
        self.browser_sessions = {}
        self.neighbor_checks = asyncio.Semaphore(4)
        self.server = self.task = None
        self.watcher = None
        self.lock = asyncio.Lock()
        self.workspace = secrets.token_hex(16)
        self.epoch = secrets.token_hex(8)
        self.sequence = 0
        self.history = deque(maxlen=128)
        self.wakeup = asyncio.Event()

    @property
    def running(self):
        return bool(self.server and self.server.started and self.task and not self.task.done() and not self.server.should_exit)

    @property
    def url(self):
        return f'https://{self.hostname or self.ip}:{PORT}' if self.running else ''

    def deadline(self, device):
        if not self.grant_days:
            return 0
        return max(device['created_at'], self.grant_since) + self.grant_days * 86400

    def valid(self, device, now):
        until = self.deadline(device)
        return not until or until > now

    def grant_cookie(self, response, secret, device):
        until = self.deadline(device)
        # Browsers cap persistent cookies. Refresh the same secret on use,
        # without moving the server's fixed deadline for a timed grant.
        age = max(0, until - int(time.time())) if until else COOKIE_WINDOW
        response.set_cookie(DEVICE, secret, max_age=age, secure=True, httponly=True, samesite='strict')
        return response

    def save(self):
        # Only digests or device public keys go here. Never persist invitations.
        state = dict(ip=self.ip, enabled=self.enabled, devices=self.devices, sms_devices=self.sms.devices, workspace=self.workspace,
                     grant_days=self.grant_days, grant_since=self.grant_since)
        tmp = self.path.with_suffix('.tmp')
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False)
        tmp.replace(self.path)

    async def restore(self):
        if not self.path.is_file():
            return
        try:
            state = json.loads(self.path.read_text('utf-8'))
            self.ip = state['ip']
            if re.fullmatch('[a-f0-9]{32}', str(state.get('workspace', ''))):
                self.workspace = state['workspace']
            # Legacy entries had a 90-day lifetime. Discard expired entries
            # before switching active ones to the new permanent default.
            legacy = 'grant_days' not in state
            days, since = state.get('grant_days', 90), state.get('grant_since', 0)
            if type(days) is not int or days not in GRANT_DAYS or type(since) is not int or since < 0:
                raise ValueError('invalid phone authorization duration')
            self.grant_days, self.grant_since = days, since
            now = time.time()
            self.devices = {k: d for k, d in state['devices'].items() if self.valid(d, now)}
            self.sms.devices = {k: d for k, d in state.get('sms_devices', {}).items() if self.valid(d, now)}
            self.enabled = state['enabled'] is True
            if legacy:
                self.grant_days = self.grant_since = 0
                self.save()
            if state['enabled'] is True:
                await self.follow_network()
                self.start_watching()
        except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError) as exc:
            # A missing Wi-Fi network must never prevent local desktop startup.
            self.error = str(exc) if isinstance(exc, RuntimeError) else '无法恢复手机连接，请在设置中重新开启。'

    def start_watching(self):
        if self.watcher is None or self.watcher.done():
            self.watcher = asyncio.create_task(self.watch_network())

    async def watch_network(self):
        while self.enabled or (self.shortcut.only and self.shortcut.ticket):
            await asyncio.sleep(NETWORK_INTERVAL)
            async with self.lock:
                await self.follow_network()

    async def follow_network(self):
        # Called at startup or under the desktop lock. Never create a ticket
        # or change device grants in response to a network event.
        if not self.enabled:
            if self.shortcut.ticket and self.interfaces != lan_addresses():
                await self.shortcut.close(self)
            return
        try:
            networks = lan_addresses()
            if not networks:
                if self.server:
                    await self.stop()
                self.error = ''
                return
            previous = self.ip
            ip = previous if previous in networks else next(iter(networks))
            if self.running and networks == self.interfaces:
                await self.apple.reconcile()
                return
            await self.resume_listener(ip)
            if previous != ip:
                self.save()
        except (OSError, RuntimeError, ValueError) as exc:
            self.error = str(exc) if isinstance(exc, RuntimeError) else '无法更新手机连接，请检查网络和资料目录权限。'

    async def resume_listener(self, ip):
        previous = self.server
        await self.listen(ip)
        await self.apple.reconcile()
        if self.server is not previous:
            # Desktop writes are not published while paused or disconnected.
            # Reset cursors on a real restart, not on every new invitation.
            self.epoch = secrets.token_hex(8)
            self.signal()

    async def listen(self, ip):
        networks = lan_addresses()
        if not ip or ip not in networks:
            raise RuntimeError('当前地址不可用，请检查 Wi-Fi 或个人热点连接。')
        if self.running and networks == self.interfaces and ip in self.networks:
            return
        await self.stop()
        # Bind each address explicitly. A busy secondary interface must not
        # prevent phones on the remaining LANs from reaching the desktop.
        sockets = {}
        try:
            for address in networks:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    if os.name == 'nt':
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    else:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind((address, PORT))
                except OSError:
                    sock.close()
                    continue
                sockets[address] = sock
            if not sockets:
                raise RuntimeError('没有可用的手机同步地址。')
            if ip not in sockets:
                ip = next(iter(sockets))
            cert, key, fingerprint = await asyncio.to_thread(ensure_tls, self.folder, ip, sockets.keys())
            name = await asyncio.to_thread(_local_name, ip)
            if name:
                named_context, named_fingerprint = await asyncio.to_thread(_named_context, self.folder, name)
            config = uvicorn.Config(self.gateway, host=ip, port=PORT, interface='asgi3', lifespan='off', ws='none',
                                    log_config=None, access_log=False, proxy_headers=False,
                                    ssl_certfile=str(cert), ssl_keyfile=str(key), server_header=False,
                                    timeout_keep_alive=8, timeout_graceful_shutdown=2, limit_concurrency=96)
            config.load()
            if name:
                # Keep the IP certificate for existing bookmarks. Only the
                # exact local name selects the address-independent identity.
                def select_certificate(connection, server_name, context):
                    if server_name and server_name.lower() == name:
                        connection.context = named_context
                config.ssl.sni_callback = select_certificate
            self.hostname, self.ip_fingerprint = name, fingerprint
            if name:
                fingerprint = named_fingerprint
            self.ip, self.fingerprint = ip, fingerprint
            self.interfaces = networks.copy()
            self.networks = {addr: networks[addr] for addr in sockets}
            self.server = _Listener(config)
            self.task = asyncio.create_task(self.server.serve(sockets=list(sockets.values())))
            async with asyncio.timeout(5):
                while not self.server.started:
                    if self.task.done():
                        await self.task
                        raise RuntimeError('手机连接未能启动，请重试。')
                    await asyncio.sleep(.02)
        except (OSError, RuntimeError, ValueError) as exc:
            for sock in sockets.values():
                sock.close()
            await self.stop()
            raise RuntimeError(f'无法启动本机加密连接，请确认当前网络可用且端口 {PORT} 未被占用。') from exc
        self.error = ''

    def signal(self):
        self.wakeup.set()
        self.wakeup = asyncio.Event()

    async def shutdown(self):
        async with self.lock:
            await self.stop_watching()
            await self.stop()
            self.android_installer.close()
        if self.path.is_file() and not self.error:
            try:
                self.save()  # Persist last use once, never on every poll.
            except OSError:
                pass  # A last-use timestamp is nonessential at shutdown.

    async def stop_watching(self):
        if self.watcher:
            self.watcher.cancel()
            await asyncio.gather(self.watcher, return_exceptions=True)
            self.watcher = None

    async def stop(self):
        self.apple.stop()
        self.apple.failed = False
        self.shortcut.clear()
        self.sms.invite = None
        self.pairing = None
        self.home_requests.clear()
        self.browser_sessions.clear()
        server, task = self.server, self.task
        self.server = self.task = None
        self.signal()
        if server:
            server.should_exit = True
            for listener in getattr(server, 'servers', ()):
                listener.close()
        if task:
            await asyncio.gather(task, return_exceptions=True)

    def publish(self, areas, sender):
        if self.running and areas:
            self.sequence += 1
            self.history.append((self.sequence, areas, sender))
            self.signal()

    def device(self, request):
        digest = _digest(request.cookies.get(DEVICE, ''))
        now = int(time.time())
        for device in self.devices.values():
            if (self.valid(device, now) and
                    (secrets.compare_digest(device['digest'], digest) or
                     secrets.compare_digest(device.get('home_digest', ''), digest))):
                device['last_seen'] = now
                device['host'] = request.url.hostname
                return device['id']
        return None

    async def changes(self, request, device=None):
        since = request.query_params.get('since', '')
        policy = (self.grant_days, self.grant_since)
        # A desktop long poll must survive a temporary loss of Wi-Fi.
        if ((self.running or (self.enabled and not device)) and since == f'{self.epoch}:{self.sequence}'
                and request.query_params.get('immediate') != '1'):
            try:
                await asyncio.wait_for(self.wakeup.wait(), 19)
            except TimeoutError:
                pass
        if device and self.device(request) != device:
            return self.invalidated(device)
        areas = set()
        update_index = False
        if since:
            epoch, _, seq = since.partition(':')
            revision = int(seq) if re.fullmatch(r'[0-9]{1,18}', seq) else -1
            if epoch != self.epoch or not self.sequence - len(self.history) <= revision <= self.sequence:
                areas.update(('cases', 'articles', 'notes', 'reminders', 'files'))
                if not device and self.sms.devices:
                    areas.add('judicial')
            else:
                for nr, names, source in self.history:
                    if nr <= revision:
                        continue
                    if source != device:
                        areas.update(names)
                    elif device and 'cases' in names:
                        update_index = True
        if device:
            areas.discard('judicial')
        output = dict(enabled=self.running if device else self.enabled, revision=f'{self.epoch}:{self.sequence}', areas=sorted(areas))
        if device:
            output['workspace'] = self.workspace
            output['until'] = self.deadline(self.devices[device])
            output['update_index'] = update_index
            handoff = self.home_requests.get((request.client.host, request.headers['host'].lower()))
            if (handoff and handoff['until'] > time.time() and 'owner' not in handoff
                    and self.primary_browser(request, device)):
                output['home_request'] = {key: handoff[key] for key in ('code', 'id', 'until')}
            if not since or request.query_params.get('immediate') == '1' or policy != (self.grant_days, self.grant_since):
                return self.grant_cookie(_json(output), request.cookies[DEVICE], self.devices[device])
        return _json(output)

    def expire(self):
        now = time.time()
        self.sms.expire(now)
        for key in [k for k, d in self.devices.items() if not self.valid(d, now)]:
            del self.devices[key]
            self.browser_sessions.pop(key, None)
        if self.pairing and self.pairing['expires_at'] <= now:
            self.pairing = None

    def status(self):
        self.expire()
        def public(entry):
            return {k: v for k, v in entry.items() if not k.endswith('digest')}
        url = self.pairing['url'] if self.pairing else self.url
        temporary = self.shortcut.only and not self.enabled
        download = self.shortcut.status(time.time())
        sms = dict(self.sms.status(), shortcut=None if self.shortcut.android else download)
        sms['apple_scanner'] = True
        sms['bluetooth_install'] = sys.platform in ('darwin', 'win32')
        if self.shortcut.android:
            sms['android'] = download
        if self.shortcut_probe:
            sms['probe_available'] = True
        if self.apple.failed:
            sms['apple_error'] = True
        return _json(dict(enabled=self.enabled, running=self.running and not temporary, url='' if temporary else url, sms=sms,
                          addresses=list(self.networks if self.running else lan_addresses()),
                          ip=self.ip, hostname=self.hostname, error=self.error,
                          fingerprint=self.fingerprint if url == self.url else self.ip_fingerprint,
                          pairing=public(self.pairing) if self.pairing else None,
                          grant_days=self.grant_days,
                          devices=[dict(public(d), expires_at=self.deadline(d)) for d in self.devices.values()]))

    async def desktop(self, request: Request):
        if (not is_direct_local_request(request)
                or request.headers.get('x-stella-desktop') != '1' or request.scope.get('stella.phone')
                or not _same_site(request, self.desktop_hosts, 'http')):
            return _error('仅限本机 Stella 操作。', 403)
        action = request.path_params['action']
        if request.method == 'GET':
            if action == 'status':
                async with self.lock:
                    await self.follow_network()
                    return self.status()
            if action == 'changes':
                return await self.changes(request)
            if action == 'sms-iphone-store':
                try:
                    return _json(dict(qr=await asyncio.to_thread(qr_data_uri, phone_shortcut.STORE)))
                except (RuntimeError, ImportError):
                    return _error('请打开 App Store，搜索 Scriptable。', 503)
            if action == 'sms-android-file':
                try:
                    return await asyncio.to_thread(phone_android.attachment)
                except RuntimeError as exc:
                    return _error(str(exc), 503)
            if action in ('sms-shortcut-file', 'sms-inbox-file', 'sms-apple-file', 'sms-probe-file', 'sms-repair-file'):
                if action == 'sms-probe-file' and not self.shortcut_probe:
                    return _error('本机未开放连接测试。无需下载或修改安全设置。', 404)
                try:
                    return phone_shortcut.attachment(inbox=action == 'sms-inbox-file',
                                                     apple=action in ('sms-apple-file', 'sms-repair-file'),
                                                     probe=action == 'sms-probe-file', repair=action == 'sms-repair-file')
                except RuntimeError as exc:
                    return _error(str(exc), 503)
            return _error('未知操作', 404)
        data = await _body(request)
        if data is None:
            return _error('参数格式不正确')
        if action == 'sms-android-bluetooth':
            if data:
                return _error('请直接点击发送安装包。', 400)
            async with self.lock:
                try:
                    await asyncio.to_thread(self.android_installer.offer)
                except RuntimeError as exc:
                    return _error(str(exc), 503)
                if self.shortcut.android:
                    await self.shortcut.close(self)
                return self.status()
        async with self.lock:
            self.expire()
            identity = data.get('id')
            try:
                if action == 'sms-android':
                    if data:
                        return _error('请直接点击扫码安装。', 400)
                    await self.shortcut.issue(self, android=True)
                elif action == 'sms-android-close':
                    if self.shortcut.android and data.get('attempt') == self.shortcut.ticket['attempt']:
                        await self.shortcut.close(self)
                elif action == 'sms-shortcut':
                    if 'use_ip' in data and (type(data['use_ip']) is not bool or data.get('apple') is not True
                                             or set(data) - {'apple', 'repair', 'use_ip'}):
                        return _error('请在电脑上重新显示添加码。', 400)
                    repair = data.get('repair') is True
                    if 'repair' in data and (not repair or data.get('apple') is not True
                                             or set(data) - {'apple', 'repair', 'use_ip'}):
                        return _error('请单独选择「重新连接」。', 400)
                    probe = data.get('probe') is True
                    if probe and not self.shortcut_probe:
                        return _error('此连接测试已暂停。请勿重复扫码或更改手机安全设置。', 409)
                    apple = not probe and data.get('apple') is True
                    await self.shortcut.issue(self, inbox=not (probe or apple) and data.get('inbox') is True,
                                              apple=apple, probe=probe, repair=repair, use_ip=data.get('use_ip', False))
                elif action == 'sms-shortcut-close':
                    if not self.shortcut.android:
                        await self.shortcut.close(self)
                elif action == 'sms-android-pair-close':
                    ticket = self.sms.invite
                    if (ticket and ticket.get('automatic') and not ticket.get('iphone')
                            and ticket.get('attempt') and data.get('attempt') == ticket['attempt']):
                        self.sms.invite = None
                elif action == 'sms-iphone-close':
                    ticket = self.sms.invite
                    # Older desktops sent {}. Scoped closes must never cancel
                    # a replacement code, even if the phone type also changed.
                    if ticket and ticket.get('iphone') and (not data or (
                            data.get('attempt') == ticket['attempt']
                            and data.get('apple') is bool(ticket.get('apple')))):
                        self.sms.invite = None
                        await self.apple.reconcile()
                elif action == 'sms-apple-retry':
                    if self.enabled and self.running and self.apple.failed:
                        self.apple.failed = False
                        await self.apple.reconcile()
                    return self.status()
                elif action == 'sms-apple-trial':
                    if problem := self.apple.trial_action(data):
                        return _error(problem, 409)
                    return self.status()
                elif action == 'sms-apple-pair':
                    if not self.enabled and (self.devices or self.sms.devices):
                        return _error('请先恢复手机同步。', 409)
                    was_enabled = self.enabled
                    try:
                        await self.resume_listener(self.ip if self.ip in lan_addresses() else next(iter(lan_addresses()), ''))
                        self.sms.invite = None
                        self.pairing = None
                        self.sms.invite = await self.apple.invite(self.ip)
                        self.enabled = True
                        self.save()
                        # The explicit connect action replaces the file-only QR.
                        self.shortcut.clear()
                        self.shortcut.only = False
                    except (OSError, RuntimeError, ValueError):
                        self.sms.invite = None
                        if not was_enabled:
                            self.enabled = False
                            await self.stop()
                        else:
                            await self.apple.reconcile()
                        raise
                    self.start_watching()
                    self.signal()
                elif action in ('enable', 'pair', 'sms-pair'):
                    sms_only = action == 'sms-pair'
                    automatic = sms_only and data.get('automatic') is True
                    iphone = automatic and data.get('iphone') is True
                    if sms_only and not self.enabled and (self.devices or self.sms.devices):
                        return _error('检测到已授权设备，请先确认恢复手机同步。', 409)
                    ip = data.get('ip') or next(iter(lan_addresses()), '')
                    if not isinstance(ip, str):
                        return _error('请选择当前网络地址')
                    await self.resume_listener(ip)
                    self.sms.invite = None
                    self.pairing = None
                    invite = action in ('pair','sms-pair') or not (self.devices or self.sms.devices)
                    was_enabled = self.enabled
                    try:
                        if invite:
                            token = secrets.token_urlsafe(32)
                            if automatic or data.get('use_ip') is True or not self.hostname:
                                if ip not in self.networks:
                                    ip = self.ip
                                url = f'https://{ip}:{PORT}'
                            else:
                                url = self.url
                            path = '/phone-sms' if sms_only else '/phone-pair'
                            payload = f'{url}{path}#{token}'
                            if iphone:
                                from .phone_iphone import invitation
                                token, qr = await asyncio.to_thread(invitation, self, ip)
                            elif automatic:
                                pin = self.ip_fingerprint.replace(':', '').lower()
                                if not re.fullmatch('[0-9a-f]{64}', pin) or ip not in self.networks:
                                    raise ValueError('missing local certificate')
                                # Deliberately not a URL. Never send a pairing grant to a browser or cloud scanner.
                                # Keep the QR within version 6 at medium error correction.
                                # Exactly 4 address bytes + the full 32-byte certificate digest.
                                packed = ipaddress.IPv4Address(ip).packed + bytes.fromhex(pin)
                                payload = 'STELLA-SMS-1|' + base64.urlsafe_b64encode(packed).decode('ascii') + '|' + token
                            if not iphone:
                                qr = await asyncio.to_thread(qr_data_uri, payload)
                        self.enabled = True
                        self.save()
                        if self.shortcut.android:
                            self.shortcut.clear()
                            self.shortcut.only = False
                    except (OSError, RuntimeError, ValueError):
                        if not was_enabled:
                            self.enabled = False
                            await self.stop()
                        raise
                    if invite:
                        ticket = dict(qr=qr, url=url, digest=_digest(token), expires_at=int(time.time()) + 120)
                        if sms_only:
                            if iphone:
                                ticket.update(automatic=True, iphone=True, address=ip, attempt=secrets.token_hex(8))
                            elif automatic:
                                ticket.update(automatic=True, pin_hint=pin[:12], address=ip, attempt=secrets.token_hex(8))
                            self.sms.invite = ticket
                        else:
                            self.pairing = ticket
                    self.start_watching()
                    self.signal()
                elif action == 'sms-revoke' and isinstance(identity, str):
                    self.sms.revoke(identity)
                    await self.apple.reconcile()
                elif action == 'duration':
                    days = data.get('days')
                    if type(days) is not int or days not in GRANT_DAYS:
                        return _error('请选择永久、360 天或 90 天。')
                    if days != self.grant_days:
                        previous = self.grant_days, self.grant_since
                        self.grant_days, self.grant_since = days, int(time.time()) if days else 0
                        try:
                            self.folder.mkdir(parents=True, exist_ok=True)
                            self.save()
                        except OSError:
                            self.grant_days, self.grant_since = previous
                            raise
                        self.signal()
                elif action == 'disable':
                    self.enabled = False
                    await self.stop_watching()
                    await self.stop()
                    self.error = ''
                    if self.path.exists():
                        try:
                            self.save()
                        except OSError:
                            raise RuntimeError('连接已暂停，但未能保存关闭状态。请检查资料目录权限后重试，否则重启时可能恢复。')
                elif action == 'revoke':
                    if not isinstance(identity, str) or identity not in self.devices:
                        return _error('该设备已移除。', 404)
                    device = self.devices.pop(identity)
                    try:
                        self.save()
                    except OSError:
                        self.devices[identity] = device
                        raise
                    self.browser_sessions.pop(identity, None)
                    self.signal()
                else:
                    return _error('未知操作', 404)
            except (OSError, RuntimeError, ValueError) as exc:
                self.error = str(exc) if isinstance(exc, RuntimeError) else '无法保存本机配对信息，请检查资料目录权限。'
                return _error(self.error, 503)
            self.error = ''
            return self.status()

    def primary_browser(self, request, device):
        return device and secrets.compare_digest(self.devices[device]['digest'], _digest(request.cookies.get(DEVICE, '')))

    async def iphone_marker(self, request, peer, screen):
        # The browser and standalone WebKit can have separate cookie jars.
        # Only an authenticated primary browser may remember a direct peer.
        # These LAN hints can be imitated, so never accept IP or UA alone.
        ua = request.headers.get('user-agent', '')
        if ('iPhone' not in ua or 'AppleWebKit/' not in ua or
                not isinstance(screen, str) or not re.fullmatch(r'[0-9]{3,4}x[0-9]{3,4}@[1-4]', screen)
                or any(h in request.headers for h in ('forwarded', 'x-forwarded-for', 'via'))):
            _PHONE_LOG.info('phone home: unsupported browser, screen or proxy')
            return None
        listener = self.server
        if self.neighbor_checks.locked():
            return None
        async with self.neighbor_checks:
            neighbor = await asyncio.to_thread(_phone_neighbor, peer[0])
        if listener is not self.server or not self.running:
            return None
        if not neighbor:
            # Some Macs have a direct, connected route but expose no ARP
            # entry. Empty means an eligible request with no stored proof.
            return ''
        # Don't log or persist the MAC, address or screen dimensions.
        return _digest('|'.join((self.workspace, *peer, neighbor, screen)))

    def browser_key(self, request, screen):
        # Scope the fallback to this listener and both ends of the direct
        # connection. Keep no raw network or display identifiers.
        endpoint = _digest('|'.join((self.workspace, request.client.host,
                                     request.headers['host'].lower(), request.scope['server'][0])))
        return endpoint, _digest(screen)

    def register_browser(self, owner, request, screen):
        # iOS may close Safari connections as soon as the icon is tapped.
        # Register on authenticated prepare or consumed QR, never on install.
        key = self.browser_key(request, screen)
        if self.browser_sessions.get(owner['id']) != key:
            self.browser_sessions[owner['id']] = key
            _PHONE_LOG.info('phone home: Safari registered on listener without neighbor')

    async def iphone_install(self, request, peer, data):
        unavailable = _json({'ready': False})
        prepare = data['action'] == 'prepare'
        device = self.device(request)
        if prepare and not self.primary_browser(request, device):
            return self.expired()
        if not prepare and device:
            return _json({'ready': True})
        marker = await self.iphone_marker(request, peer, data.get('screen'))
        if marker is None:
            return unavailable
        if prepare:
            if self.device(request) != device or not self.primary_browser(request, device):
                return self.expired()
            owner = self.devices[device]
            if not marker:
                self.register_browser(owner, request, data['screen'])
                return _json({'ready': True})
            self.browser_sessions.pop(device, None)
            previous = owner.get('iphone_digest')
            if marker != previous:
                owner['iphone_digest'] = marker
                try:
                    self.save()
                    _PHONE_LOG.info('phone home: registered from browser')
                except OSError:
                    if previous:
                        owner['iphone_digest'] = previous
                    else:
                        owner.pop('iphone_digest', None)
                    return _error('电脑未能保存连接，请重试。', 503)
            return _json({'ready': True})
        now = int(time.time())
        if marker:
            matches = [owner for owner in self.devices.values()
                       if self.valid(owner, now) and
                       secrets.compare_digest(owner.get('iphone_digest', ''), marker)]
        else:
            key = self.browser_key(request, data['screen'])
            matches = [owner for identity, owner in self.devices.items()
                       if self.valid(owner, now) and self.browser_sessions.get(identity) == key]
            if not matches:
                if not self.browser_sessions:
                    reason = 'Safari not registered on listener'
                elif not any(k[0] == key[0] for k in self.browser_sessions.values()):
                    reason = 'different address or origin'
                else:
                    reason = 'different display or expired grant'
                _PHONE_LOG.info('phone home: %s', reason)
                return unavailable
        if len(matches) != 1 or peer in self.home_requests:
            _PHONE_LOG.info('phone home: %s', 'manual request pending' if peer in self.home_requests
                            else 'multiple grants' if matches else 'no matching neighbor')
            return unavailable
        result = self.link_home(matches[0], now)
        if result.status_code == 200:
            _PHONE_LOG.info('phone home: linked via %s', 'neighbor' if marker else 'Safari registration')
        return result

    async def home_screen(self, request):
        """Link isolated storage during installation or by explicit approval."""
        if request.method != 'POST':
            return _error('请从主屏幕打开 Stella。', 405)
        data = await _body(request)
        if not data or not self.running or self.networks.get(request.scope['server'][0]) is None:
            return _error('连接请求无效。')
        peer = (request.client.host, request.headers['host'].lower())
        now = int(time.time())
        for key in [k for k, v in self.home_requests.items() if v['until'] <= now]:
            del self.home_requests[key]
        entry = self.home_requests.get(peer)
        action = data.get('action')
        if action in ('prepare', 'install'):
            return await self.iphone_install(request, peer, data)
        if action == 'start':
            if self.device(request):
                return _json({'ready': True})
            if len(self.home_requests) >= 32 or (entry and ('owner' in entry or entry['until'] > now + 115)):
                return _error('已有连接正在确认，请稍后重试。', 429)
            claim = secrets.token_urlsafe(32)
            entry = dict(id=secrets.token_hex(16), digest=_digest(claim),
                         code=f'{secrets.randbelow(1000000):06d}', until=now + 120)
            self.home_requests[peer] = entry
            self.signal()
            return _json(dict(claim=claim, code=entry['code']))
        if not entry:
            return _error('请求已过期，请重新发起。', 410)
        if action in ('approve', 'deny'):
            device = self.device(request)
            if not self.primary_browser(request, device):
                return self.expired()
            if data.get('id') != entry['id'] or 'owner' in entry:
                return _error('请求已变化，请重新核对。', 409)
            if action == 'deny':
                del self.home_requests[peer]
            else:
                entry['owner'] = self.devices[device]
            self.signal()
            return _json({'approved': action == 'approve'})
        if (action != 'claim' or not isinstance(data.get('claim'), str)
                or not secrets.compare_digest(entry['digest'], _digest(data['claim']))):
            return _error('请求无效。', 403)
        owner = entry.get('owner')
        if not owner:
            return _json({'ready': False})
        response = self.link_home(owner, now)
        if response.status_code != 503:
            del self.home_requests[peer]
        return response

    def link_home(self, owner, now):
        if self.devices.get(owner['id']) is not owner or not self.valid(owner, now):
            return self.expired()
        # Share the existing row, expiry and revocation. Never expose the
        # Safari credential or extend its lifetime through the home app.
        secret = secrets.token_urlsafe(32)
        self.devices[owner['id']] = dict(owner, home_digest=_digest(secret))
        try:
            self.save()
        except OSError:
            self.devices[owner['id']] = owner
            return _error('电脑未能保存连接，请重试。', 503)
        return self.grant_cookie(_json({'ready': True}), secret, owner)

    async def pair(self, request):
        self.expire()
        if request.method == 'GET' and request.url.path == '/phone-pair':
            page = (Path(__file__).parent.parent / 'frontend' / 'phone-pair.html').read_text('utf-8')
            return HTMLResponse(_with_phone_icons(page),
                                headers={'Cache-Control':'no-store', 'Referrer-Policy':'no-referrer',
                                         'Content-Security-Policy':"default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'"})
        if request.method != 'POST':
            return _error('此连接已失效，请重新扫码。', 401)
        data = await _body(request)
        if data is None:
            return _error('配对请求格式错误')
        # Claim only after an explicit tap. A camera preview (GET) cannot bind
        # a device. No await between validation and consumption of the ticket.
        token = data.get('token')
        self.expire()
        if (request.url.path != '/phone-pair/confirm' or not self.running or not self.pairing
                or request.headers.get('origin') != self.pairing.get('url', self.url)
                or not isinstance(token, str)
                or not secrets.compare_digest(self.pairing['digest'], _digest(token))):
            return _error('二维码已失效。请在电脑上重新生成二维码。', 401)
        self.pairing = None
        # iOS may have copied the cookie into the installed app. Opening a
        # fresh invitation in the already authorized browser must not break it.
        existing = self.device(request)
        if data.get('reuse') is True and existing:
            if data.get('screen') and self.primary_browser(request, existing):
                await self.iphone_install(request, (request.client.host, request.headers['host'].lower()),
                                          {'action':'prepare', 'screen':data['screen']})
                if self.device(request) != existing:
                    return self.expired()
            return _json({'ready': True})
        ua = request.headers.get('user-agent', '')
        name = next((s for s in ('iPhone', 'iPad', 'Android', 'Macintosh', 'Windows') if s in ua), '手机浏览器')
        browser = next((label for marker, label in (('EdgiOS/', 'Edge'), ('EdgA/', 'Edge'), ('CriOS/', 'Chrome'),
                                                    ('FxiOS/', 'Firefox'), ('Firefox/', 'Firefox'), ('Chrome/', 'Chrome'),
                                                    ('Safari/', 'Safari')) if marker in ua), '')
        if browser:
            name += ' · ' + browser
        # Capture the identity as part of the confirmed pairing itself. The
        # user can install and leave Safari before deferred page scripts run.
        iphone = None
        if name.startswith('iPhone') and data.get('screen'):
            server = self.server
            iphone = await self.iphone_marker(request, (request.client.host, request.headers['host'].lower()),
                                              data['screen'])
            if server is not self.server or not self.running:
                return self.expired()
        secret = secrets.token_urlsafe(32)
        now = int(time.time())
        # Only a consumed, origin-bound invitation may renew a browser whose
        # cookie was lost. The browser marker alone never authorizes a request.
        marker = data.get('browser')
        host = request.url.hostname
        browser_digest = (_digest(host + '/' + marker) if isinstance(marker, str)
                          and re.fullmatch('[a-f0-9]{32}', marker) else '')
        old = self.device(request)
        if not old and browser_digest:
            old = next((d['id'] for d in self.devices.values()
                        if self.valid(d, now) and
                        secrets.compare_digest(d.get('browser_digest', ''), browser_digest)), None)
        previous = self.devices.pop(old, None)
        device = dict(id=old or secrets.token_hex(12), name=name, digest=_digest(secret),
                      created_at=now, last_seen=now, host=host)
        if previous:
            device['bound_at'] = previous.get('bound_at', previous['created_at'])
        if browser_digest:
            device['browser_digest'] = browser_digest
        if iphone:
            device['iphone_digest'] = iphone
        self.devices[device['id']] = device
        try:
            self.save()
        except OSError:
            self.devices.pop(device['id'])
            if previous:
                self.devices[old] = previous
            return _error('电脑无法保存本次配对，请检查资料目录权限。', 503)
        self.browser_sessions.pop(device['id'], None)
        if iphone == '':
            self.register_browser(device, request, data['screen'])
        self.signal()
        return self.grant_cookie(_json({'ready': True}), secret, device)

    @staticmethod
    def expired():
        # A long poll for the previous grant may finish after a replacement
        # cookie has already arrived. Never clear or refresh a stale cookie.
        return _error('尚未获得访问授权，请在电脑端重新配对。', 401)

    def invalidated(self, device):
        # An already authorized request can outlive a QR renewal in another
        # tab. Retry with the current cookie before retiring the shared index.
        current = self.devices.get(device)
        if current and self.valid(current, time.time()):
            return _error('连接已更新，请重试。', 503)
        return self.expired()

    async def offline(self, request, device):
        from . import phone_offline
        path = request.url.path
        if request.method == 'GET' and path in ('/phone-offline-sw.js', '/phone-offline'):
            name = 'phone-offline.html' if path == '/phone-offline' else 'phone-offline-sw.js'
            content = (Path(__file__).parent.parent / 'frontend' / name).read_text('utf-8')
            if name.endswith('.html'):
                content = _with_phone_icons(content)
            return Response(content,
                            media_type='text/html' if name.endswith('.html') else 'application/javascript',
                            headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
                                     'X-Content-Type-Options': 'nosniff'})
        # Scope the outbox to the original computer, even if a router later
        # assigns its address to another installation with a valid cookie.
        if request.headers.get('x-stella-workspace') != self.workspace:
            return _error('连接的电脑已更换，请返回原电脑的手机同步地址。', 409)
        if path == PREFIX + 'index' and request.method == 'GET':
            cases = await asyncio.to_thread(phone_offline.case_index)
            if self.device(request) != device:
                return self.invalidated(device)
            return _json({'cases': cases})
        if path != PREFIX + 'inbox' or request.method != 'POST':
            return _error('不支持此操作。', 405)
        item = await _body(request, 1024 * 1024)
        if item is None:
            return _error('无法读取手机记录，请检查格式或缩短内容。', 422)
        if self.device(request) != device or not self.running:
            return self.invalidated(device)
        try:
            result, areas = await phone_offline.accept(self.workspace, item)
        except HTTPException as exc:
            return _error(exc.detail, exc.status_code)
        self.publish(areas, device)
        return _json(result)

    async def gateway(self, scope, receive, send):
        if scope['type'] != 'http':
            return
        request = Request(scope, receive)
        path = scope['path']
        client = request.client.host if request.client else ''
        public_icon = request.method in ('GET', 'HEAD') and (path == '/manifest.webmanifest' or path in HOME_ICONS)
        # Check against the receiving socket's own subnet, including the
        # tethering phone at its gateway address. Never union the peer ranges.
        local_ip = scope['server'][0] if scope.get('server') else ''
        network = self.networks.get(local_ip)
        hosts = {f'{local_ip}:{PORT}'}
        if self.hostname:
            hosts.add(f'{self.hostname}:{PORT}')
        sms = path in ('/phone-sms','/phone-sms.js') or path.startswith('/phone-sms/')
        shortcut = path.startswith((phone_shortcut.PREFIX, phone_android.PREFIX))
        head = shortcut and request.method == 'HEAD' and 'origin' not in request.headers
        probe = (shortcut and request.method == 'POST' and 'origin' not in request.headers
                 and 'sec-fetch-site' not in request.headers and self.shortcut.ticket
                 and self.shortcut.ticket['probe'] and self.shortcut.ticket['path'] == path)
        native_sms = (sms and request.method == 'POST' and 'origin' not in request.headers
                      and 'sec-fetch-site' not in request.headers
                      and request.headers.get('x-stella-sms') == 'send-v1'
                      and request.headers.get('host', '').lower() in hosts)
        if (not self.running or scope['scheme'] != 'https' or not client
                or network is None or ipaddress.ip_address(client) not in network
                or (not native_sms and not _same_site(request, hosts, 'https', public_icon=public_icon or head or probe))):
            response = _error('仅允许当前局域网内的同源连接。', 403)
        elif shortcut:
            response = await self.shortcut.fetch(request, time.time())
        elif self.shortcut.only and not self.enabled:
            response = _error('此连接仅用于下载安装文件。', 403)
        elif sms:
            response = await self.sms.gateway(request, native_sms)
        elif path == '/phone-pair/home':
            response = await self.home_screen(request)
        elif path in ('/phone-pair', '/phone-pair/confirm'):
            response = await self.pair(request)
        # System installers fetch these without browser cookies. Serve only
        # fixed, bundled artwork here, never the desktop's custom logo or API.
        elif public_icon and path == '/manifest.webmanifest':
            response = JSONResponse(brand_routes.web_manifest(Path(__file__).parent.parent, HOME_ICON_VERSION),
                                    media_type='application/manifest+json', headers={'Cache-Control': 'no-cache'})
        elif public_icon:
            response = Response(await asyncio.to_thread(_home_icon, HOME_ICONS[path]), media_type='image/png',
                                headers={'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff'})
        elif request.method == 'GET' and path in ('/static/color-theme.js', '/static/apex-design-tokens.css'):
            # Only the shared palette and design tokens are needed before pairing.
            response = Response((Path(__file__).parent.parent / 'frontend' / Path(path).name).read_bytes(),
                media_type='text/css' if path.endswith('.css') else 'application/javascript',
                headers={'Cache-Control':'no-cache', 'X-Content-Type-Options':'nosniff'})
        elif not (device := self.device(request)):
            response = RedirectResponse('/phone-pair', 303) if path in ('/', '/case-manager', '/login') else self.expired()
        elif path in (PREFIX + 'inbox', PREFIX + 'index', '/phone-offline-sw.js', '/phone-offline'):
            response = await self.offline(request, device)
        elif path == PREFIX + 'changes' and request.method == 'GET':
            response = await self.changes(request, device)
        elif path == '/api/server-status' and request.method == 'GET':
            response = _json({'status': 'running', 'private_mode': True, 'source_status': 'current'})
        elif path == '/api/source-statistics' and request.method == 'GET':
            response = _json({'enabled': False, 'allowed': None})
        elif path == '/api/diagnostics/frontend' and request.method == 'POST':
            # Do not send mobile diagnostics into the desktop's own performance history.
            response = Response(status_code=204)
        elif not allowed_request(request.method, path):
            if request.method == 'GET' and not path.startswith(('/api/', '/static/')) and 'text/html' in request.headers.get('accept', ''):
                response = HTMLResponse(
                    '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" '
                    'content="width=device-width, initial-scale=1"><title>请在电脑端打开</title>'
                    '<main style="font:16px/1.7 system-ui;padding:28px"><h2>请在电脑端打开</h2>'
                    '此功能需要电脑端权限。手机仍可查看案件、处理待办和阅读知识。</main></html>',
                    403, headers={'Cache-Control': 'no-store'})
            else:
                response = _error('手机同步暂不支持此操作，请在电脑端处理。', 403)
        else:
            scope['stella.phone'] = device
            scope['stella.workspace'] = self.workspace
            scope['stella.phone_name'] = self.hostname
            scope['stella.until'] = self.deadline(self.devices[device])
            async def private_send(message):
                if message['type'] == 'http.response.start':
                    headers = MutableHeaders(scope=message)
                    headers['Cache-Control'] = 'private, no-store'
                    headers['Referrer-Policy'] = 'no-referrer'
                    headers['X-Frame-Options'] = 'SAMEORIGIN'
                    headers['X-Content-Type-Options'] = 'nosniff'
                await send(message)
            return await self.app(scope, receive, private_send)
        if public_icon and request.method == 'HEAD':
            response.body = b''  # Retain the corresponding GET's Content-Length.
        await response(scope, receive, send)


class _ObserveWrites:
    def __init__(self, app, manager):
        self.app, self.manager = app, manager

    async def __call__(self, scope, receive, send):
        if (scope['type'] != 'http' or scope['method'] not in ('POST','PUT','PATCH','DELETE')
                or not self.manager.running or not (areas := change_areas(scope['path']))):
            return await self.app(scope, receive, send)
        async def observe(message):
            if message['type'] == 'http.response.start' and 200 <= message['status'] < 300:
                self.manager.publish(areas, scope.get('stella.phone'))
            await send(message)
        await self.app(scope, receive, observe)


def install_phone_sync(app, runtime, port):
    manager = PhoneSync(app, runtime, port)
    app.state.phone_sync = manager
    app.add_api_route(PREFIX + '{action}', manager.desktop, methods=['GET','POST'], include_in_schema=False)
    app.add_middleware(_ObserveWrites, manager=manager)
    # Both the release lock and upgrades retaining Starlette 1.x expose these on the router.
    app.router.add_event_handler('startup', manager.restore)
    app.router.add_event_handler('shutdown', manager.shutdown)
    return manager


def render_page(content, request, *, workspace=False):
    """Only direct desktop windows manage pairing. Keep proxied pages unchanged."""
    if request.scope.get('stella.phone'):
        content = _with_phone_icons(content)
        content = content.replace('<title>法律操作系统</title>', '<title>Stella</title>', 1)
        content = content.replace('查看和管理本机离线文章。', '查看本机离线案件和待同步内容。')
        workspace_id = request.scope['stella.workspace']
        until = request.scope['stella.until']
        name = request.scope.get('stella.phone_name', '')
        named = f' data-phone-name="{name}"' if is_local_hostname(name) and name != request.url.hostname else ''
        content = content.replace('<html lang="zh-CN">',
            f'<html lang="zh-CN" data-phone-sync="lan" data-workspace="{workspace_id}" data-until="{until}"{named}>', 1)
        content = content.replace('</head>', (
            '<link rel="stylesheet" href="/static/phone-offline.css?v=3">\n'
            '  <script defer src="/static/phone-offline-ui.js?v=7"></script>\n'
            '  <script defer src="/static/phone-offline.js?v=9"></script>\n</head>'), 1)
        content = content.replace('</head>', '<style>#caseIntakePanel,#workbuddy-task-btn{display:none!important}</style></head>', 1)
    elif not is_direct_local_request(request):
        return content
    elif workspace:
        settings = ('<link rel="stylesheet" href="/static/phone-sync-settings.css?v=19">\n'
                    '  <script defer src="/static/phone-sync-settings.js?v=45"></script>\n  ')
        content = content.replace('<script defer src="/static/settings-accordion.js', settings + '<script defer src="/static/settings-accordion.js', 1)
    return content.replace('</head>', '  <script defer src="/static/phone-sync-refresh.js?v=8"></script>\n</head>', 1)

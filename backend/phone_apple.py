"""Receive-only Apple Shortcuts adapter. No OS accounts, command execution or file service."""
from __future__ import annotations

import asyncio
import base64
import binascii
import errno
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import stat
import tempfile
import time

from starlette.exceptions import HTTPException

from .judicial_sms_parsing import PHONE_CONTEXT_COLLISION
from .phone_shortcut import verified_qr
from .phone_sms_gateway import digest

PORT = 18869
COMMAND = 'stella-notice-v1'
MAX_BYTES = 48000
TOKEN = re.compile(r'[A-Za-z0-9_-]{32}')
PHONE_NUMBER = re.compile(r'(?:[0-9]{1,64}|\+[0-9]{1,63})')
TRIAL = re.compile(r'TRIAL\|([0-9a-f]{32})\|([0-9]{4})\|([0-9a-fA-F]{64})\|(FIRST|RETRY)')
# Winsock can expose its native numbers even when errno uses POSIX values.
TRANSIENT_BIND_ERRORS = {errno.EADDRINUSE, errno.EADDRNOTAVAIL, 10048, 10049}


def host_key(folder):
    """Private to the existing secured listener folder, separate from HTTPS and Scriptable."""
    import asyncssh
    if folder.is_symlink() or folder.is_junction():
        raise ValueError
    path = folder / 'shortcut-host.key'
    if os.name == 'nt':
        from .windows_secrets import _crypt
    if not path.exists():
        key = asyncssh.generate_private_key('ssh-ed25519').export_private_key()
        fd, tmp = tempfile.mkstemp(dir=folder, prefix='.shortcut-')
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(_crypt(key) if os.name == 'nt' else key)
                out.flush()
                os.fsync(out.fileno())
            os.link(tmp, path)
        finally:
            os.unlink(tmp)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 4096 or (os.name != 'nt' and info.st_mode & 0o077):
        raise ValueError
    data = path.read_bytes()
    return asyncssh.import_private_key(_crypt(data, decrypt=True) if os.name == 'nt' else data)


def notice(frame, device):
    # Sender is taken from the trigger's Sender property, never parsed out of text.
    tag, recipient, sender, event, encoded = frame.split('|')
    if (recipient != device or not re.fullmatch('[0-9a-fA-F]{64}', event) or len(encoded) > 44000):
        raise ValueError
    if tag == 'CONTENT' and PHONE_NUMBER.fullmatch(sender):
        # phone_sms.save applies the same sender-independent policy as Android.
        mode = 'auto_content'
    elif tag == 'NOTICE' and sender in ('12368', '+8612368'):
        # Old pending files must retain their original normalized receipt digest.
        mode, sender = 'auto', '12368'
    else:
        raise ValueError
    raw = base64.b64decode(encoded, validate=True)
    if base64.b64encode(raw).decode('ascii') != encoded:
        raise ValueError
    body = raw.decode('utf-8')
    if mode == 'auto_content' and re.match(PHONE_CONTEXT_COLLISION, body, re.S):
        raise ValueError
    return dict(id=event.lower(), sender=sender, body=body, mode=mode, received_at='')


class AppleInbox:
    """Only bind a selected LAN address after a request, or to restore an existing grant."""
    def __init__(self, manager):
        self.manager = manager
        self.listener = None
        self.connections = set()
        self.address = ''
        self.fingerprint = ''
        self.trials = {}  # Temporary desktop observations, never part of a saved grant.
        self._clear_failure()

    def _clear_failure(self):
        self.failed = False
        self._retry_at = None
        self._retry_delay = 0

    @staticmethod
    def trial_ready(device):
        return bool(device and device.get('apple_digest') and device.get('automatic') is True
                    and device.get('apple_content') is True and device.get('apple_trial') is True
                    and device.get('test') and device.get('confirmed')
                    and device['confirmed'] == device.get('attempt'))

    def expire_trials(self, now):
        m = self.manager
        for key, trial in tuple(self.trials.items()):
            device = m.sms.devices.get(key)
            if (not m.enabled or now >= trial['expires_at'] or not self.trial_ready(device)
                    or not m.valid(device, now)):
                del self.trials[key]

    def trial_action(self, data):
        m = self.manager
        key, phase = data.get('id'), data.get('phase')
        device = m.sms.devices.get(key) if isinstance(key, str) else None
        now = int(time.time())
        if not self.trial_ready(device) or not m.valid(device, now):
            return '请在这部 iPhone 上运行「Stella 司法收件」，再开始测试。'
        # A disconnected desktop can still discard this round locally.
        if not m.enabled or (phase != 'stop' and (
                not m.running or self.failed or self.listener is None
                or self.address != m.ip or self.address not in m.networks)):
            return '请先恢复手机同步，再开始测试。'
        trial = self.trials.get(key)
        if phase == 'start' and set(data) == {'id', 'phase'}:
            # A second click invalidates the previous round, including delayed unlocks.
            number = secrets.randbelow(9999 if trial else 10000)
            if trial and number >= int(trial['code']):
                number += 1
            self.trials[key] = dict(code=f'{number:04d}', expires_at=now + 600, unlocked=False,
                                    arrived=0, delivery='', before_unlock=False)
        elif (phase not in ('unlock', 'stop') or set(data) != {'id', 'phase', 'code'}
              or not trial or now >= trial['expires_at'] or data['code'] != trial['code']):
            return '这轮测试已失效，请查看电脑上的最新提示。'
        elif phase == 'unlock':
            trial['unlocked'] = True
        else:
            del self.trials[key]

    def _accept_trial(self, auth, frame):
        match = TRIAL.fullmatch(frame)
        if not match or match[1] != auth['id'] or not self.trial_ready(auth):
            return None
        key, code, event, delivery = match.groups()
        now = int(time.time())
        self.expire_trials(now)
        trial = self.trials.get(key)
        if trial and trial['code'] == code and not trial['arrived']:
            trial.update(arrived=now, delivery=delivery.lower(), before_unlock=not trial['unlocked'])
            self.manager.signal()
        # Even a late test packet can leave the phone's queue. No inbox receipt or activity.
        return f'TESTED|{key}|{event}|{code}'

    def authorized(self, supplied):
        m = self.manager
        now = time.time()
        if not m.enabled or not m.running or self.address not in m.networks:
            return None
        ticket = m.sms.invite
        if (ticket and ticket.get('apple') and ticket['address'] == self.address
                and now < ticket['expires_at'] and hmac.compare_digest(ticket['digest'], supplied)):
            return ticket
        return next((d for d in m.sms.devices.values() if d.get('apple_digest')
                     and m.valid(d, now) and hmac.compare_digest(d['apple_digest'], supplied)), None)

    async def accept(self, address, supplied, packet):
        if not packet or len(packet) > MAX_BYTES:
            return None
        m = self.manager
        async with m.lock:
            auth = self.authorized(supplied)
            if not auth or address != self.address:
                return None
            try:
                frame = packet.decode('ascii').removesuffix('\n').removesuffix('\r')
                if frame == 'PAIR' and auth.get('apple'):
                    key, secret = secrets.token_hex(16), secrets.token_urlsafe(24)
                    m.sms.devices[key] = dict(id=key, created_at=int(time.time()), native=True,
                                              automatic=True, apple_digest=digest(secret),
                                              attempt=auth['attempt'])
                    try:
                        m.save()
                    except OSError:
                        m.sms.devices.pop(key)
                        return None
                    m.sms.invite = None
                    m.signal()
                    return f'LINK|{address}|{key}|{secret}'
                if not auth.get('apple_digest'):
                    return None
                key = auth['id']
                live_check = frame == 'CHECK-CONTENT-3|' + key
                trial_check = frame == 'CHECK-CONTENT-2|' + key
                content_check = live_check or trial_check or frame == 'CHECK-CONTENT|' + key
                if content_check and auth.get('automatic') is not True:
                    return None
                if content_check or frame == 'CHECK|' + key:
                    now = int(time.time())
                    if (not auth.get('test') or (content_check and auth.get('apple_content') is not True)
                            or (trial_check and auth.get('apple_trial') is not True)
                            or (live_check and auth.get('apple_live') is not True)):
                        # Updating the desktop alone must not change existing
                        # grants. The new workflow must confirm from the phone.
                        updated = dict(auth, confirmed=auth['attempt'], test=now)
                        if content_check:
                            updated['apple_content'] = True
                        if trial_check:
                            updated['apple_trial'] = True
                        if live_check:
                            updated['apple_live'] = True
                        m.sms.devices[key] = updated
                        try:
                            m.save()
                        except OSError:
                            m.sms.devices[key] = auth
                            return None
                    else:
                        m.sms.activity(auth, now, {'test': True})
                    m.signal()
                    return 'READY|' + key
                if not auth.get('test'):
                    return None
                if frame.startswith('TRIAL|'):
                    return self._accept_trial(auth, frame)
                # The envelope never becomes part of the stored item or its
                # digest. A lost reply can be retried from the same old outbox.
                delivery = None
                if frame.startswith(('LIVE|', 'BACKLOG|')):
                    if auth.get('apple_live') is not True or auth.get('automatic') is not True:
                        return None
                    delivery, frame = frame.split('|', 1)
                    if delivery == 'LIVE' and not frame.startswith('CONTENT|'):
                        return None
                item = notice(frame, key)
                if item['mode'] == 'auto_content' and not (
                        auth.get('automatic') is True and auth.get('apple_content') is True):
                    return None
                result = await m.sms.commit(auth, item, delivery=delivery)
                m.sms.activity(auth, int(time.time()), result)
                return 'SAVED|' + key + '|' + result['id'] + '|' + result['receipt']
            except (ValueError, UnicodeError, binascii.Error, HTTPException):
                return None

    def stop(self):
        self._clear_failure()
        if not self.manager.enabled:
            self.trials.clear()
        self.address = ''
        self.fingerprint = ''
        if self.listener:
            self.listener.close()
            self.listener = None
        for conn in tuple(self.connections):
            conn.abort()
        self.connections.clear()

    async def reconcile(self):
        m = self.manager
        now = time.time()
        self.expire_trials(now)
        active = any(d.get('apple_digest') and m.valid(d, now) for d in m.sms.devices.values())
        invitation = m.sms.invite
        waiting = (invitation and invitation.get('apple') and invitation.get('address') == m.ip
                   and invitation['expires_at'] > now)
        if not m.enabled or not m.running or m.ip not in m.networks or not (active or waiting):
            self.stop()
            return
        # Use the existing network tick. An explicit desktop retry clears
        # failed and can run immediately. No timers survive a pause or revoke.
        if self.listener or (self.failed and (self._retry_at is None or time.monotonic() < self._retry_at)):
            return
        try:
            await self.start(m.ip)
        except (OSError, ValueError, RuntimeError) as exc:
            # Missing dependencies, bad key material and permissions need
            # attention. Only temporary bind failures should retry on their own.
            self.address = self.fingerprint = ''
            self.failed = True
            self._retry_at = None
            if isinstance(exc, OSError) and (
                    exc.errno in TRANSIENT_BIND_ERRORS or getattr(exc, 'winerror', None) in TRANSIENT_BIND_ERRORS):
                self._retry_delay = min(self._retry_delay * 2 or 3, 60)
                self._retry_at = time.monotonic() + self._retry_delay

    async def invite(self, address):
        await self.start(address)
        token, qr = await asyncio.to_thread(verified_qr, lambda: secrets.token_urlsafe(24),
                                            'S27|' + address + '|', 240)
        return dict(qr=qr, apple=True, iphone=True, automatic=True, address=address,
                    digest=digest(token), attempt=secrets.token_hex(8), fingerprint=self.fingerprint,
                    expires_at=int(time.time()) + 120)

    async def start(self, address):
        m = self.manager
        if not address or address not in m.networks or not m.running:
            raise RuntimeError('请将手机和电脑连到同一个 Wi-Fi。')
        if self.listener and self.address == address:
            return
        if self.listener:
            self.stop()
        try:
            import asyncssh
            key = await asyncio.to_thread(host_key, m.folder)
        except (ImportError, ValueError, OSError) as exc:
            raise RuntimeError('这台电脑暂时无法接收 iPhone 短信，请检查 Stella 更新。') from exc
        self.address = address
        self.fingerprint = key.get_fingerprint('sha256')
        self.listener = await asyncssh.create_server(
            lambda: _receiver(asyncssh, self, address), address, PORT,
            server_host_keys=[key], config=None, encoding=None, allow_pty=False,
            login_timeout=10, password_auth=True, public_key_auth=False, kbdint_auth=False,
            host_based_auth=False, gss_auth=False, gss_kex=False, authorized_client_keys=None,
            agent_forwarding=False, x11_forwarding=False, allow_scp=False, sftp_factory=None,
            rdns_lookup=False, line_editor=False, accept_env=[], window=65536)
        self._clear_failure()


def _receiver(ssh, inbox, address):
    # The iPhone action calls this an SSH script. Only the fixed protocol label
    # is accepted. No process, interpreter, terminal or system login is created.
    class Receiver(ssh.SSHServer):
        supplied = ''
        used = False
        timeout = None

        def connection_made(self, conn):
            self.conn = conn
            peer = conn.get_extra_info('peername')
            network = inbox.manager.networks.get(address)
            if (not peer or address != inbox.address or not network or len(inbox.connections) >= 8
                    or ipaddress.ip_address(peer[0]) not in network):
                conn.abort()
                return
            inbox.connections.add(conn)
            self.timeout = asyncio.get_running_loop().call_later(20, conn.abort)

        def connection_lost(self, exc):
            if self.timeout is not None:
                self.timeout.cancel()
            inbox.connections.discard(self.conn)

        def password_auth_supported(self):
            return True

        def validate_password(self, username, password):
            if username != 'stella' or not TOKEN.fullmatch(password):
                return False
            candidate = digest(password)
            if not inbox.authorized(candidate):
                return False
            self.supplied = candidate
            return True

        def session_requested(self):
            if self.used or not self.supplied:
                return False
            self.used = True
            return Session(self.supplied)

    class Session(ssh.SSHServerSession):
        def __init__(self, supplied):
            self.supplied = supplied
            self.buffer = bytearray()
            self.accepted = False
            self.task = None

        def connection_made(self, chan):
            self.chan = chan

        def pty_requested(self, *args):
            return False

        def exec_requested(self, command):
            self.accepted = command == COMMAND
            return self.accepted

        def data_received(self, data, datatype):
            if (not self.accepted or datatype is not None or self.task
                    or len(self.buffer) + len(data) > MAX_BYTES):
                self.accepted = False
                self.chan.abort()
                return
            self.buffer.extend(data)
            if self.buffer.endswith(b'\n'):
                self.finish()

        def eof_received(self):
            if self.accepted:
                self.finish()
                return True
            return False

        def finish(self):
            if self.task is None:
                self.task = asyncio.create_task(self.respond())

        async def respond(self):
            try:
                reply = await inbox.accept(address, self.supplied, bytes(self.buffer))
                if reply:
                    self.chan.write(reply.encode('ascii'))
                    self.chan.exit(0)
                else:
                    self.chan.exit(1)
            except Exception:
                # The write or connection may fail after an inbox commit. Do
                # not expose a traceback or SMS, and let the same ID retry.
                self.chan.close()
            finally:
                self.buffer.clear()

    return Receiver()

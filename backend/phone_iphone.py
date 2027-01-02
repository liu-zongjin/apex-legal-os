"""An iPhone can submit encrypted notices only. Never exchange a private key."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import stat
import tempfile

from starlette.exceptions import HTTPException


def _identity(manager, *, create=False):
    # Retain the same identity across LAN address changes and TLS renewals.
    # The listener has already secured this directory for the local account.
    try:
        from nacl.public import PrivateKey
    except (ImportError, OSError) as exc:
        raise RuntimeError('请先更新 Stella 的运行环境，再连接 iPhone。') from exc
    folder = manager.folder
    path = folder / 'iphone-recipient.key'
    if folder.is_symlink() or folder.is_junction() or path.is_symlink():
        raise ValueError
    if os.name == 'nt':
        from .windows_secrets import _crypt
    if create and not path.exists():
        if any(d.get('iphone_public') for d in manager.sms.devices.values()):
            raise RuntimeError('这台电脑的收件凭据已丢失。请保留手机上的待发短信，先恢复原电脑的配置。')
        data = bytes(PrivateKey.generate())
        if os.name == 'nt':
            data = _crypt(data)
        fd, name = tempfile.mkstemp(dir=folder, prefix='.iphone-')
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(name, path)  # no overwrite, even on competing startup
        finally:
            os.unlink(name)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 4096 or (os.name != 'nt' and info.st_mode & 0o077):
        raise ValueError
    data = path.read_bytes()
    return PrivateKey(_crypt(data, decrypt=True) if os.name == 'nt' else data)


def _encode(raw):
    return base64.b64encode(raw).decode('ascii')


def invitation(manager, ip):
    from .phone_shortcut import verified_qr
    public = _identity(manager, create=True).public_key
    # A 192-bit one-use ticket keeps even a 15-character IPv4 address within
    # QR version 6 at medium error correction. Check both sizes before display.
    return verified_qr(lambda: secrets.token_urlsafe(24), f'SIP1|{ip}|{_encode(bytes(public))}|', 240)


def _open(manager, data):
    if set(data) != {'peer', 'box'} or not all(isinstance(x, str) for x in data.values()):
        raise ValueError
    raw = base64.b64decode(data['peer'], validate=True)
    if len(raw) != 32 or _encode(raw) != data['peer']:
        raise ValueError
    wire = base64.b64decode(data['box'], validate=True)
    key = _identity(manager)
    from nacl.public import Box, PublicKey
    box = Box(key, PublicKey(raw))
    body = json.loads(box.decrypt(wire))
    if not isinstance(body, dict) or type(body.get('v')) is not int or body.pop('v') != 1:
        raise ValueError
    return body, box, _encode(wire[:Box.NONCE_SIZE])


async def deliver(channel, data, now, host):
    """Caller holds the listener lock through verification, commit and receipt."""
    from .phone_sync import _error, _json
    manager = channel.manager
    try:
        message, box, nonce = _open(manager, data)
    except Exception:
        return _error('无法确认收件电脑或手机。请重新检查连接。', 401)
    peer = data['peer']
    action = message.pop('action', None)
    entry = next((d for d in channel.devices.values() if d.get('iphone_public') == peer), None)
    if action == 'pair':
        token = message.get('token')
        invite = channel.invite
        if (not invite or not invite.get('iphone') or invite.get('apple') or invite['address'] != host
                or set(message) != {'token'} or not isinstance(token, str)
                or not hmac.compare_digest(invite['digest'], hashlib.sha256(token.encode()).hexdigest())):
            return _error('请用手机扫描电脑上最新的连接码。', 401)
        if not entry:
            key = secrets.token_hex(16)
            entry = dict(id=key, created_at=now, automatic=True, iphone_public=peer, native=True)
            channel.devices[key] = entry
            try:
                manager.save()
            except OSError:
                channel.devices.pop(key)
                return _error('电脑未保存连接。请重试。', 503)
        entry['attempt'] = invite['attempt']
        channel.invite = None
        result = dict(device=entry['id'], workspace=manager.workspace)
        manager.signal()
    else:
        if not entry:
            return _error('请在电脑检查 iPhone 授权。', 401)
        identity = dict(device=entry['id'], workspace=manager.workspace)
        if any(message.pop(k, None) != val for k, val in identity.items()):
            return _error('请连接原来的电脑。', 409)
        if action == 'check' and not message:
            result = dict(**identity, test=True)
        elif action == 'send' and set(message) == {'notice'}:
            item = message['notice']
            if not isinstance(item, dict) or item.get('mode') != 'auto' or item.get('sender') != '12368':
                return _error('只接收 12368 司法通知。', 422)
            try:
                result = await channel.commit(entry, item)
            except HTTPException as exc:
                return _error(exc.detail, exc.status_code)
            except Exception:
                return _error('电脑未确认收妥，请稍后重试。', 503)
        else:
            return _error('只允许投递司法通知。', 403)
        if action == 'check':
            entry['confirmed'] = entry.get('attempt')
        channel.activity(entry, now, result)
    # Bind every response to the exact encrypted request, including retransmissions.
    payload = json.dumps(dict(result, reply=nonce, v=1), separators=(',', ':')).encode()
    return _json({'box': _encode(box.encrypt(payload))})

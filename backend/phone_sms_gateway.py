"""Separate, send-only credential for the LAN listener. Never proxies desktop APIs."""
import asyncio
import hashlib
import hmac
import secrets
from pathlib import Path
import time

from starlette.exceptions import HTTPException
from starlette.responses import Response

from . import phone_sms


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class SMSChannel:
    def __init__(self, manager):
        self.manager = manager
        self.invite = None
        self.devices = {}
        self.ocr = asyncio.Semaphore(1)

    def expire(self, now):
        if self.invite and now >= self.invite['expires_at']:
            self.invite = None
        self.devices = {k: v for k, v in self.devices.items() if self.manager.valid(v, now)}

    def status(self):
        devices = []
        apple = self.manager.apple
        apple.expire_trials(time.time())
        for d in self.devices.values():
            item = dict(id=d['id'], created_at=d['created_at'], automatic=d.get('automatic', False),
                        test=d.get('test', 0), received=d.get('received', 0), expires_at=self.manager.deadline(d))
            if d.get('iphone_public'):
                item.update(iphone=True, confirmed=d.get('confirmed'))
            if d.get('apple_digest'):
                item.update(apple=True, confirmed=d.get('confirmed'))
                if d.get('apple_content') is True and item['test']:
                    item['content_ready'] = True
                    if d.get('apple_live') is True:
                        item.update(notice_ready=True, delivered_at=d.get('apple_delivered', 0),
                                    retried_at=d.get('apple_retried', 0))
                if apple.trial_ready(d):
                    item['trial_ready'] = True
                    if d['id'] in apple.trials:
                        item['trial'] = apple.trials[d['id']].copy()
                if not item['test']:
                    # PAIR consumed the QR, but the iPhone still needs to CHECK.
                    item.update(pending_attempt=d['attempt'], fingerprint='' if apple.failed else apple.fingerprint)
            devices.append(item)
        return {'pairing': ({k: v for k, v in self.invite.items() if k != 'digest'} if self.invite else None),
                'devices': devices}

    def revoke(self, identity):
        old = self.devices.pop(identity, None)
        if old is None:
            raise RuntimeError('该短信授权已移除。')
        try:
            self.manager.save()
        except OSError:
            self.devices[identity] = old
            raise
        self.manager.apple.trials.pop(identity, None)

    async def commit(self, entry, data, *, delivery=None):
        m = self.manager
        key = entry['id']
        args = (m.workspace, key, data) if delivery is None else (m.workspace, key, data, delivery)
        result = await asyncio.to_thread(m.app.state.save_phone_sms, *args)
        # Only a new inbox row counts. Neither a check nor an ACK replay
        # (including a late retry of a live delivery) advances this clock.
        if result.pop('_inserted', False) and delivery in ('LIVE', 'BACKLOG'):
            entry['apple_delivered' if delivery == 'LIVE' else 'apple_retried'] = int(time.time())
        if result['receipt'] != entry.get('last_receipt'):
            entry['last_receipt'] = result['receipt']
            m.publish(('judicial',), key)
        return result

    def activity(self, entry, now, result):
        entry['test' if result.get('test') else 'received'] = now
        try:
            self.manager.save()
        except OSError:
            pass  # A lost last-seen timestamp cannot invalidate a durable receipt.

    async def gateway(self, request, native):
        from .phone_sync import _body, _json, _error, COOKIE_WINDOW
        path = request.url.path
        if request.method == 'GET' and path in ('/phone-sms', '/phone-sms.js'):
            script = path.endswith('.js')
            asset = 'phone-sms.js' if script else 'phone-sms.html'
            return Response((Path(__file__).resolve().parents[1] / 'frontend' / asset).read_bytes(),
                            media_type='application/javascript' if script else 'text/html',
                            headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
                                     'X-Content-Type-Options': 'nosniff',
                                     'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'; connect-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'none'"})
        if request.method != 'POST' or request.headers.get('x-stella-sms') != 'send-v1':
            return _error('仅支持本设备投递。', 403)
        limit = 65536 if path == '/phone-sms/iphone' else 48000 if path == '/phone-sms/send' else 2048
        data = await _body(request, limit) if path != '/phone-sms/preview' else {}
        if data is None:
            return _error('请检查发送内容。')
        m = self.manager
        # No lock while reading a network request. Revalidate authorization
        # under the same lock as revocation immediately before committing.
        if m.lock.locked():
            return _error('连接状态正在变化，稍后重试。', 503)
        async with m.lock:
            now = int(time.time())
            self.expire(now)
            if not m.enabled or not m.running:
                return _error('同步已暂停。', 403)
            if path == '/phone-sms/iphone':
                if not native:
                    return _error('仅支持 iPhone 专用投递。', 403)
                from .phone_iphone import deliver
                return await deliver(self, data, now, request.url.hostname)
            if path == '/phone-sms/pair':
                token = data.get('token')
                if (not isinstance(token, str) or not self.invite or self.invite.get('iphone')
                        or (self.invite.get('automatic') and (not native or request.url.hostname != self.invite['address']))
                        or not hmac.compare_digest(self.invite['digest'], digest(token))):
                    return _error('请重新扫描电脑上的短信专用二维码。', 401)
                key, secret = secrets.token_hex(16), secrets.token_urlsafe(32)
                entry = dict(id=key, created_at=now, digest=digest(secret), native=native,
                             automatic=self.invite.get('automatic', False))
                self.devices[key] = entry
                try:
                    m.save()
                except OSError:
                    self.devices.pop(key)
                    return _error('电脑未能保存授权。', 503)
                self.invite = None
                result = dict(device=key, workspace=m.workspace)
                if native:
                    return _json(dict(result, token=secret))
                response = _json(result)
                until = m.deadline(entry)
                response.set_cookie(phone_sms.COOKIE, secret, max_age=until - now if until else COOKIE_WINDOW,
                                    secure=True, httponly=True, samesite='strict')
                return response
            secret = (request.headers.get('x-stella-sms-token', '') if native
                      else request.cookies.get(phone_sms.COOKIE, ''))
            supplied = digest(secret)
            entry = next((d for d in self.devices.values() if not d.get('iphone_public') and not d.get('apple_digest')
                          and d['native'] == native
                          and hmac.compare_digest(d['digest'], supplied)), None)
            if not entry:
                return _error('请在电脑检查短信授权。待发内容仍保留在本机。', 401)
            key = entry['id']
            identity = dict(device=key, workspace=m.workspace)
            if path == '/phone-sms/status':
                return _json(identity)
            if any(request.headers.get('x-stella-' + name) != value for name, value in identity.items()):
                return _error('电脑或授权已变化，请核对原设备。', 409)
            if path in ('/phone-sms/test', '/phone-sms/send'):
                result = dict(identity, test=True)
                if path.endswith('/send'):
                    mode = data.get('mode')
                    if mode == 'auto_content' and not (native and entry.get('automatic') is True):
                        return _error('请使用安卓助手的自动收件授权。', 422)
                    if entry.get('automatic') and mode not in ('auto', 'auto_content'):
                        return _error('自动收件授权仅接受司法通知。', 422)
                    # The manual code does not confer automatic access, even on a native client.
                    # Earlier native lab grants have no mode flag and retain their existing scope.
                    if (not native or entry.get('automatic') is False) and data.get('mode') != 'reviewed':
                        return _error('请先核对通知。', 422)
                    try:
                        result = await self.commit(entry, data)
                    except HTTPException as exc:
                        return _error(exc.detail, exc.status_code)
                    except Exception:
                        return _error('电脑尚未确认收妥，请稍后重试。', 503)
                self.activity(entry, now, result)
                return _json(result)
        if path == '/phone-sms/preview' and not native:
            if self.ocr.locked():
                return _error('识别正在进行，请稍候。', 429)
            async with self.ocr:
                raw = bytearray()
                async for block in request.stream():
                    if len(raw) + len(block) > 6 * 1024 * 1024:
                        return _error('请裁剪至 6 MB 以内。', 413)
                    raw.extend(block)
                if not m.enabled or self.devices.get(key) is not entry or not m.valid(entry, time.time()):
                    return _error('授权已失效。', 401)
                try:
                    return _json(dict(text=await asyncio.to_thread(phone_sms.recognize, bytes(raw))))
                except HTTPException as exc:
                    return _error(exc.detail, exc.status_code)
        return _error('该授权仅可投递司法通知。', 403)

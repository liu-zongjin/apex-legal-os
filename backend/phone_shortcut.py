"""Temporary, grant-free LAN downloads of approved mobile files."""
import asyncio
import base64
import hashlib
import secrets
from pathlib import Path
from urllib.parse import quote

from starlette.responses import HTMLResponse, Response
from . import phone_android
from .phone_sync_material import qr_data_uri


FILE = Path(__file__).resolve().parents[1] / 'phone-companion' / 'shortcuts' / 'StellaSMS.shortcut'
SHA256 = 'bd25d1cb91206678362de4087081722bcde8e38c3f76b81a96493fbc3e4825d4'
INBOX_FILE = FILE.with_name('StellaInbox.shortcut')
INBOX_SHA256 = '9ba595cb56aedf08273d99a1343b33c0a4da7cac135c34675682d245c17a9b35'
APPLE_FILE = FILE.with_name('StellaApple.shortcut')
APPLE_NAME = 'Stella 司法收件'
# The system link is identical on every computer. Neither a downloaded
# file nor an external URL can choose a destination or grant access.
APPLE_SCANNER = 'shortcuts://run-shortcut?name=' + quote(APPLE_NAME) + '&input=text&text=STELLA-OPEN-SCANNER'
# This link only opens the editor. It must never run a delivery, scan, or
# carry an invitation. Shortcuts owns the switches on each iPhone.
APPLE_EDITOR = 'shortcuts://open-shortcut?name=' + quote(APPLE_NAME)
APPLE_SHA256 = 'c77446e356f03b4e0307feb3b56d1ac06dd6975a0e45aa754bb06fa98abe27d2'
REPAIR_FILE = FILE.with_name('StellaRepair.shortcut')
REPAIR_SHA256 = 'e215ff0119b9ddb5d77601720a44ff5770ef6e47b6d4d720cdc3591029f5c175'
PROBE_FILE = FILE.with_name('StellaCheck.shortcut')
PROBE_SHA256 = '39b8285111171dcaf23fa7335cf94d835f6ff13583f78bb829ea37f6cebfcbe1'
PROBE_BODY = b'STELLA-CHECK-1'
STORE = 'https://apps.apple.com/cn/app/scriptable/id1405459188'
PREFIX = '/phone-sms/shortcut/'
TTL = 120
QR_WIDTH = 225


def _path(probe=False, page=False):
    return PREFIX + ('test-' if probe else '') + secrets.token_urlsafe(18) + ('' if page else '.shortcut')


def _make_qr(origin, probe=False, page=False):
    return verified_qr(lambda: _path(probe, page), origin, QR_WIDTH)


def _apple_page(ticket=None, *, head=False):
    # A camera scan opens a document, never a blank attachment tab. Only the
    # fixed, same-origin link for this ticket can retrieve the signed file.
    title = '这个码已失效'
    details = '请回到电脑，在 Stella 里重新显示添加码，再用 iPhone 相机扫一扫。'
    button = ''
    if ticket:
        title = 'Stella 重新连接' if ticket.get('repair') else APPLE_NAME
        url = quote(ticket['path']) + '.shortcut'
        # The attachment supplies its own name. An expired ticket should
        # display the recovery page, never save HTML as a .shortcut file.
        button = f'<a href="{url}">下载「{title}」</a>'
        details = '下载后，点 Safari 的下载箭头，打开同名文件，点「添加快捷指令」。然后回到电脑继续。'
    content = f'{button}<p>{details}</p>'
    if ticket and not ticket.get('repair'):
        scanner = APPLE_SCANNER.replace('&', '&amp;')
        content = f"""<section>
<p>打开下载的文件，点「添加快捷指令」。接下来看电脑上的提示。</p>
{button}<p class="note">手机先筛选，只向配对电脑发送疑似司法短信和号码。请保留原短信。</p></section>
<section><h2>已经添加过？</h2>
<p>在自己的电脑上点「显示连接码」，再点下面的按钮。</p>
<a href="{scanner}">打开扫码</a>
<details><summary>没打开相机？</summary>
<p>打开「快捷指令」，点「{APPLE_NAME}」右上角的 ▶。名字后面有数字也可以。如有选项，点「扫码连接电脑」。</p>
<p>只更新时，点电脑上的「沿用已有连接」，不用扫码。</p></details></section>
<section><h2>电脑显示「iPhone 已连接」？</h2>
<a href="{APPLE_EDITOR}">打开收件设置</a>
<details><summary>怎么开自动收件？</summary>
<p>看电脑提示，找到对应的一栏，点蓝色 ❯。打开「自动化」，保持「运行前确认」关闭。已经开好的不用改。</p>
<p>只开第一栏，只会检查含「法」的新短信，可能漏收仲裁等通知。</p>
<p>想尽量收全，请把前 7 项都设成上绿下灰。最后一项是每天补发，只补发已暂存的通知。</p>
<p>如果打开了旧版，回到「快捷指令」，点刚添加的「{APPLE_NAME}」卡片中间。名字后面有数字也可以。</p></details></section>"""
    response = HTMLResponse(f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>
body{{margin:0 auto;padding:22px 20px;max-width:26rem;font:16px/1.5 system-ui;color:#262426}}
strong{{color:#963832;font-size:14px}}h1{{font-size:1.45em;margin:4px 0 18px}}
section+section{{margin-top:14px;padding-top:14px;border-top:1px solid #eadede}}
h2{{margin:0;font-size:1.12em}}p{{margin:8px 0;color:#585454}}
a{{display:block;text-align:center;margin-top:10px;padding:13px 6px;border-radius:12px;color:white;
background:#963832;text-decoration:none;font-weight:600}}
section+section a{{background:#f9eeee;color:#852523}}
.note{{font-size:14px}}summary{{color:#852523;padding:10px 0;cursor:pointer}}
</style><main><strong>Stella · 司法短信</strong><h1>{title}</h1>{content}</main></html>""",
        status_code=200 if ticket else 404, headers={
            'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer',
            'X-Content-Type-Options': 'nosniff',
            'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        })
    if head:
        response.body = b''
    return response


def verified_qr(generate, prefix, width):
    # Only on explicit request. Some masks don't decode reliably after resizing.
    try:
        import cv2
        import numpy
    except ImportError as exc:
        raise RuntimeError('无法载入二维码组件，请改用「保存到电脑」。') from exc
    for _ in range(8):
        path = generate()
        url = prefix + path
        qr = qr_data_uri(url)
        data = base64.b64decode(qr.split(',', 1)[1], validate=True)
        try:
            image = cv2.imdecode(numpy.frombuffer(data, numpy.uint8), cv2.IMREAD_GRAYSCALE)
            shown = cv2.resize(image, (width, width), interpolation=cv2.INTER_NEAREST)
            reader = cv2.QRCodeDetector()
            if all(reader.detectAndDecode(item)[0] == url for item in (shown, image)):
                return path, qr
        except cv2.error:
            continue
    raise RuntimeError('没能生成清晰的二维码，请重新点击。')


def _checked_file(inbox=False, apple=False, probe=False, repair=False):
    file, expected = (INBOX_FILE, INBOX_SHA256) if inbox else (FILE, SHA256)
    if apple:
        file, expected = APPLE_FILE, APPLE_SHA256
    if probe:
        file, expected = PROBE_FILE, PROBE_SHA256
    if repair:
        if not apple or inbox or probe:
            raise RuntimeError('请单独选择「重新连接」。')
        file, expected = REPAIR_FILE, REPAIR_SHA256
    try:
        with file.open('rb') as stream:
            data = stream.read(65537)
    except OSError as exc:
        raise RuntimeError('本机缺少快捷指令内测文件，请检查 Stella 版本。') from exc
    if not data.startswith(b'AEA1') or hashlib.sha256(data).hexdigest() != expected:
        raise RuntimeError('快捷指令文件校验失败，请勿添加。')
    return data


def attachment(head=False, *, inbox=False, apple=False, probe=False, repair=False):
    data = _checked_file(inbox, apple, probe, repair)
    filename = quote('Stella 法院短信.shortcut' if inbox else 'Stella 试收短信.shortcut')
    fallback = 'StellaInbox' if inbox else 'StellaSMS'
    if apple:
        filename, fallback = quote(APPLE_NAME + '.shortcut'), 'StellaApple'
    if repair:
        filename, fallback = quote('Stella 重新连接.shortcut'), 'StellaRepair'
    if probe:
        filename, fallback = quote('Stella 连接测试.shortcut'), 'StellaCheck'
    return Response(b'' if head else data, media_type='application/octet-stream', headers={
        'Content-Disposition': f"attachment; filename=\"{fallback}.shortcut\"; filename*=UTF-8''{filename}",
        'Content-Length': str(len(data)), 'Cache-Control': 'no-store',
        'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff',
    })


class ShortcutDownload:
    def __init__(self):
        self.only = False
        self.ticket = self.timer = None

    @property
    def android(self):
        return bool(self.ticket and self.ticket.get('android'))

    def clear(self):
        self.ticket = None
        if self.timer:
            self.timer.cancel()
            self.timer = None

    async def close(self, manager):
        self.clear()
        if self.only and not manager.enabled:
            await manager.stop()

    async def _timeout(self, manager, ticket):
        async with manager.lock:
            if self.ticket is ticket:
                await self.close(manager)

    async def issue(self, manager, *, inbox=False, apple=False, probe=False, android=False, repair=False, use_ip=False):
        from .phone_sync import lan_addresses, time, PORT
        issued = False
        try:
            if android:
                await asyncio.to_thread(phone_android.package, phone_android.ROOT)
            else:
                _checked_file(inbox, apple, probe, repair)
            addresses = lan_addresses()
            if not addresses:
                raise RuntimeError('请先连接同一可信局域网。')
            # Set the gate before opening the socket, even when old grants exist.
            self.only = not manager.enabled
            if self.only:
                await manager.listen(manager.ip if manager.ip in addresses else next(iter(addresses)))
            else:
                await manager.follow_network()
            if not manager.running:
                raise RuntimeError('请先检查电脑的局域网连接。')
            # A named Mac keeps its TLS identity when DHCP changes. For iPhone
            # let the actual decoder decide whether a longer URL is usable.
            numeric = f'https://{manager.ip}:{PORT}'
            origin = numeric if android or use_ip else manager.url
            if not apple and len(origin) + len(PREFIX) + 24 + len('.shortcut') + (5 if probe else 0) > 84:
                origin = numeric
            try:
                if android:
                    path, qr = await asyncio.to_thread(verified_qr,
                        lambda: phone_android.PREFIX + secrets.token_urlsafe(18) + '.apk', origin, QR_WIDTH)
                elif apple:
                    try:
                        path, qr = await asyncio.to_thread(_make_qr, origin, page=True)
                    except RuntimeError:
                        if origin == numeric:
                            raise
                        origin = numeric
                        path, qr = await asyncio.to_thread(_make_qr, origin, page=True)
                else:
                    path, qr = await asyncio.to_thread(_make_qr, origin, probe)
            except (AttributeError, ImportError) as exc:
                raise RuntimeError('本机二维码组件不可用，请改用「保存到电脑」。') from exc
            self.clear()
            ticket = self.ticket = dict(path=path, origin=origin, qr=qr, expires_at=int(time.time()) + TTL,
                                        downloaded=False, inbox=inbox, apple=apple, probe=probe, checked=False)
            if apple:
                ticket.update(opened=False, using_ip=origin == numeric, can_switch=manager.url != numeric)
            if repair and not android:
                ticket['repair'] = True
            if android:
                ticket.update(android=True, attempt=secrets.token_hex(8))
            self.timer = asyncio.get_running_loop().call_later(
                TTL, lambda: asyncio.create_task(self._timeout(manager, ticket)))
            if self.only and apple:
                manager.start_watching()
            issued = True
        finally:
            # Includes cancellation, unexpected encoder errors and failed refreshes.
            if not issued:
                await self.close(manager)

    def status(self, now):
        if self.ticket and now < self.ticket['expires_at']:
            keys = ('qr', 'expires_at', 'downloaded', 'inbox', 'apple')
            if self.android:
                keys = ('qr', 'expires_at', 'downloaded', 'attempt')
            if self.ticket['probe']:
                keys += ('probe', 'checked')
            if self.ticket.get('repair'):
                keys += ('repair',)
            if self.ticket['apple']:
                keys += ('opened', 'using_ip', 'can_switch')
            return {k: self.ticket[k] for k in keys}
        return None

    async def fetch(self, request, now):
        from .phone_sync import _error, time
        ticket = self.ticket
        path = request.url.path
        apple = ticket and ticket.get('apple')
        file_path = apple and path == ticket['path'] + '.shortcut'
        if (not ticket or request.url.query
                or ticket['origin'] != 'https://' + request.headers.get('host', '').lower()
                or (ticket['path'] != path and not file_path) or now >= ticket['expires_at']
                or (apple and request.scope.get('raw_path') != path.encode())):
            if path.startswith(PREFIX) and request.method == 'GET' and 'text/html' in request.headers.get('accept', ''):
                return _apple_page()
            return _error('二维码已失效，请在电脑重新显示。', 404)
        if self.android:
            if request.method not in ('GET', 'HEAD') or request.scope.get('raw_path') != ticket['path'].encode():
                return _error('请用手机相机扫描安装码。', 403)
            try:
                result = await asyncio.to_thread(phone_android.attachment, request.method == 'HEAD')
            except RuntimeError as exc:
                return _error(str(exc), 503)
            if ticket is not self.ticket or time.time() >= ticket['expires_at']:
                return _error('安装码已失效，请在电脑重新显示。', 404)
            if request.method == 'GET':
                ticket['downloaded'] = True
            return result
        if request.method == 'POST' and ticket['probe']:
            # A native reachability check only. No message or grant is accepted.
            if 'origin' in request.headers or 'sec-fetch-site' in request.headers:
                return _error('请用「Stella 连接测试」扫码。', 403)
            offset = 0
            async for chunk in request.stream():
                if chunk != PROBE_BODY[offset:offset + len(chunk)]:
                    return _error('测试内容不匹配。', 400)
                offset += len(chunk)
            if offset != len(PROBE_BODY):
                return _error('测试内容不完整。', 400)
            if ticket is not self.ticket or time.time() >= ticket['expires_at']:
                return _error('测试码已失效。', 404)
            ticket['checked'] = True
            nonce = ticket['path'][len(PREFIX + 'test-'):-len('.shortcut')]
            return Response('STELLA-OK-' + nonce, media_type='text/plain',
                            headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
        if request.method not in ('GET', 'HEAD'):
            return _error('请用相机扫码添加。', 405)
        if apple and not file_path:
            if request.method == 'GET':
                ticket['opened'] = True
            return _apple_page(ticket, head=request.method == 'HEAD')
        try:
            result = attachment(request.method == 'HEAD', inbox=ticket['inbox'], apple=ticket['apple'],
                                probe=ticket['probe'], repair=ticket.get('repair', False))
        except RuntimeError as exc:
            return _error(str(exc), 503)
        if request.method == 'GET':
            ticket['downloaded'] = True
        return result

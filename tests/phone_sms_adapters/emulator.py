"""Interactive local-only Android emulator fixture. Never use a phone with real messages."""
import asyncio
import base64
import ipaddress
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch

import cv2
from fastapi import FastAPI
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend import judicial_inbox, phone_sms, phone_sync as sync

HOST = '127.0.0.1'
ALIAS = '10.0.2.2'  # Android emulator's NAT route to the loopback adapter
NETWORK = {HOST: ipaddress.ip_network('127.0.0.0/8')}


async def run(root):
    app = FastAPI()

    def db():
        return sqlite3.connect(root/'notices.sqlite')

    judicial_inbox._ensure_schema(db)

    def save(workspace, device, data):
        if data.get('mode') not in ('auto', 'auto_content') or not data.get('body', '').startswith(
                ('【模拟法院】', '【模拟仲裁委员会】', '【模拟测试】')):
            raise phone_sms.HTTPException(422, '只允许合成测试数据')
        return phone_sms.save(db, workspace, device, data)

    app.state.save_phone_sms = save
    issue = sync.ensure_tls
    with patch.object(sync, 'lan_addresses', return_value=NETWORK), \
         patch.object(sync, '_local_name', return_value=''), \
         patch.object(sync, 'ensure_tls', lambda folder, ip, extra: issue(folder, ip, [ALIAS])):
        manager = sync.install_phone_sync(app, root, 19865)

        async def resume():
            await manager.listen(HOST)
            # The emulator uses the alias in Host/SAN. Only 127.0.0.1 is listening.
            manager.hostname = ALIAS
            manager.enabled = True

        try:
            await resume()
            token = secrets.token_urlsafe(32)
            pin = bytes.fromhex(manager.ip_fingerprint.replace(':', ''))
            payload = base64.urlsafe_b64encode(ipaddress.IPv4Address(ALIAS).packed + pin).decode()
            code = sync.qr_data_uri(f'STELLA-SMS-1|{payload}|{token}')
            matrix = cv2.imdecode(np.frombuffer(base64.b64decode(code.split(',')[1]), np.uint8), 0)
            # The AVD portrait camera rotates and crops landscape imagefile sources.
            photo = np.full((960,1280,3), 255, np.uint8)
            patch_qr = cv2.resize(matrix,(294,294),interpolation=cv2.INTER_NEAREST)
            photo[333:627,224:518] = cv2.cvtColor(patch_qr,cv2.COLOR_GRAY2BGR)
            assert cv2.imwrite(str(root/'camera.png'),photo)
            print('Camera fixture', root, flush=True)
            while True:
                try:
                    command = await asyncio.to_thread(input)
                except EOFError:
                    break
                if command == 'arm' and token and not manager.sms.invite:
                    manager.sms.invite = dict(automatic=True, address=ALIAS, digest=sync._digest(token),
                                              expires_at=int(time.time())+120)
                    token = None
                elif command == 'offline':
                    await manager.stop()
                elif command == 'online':
                    await resume()
                elif command == 'revoke':
                    for key in list(manager.sms.devices):
                        manager.sms.revoke(key)
                elif command == 'quit':
                    break
                devices = list(manager.sms.devices.values())
                with db() as conn:
                    records = conn.execute("SELECT count(*) FROM case_manager_judicial_messages WHERE workflow_status='pending'").fetchone()[0]
                    receipts = conn.execute('SELECT count(*) FROM phone_sms_receipts').fetchone()[0] if records else 0
                print(dict(running=manager.running, devices=len(devices),
                           tested=sum(bool(d.get('test')) for d in devices),
                           records=records, receipts=receipts), flush=True)
        finally:
            await manager.shutdown()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='stella-emulator-') as temp:
        asyncio.run(run(Path(temp)))

"""One Mac, anonymous data, ephemeral loopback TLS only. Run with the project venv."""
import asyncio
import base64
import ipaddress
import json
from pathlib import Path
import sqlite3
import ssl
import subprocess
import sys
import tempfile
from unittest.mock import patch

from fastapi import FastAPI
import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from backend import judicial_inbox, phone_sms, phone_sync as sync


async def other_devices(manager, transport, desktop):
    # Node generates only synthetic device events. The Mac harness owns the TLS connections.
    fixtures = json.loads(subprocess.check_output(['node',HERE/'inputs.mjs','--synthetic'], timeout=15))
    assert set(fixtures) == {'android','harmony'}
    ctx = ssl.create_default_context(cafile=str(manager.folder/'phone-cert.pem'))
    async with httpx.AsyncClient(base_url=desktop,transport=transport,
                                headers={'Origin':desktop,'X-Stella-Desktop':'1'}) as control, \
               httpx.AsyncClient(base_url=f'https://127.0.0.1:{sync.PORT}',verify=ctx,trust_env=False,
                                 follow_redirects=False) as phone:
        for platform, messages in fixtures.items():
            assert len(messages) == 20
            automatic = platform == 'android'
            invitation = await control.post(sync.PREFIX+'sms-pair',json={'ip':'127.0.0.1','automatic':automatic})
            token = invitation.json()['sms']['pairing']['qr'].split('|' if automatic else '#')[-1]
            headers = {'X-Stella-SMS':'send-v1'}
            response = await phone.post('/phone-sms/pair',headers=headers,json={'token':token})
            response.raise_for_status()
            auth = response.json()
            headers.update({'X-Stella-SMS-Token':auth['token'], 'X-Stella-Device':auth['device'],
                            'X-Stella-Workspace':auth['workspace']})
            receipts = set()
            for index, notice in enumerate(messages):
                assert notice['mode'] == ('auto_content' if platform == 'android' else 'reviewed')
                item = dict(notice,id=f'test_message_{platform}_{index}')
                reply = await phone.post('/phone-sms/send',headers=headers,json=item)
                reply.raise_for_status()
                ack = reply.json()
                assert all(ack[key] == auth[key] for key in ('workspace','device'))
                assert ack['id'] == item['id']
                receipts.add(ack['receipt'])
                if not index:
                    # Simulate losing the first response, then a conflicting retry.
                    assert (await phone.post('/phone-sms/send',headers=headers,json=item)).json() == ack
                    altered = dict(item,body=item['body']+'修改')
                    assert (await phone.post('/phone-sms/send',headers=headers,json=altered)).status_code == 409
            assert len(receipts) == 20
            revoked = await control.post(sync.PREFIX+'sms-revoke',json={'id':auth['device']})
            revoked.raise_for_status()
            assert (await phone.post('/phone-sms/send',headers=headers,json=item)).status_code == 401
            print(platform, 'synthetic gateway: 20 acknowledgements, replay confirmed, conflict and revocation rejected')


async def run(folder):
    client = folder / 'loopback'
    shared = HERE.parents[1]/'phone-companion'/'ios'/'Shared'
    subprocess.run(['swiftc', '-D', 'SMS_TEST', '-module-cache-path', folder/'swift',
                    *sorted(shared.glob('*.swift')), HERE/'Loopback.swift', '-o', client], check=True)
    app = FastAPI()
    def db():
        return sqlite3.connect(folder/'sms.sqlite')
    judicial_inbox._ensure_schema(db)
    deliveries = []
    def save(*args):
        receipt = phone_sms.save(db, *args)
        deliveries.append(receipt)
        return receipt
    app.state.save_phone_sms = save
    address = '127.0.0.1'
    networks = {address: ipaddress.ip_network('127.0.0.0/8')}
    desktop = 'http://127.0.0.1:19865'
    with patch.object(sync, 'PORT', 0), patch.object(sync, 'lan_addresses', return_value=networks), \
         patch.object(sync, '_local_name', return_value=''), patch.object(sync, 'qr_data_uri', lambda text: text):
        manager = sync.install_phone_sync(app, folder, 19865)
        try:
            await manager.listen(address)
            sync.PORT = manager.server.servers[0].sockets[0].getsockname()[1]
            transport = httpx.ASGITransport(app=app, client=(address, 12345))
            async with httpx.AsyncClient(base_url=desktop, transport=transport,
                    headers={'Origin':desktop, 'X-Stella-Desktop':'1'}) as control:
                response = await control.post(sync.PREFIX+'sms-pair', json={'ip':address, 'automatic':True})
                response.raise_for_status()
                protocol, packed, invitation = response.json()['sms']['pairing']['qr'].split('|')
                fields = base64.urlsafe_b64decode(packed)
                host, pin = str(ipaddress.IPv4Address(fields[:4])), fields[4:].hex()
                assert protocol == 'STELLA-SMS-1' and host == address
                assert pin == manager.ip_fingerprint.lower().replace(':','')
            certificate = ssl.PEM_cert_to_DER_cert((manager.folder/'phone-cert.pem').read_text())
            info = json.dumps(dict(port=sync.PORT,token=invitation,
                                   certificate=base64.b64encode(certificate).decode())).encode()
            process = await asyncio.create_subprocess_exec(client, cwd=folder, stdin=asyncio.subprocess.PIPE)
            try:
                await asyncio.wait_for(process.communicate(info), timeout=65)
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            assert process.returncode == 0
            assert len(deliveries) == 21 and deliveries[0] == deliveries[1]
            with db() as conn:
                texts = [row[0] for row in conn.execute(
                    "SELECT raw_body FROM case_manager_judicial_messages WHERE workflow_status='pending'")]
                assert len(texts) == 20 and set(texts) == {f'【模拟法院】开庭通知 {n}' for n in range(1,21)}
                assert conn.execute('SELECT count(*) FROM phone_sms_receipts').fetchone()[0] == 20
            print('Stella gateway: 21 deliveries, 20 pending notices, 20 unique receipts')
            await other_devices(manager,transport,desktop)
            with db() as conn:
                assert conn.execute('SELECT count(DISTINCT receipt) FROM phone_sms_receipts').fetchone()[0] == 60
                assert conn.execute("SELECT count(*) FROM case_manager_judicial_messages "
                                    "WHERE workflow_status='pending'").fetchone()[0] == 60
            print('Three test paths: 60 distinct pending notifications, 60 distinct receipts')
        finally:
            await manager.shutdown()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='stella-loopback-') as tmp:
        asyncio.run(run(Path(tmp)))

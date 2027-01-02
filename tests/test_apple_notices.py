"""Only synthetic notice data and disposable local services."""
import asyncio
import base64
import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend import judicial_inbox, phone_sms, phone_apple, phone_sync


def frame(device, n=0, text=None, sender='12368'):
    body = text or f'【模拟法院】您的案件有开庭通知，测试编号{n}'
    event = hashlib.sha256(str(n).encode()).hexdigest()
    return f'NOTICE|{device}|{sender}|{event}|' + base64.b64encode(body.encode()).decode()


class AppleNoticeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = lambda: sqlite3.connect(self.root / 'empty.sqlite')
        judicial_inbox._ensure_schema(self.db)
        self.app = SimpleNamespace(state=SimpleNamespace(
            save_phone_sms=lambda *args:phone_sms.save(self.db, *args)))
        self.ip = '127.0.0.1'
        self.m = phone_sync.PhoneSync(self.app, self.root, 8000)
        self.enterContext(patch.object(phone_sync.PhoneSync, 'running', property(lambda s: s.enabled)))
        self.m.enabled = True
        self.m.folder.mkdir(mode=0o700)
        self.m.ip = self.ip
        self.m.networks = {self.ip:ipaddress.ip_network('127.0.0.0/8')}
        self.inbox = self.m.apple
        self.inbox.address = self.ip
        self.addCleanup(self.inbox.stop)
        self.code = secrets.token_urlsafe(24)
        self.m.sms.invite = dict(apple=True, iphone=True, automatic=True, expires_at=time.time()+120,
                                 address=self.ip, digest=phone_sync._digest(self.code), attempt='test')
    def messages(self):
        with self.db() as db:
            return db.execute('SELECT sender,raw_body FROM case_manager_judicial_messages').fetchall()

    async def submit(self, token, packet):
        return await self.inbox.accept(self.ip, phone_sync._digest(token), packet.encode())

    async def test_pair_check_replay_private_contents_revocation_and_expiry(self):
        token = self.code
        self.assertIsNone(await self.submit(token, frame('b'*32)))
        record = await self.submit(token, 'PAIR')
        _, addr, device, key = record.split('|')
        self.assertEqual(addr, self.ip)
        self.assertIsNone(await self.submit(token,'PAIR'))
        self.assertIsNone(await self.submit(key,frame(device)))
        self.assertEqual(await self.submit(key,'CHECK|'+device),'READY|'+device)
        self.assertNotIn(key,self.m.path.read_text())
        self.assertNotIn(token,self.m.path.read_text())
        self.assertNotIn('digest',str(self.m.sms.status()))
        for s in ['13800000000','', '8612368','12368 ']:
            self.assertIsNone(await self.submit(key,frame(device,sender=s)))
        for text in ['购物短信', '【模拟法院】开庭验\u200b证码 1234', '【模拟法院】开庭短信验证码123']:
            self.assertIsNone(await self.submit(key,frame(device,text=text)))
        for bad in [frame('c'*32),frame(device)+'%', 'other', 'CHECK|', frame(device)+'\n'+frame(device),
                    'PAIR', 'x'*48001]:
            self.assertIsNone(await self.submit(key,bad))
        self.assertFalse(self.messages())
        for n in range(20):
            sent = frame(device,n)
            reply = await self.submit(key,sent)
            self.assertTrue(reply.startswith('SAVED|'+device+'|'+sent.split('|')[3]+'|'))
            self.assertEqual(await self.submit(key,sent),reply)
        self.assertEqual(len(self.messages()),20)
        self.assertIsNone(await self.submit(key,frame(device,0,'【模拟法院】其他开庭通知')))
        self.m.enabled = False
        self.assertIsNone(await self.submit(key,frame(device,21)))
        self.m.enabled = True
        self.m.grant_days = 90
        self.m.sms.devices[device]['created_at'] -= 91*86400
        self.assertIsNone(await self.submit(key,frame(device,21)))
        self.m.sms.revoke(device)
        self.assertIsNone(await self.submit(key,frame(device,22)))
        self.assertEqual(len(self.messages()),20)

    async def test_ticket_must_be_current_and_only_native_shortcuts_may_use_it(self):
        self.m.sms.invite['expires_at'] = time.time()-1
        self.assertIsNone(await self.submit(self.code,'PAIR'))
        self.m.sms.invite.update(apple=False,expires_at=time.time()+20)
        self.assertIsNone(await self.submit(self.code,'PAIR'))
        self.assertFalse(self.m.sms.devices)

    async def test_first_check_must_persist_before_ready_and_can_resume_without_another_scan(self):
        self.inbox.fingerprint = 'SHA256:fixture'
        _, _, device, key = (await self.submit(self.code, 'PAIR')).split('|')
        before = self.m.path.read_bytes()
        pending = self.m.sms.status()
        self.assertIsNone(pending['pairing'])
        item, = pending['devices']
        self.assertEqual(item['pending_attempt'], 'test')
        self.assertEqual(item['fingerprint'], self.inbox.fingerprint)
        self.assertFalse(item['test'] or item['confirmed'])
        for secret in (key, self.code, 'digest'):
            self.assertNotIn(secret, str(pending))

        with patch.object(self.m, 'save', side_effect=OSError('disk full')):
            self.assertIsNone(await self.submit(key, 'CHECK|' + device))
        self.assertEqual(self.m.sms.status(), pending)
        self.assertEqual(self.m.path.read_bytes(), before)
        self.assertIsNone(await self.submit(key, frame(device)))
        self.assertFalse(self.messages())

        # A retry uses the profile already saved on the iPhone, not the spent QR.
        self.assertEqual(await self.submit(key, 'CHECK|' + device), 'READY|' + device)
        linked, = self.m.sms.status()['devices']
        self.assertEqual(linked['confirmed'], 'test')
        self.assertTrue(linked['test'])
        self.assertNotIn('pending_attempt', linked)
        self.assertNotIn('fingerprint', linked)
        restored = phone_sync.PhoneSync(self.app, self.root, 8000)
        with patch.object(restored, 'follow_network'), patch.object(restored, 'start_watching'):
            await restored.restore()
        self.assertEqual(restored.sms.status()['devices'], [linked])

    async def test_desktop_upgrade_does_not_expand_an_old_connection(self):
        _, _, device, key = (await self.submit(self.code, 'PAIR')).split('|')
        self.assertEqual(await self.submit(key, 'CHECK|' + device), 'READY|' + device)
        new = frame(device, 21, sender='106001').replace('NOTICE|', 'CONTENT|', 1)
        self.assertIsNone(await self.submit(key, new))
        with patch.object(self.m, 'save', side_effect=OSError('disk full')):
            self.assertIsNone(await self.submit(key, 'CHECK-CONTENT|' + device))
        self.assertNotIn('content_ready', self.m.sms.status()['devices'][0])
        self.assertIsNone(await self.submit(key, new))
        self.assertTrue((await self.submit(key, frame(device))).startswith('SAVED|'))
        self.assertEqual(await self.submit(key, 'CHECK-CONTENT|' + device), 'READY|' + device)
        self.assertTrue(self.m.sms.status()['devices'][0]['content_ready'])
        self.assertTrue((await self.submit(key, new)).startswith('SAVED|'))
        self.assertEqual([s for s, _ in self.messages()], ['12368', '106001'])

    async def test_plist_controls_queue_and_receipts_with_synthetic_actions(self):
        self.ip='192.168.23.8'
        self.m.networks={self.ip:ipaddress.ip_network('192.168.23.0/24')}
        self.inbox.address=self.m.sms.invite['address']=self.ip
        code='S27|'+self.ip+'|'+self.code
        wrong_code=ShortcutsFixture(self.submit,'not-a-connection-code')
        await wrong_code.run(source='STELLA-OPEN-SCANNER')
        self.assertEqual(wrong_code.scans,1)
        self.assertFalse(wrong_code.directories or wrong_code.files or wrong_code.calls)
        for which in ('Stella-12368','Stella-12368/Pending'):
            misplaced=ShortcutsFixture(self.submit,code)
            misplaced.redirect=which
            await misplaced.run(foreground=True)
            self.assertEqual(misplaced.scans,1)
            self.assertTrue(misplaced.notices)
            self.assertFalse(misplaced.files or misplaced.calls)
        f=ShortcutsFixture(self.submit,code)
        sample={'Sender':'12368','Content':'【模拟法院】开庭通知\n请核对原件'}
        await f.run(sample)
        self.assertFalse(f.calls)
        self.assertEqual(f.scans,0)
        await f.run(foreground=True)
        self.assertEqual(f.calls,['PAIR','CHECK-CONTENT-3'])
        self.assertEqual(f.scans,1)
        self.assertEqual(set(f.files),{f.profile})
        # If the on-device queue disappears after pairing, a directory
        # created elsewhere must not receive the incoming message.
        f.redirect='Stella-12368/Pending'
        f.directories.remove(f.local+'/'+f.redirect)
        await f.run(sample)
        self.assertEqual(set(f.files),{f.profile})
        self.assertEqual(f.calls,['PAIR','CHECK-CONTENT-3'])
        f.redirect=None
        for denied in [dict(sample,Sender='不可发送的联系人名'),dict(sample,Sender=''),dict(sample,Content='个人短信'),
                       dict(sample,Content=sample['Content']+'验\u200b证码123456')]:
            await f.run(denied)
        self.assertEqual(len(f.files),1)
        self.assertEqual(f.calls,['PAIR','CHECK-CONTENT-3'])
        f.offline=True
        for n in range(3):
            await f.run(dict(sample,Content=sample['Content']+str(n)))
        self.assertEqual(len(f.files),4)
        self.assertEqual(self.messages(),[])
        f.offline=False
        f.drop=True
        await f.run(sample)
        self.assertEqual(len(f.files),5)
        self.assertEqual(len(self.messages()),1)
        f.drop=False
        await f.run()
        self.assertEqual(len(f.files),1)
        self.assertEqual(len(self.messages()),4)
        await f.run()
        self.assertEqual(len(self.messages()),4)
        await f.run(dict(sample,Sender='+8612368'))
        self.assertEqual(len(self.messages()),5)
        self.m.sms.revoke(next(iter(self.m.sms.devices)))
        await f.run(sample)
        self.assertEqual(len(f.files),2)
        self.assertEqual(len(self.messages()),5)
        self.assertEqual(f.scans,1)

    async def paired_workflow(self):
        self.ip = '192.168.23.8'
        self.m.networks = {self.ip:ipaddress.ip_network('192.168.23.0/24')}
        self.inbox.address = self.m.sms.invite['address'] = self.ip
        f = ShortcutsFixture(self.submit, 'S27|' + self.ip + '|' + self.code)
        await f.run(source='STELLA-OPEN-SCANNER')
        self.assertEqual(f.calls, ['PAIR','CHECK-CONTENT-3'])
        f.trace.clear()
        return f

    async def test_main_reconnect_is_explicit_isolated_and_never_tries_the_previous_host(self):
        original = await self.paired_workflow()
        path = original.profile
        old = original.files[path].replace(self.ip, '192.168.99.10')
        legacy = original.local + '/Stella-12368/Stella-LAN.txt'
        code = 'S27|' + self.ip + '|' + secrets.token_urlsafe(24)
        fresh = 'LINK|' + self.ip + '|' + secrets.token_hex(16) + '|' + secrets.token_urlsafe(24)
        for scenario in ('all-deleted', 'five-kept', 'reinstall', 'manual-reinstall', 'damaged', 'empty',
                         'unknown-intent', 'wrong-qr', 'no-reply', 'wrong-host', 'corrupt', 'concurrent',
                         'write-blocked', 'lost-write', 'bad-confirmation'):
            with self.subTest(scenario=scenario):
                async def exchange(key, packet):
                    if packet == 'PAIR\n':
                        self.assertEqual(key, code.split('|')[-1])
                        if scenario == 'concurrent':
                            phone.files[path] = 'newer'
                        return {'wrong-host': fresh.replace(self.ip, '192.168.23.80'),
                                'corrupt': fresh + '\n', 'no-reply': None}.get(scenario, fresh)
                    self.assertEqual(key, fresh.split('|')[-1])
                    self.assertEqual(packet, 'CHECK-CONTENT-3|' + fresh.split('|')[2] + '\n')
                    return 'READY|' + ('wrong' if scenario == 'bad-confirmation' else fresh.split('|')[2])

                phone = ShortcutsFixture(exchange, 'bad' if scenario == 'wrong-qr' else code)
                phone.directories = original.directories.copy()
                phone.files[legacy] = old
                if scenario not in ('all-deleted', 'five-kept'):
                    phone.files[path] = {'damaged':'bad', 'empty':''}.get(scenario, old)
                if scenario == 'write-blocked':
                    phone.block = 'write'
                if scenario == 'lost-write':
                    phone.block = 'persist'
                before = phone.files.copy()
                if scenario in ('manual-reinstall', 'five-kept'):
                    await phone.run(foreground=True, choice='扫码连接电脑')
                else:
                    await phone.run(source=code if scenario == 'unknown-intent' else 'STELLA-OPEN-SCANNER')
                self.assertEqual(phone.scans, int(scenario != 'unknown-intent'))
                if scenario in ('unknown-intent', 'wrong-qr'):
                    self.assertFalse(phone.calls)
                elif scenario in ('all-deleted', 'five-kept', 'reinstall', 'manual-reinstall',
                                  'damaged', 'empty', 'bad-confirmation'):
                    self.assertEqual(phone.calls, ['PAIR','CHECK-CONTENT-3'])
                    before[path] = fresh
                else:
                    self.assertEqual(phone.calls, ['PAIR'])
                if scenario == 'concurrent':
                    before[path] = 'newer'
                self.assertEqual(phone.files, before)
                self.assertFalse({'list', 'delete', 'read-queued'} & set(phone.trace))

    async def test_only_user_setup_can_scan_and_background_does_not_follow_legacy_grants(self):
        phone = ShortcutsFixture(self.submit, 'invalid')
        phone.files[phone.local+'/Stella-12368/Stella-LAN.txt'] = 'damaged'
        await phone.run()
        await phone.run(dict(Sender='106123', Content='【模拟法院】开庭通知'), source='STELLA-OPEN-SCANNER')
        self.assertFalse(phone.scans or phone.calls or phone.notices)
        active = await self.paired_workflow()
        await active.run(foreground=True, choice='检查连接并补发')
        await active.run()
        self.assertEqual(active.scans, 1)
        self.assertEqual(active.calls, ['PAIR','CHECK-CONTENT-3','CHECK-CONTENT-3','CHECK-CONTENT-3'])
        legacy = active.local + '/Stella-12368/Stella-LAN.txt'
        active.files[legacy] = active.files.pop(active.profile)
        await active.run()
        self.assertNotIn(active.profile, active.files)
        await active.run(foreground=True, choice='检查连接并补发')
        self.assertEqual(active.files[active.profile], active.files[legacy])
        self.assertEqual(active.scans, 1)

    async def test_repair_only_replaces_unchanged_local_profile_after_matching_pair(self):
        original = await self.paired_workflow()
        path = original.local + '/Stella-12368/Stella-LAN.txt'
        saved = original.files[original.profile]
        invite = 'S27|' + self.ip + '|' + secrets.token_urlsafe(24)
        replacement = 'LINK|' + self.ip + '|' + secrets.token_hex(16) + '|' + secrets.token_urlsafe(24)
        for case in ('missing', 'invalid', 'wrong-qr', 'no-reply', 'wrong-ip', 'corrupt', 'concurrent',
                     'blocked', 'ok'):
            with self.subTest(case=case):
                async def exchange(password, payload):
                    self.assertEqual(payload, 'PAIR\n')
                    self.assertEqual(password, invite.split('|')[-1])
                    if case == 'concurrent':
                        helper.files[path] = 'changed'
                    return {'wrong-ip': replacement.replace(self.ip, '192.168.23.9'),
                            'corrupt': replacement + '\n', 'no-reply': None}.get(case, replacement)

                helper = ShortcutsFixture(exchange, 'wrong' if case == 'wrong-qr' else invite, repair=True)
                helper.directories = original.directories.copy()
                if case != 'missing':
                    helper.files[path] = 'invalid' if case == 'invalid' else saved
                if case == 'blocked':
                    helper.block = 'write'
                before = helper.files.copy()
                await helper.run()
                self.assertEqual(helper.calls, [] if case in ('missing', 'invalid', 'wrong-qr') else ['PAIR'])
                if case == 'ok':
                    before[path] = replacement
                    self.assertEqual(helper.trace, ['read-profile', 'PAIR', 'read-profile', 'write', 'read-profile'])
                elif case == 'concurrent':
                    before[path] = 'changed'
                self.assertEqual(helper.files, before)
                self.assertFalse({'list', 'delete', 'read-queued', 'read-directory'} & set(helper.trace))

    async def test_native_screen_matches_shared_judicial_inbox_before_storage(self):
        from starlette.exceptions import HTTPException
        from backend.judicial_sms_parsing import BANKRUPTCY_TERMS, EVENT_TERMS, INSTITUTION_TERMS
        from tests.test_phone_sync import judicial_content_samples
        samples = judicial_content_samples()
        self.assertEqual(len(samples), 320)
        # A signature bracket appears in much of the original corpus. A
        # trigger on that bracket would silently miss plain-text senders.
        samples += [s.translate(str.maketrans('', '', '【】')) for s in samples]
        samples += [f'{term}已更新' for term in INSTITUTION_TERMS]
        samples += [f'请查阅{term}债 权 人 会 议通知' for term in BANKRUPTCY_TERMS]
        samples += [f'12368{event}' for event in EVENT_TERMS]
        samples += [f'(2025)桂A区9号{event}' for event in EVENT_TERMS]
        f = await self.paired_workflow()
        f.offline = True
        sole_matches = set()
        for body in dict.fromkeys(samples):
            try:
                phone_sms.normalize(dict(id='content_sample_001', mode='auto_content', sender='1060000',
                                         body=body, received_at=''))
                accepted = True
            except HTTPException as exc:
                self.assertEqual(exc.status_code, 422)
                accepted = False
            f.trace.clear()
            before = len(f.files)
            if accepted:
                matched = {word for word in f.words if word in body}
                self.assertTrue(matched, body)
                if len(matched) == 1:
                    sole_matches.update(matched)
            await f.run(dict(Sender='1060000', Content=body))
            self.assertEqual(f.trace, ['read-profile', 'read-directory', 'write', 'LIVE'] if accepted else [], body)
            self.assertEqual(len(f.files), before + int(accepted), body)
        self.assertEqual(sole_matches, set(f.words))

    async def test_compact_wakeup_alone_never_saves_or_transmits_text(self):
        f = await self.paired_workflow()
        f.calls.clear()
        before = f.files.copy()
        for body in ('这个办法可行吗', '这个平台限制转账', '投资平台已转让债权', '订单号到了请查收',
                     '【模拟法院】开庭验证码123456', '【电子送达平台】授权码 123456', '还债以后再处理',
                     '在法院门口等你', '快递单12368已送达，请取件', '你可以联系平台客服',
                     '你的方法我试过了', '我的手机号换了'):
            self.assertTrue(any(word in body for word in f.words))
            await f.run(dict(Sender='1060000', Content=body))
            self.assertFalse(f.trace or f.calls)
        self.assertEqual(f.files, before)
        self.assertFalse(self.messages())

    async def test_content_sender_is_not_a_permission_or_a_source_of_score(self):
        f = await self.paired_workflow()
        f.calls.clear()
        # A notification can look exactly like a judicial SMS, yet only
        # supply a display title, preview or contact. Never infer either
        # message field from it, even when the title looks like a number.
        preview = dict(Title='12368', Body='【模拟法院】开庭通知…')
        await f.run(dict(preview, Sender='1060000', Content=''))
        await f.run(dict(preview, Sender='联系人', Content='【模拟法院】受理通知'))
        await f.run(dict(preview, Sender='', Content='【模拟法院】受理通知'))
        self.assertFalse(f.trace or f.calls or self.messages())
        for sender in ('12368', '10086', '1060000', '+8613800000000'):
            await f.run(dict(Sender=sender, Content='请在今天完成缴费'))
        for sender in ('', '联系人', '0'*65, '111|222', '1\n2', '12368@host', '+', '123+567'):
            await f.run(dict(Sender=sender, Content='【模拟法院】受理通知'))
        self.assertEqual(f.trace, [])
        self.assertEqual(f.calls, [])
        await f.run(dict(Sender='+86 138-0000-0000', Content='【模拟仲裁院】开庭通知'))
        self.assertEqual(self.messages(), [('+8613800000000', '【模拟仲裁院】开庭通知')])
        device, = self.m.sms.devices
        profile = f.files[f.profile]
        key = profile.split('|')[-1]
        def content(sender, text):
            return frame(device, 44, text, sender).replace('NOTICE|', 'CONTENT|', 1)
        notice = '【模拟法院】受理通知'
        for packet in (content('12368', '请在今天完成缴费'), content('1060000', '【模拟法院】开庭验证码000000'),
                       content('1060000', '快递编号12368已送达，请取件'), content('1060000', '在法院门口等你'),
                       content('name', notice), content('123|68', notice),
                       content('10086\n', notice), content('1'*65, notice)):
            self.assertIsNone(await self.submit(key, packet))
        entry = self.m.sms.devices[device]
        entry['automatic'] = False
        self.assertIsNone(await self.submit(key, content('10086', notice)))
        entry['automatic'] = True
        saved = await self.submit(key, content('10086', notice))
        self.assertTrue(saved.startswith('SAVED|'))
        self.assertEqual(await self.submit(key, content('10086', notice)), saved)
        self.assertIsNone(await self.submit(key, content('1060000', notice)))
        self.assertIsNone(await self.submit(key, frame(device, 44, notice)))
        self.assertEqual(len(self.messages()), 2)

    async def test_personal_context_is_checked_on_receipt_and_retry_without_losing_legal_notices(self):
        f = await self.paired_workflow()
        device, = self.m.sms.devices
        root = f.local+'/Stella-12368/Pending/'
        casual = ('在法院门口等你', '快递单12368已送达，请取件', '外卖已送达，取件码12368')
        for n, body in enumerate(casual):
            await f.run(dict(Sender='1060000', Content=body))
            self.assertEqual(f.trace, [])
            packet = frame(device, n, body, '1060000').replace('NOTICE|','CONTENT|',1)
            f.files[root+packet.split('|')[3]+'.txt'] = packet
        f.calls.clear()
        await f.run()
        self.assertEqual(f.calls, ['CHECK-CONTENT-3'])
        self.assertEqual(len(f.files), 1+len(casual))
        valid = ('【模拟人民法院】请到法院门口领取文书', '明天在法院南门集合参加开庭',
                 '快递编号12368已送达，案号（2027）粤01民初3号')
        for body in valid:
            await f.run(dict(Sender='1060000', Content=body))
        self.assertEqual(self.messages(), [('1060000', body) for body in valid])

    async def test_old_lost_receipt_and_new_content_survive_the_same_queue(self):
        f = await self.paired_workflow()
        device, = self.m.sms.devices
        key = f.files[f.profile].split('|')[-1]
        old = '【模拟检察院】应诉通知'
        packet = frame(device, 17, old, '+8612368')
        reply = await self.submit(key, packet)
        self.assertTrue(reply.startswith('SAVED|'))
        root = f.local+'/Stella-12368/Pending/'
        f.files[root+packet.split('|')[3]+'.txt'] = packet
        invalid = frame(device, 18, old, '1060000')
        f.files[root+invalid.split('|')[3]+'.txt'] = invalid
        f.calls.clear()
        await f.run(dict(Sender='1060000', Content=old))
        self.assertFalse(f.calls)  # Only an original NOTICE can use the earlier rules.
        f.offline = True
        new = '管理人通知召开债权人会议'
        await f.run(dict(Sender='1060000', Content=new))
        f.calls.clear()
        f.offline = False
        await f.run()
        self.assertEqual(f.calls, ['CHECK-CONTENT-3', 'BACKLOG', 'BACKLOG'])
        self.assertEqual(await self.submit(key, packet), reply)
        self.assertEqual(self.messages(), [('12368', old), ('1060000', new)])
        self.assertEqual([v for k, v in f.files.items() if k.startswith(root)], [invalid])

    async def test_confirmation_does_not_wait_for_queue_access(self):
        f = await self.paired_workflow()
        # Inject a stall at the first outbox operation. No iOS lock is emulated.
        f.block = 'read-directory'
        await f.run()
        self.assertEqual(f.trace, ['read-profile','CHECK-CONTENT-3','read-directory'])
        self.assertEqual(f.calls, ['PAIR','CHECK-CONTENT-3','CHECK-CONTENT-3'])
        self.assertEqual(self.messages(), [])
        f.trace.clear()
        f.block = 'read-profile'
        await f.run()
        self.assertEqual(f.trace, ['read-profile'])
        self.assertEqual(f.scans, 1)
        self.assertEqual(f.calls, ['PAIR','CHECK-CONTENT-3','CHECK-CONTENT-3'])

    async def test_saved_notice_precedes_queue_listing_and_retries_after_interruption(self):
        f = await self.paired_workflow()
        sample = dict(Sender='12368', Content='【模拟法院】请按时开庭。')
        f.block = 'write'
        await f.run(sample)
        self.assertEqual(f.trace, ['read-profile','read-directory','write'])
        self.assertEqual(self.messages(), [])
        f.trace.clear()
        f.block = 'delete'
        await f.run(sample)
        self.assertEqual(f.trace, ['read-profile','read-directory','write','LIVE','read-queued','delete'])
        self.assertEqual(self.messages(), [('12368',sample['Content'])])
        self.assertEqual(len(f.files), 2)
        f.trace.clear()
        f.block = None
        await f.run()
        self.assertEqual(len(f.files), 1)
        self.assertEqual(len(self.messages()), 1)
        self.assertNotIn('create', f.trace)
        self.assertEqual(f.scans, 1)

    async def test_connection_alone_and_legacy_trial_never_advance_inbox_status(self):
        f = await self.paired_workflow()
        state, = self.m.sms.status()['devices']
        self.assertTrue(state['notice_ready'])
        self.assertFalse(state['delivered_at'] or state['retried_at'])
        await f.run(dict(Sender='1060000', Content='星光试收0001'))
        self.assertFalse(f.trace or f.notices or self.messages())
        await f.run(dict(Sender='1060000', Content=''))
        self.assertEqual(f.notices, ['Stella 没有读到正文'])
        self.assertFalse(f.trace or self.messages())
        await f.run()
        state, = self.m.sms.status()['devices']
        self.assertFalse(state['delivered_at'] or state['retried_at'] or state['received'])

    async def test_live_path_requires_a_confirmed_new_workflow_and_a_valid_notice(self):
        _, _, device, secret = (await self.submit(self.code,'PAIR')).split('|')
        payload = frame(device, 44, '【模拟仲裁院】案件受理通知', '106123456').replace('NOTICE|','CONTENT|',1)
        await self.submit(secret, 'CHECK-CONTENT-2|' + device)
        for prefix in ('LIVE|','BACKLOG|'):
            self.assertIsNone(await self.submit(secret, prefix + payload))
        with patch.object(self.m, 'save', side_effect=OSError):
            self.assertIsNone(await self.submit(secret, 'CHECK-CONTENT-3|' + device))
        self.assertNotIn('notice_ready', self.m.sms.status()['devices'][0])
        self.assertEqual(await self.submit(secret, 'CHECK-CONTENT-3|' + device), 'READY|' + device)
        for invalid in ('LIVE|' + frame(device), 'LIVE|BACKLOG|' + payload, 'BACKLOG|CHECK|' + device,
                        'LIVE|' + payload.replace(device, '0' * 32),
                        'LIVE|' + frame(device, 44, '法院通知验证码 1122').replace('NOTICE|','CONTENT|',1)):
            self.assertIsNone(await self.submit(secret, invalid))
        self.assertFalse(self.messages())
        first = await self.submit(secret, 'LIVE|' + payload)
        self.assertTrue(first.startswith('SAVED|'))
        self.assertEqual(await self.submit(secret,'BACKLOG|' + payload), first)
        state, = self.m.sms.status()['devices']
        self.assertTrue(state['delivered_at'])
        self.assertFalse(state['retried_at'])
        self.assertEqual(len(self.messages()), 1)

    async def test_queued_ack_rereads_local_packet_before_delete(self):
        f = await self.paired_workflow()
        f.offline = True
        await f.run(dict(Sender='106000', Content='【模拟仲裁院】案件受理通知'))
        await f.run(dict(Sender='10086', Content='【模拟法院】开庭通知'))
        f.offline = False
        changes = []

        async def another_run(key, packet):
            response = await self.submit(key, packet)
            if packet.startswith('BACKLOG|'):
                path = f.local+'/Stella-12368/Pending/'+packet.split('|')[4]+'.txt'
                if not changes:
                    del f.files[path]
                else:
                    f.files[path] = 'changed'
                changes.append(path)
            return response

        f.post = another_run
        await f.run()
        self.assertEqual(len(changes), 2)
        self.assertNotIn('delete', f.trace)
        self.assertEqual([v for k, v in f.files.items() if '/Pending/' in k], ['changed'])
        self.assertCountEqual(self.messages(), [('106000', '【模拟仲裁院】案件受理通知'), ('10086', '【模拟法院】开庭通知')])

    async def test_wrong_receipt_never_removes_the_fresh_or_retried_copy(self):
        f = await self.paired_workflow()

        async def wrong_receipt(secret, packet):
            reply = await self.submit(secret, packet)
            if packet.startswith(('LIVE|', 'BACKLOG|')):
                parts = reply.split('|')
                parts[wrong_field] = ('0' if parts[wrong_field][0] != '0' else '1') + parts[wrong_field][1:]
                return '|'.join(parts)
            return reply

        f.post = wrong_receipt
        sample = dict(Sender='12368', Content='【模拟法院】案件举证通知')
        wrong_field = 1  # A response for another device, after the commit.
        await f.run(sample)
        self.assertEqual(len(f.files), 2)
        pending = dict(f.files)
        wrong_field = 2  # The same device, but an acknowledgement for another notice.
        await f.run()
        self.assertEqual(f.files, pending)
        self.assertNotIn('delete', f.trace)
        f.post = self.submit
        await f.run()
        self.assertEqual(len(f.files), 1)
        self.assertEqual(self.messages(), [('12368', sample['Content'])])
        self.assertEqual(f.scans, 1)

    async def test_corrupt_or_private_queued_records_do_not_starve_later_notifications(self):
        f = await self.paired_workflow()
        device, = self.m.sms.devices
        root = f.local+'/Stella-12368/Pending/'
        bad = {}
        for n, body in enumerate(['【模拟法院】开庭验证码 000000', '【模拟法院】案件 ＯＴＰ',
                                  '今天不需要交材料', '【模拟法院】通知', '参加开庭']):
            packet = frame(device,n,body)
            bad[root+packet.split('|')[3]+'.txt'] = packet
        for n, data in enumerate(['AAAAA', 'QQQ==', 'QR==', 'Q===', 'A'*44004], 10):
            packet = frame(device,n)
            bad[root+packet.split('|')[3]+'.txt'] = packet.rsplit('|',1)[0]+'|'+data
        f.files.update(bad)
        f.offline = True
        older = '【模拟法院】案件材料补正通知'
        await f.run(dict(Sender='12368',Content=older))
        f.offline = False
        f.calls.clear()
        newest = '【模拟法院】执行通知'
        await f.run(dict(Sender='12368',Content=newest))
        self.assertEqual(f.calls, ['LIVE','BACKLOG'])
        self.assertEqual(self.messages(), [('12368',newest), ('12368',older)])
        self.assertEqual({k:v for k,v in f.files.items() if k.startswith(root)}, bad)

    @unittest.skipUnless(os.environ.get('STELLA_RUN_PHONE_TLS_TESTS')=='1','isolated local socket')
    async def test_native_network_no_command_login_files_or_forwarding(self):
        import asyncssh
        self.enterContext(patch.object(phone_apple,'PORT',0))
        await self.inbox.start(self.ip)
        key = phone_apple.host_key(self.m.folder).convert_to_public()
        self.assertEqual(self.inbox.fingerprint,key.get_fingerprint('sha256'))
        async def connect(token):
            return await asyncssh.connect(self.ip,self.inbox.listener.get_port(),username='stella',
                password=token,client_keys=None,config=None,agent_path=None,known_hosts=([key],[],[]),
                connect_timeout=4,login_timeout=3,encoding=None)
        async def run(token,packet):
            async with await connect(token) as conn:
                result = await conn.run(phone_apple.COMMAND,input=(packet+'\n').encode(),timeout=4,check=True)
                return result.stdout.decode()
        with self.assertRaises(asyncssh.PermissionDenied):
            await connect(secrets.token_urlsafe(24))
        record = await run(self.code,'PAIR')
        _,_,device,secret = record.split('|')
        self.assertEqual(await run(secret,'CHECK|'+device),'READY|'+device)
        for request in ({'command':'not-an-inbox-label'}, {}, {'subsystem':'sftp'},
                        {'command':phone_apple.COMMAND,'term_type':'xterm'}):
            async with await connect(secret) as conn:
                with self.assertRaises(asyncssh.ChannelOpenError):
                    await conn.create_process(**request)
        async with await connect(secret) as conn:
            with self.assertRaises(asyncssh.ChannelOpenError):
                await conn.open_connection('127.0.0.1',1)
        receipt = await run(secret,frame(device))
        self.inbox.stop()
        self.m.sms.devices.clear()
        with patch.object(phone_sync.PhoneSync,'follow_network'), patch.object(phone_sync.PhoneSync,'start_watching'):
            await self.m.restore()
        await self.inbox.reconcile()
        self.assertEqual(await run(secret,frame(device)),receipt)
        self.assertEqual(len(self.messages()),1)
        async with await connect(secret) as conn:
            self.m.sms.revoke(device)
            result=await conn.run(phone_apple.COMMAND,input=frame(device,2).encode(),timeout=4)
            self.assertNotEqual(result.exit_status,0)
        self.assertEqual(len(self.messages()),1)
        await self.inbox.reconcile()
        self.assertIsNone(self.inbox.listener)
# This fixture walks the plist, not iOS. It deliberately has no network or file APIs.
class ShortcutsFixture:
    def __init__(self, post, code, *, repair=False):
        import runpy
        from backend.phone_shortcut import APPLE_FILE
        self.repair = repair
        wf=runpy.run_path(str(APPLE_FILE.with_name('build_apple.py')))['workflow'](repair=repair)
        self.words = [t['WFTriggerSerializedParameters']['WFMessageConditions']['Value']
                      ['WFActionParameterFilterTemplates'][0]['Values']['Text']
                      for t in wf['WFWorkflowTriggers'] if t['WFTriggerIdentifier'] == 'WFMessageTrigger']
        self.graph=[(a['WFWorkflowActionIdentifier'].removeprefix('is.workflow.actions.'),
                     a['WFWorkflowActionParameters']) for a in wf['WFWorkflowActions']]
        self.post, self.code = post, code
        self.files = {}
        # Provider handles are opaque. An iPhone may not expose a POSIX path.
        self.local='device-files'
        self.profile = self.local + '/Stella-12368/Stella-Judicial.txt'
        self.redirect=None
        self.directories=set()
        self.count=0
        self.calls=[]
        self.trace=[]
        self.block=None
        self.scans=0
        self.notices=[]
        self.offline=False
        self.drop=False

    async def run(self, message=None, *, source=None, foreground=False, choice=None):
        import re
        import unicodedata
        outputs = {}
        variables = {}
        self.count+=1
        item=None
        def ref(v):
            if 'fileLocation' in v:
                assert v['fileLocation']==dict(WFFileLocationType='LocalStorage',relativeSubpath='',
                                               fileProviderDomainID='com.apple.FileProvider.LocalStorage')
                return self.local
            if 'WFSerializationType' in v:
                return ref(v['Value'])
            if v['Type']=='ActionOutput':
                return outputs[v['OutputUUID']]
            if v['Type']=='ExtensionInput':
                assert message is None
                return source
            if v['Type']=='CurrentApp':
                assert message is None and source is None
                assert v['Aggrandizements'][0]['PropertyName'] == 'Bundle Identifier'
                return 'com.apple.shortcuts' if foreground else None
            if v['Type']=='TriggerOutput':
                assert v['TriggerIdentifier']=='WFMessageTrigger'
                if not v.get('Aggrandizements'):
                    return message
                return message[v['Aggrandizements'][0]['PropertyName']]
            if v.get('Type') == 'Variable' and v['VariableName'] in variables:
                return variables[v['VariableName']]
            assert v=={'Type':'Variable','VariableName':'Repeat Item'}
            return item
        def text(v):
            if isinstance(v,str):
                return v
            inner=v['Value']
            def replacement(m):
                x=ref(inner['attachmentsByRange']['{%d, 1}' % m.start()])
                return '' if x is None else str(x)
            return re.sub('\ufffc',replacement,inner['string'])
        def jump(p, mode):
            return next(i for i,(name,arg) in enumerate(self.graph)
                        if arg.get('GroupingIdentifier')==p['GroupingIdentifier']
                        and arg.get('WFControlFlowMode') in mode)
        i=0
        while i<len(self.graph):
            name,p=self.graph[i]
            i+=1
            val=None
            if name=='exit':
                return
            if name=='conditional':
                mode=p['WFControlFlowMode']
                if mode==0:
                    x=ref(p['WFInput']['Variable'])
                    if bool(x) != (p['WFCondition']==100):
                        i=jump(p,(1,2))+1
                elif mode==1:
                    i=jump(p,(2,))+1
            elif name=='choosefrommenu':
                if p['WFControlFlowMode']==0:
                    assert foreground and choice in p['WFMenuItems']
                    i=next(k for k,(_,arg) in enumerate(self.graph)
                           if arg.get('GroupingIdentifier')==p['GroupingIdentifier']
                           and arg.get('WFMenuItemTitle')==choice)+1
                elif p['WFControlFlowMode']==1:
                    i=jump(p,(2,))+1
            elif name=='repeat.each':
                if p['WFControlFlowMode']==0:
                    it=iter(ref(p['WFInput']))
                    start=i
                item=next(it,None)
                i=start if item else jump(p,(2,))+1
            elif name=='gettext':
                val=text(p['WFTextActionText'])
            elif name=='setvariable':
                variables[p['WFVariableName']]=ref(p['WFInput'])
            elif name=='text.match':
                pat=text(p['WFMatchTextPattern']).replace(r'\z',r'\Z')
                val=re.search(pat,text(p['text']),0 if p['WFMatchTextCaseSensitive'] else re.I)
            elif name=='text.replace':
                if p['WFReplaceTextFind']==r'[\s\p{Cf}]':
                    val=''.join(c for c in text(p['WFInput']) if not c.isspace() and unicodedata.category(c)!='Cf')
                else:
                    assert p['WFReplaceTextRegularExpression']
                    val=re.sub(p['WFReplaceTextFind'],p['WFReplaceTextReplace'],text(p['WFInput']))
            elif name=='text.match.getgroup':
                val=ref(next(iter(p['matches']['Value']['attachmentsByRange'].values()))).group(p['WFGroupIndex'])
            elif name=='scanbarcode':
                self.scans+=1
                val=self.code
            elif name=='file.createfolder':
                self.trace.append('create')
                directory=ref(p['WFFolder'])
                if self.redirect==p['WFFilePath']:
                    directory='iCloud Drive'
                val=directory+'/'+p['WFFilePath']
                self.directories.add(val)
            elif name=='properties.files':
                path=ref(p['WFInput'])
                val=path if p['WFContentItemPropertyName']=='File Path' else path.split('/')[-1]
            elif name=='documentpicker.open':
                path=ref(p['WFFile'])+'/'+text(p['WFGetFilePath'])
                self.trace.append('read-profile' if path.endswith('Stella-LAN.txt') or path == self.profile else
                                  'read-directory' if path.endswith(('/Pending','/Stella-12368')) else 'read-queued')
                if self.trace[-1] == self.block:
                    return
                val=path if path in self.files or path in self.directories else None
            elif name=='detect.text':
                x=ref(p['WFInput'])
                val=self.files.get(x,x)
            elif name=='documentpicker.save':
                self.trace.append('write')
                if self.block == 'write':
                    return
                path=ref(p['WFFolder'])+'/'+text(p['WFFileDestinationPath'])
                assert path.startswith(self.local+'/Stella-12368/')
                assert path.rsplit('/',1)[0] in self.directories
                if self.repair:
                    assert path == self.local+'/Stella-12368/Stella-LAN.txt'
                    assert path in self.files and p['WFSaveFileOverwrite']
                elif path == self.profile:
                    assert p['WFSaveFileOverwrite'] or path not in self.files
                else:
                    assert path not in self.files and not p['WFSaveFileOverwrite']
                if self.block != 'persist':
                    self.files[path]=ref(p['WFInput'])
                val=path
            elif name=='file.getfoldercontents':
                self.trace.append('list')
                val=[k for k in self.files if k.startswith(ref(p['WFFolder'])+'/')]
            elif name=='file.delete':
                self.trace.append('delete')
                if self.block == 'delete':
                    return
                path=ref(p['WFInput'])
                assert '/Pending/' in path
                del self.files[path]
            elif name=='base64encode':
                x=ref(p['WFInput'])
                val=base64.b64encode(x.encode()).decode() if p['WFEncodeMode']=='Encode' else base64.b64decode(x).decode()
            elif name in ('date','number.random'):
                val=self.count
            elif name=='hash':
                val=hashlib.sha256(ref(p['WFInput']).encode()).hexdigest()
            elif name=='runsshscript':
                assert p['WFSSHScript']==phone_apple.COMMAND and text(p['WFSSHHost'])=='192.168.23.8'
                payload=ref(p['WFInput'])
                self.calls.append(payload.split('|')[0].strip())
                self.trace.append(self.calls[-1])
                if self.offline:
                    return
                val=await self.post(text(p['WFSSHPassword']),payload)
                if self.drop or not val:
                    return
            elif name in ('notification','showresult'):
                self.notices.append(p.get('WFNotificationActionTitle', name))
            else:
                assert name in ('comment','nothing'),name
            if 'UUID' in p:
                outputs[p['UUID']]=val

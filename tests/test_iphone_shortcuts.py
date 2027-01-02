"""Check the reviewed template and the separate folder lab. No iOS or SMB emulation."""
import hashlib
import plistlib
import re
import runpy
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import judicial_inbox
from tests.phone_sms_adapters.shortcut_files import ShortcutTrial


class ShortcutTemplateTests(unittest.TestCase):
    def test_repair_is_manual_and_can_only_pair_and_replace_one_local_profile(self):
        from backend import phone_shortcut as files, phone_apple
        source = runpy.run_path(str(files.REPAIR_FILE.with_name('build_apple.py')))
        flow = source['workflow'](repair=True)
        self.assertFalse(flow['WFWorkflowTriggers'] or flow['WFWorkflowImportQuestions'])
        self.assertNotRegex(str(flow), r'Pending|TriggerOutput|file.delete|downloadurl|https?://|/Users/')
        self.assertEqual(hashlib.sha256(plistlib.dumps(flow, fmt=plistlib.FMT_BINARY)).hexdigest(),
                         'c420f14c2cb57e2e2e04ca32971f319da3162d9d95d4a40b29dd62e130779658')
        files._checked_file(apple=True, repair=True)
        actions = flow['WFWorkflowActions']
        def params(name):
            return [a['WFWorkflowActionParameters'] for a in actions
                    if a['WFWorkflowActionIdentifier'] == 'is.workflow.actions.' + name]
        ssh, = params('runsshscript')
        self.assertEqual(ssh['WFSSHScript'], phone_apple.COMMAND)
        self.assertEqual([p['WFTextActionText'] for p in params('gettext')
                          if p['UUID'] == ssh['WFInput']['Value']['OutputUUID']], ['PAIR\n'])
        save, = params('documentpicker.save')
        self.assertTrue(save['WFSaveFileOverwrite'])
        self.assertFalse(save['WFAskWhereToSave'])
        self.assertEqual(save['WFFolder'], source['LOCAL_ROOT'])
        self.assertEqual(save['WFFileDestinationPath'], source['LEGACY_PROFILE'])
        for access in params('documentpicker.open'):
            self.assertEqual(access['WFGetFilePath'], source['LEGACY_PROFILE'])
            self.assertEqual(access['WFFile'], source['LOCAL_ROOT'])

    def test_apple_probe_sends_only_a_literal_to_a_local_test_qr_without_scripts(self):
        from backend import phone_shortcut as files
        source = runpy.run_path(str(files.PROBE_FILE.with_name('build_apple.py')))
        flow = source['workflow'](probe=True)
        self.assertFalse(flow['WFWorkflowTriggers'] or flow['WFWorkflowImportQuestions'])
        self.assertEqual(flow['WFWorkflowName'], 'Stella 连接测试')
        self.assertEqual(hashlib.sha256(plistlib.dumps(flow, fmt=plistlib.FMT_BINARY)).hexdigest(),
                         'fa84c2e313086fb3863ada0060051b1955d6106f4c3ee08940f455f60991c18e')
        self.assertEqual(hashlib.sha256(files.attachment(probe=True).body).hexdigest(), files.PROBE_SHA256)
        actions = flow['WFWorkflowActions']
        keys = [a['WFWorkflowActionIdentifier'].removeprefix('is.workflow.actions.') for a in actions]
        self.assertEqual(set(keys), {'comment', 'scanbarcode', 'text.match', 'text.match.getgroup',
                                    'conditional', 'nothing', 'showresult', 'exit', 'gettext',
                                    'downloadurl', 'detect.text'})
        self.assertEqual(keys.count('downloadurl'), 1)
        def params(name):
            return actions[keys.index(name)]['WFWorkflowActionParameters']
        post = params('downloadurl')
        self.assertEqual((post['WFHTTPMethod'], post['WFHTTPBodyType']), ('POST', 'File'))
        self.assertEqual(post['WFRequestVariable']['Value']['OutputUUID'], params('gettext')['UUID'])
        self.assertEqual(params('gettext')['WFTextActionText'].encode(), files.PROBE_BODY)
        self.assertEqual(post['WFURL']['Value']['attachmentsByRange']['{0, 1}']['OutputUUID'],
                         params('text.match')['UUID'])
        pattern = params('text.match')['WFMatchTextPattern'].replace(r'\z', r'\Z')
        path = files._path(probe=True)
        for host in ('10.0.0.1', '192.168.0.100', '172.31.255.254', 'office-mac.local'):
            self.assertRegex('https://' + host + ':18867' + path, pattern)
        for host in ('127.0.0.1', '10.0.0.256', '10.0.0.０', '172.32.0.1', 'mac.local.evil.invalid',
                     'user@mac.local', 'mac.local:80/other', 'example.org', '8.8.8.8'):
            self.assertNotRegex('https://' + host + ':18867' + path, pattern)
        prefix = 'https://pc.local:18867'
        for url in (prefix + files._path(), prefix + path + '?x', prefix + path + '#fragment',
                    prefix + path + '\n', prefix.replace('https:', 'http:') + path):
            self.assertNotRegex(url, pattern)

    def test_apple_native_workflow_uses_explicit_triggers_and_private_files(self):
        from backend import phone_shortcut, phone_apple
        source = runpy.run_path(str(phone_shortcut.APPLE_FILE.with_name('build_apple.py')))
        flow = source['workflow']()
        triggers = flow['WFWorkflowTriggers']
        # Shared triggers require consent on the receiving device. The
        # notification preview has a different sender and body contract.
        self.assertEqual({t['WFTriggerIdentifier'] for t in triggers},
                         {'WFMessageTrigger', 'WFTimeOfDayTrigger'})
        for trigger in triggers:
            self.assertTrue({'__enabled__', '__show_confirmation__'}.isdisjoint(
                trigger['WFTriggerSerializedParameters']))
        *events, retry = triggers
        self.assertEqual(retry['WFTriggerIdentifier'], 'WFTimeOfDayTrigger')
        self.assertEqual(retry['WFTriggerSerializedParameters']['WFTimeComponents'], dict(hour=10, minute=0))
        words = source['MESSAGE_WORDS']
        self.assertEqual(words, ('法', '仲裁', '债', '平台', '审判流程', '12368', '号'))
        self.assertEqual(len(events), 7)
        self.assertEqual(len({t['WFTriggerUUID'] for t in events}), len(words))
        for msg, word in zip(events, words, strict=True):
            self.assertEqual(msg['WFTriggerIdentifier'], 'WFMessageTrigger')
            conditions = msg['WFTriggerSerializedParameters']['WFMessageConditions']['Value']
            self.assertEqual(conditions['WFActionParameterFilterTemplates'], [
                dict(Property='Message', Operator=1, Removable=False, Values=dict(Text=word))])
            self.assertNotIn('Sender', str(msg))
        self.assertEqual(len({t['WFTriggerUUID'] for t in triggers}), 8)
        # Each institution can independently clear the content threshold.
        # A common wrapper such as 【...】 is never guaranteed in an SMS.
        for institution in source['INSTITUTION_TERMS']:
            self.assertTrue(any(word in institution for word in words), institution)
        self.assertNotIn('星光试收', str(flow))
        self.assertNotIn('TRIAL|', str(flow))
        actions = flow['WFWorkflowActions']
        # On iOS 27 a tap on the card body can open the editor. Running
        # from there should never send the user back into the same loop.
        note = actions[0]['WFWorkflowActionParameters']['WFCommentActionText']
        self.assertIn('右下角',note)
        self.assertIn('按内容收件',note)
        self.assertIn('▶',note)
        self.assertNotIn('卡片中间',note)
        self.assertTrue(flow['WFWorkflowHasShortcutInputVariables'])
        from urllib.parse import parse_qs, urlsplit
        scanner = urlsplit(phone_shortcut.APPLE_SCANNER)
        self.assertEqual((scanner.scheme, scanner.netloc), ('shortcuts', 'run-shortcut'))
        self.assertEqual(parse_qs(scanner.query), dict(name=[flow['WFWorkflowName']], input=['text'],
                                                       text=[source['OPEN_CAMERA']]))
        self.assertIn(source['OPEN_CAMERA'], str(actions))
        self.assertEqual(flow['WFWorkflowInputContentItemClasses'], ['WFStringContentItem'])
        self.assertNotEqual(source['PROFILE'], source['LEGACY_PROFILE'])
        ids_used = set(re.findall(r"'OutputUUID': '([A-Z0-9-]+)'", str(flow)))
        self.assertEqual(ids_used, {a['WFWorkflowActionParameters']['UUID'] for a in actions
                                   if 'UUID' in a['WFWorkflowActionParameters']})
        self.assertFalse(flow.get('WFWorkflowImportQuestions'))
        root, pending, repair = [a['WFWorkflowActionParameters'] for a in actions
                                 if a['WFWorkflowActionIdentifier'].endswith('file.createfolder')]
        # An absent WFFolder selected the unavailable default Shortcuts location on iPhone.
        self.assertEqual(root['WFFolder']['fileLocation']['WFFileLocationType'], 'LocalStorage')
        self.assertEqual(root['WFFolder']['fileLocation']['relativeSubpath'], '')
        self.assertEqual(root['WFFilePath'], 'Stella-12368')
        for directory in (pending, repair):
            self.assertEqual(directory['WFFolder'],root['WFFolder'])
            self.assertEqual(directory['WFFilePath'],'Stella-12368/Pending')
        ids = [step['WFWorkflowActionIdentifier'].split('.')[-1] for step in actions]
        self.assertLess(ids.index('scanbarcode'),ids.index('createfolder'))
        self.assertLess(ids.index('createfolder'),ids.index('runsshscript'))
        calls = []
        for step in actions:
            name = step['WFWorkflowActionIdentifier']
            params = step['WFWorkflowActionParameters']
            self.assertNotEqual(params.get('WFContentItemPropertyName'),'File Path')
            self.assertNotIn(name, ('is.workflow.actions.file.select', 'is.workflow.actions.ask'))
            if name.endswith('documentpicker.save'):
                self.assertIs(params['WFAskWhereToSave'], False)
                self.assertEqual(params['WFFolder'],root['WFFolder'])
                self.assertNotEqual(params['WFFileDestinationPath'], source['LEGACY_PROFILE'])
            if name.endswith('documentpicker.open'):
                self.assertIs(params['WFShowFilePicker'], False)
                self.assertEqual(params['WFFile'],root['WFFolder'])
            self.assertTrue(name.startswith('is.workflow.actions.'))
            self.assertNotIn(name.split('.')[-1], ['downloadurl','sendmessage','sendemail','openurl','setclipboard'])
            if name.endswith('runsshscript'):
                params = step['WFWorkflowActionParameters']
                calls.append(params['WFSSHScript'])
                self.assertEqual(params['WFSSHPort'],str(phone_apple.PORT))
                for field in ('WFSSHHost', 'WFSSHPassword'):
                    dynamic = params[field]
                    self.assertEqual(dynamic['WFSerializationType'], 'WFTextTokenString')
                    self.assertEqual(dynamic['Value']['string'], '\ufffc')
                    self.assertEqual(dynamic['Value']['attachmentsByRange']['{0, 1}']['Type'], 'ActionOutput')
        # PAIR, shared CHECK / fresh delivery, then pending judicial notices.
        self.assertEqual(calls,[phone_apple.COMMAND]*3)
        for name,good,bad in [
                ('INVITATION','S27|192.168.25.62|'+'A'*32,
                 ['S27|8.8.8.8|'+'a'*32,'S27|192.168.1.300|'+'a'*32,'S27|localhost|'+'b'*32]),
                ('SENDER','+8613800000000',['+','10|601','人名','a@b.com','123\n456','1'*65,''])]:
            pattern=source[name].replace(r'\z',r'\Z')
            self.assertRegex(good,pattern)
            for value in bad:
                self.assertNotRegex(value,pattern)
        self.assertEqual(hashlib.sha256(plistlib.dumps(flow,fmt=plistlib.FMT_BINARY)).hexdigest(),
                         '4650ce9aa3f214c8dea2b3a2cd745b297ebc0321740803cad6261f2429043d09')
        self.assertEqual(hashlib.sha256(phone_shortcut.attachment(apple=True).body).hexdigest(),phone_shortcut.APPLE_SHA256)

    def test_inbox_uses_metadata_and_fixed_inline_code_only(self):
        from backend.phone_shortcut import INBOX_FILE, INBOX_SHA256, attachment
        builder = runpy.run_path(str(INBOX_FILE.with_name('build_inbox.py')))
        workflow = builder['workflow']()
        self.assertEqual(workflow['WFWorkflowName'], 'Stella 法院短信')
        actions = workflow['WFWorkflowActions']
        inline = [a['WFWorkflowActionParameters'] for a in actions
                  if a['WFWorkflowActionIdentifier'] == builder['INLINE']]
        self.assertEqual(len(inline),3)
        for action in inline:
            self.assertEqual(action['script'], builder['source']())
            self.assertFalse(action['runInApp'])
            self.assertEqual(action['parameter']['Value']['Type'],'ActionOutput')
        properties = [value['Aggrandizements'][0]['PropertyName']
                      for a in actions if a['WFWorkflowActionIdentifier'].endswith('.gettext')
                      for value in a['WFWorkflowActionParameters']['WFTextActionText']['Value']['attachmentsByRange'].values()
                      if value.get('Aggrandizements')]
        self.assertEqual(properties,['Sender','Content'])
        data = plistlib.dumps(workflow,fmt=plistlib.FMT_BINARY)
        self.assertEqual(hashlib.sha256(data).hexdigest(),'98730f630f4155220f8e75e10cc1d45f64ee45913af80fee6273d93ecd6afab7')
        self.assertEqual(hashlib.sha256(attachment(inbox=True).body).hexdigest(),INBOX_SHA256)
        self.assertEqual(attachment(inbox=True).body,INBOX_FILE.read_bytes())
        self.assertFalse(attachment(True,inbox=True).body)

    def test_trial_requires_no_file_picker_and_only_notifies_on_test_text(self):
        from backend.phone_shortcut import FILE, SHA256
        builder = runpy.run_path(str(FILE.with_name('build_trial.py')))
        workflow = builder['workflow']()
        self.assertEqual(workflow['WFWorkflowName'], 'Stella 试收短信')
        self.assertFalse(workflow.get('WFWorkflowImportQuestions'))
        actions = workflow['WFWorkflowActions']
        self.assertEqual([item['WFWorkflowActionIdentifier'].removeprefix('is.workflow.actions.') for item in actions],
                         ['comment', 'conditional', 'showresult', 'exit', 'conditional', 'detect.text',
                          'text.match', 'conditional', 'nothing', 'notification', 'conditional', 'nothing'])
        steps = [item['WFWorkflowActionParameters'] for item in actions]
        self.assertEqual(steps[1]['WFCondition'], 101)
        self.assertEqual(steps[1]['WFInput']['Variable']['Value'], {'Type':'ExtensionInput'})
        for label in ('完成', '电脑', '我已添加'):
            self.assertIn(label, steps[2]['Text'])
        for term in ('STELLA-', '文件夹', '自动化', '联系人', '立即运行', '已同步'):
            self.assertNotIn(term, steps[2]['Text'])
        self.assertEqual(steps[5]['WFInput']['Value'], {'Type':'ExtensionInput'})
        self.assertEqual(steps[6]['text']['Value']['attachmentsByRange']['{0, 1}']['OutputUUID'], steps[5]['UUID'])
        self.assertEqual(steps[7]['WFInput']['Variable']['Value']['OutputUUID'], steps[6]['UUID'])
        self.assertEqual(steps[7]['WFCondition'], 100)
        for start, end in ((1, 4), (7, 10)):
            self.assertEqual(steps[start]['GroupingIdentifier'], steps[end]['GroupingIdentifier'])
            self.assertEqual(steps[end]['WFControlFlowMode'], 2)
        pattern = steps[6]['WFMatchTextPattern']
        self.assertEqual(pattern, r'\A开庭测试\z')
        # Python 3.12 uses \Z for the equivalent strict end-of-string anchor.
        regex = re.compile(pattern.replace(r'\z', r'\Z'))
        self.assertTrue(regex.search('开庭测试'))
        for other in ('', '开庭测试 123', '验证码', '真实开庭通知', '开庭测试\n', ' STELLA-1'):
            self.assertFalse(regex.search(other))
        self.assertEqual(steps[9]['WFNotificationActionTitle'], '收到测试短信了')
        self.assertIsInstance(steps[9]['WFNotificationActionBody'], str)
        self.assertIn('没有发给电脑', steps[9]['WFNotificationActionBody'])
        data = plistlib.dumps(workflow, fmt=plistlib.FMT_BINARY)
        self.assertEqual(hashlib.sha256(data).hexdigest(), '953b2ede5d8995ed8bda8b2fdf4fccd63ffad859c7192b46e8c408e95b23be19')
        self.assertEqual(hashlib.sha256(FILE.read_bytes()).hexdigest(), SHA256)
        self.assertTrue(FILE.read_bytes().startswith(b'AEA1'))


def sample(n):
    return f'STELLA-TEST-1\n20260101000000000-{n:06d}\n12368\n【模拟法院】开庭通知 {n}\nEND\n'


class ShortcutFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = lambda: sqlite3.connect(self.root / 'lab.sqlite')
        judicial_inbox._ensure_schema(self.db)
        self.trial = ShortcutTrial(self.root, self.db)

    def counts(self):
        with self.db() as db:
            notices = db.execute("SELECT COUNT(*) FROM case_manager_judicial_messages WHERE workflow_status='pending'").fetchone()[0]
            # Stella creates its receipt table only on the first accepted event.
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='phone_sms_receipts'").fetchone()
            receipts = db.execute("SELECT COUNT(DISTINCT receipt) FROM phone_sms_receipts").fetchone()[0] if exists else 0
        return notices, receipts

    def test_reconnect_lost_ack_restart_and_replay(self):
        phone = self.root / 'local'
        phone.mkdir()
        for n in range(1, 21):
            (phone/f'{n}.txt').write_text(sample(n), encoding='utf-8')
        self.assertFalse(self.trial.poll())
        for source in phone.glob('*.txt'):
            (self.trial.drop/source.name).write_bytes(source.read_bytes())
        with patch.object(Path, 'replace', side_effect=OSError('simulated offline')):
            self.assertEqual(set(self.trial.poll().values()), {None})
        self.assertEqual(self.counts(), (20, 20))
        self.assertFalse(list(self.trial.acks.glob('*.ok')))
        restarted = ShortcutTrial(self.root, self.db)
        delivered = restarted.poll()
        self.assertEqual(len(set(delivered.values())), 20)
        self.assertNotIn(None, delivered.values())
        self.assertEqual(len(list(restarted.acks.glob('*.ok'))), 20)
        (restarted.drop/'copy.txt').write_bytes(b'\xef\xbb\xbf' + sample(1).replace('\n','\r\n').encode())
        self.assertEqual(restarted.poll()['copy.txt'], delivered['1.txt'])
        self.assertEqual(self.counts(), (20, 20))

    def test_interrupted_write_conflict_and_unapproved_input(self):
        path = self.trial.drop/'sample.txt'
        msg = sample(1)
        for content in (msg[:-4], msg.replace('12368', '10086'), msg.replace('12368', ''),
                        msg.replace('开庭通知', '验证码'), msg.replace('【模拟法院】', '【其他法院】'),
                        msg.replace('20260101000000000', '../'), 'x'*4097):
            path.write_bytes(content.encode())
            self.assertIsNone(self.trial.poll()[path.name])
        self.assertEqual(self.counts(), (0, 0))
        path.write_bytes(msg.encode())
        self.assertTrue(self.trial.poll()[path.name])
        path.write_bytes(msg.replace('通知 1', '通知 2').encode())
        self.assertIsNone(self.trial.poll()[path.name])
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(len(list(self.trial.acks.glob('*.ok'))), 1)
        self.assertTrue(path.exists())

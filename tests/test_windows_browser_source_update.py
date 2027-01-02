import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts.windows.browser_source_updates import install_routes, launch_helper
from scripts.windows import source_profile_backup, source_recovery
from scripts.windows.source_worker import check_source_update


REVISION = 'b' * 40
HEADER = {'X-Stella-Source-Update': 'browser-v1', 'Sec-Fetch-Site': 'same-origin'}


class BrowserUpdateRoutesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'source'
        self.runtime = Path(self.temporary.name) / 'profile'
        self.root.mkdir()
        self.runtime.mkdir()
        self.checker = Mock(return_value={'event': 'check', 'source': True, 'available': True,
                                          'version': '源码 bbbbbbbb', 'build': REVISION})
        self.verifier, self.launcher = Mock(), Mock()
        app = FastAPI()
        self.finish_install = install_routes(app, self.root, self.runtime, checker=self.checker,
                                             verifier=self.verifier, launcher=self.launcher)
        self.client = TestClient(app, base_url='http://127.0.0.1:18865', client=('127.0.0.1', 1234))
        self.addCleanup(self.client.close)

    def token(self):
        result = self.client.get('/api/source-update/session', headers=HEADER)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        return result.json()['token']

    def test_quit_needs_current_session_origin_and_idle_workspace(self):
        url = '/api/source-update/quit'
        stop = self.runtime/'stop-request'
        headers = {**HEADER, 'Origin': 'http://127.0.0.1:18865', 'X-Stella-Source-Token': self.token()}
        for bad in ({'Origin': 'http://other.invalid'}, {'X-Stella-Source-Token': 'old'},
                    {'Sec-Fetch-Site': 'cross-site'}, {'Host': 'outside.invalid'}):
            self.assertEqual(self.client.post(url, headers={**headers, **bad}).status_code, 403)
            self.assertFalse(stop.exists())
        stop.write_text('other')
        self.assertEqual(self.client.post(url, headers=headers).status_code, 503)
        self.assertEqual(stop.read_text(), 'other')
        stop.unlink()
        self.assertEqual(self.client.post(url, headers=headers).json(), {'quitting': True})
        self.assertEqual([p.name for p in self.runtime.iterdir()], ['stop-request'])
        self.assertEqual(self.client.post(url, headers=headers).status_code, 409)
        self.assertEqual(self.client.post('/api/source-update/install', headers=headers,
                                         json={'expectedRevision': REVISION}).status_code, 409)
        self.launcher.assert_not_called()

    def test_fresh_session_only_marks_the_verified_revision_and_keeps_manual_check(self):
        for expected in (REVISION, 'c' * 40, ''):
            app = FastAPI()
            with patch.dict(os.environ, STELLA_FIRST_INSTALL_REVISION=expected, STELLA_SOURCE_REVISION=REVISION):
                install_routes(app, self.root, self.runtime, checker=self.checker)
                self.assertNotIn('STELLA_FIRST_INSTALL_REVISION', os.environ)
            with TestClient(app, base_url='http://127.0.0.1:18865', client=('127.0.0.1', 1234)) as client:
                data = client.get('/api/source-update/session', headers=HEADER).json()
                self.assertEqual(data['firstInstallCheckedAt'] > 0, expected == REVISION)
                self.checker.reset_mock()
                headers = dict(HEADER, **{'X-Stella-Source-Token': data['token']})
                self.assertEqual(client.get('/api/source-update/status', headers=headers).status_code, 200)
                self.checker.assert_called_once_with(self.root)

    def test_components_authorization_and_repair(self):
        from backend import windows_components
        endpoint = '/api/source-update/components'
        headers = dict(HEADER, **{'X-Stella-Source-Token': self.token()})
        self.assertEqual(self.client.get(endpoint, headers=HEADER).status_code, 403)
        self.assertEqual(self.client.post(endpoint, headers=headers).status_code, 403)
        headers['Origin'] = 'http://127.0.0.1:18865'
        tool = self.root / 'scripts/windows/court_components.py'
        tool.parent.mkdir(parents=True)
        tool.touch()
        with patch.object(windows_components, 'status', return_value={'ready':True}), \
                patch('scripts.windows.browser_source_updates.subprocess.run',return_value=SimpleNamespace(returncode=0)) as run:
            self.assertTrue(self.client.get(endpoint, headers=headers).json()['ready'])
            run.assert_not_called()
            self.assertTrue(self.client.post(endpoint, headers=headers).json()['ready'])
            self.assertEqual(run.call_args.args[0][-2:], [str(tool), '--repair'])
            self.launcher.assert_not_called()

    def test_new_install_runs_once_in_background_and_manual_retry_is_explicit(self):
        from backend import windows_components as local
        endpoint = '/api/source-update/components'
        headers = {**HEADER, 'X-Stella-Source-Token': self.token(),
                   'Origin': 'http://127.0.0.1:18865', 'Prefer': 'respond-async'}
        tool = self.root / 'scripts/windows/court_components.py'
        tool.parent.mkdir(parents=True)
        tool.touch()
        started, resume = threading.Event(), threading.Event()
        def prepare(*args, **kwargs):
            local.save(local.PROGRESS, '正在准备中文识别。')
            started.set()
            if not resume.wait(5):
                raise OSError('test worker timed out')
            raise subprocess.TimeoutExpired('test', kwargs['timeout'])
        def finished():
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                data = self.client.get(endpoint, headers=headers).json()
                if not data.get('preparing'):
                    return data
                time.sleep(.01)
            self.fail('component worker did not finish')
        def succeed(*args, **kwargs):
            local.save(local.STATUS, {'ready': True, 'checks': {}, 'message': 'ok'})
            return SimpleNamespace(returncode=0)
        with patch.object(local, 'STATUS', self.root/'status'), patch.object(local, 'PROGRESS', self.root/'stage'), \
                patch('scripts.windows.browser_source_updates.subprocess.run', side_effect=prepare) as run:
            self.finish_install()
            run.assert_not_called()
            self.assertFalse(local.STATUS.exists())
            local.queue_first_install()
            self.finish_install()
            try:
                self.assertTrue(started.wait(1))
                self.assertNotIn('pending', local.status())
                data = self.client.get(endpoint, headers=headers).json()
                self.assertTrue(data['preparing'])
                self.assertEqual(data['message'], '正在准备中文识别。')
                self.assertEqual(self.client.post(endpoint, headers=headers).status_code, 409)
                self.assertEqual(self.client.post('/api/source-update/install', headers=headers,
                                                   json={'expectedRevision': REVISION}).status_code, 409)
                self.finish_install()
                self.assertEqual(run.call_count, 1)
            finally:
                resume.set()
            self.assertIn('检查并修复', finished()['message'])
            local.queue_first_install()
            self.finish_install()
            self.assertEqual(run.call_count, 1)
            run.side_effect = succeed
            self.assertEqual(self.client.post(endpoint, headers=headers).status_code, 202)
            self.assertTrue(finished()['ready'])
            saved = local.STATUS.read_bytes()
            for _ in range(3):
                self.finish_install()
                self.assertTrue(self.client.get(endpoint, headers=headers).json()['ready'])
            self.assertEqual(run.call_count, 2)
            self.assertEqual(saved, local.STATUS.read_bytes())
            self.launcher.assert_not_called()

    def test_cross_site_invalid_host_and_remote_peers_cannot_get_token(self):
        self.assertEqual(self.client.get('/api/source-update/session').status_code, 403)
        self.assertEqual(self.client.get('/api/source-update/session', headers={**HEADER, 'Host': 'evil.example:18865'}).status_code, 403)
        self.assertEqual(self.client.get('/api/source-update/session', headers={**HEADER, 'Sec-Fetch-Site': 'cross-site'}).status_code, 403)
        app = self.client.app
        with TestClient(app, base_url='http://127.0.0.1:18865', client=('192.0.2.10', 1)) as remote:
            self.assertEqual(remote.get('/api/source-update/session', headers=HEADER).status_code, 403)

    def missing_metadata(self):
        self.root = self.root.resolve()
        def git(*args):
            return subprocess.check_output(['git', '-C', self.root, *args], text=True).strip()
        git('init', '-q')
        git('config', 'core.autocrlf', 'true')
        (self.root / '.gitignore').write_bytes(b'.venv/\r\ndata/\r\n')
        self.code = self.root / '中文 file.txt'
        self.code.write_bytes(b'original\r\n')
        (self.root / 'binary').write_bytes(b'\0\xff\r\n')
        git('add', '.')
        git('update-index', '--chmod=+x', 'binary')
        git('config', 'core.filemode', 'false')
        git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'fixture')
        self.head = git('rev-parse', 'HEAD')
        environment = self.root / '.venv'
        environment.mkdir()
        (environment / '.stella-source-managed').write_bytes(b'fresh-lock-v1\r\n')
        self.private = self.root / 'data' / 'ignored.db'
        self.private.parent.mkdir()
        self.private.write_bytes(b'anonymous profile')
        subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', source_recovery.__file__, self.root, self.head],
                       check=True)
        self.pointer = self.root / '.git'
        self.pointer.rename(self.root.parent / 'original')
        self.checker.side_effect = check_source_update
        self.headers = {**HEADER, 'Origin': 'http://127.0.0.1:18865', 'X-Stella-Source-Token': self.token()}

    def repair(self, revision=None, headers=None):
        return self.client.post('/api/source-update/repair', headers=headers or self.headers,
                                json={'expectedRevision': revision or self.head})

    def get_status(self):
        return self.client.get('/api/source-update/status', headers=self.headers)

    @unittest.skipUnless(sys.platform in ('darwin', 'win32'), 'requires exclusive directory rename')
    def test_missing_git_requires_explicit_same_entry_repair_then_rechecks_stable(self):
        self.missing_metadata()
        self.assertEqual(self.repair().status_code, 409)
        self.assertEqual(self.get_status().json(), {'source': True, 'event': 'repair', 'repairRevision': self.head})
        for key in ('Origin', 'X-Stella-Source-Token'):
            self.assertEqual(self.repair(headers={**self.headers, key: 'wrong'}).status_code, 403)
        self.assertEqual(self.repair(REVISION).status_code, 409)
        self.verifier.side_effect = RuntimeError('wrong shortcut')
        self.assertEqual(self.repair().status_code, 409)
        self.verifier.side_effect = [None, RuntimeError('changed shortcut')]
        self.assertEqual(self.repair().status_code, 409)
        self.assertFalse(self.pointer.exists())
        self.verifier.side_effect = None
        self.assertEqual(self.repair().json(), {'restored': self.head})
        self.assertEqual(self.repair().status_code, 409)
        self.assertEqual(source_recovery.checked_revision(self.root)[1], self.head)
        self.assertEqual(self.code.read_bytes(), b'original\r\n')
        self.assertEqual(self.private.read_bytes(), b'anonymous profile')
        self.assertFalse((self.pointer / 'objects/info/alternates').exists())
        with patch('scripts.windows.source_worker.run_git', return_value=self.head + '\trefs/heads/stella-stable'):
            self.assertFalse(self.get_status().json()['available'])
        self.launcher.assert_not_called()
        self.assertFalse(list(self.runtime.iterdir()))

    def test_repair_preserves_local_edits_foreign_repositories_and_legacy_installs(self):
        self.missing_metadata()
        self.assertEqual(self.get_status().json()['repairRevision'], self.head)
        for change in (b'original\n', b'my local edit\r\n'):
            self.code.write_bytes(change)
            self.assertEqual(self.repair().status_code, 409)
            self.assertEqual(self.code.read_bytes(), change)
        self.code.write_bytes(b'original\r\n')
        extra = self.root / 'new.txt'
        extra.touch()
        self.assertEqual(self.repair().status_code, 409)
        self.assertTrue(extra.exists())
        extra.unlink()
        self.assertFalse(self.pointer.exists())
        self.pointer.write_bytes(b'gitdir: ../broken\n')
        self.assertEqual(self.repair().status_code, 409)
        self.assertEqual(self.pointer.read_bytes(), b'gitdir: ../broken\n')
        self.pointer.unlink()
        parent = self.root.parent / '.git'
        parent.mkdir()
        self.assertEqual(self.get_status().status_code, 503)
        self.assertEqual(self.repair().status_code, 409)
        parent.rmdir()
        record = self.root / '.venv' / source_recovery.RECORD
        record.write_bytes(b'invalid')
        self.assertEqual(self.get_status().status_code, 503)
        record.unlink()
        self.assertEqual(self.get_status().status_code, 503)
        self.assertFalse(self.pointer.exists())
        self.launcher.assert_not_called()

    def test_install_requires_token_same_origin_and_unchanged_stable_revision(self):
        token = self.token()
        headers = {**HEADER, 'X-Stella-Source-Token': token}
        self.assertEqual(self.client.get('/api/source-update/status', headers=headers).json()['build'], REVISION)
        self.assertEqual(self.client.post('/api/source-update/install', headers=headers,
                                          json={'expectedRevision': REVISION}).status_code, 403)
        headers['Origin'] = 'http://127.0.0.1:18865'
        self.assertEqual(self.client.post('/api/source-update/install', headers={**headers, 'X-Stella-Source-Token': 'wrong'},
                                          json={'expectedRevision': REVISION}).status_code, 403)
        self.assertEqual(self.client.post('/api/source-update/install', headers=headers,
                                          json={'expectedRevision': 'a' * 40}).status_code, 409)
        self.launcher.assert_not_called()
        response = self.client.post('/api/source-update/install', headers=headers, json={'expectedRevision': REVISION})
        self.assertEqual(response.status_code, 200)
        self.assertTrue((self.runtime / 'stop-request').is_file())
        args = self.launcher.call_args.args
        self.assertEqual(args[:2], (self.root, REVISION))
        self.assertRegex(args[2], r'^[0-9a-f]{32}$')
        self.assertEqual((self.runtime / ('update-authorization-' + args[2])).read_text(), REVISION)
        self.assertEqual(self.client.post('/api/source-update/install', headers=headers,
                                          json={'expectedRevision': REVISION}).status_code, 409)

    def test_failed_verification_does_not_stop_server_or_authorize_helper(self):
        token = self.token()
        self.verifier.side_effect = RuntimeError('shortcut changed')
        response = self.client.post('/api/source-update/install',
                                    headers={**HEADER, 'Origin': 'http://127.0.0.1:18865',
                                             'X-Stella-Source-Token': token},
                                    json={'expectedRevision': REVISION})
        self.assertEqual(response.status_code, 503)
        self.launcher.assert_not_called()
        self.assertFalse((self.runtime / 'stop-request').exists())
        self.assertEqual(list(self.runtime.glob('update-authorization-*')), [])

    def test_failed_stop_request_never_creates_helper_authorization(self):
        token = self.token()
        (self.runtime / 'stop-request').write_text('existing')
        response = self.client.post('/api/source-update/install',
                                    headers={**HEADER, 'Origin': 'http://127.0.0.1:18865',
                                             'X-Stella-Source-Token': token},
                                    json={'expectedRevision': REVISION})
        self.assertEqual(response.status_code, 503)
        self.launcher.assert_called_once()
        self.assertEqual(list(self.runtime.glob('update-authorization-*')), [])

    def test_helper_opens_a_console_without_inheriting_null_standard_handles(self):
        script = self.root / 'scripts/windows/source-update-browser.ps1'
        script.parent.mkdir(parents=True)
        script.touch()
        with patch('subprocess.CREATE_NEW_CONSOLE', 0x10, create=True), patch('subprocess.Popen') as popen:
            launch_helper(self.root, REVISION, 'a' * 32)
        self.assertEqual(popen.call_args.kwargs['creationflags'], 0x10)
        self.assertEqual(popen.call_args.kwargs['cwd'], str(self.root.parent))
        self.assertNotIn('stdin', popen.call_args.kwargs)
        self.assertIn(str(script), popen.call_args.args[0])


class WindowsProfileBackupTests(unittest.TestCase):
    def test_browser_liveness_recognizes_exact_court_profile_roots(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = Path(folder)
            court = runtime / 'data' / 'court_online_service'
            accounts = court / 'browser-profiles'
            account = accounts / 'acct_0123456789abcdef'
            chromium = Mock(info={'name': 'chrome.exe'})
            psutil = SimpleNamespace(process_iter=Mock(return_value=[chromium]))
            with patch.dict('sys.modules', {'psutil': psutil}):
                for profile, active in ((court / 'browser-profile', True), (account, True),
                                        (accounts / 'legacy', True), (accounts, False),
                                        (account / 'Default', False), (accounts / 'invalid', False),
                                        (runtime / 'ordinary-chrome', False)):
                    with self.subTest(profile=profile):
                        chromium.cmdline.return_value = ['chrome.exe', f'--user-data-dir={profile}']
                        self.assertEqual(source_profile_backup.browser_is_running(runtime), active)
                chromium.cmdline.return_value = ['chrome.exe', '--user-data-dir', str(account)]
                self.assertTrue(source_profile_backup.browser_is_running(runtime))

    def test_backup_retains_data_and_excludes_only_the_transient_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / 'profile'
            profile.mkdir()
            (profile / 'source.lock').write_text('lock')
            (profile / 'case.txt').write_text('anonymous case')
            with patch.object(source_profile_backup, 'browser_is_running', return_value=False):
                target = source_profile_backup.backup(profile, root / 'backups')
            self.assertEqual((target / 'case.txt').read_text(), 'anonymous case')
            self.assertFalse((target / 'source.lock').exists())
            self.assertTrue((target.parent / 'backup-complete').exists())
            self.assertEqual((profile / 'source.lock').read_text(), 'lock')

    def test_links_and_active_browser_stop_before_a_backup_is_marked_complete(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / 'profile'
            profile.mkdir()
            try:
                (profile / 'link').symlink_to(root, target_is_directory=True)
            except OSError:
                # Windows may disallow symlink creation for an ordinary user.
                pass
            else:
                with patch.object(source_profile_backup, 'browser_is_running', return_value=False):
                    with self.assertRaisesRegex(source_profile_backup.BackupError, '链接'):
                        source_profile_backup.backup(profile, root / 'backups')
                (profile / 'link').unlink()
            with patch.object(source_profile_backup, 'browser_is_running', return_value=True):
                with self.assertRaisesRegex(source_profile_backup.BackupError, '浏览器'):
                    source_profile_backup.backup(profile, root / 'backups')
            self.assertEqual(list((root / 'backups').glob('*/backup-complete')), [])


if __name__ == '__main__':
    unittest.main()

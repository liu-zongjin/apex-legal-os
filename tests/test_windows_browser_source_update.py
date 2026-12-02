from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts.windows.browser_source_updates import install_routes, launch_helper
from scripts.windows import source_profile_backup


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
        install_routes(app, self.root, self.runtime, checker=self.checker,
                       verifier=self.verifier, launcher=self.launcher)
        self.client = TestClient(app, base_url='http://127.0.0.1:18865', client=('127.0.0.1', 1234))
        self.addCleanup(self.client.close)

    def token(self):
        result = self.client.get('/api/source-update/session', headers=HEADER)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        return result.json()['token']

    def test_cross_site_invalid_host_and_remote_peers_cannot_get_token(self):
        self.assertEqual(self.client.get('/api/source-update/session').status_code, 403)
        self.assertEqual(self.client.get('/api/source-update/session', headers={**HEADER, 'Host': 'evil.example:18865'}).status_code, 403)
        self.assertEqual(self.client.get('/api/source-update/session', headers={**HEADER, 'Sec-Fetch-Site': 'cross-site'}).status_code, 403)
        app = self.client.app
        with TestClient(app, base_url='http://127.0.0.1:18865', client=('192.0.2.10', 1)) as remote:
            self.assertEqual(remote.get('/api/source-update/session', headers=HEADER).status_code, 403)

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

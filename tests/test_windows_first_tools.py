"""Windows Git first-run checks, with synthetic files and no real installer."""
from contextlib import ExitStack
import ctypes as c
import hashlib
import json
import threading
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.windows import source_first_tools as tools


class FirstToolsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.local = self.root / '普通 用户'
        self.programs = self.root / 'Program Files'
        self.user_git = self.local / 'Programs/Git'
        self.system = self.root / 'Windows'
        self.progress = Mock()
        self.enterContext(patch.dict(os.environ, {
            'LOCALAPPDATA': str(self.local), 'ProgramFiles': str(self.programs), 'SystemRoot': str(self.system),
            'ProgramW6432': '', 'PATH': os.pathsep.join(['', '.', str(self.root / 'Downloads')]),
            'TEMP': str(self.root / '暂存'), 'TMP': str(self.root / '暂存'),
        }))
        self.registry = self.enterContext(patch.object(tools, '_registered', return_value=[]))
        self.version = self.enterContext(patch.object(subprocess, 'check_output',
                                                      return_value=b'git version 2.56.1.windows.2\r\n'))
        self.fetch = self.enterContext(patch.object(tools.source_download, 'download',
                                                    side_effect=AssertionError('unexpected network')))
        self.launch = self.enterContext(patch.object(subprocess, 'Popen',
                                                     side_effect=AssertionError('unexpected process')))
        self.kernel = self.enterContext(patch.object(c, 'WinDLL', create=True)).return_value
        self.kernel.CreateFileW.return_value = 123

    def install(self, root):
        git = root / 'cmd/git.exe'
        openssl = root / 'mingw64/bin/openssl.exe'
        for path in (git, openssl):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        return git

    def test_pins_match_the_standalone_bootstrap(self):
        spec = Path(tools.__file__).with_name('source-tools.ps1').read_text(encoding='utf-8-sig')
        section = spec.split('if ($NeedGit) {')[1].split('if ($NeedPython)')[0]
        self.assertIn(f"Size={tools.GIT_SIZE}; Hash='{tools.GIT_SHA256}'", section)
        self.assertEqual(tuple(re.findall(r"https://[^']+\.exe", section)), tools.GIT_URLS)
        entry = Path(tools.__file__).with_name('click-python.cmd').read_text(encoding='utf-8')
        self.assertIn("$pin='" + tools.GIT_SHA256 + "'", entry)
        self.assertIn('--max-filesize ' + str(tools.GIT_SIZE), entry)
        self.assertIn(tools.GIT_URLS[0], entry)
        self.assertIn("Get-FileHash -Algorithm SHA256 -LiteralPath $tmp).Hash -eq $pin", entry)
        self.assertIn(f"Arguments='{' '.join(tools.GIT_ARGS)}'", section)

    def test_existing_install_precedes_path_and_is_inherited_without_an_empty_path_entry(self):
        git = self.install(self.programs / 'Git')
        self.install(self.user_git)
        (self.root / 'Downloads').mkdir()
        (self.root / 'Downloads/git.exe').touch()
        self.assertEqual(tools.ensure_git(self.progress), str(git))
        self.version.assert_called_once()
        self.assertEqual(self.version.call_args.args[0], [str(git), '--version'])
        self.assertEqual(os.environ['PATH'].split(os.pathsep), [str(git.parent), str(self.root / 'Downloads')])
        self.assertEqual(os.environ['NoDefaultCurrentDirectoryInExePath'], '1')
        self.assertFalse((self.local / 'StellaSourceDownloads').exists())

    def test_untrusted_or_incomplete_entries_are_skipped_before_execution(self):
        bad = [self.root / 'Downloads/Git', self.root / '暂存/Git', self.local / 'StellaSourceDownloads/Git']
        for path in bad:
            self.install(path)
        incomplete = self.programs / 'Git'
        self.install(incomplete)
        (incomplete / 'mingw64/bin/openssl.exe').unlink()
        installed = self.root / 'Tools/Git'
        git = self.install(installed)
        self.registry.return_value = [*bad, Path('.'), Path('//server/share/git'), installed]
        self.assertEqual(tools.ensure_git(self.progress), str(git))
        self.version.assert_called_once()
        self.assertEqual(self.version.call_args.args[0][0], str(git))

    def test_git_probe_timeout_or_bad_version_is_not_accepted(self):
        self.install(self.user_git)
        self.version.side_effect = [subprocess.TimeoutExpired('git', 8), b'unknown\n']
        for _ in range(2):
            self.assertIsNone(tools._installed(self.local))

    def fake_package(self):
        data = b'fake package'
        self.enterContext(patch.object(tools, 'GIT_SHA256', hashlib.sha256(data).hexdigest()))
        self.enterContext(patch.object(tools, 'GIT_SIZE', len(data)))
        folder = tools.source_download.cache_dir()
        return data, folder / (tools.GIT_SHA256 + '.exe')

    def test_download_verify_then_per_user_setup_and_immediate_rediscovery(self):
        data, package = self.fake_package()
        source = package.with_suffix('')
        source.write_bytes(data)
        self.fetch.side_effect = None
        self.fetch.return_value = source
        events = []
        def check(path):
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(self.kernel.CreateFileW.call_args.args[:3], (str(package), 0x80000000, 1))
            self.kernel.CloseHandle.assert_not_called()
            events.append('verify')
        def setup(path, destination):
            self.assertEqual((path, destination), (package, self.user_git))
            self.kernel.CloseHandle.assert_not_called()
            events.append('setup')
            self.install(destination)
        with patch.object(tools, '_check_signature', check), patch.object(tools, '_run_setup', setup), \
                patch.object(tools, '_warm_cache') as warm:
            self.assertEqual(tools.ensure_git(self.progress), str(self.user_git / 'cmd/git.exe'))
        warm.assert_called_once_with()
        self.assertEqual(events, ['verify', 'setup'])
        self.kernel.CloseHandle.assert_called_once_with(123)
        self.assertEqual(self.fetch.call_args.args, (tools.GIT_URLS, len(data), tools.GIT_SHA256, package.parent))
        self.assertGreater(self.fetch.call_args.kwargs['deadline'], 0)
        self.assertTrue(all(isinstance(call.args[0], str) for call in self.progress.call_args_list))

    def test_setup_can_warm_the_cache_until_source_checkout_finishes(self):
        _, package = self.fake_package()
        package.write_bytes(b'fake package')
        with patch.object(tools, '_check_signature'), patch.object(tools, '_warm_cache') as warm, \
                patch.object(tools, '_run_setup', side_effect=lambda p, dst: self.install(dst)):
            with ExitStack() as checkout:
                tools.ensure_git(self.progress, preparation=checkout)
                warm.return_value.__enter__.assert_called_once()
                warm.return_value.__exit__.assert_not_called()
            warm.return_value.__exit__.assert_called_once()

    def test_cache_only_prepares_regular_large_windows_wheels_and_does_not_require_network(self):
        from scripts import source_wheels
        self.assertEqual(tools.MIRRORS, source_wheels.MIRRORS)
        files = tools._large_wheels()
        self.assertGreater(len(files), 3)
        names = [name.split('/')[-1] for name, _, _ in files]
        workspace = json.loads(tools.PACKAGES.read_bytes())['windows-x64']
        self.assertEqual(files[0][1], max(v[1] for k,v in workspace.items() if not k.startswith(('ddddocr==', 'jieba=='))))
        self.assertTrue(any(name.startswith('tesserocr-') for name in names))
        self.assertTrue(any(name.startswith('playwright-') for name in names))
        self.assertFalse(any(name.startswith(('ddddocr-', 'jieba-')) for name in names))
        downloading = threading.Event()
        def offline(*args, **kwargs):
            downloading.set()
            raise TimeoutError('synthetic offline')
        self.fetch.side_effect = offline
        with tools._warm_cache():
            self.assertTrue(downloading.wait(timeout=5))
        for args, kwargs in self.fetch.call_args_list:
            self.assertIn((args[0][0].removeprefix(tools.MIRRORS[0]), *args[1:]), files)
            self.assertGreater(kwargs['deadline'], 0)
        self.launch.assert_not_called()

    def test_cache_rejects_missing_damaged_and_out_of_scope_data_without_blocking_setup(self):
        file = self.root / 'manifest.json'
        with patch.object(tools, 'PACKAGES', file):
            self.assertEqual(tools._large_wheels(), [])
            for data in (b'{', b'[]', json.dumps({'windows-x64': {
                    'bad': ['../../oops.whl', 3145728, 'a'*64]}, 'ocr': {}}).encode()):
                file.write_bytes(data)
                with tools._warm_cache():
                    pass
        self.fetch.assert_not_called()

    def test_cached_file_still_requires_authenticode_and_timeout_never_launches_setup(self):
        data, package = self.fake_package()
        package.write_bytes(data)
        for error in (subprocess.CalledProcessError(1, 'verify'), subprocess.TimeoutExpired('verify', 60)):
            with patch.object(subprocess, 'run', side_effect=error) as verify, \
                    self.assertRaisesRegex(RuntimeError, '签名'):
                tools.ensure_git(self.progress)
            self.assertEqual(verify.call_args.args[0][-2:], ['--verify', str(package)])
            self.assertEqual(verify.call_args.kwargs['timeout'], 60)
        self.fetch.assert_not_called()
        self.launch.assert_not_called()
        self.assertEqual(self.kernel.CloseHandle.call_count, 2)

    def test_damaged_package_never_runs(self):
        data, package = self.fake_package()
        package.write_bytes(b'x'*len(data))
        source = package.with_suffix('')
        source.write_bytes(b'y'*len(data))
        self.fetch.side_effect = None
        self.fetch.return_value = source
        with patch.object(tools, '_check_signature') as check, self.assertRaisesRegex(RuntimeError, '签名'):
            tools.ensure_git(self.progress)
        check.assert_not_called()
        self.launch.assert_not_called()

    def test_retry_does_not_kill_or_duplicate_a_slow_installer(self):
        _, package = self.fake_package()
        self.version.return_value = b''
        child = Mock()
        child.wait.side_effect = subprocess.TimeoutExpired('setup', 600)
        self.launch.side_effect = None
        self.launch.return_value = child
        with self.assertRaisesRegex(RuntimeError, '仍在运行'):
            tools._run_setup(package, self.user_git)
        cmd = self.launch.call_args.args[0]
        self.assertEqual(cmd[0], str(package))
        self.assertIn('/CURRENTUSER', cmd)
        self.assertIn('/DIR=' + str(self.user_git), cmd)
        self.assertIn('/NOCLOSEAPPLICATIONS', cmd)
        child.kill.assert_not_called()
        child.terminate.assert_not_called()
        self.version.return_value = b'"' + package.name.encode('ascii') + b'","418"'
        with self.assertRaisesRegex(RuntimeError, '仍在运行'):
            tools._run_setup(package, self.user_git)
        self.launch.assert_called_once()

    def test_windows_trust_requires_success_and_the_verified_publisher(self):
        dll = Mock()
        state = []
        def verify(hwnd, policy, handle):
            data = handle._obj
            state.append(data.action)
            data.state = 1
            return 0
        dll.WinVerifyTrust.side_effect = verify
        dll.WTHelperProvDataFromStateData.return_value = 1
        dll.WTHelperGetProvSignerFromChain.return_value = 2
        dll.WTHelperGetProvCertFromChain.return_value.contents.cert = 3
        def identity(cert, kind, flags, oid, name, size):
            self.assertEqual((cert, kind, oid), (3, 3, b'2.5.4.3'))
            name.value = publisher
            return len(publisher) + 1
        dll.CertGetNameStringW.side_effect = identity
        with patch.object(c, 'WinDLL', create=True, return_value=dll):
            for publisher in (tools.PUBLISHER, 'Other publisher'):
                self.assertEqual(tools._trusted_publisher('setup.exe'), publisher == tools.PUBLISHER)
            self.assertEqual(state, [1, 2, 1, 2])
            dll.WinVerifyTrust.side_effect = [1, 0]
            self.assertFalse(tools._trusted_publisher('setup.exe'))

"""First-install retries must never become retries of user-data or trust decisions."""
import hashlib
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import source_download as downloads, source_routes as routes
from scripts.windows import source_first as wizard


class RetryTests(unittest.TestCase):
    def test_interrupted_reads_then_success(self):
        errors = [subprocess.TimeoutExpired('git', 20),
                  subprocess.CalledProcessError(128, 'git', stderr=b'fatal: early EOF'),
                  subprocess.CalledProcessError(128, 'git', stderr=b'HTTP/2 stream reset')]
        with patch.object(routes, 'git_bytes', side_effect=[*errors, b'valid']) as run, \
                patch.object(routes.time, 'sleep') as wait:
            progress = Mock()
            self.assertEqual(routes.install_git('git', '.', 'fetch', progress=progress), b'valid')
            self.assertEqual(run.call_count, 4)
            self.assertEqual(progress.call_count, 3)
            self.assertEqual([x.args[0] for x in wait.call_args_list], [2, 5, 10])
            self.assertTrue(all(c.kwargs['timeout'] == 20 for c in run.call_args_list))

    def test_offline_is_bounded_and_permanent_errors_stop(self):
        with patch.object(routes.time, 'sleep'):
            read = Mock(side_effect=subprocess.TimeoutExpired('git', 20))
            with self.assertRaises(routes.Unavailable):
                routes.install_transfer(read)
            self.assertEqual(read.call_count, 4)
            for msg in (b'certificate failed', b'HTTP error: 403', b'no space left',
                        b'fatal: bad object', b'bad ref', b'corrupt pack: early EOF'):
                read = Mock(side_effect=subprocess.CalledProcessError(128, 'git', stderr=msg))
                with self.assertRaises(subprocess.CalledProcessError):
                    routes.install_transfer(read)
                read.assert_called_once()

    def test_invalid_signature_and_moving_ref_never_install(self):
        with tempfile.TemporaryDirectory() as td, \
                patch.object(routes, 'install_git', return_value=b'a'*40+b'\trefs/heads/stella-stable\n') as read, \
                patch.object(routes, 'read_document', return_value=b'corrupt'), \
                patch.object(routes, 'verifier', return_value='openssl'):
            root = Path(td)/'new'
            with self.assertRaises(ValueError):
                routes.bootstrap(root, 'git')
            read.assert_called_once()
            with patch.object(routes, 'signed_target', return_value={'revision': 'b'*40}):
                with self.assertRaises(routes.Unavailable):
                    routes.bootstrap(root, 'git')
            self.assertFalse(root.exists())

    def test_windows_retry_only_before_provisioning(self):
        with patch.object(wizard, '_channel_ready', side_effect=[TimeoutError(), True]) as check, \
                patch.object(wizard.time, 'sleep') as wait:
            self.assertTrue(wizard.channel_ready())
            self.assertEqual(check.call_count, 2)
            wait.assert_called_once_with(2)
            check.side_effect = ssl.SSLCertVerificationError()
            with self.assertRaises(ssl.SSLCertVerificationError):
                wizard.channel_ready()
            wait.assert_called_once()

    def test_partial_file_survives_several_interruptions(self):
        seen = []
        def attempt(url, partial, *args, **kwargs):
            previous = partial.read_bytes() if partial.exists() else b''
            seen.append(len(previous))
            partial.write_bytes(previous+b'x')
            if len(previous) < 3:
                raise ConnectionResetError()
        with tempfile.TemporaryDirectory() as td, patch.object(downloads,'transfer',attempt), \
                patch.object(downloads.time, 'sleep') as pause:
            dst = downloads.download(['https://mirrors.huaweicloud.com/test'], 4,
                                     hashlib.sha256(b'xxxx').hexdigest(), Path(td))
            self.assertEqual(dst.read_bytes(), b'xxxx')
            self.assertEqual(seen, [0, 1, 2, 3])
            self.assertEqual(pause.call_count, 3)

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac first-install window')
    def test_progress_does_not_contaminate_verified_revision(self):
        from scripts.macos import source_welcome as welcome
        command = [sys.executable, '-I', '-c',
                   "import sys;print('2 秒后自动重试', file=sys.stderr);print('b'*40)", '--bootstrap']
        answer, _ = welcome.run_stage(command, welcome.environment(), '检查版本', 5)
        self.assertEqual(answer, b'b'*40)

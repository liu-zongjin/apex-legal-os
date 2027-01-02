"""Exercise the Mac trial-launch protocol without opening an app or a browser."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

from scripts.macos import source_check

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/macos/source-verify.py'
spec = importlib.util.spec_from_file_location('source_verify', SCRIPT)
verify = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, source_check=source_check):
    spec.loader.exec_module(verify)


@unittest.skipUnless(hasattr(os, 'O_NOFOLLOW'), 'POSIX file markers')
class WebViewConfirmationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.token = str(uuid.uuid4())
        self.ready = self.folder / ('webview-ready-' + self.token)
        self.done = self.folder / ('verify-complete-' + self.token)
        self.child = Mock()
        self.child.poll.return_value = None
        self.child.wait.return_value = 0

    def confirm(self, **kwargs):
        verify.confirm_background_webview(self.folder, self.token, self.child, started_ns=1_000_000_000, **kwargs)

    def test_waits_for_complete_token_before_requesting_exit(self):
        parts = iter(['', self.token[:8], self.token])
        def publish(_):
            self.assertFalse(self.done.exists())
            self.ready.write_text(next(parts))
        def exit_after_confirmation(timeout):
            self.assertTrue(self.done.is_file())
            self.assertGreater(timeout, 0)
            return 0
        self.child.wait.side_effect = exit_after_confirmation
        with patch.object(verify.time, 'sleep', side_effect=publish):
            self.confirm()
        self.child.wait.assert_called_once()

    def test_previous_token_cannot_complete_this_launch_and_timeout_is_bounded(self):
        old = str(uuid.uuid4())
        (self.folder / ('webview-ready-' + old)).write_text(old)
        with patch.object(verify.time, 'monotonic', side_effect=[1, 1, 1.05]), \
                patch.object(verify.time, 'sleep') as sleep, self.assertRaisesRegex(RuntimeError, '超时'):
            self.confirm(timeout=.05)
        self.assertAlmostEqual(sleep.call_args.args[0], .05)
        self.assertFalse(self.done.exists())
        self.child.wait.assert_not_called()

    def test_exit_before_or_during_confirmation_never_acknowledged(self):
        self.ready.write_text(self.token)
        for sequence in ([0], [-9], [None, 1]):
            self.child.poll.side_effect = sequence
            with self.subTest(sequence=sequence), self.assertRaisesRegex(RuntimeError, '提前退出'):
                self.confirm()
            self.assertFalse(self.done.exists())

    def test_wrong_or_stale_marker_cannot_pass(self):
        for content in (str(uuid.uuid4()), self.token + '\n', self.token):
            self.ready.write_text(content)
            if content == self.token:
                os.utime(self.ready, ns=(0, 0))
            with self.subTest(content=content), self.assertRaisesRegex(RuntimeError, '不一致|过期'):
                self.confirm()
            self.assertFalse(self.done.exists())

    def test_rejects_link_and_fifo_without_waiting_for_a_writer(self):
        target = self.folder / 'other'
        target.write_text(self.token)
        self.ready.symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, '无法核验'):
            self.confirm()
        self.ready.unlink()
        os.mkfifo(self.ready)
        with self.assertRaisesRegex(RuntimeError, '无效'):
            self.confirm()
        self.assertFalse(self.done.exists())

    def test_never_reuses_or_overwrites_an_existing_confirmation(self):
        self.ready.write_text(self.token)
        target = self.folder / 'missing'
        self.done.symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, '已存在'):
            self.confirm()
        self.assertFalse(target.exists())
        self.done.unlink()
        self.done.write_text('old')
        with self.assertRaisesRegex(RuntimeError, '已存在'):
            self.confirm()
        self.assertEqual(self.done.read_text(), 'old')

    def test_failure_or_hang_after_acknowledgement_is_not_success(self):
        self.ready.write_text(self.token)
        self.child.wait.return_value = 3
        with self.assertRaisesRegex(RuntimeError, '未正常退出'):
            self.confirm()
        self.done.unlink()
        self.child.wait.side_effect = subprocess.TimeoutExpired('test-client', 1)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.confirm()

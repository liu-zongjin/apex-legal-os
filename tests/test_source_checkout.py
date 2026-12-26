from pathlib import Path
import os
import itertools
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, call, patch

from scripts import source_checkout


def git(*args):
    return subprocess.check_output(['git', *map(str, args)], stderr=subprocess.STDOUT, text=True).strip()


class SourceCheckoutTests(unittest.TestCase):
    def test_shallow_install_can_skip_more_than_one_history_fetch(self):
        with tempfile.TemporaryDirectory(prefix='stella-skip-') as tmp:
            base = Path(tmp).resolve()
            remote, root, versions = (base / name for name in ('remote.git', 'current', 'versions'))
            git('init', '--bare', remote)
            # Simulate promotions without installing any of the intervening versions.
            commits = []
            for n in range(71):
                commits.append(f'commit refs/heads/stella-stable\nmark :{n + 1}\n'
                               f'committer Test <test@example.invalid> {1700000000+n} +0000\n'
                               f'data 1\nx\n' + (f'from :{n}\n' if n else '') +
                               f'M 100644 inline source.txt\ndata {len(str(n))}\n{n}\n\n')
            subprocess.run(['git', '-C', remote, 'fast-import', '--quiet'],
                           input=''.join(commits).encode(), check=True)
            stable = 'refs/heads/stella-stable'
            current = git('--git-dir', remote, 'rev-parse', stable + '~70')
            expected = git('--git-dir', remote, 'rev-parse', stable)
            git('--git-dir', remote, 'update-ref', 'refs/heads/initial', current)
            git('clone', '--depth=1', '--branch', 'initial', remote.as_uri(), root)
            versions.mkdir()
            self.assertTrue((root / '.git/shallow').is_file())
            candidate = source_checkout.prepare(versions, root, current, expected,
                                                official=remote.as_uri(), independent=os.name == 'nt')
            self.assertEqual(git('-C', candidate, 'rev-parse', 'HEAD'), expected)
            self.assertEqual((candidate / 'source.txt').read_text(), '70')
            self.assertEqual((root / 'source.txt').read_text(), '0')

    def test_independent_checkout_from_a_shallow_remote_cache(self):
        with tempfile.TemporaryDirectory(prefix='stella-shallow-') as tmp:
            base = Path(tmp)
            author, root, remote, fixture, versions = (base / name for name in
                                                        ('author', 'current', 'remote.git', 'fixture', 'versions'))
            git('init', author)
            (author / 'source.txt').write_text('fixture', encoding='utf-8')
            git('-C', author, 'add', 'source.txt')
            git('-C', author, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-m', 'first')
            git('-C', author, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty', '-m', 'current')
            current = git('-C', author, 'rev-parse', 'HEAD')
            git('clone', '--depth=1', author.resolve().as_uri(), root)
            self.assertTrue((root / '.git/shallow').is_file())
            git('clone', '--bare', root, remote)
            self.assertTrue((remote / 'shallow').is_file())
            git('clone', remote, fixture)
            git('-C', fixture, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty', '-m', 'next')
            expected = git('-C', fixture, 'rev-parse', 'HEAD')
            git('-C', fixture, 'push', remote, 'HEAD:refs/heads/stella-stable')
            versions.mkdir()
            progress = base / 'progress.log'
            with patch.dict(os.environ, {'STELLA_SOURCE_PROGRESS_FILE': str(progress)}):
                candidate = source_checkout.prepare(versions, root, current, expected, official=str(remote), independent=True)
            self.assertEqual(git('-C', candidate, 'rev-parse', 'HEAD'), expected)
            self.assertIn('源码获取完成', progress.read_text(encoding='utf-8'))
            lock = versions / 'source-cache.git' / 'shallow.lock'
            lock.write_text('possibly active', encoding='ascii')
            with patch.dict(os.environ, {'STELLA_SOURCE_PROGRESS_FILE': str(progress)}):
                replacement = source_checkout.prepare(versions, root, current, expected, official=str(remote), independent=True)
            self.assertEqual(git('-C', replacement, 'rev-parse', 'HEAD'), expected)
            self.assertTrue(lock.exists())
            self.assertEqual(list(versions.glob('source-cache-recovery-*.git')), [])
            self.assertIn('发现源码缓存锁', progress.read_text(encoding='utf-8'))

    def test_transient_fetch_failure_retries_and_reports_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            counter, script = base / 'counter', base / 'fake_git.py'
            script.write_text("import os, pathlib, sys\np=pathlib.Path(os.environ['TEST_STELLA_FETCH_COUNTER'])\n"
                              "n=int(p.read_text())+1 if p.exists() else 1\np.write_text(str(n))\n"
                              "sys.stderr.write('fatal: early EOF\\n' if n < 3 else 'done\\n')\nsys.exit(1 if n < 3 else 0)\n")
            popen = subprocess.Popen
            def fake_popen(_command, **kwargs):
                kwargs['env']['TEST_STELLA_FETCH_COUNTER'] = str(counter)
                return popen([sys.executable, str(script)], **kwargs)
            messages = []
            with patch('scripts.source_checkout.subprocess.Popen', side_effect=fake_popen), patch('scripts.source_checkout.time.sleep'):
                source_checkout.network_fetch('fetch', 'https://example.invalid/repo', executable='git', progress=messages.append)
            self.assertEqual(counter.read_text(), '3')
            self.assertEqual(sum('将重试' in message for message in messages), 2)
            self.assertIn('源码获取完成', messages[-1])

    def test_macos_fetch_retries_http2_failure_with_per_command_http1(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            counter, script = base / 'counter', base / 'fake_git.py'
            script.write_text("import os, pathlib, sys\np=pathlib.Path(os.environ['TEST_STELLA_FETCH_COUNTER'])\n"
                              "n=int(p.read_text())+1 if p.exists() else 1\np.write_text(str(n))\n"
                              "sys.stderr.write('curl 92 HTTP/2 stream error\\n' if n == 1 else 'done\\n')\n"
                              "sys.exit(1 if n == 1 else 0)\n")
            popen = subprocess.Popen
            commands = []
            def fake_popen(command, **kwargs):
                commands.append(command)
                kwargs['env']['TEST_STELLA_FETCH_COUNTER'] = str(counter)
                return popen([sys.executable, str(script)], **kwargs)
            messages = []
            with patch('scripts.source_checkout.subprocess.Popen', side_effect=fake_popen), \
                 patch('scripts.source_checkout.time.sleep'):
                source_checkout.network_fetch('fetch', 'https://example.invalid/repo', executable='git',
                                              progress=messages.append, http1_fallback=True)
            self.assertEqual(len(commands), 2)
            self.assertNotIn('http.version=HTTP/1.1', commands[0])
            self.assertIn('http.version=HTTP/1.1', commands[1])
            self.assertTrue(any('将重试' in message for message in messages))

    @unittest.skipIf(os.name == 'nt', 'requires POSIX process groups')
    def test_timed_out_fetch_stops_its_child_process(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            marker, script = base / 'child-state', base / 'fake_git.py'
            child = ("import pathlib,signal,sys,time\n"
                     "p=pathlib.Path(sys.argv[1])\n"
                     "def stop(*args):\n time.sleep(.2); p.write_text('stopped'); sys.exit(0)\n"
                     "signal.signal(signal.SIGTERM, stop)\np.write_text('started')\n"
                     "time.sleep(60)\n")
            script.write_text("import subprocess,sys,time\n"
                              "subprocess.Popen([sys.executable,'-c'," + repr(child) + ",sys.argv[1]])\n"
                              "time.sleep(60)\n")
            popen = subprocess.Popen
            def fake_popen(_command, **kwargs):
                return popen([sys.executable, str(script), str(marker)], **kwargs)
            with patch('scripts.source_checkout.subprocess.Popen', side_effect=fake_popen):
                with self.assertRaisesRegex(source_checkout.CheckoutError, '达到等待上限'):
                    source_checkout.network_fetch('fetch', executable='git', timeout=2, attempts=1)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and (not marker.exists() or marker.read_text() != 'stopped'):
                time.sleep(.05)
            self.assertEqual(marker.read_text(), 'stopped')

    @unittest.skipIf(os.name == 'nt', 'requires POSIX process groups')
    def test_timeout_still_kills_a_helper_that_ignores_termination(self):
        process = Mock(pid=12345)
        process.poll.return_value = 0
        with patch.object(source_checkout.os, 'killpg') as signals, \
             patch.object(source_checkout.time, 'monotonic', side_effect=[0, 1, 5]), \
             patch.object(source_checkout.time, 'sleep'):
            source_checkout._stop_fetch_group(process)
        self.assertEqual(signals.call_args_list, [call(process.pid, signal.SIGTERM),
                                                  call(process.pid, 0), call(process.pid, signal.SIGKILL)])

    @unittest.skipIf(os.name == 'nt', 'requires POSIX process groups')
    def test_macos_group_disappearing_after_git_exits_preserves_timeout(self):
        process = Mock(pid=12345)
        process.poll.return_value = 0
        with patch.object(source_checkout.sys, 'platform', 'darwin'), \
             patch.object(source_checkout.os, 'killpg', side_effect=[None, PermissionError(), PermissionError()]):
            source_checkout._stop_fetch_group(process)
            process.poll.return_value = None
            with self.assertRaises(PermissionError):
                source_checkout._stop_fetch_group(process)

    def test_slow_fetch_reports_real_git_progress_before_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / 'slow_git.py'
            script.write_text("import sys,time\nsys.stderr.write('Receiving objects: 50% (1/2), 1.5 MiB | 30 KiB/s\\r')\n"
                              "sys.stderr.flush()\ntime.sleep(1.5)\n")
            popen = subprocess.Popen
            def fake_popen(_command, **kwargs):
                return popen([sys.executable, str(script)], **kwargs)
            messages = []
            clock = itertools.count(0, 31)
            with patch('scripts.source_checkout.subprocess.Popen', side_effect=fake_popen), \
                 patch('scripts.source_checkout.time.monotonic', side_effect=lambda: next(clock)):
                source_checkout.network_fetch('fetch', 'https://example.invalid/repo', executable='git', progress=messages.append)
            self.assertTrue(any('1.5 MiB' in message and '30 KiB/s' in message for message in messages))

    def test_explicit_main_and_stable_mismatch_and_independent_clone(self):
        with tempfile.TemporaryDirectory(prefix='stella-checkout-') as tmp:
            base = Path(tmp)
            root, remote, versions = base / 'current', base / 'remote.git', base / 'versions'
            git('init', root)
            (root / 'source.txt').write_text('first', encoding='utf-8')
            git('-C', root, 'add', 'source.txt')
            git('-C', root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-m', 'first')
            first = git('-C', root, 'rev-parse', 'HEAD')
            git('clone', '--bare', root, remote)
            git('--git-dir', remote, 'update-ref', 'refs/heads/stella-stable', first)
            git('-C', root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty', '-m', 'second')
            second = git('-C', root, 'rev-parse', 'HEAD')
            git('-C', root, 'push', remote, 'HEAD:refs/heads/main')
            git('-C', root, 'checkout', '--detach', first)
            versions.mkdir()
            with self.assertRaisesRegex(source_checkout.CheckoutError, 'stable.*main'):
                source_checkout.prepare(versions, root, first, second, official=str(remote), independent=True)
            self.assertFalse((versions / 'source-cache.git').exists())
            candidate = source_checkout.prepare(versions, root, first, second, official=str(remote),
                                                channel='main', independent=True)
            self.assertTrue((candidate / '.git').is_dir())
            self.assertEqual(git('-C', candidate, 'rev-parse', 'HEAD'), second)
            # The candidate remains usable even after its cache is removed.
            source_checkout.remove_tree(versions / 'source-cache.git')
            self.assertEqual(git('-C', candidate, 'rev-parse', 'HEAD'), second)

    def test_git_error_includes_command_exit_code_and_stderr(self):
        result = subprocess.CompletedProcess([], 128, '', 'fatal: missing ref')
        with patch('scripts.source_checkout.subprocess.run', return_value=result):
            with self.assertRaises(source_checkout.CheckoutError) as caught:
                source_checkout.git('fetch', 'https://name:secret@example.invalid/repo', executable='git')
        message = str(caught.exception)
        self.assertIn('fetch', message)
        self.assertIn('128', message)
        self.assertIn('missing ref', message)
        self.assertNotIn('name:secret', message)


if __name__ == '__main__':
    unittest.main()

"""Exercise the authenticated-checkout handoff without touching the real desktop or network."""
import contextlib
import ctypes
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import source_pip_install, source_wheels
from scripts.windows import source_quick as quick, source_recovery


class PlatformTests(unittest.TestCase):
    def test_incompatible_python_is_not_reported_as_a_desktop_permission_failure(self):
        with patch.object(sys, 'platform', 'win32'), \
                patch.object(sys, 'getwindowsversion', create=True, return_value=Mock(build=26300)), \
                patch.object(quick.locks.sysconfig, 'get_platform', return_value='win-arm64'), \
                patch.object(quick, 'notify') as notice, patch.object(quick, 'install') as install:
            self.assertEqual(quick.main(), 1)
            self.assertIn('x64', notice.call_args.args[0])
            self.assertNotIn('桌面', notice.call_args.args[0])
            install.assert_not_called()


class QuickTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.tree = base / '工作台 & 本地'
        self.tree.mkdir()
        self.desktop = base / '桌面'
        self.desktop.mkdir()
        self.runtime = base / 'StellaSource'
        self.runtime.mkdir()
        self.venv = self.tree / '.venv'
        self.commands = []
        (self.tree / '.gitignore').write_text('.venv/\n')
        for args in (['init', '-q'], ['add', '.'], ['-c', 'user.name=fixture', '-c',
                     'user.email=test@example.invalid', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture']):
            subprocess.run(['git', *args], cwd=self.tree, check=True, timeout=10)
        self.revision = quick.checked_revision(self.tree)[1]
        settings = patch.dict(os.environ, SystemRoot=str(base), STELLA_QUICK_REVISION=self.revision,
                              STELLA_PREVIOUS_COMPONENTS='', STELLA_QUICK_DEFER_COMPONENTS='1')
        settings.start()
        self.addCleanup(settings.stop)

    def fake_command(self, python, *args, **options):
        self.commands.append(args)
        if args[:2] == ('-m', 'venv'):
            (self.venv / 'Scripts').mkdir()
            for name in ('Scripts/python.exe', 'Scripts/pythonw.exe', 'pyvenv.cfg'):
                (self.venv / name).touch()
        elif Path(args[0]).name == 'source_recovery.py':
            source_recovery.record(*args[1:])
        elif Path(args[0]).name == 'source_browser_shortcut.py':
            if args[1] == 'create':
                args[2].write_bytes(b'stop' if '--stop' in args else b'open')
            elif args[2].read_bytes() != (b'stop' if '--stop' in args else b'open'):
                raise quick.InstallError(options['error'])

    def install(self, command=None):
        with patch.object(quick, 'run', side_effect=command or self.fake_command), \
                contextlib.redirect_stdout(io.StringIO()) as log:
            quick.install(self.tree, self.desktop, self.runtime)
        return log.getvalue()

    def test_fresh_checkout_locked_install_recovery_queue_and_reuse(self):
        log = self.install()
        self.assertIn('已准备好', log)
        self.assertNotIn(str(self.tree), log)
        self.assertEqual((self.venv / quick.MARKER).read_bytes().strip(), b'fresh-lock-v1')
        self.assertEqual(source_recovery.read_record(self.tree)['revision'], self.revision)
        pip = next(c for c in self.commands if '--prepare-resume' in c)
        self.assertEqual(pip[1:-1], ('--prepare-resume', '--', '--require-hashes', '--only-binary=:all:',
                                     '--no-binary=jieba', '--no-compile', '-r'))
        self.assertEqual(pip[-1].name, 'windows-x64.txt')
        self.assertIn(('-m', 'pip', 'check'), self.commands)
        self.assertLess(self.commands.index(('-m', 'pip', 'check')),
                        self.commands.index(('-c', quick.STARTUP_IMPORTS)))
        self.assertIn('--queue', [c[-1] for c in self.commands])
        self.assertEqual([(f.name, f.read_bytes()) for f in self.desktop.iterdir()], [('Stella.lnk', b'open')])
        self.assertFalse(any('source_server' in str(c) or '.ps1' in str(c) for c in self.commands))
        self.commands.clear()
        self.install()
        self.assertFalse(any('venv' in c or 'create' in c for c in self.commands))
        self.assertIn('--repair', [c[-1] for c in self.commands])

    def test_profile_or_unattended_install_requires_component_check(self):
        for profile in (False, True):
            with self.subTest(profile=profile):
                if profile:
                    (self.runtime / 'legal_kb.db').write_bytes(b'fixture')
                def fail(python, *args, **kwargs):
                    if '--repair' in args:
                        raise quick.InstallError('components')
                    self.fake_command(python, *args, **kwargs)
                with patch.dict(os.environ, STELLA_QUICK_DEFER_COMPONENTS='1' if profile else '0'), \
                        self.assertRaisesRegex(quick.InstallError, 'components'):
                    self.install(fail)
                self.assertFalse(list(self.desktop.iterdir()))

    def test_failed_download_keeps_verified_environment_for_retry(self):
        def interrupt(python, *args, **kwargs):
            if '--prepare-resume' in args:
                raise quick.InstallError('network')
            self.fake_command(python, *args, **kwargs)
        with self.assertRaisesRegex(quick.InstallError, 'network'):
            self.install(interrupt)
        self.assertFalse(list(self.desktop.iterdir()))
        self.install()
        self.assertEqual(sum('venv' in c for c in self.commands), 1)

    def test_fresh_old_pip_routes_both_locks_through_verified_domestic_downloads(self):
        self.install()
        args = next(c for c in self.commands if '--prepare-resume' in c)
        batches = []

        @contextlib.contextmanager
        def offline(lock, requirements):
            self.assertIn('--require-hashes', requirements)
            self.assertTrue(list(source_wheels.plan(lock)))
            batches.append(lock.name)
            yield ['--no-index', *requirements]

        with patch.dict(os.environ, STELLA_DOWNLOAD_REGION='cn'), \
                patch.object(source_wheels, 'local_links', offline), \
                patch.object(subprocess, 'run', return_value=Mock(stdout='old pip')), \
                patch.object(source_pip_install, 'run_attempt', return_value=(0, False)) as pip:
            self.assertEqual(source_pip_install.main(list(map(str, args[1:]))), 0)
        self.assertEqual(batches, ['source-pip-bootstrap.txt', 'windows-x64.txt'])
        for invocation in pip.call_args_list:
            command, env = invocation.args
            self.assertIn('--no-index', command)
            self.assertEqual(env['STELLA_DOWNLOAD_REGION'], 'cn')

    def test_cache_only_startup_imports_in_isolated_interpreter_before_publishing(self):
        with patch.object(subprocess, 'run', return_value=Mock(returncode=0)) as child:
            quick.run(sys.executable, '-c', quick.STARTUP_IMPORTS, cache_imports=True, error='imports')
            self.assertEqual(child.call_args.args[0], [sys.executable, '-I', '-X', 'utf8',
                                                       '-c', quick.STARTUP_IMPORTS])
            quick.run(sys.executable, '-m', 'pip', 'check', error='packages')
            self.assertIn('-B', child.call_args.args[0])
        def fail_import(python, *args, **options):
            if args == ('-c', quick.STARTUP_IMPORTS):
                self.assertTrue(options['cache_imports'])
                raise quick.InstallError('imports')
            self.fake_command(python, *args, **options)
        with self.assertRaisesRegex(quick.InstallError, 'imports'):
            self.install(fail_import)
        self.assertFalse(list(self.desktop.iterdir()))

    def test_worker_job_owns_only_its_descendants_and_fails_closed(self):
        kernel = Mock()
        kernel.CreateJobObjectW.return_value = 123
        kernel.GetCurrentProcess.return_value = 456
        with patch.object(ctypes, 'WinDLL', create=True, return_value=kernel):
            quick.own_install_processes()
            job, kind, limits, size = kernel.SetInformationJobObject.call_args.args
            self.assertEqual((job, kind, size), (123, 9, 144))
            self.assertEqual(ctypes.c_uint32.from_buffer_copy(ctypes.string_at(limits, size), 16).value, 0x2000)
            kernel.AssignProcessToJobObject.assert_called_once_with(123, 456)
            kernel.CloseHandle.assert_not_called()
            kernel.AssignProcessToJobObject.return_value = 0
            with self.assertRaises(quick.InstallError):
                quick.own_install_processes()
            kernel.CloseHandle.assert_called_once_with(123)

    def test_existing_unmanaged_or_linked_environment_is_not_run(self):
        self.venv.mkdir()
        marker = self.venv / quick.MARKER
        marker.write_bytes(b'unowned')
        with self.assertRaises(quick.InstallError):
            self.install()
        self.assertEqual(marker.read_bytes(), b'unowned')
        if os.name != 'nt':
            marker.unlink()
            outside = self.runtime / 'other'
            outside.write_bytes(b'fresh-lock-v1')
            marker.symlink_to(outside)
            with self.assertRaises(quick.InstallError):
                self.install()
        self.assertFalse(self.commands)

    def test_wrong_revision_or_checkout_modified_before_switch_preserves_desktop(self):
        with patch.dict(os.environ, STELLA_QUICK_REVISION='0' * 40), self.assertRaises(quick.InstallError):
            self.install()
        with patch.dict(os.environ), self.assertRaises(quick.InstallError):
            os.environ.pop('STELLA_QUICK_REVISION')
            self.install()
        self.assertFalse(self.venv.exists())
        def change(python, *args, **kwargs):
            self.fake_command(python, *args, **kwargs)
            if '--queue' in args:
                (self.tree / 'changed').touch()
        with self.assertRaises(quick.CheckoutError):
            self.install(change)
        self.assertFalse(list(self.desktop.iterdir()))

    def test_conflicting_link_and_competing_entry_are_preserved(self):
        old = self.desktop / 'Stella.lnk'
        old.write_bytes(b'other')
        with self.assertRaises(quick.InstallError):
            self.install()
        self.assertEqual(old.read_bytes(), b'other')
        old.unlink()
        def race(staged, target):
            target.write_bytes(b'mine')
            raise FileExistsError
        with patch.object(Path, 'rename', race), self.assertRaises(quick.InstallError):
            self.install()
        self.assertEqual(old.read_bytes(), b'mine')

    def test_real_child_output_is_filtered_and_errors_do_not_include_paths(self):
        script = self.tree / 'mock.py'
        script.write_text("import os,sys\nassert 'PIP_REQUIREMENT' not in os.environ\n"
                          "assert sys.flags.isolated and os.environ['STELLA_DOWNLOAD_REGION']=='cn'\n"
                          "print('private')\nprint('下载未完成 private')\n"
                          "print('依赖取件和校验完成 private')\nsys.exit(1)\n", encoding='utf-8')
        with patch.object(quick, 'ROOT', self.tree), patch.dict(os.environ, PIP_REQUIREMENT='private'), \
                contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaisesRegex(quick.InstallError, '网络'):
            quick.run(sys.executable, script, downloads=True, error='网络')
        self.assertIn('下载未完成', out.getvalue())
        self.assertIn('依赖取件和校验完成', out.getvalue())
        self.assertNotIn('private', out.getvalue())

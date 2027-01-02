import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import python_dependency_locks as locks, source_constraints


class SourceInterpreterTests(unittest.TestCase):
    def test_windows_uses_python_wheel_abi_even_on_an_arm_host(self):
        with patch.object(sys, 'platform', 'win32'):
            for machine in ('ARM64', 'AMD64'):
                with self.subTest(machine=machine), patch.object(locks.platform, 'machine', return_value=machine), \
                        patch.object(locks.sysconfig, 'get_platform', return_value='win-amd64'):
                    self.assertEqual(locks.current_target(), 'windows-x64')
                    self.assertEqual(locks.verify_lock(locks.current_target()).name, 'windows-x64.txt')
            for abi in ('win-arm64', 'win32', 'win-unknown'):
                with self.subTest(abi=abi), patch.object(locks.sysconfig, 'get_platform', return_value=abi), \
                        self.assertRaisesRegex(ValueError, 'x64'):
                    locks.current_target()

    def test_windows_abi_selection_does_not_change_mac_targets(self):
        for machine, target in (('arm64', 'macos-arm64'), ('x86_64', 'macos-x64')):
            with self.subTest(machine=machine), patch.object(sys, 'platform', 'darwin'), \
                    patch.object(locks.platform, 'machine', return_value=machine), \
                    patch.object(locks.sysconfig, 'get_platform', side_effect=AssertionError):
                self.assertEqual(locks.current_target(), target)

    def test_installer_and_service_use_the_release_python(self):
        import tomllib

        locks.check_python()
        version = (locks.ROOT / '.python-version').read_text().strip()
        metadata = tomllib.loads((locks.ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
        self.assertEqual(locks.PYTHON_VERSION, tuple(map(int, version.split('.'))))
        self.assertEqual(metadata['project']['requires-python'], f'=={version}.*')
        for version in [(3, 8), (3, 11), (3, 13)]:
            with self.subTest(version=version), patch.object(sys, 'version_info', version):
                with self.assertRaisesRegex(ValueError, '3.12'):
                    locks.check_python()
        with patch.object(sys, 'maxsize', 2**31 - 1), self.assertRaisesRegex(ValueError, '64 位'):
            locks.check_python()

    def test_optimized_interpreter_requires_own_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / '候选 版本'
            helper = root / 'scripts/python_dependency_locks.py'
            helper.parent.mkdir(parents=True)
            shutil.copyfile(locks.__file__, helper)
            subprocess.run([sys.executable, '-I', '-B', '-m', 'venv', '--without-pip', root / '.venv'], check=True)
            python = root / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
            env = dict(os.environ, PYTHONOPTIMIZE='1', VIRTUAL_ENV=str(root / '.venv'))
            for executable, mode, success in [(sys.executable, '--check-python', True),
                                              (sys.executable, '--check-venv', False),
                                              (python, '--check-venv', True)]:
                with self.subTest(executable=executable, mode=mode):
                    result = subprocess.run([executable, '-I', '-B', '-O', '-X', 'utf8', helper, mode],
                                            env=env, text=True, encoding='utf-8', capture_output=True)
                    self.assertEqual(result.returncode == 0, success, result.stderr)
                    if success:
                        self.assertEqual(Path(result.stdout.strip()), Path(executable))

    def test_wrong_environment_stops_before_profile_creation(self):
        entries = [('windows/source_server.py', []), ('windows/source_worker.py', ['launch'])]
        if os.name == 'posix':
            entries.append(('macos/source_server.py', ['--ready-token', '0' * 32]))
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / 'StellaSource'
            env = dict(os.environ, LOCALAPPDATA=directory, HOME=directory)
            for entry, args in entries:
                with self.subTest(entry=entry):
                    worker = entry.endswith('source_worker.py')
                    cmd = [sys.executable, '-I', '-B', '-O', '-S', '-X', 'utf8', locks.ROOT / 'scripts' / entry]
                    if not worker:
                        cmd.extend(['--runtime', profile])
                    result = subprocess.run([*cmd, *args], capture_output=True, env=env, text=True,
                                            encoding='utf-8', timeout=15)
                    if worker:
                        event = json.loads(result.stdout)
                        self.assertEqual(event['event'], 'error')
                        self.assertIn('虚拟环境', event['message'])
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('虚拟环境', result.stderr)
                    self.assertFalse(profile.exists())


class SourceDependencyLockTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name)
        self.current, self.candidate = base / 'current', base / 'candidate'
        self.current.mkdir()
        self.candidate.mkdir()
        self.output = base / 'versions.txt'
        self.python = self.current / '.venv/bin/python'
        self.python.parent.mkdir(parents=True)
        (self.current / '.venv/.stella-source-managed').write_text('managed')
        for path in source_constraints.DESCRIPTORS['macos']:
            for root in (self.current, self.candidate):
                file = root / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text('same requirements\n')

    def test_unchanged_requirements_reinstall_all_exact_existing_versions(self):
        result = subprocess.CompletedProcess([], 0, 'pip==25.0\nPyMuPDF==1.24.11\nextra-package==2.0.0\n', '')
        with patch('subprocess.run', return_value=result) as command:
            self.assertTrue(source_constraints.create(self.current, self.candidate, self.python, 'macos', self.output))
        self.assertEqual(self.output.read_text(), result.stdout)
        self.assertEqual(command.call_args.args[0], [str(self.python), '-m', 'pip', 'freeze', '--all'])
        if os.name != 'nt':
            self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)

    def test_changed_requirements_do_not_silently_upgrade_existing_dependencies(self):
        (self.candidate / 'requirements-private.txt').write_text('new requirement\n')
        result = subprocess.CompletedProcess([], 0, 'pip==25.0\nPyMuPDF==1.24.11\n', '')
        with patch('subprocess.run', return_value=result):
            self.assertTrue(source_constraints.create(self.current, self.candidate, self.python, 'macos', self.output))
        self.assertEqual(self.output.read_text(), result.stdout)

    def test_unmanaged_or_direct_url_packages_fail_closed(self):
        (self.current / '.venv/.stella-source-managed').unlink()
        with self.assertRaisesRegex(source_constraints.ConstraintError, '来源不明'):
            source_constraints.create(self.current, self.candidate, self.python, 'macos', self.output)
        (self.current / '.venv/.stella-source-managed').touch()
        result = subprocess.CompletedProcess([], 0, 'package @ file:///private/path\n', '')
        with patch('subprocess.run', return_value=result):
            with self.assertRaisesRegex(source_constraints.ConstraintError, '非常规依赖'):
                source_constraints.create(self.current, self.candidate, self.python, 'macos', self.output)
        self.assertFalse(self.output.exists())

    def test_missing_candidate_dependency_manifest_fails_closed(self):
        (self.candidate / 'scripts/macos/requirements-source.txt').unlink()
        with patch('subprocess.run') as command:
            with self.assertRaisesRegex(source_constraints.ConstraintError, '清单不完整'):
                source_constraints.create(self.current, self.candidate, self.python, 'macos', self.output)
        command.assert_not_called()

    def test_legacy_windows_transition_can_create_a_new_managed_environment(self):
        for path in source_constraints.DESCRIPTORS['windows']:
            for root in (self.current, self.candidate):
                file = root / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text('same requirements\n')
        (self.current / '.venv/.stella-source-managed').unlink()
        with patch('subprocess.run') as command:
            self.assertFalse(source_constraints.create(self.current, self.candidate, self.python, 'windows', self.output))
        command.assert_not_called()
        (self.current / 'scripts/source_constraints.py').write_text('# managed updater')
        with self.assertRaisesRegex(source_constraints.ConstraintError, '来源不明'):
            source_constraints.create(self.current, self.candidate, self.python, 'windows', self.output)


class SourceDependencyInstallationTests(unittest.TestCase):
    def test_local_install_reuses_versions_and_conflicts_fail_without_touching_old_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            old, new, wheelhouse = base / 'old', base / 'new', base / 'wheels'
            old.mkdir(); new.mkdir(); wheelhouse.mkdir()
            for version in ('1.0', '2.0'):
                dist = 'stella_fixture-' + version + '.dist-info'
                with zipfile.ZipFile(wheelhouse / ('stella_fixture-' + version + '-py3-none-any.whl'), 'w') as wheel:
                    wheel.writestr('stella_fixture/__init__.py', '__version__ = "' + version + '"\n')
                    wheel.writestr(dist + '/METADATA', 'Metadata-Version: 2.1\nName: stella-fixture\nVersion: ' + version + '\n')
                    wheel.writestr(dist + '/WHEEL', 'Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
                    wheel.writestr(dist + '/RECORD', '')
            for root in (old, new):
                (root / 'scripts/macos').mkdir(parents=True)
                (root / 'requirements-private.txt').write_text('stella-fixture>=1\n')
                (root / 'scripts/macos/requirements-source.txt').write_text('-r ../../requirements-private.txt\n')
                subprocess.run([sys.executable, '-m', 'venv', str(root / '.venv')], check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            def python(root):
                return root / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
            def pip(root, *args):
                env = dict(os.environ, PIP_DISABLE_PIP_VERSION_CHECK='1', PIP_NO_INDEX='1')
                for key in ('PYTHONHOME', 'PYTHONPATH', '__PYVENV_LAUNCHER__', 'VIRTUAL_ENV'):
                    env.pop(key, None)
                return subprocess.run([str(python(root)), '-m', 'pip', *map(str, args)], env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            (old / '.venv/.stella-source-managed').touch()
            result = pip(old, 'install', '--find-links', wheelhouse, 'stella-fixture==1.0')
            self.assertEqual(result.returncode, 0, result.stdout)
            lock = base / 'lock.txt'
            self.assertTrue(source_constraints.create(old, new, python(old), 'macos', lock))
            result = pip(new, 'install', '--find-links', wheelhouse, '-r', new / 'requirements-private.txt', '-r', lock)
            self.assertEqual(result.returncode, 0, result.stdout)
            version = subprocess.check_output([str(python(new)), '-c', 'import stella_fixture;print(stella_fixture.__version__)'], text=True).strip()
            self.assertEqual(version, '1.0')
            (new / 'requirements-private.txt').write_text('stella-fixture==2.0\n')
            result = pip(new, 'install', '--find-links', wheelhouse, '-r', new / 'requirements-private.txt', '-r', lock)
            self.assertNotEqual(result.returncode, 0)
            version = subprocess.check_output([str(python(old)), '-c', 'import stella_fixture;print(stella_fixture.__version__)'], text=True).strip()
            self.assertEqual(version, '1.0')


if __name__ == '__main__':
    unittest.main()

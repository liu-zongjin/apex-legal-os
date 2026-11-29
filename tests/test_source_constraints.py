import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import source_constraints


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

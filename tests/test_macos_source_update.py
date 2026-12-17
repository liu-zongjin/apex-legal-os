import importlib.util
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INSPECT = ROOT / 'scripts/macos/source-update-inspect.py'


class UpdateInspectTests(unittest.TestCase):
    def test_real_app_identity_status_and_patch_export(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            repo, app, output = folder / 'repo', folder / 'Custom.app', folder / 'private-export'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            (repo / 'tracked.txt').write_text('old\n')
            subprocess.run(['git', '-C', str(repo), 'add', 'tracked.txt'], check=True)
            subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                            'user.email=test@example.invalid', 'commit', '-qm', 'fixture'], check=True)
            (repo / 'tracked.txt').write_text('staged\n')
            subprocess.run(['git', '-C', str(repo), 'add', 'tracked.txt'], check=True)
            (repo / 'tracked.txt').write_text('new\n')
            (repo / 'untracked.txt').write_text('private\n')
            (app / 'Contents').mkdir(parents=True)
            (app / 'Contents/Info.plist').write_bytes(plistlib.dumps({
                'CFBundleIdentifier': 'com.stella.source.native', 'StellaSourceRoot': str(repo)}))
            result = subprocess.run([sys.executable, str(INSPECT), '--app', str(app), '--patch-dir', str(output)],
                                    text=True, capture_output=True, check=True)
            self.assertIn(str(repo), result.stdout)
            self.assertIn('untracked.txt', result.stdout)
            self.assertIn('+new', (output / 'tracked-changes.patch').read_text())
            self.assertIn('+staged', (output / 'staged.patch').read_text())
            self.assertIn('-staged', (output / 'unstaged.patch').read_text())
            self.assertNotIn('private', (output / 'tracked-changes.patch').read_text())
            self.assertIn('untracked.txt', (output / 'status.txt').read_text())
            if os.name != 'nt':
                self.assertEqual((output / 'tracked-changes.patch').stat().st_mode & 0o777, 0o600)
            result = subprocess.run([sys.executable, str(INSPECT), '--app', str(app), '--patch-dir', str(output)],
                                    text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)

    def test_rejects_other_app(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / 'Other.app'
            (app / 'Contents').mkdir(parents=True)
            (app / 'Contents/Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': 'other'}))
            result = subprocess.run([sys.executable, str(INSPECT), '--app', str(app)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)


class ChromiumProbeTests(unittest.TestCase):
    def test_requires_executable_and_headless_browser(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        spec = importlib.util.spec_from_file_location('source_chromium_probe', ROOT / 'scripts/macos/check_source_chromium.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        browser = MagicMock()
        browser.new_page.return_value.title.return_value = 'Stella browser check'
        chromium = SimpleNamespace(executable_path='/fake/chromium', launch=MagicMock(return_value=browser))
        context = MagicMock()
        context.__enter__.return_value = SimpleNamespace(chromium=chromium)
        fake_playwright = SimpleNamespace(sync_playwright=lambda: context)
        with patch.dict('sys.modules', {'playwright.sync_api': fake_playwright}), patch.object(module.subprocess, 'run') as run:
            self.assertEqual(module.main(), 0)
            run.assert_called_once()
            browser.close.assert_called_once()
            chromium.launch.side_effect = RuntimeError('browser missing')
            self.assertEqual(module.main(), 1)


@unittest.skipUnless(shutil.which('python3.12') and sys.platform == 'darwin', 'requires macOS and Python 3.12')
class InstallFallbackTests(unittest.TestCase):
    def install_script_fixture(self, root):
        script = root / 'scripts/macos/source-install.sh'
        script.parent.mkdir(parents=True)
        for path in ('scripts/macos/source-install.sh', 'scripts/source_pip_install.py',
                     'scripts/source-pip-bootstrap.txt'):
            shutil.copyfile(ROOT / path, root / path)
        return script

    def test_client_cannot_mark_an_unpacked_tree_as_managed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = self.install_script_fixture(root)
            shutil.copy(ROOT / 'scripts/macos/source_check.py', script.parent)
            (root / 'native-shell').mkdir()
            shutil.copy(ROOT / 'native-shell/Info.plist', root / 'native-shell')
            python = root / '.venv/bin/python'
            python.parent.mkdir(parents=True)
            python.symlink_to(sys.executable)
            app = root / 'Test.app'
            result = subprocess.run(['/bin/bash', str(script), 'client'], text=True, capture_output=True,
                                    env=dict(os.environ, STELLA_SOURCE_APP_DIR=str(app)))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('缺少 Git 仓库信息', result.stderr)
            self.assertFalse(app.exists())

    def test_finder_path_finds_a_valid_user_interpreter_after_an_invalid_path_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            user_python = home / '.local/bin/python3.12'
            user_python.parent.mkdir(parents=True)
            user_python.symlink_to(shutil.which('python3.12'))
            bad_bin = home / 'bad-bin'
            bad_bin.mkdir()
            bad_python = bad_bin / 'python3.12'
            bad_python.write_text('#!/bin/sh\nexit 1\n')
            bad_python.chmod(0o755)
            env = dict(os.environ, HOME=str(home), PATH=str(bad_bin) + ':/usr/bin:/bin:/usr/sbin:/sbin')
            env.pop('STELLA_PYTHON', None)
            result = subprocess.run(['/bin/bash', str(ROOT / 'scripts/macos/source-install.sh'), 'check'],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('Python 3.12：' + str(user_python), result.stdout)
            self.assertNotIn('尚未找到 Python 3.12', result.stdout)

    def test_finder_path_finds_the_stella_local_python_installation(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            user_python = home / '.local/stella-python312/bin/python3.12'
            user_python.parent.mkdir(parents=True)
            user_python.symlink_to(shutil.which('python3.12'))
            env = dict(os.environ, HOME=str(home), PATH='/usr/bin:/bin:/usr/sbin:/sbin')
            env.pop('STELLA_PYTHON', None)
            result = subprocess.run(['/bin/bash', str(ROOT / 'scripts/macos/source-install.sh'), 'check'],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('Python 3.12：' + str(user_python), result.stdout)

    def test_finder_path_respects_explicit_interpreter(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            explicit_python = home / 'custom-python'
            explicit_python.symlink_to(shutil.which('python3.12'))
            env = dict(os.environ, HOME=str(home), PATH='/usr/bin:/bin:/usr/sbin:/sbin',
                       STELLA_PYTHON=str(explicit_python))
            result = subprocess.run(['/bin/bash', str(ROOT / 'scripts/macos/source-install.sh'), 'check'],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('Python 3.12：' + str(explicit_python), result.stdout)

    def test_dependency_network_errors_retry_but_conflicts_do_not(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = self.install_script_fixture(root)
            python = root / '.venv/bin/python'
            python.parent.mkdir(parents=True)
            (root / '.venv/.stella-source-managed').touch()
            python.write_text('''#!/bin/bash
if [[ "$1" == "-m" && "$2" == "pip" && "$3" == "install" ]]; then
  n=0
  [[ ! -f "$TEST_ATTEMPTS" ]] || n=$(cat "$TEST_ATTEMPTS")
  n=$((n + 1))
  printf '%s' "$n" > "$TEST_ATTEMPTS"
  if [[ "$n" -eq 1 ]]; then printf '%s\\n' "$TEST_FAILURE"; exit 1; fi
fi
exit 0
''')
            python.chmod(0o755)
            counter = root / 'attempts'
            env = dict(os.environ, STELLA_PYTHON=shutil.which('python3.12'), TEST_ATTEMPTS=str(counter))
            for failure, expected, attempts in [('ReadTimeoutError: Read timed out', 0, '2'),
                                                ('ERROR: conflicting dependencies', 1, '1')]:
                counter.unlink(missing_ok=True)
                result = subprocess.run(['/bin/bash', str(script), 'install'],
                                        env=dict(env, TEST_FAILURE=failure), text=True, capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertEqual(counter.read_text(), attempts)

    def test_fresh_install_lock_does_not_override_a_managed_update_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = self.install_script_fixture(root)
            python = root / '.venv/bin/python'
            python.parent.mkdir(parents=True)
            (root / '.venv/.stella-source-managed').write_text('fresh-lock-v1\n')
            python.write_text('''#!/bin/bash
if [[ "$1" == *python_dependency_locks.py ]]; then printf '%s\\n' "$TEST_FRESH_LOCK"; fi
if [[ "$1" == "-m" && "$2" == "pip" && "$3" == "install" ]]; then
  if [[ "$4" == "--help" ]]; then printf '%s\\n' '--resume-retries' > "$TEST_RESUME_PROBE"; cat "$TEST_RESUME_PROBE"; exit 0; fi
  printf '%s\\n' "$@" > "$TEST_INSTALL_ARGS"
fi
''')
            python.chmod(0o755)
            fresh_lock = root / 'platform lock.txt'
            update_lock = root / 'update lock.txt'
            update_lock.touch()
            install_args = root / 'args'
            resume_probe = root / 'resume-probe'
            env = dict(os.environ, STELLA_PYTHON=shutil.which('python3.12'), TEST_FRESH_LOCK=str(fresh_lock),
                       TEST_INSTALL_ARGS=str(install_args), TEST_RESUME_PROBE=str(resume_probe))
            for override in ('', str(update_lock)):
                resume_probe.unlink(missing_ok=True)
                result = subprocess.run(['/bin/bash', str(script), 'install'], text=True, capture_output=True,
                                        env=dict(env, STELLA_SOURCE_PIP_LOCK=override))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                args = install_args.read_text().splitlines()
                self.assertEqual(args[-2:], ['-r', override or str(fresh_lock)])
                self.assertEqual('--require-hashes' in args, not override)
                self.assertEqual(resume_probe.exists(), not override)

    def test_failed_browser_install_requires_successful_browser_probe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = self.install_script_fixture(root)
            python = root / '.venv/bin/python'
            python.parent.mkdir(parents=True)
            (root / '.venv/.stella-source-managed').touch()
            python.write_text('''#!/bin/bash
if [[ "$1" == "-m" && "$2" == "playwright" ]]; then exit 1; fi
if [[ "$1" == *check_source_chromium.py ]]; then exit "$PROBE_STATUS"; fi
exit 0
''')
            python.chmod(0o755)
            env = dict(os.environ, STELLA_PYTHON=shutil.which('python3.12'))
            for probe, expected in [('0', 0), ('1', 1)]:
                result = subprocess.run(['bash', str(script), 'install'], env=dict(env, PROBE_STATUS=probe),
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertIn('正在检查', result.stderr)


if __name__ == '__main__':
    unittest.main()

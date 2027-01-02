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


@unittest.skipUnless(sys.platform == 'darwin', 'uses macOS exclusive rename')
class SourceRepairTests(unittest.TestCase):
    def setUp(self):
        from scripts.macos import source_repair
        self.repair = source_repair
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root = self.base / '源码 copy'
        self.app = self.base / 'Stella Source.app'
        self.catalog = self.base / source_repair.CATALOG
        self.pointer = self.root / '.git'
        self.code = self.root / 'scripts/macos/source-update.py'
        self.code.parent.mkdir(parents=True)
        self.code.write_text('original')
        self.code.chmod(0o755)
        (self.code.parent / 'source_server.py').touch()
        (self.root / '.gitignore').write_text('.venv/\ndata/\n')
        (self.root / '中文 文件.txt').write_text('anonymous fixture')
        (self.root / 'data').mkdir()
        (self.root / 'data/ignored.db').write_text('private fixture')
        helper = self.app / 'Contents/MacOS/SourceUpdateHelper'
        helper.parent.mkdir(parents=True)
        helper.touch(mode=0o700)
        python = self.root / '.venv/bin/python'
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        self.info = self.app / 'Contents/Info.plist'
        self.info.write_bytes(plistlib.dumps(dict(CFBundleIdentifier='com.stella.source.native',
                                                  StellaManagedSourceUpdate=True, StellaSourceRoot=str(self.root))))
        self.git('init', '-q')
        self.git('add', '.')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'original')
        self.head = self.git('rev-parse', 'HEAD')
        source_repair.write_catalog(self.catalog, self.root, '/usr/bin/git', [self.head])
        self.pointer.rename(self.base / 'previous')

    def git(self, *args):
        return subprocess.check_output(['/usr/bin/git', '-C', self.root, *args], text=True).strip()

    def restore(self, confirm=lambda _: True):
        return self.repair.repair(self.app, self.catalog, confirm)

    def test_restores_exact_detached_commit_and_no_user_files(self):
        with patch.dict(os.environ, {'GIT_DIR': str(self.base / 'other'), 'GIT_WORK_TREE': str(self.base)}):
            self.assertEqual(self.restore(), self.head)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertFalse(self.git('status', '--porcelain'))
        self.assertFalse(self.git('ls-files', 'data', '.venv'))
        self.assertFalse((self.pointer / 'objects/info/alternates').exists())
        self.assertEqual((self.root / 'data/ignored.db').read_text(), 'private fixture')
        with self.assertRaisesRegex(self.repair.RepairError, '不会覆盖'):
            self.restore()

    def test_preserves_edits_permissions_links_and_extra_files(self):
        self.code.write_text('modified')
        with self.assertRaisesRegex(self.repair.RepairError, '不完全一致'):
            self.restore()
        self.assertEqual(self.code.read_text(), 'modified')
        self.code.write_text('original')
        self.code.chmod(0o644)
        with self.assertRaisesRegex(self.repair.RepairError, '不完全一致'):
            self.restore()
        self.code.chmod(0o755)
        path = self.code.parent
        path.rename(self.base / 'outside')
        path.symlink_to(self.base / 'outside')
        with self.assertRaisesRegex(self.repair.RepairError, '不完全一致'):
            self.restore()
        path.unlink()
        (self.base / 'outside').rename(path)
        (self.root / 'untracked').touch()
        with self.assertRaisesRegex(self.repair.RepairError, '额外文件'):
            self.restore()
        self.assertFalse(self.pointer.exists())

    def test_requires_consent_and_never_replaces_a_concurrent_checkout(self):
        with self.assertRaisesRegex(self.repair.RepairError, '已取消'):
            self.restore(lambda _: False)
        self.assertFalse(self.pointer.exists())
        def intervening_edit(_):
            self.code.write_text('changed')
            return True
        with self.assertRaisesRegex(self.repair.RepairError, '发生变化'):
            self.restore(intervening_edit)
        self.assertFalse(self.pointer.exists())
        self.pointer.mkdir()
        with self.assertRaises(OSError):
            self.repair.attach(self.base / 'previous', self.root, self.root.stat())
        self.assertFalse(list(self.pointer.iterdir()))

    def test_rejects_parent_repository_and_broken_pointer(self):
        self.pointer.symlink_to(self.base / 'missing')
        with self.assertRaisesRegex(self.repair.RepairError, '不会覆盖'):
            self.restore()
        self.pointer.unlink()
        subprocess.run(['/usr/bin/git', 'init', '-q', self.base], check=True)
        with self.assertRaisesRegex(self.repair.RepairError, '其他 Git'):
            self.restore()
        self.assertFalse(self.pointer.exists())

    def test_rejects_unmanaged_app_wrong_revision_and_ambiguous_catalog(self):
        info = plistlib.loads(self.info.read_bytes())
        self.info.write_bytes(plistlib.dumps(dict(info, StellaManagedSourceUpdate=False)))
        with self.assertRaisesRegex(self.repair.RepairError, '受管'):
            self.restore()
        self.info.write_bytes(plistlib.dumps(dict(info, StellaSourceRevision='0' * 40)))
        with self.assertRaisesRegex(self.repair.RepairError, '不完全一致'):
            self.restore()
        self.info.write_bytes(plistlib.dumps(info))
        self.catalog.write_bytes(self.catalog.read_bytes() * 2)
        with self.assertRaisesRegex(self.repair.RepairError, '无法唯一'):
            self.restore()
        self.assertFalse(self.pointer.exists())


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


@unittest.skipUnless(sys.platform == 'darwin', 'uses macOS exclusive rename')
class QuickInstallTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name).resolve()
        self.app = base / '应用 目录' / 'Stella Source.app'
        self.script = base / '源码 目录/scripts/macos/source-install.sh'
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / 'scripts/macos/source-install.sh', self.script)
        python = self.script.parents[2] / '.venv/bin/python'
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        tools = base / 'tools'
        tools.mkdir()
        for tool in ('xcrun', 'git', 'sysctl'):
            (tools / tool).symlink_to('/usr/bin/true')
        # Exercise the real quick coordinator and Darwin move. Its child phases
        # only make anonymous directories, never compile, download or launch.
        child = tools / 'bash'
        child.write_text('''#!/bin/bash
set -eu
case "$2" in
  client) mkdir -p "$STELLA_SOURCE_APP_DIR" ;;
  verify)
    test -d "$STELLA_SOURCE_APP_DIR"
    case "$SCENARIO" in
      fail) exit 17 ;;
      concurrent) mkdir "$FINAL" ;;
      linked) ln -s "$HOME" "$FINAL" ;;
      success) touch "$STELLA_SOURCE_APP_DIR/verified" ;;
    esac ;;
esac
''')
        child.chmod(0o700)
        self.env = dict(PATH=f'{tools}:/usr/bin:/bin', HOME=str(base), TMPDIR=str(base),
                        STELLA_SOURCE_APP_DIR=str(self.app), FINAL=str(self.app))

    def quick(self, scenario):
        return subprocess.run(['/bin/bash', self.script, 'quick'], env=dict(self.env, SCENARIO=scenario),
                              text=True, capture_output=True, timeout=15)

    def test_verify_failure_allows_retry_and_only_verified_app_is_published(self):
        failed = self.quick('fail')
        self.assertEqual(failed.returncode, 17, failed.stderr)
        self.assertFalse(os.path.lexists(self.app))
        self.assertEqual(list(self.app.parent.iterdir()), [])
        installed = self.quick('success')
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assertTrue((self.app / 'verified').is_file())
        self.assertEqual(list(self.app.parent.iterdir()), [self.app])
        self.assertNotEqual(self.quick('success').returncode, 0)
        self.assertTrue((self.app / 'verified').is_file())

    def test_final_app_created_during_verify_is_never_replaced_or_used_as_a_parent(self):
        result = self.quick('concurrent')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.app.iterdir()), [])
        self.assertEqual(list(self.app.parent.iterdir()), [self.app])

    def test_final_link_created_during_verify_is_preserved(self):
        result = self.quick('linked')
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.app.is_symlink())
        self.assertEqual(list(self.app.parent.iterdir()), [self.app])
        self.assertFalse((self.app / self.app.name).exists())


@unittest.skipUnless(shutil.which('python3.12') and sys.platform == 'darwin', 'requires macOS and Python 3.12')
class InstallFallbackTests(unittest.TestCase):
    def install_script_fixture(self, root):
        script = root / 'scripts/macos/source-install.sh'
        script.parent.mkdir(parents=True)
        for path in ('scripts/macos/source-install.sh', 'scripts/macos/source_check.py', 'scripts/source_pip_install.py',
                     'scripts/source-pip-bootstrap.txt', 'scripts/python_dependency_locks.py'):
            shutil.copyfile(ROOT / path, root / path)
        return script

    def make_venv(self, root):
        subprocess.run([shutil.which('python3.12'), '-I', '-B', '-m', 'venv', '--without-pip',
                        str(root / '.venv')], check=True)

    def stub_venv(self, root, commands, marker=''):
        (root / '.gitignore').write_text('.venv/\nattempts\n* lock.txt\nargs\nresume-probe\n')
        subprocess.run(['/usr/bin/git', 'init', '-q', root], check=True)
        subprocess.run(['/usr/bin/git', '-C', root, 'add', '.'], check=True)
        subprocess.run(['/usr/bin/git', '-C', root, '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'fixture'], check=True)
        python = root / '.venv/bin/python'
        python.parent.mkdir(parents=True)
        (root / '.venv/.stella-source-managed').write_text(marker)
        python.write_text('''#!/bin/bash
if [[ "$1" == "-I" && "$2" == "-B" && "$3" == */python_dependency_locks.py && "$4" == "--check-venv" ]]; then
  printf '%s\\n' "$0"
  exit 0
fi
''' + commands)
        python.chmod(0o755)

    def test_check_accepts_a_real_venv_and_ignores_an_unrelated_python_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / '源码 copy'
            script = self.install_script_fixture(root)
            self.make_venv(root)
            env = dict(os.environ, HOME=directory, STELLA_PYTHON=shutil.which('python3.12'),
                       PYTHONHOME='/missing', PYTHONPATH='/missing', VIRTUAL_ENV='/unrelated',
                       __PYVENV_LAUNCHER__='/unrelated/bin/python', PYTHONOPTIMIZE='1')
            result = subprocess.run(['/bin/bash', str(script), 'check'], env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse((root / '.venv/.stella-source-managed').exists())

    def test_invalid_explicit_python_never_falls_back_or_creates_a_venv(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = self.install_script_fixture(root)
            invalid = root / 'wrong python'
            invalid.write_text('#!/bin/sh\nexit 0\n')
            invalid.chmod(0o755)
            for action in ('check', 'install'):
                with self.subTest(action=action):
                    env = dict(os.environ, HOME=directory, STELLA_PYTHON=str(invalid), PYTHONOPTIMIZE='1')
                    result = subprocess.run(['/bin/bash', str(script), action], env=env, text=True, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('64 位 CPython 3.12', result.stderr)
                    self.assertFalse((root / '.venv').exists())

    def test_managed_marker_and_a_base_python_symlink_do_not_make_a_venv(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / '源码 copy'
            script = self.install_script_fixture(root)
            python = root / '.venv/bin/python'
            python.parent.mkdir(parents=True)
            python.symlink_to(Path(shutil.which('python3.12')).resolve())
            marker = root / '.venv/.stella-source-managed'
            marker.write_text('fixture')
            (root / 'scripts/source_pip_install.py').write_text('raise SystemExit("unexpected install")\n')
            app = root / 'Test.app'
            env = dict(os.environ, HOME=directory, STELLA_PYTHON=shutil.which('python3.12'),
                       STELLA_SOURCE_APP_DIR=str(app), PYTHONOPTIMIZE='1')
            for action in ('check', 'install', 'diagnose', 'client', 'verify'):
                with self.subTest(action=action):
                    result = subprocess.run(['/bin/bash', str(script), action], env=env, text=True, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('虚拟环境检查', result.stderr)
                    self.assertEqual(marker.read_text(), 'fixture')
                    self.assertFalse(app.exists())

    def test_client_cannot_mark_an_unpacked_tree_as_managed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = self.install_script_fixture(root)
            result = subprocess.run(['/bin/bash', str(script), 'install'], text=True, capture_output=True,
                                    env=dict(os.environ, STELLA_PYTHON=shutil.which('python3.12')))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('缺少 Git 仓库信息', result.stderr)
            self.assertFalse((root / '.venv').exists())
            (root / 'native-shell').mkdir()
            shutil.copy(ROOT / 'native-shell/Info.plist', root / 'native-shell')
            self.make_venv(root)
            app = root / 'Test.app'
            result = subprocess.run(['/bin/bash', str(script), 'client'], text=True, capture_output=True,
                                    env=dict(os.environ, STELLA_SOURCE_APP_DIR=str(app)))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('缺少 Git 仓库信息', result.stderr)
            self.assertFalse(app.exists())
            (root / '.gitignore').write_text('.venv/\n')
            subprocess.run(['/usr/bin/git', 'init', '-q', root], check=True)
            subprocess.run(['/usr/bin/git', '-C', root, 'add', '.'], check=True)
            subprocess.run(['/usr/bin/git', '-C', root, '-c', 'user.name=Test', '-c',
                            'user.email=test@example.invalid', 'commit', '-qm', 'fixture'], check=True)
            result = subprocess.run(['/bin/bash', str(script), 'client'], text=True, capture_output=True,
                                    env=dict(os.environ, STELLA_SOURCE_APP_DIR=str(app)))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('受管标记', result.stderr)
            self.assertFalse(app.exists())

    def test_finder_path_finds_a_valid_user_interpreter_after_an_invalid_path_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            # Normalize /var vs /private/var while keeping the interpreter symlink intact.
            home = Path(directory).resolve()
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
            result = subprocess.run(['/bin/bash', str(self.install_script_fixture(home)), 'check'],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('Python 3.12：' + str(user_python), result.stdout)
            self.assertNotIn('尚未找到 Python 3.12', result.stdout)

    def test_finder_path_finds_the_stella_local_python_installation(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            user_python = home / '.local/stella-python312/bin/python3.12'
            user_python.parent.mkdir(parents=True)
            user_python.symlink_to(shutil.which('python3.12'))
            env = dict(os.environ, HOME=str(home), PATH='/usr/bin:/bin:/usr/sbin:/sbin')
            env.pop('STELLA_PYTHON', None)
            result = subprocess.run(['/bin/bash', str(self.install_script_fixture(home)), 'check'],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('Python 3.12：' + str(user_python), result.stdout)

    def test_finder_path_respects_explicit_interpreter(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            explicit_python = home / 'custom-python'
            explicit_python.symlink_to(shutil.which('python3.12'))
            env = dict(os.environ, HOME=str(home), PATH='/usr/bin:/bin:/usr/sbin:/sbin',
                       STELLA_PYTHON=str(explicit_python))
            result = subprocess.run(['/bin/bash', str(self.install_script_fixture(home)), 'check'],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('Python 3.12：' + str(explicit_python), result.stdout)

    def test_dependency_network_errors_retry_but_conflicts_do_not(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = self.install_script_fixture(root)
            self.stub_venv(root, '''
if [[ "$1" == "-m" && "$2" == "pip" && "$3" == "install" ]]; then
  n=0
  [[ ! -f "$TEST_ATTEMPTS" ]] || n=$(cat "$TEST_ATTEMPTS")
  n=$((n + 1))
  printf '%s' "$n" > "$TEST_ATTEMPTS"
  if [[ "$n" -eq 1 ]]; then printf '%s\\n' "$TEST_FAILURE"; exit 1; fi
fi
exit 0
''')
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
            self.stub_venv(root, '''
if [[ "$1" == *python_dependency_locks.py ]]; then printf '%s\\n' "$TEST_FRESH_LOCK"; fi
if [[ "$1" == "-m" && "$2" == "pip" && "$3" == "install" ]]; then
  if [[ "$4" == "--help" ]]; then printf '%s\\n' '--resume-retries' > "$TEST_RESUME_PROBE"; cat "$TEST_RESUME_PROBE"; exit 0; fi
  printf '%s\\n' "$@" > "$TEST_INSTALL_ARGS"
fi
''', marker='fresh-lock-v1\n')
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
            self.stub_venv(root, '''
if [[ "$1" == "-m" && "$2" == "playwright" ]]; then exit 1; fi
if [[ "$1" == *check_source_chromium.py ]]; then exit "$PROBE_STATUS"; fi
exit 0
''')
            env = dict(os.environ, STELLA_PYTHON=shutil.which('python3.12'))
            for probe, expected in [('0', 0), ('1', 1)]:
                result = subprocess.run(['bash', str(script), 'install'], env=dict(env, PROBE_STATUS=probe),
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertIn('正在检查', result.stderr)


if __name__ == '__main__':
    unittest.main()

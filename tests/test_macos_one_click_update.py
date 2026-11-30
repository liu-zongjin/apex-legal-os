import importlib.util
import io
import os
from pathlib import Path
import plistlib
import shutil
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('source_update', ROOT / 'scripts/macos/source-update.py')
update = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update)


def git(*args, cwd=None):
    return subprocess.check_output(['/usr/bin/git', *args], cwd=cwd, stderr=subprocess.DEVNULL, text=True).strip()


class UpdateFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.repository = self.base / 'repository'
        self.repository.mkdir()
        git('init', '-q', str(self.repository))
        git('config', 'user.email', 'fixture@example.invalid', cwd=self.repository)
        git('config', 'user.name', 'Fixture', cwd=self.repository)
        (self.repository / 'code.txt').write_text('first\n')
        git('add', 'code.txt', cwd=self.repository)
        git('commit', '-qm', 'first', cwd=self.repository)
        self.first = git('rev-parse', 'HEAD', cwd=self.repository)
        self.current = self.base / 'current'
        git('clone', '--depth=1', '--no-single-branch', self.repository.as_uri(), str(self.current))
        (self.repository / 'code.txt').write_text('second\n')
        git('commit', '-qam', 'second', cwd=self.repository)
        self.second = git('rev-parse', 'HEAD', cwd=self.repository)
        self.remote = self.base / 'remote.git'
        git('clone', '--bare', str(self.repository), str(self.remote))
        git('--git-dir', str(self.remote), 'update-ref', update.STABLE_REF, self.second)
        self.runtime = self.base / 'runtime'
        self.runtime.mkdir()
        self.app = self.base / 'Stella Source.app'
        (self.app / 'Contents').mkdir(parents=True)
        (self.app / 'Contents/Info.plist').write_bytes(plistlib.dumps({
            'CFBundleIdentifier': 'com.stella.source.native',
            'StellaSourceRoot': str(self.current),
            'StellaManagedSourceUpdate': True,
        }))

    def test_identifies_only_clean_managed_source_installations(self):
        self.assertEqual(update.identify(self.current, self.app, self.runtime)[3], self.first)
        (self.current / 'code.txt').write_text('local edit')
        with self.assertRaisesRegex(update.UpdateError, '本地修改'):
            update.identify(self.current, self.app, self.runtime)
        (self.current / 'code.txt').write_text('first\n')
        info = plistlib.loads((self.app / 'Contents/Info.plist').read_bytes())
        info['StellaManagedSourceUpdate'] = False
        (self.app / 'Contents/Info.plist').write_bytes(plistlib.dumps(info))
        with self.assertRaisesRegex(update.UpdateError, '受管'):
            update.identify(self.current, self.app, self.runtime)

    def test_reuses_private_git_objects_and_only_updates_to_a_descendant(self):
        base = update.managed_directory(self.runtime)
        with patch.object(update, 'OFFICIAL', self.remote.as_uri()):
            progress = io.StringIO()
            with redirect_stdout(progress):
                candidate = update.prepare_checkout(base, self.current, self.first, self.second)
            self.assertIn('STATUS 获取官方源码', progress.getvalue())
            self.assertEqual((candidate / 'code.txt').read_text(), 'second\n')
            self.assertEqual(git('-C', str(candidate), 'rev-parse', 'HEAD'), self.second)
            self.assertEqual((self.current / 'code.txt').read_text(), 'first\n')
            self.assertFalse(git('-C', str(candidate), 'status', '--porcelain'))
            (self.repository / 'code.txt').write_text('third\n')
            git('commit', '-qam', 'third', cwd=self.repository)
            third = git('rev-parse', 'HEAD', cwd=self.repository)
            git('push', str(self.remote), 'HEAD:' + update.STABLE_REF, cwd=self.repository)
            next_candidate = update.prepare_checkout(base, candidate, self.second, third)
            self.assertEqual((next_candidate / 'code.txt').read_text(), 'third\n')
            git('--git-dir', str(self.remote), 'update-ref', update.STABLE_REF, self.first)
            with self.assertRaisesRegex(update.UpdateError, '避免降级'):
                update.prepare_checkout(base, next_candidate, third, self.first)
            self.assertEqual((next_candidate / 'code.txt').read_text(), 'third\n')

    def test_ref_change_is_rejected_before_candidate_creation(self):
        base = update.managed_directory(self.runtime)
        with patch.object(update, 'OFFICIAL', self.remote.as_uri()):
            with self.assertRaisesRegex(update.UpdateError, '发生变化'):
                update.prepare_checkout(base, self.current, self.first, 'a' * 40)
        self.assertEqual(list((base / 'versions').glob('candidate-*')), [])

    def test_known_older_stable_is_rejected_before_network(self):
        base = update.managed_directory(self.runtime)
        # The repository already has both revisions, so a downgrade can be
        # rejected immediately without trying to download or create a worktree.
        with patch.object(update.source_checkout, 'prepare') as prepare:
            with self.assertRaisesRegex(update.UpdateError, '早于本机源码'):
                update.prepare_checkout(base, self.repository, self.second, self.first)
        prepare.assert_not_called()

    def test_stage_status_is_visible_to_both_helper_versions_and_logged(self):
        output, log = io.StringIO(), io.StringIO()
        with redirect_stdout(output):
            update.status('正在验证…', step=4, log=log)
        self.assertEqual(output.getvalue().splitlines(), ['STATUS 正在验证…', 'STAGE 4 8 正在验证…'])
        self.assertIn('正在验证…', log.getvalue())

    def test_candidate_build_receives_exact_old_environment_lock(self):
        base = update.managed_directory(self.runtime)
        candidate = self.base / 'prepared'
        script = candidate / 'scripts/macos/source-install.sh'
        script.parent.mkdir(parents=True)
        script.touch()
        app = self.base / 'Candidate.app'
        commands = []

        def run_step(command, env, log, timeout):
            commands.append((command, env.copy()))
            if command[-1] == 'client':
                executable = app / 'Contents/MacOS/Stella'
                executable.parent.mkdir(parents=True)
                executable.touch()

        with patch.dict(os.environ, {'STELLA_PYTHON': '', 'PATH': '/usr/bin:/bin'}), \
             patch.object(update.sys, '_base_executable', '/existing/base/python3.12'), \
             patch.object(update.source_constraints, 'create', return_value=True), \
             patch.object(update, 'run_step', side_effect=run_step):
            update.build_candidate(candidate, app, base, io.StringIO(), self.current)
        self.assertEqual([command[-1] for command, _ in commands], ['check', 'install', 'diagnose', 'client'])
        self.assertTrue(all(env['STELLA_SOURCE_PIP_LOCK'].startswith(str(base / 'pip-locks')) for _, env in commands))
        self.assertTrue(all(env['STELLA_PYTHON'] == '/existing/base/python3.12' for _, env in commands))

    def test_candidate_build_respects_an_explicit_python(self):
        base = update.managed_directory(self.runtime)
        candidate = self.base / 'prepared'
        script = candidate / 'scripts/macos/source-install.sh'
        script.parent.mkdir(parents=True)
        script.touch()
        app = self.base / 'Candidate.app'
        interpreters = []

        def run_step(command, env, log, timeout):
            interpreters.append(env['STELLA_PYTHON'])
            if command[-1] == 'client':
                executable = app / 'Contents/MacOS/Stella'
                executable.parent.mkdir(parents=True)
                executable.touch()

        with patch.dict(os.environ, {'STELLA_PYTHON': '/custom/python3.12'}), \
             patch.object(update.source_constraints, 'create', return_value=False), \
             patch.object(update, 'run_step', side_effect=run_step):
            update.build_candidate(candidate, app, base, io.StringIO(), self.current)
        self.assertEqual(interpreters, ['/custom/python3.12'] * 4)

    def test_dependency_install_failure_identifies_the_failing_stage(self):
        base = update.managed_directory(self.runtime)
        candidate = self.base / 'prepared'
        script = candidate / 'scripts/macos/source-install.sh'
        script.parent.mkdir(parents=True)
        script.touch()
        def run_step(command, env, log, timeout):
            if command[-1] == 'install':
                raise update.UpdateError('准备新版本失败，请查看本地日志。')
        with patch.object(update.source_constraints, 'create', return_value=False), \
             patch.object(update, 'run_step', side_effect=run_step):
            with self.assertRaisesRegex(update.UpdateError, '依赖准备.*网络连接或依赖冲突'):
                update.build_candidate(candidate, self.base / 'Candidate.app', base, io.StringIO(), self.current)

    def test_profile_backup_preserves_chromium_links_without_following_them(self):
        profile = self.runtime / update.CHROMIUM_PROFILE
        profile.mkdir(parents=True)
        (self.runtime / 'case.txt').write_text('private fixture')
        (profile / 'SingletonLock').symlink_to(socket.gethostname() + '-99999999')
        (profile / 'SingletonSocket').symlink_to('/tmp/missing-stella-fixture')
        base = update.managed_directory(self.runtime)
        backup = update.backup_profile(self.runtime, base)
        self.assertEqual((backup / 'case.txt').read_text(), 'private fixture')
        self.assertEqual(os.readlink(backup / update.CHROMIUM_PROFILE / 'SingletonSocket'),
                         '/tmp/missing-stella-fixture')
        self.assertTrue((backup.parent / 'backup-complete').is_file())
        self.assertEqual((self.runtime / 'case.txt').read_text(), 'private fixture')

    def test_unknown_link_and_active_browser_abort_before_backup(self):
        (self.runtime / 'external').symlink_to(self.base)
        base = update.managed_directory(self.runtime)
        with self.assertRaisesRegex(update.UpdateError, '链接'):
            update.backup_profile(self.runtime, base)
        (self.runtime / 'external').unlink()
        profile = self.runtime / update.CHROMIUM_PROFILE
        profile.mkdir(parents=True)
        (profile / 'SingletonLock').symlink_to(socket.gethostname() + '-' + str(os.getpid()))
        with self.assertRaisesRegex(update.UpdateError, '浏览器仍在使用'):
            update.backup_profile(self.runtime, base)
        self.assertEqual(list((base / 'backups').iterdir()), [])

    def test_changed_profile_is_not_marked_as_a_complete_backup(self):
        case = self.runtime / 'case.txt'
        case.write_text('before')
        base = update.managed_directory(self.runtime)
        real_copytree = shutil.copytree

        def change_after_copy(*args, **kwargs):
            result = real_copytree(*args, **kwargs)
            case.write_text('after!')
            return result

        with patch.object(update.shutil, 'copytree', side_effect=change_after_copy):
            with self.assertRaisesRegex(update.UpdateError, '发生变化'):
                update.backup_profile(self.runtime, base)
        self.assertFalse(list((base / 'backups').glob('*/backup-complete')))

    @unittest.skipUnless(hasattr(__import__('ctypes').CDLL(None), 'renamex_np'), 'requires macOS atomic rename')
    def test_complete_transaction_preserves_old_app_and_profile(self):
        (self.app / 'old-app').write_text('old')
        (self.runtime / 'case.txt').write_text('anonymous case')

        def build(candidate, candidate_app, base, log, current_root):
            candidate_app.mkdir()
            (candidate_app / 'new-app').write_text('new')

        arguments = ['source-update.py', '--root', str(self.current), '--app', str(self.app),
                     '--runtime', str(self.runtime), '--revision', self.second, '--parent-pid', '99999999']
        output = io.StringIO()
        with patch.object(update, 'OFFICIAL', self.remote.as_uri()), patch('sys.argv', arguments), \
             patch.object(update, 'build_candidate', side_effect=build), \
             patch.object(update, 'smoke_test'), patch.object(update, 'verify_candidate'), \
             patch.object(update, 'launch_updated', return_value=True), redirect_stdout(output):
            self.assertEqual(update.main(), 0)
        previous = next(line[9:] for line in output.getvalue().splitlines() if line.startswith('PREVIOUS '))
        backup = next(line[7:] for line in output.getvalue().splitlines() if line.startswith('BACKUP '))
        self.assertEqual((self.app / 'new-app').read_text(), 'new')
        self.assertEqual((Path(previous) / 'old-app').read_text(), 'old')
        self.assertEqual((self.runtime / 'case.txt').read_text(), 'anonymous case')
        self.assertEqual((Path(backup) / 'case.txt').read_text(), 'anonymous case')

    def test_backup_failure_does_not_switch_the_original_app(self):
        (self.app / 'old-app').write_text('old')

        def build(candidate, candidate_app, base, log, current_root):
            candidate_app.mkdir()
            (candidate_app / 'new-app').write_text('new')

        arguments = ['source-update.py', '--root', str(self.current), '--app', str(self.app),
                     '--runtime', str(self.runtime), '--revision', self.second, '--parent-pid', '99999999']
        with patch.object(update, 'OFFICIAL', self.remote.as_uri()), patch('sys.argv', arguments), \
             patch.object(update, 'build_candidate', side_effect=build), \
             patch.object(update, 'smoke_test'), patch.object(update, 'verify_candidate'), \
             patch.object(update, 'backup_profile', side_effect=update.UpdateError('backup failed')), \
             patch.object(update, 'launch_updated') as launch, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(update.UpdateError, 'backup failed'):
                update.main()
        self.assertEqual((self.app / 'old-app').read_text(), 'old')
        launch.assert_not_called()

    @unittest.skipUnless(hasattr(__import__('ctypes').CDLL(None), 'renamex_np'), 'requires macOS atomic rename')
    def test_atomic_swap_keeps_both_bundles(self):
        second = self.base / 'Candidate.app'
        second.mkdir()
        (self.app / 'old').write_text('old')
        (second / 'new').write_text('new')
        update.atomic_swap(self.app, second)
        self.assertEqual((self.app / 'new').read_text(), 'new')
        self.assertEqual((second / 'old').read_text(), 'old')


if __name__ == '__main__':
    unittest.main()

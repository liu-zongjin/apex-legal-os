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
from unittest.mock import Mock, patch
from contextlib import redirect_stdout

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('source_update', ROOT / 'scripts/macos/source-update.py')
update = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update)


def git(*args, cwd=None):
    return subprocess.check_output(['/usr/bin/git', *args], cwd=cwd, stderr=subprocess.DEVNULL, text=True).strip()


class SmokeTestFailureTests(unittest.TestCase):
    def test_timeout_does_not_follow_a_link_outside_the_temporary_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            runtime = base / 'smoke'
            runtime.mkdir()
            other = base / 'server.log'
            other.write_text('  File "/other/private.py", line 5\nRuntimeError: detail\n', encoding='utf-8')
            (runtime / 'server.log').symlink_to(other)
            log = io.StringIO()
            update.log_smoke_failure(runtime, None, log)
            self.assertIn('等待首页超时', log.getvalue())
            self.assertNotIn('private.py', log.getvalue())

    def test_reports_backend_failure_without_copying_paths_or_exception_text(self):
        def failed_client(*args, env, **kwargs):
            runtime = Path(env['STELLA_SOURCE_RUNTIME'])
            (runtime / 'server.log').write_text(
                'Traceback (most recent call last):\n'
                '  File "/private/example/backend/phone_sync.py", line 698, in install_phone_sync\n'
                '    app.add_event_handler("startup", manager.restore)\n'
                'AttributeError: sensitive-detail\n', encoding='utf-8')
            return Mock(poll=lambda: 1)

        with tempfile.TemporaryDirectory() as folder, patch.object(update, 'free_port', return_value=53321), \
                patch.object(update.subprocess, 'Popen', side_effect=failed_client):
            base = Path(folder)
            log = io.StringIO()
            with self.assertRaises(update.UpdateError):
                update.smoke_test(base / 'Candidate.app', base, log)
            self.assertIn('AttributeError', log.getvalue())
            self.assertIn('phone_sync.py:698', log.getvalue())
            self.assertNotIn('sensitive-detail', log.getvalue())
            self.assertNotIn('/private/example', log.getvalue())
            self.assertEqual(list(base.iterdir()), [])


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
        info['StellaSourceRevision'] = self.second
        (self.app / 'Contents/Info.plist').write_bytes(plistlib.dumps(info))
        with self.assertRaisesRegex(update.UpdateError, '应用构建版本'):
            update.identify(self.current, self.app, self.runtime)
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
            self.assertTrue((candidate / '.git').is_dir())
            self.assertFalse((candidate / '.git/objects/info/alternates').exists())
            self.assertEqual((candidate / '.git/stella-source-candidate').read_text().strip(), self.second)
            (base / 'versions/source-cache.git').rename(base / 'offline-cache')
            self.assertEqual(update.checked_checkout(candidate, recover=False)[1], self.second)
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

    def test_missing_metadata_does_not_borrow_parent_or_stale_revision(self):
        child = self.current / 'unpacked'
        child.mkdir()
        (self.runtime / 'source-ready-revision').write_text(self.first)
        with self.assertRaisesRegex(update.UpdateError, '缺少 Git 仓库信息'):
            update.checked_checkout(child)
        (child / '.git').write_text('gitdir: ../missing-cache\n')
        with self.assertRaisesRegex(update.UpdateError, '工作树连接已失效'):
            update.checked_checkout(child)

    def test_checkout_ignores_inherited_repository_and_index_but_stops_on_changes(self):
        with patch.dict(os.environ, {'GIT_DIR': str(self.repository / '.git'),
                                     'GIT_WORK_TREE': str(self.repository),
                                     'GIT_INDEX_FILE': str(self.base / 'foreign-index')}):
            self.assertEqual(update.checked_checkout(self.current)[1], self.first)
            (self.current / 'code.txt').write_text('private change')
            with self.assertRaisesRegex(update.UpdateError, '本地修改'):
                update.checked_checkout(self.current)
        self.assertFalse((self.base / 'foreign-index').exists())

    def test_git_tool_fallback_is_not_an_ownership_bypass(self):
        tool = self.base / 'unavailable'
        tool.write_text('#!/bin/sh\nexit 1\n')
        tool.chmod(0o755)
        with patch.object(update.source_check, 'GIT_PATHS', (str(tool), '/usr/bin/git')):
            self.assertEqual(update.checked_checkout(self.current)[:2], ('/usr/bin/git', self.first))
            tool.write_text('#!/bin/sh\ncase "$*" in *--version) exit 0;; esac\n'
                            'echo "fatal: detected dubious ownership in repository private" >&2\nexit 128\n')
            with self.assertRaisesRegex(update.UpdateError, '所有者') as error:
                update.checked_checkout(self.current)
            self.assertNotIn('private', str(error.exception))

    @unittest.skipUnless(os.name == 'posix' and os.uname().sysname == 'Darwin', 'requires Darwin atomic swap')
    def test_first_upgrade_from_a_linked_updater_survives_cache_loss(self):
        from scripts.macos.source_candidate import isolate_staged_checkout
        base = update.managed_directory(self.runtime)
        staged = update.source_checkout.prepare(base / 'versions', self.current, self.first, self.second,
                                                official=self.remote.as_uri(), executable='/usr/bin/git')
        pointer = staged / '.git'
        old = pointer.read_bytes()
        app = self.app.parent / ('.Stella-update-' + 'b' * 32 + '.app')
        isolate_staged_checkout(staged, self.app, '/usr/bin/git', self.second)
        self.assertEqual(pointer.read_bytes(), old)
        (staged / '.venv').mkdir()
        with self.assertRaises(update.source_check.CheckoutProblem):
            isolate_staged_checkout(staged, app, '/usr/bin/git', self.second)
        (staged / '.venv').rmdir()
        self.assertEqual(pointer.read_bytes(), old)
        isolate_staged_checkout(staged, app, '/usr/bin/git', self.second)
        self.assertEqual((pointer / 'stella-original-pointer').read_bytes(), old)
        (base / 'versions/source-cache.git').rename(base / 'offline-cache')
        self.assertEqual(update.checked_checkout(staged, recover=False)[1], self.second)
        self.assertEqual(update.checked_checkout(self.current)[1], self.first)

    def test_missing_managed_pointer_recovers_only_a_unique_clean_private_checkout(self):
        base = update.managed_directory(self.runtime)
        with patch.object(update, 'OFFICIAL', self.remote.as_uri()):
            # Existing installations used linked worktrees until the independent checkout change.
            candidate = update.source_checkout.prepare(base / 'versions', self.current, self.first, self.second,
                                                       official=update.OFFICIAL, executable='/usr/bin/git')
            pointer = candidate / '.git'
            metadata = Path(pointer.read_text().strip().split('gitdir: ', 1)[1])
            pointer.unlink()
            with self.assertRaisesRegex(update.UpdateError, '缺少 Git 仓库信息'):
                update.checked_checkout(candidate, recover=False)
            _, revision, recovered = update.checked_checkout(candidate)
            self.assertEqual((revision, recovered), (self.second, metadata))
            self.assertFalse(pointer.exists())
            extra = candidate / 'extra.txt'
            extra.write_text('user file')
            with self.assertRaisesRegex(update.UpdateError, '本地修改'):
                update.checked_checkout(candidate)
            extra.unlink()
            duplicate = metadata.parent / 'duplicate'
            duplicate.mkdir()
            (duplicate / 'gitdir').write_bytes((metadata / 'gitdir').read_bytes())
            with self.assertRaisesRegex(update.UpdateError, '缺少 Git 仓库信息'):
                update.checked_checkout(candidate)
            shutil.rmtree(duplicate)
            git('commit', '--allow-empty', '-qm', 'third', cwd=self.repository)
            third = git('rev-parse', 'HEAD', cwd=self.repository)
            git('push', str(self.remote), 'HEAD:' + update.STABLE_REF, cwd=self.repository)
            after = update.prepare_checkout(base, candidate, self.second, third)
            self.assertEqual(update.checked_checkout(after)[1], third)
            self.assertEqual(update.checked_checkout(candidate)[1], self.second)
            self.assertFalse(pointer.exists())
            (base / 'versions/source-cache.git/.stella-managed').write_text('unknown')
            with self.assertRaisesRegex(update.UpdateError, '缺少 Git 仓库信息'):
                update.checked_checkout(candidate)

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
        profiles = (update.CHROMIUM_PROFILE, update.CHROMIUM_ACCOUNT_PROFILES / 'acct_0123456789abcdef',
                    update.CHROMIUM_ACCOUNT_PROFILES / 'legacy')
        links = {'SingletonLock': socket.gethostname() + '-99999999',
                 'SingletonSocket': '/tmp/missing-stella-fixture',
                 'SingletonCookie': 'anonymous-cookie-token', 'RunningChromeVersion': '100.0.0.0:1'}
        for relative in profiles:
            profile = self.runtime / relative
            profile.mkdir(parents=True)
            (profile / 'Cookies').write_text('anonymous session fixture')
            for name, target in links.items():
                (profile / name).symlink_to(target)
        (self.runtime / 'case.txt').write_text('private fixture')
        base = update.managed_directory(self.runtime)
        backup = update.backup_profile(self.runtime, base)
        self.assertEqual((backup / 'case.txt').read_text(), 'private fixture')
        for relative in profiles:
            with self.subTest(profile=relative):
                self.assertEqual((backup / relative / 'Cookies').read_text(), 'anonymous session fixture')
                for name, target in links.items():
                    self.assertEqual(os.readlink(backup / relative / name), target)
                    self.assertEqual(os.readlink(self.runtime / relative / name), target)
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

    def test_account_profile_active_or_ambiguous_lock_stops_backup(self):
        base = update.managed_directory(self.runtime)
        account_root = self.runtime / update.CHROMIUM_ACCOUNT_PROFILES
        first = account_root / 'acct_0123456789abcdef'
        second = account_root / 'acct_fedcba9876543210'
        first.mkdir(parents=True)
        second.mkdir()
        (first / 'SingletonLock').symlink_to(socket.gethostname() + '-99999999')
        lock = second / 'SingletonLock'
        for target, message in ((socket.gethostname() + '-' + str(os.getpid()), '浏览器仍在使用'),
                                ('foreign-host-99999999', '状态无法确认'),
                                (socket.gethostname() + '-0', '状态无法确认')):
            with self.subTest(target=target):
                lock.symlink_to(target)
                with self.assertRaisesRegex(update.UpdateError, message):
                    update.backup_profile(self.runtime, base)
                lock.unlink()
        lock.write_text('invalid regular lock')
        with self.assertRaisesRegex(update.UpdateError, '状态无法确认'):
            update.backup_profile(self.runtime, base)
        self.assertEqual(list((base / 'backups').iterdir()), [])

    def test_profile_links_are_allowed_only_at_exact_browser_roots(self):
        base = update.managed_directory(self.runtime)
        accounts = self.runtime / update.CHROMIUM_ACCOUNT_PROFILES
        account = accounts / 'acct_0123456789abcdef'
        for parent, name in ((accounts, 'SingletonSocket'), (accounts / 'other-directory', 'SingletonSocket'),
                             (account / 'Default', 'SingletonSocket'), (account, 'unknown-link')):
            with self.subTest(parent=parent, name=name):
                parent.mkdir(parents=True, exist_ok=True)
                link = parent / name
                link.symlink_to(self.base / 'outside-profile')
                with self.assertRaisesRegex(update.UpdateError, '无法自动备份的链接'):
                    update.backup_profile(self.runtime, base)
                link.unlink()
        shutil.rmtree(account)
        account.symlink_to(self.base, target_is_directory=True)
        with self.assertRaisesRegex(update.UpdateError, '不是普通目录'):
            update.backup_profile(self.runtime, base)
        self.assertEqual(list((base / 'backups').iterdir()), [])

    def test_account_browser_started_during_copy_cannot_complete_backup(self):
        profile = self.runtime / update.CHROMIUM_ACCOUNT_PROFILES / 'acct_0123456789abcdef'
        profile.mkdir(parents=True)
        base = update.managed_directory(self.runtime)
        copytree = shutil.copytree

        def start_browser_after_copy(source, *args, **kwargs):
            result = copytree(source, *args, **kwargs)
            if source == self.runtime:
                (profile / 'SingletonLock').symlink_to(socket.gethostname() + '-' + str(os.getpid()))
            return result

        with patch.object(update.shutil, 'copytree', side_effect=start_browser_after_copy):
            with self.assertRaisesRegex(update.UpdateError, '浏览器仍在使用'):
                update.backup_profile(self.runtime, base)
        self.assertFalse(list((base / 'backups').glob('*/backup-complete')))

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
        browser_lock = update.CHROMIUM_ACCOUNT_PROFILES / 'acct_0123456789abcdef' / 'SingletonLock'
        (self.runtime / browser_lock.parent).mkdir(parents=True)
        stale_lock = socket.gethostname() + '-99999999'
        (self.runtime / browser_lock).symlink_to(stale_lock)
        real_backup = update.backup_profile

        def build(candidate, candidate_app, base, log, current_root):
            with update.RuntimeLock(self.runtime):
                self.assertEqual((self.runtime / 'case.txt').read_text(), 'anonymous case')
            with self.assertRaisesRegex(update.UpdateError, '已有更新正在运行'):
                with update.UpdateLock(base):
                    self.fail('accepted a second updater for the same workspace')
            candidate_app.mkdir()
            (candidate_app / 'new-app').write_text('new')

        def backup(runtime, base):
            with self.assertRaisesRegex(update.UpdateError, 'locked fixture'):
                with update.SourceFileLock(runtime / 'source.lock', 'locked fixture'):
                    self.fail('the live runtime was unlocked during the backup')
            return real_backup(runtime, base)

        arguments = ['source-update.py', '--root', str(self.current), '--app', str(self.app),
                     '--runtime', str(self.runtime), '--revision', self.second, '--parent-pid', '99999999']
        output = io.StringIO()
        with patch.object(update, 'OFFICIAL', self.remote.as_uri()), patch('sys.argv', arguments), \
             patch.object(update, 'build_candidate', side_effect=build), \
             patch.object(update, 'backup_profile', side_effect=backup), \
             patch.object(update, 'smoke_test'), patch.object(update, 'verify_candidate'), \
             patch.object(update, 'launch_updated', return_value=True), redirect_stdout(output):
            self.assertEqual(update.main(), 0)
        previous = next(line[9:] for line in output.getvalue().splitlines() if line.startswith('PREVIOUS '))
        backup = next(line[7:] for line in output.getvalue().splitlines() if line.startswith('BACKUP '))
        self.assertEqual((self.app / 'new-app').read_text(), 'new')
        self.assertEqual((Path(previous) / 'old-app').read_text(), 'old')
        self.assertEqual((self.runtime / 'case.txt').read_text(), 'anonymous case')
        self.assertEqual((Path(backup) / 'case.txt').read_text(), 'anonymous case')
        self.assertEqual(os.readlink(self.runtime / browser_lock), stale_lock)
        self.assertEqual(os.readlink(Path(backup) / browser_lock), stale_lock)

    def test_account_browser_started_after_backup_blocks_app_swap(self):
        (self.app / 'old-app').write_text('old')
        profile = self.runtime / update.CHROMIUM_ACCOUNT_PROFILES / 'acct_0123456789abcdef'
        profile.mkdir(parents=True)
        verified = []

        def verify_candidate(*args):
            verified.append(args)
            if len(verified) == 2:
                (profile / 'SingletonLock').symlink_to(socket.gethostname() + '-' + str(os.getpid()))

        arguments = ['source-update.py', '--root', str(self.current), '--app', str(self.app),
                     '--runtime', str(self.runtime), '--revision', self.second, '--parent-pid', '99999999']
        with patch.object(update, 'OFFICIAL', self.remote.as_uri()), patch('sys.argv', arguments), \
             patch.object(update, 'build_candidate'), patch.object(update, 'smoke_test'), \
             patch.object(update, 'verify_candidate', side_effect=verify_candidate), \
             patch.object(update, 'atomic_swap') as swap, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(update.UpdateError, '浏览器仍在使用'):
                update.main()
        swap.assert_not_called()
        self.assertEqual((self.app / 'old-app').read_text(), 'old')

    def test_reopened_app_blocks_backup_and_switch_after_candidate_is_prepared(self):
        (self.app / 'old-app').write_text('old')
        arguments = ['source-update.py', '--root', str(self.current), '--app', str(self.app),
                     '--runtime', str(self.runtime), '--revision', self.second, '--parent-pid', '99999999']
        with update.RuntimeLock(self.runtime), \
             patch.object(update, 'OFFICIAL', self.remote.as_uri()), patch('sys.argv', arguments), \
             patch.object(update, 'build_candidate') as build, patch.object(update, 'smoke_test'), \
             patch.object(update, 'verify_candidate'), \
             patch.object(update, 'RuntimeLock', side_effect=lambda folder: update.SourceFileLock(
                 folder / 'source.lock', '后台仍在使用资料')), \
             patch.object(update, 'backup_profile') as backup, \
             patch.object(update, 'atomic_swap') as swap, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(update.UpdateError, '后台仍在使用资料'):
                update.main()
        build.assert_called_once()
        backup.assert_not_called()
        swap.assert_not_called()
        self.assertEqual((self.app / 'old-app').read_text(), 'old')

    def test_preparation_timeout_stops_the_candidate_process_group(self):
        expired = subprocess.TimeoutExpired(['fixture'], 1)
        with tempfile.TemporaryFile() as log, \
             patch.object(update.subprocess, 'Popen') as spawn, \
             patch.object(update.os, 'killpg') as kill:
            child = spawn.return_value.__enter__.return_value
            child.pid = 12345
            child.wait.side_effect = [expired, 0]
            with self.assertRaisesRegex(update.UpdateError, '超时'):
                update.run_step(['fixture'], {}, log, 1)
        self.assertTrue(spawn.call_args.kwargs['start_new_session'])
        self.assertEqual([call.args for call in kill.call_args_list],
                         [(12345, update.signal.SIGTERM), (12345, update.signal.SIGKILL)])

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

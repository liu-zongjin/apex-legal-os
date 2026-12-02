import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import source_pip_install


class SourcePipInstallTests(unittest.TestCase):
    def test_defaults_leave_pip_caching_enabled_and_preserve_index(self):
        with patch.dict(os.environ, {
            'PIP_CACHE_DIR': 'caller cache',
            'PIP_INDEX_URL': 'https://index.example.invalid/simple',
        }, clear=True):
            env = source_pip_install.environment()

        self.assertEqual(env['PIP_CACHE_DIR'], 'caller cache')
        self.assertNotIn('PIP_NO_CACHE_DIR', env)
        self.assertEqual(env['PIP_INDEX_URL'], 'https://index.example.invalid/simple')
        self.assertEqual(env['PIP_DEFAULT_TIMEOUT'], '120')
        self.assertEqual(env['PIP_RESUME_RETRIES'], '5')

    def test_managed_cache_wins_and_caller_timeout_and_resume_are_preserved(self):
        with patch.dict(os.environ, {
            'STELLA_SOURCE_PIP_CACHE': 'managed cache',
            'PIP_CACHE_DIR': 'caller cache',
            'PIP_TIMEOUT': '42',
            'PIP_RESUME_RETRIES': '0',
        }, clear=True):
            env = source_pip_install.environment()

        self.assertEqual(env['PIP_CACHE_DIR'], 'managed cache')
        self.assertEqual(env['PIP_TIMEOUT'], '42')
        self.assertNotIn('PIP_DEFAULT_TIMEOUT', env)
        self.assertEqual(env['PIP_RESUME_RETRIES'], '0')

    def test_attempt_streams_diagnostics_and_retries_only_transport_failures(self):
        for lines, retryable in (
            (['ReadTimeoutError: Read timed out'], True),
            (['error: incomplete-download'], True),
            (['ERROR: conflicting dependencies'], False),
            (['ConnectionError', 'ERROR: THESE PACKAGES DO NOT MATCH THE HASHES'], False),
            (['Temporary failure', 'CERTIFICATE_VERIFY_FAILED'], False),
        ):
            with self.subTest(lines=lines), redirect_stdout(io.StringIO()) as output:
                payload = '\n'.join(lines)
                command = [sys.executable, '-c',
                           f'import sys; print({payload!r}, file=sys.stderr); sys.exit(1)']
                self.assertEqual(source_pip_install.run_attempt(command, os.environ), (1, retryable))
                self.assertEqual(output.getvalue(), payload + '\n')

    def test_persistent_transport_failure_stops_after_three_attempts(self):
        command = ['fixture-python', '-m', 'pip', 'install']
        env = {}
        with patch.object(source_pip_install, 'run_attempt', return_value=(5, True)) as attempt, \
                patch.object(source_pip_install.time, 'sleep') as sleep, redirect_stdout(io.StringIO()):
            self.assertEqual(source_pip_install.run_with_retries(command, env), 5)

        self.assertEqual(attempt.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_transient_failure_can_be_followed_by_success(self):
        with patch.object(source_pip_install, 'run_attempt', side_effect=[(1, True), (0, False)]) as attempt, \
                patch.object(source_pip_install.time, 'sleep'), redirect_stdout(io.StringIO()):
            self.assertEqual(source_pip_install.run_with_retries(['fixture-python'], {}), 0)

        self.assertEqual(attempt.call_count, 2)

    def test_compatible_pip_requires_no_bootstrap_network_call(self):
        python = 'fixture-python'
        env = {}
        with patch.object(source_pip_install.subprocess, 'run',
                          return_value=SimpleNamespace(stdout='--resume-retries')) as probe, \
                patch.object(source_pip_install, 'run_attempt') as install:
            source_pip_install.prepare_resumable_pip(python, env)

        self.assertEqual(probe.call_args.args[0], [python, '-m', 'pip', 'install', '--help'])
        install.assert_not_called()

    def test_bootstrap_is_sha_pinned_and_failure_does_not_abort_install(self):
        python = 'fixture-python'
        env = {}
        with patch.object(source_pip_install.subprocess, 'run', return_value=SimpleNamespace(stdout='')), \
                patch.object(source_pip_install, 'run_attempt', return_value=(1, False)) as install, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as warning:
            source_pip_install.prepare_resumable_pip(python, env)

        args, actual_env = install.call_args.args
        self.assertIs(actual_env, env)
        self.assertEqual(args[:4], [python, '-m', 'pip', 'install'])
        self.assertIn('--require-hashes', args)
        self.assertIn('--only-binary=:all:', args)
        requirements = Path(args[args.index('-r') + 1]).read_text(encoding='utf-8')
        self.assertRegex(requirements, r'(?m)^pip==\d+\.\d+')
        self.assertRegex(requirements, r'--hash=sha256:[0-9a-f]{64}')
        self.assertIn('继续', warning.getvalue())

    def test_cli_preserves_locked_install_arguments_and_path_with_spaces(self):
        python = 'fixture python'
        env = {'PIP_CACHE_DIR': 'fixture cache'}
        with tempfile.TemporaryDirectory() as directory:
            lock = str(Path(directory) / 'platform lock.txt')
            pip_args = ['--require-hashes', '--only-binary=:all:', '--no-binary=jieba', '-r', lock]
            with patch.object(source_pip_install, 'environment', return_value=env), \
                    patch.object(source_pip_install, 'prepare_resumable_pip') as prepare, \
                    patch.object(source_pip_install, 'run_with_retries', return_value=7) as install:
                result = source_pip_install.main([
                    '--prepare-resume', '--python', python, '--', *pip_args,
                ])

        prepare.assert_called_once_with(python, env)
        install.assert_called_once_with([python, '-m', 'pip', 'install', *pip_args], env)
        self.assertEqual(result, 7)


if __name__ == '__main__':
    unittest.main()

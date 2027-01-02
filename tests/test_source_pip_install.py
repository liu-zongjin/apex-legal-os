import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from scripts import source_pip_install


class SourcePipInstallTests(unittest.TestCase):
    def test_court_package_installer_writes_utf8_even_with_a_legacy_output_pipe(self):
        from scripts.windows import court_components

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / '原始 Stella'
            (root / 'scripts').mkdir(parents=True)
            lock = root / '识别 依赖.txt'
            (root / 'scripts/source_pip_install.py').write_text(
                'import os, sys\n'
                'assert sys.flags.isolated and os.environ["STELLA_DOWNLOAD_REGION"] == "cn"\n'
                'assert "--require-hashes" in sys.argv and "--only-binary=:all:" in sys.argv\n'
                'if "utf8" not in sys._xoptions:\n'
                '    sys.stdout.reconfigure(encoding="cp1252", errors="strict")\n'
                'print("正在校验", sys.argv[-1])\n', encoding='utf-8')
            run = subprocess.run
            output = io.BytesIO()

            def run_piped(command, **kwargs):
                result = run(command, capture_output=True, **kwargs)
                output.write(result.stdout)
                return result

            with patch.object(court_components, 'ROOT', root), \
                    patch.dict(os.environ, PYTHONUTF8='0', PYTHONIOENCODING='ascii'), \
                    patch.object(court_components.subprocess, 'run', side_effect=run_piped):
                court_components.packages(lock)
            self.assertEqual(output.getvalue().decode('utf-8').strip(), f'正在校验 {lock}')

    def test_encoding_error_is_not_reported_as_a_mirror_failure(self):
        from scripts import source_wheels
        error = UnicodeEncodeError('cp1252', '匿名测试', 0, 1, 'fixture')
        with patch.object(source_wheels, 'local_links', side_effect=error), \
                redirect_stderr(io.StringIO()) as log:
            self.assertEqual(source_pip_install.install_locked('python', ['-r', 'test.txt'], {}), 1)
        self.assertIn('编码', log.getvalue())
        self.assertNotIn('下载未完成', log.getvalue())
        self.assertNotIn('匿名测试', log.getvalue())

    def test_court_ocr_sample_requires_chinese_english_and_digits_without_system_fonts(self):
        from scripts.windows import court_components

        with patch.dict(sys.modules, tesserocr=SimpleNamespace()), \
                patch.object(court_components, 'language') as language, \
                patch.object(court_components.components, 'local_text') as read:
            read.return_value = '法 院 Stella 73025'
            self.assertIn('正常', court_components.ocr(False))
            self.assertEqual([c.args for c in language.call_args_list], [('chi_sim', False), ('eng', False)])
            self.assertTrue(read.call_args.args[0].startswith(b'\x89PNG\r\n\x1a\n'))
            for incomplete in ('Stella 73025', '法院 73025', '法院 Stella'):
                read.return_value = incomplete
                with self.subTest(incomplete=incomplete), self.assertRaises(RuntimeError):
                    court_components.ocr(False)

    def test_native_ocr_uses_managed_language_directory_below_chinese_checkout(self):
        from backend import windows_components

        sample = Path(__file__).resolve().parents[1] / 'scripts/windows/ocr-sample.png'
        engine = MagicMock()
        engine.PyTessBaseAPI.return_value.__enter__.return_value.GetUTF8Text.return_value = '法院 Stella 73025'
        # Image.open lazily imports native extensions. Only restore the engine,
        # leaving unrelated modules loaded for subsequent tests.
        if 'tesserocr' in sys.modules:
            self.addCleanup(sys.modules.__setitem__, 'tesserocr', sys.modules['tesserocr'])
        else:
            self.addCleanup(sys.modules.pop, 'tesserocr', None)
        sys.modules['tesserocr'] = engine
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / '原始 Stella'
            languages = root / '.venv' / 'stella-tessdata'
            languages.mkdir(parents=True)
            with patch.object(windows_components, 'TESSDATA', languages), \
                    patch.object(windows_components, 'sys', SimpleNamespace(platform='win32')):
                for cwd in (root, root.parent):
                    with patch.object(Path, 'cwd', return_value=cwd):
                        self.assertEqual(windows_components.local_text(sample.read_bytes()), '法院 Stella 73025')
                    path = engine.PyTessBaseAPI.call_args.kwargs['path']
                    self.assertEqual(cwd / path, languages)
                    if cwd == root:
                        self.assertTrue(path.isascii())
                    self.assertEqual(engine.PyTessBaseAPI.call_args.kwargs['lang'], 'chi_sim+eng')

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

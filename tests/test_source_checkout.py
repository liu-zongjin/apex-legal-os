from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import source_checkout


def git(*args):
    return subprocess.check_output(['git', *map(str, args)], stderr=subprocess.STDOUT, text=True).strip()


class SourceCheckoutTests(unittest.TestCase):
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
            candidate = source_checkout.prepare(versions, root, current, expected, official=str(remote), independent=True)
            self.assertEqual(git('-C', candidate, 'rev-parse', 'HEAD'), expected)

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

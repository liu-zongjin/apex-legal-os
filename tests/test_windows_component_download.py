import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from scripts.windows import component_downloads


class ComponentDownloadTests(unittest.TestCase):
    def test_retries_transient_error_and_replaces_partial_file(self):
        bad = MagicMock()
        bad.__enter__.return_value = bad
        bad.raise_for_status.side_effect = requests.ConnectionError('temporary')
        good = MagicMock()
        good.__enter__.return_value = good
        good.iter_content.return_value = [b'clean component']
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(component_downloads.requests, 'get', side_effect=[bad, good]) as get, \
                patch.object(component_downloads.time, 'sleep') as sleep:
            path = Path(directory) / 'download'
            path.write_bytes(b'partial old download')
            expected = hashlib.sha256(b'clean component').hexdigest()
            self.assertEqual(component_downloads.download('https://example.invalid/file', path, expected)['sha256'], expected)
            self.assertEqual(path.read_bytes(), b'clean component')
            self.assertEqual(get.call_count, 2)
            sleep.assert_called_once_with(2)


if __name__ == '__main__':
    unittest.main()

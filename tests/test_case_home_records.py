"""Exercise case-home lookups with anonymous records and no browser or database."""
from pathlib import Path
import shutil
import subprocess
import unittest


class CaseHomeRecordTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js required")
    def test_case_home_lookup_and_ranking(self):
        result = subprocess.run(
            ["node", "tests/case_home_records.js"],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

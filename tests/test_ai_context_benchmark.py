"""Exercise the CLI in a child process to isolate network and DB guards."""
import json
import subprocess
import sys
import unittest
from pathlib import Path


class ContextBenchmarkTests(unittest.TestCase):
    def test_offline_context_and_evidence_across_ask_routes(self):
        result = subprocess.run(
            [sys.executable, '-B', '-X', 'utf8', 'tests/benchmark_ai_context.py', '--json'],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, encoding='utf-8', timeout=90)
        if not result.stdout:
            self.fail(result.stderr[-1500:])
        report = json.loads(result.stdout)
        failures = [(c['route'], c['scenario'], c['failures']) for c in report['cases'] if c['failures']]
        self.assertEqual(result.returncode, 0, failures or result.stderr[-1500:])
        self.assertEqual(failures, [])
        self.assertEqual({c['route'] for c in report['cases']}, {'direct', 'file', 'combined', 'hub'})
        summary = report['summary']
        self.assertEqual(summary['answer_calls'], len(report['cases']))
        self.assertGreaterEqual(summary['input_checks']['unrelated_correction_absent']['passed'], 3)
        self.assertGreaterEqual(summary['output_checks']['overclaim_withdrawn']['passed'], 12)

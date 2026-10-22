"""Check threshold failures and fail-closed validation for Roadmap coverage."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / 'tools/scripts/check_coverage.py'
TARGET = 'tools/scripts/check-roadmap.py'


class CoverageGateTests(unittest.TestCase):
    def run_gate(self, data):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'coverage.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            return subprocess.run([sys.executable, str(GATE), str(path)], capture_output=True, text=True)

    @staticmethod
    def report(lines, branches):
        return {'files': {TARGET: {'summary': {
            'covered_lines': lines, 'num_statements': 100,
            'covered_branches': branches, 'num_branches': 100,
        }}}}

    def test_thresholds_are_independent_and_inclusive(self):
        for lines, branches, expected in [(50, 50, 0), (49, 100, 1), (100, 49, 1)]:
            with self.subTest(lines=lines, branches=branches):
                result = self.run_gate(self.report(lines, branches))
                self.assertEqual(expected, result.returncode, result.stderr)

    def test_missing_wrong_or_empty_data_cannot_pass(self):
        for data in [{}, {'files': {}}, {'files': {'other.py': {}}},
                     self.report(101, 50), self.report(50, True),
                     {'files': {TARGET: {'summary': {'covered_lines': 0, 'num_statements': 0,
                                                     'covered_branches': 0, 'num_branches': 0}}}}]:
            with self.subTest(data=data):
                self.assertNotEqual(0, self.run_gate(data).returncode)


if __name__ == '__main__':
    unittest.main()

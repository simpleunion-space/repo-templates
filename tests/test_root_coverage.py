#!/usr/bin/env python3
import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools/scripts/check_root_coverage.py"
SPEC = importlib.util.spec_from_file_location("check_root_coverage", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RootCoverageGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = {
            "totals": {
                "covered_lines": 50,
                "num_statements": 100,
                "covered_branches": 5,
                "num_branches": 10,
            }
        }

    def test_meets_independent_line_and_branch_thresholds(self) -> None:
        self.assertIn("lines 50.00%, branches 50.00%", MODULE.check_coverage(self.report, 50, 50))

    def test_line_threshold_fails_independently(self) -> None:
        self.report["totals"]["covered_lines"] = 49
        with self.assertRaisesRegex(ValueError, "required lines"):
            MODULE.check_coverage(self.report, 50, 50)

    def test_branch_threshold_fails_independently(self) -> None:
        self.report["totals"]["covered_branches"] = 4
        with self.assertRaisesRegex(ValueError, "required lines"):
            MODULE.check_coverage(self.report, 50, 50)

    def test_zero_branches_are_not_a_pass(self) -> None:
        self.report["totals"]["num_branches"] = 0
        with self.assertRaisesRegex(ValueError, "no branch coverage evidence"):
            MODULE.check_coverage(self.report, 50, 50)

    def test_invalid_count_is_rejected(self) -> None:
        self.report["totals"]["covered_lines"] = True
        with self.assertRaisesRegex(ValueError, "invalid covered_lines"):
            MODULE.check_coverage(self.report, 50, 50)


if __name__ == "__main__":
    unittest.main()

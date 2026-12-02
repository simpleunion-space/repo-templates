"""Discover unittest modules in nested project directories."""

import subprocess
import sys
import unittest
from pathlib import Path

NO_TESTS = 77
ALL_SKIPPED = 78


class CompletedCases(unittest.TextTestResult):
    completed = False

    def addSuccess(self, test):
        self.completed = True
        super().addSuccess(test)

    def addExpectedFailure(self, test, err):
        self.completed = True
        super().addExpectedFailure(test, err)

    def addSubTest(self, test, subtest, err):
        if err is None:
            self.completed = True
        super().addSubTest(test, subtest, err)


def run_module(path):
    root = path.parent
    names = [path.stem]
    while (root / "__init__.py").is_file():
        names.insert(0, root.name)
        root = root.parent
    sys.path[:0] = [str(root), str(path.parent), str(Path.cwd())]
    suite = unittest.defaultTestLoader.loadTestsFromName(".".join(names))
    result = unittest.TextTestRunner(resultclass=CompletedCases).run(suite)
    if not result.wasSuccessful():
        return 1
    if result.completed:
        return 0
    return ALL_SKIPPED if result.skipped else NO_TESTS


def run_project_tests(*, env=None):
    modules = sorted(path for path in Path("tests").rglob("test_*.py") if path.is_file())
    if not modules:
        return False
    outcomes = set()
    for path in modules:
        completed = subprocess.run(
            [sys.executable, __file__, str(path.resolve())],
            env=env,
            check=False,
        )
        if completed.returncode not in {0, NO_TESTS, ALL_SKIPPED}:
            completed.check_returncode()
        outcomes.add(completed.returncode)
    if 0 not in outcomes:
        if ALL_SKIPPED in outcomes:
            raise SystemExit("Found unittest cases under tests, but all cases were skipped.")
        raise SystemExit("Found test_*.py files under tests, but unittest collected no tests.")
    return True


if __name__ == "__main__":
    raise SystemExit(run_module(Path(sys.argv[1])))

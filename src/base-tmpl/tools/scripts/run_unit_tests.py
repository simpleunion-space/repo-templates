"""Discover unittest modules in nested project directories."""

import subprocess
import sys
import unittest
from pathlib import Path

from template_paths import local_path

NO_TESTS = 77
ALL_SKIPPED = 78


class CompletedCases(unittest.TextTestResult):
    completed = False

    def addSuccess(self, test):
        self.completed = True
        super().addSuccess(test)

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
    return ALL_SKIPPED if result.skipped or result.expectedFailures else NO_TESTS


def run_project_tests(*, env=None, invoke=None):
    modules = sorted(
        path for path in Path("tests").rglob("test_*.py")
        if not local_path(path) and path.is_file()
    )
    if not modules:
        return False
    for path in modules:
        command = [__file__, str(path.resolve())]
        completed = (
            invoke(command) if invoke
            else subprocess.run([sys.executable, *command], env=env, check=False)
        )
        if completed.returncode == ALL_SKIPPED:
            raise SystemExit(
                f"No passing unittest cases in {path}: all cases were skipped or expected failures."
            )
        if completed.returncode == NO_TESTS:
            raise SystemExit(f"Found test module {path}, but unittest collected no tests.")
        completed.check_returncode()
    return True


if __name__ == "__main__":
    raise SystemExit(run_module(Path(sys.argv[1])))

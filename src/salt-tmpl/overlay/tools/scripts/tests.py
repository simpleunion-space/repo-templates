"""Run optional Python unit tests and lint the Salt states and pillars."""

import subprocess
from pathlib import Path

from run_unit_tests import NO_TESTS, run_project_tests


if __name__ == "__main__":
    ran_tests = run_project_tests()
    if not ran_tests:
        print("No Python unit tests found under tests; skipping unittest.")
    files = sorted(
        path.as_posix()
        for folder in ("src/states", "src/pillar")
        for path in Path(folder).rglob("*.sls")
        if path.is_file()
    )
    if files:
        raise SystemExit(subprocess.run(["salt-lint", *files], check=False).returncode)
    print("No .sls files found under src/states or src/pillar; skipping salt-lint.")
    raise SystemExit(0 if ran_tests else NO_TESTS)

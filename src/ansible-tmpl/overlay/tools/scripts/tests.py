"""Run optional Python unit tests and lint the Ansible sources."""

import subprocess
from pathlib import Path

from run_unit_tests import NO_TESTS, run_project_tests


if __name__ == "__main__":
    ran_tests = run_project_tests()
    if not ran_tests:
        print("No Python unit tests found under tests; skipping unittest.")
    if any(path.suffix.casefold() in {".yml", ".yaml"} and path.is_file() for path in Path("src").rglob("*")):
        raise SystemExit(subprocess.run(["ansible-lint", "--offline", "src"], check=False).returncode)
    print("No YAML files found under src; skipping ansible-lint.")
    raise SystemExit(0 if ran_tests else NO_TESTS)

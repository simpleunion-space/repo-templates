"""Run optional Python unit tests and lint the Salt states."""

import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    if any(path.is_file() for path in Path("tests").rglob("test_*.py")):
        subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
            check=True,
        )
    else:
        print("No Python unit tests found under tests; skipping unittest.")
    raise SystemExit(subprocess.run(["salt-lint", "src/states"], check=False).returncode)

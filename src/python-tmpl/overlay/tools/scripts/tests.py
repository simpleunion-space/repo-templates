"""Lint, install and test Python components with the repository coverage policy."""

import subprocess
import sys
from pathlib import Path


def main():
    subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--ignore", "EXE002", "src", "tests"], check=True
    )
    subprocess.run([sys.executable, "-m", "ruff", "format", "--check", "src", "tests"], check=True)
    for project in sorted(Path("src").glob("*/pyproject.toml")):
        if project.is_file():
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--no-cache-dir",
                    "--editable",
                    str(project.parent),
                ],
                check=True,
            )
    if any(path.is_file() for path in Path("tests").rglob("test_*.py")):
        subprocess.run([sys.executable, "tools/coverage/run.py"], check=True)
    elif any(path.is_file() for path in Path("src").rglob("*.py")):
        raise SystemExit("Coverage failed: Python sources exist but no test files were selected.")
    else:
        print("Coverage N/A: the Python foundation contains no Python source.")


if __name__ == "__main__":
    main()

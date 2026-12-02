"""Lint, install and test Python components with the repository coverage policy."""

import subprocess
import sys
from pathlib import Path


def main():
    subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--ignore", "EXE002", "src", "tests"], check=True
    )
    subprocess.run([sys.executable, "-m", "ruff", "format", "--check", "src", "tests"], check=True)
    projects = sorted(path.parent for path in Path("src").glob("*/pyproject.toml") if path.is_file())
    if projects:
        editable = [arg for project in projects for arg in ("--editable", str(project))]
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-cache-dir", *editable], check=True
        )
    if any(path.is_file() for path in Path("tests").rglob("test_*.py")):
        subprocess.run([sys.executable, "tools/coverage/run.py"], check=True)
    elif any(path.is_file() for path in Path("src").rglob("*.py")):
        raise SystemExit("Coverage failed: Python sources exist but no test files were selected.")
    else:
        print("Coverage N/A: the Python foundation contains no Python source.")
        return 77


if __name__ == "__main__":
    raise SystemExit(main())

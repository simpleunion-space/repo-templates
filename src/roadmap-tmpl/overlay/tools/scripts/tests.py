"""Run the Roadmap unittest suite and enforce line and branch coverage."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def main():
    scratch = Path(os.environ.get("TMPDIR", ".tmp"))
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=scratch, prefix="roadmap-coverage-") as temporary:
        run_dir = Path(temporary).resolve()
        report = str(run_dir / "coverage.json")
        env = {**os.environ, "COVERAGE_FILE": str(run_dir / ".coverage")}
        commands = [
            [
                "-m",
                "coverage",
                "run",
                "--branch",
                "--include=*/tools/scripts/check-roadmap.py",
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
                "-p",
                "test_*.py",
            ],
            ["-m", "coverage", "report", "-m"],
            ["-m", "coverage", "json", "-o", report],
            ["tools/scripts/check_coverage.py", report],
            ["tools/scripts/check-roadmap.py"],
        ]
        for command in commands:
            result = subprocess.run([sys.executable, *command], env=env, check=False)
            if result.returncode:
                return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

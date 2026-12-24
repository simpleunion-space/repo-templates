"""Run the Roadmap unittest suite and enforce line and branch coverage."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import mkdtemp

from run_unit_tests import run_project_tests


def main():
    scratch = Path(".tmp")
    scratch.mkdir(exist_ok=True)
    run_dir = Path(mkdtemp(dir=scratch, prefix="roadmap-coverage-"))
    report = str(run_dir / "coverage.json")
    env = {**os.environ, "COVERAGE_FILE": str(run_dir / ".coverage")}
    commands = [
        ["-m", "coverage", "report", "-m"],
        ["-m", "coverage", "json", "-o", report],
        ["tools/scripts/check_coverage.py", report],
        ["tools/scripts/check-roadmap.py"],
    ]
    print(f"Roadmap test evidence: {run_dir}", flush=True)
    with (run_dir / "check.log").open("w", encoding="utf-8") as log:
        def execute(command):
            log.write("+ " + " ".join(command) + "\n")
            result = subprocess.run(
                [sys.executable, *command], env=env, check=False,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace",
            )
            print(result.stdout, end="", flush=True)
            log.write(result.stdout)
            log.flush()
            return result

        def measured(args):
            return execute([
                "-m", "coverage", "run", "--append", "--branch",
                "--include=*/tools/scripts/check-roadmap.py", *args,
            ])

        try:
            if not run_project_tests(invoke=measured):
                raise SystemExit("Roadmap requires tests under tests/.")
        except subprocess.CalledProcessError as error:
            return error.returncode
        for command in commands:
            result = execute(command)
            if result.returncode:
                return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Verify formatting, build the solution, and run .NET tests with coverage."""

import subprocess
import sys

if __name__ == "__main__":
    raise SystemExit(
        subprocess.run(
            [sys.executable, "tools/coverage/run.py", "--solution", "{{PRJ_NAME}}.slnx"],
            check=False,
        ).returncode
    )

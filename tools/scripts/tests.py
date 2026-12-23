"""Run catalog tests, the coverage gate, and static checks."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path


def python(*args, **options):
    subprocess.run([sys.executable, *args], check=True, **options)


def main():
    Path(".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="catalog-tests-", dir=".tmp") as directory:
        scratch = Path(directory).resolve()
        env = {
            **os.environ,
            "COVERAGE_FILE": str(scratch / ".coverage"),
            "RUFF_CACHE_DIR": str(scratch / "ruff"),
        }
        report = scratch / "coverage.json"
        python(
            "-m",
            "coverage",
            "run",
            "--branch",
            "--source=tools",
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
            "-p",
            "test_*.py",
            env=env,
        )
        python("-m", "coverage", "json", "-o", report, env=env)
        python(
            "tools/scripts/check_root_coverage.py",
            report,
            "--min-lines",
            "50",
            "--min-branches",
            "50",
        )
        files = sorted(
            path
            for root in (".github", ".gitverse", "docs", "tools", "src")
            for path in Path(root).rglob("*")
            if path.suffix in {".yaml", ".yml"}
            and not ("fragments" in path.parts and path.name.startswith("compose-"))
        )
        python("-m", "yamllint", "-c", ".yamllint", *files, env=env)
        python("-m", "ruff", "check", "tests", "tools", env=env)
        python("-m", "ruff", "format", "--check", "tests", "tools", env=env)
        profile_tools = sorted(
            path
            for path in Path("src").rglob("*.py")
            if any(
                folder.name in {"scripts", "coverage"} and folder.parent.name == "tools"
                for folder in path.parents
            )
        )
        python(
            "-m",
            "ruff",
            "check",
            "--config",
            "pyproject.toml",
            "--select",
            "E9,F63,F7,F82,EXE001",
            *profile_tools,
            env=env,
        )


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

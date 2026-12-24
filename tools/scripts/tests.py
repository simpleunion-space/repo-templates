"""Run catalog tests, the coverage gate, and static checks."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from tools.checks.check_progress import evidence_directory
from tools.checks.check_root_coverage import coverage_percentages
from tools.scripts.template_paths import checked_path


def python(*args, **options):
    subprocess.run([sys.executable, *args], check=True, **options)


def catalog_coverage(env):
    root = Path.cwd()
    area = evidence_directory(root, env)
    if area == root:
        output = checked_path(root, ("reports", "logs"))
        summary = "coverage.md"
    else:
        output = checked_path(area, ("reports", "catalog-coverage", uuid4().hex[:12]))
        summary = "report.md"
    output.mkdir(parents=True, exist_ok=True)
    evidence = checked_path(output, (summary,))
    report = checked_path(output, ("coverage.json",))
    status = "FAIL"
    details = []
    try:
        try:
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
        finally:
            original = sys.exc_info()[1]
            try:
                python("-m", "coverage", "json", "-o", report, env=env)
                data = json.loads(report.read_text(encoding="utf-8"))
                lines, branches = coverage_percentages(data)
                details = [
                    f"Lines: {lines:.2f}%",
                    f"Branches: {branches:.2f}%",
                    "",
                    "| Module | Lines | Branches |",
                    "| --- | ---: | ---: |",
                ]
                for name, file in sorted(data["files"].items()):
                    summary = file["summary"]
                    line_total = summary["num_statements"]
                    branch_total = summary["num_branches"]
                    line_text = (
                        f"{100 * summary['covered_lines'] / line_total:.2f}%"
                        if line_total
                        else "N/A"
                    )
                    branch_text = (
                        f"{100 * summary['covered_branches'] / branch_total:.2f}%"
                        if branch_total
                        else "N/A"
                    )
                    details.append(f"| {name} | {line_text} | {branch_text} |")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                if original is None:
                    raise
                print(f"Coverage report unavailable: {error}", file=sys.stderr)
        python(
            "tools/checks/check_root_coverage.py",
            report,
            "--min-lines",
            "50",
            "--min-branches",
            "50",
        )
        status = "PASS"
    finally:
        original_error = sys.exc_info()[1]
        try:
            evidence.write_text(
                "\n".join(
                    [
                        "# Catalog Python coverage",
                        "",
                        f"Status: **{status}**",
                        "",
                        f"Technical report: `{report.relative_to(root).as_posix()}`",
                        "",
                        *details,
                        "",
                    ]
                ),
                encoding="utf-8",
            )
        except OSError as error:
            if original_error is None:
                raise
            print(f"Could not save coverage report: {error}", file=sys.stderr)


def main():
    Path("builds/tmp/tests").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="catalog-tests-", dir="builds/tmp/tests") as directory:
        scratch = Path(directory).resolve()
        env = {
            **os.environ,
            "COVERAGE_FILE": str(scratch / ".coverage"),
            "RUFF_CACHE_DIR": str(scratch / "ruff"),
        }
        catalog_coverage(env)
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

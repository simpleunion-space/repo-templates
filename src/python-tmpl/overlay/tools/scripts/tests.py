"""Lint, test installed Python artifacts, then measure source coverage."""

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from build import build_distributions


def clean_environment(scratch):
    excluded = {
        "PYTHONPATH",
        "PYTHONHOME",
        "VIRTUAL_ENV",
        "PYTEST_ADDOPTS",
        "PYTEST_PLUGINS",
        "PIP_TARGET",
        "PIP_PREFIX",
        "PIP_USER",
        "PIP_NO_DEPS",
    }
    return {
        **{key: value for key, value in os.environ.items() if key.upper() not in excluded},
        "TMPDIR": str(scratch),
        "TMP": str(scratch),
        "TEMP": str(scratch),
        "PIP_CACHE_DIR": str(scratch.parent / "pip-cache"),
    }


def test_installation(root, scratch, name, artifacts, dependencies):
    """Use a distinct virtual environment and test copy for each artifact format."""
    workspace = scratch / name
    workspace.mkdir()
    environment = clean_environment(workspace)
    venv = workspace / "venv"
    subprocess.run(
        [sys.executable, "-m", "venv", str(venv)], cwd=workspace, env=environment, check=True
    )
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    shutil.copytree(
        root / "tests",
        workspace / "tests",
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"),
    )
    shutil.copyfile(root / "pyproject.toml", workspace / "pyproject.toml")
    shutil.copyfile(root / "tools/coverage/pytest_plugin.py", workspace / "package_test_policy.py")
    print(f"Installing and testing {name}: {[path.name for path in artifacts]}", flush=True)
    subprocess.run(
        [str(python), "-m", "pip", "install", *dependencies, *map(str, artifacts)],
        cwd=workspace,
        env=environment,
        check=True,
    )
    subprocess.run([str(python), "-m", "pip", "check"], cwd=workspace, env=environment, check=True)
    subprocess.run(
        [
            str(python),
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-p",
            "package_test_policy",
            "--import-mode=importlib",
            "--basetemp",
            str(workspace / "pytest"),
            "tests",
        ],
        cwd=workspace,
        env=environment,
        check=True,
    )


def verify_packages(projects):
    root = Path.cwd().resolve()
    dependencies = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))[
        "dependency-groups"
    ]["dev"]
    directory = root / ".tmp/python-package-scratch"
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="python-packages-", dir=directory) as temporary:
        scratch = Path(temporary)
        wheels, sources = [], []
        for project in projects:
            output = scratch / "artifacts" / project.name
            output.mkdir(parents=True)
            build_distributions(project, output)
            wheel = list(output.glob("*.whl"))
            source = list(output.glob("*.tar.gz"))
            if (
                len(wheel) != 1
                or len(source) != 1
                or not all(path.stat().st_size for path in wheel + source)
            ):
                raise ValueError(f"Expected one nonempty wheel and sdist for {project}")
            wheels.extend(wheel)
            sources.extend(source)
        for name, artifacts in (("wheels", wheels), ("sdists", sources)):
            test_installation(root, scratch, name, artifacts, dependencies)


def main():
    subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--ignore", "EXE002", "src", "tests"], check=True
    )
    subprocess.run([sys.executable, "-m", "ruff", "format", "--check", "src", "tests"], check=True)
    projects = sorted(
        path.parent for path in Path("src").glob("*/pyproject.toml") if path.is_file()
    )
    has_tests = any(path.is_file() for path in Path("tests").rglob("test_*.py"))
    if projects:
        if not has_tests:
            raise SystemExit(
                "Package checks failed: Python components exist but no test files were selected."
            )
        verify_packages(projects)
        editable = [arg for project in projects for arg in ("--editable", str(project))]
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-cache-dir", *editable], check=True
        )
    if has_tests:
        subprocess.run([sys.executable, "tools/coverage/run.py"], check=True)
    elif any(path.is_file() for path in Path("src").rglob("*.py")):
        raise SystemExit("Coverage failed: Python sources exist but no test files were selected.")
    else:
        print("Coverage N/A: the Python foundation contains no Python source.")
        return 77


if __name__ == "__main__":
    raise SystemExit(main())

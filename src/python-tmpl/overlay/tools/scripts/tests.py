"""Lint, test installed Python artifacts, then measure source coverage."""

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from build import build_distributions
from build_inputs import copy_inputs
from package_metadata import (
    component_profiles,
    generation,
    read_artifact,
    read_component,
    verify_package_selection,
)
from template_paths import checked_path


def clean_environment(scratch):
    excluded = {
        "PYTHONPATH",
        "PYTHONHOME",
        "PYTHONUSERBASE",
        "VIRTUAL_ENV",
        "PYTEST_ADDOPTS",
        "PYTEST_PLUGINS",
        "PIP_TARGET",
        "PIP_PREFIX",
        "PIP_USER",
        "PIP_NO_DEPS",
        "PIP_CONSTRAINT",
    }
    return {
        **{key: value for key, value in os.environ.items() if key.upper() not in excluded},
        "TMPDIR": str(scratch),
        "TMP": str(scratch),
        "TEMP": str(scratch),
        "PIP_CACHE_DIR": str(scratch.parent / "pip-cache"),
    }


SMOKE = """\
import importlib
import importlib.util
import os
import subprocess
import sys

profile, *modules = sys.argv[1:]
loaded = [importlib.import_module(name) for name in modules]
if profile in {'python-cliapp', 'python-workerapp'}:
    runners = [
        module.__name__ for module in loaded
        if hasattr(module, '__path__') and importlib.util.find_spec(module.__name__ + '.__main__')
    ]
    if not runners:
        raise RuntimeError(f'{profile} has no executable package')
    for name in runners:
        if profile == 'python-cliapp':
            subprocess.run([sys.executable, '-m', name], check=True, timeout=30)
        else:
            importlib.import_module(name + '.__main__')
elif profile in {'python-apiapp', 'python-webapp'}:
    applications = [
        module.__name__ for module in loaded
        if hasattr(module, '__path__') and importlib.util.find_spec(module.__name__ + '.settings')
    ]
    if len(applications) != 1:
        raise RuntimeError(f'{profile} must contain one Django application')
    name = applications[0]
    os.environ['DJANGO_SETTINGS_MODULE'] = name + '.settings'
    import django
    django.setup()
    from django.test import Client
    response = Client(HTTP_HOST='127.0.0.1').get('/health')
    if response.status_code != 200 or not response.content:
        raise RuntimeError(f'{name} health check failed: HTTP {response.status_code}')
    if profile == 'python-webapp':
        response = Client(HTTP_HOST='127.0.0.1').get('/')
        if response.status_code != 200 or not response.content:
            raise RuntimeError(f'{name} page check failed: HTTP {response.status_code}')
"""


def import_modules(project):
    modules = sorted(
        {
            item.stem
            for item in (project / "src").iterdir()
            if item.stem.isidentifier()
            and (
                (item.is_dir() and (item / "__init__.py").is_file())
                or (item.is_file() and item.suffix == ".py")
            )
        }
    )
    if not modules:
        raise ValueError(f"No importable Python modules found for {project}")
    return modules


def test_installation(
    root, scratch, workspace, project, profile, artifact, dependencies, repository, constraints
):
    """Install one artifact and exercise its declared runtime before test dependencies."""
    environment = clean_environment(workspace)
    environment["PIP_CACHE_DIR"] = str(scratch / "pip-cache")
    venv = workspace / "venv"
    subprocess.run(
        [sys.executable, "-m", "venv", str(venv)], cwd=workspace, env=environment, check=True
    )
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    copy_inputs(root / "tests", workspace / "tests")
    shutil.copyfile(root / "pyproject.toml", workspace / "pyproject.toml")
    shutil.copyfile(root / "tools/coverage/pytest_plugin.py", workspace / "package_test_policy.py")
    print(f"Installing and testing {artifact.name} in isolation", flush=True)
    subprocess.run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--find-links",
            str(repository),
            "--constraint",
            str(constraints),
            str(artifact),
        ],
        cwd=workspace,
        env=environment,
        check=True,
    )
    subprocess.run([str(python), "-m", "pip", "check"], cwd=workspace, env=environment, check=True)
    subprocess.run(
        [str(python), "-c", SMOKE, profile, *import_modules(project)],
        cwd=workspace,
        env=environment,
        check=True,
    )
    subprocess.run(
        [str(python), "-m", "pip", "install", *dependencies],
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
            f"tests/{project.name}",
        ],
        cwd=workspace,
        env=environment,
        check=True,
    )


def verify_packages(projects):
    root = Path.cwd().resolve()
    settings = generation(root)
    profiles = component_profiles(settings)
    selected = settings["versions"]["PythonVersion"]
    packages = {
        project.name: read_component(project / "pyproject.toml", selected)[0]
        for project in projects
    }
    verify_package_selection(packages, profiles)
    dependencies = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))[
        "dependency-groups"
    ]["dev"]
    directory = checked_path(root, (".tmp", "python-package-scratch"))
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="python-packages-", dir=directory) as temporary:
        scratch = Path(temporary)
        artifacts = {"wheels": {}, "sdists": {}}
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
            artifacts["wheels"][project.name] = wheel[0]
            artifacts["sdists"][project.name] = source[0]
        for name, paths in artifacts.items():
            published = {component: read_artifact(path) for component, path in paths.items()}
            verify_package_selection(published, profiles)
            repository = scratch / name
            repository.mkdir()
            links = {}
            for component, path in paths.items():
                target = repository / path.name
                if target.exists():
                    raise ValueError(f"Duplicate Python artifact name: {target.name}")
                shutil.copyfile(path, target)
                links[component] = target
            for project in projects:
                component = project.name
                with tempfile.TemporaryDirectory(
                    prefix=f"{component}-", dir=repository
                ) as temporary:
                    workspace = Path(temporary).resolve()
                    constraints = workspace / "local-packages.txt"
                    # Constraints bind declared local dependencies to this exact
                    # format without installing undeclared components or using an index copy.
                    constraints.write_text(
                        "".join(
                            f"{published[other].name} @ {path.resolve().as_uri()}\n"
                            for other, path in links.items()
                            if other != component
                        ),
                        encoding="utf-8",
                    )
                    test_installation(
                        root,
                        scratch,
                        workspace,
                        project,
                        profiles.get(component, "python"),
                        links[component],
                        dependencies,
                        repository,
                        constraints,
                    )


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

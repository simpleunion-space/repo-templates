"""Verify the template contract, tests and packaging metadata of Python components."""

import re
import sys
import tomllib
from pathlib import Path, PureWindowsPath

from package_metadata import (
    component_profiles,
    generation,
    read_component,
    verify_package_selection,
    versioned_requirements,
)
from packaging.version import Version
from verify_template import verify


def verify_component(config, minimum):
    component = config.parent.resolve()
    if not (Path("tests") / config.parent.name).is_dir():
        raise ValueError(f"Python component is missing tests: {config.parent.name}")
    package, metadata = read_component(config, minimum)
    installed = Version(".".join(map(str, sys.version_info[:3])))
    if not package.python.contains(installed, prereleases=True):
        raise ValueError(
            f"project.requires-python does not allow the interpreter {installed}: {config}"
        )
    if "readme" not in metadata:
        return package
    readme = metadata["readme"]
    if isinstance(readme, dict):
        if "file" not in readme and isinstance(readme.get("text"), str):
            return package
        readme = readme.get("file")
    if not isinstance(readme, str) or not readme.strip() or PureWindowsPath(readme).anchor:
        raise ValueError(f"Invalid project.readme path in {config}")
    path = Path(readme)
    target = (component / path).resolve()
    if path.is_absolute() or not target.is_relative_to(component) or not target.is_file():
        raise ValueError(
            f"Python component readme is missing or outside its directory: {readme} ({config})"
        )
    return package


def verify_versions(root, selected):
    expected = Version(selected)
    installed = Version(".".join(map(str, sys.version_info[:3])))
    if installed < expected or installed.release[:2] != expected.release[:2]:
        raise ValueError(
            f"Python interpreter {installed} does not match the selected environment {selected}"
        )
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    for group, requirements in config.get("dependency-groups", {}).items():
        versioned_requirements(requirements, f"dependency-groups.{group}")
    target = f"py{expected.major}{expected.minor}"
    if config.get("tool", {}).get("ruff", {}).get("target-version") != target:
        raise ValueError(f"Ruff target must match the selected Python version: {target}")
    for dockerfile in (root / "tools/docker").glob("Dockerfile*"):
        source = dockerfile.read_text(encoding="utf-8")
        for image in re.findall(r"(?im)^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", source):
            repository, _, tag = image.partition(":")
            if repository not in {"python", "docker.io/library/python", "docker.io/python"}:
                continue
            match = re.fullmatch(r"(\d+\.\d+(?:\.\d+)?)(?:-[A-Za-z0-9_.-]+)?", tag)
            if not match or match.group(1) != selected:
                raise ValueError(
                    f"Python image version differs from templates.json in {dockerfile}: {image}"
                )


if __name__ == "__main__":
    try:
        verify()
        root = Path.cwd()
        settings = generation(root)
        selected = settings["versions"]["PythonVersion"]
        verify_versions(root, selected)
        packages = {
            project.parent.name: verify_component(project, selected)
            for project in sorted(Path("src").glob("*/pyproject.toml"))
            if project.is_file()
        }
        verify_package_selection(packages, component_profiles(settings))
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise SystemExit(str(error)) from None

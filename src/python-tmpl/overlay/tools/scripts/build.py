"""Build wheels and source distributions for the selected Python components."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from build_inputs import copy_inputs
from build_output import staged_build
from package_metadata import (
    compare_artifact,
    component_profiles,
    generation,
    read_artifact,
    read_component,
    verify_package_selection,
)
from template_paths import checked_path


def build_distributions(project, output):
    root = Path.cwd()
    selected = generation(root)["versions"]["PythonVersion"]
    expected, _ = read_component(project / "pyproject.toml", selected)
    scratch = checked_path(root, (".tmp",))
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="package-input-", dir=scratch) as temporary:
        source = Path(temporary).resolve() / project.name
        copy_inputs(
            project,
            source,
            exclude=lambda path: path.parts[0].casefold() in {"dist", "build", "builds"},
        )
        subprocess.run(
            [sys.executable, "-m", "build", str(source), "--outdir", str(output.resolve())],
            check=True,
        )
    wheels, sources = list(output.glob("*.whl")), list(output.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sources) != 1:
        raise ValueError(f"Expected one wheel and one sdist for {project}")
    metadata = [read_artifact(artifact) for artifact in wheels + sources]
    for artifact, actual in zip(wheels + sources, metadata, strict=True):
        compare_artifact(expected, actual, artifact)
    if metadata[0] != metadata[1]:
        raise ValueError(f"Wheel and sdist metadata differ for {project}")


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    projects = sorted(path for path in Path("src").glob("*/pyproject.toml") if path.is_file())
    if not projects:
        print("No Python components were selected.")
        return 77
    settings = generation(Path.cwd())
    selected = settings["versions"]["PythonVersion"]
    packages = {project.parent.name: read_component(project, selected)[0] for project in projects}
    verify_package_selection(packages, component_profiles(settings))
    for project in projects:
        output = (
            Path(os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds"))
            / project.parent.name
            / configuration.lower()
        )
        with staged_build(output) as staging:
            build_distributions(project.parent, staging)


if __name__ == "__main__":
    raise SystemExit(main())

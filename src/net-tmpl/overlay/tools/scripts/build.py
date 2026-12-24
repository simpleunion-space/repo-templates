"""Restore the .NET solution and build each source component."""

import json
import os
import subprocess
from pathlib import Path, PurePosixPath

from build_output import staged_build
from dotnet_solution import solution_configurations, solution_projects


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    solution = "{{PRJ_NAME}}.slnx"
    declared = solution_projects(solution)
    selected = solution_configurations(solution, declared, configuration)
    components = {}
    for project in selected:
        if project.parts[0] == "src":
            components.setdefault(project.parts[1], []).append(project)
    if not components:
        if not declared:
            from dotnet_solution import PROJECT_SUFFIXES
            from template_paths import required_source_paths

            receipt = json.loads(Path("templates.json").read_text(encoding="utf-8"))
            declared = sorted(required_source_paths(receipt["contract"]["pathRequirements"], PROJECT_SUFFIXES))
        if declared:
            paths = ", ".join(project.as_posix() for project in declared)
            raise ValueError(f"No source projects are enabled in {configuration}: {paths}")
        print("This .NET foundation has no selected components to build.")
        return 77
    if len({component.casefold() for component in components}) != len(components):
        raise ValueError(".NET component output directories collide by case.")
    destinations = {}
    for component, projects in components.items():
        prefix = PurePosixPath("src") / component
        paths = {project: project.relative_to(prefix) for project in projects}
        if len(projects) > 1:
            # Project files are leaves in the source tree. Using their relative
            # paths (including extensions) keeps their outputs disjoint even if
            # two projects produce identically named assemblies.
            folded = {path.as_posix().casefold() for path in paths.values()}
            if len(folded) != len(paths) or any(
                parent.as_posix().casefold() in folded
                for path in paths.values()
                for parent in path.parents
            ):
                raise ValueError(f".NET project output directories collide in {component}.")
            destinations.update(paths)
        else:
            destinations[projects[0]] = PurePosixPath()
    subprocess.run(["dotnet", "restore", solution, f"-p:Configuration={configuration}"], check=True)
    output_root = Path(os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds"))
    for component, projects in sorted(components.items()):
        output = output_root / component / configuration.lower()
        with staged_build(output) as staging:
            for project in projects:
                project_configuration, platform = selected[project]
                target = staging / destinations[project]
                target.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    [
                        "dotnet",
                        "build",
                        project.as_posix(),
                        "--configuration",
                        project_configuration,
                        f"-p:Platform={platform}",
                        "--no-restore",
                        "--output",
                        str(target),
                    ],
                    check=True,
                )
                if not any(path.is_file() for path in target.rglob("*")):
                    raise ValueError(f".NET build produced no artifacts for {project}.")


if __name__ == "__main__":
    raise SystemExit(main())

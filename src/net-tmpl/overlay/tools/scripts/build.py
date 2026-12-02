"""Restore the .NET solution and build each source component."""

import os
import subprocess
from pathlib import Path

from build_output import staged_build
from dotnet_solution import solution_configurations, solution_projects


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    solution = "{{PRJ_NAME}}.slnx"
    selected = solution_configurations(solution, solution_projects(solution), configuration)
    components = {}
    for project in selected:
        if project.parts[0] == "src":
            components.setdefault(project.parts[1], []).append(project)
    if not components:
        print("This .NET foundation has no selected components to build.")
        return 77
    subprocess.run(["dotnet", "restore", solution, f"-p:Configuration={configuration}"], check=True)
    output_root = Path(os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds"))
    for component, projects in sorted(components.items()):
        output = output_root / component / configuration.lower()
        with staged_build(output) as staging:
            for project in projects:
                project_configuration, platform = selected[project]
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
                        str(staging),
                    ],
                    check=True,
                )


if __name__ == "__main__":
    raise SystemExit(main())

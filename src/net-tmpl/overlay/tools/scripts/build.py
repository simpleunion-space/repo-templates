"""Restore the .NET solution and build each source component."""

import os
import subprocess
from pathlib import Path


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    source = Path("src")
    projects = sorted(
        path
        for path in source.rglob("*.csproj")
        if not {"bin", "obj"}.intersection(path.relative_to(source).parts[:-1])
    )
    if not projects:
        print("This .NET foundation has no selected components to build.")
        return
    subprocess.run(["dotnet", "restore", "{{PRJ_NAME}}.slnx"], check=True)
    output_root = Path(os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds"))
    for project in projects:
        component = project.relative_to(source).parts[0]
        output = output_root / component / configuration.lower()
        output.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "dotnet",
                "build",
                str(project),
                "--configuration",
                configuration,
                "--no-restore",
                "--output",
                str(output),
            ],
            check=True,
        )


if __name__ == "__main__":
    main()

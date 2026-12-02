"""Check the template contract, solution, and shared .NET configuration."""

import subprocess
from pathlib import Path

from dotnet_solution import PROJECT_SUFFIXES, dotnet_artifact_path, read_xml, solution_projects
from template_paths import required_source_paths
from verify_template import verify

if __name__ == "__main__":
    expected = required_source_paths(verify(exclude=dotnet_artifact_path), PROJECT_SUFFIXES)
    if missing := expected - set(solution_projects("{{PRJ_NAME}}.slnx")):
        paths = ", ".join(sorted(path.as_posix() for path in missing))
        raise SystemExit(f"Required component projects are missing from the solution: {paths}")
    for name in ("Directory.Build.props", "Directory.Packages.props"):
        read_xml(Path(name), "Project")
    subprocess.run(["dotnet", "--version"], check=True)

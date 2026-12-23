"""Check the template contract, solution, and shared .NET configuration."""

import json
import subprocess
from pathlib import Path

from dotnet_solution import PROJECT_SUFFIXES, dotnet_artifact_path, read_xml, solution_projects
from template_paths import required_source_paths
from template_receipt import normalized_receipt
from verify_template import verify


def verify_versions(root):
    receipt = normalized_receipt(json.loads((root / "templates.json").read_text(encoding="utf-8")))
    versions = receipt["generation"]["versions"]
    document = json.loads((root / "global.json").read_text(encoding="utf-8"))
    sdk = document.get("sdk") if isinstance(document, dict) else None
    if not isinstance(sdk, dict) or sdk.get("version") != versions["DotnetSdkVersion"]:
        raise ValueError(
            "global.json SDK version differs from generation.versions.DotnetSdkVersion"
        )
    props = read_xml(root / "Directory.Build.props", "Project")
    # Check the repository default. Individual projects may override it.
    defaults = [
        (node.text or "").strip()
        for group in props
        if group.tag.rsplit("}", 1)[-1] == "PropertyGroup" and not group.get("Condition")
        for node in group
        if node.tag.rsplit("}", 1)[-1] == "TargetFramework" and not node.get("Condition")
    ]
    if not defaults or defaults[-1] != versions["TargetFramework"]:
        raise ValueError(
            "Directory.Build.props default TargetFramework differs from templates.json"
        )


if __name__ == "__main__":
    try:
        expected = required_source_paths(verify(exclude=dotnet_artifact_path), PROJECT_SUFFIXES)
        if missing := expected - set(solution_projects("{{PRJ_NAME}}.slnx")):
            paths = ", ".join(sorted(path.as_posix() for path in missing))
            raise ValueError(f"Required component projects are missing from the solution: {paths}")
        verify_versions(Path.cwd())
        read_xml(Path("Directory.Packages.props"), "Project")
        subprocess.run(["dotnet", "--version"], check=True)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise SystemExit(str(error)) from None

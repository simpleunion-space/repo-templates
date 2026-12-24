"""Check the template contract, solution, and shared .NET configuration."""

import json
import re
import subprocess
from pathlib import Path

from dotnet_solution import PROJECT_SUFFIXES, dotnet_artifact_path, read_xml, solution_projects
from template_paths import required_source_paths
from template_receipt import normalized_receipt
from verify_template import verify

NUGET_VERSION = r"\d+(?:\.\d+){0,3}(?:[-+][\w.-]+)?"
NUGET_REQUIREMENT = re.compile(
    rf"(?:{NUGET_VERSION}|\[{NUGET_VERSION}\]"
    rf"|[\[(]\s*{NUGET_VERSION}\s*,\s*(?:{NUGET_VERSION})?\s*[\])]"
    rf"|[\[(]\s*,\s*{NUGET_VERSION}\s*[\])])"
)


def verify_packages(root, projects):
    """Validate direct references, including centrally managed package versions."""
    inventory = read_xml(root / "Directory.Packages.props", "Project")
    central = set()
    enabled = inventory.findtext(".//ManagePackageVersionsCentrally", "").strip().lower() == "true"
    for package in inventory.iter():
        if package.tag.rsplit("}", 1)[-1] != "PackageVersion":
            continue
        name = package.get("Include") or package.get("Update")
        version = package.get("Version", package.findtext("Version", ""))
        if not name or not NUGET_REQUIREMENT.fullmatch(version):
            raise ValueError(f"Missing or invalid central NuGet version for {name}")
        central.add(name.casefold())
    for path in projects:
        for item in read_xml(root / path, "Project").iter():
            if item.tag.rsplit("}", 1)[-1] != "PackageReference":
                continue
            name = item.get("Include") or item.get("Update")
            if not name:
                continue
            explicit = [
                version for field in ("Version", "VersionOverride")
                if (version := item.get(field, item.findtext(field))) is not None
            ]
            managed = enabled and name.casefold() in central
            if (not explicit and not managed) or any(
                not NUGET_REQUIREMENT.fullmatch(value) for value in explicit
            ):
                raise ValueError(f"Missing or invalid NuGet version for {name} in {path}")


def verify_sdk(root, sdk, selected):
    """Match the image pin and the CLI's actual SDK with the generated global.json."""
    version = sdk["version"]
    # The generated solution permits newer feature bands within the selected major.minor.
    if not re.fullmatch(r"\d+\.\d+\.\d{3}", selected):
        raise ValueError(f"Unexpected installed .NET SDK: {selected}")
    expected = tuple(map(int, version.split(".")))
    installed = tuple(map(int, selected.split(".")))
    policy = sdk.get("rollForward", "patch")
    if policy not in {"disable", "patch", "latestPatch", "feature", "latestFeature"}:
        raise ValueError(f"Unsupported SDK rollForward policy: {policy}")
    if (
        installed[:2] != expected[:2]
        or installed < expected
        or (policy == "disable" and installed != expected)
        or (policy in {"patch", "latestPatch"} and installed[2] // 100 != expected[2] // 100)
    ):
        raise ValueError(f"Selected .NET SDK {selected} conflicts with {version} ({policy})")
    docker = root / "tools/docker"
    if not (docker / "Dockerfile.sdk").is_file():
        raise ValueError("Missing .NET SDK image definition: tools/docker/Dockerfile.sdk")
    for dockerfile in docker.glob("Dockerfile.*"):
        images = re.findall(
            r"(?im)^\s*FROM\s+(?:--platform=\S+\s+)?mcr\.microsoft\.com/dotnet/sdk:(\S+)",
            dockerfile.read_text(encoding="utf-8"),
        )
        if (dockerfile.name == "Dockerfile.sdk" and not images) or any(
            not re.fullmatch(rf"{re.escape(version)}(?:-[A-Za-z0-9._-]+)?", tag) for tag in images
        ):
            raise ValueError(f"SDK image in {dockerfile} must select {version}")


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
    return sdk


if __name__ == "__main__":
    try:
        expected = required_source_paths(verify(exclude=dotnet_artifact_path), PROJECT_SUFFIXES)
        declared = solution_projects("{{PRJ_NAME}}.slnx")
        if missing := expected - set(declared):
            paths = ", ".join(sorted(path.as_posix() for path in missing))
            raise ValueError(f"Required component projects are missing from the solution: {paths}")
        root = Path.cwd()
        sdk = verify_versions(root)
        verify_packages(root, declared)
        current = subprocess.run(
            ["dotnet", "--version"], check=True, stdout=subprocess.PIPE, text=True
        )
        verify_sdk(root, sdk, current.stdout.strip())
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise SystemExit(str(error)) from None

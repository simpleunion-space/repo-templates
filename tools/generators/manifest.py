"""Portable metadata and replay arguments for repository templates."""

import json
import re
import sys
from pathlib import Path

if __package__:
    from ..scripts import template_receipt
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import template_receipt

version = template_receipt.version
VERSION_FLAGS = {
    "DotnetSdkVersion": "dotnet-sdk-version",
    "TargetFramework": "target-framework",
    "PythonVersion": "python-version",
    "UnityVersion": "unity-version",
}
DEFAULT_VERSIONS = {
    "DotnetSdkVersion": "10.0.302",
    "TargetFramework": "net10.0",
    "PythonVersion": "3.12",
    "UnityVersion": "6000.3.28f1",
}


def validate_versions(versions, profiles):
    if set(versions) != DEFAULT_VERSIONS.keys() or any(
        not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.+-]+", value)
        for value in versions.values()
    ):
        raise ValueError("Invalid version options")
    if "net" in profiles:
        framework = versions["TargetFramework"]
        sdk = versions["DotnetSdkVersion"]
        if framework != "net10.0":
            raise ValueError(
                f"Unsupported TARGET_FRAMEWORK: {framework!r}; templates target net10.0"
            )
        if not re.fullmatch(r"10\.0\.[1-9][0-9]{2}", sdk):
            raise ValueError(f"Incompatible DOTNET_SDK_VERSION: {sdk!r}; select a .NET 10.0 SDK")
    if profiles & {"python", "mkdocs-site"} and not re.fullmatch(
        r"3\.(?:12|13)(?:\.(?:0|[1-9][0-9]*))?", versions["PythonVersion"]
    ):
        raise ValueError("Unsupported PYTHON_VERSION; use Python 3.12 or 3.13")
    if "net-unity" in profiles and not re.fullmatch(
        r"[0-9]{4}\.[0-9]+\.[0-9]+[abfp][0-9]+", versions["UnityVersion"]
    ):
        raise ValueError("Invalid UNITY_VERSION; use a Unity Editor version such as 6000.3.28f1")


def catalog_version(catalog):
    return version((catalog / "VERSION").read_text(encoding="utf-8").strip())


def profile_ids(catalog, selected):
    parents = {"base"}
    for profile in selected:
        visited = set()
        while profile != "base":
            if not re.fullmatch(r"[a-z][a-z0-9-]*", profile) or profile in visited:
                raise ValueError(f"Invalid profile chain: {profile!r}")
            visited.add(profile)
            path = catalog / "src" / f"{profile}-tmpl" / ".template/profile.json"
            parent = json.loads(path.read_text(encoding="utf-8"))
            parents.add(profile)
            profile = parent["parentProfile"]
    return sorted(parents)


def metadata(release, generation, profiles, *, requirements, source="working-tree"):
    profiles = set(profiles)
    return {
        "schemaVersion": 1,
        "source": source,
        "templates": [{"profile": profile, "version": release} for profile in sorted(profiles)],
        "generation": template_receipt.compact_generation(generation, profiles),
        "contract": {"pathRequirements": requirements},
    }


def write_manifest(root, value):
    (root / "templates.json").write_text(
        json.dumps(value, separators=(",", ":"), ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def replay_arguments(receipt):
    """Reproduce the selected inputs through the generator from a release."""
    generation = template_receipt.normalized_receipt(receipt)["generation"]
    arguments = ["--name", generation["name"]]
    for key, value in generation.get("versions", {}).items():
        arguments.extend((f"--{VERSION_FLAGS[key]}", value))
    if generation["mode"] == "components":
        for component in generation["components"]:
            arguments.extend(("--component", f"{component['profile']}={component['name']}"))
    else:
        profiles = generation["profiles"]
        arguments.extend(("--profile", profiles[0]))
        for item in profiles[1:]:
            arguments.extend(("--with-profile", item))
        for key, flag in (
            ("apiappName", "--apiapp-name"),
            ("workerappName", "--workerapp-name"),
        ):
            if key in generation:
                arguments.extend((flag, generation[key]))
    return arguments

"""Portable metadata and replay arguments for repository templates."""

import json
import re

SEMVER = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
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
        r"3\.[0-9]+(?:\.[0-9]+)?", versions["PythonVersion"]
    ):
        raise ValueError("Invalid PYTHON_VERSION; use 3.minor or 3.minor.patch")


def version(value):
    if not isinstance(value, str) or not SEMVER.fullmatch(value):
        raise ValueError(f"Invalid catalog SemVer: {value!r}")
    return value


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
    return {
        "schemaVersion": 1,
        "source": source,
        "templates": [{"profile": profile, "version": release} for profile in sorted(profiles)],
        "generation": generation,
        "contract": {"pathRequirements": requirements},
    }


def write_manifest(root, value):
    (root / "templates.json").write_text(
        json.dumps(value, separators=(",", ":"), ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def replay_arguments(generation):
    """Reproduce the selected inputs through the generator from a release."""
    name = generation["name"]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]*", name):
        raise ValueError("Invalid project name in templates.json")
    versions = generation["versions"]
    if set(versions) != VERSION_FLAGS.keys() or any(
        not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.+-]+", value)
        for value in versions.values()
    ):
        raise ValueError("Invalid generation versions")
    arguments = ["--name", name]
    for key, option in VERSION_FLAGS.items():
        arguments.extend((f"--{option}", versions[key]))
    if generation["mode"] == "components":
        components = generation["components"]
        values = [f"{component['profile']}={component['name']}" for component in components]
        if not values or any(
            not re.fullmatch(r"[a-z][a-z0-9-]*=[A-Za-z][A-Za-z0-9_]*", x) for x in values
        ):
            raise ValueError("Invalid named component selection")
        for item in values:
            arguments.extend(("--component", item))
    elif generation["mode"] == "profiles":
        profiles = generation["profiles"]
        if not profiles or any(not re.fullmatch(r"[a-z][a-z0-9-]*", item) for item in profiles):
            raise ValueError("Invalid profile selection")
        arguments.extend(("--profile", profiles[0]))
        for item in profiles[1:]:
            arguments.extend(("--with-profile", item))
        for key, flag in (
            ("apiappName", "--apiapp-name"),
            ("workerappName", "--workerapp-name"),
        ):
            value = generation[key]
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]*", value):
                raise ValueError(f"Invalid component name: {key}")
            arguments.extend((flag, value))
    else:
        raise ValueError("Unsupported generation mode")
    return arguments

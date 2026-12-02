"""Validate and normalize the portable template record without the catalog."""

import re

if __package__:
    from .template_paths import managed_path
else:
    from template_paths import managed_path

SEMVER = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
PROJECT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9._-]*")
PROFILE_NAME = re.compile(r"[a-z][a-z0-9-]*")
COMPONENT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
VERSION_VALUE = re.compile(r"[A-Za-z0-9_.+-]+")
VERSION_PROFILES = {
    "DotnetSdkVersion": {"net"},
    "TargetFramework": {"net"},
    "PythonVersion": {"python", "mkdocs-site"},
    "UnityVersion": {"net-unity"},
}
NAME_PROFILES = {"apiappName": "net-apiapp", "workerappName": "net-workerapp"}
TOKEN_NAMES = frozenset(
    {
        "APIAPP_NAME",
        "CENTRAL_PACKAGE_VERSIONS",
        "COMPOSE_DOCKERFILE",
        "COMPOSE_PORTS",
        "COMPOSE_PROFILE_SERVICES",
        "COMPOSE_SERVICE_NAME",
        "COMPOSE_TASK_SCRIPT",
        "CORE_PROJECT_REFERENCE",
        "DOTNET_RUNTIME_VERSION",
        "DOTNET_SDK_VERSION",
        "PRJ_NAME",
        "PROJECT_IDENTITY_EXPRESSION",
        "PROJECT_NAME",
        "PROJECT_SLUG",
        "PYTHON_INSTALL_API_ARGS",
        "PYTHON_INSTALL_WEB_ARGS",
        "PYTHON_INSTALL_WORKER_ARGS",
        "PYTHON_LIBRARY_DEPENDENCY",
        "PYTHON_LIBRARY_IMPORT",
        "PYTHON_PACKAGE",
        "PYTHON_PROJECT_NAME_EXPRESSION",
        "PYTHON_RUFF_TARGET",
        "PYTHON_RUNTIME_API_COPY",
        "PYTHON_RUNTIME_WEB_COPY",
        "PYTHON_RUNTIME_WORKER_COPY",
        "PYTHON_VERSION",
        "SOLUTION_PROJECTS",
        "TARGET_FRAMEWORK",
        "UNITY_VERSION",
        "WORKERAPP_NAME",
    }
)
TOKEN_TEXT = re.compile(r"\{\{[A-Z0-9_]+\}\}")
TOKEN_BYTES = re.compile(TOKEN_TEXT.pattern.encode("ascii"))


def version(value):
    if not isinstance(value, str) or not SEMVER.fullmatch(value):
        raise ValueError(f"Invalid catalog SemVer: {value!r}")
    return value


def fields(value, label, required, optional=()):
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be an object")
    for key in value:
        if key not in required and key not in optional:
            raise ValueError(f"Unknown templates.json field: {label}.{key}")
    for key in sorted(set(required) - value.keys()):
        raise ValueError(f"Missing templates.json field: {label}.{key}")


def text_field(value, pattern, label):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"Invalid templates.json field: {label}")
    return value


def compact_generation(generation, profiles):
    """Drop legacy parameters that do not affect the selected profiles."""
    fields(
        generation,
        "generation",
        {"mode", "name"},
        {"profiles", "components", "versions", *NAME_PROFILES},
    )
    name = text_field(generation["name"], PROJECT_NAME, "generation.name")
    mode = generation["mode"]
    result = {"mode": mode, "name": name}
    if mode == "profiles":
        selected = generation.get("profiles")
        if "components" in generation or not isinstance(selected, list) or not selected:
            raise ValueError("Invalid templates.json field: generation.profiles")
        for profile in selected:
            text_field(profile, PROFILE_NAME, "generation.profiles")
        if len(set(selected)) != len(selected) or not set(selected).issubset(profiles):
            raise ValueError("generation.profiles disagrees with templates")
        result["profiles"] = selected
        for key, profile in NAME_PROFILES.items():
            if profile in profiles:
                result[key] = text_field(generation.get(key), PROJECT_NAME, f"generation.{key}")
    elif mode == "components":
        selected = generation.get("components")
        if "profiles" in generation or not isinstance(selected, list) or not selected:
            raise ValueError("Invalid templates.json field: generation.components")
        names = set()
        for item in selected:
            fields(item, "generation.components", {"profile", "name"})
            profile = text_field(item["profile"], PROFILE_NAME, "generation.components.profile")
            name = text_field(item["name"], COMPONENT_NAME, "generation.components.name")
            if profile not in profiles or name.casefold() in names:
                raise ValueError("generation.components disagrees with templates or repeats a name")
            names.add(name.casefold())
        result["components"] = selected
    else:
        raise ValueError("Unsupported templates.json generation.mode")

    versions = generation.get("versions", {})
    fields(versions, "generation.versions", set(), VERSION_PROFILES)
    effective = {
        key: text_field(versions.get(key), VERSION_VALUE, f"generation.versions.{key}")
        for key, applicable in VERSION_PROFILES.items()
        if profiles & applicable
    }
    if effective:
        result["versions"] = effective
    return result


def normalized_receipt(receipt):
    fields(
        receipt,
        "templates.json",
        {"schemaVersion", "source", "templates", "generation", "contract"},
        {"managedPaths"},
    )
    if type(receipt["schemaVersion"]) is not int or receipt["schemaVersion"] != 1:
        raise ValueError("Unsupported templates.json schema")
    if receipt["source"] not in ("release", "working-tree"):
        raise ValueError("Invalid templates.json field: source")
    templates = receipt["templates"]
    if not isinstance(templates, list) or not templates:
        raise ValueError("templates.json must name the applied profiles")
    profiles, versions = set(), set()
    for entry in templates:
        fields(entry, "templates", {"profile", "version"})
        profile = text_field(entry["profile"], PROFILE_NAME, "templates.profile")
        if profile in profiles:
            raise ValueError(f"Duplicate template profile: {profile}")
        profiles.add(profile)
        versions.add(version(entry["version"]))
    if "base" not in profiles or len(versions) != 1:
        raise ValueError("templates.json must name base and one catalog release")
    generation = compact_generation(receipt["generation"], profiles)
    contract = receipt["contract"]
    fields(contract, "contract", {"pathRequirements"})
    requirements = contract["pathRequirements"]
    if not isinstance(requirements, list) or not requirements:
        raise ValueError("contract.pathRequirements must be a nonempty list")
    for row in requirements:
        fields(row, "contract.pathRequirements", {"path", "kind", "status"})
        if not isinstance(row["path"], str) or row["kind"] not in ("file", "directory"):
            raise ValueError(f"Invalid path requirement: {row!r}")
        if row["status"] not in ("required", "optional"):
            raise ValueError(f"Invalid path requirement: {row!r}")
    if "managedPaths" in receipt:
        paths = receipt["managedPaths"]
        if not isinstance(paths, list):
            raise ValueError("managedPaths must list relative rendered files")
        names = [managed_path(path).as_posix().casefold() for path in paths]
        if len(set(names)) != len(names):
            raise ValueError("managedPaths must list unique rendered files")
    return {**receipt, "generation": generation}

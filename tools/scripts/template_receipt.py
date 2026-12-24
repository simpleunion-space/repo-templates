"""Validate and normalize the portable template record without the catalog."""

import json
import re
from functools import cache
from pathlib import Path

if __package__:
    from .template_paths import managed_path, portable_path
else:
    from template_paths import managed_path, portable_path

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
PROFILE_PARENTS = {
    "net": "base",
    "net-library": "net",
    "net-cliapp": "net",
    "net-apiapp": "net",
    "net-webapp": "net",
    "net-workerapp": "net",
    "net-desktopapp": "net",
    "net-unity": "net",
    "python": "base",
    "python-library": "python",
    "python-cliapp": "python",
    "python-apiapp": "python",
    "python-webapp": "python",
    "python-workerapp": "python",
    "mkdocs-site": "base",
    "roadmap": "base",
    "iac-base": "base",
    "ansible": "iac-base",
    "salt": "iac-base",
}
BASE_DIRECTORIES = ("src", "make", "tests", "tools", "docs")
BASE_FILES = (
    "README.md",
    "AGENTS.md",
    "CODESTYLE.md",
    ".dockerignore",
    ".editorconfig",
    ".gitattributes",
    ".gitignore",
    "templates.json",
    "make/Makefile",
    "make/common.mk",
    "tools/scripts/run_compose.py",
    "tools/scripts/verify.py",
    "tools/scripts/verify_template.py",
    "tools/scripts/tests.py",
    "tools/docker/Dockerfile",
    "tools/docker/verify.yaml",
    "tools/docker/tests.yaml",
)
CURRENT_BASE_FILES = (
    "tools/scripts/template_receipt.py",
    "tools/scripts/template_paths.py",
    "tools/scripts/run_unit_tests.py",
)
PROFILE_FILES_113 = {
    "python": ("tools/scripts/build_inputs.py", "tools/scripts/package_metadata.py"),
    "mkdocs-site": ("tools/scripts/build_inputs.py",),
    "net-unity": ("tools/scripts/build_inputs.py",),
}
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


def validate_effective_versions(versions, profiles, *, legacy=False):
    """Use the version rules supported by the selected release and profile branch."""
    if "net" in profiles:
        framework = versions["TargetFramework"]
        sdk = versions["DotnetSdkVersion"]
        if framework != "net10.0":
            raise ValueError(
                f"Unsupported TARGET_FRAMEWORK: {framework!r}; templates target net10.0"
            )
        if not re.fullmatch(r"10\.0\.[1-9][0-9]{2}", sdk):
            raise ValueError(f"Incompatible DOTNET_SDK_VERSION: {sdk!r}; select a .NET 10.0 SDK")
    if profiles & {"python", "mkdocs-site"}:
        pattern = r"3\.[0-9]+(?:\.[0-9]+)?" if legacy else r"3\.(?:12|13)(?:\.(?:0|[1-9][0-9]*))?"
        if not re.fullmatch(pattern, versions["PythonVersion"]):
            raise ValueError("Unsupported PYTHON_VERSION; use Python 3.12 or 3.13")
    if (
        "net-unity" in profiles
        and not legacy
        and not re.fullmatch(r"[0-9]{4}\.[0-9]+\.[0-9]+[abfp][0-9]+", versions["UnityVersion"])
    ):
        raise ValueError("Invalid UNITY_VERSION; use a Unity Editor version such as 6000.3.28f1")


def expected_profiles(generation):
    """Reconstruct inherited profiles from the selected generation mode."""
    named = generation["mode"] == "components"
    selected = (
        [entry["profile"] for entry in generation["components"]]
        if named
        else generation["profiles"]
    )
    branches = {
        profile.split("-", 1)[0] if profile.startswith(("net-", "python-")) else profile
        for profile in selected
    }
    if named and (
        len(branches) != 1
        or not branches <= {"net", "python"}
        or any(PROFILE_PARENTS.get(profile) not in {"net", "python"} for profile in selected)
    ):
        raise ValueError("Named components must belong to one supported component branch")
    if (
        not named
        and len(selected) > 1
        and (len(branches) != 1 or not branches <= {"net", "python"})
    ):
        raise ValueError("Selected profiles are incompatible")
    profiles = {"base"}
    for profile in selected:
        while profile != "base":
            if profile not in PROFILE_PARENTS:
                raise ValueError(f"Unknown template profile: {profile}")
            profiles.add(profile)
            profile = PROFILE_PARENTS[profile]
    return profiles


def minimum_contract(generation, legacy, profiles=(), *, release_numbers=(1, 1, 2)):
    files = (*BASE_FILES, f"{generation['name']}.code-workspace")
    if not legacy:
        files += CURRENT_BASE_FILES
    if release_numbers >= (1, 1, 3):
        files += tuple(path for profile in profiles for path in PROFILE_FILES_113.get(profile, ()))
    directories = dict.fromkeys(BASE_DIRECTORIES, "directory")
    if legacy and "ansible" in profiles:
        # The 1.0.x Ansible overlay made docs optional. Preserve replay of that contract.
        directories.pop("docs")
    return {**directories, **dict.fromkeys(files, "file")}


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


@cache
def net_names():
    """Read the same profile data in the catalog and in a standalone .NET project."""
    policy = Path(__file__).with_name("dotnet_names.json")
    if not policy.is_file() and __package__:
        policy = Path(__file__).parents[2] / "src/net-tmpl/overlay/tools/scripts/dotnet_names.json"
    try:
        return json.loads(policy.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"Missing .NET naming policy: {policy}") from error


def require_csharp_name(name, label):
    rules = net_names()
    if any(
        not re.fullmatch(rules["identifier"], part) or part in rules["keywords"]
        for part in name.split(".")
    ):
        raise ValueError(f"{label} must use valid C# namespace segments: {name}")


def require_net_components(names):
    reserved = net_names()["reserved"]
    for name in names:
        if name.casefold() in reserved:
            raise ValueError(
                f"A .NET component conflicts with a language or framework name: {name}"
            )


def validate_net_contract(generation, required):
    """Check namespace syntax and bind component names to their rendered contract."""
    require_csharp_name(generation["name"], "generation.name")
    if generation["mode"] == "profiles":
        components = {key: generation[key] for key in NAME_PROFILES if key in generation}
    else:
        components = {
            f"components[{index}].name": entry["name"]
            for index, entry in enumerate(generation["components"])
        }
        require_net_components(components.values())
    if len({name.casefold() for name in components.values()}) != len(components):
        raise ValueError("Duplicate .NET component name in templates.json")
    for field, name in components.items():
        require_csharp_name(name, f"generation.{field}")
        if required.get(f"src/{name}") != "directory":
            raise ValueError(
                f"generation.{field} disagrees with the required source path src/{name}"
            )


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
    (release,) = versions
    release_numbers = tuple(int(part) for part in SEMVER.fullmatch(release).groups()[:3])
    legacy = release_numbers < (1, 1, 0)
    generation = compact_generation(receipt["generation"], profiles)
    if expected_profiles(generation) != profiles:
        raise ValueError("templates disagrees with the selected profiles and their parents")
    if release_numbers >= (1, 1, 2) and receipt["generation"] != generation:
        raise ValueError("generation contains settings unrelated to the selected profiles")
    validate_effective_versions(generation.get("versions", {}), profiles, legacy=legacy)
    contract = receipt["contract"]
    fields(contract, "contract", {"pathRequirements"})
    requirements = contract["pathRequirements"]
    if not isinstance(requirements, list) or not requirements:
        raise ValueError("contract.pathRequirements must be a nonempty list")
    required = {}
    seen = set()
    for row in requirements:
        fields(row, "contract.pathRequirements", {"path", "kind", "status"})
        if not isinstance(row["path"], str) or row["kind"] not in ("file", "directory"):
            raise ValueError(f"Invalid path requirement: {row!r}")
        if row["status"] not in ("required", "optional"):
            raise ValueError(f"Invalid path requirement: {row!r}")
        path = portable_path(row["path"]).as_posix()
        if path.casefold() in seen:
            raise ValueError(f"Duplicate path requirement: {path}")
        seen.add(path.casefold())
        if row["status"] == "required":
            required[path] = row["kind"]
    for path, kind in minimum_contract(
        generation, legacy, profiles, release_numbers=release_numbers
    ).items():
        if required.get(path) != kind:
            label = (
                "profile" if any(path in files for files in PROFILE_FILES_113.values()) else "base"
            )
            raise ValueError(f"Missing required {label} path requirement: {path} ({kind})")
    if release_numbers >= (1, 1, 3) and "net" in profiles:
        validate_net_contract(generation, required)
    if "managedPaths" in receipt:
        paths = receipt["managedPaths"]
        if not isinstance(paths, list):
            raise ValueError("managedPaths must list relative rendered files")
        names = [managed_path(path).as_posix().casefold() for path in paths]
        if len(set(names)) != len(names):
            raise ValueError("managedPaths must list unique rendered files")
    return {**receipt, "generation": generation}

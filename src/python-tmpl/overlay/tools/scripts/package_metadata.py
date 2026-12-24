"""Validate Python package metadata in project files and distributions."""

import json
import stat
import tarfile
import tomllib
import zipfile
from dataclasses import dataclass
from email.parser import BytesParser
from pathlib import PurePosixPath

from build_inputs import verify_artifact_paths
from packaging.markers import Marker
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import InvalidName, canonicalize_name
from packaging.version import InvalidVersion, Version
from template_receipt import normalized_receipt


@dataclass(frozen=True)
class Package:
    name: str
    version: Version | None
    python: SpecifierSet
    requirements: frozenset[Requirement]


def versioned_requirements(values, field):
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ValueError(f"Invalid {field}; expected a list of versioned Python requirements")
    result = []
    for value in values:
        try:
            requirement = Requirement(value)
            if requirement.url or not requirement.specifier:
                raise ValueError("a version or explicit version range is required")
            for constraint in requirement.specifier:
                Version(constraint.version.removesuffix(".*"))
        except (InvalidRequirement, InvalidVersion, ValueError) as error:
            raise ValueError(f"Invalid versioned requirement in {field}: {value!r}") from error
        result.append(requirement)
    return tuple(result)


def python_constraint(value, field, minimum=None):
    try:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("requires-python is required")
        specifiers = SpecifierSet(value)
        for constraint in specifiers:
            Version(constraint.version.removesuffix(".*"))
        if minimum is not None:
            minimum = Version(minimum)
            if not specifiers.contains(minimum, prereleases=True) or not any(
                constraint.operator in {">=", "~=", "==", "==="}
                and Version(constraint.version.removesuffix(".*")) == minimum
                for constraint in specifiers
            ):
                raise ValueError(
                    f"requires-python must declare and allow the selected minimum {minimum}"
                )
    except (InvalidSpecifier, InvalidVersion, ValueError) as error:
        raise ValueError(f"Invalid {field}: {error}") from error
    return specifiers


def package(
    name, version, python, requirements, context, *, dynamic_version=False, minimum=None, extras=None
):
    try:
        if not isinstance(name, str):
            raise InvalidName(str(name))
        name = canonicalize_name(name, validate=True)
    except InvalidName as error:
        raise ValueError(f"Invalid project.name in {context}: {name!r}") from error
    try:
        if version is None and dynamic_version:
            parsed_version = None
        elif isinstance(version, str) and not dynamic_version:
            parsed_version = Version(version)
        else:
            raise InvalidVersion(str(version))
    except InvalidVersion as error:
        raise ValueError(f"Invalid or missing project.version in {context}: {version!r}") from error
    dependencies = set(versioned_requirements(requirements, f"project.dependencies in {context}"))
    for extra, values in (extras or {}).items():
        group = canonicalize_name(extra, validate=True)
        for item in versioned_requirements(values, f"project.optional-dependencies.{extra} in {context}"):
            marker = f"({item.marker}) and " if item.marker else ""
            item.marker = Marker(f'{marker}extra == "{group}"')
            dependencies.add(item)
    return Package(
        name,
        parsed_version,
        python_constraint(python, f"project.requires-python in {context}", minimum),
        frozenset(dependencies),
    )


def read_component(config, minimum):
    document = tomllib.loads(config.read_text(encoding="utf-8"))
    metadata = document.get("project")
    if not isinstance(metadata, dict):
        raise TypeError(f"Missing or invalid [project] metadata in {config}")
    dynamic = metadata.get("dynamic", [])
    if not isinstance(dynamic, list) or not all(isinstance(item, str) for item in dynamic):
        raise ValueError(f"Invalid project.dynamic metadata in {config}")
    for field in ("name", "requires-python", "dependencies", "optional-dependencies"):
        if field in dynamic:
            raise ValueError(
                f"Declare project.{field} explicitly in {config} for template verification"
            )
    build = document.get("build-system", {})
    if not isinstance(build, dict):
        raise TypeError(f"Invalid build-system in {config}")
    versioned_requirements(build.get("requires", []), f"build-system.requires in {config}")
    optional = metadata.get("optional-dependencies", {})
    if not isinstance(optional, dict):
        raise TypeError(f"Invalid project.optional-dependencies in {config}")
    result = package(
        metadata.get("name"),
        metadata.get("version"),
        metadata.get("requires-python"),
        metadata.get("dependencies", []),
        config,
        dynamic_version="version" in dynamic,
        minimum=minimum,
        extras=optional,
    )
    return result, metadata


def generation(root):
    receipt = json.loads((root / "templates.json").read_text(encoding="utf-8"))
    return normalized_receipt(receipt)["generation"]


def component_profiles(settings):
    if settings["mode"] == "components":
        return {entry["name"].lower(): entry["profile"] for entry in settings["components"]}
    return {
        profile.removeprefix("python-"): profile
        for profile in settings["profiles"]
        if profile.startswith("python-")
    }


def verify_package_selection(packages, profiles):
    """Check normalized distribution names and the generated local-library contract."""
    if missing := set(profiles) - set(packages):
        raise ValueError(
            f"Selected Python components are missing package metadata: {sorted(missing)}"
        )
    names = set()
    for component, distribution in packages.items():
        if distribution.name in names:
            raise ValueError(
                f"Duplicate normalized Python distribution: {distribution.name} ({component})"
            )
        names.add(distribution.name)
    libraries = [name for name, profile in profiles.items() if profile == "python-library"]
    if not libraries:
        return
    library = packages[libraries[0]]
    for name, profile in profiles.items():
        if profile == "python-library":
            continue
        application = packages[name]
        matches = [
            requirement
            for requirement in application.requirements
            if canonicalize_name(requirement.name) == library.name
            and requirement.marker is None
            and (
                library.version is None
                or requirement.specifier.contains(library.version, prereleases=True)
            )
        ]
        if not matches:
            raise ValueError(
                f"{application.name} must declare a compatible dependency on {library.name}"
            )


def read_artifact(artifact):
    """Validate the paths and published package metadata without extracting archives."""
    if artifact.suffix == ".whl":
        with zipfile.ZipFile(artifact) as wheel:
            verify_artifact_paths(wheel.namelist())
            if any(stat.S_ISLNK(member.external_attr >> 16) for member in wheel.infolist()):
                raise ValueError(f"Unexpected symbolic link in wheel {artifact}")
            entries = [
                name
                for name in wheel.namelist()
                if len(PurePosixPath(name).parts) == 2 and name.endswith(".dist-info/METADATA")
            ]
            if len(entries) != 1:
                raise ValueError(f"Expected a single METADATA in {artifact}")
            metadata = wheel.read(entries[0])
    else:
        with tarfile.open(artifact, "r:gz") as source:
            members = source.getmembers()
            verify_artifact_paths(member.name for member in members)
            if any(not (member.isfile() or member.isdir()) for member in members):
                raise ValueError(f"Unexpected source archive member type in {artifact}")
            entries = [
                member
                for member in members
                if member.isfile()
                and len(PurePosixPath(member.name).parts) == 2
                and member.name.endswith("/PKG-INFO")
            ]
            if len(entries) != 1:
                raise ValueError(f"Expected a single PKG-INFO in {artifact}")
            with source.extractfile(entries[0]) as stream:
                metadata = stream.read()
    fields = BytesParser().parsebytes(metadata)
    return package(
        fields.get("Name"),
        fields.get("Version"),
        fields.get("Requires-Python"),
        fields.get_all("Requires-Dist", []),
        artifact,
    )


def compare_artifact(expected, actual, artifact):
    if (
        actual.name != expected.name
        or (expected.version is not None and actual.version != expected.version)
        or actual.python != expected.python
        or expected.requirements != actual.requirements
    ):
        raise ValueError(f"Distribution metadata differs from its project declaration: {artifact}")

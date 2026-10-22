#!/usr/bin/env python3
"""Validate a truthful first-time template adoption record."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

SHA256 = re.compile(r"^[0-9a-f]{64}$")
REVISION = re.compile(r"^[0-9a-f]{40}$")
PROJECT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
REPOSITORY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$")
REQUIRED_TARGETS = {
    "help",
    "verify",
    "tests",
    "build",
    "up",
    "down",
}
KNOWN_PROFILES = {
    "base",
    "net",
    "net-library",
    "net-cliapp",
    "net-apiapp",
    "net-webapp",
    "net-workerapp",
    "net-desktopapp",
    "net-unity",
    "python",
    "python-library",
    "python-cliapp",
    "python-apiapp",
    "python-webapp",
    "python-workerapp",
    "iac-base",
    "ansible",
    "salt",
    "mkdocs-site",
    "roadmap",
}


class AdoptionError(ValueError):
    """Raised when an adoption manifest is incomplete or misleading."""


def _fail(message: str) -> None:
    raise AdoptionError(message)


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _fail(f"cannot read {label}: {exc}")
    if not isinstance(value, dict):
        _fail(f"{label} must be a JSON object")
    return value


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def repository_tree_sha256(root: Path) -> str:
    """Hash repository paths and contents, excluding Git and generated output."""
    excluded = {
        ".git",
        ".tmp",
        ".cache",
        ".ruff_cache",
        ".pytest_cache",
        "__pycache__",
        "build",
        "node_modules",
        ".venv",
        "venv",
        "coverage",
        "dist",
        "target",
    }
    entries: list[tuple[str, str, bytes]] = []
    for current, directories, files in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        traversable: list[str] = []
        for name in directories:
            path = current_path / name
            if name in excluded:
                continue
            if path.is_symlink():
                relative = path.relative_to(root).as_posix()
                payload = os.readlink(path).encode("utf-8", errors="surrogateescape")
                entries.append((relative, "L", payload))
            else:
                traversable.append(name)
        directories[:] = sorted(traversable)
        for name in files:
            path = current_path / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                payload = os.readlink(path).encode("utf-8", errors="surrogateescape")
                entries.append((relative, "L", payload))
            elif path.is_file():
                entries.append((relative, "F", bytes.fromhex(sha256_file(path))))
    digest = hashlib.sha256()
    digest.update(b"repo-template-tree-v1\0")
    for relative, kind, payload in sorted(entries, key=lambda item: item[0]):
        digest.update(relative.encode("utf-8", errors="surrogateescape"))
        digest.update(b"\0")
        digest.update(kind.encode("ascii"))
        digest.update(b"\0")
        digest.update(payload)
        digest.update(b"\n")
    return digest.hexdigest()


def _profile_family(name: str) -> str:
    if name == "base":
        return "base"
    if name == "net" or name.startswith("net-"):
        return "net"
    if name == "python" or name.startswith("python-"):
        return "python"
    if name in {"iac-base", "ansible", "salt"}:
        return "iac"
    if name == "mkdocs-site":
        return "mkdocs-site"
    if name == "roadmap":
        return "roadmap"
    _fail(f"unsupported profile: {name}")


def _safe_relative_path(raw: Any) -> bool:
    if not isinstance(raw, str) or not raw or "\\" in raw or ":" in raw:
        return False
    path = PurePosixPath(raw)
    return not path.is_absolute() and all(part not in {"", ".", ".."} for part in path.parts)


def _declared_targets(makefile: Path) -> set[str]:
    targets: set[str] = set()
    for line in makefile.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ".")):
            continue
        if ":" not in stripped:
            continue
        left = stripped.split(":", 1)[0].strip()
        if "=" in left:
            continue
        targets.update(left.split())
    return targets


def validate_adoption(
    root: Path,
    manifest_path: Path | None = None,
    catalog_manifest_path: Path | None = None,
    catalog_archive_path: Path | None = None,
    template_root: Path | None = None,
) -> str:
    root = root.resolve(strict=True)
    manifest_path = manifest_path or root / ".template" / "initial-adoption.json"
    if manifest_path.is_symlink():
        _fail("adoption manifest must not be a symbolic link")
    manifest = _read_json(manifest_path, "adoption manifest")

    if manifest.get("schemaVersion") != 1:
        _fail("unsupported adoption manifest schemaVersion")
    if manifest.get("applicationType") != "initial-adoption":
        _fail(
            "applicationType must be initial-adoption; this project was not generated from the template"
        )
    project = manifest.get("project")
    if not isinstance(project, dict) or not PROJECT_NAME.fullmatch(str(project.get("name", ""))):
        _fail("project.name is missing or invalid")
    if not isinstance(project.get("repository"), str) or not REPOSITORY_NAME.fullmatch(
        project["repository"]
    ):
        _fail("project.repository must be a repository name without a path")

    snapshot = manifest.get("templateSnapshot")
    if not isinstance(snapshot, dict):
        _fail("templateSnapshot is missing")
    if snapshot.get("repository") != "repo-template":
        _fail("templateSnapshot.repository must be repo-template")
    if not REVISION.fullmatch(str(snapshot.get("baseRevision", ""))):
        _fail("templateSnapshot.baseRevision must be a 40-character Git revision")
    if snapshot.get("kind") != "working-tree-catalog":
        _fail("templateSnapshot.kind must identify the exported working-tree catalog")
    for key in (
        "catalogManifestSha256",
        "catalogContentSha256",
        "archiveSha256",
        "repositoryTreeSha256",
    ):
        if not SHA256.fullmatch(str(snapshot.get(key, ""))):
            _fail(f"templateSnapshot.{key} must be a SHA-256")

    selected = manifest.get("composition")
    if not isinstance(selected, list) or not selected:
        _fail("composition must be a non-empty array")
    selected_names: list[str] = []
    component_names: set[str] = set()
    families: set[str] = set()
    for item in selected:
        if not isinstance(item, dict):
            _fail("composition entries must be objects")
        name = item.get("profile")
        components = item.get("components")
        if not isinstance(name, str) or name not in KNOWN_PROFILES:
            _fail(f"unknown composition profile: {name}")
        if name in selected_names:
            _fail(f"profile is repeated; combine its named components in one entry: {name}")
        if not isinstance(components, list) or any(
            not isinstance(component, str) or not component.strip() for component in components
        ):
            _fail(f"composition components must be non-empty strings for {name}")
        for component in components:
            folded = component.casefold()
            if folded in component_names:
                _fail(f"component name is repeated: {component}")
            component_names.add(folded)
        selected_names.append(name)
        families.add(_profile_family(name))
    if selected_names[0] != "base" or "base" not in selected_names:
        _fail("composition must start with base")
    if len(families - {"base"}) != 1:
        _fail("composition mixes template branches or has no profile branch")
    family = next(iter(families - {"base"}))
    if family in {"net", "python"}:
        if len(selected_names) < 2 or selected_names[1] != family:
            _fail(f"composition must apply the {family} foundation immediately after base")
        if any(not name.startswith(family) for name in selected_names[2:]):
            _fail(f"only {family} branch profiles may follow its foundation")
    elif family == "iac":
        if selected_names[:2] != ["base", "iac-base"]:
            _fail("Ansible/Salt composition must apply iac-base immediately after base")
        if len(selected_names) > 3 or any(
            name not in {"ansible", "salt"} for name in selected_names[2:]
        ):
            _fail("only one Ansible or Salt profile may follow iac-base")
    elif selected_names != ["base", family]:
        _fail(f"{family} composition must contain base followed by that profile")

    profile_hashes = snapshot.get("profiles")
    if not isinstance(profile_hashes, list):
        _fail("templateSnapshot.profiles must be an array")
    by_name: dict[str, str] = {}
    for profile in profile_hashes:
        if not isinstance(profile, dict):
            _fail("templateSnapshot.profiles entries must be objects")
        name, digest = profile.get("name"), profile.get("contentSha256")
        if (
            not isinstance(name, str)
            or name not in KNOWN_PROFILES
            or not SHA256.fullmatch(str(digest or ""))
        ):
            _fail("templateSnapshot.profiles contains an invalid name or checksum")
        if name in by_name:
            _fail(f"templateSnapshot.profiles repeats {name}")
        by_name[name] = digest
    if set(by_name) != set(selected_names):
        _fail("templateSnapshot.profiles must contain exactly the selected profiles")

    differences = manifest.get("projectDifferences")
    if not isinstance(differences, list) or not differences:
        _fail("projectDifferences must document project-specific deviations")
    for difference in differences:
        if (
            not isinstance(difference, dict)
            or not isinstance(difference.get("reason"), str)
            or not difference["reason"].strip()
        ):
            _fail("each project difference needs a reason")
        paths = difference.get("paths")
        if (
            not isinstance(paths, list)
            or not paths
            or any(not _safe_relative_path(path) for path in paths)
        ):
            _fail("project difference paths must be safe repository-relative paths")

    required = ("src", "tests", "tools", "docs", "make", "AGENTS.md", "README.md", "make/Makefile")
    for relative in required:
        path = root / relative
        if not path.exists() or path.is_symlink():
            _fail(f"required project contract path is missing or a symlink: {relative}")
    targets = _declared_targets(root / "make" / "Makefile")
    missing = sorted(REQUIRED_TARGETS - targets)
    if missing:
        _fail("make/Makefile does not declare required targets: " + ", ".join(missing))

    if catalog_manifest_path is not None:
        catalog = _read_json(catalog_manifest_path, "catalog manifest")
        actual_catalog_hash = sha256_file(catalog_manifest_path)
        if actual_catalog_hash != snapshot["catalogManifestSha256"]:
            _fail("catalog manifest checksum does not match templateSnapshot")
        if catalog.get("catalog_content_sha256") != snapshot["catalogContentSha256"]:
            _fail("catalog content checksum does not match templateSnapshot")
        catalog_profiles = {
            item.get("name"): item.get("content_sha256")
            for item in catalog.get("profiles", [])
            if isinstance(item, dict)
        }
        if any(catalog_profiles.get(name) != digest for name, digest in by_name.items()):
            _fail("selected profile checksum differs from the catalog manifest")
    if (
        catalog_archive_path is not None
        and sha256_file(catalog_archive_path) != snapshot["archiveSha256"]
    ):
        _fail("template catalog archive checksum does not match templateSnapshot")
    if template_root is not None:
        actual_tree = repository_tree_sha256(template_root.resolve(strict=True))
        if actual_tree != snapshot["repositoryTreeSha256"]:
            _fail("repo-template working-tree checksum does not match templateSnapshot")

    return f"PASS {project['name']}: first-time adoption manifest and common Make contract"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default=".", help="project root")
    parser.add_argument("--manifest", help="adoption manifest relative to root")
    parser.add_argument("--catalog-manifest", help="catalog manifest to verify snapshot hashes")
    parser.add_argument("--catalog-archive", help="catalog archive to verify its SHA-256")
    parser.add_argument(
        "--template-root", help="repo-template root for full source-tree verification"
    )
    args = parser.parse_args(argv)
    root = Path(args.root)
    manifest = root / args.manifest if args.manifest else None
    try:
        print(
            validate_adoption(
                root,
                manifest,
                Path(args.catalog_manifest) if args.catalog_manifest else None,
                Path(args.catalog_archive) if args.catalog_archive else None,
                Path(args.template_root) if args.template_root else None,
            )
        )
    except (AdoptionError, OSError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

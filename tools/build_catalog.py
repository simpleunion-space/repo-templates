"""Build deterministic local snapshot artifacts for the template catalog."""

from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

if __package__:
    from .scripts.template_paths import (
        checked_path,
        filesystem_path,
        independent_file,
        local_path,
        portable_path,
        profile_output_path,
        run_git,
    )
    from .scripts.template_receipt import version as semver
else:
    from scripts.template_paths import (
        checked_path,
        filesystem_path,
        independent_file,
        local_path,
        portable_path,
        profile_output_path,
        run_git,
    )
    from scripts.template_receipt import version as semver

ARTIFACT_TYPE = "local-repository-template-catalog-build"
MANIFEST_SCHEMA_VERSION = 3
ARCHIVE_NAME = "repo-templates-catalog.tar.gz"
MANIFEST_NAME = "repo-templates-catalog-manifest.json"
ARCHIVE_ROOT = "repo-templates-catalog"
PROFILES = (
    "base",
    "net",
    "net-library",
    "net-cliapp",
    "net-apiapp",
    "net-webapp",
    "net-workerapp",
    "net-desktopapp",
    "net-unity",
    "mkdocs-site",
    "roadmap",
    "python",
    "python-library",
    "python-cliapp",
    "python-apiapp",
    "python-webapp",
    "python-workerapp",
    "iac-base",
    "ansible",
    "salt",
)
SNAPSHOT_OUTPUT_DIRECTORIES = frozenset(
    {"build", "builds", "reports", "release-assets", "release-source"}
)


@dataclass(frozen=True)
class CatalogBuildAssets:
    """Paths emitted by one local catalog build."""

    archive: Path
    manifest: Path


def build_catalog_assets(
    catalog_root: Path,
    output_directory: Path,
    *,
    profiles: tuple[str, ...] = PROFILES,
    indexed_paths: list[str] | None = None,
) -> CatalogBuildAssets:
    """Build a deterministic snapshot of tracked files as they exist on disk."""
    entries = catalog_paths(catalog_root, indexed_paths=indexed_paths)
    validate_catalog(entries, profiles)
    version_file = read_input(catalog_root, "VERSION")
    version = semver(version_file.decode("utf-8").strip())

    output_directory.mkdir(parents=True, exist_ok=True)
    archive = output_directory / ARCHIVE_NAME
    manifest = output_directory / MANIFEST_NAME

    write_archive(catalog_root, entries, {"VERSION": version_file}, archive)
    write_json(manifest, build_manifest(version, profiles))
    return CatalogBuildAssets(archive=archive, manifest=manifest)


def validate_catalog(entries: list[str], profiles: tuple[str, ...] = PROFILES) -> None:
    """Reject a selection missing the catalog version or a profile source."""
    if "VERSION" not in entries:
        raise ValueError("The snapshot must include tracked VERSION")
    for profile in profiles:
        if not any(path.startswith(f"src/{profile}-tmpl/") for path in entries):
            raise ValueError(f"missing tracked profile source in the snapshot: {profile}")


def local_snapshot_path(path: PurePosixPath) -> bool:
    """Keep local state and credential formats outside even tracked inputs."""
    parts = path.parts
    if local_path(path) or parts[0].casefold() in SNAPSHOT_OUTPUT_DIRECTORIES:
        return True
    if len(parts) < 3 or parts[0] != "src" or not parts[1].endswith("-tmpl"):
        return False
    profile = parts[1].removesuffix("-tmpl")
    if profile == "base":
        return profile_output_path(PurePosixPath(*parts[2:]), profile)
    if len(parts) >= 4 and parts[2] == "overlay":
        return profile_output_path(PurePosixPath(*parts[3:]), profile)
    return False


def read_input(root: Path, name: str) -> bytes:
    """Read a regular source file without traversing links or junctions."""
    path = filesystem_path(checked_path(root, portable_path(name, allow_tokens=True).parts))
    metadata = path.lstat()
    if not independent_file(metadata):
        raise ValueError(f"Unsafe snapshot input: {name}")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        same_file = not (metadata.st_ino and opened.st_ino) or os.path.samestat(metadata, opened)
        if not independent_file(opened) or not same_file:
            raise ValueError(f"Snapshot input changed while opening: {name}")
        return stream.read()


def tracked_paths(root: Path, *, env=None) -> list[str]:
    """Read tracked paths from the index, including staged additions."""
    settings = {
        key: value
        for key, value in (os.environ if env is None else env).items()
        if not key.upper().startswith("GIT_")
    }
    try:
        options = ("-c", f"safe.directory={root.resolve()}")
        if run_git(root, *options, "rev-parse", "--show-prefix", env=settings).stdout.strip():
            raise ValueError("The catalog must be the root of a Git working tree")
        data = run_git(root, *options, "ls-files", "-z", "--cached", env=settings).stdout
    except subprocess.CalledProcessError as error:
        raise ValueError("Cannot select catalog inputs from the Git index") from error
    return data.decode("utf-8").split("\0")[:-1]


def selection_paths(paths: list[str], *, strict=False) -> list[str]:
    """Validate portable names and exclude local files from snapshot inputs."""
    seen = set()
    spellings = {}
    selected = []
    for name in paths:
        path = portable_path(name, allow_tokens=True)
        if local_snapshot_path(path):
            if strict:
                raise ValueError(f"Local file is tracked in the release source: {name}")
            continue
        if name.casefold() in seen:
            raise ValueError(f"Duplicate snapshot path: {name}")
        seen.add(name.casefold())
        for item in (path, *path.parents):
            spelling = item.as_posix()
            previous = spellings.setdefault(spelling.casefold(), spelling)
            if previous != spelling:
                raise ValueError(f"Case-insensitive snapshot path collision: {name}")
        selected.append(name)
    return sorted(selected)


def catalog_paths(root: Path, *, indexed_paths=None, strict=False, env=None) -> list[str]:
    """Check selected paths against the working tree and omit deleted files locally."""
    candidates = tracked_paths(root, env=env) if indexed_paths is None else indexed_paths
    entries = []
    for name in selection_paths(candidates, strict=strict):
        try:
            path = checked_path(root, PurePosixPath(name).parts)
            info = filesystem_path(path).lstat()
        except FileNotFoundError:
            if strict:
                raise ValueError(f"Tracked snapshot input is missing: {name}") from None
            continue
        except ValueError as error:
            raise ValueError(f"Unsafe snapshot input: {name}") from error
        if not independent_file(info):
            raise ValueError(f"Unsafe snapshot input: {name}")
        entries.append(name)
    return entries


def build_manifest(version, profiles) -> dict[str, object]:
    """Record the catalog and profile versions included in a snapshot."""
    return {
        "artifact_type": ARTIFACT_TYPE,
        "version": version,
        "profiles": [{"name": profile, "version": version} for profile in profiles],
        "schema_version": MANIFEST_SCHEMA_VERSION,
    }


def write_archive(
    catalog_root: Path, entries: list[str], checked: dict[str, bytes], archive: Path
) -> None:
    """Write the tar, reusing validated version bytes."""
    with (
        archive.open("wb") as archive_stream,
        gzip.GzipFile(
            filename="",
            mode="wb",
            fileobj=archive_stream,
            mtime=0,
        ) as compressed_stream,
        tarfile.open(
            fileobj=compressed_stream,
            mode="w",
            format=tarfile.GNU_FORMAT,
        ) as package,
    ):
        for relative_path in entries:
            contents = (
                checked[relative_path]
                if relative_path in checked
                else read_input(catalog_root, relative_path)
            )
            entry = tarfile.TarInfo(f"{ARCHIVE_ROOT}/{relative_path}")
            entry.gid = 0
            entry.gname = ""
            entry.mode = 0o644
            entry.mtime = 0
            entry.size = len(contents)
            entry.uid = 0
            entry.uname = ""
            package.addfile(entry, io.BytesIO(contents))


def write_json(path: Path, payload: dict[str, object]) -> None:
    """Write stable JSON without generated timestamps or host line endings."""
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse explicit local snapshot output paths."""
    parser = argparse.ArgumentParser(
        description="Build local repository-template snapshot artifacts.",
    )
    parser.add_argument("--catalog-root", type=Path, default=Path("."))
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--inputs-file", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Build artifacts and return a conventional process status."""
    args = parse_args(argv)
    try:
        indexed_paths = None
        if args.inputs_file:
            name = portable_path(args.inputs_file).as_posix()
            if not name.startswith("builds/tmp/"):
                raise ValueError("Catalog inputs must be passed through builds/tmp/")
            indexed_paths = read_input(args.catalog_root, name).decode("utf-8").split("\0")[:-1]
        assets = build_catalog_assets(
            args.catalog_root, args.output_dir, indexed_paths=indexed_paths
        )
    except (OSError, ValueError) as error:
        print(f"Catalog build failed: {error}", file=sys.stderr)
        return 1
    for asset in (assets.archive, assets.manifest):
        print(f"Built local catalog artifact: {asset.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

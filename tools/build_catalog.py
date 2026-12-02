"""Build deterministic local snapshot artifacts for the template catalog."""

from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import stat
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

if __package__:
    from .scripts.template_paths import local_path, portable_path
    from .scripts.template_receipt import version as semver
else:
    from scripts.template_paths import local_path, portable_path
    from scripts.template_receipt import version as semver

ARTIFACT_TYPE = "local-repository-template-catalog-build"
MANIFEST_SCHEMA_VERSION = 3
ARCHIVE_NAME = "repo-templates-catalog.tar.gz"
MANIFEST_NAME = "repo-templates-catalog-manifest.json"
ARCHIVE_ROOT = "repo-templates-catalog"
INVENTORY_NAME = "tools/catalog-files.txt"
INVENTORY_HEADER = "# repo-template snapshot inventory v1"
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
) -> CatalogBuildAssets:
    """Build a deterministic snapshot without reading Git metadata."""
    entries, inventory = catalog_inventory(catalog_root)
    validate_catalog(entries, profiles)
    version_file = read_input(catalog_root, "VERSION")
    version = semver(version_file.decode("utf-8").strip())

    output_directory.mkdir(parents=True, exist_ok=True)
    archive = output_directory / ARCHIVE_NAME
    manifest = output_directory / MANIFEST_NAME

    write_archive(
        catalog_root, entries, {INVENTORY_NAME: inventory, "VERSION": version_file}, archive
    )
    write_json(manifest, build_manifest(version, profiles))
    return CatalogBuildAssets(archive=archive, manifest=manifest)


def validate_catalog(entries: list[str], profiles: tuple[str, ...]) -> None:
    """Reject an inventory missing the catalog version or a profile source."""
    if "VERSION" not in entries:
        raise ValueError("The snapshot inventory must include VERSION")
    for profile in profiles:
        if not any(path.startswith(f"src/{profile}-tmpl/") for path in entries):
            raise ValueError(f"missing profile source in the snapshot inventory: {profile}")


def local_snapshot_path(path: PurePosixPath) -> bool:
    """Keep local state and credential formats outside even an explicit inventory."""
    return local_path(path) or any(
        part.casefold() in SNAPSHOT_OUTPUT_DIRECTORIES or part.casefold().endswith(".egg-info")
        for part in path.parts
    )


def read_input(root: Path, name: str) -> bytes:
    """Read a regular source file without traversing links or junctions."""
    parts = PurePosixPath(name).parts
    path = root
    for index, part in enumerate(parts):
        path /= part
        metadata = path.lstat()
        reparsed = getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        expected = stat.S_ISREG if index == len(parts) - 1 else stat.S_ISDIR
        if reparsed or not expected(metadata.st_mode):
            raise ValueError(f"Unsafe snapshot input: {name}")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        same_file = not (metadata.st_ino and opened.st_ino) or os.path.samestat(metadata, opened)
        if not stat.S_ISREG(opened.st_mode) or not same_file:
            raise ValueError(f"Snapshot input changed while opening: {name}")
        return stream.read()


def catalog_inventory(root: Path) -> tuple[list[str], bytes]:
    """Read the explicit source selection and validate portable path spelling."""
    data = read_input(root, INVENTORY_NAME)
    return parse_inventory(data), data


def parse_inventory(data: bytes) -> list[str]:
    """Validate the inventory read from a working tree or tagged archive."""
    lines = data.decode("utf-8").splitlines()
    if not lines or lines[0] != INVENTORY_HEADER:
        raise ValueError("Unsupported snapshot inventory format")
    paths = lines[1:]
    seen = set()
    for name in paths:
        try:
            path = portable_path(name, allow_tokens=True)
        except ValueError as error:
            raise ValueError(f"Invalid snapshot inventory path: {name!r}") from error
        if local_snapshot_path(path) or name.casefold() in seen:
            raise ValueError(f"Invalid or duplicate snapshot inventory path: {name!r}")
        seen.add(name.casefold())
    if INVENTORY_NAME not in paths:
        raise ValueError("The snapshot inventory must include itself")
    return sorted(paths)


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
    """Write the tar, reusing the validated inventory and version bytes."""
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
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Build artifacts and return a conventional process status."""
    args = parse_args(argv)
    try:
        assets = build_catalog_assets(args.catalog_root, args.output_dir)
    except (OSError, ValueError) as error:
        print(f"Catalog build failed: {error}", file=sys.stderr)
        return 1
    for asset in (assets.archive, assets.manifest):
        print(f"Built local catalog artifact: {asset.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

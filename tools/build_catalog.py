#!/usr/bin/env python3
"""Build deterministic local snapshot artifacts for the template catalog."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path

ARTIFACT_TYPE = "local-repository-template-catalog-build"
MANIFEST_SCHEMA_VERSION = 1
ARCHIVE_NAME = "repo-templates-catalog.tar.gz"
MANIFEST_NAME = "repo-templates-catalog-manifest.json"
CHECKSUMS_NAME = "SHA256SUMS"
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
EXCLUDED_DIRECTORIES = frozenset(
    {
        ".cache",
        ".git",
        ".pytest_cache",
        ".ruff_cache",
        ".tmp",
        ".venv",
        "__pycache__",
        "build",
        "builds",
        "reports",
        "release-assets",
        "release-source",
    },
)
EXCLUDED_FILES = frozenset({".DS_Store", "Desktop.ini", "Thumbs.db"})


@dataclass(frozen=True)
class CatalogBuildAssets:
    """Paths emitted by one local catalog build."""

    archive: Path
    manifest: Path
    checksums: Path


def build_catalog_assets(
    catalog_root: Path,
    output_directory: Path,
    *,
    profiles: tuple[str, ...] = PROFILES,
) -> CatalogBuildAssets:
    """Build a deterministic snapshot without reading Git metadata."""
    files = catalog_files(catalog_root)
    validate_catalog(catalog_root, profiles)

    output_directory.mkdir(parents=True, exist_ok=True)
    archive = output_directory / ARCHIVE_NAME
    manifest = output_directory / MANIFEST_NAME
    checksums = output_directory / CHECKSUMS_NAME

    write_archive(catalog_root, files, archive)
    write_json(manifest, build_manifest(catalog_root, files, profiles))
    write_checksums(checksums, (archive, manifest))
    return CatalogBuildAssets(archive=archive, manifest=manifest, checksums=checksums)


def validate_catalog(catalog_root: Path, profiles: tuple[str, ...]) -> None:
    """Reject missing profile sources before producing an incomplete snapshot."""
    for profile in profiles:
        template = catalog_root / "src" / f"{profile}-tmpl"
        if not template.is_dir():
            raise ValueError(f"missing profile source: {template}")


def catalog_files(catalog_root: Path) -> list[Path]:
    """Return portable snapshot files in stable archive order."""
    files: list[Path] = []
    for directory, directories, filenames in os.walk(catalog_root):
        directories[:] = sorted(name for name in directories if name not in EXCLUDED_DIRECTORIES)
        directory_path = Path(directory)
        for filename in sorted(filenames):
            path = directory_path / filename
            if not is_excluded(path.relative_to(catalog_root)):
                files.append(path)
    return sorted(files, key=lambda item: item.as_posix())


def is_excluded(relative_path: Path) -> bool:
    """Exclude local state and local build outputs from the source snapshot."""
    return (
        relative_path.name in EXCLUDED_FILES
        or relative_path.name.endswith(".pyc")
        or any(part in EXCLUDED_DIRECTORIES for part in relative_path.parts)
    )


def build_manifest(
    catalog_root: Path,
    files: list[Path],
    profiles: tuple[str, ...],
) -> dict[str, object]:
    """Describe the current catalog only through stable content hashes."""
    return {
        "artifact_type": ARTIFACT_TYPE,
        "version": (catalog_root / "VERSION").read_text(encoding="utf-8").strip(),
        "catalog_content_sha256": hash_files(catalog_root, files),
        "profiles": [
            {
                "content_sha256": hash_files(
                    catalog_root,
                    [
                        path
                        for path in files
                        if path.is_relative_to(
                            catalog_root / "src" / f"{profile}-tmpl",
                        )
                    ],
                ),
                "name": profile,
            }
            for profile in profiles
        ],
        "schema_version": MANIFEST_SCHEMA_VERSION,
    }


def hash_files(catalog_root: Path, files: list[Path]) -> str:
    """Hash archive paths and bytes independently of filesystem metadata."""
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(catalog_root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(64 * 1024), b""):
                digest.update(chunk)
        digest.update(b"\0")
    return digest.hexdigest()


def write_archive(catalog_root: Path, files: list[Path], archive: Path) -> None:
    """Write a gzip-compressed tar archive with fixed metadata."""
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
        for path in files:
            contents = path.read_bytes()
            relative_path = path.relative_to(catalog_root).as_posix()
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


def sha256_file(path: Path) -> str:
    """Return a SHA-256 checksum for a generated artifact."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_checksums(path: Path, assets: tuple[Path, Path]) -> None:
    """Write GNU-style checksums for portable local artifacts."""
    records = [f"{sha256_file(asset)}  {asset.name}" for asset in assets]
    path.write_text("\n".join(records) + "\n", encoding="utf-8", newline="\n")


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
    for asset in (assets.archive, assets.manifest, assets.checksums):
        print(f"Built local catalog artifact: {asset.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

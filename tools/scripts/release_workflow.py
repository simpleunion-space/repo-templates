"""Validate and build a tagged catalog release using the repository's checks."""

import argparse
import gzip
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from http.client import IncompleteRead
from pathlib import Path

from tools.build_catalog import INVENTORY_NAME, parse_inventory
from tools.generators.manifest import version
from tools.generators.release import git
from tools.scripts.ci_checks import check_inventory, command, reported_stage
from tools.scripts.release_publish import (
    RELEASE_HOSTS,
    check_gitverse_access,
    compare_published_archives,
    publish,
)
from tools.scripts.template_paths import portable_path

ASSET_DIRECTORY = Path("release-assets")
ARCHIVE_FORMAT_FILE = "tools/docker/release-archive.version"


def release_version(tag):
    if not tag.startswith("v"):
        raise ValueError("The release tag must start with v")
    return version(tag[1:])


def source(root, tag):
    """Validate the version recorded by the named release tag."""
    release = release_version(tag)
    ref = f"refs/tags/{tag}"
    tagged_version = git(root, "show", f"{ref}:VERSION").decode().strip()
    if release != version(tagged_version):
        raise ValueError(f"Release tag must equal v{tagged_version} from VERSION")
    return ref


def require_remote_tag(root, ref):
    """Avoid creating a release that implicitly adds a missing tag."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-remote", "--exit-code", "--refs", "origin", ref],
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode == 2:
        raise ValueError(f"Release tag {ref.removeprefix('refs/tags/')} is absent from origin")
    if result.returncode:
        raise ValueError("Could not read the release tag from origin")


def artifact_name(tag):
    return f"repo-templates-{tag.replace('+', '_')}.tar.gz"


def portable_tar(root, ref):
    """Use the archive format selected by the tagged snapshot."""
    if not git(root, "ls-tree", "--name-only", ref, "--", ARCHIVE_FORMAT_FILE).strip():
        return False
    if git(root, "show", f"{ref}:{ARCHIVE_FORMAT_FILE}").strip() != b"2":
        raise ValueError("Unsupported public release archive format")
    return True


def archive_files(package, archive_root):
    """Read the inventory of regular files beneath the expected archive root."""
    files = {}
    seen = set()
    for member in package.getmembers():
        path = portable_path(member.name, allow_tokens=True)
        if path.parts[0] != archive_root:
            raise ValueError(f"Unexpected public release archive root: {member.name}")
        if path.as_posix().casefold() in seen:
            raise ValueError(f"Duplicate entry in the public release archive: {member.name}")
        seen.add(path.as_posix().casefold())
        if member.isdir():
            continue
        if len(path.parts) < 2 or not member.isfile():
            raise ValueError(f"Invalid entry in the public release archive: {member.name}")
        files[path.relative_to(archive_root).as_posix()] = member
    return files


def archive_entry(package, files, name):
    if name not in files:
        raise ValueError(f"The public release archive is missing {name}")
    with package.extractfile(files[name]) as stream:
        return stream.read()


def validate_inventory(files, inventory):
    expected = set(parse_inventory(inventory))
    if files.keys() != expected:
        missing = sorted(expected.difference(files))
        extra = sorted(files.keys() - expected)
        raise ValueError(f"Public release inventory differs: missing={missing}, extra={extra}")


def normalize_tar(source, destination, archive_root):
    """Require the declared files and write portable tar metadata."""
    with tarfile.open(source, "r:") as original:
        files = archive_files(original, archive_root)
        validate_inventory(files, archive_entry(original, files, INVENTORY_NAME))
        with tarfile.open(fileobj=destination, mode="w|", format=tarfile.PAX_FORMAT) as release:
            for member in original.getmembers():
                member.mtime = 0
                member.pax_headers = {
                    key: value
                    for key, value in member.pax_headers.items()
                    if key not in {"comment", "mtime"}
                }
                if member.isdir():
                    release.addfile(member)
                else:
                    with original.extractfile(member) as content:
                        release.addfile(member, content)


def archive(root, tag, ref):
    output = root / ASSET_DIRECTORY
    output.mkdir(exist_ok=True)
    name = artifact_name(tag)
    archive_root = name.removesuffix(".tar.gz")
    with tempfile.TemporaryDirectory(prefix="archive-", dir=output) as temporary:
        scratch = Path(temporary)
        source_tar = scratch / "source.tar"
        git(
            root,
            "-c",
            "tar.umask=0002",
            "archive",
            "--format=tar",
            f"--prefix={archive_root}/",
            f"--output={source_tar}",
            ref,
        )
        compressed = scratch / name
        with (
            compressed.open("wb") as destination,
            gzip.GzipFile(filename="", fileobj=destination, mode="wb", mtime=0) as stream,
        ):
            if portable_tar(root, ref):
                normalize_tar(source_tar, stream, archive_root)
            else:
                with source_tar.open("rb") as original:
                    shutil.copyfileobj(original, stream)
        compressed.replace(output / name)


def release_archive(root, tag):
    release = release_version(tag)
    ref = f"refs/tags/{tag}"
    payload = root / ASSET_DIRECTORY / artifact_name(tag)
    if not payload.is_file() or payload.stat().st_size == 0:
        raise ValueError(f"The release archive {payload.name} is required")
    archive_root = payload.name.removesuffix(".tar.gz")
    with gzip.open(payload, "rb") as decoded, tarfile.open(fileobj=decoded, mode="r:") as package:
        files = archive_files(package, archive_root)
        if version(archive_entry(package, files, "VERSION").decode("utf-8").strip()) != release:
            raise ValueError(f"Release archive VERSION must match {tag}")
        if portable_tar(root, ref):
            marker = archive_entry(package, files, ARCHIVE_FORMAT_FILE).strip()
            if marker != b"2":
                raise ValueError("Unsupported public release archive format")
            inventory = archive_entry(package, files, INVENTORY_NAME)
            validate_inventory(files, inventory)
            if inventory != git(root, "show", f"{ref}:{INVENTORY_NAME}"):
                raise ValueError("Public release inventory differs from the tagged inventory")
        # Consume the gzip trailer, even when tar parsing stopped before the end.
        while decoded.read(1024 * 1024):
            pass
    return payload


def check_catalog(root):
    """Run the same catalog scripts inside a Linux CI job with an isolated toolchain."""
    if (root / INVENTORY_NAME).is_file():
        check_inventory(root)
    (root / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="release-tools-", dir=root / ".tmp") as temporary:
        directory = Path(temporary)
        python = directory / "venv/bin/python"
        gems = directory / "gems"
        env = {
            **os.environ,
            "GEM_HOME": str(gems),
            "PATH": os.pathsep.join((str(python.parent), str(gems / "bin"), os.environ["PATH"])),
        }
        env.pop("TEMPLATE_BUILD_CONFIGURATION", None)
        jekyll = (root / "tools/docker/jekyll.version").read_text(encoding="utf-8").strip()
        command(
            root,
            root,
            "Create toolchain environment",
            "venv",
            sys.executable,
            "-m",
            "venv",
            str(python.parents[1]),
        )
        command(
            root,
            root,
            "Install Python dependencies",
            "pip",
            python,
            "-m",
            "pip",
            "install",
            "--no-cache-dir",
            "-r",
            "tools/docker/requirements-dev.txt",
            env=env,
        )
        command(
            root,
            root,
            "Install site generator",
            "Jekyll",
            "gem",
            "install",
            "--no-document",
            "jekyll",
            "--version",
            jekyll,
            env=env,
        )
        for task in ("verify", "tests", "build"):
            task_env = (
                {**env, "TEMPLATE_BUILD_CONFIGURATION": "Release"} if task == "build" else env
            )
            command(
                root,
                root,
                f"Catalog {task}",
                task,
                python,
                f"tools/scripts/{task}.py",
                env=task_env,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage",
        choices=(
            "gitverse-preflight",
            "gitverse-compare",
            "source",
            "checks",
            "check-tree",
            "archive",
            "publish",
        ),
    )
    parser.add_argument("--host", choices=RELEASE_HOSTS)
    parser.add_argument("--source-root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if (args.stage == "publish") != bool(args.host):
        parser.error("--host is required only for publish")
    try:
        root = args.source_root.resolve()
        if args.stage == "check-tree":
            check_catalog(root)
            return
        tag = os.environ["RELEASE_TAG"]
        with reported_stage(root, "Verify release source", "Git"):
            ref = source(root, tag)
            print(f"Verified release version {tag}", flush=True)
        if args.stage == "gitverse-preflight":
            with reported_stage(root, "Check GitVerse release access", "GitVerse API"):
                check_gitverse_access(tag)
        elif args.stage == "gitverse-compare":
            with reported_stage(root, "Compare published release archives", "GitHub and GitVerse"):
                compare_published_archives(tag, artifact_name(tag))
        elif args.stage == "checks":
            check_catalog(root)
        elif args.stage == "archive":
            with reported_stage(root, "Build release archive", "Git archive"):
                archive(root, tag, ref)
        elif args.stage == "publish":
            with reported_stage(root, "Publish release", args.host):
                require_remote_tag(root, ref)
                payload = release_archive(root, tag)
                publish(args.host, tag, payload)
    except (
        OSError,
        EOFError,
        IncompleteRead,
        ValueError,
        TypeError,
        KeyError,
        subprocess.CalledProcessError,
        tarfile.TarError,
    ) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()

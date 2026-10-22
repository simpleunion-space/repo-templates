"""Replay a trusted version from the local catalog Git repository."""

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

if __package__:
    from .manifest import catalog_version, version, write_manifest
else:
    from manifest import catalog_version, version, write_manifest

CATALOG = Path(__file__).resolve().parents[2]


def git(root, *args, **options):
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    return subprocess.run(
        ["git", "-C", str(root), *args],
        env=env,
        check=True,
        capture_output=True,
        **options,
    ).stdout


def tag_commit(root, release):
    release = version(release)
    try:
        return (
            git(root, "rev-parse", "--verify", f"refs/tags/v{release}^{{commit}}").decode().strip()
        )
    except subprocess.CalledProcessError as error:
        raise ValueError(f"Local catalog tag v{release} is unavailable") from error


def render(root, release, commit, scratch, destination, args):
    """Run the generator from the tagged inputs and mark the rendered receipt."""
    archive = git(root, "archive", "--format=tar", "--prefix=catalog/", commit)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as stream:
        members = stream.getmembers()
        if any(not (item.isfile() or item.isdir()) for item in members):
            raise ValueError("Catalog archive must contain only regular files and directories")
        stream.extractall(scratch, filter="data")
    catalog = scratch / "catalog"
    if catalog_version(catalog) != release:
        raise ValueError(f"VERSION in tag v{release} does not match the tag")
    entry = catalog / "tools/generators/generate_repository.py"
    if not entry.is_file():
        raise ValueError(f"Catalog tag v{release} does not contain the Python generator")
    result = subprocess.run(
        [sys.executable, str(entry), *args, "--destination", str(destination)],
        capture_output=True,
        check=False,
    )
    if result.returncode:
        diagnostic = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(diagnostic or f"Generator for v{release} failed ({result.returncode})")
    receipt = json.loads((destination / "templates.json").read_text(encoding="utf-8"))
    if not receipt["templates"] or any(item["version"] != release for item in receipt["templates"]):
        raise ValueError("Tagged generator returned unexpected template versions")
    receipt["source"] = "release"
    write_manifest(destination, receipt)
    return receipt


def generate(release, destination, args, *, named=False):
    # The recorded publication is prepared before creating the public destination.
    assert_empty(destination)
    if named and destination.exists():
        raise ValueError("Destination must not exist")
    commit = tag_commit(CATALOG, release)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".template-release-", dir=destination.parent) as temp:
        scratch = Path(temp)
        rendered = scratch / "result"
        render(CATALOG, release, commit, scratch, rendered, args)
        if named:
            if __package__:
                from .named import publish_new
            else:
                from named import publish_new
            publish_new(rendered, destination)
        else:
            publish(rendered, destination)


def assert_empty(destination):
    if (
        destination.is_symlink()
        or getattr(destination, "is_junction", lambda: False)()
        or (destination.exists() and (not destination.is_dir() or any(destination.iterdir())))
    ):
        raise ValueError("Destination must be empty")


def publish(source, destination):
    assert_empty(destination)
    if not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.mkdir()
    for origin in sorted(source.rglob("*")):
        target = destination / origin.relative_to(source)
        if origin.is_dir():
            target.mkdir()
        else:
            with origin.open("rb") as input_file, target.open("xb") as output_file:
                shutil.copyfileobj(input_file, output_file)
            shutil.copymode(origin, target)

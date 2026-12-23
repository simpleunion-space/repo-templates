"""Replay a trusted version from the local catalog Git repository."""

import errno
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

if __package__:
    from .manifest import catalog_version, version, write_manifest
else:
    from manifest import catalog_version, version, write_manifest

CATALOG = Path(__file__).resolve().parents[2]
RETRY_DELAYS = (0.1, 0.3, 0.7, 1.5, None)
CHILD_RENAME_ERROR = re.compile(r"\[(?:WinError (?:5|32|33)|Errno (?:13|16))\]")


def child_environment():
    """Keep publication and Unity credentials away from replay subprocesses."""
    excluded = {
        "GITHUB_TOKEN",
        "REPO_RELEASE_TOKEN",
        "UNITY_SERVICE_ACCOUNT_ID",
        "UNITY_SERVICE_ACCOUNT_SECRET",
        "UNITY_ENV_FILE",
        "PUBLISH_ENV_FILE",
        "MAKEFLAGS",
        "MAKEOVERRIDES",
        "MFLAGS",
        "GNUMAKEFLAGS",
    }
    return {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in excluded
        and not key.upper().endswith("_API_TOKEN")
        and not key.upper().startswith("GIT_")
    }


def git(root, *args, **options):
    env = child_environment()
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    return subprocess.run(
        ["git", "-C", str(root), *args],
        env=env,
        check=True,
        capture_output=True,
        **options,
    ).stdout


def read_archive(root, release):
    """Read the catalog at the selected local release tag."""
    release = version(release)
    try:
        return git(root, "archive", "--format=tar", "--prefix=catalog/", f"refs/tags/v{release}")
    except subprocess.CalledProcessError as error:
        raise ValueError(f"Local catalog tag v{release} is unavailable") from error


def render(release, archive, scratch, destination, args):
    """Run the generator from the tagged inputs and mark the rendered receipt."""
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
    env = {**child_environment(), "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    for delay in RETRY_DELAYS:
        with tempfile.TemporaryDirectory(prefix="replay-", dir=scratch) as temporary:
            staged = Path(temporary) / "result"
            result = subprocess.run(
                [sys.executable, str(entry), *args, "--destination", str(staged)],
                env=env,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                check=False,
            )
            if not result.returncode:
                receipt = json.loads((staged / "templates.json").read_text(encoding="utf-8"))
                if not receipt["templates"] or any(
                    item["version"] != release for item in receipt["templates"]
                ):
                    raise ValueError("Tagged generator returned unexpected template versions")
                receipt["source"] = "release"
                write_manifest(staged, receipt)
                publish(staged, destination)
                return receipt
            diagnostic = result.stderr.strip()
            transient_rename = (
                " -> " in diagnostic
                and staged.parent.name in diagnostic
                and CHILD_RENAME_ERROR.search(diagnostic)
            )
            if delay is None or not transient_rename:
                raise ValueError(
                    diagnostic or f"Generator for v{release} failed ({result.returncode})"
                )
        time.sleep(delay)


def generate(release, destination, args, *, named=False):
    # The recorded publication is prepared before creating the public destination.
    assert_empty(destination)
    if named and destination.exists():
        raise ValueError("Destination must not exist")
    archive = read_archive(CATALOG, release)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".template-release-", dir=destination.parent) as temp:
        scratch = Path(temp)
        rendered = scratch / "result"
        render(release, archive, scratch, rendered, args)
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


def retry_rename(operation, source, destination, *, allow_empty=False):
    """Retry transient sharing failures while the destination can still be published."""
    for delay in RETRY_DELAYS:
        try:
            operation(source, destination)
            return
        except OSError as error:
            transient = (
                getattr(error, "winerror", None) in {5, 32, 33}
                if os.name == "nt"
                else sys.platform == "linux" and error.errno in {errno.EACCES, errno.EBUSY}
            )
            if delay is None or not transient:
                raise
            if allow_empty:
                assert_empty(destination)
            elif os.path.lexists(destination):
                raise
            time.sleep(delay)


def rename(source, destination):
    retry_rename(os.rename, source, destination)


def publish(source, destination):
    """Publish a staged tree as one unit, including to a pre-created empty directory."""
    assert_empty(destination)
    if os.name != "nt":
        # A concurrent publisher can never replace a nonempty directory.
        retry_rename(os.replace, source, destination, allow_empty=True)
        return
    was_empty = destination.exists()
    if was_empty:
        destination.rmdir()
    try:
        rename(source, destination)
    except OSError:
        if was_empty and not destination.exists() and not destination.is_symlink():
            destination.mkdir(exist_ok=True)
        raise

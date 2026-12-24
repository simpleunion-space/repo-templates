"""Replay a trusted version from the local catalog Git repository."""

import errno
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

if __package__:
    from ..scripts import template_paths
    from .manifest import catalog_version, version, write_manifest
else:
    from manifest import catalog_version, version, write_manifest
    from scripts import template_paths

CATALOG = Path(__file__).resolve().parents[2]
RETRY_DELAYS = (0.1, 0.3, 0.7, 1.5, None)
CHILD_RENAME_ERROR = re.compile(r"\[(?:WinError (?:5|32|33)|Errno (?:13|16))\]")
REPLAY_TIMEOUT = 300
GENERATOR_BOOTSTRAP = (
    "import runpy, sys; from pathlib import Path; "
    "entry = Path(sys.argv.pop(1)); sys.path.insert(0, str(entry.parent)); "
    "runpy.run_path(str(entry), run_name='__main__')"
)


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
        and not key.upper().startswith(("GIT_", "PYTHON"))
    }


def git(root, *args, **options):
    env = child_environment()
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    return template_paths.run_git(root, *args, env=env, **options).stdout


def read_archive(root, release):
    """Read the catalog at the selected local release tag."""
    release = version(release)
    try:
        return git(root, "archive", "--format=tar", "--prefix=catalog/", f"refs/tags/v{release}")
    except subprocess.CalledProcessError as error:
        message = (error.stderr or b"").decode("utf-8", errors="replace").strip()
        if "not a valid object name" in message.casefold():
            raise ValueError(f"Local catalog tag v{release} is unavailable") from error
        raise ValueError(
            f"Git archive v{release} failed in {template_paths.logical_path(root)} "
            f"(exit {error.returncode}): {message or 'no diagnostic'}"
        ) from error


def render(release, archive, scratch, destination, args):
    """Run the generator from the tagged inputs and mark the rendered receipt."""
    scratch = template_paths.filesystem_path(scratch)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as stream:
        members = stream.getmembers()
        if any(not (item.isfile() or item.isdir()) for item in members):
            raise ValueError("Catalog archive must contain only regular files and directories")
        paths = set()
        spellings = {}
        selected = []
        for member in members:
            path = template_paths.portable_path(member.name, allow_tokens=True)
            if path.parts[0] != "catalog":
                raise ValueError(f"Unexpected catalog archive path: {path}")
            if path.as_posix().casefold() in paths:
                raise ValueError(f"Case-insensitive catalog archive collision: {path}")
            paths.add(path.as_posix().casefold())
            for item in (path, *path.parents):
                spelling = item.as_posix()
                if spellings.setdefault(spelling.casefold(), spelling) != spelling:
                    raise ValueError(f"Case-insensitive catalog archive collision: {path}")
            selected.append((member, path))
        # Tar names contain slashes. Construct native paths explicitly, since
        # Windows extended paths reject the mixed separators used by extractall.
        for member, path in selected:
            target = scratch.joinpath(*path.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with stream.extractfile(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                if os.name != "nt":
                    target.chmod(0o755 if member.mode & 0o100 else 0o644)
    catalog = scratch / "catalog"
    if catalog_version(catalog) != release:
        raise ValueError(f"VERSION in tag v{release} does not match the tag")
    entry = catalog / "tools/generators/generate_repository.py"
    if not entry.is_file():
        raise ValueError(f"Catalog tag v{release} does not contain the Python generator")
    env = {**child_environment(), "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    for delay in RETRY_DELAYS:
        with tempfile.TemporaryDirectory(prefix="r-", dir=scratch) as temporary:
            staged = Path(temporary) / "result"
            # Historical generators may use the default system temporary directory.
            # A new child must import directly from the extracted version, including
            # when Windows cannot compute sys.path[0] from a long script argument.
            temporary_path = str(staged.parent)
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        "-c",
                        GENERATOR_BOOTSTRAP,
                        str(entry),
                        *args,
                        "--destination",
                        str(staged),
                    ],
                    env={
                        **env,
                        "TEMP": temporary_path,
                        "TMP": temporary_path,
                        "TMPDIR": temporary_path,
                    },
                    encoding="utf-8",
                    errors="replace",
                    capture_output=True,
                    check=False,
                    timeout=REPLAY_TIMEOUT,
                )
            except subprocess.TimeoutExpired as error:
                raise ValueError(
                    f"Generator for v{release} exceeded {REPLAY_TIMEOUT} seconds"
                ) from error
            except OSError as error:
                if os.name == "nt" and getattr(error, "winerror", None) in {206, 267}:
                    raise ValueError(
                        f"Cannot launch generator for v{release} from {Path.cwd()} "
                        f"(entry: {template_paths.windows_length(entry)} UTF-16 units, "
                        f"staging: {template_paths.windows_length(staged)}): {error}. "
                        "Use a shorter catalog working directory."
                    ) from error
                raise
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
    destination = template_paths.filesystem_path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tr-", dir=destination.parent) as temp:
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
    destination = template_paths.filesystem_path(destination)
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
            if delay is None or not transient_rename_error(error):
                raise
            if allow_empty:
                assert_empty(destination)
            elif os.path.lexists(destination):
                raise
            time.sleep(delay)


def transient_rename_error(error):
    return (
        getattr(error, "winerror", None) in {5, 32, 33}
        if os.name == "nt"
        else sys.platform == "linux" and error.errno in {errno.EACCES, errno.EBUSY}
    )


def rename(source, destination):
    retry_rename(
        os.rename,
        template_paths.filesystem_path(source),
        template_paths.filesystem_path(destination),
    )


def publish(source, destination):
    """Publish a staged tree as one unit, including to a pre-created empty directory."""
    source = template_paths.filesystem_path(source)
    destination = template_paths.filesystem_path(destination)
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

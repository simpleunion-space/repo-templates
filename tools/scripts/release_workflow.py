"""Prepare a checked local release before tagging and publish its reviewed artifacts."""

import argparse
import gzip
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from http.client import IncompleteRead
from pathlib import Path
from uuid import uuid4

from tools.build_catalog import local_snapshot_path, selection_paths
from tools.generators.manifest import version
from tools.generators.release import git
from tools.scripts.build_output import lock_build, staged_build
from tools.scripts.ci_checks import local_release_checks
from tools.scripts.release_config import (
    HOSTS,
    credentials,
    remote_url,
    repository_for_remote,
    unity_env_file,
    without_publication_credentials,
)
from tools.scripts.release_pages import publish_site, read_site, validate_site
from tools.scripts.release_publish import (
    RELEASE_HOSTS,
    preflight,
    publish,
    verify_published,
)
from tools.scripts.template_paths import checked_path, is_link, local_path, portable_path

ASSET_DIRECTORY = Path("release-assets")
ARCHIVE_FORMAT_FILE = "tools/docker/release-archive.version"
LEGACY_INVENTORY_NAME = "tools/catalog-files.txt"
LEGACY_INVENTORY_HEADER = "# repo-template snapshot inventory v1"
PREPARATION = "preparation.json"


def release_version(tag):
    if not tag.startswith("v"):
        raise ValueError("The release tag must start with v")
    return version(tag[1:])


def verify_version(root, tag, ref):
    """Validate the version recorded by the chosen source snapshot."""
    release = release_version(tag)
    tagged_version = git(root, "show", f"{ref}:VERSION").decode().strip()
    if release != version(tagged_version):
        raise ValueError(f"Release tag must equal v{tagged_version} from VERSION")
    return ref


def source(root, tag):
    """Validate the version recorded by the named local release tag."""
    try:
        return verify_version(root, tag, f"refs/tags/{tag}")
    except subprocess.CalledProcessError as error:
        raise ValueError(f"Local release tag {tag} or its VERSION is unavailable") from error


def artifact_name(tag):
    return f"repo-templates-{tag.replace('+', '_')}.tar.gz"


def archive_format(root, ref):
    """Use the archive format selected by the tagged snapshot."""
    if not git(root, "ls-tree", "--name-only", ref, "--", ARCHIVE_FORMAT_FILE).strip():
        return 1
    marker = git(root, "show", f"{ref}:{ARCHIVE_FORMAT_FILE}").strip()
    if marker not in {b"2", b"3"}:
        raise ValueError("Unsupported public release archive format")
    return int(marker)


def public_paths(root, ref):
    """Use the committed file set of the selected release version."""
    data = git(root, "ls-tree", "-r", "--name-only", "-z", ref)
    return set(selection_paths(data.decode("utf-8").split("\0")[:-1], strict=True))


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


def legacy_inventory(inventory):
    """Read the explicit inventory used in historical format-2 releases."""
    lines = inventory.decode("utf-8").splitlines()
    if not lines or lines[0] != LEGACY_INVENTORY_HEADER:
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
    if LEGACY_INVENTORY_NAME not in paths:
        raise ValueError("The snapshot inventory must include itself")
    return set(paths)


def validate_inventory(files, expected):
    if files.keys() != expected:
        missing = sorted(expected.difference(files))
        extra = sorted(files.keys() - expected)
        raise ValueError(f"Public release inventory differs: missing={missing}, extra={extra}")


def normalize_tar(source, destination, archive_root, expected):
    """Require the declared files and write portable tar metadata."""
    with tarfile.open(source, "r:") as original:
        files = archive_files(original, archive_root)
        if expected is None:
            expected = legacy_inventory(archive_entry(original, files, LEGACY_INVENTORY_NAME))
        validate_inventory(files, expected)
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
    format_version = archive_format(root, ref)
    expected = public_paths(root, ref) if format_version == 3 else None
    with tempfile.TemporaryDirectory(prefix="archive-", dir=output) as temporary:
        scratch = Path(temporary)
        source_tar = scratch / "source.tar"
        git(
            root,
            "-c",
            "tar.umask=0002",
            "-c",
            "core.autocrlf=false",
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
            if format_version >= 2:
                normalize_tar(source_tar, stream, archive_root, expected)
            else:
                with source_tar.open("rb") as original:
                    shutil.copyfileobj(original, stream)
        compressed.replace(output / name)


def release_archive(root, tag, payload=None, *, ref=None):
    release = release_version(tag)
    ref = ref or f"refs/tags/{tag}"
    payload = payload or root / ASSET_DIRECTORY / artifact_name(tag)
    if not payload.is_file() or payload.stat().st_size == 0:
        raise ValueError(f"The release archive {payload.name} is required")
    archive_root = payload.name.removesuffix(".tar.gz")
    with gzip.open(payload, "rb") as decoded, tarfile.open(fileobj=decoded, mode="r:") as package:
        files = archive_files(package, archive_root)
        if version(archive_entry(package, files, "VERSION").decode("utf-8").strip()) != release:
            raise ValueError(f"Release archive VERSION must match {tag}")
        format_version = archive_format(root, ref)
        if format_version >= 2:
            marker = archive_entry(package, files, ARCHIVE_FORMAT_FILE).strip()
            if marker != str(format_version).encode("ascii"):
                raise ValueError("Unsupported public release archive format")
        if format_version == 2:
            inventory = archive_entry(package, files, LEGACY_INVENTORY_NAME)
            validate_inventory(files, legacy_inventory(inventory))
            if inventory != git(root, "show", f"{ref}:{LEGACY_INVENTORY_NAME}"):
                raise ValueError("Public release inventory differs from the tagged inventory")
        elif format_version == 3:
            validate_inventory(files, public_paths(root, ref))
        # Consume the gzip trailer, even when tar parsing stopped before the end.
        while decoded.read(1024 * 1024):
            pass
    return payload


def archive_contents(package, archive_root):
    files = archive_files(package, archive_root)
    return {
        name: (member.mode, archive_entry(package, files, name)) for name, member in files.items()
    }


def verify_prepared_archive(root, tag, ref, payload):
    """Compare reviewed file contents and modes with the source version."""
    release_archive(root, tag, payload, ref=ref)
    archive_root = artifact_name(tag).removesuffix(".tar.gz")
    raw = git(
        root,
        "-c",
        "tar.umask=0002",
        "-c",
        "core.autocrlf=false",
        "archive",
        "--format=tar",
        f"--prefix={archive_root}/",
        ref,
    )
    with (
        tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tagged,
        tarfile.open(payload) as prepared,
    ):
        if archive_contents(tagged, archive_root) != archive_contents(prepared, archive_root):
            raise ValueError(f"Prepared release contents differ from {tag} in the selected source")


def publication_run(root):
    run_id = uuid4().hex[:12]
    work = checked_path(root, (".tmp", "publication", run_id))
    work.mkdir(parents=True)
    report = checked_path(root, ("reports", "publication", run_id, "report.md"))
    report.parent.mkdir(parents=True)
    return run_id, work, report


def output_path(root, tag):
    release_version(tag)
    return checked_path(root, ("builds", "publication", "release", tag))


def publication_lock(root):
    folder = checked_path(root, (".tmp", "publication"))
    folder.mkdir(parents=True, exist_ok=True)
    return lock_build(folder / "publication.lock")


def read_tree(root):
    """Read only regular, portable files from a prepared artifact tree."""
    if not root.is_dir() or is_link(root.lstat()):
        raise ValueError(f"Missing or redirected preparation directory: {root}")
    files = {}
    for path in sorted(root.rglob("*")):
        relative = portable_path(path.relative_to(root).as_posix())
        info = path.lstat()
        if is_link(info) or local_path(relative):
            raise ValueError(f"Invalid prepared artifact: {relative}")
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Invalid prepared file: {relative}")
        files[relative.as_posix()] = path.read_bytes()
    return files


def write_tree(root, files):
    for name, contents in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)


def write_report(report, task, tag, status, rows, work):
    lines = [
        f"# {task} {tag}",
        "",
        f"Status: **{status}**",
        f"Local run: `{work}`",
        "",
        "| Stage | Status |",
        "| --- | --- |",
        *(f"| {stage} | {result} |" for stage, result in rows),
    ]
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Publication report: {report}")


def copy_evidence(checkout, report):
    try:
        for file in (checkout / "reports").rglob("report.md"):
            target = report.parent / "checks" / file.relative_to(checkout / "reports")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
    except OSError as error:
        print(
            f"Could not copy check reports; evidence remains in {checkout / 'reports'}: {error}",
            file=sys.stderr,
        )


def prepare(root, environment):
    """Build from the committed version before its owner creates the tag."""
    if git(root, "status", "--porcelain", "--untracked-files=normal").strip():
        raise ValueError("Commit the catalog changes before preparing a release")
    tag = "v" + version(git(root, "show", "HEAD:VERSION").decode().strip())
    _, work, report = publication_run(root)
    checkout = work / "source"
    rows = []
    status = "FAIL"
    stage = "Prepare committed source"
    try:
        git(root, "clone", "--quiet", "--no-hardlinks", "--no-checkout", str(root), str(checkout))
        git(checkout, "checkout", "--quiet", "--detach", "HEAD")
        verify_version(checkout, tag, "HEAD")
        rows.append((stage, "PASS"))
        stage = "Local catalog and profile checks"
        env = without_publication_credentials(environment)
        env["UNITY_ENV_FILE"] = str(unity_env_file(root, environment))
        env["COMPOSE_DISABLE_ENV_FILE"] = "1"
        env["TEMPLATE_SITE_BASEURL"] = "/repo-templates"
        local_release_checks(checkout, env)
        rows.append((stage, "PASS"))
        stage = "Prepare reviewed archive and site"
        archive(checkout, tag, "HEAD")
        payload = release_archive(checkout, tag, ref="HEAD")
        site = read_site(checkout / "builds/site/release")
        validate_site(site, release_version(tag))
        files = {f"site/{name}": contents for name, contents in site.items()}
        files[payload.name] = payload.read_bytes()
        files[PREPARATION] = (json.dumps({"tag": tag, "run": work.name}, indent=2) + "\n").encode(
            "utf-8"
        )
        reference = work / "prepared"
        reference.mkdir()
        write_tree(reference, files)
        destination = output_path(root, tag)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # A failed or interrupted preparation must not replace the previous successful release.
        rows.append((stage, "PASS"))
        stage = "Save reviewed materials"
        copy_evidence(checkout, report)
        write_report(report, "Prepare release", tag, "PASS", [*rows, (stage, "PASS")], work)
        with staged_build(destination) as staging:
            write_tree(staging, files)
        status = "PASS"
        print(f"Review prepared release: {destination}")
    finally:
        if status != "PASS":
            rows.append((stage, "FAIL"))
            copy_evidence(checkout, report)
            write_report(report, "Prepare release", tag, status, rows, work)
    return tag


def reviewed_materials(root, tag):
    files = read_tree(output_path(root, tag))
    try:
        receipt = json.loads(files[PREPARATION])
        run = receipt["run"]
        if receipt["tag"] != tag or not re.fullmatch(r"[0-9a-f]{12}", run):
            raise ValueError("The preparation record does not match the requested release")
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("Invalid preparation record") from error
    reference = checked_path(root, (".tmp", "publication", run, "prepared"))
    evidence = checked_path(root, ("reports", "publication", run, "report.md"))
    if (
        not evidence.is_file()
        or "Status: **PASS**" not in evidence.read_text(encoding="utf-8").splitlines()
    ):
        raise ValueError("The release must have a successful local preparation report")
    if files != read_tree(reference):
        raise ValueError("Prepared materials changed after local preparation; prepare again")
    return files


def verify_remote_tag(root, host, tag, repository, payload):
    """Fetch only the named remote version to a disposable Git repository."""
    ref = f"refs/tags/{tag}"
    try:
        git(repository, "fetch", "--quiet", "--no-tags", "--depth=1", remote_url(root, host), ref)
    except subprocess.CalledProcessError as error:
        raise ValueError(
            f"Could not fetch release tag {tag} from {host}; push it before publication"
        ) from error
    verify_version(repository, tag, "FETCH_HEAD")
    verify_prepared_archive(repository, tag, "FETCH_HEAD", payload)


@contextmanager
def api_environment(values):
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def publish_prepared(root, tag, environment):
    release_version(tag)
    _, work, report = publication_run(root)
    rows = []
    stage = "Validate reviewed release"
    status = "FAIL"
    try:
        ref = source(root, tag)
        files = reviewed_materials(root, tag)
        materials = work / "materials"
        materials.mkdir()
        write_tree(materials, files)
        payload = materials / artifact_name(tag)
        verify_prepared_archive(root, tag, ref, payload)
        validate_site(read_site(materials / "site"), release_version(tag))
        rows.append((stage, "PASS"))

        stage = "Check publication destinations, credentials and remote tags"
        tokens = credentials(root, environment)
        remote = work / "remote"
        remote.mkdir()
        git(remote, "init", "--quiet")
        repositories = {host: repository_for_remote(root, host) for host in RELEASE_HOSTS}
        for host in RELEASE_HOSTS:
            verify_remote_tag(root, host, tag, remote, payload)
        values = {**tokens, **{HOSTS[host][2]: repo for host, repo in repositories.items()}}
        with api_environment(values):
            for host in RELEASE_HOSTS:
                preflight(host, tag)
            rows.append((stage, "PASS"))
            for host in RELEASE_HOSTS:
                stage = f"Publish release on {host}"
                publish(host, tag, payload)
                rows.append((stage, "PASS"))
            for host in RELEASE_HOSTS:
                stage = f"Verify published archive on {host}"
                verify_published(host, tag, payload)
                rows.append((stage, "PASS"))
        page_failures = []
        for host in ("github", "gitverse"):
            stage = f"Publish and verify Pages on {host}"
            try:
                publish_site(root, host, materials / "site", release_version(tag))
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                print(f"{stage}: {error}", file=sys.stderr)
                rows.append((stage, "FAIL"))
                page_failures.append(host)
            else:
                rows.append((stage, "PASS"))
        if page_failures:
            stage = "Verify all Pages deployments"
            raise ValueError(
                f"Pages publication incomplete: {', '.join(page_failures)}. Retry publication."
            )
        status = "PASS"
    finally:
        if status != "PASS":
            rows.append((stage, "FAIL"))
        write_report(report, "Publish release", tag, status, rows, work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "publish"))
    args = parser.parse_args()
    try:
        root = Path.cwd().resolve()
        with publication_lock(root):
            if args.stage == "prepare":
                prepare(root, os.environ)
            else:
                publish_prepared(root, os.environ.get("RELEASE_TAG", ""), os.environ)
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

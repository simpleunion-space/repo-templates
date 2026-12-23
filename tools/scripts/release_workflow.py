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
import zipfile
from contextlib import contextmanager
from http.client import IncompleteRead
from pathlib import Path
from uuid import uuid4

from tools.build_catalog import local_snapshot_path, selection_paths
from tools.generators.manifest import version
from tools.generators.release import git
from tools.scripts.build_output import lock_build, recover_outputs, staged_build
from tools.scripts.ci_checks import local_release_checks
from tools.scripts.release_config import (
    HOSTS,
    credentials,
    https_remote,
    public_git,
    repository_for_remote,
    unity_env_file,
    without_publication_credentials,
)
from tools.scripts.release_pages import read_site, validate_site
from tools.scripts.release_publish import (
    RELEASE_HOSTS,
    ApiError,
    complete_release,
    preflight,
    publish,
    verify_published,
)
from tools.scripts.template_paths import checked_path, portable_path

ASSET_DIRECTORY = Path("release-assets")
ARCHIVE_FORMAT_FILE = "tools/docker/release-archive.version"
LEGACY_INVENTORY_NAME = "tools/catalog-files.txt"
LEGACY_INVENTORY_HEADER = "# repo-template snapshot inventory v1"
PREPARATION = "preparation.json"
PREPARATION_SCHEMA = 2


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


def zip_name(tag):
    return artifact_name(tag).removesuffix(".tar.gz") + ".zip"


def archive_names(tag):
    return artifact_name(tag), zip_name(tag)


def archive_format(root, ref):
    """Use the archive format selected by the tagged snapshot."""
    if not git(root, "ls-tree", "--name-only", ref, "--", ARCHIVE_FORMAT_FILE).strip():
        return 1
    marker = git(root, "show", f"{ref}:{ARCHIVE_FORMAT_FILE}").strip()
    if marker not in {b"2", b"3", b"4"}:
        raise ValueError("Unsupported public release archive format")
    return int(marker)


def public_paths(root, ref):
    """Use the committed file set of the selected release version."""
    data = git(root, "ls-tree", "-r", "--name-only", "-z", ref)
    return set(selection_paths(data.decode("utf-8").split("\0")[:-1], strict=True))


def archive_members(package, archive_root):
    """Validate the complete path tree, including directories and file types."""
    members = {}
    for member in package.getmembers():
        path = portable_path(member.name, allow_tokens=True)
        if path.parts[0] != archive_root:
            raise ValueError(f"Unexpected public release archive root: {member.name}")
        key = path.as_posix().casefold()
        if key in members:
            raise ValueError(f"Duplicate entry in the public release archive: {member.name}")
        if not member.isdir() and (len(path.parts) < 2 or not member.isfile()):
            raise ValueError(f"Invalid entry in the public release archive: {member.name}")
        members[key] = (path, member)
    for path, _ in members.values():
        if len(path.parts) == 1:
            continue
        for parent in path.parents:
            if not parent.parts:
                break
            found = members.get(parent.as_posix().casefold())
            if found is not None and (found[0] != parent or not found[1].isdir()):
                raise ValueError(f"Invalid archive parent: {parent}")
    return {path.as_posix(): member for path, member in members.values()}


def archive_files(package, archive_root):
    return {
        name.removeprefix(archive_root + "/"): member
        for name, member in archive_members(package, archive_root).items()
        if member.isfile()
    }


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


def normalize_tar(source, destination, archive_root, expected, *, standard_modes=False):
    """Require the declared files and write portable tar metadata."""
    with tarfile.open(source, "r:") as original:
        files = archive_files(original, archive_root)
        if expected is None:
            expected = legacy_inventory(archive_entry(original, files, LEGACY_INVENTORY_NAME))
        validate_inventory(files, expected)
        with tarfile.open(fileobj=destination, mode="w|", format=tarfile.PAX_FORMAT) as release:
            for member in original.getmembers():
                member.mtime = 0
                if standard_modes:
                    member.mode = 0o755 if member.isdir() or member.mode & 0o111 else 0o644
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
    expected = public_paths(root, ref) if format_version >= 3 else None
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
                normalize_tar(
                    source_tar, stream, archive_root, expected, standard_modes=format_version >= 4
                )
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
        elif format_version >= 3:
            validate_inventory(files, public_paths(root, ref))
        # Consume the gzip trailer, even when tar parsing stopped before the end.
        while decoded.read(1024 * 1024):
            pass
    return payload


def archive_contents(package, archive_root):
    result = {}
    for name, member in archive_members(package, archive_root).items():
        if member.isdir():
            result[name] = ("directory", b"")
        else:
            with package.extractfile(member) as stream:
                result[name] = ("file", stream.read())
    return result


def verify_prepared_archive(root, tag, ref, payload):
    """Compare reviewed paths, types and file contents with the source version."""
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


def tar_tree(payload):
    """Read the portable tree and retain standard UNIX modes for ZIP creation."""
    archive_root = payload.name.removesuffix(".tar.gz")
    with tarfile.open(payload) as package:
        tree = {}
        for name, member in archive_members(package, archive_root).items():
            if member.isdir():
                tree[name] = (stat.S_IFDIR | member.mode, b"")
            else:
                with package.extractfile(member) as stream:
                    tree[name] = (stat.S_IFREG | member.mode, stream.read())
    return tree


def create_release_zip(payload):
    """Create a deterministic ZIP from the verified TAR.GZ tree."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as package:
        for name, (mode, contents) in sorted(tar_tree(payload).items()):
            directory = stat.S_ISDIR(mode)
            info = zipfile.ZipInfo(name + "/" if directory else name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (mode << 16) | (0x10 if directory else 0)
            package.writestr(info, contents, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return output.getvalue()


def verify_release_zip(payload, contents):
    """Check every ZIP entry against the verified TAR.GZ, without extracting files."""
    archive_root = payload.name.removesuffix(".tar.gz")
    tree = {}
    seen = set()
    with zipfile.ZipFile(io.BytesIO(contents)) as package:
        for member in package.infolist():
            name = member.filename.removesuffix("/")
            path = portable_path(name, allow_tokens=True)
            directory = member.is_dir()
            mode = member.external_attr >> 16
            if (
                path.parts[0] != archive_root
                or name.casefold() in seen
                or member.create_system != 3
                or (directory and (not stat.S_ISDIR(mode) or member.file_size != 0))
                or (not directory and not stat.S_ISREG(mode))
            ):
                raise ValueError(f"Invalid entry in the public ZIP archive: {name}")
            seen.add(name.casefold())
            tree[name] = (mode, package.read(member))

    def content_tree(entries):
        return {name: (stat.S_IFMT(mode), data) for name, (mode, data) in entries.items()}

    if content_tree(tree) != content_tree(tar_tree(payload)):
        raise ValueError("Prepared ZIP contents differ from the TAR.GZ archive")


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
    folder = checked_path(root, ("builds", "publication"))
    folder.mkdir(parents=True, exist_ok=True)
    return lock_build(folder / "publication.lock")


def read_release_files(root, tag):
    """Read the archives and preparation record, allowing an older TAR.GZ-only bundle."""
    files = {}
    for name in (PREPARATION, *archive_names(tag)):
        path = checked_path(root, (name,))
        if name == zip_name(tag) and not path.exists():
            continue
        if not path.exists() or not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(f"Missing or invalid prepared file: {name}")
        files[name] = path.read_bytes()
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
    reports = checked_path(checkout, ("reports",))
    for file in reports.rglob("report.md"):
        relative = file.relative_to(reports)
        checked = checked_path(reports, relative.parts)
        if not stat.S_ISREG(checked.lstat().st_mode):
            raise ValueError(f"Invalid check report: {relative.as_posix()}")
        target = report.parent / "checks" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(checked, target)


def record_failure(report, task, tag, rows, work):
    """Keep the original failure when even the report cannot be written."""
    try:
        write_report(report, task, tag, "FAIL", rows, work)
    except OSError as error:
        print(f"Could not record failure in {report}: {error}", file=sys.stderr)


def reference_path(root, tag, receipt):
    run = receipt["run"]
    if receipt.get("schemaVersion") == PREPARATION_SCHEMA:
        return checked_path(root, ("builds", "publication", "reviewed", tag, run))
    if "schemaVersion" in receipt:
        raise ValueError("Unsupported preparation record format")
    return checked_path(root, (".tmp", "publication", run, "prepared"))


def recover_prepared_output(root, tag):
    output = output_path(root, tag)
    if output.parent.is_dir():
        work = output.with_name(f".{output.name}.build")
        if os.path.lexists(work):
            with lock_build(work.with_suffix(work.suffix + ".lock")):
                recover_outputs(work, {"artifact": output})
    return output


def save_prepared_materials(root, tag, work, report, files, rows):
    receipt = {"schemaVersion": PREPARATION_SCHEMA, "tag": tag, "run": work.name}
    files[PREPARATION] = (json.dumps(receipt, indent=2) + "\n").encode("utf-8")
    reference = reference_path(root, tag, receipt)
    reference.mkdir(parents=True)
    write_tree(reference, files)
    destination = output_path(root, tag)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with staged_build(destination) as staging:
        write_tree(staging, files)
    # The receipt is now installed and the replacement journal is cleared.
    write_report(
        report, "Prepare release", tag, "PASS", [*rows, ("Save reviewed materials", "PASS")], work
    )
    print(f"Review prepared release: {destination}")


def check_changelogs(checkout, tag):
    release = release_version(tag)
    for suffix in ("", "_EN"):
        name = f"CHANGELOG{suffix}.md"
        original = (checkout / name).read_text(encoding="utf-8")
        page = (checkout / "docs" / f"changelog{suffix}.md").read_text(encoding="utf-8")
        heading = re.search(r"(?m)^## (.+)$", original)
        if (
            not heading
            or heading.group(1).strip() != release
            or original.strip() != page.split("---", 2)[-1].strip()
        ):
            raise ValueError(
                f"{name} and its site page must start with release {release} and agree"
            )


def prepare(root, environment):
    """Build from the committed version before its owner creates the tag."""
    if tag := environment.get("RELEASE_TAG"):
        return prepare_existing(root, tag)
    if git(root, "status", "--porcelain", "--untracked-files=normal").strip():
        raise ValueError("Commit the catalog changes before preparing a release")
    tag = "v" + version(git(root, "show", "HEAD:VERSION").decode().strip())
    if git(root, "tag", "--list", tag).strip():
        raise ValueError(
            f"Release tag {tag} already exists; use release-prepare TAG={tag} to review or supplement it"
        )
    _, work, report = publication_run(root)
    checkout = work / "source"
    rows = []
    status = "FAIL"
    stage = "Prepare committed source"
    try:
        git(root, "clone", "--quiet", "--no-hardlinks", "--no-checkout", str(root), str(checkout))
        git(checkout, "checkout", "--quiet", "--detach", "HEAD")
        verify_version(checkout, tag, "HEAD")
        check_changelogs(checkout, tag)
        rows.append((stage, "PASS"))
        stage = "Local catalog and profile checks"
        env = without_publication_credentials(environment)
        env["UNITY_ENV_FILE"] = str(unity_env_file(root, environment))
        env["COMPOSE_DISABLE_ENV_FILE"] = "1"
        env["TEMPLATE_SITE_BASEURL"] = "/repo-templates"
        local_release_checks(checkout, env)
        if git(checkout, "status", "--porcelain", "--untracked-files=normal").strip():
            raise ValueError("Release checks changed the checked-out source")
        rows.append((stage, "PASS"))
        stage = "Prepare reviewed archives and site"
        archive(checkout, tag, "HEAD")
        payload = release_archive(checkout, tag, ref="HEAD")
        zip_data = create_release_zip(payload)
        verify_release_zip(payload, zip_data)
        site = read_site(checkout / "builds/site/release")
        validate_site(site, release_version(tag))
        files = {f"site/{name}": contents for name, contents in site.items()}
        files[payload.name] = payload.read_bytes()
        files[zip_name(tag)] = zip_data
        # A failed or interrupted preparation must not replace the previous successful release.
        rows.append((stage, "PASS"))
        stage = "Save reviewed materials"
        copy_evidence(checkout, report)
        save_prepared_materials(root, tag, work, report, files, rows)
        status = "PASS"
    finally:
        if status != "PASS":
            rows.append((stage, "FAIL"))
            try:
                copy_evidence(checkout, report)
            except (OSError, ValueError) as error:
                print(f"Could not copy check evidence: {error}", file=sys.stderr)
            record_failure(report, "Prepare release", tag, rows, work)
    return tag


def prepare_existing(root, tag):
    """Add the ZIP to an already reviewed tagged release without rebuilding its source."""
    release_version(tag)
    _, work, report = publication_run(root)
    rows = []
    status = "FAIL"
    stage = "Validate existing preparation and tag"
    try:
        files = reviewed_materials(root, tag)
        previous = json.loads(files[PREPARATION])["run"]
        payload = work / artifact_name(tag)
        payload.write_bytes(files[payload.name])
        verify_prepared_archive(root, tag, source(root, tag), payload)
        rows.append((f"{stage} (preparation {previous})", "PASS"))

        stage = "Verify or prepare ZIP archive"
        name = zip_name(tag)
        needs_new_reference = (
            json.loads(files[PREPARATION]).get("schemaVersion") != PREPARATION_SCHEMA
        )
        if name in files:
            verify_release_zip(payload, files[name])
            rows.append((stage, "PASS (already prepared)"))
        else:
            files[name] = create_release_zip(payload)
            verify_release_zip(payload, files[name])
            rows.append((stage, "PASS"))
            needs_new_reference = True
        if needs_new_reference:
            stage = "Save reviewed materials"
            site = checked_path(output_path(root, tag), ("site",))
            if site.exists():
                files.update({f"site/{name}": data for name, data in read_site(site).items()})
            save_prepared_materials(root, tag, work, report, files, rows)
        else:
            write_report(report, "Prepare release", tag, "PASS", rows, work)
        status = "PASS"
    finally:
        if status != "PASS":
            record_failure(report, "Prepare release", tag, [*rows, (stage, "FAIL")], work)
    return tag


def reviewed_materials(root, tag):
    files = read_release_files(recover_prepared_output(root, tag), tag)
    try:
        receipt = json.loads(files[PREPARATION])
        run = receipt["run"]
        if receipt["tag"] != tag or not re.fullmatch(r"[0-9a-f]{12}", run):
            raise ValueError("The preparation record does not match the requested release")
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("Invalid preparation record") from error
    reference = reference_path(root, tag, receipt)
    evidence = checked_path(root, ("reports", "publication", run, "report.md"))
    if (
        not evidence.is_file()
        or "Status: **PASS**" not in evidence.read_text(encoding="utf-8").splitlines()
    ):
        raise ValueError("The release must have a successful local preparation report")
    if files != read_release_files(reference, tag):
        raise ValueError("Prepared materials changed after local preparation; prepare again")
    return files


def verify_remote_tag(host, repository, tag, checkout, payload):
    """Fetch only the named remote version over public HTTPS."""
    release_version(tag)
    ref = f"refs/tags/{tag}"
    address = https_remote(host, repository)
    result = public_git(checkout, "ls-remote", "--exit-code", "--refs", address, ref)
    if result.returncode == 2:
        raise ValueError(f"Release tag {tag} is missing on {host}; push it before publication")
    if result.returncode:
        raise ValueError(f"Could not read release tag {tag} from {host} over HTTPS")
    result = public_git(checkout, "fetch", "--quiet", "--no-tags", "--depth=1", address, ref)
    if result.returncode:
        raise ValueError(f"Could not fetch release tag {tag} from {host} over HTTPS")
    verify_version(checkout, tag, "FETCH_HEAD")
    verify_prepared_archive(checkout, tag, "FETCH_HEAD", payload)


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
    check = environment.get("RELEASE_CHECK", "")
    if check not in {"", "0", "1"}:
        raise ValueError("CHECK must be 0 or 1")
    check_only = check == "1"
    task = "Check release publication" if check_only else "Publish release"
    _, work, report = publication_run(root)
    rows = []
    stage = "Validate reviewed release"
    try:
        ref = source(root, tag)
        files = reviewed_materials(root, tag)
        if zip_name(tag) not in files:
            raise ValueError(
                f"Prepare both archives first: make -f make/Makefile release-prepare TAG={tag}"
            )
        materials = work / "materials"
        materials.mkdir()
        write_tree(materials, files)
        payload = materials / artifact_name(tag)
        verify_prepared_archive(root, tag, ref, payload)
        verify_release_zip(payload, files[zip_name(tag)])
        payloads = tuple(materials / name for name in archive_names(tag))
        rows.append((stage, "PASS"))

        stage = "Read publication destinations and credentials"
        tokens = credentials(root, environment)
        remote = work / "remote"
        remote.mkdir()
        git(remote, "init", "--quiet", "--template=")
        repositories = {host: repository_for_remote(root, host) for host in RELEASE_HOSTS}
        rows.append((stage, "PASS"))

        def check_tag(host):
            verify_remote_tag(host, repositories[host], tag, remote, payload)

        values = {**tokens, **{HOSTS[host][2]: repo for host, repo in repositories.items()}}
        with api_environment(values):
            for host in RELEASE_HOSTS:
                stage = f"Verify remote tag on {host}"
                check_tag(host)
                rows.append((stage, "PASS"))
            # Both read-only checks must finish before the first API mutation.
            for host in RELEASE_HOSTS:
                stage = f"Inspect release and existing archives on {host}"
                missing = preflight(host, tag, payloads)
                result = (
                    f"PASS (missing: {', '.join(missing)})"
                    if missing
                    else "PASS (archives already present)"
                )
                rows.append((stage, result))
            if not check_only:
                staged = {}
                for host in RELEASE_HOSTS:
                    stage = f"Prepare release attachments on {host}"
                    staged[host] = publish(
                        host,
                        tag,
                        payloads,
                        check_tag=lambda host=host: check_tag(host),
                        finalize=False,
                    )
                    rows.append((stage, "PASS"))
                for host in RELEASE_HOSTS:
                    stage = f"Publish verified release on {host}"
                    complete_release(staged[host], payloads, lambda host=host: check_tag(host))
                    rows.append((stage, "PASS"))
                for host in RELEASE_HOSTS:
                    stage = f"Recheck published version on {host}"
                    check_tag(host)
                    rows.append((stage, "PASS"))
                    for file in payloads:
                        stage = f"Verify {file.name} on {host}"
                        method = verify_published(host, tag, file)
                        rows.append((stage, f"PASS ({method})"))
    except BaseException as error:
        if isinstance(error, ApiError):
            reason = f"HTTP {error.status}" + (f", {error.code}" if error.code else "")
        else:
            reason = type(error).__name__
        record_failure(report, task, tag, [*rows, (stage, f"FAIL ({reason})")], work)
        raise
    try:
        write_report(report, task, tag, "PASS", rows, work)
    except OSError as error:
        print(
            f"{task} completed successfully, but writing the local report failed: {error}",
            file=sys.stderr,
        )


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
        subprocess.TimeoutExpired,
        tarfile.TarError,
        zipfile.BadZipFile,
    ) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()

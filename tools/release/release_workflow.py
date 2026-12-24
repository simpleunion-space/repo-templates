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
from tools.checks.check_progress import (
    CheckProgress,
    release_evidence,
    verified_checks,
)
from tools.checks.ci_checks import RELEASE_CHECKS, local_release_checks
from tools.generators.manifest import version
from tools.generators.release import git
from tools.release.release_config import (
    HOSTS,
    credentials,
    https_remote,
    public_git,
    repository_for_remote,
    unity_env_file,
    without_publication_credentials,
)
from tools.release.release_pages import read_site, validate_site
from tools.release.release_publish import (
    RELEASE_HOSTS,
    ApiError,
    complete_release,
    inspect_release,
    publish,
    release_description,
    verify_published,
)
from tools.scripts.build_output import discard_staging, present, recover_outputs
from tools.scripts.layout import (
    command_lock,
    latest,
    migrate,
    scoped_lock,
    session_directory,
    staged_results,
)
from tools.scripts.template_paths import checked_path, portable_path

ASSET_DIRECTORY = Path("release-assets")
ARCHIVE_FORMAT_FILE = "tools/docker/release-archive.version"
LEGACY_INVENTORY_NAME = "tools/catalog-files.txt"
LEGACY_INVENTORY_HEADER = "# repo-template snapshot inventory v1"
PREPARATION = "preparation.json"
CHECK_EVIDENCE = "checks.json"
SUMMARY = "summary.md"
PREPARATION_SCHEMA = 5
PREPARATION_STAGES = (
    "Prepare committed source",
    "Check release compatibility and source files",
    "Local catalog and profile checks",
    "Validate archives and documentation",
)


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


def standard_archive_mode(member):
    """Derive portable format-4 permissions from the tagged file kind and executable bit."""
    return 0o755 if member.isdir() or member.mode & 0o111 else 0o644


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
                    member.mode = standard_archive_mode(member)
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


def archive(root, tag, ref, *, output=None):
    output = output or root / ASSET_DIRECTORY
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
        if format_version >= 4:
            for entry in package.getmembers():
                if entry.mode != standard_archive_mode(entry):
                    raise ValueError(f"Unexpected format-4 TAR permissions: {entry.name}")
        # Consume the gzip trailer, even when tar parsing stopped before the end.
        while decoded.read(1024 * 1024):
            pass
    return payload


def archive_contents(package, archive_root, *, compare_modes=False):
    result = {}
    for name, member in archive_members(package, archive_root).items():
        permissions = standard_archive_mode(member) if compare_modes else None
        if member.isdir():
            result[name] = ("directory", permissions, b"")
        else:
            with package.extractfile(member) as stream:
                result[name] = ("file", permissions, stream.read())
    return result


def verify_prepared_archive(root, tag, ref, payload):
    """Compare types and bytes, and enforce portable permissions for format 4."""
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
        standard = archive_format(root, ref) >= 4
        expected = archive_contents(tagged, archive_root, compare_modes=standard)
        if expected != archive_contents(prepared, archive_root, compare_modes=standard):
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

    expected = tar_tree(payload)
    marker = expected.get(f"{archive_root}/{ARCHIVE_FORMAT_FILE}")
    standard = marker is not None and marker[1].strip() == b"4"

    def content_tree(entries):
        if standard:
            return entries
        # У старых форматов права зависят от файловой системы.
        return {name: (stat.S_IFMT(mode), data) for name, (mode, data) in entries.items()}

    if content_tree(tree) != content_tree(expected):
        raise ValueError("Prepared ZIP contents differ from the TAR.GZ archive")


def output_path(root, tag):
    release_version(tag)
    return checked_path(root, ("builds", "release"))


def publication_lock(root):
    migrate(root)
    return command_lock(root, "release")


def release_staging(root):
    return checked_path(root, ("builds", "tmp", "release-build"))


def recover_prepared_output(root, tag):
    """Восстановить прежний комплект, если замена была прервана."""
    output = output_path(root, tag)
    work = release_staging(root)
    if present(work, stat.S_ISDIR):
        with scoped_lock(work.with_suffix(work.suffix + ".lock")):
            recover_outputs(work, {"artifact": output})
            discard_staging(work, {"artifact": output})
    return output


def read_release_files(root, tag):
    """Принимаем только установленный комплект из пяти обычных файлов."""
    expected = {PREPARATION, CHECK_EVIDENCE, SUMMARY, *archive_names(tag)}
    if not present(root, stat.S_ISDIR):
        raise ValueError(
            f"Prepare the release first: make -f make/Makefile release-prepare TAG={tag}"
        )
    if {entry.name for entry in root.iterdir()} != expected:
        raise ValueError(
            f"Unexpected or missing prepared files for {tag}; preserve the bundle and prepare again"
        )
    files = {}
    for name in sorted(expected):
        path = checked_path(root, (name,))
        if not present(path, stat.S_ISREG) or path.stat().st_nlink != 1:
            raise ValueError(f"Invalid prepared file: {name}")
        files[name] = path.read_bytes()
    return files


def write_tree(root, files):
    for name, contents in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)


def report_text(task, tag, status, rows, run):
    lines = [
        f"# {task} {tag}",
        "",
        f"Status: **{status}**",
        f"Local run: {run}",
        "",
        "| Stage | Status |",
        "| --- | --- |",
        *(f"| {stage} | {result} |" for stage, result in rows),
    ]
    return "\n".join(lines) + "\n"


def write_report(report, task, tag, status, rows, run):
    name = "release-prepare" if task == "Prepare release" else "release-publish"
    content = report_text(task, tag, status, rows, run)
    public = latest(report.parents[1], name, content)
    print(f"Publication report: {public}")


def record_failure(report, task, tag, rows, run):
    try:
        write_report(report, task, tag, "FAIL", rows, run)
    except OSError as error:
        print(f"Could not record failure in {report}: {error}", file=sys.stderr)


def completed_rows():
    return [(stage, "PASS") for stage in PREPARATION_STAGES]


def preparation_summary(tag, run):
    return report_text("Prepare release", tag, "PASS", completed_rows(), run)


def validate_preparation(tag, files):
    """Сверить версию, отчёт и обязательные проверки одного прогона без контрольных сумм."""
    try:
        receipt = json.loads(files[PREPARATION])
        run = receipt["run"]
        if (
            set(receipt) != {"schemaVersion", "tag", "run"}
            or receipt["schemaVersion"] != PREPARATION_SCHEMA
            or receipt["tag"] != tag
            or not isinstance(run, str)
            or not re.fullmatch(r"[a-f0-9]{12}", run)
        ):
            raise ValueError("The preparation record does not match the requested release")
        if files[SUMMARY] != preparation_summary(tag, run).encode("utf-8"):
            raise ValueError("A successful matching preparation summary is required")
        records = json.loads(files[CHECK_EVIDENCE])
        if (
            records["run"] != run
            or records["tag"] != tag
            or set(records) != {"run", "tag", "checks"}
        ):
            raise ValueError("Prepared checks belong to a different attempt")
        verified_checks(records["checks"], RELEASE_CHECKS)
    except (KeyError, TypeError, IndexError, AttributeError, json.JSONDecodeError) as error:
        raise ValueError("Missing or invalid prepared release evidence") from error


def installed_tag(output):
    record = checked_path(output, (PREPARATION,))
    if not present(record, stat.S_ISREG):
        raise ValueError(f"Missing preparation record at {output}; preserve existing files")
    data = json.loads(record.read_bytes())
    tag = data.get("tag", "") if isinstance(data, dict) else ""
    if not isinstance(tag, str):
        raise TypeError("Invalid preparation record")
    release_version(tag)
    return tag


def reviewed_reference(root, tag):
    """Прочитать комплект для release-verify, не изменяя локальные результаты."""
    output = output_path(root, tag)
    if checked_path(release_staging(root), ("pending",)).exists():
        raise ValueError("Unfinished release installation; recover it with release-prepare")
    if not present(output, stat.S_ISDIR):
        return None
    if installed_tag(output) != tag:
        return None
    files = read_release_files(output, tag)
    validate_preparation(tag, files)
    return files


def reviewed_materials(root, tag):
    recover_prepared_output(root, tag)
    files = reviewed_reference(root, tag)
    if files is None:
        raise ValueError(
            f"Missing reviewed bundle: make -f make/Makefile release-prepare TAG={tag}"
        )
    return files


def install_prepared_files(root, tag, files, run):
    """Установить архивы, подтверждения и сводку одной операцией."""
    output = output_path(root, tag)
    if present(output, stat.S_ISDIR):
        old_tag = installed_tag(output)
        validate_preparation(old_tag, read_release_files(output, old_tag))
    with staged_results(release_staging(root), {"artifact": output}) as staging:
        artifact = staging / "artifact"
        artifact.mkdir()
        write_tree(artifact, files)
        if read_release_files(artifact, tag) != files:
            raise ValueError("Staged release files changed before installation")
        validate_preparation(tag, files)
        report = checked_path(root, ("reports", "release-prepare.md"))
        write_report(report, "Prepare release", tag, "PASS", completed_rows(), run)
    print(f"Review prepared release: {output}")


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


def preparation_source(root, tag):
    if tag:
        return tag, source(root, tag)
    if git(root, "status", "--porcelain", "--untracked-files=normal").strip():
        raise ValueError("Commit the catalog changes before preparing a release")
    tag = "v" + version(git(root, "show", "HEAD:VERSION").decode().strip())
    if git(root, "tag", "--list", tag).strip():
        ref = source(root, tag)
        if not same_snapshot(root, ref, root, "HEAD"):
            raise ValueError(f"Release tag {tag} differs from HEAD; select it with TAG={tag}")
        return tag, ref
    return tag, "HEAD"


def snapshot_tree(root, ref):
    """Compare the named version by paths, file kinds and contents."""
    raw = git(root, "-c", "core.autocrlf=false", "archive", "--format=tar", "--prefix=source/", ref)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as package:
        return archive_contents(package, "source")


def same_snapshot(first, first_ref, second, second_ref):
    return snapshot_tree(first, first_ref) == snapshot_tree(second, second_ref)


def require_current_marker(checkout, tag):
    release = release_version(tag).split("-", 1)[0].split("+", 1)[0]
    if tuple(map(int, release.split("."))) >= (1, 1, 2) and archive_format(checkout, "HEAD") != 4:
        raise ValueError(f"Current release requires tracked {ARCHIVE_FORMAT_FILE}=4")


def check_preparation_inputs(checkout, tag):
    """Existing bundles remain reviewable even if the historical tree cannot run today's checks."""
    required = (
        "CHANGELOG.md",
        "CHANGELOG_EN.md",
        "docs/changelog.md",
        "docs/changelog_EN.md",
        "src/net-unity-tmpl/overlay/tools/scripts/unity_credentials.py",
        "tools/docker/release-checks.yaml",
    )
    missing = [name for name in required if not checked_path(checkout, name.split("/")).is_file()]
    # В старых выпусках матрица лежала в tools/scripts.
    matrix = checked_path(checkout, ("tools", "checks", "profile_matrix.py"))
    if not matrix.is_file():
        matrix = checked_path(checkout, ("tools", "scripts", "profile_matrix.py"))
    if not matrix.is_file():
        missing.append("profile_matrix.py in tools/checks or tools/scripts")
    else:
        script = matrix.read_text(encoding="utf-8")
        if "TEMPLATE_EVIDENCE_DIR" not in script and "TEMPLATE_MATRIX_RUN" not in script:
            missing.append(f"matrix evidence in {matrix.relative_to(checkout).as_posix()}")
    if missing:
        raise ValueError(
            f"Cannot rebuild {tag} with current release checks. Missing: {', '.join(missing)}. "
            "Select a source with compatible release tooling. "
            "This restriction does not apply to repository updates."
        )


def failed_checks(progress):
    """Сохранить в отчёте названия упавших этапов до очистки временной копии."""
    names = set()
    try:
        reports = progress.reports()
    except (OSError, ValueError) as error:
        print(f"Could not list failed checks: {type(error).__name__}", file=sys.stderr)
        return []
    for path in reports:
        try:
            relative = path.relative_to(progress.area)
            report = checked_path(progress.area, relative.parts)
            if not present(report, stat.S_ISREG):
                continue
            lines = report.read_text(encoding="utf-8").splitlines()
            if "Status: **FAIL**" in lines and lines[0].startswith("# "):
                title = lines[0][2:].replace("|", "/")[:140]
                names.add(title)
        except (OSError, ValueError) as error:
            print(f"Could not read failed check evidence: {type(error).__name__}", file=sys.stderr)
    return [(title, "FAIL") for title in sorted(names)]


def prepare(root, environment):
    """Каждая попытка начинает все этапы заново в отдельной копии исходников."""
    with publication_lock(root):
        report = checked_path(root, ("reports", "release-prepare.md"))
        requested = environment.get("RELEASE_TAG")
        run = uuid4().hex[:12]
        tag = "(unresolved)"
        rows = []
        stage = PREPARATION_STAGES[0]
        try:
            if environment.get("RELEASE_RESUME"):
                raise ValueError(
                    "RESUME is no longer supported; start release-prepare from scratch"
                )
            tag, ref = preparation_source(root, requested)
            output = recover_prepared_output(root, tag)
            if ref != "HEAD" and output.exists() and installed_tag(output) == tag:
                stage = "Verify existing reviewed materials"
                files = reviewed_materials(root, tag)
                verify_archives(root, tag, ref, files)
                write_report(report, "Prepare release", tag, "PASS", [(stage, "PASS")], run)
                return tag

            env = without_publication_credentials(environment)
            env["UNITY_ENV_FILE"] = str(unity_env_file(root, environment))
            env["COMPOSE_DISABLE_ENV_FILE"] = "1"
            env["TEMPLATE_SITE_BASEURL"] = "/repo-templates"
            with session_directory(root, "r-") as work:
                checkout = work / "s"
                git(
                    root,
                    "clone",
                    "--quiet",
                    "--no-hardlinks",
                    "--no-checkout",
                    str(root),
                    str(checkout),
                )
                git(checkout, "config", "core.autocrlf", "false")
                if os.name == "nt":
                    git(checkout, "config", "core.longpaths", "true")
                git(checkout, "checkout", "--quiet", "--detach", ref)
                verify_version(checkout, tag, "HEAD")
                rows.append((stage, "PASS"))

                stage = PREPARATION_STAGES[1]
                check_preparation_inputs(checkout, tag)
                check_changelogs(checkout, tag)
                require_current_marker(checkout, tag)
                if git(checkout, "status", "--porcelain", "--untracked-files=normal").strip():
                    raise ValueError("The release checkout is not clean; start a new preparation")
                if not same_snapshot(root, ref, checkout, "HEAD"):
                    raise ValueError("The release checkout differs from the selected version")
                rows.append((stage, "PASS"))

                stage = PREPARATION_STAGES[2]
                progress = CheckProgress(checkout, validator=release_evidence)
                try:
                    local_release_checks(checkout, env, progress=progress)
                except (Exception, KeyboardInterrupt):
                    rows.extend(failed_checks(progress))
                    raise
                if git(checkout, "status", "--porcelain", "--untracked-files=normal").strip():
                    raise ValueError("Release checks changed the checked-out source")
                verified_checks(progress.records, RELEASE_CHECKS)
                if not same_snapshot(root, ref, checkout, "HEAD"):
                    raise ValueError("The selected release source changed during checks")
                rows.append((stage, "PASS"))

                stage = PREPARATION_STAGES[3]
                archive(checkout, tag, "HEAD", output=work / "assets")
                payload = work / "assets" / artifact_name(tag)
                verify_prepared_archive(checkout, tag, "HEAD", payload)
                zip_data = create_release_zip(payload)
                verify_release_zip(payload, zip_data)
                site_dir = checkout / "builds/site"
                if not (checkout / "tools/scripts/layout.py").is_file():
                    site_dir /= "release"
                validate_site(read_site(site_dir), release_version(tag))
                rows.append((stage, "PASS"))
                files = {
                    payload.name: payload.read_bytes(),
                    zip_name(tag): zip_data,
                    PREPARATION: encode_json(
                        {"schemaVersion": PREPARATION_SCHEMA, "tag": tag, "run": run}
                    ),
                    CHECK_EVIDENCE: encode_json(
                        {"tag": tag, "run": run, "checks": progress.records}
                    ),
                    SUMMARY: preparation_summary(tag, run).encode("utf-8"),
                }

            stage = "Save reviewed materials"
            install_prepared_files(root, tag, files, run)
        except (Exception, KeyboardInterrupt) as error:
            reason = type(error).__name__
            detail = ""
            if isinstance(error, (ValueError, OSError)):
                detail = str(error).replace("\n", " ").replace("|", "/")[:800]
            elif isinstance(error, subprocess.CalledProcessError):
                detail = f"exit code {error.returncode}"
            failure = f"FAIL ({reason}: {detail})" if detail else f"FAIL ({reason})"
            record_failure(report, "Prepare release", tag, [*rows, (stage, failure)], run)
            raise
        return tag


def verify_archives(root, tag, ref, files):
    payload = checked_path(output_path(root, tag), (artifact_name(tag),))
    verify_prepared_archive(root, tag, ref, payload)
    verify_release_zip(payload, files[zip_name(tag)])


def encode_json(record):
    return (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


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
    with publication_lock(root), session_directory(root, "upload-") as work:
        return publish_files(root, tag, environment, check_only, task, work)


def publish_files(root, tag, environment, check_only, task, work):
    report = checked_path(root, ("reports", "release-publish.md"))
    report.parent.mkdir(exist_ok=True)
    rows = []
    stage = "Validate reviewed release"
    try:
        ref = source(root, tag)
        files = reviewed_materials(root, tag)
        materials = work / "materials"
        materials.mkdir()
        write_tree(materials, {name: files[name] for name in archive_names(tag)})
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
                inspection = inspect_release(host, tag, payloads)
                missing = inspection.missing
                result = (
                    f"PASS ({inspection.state}; missing: {', '.join(missing)})"
                    if missing
                    else f"PASS ({inspection.state}; archives already present)"
                )
                if inspection.starters:
                    result += f"; incomplete uploads: {', '.join(inspection.starters)}"
                rows.append((stage, result))
            if not check_only:
                description = release_description(root, ref, tag)
                staged = {}
                for host in RELEASE_HOSTS:
                    stage = f"Prepare release attachments on {host}"
                    staged[host] = publish(
                        host,
                        tag,
                        payloads,
                        check_tag=lambda host=host: check_tag(host),
                        finalize=False,
                        description=description,
                    )
                    recovered = staged[host].recovered_starters
                    rows.append(
                        (
                            stage,
                            f"PASS (recovered: {', '.join(recovered)})" if recovered else "PASS",
                        )
                    )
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
        record_failure(report, task, tag, [*rows, (stage, f"FAIL ({reason})")], work.name)
        raise
    try:
        write_report(report, task, tag, "PASS", rows, work.name)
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

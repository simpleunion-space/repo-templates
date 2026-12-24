"""Verify already published catalog releases and documentation using read-only requests."""

import io
import os
import subprocess
import sys
import tarfile
import zipfile
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from uuid import uuid4

from tools.release import release_pages as pages
from tools.release import release_publish as publication
from tools.release import release_workflow as workflow
from tools.release.release_config import (
    HOSTS,
    credentials,
    repository_for_remote,
    without_publication_credentials,
)
from tools.scripts.layout import latest, session_directory
from tools.scripts.run_compose import run_command, task_environment
from tools.scripts.template_paths import filesystem_path, logical_path

ERRORS = (
    OSError,
    ValueError,
    RuntimeError,
    TypeError,
    KeyError,
    EOFError,
    IncompleteRead,
    subprocess.SubprocessError,
    tarfile.TarError,
    zipfile.BadZipFile,
)


def failure_reason(error):
    if isinstance(error, publication.ApiError):
        return f"HTTP {error.status}" + (f", {error.code}" if error.code else "")
    if isinstance(error, HTTPError):
        return f"HTTP {error.code}"
    if isinstance(error, URLError):
        return "Network request failed"
    if isinstance(error, subprocess.CalledProcessError):
        return f"Command failed with exit code {error.returncode}"
    if isinstance(error, ValueError):
        return str(error)
    return type(error).__name__


def record(rows, stage, status, detail):
    rows.append((stage, status, detail))
    print(f"{stage}: {status} ({detail})", flush=True)


def write_report(root, tag, rows):
    status = "FAIL" if any(result == "FAIL" for _, result, _ in rows) else "PASS"
    output = [
        f"# Verify release {tag}",
        "",
        f"Status: **{status}**",
        "",
        "Remote archives were compared in temporary storage.",
        "",
        "| Check | Result | Detail |",
        "| --- | --- | --- |",
    ]
    for row in rows:
        output.append(
            "| "
            + " | ".join(str(cell).replace("|", "\\|").replace("\n", " ") for cell in row)
            + " |"
        )
    report = latest(root, "release-verify", "\n".join(output) + "\n")
    print(f"Release verification report: {report}")
    return int(status == "FAIL")


def public_release(host, tag):
    """Use platform metadata to establish that the release and repository are public."""
    api, repository = publication.release_api(host)
    publication.validate_repository(host, api.json("GET", repository))
    releases = f"{repository}/releases"
    release = publication.find_release(api, host, releases, tag)
    if release is None:
        raise ValueError(f"Published release {tag} not found on {host}")
    publication.validate_release_state(host, tag, release, published=True)
    return api, releases, release


def verify_host(root, tag, ref, host, repository, work, local, rows):
    """Download both expected attachments and verify their complete tagged source tree."""
    host_work = work / host
    host_work.mkdir()
    received = {}
    try:
        api, releases, release = public_release(host, tag)
    except ERRORS as error:
        record(rows, f"{host} release", "FAIL", failure_reason(error))
        return received
    record(rows, f"{host} release", "PASS", "Public repository and published release")

    path = f"{releases}/{publication.component(release['id'])}"
    names = workflow.archive_names(tag)
    for name in names:
        try:
            asset = publication.find_asset(release.get("assets", []), name)
            if asset is None or publication.is_starter(host, asset):
                raise ValueError(f"Missing complete release attachment: {name}")
            data = publication.download_archive(api, host, releases, path, asset)
            if not data or ("size" in asset and asset["size"] != len(data)):
                raise ValueError(f"Incomplete release attachment: {name}")
            (host_work / name).write_bytes(data)
            received[name] = data
            record(rows, f"{host} {name}", "PASS", f"Downloaded {len(data)} bytes")
        except ERRORS as error:
            record(rows, f"{host} {name}", "FAIL", failure_reason(error))
            continue
        if name in local:
            matches = data == local[name]
            record(
                rows,
                f"{host} {name} vs local",
                "PASS" if matches else "FAIL",
                "Identical bytes" if matches else "The archive differs from the local review",
            )
    if names[0] not in received:
        return received

    payload = host_work / names[0]
    try:
        workflow.verify_prepared_archive(root, tag, ref, payload)
        remote = host_work / "remote"
        remote.mkdir()
        workflow.git(remote, "init", "--quiet", "--template=")
        workflow.verify_remote_tag(host, repository, tag, remote, payload)
        with tarfile.open(payload) as package:
            entries = workflow.archive_files(package, names[0].removesuffix(".tar.gz"))
        record(
            rows,
            f"{host} tagged TAR.GZ",
            "PASS",
            f"{len(entries)} files match local and remote tags",
        )
    except ERRORS as error:
        record(rows, f"{host} tagged TAR.GZ", "FAIL", failure_reason(error))
    if names[1] in received:
        try:
            workflow.verify_release_zip(payload, received[names[1]])
            record(
                rows,
                f"{host} ZIP tree",
                "PASS",
                "ZIP and TAR.GZ match the archive format's path, type, content and mode rules",
            )
        except ERRORS as error:
            record(rows, f"{host} ZIP tree", "FAIL", failure_reason(error))
    return received


def local_review(root, tag, rows):
    """Считать последний проверенный выпуск без восстановления удалённых материалов."""
    with workflow.publication_lock(root):
        files = workflow.reviewed_reference(root, tag)
        if files is None:
            record(
                rows, "Reviewed materials", "SKIP", "No local bundle for this tag; using the tag"
            )
            return {}
        record(rows, "Reviewed materials", "PASS", "Read the verified local release")
        return {name: files[name] for name in workflow.archive_names(tag) if name in files}


def tagged_site(root, ref, version, work, environment):
    """Собрать эталон из документации тега, не монтируя рабочую копию в Jekyll."""
    source = work / "docs"
    target = work / "site"
    raw = workflow.git(root, "archive", "--format=tar", ref, "--", "docs")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as package:
        members = workflow.archive_files(package, "docs")
        pages_input = {
            pages.site_path(name).as_posix(): workflow.archive_entry(package, members, name)
            for name in members
        }
    workflow.write_tree(filesystem_path(source), pages_input)
    target.mkdir()
    project = f"catalog-pages-{uuid4().hex[:12]}"
    compose = ["docker", "compose", "-f", "tools/docker/release-checks.yaml", "-p", project]
    settings = task_environment(root, without_publication_credentials(environment))
    settings["TEMPLATE_PAGES_SOURCE"] = logical_path(source).as_posix()
    settings["TEMPLATE_PAGES_DESTINATION"] = logical_path(target).as_posix()
    try:
        run_command(
            [*compose, "run", "--rm", "--no-deps", "--build", "-T", "pages"],
            cwd=root,
            env=settings,
            check=True,
        )
    finally:
        run_command([*compose, "down", "--rmi", "local"], cwd=root, env=settings, check=True)
    (target / ".nojekyll").touch()
    site = pages.read_site(filesystem_path(target))
    pages.validate_site(site, version)

    def read_source(path):
        return pages_input[path.removeprefix("docs/")]

    return site, read_source


def site_url(host, repository):
    owner, name = repository.split("/")
    domain = "github.io" if host == "github" else "gitverse.site"
    return f"https://{owner.lower()}.{domain}/{name}/"


def verify_sites(root, tag, ref, repositories, work, environment, rows):
    checked = {}
    version = workflow.release_version(tag)
    reference = None
    stage_name = "Build Pages from tag"

    def load_reference():
        nonlocal reference
        if reference is None:
            try:
                reference = tagged_site(root, ref, version, work, environment)
            except ERRORS as error:
                record(rows, stage_name, "FAIL", failure_reason(error))
                reference = RuntimeError("Failed to build the tagged documentation")
            else:
                record(rows, stage_name, "PASS", "Jekyll rendered the tagged documentation")
        if isinstance(reference, RuntimeError):
            raise reference
        return reference

    for host, repository in repositories.items():
        stage = f"{host} Pages"
        try:
            files, live = pages.read_public_site(
                site_url(host, repository), version, load_reference=load_reference
            )
            destination = work / "sites" / host
            workflow.write_tree(destination, files)
            checked[host] = live
            detail = f"{len(live.main_text)} pages and {len(files) - len(live.main_text)} resources; version {live.version}"
            if live.newer:
                record(rows, stage, "SKIP", f"{detail}; Pages already shows a newer release")
            else:
                record(
                    rows,
                    stage,
                    "PASS",
                    f"{detail}; language, theme, links, anchors and assets verified; "
                    "complete visible text compared with site built from tag",
                )
        except ERRORS as error:
            record(rows, stage, "FAIL", failure_reason(error))
    if set(checked) == set(HOSTS):
        github, gitverse = checked["github"], checked["gitverse"]
        if github.version != gitverse.version:
            record(
                rows,
                "Pages content comparison",
                "SKIP",
                "Platforms currently show different versions",
            )
        else:
            matches = github.main_text == gitverse.main_text
            record(
                rows,
                "Pages content comparison",
                "PASS" if matches else "FAIL",
                "Visible documentation text matches"
                if matches
                else "Published documentation text differs",
            )


def verify_release(root, tag, environment):
    with session_directory(root, "verify-") as work:
        return check_publication(root, tag, environment, work)


def check_publication(root, tag, environment, work):
    rows = []
    try:
        ref = workflow.source(root, tag)
    except ERRORS as error:
        record(rows, "Selected local tag", "FAIL", failure_reason(error))
        return write_report(root, tag, rows)
    record(rows, "Selected local tag", "PASS", "VERSION matches the release tag")

    repositories = {}
    for host in HOSTS:
        try:
            repositories[host] = repository_for_remote(root, host)
        except ERRORS as error:
            record(rows, f"{host} destination", "FAIL", failure_reason(error))
    try:
        local = local_review(root, tag, rows)
    except ERRORS as error:
        local = {}
        record(rows, "Local review", "FAIL", failure_reason(error))

    received = {}
    for host, repository in repositories.items():
        try:
            tokens = credentials(root, environment, hosts=(host,))
            with workflow.api_environment({**tokens, HOSTS[host][2]: repository}):
                received[host] = verify_host(root, tag, ref, host, repository, work, local, rows)
        except ERRORS as error:
            record(rows, f"{host} release API checks", "FAIL", failure_reason(error))
    for name in workflow.archive_names(tag):
        if all(name in received.get(host, {}) for host in HOSTS):
            matches = received["github"][name] == received["gitverse"][name]
            record(
                rows,
                f"Cross-platform {name}",
                "PASS" if matches else "FAIL",
                "Byte-for-byte identical" if matches else "Archives differ",
            )
        else:
            record(rows, f"Cross-platform {name}", "FAIL", "An attachment is unavailable")
    verify_sites(root, tag, ref, repositories, work, environment, rows)
    return write_report(root, tag, rows)


def main():
    try:
        return verify_release(Path.cwd().resolve(), os.environ.get("RELEASE_TAG", ""), os.environ)
    except ERRORS as error:
        print(failure_reason(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

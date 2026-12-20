"""Publish the locally prepared static Pages site from an isolated Git checkout."""

import io
import os
import re
import stat
import subprocess
import tarfile
import tempfile
from html import unescape
from http.client import IncompleteRead
from pathlib import Path
from time import sleep
from urllib.error import URLError
from urllib.parse import quote, urlsplit
from urllib.request import urlopen

from tools.scripts.release_config import (
    remote_url,
    repository_for_remote,
    without_publication_credentials,
)
from tools.scripts.template_paths import checked_path, is_link, local_path, portable_path
from tools.scripts.template_receipt import version as validate_version

PAGES_HOSTS = {"github": "github.io", "gitverse": "gitverse.site"}
PAGES_BRANCH = "refs/heads/gh-pages"
VERIFY_ATTEMPTS = 10
VERIFY_DELAY = 15
PAGES = {
    "index.html": ("", "ru"),
    "index_EN/index.html": ("index_EN/", "en"),
    "changelog/index.html": ("changelog/", "ru"),
    "changelog_EN/index.html": ("changelog_EN/", "en"),
    "assets/docs.css": ("assets/docs.css", None),
    "assets/theme.js": ("assets/theme.js", None),
}


def site_path(name):
    path = portable_path(name)
    if local_path(path) or (
        path.as_posix() != ".nojekyll" and any(part.startswith(".") for part in path.parts)
    ):
        raise ValueError(f"Local or hidden file in the static site: {name}")
    return path


def read_site(site):
    """Read only regular files in the exact reviewed static site, rejecting links."""
    files = {}
    names = set()

    def visit(directory):
        for path in directory.iterdir():
            name = site_path(path.relative_to(site).as_posix()).as_posix()
            if name.casefold() in names:
                raise ValueError(f"Case-insensitive collision in the static site: {name}")
            names.add(name.casefold())
            info = path.lstat()
            if is_link(info):
                raise ValueError(f"Link in the static site: {name}")
            if stat.S_ISDIR(info.st_mode):
                visit(path)
            elif stat.S_ISREG(info.st_mode):
                files[name] = path.read_bytes()
            else:
                raise ValueError(f"Unsupported file in the static site: {name}")

    site = Path(site)
    info = site.lstat()
    if is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("The prepared static site must be a regular directory")
    visit(site)
    return files


def changelog_version(html):
    match = re.search(r"<main\b[^>]*>.*?<h2\b[^>]*>([^<]+)</h2>", html, re.DOTALL)
    if not match:
        raise ValueError("The static site has no current changelog version")
    return validate_version(unescape(match.group(1)).strip())


def version_order(value):
    core, separator, prerelease = validate_version(value).split("+", 1)[0].partition("-")
    identifiers = tuple(
        (0, int(part)) if part.isdecimal() else (1, part) for part in prerelease.split(".") if part
    )
    return tuple(map(int, core.split("."))), not separator, identifiers


def validate_site(files, version=None):
    """Recognize a repo-template Pages tree and its current bilingual release."""
    if files.get(".nojekyll") != b"":
        raise ValueError("The static site must contain an empty .nojekyll")
    versions = []
    for path, (_, language) in PAGES.items():
        contents = files.get(path)
        if not contents:
            raise ValueError(f"The static site is missing {path}")
        if language:
            html = contents.decode("utf-8")
            if f'<html lang="{language}">' not in html or 'id="site-theme"' not in html:
                raise ValueError(f"Unexpected repo-template page: {path}")
            if path.startswith("changelog"):
                versions.append(changelog_version(html))
    if len(set(versions)) != 1 or (
        version is not None and versions[0] != validate_version(version)
    ):
        raise ValueError("The static site's changelogs must match the release version")
    return versions[0]


def git_command(root, *arguments, check=True):
    env = {
        key: value
        for key, value in without_publication_credentials(os.environ).items()
        if not key.upper().startswith("GIT_")
    }
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1")
    return subprocess.run(
        ["git", "-C", str(root), "-c", "core.autocrlf=false", *arguments],
        env=env,
        capture_output=True,
        check=check,
    )


def branch_site(checkout, ref):
    """Read the remote Pages tree without materializing its contents in the checkout."""
    entries = git_command(checkout, "ls-tree", "-r", "--name-only", "-z", ref).stdout
    expected = set(entries.decode("utf-8").split("\0")) - {""}
    archive = git_command(checkout, "archive", "--format=tar", ref).stdout
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as package:
        for member in package.getmembers():
            name = site_path(member.name).as_posix()
            if member.isdir():
                continue
            if not member.isfile() or name in files:
                raise ValueError(f"Unsupported Pages branch entry: {name}")
            files[name] = package.extractfile(member).read()
    if set(files) != expected or len({name.casefold() for name in files}) != len(files):
        raise ValueError("Inconsistent static site inventory on the Pages branch")
    return files


def push_site(root, remote, files, version):
    """Advance only gh-pages, rejecting unrecognized content and concurrent updates."""
    validate_site(files, version)
    work = checked_path(root, (".tmp", "publication"))
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pages-", dir=work) as temporary:
        checkout = Path(temporary)
        git_command(checkout, "init", "--quiet", "--initial-branch=gh-pages")
        git_command(checkout, "config", "core.hooksPath", ".git/no-hooks")
        git_command(checkout, "config", "core.autocrlf", "false")
        result = git_command(
            checkout, "ls-remote", "--exit-code", remote, PAGES_BRANCH, check=False
        )
        if result.returncode == 0:
            git_command(checkout, "fetch", "--quiet", "--no-tags", remote, PAGES_BRANCH)
            existing = branch_site(checkout, "FETCH_HEAD")
            previous_version = validate_site(existing)
            if existing == files:
                return False
            if previous_version == version:
                raise ValueError(f"The Pages branch contains different materials for {version}")
            if version_order(version) < version_order(previous_version):
                raise ValueError(
                    f"The Pages branch already contains newer version {previous_version}"
                )
            # Keep the existing branch commit as the parent without checking out its files.
            git_command(checkout, "reset", "--soft", "FETCH_HEAD")
        elif result.returncode != 2:
            raise ValueError("Could not read the remote Pages branch")

        for setting in ("user.name", "user.email"):
            identity = git_command(root, "config", "--get", setting).stdout.decode("utf-8").strip()
            git_command(checkout, "config", setting, identity)
        for name, data in files.items():
            target = checkout.joinpath(*site_path(name).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        git_command(checkout, "add", "--force", "--all")
        git_command(checkout, "commit", "--quiet", "-m", f"Publish documentation v{version}")
        if branch_site(checkout, "HEAD") != files:
            raise ValueError("The committed Pages content differs from the prepared site")
        git_command(checkout, "push", remote, f"{PAGES_BRANCH}:{PAGES_BRANCH}")
        return True


def verify_files(host, repository, version, files):
    validate_site(files, version)
    owner, project = repository.split("/")
    suffix = PAGES_HOSTS[host]
    base = f"https://{owner}.{suffix}/{quote(project, safe='')}/"
    for attempt in range(VERIFY_ATTEMPTS):
        for name, (route, _) in PAGES.items():
            try:
                with urlopen(base + route, timeout=15) as response:
                    # Check bytes, even if a platform reports an error page with HTTP 200.
                    if (
                        response.status != 200
                        or urlsplit(response.geturl())[:2] != urlsplit(base)[:2]
                        or response.read() != files[name]
                    ):
                        break
            except (URLError, TimeoutError, ConnectionError, IncompleteRead):
                break
        else:
            return
        if attempt + 1 < VERIFY_ATTEMPTS:
            sleep(VERIFY_DELAY)
    raise ValueError(f"{host} Pages did not serve the prepared site at {base + route}")


def verify_site(host, repository, version, site):
    """Wait for the built-in Pages deployment and verify language pages and assets."""
    verify_files(host, repository, version, read_site(site))


def publish_site(root, host, site, version):
    """Push the reviewed site to an approved host and verify public deployment."""
    if host not in PAGES_HOSTS:
        raise ValueError(f"Unsupported Pages host: {host}")
    repository = repository_for_remote(root, host)
    remote = remote_url(root, host, push=True)
    files = read_site(site)
    changed = push_site(root, remote, files, version)
    verify_files(host, repository, version, files)
    return changed

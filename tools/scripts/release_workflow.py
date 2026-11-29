"""Validate and build a tagged catalog release using the repository's checks."""

import argparse
import gzip
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.build_catalog import sha256_file
from tools.generators.manifest import version
from tools.generators.release import git
from tools.scripts.release_publish import RELEASE_HOSTS, check_gitverse_access, publish

ASSET_DIRECTORY = Path("release-assets")
CHECKSUMS = "SHA256SUMS"
CI_TAG_NAMESPACE = "refs/release-ci/tags"


def release_version(tag):
    if not tag.startswith("v"):
        raise ValueError("The release tag must start with v")
    return version(tag[1:])


def source(root, tag, expected_commit=None):
    release = release_version(tag)
    ref = f"{CI_TAG_NAMESPACE}/{tag}"
    if git(root, "cat-file", "-t", ref).strip() != b"tag":
        raise ValueError("The release tag on origin must be annotated")
    commit = git(root, "rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()
    tagged_version = git(root, "show", f"{commit}:VERSION").decode().strip()
    if release != version(tagged_version):
        raise ValueError(f"Release tag must equal v{tagged_version} from the tagged commit")
    if git(root, "rev-parse", "--verify", "HEAD").decode().strip() != commit:
        raise ValueError("CI checkout does not match the tagged commit")
    if expected_commit:
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", expected_commit):
            raise ValueError("Invalid CI commit identifier")
        event_commit = git(root, "rev-parse", "--verify", f"{expected_commit}^{{commit}}")
        if event_commit.decode().strip() != commit:
            raise ValueError("CI event does not match the tagged commit")
    return commit


def remote_git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args],
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def fetch_release_tag(root, tag):
    """Capture the origin tag object independently of the checkout's local tag."""
    release_version(tag)
    remote_git(
        root,
        "fetch",
        "--no-tags",
        "--no-write-fetch-head",
        "origin",
        f"refs/tags/{tag}:{CI_TAG_NAMESPACE}/{tag}",
    )


def verify_remote_tag(root, tag, commit):
    verified_tag = git(root, "rev-parse", "--verify", f"{CI_TAG_NAMESPACE}/{tag}").decode().strip()
    ref = f"refs/tags/{tag}"
    output = remote_git(root, "ls-remote", "--exit-code", "origin", ref, f"{ref}^{{}}")
    refs = {name: sha for sha, name in (line.split("\t") for line in output.splitlines())}
    if refs.get(f"{ref}^{{}}") != commit:
        raise ValueError("The remote tag no longer points to the verified commit")
    if refs.get(ref) != verified_tag:
        raise ValueError("The remote tag object no longer matches the verified tag")


def artifact_name(tag):
    return f"repo-templates-{tag.replace('+', '_')}.tar.gz"


def archive(root, tag, commit):
    output = root / ASSET_DIRECTORY
    output.mkdir(exist_ok=True)
    name = artifact_name(tag)
    with tempfile.TemporaryDirectory(prefix="archive-", dir=output) as temporary:
        scratch = Path(temporary)
        source_tar = scratch / "source.tar"
        git(
            root,
            "-c",
            "tar.umask=0002",
            "archive",
            "--format=tar",
            f"--prefix={name.removesuffix('.tar.gz')}/",
            f"--output={source_tar}",
            commit,
        )
        compressed = scratch / name
        with (
            source_tar.open("rb") as source_file,
            compressed.open("wb") as destination,
            gzip.GzipFile(filename="", fileobj=destination, mode="wb", mtime=0) as stream,
        ):
            shutil.copyfileobj(source_file, stream)
        checksums = scratch / CHECKSUMS
        checksums.write_text(f"{sha256_file(compressed)}  {name}\n", encoding="ascii", newline="\n")
        compressed.replace(output / name)
        checksums.replace(output / CHECKSUMS)


def release_files(root, tag):
    output = root / ASSET_DIRECTORY
    payload = output / artifact_name(tag)
    checksums = output / CHECKSUMS
    if not payload.is_file() or not checksums.is_file():
        raise ValueError("The archive and SHA256SUMS are required")
    digest = sha256_file(payload)
    if checksums.read_bytes() != f"{digest}  {payload.name}\n".encode("ascii"):
        raise ValueError("The release archive does not match SHA256SUMS")
    return {payload: digest, checksums: sha256_file(checksums)}


def check_catalog(root):
    """Run the same catalog scripts inside a Linux CI job with an isolated toolchain."""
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
        subprocess.run([sys.executable, "-m", "venv", str(python.parents[1])], check=True, cwd=root)
        subprocess.run(
            [
                python,
                "-m",
                "pip",
                "install",
                "--no-cache-dir",
                "-r",
                "tools/docker/requirements-dev.txt",
            ],
            check=True,
            cwd=root,
            env=env,
        )
        jekyll = (root / "tools/docker/jekyll.version").read_text(encoding="utf-8").strip()
        subprocess.run(
            ["gem", "install", "--no-document", "jekyll", "--version", jekyll],
            check=True,
            cwd=root,
            env=env,
        )
        for task in ("verify", "tests", "build"):
            task_env = (
                {**env, "TEMPLATE_BUILD_CONFIGURATION": "Release"} if task == "build" else env
            )
            subprocess.run([python, f"tools/scripts/{task}.py"], check=True, cwd=root, env=task_env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage", choices=("gitverse-preflight", "source", "checks", "archive", "publish")
    )
    parser.add_argument("--host", choices=RELEASE_HOSTS)
    parser.add_argument("--source-root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if (args.stage == "publish") != bool(args.host):
        parser.error("--host is required only for publish")
    try:
        root = args.source_root.resolve()
        tag = os.environ["RELEASE_TAG"]
        expected_commit = os.environ["RELEASE_COMMIT"]
        if not expected_commit:
            raise ValueError("The CI commit identifier is empty")
        if args.stage in {"source", "gitverse-preflight"}:
            fetch_release_tag(root, tag)
        commit = source(root, tag, expected_commit)
        print(f"Verified release {tag} at {commit}", flush=True)
        if args.stage == "gitverse-preflight":
            verify_remote_tag(root, tag, commit)
            check_gitverse_access(tag)
        elif args.stage == "checks":
            check_catalog(root)
        elif args.stage == "archive":
            archive(root, tag, commit)
        elif args.stage == "publish":
            files = release_files(root, tag)
            publish(args.host, tag, commit, files, lambda: verify_remote_tag(root, tag, commit))
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()

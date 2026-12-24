"""Verify the local template contract and scan project sources for unresolved tokens."""

import argparse
import json
import os
import stat
import subprocess
import sys
from pathlib import Path, PurePosixPath

if __package__:
    from .template_paths import (
        checked_path,
        filesystem_path,
        independent_file,
        local_path,
        logical_path,
        portable_path,
        run_git,
        strict_entries,
    )
    from .template_receipt import TOKEN_BYTES, normalized_receipt
else:
    from template_paths import (
        checked_path,
        filesystem_path,
        independent_file,
        local_path,
        logical_path,
        portable_path,
        run_git,
        strict_entries,
    )
    from template_receipt import TOKEN_BYTES, normalized_receipt

ROOT_OUTPUT_DIRS = frozenset({"builds", "reports"})
BINARY_SUFFIXES = frozenset(
    (
        ".vhd",
        ".vhdx",
        ".avhd",
        ".avhdx",
        ".vhds",
        ".vmdk",
        ".vdi",
        ".qcow",
        ".qcow2",
        ".iso",
        ".img",
        ".raw",
        ".ova",
        ".vmem",
        ".vmsn",
        ".vsv",
        ".vfd",
        ".vhdset",
        ".zip",
        ".7z",
        ".gz",
        ".xz",
        ".zst",
        ".tar",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".pdb",
        ".bin",
    )
)


class ContractError(ValueError):
    """Describe invalid local template contract data."""


def requirement_rows(requirements):
    """Check the portable structure of the effective path requirements."""
    if not isinstance(requirements, list) or not requirements:
        raise ValueError("contract.pathRequirements must be a nonempty list.")
    seen = set()
    for item in requirements:
        if not isinstance(item, dict):
            raise ContractError(f"Invalid path requirement: {item!r}")
        name, kind, status = (item.get(key) for key in ("path", "kind", "status"))
        if kind not in ("file", "directory") or status not in ("required", "optional"):
            raise ValueError(f"Invalid kind or status in path requirement: {item!r}")
        path = portable_path(name)
        normalized = path.as_posix().casefold()
        if normalized in seen:
            raise ValueError(f"Duplicate path requirement: {name}")
        seen.add(normalized)
        yield name, kind, status


def validate_requirements(root, requirements):
    """Check required paths and the kind of existing optional paths."""
    root = filesystem_path(root)
    problems = []
    for name, kind, status in requirement_rows(requirements):
        try:
            path = checked_path(root, PurePosixPath(name).parts)
            info = path.lstat()
        except FileNotFoundError:
            if status == "required":
                problems.append(f"Required {kind} is missing: {name}")
            continue
        except ValueError as exc:
            problems.append(str(exc))
            continue
        valid = independent_file(info) if kind == "file" else stat.S_ISDIR(info.st_mode)
        if not valid:
            problems.append(f"Expected {kind} at path: {name}")
    if problems:
        raise ValueError("\n".join(problems))


def contract_requirements(root, catalog):
    if catalog:
        manifest = root / "src/base-tmpl/.template/template.json"
        requirements = json.loads(manifest.read_text(encoding="utf-8"))["pathRequirements"]
        return [
            {**item, "path": "repo-template.code-workspace"}
            if item["path"].endswith(".code-workspace")
            else item
            for item in requirements
            if item["path"] not in {"templates.json", "tools/scripts/run_unit_tests.py"}
        ]
    receipt_file = checked_path(root, ("templates.json",))
    if not independent_file(receipt_file.lstat()):
        raise ValueError(f"Expected a regular file: {receipt_file}")
    receipt = normalized_receipt(json.loads(receipt_file.read_text(encoding="utf-8")))
    for name in receipt.get("managedPaths", ()):
        path = checked_path(root, PurePosixPath(name).parts)
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not independent_file(info):
            raise ValueError(f"Expected an independent regular file: {name}")
    return receipt["contract"]["pathRequirements"]


def unresolved_paths(root, catalog, *, exclude=None):
    ignored_root = ROOT_OUTPUT_DIRS | ({"src"} if catalog else set())
    root = filesystem_path(root)
    found = []

    def excluded(path):
        return (
            path.parts[0].casefold() in ignored_root
            or local_path(path)
            or (exclude is not None and exclude(path))
        )

    for path in strict_entries(root, excluded=excluded):
        if (catalog and "{{" in path.name) or TOKEN_BYTES.search(os.fsencode(path.name)):
            found.append(path.relative_to(root).as_posix())
            continue
        if catalog or path.is_dir() or path.suffix.casefold() in BINARY_SUFFIXES:
            continue
        with path.open("rb") as source:
            if any(TOKEN_BYTES.search(line) for line in source):
                found.append(path.relative_to(root).as_posix())
    return found


def has_git_metadata(root):
    """Distinguish an inaccessible worktree link from malformed Git metadata."""
    marker = root / ".git"
    try:
        mode = marker.stat().st_mode
    except FileNotFoundError:
        if marker.is_symlink():
            raise ValueError(f"Broken Git metadata link: {marker}") from None
        return False
    if stat.S_ISDIR(mode):
        return True
    if not stat.S_ISREG(mode):
        raise ValueError(f"Invalid Git metadata: {marker}")

    prefix = b"gitdir: "
    content = marker.read_bytes().rstrip(b"\r\n")
    link = content.removeprefix(prefix)
    if link == content or not link.strip() or any(value in link for value in (b"\0", b"\r", b"\n")):
        raise ValueError(f"Invalid Git worktree link: {marker}")
    gitdir = root / os.fsdecode(link)
    try:
        gitdir_mode = gitdir.stat().st_mode
    except (FileNotFoundError, PermissionError):
        print(f"SKIP: Git whitespace check. Worktree metadata is inaccessible: {gitdir}")
        return False
    if not stat.S_ISDIR(gitdir_mode):
        raise ValueError(f"Expected a Git metadata directory: {gitdir}")
    return True


def verify_git(root):
    if has_git_metadata(root):
        settings = {
            key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")
        }
        options = ("-c", f"safe.directory={logical_path(root).as_posix()}")
        top_level = run_git(root, *options, "rev-parse", "--show-toplevel", env=settings).stdout
        if Path(os.fsdecode(top_level.rstrip())).resolve() == logical_path(root).resolve():
            for arguments in (("diff", "--check"), ("diff", "--cached", "--check")):
                try:
                    run_git(root, *options, *arguments, env=settings)
                except subprocess.CalledProcessError as error:
                    diagnostic = (error.stdout + error.stderr).decode("utf-8", "replace")
                    raise ValueError(diagnostic.strip() or str(error)) from error


def verify(root=None, *, catalog=False, exclude=None):
    """Raise an error if the given repo does not follow its local template."""
    root = filesystem_path(Path(root or Path.cwd()).resolve())
    requirements = contract_requirements(root, catalog)
    validate_requirements(root, requirements)
    try:
        paths = unresolved_paths(root, catalog, exclude=exclude)
    except OSError as exc:
        raise ValueError(
            f"Could not scan project sources for unresolved template tokens: {exc}"
        ) from exc
    if paths:
        raise ValueError("Unresolved template tokens found:\n" + "\n".join(paths))
    verify_git(root)
    return requirements


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", action="store_true")
    args = parser.parse_args(argv)
    try:
        verify(catalog=args.catalog)
    except (OSError, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

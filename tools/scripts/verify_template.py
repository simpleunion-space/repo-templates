"""Verify the local template contract and scan project sources for unresolved tokens."""

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path, PurePosixPath

TOKENS = re.compile(
    rb"\{\{(?:PRJ_NAME|PROJECT_SLUG|PROJECT_NAME|PYTHON_PACKAGE|DOTNET_SDK_VERSION|"
    rb"TARGET_FRAMEWORK|PYTHON_VERSION|UNITY_VERSION|SOLUTION_PROJECTS|"
    rb"CENTRAL_PACKAGE_VERSIONS|CORE_PROJECT_REFERENCE|PROJECT_IDENTITY_EXPRESSION|"
    rb"PYTHON_LIBRARY_IMPORT|PYTHON_PROJECT_NAME_EXPRESSION|APIAPP_NAME|WORKERAPP_NAME)\}\}"
)
IGNORED_DIRS = frozenset(
    (
        ".git",
        ".tmp",
        ".state",
        ".cache",
        ".vagrant",
        ".venv",
        ".ruff_cache",
        ".pytest_cache",
        "__pycache__",
        "artifacts",
        "tmp-work",
        "bin",
        "obj",
        "builds",
        "reports",
        "node_modules",
    )
)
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
        if not isinstance(name, str) or not name:
            raise ValueError(f"Invalid path requirement: {name!r}")
        path = PurePosixPath(name)
        if (
            not path.parts
            or path.is_absolute()
            or path.as_posix() != name
            or ".." in path.parts
            or re.search(r'[<>:"\\|?*\[\]\x00-\x1f]', name)
            or any(part.endswith((" ", ".")) for part in path.parts)
            or "{{" in name
        ):
            raise ValueError(f"Unsafe or unresolved path requirement: {name}")
        normalized = name.casefold()
        if normalized in seen:
            raise ValueError(f"Duplicate path requirement: {name}")
        seen.add(normalized)
        yield name, kind, status


def validate_requirements(root, requirements):
    """Check required paths and the kind of existing optional paths."""
    root = Path(root).resolve()
    problems = []
    for name, kind, status in requirement_rows(requirements):
        path = root / name
        if not path.resolve().is_relative_to(root):
            problems.append(f"Path requirement escapes the repository: {name}")
            continue
        try:
            mode = path.stat().st_mode
        except FileNotFoundError:
            if status == "required":
                problems.append(f"Required {kind} is missing: {name}")
            elif path.is_symlink():
                problems.append(f"Expected {kind} at path: {name}")
            continue
        except NotADirectoryError:
            problems.append(f"Expected {kind} at path: {name}")
            continue
        is_kind = stat.S_ISREG if kind == "file" else stat.S_ISDIR
        if not is_kind(mode):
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
            if item["path"] != "templates.json"
        ]
    receipt = json.loads((root / "templates.json").read_text(encoding="utf-8"))
    if not isinstance(receipt, dict) or receipt.get("schemaVersion") != 1:
        raise ValueError("Unsupported templates.json schema.")
    contract = receipt.get("contract")
    if not isinstance(contract, dict):
        raise ContractError("templates.json is missing its local template contract.")
    return contract.get("pathRequirements")


def fail_scan(error):
    raise error


def unresolved_paths(root, catalog):
    ignored = IGNORED_DIRS | ({"src"} if catalog else set())
    found = []
    for current, dirs, files in os.walk(root, onerror=fail_scan):
        directory = Path(current)
        dirs[:] = sorted(
            name for name in dirs if name not in ignored and not (directory / name).is_symlink()
        )
        for name in [*dirs, *sorted(files)]:
            path = directory / name
            if (catalog and "{{" in name) or TOKENS.search(os.fsencode(name)):
                found.append(path.relative_to(root).as_posix())
            elif (
                not catalog
                and not path.is_symlink()
                and path.is_file()
                and path.suffix.casefold() not in BINARY_SUFFIXES
            ):
                with path.open("rb") as source:
                    if any(TOKENS.search(line) for line in source):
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
        command = ["git", "-c", f"safe.directory={root.as_posix()}", "-C", str(root)]
        top_level = subprocess.check_output([*command, "rev-parse", "--show-toplevel"])
        if Path(os.fsdecode(top_level.rstrip())).resolve() == root:
            subprocess.run([*command, "diff", "--check"], check=True)
            subprocess.run([*command, "diff", "--cached", "--check"], check=True)


def verify(root=None, *, catalog=False):
    """Raise an error if the given repo does not follow its local template."""
    root = Path(root or Path.cwd()).resolve()
    validate_requirements(root, contract_requirements(root, catalog))
    try:
        paths = unresolved_paths(root, catalog)
    except OSError as exc:
        raise ValueError(
            f"Could not scan project sources for unresolved template tokens: {exc}"
        ) from exc
    if paths:
        raise ValueError("Unresolved template tokens found:\n" + "\n".join(paths))
    verify_git(root)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", action="store_true")
    args = parser.parse_args(argv)
    try:
        verify(catalog=args.catalog)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

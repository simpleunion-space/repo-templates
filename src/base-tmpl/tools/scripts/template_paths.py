"""Apply the shared portable path and local-state policy for template files."""

import os
import re
import stat
import subprocess
from pathlib import Path, PurePosixPath

LOCAL_DIRECTORIES = frozenset(
    {
        ".agents",
        ".cache",
        ".claude",
        ".codex",
        ".git",
        ".idea",
        ".opencode",
        ".pytest_cache",
        ".ruff_cache",
        ".state",
        ".tmp",
        ".vagrant",
        ".venv",
        ".vs",
        ".vscode",
        "__pycache__",
        "node_modules",
    }
)
LOCAL_FILES = frozenset({".ds_store", "desktop.ini", "thumbs.db", ".netrc", "_netrc", ".npmrc"})
ROOT_OUTPUT_DIRECTORIES = frozenset({"build", "builds", "reports"})
UNITY_CACHE_DIRECTORIES = frozenset(
    {"build", "builds", "library", "logs", "memorycaptures", "temp", "usersettings"}
)
LOCAL_SUFFIXES = (
    ".bak",
    ".key",
    ".jks",
    ".keystore",
    ".log",
    ".p12",
    ".pem",
    ".pfx",
    ".pyc",
    ".pyd",
    ".pyo",
    ".tmp",
    ".ulf",
)
RESERVED_SEGMENT = re.compile(
    r"(?:aux|con|nul|prn|com[1-9В№ВІВі]|lpt[1-9В№ВІВі])(?:\..*)?", re.IGNORECASE
)


def local_path(path: PurePosixPath) -> bool:
    """Keep local settings, secret files and transient state out of template inputs."""
    if path.parts and path.parts[0].casefold() == "coverage":
        return True
    for index, part in enumerate(path.parts):
        name = part.casefold()
        parent = path.parts[index - 1].casefold() if index else ""
        if (
            name in LOCAL_FILES
            or name in LOCAL_DIRECTORIES
            or (name.startswith(".env") and (part != ".env.example" or index < len(path.parts) - 1))
            or (parent == ".aws" and name == "credentials")
            or (parent == ".ssh" and name.startswith("id_") and not name.endswith(".pub"))
            or name.endswith(".egg-info")
            or name.endswith(LOCAL_SUFFIXES)
        ):
            return True
    return False


def profile_output_path(path, profile=None):
    """Exclude actual output roots while allowing those names in unrelated source paths."""
    parts = tuple(part.casefold() for part in path.parts)
    if not parts:
        return False
    if parts[0] in ROOT_OUTPUT_DIRECTORIES:
        return True
    if len(parts) < 3:
        return False
    if (
        profile
        and (profile == "net" or profile.startswith("net-"))
        and parts[0] in {"src", "tests"}
        and parts[2] in {"bin", "obj"}
    ):
        return True
    return (
        profile == "net-unity"
        and parts[:2] == ("src", "{{prj_name}}")
        and parts[2] in UNITY_CACHE_DIRECTORIES
    )


def portable_path(value, *, allow_tokens=False):
    """Parse a safe, normalized repository-relative path."""
    if not isinstance(value, str):
        raise TypeError(f"Invalid portable path: {value!r}")
    path = PurePosixPath(value)
    if (
        not path.parts
        or path.is_absolute()
        or path.as_posix() != value
        or any(
            part.casefold() in {"..", ".git"}
            or part.endswith((" ", "."))
            or RESERVED_SEGMENT.fullmatch(part)
            or re.search(r'[<>:"\\|?*\[\]\x00-\x1f]', part)
            for part in path.parts
        )
        or (not allow_tokens and "{{" in value)
    ):
        raise ValueError(f"Unsafe or unresolved portable path: {value!r}")
    return path


def managed_path(value):
    path = portable_path(value)
    if path.parts[0].casefold() in {"builds", "reports"} or local_path(path):
        raise ValueError(f"Unsafe managed path: {value!r}")
    return path


def required_source_paths(requirements, suffixes):
    """Return required component projects recorded in the portable contract."""
    projects = set()
    for requirement in requirements:
        if requirement["kind"] != "file" or requirement["status"] != "required":
            continue
        path = PurePosixPath(requirement["path"])
        if path.parts[0] in {"src", "tests"} and path.suffix.casefold() in suffixes:
            projects.add(path)
    return projects


def is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def logical_path(path):
    """Keep extended Windows paths out of tools, stored plans and reports."""
    name = os.fspath(path)
    if os.name == "nt":
        if name[:8].upper() == "\\\\?\\UNC\\":
            name = "\\\\" + name[8:]
        elif name.startswith("\\\\?\\"):
            name = name[4:]
    return Path(name)


def filesystem_path(path):
    """Use Windows extended-length paths for local filesystem operations."""
    resolved = os.path.abspath(os.fspath(path))
    if os.name == "nt" and not resolved.startswith("\\\\?\\"):
        if resolved.startswith("\\\\"):
            resolved = "\\\\?\\UNC\\" + resolved[2:]
        else:
            resolved = "\\\\?\\" + resolved
    return Path(resolved)


def independent_file(info):
    return stat.S_ISREG(info.st_mode) and not is_link(info) and info.st_nlink == 1


def strict_entries(root, *, excluded=None):
    """Enumerate ordinary independent entries, rejecting errors and case collisions."""
    root = filesystem_path(root)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or is_link(info):
        raise ValueError(f"Invalid root directory: {root}")
    result = []

    def visit(directory):
        seen = set()
        with os.scandir(directory) as entries:
            for entry in entries:
                path = Path(entry.path)
                relative = PurePosixPath(path.relative_to(root).as_posix())
                if excluded is not None and excluded(relative):
                    continue
                folded = path.name.casefold()
                if folded in seen:
                    raise ValueError(f"Case-insensitive path collision: {relative}")
                seen.add(folded)
                info = entry.stat(follow_symlinks=False)
                # Windows DirEntry.stat does not supply an inode or link count.
                if os.name == "nt" and not info.st_ino:
                    info = path.lstat()
                if is_link(info):
                    raise ValueError(f"Link or reparse point is unsupported: {relative}")
                if stat.S_ISDIR(info.st_mode):
                    result.append(path)
                    visit(path)
                elif independent_file(info):
                    result.append(path)
                else:
                    raise ValueError(f"Special or shared file is unsupported: {relative}")

    visit(root)
    return result


def checked_path(root, parts):
    """Reject links, junctions and occupied ancestors, allowing missing descendants."""
    current = root
    for index, part in enumerate(parts):
        current /= part
        try:
            info = filesystem_path(current).lstat()
        except FileNotFoundError:
            return current.joinpath(*parts[index + 1 :])
        if is_link(info):
            raise ValueError(f"Link or reparse point: {current}")
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Parent path is occupied: {current}")
    return current


class GitPathError(ValueError):
    """Git could not inspect an input path; no content conflict has been established."""


def windows_length(path):
    """Count UTF-16 code units, including both halves of a supplementary character."""
    return len(str(logical_path(path)).encode("utf-16-le", errors="surrogatepass")) // 2


def git_command(root, *args):
    """Build a local Git command without modifying global Windows settings."""
    command = ["git"]
    if os.name == "nt":
        command.extend(("-c", "core.longpaths=true"))
    return [*command, "-C", str(logical_path(root)), *args]


def run_git(root, *args, env=None, check=True, **options):
    """Capture Git diagnostics, including traversal failures reported with exit code zero."""
    settings = {**(os.environ if env is None else env), "LC_ALL": "C"}
    try:
        result = subprocess.run(
            git_command(root, *args), env=settings, capture_output=True, check=False, **options
        )
    except OSError as error:
        if os.name == "nt" and (
            getattr(error, "winerror", None) == 206
            or (windows_length(root) >= 260 and getattr(error, "winerror", None) in {3, 267})
        ):
            raise GitPathError(
                f"Git cannot start for {logical_path(root)} ({windows_length(root)} UTF-16 units, "
                f"WinError {error.winerror}) because a path is too long. "
                "Use a shorter repository or working directory path."
            ) from error
        raise
    diagnostic = (result.stderr or b"").decode("utf-8", errors="replace").strip()
    folded = diagnostic.casefold()
    if result.returncode and (
        "filename too long" in folded
        or "file name too long" in folded
        or "filename or extension is too long" in folded
        or (
            os.name == "nt"
            and windows_length(root) >= 248
            and (
                "cannot change to" in folded
                or "cannot chdir" in folded
                or ("error reading" in folded and "/.git" in folded)
            )
        )
    ):
        raise GitPathError(
            f"Git cannot access {logical_path(root)} "
            f"({windows_length(root)} UTF-16 units, exit {result.returncode}): {diagnostic}. "
            "Check the path length and use a shorter repository or working directory path."
        )
    if (
        not result.returncode
        and diagnostic
        and (
            "status" in args
            or "could not open directory" in folded
            or "filename too long" in folded
            or "file name too long" in folded
        )
    ):
        raise GitPathError(
            f"Git could not inspect {logical_path(root)} "
            f"({windows_length(root)} UTF-16 units, exit 0 with warning): {diagnostic}. "
            "Check Git path support and retry from a shorter path if necessary."
        )
    if check:
        result.check_returncode()
    return result

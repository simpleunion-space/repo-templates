"""Apply the shared portable path and local-state policy for template files."""

import re
import stat
from pathlib import PurePosixPath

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
LOCAL_FILES = frozenset({".ds_store", "desktop.ini", "thumbs.db"})
LOCAL_SUFFIXES = (
    ".bak",
    ".key",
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
    r"(?:aux|con|nul|prn|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?", re.IGNORECASE
)


def local_path(path: PurePosixPath) -> bool:
    """Keep local settings, secret files and transient state out of template inputs."""
    for part in path.parts:
        name = part.casefold()
        if (
            name in LOCAL_FILES
            or name in LOCAL_DIRECTORIES
            or ((name == ".env" or name.startswith(".env.")) and part != ".env.example")
            or name.endswith(LOCAL_SUFFIXES)
        ):
            return True
    return False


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


def checked_path(root, parts):
    """Reject links, junctions and occupied ancestors, allowing missing descendants."""
    current = root
    for index, part in enumerate(parts):
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return current.joinpath(*parts[index + 1 :])
        if is_link(info):
            raise ValueError(f"Link or reparse point: {current}")
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Parent path is occupied: {current}")
    return current

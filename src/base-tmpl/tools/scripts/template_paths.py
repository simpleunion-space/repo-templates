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
    for index, part in enumerate(path.parts):
        name = part.casefold()
        parent = path.parts[index - 1].casefold() if index else ""
        if (
            name in LOCAL_FILES
            or name in LOCAL_DIRECTORIES
            or (name.startswith(".env") and (part != ".env.example" or index < len(path.parts) - 1))
            or (parent == ".aws" and name == "credentials")
            or (parent == ".ssh" and name.startswith("id_") and not name.endswith(".pub"))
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

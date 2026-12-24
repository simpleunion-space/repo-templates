"""Prepare a writable Unity project copy without carrying across editor caches."""

import json
import os
import posixpath
import re
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from build_inputs import copy_inputs
from template_paths import checked_path, local_path, portable_path
from template_receipt import version as package_version

EDITOR_VERSION = re.compile(
    r"(?m)^m_EditorVersion:[ \t]*([0-9]{4}\.[0-9]+\.[0-9]+[abfp][0-9]+)[ \t]*$"
)
ROOT_CACHES = {
    "library",
    "temp",
    "logs",
    "usersettings",
    "obj",
    "build",
    "builds",
    "memorycaptures",
}


def project_settings(project):
    settings = Path("tests") / project / "unity-runner.json"
    values = json.loads(settings.read_text(encoding="utf-8"))
    if not isinstance(values, dict) or values.get("platform") not in ("EditMode", "PlayMode"):
        raise ValueError(f"Specify EditMode or PlayMode in {settings}.")
    scene = values.get("scene")
    if not isinstance(scene, str) or "\\" in scene:
        raise ValueError(f"Specify a Unity scene relative to the project in {settings}.")
    path = PurePosixPath(scene)
    source = checked_path(Path.cwd(), ("src", project))
    if (
        len(path.parts) < 2
        or path.parts[0] != "Assets"
        or ".." in path.parts
        or path.suffix != ".unity"
    ):
        raise ValueError(f"Unity build scene is invalid: {source / path}")
    target = checked_path(source, path.parts)
    if not target.is_file():
        raise ValueError(f"Unity build scene is missing: {target}")
    return values["platform"], path.as_posix()


def verify_local_package(source, name, reference):
    raw = reference.removeprefix("file:")
    if not raw or raw.startswith("/") or "\\" in raw or ":" in raw:
        raise ValueError(f"Unity package {name} needs a relative file: path inside the project.")
    try:
        path = portable_path(posixpath.normpath(f"Packages/{raw}"))
        if path.parts[0].casefold() in ROOT_CACHES or local_path(
            PurePosixPath("src") / source.name / path
        ):
            raise ValueError("the package is in a cache excluded from staging")
        target = checked_path(source, path.parts)
        if not (target.is_dir() or target.is_file()):
            raise ValueError("the package is missing or is not a regular file or directory")
    except ValueError as error:
        raise ValueError(f"Invalid Unity package path for {name}: {error}") from error


def verify_project(project, *, expected_version=None):
    source = checked_path(Path.cwd(), ("src", project))
    manifest = checked_path(source, ("Packages", "manifest.json"))
    document = json.loads(manifest.read_text(encoding="utf-8"))
    dependencies = document.get("dependencies") if isinstance(document, dict) else None
    if not isinstance(dependencies, dict) or any(
        not name or not isinstance(version, str) or not version.strip()
        for name, version in dependencies.items()
    ):
        raise ValueError(f"Invalid Unity package dependencies in {manifest}.")
    for name, reference in dependencies.items():
        if reference.startswith("file:"):
            verify_local_package(source, name, reference)
        else:
            try:
                package_version(reference)
            except ValueError as error:
                raise ValueError(f"Unity package {name} requires SemVer or a local file: path.") from error
    version = checked_path(source, ("ProjectSettings", "ProjectVersion.txt"))
    versions = EDITOR_VERSION.findall(version.read_text(encoding="utf-8-sig"))
    if len(versions) != 1:
        raise ValueError(f"Specify a valid m_EditorVersion in {version}.")
    if expected_version is not None and versions[0] != expected_version:
        raise ValueError(f"Unity Editor version in {version} differs from templates.json.")
    return project_settings(project)


@contextmanager
def staged_project(source):
    source = source.absolute()
    workspace = checked_path(Path.cwd(), (".tmp",))
    workspace.mkdir(exist_ok=True)

    scratch_root = str(workspace)
    if os.name == "nt" and not scratch_root.startswith("\\\\?\\"):
        # Python must remove Editor cache files whose paths exceed MAX_PATH.
        if scratch_root.startswith("\\\\"):
            scratch_root = "\\\\?\\UNC\\" + scratch_root[2:]
        else:
            scratch_root = "\\\\?\\" + scratch_root
    with TemporaryDirectory(prefix="unity-", dir=scratch_root) as scratch:
        copy = workspace / Path(scratch).name / "project"

        def excluded(path):
            return path.parts[0].casefold() in ROOT_CACHES or (
                path.suffix.casefold() == ".meta"
                and local_path(PurePosixPath("src") / source.name / path.with_suffix(""))
            )

        copy_inputs(source, copy, exclude=excluded)
        yield copy

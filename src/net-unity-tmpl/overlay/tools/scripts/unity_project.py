"""Prepare a writable Unity project copy without carrying across editor caches."""

import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


def editor_command():
    if executable := os.environ.get("UNITY_EXECUTABLE"):
        return [executable, "-batchmode"]
    return ["unity-editor"]


@contextmanager
def staged_project(source):
    with TemporaryDirectory(prefix=f"unity-{source.name}-") as scratch:
        copy = Path(scratch) / "project"
        shutil.copytree(
            source,
            copy,
            ignore=shutil.ignore_patterns("Library", "Temp", "Logs", "UserSettings", "obj"),
        )
        yield copy

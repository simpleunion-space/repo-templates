"""Copy only ordinary, non-local inputs into profile build staging."""

import shutil
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath

if __package__:
    from .template_paths import (
        checked_path,
        filesystem_path,
        independent_file,
        is_link,
        local_path,
        strict_entries,
    )
else:
    from template_paths import (
        checked_path,
        filesystem_path,
        independent_file,
        is_link,
        local_path,
        strict_entries,
    )


def copy_inputs(source, destination, *, exclude=None):
    """Keep local secrets, generated caches and links out of build input trees."""
    root = Path.cwd().resolve()
    source = Path(source).absolute()
    relative = source.relative_to(root)
    if ".." in relative.parts:
        raise ValueError(f"Build input path leaves the repository: {source}")
    checked_path(root, relative.parts)
    source = filesystem_path(source)
    destination = filesystem_path(Path(destination).absolute())
    prefix = PurePosixPath(relative.as_posix())

    def excluded(path):
        return local_path(prefix / path) or (exclude is not None and exclude(path))

    entries = strict_entries(source, excluded=excluded)
    destination.mkdir()
    for child in entries:
        info = child.lstat()
        if child.name == ".env.example" and stat.S_ISDIR(info.st_mode):
            continue
        target = destination / child.relative_to(source)
        if is_link(info):
            raise ValueError(f"Link or reparse point in build inputs: {child}")
        if stat.S_ISDIR(info.st_mode):
            target.mkdir()
        elif independent_file(info):
            shutil.copy2(child, target, follow_symlinks=False)
            if not independent_file(target.lstat()):
                raise ValueError(f"Build input changed while copying: {child}")
        else:
            raise ValueError(f"Expected an independent regular build input: {child}")


def verify_artifact_paths(paths):
    """Reject local secrets and caches published by a build tool."""
    for path in paths:
        member = PurePosixPath(path)
        if (
            not member.parts
            or member.is_absolute()
            or PureWindowsPath(path).anchor
            or "\\" in path
            or ".." in member.parts
            or local_path(PurePosixPath("src") / member)
        ):
            raise ValueError(f"Unexpected local or unsafe file in build artifact: {path}")


def verify_artifact_tree(root):
    """Check build output names without descending through redirected directories."""
    root = filesystem_path(root)

    def inspect(directory):
        for child in directory.iterdir():
            verify_artifact_paths([child.relative_to(root).as_posix()])
            info = child.lstat()
            if is_link(info):
                # macOS app bundles may contain internal framework links.
                target = filesystem_path(child.resolve(strict=True))
                if not target.is_relative_to(root):
                    raise ValueError(f"Link escapes the build artifact: {child}")
                verify_artifact_paths([target.relative_to(root).as_posix()])
            elif stat.S_ISDIR(info.st_mode):
                inspect(child)
            elif not stat.S_ISREG(info.st_mode):
                raise ValueError(f"Unexpected file type in build artifact: {child}")

    inspect(root)

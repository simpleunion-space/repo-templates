"""Publish staged build artifacts and recover interrupted replacements."""

import os
import shutil
import stat
import sys
from contextlib import contextmanager


def present(path, kind):
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(metadata, "st_file_attributes", 0)
    if not kind(metadata.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Invalid build destination: {path}")
    return True


def build_directory(path):
    if not present(path, stat.S_ISDIR):
        path.mkdir(exist_ok=True)
        present(path, stat.S_ISDIR)


@contextmanager
def lock_build(path):
    present(path, stat.S_ISREG)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "r+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError(f"Cannot acquire build lock: {path}: {error}") from error
        yield


def recover_outputs(work, destinations):
    if not present(work, stat.S_ISDIR):
        return
    journal = work / "pending"
    if present(journal, stat.S_ISREG):
        for directory in (work / "next", work / "previous"):
            if not present(directory, stat.S_ISDIR):
                raise ValueError(f"Missing build recovery directory: {directory}")
        for component, destination in reversed(tuple(destinations.items())):
            candidate = work / "next" / component
            previous = work / "previous" / component
            if not present(candidate, stat.S_ISDIR):
                if not present(destination, stat.S_ISDIR):
                    raise ValueError(f"Missing staged and published artifact: {destination}")
                destination.rename(candidate)
            if present(previous, stat.S_ISDIR):
                if present(destination, stat.S_ISDIR):
                    raise ValueError(f"Unexpected artifact in rollback path: {destination}")
                previous.rename(destination)
        journal.unlink()


def publish_outputs(work, destinations):
    stage = work / "next"
    previous = work / "previous"
    for component in destinations:
        candidate = stage / component
        if not present(candidate, stat.S_ISDIR) or not any(candidate.iterdir()):
            raise ValueError(f"Build produced no artifacts: {destinations[component]}")
    previous.mkdir()
    journal = work / "pending"
    journal.touch(exist_ok=False)
    for component, destination in destinations.items():
        if present(destination, stat.S_ISDIR):
            destination.rename(previous / component)
        (stage / component).rename(destination)
    journal.unlink()


@contextmanager
def staged_outputs(work, destinations):
    """Publish the complete output set under one lock, restoring it after interruption."""
    with lock_build(work.with_suffix(work.suffix + ".lock")):
        for destination in destinations.values():
            if destination.parent.resolve() != destination.parent:
                raise ValueError(f"Redirected build output: {destination}")
            present(destination, stat.S_ISDIR)
        if present(work, stat.S_ISDIR):
            recover_outputs(work, destinations)
            shutil.rmtree(work)
        work.mkdir()
        try:
            stage = work / "next"
            stage.mkdir()
            yield stage
            publish_outputs(work, destinations)
        finally:
            original_failure = sys.exc_info()[1]
            try:
                recover_outputs(work, destinations)
            except (OSError, ValueError) as error:
                message = f"Build recovery required at {work}: {error}"
                if original_failure is None:
                    raise RuntimeError(message) from error
                print(message, file=sys.stderr)
            else:
                try:
                    shutil.rmtree(work)
                except OSError as error:
                    print(f"Could not remove build staging at {work}: {error}", file=sys.stderr)


@contextmanager
def staged_build(output):
    output = output.absolute()
    if output.parent.resolve() != output.parent:
        raise ValueError(f"Redirected build output: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with staged_outputs(output.with_name(f".{output.name}.build"), {"artifact": output}) as stage:
        artifact = stage / "artifact"
        artifact.mkdir()
        yield artifact

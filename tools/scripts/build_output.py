"""Publish staged build artifacts and recover interrupted replacements."""

import errno
import json
import os
import shutil
import stat
import sys
import time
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


def move_output(source, destination):
    """Retry a sharing violation without replacing an unexpected directory."""
    identity = source.lstat()
    for delay in (0.1, 0.3, 0.7, 1.5, None):
        if not present(source, stat.S_ISDIR) or not os.path.samestat(identity, source.lstat()):
            raise ValueError(f"Staged build directory changed: {source}")
        if os.path.lexists(destination):
            raise ValueError(f"Unexpected build destination: {destination}")
        try:
            source.rename(destination)
            return
        except OSError as error:
            if (
                not os.path.lexists(source)
                and present(destination, stat.S_ISDIR)
                and identity.st_ino
                and os.path.samestat(identity, destination.lstat())
            ):
                return
            transient = (
                getattr(error, "winerror", None) in {5, 32, 33}
                if os.name == "nt"
                else sys.platform == "linux" and error.errno in {errno.EACCES, errno.EBUSY}
            )
            if delay is None or not transient:
                raise
            time.sleep(delay)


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


def output_tree(folder):
    """Record filesystem identities and file metadata across a directory rename."""
    if not present(folder, stat.S_ISDIR):
        return None
    tree = {}
    pending = [folder]
    while pending:
        path = pending.pop()
        info = path.lstat()
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Redirected build entry: {path}")
        identity = [info.st_dev, info.st_ino, info.st_mode]
        if stat.S_ISDIR(info.st_mode):
            pending.extend(path.iterdir())
        elif stat.S_ISREG(info.st_mode):
            identity.extend((info.st_size, info.st_mtime_ns, info.st_ctime_ns))
        else:
            raise ValueError(f"Unexpected build entry: {path}")
        tree[path.relative_to(folder).as_posix()] = identity
    return tree


def journal_state(work, destinations):
    return {
        component: {
            "next": output_tree(work / "next" / component),
            "previous": output_tree(destination),
        }
        for component, destination in destinations.items()
    }


def confirm_output(path, expected):
    if output_tree(path) != expected:
        raise ValueError(f"Build output changed independently; preserve both copies at {path}")


def read_record(journal, destinations):
    try:
        entries = json.loads(journal.read_text(encoding="utf-8"))
        if not isinstance(entries, dict) or set(entries) != set(destinations):
            raise ValueError("Unexpected build recovery components")
        for component, saved in entries.items():
            if not isinstance(saved, dict) or not saved.get("next") or "previous" not in saved:
                raise ValueError(f"Invalid build journal for {component}")
    except (ValueError, UnicodeError) as error:
        raise ValueError(
            f"Unconfirmed build ownership, inspect {journal} before recovery"
        ) from error
    return entries


def check_layout(work, destinations, marker):
    """Reject extra objects, including competing journals, before moving or cleaning."""
    for path in work.iterdir():
        if path.name not in {"next", "previous", marker}:
            raise ValueError(f"Unexpected build staging entry: {path}")
    for directory in (work / "next", work / "previous"):
        if not present(directory, stat.S_ISDIR):
            if marker is None:
                continue
            raise ValueError(f"Missing build recovery directory: {directory}")
        if any(child.name not in destinations for child in directory.iterdir()):
            raise ValueError(f"Unexpected build recovery content: {directory}")


def confirm_layout(work, destinations, entries, *, installed):
    """Validate all three names before committing a decision or deleting a backup."""
    for component, destination in destinations.items():
        saved = entries[component]
        confirm_output(work / "next" / component, None if installed else saved["next"])
        confirm_output(work / "previous" / component, saved["previous"] if installed else None)
        confirm_output(destination, saved["next" if installed else "previous"])


def recover_outputs(work, destinations):
    if not present(work, stat.S_ISDIR):
        return
    journal = work / "pending"
    if not present(journal, stat.S_ISREG):
        return
    entries = read_record(journal, destinations)
    check_layout(work, destinations, "pending")
    # Reconcile the entire set before changing even one destination. The same three
    # layouts also cover an interruption in the middle of recovery itself.
    moves = []
    for component, destination in reversed(tuple(destinations.items())):
        candidate = work / "next" / component
        previous = work / "previous" / component
        saved = entries[component]
        new, old = saved["next"], saved["previous"]
        if not present(candidate, stat.S_ISDIR):
            confirm_output(destination, new)
            confirm_output(previous, old)
            moves.append((destination, candidate, new))
        else:
            confirm_output(candidate, new)
            if not present(previous, stat.S_ISDIR):
                confirm_output(destination, old)
                continue
            confirm_output(destination, None)
            confirm_output(previous, old)
        if old is not None:
            moves.append((previous, destination, old))
    for source, target, expected in moves:
        confirm_output(source, expected)
        move_output(source, target)
    check_layout(work, destinations, "pending")
    confirm_layout(work, destinations, entries, installed=False)
    # Keep the original identities until cleanup has rechecked the recovered tree.
    journal.rename(work / "recovered")


def publish_outputs(work, destinations):
    stage = work / "next"
    previous = work / "previous"
    for component in destinations:
        candidate = stage / component
        if not present(candidate, stat.S_ISDIR) or not any(candidate.iterdir()):
            raise ValueError(f"Build produced no artifacts: {destinations[component]}")
    previous.mkdir()
    journal = work / "pending"
    entries = journal_state(work, destinations)
    with journal.open("x", encoding="utf-8") as stream:
        json.dump(entries, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    check_layout(work, destinations, "pending")
    for component, destination in destinations.items():
        saved = entries[component]
        confirm_output(destination, saved["previous"])
        if saved["previous"] is not None:
            move_output(destination, previous / component)
        confirm_output(stage / component, saved["next"])
        move_output(stage / component, destination)
    check_layout(work, destinations, "pending")
    confirm_layout(work, destinations, entries, installed=True)
    journal.rename(work / "installed")


def discard_staging(work, destinations, *, active=False):
    """Retire only a verified transaction or our own unfinished build."""
    if not present(work, stat.S_ISDIR):
        return
    marker = next(
        (name for name in ("installed", "recovered") if present(work / name, stat.S_ISREG)),
        None,
    )
    check_layout(work, destinations, marker)
    if marker:
        entries = read_record(work / marker, destinations)
        confirm_layout(work, destinations, entries, installed=marker == "installed")
    else:
        for name in ("previous", "next"):
            directory = work / name
            if name == "next" and active and not present(work / "previous", stat.S_ISDIR):
                continue
            if present(directory, stat.S_ISDIR) and any(directory.iterdir()):
                raise ValueError(f"Unconfirmed build data retained at {directory}")
    shutil.rmtree(work)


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
            discard_staging(work, destinations)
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
                    discard_staging(work, destinations, active=True)
                except (OSError, ValueError) as error:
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

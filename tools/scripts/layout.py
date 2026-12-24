"""Catalog-only output locations and lossless transition from per-run folders."""

import errno
import json
import os
import shutil
import stat
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

from tools.checks.check_progress import save_bytes
from tools.scripts.build_output import lock_build, move_output, present, staged_outputs
from tools.scripts.template_paths import checked_path, filesystem_path, is_link


def workspace(root):
    path = checked_path(root, ("builds", "tmp"))
    path.mkdir(parents=True, exist_ok=True)
    present(path, stat.S_ISDIR)
    if path.stat().st_dev != path.parent.stat().st_dev:
        raise ValueError(f"Temporary results must share a volume with builds: {path}")
    return path


@contextmanager
def test_mounts(root):
    """Точки монтирования Docker убираем, только если они созданы здесь и пусты."""
    area = workspace(root)
    with ExitStack() as cleanup:
        for name in ("tests", "template-bind-mount"):
            path = checked_path(area, (name,))
            if present(path, stat.S_ISDIR):
                continue
            path.mkdir()
            cleanup.callback(remove_empty_mount, path, path.lstat())
        yield


def remove_empty_mount(path, identity):
    try:
        if present(path, stat.S_ISDIR) and os.path.samestat(path.lstat(), identity):
            path.rmdir()
    except OSError as error:
        if error.errno in {errno.ENOTEMPTY, errno.EEXIST}:
            # Каталог ещё нужен параллельному запуску.
            return
        print(f"Cannot retire test mount {path}: {error}", file=sys.stderr)


@contextmanager
def session_directory(root, prefix):
    """Своя короткая папка операции и очистка длинных путей Windows."""
    area = workspace(root)
    folder = checked_path(area, (prefix + uuid4().hex[:12],))
    folder.mkdir(mode=0o700)
    identity = folder.lstat()

    def retry(action, name, info):
        if os.name != "nt" or not isinstance(info[1], PermissionError):
            raise info[1]
        if is_link(os.lstat(name)):
            raise ValueError(f"Redirected temporary path: {name}")
        os.chmod(name, stat.S_IWRITE)
        action(name)

    try:
        yield folder
    finally:
        failure = sys.exc_info()[1]
        try:
            if present(folder, stat.S_ISDIR):
                if not os.path.samestat(folder.lstat(), identity):
                    raise ValueError("Directory has been replaced")
                shutil.rmtree(filesystem_path(folder), onerror=retry)
        except (OSError, ValueError) as error:
            print(f"Cannot clean up {folder}: {error}", file=sys.stderr)
            if failure is None:
                raise


@contextmanager
def retire_lock(path):
    """Убираем только свободную блокировку, сохраняя блокировки параллельных задач."""
    try:
        yield
    finally:
        if present(path, stat.S_ISREG):
            try:
                with lock_build(path):
                    identity = path.lstat()
                    if os.name != "nt":
                        path.unlink()
                if os.name == "nt" and os.path.samestat(identity, path.lstat()):
                    path.unlink()
            except FileNotFoundError:
                pass
            except ValueError:
                # Блокировку успел захватить другой запуск.
                pass
            except OSError as error:
                print(f"Cannot clean lock {path}: {error}", file=sys.stderr)


@contextmanager
def scoped_lock(path):
    with retire_lock(path), lock_build(path):
        yield


@contextmanager
def staged_results(work, destinations):
    with (
        retire_lock(work.with_suffix(work.suffix + ".lock")),
        staged_outputs(work, destinations) as stage,
    ):
        yield stage


def command_lock(root, name):
    return scoped_lock(checked_path(workspace(root), (name + ".lock",)))


def latest(root, command, content):
    path = checked_path(root, ("reports", command + ".md"))
    path.parent.mkdir(exist_ok=True)
    save_bytes(path, content.encode("utf-8"))
    return path


def inventory(path):
    """Compare every name and file identity across a same-volume directory rename."""
    pending = [filesystem_path(path)]
    records = {}
    while pending:
        child = pending.pop()
        info = child.lstat()
        if is_link(info):
            raise ValueError(f"Redirected legacy entry: {child}")
        key = child.relative_to(filesystem_path(path)).as_posix()
        if stat.S_ISDIR(info.st_mode):
            pending.extend(child.iterdir())
        elif not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Unsupported legacy entry: {child}")
        records[key] = [info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns]
    return records


def old_paths(root):
    paths = {}
    for name in ("reports", "builds/publication"):
        path = checked_path(root, Path(name).parts)
        if not present(path, stat.S_ISDIR):
            continue
        if name == "reports":
            children = list(path.iterdir())
            if not any(child.is_dir() and child.name != "logs" for child in children):
                continue
            if any(not child.is_dir() for child in children):
                raise ValueError(f"Mixed legacy and current reports in {path}")
        paths[name] = path.name
    for component in ("site", "catalog"):
        path = checked_path(root, ("builds", component))
        if present(path, stat.S_ISDIR):
            if not any((path / config).is_dir() for config in ("debug", "release")):
                if any(path.iterdir()) and not any(
                    child.name in {"index.html", "repo-templates-catalog-manifest.json"}
                    for child in path.iterdir()
                ):
                    raise ValueError(f"Unrecognized previous output at {path}")
                continue
            if any(
                child.name not in {"debug", "release"} or not present(child, stat.S_ISDIR)
                for child in path.iterdir()
            ):
                raise ValueError(f"Unexpected previous build in {path}")
            paths[f"builds/{component}"] = component
    for config in ("debug", "release"):
        name = f"builds/.catalog-{config}.build"
        if os.path.lexists(root / name):
            raise ValueError(f"Recover the interrupted {config} build before migration: {name}")
        if present(root / (name + ".lock"), stat.S_ISREG):
            paths[name + ".lock"] = Path(name + ".lock").name
    return paths


def preserve_work(root, archive):
    """Сохранить прежние служебные файлы с уже перенесёнными результатами."""
    old = checked_path(root, ("builds", ".work"))
    if not present(old, stat.S_ISDIR):
        return
    if not present(checked_path(old, ("migrated",)), stat.S_ISREG):
        raise ValueError(f"Unknown or incomplete previous layout at {old}")
    destination = checked_path(archive, ("work",))
    if os.path.lexists(destination):
        raise ValueError(f"Occupied legacy directory: {destination}")
    if any(
        os.path.lexists(old / name)
        for name in (
            "moving.json",
            "generation.json",
            "generation",
            "previous-projects",
            "catalog",
            "release-build",
        )
    ):
        raise ValueError(f"Check previous activity and recover unfinished operations at {old}")
    with ExitStack() as occupied:
        for path in sorted(old.glob("*.lock")):
            occupied.enter_context(lock_build(path))
        entries = inventory(old)
    if inventory(old) != entries:
        raise ValueError(f"Previous layout is still changing: {old}")
    archive.mkdir(exist_ok=True)
    move_output(filesystem_path(old), filesystem_path(destination))
    if inventory(destination) != entries:
        raise ValueError(f"Check preserved files at {destination}")


def migrate(root):
    """Move complete old directories. A journal permits retry after any rename."""
    area = workspace(root)
    journal = checked_path(area, ("moving.json",))
    archive = checked_path(root, ("builds", "legacy"))
    marker = checked_path(archive, ("migrated",))
    with command_lock(root, "layout"):
        preserve_work(root, archive)
        if (
            not present(marker, stat.S_ISREG)
            and present(archive, stat.S_ISDIR)
            and present(checked_path(archive, ("work", "migrated")), stat.S_ISREG)
        ):
            save_bytes(marker, b"1\n")
        if present(marker, stat.S_ISREG):
            if present(journal, stat.S_ISREG):
                raise ValueError(f"Unresolved migration journal: {journal}")
            return
        if present(journal, stat.S_ISREG):
            moves = json.loads(journal.read_text(encoding="utf-8"))
        else:
            paths = old_paths(root)
            if not paths:
                return
            if present(archive, stat.S_ISDIR) and any(archive.iterdir()):
                raise ValueError(f"Occupied legacy directory: {archive}")
            with ExitStack() as previous:
                for name in paths:
                    if name.endswith(".lock"):
                        previous.enter_context(lock_build(root / name))
                old_lock = checked_path(root, ("builds", "publication", "publication.lock"))
                if present(old_lock, stat.S_ISREG):
                    previous.enter_context(lock_build(old_lock))
                moves = {name: [target, inventory(root / name)] for name, target in paths.items()}
                save_bytes(journal, json.dumps(moves, ensure_ascii=False).encode())
        allowed = {
            "reports",
            "catalog",
            "site",
            "publication",
            ".catalog-debug.build.lock",
            ".catalog-release.build.lock",
        }
        if archive.is_dir() and any(
            child.name not in {row[0] for row in moves.values()} for child in archive.iterdir()
        ):
            raise ValueError("Unexpected data in builds/legacy")
        pending = []
        for name, (target, saved) in moves.items():
            expected = target if target == "reports" else f"builds/{target}"
            if target not in allowed or name != expected:
                raise ValueError("Invalid migration journal")
            src = checked_path(root, Path(name).parts)
            dst = checked_path(archive, (target,))
            here, there = os.path.lexists(src), os.path.lexists(dst)
            if here == there or inventory(src if here else dst) != saved:
                raise ValueError(f"Missing, occupied or changed migration path: {src} -> {dst}")
            if here:
                pending.append((src, dst, saved))
        archive.mkdir(exist_ok=True)
        for src, dst, saved in pending:
            if os.path.lexists(dst) or inventory(src) != saved:
                raise ValueError(f"Occupied migration target: {dst}")
            if src.name.endswith(".lock"):
                src.rename(dst)
            else:
                move_output(filesystem_path(src), filesystem_path(dst))
            if inventory(dst) != saved:
                raise ValueError(f"Check moved files at {dst}")
        journal.rename(marker)
        (root / "reports").mkdir(exist_ok=True)
        print(f"Previous results preserved at {archive}")


if __name__ == "__main__":
    migrate(Path.cwd())

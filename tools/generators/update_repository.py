"""Plan, apply and recover offline catalog updates using templates.json."""

import argparse
import base64
import errno
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

if __package__:
    from ..scripts import template_paths
    from .manifest import replay_arguments, template_receipt, version
    from .release import CATALOG, child_environment, git, read_archive, render
else:
    from manifest import replay_arguments, template_receipt, version
    from release import CATALOG, child_environment, git, read_archive, render
    from scripts import template_paths

RECEIPT = "templates.json"
STATE = "template-updater"
PLAN_SCHEMA = 3
checked_path = template_paths.checked_path
relative_path = template_paths.managed_path


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def project_root(path):
    root = path.resolve(strict=True)
    top = Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel").rstrip())).resolve()
    if root != top or root == CATALOG or root in CATALOG.parents:
        raise ValueError("Specify a consuming Git repository root")
    return root


def file_state(root, rel, *, local_mode=True):
    item = checked_path(root, relative_path(rel).parts)
    try:
        info = item.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Expected an independent regular file: {rel}")
    state = {
        "data": base64.b64encode(item.read_bytes()).decode("ascii"),
        "executable": os.name != "nt" and bool(info.st_mode & stat.S_IXUSR),
    }
    if local_mode and os.name != "nt":
        state["mode"] = stat.S_IMODE(info.st_mode)
    return state


def data(state):
    return base64.b64decode(state["data"], validate=True)


def file_identity_info(info):
    return [info.st_dev, info.st_ino]


def owns_file(path, identity):
    """Use recorded filesystem identity and reject an unconfirmed replacement."""
    if identity is None or not identity[1]:
        return False
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return (
        stat.S_ISREG(info.st_mode)
        and not template_paths.is_link(info)
        and file_identity_info(info) == identity
    )


def atomic_write(
    path, content, executable=False, *, mode=None, temporary=None, private=False, on_create=None
):
    if temporary is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".template-write-", dir=path.parent)
        temp = Path(name)
    else:
        temp = temporary
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    identity = file_identity_info(os.fstat(fd))
    try:
        with os.fdopen(fd, "wb") as stream:
            if on_create is not None:
                on_create(identity)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name != "nt" and not private:
            temp.chmod(mode if mode is not None else (0o755 if executable else 0o644))
        if not owns_file(temp, identity):
            raise ValueError(f"Temporary file changed while writing: {temp}")
        os.replace(temp, path)
    finally:
        if owns_file(temp, identity):
            temp.unlink(missing_ok=True)


def replace_file(root, rel, state, *, temporary=None, on_create=None):
    path = checked_path(root, relative_path(rel).parts)
    if state is None:
        path.unlink(missing_ok=True)
    else:
        atomic_write(
            path,
            data(state),
            state["executable"],
            mode=state.get("mode"),
            temporary=temporary,
            on_create=on_create,
        )


def template_state(state):
    """Compare release bytes and Git's executable flag independently of local permissions."""
    if state is None:
        return None
    return {key: value for key, value in state.items() if key != "mode"}


def updated_mode(state, current):
    if state is None or os.name == "nt":
        return state
    executable = state["executable"]
    mode = current.get("mode") if current else None
    if mode is None:
        mode = 0o755 if executable else 0o644
    elif executable != current["executable"]:
        mode = mode | ((mode & 0o444) >> 2) | stat.S_IXUSR if executable else mode & ~0o111
    return {**state, "mode": mode}


def read_receipt(root):
    state = file_state(root, RECEIPT)
    if state is None:
        raise ValueError(
            "templates.json is missing; connect the project to a catalog release first"
        )
    receipt = json.loads(data(state))
    template_receipt.normalized_receipt(receipt)
    if receipt["source"] != "release":
        raise ValueError("A release-based templates.json is required")
    return receipt, receipt["templates"][0]["version"]


def template_files(root):
    files = set()
    for path in root.rglob("*"):
        if template_paths.is_link(path.lstat()):
            raise ValueError(f"Link in rendered release: {path}")
        if not path.is_dir():
            files.add(relative_path(path.relative_to(root).as_posix()).as_posix())
    return files


def merge_text(old, current, new, scratch):
    if not all(state is not None for state in (old, current, new)):
        return None
    try:
        texts = [data(state) for state in (current, old, new)]
        for content in texts:
            content.decode("utf-8")
            if b"\0" in content:
                return None
    except UnicodeDecodeError:
        return None
    restore_crlf = (
        b"\r\n" in texts[0]
        and b"\n" not in texts[0].replace(b"\r\n", b"")
        and all(b"\r\n" not in content for content in texts[1:])
    )
    if restore_crlf:
        texts[0] = texts[0].replace(b"\r\n", b"\n")
    paths = [scratch / name for name in ("current", "old", "new")]
    for path, content in zip(paths, texts, strict=True):
        path.write_bytes(content)
    result = subprocess.run(
        ["git", "merge-file", "-p", *map(str, paths)],
        capture_output=True,
        check=False,
        env=child_environment(),
    )
    if result.returncode:
        return None
    return {
        "data": base64.b64encode(
            result.stdout.replace(b"\n", b"\r\n") if restore_crlf else result.stdout
        ).decode("ascii"),
        "executable": (
            new["executable"]
            if current["executable"] == old["executable"]
            else current["executable"]
        ),
    }


def planned_states(actions):
    changed = {}
    for item in actions:
        if "from" in item:
            changed[item["from"]] = None
        changed[item["path"]] = item["after"]
    return changed


def contract_conflicts(root, contract, actions):
    """Check the target requirements against the worktree after planned writes."""
    changed = planned_states(actions)
    new_parents = {
        parent.as_posix()
        for path, state in changed.items()
        if state is not None
        for parent in relative_path(path).parents
    }
    for rule in contract["pathRequirements"]:
        path = rule["path"]
        if path in changed:
            kind = "file" if changed[path] is not None else None
        elif path in new_parents:
            kind = "directory"
        else:
            try:
                current = checked_path(root, relative_path(path).parts)
                kind = "directory" if current.is_dir() else "file" if current.is_file() else None
                if kind is None and current.exists():
                    kind = "unsupported"
            except (OSError, ValueError) as error:
                yield {"path": path, "reason": str(error)}
                continue
        if kind != rule["kind"] and (kind is not None or rule["status"] == "required"):
            yield {
                "path": path,
                "reason": f"Target contract requires a {rule['kind']} at this path",
            }


def by_folded_path(paths):
    result = {path.casefold(): path for path in paths}
    if len(result) != len(paths):
        raise ValueError("Managed files collide ignoring case")
    return result


def case_siblings(root, path):
    """Read directory entry spellings even on case-insensitive filesystems."""
    destination = checked_path(root, relative_path(path).parts)
    try:
        return {
            entry.name
            for entry in destination.parent.iterdir()
            if entry.name.casefold() == destination.name.casefold()
        }
    except FileNotFoundError:
        return set()


def plan_file(root, old_dir, new_dir, old_path, new_path, scratch):
    path = new_path or old_path
    before = file_state(old_dir, old_path, local_mode=False) if old_path else None
    after = file_state(new_dir, new_path, local_mode=False) if new_path else None
    rename = old_path and new_path and old_path != new_path
    if rename:
        old, new = relative_path(old_path), relative_path(new_path)
        if old.parent != new.parent:
            raise ValueError("Manual migration required: directory name changes case")
        siblings = case_siblings(root, path)
        if siblings == {new.name} and template_state(file_state(root, path)) == after:
            return None
        if siblings != {old.name}:
            raise ValueError("Case-only rename conflicts with the local directory entries")
    elif before == after:
        return None
    current = file_state(root, old_path or path)
    comparable = template_state(current)
    if not rename and comparable == after:
        return None
    if comparable != before and comparable != after:
        after = merge_text(before, current, after, scratch)
        if after is None:
            raise ValueError("Both the project and the release changed the file")
    action = {"path": path, "before": current, "after": updated_mode(after, current)}
    if rename:
        action["from"] = old_path
    return action


def prepare_plan(root, target, scratch, catalog=CATALOG):
    receipt, source = read_receipt(root)
    rendered = []
    args = replay_arguments(receipt)
    for label, release in (("base", source), ("target", target)):
        work = scratch / label
        work.mkdir()
        destination = work / "result"
        generated = render(release, read_archive(catalog, release), work, destination, args)
        rendered.append((destination, generated))
    (old_dir, old), (new_dir, new) = rendered
    recorded = template_receipt.normalized_receipt(receipt)
    replayed = template_receipt.normalized_receipt(old)
    if any(replayed[key] != recorded[key] for key in ("templates", "generation", "contract")):
        raise ValueError("templates.json does not reproduce the recorded release composition")
    old_paths = template_files(old_dir)
    new_paths = template_files(new_dir)
    old_names = by_folded_path(old_paths | {RECEIPT})
    new_names = by_folded_path(new_paths | {RECEIPT})
    if "managedPaths" in receipt:
        selected = receipt["managedPaths"]
        if not isinstance(selected, list) or len(set(selected)) != len(selected):
            raise ValueError("managedPaths must list unique rendered files")
        paths = {relative_path(value).as_posix() for value in selected}
        if paths - (old_paths | new_paths):
            raise ValueError("managedPaths includes paths outside the two rendered releases")
        by_folded_path(paths | {RECEIPT})
    else:
        paths = old_paths | new_paths
    transitions = set()
    for existing, incoming in ((old_paths, new_paths), (new_paths, old_paths)):
        transitions.update(
            parent.as_posix()
            for path in incoming - existing
            for parent in PurePosixPath(path).parents
            if parent.as_posix() in existing and parent.as_posix() not in incoming
        )
    actions, conflicts = [], []
    for path in sorted(transitions):
        if not any(other == path or other.startswith(path + "/") for other in paths):
            continue
        current = checked_path(root, relative_path(path).parts)
        if current.exists() and not (current.is_file() if path in new_paths else current.is_dir()):
            conflicts.append(
                {"path": path, "reason": "Manual migration required: file and directory overlap"}
            )
    for key in sorted({path.casefold() for path in paths} - {RECEIPT}):
        old_path, new_path = old_names.get(key), new_names.get(key)
        rel = new_path or old_path
        if new_path is None and any(
            rel == path or rel.startswith(path + "/") for path in transitions
        ):
            continue
        try:
            item = plan_file(root, old_dir, new_dir, old_path, new_path, scratch)
        except (OSError, ValueError) as error:
            conflicts.append({"path": rel, "reason": str(error)})
            continue
        if item is not None:
            actions.append(item)
    removed_fields = []
    if source != target:
        updated = dict(new)
        obsolete = receipt["generation"].keys() - updated["generation"].keys()
        removed_fields = [f"generation.{key}" for key in sorted(obsolete)]
        if "versions" in updated["generation"]:
            removed_fields.extend(
                f"generation.versions.{key}"
                for key in sorted(
                    receipt["generation"].get("versions", {}).keys()
                    - updated["generation"]["versions"].keys()
                )
            )
        if "managedPaths" in receipt:
            updated["managedPaths"] = sorted(
                new_names[key] for key in {path.casefold() for path in paths} if key in new_names
            )
        current = file_state(root, RECEIPT)
        actions.append(
            {
                "path": RECEIPT,
                "before": current,
                "after": updated_mode(
                    {
                        "data": base64.b64encode(encoded(updated)).decode("ascii"),
                        "executable": current["executable"],
                    },
                    current,
                ),
            }
        )
    conflicts.extend(contract_conflicts(root, new["contract"], actions))
    return {
        "schemaVersion": PLAN_SCHEMA,
        "project": str(root),
        "source": source,
        "target": target,
        "actions": actions,
        "conflicts": conflicts,
        "removed_fields": removed_fields,
    }


@contextmanager
def transaction(root):
    git_dir = Path(os.fsdecode(git(root, "rev-parse", "--absolute-git-dir").rstrip()))
    state = checked_path(git_dir, (STATE,))
    state.mkdir(exist_ok=True)
    lock_path = checked_path(state, ("lock",))
    with lock_path.open("a+b") as lock:
        lock.seek(0, os.SEEK_END)
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield checked_path(state, ("journal.json",))


def parent_directories(actions):
    return {
        parent
        for item in actions
        if item["after"] is not None
        for parent in relative_path(item["path"]).parents
        if parent.parts
    }


def journal_write(journal, record):
    atomic_write(journal, encoded(record), private=True)


def directory_identity(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or template_paths.is_link(info):
        raise ValueError(f"Expected a regular directory: {path}")
    return [info.st_dev, info.st_ino]


def create_parents(root, journal, record, item):
    for parent in sorted(parent_directories([item]), key=lambda path: len(path.parts)):
        path = checked_path(root, parent.parts)
        try:
            path.mkdir()
        except FileExistsError:
            continue
        # If interrupted before this write, recovery leaves the unconfirmed directory in place.
        record["createdDirectories"][parent.as_posix()] = directory_identity(path)
        journal_write(journal, record)


def matches(root, path, expected):
    return file_state(root, path, local_mode=expected is None or "mode" in expected) == expected


def rename_backup(item):
    source, target = relative_path(item["from"]), relative_path(item["path"])
    backup = relative_path(item["renameBackup"])
    if (
        source == target
        or source.as_posix().casefold() != target.as_posix().casefold()
        or source.parent != target.parent
        or backup.parent != target.parent
        or not re.fullmatch(r"\.template-rename-[0-9a-f]{32}", backup.name)
    ):
        raise ValueError("Invalid case-only rename in update journal")
    return backup


def apply_actions(root, journal, actions):
    if journal.exists():
        raise ValueError("An interrupted update requires recover")
    if not actions:
        return
    actions = [
        {
            **item,
            "temporary": str(
                PurePosixPath(item["path"]).with_name(f".template-write-{uuid.uuid4().hex}")
            ),
        }
        for item in actions
    ]
    for item in actions:
        if "from" in item:
            backup = relative_path(item["path"]).with_name(f".template-rename-{uuid.uuid4().hex}")
            item["renameBackup"] = backup.as_posix()
    record = {"state": "pending", "actions": actions, "createdDirectories": {}, "started": 0}
    journal_write(journal, record)
    for index, item in enumerate(actions):
        path = item["path"]
        source = item.get("from", path)
        if not matches(root, source, item["before"]):
            raise ValueError(f"Managed file changed while applying: {source}")
        if "from" in item:
            source_info = checked_path(root, relative_path(source).parts).lstat()
            item["renameIdentity"] = file_identity_info(source_info)
        record["started"] = index + 1
        journal_write(journal, record)
        create_parents(root, journal, record, item)
        if "from" in item:
            if case_siblings(root, path) != {relative_path(source).name}:
                raise ValueError(f"Case-only rename conflicts with local paths: {path}")
            backup = rename_backup(item)
            if not matches(root, backup.as_posix(), None):
                raise ValueError(f"Rename backup path is occupied: {backup}")
            checked_path(root, relative_path(source).parts).rename(root / backup)
        replace_file(
            root,
            item["path"],
            item["after"],
            temporary=journal_temporary(root, item),
            on_create=track_temporary(journal, record, item),
        )
    record["state"] = "complete"
    journal_write(journal, record)
    try:
        retire_rename_backups(root, actions, legacy=False)
        journal.unlink()
    except (OSError, ValueError) as error:
        print(f"Update completed; run recover to clear its journal: {error}", file=sys.stderr)


def track_temporary(journal, record, item):
    def created(identity):
        item["temporaryIdentity"] = identity
        journal_write(journal, record)

    return created


def owns_rename_backup(root, item, backup, *, legacy):
    return (legacy or owns_file(root / backup, item.get("renameIdentity"))) and matches(
        root, backup.as_posix(), item["before"]
    )


def journal_temporary(root, item):
    if "temporary" not in item:
        return None  # A journal from a previous updater.
    temporary = relative_path(item["temporary"])
    if temporary.parent != relative_path(item["path"]).parent or not re.fullmatch(
        r"\.template-write-[0-9a-f]{32}", temporary.name
    ):
        raise ValueError("Invalid temporary path in update journal")
    return checked_path(root, temporary.parent.parts) / temporary.name


def retire_rename_backups(root, actions, *, legacy):
    for item in actions:
        if "from" in item:
            backup = rename_backup(item)
            path = checked_path(root, backup.parts)
            if not matches(root, backup.as_posix(), None):
                if not owns_rename_backup(root, item, backup, legacy=legacy):
                    raise ValueError(f"Unexpected local change in rename backup: {backup}")
                path.unlink()


def check_rollback(root, item, *, legacy):
    path = item["path"]
    if "from" not in item:
        if matches(root, path, item["before"]) or matches(root, path, item["after"]):
            return
    else:
        source = relative_path(item["from"])
        target = relative_path(path)
        siblings = case_siblings(root, path)
        backup = rename_backup(item)
        if (
            siblings == {source.name}
            and matches(root, item["from"], item["before"])
            and (
                matches(root, backup.as_posix(), None)
                or (not legacy and not owns_file(root / backup, item.get("renameIdentity")))
            )
        ):
            return
        if owns_rename_backup(root, item, backup, legacy=legacy) and (
            not siblings or (siblings == {target.name} and matches(root, path, item["after"]))
        ):
            return
    raise ValueError(f"Unexpected local change prevents recovery: {path}")


def rollback_action(root, item, journal, record, *, legacy):
    temporary = journal_temporary(root, item)
    if temporary is not None and owns_file(temporary, item.get("temporaryIdentity")):
        expected = item.get("temporaryExpected") or item["after"]
        if expected is not None and data(expected).startswith(temporary.read_bytes()):
            temporary.unlink(missing_ok=True)
    path = item["path"]
    if "from" in item:
        backup = rename_backup(item)
        if matches(root, backup.as_posix(), None) or (
            not legacy and not owns_file(root / backup, item.get("renameIdentity"))
        ):
            return
        if case_siblings(root, path):
            checked_path(root, relative_path(path).parts).unlink()
        (root / backup).rename(checked_path(root, relative_path(item["from"]).parts))
    elif matches(root, path, item["after"]):
        if not legacy and item["before"] is not None:
            # Never overwrite an unconfirmed file at a previously reserved path.
            item["temporary"] = (
                PurePosixPath(path).with_name(f".template-write-{uuid.uuid4().hex}").as_posix()
            )
            item.pop("temporaryIdentity", None)
            item["temporaryExpected"] = item["before"]
            journal_write(journal, record)
            temporary = journal_temporary(root, item)
        replace_file(
            root,
            path,
            item["before"],
            temporary=None if legacy else temporary,
            on_create=None if legacy else track_temporary(journal, record, item),
        )


def recover(root, journal):
    if not journal.exists():
        return
    record = json.loads(journal.read_bytes())
    if record["state"] == "pending":
        actions = record["actions"]
        started = record.get("started", len(actions))
        legacy = "started" not in record
        if type(started) is not int or not 0 <= started <= len(actions):
            raise ValueError("Invalid action progress in update journal")
        actions = actions[:started]
        # Older journals list prospective directories, without proof of creation.
        directories = {
            relative_path(name): identity
            for name, identity in record.get("createdDirectories", {}).items()
        }
        if not directories.keys() <= parent_directories(actions):
            raise ValueError("Invalid directories in update journal")
        for item in actions:
            check_rollback(root, item, legacy=legacy)
        for item in reversed(actions):
            rollback_action(root, item, journal, record, legacy=legacy)
        for parent in sorted(directories, key=lambda path: (-len(path.parts), path)):
            try:
                path = checked_path(root, parent.parts)
                identity = directories[parent]
                if identity == directory_identity(path) and identity[1]:
                    path.rmdir()
            except FileNotFoundError:
                continue
            except OSError as error:
                if error.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                    raise
    elif record["state"] == "complete":
        retire_rename_backups(root, record.get("actions", ()), legacy="started" not in record)
    else:
        raise ValueError("Unsupported update journal")
    journal.unlink()


def require_ignored(root, *paths, git_options=()):
    """Refuse to write updater output that would appear in the Git worktree."""
    for path in paths:
        try:
            git(root, *git_options, "check-ignore", "--quiet", "--", path)
        except subprocess.CalledProcessError as error:
            if error.returncode != 1:
                raise
            raise ValueError(
                f"Updater output must be ignored by Git: {path}. "
                "Configure ignore rules for .tmp/ and reports/ before updating."
            ) from error


def verify_future_ignores(root, plan, scratch, paths):
    """Test planned .gitignore changes with the repository's original Git settings."""
    rules = {
        path: state
        for path, state in planned_states(plan["actions"]).items()
        if PurePosixPath(path).name == ".gitignore"
    }
    if not rules:
        return
    directory = scratch / "ignore-preview"
    directory.mkdir()
    for relative in {
        (parent / ".gitignore").as_posix()
        for path in paths
        for parent in PurePosixPath(path).parents
    }:
        if relative in rules:
            state = rules[relative]
            content = data(state) if state is not None else None
        else:
            original = checked_path(root, PurePosixPath(relative).parts)
            content = original.read_bytes() if original.is_file() else None
        if content is not None:
            copy = directory / relative
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(content)
    git_dir = os.fsdecode(git(root, "rev-parse", "--absolute-git-dir").rstrip())
    try:
        require_ignored(
            directory, *paths, git_options=("--git-dir", git_dir, "--work-tree", str(directory))
        )
    except ValueError as error:
        plan["conflicts"].append({"path": ".gitignore", "reason": f"Planned ignore rules: {error}"})


def report_path(root, run_id):
    return checked_path(root, ("reports", "template-update", run_id, "report.md"))


def describe_action(item):
    path = item["path"]
    if "from" in item:
        return f"- Rename `{item['from']}` → `{path}`"
    verb = "Add" if item["before"] is None else "Remove" if item["after"] is None else "Update"
    return f"- {verb} `{path}`"


def report(root, run_id, command, message, plan=None):
    path = report_path(root, run_id)
    require_ignored(root, path.relative_to(root).as_posix())
    lines = [f"# Template {command}", "", message, ""]
    if plan:
        lines += [
            f"Target catalog: `{plan['target']}`",
            "",
            "## Files",
            "",
            *(describe_action(item) for item in plan["actions"]),
            "",
            "## Conflicts",
            "",
            *(f"- `{item['path']}` — {item['reason']}" for item in plan["conflicts"]),
        ]
        if plan["removed_fields"]:
            lines += [
                "",
                "## Legacy fields removed from templates.json",
                "",
                *(f"- `{name}`" for name in plan["removed_fields"]),
            ]
    atomic_write(path, ("\n".join(lines) + "\n").encode())
    print(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("plan", "apply", "recover"):
        action = sub.add_parser(command)
        action.add_argument("project", type=Path)
        if command == "plan":
            action.add_argument("--to", required=True)
        if command == "apply":
            action.add_argument("--plan", required=True, type=Path)
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--from-make":
        if len(argv) != 2 or argv[1] not in {"plan", "apply", "recover"}:
            parser.error("Missing update action")
        command = argv[1]
        project = os.environ.get("TEMPLATE_UPDATE_PROJECT")
        if not project:
            parser.error("PROJECT is required")
        argv = [command, project]
        if command != "recover":
            option = "TO" if command == "plan" else "PLAN"
            value = os.environ.get(f"TEMPLATE_UPDATE_{option}")
            if not value:
                parser.error(f"{option} is required")
            argv.extend((f"--{option.lower()}", value))
    args = parser.parse_args(argv)
    root = None
    plan = None
    report_allowed = False
    run_id = uuid.uuid4().hex
    try:
        root = project_root(args.project)
        command = args.command
        if command == "recover":
            report_allowed = True
            with transaction(root) as journal:
                recover(root, journal)
            try:
                report(root, run_id, command, "PASS")
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                print(f"Recovery completed; could not write its report: {error}", file=sys.stderr)
            return 0
        scratch = checked_path(root, (".tmp", "template-update", run_id))
        plan_path = scratch / "plan.json"
        output_paths = (
            scratch.relative_to(root).as_posix() + "/",
            plan_path.relative_to(root).as_posix(),
            report_path(root, run_id).relative_to(root).as_posix(),
        )
        require_ignored(root, *output_paths)
        report_allowed = True
        if command == "plan":
            target = version(args.to)
            scratch.mkdir(parents=True)
            with tempfile.TemporaryDirectory(prefix="", dir=scratch) as render_dir:
                plan = prepare_plan(root, target, Path(render_dir))
                verify_future_ignores(root, plan, Path(render_dir), output_paths)
            atomic_write(plan_path, encoded(plan), private=True)
            print(plan_path)
            report(root, run_id, command, "FAIL" if plan["conflicts"] else "PASS", plan)
            return 2 if plan["conflicts"] else 0
        saved = json.loads(args.plan.read_bytes())
        if not isinstance(saved, dict) or saved.get("schemaVersion") != PLAN_SCHEMA:
            raise ValueError("Unsupported update plan format; run plan again")
        if saved.get("project") != str(root):
            raise ValueError("Plan belongs to a different project; run plan again")
        with transaction(root) as journal:
            if journal.exists():
                raise ValueError("An interrupted update requires recover")
            if git(root, "status", "--porcelain", "--untracked-files=all"):
                raise ValueError("Apply requires a clean Git worktree and index")
            scratch.mkdir(parents=True)
            with tempfile.TemporaryDirectory(prefix="", dir=scratch) as render_dir:
                plan = prepare_plan(root, version(saved["target"]), Path(render_dir))
                verify_future_ignores(root, plan, Path(render_dir), output_paths)
            if plan != saved or plan["conflicts"]:
                raise ValueError("Plan is stale or has conflicts; run plan again")
            if git(root, "status", "--porcelain", "--untracked-files=all"):
                raise ValueError("The Git worktree or index changed while applying")
            apply_actions(root, journal, plan["actions"])
        try:
            report(root, run_id, command, "PASS", plan)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            print(f"Update completed; could not write its report: {error}", file=sys.stderr)
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        if report_allowed:
            try:
                report(root, run_id, args.command, f"FAIL\n\n{error}", plan)
            except (OSError, ValueError, subprocess.CalledProcessError):
                pass
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())

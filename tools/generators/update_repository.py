"""Plan, apply and recover offline catalog updates using templates.json."""

import argparse
import base64
import hashlib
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
    from .manifest import replay_arguments, version
    from .release import CATALOG, git, render, tag_commit
else:
    from manifest import replay_arguments, version
    from release import CATALOG, git, render, tag_commit

RECEIPT = "templates.json"
STATE = "template-updater"
PRIVATE = {".git", ".tmp", "reports", "builds"}


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def project_root(path):
    root = path.resolve(strict=True)
    top = Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel").rstrip())).resolve()
    if root != top or root == CATALOG or root in CATALOG.parents:
        raise ValueError("Specify a consuming Git repository root")
    return root


def relative_path(value):
    path = PurePosixPath(value)
    if (
        not path.parts
        or path.as_posix() != value
        or path.is_absolute()
        or path.parts[0].casefold() in PRIVATE
        or any(
            part.casefold() in {".", "..", ".git"}
            or part.endswith((" ", "."))
            or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
            or re.fullmatch(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part, re.IGNORECASE)
            for part in path.parts
        )
    ):
        raise ValueError(f"Unsafe managed path: {value!r}")
    return path


def checked_path(root, parts):
    current = root
    for index, part in enumerate(parts):
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return current.joinpath(*parts[index + 1 :])
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Link or reparse point: {current}")
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Parent path is occupied: {current}")
    return current


def file_state(root, rel):
    item = checked_path(root, relative_path(rel).parts)
    try:
        info = item.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Expected an independent regular file: {rel}")
    return {
        "data": base64.b64encode(item.read_bytes()).decode("ascii"),
        "executable": os.name != "nt" and bool(info.st_mode & stat.S_IXUSR),
    }


def data(state):
    return base64.b64decode(state["data"], validate=True)


def atomic_write(path, content, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".template-write-", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name != "nt":
            temp.chmod(0o755 if executable else 0o644)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def replace_file(root, rel, state):
    path = checked_path(root, relative_path(rel).parts)
    if state is None:
        path.unlink(missing_ok=True)
    else:
        atomic_write(path, data(state), state["executable"])


def read_receipt(root):
    state = file_state(root, RECEIPT)
    if state is None:
        raise ValueError(
            "templates.json is missing; connect the project to a catalog release first"
        )
    receipt = json.loads(data(state))
    if (
        receipt["schemaVersion"] != 1
        or receipt.get("source") != "release"
        or "contract" not in receipt
    ):
        raise ValueError("A release-based templates.json is required")
    versions = {version(entry["version"]) for entry in receipt["templates"]}
    if len(versions) != 1:
        raise ValueError("templates.json must name one catalog release")
    return receipt, versions.pop()


def template_files(root):
    files = set()
    for path in root.rglob("*"):
        if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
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
        ["git", "merge-file", "-p", *map(str, paths)], capture_output=True, check=False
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


def contract_conflicts(root, contract, actions):
    """Check the target requirements against the worktree after planned writes."""
    changed = {item["path"]: item["after"] for item in actions}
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


def prepare_plan(root, target, scratch, catalog=CATALOG):
    receipt, source = read_receipt(root)
    rendered = []
    commits = []
    args = replay_arguments(receipt["generation"])
    for label, release in (("base", source), ("target", target)):
        work = scratch / label
        work.mkdir()
        destination = work / "result"
        commit = tag_commit(catalog, release)
        generated = render(catalog, release, commit, work, destination, args)
        rendered.append((destination, generated))
        commits.append(commit)
    (old_dir, old), (new_dir, new) = rendered
    if any(old[key] != receipt[key] for key in ("templates", "generation", "contract")):
        raise ValueError("templates.json does not reproduce the recorded release composition")
    old_paths = template_files(old_dir)
    new_paths = template_files(new_dir)
    if "managedPaths" in receipt:
        selected = receipt["managedPaths"]
        if not isinstance(selected, list) or len(set(selected)) != len(selected):
            raise ValueError("managedPaths must list unique rendered files")
        paths = {relative_path(value).as_posix() for value in selected}
        if paths - (old_paths | new_paths):
            raise ValueError("managedPaths includes paths outside the two rendered releases")
    else:
        paths = old_paths | new_paths
    if len({item.casefold() for item in paths | {RECEIPT}}) != len(paths | {RECEIPT}):
        raise ValueError("Managed files collide ignoring case")
    actions, conflicts = [], []
    for rel in sorted(paths - {RECEIPT}):
        try:
            before = file_state(old_dir, rel)
            after = file_state(new_dir, rel)
            if before == after:
                continue
            current = file_state(root, rel)
        except (OSError, ValueError) as error:
            conflicts.append({"path": rel, "reason": str(error)})
            continue
        if current == after:
            continue
        if current != before:
            after = merge_text(before, current, after, scratch)
            if after is None:
                conflicts.append(
                    {"path": rel, "reason": "Both the project and the release changed the file"}
                )
                continue
        actions.append({"path": rel, "before": current, "after": after})
    if source != target:
        updated = {**receipt, **new}
        if "managedPaths" in receipt:
            updated["managedPaths"] = sorted(paths & new_paths)
        actions.append(
            {
                "path": RECEIPT,
                "before": file_state(root, RECEIPT),
                "after": {
                    "data": base64.b64encode(encoded(updated)).decode("ascii"),
                    "executable": False,
                },
            }
        )
    conflicts.extend(contract_conflicts(root, new["contract"], actions))
    head = git(root, "rev-parse", "HEAD").decode().strip()
    identity = hashlib.sha256(encoded([str(root), head, commits, actions, conflicts])).hexdigest()
    return {"target": target, "identity": identity, "actions": actions, "conflicts": conflicts}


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


def apply_actions(root, journal, actions):
    if journal.exists():
        raise ValueError("An interrupted update requires recover")
    if not actions:
        return
    atomic_write(journal, encoded({"state": "pending", "actions": actions}))
    for item in actions:
        if file_state(root, item["path"]) != item["before"]:
            raise ValueError(f"Managed file changed while applying: {item['path']}")
        replace_file(root, item["path"], item["after"])
    atomic_write(journal, encoded({"state": "complete"}))
    journal.unlink()


def recover(root, journal):
    if not journal.exists():
        return
    record = json.loads(journal.read_bytes())
    if record["state"] == "pending":
        for item in record["actions"]:
            if file_state(root, item["path"]) not in (item["before"], item["after"]):
                raise ValueError(f"Unexpected local change prevents recovery: {item['path']}")
        for item in reversed(record["actions"]):
            if file_state(root, item["path"]) == item["after"]:
                replace_file(root, item["path"], item["before"])
    elif record["state"] != "complete":
        raise ValueError("Unsupported update journal")
    journal.unlink()


def require_ignored(root, *paths):
    """Refuse to write updater output that would appear in the Git worktree."""
    for path in paths:
        try:
            git(root, "check-ignore", "--quiet", "--", path)
        except subprocess.CalledProcessError as error:
            if error.returncode != 1:
                raise
            raise ValueError(
                f"Updater output must be ignored by Git: {path}. "
                "Configure ignore rules for .tmp/ and reports/ before updating."
            ) from error


def report_path(root, run_id):
    return checked_path(root, ("reports", "template-update", run_id, "report.md"))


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
            *(f"- `{item['path']}`" for item in plan["actions"]),
            "",
            "## Conflicts",
            "",
            *(f"- `{item['path']}` — {item['reason']}" for item in plan["conflicts"]),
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
        require_ignored(
            root,
            scratch.relative_to(root).as_posix() + "/",
            plan_path.relative_to(root).as_posix(),
            report_path(root, run_id).relative_to(root).as_posix(),
        )
        report_allowed = True
        if command == "plan":
            target = version(args.to)
            scratch.mkdir(parents=True)
            with tempfile.TemporaryDirectory(prefix="", dir=scratch) as render_dir:
                plan = prepare_plan(root, target, Path(render_dir))
            atomic_write(
                plan_path, encoded({"target": plan["target"], "identity": plan["identity"]})
            )
            print(plan_path)
            report(root, run_id, command, "FAIL" if plan["conflicts"] else "PASS", plan)
            return 2 if plan["conflicts"] else 0
        saved = json.loads(args.plan.read_bytes())
        with transaction(root) as journal:
            if journal.exists():
                raise ValueError("An interrupted update requires recover")
            if git(root, "status", "--porcelain", "--untracked-files=all"):
                raise ValueError("Apply requires a clean Git worktree and index")
            scratch.mkdir(parents=True)
            with tempfile.TemporaryDirectory(prefix="", dir=scratch) as render_dir:
                plan = prepare_plan(root, version(saved["target"]), Path(render_dir))
            if plan["identity"] != saved["identity"] or plan["conflicts"]:
                raise ValueError("Plan is stale or has conflicts; run plan again")
            if git(root, "status", "--porcelain", "--untracked-files=all"):
                raise ValueError("The Git worktree or index changed while applying")
            apply_actions(root, journal, plan["actions"])
        report(root, run_id, command, "PASS", plan)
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

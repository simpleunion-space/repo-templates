"""Install a complete, replaceable set of generated catalog examples."""

import json
import os
import shutil
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from tools.checks.check_progress import save_json
from tools.checks.ci_checks import checks_environment
from tools.generators.profile_sets import generation_command, selections
from tools.scripts.build_output import move_output, present
from tools.scripts.layout import command_lock, latest, migrate, workspace
from tools.scripts.run_compose import run_command
from tools.scripts.template_paths import checked_path, filesystem_path


def directory_id(path):
    if not present(path, stat.S_ISDIR):
        return None
    info = path.lstat()
    if not info.st_ino:
        raise ValueError(f"Cannot identify project directory: {path}")
    return [info.st_dev, info.st_ino]


def invalidate_links(root):
    report = checked_path(root, ("reports", "full.md"))
    if not report.is_file():
        return
    summary = report.read_text(encoding="utf-8")
    note = "Проекты пересозданы после проверки"
    if note not in summary:
        table = summary.partition("## Журналы")[0].replace(
            "Projects and logs: `builds/projects/`", ""
        )
        latest(root, "full", table.rstrip() + f"\n\n**{note}**\n")


def move_projects(source, target):
    """После повторов Windows оставляем путь для диагностики и прежний набор проектов."""
    try:
        move_output(source, target)
    except OSError as error:
        if getattr(error, "winerror", None) not in {5, 32, 33}:
            raise
        raise ValueError(
            f"Cannot move project set {source} to {target}: {error}. "
            "Check write access and open files in these directories "
            "(Unity Editor, terminal working directories, Docker bind mounts). "
            "Release the lock and retry."
        ) from error


def discard_stage(area, expected):
    """После прерывания убираем только опознанный резерв очередной генерации."""
    stage = checked_path(area, ("generation", "next", "projects"))
    for parent, child in ((stage.parent.parent, stage.parent), (stage.parent, stage)):
        if present(parent, stat.S_ISDIR) and any(entry != child for entry in parent.iterdir()):
            raise ValueError(f"Unexpected files in project staging directory: {parent}")
    current = directory_id(stage)
    if current is not None:
        if current != expected:
            raise ValueError(f"Unexpected project staging directory: {stage}")
        shutil.rmtree(filesystem_path(stage))
    for folder in (stage.parent, stage.parent.parent):
        if present(folder, stat.S_ISDIR):
            folder.rmdir()


def recover_projects(root):
    """Переносим весь набор без перехода по ссылкам внутри Docker/pytest."""
    area = workspace(root)
    journal = checked_path(area, ("generation.json",))
    if not present(journal, stat.S_ISREG):
        return
    record = json.loads(journal.read_text(encoding="utf-8"))
    old, new = record["old"], record["new"]
    for entry in (new,) if old is None else (new, old):
        if not (
            isinstance(entry, list)
            and len(entry) == 2
            and all(type(value) is int for value in entry)
            and entry[1] > 0
        ):
            raise ValueError(f"Invalid project directory identity in {journal}")
    if new == old:
        raise ValueError(f"Duplicated project directory identity in {journal}")
    projects = checked_path(root, ("builds", "projects"))
    backup = checked_path(area, ("previous-projects",))
    current = directory_id(projects)
    saved = directory_id(backup)
    if saved is not None and saved != old:
        raise ValueError("Unexpected project backup; keep both sets for inspection")
    if current == new:
        invalidate_links(root)
        if saved:
            shutil.rmtree(filesystem_path(backup))
    elif current is None and saved:
        move_projects(backup, projects)
    elif current != old or saved:
        raise ValueError("Project set changed during installation; retain the backup")
    discard_stage(area, new)
    journal.unlink()


@contextmanager
def project_session(root):
    migrate(root)
    with command_lock(root, "projects"):
        recover_projects(root)
        yield


@contextmanager
def stage_projects(root, destination):
    area = workspace(root)
    backup = checked_path(area, ("previous-projects",))
    if os.path.lexists(backup):
        raise ValueError(f"Unexpected project backup: {backup}")
    stage = checked_path(area, ("generation", "next", "projects"))
    if os.path.lexists(stage.parent.parent):
        raise ValueError(
            f"Unfinished staging data, inspect {stage.parent.parent} before generating"
        )
    journal = checked_path(area, ("generation.json",))
    stage.mkdir(parents=True)
    identity = directory_id(stage)
    try:
        yield stage
        if directory_id(stage) != identity:
            raise ValueError(f"Staged project directory changed: {stage}")
        receipt = {"old": directory_id(destination), "new": identity}
        save_json(journal, receipt)
        try:
            if receipt["old"]:
                move_projects(destination, backup)
            move_projects(stage, destination)
        finally:
            recover_projects(root)
    finally:
        if not os.path.lexists(journal) and os.path.lexists(stage.parent.parent):
            discard_stage(area, identity)


def replace_projects(root, environment, cases, *, runner=None):
    """Подменяем прежние проекты только после успешной генерации всех компонентов."""
    settings = checks_environment(environment)
    destination = checked_path(root, ("builds", "projects"))
    checked_path(root, ("reports", "full.md"))
    with stage_projects(root, destination) as work:
        for name, selection in cases.items():
            try:
                (runner or run_command)(
                    generation_command(name, selection, work / name),
                    cwd=root,
                    env={**settings, "COMPOSE_PROJECT_NAME": f"profile-matrix-projects-{name}"},
                    check=True,
                )
                if not (work / name).is_dir():
                    raise ValueError(f"Missing generated directory {name}")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                raise ValueError(f"Generation failed for {name} in {work}: {error}") from error
    print(f"Generated {len(cases)} projects in {destination}", flush=True)
    return destination


def generate_all(root, environment):
    with project_session(root):
        return replace_projects(root, environment, selections())


if __name__ == "__main__":
    try:
        generate_all(Path.cwd(), os.environ)
    except (OSError, ValueError) as error:
        sys.exit(str(error))

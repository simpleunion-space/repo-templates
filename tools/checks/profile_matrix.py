"""Run the catalog tests and all generated profiles from the local host."""

import os
import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree

from tools.checks.check_progress import (
    collect_reports,
    evidence_directory,
    evidence_root,
    require_coverage,
    require_task,
)
from tools.checks.ci_checks import checks_environment, cleanup_profile, task_report, task_reports
from tools.generators.generate_all import project_session, replace_projects
from tools.generators.profile_sets import selections
from tools.release.release_config import unity_env_file
from tools.scripts.layout import latest
from tools.scripts.run_compose import run_command
from tools.scripts.template_paths import checked_path

TASKS = ("verify", "build", "tests")
STAGES = ("generate", *TASKS, "cleanup")
UNITY_PROFILES = {"net-unity", "net-all"}
# В пустых основах нет компонентов, у дорожной карты есть только тесты.
EMPTY_FOUNDATIONS = {"base", "iac-base", "ansible", "salt"}
BUILD_WITHOUT_COMPOSE = EMPTY_FOUNDATIONS | {"roadmap"}
BUILD_AND_TEST_WITHOUT_COMPONENTS = {"net", "python"}
FRESH_IMAGE_TASKS = {
    "base": "verify",
    "net": "tests",
    "python": "verify",
    "mkdocs-site": "verify",
    "roadmap": "verify",
    "ansible": "verify",
    "salt": "verify",
}
PROFILE_OVERRIDES = (
    "VERIFY_EXTRA_COMPOSE_FILE",
    "VERIFY_BUILD",
    "BUILD_COMPOSE_FILE",
    "TESTS_COMPOSE_FILE",
    "LOCAL_VM",
    "TEMPLATE_EVIDENCE_DIR",
    "TEMPLATE_EVIDENCE",
    "FULL",
    "CATALOG_VERSION",
    "COMPONENTS",
    "WITH_PROFILES",
    "APIAPP_NAME",
    "WORKERAPP_NAME",
)


def logged_call(command, cwd, env, log):
    log = checked_path(log.parent, (log.name,))
    with log.open("wb") as stream:
        return run_command(
            command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT, check=False
        ).returncode


def expected_outcome(name, task):
    if task == "build" and name in BUILD_WITHOUT_COMPOSE:
        return "SKIP", 2
    if task in TASKS[1:] and name in BUILD_AND_TEST_WITHOUT_COMPONENTS:
        return "SKIP", 0
    if task == "tests" and name in EMPTY_FOUNDATIONS:
        return "SKIP", 0
    return "PASS", 0


def task_status(project, task, code, name, previous=()):
    actual = task_report(project, task, code, previous)
    if actual != expected_outcome(name, task):
        raise ValueError(f"{name} {task}: expected {expected_outcome(name, task)}, got {actual}.")
    return actual[0]


def save_task_reports(root, work, name, project, task, previous):
    """Keep the per-task reports alongside the durable matrix summary."""
    for report in task_reports(project, task) - previous:
        target = checked_path(
            evidence_root(root),
            (
                "reports",
                "profile-matrix",
                work.name,
                "profiles",
                name,
                *report.relative_to(project / "reports").parts,
            ),
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(report, target)
        if name in UNITY_PROFILES and task == "tests":
            # В комплект передаются только счётчики, исходный XML остаётся в проекте.
            for xml in (project / ".tmp" / "unity" / report.parent.name).glob("*/results.xml"):
                if not re.fullmatch(r"[a-zA-Z0-9._-]+", xml.parent.name):
                    raise ValueError("Invalid Unity evidence project")
                run = ElementTree.parse(xml).getroot()
                total, passed, failed = (
                    int(run.get(key, "-1")) for key in ("total", "passed", "failed")
                )
                if run.get("result") != "Passed" or not total == passed > 0 or failed != 0:
                    raise ValueError(f"Incomplete Unity report for {name}")
                with target.open("a", encoding="utf-8") as file:
                    file.write(f"\nUnity NUnit: {passed}/{total} passed; {failed} failed.\n")


def profile(root, work, name, selection, env, unity_file):
    project = checked_path(root, ("builds", "projects", name))
    settings = {key: value for key, value in env.items() if key not in PROFILE_OVERRIDES}
    fresh = settings.pop("TEMPLATE_RELEASE_FRESH", "") == "1"
    settings["COMPOSE_PROJECT_NAME"] = f"profile-matrix-projects-{name}"
    command = ["make", "-f", "make/Makefile"]
    logs = checked_path(project, ("reports", "logs"))
    logs.mkdir(parents=True, exist_ok=True)
    results = dict.fromkeys(STAGES, "SKIP")
    results["generate"] = "PASS"
    try:
        for task in TASKS:
            task_env = settings
            if fresh and FRESH_IMAGE_TASKS.get(name) == task:
                task_env = {**task_env, "TEMPLATE_FRESH_BUILD": "1"}
            if name in UNITY_PROFILES and task in {"build", "tests"}:
                task_env = {**task_env, "UNITY_ENV_FILE": str(unity_file)}
            try:
                previous = task_reports(project, task)
                code = logged_call(
                    [*command, task], project, task_env, logs / f"{project.name}-{task}.log"
                )
                if env.get("TEMPLATE_EVIDENCE") == "1":
                    save_task_reports(root, work, name, project, task, previous)
                results[task] = task_status(project, task, code, name, previous)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                results[task] = "FAIL"
                reason = (
                    "Timed out." if isinstance(error, subprocess.TimeoutExpired) else str(error)
                )
                print(f"{name} {task}: {reason}", file=sys.stderr)
    finally:
        try:
            cleanup_profile(root, project, name, settings)
            results["cleanup"] = "PASS"
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            results["cleanup"] = "FAIL"
            print(f"{name} cleanup: {error}", file=sys.stderr)
    return results


def require_unity_results(name, content):
    entries = re.findall(r"(?m)^Unity NUnit: ([1-9][0-9]*)/\1 passed; 0 failed\.$", content)
    if len(entries) != 1:
        raise ValueError(f"Missing Unity results for {name}")


def validate_matrix(summary, reports):
    """Require one complete table and matching evidence for every selected project."""

    cases = selections()
    table = [line for line in summary.splitlines() if line.startswith("| `")]
    expected_rows = set()
    for name in cases:
        cells = ["PASS", *(expected_outcome(name, task)[0] for task in TASKS), "PASS"]
        expected_rows.add("| `" + name + "` | " + " | ".join(cells) + " |")
    if (
        len(table) != len(cases)
        or set(table) != expected_rows
        or any(
            f"{label}: **PASS**" not in summary.splitlines()
            for label in ("Unity configuration", "Catalog tests")
        )
    ):
        raise ValueError("Incomplete matrix or unexpected skipped project stage")
    catalog = []
    profiles = {case: set() for case in cases}
    runs = set()
    cleaned = []
    for parts, content in reports:
        if parts[1] == "catalog-coverage":
            require_coverage(content)
            catalog.append("coverage")
        elif parts[1] == "tests":
            require_task("tests", content)
            catalog.append("tests")
        elif parts[1] == "ci" and content.startswith("# clean up "):
            cleaned.append(content.splitlines()[0].removeprefix("# clean up "))
        elif parts[1] == "profile-matrix" and len(parts) == 8 and parts[3] == "profiles":
            name, task = parts[4:6]
            if name not in cases or task not in TASKS or task in profiles[name]:
                raise ValueError(f"Unexpected matrix evidence: {name} {task}")
            require_task(task, content, expected_outcome(name, task))
            if name in UNITY_PROFILES and task == "tests":
                require_unity_results(name, content)
            profiles[name].add(task)
            runs.add(parts[2])
        elif not (
            parts[1] == "profile-matrix"
            and len(parts) == 4
            or (parts[1] == "ci" and content.startswith("# Full profile matrix\n"))
        ):
            raise ValueError("Unexpected report in the profile matrix")
    if (
        sorted(catalog) != ["coverage", "tests"]
        or sorted(cleaned) != sorted(cases)
        or len(runs) != 1
        or any(tasks != set(TASKS) for tasks in profiles.values())
    ):
        raise ValueError("Missing tests, coverage, profile tasks or cleanup in the matrix")


def matrix_status(preflight, catalog, results):
    if preflight != "PASS" or catalog != "PASS":
        return "FAIL"
    for name, stages in results.items():
        if any(stages.get(stage) != "PASS" for stage in ("generate", "cleanup")):
            return "FAIL"
        if any(stages.get(task) != expected_outcome(name, task)[0] for task in TASKS):
            return "FAIL"
    return "PASS"


def write_report(root, report, logs, preflight, catalog, results):
    status = matrix_status(preflight, catalog, results)
    code = int(status == "FAIL")
    rows = [
        "# Profile matrix",
        "",
        f"Status: **{status}**",
        "",
        f"Exit code: {code}",
        "",
        f"Unity configuration: **{preflight}**",
        f"Catalog tests: **{catalog}**",
        "Projects and logs: `builds/projects/`",
        "",
        "| Profile | Generate | Verify | Build | Tests | Cleanup |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for name, stages in results.items():
        cells = [f"`{name}`", *(stages.get(stage, "SKIP") for stage in STAGES)]
        rows.append(f"| {' | '.join(cells)} |")
    summary = "\n".join(rows) + "\n"
    if report:
        report.write_text(summary, encoding="utf-8")
    links = ["", "## Журналы", ""]
    if preflight == "PASS":
        links.append(
            "SKIP — этап неприменим для профиля. После сбоя SKIP означает, что этап не запускался."
        )
        links.append("")
    for name in results:
        if results[name].get("generate") == "FAIL":
            generation = logs / f"{name}-generate.log"
            if generation.is_file():
                links.append(f"- [{name}](../{generation.relative_to(root).as_posix()})")
            continue
        if results[name].get("generate") != "PASS":
            continue
        project_logs = root / "builds/projects" / name / "reports/logs"

        def entry(task, logs=project_logs, name=name):
            path = logs / f"{name}-{task}.log"
            return f"[{task}](../{path.relative_to(root).as_posix()})" if path.is_file() else task

        if results[name]:
            links.append(f"- {name} " + " · ".join(entry(task) for task in TASKS))
    if (logs / "catalog-tests.log").is_file() and preflight == "PASS" and catalog != "SKIP":
        links.append("- [Тесты каталога](logs/catalog-tests.log)")
    latest(root, "full", summary + "\n".join(links) + "\n")
    return code


def run(root, environment):
    with project_session(root):
        try:
            with collect_reports(root, evidence_directory(root, environment)):
                return run_locked(root, environment)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as error:
            report = checked_path(root, ("reports", "full.md"))
            if not report.is_file() or "Status: **FAIL**" not in report.read_text(encoding="utf-8"):
                latest(
                    root,
                    "full",
                    f"# Profile matrix\n\nStatus: **FAIL**\n\nExit code: 1\n\n{type(error).__name__}\n",
                )
            raise


def run_locked(root, environment):
    run_id = uuid4().hex[:12]
    detailed = environment.get("TEMPLATE_EVIDENCE") == "1"
    logs = checked_path(root, ("reports", "logs"))
    logs.mkdir(parents=True, exist_ok=True)
    evidence = None
    if detailed:
        evidence = checked_path(evidence_root(root), ("reports", "profile-matrix", run_id))
        evidence.mkdir(parents=True)
    cases = selections()
    results = {name: {} for name in cases}

    preflight, catalog = "FAIL", "SKIP"
    try:
        credentials = runpy.run_path(
            str(root / "src/net-unity-tmpl/overlay/tools/scripts/unity_credentials.py")
        )
        file = unity_env_file(root, environment)
        credentials["require_credentials"](
            credentials["read_credentials"](file), source=f"the Unity credentials file {file}"
        )
        preflight = "PASS"
        env = checks_environment(credentials["without_credentials"](environment))
        if environment.get("TEMPLATE_RELEASE_FRESH") == "1":
            env["TEMPLATE_RELEASE_FRESH"] = "1"
        # Для тестов каталога передаётся только заданное имя проекта Compose.
        if project_name := environment.get("COMPOSE_PROJECT_NAME"):
            env["COMPOSE_PROJECT_NAME"] = project_name
        task_env = {**env, "TEMPLATE_EVIDENCE": "1" if detailed else "0"}
        if detailed:
            task_env["TEMPLATE_EVIDENCE_DIR"] = environment["TEMPLATE_EVIDENCE_DIR"]

        def generate(command, *, cwd, env, check):
            profile_name = Path(command[-1].split("=", 1)[1]).name
            log = logs / f"{profile_name}-generate.log"
            code = logged_call(
                command,
                cwd,
                {**env, "COMPOSE_PROJECT_NAME": f"profile-matrix-projects-{profile_name}"},
                log,
            )
            if code:
                raise subprocess.CalledProcessError(code, command)

        try:
            replace_projects(root, env, cases, runner=generate)
        except ValueError as exc:
            generation_failed = str(exc)
            for name in cases:
                if f"Generation failed for {name} in " in generation_failed:
                    results[name]["generate"] = "FAIL"
            raise

        try:
            summary = checked_path(root, ("reports", "tests.md"))
            previous = task_reports(root, "tests") if detailed else None
            prior = summary.stat() if not detailed and summary.is_file() else None
            result = logged_call(
                [sys.executable, "tools/scripts/run_compose.py", "tests"],
                root,
                task_env,
                logs / "catalog-tests.log",
            )
            if detailed:
                catalog = (
                    "PASS"
                    if task_report(root, "tests", result, previous) == ("PASS", 0)
                    else "FAIL"
                )
            else:
                catalog = (
                    "PASS"
                    if result == 0
                    and (
                        prior is None
                        or not os.path.samestat(prior, summary.stat())
                        or prior.st_mtime_ns != summary.stat().st_mtime_ns
                    )
                    and summary.read_text(encoding="utf-8").startswith(
                        "# tests\n\nStatus: **PASS**\n\nExit code: 0\n"
                    )
                    else "FAIL"
                )
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            catalog = "FAIL"
            print(f"Catalog tests did not complete: {type(error).__name__}", file=sys.stderr)
        print(f"Catalog tests: {catalog}", flush=True)
        if catalog != "PASS" and detailed:
            return 1
        for name, selection in cases.items():
            results[name] = profile(root, evidence, name, selection, task_env, file)
            stages = ", ".join(f"{stage} {status}" for stage, status in results[name].items())
            print(f"{name} {stages}", flush=True)
            write_report(root, None, logs, preflight, catalog, results)
    finally:
        report = evidence / "report.md" if evidence else None
        code = write_report(root, report, logs, preflight, catalog, results)
    return code


if __name__ == "__main__":
    try:
        raise SystemExit(run(Path.cwd(), os.environ))
    except (OSError, ValueError, TypeError) as error:
        sys.exit(str(error))

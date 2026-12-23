"""Run the catalog tests and all generated profiles from the local host."""

import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from tools.build_catalog import PROFILES
from tools.scripts.ci_checks import checks_environment, cleanup_profile, task_report, task_reports
from tools.scripts.release_config import unity_env_file
from tools.scripts.run_compose import run_command
from tools.scripts.template_paths import checked_path

TASKS = ("verify", "build", "tests")
STAGES = ("generate", *TASKS, "cleanup")
UNITY_PROFILES = {"net-unity", "net-all"}
# Empty foundations have no components. A roadmap has tests but no build.
EMPTY_FOUNDATIONS = {"base", "iac-base", "ansible", "salt"}
BUILD_WITHOUT_COMPOSE = EMPTY_FOUNDATIONS | {"roadmap"}
BUILD_AND_TEST_WITHOUT_COMPONENTS = {"net", "python"}
PROFILE_OVERRIDES = (
    "VERIFY_EXTRA_COMPOSE_FILE",
    "VERIFY_BUILD",
    "BUILD_COMPOSE_FILE",
    "TESTS_COMPOSE_FILE",
    "LOCAL_VM",
    "FULL",
    "CATALOG_VERSION",
    "COMPONENTS",
    "WITH_PROFILES",
    "APIAPP_NAME",
    "WORKERAPP_NAME",
)


def selections():
    cases = {profile: [f"PROFILE={profile}"] for profile in PROFILES}
    for branch in ("net", "python"):
        first, *rest = (profile for profile in PROFILES if profile.startswith(f"{branch}-"))
        cases[f"{branch}-all"] = [f"PROFILE={first}", f"WITH_PROFILES={','.join(rest)}"]
    return cases


def logged_call(command, cwd, env, log):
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
            root,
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


def profile(root, work, name, selection, env, unity_file):
    project = work / name
    settings = {key: value for key, value in env.items() if key not in PROFILE_OVERRIDES}
    settings["COMPOSE_PROJECT_NAME"] = f"profile-matrix-{work.name}-{name}"
    command = ["make", "-f", "make/Makefile"]
    logs = work / "logs"
    results = dict.fromkeys(STAGES, "SKIP")
    try:
        generated = logged_call(
            [
                *command,
                "generate",
                *selection,
                f"NAME=Matrix{name.replace('-', '')}",
                f"DESTINATION={project}",
            ],
            root,
            settings,
            logs / f"{name}-generate.log",
        )
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        results["generate"] = "FAIL"
        print(f"{name} generation did not complete: {type(error).__name__}", file=sys.stderr)
        return results
    results["generate"] = "FAIL" if generated else "PASS"
    if generated:
        return results

    try:
        for task in TASKS:
            task_env = settings
            if name in UNITY_PROFILES and task in {"build", "tests"}:
                task_env = {**settings, "UNITY_ENV_FILE": str(unity_file)}
            try:
                previous = task_reports(project, task)
                code = logged_call([*command, task], project, task_env, logs / f"{name}-{task}.log")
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


def matrix_status(preflight, catalog, results):
    if preflight != "PASS" or catalog != "PASS":
        return "FAIL"
    for name, stages in results.items():
        if any(stages.get(stage) != "PASS" for stage in ("generate", "cleanup")):
            return "FAIL"
        if any(stages.get(task) != expected_outcome(name, task)[0] for task in TASKS):
            return "FAIL"
    return "PASS"


def write_report(report, work, preflight, catalog, results):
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
        f"Projects and logs: `{work}`",
        "",
        "| Profile | Generate | Verify | Build | Tests | Cleanup |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for name, stages in results.items():
        cells = [f"`{name}`", *(stages.get(stage, "SKIP") for stage in STAGES)]
        rows.append(f"| {' | '.join(cells)} |")
    report.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"Profile matrix report: {report}")
    return code


def run(root, environment):
    run_id = uuid4().hex[:12]
    evidence = checked_path(root, ("reports", "profile-matrix", run_id))
    evidence.mkdir(parents=True)
    work = checked_path(root, (".tmp", "profile-matrix", run_id))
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
        # Permit a caller-supplied project name only when running the catalog tests.
        if project_name := environment.get("COMPOSE_PROJECT_NAME"):
            env["COMPOSE_PROJECT_NAME"] = project_name
        logs = work / "logs"
        logs.mkdir(parents=True)
        try:
            previous = task_reports(root, "tests")
            code = logged_call(
                [sys.executable, "tools/scripts/run_compose.py", "tests"],
                root,
                env,
                logs / "catalog-tests.log",
            )
            catalog = (
                "PASS" if task_report(root, "tests", code, previous) == ("PASS", 0) else "FAIL"
            )
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            catalog = "FAIL"
            print(f"Catalog tests did not complete: {type(error).__name__}", file=sys.stderr)
        print(f"Catalog tests: {catalog}", flush=True)
        for name, selection in cases.items():
            results[name] = profile(root, work, name, selection, env, file)
            stages = ", ".join(f"{stage} {status}" for stage, status in results[name].items())
            print(f"{name} {stages}", flush=True)
    finally:
        code = write_report(evidence / "report.md", work, preflight, catalog, results)
    return code


if __name__ == "__main__":
    try:
        raise SystemExit(run(Path.cwd(), os.environ))
    except (OSError, ValueError) as error:
        sys.exit(str(error))

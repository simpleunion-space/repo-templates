"""Run the catalog tests and all generated profiles from the local host."""

import os
import runpy
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from tools.build_catalog import PROFILES
from tools.scripts.ci_checks import cleanup_profile
from tools.scripts.release_config import unity_env_file, without_publication_credentials
from tools.scripts.template_paths import checked_path

TASKS = ("verify", "build", "tests")
STAGES = ("generate", *TASKS, "cleanup")
UNITY_PROFILES = {"net-unity", "net-all"}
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
        return subprocess.run(
            command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT, check=False
        ).returncode


def task_status(project, task, code):
    if code in {0, 2}:
        (report,) = (project / "reports" / task).glob("*/report.md")
        if "Status: **SKIP**" in report.read_text(encoding="utf-8").splitlines():
            return "SKIP"
    return "FAIL" if code else "PASS"


def profile(root, work, name, selection, env, unity_file):
    project = work / name
    settings = {key: value for key, value in env.items() if key not in PROFILE_OVERRIDES}
    settings["COMPOSE_PROJECT_NAME"] = f"profile-matrix-{work.name}-{name}"
    command = ["make", "-f", "make/Makefile"]
    logs = work / "logs"
    results = dict.fromkeys(STAGES, "SKIP")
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
    results["generate"] = "FAIL" if generated else "PASS"
    if generated:
        return results

    try:
        for task in TASKS:
            task_env = settings
            if name in UNITY_PROFILES and task in {"build", "tests"}:
                task_env = {**settings, "UNITY_ENV_FILE": str(unity_file)}
            try:
                code = logged_call([*command, task], project, task_env, logs / f"{name}-{task}.log")
                results[task] = task_status(project, task, code)
                if task_env is not settings and results[task] == "SKIP":
                    results[task] = "FAIL"
            except (OSError, ValueError) as error:
                results[task] = "FAIL"
                print(f"{name} {task}: {error}", file=sys.stderr)
    finally:
        try:
            cleanup_profile(root, project, name, settings)
            results["cleanup"] = "PASS"
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            results["cleanup"] = "FAIL"
            print(f"{name} cleanup: {error}", file=sys.stderr)
    return results


def write_report(report, work, preflight, catalog, results):
    rows = [
        "# Profile matrix",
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
        env = {
            **without_publication_credentials(credentials["without_credentials"](environment)),
            "COMPOSE_DISABLE_ENV_FILE": "1",
            "PYTHON": sys.executable,
        }
        env.pop("COMPOSE_ENV_FILES", None)
        logs = work / "logs"
        logs.mkdir(parents=True)
        code = logged_call(
            [sys.executable, "tools/scripts/run_compose.py", "tests"],
            root,
            env,
            logs / "catalog-tests.log",
        )
        catalog = "FAIL" if code else "PASS"
        print(f"Catalog tests: {catalog}", flush=True)
        for name, selection in cases.items():
            results[name] = profile(root, work, name, selection, env, file)
            stages = ", ".join(f"{stage} {status}" for stage, status in results[name].items())
            print(f"{name} {stages}", flush=True)
    finally:
        write_report(evidence / "report.md", work, preflight, catalog, results)
    return int(catalog == "FAIL" or any("FAIL" in stages.values() for stages in results.values()))


if __name__ == "__main__":
    try:
        raise SystemExit(run(Path.cwd(), os.environ))
    except (OSError, ValueError) as error:
        sys.exit(str(error))

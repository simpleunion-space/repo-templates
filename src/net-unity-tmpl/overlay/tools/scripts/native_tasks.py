"""Build and test licensed Unity projects using the official Unity CLI."""

import json
import re
import stat
import subprocess
from importlib import import_module
from pathlib import Path
from uuid import uuid4
from xml.sax.saxutils import escape

from build_output import staged_build
from dotnet_solution import solution_projects
from template_paths import is_link
from template_receipt import normalized_receipt
from unity_credentials import (
    ENV_FILE,
    SERVICE_KEYS,
    read_credentials,
    require_credentials,
    without_credentials,
)
from unity_project import staged_project, verify_project

MINIMUM_CLI = (1, 0, 1)
CLI_VERSION = re.compile(
    r"\s*(?:Unity CLI(?: version)?\s+)?v?(\d+)\.(\d+)\.(\d+)"
    r"(-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?\s*"
)


def generation():
    receipt = json.loads(Path("templates.json").read_text(encoding="utf-8"))
    return normalized_receipt(receipt)["generation"]


def has_compose_tasks():
    return bool(solution_projects(f"{generation()['name']}.slnx"))


def compose_environment(env):
    return {
        **without_credentials(env),
        "COMPOSE_DISABLE_ENV_FILE": "1",
    }


def service_environment(env):
    explicit = env.get(ENV_FILE)
    dotenv = Path(explicit or ".env")
    needs_file = any(key not in env for key in SERVICE_KEYS)
    values = read_credentials(dotenv) if explicit or (needs_file and dotenv.is_file()) else {}
    values.update((key, env[key]) for key in SERVICE_KEYS if key in env)
    require_credentials(values)
    return {**without_credentials(env), **values}


def sanitized(text, env):
    values = {env[key] for key in SERVICE_KEYS}
    values.update(escape(value, {'"': "&quot;", "'": "&apos;"}) for value in tuple(values))
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, "[redacted]")
    return text


def cli_run(arguments, env):
    try:
        return subprocess.run(
            [env.get("UNITY_CLI") or "unity", *arguments],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as error:
        raise ValueError(
            "Install Unity CLI and make unity available on PATH or set UNITY_CLI."
        ) from error


def require_cli_version(env):
    result = cli_run(
        ["--version"], {key: value for key, value in env.items() if key not in SERVICE_KEYS}
    )
    match = CLI_VERSION.fullmatch(result.stdout)
    if result.returncode or match is None:
        raise ValueError("Could not determine Unity CLI version from unity --version.")
    installed = tuple(int(value) for value in match.groups()[:3])
    if installed < MINIMUM_CLI or (installed == MINIMUM_CLI and match.group(4)):
        raise ValueError("Unity CLI 1.0.1 or later is required.")


def invoke(task, copy, options, log, env):
    arguments = [task, str(copy), "--non-interactive", *options]
    if editor := env.get("UNITY_EDITOR_PATH"):
        arguments.extend(("--editor-path", editor))
    result = cli_run(arguments, env)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(sanitized(result.stdout, env), encoding="utf-8")
    if result.returncode:
        raise ValueError(
            f"Unity CLI {task} exited {result.returncode}. See {log}. "
            "Unity Personal requires an active Editor license on this host."
        )


def nonempty_directory(path):
    info = path.lstat()
    return (
        not is_link(info) and stat.S_ISDIR(info.st_mode) and next(path.iterdir(), None) is not None
    )


def player_complete(output, platform):
    try:
        info = output.lstat()
        if is_link(info):
            return False
        nonempty_file = stat.S_ISREG(info.st_mode) and info.st_size > 0
        if platform in {"linux64", "standalonelinux64", "standalonewindows64"}:
            return nonempty_file and nonempty_directory(output.with_name(f"{output.stem}_Data"))
        if platform == "standaloneosx":
            return nonempty_directory(output) and nonempty_directory(output / "Contents/MacOS")
        return nonempty_file or nonempty_directory(output)
    except FileNotFoundError:
        return False


def build(project, copy, settings, env, run_id):
    _, scene = settings
    configuration = env["TEMPLATE_BUILD_CONFIGURATION"]
    target = env.get("UNITY_BUILD_TARGET") or "linux64"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", target):
        raise ValueError("Set UNITY_BUILD_TARGET to a Unity build target.")
    platform = target.casefold()
    cli_target = "StandaloneLinux64" if platform == "linux64" else target
    extension = {
        "linux64": ".x86_64",
        "standalonelinux64": ".x86_64",
        "standalonewindows64": ".exe",
        "standaloneosx": ".app",
    }.get(platform, "")
    destination = Path(env["TEMPLATE_BUILD_OUTPUT"]) / project / configuration.lower() / target
    folder = Path(".tmp/unity-build") / run_id / project
    log = folder / "cli.log"
    private_log = copy.parent / "editor.log"
    with staged_build(destination) as staging:
        output = staging / f"{project}{extension}"
        try:
            invoke(
                "build",
                copy,
                [
                    "--target",
                    cli_target,
                    "--execute-method",
                    f"{project}.Editor.TemplateBuild.Build",
                    "--output",
                    str(output),
                    "--log-file",
                    str(private_log),
                    "--no-tail",
                    "--no-provenance",
                ],
                log,
                {**env, "UNITY_BUILD_OUTPUT": str(output), "UNITY_BUILD_SCENE": scene},
            )
        finally:
            if private_log.is_file():
                folder.mkdir(parents=True, exist_ok=True)
                editor_log = log.with_name("unity-build.log")
                editor_log.write_text(
                    sanitized(private_log.read_text(encoding="utf-8", errors="replace"), env),
                    encoding="utf-8",
                )
        if not player_complete(output, platform):
            raise ValueError(f"Unity CLI produced an incomplete player for {project}. See {log}.")
    return f"Unity build {project}: {destination}. Logs: {folder}"


def tests(project, copy, settings, env, run_id):
    platform, _ = settings
    folder = Path(env.get("UNITY_RESULTS_ROOT") or ".tmp/unity") / run_id / project
    results = folder / "results.xml"
    private_results = copy.parent / "results.xml"
    try:
        invoke(
            "test",
            copy,
            ["--mode", platform, "--report-format", "nunit", "--output", str(private_results)],
            folder / "cli.log",
            env,
        )
        try:
            import_module("verify-unity-results").verify(private_results)
        except ValueError as error:
            raise ValueError(f"{error}. Unity test evidence: {folder}") from error
    finally:
        if private_results.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            results.write_text(
                sanitized(private_results.read_text(encoding="utf-8"), env), encoding="utf-8"
            )
    return f"Unity {platform} {project}: {results}"


def run(task, env, *, run_id=None):
    config = generation()
    projects = (
        [config["name"]]
        if config["mode"] == "profiles"
        else [item["name"] for item in config["components"] if item["profile"] == "net-unity"]
    )
    run_task = build if task == "build" else tests
    env = service_environment(env)
    require_cli_version(env)
    run_id = run_id or uuid4().hex
    completed = []
    for project in projects:
        settings = verify_project(project)
        with staged_project(Path("src") / project) as copy:
            result = run_task(project, copy, settings, env, run_id)
        print(result)
        completed.append(result)
    return completed

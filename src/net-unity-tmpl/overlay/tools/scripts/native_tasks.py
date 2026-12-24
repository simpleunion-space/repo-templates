"""Build and test licensed Unity projects using the official Unity CLI."""

import json
import re
import stat
import subprocess
import zipfile
from importlib import import_module
from pathlib import Path
from threading import Thread
from time import monotonic
from uuid import uuid4
from xml.sax.saxutils import escape

from build_inputs import verify_artifact_paths, verify_artifact_tree
from build_output import staged_build
from dotnet_solution import solution_projects
from run_compose import command_timeout, process_tree, run_command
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
BUILD_TARGETS = {
    "linux64": ("StandaloneLinux64", ".x86_64"),
    "standalonelinux64": ("StandaloneLinux64", ".x86_64"),
    "standalonewindows64": ("StandaloneWindows64", ".exe"),
    "standalonewindows": ("StandaloneWindows", ".exe"),
    "standaloneosx": ("StandaloneOSX", ".app"),
    "android": ("Android", ".apk"),
    "webgl": ("WebGL", ""),
    "ios": ("iOS", ""),
}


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
    values = {env[key] for key in SERVICE_KEYS if env.get(key)}
    values.update(escape(value, {'"': "&quot;", "'": "&apos;"}) for value in tuple(values))
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, "[redacted]")
    return text


def cli_run(arguments, env, log=None):
    command = [env.get("UNITY_CLI") or "unity", *arguments]
    timeout = command_timeout(env, "UNITY_TASK_TIMEOUT", command_timeout(env))
    try:
        if log is None:
            # Version probes are short and run without service credentials.
            result = run_command(
                command, env=env, timeout=timeout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            )
            result.stdout = result.stdout.decode("utf-8", errors="replace")
            return result
        return stream_cli(command, env, log, timeout)
    except FileNotFoundError as error:
        raise ValueError(
            "Install Unity CLI and make unity available on PATH or set UNITY_CLI."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise ValueError(
            f"Unity CLI {arguments[0]} exceeded {timeout} seconds. See {log or 'CLI configuration'}."
        ) from error


def stream_cli(command, env, log, timeout):
    log.parent.mkdir(parents=True, exist_ok=True)
    deadline = monotonic() + timeout
    with process_tree(
        command,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    ) as (process, stop):
        failures = []

        def consume():
            try:
                with process.stdout, log.open("w", encoding="utf-8") as stream:
                    for line in process.stdout:
                        stream.write(sanitized(line, env))
                        stream.flush()
            except OSError as error:
                failures.append(error)

        reader = Thread(target=consume, daemon=True)
        reader.start()
        try:
            process.wait(timeout=timeout)
            reader.join(timeout=max(0, deadline - monotonic()))
            if reader.is_alive():
                raise subprocess.TimeoutExpired(command, timeout)
            if failures:
                raise failures[0]
        except BaseException:
            stop()
            process.wait(timeout=15)
            reader.join(timeout=2)
            raise
        return subprocess.CompletedProcess(command, process.returncode)


def require_cli_version(env):
    result = cli_run(["--version"], without_credentials(env))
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
    result = cli_run(arguments, env, log)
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


def nonempty_file(path):
    info = path.lstat()
    return not is_link(info) and stat.S_ISREG(info.st_mode) and info.st_size > 0


def player_complete(output, platform):
    try:
        info = output.lstat()
        if is_link(info):
            return False
        if platform in {"linux64", "standalonelinux64", "standalonewindows64", "standalonewindows"}:
            return nonempty_file(output) and nonempty_directory(
                output.with_name(f"{output.stem}_Data")
            )
        if platform == "standaloneosx":
            return (
                nonempty_directory(output)
                and nonempty_directory(output / "Contents")
                and nonempty_file(output / "Contents/Info.plist")
                and nonempty_directory(output / "Contents/MacOS")
            )
        if platform == "android":
            if not nonempty_file(output) or output.suffix != ".apk":
                return False
            with zipfile.ZipFile(output) as package:
                return package.getinfo("AndroidManifest.xml").file_size > 0
        if platform == "webgl":
            return (
                nonempty_directory(output)
                and nonempty_file(output / "index.html")
                and nonempty_directory(output / "Build")
            )
        if platform == "ios":
            return (
                nonempty_directory(output)
                and nonempty_directory(output / "Data")
                and nonempty_directory(output / "Unity-iPhone.xcodeproj")
                and nonempty_file(output / "Unity-iPhone.xcodeproj/project.pbxproj")
            )
        return False
    except (FileNotFoundError, NotADirectoryError, KeyError, zipfile.BadZipFile):
        return False


def build(project, copy, settings, env, run_id):
    _, scene = settings
    configuration = env["TEMPLATE_BUILD_CONFIGURATION"]
    target = env.get("UNITY_BUILD_TARGET") or "linux64"
    platform = target.casefold()
    if platform not in BUILD_TARGETS:
        available = ", ".join(dict.fromkeys(value[0] for value in BUILD_TARGETS.values()))
        raise ValueError(f"Unsupported UNITY_BUILD_TARGET: select linux64 or {available}.")
    cli_target, extension = BUILD_TARGETS[platform]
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
                with (
                    private_log.open(encoding="utf-8", errors="replace") as source,
                    editor_log.open("w", encoding="utf-8") as output_log,
                ):
                    for line in source:
                        output_log.write(sanitized(line, env))
        if not player_complete(output, platform):
            raise ValueError(f"Unity CLI produced an incomplete player for {project}. See {log}.")
        verify_artifact_tree(staging)
        if platform == "android":
            with zipfile.ZipFile(output) as package:
                verify_artifact_paths(package.namelist())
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
        settings = verify_project(project, expected_version=config["versions"]["UnityVersion"])
        with staged_project(Path("src") / project) as copy:
            result = run_task(project, copy, settings, env, run_id)
        print(result)
        completed.append(result)
    return completed

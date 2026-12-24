"""Run local catalog checks and record a Markdown result for each stage."""

import argparse
import json
import os
import platform
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4

from tools.build_catalog import catalog_paths, validate_catalog
from tools.checks.check_progress import (
    collect_reports,
    evidence_directory,
    evidence_root,
    historical_layout,
)
from tools.generators.manifest import DEFAULT_VERSIONS
from tools.generators.named import filesystem_path
from tools.release.release_config import unity_env_file, without_publication_credentials
from tools.scripts.layout import session_directory
from tools.scripts.run_compose import command_timeout, compose_status, run_command, task_environment
from tools.scripts.template_paths import checked_path, git_command

MIN_HOST_PYTHON = (3, 11)
CHECK_ENV_EXCLUDED = {
    "UNITY_SERVICE_ACCOUNT_ID",
    "UNITY_SERVICE_ACCOUNT_SECRET",
    "UNITY_ENV_FILE",
    "LOCAL_VM",
    "FULL",
    "CATALOG_VERSION",
    "PROFILE",
    "COMPONENTS",
    "NAME",
    "DESTINATION",
    "WITH_PROFILES",
    "APIAPP_NAME",
    "WORKERAPP_NAME",
    "DOTNET_SDK_VERSION",
    "TARGET_FRAMEWORK",
    "PYTHON_VERSION",
    "UNITY_VERSION",
    "VERIFY_EXTRA_COMPOSE_FILE",
    "VERIFY_BUILD",
    "BUILD_COMPOSE_FILE",
    "TESTS_COMPOSE_FILE",
    "RUNTIME_FILE",
    "RUNTIME_SERVICE",
    "LOCAL_COMPOSE_FILE",
    "LOCAL_DOCKER_COMPOSE_FILE",
    "LOCAL_COMPOSE_SERVICES",
    "LOCAL_DOCKER_COMPOSE_SERVICES",
    "TEMPLATE_EVIDENCE",
    "TEMPLATE_EVIDENCE_DIR",
    "TEMPLATE_BROWSER_TESTS",
    "TEMPLATE_FRESH_BUILD",
    "TEMPLATE_MATRIX_RUN",
    "TEMPLATE_RELEASE_FRESH",
    "DJANGO_DEBUG",
    "DJANGO_ALLOWED_HOSTS",
    "DJANGO_SECRET_KEY",
    "API_PORT",
    "SERVER_PORT",
    "DOCS_PORT",
}

RELEASE_CHECKS = {
    "inventory",
    "whitespace",
    "native",
    "catalog verify",
    "matrix",
    "catalog build",
    "smoke dotnet",
    "smoke python",
    "smoke python 3.13",
    "smoke mkdocs-site",
    "smoke ansible",
    "smoke salt",
    "smoke roadmap",
    "wheel",
    "browser",
}

PROFILE_SMOKE = {
    "dotnet": (
        (
            "COMPONENTS=net-library=CommonLib,net-cliapp=Client,net-apiapp=Api,net-apiapp=Orders,net-webapp=Web,"
            "net-workerapp=Worker,net-desktopapp=Desktop"
        ),
        {
            "api": [
                (8080, "/health", {"status": "healthy", "project": "{project}", "component": "Api"})
            ],
            "api-orders": [
                (
                    8080,
                    "/health",
                    {"status": "healthy", "project": "{project}", "component": "Orders"},
                )
            ],
            "web": [(8080, "/health", {"project": "{project}"})],
            "worker": None,
        },
    ),
    "python": (
        (
            "COMPONENTS=python-library=Shared,python-cliapp=Client,python-apiapp=Api,python-apiapp=Orders,"
            "python-webapp=Web,python-workerapp=Worker"
        ),
        {
            "api-api": [
                (
                    8080,
                    "/health",
                    {"status": "ok", "project": "{project}", "component": "{project}_api_api"},
                )
            ],
            "api-orders": [
                (
                    8080,
                    "/health",
                    {"status": "ok", "project": "{project}", "component": "{project}_orders_api"},
                )
            ],
            "web-web": [(8080, "/health", "ok"), (8080, "/", "{project}")],
            "worker-worker": None,
        },
    ),
    "mkdocs-site": ("PROFILE=mkdocs-site", {"site": [(80, "/", "{project}")]}),
}


def checks_environment(env):
    """Prevent release credentials and ambient Make overrides from reaching checks."""
    return {
        **{
            key: value
            for key, value in without_publication_credentials(env).items()
            if key.upper() not in CHECK_ENV_EXCLUDED
            and not key.upper().startswith(("COMPOSE_", "GIT_"))
        },
        "COMPOSE_DISABLE_ENV_FILE": "1",
        "PYTHON": sys.executable,
    }


def editor_identity(installed, env):
    """Match the selected Editor to the CLI inventory and the requested player module."""
    required = DEFAULT_VERSIONS["UnityVersion"]
    target = (env.get("UNITY_BUILD_TARGET") or "linux64").lower()
    module = {
        "linux64": "Linux",
        "standalonelinux64": "Linux",
        "standalonewindows": "Windows",
        "standalonewindows64": "Windows",
        "standaloneosx": "Mac",
        "webgl": "Web",
        "android": "Android",
        "ios": "iOS",
    }.get(target)
    if not module:
        raise ValueError(f"Unsupported Unity build target: {target}")
    override = env.get("UNITY_EDITOR_PATH")
    for item in installed:
        if item.get("version") != required or not item.get("location"):
            continue
        path = Path(item["location"])
        if not path.is_file() or (override and Path(override).resolve() != path.resolve()):
            continue
        modules = sorted(item.get("moduleNames") or [])
        if module not in modules and module != {"Darwin": "Mac"}.get(
            platform.system(), platform.system()
        ):
            raise ValueError(f"Unity Editor {required} requires the {module} build module")
        info = path.stat()
        return {
            "editor": required,
            "editorPath": str(path.resolve()),
            "editorModules": modules,
            "editorFile": [info.st_size, info.st_mtime_ns],
        }
    raise ValueError(
        f"Unity Editor {required} must match an installed Editor and UNITY_EDITOR_PATH"
    )


def check_checkout_paths(root, settings):
    """Проверить длинные пути в рабочей копии до сборки образов."""
    with scratch(root) as probe:
        while len(str(probe).encode("utf-16-le")) // 2 < 295:
            probe /= "native path probe"
        probe.mkdir(parents=True)
        leaf = probe / "source.txt"
        leaf.write_text("native", encoding="utf-8")
        with_length = len(str(leaf).encode("utf-16-le")) // 2
        if leaf.read_bytes() != b"native":
            raise ValueError(f"Native path probe failed at {with_length} UTF-16 units")
        if (root / ".git").exists():
            from tools.scripts.template_paths import run_git

            run_git(root, "status", "--porcelain", "--untracked-files=normal", env=settings)
    return with_length


def require_release_tools(root, env, unity_file):
    """Reject unsupported release versions and unavailable host tools before the matrix."""
    with reported_stage(root, "Release prerequisites", "host"):
        if sys.version_info < MIN_HOST_PYTHON:
            minimum = ".".join(map(str, MIN_HOST_PYTHON))
            raise ValueError(f"release-prepare requires Python {minimum} or later on the host")
        release = (root / "VERSION").read_text(encoding="utf-8").strip()
        # Setuptools accepts the common SemVer prerelease spellings as PEP 440.
        if not re.fullmatch(
            r"\d+\.\d+\.\d+(?:-(?:a|alpha|b|beta|rc|pre|preview|dev)(?:[.-]?\d+)?)?"
            r"(?:\+[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)?",
            release,
            flags=re.IGNORECASE,
        ):
            raise ValueError(f"VERSION {release} cannot be represented by the catalog wheel")
        credentials = runpy.run_path(
            str(root / "src/net-unity-tmpl/overlay/tools/scripts/unity_credentials.py")
        )
        credentials["require_credentials"](
            credentials["read_credentials"](unity_file), source="the shared Unity credentials file"
        )
        cli = env.get("UNITY_CLI") or "unity"
        versions = {}
        for name, arguments in (
            ("git", ["git", "--version"]),
            ("make", ["make", "--version"]),
            ("compose", ["docker", "compose", "version", "--short"]),
            ("docker", ["docker", "version", "--format", "{{.Server.Version}}"]),
            ("context", ["docker", "context", "show"]),
            ("platform", ["docker", "info", "--format", "{{.OSType}}/{{.Architecture}}"]),
            ("unity", [cli, "--version"]),
        ):
            result = run_command(
                arguments,
                cwd=root,
                env=env,
                check=True,
                timeout=30,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            output = result.stdout.decode("utf-8", errors="replace").strip().splitlines()
            if not output:
                raise ValueError(f"Could not determine installed {name} version")
            if name == "platform" and not output[0].startswith("linux/"):
                raise ValueError("Docker must be running Linux containers for catalog checks")
            versions[name] = output[0]
        match = re.fullmatch(
            r"(?:Unity CLI(?: version)?\s+)?v?(\d+)\.(\d+)\.(\d+)"
            r"(-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?",
            versions["unity"],
        )
        if (
            not match
            or tuple(map(int, match.groups()[:3])) < (1, 0, 1)
            or (tuple(map(int, match.groups()[:3])) == (1, 0, 1) and match.group(4))
        ):
            raise ValueError("Unity CLI 1.0.1 or later is required")
        result = run_command(
            [cli, "editors", "--installed", "--json"],
            cwd=root,
            env=env,
            check=True,
            timeout=60,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        installed = json.loads(result.stdout)["data"]["items"]
        versions.update(editor_identity(installed, env))
        depth = check_checkout_paths(root, env)
        print(
            f"Preflight passed in {root}: host directory {len(str(root))}, child path {depth} UTF-16 units; "
            f"Unity {versions['editor']}, {versions['platform']}",
            flush=True,
        )
        return versions


def write_stage_report(root, stage, service, status, reason):
    try:
        output = checked_path(evidence_root(root), ("reports", "ci", uuid4().hex))
        output.mkdir(parents=True)
        (output / "report.md").write_text(
            f"# {stage}\n\nService: {service}\n\nStatus: **{status}**\n\nReason: {reason}\n",
            encoding="utf-8",
        )
    except (OSError, ValueError) as error:
        print(f"Could not write the {status} CI report for {stage}: {error}", file=sys.stderr)
        raise


@contextmanager
def reported_stage(root, stage, service):
    status = "FAIL"
    reason = "The stage did not finish."
    try:
        yield
    except subprocess.CalledProcessError as error:
        reason = f"The command exited with code {error.returncode}."
        if service in {"host", "native host", "unittest"} and isinstance(error.cmd, (list, tuple)):
            reason += f" Tool {Path(error.cmd[0]).name}, working directory length {len(str(root))}."
        raise
    except subprocess.TimeoutExpired as error:
        reason = f"The command exceeded its {error.timeout:g}-second timeout."
        raise
    except OSError as error:
        code = getattr(error, "winerror", None) or error.errno
        reason = f"OS error {code} during {stage}. Working directory length {len(str(root))}."
        if code in {206, 36}:
            reason += " Check long path support in the host, Git and the temporary checkout."
        raise
    except (ValueError, TypeError, KeyError) as error:
        status_code = getattr(error, "status", None)
        reason = (
            f"The remote service returned HTTP {status_code}."
            if type(status_code) is int
            else (
                str(error)[:350].replace("\n", " ")
                if stage == "Release prerequisites"
                and isinstance(error, ValueError)
                and not isinstance(error, json.JSONDecodeError)
                else "The stage rejected invalid configuration or data."
            )
        )
        raise
    else:
        status = "PASS"
        reason = "The stage completed."
    finally:
        try:
            write_stage_report(root, stage, service, status, reason)
        except (OSError, ValueError):
            if status == "PASS":
                raise


def task_reports(project, task):
    return set((evidence_root(project) / "reports" / task).glob("*/report.md"))


def task_report(project, task, process_code, previous=()):
    """Return one new, internally consistent PASS or SKIP task report."""
    reports = task_reports(project, task) - set(previous)
    if len(reports) != 1:
        raise ValueError(f"{task}: expected exactly one new Markdown report, found {len(reports)}.")
    (report,) = reports
    lines = report.read_text(encoding="utf-8").splitlines()
    statuses = [line for line in lines if line.startswith("Status: ")]
    codes = [line for line in lines if line.startswith("Exit code: ")]
    if len(statuses) != 1 or len(codes) != 1:
        raise ValueError(f"{task}: missing or conflicting report status or exit code.")
    valid = {
        ("Status: **PASS**", "Exit code: 0", 0): ("PASS", 0),
        ("Status: **SKIP**", "Exit code: 0", 0): ("SKIP", 0),
        ("Status: **SKIP**", "Exit code: 2", 2): ("SKIP", 2),
    }
    outcome = valid.get((statuses[0], codes[0], process_code))
    if outcome is None:
        raise ValueError(f"{task}: report does not describe a successful or inapplicable task.")
    return outcome


def command(root, cwd, stage, service, *args, env=None, required_report=None):
    with reported_stage(root, stage, service):
        env = checks_environment(os.environ) if env is None else env
        previous = task_reports(cwd, required_report) if required_report else ()
        timeout = command_timeout(env, "TEMPLATE_RELEASE_TIMEOUT", 14400)
        result = run_command(args, cwd=cwd, env=env, check=True, timeout=timeout)
        if required_report and task_report(cwd, required_report, result.returncode, previous) != (
            "PASS",
            0,
        ):
            raise ValueError(f"{stage}: an obligatory check was skipped.")


def make(root, cwd, stage, *arguments, env=None):
    settings = {
        "PYTHON": sys.executable,
        **(checks_environment(os.environ) if env is None else env),
    }
    goal = arguments[0]
    if cwd == root and evidence_root(cwd) != cwd and goal in {"verify", "build", "tests"}:
        settings["TEMPLATE_EVIDENCE"] = "1"
    if cwd != root:
        settings.pop("TEMPLATE_EVIDENCE_DIR", None)
        settings.pop("TEMPLATE_EVIDENCE", None)
    required_report = (
        "profile-matrix"
        if goal == "tests" and "FULL=1" in arguments
        else goal
        if goal in {"verify", "build", "tests"}
        else None
    )
    command(
        root,
        cwd,
        stage,
        "Make",
        "make",
        "-f",
        "make/Makefile",
        *arguments,
        env=settings,
        required_report=required_report,
    )


def docker_checks(root):
    settings = checks_environment(os.environ)
    settings.update(receipt_settings(root))
    check_inventory(root, env=settings)
    for action in ("verify", "tests", "build"):
        make(root, root, action, action, "CONFIG=Release", env=settings)


def check_whitespace(root, *, env=None):
    settings = checks_environment(os.environ) if env is None else env
    with reported_stage(root, "Committed whitespace", "Git"):
        previous = run_command(
            git_command(root, "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", "HEAD^"),
            cwd=root,
            env=settings,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if previous.returncode == 0:
            reference = f"refs/tags/{previous.stdout.decode('utf-8').strip()}"
            arguments = ("diff", "--check", reference, "HEAD", "--")
        else:
            arguments = ("show", "--format=", "--check", "HEAD")
        run_command(git_command(root, *arguments), cwd=root, env=settings, check=True)


def check_inventory(root, *, env=None):
    """Require safe tracked inputs for the public release."""
    with reported_stage(root, "Verify tracked catalog files", "Git"):
        validate_catalog(catalog_paths(root, strict=True, env=env))


@contextmanager
def scratch(root):
    """Корневая .tmp нужна только историческим копиям со старой структурой."""
    if (root / "tools/scripts/layout.py").is_file() and not historical_layout(root):
        with session_directory(root, "ci-") as directory:
            yield directory
        return
    path = evidence_root(root)
    if path == root and (root / "tools/scripts/profile_matrix.py").is_file():
        path = checked_path(root, (".tmp",))
    path.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ci-", dir=filesystem_path(path)) as directory:
        yield path / Path(directory).name


def portable_checks(root, *, env=None):
    if historical_layout(root):
        checked_path(evidence_root(root), ("tmp",)).mkdir(parents=True, exist_ok=True)
    elif (root / "tools/scripts/layout.py").is_file():
        checked_path(root, ("builds", "tmp", "tests")).mkdir(parents=True, exist_ok=True)
    settings = checks_environment(os.environ) if env is None else env
    with scratch(root) as directory:
        destination = Path(directory) / "Проект with spaces"
        make(
            root,
            root,
            "generate on native host",
            "generate",
            "PROFILE=base",
            "NAME=NativeCatalogCheck",
            f"DESTINATION={destination}",
            env=settings,
        )
        with reported_stage(root, "verify generated receipt", "native host"):
            if not (destination / "templates.json").is_file():
                raise ValueError("Generator did not create templates.json")
    for stage, test_file in (
        ("native Make portability tests", "test_make_portable.py"),
        ("native updater portability tests", "test_versioned_update.py"),
        ("native generator path tests", "test_generator_paths.py"),
    ):
        command(
            root,
            root,
            stage,
            "unittest",
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
            "-p",
            test_file,
            env={**settings, "TEMPLATE_CHECK_HISTORY": "1"}
            if test_file == "test_versioned_update.py"
            else settings,
        )


def cleanup_profile(root, project, name, env):
    env = task_environment(project, env)
    with (
        reported_stage(root, f"clean up {name}", "Docker Compose")
        if not (root / "tools/scripts/layout.py").is_file()
        or evidence_root(root) != root
        or env.get("TEMPLATE_EVIDENCE") == "1"
        else nullcontext()
    ):
        failed = []
        for config in (
            "compose.yaml",
            "tests.yaml",
            "build.yaml",
            "verify.yaml",
            "release-checks.yaml",
        ):
            path = Path("tools/docker") / config
            if not (project / path).is_file():
                continue
            result = run_command(
                ["docker", "compose", "-f", path, "down", "--remove-orphans", "--rmi", "local"],
                cwd=project,
                env=env,
                check=False,
                timeout=120,
            )
            if result.returncode:
                failed.append(config)
        if failed:
            raise ValueError(f"Compose cleanup failed for {name}: {', '.join(failed)}")


def save_profile_reports(root, project):
    reports = project / "reports"
    evidence = list(reports.rglob("report.md"))
    if not evidence:
        raise ValueError(f"Missing profile reports for {project.name}")
    for report in evidence:
        target = checked_path(
            evidence_root(root),
            ("reports", "profile-smoke", project.name, *report.relative_to(reports).parts),
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(report, target)


def profile_checks(root, name, *, python_version=None, env=None):
    selection, runtime = PROFILE_SMOKE.get(name, (f"PROFILE={name}", {}))
    version = (f"PYTHON_VERSION={python_version}",) if python_version else ()
    label = f"{name} {python_version}" if python_version else name
    with scratch(root) as directory:
        destination = Path(directory) / f"catalog-smoke-{uuid4().hex[:12]}"
        env = {
            **(checks_environment(os.environ) if env is None else env),
            "COMPOSE_PROJECT_NAME": destination.name,
            "API_PORT": "0",
            "SERVER_PORT": "0",
            "DOCS_PORT": "0",
        }
        make(
            root,
            root,
            f"generate {label}",
            "generate",
            selection,
            *version,
            f"NAME={destination.name.replace('-', '')}",
            f"DESTINATION={destination}",
            env=env,
        )
        env.pop("TEMPLATE_EVIDENCE_DIR", None)
        env.pop("TEMPLATE_EVIDENCE", None)
        try:
            if name in {"ansible", "salt"}:
                fill_iac_fixture(destination, name)
            for action in ("verify", "build", "tests") if runtime else ("verify", "tests"):
                action_env = env
                if (
                    python_version
                    and action == "verify"
                    and env.get("TEMPLATE_RELEASE_FRESH") == "1"
                ):
                    action_env = {**env, "TEMPLATE_FRESH_BUILD": "1"}
                make(
                    root, destination, f"{action} {label}", action, "CONFIG=Release", env=action_env
                )
            if runtime:
                runtime_checks(root, destination, label, runtime, env)
        finally:
            failed = sys.exc_info()[0] is not None
            try:
                cleanup_profile(root, destination, label, env)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                if not failed:
                    raise
                print(error, file=sys.stderr)
            finally:
                failed_before_evidence = failed or sys.exc_info()[0] is not None
                try:
                    save_profile_reports(root, destination)
                except (OSError, ValueError) as error:
                    if not failed_before_evidence:
                        raise
                    print(f"Could not save profile reports for {label}: {error}", file=sys.stderr)

        return destination.name


def fill_iac_fixture(project, name):
    if name == "ansible":
        source = project / "src/playbooks/smoke.yaml"
        source.write_text(
            "---\n- name: Check scaffold\n  hosts: localhost\n  gather_facts: false\n"
            "  tasks:\n    - name: Confirm offline task\n      ansible.builtin.debug:\n"
            "        msg: Smoke\n",
            encoding="utf-8",
        )
    else:
        source = project / "src/pillar/smoke.sls"
        source.write_text("smoke: true\n", encoding="utf-8")
        (project / "src/states/smoke.sls").write_text("smoke:\n  test.nop: []\n", encoding="utf-8")
    (project / "tests/test_smoke.py").write_text(
        "from pathlib import Path\nfrom unittest import TestCase\n\n\n"
        "class SmokeTest(TestCase):\n    def test_scaffold(self):\n"
        f"        self.assertTrue(Path({source.relative_to(project).as_posix()!r}).is_file())\n",
        encoding="utf-8",
    )


def endpoint_ready(service, target, route, expected, project):
    port = next(
        (
            item["PublishedPort"]
            for item in service.get("Publishers") or ()
            if item.get("URL") == "127.0.0.1" and item.get("TargetPort") == target
        ),
        None,
    )
    if not port:
        return False
    try:
        with urlopen(f"http://127.0.0.1:{port}{route}", timeout=2) as response:
            if response.status != 200:
                return False
            body = response.read(1024 * 1024).decode("utf-8")
            if isinstance(expected, dict):
                document = json.loads(body)
                return all(
                    document.get(key) == value.format(project=project)
                    for key, value in expected.items()
                )
            return expected.format(project=project) in body
    except (TimeoutError, URLError, ValueError, UnicodeError, AttributeError):
        return False


def runtime_checks(root, project, name, expected, env):
    original = ["docker", "compose", "-f", "tools/docker/compose.yaml"]
    configuration = run_command(
        [*original, "config", "--format", "json"],
        cwd=project,
        env=env,
        check=True,
        timeout=30,
        stdout=subprocess.PIPE,
    )
    model = json.loads(configuration.stdout)
    for service, endpoints in expected.items():
        if endpoints:
            target = endpoints[0][0]
            model["services"][service]["ports"] = [
                {"target": target, "published": "0", "protocol": "tcp", "host_ip": "127.0.0.1"}
            ]
    config = checked_path(project, (".tmp", "runtime-smoke.json"))
    config.parent.mkdir(exist_ok=True)
    config.write_text(json.dumps(model, indent=2), encoding="utf-8")
    relative_config = config.relative_to(project).as_posix()
    env = {
        **env,
        "LOCAL_COMPOSE_FILE": relative_config,
        "LOCAL_DOCKER_COMPOSE_FILE": relative_config,
    }
    compose = ["docker", "compose", "-f", relative_config]
    project_name = project.name.replace("-", "")

    def wait_ready(mode):
        with reported_stage(root, f"check {name} runtime {mode}", "Docker Compose"):
            deadline = time.monotonic() + 90
            while True:
                rows = compose_status(compose, env, cwd=project, timeout=20)
                services = {row["Service"]: row for row in rows}
                pending = []
                for service, endpoints in expected.items():
                    state = services.get(service, {})
                    if state.get("State") in {"exited", "dead"}:
                        raise ValueError(
                            f"Runtime service {service} exited: {state.get('ExitCode')}"
                        )
                    if (
                        state.get("State") != "running"
                        or state.get("Health") != "healthy"
                        or (
                            endpoints
                            and not all(
                                endpoint_ready(state, *endpoint, project_name)
                                for endpoint in endpoints
                            )
                        )
                    ):
                        pending.append(service)
                if not pending:
                    break
                if time.monotonic() >= deadline:
                    raise ValueError(f"Runtime services never became healthy: {', '.join(pending)}")
                time.sleep(2)
            ports = [
                item["PublishedPort"]
                for service, endpoints in expected.items()
                if endpoints
                for item in services[service].get("Publishers") or ()
                if item.get("URL") == "127.0.0.1" and item.get("TargetPort") == endpoints[0][0]
            ]
            if len(ports) != sum(bool(endpoints) for endpoints in expected.values()) or len(
                set(ports)
            ) != len(ports):
                raise ValueError("Runtime services must publish distinct loopback ports")

    def stop_and_check(mode):
        make(root, project, f"stop {name} {mode}", "down", f"ENV={mode}", env=env)
        with reported_stage(root, f"check {name} shutdown {mode}", "Docker Compose"):
            services = {
                row["Service"]: row for row in compose_status(compose, env, cwd=project, timeout=20)
            }
            for service, endpoints in expected.items():
                if endpoints is not None:
                    continue
                state = services.get(service, {})
                if state.get("State") != "exited" or str(state.get("ExitCode")) != "0":
                    raise ValueError(f"Worker {service} did not exit successfully")
                container = state.get("ID", "")
                if not re.fullmatch(r"[a-f0-9]{12,64}", container):
                    raise ValueError(f"Missing Worker container ID for {service}")
                started = (
                    run_command(
                        ["docker", "inspect", "--format", "{{.State.StartedAt}}", container],
                        cwd=project,
                        env=env,
                        check=True,
                        timeout=15,
                        stdout=subprocess.PIPE,
                    )
                    .stdout.decode("ascii")
                    .strip()
                )
                if not started or started.startswith("0001-"):
                    raise ValueError(f"Worker {service} has no start time")
                result = run_command(
                    ["docker", "logs", "--since", started, container],
                    cwd=project,
                    env=env,
                    check=True,
                    timeout=30,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                )
                output = result.stdout.decode("utf-8", errors="replace").casefold()
                if not 0 <= output.find("worker started") < output.find("worker stopped"):
                    raise ValueError(f"Worker {service} did not report startup and shutdown")

    try:
        if env.get("TEMPLATE_RELEASE_FRESH") == "1":
            command(
                root,
                project,
                f"Fresh runtime images {name}",
                "Docker Compose",
                *compose,
                "build",
                "--pull",
                "--no-cache",
                env=env,
            )
        for mode in ("local_docker", "local"):
            make(root, project, f"start {name} {mode}", "up", f"ENV={mode}", env=env)
            wait_ready(mode)
            stop_and_check(mode)
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            make(
                root,
                project,
                f"stop {name}",
                "down",
                "ENV=local_docker",
                "LOCAL_DOCKER_DOWN=down",
                env=env,
            )
            with reported_stage(root, f"check {name} cleanup", "Docker Compose"):
                if compose_status(compose, env, cwd=project, timeout=20):
                    raise ValueError(f"Runtime containers remain after down for {name}")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if not failed:
                raise
            print(f"Runtime cleanup failed for {name}: {error}", file=sys.stderr)


def check_wheel(root):
    with scratch(root) as directory:
        temporary = Path(directory)
        installed = temporary / "installed"
        source = temporary / "source"
        source.mkdir()
        for file in ("pyproject.toml", "README.md", "VERSION"):
            shutil.copyfile(root / file, source / file)
        shutil.copytree(
            root / "tools", source / "tools", ignore=shutil.ignore_patterns("__pycache__")
        )
        command(
            root,
            source,
            "build Python wheel",
            "pip",
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--wheel-dir",
            temporary,
            ".",
        )
        (wheel,) = temporary.glob("*.whl")
        command(
            root,
            temporary,
            "install Python wheel",
            "pip",
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--target",
            installed,
            wheel,
        )
        command(
            root,
            temporary,
            "import installed Python tools",
            "Python",
            sys.executable,
            "-c",
            "import tools.build_catalog, tools.generators.generate_repository, "
            "tools.generators.generate_all, tools.generators.update_repository, "
            "tools.checks.profile_matrix, tools.release.release_workflow, tools.scripts.verify",
            env={**checks_environment(os.environ), "PYTHONPATH": str(installed)},
        )


def browser_checks(root):
    command(
        root,
        root,
        "Documentation browser checks",
        "Chromium",
        sys.executable,
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests",
        "-p",
        "test_build_catalog.py",
        env={**checks_environment(os.environ), "TEMPLATE_BROWSER_TESTS": "1"},
    )


def receipt_settings(root):
    area = evidence_root(root)
    settings = {"TEMPLATE_EVIDENCE": "1"}
    if area.parent == root / "builds/tmp":
        settings["TEMPLATE_EVIDENCE_DIR"] = area.relative_to(root).as_posix()
    return settings


def local_release_checks(root, env, *, progress=None):
    """Проверить все обязательные этапы заново в текущей рабочей копии."""
    if progress is not None and (progress.root != root or progress.records):
        raise ValueError("A new preparation requires fresh check evidence for this checkout")
    area = progress.area if progress is not None else evidence_root(root)
    if (
        progress is None
        and (root / "tools/scripts/layout.py").is_file()
        and not historical_layout(root)
    ):
        with session_directory(root, "e-") as area, collect_reports(root, area):
            run_checks(root, env, None)
    else:
        with collect_reports(root, area):
            run_checks(root, env, progress)


def run_checks(root, env, progress):
    unity_file = unity_env_file(root, env)
    settings = {
        **checks_environment(env),
        **receipt_settings(root),
        "COMPOSE_PROJECT_NAME": f"catalog-release-{uuid4().hex[:12]}",
    }

    def step(name, action):
        if progress is None:
            return action()
        return progress.run(name, action)

    try:
        require_release_tools(root, settings, unity_file)
        step("inventory", lambda: check_inventory(root, env=settings))
        step("whitespace", lambda: check_whitespace(root, env=settings))
        step("native", lambda: portable_checks(root, env=settings))
        for native_os in ("Windows", "Darwin"):
            if native_os != platform.system():
                write_stage_report(
                    root,
                    f"Native portability on {native_os}",
                    "native host",
                    "SKIP",
                    "This operating system is not the local release host.",
                )
        step(
            "catalog verify",
            lambda: make(
                root,
                root,
                "Catalog verify",
                "verify",
                "CONFIG=Release",
                env={**settings, "TEMPLATE_FRESH_BUILD": "1"},
            ),
        )
        matrix_env = {**settings, "UNITY_ENV_FILE": str(unity_file), "TEMPLATE_RELEASE_FRESH": "1"}
        if "TEMPLATE_EVIDENCE_DIR" not in settings:
            # Матрицы старых тегов записывают отчёты только при наличии уникального идентификатора.
            matrix_env["TEMPLATE_MATRIX_RUN"] = uuid4().hex[:12]
        step(
            "matrix",
            lambda: make(
                root,
                root,
                "Full profile matrix",
                "tests",
                "FULL=1",
                "CONFIG=Release",
                env=matrix_env,
            ),
        )
        step(
            "catalog build",
            lambda: make(root, root, "Catalog build", "build", "CONFIG=Release", env=settings),
        )
        for profile, python_version in (
            ("dotnet", None),
            ("python", None),
            ("python", "3.13"),
            ("mkdocs-site", None),
            ("ansible", None),
            ("salt", None),
            ("roadmap", None),
        ):
            step(
                f"smoke {profile} {python_version or ''}".strip(),
                lambda profile=profile, python_version=python_version: profile_checks(
                    root,
                    profile,
                    python_version=python_version,
                    env={**settings, "TEMPLATE_RELEASE_FRESH": "1"},
                ),
            )
        compose = ["docker", "compose", "-f", "tools/docker/release-checks.yaml"]
        container_settings = task_environment(root, settings)
        for task in ("wheel", "browser"):

            def container_check(task=task):
                flags = ["--pull", "--no-cache"] if task == "browser" else []
                command(
                    root,
                    root,
                    f"Build {task} check image",
                    "Docker Compose",
                    *compose,
                    "build",
                    *flags,
                    task,
                    env=container_settings,
                )
                command(
                    root,
                    root,
                    f"Catalog {task} check",
                    "Docker Compose",
                    *compose,
                    "run",
                    "--rm",
                    task,
                    env=container_settings,
                )

            step(task, container_check)
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            cleanup_profile(root, root, "catalog release checks", settings)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if not failed:
                raise
            print(error, file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "check",
        choices=(
            "docker",
            "native",
            "dotnet",
            "python",
            "python-3.13",
            "site",
            "iac",
            "roadmap",
            "wheel",
            "browser",
            "whitespace",
        ),
    )
    args = parser.parse_args()
    root = Path.cwd()
    try:
        area = evidence_directory(root, os.environ)
        if area == root:
            with session_directory(root, "e-") as area, collect_reports(root, area):
                execute(root, args.check)
        else:
            with collect_reports(root, area):
                execute(root, args.check)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))


def execute(root, check):
    if check == "docker":
        docker_checks(root)
    elif check == "native":
        portable_checks(root)
    elif check in {"dotnet", "python", "roadmap"}:
        profile_checks(root, check)
    elif check == "python-3.13":
        profile_checks(root, "python", python_version="3.13")
    elif check == "site":
        profile_checks(root, "mkdocs-site")
    elif check == "iac":
        for name in ("ansible", "salt"):
            profile_checks(root, name)
    elif check == "wheel":
        check_wheel(root)
    elif check == "browser":
        browser_checks(root)
    else:
        check_whitespace(root)


if __name__ == "__main__":
    main()

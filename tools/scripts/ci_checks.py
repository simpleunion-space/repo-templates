"""Run local catalog checks and record a Markdown result for each stage."""

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4

from tools.build_catalog import catalog_paths, validate_catalog
from tools.generators.named import filesystem_path
from tools.scripts.release_config import unity_env_file, without_publication_credentials
from tools.scripts.run_compose import command_timeout, compose_status, run_command
from tools.scripts.template_paths import checked_path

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
    "TEMPLATE_BROWSER_TESTS",
}

PROFILE_SMOKE = {
    "dotnet": (
        (
            "COMPONENTS=net-library=CommonLib,net-cliapp=Client,net-apiapp=Api,net-webapp=Web,"
            "net-workerapp=Worker,net-desktopapp=Desktop"
        ),
        {"api": (8080, "/health"), "web": (8080, "/health"), "worker": None},
    ),
    "python": (
        (
            "COMPONENTS=python-library=Shared,python-cliapp=Client,python-apiapp=Api,"
            "python-webapp=Web,python-workerapp=Worker"
        ),
        {"api-api": (8080, "/health"), "web-web": (8080, "/health"), "worker-worker": None},
    ),
    "mkdocs-site": ("PROFILE=mkdocs-site", {"site": (80, "/")}),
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


def write_stage_report(root, stage, service, status, reason):
    try:
        output = checked_path(root, ("reports", "ci", uuid4().hex))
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
        raise
    except subprocess.TimeoutExpired as error:
        reason = f"The command exceeded its {error.timeout:g}-second timeout."
        raise
    except OSError:
        reason = "A command, file, or remote service was unavailable."
        raise
    except (ValueError, TypeError, KeyError) as error:
        status_code = getattr(error, "status", None)
        reason = (
            f"The remote service returned HTTP {status_code}."
            if type(status_code) is int
            else "The stage rejected invalid configuration or data."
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
    return set((project / "reports" / task).glob("*/report.md"))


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
    check_inventory(root, env=settings)
    for action in ("verify", "tests", "build"):
        make(root, root, action, action, "CONFIG=Release", env=settings)


def check_whitespace(root, *, env=None):
    settings = checks_environment(os.environ) if env is None else env
    with reported_stage(root, "Committed whitespace", "Git"):
        previous = run_command(
            ["git", "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", "HEAD^"],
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
        run_command(["git", *arguments], cwd=root, env=settings, check=True)


def check_inventory(root, *, env=None):
    """Require safe tracked inputs for the public release."""
    with reported_stage(root, "Verify tracked catalog files", "Git"):
        validate_catalog(catalog_paths(root, strict=True, env=env))


@contextmanager
def scratch(root):
    path = checked_path(root, (".tmp",))
    path.mkdir(exist_ok=True)
    # Use extended paths for Python cleanup without exposing them to external tools.
    with tempfile.TemporaryDirectory(prefix="catalog-ci-", dir=filesystem_path(path)) as directory:
        yield path / Path(directory).name


def portable_checks(root, *, env=None):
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
            env=settings,
        )


def cleanup_profile(root, project, name, env):
    with reported_stage(root, f"clean up {name}", "Docker Compose"):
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
            root, ("reports", "profile-smoke", project.name, *report.relative_to(reports).parts)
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
        try:
            if name in {"ansible", "salt"}:
                fill_iac_fixture(destination, name)
            for action in ("verify", "build", "tests") if runtime else ("verify", "tests"):
                make(root, destination, f"{action} {label}", action, "CONFIG=Release", env=env)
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


def endpoint_ready(service, target, route):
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
            return response.status == 200 and bool(response.read(256))
    except (TimeoutError, URLError):
        return False


def runtime_checks(root, project, name, expected, env):
    compose = ["docker", "compose", "-f", "tools/docker/compose.yaml"]
    try:
        make(root, project, f"start {name}", "up", "ENV=local_docker", env=env)
        with reported_stage(root, f"check {name} runtime", "Docker Compose"):
            deadline = time.monotonic() + 90
            while True:
                rows = compose_status(compose, env, cwd=project, timeout=20)
                services = {row["Service"]: row for row in rows}
                pending = []
                for service, endpoint in expected.items():
                    state = services.get(service, {})
                    if state.get("State") in {"exited", "dead"}:
                        raise ValueError(
                            f"Runtime service {service} exited: {state.get('ExitCode')}"
                        )
                    if (
                        state.get("State") != "running"
                        or state.get("Health") != "healthy"
                        or (endpoint and not endpoint_ready(state, *endpoint))
                    ):
                        pending.append(service)
                if not pending:
                    break
                if time.monotonic() >= deadline:
                    raise ValueError(f"Runtime services never became healthy: {', '.join(pending)}")
                time.sleep(2)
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
            "tools.generators.update_repository, tools.scripts.release_workflow, tools.scripts.verify",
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


def local_release_checks(root, env):
    """Run the mandatory catalog, full profile matrix and former CI checks locally."""
    unity_file = unity_env_file(root, env)
    settings = {
        **checks_environment(env),
        "COMPOSE_PROJECT_NAME": f"catalog-release-{uuid4().hex[:12]}",
    }
    try:
        check_inventory(root, env=settings)
        check_whitespace(root, env=settings)
        make(root, root, "Catalog verify", "verify", "CONFIG=Release", env=settings)
        make(
            root,
            root,
            "Full profile matrix",
            "tests",
            "FULL=1",
            "CONFIG=Release",
            env={**settings, "UNITY_ENV_FILE": str(unity_file)},
        )
        make(root, root, "Catalog build", "build", "CONFIG=Release", env=settings)
        portable_checks(root, env=settings)
        for native_os in ("Windows", "Darwin"):
            if native_os != platform.system():
                write_stage_report(
                    root,
                    f"Native portability on {native_os}",
                    "native host",
                    "SKIP",
                    "This operating system is not the local release host.",
                )
        for profile in ("dotnet", "python"):
            profile_checks(root, profile, env=settings)
        profile_checks(root, "python", python_version="3.13", env=settings)
        for profile in ("mkdocs-site", "ansible", "salt", "roadmap"):
            profile_checks(root, profile, env=settings)
        compose = ["docker", "compose", "-f", "tools/docker/release-checks.yaml"]
        for task in ("wheel", "browser"):
            command(
                root,
                root,
                f"Build {task} check image",
                "Docker Compose",
                *compose,
                "build",
                task,
                env=settings,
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
                env=settings,
            )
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
        if args.check == "docker":
            docker_checks(root)
        elif args.check == "native":
            portable_checks(root)
        elif args.check in {"dotnet", "python", "roadmap"}:
            profile_checks(root, args.check)
        elif args.check == "python-3.13":
            profile_checks(root, "python", python_version="3.13")
        elif args.check == "site":
            profile_checks(root, "mkdocs-site")
        elif args.check == "iac":
            for name in ("ansible", "salt"):
                profile_checks(root, name)
        elif args.check == "wheel":
            check_wheel(root)
        elif args.check == "browser":
            browser_checks(root)
        else:
            check_whitespace(root)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()

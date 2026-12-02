"""Run catalog CI checks and record a Markdown result for each stage."""

import argparse
import os
import re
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

from tools.build_catalog import catalog_inventory
from tools.scripts.run_compose import compose_status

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


@contextmanager
def reported_stage(root, stage, service):
    status = "FAIL"
    reason = "The stage did not finish."
    try:
        yield
    except subprocess.CalledProcessError as error:
        reason = f"The command exited with code {error.returncode}."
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
        output = root / "reports" / "ci" / uuid4().hex
        try:
            output.mkdir(parents=True)
            (output / "report.md").write_text(
                f"# {stage}\n\nService: {service}\n\nStatus: **{status}**\n\nReason: {reason}\n",
                encoding="utf-8",
            )
        except OSError as error:
            print(f"Could not write the {status} CI report for {stage}: {error}", file=sys.stderr)


def command(root, cwd, stage, service, *args, env=None):
    with reported_stage(root, stage, service):
        subprocess.run(args, cwd=cwd, env=env, check=True)


def make(root, cwd, stage, *arguments, env=None):
    settings = {"PYTHON": sys.executable, **(os.environ if env is None else env)}
    command(root, cwd, stage, "Make", "make", "-f", "make/Makefile", *arguments, env=settings)


def docker_checks(root):
    check_inventory(root)
    for action in ("verify", "tests", "build"):
        make(root, root, action, action, "CONFIG=Release")


def check_whitespace(root):
    with reported_stage(root, "Committed whitespace", "Git"):
        branch = os.environ.get("CHECK_BASE_REF")
        base = os.environ.get("CHECK_BASE", "")
        if base and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", base) is None:
            raise ValueError("Invalid whitespace comparison base")
        if branch:
            reference = f"refs/remotes/origin/{branch}"
            subprocess.run(["git", "check-ref-format", reference], cwd=root, check=True)
            arguments = ("diff", "--check", f"{reference}...HEAD")
        elif base and base.strip("0"):
            arguments = ("diff", "--check", base, "HEAD")
        else:
            arguments = ("show", "--format=", "--check", "HEAD")
        subprocess.run(["git", *arguments], cwd=root, check=True)


def check_inventory(root):
    """Prevent release inputs from exceeding the reviewed snapshot selection."""
    with reported_stage(root, "Verify catalog inventory", "Git"):
        expected, _ = catalog_inventory(root)
        paths = (
            subprocess.check_output(["git", "ls-files", "-z", "--cached"], cwd=root)
            .decode("utf-8")
            .split("\0")
        )
        tracked = set(paths) - {""}
        if set(expected) != tracked:
            missing = sorted(tracked.difference(expected))
            extra = sorted(set(expected).difference(tracked))
            raise ValueError(
                f"Snapshot inventory differs from Git: missing={missing}, extra={extra}"
            )


def scratch(root):
    path = root / ".tmp"
    path.mkdir(exist_ok=True)
    return tempfile.TemporaryDirectory(prefix="catalog-ci-", dir=path)


def portable_checks(root):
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
        )


def cleanup_profile(root, project, name, env):
    with reported_stage(root, f"clean up {name}", "Docker Compose"):
        failed = []
        for config in ("compose.yaml", "tests.yaml", "build.yaml", "verify.yaml"):
            path = Path("tools/docker") / config
            if not (project / path).is_file():
                continue
            result = subprocess.run(
                ["docker", "compose", "-f", path, "down", "--remove-orphans", "--rmi", "local"],
                cwd=project,
                env=env,
                check=False,
            )
            if result.returncode:
                failed.append(config)
        if failed:
            raise ValueError(f"Compose cleanup failed for {name}: {', '.join(failed)}")


def save_profile_reports(root, project):
    reports = project / "reports"
    output = root / "reports" / "profile-smoke" / project.name
    try:
        for report in reports.rglob("report.md"):
            target = output / report.relative_to(reports)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(report, target)
    except OSError as error:
        print(f"Could not save profile reports for {project.name}: {error}", file=sys.stderr)


def profile_checks(root, name, *, python_version=None):
    selection, runtime = PROFILE_SMOKE.get(name, (f"PROFILE={name}", {}))
    version = (f"PYTHON_VERSION={python_version}",) if python_version else ()
    label = f"{name} {python_version}" if python_version else name
    with scratch(root) as directory:
        destination = Path(directory) / f"catalog-smoke-{uuid4().hex[:12]}"
        env = {
            **os.environ,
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
                save_profile_reports(root, destination)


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
        for file in ("pyproject.toml", "README_EN.md", "VERSION"):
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
            env={**os.environ, "PYTHONPATH": str(installed)},
        )


def browser_checks(root):
    with scratch(root) as directory:
        temporary = Path(directory)
        venv = temporary / "python"
        python = venv / "bin" / "python"
        gems = temporary / "gems"
        env = {
            **os.environ,
            "GEM_HOME": str(gems),
            "PLAYWRIGHT_BROWSERS_PATH": str(temporary / "browser"),
            "TEMPLATE_BROWSER_TESTS": "1",
            "PATH": os.pathsep.join((str(gems / "bin"), os.environ["PATH"])),
        }
        jekyll = (root / "tools/docker/jekyll.version").read_text(encoding="utf-8").strip()
        stages = (
            ("Python environment", "venv", (sys.executable, "-m", "venv", venv)),
            ("Browser test tools", "pip", (python, "-m", "pip", "install", "playwright==1.56.0")),
            (
                "Install Chromium",
                "Playwright",
                (python, "-m", "playwright", "install", "--only-shell", "chromium"),
            ),
            ("Install Jekyll", "Ruby", ("gem", "install", "--no-document", "jekyll", "-v", jekyll)),
            (
                "Documentation browser checks",
                "Chromium",
                (
                    python,
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "tests",
                    "-p",
                    "test_build_catalog.py",
                ),
            ),
        )
        for stage, service, args in stages:
            command(root, root, stage, service, *args, env=env)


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

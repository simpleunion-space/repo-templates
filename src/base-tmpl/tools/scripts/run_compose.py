"""Run Compose and local profile tasks and record a Markdown report."""

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

SERVICE_ROLE = "io.repo-template.role"
SKIP = 77


def compose_plan(config):
    """Find services invoked directly and leave dependencies to Compose."""
    if not isinstance(config, dict) or not isinstance(config.get("services"), dict):
        raise TypeError("Compose configuration must contain a services mapping.")
    services = config["services"]
    if not services:
        raise ValueError("Compose configuration has no services.")
    roles = {}
    dependencies = {}
    for name, details in services.items():
        if not isinstance(details, dict) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
            raise ValueError(f"Invalid Compose service: {name}")
        labels = details.get("labels", {})
        if not isinstance(labels, dict):
            raise TypeError(f"Invalid labels for Compose service: {name}")
        if SERVICE_ROLE in labels:
            role = labels[SERVICE_ROLE]
            if role not in {"task", "helper"}:
                raise ValueError(f"Invalid {SERVICE_ROLE} for Compose service: {name}")
            roles[name] = role
        depends_on = details.get("depends_on", {})
        if isinstance(depends_on, list):
            depends_on = {dependency: {} for dependency in depends_on}
        if not isinstance(depends_on, dict):
            raise TypeError(f"Invalid dependencies for Compose service: {name}")
        for dependency, settings in depends_on.items():
            if not isinstance(dependency, str) or dependency not in services:
                raise ValueError(f"Unexpected Compose dependency: {dependency}")
            if not isinstance(settings, dict):
                raise TypeError(f"Invalid settings for Compose dependency: {dependency}")
        dependencies[name] = depends_on
    prerequisites = {dependency for entry in dependencies.values() for dependency in entry}
    tasks = (
        [service for service in services if roles.get(service) == "task"]
        if roles
        else [service for service in services if service not in prerequisites]
    )
    if not tasks:
        raise ValueError("No Compose task services were found.")
    if roles and any(task in prerequisites for task in tasks):
        raise ValueError(
            "A Compose task cannot also be a dependency. Mark the dependency as helper."
        )

    def task_dependencies(task):
        required, completed, visited = set(), set(), set()

        def collect(service):
            if service in visited:
                return
            visited.add(service)
            for dependency, settings in dependencies[service].items():
                if not settings.get("required", True):
                    continue
                required.add(dependency)
                if settings.get("condition") == "service_completed_successfully":
                    completed.add(dependency)
                collect(dependency)

        collect(task)
        return required, completed

    checks = {task: task_dependencies(task) for task in tasks}
    build_args = ["--with-dependencies", *tasks] if roles else []
    return checks, build_args, any(dependencies[task] for task in tasks)


def compose_status(command, env, *, cwd=None, timeout=None):
    result = subprocess.run(
        [*command, "ps", "--all", "--format", "json"],
        env=env,
        cwd=cwd,
        timeout=timeout,
        check=True,
        stdout=subprocess.PIPE,
    )
    output = result.stdout.strip()
    return (
        json.loads(output)
        if output.startswith(b"[")
        else [json.loads(line) for line in output.splitlines()]
    )


def inspect_dependencies(command, env, required, completed):
    """Reject failed helper containers and check that one-off helpers completed."""
    containers = compose_status(command, env)
    successful = set()
    for container in containers:
        service = container["Service"]
        if service not in required or container["State"] not in {"exited", "dead"}:
            continue
        code = container["ExitCode"]
        if code:
            raise ValueError(f"Compose helper {service} exited with code {code}.")
        successful.add(service)
    if missing := completed - successful:
        raise ValueError(
            "Compose helpers did not complete successfully: " + ", ".join(sorted(missing))
        )


def execute_tasks(command, checks, env, *, offline):
    reasons = []
    passed = False
    flags = ("--pull", "never") if offline else ()
    for service, (required, completed) in checks.items():
        result = subprocess.run([*command, "run", *flags, "--rm", service], env=env, check=False)
        if result.returncode == SKIP:
            if Path("tools/scripts/run_unit_tests.py").is_file() and service == "tests":
                reason = "No applicable project tests. Add tests or configure TESTS_COMPOSE_FILE."
            else:
                reason = f"Compose task {service} reported no applicable checks (exit {SKIP})."
            print(f"SKIP: {reason}")
            reasons.append(reason)
        else:
            result.check_returncode()
            passed = True
            reasons.append(f"Compose task {service} completed.")
        if required:
            inspect_dependencies(command, env, required, completed)
    return passed, reasons


def offline_override(command, config, env):
    """Keep the original image references and disable builds and pulls for every service."""
    services = config["services"]
    prefix = config.get("name", "repo-template")
    separator = "-"
    if any("build" in details and not details.get("image") for details in services.values()):
        variables = subprocess.run(
            [*command, "config", "--environment"],
            env=env,
            check=True,
            stdout=subprocess.PIPE,
        ).stdout.decode("utf-8")
        for line in variables.splitlines():
            key, _, value = line.partition("=")
            if key == "COMPOSE_COMPATIBILITY" and value.lower() in {"1", "t", "true"}:
                separator = "_"
    lines = ["services:"]
    for service, details in services.items():
        lines.extend((f"  {json.dumps(service)}:", "    pull_policy: never"))
        image = details.get("image")
        if "build" in details:
            lines.append("    build: !reset null")
            image = image or f"{prefix}{separator}{service}"
        if image:
            lines.append(f"    image: {json.dumps(image)}")
    return "\n".join(lines) + "\n"


def run_file(compose_file, env, *, build_images):
    command = ["docker", "compose", "-f", compose_file]
    result = subprocess.run(
        [*command, "config", "--format", "json"],
        env=env,
        check=True,
        stdout=subprocess.PIPE,
    )
    config = json.loads(result.stdout)
    checks, build_args, isolated = compose_plan(config)
    with ExitStack() as stack:
        if not build_images:
            scratch = Path(".tmp")
            scratch.mkdir(exist_ok=True)
            temporary = stack.enter_context(
                TemporaryDirectory(prefix="offline-compose-", dir=scratch)
            )
            override = Path(temporary).resolve() / "offline.yaml"
            override.write_text(offline_override(command, config, env), encoding="utf-8")
            command.extend(("-f", str(override)))
        if isolated:
            # Dependencies get a dedicated project so cleanup cannot stop another run or the local stack.
            project = config.get("name", "repo-template")[:32] + "-check-" + uuid4().hex[:12]
            command.extend(("-p", project))
        try:
            if build_images:
                subprocess.run([*command, "build", *build_args], env=env, check=True)
            return execute_tasks(command, checks, env, offline=not build_images)
        finally:
            if isolated:
                failed = sys.exc_info()[0] is not None
                flags = ("--rmi", "local") if build_images else ()
                try:
                    subprocess.run(
                        [*command, "down", *flags],
                        env=env,
                        check=True,
                    )
                except (OSError, subprocess.CalledProcessError) as exc:
                    if not failed:
                        raise
                    print(f"Compose cleanup failed: {exc}", file=sys.stderr)


def task_files(task):
    if task == "verify":
        extra = os.environ.get("VERIFY_EXTRA_COMPOSE_FILE")
        return ["tools/docker/verify.yaml", *([extra] if extra else [])]
    variable = f"{task.upper()}_COMPOSE_FILE"
    return [os.environ.get(variable) or f"tools/docker/{task}.yaml"]


def report_directory(task):
    parent = Path("reports") / task
    for directory in (parent.parent, parent):
        directory.mkdir(exist_ok=True)
        info = directory.lstat()
        attributes = getattr(info, "st_file_attributes", 0)
        if not stat.S_ISDIR(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Expected a real reports directory: {directory}")
    report = parent / uuid4().hex
    report.mkdir()
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("verify", "build", "tests"))
    task = parser.parse_args(argv).task
    files = task_files(task)
    has_native = Path(__file__).with_name("native_tasks.py").is_file()
    local = has_native and task != "verify"
    try:
        report_dir = report_directory(task)
    except (OSError, ValueError) as error:
        print(f"Cannot create a Markdown report under reports/{task}: {error}", file=sys.stderr)
        return 1

    code = 1
    passed = False
    inapplicable = False
    reasons = []
    try:
        env = os.environ.copy()
        if has_native:
            import native_tasks

        if (
            local
            and files == [f"tools/docker/{task}.yaml"]
            and not native_tasks.has_compose_tasks()
        ):
            files = []
        if task == "build":
            if files and not Path(files[0]).is_file():
                inapplicable = files[0] == "tools/docker/build.yaml"
                message = (
                    "Not applicable: this profile has no build artifact."
                    if inapplicable
                    else f"Build Compose file is missing: {files[0]}"
                )
                print(message, file=sys.stderr)
                reasons.append(message)
                code = 2
                return code
            configuration = env.get("CONFIG", "Debug")
            if configuration not in {"Debug", "Release"}:
                raise ValueError("CONFIG must be Debug or Release.")
            try:
                output = Path("builds").lstat()
            except FileNotFoundError:
                pass
            else:
                attributes = getattr(output, "st_file_attributes", 0)
                if (
                    not stat.S_ISDIR(output.st_mode)
                    or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise ValueError("Build output must be a real directory: builds")
            env["TEMPLATE_BUILD_CONFIGURATION"] = configuration
            env["TEMPLATE_BUILD_OUTPUT"] = "builds"
        verify_build = env.get("VERIFY_BUILD", "1")
        if task == "verify" and verify_build not in {"0", "1"}:
            raise ValueError("VERIFY_BUILD must be 0 or 1.")
        build_images = task != "verify" or verify_build == "1"
        compose_env = native_tasks.compose_environment(env) if has_native else env
        for compose_file in files:
            file_passed, file_reasons = run_file(
                compose_file, compose_env, build_images=build_images
            )
            passed = passed or file_passed
            reasons.extend(file_reasons)
        if local:
            reasons.extend(native_tasks.run(task, env, run_id=report_dir.name))
            passed = True
        code = 0
    except subprocess.CalledProcessError as exc:
        print(f"Task failed: {exc}", file=sys.stderr)
        reasons.append(f"Command failed with exit code {exc.returncode}.")
        code = exc.returncode if exc.returncode > 0 else 128 - exc.returncode
    except (KeyError, OSError, TypeError, ValueError) as exc:
        print(f"Task failed: {exc}", file=sys.stderr)
        reasons.append(str(exc))
    except KeyboardInterrupt:
        code = 130
    finally:
        status = "SKIP" if inapplicable else "FAIL" if code else "PASS" if passed else "SKIP"
        notes = "".join(f"\n- {reason}" for reason in reasons)
        try:
            (report_dir / "report.md").write_text(
                f"# {task}\n\nStatus: **{status}**\n\nExit code: {code}\n{notes}\n",
                encoding="utf-8",
            )
        except OSError as error:
            print(f"{task}: {status}; cannot write Markdown report: {error}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

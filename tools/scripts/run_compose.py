"""Run repository checks or builds in Compose and record a Markdown report."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


def compose_services(config):
    """Find services invoked directly and leave dependencies to Compose."""
    if not isinstance(config, dict) or not isinstance(config.get("services"), dict):
        raise TypeError("Compose configuration must contain a services mapping.")
    services = config["services"]
    if not services:
        raise ValueError("Compose configuration has no services.")
    prerequisites = set()
    for name, details in services.items():
        if not isinstance(details, dict) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
            raise ValueError(f"Invalid Compose service: {name}")
        dependencies = details.get("depends_on", {})
        if not isinstance(dependencies, (dict, list)):
            raise TypeError(f"Invalid dependencies for Compose service: {name}")
        for dependency in dependencies:
            if not isinstance(dependency, str) or dependency not in services:
                raise ValueError(f"Unexpected Compose dependency: {dependency}")
            prerequisites.add(dependency)
    roots = [service for service in services if service not in prerequisites]
    if not roots:
        raise ValueError("No independent Compose services were found.")
    return roots


def run_file(compose_file, env, *, build_images):
    command = ["docker", "compose", "-f", compose_file]
    result = subprocess.run(
        [*command, "config", "--format", "json"],
        env=env,
        check=True,
        stdout=subprocess.PIPE,
    )
    config = json.loads(result.stdout)
    services = compose_services(config)
    if build_images:
        subprocess.run([*command, "build"], env=env, check=True)
    service_environment = None
    if build_images and Path(__file__).with_name("compose_environment.py").is_file():
        from compose_environment import for_service

        service_environment = for_service
    for service in services:
        variables = (
            service_environment(config["services"][service], env) if service_environment else {}
        )
        flags = [part for name in variables for part in ("-e", name)]
        subprocess.run(
            [*command, "run", "--rm", *flags, service], env={**env, **variables}, check=True
        )


def task_files(task):
    if task == "verify":
        extra = os.environ.get("VERIFY_EXTRA_COMPOSE_FILE")
        return ["tools/docker/verify.yaml", *([extra] if extra else [])]
    variable = f"{task.upper()}_COMPOSE_FILE"
    return [os.environ.get(variable) or f"tools/docker/{task}.yaml"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("verify", "build", "tests"))
    task = parser.parse_args(argv).task
    files = task_files(task)
    if task == "build" and not Path(files[0]).is_file():
        message = (
            "Not applicable: this profile has no build artifact."
            if files[0] == "tools/docker/build.yaml"
            else f"Build Compose file is missing: {files[0]}"
        )
        print(message, file=sys.stderr)
        return 2

    report_dir = Path("reports") / task / uuid4().hex
    report_dir.mkdir(parents=True)

    code = 1
    try:
        env = os.environ.copy()
        if task == "build":
            configuration = env.get("CONFIG", "Debug")
            if configuration not in {"Debug", "Release"}:
                raise ValueError("CONFIG must be Debug or Release.")
            env["TEMPLATE_BUILD_CONFIGURATION"] = configuration
            env["TEMPLATE_BUILD_OUTPUT"] = "builds"
        for compose_file in files:
            run_file(compose_file, env, build_images=task != "verify")
        code = 0
    except subprocess.CalledProcessError as exc:
        print(f"Compose failed: {exc}", file=sys.stderr)
        code = exc.returncode if exc.returncode > 0 else 128 - exc.returncode
    except (OSError, TypeError, ValueError) as exc:
        print(f"Compose failed: {exc}", file=sys.stderr)
    except KeyboardInterrupt:
        code = 130
    finally:
        status = "PASS" if code == 0 else "FAIL"
        (report_dir / "report.md").write_text(
            f"# {task}\n\nStatus: **{status}**\n\nExit code: {code}\n",
            encoding="utf-8",
        )
    return code


if __name__ == "__main__":
    raise SystemExit(main())

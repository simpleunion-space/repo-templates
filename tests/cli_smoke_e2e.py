"""Reproducible Docker checks against a disposable generated CLI under staging/.tmp."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main_hits(report, module):
    root = ET.parse(report).getroot()
    return sum(
        int(point.get("vc", "0"))
        for item in root.findall("./Modules/Module")
        if item.findtext("ModuleName") == module
        for method in item.findall(".//Method")
        if "::Main(" in (method.findtext("Name") or "")
        for point in method.findall("./SequencePoints/SequencePoint")
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--project", required=True, help="disposable generated repository inside staging/.tmp"
    )
    parser.add_argument("--compose-project", default="si_cli_cov")
    parser.add_argument("--offline-nuget", action="store_true", help="use project .tmp/nuget cache")
    args = parser.parse_args()
    project = Path(args.project).resolve(strict=True)
    if not project.is_relative_to((ROOT / "builds/tmp/tests").resolve()):
        raise ValueError("fixture must be inside this staging directory's .tmp")
    generation = json.loads((project / "templates.json").read_text(encoding="utf-8"))["generation"]
    if generation["mode"] == "profiles" and "net-cliapp" in generation["profiles"]:
        modules = [f"{generation['name']}.CliApp"]
    elif generation["mode"] == "components":
        modules = [
            item["name"] for item in generation["components"] if item["profile"] == "net-cliapp"
        ]
    else:
        modules = []
    if not modules:
        raise ValueError("expected at least one generated CLI project")
    program = project / "src" / modules[-1] / "Program.cs"
    smoke = project / "tools/coverage/cli_smoke.py"
    program_original = program.read_bytes()
    smoke_original = smoke.read_bytes()
    scratch = ROOT / "builds/tmp/tests" / "cli-smoke-e2e"
    scratch.mkdir(parents=True, exist_ok=True)
    logs = Path(tempfile.mkdtemp(prefix="run-", dir=scratch))
    env = dict(os.environ, COMPOSE_PROJECT_NAME=args.compose_project)
    existing = subprocess.run(
        [
            "docker",
            "ps",
            "-aq",
            "--filter",
            f"label=com.docker.compose.project={args.compose_project}",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if existing.returncode != 0 or existing.stdout.strip():
        raise ValueError(
            "Docker is unavailable or the selected Compose project already has containers"
        )
    network = subprocess.run(
        ["docker", "network", "inspect", f"{args.compose_project}_default"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
        check=False,
    )
    if network.returncode == 0:
        raise ValueError(
            "selected Compose project network already exists; use a dedicated project name"
        )

    def run(label, success, marker, extra=()):
        before = set((project / ".tmp").glob("coverage-net-*"))
        command = ["docker", "compose", "-f", "tools/docker/tests.yaml", "run", "--rm"]
        if args.offline_nuget:
            command += ["-e", "NUGET_PACKAGES=/workspace/.tmp/nuget"]
        command += list(extra) + ["tests"]
        result = subprocess.run(
            command,
            cwd=project,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
            check=False,
        )
        (logs / f"{label}.log").write_text(result.stdout, encoding="utf-8")
        created = set((project / ".tmp").glob("coverage-net-*")) - before
        if (result.returncode == 0) != success or marker not in result.stdout or len(created) != 1:
            raise AssertionError(f"{label}: unexpected result; see {logs / (label + '.log')}")
        print(
            f"{label}: {'PASS' if success else 'expected failure'}; exit={result.returncode}",
            flush=True,
        )
        return created.pop()

    try:
        run_dir = run("success", True, "PASS")
        test_reports = list(run_dir.glob("test-*/**/coverage.opencover.xml"))
        for index, module in enumerate(modules):
            smoke_report = run_dir / f"smoke-cli-{index}/coverage.opencover.xml"
            if (
                not test_reports
                or any(main_hits(report, module) for report in test_reports)
                or main_hits(smoke_report, module) <= 0
            ):
                raise AssertionError(
                    f"CLI Main for {module} was not evidenced by its smoke process"
                )
        run(
            "missing-coverlet",
            False,
            "Coverlet Console is unavailable",
            ("-e", "TEMPLATE_COVERLET=/nonexistent/coverlet"),
        )
        original_text = program_original.decode("utf-8")
        needle = "        Console.WriteLine(CreateMessage());"
        if needle not in original_text:
            raise ValueError("unexpected CLI source; refusing mutation")
        program.write_text(
            original_text.replace(needle, '        Console.WriteLine("INTENTIONAL_MISMATCH");'),
            encoding="utf-8",
            newline="\n",
        )
        run("wrong-output", False, "output did not match")
        program.write_text(
            original_text.replace(needle, needle + "\n        Environment.ExitCode = 17;"),
            encoding="utf-8",
            newline="\n",
        )
        run("nonzero-cli", False, "instrumented CLI failed")
        program.write_bytes(program_original)
        smoke.unlink()
        run("missing-smoke", False, "required CLI smoke collector is missing")
    finally:
        program.write_bytes(program_original)
        smoke.write_bytes(smoke_original)
        subprocess.run(
            ["docker", "compose", "-f", "tools/docker/tests.yaml", "down"],
            cwd=project,
            env=env,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    print(f"Logs: {logs}")


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError, ValueError, subprocess.TimeoutExpired, ET.ParseError) as exc:
        print(f"CLI smoke integration verification failed: {exc}", file=sys.stderr)
        sys.exit(1)

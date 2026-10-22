"""Activate Unity Personal, run one Editor task, and return the license."""

import argparse
import base64
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from unity_project import editor_command

LICENSE_KEYS = ("UNITY_LICENSE", "UNITY_EMAIL", "UNITY_PASSWORD")
LICENSE_TIMEOUT = 180


def credentials(env):
    if any(not env.get(key, "").strip() for key in LICENSE_KEYS):
        raise ValueError("Unity Personal requires UNITY_LICENSE, UNITY_EMAIL, and UNITY_PASSWORD.")
    contents, email, password = (env[key] for key in LICENSE_KEYS)
    try:
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", contents, re.IGNORECASE):
            raise ValueError
        root = ET.fromstring(contents)
        [value] = [node.attrib["Value"] for node in root.iter("DeveloperData")]
        decoded = base64.b64decode(value, validate=True).decode("ascii")
        [token] = re.findall(
            r"(?<![A-Z0-9])[A-Z0-9]{2}(?:-[A-Z0-9]{4}){5}(?![A-Z0-9-])",
            decoded,
            re.IGNORECASE,
        )
    except (ET.ParseError, KeyError, ValueError):
        raise ValueError("Invalid Unity Personal ULF: missing or malformed DeveloperData.") from None
    return contents, email, password, token


def license_command(command):
    return subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", timeout=LICENSE_TIMEOUT, check=False,
    )


def activate(project, email, password, token):
    result = license_command([
        *editor_command(), "-nographics", "-quit", "-projectPath", str(project),
        "-logFile", "/dev/stdout", "-serial", token, "-username", email, "-password", password,
    ])
    if result.returncode or re.search(
        r"No (?:valid Unity Editor license|seat available|license activation found)", result.stdout,
        re.IGNORECASE,
    ):
        raise ValueError(f"Unity Personal activation failed (Editor exit {result.returncode}).")


def release(project, email, password):
    client = (
        Path(os.environ.get("UNITY_PATH", "/opt/unity"))
        / "Editor/Data/Resources/Licensing/Client/Unity.Licensing.Client"
    )
    if client.is_file() and "--return-ulf" in license_command([str(client), "--help"]).stdout:
        result = license_command([str(client), "--return-ulf"])
        if "ulf license file not found" not in result.stdout.lower():
            return license_return_status(result)
    return license_return_status(license_command([
        *editor_command(), "-nographics", "-quit", "-projectPath", str(project),
        "-logFile", "/dev/stdout", "-returnlicense", "-username", email, "-password", password,
    ]))


def license_return_status(result):
    if re.search(
        r"Successfully returned ULF license|Successfully returned the entitlement license|"
        r"License has been returned", result.stdout, re.IGNORECASE,
    ):
        return 0
    return result.returncode


def sanitized(text, secrets):
    for value in sorted(secrets, key=len, reverse=True):
        text = text.replace(value, "[redacted]")
    return "\n".join(
        "[redacted]" if re.search(
            r"\b(?:DeveloperData|UNITY_LICENSE|UNITY_PASSWORD)\b|(?:^|\s)-(?:serial|password|username)\b",
            line, re.IGNORECASE,
        ) else line
        for line in text.split("\n")
    )


def run_task(script, private_log, output_log, secrets):
    env = {key: value for key, value in os.environ.items() if key not in LICENSE_KEYS}
    env["UNITY_EDITOR_LOG"] = str(private_log)
    result = subprocess.run(
        [sys.executable, str(script)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", check=False,
    )
    print(sanitized(result.stdout, secrets), end="")
    if private_log.is_file():
        output_log.write_text(
            sanitized(private_log.read_text(encoding="utf-8", errors="replace"), secrets),
            encoding="utf-8",
        )
    return result.returncode if result.returncode >= 0 else 128 - result.returncode


def isolated_machine_id():
    if not Path("/.dockerenv").is_file():
        raise ValueError("Run Unity Personal activation in the generated Compose container.")
    # GameCI assigns each disposable Personal runner its own machine identity.
    machine_id = Path("/etc/machine-id")
    machine_id.write_text(uuid4().hex + "\n", encoding="ascii")
    dbus_id = Path("/var/lib/dbus/machine-id")
    if dbus_id.resolve() != machine_id:
        dbus_id.parent.mkdir(parents=True, exist_ok=True)
        dbus_id.unlink(missing_ok=True)
        dbus_id.symlink_to(machine_id)


def main(argv=None, *, root=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("build", "tests"))
    parser.add_argument("project")
    parser.add_argument("script", type=Path)
    args = parser.parse_args(argv)
    folder, log_name = (
        ("unity-build", "unity-build.log") if args.task == "build" else ("unity", "editor.log")
    )
    output_log = (root or Path.cwd()) / ".tmp" / folder / args.project / log_name
    try:
        secrets = credentials(os.environ)
        _, email, password, token = secrets
        isolated_machine_id()
        output_log.parent.mkdir(parents=True, exist_ok=True)
        output_log.unlink(missing_ok=True)
        with TemporaryDirectory(prefix="unity-personal-") as temp:
            scratch = Path(temp)
            project = scratch / "activation"
            for name in ("Assets", "Packages", "ProjectSettings"):
                (project / name).mkdir(parents=True, exist_ok=True)
            (project / "Packages/manifest.json").write_text('{"dependencies": {}}', encoding="utf-8")
            activate(project, email, password, token)
            print("Unity Personal activation succeeded.", flush=True)
            cleanup_code = 1
            try:
                code = run_task(args.script, scratch / "editor.log", output_log, secrets)
            finally:
                try:
                    cleanup_code = release(project, email, password)
                except (OSError, subprocess.TimeoutExpired):
                    pass
                if cleanup_code:
                    print("Unity Personal license return failed.", file=sys.stderr)
                else:
                    print("Unity Personal license returned.")
            return code or (1 if cleanup_code else 0)
    except ValueError as error:
        print(error, file=sys.stderr)
    except (OSError, subprocess.TimeoutExpired):
        print("Could not complete Unity activation or run the Editor task.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

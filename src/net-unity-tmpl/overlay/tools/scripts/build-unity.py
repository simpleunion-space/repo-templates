"""Run the Unity Editor to build the chosen platform into builds/."""

import os
import re
import subprocess
from pathlib import Path

from unity_project import editor_command, staged_project


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    target = os.environ.get("UNITY_BUILD_TARGET", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", target):
        raise SystemExit("Set UNITY_BUILD_TARGET to a Unity build target.")
    project = "{{PRJ_NAME}}"
    root = Path.cwd()
    log_dir = root / ".tmp" / "unity-build" / project
    log = Path(os.environ.get("UNITY_EDITOR_LOG", log_dir / "unity-build.log"))
    log.parent.mkdir(parents=True, exist_ok=True)
    output_dir = root / os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds")
    filename = f"{project}.x86_64" if target.lower() in {"linux64", "standalonelinux64"} else project
    output = output_dir / project / configuration.lower() / target / filename
    with staged_project(root / "src" / project) as copy:
        return subprocess.run(
            [
                *editor_command(),
                "-nographics",
                "-quit",
                "-projectPath",
                str(copy),
                "-buildTarget",
                target,
                "-executeMethod",
                f"{project}.Editor.TemplateBuild.Build",
                "-logFile",
                str(log),
            ],
            env={
                **os.environ,
                "TEMPLATE_BUILD_CONFIGURATION": configuration,
                "UNITY_BUILD_OUTPUT": str(output),
            },
            check=False,
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())

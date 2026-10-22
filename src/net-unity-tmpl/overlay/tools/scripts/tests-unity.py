"""Run Unity EditMode tests on an isolated project copy and validate the fresh XML."""

import json
import os
import subprocess
import sys
from pathlib import Path

from unity_project import editor_command, staged_project


def main():
    project = "{{PRJ_NAME}}"
    root = Path.cwd()
    settings = json.loads(
        (root / "tests" / project / "unity-runner.json").read_text(encoding="utf-8")
    )
    platform = settings.get("platform")
    if not isinstance(platform, str) or not platform.strip():
        raise SystemExit("Unity test platform must be specified in unity-runner.json.")
    output_dir = (root / os.environ.get("UNITY_RESULTS_ROOT", ".tmp/unity") / project).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    results = output_dir / "results.xml"
    log = Path(os.environ.get("UNITY_EDITOR_LOG", output_dir / "editor.log"))
    results.unlink(missing_ok=True)
    log.unlink(missing_ok=True)
    with staged_project(root / "src" / project) as copy:
        editor = subprocess.run(
            [
                *editor_command(),
                "-nographics",
                "-projectPath",
                str(copy),
                "-runTests",
                "-testPlatform",
                platform,
                "-testResults",
                str(results),
                "-logFile",
                str(log),
            ],
            check=False,
        )
        if editor.returncode:
            return editor.returncode
    return subprocess.run(
        [sys.executable, "tools/scripts/verify-unity-results.py", str(results)],
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())

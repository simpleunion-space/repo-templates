"""Build wheels and source distributions for the selected Python components."""

import os
import subprocess
import sys
from pathlib import Path

from build_output import staged_build


def build_distributions(project, output):
    subprocess.run(
        [sys.executable, "-m", "build", str(project), "--outdir", str(output)],
        check=True,
    )


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    projects = sorted(path for path in Path("src").glob("*/pyproject.toml") if path.is_file())
    if not projects:
        print("No Python components were selected.")
        return 77
    for project in projects:
        output = (
            Path(os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds"))
            / project.parent.name
            / configuration.lower()
        )
        with staged_build(output) as staging:
            build_distributions(project.parent, staging)


if __name__ == "__main__":
    raise SystemExit(main())

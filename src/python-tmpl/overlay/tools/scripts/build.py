"""Build wheels and source distributions for the selected Python components."""

import os
import subprocess
import sys
from pathlib import Path


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    projects = sorted(path for path in Path("src").glob("*/pyproject.toml") if path.is_file())
    if not projects:
        print("No Python components were selected.")
    for project in projects:
        output = (
            Path(os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds"))
            / project.parent.name
            / configuration.lower()
        )
        output.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [sys.executable, "-m", "build", str(project.parent), "--outdir", str(output)],
            check=True,
        )


if __name__ == "__main__":
    main()

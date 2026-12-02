"""Build and install local catalog and Jekyll artifacts."""

import os
import subprocess
import sys
from pathlib import Path

if __package__:
    from .build_output import build_directory, staged_outputs
else:
    from build_output import build_directory, staged_outputs

COMPONENTS = ("catalog", "site")


def build_destinations(output, configuration):
    """Validate both public paths before moving either previous artifact."""
    build_directory(output)
    destinations = {}
    for component in COMPONENTS:
        parent = output / component
        build_directory(parent)
        destination = parent / configuration.lower()
        if destination.exists() or destination.is_symlink() or destination.is_junction():
            build_directory(destination)
        destinations[component] = destination
    return destinations


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise ValueError("Unsupported build configuration")
    output = Path.cwd().resolve() / "builds"
    destinations = build_destinations(output, configuration)
    with staged_outputs(output / f".catalog-{configuration.lower()}.build", destinations) as stage:
        subprocess.run(
            [sys.executable, "-m", "tools.build_catalog", "--output-dir", stage / "catalog"],
            check=True,
        )
        subprocess.run(
            [
                "jekyll",
                "build",
                "--disable-disk-cache",
                "--source",
                "docs",
                "--destination",
                stage / "site",
            ],
            check=True,
        )
    print("Built local catalog and Pages artifacts in builds/.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

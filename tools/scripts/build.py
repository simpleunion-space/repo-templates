"""Build and install local catalog and Jekyll artifacts."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise ValueError("Unsupported build configuration")
    root = Path.cwd().resolve()
    with tempfile.TemporaryDirectory(prefix="catalog-build-") as directory:
        stage = Path(directory)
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
        for component in ("catalog", "site"):
            destination = root / "builds" / component / configuration.lower()
            if not destination.resolve().is_relative_to(root) or destination.is_symlink():
                raise ValueError(f"Invalid build destination: {destination}")
            if destination.exists():
                shutil.rmtree(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(stage / component, destination)
    print("Built local catalog and Pages artifacts in builds/.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

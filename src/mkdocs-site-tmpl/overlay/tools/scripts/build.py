"""Run a strict MkDocs build and place the site in the selected configuration directory."""

import os
import subprocess
import sys
from pathlib import Path

from build_output import staged_build


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    output = (
        Path(os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds")) / "site" / configuration.lower()
    )
    with staged_build(output) as staging:
        subprocess.run(
            [sys.executable, "-m", "mkdocs", "build", "--strict", "--site-dir", str(staging)],
            check=True,
        )


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode) from None

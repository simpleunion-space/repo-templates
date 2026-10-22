"""Run a strict MkDocs build and place the site in the selected configuration directory."""

import os
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    output = (
        Path(os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds")) / "site" / configuration.lower()
    )
    raise SystemExit(
        subprocess.run(
            [sys.executable, "-m", "mkdocs", "build", "--strict", "--site-dir", str(output)],
            check=False,
        ).returncode
    )

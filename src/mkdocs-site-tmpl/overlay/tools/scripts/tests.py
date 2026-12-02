"""Build MkDocs in isolation and check its navigation and public URLs with unittest."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from run_unit_tests import run_project_tests

if __name__ == "__main__":
    Path(".tmp").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=".tmp", prefix="mkdocs-tests-") as temporary:
        site = Path(temporary).resolve() / "site"
        subprocess.run(
            [sys.executable, "-m", "mkdocs", "build", "--strict", "--site-dir", str(site)],
            check=True,
        )
        if not run_project_tests(env={**os.environ, "TEMPLATE_MKDOCS_TEST_SITE": str(site)}):
            raise SystemExit("No MkDocs site tests found under tests.")

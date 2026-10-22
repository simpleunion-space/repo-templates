"""Build MkDocs in an isolated directory and test its navigation and public URLs."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    Path(".tmp").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=".tmp", prefix="mkdocs-tests-") as temporary:
        site = Path(temporary).resolve() / "site"
        subprocess.run(
            [sys.executable, "-m", "mkdocs", "build", "--strict", "--site-dir", str(site)],
            check=True,
        )
        raise SystemExit(
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "unittest",
                    "discover",
                    "--start-directory",
                    "tests",
                    "--pattern",
                    "test_*.py",
                ],
                env={**os.environ, "TEMPLATE_MKDOCS_TEST_SITE": str(site)},
                check=False,
            ).returncode
        )

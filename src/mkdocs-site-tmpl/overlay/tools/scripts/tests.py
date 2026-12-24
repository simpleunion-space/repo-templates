"""Build MkDocs in isolation and check its navigation and public URLs with unittest."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from build import build_site
from run_unit_tests import run_project_tests

if __name__ == "__main__":
    Path(".tmp").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=".tmp", prefix="mkdocs-tests-") as temporary:
        site = Path(temporary).resolve() / "site"
        build_site(site)
        if not run_project_tests(env={**os.environ, "TEMPLATE_MKDOCS_TEST_SITE": str(site)}):
            raise SystemExit("No MkDocs site tests found under tests.")

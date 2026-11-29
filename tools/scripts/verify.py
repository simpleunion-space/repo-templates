"""Validate the common layout and files specific to the template catalog."""

import subprocess
import sys
from pathlib import Path

from verify_template import verify


def main():
    verify(catalog=True)
    for name in (".github", ".github/workflows", "docs", "src/base-tmpl"):
        if not Path(name).is_dir():
            raise ValueError(f"Required catalog directory is missing: {name}")
    for name in (
        ".yamllint",
        ".github/workflows/release.yaml",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".gitverse/workflows/release.yaml",
        "CHANGELOG.md",
        "CHANGELOG_EN.md",
        "docs/_config.yml",
        "docs/_data/navigation.yml",
        "docs/_includes/site-menu.html",
        "docs/_layouts/default.html",
        "docs/assets/docs.css",
        "docs/assets/theme.js",
        "docs/changelog.md",
        "docs/changelog_EN.md",
        "docs/issue-templates/Bug.md",
        "docs/issue-templates/Feature.md",
        "docs/template-adoption.md",
        "docs/template-adoption_EN.md",
        "docs/root-coverage.md",
        "docs/root-coverage_EN.md",
        "maintainers/github.md",
        "maintainers/github_EN.md",
        "maintainers/hosting.md",
        "maintainers/hosting_EN.md",
        "maintainers/releases.md",
        "maintainers/releases_EN.md",
        "tools/generators/generate_repository.py",
        "tools/generators/update_repository.py",
        "tools/generators/adoption_manifest.py",
        "tests/test_adoption_manifest.py",
        "tools/scripts/check_root_coverage.py",
        "tools/scripts/release_publish.py",
        "tools/scripts/release_workflow.py",
        "tests/test_root_coverage.py",
        "tests/test_templates.py",
        "tests/test_build_catalog.py",
        "tools/build_catalog.py",
        "tools/docker/jekyll.version",
    ):
        if not Path(name).is_file():
            raise ValueError(f"Required catalog file is missing: {name}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

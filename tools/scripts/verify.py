"""Validate the common layout and files specific to the template catalog."""

import subprocess
import sys
from pathlib import Path

if __package__:
    from .template_receipt import version
    from .verify_template import verify
else:
    from template_receipt import version
    from verify_template import verify


def main():
    verify(catalog=True)
    version(Path("VERSION").read_text(encoding="utf-8").strip())
    for name in (".github", "docs", "src/base-tmpl"):
        if not Path(name).is_dir():
            raise ValueError(f"Required catalog directory is missing: {name}")
    for name in (
        ".yamllint",
        ".github/PULL_REQUEST_TEMPLATE.md",
        "CHANGELOG.md",
        "CHANGELOG_EN.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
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
        "tools/generators/generate_repository.py",
        "tools/generators/generate_all.py",
        "tools/generators/profile_sets.py",
        "tools/generators/update_repository.py",
        "tools/checks/check_root_coverage.py",
        "tools/release/release_publish.py",
        "tools/release/release_workflow.py",
        "tools/release/release_config.py",
        "tools/release/release_pages.py",
        "tools/release/release_verify.py",
        "tools/checks/check_progress.py",
        "tests/test_root_coverage.py",
        "tests/test_templates.py",
        "tests/test_build_catalog.py",
        "tools/build_catalog.py",
        "tools/scripts/build_output.py",
        "tools/checks/ci_checks.py",
        "tools/checks/profile_matrix.py",
        "tools/docker/jekyll.version",
        "tools/docker/release-archive.version",
        "tools/docker/release-checks.yaml",
        "tools/docker/Dockerfile.browser",
    ):
        if not Path(name).is_file():
            raise ValueError(f"Required catalog file is missing: {name}")
    for folder in (".github/workflows", ".gitverse/workflows"):
        if any(Path(folder).glob("*.y*ml")):
            raise ValueError(f"Cloud workflows are not part of local publication: {folder}")
    if Path("tools/docker/release-archive.version").read_text(encoding="ascii").strip() != "4":
        raise ValueError("Current release archive format must be 4")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

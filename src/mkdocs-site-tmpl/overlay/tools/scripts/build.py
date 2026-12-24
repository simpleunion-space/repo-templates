"""Run a strict MkDocs build and place the site in the selected configuration directory."""

import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from build_inputs import copy_inputs, verify_artifact_tree
from build_output import staged_build
from mkdocs.commands.build import build as mkdocs_build
from mkdocs.config import load_config
from mkdocs.exceptions import Abort
from template_paths import checked_path


def build_site(output):
    root = Path.cwd()
    scratch = checked_path(root, (".tmp",))
    scratch.mkdir(exist_ok=True)
    logger = logging.getLogger("mkdocs")
    original_level = logger.level
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s - %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        config = load_config(
            config_file=str(root / "mkdocs.yml"),
            site_dir=str(output.resolve()),
            strict=True,
        )
        with TemporaryDirectory(prefix="mkdocs-input-", dir=scratch) as temporary:
            source = Path(temporary).resolve() / "docs"
            copy_inputs(Path(config.docs_dir), source)
            config.docs_dir = str(source)
            mkdocs_build(config)
            verify_artifact_tree(output)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(original_level)


def main():
    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise SystemExit(f"Unsupported build configuration: {configuration}")
    output = (
        Path(os.environ.get("TEMPLATE_BUILD_OUTPUT", "builds")) / "site" / configuration.lower()
    )
    with staged_build(output) as staging:
        build_site(staging)


if __name__ == "__main__":
    try:
        main()
    except (Abort, OSError, ValueError) as error:
        raise SystemExit(str(error)) from None

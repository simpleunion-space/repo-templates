"""Check the template contract and required MkDocs source and runtime files."""

from pathlib import Path

from verify_template import verify

if __name__ == "__main__":
    verify()
    for name in (
        "mkdocs.yml",
        "requirements.txt",
        "src/site/index.md",
        "src/site/index_EN.md",
        "tests/test_site.py",
        "tools/docker/compose.yaml",
    ):
        if not Path(name).is_file():
            raise SystemExit(f"Required MkDocs file is missing: {name}")

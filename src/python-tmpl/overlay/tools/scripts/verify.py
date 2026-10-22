"""Verify the template contract and the test directories of Python components."""

from pathlib import Path

from verify_template import verify

if __name__ == "__main__":
    verify()
    for project in sorted(Path("src").glob("*/pyproject.toml")):
        if project.is_file() and not (Path("tests") / project.parent.name).is_dir():
            raise SystemExit(f"Python component is missing tests: {project.parent.name}")

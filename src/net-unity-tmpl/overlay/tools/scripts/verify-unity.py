"""Check the template contract and the generated Unity project directories."""

from pathlib import Path

from verify_template import verify

if __name__ == "__main__":
    verify()
    root = Path("src/{{PRJ_NAME}}")
    for name in ("Assets", "Packages", "ProjectSettings"):
        if not (root / name).is_dir():
            raise SystemExit(f"Required Unity directory is missing: {root / name}")

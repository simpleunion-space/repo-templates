"""Check the template contract and the generated Salt directory layout."""

from pathlib import Path

from verify_template import verify

if __name__ == "__main__":
    verify()
    for name in ("src/states", "src/pillar"):
        if not Path(name).is_dir():
            raise SystemExit(f"Required Salt directory is missing: {name}")
    if not Path(".salt-lint").is_file():
        raise SystemExit("Required Salt file is missing: .salt-lint")

"""Check the template contract, solution, and shared .NET configuration."""

from pathlib import Path

from verify_template import verify

if __name__ == "__main__":
    verify()
    for name in (
        "{{PRJ_NAME}}.slnx",
        "Directory.Build.props",
        "Directory.Packages.props",
        "global.json",
    ):
        if not Path(name).is_file():
            raise SystemExit(f"Required .NET file is missing: {name}")

"""Install a Python application and an optional local library in its runtime image."""

import argparse
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("library", type=Path, nargs="?")
    args = parser.parse_args()
    command = [sys.executable, "-m", "pip", "install", "--no-cache-dir", "--editable"]
    if args.library and (args.library / "pyproject.toml").is_file():
        subprocess.run([*command, str(args.library)], check=True)
    subprocess.run([*command, str(args.app)], check=True)


if __name__ == "__main__":
    main()

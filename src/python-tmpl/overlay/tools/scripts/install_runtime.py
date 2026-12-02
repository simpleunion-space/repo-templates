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
    projects = [str(args.app)]
    if args.library:
        projects.append(str(args.library))
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--no-cache-dir", *projects],
        check=True,
    )


if __name__ == "__main__":
    main()

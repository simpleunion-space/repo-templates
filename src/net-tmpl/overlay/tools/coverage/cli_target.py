"""Record the smoke process and replace it with the exact instrumented CLI."""
import json
import os
from pathlib import Path
import sys


def main():
    run_dir = Path(os.environ["TEMPLATE_CLI_STAGE"]).resolve(strict=True)
    target = Path(os.environ["TEMPLATE_CLI_DLL"]).resolve(strict=True)
    dotnet = Path(os.environ["TEMPLATE_CLI_DOTNET"]).resolve(strict=True)
    if not target.is_relative_to(run_dir / "runtime") or target.suffix != ".dll":
        raise ValueError("unexpected instrumented CLI path")
    marker = run_dir / "target.json"
    with marker.open("x", encoding="utf-8") as stream:
        json.dump({"pid": os.getpid(), "assembly": str(target), "dotnet": str(dotnet)}, stream)
    os.execv(str(dotnet), [str(dotnet), str(target)])


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError) as exc:
        print(f"CLI target failed: {exc}", file=sys.stderr)
        sys.exit(125)

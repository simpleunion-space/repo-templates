"""Build an isolated .NET test image with Coverlet from a local NuGet package."""

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "coverlet.console.6.0.4.nupkg"

DOCKERFILE = """\
FROM mcr.microsoft.com/dotnet/sdk:10.0-noble
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3=3.12.3-0ubuntu2.1 git=1:2.43.0-1ubuntu7.5 && rm -rf /var/lib/apt/lists/*
COPY feed /opt/coverlet-feed
COPY NuGet.Config /opt/coverlet-feed/NuGet.Config
RUN dotnet tool install coverlet.console --tool-path /opt/coverage-tools --version 6.0.4 --configfile /opt/coverlet-feed/NuGet.Config
"""
NUGET_CONFIG = """\
<?xml version="1.0" encoding="utf-8"?>
<configuration><packageSources><clear/><add key="local" value="/opt/coverlet-feed"/></packageSources></configuration>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverlet-package", type=Path, required=True)
    parser.add_argument("--image", default="si_cli_cov-tests:latest")
    args = parser.parse_args()
    package = args.coverlet_package
    if package.name != PACKAGE or not package.is_file():
        parser.error(f"provide {PACKAGE}")
    scratch = ROOT / "builds/tmp/tests"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cli-offline-image-", dir=scratch) as temporary:
        context = Path(temporary)
        feed = context / "feed"
        feed.mkdir()
        shutil.copyfile(package, feed / PACKAGE)
        (context / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
        (context / "NuGet.Config").write_text(NUGET_CONFIG, encoding="utf-8")
        return subprocess.run(
            ["docker", "build", "--tag", args.image, str(context)], check=False
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())

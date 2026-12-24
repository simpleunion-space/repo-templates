"""Build and install local catalog and Jekyll artifacts."""

import os
import subprocess
import sys
from pathlib import Path

if __package__:
    from .build_output import build_directory
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tools.scripts.build_output import build_directory

COMPONENTS = ("catalog", "site")


def build_from_make(root):
    """Select files using host Git, including when a container cannot see worktree metadata."""
    from tools.build_catalog import catalog_paths, validate_catalog
    from tools.release.release_config import without_publication_credentials
    from tools.scripts.layout import migrate, session_directory
    from tools.scripts.run_compose import write_report

    migrate(root)
    try:
        entries = catalog_paths(root)
        validate_catalog(entries)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        # Host-side Git selection can fail before the Compose runner starts.
        write_report(
            None,
            "build",
            f"# build\n\nStatus: **FAIL**\n\nExit code: 1\n\n- Catalog input selection: {error}\n",
            root=root,
        )
        raise
    with session_directory(root, "inputs-") as temporary:
        selection = Path(temporary) / "paths"
        selection.write_bytes(("\0".join(entries) + "\0").encode("utf-8"))
        env = without_publication_credentials(os.environ)
        excluded = {
            "UNITY_SERVICE_ACCOUNT_ID",
            "UNITY_SERVICE_ACCOUNT_SECRET",
            "UNITY_ENV_FILE",
            "COMPOSE_ENV_FILES",
        }
        env = {key: value for key, value in env.items() if key.upper() not in excluded}
        env["TEMPLATE_CATALOG_INPUTS"] = selection.relative_to(root).as_posix()
        env["COMPOSE_DISABLE_ENV_FILE"] = "1"
        return subprocess.run(
            [sys.executable, "tools/scripts/run_compose.py", "build"],
            cwd=root,
            env=env,
            check=False,
        ).returncode


def build_destinations(output, configuration):
    """Validate both public paths before moving either previous artifact."""
    build_directory(output)
    destinations = {}
    for component in COMPONENTS:
        parent = output / component
        if parent.exists() or parent.is_symlink():
            build_directory(parent)
            if any((parent / name).exists() for name in ("debug", "release")):
                raise ValueError("Run layout-migrate before replacing previous builds")
        destinations[component] = parent
    return destinations


def main():
    from tools.scripts.layout import staged_results

    configuration = os.environ.get("TEMPLATE_BUILD_CONFIGURATION", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise ValueError("Unsupported build configuration")
    output = Path.cwd().resolve() / "builds"
    build_directory(output)
    build_directory(output / "tmp")
    destinations = build_destinations(output, configuration)
    with staged_results(output / "tmp/catalog", destinations) as stage:
        arguments = [sys.executable, "-m", "tools.build_catalog", "--output-dir", stage / "catalog"]
        if selection := os.environ.get("TEMPLATE_CATALOG_INPUTS"):
            arguments.extend(("--inputs-file", selection))
        subprocess.run(
            arguments,
            check=True,
        )
        subprocess.run(
            [
                "jekyll",
                "build",
                "--disable-disk-cache",
                "--source",
                "docs",
                "--destination",
                stage / "site",
                "--baseurl",
                os.environ.get("TEMPLATE_SITE_BASEURL", ""),
            ],
            check=True,
        )
        if configuration == "Release":
            (stage / "site" / ".nojekyll").touch()
    print("Built local catalog and Pages artifacts in builds/.")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--from-make"]:
            sys.exit(build_from_make(Path.cwd()))
        else:
            main()
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

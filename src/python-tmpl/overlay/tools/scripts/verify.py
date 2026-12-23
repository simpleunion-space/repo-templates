"""Verify the template contract, tests and packaging metadata of Python components."""

import re
import tomllib
from pathlib import Path, PureWindowsPath

from verify_template import verify


def verify_component(config):
    component = config.parent.resolve()
    if not (Path("tests") / config.parent.name).is_dir():
        raise ValueError(f"Python component is missing tests: {config.parent.name}")
    with config.open("rb") as stream:
        metadata = tomllib.load(stream).get("project")
    if not isinstance(metadata, dict):
        raise ValueError(f"Missing or invalid [project] metadata in {config}")
    name = metadata.get("name")
    if not isinstance(name, str) or not re.fullmatch(
        r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", name
    ):
        raise ValueError(f"Missing or invalid project.name in {config}")
    dynamic = metadata.get("dynamic", [])
    version = metadata.get("version")
    if not isinstance(dynamic, list) or not all(isinstance(item, str) for item in dynamic):
        raise ValueError(f"Invalid project.dynamic metadata in {config}")
    if version is None:
        if "version" not in dynamic:
            raise ValueError(f"Missing project.version in {config}")
    elif not isinstance(version, str) or not version.strip() or "version" in dynamic:
        raise ValueError(f"Invalid project.version in {config}")
    if "readme" not in metadata:
        return
    readme = metadata["readme"]
    if isinstance(readme, dict):
        if "file" not in readme and isinstance(readme.get("text"), str):
            return
        readme = readme.get("file")
    if not isinstance(readme, str) or not readme.strip() or PureWindowsPath(readme).anchor:
        raise ValueError(f"Invalid project.readme path in {config}")
    path = Path(readme)
    target = (component / path).resolve()
    if path.is_absolute() or not target.is_relative_to(component) or not target.is_file():
        raise ValueError(
            f"Python component readme is missing or outside its directory: {readme} ({config})"
        )


if __name__ == "__main__":
    try:
        verify()
        for project in sorted(Path("src").glob("*/pyproject.toml")):
            if project.is_file():
                verify_component(project)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None

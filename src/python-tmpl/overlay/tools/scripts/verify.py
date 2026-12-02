"""Verify the template contract, tests and packaging metadata of Python components."""

import tomllib
from pathlib import Path, PureWindowsPath

from verify_template import verify

def verify_component(config):
    component = config.parent.resolve()
    if not (Path("tests") / config.parent.name).is_dir():
        raise ValueError(f"Python component is missing tests: {config.parent.name}")
    with config.open("rb") as stream:
        metadata = tomllib.load(stream).get("project", {})
    if not isinstance(metadata, dict):
        raise ValueError(f"Invalid [project] metadata in {config}")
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
        raise ValueError(f"Python component readme is missing or outside its directory: {readme} ({config})")


if __name__ == "__main__":
    try:
        verify()
        for project in sorted(Path("src").glob("*/pyproject.toml")):
            if project.is_file():
                verify_component(project)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None

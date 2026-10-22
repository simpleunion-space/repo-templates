"""Read the Unity Personal license on the Compose host."""

import sys
from pathlib import Path


def standard_license_paths(env):
    if sys.platform == "win32":
        if env.get("PROGRAMDATA"):
            yield Path(env["PROGRAMDATA"]) / "Unity/Unity_lic.ulf"
        if env.get("LOCALAPPDATA"):
            yield Path(env["LOCALAPPDATA"]) / "VirtualStore/ProgramData/Unity/Unity_lic.ulf"
    elif sys.platform == "darwin":
        yield Path("/Library/Application Support/Unity/Unity_lic.ulf")
    elif sys.platform.startswith("linux"):
        yield Path.home() / ".local/share/unity3d/Unity/Unity_lic.ulf"


def read_license(path):
    try:
        license_xml = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise ValueError(f"Could not read Unity license file: {path}") from None
    if not license_xml.strip() or "\0" in license_xml:
        raise ValueError(f"Unity license file is empty or invalid: {path}")
    return license_xml


def license_contents(env):
    if path := env.get("UNITY_LICENSE_FILE"):
        return read_license(Path(path).expanduser())
    if contents := env.get("UNITY_LICENSE"):
        return contents
    for path in standard_license_paths(env):
        if path.is_file():
            return read_license(path)
    raise ValueError("Unity Personal .ulf was not found. Set UNITY_LICENSE_FILE or activate Unity Hub.")


def for_service(details, env):
    command = details.get("command")
    if not isinstance(command, list) or command[:2] != ["python3", "tools/scripts/run-unity.py"]:
        return {}
    contents = license_contents(env)
    variables = {"UNITY_LICENSE": contents}
    for key in ("UNITY_EMAIL", "UNITY_PASSWORD"):
        if not env.get(key, "").strip():
            raise ValueError(f"Set {key} in the environment for Unity Personal activation.")
        variables[key] = env[key]
    return variables

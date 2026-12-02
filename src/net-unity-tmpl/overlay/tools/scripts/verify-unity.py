"""Validate the template contract and the generated Unity project configuration."""

from dotnet_solution import dotnet_artifact_path
from unity_project import verify_project
from verify_template import verify

if __name__ == "__main__":
    try:
        verify(exclude=dotnet_artifact_path)
        verify_project("{{PRJ_NAME}}")
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None

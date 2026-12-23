"""Validate the template contract and the generated Unity project configuration."""

import json
from pathlib import Path

from dotnet_solution import dotnet_artifact_path
from template_receipt import normalized_receipt
from unity_project import verify_project
from verify_template import verify

if __name__ == "__main__":
    try:
        verify(exclude=dotnet_artifact_path)
        receipt = normalized_receipt(json.loads(Path("templates.json").read_text(encoding="utf-8")))
        verify_project(
            "{{PRJ_NAME}}", expected_version=receipt["generation"]["versions"]["UnityVersion"]
        )
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None

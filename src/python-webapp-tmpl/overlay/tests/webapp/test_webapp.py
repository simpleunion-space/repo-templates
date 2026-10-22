import subprocess
import sys


def run_django_assertion(source: str) -> None:
    setup = """\
import os
os.environ['DJANGO_SETTINGS_MODULE'] = '{{PYTHON_PACKAGE}}_web.settings'
import django
django.setup()
from django.test import Client
"""
    result = subprocess.run(
        [sys.executable, "-c", f"{setup}\n{source}"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_home_renders_project_page() -> None:
    run_django_assertion(
        "response = Client(HTTP_HOST='localhost').get('/')\n"
        "assert response.status_code == 200, response.content\n"
        "assert b'{{PRJ_NAME}}' in response.content"
    )


def test_health_endpoint_is_available() -> None:
    run_django_assertion(
        "response = Client(HTTP_HOST='localhost').get('/health')\n"
        "assert response.status_code == 200, response.content\n"
        "assert response.content == b'ok'\n"
        "assert Client(HTTP_HOST='outside.invalid').get('/health').status_code == 400"
    )

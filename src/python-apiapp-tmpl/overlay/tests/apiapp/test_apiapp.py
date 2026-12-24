import os
import subprocess
import sys


def run_django_assertion(source: str, *, allowed_hosts: str = "") -> None:
    setup = """\
import os
os.environ['DJANGO_SETTINGS_MODULE'] = '{{PYTHON_PACKAGE}}_api.settings'
import django
django.setup()
from django.test import Client
"""
    result = subprocess.run(
        [sys.executable, "-c", f"{setup}\n{source}"],
        env={**os.environ, "DJANGO_ALLOWED_HOSTS": allowed_hosts},
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_health_endpoint_returns_json() -> None:
    run_django_assertion(
        """\
response = Client(HTTP_HOST='localhost').get('/health')
assert response.status_code == 200, response.content
assert response.json()['status'] == 'ok'
assert response.json()['project'] == '{{PRJ_NAME}}'
assert response.json()['component'] == '{{PYTHON_PACKAGE}}_api'
assert Client(HTTP_HOST='outside.invalid').get('/health').status_code == 400
"""
    )


def test_healthcheck_keeps_loopback_with_custom_hosts() -> None:
    run_django_assertion(
        "assert Client(HTTP_HOST='127.0.0.1:8080').get('/health').status_code == 200\n"
        "assert Client(HTTP_HOST='example.test').get('/health').status_code == 200\n"
        "assert Client(HTTP_HOST='outside.invalid').get('/health').status_code == 400",
        allowed_hosts="example.test",
    )

import subprocess
import sys


def test_health_endpoint_returns_json() -> None:
    source = """\
import os
os.environ['DJANGO_SETTINGS_MODULE'] = '{{PYTHON_PACKAGE}}_api.settings'
import django
django.setup()
from django.test import Client
response = Client(HTTP_HOST='localhost').get('/health')
assert response.status_code == 200, response.content
assert response.json()['status'] == 'ok'
assert response.json()['project'] == '{{PRJ_NAME}}'
assert Client(HTTP_HOST='outside.invalid').get('/health').status_code == 400
"""
    result = subprocess.run(
        [sys.executable, "-c", source], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr

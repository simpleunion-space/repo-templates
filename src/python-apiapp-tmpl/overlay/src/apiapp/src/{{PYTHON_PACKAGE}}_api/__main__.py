import os

from django.core.management import execute_from_command_line

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "{{PYTHON_PACKAGE}}_api.settings")
execute_from_command_line(["{{PYTHON_PACKAGE}}-api", "runserver", "0.0.0.0:8080"])

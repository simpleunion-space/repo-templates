import os

from django.core.management import execute_from_command_line

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "{{PYTHON_PACKAGE}}_web.settings")
execute_from_command_line(["{{PYTHON_PACKAGE}}-web", "runserver", "0.0.0.0:8080"])

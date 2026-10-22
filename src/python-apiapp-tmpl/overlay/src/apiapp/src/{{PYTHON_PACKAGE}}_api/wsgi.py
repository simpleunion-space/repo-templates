import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "{{PYTHON_PACKAGE}}_api.settings")
application = get_wsgi_application()

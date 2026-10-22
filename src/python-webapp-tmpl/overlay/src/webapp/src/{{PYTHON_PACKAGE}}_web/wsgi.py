import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "{{PYTHON_PACKAGE}}_web.settings")
application = get_wsgi_application()

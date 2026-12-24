from django.urls import path
from rest_framework.decorators import api_view
from rest_framework.response import Response
{{PYTHON_LIBRARY_IMPORT}}

@api_view(["GET"])
def health(request):
    return Response(
        {
            "status": "ok",
            "project": {{PYTHON_PROJECT_NAME_EXPRESSION}},
            "component": "{{PYTHON_PACKAGE}}_api",
        }
    )


urlpatterns = [path("health", health, name="health")]

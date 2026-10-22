from django.http import HttpResponse
from django.shortcuts import render
from django.urls import path
{{PYTHON_LIBRARY_IMPORT}}

def home(request):
    return render(request, "index.html", {"project_name": {{PYTHON_PROJECT_NAME_EXPRESSION}}})


def health(request):
    return HttpResponse("ok", content_type="text/plain")


urlpatterns = [path("", home, name="home"), path("health", health, name="health")]

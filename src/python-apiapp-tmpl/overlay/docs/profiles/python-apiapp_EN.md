# `python-apiapp` profile

This profile adds a separate Python component at `src/apiapp` with its own `pyproject.toml`, tests under `tests/apiapp`, and build output under `builds/apiapp/<config>`. It can use `python-library` when selected with an application.

The local stack publishes the Django REST Framework API with a `/health` endpoint. Its response contains `status`, `project` and the importable API package name in `component`. Compose binds to `127.0.0.1` and `API_PORT` selects the host port (default `8081`).

Debug is off and only local host names are allowed by default. Set `DJANGO_DEBUG=1` and a comma-separated `DJANGO_ALLOWED_HOSTS` if needed. Django always allows `127.0.0.1` for the health check. Set `DJANGO_SECRET_KEY` in the local root `.env` for a persistent key. Otherwise the app generates a fresh key on startup.

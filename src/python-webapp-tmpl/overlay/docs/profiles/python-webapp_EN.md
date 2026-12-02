# `python-webapp` profile

This profile adds a separate Python component at `src/webapp` with its own `pyproject.toml`, tests under `tests/webapp`, and build output under `builds/webapp/<config>`. It can use `python-library` when selected with an application.

The local stack publishes the Django HTML application with a `/health` endpoint. Compose binds to `127.0.0.1` and `SERVER_PORT` selects the host port (default `8080`).

Debug is off and only local host names are allowed by default. Set `DJANGO_DEBUG=1` and a comma-separated `DJANGO_ALLOWED_HOSTS` if needed. Django always allows `127.0.0.1` for the health check. Set `DJANGO_SECRET_KEY` in the local root `.env` for a persistent key. Otherwise the app generates a fresh key on startup.

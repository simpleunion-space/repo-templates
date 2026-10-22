# `python` Profile

The `python` profile provides the shared environment for Python components: `pyproject.toml`, pytest, Ruff, a Docker image for checks, and common scripts. It does not add a package or application by itself. `python-library`, `python-cliapp`, `python-apiapp`, `python-webapp`, and `python-workerapp` can be combined; their projects, tests, and build artifacts stay separate.

When `python-library` is selected with an application, the generator adds the library import and the check scripts install both local projects. An application without `python-library` remains standalone.

The `PYTHON_VERSION` generation parameter selects the Docker image, minimum component version, and Ruff target. It accepts `3.minor` or `3.minor.patch`.

The workspace recommends `ms-python.python` and `charliermarsh.ruff`; VS Code only suggests these extensions and does not install them automatically. `verify`, `build`, and `tests` process all selected components.

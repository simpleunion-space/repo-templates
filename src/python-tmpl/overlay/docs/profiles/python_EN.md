# `python` Profile

The `python` profile provides the shared environment for Python components: `pyproject.toml`, pytest, Ruff, a Docker image for checks, and common scripts. It does not add a package or application by itself. `python-library`, `python-cliapp`, `python-apiapp`, `python-webapp`, and `python-workerapp` can be combined; their projects, tests, and build artifacts stay separate.

When `python-library` is selected with an application, the generator adds the import and declares the library distribution as a dependency. Checks install the local components together. To install a built application, make the library wheel from the same build available through a package directory or index. Named applications use the first selected library.

The `PYTHON_VERSION` generation parameter selects the Docker image, minimum component version, and Ruff target. It supports `3.12` and `3.13` with an optional patch version.

The workspace recommends `ms-python.python` and `charliermarsh.ruff`; VS Code only suggests these extensions and does not install them automatically. `verify`, `build`, and `tests` process all selected components.

Each component's `project.readme` points to its Russian `README.md`. `verify` checks that the referenced file exists inside that component. The English `README_EN.md` is optional. Skips, expected failures, and unexpected passes fail the coverage check independently of pytest's terminal reporter.

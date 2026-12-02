# `python-library` profile

This profile adds a reusable Python library at `src/library` with its own `pyproject.toml`, tests under `tests/library`, and build artifacts under `builds/library/<config>`. Generation records the selected library's version from its `pyproject.toml` in the dependencies of applications in the same composition.

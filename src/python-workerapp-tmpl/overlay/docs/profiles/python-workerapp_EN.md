# `python-workerapp` profile

This profile adds a separate Python component at `src/workerapp` with its own `pyproject.toml`, tests under `tests/workerapp`, and build output under `builds/workerapp/<config>`. It can use `python-library` when selected with an application.

Long-running Python worker that handles graceful termination without a queue.

# `python-workerapp` profile

This profile adds a separate Python component at `src/workerapp` with its own `pyproject.toml`, tests under `tests/workerapp`, and build output under `builds/workerapp/<config>`. It can use `python-library` when selected with an application.

The worker runs without a queue and shuts down cleanly on SIGTERM or SIGINT. Container tests start it as a separate process and verify shutdown on a signal.

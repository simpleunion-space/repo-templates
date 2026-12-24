# Development

Run `make -f make/Makefile <command>` from the repository root: `help`, `verify`, `build`, `tests`, `up`, and `down`. Roadmap does not have a product build or runtime, so `build` and `up/down` report why they do not apply. The full Local VM runs only from its infrastructure repository with `make -f make/Makefile tests LOCAL_VM=1`.

Roadmap `make -f make/Makefile tests` separately enforces 50% line and 50% branch coverage for `tools/scripts/check-roadmap.py`. The check log and available coverage data stay in `.tmp/roadmap-coverage-*` even when a check fails. The tests use the container tmpfs at `/worktmp` for their own temporary files.

Place tests in `tests/**/test_*.py`. Nested directories may omit `__init__.py`. Discovery excludes local `.venv`, `.tmp` and cache directories. Roadmap requires at least one test module and at least one passing case per module. Coverage of the validator accumulates across modules.

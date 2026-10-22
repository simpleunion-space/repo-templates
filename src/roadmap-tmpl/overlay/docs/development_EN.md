# Development

Run `make -f make/Makefile <command>` from the repository root: `help`, `verify`, `build`, `tests`, `up`, and `down`. Roadmap does not have a product build or runtime, so `build` and `up/down` report why they do not apply. The full Local VM runs only from its infrastructure repository with `make -f make/Makefile tests LOCAL_VM=1`.

Roadmap `make -f make/Makefile tests` separately enforces 50% line and 50% branch coverage for `tools/scripts/check-roadmap.py`. Test temporary data is stored in the container tmpfs at `/worktmp`.

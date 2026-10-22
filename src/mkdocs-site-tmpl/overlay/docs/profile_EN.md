# MkDocs Site Profile

This profile creates a documentation site with MkDocs Material, not a Python package. Source pages live in `src/site`, navigation is configured in `mkdocs.yml`, and `build`/`tests` run a strict build and navigation checks.

The local Compose stand builds the static site and serves it through Nginx at `127.0.0.1:${DOCS_PORT:-8000}`. Use `make -f make/Makefile up` and `make -f make/Makefile down` to run it.

# MkDocs Site Profile

This profile creates a documentation site with MkDocs Material. Source pages live in `src/site`, and navigation is configured in `mkdocs.yml`. The `build` target publishes the result after a successful strict build from a temporary copy of the pages and preserves the previous site if the build fails. Local settings, credentials and caches are excluded from that copy and checked before publishing the result. The `tests` target runs a strict build and checks the published pages across nested navigation. A missing anchor in a local link fails the strict build. Use page paths without anchors in `nav`. Remove both `src/site/index_EN.md` and its `nav` entry if the English page is unused.

The local Compose stand builds the static site and serves it through Nginx at `127.0.0.1:${DOCS_PORT:-8000}`. Use `make -f make/Makefile up` and `make -f make/Makefile down` to run it.

---
title: "Development"
lang: en
---

# Development

| Action | Command | Side effects |
| --- | --- | --- |
| Verify | `make -f make/Makefile verify` | Docker image/cache; base preflight and static catalog checks |
| Tests | `make -f make/Makefile tests` | Docker image/cache; generator tests, linters, and coverage gate |
| Build Debug | `make -f make/Makefile build` | Docker image/cache; writes `builds/{catalog,site}/debug` |
| Build Release | `make -f make/Makefile build CONFIG=Release` | Docker image/cache; writes `builds/{catalog,site}/release` |
| Workspace | `make -f make/Makefile up` | Starts the local workspace; `ENV=local_docker` rebuilds it |

On Windows, Linux, and macOS, use `make -f make/Makefile <target>`. Catalog-only targets are `generate`, `update-plan`, `update-apply`, and `update-recover`. Make invokes Python and Docker Compose. Use `PYTHON` to choose the interpreter.

`verify` checks the base layout with `verify_template.py`, then checks catalog files. `tests` covers `pathRequirements`, profile layouts, updates, and portability using unittest and linters. Windows bind-mount tests use separate temporary directories. The generator validates the staged tree before publishing. [Python tools](../tools_EN/)

Without reading Git state, `build` produces a deterministic archive, manifest, and `SHA256SUMS` in `builds/catalog/debug`, and a Jekyll site in `builds/site/debug`. The manifest contains the artifact type, schema version, and content hashes of the catalog and its profiles, but no tag, commit, or timestamp. Build replaces only those two output directories; GitHub Release uses a separate tag/commit-pinned archive.

## catalog vs. site

`build` defaults to Debug; `CONFIG=Release` selects Release. Each mode replaces only its own `builds/<component>/debug` or `builds/<component>/release` outputs.

`builds/catalog/debug` is a deterministic, machine-readable snapshot of the
templates themselves: an archive, `manifest.json`, and `SHA256SUMS`.
It's built by `tools/build_catalog.py`; the version rebuilt from a
tag-pinned commit gets attached to a GitHub Release and is consumed
programmatically -- for example, the `create-repository` skill in
AiSkills clones this repository specifically for content that mirrors
this catalog.

`builds/site/debug` is the documentation website built by Jekyll from
`docs/`. GitHub Pages, GitLab Pages, and GitVerse Pages use the same sources.

Both are built by the same `build` command for local convenience, but
they are independent artifacts with different consumers and different
publishing channels (Release vs. Pages).

## Root base-tmpl contract

The `repo-template` root satisfies every mandatory `base-tmpl` path: `src`, `make`, `tests`, `tools`, shared root documents, the Makefile, scripts, and three required Compose files. Its fourth `compose.yaml` is a root-only local workspace, while generated repositories add a Compose runtime only through the Worker and Web profiles. Unlike a generated base repository, it contains `src/*-tmpl`, catalog unittests, generators in `tools/generators/`, and root-only `.github`. Catalog tests verify these differences; `builds/catalog/debug` and `builds/site/debug` are ignored local artifacts. The expanded Docker toolchain, `.yamllint`, and GitHub Pages/Release/Issue/PR with Jekyll documentation are also root-only and never enter generated repositories.
## Catalog hosting integration

`.github`, `.gitlab`, and `.gitlab-ci.yml` belong to the catalog root. Issue and merge request templates are bilingual. See the [platform setup guide](../hosting_EN/) for site publishing and verification.

Pushing an annotated SemVer `vX.Y.Z` tag runs the checks and publishes the archive on GitHub, GitLab, and GitVerse. [Catalog releases](../releases_EN/)

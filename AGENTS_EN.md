# Repository Guidelines

This repository maintains templates rather than a finished product. Changes in base-tmpl must stay technology-neutral; stack-specific settings belong only in the matching profile.

Before editing, read the root README, the profile manifest, and its paired bilingual document. Russian documentation is required and English is optional; keep existing translations current. Do not add nested Git repositories, real secrets, production configuration, or delivery artifacts.

After changing a generator, manifest, base, or profile overlay, run `docker compose -f tools/docker/verify.yaml run --rm verify` and `docker compose -f tools/docker/tests.yaml run --rm tests`. Public commands use `make -f make/Makefile <target>` on Windows, Linux, and macOS. Make invokes Docker Compose for container tasks and Unity CLI on the host for Unity builds and tests. Test generation with a new or empty temporary destination. Tests use local Docker images and disposable fixtures.

`pathRequirements` in a manifest is the source of truth for required and optional paths. Preserve required files under `src`, `make`, `tests`, `tools`, and `docs`. Create `builds/<component>/<configuration>/` for build results.

`verify.py` runs base and profile checks. Generated repositories verify `contract.pathRequirements` from `templates.json`. `build.py` creates profile artifacts and `tests.py` runs tests and linters. IaC, Ansible, and Salt tests go directly under `tests/`.

The root checks the catalog layout: `src/*-tmpl`, catalog unittests, generators, and root-only `.github`. `build.py` writes the local archive and Jekyll site to `builds/catalog/` and `builds/site/`. The expanded Docker toolchain, `.yamllint`, GitHub configuration, and Jekyll documentation belong to the catalog.
Platform configuration belongs to the catalog and stays outside `src/*-tmpl`. The owner commits the source changes, runs local `release-prepare`, and reviews the artifacts. Then the owner creates a `vX.Y.Z` tag matching `VERSION`, pushes the source and tag to GitHub and GitVerse manually, and explicitly starts `release-publish`. `CHECK=1` checks both platforms before publication. Existing archives are compared with the prepared bytes, and missing ones are uploaded. Reviewed materials remain in `builds/release/`. Use `TAG` for an existing tag. After a failure, start preparation from the beginning. `release-verify` checks published archives and documentation sites over HTTPS.

Preserve existing working-tree changes first. Explicit confirmation is required for data deletion, Git history rewrites, publishing, deploy/apply, migrations, and operations against external infrastructure.

Keep the version in `templates.json` when generating or updating. Use `reports/<command>.md` for the latest catalog report, `reports/logs/` for diagnostics and `builds/tmp/` for temporary data. Reserve the root `.tmp/` for the assistant. Generated projects own their internal paths.

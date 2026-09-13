# Repository Guidelines

This repository maintains templates rather than a finished product. Changes in base-template must stay technology-neutral; stack-specific settings belong only in the matching profile.

Before editing, read the root README, the profile manifest, and its paired bilingual document. Update Russian and English versions in the same task. Do not add nested Git repositories, real secrets, production configuration, or delivery artifacts.

After changing a generator, manifest, base, or profile overlay, run `docker compose -f tools/docker/verify.yaml run --rm verify` and `docker compose -f tools/docker/tests.yaml run --rm tests`. On Windows, Linux, and macOS, launch checks only through Docker Compose; containers invoke `tools/scripts/*.sh`. Use `make/New-RepositoryFromTemplate.ps1` or `make/New-RepositoryFromTemplate.sh` only with an empty temporary directory when testing generation. Compose creates only a local test image/cache; catalog scripts do not run git init, deploy, apply, or infrastructure operations.

`pathRequirements` in a manifest is the source of truth for required and optional paths. Preserve all required files in `src`, `make`, `tests`, and `tools`; do not create `docs` or `build` without real content. .NET, Python, and Unity are the exception: they declare required component directories in `build`.

`verify.sh` checks the template contract, `build.sh` creates project artifacts only for profiles that support builds, and `tests.sh` runs project tests and linters. IaC, Ansible, and Salt do not receive test component directories.

Every generated repository should maintain a `.template-sync.json` file at its
root — a minimal marker such as `{"templates": [{"profile": "base", "commit":
"<sha>"}]}` recording which repo-template commit and which profiles it was
last synchronized against. Generators do not create this file automatically —
maintain it by hand whenever a consuming repository deliberately re-syncs its
base/profile contract. Combining two sibling profiles in one repository (for
example `net-desktopapp` and `net-cliapp` in a shared solution) is a
supported but manual pattern: the generator produces only one profile at a
time, so such a repository merges both profiles' overlays by hand and must
track drift itself whenever either source profile changes (see also
docs/architecture_EN.md).

The `repo-template` root implements the mandatory `base-template` contract, but as a catalog it replaces an empty `src` with `src/*-template`, `tests/.gitkeep` with catalog unittests, and adds generators in `make/` plus root-only `.github`. Root `build.sh` creates ignored local snapshot artifacts in `build/catalog` and a Jekyll site in `build/site`; neither is part of generated repositories or a GitHub Release asset. The expanded Docker toolchain, `.yamllint`, and GitHub Pages/Release/Issue/PR plus Jekyll documentation are also root-only and never enter templates.
`.github` serves this catalog only and contains the Pages workflow, release workflow, and manual PR checklist. Do not move this configuration into `src/*-template`. Pushing a `vX.Y.Z` tag starts GitHub Release publication, so create and push such tags only after explicit user confirmation.

Preserve existing working-tree changes first. Explicit confirmation is required for data deletion, Git history rewrites, publishing, deploy/apply, migrations, and operations against external infrastructure.

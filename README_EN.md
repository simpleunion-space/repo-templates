# Repository Template Catalog

This catalog contains a neutral base template and profile overlays under `src`. A new repository is created from `base-template` plus exactly one final profile.

## Templates

| Directory | Purpose |
| --- | --- |
| src/base-template | Shared documentation, safety rules, and basic structure. |
| src/net-template | .NET 10 solution, library, and unit tests. |
| src/net-cliapp-template | A .NET CLI application on the net library. |
| src/net-workerapp-template | A long-running .NET Worker application on the net library. |
| src/net-webapp-template | A .NET Razor Pages application on the net library. |
| src/net-desktopapp-template | A cross-platform Avalonia application on the net library. |
| src/python-template | A src Python package with pytest and Ruff. |
| src/unity-template | A C# Unity client with EditMode tests. |
| src/iac-base-template | A tool-neutral IaC base. |
| src/ansible-template | Ansible on top of the IaC base. |
| src/salt-template | Salt on top of the IaC base. |

## Create a project

On Windows, run `make/New-RepositoryFromTemplate.ps1`; on Linux and macOS, run `make/New-RepositoryFromTemplate.sh`. Both generators take a profile, name, and empty destination directory; they compose and validate the result in a private temporary directory, then publish the completed tree without overwriting user files. Neither initializes Git nor runs external commands. Linux and macOS can use `make -f make/Makefile generate-bash`; Windows can use `generate-powershell`.

## VS Code and .NET solution

Every generated repository receives a root `{{PROJECT_NAME}}.code-workspace` file: it opens the current folder, excludes derived directories from the explorer, search, and watcher, and recommends extensions for the selected profile. Recommendations neither install extensions nor run builds. For .NET profiles, `{{PROJECT_NAME}}.slnx` is in the generated repository root; projects remain in `src/` and `tests/`.

## Validate the catalog

Run `docker compose -f tools/docker/verify.yaml run --rm verify` for the base
preflight and static catalog contract, `docker compose -f tools/docker/tests.yaml
run --rm tests` for unittests and linters, then `docker compose -f
tools/docker/build.yaml run --rm build`. Validation compares PowerShell and Bash
output in temporary directories without building generated projects. Build creates
local `build/catalog` and `build/site`: a catalog snapshot archive, manifest,
`SHA256SUMS`, and Jekyll site. It is not a GitHub Release.

Every generated repository requires `src`, `make`, `tests`, and `tools`; `docs` and `build` are optional. An optional directory is created only when it has real files, and `.gitkeep` is not content. .NET, Python, and Unity maintain matching src/tests components; IaC, Ansible, and Salt leave tests empty with `.gitkeep`. `build/<component>` is required only for .NET, Python, and Unity profiles. Docker Compose is the single source of behaviour for `verify`, `build`, and `tests`; only profiles with a long-running runtime service add `tools/docker/compose.yaml`. On Windows, Linux, and macOS, run checks with Compose commands, while `tools/scripts/*.sh` are internal container entrypoints.

The `repo-template` root itself meets the mandatory `base-template` contract. Its extensions are `src/*-template`, catalog unittests, generators in `make/`, and root-only `.github`; `build/catalog` and `build/site` are created only by the local build and are not tracked by Git. Root-only extensions also include the expanded Docker toolchain, `.yamllint`, GitHub Pages/Release/Issue/PR configuration, and Jekyll documentation; none is copied into generated repositories.
See AGENTS_EN.md for agent operating rules.

## GitHub

GitHub integration belongs only to this catalog, not to `src/*-template` or repositories generated from it. `Documentation Pages` builds and publishes `docs/` from `master` or by manual dispatch. Pushing a complete SemVer `vX.Y.Z` tag, including prerelease and build metadata, runs Compose checks, creates or resumes a draft GitHub Release with a catalog archive, and publishes it after provenance attestation. There is no publication to NuGet, PyPI, or infrastructure.

For pull requests, use the bilingual manual checklist in `.github/PULL_REQUEST_TEMPLATE.md`; there are no required GitHub checks. Feedback is available only through bilingual Issue Forms: bug reports and feature requests. Blank Issues are disabled, and labels and automatic routing are not used. The owner selects `GitHub Actions` as the GitHub Pages source once; see [docs/github_EN.md](docs/github_EN.md) for Pages, release, and form details.

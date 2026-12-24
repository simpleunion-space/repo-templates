# Repository Template Catalog

This catalog contains a neutral base template and profile overlays under `src`. A new repository is created from `base-tmpl`, one primary profile, and optional profiles from the same .NET or Python branch.

## Templates

| Directory | Purpose |
| --- | --- |
| src/base-tmpl | Shared documentation, safety rules, and basic structure. |
| src/net-tmpl | Shared .NET 10 foundation: SDK settings, solution, and central package management without components. |
| src/net-library-tmpl | Optional `*.Core` library and paired xUnit project. |
| src/net-cliapp-tmpl | .NET CLI application with a launch smoke test. |
| src/net-apiapp-tmpl | ASP.NET Core HTTP API and integration test. |
| src/net-webapp-tmpl | ASP.NET Core Razor Pages application and integration test. |
| src/net-workerapp-tmpl | Long-running .NET Worker application without API or UI. |
| src/net-desktopapp-tmpl | Cross-platform Avalonia application; GUI runs on the host. |
| src/net-unity-tmpl | Unity client with its own Editor, composable with .NET profiles. |
| src/mkdocs-site-tmpl | MkDocs Material documentation site, not a Python package. |
| src/roadmap-tmpl | Plans and local link validation. |
| src/python-tmpl | Shared Python foundation with pytest, Ruff, and common scripts. |
| src/python-library-tmpl | Optional reusable Python library. |
| src/python-cliapp-tmpl | Typer command-line application. |
| src/python-apiapp-tmpl | Django REST Framework HTTP API. |
| src/python-webapp-tmpl | Django HTML application. |
| src/python-workerapp-tmpl | Long-running Python Worker without queues. |
| src/iac-base-tmpl | A tool-neutral IaC base. |
| src/ansible-tmpl | Ansible on top of the IaC base. |
| src/salt-tmpl | Salt on top of the IaC base. |

## Create a project

From the catalog root on Windows, Linux, or macOS, run `make -f make/Makefile generate PROFILE=base NAME=Demo DESTINATION=builds/demo`. Generation uses Python 3.11 or later on the host. Containerized tasks require Docker Compose. Override the Python interpreter with `PYTHON`. Generation leaves Git initialization to the project owner.

To inspect all 20 profiles plus `net-all` and `python-all`, run `make -f make/Makefile generate-all`. Find the projects in `builds/projects/`. Make and Python are sufficient. This command skips Docker, tests and loading `.env`. Each successful run replaces **all 22 projects**, including local edits. Keep your work outside `builds/projects/`. If generation fails, the previous set stays available.

Before upgrading to 1.1.3, stop active tasks and run `make -f make/Makefile layout-migrate`. The first command that writes results also checks the layout. Earlier results go to `builds/legacy/`, with the entire `builds/.work/` directory moved to `builds/legacy/work/`. If migration stops, resolve the reported conflict and rerun the command. The root `.tmp/` directory is reserved for the assistant and stays in place.

`VERSION` stores the catalog release. The generator records applied profile versions, relevant settings, and the effective path requirements in root `templates.json`. Select a local Git release tag with `CATALOG_VERSION`.

[Catalog changelog](CHANGELOG_EN.md) · [История изменений на русском](CHANGELOG.md)

See the updater guide on [GitHub Pages](https://simpleunion-space.github.io/repo-templates/template-update_EN/) or [GitVerse Pages](https://simpleunion-space.gitverse.site/repo-templates/template-update_EN/).

Combine profiles in either the .NET or Python branch with `PROFILE` and comma-separated `WITH_PROFILES`, for example `PROFILE=net-apiapp WITH_PROFILES=net-webapp,net-workerapp,net-library`. The shared foundation is applied once. Generate Ansible and Salt separately.

Set `COMPONENTS` to a comma-separated list of `profile=name` entries for named components. [Examples on GitHub Pages](https://simpleunion-space.github.io/repo-templates/experimental-generator_EN/) · [On GitVerse Pages](https://simpleunion-space.gitverse.site/repo-templates/experimental-generator_EN/)

`net-library` is referenced by selected .NET applications through `ProjectReference` only when explicitly selected. `net-unity` uses the Unity Editor and does not automatically reference `net-library`. Python applications automatically install and import `python-library` when it is selected with them. Python API and Web run as separate Django services; Worker runs as a separate process. Django scaffolds add no models, migrations, or external database.

Set a separate API name with `APIAPP_NAME` and a Worker name with `WORKERAPP_NAME`. The defaults are `<name>.Api` and `<name>.WorkerApp`. For .NET generation with `PROFILE`, `NAME`, `APIAPP_NAME`, and `WORKERAPP_NAME` must begin with a Latin letter and use valid dot-separated C# identifiers such as `Company.Product`.

For .NET profiles, `DOTNET_SDK_VERSION` selects a `10.0` SDK for both `global.json` and Docker, and `TARGET_FRAMEWORK` accepts `net10.0`. For Python profiles, `PYTHON_VERSION` selects the image, minimum component version, and Ruff target.

## VS Code and .NET solution

Open `repo-template.code-workspace` to browse the catalog. Explorer shows the results in `builds/` and hides the temporary `builds/tmp/` directory. Search and file watching exclude `builds/`.

Every generated repository receives a root `{{PRJ_NAME}}.code-workspace` file: it opens the current folder, excludes derived directories from the explorer, search, and watcher, and recommends extensions for the selected profile. Recommendations neither install extensions nor run builds. For .NET profiles, `{{PRJ_NAME}}.slnx` is in the generated repository root; projects remain in `src/` and `tests/`.

`make -f make/Makefile verify`, `make -f make/Makefile tests`, and `make -f make/Makefile build` run tasks for the selected .NET components. For `net-unity`, Unity CLI runs builds and EditMode tests on a host with an activated Editor license. The default Editor is Unity `6000.3.28f1`. Set `UNITY_SERVICE_ACCOUNT_ID` and `UNITY_SERVICE_ACCOUNT_SECRET` for service-account authentication. iOS requires macOS and Xcode.

Russian documentation is required; English documentation is optional.

## Validate the catalog

Run `make -f make/Makefile verify`, `make -f make/Makefile tests`, and
`make -f make/Makefile build`. Tests cover manifests, generated layouts, updates,
and linters. Build creates a local catalog archive and version manifest in `builds/catalog/` and a Jekyll site in `builds/site/`.
The local archive contains the current contents of Git-tracked files. New files are included after `git add`.

For a full local run, save the Unity keys in `.env` at the catalog root and run `make -f make/Makefile tests FULL=1`. Store the publication API tokens in the same file. The command checks all individual profiles, `net-all`, and `python-all`, including Unity CLI tasks on the host. [Full local run](https://simpleunion-space.github.io/repo-templates/development_EN/#full-local-run)

Every generated repository requires `src`, `make`, `tests`, `tools`, and `docs`. `make -f make/Makefile verify` checks the local `templates.json` contract and profile rules using only the generated repository and its verification image. Components have matching `src/` and `tests/` directories. Builds write `builds/<component>/<config>`. .NET API/Web/Worker, Python API/Web/Worker, and MkDocs preview add `tools/docker/compose.yaml`.

The `repo-template` root applies the base contract in catalog mode. Template sources live in `src/*-tmpl`, generators in `tools/generators/`, and `tools/scripts/tests.py` runs the catalog unittests. The extended Docker toolchain, `.yamllint`, hosting configuration, and Jekyll documentation belong to the catalog. A local build creates `builds/catalog/` and `builds/site/`.
See AGENTS_EN.md for agent operating rules.

## Hosting platforms

[Contributing](CONTRIBUTING.md) · [Report a vulnerability](SECURITY.md)

The documentation site builds from `docs/`. Markdown links work both in the repository and on the built site. [GitHub Pages](https://simpleunion-space.github.io/repo-templates/index_EN/) · [GitVerse Pages](https://simpleunion-space.gitverse.site/repo-templates/index_EN/)

On GitVerse, open the Markdown template and copy it into the description.

[Feature](docs/issue-templates/Feature.md) · [Bug](docs/issue-templates/Bug.md) · [Merge request](.github/PULL_REQUEST_TEMPLATE.md)

On GitHub, select **Feature request** or **Bug report** when opening an issue. Pull requests use the bilingual checklist.

After committing, run `make -f make/Makefile release-prepare` and review the artifacts. Create a SemVer tag `vX.Y.Z` matching `VERSION`, manually push the source and tag to GitHub and GitVerse, then run `make -f make/Makefile release-publish TAG=vX.Y.Z`. The command verifies tags and existing attachments on both platforms before uploading missing TAR.GZ and ZIP archives. `CHECK=1` performs these checks without publishing. Built-in Pages deployment builds the sites from `master:/docs`. [Preparing and publishing a release](https://simpleunion-space.github.io/repo-templates/development_EN/#release-publishing)

Check for `PASS` in `reports/release-prepare.md`. The latest successful bundle in `builds/release/` contains TAR.GZ, ZIP, `summary.md`, `preparation.json` and `checks.json`. Check that the run ID in `preparation.json` matches `checks.json` and `summary.md`. Preparation runs all checks in a clean snapshot under `builds/tmp/`. After a failure, fix the cause and run the same command from the start.

The shared Make targets are `help`, `verify`, `build`, `tests`, `up`, and `down`. Containerized builds use the profile's build Compose file or `BUILD_COMPOSE_FILE`. Unity CLI runs Unity builds on the host. `CONFIG=Release` selects the Release configuration. `up/down` call Compose and `ENV=local_docker` enables a rebuild on startup. Catalog-only targets are `generate`, `generate-all`, `update-plan`, `update-apply`, `update-recover`, `release-prepare`, `release-publish`, and `release-verify`. Use `TAG` to prepare an existing tag. After publication, run `release-verify TAG=vX.Y.Z`.

Catalog commands replace their own summary under `reports/`. Open `verify.md`, `build.md`, `tests.md` or `full.md`. Generated projects keep their per-run reports and scratch files. The Ansible profile documents the optional Local VM integration.

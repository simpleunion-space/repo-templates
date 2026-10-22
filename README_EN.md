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

From the catalog root on Windows, Linux, or macOS, run `make -f make/Makefile generate PROFILE=base NAME=Demo DESTINATION=.tmp/demo`. Make targets use Python 3.12 and Docker Compose. Override the Python interpreter with `PYTHON`. Generation leaves Git initialization to the project owner.

`VERSION` stores the catalog release. The generator records applied profile versions, the recipe, and the effective path requirements in root `templates.json`. Select a local Git release tag with `CATALOG_VERSION`.

See the [updater guide](docs/template-update.md).

Combine profiles in either the .NET or Python branch with `PROFILE` and comma-separated `WITH_PROFILES`, for example `PROFILE=net-apiapp WITH_PROFILES=net-webapp,net-workerapp,net-library`. The shared foundation is applied once. Generate Ansible and Salt separately.

Set `COMPONENTS` to a comma-separated list of `profile=name` entries for named components. See [examples](docs/experimental-generator_EN.md).

`net-library` is referenced by selected .NET applications through `ProjectReference` only when explicitly selected. `net-unity` uses the Unity Editor and does not automatically reference `net-library`. Python applications automatically install and import `python-library` when it is selected with them. Python API and Web run as separate Django services; Worker runs as a separate process. Django scaffolds add no models, migrations, or external database.

Set a separate API name with `APIAPP_NAME` and a Worker name with `WORKERAPP_NAME`. The defaults are `<name>.Api` and `<name>.WorkerApp`. For .NET generation with `PROFILE`, `NAME`, `APIAPP_NAME`, and `WORKERAPP_NAME` must begin with a Latin letter and use valid dot-separated C# identifiers such as `Company.Product`.

For .NET profiles, `DOTNET_SDK_VERSION` selects a `10.0` SDK for both `global.json` and Docker, and `TARGET_FRAMEWORK` accepts `net10.0`. For Python profiles, `PYTHON_VERSION` selects the image, minimum component version, and Ruff target.

## VS Code and .NET solution

Every generated repository receives a root `{{PRJ_NAME}}.code-workspace` file: it opens the current folder, excludes derived directories from the explorer, search, and watcher, and recommends extensions for the selected profile. Recommendations neither install extensions nor run builds. For .NET profiles, `{{PRJ_NAME}}.slnx` is in the generated repository root; projects remain in `src/` and `tests/`.

`make -f make/Makefile verify`, `make -f make/Makefile tests`, and `make -f make/Makefile build` run services for the selected .NET components. `net-unity` defaults to Unity `6000.3.28f1`. Container builds and tests require a matching GameCI image, a Unity Personal license file on the host, and Unity ID credentials. Set `UNITY_LICENSE_FILE` to select an explicit ULF path. Native builds use an installed Unity Editor with the target platform module. iOS requires macOS and Xcode.

Russian documentation is required; English documentation is optional.

## Validate the catalog

Run `make -f make/Makefile verify`, `make -f make/Makefile tests`, and
`make -f make/Makefile build`. Tests cover manifests, generated layouts, updates,
and linters. Build creates
local `builds/catalog/debug` and `builds/site/debug`: a catalog snapshot archive, manifest,
`SHA256SUMS`, and Jekyll site. It is not a GitHub Release.

Every generated repository requires `src`, `make`, `tests`, `tools`, and `docs`. `make -f make/Makefile verify` checks the local `templates.json` contract and profile rules using only the generated repository and its verification image. Components have matching `src/` and `tests/` directories. Builds write `builds/<component>/<config>`. .NET API/Web/Worker, Python API/Web/Worker, and MkDocs preview add `tools/docker/compose.yaml`.

The `repo-template` root itself meets the mandatory `base-tmpl` contract. Its extensions are `src/*-tmpl`, catalog unittests, generators in `tools/generators/`, and root-only `.github`; `builds/catalog/debug` and `builds/site/debug` are created only by the local build and are not tracked by Git. Root-only extensions also include the expanded Docker toolchain, `.yamllint`, GitHub Pages/Release/Issue/PR configuration, and Jekyll documentation; none is copied into generated repositories.
See AGENTS_EN.md for agent operating rules.

## Hosting platforms

GitHub Pages, GitLab Pages, and GitVerse Pages publish the documentation from `docs/`. [Hosting setup](docs/hosting_EN.md)

On GitVerse and GitFlic, open the Markdown template and copy it into the description. GitLab offers the same templates when you create an issue or merge request.

[Feature](.gitlab/issue_templates/Feature.md) · [Bug](.gitlab/issue_templates/Bug.md) · [Merge request](.gitlab/merge_request_templates/Default.md)

On GitHub, select **Feature request** or **Bug report** when opening an issue. Pull requests use the bilingual checklist. [GitHub forms](docs/github_EN.md)

Push one annotated SemVer `vX.Y.Z` tag to GitHub, GitLab, and GitVerse to trigger a release build and publication on each platform. [Release instructions](docs/releases_EN.md)

The shared Make targets are `help`, `verify`, `build`, `tests`, `up`, and `down`. `build` uses the profile's build Compose file or `BUILD_COMPOSE_FILE`. A build only applies when that file exists. `CONFIG=Release` selects Release instead of Debug. `up/down` call Compose directly for `local` by default, and `ENV=local_docker` selects a rebuild on startup. Catalog-only targets are `generate`, `update-plan`, `update-apply`, and `update-recover`.

Final reports go to reports/<check>/<run>/report.md. XML, JSON and logs belong in .tmp/. The Ansible profile documents the optional Local VM integration.

---
title: "Catalog Architecture"
lang: en
---

# Catalog Architecture

Templates live under `src` and form this profile tree:

```text
base
├── net
│   ├── net-library
│   ├── net-cliapp
│   ├── net-apiapp
│   ├── net-webapp
│   ├── net-workerapp
│   ├── net-desktopapp
│   └── net-unity
├── python
│   ├── python-library
│   ├── python-cliapp
│   ├── python-apiapp
│   ├── python-webapp
│   └── python-workerapp
├── mkdocs-site
├── roadmap
└── iac-base
    ├── ansible
    └── salt
```

`net` is the shared .NET 10 foundation: SDK, common settings, central package management, and a solution without components. Any .NET components can be selected together. `net-library` creates `*.Core`; applications receive a `ProjectReference` only when the library is explicitly selected. `net-unity` uses the Unity Editor and does not automatically reference the library.

`python` provides pytest, Ruff, and container scripts without a component. Each child profile creates its own project with a `pyproject.toml`, tests, and separate `builds/<component>/<config>` output. Python components can be combined freely. When `python-library` is selected with an application, the generator adds the library import, and test/runtime containers install both local projects. An application without the library remains standalone.

Make accepts `PROFILE` and comma-separated `WITH_PROFILES`. Shared parent chains are applied once, and `net` or `python` may be selected explicitly with their child profiles. Incompatible or repeated selections, file conflicts, NuGet version conflicts, and duplicate Compose services fail before publication.

Profiles inherit through `parentProfile`. Overlays and fragments apply after their parent. The generator saves the resolved `pathRequirements` in `templates.json` under `contract.pathRequirements` for standalone verification. `builds/` and `reports/` are created by running commands.

## Catalog and generated repository layout

```text
repo-template/
├── VERSION, pyproject.toml  # catalog version and tool dependencies
├── CHANGELOG.md, CHANGELOG_EN.md  # catalog change history
├── README*, AGENTS*, CODESTYLE*, repo-template.code-workspace  # commands, guidelines, and workspace
├── .gitignore, .dockerignore, .editorconfig, .gitattributes, .yamllint  # Git, Docker, editor, and YAML settings
├── .github/{ISSUE_TEMPLATE/,PULL_REQUEST_TEMPLATE.md}  # issue forms and PR template
├── docs/  # architecture, guides, and Jekyll configuration
├── make/{Makefile,common.mk}  # catalog targets and common task definitions
├── src/<profile>-tmpl/  # source files for the profiles below
├── tests/  # generation, update, build, and profile regression tests
├── tools/{generators/,build_catalog.py}  # generation, updates, and snapshots
├── tools/docker/{Dockerfile*,verify.yaml,build.yaml,tests.yaml,compose.yaml,release-checks.yaml}  # catalog containers and tasks
├── tools/checks/  # coverage, profile matrix, stage reports and release checks
├── tools/release/  # release preparation, publication, archive and site verification
└── tools/scripts/  # Compose tasks, build, verification, tests and common utilities
```

`base-tmpl/.template/template.json` defines the shared contract. For every other profile, `.template/profile.json` defines inheritance, required paths, and removals. `overlay/` supplies project files and `fragments/` merge into shared files and Compose. The generator writes `templates.json` at the project root.

In the catalog, `builds/catalog/` and `builds/site/` hold the latest successful build. `builds/projects/` holds all 22 generated examples, and `reports/<command>.md` holds the latest outcome of each command. Temporary catalog files go to `builds/tmp/` and logs to `reports/logs/`. Generated repositories keep `builds/<component>/<config>/`, `reports/<check>/<run>/report.md` and `.tmp/`. The updater writes plans and reports inside the project being updated.

`release-prepare` keeps only the last successful release in `builds/release/`. It contains the TAR.GZ and ZIP archives, `summary.md`, `preparation.json` and `checks.json`. `TAG` selects an existing tag. Each new preparation starts with a clean checkout under `builds/tmp/`. `release-publish` compares both archives with local and remote tags over HTTPS and uploads missing attachments using the REST APIs. `CHECK=1` checks both platforms before publication. GitHub and GitVerse build Pages from `master:/docs`. `release-verify` checks both published archives and compares the sites with a temporary Jekyll build from the tag.

Paths are relative to the generated repository. Each profile inherits its parent tree and lists files it adds or replaces. Removals follow the tree. `<name>` is the project name, and `<package>` is its Python slug with underscores. Named generation uses the selected component names in paths.

### `base`

```text
<repo>/
├── README*, AGENTS*, CODESTYLE*, <name>.code-workspace  # guides and workspace
├── .gitignore, .dockerignore, .editorconfig, .gitattributes  # ignore rules and file formatting
├── templates.json  # applied profiles, version, inputs, and verify contract
├── docs/{README*,development*}.md  # shared documentation
├── make/{Makefile,common.mk}  # public targets and recipes
├── {src,tests}/.gitkeep  # empty source and test directories
├── tools/docker/{Dockerfile,verify.yaml,tests.yaml}  # image and basic check tasks
├── tools/scripts/{verify_template,template_receipt,template_paths,verify,tests,run_unit_tests,run_compose,build_output,build_inputs}.py  # contract, tasks, build inputs and publishing
└── tools/coverage/gate.py  # Cobertura coverage thresholds
```

### `net`

```text
net ← base
├── <name>.slnx, global.json, Directory.Build.props, Directory.Packages.props  # solution, SDK, and shared NuGet settings
├── .gitignore, .dockerignore, <name>.code-workspace, docs/{profile*,make-contract*,coverage}.md  # .NET workspace and profile documentation
├── tools/docker/{Dockerfile.sdk,verify.yaml,build.yaml,tests.yaml}  # SDK and verify, build, and test tasks
├── tools/scripts/dotnet_names.json  # shared C# naming rules for generation and offline verification
├── tools/scripts/{verify,build,tests}.py  # .NET tasks
└── tools/coverage/{policy.json,gate.py,run.py,merge.py,cli_smoke.py,cli_target.py}  # policy and collection for unit and smoke coverage
```

### `net-library`

```text
net-library ← net
├── docs/profiles/net-library*.md  # profile guide
├── src/<name>.Core/{<name>.Core.csproj,TemplateMarker.cs}  # shared library
└── tests/<name>.Core/{<name>.Core.Tests.csproj,TemplateIntegrityTests.cs}  # library xUnit test
```

Removes `src/.gitkeep`, `tests/.gitkeep`.

### `net-cliapp`

```text
net-cliapp ← net
├── docs/profiles/net-cliapp*.md  # profile guide
├── src/<name>.CliApp/{<name>.CliApp.csproj,Program.cs}  # console application and entry point
├── tests/<name>.CliApp/{<name>.CliApp.Tests.csproj,ProgramTests.cs}  # message xUnit test
└── tools/coverage/policy.json  # CLI registration for a Coverlet smoke test
```

### `net-apiapp`

```text
net-apiapp ← net
├── docs/profiles/net-apiapp*.md  # profile guide
├── src/<api>/{<api>.csproj,Program.cs}  # HTTP API, defaults to <name>.Api
├── tests/<api>/{<api>.Tests.csproj,HealthEndpointTests.cs}  # /health integration test
└── tools/docker/{Dockerfile.api,compose.yaml}  # API runtime image and Compose service
```

Removes `src/.gitkeep`, `tests/.gitkeep`.

### `net-webapp`

```text
net-webapp ← net
├── docs/profiles/net-webapp*.md  # profile guide
├── src/<name>.WebApp/{<name>.WebApp.csproj,Program.cs,Pages/Index.cshtml*}  # Razor Pages and HTML page
├── tests/<name>.WebApp/{<name>.WebApp.Tests.csproj,HealthEndpointTests.cs}  # /health integration test
└── tools/docker/{Dockerfile.web,compose.yaml}  # Web runtime image and Compose service
```

### `net-workerapp`

```text
net-workerapp ← net
├── docs/profiles/net-workerapp*.md  # profile guide
├── src/<worker>/{<worker>.csproj,Program.cs,Worker.cs}  # background process, defaults to <name>.WorkerApp
├── tests/<worker>/{<worker>.Tests.csproj,WorkerTests.cs}  # start and cancellation test
└── tools/docker/{Dockerfile.worker,compose.yaml}  # Worker runtime image and Compose service
```

### `net-desktopapp`

```text
net-desktopapp ← net
├── docs/profiles/net-desktopapp*.md  # profile guide
├── src/<name>.DesktopApp/{<name>.DesktopApp.csproj,Program.cs,ApplicationIdentity.cs,App.axaml*,MainWindow.axaml*}  # Avalonia, application window, and identity
└── tests/<name>.DesktopApp/{<name>.DesktopApp.Tests.csproj,ApplicationIdentityTests.cs,MarkupTests.cs}  # identity and headless markup tests
```

### `net-unity`

```text
net-unity ← net
├── docs/profiles/net-unity*.md  # profile guide
├── .gitignore, <name>.code-workspace  # Unity workspace
├── src/<name>/Assets/<name>/{Editor/,Runtime/,Scenes/,Tests/}  # Editor build, code, bootstrap scene, and EditMode test
├── src/<name>/{Packages/manifest.json,ProjectSettings/ProjectVersion.txt}  # dependencies and Editor version
├── tests/<name>/unity-runner.json  # test mode and build scene
├── tools/docker/verify.yaml  # Unity layout verification
└── tools/scripts/{native_tasks,unity_project,verify-unity,verify-unity-results}.py  # Unity CLI and verification
```

Removes `src/.gitkeep`, `tests/.gitkeep`.

Unity saves results and logs under `.tmp/unity/<run>/<name>/` and `.tmp/unity-build/<run>/<name>/`. The run ID matches the directory of the Make Markdown report.

### `python`

```text
python ← base
├── pyproject.toml, .gitignore, .dockerignore, <name>.code-workspace  # Ruff, pytest, and IDE settings
├── docs/{profiles/python*,make-contract*,coverage}.md  # profile, commands, and coverage
├── tools/docker/{Dockerfile,verify.yaml,build.yaml,tests.yaml}  # Python image and tasks
├── tools/scripts/{verify,build,tests,install_runtime,package_metadata}.py  # metadata, packaging, tests, and installation
└── tools/coverage/{.coveragerc,policy.json,gate.py,run.py,pytest_plugin.py}  # pytest coverage configuration and checks
```

Each package uses its Russian `README.md` in its metadata. The English `README_EN.md` is optional.

### `python-library`

```text
python-library ← python
├── docs/profiles/python-library*.md  # profile guide
├── src/library/{README.md,README_EN.md,pyproject.toml,src/<package>_library/__init__.py}  # shared library package
└── tests/library/test_library.py  # library test
```

Removes `src/.gitkeep`, `tests/.gitkeep`.

### `python-cliapp`

```text
python-cliapp ← python
├── docs/profiles/python-cliapp*.md  # profile guide
├── src/cliapp/{README.md,README_EN.md,pyproject.toml,src/<package>_cli/}  # package and Typer entry point
└── tests/cliapp/test_cliapp.py  # CLI test
```

Removes `src/.gitkeep`, `tests/.gitkeep`.

### `python-apiapp`

```text
python-apiapp ← python
├── docs/profiles/python-apiapp*.md  # profile guide
├── src/apiapp/{README.md,README_EN.md,pyproject.toml,src/<package>_api/}  # Django REST API package, settings, and routes
├── tests/apiapp/test_apiapp.py  # API route test
└── tools/docker/{Dockerfile.api,compose.yaml}  # API runtime image and Compose service
```

Removes `src/.gitkeep`, `tests/.gitkeep`.

### `python-webapp`

```text
python-webapp ← python
├── docs/profiles/python-webapp*.md  # profile guide
├── src/webapp/{README.md,README_EN.md,pyproject.toml,src/<package>_web/}  # Django Web, routes, and HTML template
├── tests/webapp/test_webapp.py  # HTML response test
└── tools/docker/{Dockerfile.web,compose.yaml}  # Web runtime image and Compose service
```

Removes `src/.gitkeep`, `tests/.gitkeep`.

### `python-workerapp`

```text
python-workerapp ← python
├── docs/profiles/python-workerapp*.md  # profile guide
├── src/workerapp/{README.md,README_EN.md,pyproject.toml,src/<package>_worker/}  # package and background loop
├── tests/workerapp/test_workerapp.py  # shutdown test
└── tools/docker/{Dockerfile.worker,compose.yaml}  # Worker runtime image and Compose service
```

Removes `src/.gitkeep`, `tests/.gitkeep`.

### `mkdocs-site`

```text
mkdocs-site ← base
├── mkdocs.yml, requirements.txt, .dockerignore, src/site/{index.md,index_EN.md}  # configuration and pages, English optional along with its navigation entry
├── docs/{make-contract*,profile*}.md, tests/test_site.py  # guide and strict build test
├── tools/docker/{Dockerfile,Dockerfile.runtime,verify.yaml,build.yaml,tests.yaml,compose.yaml}  # builder image and Nginx preview
└── tools/scripts/{verify,build,tests}.py  # layout check, site build, and tests
```

Removes `src/.gitkeep`, `tests/.gitkeep`.

### `roadmap`

```text
roadmap ← base
├── AGENTS.md, docs/{profile,development*}.md  # planning guidelines and documentation
├── tests/{test_roadmap,test_roadmap_extra,test_coverage_gate}.py  # link, anchor, and coverage tests
├── tools/docker/{Dockerfile,tests.yaml}  # validator image and test task
└── tools/scripts/{verify,tests,check-roadmap,check_coverage}.py  # document checks and coverage thresholds
```

Removes `tests/.gitkeep`.

### `iac-base`

```text
iac-base ← base
├── .gitignore, docs/{profile,profile_EN}.md  # IaC structure
└── src/{environments,modules}/.gitkeep  # environment and module scaffold
```

Removes `src/.gitkeep`.

### `ansible`

```text
ansible ← iac-base
├── .ansible-lint, .gitignore, <name>.code-workspace  # linter and editor settings
├── docs/{profile*,local-vm-contract*}.md  # profile and optional Local VM
├── src/{inventories,playbooks,roles}/.gitkeep  # inventory, playbook, and role scaffold
├── tools/docker/{Dockerfile,verify.yaml,tests.yaml}  # Ansible tooling image and checks
└── tools/scripts/{verify,tests}.py  # layout, unittest, and ansible-lint
```

Removes `src/environments/`, `src/modules/`.

### `salt`

```text
salt ← iac-base
├── .salt-lint, .gitignore, docs/{profile,profile_EN}.md  # linter rules and documentation
├── src/{pillar,states}/.gitkeep  # Salt pillar and state scaffold
├── tools/docker/{Dockerfile,verify.yaml,tests.yaml}  # Salt tooling image and checks
└── tools/scripts/{verify,tests}.py  # layout, unittest, and salt-lint
```

Removes `src/environments/`, `src/modules/`.

.NET and Python components have separate directories under `src/` and `tests/`; `builds/<component>/<config>` is created as components are built. `net` and `python` remain project-free foundations without children. MkDocs checks the site structure; Ansible and Salt run Python unit tests alongside their linters and perform no infrastructure operations.

Runtime Compose is assembled from the selected profile service fragments. .NET API, Web, and Worker share one stack. Compose verifies the Unity layout, and Make runs Unity CLI on the host for builds and EditMode tests. Python API, Web, and Worker also share one stack, with each service running its own component. API and Web expose `/health`; Worker checks process liveness. Django scaffolds contain no models or migrations and use no external database. MkDocs provides a separate Nginx preview. CLI, libraries, Avalonia, and IaC do not receive a placeholder runtime Compose; Avalonia GUI apps run on the host.

Template Compose files use `PROJECT_SLUG` as the default project name. Repositories with the same slug can be isolated with `COMPOSE_PROJECT_NAME` or the `docker compose -p` option.

`base-tmpl` supplies the shared Make targets. Profile `verify.py`, `build.py`, and `tests.py` process generated components. The `build` target applies when a profile Compose file or a file selected through `BUILD_COMPOSE_FILE` exists. The shared runner starts services and writes reports for `verify`, `build`, and `tests`. The `up/down` targets call Compose directly. Root `.github`, Jekyll documentation, and expanded Compose tooling belong to the catalog. [Python tools](tools_EN.md)

Russian documentation is required. English documentation is optional. Unity CLI uses an installed Editor with an activated local license and reads service-account keys from the environment. iOS requires macOS and Xcode.
